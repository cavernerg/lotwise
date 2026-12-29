"""Import von Dateien (api_formate 11a): POST /api/import[?vorschau=1], Stapel, Vorlage der Lotwise-CSV.

Eine Route für alle Formate: CSV (lotwise, pp-depot, pp-konto, wealthfolio), Gesamtexport (gesamt) und ZIP der Belege (belege).
Das Format kommt aus dem Feld `format` oder wird erkannt (ein ZIP mit `lotwise-gesamt.json` ist ein Gesamtexport, jedes andere ZIP
sind Belege, sonst CSV an den Spalten). Gesamtexport und ZIP werden aus der hochgeladenen Datei gelesen, ohne sie ganz in den Speicher
zu holen (Gesamtexport zeilenweise, Belege PDF für PDF). Belege werden wie beim normalen Upload ohne Schreibsperre gelesen und
danach darunter übernommen: andere Änderungen des Kontos warten nicht auf das Lesen.
Stammdaten-Vorschläge für unbekannte Papiere holt die Vorschau vor der Schreibsperre (Netz aus app.state.netz, sonst Yahoo).
Antworten auf Fragen der Vorschau (Zahlen- und Datumsformat, Einheit, Währung, Betrag gegen Kurs, Umtausch) kommen als `optionen`
(JSON) bei Vorschau und Übernahme mit."""
import json
import logging
import re
import tempfile
from contextlib import asynccontextmanager

import anyio
from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from lotwise import plaetze
from lotwise.ausgabe import export_gesamt, vorlage_lotwise
from lotwise.einlesen import datei_gemeinsam, datei_gesamt, stapel
from lotwise.kern.buchen import NichtGefunden, Regelverstoss, Ungueltig
from lotwise.kurse import quellen, reihen
from lotwise.meldungen import melder
from lotwise.web.abbruch import abbrechbar
from lotwise.web.app import belege, lesend, nutzer, oeffne, schreibend
from lotwise.web.eingaben import Nummer

router = APIRouter()
log = logging.getLogger("lotwise.import")
FORMATE = (*stapel.CSV_FORMATE, "gesamt", "belege")
CSV = "text/csv; charset=utf-8"
GROSSE_ANTWORT = 2**20


def _json(text, name, standard=None):
    if text in (None, ""):
        return standard
    if len(text) > 2**20:
        raise Ungueltig(f"{name} zu groß")
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        raise Ungueltig(f"{name} ist kein gültiges JSON") from None


def _art(datei, format):
    """csv, gesamt oder belege. Ein ZIP mit dem Kopf des Gesamtexports ist ein Gesamtexport, jedes andere ZIP sind Belege."""
    if format is not None and format not in FORMATE:
        raise Regelverstoss("Format unbekannt.", {"format": "erlaubt: " + ", ".join(FORMATE)})
    datei.seek(0)
    zip_ = datei.read(4) == b"PK\x03\x04"
    datei.seek(0)
    if zip_ and format in (None, "gesamt", "belege"):
        if format:
            return format
        try:
            return "gesamt" if export_gesamt.KOPF in datei_gemeinsam.zip_oeffnen(datei).namelist() else "belege"
        except datei_gemeinsam.Unlesbar:
            return "belege"   # der Belegweg nennt den Fehler
        finally:
            datei.seek(0)
    if format in ("gesamt", "belege"):
        raise Regelverstoss("Erwartet war ein ZIP.", {"datei": "ZIP erwartet"})
    return "csv"


def _antwort(status, fn, *args):
    """Ergebnis von fn als fertige Antwort, im selben Faden: Die Vorschau großer Dateien hat viele MiB, FastAPI würde sie in dem Faden
    umformen, der alle Anfragen bedient. Eine große Antwort entsteht stückweise in der Zwischenablage: Als ein Text brauchte sie bis zu 70 MiB,
    und wer sie langsam abholt, hielte sie so lange im Speicher."""
    ablage = tempfile.SpooledTemporaryFile(max_size=GROSSE_ANTWORT)
    for teil in _als_json(fn(*args)):
        ablage.write(teil)
    laenge = ablage.tell()
    ablage.seek(0)
    return StreamingResponse(_stuecke(ablage), status, {"Content-Length": str(laenge)}, "application/json")


def _als_json(x):
    """Bytes wie von JSONResponse, lange Listen in Abschnitten."""
    dumps = lambda w: json.dumps(w, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()       # noqa: E731
    yield b"{"
    for i, (k, w) in enumerate(x.items()):
        yield (b"," if i else b"") + dumps(k) + b":"
        if isinstance(w, list):
            yield b"["
            for ab in range(0, len(w), 500):
                yield (b"," if ab else b"") + dumps(w[ab:ab + 500])[1:-1]
            yield b"]"
        else:
            yield dumps(w)
    yield b"}"


def _stuecke(datei):
    with datei:
        while teil := datei.read(2**16):
            yield teil


def _vorschlaege(app, n, datei, netz):
    con = oeffne(app, n)
    try:
        return stapel.vorschlaege(con, datei, netz)
    finally:
        con.close()


def _ohne_sperre(app, n, schritt, *args):
    con = oeffne(app, n)
    try:
        return schritt(con, *args)
    finally:
        con.close()


@asynccontextmanager
async def _import_platz(request, n, einheiten):
    """Platz für einen großen Import (lotwise/plaetze.py), vor der Schreibsperre genommen und erst danach frei. Gewartet wird in
    einem Thread des Kontos; die Freigabe läuft in den gemeinsamen; von denen bleiben immer welche frei. 0 Einheiten: kein Platz nötig."""
    if not einheiten:
        yield
        return
    weg = plaetze.platz(einheiten, aufraeumen=True)
    await abbrechbar(request, n.id, weg.__enter__)
    try:
        yield
    finally:
        with anyio.CancelScope(shield=True):
            await run_in_threadpool(weg.__exit__, None, None, None)


def _meldungen_neu(app, n):
    try:
        melder.von_app(app).zurueckgespielt(n)
    except Exception as e:                                # das Depot ist eingespielt; Meldungen dürfen das nicht scheitern lassen
        log.error("import meldungen klasse=%s", type(e).__name__)


@router.post("/api/import")
async def importieren(request: Request, vorschau: Nummer = 0):
    n = nutzer(request)
    form = await request.form(max_files=2, max_fields=10)
    try:
        teil = form.get("datei")
        if teil is None or isinstance(teil, str):
            raise Ungueltig("Feld datei mit einer Datei erwartet")
        f = {k: form.get(k) for k in ("format", "optionen", "auswahl", "datenstand", "papiere")}
        if any(v is not None and not isinstance(v, str) for v in f.values()):
            raise Ungueltig("format, optionen, auswahl, datenstand und papiere als Text")
        app = request.app
        art = await run_in_threadpool(_art, teil.file, f["format"] or None)
        if art == "csv":
            async with _import_platz(request, n, stapel.einheiten(teil.size)):
                return await _csv(request, n, teil, f, vorschau)
        if art == "belege":
            if vorschau:
                return await run_in_threadpool(_ohne_sperre, app, n, datei_gesamt.belege_vorschau, teil.file, belege(n))
            vorlagen = await abbrechbar(request, n.id, _ohne_sperre, app, n, datei_gesamt.belege_lesen, teil.file, belege(n), getattr(app.state, "lesen", None))
            async with asynccontextmanager(schreibend)(request) as con:
                return await run_in_threadpool(_antwort, 201, datei_gesamt.belege_uebernehmen, con, vorlagen, belege(n))
        async with _import_platz(request, n, 0 if vorschau else plaetze.GROSS), asynccontextmanager(schreibend)(request) as con:
            r = await run_in_threadpool(datei_gesamt.vorschau if vorschau else datei_gesamt.einspielen, con, teil.file)
        if not vorschau:                                  # erst nach dem Schreiben: Meldungen beginnen mit neuem Grundstand
            await run_in_threadpool(_meldungen_neu, app, n)
        return r if vorschau else JSONResponse(r, status_code=201)
    finally:
        await form.close()


async def _csv(request, n, teil, f, vorschau):
    app = request.app
    roh = await teil.read(stapel.MAX_BYTES + 1)
    datei = await run_in_threadpool(stapel.lesen, roh, f["format"] or None, _json(f["optionen"], "optionen"), app.state.konfig.zeitzone)
    if vorschau:
        v = await run_in_threadpool(_vorschlaege, app, n, datei, getattr(app.state, "netz", quellen.holen))
        async with asynccontextmanager(schreibend)(request) as con:
            return await run_in_threadpool(_antwort, 200, stapel.vorschau, con, datei, v)
    if not re.fullmatch(r"[0-9]{1,15}", f["datenstand"] or ""):
        raise Ungueltig("datenstand aus der Vorschau fehlt")
    auswahl, papiere = _json(f["auswahl"], "auswahl"), _json(f["papiere"], "papiere", {})
    async with asynccontextmanager(schreibend)(request) as con:
        con.upload = True
        return await run_in_threadpool(_antwort, 201, lambda: stapel.uebernehmen(
            con, datei, auswahl=auswahl, datenstand=int(f["datenstand"]), papiere=papiere, kurs_eur=reihen.kurs_eur(con)))


@router.get("/api/import/stapel")
def stapel_liste(con=Depends(lesend)):
    s = stapel.liste(con)
    return {"stapel": s, "anzahl": len(s)}


@router.delete("/api/import/stapel/{stapel_id}")
def stapel_zuruecknehmen(stapel_id: str, daten: dict | None = Body(None), con=Depends(schreibend)):
    grund = (daten or {}).get("grund")
    if grund is not None and not isinstance(grund, str):
        raise Ungueltig("grund als Text erwartet")
    if not re.fullmatch(r"[0-9]{1,15}", stapel_id):
        raise NichtGefunden("Stapel nicht gefunden")
    return stapel.zuruecknehmen(con, int(stapel_id), grund)


def _sprache(sprache):
    if sprache not in ("de", "en"):
        raise Regelverstoss("Sprache de oder en.", {"sprache": "de oder en"})
    return sprache


@router.get("/api/import/vorlage.csv")
def vorlage(sprache: str = "de"):
    name = "lotwise-vorlage" if _sprache(sprache) == "de" else "lotwise-template"
    return Response(vorlage_lotwise.vorlage(sprache), media_type=CSV, headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})

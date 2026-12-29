"""Dokumente (api_formate 5) und Beleg mit Buchung verknüpfen (api_formate 4, POST /api/buchungen/{id}/belege).

Hochladen in zwei Schritten: Prüfen und Lesen der Dateien im Kindprozess ohne Schreibsperre, danach unter der Sperre des
Nutzers die Übernahme (je Datei eine Transaktion). So blockiert ein großer Upload andere Schreiber nur kurz, und dieselbe
Datei in zwei gleichzeitigen Anfragen ergibt ein Dokument. Der Leser lässt sich über app.state.lesen ersetzen (Tests).
Dateien liegen nur im Belegordner des angemeldeten Nutzers; Dateinamen sind nur Text, nie Teil eines Pfads."""
import collections
import contextlib
import functools
import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from lotwise import db, lesestand
from lotwise.einlesen import annahme, bewegungen, buchen_aus_extrakt as bx, depots, pruefliste, schluessel, zuordnung
from lotwise.kern import buchen, verknuepfen
from lotwise.kern.buchen import Fehler, NichtGefunden, Regelverstoss, Ungueltig
from lotwise.lesen import kind
from lotwise.web import fehler, suche
from lotwise.web.abbruch import abbrechbar
from lotwise.web.app import belege, lesend, nutzer, oeffne, schreibend
from lotwise.web.eingaben import Nummer

router = APIRouter()
log = logging.getLogger("lotwise.web")
MAX_DATEIEN = 100
JE_SEITE = 50
SICHER = {"Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}


def _dokument(con, r, voll=False):
    aus = {"id": r["id"], "dateiname": r["dateiname"], "belegart": r["belegart"], "belegdatum": r["belegdatum"],
           "zustand": r["zustand"], "fassung_von": r["fassung_von"], "eingang": r["eingang"] + "Z", "quelle": r["quelle"]}
    if voll:
        _, e = bx.jungster_extrakt(con, r["id"])
        aus.update(seiten=(e or {}).get("seiten"), technik=r["technik"])
    else:
        aus["fassungen"] = con.execute("SELECT count(*) FROM dokument WHERE fassung_von = ?", (r["id"],)).fetchone()[0]
        aus["buchungen"] = _buchungen(con, r["id"])
    return aus


def _buchungen(con, dok):
    return [{"id": b, "rolle": rolle} for b, rolle in
            con.execute("SELECT buchung_id, rolle FROM beleg_bezug WHERE dokument_id = ? ORDER BY id", (dok,))]


def _zeile(con, dok):
    r = con.execute("SELECT * FROM dokument WHERE id = ?", (dok,)).fetchone()
    if r is None:
        raise NichtGefunden("Dokument nicht gefunden")
    return r


GELESEN = ("kurswert", "endbetrag", "brutto", "netto", "betrag_fw")          # so beginnen die Beträge eines gelesenen Vorgangs


def _hundertstel(x):
    try:
        return round(abs(float(x)) * 100)
    except (TypeError, ValueError, OverflowError):
        return None


def _suchangaben(con, papiere):
    """{Beleg: ([Wörter zu seinen Papieren], {Nummern}, {Beträge in Hundertstel})} in drei Abfragen: aus allen seinen Buchungen und den
    gespeicherten Schlüsseln; aus dem jüngsten Extrakt, solange er keine Buchung hat oder als Abrechnung
    ohne eigene Nummer dasteht (zwei Belege zu einer Order: der Schlüssel steht nur beim ersten). Kontoauszüge nur über ihre Buchungen,
    nie über ihre Zeilen: darunter sind private."""
    aus = collections.defaultdict(lambda: ({}, set(), set()))
    for dok, p, gegen, *betraege in con.execute("""SELECT z.dokument_id, b.papier_id, b.gegen_papier_id, b.netto_ct, b.brutto_ct,
            b.betrag_fw_netto, b.betrag_fw_brutto FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id"""):
        namen, _, geld = aus[dok]
        namen.update((papiere[x], True) for x in (p, gegen) if x is not None)
        geld.update(abs(x) for x in betraege if x is not None)
    for dok, s in con.execute("""SELECT dokument_id, schluessel FROM beleg_schluessel
            WHERE schluessel GLOB 'abr:*' OR schluessel GLOB 'order:*' OR schluessel GLOB 'teil:*'"""):
        aus[dok][1].add(s.split(":", 1)[1].split("~")[0].lower())
    for dok, nummern, vorgaenge in con.execute("""SELECT d.id, json_extract(x.daten, '$.schluessel'), json_extract(x.daten, '$.vorgaenge')
            FROM dokument d JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
            WHERE d.belegart IS NOT 'kontoauszug' AND (NOT EXISTS (SELECT 1 FROM beleg_bezug z WHERE z.dokument_id = d.id)
              OR d.belegart = 'wertpapierabrechnung' AND NOT EXISTS (SELECT 1 FROM beleg_schluessel k WHERE k.dokument_id = d.id
                 AND (k.schluessel GLOB 'abr:*' OR k.schluessel GLOB 'order:*')))"""):
        namen, nr, geld = aus[dok]
        n = json.loads(nummern or "{}")
        nr.update(str(x).lower() for x in (n.get("belegnummer"), n.get("ordernummer"), *(n.get("teilbelege") or [])) if x)
        for v in json.loads(vorgaenge or "[]"):
            namen[bewegungen.suchform(" ".join(v[k] for k in ("name", "isin", "wkn") if isinstance(v.get(k), str)))] = True
            geld.update(_hundertstel(x) for k, x in v.items() if k.startswith(GELESEN))
    return aus


def _gesucht(con, sql, args, worte, arten):
    """Ids der Belege aus sql, auf die jedes Wort passt: Dateiname; Name, ISIN oder WKN eines seiner Papiere (auch das Gegenpapier: eine
    Abspaltung zeigt die Liste beim Papier, von dem sie kommt); Beleg- oder Ordernummer (ab vier Zeichen, sonst träfe eine
    kurze Zahl fast überall); Betrag, ohne auf ein Vorzeichen zu achten; Belegart. arten: je Wort die Belegarten, deren Name in der Oberfläche dazu passt."""
    passend = {w.nr: set(arten[w.nr].split(",")) if w.nr < len(arten) else set() for w in worte}
    nummer = {w.nr for w in worte if len(w.text) >= 4 and any(z.isdigit() for z in w.text)}
    angaben, leer = _suchangaben(con, suche.papiere(con)), ({}, set(), set())

    def trifft(w, belegart, form, nummern, geld):
        return w.text in form or belegart in passend[w.nr] or w.betrag is not None and abs(w.betrag) in geld \
            or w.nr in nummer and any(w.text in n for n in nummern)
    aus = []
    for dok, belegart, datei in con.execute(sql.replace("*", "id, belegart, dateiname", 1), args):
        namen, nummern, geld = angaben.get(dok, leer)
        form = " ".join((bewegungen.suchform(datei), *namen))
        if all(trifft(w, belegart, form, nummern, geld) for w in worte):
            aus.append(dok)
    return aus


@router.get("/api/dokumente")
def liste(zustand: str | None = None, jahr: str | None = None, seit: str | None = None, seite: Nummer = 1, q: str | None = None,
          art: list[str] = Query([]), con=Depends(lesend)):
    return suchen(con, zustand, jahr, seit, JE_SEITE * (max(seite, 1) - 1), JE_SEITE, q, art)


def suchen(con, zustand, jahr, seit, ab, anzahl_, q=None, art=()):
    """Ausschnitt der Dokumente, das neueste zuerst, mit der Gesamtzahl (Oberfläche und KI-Zugang). q und art nur für die Oberfläche:
    Ein Treffer verriete einem KI-Programm Beträge und Nummern, die ihm sein Schlüssel vielleicht verbirgt."""
    with lesestand.abschnitt(con):       # ein Stand für alle Abfragen, auch wenn daneben gebucht wird
        return _suchen(con, zustand, jahr, seit, ab, anzahl_, q, art)


def _suchen(con, zustand, jahr, seit, ab, anzahl_, q, art):
    sql, args = "SELECT * FROM dokument WHERE 1", []
    if zustand:
        sql, args = sql + " AND zustand = ?", args + [zustand]
    if jahr:
        sql, args = sql + " AND substr(coalesce(belegdatum, eingang), 1, 4) = ?", args + [jahr]
    if seit:
        sql, args = sql + " AND eingang >= ?", args + [seit.rstrip("Z")]
    folge = " ORDER BY eingang DESC, id DESC"
    if worte := suche.worte(q):
        ids = _gesucht(con, sql + folge, args, worte, art)
        anzahl, ids = len(ids), ids[ab:ab + anzahl_]
        rows = con.execute(f"SELECT * FROM dokument WHERE id IN ({','.join('?' * len(ids))}){folge}", ids).fetchall()
    else:
        anzahl = con.execute(sql.replace("*", "count(*)", 1), args).fetchone()[0]
        rows = con.execute(sql + folge + " LIMIT ? OFFSET ?", args + [anzahl_, ab]).fetchall()
    return {"dokumente": [_dokument(con, r) for r in rows], "anzahl": anzahl}


def _mit_rechteck(x, rechtecke):
    """Fundstellen {seite, zeile} um das Rechteck der Textgewinnung ergänzen; Depot- und Kontonummern verkürzt."""
    if isinstance(x, dict):
        aus = {k: _mit_rechteck(v, rechtecke) for k, v in x.items() if k not in ("rechtecke",)}
        if "seite" in x and "zeile" in x and f"{x['seite']}/{x['zeile']}" in rechtecke:
            aus["rechteck"] = rechtecke[f"{x['seite']}/{x['zeile']}"]
        return depots.ohne_nummern(aus)
    if isinstance(x, list):
        return [_mit_rechteck(v, rechtecke) for v in x]
    return depots.ohne_nummern(x)


@router.get("/api/dokumente/{dokument_id}")
def einzeln(dokument_id: Nummer, con=Depends(lesend)):
    r = _zeile(con, dokument_id)
    extrakte = []
    for x in con.execute("SELECT * FROM extrakt WHERE dokument_id = ? ORDER BY id DESC", (dokument_id,)):
        d = json.loads(x["daten"])
        for u in d.get("konto_umsaetze") or []:
            if not schluessel.relevant(u):                # private Zahlungen: ihre Texte stehen nur auf der Seite „Umsätze“
                u.pop("text", None)
                u.pop("gegenpartei", None)
        extrakte.append({"id": x["id"], "leser": x["parser"], "leser_version": x["parser_version"], "erstellt": x["erstellt"] + "Z",
                         "urteil": d.get("urteil"), "daten": _mit_rechteck(d, d.get("rechtecke") or {}), "proben": d.get("proben") or []})
    fassungen = [{"id": f["id"], "dateiname": f["dateiname"], "eingang": f["eingang"] + "Z"}
                 for f in con.execute("SELECT * FROM dokument WHERE fassung_von = ? ORDER BY id", (dokument_id,))]
    return {"dokument": _dokument(con, r, voll=True), "fassungen": fassungen, "extrakte": extrakte,
            "schluessel": [s for (s,) in con.execute("SELECT schluessel FROM beleg_schluessel WHERE dokument_id = ? ORDER BY schluessel",
                                                    (dokument_id,))],
            "buchungen": _buchungen(con, dokument_id),
            "pruefpunkte": [pruefliste.als_api(con, p) for p in con.execute("SELECT * FROM pruefpunkt WHERE dokument_id = ? ORDER BY id",
                                                                            (dokument_id,))]}


def _pfad(request, con, dokument_id):
    r = _zeile(con, dokument_id)
    ordner = belege(nutzer(request)).resolve()
    pfad = (ordner / r["pfad"]).resolve()
    if not pfad.is_relative_to(ordner) or not pfad.is_file():
        raise NichtGefunden("Datei nicht gefunden")
    return pfad


# Seitenbilder und „Neu lesen“, in Arbeit und wartend: Jedes belegt einen der Threads, die alle Konten teilen
BILDER_JE_KONTO, BILDER_GESAMT = 4, 12
LESEN_JE_KONTO, LESEN_GESAMT = 2, 6
_bilder, _lesen, _platz_sperre = collections.Counter(), collections.Counter(), threading.Lock()


@contextlib.contextmanager
def _platz(belegt, konto, je_konto, gesamt):
    """Ein Platz; ergibt False, wenn keiner frei ist. Gewartet wird hier nicht."""
    with _platz_sperre:
        frei = belegt[konto] < je_konto and belegt.total() < gesamt
        belegt[konto] += frei
    try:
        yield frei
    finally:
        with _platz_sperre:
            belegt[konto] -= frei
            if not belegt[konto]:
                del belegt[konto]


class KeinPlatz(Fehler):
    code, status = "bremse", 429


@router.get("/api/dokumente/{dokument_id}/datei")
def datei(dokument_id: Nummer, request: Request, con=Depends(lesend)):
    """In Stücken: Wer sie nur langsam annimmt, hält nicht die ganze Datei im Speicher."""
    return FileResponse(_pfad(request, con, dokument_id), media_type="application/pdf", headers={**SICHER, "Content-Disposition": "inline"})


def _seite(dokument_id: Nummer, n: Nummer, request: Request, con=Depends(lesend)):
    """Pfad der Datei, wenn es die Seite gibt; im Thread, denn die Route selbst darf nicht auf die Datenbank warten."""
    pfad = _pfad(request, con, dokument_id)
    _, e = bx.jungster_extrakt(con, dokument_id)
    seiten = (e or {}).get("seiten")
    if n < 1 or (seiten is not None and n > seiten):
        raise NichtGefunden("Seite nicht gefunden")
    return pfad


@router.get("/api/dokumente/{dokument_id}/seite/{n}.png")
async def seitenbild(dokument_id: Nummer, n: Nummer, request: Request, pfad=Depends(_seite)):
    with _platz(_bilder, nutzer(request), BILDER_JE_KONTO, BILDER_GESAMT) as frei:
        if not frei:
            r = fehler.antwort(429, "seitenbilder", "Gerade werden zu viele Belegseiten gezeichnet. Versuch es gleich noch einmal.")
            r.headers["Retry-After"] = "2"
            return r
        return await abbrechbar(request, nutzer(request).id, _zeichnen, request, pfad, dokument_id, n)


def _zeichnen(request, pfad, dokument_id, n):
    for versuch in (1, 2):
        try:
            return Response(kind.im_kind("seitenbild", pfad.read_bytes, sha=pfad.stem, seite=n, dpi=110), media_type="image/png", headers=SICHER)
        except (kind.KindFehler, OSError) as e:
            grund, ende = getattr(e, "grund", "start"), getattr(e, "ende", None)
            an_der_datei = isinstance(e, kind.KindFehler) and kind.an_der_datei(e)
        if grund == "seite":
            raise NichtGefunden("Seite nicht gefunden")
        log.warning("seitenbild nicht gezeichnet dokument=%d seite=%d grund=%s ende=%s versuch=%d", dokument_id, n, grund, ende, versuch)
        if grund not in ("start", "abbruch") or an_der_datei:       # an dieser Datei liegt es: ein zweiter Versuch ginge genauso aus
            break
    if request.headers.get("sec-fetch-dest") == "image":      # ein <img> kann den Grund nicht lesen: ohne Bild zeigt die Seite ihren Ersatz
        return Response(status_code=204, headers=SICHER)
    return fehler.antwort(500, "seitenbild", "Die Vorschau dieser Seite ließ sich nicht erstellen. Das Original lässt sich weiter öffnen.")


@router.delete("/api/dokumente/{dokument_id}")
def loeschen(dokument_id: Nummer, request: Request, daten: dict | None = Body(None), con=Depends(schreibend)):
    if daten is not None and not (daten.get("grund") is None or isinstance(daten.get("grund"), str)):
        raise Ungueltig("grund als Text erwartet")
    ids = annahme.loeschen(con, dokument_id, belege(nutzer(request)))
    return {"geloescht": ids, "datenstand": db.datenstand(con)}


@contextlib.contextmanager
def leseplatz(konto):
    """Ein Platz für „Neu lesen“, für Oberfläche und KI-Zugang aus derselben Zählung; konto: seine Nummer, gleich über welche Sitzung oder welchen Schlüssel."""
    with _platz(_lesen, str(konto), LESEN_JE_KONTO, LESEN_GESAMT) as frei:
        if not frei:
            raise KeinPlatz("Gerade werden zu viele Belege gelesen. Versuch es gleich noch einmal.", grund="neu_lesen", warten=2)
        yield


async def vorab_gelesen(dokument_id: Nummer, request: Request):
    """Vor der Schreibsperre (steht in der Route vor `schreibend`): das Lesen dauert bei einer großen PDF Sekunden. Der Platz gilt bis zum Ende der Anfrage."""
    n = nutzer(request)
    with leseplatz(n.id):
        yield await abbrechbar(request, n.id, _datei_lesen, request.app, n, dokument_id)


def _datei_lesen(app, n, dokument_id):
    con = oeffne(app, n)
    try:
        return annahme.datei_lesen(con, dokument_id, belege(n), getattr(app.state, "lesen", None))
    finally:
        con.close()


@router.post("/api/dokumente/{dokument_id}/neu_lesen")
def neu_lesen(dokument_id: Nummer, request: Request, gelesen=Depends(vorab_gelesen), con=Depends(schreibend)):
    r = annahme.neu_lesen(con, dokument_id, belege(nutzer(request)), gelesen=gelesen)
    return {"dokument": _dokument(con, _zeile(con, dokument_id), voll=True), "geaendert": r["geaendert"],
            "extrakt_id": r["extrakt_id"], "buchungen": r["buchungen"],
            "pruefpunkte": [pruefliste.kurz(con, p) for p in r["pruefpunkte"]], "datenstand": db.datenstand(con)}


@router.get("/api/einlesen/zuordnungen")
def zuordnungen(con=Depends(lesend)):
    z = depots.zuordnungen(con)
    return {"zuordnungen": z, "anzahl": len(z)}


def _im_hintergrund():
    """Die Belege neu entscheiden: zuordnung.aendern hat sie vorgemerkt, den Nachlauf stößt schreibend nach der Route an."""


@router.delete("/api/einlesen/zuordnungen/{kennung}")
def zuordnung_loeschen(kennung: str, vorschau: Nummer = 0, trotzdem: Nummer = 0, con=Depends(schreibend)):
    """Ignoriert: das Ignorieren zurücknehmen (wie bisher). Einem Depot zugeordnet: die Zuordnung lösen, die Frage kommt wieder;
    die Belege werden neu entschieden (lotwise.einlesen.zuordnung, api_formate 16)."""
    z = next((x for x in depots.zuordnungen(con) if x["id"] == kennung), None)
    if z is not None and z["art"] in ("depot", "konto") and z["ziel"] is not None:
        return zuordnung.aendern(con, kennung, zuordnung.FREI, trotzdem=bool(trotzdem), vorschau=bool(vorschau),
                                 nachlauf=_im_hintergrund)
    if vorschau:
        raise Ungueltig("Vorschau nur für zugeordnete Nummern")
    doks = depots.ignorieren_zuruecknehmen(con, kennung)
    return {"dokumente": doks, "datenstand": db.datenstand(con)}


@router.put("/api/einlesen/zuordnungen/{kennung}")
def zuordnung_aendern(kennung: str, daten: dict = Body(...), vorschau: Nummer = 0, con=Depends(schreibend)):
    """{"ziel": "<depot-id>" | null, "trotzdem": false}: Nummer einem anderen Depot zuordnen oder ignorieren."""
    if "ziel" not in daten:
        raise Ungueltig("ziel fehlt (Depot-ID oder null)")
    return zuordnung.aendern(con, kennung, daten["ziel"], trotzdem=daten.get("trotzdem", False), vorschau=bool(vorschau),
                             nachlauf=_im_hintergrund)


def _vorlesen(app, n, dateien, lesen):
    con = oeffne(app, n)
    try:
        bekannt = annahme.bekannt(con, dateien)
    finally:
        con.close()
    return annahme.vorlesen(dateien, lesen, bekannt)


@router.post("/api/dokumente")
async def hochladen(request: Request, trocken: Nummer = 0):
    n = nutzer(request)
    form = await request.form(max_files=MAX_DATEIEN + 1)
    teile = form.getlist("dateien")
    if not teile or any(isinstance(t, str) for t in teile):
        raise Ungueltig("Feld dateien mit 1 bis 100 Dateien erwartet")
    if len(teile) > MAX_DATEIEN:
        raise Regelverstoss("Höchstens 100 Dateien je Upload.", {"dateien": "höchstens 100"})
    try:                                   # die Dateien bleiben in der Zwischenablage; im Speicher liegt höchstens eine
        dateien = [(t.filename, functools.partial(_inhalt, t.file)) for t in teile]
        vorlagen = await abbrechbar(request, n.id, _vorlesen, request.app, n, dateien, getattr(request.app.state, "lesen", None))
        async with asynccontextmanager(schreibend)(request) as con:
            return await run_in_threadpool(annahme.uebernehmen, con, vorlagen, belege(n), trocken=bool(trocken))
    finally:
        await form.close()


def _inhalt(datei) -> bytes:
    datei.seek(0)
    return datei.read(annahme.MAX_BYTES + 1)


@router.post("/api/buchungen/{buchung_id}/belege")
def beleg_verknuepfen(buchung_id: Nummer, daten: dict = Body(...), con=Depends(schreibend)):
    dok, rolle = daten.get("dokument_id"), daten.get("rolle", "haupt")
    weitere, wechsel, grund = daten.get("weitere_hand") or [], daten.get("papier_wechsel", False), daten.get("grund")
    if isinstance(dok, bool) or not isinstance(dok, int) or not isinstance(weitere, list) or \
            not all(isinstance(h, int) and not isinstance(h, bool) for h in weitere) or not isinstance(wechsel, bool) or \
            not (grund is None or isinstance(grund, str)):
        raise Ungueltig("dokument_id, weitere_hand (Liste), papier_wechsel (ja/nein), grund (Text)")
    if rolle not in ("haupt", "teil", "bestaetigung"):
        raise Regelverstoss("Rolle haupt, teil oder bestaetigung.", {"rolle": "unbekannt"})
    grund = buchen.grund_text(grund, "von Hand verknüpft")

    def fn(c):
        extrakt_id, e = bx.jungster_extrakt(c, dok)
        if extrakt_id is None or c.execute("SELECT 1 FROM dokument WHERE id = ?", (dok,)).fetchone() is None:
            raise NichtGefunden("Dokument nicht gefunden")
        werte = {}
        if rolle != "bestaetigung":
            if e.get("belegart") not in bx.BUCHBAR or len(e.get("vorgaenge") or []) != 1:
                raise Regelverstoss("Aus diesem Beleg lässt sich keine Buchung lesen.", {"dokument_id": "keine Belegwerte"})
            depot = depots.depot_zu(c, e.get("depot_nummer"))
            try:
                werte = bx._werte(bx.buchung_aus(c, e, e["vorgaenge"][0], None if depot == depots.IGNORIERT else depot))
            except bx.Problem as p:
                raise Regelverstoss(p.text, {"dokument_id": p.art}) from None
        r = verknuepfen.verknuepfen(c, buchung_id, dok, werte, rolle, weitere_hand=weitere, extrakt_id=extrakt_id, grund=grund,
                                    papier_wechsel=wechsel)
        for (p,) in c.execute("SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen' AND schluessel LIKE ?",
                              (dok, f"%dok:{dok}%")).fetchall():
            pruefliste.erledigen(c, p, "von Hand verknüpft")
        return r
    r = db.schreibe(con, fn)
    return {"buchung": buchen.als_api(con, buchung_id), "aenderungen": r["aenderungen"],
            "abgeloeste_korrekturen": r["abgeloeste_korrekturen"], "datenstand": db.datenstand(con)}

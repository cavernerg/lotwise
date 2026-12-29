"""GET /api/depot (api_formate.md 3): fertige gzip-Antwort aus dem Speicher, 304 bei gleichem ETag.
GET /api/rueckgang (3b): die Reihe seit dem ersten Kauf aus dem Speicher, je Anfrage auf den Zeitraum zugeschnitten."""
import collections
import contextlib
import threading

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from lotwise import db, plaetze
from lotwise.ausgabe import depot_json, rueckgang
from lotwise.kern.buchen import Fehler, Regelverstoss
from lotwise.web.abbruch import abbrechbar, faeden
from lotwise.web.app import konfiguration, lesend, nutzer
from lotwise.web.routen_kurse import _datum

router = APIRouter()
GROSSER_BESTAND = 5_000
# Rückgang: Anfragen eines Kontos, die rechnen oder darauf warten (jede belegt einen der Threads, die alle Konten teilen), und gemerkte
# Depotwahlen je Konto. Ohne die Grenzen könnten wenige Konten mit immer neuen Depotwahlen alle anderen aufhalten und den Speicher füllen.
RUECKGANG_JE_KONTO, RUECKGANG_GESAMT, RUECKGANG_MERKEN = 4, 12, 12
_rechnen, _rechnen_sperre = collections.Counter(), threading.Lock()


class Beschaeftigt(Fehler):
    code, status = "bremse", 429


@contextlib.contextmanager
def _dran(konto):
    with _rechnen_sperre:
        if _rechnen[konto] >= RUECKGANG_JE_KONTO or _rechnen.total() >= RUECKGANG_GESAMT:
            raise Beschaeftigt("Lotwise rechnet gerade noch. Versuch es gleich noch einmal.", grund="rueckgang", warten=2)
        _rechnen[konto] += 1
    try:
        yield
    finally:
        with _rechnen_sperre:
            _rechnen[konto] -= 1
            if not _rechnen[konto]:
                del _rechnen[konto]


def _passt(kopf, etag):
    if kopf is None:
        return False
    return any(t.strip().removeprefix("W/") in (etag, "*") for t in kopf.split(","))


def _platz(con):
    """Ein sehr großer Bestand braucht beim Rechnen rund 5 KiB je Buchung; er wartet dafür wie ein großer Import (lotwise/plaetze.py)."""
    n = con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    return plaetze.platz(1 if n <= 15_000 else plaetze.GROSS, aufraeumen=True) if n > GROSSER_BESTAND else contextlib.nullcontext()


@router.get("/api/depot")
async def depot(request: Request, konfig=Depends(konfiguration), nutzer_=Depends(nutzer)):
    """Was gemerkt ist, kommt sofort. Gerechnet wird je Konto in einem einzigen eigenen Thread: Ein großer Bestand wartet dabei auf seinen Platz,
    und die übrigen Anfragen des Kontos (viele Tabs) warten ohne Thread und bekommen danach das Gemerkte."""
    return await run_in_threadpool(_depot, request, konfig, nutzer_) or await abbrechbar(
        request, nutzer_.id, _depot, request, konfig, nutzer_, True, grenze=faeden(request.app, nutzer_.id, "depot", 1))


def _depot(request, konfig, nutzer_, rechnen=False):
    """Die Antwort; None, wenn dafür erst gerechnet werden muss und rechnen es nicht erlaubt."""
    with contextlib.contextmanager(lesend)(request) as con:
        return _depot_aus(con, request, konfig, nutzer_, rechnen)


def _depot_aus(con, request, konfig, nutzer_, rechnen):
    """Zwischenspeicher und ETag je Nutzer: ein ETag eines anderen Kontos passt nie (gleicher Browser nach Kontowechsel)."""
    speicher = request.app.state.depot_json
    heute = konfig.heute
    etag = depot_json.etag(db.datenstand(con), konfig.version, nutzer_.id, heute)
    kopf = {"ETag": etag, "Cache-Control": "no-store", "Vary": "Cookie"}
    if _passt(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=kopf)
    fertig = speicher.get(nutzer_.id)
    if fertig is None or fertig[0] != etag:
        if not rechnen:
            return None
        with _platz(con), request.app.state.depot_json_sperre:      # über alle Konten eine nach der anderen: Der Speicher reicht für eine
            fertig = speicher[nutzer_.id] = depot_json.antwort(con, konfig.version, nutzer_.id, heute)
    return Response(fertig[1], media_type="application/json",
                    headers={**kopf, "ETag": fertig[0], "Content-Encoding": "gzip", "Vary": "Cookie, Accept-Encoding"})


@router.get("/api/rueckgang")
def rueckgang_vom_hoechststand(request: Request, depot: list[str] | None = Query(None), von: str | None = None, bis: str | None = None,
                               con=Depends(lesend), konfig=Depends(konfiguration), nutzer_=Depends(nutzer)):
    """Dieselbe Rechnung wie die Benachrichtigung depot_rueckgang. Nur das eigene Konto: ein fremdes Depot ist hier so unbekannt wie ein
    erfundenes."""
    if von and von.endswith("-02-29") and not _datum(von):
        von = von[:-5] + "03-01"             # „letzte 12 Monate“ am 29.02.: Den Tag gibt es nicht, gemeint ist wie im Browser der 1. März
    for feld, w in (("von", von), ("bis", bis)):
        if w is not None and not _datum(w):
            raise Regelverstoss("Das Datum ist ungültig.", {feld: "JJJJ-MM-TT"})
    heute = konfig.heute
    if von and von > min(bis or heute, heute):
        raise Regelverstoss("Der Zeitraum ist leer.", {"von": "liegt nach dem Ende"})
    depots = tuple(sorted(set(depot or ())))
    if set(depots) - {r[0] for r in con.execute("SELECT id FROM depot")}:
        raise Regelverstoss("Dieses Depot gibt es nicht.", {"depot": "unbekannt"})
    stamm = depot_json.etag(db.datenstand(con), konfig.version, nutzer_.id, heute)
    st = request.app.state
    merk = st.rueckgang.get(nutzer_.id)
    r = merk[1].get(depots) if merk and merk[0] == stamm else None
    if r is None:
        with _dran((id(st), nutzer_.id)), st.rueckgang_sperren.setdefault(nutzer_.id, threading.Lock()):      # je Konto wartet höchstens eine auf die gemeinsame Sperre
            # teuer wie /api/depot: nie zwei davon zugleich (Speicher); ein sehr großer Bestand wartet auf seinen Platz
            with plaetze.fuer(nutzer_.id), _platz(con), st.depot_json_sperre:
                stamm = depot_json.etag(db.datenstand(con), konfig.version, nutzer_.id, heute)       # inzwischen kann geschrieben worden sein
                merk = st.rueckgang.get(nutzer_.id)
                if merk is None or merk[0] != stamm:
                    merk = st.rueckgang[nutzer_.id] = (stamm, {})
                r = merk[1].get(depots)                # gleiche Anfragen rechnen einmal
                if r is None:
                    r = rueckgang.reihe(con, depots, heute)
                    while len(merk[1]) >= RUECKGANG_MERKEN:
                        del merk[1][next(iter(merk[1]))]
                    merk[1][depots] = r
    return JSONResponse(rueckgang.ausschnitt(r, von, bis), headers={"Cache-Control": "no-store", "Vary": "Cookie"})

"""Ein Fehler-Handler für alles, Antwortformat nach api_formate.md 0.

Fachliche Fehler (kern.buchen.Fehler) gehen mit ihrem Code und Status hinaus. Alles andere: 500 bzw. 503 (Datenbank belegt
oder voll) mit `kennung`; ins Log kommen nur Fehlerklasse und Kennnummer, nie Werte, str(e) oder Traceback."""
import logging
import secrets
import sqlite3

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from lotwise.db import NeuereDatenbank, NichtGeoeffnet
from lotwise.kern.buchen import Fehler
from lotwise.web import stoerungen
from lotwise.web.schutz import ZuGross

log = logging.getLogger("lotwise.web")
BELEGT = ("SQLITE_BUSY", "SQLITE_LOCKED", "SQLITE_FULL", "SQLITE_READONLY", "SQLITE_IOERR")


def antwort(status, code, text, **mehr):
    return JSONResponse({"fehler": {"code": code, "text": text, **mehr}}, status_code=status)


def intern(e, status=500):
    kennung = secrets.token_hex(4)
    e.depot_kennung = kennung
    log.error("fehler klasse=%s kennung=%s status=%d", type(e).__name__, kennung, status)
    text = "Datenbank gerade nicht verfügbar." if status == 503 else "Fehler im Server."
    return antwort(status, "intern", text, kennung=kennung)


async def _fachlich(request, e: Fehler):
    if e.status >= 500:
        return intern(e)
    kopf = {"Retry-After": str(e.daten["warten"])} if e.status == 429 and e.daten.get("warten") else None
    return JSONResponse(e.als_json(), status_code=e.status, headers=kopf)


async def _ungueltig(request, e):
    # FastAPI hängt die Eingabewerte an; die gehen weder hinaus noch ins Log
    return antwort(400, "ungueltig", "Anfrage ungültig.")


async def _http(request, e: HTTPException):
    if e.status_code == 404:
        return antwort(404, "nicht_gefunden", "Nicht gefunden.")
    return antwort(e.status_code, "ungueltig", "Anfrage ungültig.")


async def _datenbank(request, e: sqlite3.Error):
    return intern(e, 503 if getattr(e, "sqlite_errorname", "") in BELEGT else 500)


async def _daten_neuer(request, e: NeuereDatenbank):
    log.error("konto nicht geoeffnet grund=%s", e)      # Text aus unserem Code, ohne Werte
    return antwort(503, "daten_neuer", "Deine Daten stammen aus einer neueren Lotwise-Version und bleiben deshalb geschlossen. "
                                       "Wer Lotwise betreibt, muss wieder die neuere Version starten.", stoerungen=_stoerungen(request))


def _stoerungen(request):
    return stoerungen.liste(request.app, request.scope.get("depot_nutzer"))


async def _nicht_geoeffnet(request, e: NichtGeoeffnet):
    log.error("konto nicht geoeffnet grund=%s", e)
    return antwort(503, "nicht_geoeffnet", "Dein Depot lässt sich gerade nicht öffnen, zum Beispiel weil nach einem Update der Umbau der "
                                           "Datenbank gescheitert ist. Lotwise versucht es von selbst wieder. Bleibt es dabei: Wer Lotwise "
                                           "betreibt, findet den Grund im Log.", stoerungen=_stoerungen(request))


async def _sonst(request, e: Exception):
    if isinstance(e, ZuGross):
        e.depot_kennung = "-"            # Schutz antwortet 413
        return antwort(413, "ungueltig", "Anfrage zu groß.")
    return intern(e)


def einrichten(app):
    app.add_exception_handler(Fehler, _fachlich)
    app.add_exception_handler(RequestValidationError, _ungueltig)
    app.add_exception_handler(HTTPException, _http)
    app.add_exception_handler(sqlite3.Error, _datenbank)
    app.add_exception_handler(NeuereDatenbank, _daten_neuer)
    app.add_exception_handler(NichtGeoeffnet, _nicht_geoeffnet)
    app.add_exception_handler(Exception, _sonst)


async def fangnetz(app, scope, receive, send):
    """Starlette reicht unerwartete Fehler nach der 500-Antwort weiter; uvicorn würde sie mit Traceback loggen.
    Hier enden sie: schon beantwortete still, alle anderen mit Klasse und Kennnummer."""
    try:
        await app(scope, receive, send)
    except Exception as e:
        if getattr(e, "depot_kennung", None) is None:
            log.error("fehler klasse=%s kennung=%s", type(e).__name__, secrets.token_hex(4))

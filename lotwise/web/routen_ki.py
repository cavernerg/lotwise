"""Einstellungen › MCP (api_formate.md 19): Schalter, geheime Angaben, Zugangsschlüssel. Die Werkzeuge selbst liegen unter
/mcp (lotwise/ki/server.py) und sind mit einem Schlüssel erreichbar, nie mit einer Browser-Sitzung; hier ist es umgekehrt."""
from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import Response

from lotwise import konten as K
from lotwise.kern.buchen import NichtGefunden, Ungueltig
from lotwise.ki import anleitungen, desktop, protokoll, zugang
from lotwise.ki.rahmen import WERKZEUGE
from lotwise.web.app import lesend, nutzer
from lotwise.web.eingaben import Nummer
from lotwise.web.routen_anmeldung import _aendern_erlaubt, _bool, _k, _konto_id

router = APIRouter()


def _stand(request, i):
    k, konfig = _k(request), request.app.state.konfig
    return {**zugang.einstellung(k, i), "schluessel": zugang.liste(k, i), "adresse": konfig.basis_url + "/mcp",
            "server_aus": not konfig.ki, "https": konfig.basis_url.startswith("https://"),
            "anleitungen": [{"name": a.name, "titel": a.titel} for a in anleitungen.alle()],
            "tage_vorgabe": zugang.TAGE_VORGABE, "tage_max": zugang.TAGE_MAX}


@router.get("/api/ki")
def lesen(request: Request, n=Depends(nutzer)):
    return _stand(request, _konto_id(n))


@router.get("/api/ki/anleitungen/{name}.zip")
def anleitung(name: str, n=Depends(nutzer)):
    """Eine Arbeitsanleitung zum Hochladen in das KI-Programm."""
    if (daten := anleitungen.als_zip(name)) is None:
        raise NichtGefunden("Diese Anleitung gibt es nicht.")
    return Response(daten, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


@router.get("/api/ki/lotwise.mcpb")
def erweiterung(request: Request, n=Depends(nutzer)):
    """Erweiterung für die Desktop-App mit der Adresse dieses Servers, ohne Schlüssel."""
    konfig = request.app.state.konfig
    return Response(desktop.paket(konfig.basis_url, konfig.version), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="lotwise.mcpb"'})


@router.get("/api/ki/protokoll")
def protokoll_(ab: Nummer = 0, con=Depends(lesend)):
    """Was KI-Programme geändert haben, neueste zuerst, 50 je Seite."""
    r = protokoll.liste(con, max(0, ab))
    return {**r, "vorgaenge": [{**v, "titel": WERKZEUGE[v["werkzeug"]].titel if v["werkzeug"] in WERKZEUGE else v["werkzeug"]} for v in r["vorgaenge"]]}


@router.put("/api/ki")
def einstellen(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    i, geheim = _konto_id(n), daten.get("geheim")
    if geheim is not None and (not isinstance(geheim, list) or not all(isinstance(z, str) for z in geheim)):
        raise Ungueltig("geheim als Liste von Texten erwartet")
    zugang.einstellen(_k(request), i, erlaubt=_bool(daten, "erlaubt"), geheim=geheim)
    return _stand(request, i)


@router.post("/api/ki/schluessel")
async def anlegen(request: Request, daten: dict = Body(...), n=Depends(nutzer)):
    return await K.im_rechner(_anlegen, request, daten, _konto_id(n))


def _anlegen(request, daten, i):
    """Ein Schlüssel ersetzt die Anmeldung auf Dauer: derselbe Nachweis wie für einen neuen Anmeldeweg."""
    _aendern_erlaubt(request, i, daten)
    k = _k(request)
    werte = {f: daten[f] for f in ("recht", "betraege", "tage", "ohne_rueckweg") if daten.get(f) is not None}
    nr, klartext = zugang.anlegen(k, i, daten.get("name"), **werte)
    return {"klartext": klartext, "schluessel": next(z for z in zugang.liste(k, i) if z["id"] == nr)}


@router.put("/api/ki/schluessel/{zugang_id}")
async def aendern(request: Request, zugang_id: Nummer, daten: dict = Body(...), n=Depends(nutzer)):
    return await K.im_rechner(_aendern, request, zugang_id, daten, _konto_id(n))


def _aendern(request, zugang_id, daten, i):
    if daten.get("betraege") != "verborgen":            # mehr zeigen: mit Nachweis; verbergen geht immer
        _aendern_erlaubt(request, i, daten)
    zugang.aendern(_k(request), i, zugang_id, daten.get("betraege"))
    return {"schluessel": next(z for z in zugang.liste(_k(request), i) if z["id"] == zugang_id)}


@router.delete("/api/ki/schluessel")
def alle_widerrufen(request: Request, n=Depends(nutzer)):
    i = _konto_id(n)
    zugang.alle_widerrufen(_k(request), i)
    return _stand(request, i)


@router.delete("/api/ki/schluessel/{zugang_id}")
def widerrufen(request: Request, zugang_id: Nummer, n=Depends(nutzer)):
    i = _konto_id(n)
    zugang.widerrufen(_k(request), i, zugang_id)
    return _stand(request, i)

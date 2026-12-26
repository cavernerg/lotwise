"""Vergleichsindizes (api_formate.md 3a): Liste und Standard. Eine eigene Kennung wird über die Kursquelle gesucht, ohne die
Schreibsperre zu halten (Netz); geschrieben wird danach in einem Schreibvorgang. Das Netz kommt aus app.state.netz (Tests)."""
import re

from fastapi import APIRouter, Body, Depends, Request

from lotwise import db
from lotwise.kern.buchen import Regelverstoss, Ungueltig
from lotwise.kurse import indizes, quellen
from lotwise.web.app import lesend, nutzer, oeffne, schreibsperre

router = APIRouter()
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
WKN = re.compile(r"[A-Z0-9]{6}")


@router.get("/api/indizes")
def liste(con=Depends(lesend)):
    aus = indizes.liste(con)
    return {"indizes": aus, "anzahl": len(aus)}


@router.put("/api/indizes/standard")
def standard(request: Request, daten: dict = Body(...), nutzer_=Depends(nutzer)):
    genannt = [k for k in ("schluessel", "isin", "wkn") if daten.get(k) is not None]
    if len(genannt) != 1 or not isinstance(daten[genannt[0]], str):
        raise Ungueltig("genau eines von schluessel, isin, wkn als Text erwartet")
    feld = genannt[0]
    wert = daten[feld].strip() if feld == "schluessel" else daten[feld].strip().upper()
    if feld == "isin" and not ISIN.fullmatch(wert) or feld == "wkn" and not WKN.fullmatch(wert):
        raise Regelverstoss("Kennung ungültig.", {feld: "ISIN mit 12 Zeichen" if feld == "isin" else "WKN mit 6 Zeichen"})
    con = oeffne(request.app, nutzer_)
    try:
        schluessel = wert if feld == "schluessel" else indizes.vorhanden(con, wert)
        if schluessel is None:              # eigene Kennung: erst suchen (Netz, ohne Sperre), dann in einem Schritt anlegen
            gefunden = indizes.suchen(wert, getattr(request.app.state, "netz", quellen.holen))
            with schreibsperre(request.app, nutzer_):
                schluessel = indizes.vorhanden(con, wert) or indizes.eigener(con, wert, gefunden)
                indizes.standard_setzen(con, schluessel)
        else:
            with schreibsperre(request.app, nutzer_):
                indizes.standard_setzen(con, schluessel)
        aus = indizes.liste(con)
        return {"indizes": aus, "anzahl": len(aus), "datenstand": db.datenstand(con)}
    finally:
        con.close()

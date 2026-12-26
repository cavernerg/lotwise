"""GET/PUT /api/einstellungen (api_formate.md 10). Einzige Einstellung bisher: verbrauchsfolge."""
import json

from fastapi import APIRouter, Body, Depends

from lotwise import db
from lotwise.kern.ableitung import FOLGEN
from lotwise.kern.buchen import Regelverstoss, Ungueltig
from lotwise.web.app import lesend, schreibend

router = APIRouter()
STANDARD = {"verbrauchsfolge": "fifo"}


def _alle(con):
    return {k: db.einstellung(con, k, v) for k, v in STANDARD.items()}


@router.get("/api/einstellungen")
def lesen(con=Depends(lesend)):
    return {"einstellungen": _alle(con)}


@router.put("/api/einstellungen")
def aendern(daten: dict = Body(...), con=Depends(schreibend)):
    neu = daten.get("einstellungen")
    if not isinstance(neu, dict):
        raise Ungueltig("einstellungen als Objekt erwartet")
    fehler = {k: "unbekannte Einstellung" for k in neu if k not in STANDARD}
    if "verbrauchsfolge" in neu and neu["verbrauchsfolge"] not in FOLGEN:
        fehler["verbrauchsfolge"] = "erlaubt: " + ", ".join(FOLGEN)
    if fehler:
        raise Regelverstoss("Einstellung nicht möglich.", fehler)

    def fn(c):
        for k, v in neu.items():
            c.execute("INSERT INTO einstellung VALUES (?, ?) ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert", (k, json.dumps(v)))
    db.schreibe(con, fn)
    return {"einstellungen": _alle(con), "datenstand": db.datenstand(con)}

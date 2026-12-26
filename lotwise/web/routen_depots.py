"""Depots (api_formate 16): Liste mit Namen, gekürzten Nummern und Zahl der Buchungen, Name ändern, leeres Depot löschen.
Auch Depots ohne Buchung erscheinen, damit sich ihnen Nummern zuordnen lassen."""
import json

from fastapi import APIRouter, Body, Depends

from lotwise import db
from lotwise.einlesen import depots
from lotwise.kern.buchen import DEPOTNAME_MAX, Konflikt, NichtGefunden, Regelverstoss
from lotwise.web.app import lesend, schreibend

router = APIRouter()
NAME_MAX = DEPOTNAME_MAX


def _depot(con, did):
    r = con.execute("SELECT id, name, bank_nummern FROM depot WHERE id = ?", (did,)).fetchone()
    if r is None:
        raise NichtGefunden("Depot nicht gefunden")
    nummern = json.loads(r["bank_nummern"])
    konten = [k for k, d in db.einstellung(con, "verrechnungskonten", {}).items() if d == did]
    return {"id": r["id"], "name": r["name"], "nummern": [depots.maskiert(n) for n in nummern],
            "konten": [depots.kontoname(con, k) for k in konten],
            "buchungen": con.execute("SELECT count(*) FROM buchung WHERE depot_id = ? AND aktiv = 1", (did,)).fetchone()[0]}


@router.get("/api/depots")
def liste(con=Depends(lesend)):
    aus = [_depot(con, r[0]) for r in con.execute("SELECT id FROM depot ORDER BY id")]
    return {"depots": aus, "anzahl": len(aus)}


@router.put("/api/depots/{depot_id}")
def umbenennen(depot_id: str, daten: dict = Body(...), con=Depends(schreibend)):
    name = daten.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > NAME_MAX:
        raise Regelverstoss("Name fehlt oder ist zu lang.", {"name": f"1 bis {NAME_MAX} Zeichen"})
    _depot(con, depot_id)
    db.schreibe(con, lambda c: c.execute("UPDATE depot SET name = ? WHERE id = ?", (name.strip(), depot_id)))
    return {"depot": _depot(con, depot_id), "datenstand": db.datenstand(con)}


@router.delete("/api/depots/{depot_id}")
def loeschen(depot_id: str, con=Depends(schreibend)):
    d = _depot(con, depot_id)
    if d["nummern"] or d["konten"]:
        raise Konflikt("Dem Depot sind noch Nummern zugeordnet; zuerst die Zuordnungen ändern.", grund="depot_mit_nummern")
    if con.execute("SELECT 1 FROM buchung WHERE depot_id = ?", (depot_id,)).fetchone() or \
            con.execute("SELECT 1 FROM bestand_bank WHERE depot_id = ?", (depot_id,)).fetchone():
        raise Konflikt("Im Depot stehen Buchungen (auch zurückgenommene); es wird nicht gelöscht.", grund="depot_mit_buchungen")
    if con.execute("SELECT count(*) FROM depot").fetchone()[0] <= 1:
        raise Konflikt("Das letzte Depot bleibt.", grund="letztes_depot")
    try:
        db.schreibe(con, lambda c: c.execute("DELETE FROM depot WHERE id = ?", (depot_id,)))
    except Exception as e:     # noch eine andere Tabelle verweist darauf (Fremdschlüssel)
        if type(e).__name__ != "IntegrityError":
            raise
        raise Konflikt("Das Depot wird noch verwendet.", grund="depot_verwendet") from None
    return {"geloescht": depot_id, "datenstand": db.datenstand(con)}

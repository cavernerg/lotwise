"""Einzahlungen und Auszahlungen von Hand (api_formate.md 17). Prüfen, Ablegen und Verlauf macht einlesen.kontobuchungen; hier nur Form
und Transport. In den Listen der Kontobewegungen stehen sie von selbst (routen_bewegungen)."""
from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from lotwise import db
from lotwise.einlesen import kontobuchungen as kbu
from lotwise.kern.buchen import Ungueltig
from lotwise.ki import protokoll
from lotwise.web.app import lesend, schreibend
from lotwise.web.eingaben import Nummer
from lotwise.web.routen_bewegungen import seite
from lotwise.web.routen_buchungen import _grund, _objekt

router = APIRouter()
AKTIV = {"1": "aktiv = 1", "0": "aktiv = 0", "alle": "1"}


def _antwort(con, i, **mehr):
    return {"buchung": {**kbu.als_api(con, i), "ki": protokoll.zu(con, "kontobuchung", i)}, **mehr, "datenstand": db.datenstand(con)}


def _zahl(daten, name):
    v = (daten or {}).get(name)
    if isinstance(v, bool) or not isinstance(v, int):
        raise Ungueltig(f"{name} als Zahl erwartet")
    return v


def _trotzdem(daten) -> bool:
    v = daten.get("trotzdem", False)
    if not isinstance(v, bool):
        raise Ungueltig("trotzdem: ja oder nein")
    return v


@router.get("/api/kontobuchungen")
def liste(aktiv: str = "1", ab: str | None = None, je_seite: str | None = None, con=Depends(lesend)):
    """Seiten und Marke wie bei /api/bewegungen, die neueste zuerst."""
    if aktiv not in AKTIV:
        raise Ungueltig("aktiv: 1, 0 oder alle")
    _, je, marke = seite({"ab": ab, "je_seite": je_seite})
    (anzahl,) = con.execute(f"SELECT count(*) FROM kontobuchung WHERE {AKTIV[aktiv]}").fetchone()
    rows = con.execute(f"SELECT id, datum FROM kontobuchung WHERE {AKTIV[aktiv]} {'AND (datum, id) < (?, ?)' if marke else ''} "
                       "ORDER BY datum DESC, id DESC LIMIT ?", (*((marke[1], int(marke[2])) if marke else ()), je + 1)).fetchall()
    weiter = f"{rows[je - 1]['datum']}.{rows[je - 1]['id']}" if len(rows) > je else None
    return {"buchungen": kbu.viele_als_api(con, [r["id"] for r in rows[:je]]), "anzahl": anzahl, "weiter": weiter}


@router.get("/api/kontobuchungen/{nummer}")
def einzeln(nummer: Nummer, con=Depends(lesend)):
    return _antwort(con, nummer)


@router.post("/api/kontobuchungen")
def anlegen(daten: dict = Body(...), con=Depends(schreibend)):
    i = kbu.anlegen(con, _objekt(daten, "buchung"), trotzdem=_trotzdem(daten), depot_neu=daten.get("depot_neu"),
                    datenstand=_zahl(daten, "datenstand") if daten.get("datenstand") is not None else None)
    return JSONResponse(_antwort(con, i), status_code=201)


@router.post("/api/kontobuchungen/{nummer}/korrekturen")
def aendern(nummer: Nummer, daten: dict = Body(...), con=Depends(schreibend)):
    v = kbu.aendern(con, nummer, _objekt(daten, "aenderungen"), _grund(daten), trotzdem=_trotzdem(daten))
    return _antwort(con, nummer, verlauf=v)


@router.delete("/api/kontobuchungen/{nummer}")
def ausser_kraft(nummer: Nummer, daten: dict | None = Body(None), con=Depends(schreibend)):
    v = kbu.ausser_kraft(con, nummer, _grund(daten))
    return _antwort(con, nummer, verlauf=v)


@router.post("/api/kontobuchungen/{nummer}/ruecknahme")
def ruecknahme(nummer: Nummer, daten: dict = Body(...), con=Depends(schreibend)):
    """Eine Änderung zurücknehmen: {"verlauf": Nummer aus der Antwort oder dem Verlauf, "grund", "trotzdem",
    "weitere": [{"id", "verlauf"}], was dieselbe Antwort an anderen Buchungen geändert hat}."""
    mit = daten.get("weitere") or []
    if not isinstance(mit, list) or len(mit) > 50 or not all(isinstance(x, dict) for x in mit):
        raise Ungueltig("weitere als Liste erwartet")
    v = kbu.zuruecknehmen(con, nummer, _zahl(daten, "verlauf"), _grund(daten), trotzdem=_trotzdem(daten), weitere=[(_zahl(x, "id"), _zahl(x, "verlauf")) for x in mit])
    return _antwort(con, nummer, verlauf=v)

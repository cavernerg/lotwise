"""Kurse (api_formate.md 8): Rohwerte lesen, Handkurs eintragen und löschen. Rechnen und Holen macht lotwise.kurse.*.
Dazu `unbekannt`: die 404-Antwort von GET /api/papiere/{isin} mit Stammdaten-Vorschlag (api_formate.md 7).
Das Netz kommt aus app.state.netz (Tests spritzen es ein), sonst quellen.holen."""
import datetime as dt
import re

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse

from lotwise import db
from lotwise.kern import buchen
from lotwise.kern.buchen import NichtGefunden, Regelverstoss, Ungueltig
from lotwise.kurse import quellen, regeln, stammdaten
from lotwise.waehrung import notierung
from lotwise.web.app import konfiguration, lesend, schreibend

router = APIRouter()
FRUEHESTENS = "1970-01-01"      # Handkurse davor sind Tippfehler (Jahr 0202, 1026)
SPALTEN = "datum, quelle, kurs, roh, waehrung, status, grund"
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")


def _pid(con, isin):
    pid = buchen.papier_id(con, isin, index=True) if isinstance(isin, str) else None
    if pid is None:
        raise NichtGefunden("Papier nicht gefunden")
    return pid


def _api(isin, r):
    return {"isin": isin, **dict(r)}


@router.get("/api/kurse")
def kurse(isin: str, von: str = "0000-00-00", bis: str = "9999-99-99", con=Depends(lesend)):
    pid = _pid(con, isin)
    heute = con.execute("SELECT isin FROM papier WHERE id = ?", (pid,)).fetchone()[0]
    zeilen = [_api(heute, r) for r in con.execute(f"SELECT {SPALTEN} FROM kurs WHERE papier_id = ? AND datum BETWEEN ? AND ? "
                                                  "ORDER BY datum, quelle", (pid, von, bis))]
    return {"kurse": zeilen, "anzahl": len(zeilen)}


def _datum(v):
    try:
        return isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) and dt.date.fromisoformat(v) and True
    except ValueError:
        return False


@router.post("/api/kurse")
def handkurs(daten: dict = Body(...), con=Depends(schreibend), konfig=Depends(konfiguration)):
    k, grund = daten.get("kurs"), daten.get("grund")
    if not isinstance(k, dict) or not (grund is None or isinstance(grund, str)):
        raise Ungueltig("kurs als Objekt erwartet")
    pid = _pid(con, k.get("isin"))
    waehrung = k.get("waehrung") or con.execute("SELECT waehrung FROM papier WHERE id = ?", (pid,)).fetchone()[0]
    fehler = {}
    if not _datum(k.get("datum")):
        fehler["datum"] = "Datum als JJJJ-MM-TT"
    elif not FRUEHESTENS <= k["datum"] <= konfig.heute:   # ein Kurs in der Zukunft schöbe den Stand des ganzen Depots dorthin
        fehler["datum"] = "frühestens 1970, höchstens heute"
    wert = k.get("kurs")
    if not regeln.handkurs_ok(wert):
        fehler["kurs"] = "Zahl größer 0"
    if not notierung(waehrung):
        fehler["waehrung"] = "Währungskürzel wie EUR"
    fehler.update({f: "unbekanntes Feld" for f in k if f not in ("isin", "datum", "kurs", "waehrung")})
    if fehler:
        raise Regelverstoss("Kurs unvollständig oder falsch.", fehler)
    grund = buchen.grund_text(grund)

    def fn(c):   # ein Handkurs je Tag; ein neuer ersetzt den alten (Rückfrage bei großer Abweichung macht die Oberfläche)
        c.execute("""INSERT OR REPLACE INTO kurs(papier_id, datum, quelle, kurs, waehrung, status, grund)
                     VALUES (?,?, 'hand', ?,?, 'ok', ?)""", (pid, k["datum"], float(wert), waehrung, grund))
    db.schreibe(con, fn)
    isin = con.execute("SELECT isin FROM papier WHERE id = ?", (pid,)).fetchone()[0]
    r = con.execute(f"SELECT {SPALTEN} FROM kurs WHERE papier_id = ? AND datum = ? AND quelle = 'hand'", (pid, k["datum"])).fetchone()
    return JSONResponse({"kurs": _api(isin, r), "datenstand": db.datenstand(con)}, status_code=201)


@router.delete("/api/kurse")
def handkurs_loeschen(isin: str, datum: str, con=Depends(schreibend)):
    """Nur Kurse der Quelle „hand“; das Datum wird nicht geprüft, damit auch ein früher vertipptes (2062) wieder weggeht."""
    pid = _pid(con, isin)

    def fn(c):
        if not c.execute("DELETE FROM kurs WHERE papier_id = ? AND datum = ? AND quelle = 'hand'", (pid, datum)).rowcount:
            raise NichtGefunden("Kein Kurs von Hand an diesem Tag")
    db.schreibe(con, fn)
    return {"geloescht": {"isin": isin, "datum": datum}, "datenstand": db.datenstand(con)}


def unbekannt(request: Request, isin, con=None):
    """404 für eine unbekannte Kennung; sieht sie wie eine ISIN oder WKN aus, mit Vorschlag aus der Yahoo-Suche (nur ISIN bzw.
    WKN geht hinaus). Bankname, WKN und Kurswährung der wartenden Belege holt der Server selbst aus der Frage (con)."""
    from lotwise.einlesen import papiervorschlag
    aus = NichtGefunden("Papier nicht gefunden").als_json()
    if isinstance(isin, str) and (ISIN.fullmatch(isin) or papiervorschlag.WKN.fullmatch(isin)):
        b = papiervorschlag.aus_belegen(con, isin) if con is not None else {}
        v = stammdaten.vorschlag(isin, getattr(request.app.state, "netz", quellen.holen), bankname=b.get("bankname"),
                                 beleg_waehrung=b.get("beleg_waehrung"))
        if v.get("recht") and con is not None:
            v["stammpapier"] = papiervorschlag.stammpapier(con, b.get("bankname"))
        aus["vorschlag"] = {k: x for k, x in v.items() if k != "isin"}   # die Anfrage nennt sie; nichts zurückspiegeln
    return JSONResponse(aus, status_code=404)

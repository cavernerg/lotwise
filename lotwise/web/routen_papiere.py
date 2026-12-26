"""Papiere (api_formate.md 7). Der Stammdaten-Vorschlag bei unbekannter ISIN steht in routen_kurse."""
import sqlite3

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse

from lotwise import db
from lotwise.einlesen import papier_selbst
from lotwise.kern import buchen
from lotwise.kern.ableitung import ableiten
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss, Ungueltig
from lotwise.kern.regeln import TEXT_LAENGE, zu_lang
from lotwise.kurse import splits, stammdaten
from lotwise.web import routen_kurse
from lotwise.web.app import lesend, schreibend

router = APIRouter()
FELDER = ("isin", "wkn", "bankname", "name", "land", "art", "anlageklasse", "branche", "basiswert", "waehrung", "kursquelle",
          "symbol", "boerse", "ist_index", "notiz")
NEU_ERLAUBT = set(FELDER) - {"ist_index"}
KENNUNG_TYPEN = ("isin", "wkn", "symbol", "anrecht", "name")
NUTZBAR = "('ok','korrigiert','vorlaeufig')"
FESTE_LISTEN = ("art", "anlageklasse")   # land und branche: Vorschlagslisten, freie Eingabe erlaubt (andere Nutzer haben andere Papiere)


def auswahl_fehler(felder):
    return stammdaten.pruefe({k: v for k, v in felder.items() if k in FESTE_LISTEN})


def papier_api(con, pid):
    r = con.execute(f"SELECT {','.join(FELDER)} FROM papier WHERE id = ?", (pid,)).fetchone()
    return {**dict(r), "ist_index": bool(r["ist_index"])}


def _kursstand(con, pid):
    r = con.execute(f"SELECT datum, quelle FROM kurs WHERE papier_id = ? AND status IN {NUTZBAR} ORDER BY datum DESC, quelle LIMIT 1",
                    (pid,)).fetchone()
    return dict(r) if r else None


def _bestaende(con):
    """Bestand in heutiger Stückelung je ISIN (Summe der Tranchenreste)."""
    aus = {}
    for t in ableiten(con, buchen.kein_kurs).tranchen:
        aus[t["isin"]] = aus.get(t["isin"], 0) + t["rest"]
    return aus


def _pid(con, isin):
    pid = buchen.papier_id(con, isin, index=True)
    if pid is None:
        raise NichtGefunden("Papier nicht gefunden")
    return pid


@router.get("/api/papiere")
def liste(q: str | None = None, con=Depends(lesend)):
    sql, args = f"SELECT id, isin FROM papier p WHERE isin NOT LIKE 'IDX-%' AND NOT {buchen.AUFGEGANGEN}", []     # Vergleichsindizes: GET /api/indizes
    if q:
        m = f"%{q.lower()}%"
        sql += """ AND (lower(isin) LIKE ? OR lower(coalesce(wkn,'')) LIKE ? OR lower(name) LIKE ?
                   OR EXISTS (SELECT 1 FROM papier_kennung k WHERE k.papier_id = p.id AND lower(k.kennung) LIKE ?))"""
        args = [m] * 4
    bestand, neu = _bestaende(con), papier_selbst.ungeprueft(con)
    papiere = [{**papier_api(con, pid), "bestand": bestand.get(isin, 0), "kursstand": _kursstand(con, pid), "ungeprueft": pid in neu}
               for pid, isin in con.execute(sql + " ORDER BY isin", args).fetchall()]
    return {"papiere": papiere, "anzahl": len(papiere)}


@router.get("/api/papiere/{isin}")
def einzeln(isin: str, request: Request, con=Depends(lesend)):
    pid = buchen.papier_id(con, isin, index=True)
    if pid is None:
        return routen_kurse.unbekannt(request, isin, con)   # 404 mit Stammdaten-Vorschlag
    p = papier_api(con, pid)
    kennungen = [dict(r) for r in con.execute("SELECT kennung, typ, gueltig_bis FROM papier_kennung WHERE papier_id = ? ORDER BY typ, kennung",
                                              (pid,))]
    selbst = splits.von_selbst(con)
    gebucht = [{"datum": r[0], "z": r[1], "n": r[2], **({"von_selbst": selbst[r[3]]} if r[3] in selbst else {})} for r in con.execute(
        "SELECT datum, verh_z, verh_n, id FROM buchung WHERE art = 'split' AND aktiv = 1 AND papier_id = ? ORDER BY datum, id", (pid,))]
    return {"papier": p, "kennungen": kennungen, "splits": gebucht, "kursstand": _kursstand(con, pid),
            "bestand": _bestaende(con).get(p["isin"], 0), "ungeprueft": pid in papier_selbst.ungeprueft(con),
            "zusammengefuehrt": papier_selbst.aufgegangen_in(con, pid), "handkurse": papier_selbst.handkurse(con, pid)}


@router.post("/api/papiere/bestaetigen")
def bestaetigen(daten: dict = Body(...), con=Depends(schreibend)):
    """Stammdaten von selbst angelegter Papiere als durchgesehen vermerken: {"isins": [...], "bestaetigt": true | false}."""
    isins, bestaetigt = daten.get("isins"), daten.get("bestaetigt", True)
    if not isinstance(isins, list) or not 1 <= len(isins) <= 1000 or not all(isinstance(i, str) for i in isins) or not isinstance(bestaetigt, bool):
        raise Ungueltig("isins als Liste von 1 bis 1000 Kennungen erwartet")
    n = papier_selbst.bestaetigen(con, isins, bestaetigt)
    return {"geaendert": n, "datenstand": db.datenstand(con)}


@router.post("/api/papiere/{isin}/zusammenfuehren")
def zusammenfuehren(isin: str, daten: dict = Body(...), con=Depends(schreibend)):
    """`isin` ist dasselbe Papier wie {"mit": ISIN}: dessen Buchungen, Depotauszüge und Kennungen gehen dorthin."""
    mit, grund = daten.get("mit"), daten.get("grund")
    if not isinstance(mit, str) or not (grund is None or isinstance(grund, str)):
        raise Ungueltig("mit als Text erwartet")
    r = papier_selbst.zusammenfuehren(con, isin, mit, grund)
    return {**r, "datenstand": db.datenstand(con)}


@router.post("/api/papiere/{isin}/trennen")
def trennen(isin: str, con=Depends(schreibend)):
    """Ein Zusammenführen zurücknehmen; isin ist die Kennung des aufgegangenen Papiers."""
    r = papier_selbst.trennen(con, isin)
    return {**r, "datenstand": db.datenstand(con)}


@router.put("/api/papiere/{isin}")
def aendern(isin: str, daten: dict = Body(...), con=Depends(schreibend)):
    felder, kennungen, grund = daten.get("felder") or {}, daten.get("kennungen_neu") or [], daten.get("grund")
    if not isinstance(felder, dict) or not isinstance(kennungen, list) or not (grund is None or isinstance(grund, str)):
        raise Ungueltig("felder als Objekt, kennungen_neu als Liste erwartet")
    if any(not isinstance(k, dict) or not isinstance(k.get("kennung"), str) or k.get("typ") not in KENNUNG_TYPEN for k in kennungen):
        raise Regelverstoss("Kennung unvollständig oder falsch.", {"kennungen_neu": "kennung und typ (" + ", ".join(KENNUNG_TYPEN) + ")"})
    if any(len(k["kennung"]) > TEXT_LAENGE["name"] for k in kennungen):
        raise Regelverstoss("Kennung zu lang.", {"kennungen_neu": f"höchstens {TEXT_LAENGE['name']} Zeichen"})
    if fehler := auswahl_fehler(felder):
        raise Regelverstoss("Wert außerhalb der Auswahlliste.", fehler)
    pid = _pid(con, isin)

    def fn(c):
        ids = buchen.papier_aendern(c, pid, felder, grund)
        for k in kennungen:
            try:
                c.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?,?,?)", (k["kennung"], k["typ"], pid))
            except sqlite3.IntegrityError:
                raise Konflikt("Kennung ist schon vergeben.") from None
            ids.append(buchen._korrektur(c, "kennung", None, {"kennung": k["kennung"], "typ": k["typ"]},
                                         buchen.grund_text(grund), papier_id=pid))
        return ids
    ids = db.schreibe(con, fn)
    return {"papier": papier_api(con, pid), "korrekturen": ids, "datenstand": db.datenstand(con)}


@router.post("/api/papiere")
def anlegen(daten: dict = Body(...), con=Depends(schreibend)):
    p = daten.get("papier")
    if not isinstance(p, dict):
        raise Ungueltig("papier als Objekt erwartet")
    fehler = {k: "unbekanntes Feld" for k in p if k not in NEU_ERLAUBT}
    fehler.update({k: "Text erwartet" for k, v in p.items() if k in NEU_ERLAUBT and v is not None and not isinstance(v, str)})
    if not p.get("isin"):
        fehler["isin"] = "Pflichtfeld"
    elif "isin" not in fehler:
        fehler.update(stammdaten.kennung_fehler(p["isin"]))
    fehler.update(zu_lang({k: v for k, v in p.items() if k not in fehler}))
    fehler.update(stammdaten.pruefe({k: v for k, v in p.items() if k not in fehler and k in (*FESTE_LISTEN, "waehrung")}))
    if fehler:
        raise Regelverstoss("Papier unvollständig oder falsch.", fehler)
    werte = {"name": p["isin"], "kursquelle": "yahoo" if p.get("symbol") else "hand", **{k: v for k, v in p.items() if v is not None}}

    def fn(c):
        if buchen.papier_id(c, werte["isin"], index=True) is not None:
            raise Konflikt("Papier gibt es schon.")
        try:
            return c.execute(f"INSERT INTO papier({','.join(werte)}) VALUES ({','.join('?' * len(werte))})", list(werte.values())).lastrowid
        except sqlite3.IntegrityError:
            raise Regelverstoss("Papier verletzt eine Regel.", {"papier": "Regel verletzt"}) from None
    pid = db.schreibe(con, fn)
    return JSONResponse({"papier": papier_api(con, pid), "datenstand": db.datenstand(con)}, status_code=201)

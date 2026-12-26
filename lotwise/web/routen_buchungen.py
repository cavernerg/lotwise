"""Buchungen und Korrekturen (api_formate.md 2 und 4). Rechnen und Prüfen macht kern.*; hier nur Form und Transport.
POST /api/buchungen/{id}/belege (Verknüpfen von Hand) braucht die Belegwerte aus dem Extrakt und steht deshalb bei den Dokumenten."""
import datetime as dt
import json

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from lotwise import db
from lotwise.ausgabe.depot_json import reihen
from lotwise.einlesen import buchen_aus_extrakt as bx
from lotwise.kern import buchen, kandidaten, verknuepfen
from lotwise.kern.ableitung import ZUGANG, ableiten
from lotwise.kern.buchen import NichtGefunden, SPALTE_ZU_API, Ungueltig, _api_wert
from lotwise.kern.regeln import regeln_json
from lotwise.ki import protokoll
from lotwise.web.app import lesend, schreibend
from lotwise.web.eingaben import Nummer

router = APIRouter()
NUR_LESEND = ("id", "aktiv", "ersetzt_durch", "stapel_id", "erstellt", "herkunft", "belege", "korrekturen", "quelle", "papier_id")
AKTIV = {"1": "b.aktiv = 1", "0": "b.aktiv = 0", "alle": "1"}


def _objekt(daten, name, pflicht=True):
    v = (daten or {}).get(name)
    if v is None and not pflicht:
        return {}
    if not isinstance(v, dict):
        raise Ungueltig(f"{name} als Objekt erwartet")
    return v


def _grund(daten):
    g = (daten or {}).get("grund")
    if g is not None and not isinstance(g, str):
        raise Ungueltig("grund als Text erwartet")
    return g


def _hand(buchung):
    """Anfrage -> Handeingabe: nur lesende Felder fallen weg (dieselbe Form wie die Antwort), quelle ist immer hand."""
    return {**{k: v for k, v in buchung.items() if k not in NUR_LESEND}, "quelle": "hand"}


def _api(spalte, v):
    if isinstance(v, dict):
        return {SPALTE_ZU_API.get(k, k): (_api(k, x) if k == "werte" else _api_wert(k, x)) for k, x in v.items()}
    return _api_wert(spalte, v)


def korrektur_api(con, r):
    isin = con.execute("SELECT isin FROM papier WHERE id = ?", (r["papier_id"],)).fetchone() if r["papier_id"] else None
    zurueck = con.execute("SELECT id FROM korrektur WHERE nimmt_zurueck = ?", (r["id"],)).fetchone()
    return {"id": r["id"], "buchung_id": r["buchung_id"], "isin": isin[0] if isin else None,
            "feld": SPALTE_ZU_API.get(r["feld"], r["feld"]),
            "wert_alt": _api(r["feld"], json.loads(r["wert_alt"]) if r["wert_alt"] else None),
            "wert_neu": _api(r["feld"], json.loads(r["wert_neu"]) if r["wert_neu"] else None),
            "grund": r["grund"], "nimmt_zurueck": r["nimmt_zurueck"], "zurueckgenommen_durch": zurueck[0] if zurueck else None,
            "erstellt": r["erstellt"] + "Z"}   # SQLite 'now' ist UTC (api_formate 0)


def _korrekturen(con, buchung=None, isin=None):
    sql, args = "SELECT * FROM korrektur WHERE 1", []
    if buchung is not None:
        sql, args = sql + " AND buchung_id = ?", args + [buchung]
    if isin is not None:
        sql, args = sql + " AND papier_id = ?", args + [buchen.papier_id(con, isin)]
    return [{**korrektur_api(con, r), "ki": protokoll.zu(con, "korrektur", r["id"])} for r in con.execute(sql + " ORDER BY id DESC", args).fetchall()]


@router.get("/api/regeln")
def regeln():
    return regeln_json()


@router.get("/api/buchungen")
def liste(isin: str | None = None, art: str | None = None, von: str | None = None, bis: str | None = None,
          dokument: Nummer | None = None, quelle: str | None = None, ohne_beleg: str | None = None, aktiv: str = "1",
          con=Depends(lesend)):
    ids = suchen(con, isin, art, von, bis, dokument, quelle, ohne_beleg == "1", aktiv)
    isin = buchen.isins(con)
    return {"buchungen": [buchen.als_api(con, i, isin) for i in ids], "anzahl": len(ids)}


def suchen(con, isin=None, art=None, von=None, bis=None, dokument=None, quelle=None, ohne_beleg=False, aktiv="1", depot=None) -> list[int]:
    """Nummern der passenden Buchungen, die älteste zuerst (Oberfläche und KI-Zugang)."""
    if aktiv not in AKTIV:
        raise Ungueltig("aktiv: 1, 0 oder alle")
    pid = None if isin is None else buchen.papier_id(con, isin) or -1
    sql, args = f"SELECT b.id FROM buchung b WHERE {AKTIV[aktiv]}", []
    for bedingung, wert in (("b.papier_id = ?", pid), ("b.art = ?", art), ("b.datum >= ?", von), ("b.datum <= ?", bis),
                            ("b.quelle = ?", quelle), ("b.depot_id = ?", depot),
                            ("EXISTS (SELECT 1 FROM beleg_bezug z WHERE z.buchung_id = b.id AND z.dokument_id = ?)", dokument)):
        if wert is not None:
            sql += " AND " + bedingung
            args.append(wert)
    if ohne_beleg:
        sql += " AND NOT EXISTS (SELECT 1 FROM beleg_bezug z WHERE z.buchung_id = b.id AND z.rolle IN ('haupt','teil'))"
    return [r[0] for r in con.execute(sql + " ORDER BY b.datum, coalesce(b.zeit, ''), b.id", args)]


@router.get("/api/buchungen/{buchung_id}")
def einzeln(buchung_id: Nummer, con=Depends(lesend)):
    b = buchen.als_api(con, buchung_id)
    return {"buchung": b, "korrekturen": _korrekturen(con, buchung=buchung_id), "tranche_id": buchung_id if b["art"] in ZUGANG else None,
            "ki": protokoll.zu(con, "buchung", buchung_id)}


@router.post("/api/buchungen")
def anlegen(pruefen: str | None = None, daten: dict = Body(...), con=Depends(schreibend)):
    buchung = _hand(_objekt(daten, "buchung"))
    if pruefen == "1":
        return buchen.pruefe(con, buchung, reihen.kurs_eur(con), daten.get("depot_neu")).als_json()
    stand = daten.get("datenstand")
    if stand is not None and (isinstance(stand, bool) or not isinstance(stand, int)):
        raise Ungueltig("datenstand als Zahl erwartet")
    bid = buchen.anlegen(con, buchung, kurs_eur=reihen.kurs_eur(con), datenstand=stand, depot_neu=daten.get("depot_neu"))
    h = [x for x in ableiten(con, reihen.kurs_eur(con)).hinweise if x["buchung_id"] == bid]
    return JSONResponse({"buchung": buchen.als_api(con, bid), "hinweise": h, "datenstand": db.datenstand(con)}, status_code=201)


@router.post("/api/buchungen/{buchung_id}/korrekturen")
def korrigieren(buchung_id: Nummer, daten: dict = Body(...), con=Depends(schreibend)):
    ids = buchen.korrigieren(con, buchung_id, _objekt(daten, "aenderungen"), _grund(daten))
    return {"buchung": buchen.als_api(con, buchung_id), "korrekturen": ids, "datenstand": db.datenstand(con)}


@router.delete("/api/buchungen/{buchung_id}")
def ausser_kraft(buchung_id: Nummer, daten: dict | None = Body(None), con=Depends(schreibend)):
    ids = buchen.ausser_kraft(con, buchung_id, _grund(daten))
    return {"buchung": buchen.als_api(con, buchung_id), "korrekturen": ids, "datenstand": db.datenstand(con)}


@router.delete("/api/buchungen/{buchung_id}/belege/{dokument_id}")
def loesen(buchung_id: Nummer, dokument_id: Nummer, daten: dict | None = Body(None), con=Depends(schreibend)):
    vorher = con.execute("SELECT coalesce(max(id), 0) FROM pruefpunkt").fetchone()[0]
    verknuepfen.loesen(con, buchung_id, dokument_id, _grund(daten))
    neu = [r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE id > ? AND dokument_id = ? ORDER BY id", (vorher, dokument_id))]
    return {"buchung": buchen.als_api(con, buchung_id), "pruefpunkte": neu, "datenstand": db.datenstand(con)}


@router.get("/api/korrekturen")
def korrekturen(buchung: Nummer | None = None, isin: str | None = None, con=Depends(lesend)):
    k = _korrekturen(con, buchung, isin)
    return {"korrekturen": k, "anzahl": len(k), "angelegt_ki": protokoll.zu(con, "buchung", buchung, neu=True) if buchung is not None else None}


def _gleiche(con, bid) -> list[int]:
    """Andere wirksame Buchungen mit gleichem Papier, Tag, Betrag und gleicher Stückzahl."""
    b = dict(con.execute("SELECT * FROM buchung WHERE id = ?", (bid,)).fetchone())
    return [t["buchung_id"] for t in kandidaten.suche(con, b, gegen="alle") if t["stufe"] == "passt" and t["abstand_tage"] == 0 and t["buchung_id"] != bid]


@router.post("/api/korrekturen/{korrektur_id}/ruecknahme")
def ruecknahme(korrektur_id: Nummer, daten: dict | None = Body(None), con=Depends(schreibend)):
    ids = buchen.ruecknehmen(con, korrektur_id, _grund(daten))
    k = con.execute("SELECT buchung_id, papier_id, feld FROM korrektur WHERE id = ?", (korrektur_id,)).fetchone()
    if k is None:
        raise NichtGefunden("Korrektur nicht gefunden")
    aus = {"korrekturen": ids}
    if k["buchung_id"]:
        aus["buchung"] = buchen.als_api(con, k["buchung_id"])
        if k["feld"] == "aktiv" and aus["buchung"]["aktiv"]:
            tag = lambda i: dt.date.fromisoformat(buchen.als_api(con, i)["datum"]).strftime("%d.%m.%Y")        # noqa: E731
            if doppelt := bx.doppelt_gebucht(con, k["buchung_id"]):
                aus["hinweis"] = (f"Die Buchung zählt wieder. Derselbe Beleg ist aber inzwischen noch einmal gebucht ({tag(doppelt[0])}) und zählt "
                                  "jetzt doppelt. Nimm eine der beiden Buchungen zurück.")
            elif gleich := _gleiche(con, k["buchung_id"]):
                aus["hinweis"] = (f"Die Buchung zählt wieder. Eine gleiche Buchung vom {tag(gleich[0])} zählt aber auch. "
                                  "Ist es derselbe Vorgang, nimm eine der beiden zurück.")
    else:
        from lotwise.web.routen_papiere import papier_api
        aus["papier"] = papier_api(con, k["papier_id"])
    return {**aus, "datenstand": db.datenstand(con)}

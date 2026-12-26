"""Einstand und Rückzahlung (nur erfundene Werte): Einstand nie mit einem Klick aus dem Kurs eines späteren Bankberichts,
Gegenprobe über die Steuer, Kurs des Tages gezielt nachholen, alte Einstände kennzeichnen; Rückzahlung laut Kontozeile wartet
auf den eingelesenen Rückzahlungsbeleg; Steuerzeile ohne Unterart bekommt einen Vorschlag."""
import datetime as dt

from lotwise import db
from lotwise.kurse import quellen
from tests import test_einlesen_muster as m
from tests.test_web_antworten_depot import _hoch, _offen, _zwei_depots, c  # noqa: F401  (Fixture)
from tests.test_web_muster_falsche_klicks import _kauf, _pos
from tests.zweiter_durchlauf import zweiter_durchlauf  # noqa: F401  (jede Neuprüfung hier auch ein zweites Mal)

NORD, WELT = m.ISIN["nord"], m.ISIN["welt"]


def test_einstand_aus_spaetem_bericht_nie_mit_einem_klick(c):
    _zwei_depots(c)
    _kauf(c, "10")
    _hoch(c, m.bestandsbericht([_pos(NORD, "15", "2026-02-02"), _pos(WELT, "1", "2025-11-03")], stichtag="2026-03-31"))
    (e,) = [x for x in _offen(c) if x["isin"] == NORD]
    v = next(x for x in e["vorschlaege"] if x["titel"].endswith("laut Depotauszug"))
    assert v["einklick"] is False and "57 Tage" in v["hinweis"] and "_spaet" not in v["werte"]["buchung"]


def _yahoo(c, isin):
    c.con.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = 'ZZ.DE' WHERE isin = ?", (isin,))
    c.con.commit()
    return c.con.execute("SELECT id FROM papier WHERE isin = ?", (isin,)).fetchone()[0]


def _abspaltung_mit_steuer(c, kurs_am_tag=None):
    _zwei_depots(c)
    _kauf(c, "800")
    if kurs_am_tag:
        pid = _yahoo(c, WELT)
        c.con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, '2026-01-20', 'yahoo', ?, 'EUR', 'ok')",
                      (pid, kurs_am_tag))
        c.con.commit()
    u = m.umsatz("2026-03-28", "-253.31", "kapitaltransaktion", wkn="ZZ0001", stueck="40",
                 vorschlag={"art": "bezug", "grund": "x", "stueck": "40", "kurs": "6.33", "betrag": "-253.31"})
    u["isin"] = NORD
    _hoch(c, m.kontoauszug([u], von="2026-03-01", bis="2026-03-31", nummer="4"))
    _hoch(c, m.bestandsbericht([_pos(NORD, "800", "2026-01-20"), _pos(WELT, "40", "2026-01-20"), _pos("ZZ00ANDR0001", "5", "2025-11-03")],
                               stichtag="2026-03-31"))
    (k,) = _offen(c, art="kapitalmassnahme")
    return [v for v in k["vorschlaege"] if (v["werte"] or {}).get("buchung", {}).get("art") == "abspaltung"]


def test_abspaltung_ohne_kurs_am_tag_steuerwert_nur_als_schaetzung(c):
    s, eigen = _abspaltung_mit_steuer(c)
    b = s["werte"]["buchung"]
    assert (b["einstand_quelle"], b["netto"]) == ("steuer", "960.42") and s["einklick"] is False
    assert "Geschätzt aus der Steuer" in s["hinweis"] and "Kirchensteuer" in s["hinweis"]
    assert eigen["einklick"] is False and "netto" in eigen["fehlt"]


def test_abspaltung_mit_kurs_am_tag_boersenwert_und_steuer_als_gegenprobe(c):
    (v,) = _abspaltung_mit_steuer(c, kurs_am_tag=24.0)
    b = v["werte"]["buchung"]
    assert b["einstand_quelle"] == "marktwert" and "netto" not in b and v["einklick"] is True
    assert "Gegenprobe" in v["hinweis"] and "960.42" in v["hinweis"] and "960.00" in v["hinweis"]


def test_marktwert_einstand_steht_beim_buchen_fest(c):
    _zwei_depots(c)
    _kauf(c, "10")
    pid = _yahoo(c, WELT)
    c.con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, '2026-02-02', 'yahoo', 20.0, 'EUR', 'ok')", (pid,))
    c.con.commit()
    _hoch(c, m.bestandsbericht([_pos(NORD, "10", "2025-11-03"), _pos(WELT, "40", "2026-02-02")], stichtag="2026-03-31"))
    fragen = [x for x in _offen(c) if x["isin"] == WELT]
    assert [x["art"] for x in fragen if x["art"] != "kurs_unplausibel"] == ["eingang_ohne_beleg"], [x["art"] for x in fragen]
    e = next(x for x in fragen if x["art"] == "eingang_ohne_beleg")
    v = next(x for x in e["vorschlaege"] if x["einklick"])
    assert c.post(f"/api/pruefliste/{e['id']}", json={"antwort": v["antwort"], "werte": v["werte"]}).status_code == 200
    assert c.con.execute("SELECT netto_ct FROM buchung WHERE papier_id = ? AND art = 'einlieferung'", (pid,)).fetchone()[0] == 80000
    assert _offen(c, art="einstand_offen") == []


def test_offener_marktwert_einstand_wird_beim_naechsten_schreiben_nachgezogen(c):
    _zwei_depots(c)
    _kauf(c, "10")
    r = c.post("/api/buchungen", json={"buchung": {"art": "einlieferung", "isin": WELT, "depot": "zweit", "datum": "2026-02-02",
                                                   "stueck": "40", "einstand_quelle": "marktwert"}})
    assert r.status_code in (200, 201), r.text
    assert len(_offen(c, art="einstand_offen")) == 1
    pid = _yahoo(c, WELT)
    c.con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, '2026-02-02', 'yahoo', 20.0, 'EUR', 'ok')", (pid,))
    c.con.commit()
    db.schreibe(c.con, lambda x: None)
    assert _offen(c, art="einstand_offen") == []
    assert c.con.execute("SELECT netto_ct FROM buchung WHERE papier_id = ? AND art = 'einlieferung'", (pid,)).fetchone()[0] == 80000


def test_ein_einzelner_kurs_ist_keine_historie_und_das_warten_endet(c):
    _zwei_depots(c)
    c.con.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = 'NORD.DE' WHERE isin = ?", (NORD,))
    pid = c.con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    c.con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, '2026-12-18', 'yahoo', 30.0, 'EUR', 'ok')", (pid,))
    c.con.commit()
    _kauf(c, "10")
    _hoch(c, m.bestandsbericht([_pos(NORD, "15", "2026-02-02"), _pos(WELT, "1", "2025-11-03")], stichtag="2026-03-31"))
    (e,) = [x for x in _offen(c) if x["isin"] == NORD]
    assert e["wartet"] is True                                           # ein Kurs (heute) zählt nicht als Historie
    ziel = next(p for p in quellen._ziele(c.con, dt.date(2026, 12, 18))[0] if p["isin"] == NORD)
    assert ziel.get("gezielt") or ziel.get("verkauft")
    # drei Versuche des Kurslaufs; er schreibt über db.schreibe (neuer Datenstand), wie jeder Schreibweg
    db.schreibe(c.con, lambda x: x.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)",
                                           (quellen.VERSUCHE, '{"%d": 3}' % pid)))
    (e,) = [x for x in _offen(c) if x["isin"] == NORD]
    assert e["wartet"] is False and not any(v["einklick"] for v in e["vorschlaege"] if "laut Depotauszug" in v["titel"])


def test_kurs_des_tages_wird_gezielt_nachgeholt(c):
    _zwei_depots(c)
    c.con.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = 'WELT.DE' WHERE isin = ?", (WELT,))
    c.con.commit()
    _kauf(c, "10")
    _hoch(c, m.bestandsbericht([_pos(NORD, "10", "2025-11-03"), _pos(WELT, "40", "2026-01-20")], stichtag="2026-03-31"))
    ziele = [p["isin"] for p in quellen._ziele(c.con, dt.date(2026, 4, 1))[0]]
    assert WELT in ziele                         # ohne Bestand und ohne Kurs, aber offene Eingangsfrage: gezielt


def test_alte_einstaende_werden_zum_pruefen_gekennzeichnet(c):
    from lotwise.einlesen import nachpruefung
    _zwei_depots(c)
    _kauf(c, "10")
    r = c.post("/api/buchungen", json={"buchung": {"art": "einlieferung", "isin": NORD, "depot": "zweit", "datum": "2026-01-20",
                                                   "stueck": "40", "netto": "720.30", "einstand_quelle": "marktwert"}})
    assert r.status_code in (200, 201), r.text
    c.con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    c.con.commit()
    nachpruefung.lauf(c.con)
    (p,) = _offen(c, art="einstand_offen")
    assert p["unterart"] == "pruefen" and p["buchung_id"]
    assert c.con.execute("SELECT netto_ct FROM buchung WHERE id = ?", (p["buchung_id"],)).fetchone()[0] == 72030   # nicht still geändert


def test_rueckzahlung_wartet_auf_den_beleg_und_bestaetigt_ihn(c):
    _zwei_depots(c)
    anl = "ZZ00ANLE0002"
    c.post("/api/papiere", json={"papier": {"isin": anl, "name": "Anleihe 2026", "kursquelle": "bank", "waehrung": "EUR", "art": "Anleihe"}})
    _kauf(c, "1000", isin=anl, beleg="9100001", datum="2025-01-05")
    e = m.ertrag(art="rueckzahlung", isin=anl, zahltag="2026-06-01", stueck="1000", brutto="1000.00", steuern="0.00", depot="02")
    e["belegart"] = "kupon"
    e["urteil"] = "pruefen"
    e["gruende"] = ["x"]
    _hoch(c, e)                                 # eingelesen, wartet (Frage zum Beleg)
    u = m.umsatz("2026-06-01", "1000.00", "faellig", isin=anl, vorschlag={"art": "rueckzahlung", "grund": "x", "betrag": "1000.00"})
    _hoch(c, m.kontoauszug([u], von="2026-06-01", bis="2026-06-30", nummer="6"))
    (w,) = _offen(c, art="kapitalmassnahme")
    assert w["unterart"] == "rueckzahlung_wartet" and w["wartet"] is True and not any(v["einklick"] for v in w["vorschlaege"])
    (b,) = _offen(c, art="unbekanntes_layout")
    assert c.post(f"/api/pruefliste/{b['id']}", json={"antwort": "so_buchen"}).status_code == 200
    db.schreibe(c.con, lambda x: None)
    assert _offen(c, art="kapitalmassnahme") == [] and _offen(c, art="doppelt_verdacht") == []
    assert c.con.execute("SELECT count(*) FROM buchung WHERE art = 'rueckzahlung' AND aktiv = 1").fetchone()[0] == 1
    assert c.con.execute("SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'").fetchone()[0] == 1


def test_steuerzeile_ohne_papier_bekommt_unterart(c):
    _zwei_depots(c)
    u = m.umsatz("2026-04-10", "-2.00", "kapitaltransaktion", vorschlag={"art": "steuer", "grund": "x", "betrag": "-2.00"})
    _hoch(c, m.kontoauszug([u], von="2026-04-01", bis="2026-04-30", nummer="9"))
    (p,) = _offen(c, art="kapitalmassnahme")
    v = p["vorschlaege"][0]
    assert v["werte"]["buchung"]["unterart"] == "steuerbelastung" and "unterart" not in v["fehlt"]


def test_bezugsrechte_kauf_gehoert_von_selbst_zum_bezug(c):
    _zwei_depots(c)
    _kauf(c, "100")
    for b in ({"art": "bezugsrecht", "isin": NORD, "depot": "zweit", "datum": "2026-04-02", "netto": "-12.00"},
              {"art": "bezug", "isin": NORD, "depot": "zweit", "datum": "2026-04-08", "stueck": "10", "netto": "200.00"}):
        assert c.post("/api/buchungen", json={"buchung": b}).status_code in (200, 201)
    recht, bezug = (c.con.execute("SELECT id, gehoert_zu FROM buchung WHERE art = ?", (a,)).fetchone() for a in ("bezugsrecht", "bezug"))
    assert recht[1] == bezug[0]


def test_rueckfall_der_reihe_macht_keinen_spaeten_bankkurs_zum_einstand(c):
    from lotwise.kurse import reihen
    _zwei_depots(c)
    c.con.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = 'NORD.DE' WHERE isin = ?", (NORD,))
    pid = c.con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    c.con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (quellen.VERSUCHE, '{"%d": 3}' % pid))
    c.con.commit()                                                      # Yahoo liefert nichts, die Versuche sind verbraucht
    _kauf(c, "10")
    _hoch(c, m.bestandsbericht([_pos(NORD, "15", "2026-02-02"), _pos(WELT, "1", "2025-11-03")], stichtag="2026-03-31"))
    reihe = reihen.alle(c.con, reihen.tage("2026-01-01", "2026-03-31"))["kurse"][NORD]
    assert reihe[-1] is not None                                        # der Rückfall greift: Reihe aus Beleg und Bankbericht
    (e,) = [x for x in _offen(c) if x["isin"] == NORD]
    assert e["wartet"] is False
    v = next(x for x in e["vorschlaege"] if x["titel"].endswith("laut Depotauszug"))
    assert v["einklick"] is False and "57 Tage" in v["hinweis"]
    assert not any(x["einklick"] for x in e["vorschlaege"])
    r = c.post("/api/buchungen", json={"buchung": {"art": "einlieferung", "isin": NORD, "depot": "zweit", "datum": "2026-02-02",
                                                   "stueck": "5", "einstand_quelle": "marktwert"}})
    assert r.status_code in (200, 201), r.text
    db.schreibe(c.con, lambda x: None)
    assert c.con.execute("SELECT netto_ct FROM buchung WHERE papier_id = ? AND art = 'einlieferung'", (pid,)).fetchone()[0] is None
    assert len(_offen(c, art="einstand_offen")) == 1                    # kein stiller Einstand aus dem Bankkurs vom 31.03.


def test_frage_wartet_auf_den_kurs_wenn_die_quelle_das_papier_kennt(c):
    _zwei_depots(c)
    c.con.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = 'NORD.DE' WHERE isin = ?", (NORD,))
    c.con.commit()
    _kauf(c, "10")
    _hoch(c, m.bestandsbericht([_pos(NORD, "15", "2026-02-02"), _pos(WELT, "1", "2025-11-03")], stichtag="2026-03-31"))
    (e,) = [x for x in _offen(c) if x["isin"] == NORD]
    assert e["wartet"] is True and "Kurs des Tages" in e["wartet_auf"]
    assert not any("kurs_kommt" in v for v in e["vorschlaege"])

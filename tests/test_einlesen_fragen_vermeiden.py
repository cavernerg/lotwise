"""Fragen, die gar nicht erst entstehen (zwei Depots): Rückzahlung ohne ISIN zum gebuchten Beleg, Steuerzeile zur Position,
Erstattung am Tag eines Verkaufs in genau einem Depot, Ankündigung und unechter Split schließen sich nach dem Buchen.
Nur erfundene Daten."""
import json

from lotwise import db
from lotwise.einlesen import offen
from tests import test_einlesen_muster as m
from tests.test_web_antworten_depot import _hoch, _offen, _zwei_depots, c  # noqa: F401  (Fixture)

NORD = m.ISIN["nord"]


def _kauf(c, stueck="100", depot="02", beleg="7000001", datum="2026-01-05", isin=NORD):
    _hoch(c, m.abrechnung(isin=isin, depot=depot, stueck=stueck, beleg=beleg, datum=datum))


def test_rueckzahlung_ohne_isin_zum_gebuchten_beleg(c):
    _zwei_depots(c)
    _kauf(c)
    e = m.ertrag(art="rueckzahlung", isin=NORD, zahltag="2026-06-01", stueck="100", brutto="1000.00", steuern="0.00", depot="02")
    e["belegart"] = "kupon"                 # Endfälligkeit kommt mit der Zinsabrechnung
    r = _hoch(c, e)
    assert c.con.execute("SELECT count(*) FROM buchung WHERE art = 'rueckzahlung' AND aktiv = 1").fetchone()[0] == 1, (r, _offen(c))
    u = m.umsatz("2026-06-01", "1000.00", "faellig")
    _hoch(c, m.kontoauszug([u], von="2026-06-01", bis="2026-06-30"))
    assert _offen(c, art="kapitalmassnahme") == []
    assert c.con.execute("SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'").fetchone()[0] == 1


def test_steuerzeile_haengt_an_der_genannten_position(c):
    _zwei_depots(c)
    _kauf(c)
    gut = m.umsatz("2026-04-10", "20.00", "kapitaltransaktion", isin=NORD, stueck="100",
                   vorschlag={"art": "kapitalrueckzahlung", "grund": "x", "betrag": "20.00"})
    st = m.umsatz("2026-04-10", "-5.28", "kapitaltransaktion", isin=NORD, stueck="100",
                  vorschlag={"art": "steuer", "grund": "x", "zu_position": 1, "betrag": "-5.28"})
    _hoch(c, m.kontoauszug([gut, st], von="2026-04-01", bis="2026-04-30"))
    assert len(_offen(c, art="kapitalmassnahme")) == 1                 # nur die Gutschrift bleibt eine Frage
    assert c.con.execute("""SELECT b.depot_id, b.netto_ct, p.isin FROM buchung b JOIN papier p ON p.id = b.papier_id
                            WHERE b.art = 'steuer' AND b.aktiv = 1""").fetchone()[:] == ("zweit", -528, NORD)
    assert offen.offene_vorgaenge(c.con) == []


def test_erstattung_am_tag_eines_verkaufs_in_genau_einem_depot(c):
    _zwei_depots(c)
    _kauf(c, depot="01", beleg="7000011")
    _kauf(c, depot="02", beleg="7000012")
    _hoch(c, m.abrechnung(art="verkauf", isin=NORD, depot="02", stueck="100", beleg="7000013", datum="2026-05-08"))
    u = m.umsatz("2026-05-10", "6.28", "steuererstattung_wertpapier", isin=NORD)
    u["text"] = "Steuererstattung 2026 zu: WP5555555555 ISIN: " + NORD
    _hoch(c, m.kontoauszug([u], von="2026-05-01", bis="2026-05-31", nummer="9"))
    assert _offen(c, unterart="ohne_depot") == []
    assert c.con.execute("SELECT depot_id, netto_ct FROM buchung WHERE art = 'steuer' AND aktiv = 1").fetchone()[:] == ("zweit", 628)


def test_ankuendigung_schliesst_sich_wenn_der_vorgang_gebucht_ist(c):
    _zwei_depots(c)
    _kauf(c)
    a = m._extrakt("kapitalmassnahme", "db.ankuendigung", depot_kennung="02", depot_nummer=m.voll("02"), belegdatum="2026-05-01",
                   vorgaenge=[{"art": "bezug", "isin": NORD, "ex_tag": "2026-05-10", "verhaeltnis": "10:1"}])
    _hoch(c, a)
    (p,) = _offen(c, art="kapitalmassnahme")
    assert p["unterart"] == "ankuendigung"
    r = c.post("/api/buchungen", json={"buchung": {"art": "bezug", "isin": NORD, "depot": "zweit", "datum": "2026-05-20",
                                                   "stueck": "10", "netto": "100"}})
    assert r.status_code in (200, 201), r.text
    assert _offen(c, art="kapitalmassnahme") == [] and offen.offene_vorgaenge(c.con) == []


def test_unechter_split_schliesst_sich(c):
    _zwei_depots(c)
    _kauf(c)
    pid = c.con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    c.con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                     VALUES ('kapitalmassnahme', 'unechter_split', 'kapitalmassnahme:unechter_split:x', ?, 't', ?)""",
                  (pid, json.dumps({"datum": "2026-04-14", "z": 51, "n": 50})))
    c.con.commit()
    db.schreibe(c.con, lambda x: None)
    assert len(_offen(c, art="kapitalmassnahme")) == 1
    c.post("/api/buchungen", json={"buchung": {"art": "einlieferung", "isin": NORD, "depot": "zweit", "datum": "2026-04-16",
                                               "stueck": "2", "netto": "20"}})
    assert _offen(c, art="kapitalmassnahme") == []


def test_teilausfuehrungen_auf_dem_konto_zu_einer_abrechnung(c):
    """Eine Abrechnung über 100 Stück, auf dem Konto in drei Zeilen gebucht (gleiche Valuta, Summe = Endbetrag)."""
    _zwei_depots(c)
    _hoch(c, m.abrechnung(depot="02", stueck="100", kurs="10.00", gebuehren=("10.00",), beleg="7100001", datum="2026-02-07",
                          konto="9999999 03"))
    zeilen = [m.umsatz("2026-02-07", b, "kauf", isin=NORD) for b in ("-300.00", "-500.00", "-210.00")]
    _hoch(c, m.kontoauszug(zeilen, von="2026-02-01", bis="2026-02-28"))
    assert c.con.execute("SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'").fetchone()[0] == 3
    assert offen.offene_vorgaenge(c.con) == [] and _offen(c) == []


def test_luecke_flattert_nicht_waehrend_des_nachlaufs(c):
    """Eine offene Lücke eines Belegs, der im laufenden Nachlauf noch seinen Versuch bekommt, bleibt offen (sie schloss sich
    sonst während des Nachlaufs und öffnete sich danach mit wieder_offen)."""
    import json as _json
    _zwei_depots(c)
    _kauf(c)
    dok = c.con.execute("SELECT max(id) FROM dokument").fetchone()[0]
    c.con.execute("UPDATE dokument SET zustand = 'pruefung' WHERE id = ?", (dok,))
    c.con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, dokument_id, text) VALUES ('unbekanntes_layout', 'luecke', ?, ?, 'L')""",
                  (f"luecke:dok:{dok}:0", dok))
    c.con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('wartende_bis', ?)",
                  (_json.dumps({"seit": "2026-12-18T00:00:00Z", "wartend": 1}),))
    c.con.commit()
    db.schreibe(c.con, lambda x: None)
    assert c.con.execute("SELECT status FROM pruefpunkt WHERE unterart = 'luecke'").fetchone()[0] == "offen"


def test_luecke_sagt_was_fehlt_und_ignorieren_betrifft_nur_die_zeile(c):
    _zwei_depots(c)
    _hoch(c, m.kontoauszug([m.umsatz("2026-03-31", "-120.00", "depotentgelt"), m.umsatz("2026-03-31", "-3.00", "depotentgelt", position=2)]))
    bid = c.con.execute("SELECT buchung_id FROM beleg_bezug WHERE position = 1").fetchone()[0]
    c.con.execute("UPDATE buchung SET netto_ct = -90000, brutto_ct = -90000 WHERE id = ?", (bid,))   # Werte weichen ab, ohne Korrektur
    c.con.commit()
    db.schreibe(c.con, lambda x: offen.nachbewerten(x, alle=True))
    assert _offen(c, unterart="luecke"), (offen.offene_vorgaenge(c.con), list(map(tuple, c.con.execute(
        "SELECT buchung_id, position, rolle FROM beleg_bezug"))), [(x["art"], x["unterart"]) for x in _offen(c)])
    (p,) = _offen(c, unterart="luecke")
    assert "über -120.00" in p["text"] and "Beträge passen nicht" in p["text"] and p["daten"]["grund"] == "betrag"
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "ignorieren"})
    assert r.status_code == 200
    dok = p["dokument_id"]
    assert c.con.execute("SELECT zustand FROM dokument WHERE id = ?", (dok,)).fetchone()[0] != "ignoriert"
    assert offen.offene_vorgaenge(c.con) == []


def test_kapitalrueckzahlung_plus_steuerzeile_ergibt_dieselbe_summe(c):
    """Lotwise bucht Gutschrift und Steuer als zwei Buchungen; zusammen ergeben sie genau den Nettobetrag einer Zeile
    (so wie es eine Auswertung mit einer Zeile je Vorgang führt)."""
    _zwei_depots(c)
    _kauf(c)
    gut = m.umsatz("2026-04-10", "20.00", "kapitaltransaktion", isin=NORD, stueck="100",
                   vorschlag={"art": "kapitalrueckzahlung", "grund": "x", "betrag": "20.00"})
    st = m.umsatz("2026-04-10", "-5.28", "kapitaltransaktion", isin=NORD, stueck="100",
                  vorschlag={"art": "steuer", "grund": "x", "zu_position": 1, "betrag": "-5.28"})
    _hoch(c, m.kontoauszug([gut, st], von="2026-04-01", bis="2026-04-30"))
    (p,) = _offen(c, art="kapitalmassnahme")
    v = next(x for x in p["vorschlaege"] if x["werte"]["buchung"]["art"] == "kapitalrueckzahlung")
    assert c.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": v["werte"]}).status_code == 200
    summe = c.con.execute("""SELECT sum(netto_ct) FROM buchung WHERE aktiv = 1 AND datum = '2026-04-10'
                             AND art IN ('kapitalrueckzahlung', 'steuer')""").fetchone()[0]
    assert summe == 2000 - 528


def test_teilausfuehrungen_ueber_auszuege_und_tage_sind_keine_luecke(c):
    """Eine Abrechnung über 1.010 EUR, auf dem Konto in zwei Zeilen an zwei Tagen in zwei Auszügen (mit Belegnummer)."""
    _zwei_depots(c)
    _hoch(c, m.abrechnung(depot="02", stueck="100", kurs="10.00", gebuehren=("10.00",), beleg="7300001", datum="2026-02-27",
                          konto="9999999 03"))
    _hoch(c, m.kontoauszug([m.umsatz("2026-02-27", "-600.00", "kauf", isin=NORD, belegnummer="7300001")], von="2026-02-01",
                           bis="2026-02-28", nummer="2"))
    _hoch(c, m.kontoauszug([m.umsatz("2026-03-02", "-410.00", "kauf", isin=NORD, belegnummer="7300001")], von="2026-03-01",
                           bis="2026-03-31", nummer="3"))
    db.schreibe(c.con, lambda x: offen.nachbewerten(x, alle=True))
    assert _offen(c, unterart="luecke") == [] and offen.offene_vorgaenge(c.con) == [] and _offen(c) == []
    assert c.con.execute("SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'").fetchone()[0] == 2


def test_steuerbelastung_zu_einer_abspaltung_ohne_betrag_ist_keine_luecke(c):
    from lotwise.kern import buchen
    _zwei_depots(c)
    _kauf(c)
    st = m.umsatz("2026-03-28", "-150.00", "kapitaltransaktion", isin=NORD, stueck="10",
                  vorschlag={"art": "bezug", "grund": "x", "stueck": "10", "kurs": "15.00", "betrag": "-150.00"})
    _hoch(c, m.kontoauszug([st], von="2026-03-01", bis="2026-03-31"))
    (p,) = _offen(c, art="kapitalmassnahme")
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "andere_art", "werte": {"buchung": {
        "art": "abspaltung", "isin": m.ISIN["welt"], "gegen_isin": NORD, "depot": "zweit", "datum": "2026-03-28", "stueck": "30",
        "steuern": "150.00", "netto": "0"}}})
    assert r.status_code == 200, r.text
    db.schreibe(c.con, lambda x: offen.nachbewerten(x, alle=True))
    assert _offen(c, unterart="luecke") == [] and offen.offene_vorgaenge(c.con) == []

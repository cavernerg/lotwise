"""Doppelte, Handeingabe und Beleg: nie doppelt, nie still verworfen."""
import itertools
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, buchen_aus_extrakt as bx, depots, konto, selbst
from lotwise.kern import buchen
from lotwise.kern.buchen import Konflikt, Regelverstoss
from tests import test_einlesen_muster as m
from tests.muster import depot as muster

NORD, KRAN, WELT = m.ISIN["nord"], m.ISIN["kran"], m.ISIN["welt"]


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    yield c
    c.close()


@pytest.fixture
def ordner(tmp_path):
    return tmp_path / "belege"


def ein(con, ordner, *extrakte):
    r = annahme.einreichen(con, [(f"d{i}.pdf", m.datei(e) if isinstance(e, dict) else e) for i, e in enumerate(extrakte)], ordner,
                           lesen=m.lesen)
    return r["dateien"]


def anzahl(con, sql="SELECT count(*) FROM buchung WHERE aktiv = 1"):
    return con.execute(sql).fetchone()[0]


def offen(con, art=None):
    return [dict(r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'" + (" AND art = ?" if art else ""),
                                         (art,) if art else ())]


def hand(con, **b):
    return buchen.anlegen(con, {"quelle": "hand", **b})


# --- jede Buchungsart, Hand zuerst und Beleg danach, und umgekehrt -------------------------------------------------

BASIS = {"art": "kauf", "isin": NORD, "datum": "2026-01-02", "stueck": 100, "netto": 1500}
# je Art: (Handeingabe, Beleg); der Beleg weicht im erlaubten Rahmen ab (Datum, Betrag), Gebühr/Steuer auf den Cent
ARTEN = {
    "kauf": ({"isin": NORD, "datum": "2026-03-10", "stueck": 10, "netto": 150}, {"datum": "2026-03-12", "netto": "151.90"}),
    "einlieferung": ({"isin": NORD, "datum": "2026-03-10", "stueck": 10, "netto": 150}, {"datum": "2026-03-11", "netto": "152.00"}),
    "wahldividende": ({"isin": NORD, "datum": "2026-03-10", "stueck": 2, "netto": 30}, {"netto": "30.40"}),
    "bezug": ({"isin": NORD, "datum": "2026-03-10", "stueck": 5, "netto": 50}, {"datum": "2026-03-18"}),
    "abspaltung": ({"isin": KRAN, "gegen_isin": NORD, "datum": "2026-03-10", "stueck": 3, "netto": 20}, {"datum": "2026-03-19"}),
    "verkauf": ({"isin": NORD, "datum": "2026-03-10", "stueck": 5, "netto": 80}, {"datum": "2026-03-13", "netto": "79.10"}),
    "rueckgabe": ({"isin": NORD, "datum": "2026-03-10", "stueck": 5, "netto": 80}, {"netto": "80.50"}),
    "rueckzahlung": ({"isin": NORD, "datum": "2026-03-10", "stueck": 5, "netto": 80}, {"datum": "2026-03-09"}),
    "knockout": ({"isin": NORD, "datum": "2026-03-10", "stueck": 5, "netto": 1}, {"datum": "2026-03-17"}),
    "auslieferung": ({"isin": NORD, "datum": "2026-03-10", "stueck": 5, "netto": 80}, {"datum": "2026-03-12"}),
    "dividende": ({"isin": NORD, "datum": "2026-05-24", "netto": 20, "brutto": 25, "steuern": 5},
                  {"datum": "2026-05-26", "netto": "20.40", "brutto": "25.40", "steuern": "5.00", "ex_tag": "2026-05-20"}),
    "ausschuettung": ({"isin": WELT, "datum": "2026-05-24", "netto": 20}, {"netto": "20.80"}),
    "kupon": ({"isin": NORD, "datum": "2026-05-24", "netto": 20}, {"datum": "2026-05-25"}),
    "kapitalrueckzahlung": ({"isin": NORD, "datum": "2026-05-24", "netto": 20}, {"netto": "19.90"}),
    "bezugsrecht": ({"isin": NORD, "datum": "2026-05-24", "netto": 4}, {"netto": "4.10"}),
    "sachdividende": ({"isin": NORD, "datum": "2026-05-24", "netto": 7}, {}),
    "vorabpauschale": ({"isin": WELT, "datum": "2026-01-02", "netto": -3, "brutto": 0, "steuern": 3},
                       {"datum": "2026-01-05", "netto": "-3.10", "brutto": "0", "steuern": "3.10"}),
    "thesaurierung": ({"isin": WELT, "datum": "2026-01-02", "netto": 0}, {"datum": "2026-01-03"}),
    "split": ({"isin": NORD, "datum": "2026-06-01", "verh_z": 2, "verh_n": 1}, {"datum": "2026-06-08"}),
    "kennungswechsel": ({"isin": KRAN, "gegen_isin": NORD, "datum": "2026-06-01", "verh_z": 1, "verh_n": 1}, {"datum": "2026-06-09"}),
    "gebuehr": ({"datum": "2026-04-01", "netto": -45, "unterart": "depotentgelt"}, {"datum": "2026-04-03"}),
    "steuer": ({"datum": "2026-04-01", "netto": 12.34, "unterart": "quellensteuer_erstattung"}, {"datum": "2026-04-02"}),
}


def _beleg(con, nr):
    con.execute("INSERT INTO dokument(id, sha256, dateiname, pfad, quelle, zustand) VALUES (?,?,?,?, 'upload', 'gelesen')",
                (nr, f"{nr:064x}", "x.pdf", "x"))
    con.execute("INSERT INTO extrakt(id, dokument_id, parser, parser_version, daten) VALUES (?,?, 't', '1', '{}')", (nr, nr))
    return nr


def _mit_bestand(con):
    buchen.anlegen(con, {**BASIS, "quelle": "import"})
    buchen.anlegen(con, {**BASIS, "isin": WELT, "quelle": "import"})


def test_alle_arten_abgedeckt():
    assert set(ARTEN) == set(buchen.REGELN)


@pytest.mark.parametrize("art", sorted(ARTEN))
def test_hand_zuerst_dann_beleg(con, art):
    _mit_bestand(con)
    h, b = ARTEN[art]
    hid = hand(con, art=art, **h)
    vorher = anzahl(con)
    r = db.schreibe(con, lambda c: bx.beleg_buchen(c, {"art": art, **h, **b}, _beleg(c, 900), 900))
    assert r["ergebnis"] == "verknuepft" and r["buchungen"] == [hid], r
    assert anzahl(con) == vorher
    assert buchen.als_api(con, hid)["belege"] == [{"dokument_id": 900, "rolle": "haupt"}]


@pytest.mark.parametrize("art", sorted(ARTEN))
def test_beleg_zuerst_dann_hand_warnt(con, art):
    _mit_bestand(con)
    h, b = ARTEN[art]
    r = db.schreibe(con, lambda c: bx.beleg_buchen(c, {"art": art, **h, **b}, _beleg(c, 900), 900))
    assert r["ergebnis"] == "neu_gebucht"
    p = buchen.pruefe(con, {"art": art, **h})
    assert [t["buchung_id"] for t in p.treffer] == r["buchungen"]


def test_dividende_mit_anderem_betrag_ueber_den_upload(con, ordner):
    """Hand-Dividende, dann Beleg mit leicht anderem Betrag: eine Buchung, nicht zwei."""
    hid = hand(con, art="dividende", isin=NORD, datum="2026-05-24", netto=52)
    r = ein(con, ordner, m.ertrag(isin=NORD, brutto="70.00", steuern="18.46"))[0]
    assert (r["ergebnis"], r["buchungen"]) == ("verknuepft", [hid])
    assert anzahl(con) == 1 and buchen.als_api(con, hid)["netto"] == 51.54


# --- Tippfehler, Teilausführungen, Beleg kommt nicht ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("abweichung", [{"isin": KRAN}, {"datum": "2026-02-13"}])
def test_tippfehler_wird_verdacht_statt_neubuchung(con, ordner, abweichung):
    hid = hand(con, **{"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030, **abweichung})
    r = ein(con, ordner, m.abrechnung())[0]
    assert r["ergebnis"] == "pruefliste"
    p = offen(con, "doppelt_verdacht")[0]
    assert p["unterart"] == "locker" and json.loads(p["daten"])["kandidaten"][0]["buchung_id"] == hid
    assert anzahl(con) == 1
    a = antworten.antworten(con, p["id"], "gleich", {"buchung_ids": [hid]})
    assert a["buchungen"] == [hid] and anzahl(con) == 1
    assert buchen.als_api(con, hid)["isin"] == NORD and buchen.als_api(con, hid)["datum"] == "2026-03-13"


def test_gleich_ohne_buchung_ids_nimmt_den_einen_kandidaten(con, ordner):
    hid = hand(con, art="kauf", isin=NORD, datum="2026-02-13", stueck=40, netto=1030)
    ein(con, ordner, m.abrechnung())
    p = offen(con, "doppelt_verdacht")[0]
    assert [k["buchung_id"] for k in json.loads(p["daten"])["kandidaten"]] == [hid]
    a = antworten.antworten(con, p["id"], "gleich")
    assert a["buchungen"] == [hid] and anzahl(con) == 1
    assert buchen.als_api(con, hid)["belege"] == [{"dokument_id": p["dokument_id"], "rolle": "haupt"}]


def test_gleich_ohne_buchung_ids_bei_zwei_kandidaten_nennt_sie(con, ordner):
    a = hand(con, art="kauf", isin=NORD, datum="2026-03-12", stueck=40, netto=1030)
    b = hand(con, art="kauf", isin=NORD, datum="2026-03-13", stueck=40, netto=1031)
    ein(con, ordner, m.abrechnung())
    p = offen(con, "doppelt_verdacht")[0]
    with pytest.raises(Regelverstoss) as e:
        antworten.antworten(con, p["id"], "gleich", {})
    feld = e.value.als_json()["fehler"]["felder"]["buchung_ids"]
    assert str(a) in feld and str(b) in feld
    assert pruefpunkt_offen(con, p["id"]) and anzahl(con) == 2


def test_antwort_weiterer_bucht_neu(con, ordner):
    hand(con, art="kauf", isin=KRAN, datum="2026-03-13", stueck=40, netto=1030)
    ein(con, ordner, m.abrechnung())
    p = offen(con, "doppelt_verdacht")[0]
    a = antworten.antworten(con, p["id"], "weiterer")
    assert len(a["buchungen"]) == 1 and anzahl(con) == 2
    assert m.zahl(con, "SELECT zustand FROM dokument WHERE id = ?", p["dokument_id"]) == "gebucht"


def test_teilausfuehrungen_ueber_mehrere_uploads(con, ordner):
    hid = hand(con, art="kauf", isin=NORD, datum="2026-03-13", stueck=100, netto=2560)
    ein(con, ordner, m.abrechnung(stueck="60", beleg="501"))
    p = offen(con, "doppelt_verdacht")[0]
    assert json.loads(p["daten"])["kandidaten"][0]["stufe"] == "stueck"
    antworten.antworten(con, p["id"], "teil", {"buchung_id": hid})
    assert buchen.als_api(con, hid)["stueck"] == 100 and buchen.als_api(con, hid)["netto"] == 2560
    ein(con, ordner, m.abrechnung(stueck="40", beleg="502", zeit="10:00:00"))
    p = offen(con, "doppelt_verdacht")[0]
    assert json.loads(p["daten"])["kandidaten"][0]["stufe"] == "teil"
    antworten.antworten(con, p["id"], "teil", {"buchung_id": hid})
    b = buchen.als_api(con, hid)
    assert anzahl(con) == 1 and b["stueck"] == 100 and b["netto"] == 2569.8
    assert sorted(x["rolle"] for x in b["belege"]) == ["teil", "teil"]


def test_zu_viele_stuecke_bleibt_frage(con, ordner):
    hid = hand(con, art="kauf", isin=NORD, datum="2026-03-13", stueck=50, netto=1300)
    ein(con, ordner, m.abrechnung(stueck="60", beleg="501"))
    p = offen(con, "doppelt_verdacht")[0]
    with pytest.raises(Konflikt) as e:
        antworten.antworten(con, p["id"], "teil", {"buchung_id": hid})
    assert e.value.grund == "zu_viele_stuecke" and pruefpunkt_offen(con, p["id"])


def pruefpunkt_offen(con, pid):
    return m.zahl(con, "SELECT status FROM pruefpunkt WHERE id = ?", pid) == "offen"


def test_beleg_kommt_nicht_wird_nie_automatisch_verknuepft(con, ordner):
    hid = hand(con, art="kauf", isin=NORD, datum="2026-03-13", stueck=40, netto=1030, beleg_erwartet=False)
    r = ein(con, ordner, m.abrechnung())[0]
    assert r["ergebnis"] == "pruefliste" and anzahl(con) == 1
    p = offen(con, "doppelt_verdacht")[0]
    antworten.antworten(con, p["id"], "gleich", {"buchung_ids": [hid]})
    assert anzahl(con) == 1 and buchen.als_api(con, hid)["belege"][0]["rolle"] == "haupt"


def test_zwei_handeingaben_ein_beleg_fragt(con, ordner):
    a = hand(con, art="kauf", isin=NORD, datum="2026-03-12", stueck=40, netto=1030)
    b = hand(con, art="kauf", isin=NORD, datum="2026-03-13", stueck=40, netto=1031)
    assert ein(con, ordner, m.abrechnung())[0]["ergebnis"] == "pruefliste"
    p = offen(con, "doppelt_verdacht")[0]
    assert {k["buchung_id"] for k in json.loads(p["daten"])["kandidaten"]} == {a, b}


def test_zwei_echte_kaeufe_gleiche_werte_verschiedene_belegnummern(con, ordner):
    r = ein(con, ordner, m.abrechnung(beleg="1"), m.abrechnung(beleg="2"))
    assert [x["ergebnis"] for x in r] == ["neu_gebucht", "neu_gebucht"] and anzahl(con) == 2


def test_upload_zwischen_pruefen_und_speichern(con, ordner):
    p = buchen.pruefe(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030})
    ein(con, ordner, m.abrechnung())
    with pytest.raises(Konflikt) as e:
        buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030}, datenstand=p.datenstand)
    assert e.value.grund == "veraltet"
    assert buchen.pruefe(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030}).treffer


# --- Kontoauszug ----------------------------------------------------------------------------------------------------

@pytest.fixture
def mit_konto(con):
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    return con


def test_handbuchung_ist_partner_des_umsatzes(mit_konto, ordner):
    con = mit_konto
    hid = hand(con, art="kauf", isin=NORD, datum="2026-03-13", stueck=40, netto=1030)
    r = ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf", stueck="40")]))[0]
    assert (r["ergebnis"], r["buchungen"]) == ("bestaetigt", [hid])
    assert buchen.als_api(con, hid)["belege"][0]["rolle"] == "bestaetigung" and anzahl(con) == 1


def test_umsatz_ohne_partner_nach_14_tagen_beleg_fehlt(mit_konto, ordner, monkeypatch):
    con = mit_konto
    r = ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf", belegnummer="1000001")]))[0]
    assert r["ergebnis"] == "bestaetigt" and r["buchungen"] == [] and not offen(con)
    import datetime as dt
    monkeypatch.setattr(konto, "heute", lambda: dt.date.today() + dt.timedelta(15))
    hand(con, art="kauf", isin=KRAN, datum="2020-01-01", stueck=1, netto=1)    # irgendein Schreibvorgang
    assert [p["art"] for p in offen(con)] == ["beleg_fehlt"]
    a = ein(con, ordner, m.abrechnung())[0]
    assert a["ergebnis"] == "neu_gebucht" and not offen(con)
    assert m.zahl(con, "SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung' AND buchung_id = ?", a["buchungen"][0]) == 1
    assert m.zahl(con, "SELECT zustand FROM dokument WHERE id = ?", r["dokument_id"]) == "gebucht"


def test_auszug_bucht_kauf_nie_selbst_aber_depotentgelt(mit_konto, ordner):
    con = mit_konto
    r = ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf"),
                                         m.umsatz("2026-03-31", "-45.00", "depotentgelt")]))[0]
    assert r["ergebnis"] == "neu_gebucht" and len(r["buchungen"]) == 1
    b = buchen.als_api(con, r["buchungen"][0])
    assert (b["art"], b["unterart"], b["netto"], b["isin"]) == ("gebuehr", "depotentgelt", -45.0, None)


def test_kapitaltransaktion_immer_mit_vorschlag_in_die_pruefliste(mit_konto, ordner, monkeypatch):
    monkeypatch.setattr(selbst, "ARTEN", {})          # hier geht es um die Frage; was ohne sie gebucht wird: test_einlesen_selbst.py
    con = mit_konto
    hand(con, art="kauf", isin=KRAN, datum="2026-01-02", stueck=100, netto=500)
    u = m.umsatz("2026-03-20", "12.00", "kapitaltransaktion", isin=KRAN, stueck="100",
                 vorschlag={"art": "knock_out", "grund": "Hebelprodukt ausgebucht", "restwert": "12.00", "stueck": "100"})
    r = ein(con, ordner, m.kontoauszug([u]))[0]
    assert r["ergebnis"] == "pruefliste" and r["pruefpunkte"][0]["art"] == "kapitalmassnahme"
    a = antworten.antworten(con, r["pruefpunkte"][0]["id"], "wie_vorschlag")
    b = buchen.als_api(con, a["buchungen"][0])
    assert (b["art"], b["stueck"], b["netto"], b["isin"]) == ("knockout", 100, 12.0, KRAN)
    assert buchen.als_api(con, a["buchungen"][0])["belege"] == [{"dokument_id": r["dokument_id"], "rolle": "haupt"}]


def test_kapitaltransaktion_wie_vorschlag_prueft_vorhandene(mit_konto, ordner):
    con = mit_konto
    hand(con, art="kauf", isin=KRAN, datum="2026-01-02", stueck=100, netto=500)
    hid = hand(con, art="knockout", isin=KRAN, datum="2026-03-19", stueck=100, netto=12)
    u = m.umsatz("2026-03-20", "12.00", "kapitaltransaktion", isin=KRAN, stueck="100",
                 vorschlag={"art": "knock_out", "restwert": "12.00", "stueck": "100"})
    r = ein(con, ordner, m.kontoauszug([u]))[0]
    a = antworten.antworten(con, r["pruefpunkte"][0]["id"], "wie_vorschlag")
    assert a["buchungen"] == [hid] and anzahl(con, "SELECT count(*) FROM buchung WHERE art = 'knockout'") == 1


# --- Storno und Neuabrechnung -----------------------------------------------------------------------------------

ORIGINAL = m.ertrag(brutto="70.00", steuern="18.46", belegdatum="2026-05-25")
STORNO = m.ertrag(brutto="70.00", steuern="18.46", storno=True, belegdatum="2026-06-10")
NEU = m.ertrag(brutto="72.00", steuern="19.00", belegdatum="2026-06-10")


def _ertraege(con):
    return sorted((r[0], r[1]) for r in con.execute("SELECT netto_ct, storno_von IS NOT NULL FROM buchung WHERE aktiv = 1"))


@pytest.mark.parametrize("folge", list(itertools.permutations(["ORIGINAL", "STORNO", "NEU"])))
def test_jede_reihenfolge_in_getrennten_uploads(con, ordner, folge):
    """Auch Neuabrechnung vor Original: sobald Original und Storno da sind, löst sich alles ohne Zutun auf; zwischendurch
    nie Original plus Neuabrechnung (10454)."""
    for name in folge:
        ein(con, ordner, globals()[name])
        assert sum(n for n, _ in _ertraege(con)) in (0, 5154, 5300)
    assert _ertraege(con) == [(-5154, True), (5154, False), (5300, False)] and not offen(con)


@pytest.mark.parametrize("folge", list(itertools.permutations(["ORIGINAL", "STORNO", "NEU"])))
def test_jede_reihenfolge_im_selben_upload(con, ordner, folge):
    ein(con, ordner, *[globals()[n] for n in folge])
    assert _ertraege(con) == [(-5154, True), (5154, False), (5300, False)] and not offen(con)


def test_storno_pruefpunkt_erledigt_sich_nur_durch_buchen(con, ordner):
    r = ein(con, ordner, STORNO)[0]
    p = r["pruefpunkte"][0]
    assert (p["art"], m.zahl(con, "SELECT unterart FROM pruefpunkt WHERE id = ?", p["id"])) == ("eingang_ohne_beleg", "storno_ohne_original")
    hand(con, art="kauf", isin=KRAN, datum="2020-01-01", stueck=1, netto=1)
    ein(con, ordner, m.abrechnung())
    assert pruefpunkt_offen(con, p["id"])
    ein(con, ordner, ORIGINAL)
    assert not pruefpunkt_offen(con, p["id"])
    assert (-5154, True) in _ertraege(con)


def test_verkauf_vor_kauf_im_selben_upload(con, ordner):
    v = m.abrechnung(art="verkauf", datum="2026-03-13", beleg="2", stueck="40")
    k = m.abrechnung(art="kauf", datum="2026-03-13", zeit="09:00:00", beleg="1", stueck="40")
    r = ein(con, ordner, v, k)
    assert [x["ergebnis"] for x in r] == ["neu_gebucht", "neu_gebucht"] and not offen(con)


def test_verkauf_ohne_bestand_wartet_und_bucht_mit_spaeterem_kauf(con, ordner):
    r = ein(con, ordner, m.abrechnung(art="verkauf", datum="2026-03-20", beleg="2"))[0]
    assert r["ergebnis"] == "pruefliste" and r["pruefpunkte"][0]["art"] == "bestand_abweichung" and anzahl(con) == 0
    ein(con, ordner, m.abrechnung(beleg="1"))
    assert anzahl(con) == 2 and not offen(con)


# --- Depotzuordnung ohne Annahmen ---------------------------------------------------------------------------------------

def test_erster_beleg_einer_leeren_datenbank_legt_das_depot_an(tmp_path, ordner):
    con = m.leer(tmp_path / "leer.sqlite", depot=False)
    assert ein(con, ordner, m.abrechnung())[0]["ergebnis"] == "neu_gebucht"
    assert m.zahl(con, "SELECT count(*) FROM buchung WHERE depot_id = 'eigen'") == 1
    assert m.zahl(con, "SELECT bank_nummern FROM depot") == '["999999999901"]'
    assert ein(con, ordner, m.abrechnung(beleg="2"))[0]["ergebnis"] == "neu_gebucht" and not offen(con)


def test_neue_depotnummer_als_nachfolger(con, ordner):
    r = ein(con, ordner, m.abrechnung(depot="07"), m.abrechnung(depot="07", beleg="2"))
    assert [x["ergebnis"] for x in r] == ["pruefliste", "pruefliste"] and len(offen(con)) == 1
    antworten.antworten(con, offen(con)[0]["id"], "depot_zu", {"depot": "eigen"})
    assert anzahl(con, "SELECT count(*) FROM buchung WHERE depot_id = 'eigen'") == 2


def test_ignoriertes_depot(con, ordner):
    ein(con, ordner, m.abrechnung(depot="90"))
    antworten.antworten(con, offen(con)[0]["id"], "ignorieren")
    r = ein(con, ordner, m.abrechnung(depot="90", beleg="2"))[0]
    assert (r["ergebnis"], anzahl(con)) == ("ohne_buchungsinhalt", 0)
    assert m.zahl(con, "SELECT grund FROM dokument WHERE id = ?", r["dokument_id"]) == "Depot ignoriert"
    assert set(m.zahl(con, "SELECT group_concat(zustand) FROM dokument").split(",")) == {"ignoriert"}


def test_neues_verrechnungskonto_folgt_aus_der_abrechnung(con, ordner):
    a = ein(con, ordner, m.abrechnung(konto="9999999 03"))[0]
    ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf", belegnummer="1000001")]))
    assert not offen(con) and db.einstellung(con, "verrechnungskonten") == {"999999903": "eigen"}
    assert m.zahl(con, "SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung' AND buchung_id = ?", a["buchungen"][0]) == 1


def test_konto_ohne_wertpapierumsatz_ist_ohne_buchungsinhalt(con, ordner):
    r = ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-13", "-20.00", "zahlungsverkehr")]))[0]
    assert r["ergebnis"] == "ohne_buchungsinhalt" and not offen(con)


def test_kontozeile_ohne_depot_ueber_das_papier(tmp_path, ordner):
    """Zeile ohne Depotnummer, Konto gehört zu keinem eindeutigen Depot: das Papier entscheidet, auch wenn Lotwise von selbst bucht."""
    con = m.leer(tmp_path / "zwei.sqlite")
    con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zweit', 'Zweites', '[\"05\"]')")
    hand(con, art="kauf", isin=KRAN, datum="2026-01-02", stueck=100, netto=500, depot="zweit")
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    u = m.umsatz("2026-03-20", "12.00", "kapitaltransaktion", isin=KRAN, stueck="100", vorschlag={"art": "knock_out", "restwert": "12.00"})
    ein(con, ordner, m.kontoauszug([u]))
    assert offen(con) == [] and con.execute("SELECT depot_id FROM buchung WHERE art = 'knockout'").fetchone()[0] == "zweit"


# --- Ebene 2: Zusammenfassung und Teilbelege ----------------------------------------------------------------------------

def test_einzelbeleg_einer_gebuchten_zusammenfassung_ist_fassung(con, ordner):
    z = m.abrechnung(stueck="100", kurs="25.50", zusammenfassung=True, ordernummer="777",
                     teile=[("601", "60", "1530.00"), ("602", "40", "1020.00")])
    a = ein(con, ordner, z)[0]
    r = ein(con, ordner, m.abrechnung(stueck="40", beleg="602"))[0]
    assert (r["ergebnis"], r["fassung_von"]) == ("weitere_fassung", a["dokument_id"]) and anzahl(con) == 1
    r = ein(con, ordner, m.abrechnung(stueck="41", beleg="601"))[0]
    assert r["ergebnis"] == "pruefliste" and anzahl(con) == 1


# --- Löschen nur ohne Buchungsbezug ---------------------------------------------------------------------------------

def test_loeschen(con, ordner):
    privat = ein(con, ordner, m.datei(belegart="rechnungsabschluss"))[0]
    gebucht = ein(con, ordner, m.abrechnung())[0]
    pfad = ordner / m.zahl(con, "SELECT pfad FROM dokument WHERE id = ?", privat["dokument_id"])
    assert pfad.exists()
    assert annahme.loeschen(con, privat["dokument_id"], ordner) == [privat["dokument_id"]]
    assert not pfad.exists() and m.zahl(con, "SELECT count(*) FROM dokument WHERE id = ?", privat["dokument_id"]) == 0
    with pytest.raises(Konflikt) as e:
        annahme.loeschen(con, gebucht["dokument_id"], ordner)
    assert e.value.grund == "dokument_gebucht"


@pytest.mark.usefixtures("nur_fragen")
def test_loeschen_mit_fassung_und_pruefpunkt(con, ordner):
    a = ein(con, ordner, m.abrechnung(isin="ZZ00NEUE0012"))[0]
    f = ein(con, ordner, m.datei(m.abrechnung(isin="ZZ00NEUE0012"), salz="x"))[0]
    assert f["ergebnis"] == "weitere_fassung"
    assert sorted(annahme.loeschen(con, a["dokument_id"], ordner)) == sorted([a["dokument_id"], f["dokument_id"]])
    assert m.zahl(con, "SELECT count(*) FROM dokument") == 0


def test_neuabrechnung_vor_storno_wartet_statt_doppelt(con, ordner):
    ein(con, ordner, ORIGINAL)
    r = ein(con, ordner, NEU)[0]
    assert r["ergebnis"] == "pruefliste" and _ertraege(con) == [(5154, False)]
    assert m.zahl(con, "SELECT unterart FROM pruefpunkt WHERE status = 'offen'") == "neuabrechnung"


def test_ein_passender_und_handeingaben_mit_anderer_stueckzahl_verknuepft(con, ordner):
    anders = hand(con, art="kauf", isin=NORD, datum="2026-03-13", stueck=25, netto=650)
    passt = hand(con, art="kauf", isin=NORD, datum="2026-03-11", stueck=40, netto=1030)
    r = ein(con, ordner, m.abrechnung())[0]
    assert (r["ergebnis"], r["buchungen"]) == ("verknuepft", [passt])
    assert buchen.als_api(con, anders)["belege"] == [] and anzahl(con) == 2


def test_passender_und_gleiche_stueckzahl_anderer_betrag_bleibt_frage(con, ordner):
    hand(con, art="kauf", isin=NORD, datum="2026-03-13", stueck=40, netto=1030)
    hand(con, art="kauf", isin=NORD, datum="2026-03-12", stueck=40, netto=1800)
    assert ein(con, ordner, m.abrechnung())[0]["ergebnis"] == "pruefliste"


def test_zwei_depots_gleiche_endung_bleiben_getrennt(con, ordner):
    """Volle Nummer zählt: 999 1111111 01 ist nicht 999 9999999 01; Anzeige nur mit Endung."""
    r = ein(con, ordner, m.abrechnung(depot="999 1111111 01", beleg="5"))[0]
    p = offen(con)[0]
    assert r["ergebnis"] == "pruefliste" and p["unterart"] == "neues_depot"
    assert "1111111" not in p["text"] + (p["daten"] or "") and "…01" in p["text"]
    antworten.antworten(con, p["id"], "depot_neu", {"name": "Zweites"})
    ein(con, ordner, m.abrechnung(beleg="6"))
    assert sorted(r[0] for r in con.execute("SELECT depot_id FROM buchung")) == ["depot2", "eigen"]


def test_storno_eines_kaufs_bucht_keinen_ueberverkauf(con, ordner):
    """Gegen eine Verfälschung des Codes: auch ein Storno wird auf Überverkauf geprüft (Kauf storniert, Verkauf schon gebucht)."""
    ein(con, ordner, m.abrechnung(beleg="1", stueck="40"))
    ein(con, ordner, m.abrechnung(art="verkauf", beleg="2", stueck="40", datum="2026-03-15"))
    ein(con, ordner, m.abrechnung(beleg="19", stueck="40", storno=True, belegdatum="2026-03-20"))
    assert anzahl(con, "SELECT count(*) FROM buchung WHERE storno_von IS NOT NULL") == 0
    assert offen(con) and buchen.ueberverkauf(con) == {}


def test_gehoert_zu_braucht_gleichen_betrag(con, ordner):
    """Gegen eine Verfälschung des Codes: gleiche Stückzahl reicht nicht, auch der Betrag muss gleich sein."""
    p = ein(con, ordner, STORNO)[0]["pruefpunkte"][0]
    h = hand(con, art="dividende", isin=NORD, datum="2026-05-24", ex_tag="2026-05-20", stueck=100, brutto=58.46, steuern=18.46,
             netto=40)
    with pytest.raises(Regelverstoss):
        antworten.antworten(con, p["id"], "gehoert_zu", {"buchung_id": h})
    assert anzahl(con, "SELECT count(*) FROM buchung WHERE storno_von IS NOT NULL") == 0


@pytest.mark.parametrize("hand_vorher", [True, False])
def test_weiterer_prueft_weiter_auf_neuabrechnung(con, ordner, hand_vorher):
    """Eine ähnliche Hand-Dividende eines anderen Papiers verdrängt die Neuabrechnung nicht; auch
    nach „weiterer“ wartet der zweite Ertrag zum selben Termin auf das Storno, nie doppelt gebucht."""
    neu = m.ertrag(stueck="20", brutto="431.06", steuern="86.21", belegdatum="2026-06-03")
    orig = m.ertrag(stueck="20", brutto="431.06", steuern="112.08")
    sto = m.ertrag(stueck="20", brutto="431.06", steuern="112.08", storno=True, belegdatum="2026-06-03")
    h = lambda: hand(con, art="dividende", isin=m.ISIN["welt"], datum="2026-05-14", stueck=40, netto=338.21)
    if hand_vorher:
        h()
    ein(con, ordner, neu)
    ein(con, ordner, orig)
    if not hand_vorher:
        h()
    for p in offen(con, "doppelt_verdacht"):
        if p["unterart"] == "locker":
            antworten.antworten(con, p["id"], "weiterer")
    belege = "SELECT coalesce(sum(netto_ct), 0) FROM buchung WHERE aktiv = 1 AND art = 'dividende' AND quelle = 'import'"
    assert anzahl(con, belege) == 34485 and any(p["unterart"] == "neuabrechnung" for p in offen(con))
    ein(con, ordner, sto)
    assert anzahl(con, belege) == 34485 and not offen(con)


# --- der Beleg ist schon da, seine Buchung aber außer Kraft: nie still ohne Wirkung ---------------------------------

FUENFZIG = {"stueck": "50", "kurs": "25.50", "beleg": "7000091", "datum": "2026-04-14"}


def _ausser_kraft_und_noch_einmal(con, ordner, erster=None):
    (a,) = ein(con, ordner, erster or m.abrechnung(**FUENFZIG))
    buchen.ausser_kraft(con, a["buchungen"][0], "falsch")
    (b,) = annahme.einreichen(con, [("noch.pdf", m.datei(m.abrechnung(**FUENFZIG), salz=" "))], ordner, lesen=m.lesen)["dateien"]
    return a, b


@pytest.mark.parametrize("antwort, aktiv", [("weiterer", 1), ("fassung", 0)])
def test_weitere_fassung_einer_unwirksamen_buchung_fragt(con, ordner, antwort, aktiv):
    a, b = _ausser_kraft_und_noch_einmal(con, ordner)
    assert b["ergebnis"] == "pruefliste" and "zurückgenommen" in b["pruefpunkte"][0]["text"]
    (p,) = offen(con, "doppelt_verdacht")
    assert p["unterart"] == "fassung" and json.loads(p["daten"])["ausser_kraft"] == a["buchungen"]
    antworten.antworten(con, p["id"], antwort, {"dokument_id": a["dokument_id"]} if antwort == "fassung" else None)
    assert anzahl(con) == aktiv and offen(con, "doppelt_verdacht") == []
    annahme.wartende(con)                                                        # und dabei bleibt es
    assert anzahl(con) == aktiv and offen(con, "doppelt_verdacht") == []


@pytest.mark.parametrize("antwort, aktiv", [("weiterer", 1), ("fassung", 0)])
def test_teil_einer_unwirksamen_zusammenfassung_fragt(con, ordner, antwort, aktiv):
    z = m.abrechnung(stueck="50", kurs="25.50", datum="2026-04-14", zusammenfassung=True, ordernummer="778", teile=[("7000091", "50", "1275.00")])
    a, b = _ausser_kraft_und_noch_einmal(con, ordner, z)
    assert b["ergebnis"] == "pruefliste" and "zurückgenommen" in b["pruefpunkte"][0]["text"], b
    antworten.antworten(con, b["pruefpunkte"][0]["id"], antwort, {"dokument_id": a["dokument_id"]} if antwort == "fassung" else None)
    assert anzahl(con) == aktiv and offen(con, "doppelt_verdacht") == []


def test_dieselbe_datei_einer_unwirksamen_buchung_sagt_es(con, ordner):
    e = m.abrechnung(**FUENFZIG)
    (a,) = ein(con, ordner, e)
    (b,) = ein(con, ordner, e)
    assert b["ergebnis"] == "schon_vorhanden" and "ausser_kraft" not in b
    buchen.ausser_kraft(con, a["buchungen"][0], "falsch")
    (b,) = ein(con, ordner, e)
    assert b["ergebnis"] == "schon_vorhanden" and b["ausser_kraft"] == a["buchungen"]


def test_weitere_fassung_einer_wirksamen_buchung_fragt_nicht(con, ordner):
    ein(con, ordner, m.abrechnung(**FUENFZIG))
    (b,) = annahme.einreichen(con, [("noch.pdf", m.datei(m.abrechnung(**FUENFZIG), salz=" "))], ordner, lesen=m.lesen)["dateien"]
    assert b["ergebnis"] == "weitere_fassung" and "ausser_kraft" not in b and offen(con) == []


def test_wieder_in_kraft_schliesst_die_frage(con, ordner):
    """Die alte Buchung zählt wieder: Die Frage behauptete sonst etwas Falsches, und „Ja, buchen“ ergäbe 100 statt 50 Stück."""
    a, b = _ausser_kraft_und_noch_einmal(con, ordner)
    (p,) = offen(con, "doppelt_verdacht")
    buchen.ruecknehmen(con, con.execute("SELECT max(id) FROM korrektur WHERE feld = 'aktiv'").fetchone()[0], "doch richtig")
    assert offen(con) == [] and anzahl(con) == 1
    assert con.execute("SELECT fassung_von, zustand FROM dokument WHERE id = ?", (b["dokument_id"],)).fetchone()[:] == (a["dokument_id"], "gebucht")
    with pytest.raises(Konflikt) as f:
        antworten.antworten(con, p["id"], "weiterer")
    assert f.value.grund == "schon_beantwortet" and "von selbst erledigt" in str(f.value) and anzahl(con) == 1


def test_ja_buchen_prueft_die_alte_buchung_selbst(con, ordner, monkeypatch):
    """Auch wenn die Frage noch offen steht (hier: ohne die Nachbewertung), bucht die Antwort nichts doppelt."""
    _ausser_kraft_und_noch_einmal(con, ordner)
    (p,) = offen(con, "doppelt_verdacht")
    with monkeypatch.context() as mp:
        mp.setattr(db, "NACHBEWERTUNG", [])
        buchen.ruecknehmen(con, con.execute("SELECT max(id) FROM korrektur WHERE feld = 'aktiv'").fetchone()[0], "doch richtig")
        with pytest.raises(Konflikt) as f:
            antworten.antworten(con, p["id"], "weiterer")
    assert f.value.grund == "wieder_in_kraft" and "zählt wieder" in str(f.value) and anzahl(con) == 1


@pytest.mark.parametrize("zuletzt", ["alte", "neue"])
def test_wieder_in_kraft_sagt_dass_der_beleg_doppelt_zaehlt(con, ordner, zuletzt):
    """Nach „Ja, buchen“ kommt die alte Buchung (oder nach ihr die neue) über den Verlauf zurück: erlaubt, aber nie ohne Hinweis."""
    from lotwise.web.routen_buchungen import ruecknahme
    a, _ = _ausser_kraft_und_noch_einmal(con, ordner)
    alt = con.execute("SELECT max(id) FROM korrektur WHERE feld = 'aktiv'").fetchone()[0]
    neu = antworten.antworten(con, offen(con, "doppelt_verdacht")[0]["id"], "weiterer")["buchungen"]
    if zuletzt == "neue":
        (k,) = buchen.ausser_kraft(con, neu[0], "doch die alte")
        assert "hinweis" not in ruecknahme(alt, None, con) and anzahl(con) == 1           # nur eine zählt: nichts zu sagen
        alt, a = k, {"buchungen": neu}
    r = ruecknahme(alt, None, con)
    assert anzahl(con) == 2 and r["buchung"]["id"] == a["buchungen"][0]
    assert "zählt jetzt doppelt" in r["hinweis"] and "14.04.2026" in r["hinweis"]


def test_wieder_in_kraft_ohne_zweiten_beleg_bleibt_ohne_hinweis(con, ordner):
    from lotwise.web.routen_buchungen import ruecknahme
    (a,) = ein(con, ordner, m.abrechnung(**FUENFZIG))
    (k,) = buchen.ausser_kraft(con, a["buchungen"][0], "falsch")
    assert "hinweis" not in ruecknahme(k, None, con)

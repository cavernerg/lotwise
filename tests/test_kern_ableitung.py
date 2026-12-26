"""Ableitung der Tranchen: Rechenbeispiele exakt, jede Buchungsart, Verbrauchsfolge, Staub, Bezugsrechte, offener Einstand, fehlender Ex-Tag."""
from fractions import Fraction

import pytest

from lotwise.kern.ableitung import ableiten, bestand, faktor
from tests.muster.depot import bezug, dokument, kein_kurs, leere_db, papier, roh

MIO = 10**6


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "a.sqlite")
    papier(c, "ZZ00BSPL0001", "Beispiel AG", pid=1)
    papier(c, "ZZ00TOCH0002", "Tochter AG", pid=2)
    return c


def tr(ergebnis, tid):
    return next(t for t in ergebnis.tranchen if t["id"] == tid)


def zwei_kaeufe_verkauf_split(con):
    roh(con, "kauf", "2020-03-02", id=1, stueck_e6=10 * MIO, brutto_ct=99000, gebuehren_ct=1000, netto_ct=100000, kurs=99.0, kurs_waehrung="EUR")
    roh(con, "kauf", "2020-06-01", id=2, stueck_e6=5 * MIO, netto_ct=60000)
    roh(con, "dividende", "2020-11-20", id=3, ex_tag="2020-11-16", brutto_ct=1500, steuern_ct=395, netto_ct=1105)
    roh(con, "verkauf", "2021-01-04", id=4, stueck_e6=12 * MIO, brutto_ct=144000, gebuehren_ct=1200, steuern_ct=2800, netto_ct=140000)
    roh(con, "split", "2022-07-01", id=5, verh_z=3, verh_n=1)


def test_zwei_kaeufe_verkauf_und_split_exakt(con):
    zwei_kaeufe_verkauf_split(con)
    e = ableiten(con, kein_kurs)
    t1, t2 = tr(e, 1), tr(e, 2)
    assert (t1["einstand"], t2["einstand"]) == (1000.00, 600.00)
    assert [(a["brutto"], a["gebuehren"], a["steuern"], a["netto"]) for a in t1["abgaenge"] + t2["abgaenge"]] == [
        (1200.00, 10.00, 23.33, 1166.67), (240.00, 2.00, 4.67, 233.33)]
    assert [(x["brutto"], x["netto"], x["datum"], x["typ"]) for x in t1["ertraege"] + t2["ertraege"]] == [
        (10.00, 7.37, "2020-11-20", "dividende"), (5.00, 3.68, "2020-11-20", "dividende")]
    assert (t2["stueck_orig"], t2["faktor"], t2["stueck"], t2["rest"]) == (5, 3, 15, 9)
    assert t1["abgaenge"][0]["stueck"] == 30 and t1["abgaenge"][0]["stueck_orig"] == 10
    assert t2["abgaenge"][0]["stueck"] == 6 and t2["abgaenge"][0]["stueck_orig"] == 2
    assert t1["rest"] == 0 and t1["kurs"] == 99.0 and t1["herkunft"] == "ohne_beleg"
    assert e.ueberverkauf == {} and e.folge == "fifo"


def test_faktor_und_bestand_je_stueckelung(con):
    zwei_kaeufe_verkauf_split(con)
    assert faktor(con, 1, "2022-06-30") == 3 and faktor(con, 1, "2022-07-01") == 1
    assert isinstance(faktor(con, 1, "2020-01-01"), Fraction)
    assert bestand(con, "eigen", 1, "2020-12-31") == 15 * MIO
    assert bestand(con, "eigen", 1, "2021-01-04") == 3 * MIO
    assert bestand(con, "eigen", 1, "2022-07-01") == 9 * MIO


def test_herkunft_mit_beleg_und_korrigiert(con):
    zwei_kaeufe_verkauf_split(con)
    dokument(con, 7)
    bezug(con, 1, 7)
    con.execute("INSERT INTO korrektur(buchung_id,feld,wert_alt,wert_neu,grund) VALUES (2,'netto_ct','59000','60000','eigene Angabe')")
    e = ableiten(con, kein_kurs)
    assert tr(e, 1)["herkunft"] == "kauf" and tr(e, 1)["beleg"] == "dok/7" and not tr(e, 1)["ohne_beleg"]
    assert tr(e, 2)["korrigiert"] == ["netto"] and tr(e, 1)["korrigiert"] == []


def test_abspaltung_wertuebertrag(con):
    # 2 Stück zu 15,00 -> 30,00; Mutter 30,00/27,00; Steuer nur am Ertrag der Mutter
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "abspaltung", "2022-10-06", papier_id=2, id=2, stueck_e6=2 * MIO, netto_ct=3000, steuern_ct=300,
        gegen_papier_id=1, einstand_quelle="marktwert")
    e = ableiten(con, kein_kurs)
    assert tr(e, 2)["einstand"] == 30.00 and tr(e, 2)["steuern"] == 0 and tr(e, 2)["isin"] == "ZZ00TOCH0002"
    assert [(x["typ"], x["brutto"], x["netto"]) for x in tr(e, 1)["ertraege"]] == [("sachdividende", 30.00, 27.00)]


def test_barspitze_ist_dividende(con):
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "dividende", "2022-03-23", id=2, unterart="barspitze", netto_ct=1287)
    assert tr(ableiten(con, kein_kurs), 1)["ertraege"][0]["netto"] == 12.87


def test_wahldividende_mit_und_ohne_sachdividende(con):
    roh(con, "kauf", "2018-02-07", id=1, stueck_e6=100 * MIO, netto_ct=100000)
    roh(con, "wahldividende", "2019-08-14", id=2, stueck_e6=4 * MIO, netto_ct=7400, gegen_papier_id=1, ex_tag="2019-07-23",
        einstand_quelle="rechnerisch")
    roh(con, "wahldividende", "2020-09-09", id=3, stueck_e6=4 * MIO, netto_ct=8000)
    e = ableiten(con, kein_kurs)
    assert [(x["typ"], x["netto"], x["datum"]) for x in tr(e, 1)["ertraege"]] == [("sachdividende", 74.00, "2019-08-14")]
    assert tr(e, 2)["ertraege"] == [] and tr(e, 3)["einstand"] == 80.00 and tr(e, 2)["herkunft"] == "wahldividende"


def test_bezugsrecht_verkauf_zukauf_ausuebung(con):
    roh(con, "kauf", "2022-06-14", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "bezugsrecht", "2023-04-27", id=2, unterart="verkauf", brutto_ct=2350, steuern_ct=610, netto_ct=1740)
    roh(con, "bezug", "2023-05-17", id=3, stueck_e6=3 * MIO, netto_ct=8000)
    roh(con, "bezugsrecht", "2023-05-04", id=4, unterart="kauf", brutto_ct=-265, netto_ct=-265, gehoert_zu=3)
    e = ableiten(con, kein_kurs)
    assert [x["typ"] for x in tr(e, 1)["ertraege"]] == ["bezugsrecht"]
    assert tr(e, 3)["einstand"] == 82.65 and tr(e, 3)["ertraege"] == []
    assert {t["id"] for t in e.tranchen} == {1, 3}


def test_kapitalrueckzahlung_und_tilgung(con):
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "kapitalrueckzahlung", "2022-05-02", id=2, netto_ct=2000)
    roh(con, "rueckzahlung", "2023-05-02", id=3, stueck_e6=10 * MIO, netto_ct=100000)
    t = tr(ableiten(con, kein_kurs), 1)
    assert t["ertraege"][0]["typ"] == "kapitalrueckzahlung" and t["abgaenge"][0]["art"] == "rueckzahlung" and t["rest"] == 0


def test_storno_mit_neuabrechnung_entfaellt(con):
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "dividende", "2021-05-20", id=2, netto_ct=1105)
    roh(con, "dividende", "2021-05-20", id=3, netto_ct=-1105, brutto_ct=-1105, storno_von=2)
    roh(con, "dividende", "2021-05-20", id=4, netto_ct=1200)
    e = ableiten(con, kein_kurs)
    assert [x["buchung_id"] for x in tr(e, 1)["ertraege"]] == [4]


def test_storno_ohne_aktives_original_wird_gemeldet(con):
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "dividende", "2021-05-20", id=2, netto_ct=1105, aktiv=0)
    roh(con, "dividende", "2021-05-20", id=3, netto_ct=-1105, storno_von=2)
    e = ableiten(con, kein_kurs)
    assert tr(e, 1)["ertraege"] == [] and [h["buchung_id"] for h in e.hinweise if h["art"] == "storno_ohne_original"] == [3]


def test_knockout_restwert_null_erlaubt(con):
    roh(con, "kauf", "2024-01-04", id=1, stueck_e6=1000 * MIO, netto_ct=50000)
    roh(con, "knockout", "2024-11-14", id=2, stueck_e6=1000 * MIO, netto_ct=0)
    a = tr(ableiten(con, kein_kurs), 1)["abgaenge"][0]
    assert (a["art"], a["brutto"], a["netto"]) == ("knockout", 0, 0)


def test_einlieferung_ohne_kurs_bleibt_einstand_offen(con):
    roh(con, "einlieferung", "2017-09-11", id=1, stueck_e6=25 * MIO, einstand_quelle="marktwert", datum_von="2017-03-01",
        datum_bis="2017-10-31", notiz="Eingang angenommen")
    e = ableiten(con, kein_kurs)
    t = tr(e, 1)
    assert t["einstand"] is None and t["einstand_offen"] and (t["datum_von"], t["datum_bis"]) == ("2017-03-01", "2017-10-31")
    assert [h["art"] for h in e.hinweise] == ["einstand_offen"]


def test_kauf_ohne_abrechnung_aus_steuerunterlagen(con):
    roh(con, "kauf", "2017-04-19", id=1, stueck_e6=130 * MIO, netto_ct=742630, einstand_quelle="steuer", quelle="altbestand")
    t = tr(ableiten(con, kein_kurs), 1)
    assert (t["herkunft"], t["einstand_quelle"], t["quelle"]) == ("ohne_beleg", "steuer", "altbestand")


def test_anleihe_in_prozent_nennwert(con):
    roh(con, "einlieferung", "2017-04-19", id=1, stueck_e6=17000 * MIO, netto_ct=1700000, einstand_quelle="nennwert", einheit="prozent")
    t = tr(ableiten(con, kein_kurs), 1)
    assert (t["stueck"], t["einstand"], t["einheit"]) == (17000, 17000.00, "prozent")


def test_ertrag_nach_vollstaendigem_verkauf_400_tage(con):
    roh(con, "kauf", "2020-01-02", id=1, stueck_e6=6 * MIO, netto_ct=60000)
    roh(con, "kauf", "2020-02-03", id=2, stueck_e6=3 * MIO, netto_ct=30000)
    roh(con, "verkauf", "2021-03-01", id=3, stueck_e6=9 * MIO, netto_ct=99000)
    roh(con, "dividende", "2021-05-20", id=4, ex_tag="2021-05-17", netto_ct=900)
    roh(con, "dividende", "2022-06-20", id=5, ex_tag="2022-06-17", netto_ct=900)  # > 400 Tage nach dem Verkauf
    e = ableiten(con, kein_kurs)
    assert [x["netto"] for x in tr(e, 1)["ertraege"]] == [6.00] and [x["netto"] for x in tr(e, 2)["ertraege"]] == [3.00]
    assert [h["buchung_id"] for h in e.hinweise if h["art"] == "ertrag_ohne_bestand"] == [5]


def test_ertrag_bestand_am_ex_tag_vor_abgaengen_ohne_kauf_des_tages(con):
    roh(con, "kauf", "2020-01-02", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "kauf", "2021-05-17", id=2, stueck_e6=10 * MIO, netto_ct=100000)   # am Ex-Tag gekauft: ohne Dividende
    roh(con, "verkauf", "2021-05-17", id=3, stueck_e6=10 * MIO, netto_ct=100000)  # am Ex-Tag verkauft: mit Dividende
    roh(con, "dividende", "2021-05-20", id=4, ex_tag="2021-05-17", netto_ct=1000)
    e = ableiten(con, kein_kurs)
    assert [x["netto"] for x in tr(e, 1)["ertraege"]] == [10.00] and tr(e, 2)["ertraege"] == []


def test_kennungswechsel_umtausch_in_anderes_papier(con):
    roh(con, "kauf", "2020-01-02", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "dividende", "2020-06-02", id=2, netto_ct=500)
    roh(con, "kennungswechsel", "2021-01-04", papier_id=2, id=3, verh_z=1, verh_n=2, gegen_papier_id=1)
    roh(con, "verkauf", "2021-06-01", papier_id=2, id=4, stueck_e6=2 * MIO, netto_ct=30000)
    e = ableiten(con, kein_kurs)
    t = tr(e, 1)
    assert (t["isin"], t["stueck"], t["faktor"], t["rest"]) == ("ZZ00TOCH0002", 5, 0.5, 3)
    assert t["ertraege"][0]["netto"] == 5.00 and t["abgaenge"][0]["stueck_orig"] == 4
    assert bestand(con, "eigen", 1, "2020-12-31") == 10 * MIO and bestand(con, "eigen", 1, "2021-01-04") == 0
    assert bestand(con, "eigen", 2, "2020-12-31") == 0 and bestand(con, "eigen", 2, "2021-06-01") == 3 * MIO


def test_gebuehr_und_steuer_ohne_papier_ins_konto(con):
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "gebuehr", "2024-12-31", papier_id=None, unterart="depotentgelt", netto_ct=-4200)
    roh(con, "gebuehr", "2024-06-30", papier_id=None, unterart="depotentgelt", netto_ct=-4200)
    roh(con, "steuer", "2024-03-01", papier_id=None, unterart="quellensteuer_erstattung", netto_ct=1234)
    roh(con, "gebuehr", "2024-10-03", id=9, unterart="kapitalmassnahme", netto_ct=-1360)
    roh(con, "vorabpauschale", "2024-01-02", id=10, brutto_ct=0, netto_ct=-512)
    e = ableiten(con, kein_kurs)
    assert e.konto == [{"depot": "eigen", "jahr": "2024", "depotentgelt": -84.00, "quellensteuer_erstattung": 12.34}]
    assert [(x["typ"], x["brutto"], x["netto"]) for x in tr(e, 1)["ertraege"]] == [
        ("vorabpauschale", 0, -5.12), ("gebuehr", -13.60, -13.60)]


def test_ohne_ex_tag_zahltag_mit_hinweis(con):
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "dividende", "2021-05-20", id=2, netto_ct=876)
    assert [h["art"] for h in ableiten(con, kein_kurs).hinweise] == ["ohne_ex_tag"]


def test_ueberverkauf_bucht_nur_den_zugeordneten_teil(con):
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "verkauf", "2021-02-01", id=2, stueck_e6=12 * MIO, brutto_ct=12000, netto_ct=12000)
    e = ableiten(con, kein_kurs)
    assert e.ueberverkauf == {2: 2 * MIO}
    assert tr(e, 1)["abgaenge"][0]["netto"] == 100.00 and tr(e, 1)["rest"] == 0
    assert [h["art"] for h in e.hinweise] == ["ueberverkauf"]


# --- Verbrauchsfolge und Grenzfälle ---

def gleicher_tag(con):
    roh(con, "kauf", "2020-01-02", id=1, zeit="10:00:00", stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "verkauf", "2020-02-03", id=2, zeit="10:00:00", stueck_e6=5 * MIO, netto_ct=60000)
    roh(con, "kauf", "2020-02-03", id=3, zeit="15:00:00", stueck_e6=5 * MIO, netto_ct=61000)


@pytest.mark.parametrize("folge, erwartet", [("fifo", {1: 5, 3: 5}), ("lifo", {1: 5, 3: 5}), ("anteilig", {1: 5, 3: 5})])
def test_verkauf_morgens_trifft_nie_den_kauf_vom_nachmittag(con, folge, erwartet):
    gleicher_tag(con)
    e = ableiten(con, kein_kurs, folge)
    assert {t["id"]: t["rest"] for t in e.tranchen} == erwartet and e.ueberverkauf == {}


def test_lifo_nimmt_den_letzten_vorhandenen_kauf(con):
    roh(con, "kauf", "2020-01-02", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    roh(con, "kauf", "2020-01-03", id=2, stueck_e6=10 * MIO, netto_ct=110000)
    roh(con, "verkauf", "2020-02-03", id=3, stueck_e6=12 * MIO, netto_ct=130000)
    assert {t["id"]: t["rest"] for t in ableiten(con, kein_kurs, "lifo").tranchen} == {1: 8, 2: 0}
    assert {t["id"]: t["rest"] for t in ableiten(con, kein_kurs, "anteilig").tranchen} == {1: 4, 2: 4}
    assert {t["id"]: t["rest"] for t in ableiten(con, kein_kurs, "fifo").tranchen} == {1: 0, 2: 8}


def test_lifo_gleiches_datum_umgekehrt_nach_zeit_und_id(con):
    roh(con, "kauf", "2020-01-02", id=1, zeit="09:00:00", stueck_e6=1 * MIO, netto_ct=1000)
    roh(con, "kauf", "2020-01-02", id=2, zeit="11:00:00", stueck_e6=1 * MIO, netto_ct=1000)
    roh(con, "kauf", "2020-01-02", id=3, zeit="11:00:00", stueck_e6=1 * MIO, netto_ct=1000)
    roh(con, "verkauf", "2020-01-05", id=4, stueck_e6=1 * MIO, netto_ct=1000)
    assert {t["id"]: t["rest"] for t in ableiten(con, kein_kurs, "lifo").tranchen} == {1: 1, 2: 1, 3: 0}
    assert {t["id"]: t["rest"] for t in ableiten(con, kein_kurs, "fifo").tranchen} == {1: 0, 2: 1, 3: 1}


def test_folge_aus_einstellung(con):
    gleicher_tag(con)
    con.execute("UPDATE einstellung SET wert='\"lifo\"' WHERE schluessel='verbrauchsfolge'")
    assert ableiten(con, kein_kurs).folge == "lifo"


@pytest.mark.parametrize("folge", ["fifo", "lifo", "anteilig"])
def test_zusammenlegung_laesst_keinen_staub(con, folge):
    for i in (1, 2, 3):
        roh(con, "kauf", f"2020-01-0{i}", id=i, stueck_e6=MIO, netto_ct=1000)
    roh(con, "split", "2020-03-01", id=4, verh_z=1, verh_n=3)
    roh(con, "verkauf", "2020-04-01", id=5, stueck_e6=MIO, netto_ct=2900)
    e = ableiten(con, kein_kurs, folge)
    assert [t["rest"] for t in e.tranchen] == [0, 0, 0] and e.ueberverkauf == {} and e.hinweise == []


def test_teilverkauf_vor_zusammenlegung(con):
    roh(con, "kauf", "2020-01-01", id=1, stueck_e6=2 * MIO, netto_ct=2000)
    roh(con, "verkauf", "2020-02-01", id=2, stueck_e6=1 * MIO, netto_ct=1000)
    roh(con, "split", "2020-03-01", id=3, verh_z=1, verh_n=3)
    roh(con, "verkauf", "2020-04-01", id=4, stueck_e6=333333, netto_ct=1000)
    e = ableiten(con, kein_kurs)
    assert tr(e, 1)["rest"] == 0 and e.ueberverkauf == {}


def test_anteilig_viele_teilverkaeufe_summe_bleibt(con):
    for i in range(1, 8):
        roh(con, "kauf", f"2020-01-{i:02d}", id=i, stueck_e6=7 * MIO + i, netto_ct=7000)
    for j in range(1, 10):
        roh(con, "verkauf", f"2020-03-{j:02d}", id=100 + j, stueck_e6=3 * MIO + 333333, netto_ct=3000)
    rest = {f: round(sum(t["rest"] for t in ableiten(con, kein_kurs, f).tranchen) * MIO) for f in ("fifo", "lifo", "anteilig")}
    assert rest == {"fifo": 49 * MIO + 28 - 9 * (3 * MIO + 333333)} | {"lifo": rest["fifo"], "anteilig": rest["fifo"]}


def test_einfuegereihenfolge_egal(tmp_path):
    import random
    zeilen = [("kauf", "2020-03-02", dict(id=1, stueck_e6=10 * MIO, netto_ct=100000)),
              ("kauf", "2020-03-02", dict(id=2, stueck_e6=5 * MIO, netto_ct=60000)),
              ("dividende", "2020-11-20", dict(id=3, ex_tag="2020-11-16", netto_ct=1105)),
              ("verkauf", "2021-01-04", dict(id=4, stueck_e6=12 * MIO, netto_ct=140000)),
              ("split", "2020-07-01", dict(id=5, verh_z=3, verh_n=1))]
    ergebnisse = set()
    for n in range(20):
        random.Random(n).shuffle(zeilen)
        c = leere_db(tmp_path / f"r{n}.sqlite")
        papier(c, "ZZ00BSPL0001", pid=1)
        for art, d, f in zeilen:
            roh(c, art, d, **f)
        ergebnisse.add(repr(ableiten(c, kein_kurs)))
    assert len(ergebnisse) == 1


# Angezeigte Stück je Kauf: Verkäufe und Rest ergeben zusammen genau den Kauf (sonst bleibt im nächsten Jahr eine Geisterzeile)

def _e6(t):
    return round(t["stueck"] * MIO), [round(a["stueck"] * MIO) for a in t["abgaenge"]], round(t["rest"] * MIO)


@pytest.mark.parametrize("folge", ["fifo", "lifo", "anteilig"])
def test_drei_drittel_ergeben_den_ganzen_kauf(con, folge):
    """3 Stück gekauft, an drei Tagen je 1 verkauft, danach 3 zu 1 zusammengelegt: heute 1 Stück, je Verkauf ein Drittel."""
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=3 * MIO, netto_ct=30000)
    for i, tag in enumerate(("2021-02-01", "2021-03-01", "2021-04-01")):
        roh(con, "verkauf", tag, id=2 + i, stueck_e6=MIO, netto_ct=11000)
    roh(con, "split", "2022-01-03", id=9, verh_z=1, verh_n=3)
    (t,) = ableiten(con, kein_kurs, folge).tranchen
    assert _e6(t) == (1_000_000, [333_334, 333_333, 333_333], 0)       # vorher dreimal 333.333, zusammen 0,999999
    assert [a["stueck_orig"] for a in t["abgaenge"]] == [1, 1, 1]


def test_verkaeufe_und_rest_nach_zusammenlegung(con):
    """Drei Käufe zu 1, 3 zu 1 zusammengelegt (je 1/3), dann 0,5 verkauft: der erste ganz (1/3), der zweite zur Hälfte (1/6)."""
    for i in (1, 2, 3):
        roh(con, "kauf", f"2021-01-0{i + 3}", id=i, stueck_e6=MIO, netto_ct=10000)
    roh(con, "split", "2022-01-03", id=8, verh_z=1, verh_n=3)
    roh(con, "verkauf", "2022-02-01", id=9, stueck_e6=500_000, netto_ct=20000)
    e = ableiten(con, kein_kurs, "fifo").tranchen
    for t in e:
        ganz, ab, rest = _e6(t)
        assert ganz == sum(ab) + rest and abs(ganz - 333_333) <= 1
    assert _e6(e[0])[2] == 0 and sum(_e6(t)[2] for t in e) == 500_000


def test_staub_nach_dem_letzten_verkauf_zaehlt_als_verkauft(con):
    """Die Bank druckt 0,3333 je Verkauf: 0,0001 Stück Rest gelten als 0 und fehlen auch in den Verkäufen nicht."""
    roh(con, "kauf", "2021-01-04", id=1, stueck_e6=MIO, netto_ct=30000)
    for i, tag in enumerate(("2021-02-01", "2021-03-01", "2021-04-01")):
        roh(con, "verkauf", tag, id=2 + i, stueck_e6=333_300, netto_ct=11000)
    ganz, ab, rest = _e6(ableiten(con, kein_kurs).tranchen[0])
    assert (ganz, sum(ab), rest) == (MIO, MIO, 0)


def test_kauf_ohne_verkauf_behaelt_seine_gerundeten_stueck(con):
    """Acht Käufe zu 1, 3 zu 1 zusammengelegt: jeder zeigt 0,333333; nur der Rest gleicht die Summe 2,666667 aus."""
    for i in range(1, 9):
        roh(con, "kauf", "2021-01-04", id=i, stueck_e6=MIO, netto_ct=10000)
    roh(con, "split", "2022-01-03", id=9, verh_z=1, verh_n=3)
    e = [_e6(t) for t in ableiten(con, kein_kurs).tranchen]
    assert {ganz for ganz, _, _ in e} == {333_333} and sum(rest for _, _, rest in e) == 2_666_667

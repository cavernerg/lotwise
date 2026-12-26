"""Regeln der Tabelle buchung (CHECK, Auslöser, Verweise), die ein Nutzer über Handbuchung, Korrektur oder Dateiimport
auslösen kann: vorher als Feldfehler am API-Feld, nie als „Regel verletzt“ ohne Feld."""
import pytest

from lotwise.kern import buchen
from lotwise.kern.buchen import Regelverstoss
from tests.muster.depot import leere_db, papier

A, B = "ZZ00BSPL0001", "ZZ00TOCH0002"
KAUF = {"art": "kauf", "isin": A, "datum": "2026-03-02", "stueck": 10, "netto": 1000.0}


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "b.sqlite")
    papier(c, A, "Beispiel AG", pid=1)
    papier(c, B, "Tochter AG", pid=2)
    yield c
    c.close()


def _feldfehler(fn):
    with pytest.raises(Regelverstoss) as e:
        fn()
    felder = e.value.felder
    assert "buchung" not in felder, felder
    return felder


ANLEGEN = {
    "zugang_netto_negativ": ({**KAUF, "netto": -5}, "netto"),
    "eingang_netto_negativ": ({"art": "einlieferung", "isin": A, "datum": "2026-03-02", "stueck": 1, "netto": -5}, "netto"),
    "eingang_eigen_ohne_netto": ({"art": "einlieferung", "isin": A, "datum": "2026-03-02", "stueck": 1,
                                 "einstand_quelle": "eigen"}, "netto"),
    "verkauf_brutto_negativ": ({"art": "verkauf", "isin": A, "datum": "2026-03-05", "stueck": 1, "brutto": -1, "gebuehren": 10,
                                "netto": -11}, "brutto"),
    "verkauf_netto_zu_klein": ({"art": "verkauf", "isin": A, "datum": "2026-03-05", "stueck": 1, "gebuehren": 5, "netto": -20},
                               "netto"),
    "auslieferung_netto_negativ": ({"art": "auslieferung", "isin": A, "datum": "2026-03-05", "stueck": 1, "netto": -5}, "netto"),
    "fremdwaehrung_ohne_waehrung": ({**KAUF, "betrag_fw_brutto": 1100}, "waehrung_fw"),
    "fremdwaehrung_falsch": ({**KAUF, "betrag_fw_brutto": 1100, "waehrung_fw": "US"}, "waehrung_fw"),
    "umtausch_in_sich_selbst": ({"art": "kennungswechsel", "isin": A, "gegen_isin": A, "datum": "2026-03-05", "verh_z": 1,
                                 "verh_n": 1}, "gegen_isin"),
    "wahldividende_fremdes_gegenpapier": ({"art": "wahldividende", "isin": A, "gegen_isin": B, "datum": "2026-03-05",
                                           "stueck": 1, "netto": 10}, "gegen_isin"),
    "datum_von_nach_datum": ({**KAUF, "datum_von": "2026-03-03"}, "datum_von"),
    "datum_bis_vor_datum": ({**KAUF, "datum_bis": "2026-03-01"}, "datum_bis"),
    "unbekanntes_depot": ({**KAUF, "depot": "fremd"}, "depot"),
    "gehoert_zu_unbekannt": ({"art": "bezugsrecht", "isin": A, "datum": "2026-03-05", "netto": -3, "gehoert_zu": 999},
                             "gehoert_zu"),
}


@pytest.mark.parametrize("fall", sorted(ANLEGEN))
def test_anlegen_meldet_feld(con, fall):
    b, feld = ANLEGEN[fall]
    assert feld in _feldfehler(lambda: buchen.anlegen(con, {**b, "quelle": "hand"}))
    p = buchen.pruefe(con, {**b, "quelle": "hand"})
    assert not p.gueltig and feld in p.fehler and "buchung" not in p.fehler


def test_gehoert_zu_nur_auf_bezug(con):
    kauf = buchen.anlegen(con, {**KAUF, "quelle": "hand"})
    b = {"art": "bezugsrecht", "isin": A, "datum": "2026-03-05", "netto": -3, "gehoert_zu": kauf, "quelle": "hand"}
    assert "gehoert_zu" in _feldfehler(lambda: buchen.anlegen(con, b))


def test_storno_anderes_papier_und_zweites_storno(con):
    kauf = buchen.anlegen(con, {**KAUF, "quelle": "hand"})
    buchen.anlegen(con, {**KAUF, "isin": B, "quelle": "hand"})
    assert "storno_von" in _feldfehler(lambda: buchen.anlegen(con, {**KAUF, "isin": B, "storno_von": kauf, "quelle": "hand"}))
    buchen.anlegen(con, {**KAUF, "storno_von": kauf, "quelle": "hand"})
    assert "storno_von" in _feldfehler(lambda: buchen.anlegen(con, {**KAUF, "storno_von": kauf, "quelle": "hand"}))


def test_dateiimport_meldet_feld_und_zeile(con):
    with pytest.raises(Regelverstoss) as e:
        buchen.anlegen_stapel(con, "lotwise", "a" * 64, [KAUF, {**KAUF, "netto": -5}])
    assert "netto" in e.value.felder and e.value.daten["zeile"] == 2


def _verkauf(con):
    buchen.anlegen(con, {**KAUF, "quelle": "hand"})
    return buchen.anlegen(con, {"art": "verkauf", "isin": A, "datum": "2026-03-05", "stueck": 1, "netto": 90, "gebuehren": 5,
                                "quelle": "hand"})


KORREKTUR = {
    "zugang_netto_negativ": (lambda c: buchen.anlegen(c, {**KAUF, "quelle": "hand"}), {"netto": -5}, "netto"),
    "pflichtfeld_leeren": (lambda c: buchen.anlegen(c, {**KAUF, "quelle": "hand"}), {"isin": None}, "isin"),
    "eingang_netto_leeren": (lambda c: buchen.anlegen(c, {"art": "einlieferung", "isin": A, "datum": "2026-03-02", "stueck": 1,
                                                          "netto": 100, "quelle": "hand"}), {"netto": None}, "netto"),
    "einstand_quelle_leeren": (lambda c: buchen.anlegen(c, {**KAUF, "quelle": "hand"}), {"einstand_quelle": None},
                               "einstand_quelle"),
    "ertrag_brutto_leeren": (lambda c: buchen.anlegen(c, {"art": "dividende", "isin": A, "datum": "2026-03-05", "netto": 8,
                                                          "brutto": 10, "steuern": 2, "quelle": "hand"}), {"brutto": None}, "brutto"),
    "verkauf_brutto_leeren": (_verkauf, {"brutto": None}, "brutto"),
    "verkauf_brutto_negativ": (_verkauf, {"brutto": -1}, "brutto"),
    "datum_von_nach_datum": (lambda c: buchen.anlegen(c, {**KAUF, "quelle": "hand"}), {"datum_von": "2026-03-04"}, "datum_von"),
    "waehrung_leeren": (lambda c: buchen.anlegen(c, {**KAUF, "betrag_fw_brutto": 1100, "waehrung_fw": "USD", "quelle": "hand"}),
                        {"waehrung_fw": None}, "waehrung_fw"),
    "auslieferung_netto_leeren": (lambda c: buchen.anlegen(c, {"art": "auslieferung", "isin": A, "datum": "2026-03-05",
                                                               "stueck": 1, "netto": 50, "quelle": "hand"}) if
                                  buchen.anlegen(c, {**KAUF, "quelle": "hand"}) else None, {"netto": None}, "netto"),
    "wahldividende_fremdes_gegenpapier": (lambda c: buchen.anlegen(c, {"art": "wahldividende", "isin": A, "datum": "2026-03-05",
                                                                       "stueck": 1, "netto": 10, "quelle": "hand"}),
                                          {"gegen_isin": B}, "gegen_isin"),
}


@pytest.mark.parametrize("fall", sorted(KORREKTUR))
def test_korrektur_meldet_feld(con, fall):
    anlegen, aenderung, feld = KORREKTUR[fall]
    bid = anlegen(con)
    vorher = con.execute("SELECT count(*) FROM korrektur").fetchone()[0]
    assert feld in _feldfehler(lambda: buchen.korrigieren(con, bid, aenderung))
    assert con.execute("SELECT count(*) FROM korrektur").fetchone()[0] == vorher

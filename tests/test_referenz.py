"""Feste, von Hand gerechnete Zahlen für die Referenzrechnung und die Ableitung. referenz.py sucht den Jahreszins mit demselben
Verfahren und in denselben Grenzen wie der Rechenkern; stimmen beide überein, beweist das allein nichts. Hier steht das Ergebnis fest.
Die Gegenstücke für die Oberfläche: tests/js/eingezahlt.test.js."""
import pytest

from lotwise.kern.ableitung import ableiten
from tests import referenz
from tests.muster.depot import kein_kurs, leere_db, papier, roh

A = "ZZ00AAAA0001"
MIO = 10**6


@pytest.fixture
def con():
    c = leere_db(":memory:")
    papier(c, A, pid=1)
    roh(c, "kauf", "2023-01-02", id=1, stueck_e6=100 * MIO, netto_ct=100000)      # 100 Stück für 1.000 €
    return c


def _rechne(con, stand, kurs=0.0, steuer=True):
    return referenz.rechne(ableiten(con, kein_kurs).tranchen, {A: kurs}, stand, steuer)


@pytest.mark.parametrize("stand, kurs, gewinn, rendite, pa", [
    ("2024-01-02", 11.0, 100.0, 10.0, 0.10),          # 365 Tage, 1.000 → 1.100
    ("2025-01-01", 12.1, 210.0, 21.0, 0.10),          # 730 Tage, 1.000 → 1.210 = 1,1 hoch 2
    ("2024-01-02", 5.0, -500.0, -50.0, -0.50),
    ("2023-01-03", 9.6, -40.0, -4.0, None),           # ein Tag, 1.000 → 960; aufs Jahr hochgerechnet (0,96 hoch 365) sinnlos
    ("2024-01-02", 0.0, -1000.0, -100.0, None)])      # wertlos im Bestand: kein Zins löst das, die Oberfläche zeigt −100 %
def test_wertentwicklung_von_hand(con, stand, kurs, gewinn, rendite, pa):
    r = _rechne(con, stand, kurs)
    assert (r["einsatz"], r["gewinn"], r["rendite"]) == (1000.0, gewinn, rendite)
    assert r["pa"] is None if pa is None else r["pa"] == pytest.approx(pa, abs=1e-9)


def test_wertlos_ausgebucht_ist_minus_100_prozent(con):
    roh(con, "knockout", "2023-06-01", id=2, stueck_e6=100 * MIO, netto_ct=0)
    r = _rechne(con, "2024-01-02")
    assert (r["gewinn"], r["rendite"], r["pa"]) == (-1000.0, -100.0, None)


def test_vor_und_nach_steuern_von_hand(con):
    """Dividende 80 € (60 € ausgezahlt), Vorabpauschale 5,12 €, Verkauf zu 1.200 € mit 10 € Gebühr und 50 € Steuer:
    vor Steuern 80 + 0 + 1.190 − 1.000 = 270 €, nach Steuern 60 − 5,12 + 1.140 − 1.000 = 194,88 €."""
    roh(con, "dividende", "2023-05-02", id=2, brutto_ct=8000, steuern_ct=2000, netto_ct=6000)
    roh(con, "vorabpauschale", "2023-05-03", id=3, brutto_ct=0, steuern_ct=512, netto_ct=-512)
    roh(con, "verkauf", "2023-12-01", id=4, stueck_e6=100 * MIO, brutto_ct=120000, gebuehren_ct=1000, steuern_ct=5000, netto_ct=114000)
    assert _rechne(con, "2024-01-02", steuer=False)["gewinn"] == 270.0
    assert _rechne(con, "2024-01-02")["gewinn"] == 194.88

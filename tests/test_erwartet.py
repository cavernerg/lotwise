"""Erwartete Ausschüttung fehlt: gehalten, im selben Monat des Vorjahrs kam eine, von einem Monat davor bis einem danach keine."""
import pytest

from lotwise.abgleich.erwartet import ausgeblieben
from tests.muster import depot as muster

MIO = 1_000_000


@pytest.fixture
def con(tmp_path):
    c = muster.leere_db(tmp_path / "d.sqlite")
    muster.papier(c, "ZZ00NORD0001", "Erfundene Nord AG", pid=1)
    muster.roh(c, "kauf", "2024-01-10", 1, stueck_e6=10 * MIO, netto_ct=100000)
    muster.roh(c, "dividende", "2025-05-15", 1, netto_ct=1000)
    yield c
    c.close()


def test_ohne_ausschuettung_fehlt_sie(con):
    assert ausgeblieben(con, "2026-05") == [1]
    assert ausgeblieben(con, "2026-04") == [] and ausgeblieben(con, "2026-06") == []      # im Vorjahr kam dort nichts


@pytest.mark.parametrize("tag, fehlt", [("2026-04-01", False), ("2026-05-20", False), ("2026-06-30", False), ("2026-03-31", True), ("2026-07-01", True)])
def test_monat_davor_bis_danach_erfuellt(con, tag, fehlt):
    muster.roh(con, "ausschuettung", tag, 1, netto_ct=900)
    assert ausgeblieben(con, "2026-05") == ([1] if fehlt else [])


def test_wahldividende_erfuellt_die_erwartung(con):
    muster.roh(con, "wahldividende", "2026-05-20", 1, stueck_e6=MIO, netto_ct=900)
    assert ausgeblieben(con, "2026-05") == []


@pytest.mark.parametrize("verkauft, fehlt", [("2026-04-20", False), ("2026-06-10", False), ("2026-07-05", True)])
def test_nur_was_die_ganze_zeit_gehalten_ist(con, verkauft, fehlt):
    muster.roh(con, "verkauf", verkauft, 1, stueck_e6=10 * MIO, netto_ct=100000)
    assert ausgeblieben(con, "2026-05") == ([1] if fehlt else [])


def test_storno_und_ausser_kraft_zaehlen_nicht(con):
    b = muster.roh(con, "dividende", "2026-05-15", 1, netto_ct=1000)
    muster.roh(con, "dividende", "2026-05-15", 1, netto_ct=-1000, storno_von=b)
    muster.roh(con, "dividende", "2026-05-16", 1, netto_ct=1000, aktiv=0)
    assert ausgeblieben(con, "2026-05") == [1]


def test_umgetauschtes_papier_gilt_als_dasselbe(con):
    muster.papier(con, "ZZ00NEUE0009", "Erfundene Neue AG", pid=2)
    muster.roh(con, "kennungswechsel", "2026-01-10", 2, gegen_papier_id=1, verh_z=1, verh_n=1)
    assert ausgeblieben(con, "2026-05") == [2]
    muster.roh(con, "dividende", "2026-05-15", 2, netto_ct=1000)
    assert ausgeblieben(con, "2026-05") == []

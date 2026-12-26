"""Steuererstattungen auf dem Kontoauszug ohne gedruckte Depotnummer: das Depot kommt aus dem Papier (ISIN oder
WKN, auch wenn der Bestand am Tag schon 0 ist) oder aus der Belegnummer der Abrechnung; ist es nicht eindeutig, eine Frage statt
still das Depot des Kontos. Nur erfundene Daten."""
import pytest

from lotwise.einlesen import annahme, depots
from tests import test_einlesen_muster as m
from tests.muster import depot as muster

PAPIER, WKN = "ZZ00STEU0001", "ZZSTEU"


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "x.sqlite", papiere=())
    muster.papier(c, PAPIER, name="Steuer AG", wkn=WKN)
    c.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zweit', 'Zweitdepot', ?)", ('["999999999902"]',))
    c.commit()
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    yield c
    c.close()


def _ein(con, tmp_path, *ex):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b", lesen=m.lesen)["dateien"]


def _erstattung(text, wkn=None):
    u = m.umsatz("2026-05-10", "6.28", "steuererstattung_wertpapier", wkn=wkn)
    u["text"] = text
    return m.kontoauszug([u], von="2026-05-01", bis="2026-05-31")


def _steuer(con):
    return [tuple(r) for r in con.execute("SELECT depot_id, netto_ct FROM buchung WHERE art = 'steuer' AND aktiv = 1")]


def _handel_im_zweitdepot(con, tmp_path):
    _ein(con, tmp_path, m.abrechnung(isin=PAPIER, depot="02", beleg="1000000016", stueck="10", datum="2026-03-02"),
         m.abrechnung(art="verkauf", isin=PAPIER, depot="02", beleg="1000000017", stueck="10", datum="2026-04-02"))


def test_papier_nur_im_zweitdepot_auch_nach_dem_verkauf(con, tmp_path):
    _handel_im_zweitdepot(con, tmp_path)
    _ein(con, tmp_path, _erstattung(f"Steuererstattung 2026 zu: WP9999999999 0100000023 KESt: 5,49 EUR WKN: {WKN} STEUER AG", wkn=WKN))
    assert _steuer(con) == [("zweit", 628)]


def test_belegnummer_der_abrechnung(con, tmp_path):
    _handel_im_zweitdepot(con, tmp_path)
    _ein(con, tmp_path, _erstattung("Steuererstattung 2026 zu: WP1000000017 0100000023 KESt: 5,49 EUR"))
    assert _steuer(con) == [("zweit", 628)]


def test_nicht_eindeutig_wird_gefragt(con, tmp_path):
    _ein(con, tmp_path, _erstattung("Steuererstattung 2026 zu: WP5555555555 0100000023 KESt: 5,49 EUR"))
    assert _steuer(con) == []
    assert [tuple(r) for r in con.execute("SELECT art, unterart FROM pruefpunkt WHERE status = 'offen'")] == [
        ("eingang_ohne_beleg", "ohne_depot")]


def test_papier_in_beiden_depots_wird_gefragt(con, tmp_path):
    _handel_im_zweitdepot(con, tmp_path)
    _ein(con, tmp_path, m.abrechnung(isin=PAPIER, depot="01", beleg="1000000018", stueck="5", datum="2026-03-05"))
    _ein(con, tmp_path, _erstattung(f"Steuererstattung 2026 zu: WP9999999999 WKN: {WKN}", wkn=WKN))
    assert _steuer(con) == [] and con.execute("SELECT 1 FROM pruefpunkt WHERE unterart = 'ohne_depot'").fetchone()


def test_nur_ein_depot_bleibt_beim_depot_des_kontos(tmp_path):
    c = m.leer(tmp_path / "y.sqlite", papiere=())
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    _ein(c, tmp_path, _erstattung("Steuererstattung 2026 zu: WP5555555555 0100000023 KESt: 5,49 EUR"))
    assert _steuer(c) == [("eigen", 628)]

"""Antwort „gleich“ auf die Frage „derselbe Vorgang?“, wenn die vorhandene Buchung schon aus einem Beleg stammt: der zweite Beleg
bestätigt sie nur. Die Frage ist damit erledigt und bleibt es, auch wenn der Beleg neu gelesen wird. Nur erfundene Daten."""
from lotwise.einlesen import annahme, antworten, offen
from tests import test_einlesen_muster as m
from tests.test_einlesen_einklick import _fragen, _gebucht, con, ein  # noqa: F401  (Fixtures)


def _zwei_dividenden(con, ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(m.ertrag(brutto="70.00"))
    ein(m.ertrag(brutto="71.00", stueck="101"))
    (p,) = _fragen(con, art="doppelt_verdacht")
    return p


def test_gleich_mit_einer_belegbuchung_erledigt_die_frage(con, ein):
    p = _zwei_dividenden(con, ein)
    vorher = _gebucht(con)
    r = antworten.antworten(con, p["id"], "gleich")
    assert r["pruefpunkt"]["status"] == "erledigt" and r["hinweis"] is None and _fragen(con) == []
    assert con.execute("SELECT zustand FROM dokument WHERE id = ?", (p["dokument_id"],)).fetchone()[0] == "gebucht"
    assert _gebucht(con) == vorher and offen.offene_vorgaenge(con) == []


def test_bestaetigung_bleibt_beim_neuen_lesen(con, ein, tmp_path):
    """Ein Update liest den bestätigten Beleg mit einem geänderten Extrakt neu: keine zweite Buchung, keine neue Frage."""
    p = _zwei_dividenden(con, ein)
    antworten.antworten(con, p["id"], "gleich")
    vorher = _gebucht(con)

    def lesen(daten):
        r = m.lesen(daten)
        r["extrakt"]["leser_version"] = "neu"
        return r
    annahme.neu_lesen(con, p["dokument_id"], tmp_path / "b", lesen=lesen)
    assert _fragen(con) == [] and _gebucht(con) == vorher
    assert con.execute("SELECT zustand FROM dokument WHERE id = ?", (p["dokument_id"],)).fetchone()[0] == "gebucht"

"""Vergleichsindizes sind für das Einlesen unsichtbar: keine Suche, kein Vorschlag und keine Buchung trifft eine Indexzeile
(Stammpapier eines Rechts, Barausgleich einer Spitze, Kennung, WKN oder Symbol im Dateiimport). Nur erfundene Daten bis auf
die Kennungen der Vorgaben."""
import json

import pytest

from lotwise.einlesen import papiervorschlag, stapel
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.test_web_antworten_depot import _hoch, _offen, _zwei_depots, c  # noqa: F401  (Fixture)
from tests.test_web_vorschlaege import _bestand

INDEX_ISINS = ("IDX-IE00B4L5Y983", "IDX-DE0005933931", "IDX-IE00B5BMR087", "IDX-IE00B53L3W79", "IDX-IE00B4K48X80")


def _eingerichtet(c):
    _zwei_depots(c)
    assert c.con.execute("SELECT count(*) FROM papier WHERE isin LIKE 'IDX-%'").fetchone()[0] == 5


def test_stammpapier_eines_rechts_nie_ein_index(c):
    _eingerichtet(c)
    assert papiervorschlag.stammpapier(c.con, "DAX AG ANRECHTE") is None
    assert papiervorschlag.stammpapier(c.con, "S&P GLOBAL INC. ANRECHTE") is None
    c.post("/api/papiere", json={"papier": {"isin": "ZZ00SPGL0001", "name": "S&P Global Inc.", "kursquelle": "bank"}})
    assert papiervorschlag.stammpapier(c.con, "S&P GLOBAL INC. ANRECHTE") == "ZZ00SPGL0001"


@pytest.mark.parametrize("kennung", INDEX_ISINS + ("IE00B4L5Y983",))
def test_kennung_findet_nie_einen_index(c, kennung):
    _eingerichtet(c)
    assert buchen.papier_id(c.con, kennung) is None
    r = c.post("/api/buchungen", json={"buchung": {"art": "kauf", "isin": kennung, "depot": "zweit", "datum": "2026-03-02",
                                                   "stueck": 1, "netto": 10}})
    assert r.status_code == 422 and "isin" in r.json()["fehler"]["felder"]


def test_dateiimport_ueber_symbol_oder_wkn_trifft_keinen_index(c):
    _eingerichtet(c)
    for k in ({"symbol": "EUNL.DE"}, {"wkn": "A0RPWH"}):
        with pytest.raises(stapel.g.Unlesbar):
            stapel._papier(c.con, k, "x", set())


def test_alle_vorschlagswege_ohne_index(c):
    """Rechte, Spitzen, Kapitaltransaktionen, Bestandsberichte und Kontozeilen mit Namen und Kennungen, die an die Vorgaben
    erinnern: kein Vorschlag nennt eine Indexzeile, keine Buchung trifft sie."""
    _eingerichtet(c)
    _bestand(c, "40")
    _hoch(c, m.bestandsbericht([m.position(m.ISIN["nord"], "40", depot="02"),
                                {**m.position("ZZ00DAXA0007", "40", depot="02"), "name": "DAX AG ANRECHTE"},
                                {**m.position("ZZ00SPGA0007", "3", depot="02"), "name": "S&P GLOBAL INC. ANRECHTE"}],
                               stichtag="2026-03-31"))
    for i, (name, betrag, vorschlag) in enumerate((
            ("DAX AG - SPITZE", "3.20", {"art": "barausgleich", "grund": "x", "betrag": "3.20", "stueck": "0.4"}),
            ("S&P GLOBAL - SPITZE", "1.10", {"art": "barausgleich", "grund": "x", "betrag": "1.10", "stueck": "0.2"}),
            ("MSCI WORLD ANRECHTE", "-5.00", {"art": "bezug", "grund": "x", "stueck": "1", "kurs": "5.00", "betrag": "-5.00"})), 1):
        u = m.umsatz("2026-04-1" + str(i), betrag, "kapitaltransaktion", isin=f"ZZ00SPIT000{i}", stueck="1", name=name, vorschlag=vorschlag)
        _hoch(c, m.kontoauszug([u], von="2026-04-01", bis="2026-04-30", nummer=str(10 + i)))
    alle = _offen(c)
    assert alle
    text = json.dumps([p["vorschlaege"] for p in alle])
    assert "IDX-" not in text
    for p in alle:
        for v in p["vorschlaege"]:
            if v.get("einklick"):
                r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": v["werte"]})
                assert r.status_code in (200, 409, 422), r.text
    assert c.con.execute("""SELECT count(*) FROM buchung b JOIN papier p ON p.id = b.papier_id WHERE p.ist_index = 1
                            OR b.gegen_papier_id IN (SELECT id FROM papier WHERE ist_index = 1)""").fetchone()[0] == 0

"""Nach einer Antwort: die Meldung sagt, was gebucht wurde, und die nächste Frage der Liste ist offen (nicht wieder die erste)."""
import pytest
from playwright.sync_api import expect

from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_zwei_depots_echt import _frage, _laden, _vorschlag, zwei  # noqa: F401

pytestmark = pytest.mark.frist(600)
REIHE = "as => as.map(a => new URLSearchParams(a.getAttribute('href').split('?')[1]).get('p'))"


@pytest.mark.parametrize("breite", [1440, 390])
def test_meldung_nennt_die_buchung_und_naechste_frage(zwei, browser, breite):  # noqa: F811
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni(), Z.auszug_juli(Z.KAPITAL), Z.bericht_september())
    if breite == 390:
        s = Seite(browser, zwei.basis, breite=390)
    p = _frage(s, art="bestand_abweichung", isin="ZZ00KRAN0005")
    page = _vorschlag(s, p)
    ids = page.locator("#belegInhalt .pliste a").evaluate_all(REIHE)
    i = ids.index(str(p["id"]))
    assert len(ids) > 2
    folgt = (ids[i + 1:] + ids[:i][::-1])[0]
    page.locator(".vorschlaege .vorschlag button").first.click()
    expect(page.locator("#toast")).to_contain_text("Split 4:1 für Kranich Logistik AG eingetragen.")
    page.wait_for_url(f"**p={folgt}*")
    expect(page.locator("#pfall h2")).to_be_visible()
    s.ruhig()
    s.foto("naechste-frage", ganz=False)
    if s is not zwei:
        s.schliessen()

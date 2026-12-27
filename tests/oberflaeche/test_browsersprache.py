"""Ein Browser in einer anderen Sprache zeigt dieselben Zahlen und Tage: Lotwise richtet sich nie nach der Sprache des Browsers.
Nur im Datumsfeld selbst bestimmt der Browser die Schreibweise; Lotwise liest daraus immer denselben Tag."""
import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.seiten import SEITEN


def _texte(browser, basis, sprache):
    s = Seite(browser, basis, locale=sprache)
    try:
        aus = {}
        for name, adresse in SEITEN.items():
            s.oeffne(adresse)
            assert s.page.evaluate("navigator.language") == sprache
            aus[name] = s.page.evaluate("document.body.innerText")
        return aus
    finally:
        s.schliessen()


@pytest.mark.frist(300)
def test_alle_seiten_gleich_in_jeder_browsersprache(browser, server_mit_konto):
    deutsch, englisch = (_texte(browser, server_mit_konto, x) for x in ("de-DE", "en-US"))
    assert "52.084,50" in deutsch["uebersicht"]
    for name, text in deutsch.items():
        assert [(a, b) for a, b in zip(text.splitlines(), englisch[name].splitlines()) if a != b] == [] and len(text) == len(englisch[name]), name


def test_betrag_mit_komma_und_tag_in_englischem_browser(browser, server_mit_konto):
    s = Seite(browser, server_mit_konto, locale="en-US")
    try:
        p = s.oeffne("#/umsaetze?uf=a%3Dliste")
        s.aufklappen("#umsMehr")
        p.locator("#umsMin").fill("1.250,50")
        p.keyboard.press("Tab")
        s.ruhig()
        assert "1250.5" in p.url
        p.locator("#umsMin").fill("")
        p.keyboard.press("Tab")
        s.ruhig()
        p.locator("#umsVon").fill("2026-03-01")
        s.ruhig()
        assert "2026-03-01" in p.url
        expect(p.locator("#seite")).to_contain_text("01.03.2026")
        s.sauber()
    finally:
        s.schliessen()

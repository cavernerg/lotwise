"""Auf keiner Seite steht ein Fachwort der Banken: Fragen, Kontobewegungen und Vergleich heißen überall gleich und verständlich.
Geprüft wird alles, was die Seite sagt, auch Sätze vom Server; der Fachbegriff steht nur in der Erklärung."""
import pytest
from playwright.sync_api import expect

from tests.oberflaeche.neuling import SEITEN, funde
from tests.oberflaeche.test_umsaetze import neu, umsatz_server  # noqa: F401  (Muster mit Bankkonten)

ALT = ("Effekteneing", "Auslieferung", "Einlieferung", "Kupon", "Vorabpauschale", "Thesaurierung", "Verbrauchsfolge", "Rechenprobe", "Prüffall", "Prüffälle",
       "Prüfpunkt", "Prüfliste", "Erträgnisaufstellung", "Kundenreporting", "Kontozeile", "Wertpapierzeile", "Umbuchung", "Umsatz", "Umsätz",
       "Abgleich", "Stammpapier", "Eingangsordner", "Lfd.", "Abw.", "ggü.", "Anlageklasse", "Meldeweg", "sicher erkannt")


@pytest.mark.parametrize("breite", [1440, 390])
def test_keine_seite_spricht_fachsprache(seite, breite):
    s = seite(breite)
    for adresse in SEITEN:
        p = s.oeffne(adresse)
        assert funde(p, *ALT) == [], adresse
        s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_neue_woerter_erklaeren_sich(neu, breite):  # noqa: F811
    s = neu[0](breite)
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")                                       # dort steht das Wort in der Unterzeile, an jedem Gerät
    wort = p.locator("#seite .begriff[data-wort=kontobewegung]").first
    expect(wort).to_be_visible()
    wort.focus()
    expect(p.locator(".erkl-blase")).to_contain_text("In der Fachsprache Umsatz")

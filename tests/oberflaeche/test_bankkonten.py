"""Tafel „Bankkonten“ unter Bankkonto › Konten und Regeln: Ausblenden mit den Zahlen der Vorschau, das Konto verschwindet aus „Umsätze“,
Wiedereinblenden bringt die Umsätze zurück (eigene Angaben nicht), „Auszüge löschen“ ausgegraut bei Buchungsbezug, der Name
erscheint in der Kontowahl, die volle Nummer nirgends, Hinweise an den Export-Knöpfen. Nur erfundene Daten."""
import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_umsaetze import _server

KONTEN = "#/umsaetze?uf=a%3Dkonten"


@pytest.fixture
def s(browser, tmp_path):
    env, erw = _server(tmp_path)
    con = db.oeffnen(ms.datenbank(env))                       # eine eigene Angabe am Girokonto
    db.schreibe(con, lambda c: c.execute("UPDATE kontobewegung SET notiz = 'eigene Notiz' WHERE id = (SELECT min(id) FROM kontobewegung WHERE konto = (SELECT id FROM bankkonto WHERE nummer = '999999905'))"))
    con.close()
    with ms.laufender_server(env) as basis:
        seite = Seite(browser, basis)
        seite.env = env
        yield seite
        seite.schliessen()


def _zeile(p, endung):
    return p.locator("#bankkontenTab tbody tr", has_text=endung)


def test_ausblenden_und_wieder_einblenden(s):
    p = s.oeffne("#/einstellungen/daten")
    expect(p.locator("#exportSchutz")).to_contain_text("Verwendungszwecke und Namen")
    expect(p.locator("#import-export a", has_text="Kontobewegungen als CSV")).to_have_attribute("href", "/api/bewegungen.csv")
    p = s.oeffne(KONTEN)
    expect(p.locator("#bankkonten")).to_contain_text("ganz erfasst")
    giro = _zeile(p, "…05")
    expect(giro).to_contain_text("ohne Depot")
    expect(giro).to_contain_text("6")
    expect(giro).to_contain_text("01.01.2025 bis 28.02.2025")
    expect(_zeile(p, "…03")).to_contain_text("nicht lückenlos")
    giro.get_by_role("button", name="Ausblenden …").click()
    dlg = p.locator("#formular")
    expect(dlg.locator("h2")).to_have_text("Bankkonto ausblenden und 6 Kontobewegungen löschen?")
    expect(dlg.locator(".rf-gegenstand")).to_have_text("Bankkonto …05 EUR")          # unter einer Nummer gibt es mehrere Währungen
    expect(dlg.locator(".rf-folge")).to_have_text("Deine Notizen und Arten zu diesen Bewegungen sind dann weg.")
    expect(dlg).to_contain_text("Buchungen und Auszüge bleiben")
    expect(dlg.locator("#auszuegeLoeschen")).to_be_enabled()
    expect(dlg).to_contain_text("älteren Sicherungen")
    dlg.get_by_role("button", name="Ausblenden und löschen").click()
    expect(dlg).not_to_be_visible()
    expect(_zeile(p, "…05")).to_contain_text("ausgeblendet")
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    expect(p.locator("#umsFuss")).to_contain_text("20 Kontobewegungen")
    assert not p.locator("#umsKonto option", has_text="…05").count()
    p = s.oeffne(KONTEN)
    _zeile(p, "…05").get_by_role("button", name="Wieder einblenden").click()
    expect(_zeile(p, "…05")).not_to_contain_text("ausgeblendet")
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    expect(p.locator("#umsFuss")).to_contain_text("26 Kontobewegungen")
    notizen = [b["notiz"] for b in p.request.get(s.basis + "/api/bewegungen?je_seite=500").json()["bewegungen"]]
    assert not any(notizen)                                       # die gelöschte eigene Angabe kommt nicht zurück
    s.sauber()


def test_auszuege_loeschen_ausgegraut_bei_buchungsbezug(s):
    p = s.oeffne(KONTEN)
    _zeile(p, "…03").get_by_role("button", name="Ausblenden …").click()
    dlg = p.locator("#formular")
    expect(dlg.locator("#auszuegeLoeschen")).to_be_disabled()
    expect(dlg.locator("#nichtLoeschbar")).to_contain_text("an Buchungen")
    dlg.get_by_role("button", name="Abbrechen").click()
    expect(_zeile(p, "…03")).not_to_contain_text("ausgeblendet")
    s.sauber()


def test_name_in_der_kontowahl_und_keine_volle_nummer(s):
    p = s.oeffne(KONTEN)
    _zeile(p, "…05").get_by_role("button", name="Namen geben").click()
    dlg = p.locator("#formular")
    dlg.locator("input[name=name]").fill("Girokonto")
    dlg.get_by_role("button", name="Namen speichern").click()
    expect(_zeile(p, "…05")).to_contain_text("Girokonto")
    for adresse, bereich in ((KONTEN, "#bankkonten"), ("#/umsaetze?uf=a%3Dliste", "#seite")):     # die Zuordnungen nennen sie bewusst
        p = s.oeffne(adresse)
        text = p.locator(bereich).evaluate("b => b.innerText + [...b.querySelectorAll('option')].map(o => o.textContent).join(' ')")
        assert "9999999" not in text, adresse
    expect(p.locator("#umsKonto option", has_text="Girokonto")).to_have_count(1)
    s.sauber()

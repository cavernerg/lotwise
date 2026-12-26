"""Dividenden & Zinsen: Was die Bank nur an Steuer abzog, heißt so, die Zahl an der Säule gehört zum ausgezahlten Teil, und jede Liste
nennt dieselbe Anzahl wie der Kopf der Seite. Nur Musterdaten."""
import re

import pytest
from playwright.sync_api import expect


@pytest.mark.parametrize("breite", [1440, 390])
def test_nur_steuer_heisst_so(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/ertraege")
    zeile = p.locator("#ertrZuletzt tbody tr", has_text="Nur Steuer").first
    expect(zeile.locator(".dv-netto")).to_have_text(re.compile(r"^Nur Steuer: −[\d,]+\s€$"))
    expect(p.locator("#ertrZuletzt")).not_to_contain_text("ohne Auszahlung")
    s.sauber()


def test_zahl_steht_am_ausgezahlten_teil(seite):
    """Die Zahl steht unter der Oberkante des blauen Teils oder knapp darüber, nie über dem schraffierten."""
    s = seite()
    p = s.oeffne("#/ertraege")
    lagen = p.evaluate("""() => { const s = document.querySelector('#cErtrag2 svg'), r = e => e.getBoundingClientRect();
      const blau = [...s.querySelectorAll('.f-s1')].map(r), zahlen = [...s.querySelectorAll('text.saeule-zahl')].map(r);
      return zahlen.map(z => { const b = blau.find(b => b.left < z.left + z.width / 2 && b.right > z.left + z.width / 2); return b ? [z.top - b.top, b.bottom - z.bottom] : null; }); }""")
    assert len(lagen) > 5 and all(x and x[0] >= 0 and x[1] >= 0 for x in lagen), lagen
    s.sauber()


def test_die_liste_sagt_wie_viele_es_sind(seite):
    """Kopf „71 Zahlungen“, Liste „12 von 71“; der Knopf nennt, wie viele er dazuholt, bis alle dastehen."""
    s = seite()
    p = s.oeffne("#/ertraege")
    n = int(re.search(r"([\d.]+) Zahlungen", p.locator("#seite .kopf, #seite header").first.inner_text())[1])
    stand = p.locator("#ertrStand")
    expect(stand).to_have_text(re.compile(rf"^12 von {n} Zahlungen"))
    knopf = p.locator("#ertrAeltere")
    while "weniger" not in knopf.inner_text().lower():
        mehr = int(re.search(r"\d+", knopf.inner_text())[0])
        vorher = int(stand.inner_text().split(" ")[0])
        knopf.click()
        expect(stand).to_have_text(re.compile(rf"^{vorher + mehr}\b"))
    expect(stand).to_have_text(re.compile(rf"^{n} Zahlungen"))
    s.sauber()


def test_zwei_groessen_sagen_den_unterschied(seite_konto):
    """Dividenden mit und ohne Käufe ohne Kaufpreis, Rendite je Kalenderjahr und über die ganze Zeit, alte Kurse im Bestand und davor."""
    s = seite_konto()
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#rechnung")).to_contain_text("nur Käufe mit Kaufpreis")
    expect(p.locator("#n-rendite")).to_contain_text("vollen Kalenderjahren")
    p = s.oeffne("#/ertraege")
    expect(p.locator("#ertrRechnung")).to_contain_text("Aus allen Käufen")
    p = s.oeffne("#/kaeufe")
    expect(p.locator("#seite thead")).to_contain_text("seit Kauf")
    p = s.oeffne("#/einstellungen/papiere")
    tabelle = p.locator("table[aria-labelledby=h-pap]")
    expect(tabelle.get_by_text("veraltet")).to_have_count(1)                # wie „1 Papier mit altem Kurs“
    expect(tabelle.locator("tr", has_text="Turbo Long")).to_contain_text("nicht im Bestand")
    s.sauber()

"""Verbindung weg und wieder da: Das Band verschwindet von selbst, die Seite lädt neu; beim Öffnen ohne Verbindung steht der Grund einmal
da, mit dem Titel der Seite. Nur Musterdaten."""
import re

import pytest
from playwright.sync_api import expect

ALLES = re.compile(r".*/(api/|healthz).*")
NETZ = ("Failed to load resource", "ERR_FAILED", "ERR_INTERNET_DISCONNECTED")


def _weg(p):
    p.route(ALLES, lambda r: r.abort("internetdisconnected"))


@pytest.mark.parametrize("wie", ["ereignis", "von_selbst"])
def test_band_verschwindet_von_selbst_und_die_seite_laedt_neu(seite, wie):
    s = seite()
    p = s.oeffne("#/uebersicht")
    _weg(p)
    p.evaluate("window.dispatchEvent(new Event('lotwise:neu'))")
    band = p.locator("#baender .fehlerband")
    expect(band).to_have_count(1)
    expect(band).to_contain_text(re.compile(r"Du siehst den Stand von \d\d:\d\d Uhr"))
    p.unroute(ALLES)
    with p.expect_response(re.compile(r".*/api/depot$"), timeout=30000):               # ohne jeden Klick
        if wie == "ereignis":
            p.evaluate("window.dispatchEvent(new Event('online'))")
    expect(band).to_have_count(0, timeout=30000)
    expect(p.locator("#einBtn")).not_to_have_css("pointer-events", "none")
    s.sauber(erlaubt=NETZ)


@pytest.mark.parametrize("breite", [1440, 390])
@pytest.mark.parametrize("adresse, titel", [("#/uebersicht", "Übersicht"), ("#/belege", "Belege")])
def test_beim_oeffnen_ohne_verbindung(seite, breite, adresse, titel):
    s = seite(breite)
    p = s.page
    _weg(p)
    p.goto(s.basis + "/" + adresse)
    expect(p.locator("#seite .fehlerband")).to_be_visible(timeout=15000)
    expect(p.locator("h1")).to_have_text(titel)
    expect(p.locator(".fehlerband")).to_have_count(1)                                   # der Grund steht einmal da
    assert "– Uhr" not in p.locator("body").inner_text()
    s.foto("ohne-verbindung", ganz=False)
    p.unroute(ALLES)
    expect(p.locator(".fehlerband")).to_have_count(0, timeout=40000)
    expect(p.locator("h1")).to_have_text(titel)
    expect(p.locator("#depotwert" if "uebersicht" in adresse else "#h-frage")).to_be_visible()
    s.sauber(erlaubt=NETZ)


def test_seite_deren_teil_noch_fehlt_nennt_die_verbindung(seite):
    s = seite(390)
    p = s.page
    ertraege = re.compile(r".*/js/ansichten/ertraege\.js.*")
    p.route(ertraege, lambda r: r.abort("internetdisconnected"))
    s.oeffne("#/uebersicht")
    _weg(p)
    p.evaluate("location.hash = '#/ertraege'")
    expect(p.locator("#teilOffline")).to_be_visible()
    expect(p.locator("h1")).to_have_text("Dividenden & Zinsen")
    expect(p.locator("#baender")).to_contain_text("Keine Verbindung")
    assert "Teil der Oberfläche" not in p.locator("body").inner_text()
    p.unroute(ertraege)
    p.unroute(ALLES)
    expect(p.locator("#ertrRechnung")).to_be_visible(timeout=40000)
    expect(p.locator(".fehlerband")).to_have_count(0)
    s.sauber(erlaubt=NETZ)

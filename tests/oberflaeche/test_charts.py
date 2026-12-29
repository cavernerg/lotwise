"""Seite „Charts“: der Rahmen. Anmeldung in Leiste und „Mehr“, Taste, Reiter mit eigener Adresse, Index, leere Zustände, Platzhalter am Handy."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import groesse
from tests.oberflaeche.test_kacheln import REGELN

DEPOT = ["Gewinn gegen den Index", "Jahr für Jahr", "Rückgang vom Höchststand", "Anteil je Papier"]


def kacheln(p):
    return p.locator("#seite .kachel h2 .wort")          # ohne den Erklärtext daneben


def test_leiste_taste_und_reiter(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    punkt = p.locator("#nav a", has_text="Charts")
    expect(punkt).to_have_attribute("aria-keyshortcuts", "3")
    p.keyboard.press("3")
    expect(p.locator("#seite h1")).to_have_text("Charts")
    expect(punkt).to_have_attribute("aria-current", "page")
    assert re.search(r"#/charts$", p.url) and p.title() == "Charts – Lotwise"
    expect(kacheln(p)).to_have_text(DEPOT)
    reiter = p.get_by_role("navigation", name="Ansichten der Charts")
    expect(reiter.locator("a")).to_have_text(["Depot", "Vergleich"])
    expect(reiter.locator("[aria-current=page]")).to_have_text("Depot")
    reiter.get_by_role("link", name="Vergleich").focus()
    p.keyboard.press("Enter")
    expect(kacheln(p)).to_have_text(["Rendite gesamt im Verlauf"])
    assert p.url.endswith("#/charts/vergleich")
    expect(reiter.locator("[aria-current=page]")).to_have_text("Vergleich")
    expect(reiter.locator("[aria-current=page]")).to_be_focused()                    # mit der Tastatur geht es am Reiter weiter
    expect(punkt).to_have_attribute("aria-current", "page")
    p.go_back()
    expect(kacheln(p)).to_have_text(DEPOT)
    p.keyboard.press("7")
    expect(p.locator("#seite h1")).to_have_text("Einstellungen")
    s.sauber()


@pytest.mark.parametrize("schema", ["light", "dark"])
@pytest.mark.parametrize("breite", [1440, 1181, 761])
def test_kacheln_hell_und_dunkel(seite, breite, schema):
    s = seite(breite, schema)
    for adresse in ("#/charts", "#/charts/vergleich"):
        p = s.oeffne(adresse)
        assert p.evaluate("() => getComputedStyle(document.body).backgroundColor !== getComputedStyle(document.querySelector('#seite .kachel')).backgroundColor")   # weiße Kacheln auf getöntem Grund
        assert p.evaluate(REGELN) == []
        assert p.locator("#seite .k-knopf").count() == 0                             # diese Kacheln klappen nie zu
        s.sauber()
        s.foto(adresse.strip("#/").replace("/", "-"))


def test_adresse_bestimmt_zahl_zeitraum_und_filter(seite):
    s = seite()
    p = s.oeffne("#/charts/vergleich?ma=eur&zr=lj&f=land:USA")
    expect(kacheln(p)).to_have_text(["Gewinn im Verlauf"])
    expect(p.locator(".seitenkopf .unter")).to_have_text(re.compile(r"\d+ von \d+ Käufen, im laufenden Jahr$"))
    expect(p.locator("#seite .chip")).to_have_count(1)
    p.get_by_role("link", name="Depot", exact=True).click()
    expect(kacheln(p)).to_have_text(DEPOT)
    assert "f=land:USA" in p.url and "zr=lj" in p.url                                # bleibt in der Adresse, gilt hier aber nicht
    expect(p.locator("#seite .chip")).to_have_count(0)
    expect(p.locator(".seitenkopf .unter")).not_to_contain_text(" von ")
    s.oeffne("#/charts/unbekannt")
    expect(kacheln(p)).to_have_text(DEPOT)
    s.sauber()


def test_filter_region_und_papier_als_schildchen(seite):
    s = seite()
    p = s.oeffne("#/charts/vergleich?f=papier:ZZ00POLA0004")
    expect(p.locator("#seite .chip")).to_contain_text("Polarstern")                  # der Name, nicht die Kennnummer
    p = s.oeffne("#/charts/vergleich?f=region:Nirgends")
    expect(kacheln(p)).to_have_count(0)
    p.locator("#seite [data-lage=treffer]").get_by_role("button", name="Filter zurücksetzen").click()
    expect(kacheln(p)).to_have_count(1)
    s.sauber()


def test_index_wechseln(seite):
    s = seite()
    depot = s.ersatz.echt("/api/depot")
    erster = depot["index_standard"] or next(iter(depot["index"]))
    s.page.route("**/api/depot*", lambda r: r.fulfill(json={**depot, "index": {**depot["index"], "Zweiter Musterindex": depot["index"][erster]}}))
    p = s.oeffne("#/charts")
    zeile = p.locator(".ch-index")
    expect(zeile).to_contain_text(f"Vergleich mit dem {erster}")
    zeile.get_by_role("button", name="Index wechseln").click()
    p.locator("#idxWahl").select_option("Zweiter Musterindex")
    expect(zeile).to_contain_text("Vergleich mit dem Zweiter Musterindex")
    assert "idx=Zweiter" in p.url
    expect(p.locator("#idxWahl")).to_be_focused()
    s.sauber()


def test_andere_rechenweise_sagt_ein_satz(seite):
    s = seite()
    p = s.oeffne("#/charts")
    expect(p.locator("#immerEcht")).to_have_count(0)
    for adresse in ("#/charts?steuer=0", "#/charts/vergleich?div=0"):
        s.oeffne(adresse)
        expect(p.locator("#immerEcht .wort")).to_have_text("Die Charts rechnen immer nach Steuern und mit Erträgen.")


@pytest.mark.parametrize("breite", [390, 760])
def test_platzhalter_am_handy(seite, breite):
    s = seite(breite)
    p = s.page
    anfragen = []
    p.on("request", lambda r: anfragen.append(r.url))
    s.oeffne("#/mehr")
    punkt = p.locator("#seite .es-liste a", has_text="Charts")
    expect(p.locator("#seite .es-liste a").first).to_contain_text("Charts")          # über „Konten“
    punkt.click()
    for adresse in (None, "#/charts/vergleich?f=land:Nirgends&zr=j2001"):
        if adresse:
            s.oeffne(adresse)
        platz = p.locator("#seite [data-lage=anfang]")
        expect(platz).to_contain_text("Diese Seite braucht einen größeren Bildschirm.")
        expect(p.locator("#seite h1")).to_have_text("Charts")
        assert p.locator("#seite :is(.kachel, .reiter, .zeitraum, .chip, .ch-index)").count() == 0
        expect(p.locator("#tabbar [aria-current=page]")).to_have_text("Mehr")
    s.ruhig()
    assert not [u for u in anfragen if "/api/rueckgang" in u]
    s.foto("charts-handy")
    platz.get_by_role("link", name="Zur Übersicht").click()
    expect(p.locator("#seite h1")).to_have_text("Übersicht")
    s.sauber()


def test_breiter_gezogen_erscheinen_die_charts(seite):
    s = seite(760)
    p = s.oeffne("#/charts")
    expect(kacheln(p)).to_have_count(0)
    groesse(p, 761, 900)
    expect(kacheln(p)).to_have_text(DEPOT)
    groesse(p, 760, 900)
    expect(kacheln(p)).to_have_count(0)

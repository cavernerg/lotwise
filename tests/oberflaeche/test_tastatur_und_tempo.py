"""Tastaturbedienung und Tempo mit 170 Tranchen und rund 3.900 Buchungen."""
import copy
import gzip
import json
import re
import urllib.request

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.tempo import eichung, pruefe, zeichnungen


def test_tastatur(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    p.keyboard.press("2")
    p.wait_for_url(re.compile("#/kaeufe$"))
    p.locator("table.t tr.gruppe").first.wait_for()
    p = s.oeffne("#/kaeufe?g=kauf")
    p.keyboard.press("/")
    expect(p.locator("#suche")).to_be_focused()
    p.keyboard.press("Escape")
    p.locator("table.t tbody a[data-k]").first.focus()
    p.keyboard.press("ArrowDown")
    expect(p.locator("table.t tbody a[data-k]").nth(1)).to_be_focused()
    zweite = p.evaluate("document.activeElement.dataset.k")
    assert zweite and p.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none"
    p.keyboard.press("Enter")
    p.locator("#kaufAuszug").wait_for()
    expect(p.locator(f"#seite button[data-k='{zweite}']")).to_be_focused()
    p.wait_for_url(re.compile(f"k={zweite}(&|$)"))
    p.keyboard.press("Escape")
    p.locator("#kaufAuszug").wait_for(state="detached")
    p.locator("body").focus()
    p.keyboard.press("n")
    expect(p.locator("#formular").get_by_role("button", name="Belege hochladen")).to_be_focused()
    p.keyboard.press("Tab")                                                   # „Ganzen Ordner auswählen“
    p.keyboard.press("Tab")
    expect(p.locator("#formular").get_by_role("button", name="Kauf", exact=True)).to_be_focused()
    p.keyboard.press("Enter")
    p.locator("#formular[open] #einForm").wait_for()
    expect(p.locator("#papierSuche")).to_be_focused()
    p.keyboard.type("Pola")
    expect(p.locator("#papierListe [role=option][data-isin]")).to_have_count(1)          # Liste fertig gefiltert
    expect(p.locator("#papierListe [role=option]").first).to_contain_text("Polarstern")
    p.keyboard.press("ArrowDown")
    expect(p.locator("#papierSuche")).to_have_attribute("aria-activedescendant", re.compile(r".+"))
    p.keyboard.press("Enter")
    expect(p.locator("#papierSuche")).to_have_value(re.compile("Polarstern"))
    p.keyboard.press("Escape")
    expect(p.locator("#formular .verwerfen button", has_text="Weiter bearbeiten")).to_be_focused()   # Getipptes geht nicht still verloren
    p.keyboard.press("Shift+Tab")
    p.keyboard.press("Enter")                                                 # „Verwerfen“
    p.locator("#formular[open]").wait_for(state="detached")
    p.locator("body").focus()
    p.keyboard.press("1")
    p.wait_for_url(re.compile("#/uebersicht"))
    p.locator("#cVerlauf").focus()
    p.keyboard.press("ArrowLeft")
    expect(p.locator("#ttip")).to_be_visible()
    p.keyboard.press("Home")
    expect(p.locator("#ttip")).to_contain_text(re.compile(r"2015|2016"))
    p.locator("body").focus()
    p.keyboard.press("v")
    expect(p.locator("body")).to_have_class(re.compile(r"\bverborgen\b"))
    p.keyboard.press("Tab")
    assert p.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none"
    s.sauber()


def _gross(basis):
    """Musterdepot auf 170 Tranchen und rund 3.900 Buchungen vervielfacht (Kurse wie gehabt)."""
    roh = urllib.request.urlopen(urllib.request.Request(basis + "/api/depot", headers={"Accept-Encoding": "gzip"})).read()
    d = json.loads(gzip.decompress(roh))
    basis_t = [t for t in d["tranchen"] if t["einstand"] is not None]
    neu, n = [], 0
    while len(neu) < 170:
        for t in basis_t:
            if len(neu) >= 170:
                break
            k = copy.deepcopy(t)
            n += 1
            k["id"] = 100000 + n
            neu.append(k)
    buchungen = sum(1 + len(t["abgaenge"]) + len(t["ertraege"]) for t in neu)
    i = 0
    while buchungen < 3900:                                     # weitere Erträge, wie sie über Jahre zusammenkommen
        t = neu[i % len(neu)]
        if t["ertraege"]:
            e = copy.deepcopy(t["ertraege"][0])
            e["buchung_id"] = 900000 + buchungen
            t["ertraege"].append(e)
            buchungen += 1
        i += 1
    d["tranchen"] = neu
    return d, buchungen


@pytest.mark.messung
def test_tempo_mit_170_tranchen_und_3900_buchungen(seite):
    s = seite()
    d, n = _gross(s.basis)
    assert len(d["tranchen"]) == 170 and n >= 3900
    body = json.dumps(d)
    s.page.route(re.compile(r".*/api/depot$"), lambda r: r.fulfill(status=200, content_type="application/json", body=body))
    p = s.page
    p.goto(s.basis + "/#/uebersicht")
    p.locator("#depotwert").wait_for()
    t0 = p.evaluate("performance.now()")
    netz = p.evaluate("performance.getEntriesByType('resource').filter(e => e.name.endsWith('/api/depot')).map(e => e.responseEnd)[0]")
    s.ruhig()
    eich = eichung(p)
    assert zeichnungen(p) == 1                                   # einmal gerechnet und gezeichnet, nicht je Antwort
    zeiten = {"erste Anzeige nach dem Depot": t0 - netz}         # Laden misst test_seiten ohne Umleitung
    for adresse, warte in (("#/kaeufe?g=kauf", "table.t"), ("#/kaeufe?g=papier&zr=3j", "tr.gruppe"), ("#/ertraege?zr=5j", "#cErtrag2 svg"), ("#/uebersicht?zr=lj", "#depotwert")):
        vorher = zeichnungen(p)
        zeiten[adresse] = p.evaluate("""async ([a, w]) => { const n = () => performance.getEntriesByName('lotwise:gezeichnet').length, vor = n(), t = performance.now();
          location.hash = a;                                      // bis neu gezeichnet ist: „table.t“ steht auch schon auf der Übersicht
          while (n() === vor || !document.querySelector(w)) await new Promise(r => setTimeout(r, 5)); return performance.now() - t; }""", [adresse, warte])
        assert zeichnungen(p) == vorher + 1, adresse              # ein Seitenwechsel zeichnet genau einmal
    eich = min(eich, eichung(p))
    print(f"Eichung {eich:.0f} ms; " + ", ".join(f"{k} {v:.0f} ms" for k, v in zeiten.items()))
    for name, ms in zeiten.items():
        pruefe(name, ms, eich, 30, 3000)
    s.sauber()


def test_seitenwechsel_geht_nicht_verloren(seite):
    """Wer einen Kauf zuklappt und sofort die Seite wechselt, bleibt auf der neuen; auch Neuladen endet irgendwann: wer inzwischen die Seite
    gewechselt hat, bleibt auf der neuen."""
    s = seite()
    p = s.oeffne("#/kaeufe?k=30")
    p.locator("#kaufAuszug").wait_for()
    p.evaluate("() => { document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })); location.hash = '#/uebersicht'; }")
    p.locator("#cVerlauf").wait_for(timeout=5000)
    expect(p).to_have_url(re.compile(r"#/uebersicht$"))
    p = s.oeffne("#/kaeufe?g=kauf")
    p.evaluate("async () => { const { gehe } = await import('/js/zustand.js'); location.hash = '#/uebersicht'; gehe({}, true); }")   # so endet neuLaden()
    p.locator("#cVerlauf").wait_for(timeout=5000)
    expect(p).to_have_url(re.compile(r"#/uebersicht$"))
    s.sauber()

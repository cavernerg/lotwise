"""Übersicht: Gewinn und Rendite stehen direkt unter dem Depotwert, vor der Rechnung; was an den Zahlen geschätzt oder veraltet ist, steht
zugeklappt in einer Zeile mit seiner Anzahl. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

BREITEN = pytest.mark.parametrize("breite", [1440, 390, 320])


@BREITEN
def test_gewinn_steht_zwischen_wert_und_rechnung(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    oben = [p.locator(x).bounding_box()["y"] for x in ("#depotwert", "#n-gewinn", "#n-index", "#zahlenHinweise", "#rechnung")]
    assert oben == sorted(oben) and len(set(oben[:2])) == 2, oben
    assert p.locator("#n-gewinn").bounding_box()["y"] <= p.locator("#n-rendite").bounding_box()["y"] < oben[-1]
    assert p.locator("#n-gewinn").bounding_box()["y"] < p.viewport_size["height"]                      # ohne Blättern zu sehen
    folge = p.evaluate("""() => ['#depotwert', '#n-gewinn', '#zahlenHinweise', '#rechnung'].map(q => document.querySelector(q))
        .every((n, i, l) => !i || l[i - 1].compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING)""")
    assert folge                                                                                       # auch beim Vorlesen und mit Tab
    s.sauber()


@BREITEN
def test_hinweise_stehen_gezaehlt_in_einer_zeile(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    h = p.locator("#zahlenHinweise")
    n = h.locator(":scope > p").count()
    assert n > 1
    expect(h.locator("summary")).to_have_text(f"{n} Hinweise zu den Zahlen")
    expect(h.locator("a").first).to_be_hidden()
    h.locator("summary").focus()
    p.keyboard.press("Enter")
    for x in h.locator(":scope > p").all():
        expect(x).to_be_visible()
    p.keyboard.press("Tab")
    assert p.evaluate("document.activeElement.closest('#zahlenHinweise') != null")
    assert p.evaluate("document.documentElement.scrollWidth") <= breite
    s.sauber()


def test_ein_hinweis_und_keiner(seite):
    s = seite()
    ts = s.ersatz.echt("/api/depot")["tranchen"]
    gezaehlt = set()
    for isin in sorted({t["isin"] for t in ts if t["rest"] > 0}):
        p = s.oeffne(f"#/uebersicht?q={isin}")
        p.locator(".ub-notizen").wait_for()
        h = p.locator("#zahlenHinweise")
        n = h.locator(":scope > p").count()
        gezaehlt.add(n)
        if n:
            expect(h.locator("summary")).to_have_text("1 Hinweis zu den Zahlen" if n == 1 else re.compile(rf"^{n} Hinweise zu den Zahlen$"))
        else:
            expect(h).to_have_count(0)
    assert {0, 1} <= gezaehlt
    s.sauber()


@BREITEN
def test_verborgen_nennt_oben_keinen_betrag(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    p.locator("#verbergenBtn:visible, #verbergenBtn2:visible").click()
    s.ruhig()
    s.aufklappen("#zahlenHinweise")
    text = p.locator(".ub-notizen").inner_text()
    assert "€" not in re.sub(r"[•∙●·*]+\s*€", "", text) or not re.search(r"\d+,\d\d\s*€", text), text
    s.sauber()

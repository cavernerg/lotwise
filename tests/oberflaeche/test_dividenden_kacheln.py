"""„Dividenden & Zinsen“ in Kacheln: was in welcher steht, was frei bleibt, und am Handy die Kernzeilen und das Gelbe.
Die Regeln für alle Seiten prüft test_kacheln.py. Nur Musterdaten."""
import json
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.test_handy_links import ZU_KLEIN

KACHELN = "() => [...document.querySelectorAll('#seite .kachel')].map(k => k.getAttribute('aria-labelledby'))"
ALLE = ["h-ertr-rechnung", "h-ertr-jahr", "h-ertr-papier", "h-ertr-zuletzt"]
BETRAG = r"\d[\d.]*(,\d\d)?.€"


def offen(p):
    """Je zuklappbare Kachel: ist sie offen?"""
    return dict(p.locator(".k-knopf").evaluate_all("l => l.map(k => [k.closest('h2').id, k.getAttribute('aria-expanded') === 'true'])"))


def kern(p, h):
    return p.locator(f".k-klappt:has(#{h}) .k-kern")


def ohne_beleg(s):
    """GET /api/depot, in dem keiner Zahlung ein Beleg beiliegt."""
    def route(r):
        j = json.loads(r.fetch().text())
        for t in j["tranchen"]:
            for e in t["ertraege"]:
                e.update(ohne_beleg=True, beleg=None)
        r.fulfill(status=200, headers={"Content-Type": "application/json", "ETag": '"x"'}, body=json.dumps(j))
    s.page.route(re.compile(r".*/api/depot$"), route)


def test_was_in_welcher_kachel_steht(seite):
    s = seite(1440)
    p = s.oeffne("#/ertraege")
    assert p.evaluate(KACHELN) == ALLE
    drin = {"h-ertr-rechnung": ["#ertrRechnung"], "h-ertr-jahr": ["#cErtrag2 svg", ".dv-zahlen"], "h-ertr-papier": ["#ertrPapiere"],
            "h-ertr-zuletzt": ["#ertrZuletzt", "#ertrAeltere"]}
    for h, stellen in drin.items():
        for q in stellen:
            expect(p.locator(f"section.kachel[aria-labelledby={h}] {q}")).to_have_count(1)
    assert p.locator(".k-knopf, .k-kern, .k-gelb").count() == 0                     # am Rechner klappt nichts
    expect(p.locator("#seite > .seitenkopf")).to_have_count(1)
    s.oeffne("#/ertraege?f=land:Nirgends")
    expect(p.locator("#seite .kachel")).to_have_count(0)                            # die leere Ansicht und die Schildchen stehen frei
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 1181, 1180])
def test_rechnung_neben_je_jahr(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/ertraege")
    r, j, je = (p.locator(f"section.kachel[aria-labelledby={h}]").bounding_box() for h in ALLE[:3])
    if breite > 1180:
        assert r["y"] == j["y"] and r["x"] < j["x"] and abs(r["width"] - j["width"]) < 1, (r, j)
    else:
        assert r["x"] == j["x"] and r["y"] < j["y"], (r, j)
    ganz = je["width"]
    assert je["y"] > max(r["y"], j["y"]) and ganz >= j["x"] + j["width"] - r["x"] - 1, (r, j, je)
    breit = p.locator("#ertrPapiere").bounding_box()["width"]
    assert breit > ganz - 60, (breit, ganz)                                          # die Balken nutzen die Breite ihrer Kachel
    s.sauber()


def test_kernzeilen_am_handy(seite):
    s = seite(390)
    p = s.oeffne("#/ertraege")
    assert p.evaluate(KACHELN) == ALLE
    assert offen(p) == {"h-ertr-jahr": False, "h-ertr-papier": False, "h-ertr-zuletzt": True}
    assert p.locator("#h-ertr-rechnung button").count() == 0                        # die wichtigste Kachel hat keinen Pfeil
    expect(p.locator("#ertrRechnung")).to_be_visible()
    expect(kern(p, "h-ertr-jahr")).to_have_text(re.compile(rf"^{BETRAG} ausgezahlt \d{{4}}$"), use_inner_text=True)
    expect(kern(p, "h-ertr-zuletzt")).to_have_text(re.compile(rf"^{BETRAG} ausgezahlt am \d\d\.\d\d\.\d{{4}}$"), use_inner_text=True)
    for h in ALLE[1:]:
        expect(kern(p, h).locator(".wort")).to_have_count(1)                        # jede Kernzeile trägt ein erklärtes Wort
        assert p.locator(f"#{h} .wort").count() == 0                                # die Überschrift erklärt am Handy nichts
    assert p.locator("#cErtrag2 svg, #ertrPapiere .name").count() == 0              # gezeichnet wird erst beim Aufklappen
    assert p.evaluate(ZU_KLEIN) == []
    s.aufklappen("#h-ertr-jahr .k-knopf", "#h-ertr-papier .k-knopf")
    expect(p.locator("#cErtrag2 svg")).to_be_visible()
    name = p.locator("#ertrPapiere .name a").first.inner_text()
    expect(kern(p, "h-ertr-papier")).to_have_text(re.compile(rf"^{BETRAG} ausgezahlt, {re.escape(name)}$"), use_inner_text=True)
    expect(kern(p, "h-ertr-papier").locator(".wort")).to_have_text("ausgezahlt")
    kern(p, "h-ertr-papier").locator(".wort").click()
    expect(p.locator(".erkl-blase")).to_contain_text("am meisten ausgezahlt")
    s.sauber()


def test_gelbes_auch_zugeklappt(seite):
    s = seite(390)
    ohne_beleg(s)
    p = s.oeffne("#/ertraege")
    gelb = p.locator(".k-klappt:has(#h-ertr-zuletzt) .k-gelb")
    expect(gelb).to_be_hidden()                                                     # offen steht es im Inhalt
    p.locator("#h-ertr-zuletzt .k-knopf").click()
    expect(gelb).to_have_text(re.compile(r"^\d+ Belege fehlen Beleg anhängen$"), use_inner_text=True)
    s.sauber()


def test_verborgene_betraege_in_den_kernzeilen(seite):
    s = seite(390)
    p = s.oeffne("#/ertraege")
    p.locator("#verbergenBtn2").click()
    for h in ALLE[1:]:
        expect(kern(p, h)).to_have_text(re.compile("^•+"), use_inner_text=True)
    s.sauber()

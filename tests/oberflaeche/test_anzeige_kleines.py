"""Kleine Dinge der Anzeige: richtige Fälle, Abstände, Kanten und Angaben, die nicht verschwinden. Nur Musterdaten."""
import re

import pytest
from playwright.sync_api import expect


def test_auswahl_und_mittel_in_richtigem_deutsch(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    expect(p.locator(".seitenkopf")).to_contain_text("30 Käufe, ")
    s.oeffne("#/uebersicht?f=status:verkauft")
    expect(p.locator(".seitenkopf")).to_contain_text(re.compile(r"\d+ von 30 Käufen, "))
    assert p.evaluate("import('/js/texte.js').then(m => [m.T.ueb.paMittel(1), m.T.ueb.paMittel(3), m.T.ueb.vonAllen(1, 1), m.T.ueb.kaeufe(1)])") == \
        ["aus einem vollen Kalenderjahr", "Durchschnitt aus 3 vollen Kalenderjahren", "1 von 1 Kauf", "1 Kauf"]
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_ohne_angabe_und_angaben_ergaenzen_getrennt(seite, breite):
    s = seite(breite)

    def ohne(route):
        j = route.fetch().json()
        for x in j["papiere"].values():
            x["land"] = "–"
        route.fulfill(json=j)
    s.page.route(re.compile(r".*/api/depot$"), ohne)
    p = s.oeffne("#/uebersicht?auf=land")
    if breite == 390:
        s.aufklappen("#h-auf .k-knopf")
    name = p.locator("#cAuf .name", has_text="Ohne Angabe")
    oben, unten = name.locator("a").first.bounding_box(), name.get_by_role("link", name="Angaben ergänzen").bounding_box()
    assert unten["y"] >= oben["y"] + oben["height"] - 2
    s.foto("ohne-angabe")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
@pytest.mark.parametrize("adresse", ["#/uebersicht", "#/ertraege", "#/belege", "#/belege?t=bank", "#/papier/ZZ00POLA0004"])
def test_benachrichtigen_buendig(seite, breite, adresse):
    if breite < 760 and ("papier" in adresse or "uebersicht" in adresse):
        pytest.skip("steht dort unter den Zahlen (test_seiten_klar.py, test_uebersicht_gewinn_oben.py)")
    s = seite(breite)
    p = s.oeffne(adresse)
    k = p.locator("#meldenBei").first
    k.wait_for()
    # im Seitenkopf, zuletzt: am Rechner bündig am rechten Rand, am Handy am linken oder gleich hinter dem Knopf davor
    versatz = k.evaluate("""(k, rechts) => { const r = document.createRange(); r.selectNodeContents(k); const kopf = k.closest('.seitenkopf').getBoundingClientRect(), t = r.getBoundingClientRect();
      const vor = k.previousElementSibling, daneben = vor && vor.getBoundingClientRect().bottom > t.top + 4 ? vor.getBoundingClientRect().right + 16 : kopf.left;
      return k.nextElementSibling ? 999 : rechts ? kopf.right - t.right : t.left - daneben; }""", breite > 760)
    assert abs(versatz) <= 1, versatz
    s.sauber()


@pytest.mark.parametrize("breite", [390, 320])
def test_filter_zuruecksetzen_buendig_am_handy(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe?g=kauf&f=land:USA&q=polar")
    k = p.locator(".chips [data-teil=zurueck]")
    k.wait_for()
    links = k.evaluate("k => { const r = document.createRange(); r.selectNodeContents(k); return r.getBoundingClientRect().left - k.parentElement.getBoundingClientRect().left; }")
    assert abs(links) < 1, links                                                        # eigene Zeile, bündig unter den Schildchen
    s.sauber()


def test_knopf_in_einer_zahlenspalte_hat_die_textschrift(seite):
    s = seite()
    p = s.oeffne("#/einstellungen/papiere")
    schrift = "n => getComputedStyle(n).fontFamily"
    knopf = p.locator("table.t tbody td.n .knopf").first
    assert knopf.evaluate(schrift) == p.locator("#seite p").first.evaluate(schrift)
    s.sauber()


def test_saeulen_eckig_und_verkaufsmarke_wie_in_der_legende(seite):
    s = seite()
    p = s.oeffne("#/ertraege")
    p.locator("#cErtrag2 svg").wait_for()
    assert p.locator("#cErtrag2 svg path").count() == 0 and p.locator("#cErtrag2 svg rect").count() > 3
    s.oeffne("#/papier/ZZ00KRAN0005")
    expect(p.locator(".pa-legende")).to_contain_text("▼ verkauft")                        # gefüllt wie im Bild
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_tag_der_schlusskurse_bleibt_bei_einem_alten_kurs(seite, breite):
    s = seite(breite)
    offen = next(t["isin"] for t in s.ersatz.echt("/api/depot")["tranchen"] if t["rest"] > 0)

    def alt(route):
        j = route.fetch().json()
        j["kursstand"][offen].update(datum="2025-06-10", veraltet=True)
        route.fulfill(json=j)
    s.page.route(re.compile(r".*/api/depot$"), alt)
    p = s.oeffne("#/uebersicht")
    expect(p.locator(".ub-titel")).to_contain_text(re.compile(r"Schlusskurse vom \d\d\.\d\d\.2026"))
    expect(p.locator(".ub-stand", has_text="1 Papier mit altem Kurs, vom 10.06.2025")).to_have_count(1)
    expect(p.locator("#seite").get_by_text("1 Papier mit altem Kurs", exact=False)).to_have_count(1)
    s.foto("alter-kurs")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_papiere_und_kurse_nennen_art_und_land(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/einstellungen/papiere")
    x = next(x for x in s.ersatz.echt("/api/papiere")["papiere"] if x.get("art") and x.get("land") and not x.get("ist_index"))
    zeile = p.locator("table[aria-labelledby=h-pap] tbody tr", has_text=x["isin"])
    expect(zeile).to_contain_text(f"{x['isin']}, {x['art']}, {x['land']}")
    s.sauber()

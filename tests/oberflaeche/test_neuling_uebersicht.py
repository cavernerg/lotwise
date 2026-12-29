"""Übersicht aus der Sicht eines Neulings: welche Papiere im Gewinn fehlen, steht als Zeile in der Rechnung; es gibt eine Rendite im Jahr; das eingezahlte Geld
heißt „Investiertes Kapital“; die Erklärung zum Vergleichsindex nennt die Kennung des Fonds."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.neuling import funde
from tests.oberflaeche.test_uebersicht_kennzahlen import notiz, posten


def _fehlend(s):
    d = s.ersatz.echt("/api/depot")
    return d, [t for t in d["tranchen"] if (t["einstand_offen"] or t["erloes_offen"]) and t["rest"] > 0]


@pytest.mark.parametrize("breite", [1440, 390])
def test_in_der_rechnung_steht_was_fehlt_und_wo_man_es_eintraegt(seite, breite):
    s = seite(breite)
    d, fehlt = _fehlend(s)
    assert len(fehlt) == 1
    p = s.oeffne()
    if breite == 390:
        s.aufklappen("#h-rechnung .k-knopf")
    hinweis = p.locator("#ohneKaufpreis")
    expect(hinweis).to_be_visible()
    expect(notiz(p, "gewinn")).to_contain_text("ohne die 50 Stück " + d["papiere"][fehlt[0]["isin"]]["name"])
    expect(hinweis).to_contain_text(d["papiere"][fehlt[0]["isin"]]["name"])
    expect(hinweis).to_contain_text("Kaufpreis fehlt")
    wert, summe = p.locator("#depotwert").bounding_box(), p.locator("#rechnung tr.su").bounding_box()
    assert wert["y"] < hinweis.bounding_box()["y"] < summe["y"]                   # die letzte Zeile vor der Summe
    erklaerung = p.locator(".ub-titel .erkl-text").first.text_content()
    assert "Alle Papiere" in erklaerung and "zählt ein Papier trotzdem mit" in erklaerung   # der Wert ist vollständig
    hinweis.get_by_role("link", name="Kaufpreis eintragen").click()
    expect(p).to_have_url(re.compile(rf"k={fehlt[0]['id']}\b"))
    expect(p.locator("#kaufAuszug button", has_text="Kaufpreis eintragen")).to_be_visible()
    s.sauber()


def test_ohne_luecke_kein_hinweis(seite):
    s = seite()

    def ohne(route):
        d = route.fetch().json()
        d["tranchen"] = [t for t in d["tranchen"] if not (t["einstand_offen"] or t["erloes_offen"])]
        route.fulfill(json=d)
    s.page.route("**/api/depot", ohne)
    p = s.oeffne()
    expect(p.locator("#depotwert")).to_be_visible()
    expect(p.locator("#ohneKaufpreis, .ohne-preis, .ub-fehlt")).to_have_count(0)
    assert "Alle Papiere" in p.locator(".ub-titel .erkl-text").first.text_content()


@pytest.mark.parametrize("breite", [1440, 390])
def test_eine_rendite_pro_jahr_und_die_jahre_dazu(seite, breite):
    s = seite(breite)
    p = s.oeffne()
    k = notiz(p, "rendite")
    expect(k.locator(".ub-zahl")).to_contain_text("%")
    expect(k).to_contain_text(re.compile(r"Durchschnitt aus \d+ vollen Kalenderjahren"))
    k.locator(".erkl .wort").click()
    zeilen = p.locator("#erkl-blase table tr")
    expect(p.locator("#erkl-blase")).to_be_visible()
    if breite == 390:                                                              # am Handy steht die kleine Tabelle in der Erklärung
        expect(zeilen.first).to_be_visible()
        texte = zeilen.all_inner_texts()
        assert len(texte) >= 3 and all(re.search(r"20\d\d.*\t.*(%|–)", t) for t in texte), texte
    else:                                                                          # am Rechner zeigen sie die Charts
        expect(zeilen).to_have_count(0)
    assert p.evaluate("(() => { const r = document.getElementById('erkl-blase').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight && r.right <= innerWidth; })()")
    assert "Mittel je Kalenderjahr" not in p.locator("#seite").inner_text()
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_eigenes_geld_im_depot(seite, breite):
    s = seite(breite)
    p = s.oeffne()
    expect(posten(p, "Investiertes Kapital").locator("td.n")).to_contain_text("€")
    assert funde(p, "etto eingezahlt") == []
    s.sauber()


def test_erklaerung_zum_index_nennt_die_kennung_des_fonds(seite):
    p = seite().oeffne()
    expect(p.locator("#n-index .erkl-text")).to_contain_text(re.compile(r"\((ISIN|WKN) [A-Z0-9]+\)"))

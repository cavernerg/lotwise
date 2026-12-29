"""Übersicht unten: Verlauf, Rechnung in ganzer Breite, dann „Gewinn je Papier“ neben „Zuletzt eingegangen“ und Dividenden je Jahr neben der Aufteilung.
Am Handy klappen alle Kacheln außer dem Verlauf zu und zeigen eine Kernzeile; Gelbes bleibt mit seinem Weg zu sehen. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

UNTEN = ["h-verlauf", "h-rechnung", "h-beitrag", "h-zuletzt", "h-ertr", "h-auf"]
ZU = ["h-rechnung", "h-beitrag", "h-zuletzt", "h-ertr", "h-auf"]
BETRAG = r"[+−]?[\d.]+(,\d\d)?.€"


def kachel(p, i):
    return p.locator(f"#seite .kachel[aria-labelledby={i}]")


def kern(p, i):
    return kachel(p, i).locator(".k-kern")


@pytest.mark.parametrize("breite", [1440, 1181, 390, 320])
def test_reihenfolge_und_paare(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    ids = p.locator("#seite .kachel").evaluate_all("l => l.map(k => k.getAttribute('aria-labelledby'))")
    assert [i for i in ids if i != "h-hinweise"] == UNTEN
    b = {i: kachel(p, i).bounding_box() for i in UNTEN}
    assert b["h-verlauf"]["y"] < b["h-rechnung"]["y"] < b["h-beitrag"]["y"] < b["h-ertr"]["y"]
    for links, rechts in (("h-beitrag", "h-zuletzt"), ("h-ertr", "h-auf")):
        if breite > 1180:
            assert b[links]["y"] == b[rechts]["y"] and b[links]["width"] > b[rechts]["width"] * 1.3
            assert b[links]["width"] < b["h-rechnung"]["width"]
        else:
            assert b[links]["y"] < b[rechts]["y"] and b[links]["width"] == b[rechts]["width"]
    s.sauber()


def test_zusatz_der_rechnung_steht_neben_dem_namen(seite):
    p = seite(1440).oeffne("#/uebersicht")
    name, zusatz = (p.locator("#rechnung tr th").first.locator(q).first.bounding_box() for q in (":scope > .erkl", ":scope > .sub"))
    assert zusatz["x"] > name["x"] + name["width"] and abs(zusatz["y"] - name["y"]) < 8, (name, zusatz)


def test_am_rechner_ist_alles_offen(seite):
    p = seite(1440).oeffne("#/uebersicht")
    assert p.locator("#seite .k-knopf, #seite .k-kern, #seite .k-gelb").count() == 0
    for q in ("#cVerlauf svg", "#cBeitrag .name", "#cAuf .name", "#cErtrag svg", ".ub-zuletzt li"):
        expect(p.locator(q).first).to_be_visible()
    expect(p.locator(".ub-zuletzt li")).to_have_count(7)
    expect(kachel(p, "h-zuletzt").locator(".k-kopf a")).to_have_text("Alle Zahlungen")


@pytest.mark.parametrize("breite", [390, 320])
def test_kernzeilen_am_handy(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    assert p.locator("#h-verlauf button").count() == 0 and p.locator("#cVerlauf svg").count() == 1
    for i in ZU:
        expect(p.locator(f"#{i} .k-knopf")).to_have_attribute("aria-expanded", "false")
    expect(kern(p, "h-rechnung")).to_have_text(re.compile(rf"^{BETRAG} Kursgewinn$"), use_inner_text=True)
    expect(kern(p, "h-beitrag")).to_have_text(re.compile(rf"^{BETRAG} (Gewinn|Verlust), \S.+"), use_inner_text=True)
    expect(kern(p, "h-zuletzt")).to_have_text(re.compile(rf"^{BETRAG} am \d\d\.\d\d\.\d{{4}}$"), use_inner_text=True)
    expect(kern(p, "h-ertr")).to_have_text(re.compile(rf"^{BETRAG} ausgezahlt \d{{4}}$"), use_inner_text=True)
    expect(kern(p, "h-auf")).to_have_text(re.compile(r"^\d+,\d.% Anteil, \S.*"), use_inner_text=True)
    expect(p.locator("#h-auf .k-knopf")).to_have_text("Aufteilung nach Land")
    # Bilder erst beim Aufklappen, Verweise und Umschalter auch
    assert p.locator("#cBeitrag *, #cAuf *, #cErtrag *").count() == 0
    expect(kachel(p, "h-auf").locator(".segment")).to_be_hidden()
    for i, was in (("h-beitrag", "#cBeitrag .name"), ("h-auf", "#cAuf .name"), ("h-ertr", "#cErtrag svg"), ("h-zuletzt", ".ub-zuletzt li"), ("h-rechnung", "#rechnung")):
        s.aufklappen(f"#{i} .k-knopf")
        expect(p.locator(was).first).to_be_visible()
    expect(p.locator(".ub-zuletzt li")).to_have_count(5)
    expect(kern(p, "h-rechnung")).to_be_visible()                                  # die Kernzahl bleibt stehen
    expect(p.locator("#seite .k-gelb").first).to_be_hidden()
    s.sauber()


@pytest.mark.parametrize("breite", [390, 320])
def test_erklaerung_am_wort_in_der_kernzeile(seite, breite):
    """Die Überschrift klappt und erklärt darum nichts: Was am Rechner an ihr hängt, hängt am Handy am Wort in der Kernzeile."""
    p = seite(breite).oeffne("#/uebersicht")
    for i, wort, anfang in (("h-beitrag", "Gewinn", "Gewinn je Papier im Zeitraum"), ("h-auf", "Anteil", "Wie sich der heutige Wert")):
        kern(p, i).locator(".wort", has_text=wort).tap()
        expect(p.locator("#erkl-blase")).to_contain_text(anfang)
        expect(p.locator(f"#{i} .k-knopf")).to_have_attribute("aria-expanded", "false")
        p.keyboard.press("Escape")
        expect(p.locator("#erkl-blase")).to_be_hidden()


@pytest.mark.parametrize("breite", [390, 320])
def test_gelbes_bleibt_auch_zugeklappt_mit_seinem_weg(seite, breite):
    p = seite(breite).oeffne("#/uebersicht")
    gelb = kachel(p, "h-rechnung").locator(".k-gelb")
    expect(gelb.locator("mark")).to_have_text("Kaufpreis fehlt")
    expect(gelb.locator("a")).to_have_text("Kaufpreis eintragen")
    gelb = kachel(p, "h-zuletzt").locator(".k-gelb")
    expect(gelb.locator("mark")).to_have_text(re.compile(r"^\d+ Belege? fehl(t|en)$"))
    expect(gelb.locator("button")).to_have_text("Beleg anhängen")
    with p.expect_file_chooser():
        gelb.locator("button").tap()
    expect(p.locator("#h-zuletzt .k-knopf")).to_have_attribute("aria-expanded", "false")


def test_verborgene_betraege_in_den_kernzeilen(seite):
    p = seite(390).oeffne("#/uebersicht")
    p.locator("#verbergenBtn2").tap()
    for i in ("h-rechnung", "h-beitrag", "h-zuletzt", "h-ertr"):
        expect(kern(p, i)).to_contain_text("•")
        assert not re.search(r"\d{1,3}(\.\d{3})*,\d\d|\d\.\d{3}", kern(p, i).inner_text().split(" am ")[0]), i


def test_zuletzt_nennt_dieselben_zahlungen_wie_dividenden_und_zinsen(seite):
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    oben = p.locator(".ub-zuletzt li").evaluate_all("l => l.map(z => [z.querySelector('a').textContent, z.querySelector('.sub').textContent.slice(0, 10), z.querySelector('.ub-zahlung').textContent.trim()])")
    p = s.oeffne("#/ertraege")
    dort = p.locator("#ertrZuletzt tbody tr:has(td.dv-netto[data-wort])").evaluate_all("l => l.map(z => [z.querySelector('a').textContent, z.querySelector('.dv-tag').textContent, z.querySelector('.dv-netto .eur').textContent.trim()])")
    assert len(oben) == 7 and oben == dort[:7]

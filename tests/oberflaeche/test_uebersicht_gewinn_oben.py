"""Übersicht oben: Investiertes Kapital, Gewinn, Rendite und Index stehen frei auf dem Grund direkt unter dem Depotwert, vor der Rechnung. Was an den
Zahlen geschätzt oder veraltet ist, steht mit seiner Anzahl in einer eigenen Kachel: am Rechner rechts daneben und offen, am Handy darunter und
anfangs zu. Alles Weitere liegt in Kacheln. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import groesse
from tests.oberflaeche.test_handy_links import ZU_KLEIN
from tests.oberflaeche.test_uebersicht_kennzahlen import _neue_schnittstelle, posten

BREITEN = pytest.mark.parametrize("breite", [1440, 1181, 390, 320])
KENNZAHLEN = ["#n-kapital", "#n-gewinn", "#n-rendite", "#n-index"]
KNOPF = "#h-hinweise .k-knopf"


@BREITEN
def test_oben_steht_frei_was_man_zuerst_liest(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    kasten = {q: p.locator(q).bounding_box() for q in ("#depotwert", *KENNZAHLEN, "#zahlenHinweise", "#h-rechnung")}
    y = {q: b["y"] for q, b in kasten.items()}
    assert y["#depotwert"] < min(y[q] for q in KENNZAHLEN) and max(y[q] for q in KENNZAHLEN) < y["#h-rechnung"], y
    assert y["#n-gewinn"] < p.viewport_size["height"]                                                  # ohne Blättern zu sehen
    # vier in einer Reihe, wo Platz ist, sonst zu zweit
    assert len({round(y[q]) for q in KENNZAHLEN}) == (1 if breite == 1440 else 2), y
    assert y["#n-kapital"] == y["#n-gewinn"] and y["#n-rendite"] == y["#n-index"]
    h, wert = kasten["#zahlenHinweise"], kasten["#depotwert"]
    if breite > 1180:
        assert h["x"] > kasten["#n-gewinn"]["x"] and h["y"] <= wert["y"]                               # rechts neben Wert und Kennzahlen
    else:
        assert y["#n-index"] < h["y"] < y["#h-rechnung"]
    folge = p.evaluate("""l => l.map(q => document.querySelector(q)).every((n, i, l) => !i || l[i - 1].compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING)""",
                       ["#depotwert", *KENNZAHLEN, "#zahlenHinweise", "#h-rechnung"])
    assert folge                                                                                       # auch beim Vorlesen und mit Tab
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_was_frei_steht_und_was_in_welcher_kachel(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    for q in ("h1", ".zeitraum", "#meldenBei", "#depotwert", ".re-satz", *KENNZAHLEN):
        assert p.locator(f"#seite {q}").count() and not p.locator(f"#seite .kachel {q}").count(), q
    kacheln = p.locator("#seite .kachel").evaluate_all("l => l.map(k => k.getAttribute('aria-labelledby'))")
    assert kacheln[0] == "h-hinweise" and set(kacheln) >= {"h-rechnung", "h-verlauf", "h-beitrag", "h-zuletzt", "h-auf", "h-ertr"}
    for titel, inhalt in {"h-hinweise": ".ub-stand", "h-rechnung": "#rechnung", "h-verlauf": "#cVerlauf", "h-beitrag": "#cBeitrag", "h-auf": "#cAuf", "h-ertr": "#cErtrag"}.items():
        assert p.locator(f".kachel[aria-labelledby={titel}] {inhalt}").count(), titel
    # Gelbes steht frei oder in einer offenen Kachel; in einer zugeklappten sagt es die Zeile unter der Kernzeile
    gelb = p.locator("#seite mark").evaluate_all("l => l.map(m => [m.textContent, m.checkVisibility() || !!m.closest('.k-inhalt[hidden]')?.closest('.kachel').querySelector('.k-gelb mark')?.checkVisibility()])")
    assert len(gelb) >= 2 and all(sichtbar for _, sichtbar in gelb), gelb
    assert p.locator("#h-verlauf button").count() == 0                                                 # die wichtigste Kachel hat keinen Pfeil
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_benachrichtigen_steht_am_handy_unter_den_zahlen(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#meldenBei")).to_have_count(1)
    y = {q: p.locator(q).bounding_box()["y"] for q in ("#meldenBei", "#depotwert", "#n-index", "#zahlenHinweise")}
    assert y["#meldenBei"] < y["#depotwert"] if breite == 1440 else y["#n-index"] < y["#meldenBei"] < y["#zahlenHinweise"], y
    p = s.oeffne("#/uebersicht?zr=j2001")                                                              # ohne Zahlen bleibt der Knopf im Kopf
    expect(p.locator("#depotwert")).to_have_count(0)
    expect(p.locator(".seitenkopf #meldenBei")).to_have_count(1)
    s.sauber()


@pytest.mark.parametrize("breite", [390, 320])
def test_index_wechseln_am_handy(seite, breite):
    """In der schmalen Spalte stehen das erklärte Wort und der Knopf untereinander: Beide lassen sich treffen, und die Auswahl passt hinein."""
    s = seite(breite)
    _neue_schnittstelle(s.page, [])
    p = s.oeffne("#/uebersicht")
    assert p.evaluate(ZU_KLEIN) == []
    p.locator("#n-index button", has_text="Index wechseln").tap()
    wahl, zelle = p.locator("#idxWahl").bounding_box(), p.locator("#n-index").bounding_box()
    assert wahl["width"] > 90 and wahl["x"] + wahl["width"] <= zelle["x"] + zelle["width"], (wahl, zelle)
    s.sauber()


@pytest.mark.parametrize("adresse", ["#/uebersicht", "#/uebersicht?zr=1j", "#/uebersicht?f=land:USA"])
def test_investiertes_kapital_gleicht_seiner_zeile(seite_konto, adresse):
    s = seite_konto()
    p = s.oeffne(adresse)
    k, zeile = p.locator("#n-kapital"), posten(p, "Investiertes Kapital")
    ziffern = lambda t: re.sub(r"[^\d,−]", "", t)  # noqa: E731
    assert ziffern(k.locator(".ub-zahl").inner_text()) == ziffern(zeile.locator("td.n").inner_text())
    zusatz = zeile.locator(".sub").inner_text().rsplit(", ", 1)[1]                                      # „geschätzt“, „laut Kontoauszügen“ …
    name = "Investiertes Kapital" + (" im Zeitraum" if "zr=" in adresse else "")
    expect(k.locator("p").last).to_have_text(f"{name}, {zusatz}", use_inner_text=True)
    assert k.locator(".erkl-text").text_content() == zeile.locator("th .erkl-text").first.text_content()
    assert not k.locator(".pos, .neg").count()                                                         # weder Gewinn noch Verlust
    s.sauber()


@BREITEN
def test_hinweise_stehen_gezaehlt_in_einer_kachel(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    h = p.locator("#zahlenHinweise")
    punkte = h.locator("li")
    n = punkte.count()
    assert n > 1
    expect(h.locator("h2")).to_have_text(f"{n} Hinweise zu den Zahlen")
    if breite > 760:
        assert h.locator("button.k-knopf").count() == 0                                                # am Rechner offen, ohne Pfeil
    else:
        expect(h.locator("a").first).to_be_hidden()
        p.locator(KNOPF).focus()
        p.keyboard.press("Enter")
        expect(p.locator(KNOPF)).to_be_focused()
        p.keyboard.press("Tab")
        assert p.evaluate("document.activeElement.closest('#zahlenHinweise li') != null")
    for x in punkte.all():
        expect(x).to_be_visible()
    assert p.evaluate("document.documentElement.scrollWidth") <= breite
    s.sauber()


def test_offene_hinweise_bleiben_beim_drehen_offen(seite):
    s = seite(390)
    p = s.oeffne("#/uebersicht")
    p.locator(KNOPF).tap()
    groesse(p, 844, 390)
    expect(p.locator("#zahlenHinweise li").first).to_be_visible()
    groesse(p, 390, 844)
    expect(p.locator(KNOPF)).to_have_attribute("aria-expanded", "true")
    s.sauber()


def test_ein_hinweis_und_keiner(seite):
    s = seite()
    ts = s.ersatz.echt("/api/depot")["tranchen"]
    gezaehlt = set()
    for isin in sorted({t["isin"] for t in ts if t["rest"] > 0}):
        p = s.oeffne(f"#/uebersicht?q={isin}")
        p.locator(".ub-notizen").wait_for()
        h = p.locator("#zahlenHinweise")
        n = h.locator("li").count()
        gezaehlt.add(n)
        breit = p.locator(".ub-oben > div").bounding_box()["width"] / p.locator(".ub-oben").bounding_box()["width"]
        if n:
            expect(h.locator("h2")).to_have_text("1 Hinweis zu den Zahlen" if n == 1 else f"{n} Hinweise zu den Zahlen")
            assert breit < 0.8
        else:
            expect(h).to_have_count(0)
            assert breit == 1                                                                          # die Kennzahlen nehmen die ganze Breite
    assert {0, 1} <= gezaehlt
    s.sauber()


@BREITEN
def test_verborgen_nennt_oben_keinen_betrag(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    p.locator("#verbergenBtn:visible, #verbergenBtn2:visible").click()
    s.ruhig()
    for q in KENNZAHLEN[:2] + KENNZAHLEN[3:]:
        expect(p.locator(f"{q} .ub-zahl")).to_have_text(re.compile(r"^[^\d]*€$"))
    text = p.locator(".ub-oben").text_content()                                                        # auch Erklärungen und Zugeklapptes
    assert not re.search(r"\d\s*€", text), text
    s.sauber()


def test_scheitert_die_rechnung_steht_der_fehler_an_seiner_stelle(seite):
    """Ein Fehler in einem Teil reißt weder die Kennzahlen noch die übrigen Kacheln mit."""
    s = seite()
    s.page.route("**/js/ui/rechnung.js", lambda r: r.fulfill(response=(a := r.fetch()), body=a.text().replace("  if (!name) throw", "  throw", 1).replace("throw new Error('Rechnung ohne Namen')", "throw new Error('Probe')")))
    p = s.oeffne("#/uebersicht")
    expect(p.locator(".kachel[aria-labelledby=h-rechnung] .fehlerband button", has_text="Noch einmal")).to_be_visible()
    expect(p.locator("#n-kapital .ub-zahl")).to_contain_text("€")
    expect(p.locator("#cVerlauf svg")).to_be_visible()


@pytest.mark.parametrize("breite", [1440, 390])
def test_leeres_konto_begruessung_frei_rechnung_in_der_kachel(browser, tmp_path, breite):
    import muster_server as ms
    from tests.oberflaeche.conftest import Seite
    with ms.laufender_server(ms.umgebung(tmp_path, muster=False, entwicklung=True)) as basis:
        s = Seite(browser, basis, breite)
        p = s.oeffne("#/uebersicht")
        expect(p.locator("#seite .kachel")).to_have_count(1)
        expect(p.locator("#seite .kachel")).to_contain_text("Hier entsteht deine Rechnung")
        expect(p.locator("#seite .kachel .re")).to_be_visible()
        assert not p.locator("#seite .kachel :is(h1, .ablage)").count()
        s.sauber()
        s.schliessen()

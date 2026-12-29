"""Verweise in die Seite „Charts“: von der Übersicht, von „Papiere“, von der Seite eines Papiers und vom Auszug eines Kaufs. Jeder führt an die
richtige Stelle mit der richtigen Linie; am Handy gibt es keinen. Dazu die Rendite je Jahr, die am Rechner in die Charts gezogen ist."""
import re

from playwright.sync_api import expect

from tests.oberflaeche.test_charts_vergleich import ALLES, LINIEN, angehakt, zeile
from tests.oberflaeche.test_papier_kacheln import geaendert

PAPIER = "ZZ00NORD0002"
VERGLEICH = "Im Vergleich ansehen"


def ziel(p):
    return p.evaluate("() => decodeURIComponent(location.hash)")


def test_vom_papier_steht_es_ausgewaehlt_neben_allem(seite):
    s = seite()
    p = s.oeffne(f"#/papier/{PAPIER}?f=land:Japan&q=nichts")                      # Filter und Suche blendeten die Linie aus
    p.locator("#imVergleich").click()
    expect(p.locator("#chBild")).to_be_visible()
    s.ruhig()
    assert ziel(p).startswith("#/charts/vergleich?") and "f=" not in ziel(p) and "q=" not in ziel(p)
    assert sorted(angehakt(p)) == sorted(["*", PAPIER]) == sorted(p.evaluate(LINIEN))
    name = p.locator(f'#chListe tr[data-linie="{PAPIER}"] .ch-name').inner_text()
    expect(p.locator("#chBild")).to_have_attribute("aria-label", re.compile(re.escape(name)))
    expect(p.locator(f'#chBild path[data-schluessel="{PAPIER}"]')).to_have_class(re.compile(r"\bln-wahl\b"))
    expect(zeile(p, ALLES)).to_have_count(1)
    s.sauber()


def test_vom_kauf_steht_genau_er_ausgewaehlt(seite):
    s = seite()
    p = s.oeffne(f"#/papier/{PAPIER}")
    p.locator("#h-pk").scroll_into_view_if_needed()
    knopf = p.locator("button.pa-kauf").first
    nummer = knopf.get_attribute("data-k")
    knopf.click()
    p.locator("#kaufAuszug .ka-bild").get_by_role("link", name=VERGLEICH).click()
    expect(p.locator("#chBild")).to_be_visible()
    s.ruhig()
    assert "li=kauf" in ziel(p) and f"hl={nummer}" in ziel(p)
    assert sorted(angehakt(p)) == sorted(["*", nummer]) == sorted(p.evaluate(LINIEN))
    s.sauber()


def test_von_papiere_mit_derselben_auswahl(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=land")
    p.get_by_role("link", name=VERGLEICH).click()
    expect(p.locator("#chBild")).to_be_visible()
    assert "li=land" in ziel(p) and p.locator("#chLinien").input_value() == "land"
    p = s.oeffne("#/kaeufe?g=jahr&f=land:USA")                                    # „je Jahr“ gibt es als Linie nicht
    p.get_by_role("link", name=VERGLEICH).click()
    expect(p.locator("#chBild")).to_be_visible()
    assert "li=" not in ziel(p) and "f=land:USA" in ziel(p)
    expect(p.locator("#seite .chip")).to_have_count(1)
    s.sauber()


def test_von_der_uebersicht(seite):
    s = seite()
    for kennung, text in (("#zumVerlauf", "Verlauf ansehen"), ("#zuJahren", "Jahr für Jahr")):
        p = s.oeffne("#/uebersicht")
        verweis = p.locator(kennung)
        expect(verweis).to_have_text(text)
        verweis.click()
        expect(p.locator("#seite h1")).to_have_text("Charts")
        assert ziel(p) == "#/charts"
    s.sauber()


def test_jahre_in_der_erklaerung_nur_wo_die_charts_sie_nicht_zeigen(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#n-rendite .erkl-jahre")).to_have_count(0)
    s.oeffne("#/uebersicht?f=land:USA")                                           # die Charts kennen keinen Filter nach Land
    assert p.locator("#n-rendite .erkl-jahre tr").count() > 0
    s.sauber()


def test_am_handy_kein_verweis(seite):
    s = seite(390)
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#zumVerlauf, #zuJahren")).to_have_count(0)
    assert p.locator("#n-rendite .erkl-jahre tr").count() > 0                     # die Jahre stehen am Handy weiter hier
    for adresse in ("#/kaeufe", f"#/papier/{PAPIER}"):
        s.oeffne(adresse)
        expect(p.get_by_role("link", name=VERGLEICH)).to_have_count(0)
    p.locator("#h-pk button").click() if p.locator("#h-pk button[aria-expanded=false]").count() else None
    p.locator("button.pa-kauf").first.click()
    expect(p.locator("#kaufAuszug")).to_be_visible()
    s.ruhig()
    expect(p.locator('#seite a[href^="#/charts"]')).to_have_count(0)
    s.sauber()


def test_kein_verweis_wo_es_keine_linie_gibt(seite):
    """Ohne Kurs, ganz in ein anderes Depot übertragen oder mit Kaufpreis null hat der Vergleich keine Linie: Dann führt auch nichts dorthin."""
    s = seite()

    def kein_kurs(j):
        j["kurse"][PAPIER] = [None] * len(j["tage"])
        j["kursstand"].pop(PAPIER, None)

    def uebertragen(j):
        for t in j["tranchen"]:
            if t["isin"] == PAPIER:
                t.update(rest=0, abgaenge=[{"buchung_id": 99001, "datum": "2026-12-01", "zeit": None, "art": "auslieferung", "stueck": t["stueck"], "stueck_orig": t["stueck"], "brutto": 100, "netto": 100,
                                            "stueckzinsen": 0, "gebuehren": 0, "steuern": 0, "uebertrag": 99001, "ohne_beleg": False, "beleg": None, "korrigiert": []}])

    def ohne_preis(j):
        for t in j["tranchen"]:
            if t["isin"] == PAPIER:
                t.update(einstand=0, gebuehren=0)
    for aendern, da in ((lambda j: None, 1), (kein_kurs, 0), (uebertragen, 0), (ohne_preis, 0)):
        s.page.unroute(re.compile(r".*/api/depot$"))
        geaendert(s, aendern)
        p = s.oeffne(f"#/papier/{PAPIER}")
        expect(p.locator("#imVergleich")).to_have_count(da)
        p.locator("button.pa-kauf").first.click()
        expect(p.locator("#kaufAuszug .ka-bild")).to_be_visible()
        expect(p.locator("#kaufAuszug").get_by_role("link", name=VERGLEICH)).to_have_count(da)
    s.sauber()

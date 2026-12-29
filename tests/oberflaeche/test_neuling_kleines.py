"""Kleine Dinge, über die ein Neuling stolpert: gleiche Namen für gleiche Zahlen, keine leeren Angaben, wo man rechnen kann,
und leere Seiten, die sagen, was als Nächstes kommt."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite

BREITEN = pytest.mark.parametrize("breite", [1440, 390])


def _leer(s):
    """Der Server hat noch keinen Kauf."""
    def ohne(route):
        d = route.fetch().json()
        d["tranchen"] = []
        route.fulfill(json=d)
    s.page.route("**/api/depot", ohne)


@BREITEN
def test_rendite_im_jahr_heisst_ueberall_gleich(seite, breite):
    s = seite(breite)
    d = s.ersatz.echt("/api/depot")
    isin = next(t["isin"] for t in d["tranchen"] if t["rest"] > 0 and not t["einstand_offen"])
    p = s.oeffne("#/papier/" + isin)
    expect(p.locator("#standHeute .pa-notiz")).to_contain_text(re.compile("% im Jahr|Rendite im Jahr"))
    expect(p.locator("section[aria-labelledby=h-pk] th", has_text="Rendite im Jahr")).to_have_count(1)
    if breite > 500:
        p = s.oeffne("#/kaeufe?g=kauf")
        expect(p.locator("table.t th button", has_text=re.compile("^Rendite im Jahr"))).to_have_count(1)
        expect(p.locator("table.t tbody [data-sp=gewinn] .sub").first).to_contain_text("%")       # Rendite gesamt unter dem Gewinn
    else:
        p = s.oeffne("#/kaeufe?g=kauf")
        expect(p.get_by_label("Sortieren").locator("option", has_text="Rendite im Jahr")).to_have_count(1)
    s.sauber()


@BREITEN
def test_kaufkurs_wird_errechnet_wenn_er_nicht_auf_dem_beleg_steht(seite, breite):
    s = seite(breite)

    def ohne_kurs(route):
        d = route.fetch().json()
        t = next(t for t in d["tranchen"] if str(t["id"]) == "10")
        t.update(kurs=None, kurs_waehrung=None, einstand=1010.0, gebuehren=10.0, stueck_orig=8)
        route.fulfill(json=d)
    s.page.route("**/api/depot", ohne_kurs)
    p = s.oeffne("#/kaeufe?k=10")
    p.locator("#kaufAuszug summary", has_text="Weitere Angaben").click()
    zeile = p.locator("#kaufAuszug .ka-angaben dl > div", has_text="Kaufkurs")
    expect(zeile.locator("dd")).to_have_text("125,00 €")
    expect(zeile.locator("dt")).to_contain_text("errechnet")
    s.sauber()


@BREITEN
def test_auf_der_seite_des_papiers_steht_je_kauf_die_stueckzahl(seite, breite):
    s = seite(breite)
    d = s.ersatz.echt("/api/depot")
    ganz = next(t for t in d["tranchen"] if not t["einstand_offen"] and t["rest"] == t["stueck"])
    name = d["papiere"][ganz["isin"]]["name"]
    p = s.oeffne("#/papier/" + ganz["isin"])
    kaeufe = p.locator("section[aria-labelledby=h-pk]")
    zeile = kaeufe.locator("tr", has=p.locator(f"[data-k='{ganz['id']}']"))
    expect(zeile).to_contain_text("Stück")
    expect(zeile).to_contain_text("im Bestand")
    expect(kaeufe).not_to_contain_text(name)
    s.sauber()


@BREITEN
def test_ertraege_ohne_null_zeilen_und_ohne_zerrissenes_datum(seite, breite):
    s = seite(breite)
    d = s.ersatz.echt("/api/depot")
    mit = next(t for t in d["tranchen"] if t["ertraege"] and not t["einstand_offen"])
    ohne = next(t for t in d["tranchen"] if not t["einstand_offen"] and not t["erloes_offen"]
                and not any(x["isin"] == t["isin"] and x["ertraege"] for x in d["tranchen"]))

    def null(route):
        neu = route.fetch().json()
        t = next(x for x in neu["tranchen"] if x["id"] == ohne["id"])
        t["ertraege"] = [{**mit["ertraege"][0], "buchung_id": 99999, "datum": neu["stand"], "typ": "thesaurierung", "brutto": 0, "netto": 0}]
        route.fulfill(json=neu)
    s.page.route("**/api/depot", null)
    p = s.oeffne("#/ertraege")
    if breite == 390:
        s.aufklappen("#h-ertr-papier .k-knopf")
    je = p.locator("section", has=p.locator("h2", has_text="Je Papier"))
    expect(je.locator(".balken a").first).to_be_visible()
    expect(je).not_to_contain_text(d["papiere"][ohne["isin"]]["name"])
    hoehen = p.locator("#ertrZuletzt tbody tr").evaluate_all(
        """zs => zs.map(z => { const t = [...z.querySelectorAll('.dv-tag,.dv-papier .nur-schmal')].find(n => n.getClientRects().length).firstChild, r = document.createRange(); r.selectNodeContents(t); return r.getClientRects().length; })""")
    assert hoehen and set(hoehen) == {1}                                     # das Datum steht in einer Zeile
    s.sauber()


@BREITEN
def test_leere_seiten_sagen_was_hier_stehen_wird(seite, breite):
    s = seite(breite)
    _leer(s)
    p = s.oeffne("#/ertraege")
    expect(p.locator("#seite .leere-ansicht h2")).to_have_text("Noch keine Dividenden oder Zinsen")
    p = s.oeffne("#/uebersicht")
    start = p.locator("#seite .le-seite")
    expect(start).to_contain_text("Abrechnungen, Dividenden, Kontoauszüge und Depotauszüge der Deutschen Bank")
    expect(start).to_contain_text("Andere Bank?")
    expect(start).to_contain_text("Auf dem Server, auf dem dein Lotwise läuft.")
    s.sauber()


@BREITEN
def test_alle_belege_nennt_das_datum_des_belegs(seite, breite):
    s = seite(breite)

    def alt(route):
        d = route.fetch().json()
        for x in d["dokumente"]:
            x.update(eingang="2026-12-01T10:00:00Z", belegdatum="2021-02-03")
        route.fulfill(json=d)
    s.page.route(re.compile(r"/api/dokumente(\?|$)"), alt)
    p = s.oeffne("#/belege?t=alle")
    tag = p.locator("#seite tbody tr td:nth-child(2)").first
    expect(tag).to_contain_text("03.02.2021")
    expect(tag).not_to_contain_text("01.12.2026")
    s.sauber()

"""Anordnung, gemessen: Fenster „Sichere Vorschläge“, Felder der Vorschläge in den Fragen, Kopf eines aufgeklappten Kaufs. Kein Element
liegt über einem anderen, jede Beschriftung steht direkt über ihrem Feld. Nur erfundene Daten."""
import pytest
from playwright.sync_api import expect

from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_sichere_vorschlaege import _fenster, _szenario
from tests.oberflaeche.test_zwei_depots_echt import _frage, _laden, _vorschlag, zwei  # noqa: F401

pytestmark = pytest.mark.frist(600)


def _handy(browser, s):
    h = Seite(browser, s.basis, breite=390)
    h.env = s.env
    return h


def test_sichere_vorschlaege_je_zeile_haken_text_depot(zwei, browser):  # noqa: F811
    _szenario(zwei)
    for s in (zwei, _handy(browser, zwei)):
        page, dlg = _fenster(s)
        zeilen = dlg.locator(".sicher-zeilen li")
        for i in range(zeilen.count()):
            m = zeilen.nth(i).evaluate("""li => { const r = e => e.getBoundingClientRect(), h = r(li.querySelector('input')), g = document.createRange(); g.selectNodeContents(li.querySelector('label span')); const t = g.getClientRects()[0];
                return {marke: getComputedStyle(li).listStyleType, links: h.left - r(li).left, luecke: t.left - h.right, oben: Math.abs((h.top + h.bottom) / 2 - (t.top + t.bottom) / 2)} }""")
            assert m["marke"] == "none" and 0 <= m["links"] < 24 and 0 < m["luecke"] < 24 and m["oben"] < 8, (s.breite, i, m)
        # der Vorschlag nennt sein Depot, sonst wirken Zeilen zweier Depots doppelt
        expect(zeilen.filter(has_text="Gebühr")).to_contain_text("Zweitdepot")
        s.sauber()
        if s is not zwei:
            s.foto("sichere-vorschlaege", ganz=False)
            s.schliessen()


def _felder_messen(page):
    """Je Feld eines Vorschlags: Abstand Beschriftung → Feld (senkrecht) und ob beide links bündig stehen."""
    return page.locator(".vorschlaege .vorschlag .zwei").evaluate_all("""zs => zs.flatMap(z => [...z.querySelectorAll('input, select')].map(f => {
        const l = f.closest('label') || z.querySelector(`label[for="${f.id}"]`), s = l.querySelector('span') || l;
        const a = s.getBoundingClientRect(), b = f.getBoundingClientRect();
        const text = document.createRange(); text.selectNodeContents(s); const t = text.getBoundingClientRect();
        return {name: f.name, abstand: b.top - t.bottom, links: Math.abs(t.left - b.left), breite: b.width}; }))""")


def test_vorschlaege_beschriftung_ueber_dem_feld(zwei, browser):  # noqa: F811
    _laden(zwei, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni(), Z.auszug_juli(Z.KAPITAL), Z.bericht_september())
    p = _frage(zwei, art="eingang_ohne_beleg", isin="ZZ00MOEN0006")
    for s in (zwei, _handy(browser, zwei)):
        page = _vorschlag(s, p)
        s.foto("vorschlaege", ganz=False)
        masse = _felder_messen(page)
        assert len(masse) >= 6
        for m in masse:
            assert 0 <= m["abstand"] <= 14 and m["links"] <= 2 and m["breite"] >= 100, (s.breite, m)
        text = page.locator("#pfall").inner_text()
        assert "gegen_isin" not in text and "weißt du ihn" not in text
        assert "Wähl die Aktie, von der die neuen Stücke stammen." in text and "Kaufpreis" in text, text
        s.sauber()
        if s is not zwei:
            s.schliessen()
    # Frage über mehrere Stichtage: „Betrifft …“ steht einmal da
    _laden(zwei, Z.bericht("30.11.2026", [(Z.KRAN, "40", "3,00000", "120,00"), (Z.LIND, "15", "20,00000", "300,00"), (Z.MOEN, "30", "20,00000", "600,00")]))
    page = _vorschlag(zwei, _frage(zwei, art="bestand_abweichung", isin="ZZ00KRAN0005"))
    page.locator("#einzelheiten > summary").click()
    assert page.locator("#pfall").inner_text().count("Betrifft") == 1, page.locator("#pfall").inner_text()
    # Split, dessen Tag nur der Stichtag ist: der Knopf sagt, was geschätzt ist
    expect(page.locator(".vorschlaege .vorschlag button").first).to_have_text("Split (aus 1 Stück werden 4) am 30.06.2026 (Tag geschätzt) eintragen")


def test_aufgeklappter_kauf_ohne_ueberdeckung(seite):
    """Zeile, Auszug und die Zeile danach liegen untereinander; am Handy verdeckt die Kopfleiste die Zeile nicht."""
    for breite in (1440, 390):
        s = seite(breite)
        kauf = s.ersatz.echt("/api/depot")["tranchen"][0]["id"]
        page = s.oeffne(f"#/kaeufe?k={kauf}")
        expect(page.locator("#kaufAuszug")).to_be_visible()
        expect(page.locator("tr.akt button")).to_be_focused()                     # erst dann ist die Seite an ihre Stelle gerollt
        m = page.locator("#kaufAuszug").evaluate("""a => { const o = e => e.getBoundingClientRect(), z = a.previousElementSibling, w = a.nextElementSibling, k = document.querySelector('.mobilkopf');
            return {davor: o(a).top - o(z).bottom, danach: w ? o(w).top - o(a).bottom : 0, leiste: o(z).top - (k && k.offsetHeight ? o(k).bottom : 0)}; }""")
        assert m["davor"] >= -1 and m["danach"] >= -1 and m["leiste"] >= 0, (breite, m)
        s.foto("kauf")

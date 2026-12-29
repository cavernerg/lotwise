"""Weg zum Beleg (ui/beleg.js): überall dasselbe Wort, immer die Datei in einem neuen Tab, und bei verborgenen Beträgen fragt
Lotwise an jeder Stelle vorher. Fehlt der Beleg, steht das gelbe Wort da und daneben „Beleg anhängen“."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.seiten import SEITEN

ANSICHT = pytest.mark.parametrize("breite,schema", [(1440, "light"), (390, "dark")])
STELLEN = {**SEITEN, "kauf-zahlungen": "#/papier/ZZ00WELT0001?k=1", "papier-kauf": "#/papier/ZZ00POLA0004?k=3"}
LINKS = "a[href^='/api/dokumente/'][href$='/datei']"
PFLICHT = {"kauf", "papier", "ertraege", "belege-alle"}                         # hier steht in den Musterdaten sicher ein Beleg
OFFEN = "() => document.querySelectorAll('#seite details').forEach(d => { d.open = true; })"
# Verweise, deren Wort nicht passt: in einer Spalte „Beleg“ heißt er am Handy „Beleg“, sonst „Beleg ansehen“ (in „Alle Belege“ trägt er den Dateinamen)
WORTE = """wo => [...document.querySelectorAll('#seite ' + wo)].filter(a => a.checkVisibility() && !a.closest('.fr-belege') && !a.closest('.pfall')).map(a => {
  const z = a.closest('td'), t = z && a.closest('table'), kopf = t && t.tHead && t.tHead.rows[0].cells[z.cellIndex], spalte = kopf && kopf.textContent.trim() === 'Beleg';
  return { text: a.textContent.trim(), soll: spalte && innerWidth <= 760 ? 'Beleg' : 'Beleg ansehen', ziel: a.target, rel: a.rel, name: a.getAttribute('aria-label') || '' }; })"""


@pytest.mark.frist(300)
@ANSICHT
def test_ueberall_dasselbe_wort_und_ein_neuer_tab(seite_konto, breite, schema):
    s = seite_konto(breite, schema)
    gesehen = {"Beleg": 0, "Beleg ansehen": 0}
    for name, adresse in STELLEN.items():
        p = s.oeffne(adresse)
        p.evaluate(OFFEN)
        for a in p.evaluate(WORTE, LINKS):
            assert a["text"] == a["soll"], (name, a)
            assert a["ziel"] == "_blank" and "noopener" in a["rel"], (name, a)
            assert re.match(rf"{a['text']}, .+, \d\d\.\d\d\.\d{{4}}$", a["name"]), (name, a)      # Papier und Tag für das Vorleseprogramm
            gesehen[a["text"]] += 1
    assert gesehen["Beleg ansehen"] and (gesehen["Beleg"] > 0) == (breite <= 760), gesehen
    s.sauber()


@pytest.mark.frist(300)
@pytest.mark.parametrize("breite", [1440, 390])
def test_verborgene_betraege_fragen_vor_jedem_beleg(seite_konto, breite):
    """An jeder Stelle, mit Maus, Taste und mittlerer Maustaste: erst die Frage, dann die Datei. Abgelehnt, wird nichts geladen."""
    s = seite_konto(breite)
    p = s.oeffne()
    p.locator("#verbergenBtn:visible, #verbergenBtn2:visible").first.click()
    geladen, stellen = [], set()
    s.ctx.on("request", lambda r: geladen.append(r.url) if r.url.endswith("/datei") else None)
    frage = p.locator("#nachfrage[open]")
    for name, adresse in STELLEN.items():
        p = s.oeffne(adresse)
        p.locator(".k-knopf[aria-expanded=false]").evaluate_all("l => l.forEach(k => k.click())")      # am Handy zugeklappte Kacheln
        if name in PFLICHT:
            p.locator(f"#seite {LINKS}:visible").first.wait_for()
        p.evaluate(OFFEN)
        for a in p.locator(f"#seite {LINKS}:visible").all()[:3]:
            for bedienen in (lambda: a.click(), lambda: a.press("Enter"), lambda: a.click(button="middle")):
                bedienen()
                frage.wait_for()
                frage.get_by_role("button", name="Abbrechen").click()
                frage.wait_for(state="detached")
            stellen.add(name)
    assert geladen == []
    assert PFLICHT <= stellen, stellen


def test_fehlender_beleg_mit_dem_weg_daneben(seite):
    """Dividenden, Verkäufe und Kauf: gelbes Wort, daneben „Beleg anhängen“; der Knopf öffnet gleich die Dateiauswahl."""
    s = seite()
    gesehen = 0
    for adresse in ("#/ertraege", "#/papier/ZZ00WELT0001", "#/kaeufe?f=beleg:ohne&g=kauf"):
        p = s.oeffne(adresse)
        if "kaeufe" in adresse:
            p.locator("#seite tbody a[data-k], #seite tbody button[data-k]").first.click()
            p.locator("#kaufAuszug").wait_for()
        for m in p.locator("#seite td.dv-beleg mark, #seite td.nb mark, #kaufAuszug mark", has_text="Beleg fehlt").all():
            gesehen += 1
            expect(m.locator("xpath=ancestor::*[self::td or self::li or self::th][1]").get_by_role("button", name="Beleg anhängen")).to_have_count(1)
    assert gesehen
    k = p.get_by_role("button", name="Beleg anhängen").first
    k.focus()
    with p.expect_file_chooser():
        p.keyboard.press("Enter")
    s.sauber()


def test_bankkonto_zeigt_die_stelle_im_auszug(seite_konto):
    s = seite_konto()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    k = p.locator(".ums-beleg").first
    expect(k).to_have_text("Stelle im Auszug")
    k.focus()
    p.keyboard.press("Enter")
    expect(p.locator("#formular[open] h2")).to_have_text("Stelle im Auszug")
    s.sauber()

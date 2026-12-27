"""„Beträge verbergen“ ohne Lücken: vorbelegte Felder sind unleserlich, Vorschaubilder fehlen, das Auge ist durchgestrichen, und
vor jeder Datei mit echten Beträgen (Export, CSV, Original) wird gefragt. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.test_ablaeufe import hochladen
from tests.oberflaeche.fenster import EINGABEN
from tests.oberflaeche.test_ablegen import _fragen
from tests.oberflaeche.test_verbergen import _pruefen
from tests.oberflaeche.test_zwei_depots_echt import _frage, _laden, _vorschlag, zwei  # noqa: F401

pytestmark = pytest.mark.frist(600)
FRAGE = "Beträge sind verborgen, die Datei zeigt sie trotzdem."

# Felder mit Betrag oder Stückzahl, deren Wert man lesen kann
LESBAR = """() => [...document.querySelectorAll('input:not([type=hidden])')].filter(i => i.offsetParent && /^(stueck|netto|gesamt|gebuehren|steuern|brutto|einstand|stueckzinsen)$/.test(i.name)
  && i.value && getComputedStyle(i).webkitTextSecurity === 'none').map(i => i.name + '=' + i.value)"""


def _nachfrage(page, klick, ereignis):
    """Klick fragt erst; „Abbrechen“ öffnet nichts, „Datei öffnen“ öffnet genau einmal."""
    dlg = page.locator("#nachfrage")
    klick()
    expect(dlg).to_contain_text(FRAGE)
    dlg.locator("button", has_text="Abbrechen").click()
    expect(dlg).to_be_hidden()
    klick()
    with ereignis() as e:
        dlg.locator("button", has_text="Datei öffnen").click()
    expect(dlg).to_be_hidden()
    return e.value


def test_vorbelegte_felder_sind_unleserlich(zwei):  # noqa: F811
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni(), Z.auszug_juli(Z.KAPITAL), Z.bericht_september())
    page = _vorschlag(s, _frage(s, art="eingang_ohne_beleg", isin="ZZ00MOEN0006"))
    assert page.evaluate(LESBAR)                                       # sichtbar: lesbar
    page.locator("#verbergenBtn").click()
    page.locator(".vorschlaege .vorschlag").first.wait_for()
    s.ruhig()
    for d in page.locator("#pfall details").all():
        d.evaluate("d => { d.open = true; }")
    assert page.evaluate(LESBAR) == []
    s.foto("verborgen-vorschlaege", ganz=False)
    # wer selbst tippt, sieht seine Eingabe; der alte Wert wird dabei ersetzt, nicht aufgedeckt
    feld = page.locator(".vorschlaege input[name=stueck]").first
    feld.click()
    page.keyboard.type("7")
    expect(feld).to_have_value("7")
    # Kauf bearbeiten: alle Felder mit den gebuchten Werten
    kauf = next(t for t in s.ersatz.echt("/api/depot")["tranchen"] if t["isin"] == "ZZ00KRAN0005")["id"]
    page = s.oeffne(f"#/kaeufe?k={kauf}")
    _pruefen(page, "Kauf")
    s.sauber()


def test_auge_ist_durchgestrichen(seite):
    for breite, knopf in ((1440, "#verbergenBtn"), (390, "#verbergenBtn2")):
        s = seite(breite)
        page = s.oeffne("#/uebersicht")
        vorher = page.locator(knopf + " use").get_attribute("href")
        page.locator(knopf).click()
        s.ruhig()
        nachher = page.locator(knopf + " use").get_attribute("href")
        assert nachher != vorher and page.locator("symbol" + nachher).count() == 1


def test_vor_dateien_mit_betraegen_wird_gefragt(seite):
    s = seite()
    hochladen(s, datei("Rundschreiben.pdf", b"%PDF-1.4\n%%EOF\n"))
    page = s.oeffne("#/kaeufe?g=kauf")
    page.keyboard.press("v")
    csv = page.get_by_role("button", name="Als CSV laden")
    d = _nachfrage(page, csv.click, page.expect_download)
    assert d.suggested_filename.startswith("lotwise-kaeufe-")
    page = s.oeffne("#/einstellungen/daten")
    export = page.locator("a[href='/api/export/lotwise.csv']").first
    d = _nachfrage(page, export.click, page.expect_download)
    assert d.suggested_filename == "lotwise.csv"
    vorlage = page.locator("a[href*='vorlage.csv']").first              # leere Vorlage: keine Beträge, keine Frage
    with page.expect_download():
        vorlage.click()
    page = s.oeffne("#/belege?t=alle")
    link = page.locator("a[href$='/datei']").first
    geoeffnet = []
    page.context.on("page", lambda p: geoeffnet.append(p))
    link.click(button="middle")                                        # auch mit der mittleren Taste
    expect(page.locator("#nachfrage")).to_contain_text(FRAGE)
    page.keyboard.press("Escape")
    assert geoeffnet == []
    link.click()
    with page.expect_event("popup") as neu:
        page.locator("#nachfrage button", has_text="Datei öffnen").click()
    assert "/datei" in neu.value.url or neu.value.url in ("about:blank", ":")
    neu.value.close()
    page = s.oeffne("#/kaeufe?g=kauf")                                         # Beträge sichtbar: keine Frage
    page.keyboard.press("v")
    with page.expect_download():
        page.get_by_role("button", name="Als CSV laden").click()
    expect(page.locator("#nachfrage")).to_be_hidden()


def test_vorschaubild_beim_ablegen_verborgen(zwei):  # noqa: F811
    s = zwei
    _fragen(s.env, 2)
    page = s.oeffne("#/belege?pa=dateien")
    page.keyboard.press("v")
    page.locator("#seite button", has_text="Dateien ansehen").first.click()
    page.locator("#formular button", has_text="Hier zeigen").first.click()
    expect(page.locator("#formular .vorschau-z:visible")).to_contain_text("Beträge")
    expect(page.locator("#formular img")).to_have_count(0)


@pytest.mark.parametrize("breite", [1440, 320])
def test_ein_verborgenes_feld_laesst_sich_einzeln_zeigen(seite, breite):
    """„Beträge verbergen“ gilt auch in der Maske; wer einen Wert ändern will, deckt genau dieses Feld auf, und die anderen bleiben zu."""
    s = seite(breite)
    s.oeffne("#/kaeufe").locator("#verbergenBtn:visible, #verbergenBtn2:visible").first.click()
    next(e for e in EINGABEN if e.kennung == "kauf_aendern").oeffnen(s)
    p = s.page
    dlg = p.locator("#formular[open]")
    stueck = dlg.locator("[name=stueck]")
    expect(stueck).to_have_class(re.compile("geheim"))
    zu = dlg.locator("input.geheim").count()
    assert zu > 1 and dlg.get_by_role("button", name="Betrag zeigen").count()
    dlg.get_by_role("button", name="Stückzahl zeigen").click()
    expect(stueck).not_to_have_class(re.compile("geheim"))
    expect(stueck).to_be_focused()
    expect(dlg.get_by_role("button", name="Stückzahl zeigen")).to_have_count(0)
    expect(dlg.locator("input.geheim")).to_have_count(zu - 1)
    assert p.evaluate("document.documentElement.scrollWidth") <= breite
    s.sauber()

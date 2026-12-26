"""Einheitliche Wörter und Sätze: Fehler am Feld und einmal gezählt am Knopf, ein Wort je Sache, Zustände der Belege, Namen im Verlauf
der KI-Programme. Nur Musterdaten."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.fenster import EINGABEN, KONTEN, MCP, lage

pytestmark = pytest.mark.frist(600)
TEXTE = (Path(__file__).parents[2] / "oberflaeche/js/texte.js").read_text(encoding="utf-8")


def _oeffne(s, kennung):
    next(e for e in EINGABEN if e.kennung == kennung).oeffnen(s)
    dlg = s.page.locator("#formular[open]")
    dlg.locator("button.haupt").wait_for()
    return dlg


def test_fehler_stehen_am_feld_und_unten_nur_ihre_zahl(browser, tmp_path):
    with lage("seite", browser, tmp_path) as s:
        dlg = _oeffne(s, "passwort")
        dlg.locator("button.haupt").click()
        expect(dlg.locator("#esFehlt")).to_have_text("3 Angaben fehlen noch.")
        dlg.locator("input[name=alt]").fill("x")
        expect(dlg.locator("#esFehlt")).to_have_text("2 Angaben fehlen noch.")
        s.sauber()


def test_papiere_ergaenzen_verlangt_name_oder_land(browser, tmp_path):
    with lage("seite", browser, tmp_path) as s:
        dlg = _oeffne(s, "papiere_ergaenzen")
        dlg.locator("button.haupt").click()
        expect(dlg).to_contain_text("Trag mindestens einen Namen oder ein Land ein.")
        expect(dlg).not_to_contain_text("Es fehlt noch")
        s.sauber()


def test_keine_wechselnden_worte():
    ohne_kommentar = "\n".join(re.sub(r"(^|\s)//.*$", "", z) for z in TEXTE.split("\n"))
    for wort in ("eglassen'", "eglassen …", "≈", "Zurückbekommen", "Stand der Zahlen", "Wartet von selbst", "Bitte das ", "Bitte den ", "Bitte die ", "Bitte einen "):
        assert wort not in ohne_kommentar, wort
    assert not re.search(r"Fassung (\$\{v\}|von Lotwise|und Lizenz)", ohne_kommentar)


def test_betrag_mit_tausenderpunkt_und_verborgen_kurz(browser, tmp_path):
    with lage("bank", browser, tmp_path) as s:
        r = s.ersatz.echt("/api/kontobuchungen", {"buchung": {"art": "einzahlung", "datum": "2026-02-03", "betrag": 1200, "konto_neu": {"name": "Tagesgeld", "waehrung": "EUR"}}, "trotzdem": True})
        p = s.oeffne(KONTEN)
        aendern = p.locator("#kbTafel tbody tr", has_text="1.200,00").get_by_role("button", name=re.compile("^Ändern"))
        aendern.click()
        feld = p.locator("#formular input[name=betrag]")
        expect(feld).to_have_value("1.200,00")
        feld.fill("1.200,50")
        p.locator("#formular button.haupt").click()
        p.locator("#toast", has_text="Änderung gespeichert").wait_for()
        assert s.ctx.request.get(f"{s.basis}/api/kontobuchungen/{r['buchung']['id']}").json()["buchung"]["betrag"] == 1200.5
        # Der zugeklappte Verlauf klebt nicht am Rand
        p.locator("#kbTafel tbody tr", has_text="1.200,50").get_by_role("button", name=re.compile("^Ändern")).click()
        p.locator("#kbVerlauf").wait_for()
        verlauf, dlg = p.locator("#kbVerlauf").bounding_box(), p.locator("#formular").bounding_box()
        assert dlg["y"] + dlg["height"] - verlauf["y"] - verlauf["height"] >= 16
        s.sauber()


def test_wieder_mitzaehlen_nennt_die_folge(browser, tmp_path):
    e = next(e for e in EINGABEN if e.kennung == "einzahlung_wieder")
    with lage(e.lage, browser, tmp_path) as s:
        e.oeffnen(s)
        expect(s.page.locator("#formular")).to_contain_text("Die Einzahlung zählt danach wieder im Gewinn.")
        s.sauber()


def test_bankkonto_ohne_namen_bekommt_einen(browser, tmp_path):
    with lage("bank", browser, tmp_path) as s:
        p = s.oeffne(KONTEN)
        p.locator("#bankkontenTab tbody tr", has_text="…05").get_by_role("button", name=re.compile("Namen geben")).click()
        expect(p.locator("#formular h2")).to_have_text("Bankkonto einen Namen geben")
        s.sauber()


def test_kaeufe_ankreuzen_nennt_den_zweck(browser, tmp_path):
    with lage("seite", browser, tmp_path) as s:
        p = s.oeffne("#/kaeufe?g=kauf")
        expect(p.locator("#ankreuzen")).to_have_text("Käufe ankreuzen, um sie zusammen anzusehen.")
        p.locator(".wp-tabelle tbody input[type=checkbox]").first.check()
        expect(p.locator("#ankreuzen")).to_have_count(0)
        s.sauber()


def test_namen_der_linien_stehen_neben_dem_bild(browser, tmp_path):
    with lage("seite", browser, tmp_path, 390) as s:
        p = s.oeffne("#/kaeufe?k=10")
        namen = p.locator("svg text.ende")
        namen.first.wait_for()
        for n in namen.all():                      # rechts von jeder Linie
            assert n.evaluate("n => n.getBBox().x >= Math.max(...[...n.ownerSVGElement.querySelectorAll('path[class^=ln-]')].map(l => l.getBBox().x + l.getBBox().width))")
            assert n.evaluate("n => n.getBBox().x + n.getBBox().width <= n.ownerSVGElement.viewBox.baseVal.width")
        s.sauber()


def test_kein_abstand_vor_dem_punkt(browser, tmp_path):
    with lage("seite", browser, tmp_path) as s:
        p = s.oeffne("#/")
        assert p.locator(".re-satz mark").first.inner_text().endswith(".")
        s.sauber()


def test_zustaende_der_belege_und_reiter_der_erledigten(browser, tmp_path):
    with lage("frage:doppelt_verdacht", browser, tmp_path) as s:
        p = s.oeffne("#/belege?t=alle")
        p.locator("table.fr-belege tbody tr").first.wait_for()
        zustaende = {re.sub(r"\s+", " ", t).strip() for t in p.locator("table.fr-belege tbody td:nth-child(4)").all_inner_texts()}
        assert zustaende <= {"eingetragen", "ohne Buchung", "Frage offen", "nicht gelesen", "noch nicht gelesen"}, zustaende
        assert all(re.search(r"\d\d\.\d\d\.\d{4}", t) for t in p.locator("table.fr-belege tbody td:nth-child(2)").all_inner_texts())
        s.oeffne("#/belege?t=erledigt")
        expect(p.locator("#seite nav.reiter [aria-current=page]")).to_contain_text("Offene Fragen")
        s.sauber()


def test_verlauf_der_ki_programme_nennt_datei_und_frage(browser, tmp_path):
    with lage("ki", browser, tmp_path) as s:
        p = s.oeffne(MCP)
        expect(p.locator("#kiSchluessel").get_by_role("button", name=re.compile("^Widerrufen …")).first).to_be_visible()
        s.sauber()

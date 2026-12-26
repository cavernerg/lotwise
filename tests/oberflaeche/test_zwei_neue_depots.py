"""Zwei unbekannte Depots beim ersten Hochladen: die vorbelegten Namen unterscheiden sich, auch in der Auswahl der Konten."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.muster import pdf as M
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.belege_muster import datei, ohne_depot_und_ohne_automatik
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.sichtbar import abgeschnitten
from tests.test_lesen_konto import ERTRAG, KAUF, auszug

pytestmark = pytest.mark.frist(600)


def test_neue_depots_heissen_verschieden(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    ohne_depot_und_ohne_automatik(ms.datenbank(env))
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        p = s.oeffne("#/belege")
        p.set_input_files("#datei", files=[datei("Kauf.pdf", M.pdf(M.abrechnung())), datei("Kauf zwei.pdf", Z.kauf_kranich()), datei("Kontoauszug.pdf", M.pdf(auszug(KAUF, ERTRAG)))])
        expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
        s.ruhig(timeout=300000)
        s.oeffne("#/belege")
        p.locator("#naechsterSchritt").click()
        expect(p.locator("#formular .zuo-zeile")).to_have_count(3)
        namen = p.locator("#formular .zuo-zeile:not(.konto) input").evaluate_all("is => is.map(i => i.value)")
        assert sorted(namen) == ["Depot …01", "Depot …02"], namen
        wahl = p.locator("#formular .zuo-zeile.konto option").all_inner_texts()
        assert len(wahl) == len(set(wahl)) and any(w.endswith("Depot …02") for w in wahl) and not any("Depot Depot" in w for w in wahl), wahl
        assert abgeschnitten(p) == []
        s.foto("zwei-neue-depots", ganz=False)
        p.keyboard.press("Escape")
        p.locator(".pbereich[data-bereich=zuordnung] ul.pliste:not(.pgruppen) a").first.click()
        expect(p.locator("#pfall input[name=name]")).to_have_value(re.compile("^Depot …0[12]$"))       # auch in der einzelnen Frage
        s.sauber()
        s.schliessen()

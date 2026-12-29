"""Was ein Kauf gekostet hat, heißt überall „Kaufpreis“: auf jeder Seite, am Kauf, in der Prüffrage und im Fenster dazu."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.neuling import SEITEN, funde

WURZEL = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("breite", [1440, 390])
def test_keine_seite_spricht_vom_einstand(seite, breite):
    s = seite(breite)
    for adresse in SEITEN:
        p = s.oeffne(adresse)
        assert funde(p, "Einstand", "Einstände") == [], adresse
    s.sauber()


def test_uebersicht_sagt_bei_wie_vielen_kaeufen_der_kaufpreis_geschaetzt_ist_oder_fehlt(seite):
    s = seite()
    p = s.oeffne()
    expect(p.locator("#zahlenHinweise")).to_contain_text("Bei 3 Käufen ist der Kaufpreis geschätzt")
    expect(p.locator("#ohneKaufpreis")).to_contain_text(re.compile("Kaufpreis fehlt.*50 Stück "))


def test_kein_text_der_oberflaeche_nennt_den_einstand():
    zeilen = (WURZEL / "oberflaeche/js/texte.js").read_text(encoding="utf-8").splitlines()
    assert [z.strip()[:120] for z in zeilen if not z.strip().startswith("//") and re.search(r"\b(Einstand|Einstände)\b", z)] == []

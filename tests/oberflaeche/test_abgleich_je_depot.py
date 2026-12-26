"""Abgleich mit zwei Depots, deren Auszüge denselben Stichtag tragen: jeder Auszug ist Stichtag plus Depot. Auswahl, Adresse,
Kopf und Tabelle zeigen genau einen Auszug. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.test_zwei_depots_echt import _laden, zwei  # noqa: F401

TAG = "30.09.2026"
pytestmark = pytest.mark.frist(600)


def _zahl(text):
    return float(re.sub(r"[^\d,-]", "", text).replace(",", "."))


def test_jeder_auszug_mit_eigenen_zahlen(zwei):  # noqa: F811
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht(TAG, [(Z.KRAN, "10", "12,00000", "120,00"), (Z.LIND, "10", "20,00000", "200,00")]),
           Z.bericht(TAG, [(Z.KRAN, "50", "12,00000", "600,00"), (Z.MOEN, "40", "20,00000", "800,00")], depot="9999999 01"))
    assert len(s.ersatz.echt("/api/abgleich")["stichtage"]) == 2, s.ersatz.echt("/api/abgleich")
    page = s.oeffne("#/abgleich")
    liste = page.locator(".berichte a", has_text=TAG)
    expect(liste).to_have_count(2)
    namen = liste.all_inner_texts()
    assert sorted("Zweitdepot" in n for n in namen) == [False, True] and any("Eigenes Depot" in n for n in namen), namen
    summen, verglichen = {}, 0
    for name in ("Zweitdepot", "Eigenes Depot"):
        page.locator(".berichte a", has_text=TAG).filter(has_text=name).click()
        expect(page.locator("#h-abg")).to_contain_text(name)
        expect(page.locator('.berichte a[aria-current="true"]')).to_contain_text(name)
        expect(page.locator('.berichte a[aria-current="true"]')).to_have_count(1)
        s.aufklappen(".fr-kurse")
        kopf = page.locator(".fr-kurse .marktwerte").inner_text()
        bank = _zahl(re.search(r"Bank ([\d.,]+)", kopf).group(1).replace(".", ""))
        summen[name] = _zahl(page.locator(".t-kurse tfoot td").last.inner_text())
        assert summen[name] == pytest.approx(bank, abs=1), (name, kopf, summen[name])
        for z in page.locator(".t-kurse tbody tr").all():                        # Unterschied heißt überall Bank minus Lotwise
            b, l, u = z.locator("td").all_inner_texts()[:3]
            if "–" not in (b, l, u) and abs(_zahl(b) - _zahl(l)) > 0.05:
                assert ("−" in u) == (_zahl(b) < _zahl(l)), (b, l, u)
                verglichen += 1
        # die Adresse trägt den Auszug: neu geladen steht derselbe da
        page.reload()
        expect(page.locator("#h-abg")).to_contain_text(name)
    assert verglichen
    assert summen["Zweitdepot"] == pytest.approx(320, abs=1) and summen["Eigenes Depot"] == pytest.approx(1400, abs=1), summen
    s.sauber()

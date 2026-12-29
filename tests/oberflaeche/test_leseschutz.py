"""Fehlen dem Leser der PDFs auf dem Server Sperren, steht es für den Verwalter unter „Über Lotwise“, sonst nichts."""
import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise.lesen import sperren
from tests.oberflaeche.conftest import Seite


@pytest.mark.parametrize("breite", [1440, 390])
@pytest.mark.parametrize("stand,verwalter,text", [("fehlt", True, "ohne Abschottung"), ("teilweise", True, "weniger Schutz"), ("fehlt", False, None), ("voll", True, None)])
def test_fehlender_schutz_steht_beim_verwalter(browser, tmp_path, monkeypatch, breite, stand, verwalter, text):
    monkeypatch.setattr(sperren, "stand", lambda: stand)
    with ms.laufender_server(ms.umgebung(tmp_path, muster=True, entwicklung=verwalter)) as basis:
        s = Seite(browser, basis, breite, "light", **({} if verwalter else {"extra_http_headers": {"X-Test-Nutzer": "zweit"}}))
        try:
            p = s.oeffne("#/einstellungen/ueber")
            expect(p.get_by_role("heading", name="Version und Lizenz")).to_be_visible()
            if text:
                expect(p.locator("#leseschutz")).to_contain_text(text)
            else:
                expect(p.locator("#leseschutz")).to_have_count(0)
            s.sauber()
        finally:
            s.schliessen()

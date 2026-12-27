"""Speichern, bevor die Liste der Depots da ist: Das Formular wartet auf sie, statt ohne Depot zu senden und nach einem zu fragen, das
feststeht. Die Antwort auf GET /api/depots wird bis nach dem Klick zurückgehalten. Nur erfundene Daten."""
import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite, unterwegs
from tests.oberflaeche.test_zwei_depots import andere_angaben
from tests.oberflaeche.test_zwei_depots_echt import _frage, _laden, zwei  # noqa: F401  (Fixture)

LIND = "ZZ00LIND0009"


class Zurueckgehalten:
    def __init__(self, p):
        self.p, self.wartend, self.gesendet = p, [], []
        p.route("**/api/depots", self.wartend.append)
        p.on("request", lambda r: self.gesendet.append(r.post_data_json) if r.method == "POST" and "/api/" in r.url else None)

    def loslassen(self):
        unterwegs(self.p, self.wartend)
        assert self.gesendet == []                                         # ohne die Depots ist nichts abgeschickt
        self.p.unroute("**/api/depots")
        for r in self.wartend:
            r.continue_()


def _zur_frage(p, pid):
    """Ohne s.oeffne: das wartete auf alle Anfragen. Die Liste der Depots liegt sonst schon im Zwischenspeicher."""
    p.evaluate("async h => { (await import('/js/daten.js')).vergessen(); location.hash = h; }", f"#/belege?t=pruefen&p={pid}")


@pytest.fixture
def lage(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    Z.einrichten(env)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            yield env, s
        finally:
            s.schliessen()


def test_formular_im_fenster(lage):
    env, s = lage
    pid = Z.frage(env, "kapitalmassnahme", "konto", isin=LIND, text="Kapitaltransaktion laut Kontoauszug: wie vorgeschlagen buchen?",
                  daten={"depot": "zweit", "vorschlag": {"art": "gebuehr", "isin": LIND, "datum": "2026-10-05", "netto": -4.5}})
    p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
    andere_angaben(p)
    h = Zurueckgehalten(p)
    p.locator("#pfall button", has_text="Vorgang auswählen").click()
    p.locator("#formular[open] button[type=submit]").click()
    h.loslassen()
    p.locator("#toast", has_text="Erledigt").wait_for()
    assert [x["depot_id"] for x in Z.buchungen(env, art="gebuehr", datum="2026-10-05")] == ["zweit"]
    s.sauber()


def test_von_hand_eintragen(lage):
    env, s = lage
    pid = Z.frage(env, "eingang_ohne_beleg", isin=LIND, text="Bank hat mehr: Eingang ohne Beleg?", daten={"stichtag": "2026-09-30", "bank": 40, "app": 0})
    p = s.oeffne("#/einstellungen")
    h = Zurueckgehalten(p)
    _zur_frage(p, pid)
    andere_angaben(p)
    p.locator("#eobForm input[name=netto]").fill("1.000,00")
    p.locator("#eobForm button", has_text="Eingang eintragen").click()
    h.loslassen()
    expect(p.locator("#pfall .fehlerband")).to_contain_text("Wähl das Depot aus.")
    expect(p.locator("#eobForm select[name=depot]")).to_have_attribute("aria-invalid", "true")
    assert h.gesendet == []
    s.sauber()


def test_vorschlag_uebernehmen(zwei):  # noqa: F811
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.auszug_juli(Z.ERSTATTUNG))
    pid = _frage(s, art="eingang_ohne_beleg", unterart="ohne_depot")["id"]
    p = s.oeffne("#/einstellungen")
    h = Zurueckgehalten(p)
    _zur_frage(p, pid)
    p.locator(".vorschlaege .vorschlag button").first.click()
    h.loslassen()
    expect(p.locator("#pfall .fehlerband")).to_contain_text("Wähl das Depot aus.")
    assert h.gesendet == []
    s.sauber()

"""Frage „Recht im Bestand ohne Kapitalmaßnahme“: das Formular „Eingang eintragen“ bietet Aktien statt Dividende (Wahldividende)
an, vorgewählt, und der Tag darf vor dem ersten betroffenen Stichtag liegen (nicht zwischen den Stichtagen eingesperrt).
Nur erfundene Daten."""
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_zwei_depots import _server, andere_angaben


def test_recht_im_bestand_bietet_wahldividende_an(browser, tmp_path):
    env = _server(tmp_path)
    pid = Z.frage(env, "bestand_abweichung", isin="ZZ00LIND0009", text="Recht im Bestand ohne Kapitalmaßnahme.",
                  daten={"depot": "zweit", "stichtag": "2027-03-31", "ursache": "recht", "bank": 44, "app": 40,
                         "stichtage": ["2027-03-31"], "anzahl": 1, "von": "2027-03-31", "bis": "2027-03-31",
                         "vorschlag": {"art": "einlieferung", "stueck": 4, "datum": "2027-03-27"}})
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            andere_angaben(p)
            form = p.locator("#eobForm")
            art = form.locator("select[name=art]")
            expect(art).to_have_value("wahldividende")
            expect(art.locator("option[value=wahldividende]")).to_have_text("Aktien statt Dividende (Wahldividende)")
            datum = form.locator("input[name=datum]")
            assert datum.get_attribute("min") is None and datum.get_attribute("max") == "2027-03-31"
            datum.fill("2026-05-08")
            form.locator("input[name=netto]").fill("100,00")
            form.locator("button", has_text="Eingang eintragen").click()
            p.locator("#toast", has_text="Erledigt").wait_for()
            b = Z.buchungen(env, art="wahldividende", depot_id="zweit")
            assert [(x["depot_id"], x["datum"], x["stueck_e6"], x["netto_ct"]) for x in b] == [("zweit", "2026-05-08", 4_000_000, 10000)]
            s.sauber()
        finally:
            s.schliessen()


def test_ohne_recht_bleibt_die_auswahl_wie_bisher(browser, tmp_path):
    env = _server(tmp_path)
    pid = Z.frage(env, "eingang_ohne_beleg", isin="ZZ00LIND0009", text="Bank hat mehr: Eingang ohne Beleg?",
                  daten={"depot": "zweit", "stichtag": "2026-09-30", "ursache": "U3", "bank": 40, "app": 0})
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            andere_angaben(p)
            art = p.locator("#eobForm select[name=art]")
            expect(art).to_have_value("kauf")
            expect(art.locator("option[value=wahldividende]")).to_have_count(0)
            s.sauber()
        finally:
            s.schliessen()

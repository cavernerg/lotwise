"""Neu gelesener Kontoauszug (Muster tests.muster.derselbe_umsatz): derselbe Umsatz? Beide nebeneinander, Antwort an den echten Server."""
import json
import re

import muster_server as ms
from playwright.sync_api import expect
from lotwise import db
from tests.muster.derselbe_umsatz import einrichten
from tests.oberflaeche.conftest import Seite


def test_derselbe_umsatz_und_neu_gelesen(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    pfad = ms.datenbank(env)
    con = db.oeffnen(pfad)
    try:
        ids = einrichten(con, pfad.parent / "belege")
        con.commit()
    finally:
        con.close()
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne(f"#/belege?t=pruefen&p={ids['derselbe_umsatz'][0]}")
            fall = p.locator("#pfall")
            wahl = fall.locator("fieldset.fr-wahl")
            for t in ("Welche frühere Zeile ist es?", "12,34"):
                expect(wahl).to_contain_text(t)
            expect(wahl.locator("input[name=alt]")).to_have_count(2)
            expect(fall.locator(".fr-quelle")).to_contain_text("Fassung 2")                 # die neu gelesene Zeile
            expect(fall.locator(".fr-eintrag table")).to_have_count(2)                      # die früher entschiedenen
            # welche der beiden es ist, weiß Lotwise nicht: keine ist vorgewählt, der Knopf wartet auf die Wahl
            expect(wahl.locator("input[name=alt]:checked")).to_have_count(0)
            expect(fall.locator("[data-antwort=ist_derselbe]")).to_be_disabled()
            expect(fall).to_contain_text("Wähl zuerst eine Zeile.")
            expect(fall.locator(".knopf.haupt")).to_have_count(0)
            s.foto("pruefpunkt-derselbe-umsatz", ganz=False)
            wahl.locator("input[name=alt]").nth(1).check()
            expect(fall.locator(".knopf.haupt")).to_have_text(re.compile(r"^Dieselbe, 12,34\s€ zählen einmal$"))
            with p.expect_request(lambda r: re.search(r"/api/pruefliste/\d+$", r.url) and r.method == "POST") as a:
                fall.locator("button", has_text="Dieselbe, 12,34").click()
            assert json.loads(a.value.post_data)["werte"] == {"position_alt": -2}
            p.locator("#toast", has_text="Erledigt").wait_for()
            s.oeffne(f"#/belege?t=pruefen&p={ids['neu_gelesen'][0]}")
            fall.locator("button", has_text="behalten").wait_for()
            expect(fall.locator(".knopf.haupt")).to_have_count(0)            # nur der Nutzer weiß es: nichts drängt sich auf
            s.sauber()
        finally:
            s.schliessen()

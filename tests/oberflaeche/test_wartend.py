"""Fragen, die im Hintergrund auf einen fehlenden Zugang warten (anrecht_dividende): zusammengefasst am Ende der Prüfliste,
zugeklappt, mit dem Satz, dass nichts zu tun ist; „Nächster Schritt“ schlägt sie nie vor."""
import sqlite3

from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite


def test_wartende_fragen_am_ende(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    con = sqlite3.connect(ms.datenbank(env))
    for i in (1, 2):
        con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, text) VALUES (?,?,?,?)",
                    ("unbekanntes_layout", "anrecht_dividende", f"unbekanntes_layout:anrecht_dividende:test:{i}", "Dividende auf ein Anrecht: wartet."))
    con.commit(); con.close()
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/belege")
            letzter = p.locator(".pbereich").last
            expect(letzter).to_have_attribute("data-bereich", "wartend")
            expect(letzter.locator("summary")).to_contain_text("Wartet auf den nächsten Beleg (2)")
            expect(letzter.locator(".pliste li").first).to_be_hidden()                   # zugeklappt
            letzter.locator("summary").click()
            expect(letzter).to_contain_text("Du musst nichts tun.")
            # überall dieselbe Zahl, ohne die wartenden: Menü, Reiter, Übersicht, Liste
            nur = len([x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if not x["von_selbst"]])
            status = s.ersatz.echt("/api/status")["pruefliste"]
            assert nur == 1 and (status["offen"], status["wartend"]) == (nur + 2, 2)
            expect(p.locator("#nav a[href='#/belege'] .zahl")).to_have_text(str(nur))
            expect(p.locator("#seite").get_by_role("link", name="Offene Fragen")).to_have_text(f"Offene Fragen{nur}")
            assert p.locator(".pbereich:not([data-bereich=wartend]) .pliste li").count() == nur
            expect(p.locator("#h-frage")).to_have_text("Was haben diese 50 Stück gekostet?")            # gewählt ist, was eine Antwort braucht
            s.sauber()
        finally:
            s.schliessen()

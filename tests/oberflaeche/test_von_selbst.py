"""Was Lotwise von selbst getan hat, steht nach dem Hochladen in einer Zeile und bei den erledigten Fragen, für alle Arten gleich aufgebaut und mit
dem Rückweg an derselben Stelle. Nur erfundene Daten."""
import json
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.sichtbar import abgeschnitten
from tests.oberflaeche.test_selbst_gebucht import SPITZE
from tests.oberflaeche.test_zwei_depots_echt import _laden

pytestmark = pytest.mark.frist(600)


@pytest.mark.parametrize("breite", [1440, 390])
def test_erstes_depot_zuruecknehmen(browser, tmp_path, breite):
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    con = sqlite3.connect(ms.datenbank(env)); con.execute("DELETE FROM depot"); con.commit(); con.close()
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis, breite=breite)
        p = s.oeffne("#/belege")
        p.set_input_files("#datei", files=[datei("Kauf.pdf", M.pdf(M.abrechnung()))])
        expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
        s.ruhig(timeout=300000)
        con = sqlite3.connect(ms.datenbank(env))                 # eine Frage, die sich nur erledigt hat, und ein Split ohne Bestand
        con.executemany("""INSERT INTO pruefpunkt(art, unterart, schluessel, text, status, loesung, erledigt, daten)
                           VALUES (?, ?, ?, 'Muster', 'erledigt', ?, '2026-12-16T10:00:00', '{"datum": "2015-03-18", "z": 11, "n": 4}')""",
                        [("bestand_abweichung", None, "test:1", "von selbst"), ("kapitalmassnahme", "split", "test:2", "gegenstandslos")])
        con.commit(); con.close()
        s.oeffne("#/belege?t=erledigt")
        expect(p.locator(".fr-erledigt-l li", has_text="Kein Bestand an diesem Tag")).to_have_count(1)
        expect(p.locator(".fr-erledigt-l li", has_text="zurückgenommen")).to_have_count(0)
        zeile = p.locator(".fr-erledigt-l li", has_text="Depot „Eigenes Depot“ angelegt")
        expect(zeile).to_contain_text("von selbst")
        assert abgeschnitten(p) == []
        zeile.get_by_role("button", name="Zurücknehmen").click()
        expect(p.locator(".fr-erledigt-l li", has_text="von selbst, zurückgenommen")).to_have_count(1)
        expect(p.get_by_role("button", name="Zurücknehmen")).to_have_count(0)
        s.foto("von-selbst-zurueckgenommen", ganz=False)
        p.emulate_media(color_scheme="dark")
        s.foto("von-selbst-zurueckgenommen-dunkel", ganz=False)
        p.emulate_media(color_scheme="light")
        s.oeffne("#/belege")
        for _ in range(100):                                     # die Frage kommt mit dem Durchgang im Hintergrund wieder
            offen = [x["unterart"] for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x.get("status", "offen") == "offen"]
            if "neues_depot" in offen:
                break
            p.wait_for_timeout(200)
        assert "neues_depot" in offen, offen
        s.sauber()
        s.schliessen()


FERN = ("ZZ00FERN0011", "ZZFERN", "FERNWERK AG")
TITEL = {"depot": re.compile("^Depot „"), "konto": "Konto …07 dem Depot", "papier": "Papier „FERNWERK AG“ angelegt", "split": "Split gebucht, aus 1 Stück werden 4",
         "kontozeile": "Barausgleich gebucht, 4,30 €"}


@pytest.mark.parametrize("schema", ["light", "dark"])
@pytest.mark.parametrize("breite", [1440, 390])
def test_alle_arten_stehen_gleich_da(browser, tmp_path, breite, schema):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    Z.einrichten(env)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis, breite=breite)
        s.page.emulate_media(color_scheme=schema)
        s.schema = schema
        p = _laden(s, Z.kauf(FERN, "10", "15,00", "150,00", "159,90", "07.01.2026", "7100000003 / 000003"), Z.kauf_lindenhof(), Z.auszug_juli(SPITZE)) or s.page
        expect(p.locator("#vonSelbst")).to_have_text("Von selbst: 1 Papier, 1 Buchung aus Kontoauszügen. Ansehen")      # was null ist, steht nicht da
        p.locator("#vonSelbst").scroll_into_view_if_needed()
        s.foto("von-selbst-hochladen", ganz=False)
        con = sqlite3.connect(ms.datenbank(env))                 # die drei übrigen Arten und eine Frage, die sich nur erledigt hat
        depot = con.execute("SELECT id FROM depot ORDER BY id").fetchone()[0]
        split = con.execute("SELECT id FROM buchung ORDER BY id DESC").fetchone()[0]
        for art, unterart, schl, loesung, daten in (
                ("unbekanntes_layout", "neues_depot", "neues_depot:999999999907", "von selbst", {"nummer": "…07", "selbst": {"depot": depot}}),
                ("unbekanntes_layout", "neues_konto", "neues_konto:999999907", "von selbst", {"konto": "…07", "selbst": {"depot": depot}}),
                ("kapitalmassnahme", "split", "test:3", "selbst_gebucht", {"datum": "2026-05-11", "z": 4, "n": 1, "selbst": {"buchung": split, "davor": "2026-03-31", "danach": "2026-06-30", "dokument": 1}}),
                ("bestand_abweichung", None, "test:4", "von selbst", {})):
            con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, text, status, loesung, erledigt, daten) VALUES (?, ?, ?, 'Muster', 'erledigt', ?, '2026-12-16T10:00:00', ?)""",
                        (art, unterart, schl, loesung, json.dumps(daten)))
        con.commit()
        con.close()
        s.oeffne("#/belege?t=pruefen")
        weg = p.get_by_role("link", name="Von selbst getan (5)")
        weg.scroll_into_view_if_needed()
        s.foto("von-selbst-verweis", ganz=False)
        s.oeffne("#/belege?t=erledigt")
        erledigt = p.locator(".fr-erledigt-l li", has_text="hat sich erledigt")
        expect(erledigt.first).to_be_visible()
        expect(erledigt.get_by_role("button")).to_have_count(0)
        s.oeffne("#/belege?t=pruefen")
        weg.focus()
        p.keyboard.press("Enter")
        zeilen = p.locator(".fr-erledigt-l li")
        expect(zeilen).to_have_count(5)
        for art, titel in TITEL.items():
            zeile = zeilen.filter(has_text=titel)
            expect(zeile).to_have_count(1)
            expect(zeile.locator(".sub .wort")).to_have_text("von selbst")
            expect(zeile.get_by_role("button", name="Papier zusammenführen" if art == "papier" else "Zurücknehmen")).to_have_count(1)
        assert abgeschnitten(p, (breite,) if breite > 390 else (320, 390)) == []
        p.locator(".fr-erledigt-l").scroll_into_view_if_needed()
        s.foto("von-selbst-liste", ganz=False)
        if breite == 390:
            p.set_viewport_size({"width": 320, "height": 700})
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
            s.breite = 320
            s.foto("von-selbst-liste", ganz=False)
            s.breite = 390
            p.set_viewport_size({"width": 390, "height": 844})
        # mit der Tastatur: vom Wort zum Knopf, das Fenster auf und wieder zu
        papier = zeilen.filter(has_text=TITEL["papier"])
        papier.locator(".wort").focus()
        p.keyboard.press("Tab")
        knopf = papier.get_by_role("button", name="Papier zusammenführen")
        expect(knopf).to_be_focused()
        p.keyboard.press("Enter")
        expect(p.locator("#formular h2")).to_have_text("Papier zusammenführen")
        expect(p.locator("#formular")).to_contain_text(FERN[0])
        p.keyboard.press("Escape")
        expect(knopf).to_be_focused()
        zurueck = zeilen.filter(has_text=TITEL["kontozeile"]).get_by_role("button", name="Zurücknehmen")
        zurueck.focus()
        p.keyboard.press("Enter")
        expect(p.locator("#toast")).to_contain_text("Zurückgenommen. Die Frage steht wieder unter „Belege“.")
        expect(zeilen).to_have_count(4)
        s.sauber()
        s.schliessen()

"""Erster Import in eine leere Datenbank: drei Depotnummern (zwei gehören zu einem Depot) und vier Konten auf einer Seite.
Eine Depotnummer kann zu dem Depot, das eine andere Zeile erst anlegt; keine Ketten; Konten folgen dem Depot, das auf ihren
Belegen meist steht, sonst „bitte wählen“; gleiche Namen werden nachgefragt; „später entscheiden“ lässt eine Zeile offen."""

from playwright.sync_api import expect

import muster_server as ms
from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import datei, ohne_depot_und_ohne_automatik
from tests.oberflaeche.conftest import Seite
from tests.test_lesen_konto import ERTRAG, auszug


def _kauf(depot):
    return ("13.03.2026", "16.03.2026", "- 988,70", ["WERTPAPIER-KAUF            FIL/DEPOT-NR:", f"999/99999990{depot}BEISPIEL AG INHABER-AKTIEN",
                                                     "O.N.                    BELEGNR: 1234567890"])


def test_drei_depotnummern_vier_konten_in_einem_durchgang(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    ohne_depot_und_ohne_automatik(ms.datenbank(env))
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/belege")
            dateien = [datei("Kauf 01.pdf", M.pdf(M.abrechnung(depot="9999999 01", beleg="1000000001 / 000001"))),
                       datei("Kauf 02.pdf", M.pdf(M.abrechnung(depot="9999999 02", beleg="1000000002 / 000002"))),
                       datei("Kauf 05.pdf", M.pdf(M.abrechnung(depot="9999999 05", beleg="1000000005 / 000005"))),
                       datei("Auszug 03.pdf", M.pdf(auszug(_kauf(1), konto="9999999 03"))),
                       datei("Auszug 04.pdf", M.pdf(auszug(_kauf(5), konto="9999999 04"))),
                       datei("Auszug 06.pdf", M.pdf(auszug(ERTRAG, konto="9999999 06"))),
                       datei("Auszug 07.pdf", M.pdf(auszug(ERTRAG, konto="9999999 07")))]
            p.set_input_files("#datei", files=dateien)
            expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=180000)
            s.ruhig(timeout=180000)
            s.oeffne("#/belege")
            p.locator("#naechsterSchritt").click()
            zeilen = p.locator("#formular .zuo-zeile")
            expect(zeilen).to_have_count(7)
            z = lambda nr: zeilen.filter(has=p.locator(".nr-ende", has_text=nr))
            # Depot 01 wird neu angelegt; 02 gehört zu dem Depot, das Zeile 01 erst anlegt; 05 wird ein zweites neues Depot
            z("01").locator("input").fill("Hauptdepot")
            z("02").locator("select").select_option(label="gehört zum neuen Depot Hauptdepot")
            expect(z("01").locator("option", has_text="gehört zum neuen Depot")).to_have_count(1)        # nur 05, nicht 02 (keine Kette), nie sich selbst
            expect(z("01").locator("option", has_text="Hauptdepot")).to_have_count(0)
            z("05").locator("input").fill("Kinderdepot")
            # Konten: dem Depot ihrer Belege nach vorgewählt, sonst „bitte wählen“
            expect(z("03").locator("select option:checked")).to_have_text("gehört zum neuen Depot Hauptdepot")
            expect(z("04").locator("select option:checked")).to_have_text("gehört zum neuen Depot Kinderdepot")
            expect(z("06").locator("select option:checked")).to_have_text("Depot wählen")
            # 05 doch nicht neu: Konto 04 verliert die Wahl sichtbar, zieht aber wieder mit, sobald 05 wieder neu ist
            z("05").locator("select").select_option("ignorieren")
            expect(z("04")).to_contain_text("Kinderdepot ist kein neues Depot mehr")
            z("05").locator("select").select_option("neu")
            expect(z("04").locator("select option:checked")).to_have_text("gehört zum neuen Depot Kinderdepot")
            # Der Knopf nennt, was noch fehlt
            p.locator("#formular button.haupt", has_text="zuordnen").click()
            expect(p.locator("#formular .band-platz")).to_contain_text("Noch zu wählen: Konto …06, Konto …07")
            z("06").locator("select").select_option(label="gehört zum neuen Depot Hauptdepot")
            z("07").locator("select").select_option("spaeter")
            # gleicher Name: Rückfrage, ob ein Depot gemeint ist
            z("05").locator("input").fill("hauptdepot")
            s.foto("depots-konten-seite", ganz=False)
            p.locator("#formular button.haupt", has_text="zuordnen").click()
            expect(p.locator("#formular .band-platz")).to_contain_text("Zwei neue Depots heißen „hauptdepot“")
            p.locator("#formular button", has_text="Zwei Depots „hauptdepot“ anlegen").click()
            p.locator("#toast", has_text="zugeordnet").wait_for(timeout=60000)
            zu = {z["nummer"][-2:]: z["ziel"] for z in s.ersatz.echt("/api/einlesen/zuordnungen")["zuordnungen"]}
            assert zu["01"] and zu["02"] == zu["01"] and zu["05"] and zu["05"] != zu["01"]
            assert zu["03"] == zu["01"] and zu["06"] == zu["01"] and zu["04"] == zu["05"] and "07" not in zu
            offen = [x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["unterart"] == "neues_konto"]
            assert len(offen) == 1                                                       # Konto 07: später entscheiden
            s.sauber()
        finally:
            s.schliessen()

"""Der allererste Import in eine ganz leere Datenbank (kein Depot, nichts gebucht): die Fragen zu Depots und Konten stehen
ganz oben, lassen sich auf einer Seite beantworten, und ein Konto lässt sich dem eben angelegten Depot zuordnen."""
import json
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import datei, ohne_depot_und_ohne_automatik
from tests.oberflaeche.conftest import Seite
from tests.test_lesen_konto import ERTRAG, KAUF, auszug


@pytest.mark.usefixtures("nur_fragen")
def test_erster_import_depot_und_konto_auf_einer_seite(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    ohne_depot_und_ohne_automatik(ms.datenbank(env))
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/belege")
            p.set_input_files("#datei", files=[datei("Kauf.pdf", M.pdf(M.abrechnung())), datei("Kontoauszug.pdf", M.pdf(auszug(KAUF, ERTRAG)))])
            expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
            s.ruhig(timeout=300000)
            s.oeffne("#/belege")
            erster = p.locator(".pbereich").first
            expect(erster).to_have_attribute("data-bereich", "zuordnung")
            expect(p.locator("#h-frage")).to_have_text("2 Nummern einem Depot zuordnen")      # die Sammelaufgabe steht zuerst da und ist gewählt
            expect(erster.locator("a[aria-current=true]")).to_have_text("2 Nummern einem Depot zuordnen")
            expect(p.locator("#pfall .schritt-satz")).to_contain_text(re_haengen())
            s.foto("erster-import-pruefliste", ganz=False)
            expect(p.locator("#naechsterSchritt")).to_have_text("Nummern zuordnen")
            expect(p.locator("#seite button", has_text="Nummern zuordnen")).to_have_count(1)        # derselbe Schritt steht nur einmal da
            p.evaluate("window.ohneNeuladen = 1")
            p.locator("#naechsterSchritt").click()
            zeilen = p.locator("#formular .zuo-zeile")
            expect(zeilen).to_have_count(2)
            depot, konto = zeilen.nth(0), zeilen.nth(1)
            expect(depot).to_contain_text("Depot")
            expect(konto).to_contain_text("Konto")
            depot.locator("select").select_option("neu")
            depot.locator("input").fill("Hauptdepot")
            expect(konto.locator("select option:checked")).to_have_text("gehört zum neuen Depot Hauptdepot")   # Hauptweg für Konten
            s.foto("erster-import-zuordnung", ganz=False)
            p.locator("#formular button.haupt", has_text="2 Nummern zuordnen").click()
            p.locator("#toast", has_text="zugeordnet").wait_for()
            s.ruhig()
            expect(p.locator("#h-frage")).to_have_text("Welches Papier ist das?")          # weiter zum nächsten Schritt
            assert p.evaluate("window.ohneNeuladen") == 1                                   # ohne die Seite neu zu laden
            zu = {z["art"]: z["ziel"] for z in s.ersatz.echt("/api/einlesen/zuordnungen")["zuordnungen"]}
            assert zu["depot"] and zu["konto"] == zu["depot"]
            # Einstellungen: Depot umbenennen, Konto umhängen mit Vorschau dessen, was sich ändert
            s.oeffne("#/einstellungen/depots")
            depots = p.locator("section", has=p.locator("#h-zuo")).locator("table")     # eine Tabelle: je Depot eine Zeile, darunter seine Nummern
            expect(depots.locator("tr.es-gruppe")).to_have_count(1)
            expect(depots).to_contain_text("Hauptdepot")
            expect(depots.locator("button", has_text="Löschen")).to_have_count(0)        # nicht leer: nicht löschbar
            depots.locator("button", has_text="Depot umbenennen").click()
            p.fill("#formular input[name=name]", "Depot Familie")
            p.locator("#formular button[type=submit]").click()
            p.locator("#toast", has_text="umbenannt").wait_for()
            nummern = p.locator("section", has=p.locator("#h-zuo")).locator("table tbody", has_text="Depot Familie")
            expect(nummern).not_to_contain_text("Bankkonto")                               # die stehen unter „Bankkonto“
            p.get_by_role("link", name="Bankkonten verwalten").click()
            p.locator("#bankkontenTab").get_by_role("button", name=re.compile("^Depot ändern")).first.click()
            p.locator("#formular select[name=ziel]").select_option("")
            expect(p.locator("#formular .vorschau")).to_contain_text("neu entschieden")
            s.foto("zuordnung-aendern", ganz=False)
            folgen = re.compile(r".*/api/einlesen/zuordnungen/[^?]+$")
            p.route(folgen, lambda r: r.fulfill(status=409, content_type="application/json", body=json.dumps({"fehler": {
                "code": "konflikt", "grund": "zuordnung_hat_folgen", "text": "x", "trotzdem_moeglich": False,
                "hindernisse": [{"buchung_id": 7, "grund": "korrigiert"}]}})) if r.request.method == "PUT" else r.continue_())
            p.locator("#formular button[type=submit]").click()
            expect(p.locator("#formular .vorschau")).to_contain_text("Buchung 7: von Hand korrigiert")
            expect(p.locator("#formular .vorschau")).to_contain_text("Ändere zuerst diese Buchungen")
            p.unroute(folgen)
            p.locator("#formular button[type=submit]").click()
            p.locator("#toast", has_text="Zuordnung geändert").wait_for()
            zu = {z["art"]: z["ziel"] for z in s.ersatz.echt("/api/einlesen/zuordnungen")["zuordnungen"]}
            assert zu["konto"] is None and zu["depot"]
            s.sauber(erlaubt=("409",))
        finally:
            s.schliessen()


def re_haengen():
    import re
    return re.compile(r"Davon häng(t|en) \d+ Belege? ab\.")

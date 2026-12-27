"""Nicht erkannte Schreiben gesammelt ablegen: Fenster mit Dateiname, Seitenzahl und Vorschau auf Klick; nichts vorausgewählt,
„Alle auswählen“; danach unter „Erledigt“ wieder zu öffnen. Nur erfundene Daten (Musterbelege)."""
import re
import sqlite3

from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite

BILD = '<svg xmlns="http://www.w3.org/2000/svg" width="60" height="80"/>'


def _fragen(env, n):
    con = sqlite3.connect(ms.datenbank(env))
    doks = [r[0] for r in con.execute("SELECT id FROM dokument ORDER BY id LIMIT ?", (n,))]
    ids = [con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, text, dokument_id) VALUES (?,?,?,?,?)",
                       ("unbekanntes_layout", "unbekannt", f"unbekanntes_layout:unbekannt:{d}", "Datei nicht erkannt.", d)).lastrowid for d in doks]
    con.commit(); con.close()
    return ids


def _status(env, ids):
    con = sqlite3.connect(ms.datenbank(env))
    r = [con.execute("SELECT status, loesung FROM pruefpunkt WHERE id = ?", (i,)).fetchone() for i in ids]; con.close()
    return r


def test_schreiben_gesammelt_ablegen(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    ids = _fragen(env, 3)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/belege?pa=dateien")
            p.get_by_role("button", name="Dateien ansehen").first.click()
            dlg = p.locator("dialog#formular")
            expect(dlg.locator("table.ablegen tbody tr:not(.vorschau-z)")).to_have_count(3)
            expect(dlg.locator("table.ablegen tbody tr:not(.vorschau-z)").first.locator("td.n")).not_to_have_text("…")
            expect(dlg.locator("input[type=checkbox]:checked")).to_have_count(0)            # nichts vorausgewählt
            expect(dlg.locator("h2")).to_have_text("Briefe und Mitteilungen ablegen")
            expect(dlg.locator(".fuss")).to_contain_text("0 ausgewählt")
            knopf = dlg.get_by_role("button", name="Dateien ablegen", exact=True)
            expect(knopf).to_be_disabled()
            zeilen = dlg.locator("table.ablegen tbody tr:not(.vorschau-z)")
            for z in zeilen.all():                                                          # Name, Tag und Weg zum Beleg: sonst lässt sich nichts entscheiden
                expect(z.locator("td.p-name")).to_contain_text(".pdf")
                expect(z).to_contain_text(re.compile(r"\d\d\.\d\d\.\d{4}"))
                expect(z.get_by_role("link", name=re.compile("In neuem Tab öffnen"))).to_have_attribute("href", re.compile(r"/api/dokumente/\d+/datei"))
            p.route(re.compile(r".*/seite/1\.png"), lambda r: r.fulfill(content_type="image/svg+xml", body=BILD))   # zu diesen Musterdaten gibt es keins
            dlg.get_by_role("button", name="Hier zeigen").first.click()
            expect(dlg.locator("img.ablegen-bild")).to_have_count(1)
            dlg.get_by_role("checkbox", name="Alle auswählen").check()
            dlg.locator("tbody input[type=checkbox]").nth(2).uncheck()
            expect(dlg.locator(".fuss")).to_contain_text("2 ausgewählt")
            s.foto("ablegen", ganz=False)
            dlg.get_by_role("button", name="2 Dateien ablegen").click()
            expect(dlg).to_be_hidden()
            expect(p.locator("#toast")).to_contain_text("2 Dateien abgelegt.")
            s.ruhig()
            assert [x[1] for x in _status(env, ids)] == ["ablegen", "ablegen", None]
            p = s.oeffne("#/belege?t=erledigt")
            zeile = p.locator(".erledigt-l li", has_text="Abgelegt, nichts einzutragen").first
            zeile.get_by_role("button", name="Wieder öffnen").click()
            s.ruhig()
            assert sum(1 for x in _status(env, ids) if x[0] == "offen") == 2
            s.sauber(erlaubt=("Failed to load resource",))      # Musterbelege haben kein Seitenbild
        finally:
            s.schliessen()

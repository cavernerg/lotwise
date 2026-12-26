"""Depotwahl im Seitenkopf: mit zwei Depots mit Tranchen gibt es „Alle Depots“ und je Depot einen Knopf; die Kennzahlen gelten
dann nur für dieses Depot, die Unterzeile nennt die Namen, die Wahl bleibt beim Seitenwechsel. Ein Konto mit einem Depot zeigt
keine Depotwahl. Nur Musterdaten: alle Buchungen von Kranich liegen für den Test im Zweitdepot."""
import re
import sqlite3

from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite

KRAN = Z.KRAN[0]


def _zweites_depot_mit_kranich(env):
    Z.einrichten(env)
    con = sqlite3.connect(ms.datenbank(env))
    con.execute("UPDATE buchung SET depot_id = 'zweit' WHERE papier_id = (SELECT id FROM papier WHERE isin = ?)", (KRAN,))
    con.commit(); con.close()


def _euro(text):
    """„12.345,67 €“ → 12345 (ganze Euro, wie die Kennzahlen gerundet)."""
    return int(re.sub(r"[^\d,−-]", "", text).split(",")[0].replace("−", "-"))


def test_depotwahl_rechnet_nur_das_gewaehlte_depot(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    _zweites_depot_mit_kranich(env)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/papier/" + KRAN)
            kranich = _euro(p.locator("#standHeute .re td.n").first.inner_text())          # Wert heute aller Kranich-Tranchen
            p = s.oeffne("#/uebersicht")
            wahl = p.locator(".seitenkopf .depotwahl")
            expect(wahl.locator("option")).to_have_text(["Alle Depots", "Eigenes Depot", "Zweitdepot"])
            expect(wahl.locator("option:checked")).to_have_text("Alle Depots")
            expect(p.locator(".seitenkopf .unter")).to_contain_text("Alle Depots (Eigenes Depot, Zweitdepot)")
            expect(p.locator(".seitenkopf .unter")).not_to_have_text(re.compile(r"^Eigenes Depot,"))     # nicht mehr fest „Eigenes Depot“
            alle = _euro(p.locator("#depotwert").inner_text())

            wahl.select_option(label="Zweitdepot")
            expect(p).to_have_url(re.compile(r"f=depot:zweit"))
            expect(p.locator(".seitenkopf .unter")).to_contain_text("Zweitdepot,")
            expect(p.locator(".seitenkopf .unter")).not_to_contain_text("Eigenes Depot")
            zweit = _euro(p.locator("#depotwert").inner_text())
            assert abs(zweit - kranich) <= 1, (zweit, kranich)
            expect(p.locator("#cBeitrag .name")).to_have_text([re.compile("Kranich", re.I)])

            wahl = p.locator(".seitenkopf .depotwahl")
            wahl.select_option(label="Eigenes Depot")
            expect(p.locator(".seitenkopf .unter")).to_contain_text("Eigenes Depot,")
            eigen = _euro(p.locator("#depotwert").inner_text())
            assert abs(eigen + zweit - alle) <= 2, (eigen, zweit, alle)
            expect(p.locator("#cBeitrag")).not_to_contain_text("Kranich")

            p.locator("#nav a", has_text="Papiere").click()                           # Wahl bleibt beim Seitenwechsel
            expect(p.locator(".seitenkopf .depotwahl option:checked")).to_have_text("Eigenes Depot")
            expect(p.locator("#seite table.t tbody")).not_to_contain_text("Kranich")
            p.get_by_label("Ansicht", exact=True).select_option(label="Je Depot")           # Zusammenlegen je Depot: Name, nie die Kennung
            expect(p.locator("#seite table.t tbody tr.gruppe")).to_have_count(1)
            expect(p.locator("#seite table.t tbody tr.gruppe").first).to_contain_text("Eigenes Depot")
            p.locator("#nav a", has_text="Dividenden").click()
            expect(p.locator(".seitenkopf .depotwahl option:checked")).to_have_text("Eigenes Depot")
            p.locator(".seitenkopf .depotwahl").select_option(label="Alle Depots")
            expect(p).not_to_have_url(re.compile(r"depot:"))
            s.sauber()
        finally:
            s.schliessen()


def test_ein_depot_ohne_depotwahl(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    expect(p.locator(".seitenkopf .unter")).to_contain_text("Eigenes Depot,")
    for adresse in ("#/uebersicht", "#/kaeufe?g=kauf", "#/ertraege"):
        p = s.oeffne(adresse)
        expect(p.locator(".depotwahl")).to_have_count(0)
    p = s.oeffne("#/kaeufe?g=kauf")
    expect(p.locator(".werkzeug .pillen button", has_text=re.compile("^Depot$"))).to_have_count(0)
    s.sauber()

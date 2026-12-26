"""Der Schnellstart aus dem README, wörtlich: einrichten mit dem Code, dann im ganz leeren Konto einen Kauf von Hand eintragen.
Es gibt noch kein Depot; der Dialog fragt nach seinem Namen und legt es beim Speichern mit an."""
import sqlite3

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_ablaeufe import eingabe_oeffnen
from tests.oberflaeche.test_konto_echt import echter_server  # noqa: F401  (Fixture)

PW = "erika-passwort-1"
ISIN = "ZZ00NEUE0012"


@pytest.mark.parametrize("breite", [1440, 390])
def test_einrichten_und_erster_kauf_von_hand(echter_server, browser, tmp_path, breite):  # noqa: F811
    basis, app, anbieter = echter_server
    s = Seite(browser, basis, breite, ersatz=False, auch=(anbieter.url,), ignore_https_errors=True)
    try:
        p = s.page
        p.goto(basis)
        p.wait_for_url("**/anmeldung/einrichten.html")
        p.fill("input[name=code]", app.state.konten.code)
        p.fill("input[name=name]", "Erika")
        p.fill("input[name=passwort]", PW)
        p.fill("input[name=wiederholt]", PW)
        p.click("button[type=submit]")
        p.wait_for_url(basis + "/**")
        p.locator("#seite h1").wait_for()
        s.oeffne("#/uebersicht")
        eingabe_oeffnen(p)
        name = p.locator("#einForm input[name=depot_neu]")
        expect(name).to_be_visible()
        expect(name).to_have_value("Mein Depot")
        p.fill("#papierSuche", ISIN)
        p.locator(f"#papierListe [data-neu={ISIN}]").click()
        p.locator("#toast", has_text="angelegt").wait_for()
        p.fill("#einForm input[name=datum]", "2026-04-08")
        p.fill("#einForm input[name=stueck]", "10")
        p.fill("#einForm input[name=kurs]", "25")
        expect(p.locator("#speichern")).to_be_enabled()
        name.fill("")
        p.click("#speichern")
        expect(p.locator("#esFehlt")).to_have_text("1 Angabe fehlt noch.")
        expect(name).to_be_focused()
        name.fill("Depot Erika")
        s.foto(f"schnellstart-kauf-{breite}", ganz=False)
        p.locator("#speichern:enabled").click()
        p.locator("#toast", has_text="Kauf gespeichert").wait_for()
        con = sqlite3.connect(tmp_path / "daten" / "nutzer" / "1" / "depot.sqlite")
        try:
            assert con.execute("SELECT id, name FROM depot").fetchall() == [("eigen", "Depot Erika")]
            assert con.execute("SELECT art, depot_id, netto_ct FROM buchung WHERE aktiv = 1").fetchall() == [("kauf", "eigen", 25000)]
        finally:
            con.close()
        # Der zweite Kauf: Das eine Depot ist klar, der Dialog fragt nicht mehr
        s.oeffne("#/uebersicht")
        expect(p.locator("#seite")).to_contain_text("250")
        eingabe_oeffnen(p)
        p.locator("#einForm").wait_for()
        s.ruhig()
        expect(p.locator("#einForm input[name=depot_neu]")).to_be_hidden()
        s.sauber()
    finally:
        s.schliessen()

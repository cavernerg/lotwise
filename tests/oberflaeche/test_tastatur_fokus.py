"""Tastatur: Sprunglink zum Inhalt, der Fokus bleibt nach Umschalten und Schließen dort, wo man war, und die Rechenweise ist als
Wahl zwischen zwei Feldern erkennbar. Nur Musterdaten."""
import re

from playwright.sync_api import expect

from tests.oberflaeche.test_konto_echt import PW, PW2, echter_server  # noqa: F401 (Fixture)
from tests.oberflaeche.test_sichere_vorschlaege import _szenario
from tests.oberflaeche.test_zwei_depots_echt import zwei  # noqa: F401 (Fixture)
from tests.oberflaeche.conftest import Seite, unterwegs


def test_sprunglink_fuehrt_zum_inhalt(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    p.keyboard.press("Tab")
    link = p.locator("a", has_text="Zum Inhalt")
    expect(link).to_be_focused()
    expect(link).to_be_in_viewport()
    vorher = p.url
    p.keyboard.press("Enter")
    expect(p.locator("#main")).to_be_focused()
    assert p.url == vorher                                                 # die Seite bleibt dieselbe
    s.sauber()


def test_rechenweise_umschalten_behaelt_den_fokus(seite):
    s = seite()
    p = s.oeffne("#/papier/ZZ00POLA0004")                                  # auf „Papiere“ steht sie im Filter (test_rechenweise_chip)
    p.get_by_role("button", name="Vor Steuern zeigen").focus()
    p.keyboard.press("Enter")
    expect(p).to_have_url(re.compile("steuer=0"))
    expect(p.locator("#standHeute")).to_contain_text("Gerechnet vor Steuern.")
    expect(p.get_by_role("button", name="Nach Steuern zeigen")).to_be_focused()
    s.sauber()


def test_fokus_bleibt_beim_umschalten(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    ansicht = p.get_by_label("Ansicht", exact=True)
    ansicht.focus()
    ansicht.select_option(label="Eine Zeile je Papier")
    p.locator("tr.gruppe").first.wait_for()
    expect(ansicht).to_be_focused()
    b = p.locator("#seite .pillen button", has_text="12 Monate")
    b.focus()
    p.keyboard.press("Enter")
    expect(b).to_have_attribute("aria-pressed", "true")
    expect(b).to_be_focused()
    kopf = p.locator("#seite thead").get_by_role("button", name="Kaufpreis")
    kopf.focus()
    p.keyboard.press("Enter")
    expect(kopf).to_contain_text("▼")
    expect(kopf).to_be_focused()
    s.sauber()


def test_fokus_nach_dem_aufgeklappten_kauf(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    zeile = p.locator("tr.klick a[data-k]").nth(3)
    k = zeile.get_attribute("data-k")
    zeile.focus()
    p.keyboard.press("Enter")
    auszug = p.locator("#kaufAuszug")
    auszug.wait_for()
    knopf = p.locator(f"#seite button[data-k='{k}']")
    expect(knopf).to_be_focused()                                          # auf der Seite seines Papiers, in seiner Zeile
    p.keyboard.press("Tab")
    p.keyboard.press("Tab")
    assert p.evaluate("!!document.activeElement.closest('#kaufAuszug')")   # der Auszug folgt im Tabweg, ohne den Fokus zu fangen
    p.keyboard.press("Escape")
    s.ruhig()
    if auszug.count():                                                     # eine Erklärung am Wort schließt zuerst nur sich
        p.keyboard.press("Escape")
    expect(auszug).to_have_count(0)
    expect(knopf).to_be_focused()
    s.sauber()


def test_fokus_nach_dem_fenster_der_sicheren_vorschlaege(zwei):  # noqa: F811
    """Nach dem Schließen steht der Fokus wieder auf dem Knopf, nach dem Eintragen auf dem Titel der nächsten Frage."""
    s = zwei
    _szenario(s)
    p = s.oeffne("#/belege")
    p.locator(".pbereich[data-bereich=sicher] .pgruppen a").click()
    sicher = p.locator("#naechsterSchritt", has_text="Vorschläge ansehen")
    sicher.focus()
    p.keyboard.press("Enter")
    d = p.locator("#formular[open]")
    expect(d.locator(".sicher-zeilen li")).to_have_count(4)
    p.keyboard.press("Escape")
    expect(d).to_have_count(0)
    expect(sicher).to_be_focused()
    p.keyboard.press("Enter")
    d.locator(".sicher-gruppe[data-art=Split] li").nth(1).get_by_role("checkbox").check()       # derselbe Split zweimal
    d.locator("button.haupt", has_text="4 Vorschläge eintragen").click()
    d.locator(".sicher-ergebnis").wait_for(timeout=60000)
    d.locator("button.haupt", has_text="Schließen").click()
    expect(d).to_have_count(0)
    s.ruhig(timeout=60000)
    expect(p.locator("#h-frage")).to_be_focused()


def test_passwort_aendern_meldet_klar_und_behaelt_den_fokus(echter_server, browser):  # noqa: F811
    basis, app, _ = echter_server
    s = Seite(browser, basis, 1440, ersatz=False)
    r = s.ctx.request.post(basis + "/api/anmeldung/einrichten", headers={"Origin": basis}, data={"code": app.state.konten.code, "name": "Erika", "passwort": PW})
    assert r.status == 200, r.text()
    p = s.oeffne("#/konto")
    knopf = p.locator("#seite button", has_text="Passwort ändern")
    knopf.click()
    p.fill("#formular input[name=alt]", "ganz-falsches-wort")
    p.fill("#formular input[name=neu]", PW2)
    p.fill("#formular input[name=wdh]", PW2)
    p.locator("#formular button[type=submit]").click()
    expect(p.locator("#formular #fehlt-alt")).to_contain_text("Dein bisheriges Passwort stimmt nicht.")
    p.fill("#formular input[name=alt]", PW)
    halten = []
    p.route(re.compile(r".*/api/konto/passwort$"), lambda route: halten.append(route))
    p.locator("#formular button[type=submit]").click()
    expect(p.locator("#formular button[type=submit]")).to_have_text("Wird gespeichert …")
    unterwegs(p, halten)
    halten[0].continue_()
    p.locator("#toast", has_text="Passwort geändert").wait_for()
    s.ruhig()
    expect(knopf).to_be_focused()
    s.schliessen()

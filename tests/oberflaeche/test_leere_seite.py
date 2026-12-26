"""Nie dauerhaft eine leere (im dunklen Modus schwarze) Seite: egal wie die Seite geöffnet wird, erscheint die Oberfläche, die
Anmeldung oder ein Hinweis mit einem Weg zum Neuladen.

Nachgestellte Wege zur leeren Seite:
- Seite aus dem Speicher (Handy holt den Tab zurück, Laptop stellt die Sitzung wieder her), die Sitzung ist aber abgelaufen:
  index.html kommt ohne Neuprüfung aus dem Speicher, Skripte und Stylesheet bekamen 303 auf die Anmeldeseite (HTML) und
  luden nicht; niemand leitete zur Anmeldung um.
- Ein Modul lädt nicht oder passt nicht zu den anderen (Update mitten im Laden, Server startet neu, Proxy antwortet 502):
  der Start brach ab, bevor irgendetwas gezeichnet war.
Dazu Wächter für Wege, die schon vorher etwas zeigten (Server antwortet nicht, kein Netz)."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_konto_echt import echter_server  # noqa: F401  (Fixture)

PW = "erika-passwort-1"
HINWEIS = "#starthinweis"


def _gespeichert(s, basis):
    """index.html, wie der Browser es im Speicher hat; ab jetzt beantwortet der „Speicher“ die Seite ohne Neuprüfung."""
    html = s.ctx.request.get(basis + "/").text()
    assert '<script type="module"' in html
    s.page.route(basis + "/", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=html))


@pytest.mark.parametrize("wie", ["sitzung_beendet", "cookie_weg"])
def test_abgelaufene_sitzung_seite_aus_dem_speicher_fuehrt_zur_anmeldung(echter_server, browser, wie):  # noqa: F811
    basis, app, anbieter = echter_server
    s = Seite(browser, basis, 390, schema="dark", ersatz=False, auch=(anbieter.url,), ignore_https_errors=True)
    try:
        r = s.ctx.request.post(basis + "/api/anmeldung/einrichten", headers={"Origin": basis},
                               data={"code": app.state.konten.code, "name": "Erika", "passwort": PW})
        assert r.status == 200, r.text()
        p = s.oeffne("#/kaeufe")
        _gespeichert(s, basis)
        if wie == "cookie_weg":
            s.ctx.clear_cookies()
        else:                                  # Cookie bleibt im Browser, der Server kennt die Sitzung nicht mehr (abgelaufen)
            for c in s.ctx.cookies():
                app.state.konten.sitzung_beenden(c["value"])
        assert s.ctx.request.get(basis + "/api/status").status == 401
        p.goto("about:blank")
        p.goto(basis + "/#/kaeufe")
        p.wait_for_url(re.compile(re.escape(basis) + r"/anmeldung/"), timeout=8000)
        p.locator("form#lokal:not([hidden])").wait_for()
        p.unroute(basis + "/")
        p.fill("input[name=name]", "erika")
        p.fill("input[name=passwort]", PW)
        p.click("button[type=submit]")
        p.wait_for_url(basis + "/#/kaeufe")       # zurück, wo es war
        p.locator("#seite h1").wait_for()
    finally:
        s.schliessen()


def _hinweis_sichtbar(p):
    h = p.locator(HINWEIS)
    expect(h).to_be_visible(timeout=8000)
    expect(h).to_contain_text("neu")
    expect(h.locator("a", has_text="Seite neu laden")).to_be_visible()
    return h


def test_modul_passt_nicht_zeigt_hinweis_zum_neuladen(seite):
    """Nach einem Update: ein altes Modul verlangt, was das neue nicht mehr hat; der Start bricht beim Verknüpfen ab."""
    s = seite(390, "dark")
    p = s.page
    p.route(re.compile(r".*/js/app\.js$"), lambda r: r.fulfill(status=200, content_type="text/javascript",
                                                               body="import { gibtEsNichtMehr } from './texte.js';\ngibtEsNichtMehr();\n"))
    p.goto(s.basis + "/#/uebersicht")
    h = _hinweis_sichtbar(p)
    p.unroute(re.compile(r".*/js/app\.js$"))
    h.locator("a", has_text="Seite neu laden").click()
    p.locator("#seite h1").wait_for(timeout=8000)
    expect(p.locator(HINWEIS)).to_have_count(0)


@pytest.mark.parametrize("was", [r".*/js/texte\.js$", r".*/(js/.*\.js|app\.css)$"])
def test_skripte_laden_nicht_zeigt_hinweis(seite, was):
    """Server startet gerade neu: der Proxy antwortet 502 mit einer HTML-Seite, für ein Modul oder für alles."""
    s = seite(1440, "dark")
    p = s.page
    p.route(re.compile(was), lambda r: r.fulfill(status=502, content_type="text/html", body="<h1>502 Bad Gateway</h1>"))
    p.goto(s.basis + "/#/uebersicht")
    h = _hinweis_sichtbar(p)
    assert h.locator("a").get_attribute("href") == "/"
    p.unroute(re.compile(was))
    h.locator("a").click()
    p.locator("#seite h1").wait_for(timeout=8000)


def test_normaler_start_ohne_hinweis(seite):
    s = seite(1440, "dark")
    s.oeffne("#/uebersicht")
    expect(s.page.locator(HINWEIS)).to_have_count(0)
    s.sauber()


def test_server_antwortet_nicht_zeigt_geruest(seite):
    """Wächter: die erste Antwort bleibt aus; sichtbar sind Navigation und der Ladezustand, nie eine leere Seite."""
    s = seite(390, "dark")
    p = s.page
    p.route(re.compile(r".*/api/.*"), lambda r: None)          # nie beantwortet
    p.goto(s.basis + "/#/uebersicht")
    expect(p.locator("#seite .geruest")).to_be_visible(timeout=8000)
    expect(p.locator(HINWEIS)).to_have_count(0)


def test_kein_netz_beim_start_zeigt_fehler_mit_neuladen(seite):
    s = seite(1440, "dark")
    p = s.page
    p.route(re.compile(r".*/api/.*"), lambda r: r.abort("internetdisconnected"))
    p.goto(s.basis + "/#/uebersicht")
    expect(p.locator("#seite .fehlerband")).to_be_visible(timeout=8000)
    expect(p.locator("#seite .fehlerband button")).to_be_visible()

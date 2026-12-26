"""Unten links steht der eigene Name mit einem Menü (Mein Konto, Nutzer verwalten nur für Verwalter, Hilfe, Abmelden); am Handy
stehen dieselben Punkte unter „Mehr“. Die Hilfe erklärt auf einer Seite, was Lotwise ist und wo es losgeht. Mein Konto und die
Verwaltung kommen ohne Fachkürzel aus. Alles erfunden."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.neuling import funde
from tests.oberflaeche.test_konto_echt import PW, echter_server  # noqa: F401


@pytest.fixture(params=[1440, 390])
def angemeldet(echter_server, browser, request):  # noqa: F811
    """Erika verwaltet, Lena nicht; `als` meldet eine von beiden an."""
    basis, app, anbieter = echter_server
    k = app.state.konten
    ids = {"Erika": k.anlegen("Erika", PW, verwalter=True), "Lena": k.anlegen("Lena", PW)}
    offen = []

    def als(name):
        s = Seite(browser, basis, request.param, ersatz=False, auch=(anbieter.url,), ignore_https_errors=True)
        s.ctx.add_cookies([{"name": "lotwise", "value": k.sitzung_anlegen(ids[name], "passwort"), "url": basis}])
        offen.append(s)
        return s
    yield als
    for s in offen:
        s.schliessen()


def _menue(s, p):
    """Das Menü mit dem Namen: links unten in der Leiste, am Handy die Seite „Mehr“."""
    if s.breite > 500:
        p.locator("#kontoBtn").click()
        return p.locator("#kontoMenue")
    p.locator("#tabbar").get_by_role("link", name="Mehr").click()
    return p.locator("#mehrKonto")


@pytest.mark.parametrize("name", ["Erika", "Lena"])
def test_name_unten_links_mit_menue(angemeldet, name):
    s = angemeldet(name)
    p = s.oeffne("#/belege")
    m = _menue(s, p)
    if s.breite > 500:
        expect(p.locator("#kontoBtn")).to_have_text(name)
        expect(p.locator("#kontoBtn")).to_have_attribute("aria-label", f"Mein Konto, angemeldet als {name}")
        expect(p.locator("#kontoBtn")).to_have_attribute("aria-expanded", "true")
        unten = p.locator("#kontoBtn").bounding_box()
        assert unten["y"] + unten["height"] > 800 and unten["x"] < 40
    else:
        expect(m.get_by_role("link", name=f"Mein Konto, angemeldet als {name}").locator("svg")).to_be_visible()
        assert p.locator("#seite").inner_text().count(name) == 1                     # nichts doppelt
    eigene = ["Mein Konto" if s.breite > 500 else name, *(["Nutzer verwalten"] if name == "Erika" else []), *(["Hilfe"] if s.breite <= 500 else [])]              # am Rechner steht sie in der Leiste
    punkte = [t.strip(" ›\n") for t in m.locator("a, button").all_inner_texts()]
    if s.breite > 500:
        assert punkte[0] == "Benachrichtigungen" and not any("Darstellung" in t for t in punkte), punkte
        punkte = punkte[1:]                                                          # am Handy unter „Mehr“
    assert punkte == eigene + ["Abmelden"]
    m.get_by_role("link", name="Mein Konto").click()
    expect(p.locator("h1")).to_have_text("Mein Konto")
    if s.breite > 500:
        expect(p.locator("#kontoMenue")).to_be_hidden()
    s.sauber()


def test_abmelden_aus_dem_menue(angemeldet):
    s = angemeldet("Lena")
    p = s.oeffne("#/belege")
    m = _menue(s, p)
    m.get_by_role("button", name="Abmelden").click()
    p.wait_for_url(re.compile("/anmeldung/"))
    expect(p.locator("h1")).to_have_text("Anmelden")
    r = s.ctx.request.get(s.basis + "/api/konto")
    assert r.status == 401


def test_menue_mit_der_tastatur(seite):
    s = seite()
    p = s.oeffne("#/belege")
    b = p.locator("#kontoBtn")
    expect(b).to_have_text("Erika")                                                  # das Beispiel ohne Konto zeigt einen erfundenen Namen
    b.focus()
    p.keyboard.press("Enter")
    expect(p.locator("#kontoMenue a").first).to_be_focused()
    p.keyboard.press("Escape")
    expect(p.locator("#kontoMenue")).to_be_hidden()
    expect(b).to_be_focused()
    b.click()
    p.locator("#seite h1").click()
    expect(p.locator("#kontoMenue")).to_be_hidden()
    expect(p.locator("#kontoMenue")).to_have_count(1)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_hilfe_auf_einer_seite(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/hilfe")
    expect(p.locator("h1")).to_have_text("Hilfe")
    assert p.locator("#seite h2").all_inner_texts() == ["Was Lotwise macht", "So fängst du an", "So liest du die Rechnung", "Was wo steht", "Wörterbuch", "Fragen und Antworten",
                                                          "Tasten am Rechner", "Quellcode und Lizenz"]
    if p.viewport_size["width"] <= 760:                                                # am Handy mit dem Daumen zu treffen
        assert p.locator(".hilfeseite summary").evaluate_all("l => l.every(n => n.getBoundingClientRect().height >= 44)")
    summen = p.locator(".hf-beispiel .su .r")                                         # die drei Striche, an echten Rechnungen gezeigt
    expect(summen).to_have_count(3)
    assert summen.evaluate_all("l => l.map(n => n.className)") == ["r wort belegt", "r", "r offen"]
    assert p.locator(".hilfeseite p").evaluate_all("l => l.every(n => n.getBoundingClientRect().width <= 640)")
    expect(p.locator("#seite ol.schritte > li")).to_have_count(3)
    punkte = [t.strip() for t in p.locator("#seite dl.wo").first.locator("dt").all_inner_texts()]
    leiste = [re.sub(r"\s*\d+$", "", t).strip() for t in p.locator("#nav a").all_text_contents()]
    assert punkte == leiste                                                          # genau die Punkte, die es links gibt, gleich benannt
    p.locator("#seite details.woerter summary").click()
    expect(p.locator("#seite details.woerter dt", has_text=re.compile("^Kaufpreis$"))).to_be_visible()
    expect(p.locator("#seite details.woerter")).to_contain_text("Einstandswert")
    assert p.evaluate("document.documentElement.scrollWidth") <= breite
    p.locator("#seite ol.schritte a").first.click()
    expect(p.locator("h1")).not_to_have_text("Hilfe")
    s.sauber()


def test_mein_konto_und_verwaltung_ohne_kuerzel(angemeldet):
    s = angemeldet("Erika")
    s.page.route("**/api/anmeldung/zustand", lambda r: r.fulfill(json={**r.fetch().json(), "sso": None}))
    p = s.oeffne("#/konto")
    p.locator("text=Angemeldete Geräte").wait_for()
    assert funde(p, "SSO", "nicht eingerichtet", "Sitzung") == []
    p = s.oeffne("#/konten")
    expect(p.locator("h1")).to_have_text("Nutzer verwalten")
    zeile = p.locator("table.t tbody tr", has_text="Lena")
    handlungen = ("Zum Verwalter machen", "Sperren", "Passwort zurücksetzen", "Löschen")
    for t in handlungen:                                                            # erst nach einem Griff ins Menü
        expect(zeile.get_by_role("button", name=t)).to_have_count(0)
    expect(zeile).to_contain_text("aktiv")
    zeile.get_by_role("button", name="Verwalten: Lena").click()
    for t in handlungen:
        expect(zeile.get_by_role("button", name=t)).to_be_visible()
    # nur der Grund am gesperrten Schalter nennt SSO, und dort ist es erklärt
    grund = [t for t in funde(p, "SSO") if t != "SSO" and not t.startswith("SSO (Single Sign-on)")]
    assert grund == [], grund
    expect(p.locator("#seite [aria-describedby]", has_text=re.compile("^SSO$"))).to_have_count(1)
    s.sauber()


def test_anmeldeseite_sagt_wofuer_lotwise_da_ist(angemeldet):
    s = angemeldet("Lena")
    p = s.page
    p.goto(s.basis + "/anmeldung/?neu=1")
    satz = "Lies deine Bank-PDFs ein und sieh, was dein Depot wirklich gebracht hat."
    expect(p.locator(".marke-feld")).to_contain_text(satz)
    assert "SSO" not in re.sub("Test-SSO", "", p.locator("main").inner_text())
    assert p.evaluate("document.documentElement.scrollWidth") <= s.breite
    assert satz in s.ctx.request.get(s.basis + "/anmeldung/einrichten.html").text()

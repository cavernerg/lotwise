"""Ergebnis der Neuprüfung nach einem Update (GET /api/status → nachpruefung): ein Hinweis mit Zahlen und Links, ausblendbar,
je Ergebnis nur einmal."""
import json
import re

import pytest
from playwright.sync_api import expect


def test_hinweis_einmal_je_ergebnis(seite):
    s = seite()
    p = s.page
    ergebnis = {"fassung": 3, "zeit": "2026-12-18T09:00:00Z", "berichtigt": 14, "fragen_neu": 21}
    def status(route):
        j = json.loads(route.fetch().text())
        j["nachpruefung"] = dict(ergebnis)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(j))
    p.route(re.compile(r".*/api/status$"), status)
    s.oeffne("#/uebersicht")
    band = p.locator("#baender .neupruefung")
    expect(band).to_contain_text("Nach dem Update geprüft: 14 Buchungen berichtigt, 21 Fragen neu.")
    expect(band.locator("a", has_text="Zu den Fragen")).to_have_attribute("href", re.compile(r"#/belege"))
    expect(p.locator("body")).not_to_contain_text("Nach" + "prüfung")                # das alte Wort taucht nirgends auf
    s.foto("neupruefung", ganz=False)
    band.locator("button", has_text="Ausblenden").click()
    expect(band).to_have_count(0)
    s.oeffne("#/uebersicht")                                                          # dasselbe Ergebnis kommt nicht wieder
    expect(p.locator("#seite h1, #seite h3").first).to_be_visible()
    expect(p.locator("#baender .neupruefung")).to_have_count(0)
    ergebnis.update(zeit="2026-12-19T09:00:00Z", berichtigt=1, fragen_neu=0)        # ein neues Ergebnis zeigt sich wieder
    s.oeffne("#/uebersicht")
    expect(p.locator("#baender .neupruefung")).to_contain_text("1 Buchung berichtigt, 0 Fragen neu.")
    s.sauber()


def test_kurse_werden_geholt(seite):
    """Solange der Server nach dem ersten Import Kurse holt (kurse.nachholen), sagt es der Satz unter dem Wert."""
    s = seite()
    p = s.page
    def status(route):
        j = json.loads(route.fetch().text())
        j["kurse"]["nachholen"] = {"mit_kurs": 40, "gesamt": 60, "laeuft": True}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(j))
    p.route(re.compile(r".*/api/status$"), status)
    s.oeffne("#/uebersicht")
    expect(p.locator(".kurse-holen")).to_have_text("Kurse werden geholt: 40 von 60 Papieren. Bis dahin sind Renditen vorläufig.")
    expect(p.locator("section.ub-stand-wert")).to_have_class(re.compile("vorlaeufig"))
    s.sauber()


def _mit_stoerungen(p, stoerungen):
    def status(route):
        j = json.loads(route.fetch().text())
        j["stoerungen"] = stoerungen
        route.fulfill(status=200, content_type="application/json", body=json.dumps(j))
    p.route(re.compile(r".*/api/status$"), status)


@pytest.mark.parametrize("breite", [1440, 390])
def test_gescheiterte_neupruefung_als_hinweis(seite, breite):
    s = seite(breite)
    p, stoerungen = s.page, []
    _mit_stoerungen(p, stoerungen)
    s.oeffne("#/uebersicht")
    expect(p.locator("#seite h1, #seite h3").first).to_be_visible()
    expect(p.locator("#baender .stoerung")).to_have_count(0)
    stoerungen.append({"konto": "1", "name": "erika", "eigen": True, "art": "neupruefung"})
    s.oeffne("#/uebersicht")
    band = p.locator("#baender .stoerung")
    expect(band).to_contain_text("Die Neuprüfung nach dem Update ist gescheitert.")
    expect(band).to_contain_text("gib dem Betreiber Bescheid")
    expect(band).not_to_contain_text("erika")
    stoerungen.append({"konto": "2", "name": "lena <b>", "eigen": False, "art": "geschlossen"})      # der Verwalter sieht alle
    s.oeffne("#/uebersicht")
    expect(band).to_contain_text("Konto „lena <b>“: Das Depot lässt sich nicht öffnen")
    expect(band).to_contain_text("im Log des Servers")
    s.foto("stoerung", ganz=False)
    s.sauber()


def test_eigenes_depot_nicht_zu_oeffnen(seite):
    s = seite()
    p = s.page
    antwort = {"fehler": {"code": "nicht_geoeffnet", "text": "Dein Depot lässt sich gerade nicht öffnen.", "stoerungen": [
        {"konto": "1", "name": "erika", "eigen": True, "art": "geschlossen"}, {"konto": "2", "name": "lena", "eigen": False, "art": "neupruefung"}]}}
    p.route(re.compile(r".*/api/(?!konto|anmeldung).*"), lambda r: r.fulfill(status=503, content_type="application/json", body=json.dumps(antwort)))
    p.goto(s.basis + "/#/uebersicht")
    expect(p.locator("#seite .fehlerband")).to_contain_text("Dein Depot lässt sich gerade nicht öffnen.")
    expect(p.locator("#baender .stoerung")).to_contain_text("Konto „lena“: Die Neuprüfung")
    expect(p.locator("#baender .stoerung p")).to_have_count(2)                      # das eigene steht schon in der Seite

"""Abspaltung mit Steuerzeile ohne Kurs am Tag: der Server bietet keine Ein-Klick-Antwort, sondern zwei Vorschläge zur Wahl
(Format wie lotwise/einlesen/vorschlaege.py): „Kaufpreis geschätzt aus der Steuer“ (mit Begründung im Hinweis, Kaufpreis
vorbelegt und änderbar) und „eigener Kaufpreis“ (fehlt netto). Beide stehen verständlich da, der zweite fragt den Kaufpreis ab
und nennt dabei keinen Börsenwert, den es nicht gibt. Nur erfundene Daten."""
import json
import re

from playwright.sync_api import expect

from tests.oberflaeche import zwei_depots as Z

MUTTER, KIND = "ZZ00LIND0009", "ZZ00MOEN0006"
HINWEIS1 = ("Belastung am Mutterpapier am Tag einer Abspaltung: Steuer auf die Abspaltung. Geschätzt aus der Steuer: Steuer ÷ 26,375 % "
            "= 960.42 EUR. Ungenau, weil Kirchensteuer, Verlustverrechnung und Freistellungsauftrag die Steuer verändern; den genauen "
            "Wert nennen die Steuerunterlagen.")
HINWEIS2 = "Belastung am Mutterpapier am Tag einer Abspaltung: Steuer auf die Abspaltung. Eigenen Kaufpreis eintragen (z. B. aus den Steuerunterlagen)."


def _buchung(**mehr):
    return {"art": "abspaltung", "isin": KIND, "gegen_isin": MUTTER, "depot": "eigen", "datum": "2026-07-14", "stueck": "30", "steuern": "253.31", **mehr}


VORSCHLAEGE = [
    {"antwort": "andere_art", "titel": "Abspaltung (Steuer darauf), Kaufpreis geschätzt aus der Steuer", "hinweis": HINWEIS1, "fehlt": [],
     "einklick": False, "empfohlen": False, "werte": {"buchung": _buchung(einstand_quelle="steuer", netto="960.42")}},
    {"antwort": "andere_art", "titel": "Abspaltung (Steuer darauf), eigener Kaufpreis", "hinweis": HINWEIS2, "fehlt": ["netto"],
     "einklick": False, "empfohlen": False, "werte": {"buchung": _buchung()}},
]


def test_auswahl_aus_steuerschaetzung_und_eigenem_einstand(browser, tmp_path):
    import muster_server as ms
    from tests.oberflaeche.conftest import Seite
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    pid = Z.frage(env, "eingang_ohne_beleg", isin=KIND, text="Bank hat mehr: Eingang ohne Beleg?",
                  daten={"depot": "eigen", "stichtag": "2026-09-30", "bank": 30, "app": 0})
    gesendet = []

    def liste(route):
        j = json.loads(route.fetch().text())
        for x in j.get("pruefpunkte", []):
            if x["id"] == pid:
                x["vorschlaege"] = VORSCHLAEGE
        route.fulfill(status=200, headers={"Content-Type": "application/json"}, body=json.dumps(j))

    def antwort(route):
        gesendet.append(json.loads(route.request.post_data))
        route.fulfill(status=409, content_type="application/json", body=json.dumps({"fehler": {"code": "konflikt", "text": "Im Test nicht gebucht."}}))

    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            s.page.route(re.compile(r".*/api/pruefliste(\?.*)?$"), liste)
            s.page.route(re.compile(rf".*/api/pruefliste/{pid}$"), antwort)
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            vs = p.locator("#pfall .vorschlag")
            expect(vs).to_have_count(2)
            erst, zweit = vs.nth(0), vs.nth(1)
            expect(p.locator("#pfall .vorschlaege .knopf.haupt")).to_have_count(0)            # keine Ein-Klick-Antwort
            expect(erst.locator("h4")).to_contain_text("geschätzt aus der Steuer")
            expect(erst).to_contain_text("Ungenau, weil Kirchensteuer")                         # Begründung sichtbar
            expect(erst.locator("input[name=netto]")).to_have_value(re.compile(r"960,42"))      # vorbelegt, änderbar
            expect(erst.locator("button")).to_have_text(re.compile(r"^Abspaltung von 30 Stück am 14\.07\.2026 mit 960,42\s€ \(geschätzt\) eintragen$"))
            expect(zweit.locator("h4")).to_contain_text("eigener Kaufpreis")
            expect(zweit).to_contain_text("Eigenen Kaufpreis eintragen")
            expect(zweit.locator("input[name=netto]")).to_have_value("")
            band = p.locator("#pfall .fehlerband")
            knopf = zweit.locator("button.knopf")
            expect(knopf).to_be_disabled()                                                      # bis der Kaufpreis dasteht, mit dem Grund daneben
            expect(zweit.locator("[id=grund-1]")).to_be_visible()
            assert gesendet == []
            zweit.locator("input[name=netto]").fill("1.000,00")
            zweit.locator("button").click()
            expect(band).to_contain_text("Im Test nicht gebucht")
            assert gesendet[0]["antwort"] == "andere_art" and gesendet[0]["werte"]["buchung"]["netto"] in (1000, "1000.00", "1000", 1000.0), gesendet
            s.sauber(erlaubt=("Failed to load resource",))
        finally:
            s.schliessen()

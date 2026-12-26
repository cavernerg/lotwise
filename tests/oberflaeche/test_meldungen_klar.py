"""Einzelne Meldungen: eine zu breite Tabelle zeigt, dass es rechts weitergeht; ein Strich nennt seinen Grund; ohne Verbindung steht
da, was nicht geladen wurde; das Einrichten beginnt mit einem einfachen Satz; ein Handkauf spricht nicht von einem Beleg."""
import json
import re

from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_konto_echt import echter_server  # noqa: F401 (Fixture)


def test_breite_tabelle_zeigt_dass_es_weitergeht(seite):
    s = seite()
    s.page.set_viewport_size({"width": 1100, "height": 900})
    p = s.oeffne("#/kaeufe?g=kauf")
    t = p.locator("#seite .tab-scroll").first
    assert t.evaluate("t => t.scrollWidth > t.clientWidth")
    expect(t).to_have_class(re.compile("rechts-mehr"))
    assert t.evaluate("t => getComputedStyle(t).maskImage") != "none"
    t.evaluate("t => { t.scrollLeft = t.scrollWidth; }")
    expect(t).not_to_have_class(re.compile("rechts-mehr"))
    p.set_viewport_size({"width": 1440, "height": 900})
    expect(p.locator("#seite .tab-scroll").first).not_to_have_class(re.compile("rechts-mehr"))


def test_strich_nennt_den_grund(seite):
    s = seite()

    def ohne_preis(route):
        r = route.fetch()
        j = json.loads(r.text())
        for t in j["tranchen"]:
            if t["isin"] == "ZZ00KRAN0005":
                t["einstand"], t["gebuehren"] = 0, 0
        route.fulfill(status=200, headers={"Content-Type": "application/json", "ETag": '"x"'}, body=json.dumps(j))
    s.page.route(re.compile(r".*/api/depot$"), ohne_preis)
    p = s.oeffne("#/papier/ZZ00KRAN0005")
    expect(p.locator("#standHeute")).to_contain_text("Ohne Kaufpreis gibt es keine Rendite im Jahr.")
    s.sauber()


def test_ohne_verbindung_sagt_was_fehlt(seite):
    s = seite()
    s.page.route(re.compile(r".*/api/pruefliste(/sicher)?$"), lambda r: r.abort())
    p = s.page
    p.goto(s.basis + "/#/belege")
    expect(p.locator("#belegInhalt")).to_contain_text("Die Fragen ließen sich nicht laden. Keine Verbindung.", timeout=20000)
    expect(p.locator("#belegInhalt")).not_to_contain_text("Nichts gespeichert")


def test_einrichten_beginnt_einfach(echter_server, browser):  # noqa: F811
    basis = echter_server[0]
    s = Seite(browser, basis, 390, ersatz=False)
    p = s.page
    p.goto(basis + "/anmeldung/einrichten.html")
    p.locator("#einrichten").wait_for()
    text = p.locator("main").inner_text()
    assert "Log des Containers" not in text and "python -m" not in text, text
    assert "Den Code bekommst du von der Person, die Lotwise installiert hat." in text
    p.locator("summary", has_text="Für Verwalter").click()
    expect(p.locator("details")).to_contain_text("einrichtung code=")
    expect(p.locator("details")).to_contain_text("python -m lotwise konto anlegen")
    s.schliessen()


def test_handkauf_ohne_beleg(seite):
    s = seite()
    r = s.ersatz.echt("/api/buchungen", {"buchung": {"art": "kauf", "isin": "ZZ00KRAN0005", "datum": "2026-11-02", "stueck": 3, "kurs": 20, "kurs_waehrung": "EUR", "netto": 60}})
    k = r["buchung"]["id"]
    p = s.oeffne(f"#/kaeufe?k={k}")
    d = p.locator("#kaufAuszug")
    expect(d.locator(".fehlt")).to_contain_text("Beleg fehlt")
    expect(d).to_contain_text("Der Kauf zählt mit, ist aber nicht belegt.")
    expect(d).not_to_contain_text("frühere Wert")
    expect(d).not_to_contain_text("laut Beleg")
    d.locator("summary", has_text="Weitere Angaben").click()
    expect(d.locator("dt", has_text="Kaufkurs")).to_be_visible()
    s.sauber()


def test_vorabpauschale_sagt_das_vorzeichen(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    p.locator("#einBtn").click()
    p.locator("#formular").get_by_role("button", name="Etwas anderes").click()
    p.locator("#formular .hz-liste button", has_text="Vorab-Steuer auf Fonds").click()
    expect(p.locator("#formular input[name=depot_neu]")).to_be_hidden()        # es gibt Depots: kein Feld und kein Hinweis zum ersten
    h = p.locator("#formular .hilfe:visible").first
    expect(h).to_have_text("Trag die Steuer mit Minus ein, zum Beispiel −3,60.")
    p.fill("#formular input[name=netto]", "−3,60")
    p.locator("#formular input[name=netto]").blur()
    expect(p.locator("#formular .feld.fehler")).to_have_count(0)
    s.sauber()

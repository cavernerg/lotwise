"""Der Rahmen um jede Seite: Leiste, Menü am Namen, Fenster „Hinzufügen“, Bänder, Zeitraum, Weg zu einem Kauf."""
import pytest
from playwright.sync_api import expect


def test_leiste_und_menue_am_namen(seite):
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#nav svg, #tabbar svg")).to_have_count(0)
    expect(p.locator("#nav a[aria-current=page]")).to_have_text("Übersicht")
    assert p.locator(".rail").bounding_box()["width"] == 196
    menue = p.locator("#kontoMenue")
    expect(menue).to_be_hidden()
    p.locator("#kontoBtn").focus()
    p.keyboard.press("Enter")
    expect(menue).to_be_visible()
    expect(menue).not_to_contain_text("Darstellung")                       # hell und dunkel stehen in der Leiste, nicht zweimal
    expect(p.locator(".rail").get_by_role("link", name="Hilfe")).to_be_visible()
    p.keyboard.press("Escape")
    expect(menue).to_be_hidden()
    s.sauber()


def test_hinzufuegen_oeffnet_ein_fenster(seite):
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    dlg = p.locator("#formular")
    p.locator("#einBtn").click()
    expect(dlg.get_by_role("heading", name="Hinzufügen")).to_be_visible()
    expect(dlg.get_by_role("button", name="Belege hochladen")).to_be_visible()
    p.keyboard.press("Escape")
    expect(dlg).to_be_hidden()
    expect(p.locator("#einBtn")).to_be_focused()
    p.locator("h1").click()
    p.keyboard.press("n")
    dlg.get_by_role("button", name="Kauf", exact=True).click()
    expect(p.locator("#formular.eingabe")).to_be_visible()                               # die Eingabe von Hand im selben Fenster
    s.sauber()


@pytest.mark.parametrize("breite", [320, 390])
def test_handy_kopf_und_leiste(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    punkte = p.locator("#tabbar a")
    expect(punkte).to_have_text(["Übersicht", "Papiere", "Dividenden", "Belege" if not p.locator("#tabbar .zahl").count() else
                                 "Belege" + p.locator("#tabbar .zahl").inner_text(), "Mehr"])
    for i in range(5):
        b = punkte.nth(i).bounding_box()
        assert b["height"] >= 54 and b["x"] >= 0 and b["x"] + b["width"] <= breite
    b = p.locator("#einBtn2").bounding_box()
    assert b["height"] >= 44 and b["x"] + b["width"] <= breite
    assert p.locator("#einBtn2").get_attribute("aria-label") == "Hinzufügen"
    expect(p.locator("#glockeBtn2")).to_be_hidden()                                      # nur bei gestörten Benachrichtigungen
    s.sauber()


def test_ein_band_weitere_aufklappbar(seite):
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    p.evaluate("""async () => { const r = await import('/js/ui/rahmen.js');
      r.BAND.offline = true; r.BAND.abgelaufen = true; r.baender(); }""")
    b = p.locator("#baender")
    expect(b).to_contain_text("Deine Anmeldung ist abgelaufen. Deine Eingaben bleiben stehen.")
    expect(b.get_by_role("link", name="Neu anmelden")).to_be_visible()
    expect(b.get_by_text("Keine Verbindung zum Server.")).to_be_hidden()
    b.locator(".band-weitere > summary").click()
    expect(b.get_by_text("Keine Verbindung zum Server.")).to_be_visible()
    expect(b.get_by_role("button", name="Noch einmal verbinden")).to_be_visible()
    expect(p.locator("#einBtn")).to_have_attribute("aria-disabled", "true")                # nur lesen


def test_zeitraum_mit_mehr(seite):
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    w = p.get_by_role("group", name="Zeitraum")
    expect(w.locator("button")).to_have_text(["Seit Kauf", "Dieses Jahr", "12 Monate"])
    mehr = w.locator("select")
    expect(mehr.locator("option:checked")).to_have_text("Mehr …")
    mehr.select_option("3j")
    p.wait_for_function("location.hash.includes('zr=3j')")
    expect(w.locator("select.an option:checked")).to_have_text("3 Jahre")
    expect(w.locator("[aria-pressed=true]")).to_have_count(0)
    w.get_by_role("button", name="Seit Kauf").click()
    p.wait_for_function("!location.hash.includes('zr=')")
    s.sauber()


def test_kauf_oeffnet_auf_der_seite_seines_papiers(seite):
    s = seite(1440)
    p = s.oeffne("#/kaeufe?g=kauf")
    k = p.locator("#seite [data-k]").first.get_attribute("data-k")
    s.oeffne("#/uebersicht")
    p.evaluate("k => { location.hash = '#/kaeufe?k=' + k; }", k)
    p.wait_for_function("k => location.hash.startsWith('#/papier/') && location.hash.includes('k=' + k)", arg=k)
    expect(p.locator("#kaufAuszug")).to_be_visible()
    p.go_back()
    expect(p.locator("h1")).to_have_text("Übersicht")                                      # „Zurück“ überspringt die Umleitung
    s.oeffne("#/uebersicht?k=gibtesnicht")
    expect(p.locator("#toast")).to_contain_text("Diesen Kauf gibt es nicht mehr.")
    expect(p.locator("h1")).to_have_text("Papiere")
    assert "k=" not in p.url
    s.sauber()


def test_hilfe_nennt_jeden_punkt_der_leiste(seite):
    s = seite(1440)
    p = s.oeffne("#/hilfe")
    zeilen = p.locator(".hilfeseite dl.wo").first
    expect(zeilen.locator("dt")).to_have_text(["Übersicht", "Papiere", "Charts", "Dividenden & Zinsen", "Konten", "Belege", "Einstellungen"])
    assert all(len(t) > 20 for t in zeilen.locator("dd").all_inner_texts())
    s.sauber()


def test_eingabe_am_handy_bleibt_im_fenster(seite):
    s = seite(390)
    p = s.oeffne("#/uebersicht")
    p.locator("#einBtn2").click()
    p.locator("#formular").get_by_role("button", name="Kauf", exact=True).click()
    dlg = p.locator("#formular.eingabe")
    expect(dlg).to_be_visible()
    assert dlg.evaluate("d => d.scrollWidth <= d.clientWidth && [...d.querySelectorAll('.feld')].every(f => f.getBoundingClientRect().right <= innerWidth)")


def test_linienende_beschriftung_nicht_abgeschnitten(seite):
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    assert p.locator(".diagramm text.ende").evaluate_all("l => l.length >= 2 && l.every(t => t.getBoundingClientRect().right <= t.closest('.diagramm').getBoundingClientRect().right + 1)")


@pytest.mark.parametrize("breite,ort", [(1440, ".rail"), (390, ".mobilkopf")])
def test_logo_fuehrt_zur_uebersicht(seite, breite, ort):
    """Ein echter Link, mit Maus und Tastatur; „Beispiel“ mit seiner Erklärung steht daneben. Auf der Übersicht lädt er nichts neu."""
    s = seite(breite)
    p = s.oeffne("#/ertraege")
    logo = p.locator(f"{ort} .marke").get_by_role("link", name="Lotwise, zur Übersicht", exact=True)
    expect(logo).to_have_text("Lotwise")
    assert logo.evaluate("a => getComputedStyle(a).textDecorationLine") == "none"
    if breite == 390:
        assert logo.bounding_box()["height"] >= 44
    logo.click()
    expect(p.locator("#seite h1")).to_have_text("Übersicht")
    s.oeffne("#/ertraege")
    p.locator("body").press("Tab")                                                       # „Zum Inhalt“, danach das Logo
    p.keyboard.press("Tab")
    expect(logo).to_be_focused()
    assert logo.evaluate("a => getComputedStyle(a).outlineStyle") == "solid"
    p.keyboard.press("Enter")
    expect(p.locator("#seite h1")).to_have_text("Übersicht")
    s.ruhig()
    # die übrigen Seiten holt Lotwise im Hintergrund voraus; dies ist die letzte Datei davon
    p.wait_for_function("() => performance.getEntriesByType('resource').some(r => r.name.endsWith('/durchsicht.js') && r.responseEnd)")
    anfragen = []
    p.on("request", lambda r: anfragen.append(r.url))
    p.evaluate("() => { performance.clearMarks(); scrollTo(0, 400); }")
    logo.click()
    p.wait_for_function("() => scrollY === 0")
    p.wait_for_timeout(200)
    assert anfragen == [] and p.evaluate("performance.getEntriesByName('lotwise:gezeichnet').length") == 0
    s.sauber()

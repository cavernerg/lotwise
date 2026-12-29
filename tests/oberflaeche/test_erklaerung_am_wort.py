"""Erklärung am Wort: Das gepunktete Wort selbst erklärt sich, schon beim Darüberfahren; Finger, Tastatur, Escape, Tippen daneben."""
import pytest
from playwright.sync_api import expect

BLASE = "#erkl-blase"


def im_bild(p, breite):
    b = p.locator(BLASE).bounding_box()
    hoehe = p.evaluate("innerHeight")
    assert b["x"] >= 0 and b["x"] + b["width"] <= breite and b["y"] >= 0 and b["y"] + b["height"] <= hoehe, b


def wort(p, text):
    return p.locator("#seite .erkl > .wort", has_text=text).first


def test_maus_ohne_klick(seite):
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    expect(p.locator(".erkl-z")).to_have_count(0)                                       # kein Fragezeichen mehr
    w, blase = wort(p, "Investiertes Kapital"), p.locator(BLASE)
    w.hover()
    expect(blase).to_be_visible()
    expect(blase).to_contain_text("für Käufe ausgegeben")
    im_bild(p, 1440)
    blase.hover()                                                                      # auf die Blase fahren lässt sie stehen
    p.wait_for_timeout(400)
    expect(blase).to_be_visible()
    p.locator("h1").hover()
    expect(blase).to_be_hidden()
    w.click()                                                                          # Klick hält fest
    p.locator("h1").hover()
    p.wait_for_timeout(400)
    expect(blase).to_be_visible()
    p.locator("h1").click()
    expect(blase).to_be_hidden()
    s.sauber()


def test_ruhende_maus_oeffnet_nichts(seite):
    """Schiebt eine neue Seite oder das Rollen ein Wort unter die ruhende Maus, wollte niemand die Erklärung: Sie läge über dem, wohin man
    gerade gesprungen ist. Erst wenn sich die Maus dort bewegt, geht sie auf."""
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    w, blase = wort(p, "Investiertes Kapital"), p.locator(BLASE)
    w.scroll_into_view_if_needed()
    oben, k = p.evaluate("scrollY"), w.bounding_box()
    x, y = k["x"] + k["width"] / 2, k["y"] + k["height"] / 2
    p.evaluate("location.hash = '#/einstellungen'")
    p.locator("#seite h1", has_text="Einstellungen").wait_for()
    s.ruhig()
    p.mouse.move(x, y)
    p.keyboard.press("Escape")
    p.evaluate("location.hash = '#/uebersicht'")
    w.wait_for()
    s.ruhig()
    p.evaluate("y => scrollTo(0, y)", oben)
    p.wait_for_function("([x, y]) => document.elementFromPoint(x, y)?.closest('.wort')", arg=[x, y])
    p.wait_for_timeout(600)
    expect(blase).to_be_hidden()
    p.mouse.move(x + 3, y)
    expect(blase).to_be_visible()
    expect(blase).to_contain_text("für Käufe ausgegeben")
    s.sauber()


def test_offene_erklaerung_bleibt_wenn_die_seite_neu_zeichnet(seite):
    """Im Hintergrund kommen neue Daten, und dieselbe Seite baut sich neu auf: Wer gerade liest, liest weiter; eine andere Seite schließt."""
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    w, blase = wort(p, "Investiertes Kapital"), p.locator(BLASE)
    neu_zeichnen = "() => { document.querySelector('#seite h1').dataset.alt = '1'; dispatchEvent(new HashChangeEvent('hashchange')); }"
    for festhalten in (True, False):
        w.click() if festhalten else w.hover()
        expect(blase).to_be_visible()
        p.evaluate(neu_zeichnen)
        expect(p.locator("#seite h1[data-alt]")).to_have_count(0)
        p.wait_for_timeout(400)
        expect(blase).to_be_visible()
        expect(blase).to_contain_text("für Käufe ausgegeben")
        expect(w).to_have_attribute("aria-expanded", str(festhalten).lower())
        p.locator("h1").click()
        expect(blase).to_be_hidden()
    w.click()
    p.evaluate("location.hash = '#/hilfe'")
    p.locator("#seite h1", has_text="Hilfe").wait_for()
    expect(blase).to_be_hidden()
    s.sauber()


def test_mit_esc_geschlossen_bleibt_zu_wenn_die_seite_neu_zeichnet(seite):
    """Beim Neuzeichnen kommt der Fokus auf das Wort zurück. Wer die Erklärung mit Esc geschlossen hat, bekommt sie davon nicht wieder vor
    die Knöpfe gelegt; wer selbst wieder hingeht, schon."""
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    w, blase = wort(p, "Investiertes Kapital"), p.locator(BLASE)
    for oeffnen in (w.focus, w.click):
        oeffnen()
        expect(blase).to_be_visible()
        p.keyboard.press("Escape")
        expect(blase).to_be_hidden()
        p.mouse.move(2, 2)
        p.evaluate("() => { document.querySelector('#seite h1').dataset.alt = '1'; dispatchEvent(new HashChangeEvent('hashchange')); }")
        expect(p.locator("#seite h1[data-alt]")).to_have_count(0)
        expect(w).to_be_focused()
        p.wait_for_timeout(500)                                                          # so lange sucht die Seite nach dem Platz des Fokus
        expect(blase).to_be_hidden()
    p.keyboard.press("Tab")
    p.keyboard.press("Shift+Tab")
    expect(w).to_be_focused()
    expect(blase).to_be_visible()
    s.sauber()


def test_tastatur(seite):
    s = seite(1440)
    p = s.oeffne("#/uebersicht")
    w, blase = wort(p, "Investiertes Kapital"), p.locator(BLASE)
    expect(w).to_have_attribute("role", "button")
    assert len(w.evaluate("e => document.getElementById(e.getAttribute('aria-describedby')).textContent")) > 20
    w.focus()
    expect(blase).to_be_visible()
    p.keyboard.press("Enter")
    expect(w).to_have_attribute("aria-expanded", "true")
    p.keyboard.press("Escape")
    expect(blase).to_be_hidden()
    p.keyboard.press("Tab")
    w.focus()
    expect(blase).to_be_visible()
    p.keyboard.press("Tab")                                                             # Weitergehen schließt
    expect(w).to_have_attribute("aria-expanded", "false")
    s.sauber()


def test_finger(seite):
    s = seite(390)
    p = s.oeffne("#/uebersicht")
    w, blase = wort(p, "Investiertes Kapital"), p.locator(BLASE)
    w.tap()
    expect(blase).to_be_visible()
    im_bild(p, 390)
    w.tap()
    expect(blase).to_be_hidden()
    w.tap()
    expect(blase).to_be_visible()
    p.locator("#tabbar a").nth(1).tap()                                                  # daneben: schließt, der Verweis wirkt zugleich
    expect(blase).to_be_hidden()
    expect(p.locator("h1")).to_have_text("Papiere")
    s.sauber()


def test_unterer_rand_und_rollen(seite):
    s = seite(390)
    p = s.oeffne("#/uebersicht")
    w, blase = wort(p, "Investiertes Kapital"), p.locator(BLASE)
    w.evaluate("e => scrollTo(0, e.getBoundingClientRect().bottom + scrollY - innerHeight + 60)")
    w.focus()
    expect(blase).to_be_visible()
    im_bild(p, 390)
    p.evaluate("scrollBy(0, innerHeight * 2)")                                          # das Wort verlässt den Schirm
    expect(blase).to_be_hidden()
    s.sauber()


def test_im_auszug_schliesst_escape_zuerst_nur_die_blase(seite):
    s = seite(1440)
    p = s.oeffne("#/kaeufe?g=kauf")
    p.locator("#seite tr.klick").first.click()
    fenster = p.locator("#kaufAuszug")
    expect(fenster).to_be_visible()
    fenster.locator("summary", has_text="Weitere Angaben").click()
    fenster.locator(".erkl > .wort").first.focus()
    blase = p.locator(BLASE)
    expect(blase).to_be_visible()
    p.keyboard.press("Escape")
    expect(blase).to_be_hidden()
    expect(fenster).to_be_visible()
    p.keyboard.press("Escape")
    expect(fenster).to_be_hidden()
    s.sauber()


def test_spaltenkopf_erklaert_und_sortiert(seite):
    s = seite(1440)
    p = s.oeffne("#/kaeufe")
    k = p.locator("#seite thead button.wort-an").nth(1)
    k.hover()
    expect(p.locator(BLASE)).to_be_visible()
    vorher = p.url
    k.click()
    p.wait_for_function("alt => location.href !== alt", arg=vorher)                      # der Klick sortiert, die Blase bleibt nicht hängen
    assert p.locator("#seite thead button.wort-an").nth(1).get_attribute("aria-describedby")
    s.sauber()


@pytest.mark.parametrize("adresse, feld", [("#/umsaetze?uf=a%3Dliste", "#umsSuche"), ("#/belege?t=alle", "#bsuche")])
def test_suchfeld_erklaert_nicht_beim_tippen(seite_konto, adresse, feld):
    """Nach jeder Tipppause ersetzt die Suche ihr Feld und setzt den Fokus darauf: Das ist kein neuer Besuch, die Erklärung läge über den
    Treffern. Mit der Tabulatortaste erklärt sich das Feld weiter, bis man tippt."""
    s = seite_konto(1440)
    p = s.oeffne(adresse)
    blase = p.locator(BLASE)
    p.locator(feld).click()
    p.locator(feld).press_sequentially("Div", delay=20)
    p.wait_for_function("s => new URL(location.href).hash.includes(s)", arg="Div")
    s.ruhig()
    expect(p.locator(feld)).to_be_focused()
    expect(blase).to_be_hidden()
    p.locator("h1").click()
    p.locator(feld).focus()                  # zurück mit der Tabulatortaste
    p.keyboard.press("Shift+Tab")
    p.keyboard.press("Tab")
    expect(p.locator(feld)).to_be_focused()
    expect(blase).to_be_visible()
    p.keyboard.press("End")                  # mit Tab gekommen ist der alte Suchtext markiert
    p.keyboard.type("x")
    expect(blase).to_be_hidden()
    p.wait_for_function("s => new URL(location.href).hash.includes(s)", arg="Divx")
    s.ruhig()
    expect(blase).to_be_hidden()
    s.sauber()

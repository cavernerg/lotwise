"""Erklärung am Wort: Das gepunktete Wort selbst erklärt sich, schon beim Darüberfahren; Finger, Tastatur, Escape, Tippen daneben."""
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

"""Knopf „Nach oben“: einmal im Rahmen für alle Seiten. Er erscheint erst nach gut einer Bildschirmhöhe, bringt ganz nach oben und
setzt den Fokus auf die Seitenüberschrift; er verdeckt weder Leiste noch Meldung und fehlt, solange ein Fenster offen ist."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.oberflaeche
LANG = ["#/kaeufe?g=kauf", "#/belege?t=alle", "#/einstellungen/papiere"]


def _knopf(p):
    return p.get_by_role("button", name="Nach oben")


def _scrolle(p, anteil):
    """Um einen Anteil der Bildschirmhöhe; die Seite ist mit Absicht unabhängig von den Musterdaten lang genug."""
    p.evaluate("""a => { document.getElementById('seite').style.minHeight = innerHeight * 4 + 'px'; scrollTo(0, innerHeight * a); }""", anteil)


def _oben(p):
    for _ in range(100):                                                         # wait_for_function verbietet die CSP der App
        if p.evaluate("scrollY") == 0:
            break
        p.wait_for_timeout(50)
    assert p.evaluate("scrollY") == 0
    expect(p.locator("#seite h1")).to_be_focused()


@pytest.mark.parametrize("breite", [1440, 390])
def test_erscheint_auf_langen_seiten_und_bringt_nach_oben(seite, breite):
    s = seite(breite=breite)
    for adresse in LANG:
        p = s.oeffne(adresse)
        s.ruhig()
        expect(_knopf(p)).to_have_count(0)
        _scrolle(p, .6)
        p.wait_for_timeout(200)
        expect(_knopf(p)).to_have_count(0)                                       # noch keine Bildschirmhöhe
        _scrolle(p, 1.5)
        k = _knopf(p)
        expect(k).to_be_visible()
        assert k.get_attribute("title") == "Nach oben"
        r = k.bounding_box()
        assert r["width"] == r["height"] >= 44 and r["x"] + r["width"] <= breite
        assert breite - r["x"] - r["width"] < 40                                  # rechts unten
        if breite == 390:
            assert r["y"] + r["height"] <= p.locator("#tabbar").bounding_box()["y"]
        k.click()
        _oben(p)
        expect(_knopf(p)).to_have_count(0)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_am_ende_der_seite_verdeckt_er_nichts(seite, breite):
    s = seite(breite=breite)
    p = s.oeffne("#/kaeufe?g=kauf")
    s.ruhig()
    _scrolle(p, 99)
    expect(_knopf(p)).to_be_visible()
    unten = p.locator("#seite").bounding_box()
    assert unten["y"] + unten["height"] <= _knopf(p).bounding_box()["y"]
    s.sauber()


def test_kurze_seite_hat_keinen(seite):
    s = seite()
    p = s.oeffne("#/konto")
    s.ruhig()
    assert p.evaluate("document.documentElement.scrollHeight <= innerHeight * 2")
    p.evaluate("scrollTo(0, 99999)")
    p.wait_for_timeout(200)
    expect(_knopf(p)).to_have_count(0)
    s.sauber()


def test_mit_der_tastatur(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    s.ruhig()
    _scrolle(p, 2)
    expect(_knopf(p)).to_be_visible()
    p.locator("#seite :is(a[href],button,[tabindex='0']):visible").last.evaluate("e => e.focus({ preventScroll: true })")
    p.keyboard.press("Tab")                                                       # gleich nach dem Inhalt der Seite
    expect(_knopf(p)).to_be_focused()
    p.keyboard.press("Enter")
    _oben(p)
    s.sauber()


def test_nicht_ueber_fenster_meldung_und_auswahl(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    s.ruhig()
    _scrolle(p, 2)
    expect(_knopf(p)).to_be_visible()
    p.keyboard.press("n")
    p.locator("#formular[open]").wait_for()
    expect(p.locator("#nachOben")).to_be_hidden()
    p.keyboard.press("Escape")
    p.keyboard.press("Escape")
    expect(p.locator("#formular[open]")).to_have_count(0)
    expect(p.locator("#nachOben")).to_be_visible()
    p.evaluate("document.getElementById('toast').hidden = false")
    expect(p.locator("#nachOben")).to_be_hidden()
    p.evaluate("document.getElementById('toast').hidden = true")
    expect(p.locator("#nachOben")).to_be_visible()
    p.evaluate("document.querySelector('#seite tbody tr.klick').click()")
    p.locator("#kaufAuszug").wait_for()
    s.ruhig()
    _scrolle(p, 2)
    expect(p.locator("#nachOben")).to_be_visible()                               # der aufgeklappte Kauf ist kein Fenster
    p = s.oeffne("#/kaeufe?g=kauf")                                              # der Kauf lag auf der Seite seines Papiers
    p.locator("#seite tbody input[type=checkbox]").first.evaluate("e => e.click()")
    p.locator(".auswahl").wait_for()
    p.evaluate("scrollTo(0, 0)")
    p.evaluate("document.getElementById('seite').style.minHeight = innerHeight * 4 + 'px'; scrollTo(0, innerHeight * 1.2)")
    expect(p.locator("#nachOben")).to_be_visible()
    k, a = p.locator("#nachOben").bounding_box(), p.locator(".auswahl").bounding_box()
    assert k["y"] + k["height"] <= a["y"] or k["y"] >= a["y"] + a["height"] or k["x"] >= a["x"] + a["width"]
    s.sauber()


@pytest.mark.parametrize("weniger", ["reduce", "no-preference"])
def test_kein_gleiten_bei_weniger_bewegung(seite, weniger):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    s.ruhig()
    p.emulate_media(reduced_motion=weniger)
    _scrolle(p, 3)
    expect(_knopf(p)).to_be_visible()
    sofort = p.evaluate("() => { document.getElementById('nachOben').click(); return scrollY === 0; }")
    assert sofort == (weniger == "reduce")
    _oben(p)
    s.sauber()

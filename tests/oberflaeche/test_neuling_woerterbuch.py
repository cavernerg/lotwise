"""Fachwörter erklären sich selbst: ein Wort aus dem Wörterbuch (T.woerter) ist unaufdringlich unterstrichen und zeigt seine
Erklärung beim Darüberfahren, beim Fokus mit der Tastatur und beim Antippen; dasselbe Wort hat überall dieselbe Erklärung."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.neuling import SEITEN

BLASE = ".erkl-blase"


def _wort(p, text, wo="#seite"):
    return p.locator(f"{wo} .begriff", has_text=re.compile(f"^{text}$")).first


def test_darueberfahren_nennt_den_fachbegriff(seite):
    p = seite().oeffne("#/kaeufe")
    w = _wort(p, "Kaufpreis")
    expect(w).to_be_visible()
    assert "dotted" in w.evaluate("e => getComputedStyle(e).textDecorationLine + getComputedStyle(e).textDecorationStyle")
    w.hover()
    expect(p.locator(BLASE)).to_contain_text("was du für diese Stücke bezahlt hast, mit Gebühren")
    expect(p.locator(BLASE)).to_contain_text("Einstandswert")
    p.mouse.move(2, 2)
    expect(p.locator(BLASE)).to_be_hidden()


def test_tastatur_zeigt_und_esc_schliesst(seite):
    p = seite().oeffne("#/kaeufe")
    w = _wort(p, "Kaufpreis")
    w.focus()
    expect(p.locator(BLASE)).to_contain_text("Einstandswert")
    assert p.evaluate("document.getElementById(document.activeElement.getAttribute('aria-describedby')).textContent").startswith("Kaufpreis")
    p.keyboard.press("Escape")
    expect(p.locator(BLASE)).to_be_hidden()
    p.keyboard.press("Enter")
    expect(p.locator(BLASE)).to_be_visible()
    expect(p.locator(BLASE)).to_contain_text("Einstandswert")


def test_antippen_am_handy_haelt_offen_bis_man_woanders_tippt(seite):
    s = seite(390)
    p = s.oeffne("#/belege")
    w = _wort(p, "Kaufpreis")
    w.scroll_into_view_if_needed()
    w.tap()
    expect(p.locator(BLASE)).to_contain_text("Einstandswert")
    box = p.locator(BLASE).bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    p.locator("#seite h1").tap()
    expect(p.locator(BLASE)).to_be_hidden()
    s.sauber()


def test_im_aufgeklappten_kauf(seite):
    p = seite().oeffne("#/kaeufe?k=10")
    w = _wort(p, "Kaufpreis", "#kaufAuszug")
    w.hover()
    expect(p.locator(BLASE)).to_contain_text("Einstandswert")


@pytest.mark.parametrize("breite", [1440, 390])
def test_ueberall_einheitlich_und_nie_in_knoepfen(seite, breite):
    """Je Abschnitt ein Wort nur einmal, nie in Knöpfen oder Verweisen (dort hieße Antippen etwas anderes)."""
    s, gesehen = seite(breite), 0
    for adresse in SEITEN:
        p = s.oeffne(adresse)
        gesehen += p.locator(".begriff").count()
        assert p.locator("a .begriff, button .begriff, summary .begriff, option .begriff").count() == 0, adresse
        fehler = p.evaluate("""() => [...document.querySelectorAll('.begriff')].filter(b => !b.dataset.wort || b.tabIndex !== 0).map(b => b.textContent)""")
        assert fehler == [], (adresse, fehler)
        s.sauber()
    assert gesehen >= 12

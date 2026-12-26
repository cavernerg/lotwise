"""Sonne und Mond in der Leiste und unter „Mehr“: Maus und Tastatur, Stand nach dem Neuladen, Gleichstand mit „Darstellung“,
„Wie das Gerät“, Kontrast des gewählten Knopfs, kein Aufblitzen beim Laden."""
import re

import pytest
from playwright.sync_api import expect

from tests.test_farben import kontrast

BREITEN = pytest.mark.parametrize("breite", [1440, 390])
FOLGT = ", folgt dem Gerät"


def _oeffnen(s):
    p = s.oeffne("#/mehr" if s.breite < 500 else "#/belege")
    return p, _wahl(s)


def _wahl(s):
    ort = s.page.locator("#seite .hell-dunkel" if s.breite < 500 else "#hellDunkel .hell-dunkel")
    return {w: ort.locator(f"[data-ansicht={w}]") for w in ("hell", "dunkel")}


def _steht(s, wahl, an, folgt=False):
    for w, name in (("hell", "Helle Ansicht"), ("dunkel", "Dunkle Ansicht")):
        expect(wahl[w]).to_have_attribute("aria-pressed", str(w == an).lower())
        for merkmal in ("title", "aria-label"):
            expect(wahl[w]).to_have_attribute(merkmal, name + (FOLGT if folgt and w == an else ""))
    assert s.page.evaluate("getComputedStyle(document.body).colorScheme || 1") and _dunkel(s.page) == (an == "dunkel")


def _dunkel(p):
    r, g, b = map(int, re.findall(r"\d+", p.evaluate("getComputedStyle(document.documentElement).backgroundColor + getComputedStyle(document.body).backgroundColor"))[-3:])
    return r + g + b < 380


@BREITEN
def test_maus_tastatur_neuladen(seite, breite):
    s = seite(breite)
    p, wahl = _oeffnen(s)
    _steht(s, wahl, "hell", folgt=True)
    for k in wahl.values():
        assert k.inner_text().strip() == "" and k.locator("svg").count() == 1
        kasten = k.bounding_box()
        assert kasten["width"] >= 44 and kasten["height"] >= 44
    wahl["dunkel"].click()
    _steht(s, wahl, "dunkel")
    p.reload()
    s.ruhig()
    _steht(s, wahl, "dunkel")
    p.keyboard.press("Tab")                                        # ab jetzt zeigt der Browser den Fokus
    wahl["dunkel"].focus()
    p.keyboard.press("Shift+Tab")
    expect(wahl["hell"]).to_be_focused()
    assert wahl["hell"].evaluate("n => getComputedStyle(n).outlineStyle !== 'none' && parseFloat(getComputedStyle(n).outlineWidth) >= 2")
    p.keyboard.press("Enter")
    _steht(s, wahl, "hell")
    expect(wahl["hell"]).to_be_focused()                           # neu gezeichnet, Fokus bleibt
    p.keyboard.press("Tab")
    p.keyboard.press("Space")
    _steht(s, wahl, "dunkel")
    expect(wahl["dunkel"]).to_be_focused()
    s.sauber()


@pytest.mark.parametrize("schema", ["light", "dark"])
def test_gleichstand_mit_darstellung(seite, schema):
    s = seite(1440, schema)
    p = s.oeffne("#/einstellungen/darstellung")
    wahl, geraet = _wahl(s), "dunkel" if schema == "dark" else "hell"
    expect(p.locator("#thema-system")).to_be_checked()
    _steht(s, wahl, geraet, folgt=True)
    wahl[geraet].click()                                           # auch das schon Geltende festsetzen
    expect(p.locator(f"#thema-{geraet}")).to_be_checked()
    _steht(s, wahl, geraet)
    for w in ("dunkel", "hell"):
        wahl[w].click()
        expect(p.locator(f"#thema-{w}")).to_be_checked()
        _steht(s, wahl, w)
    for w in ("dunkel", "hell"):
        p.locator(f"#thema-{w}").check()
        _steht(s, wahl, w)
    p.locator("#thema-system").check()
    _steht(s, wahl, geraet, folgt=True)
    anders = "light" if schema == "dark" else "dark"
    p.emulate_media(color_scheme=anders)                           # das Gerät wechselt, während die Seite offen ist
    _steht(s, wahl, "dunkel" if anders == "dark" else "hell", folgt=True)
    s.sauber()


@BREITEN
@pytest.mark.parametrize("w", ["hell", "dunkel"])
def test_gewaehlter_knopf_ist_zu_erkennen(seite, breite, w):
    s = seite(breite)
    p, wahl = _oeffnen(s)
    wahl[w].click()
    p.mouse.move(0, 0)
    hexe = """n => { const c = getComputedStyle(n), h = f => '#' + f.match(/\\d+/g).slice(0, 3).map(x => (+x).toString(16).padStart(2, '0')).join('');
      return { rand: h(c.borderTopColor), grund: h(c.backgroundColor), zeichen: h(c.color), breite: parseFloat(c.borderTopWidth), umfeld: getComputedStyle(document.documentElement).getPropertyValue('--durchschlag').trim() }; }"""
    f = wahl[w].evaluate(hexe)
    assert f["breite"] >= 1 and kontrast(f["zeichen"], f["grund"]) >= 4.5 and kontrast(f["rand"], f["umfeld"]) >= 3 and kontrast(f["rand"], f["grund"]) >= 3, f
    andere = wahl["hell" if w == "dunkel" else "dunkel"].evaluate(hexe)
    assert kontrast(andere["zeichen"], f["umfeld"]) >= 4.5, andere
    assert wahl["hell" if w == "dunkel" else "dunkel"].evaluate("n => getComputedStyle(n).borderTopColor") == "rgba(0, 0, 0, 0)"


def test_kein_aufblitzen_beim_laden(seite):
    """Die gewählte Ansicht steht fest, ehe der Rumpf der Seite gelesen ist, nicht erst mit den Modulen."""
    s = seite()
    p = s.page
    p.add_init_script("""new MutationObserver((_, o) => { if (document.body) { window.BEIM_RUMPF = document.documentElement.dataset.theme || ''; o.disconnect(); } })
      .observe(document, { childList: true, subtree: true });""")
    s.oeffne("#/belege")
    assert p.evaluate("BEIM_RUMPF") == ""
    _wahl(s)["dunkel"].click()
    p.reload()
    s.ruhig()
    assert p.evaluate("BEIM_RUMPF") == "dark"
    s.sauber()


@pytest.mark.parametrize("breite", [390, 320])
def test_handy_nur_unter_mehr(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/mehr")
    expect(p.locator(".hell-dunkel:visible")).to_have_count(1)
    konto = p.get_by_role("link", name="Mein Konto, angemeldet als Erika")
    expect(konto).to_have_count(1)
    expect(konto.locator("svg")).to_be_visible()
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 320])
def test_langer_name_bleibt_in_seiner_zeile(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/mehr" if breite < 500 else "#/belege")
    p.evaluate("""async () => { (await import('/js/ui/rahmen.js')).KONTO.name = 'Erika-Mustername-' + 'lang'.repeat(12);
      dispatchEvent(new Event('lotwise:glocke')); dispatchEvent(new Event('lotwise:thema')); }""")
    k = p.locator("#kontoBtn" if breite > 500 else "#mehrKonto a").first
    expect(k).to_contain_text("langlang")
    assert k.bounding_box()["height"] <= 48 and k.locator("svg").bounding_box()["width"] == 20
    assert k.locator(".konto-name").evaluate("n => n.scrollWidth > n.clientWidth && getComputedStyle(n).textOverflow === 'ellipsis'")
    s.sauber()

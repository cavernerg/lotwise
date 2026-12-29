"""Hinweise im Inhalt: genau zwei Formen (ui/bausteine.js). (a) Etwas fehlt: gelbes Wort, ein Satz mit der Folge, dahinter der Weg.
(b) Etwas ist geschehen oder gestört: blauer Kasten mit Zeichen, Satz, Knopf."""
import pytest
from playwright.sync_api import expect

from tests.oberflaeche.seiten import SEITEN
from tests.oberflaeche.test_ohne_kaufpreis import OHNE, neu   # noqa: F401 (neu ist eine Fixture)

ANSICHT = pytest.mark.parametrize("breite,schema", [(1440, "light"), (1440, "dark"), (390, "light"), (390, "dark")])
FORM = """() => {
  const aus = [], sichtbar = n => n.checkVisibility();
  for (const n of [...document.querySelectorAll('#seite .fehlt')].filter(sichtbar)) {
    const t = n.textContent.slice(0, 50), wege = [...n.querySelectorAll('a[href],button:not(.erkl)')], p = n.querySelector('p');
    if (!p || p.firstElementChild?.tagName !== 'MARK') aus.push('gelbes Wort nicht vorn: ' + t);
    if (!wege.length || wege.length > 2) aus.push(wege.length + ' Wege: ' + t);
    if (n.querySelector('.haupt')) aus.push('Hauptknopf im Hinweis: ' + t);
    if (wege.some(w => !(p.compareDocumentPosition(w) & Node.DOCUMENT_POSITION_FOLLOWING))) aus.push('Weg nicht hinter dem Satz: ' + t);
    if (wege.some(w => w.tagName === 'A' && w.matches('.knopf'))) aus.push('Verweis sieht aus wie ein Knopf: ' + t);
  }
  for (const n of [...document.querySelectorAll('#seite .hinweis')].filter(sichtbar)) {
    const t = n.textContent.slice(0, 50);
    if (!n.firstElementChild.matches('.haken[aria-label]')) aus.push('Zeichen fehlt: ' + t);
    if (!n.getAttribute('role')) aus.push('keine Rolle: ' + t);
    if (n.querySelectorAll('.knopfreihe>*').length > 2) aus.push('mehr als zwei Wege: ' + t);
  }
  return aus; }"""


@pytest.mark.frist(300)
@pytest.mark.parametrize("breite", [1440, 390])
def test_genau_zwei_formen_auf_jeder_seite(seite_konto, breite):
    s = seite_konto(breite)
    schlecht = []
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        schlecht += [(name, x) for x in p.evaluate(FORM)]
    assert schlecht == []
    s.sauber()


@ANSICHT
def test_fehlender_kaufpreis_sieht_ueberall_gleich_aus(neu, breite, schema):
    """Papierseite und aufgeklappter Kauf sagen dasselbe mit demselben Wort und derselben Folge; der Weg führt zum Fenster."""
    s = neu(breite)
    s.page.emulate_media(color_scheme=schema)
    p = s.oeffne(f"#/papier/{OHNE}")
    oben = p.locator("#ohneKaufpreis.fehlt")
    expect(oben.locator("mark [role=button]")).to_have_text("Kaufpreis fehlt")
    expect(oben).to_contain_text("Der Wert zählt mit, Gewinn und Rendite nicht.")
    oben.get_by_role("link", name="Kaufpreis eintragen").focus()
    p.keyboard.press("Enter")
    p.locator("#kaufAuszug").wait_for()
    kauf = p.locator("#kaufAuszug .fehlt", has_text="Kaufpreis fehlt")
    expect(kauf.locator("mark [role=button]")).to_have_text("Kaufpreis fehlt")
    expect(kauf).to_contain_text("Der Wert zählt mit, Gewinn und Rendite nicht.")
    farbe = "n => { const c = getComputedStyle(n); return [c.backgroundColor, c.color, c.fontSize]; }"
    assert oben.locator("mark").evaluate(farbe) == kauf.locator("mark").evaluate(farbe)
    weg = kauf.get_by_role("button", name="Kaufpreis eintragen")
    if breite < 500:
        assert weg.bounding_box()["height"] >= 44
    weg.focus()
    p.keyboard.press("Enter")
    expect(p.locator("#formular[open]")).to_contain_text("Kaufpreis")
    s.sauber()


def test_hinweise_auch_mit_verborgenen_betraegen(neu):
    s = neu()
    s.oeffne().locator("#verbergenBtn").click()
    p = s.oeffne(f"#/papier/{OHNE}")
    expect(p.locator("#ohneKaufpreis")).to_contain_text("Kaufpreis fehlt")
    assert p.evaluate(FORM) == []
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_nicht_eingetragener_proxy_steht_bei_den_nutzern(seite, breite):
    s = seite(breite)
    fehlt = [True]
    s.page.route("**/api/konten", lambda r: r.fulfill(json={"konten": [s.ersatz.konto], "anzahl": 1, "lokal_aus": False, "proxy_fehlt": fehlt[0]}))
    p = s.oeffne("#/konten")
    expect(p.locator("#seite .hinweis.proxy-fehlt")).to_contain_text("LOTWISE_PROXY")
    assert p.evaluate(FORM) == []
    fehlt[0] = False
    p.reload()
    expect(p.locator("#h-nutzerliste")).to_be_visible()
    expect(p.locator("#seite .hinweis.proxy-fehlt")).to_have_count(0)
    s.sauber()

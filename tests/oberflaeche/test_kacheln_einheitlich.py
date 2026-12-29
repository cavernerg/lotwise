"""Dieselben Kleinigkeiten auf jeder Seite (docs/gestaltung.md, „Überall gleich“): Ränder, Bänder, Beschriftungen und Ladezustand der Kacheln.
Was in einer Kachel liegen muss, prüft test_kacheln.py; hier geht es darum, dass es überall gleich aussieht."""
import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import groesse, unterwegs
from tests.oberflaeche.seiten import SEITEN
from tests.oberflaeche.test_handy_links import ZU_KLEIN
from tests.oberflaeche.test_schmal import MESSTEXT


@pytest.fixture
def server(server_mit_konto):
    return server_mit_konto


# Was aus seiner Kachel ragt oder an ihrem Rand nicht bündig ist
RAENDER = """() => {
  const aus = [], S = document.getElementById('seite'), sicht = n => n.checkVisibility() && n.getBoundingClientRect().height > 2;
  const text = n => { const r = document.createRange(); r.selectNodeContents(n); return r.getBoundingClientRect(); };
  const sagen = (was, n) => aus.push(was + ': ' + (n.id || n.className || n.tagName) + ' „' + n.textContent.trim().slice(0, 40) + '“');
  for (const k of [...S.querySelectorAll('.kachel')].filter(sicht)) {
    const r = k.getBoundingClientRect(), innen = parseFloat(getComputedStyle(k).paddingLeft);
    for (const t of k.querySelectorAll('.diagramm text')) if (sicht(t) && (t.getBoundingClientRect().left < r.left + innen - 1.5 || t.getBoundingClientRect().right > r.right - innen + 1.5)) sagen('Zahl im Bild ragt in den Rand', t);
    const inhalt = k.querySelector(':scope>.k-inhalt'), letzter = inhalt && [...inhalt.children].filter(sicht).pop();
    if (letzter && parseFloat(getComputedStyle(letzter).marginBottom) > 0) sagen('unten mehr als der Innenabstand', letzter);
    for (const b of k.querySelectorAll('.t>tbody>tr>td:last-child .knopf.leise.mini')) {
      if (!sicht(b) || getComputedStyle(b.closest('td')).textAlign !== 'right' || b.closest('.bn-menue')) continue;
      const nach = b.closest('.bn-mehr') || b;
      if (nach === nach.parentElement.lastElementChild && Math.abs(text(b).right - (r.right - innen)) > 2.5) sagen('nicht bündig rechts, ' + (text(b).right - r.right + innen).toFixed(1), b);
    }
  }
  for (const b of S.querySelectorAll('.eur')) if (sicht(b) && !b.closest('.ub-wert') && b.getClientRects().length > 1) sagen('Betrag bricht um', b);
  for (const f of S.querySelectorAll('.feld')) if (sicht(f) && getComputedStyle(f).borderRadius !== '6px') sagen('Feld mit anderen Ecken', f);
  return aus; }"""


@pytest.mark.frist(600)
@pytest.mark.parametrize("breite", [1440, 1181, 390, 320])
def test_raender_auf_jeder_seite(seite, breite):
    s, maengel = seite(breite), []
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        p.evaluate("() => document.querySelectorAll('#seite .k-knopf[aria-expanded=false]').forEach(k => k.click())")
        s.ruhig()
        maengel += [f"{name}: {m}" for m in p.evaluate(RAENDER)]
    assert not maengel, "\n".join(maengel)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_baender_wechseln_auch_neben_zugeklappten_zeilen(seite, breite):
    """Zu jeder Zeile der Importvorschau gehört eine verborgene Klärung: Sie zählt beim Wechsel der Bänder nicht mit."""
    p = seite(breite).oeffne(SEITEN["importvorschau"])
    tabellen = p.locator("#importVorschau table.t:has(> tbody > .vorschau-z)").evaluate_all(
        """l => l.map(t => [...t.tBodies].flatMap(b => [...b.rows]).filter(z => !z.matches('.vorschau-z')).map(z =>
            [z, ...z.cells].some(n => !['rgba(0, 0, 0, 0)', 'rgb(255, 255, 255)'].includes(getComputedStyle(n).backgroundColor))))""")
    assert max(map(len, tabellen)) >= 2, tabellen
    for farben in tabellen:
        assert farben == [i % 2 == 0 for i in range(len(farben))], tabellen


@pytest.mark.parametrize("breite", [1440, 1181])
def test_saeulen_nennen_ihre_teile_daneben(seite, breite):
    p = seite(breite).oeffne("#/ertraege")
    assert p.locator("#cErtrag2 text.ende").all_text_contents() == ["Steuern", "ausgezahlt"]
    assert p.locator("#cErtrag2 text.saeule-zahl").count() == 10


@pytest.mark.parametrize("g", ["papier", "kauf"])
def test_papiere_passen_ab_1181_px_ohne_rollen(seite, g):
    p = seite(1181).oeffne(f"#/kaeufe?g={g}")
    breit = p.evaluate("""t => { const c = document.createElement('canvas').getContext('2d'); c.font = '100px ' + getComputedStyle(document.body).fontFamily;
      return c.measureText(t).width / 100 / t.length; }""", MESSTEXT) > 0.5
    if not breit:                                                                   # in einer breiteren Schrift rollt die Tabelle, aber nur in ihrer Kachel
        assert p.locator("#seite .tab-scroll").first.evaluate("t => t.scrollWidth - t.clientWidth") <= 0
    assert p.evaluate("document.documentElement.scrollWidth") <= 1181


@pytest.mark.parametrize("bereich, frage", [("benachrichtigungen", "**/api/meldungen**"), ("mcp", "**/api/ki**")])
def test_bereich_der_einstellungen_laedt_mit_leeren_kacheln(seite, bereich, frage):
    s, halt = seite(1440), []
    s.page.route(frage, halt.append)
    s.page.goto(s.basis + "/#/einstellungen/" + bereich)
    unterwegs(s.page, halt)
    expect(s.page.locator("#seite .es-inhalt .geruest-band")).to_have_count(3)
    s.page.unroute(frage)
    for r in halt:
        r.continue_()
    expect(s.page.locator("#seite .kachel").first).to_be_visible()
    expect(s.page.locator("#seite .geruest-band")).to_have_count(0)


def test_konten_vor_dem_depot_und_nach_dem_drehen(seite):
    """Die Liste ist da, bevor das Depot da ist: „Kauf vom …“ kommt mit ihm nach. Beim Drehen zieht der Weg zur Datei um."""
    s, halt = seite(1440), []
    p = s.page
    p.route("**/api/depot", halt.append)
    p.goto(s.basis + "/#/umsaetze?uf=a%3Dliste")
    unterwegs(p, halt)
    expect(p.locator("#umsInhalt tbody tr").first).to_be_visible()
    weg = p.locator("#umsInhalt a", has_text="Kauf vom")
    expect(weg).to_have_count(0)
    p.unroute("**/api/depot")
    for r in halt:
        r.continue_()
    expect(weg.first).to_be_visible()
    expect(p.locator("#umsFilter a[download]")).to_have_count(1)
    groesse(p, 390, 844)
    expect(p.locator("#umsInhalt a[download]")).to_have_count(1)
    expect(p.locator("#umsFilter a[download]")).to_have_count(0)
    groesse(p, 1440, 900)
    expect(p.locator("#umsFilter a[download]")).to_have_count(1)
    s.sauber()


def test_offenes_sieht_an_jeder_zugeklappten_kachel_gleich_aus(seite):
    """Gelbes Wort, dahinter der Weg: gleiche Schrift und gleiche Höhe, ob er ein Verweis oder ein Knopf ist."""
    p = seite(390).oeffne("#/uebersicht")
    wege = p.locator(".k-gelb > :is(a, .knopf)")
    assert wege.count() == 2
    form = wege.evaluate_all("l => l.map(n => { const s = getComputedStyle(n), r = n.getBoundingClientRect(); return [s.fontSize, Math.round(r.height), s.textDecorationColor, s.paddingLeft]; })")
    assert form[0] == form[1], form
    assert p.evaluate(ZU_KLEIN) == []


def test_konten_mit_altem_depot_tragen_den_kauf_nach(seite):
    """Nach einem Schreiben wartet „Konten“ nicht auf das Depot: Kommt das neue später als die Liste, zieht „Kauf vom …“ nach."""
    s, halt = seite(1440), []
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    weg = p.locator("#umsInhalt a", has_text="Kauf vom")
    expect(weg.first).to_be_visible()
    alt = weg.first.inner_text()
    zeile = p.locator("#umsInhalt tbody tr[data-id]", has=p.locator("a", has_text="Kauf vom")).first.get_attribute("data-id")
    kauf = next(b for b in p.request.get(s.basis + "/api/bewegungen?je_seite=500").json()["bewegungen"] if str(b["id"]) == zeile)["buchungen"][0]["id"]
    datum = p.request.get(f"{s.basis}/api/buchungen/{kauf}").json()["buchung"]["datum"]
    neu = datum[:8] + ("02" if datum.endswith("01") else "01")
    p.route("**/api/depot", halt.append)
    p.evaluate("""async ([id, datum]) => { const api = await import('/js/api.js'), akt = await import('/js/ansichten/aktionen.js');
      await api.sende(`/api/buchungen/${id}/korrekturen`, { aenderungen: { datum }, grund: 'Test' }); await akt.neuLaden(); }""", [kauf, neu])
    unterwegs(p, halt)
    link = p.locator(f"#umsInhalt tbody tr[data-id='{zeile}'] a", has_text="Kauf vom")
    expect(link).to_have_text(alt)
    p.unroute("**/api/depot")
    for r in halt:
        r.continue_()
    expect(link).to_have_text(f"Kauf vom {neu[8:]}.{neu[5:7]}.{neu[:4]}")
    s.sauber()

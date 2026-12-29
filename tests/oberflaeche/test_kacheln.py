"""Kacheln auf getöntem Grund (docs/gestaltung.md, Abschnitt 5), gemessen auf jeder Seite aus seiten.py. Die Bausteine selbst prüfen die übrigen Tests an einer Probe."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import groesse, ruhe
from tests.oberflaeche.seiten import SEITEN
from tests.oberflaeche.test_handy_links import ZU_KLEIN

PROBE = "hilfe"      # an ihrer Stelle zeichnen die Proben
# Hier liegt nichts in einer Kachel: Es gibt nur die leere Ansicht, und die steht frei. Jede andere Seite hat mindestens eine
OHNE_KACHEL = {"papier-unbekannt", "abgleich"}


def art(adresse):
    return adresse.removeprefix("#/").split("?")[0].partition("/")[0]


@pytest.fixture
def server(server_mit_konto):
    return server_mit_konto


# Verstöße gegen die Regeln für Kacheln. Was frei stehen darf, steht in der Tabelle „Frei auf dem Grund“; hier wird genannt, was nie frei steht.
REGELN = """() => {
  const S = document.getElementById('seite'), aus = [], sicht = n => n.checkVisibility() && n.getBoundingClientRect().height > 2, alle = (q, w = S) => [...w.querySelectorAll(q)].filter(sicht);
  const name = n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + ' ' + n.className, sagen = (regel, n) => aus.push(regel + ': ' + name(n));
  const BAND = 'table.t,.bn-liste,.es-liste,.verlauf,.erledigt-l,.k-baender', kacheln = alle('.kachel');
  for (const n of alle(BAND + ',.re,.balken,.diagramm,.optionen,.pliste,.berichte,dl')) if (!n.closest('.kachel')) sagen('frei auf dem Grund', n);
  for (const n of alle('section[aria-labelledby]')) if (!n.closest('.kachel')) sagen('Abschnitt ohne Kachel', n);
  for (const k of document.querySelectorAll('.kachel .kachel, dialog .kachel')) sagen('Kachel in einer Kachel oder im Fenster', k);
  for (const k of kacheln) {
    const r = k.getBoundingClientRect(), daneben = kacheln.filter(x => { const b = x.getBoundingClientRect(); return Math.min(b.bottom, r.bottom) - Math.max(b.top, r.top) > 1; });
    if (new Set(daneben.map(x => Math.round(x.getBoundingClientRect().left))).size > 2) sagen('mehr als zwei in einer Reihe', k);
    if (getComputedStyle(k).overflow !== 'visible') sagen('schneidet ihren Inhalt ab', k);
    const kopf = k.querySelector(':scope>.k-kopf'), rest = [...k.children].filter(x => x !== kopf), text = rest.map(x => x.innerText).join(' ').trim();
    if (rest.length && /\\d/.test(text) && text.split(/\\s+/).length < 40 && !/(\\S+\\s+){4}\\S+\\./.test(text) && !rest.some(x => x.matches('details') || x.querySelector('table,ul,ol,dl,svg,img,input,select,textarea,details,figure,.knopf:not(.leise),.balken,.diagramm,.leere-ansicht,.fehlerband,.hinweis,.fehlt'))) sagen('nur aus Zahlen', k);
    if (kopf && kopf.children.length > 2) sagen('mehr als eins neben der Überschrift', k);
    const innen = parseFloat(getComputedStyle(k).paddingLeft);
    for (const b of alle(BAND, k)) {
      if (b.closest('td,li,details,form,fieldset,figure') || b.parentElement.closest(BAND)) continue;
      const rahmen = b.closest('.tab-scroll') || b, l = rahmen.getBoundingClientRect();
      if (Math.abs(l.left - r.left - 1) > 1.5 || Math.abs(r.right - 1 - l.right) > 1.5) sagen('nicht bis an den Rand', b);
      const z = b.querySelector('tbody>tr:not(.auszug)');
      const c = z && [...z.cells].find(x => x.checkVisibility());      // am Handy kann die erste Zelle fehlen, etwa der Tag unter „Zuletzt“
      if (c && !b.closest('.tab-scroll.rechts-mehr')) { const w = c.getBoundingClientRect().left + parseFloat(getComputedStyle(c).paddingLeft);
        if (Math.abs(w - r.left - 1 - innen) > 1.5 && !z.className.includes('stufe')) sagen('Text nicht auf der Höhe der Überschrift', b); }
    }
  }
  return aus; }"""
# Reihenfolge der Kacheln, wie man sie sieht: von oben nach unten, in einer Reihe von links nach rechts; und wie sie im Quelltext steht
REIHENFOLGE = """() => { const l = [...document.querySelectorAll('#seite .kachel')].filter(k => k.checkVisibility()), wer = k => k.getAttribute('aria-labelledby') || k.id || k.getAttribute('aria-label') || k.className;
  const r = k => k.getBoundingClientRect(), nach = [...l].sort((a, b) => r(a).top < r(b).bottom - 1 && r(b).top < r(a).bottom - 1 ? r(a).left - r(b).left : r(a).top - r(b).top);
  return [l.map(wer), nach.map(wer)]; }"""


@pytest.mark.frist(600)
@pytest.mark.parametrize("breite", [1440, 1181, 390, 320])
def test_regeln_auf_jeder_seite(seite, breite):
    s, maengel, ohne = seite(breite), [], set()
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        maengel += [f"{name}: {m}" for m in p.evaluate(REGELN)]
        if not p.locator("#seite .kachel").count():
            ohne.add(name)
    assert not maengel, "\n".join(maengel)
    assert ohne == OHNE_KACHEL | ({"charts", "charts-vergleich"} if breite < 761 else set())      # am Handy zeigen die Charts nur einen Platzhalter
    s.sauber()


def test_gleiche_reihenfolge_auf_beiden_breiten(seite):
    """Am Handy, beim Vorlesen und mit Tab dieselbe Reihenfolge wie am Rechner. Nur auf „Belege“ steht am Handy die Frage vor der Liste.
    „Charts“ zeigt dort nur einen Platzhalter (test_charts.py), die Einstellungen ohne Bereich die Liste der Bereiche."""
    s, falsch = seite(1440), []
    for name, adresse in SEITEN.items():
        groesse(s.page, 1440, 900)
        p = s.oeffne(adresse)
        quelle, gesehen = p.evaluate(REIHENFOLGE)
        groesse(p, 390, 844)
        quelle_h, gesehen_h = p.evaluate(REIHENFOLGE)
        if art(adresse) == "charts":
            assert quelle and quelle == gesehen and not quelle_h, name
            continue
        if name == "einstellungen":                       # am Handy steht hier die Liste der Bereiche statt des ersten Bereichs: eine andere Ansicht
            assert quelle == gesehen and quelle_h == gesehen_h == ["Einstellungen"], (quelle, quelle_h)
            continue
        if not (quelle == gesehen == quelle_h and (gesehen_h == quelle or name == "belege" and sorted(gesehen_h) == sorted(quelle))):
            falsch.append((name, quelle, gesehen, quelle_h, gesehen_h))
    assert not falsch, falsch


# Eine Probe aus allen Bausteinen, an die Stelle des Inhalts gesetzt; Texte und Zahlen sind erfunden
PROBESEITE = """async () => {
  const { el, ersetze } = await import('/js/dom.js'), B = await import('/js/ui/bausteine.js');
  const tab = (n = 3, klasse = 't schmal') => el('table', { class: klasse }, el('caption', { class: 'vh' }, 'Probe'), el('thead', null, el('tr', null, el('th', { scope: 'col' }, 'Papier'), el('th', { scope: 'col', class: 'n' }, 'Wert'))),
    el('tbody', null, Array.from({ length: n }, (_, i) => el('tr', null, el('th', { scope: 'row' }, 'Zeile ' + i), el('td', { class: 'n' }, '1')))));
  ersetze(document.getElementById('seite'), el('h1', null, 'Probe'), INHALT);
}"""


def probe(s, inhalt):
    p = s.oeffne("#/" + PROBE)
    p.evaluate(PROBESEITE.replace("INHALT", inhalt))
    ruhe(p)
    return p


GUT = """[B.hinweis('', 'ca', 'Hinweis', 'Frei auf dem Grund.', [B.knopf('Ansehen')]), B.kachel('h-a', 'Eine Tabelle', null, B.knopf('Ändern', {}, 'leise'), tab()),
  B.kachelReihe('links', B.kachel('h-b', 'Links', 'Eine Erklärung.', null, el('details', { class: 'auf' }, el('summary', null, 'Mehr'), el('p', { class: 'hoch' }, 'Text'))), B.kachel('h-c', 'Rechts', null, null, [el('p', null, 'Ein Satz.'), B.hinweis('', 'ca', 'Hinweis', 'In der Kachel.')])),
  B.kachelReihe('liste', B.kachelFlaeche('nav', { 'aria-label': 'Liste' }, el('ul', { class: 'bn-liste' }, el('li', null, 'Eins'), el('li', null, 'Zwei'))), B.kachelFlaeche('section', { id: 'frage' }, el('h2', null, 'Frage'))),
  B.kachel('h-d', 'Nur für Vorleser', null, null, el('div', { class: 'k-rand' }, el('div', { class: 'tab-scroll' }, tab(40))), { stumm: true, klasse: 'eigene' })]"""


@pytest.mark.parametrize("schema", ["light", "dark"])
@pytest.mark.parametrize("breite", [1440, 1181, 1180, 390, 320])
def test_bausteine_an_der_probe(seite, breite, schema):
    s = seite(breite, schema)
    p = probe(s, GUT)
    assert p.evaluate(REGELN) == []
    assert p.evaluate("breite => document.documentElement.scrollWidth <= breite", breite)
    mass = p.evaluate("""() => { const f = q => getComputedStyle(document.querySelector(q)), r = q => document.querySelector(q).getBoundingClientRect();
      const K = [...document.querySelectorAll('.kachel')], b = K.map(k => k.getBoundingClientRect());
      return { grund: getComputedStyle(document.body).backgroundColor, kachel: getComputedStyle(K[0]).backgroundColor, innen: getComputedStyle(K[1]).paddingLeft, schatten: getComputedStyle(K[0]).boxShadow, rund: getComputedStyle(K[0]).borderRadius,
        abstand: b[1].top - b[0].bottom, reihe: b[1].top === b[2].top, hoehe: b[1].height === b[2].height, verhaeltnis: b[1].width / b[2].width, liste: b[3].top === b[4].top, frei: f('#seite>.hinweis').backgroundColor, drin: f('.k-inhalt .hinweis').backgroundColor,
        knopf: f('#seite>.hinweis .knopf').backgroundColor, stumm: r('.k-kopf.vh').height, unten: getComputedStyle(K[0]).paddingBottom, oben: getComputedStyle(K[5]).paddingTop, klasse: K[5].className }; }""")
    hell = schema == "light"
    assert mass["grund"] == ("rgb(242, 246, 250)" if hell else "rgb(14, 19, 29)")
    blatt, band = ("rgb(255, 255, 255)", "rgb(232, 239, 246)") if hell else ("rgb(20, 26, 38)", "rgb(30, 39, 55)")
    assert (mass["kachel"], mass["frei"], mass["drin"], mass["knopf"]) == (blatt, blatt, band, blatt)
    assert mass["schatten"] == "none" and mass["rund"] == "12px"
    innen, dazwischen = {390: (16, 12), 320: (12, 12)}.get(breite, (24, 24))
    assert mass["innen"] == f"{innen}px" and abs(mass["abstand"] - dazwischen) < 0.6
    assert mass["reihe"] == (breite > 1180) and mass["liste"] == (breite > 760)
    if breite > 1180:
        assert mass["hoehe"] and 1.35 < mass["verhaeltnis"] < 1.45
    assert mass["stumm"] <= 1 and mass["oben"] == mass["unten"] == "12px" and mass["klasse"] == "kachel eigene"
    s.sauber()


@pytest.mark.parametrize("breite", [390, 320])
def test_umbruch_unter_eine_erklaerte_ueberschrift_laesst_platz_zum_tippen(seite, breite):
    """Bricht der Verweis neben der Überschrift am Handy um, liegen zwischen beiden 22 px: So haben das erklärte Wort und der Verweis je 44 px."""
    p = probe(seite(breite), "B.kachel('h-a', 'Eine lange erklärte Überschrift der Kachel', 'Eine Erklärung.', el('a', { href: '#/kaeufe' }, 'Alle anderen Papiere ansehen'), el('p', null, 'Ein Satz.'))")
    oben, unten = p.locator(".k-kopf > h2").bounding_box(), p.locator(".k-kopf > a").bounding_box()
    assert unten["y"] - (oben["y"] + oben["height"]) >= 21.5, (oben, unten)
    assert p.evaluate(ZU_KLEIN) == []


def test_klappt_etwas_auf_waechst_nur_diese_kachel(seite):
    p = probe(seite(1440), GUT.replace("'Text'", "Array.from({ length: 80 }, () => 'Text ').join('')"))
    hoehen = "() => ['h-b', 'h-c'].map(i => document.getElementById(i).closest('.kachel').getBoundingClientRect().height)"
    vorher = p.evaluate(hoehen)
    p.locator("summary", has_text="Mehr").click()
    ruhe(p)
    nachher = p.evaluate(hoehen)
    assert nachher[0] > vorher[0] and nachher[1] <= vorher[1], (vorher, nachher)


def test_tabellenkopf_bleibt_beim_rollen_stehen(seite):
    s = seite(1440)
    p = probe(s, GUT)
    kopf = p.evaluate("""() => { const t = document.querySelector('.k-rand table'); scrollTo(0, t.getBoundingClientRect().top + scrollY + 200); return t.querySelector('th').getBoundingClientRect().top; }""")
    assert abs(kopf) < 1, kopf


@pytest.mark.parametrize("regel, inhalt", [
    ("frei auf dem Grund", "tab()"),
    ("Abschnitt ohne Kachel", "el('section', { 'aria-labelledby': 'a' }, el('h2', { id: 'a' }, 'A'), 'Text')"),
    ("Kachel in einer Kachel", "B.abschnitt('a', 'A', null, B.abschnitt('b', 'B', null, 'Text'))"),
    ("mehr als zwei in einer Reihe", "el('div', { stil: { display: 'grid', 'grid-template-columns': '1fr 1fr 1fr' } }, ['a', 'b', 'c'].map(i => B.abschnitt(i, i, null, 'Text')))"),
    ("nur aus Zahlen", "B.abschnitt('a', 'Kennzahlen', null, el('p', null, '+4,8 % im Jahr'), el('p', null, '12 % insgesamt'))"),
    ("nicht bis an den Rand", "B.abschnitt('a', 'A', null, el('div', null, tab()))"),
    ("schneidet ihren Inhalt ab", "(k => { k.style.overflow = 'hidden'; return k; })(B.abschnitt('a', 'A', null, 'Text'))"),
    ("mehr als eins neben der Überschrift", "B.kachel('a', 'A', null, [B.knopf('Eins'), B.knopf('Zwei')], 'Text')"),
])
def test_die_regeln_finden_verstoesse(seite, regel, inhalt):
    funde = probe(seite(1440), inhalt).evaluate(REGELN)
    assert any(f.startswith(regel) for f in funde), funde


def test_der_grund_ist_vom_ersten_bild_an_getoent(seite):
    """Bevor app.js läuft, blitzt keine weiße Seite auf."""
    s = seite(1440)
    s.page.route("**/js/app.js", lambda r: r.abort())
    s.page.goto(s.basis + "/#/uebersicht")
    assert s.page.locator("#seite").inner_text() == ""
    assert s.page.evaluate("['body', '.starthinweis'].map(q => getComputedStyle(document.querySelector(q)).backgroundColor)") == ["rgb(242, 246, 250)"] * 2


@pytest.mark.parametrize("adresse", ["#/gibtsnicht", "#/constructor", "#/gibtsnicht/x?zr=j2025"])
def test_unbekannte_adresse_wird_zur_uebersicht(seite, adresse):
    p = seite(1440).oeffne(adresse)
    expect(p.locator("#seite h1")).to_have_text("Übersicht")
    expect(p.locator("#nav [aria-current=page]")).to_have_text("Übersicht")
    assert p.url.split("#", 1)[1] == "/uebersicht" + ("?zr=j2025" if "?" in adresse else "")


KAPUTT = ["#/kaeufe?g=foo", "#/kaeufe?g=constructor", "#/kaeufe?g=toString&q=Nord", "#/papier/constructor", "#/papier/__proto__", "#/papier/%", "#/papier", "#/uebersicht?auf=foo", "#/uebersicht?auf=constructor",
          "#/uebersicht?zr=jabc&f=%25&idx=constructor", "#/uebersicht?zr=constructor&f=constructor:x;land", "#/kaeufe?sort=constructor&dir=foo&sel=x,,&f=kurs:", "#/kaeufe?k=constructor", "#/kaeufe?k=auswahl&sel=foo",
          "#/papier/ZZ00NORD0002?ks=constructor-foo&k=foo", "#/ertraege?zr=j1&f=;;:", "#/umsaetze?uf=%25&zr=foo", "#/umsaetze?uf=a%3Dfoo", "#/belege?t=foo", "#/belege?t=constructor&p=foo", "#/belege?t=alle&st=foo",
          "#/belege?t=erledigt&pa=foo&p=%22", "#/charts/foo?li=constructor&ma=foo&hl=foo&wa=%25", "#/einstellungen/constructor?pq=%25", "#/konto/foo", "#/hilfe/foo?g=x"]


@pytest.mark.frist(300)
@pytest.mark.parametrize("breite", [1440, 390])
def test_verstuemmelte_adresse_laesst_keine_seite_haengen(seite, breite):
    """Ein abgeschnittenes oder von Hand geändertes Lesezeichen: Die unbekannte Angabe fällt weg, die Seite steht da."""
    s = seite(breite)
    for adresse in KAPUTT:
        p = s.oeffne(adresse)
        expect(p.locator("#seite h1").first).to_be_visible()
        expect(p.locator("#seite .geruest")).to_have_count(0)
        assert "undefined" not in p.locator("#seite").inner_text() and "[native" not in p.title() and "Object" not in p.title(), adresse
        assert p.locator("#seite .fehlerband").count() == 0, adresse
        assert s.fehler == [], (adresse, s.fehler)


def test_unbrauchbarer_filter_der_konten_laesst_sich_wegnehmen(seite):
    p = seite(390).oeffne("#/umsaetze?uf=von%3Dx%26z%3Dfoo")
    expect(p.locator("#seite .fehlerband")).to_contain_text("Beginn des Zeitraums")
    p.get_by_role("button", name="Filter zurücksetzen").click()
    expect(p.locator("#seite .fehlerband")).to_have_count(0)


def test_unbekannte_angaben_gelten_als_nicht_gemacht(seite):
    s = seite(390)
    p = s.oeffne("#/uebersicht?auf=foo")
    expect(p.locator("#h-auf")).to_have_text("Aufteilung nach Land")
    s.oeffne("#/papier/constructor")
    expect(p.locator("#seite h1")).to_have_text("Papier nicht gefunden")
    s.oeffne("#/kaeufe?g=foo")
    expect(p.locator("tr.gruppe").first).to_be_visible()


def test_scheitert_eine_ansicht_steht_der_fehler_da(seite):
    """Ein Fehler beim Zeichnen lässt nicht „Lädt …“ stehen: Titel, Satz und ein Weg weiter."""
    s = seite(390)

    def kaputt(r):
        j = r.fetch().json()
        j["papiere"]["ZZ00NORD0002"] = {"name": None, "isin": 7}
        for t in j["tranchen"]:
            if t["isin"] == "ZZ00NORD0002":
                t["ertraege"] = [{"typ": "dividende"}]
        r.fulfill(json=j)
    s.page.route(re.compile(r".*/api/depot$"), kaputt)
    p = s.oeffne("#/ertraege")
    expect(p.locator("#seite .fehlerband")).to_be_visible()
    expect(p.locator("#seite .geruest")).to_have_count(0)
    expect(p.locator("#seite h1")).to_have_text("Dividenden & Zinsen")


def test_laden_und_reiter_auf_dem_grund(seite):
    """Beim Laden stehen drei leere Kacheln da; der gewählte Punkt der Leiste hat die Farbe des Grunds, der gewählte Reiter ist weiß mit Rand."""
    p = probe(seite(1440), "[B.laedtBaender(), B.reiter('Probe', [{ k: 'a', text: 'A', href: '#/hilfe' }, { k: 'b', text: 'B', href: '#/hilfe' }], 'a')]")
    farbe = lambda q: p.locator(q).first.evaluate("n => { const s = getComputedStyle(n); return [s.backgroundColor, s.borderTopWidth, s.boxShadow !== 'none', s.borderRadius]; }")  # noqa: E731
    assert farbe(".geruest-band") == ["rgb(255, 255, 255)", "1px", False, "12px"] and p.locator(".geruest-band").count() == 3
    assert farbe(".reiter [aria-current]")[::2] == ["rgb(255, 255, 255)", True]
    p.evaluate("() => document.querySelector('#nav a').setAttribute('aria-current', 'page')")
    assert farbe("#nav [aria-current]")[0] == "rgb(242, 246, 250)"


# ---------- Zuklappen und Merken (Abschnitt 11, „Zugeklappte Kacheln“; Abschnitt 5, „Aufklapper“) ----------
# Statt der Hilfe zeichnet Lotwise diese Seite: So laufen Neuzeichnen, Drehen und Neuladen über den echten Weg.
KLAPPSEITE = """
import { el, ersetze } from '../dom.js';
import { B, abschnitt, aufklapper, kachel, knopf, sobaldOffen, zeigeStelle } from '../ui/bausteine.js';
import { erkl } from '../ui/erklaerung.js';
export function hilfe(box) {
  const bild = el('div', { class: 'diagramm', id: 'bild' });
  ersetze(box, el('h1', null, 'Probe'), knopf('Springen', { id: 'springen', onclick: () => { const z = document.getElementById('ziel'); zeigeStelle(z).focus(); } }), abschnitt('h-haupt', 'Immer offen', null, el('p', null, 'Das Wichtigste.')),
    kachel('h-zu', 'Anfangs zu', 'Steht am Rechner an der Überschrift.', el('a', { href: '#/kaeufe', id: 'daneben' }, 'Alle zeigen'), [bild, aufklapper('mehr', 'Mehr dazu', el('p', null, el('a', { href: '#/kaeufe', id: 'ziel' }, 'Ziel')))],
      { klapp: 'zu', kern: [el('b', null, B(1234.5)), ' ', erkl('ausgezahlt', 'Nach Steuern.')], gelb: [el('mark', null, '1 Beleg fehlt'), ' ', el('a', { href: '#/kaeufe', id: 'weg' }, 'Ansehen')] }),
    kachel('h-auf', 'Anfangs auf', null, null, el('p', null, 'Inhalt'), { klapp: 'auf', kern: 'zuletzt am 03.10.2026' }));
  sobaldOffen(bild, b => b.append(el('i', null, 'gezeichnet bei ' + (b.clientWidth > 200 ? 'voller Breite' : 'Breite ' + b.clientWidth))));
}"""
NEU_ZEICHNEN = "() => dispatchEvent(new Event('lotwise:thema'))"


def klappseite(s):
    s.page.route("**/js/ansichten/hilfe.js", lambda r: r.fulfill(body=KLAPPSEITE, content_type="text/javascript"))
    return s.oeffne("#/hilfe")


def offen(p):
    """Je zuklappbare Kachel: ist sie offen? Was der Knopf sagt und was zu sehen ist, muss dasselbe sein."""
    l = p.locator(".k-knopf").evaluate_all("l => l.map(k => [k.closest('h2').id, k.getAttribute('aria-expanded') === 'true', document.getElementById(k.getAttribute('aria-controls')).checkVisibility()])")
    assert all(a == b for _, a, b in l), l
    return {i: a for i, a, _ in l}


def test_zuklappen_mit_finger_und_tastatur(seite):
    s = seite(390)
    p = klappseite(s)
    assert offen(p) == {"h-zu": False, "h-auf": True}
    assert p.locator("#h-haupt button").count() == 0                                # die wichtigste Kachel hat keinen Pfeil
    kern, gelb = p.locator(".k-kern").first, p.locator(".k-gelb")
    expect(kern).to_have_text(re.compile(r"1\.234,50.€ ausgezahlt"))
    expect(gelb).to_be_visible()
    expect(p.locator("#daneben")).to_be_hidden()
    assert p.evaluate(ZU_KLEIN) == []
    hoehe = p.locator("#h-zu").bounding_box()["y"]
    p.locator("#h-zu .k-knopf").focus()
    p.keyboard.press("Tab")
    p.keyboard.press("Tab")
    p.keyboard.press("Tab")
    expect(p.locator("#h-auf .k-knopf")).to_be_focused()                            # Wort und Weg der Kachel, nichts aus ihrem Inhalt
    p.locator("#h-zu .k-knopf").focus()
    p.keyboard.press("Enter")
    assert offen(p)["h-zu"]
    expect(p.locator("#h-zu .k-knopf")).to_be_focused()
    expect(kern).to_be_visible()
    expect(gelb).to_be_hidden()
    expect(p.locator("#daneben")).to_be_visible()
    assert p.evaluate(ZU_KLEIN) == []
    p.evaluate("() => scrollTo(0, 0)")
    p.locator("#h-zu .k-knopf").focus()
    assert p.locator("#h-zu").bounding_box()["y"] == hoehe
    p.keyboard.press("Space")
    assert not offen(p)["h-zu"]
    k = kern.bounding_box()
    p.touchscreen.tap(k["x"] + k["width"] - 10, k["y"] + k["height"] / 2)           # neben der Zahl: die ganze Zeile klappt
    assert offen(p)["h-zu"]
    kern.locator(".wort").tap()
    expect(p.locator(".erkl-blase")).to_be_visible()
    assert offen(p)["h-zu"]                                                         # das erklärte Wort erklärt nur
    p.keyboard.press("Escape")
    p.locator("#h-zu .k-knopf").tap()
    p.locator("#weg").tap()
    p.wait_for_url("**/#/kaeufe*")
    s.sauber()


def test_bild_erst_beim_aufklappen(seite):
    p = klappseite(seite(390))
    assert p.locator("#bild").text_content() == ""
    p.locator("#h-zu .k-knopf").tap()
    expect(p.locator("#bild")).to_have_text("gezeichnet bei voller Breite")
    for _ in range(2):
        p.locator("#h-zu .k-knopf").tap()
    expect(p.locator("#bild i")).to_have_count(1)


def test_gemerkt_beim_zeichnen_drehen_und_neuladen(seite):
    s = seite(390)
    p = klappseite(s)
    p.locator("#h-zu .k-knopf").tap()
    p.locator("#h-auf .k-knopf").tap()
    p.locator("summary", has_text="Mehr dazu").tap()
    soll = {"h-zu": True, "h-auf": False}
    aufklapper = lambda: p.locator("#seite details").evaluate("d => d.open")  # noqa: E731
    p.evaluate(NEU_ZEICHNEN)
    ruhe(p)
    assert offen(p) == soll and aufklapper()
    groesse(p, 844, 390)
    assert p.locator(".k-knopf, .k-kern, .k-gelb").count() == 0                     # quer: alles offen, ohne Pfeil und Kernzeile
    expect(p.locator(".k-inhalt", has_text="Inhalt")).to_be_visible()
    expect(p.locator("#h-zu .wort")).to_have_text("Anfangs zu")
    assert aufklapper()
    groesse(p, 390, 844)
    assert offen(p) == soll and aufklapper()
    assert p.evaluate("JSON.parse(localStorage.getItem('lotwise.kacheln'))") == {"hilfe/h-zu": True, "hilfe/h-auf": False}
    s.oeffne("#/hilfe")
    assert offen(p) == soll and not aufklapper()                                    # ein Aufklapper vergisst beim Neuladen, eine Kachel nicht
    s.sauber()


def test_auf_papier_ist_jede_kachel_offen(seite):
    """Ein Ausdruck vom Handy lässt nichts weg, auch kein Bild. Danach ist wieder zu, was zu war, und gemerkt ist nichts."""
    p = klappseite(seite(390))
    p.evaluate("() => dispatchEvent(new Event('beforeprint'))")
    assert offen(p) == {"h-zu": True, "h-auf": True}
    expect(p.locator("#bild")).to_have_text("gezeichnet bei voller Breite")
    p.evaluate("() => dispatchEvent(new Event('afterprint'))")
    assert offen(p) == {"h-zu": False, "h-auf": True}
    assert p.evaluate("localStorage.getItem('lotwise.kacheln')") is None


def test_zwei_tabs_merken_sich_beide_ihre_kacheln(seite):
    """Jeder Tab ändert im Speicher nur die Kachel, die dort jemand auf- oder zuklappt."""
    s = seite(390)
    p = klappseite(s)
    p.evaluate("localStorage.setItem('lotwise.kacheln', JSON.stringify({ 'papier/h-kurs': true }))")          # so schreibt ein anderer Tab
    p.locator("#h-zu .k-knopf").tap()
    assert p.evaluate("JSON.parse(localStorage.getItem('lotwise.kacheln'))") == {"papier/h-kurs": True, "hilfe/h-zu": True}


def test_unlesbares_gedaechtnis_stoert_nicht(seite):
    s = seite(390)
    for wert in ("null", "kaputt{", "7"):
        s.page.add_init_script(f"localStorage.setItem('lotwise.kacheln', {wert!r})")
        assert offen(klappseite(s)) == {"h-zu": False, "h-auf": True}


def test_sprungziel_oeffnet_kachel_und_aufklapper(seite):
    p = klappseite(seite(390))
    expect(p.locator("#ziel")).to_be_hidden()
    p.locator("#springen").tap()
    expect(p.locator("#ziel")).to_be_focused()
    expect(p.locator("#ziel")).to_be_visible()
    assert offen(p)["h-zu"]


def test_verborgene_betraege_in_der_kernzeile(seite):
    p = klappseite(seite(390))
    p.locator("#verbergenBtn2").tap()
    expect(p.locator(".k-kern").first).to_have_text(re.compile("^•+"))
    assert "1.234" not in p.locator("#seite").text_content()


def test_am_rechner_klappt_keine_kachel(seite):
    p = klappseite(seite(1440))
    assert p.locator(".k-knopf, .k-kern, .k-gelb").count() == 0
    assert p.locator(".k-kopf #daneben").count() == 1 and p.locator("#bild i").count() == 1


AUFKLAPPER = "() => [...document.querySelectorAll('#seite details')].filter(d => d.checkVisibility()).map(d => [d.querySelector('summary').textContent.trim(), d.open])"


@pytest.mark.frist(600)
def test_jeder_aufklapper_bleibt_beim_drehen(seite):
    """Der alte Mangel: Beim Drehen zeichnet Lotwise neu, und was offen war, klappte zu. Jeder Aufklapper jeder Seite bekommt das Gegenteil
    seines Anfangs und muss es behalten."""
    s, falsch, geprueft = seite(390), [], 0
    for name, adresse in SEITEN.items():
        if name == "importvorschau":                                                # der Test hat die Datei gewählt; quer steht sie nicht mehr da
            continue
        p = s.oeffne(adresse)
        anfang = p.evaluate(AUFKLAPPER)
        for i in reversed(range(len(anfang))):                                      # von innen nach außen
            p.locator("#seite details").filter(visible=True).nth(i).locator("summary").first.evaluate("k => k.click()")
        ruhe(p)
        vorher = dict(p.evaluate(AUFKLAPPER))
        assert all(vorher[t] != auf for t, auf in anfang if t in vorher), (name, anfang, vorher)
        groesse(p, 844, 390)
        groesse(p, 390, 844)
        nachher = dict(p.evaluate(AUFKLAPPER))
        falsch += [(name, t) for t, auf in vorher.items() if nachher.get(t) != auf]
        geprueft += len(vorher)
    assert not falsch and geprueft > 15, (geprueft, falsch)

"""Schmale Handys: Bei 320 und 390 px ragt nichts über den Rand, kein Wort ist abgeschnitten oder mitten im Wort getrennt."""
import pytest

from tests.oberflaeche.seiten import SEITEN

BREITEN = pytest.mark.parametrize("breite", [320, 390])
# Was über den Rand der Seite ragt; Tabellen und Reiter mit eigenem Rollrahmen und Belegbilder dürfen es
RAGT = """breite => [...document.querySelectorAll('#seite :is(a,button,input,select,textarea,p,h1,h2,h3,label), dialog[open] :is(a,button,input,select,textarea,p,h2,label)')]
  .filter(e => e.checkVisibility() && !e.closest('.tab-scroll:not(.sammel *),.reiter,.vh,.blatt-bild'))
  .filter(e => { const r = e.getBoundingClientRect(); return r.width > 1 && (r.right > breite - 8 || r.left < 0); })
  .map(e => e.tagName + ' ' + (e.id || e.name || e.className) + ' ' + Math.round(e.getBoundingClientRect().right))"""
# Text, der in Knöpfen, Auswahlfeldern und leeren Suchfeldern keinen Platz hat; Pfeil und Löschkreuz brauchen rechts 16 px
ENG = """() => { const c = document.createElement('canvas').getContext('2d'), breit = (e, t) => { const s = getComputedStyle(e); c.font = `${s.fontWeight} ${s.fontSize} ${s.fontFamily}`; return c.measureText(t).width; };
  const wort = e => e.matches('select') ? (e.selectedOptions[0] || {}).textContent || '' : e.matches('input') ? e.placeholder : e.textContent;
  return [...document.querySelectorAll('#seite :is(select,.segment button,input[type=search]), dialog[open] select')].filter(e => e.checkVisibility() && !e.closest('.vh')).filter(e => {
    const s = getComputedStyle(e), rechts = parseFloat(s.paddingRight), t = wort(e),
      innen = e.getBoundingClientRect().width - parseFloat(s.borderLeftWidth) - parseFloat(s.borderRightWidth) - parseFloat(s.paddingLeft);   // clientWidth lässt beim Suchfeld den Innenabstand schon weg
    return breit(e, t) > innen - (e.matches('select') ? 16 : e.matches('input') ? rechts + 16 : rechts) + 1; })
    .map(e => wort(e) + ' ' + e.offsetWidth); }"""
# Kurze Wörter, die mitten im Wort umbrechen
GETRENNT = """() => { const aus = [], w = document.createTreeWalker(document.getElementById('seite'), NodeFilter.SHOW_TEXT), r = document.createRange();
  for (let n; (n = w.nextNode());) { if (!n.parentElement.checkVisibility() || n.parentElement.closest('.vh,svg,textarea,select')) continue;
    for (const m of n.data.matchAll(/[A-Za-zÄÖÜäöüß]{3,14}/g)) { r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
      const z = [...r.getClientRects()]; if (z.length > 1 && z[z.length - 1].top - z[0].top > 6) aus.push(m[0]); } }
  return aus; }"""
# Tabellen, die breiter sind als ihr Platz, blenden rechts ab. Ein paar Pixel zu viel sind ein Fehler: Das Abblenden läge über den Beträgen.
ROLLT = """() => [...document.querySelectorAll('.tab-scroll')].filter(t => t.checkVisibility()).map(t => [t.scrollWidth - t.clientWidth, t.classList.contains('rechts-mehr'), t.textContent.slice(0, 40)])
  .filter(([mehr, blende]) => mehr > 0 && (mehr < 20 || !blende))"""


@pytest.mark.frist(600)
@BREITEN
def test_nichts_ragt_hinaus_und_kein_wort_ist_abgeschnitten(seite_konto, breite):
    s, maengel = seite_konto(breite), []
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        s.ruhig()
        if (b := p.evaluate("document.documentElement.scrollWidth")) > breite:
            maengel.append(f"{name}: Seite {b} px breit")
        for was, js in {"ragt hinaus": RAGT, "abgeschnitten": ENG, "getrennt": GETRENNT, "Tabelle": ROLLT}.items():
            if fund := p.evaluate(js, breite):
                maengel.append(f"{name}: {was} {fund}")
    assert not maengel, "\n".join(maengel)
    s.sauber()


@BREITEN
def test_leiste_unten_hat_luft_zwischen_den_woertern(seite, breite):
    """Auch mit zweistelliger Zahl an den Belegen stoßen die Wörter nicht aneinander, egal welcher Punkt gewählt ist."""
    s = seite(breite)
    for adresse in ("#/uebersicht", "#/kaeufe", "#/ertraege", "#/belege", "#/mehr"):
        p = s.oeffne(adresse)
        s.ruhig()
        p.locator("#tabbar .zahl").first.evaluate("e => { e.textContent = '12'; }")
        r = p.evaluate("""() => [...document.querySelectorAll('#tabbar a')].map(a => { const r = document.createRange(); r.selectNodeContents(a);
          const b = r.getBoundingClientRect(); return [b.left, b.right]; })""")
        luecken = [b[0] - a[1] for a, b in zip(r, r[1:])]
        assert min(luecken) >= 4 and r[0][0] >= 0 and r[-1][1] <= breite, (adresse, r)


@BREITEN
def test_sammelfenster_papiere_passt(seite, breite):
    from tests.oberflaeche.test_sammelfenster import _oeffnen
    p, dlg, *_ = _oeffnen(seite(breite), "papiere")
    dlg.locator("input.p-name-feld").first.wait_for()
    assert p.evaluate("""breite => [...document.querySelectorAll('dialog[open] :is(input,select,button)')].filter(e => e.checkVisibility() && e.getBoundingClientRect().right > breite - 8).map(e => e.name || e.textContent)""", breite) == []

"""Am Handy: Verweise und Knöpfe, die allein stehen, nehmen einen Tipp auf mindestens 44 px Höhe an; alle Reiter
stehen ganz in der Zeile; Bilder des Verlaufs haben ihre Namen an den Linien und keine Legende.
Nur Musterdaten."""
import pytest
from playwright.sync_api import expect

from tests.oberflaeche.seiten import SEITEN


@pytest.fixture
def server(server_mit_konto):
    return server_mit_konto


# Alles Anklickbare, das auf zu wenig Höhe einen Tipp annimmt: 44 px, wenn es allein steht, 24 px mitten in einem Satz. Zum Satz gehört es auch dann,
# wenn die Zeile gerade vor ihm umbricht; das hängt nur von der Schrift ab.
ZU_KLEIN = """() => {
  const sicht = k => { const r = k.getBoundingClientRect(), s = getComputedStyle(k); return k.checkVisibility() && r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.clipPath === 'none' && !k.closest('.vh,.nur-vorlesen,[hidden],.t.schmal > thead'); };
  const imSatz = k => { for (let e = k.parentElement, i = 0; e && i < 3; e = e.parentElement, i++) { if (/^(P|LI|DD|SPAN|DIV|TD|TH)$/.test(e.tagName)) {
      const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); let rest = '', n;
      while ((n = w.nextNode())) { const v = n.parentElement; if (k.contains(n) || v.closest('.vh,.erkl-text,.sub,[hidden]')) continue; const r = document.createRange(); r.selectNodeContents(n); const b = r.getBoundingClientRect(), a = k.getBoundingClientRect();
        if (b.height && b.bottom > a.top - 4 && b.top < a.bottom + 4) rest += n.textContent.trim(); }
      if (rest.length > 12) return true; } } return false; };
  const satzteil = k => { const p = k.closest('p,li,dd,.sub,.unter,.block'), w = p && document.createTreeWalker(p, NodeFilter.SHOW_TEXT); let rest = '', n;
    while (p && (n = w.nextNode())) { const v = n.parentElement; if (!v.closest('a,button,.vh,.erkl-text,[hidden]') && v.closest('p,li,dd,.sub,.unter,.block') === p) rest += n.textContent.trim(); }
    return rest.length > 6; };
  const aus = [];
  for (const k of document.querySelectorAll('#seite a[href], #seite button, #seite summary, #seite .erkl > .wort')) {
    if (!sicht(k) || k.disabled) continue;
    k.scrollIntoView({ block: 'center' });
    const r = k.getClientRects()[0], x = r.left + Math.min(r.width / 2, 40), y = r.top + r.height / 2; let h = 0;
    for (let d = -34; d <= 34; d++) { const e = document.elementFromPoint(x, y + d); if (e && (e === k || k.contains(e))) h++; }
    if (h < (imSatz(k) || satzteil(k) ? 24 : 43)) aus.push([k.textContent.trim().slice(0, 40), k.className, h]);
  }
  return aus; }"""


@pytest.mark.parametrize("name", list(SEITEN))
def test_alleinstehende_links_44(seite, name):
    s = seite(390)
    p = s.oeffne(SEITEN[name])
    s.ruhig()
    klein = p.evaluate(ZU_KLEIN)
    assert klein == [], klein
    assert p.evaluate("document.documentElement.scrollWidth") <= 390
    s.sauber()


def zeile_passt(p):
    return p.locator(".reiter").evaluate("z => z.scrollWidth - z.clientWidth") <= 2


@pytest.mark.parametrize("adresse, name", [("#/abgleich", "Bankvergleich"), ("#/belege?t=alle", "Alle"), ("#/belege", "Fragen"),
                                           ("#/umsaetze?uf=a%3Dkonten", "Konten"), ("#/umsaetze", "Monate")])
def test_gewaehlter_reiter_ist_ganz_zu_sehen(seite, adresse, name):
    s = seite(390)
    p = s.oeffne(adresse)
    r = p.locator(".reiter a[aria-current=page]")
    expect(r).to_contain_text(name)
    lage = r.evaluate("a => { const z = a.closest('.reiter').getBoundingClientRect(), k = a.getBoundingClientRect(); return [k.left - z.left, z.right - k.right]; }")
    assert min(lage) >= -1, lage
    assert zeile_passt(p), name
    s.foto("reiter-" + "".join(z for z in name.lower() if z.isalpha()), ganz=False)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_bilder_ohne_legende(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    p.locator("#cVerlauf svg").wait_for()
    expect(p.locator(".ub-legende:visible, .legende:visible")).to_have_count(0)
    expect(p.locator("#cVerlauf text.ende", has_text="Depotwert")).to_have_count(1)
    assert p.evaluate("[...document.querySelectorAll('#cVerlauf text.ende')].every(t => { const r = t.getBoundingClientRect(), b = t.closest('svg').getBoundingClientRect(); return r.left >= b.left - 1 && r.right <= b.right + 1; })")
    s.foto("verlauf-ohne-legende")
    k = next(t for t in s.ersatz.echt("/api/depot")["tranchen"] if t["einstand"] and t["datum"] < "2025")
    s.oeffne(f"#/papier/{k['isin']}?k={k['id']}")
    p.locator("#cKauf svg").wait_for()
    expect(p.locator(".legende:visible")).to_have_count(0)
    expect(p.locator("#cKauf text.ende").first).to_be_visible()
    s.foto("kauf-ohne-legende")
    s.sauber()

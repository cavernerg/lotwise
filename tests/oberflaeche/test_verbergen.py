"""„Beträge verbergen“ ist dicht: mit dem Schalter an steht auf keiner Hauptseite ein Betrag oder eine Stückzahl, weder im Text
noch in title/aria-label, Hinweisfenstern, Achsen oder SVG-Text; auch nicht nach Neuladen und nicht kurz beim Aufbau.
Prozente bleiben, Kurse je Stück (Klasse „kurs“) auch. Nur Musterdaten."""
import re

from playwright.sync_api import expect

from tests.oberflaeche.belege_muster import datei, kauf_welt
from tests.oberflaeche.test_ablaeufe import hochladen

SEITEN = ["#/uebersicht", "#/kaeufe?g=kauf", "#/kaeufe", "#/kaeufe?k=3", "#/papier/ZZ00POLA0004", "#/papier/ZZ00KRAN0005", "#/ertraege",
          "#/belege?t=alle", "#/belege", "#/abgleich", "#/konto", "#/umsaetze", "#/umsaetze?uf=a%3Dliste", "#/umsaetze?uf=a%3Dkonten"]
DIAGRAMME = ["#cVerlauf svg", "#cErtrag svg", "#cErtrag2 svg", "#cKurs svg", "#cKauf svg"]

# Alles Sichtbare und Versteckte der Seite (ohne Kurse je Stück), dazu title/aria-label/alt; Spalten mit „Stück“ im Kopf
SAMMELN = r"""() => {
  const k = document.body.cloneNode(true);
  for (const n of k.querySelectorAll('.kurs, svg.sprite, script')) n.remove();
  const attr = [...k.querySelectorAll('[title],[aria-label],[alt]')].flatMap(n => ['title', 'aria-label', 'alt'].map(a => n.getAttribute(a)).filter(Boolean));
  const spalten = [];
  for (const t of document.querySelectorAll('table')) {
    const kopf = [...t.querySelectorAll('thead th, thead td')].map(c => c.textContent);
    kopf.forEach((h, i) => { if (/^\s*Stück/.test(h)) for (const z of t.querySelectorAll('tbody tr')) { const c = z.children[i]; if (c) spalten.push(c.textContent); } });
  }
  return { text: [...k.querySelectorAll('*')].map(n => [...n.childNodes].filter(c => c.nodeType === 3).map(c => c.data).join('')).join(' | '), attr, spalten };
}"""
BETRAG = re.compile(r"\d{1,3}(?:\.\d{3})*,\d{2}\s?€|\d+\s?€|\d+(?:[.,]\d+)?\s*(?:Mio\.|Tsd\.)")
STUECK = re.compile(r"\d[\d.,]*\s*(?:Stück|Stk\.)")

# Beim Aufbau: jede Änderung am DOM wird sofort geprüft (bevor gemalt wird)
WAECHTER = """
window.__lecks = [];
new MutationObserver(() => {
  const w = document.querySelector('#depotwert');
  if (w && /\\d/.test(w.textContent)) window.__lecks.push(w.textContent);
}).observe(document, { subtree: true, childList: true, characterData: true });
"""


def _pruefen(p, wo):
    d = p.evaluate(SAMMELN)
    funde = [m.group(0) for m in BETRAG.finditer(d["text"])] + [a for a in d["attr"] if BETRAG.search(a) or STUECK.search(a)]
    funde += [m.group(0) for m in STUECK.finditer(d["text"])] + [z for z in d["spalten"] if re.search(r"\d", z)]
    assert funde == [], f"{wo}: {funde[:8]}"


def _ueber_diagramme(p):
    for sel in DIAGRAMME:
        for g in p.locator(sel).all():
            if not g.is_visible() or g.evaluate("g => !!document.querySelector('dialog[open]') && !g.closest('dialog')"):
                continue                                                           # hinter einem offenen Fenster nicht erreichbar
            g.scroll_into_view_if_needed()
            b = g.bounding_box()
            for x in (0.3, 0.6, 0.75):                                               # ganz rechts stehen die Namen
                p.mouse.move(b["x"] + b["width"] * x, b["y"] + b["height"] * 0.5)
            expect(p.locator("#ttip"), sel).to_be_visible()


def test_verbergen_ist_dicht(seite):
    s = seite()
    p = s.page
    erg = hochladen(s, datei("Kauf Weltaktien zweiter Teil.pdf", kauf_welt(stueck="14", kurswert="1.234,10", belastung="1.244,70", beleg="4711000002 / 000002")))
    assert "Offene Frage" in erg[0], erg
    punkte = p.request.get(s.basis + "/api/pruefliste").json()["pruefpunkte"]
    faelle = [f"#/belege?t=pruefen&p={x['id']}" for x in punkte[:6]]                    # Prüfpunkte mit Belegwerten und Vorschlägen
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#depotwert")).to_contain_text(re.compile(r"\d"))           # vorher sichtbar
    p.locator("#verbergenBtn").click()
    expect(p.locator("#verbergenBtn")).to_have_text("Beträge zeigen")
    expect(p.locator("#depotwert")).not_to_contain_text(re.compile(r"\d"))
    expect(p.locator("#n-rendite")).to_contain_text(re.compile(r"\d+,\d %"))           # Prozente bleiben (Rendite pro Jahr)
    s.ctx.add_init_script(WAECHTER)
    for runde in ("an", "nach Neuladen"):
        for adresse in SEITEN:
            p = s.oeffne(adresse)
            if runde != "an":
                expect(p.locator("body")).to_have_class(re.compile(r"\bverborgen\b"))
            if adresse == "#/uebersicht":
                expect(p.locator("#cErtrag svg")).to_be_visible()
            _ueber_diagramme(p)
            _pruefen(p, f"{adresse} ({runde})")
            if runde == "an" and adresse in ("#/uebersicht", "#/kaeufe?k=3"):
                s.foto("verborgen" + adresse.strip("#/").replace("?", "-").replace("=", "-"))
        for adresse in faelle:
            p = s.oeffne(adresse)
            p.locator("#pfall").first.wait_for()
            s.ruhig()
            _pruefen(p, f"{adresse} ({runde})")
        assert p.evaluate("window.__lecks") == [], p.evaluate("window.__lecks")
    p = s.oeffne("#/ertraege")
    expect(p.locator("#seite")).to_contain_text(re.compile(r"\d"))               # Anzahlen bleiben
    p.keyboard.press("v")                                                          # wieder zeigen
    expect(p.locator("#ertrRechnung")).to_contain_text(re.compile(r"\d,\d\d €"))
    s.sauber()

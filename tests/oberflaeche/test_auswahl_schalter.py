"""Auswahl mit Erklärsatz (ui/felder.js) und Einstellungen, die sofort gelten (ui/schalter.js): überall gleich gebaut, gleich bedient."""
import json
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.test_meldungen_seite import lage  # noqa: F401
from tests.oberflaeche.seiten import SEITEN

ANSICHT = pytest.mark.parametrize("breite,schema", [(1440, "light"), (1440, "dark"), (390, "light"), (390, "dark")])
# Punkt vor dem Namen, Name in normaler Schrift, Zusatz darunter und leiser, Vorgabe zuerst, am Handy 44 px hoch
AUSWAHL = """wo => {
  const aus = [], hell = c => c.match(/[\\d.]+/g).map(Number).slice(0, 3).join();
  for (const f of [...document.querySelectorAll(wo + ' fieldset.optionen')].filter(n => n.checkVisibility())) {
    const l = f.querySelector(':scope > legend'), o = [...f.querySelectorAll('label.option')].filter(n => n.checkVisibility());
    if (!l || !l.textContent.trim()) aus.push('ohne legend');
    if (!o.length) aus.push('leer: ' + (l && l.textContent));
    const vorgabe = o.findIndex(x => x.textContent.includes('(Vorgabe)'));
    if (vorgabe > 0) aus.push('Vorgabe nicht zuerst: ' + o[vorgabe].textContent);
    for (const x of o) {
      const i = x.querySelector('input'), n = x.querySelector('.option-name'), z = x.querySelector('.es-zusatz'), t = x.textContent.slice(0, 40);
      if (i.getBoundingClientRect().right > n.getBoundingClientRect().left) aus.push('Punkt nicht vorn: ' + t);
      if (Number(getComputedStyle(n).fontWeight) > 400) aus.push('Name fett: ' + t);
      if (z && z.getBoundingClientRect().top < n.getBoundingClientRect().top + 10) aus.push('Zusatz nicht darunter: ' + t);
      if (z && hell(getComputedStyle(z).color) === hell(getComputedStyle(n).color)) aus.push('Zusatz nicht leiser: ' + t);
      if (innerWidth < 500 && x.getBoundingClientRect().height < 44) aus.push('kleiner als 44 px: ' + t);
    }
  }
  return aus; }"""


@pytest.mark.frist(300)
@pytest.mark.parametrize("breite", [1440, 390])
def test_jeder_punkt_steht_in_der_gemeinsamen_auswahl(seite_konto, breite):
    s = seite_konto(breite)
    gesehen = 0
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        fremd = p.evaluate("() => [...document.querySelectorAll('#seite input[type=radio]')].filter(n => !n.closest('fieldset.optionen > label.option')).map(n => n.name)")
        assert fremd == [], (name, fremd)
        assert p.evaluate(AUSWAHL, "#seite") == [], name
        gesehen += p.locator("#seite fieldset.optionen").count()
    assert gesehen >= 4                                         # Farben, Reihenfolge der Verkäufe, Steuern, Index
    s.sauber()


@ANSICHT
def test_auswahl_in_den_fenstern_der_benachrichtigungen(lage, breite, schema):  # noqa: F811
    """Dienst, Stufe und Anlass; mit den Pfeiltasten zu wechseln."""
    s, app, bote, n, _ = lage
    p = s.page
    p.set_viewport_size({"width": breite, "height": 900})
    p.emulate_media(color_scheme=schema)
    s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    p.locator("#formular fieldset.optionen").first.wait_for()
    assert p.evaluate(AUSWAHL, "#formular") == []
    dienst = p.locator("#formular input[name=dienst]")
    dienst.first.focus()
    p.keyboard.press("Space")
    p.keyboard.press("ArrowDown")
    expect(dienst.nth(1)).to_be_checked()
    stufen = p.locator("#formular fieldset.optionen", has=p.locator("input[name=stufe]"))
    expect(stufen.locator("label.option").first).to_contain_text("(Vorgabe)")
    expect(stufen.locator("input").first).to_be_checked()
    assert p.evaluate(AUSWAHL, "#formular") == []
    p.keyboard.press("Escape")
    p = s.oeffne("#/meldungen")
    p.evaluate("async () => { const m = await import('/js/ansichten/meldungen.js'); m.meldenBei({}); }")
    p.locator("#formular input[name=art]").first.wait_for()
    assert p.locator("#formular input[type=radio]:not(fieldset.optionen input)").count() == 0
    assert p.evaluate(AUSWAHL, "#formular") == []


def test_frage_beim_import_ist_dieselbe_auswahl(seite):
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    p.route(re.compile(r".*/api/import\?vorschau=1$"), lambda r: r.fulfill(json={
        "format": "csv", "summen": {}, "zeilen": [], "schon_importiert": False,
        "fragen": [{"frage": "datum", "text": "Wie steht das Datum in der Datei?", "antworten": [{"wert": "tmj", "text": "Tag zuerst"}, {"wert": "mtj", "text": "Monat zuerst"}]}]}))
    p.locator(".import-bereich input[type=file]").set_input_files([{"name": "muster.csv", "mimeType": "text/csv", "buffer": b"a;b\n1;2\n"}])
    frage = p.locator("#importVorschau .fr-klaerung")
    expect(frage).to_have_count(1)
    expect(frage.locator("[data-antwort]")).to_have_text(["Tag zuerst", "Monat zuerst"])            # eine Klärung wie jede andere, die Antworten sind Knöpfe
    assert p.evaluate(AUSWAHL, "#seite") == []


# --- sofort gültig ---
SOFORT = {   # Name: Seite, Bedienteil, was der Server ablehnt, vorher gewählt, sagt eine Meldung (weil man die Wirkung nicht sieht)
    "folge": ("#/einstellungen/berechnung", "#folge-lifo", r".*/api/einstellungen$", "#folge-fifo", "Rückgängig"),
    "index": ("#/einstellungen/berechnung", "#index-wahl .option:nth-of-type(3) input", r".*/api/indizes/standard$", "#index-wahl .option:nth-of-type(1) input", None),
}


@pytest.mark.parametrize("name", list(SOFORT))
def test_fehler_stellt_die_wahl_zurueck_und_sagt_den_grund_daneben(seite, name):
    adresse, ziel, pfad, vorher, _ = SOFORT[name]
    s = seite(390)
    p = s.oeffne(adresse)
    war = p.locator(ziel).evaluate("n => n.closest('fieldset').querySelector('input:checked').id")
    p.route(re.compile(pfad), lambda r: r.fulfill(status=503, json={"fehler": {"code": "belegt", "text": "Gerade belegt."}}) if r.request.method == "PUT" else r.fallback())
    p.locator(ziel).click(force=True)                            # nicht check(): Das sähe nach, ob die Wahl steht, und sie springt gleich zurück
    grund = p.locator("#seite fieldset.optionen + .fehlerband")
    expect(grund).to_be_visible()
    s.ruhig()
    expect(grund).to_be_visible()                                # bleibt stehen, kein Neuladen räumt ihn weg
    expect(p.locator(f"#{war}")).to_be_checked()
    expect(p.locator("#toast:visible")).to_have_count(0)
    p.unroute_all(behavior="ignoreErrors")
    p.locator(ziel).check(force=True)
    expect(p.locator("#toast")).to_be_visible()
    s.ruhig()
    expect(p.locator(ziel)).to_be_checked()
    expect(p.locator("#seite .fehlerband")).to_have_count(0)


def test_sofort_gueltig_mit_tastatur_und_rueckgaengig(seite):
    s = seite()
    p = s.oeffne("#/einstellungen/berechnung")
    p.locator("#folge-fifo").focus()
    p.keyboard.press("ArrowDown")
    expect(p.locator("#toast")).to_contain_text("Rückgängig")
    s.ruhig()
    expect(p.locator("#folge-lifo")).to_be_checked()
    expect(p.locator("#folge-lifo")).to_be_focused()             # weiter mit den Pfeiltasten
    p.locator("#toast button", has_text="Rückgängig").click()
    s.ruhig()
    expect(p.locator("#folge-fifo")).to_be_checked()
    s.oeffne("#/einstellungen/darstellung")                      # sofort gespeichert: beim Verlassen keine Rückfrage
    assert p.locator("dialog[open]").count() == 0
    s.sauber()


def test_keine_tafel_mischt_haken_mit_speichern(lage):  # noqa: F811
    """Benachrichtigungen pausieren: gilt sofort, ohne „Speichern“; die Zahlen daneben behalten, was getippt ist."""
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    gemischt = p.evaluate("""() => [...document.querySelectorAll('#seite form')].filter(f => f.querySelector('button[type=submit]') && f.querySelector('input[type=checkbox],input[type=radio]')).length""")
    assert gemischt == 0
    p.locator("input[name=sammel_min]").fill("17")
    gesendet = []
    p.on("request", lambda r: gesendet.append(json.loads(r.post_data)) if r.method == "PUT" else None)
    haken = p.locator("input[name=aus]")
    haken.focus()
    p.keyboard.press("Space")
    expect(p.locator("#toast")).to_contain_text("Gespeichert")
    s.ruhig()
    assert gesendet == [{"aus": True}]
    expect(haken).to_be_checked()
    expect(p.locator("input[name=sammel_min]")).to_have_value("17")
    p.route(re.compile(r".*/api/meldungen/einstellungen$"), lambda r: r.fulfill(status=503, json={"fehler": {"code": "belegt", "text": "Gerade belegt."}}))
    haken.click()
    expect(p.locator("label:has(input[name=aus]) + .fehlerband")).to_be_visible()
    expect(haken).to_be_checked()                                # sprang zurück

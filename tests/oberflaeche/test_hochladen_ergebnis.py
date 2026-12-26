"""Was aus jeder hochgeladenen Datei wurde, steht sofort und richtig da; Dateien lassen sich auf „Belege“ und ins Fenster
„Hinzufügen“ ziehen; „Eingaben verwerfen?“ ist ganz zu sehen; eine einzelne Frage steht nur einmal in der Liste. Nur erfundene Daten."""
import base64
import re

import pytest
from playwright.sync_api import expect

from tests.muster import pdf as M
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.test_zwei_depots_echt import _laden, zwei  # noqa: F401  (Fixture)

ZIEHEN = """(fl, dateien) => { const dt = new DataTransfer();
  for (const [name, b] of dateien) dt.items.add(new File([Uint8Array.from(atob(b), c => c.charCodeAt(0))], name, { type: 'application/pdf' }));
  const e = art => fl.dispatchEvent(new DragEvent(art, { dataTransfer: dt, bubbles: true, cancelable: true }));
  const angenommen = !e('dragover'); const gelb = !!document.querySelector('.drueber'); e('drop'); return [angenommen, gelb, !!document.querySelector('.drueber')]; }"""


def _neuer_kauf():
    """6 Weltaktien an einem Tag ohne andere Buchung: wird ohne Rückfrage eingetragen."""
    return M.pdf(M.abrechnung(name=("WELTAKTIEN ETF BEISPIEL",), wkn="ZZWELT", isin="ZZ00WELT0001", stueck="6", kurs="88,15", schluss="14.09.2026 / 10:05",
                              geld=(("Kurswert", "EUR", "528,90"), ("Provision", "EUR", "9,90"), ("XETRA-Kosten", "EUR", "0,70")),
                              ende=(("Belastung", "EUR", "539,50"),), datum="15. September 2026", valuta="16.09.2026", beleg="4711000777 / 000777"))


def _ziehen(flaeche, *dateien):
    assert flaeche.evaluate(ZIEHEN, [[n, base64.b64encode(b).decode()] for n, b in dateien]) == [True, True, False]


def _ergebnis(p):
    p.locator("#lauf button", has_text="Ausblenden").wait_for(timeout=120000)
    return p.locator("#lauf")


@pytest.mark.parametrize("weg", ["seite", "frage", "fenster"])
def test_dateien_hineinziehen(seite, weg):
    s = seite()
    p = s.oeffne("#/uebersicht" if weg == "fenster" else "#/belege")
    if weg == "fenster":
        p.locator("#einBtn").click()
    ziel = {"seite": "#seite h1", "frage": "#pfall", "fenster": "#ablageFenster"}[weg]
    _ziehen(p.locator(ziel), ("Kauf Welt.pdf", _neuer_kauf()), ("Kauf Welt noch einmal.pdf", _neuer_kauf() + b"\n"))
    lauf = _ergebnis(p)
    expect(p).to_have_url(re.compile("#/belege"))
    if weg == "fenster":
        expect(p.locator("#formular")).not_to_be_visible()
    s.ruhig(timeout=120000)
    expect(lauf.locator(".er-liste li")).to_have_count(2)
    expect(lauf).to_contain_text("Kauf Welt.pdf")
    s.sauber()


def test_ergebnis_nennt_sofort_was_gebucht_wurde(seite):
    s = seite()
    p = s.oeffne("#/belege")
    p.set_input_files("#datei", files=[datei("Kauf Welt.pdf", _neuer_kauf())])
    zeile = _ergebnis(p).locator(".er-liste li")
    expect(zeile).to_contain_text(re.compile("Kauf, 6 Stück Weltaktien"))                   # ohne die Seite zu wechseln
    expect(zeile.get_by_role("link", name="Kauf ansehen")).to_be_visible()
    s.foto("hochladen-ergebnis", ganz=False)
    s.sauber()


@pytest.mark.frist(600)
def test_depotauszug_mit_abweichungen(zwei):  # noqa: F811
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof())
    vorher = {x["id"] for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"]}
    _laden(s, Z.bericht_juni())
    neu = [x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["id"] not in vorher and x["art"] in ("bestand_abweichung", "eingang_ohne_beleg")]
    lauf = s.page.locator("#lauf")
    assert len(neu) == 2
    expect(lauf.locator(".lauf-summen")).to_have_text("2 Fragen, 1 Depotauszug verglichen")
    expect(lauf.locator(".er-liste").first).to_contain_text("Depotauszug, mit deinem Bestand verglichen")
    expect(lauf).not_to_contain_text("Passt zum vorhandenen Eintrag")
    expect(lauf).not_to_contain_text("schon vorhanden")
    lauf.get_by_role("link", name="2 Fragen klären").click()
    expect(s.page).to_have_url(re.compile("p=(%s)" % "|".join(str(x["id"]) for x in neu)))
    s.foto("hochladen-auszug", ganz=False)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_eingaben_verwerfen_ist_ganz_zu_sehen(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe")
    p.evaluate("import('/js/laden.js').then(m => m.eingabeDialog({ richtung: 'kauf', vor: {} }))")
    p.fill("#einForm input[name=stueck]", "5")
    p.keyboard.press("Escape")
    box = p.locator("#formular .verwerfen")
    expect(box).to_be_visible()
    # nichts verdeckt die Frage und ihre Knöpfe, und der Text hat Platz für ganze Wörter
    verdeckt = box.evaluate("""b => [b.querySelector('b'), ...b.querySelectorAll('button')].filter(k => { const r = k.getBoundingClientRect();
      const o = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return !(o && (k.contains(o) || o.contains(k) && b.contains(o))); }).map(k => k.textContent)""")
    assert verdeckt == []
    assert box.locator("b").evaluate("k => k.getBoundingClientRect().height") < 40
    s.foto("verwerfen", ganz=False)
    s.sauber()


@pytest.mark.frist(600)
def test_eine_einzelne_frage_steht_einmal_in_der_liste(zwei):  # noqa: F811
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_september())
    p = s.oeffne("#/belege")
    offen = [x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if not x["von_selbst"]]
    expect(p.locator(".pbereich:not([data-bereich=wartend])").first).to_be_visible()
    for b in p.locator(".pbereich:not([data-bereich=wartend])").all():
        if b.locator(".pgruppen a").count() and b.locator(".pliste:not(.pgruppen) li").count() == 1:
            raise AssertionError(b.inner_text())
    zahl = int(re.search(r"\d+", p.locator("#seite").get_by_role("link", name="Offene Fragen").inner_text()).group())
    assert zahl == len(offen)
    # die Frage selbst bleibt über ihre Adresse erreichbar
    for x in offen:
        s.oeffne(f"#/belege?t=pruefen&p={x['id']}")
        expect(p.locator(".pliste a[aria-current=true]")).to_have_count(1)
    s.sauber()


def test_aufgeklapptes_bleibt_offen_wenn_die_seite_gleich_danach_neu_zeichnet(seite):
    """Nach „Belege einlesen“ zeichnet die Seite das Ergebnis ein zweites Mal; ein Klick direkt davor darf nicht verloren gehen."""
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    offen = p.evaluate("""import('/js/ansichten/hinzufuegen.js').then(m => {
      const x = { dateien: [{ datei: 'a.pdf', ergebnis: 'neu_gebucht' }] }, bau = () => m.uploadErgebnis(x, () => {});
      const kiste = document.querySelector('#importVorschau'), alt = bau();
      kiste.replaceChildren(alt); alt.querySelector('details > summary').click();
      const neu = bau(); kiste.replaceChildren(neu);                               // im selben Zug, vor dem Ereignis „toggle“
      return [alt.querySelector('details').open, neu.querySelector('details').open]; })""")
    assert offen == [True, True]
    p.locator("#importVorschau .gruppen > details.gruppe").first.wait_for()
    p.locator("#importVorschau details > summary").first.click()
    expect(p.locator("#importVorschau details").first).not_to_have_attribute("open", re.compile(""))

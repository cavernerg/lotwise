"""Fragen zu vorhandenen Buchungen („bitte prüfen“) in der Gestaltung der Prüfliste: am Laptop und am Handy, hell und dunkel, mit
verborgenen Beträgen, samt Fokus und Rückmeldung. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_verbergen_luecken import LESBAR, _nachfrage
from tests.oberflaeche.test_zwei_depots_echt import _frage, _laden, zwei  # noqa: F401  (Fixture)

pytestmark = pytest.mark.frist(600)
LIND = "ZZ00LIND0009"


@pytest.fixture
def fraglich(zwei):  # noqa: F811
    """Drei Fragen wie aus der Neuprüfung, jede zu einer vorhandenen Buchung mit Beleg."""
    s = zwei
    _laden(s, Z.kauf_lindenhof())
    b = next(b for b in s.ersatz.echt(f"/api/buchungen?isin={LIND}")["buchungen"] if b["depot"] == "zweit")
    dok = s.ersatz.echt("/api/dokumente")["dokumente"][0]["id"]
    daten = {"buchungen": [b["id"]], "zeilen": [[dok, 1]], "kennung": None, "name": None, "stueck": 10}
    s.ids = {art: Z.frage(s.env, "kapitalmassnahme", art, isin=LIND, text=text, daten={**daten, **mehr}) for art, text, mehr in (
        ("steuer_pruefen", "Diese Belastung ist als Steuer zu einer Kapitalmaßnahme gebucht. Der Betrag passt eher zum Preis neuer Stücke. Stimmt die Buchung?", {}),
        ("gutschrift_pruefen", "Diese Gutschrift ist als Kapitalrückzahlung gebucht; die Bank nennt keine Art. Stimmt die Buchung?", {}),
        ("anrecht_pruefen", "Der Name „LINDENHOF HOLZ AG ANR.“ stimmt nur im ersten Wort mit Lindenhof Immobilien AG überein. Stimmt die Zuordnung?",
         {"kennung": "ZZ00SPIT0007", "name": "LINDENHOF HOLZ AG ANR."}))}
    return s


# Teile der Frage, die aus ihr herausragen, abgeschnitten sind oder sich überdecken
SCHIEF = """() => { const f = document.querySelector('#pfall'), r = f.getBoundingClientRect(), aus = [];
  for (const n of f.querySelectorAll('td,th,button,a,input,p,h2,h3')) { const b = n.getBoundingClientRect();
    if (!b.width || n.closest('[hidden]')) continue;
    if (b.left < r.left - 1 || b.right > r.right + 1) aus.push('ragt heraus: ' + n.textContent.slice(0, 30));
    const s = n.closest('.tab-scroll'); if (s && b.right > s.getBoundingClientRect().right + 1) aus.push('abgeschnitten: ' + n.textContent.slice(0, 30)); }
  const k = [...f.querySelectorAll('button,a.knopf,input,.fr-belege-auf a')].filter(n => n.checkVisibility()).map(n => [n, n.getBoundingClientRect()]).filter(([, b]) => b.width);
  k.forEach(([a, x], i) => k.slice(i + 1).forEach(([c, y]) => { if (!a.contains(c) && x.left < y.right - 1 && y.left < x.right - 1 && x.top < y.bottom + 3 && y.top < x.bottom + 3)
    aus.push('zu dicht: ' + (a.textContent || a.name) + ' / ' + (c.textContent || c.name)); }));
  return aus; }"""
# alles, was man lesen oder vorgelesen bekommt
ALLES = """() => { const f = document.querySelector('#pfall'); return [f.innerText, ...[...f.querySelectorAll('[title],[aria-label],[data-l]')].flatMap(n => [n.title, n.getAttribute('aria-label')])].join(' | '); }"""


@pytest.mark.parametrize("breite,schema", [(1440, "light"), (1440, "dark"), (390, "light"), (390, "dark")])
def test_fragen_stehen_geordnet_da(fraglich, browser, breite, schema):
    s = Seite(browser, fraglich.basis, breite, schema)
    try:
        for art, pid in fraglich.ids.items():
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            fall = p.locator("#pfall")
            fall.locator(".fr-eintrag table").wait_for()
            s.ruhig()
            assert p.evaluate(SCHIEF) == [], art
            zeile = fall.locator(".fr-eintrag table")
            for was in ("06.01.2026", "Kauf", "Lindenhof Immobilien AG", "10", "209,90 €"):
                expect(fall if breite == 390 else zeile).to_contain_text(was)                       # am Handy steht Gleiches unter „Angaben stimmen überein“
            expect(p.locator(".reiter .zahl")).to_have_text("4")                                     # die Einträge gibt es ja schon
            expect(fall.locator(".knopf.haupt")).to_have_count(0)                                    # das weiß nur der Nutzer
            expect(fall.locator("[data-antwort=stimmt]")).to_have_text("Gehört zu Lindenhof Immobilien AG" if art == "anrecht_pruefen" else "209,90 € als Kauf behalten")
            if breite == 390:
                assert min(b.bounding_box()["height"] for b in fall.locator(".fr-antworten .knopf, .knopfreihe .knopf").all()) >= 44
            s.foto("fraglich-" + art)
            s.sauber()
            # Beträge verbergen: weder Betrag noch Stückzahl, auch nicht in Titel, Beschriftung oder Maske
            knopf = p.locator("#verbergenBtn:visible, #verbergenBtn2:visible")
            knopf.click()
            fall.locator(".fr-eintrag table").wait_for()
            s.ruhig()
            text = p.evaluate(ALLES)
            assert "209" not in text and not re.search(r"\b10\b", text), text
            assert p.evaluate(SCHIEF) == [], art
            s.foto(f"fraglich-{art}-verborgen")
            if art != "anrecht_pruefen":
                fall.locator("button", has_text="Andere Art wählen").click()
                p.locator("#formular[open] select[name=art]").wait_for()
                assert p.evaluate(LESBAR) == []
                p.locator("#formular button:visible", has_text="Abbrechen").first.click()
                expect(p.locator("#formular[open]")).to_have_count(0)
                expect(fall.locator("button", has_text="Andere Art wählen")).to_be_focused()
            knopf.click()
            s.sauber()
    finally:
        s.schliessen()


def test_original_wird_bei_verborgenen_betraegen_erst_nach_rueckfrage_geoeffnet(fraglich):
    s = fraglich
    p = s.oeffne(f"#/belege?t=pruefen&p={s.ids['steuer_pruefen']}")
    p.locator("#verbergenBtn").click()
    p.locator("#pfall .fr-eintrag table").wait_for()
    s.ruhig()
    neu = _nachfrage(p, lambda: p.locator("#pfall a", has_text="Beleg ansehen").click(), p.expect_popup)
    neu.close()


def test_rueckmeldung_sagt_was_geschehen_ist(fraglich):
    """Nach der Antwort ein verständlicher Satz und gleich die nächste Frage; „eingetragen“ nur, wenn etwas eingetragen wurde."""
    s = fraglich
    p = s.oeffne(f"#/belege?t=pruefen&p={s.ids['steuer_pruefen']}")
    p.locator("#pfall button", has_text="Als Kauf behalten").click()
    expect(p.locator("#toast")).to_contain_text("Erledigt: Buchung bestätigt.")
    p.wait_for_url(re.compile(rf"p={s.ids['gutschrift_pruefen']}\b"))
    p = s.oeffne(f"#/belege?t=pruefen&p={s.ids['anrecht_pruefen']}")
    p.locator("#pfall button", has_text="Anderes Papier wählen").click()               # zeigt das Feld
    p.locator("#pfall input[name=isin]").fill("Kranich")
    p.locator("#rechtPapierListe li[data-isin=ZZ00KRAN0005]").click()
    p.locator("#pfall button", has_text="Diesem Papier zuordnen").click()
    expect(p.locator("#toast")).to_contain_text("Erledigt: Zuordnung und Buchungen geändert.")
    s.sauber()


def test_zuruecknehmen_sagt_dass_neu_gefragt_wird(fraglich):
    s = fraglich
    p = s.oeffne(f"#/belege?t=pruefen&p={s.ids['gutschrift_pruefen']}")
    p.locator("#pfall button", has_text="Buchung zurücknehmen und neu fragen").click()
    expect(p.locator("#toast")).to_contain_text("Erledigt: zurückgenommen, Lotwise fragt neu.")
    s.sauber()


@pytest.mark.parametrize("breite,schema", [(1440, "light"), (390, "dark")])
def test_gutschrift_ohne_art_ist_eine_ruhige_auswahl(zwei, browser, breite, schema):  # noqa: F811
    """Drei gleichwertige Möglichkeiten, keine hervorgehoben; jeder Knopf sagt, was danach eingetragen ist."""
    _laden(zwei, Z.kauf_lindenhof(), Z.auszug_juli(Z.KAPITAL))
    f = _frage(zwei, art="kapitalmassnahme", unterart="konto")
    s = Seite(browser, zwei.basis, breite, schema)
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={f['id']}")
        expect(p.locator(".vorschlaege .vorschlag button")).to_have_text(
            ["Kapitalrückzahlung über 6,00 € am 15.07.2026 eintragen", "Dividende über 6,00 € am 15.07.2026 eintragen", "Verkauf von 10 Stück am 15.07.2026 für 6,00 € eintragen"])
        expect(p.locator(".vorschlaege button.haupt")).to_have_count(0)
        s.ruhig()
        assert p.evaluate(SCHIEF) == []
        s.foto("gutschrift-auswahl")
        s.sauber()
    finally:
        s.schliessen()

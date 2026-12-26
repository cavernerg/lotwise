"""Belege und Fragen: ein Schritt steht einmal da, das Ergebnis des Hochladens trennt Neues von Vorhandenem, Meldungen nennen den
Grund, und gesperrte Knöpfe sagen, was fehlt. Nur Musterdaten."""
import json
import re

import pytest
from playwright.sync_api import expect

from lotwise.einlesen import gruppen

from tests.oberflaeche.belege_muster import datei, dividende_pola
from tests.oberflaeche.test_ablaeufe import hochladen


def _frage(i, **mehr):
    return {"id": i, "art": "unbekanntes_layout", "unterart": "unbekannt", "dokument_id": None, "isin": None, "buchung_id": None, "text": "Nicht erkannt.",
            "daten": {}, "antworten": ["ignorieren"], "vorschlaege": [], "status": "offen", "erstellt": "2026-12-10T08:00:00Z", "depot": None, **mehr}


def _liste(s, fragen):
    aus = {"pruefpunkte": fragen, "naechster_schritt": gruppen.naechster_schritt(gruppen.einordnen(fragen, [], []))}      # Gruppe und Rang nennt der Server
    s.page.route(re.compile(r".*/api/pruefliste$"), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(aus)))


def test_naechster_schritt_steht_einmal(seite):
    s = seite()
    _liste(s, [_frage(900 + i, art="unbekanntes_papier", unterart=None, isin=f"ZZ00NEUE000{i}", antworten=["anlegen", "ignorieren"]) for i in (1, 2)])
    p = s.oeffne("#/belege")
    expect(p.locator("#h-frage")).to_have_text("2 Papiere anlegen")
    expect(p.locator("#naechsterSchritt")).to_have_text("Papiere ansehen und anlegen")
    expect(p.locator("#seite button", has_text="Papiere ansehen und anlegen")).to_have_count(1)
    expect(p.locator("#pfall .knopf.haupt")).to_have_count(1)
    s.sauber()


def test_alle_ignorieren_ist_leise_und_am_ende(seite):
    s = seite()
    _liste(s, [_frage(900 + i) for i in range(25)])
    p = s.oeffne("#/belege")
    expect(p.locator(".pliste-box .pliste a")).to_have_text(["25 Dateien kennt Lotwise nicht"])     # gleichartige Fragen: eine Zeile, rechts alle
    k = p.locator("#seite button", has_text="Alle 25 schließen")
    expect(k).to_have_class(re.compile(r"\bleise\b"))
    expect(p.locator("#pfall .knopf.haupt")).to_have_count(0)
    expect(p.locator("#pfall .pliste a")).to_have_count(25)
    unten = p.locator("#pfall .pliste").first.evaluate("u => u.getBoundingClientRect().bottom")
    assert k.evaluate("k => k.getBoundingClientRect().top") >= unten
    s.sauber()


def _hochladen(s, dateien, summen):
    s.page.route(re.compile(r".*/api/dokumente$"), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(
        {"dateien": dateien, "summen": summen, "datenstand": 1})) if r.request.method == "POST" else r.continue_())
    p = s.oeffne("#/belege")
    p.set_input_files("#datei", files=[{"name": d["datei"], "mimeType": "application/pdf", "buffer": b"%PDF-1.4 x"} for d in dateien])
    p.locator("#lauf button", has_text="Ausblenden").wait_for()
    return p


def test_ergebnis_trennt_neu_und_vorhanden(seite):
    s = seite()
    arten = ["neu_gebucht"] * 3 + ["verknuepft"] + ["bestaetigt"] * 4 + ["pruefliste"] * 4
    p = _hochladen(s, [{"datei": f"beleg {i}.pdf", "ergebnis": a, "buchungen": [], "pruefpunkte": []} for i, a in enumerate(arten)],
                   {"neu_gebucht": 3, "verknuepft": 1, "bestaetigt": 4, "pruefliste": 4})
    expect(p.locator("#lauf .lauf-summen")).to_have_text("3 eingetragen, 1 deiner Buchung zugeordnet, 4 Fragen, 4 schon vorhanden")


def test_beschaedigte_datei_sagt_was_ist(seite):
    s = seite()
    p = _hochladen(s, [{"datei": "kaputt.pdf", "ergebnis": "abgewiesen", "grund": "kein PDF"}], {"abgewiesen": 1})
    expect(p.locator("#lauf .selbst")).to_contain_text("Die Datei ist beschädigt oder kein echtes PDF.")


def test_rechenprobe_entscheidung_vor_dem_bild(seite):
    """Ein Beleg mit offener Probe: Titel, Satz und Rechnung in Euro, der Unterschied gestrichelt, die Antworten neben dem Bild,
    genau ein Hauptknopf; wer gegen die Rechnung entscheidet, bestätigt es mit einem Haken."""
    from tests.oberflaeche.test_ablaeufe import hochladen
    from tests.oberflaeche.belege_muster import datei, dividende_pola
    s = seite()
    hochladen(s, datei("Dividende Polarstern.pdf", dividende_pola("36,99 EUR")))
    pp = next(x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "rechenprobe")
    p = s.oeffne(f"#/belege?t=pruefen&p={pp['id']}")
    probe = p.locator("#probe")
    probe.locator("tr").first.wait_for()
    expect(p.locator("#h-frage")).to_have_text("Stimmt die Rechnung auf diesem Beleg?")
    expect(p.locator("#pfall .pfall-text")).to_contain_text("36,99")
    expect(probe).to_contain_text("36,97")
    expect(probe.locator("tr", has_text="Unterschied").locator(".r.offen")).to_contain_text("0,02")
    expect(p.locator("#pfall .knopf.haupt")).to_have_count(1)
    assert p.locator("#trotzdem").evaluate("k => k.getBoundingClientRect().bottom") <= 900                       # ohne Blättern erreichbar
    p.locator("#trotzdem").click()
    expect(p.locator("#formular button.haupt")).to_be_disabled()           # gesperrt, bis der Haken darüber sitzt
    p.locator("#formular input[type=checkbox]").check()
    expect(p.locator("#formular button.haupt")).to_be_enabled()
    s.sauber()


def test_ohne_kurs_kein_boersenwert(seite):
    s = seite()
    p = s.oeffne("#/belege?t=pruefen&p=1")
    f = p.locator("#pfall")
    f.locator("input[name=netto]").wait_for()
    expect(f).to_contain_text("Für diesen Tag fehlt ein Kurs.")
    expect(f.locator("button", has_text="Börsenwert")).to_have_count(0)
    expect(f).not_to_contain_text("Börsenwert am Eingangstag")
    s.sauber()


@pytest.mark.frist(900)
def test_sechs_fragen_nur_mit_der_tastatur(seite):
    """Nach jeder Antwort steht der Fokus auf dem Titel der nächsten Frage; die letzte Antwort lässt sich zurücknehmen."""
    s = seite()
    p = s.page
    hochladen(s, *[datei(f"Polarstern {i}.pdf", dividende_pola(f"36,{i} EUR")) for i in (90, 91, 92, 93, 94, 95)])
    offen = [x["id"] for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "rechenprobe"]
    assert len(offen) == 6
    s.oeffne(f"#/belege?t=pruefen&p={offen[0]}")
    for _ in offen:
        for _ in range(80):
            p.keyboard.press("Tab")
            if p.evaluate("!!document.activeElement.closest('#pfall [data-antwort=ignorieren]')"):
                break
        frage = p.url
        p.keyboard.press("Enter")
        expect(p.locator("#formular button", has_text="Abbrechen")).to_be_focused()       # Enter allein beantwortet nichts
        p.keyboard.press("Tab")
        p.keyboard.press("Enter")
        expect(p.locator("#formular[open]")).to_have_count(0)
        expect(p).not_to_have_url(frage)
        s.ruhig()
        expect(p.locator("#h-frage")).to_be_focused()
    assert not [x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "rechenprobe"]
    p.locator("#toast button").focus()
    p.keyboard.press("Enter")
    p.locator("#toast", has_text="wieder geöffnet").wait_for()
    assert len([x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "rechenprobe"]) == 1
    s.sauber(erlaubt=("Failed to load resource",))

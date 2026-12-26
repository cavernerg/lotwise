"""Massenupload: 200 erfundene PDFs in Paketen gegen den echten Server; 429 und ein Verbindungsabbruch werden mit Pause
wiederholt, Fortschritt sichtbar, anhalten und fortsetzen, Warnung beim Verlassen, Zusammenfassung statt 300 Zeilen;
dieselben Dateien noch einmal ergeben nur „schon vorhanden“."""
import json
import re

import pytest
from playwright.sync_api import expect

from lotwise.lesen import kind
from tests.kinder_vorab import kinder_vorab
from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import datei

ANZAHL = 200


@pytest.fixture(autouse=True)
def _kinder_vorab():
    with kinder_vorab(kind):
        yield


def _pdfs():
    return [datei(f"Mitteilung {i:04d}.pdf", M.pdf([[(15, 1, "Mitteilung der Musterbank"), (15, 3, f"Schreiben Nummer {i:04d}"),
                                                     (15, 5, "Bitte bewahren Sie dieses Schreiben auf.")]])) for i in range(ANZAHL)]


@pytest.mark.frist(2400)
def test_massenupload_in_paketen(seite):
    s = seite()
    p = s.oeffne("#/belege")
    dateien = _pdfs()
    anfragen, gestoert = [], {"429": False, "abbruch": False}

    def stoeren(route):
        anfragen.append(1)
        if len(anfragen) == 2 and not gestoert["429"]:
            gestoert["429"] = True
            return route.fulfill(status=429, body="")
        if len(anfragen) == 4 and not gestoert["abbruch"]:
            gestoert["abbruch"] = True
            return route.abort()
        route.continue_()
    p.route(re.compile(r".*/api/dokumente$"), stoeren)
    # bis zum Abbruch der vierten Anfrage (nach 429 und Pause); die Seite zeigt den Fortschritt, die Warnung beim Verlassen steht
    with p.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/api/dokumente"), timeout=ANZAHL * 6000):
        p.set_input_files("#datei", files=dateien)
        expect(p.locator("#lauf")).to_contain_text(f"von {ANZAHL}")
        expect(p.locator("body")).to_have_attribute("data-upload", "laeuft")
        expect(p.locator("#lauf")).to_contain_text("Lass dieses Fenster offen, bis alle Dateien hochgeladen sind.")
    assert gestoert["429"] and gestoert["abbruch"]
    expect(p.locator("#lauf")).to_contain_text(re.compile(r"Die Verbindung ist weg\. Lotwise versucht es weiter, \d+ Dateien warten\."))
    p.locator("#nav a, #tabbar a").filter(has_text=re.compile("^Papiere$")).locator("visible=true").first.click()   # App bleibt bedienbar
    p.locator("table.t, .liste").first.wait_for()
    p.locator("#nav a, #tabbar a").filter(has_text="Belege").locator("visible=true").first.click()
    p.locator("#lauf button", has_text="Anhalten").click()
    p.locator("#lauf button", has_text="Fortsetzen").wait_for(timeout=120000)
    stand = p.locator("#lauf h2").inner_text()
    s.foto("upload-angehalten", ganz=False)
    p.locator("#lauf button", has_text="Fortsetzen").click()
    p.locator("#lauf h2", has_text=f"Von {ANZAHL} Dateien ist noch keine eingetragen").wait_for(timeout=ANZAHL * 6000)   # Server unter Last bis ~3 s je PDF
    s.ruhig(timeout=120000)                                          # neuer Stand geladen, Upload ganz fertig (ohne data-upload)
    assert stand != f"{ANZAHL} von {ANZAHL} Dateien gelesen"
    lauf = p.locator("#lauf")
    summen = lauf.locator(".lauf-summen").inner_text()                # eine Zeile mit Summen; zusammen die Dateizahl
    assert sum(int(x.replace(".", "")) for x in re.findall(r"([\d.]+) ", summen)) == ANZAHL, summen
    gruppe = lauf.locator(".gruppen > details.gruppe").first
    expect(gruppe.locator("summary")).to_contain_text(f"{ANZAHL} Dateien")
    expect(gruppe.locator("li")).to_have_count(10)                     # Fragen stehen offen da, erst zehn
    gruppe.locator("button", has_text=f"alle {ANZAHL} zeigen").click()
    expect(gruppe.locator("li")).to_have_count(ANZAHL)
    s.foto("upload-zusammenfassung", ganz=False)
    # Neustart nach Abbruch: dieselben Dateien noch einmal ergeben nur „schon vorhanden“
    p.unroute(re.compile(r".*/api/dokumente$"))
    p.locator("#lauf button", has_text="Ausblenden").click()
    p.set_input_files("#datei", files=dateien)
    expect(p.locator("#lauf .lauf-summen")).to_have_text(f"{ANZAHL} schon vorhanden", timeout=ANZAHL * 6000)
    s.sauber(erlaubt=("429", "ERR_FAILED", "Failed to load resource"))


def test_pruefliste_viele_punkte_gruppiert_und_gesammelt_ignoriert(seite):
    """Hunderte gleicher Punkte: nach Art filtern, eine Zeile für alle, rechts jede einzeln, gesammelt weglassen (nie eintragen)."""
    s = seite()
    p = s.oeffne("#/belege")
    p.set_input_files("#datei", files=_pdfs()[:40])
    expect(p.locator("#lauf")).to_contain_text("Von 40 Dateien ist noch keine eingetragen", timeout=300000)
    assert any("40 Dateien" in z for z in s.einzelheiten()[:1])                     # nach Grund zusammengefasst
    s.ruhig()
    s.oeffne("#/belege?t=pruefen")
    p.locator(".pfilter select").select_option("dateien")
    p.wait_for_url(re.compile(r"pa=dateien"))
    expect(p.locator(".pliste-box .pliste a")).to_have_text(["40 Dateien ohne etwas zum Eintragen ablegen", "40 Dateien kennt Lotwise nicht"])
    p.locator(".pliste-box .pliste a", has_text="40 Dateien kennt").click()
    gruppe = p.locator("#pfall")
    expect(gruppe.locator(".pliste li")).to_have_count(40)
    expect(gruppe.locator(".pliste li .t1").first).to_have_text("Was ist das für ein Beleg?")
    expect(gruppe.locator(".pliste li .t2").first).to_contain_text(re.compile(r"Mitteilung \d+\.pdf"))
    gruppe.locator(".pliste a").first.click()
    fall = p.locator("#pfall")
    p.wait_for_function("() => { const b = document.querySelector('#pfall .blatt-bild'), i = b && b.querySelector('img');"
                        " return i && i.naturalWidth > 0 && b.getBoundingClientRect().height > 300; }")   # ganze erste Seite
    expect(fall.locator(".knopf.haupt")).to_have_count(1)
    expect(fall.locator("button", has_text="So eintragen")).to_have_count(0)         # nichts gelesen: kein „So eintragen“
    s.foto("pruefliste-gruppen", ganz=False)
    fall.locator(".fr-zurueck a", has_text="Alle 40 dieser Art").click()
    with p.expect_request(lambda r: "/api/pruefliste/" in r.url and r.method == "POST") as a:
        gruppe.locator("button", has_text="Alle 40 schließen").click()              # ein Klick; „Rückgängig“ holt alle zurück
    assert json.loads(a.value.post_data)["antwort"] == "ignorieren"
    p.locator("#toast", has_text="40 Fragen geschlossen").wait_for(timeout=120000)
    with p.expect_request(lambda r: r.url.endswith("/api/pruefliste/wieder_oeffnen") and r.method == "POST") as w:
        p.locator("#toast button").click()                                          # Rückgängig: alle 40 wieder offen
    assert len(json.loads(w.value.post_data)["ids"]) == 40
    p.locator("#toast", has_text="40 Fragen wieder geöffnet").wait_for()
    assert len(s.ersatz.echt("/api/pruefliste?art=unbekanntes_layout")["pruefpunkte"]) == 40
    # einzeln: ignorieren, dann unter „Erledigt“ wieder öffnen
    eins = s.ersatz.echt("/api/pruefliste?art=unbekanntes_layout")["pruefpunkte"][0]
    s.ersatz.echt(f"/api/pruefliste/{eins['id']}", {"antwort": "ignorieren", "werte": {}})
    s.oeffne("#/belege?t=erledigt")
    p.locator(".erledigt-l button", has_text="Wieder öffnen").first.click()
    p.locator("#toast", has_text="Frage wieder geöffnet").wait_for()
    s.sauber()


def test_upload_speicher_voll_haelt_an(seite):
    """507: anhalten, sagen was zu tun ist; nach „Fortsetzen“ läuft der Rest."""
    s = seite()
    p = s.oeffne("#/belege")
    voll = []
    def speicher(route):
        if not voll:
            voll.append(1)
            return route.fulfill(status=507, content_type="application/json", body='{"fehler": {"code": "intern", "text": "Speicher voll"}}')
        route.continue_()
    p.route(re.compile(r".*/api/dokumente$"), speicher)
    p.set_input_files("#datei", files=_pdfs()[:3])
    p.locator("#lauf", has_text="Der Speicher des Servers ist voll. Hochgeladen sind 0 von 3.").wait_for()
    p.locator("#lauf button", has_text="Fortsetzen").click()
    p.locator("#lauf button", has_text="Ausblenden").wait_for(timeout=120000)
    s.sauber(erlaubt=("507",))

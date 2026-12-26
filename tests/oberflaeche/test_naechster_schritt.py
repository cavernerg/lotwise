"""Der nächste Schritt ist die erste Frage: sie steht gleich offen da, vor ihr die Aufgabe, die viele auf einmal löst;
noch kein Beleg → „Noch keine Belege“; Verarbeitung im Hintergrund → Hinweis. (Depots/Konten und Papiere: test_erster_import,
test_papiere_sammeln.)"""
import json
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite


@pytest.mark.parametrize("breite", [1440, 390])
def test_pruefall_oeffnet_die_erste_frage_auch_per_tastatur(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/belege")                                                      # Musterdepot: ein offener Kaufpreis
    expect(p.locator("#h-frage")).to_be_visible()                                 # die erste Frage steht ohne Umweg da, auch am Handy
    haupt = p.locator("#pfall [data-antwort=wert]")
    expect(haupt).to_be_disabled()                                                # bis ein Kaufpreis dasteht
    # am Laptop ist die Antwort ohne Blättern da; am Handy steht vor ihr, was der Beleg sagt (Aufbau jeder Frage, Richtlinie 15)
    zuerst = haupt if breite > 500 else p.locator("#pfall .fr-quelle table")
    assert zuerst.evaluate("k => k.getBoundingClientRect().bottom") <= p.viewport_size["height"] - (0 if breite > 500 else 54)
    erste = s.ersatz.echt("/api/pruefliste")["pruefpunkte"][0]
    eintrag = p.locator(".pliste a").first
    expect(eintrag).to_have_attribute("aria-current", "true")
    eintrag.focus()
    p.keyboard.press("Enter")
    p.wait_for_url(re.compile(rf"p={erste['id']}(&|$)"))
    expect(p.locator("#pfall")).to_be_visible()
    s.foto("naechster-schritt", ganz=False)
    s.sauber()


def test_hinweis_wenn_im_hintergrund_belege_laufen(seite):
    s = seite()
    def status(route):
        j = json.loads(route.fetch().text())
        j.setdefault("belege", {})["wartend"] = 7
        route.fulfill(status=200, content_type="application/json", body=json.dumps(j))
    s.page.route(re.compile(r".*/api/status$"), status)
    p = s.oeffne("#/belege")
    expect(p.locator(".fr-laeuft")).to_contain_text("werden 7 Belege im Hintergrund verarbeitet")
    s.sauber()


def test_nichts_offen_kein_bereich(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    con = sqlite3.connect(ms.datenbank(env)); con.execute("DELETE FROM depot"); con.commit(); con.close()
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/belege")
            expect(p.locator("#h-frage")).to_have_text("Noch keine Belege")
            expect(p.locator("#ablage")).to_contain_text("Oder zieh die Dateien hierher.")
            expect(p.locator(".pliste a, #naechsterSchritt")).to_have_count(0)
            s.sauber()
        finally:
            s.schliessen()


@pytest.mark.parametrize("breite", [1280, 390])
def test_waehrend_des_uploads_kompakt_und_naechster_schritt_ohne_blaettern(browser, tmp_path, breite):
    """Während eines Uploads: nur Fortschritt und Summen, keine Dateilisten; „Nächster Schritt“ direkt darunter und ohne
    Blättern sichtbar (1280 × 720 und Handy); bei offenen Depotfragen der Rat, erst fertig hochzuladen."""
    from tests.muster import pdf as M
    from tests.oberflaeche.belege_muster import datei, ohne_depot_und_ohne_automatik
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    ohne_depot_und_ohne_automatik(ms.datenbank(env))
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis, breite)
        if breite > 500:
            s.page.set_viewport_size({"width": 1280, "height": 720})
        try:
            p = s.oeffne("#/belege")
            p.set_input_files("#datei", files=[datei("Kauf.pdf", M.pdf(M.abrechnung()))])
            expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
            s.ruhig(timeout=300000)
            p.locator("#lauf button", has_text="Ausblenden").click()
            gehalten = []
            def halten(route):
                if route.request.method != "POST":
                    return route.continue_()
                if gehalten:                                                        # zweites Paket bleibt hängen: Upload läuft weiter
                    gehalten.append(route); return
                gehalten.append(None)
                teile = re.findall(rb'filename="([^"]*)"', route.request.post_data_buffer)
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "dateien": [{"datei": t.decode(), "ergebnis": "ohne_buchungsinhalt", "dokument_id": 900 + i} for i, t in enumerate(teile)],
                    "summen": {"ohne_buchungsinhalt": len(teile)}, "datenstand": 1}))
            p.route(re.compile(r".*/api/dokumente$"), halten)
            mini = [datei(f"Mitteilung {i}.pdf", b"%PDF-1.4\n%%EOF\n" + str(i).encode()) for i in range(30)]
            p.set_input_files("#datei", files=mini)
            lauf = p.locator("#lauf")
            expect(lauf.locator(".lauf-summen")).to_have_text("25 ohne etwas zum Eintragen")
            expect(lauf.locator(".ergebnisse li")).to_have_count(0)                      # keine Dateilisten
            schritt = p.locator("#pfall")
            expect(schritt).to_contain_text("Am besten warten, bis alles hochgeladen ist")
            expect(schritt.locator("#h-frage")).to_have_text("Welches Depot ist das?")            # eine einzelne Nummer steht als Frage selbst da
            unten = schritt.locator("#h-frage").evaluate("k => k.getBoundingClientRect().bottom")
            assert unten <= p.viewport_size["height"], unten                               # ohne Blättern sichtbar
            s.foto("upload-kompakt", ganz=False, ruhig=False)
            for r in gehalten[1:]:
                r.abort()
        finally:
            s.schliessen()

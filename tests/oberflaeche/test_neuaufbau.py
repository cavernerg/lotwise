"""Ein neuer Stand aus dem Hintergrund (Ende eines Uploads) darf nichts verlieren, was man gerade eingibt: getippte, noch nicht
gesendete Werte, Auswahl, Fokus und Scrollposition bleiben. Erst ohne offene Eingaben wird die Seite neu aufgebaut."""
import re

from playwright.sync_api import expect

from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import bestandsbericht, datei
from tests.oberflaeche.test_zwei_depots import andere_angaben


def _mitteilung(n):
    return datei(f"Mitteilung {n}.pdf", M.pdf([[(15, 1, "Mitteilung der Musterbank"), (15, 3, f"Schreiben Nummer {n}")]]))


def test_upload_ende_behaelt_eingaben_im_pruefpunkt(seite):
    s = seite()
    p = s.page
    s.oeffne("#/belege")
    p.set_input_files("#datei", files=[datei("Kundenreporting.pdf", bestandsbericht(s.ersatz.echt("/api/depot"), mehr={"ZZ00LIND0009": 40}))])
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
    pp = next(x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "eingang_ohne_beleg")
    s.oeffne(f"#/belege?p={pp['id']}")
    andere_angaben(p)
    netto = p.locator("#eobForm input[name=netto]")
    netto.fill("1.080,00")                                                     # getippt, noch nicht gesendet
    netto.focus()
    p.set_input_files("#datei", files=[_mitteilung(1)])                         # nebenbei ein weiterer Beleg
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
    s.ruhig()
    expect(netto).to_have_value("1.080,00")
    assert p.locator("#eobForm").evaluate("f => f.isConnected")                   # dasselbe Formular, nicht neu gebaut
    s.sauber()


def test_upload_ende_ohne_eingaben_behaelt_scrollposition(seite):
    s = seite()
    p = s.page
    s.oeffne("#/belege?t=alle")
    expect(p.locator("#seite table, #seite .liste").first).to_be_visible()
    p.evaluate("() => window.scrollTo(0, 400)")
    anker = p.locator("#seite nav.reiter")                                       # was man sieht, bleibt an seinem Platz
    oben = anker.evaluate("n => n.getBoundingClientRect().top")
    p.set_input_files("#datei", files=[_mitteilung(n) for n in range(1, 4)])
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
    expect(p.locator("#lauf")).to_contain_text("Von 3 Dateien ist noch keine eingetragen")
    s.ruhig()                                                                  # auch der neue Stand ist da
    assert p.evaluate("() => scrollY") > 0
    assert abs(anker.evaluate("n => n.getBoundingClientRect().top") - oben) < 2
    s.sauber()


def test_importauswahl_bleibt_beim_neuzeichnen(seite):
    from tests.oberflaeche.test_ablaeufe import LOTWISE_CSV
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    p.set_input_files("#importDatei", files=[datei("lotwise.csv", LOTWISE_CSV, "text/csv")])
    zeile = p.locator("#importVorschau tbody tr", has_text="1.500")
    expect(zeile.locator("input")).to_be_checked()
    zeile.locator("input").uncheck()
    p.locator("#hellDunkel button").last.click()   # Darstellung wechseln zeichnet die Seite neu
    expect(p.locator("#importVorschau tbody tr", has_text="1.500").locator("input")).not_to_be_checked()
    s.sauber()


def test_erneut_versuchen_nach_verbindungsabbruch_behaelt_eingaben(seite):
    import re
    s = seite()
    p = s.page
    pp = next(x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "einstand_offen")
    s.oeffne(f"#/belege?t=pruefen&p={pp['id']}")
    feld = p.locator("#pfall input[name=netto]")
    feld.fill("950,00")                                                         # getippt, noch nicht gesendet
    p.route(re.compile(r".*/api/.*"), lambda r: r.abort())
    p.evaluate("window.dispatchEvent(new Event('lotwise:neu'))")
    p.locator("#baender .fehlerband", has_text="Keine Verbindung").wait_for()
    p.unroute(re.compile(r".*/api/.*"))
    p.locator("#baender button", has_text="Noch einmal verbinden").click()
    expect(p.locator("#baender .fehlerband")).to_have_count(0)
    s.ruhig()
    expect(feld).to_have_value("950,00")
    s.sauber(erlaubt=("Failed to load resource", "ERR_FAILED"))


def test_offener_kauf_behaelt_scrollposition_beim_neuen_stand(seite):
    s = seite(390)
    p = s.oeffne("#/kaeufe?k=10")
    auszug = p.locator("#kaufAuszug")
    auszug.get_by_role("button", name="Änderungen ansehen").click()
    expect(auszug.locator(".verlauf li").first).to_be_visible()
    s.ruhig()
    p.evaluate("scrollBy(0, 300)")
    y = p.evaluate("scrollY")
    s.ersatz.echt("/api/buchungen", {"buchung": {"art": "kauf", "isin": "ZZ00KRAN0005", "datum": "2026-12-01", "stueck": 1, "kurs": 20,
                                                 "brutto": 20, "netto": 20, "depot": "eigen", "quelle": "hand"}})   # anderswo geändert
    with p.expect_response(lambda r: r.url.endswith("/api/depot") and r.status == 200):
        p.evaluate("window.dispatchEvent(new Event('visibilitychange'))")            # zurück in den Tab: neuer Stand
    p.locator("#toast", has_text="aktualisiert").wait_for()
    s.ruhig()
    expect(auszug.locator(".verlauf li").first).to_be_visible()                      # Kauf und Verlauf bleiben offen
    assert y > 0 and abs(p.evaluate("scrollY") - y) <= 1
    s.sauber()


def test_csv_auf_belegen_fuehrt_zur_importvorschau(seite):
    """Eine CSV auf „Belege“ verschwindet nicht als übergangene Datei: Hinweis „Export-Datei“ mit „Zur Vorschau“, die
    Vorschau lädt unter Einstellungen › Import mit genau dieser Datei."""
    from tests.oberflaeche.test_ablaeufe import LOTWISE_CSV
    s = seite()
    p = s.oeffne("#/belege")
    p.set_input_files("#datei", files=[datei("lotwise.csv", LOTWISE_CSV, "text/csv")])
    toast = p.locator("#toast")
    expect(toast).to_contain_text("Das ist eine Export-Datei. Die liest du unter Einstellungen, Daten ein.")
    toast.get_by_role("button", name="Zur Vorschau").click()
    expect(p).to_have_url(re.compile(r"#/einstellungen/daten$"))
    expect(p.locator("#importVorschau tbody tr", has_text="1.500")).to_be_visible()
    s.sauber()

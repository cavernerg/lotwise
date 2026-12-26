"""Ein leeres Konto zeigt statt Nullen den ersten Schritt: Belege hochladen oder einen Kauf von Hand eintragen."""
import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.muster import pdf as M
from tests.oberflaeche.conftest import Seite


@pytest.fixture
def leer(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        yield s
        s.schliessen()


def test_leeres_konto_nennt_den_ersten_schritt(leer):
    s = leer
    for seite, titel, satz, knopf in (("uebersicht", "Lade deinen ersten Beleg hoch", "Lotwise liest Abrechnungen", "Belege hochladen"),
                                      ("kaeufe", "Noch keine Käufe", "Lotwise liest sie ein", "Belege hochladen")):
        page = s.oeffne("#/" + seite)
        s.foto("erster-start-" + seite)
        text = page.locator("#seite").inner_text()
        assert "0 €" not in text and "0,00" not in text and "Lockere" not in text, text
        assert titel in text and satz in text
        expect(page.locator("#seite button.haupt", has_text=knopf)).to_be_visible()
        s.sauber()
    page.locator("#seite button", has_text="Kauf von Hand eintragen").click()
    expect(page.locator("#einForm")).to_be_visible()
    expect(page.locator("#papierListe")).to_be_hidden()                       # die Papierliste kommt erst beim Tippen
    page.keyboard.press("Escape")
    expect(page.locator("#formular[open]")).to_have_count(0)
    with page.expect_file_chooser() as wahl:
        page.locator("#seite button.haupt", has_text="Belege hochladen").click()
    assert wahl.value.is_multiple()


def test_leeres_konto_zeigt_die_rechnung_noch_ohne_zahlen(leer):
    s = leer
    page = s.oeffne("#/uebersicht")
    rechnung = page.locator(".le-seite section")
    expect(rechnung.locator("h2")).to_have_text("Hier entsteht deine Rechnung")
    expect(rechnung.locator("tr")).to_have_count(6)
    assert not any(z.isdigit() for z in rechnung.inner_text())
    with page.expect_download() as d:
        page.get_by_role("link", name="Vorlage laden").click()
    assert d.value.suggested_filename.endswith(".csv")
    page.get_by_role("button", name="Trag Käufe von Hand ein").click()
    expect(page.locator("#einForm")).to_be_visible()
    s.sauber()


def test_leeres_konto_liest_einen_ganzen_ordner_und_hineingezogene_dateien(leer, tmp_path):
    s = leer
    page = s.oeffne("#/uebersicht")
    unter = tmp_path / "Bank" / "2026"
    unter.mkdir(parents=True)
    (unter / "Kauf.pdf").write_bytes(M.pdf(M.abrechnung()))
    (unter / "Notiz.txt").write_text("kein Beleg", encoding="utf-8")
    daten = page.evaluate_handle("() => { const d = new DataTransfer(); d.items.add(new File(['%PDF-1.4 kein Beleg'], 'Gezogen.pdf', { type: 'application/pdf' })); return d; }")
    page.dispatch_event(".le-seite", "dragover", {"dataTransfer": daten})
    expect(page.locator(".ablage.drueber")).to_have_count(1)
    page.dispatch_event(".le-seite", "drop", {"dataTransfer": daten})
    page.wait_for_url("**/#/belege*")
    expect(page.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
    s.ruhig(timeout=300000)
    page = s.oeffne("#/uebersicht")                                          # aus der unlesbaren Datei wurde kein Kauf
    page.locator(".le-seite").wait_for()
    with page.expect_file_chooser() as wahl:
        page.get_by_role("button", name="Ganzen Ordner auswählen").click()
    wahl.value.set_files(str(tmp_path / "Bank"))
    page.wait_for_url("**/#/belege*")
    expect(page.locator("#lauf")).to_contain_text("von 1")                    # nur die PDF aus dem Unterordner, die Notiz nicht
    expect(page.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
    s.sauber()


def test_leeres_konto_mit_offenen_fragen_fuehrt_zuerst_dorthin(leer):
    s = leer

    def status(route):
        j = route.fetch().json()
        j["pruefliste"]["offen"] = 3
        route.fulfill(json=j)
    s.page.route("**/api/status", status)
    page = s.oeffne("#/uebersicht")
    expect(page.locator(".le-fragen")).to_contain_text("3 Fragen zu deinen Belegen warten auf dich.")
    expect(page.locator("#seite .haupt")).to_have_text(["Fragen klären"])                 # nur ein Hauptknopf
    expect(page.locator("#seite button", has_text="Belege hochladen")).to_be_visible()
    s.sauber()

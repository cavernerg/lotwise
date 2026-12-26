"""Eingabefenster: „Speichern“ sagt, was fehlt; rot ist nur, was fehlt oder falsch ist; getippte Werte gehen weder über
Esc noch über „Abbrechen“ oder einen Klick daneben ohne Rückfrage verloren. Nur erfundene Daten."""
import pytest
from playwright.sync_api import expect

from tests.oberflaeche.test_zwei_depots_echt import zwei  # noqa: F401

pytestmark = pytest.mark.frist(600)


def _fenster(s, adresse="#/uebersicht"):
    page = s.oeffne(adresse)
    page.locator("#einBtn").click()
    page.locator("#formular").get_by_role("button", name="Kauf", exact=True).click()
    expect(page.locator("#einForm")).to_be_visible()
    return page


def _papier(page, name):
    page.locator("#papierSuche").fill(name)
    page.locator("#papierListe [role=option]", has_text=name).first.dispatch_event("mousedown")


def test_knopf_nennt_was_fehlt(zwei):  # noqa: F811
    s = zwei
    page = _fenster(s)
    fehlt = page.locator("#esFehlt")
    expect(fehlt).to_have_text("")                      # ein leeres Formular macht noch keine Vorwürfe
    page.locator("#speichern").click()
    expect(fehlt).to_have_text("5 Angaben fehlen noch.")
    expect(page.locator("#papierSuche")).to_be_focused()
    _papier(page, "Kranich")
    page.locator("input[name=datum]").fill("2026-02-03")
    page.locator("#einForm summary", has_text="Weitere Angaben").click()
    page.locator("select[name=waehrung]").select_option("USD")
    page.locator("input[name=stueck]").fill("10")
    page.locator("input[name=kurs]").fill("12,50")
    expect(fehlt).to_have_text("2 Angaben fehlen noch.")
    expect(page.locator("#speichern")).to_have_attribute("aria-describedby", "esFehlt")
    s.foto("kauf-eintragen", ganz=False)
    page.locator("input[name=devkurs]").fill("1,10")
    expect(fehlt).to_have_text("1 Angabe fehlt noch.")
    page.locator("#einForm select[name=depot]").select_option("zweit")
    expect(page.locator("#speichern")).to_be_enabled()
    expect(fehlt).to_have_text("")
    expect(page.locator("#einForm .feld.fehler")).to_have_count(0)


def test_nur_fehlerhafte_felder_sind_rot(zwei):  # noqa: F811
    """Gesamtbetrag statt Kurs: das leer verlassene Kursfeld füllt sich und ist dann nicht mehr rot."""
    s = zwei
    page = _fenster(s)
    _papier(page, "Kranich")
    page.locator("#einForm select[name=depot]").select_option("zweit")
    page.locator("input[name=stueck]").fill("10")
    page.locator("input[name=kurs]").focus()
    page.locator("#einForm summary", has_text="Weitere Angaben").click()
    page.locator("input[name=gesamt]").fill("125")
    expect(page.locator("input[name=kurs]")).to_have_value("12,50")
    expect(page.locator("#einForm .feld.fehler, #einForm [aria-invalid=true]")).to_have_count(0)


def test_eingaben_gehen_nicht_still_verloren(zwei):  # noqa: F811
    s = zwei
    page = _fenster(s)
    dlg = page.locator("#formular")
    page.keyboard.press("Escape")                       # nichts eingegeben: schließt ohne Frage
    expect(dlg).to_be_hidden()
    page.locator("#einBtn").click()
    page.locator("#formular").get_by_role("button", name="Kauf", exact=True).click()
    page.locator("input[name=stueck]").fill("17")
    frage = dlg.locator(".verwerfen")
    for weg in ("esc", "esc_zweimal", "abbrechen", "daneben"):
        if weg == "daneben":
            page.mouse.click(5, 5)
        elif weg == "abbrechen":
            dlg.locator(".fuss button", has_text="Abbrechen").click()
        else:
            page.keyboard.press("Escape")
        expect(dlg).to_be_visible()
        expect(page.locator("input[name=stueck]")).to_have_value("17")
        if weg == "daneben" and not frage.count():
            continue                                    # ein Klick daneben schließt das Fenster gar nicht erst
        expect(frage).to_contain_text("Eingaben verwerfen?")
        if weg == "esc_zweimal":                        # ein zweites Esc verwirft auch nicht
            page.keyboard.press("Escape")
            expect(dlg).to_be_visible()
            expect(frage).to_have_count(0)
        else:
            frage.locator("button", has_text="Weiter bearbeiten").click()
        expect(frage).to_have_count(0)
    page.keyboard.press("Escape")
    frage.locator("button", has_text="Verwerfen").click()
    expect(dlg).to_be_hidden()
    page.locator("#einBtn").click()
    page.locator("#formular").get_by_role("button", name="Kauf", exact=True).click()                     # frisch geöffnet: leer und ohne Rückfrage zu schließen
    expect(page.locator("input[name=stueck]")).to_have_value("")
    dlg.locator(".fuss button", has_text="Abbrechen").click()
    expect(dlg).to_be_hidden()
    # dasselbe in jedem anderen Fenster mit Feldern, z. B. Papier ändern
    page = s.oeffne("#/einstellungen/papiere")
    page.locator("section[aria-labelledby=h-pap] button", has_text="ndern").first.click()
    page.locator("#formular input[name=name]").fill("Anderer Name")
    page.keyboard.press("Escape")
    expect(dlg.locator(".verwerfen")).to_be_visible()
    s.sauber()

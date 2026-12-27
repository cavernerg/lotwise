"""Benachrichtigungen aus der Sicht eines Neulings: zuerst der Anlass („Benachrichtige mich, wenn …“), erst danach und nur,
wenn es noch keinen Empfänger gibt, ein Schritt „Wohin soll Lotwise schreiben?“ mit den Diensten als Auswahl; technische Felder
erscheinen erst nach der Wahl und sind erklärt. Alles erfunden, kein Netz."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite, unterwegs
from tests.oberflaeche.neuling import funde
from tests.oberflaeche.test_meldungen_seite import TOKEN, lage, meldeserver  # noqa: F401
from tests.oberflaeche.test_meldungen_zusammenhang import WELT, _regeln, _wege

ALT = ("Meldeweg", "Ohne Haken", "Ruhe und Bündeln", "scharf", "Kurslauf")


@pytest.fixture(params=[1440, 390])
def beide(browser, tmp_path, request):
    """Wie `lage`, in beiden Breiten."""
    with meldeserver(tmp_path) as (basis, app, bote, n):
        s = Seite(browser, basis, request.param)
        try:
            yield s, app, bote, n
        finally:
            s.schliessen()


def _ohne_schieben(p, breite):
    assert p.evaluate("document.documentElement.scrollWidth") <= breite
    assert p.locator("#formular").evaluate("n => n.scrollWidth - n.clientWidth") <= 0


def test_erst_der_anlass_dann_wohin(beide):
    s, app, bote, n = beide
    p = s.oeffne(f"#/papier/{WELT}")
    knopf = p.locator("#meldenBei")
    expect(knopf).to_have_text("Benachrichtigen, wenn …")
    knopf.click()
    f = p.locator("#formular")
    expect(f.locator("h2")).to_have_text("Benachrichtigen, wenn …")             # ohne Empfänger beginnt es trotzdem mit dem Anlass
    name = p.locator("#seite h1").inner_text()
    expect(f.locator(".bezug")).to_contain_text(name)                                # der Bezug steht schon fest
    expect(f.locator("input[name=dienst]")).to_have_count(0)
    f.locator("input[name=art][value=kurs_tag]").check()
    f.locator("input[name=prozent]").fill("7,5")
    expect(f.locator(".vorschau")).to_contain_text("7,5 %")                          # so sähe die Nachricht aus, auch ohne Empfänger
    _ohne_schieben(p, s.breite)
    f.get_by_role("button", name="Benachrichtigung anlegen").click()

    expect(f.locator("h2")).to_have_text("Empfänger eintragen")
    assert [(r["art"], r["ziel_id"]) for r in _regeln(n)] == [("kurs_tag", WELT)]     # der Anlass geht nicht verloren, egal was jetzt kommt
    dienste = f.locator("input[name=dienst]")
    expect(dienste).to_have_count(6)
    expect(f.locator("input[name=dienst]:checked")).to_have_count(0)
    expect(f.locator("input[type=password], input[name^=f_]")).to_have_count(0)       # noch nichts Technisches
    expect(f.locator("label.option", has_text="ntfy")).to_contain_text("ohne Anmeldung")
    speichern = f.locator("button[type=submit]")
    expect(speichern).to_be_disabled()
    expect(f.locator("#erstDienst")).to_contain_text("Wähle zuerst, wohin")          # der Grund steht neben dem gesperrten Knopf
    f.locator("input[name=dienst][value=ntfy]").check()
    expect(speichern).to_be_enabled()
    expect(f.locator("#erstDienst")).to_be_hidden()
    thema = f.locator("input[name=f_thema]")
    expect(thema).to_be_visible()
    hilfe = thema.locator("xpath=ancestor::label[1]").locator(".erkl-text").first
    expect(hilfe).to_contain_text("niemand erraten kann")
    expect(f.locator("input[name=name]")).to_have_value("ntfy")                      # ein Name ist vorgeschlagen
    thema.fill("erfundenes_thema_77")
    _ohne_schieben(p, s.breite)
    f.locator("button[type=submit]").click()
    expect(f).not_to_be_visible()
    s.ruhig()
    assert bote.aufrufe == 1                                                         # die Testnachricht
    assert len(_regeln(n)) == 1
    s.sauber()


def test_abbrechen_beim_wohin_behaelt_den_anlass_und_sagt_was_fehlt(beide):
    s, app, bote, n = beide
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").click()
    p.locator("#formular").get_by_role("button", name="Benachrichtigung anlegen").click()
    expect(p.locator("#formular h2")).to_have_text("Empfänger eintragen")
    p.locator("#formular button", has_text="Später").click()
    p = s.oeffne("#/meldungen")
    expect(p.locator("li.regel")).to_have_count(1)
    hinweis = p.locator("#ohneEmpfaenger")
    expect(hinweis).to_contain_text("Kein Empfänger")
    hinweis.get_by_role("button").click()
    expect(p.locator("#formular h2")).to_have_text("Empfänger eintragen")
    s.sauber()


def test_mit_empfaenger_kein_zweiter_schritt(beide):
    s, app, bote, n = beide
    _wege(app, n, "prozente")
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").click()
    f = p.locator("#formular")
    expect(f.locator("input[name=wem]")).to_have_count(0)                            # bei einem Empfänger gibt es nichts zu wählen
    expect(f.locator(".vorschau")).to_contain_text("Weg prozente")
    f.get_by_role("button", name="Benachrichtigung anlegen").click()
    expect(f).not_to_be_visible()
    assert len(_regeln(n)) == 1
    s.sauber()


def test_sofort_weiter_wartet_auf_die_vorgaben(lage):  # noqa: F811
    """Wer schneller ist als der Vorschlag des Servers, bekommt keinen Fehler für ein Feld, das er nie gesehen hat."""
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    p = s.oeffne(f"#/papier/{WELT}")
    halten = []
    p.route("**/api/meldungen/vorschau", halten.append)
    p.locator("#meldenBei").click()
    unterwegs(p, halten)
    p.locator("#formular button[type=submit]").click()
    p.unroute("**/api/meldungen/vorschau")
    for r in halten:
        r.continue_()
    expect(p.locator("#formular")).not_to_be_visible(timeout=15000)
    assert [r["art"] for r in _regeln(n)] == ["kurs_marke"]
    s.sauber()


def test_mehrere_empfaenger_ohne_verkehrte_logik(beide):
    s, app, bote, n = beide
    _wege(app, n, "prozente", "hinweis")
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").click()
    f = p.locator("#formular")
    expect(f.get_by_label("Alle Empfänger")).to_be_checked()
    expect(f.locator("input[name=weg]").first).to_be_hidden()
    f.get_by_label("Nur bestimmte").check()
    f.locator("button[type=submit]").click()
    expect(f.locator("#fehlt-weg")).to_contain_text("mindestens einen Empfänger")
    f.get_by_label("Weg hinweis").check()
    expect(f.locator(".vorschau-stufe")).to_have_count(1)
    f.locator("button[type=submit]").click()
    expect(f).not_to_be_visible()
    p = s.oeffne("#/meldungen")
    expect(p.locator("li.regel")).to_contain_text("an Weg hinweis")
    s.sauber()


def test_genauere_angaben_sind_zugeklappt_und_gehen_bei_fehlern_auf(beide):
    s, app, bote, n = beide
    _wege(app, n, "prozente")
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").click()
    f = p.locator("#formular")
    abstand = f.locator("input[name=abstand]")
    expect(abstand).not_to_have_value("")
    expect(abstand).to_be_hidden()
    f.locator("summary", has_text="Genauer einstellen").click()
    abstand.fill("abc")
    f.locator("summary", has_text="Genauer einstellen").click()
    f.locator("button[type=submit]").click()
    expect(abstand).to_be_focused()
    assert _regeln(n) == []
    s.sauber()


@pytest.mark.parametrize("dienst, felder", [("ntfy", 3), ("gotify", 2), ("pushover", 2), ("telegram", 2), ("mail", 5), ("apprise", 1)])
def test_jedes_technische_feld_ist_erklaert(lage, dienst, felder):  # noqa: F811
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    f = p.locator("#formular")
    f.locator(f"input[name=dienst][value={dienst}]").check()
    e = f.locator("input[name^=f_]")
    expect(e).to_have_count(felder)
    for x in e.all():
        text = x.locator("xpath=ancestor::label[1]").locator(".erkl-text").first.text_content()      # die Erklärung hängt am Namen des Feldes
        assert len(text) > 15, (dienst, x.get_attribute("name"), text)
    s.sauber()


def _ohne_fachwort(p, s, knopf):
    assert funde(p, *ALT) == []
    p.locator(knopf).click()
    expect(p.locator("#formular h2")).to_be_visible()
    assert funde(p, *ALT) == [], knopf
    p.keyboard.press("Escape")
    expect(p.locator("#formular")).not_to_be_visible()
    assert p.evaluate("document.documentElement.scrollWidth") <= s.breite


def test_seite_in_alltagssprache_und_serverliste_zugeklappt(beide):
    s, app, bote, n = beide
    _wege(app, n, "prozente")
    app.state.meldungen.regel_anlegen(n, "kurslauf_fehler")
    p = s.oeffne("#/meldungen")
    expect(p.locator("li.regel b")).to_have_text("Wenn sich neue Kurse nicht abrufen lassen")
    ALLE = ["Wann Lotwise dir schreibt", "Empfänger", "Pause", "Nachtruhe und Häufigkeit", "Verlauf", "Erlaubte eigene Server"]
    expect(p.locator("#seite h2")).to_have_text(ALLE, use_inner_text=True)
    _ohne_fachwort(p, s, "#regelNeu")
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    expect(p.locator("#seite h2")).to_have_text(ALLE, use_inner_text=True)
    expect(p.locator("textarea[name=server]")).to_be_hidden()
    p.locator(".meld-server summary").click()
    expect(p.locator("textarea[name=server]")).to_be_visible()
    _ohne_fachwort(p, s, "#wegNeu")
    s.sauber()


def test_fachwoerter_der_dienste_sind_erklaert(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    p.locator("#formular input[name=dienst][value=gotify]").check()
    p.locator("#formular .erkl > .wort", has_text=re.compile("^Token$")).first.hover()
    expect(p.locator("#formular .erkl-blase")).to_contain_text("langes Kennwort")
    assert TOKEN not in p.content()
    s.sauber()

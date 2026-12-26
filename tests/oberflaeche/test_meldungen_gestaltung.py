"""Meldungen in Gestaltung und Bedienung: Zugangsdaten (nie wieder zu sehen, bei Ablehnung und Dienstwechsel nicht verloren),
Beträge verbergen, Tastatur, angefangene Eingaben, Ergebnis der Testnachricht, lange Namen am Handy, gewöhnliches Konto.
Alles erfunden, kein Netz."""
import re

import pytest
from playwright.sync_api import expect

from lotwise.meldungen import db as mdb, melder
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_meldungen_seite import TOKEN, _dienst, _meldung, _menue, _serverliste, _weg_anlegen, lage, meldeserver  # noqa: F401
from tests.oberflaeche.test_meldungen_zusammenhang import WELT, _wege

LANG = "Erfundenes_Telefon_im_Wohnzimmer_neben_dem_Fernseher_und_dem_Radio_ganz_hinten"
WERTE = "() => [...document.querySelectorAll('input,textarea')].map(x => x.value).join('|') + document.documentElement.outerHTML"


def _marke(app, n, **mehr):
    return app.state.meldungen.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=WELT, parameter={"marke": 100}, **mehr)


def _sql(n, sql, *werte):
    con = mdb.oeffnen(n)
    mdb.schreibe(con, lambda c: c.execute(sql, werte))
    con.close()


def test_token_steht_nach_dem_speichern_in_keinem_feld_mehr(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    _dienst(p, "pushover")
    expect(p.locator("#formular input[name=f_token]")).to_have_attribute("autocomplete", "new-password")   # kein fremdes Passwort hinein
    _weg_anlegen(p)
    s.ruhig()
    assert TOKEN not in p.evaluate(WERTE)
    _menue(p.locator("li.meldeweg"), "Ändern")
    expect(p.locator("#formular input[name=f_token]")).to_have_value("")
    p.locator("#formular input[name=f_token]").fill(TOKEN)
    p.keyboard.press("Escape")
    p.locator("#formular .verwerfen").get_by_role("button", name="Verwerfen").click()
    expect(p.locator("#formular")).not_to_be_visible()
    p.wait_for_function(f"() => !([...document.querySelectorAll('input')].some(x => x.value === '{TOKEN}'))", timeout=3000)
    s.sauber()


def test_abgelehnter_meldeweg_behaelt_token_und_zeigt_das_feld(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    _dienst(p, "pushover")
    p.locator("#formular input[name=name]").fill("Handy")
    p.locator("#formular input[name=f_token]").fill(TOKEN)
    p.locator("#formular button[type=submit]").click()
    expect(p.locator("#formular #fehlt-f_nutzer")).to_contain_text("Nutzerschlüssel")
    expect(p.locator("#formular input[name=f_nutzer]")).to_have_attribute("aria-invalid", "true")
    expect(p.locator("#formular input[name=f_token]")).to_have_value(TOKEN)
    s.sauber()                                                                     # schon vor dem Senden bemerkt


def test_dienst_wechseln_und_zurueck_verliert_nichts(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    f = p.locator("#formular")
    _dienst(p, "ntfy")
    f.locator("input[name=f_thema]").fill("erfundenes_thema")
    f.locator("input[name=f_token]").fill(TOKEN)
    _dienst(p, "gotify")
    expect(f.locator("input[name=f_token]")).to_have_value("")                     # ein Token gehört zu seinem Dienst
    _dienst(p, "ntfy")
    expect(f.locator("input[name=f_token]")).to_have_value(TOKEN)
    expect(f.locator("input[name=f_thema]")).to_have_value("erfundenes_thema")
    p.keyboard.press("Escape")
    expect(f.locator(".verwerfen")).to_be_visible()                                # und zählt weiter als getippt
    s.sauber()


def test_dienst_waehlen_allein_fragt_beim_abbrechen_nicht(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    _dienst(p, "telegram")
    p.locator("#formular button", has_text="Abbrechen").click()
    expect(p.locator("#formular")).not_to_be_visible()
    expect(p.locator("#wegNeu")).to_be_focused()
    s.sauber()


def test_gescheiterte_testmeldung_bleibt_zu_lesen(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    bote.fehlerklasse = "ZugangAbgelehnt"
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    _weg_anlegen(p)
    expect(p.locator("#toast")).to_contain_text("Empfänger angelegt. Der Dienst hat die Zugangsdaten abgelehnt.")
    weg = p.locator("li.meldeweg")
    expect(weg.locator(".test-fehler")).to_contain_text("Der Dienst hat die Zugangsdaten abgelehnt.")
    bote.fehlerklasse = None
    uhr = app.state.meldungen.uhr
    app.state.meldungen.uhr = lambda: uhr() + 120
    weg.get_by_role("button", name="Testnachricht senden").click()
    expect(p.locator("#toast")).to_contain_text("Testnachricht gesendet")
    expect(weg.locator(".test-fehler")).to_have_count(0)
    s.sauber()


def test_testmeldung_hebt_die_stoerung_sichtbar_auf(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    _sql(n, "UPDATE meldeweg SET gestoert_seit = ?", app.state.meldungen.jetzt_text())
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    expect(p.locator("#seite .meldungen-band")).to_be_visible()
    knopf = p.locator("li.meldeweg").get_by_role("button", name="Testnachricht senden")
    knopf.focus()
    p.keyboard.press("Enter")
    expect(p.locator("li.meldeweg")).to_contain_text("in Ordnung")
    expect(p.locator("#seite .meldungen-band")).to_have_count(0)
    expect(knopf).to_be_focused()
    s.sauber()


def test_vorgabe_eines_gewinns_ist_verborgen(lage):  # noqa: F811
    """Die Vorgabe der Grenze folgt aus dem wirklichen Gewinn; die Prozente dürfen stehen bleiben."""
    s, app, bote, n, _ = lage
    _wege(app, n, "betraege")
    p = s.oeffne("#/uebersicht")
    p.keyboard.press("v")
    p.locator("#meldenBei").click()
    f, wert = p.locator("#formular"), p.locator("#formular input[name=wert]")
    expect(wert).not_to_have_value("")
    expect(wert).not_to_have_class(re.compile("geheim"))
    f.locator("select[name=einheit]").select_option("eur")
    expect(wert).not_to_have_value("")
    expect(wert).to_have_class(re.compile("geheim"))
    assert wert.evaluate("n => getComputedStyle(n).color") == "rgba(0, 0, 0, 0)"
    expect(f.locator(".vorschau-text")).to_contain_text("•••••")
    assert not re.search(r"\d €", f.locator(".vorschau").inner_text())
    wert.click()
    p.keyboard.type("250")
    expect(wert).to_have_value("250")
    expect(wert).not_to_have_class(re.compile("geheim"))                            # die eigene Eingabe ist zu lesen
    s.sauber()


def test_angefangene_einstellungen_ueberstehen_testmeldung_und_neuen_meldeweg(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    _marke(app, n)
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("input[name=sammel_min]").fill("17")
    _serverliste(p)
    p.locator("textarea[name=server]").fill("nas.example.org:8080")
    p.locator("li.meldeweg").first.get_by_role("button", name="Testnachricht senden").click()
    expect(p.locator("#toast")).to_contain_text("Testnachricht gesendet")
    p.locator("#wegNeu").click()
    _weg_anlegen(p)
    expect(p.locator("li.meldeweg")).to_have_count(2)
    expect(p.locator("input[name=sammel_min]")).to_have_value("17")
    expect(p.locator("textarea[name=server]")).to_have_value("nas.example.org:8080")
    p.locator("form.ruhe button[type=submit]").click()
    expect(p.locator("#toast")).to_contain_text("Gespeichert")
    con = mdb.oeffnen(n)
    assert mdb.einstellungen(con)["sammel_min"] == 17
    con.close()
    s.sauber()


@pytest.mark.parametrize("feld, wert, name", [("sammel_min", "", "Nachrichten bündeln"), ("max_tag", "0", "Höchstens am Tag")])
def test_unpassende_zahl_wird_am_feld_erklaert(lage, feld, wert, name):  # noqa: F811
    """Ein leeres Feld ist eine Rückfrage und nicht „0 Minuten“."""
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator(f"input[name={feld}]").fill(wert)
    p.locator("form.ruhe button[type=submit]").click()
    expect(p.locator("form.ruhe .fehlerband")).to_contain_text(name)
    expect(p.locator(f"input[name={feld}]")).to_have_attribute("aria-invalid", "true")
    s.sauber(erlaubt=("status of 400",))


def test_pausieren_mit_der_tastatur_haelt_den_fokus_an_der_regel(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    for _ in range(3):
        _marke(app, n)
    p = s.oeffne("#/meldungen")
    regel = p.locator("li.regel").nth(1)
    knopf = regel.get_by_role("button", name=re.compile("^Mehr"))
    knopf.focus()
    for wahl, dann in (("Pause 1 Woche", "ruht bis"), ("Weiter", "aktiv")):
        p.keyboard.press("Enter")
        regel.get_by_role("button", name=wahl, exact=True).focus()
        p.keyboard.press("Enter")
        expect(regel).to_contain_text(dann)
        expect(knopf).to_be_focused()
    s.sauber()


def test_loeschen_trifft_genau_diese_regel(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    _marke(app, n)
    _marke(app, n, name="Erfundene Schwelle")
    p = s.oeffne("#/meldungen")
    _menue(p.locator("li.regel", has_text="Erfundene Schwelle"), "Löschen")
    expect(p.locator("#toast")).to_contain_text("Benachrichtigung gelöscht.")
    expect(p.locator("li.regel")).to_have_count(1)
    expect(p.locator("li.regel")).to_contain_text("über 100,00 € schließt")
    expect(p.locator("li.regel")).not_to_contain_text("Erfundene Schwelle")
    s.sauber()


def test_blaettern_im_verlauf_beginnt_oben(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    for i in range(55):
        _meldung(app, n, "pruefpunkt_neu", {"pruefpunkt_id": i + 1, "papier": f"Erfundene {i} AG"})
    p = s.oeffne("#/meldungen")
    p.get_by_role("button", name="Ältere").click()
    expect(p.locator(".verlauf-e")).to_have_count(5)
    expect(p.locator("#h-verlauf")).to_be_focused()
    expect(p.locator("#h-verlauf")).to_be_in_viewport()
    s.sauber()


def test_gelesene_meldung_zaehlt_die_glocke_nicht_weiter_herunter(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    ids = [_meldung(app, n, "pruefpunkt_neu", {"pruefpunkt_id": i + 1}) for i in range(120)]
    p = s.oeffne(f"#/meldung/{ids[0]}")
    zahl = p.locator("#glockeBtn .anzahl")
    expect(zahl).to_have_text("99+")
    expect(p.locator("#glockeBtn")).to_have_attribute("aria-label", "119 neue Benachrichtigungen")
    for _ in range(2):
        p.keyboard.press("v")                                                       # zeichnet die Seite neu
        s.ruhig()
        expect(p.locator("#seite h2")).to_be_visible()
    expect(p.locator("#glockeBtn")).to_have_attribute("aria-label", "119 neue Benachrichtigungen")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_lange_namen_und_viele_regeln(browser, tmp_path, breite):
    with meldeserver(tmp_path) as (basis, app, bote, n):
        _wege(app, n, "prozente", "hinweis")
        _sql(n, "UPDATE meldeweg SET name = ? WHERE id = 1", LANG)
        for i in range(12):
            _marke(app, n, name=LANG if i % 2 else None, wege=[1, 2])
        _meldung(app, n, "pruefpunkt_neu", {"pruefpunkt_id": 1, "papier": LANG + LANG})
        s = Seite(browser, basis, breite)
        try:
            p = s.oeffne("#/meldungen")
            expect(p.locator("li.regel")).to_have_count(12)
            schmal = "() => Math.min(...[...document.querySelectorAll('li.regel>.bn-text,li.meldeweg>.bn-text')].map(x => x.getBoundingClientRect().width))"
            assert p.evaluate("document.documentElement.scrollWidth") <= breite and p.evaluate(schmal) >= 250
            p = s.oeffne("#/einstellungen/benachrichtigungen")
            expect(p.locator("li.meldeweg")).to_have_count(2)
            assert p.evaluate("document.documentElement.scrollWidth") <= breite
            assert p.evaluate(schmal) >= 250                                        # der Text steht nicht neben den Knöpfen eingeklemmt
            _serverliste(p)
            felder = p.evaluate("""() => [...document.querySelectorAll('form.ruhe label:not(.schalter),.meld-server label')].map(l => {
                const t = l.querySelector('span').getBoundingClientRect(), f = l.querySelector('input,textarea').getBoundingClientRect(); return f.top >= t.bottom; })""")
            assert len(felder) == 5 and all(felder)                                 # Beschriftung über dem Feld, nicht daran geklebt
            assert p.locator("textarea[name=server]").evaluate("n => n.offsetWidth / n.closest('section').offsetWidth") > .8
            p.locator("#wegNeu").click()
            _dienst(p, "ntfy")
            p.locator("#formular input[name=name]").fill("")
            p.locator("#formular button[type=submit]").click()                      # erreichbar, auch wenn die Seite dahinter lang ist
            expect(p.locator("#formular #fehlt-name")).to_contain_text("Namen")
            p.keyboard.press("Escape")
            p.locator("#formular .verwerfen").get_by_role("button", name="Verwerfen").click()
            p = s.oeffne("#/meldungen")
            p.locator("#regelNeu").click()
            f = p.locator("#formular")
            f.locator("input[name=art][value=gewinn]").check()
            expect(f.locator(".vorschau-stufe")).to_have_count(2)
            assert f.evaluate("n => n.scrollWidth - n.clientWidth") <= 0             # auch der lange Name bricht im Fenster um
            abstand = f.evaluate("""n => { const a = n.querySelector('[name=fall]').closest('label').getBoundingClientRect();
                const z = n.querySelector('[name=einheit]').closest('label').getBoundingClientRect(); return z.top - a.bottom; }""")
            assert abstand >= 8                                                     # Felder kleben nicht aneinander
            s.sauber()
        finally:
            s.schliessen()


def test_gewoehnliches_konto_fragt_die_serverliste_nicht_ab(browser, tmp_path):
    with meldeserver(tmp_path, entwicklung=False) as (basis, app, bote, n):
        s = Seite(browser, basis, 390, extra_http_headers={"X-Test-Nutzer": "zweit"})
        try:
            p = s.oeffne("#/einstellungen/benachrichtigungen")
            expect(p.locator("#wegNeu")).to_be_visible()
            expect(p.locator("#h-server")).to_have_count(0)
            s.ruhig()
            p = s.oeffne("#/mehr")
            p.locator("#seite").get_by_role("link", name="Benachrichtigungen").click()
            expect(p.locator("h1")).to_have_text("Benachrichtigungen")
            s.sauber()                                                              # kein 403 in der Konsole
        finally:
            s.schliessen()


def test_melden_bei_schliessen_gibt_den_fokus_zurueck(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").focus()
    p.keyboard.press("Enter")
    expect(p.locator("#formular")).to_be_visible()                                  # sonst zählt noch der Inhalt des vorigen, geschlossenen Fensters
    expect(p.locator("#formular h2")).to_have_text("Benachrichtigen, wenn …")
    expect(p.locator("#formular .vorschau-stufe")).to_have_count(1)
    p.keyboard.press("Escape")
    expect(p.locator("#formular")).not_to_be_visible()
    expect(p.locator("#meldenBei")).to_be_focused()
    _wege(app, n, "prozente")
    p.keyboard.press("Enter")
    expect(p.locator("#formular")).to_be_visible()                                  # sonst zählt noch der Inhalt des vorigen, geschlossenen Fensters
    expect(p.locator("#formular h2")).to_have_text("Benachrichtigen, wenn …")
    expect(p.locator("#formular .vorschau-stufe")).to_have_count(1)
    p.keyboard.press("Escape")                                                      # die Vorbelegung ist keine Eingabe: keine Rückfrage
    expect(p.locator("#formular")).not_to_be_visible()
    expect(p.locator("#meldenBei")).to_be_focused()
    s.sauber()

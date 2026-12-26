"""Kurse tagsüber gegen den Musterserver: Der Verwalter bestätigt die Bedingungen in den Einstellungen und nimmt sie zurück, danach
schaltet jedes Konto selbst ein; jede Kursregel sagt, ob sie tagsüber prüft; der Kurs steht nur auf der Seite des Papiers.
Quelle als Attrappe, Zeit fest nach dem letzten Schlusskurs, alles erfunden."""
import datetime as dt

import pytest
from playwright.sync_api import expect

from lotwise import db
from lotwise.kurse.tag import lauf, zustimmung
from lotwise.web.schutz import Nutzer
from tests.attrappe_tagesquelle import Tagesquelle
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_meldungen_seite import meldeserver
from tests.oberflaeche.test_meldungen_zusammenhang import WELT, _depot

SCHALTER, HAKEN = "input[name=kurse_tag]", "input[name=kurse_tag_bedingungen]"


@pytest.fixture
def boerse(browser, tmp_path):
    with meldeserver(tmp_path) as (basis, app, bote, n):
        m = app.state.meldungen
        t = app.state.kurse_tag = lauf.Tageskurse(m, [].append, quelle=Tagesquelle(), schlafen=lambda s: None)
        r = _depot(n, "SELECT max(k.datum) d, k.kurs FROM kurs k JOIN papier p ON p.id = k.papier_id WHERE p.isin = ?", WELT)[0]
        tag = dt.date.fromisoformat(r["d"]) + dt.timedelta(1)
        while tag.weekday() > 4:
            tag += dt.timedelta(1)
        zeit = dt.datetime.combine(tag, dt.time(11, 0), dt.UTC).timestamp()
        m.uhr = lambda: zeit
        t.zeit, t.schluss, t.tag, t.konto = zeit, r["kurs"], tag, n
        s = Seite(browser, basis)
        try:
            yield s, app, t
        finally:
            s.schliessen()


def _regel(t, **mehr):
    t.m.uhr = lambda: t.zeit - 3600
    t.m.regel_anlegen(t.konto, "kurs_marke", ziel="papier", ziel_id=WELT, parameter={"marke": round(t.schluss * 1.5, 2), "einheit": "eur"}, **mehr)
    t.m.uhr = lambda: t.zeit


def test_bestaetigen_einschalten_anzeigen_und_zuruecknehmen(boerse):
    s, app, t = boerse
    _regel(t)
    p = s.oeffne("#/meldungen")
    expect(p.locator("li.regel")).to_have_count(1)
    s.ruhig()
    expect(p.locator(".regel-tagsueber")).to_have_count(0)
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    expect(p.locator(SCHALTER)).to_be_disabled()
    expect(p.locator("#kurseTagHilfe")).to_contain_text("Bestätige zuerst die Bedingungen")
    p.locator("#kurseTagHilfe a").click()
    expect(p.locator("#kurseTagStand")).to_contain_text("Noch nicht bestätigt")
    link = p.locator("section[aria-labelledby=h-kurse-tag] a")
    expect(link).to_have_attribute("href", "https://boerse.example.org/bedingungen")
    assert t.zugestimmt() is None                                     # die Seite bestätigt nie von selbst
    p.locator(HAKEN).check()
    expect(p.locator("#kurseTagStand")).to_contain_text("Bestätigt am " + t.tag.strftime("%d.%m.%Y"))
    s.foto("kurse-tag-einstellungen")
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator(SCHALTER).check()
    expect(p.locator("#toast")).to_contain_text("Gespeichert")
    s.ruhig()
    p = s.oeffne("#/meldungen")
    expect(p.locator(".regel-tagsueber")).to_contain_text("sobald Lotwise einen Börsenplatz gefunden hat")
    t.quelle.setze("Tradegate", WELT, round(t.schluss * 1.01, 2), t.zeit - 900)
    assert t.lauf() == "ok"
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    expect(p.locator(SCHALTER)).to_be_checked()
    p = s.oeffne("#/meldungen")
    expect(p.locator(".regel-tagsueber")).to_have_text("prüft auch tagsüber: Kurs von Tradegate, 15 Minuten verzögert")
    s.foto("kurse-tag-meldungen")
    preis = f"{t.schluss * 1.01:,.2f}".translate(str.maketrans(",.", ".,"))
    p = s.oeffne(f"#/papier/{WELT}")
    zeile = p.locator("#kursTagsueber")
    expect(zeile).to_contain_text(f"Zuletzt {preis} € am {t.tag:%d.%m.%Y}")
    expect(zeile).to_contain_text("(Tradegate, 15 Minuten verzögert")
    expect(zeile).to_contain_text("Quelle: Erfundene Börse, ohne Gewähr.")
    s.foto("kurse-tag-papier")
    for seite in ("uebersicht", "kaeufe", "ertraege"):
        p = s.oeffne("#/" + seite)
        assert "Tradegate" not in p.locator("body").inner_text() and p.locator("#kursTagsueber").count() == 0
    p = s.oeffne("#/einstellungen/h-kurse-tag")
    p.locator(HAKEN).uncheck()
    expect(p.locator("#kurseTagStand")).to_contain_text("Noch nicht bestätigt")
    assert t.zugestimmt() is None
    p = s.oeffne(f"#/papier/{WELT}")
    expect(p.locator("#kursTagsueber")).to_be_hidden()
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    expect(p.locator(SCHALTER)).to_be_enabled()                       # ausschalten geht auch jetzt
    p = s.oeffne("#/meldungen")
    expect(p.locator("li.regel")).to_have_count(1)
    s.ruhig()
    expect(p.locator(".regel-tagsueber")).to_have_count(0)
    s.sauber()


def test_gewoehnliches_konto_sieht_keinen_haken(browser, tmp_path):
    with meldeserver(tmp_path, entwicklung=False) as (basis, app, bote, n):
        t = app.state.kurse_tag = lauf.Tageskurse(app.state.meldungen, [].append, quelle=Tagesquelle(), schlafen=lambda s: None)
        zweit = Nutzer("zweit", "zweit", False, app.state.konfig.pfad / "nutzer" / "zweit")
        db.oeffnen(zweit.ordner / "depot.sqlite").close()
        s = Seite(browser, basis, extra_http_headers={"X-Test-Nutzer": "zweit"})
        try:
            p = s.oeffne("#/einstellungen/papiere")
            assert p.locator(HAKEN).count() == 0 and p.locator("#h-kurse-tag").count() == 0
            p = s.oeffne("#/einstellungen/benachrichtigungen")
            expect(p.locator(SCHALTER)).to_be_disabled()
            expect(p.locator("#kurseTagHilfe")).to_contain_text("Ein Verwalter muss zuerst die Bedingungen")
            zustimmung.setzen(app.state.konten, t.quelle, None, 1800000000.0)
            p = s.oeffne("#/einstellungen/benachrichtigungen")
            p.locator(SCHALTER).check()
            expect(p.locator("#toast")).to_contain_text("Gespeichert")
            s.sauber()
        finally:
            s.schliessen()


@pytest.mark.parametrize("breite", [390, 1440])
def test_quelle_nimmt_nichts_mehr_an_und_papier_nur_abends(browser, boerse, breite):
    s, app, t = boerse
    _regel(t, name="Erfundene_Regel_mit_einem_sehr_langen_Namen_ohne_jede_Luecke_darin")
    zustimmung.setzen(app.state.konten, t.quelle, None, t.zeit)
    con = db.oeffnen(t.konto.ordner / "depot.sqlite")
    con.execute("UPDATE papier SET art = 'Zertifikat' WHERE isin = ?", (WELT,))
    con.close()
    from tests.test_kurse_tag import konto_an
    konto_an(t.konto)
    t._heute(t.m.jetzt())
    h = Seite(browser, s.basis, breite=breite)
    try:
        t._platz("Tradegate")["zu"], t._platz("Xetra")["zu"] = "feiertag", "fehler"
        hinweis = h.oeffne("#/einstellungen/benachrichtigungen").locator("section[aria-labelledby=h-kurse-tag-an] .hinweis")
        expect(hinweis.nth(0)).to_contain_text("Tradegate: heute noch kein Handel")
        expect(hinweis.nth(1)).to_contain_text("Xetra: Die Quelle liefert heute nichts")
        t._heute(t.m.jetzt())["aus"] = "429"
        p = h.oeffne("#/meldungen")
        expect(p.locator(".regel-tagsueber")).to_have_text("prüft nur am Abend: Für dieses Papier gibt es tagsüber keinen Kurs")
        p = h.oeffne("#/einstellungen/benachrichtigungen")
        expect(p.locator("section[aria-labelledby=h-kurse-tag-an] .hinweis")).to_contain_text("nimmt heute keine Anfragen mehr an")
        h.foto("kurse-tag-gestoert")
        h.sauber()
    finally:
        h.schliessen()


def test_regel_sagt_was_bei_einem_ungewoehnlichen_kurs_geschieht(boerse):
    s, app, t = boerse
    _regel(t)
    zustimmung.setzen(app.state.konten, t.quelle, None, t.zeit)
    from tests.test_kurse_tag import konto_an
    konto_an(t.konto)
    for i in range(2):
        t.quelle.setze("Tradegate", WELT, round(t.schluss * 0.7, 2) + i, t.zeit - 900 + 60 * i)
        assert t.lauf() == "ok"
        t.m.uhr = lambda: t.zeit + 1200
    p = s.oeffne("#/meldungen")
    expect(p.locator(".regel-tagsueber")).to_contain_text("löst diese Regel nicht aus")
    expect(p.locator(".verlauf")).to_contain_text("ungewöhnlicher Kurs, bitte prüfen")
    con = db.oeffnen(t.konto.ordner / "depot.sqlite")
    con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text) SELECT 'kapitalmassnahme', 'split', 'x', id, 'Split?' FROM papier WHERE isin = ?", (WELT,))
    con.close()
    p = s.oeffne("#/meldungen")
    expect(p.locator(".regel-tagsueber")).to_contain_text("prüft tagsüber nicht")
    s.sauber()


def test_abgeschaltet_ist_nichts_zu_sehen(boerse):
    s, app, t = boerse
    app.state.kurse_tag = None
    for seite in ("einstellungen/berechnung", "einstellungen/benachrichtigungen"):
        p = s.oeffne("#/" + seite)
        assert p.locator("#h-kurse-tag, #h-kurse-tag-an").count() == 0
    s.sauber()

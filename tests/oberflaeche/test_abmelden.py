"""Nach dem Abmelden zeigt dieser Browser nichts mehr vom Depot: nicht mit „Zurück“, nicht in einem anderen Tab. Dazu die Anmeldeseite, was
sie aus ihrer Adresse liest. Gegen den echten Server mit erfundenem Depot."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.belege_muster import datei, kauf_welt
from tests.oberflaeche.conftest import Seite, ruhe, unterwegs
from tests.oberflaeche.test_konto_echt import PW, echter_server  # noqa: F401

DATEN = "Kranich"                       # Name eines Papiers im Musterdepot
ANMELDUNG = re.compile(r"/anmeldung/")


def _anmelden(browser, server):
    basis, app, _ = server
    k = app.state.konten
    i = k.anlegen("Erika", PW, verwalter=True)
    ms.muster_datei(k.nutzer_ordner(i) / "depot.sqlite", True)
    s = Seite(browser, basis, 1440, ersatz=False)
    s.ctx.add_cookies([{"name": "lotwise", "value": k.sitzung_anlegen(i, "passwort"), "url": basis}])
    s.konto = i
    return s


def _abmelden(p):
    p.locator("#kontoBtn").click()
    p.locator("#kontoMenue").get_by_role("button", name="Abmelden").click()
    p.wait_for_url(ANMELDUNG)
    expect(p.locator("form#lokal")).to_be_visible()


def _zurueck(p):
    """Zurück, und erst weiter, wenn die alte Seite wirklich weg ist: Sonst prüfte der Test noch einmal die Anmeldung, auf der er schon steht."""
    p.evaluate("() => { window.marke = 1; setTimeout(() => history.back()); }")
    p.wait_for_function("() => !window.marke")


def _nichts_zu_sehen(p):
    expect(p).to_have_url(re.compile(r"/anmeldung/(\?ziel=.*)?(#.*)?$"))
    expect(p.locator("form#lokal")).to_be_visible()
    assert DATEN not in p.locator("body").inner_text()


def test_zurueck_zeigt_nach_dem_abmelden_nichts(echter_server, browser_mit_speicher):  # noqa: F811
    """Der Browser hat zwei Stände der Seite im Verlauf, einen davon als ganzes Dokument von vorher."""
    s = _anmelden(browser_mit_speicher, echter_server)
    try:
        p = s.oeffne("#/kaeufe")
        expect(p.locator("#seite")).to_contain_text(DATEN)
        p.evaluate("location.assign('/anmeldung/lizenz.txt')")
        p.wait_for_url(re.compile("lizenz"))
        p.evaluate("location.assign('/#/kaeufe')")
        p.wait_for_url(re.compile("#/kaeufe"))
        expect(p.locator("#seite")).to_contain_text(DATEN)
        ruhe(p)
        p.evaluate("location.hash = '#/belege'")
        expect(p.locator("#seite h1")).to_have_text("Belege")
        ruhe(p)
        _abmelden(p)
        _zurueck(p)                                          # der vorige Eintrag derselben Seite
        _nichts_zu_sehen(p)
        _zurueck(p)
        expect(p).to_have_url(re.compile("lizenz"))
        _zurueck(p)                                          # das ganze Dokument von vorher
        _nichts_zu_sehen(p)
    finally:
        s.schliessen()


def test_aus_dem_speicher_geholte_seite_verschwindet_und_laedt_neu(echter_server, browser_mit_speicher):  # noqa: F811
    """Auch wenn ein Browser die Seite trotz allem behält: Beim Zurückholen fragt sie den Server, bevor man etwas sieht."""
    s = _anmelden(browser_mit_speicher, echter_server)
    try:
        p = s.oeffne("#/kaeufe")
        echter_server[1].state.konten.andere_beenden(s.konto, None)
        p.evaluate("dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))")
        _nichts_zu_sehen(p)
    finally:
        s.schliessen()


def test_anderer_tab_geht_beim_abmelden_mit(echter_server, browser):  # noqa: F811
    s = _anmelden(browser, echter_server)
    try:
        p = s.oeffne("#/kaeufe")
        zweiter = s.ctx.new_page()
        zweiter.goto(s.basis + "/#/kaeufe")
        expect(zweiter.locator("#seite")).to_contain_text(DATEN)
        ruhe(zweiter)
        zweiter.evaluate("location.hash = '#/belege'")          # damit vor dem ersetzten Eintrag einer mit Depot liegt
        expect(zweiter.locator("#seite h1")).to_have_text("Belege")
        ruhe(zweiter)
        _abmelden(p)
        _nichts_zu_sehen(zweiter)
        _zurueck(zweiter)
        _nichts_zu_sehen(zweiter)
    finally:
        s.schliessen()


def test_beendete_sitzung_fuehrt_beim_zurueckkehren_zur_anmeldung(echter_server, browser):  # noqa: F811
    """Auf einem anderen Gerät abgemeldet oder dort das Passwort geändert: Wer den Tab wieder ansieht, sieht die Anmeldung, danach dieselbe Seite."""
    s = _anmelden(browser, echter_server)
    try:
        p = s.oeffne("#/kaeufe")
        echter_server[1].state.konten.andere_beenden(s.konto, None)
        p.evaluate("document.dispatchEvent(new Event('visibilitychange', { bubbles: true }))")
        _nichts_zu_sehen(p)
        p.fill("input[name=name]", "Erika")
        p.fill("input[name=passwort]", PW)
        p.click("button[type=submit]")
        p.wait_for_url(re.compile("#/kaeufe"))
        expect(p.locator("#seite")).to_contain_text(DATEN)
    finally:
        s.schliessen()


def test_passwortwechsel_laesst_die_eigenen_tabs_offen(echter_server, browser):  # noqa: F811
    s = _anmelden(browser, echter_server)
    try:
        p = s.oeffne("#/kaeufe")
        r = s.ctx.request.put(s.basis + "/api/konto/passwort", headers={"Origin": s.basis}, data={"alt": PW, "neu": "erika-neues-passwort-7"})
        assert r.status == 200, r.text()
        p.evaluate("document.dispatchEvent(new Event('visibilitychange', { bubbles: true }))")
        s.ruhig()
        expect(p.locator("#seite")).to_contain_text(DATEN)
        assert "/anmeldung/" not in p.url
    finally:
        s.schliessen()


# --- Abgemeldet, aber hier wartet noch etwas ---

CSV = "Datum;Art;ISIN;Papiername;Stück;Kurs;Gebühren;Betrag;Notiz\n2026-06-01;kauf;ZZ00HAFN0011;Hafen Kapital Fonds;5;72;0;360;Import\n"
SICHTBAR = "document.dispatchEvent(new Event('visibilitychange', { bubbles: true }))"


def _upload_haengt(s):
    """Ein Upload, dessen Anfrage der Test festhält; jede Rückfrage des Browsers wird mit „Bleiben“ beantwortet."""
    p, halten = s.oeffne("#/belege"), []
    p.on("dialog", lambda d: d.dismiss())
    p.route("**/api/dokumente", halten.append)
    p.mouse.click(5, 5)                                        # ohne eine Geste fragt der Browser beim Verlassen nicht
    p.set_input_files("#datei", files=[datei("Kauf Weltaktien.pdf", kauf_welt())])
    unterwegs(p, halten)
    return p, halten


def _verdeckt(p):
    blatt = p.locator("#warteblatt")
    expect(blatt).to_be_visible()
    expect(blatt).to_contain_text("Du bist abgemeldet")
    sichtbar = p.locator("body").inner_text() + p.title()
    assert DATEN not in sichtbar and "Kauf Weltaktien" not in sichtbar


def _neu_anmelden(s, name="Erika", pw=PW):
    r = s.ctx.request.post(s.basis + "/api/anmeldung/lokal", headers={"Origin": s.basis}, data={"name": name, "passwort": pw})
    assert r.status == 200, r.text()


def _belege(s):
    return s.ctx.request.get(s.basis + "/api/dokumente").json()["anzahl"]


def _weiter(p):
    p.unroute("**/api/dokumente")
    p.locator("#lauf button", has_text="Fortsetzen").click()
    expect(p.locator("#lauf")).to_contain_text("Ausblenden")


@pytest.mark.parametrize("eigener", [True, False])
def test_abmelden_waehrend_eines_uploads_verliert_nichts(echter_server, browser, eigener):  # noqa: F811
    """Im eigenen und im anderen Tab: keine leere Seite, nichts vom Depot zu sehen, und nach der Anmeldung geht der Upload weiter."""
    s = _anmelden(browser, echter_server)
    try:
        vorher = _belege(s)
        p, halten = _upload_haengt(s)
        if eigener:
            p.locator("#kontoBtn").click()
            p.locator("#kontoMenue").get_by_role("button", name="Abmelden").click()
        else:
            zweiter = s.ctx.new_page()
            zweiter.goto(s.basis + "/#/kaeufe")
            expect(zweiter.locator("#seite")).to_contain_text(DATEN)
            _abmelden(zweiter)
        _verdeckt(p)
        halten[0].continue_()
        p.keyboard.press("Escape")
        p.keyboard.press("Escape")
        p.evaluate("location.hash = '#/kaeufe'")
        p.evaluate(SICHTBAR)                                   # noch nicht wieder angemeldet
        ruhe(p)
        _verdeckt(p)
        p.evaluate("location.hash = '#/belege'")
        _neu_anmelden(s)
        p.evaluate(SICHTBAR)
        expect(p.locator("#warteblatt")).to_have_count(0)
        _weiter(p)
        s.ruhig()
        assert _belege(s) == vorher + 1
    finally:
        s.schliessen()


def test_meldet_sich_jemand_anderes_an_beginnt_der_tab_von_vorn(echter_server, browser):  # noqa: F811
    s = _anmelden(browser, echter_server)
    try:
        echter_server[1].state.konten.anlegen("Max", "max-passwort-123")
        p, halten = _upload_haengt(s)
        p.locator("#kontoBtn").click()
        p.locator("#kontoMenue").get_by_role("button", name="Abmelden").click()
        _verdeckt(p)
        halten[0].continue_()
        ruhe(p)
        s.foto("abgemeldet", ganz=False)
        _neu_anmelden(s, "Max", "max-passwort-123")
        p.evaluate("() => { window.marke = 1; }")
        p.evaluate(SICHTBAR)
        p.wait_for_function("() => !window.marke")
        expect(p.locator("#kontoBtn")).to_contain_text("Max")
        ruhe(p)
        assert DATEN not in p.locator("body").inner_text() and p.locator("#warteblatt, #lauf section").count() == 0
        assert _belege(s) == 0
    finally:
        s.schliessen()


def test_angehaltener_upload_uebersteht_eine_beendete_sitzung(echter_server, browser):  # noqa: F811
    s = _anmelden(browser, echter_server)
    try:
        p, halten = _upload_haengt(s)
        echter_server[1].state.konten.andere_beenden(s.konto, None)
        halten[0].continue_()
        expect(p.locator("#lauf button", has_text="Fortsetzen")).to_be_visible()
        s.ruhig()
        p.evaluate(SICHTBAR)
        s.ruhig()
        expect(p.locator("#baender")).to_contain_text("Anmeldung ist abgelaufen")
        assert "/anmeldung/" not in p.url
        _neu_anmelden(s)
        p.evaluate(SICHTBAR)
        expect(p.locator("#baender")).not_to_contain_text("Anmeldung ist abgelaufen")
        _weiter(p)
    finally:
        s.schliessen()


def test_vorschau_eines_imports_uebersteht_eine_beendete_sitzung(echter_server, browser):  # noqa: F811
    s = _anmelden(browser, echter_server)
    try:
        p = s.oeffne("#/einstellungen/daten")
        p.set_input_files("#importDatei", files=[datei("lotwise.csv", CSV.encode(), "text/csv")])
        expect(p.locator("#importVorschau table.t")).to_be_visible()
        s.ruhig()
        echter_server[1].state.konten.andere_beenden(s.konto, None)
        p.evaluate(SICHTBAR)
        expect(p.locator("#baender")).to_contain_text("Anmeldung ist abgelaufen")
        s.ruhig()
        assert "/anmeldung/" not in p.url
        expect(p.locator("#importVorschau table.t")).to_be_visible()
    finally:
        s.schliessen()


def test_verwerfen_fuehrt_zur_anmeldung(echter_server, browser):  # noqa: F811
    s = _anmelden(browser, echter_server)
    try:
        p, halten = _upload_haengt(s)
        p.locator("#kontoBtn").click()
        p.locator("#kontoMenue").get_by_role("button", name="Abmelden").click()
        _verdeckt(p)
        halten[0].continue_()
        ruhe(p)
        p.locator("#warteblatt").get_by_role("button", name="Verwerfen und zur Anmeldung").click()
        p.wait_for_url(ANMELDUNG)
        _nichts_zu_sehen(p)
    finally:
        s.schliessen()


def test_eingabe_in_einem_anderen_tab_bleibt_beim_abmelden(echter_server, browser):  # noqa: F811
    s = _anmelden(browser, echter_server)
    try:
        p = s.oeffne("#/konto")
        zweiter = s.ctx.new_page()
        zweiter.goto(s.basis + "/#/kaeufe")
        expect(zweiter.locator("#seite")).to_contain_text(DATEN)
        ruhe(zweiter)
        zweiter.keyboard.press("n")
        zweiter.get_by_role("button", name="Kauf", exact=True).click()
        notiz = zweiter.locator("#formular input:not([type=date]):visible").first
        notiz.fill("7")
        _abmelden(p)
        _verdeckt(zweiter)
        _neu_anmelden(s)
        zweiter.evaluate(SICHTBAR)
        expect(zweiter.locator("#warteblatt")).to_have_count(0)
        expect(notiz).to_be_visible()
        expect(notiz).to_have_value("7")
    finally:
        s.schliessen()


def test_misslungenes_abmelden_sieht_nicht_gelungen_aus(echter_server, browser):  # noqa: F811
    s = _anmelden(browser, echter_server)
    try:
        p = s.oeffne("#/kaeufe")
        p.route("**/api/anmeldung/abmelden", lambda r: r.fulfill(status=503, body=""))
        p.locator("#kontoBtn").click()
        p.locator("#kontoMenue").get_by_role("button", name="Abmelden").click()
        expect(p.locator("#toast")).to_contain_text("vielleicht noch angemeldet")
        assert "/anmeldung/" not in p.url
        p.unroute("**/api/anmeldung/abmelden")
        p.locator("#toast button", has_text="Noch einmal").click()
        p.wait_for_url(ANMELDUNG)
        assert s.ctx.request.get(s.basis + "/api/konto").status == 401
    finally:
        s.schliessen()


# --- Anmeldeseite ---

@pytest.mark.parametrize("grund, satz", [("gesperrt", "Dieses Konto ist gesperrt."), ("constructor", "fehlgeschlagen"), ("toString", "fehlgeschlagen"),
                                         ("__proto__", "fehlgeschlagen"), ("erfunden", "fehlgeschlagen")])
def test_nur_bekannte_fehler_haben_einen_eigenen_text(echter_server, browser, grund, satz):  # noqa: F811
    echter_server[1].state.konten.anlegen("Erika", PW, verwalter=True)
    s = Seite(browser, echter_server[0], 1440, ersatz=False)
    try:
        s.page.goto(f"{s.basis}/anmeldung/?fehler={grund}")
        expect(s.page.locator("#meldung")).to_contain_text(satz)
        assert not re.search(r"function|\[object", s.page.locator("#meldung").inner_text())
    finally:
        s.schliessen()


@pytest.mark.parametrize("neu", [True, False])
def test_einladung_aus_neuem_und_altem_verweis(echter_server, browser, neu):  # noqa: F811
    """Der Verweis trägt den Code hinter dem #, ältere noch als ?einladung=; beide führen zum Verbinden, und in der Adresszeile bleibt er nicht."""
    basis, app, anbieter = echter_server
    k = app.state.konten
    k.anlegen("Erika", PW, verwalter=True)
    code = k.einladung_anlegen(k.anlegen("Lena"))
    s = Seite(browser, basis, 1440, ersatz=False, auch=(anbieter.url,), ignore_https_errors=True)
    try:
        p, adressen = s.page, []
        p.on("request", lambda r: r.url.startswith(basis) and adressen.append(r.url + r.headers.get("referer", "")))
        p.goto(basis + "/anmeldung/")                        # der Tab zeigt die Seite schon; dann der eingefügte Verweis
        expect(p.locator("form#lokal")).to_be_visible()
        p.evaluate("ziel => location.assign(ziel)", basis + ("/anmeldung/#einladung=" if neu else "/anmeldung/?einladung=") + code)
        expect(p.locator("#einladung-text")).to_be_visible()
        assert code not in p.url
        p.locator("#sso").click()
        p.wait_for_url(basis + "/")
        assert [x["name"] for x in k.liste() if x["sso"]] == ["Lena"]
        assert any(code in a.split("#")[0] for a in adressen) == (not neu)
    finally:
        s.schliessen()

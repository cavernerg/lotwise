"""Einstellungen › MCP (KI-Zugang) gegen den echten Server: Schlüssel anlegen, einmal zeigen, Beträge-Stufe ändern, widerrufen; Verlauf und
Kennzeichnung nach einem schreibenden Werkzeug; „Beträge verbergen“; ohne Konto eine Erklärung."""
import re

import httpx
import pytest
from playwright.sync_api import expect

from lotwise.ki import zugang
from tests import ki_hilfe as h
from tests.oberflaeche.conftest import Seite, unterwegs
from tests.oberflaeche.test_auswahl_schalter import AUSWAHL
from tests.oberflaeche.test_hinweise import FORM

NORD = "ZZ00NORD0002"


@pytest.fixture
def echt(tmp_path, monkeypatch, browser):
    """(Seite in Breite, App, KI-Programm zu einem Klartext), angemeldet als erika mit Musterdepot; der KI-Zugang ist aus."""
    seiten = []
    with h.laufend(tmp_path, monkeypatch, lambda app: zugang.einstellen(app.state.konten, 1, erlaubt=False)) as (basis, app), \
            httpx.Client(base_url=basis, timeout=60, trust_env=False) as netz:
        def seite(breite=1440):
            x = Seite(browser, basis, breite, ersatz=False)
            seiten.append(x)
            r = x.ctx.request.post(basis + "/api/anmeldung/lokal", headers={"Origin": basis}, data={"name": "erika", "passwort": h.PW})
            assert r.status == 200, r.text()
            return x
        yield seite, app, lambda klartext: h.Ki(netz, klartext)
        for x in seiten:
            x.schliessen()


def _anlegen(p, name="Laptop", recht="lesen", betraege="verborgen"):
    p.locator("#kiAnlegen").click()
    p.fill("#formular input[name=name]", name)
    p.locator(f"#formular input[name=recht][value={recht}]").check()
    p.locator("#formular input[name=verborgen]").set_checked(betraege == "verborgen")
    p.fill("#formular input[name=passwort]", h.PW)
    p.locator("#formular button[type=submit]").click()
    p.locator("#kiNeu", has_text=name).wait_for()
    return p.locator("#kiKlartext").input_value()


def _zeile(p, name):
    return p.locator("#kiSchluessel tbody tr", has_text=name)


def test_schluessel_anlegen_zeigen_aendern_widerrufen(echt):
    seite, app, ki = echt
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    expect(p.locator("#einstInhalt")).not_to_contain_text("KI-Zugang")                      # steht nur noch im eigenen Reiter
    p.locator(".es-reiter a", has_text=re.compile("^MCP$")).click()
    wort = p.locator("#h-ki .wort", has_text=re.compile("^KI-Zugang$"))                     # was das ist, steht am Wort
    wort.click()
    expect(p.locator(".erkl-blase")).to_contain_text("MCP heißt der Weg")
    p.keyboard.press("Escape")
    expect(p.locator("nav a[aria-current=page]").first).to_contain_text("Einstellungen")
    expect(p.locator("#kiAnlegen")).to_be_disabled()              # erst erlauben
    p.locator("#kiErlaubt").check()
    p.locator("#toast", has_text="erlaubt").wait_for()

    # ohne richtiges Passwort kein Schlüssel; die Eingaben bleiben
    p.locator("#kiAnlegen").click()
    p.fill("#formular input[name=name]", "Laptop")
    p.fill("#formular input[name=passwort]", "falsch-falsch-falsch")
    p.locator("#formular button[type=submit]").click()
    expect(p.locator("#fehlt-passwort")).to_contain_text("Passwort stimmt nicht")                     # am Feld
    p.keyboard.press("Escape")                                                              # Getipptes geht nicht ohne Rückfrage verloren
    p.locator("#formular .verwerfen button", has_text="Verwerfen").click()

    klartext = _anlegen(p)
    assert re.fullmatch(r"lw_[a-z2-7]{52}", klartext)
    befehl = p.locator("#kiBefehl").input_value()
    assert befehl.startswith("claude mcp add ") and s.basis + "/mcp" in befehl and f'"Authorization: Bearer {klartext}"' in befehl
    expect(p.locator("#seite .es-ki-kopie button")).to_have_text(["Schlüssel kopieren", "Befehl kopieren", "Befehl ohne Schlüssel kopieren", "Adresse kopieren"])   # jeder sagt, was er kopiert
    s.foto("ki-neuer-schluessel")
    # zurück im Fenster (nach dem Einfügen im anderen Programm): der Schlüssel steht noch da
    p.evaluate("document.dispatchEvent(new Event('visibilitychange', { bubbles: true }))")
    s.ruhig()
    expect(p.locator("#kiKlartext")).to_have_value(klartext)

    einstand = lambda: ki(klartext)("papier", papier=NORD)  # noqa: E731
    verborgen = str(einstand())
    p.locator("#kiNeu button", has_text="Fertig").click()
    expect(p.locator("#kiNeu")).to_have_count(0)
    s.oeffne("#/einstellungen/mcp")
    assert klartext not in p.content() and klartext[7:20] not in p.content()                # nur einmal
    expect(_zeile(p, "Laptop")).to_contain_text(klartext[:7])
    expect(_zeile(p, "Laptop")).to_contain_text("nur lesen")
    expect(_zeile(p, "Laptop")).to_contain_text("verborgen")
    expect(_zeile(p, "Laptop")).to_contain_text("in 90 Tagen")                              # letzte Nutzung und Zahl der Aufrufe

    # Stufe wirkt sofort; mehr zeigen verlangt das Passwort, verbergen nicht
    _zeile(p, "Laptop").locator("button", has_text="Beträge zeigen").click()
    p.fill("#formular input[name=passwort]", h.PW)
    p.locator("#formular button[type=submit]").click()
    _zeile(p, "Laptop").locator("button", has_text="Beträge verbergen").wait_for()
    assert str(einstand()) != verborgen
    _zeile(p, "Laptop").locator("button", has_text="Beträge verbergen").click()
    _zeile(p, "Laptop").locator("button", has_text="Beträge zeigen").wait_for()
    assert str(einstand()) == verborgen

    # widerrufen mit Rückfrage; danach ist zu
    _zeile(p, "Laptop").locator("button", has_text="Widerrufen …").click()
    p.locator("#formular button[type=submit]").click()
    p.locator("#kiFrueher summary", has_text="1 früherer Schlüssel").click()
    expect(p.locator("#kiFrueher li", has_text="Laptop")).to_contain_text("widerrufen")
    expect(p.locator("#kiSchluessel")).to_have_count(0)
    assert ki(klartext).post("tools/list").status_code == 401
    s.oeffne("#/konto")
    for t in ("Zugangsschlüssel für ein KI-Programm angelegt", "Zugangsschlüssel für ein KI-Programm widerrufen", "KI-Zugang erlaubt"):
        expect(p.locator("section[aria-labelledby=h-verlauf]")).to_contain_text(t)
    s.sauber(erlaubt=("401", "409", "422"))


def test_geheime_angaben_und_anleitungen(echt):
    seite, app, ki = echt
    s = seite(390)
    p = s.oeffne("#/einstellungen/mcp")
    p.fill("#kiGeheim", "Musterweg 1\nMax Beispiel\n")
    p.locator("button", has_text="Angaben speichern").click()
    p.locator("#toast", has_text="gespeichert").wait_for()
    assert zugang.einstellung(app.state.konten, 1)["geheim"] == ["Musterweg 1", "Max Beispiel"]
    s.oeffne("#/einstellungen/mcp")
    expect(p.locator("#kiGeheim")).to_have_value("Musterweg 1\nMax Beispiel")
    paket = p.locator("a[href='/api/ki/lotwise.mcpb']")
    assert paket.count() == 1 and s.ctx.request.get(s.basis + paket.get_attribute("href")).body()[:2] == b"PK"
    links = p.locator("a[href^='/api/ki/anleitungen/']")
    assert links.count() == 8
    assert s.ctx.request.get(s.basis + links.first.get_attribute("href")).body()[:2] == b"PK"
    for d in p.locator("#kiProgramme details").all():
        d.locator("summary").click()
    s.foto("ki-seite", ganz=False)
    s.sauber()


def test_verlauf_kennzeichnung_und_verborgene_betraege(echt):
    seite, app, ki = echt
    s = seite()
    p = s.oeffne("#/einstellungen/mcp")
    p.locator("#kiErlaubt").check()
    p.locator("#toast", has_text="erlaubt").wait_for()
    programm = ki(_anlegen(p, "Laptop", "schreiben", "sichtbar"))
    bid = programm("buchung_anlegen", buchung={"art": "kauf", "isin": NORD, "datum": "2026-04-07", "stueck": 7, "netto": 543.21},
                   trotz_aehnlicher=True)["buchungen"][0]["id"]
    programm("buchung_korrigieren", buchung_id=bid, aenderungen={"netto": 555.55}, grund="Zahl 555,55 € laut Beleg")
    frage = programm("pruefliste")["fragen"][0]["id"]
    programm("frage_beantworten", frage_id=frage, antwort="wert", werte={"netto": 543.21}, grund="laut Unterlage")
    p.locator("#kiNeu button", has_text="Fertig").click()
    p.locator("#verbergenBtn").click()
    s.oeffne("#/einstellungen/mcp")
    v = p.locator("#kiVerlauf")
    zeilen = v.locator("tbody tr")
    expect(zeilen).to_have_count(3)
    expect(zeilen.nth(1)).to_contain_text("1 Buchung geändert")
    expect(zeilen.nth(1)).to_contain_text("Laptop")
    assert not re.search(r"543|555|€", v.inner_text())                                      # auch ohne den Schalter keine Beträge
    s.foto("ki-verlauf")
    p.locator("#verbergenBtn").click()
    zeilen.nth(2).locator("a").first.click()                                       # Verweis auf die Buchung
    p.locator("#kaufAuszug button", has_text="Änderungen ansehen").click()
    schublade = p.locator("ol.verlauf")
    expect(schublade).to_contain_text("über KI-Zugang „Laptop“")
    assert schublade.locator("li", has_text="über KI-Zugang „Laptop“").count() == 2          # angelegt und korrigiert
    s.oeffne("#/belege?t=erledigt")
    expect(p.locator("ul.erledigt-l li", has_text="über KI-Zugang „Laptop“")).to_have_count(1)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_weitere_adressen_fuehren_zum_reiter(echt, breite):
    s = echt[0](breite)
    for alt, titel in (("#/ki", None), ("#/einstellungen/h-ki", "KI-Zugang"), ("#/einstellungen/h-ki-schl", "Zugangsschlüssel"),
                       ("#/einstellungen/h-ki-prog", "Programm verbinden"), ("#/einstellungen/h-ki-verl", "Was KI-Programme geändert haben")):
        p = s.oeffne(alt)
        expect(p).to_have_url(re.compile(r"#/einstellungen/mcp$"))
        expect(p.locator("#seite h2 .wort").first).to_have_text("KI-Zugang")
        if titel:
            expect(p.locator("#seite h2", has=p.get_by_text(titel, exact=True)), alt).to_be_focused()
    s.sauber()


def test_neuer_schluessel_ist_nach_dem_wechsel_des_reiters_weg(echt):
    """Auch wer nur mit der Tastatur zu einem anderen Reiter und zurück geht, sieht den Klartext nicht noch einmal."""
    seite, app, _ = echt
    zugang.einstellen(app.state.konten, 1, erlaubt=True)
    p = seite().oeffne("#/einstellungen/mcp")
    klartext = _anlegen(p)
    p.locator(".es-reiter a[href$='/daten']").press("Enter")
    expect(p).to_have_url(re.compile("#/einstellungen/daten$"))
    expect(p.locator("#kiKlartext")).to_have_count(0)
    p.locator(".es-reiter a[href$='/mcp']").press("Enter")
    expect(_zeile(p, "Laptop")).to_be_visible()
    expect(p.locator("#kiKlartext")).to_have_count(0)
    assert klartext not in p.content()


@pytest.mark.parametrize("breite", [1440, 390])
def test_auf_dem_server_abgeschaltet_kein_reiter(tmp_path, monkeypatch, browser, breite):
    with h.laufend(tmp_path, monkeypatch, LOTWISE_KI="aus") as (basis, _):
        s = Seite(browser, basis, breite, ersatz=False)
        try:
            s.ctx.request.post(basis + "/api/anmeldung/lokal", headers={"Origin": basis}, data={"name": "erika", "passwort": h.PW})
            p = s.oeffne("#/einstellungen")
            punkte = p.locator(".es-liste a, .es-reiter a")
            expect(punkte).to_have_count(7)
            assert not any("MCP" in x or "KI-" in x for x in punkte.all_inner_texts())
            for alt in ("#/ki", "#/einstellungen/mcp", "#/einstellungen/h-ki"):             # Lesezeichen: wie ohne Bereich
                s.oeffne(alt)
                expect(p).to_have_url(re.compile(r"#/einstellungen$"))
                expect(punkte).to_have_count(7)
            s.oeffne("#/hilfe")
            expect(p.locator("#seite")).not_to_contain_text("KI-Programme")
            s.sauber()
        finally:
            s.schliessen()


def test_ohne_konto_eine_erklaerung(seite):
    s = seite(ersatz=False)
    p = s.oeffne("#/einstellungen/mcp")
    p.locator("h2", has_text="Kein Konto").wait_for()
    s.sauber(erlaubt=("400", "404"))


def test_schritte_ohne_rueckweg_nur_ausdruecklich(echt):
    seite, app, _ = echt
    zugang.einstellen(app.state.konten, 1, erlaubt=True)
    p = seite(390).oeffne("#/einstellungen/mcp")
    _anlegen(p, "Ohne", "schreiben")
    expect(_zeile(p, "Ohne")).to_be_visible()
    expect(_zeile(p, "Ohne")).not_to_contain_text("ohne Rückweg")
    p.locator("#kiAnlegen").click()
    expect(p.locator("#formular input[name=recht]")).to_have_count(3)                      # drei Rechte, das kleinste ist vorgewählt
    expect(p.locator("#formular input[name=recht][value=lesen]")).to_be_checked()
    expect(p.locator("#formular input[name=verborgen]")).to_be_checked()
    for wert, folge in (("lesen", "ändert aber nichts"), ("schreiben", "Alles lässt sich zurücknehmen"), ("alles", "nicht zurücknehmen")):   # unter jeder Wahl steht, was daraus folgt
        expect(p.locator("#formular .option", has=p.locator(f"input[value={wert}]")).locator(".es-zusatz")).to_contain_text(folge)
    expect(p.locator("#formular .option .wort")).to_have_text("nicht zurücknehmen")
    p.locator("#formular button", has_text="Abbrechen").click()
    _anlegen(p, "Mit", "alles")
    expect(_zeile(p, "Mit")).to_contain_text("auch ohne Rückweg")
    assert [z["ohne_rueckweg"] for z in zugang.liste(app.state.konten, 1)] == [True, False]


@pytest.mark.parametrize("breite", [1440, 1260, 1024, 800, 390])
def test_ein_hauptknopf_nichts_zu_breit_und_grosse_tippflaechen(echt, breite):
    """Vor dem Erlauben, mit neuem Schlüssel, mit Schlüssel und Verlauf: höchstens ein Hauptknopf, keine Überbreite, am Handy alles ab 44 px."""
    seite, app, ki = echt
    s = seite(breite)
    p = s.oeffne("#/einstellungen/mcp")

    def pruefe():
        ragt = "l => l.filter(t => t.getBoundingClientRect().right > t.closest('section').getBoundingClientRect().right + 1).map(t => t.id)"
        assert p.locator("#seite table").evaluate_all(ragt) == []
        zerteilt = "l => l.filter(b => b.getClientRects().length > 1 && !b.textContent.includes(' ')).map(b => b.textContent)"
        assert p.locator("#kiSchluessel tbody b, #kiSchluessel thead th").evaluate_all(zerteilt) == []
        assert p.locator("#seite .knopf.haupt:visible").count() == 1
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        p.locator("#seite details").evaluate_all("l => l.forEach(d => { d.open = true; })")
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if breite == 390:
            klein = p.locator("#seite :is(button,select,textarea,summary,a,label.schalter,input.feld):visible").evaluate_all(
                "l => l.map(e => [e.getBoundingClientRect(), e]).filter(([r, e]) => r.height < 43.5).map(([r, e]) => e.outerHTML.slice(0, 80) + r.height)")
            assert klein == []
    pruefe()
    p.locator("#kiErlaubt").check()
    p.locator("#toast", has_text="erlaubt").wait_for()
    programm = ki(_anlegen(p, "Laptop mit einem langen Namen", "alles", "sichtbar"))
    pruefe()
    programm("buchung_anlegen", buchung={"art": "kauf", "isin": NORD, "datum": "2026-04-07", "stueck": 7, "netto": 543.21}, trotz_aehnlicher=True)
    programm("kontobuchung_anlegen", art="einzahlung", datum="2026-04-07", betrag=100, bankkonto="Tagesgeld", waehrung="EUR", neues_bankkonto=True, depot="eigen")
    p.locator("#kiNeu button", has_text="Fertig").click()
    expect(p.locator("#kiAnlegen")).to_be_focused()
    s.oeffne("#/einstellungen/mcp")
    expect(p.locator("#kiVerlauf tbody tr")).to_have_count(2)
    expect(p.locator("#kiVerlauf tbody tr").first).to_contain_text("1 Einzahlung oder Auszahlung eingetragen")
    expect(p.locator("#kiVerlauf a", has_text="Buchungen von Hand")).to_have_attribute("href", re.compile("a%3Dkonten|a=konten"))
    pruefe()
    s.sauber()


def test_passwortwechsel_bietet_an_alle_schluessel_zu_widerrufen(echt):
    seite, app, ki = echt
    k = app.state.konten
    zugang.einstellen(k, 1, erlaubt=True)
    schluessel = [zugang.anlegen(k, 1, n)[1] for n in ("a", "b")]
    p = seite().oeffne("#/konto")

    def wechseln(alt, neu):
        p.locator("button", has_text="Passwort ändern").click()
        for feld, wert in (("alt", alt), ("neu", neu), ("wdh", neu)):
            p.fill(f"#formular input[name={feld}]", wert)
        p.locator("#formular button[type=submit]").click()
    wechseln(h.PW, "ganz-neues-kennwort-7")
    p.locator("#formular", has_text="Betrifft 2 Zugangsschlüssel für KI-Programme").wait_for()
    p.locator("#formular button", has_text="Abbrechen").click()
    assert all(zugang.pruefen(k, t) for t in schluessel)
    wechseln("ganz-neues-kennwort-7", "noch-ein-kennwort-8")
    p.locator("#formular", has_text="2 Zugangsschlüssel").wait_for()
    p.locator("#formular button", has_text="Alle Schlüssel widerrufen").click()
    p.locator("#toast", has_text="widerrufen").wait_for()
    assert not any(zugang.pruefen(k, t) for t in schluessel)
    wechseln("noch-ein-kennwort-8", h.PW)                                                   # keine mehr: keine Frage
    expect(p.locator("#toast")).to_contain_text("Passwort geändert")
    expect(p.locator("#formular")).to_be_hidden()


@pytest.mark.parametrize("breite", [1440, 390])
def test_immer_sichtbar_sind_nur_drei_dinge(echt, breite):
    """Der Anbieter, die Warnung ohne https und, beim Anlegen, was das gewählte Recht erlaubt. Alles Weitere steht am Wort und in der Hilfe."""
    seite, app, _ = echt
    zugang.einstellen(app.state.konten, 1, erlaubt=True)
    s = seite(breite)
    p = s.oeffne("#/einstellungen/mcp")
    saetze = p.locator("#seite .satz:visible, #seite .hinweis:visible, #seite [data-satz]:visible")
    expect(saetze).to_have_count(2)
    expect(p.locator("#seite .leere-ansicht[data-lage=klein]:visible")).to_have_text(["Noch kein Schlüssel.", "Noch nichts."])
    assert p.evaluate(FORM) == []
    expect(p.locator("#kiAnbieter")).to_contain_text("geht an seinen Anbieter")
    expect(p.locator("#kiOhneHttps")).to_contain_text("im Netz lesbar")
    assert p.locator("#kiProgramme details[open]").count() == 0                             # Anleitungen bleiben zugeklappt
    s.oeffne("#/hilfe")
    for t in ("Was erfährt ein KI-Programm von mir?", "Was darf ein KI-Programm ändern?", "Warum warnt Lotwise ohne https?"):
        expect(p.locator("#seite summary", has_text=t)).to_have_count(1)
    s.sauber()


def _gestoert(p, pfad):
    p.route(re.compile(pfad), lambda r: r.fulfill(status=503, json={"fehler": {"code": "belegt", "text": "Gerade belegt."}}) if r.request.method == "PUT" else r.fallback())


def test_schalter_gilt_sofort_und_springt_bei_einem_fehler_zurueck(echt):
    seite, app, _ = echt
    s = seite()
    p = s.oeffne("#/einstellungen/mcp")
    _gestoert(p, r".*/api/ki$")
    haken = p.locator("#kiErlaubt")
    haken.focus()
    p.keyboard.press("Space")
    expect(p.locator("label:has(#kiErlaubt) + .fehlerband")).to_contain_text("Gerade belegt")
    expect(haken).not_to_be_checked()
    expect(haken).to_be_focused()
    p.unroute_all(behavior="ignoreErrors")
    p.keyboard.press("Space")
    expect(p.locator("#toast")).to_contain_text("erlaubt")
    expect(p.locator("label:has(#kiErlaubt) + .fehlerband")).to_have_count(0)
    assert zugang.einstellung(app.state.konten, 1)["erlaubt"]


def test_angaben_speichern_sagt_was_es_tut_und_behaelt_die_eingabe(echt):
    """Wie jeder Knopf, der sofort sendet: gesperrt mit „Wird gespeichert …“, sendet einmal, der Fehler steht am Knopf."""
    seite, app, _ = echt
    p = seite().oeffne("#/einstellungen/mcp")
    halten = []
    p.route(re.compile(r".*/api/ki$"), lambda r: halten.append(r) if r.request.method == "PUT" else r.fallback())
    p.fill("#kiGeheim", "Musterweg 1")
    knopf = p.locator("section[aria-labelledby=h-ki-geheim] .knopfreihe button")
    knopf.focus()
    p.keyboard.press("Enter")
    expect(knopf).to_have_attribute("aria-busy", "true")
    p.keyboard.press("Enter")
    unterwegs(p, halten)
    p.wait_for_timeout(200)
    assert len(halten) == 1
    halten[0].fulfill(status=503, json={"fehler": {"code": "belegt", "text": "Gerade belegt."}})
    expect(p.locator("section[aria-labelledby=h-ki-geheim] .fehlerband")).to_contain_text("Gerade belegt")
    expect(knopf).to_have_text("Angaben speichern")
    expect(knopf).to_be_focused()
    expect(p.locator("#kiGeheim")).to_have_value("Musterweg 1")


@pytest.mark.parametrize("breite", [1440, 390])
def test_recht_ist_dieselbe_auswahl_wie_ueberall(echt, breite):
    seite, app, _ = echt
    zugang.einstellen(app.state.konten, 1, erlaubt=True)
    p = seite(breite).oeffne("#/einstellungen/mcp")
    p.locator("#kiAnlegen").click()
    rechte = p.locator("#formular fieldset.optionen label.option")
    expect(rechte).to_have_count(3)
    expect(rechte.first).to_contain_text("(Vorgabe)")
    assert p.evaluate(AUSWAHL, "#formular") == []

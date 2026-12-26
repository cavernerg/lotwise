"""Seite Meldungen gegen den Musterserver mit Bote als Attrappe: Meldeweg anlegen und testen, die Adresse kommt nie in den
Browser zurück, Regel „neue Fragen“ anlegen und pausieren, Verlauf und Seite einer Meldung, Glocke, Beträge verbergen. Token und Namen erfunden; kein Netz (DNS als Attrappe)."""
import re
import socket
import time
from contextlib import contextmanager

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise.meldungen import db as mdb, melder, transport
from lotwise.web.schutz import Nutzer
from tests.attrappen_bote import BoteAttrappe
from tests.oberflaeche.conftest import Seite

TOKEN = "zzErfundenerToken0815qq"


def _dns(host, port, *a):
    ip = "10.0.0.5" if host.startswith("nas.") else "93.184.215.14"
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]


@contextmanager
def meldeserver(tmp_path, entwicklung=True):
    """Wie muster_server.laufender_server, dazu ein Melder mit Bote-Attrappe (ohne Zeitplan). entwicklung=False: angemeldet
    ist, wen die Test-Kopfzeile nennt."""
    from lotwise.__main__ import server
    from lotwise.web.app import Konfiguration
    env = ms.umgebung(tmp_path, muster=True, entwicklung=entwicklung)
    s = server(Konfiguration.aus_umgebung(env))
    app = ms.anmeldung_ueber_kopfzeile(s.config.app)
    bote = BoteAttrappe()
    n = app.state.konfig.musternutzer
    app.state.meldungen = melder.Melder(app, env={}, bote=bote, nutzer_liste=lambda: [n], gesperrt=lambda: set(), aufloesen=_dns)
    transport.einrichten()                       # lädt Apprise; auf einem ausgelasteten Rechner dauert das länger, als die Tests warten
    with ms.im_faden(s):
        yield f"http://127.0.0.1:{env['LOTWISE_PORT']}", app, bote, n


@pytest.fixture
def lage(browser, tmp_path):
    with meldeserver(tmp_path) as (basis, app, bote, n):
        s = Seite(browser, basis)
        antworten = []
        s.page.on("response", lambda r: antworten.append(r) if "/api/" in r.url else None)
        try:
            yield s, app, bote, n, antworten
        finally:
            s.schliessen()


def _menue(zeile, wahl):
    """Handlung aus dem Menü am Ende einer Zeile („Mehr“, bei den Nutzern „Verwalten“)."""
    zeile.get_by_role("button", name=re.compile("^(Mehr|Verwalten)")).click()
    zeile.get_by_role("button", name=wahl, exact=True).click()


def _dienst(p, dienst):
    p.locator(f"#formular input[name=dienst][value={dienst}]").check()


def _serverliste(p):
    """Die Liste erlaubter Server ist zugeklappt, bis jemand sie braucht."""
    if not p.locator("textarea[name=server]").is_visible():
        p.locator(".meld-server summary").click()


def _weg_anlegen(p, name="Handy"):
    _dienst(p, "pushover")
    p.locator("#formular input[name=name]").fill(name)
    p.locator("#formular input[name=f_nutzer]").fill("uErfundenNutzer1")
    p.locator("#formular input[name=f_token]").fill(TOKEN)
    expect(p.locator("#formular input[name=stufe][value=prozente]")).to_be_checked()      # Vorgabe: nur Prozente
    p.locator("#formular button.haupt").click()
    expect(p.locator("#formular")).not_to_be_visible()


def test_meldeweg_anlegen_testen_adresse_nie_im_browser(lage):
    s, app, bote, n, antworten = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    expect(p.locator("h1")).to_have_text("Einstellungen")
    p.locator("#wegNeu").click()
    _dienst(p, "ntfy")
    expect(p.locator("#formular details .hilfe", has_text="ntfy.sh")).to_have_count(1)             # Hilfe zum gewählten Dienst
    _weg_anlegen(p)
    weg = p.locator("li.meldeweg")
    expect(weg).to_have_count(1)
    expect(weg).to_contain_text("Handy")
    expect(weg).to_contain_text("in Ordnung")
    expect(weg).to_contain_text("Nur Prozente")
    assert bote.aufrufe == 1 and bote.gesendet[0][0] == f"pover://uErfundenNutzer1@{TOKEN}"   # Testnachricht nach dem Speichern
    weg.get_by_role("button", name="Testnachricht senden").click()
    expect(weg.locator(".am-knopf")).to_contain_text("Höchstens eine Testnachricht je Minute")   # gerade eben schon eine
    app.state.meldungen.uhr = lambda: time.time() + 120
    weg.get_by_role("button", name="Testnachricht senden").click()
    expect(p.locator("#toast")).to_contain_text("Testnachricht gesendet")
    s.ruhig()
    assert bote.aufrufe == 2
    texte = [r.text() for r in antworten if r.request.method != "HEAD" and not 300 <= r.status < 400]   # 304: ohne Körper
    assert texte and not any(TOKEN in t or "uErfundenNutzer1" in t for t in texte)
    assert TOKEN not in p.content()
    s.sauber(erlaubt=("status of 429",))                          # die abgewiesene zweite Testnachricht


def test_meldeweg_dann_regel_anlegen_und_pausieren(lage):
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    expect(p.locator("#formular h2")).to_have_text("Empfänger eintragen")
    _weg_anlegen(p)
    s.ruhig()
    p = s.oeffne("#/meldungen")
    p.locator("#regelNeu").click()
    expect(p.locator("#formular h2")).to_have_text("Benachrichtigung anlegen")
    p.locator("#formular label", has_text="neue Frage zu deinen Belegen").locator("input").check()
    expect(p.locator("#formular .vorschau")).to_contain_text("Nur Prozente (Handy)")
    expect(p.locator("#formular .vorschau")).to_contain_text("Neue Frage wartet auf deine Antwort")
    p.locator("#formular button.haupt").click()
    regel = p.locator("li.regel")
    expect(regel).to_have_count(1)
    expect(regel).to_contain_text("Wenn eine neue Frage zu deinen Belegen auf dich wartet")
    expect(regel.locator(".marke-s")).to_have_text("aktiv")
    _menue(regel, "Pause 1 Woche")
    expect(regel).to_contain_text("ruht bis")
    _menue(regel, "Weiter")
    expect(regel.locator(".marke-s")).to_have_text("aktiv")
    _menue(regel, "Ändern")                                       # eigener Name; Anlass und Grenze bleiben
    expect(p.locator("#formular")).to_contain_text("Wenn eine neue Frage zu deinen Belegen auf dich wartet")
    p.locator("#formular input[name=name]").fill("Erfundener Name")
    p.locator("#formular button.haupt").click()
    expect(regel.locator("b")).to_have_text("Erfundener Name")
    s.sauber()


def _meldung(app, n, art, fakten):
    con = mdb.oeffnen(n)
    try:
        return mdb.schreibe(con, lambda c: mdb.anlass(c, None, f"probe:{art}", fakten, app.state.meldungen.jetzt_text(), art=art, gruppe="daten"))
    finally:
        con.close()


def test_verlauf_glocke_seite_einer_meldung_und_betraege_verbergen(lage):
    s, app, bote, n, _ = lage
    _meldung(app, n, "pruefpunkt_neu", {"pruefpunkt_id": 1, "papier": "Erfundene Nord AG"})
    aid = _meldung(app, n, "ertrag_eingang", {"papier": "Erfundene Süd AG", "ertrag": "dividende", "betrag": 4711.23, "waehrung": "EUR",
                                              "datum": "2026-12-15"})
    p = s.oeffne("#/meldungen")
    p.locator("#kontoBtn").click()
    glocke = p.locator("#glockeBtn")                               # im Menü am Namen
    expect(glocke).to_be_visible()
    p.keyboard.press("Escape")
    expect(glocke.locator(".anzahl")).to_have_text("2")
    verlauf = p.locator(".verlauf .verlauf-e")
    expect(verlauf).to_have_count(2)
    expect(verlauf.first).to_contain_text("4.711,23 €")
    expect(verlauf.nth(1)).to_contain_text("Erfundene Nord AG")
    expect(verlauf.nth(1).get_by_role("link", name="Zu den Fragen")).to_be_visible()
    p.keyboard.press("v")                                          # Beträge verbergen gilt auch hier
    expect(p.locator(".verlauf .verlauf-e").first).not_to_contain_text("4.711,23")
    expect(p.locator(".verlauf .verlauf-e").first).to_contain_text("•••••")
    p.keyboard.press("v")
    p.locator(".verlauf .verlauf-e").first.get_by_role("link").first.click()
    expect(p).to_have_url(f"{s.basis}/#/meldung/{aid}")
    expect(p.locator("#seite h2")).to_have_count(1)
    expect(p.locator("#seite h2")).to_have_text("Ertrag eingegangen")
    expect(p.locator("#glockeBtn .anzahl")).to_have_text("1")
    s.ruhig()
    s.sauber()


def test_gestoerter_meldeweg_rotes_band_und_hinweis_oben(lage):
    s, app, bote, n, _ = lage
    con = mdb.oeffnen(n)
    m = app.state.meldungen
    mdb.schreibe(con, lambda c: melder.weg_anlegen(c, n.id, m.schluessel(), "ntfy", "ntfys://erfunden_thema", "Tablet", "hinweis", m.jetzt_text()))
    mdb.schreibe(con, lambda c: c.execute("UPDATE meldeweg SET gestoert_seit = ?", (m.jetzt_text(),)))
    con.close()
    p = s.oeffne("#/belege")
    expect(p.locator("#baender .meldeweg-gestoert")).to_contain_text("kommen bei einem Empfänger gerade nicht an")
    p.locator("#baender .meldeweg-gestoert a").click()
    expect(p.locator("#seite .meldungen-band")).to_contain_text("Tablet")
    expect(p.locator("#baender .meldeweg-gestoert")).to_have_count(0)
    expect(p.locator("li.meldeweg")).to_contain_text("gestört")
    s.sauber()


def test_unlesbare_serverliste_hinweis_fuer_verwalter(lage):
    s, app, bote, n, _ = lage
    datei = app.state.konfig.pfad / "meldungen-server.json"
    datei.write_bytes(b"{kaputt")
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    expect(p.locator("#seite .liste-unlesbar")).to_contain_text("meldungen-server.json")
    expect(p.locator("textarea[name=server]")).to_be_disabled()
    datei.unlink()
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.reload()
    expect(p.locator("textarea[name=server]")).to_be_enabled()
    expect(p.locator("#seite .liste-unlesbar")).to_have_count(0)
    s.sauber()


def _eigener_server(p, dienst="ntfy", server="http://nas.example.org:8080"):
    p.locator("#wegNeu").click()
    _dienst(p, dienst)
    p.locator("#formular input[name=name]").fill("Zuhause")
    if dienst == "ntfy":
        p.locator("#formular input[name=f_thema]").fill("erfundenes_thema")
    p.locator("#formular input[name=f_token]").fill(TOKEN)
    p.locator("#formular input[name=f_server]").fill(server)
    p.locator("#formular button.haupt[type=submit]").click()


def test_verwalter_erlaubt_den_eigenen_server_gleich_im_dialog(lage):
    """Der häufigste Fall: eine Person hostet allein und hat ntfy im eigenen Netz."""
    s, app, bote, n, _ = lage
    m = app.state.meldungen
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#wegNeu").click()
    for dienst, eigener in (("ntfy", 1), ("gotify", 1), ("mail", 1), ("apprise", 1), ("pushover", 0), ("telegram", 0)):
        _dienst(p, dienst)
        expect(p.locator("#formular .eigener-server")).to_have_count(eigener)
    p.locator("#formular button", has_text="Abbrechen").click()
    _eigener_server(p)
    frage = p.locator("#formular .server-erlauben")
    expect(frage).to_contain_text("nas.example.org:8080")
    expect(frage).to_contain_text("in deinem eigenen Netz")
    expect(frage.get_by_role("button", name="Server erlauben und speichern")).to_be_in_viewport()
    assert m.server_der_app() == [] and bote.aufrufe == 0                          # ohne Zustimmung passiert nichts
    expect(p.locator("#formular input[name=f_token]")).to_have_value(TOKEN)
    p.locator("#formular input[name=f_server]").fill("http://nas.example.org:9090")  # geändert: die alte Frage gilt nicht mehr
    expect(frage).to_have_count(0)
    p.locator("#formular button.haupt[type=submit]").click()
    expect(frage).to_contain_text("nas.example.org:9090")
    tls, zertifikat = frage.get_by_label("Ohne TLS erlauben"), frage.get_by_label("Zertifikat nicht prüfen")
    expect(tls).not_to_be_checked()                                                # Vorgabe: beides aus
    expect(zertifikat).not_to_be_checked()
    frage.get_by_role("button", name="Server erlauben und speichern").click()      # http:// ohne den Haken: noch nicht erlaubt
    expect(frage).to_contain_text("nur mit Verschlüsselung (TLS) erlaubt")
    assert m.server_der_app() == ["nas.example.org:9090 ntfy"] and bote.aufrufe == 0
    tls.check()
    expect(frage).to_have_count(1)                                                 # der Haken lässt die Frage stehen
    frage.get_by_role("button", name="Server erlauben und speichern").click()
    expect(p.locator("#formular")).not_to_be_visible()
    expect(p.locator("li.meldeweg")).to_contain_text("Zuhause")
    assert m.server_der_app() == ["nas.example.org:9090 ntfy ohne-tls"]            # genau dieser Port, nur für diesen Dienst
    assert bote.gesendet[0][0] == f"ntfy://nas.example.org:9090/erfundenes_thema?token={TOKEN}"
    expect(p.locator("textarea[name=server]")).to_have_value("nas.example.org:9090 ntfy ohne-tls")
    s.sauber(erlaubt=("status of 422",))


def test_verwalter_fuegt_eine_adresse_in_die_liste_ein(lage):
    s, app, bote, n, _ = lage
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    _serverliste(p)
    p.locator("textarea[name=server]").fill("http://nas.example.org:8080/thema\nhttps://ntfy.example.org")
    p.locator("section[aria-labelledby=h-server] button", has_text="Speichern").click()
    expect(p.locator("textarea[name=server]")).to_have_value("nas.example.org:8080\nntfy.example.org:443")
    s.sauber()


def test_ohne_verwalterrecht_nennt_die_meldung_den_server_zum_weitergeben(browser, tmp_path):
    with meldeserver(tmp_path, entwicklung=False) as (basis, app, bote, n):
        s = Seite(browser, basis, extra_http_headers={"X-Test-Nutzer": "zweit"})
        try:
            p = s.oeffne("#/einstellungen/benachrichtigungen")
            expect(p.locator("textarea[name=server]")).to_have_count(0)
            _eigener_server(p, "gotify")
            band = p.locator("#formular .fehlerband")
            expect(band).to_contain_text("Ein Verwalter muss ihn erst erlauben")
            expect(band).to_contain_text("nas.example.org:8080 gotify ohne-tls")
            expect(p.get_by_label("Ohne TLS erlauben")).to_have_count(0)
            expect(p.get_by_label("Zertifikat nicht prüfen")).to_have_count(0)
            expect(p.locator("#formular .server-erlauben")).to_have_count(0)
            expect(p.locator("#formular input[name=f_token]")).to_have_value(TOKEN)
            app.state.meldungen.server_erlauben("nas.example.org:8080 gotify ohne-tls")      # der Verwalter hat ihn eingetragen
            p.locator("#formular button.haupt[type=submit]").click()
            expect(p.locator("#formular")).not_to_be_visible()
            expect(p.locator("li.meldeweg")).to_contain_text("Zuhause")
            _menue(p.locator("li.meldeweg"), "Ändern")
            p.locator("#formular input[name=f_server]").fill("http://nas.example.org:9090")
            p.locator("#formular input[name=f_token]").fill(TOKEN)
            p.locator("#formular button.haupt[type=submit]").click()
            expect(band).to_contain_text("nas.example.org:9090 gotify")
            s.sauber(erlaubt=("status of 422", "status of 403"))                    # 403: die Serverliste ist nur für Verwalter
        finally:
            s.schliessen()


@pytest.mark.parametrize("breite", [1440, 390])
def test_seite_und_einstellungen_zeigen_dasselbe_auch_leer(browser, tmp_path, breite):
    with meldeserver(tmp_path) as (basis, app, bote, n):
        s = Seite(browser, basis, breite)
        inhalt = {}
        for adresse in ("#/meldungen", "#/einstellungen/benachrichtigungen"):
            p = s.oeffne(adresse)
            expect(p.locator("#seite h2").first).to_have_text("Noch kein Empfänger", use_inner_text=True)
            expect(p.locator("#meldungenInhalt")).to_contain_text("wenn eine neue Frage offen ist, ein Papier eine Grenze erreicht oder eine Sicherung scheitert.")
            expect(p.locator("#seite .knopf.haupt")).to_have_text(["Empfänger eintragen"])
            inhalt[adresse] = p.locator("#meldungenInhalt").inner_text()
            s.sauber()
        assert len(set(inhalt.values())) == 1
        s.schliessen()


def test_menue_der_zeile_mit_der_tastatur(lage):
    s, app, bote, n, _ = lage
    app.state.meldungen.regel_anlegen(n, "kurslauf_fehler")
    p = s.oeffne("#/meldungen")
    knopf = p.locator("li.regel").get_by_role("button", name=re.compile("^Mehr"))
    knopf.focus()
    p.keyboard.press("Enter")
    expect(knopf).to_have_attribute("aria-expanded", "true")
    p.keyboard.press("ArrowDown")
    expect(p.get_by_role("button", name="Ändern", exact=True)).to_be_focused()
    p.keyboard.press("ArrowUp")
    expect(p.get_by_role("button", name="Löschen", exact=True)).to_be_focused()
    p.keyboard.press("Escape")
    expect(knopf).to_be_focused()
    expect(knopf).to_have_attribute("aria-expanded", "false")
    knopf.click()
    p.locator("h1").click()                                       # ein Klick daneben schließt
    expect(p.locator(".bn-menue")).to_be_hidden()
    s.sauber()


@pytest.mark.parametrize("angefangen", [False, True])
def test_erlaubter_server_steht_auch_in_der_liste_wenn_das_speichern_danach_scheitert(lage, angefangen):
    """Sonst löschte das Speichern der alten Liste den eben erlaubten Server still. Angefangene Zeilen bleiben stehen."""
    s, app, bote, n, _ = lage
    m = app.state.meldungen
    m.setze_server(["alt.example.org:443"])
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    feld = p.locator("textarea[name=server]")
    _serverliste(p)
    if angefangen:
        feld.fill("alt.example.org:443\nneu.example.org:443")

    def dns(*a):
        raise OSError("Test")
    m.aufloesen = dns
    _eigener_server(p)
    p.locator("#formular .server-erlauben").get_by_label("Ohne TLS erlauben").check()
    p.locator("#formular .server-erlauben").get_by_label("Zertifikat nicht prüfen").check()
    p.locator("#formular .server-erlauben").get_by_role("button", name="Server erlauben und speichern").click()
    expect(p.locator("#formular .fehlerband")).to_contain_text("nicht zu finden")
    p.locator("#formular button", has_text="Abbrechen").click()
    p.locator("#formular .verwerfen").get_by_role("button", name="Verwerfen").click()     # getippte Zugangsdaten gehen nicht still verloren
    zeilen = ["alt.example.org:443", *(["neu.example.org:443"] if angefangen else []), "nas.example.org:8080 ntfy ohne-tls zertifikat-ungeprueft"]
    expect(feld).to_have_value("\n".join(zeilen))
    p.locator("section[aria-labelledby=h-server] button", has_text="Speichern").click()
    expect(p.locator("#toast, .toast").first).to_contain_text("Gespeichert")
    assert m.server_der_app() == zeilen
    s.sauber(erlaubt=("status of 422",))

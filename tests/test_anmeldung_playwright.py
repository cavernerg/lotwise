"""Browser-Durchlauf gegen den echten Server in einem frischen Ordner: Einrichten → Abmelden → Anmelden → SSO verknüpfen →
Abmelden → Anmelden über SSO (Testanbieter). Fotos der Seiten in 1440 und 390 px, hell und dunkel; 0 Konsolenfehler.
Fotos: Ordner aus LOTWISE_FOTOS, sonst im Temp-Ordner des Tests. Braucht installiertes Chrome oder Edge."""
import os
from pathlib import Path

import pytest

import muster_server as ms
from lotwise import konten
from tests import chrome
from tests.oberflaeche.conftest import konsolenfehler
from tests.oidc_anbieter import Anbieter

PW = "erika-passwort-1"
FOTOS = os.environ.get("LOTWISE_FOTOS")   # vor dem Leeren der LOTWISE_-Umgebung im Test gelesen
GROESSEN = {"1440": (1440, 900), "390": (390, 844)}


@pytest.fixture
def browser():
    sp = pytest.importorskip("playwright.sync_api")
    with sp.sync_playwright() as p:
        for kanal in ("chrome", "msedge", None):
            try:
                b = chrome.starten(p, **({"channel": kanal} if kanal else {}))
                break
            except Exception:
                continue
        else:
            pytest.skip("kein Chromium-Browser installiert")
        yield b
        b.close()


@pytest.fixture
def server(tmp_path, monkeypatch, browser):
    from lotwise.__main__ import server as bauen
    from lotwise.web.app import Konfiguration
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))
    for name in [n for n in os.environ if n.startswith("LOTWISE_")]:
        monkeypatch.delenv(name)
    port = ms.freier_port()
    basis = f"http://127.0.0.1:{port}"
    daten = tmp_path / "daten"
    daten.mkdir()
    with Anbieter(tmp_path) as anbieter:
        for n, w in anbieter.umgebung(basis).items():
            monkeypatch.setenv(n, w)
        env = {"LOTWISE_PFAD": str(daten), "LOTWISE_BASIS_URL": basis, "LOTWISE_HOST": "127.0.0.1", "LOTWISE_PORT": str(port),
               "LOTWISE_VERSION": "test"}
        s = bauen(Konfiguration.aus_umgebung(env))
        with ms.im_faden(s):
            yield basis, s.config.app, anbieter


def _seite(browser, basis, anbieter, farbe="light", groesse="1440"):
    kontext = browser.new_context(viewport=dict(zip(("width", "height"), GROESSEN[groesse])), color_scheme=farbe, locale=chrome.SPRACHE,
                                  ignore_https_errors=True)   # nur für den Testanbieter; der Server prüft dessen Zertifikat selbst
    seite = kontext.new_page()
    seite.fehler, seite.fremd = [], []
    eigen = lambda: "/anmeldung/" in seite.url     # Fehler der Hauptoberfläche zählen hier nicht
    seite.on("console", lambda m: m.type == "error" and eigen() and seite.fehler.append(konsolenfehler(m, basis)))
    seite.on("pageerror", lambda e: eigen() and seite.fehler.append(str(e)))
    seite.on("request", lambda r: r.url.startswith((basis, anbieter.url)) or seite.fremd.append(r.url))
    return seite


def _foto(seite, name):
    ordner = Path(FOTOS or seite.foto_ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    seite.screenshot(path=str(ordner / f"{name}.png"), full_page=True)


def konto(seite, basis):
    """Über die Cookies des Browsers, unabhängig vom Skript der Hauptoberfläche."""
    r = seite.context.request.get(basis + "/api/konto")
    assert r.status == 200, r.status
    return r.json()


def test_durchlauf(server, browser, tmp_path):
    basis, app, anbieter = server
    s = _seite(browser, basis, anbieter)
    s.foto_ordner = tmp_path / "fotos"
    s.goto(basis + "/")
    s.wait_for_url(basis + "/anmeldung/einrichten.html")
    s.wait_for_selector("form#einrichten")
    for farbe, wort in (("light", "hell"), ("dark", "dunkel")):
        for groesse in GROESSEN:
            f = _seite(browser, basis, anbieter, farbe, groesse)
            f.foto_ordner = tmp_path / "fotos"
            f.goto(basis + "/anmeldung/einrichten.html")
            f.wait_for_selector("form#einrichten")
            _foto(f, f"einrichten-{groesse}-{wort}")
            assert not f.fehler and not f.fremd
            f.context.close()
    s.fill("input[name=code]", "FALS-CHER-CODE-0000")
    s.fill("input[name=name]", "Erika")
    s.fill("input[name=passwort]", PW)
    s.fill("input[name=wiederholt]", PW)
    s.click("button[type=submit]")
    s.wait_for_selector("#fehlt-code")
    assert s.text_content("#fehlt-code") == "Der Code stimmt nicht."      # am Feld, der Fokus steht dort
    assert s.evaluate("document.activeElement.name") == "code"
    _foto(s, "einrichten-fehler-1440-hell")
    assert [x for x in s.fehler if "status of 401" not in x] == []   # die gewollt falsche Eingabe meldet der Browser selbst
    s.fehler.clear()
    s.fill("input[name=code]", app.state.konten.code)
    s.click("button[type=submit]")
    s.wait_for_url(basis + "/")
    assert konto(s, basis)["konto"]["verwalter"] is True

    assert s.context.request.post(basis + "/api/anmeldung/abmelden", headers={"Origin": basis}).status == 200
    s.goto(basis + "/")
    s.wait_for_url(basis + "/anmeldung/")
    s.wait_for_selector("form#lokal:not([hidden])")
    s.fill("input[name=name]", "erika")
    s.fill("input[name=passwort]", "falsch-falsch-falsch")
    s.click("button[type=submit]")
    s.wait_for_selector("#meldung:not([hidden])")
    _foto(s, "anmelden-fehler-1440-hell")
    assert [x for x in s.fehler if "status of 401" not in x] == []
    s.fehler.clear()
    s.fill("input[name=passwort]", PW)
    s.click("button[type=submit]")
    s.wait_for_url(basis + "/")

    weiter = s.context.request.post(basis + "/api/anmeldung/oidc/start", headers={"Origin": basis},
                                    data={"verknuepfen": True, "passwort": PW, "ziel": "/#konto"}).json()["weiter"]
    s.goto(weiter)
    s.wait_for_url(basis + "/#konto")
    assert konto(s, basis)["konto"]["sso"] is True
    s.context.request.post(basis + "/api/anmeldung/abmelden", headers={"Origin": basis})

    s.goto(basis + "/anmeldung/?ziel=/%23papiere")
    s.wait_for_selector("#sso-block:not([hidden])")
    assert s.text_content("#sso") == "Mit Test-SSO anmelden"
    s.click("#sso")
    s.wait_for_url(basis + "/#papiere")
    assert konto(s, basis)["konto"]["name"] == "Erika"
    assert not s.fremd

    for farbe, wort in (("light", "hell"), ("dark", "dunkel")):
        for groesse in GROESSEN:
            for pfad, name in (("/anmeldung/", "anmelden"), ("/anmeldung/?fehler=kein_konto", "anmelden-sso-fehler")):
                f = _seite(browser, basis, anbieter, farbe, groesse)
                f.foto_ordner = s.foto_ordner
                f.goto(basis + pfad)
                f.wait_for_selector("form#lokal:not([hidden])")
                _foto(f, f"{name}-{groesse}-{wort}")
                assert not f.fehler and not f.fremd
                f.context.close()
    assert not s.fehler, s.fehler


def test_gestoerter_server_auf_der_anmeldeseite(server, browser):
    """Speicher voll: die Seite sagt das und behauptet nicht, die Anmeldung mit Passwort sei abgeschaltet."""
    basis, app, _ = server
    app.state.konten.anlegen("Erika", PW, verwalter=True)
    p = browser.new_page()
    p.route("**/api/anmeldung/zustand", lambda r: r.fulfill(status=503, content_type="application/json",
            body='{"fehler": {"code": "intern", "text": "Datenbank gerade nicht verfügbar."}}'))
    p.goto(basis + "/anmeldung/")
    p.locator("#meldung", has_text="Datenbank gerade nicht verfügbar. Bitte versuch es gleich noch einmal.").wait_for()
    assert p.url == basis + "/anmeldung/"
    p.close()

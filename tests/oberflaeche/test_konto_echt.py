"""Mein Konto und Konten gegen den echten Server (api_formate.md 15) mit SSO über den Testanbieter (tests/oidc_anbieter.py):
Passwort ändern (zu leicht → Feld), SSO verbinden mit Passwort, Hinweis nach der Verknüpfung bestätigen, Verknüpfung lösen,
Konto ohne Passwort mit Einladung, Fehlergründe verständlich."""
import os
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import konten
from tests.oberflaeche.conftest import Seite
from tests.oidc_anbieter import Anbieter

PW, PW2 = "erika-passwort-1", "erika-neues-passwort-7"


@pytest.fixture
def echter_server(tmp_path, monkeypatch):
    from lotwise.__main__ import server as bauen
    from lotwise.web.app import Konfiguration
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))
    for name in [n for n in os.environ if n.startswith("LOTWISE_") and n != "LOTWISE_FOTOS"]:
        monkeypatch.delenv(name)
    port = ms.freier_port()
    basis = f"http://127.0.0.1:{port}"
    (tmp_path / "daten").mkdir()
    with Anbieter(tmp_path) as anbieter:
        for n, w in anbieter.umgebung(basis).items():
            monkeypatch.setenv(n, w)
        s = bauen(Konfiguration.aus_umgebung({"LOTWISE_PFAD": str(tmp_path / "daten"), "LOTWISE_BASIS_URL": basis, "LOTWISE_HOST": "127.0.0.1",
                                              "LOTWISE_PORT": str(port), "LOTWISE_VERSION": "test"}))
        with ms.im_faden(s):
            yield basis, s.config.app, anbieter




def test_mein_konto_sso_hinweis_und_konten(echter_server, browser):
    basis, app, anbieter = echter_server
    s = Seite(browser, basis, 1440, ersatz=False, auch=(anbieter.url,), ignore_https_errors=True)   # nur der Testanbieter; der Server prüft dessen Zertifikat selbst
    r = s.ctx.request.post(basis + "/api/anmeldung/einrichten", headers={"Origin": basis}, data={"code": app.state.konten.code, "name": "Erika", "passwort": PW})
    assert r.status == 200, r.text()
    p = s.oeffne("#/konto")
    p.locator("text=Angemeldete Geräte").wait_for()
    # Passwort ändern: zu leicht → Feld neu, Eingaben bleiben
    gebremst = []                                                     # 429 mit Retry-After: die Seite wartet und wiederholt einmal selbst
    def bremse(route):
        if not gebremst:
            gebremst.append(1)
            return route.fulfill(status=429, headers={"Retry-After": "1"}, content_type="application/json", body='{"fehler": {"code": "bremse", "text": "x"}}')
        route.continue_()
    p.route(re.compile(r".*/api/konto/passwort$"), bremse)
    p.locator("button", has_text="Passwort ändern").click()
    p.fill("#formular input[name=alt]", PW)
    p.fill("#formular input[name=neu]", "aaaaaaaaaaaa")
    p.fill("#formular input[name=wdh]", "aaaaaaaaaaaa")
    p.locator("#formular button[type=submit]").click()
    p.locator("#formular #fehlt-neu", has_text="Zu leicht zu erraten").wait_for()
    p.fill("#formular input[name=neu]", PW2)
    p.fill("#formular input[name=wdh]", PW2)
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="Passwort geändert").wait_for()
    assert gebremst == [1]
    p.unroute(re.compile(r".*/api/konto/passwort$"))
    # SSO verbinden: Passwort nötig; der Anbieter leitet zurück auf Mein Konto
    p.locator("button", has_text="Mit Test-SSO verknüpfen").click()
    p.fill("#formular input[name=passwort]", "falsch-falsch-falsch")
    p.locator("#formular button[type=submit]").click()
    p.locator("#formular #fehlt-passwort", has_text="Passwort stimmt nicht").wait_for()
    expect(p.locator("#baender .fehlerband")).to_have_count(0)          # falsches Passwort ist keine abgelaufene Anmeldung
    p.fill("#formular input[name=passwort]", PW2)
    with p.expect_navigation(url=re.compile(r"#/konto"), timeout=60000):   # über den Anbieter und zurück (vorher stand schon #/konto da)
        p.locator("#formular button[type=submit]").click()
    p.locator(".konto-hinweis", has_text="SSO").first.wait_for(timeout=60000)      # Hinweis nach der Verknüpfung, deutlich
    s.foto("konto-hinweis", ganz=False)
    p.locator(".konto-hinweis button", has_text="Gelesen").first.click()
    p.locator("#toast", has_text="Hinweis bestätigt").wait_for()
    s.oeffne("#/konto")
    expect(p.locator(".konto-hinweis")).to_have_count(0)
    p.locator("button", has_text="Verknüpfung lösen").wait_for()
    spur = p.locator("section", has=p.locator("#h-verlauf"))
    for t in ("SSO verknüpft", "Passwort geändert", "durch dich"):
        expect(spur).to_contain_text(t)
    s.foto("mein-konto")
    # Lösen mit Passwort
    p.locator("button", has_text="Verknüpfung lösen").click()
    p.fill("#formular input[name=passwort]", PW2)
    p.locator("#formular button[type=submit]").click()
    p.locator("button", has_text="Mit Test-SSO verknüpfen").wait_for()
    # Konten: ohne Passwort anlegen → Einladung; eigenes Konto mit Passwort → keine Einladung; sich selbst sperren → verständlich
    s.oeffne("#/konten")
    p.locator("button", has_text="Nutzer anlegen").click()
    p.fill("#formular input[name=name]", "Lena")
    p.fill("#formular input[name=neu]", "bbbbbbbbbbbb")
    p.locator("#formular button[type=submit]").click()
    p.locator("#formular #fehlt-neu", has_text="Zu leicht zu erraten").wait_for()
    p.fill("#formular input[name=neu]", "")
    p.locator("#formular button[type=submit]").click()
    lena = p.locator("table.t tbody tr", has_text="Lena")
    lena.get_by_role("button", name="Verwalten: Lena").click()
    lena.get_by_role("button", name="Einladung").wait_for()       # Konto ohne Passwort und ohne SSO: Einladung möglich
    expect(p.locator("table.t tbody tr", has_text="Erika").locator("button", has_text="Einladung")).to_have_count(0)
    erika = p.locator("table.t tbody tr", has_text="Erika")
    erika.get_by_role("button", name="Verwalten: Erika").click()
    erika.get_by_role("button", name="Sperren").click()
    p.locator("#formular button[type=submit]").click()
    p.locator("#formular .fehlerband", has_text="eigenen Konto").wait_for()          # der Grund steht im Fenster, nicht unten
    p.locator("#formular button", has_text="Abbrechen").click()
    erika.get_by_role("button", name="Verwalten: Erika").click()
    erika.get_by_role("button", name="Passwort zurücksetzen").click()
    p.fill("#formular input[name=neu]", "erika-drittes-passwort")
    p.locator("#formular button[type=submit]").click()
    p.locator("#formular .fehlerband", has_text="unter „Mein Konto“").wait_for()
    p.keyboard.press("Escape")
    s.foto("konten")
    s.sauber(erlaubt=("401", "409", "422", "429"))
    s.schliessen()


def test_frische_anmeldung_fuehrt_zur_neuen_anmeldung(echter_server, browser):
    """Konto ohne Passwort, lange nach der Anmeldung: der Server antwortet 409 frische_anmeldung (hier nachgestellt, weil
    sich die zehn Minuten im Test nicht abwarten lassen); die Seite erklärt es und führt zur Anmeldung mit Rückweg."""
    basis, app, anbieter = echter_server
    s = Seite(browser, basis, 390, ersatz=False, auch=(anbieter.url,), ignore_https_errors=True)
    s.ctx.request.post(basis + "/api/anmeldung/einrichten", headers={"Origin": basis}, data={"code": app.state.konten.code, "name": "Erika", "passwort": PW})
    p = s.oeffne("#/konto")
    p.route(re.compile(r".*/api/anmeldung/oidc/start$"), lambda r: r.fulfill(status=409, content_type="application/json",
            body='{"fehler": {"code": "konflikt", "grund": "frische_anmeldung", "text": "x"}}'))
    p.locator("button", has_text="Mit Test-SSO verknüpfen").click()
    p.fill("#formular input[name=passwort]", PW)
    p.locator("#formular button[type=submit]").click()
    p.locator("#formular .fehlerband", has_text="kurz nach der Anmeldung").wait_for()
    link = p.locator("#formular a", has_text="Neu anmelden")
    expect(link).to_have_attribute("href", "/anmeldung/?neu=1&ziel=" + "%2F%23%2Fkonto")
    s.foto("konto-frische-anmeldung", ganz=False)
    s.sauber(erlaubt=("409",))
    s.schliessen()


def test_erstes_passwort_verlangt_neue_sso_anmeldung(echter_server, browser):
    """Konto ohne Passwort mit alter Sitzung: Ablehnung, „Neu anmelden“ führt trotz bestehender Anmeldung zur Anmeldeseite,
    danach über den Anbieter zurück; dann geht es, und der Hinweis erscheint."""
    basis, app, anbieter = echter_server
    k = app.state.konten
    k.anlegen("Erika", PW, verwalter=True)
    i = k.anlegen("Lena", None)
    k.sso_verknuepfen(i, anbieter.url, anbieter.nutzer["sub"], hinweis=False)
    s = Seite(browser, basis, 1440, ersatz=False, auch=(anbieter.url,), ignore_https_errors=True)
    s.ctx.add_cookies([{"name": "lotwise", "value": k.sitzung_anlegen(i, "sso"), "url": basis}])
    with k.transaktion() as con:
        con.execute("UPDATE sitzung SET angelegt = angelegt - ?", (konten.FRISCH + 60,))
    p = s.oeffne("#/konto")

    def festlegen():
        p.locator("button", has_text="Passwort festlegen").click()
        p.fill("#formular input[name=neu]", PW2)
        p.fill("#formular input[name=wdh]", PW2)
        p.locator("#formular button[type=submit]").click()
    festlegen()
    p.locator("#formular .fehlerband", has_text="kurz nach der Anmeldung").wait_for()
    p.locator("#formular a", has_text="Neu anmelden").click()
    p.locator("#sso").click()
    p.wait_for_url(re.compile(r"#/konto"), timeout=60000)
    festlegen()
    p.locator("#toast", has_text="Passwort geändert").wait_for()
    p.locator(".konto-hinweis", has_text="zum ersten Mal ein Passwort").wait_for()
    s.sauber(erlaubt=("409",))
    s.schliessen()

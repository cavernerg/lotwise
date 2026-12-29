"""Anmelden und Einrichten sehen aus wie die App, ohne deren Stildatei zu laden: dieselben Farbwerte, links der Streifen mit der
Wortmarke, rechts auf getöntem Grund das Formular in einer Kachel; am Handy die Wortmarke darüber. Alles erfunden."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite, unterwegs
from tests.oberflaeche.test_konto_echt import PW, echter_server  # noqa: F401

OBERFLAECHE = Path(__file__).parents[2] / "oberflaeche"


def _werte(text):
    """Farb- und Schriftnamen je Darstellung (hell, dunkel gewählt, dunkel vom Gerät)."""
    dunkel, geraet = text.index(':root[data-theme="dark"]'), text.index("@media (prefers-color-scheme:dark)")
    return [dict(re.findall(r"--([a-z0-9-]+):([^;]+);", teil)) for teil in (text[:dunkel], text[dunkel:geraet], text[geraet:geraet + 900])]


def test_farben_und_schriften_sind_die_der_app():
    app, hier = (_werte((OBERFLAECHE / f).read_text(encoding="utf-8")) for f in ("app.css", "anmeldung/anmeldung.css"))
    for a, h in zip(app, hier):
        assert len(h) >= 8 and {"grund", "fein"} <= set(h)
        assert {k: v for k, v in h.items() if a.get(k) != v} == {}
    a, h = (dict(re.findall(r"--([a-z0-9-]+):([^;}]+)", (OBERFLAECHE / f).read_text(encoding="utf-8").split("@media print{")[1].split("}")[0]))
            for f in ("app.css", "anmeldung/anmeldung.css"))
    assert h["grund"] == "#ffffff" and {k: v for k, v in h.items() if a.get(k) != v} == {}


@pytest.mark.parametrize("schema", ["light", "dark"])
@pytest.mark.parametrize("breite, innen", [(1440, 24), (390, 16), (320, 12)])
def test_formular_liegt_in_der_kachel_der_app(echter_server, browser, breite, innen, schema):  # noqa: F811
    """Grund, Fläche, Rand, Radius und Innenabstand wie kachel() in der App; beide Seiten."""
    basis, app, _ = echter_server
    css = (OBERFLAECHE / "app.css").read_text(encoding="utf-8")
    kachel = css.split("\n.kachel{")[1].split("}")[0]
    radius = re.search(r"border-radius:(\d+px)", kachel)[1]
    farben = _werte(css)[0 if schema == "light" else 1]
    rgb = lambda n: "rgb({}, {}, {})".format(*(int(farben[n][i:i + 2], 16) for i in (1, 3, 5)))
    s = Seite(browser, basis, breite, schema, ersatz=False)
    p = s.page
    try:
        for seite in ("einrichten.html", ""):
            if not seite:
                app.state.konten.anlegen("Erika", PW, verwalter=True)
            p.goto(basis + "/anmeldung/" + seite)
            expect(p.locator("form:visible")).to_be_visible()
            ist = p.locator(".tafel").evaluate("""n => { const s = getComputedStyle(n), r = n.getBoundingClientRect();
                return [getComputedStyle(document.body).backgroundColor, s.backgroundColor, s.borderTopColor, s.borderTopWidth, s.borderTopLeftRadius, s.paddingLeft,
                        r.left, document.documentElement.clientWidth - r.right] }""")
            assert ist[:6] == [rgb("grund"), rgb("blatt"), rgb("fein"), "1px", radius, f"{innen}px"]
            assert (ist[6] == 232 and ist[7] > 36) if breite > 760 else ist[6:] == [16, 16]
            s.sauber()
    finally:
        s.schliessen()


@pytest.mark.parametrize("schema", ["light", "dark"])
@pytest.mark.parametrize("breite", [1440, 390])
def test_aufbau_und_fehler(echter_server, browser, breite, schema):  # noqa: F811
    basis, app, _ = echter_server
    s = Seite(browser, basis, breite, schema, ersatz=False)
    p = s.page
    try:
        p.goto(basis + "/anmeldung/einrichten.html")
        expect(p.locator("h1")).to_have_text("Lotwise einrichten")
        s.sauber()
        app.state.konten.anlegen("Erika", PW, verwalter=True)
        p.goto(basis + "/anmeldung/")
        form = p.locator("#lokal")
        expect(form).to_be_visible()
        marke, f = p.locator(".marke-feld").bounding_box(), form.bounding_box()
        if breite > 760:
            assert round(marke["width"]) == 196 and marke["height"] >= 899
            assert round(f["width"]) == 360 and f["x"] < 260                                    # linksbündig neben dem Streifen
        else:
            assert marke["width"] == breite and marke["y"] + marke["height"] <= f["y"]
            assert all(h >= 44 for h in p.locator("input:visible, button:visible").evaluate_all("l => l.map(n => n.getBoundingClientRect().height)"))
        expect(p.locator("#sso")).to_be_visible()
        assert "haupt" not in p.locator("#sso").get_attribute("class")
        form.locator("[name=name]").fill("Erika")
        form.locator("[name=passwort]").fill("ganz-falsches-wort")
        p.keyboard.press("Enter")
        m = p.locator("#meldung")
        expect(m).to_be_visible()
        expect(m).to_have_attribute("role", "alert")
        rot = {"light": _werte((OBERFLAECHE / "app.css").read_text(encoding="utf-8"))[0]["rot"], "dark": _werte((OBERFLAECHE / "app.css").read_text(encoding="utf-8"))[1]["rot"]}[schema]
        assert m.evaluate("n => getComputedStyle(n).color") == "rgb({}, {}, {})".format(*(int(rot[i:i + 2], 16) for i in (1, 3, 5)))
        expect(form.locator("[name=passwort]")).to_be_focused()
        s.sauber(erlaubt=("401",))
    finally:
        s.schliessen()


def _satz(form, feld):
    """Der Satz unter einem Feld; das Feld verweist darauf."""
    s = form.locator(f"#fehlt-{feld}")
    expect(s).to_be_visible()
    f = form.locator(f"[name={feld}]")
    expect(f).to_have_attribute("aria-invalid", "true")
    assert f"fehlt-{feld}" in f.get_attribute("aria-describedby").split()
    return s


def test_was_fehlt_steht_am_feld(echter_server, browser):  # noqa: F811
    """Wie in den Eingabefenstern der App: ein Satz am Feld, der Fokus im ersten falschen, der Knopf bleibt fokussierbar."""
    basis, app, _ = echter_server
    s = Seite(browser, basis, 390, "light", ersatz=False)
    p = s.page
    try:
        p.goto(basis + "/anmeldung/einrichten.html")
        form = p.locator("#einrichten")
        expect(form.locator("[name=code]")).to_be_focused()             # das Formular steht schon im HTML; bedienbar ist es erst mit dem Skript
        form.get_by_role("button").click()
        for feld in ("code", "name", "passwort", "wiederholt"):
            _satz(form, feld)
        expect(form.locator("[name=code]")).to_be_focused()
        for feld, wert in {"code": "AAAA-AAAA-AAAA-AAAA", "name": "Erika", "passwort": PW, "wiederholt": PW + "x"}.items():
            form.locator(f"[name={feld}]").fill(wert)
            expect(form.locator(f"#fehlt-{feld}")).to_have_count(0)
        p.keyboard.press("Enter")
        expect(_satz(form, "wiederholt")).to_have_text("Die beiden Passwörter sind verschieden.")
        expect(form.locator("[name=wiederholt]")).to_be_focused()
        form.locator("[name=wiederholt]").fill(PW)
        p.keyboard.press("Enter")                                          # der Server lehnt den Code ab
        expect(_satz(form, "code")).to_have_text("Der Code stimmt nicht.")
        expect(form.locator("[name=code]")).to_be_focused()
        app.state.konten.anlegen("Erika", PW, verwalter=True)
        p.goto(basis + "/anmeldung/")
        form = p.locator("#lokal")
        form.locator("[name=name]").fill("Erika")
        form.get_by_role("button").click()
        _satz(form, "passwort")
        expect(form.locator("#fehlt-name")).to_have_count(0)
        expect(form.locator("[name=passwort]")).to_be_focused()
        form.locator("[name=passwort]").fill(PW)
        halt = []
        p.route("**/api/anmeldung/lokal", halt.append)
        k = form.get_by_role("button")
        k.click()
        expect(k).to_have_text("Wird angemeldet …")
        expect(k).to_be_focused()
        assert k.is_enabled() is False and k.get_attribute("disabled") is None      # nur aria-disabled
        k.click(force=True)
        unterwegs(p, halt)
        p.wait_for_timeout(100)                                                    # käme eine zweite, wäre sie jetzt da
        assert len(halt) == 1
        halt[0].continue_()
        p.wait_for_url(basis + "/")
        s.sauber(erlaubt=("401",))
    finally:
        s.schliessen()


VERALTET = "Firmen" + "konto"


def test_die_anmeldung_ueber_einen_dienst_heisst_ueberall_sso():
    wurzel = OBERFLAECHE.parent
    dateien = [p for o in ("oberflaeche", "docs", "lotwise") for p in (wurzel / o).rglob("*") if p.suffix in (".js", ".html", ".md", ".py", ".css")]
    assert [str(p) for p in [*dateien, wurzel / "README.md", wurzel / "CHANGELOG.md"] if VERALTET.lower() in p.read_text(encoding="utf-8").lower()] == []


@pytest.mark.parametrize("breite", [1440, 320])
@pytest.mark.parametrize("name, frage, wo", [("SSO", "", "#sso"), ("Authelia", "?fehler=state", "#meldung .wort"), ("Authelia", "?einladung=abc", "#einladung-text .wort"), ("Authelia", "", None)])
def test_sso_ist_auf_der_anmeldeseite_einmal_erklaert(echter_server, browser, breite, name, frage, wo):  # noqa: F811
    basis, _, _ = echter_server
    s = Seite(browser, basis, breite, "light", ersatz=False)
    try:
        p = s.page
        p.route("**/api/anmeldung/zustand", lambda r: r.fulfill(json={"einrichtung": False, "angemeldet": False, "lokal": True, "sso": {"name": name}, "https": True}))
        p.goto(basis + "/anmeldung/" + frage)
        expect(p.locator("#sso")).to_have_text(f"Mit {name} {'verbinden' if 'einladung' in frage else 'anmelden'}")
        blase = p.locator(".blase")
        if wo is None:
            expect(blase).to_have_count(0)
            return
        expect(blase).to_be_hidden()
        p.locator(wo).focus()
        expect(blase).to_contain_text("SSO (Single Sign-on): die Anmeldung über einen gemeinsamen Anmeldedienst")
        k = blase.bounding_box()
        assert k["x"] >= 0 and k["x"] + k["width"] <= breite
        p.keyboard.press("Escape")
        expect(blase).to_be_hidden()
        p.locator(wo).hover()
        expect(blase).to_be_visible()
        assert p.evaluate("document.documentElement.scrollWidth") <= breite
    finally:
        s.schliessen()


@pytest.mark.parametrize("adresse", ["#/konto", "#/konten"])
def test_sso_ist_in_der_app_erklaert_wo_es_zuerst_steht(seite_konto, adresse):
    s = seite_konto()
    s.ersatz.konto["sso"] = True
    s.oeffne(adresse)
    wort = s.page.locator("#seite .begriff", has_text=re.compile("^SSO$")).first
    wort.hover()
    expect(s.page.locator(".erkl-blase")).to_contain_text("SSO (Single Sign-on): die Anmeldung über einen gemeinsamen Anmeldedienst")
    s.sauber()

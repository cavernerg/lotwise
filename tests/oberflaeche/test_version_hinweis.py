"""Hinweis auf eine neuere Version: leise Zeile über Sonne und Mond, am Handy unter „Mehr“; Kachel unter „Über Lotwise“, Ausblenden je Version
und Gerät, Schalter des Verwalters."""
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise.betrieb import version
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.ersatz import am_server

BREITEN = pytest.mark.parametrize("breite", [1440, 390])
TEXT = "Version {} verfügbar".format("0.3.0")


@pytest.fixture
def lage(browser, tmp_path):
    """lage(neu, breite, schema, verwalter, **env) → Seite; s.neu(v) setzt, was der letzte Abruf ergab."""
    offen, laeuft = [], []

    def oeffnen(neu="0.3.0", breite=1440, schema="light", verwalter=True, **mehr):
        env = {**ms.umgebung(tmp_path, muster=True, entwicklung=verwalter), "LOTWISE_VERSION": "0.2.1", **mehr}
        apps = []
        lauf = ms.laufender_server(env, lambda app: (apps.append(app), am_server(app))[1])
        basis = lauf.__enter__()
        laeuft.append(lauf)
        s = Seite(browser, basis, breite, schema, **({} if verwalter else {"extra_http_headers": {"X-Test-Nutzer": "zweit"}}))
        offen.append(s)
        s.neu = lambda v: version._merken(apps[0].state.konten, neueste=v, geprueft="1766000000.0")
        if neu:
            s.neu(neu)
        return s
    yield oeffnen
    for s in offen:
        s.schliessen()
    for x in laeuft:
        x.__exit__(None, None, None)


def _zeile(s):
    return s.page.locator("#versionMehr" if s.breite < 500 else "#versionLink")


def _start(s):
    return s.oeffne("#/mehr" if s.breite < 500 else "#/uebersicht")


@BREITEN
@pytest.mark.parametrize("schema", ["light", "dark"])
@pytest.mark.parametrize("verwalter", [True, False])
def test_hinweis_fuehrt_zur_kachel(lage, breite, schema, verwalter):
    s = lage(breite=breite, schema=schema, verwalter=verwalter)
    p, zeile = _start(s), _zeile(s)
    expect(zeile).to_be_visible()
    assert zeile.inner_text().replace("›", "").strip() == TEXT
    kasten = zeile.bounding_box()
    if breite < 500:
        assert kasten["height"] >= 44
    else:                                                          # über Sonne und Mond, in einer Zeile der Leiste
        assert kasten["y"] + kasten["height"] <= p.locator("#hellDunkel").bounding_box()["y"] + 0.5 and 24 <= kasten["height"] < 40
    assert p.locator("#baender").inner_text() == "" or "0.3.0" not in p.locator("#baender").inner_text()
    zeile.click()
    expect(p).to_have_url(re.compile(r"#/einstellungen/ueber"))
    expect(p.locator("#h-version")).to_be_focused()
    kachel = p.locator("section[aria-labelledby=h-version]")
    expect(kachel.locator("dd")).to_have_text(["0.2.1", "0.3.0"])
    neuerungen = kachel.get_by_role("link", name="Neuerungen ansehen")
    assert [neuerungen.get_attribute(x) for x in ("href", "target", "rel")] == ["https://github.com/cavernerg/lotwise/releases", "_blank", "noopener noreferrer"]
    if verwalter:
        expect(kachel.locator("code")).to_have_text("docker compose pull\ndocker compose up -d")
        assert kachel.get_by_role("link", name="Anleitung zum Aktualisieren").get_attribute("href").startswith("https://github.com/cavernerg/lotwise/blob/main/README.de.md#")
        expect(kachel.locator("[name=versionspruefung]")).to_be_checked()
    else:
        expect(kachel).to_contain_text("wer Lotwise für dich betreibt")
        assert kachel.locator("code, input").count() == 0
    assert p.locator("#seite").inner_text().count("0.2.1") == 1
    s.sauber()


@BREITEN
def test_ohne_neuere_version_kein_hinweis(lage, breite):
    s = lage("0.2.1", breite)
    p = _start(s)
    expect(p.locator("#seite h1")).to_be_visible()
    assert _zeile(s).count() == 0 or not _zeile(s).is_visible()
    p = s.oeffne("#/einstellungen/ueber")
    expect(p.locator("#seite")).to_contain_text("Version 0.2.1")
    expect(p.locator("[name=versionspruefung]")).to_be_checked()
    assert p.locator("#seite dd", has_text="0.2.1").count() == 0
    s.sauber()


@BREITEN
def test_ausblenden_gilt_fuer_diese_version_und_dieses_geraet(lage, breite):
    s = lage(breite=breite)
    p = s.oeffne("#/einstellungen/h-version")
    knopf = p.get_by_role("button", name="Für diese Version nicht mehr anzeigen")
    knopf.focus()
    p.keyboard.press("Enter")
    expect(knopf).to_have_count(0)
    expect(p.locator("#h-version")).to_be_focused()
    expect(p.locator("#versionLink")).to_be_hidden()
    expect(p.locator("#toast")).to_contain_text("0.3.0")
    p.locator("#toast").get_by_role("button", name="Rückgängig").click()
    expect(knopf).to_be_visible()
    knopf.click()
    expect(knopf).to_have_count(0)
    _start(s)
    expect(_zeile(s)).to_have_count(0) if breite < 500 else expect(_zeile(s)).to_be_hidden()
    p = s.oeffne("#/einstellungen/ueber")                        # die Kachel nennt sie weiter
    expect(p.locator("#seite dd", has_text="0.3.0")).to_be_visible()
    s.neu("0.10.0")
    _start(s)
    expect(_zeile(s)).to_contain_text("0.10.0 verfügbar")
    s.sauber()


@BREITEN
def test_schalter_des_verwalters(lage, breite):
    s = lage(breite=breite)
    p = s.oeffne("#/einstellungen/ueber")
    haken = p.locator("[name=versionspruefung]")
    expect(p.locator("#versionHinaus")).to_contain_text("ghcr.io")
    haken.click()
    expect(p.locator("#toast")).to_contain_text("nicht mehr")
    expect(haken).not_to_be_checked()
    expect(p.locator("#seite dd", has_text="0.3.0")).to_have_count(0)
    expect(p.locator("#versionLink")).to_be_hidden()
    p = s.oeffne("#/einstellungen/ueber")
    expect(haken).not_to_be_checked()
    haken.click()
    expect(p.locator("#seite dd", has_text="0.3.0")).to_be_visible()
    expect(haken).to_be_checked()
    s.sauber()


def test_misslungenes_umschalten_springt_zurueck(lage):
    s = lage()
    p = s.oeffne("#/einstellungen/ueber")
    p.route("**/api/versionspruefung", lambda r: r.fulfill(status=500, content_type="application/json", body='{"fehler": {"code": "intern", "text": "x"}}'))
    p.locator("[name=versionspruefung]").click()
    expect(p.locator("#seite .am-knopf")).to_be_visible()
    expect(p.locator("[name=versionspruefung]")).to_be_checked()


def test_variable_sperrt_den_schalter(lage):
    s = lage(LOTWISE_VERSIONSPRUEFUNG="aus")
    p = s.oeffne("#/einstellungen/ueber")
    haken = p.locator("[name=versionspruefung]")
    expect(haken).to_be_disabled()
    expect(haken).not_to_be_checked()
    expect(p.locator("#versionHinaus")).to_have_text("Mit LOTWISE_VERSIONSPRUEFUNG=aus auf dem Server abgeschaltet.")
    expect(p.locator("#versionLink")).to_be_hidden()
    s.sauber()


def test_nur_lesen_sperrt_den_schalter_nicht_das_ausblenden(lage):
    s = lage()
    p = s.oeffne("#/einstellungen/ueber")
    gesendet = []
    p.on("request", lambda r: gesendet.append(r.url) if r.method == "PUT" else None)
    p.route("**/api/**", lambda r: r.abort())
    p.evaluate("dispatchEvent(new Event('lotwise:neu'))")
    p.locator("body.nur-lesen").wait_for(state="attached")
    expect(p.locator("[name=versionspruefung]")).to_have_attribute("aria-disabled", "true")
    p.locator("[name=versionspruefung]").focus()
    p.keyboard.press("Space")
    expect(p.locator("[name=versionspruefung]")).to_be_checked()
    p.get_by_role("button", name="Für diese Version nicht mehr anzeigen").click()
    expect(p.locator("#versionLink")).to_be_hidden()
    assert gesendet == []


@pytest.mark.skipif("LOTWISE_VC_BILDER" not in os.environ, reason="nur für Bilder von Hand")
def test_bilder(lage):
    ordner = Path(os.environ["LOTWISE_VC_BILDER"])
    for breite, adresse, name in ((1440, "#/einstellungen/ueber", "vc-1440"), (390, "#/mehr", "vc-390")):
        s = lage(breite=breite)
        s.oeffne(adresse).screenshot(path=str(ordner / f"{name}.png"), animations="disabled")
        if breite < 500:
            s.oeffne("#/einstellungen/ueber").screenshot(path=str(ordner / "vc-390-ueber.png"), animations="disabled")

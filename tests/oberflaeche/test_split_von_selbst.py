"""Ein Split, den Lotwise von selbst gebucht hat, steht bei den erledigten Fragen und am Papier mit Grund und „Zurücknehmen“. Danach steht die
Frage wieder da, genau einmal. Nur erfundene Daten."""
import json
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.belege_muster import bestandsbericht, datei
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.sichtbar import abgeschnitten

ISIN = "ZZ00KRAN0005"


@pytest.fixture(params=[1440, 390])
def s(request, browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    con = sqlite3.connect(ms.datenbank(env))
    pid = con.execute("SELECT id FROM papier WHERE isin = ?", (ISIN,)).fetchone()[0]
    con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES (?,?,?,?,?,?)",
                ("kapitalmassnahme", "split", f"kapitalmassnahme:split:{pid}:2026-05-10", pid, "Yahoo meldet einen Split 4:1; Split buchen?",
                 json.dumps({"datum": "2026-05-10", "z": 4, "n": 1})))
    con.commit()
    con.close()
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis, request.param)
        s.breite_px = request.param
        try:
            depot = s.ersatz.echt("/api/depot")
            stk = sum(t["stueck"] - sum(a["stueck"] for a in t["abgaenge"]) for t in depot["tranchen"] if t["isin"] == ISIN)
            p = s.oeffne("#/belege")
            p.set_input_files("#datei", files=[datei("Bericht 31.03.2026.pdf", bestandsbericht(depot, "2026-03-31")),
                                               datei("Bericht 30.06.2026.pdf", bestandsbericht(depot, "2026-06-30", mehr={ISIN: 3 * stk}))])
            expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=120000)
            s.ruhig(timeout=120000)
            yield s
        finally:
            s.schliessen()


def _fragen(s):
    return [x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["isin"] == ISIN and x["art"] in ("kapitalmassnahme", "bestand_abweichung")]


def _splits_oeffnen(s):
    """Am Handy ist die Kachel zu und nennt den jüngsten Split."""
    p = s.page
    if s.breite_px == 390:
        expect(p.locator(".k-klappt:has(#h-ps) .k-kern")).to_have_text("Split am 10.05.2026")
        s.aufklappen("#h-ps .k-knopf")
    return p.locator("section[aria-labelledby=h-ps] li")


def _zeile_pruefen(s, zeile):
    p = s.page
    wort = zeile.locator(".wort", has_text="von selbst")
    wort.click()
    expect(p.locator(".erkl-blase")).to_contain_text(re.compile("Die Kursquelle nennt Tag und Verhältnis.*zuletzt am 30.06.2026"))
    p.keyboard.press("Escape")
    knopf = zeile.get_by_role("button", name="Zurücknehmen")
    assert knopf.bounding_box()["height"] >= (44 if s.breite_px == 390 else 24)
    assert abgeschnitten(p, (s.breite_px,) if s.breite_px > 390 else (320, 390)) == []
    return knopf


@pytest.mark.parametrize("wo", ["erledigt", "papier"])
def test_steht_mit_grund_da_und_laesst_sich_zuruecknehmen(s, wo):
    p = s.page
    assert _fragen(s) == []
    s.oeffne("#/belege?t=erledigt" if wo == "erledigt" else f"#/papier/{ISIN}")
    if wo == "erledigt":
        zeile = p.locator(".fr-erledigt-l li", has_text="Split gebucht")
    else:
        zeile = _splits_oeffnen(s)
        expect(zeile).to_contain_text("10.05.2026: aus 1 Stück werden 4")
    expect(zeile).to_have_count(1)
    knopf = _zeile_pruefen(s, zeile)
    s.foto(f"split-von-selbst-{wo}", ganz=False)
    knopf.click()
    expect(p.locator("#toast")).to_contain_text("Zurückgenommen. Die Frage steht wieder unter „Belege“.")
    expect(zeile).to_have_count(0)
    s.ruhig()
    assert [(x["art"], x["unterart"]) for x in _fragen(s)] == [("kapitalmassnahme", "split")]
    assert not [b for b in s.ersatz.echt(f"/api/buchungen?isin={ISIN}")["buchungen"] if b["art"] == "split" and b.get("aktiv", True)]
    s.oeffne("#/belege?pa=splits")
    expect(p.locator(".pbereich[data-bereich=splits] .pliste a")).to_have_count(1)
    s.foto("split-wieder-gefragt", ganz=False)
    s.sauber()


def test_fehler_steht_am_knopf(s):
    p = s.page
    s.oeffne(f"#/papier/{ISIN}")
    p.route(re.compile(r".*/api/pruefliste/wieder_oeffnen$"), lambda r: r.fulfill(status=409, json={"fehler": {"code": "konflikt", "grund": "ueberverkauf", "text": "x"}}))
    zeile = _splits_oeffnen(s)
    zeile.get_by_role("button", name="Zurücknehmen").click()
    expect(zeile.locator("[role=alert]")).to_contain_text("Damit würde mehr verkauft, als im Bestand ist.")
    expect(zeile.get_by_role("button", name="Zurücknehmen")).to_be_enabled()
    s.sauber(erlaubt=("409",))

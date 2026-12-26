"""„Alle … weglassen“ nach einem Fehler: Der nächste Versuch macht beim Rest weiter, Beantwortetes ist kein Fehler, „Rückgängig“ nimmt
alles zurück, was hier weggelassen wurde. Am echten Server, nur erfundene Daten."""
import json
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_ablegen import _fragen, _status

N = 12
EINE = re.compile(r".*/api/pruefliste/\d+$")


@pytest.fixture
def lage(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    ids = _fragen(env, N)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        p = s.oeffne("#/belege?pa=dateien")
        p.locator(".pliste-box a", has_text=f"{N} Dateien kennt").click()
        p.locator("button.alle-ignorieren").wait_for()
        yield s, env, ids
        s.schliessen()


def _stoeren(p, ab, antwort, mal=1):
    """Die Anfrage Nummer `ab` (und `mal` - 1 danach) stören; zurück: die gesendeten Fragen in ihrer Reihenfolge."""
    gesendet = []

    def route(r):
        if r.request.method != "POST":
            return r.fallback()
        gesendet.append(int(r.request.url.rsplit("/", 1)[1]))
        antwort(r) if ab <= len(gesendet) < ab + mal else r.continue_()
    p.route(EINE, route)
    return gesendet


def _fehler(r):
    r.fulfill(status=500, content_type="application/json", body=json.dumps({"fehler": {"code": "intern", "text": "Interner Fehler."}}))


def _fertig(s, env, ids, anzahl=N):
    p = s.page
    p.locator("#toast", has_text=f"{anzahl} Fragen geschlossen").wait_for()
    s.ruhig()
    assert [x[1] for x in _status(env, ids)] == ["ignorieren"] * N


def test_nach_einem_fehler_geht_es_beim_rest_weiter(lage):
    s, env, ids = lage
    p = s.page
    gesendet = _stoeren(p, 5, _fehler)
    senden = p.locator("button.alle-ignorieren")
    senden.click()
    expect(p.locator("#formular")).to_be_hidden()                                   # ein Klick, keine Rückfrage
    expect(p.locator("#pfall .fehlerband")).to_contain_text(f"4 von {N} Fragen sind geschlossen")
    senden.click()
    _fertig(s, env, ids)
    assert sorted(gesendet) == sorted([*ids, gesendet[4]])                          # nur die gescheiterte zweimal
    p.locator("#toast button", has_text="Rückgängig").click()
    p.locator("#toast", has_text=f"{N} Fragen wieder geöffnet").wait_for()
    assert {x[0] for x in _status(env, ids)} == {"offen"}
    s.sauber(erlaubt=("500", "404"))


def test_schon_beantwortet_ist_kein_fehler(lage):
    s, env, ids = lage
    s.ersatz.echt(f"/api/pruefliste/{ids[3]}", {"antwort": "ignorieren", "werte": {}})      # inzwischen woanders beantwortet
    s.page.locator("button.alle-ignorieren").click()
    _fertig(s, env, ids, N - 1)
    s.sauber(erlaubt=("409", "404"))


def test_ohne_antwort_erst_nachsehen(lage):
    """Der Server hat geschrieben, die Antwort ging verloren: nachsehen statt noch einmal senden, danach von selbst weiter."""
    s, env, ids = lage

    def verloren(r):
        r.fetch()
        r.fulfill(status=504, content_type="text/html", body="Gateway Timeout")
    gesendet = _stoeren(s.page, 5, verloren)
    s.page.locator("button.alle-ignorieren").click()
    _fertig(s, env, ids)
    assert sorted(gesendet) == sorted(ids)
    s.sauber(erlaubt=("504", "404"))


def test_dreimal_ohne_antwort_haelt_an_und_macht_dann_weiter(lage):
    s, env, ids = lage
    p = s.page
    gesendet = _stoeren(p, 5, lambda r: r.fulfill(status=504, content_type="text/html", body="Gateway Timeout"), mal=3)
    p.locator("button.alle-ignorieren").click()
    expect(p.locator("#pfall .fehlerband")).to_contain_text(f"4 von {N} Fragen sind geschlossen", timeout=20000)
    assert len(gesendet) == 7
    p.locator("button.alle-ignorieren").click()
    _fertig(s, env, ids)
    s.sauber(erlaubt=("504", "404"))

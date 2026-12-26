"""Fehlerformat (api_formate.md 0) und Log-Filter: ein provozierter Fehler mit erfundenem Betrag, Namen und
ISIN im Eingabewert hinterlässt keinen davon in stdout, stderr oder Log, auch nicht über uvicorn."""
import io
import logging
import sqlite3
import subprocess
import sys
import textwrap
import time

import httpx
import pytest
from fastapi import Body
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise.betrieb import protokoll

BASIS = "https://depot.muster.test"
WERTE = ("98765.43", "98765,43", "Quirinus Zettelmeyer", "ZZ00GEHEIM99")
EINGABE = {"betrag": "98765,43", "name": "Quirinus Zettelmeyer", "isin": "ZZ00GEHEIM99"}


@pytest.fixture
def env(tmp_path):
    e = ms.umgebung(tmp_path, muster=False, basis_url=BASIS)
    e["LOTWISE_OBERFLAECHE"] = str(tmp_path / "keine-oberflaeche")
    return e


@pytest.fixture
def log():
    puffer = io.StringIO()
    h = protokoll.einrichten(stream=puffer)
    yield puffer
    logging.getLogger().removeHandler(h)


def _app(env):
    app = ms.app(env)

    @app.post("/api/test/kaputt")
    def kaputt(daten: dict = Body(...)):
        raise ValueError(f"Betrag {daten['betrag']} von {daten['name']} für {daten['isin']}")

    @app.post("/api/test/belegt")
    def belegt(daten: dict = Body(...)):
        e = sqlite3.OperationalError(f"database is locked {daten['isin']}")
        e.sqlite_errorname = "SQLITE_BUSY"
        raise e
    return app


@pytest.fixture
def client(env):
    with TestClient(_app(env), base_url=BASIS, raise_server_exceptions=False) as c:
        yield c


def _sauber(*texte):
    for t in texte:
        for w in WERTE:
            assert w not in t


def test_unbekannt_404_im_fehlerformat(client, env):
    r = client.get("/api/gibt-es-nicht", headers=ms.kopfzeilen(env))
    assert r.status_code == 404
    assert r.json()["fehler"]["code"] == "nicht_gefunden"


@pytest.mark.parametrize("inhalt", [b"{kaputt", b"[1, 2]", b'"text"', b""])
def test_kaputtes_json_400_ohne_echo(client, env, inhalt):
    r = client.put("/api/einstellungen", headers={**ms.kopfzeilen(env), "Content-Type": "application/json"}, content=inhalt)
    assert r.status_code == 400
    assert r.json()["fehler"]["code"] == "ungueltig"


def test_falscher_typ_im_pfad_400_ohne_echo(client, env):
    r = client.get("/api/buchungen/ZZ00GEHEIM99", headers=ms.kopfzeilen(env))
    assert r.status_code == 400
    _sauber(r.text)


def test_provozierter_fehler_ohne_werte(client, env, log, capfd):
    r = client.post("/api/test/kaputt", headers=ms.kopfzeilen(env), json=EINGABE)
    assert r.status_code == 500
    f = r.json()["fehler"]
    assert f["code"] == "intern" and len(f["kennung"]) == 8
    _sauber(r.text)
    aus, err = capfd.readouterr()
    text = log.getvalue()
    assert f"klasse=ValueError kennung={f['kennung']}" in text
    assert "Traceback" not in text + aus + err
    _sauber(text, aus, err)


def test_datenbank_belegt_503(client, env, log):
    r = client.post("/api/test/belegt", headers=ms.kopfzeilen(env), json=EINGABE)
    assert r.status_code == 503
    assert r.json()["fehler"]["code"] == "intern"
    _sauber(r.text, log.getvalue())


def test_filter_fuer_fremde_logger(log):
    logging.getLogger("uvicorn.error").error("Fehler bei %s", "ZZ00GEHEIM99")
    logging.getLogger("uvicorn.access").info('%s - "%s %s"', "127.0.0.1", "GET", "/api/papiere/ZZ00GEHEIM99")
    logging.getLogger("starlette").warning("Quirinus Zettelmeyer 98765.43")
    try:
        raise KeyError("ZZ00GEHEIM99")
    except KeyError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application\n")
        logging.getLogger("lotwise.test").exception("arbeit=import zustand=fehler")
    logging.getLogger("uvicorn.error").info("Application startup complete.")
    text = log.getvalue()
    _sauber(text)
    assert "Application startup complete." in text
    assert text.count("klasse=KeyError") == 2
    assert "arbeit=import zustand=fehler" in text


SKRIPT = textwrap.dedent("""
    import sys
    sys.path[:0] = [{wurzel!r}, {tools!r}]
    from fastapi import Body
    from lotwise.betrieb import protokoll
    protokoll.einrichten()
    import lotwise.__main__ as start
    from lotwise.web.app import Konfiguration
    import lotwise.web.app as appmodul
    alt = appmodul.erstellen

    def erstellen(konfig):
        app = alt(konfig)
        @app.post("/api/test/kaputt")
        def kaputt(daten: dict = Body(...)):
            raise ValueError(f"Betrag {{daten['betrag']}} von {{daten['name']}} für {{daten['isin']}}")
        return app
    appmodul.erstellen = erstellen
    import muster_server
    s = start.server(Konfiguration.aus_umgebung())
    muster_server.anmeldung_ueber_kopfzeile(s.config.app)
    s.run()
""")


def test_echter_server_hinterlaesst_keine_werte(tmp_path):
    env = ms.umgebung(tmp_path, muster=False)
    env["LOTWISE_OBERFLAECHE"] = str(tmp_path / "keine-oberflaeche")
    skript = tmp_path / "start.py"
    skript.write_text(SKRIPT.format(wurzel=str(ms.WURZEL), tools=str(ms.WURZEL / "tools")), encoding="utf-8")
    p = subprocess.Popen([sys.executable, str(skript)], env={**__import__("os").environ, **env},
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    url = f"http://127.0.0.1:{env['LOTWISE_PORT']}"
    try:
        for _ in range(200):
            try:
                httpx.get(url + "/healthz", timeout=1)
                break
            except httpx.TransportError:
                time.sleep(0.05)
        k = ms.kopfzeilen(env)
        r = httpx.post(url + "/api/test/kaputt", headers=k, json=EINGABE)
        assert r.status_code == 500
        kennung = r.json()["fehler"]["kennung"]
        assert httpx.get(url + "/api/papiere/ZZ00GEHEIM99", headers=k).status_code in (200, 404)
        assert httpx.post(url + "/api/buchungen", headers=k, json={"buchung": {"art": "kauf", "isin": "ZZ00GEHEIM99",
                          "netto": "98765,43", "notiz": "Quirinus Zettelmeyer"}}).status_code == 422
        assert httpx.put(url + "/api/einstellungen", headers={**k, "Content-Type": "application/json"},
                         content=b'{"Quirinus Zettelmeyer": 98765.43, "ZZ00GEHEIM99"').status_code == 400
    finally:
        p.terminate()
        aus, err = p.communicate(timeout=10)
    assert f"kennung={kennung}" in err
    assert "Traceback" not in aus + err
    _sauber(aus, err)

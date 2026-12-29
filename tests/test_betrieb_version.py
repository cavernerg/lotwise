"""Versionsprüfung (betrieb/version.py): was als neuere Version zählt, was hinausgeht, kaputte Antworten, einmal am Tag, Schalter und
Variable. Die Registry ist ein kleiner Server auf diesem Rechner mit erfundenen Antworten."""
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise.betrieb import version, zeitplan
from lotwise.kurse import quellen
from lotwise.web.app import Konfiguration, StartFehler
from tests.test_betrieb_zeitplan import BASIS, Uhr, um

TOKEN, OEFFENTLICH = "erfunden-abc.123_x==", "8.8.8.8"


class Registry:
    """antworten: {Pfadanfang: (Status, Kopfzeilen, Inhalt) oder Funktion(handler)}; merkt sich jede Anfrage."""

    def __init__(self):
        self.anfragen = []
        self.setze(["0.2.1", "0.2", "latest", "0.3.0"])
        aussen = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                aussen.anfragen.append((self.path, dict(self.headers)))
                a = aussen.antworten["/token" if self.path.startswith("/token") else "/v2"]
                if callable(a):
                    return a(self)
                status, kopf, inhalt = a
                self.send_response(status)
                for k, v in {"Content-Length": str(len(inhalt)), **kopf}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(inhalt)

            def log_message(self, *a):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def setze(self, tags=None, liste=None, token=None):
        ok = {"Content-Type": "application/json"}
        self.antworten = {"/token": token or (200, ok, json.dumps({"token": TOKEN}).encode()),
                          "/v2": liste or (200, ok, json.dumps({"name": "cavernerg/lotwise", "tags": tags}).encode())}


@pytest.fixture
def registry(monkeypatch):
    r = Registry()
    ort = f"http://127.0.0.1:{r.server.server_port}"
    for name in ("TOKEN", "TAGS"):
        monkeypatch.setattr(version, name, getattr(version, name).replace("https://ghcr.io", ort, 1))
    monkeypatch.setattr(version, "_aufloesen", lambda *a: [(0, 0, 0, "", (OEFFENTLICH, 443))])
    yield r
    r.server.shutdown()
    r.server.server_close()


@pytest.mark.parametrize("text,soll", [("0.2.1", (0, 2, 1)), ("10.20.30", (10, 20, 30)), ("latest", None), ("0.2", None), ("v0.2.1", None), ("0.3.0-rc1", None), ("0.3.0+x", None),
                                       ("1.2.3.4", None), ("01.2.3", None), (" 1.2.3", None), ("1.2.3\n", None), ("1.2.٣", None), ("1.2.3000000", None), ("", None), (None, None), (7, None), (["1.2.3"], None)])
def test_nur_drei_zahlen_zaehlen(text, soll):
    assert version.zahlen(text) == soll


@pytest.mark.parametrize("tags,soll", [(["0.9.0", "0.10.0", "0.2.9"], "0.10.0"), (["1.0.0", "0.99.99"], "1.0.0"), (["9.9.9-beta", "latest", "0.2.1", None, {}, "<b>9.9.9</b>"], "0.2.1"),
                                       (["latest", "0.2"], None), ([], None)])
def test_neueste_als_zahlen_verglichen(tags, soll):
    assert version.neueste(tags) == soll


def test_adressen_stehen_fest():
    assert version.TOKEN == "https://ghcr.io/token?service=ghcr.io&scope=repository:cavernerg/lotwise:pull"
    assert version.TAGS == "https://ghcr.io/v2/cavernerg/lotwise/tags/list?n=1000"


def test_abruf_und_was_dabei_hinausgeht(registry):
    assert version.abrufen() == "0.3.0"
    (weg1, kopf1), (weg2, kopf2) = registry.anfragen
    assert weg1 == "/token?service=ghcr.io&scope=repository:cavernerg/lotwise:pull" and weg2 == "/v2/cavernerg/lotwise/tags/list?n=1000"
    for kopf in (kopf1, kopf2):
        assert kopf.pop("Host").startswith("127.0.0.1:")
    grund = {"User-Agent": "Lotwise", "Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close"}
    assert kopf1 == grund and kopf2 == {**grund, "Authorization": f"Bearer {TOKEN}"}


JSON = {"Content-Type": "application/json"}


def _schleppend(h):
    h.send_response(200)
    h.send_header("Content-Type", "application/json")
    h.end_headers()
    try:
        for _ in range(100):
            h.wfile.write(b" ")
            h.wfile.flush()
            time.sleep(0.05)
    except OSError:                                  # der Abruf hat aufgelegt
        pass


KAPUTT = {
    "leere Liste": (200, JSON, b'{"tags": []}'), "keine Version": (200, JSON, b'{"tags": ["latest", "0.2"]}'), "Tags fehlen": (200, JSON, b"{}"),
    "Tags sind Text": (200, JSON, b'{"tags": "9.9.9"}'), "kein Objekt": (200, JSON, b'["9.9.9"]'), "kein JSON": (200, JSON, b"9.9.9"), "leer": (200, JSON, b""),
    "tief": (200, JSON, b"[" * 150_000), "riesig": (200, JSON, b'{"tags": ["9.9.9"], "x": "' + b"x" * version.MAX_BYTES + b'"}'),
    "falscher Typ": (200, {"Content-Type": "text/html"}, b'{"tags": ["9.9.9"]}'), "Weiterleitung": (302, {**JSON, "Location": "/v2/anderswo"}, b'{"tags": ["9.9.9"]}'),
    "404": (404, JSON, b'{"tags": ["9.9.9"]}'), "429": (429, JSON, b"{}"), "500": (500, JSON, b"{}"), "schleppend": _schleppend, "stumm": lambda h: time.sleep(1.5)}


@pytest.mark.parametrize("fall", list(KAPUTT))
@pytest.mark.parametrize("wo", ["token", "liste"])
def test_kaputte_antwort_gibt_nie_eine_version(registry, monkeypatch, fall, wo):
    monkeypatch.setattr(version, "WARTEN_S", 0.5)
    monkeypatch.setattr(version, "GESAMT_S", 0.5)
    registry.setze(["9.9.9"], **{wo: KAPUTT[fall]})
    start = time.monotonic()
    with pytest.raises(Exception):
        version.abrufen()
    assert time.monotonic() - start < 10 and len(registry.anfragen) == (1 if wo == "token" else 2)      # keiner Weiterleitung gefolgt


@pytest.mark.parametrize("token", ["a b", "a\r\nX-Fremd: 1", "", None, 5, "x" * 9000, "ü"])
def test_kaputtes_token_geht_nicht_hinaus(registry, token):
    registry.setze(["9.9.9"], token=(200, JSON, json.dumps({"token": token}).encode()))
    with pytest.raises(version.Unbrauchbar):
        version.abrufen()
    assert len(registry.anfragen) == 1


@pytest.mark.parametrize("adressen", [["172.16.0.5"], ["127.0.0.1"], [OEFFENTLICH, "10.0.0.1"], ["::1"], ["169.254.169.254"], []])
def test_private_adresse_keine_anfrage(registry, monkeypatch, adressen):
    monkeypatch.setattr(version, "_aufloesen", lambda *a: [(0, 0, 0, "", (x, 443)) for x in adressen])
    with pytest.raises(version.Unbrauchbar):
        version.abrufen()
    assert registry.anfragen == []


# --- Zeitplan, Schalter, Variable ---

@pytest.fixture
def lage(tmp_path):
    """lage(hier, **env) → App mit dieser eigenen Version."""
    def neu(hier="0.2.1", **mehr):
        env = {**ms.umgebung(tmp_path, basis_url=BASIS), "LOTWISE_VERSION": hier, **mehr}
        return ms.app(env), env
    return neu


def _plan(app, uhr, holen, status=404):
    def netz(url):
        raise quellen.Abruffehler(status)
    return zeitplan.Zeitplan(app, env={}, jetzt=uhr, nutzer_liste=lambda: [], netz=netz, schlafen=lambda s: None, synchron=True, version_holen=holen)


def _stand(app):
    return version.stand(app.state.konten, app.state.konfig)


@pytest.mark.parametrize("hier,dort,neu", [("0.2.1", "0.2.1", None), ("0.2.1", "0.2.0", None), ("0.2.1", "0.3.0", "0.3.0"), ("0.9.0", "0.10.0", "0.10.0"), ("0.10.0", "0.9.9", None),
                                           ("1.0.0-rc1", "9.0.0", None), ("test", "9.0.0", None)])
def test_hinweis_nur_bei_hoeherer_version(lage, hier, dort, neu):
    app, _ = lage(hier)
    assert version.pruefen(app.state.konten, app.state.konfig, 1000.0, lambda: dort) == "ok"
    assert _stand(app) == {"an": True, "fest": False, "neu": neu, "geprueft": 1000.0}


def test_einmal_am_tag_im_kurslauf_nie_beim_start(lage):
    app, _ = lage()
    gerufen, uhr = [], Uhr(um("2026-12-16", "12:00"))
    plan = _plan(app, uhr, lambda: gerufen.append(uhr.t) or "0.3.0")
    for _ in range(3):
        plan.tick()
        uhr.t += 61
    assert gerufen == [] and _stand(app)["neu"] is None
    for tag in ("2026-12-16", "2026-12-17"):
        uhr.t = um(tag, "23:15")
        plan.tick()
        plan._start["kurse"] = uhr.t
        plan._kurse_taeglich()                       # ein weiterer Anlauf desselben Termins, etwa nach 429
    assert gerufen == [um("2026-12-16", "23:15"), um("2026-12-17", "23:15")] and _stand(app)["neu"] == "0.3.0"
    uhr.t += 60
    neu = _plan(app, uhr, lambda: gerufen.append("neu") or "0.3.0")       # nach einem Neustart am selben Abend
    neu.tick()
    neu._start["kurse"] = uhr.t
    neu._kurse_taeglich()
    assert len(gerufen) == 2 and _stand(app)["neu"] == "0.3.0"


def test_fehlschlag_behaelt_den_stand_und_stoert_den_kurslauf_nicht(lage, caplog):
    app, _ = lage()
    version.pruefen(app.state.konten, app.state.konfig, 1000.0, lambda: "0.3.0")
    uhr = Uhr(um("2026-12-16", "12:00"))

    def holen():
        raise version.Unbrauchbar("geheimer Text aus der Antwort")
    plan = _plan(app, uhr, holen)
    plan.tick()
    uhr.t = um("2026-12-16", "23:15")
    with caplog.at_level(logging.INFO):
        plan.tick()
    assert _stand(app) == {"an": True, "fest": False, "neu": "0.3.0", "geprueft": 1000.0} and plan._stand["kurse"]["ergebnis"] == "ok"
    zeilen = [r for r in caplog.records if r.name == "lotwise.version"]
    assert [r.getMessage() for r in zeilen] == ["versionspruefung fehlgeschlagen klasse=Unbrauchbar"] and "geheimer" not in caplog.text


@pytest.mark.parametrize("wie", ["schalter", "variable"])
def test_aus_heisst_kein_abruf_und_kein_hinweis(lage, wie):
    app, _ = lage(**({"LOTWISE_VERSIONSPRUEFUNG": "aus"} if wie == "variable" else {}))
    k = app.state.konten
    version._merken(k, neueste="0.3.0", geprueft="1000.0")
    if wie == "schalter":
        assert _stand(app)["neu"] == "0.3.0"
        version.schalten(k, False)
    assert version.pruefen(k, app.state.konfig, 2000.0, lambda: pytest.fail("abgerufen")) == "aus"
    s = _stand(app)
    assert (s["an"], s["fest"], s["neu"]) == (False, wie == "variable", None)


def test_variable_unbekannt_bricht_den_start_ab(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS)
    assert Konfiguration.aus_umgebung({**env, "LOTWISE_VERSIONSPRUEFUNG": " AUS "}).versionspruefung is False
    assert Konfiguration.aus_umgebung({**env, "LOTWISE_VERSIONSPRUEFUNG": ""}).versionspruefung is True
    with pytest.raises(StartFehler, match="LOTWISE_VERSIONSPRUEFUNG"):
        Konfiguration.aus_umgebung({**env, "LOTWISE_VERSIONSPRUEFUNG": "nein"})


def test_status_und_schalter_ueber_die_api(lage, monkeypatch):
    monkeypatch.setattr(version, "abrufen", lambda *a: pytest.fail("eine Anfrage eines Nutzers löst keinen Abruf aus"))
    app, env = lage()
    version._merken(app.state.konten, neueste="0.3.0", geprueft="1766000000.0")
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as chef, TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env, nutzer="zweit")) as zweit:
        lies = lambda c: c.get("/api/status").json()["versionspruefung"]   # noqa: E731
        soll = {"an": True, "fest": False, "neu": "0.3.0", "geprueft": "2025-12-17T19:33:20Z", "schalten": True}
        assert lies(chef) == soll and lies(zweit) == {**soll, "schalten": False}
        r = zweit.put("/api/versionspruefung", json={"an": False})
        assert r.status_code == 403 and r.json()["fehler"]["code"] == "verboten" and lies(chef)["an"] is True
        for falsch in ({}, {"an": "nein"}, {"an": 1}, {"an": True, "url": "https://example.org"}):
            assert chef.put("/api/versionspruefung", json=falsch).status_code == 400
        assert chef.put("/api/versionspruefung", json={"an": False}).json()["versionspruefung"] == {**soll, "an": False, "neu": None}
        assert lies(zweit)["neu"] is None
        assert chef.put("/api/versionspruefung", json={"an": True}).json()["versionspruefung"] == soll


def test_variable_geht_dem_schalter_vor(lage):
    app, env = lage(LOTWISE_VERSIONSPRUEFUNG="aus")
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        s = c.put("/api/versionspruefung", json={"an": True}).json()["versionspruefung"]
    assert s["an"] is False and s["fest"] is True and version._werte(app.state.konten) == {}


def test_kaputter_stand_stoert_den_status_nicht(lage):
    app, env = lage()
    version._merken(app.state.konten, neueste="<b>9.9.9</b>", geprueft="gestern")
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        r = c.get("/api/status")
    assert r.status_code == 200 and r.json()["versionspruefung"] is None

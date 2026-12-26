"""Anmeldung gegen Angriffe: Größen und Formate, stumme Verbindungen, Einladungen, Start, Issuer, Bremsen, SSO-Grenzfälle;
dazu Fälle gegen Verfälschungen des Codes, die sonst unentdeckt blieben."""
import asyncio
import hmac
import io
import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import konten
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss
from lotwise.konten import Abgewiesen, Einstellungen, Gebremst, Konten
from lotwise.web.app import Konfiguration, StartFehler, erstellen, oeffne
from tests.oidc_anbieter import Anbieter
from tests.test_anmeldung_oidc import beim_anbieter, fehler, sso
from tests.test_anmeldung_web import BASIS, PW, anmelden, client, neue_app, umgebung

PW2 = "max-passwort-123"


@pytest.fixture(autouse=True)
def schnell(monkeypatch):
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))
    for name in [n for n in os.environ if n.startswith("LOTWISE_")]:
        monkeypatch.delenv(name)


@pytest.fixture
def uhr(monkeypatch):
    t = [1_800_000_000.0]
    monkeypatch.setattr(konten, "uhr", lambda: t[0])
    return t


@pytest.fixture
def k(tmp_path, uhr):
    return Konten(tmp_path, Einstellungen())


@pytest.fixture
def env(tmp_path):
    return umgebung(tmp_path / "daten")


@pytest.fixture
def app(env):
    k = Konten(Path(env["LOTWISE_PFAD"]), Einstellungen())
    k.anlegen("erika", PW, verwalter=True)
    k.anlegen("max", PW2)
    return neue_app(env)


@pytest.fixture
def anbieter(tmp_path):
    with Anbieter(tmp_path) as a:
        yield a


def mit_sso(monkeypatch, env, anbieter, **mehr):
    for n, w in anbieter.umgebung(BASIS, **mehr).items():
        monkeypatch.setenv(n, w)
    return neue_app(env)


def asgi(app, methode, pfad, kopf=(), inhalt=b"", raw=None, client=("10.0.0.9", 1)):
    """Eine Anfrage direkt über ASGI; zählt, ob die App den Inhalt gelesen hat."""
    gelesen, aus = [0], {"status": None, "kopf": [], "inhalt": b""}

    async def empfangen():
        gelesen[0] += 1
        if gelesen[0] > 1:
            return {"type": "http.disconnect"}
        return {"type": "http.request", "body": inhalt, "more_body": False}

    async def senden(n):
        if n["type"] == "http.response.start":
            aus["status"], aus["kopf"] = n["status"], n["headers"]
        else:
            aus["inhalt"] += n.get("body", b"")
    pfad_teil, _, q = pfad.partition("?")
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": methode, "scheme": "https",
             "path": pfad_teil, "raw_path": (raw or pfad_teil).encode(), "query_string": q.encode(), "root_path": "",
             "headers": [(a.lower().encode(), b.encode()) for a, b in kopf], "client": client, "server": ("lotwise.muster.test", 443)}
    asyncio.run(app(scope, empfangen, senden))
    return aus["status"], gelesen[0], aus


# --- Anmelderouten nur JSON und klein, Uploads begrenzt ---

@pytest.mark.parametrize("typ, laenge, status", [
    ("multipart/form-data; boundary=a", 100, 415), ("text/plain", 10, 415), ("application/x-www-form-urlencoded", 10, 415),
    ("application/json", 16 * 1024 + 1, 413), ("application/json", 49 * 1024 * 1024, 413),
])
def test_anmelderouten_nur_kleines_json_ungelesen(app, typ, laenge, status):
    s, gelesen, _ = asgi(app, "POST", "/api/anmeldung/lokal", [("Origin", BASIS), ("Content-Type", typ),
                                                                ("Content-Length", str(laenge))])
    assert (s, gelesen) == (status, 0)


def test_anmelderoute_ohne_laenge_nach_16_kib_abgebrochen(app):
    s, _, _ = asgi(app, "POST", "/api/anmeldung/lokal", [("Origin", BASIS), ("Content-Type", "application/json"),
                                                         ("Transfer-Encoding", "chunked")], b"{" + b" " * 20000 + b"}")
    assert s == 413


def test_hoechstens_zwei_uploads_je_konto(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS)
    app = ms.app(env)
    weiter = None

    async def lauf():
        nonlocal weiter
        weiter = asyncio.Event()
        ergebnisse = []

        async def einer(wer):
            aus = {}

            async def empfangen():
                await weiter.wait()
                return {"type": "http.request", "body": b"--a--\r\n", "more_body": False}

            async def senden(n):
                if n["type"] == "http.response.start":
                    aus["s"] = n["status"]
            scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "https",
                     "path": "/api/dokumente", "raw_path": b"/api/dokumente", "query_string": b"", "root_path": "",
                     "headers": [(b"x-test-nutzer", wer.encode()), (b"origin", BASIS.encode()),
                                 (b"content-type", b"multipart/form-data; boundary=a"), (b"content-length", b"7")],
                     "client": ("10.0.0.9", 1), "server": ("lotwise.muster.test", 443)}
            await app(scope, empfangen, senden)
            ergebnisse.append((wer, aus.get("s")))
        t = [asyncio.create_task(einer("muster")) for _ in range(2)]
        await asyncio.sleep(0.3)
        await asyncio.wait_for(einer("muster"), 2)  # dritter Upload desselben Kontos: sofort abgewiesen
        dritter = list(ergebnisse)
        anderes = asyncio.create_task(einer("zweit"))   # anderes Konto ist nicht betroffen
        await asyncio.sleep(0.3)
        assert not anderes.done()
        weiter.set()
        await asyncio.gather(*t, anderes)
        return dritter, ergebnisse
    dritter, alle = asyncio.run(lauf())
    assert dritter == [("muster", 429)]
    assert all(s != 429 for w, s in alle[1:])


# --- stumme Verbindungen ---

@pytest.mark.messung
def test_stumme_verbindung_wird_geschlossen_und_healthz_antwortet(tmp_path, monkeypatch):
    import lotwise.__main__ as start
    import httpx
    monkeypatch.setattr(start, "KOPF_FRIST", 0.5)
    env = ms.umgebung(tmp_path)
    with ms.laufender_server(env) as url:
        port = int(env["LOTWISE_PORT"])
        stumm = [socket.create_connection(("127.0.0.1", port)) for _ in range(60)]
        try:
            assert httpx.get(url + "/healthz", timeout=5).status_code == 200
            stumm[0].settimeout(5)
            t0 = time.monotonic()
            assert stumm[0].recv(10) == b""                       # vom Server geschlossen
            assert time.monotonic() - t0 < 4
        finally:
            for s in stumm:
                s.close()
    assert start.GRENZE_VERBINDUNGEN >= 500 and start.grenze_verbindungen(4096) >= 500


# --- Einladung, Verknüpfungen, Hinweise ---

def test_einladung_nur_ohne_jeden_zugang(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        r = c.post("/api/konten/2/einladung")                    # max hat ein Passwort
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "hat_zugang"
        neu = c.post("/api/konten", json={"name": "lena"}).json()["konto"]["id"]
        assert c.post(f"/api/konten/{neu}/einladung").status_code == 200


def test_verknuepfungen_einzeln_und_hinweise(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as verwalter:
        anmelden(verwalter)
        assert verwalter.put("/api/konten/2", json={"passwort": "neues-max-passwort"}).status_code == 200
    with client(app) as c:
        anmelden(c, "max", "neues-max-passwort")
        k = c.get("/api/konto").json()
        assert [h["art"] for h in k["hinweise"]] == ["passwort_zurueckgesetzt"]
        assert c.put("/api/konto/passwort", json={"alt": "neues-max-passwort", "neu": "maxens-eigenes-wort"}).status_code == 200
        assert c.delete("/api/konto/hinweise").json()["hinweise"] == []
        r = sso(c, anbieter, verknuepfen=True, passwort="maxens-eigenes-wort")
        assert r.status_code == 303 and fehler(r) is None
        k = c.get("/api/konto").json()
        [v] = k["verknuepfungen"]
        assert set(v) == {"id", "anbieter", "angelegt"} and v["anbieter"] == anbieter.url
        assert [h["art"] for h in k["hinweise"]] == ["sso_verknuepft"]
        r = c.request("DELETE", f"/api/konto/sso/{v['id']}", json={"passwort": "maxens-eigenes-wort"})
        assert r.status_code == 200 and r.json()["konto"]["sso"] is False


def test_fremde_verknuepfung_nicht_loesbar(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as a:
        anmelden(a)
        sso(a, anbieter, verknuepfen=True, passwort=PW)
        vid = a.get("/api/konto").json()["verknuepfungen"][0]["id"]
    with client(app) as b:
        anmelden(b, "max", PW2)
        assert b.request("DELETE", f"/api/konto/sso/{vid}", json={"passwort": PW2}).status_code == 404
    assert app.state.konten.sso_konto(anbieter.url, "sub-erika-0001")[0] == 1


# --- SSO erst nach der Einrichtung ---

def test_sso_erst_nach_einrichtung(monkeypatch, tmp_path, anbieter):
    env = umgebung(tmp_path / "frisch")
    app = mit_sso(monkeypatch, env, anbieter, LOTWISE_OIDC_GRUPPE="familie")
    with client(app) as c:
        r = c.post("/api/anmeldung/oidc/start", json={})
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "nicht_eingerichtet"
        assert c.get("/api/anmeldung/zustand").json()["sso"] is None
    assert app.state.konten.anzahl() == 0


# --- Start ---

@pytest.mark.parametrize("aenderung, name", [
    ({"LOTWISE_PROXY": "geheim-wert"}, "LOTWISE_PROXY"), ({"LOTWISE_SITZUNG_MAX_TAGE": "geheim-wert"}, "LOTWISE_SITZUNG_MAX_TAGE"),
    ({"LOTWISE_SITZUNG_MAX_TAGE": ""}, "LOTWISE_SITZUNG_MAX_TAGE"), ({"LOTWISE_PORT": "geheim-wert"}, "LOTWISE_PORT"),
    ({"LOTWISE_OIDC_ANBIETER": "https://[geheim-wert", "LOTWISE_OIDC_CLIENT_ID": "x", "LOTWISE_OIDC_SECRET": "y"}, "LOTWISE_OIDC_ANBIETER"),
    ({"LOTWISE_OIDC_ANBIETER": "https://x.test", "LOTWISE_OIDC_CLIENT_ID": "x", "LOTWISE_OIDC_SECRET": "geheim-wert",
      "LOTWISE_OIDC_CLIENT_AUTH": ""}, "LOTWISE_OIDC_CLIENT_AUTH"),
])
def test_startmeldung_nennt_namen_nie_wert(monkeypatch, env, aenderung, name, caplog):
    import lotwise.__main__ as start
    for n, w in {**env, **aenderung}.items():
        monkeypatch.setenv(n, w)
    monkeypatch.setattr(start.uvicorn.Server, "run", lambda self: pytest.fail("darf nicht starten"))
    with caplog.at_level(logging.ERROR):
        assert start.main([]) == 1
    assert name in caplog.text and "geheim-wert" not in caplog.text


@pytest.mark.parametrize("basis, erwartet", [
    ("HTTP://LOCALHOST:8000/", "http://localhost:8000"), ("https://Lotwise.Example.org:443", "https://lotwise.example.org"),
    ("http://127.0.0.1:80", "http://127.0.0.1"), (" https://x.test ", "https://x.test"),
])
def test_basisadresse_normalisiert(env, basis, erwartet):
    assert Konfiguration.aus_umgebung({**env, "LOTWISE_BASIS_URL": basis}).basis_url == erwartet


@pytest.mark.parametrize("basis", ["https://x.test/lotwise", "https://nutzer:pw@x.test", "https://x.test/?a=1", "https://x.test/#a",
                                   "https://", "ftp://x.test"])
def test_basisadresse_mit_unterpfad_abgelehnt(env, basis):
    with pytest.raises(StartFehler) as e:
        Konfiguration.aus_umgebung({**env, "LOTWISE_BASIS_URL": basis})
    assert "LOTWISE_BASIS_URL" in str(e.value) and "pw" not in str(e.value)


def test_main_schreibt_utf8_und_setzt_umask(monkeypatch, env):
    import lotwise.__main__ as start
    masken = []
    monkeypatch.setattr(start.os, "umask", lambda m: masken.append(m) or 0)
    for n, w in env.items():
        monkeypatch.setenv(n, w)
    monkeypatch.setenv("LOTWISE_PORT", "kaputt")
    assert start.main([]) == 1
    assert masken == [0o077]
    assert sys.stderr.encoding.lower().replace("-", "") == "utf8" or not hasattr(sys.stderr, "reconfigure")


# --- Issuer wie in der Discovery ---

@pytest.mark.parametrize("pfad, eingestellt", [
    ("/application/o/lotwise/", ""), ("/application/o/lotwise/", "/application/o/lotwise"),   # Authentik
    ("", "/"), ("", ""),                                                                        # Authelia
])
def test_issuer_mit_und_ohne_schraegstrich(monkeypatch, env, app, tmp_path, pfad, eingestellt):
    with Anbieter(tmp_path / "a2", pfad=pfad) as a:
        konfig = (a.url + (eingestellt or pfad))
        app = mit_sso(monkeypatch, env, a, LOTWISE_OIDC_ANBIETER=konfig)
        with client(app) as c:
            anmelden(c)
            assert fehler(sso(c, a, verknuepfen=True, passwort=PW)) is None
        assert app.state.konten.sso_konto(a.issuer, "sub-erika-0001")[0] == 1
        a.aenderung = {"iss": a.issuer.rstrip("/") if a.issuer.endswith("/") else a.issuer + "/"}
        with client(app) as c:
            assert fehler(sso(c, a)) == "sso"                   # im Token nur exakt der Issuer der Discovery


# --- Anmeldung und Passwortwechsel gegen denselben Hash ---

def test_anmeldung_waehrend_passwortwechsel(k, monkeypatch):
    i = k.anlegen("erika", PW)
    t = k.sitzung_anlegen(i, "passwort")
    echt = konten.pruefe_passwort

    def dazwischen(pw, h):
        ok = echt(pw, h)
        monkeypatch.setattr(konten, "pruefe_passwort", echt)
        k.passwort_aendern(i, PW, "ganz-anderes-passwort", t)
        return ok
    monkeypatch.setattr(konten, "pruefe_passwort", dazwischen)
    with pytest.raises(Abgewiesen):
        k.anmelden("erika", PW, sitzung={"geraet": ""})
    assert [s["aktuell"] for s in k.sitzungen(i, t)] == [True]


def test_neuberechnung_schreibt_altes_passwort_nicht_zurueck(k, monkeypatch):
    i = k.anlegen("erika", PW)
    monkeypatch.setattr(konten, "SCRYPT", (5, 8, 1))
    echt = konten.pruefe_passwort

    def dazwischen(pw, h):
        ok = echt(pw, h)
        monkeypatch.setattr(konten, "pruefe_passwort", echt)
        k.passwort_setzen(i, "ganz-anderes-passwort")
        return ok
    monkeypatch.setattr(konten, "pruefe_passwort", dazwischen)
    with pytest.raises(Abgewiesen):
        k.anmelden("erika", PW)
    with pytest.raises(Abgewiesen):
        k.anmelden("erika", PW)
    assert k.anmelden("erika", "ganz-anderes-passwort") == i


# --- SSO verbinden und lösen nur mit Passwort oder frischer Anmeldung ---

def test_verbinden_verlangt_passwort(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        assert c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True}).status_code == 401
        assert c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True, "passwort": "falsch-falsch-falsch"}).status_code == 401
        assert c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True, "passwort": PW}).status_code == 200


def test_ohne_passwort_nur_frische_anmeldung(monkeypatch, env, app, anbieter, uhr):
    app = mit_sso(monkeypatch, env, anbieter, LOTWISE_OIDC_GRUPPE="familie")
    with client(app) as c:
        assert fehler(sso(c, anbieter)) is None                     # automatisch angelegt, ohne Passwort
        uhr[0] += 601
        r = c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True})
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "frische_anmeldung"
        vid = c.get("/api/konto").json()["verknuepfungen"][0]["id"]
        r = c.request("DELETE", f"/api/konto/sso/{vid}", json={})
        assert r.status_code == 409


# --- eigene Bremse für das Ändern ---

def test_fremde_bremse_sperrt_passwortwechsel_nicht(k):
    i = k.anlegen("erika", PW)
    t = k.sitzung_anlegen(i, "passwort")
    for n in range(10):
        with pytest.raises((Abgewiesen, Gebremst)):
            k.anmelden("erika", "falsch-falsch-falsch", f"10.0.{n}.1")
    k.passwort_aendern(i, PW, "ganz-anderes-passwort", t)
    for _ in range(5):
        with pytest.raises(Abgewiesen):
            k.passwort_aendern(i, "falsch-falsch-falsch", "noch-ein-passwort", t)
    with pytest.raises(Gebremst):
        k.passwort_aendern(i, "ganz-anderes-passwort", "noch-ein-passwort", t)


# --- letzte Verknüpfung, SSO abgeschaltet ---

def test_einzige_verknuepfung_nicht_loesbar(k):
    i = k.anlegen("lena", None)
    k.sso_verknuepfen(i, "https://a.test", "s1")
    with pytest.raises(Konflikt):
        k.sso_loesen(i, k.verknuepfungen(i)[0]["id"])
    k.sso_verknuepfen(i, "https://b.test", "s2")
    vid = [v["id"] for v in k.verknuepfungen(i)][0]
    k.sso_loesen(i, vid)
    assert len(k.verknuepfungen(i)) == 1


def test_ohne_sso_einstellung_passwort_wieder_an(monkeypatch, env, app, anbieter, caplog):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        sso(c, anbieter, verknuepfen=True, passwort=PW)
        assert c.put("/api/konten/einstellungen", json={"lokal_aus": True}).status_code == 200
    for n in [n for n in os.environ if n.startswith("LOTWISE_OIDC_")]:
        monkeypatch.delenv(n)
    with caplog.at_level(logging.WARNING):
        app = neue_app(env)
    assert "lokal" in caplog.text
    with client(app) as c:
        anmelden(c, "max", PW2)


# --- Anbieter nicht erreichbar ---

@pytest.mark.messung
def test_ausfall_des_anbieters_gemerkt(monkeypatch, env, app):
    taub = socket.create_server(("127.0.0.1", 0))
    port, angenommen = taub.getsockname()[1], []
    threading.Thread(target=lambda: [angenommen.append(taub.accept()) for _ in range(5)], daemon=True).start()
    monkeypatch.setenv("LOTWISE_OIDC_ANBIETER", f"https://127.0.0.1:{port}")
    monkeypatch.setenv("LOTWISE_OIDC_CLIENT_ID", "x")
    monkeypatch.setenv("LOTWISE_OIDC_SECRET", "y")
    from lotwise.web import oidc
    monkeypatch.setattr(oidc, "FRIST", 0.5)
    app = neue_app(env)
    with client(app) as c:
        t0 = time.monotonic()
        assert c.post("/api/anmeldung/oidc/start", json={}).status_code == 409
        assert time.monotonic() - t0 < 3
        t0 = time.monotonic()
        assert c.post("/api/anmeldung/oidc/start", json={}).status_code == 409
        assert time.monotonic() - t0 < 0.3
        assert c.get("/api/anmeldung/zustand").status_code == 200
    assert len(angenommen) == 1
    taub.close()


# --- weitere Grenzfälle ---

@pytest.mark.parametrize("pfad", ["/anmeldung/../index.html", "/anmeldung/%2e%2e/index.html", "/anmeldung/..%5cindex.html",
                                  "/api/anmeldung/../konto", "/anmeldung/a\\b", "/anmeldung/%2E%2E%2Fjs", "/anmeldung/x%00"])
def test_pfade_mit_punkten_und_rueckstrich(app, pfad, caplog):
    from urllib.parse import unquote
    with caplog.at_level(logging.INFO):
        s, _, _ = asgi(app, "GET", unquote(pfad), raw=pfad)
    assert s == 400
    assert "abgewiesen" in caplog.text


def test_ablehnung_mit_logzeile(app, caplog):
    with caplog.at_level(logging.INFO):
        s, _, _ = asgi(app, "GET", "/api/depot")
    assert s == 401 and "abgewiesen status=401" in caplog.text


def test_letzter_verwalter_in_transaktion(k):
    a, b = k.anlegen("erika", PW, verwalter=True), k.anlegen("max", PW, verwalter=True)
    k.setzen(b, gesperrt=True)
    with pytest.raises(Konflikt):
        k.setzen(a, verwalter=False)
    with pytest.raises(Konflikt):
        k.setzen(a, gesperrt=True)
    assert k.ist_verwalter(a)


def test_ordner_beim_anlegen_und_nie_wiederverwendet(tmp_path, uhr):
    k = Konten(tmp_path, Einstellungen())
    i = k.anlegen("erika", PW, verwalter=True)
    assert k.nutzer_ordner(i).is_dir()
    (k.nutzer_ordner(i) / "depot.sqlite").write_bytes(b"ERIKA")
    for f in tmp_path.glob("konten.sqlite*"):
        f.unlink()
    k2 = Konten(tmp_path, Einstellungen())
    j = k2.einrichten(k2.starten(), "max", PW)
    assert j != i and k2.nutzer_ordner(j).is_dir() and not (k2.nutzer_ordner(j) / "depot.sqlite").exists()
    (tmp_path / "geloescht").mkdir()
    (tmp_path / "geloescht" / f"{j + 5}-20261216").mkdir()
    assert k2.anlegen("lena", PW) > j + 5


def test_hintergrund_legt_geloeschtes_konto_nicht_neu_an(app, env):
    k = app.state.konten
    n = k.nutzer(k.sitzung_anlegen(2, "passwort"))
    k.loeschen(2)
    with pytest.raises(Exception):
        oeffne(app, n).close()
    assert not (Path(env["LOTWISE_PFAD"]) / "nutzer" / "2").exists()


def test_geloeschte_identitaet_nicht_automatisch_neu(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter, LOTWISE_OIDC_GRUPPE="familie")
    with client(app) as c:
        assert fehler(sso(c, anbieter)) is None
        neu = c.get("/api/konto").json()["konto"]["id"]
    app.state.konten.loeschen(neu)
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "kein_konto"


def test_bremse_zaehlt_beim_start(k, monkeypatch):
    k.anlegen("erika", PW)
    echt = konten.pruefe_passwort
    monkeypatch.setattr(konten, "pruefe_passwort", lambda *a: (time.sleep(0.2), echt(*a))[1])
    ergebnis, sperre = [], threading.Lock()

    def versuch(n):
        try:
            k.anmelden("erika", f"falsch-{n:08d}-x")
        except Exception as e:
            with sperre:
                ergebnis.append(type(e).__name__)
    t = [threading.Thread(target=versuch, args=(n,)) for n in range(20)]
    for x in t:
        x.start()
    for x in t:
        x.join()
    assert ergebnis.count("Abgewiesen") <= konten.BREMSE_FREI


@pytest.mark.parametrize("pw", ["passwortpasswort", "aaaaaaaaaaaa", " " * 12, "123456789012", "Passwort1234!", "qwertzuiop12",
                                "abcabcabcabc", "Sommer2026!!", "lotwise-lotwise", "iloveyou1234", "Password123456"])
def test_leichte_passwoerter_abgelehnt(k, pw):
    with pytest.raises(Regelverstoss):
        k.anlegen("erika", pw)


@pytest.mark.parametrize("pw", ["pferd batterie heftklammer", "Kaffee am Morgen um 7", "zwölf Zeichen ok"])
def test_gute_passwoerter_angenommen(k, pw):
    assert k.anlegen("erika", pw)


def test_surrogate_sauber_abgewiesen(k):
    k.anlegen("erika", PW)
    with pytest.raises(Abgewiesen):
        k.anmelden("erika", "\ud800" * 12)
    with pytest.raises(Abgewiesen):
        k.anmelden("\ud800", PW)
    with pytest.raises(Regelverstoss):
        k.anlegen("neu", "\ud800" * 12)


def test_surrogat_und_nan_ueber_http(app):
    with client(app) as c:
        r = c.post("/api/anmeldung/lokal", content=b'{"name": "\\ud800", "passwort": "\\ud800\\ud800\\ud800\\ud800\\ud800\\ud800"}',
                   headers={"Content-Type": "application/json"})
        assert r.status_code in (400, 401)
        anmelden(c)
        r = c.put("/api/konten/2", content=b'{"gesperrt": NaN}', headers={"Content-Type": "application/json"})
        assert r.status_code == 400


def test_passwort_unicode_normalisiert(k):
    import unicodedata
    k.anlegen("erika", "pässwörter-lang")
    assert k.anmelden("erika", unicodedata.normalize("NFD", "pässwörter-lang"))


@pytest.mark.skipif(os.name == "nt", reason="Dateirechte nur unter POSIX")
def test_dateirechte(tmp_path):
    k = Konten(tmp_path, Einstellungen())
    i = k.anlegen("erika", PW)
    assert oct(k.nutzer_ordner(i).stat().st_mode & 0o777) == "0o700"
    assert oct((tmp_path / "konten.sqlite").stat().st_mode & 0o777) == "0o600"


def test_ipv6_bremse_je_64():
    assert konten.adresse("2001:db8:1:2::1", None, ()) == konten.adresse("2001:db8:1:2:ffff::9", None, ()) == "2001:db8:1:2::/64"
    assert konten.adresse("2001:db8:1:3::1", None, ()) != konten.adresse("2001:db8:1:2::1", None, ())


def test_scrypt_vorgabe_klein_genug():
    n, r, p = konten.SCRYPT_VORGABE
    assert 2 ** n * r * p <= 2 ** 17 * 8           # kleine Server bleiben bedienbar


def test_gleichzeitige_anmeldungen_warten_statt_429(k, monkeypatch):
    for n in range(6):
        k.anlegen(f"name{n}", PW)
    echt = konten.hashlib.scrypt
    monkeypatch.setattr(konten.hashlib, "scrypt", lambda *a, **kw: (time.sleep(0.2), echt(*a, **kw))[1])
    ergebnis = []
    t = [threading.Thread(target=lambda n=n: ergebnis.append(k.anmelden(f"name{n}", PW))) for n in range(6)]
    for x in t:
        x.start()
    for x in t:
        x.join()
    assert len(ergebnis) == 6


# --- Fälle gegen Verfälschungen des Codes ---

def test_verknuepfen_nur_fuer_das_startende_konto(monkeypatch, env, app, anbieter):
    """Rückruf eines Verknüpfens, den ein anderes Konto im selben Browser abschließt, verknüpft nichts."""
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        r = c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True, "passwort": PW})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        anmelden(c, "max", PW2)
        assert fehler(c.get(pfad, follow_redirects=False)) == "abgemeldet"
    assert app.state.konten.sso_konto(anbieter.url, "sub-erika-0001")[0] is None


def test_einladung_laeuft_ab(monkeypatch, env, app, anbieter, uhr):
    app = mit_sso(monkeypatch, env, anbieter)
    k = app.state.konten
    lena = k.anlegen("lena", None)
    code = k.einladung_anlegen(lena)
    uhr[0] += 7 * 86400 + 1
    assert k.einladung_konto(code) is None
    uhr[0] -= 7 * 86400 + 1
    with client(app) as c:
        r = c.post("/api/anmeldung/oidc/start", json={"einladung": code})
        uhr[0] += 7 * 86400 + 1                                   # läuft ab, während der Browser beim Anbieter ist
        assert fehler(c.get(beim_anbieter(anbieter, r.json()["weiter"]), follow_redirects=False)) == "einladung"


def test_sperre_waehrend_sso_rueckruf(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c, "max", PW2)
        sso(c, anbieter, verknuepfen=True, passwort=PW2)
    k = app.state.konten
    echt = k.sso_konto
    monkeypatch.setattr(k, "sso_konto", lambda *a: (echt(*a), k.sperren(2, True))[0])   # gesperrt nach dem Nachschlagen
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "gesperrt"
        assert c.get("/api/depot").status_code == 401


def test_passwortvergleich_zeitkonstant(k, monkeypatch):
    aufrufe = []
    echt = hmac.compare_digest
    monkeypatch.setattr(konten.hmac, "compare_digest", lambda a, b: aufrufe.append(1) or echt(a, b))
    k.anlegen("erika", PW)
    k.anmelden("erika", PW)
    assert aufrufe


def test_einrichten_pruefung_in_der_transaktion(tmp_path, uhr, monkeypatch):
    k = Konten(tmp_path, Einstellungen())
    code = k.starten()
    Konten(tmp_path, Einstellungen()).anlegen("fremd", PW)           # zwischen Vorprüfung und Schreiben angelegt
    monkeypatch.setattr(k, "anzahl", lambda: 0)
    with pytest.raises(Konflikt):
        k.einrichten(code, "erika", PW)


def test_adresse_bremst_im_web(monkeypatch, env, app):
    monkeypatch.setenv("LOTWISE_PROXY", "10.0.0.2")
    app = neue_app(env)
    with TestClient(app, base_url=BASIS, headers={"Origin": BASIS}, client=("10.0.0.2", 5000)) as c:
        for n in range(konten.BREMSE_ADRESSE):
            c.post("/api/anmeldung/lokal", json={"name": f"n{n}", "passwort": "falsch-falsch-falsch"},
                   headers={"X-Forwarded-For": "1.2.3.4"})
        r = c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": PW}, headers={"X-Forwarded-For": "1.2.3.4"})
        assert r.status_code == 429
        assert c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": PW},
                      headers={"X-Forwarded-For": "5.6.7.8"}).status_code == 200


def test_oidc_antwort_groesse_begrenzt(monkeypatch, env, app, anbieter):
    from lotwise.web import oidc
    anbieter.discovery_aenderung = {"auffuellen": ""}
    rest = oidc.GROESSE + 1 - len(__import__("json").dumps(anbieter.discovery()).encode())
    anbieter.discovery_aenderung = {"auffuellen": "x" * rest}       # gültiges JSON, genau ein Byte zu groß
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        assert c.post("/api/anmeldung/oidc/start", json={}).status_code == 409


def test_geraete_je_konto_begrenzt(k):
    i = k.anlegen("erika", PW)
    erstes = k.geraet_anlegen(i)
    for _ in range(25):
        k.geraet_anlegen(i)
    for _ in range(5):
        with pytest.raises((Abgewiesen, Gebremst)):
            k.anmelden("erika", "falsch-falsch-falsch", "10.0.0.1")
    with pytest.raises(Gebremst):
        k.anmelden("erika", PW, "10.0.0.1", erstes)                   # ältestes Gerät ist vergessen


def test_depot_antwort_vary_cookie(app):
    with client(app) as c:
        anmelden(c)
        r = c.get("/api/depot")
        assert "cookie" in r.headers.get("vary", "").lower()
        r = c.get("/api/depot", headers={"If-None-Match": r.headers["etag"]})       # auch die Antwort 304
        assert r.status_code == 304 and "cookie" in r.headers.get("vary", "").lower()


def test_musternutzer_nur_wenn_server_lokal(tmp_path):
    env = ms.umgebung(tmp_path, entwicklung=True)
    app = erstellen(Konfiguration.aus_umgebung(env))
    s, _, _ = asgi(app, "GET", "/api/einstellungen", client=("127.0.0.1", 1))   # Server-Adresse ist lotwise.muster.test
    assert s == 401

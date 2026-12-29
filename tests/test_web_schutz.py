"""Schutz: Anmeldung, Herkunft, Kopfzeilen, Größen; jeder Fall einzeln, fail-closed."""
import re

import httpx
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise.web.app import Konfiguration, StartFehler, erstellen
from lotwise.web.schutz import OFFEN, Nutzer

BASIS = "https://depot.muster.test"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-src 'none'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, muster=False, basis_url=BASIS)


@pytest.fixture
def app(env):
    return ms.app(env)


@pytest.fixture
def client(app):
    with TestClient(app, base_url=BASIS) as c:
        yield c


@pytest.fixture
def k(env):
    return ms.kopfzeilen(env)


def api_routen(app):
    """Alle APIRoutes, auch in eingebundenen Routern (FastAPI legt sie in _IncludedRouter ab)."""
    stapel, aus = list(app.routes), []
    while stapel:
        r = stapel.pop()
        if isinstance(r, APIRoute):
            aus.append(r)
        elif hasattr(r, "original_router"):
            stapel += r.original_router.routes
    return aus


# --- Start ---

def test_ohne_basisadresse_kein_start(env):
    del env["LOTWISE_BASIS_URL"]
    with pytest.raises(StartFehler):
        Konfiguration.aus_umgebung(env)


def test_vorgaben_ohne_umgebung():
    with pytest.raises(StartFehler):     # keine Annahme über die Adresse
        Konfiguration.aus_umgebung({})


def test_vorgaben_mit_basisadresse():
    k = Konfiguration.aus_umgebung({"LOTWISE_BASIS_URL": "https://depot.example.test/"})
    assert (k.basis_url, k.zeitzone, k.host, k.port, k.entwicklung) == ("https://depot.example.test", "Europe/Berlin", "0.0.0.0", 8000, False)


def test_unbekannte_zeitzone_kein_start(env):
    env["LOTWISE_ZEITZONE"] = "Mond Krater; rm"
    with pytest.raises(StartFehler):
        Konfiguration.aus_umgebung(env)


@pytest.mark.parametrize("aenderung", [{"LOTWISE_HOST": "0.0.0.0"}, {"LOTWISE_HOST": "192.0.2.5"}, {"LOTWISE_PFAD": "/daten"},
                                       {"LOTWISE_PFAD": "/daten/nutzer"}])
def test_entwicklung_nur_lokal_und_ohne_echte_daten(env, aenderung):
    env.update(LOTWISE_ENTWICKLUNG="1", **aenderung)
    with pytest.raises(StartFehler):
        Konfiguration.aus_umgebung(env)


def test_entwicklung_erlaubt_an_127(env):
    env["LOTWISE_ENTWICKLUNG"] = "1"
    assert Konfiguration.aus_umgebung(env).entwicklung


# --- Anmeldung ---

def _ohne(k, *namen):
    return {n: v for n, v in k.items() if n not in namen}


def _ziele(app):
    # /js/app.js und die übrige Hülle sind lesend offen (schutz.HUELLE, tests/test_web_offen.py); schreibend nicht
    ziele = [("GET", "/"), ("GET", "/index.html"), ("POST", "/js/app.js"), ("GET", "/js/app.js.map"), ("GET", "/gibt/es/nicht"), ("GET", "/healthz/"),
             ("GET", "/api/gibt-es-nicht"), ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "//healthz"),
             ("GET", "/anmeldung"), ("GET", "/api/anmeldung"), ("GET", "/x/anmeldung/"), ("POST", "/")]
    for r in api_routen(app):
        pfad = re.sub(r"\{[^}]+\}", "1", r.path)
        ziele += [(m, pfad) for m in r.methods if not pfad.startswith(OFFEN)]
    return [z for z in ziele if z != ("GET", "/healthz")]


def _abgewiesen(r, methode, pfad):
    if pfad.startswith("/api/") or methode not in ("GET", "HEAD"):
        assert (methode, pfad, r.status_code, r.content) == (methode, pfad, 401, b"")
    else:
        assert (methode, pfad, r.status_code, r.headers.get("location"), r.content) == (methode, pfad, 303, "/anmeldung/", b"")


def test_jede_route_ohne_anmeldung_abgewiesen(app, client):
    """Fail-closed: jede registrierte Route, statische Dateien und Unbekanntes; API 401, Seiten zur Anmeldung."""
    ziele = _ziele(app)
    assert len(ziele) > 25
    for methode, pfad in ziele:
        _abgewiesen(client.request(methode, pfad, headers={"Origin": BASIS}, follow_redirects=False), methode, pfad)


def test_ohne_ist_niemand_angemeldet(env):
    """Die ausgelieferte App ohne lotwise.konten: auch mit Test-Kopfzeile nichts."""
    app = erstellen(Konfiguration.aus_umgebung(env))
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        for methode, pfad in _ziele(app):
            _abgewiesen(c.request(methode, pfad, follow_redirects=False), methode, pfad)


@pytest.mark.parametrize("fall", ["kein_nutzer", "wahr", "fremder_ordner", "tiefer_ordner", "ordner_nutzer_selbst",
                                  "leere_id", "punkt_punkt"])
def test_falsche_antwort_der_anmeldung_401(app, env, client, k, fall):
    wurzel = Konfiguration.aus_umgebung(env).pfad / "nutzer"

    def anmeldung(anfrage):
        return {"kein_nutzer": {"id": "muster"}, "wahr": True,
                "fremder_ordner": Nutzer("muster", "m", False, wurzel.parent.parent / "nutzer" / "muster"),
                "tiefer_ordner": Nutzer("muster", "m", False, wurzel / "muster" / "unter"),
                "ordner_nutzer_selbst": Nutzer("muster", "m", False, wurzel),
                "leere_id": Nutzer("", "m", False, wurzel / "muster"),
                "punkt_punkt": Nutzer("muster", "m", False, wurzel / "muster" / ".." / ".." / "x")}[fall]
    app.state.nutzer_aus_anfrage = anmeldung
    r = client.get("/api/einstellungen", headers=k)
    assert (r.status_code, r.content) == (401, b"")


def test_ausnahme_der_anmeldung_ist_ein_fehler_kein_zugang(app, client, k, caplog):
    aufgerufen = []

    def anmeldung(anfrage):
        aufgerufen.append(1)
        raise RuntimeError("Quirinus Zettelmeyer")
    app.state.nutzer_aus_anfrage = anmeldung
    for methode, pfad in (("GET", "/api/einstellungen"), ("PUT", "/api/einstellungen"), ("GET", "/")):
        r = client.request(methode, pfad, headers=k, follow_redirects=False)
        assert r.status_code == 503 and "location" not in r.headers and "Zettelmeyer" not in r.text + caplog.text
    assert len(aufgerufen) == 3


def test_mit_anmeldung_200(client, k):
    assert client.get("/api/einstellungen", headers=k).status_code == 200


def test_unbekannter_testnutzer_401(client, k):
    assert client.get("/api/einstellungen", headers={**k, "X-Test-Nutzer": "fremd"}).status_code == 401


def test_healthz_ohne_anmeldung(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


@pytest.mark.parametrize("methode", ["HEAD", "POST", "PUT", "DELETE", "OPTIONS"])
def test_healthz_nur_get_ohne_anmeldung(client, methode):
    r = client.request(methode, "/healthz", headers={"Origin": BASIS}, follow_redirects=False)
    assert r.status_code == (303 if methode == "HEAD" else 401)


@pytest.mark.parametrize("pfad", ["/anmeldung/", "/anmeldung/seite.css", "/api/anmeldung/lokal", "/api/anmeldung/oidc/rueckruf"])
def test_anmeldepfade_offen(client, pfad):
    """Ohne Anmeldung erreichbar (Anmelderouten), schreibend aber nur mit passendem Origin."""
    r = client.get(pfad, follow_redirects=False)
    assert r.status_code not in (401, 303) and "location" not in r.headers
    assert client.post(pfad, json={}).status_code == 403                    # ohne Origin auch hier nicht
    r = client.post(pfad, json={}, headers={"Origin": BASIS})
    assert r.status_code != 403 and not (r.status_code == 401 and r.content == b"")


def test_anmeldepfade_haben_keinen_nutzer(app, client, k):
    """Eine Route unter den offenen Pfaden kommt nie an Nutzerdaten, auch wenn sie es versucht."""
    from fastapi import Depends
    from lotwise.web.app import lesend

    @app.get("/api/anmeldung/test")
    def probe(con=Depends(lesend)):
        return {"datenstand": 0}
    app.router.routes.insert(0, app.router.routes.pop())      # vor die Oberfläche (Mount auf /)
    assert client.get("/api/anmeldung/test", headers=k).status_code == 401


def test_keine_api_doku(client, k):
    for pfad in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(pfad, headers=k).status_code == 404


# --- Herkunft (CSRF) ---

@pytest.mark.parametrize("herkunft, erwartet", [
    ({}, 403),
    ({"Origin": "https://andere.muster.test"}, 403),
    ({"Origin": "null"}, 403),
    ({"Origin": BASIS + ".boese.test"}, 403),
    ({"Origin": "http://depot.muster.test"}, 403),
    ({"Sec-Fetch-Site": "same-site"}, 403),
    ({"Sec-Fetch-Site": "cross-site"}, 403),
    ({"Sec-Fetch-Site": "none"}, 403),
    ({"Origin": "https://andere.muster.test", "Sec-Fetch-Site": "same-origin"}, 403),
    ({"Origin": BASIS}, 200),
    ({"Sec-Fetch-Site": "same-origin"}, 200),
])
def test_schreiben_nur_aus_der_eigenen_herkunft(client, k, herkunft, erwartet):
    r = client.put("/api/einstellungen", headers={**_ohne(k, "Origin"), **herkunft}, json={"einstellungen": {"verbrauchsfolge": "fifo"}})
    assert r.status_code == erwartet
    if erwartet == 403:
        assert r.content == b""


@pytest.mark.parametrize("typ", ["text/plain", "application/x-www-form-urlencoded", "text/json", ""])
def test_schreiben_nur_json_oder_multipart(client, k, typ):
    r = client.put("/api/einstellungen", headers={**k, "Content-Type": typ}, content=b'{"einstellungen": {"verbrauchsfolge": "fifo"}}')
    assert r.status_code == 415


def test_json_mit_zeichensatz_erlaubt(client, k):
    r = client.put("/api/einstellungen", headers={**k, "Content-Type": "application/json; charset=utf-8"},
                   content=b'{"einstellungen": {"verbrauchsfolge": "fifo"}}')
    assert r.status_code == 200


def test_loeschen_ohne_inhalt_braucht_keinen_typ(client, k):
    r = client.delete("/api/buchungen/999", headers=k)
    assert r.status_code == 404


# --- Größen ---

def test_zu_grosses_json_413(client, k):
    r = client.put("/api/einstellungen", headers={**k, "Content-Type": "application/json"}, content=b'{"x": "' + b"a" * (1024 * 1024) + b'"}')
    assert r.status_code == 413


def test_zu_grosses_json_ohne_laenge_413(client, k):
    def stuecke():
        yield b'{"x": "'
        for _ in range(300):
            yield b"a" * 4096
        yield b'"}'
    r = client.put("/api/einstellungen", headers={**k, "Content-Type": "application/json"}, content=stuecke())
    assert r.status_code == 413


def test_falsche_laenge_400(client, k):
    r = client.put("/api/einstellungen", headers={**k, "Content-Type": "application/json", "Content-Length": "abc"}, content=b"{}")
    assert r.status_code in (400, 413)


def test_multipart_darf_groesser_sein(client, k):
    r = client.post("/api/gibt-es-nicht", headers=k, files={"dateien": ("a.pdf", b"%PDF-" + b"0" * (3 * 1024 * 1024))})
    assert r.status_code in (404, 405)                          # 405: Oberfläche (Mount auf /) nimmt kein POST


# --- Kopfzeilen ---

def _kopf_ok(r, api):
    h = r.headers
    assert h["content-security-policy"] == CSP
    assert h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "same-origin"
    assert h["cross-origin-opener-policy"] == "same-origin"
    assert h["cross-origin-resource-policy"] == "same-origin"
    assert h["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert "x-frame-options" not in h
    assert "access-control-allow-origin" not in h
    if api:
        assert h["cache-control"] == "no-store"


def test_kopfzeilen_auf_jeder_antwort(client, k):
    _kopf_ok(client.get("/api/einstellungen", headers=k), True)
    _kopf_ok(client.get("/api/einstellungen"), True)                       # 401
    _kopf_ok(client.get("/", follow_redirects=False), False)               # 303
    _kopf_ok(client.put("/api/einstellungen", headers=_ohne(k, "Origin"), json={}), True)   # 403
    _kopf_ok(client.get("/api/gibt-es-nicht", headers=k), True)            # 404
    _kopf_ok(client.get("/healthz"), False)
    _kopf_ok(client.get("/", headers=k), False)
    _kopf_ok(client.put("/api/einstellungen", headers={**k, "Content-Type": "application/json"},
                        content=b"{" + b" " * (2 * 1024 * 1024) + b"}"), True)   # 413


@pytest.mark.parametrize("basis,wert,kopf", [
    (BASIS, "", "max-age=31536000"),
    (BASIS, "unterdomains", "max-age=31536000; includeSubDomains"),
    (BASIS, "aus", None),
    ("http://depot.muster.test", "", None),
    ("http://depot.muster.test", "unterdomains", None),
])
def test_hsts_nur_mit_https_und_abstellbar(env, basis, wert, kopf):
    with TestClient(ms.app({**env, "LOTWISE_BASIS_URL": basis, "LOTWISE_HSTS": wert}), base_url=basis) as c:
        for pfad in ("/healthz", "/api/einstellungen", "/"):
            assert c.get(pfad, follow_redirects=False).headers.get("strict-transport-security") == kopf, pfad


def test_hsts_unbekannter_wert_bricht_den_start_ab(env):
    from lotwise.web.app import Konfiguration, StartFehler
    with pytest.raises(StartFehler, match="LOTWISE_HSTS"):
        Konfiguration.aus_umgebung({**env, "LOTWISE_HSTS": "vielleicht"})


def test_kein_cors(client, k):
    r = client.options("/api/einstellungen", headers={**k, "Access-Control-Request-Method": "PUT"})
    assert "access-control-allow-origin" not in r.headers


# --- Entwicklungsschalter ---

def test_entwicklung_im_testclient_bleibt_geschlossen(env):
    """Der Schalter wirkt nur, wenn der Server wirklich an 127.0.0.1 hängt und der Aufruf von dort kommt."""
    env["LOTWISE_ENTWICKLUNG"] = "1"
    with TestClient(ms.app(env), base_url="http://127.0.0.1") as c:
        assert c.get("/api/einstellungen").status_code == 401


def test_entwicklung_am_echten_server(tmp_path):
    env = ms.umgebung(tmp_path, entwicklung=True)
    with ms.laufender_server(env) as url:
        assert httpx.get(url + "/api/einstellungen").status_code == 200
        s = httpx.get(url + "/api/status").json()
        assert s["muster"] is True and s["entwicklung"] is True
        assert httpx.put(url + "/api/einstellungen", json={"einstellungen": {"verbrauchsfolge": "fifo"}}).status_code == 403
        assert httpx.put(url + "/api/einstellungen", json={"einstellungen": {"verbrauchsfolge": "fifo"}},
                         headers={"Origin": env["LOTWISE_BASIS_URL"]}).status_code == 200


def test_ohne_entwicklung_am_echten_server_geschlossen(tmp_path):
    env = ms.umgebung(tmp_path, muster=False)
    with ms.laufender_server(env) as url:
        r = httpx.get(url + "/api/einstellungen")
        assert r.status_code == 401
        assert "server" not in r.headers
        assert httpx.get(url + "/api/einstellungen", headers=ms.kopfzeilen(env, False)).status_code == 200


# --- Cookies ---

@pytest.mark.parametrize("kopf, gelesen", [
    ([b"a=1; lotwise=gut"], {"a": "1", "lotwise": "gut"}),
    ([b"lotwise=gut;a=1"], {"a": "1", "lotwise": "gut"}),
    ([b"lotwise=gut", b"a=1"], {"a": "1", "lotwise": "gut"}),                    # zwei Kopfzeilen wie eine
    ([b'lotwise="gut"'], {"lotwise": "gut"}),
    ([b"lotwise=a=b"], {"lotwise": "a=b"}),
    ([b"lotwise=alt; lotwise=neu"], {"lotwise": "neu"}),
    ([b"Lotwise=x"], {"Lotwise": "x"}),
    *(([b"lotwise=gut; " + vor + b"lotwise" + nach + b"=x"], {"lotwise": "gut"}) for vor, nach in
      ((b"\xa0", b""), (b"\x85", b""), (b"\x1f", b""), (b"\t", b""), (b"", b"\xa0"), (b"", b"\x85"), (b"", b" "), (b"", b"\t"), (b'"', b'"'), (b"=", b""))),
    ([b"\xa0lotwise=x"], {}), ([b"lotwise"], {}), ([b""], {}), ([b"lotwise=gut", b"\xa0lotwise=x"], {"lotwise": "gut"}),
])
def test_cookies_nur_mit_genauem_namen(app, kopf, gelesen):
    """Was der Schutz an Anmeldung und Routen weitergibt: nur Cookies, deren Name genau so in der Anfrage steht."""
    import asyncio
    from starlette.requests import Request
    gesehen = []

    async def dahinter(scope, receive, send):
        gesehen.append(Request(scope).cookies)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def nichts(*_):
        return {"type": "http.request", "body": b"", "more_body": False}
    for pfad in ("/anmeldung/", "/api/anmeldung/zustand", "/app.css", "/healthz"):
        scope = {"type": "http", "method": "GET", "path": pfad, "raw_path": pfad.encode(), "query_string": b"", "client": ("10.0.0.9", 1),
                 "server": ("10.0.0.3", 8000), "headers": [(b"host", b"depot.muster.test"), *((b"cookie", w) for w in kopf)]}
        asyncio.run(app.state.schutz(scope, nichts, nichts, dahinter))
    assert gesehen == [gelesen] * 4

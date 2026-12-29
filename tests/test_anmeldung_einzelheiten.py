"""Anmeldung im Einzelnen: SSO-Vorgänge ohne Speicher auf dem Server (signiertes Cookie), Verlauf der
Zugangsänderungen je Konto, Hinweise immer bestätigbar, X-Forwarded-For in mehreren Kopfzeilen, Warnung ohne Proxy."""
import base64
import json
import logging
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from lotwise import konten
from lotwise.konten import Einstellungen, Konten
from tests.oidc_anbieter import Anbieter
from tests.test_anmeldung_oidc import beim_anbieter, fehler, sso
from tests.test_anmeldung_angriffe import asgi
from tests.test_anmeldung_web import BASIS, PW, anmelden, client, neue_app, umgebung

PW2 = "max-passwort-123"
KEKS = "__Host-lotwise-oidc"


@pytest.fixture(autouse=True)
def schnell(monkeypatch):
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))
    for name in [n for n in os.environ if n.startswith("LOTWISE_")]:
        monkeypatch.delenv(name)


@pytest.fixture
def env(tmp_path):
    e = umgebung(tmp_path / "daten")
    k = Konten(Path(e["LOTWISE_PFAD"]), Einstellungen())
    k.anlegen("erika", PW, verwalter=True)
    k.anlegen("max", PW2)
    return e


@pytest.fixture
def anbieter(tmp_path):
    with Anbieter(tmp_path / "anbieter") as a:
        yield a


def mit_sso(monkeypatch, env, a, **mehr):
    for n, w in a.umgebung(BASIS, **mehr).items():
        monkeypatch.setenv(n, w)
    return neue_app(env)


def verlauf(c):
    return [(v["art"], v["durch"]) for v in c.get("/api/konto").json()["verlauf"]]


def start(app, ip):
    return asgi(app, "POST", "/api/anmeldung/oidc/start", [("Origin", BASIS), ("Content-Type", "application/json")], b"{}",
                client=(ip, 1))[0]


# --- 1. keine offenen Vorgänge auf dem Server ---

def test_viele_starts_sperren_niemanden(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        sso(c, anbieter, verknuepfen=True, passwort=PW)
    status = [start(app, f"10.0.0.{i // 25 + 1}") for i in range(150)]
    assert status.count(200) >= 100
    assert start(app, "10.9.9.9") == 200
    with client(app) as c:
        assert fehler(sso(c, anbieter)) is None and c.get("/api/konto").json()["konto"]["name"] == "erika"
    with app.state.konten.transaktion() as con:
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'oidc_ablauf'").fetchone()


def test_vorgang_im_host_cookie(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        r = c.post("/api/anmeldung/oidc/start", json={})
        [keks] = [h for h in r.headers.get_list("set-cookie") if h.startswith(KEKS + "=")]
        teile = {t.strip().split("=")[0].lower(): t.strip() for t in keks.split(";")}
        assert "httponly" in teile and "secure" in teile and teile["samesite"].lower() == "samesite=lax"
        assert teile["path"] == "Path=/" and "domain" not in teile     # __Host-: keine Subdomain kann es setzen
        assert "max-age=600" in keks.lower()


def _verfaelscht(c, **aenderung):
    wert = c.cookies.get(KEKS)
    inhalt, sig = wert.rsplit(".", 1)
    d = json.loads(base64.urlsafe_b64decode(inhalt + "=" * (-len(inhalt) % 4)))
    d.update(aenderung)
    neu = base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=") + "." + sig
    c.cookies.set(KEKS, neu, domain=urlsplit(BASIS).hostname, path="/")


@pytest.mark.parametrize("aenderung", [{"zweck": "einladung"}, {"konto": 2}, {"bis": 4_000_000_000}, {"nonce": "x"}])
def test_cookie_nicht_uebertragbar(monkeypatch, env, anbieter, aenderung):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        r = c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True, "passwort": PW})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        _verfaelscht(c, **aenderung)
        assert fehler(c.get(pfad, follow_redirects=False)) == "state"
    assert not app.state.konten.verknuepfungen(1)


def test_verknuepfen_nach_passwortwechsel_ungueltig(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        r = c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True, "passwort": PW})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        assert c.put("/api/konto/passwort", json={"alt": PW, "neu": "ganz-neues-wort-7"}).status_code == 200
        assert fehler(c.get(pfad, follow_redirects=False)) == "abgemeldet"
    assert not app.state.konten.verknuepfungen(1)


def test_verknuepfen_nur_in_derselben_sitzung(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        r = c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True, "passwort": PW})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        anmelden(c)                                         # neue Sitzung desselben Kontos
        assert fehler(c.get(pfad, follow_redirects=False)) == "abgemeldet"


def test_abgelaufener_vorgang(monkeypatch, env, anbieter):
    from lotwise.web import oidc
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        r = c.post("/api/anmeldung/oidc/start", json={})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        keks = c.cookies.get(KEKS)
        echt = oidc.time.time
        monkeypatch.setattr(oidc.time, "time", lambda: echt() + oidc.ABLAUF + 1)
        c.cookies.clear()                              # ein Browser hielte sich an Max-Age; der Server prüft trotzdem selbst
        assert fehler(c.get(pfad, headers={"Cookie": f"{KEKS}={keks}"}, follow_redirects=False)) == "state"


# --- 2. Verlauf ---

def test_verlauf_nach_zuruecksetzen(env):
    app = neue_app(env)
    with client(app) as v:
        anmelden(v)
        v.put("/api/konten/2", json={"passwort": "vom-verwalter-1"})
        v.put("/api/konten/2", json={"gesperrt": True})
        v.put("/api/konten/2", json={"gesperrt": False})
    with client(app) as m:
        anmelden(m, "max", "vom-verwalter-1")
        m.put("/api/konto/passwort", json={"alt": "vom-verwalter-1", "neu": "maxens-eigenes-wort"})
        m.delete("/api/konto/hinweise")
        assert verlauf(m)[:4] == [("passwort_geaendert", "selbst"), ("entsperrt", "verwalter"), ("gesperrt", "verwalter"),
                                 ("passwort_zurueckgesetzt", "verwalter")]
        assert set(m.get("/api/konto").json()["verlauf"][0]) == {"art", "durch", "zeit"}
        for methode in ("DELETE", "PUT", "POST"):
            assert m.request(methode, "/api/konto/verlauf", json={}).status_code in (404, 405)
        assert len(verlauf(m)) >= 4


def test_verlauf_einladung_und_sso(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    k = app.state.konten
    with client(app) as v:
        anmelden(v)
        lena = v.post("/api/konten", json={"name": "lena"}).json()["konto"]["id"]
        code = v.post(f"/api/konten/{lena}/einladung").json()["einladung"]["link"].split("einladung=")[1]
    with client(app) as o:
        assert fehler(sso(o, anbieter, einladung=code)) is None
        assert verlauf(o) == [("sso_verknuepft", "einladung"), ("einladung_eingeloest", "einladung"),
                              ("einladung_erzeugt", "verwalter")]
        vid = o.get("/api/konto").json()["verknuepfungen"][0]["id"]
    k.passwort_setzen(lena, "lenas-wort-vom-chef", durch="verwalter")
    with client(app) as o:
        anmelden(o, "lena", "lenas-wort-vom-chef")
        assert o.request("DELETE", f"/api/konto/sso/{vid}", json={"passwort": "lenas-wort-vom-chef"}).status_code == 200
        assert verlauf(o)[0] == ("sso_geloest", "selbst")


def test_verlauf_je_art_hoechstens_50_und_verwalter_bleibt(env):
    k = Konten(Path(env["LOTWISE_PFAD"]), Einstellungen())
    k.passwort_setzen(2, "vom-verwalter-gesetzt", durch="verwalter")
    for n in range(120):
        k.setzen(2, gesperrt=n % 2 == 0)
    arten = [v["art"] for v in k.verlauf(2)]
    assert arten.count("gesperrt") == arten.count("entsperrt") == 50
    assert ("passwort_zurueckgesetzt", "verwalter") in [(v["art"], v["durch"]) for v in k.verlauf(2)]


def test_verlauf_nur_echte_aenderungen(env):
    k = Konten(Path(env["LOTWISE_PFAD"]), Einstellungen())
    sperren = lambda: [v["art"] for v in k.verlauf(2) if v["art"] in ("gesperrt", "entsperrt")]
    for _ in range(5):
        k.setzen(2, gesperrt=False)
    assert sperren() == []
    k.setzen(2, gesperrt=True)
    k.setzen(2, gesperrt=True)
    assert sperren() == ["gesperrt"]


# --- Cookie von einer Subdomain, http, Kennung des Passworts ---

def test_untergeschobenes_cookie_einer_subdomain_zaehlt_nicht(monkeypatch, env, anbieter):
    """Eine Subdomain kann ein Cookie mit Pfad oder __Secure- setzen, aber kein __Host-: das liest Lotwise nicht."""
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as angreifer:
        r = angreifer.post("/api/anmeldung/oidc/start", json={})
        keks = angreifer.cookies.get(KEKS)
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
    with client(app) as opfer:
        for name in ("__Secure-lotwise-oidc", "lotwise-oidc"):
            opfer.cookies.set(name, keks, domain="lotwise.muster.test", path="/api/anmeldung/oidc/rueckruf")
        assert fehler(opfer.get(pfad, follow_redirects=False)) == "state"


@pytest.mark.parametrize("zeichen", [b"\xa0", b"\x85"])
def test_cookies_mit_fast_gleichem_namen_zaehlen_nicht(monkeypatch, env, anbieter, zeichen):
    """Sitzung und SSO-Vorgang gelten nur mit genau ihrem Namen."""
    app = mit_sso(monkeypatch, env, anbieter)
    sitzung = "__Host-lotwise"
    with client(app) as erika, client(app) as max_:
        anmelden(erika)
        anmelden(max_, "max", PW2)
        r = max_.post("/api/anmeldung/oidc/start", json={"verknuepfen": True, "passwort": PW2})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        eigen = f"{sitzung}={erika.cookies.get(sitzung)}".encode()
        fremd = [zeichen + f"{n}={max_.cookies.get(n)}".encode() for n in (sitzung, KEKS)]

    def holen(ort, *kekse):                       # der Testclient kodierte die Bytes sonst um
        async def mit_keksen(scope, receive, send):
            await app({**scope, "headers": [*scope["headers"], (b"cookie", b"; ".join(kekse))]}, receive, send)
        return TestClient(mit_keksen, base_url=BASIS).get(ort, follow_redirects=False)
    assert holen("/api/konto", *fremd).status_code == 401
    assert holen("/api/anmeldung/zustand", *fremd).json()["angemeldet"] is False
    for kekse in ([eigen, *fremd], [*fremd, eigen]):
        assert holen("/api/konto", *kekse).json()["konto"]["name"] == "erika"
    assert fehler(holen(pfad, *fremd)) == "state"
    assert fehler(holen(pfad, eigen, *fremd)) == "state"
    assert not app.state.konten.verknuepfungen(1) and not app.state.konten.verknuepfungen(2)


def test_sso_ohne_https_nur_auf_localhost(monkeypatch, tmp_path, anbieter):
    from lotwise.web.app import StartFehler
    for basis in ("http://lotwise.muster.test", "http://192.0.2.5:8000"):
        env = umgebung(tmp_path / basis.split("//")[1].replace(":", "_"), basis=basis)
        for n, w in anbieter.umgebung(basis).items():
            monkeypatch.setenv(n, w)
        with pytest.raises(StartFehler) as e:
            neue_app(env)
        assert "https" in str(e.value)
    env = umgebung(tmp_path / "lokal", basis="http://127.0.0.1:8000")
    assert neue_app(env).state.oidc is not None


def test_kennung_des_passworts_nicht_offline_pruefbar(env):
    import hashlib
    k = Konten(Path(env["LOTWISE_PFAD"]), Einstellungen())
    h = k._hash(1)
    kennung = k.pw_kennung(1)
    assert hashlib.sha256(h.encode()).hexdigest()[:16] not in kennung and h not in kennung
    with k.transaktion() as con:                      # anderer Serverschlüssel: andere Kennung
        con.execute("UPDATE einstellung SET wert = ? WHERE name = 'oidc_schluessel'", ("00" * 32,))
    assert k.pw_kennung(1) != kennung


# --- 3. Hinweise immer bestätigbar ---

def test_inhaber_bestaetigt_hinweis_immer(env):
    app = neue_app(env)
    with client(app) as v:
        anmelden(v)
        v.put("/api/konten/2", json={"passwort": "vom-verwalter-2"})
    with client(app) as m:
        anmelden(m, "max", "vom-verwalter-2")
        assert m.delete("/api/konto/hinweise").json()["hinweise"] == []
        assert ("passwort_zurueckgesetzt", "verwalter") in verlauf(m)       # die Spur bleibt


# --- X-Forwarded-For ---

def test_zwei_xff_kopfzeilen_wie_eine():
    proxy = konten.netze("172.18.0.2")
    assert konten.adresse("172.18.0.2", ["1.1.1.1", "203.0.113.9"], proxy) == "203.0.113.9"
    assert konten.adresse("172.18.0.2", ["1.1.1.1, 2.2.2.2", "203.0.113.9"], proxy) == "203.0.113.9"


def test_warnung_xff_ohne_proxy_einmal(env, caplog):
    app = neue_app(env)
    kopf = [("Origin", BASIS), ("Content-Type", "application/json"), ("X-Forwarded-For", "203.0.113.5")]
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            asgi(app, "POST", "/api/anmeldung/lokal", kopf, b'{"name": "x", "passwort": "falsch-falsch-falsch"}',
                 client=("172.18.0.2", 1))
    assert sum("LOTWISE_PROXY" in r.getMessage() for r in caplog.records) == 1

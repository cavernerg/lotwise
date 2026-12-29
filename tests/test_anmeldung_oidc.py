"""SSO über OIDC gegen den gefälschten Anbieter (tests/oidc_anbieter.py, HTTPS mit Test-CA): Anmelden, Verknüpfen,
Einladung, automatisches Anlegen und alle Angriffe aus dem Plan (state, nonce, aud, iss, abgelaufen, Code-Wiederverwendung,
fremdes Konto mit gleicher Mail, fremder Browser, Zertifikat)."""
import io
import logging
import ssl
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import konten
from lotwise.web import oidc
from lotwise.web.app import Konfiguration, StartFehler, erstellen
from tests.oidc_anbieter import Anbieter

BASIS = "https://lotwise.muster.test"
PW = "erika-passwort-1"
RUECKRUF = BASIS + "/api/anmeldung/oidc/rueckruf"


@pytest.fixture(autouse=True)
def schnell(monkeypatch):
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))
    for name in [n for n in __import__("os").environ if n.startswith("LOTWISE_")]:
        monkeypatch.delenv(name)


@pytest.fixture
def anbieter(tmp_path):
    with Anbieter(tmp_path) as a:
        yield a


@pytest.fixture
def daten(tmp_path):
    d = tmp_path / "daten"
    d.mkdir()
    k = konten.Konten(d, konten.Einstellungen())
    k.anlegen("erika", PW, verwalter=True)
    k.anlegen("max", "max-passwort-123")
    return d


def umgebung(daten):
    return {"LOTWISE_PFAD": str(daten), "LOTWISE_BASIS_URL": BASIS, "LOTWISE_HOST": "127.0.0.1", "LOTWISE_PORT": str(ms.freier_port()),
            "LOTWISE_VERSION": "test"}


def bauen(monkeypatch, daten, anbieter, **mehr):
    for n, w in anbieter.umgebung(BASIS, **mehr).items():
        monkeypatch.setenv(n, w)
    return erstellen(Konfiguration.aus_umgebung(umgebung(daten)))


@pytest.fixture
def app(monkeypatch, daten, anbieter):
    return bauen(monkeypatch, daten, anbieter)


def client(app):
    return TestClient(app, base_url=BASIS, headers={"Origin": BASIS})


def anmelden(c, name="erika", pw=PW):
    assert c.post("/api/anmeldung/lokal", json={"name": name, "passwort": pw}).status_code == 200


def beim_anbieter(anbieter, weiter):
    """Der Browser beim Anbieter: gibt die Rücksprung-Adresse (Pfad mit Query) zurück."""
    r = httpx.get(weiter, verify=ssl.create_default_context(cafile=str(anbieter.ca_datei)), follow_redirects=False)
    assert r.status_code == 302, r.text
    ort = r.headers["location"]
    assert ort.startswith(RUECKRUF + "?")
    return ort.removeprefix(BASIS)


def sso(c, anbieter, **start):
    r = c.post("/api/anmeldung/oidc/start", json=start)
    assert r.status_code == 200, r.text
    return c.get(beim_anbieter(anbieter, r.json()["weiter"]), follow_redirects=False)


def fehler(r):
    assert r.status_code == 303
    ort = r.headers["location"]
    return parse_qs(urlsplit(ort).query).get("fehler", [None])[0] if ort.startswith("/anmeldung/") else None


def verknuepft(app, anbieter):
    """erika verknüpft ihr SSO selbst unter „Mein Konto“."""
    with client(app) as c:
        anmelden(c)
        r = sso(c, anbieter, verknuepfen=True, passwort=PW, ziel="/#konto")
        assert (r.status_code, r.headers["location"]) == (303, "/#konto")
        assert c.get("/api/konto").json()["konto"]["sso"] is True


# --- Einstellungen ---

@pytest.mark.parametrize("aenderung", [
    {"LOTWISE_OIDC_ANBIETER": "http://127.0.0.1:1"}, {"LOTWISE_OIDC_CLIENT_ID": ""}, {"LOTWISE_OIDC_CLIENT_AUTH": "none"},
    {"LOTWISE_OIDC_SECRET_DATEI": "x"}, {"LOTWISE_OIDC_SECRET": ""}, {"LOTWISE_OIDC_CA_DATEI": "fehlt.pem"},
    {"LOTWISE_OIDC_ANBIETER": ""},
])
def test_falsche_einstellung_bricht_start_ab(monkeypatch, daten, anbieter, aenderung):
    with pytest.raises(StartFehler) as e:
        bauen(monkeypatch, daten, anbieter, **aenderung)
    assert "test-geheimnis" not in str(e.value)


def test_falsche_client_anmeldung(monkeypatch, daten, anbieter):
    app = bauen(monkeypatch, daten, anbieter, LOTWISE_OIDC_CLIENT_AUTH="client_secret_post")    # Anbieter erwartet basic
    with client(app) as c:
        anmelden(c)
        assert fehler(sso(c, anbieter, verknuepfen=True, passwort=PW)) == "sso"


def test_secret_aus_datei(monkeypatch, daten, anbieter, tmp_path):
    datei = tmp_path / "secret"
    datei.write_text("test-geheimnis-nur-fuer-tests\n")
    monkeypatch.setenv("LOTWISE_OIDC_SECRET_DATEI", str(datei))
    env = {k: v for k, v in anbieter.umgebung(BASIS).items() if k != "LOTWISE_OIDC_SECRET"}
    for n, w in env.items():
        monkeypatch.setenv(n, w)
    app = erstellen(Konfiguration.aus_umgebung(umgebung(daten)))
    verknuepft(app, anbieter)


def test_ohne_oidc_kein_sso(monkeypatch, daten):
    app = erstellen(Konfiguration.aus_umgebung(umgebung(daten)))
    with client(app) as c:
        assert c.get("/api/anmeldung/zustand").json()["sso"] is None
        assert c.post("/api/anmeldung/oidc/start", json={}).status_code == 404


# --- Ablauf ---

def test_anfrage_beim_anbieter(app, anbieter):
    with client(app) as c:
        assert c.get("/api/anmeldung/zustand").json()["sso"] == {"name": "Test-SSO"}
        r = c.post("/api/anmeldung/oidc/start", json={})
        q = {k: v[0] for k, v in parse_qs(urlsplit(r.json()["weiter"]).query).items()}
        assert r.json()["weiter"].startswith(anbieter.url + "/authorize?")
        assert q["redirect_uri"] == RUECKRUF and q["code_challenge_method"] == "S256" and q["response_type"] == "code"
        assert q["scope"].split()[0] == "openid" and len(q["state"]) >= 43 and len(q["nonce"]) >= 43
        bindung = [h for h in r.headers.get_list("set-cookie") if h.startswith("__Host-lotwise-oidc=")]
        assert bindung and "httponly" in bindung[0].lower() and "secure" in bindung[0].lower()
        c.post("/api/anmeldung/oidc/start", json={})
    assert [x["pfad"] for x in anbieter.anfragen].count("/.well-known/openid-configuration") == 1   # Zwischenspeicher


@pytest.mark.parametrize("auth", ["client_secret_basic", "client_secret_post"])
def test_verknuepfen_und_anmelden(monkeypatch, daten, anbieter, auth):
    anbieter.auth = auth
    app = bauen(monkeypatch, daten, anbieter)
    verknuepft(app, anbieter)
    with client(app) as c:
        r = sso(c, anbieter, ziel="/#papiere")
        assert (r.status_code, r.headers["location"]) == (303, "/#papiere")
        assert c.get("/api/konto").json()["konto"]["name"] == "erika"
        assert [s["art"] for s in c.get("/api/konto").json()["sitzungen"] if s["aktuell"]] == ["sso"]
    token = [x for x in anbieter.anfragen if x["pfad"] == "/token"]
    if anbieter.auth == "client_secret_basic":
        assert all(x["auth"].startswith("Basic ") and "client_secret" not in x["form"] for x in token)
    else:
        assert all(x["auth"] is None and x["form"]["client_secret"] for x in token)
    assert all(x["form"]["code_verifier"] for x in token)


def test_offenes_ziel_wird_startseite(app, anbieter):
    verknuepft(app, anbieter)
    with client(app) as c:
        assert sso(c, anbieter, ziel="//boese.test").headers["location"] == "/"


def test_unbekanntes_sso_kein_konto(app, anbieter):
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "kein_konto"
        assert c.get("/api/depot").status_code == 401


def test_gleiche_mail_und_name_reichen_nie(app, anbieter):
    """Fremdes Konto beim Anbieter mit gleicher Mail und gleichem Namen wie erika: kommt nicht in erikas Konto."""
    verknuepft(app, anbieter)
    anbieter.nutzer = {**anbieter.nutzer, "sub": "sub-angreifer-9999"}
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "kein_konto"
        assert c.get("/api/depot").status_code == 401


def test_sso_schon_bei_anderem_konto(app, anbieter):
    verknuepft(app, anbieter)
    with client(app) as c:
        anmelden(c, "max", "max-passwort-123")
        assert fehler(sso(c, anbieter, verknuepfen=True, passwort="max-passwort-123")) == "sso_vergeben"
        assert c.get("/api/konto").json()["konto"]["sso"] is False


def test_verknuepfen_nur_angemeldet(app, anbieter):
    with client(app) as c:
        assert c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True}).status_code == 401


def test_verknuepfen_nach_abmelden_im_ablauf(app, anbieter):
    with client(app) as c:
        anmelden(c)
        r = c.post("/api/anmeldung/oidc/start", json={"verknuepfen": True, "passwort": PW})
        c.post("/api/anmeldung/abmelden")
        assert fehler(c.get(beim_anbieter(anbieter, r.json()["weiter"]), follow_redirects=False)) == "abgemeldet"
    assert konten.Konten(Path(app.state.konfig.pfad), konten.Einstellungen()).sso_konto(anbieter.url, "sub-erika-0001")[0] is None


def test_gesperrt_kein_sso(app, anbieter):
    verknuepft(app, anbieter)
    app.state.konten.setzen(2, verwalter=True)
    app.state.konten.sperren(1, True)
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "gesperrt"


def test_einladung(app, anbieter):
    with client(app) as verwalter:
        anmelden(verwalter)
        lena = verwalter.post("/api/konten", json={"name": "lena"}).json()["konto"]["id"]
        link = verwalter.post(f"/api/konten/{lena}/einladung").json()["einladung"]["link"]
        assert verwalter.get("/api/konten").json()["konten"][2]["einladung_offen"] is True
    code = parse_qs(urlsplit(link).fragment)["einladung"][0]
    assert link.startswith(BASIS + "/anmeldung/#einladung=")
    with client(app) as c:
        r = sso(c, anbieter, einladung=code)
        assert r.headers["location"] == "/"
        assert c.get("/api/konto").json()["konto"]["name"] == "lena"
    with client(app) as c:
        assert c.post("/api/anmeldung/oidc/start", json={"einladung": code}).status_code == 404   # verbraucht
        assert sso(c, anbieter).headers["location"] == "/"                # jetzt verknüpft: normale SSO-Anmeldung
        assert c.get("/api/konto").json()["konto"]["name"] == "lena"


def test_einladung_falsch(app):
    with client(app) as c:
        assert c.post("/api/anmeldung/oidc/start", json={"einladung": "x" * 43}).status_code == 404


def test_automatisch_anlegen_nur_mit_gruppe(monkeypatch, daten, anbieter):
    app = bauen(monkeypatch, daten, anbieter, LOTWISE_OIDC_GRUPPE="lotwise")
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "kein_konto"                 # Gruppe familie passt nicht
    anbieter.nutzer = {**anbieter.nutzer, "groups": ["familie", "lotwise"]}
    with client(app) as c:
        assert sso(c, anbieter).headers["location"] == "/"
        k = c.get("/api/konto").json()["konto"]
        assert k["name"] == "erika 2" and k["id"] == 3 and not k["verwalter"] and not k["lokal"]   # nie mit erika verschmolzen
    q = [x for x in anbieter.anfragen if x["pfad"] == "/authorize"][-1]["query"]
    assert "groups" in q["scope"].split()


def test_userinfo_mit_fremdem_sub(monkeypatch, daten, anbieter):
    app = bauen(monkeypatch, daten, anbieter, LOTWISE_OIDC_GRUPPE="familie")
    anbieter.userinfo_aenderung = {"sub": "jemand-anders"}
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "sso"


# --- Angriffe ---

@pytest.mark.parametrize("aenderung", [
    {"nonce": "falsch"}, {"nonce": None}, {"aud": "anderer-client"}, {"aud": ["anderer", "lotwise"]},
    {"aud": ["anderer", "lotwise"], "azp": "anderer"}, {"azp": "anderer"}, {"iss": "https://127.0.0.1:1"}, {"iss": None},
    {"exp": 1_000_000_000}, {"exp": None}, {"exp": "9999999999"}, {"iat": 4_000_000_000}, {"iat": 1_000_000_000},
    {"iat": None}, {"sub": None}, {"sub": ""}, {"sub": 5},
])
def test_id_token_falsch(app, anbieter, aenderung):
    verknuepft(app, anbieter)
    anbieter.aenderung = aenderung
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "sso"
        assert c.get("/api/depot").status_code == 401


def test_aud_liste_mit_azp_gut(app, anbieter):
    verknuepft(app, anbieter)
    anbieter.aenderung = {"aud": ["anderer", "lotwise"], "azp": "lotwise"}
    with client(app) as c:
        assert sso(c, anbieter).headers["location"] == "/"


def test_algorithmus_aus_dem_token_egal(app, anbieter):
    """alg im Kopf wird nie benutzt; geprüft werden nur TLS und Ansprüche."""
    verknuepft(app, anbieter)
    anbieter.kopf = {"alg": "none"}
    anbieter.aenderung = {"aud": "anderer"}
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "sso"


def test_falscher_state(app, anbieter):
    verknuepft(app, anbieter)
    with client(app) as c:
        r = c.post("/api/anmeldung/oidc/start", json={})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        q = parse_qs(urlsplit(pfad).query)
        assert fehler(c.get(f"/api/anmeldung/oidc/rueckruf?code={q['code'][0]}&state=falsch", follow_redirects=False)) == "state"
        assert fehler(c.get(f"/api/anmeldung/oidc/rueckruf?code={q['code'][0]}", follow_redirects=False)) == "state"
        assert c.get("/api/depot").status_code == 401


def test_code_wiederverwendung(app, anbieter):
    verknuepft(app, anbieter)
    with client(app) as c:
        r = c.post("/api/anmeldung/oidc/start", json={})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        assert c.get(pfad, follow_redirects=False).headers["location"] == "/"
        c.post("/api/anmeldung/abmelden")
        assert fehler(c.get(pfad, follow_redirects=False)) == "state"
        assert c.get("/api/depot").status_code == 401


def test_rueckruf_in_fremdem_browser(app, anbieter):
    """Login-CSRF: Angreifer schiebt seinen Rücksprung einem anderen Browser unter; dort fehlt das signierte Cookie."""
    verknuepft(app, anbieter)
    with client(app) as angreifer, client(app) as opfer:
        r = angreifer.post("/api/anmeldung/oidc/start", json={})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        assert fehler(opfer.get(pfad, follow_redirects=False)) == "state"
        assert opfer.get("/api/depot").status_code == 401


def test_ablauf_nach_zehn_minuten(app, anbieter, monkeypatch):
    verknuepft(app, anbieter)
    with client(app) as c:
        r = c.post("/api/anmeldung/oidc/start", json={})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        echt = oidc.time.time
        monkeypatch.setattr(oidc.time, "time", lambda: echt() + oidc.ABLAUF + 1)
        assert fehler(c.get(pfad, follow_redirects=False)) == "state"


def test_abbruch_beim_anbieter(app, anbieter):
    anbieter.fehler = "access_denied"
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "anbieter"


@pytest.mark.parametrize("discovery", [
    {"issuer": "https://127.0.0.1:1"}, {"token_endpoint": "http://127.0.0.1:1/token"}, {"authorization_endpoint": None},
    {"code_challenge_methods_supported": ["plain"]}, {"userinfo_endpoint": "http://127.0.0.1:1/userinfo"},
])
def test_discovery_falsch(app, anbieter, discovery):
    anbieter.discovery_aenderung = discovery
    with client(app) as c:
        r = c.post("/api/anmeldung/oidc/start", json={})
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "sso_nicht_erreichbar"


def test_zertifikat_wird_geprueft(monkeypatch, daten, anbieter):
    app = bauen(monkeypatch, daten, anbieter, LOTWISE_OIDC_CA_DATEI=str(anbieter.fremde_ca_datei))
    with client(app) as c:
        assert c.post("/api/anmeldung/oidc/start", json={}).status_code == 409
    assert not anbieter.anfragen


def test_token_nicht_ueber_umleitung(app, anbieter):
    anbieter.discovery_aenderung = {"token_endpoint": anbieter.url + "/umleitung"}
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "sso"


# --- lokale Anmeldung abschalten ---

def test_lokal_aus_nur_mit_sso_verwalter(app, anbieter):
    verknuepft(app, anbieter)
    with client(app) as c:
        anmelden(c)
        assert c.put("/api/konten/einstellungen", json={"lokal_aus": True}).json() == {"lokal_aus": True}
        r = c.post("/api/anmeldung/lokal", json={"name": "max", "passwort": "max-passwort-123"})
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "lokal_aus"
        assert c.get("/api/anmeldung/zustand").json()["lokal"] is False
        vid = c.get("/api/konto").json()["verknuepfungen"][0]["id"]
        assert c.request("DELETE", f"/api/konto/sso/{vid}", json={"passwort": PW}).status_code == 409   # letzter Weg hinein
    app.state.konten.setzen(2, verwalter=True)
    app.state.konten.sperren(1, True)                                  # kein SSO-Verwalter mehr: lokal wieder an
    with client(app) as c:
        anmelden(c, "max", "max-passwort-123")
    app.state.konten.sperren(1, False)
    assert app.state.konten.lokal_aktiv() is False
    aus = io.StringIO()
    assert konten.befehl(["lokal-an"], {"LOTWISE_PFAD": str(app.state.konfig.pfad)}, io.StringIO(), aus) == 0
    assert app.state.konten.lokal_aktiv() is True


def test_sso_loesen(app, anbieter):
    verknuepft(app, anbieter)
    with client(app) as c:
        anmelden(c)
        vid = c.get("/api/konto").json()["verknuepfungen"][0]["id"]
        assert c.request("DELETE", f"/api/konto/sso/{vid}", json={"passwort": PW}).json()["konto"]["sso"] is False
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "kein_konto"


# --- Log ---

def test_log_ohne_sub_code_token(app, anbieter, caplog):
    with caplog.at_level(logging.DEBUG):
        verknuepft(app, anbieter)
        with client(app) as c:
            r = c.post("/api/anmeldung/oidc/start", json={})
            pfad = beim_anbieter(anbieter, r.json()["weiter"])
            c.get(pfad, follow_redirects=False)
        anbieter.aenderung = {"nonce": "falsch"}
        with client(app) as c:
            sso(c, anbieter)
    q = parse_qs(urlsplit(pfad).query)
    for geheim in ("sub-erika", q["code"][0], q["state"][0], "test-geheimnis", "erika@muster"):
        assert geheim not in eigenes_log(caplog)
    assert "anmeldung ok konto=1 art=sso" in eigenes_log(caplog) and "grund=nonce" in caplog.text


def eigenes_log(caplog):
    """Nur Meldungen aus Lotwise; fremde Logger (hier httpx des Tests) filtert im Betrieb betrieb/protokoll.py."""
    return "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("lotwise"))


def test_ein_vorgang_erreicht_den_anbieter_nur_einmal(app, anbieter):
    """Auch wer Cookie und Adresse des Rücksprungs aufhebt, kommt damit kein zweites Mal bis zum Anbieter, gleich mit welchem Code."""
    verknuepft(app, anbieter)
    fragen = lambda: sum(a["pfad"] == "/token" for a in anbieter.anfragen)      # noqa: E731
    with client(app) as c:
        pfad = beim_anbieter(anbieter, c.post("/api/anmeldung/oidc/start", json={}).json()["weiter"])
        keks = c.cookies.get("__Host-lotwise-oidc")
        state = parse_qs(urlsplit(pfad).query)["state"][0]
        vorher = fragen()
        for i in range(4):
            r = c.get(f"/api/anmeldung/oidc/rueckruf?state={state}&code=erfunden{i}", headers={"Cookie": f"__Host-lotwise-oidc={keks}"}, follow_redirects=False)
            assert fehler(r) == ("sso" if i == 0 else "state")
        assert fragen() == vorher + 1
        assert sso(c, anbieter).headers["location"] == "/"                       # ein neuer Vorgang geht sofort


def test_gemerkte_vorgaenge_wachsen_nicht_ohne_ende(app, monkeypatch):
    o = app.state.oidc
    monkeypatch.setattr(oidc, "VERBRAUCHT_MAX", 5)
    for i in range(20):
        o._verbrauchen(f"s{i}")
    assert len(o._verbraucht) == 5
    with pytest.raises(oidc.Abgelehnt):
        o._verbrauchen("s19")
    echt = oidc.time.monotonic
    monkeypatch.setattr(oidc.time, "monotonic", lambda: echt() + oidc.ABLAUF + 1)
    o._verbrauchen("neu")
    assert len(o._verbraucht) == 1


def test_einladung_steht_hinter_dem_doppelkreuz(app):
    """Was hinter dem # steht, schickt der Browser nicht mit: Der Code steht in keinem Log eines Proxys."""
    with client(app) as c:
        anmelden(c)
        lena = c.post("/api/konten", json={"name": "lena"}).json()["konto"]["id"]
        link = c.post(f"/api/konten/{lena}/einladung").json()["einladung"]["link"]
        t = urlsplit(link)
        assert (t.path, t.query) == ("/anmeldung/", "") and t.fragment.startswith("einladung=") and len(t.fragment) > 40

"""Anmeldung über HTTP mit echten Sitzungen (api_formate.md 15): Einrichten, Anmelden, Abmelden, Cookies,
Ziel nach der Anmeldung, Trennung der Konten über jede Route, Verwaltung, Befehle im Container, Log."""
import io
import logging
import re

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db, konten
from lotwise.web.app import Konfiguration, StartFehler, erstellen
from tests.muster import depot as muster
from tests.test_web_schutz import api_routen

BASIS = "https://lotwise.muster.test"
PW, PW2 = "erika-passwort-1", "max-passwort-123"
FREMD = (*(p["isin"] for p in muster.PAPIERE), *(p["name"] for p in muster.PAPIERE))   # Musterdepot von erika


@pytest.fixture(autouse=True)
def schnell(monkeypatch):
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))
    for name in [n for n in __import__("os").environ if n.startswith("LOTWISE_")]:
        monkeypatch.delenv(name)


def umgebung(ordner, basis=BASIS):
    ordner.mkdir(exist_ok=True)
    return {"LOTWISE_PFAD": str(ordner), "LOTWISE_BASIS_URL": basis, "LOTWISE_HOST": "127.0.0.1", "LOTWISE_PORT": str(ms.freier_port()),
            "LOTWISE_VERSION": "test"}


def neue_app(env):
    return erstellen(Konfiguration.aus_umgebung(env))


def client(app, basis=BASIS):
    return TestClient(app, base_url=basis, headers={"Origin": basis})


def anmelden(c, name="erika", pw=PW, **mehr):
    r = c.post("/api/anmeldung/lokal", json={"name": name, "passwort": pw, **mehr})
    assert r.status_code == 200, r.text
    return r


@pytest.fixture
def env(tmp_path):
    return umgebung(tmp_path / "daten")


@pytest.fixture
def app(env):
    """Zwei Konten: 1 erika (Verwalter, Musterdepot), 2 max (leeres Depot)."""
    k = konten.Konten(konfig_pfad(env), konten.Einstellungen())
    a, b = k.anlegen("erika", PW, verwalter=True), k.anlegen("max", PW2)
    ms.muster_datei(k.nutzer_ordner(a) / "depot.sqlite", True)
    ms.muster_datei(k.nutzer_ordner(b) / "depot.sqlite", False)
    return neue_app(env)


def konfig_pfad(env):
    from pathlib import Path
    return Path(env["LOTWISE_PFAD"])


@pytest.fixture
def a(app):
    with client(app) as c:
        anmelden(c)
        yield c


@pytest.fixture
def b(app):
    with client(app) as c:
        anmelden(c, "max", PW2)
        yield c


# --- erster Start ---

def test_frischer_ordner_einrichten(tmp_path, caplog):
    env = umgebung(tmp_path / "frisch")
    with caplog.at_level(logging.INFO):
        app = neue_app(env)
    code = app.state.konten.code
    assert code and f"code={code}" in caplog.text
    with client(app) as c:
        assert c.get("/healthz").json() == {"ok": True}
        assert c.get("/", follow_redirects=False).headers["location"] == "/anmeldung/"
        z = c.get("/api/anmeldung/zustand").json()
        assert z == {"einrichtung": True, "lokal": True, "sso": None, "https": True, "angemeldet": False, "quellcode": None}
        assert c.get("/anmeldung/einrichten.html").status_code == 200
        r = c.post("/api/anmeldung/einrichten", json={"code": "AAAA-BBBB-CCCC-DDDD", "name": "erika", "passwort": PW})
        assert r.status_code == 401 and r.json()["fehler"]["code"] == "anmeldung"
        r = c.post("/api/anmeldung/einrichten", json={"code": code.lower().replace("-", " "), "name": "erika", "passwort": PW})
        assert r.status_code == 200 and r.json()["konto"]["verwalter"] is True
        assert c.get("/api/depot").status_code == 200                # leeres Depot im eigenen Ordner
        assert (tmp_path / "frisch" / "nutzer" / "1" / "depot.sqlite").exists()
        assert c.get("/api/anmeldung/zustand").json()["einrichtung"] is False
        r = c.post("/api/anmeldung/einrichten", json={"code": code, "name": "max", "passwort": PW})
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "schon_eingerichtet"


def test_letzte_anmeldung_steht_auch_nach_der_einrichtung_in_der_kontenliste(tmp_path):
    app = neue_app(umgebung(tmp_path / "daten"))
    with client(app) as c:
        r = c.post("/api/anmeldung/einrichten", json={"code": app.state.konten.code, "name": "erika", "passwort": PW})
        assert r.status_code in (200, 201), r.text
        (k,) = c.get("/api/konten").json()["konten"]
        assert k["zuletzt"] and k["zuletzt"] >= k["angelegt"]


def test_einrichtung_und_anleitung_sagen_dasselbe_ueber_den_verwalter():
    """Was ein Verwalter kann, steht an beiden Stellen gleich: kein Zugriff in der App, aber Passwort zurücksetzen geht."""
    from pathlib import Path
    wurzel = Path(__file__).resolve().parent.parent
    satz = ("Es sieht ihre Depots nicht, kann aber ein Passwort zurücksetzen und sich damit anmelden; "
            "das steht dann im Verlauf des betroffenen Kontos.")
    for datei in ("oberflaeche/anmeldung/einrichten.html", "docs/anmeldung.md"):
        assert satz in (wurzel / datei).read_text(encoding="utf-8"), datei


def test_einrichtung_ohne_origin_abgewiesen(tmp_path):
    app = neue_app(umgebung(tmp_path / "frisch"))
    with TestClient(app, base_url=BASIS) as c:
        assert c.post("/api/anmeldung/einrichten", json={"code": app.state.konten.code, "name": "x", "passwort": PW}).status_code == 403
        assert c.post("/api/anmeldung/einrichten", json={}, headers={"Origin": "https://fremd.test"}).status_code == 403


# --- Cookies ---

def _set_cookie(r, name):
    return [h for h in r.headers.get_list("set-cookie") if h.startswith(name + "=")]


def test_cookie_bei_https(a, app):
    r = anmelden(a)
    s = _set_cookie(r, "__Host-lotwise")
    assert len(s) == 1
    teile = {t.strip().split("=")[0].lower() for t in s[0].split(";")}
    assert {"secure", "httponly", "path", "samesite"} <= teile and "domain" not in teile
    assert "samesite=lax" in s[0].lower() and "path=/;" in s[0].lower() + ";"
    wert = s[0].split(";")[0].split("=", 1)[1]
    assert len(wert) >= 43


def test_cookie_ohne_https(tmp_path):
    env = umgebung(tmp_path / "d", basis="http://127.0.0.1:8000")
    konten.Konten(konfig_pfad(env), konten.Einstellungen()).anlegen("erika", PW, verwalter=True)
    with client(neue_app(env), "http://127.0.0.1:8000") as c:
        r = anmelden(c)
        s = _set_cookie(r, "lotwise")
        assert s and "secure" not in s[0].lower() and "httponly" in s[0].lower()
        assert c.get("/api/anmeldung/zustand").json()["https"] is False


# --- Anmelden, Abmelden ---

def test_falsch_gleiche_antwort(app):
    with client(app) as c:
        r1 = c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": "falsch-falsch-falsch"})
        r2 = c.post("/api/anmeldung/lokal", json={"name": "niemand", "passwort": PW})
        assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json()
        assert not _set_cookie(r1, "__Host-lotwise")


def test_bremse_429(app):
    with client(app) as c:
        for _ in range(5):
            c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": "falsch-falsch-falsch"})
        r = c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": PW})
        assert r.status_code == 429 and r.json()["fehler"]["code"] == "bremse" and r.json()["fehler"]["warten"] >= 1


def test_bekannter_browser_trotz_bremse(app):
    """Gerät-Cookie aus früherer Anmeldung: ein Angreifer mit vielen Fehlversuchen sperrt diesen Browser nicht aus."""
    with client(app) as nutzer, client(app) as angreifer:
        anmelden(nutzer)
        nutzer.post("/api/anmeldung/abmelden")
        for _ in range(12):
            angreifer.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": "falsch-falsch-falsch"})
        assert angreifer.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": PW}).status_code == 429
        anmelden(nutzer)


@pytest.mark.parametrize("inhalt", [{"name": 1, "passwort": PW}, {"name": "erika", "passwort": ["x"]}])
def test_falsche_typen_400(app, inhalt):
    with client(app) as c:
        assert c.post("/api/anmeldung/lokal", json=inhalt).status_code == 400


def test_abmelden_alte_kennung_wertlos(a):
    t = a.cookies.get("__Host-lotwise")
    assert a.get("/api/depot").status_code == 200
    r = a.post("/api/anmeldung/abmelden")
    assert r.status_code == 200 and _set_cookie(r, "__Host-lotwise")[0].lower().count("max-age=0") == 1
    a.cookies.clear()
    with TestClient(a.app, base_url=BASIS, cookies={"__Host-lotwise": t}) as dieb:
        assert dieb.get("/api/depot").status_code == 401
        assert dieb.get("/", follow_redirects=False).status_code == 303


def test_neue_kennung_nach_anmeldung(a):
    alt = a.cookies.get("__Host-lotwise")
    anmelden(a)
    neu = a.cookies.get("__Host-lotwise")
    assert neu != alt
    with TestClient(a.app, base_url=BASIS, cookies={"__Host-lotwise": alt}) as c:
        assert c.get("/api/depot").status_code == 401


def test_untergeschobene_kennung_wird_ersetzt(app, b):
    """Session-Fixation: wer einem Opfer seine Kennung unterschiebt, bekommt nach dessen Anmeldung nichts."""
    fremd = b.cookies.get("__Host-lotwise")
    with TestClient(app, base_url=BASIS, headers={"Origin": BASIS}, cookies={"__Host-lotwise": fremd}) as opfer:
        neu = _set_cookie(anmelden(opfer), "__Host-lotwise")[0].split(";")[0].split("=", 1)[1]
        assert neu != fremd
    with TestClient(app, base_url=BASIS, cookies={"__Host-lotwise": fremd}) as c:
        assert c.get("/api/depot").status_code == 401


@pytest.mark.parametrize("ziel, erwartet", [
    ("/#papiere", "/#papiere"), ("/?x=1", "/?x=1"), (None, "/"), ("", "/"), ("//boese.test", "/"), ("https://boese.test", "/"),
    ("/\\boese.test", "/"), ("\\\\boese.test", "/"), ("/\tboese", "/"), ("javascript:alert(1)", "/"), ("/api/depot", "/"),
    ("/js/../api/export/gesamt.zip", "/"), ("/%61pi/export/gesamt.zip", "/"), ("/./api/depot", "/"), ("/js/app.js", "/"), ("/index.html#/konto", "/index.html#/konto"),
    ("/#/kaeufe?zr=1j&f=land:x", "/#/kaeufe?zr=1j&f=land:x"), ("/anmeldung/", "/"), ("http:/boese.test", "/"), (5, "/"), ("/" + "a" * 600, "/"),
])
def test_ziel_nur_lokal(app, ziel, erwartet):
    with client(app) as c:
        assert anmelden(c, ziel=ziel).json()["ziel"] == erwartet


# --- Trennung der Konten über jede Route ---

def _stand(env, i):
    con = db.oeffnen(konfig_pfad(env) / "nutzer" / str(i) / "depot.sqlite")
    try:
        return db.datenstand(con), con.execute("SELECT count(*) FROM buchung").fetchone()[0], \
            con.execute("SELECT count(*) FROM korrektur").fetchone()[0], con.execute("SELECT count(*) FROM papier").fetchone()[0]
    finally:
        con.close()


def test_jede_route_als_zweites_konto(app, env, a, b):
    a.post("/api/buchungen/4/korrekturen", json={"aenderungen": {"notiz": "x"}})
    a.get("/api/depot")
    vorher, konto_vorher = _stand(env, 1), a.get("/api/konto").json()
    sitzung_a = konto_vorher["sitzungen"][0]["id"]
    werte = {"buchung_id": "1", "korrektur_id": "1", "isin": "ZZ00WELT0001", "dokument_id": "1", "konto_id": "1",
             "sitzung_id": str(sitzung_a)}
    aufrufe = 0
    for r in api_routen(app):
        if r.path in ("/api/anmeldung/abmelden", "/api/anmeldung/oidc/rueckruf"):
            continue
        pfad = re.sub(r"\{(\w+)\}", lambda m: werte.get(m.group(1), "1"), r.path)
        for methode in r.methods:
            for inhalt in ({}, {"buchung": {"art": "kauf", "isin": "ZZ00WELT0001", "datum": "2026-12-01", "stueck": 1, "netto": 1},
                               "aenderungen": {"netto": 1}, "einstellungen": {"verbrauchsfolge": "lifo"}, "gesperrt": True,
                               "verwalter": True, "passwort": "neu-neu-neu-neu", "bestaetigung": "erika", "lokal_aus": True,
                               "alt": PW, "neu": "neu-neu-neu-neu"}):
                antwort = b.request(methode, pfad, json=inhalt if methode not in ("GET", "HEAD") else None)
                aufrufe += 1
                assert antwort.status_code != 500, (methode, pfad)
                for w in (*FREMD, "erika"):
                    assert w not in antwort.text, (methode, pfad, w)
    assert aufrufe > 40
    assert _stand(env, 1) == vorher
    nachher = a.get("/api/konto")
    assert nachher.status_code == 200 and nachher.json()["konto"] == konto_vorher["konto"]
    assert a.get("/api/einstellungen").json()["einstellungen"]["verbrauchsfolge"] == "fifo"
    anmelden(a)                                          # Passwort unverändert
    assert b.get("/api/depot").json().get("tranchen") in ([], None)


def test_fremde_ids_wie_unbekannte(a, b):
    fremd, unbekannt = b.get("/api/buchungen/1"), b.get("/api/buchungen/99999")
    assert fremd.status_code == unbekannt.status_code == 404 and fremd.json() == unbekannt.json()
    sid = a.get("/api/konto").json()["sitzungen"][0]["id"]
    fremd, unbekannt = b.delete(f"/api/konto/sitzungen/{sid}"), b.delete("/api/konto/sitzungen/99999")
    assert fremd.status_code == unbekannt.status_code == 404 and fremd.json() == unbekannt.json()
    assert a.get("/api/depot").status_code == 200


def test_etag_je_konto(a, b):
    ea = a.get("/api/depot").headers["etag"]
    r = b.get("/api/depot", headers={"If-None-Match": ea})
    assert r.status_code == 200


# --- eigenes Konto ---

def test_mein_konto_und_sitzungen(app, a):
    with client(app) as zweiter:
        anmelden(zweiter)
        k = a.get("/api/konto").json()
        assert k["konto"]["name"] == "erika" and k["konto"]["verwalter"] and k["konto"]["lokal"] and not k["konto"]["sso"]
        assert [s["aktuell"] for s in k["sitzungen"]] == [True, False]
        assert a.delete(f"/api/konto/sitzungen/{k['sitzungen'][1]['id']}").status_code == 200
        assert zweiter.get("/api/depot").status_code == 401


def test_passwortwechsel_beendet_andere(app, a):
    with client(app) as zweiter:
        anmelden(zweiter)
        r = a.put("/api/konto/passwort", json={"alt": "falsch-falsch-falsch", "neu": "ganz-neues-passwort"})
        assert r.status_code == 401
        r = a.put("/api/konto/passwort", json={"alt": PW, "neu": "kurz"})
        assert r.status_code == 422
        assert a.put("/api/konto/passwort", json={"alt": PW, "neu": "ganz-neues-passwort"}).status_code == 200
        assert a.get("/api/depot").status_code == 200 and zweiter.get("/api/depot").status_code == 401
        anmelden(zweiter, pw="ganz-neues-passwort")


def test_andere_abmelden(app, a):
    with client(app) as zweiter:
        anmelden(zweiter)
        assert a.delete("/api/konto/sitzungen").status_code == 200
        assert zweiter.get("/api/depot").status_code == 401 and a.get("/api/depot").status_code == 200


def test_entwicklungsschalter_hat_kein_konto(tmp_path):
    env = ms.umgebung(tmp_path, entwicklung=True)
    with TestClient(neue_app(env), base_url=env["LOTWISE_BASIS_URL"], client=("127.0.0.1", 5000)) as c:
        r = c.get("/api/konto")
        assert r.status_code == 404


# --- Verwaltung ---

def test_nur_verwalter(b):
    for methode, pfad in (("GET", "/api/konten"), ("POST", "/api/konten"), ("PUT", "/api/konten/1"), ("DELETE", "/api/konten/1"),
                          ("POST", "/api/konten/1/einladung"), ("PUT", "/api/konten/einstellungen")):
        r = b.request(methode, pfad, json={"name": "x", "passwort": PW, "gesperrt": True, "bestaetigung": "erika"})
        assert r.status_code == 403 and r.json()["fehler"]["code"] == "verboten", (methode, pfad)


def test_konten_anlegen_und_liste(a):
    r = a.post("/api/konten", json={"name": "lena", "passwort": "lena-passwort-1"})
    assert r.status_code == 200 and r.json()["konto"]["name"] == "lena"
    assert a.post("/api/konten", json={"name": "LENA", "passwort": "lena-passwort-1"}).status_code == 409
    assert a.post("/api/konten", json={"name": "x", "passwort": "kurz"}).status_code == 422
    liste = a.get("/api/konten").json()
    assert liste["anzahl"] == 3 and [k["name"] for k in liste["konten"]] == ["erika", "max", "lena"]
    assert set(liste["konten"][0]) == {"id", "name", "verwalter", "gesperrt", "lokal", "sso", "einladung_offen", "angelegt", "zuletzt"}
    assert a.post("/api/konten", json={"name": "ohne-pw"}).json()["konto"]["lokal"] is False


def test_sperren_beendet_sitzungen_sofort(a, b):
    assert b.get("/api/depot").status_code == 200
    assert a.put("/api/konten/2", json={"gesperrt": True}).json()["konto"]["gesperrt"] is True
    assert b.get("/api/depot").status_code == 401
    r = b.post("/api/anmeldung/lokal", json={"name": "max", "passwort": PW2})
    assert r.status_code == 401
    a.put("/api/konten/2", json={"gesperrt": False})
    anmelden(b, "max", PW2)


def test_selbst_nicht_sperren_loeschen_zurueckstufen(a):
    assert a.put("/api/konten/1", json={"gesperrt": True}).status_code == 409
    assert a.put("/api/konten/1", json={"verwalter": False}).status_code == 409
    assert a.request("DELETE", "/api/konten/1", json={"bestaetigung": "erika"}).status_code == 409


def test_passwort_zuruecksetzen_beendet_sitzungen(a, b):
    assert a.put("/api/konten/2", json={"passwort": "neu-gesetzt-123"}).status_code == 200
    assert b.get("/api/depot").status_code == 401
    anmelden(b, "max", "neu-gesetzt-123")


def test_loeschen_mit_bestaetigung_in_geloescht(a, b, env):
    ordner = konfig_pfad(env) / "nutzer" / "2"
    assert a.request("DELETE", "/api/konten/2").status_code == 422
    assert a.request("DELETE", "/api/konten/2", json={"bestaetigung": "falsch"}).status_code == 422
    assert ordner.exists()
    r = a.request("DELETE", "/api/konten/2", json={"bestaetigung": "max"})
    assert r.status_code == 200 and r.json() == {"geloescht": 2}
    assert not ordner.exists()
    [weg] = (konfig_pfad(env) / "geloescht").iterdir()
    assert weg.name.startswith("2-") and (weg / "depot.sqlite").exists()
    assert b.get("/api/depot").status_code == 401
    assert a.get("/api/konten").json()["anzahl"] == 1


def test_lokal_abschalten_nur_mit_sso_verwalter(a):
    r = a.put("/api/konten/einstellungen", json={"lokal_aus": True})
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "kein_sso_verwalter"


def test_einladung_ohne_sso(a):
    assert a.post("/api/konten/2/einladung").status_code == 409


# --- Befehle im Container ---

def _befehl(env, *argv, eingabe=""):
    aus = io.StringIO()
    rc = konten.befehl(list(argv), env, io.StringIO(eingabe), aus)
    return rc, aus.getvalue()


def test_befehle(tmp_path):
    env = umgebung(tmp_path / "d")
    assert _befehl(env)[0] == 2
    rc, aus = _befehl(env, "anlegen", "erika", eingabe=PW + "\n")
    assert rc == 0 and "Konto 1" in aus
    rc, aus = _befehl(env, "anlegen", "max", eingabe="kurz\n")
    assert rc == 1 and "mindestens 12" in aus
    _befehl(env, "anlegen", "max", eingabe=PW2 + "\n")
    rc, aus = _befehl(env, "liste")
    assert rc == 0 and "Verwalter" in aus.splitlines()[0] and "Konto" in aus.splitlines()[1]
    with client(neue_app(env)) as c:
        anmelden(c)
        assert _befehl(env, "passwort", "ERIKA", eingabe="ganz-neues-passwort\n")[0] == 0
        assert c.get("/api/depot").status_code == 401                 # alle Sitzungen beendet
        anmelden(c, pw="ganz-neues-passwort")
        k = konten.Konten(konfig_pfad(env), konten.Einstellungen())
        k.sperren(2, True)
        assert _befehl(env, "entsperren", "max")[0] == 0
        anmelden(c, "max", PW2)
    assert _befehl(env, "passwort", "niemand", eingabe=PW + "\n")[0] == 1
    assert _befehl(env, "lokal-an")[0] == 0


def test_befehl_ohne_datenpfad(tmp_path):
    rc, aus = _befehl({"LOTWISE_PFAD": str(tmp_path / "fehlt")}, "liste")
    assert rc == 1 and not (tmp_path / "fehlt").exists()


# --- Log ---

def test_log_ohne_geheimnisse(app, caplog):
    with caplog.at_level(logging.DEBUG), client(app) as c:
        r = anmelden(c)
        token = c.cookies.get("__Host-lotwise")
        c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": "falsch-falsch-falsch"})
        c.post("/api/anmeldung/lokal", json={"name": "Zettelmeyer", "passwort": "falsch-falsch-falsch"})
        c.put("/api/konto/passwort", json={"alt": PW, "neu": "ganz-neues-passwort"})
        c.post("/api/anmeldung/abmelden")
    assert r.status_code == 200
    for geheim in ("erika", "Zettelmeyer", PW, "falsch-falsch", "ganz-neues", token):
        assert geheim not in eigenes_log(caplog)
    assert "anmeldung ok konto=1" in eigenes_log(caplog) and "anmeldung fehlgeschlagen konto=1" in caplog.text


def eigenes_log(caplog):
    """Nur Meldungen aus Lotwise; fremde Logger (hier httpx des Tests) filtert im Betrieb betrieb/protokoll.py."""
    return "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("lotwise"))


# --- Lizenz und Quellcode (AGPL Abschnitt 13) ---

def test_lizenz_und_quellcode_ohne_anmeldung(env):
    with client(neue_app({**env, "LOTWISE_QUELLCODE_URL": "https://code.example.org/lotwise"})) as c:
        r = c.get("/anmeldung/lizenz.txt")
        assert r.status_code == 200 and "GNU AFFERO GENERAL PUBLIC LICENSE" in r.text and r.headers["content-type"].startswith("text/plain")
        assert c.get("/api/anmeldung/zustand").json()["quellcode"] == "https://code.example.org/lotwise"
    with client(neue_app(env)) as c:
        assert c.get("/api/anmeldung/zustand").json()["quellcode"] is None


@pytest.mark.parametrize("wert", ["ftp://code.example.org", "javascript:alert(1)", "https://", "https://a.example/\"x", "code.example.org"])
def test_quellcode_adresse_wird_geprueft(env, wert):
    with pytest.raises(StartFehler, match="LOTWISE_QUELLCODE_URL"):
        Konfiguration.aus_umgebung({**env, "LOTWISE_QUELLCODE_URL": wert})

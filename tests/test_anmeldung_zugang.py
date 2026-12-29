"""Schutz des Zugangs: neuer Anmeldeweg nur mit frischem Nachweis, Fehler beim Lesen der Sitzung, Bremse ohne Aussperren,
bekannte Browser, gelöste Verknüpfungen, kaputte Antworten des Anmeldedienstes, Pfade mit Laufwerk."""
import sqlite3
import time
from pathlib import Path

import pytest

from lotwise import konten
from lotwise.kern.buchen import Konflikt
from lotwise.konten import Abgewiesen, Einstellungen, Gebremst, Konten
from tests.test_anmeldung_angriffe import PW2, anbieter, app, asgi, env, k, mit_sso, schnell, uhr  # noqa: F401
from tests.test_anmeldung_oidc import fehler, sso
from tests.test_anmeldung_web import PW, anmelden, client

NEU = "ganz-neues-geheimes-wort"
FALSCH = "falsch-falsch-falsch"
TAG = 86400


# --- neuer oder ersetzter Anmeldeweg nur mit frischem Nachweis, danach enden die anderen Sitzungen ---

def test_erstes_passwort_nur_nach_frischer_sso_anmeldung(monkeypatch, env, app, anbieter, uhr):
    app = mit_sso(monkeypatch, env, anbieter, LOTWISE_OIDC_GRUPPE="familie")
    with client(app) as c, client(app) as anderer:
        assert fehler(sso(c, anbieter)) is None                      # automatisch angelegt, ohne Passwort
        assert fehler(sso(anderer, anbieter)) is None
        uhr[0] += 3 * TAG
        r = c.put("/api/konto/passwort", json={"neu": NEU})
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "frische_anmeldung"
        j = c.get("/api/konto").json()
        assert j["konto"]["lokal"] is False and "passwort_gesetzt" not in [v["art"] for v in j["verlauf"]]
        assert fehler(sso(c, anbieter)) is None
        assert c.put("/api/konto/passwort", json={"neu": NEU}).status_code == 200
        j = c.get("/api/konto").json()
        assert [h["art"] for h in j["hinweise"]] == ["passwort_gesetzt"] and j["verlauf"][0]["art"] == "passwort_gesetzt"
        assert anderer.get("/api/konto").status_code == 401


def test_frisch_ist_ohne_passwort_nur_eine_sso_anmeldung(k, uhr):
    i = k.anlegen("lena", None)
    assert not k.frisch(k.sitzung_anlegen(i, "passwort"), i)
    t = k.sitzung_anlegen(i, "sso")
    assert k.frisch(t, i)
    uhr[0] += konten.FRISCH + 1
    with pytest.raises(Konflikt):
        k.passwort_aendern(i, None, NEU, t)
    assert k._hash(i) is None


def test_neue_verknuepfung_beendet_andere_sitzungen(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c, client(app) as anderer, client(app) as max_:
        anmelden(c)
        anmelden(anderer)
        anmelden(max_, "max", PW2)
        assert fehler(sso(c, anbieter, verknuepfen=True, passwort=PW)) is None
        assert c.get("/api/konto").json()["konto"]["sso"] is True
        assert anderer.get("/api/konto").status_code == 401
        assert max_.get("/api/konto").status_code == 200


def test_hinweise_aus_fassung_4_bleiben(tmp_path, uhr):
    """konten.sqlite der Fassung 4 kennt den neuen Hinweis nicht: die Tabelle wird einmal neu gebaut, ihr Inhalt bleibt."""
    a = Konten(tmp_path, Einstellungen())
    i = a.anlegen("erika", PW)
    con = sqlite3.connect(tmp_path / "konten.sqlite", isolation_level=None)
    con.executescript("""DROP TABLE hinweis;
        CREATE TABLE hinweis (id INTEGER PRIMARY KEY, konto_id INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
          art TEXT NOT NULL CHECK (art IN ('sso_verknuepft', 'passwort_zurueckgesetzt')), zeit REAL NOT NULL) STRICT;
        INSERT INTO hinweis VALUES (7, 1, 'sso_verknuepft', 1800000000.0); PRAGMA user_version = 4;""")
    con.close()
    for _ in range(2):                                               # beim zweiten Öffnen geschieht nichts mehr
        b = Konten(tmp_path, Einstellungen())
        assert [(h["id"], h["art"]) for h in b.hinweise(i)] == [(7, "sso_verknuepft")]
    with b.transaktion() as con:
        con.execute("INSERT INTO hinweis (konto_id, art, zeit) VALUES (?, 'passwort_gesetzt', 1)", (i,))
        assert con.execute("PRAGMA user_version").fetchone()[0] == konten.SCHEMA_VERSION
    b.loeschen(b.anlegen("max", PW))
    assert len(b.hinweise(i)) == 2


def test_verwalter_aendert_eigenes_passwort_nur_mit_dem_alten(app):
    with client(app) as c:
        anmelden(c)
        r = c.put("/api/konten/1", json={"passwort": NEU})
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "selbst"
        assert c.put("/api/konto/passwort", json={"neu": NEU}).status_code == 401
        assert c.put("/api/konten/2", json={"passwort": NEU}).status_code == 200      # andere Konten wie bisher
        assert c.get("/api/konto").json()["hinweise"] == []
        anmelden(c)


# --- voller Speicher, gesperrte Datei: kein „nicht angemeldet“ ---

def _db_fehler(monkeypatch, anfang, text="database or disk is full"):
    echt = sqlite3.connect

    class Kaputt(sqlite3.Connection):
        def execute(self, sql, *a):
            if sql.startswith(anfang):
                raise sqlite3.OperationalError(text)
            return super().execute(sql, *a)
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: echt(*a, **{"factory": Kaputt, **kw}))


def test_voller_speicher_meldet_niemanden_ab(app, uhr, monkeypatch):
    with client(app) as c:
        anmelden(c)
        uhr[0] += 61
        _db_fehler(monkeypatch, "UPDATE sitzung")
        assert c.get("/api/konto").status_code == 200
        assert c.get("/", follow_redirects=False).status_code == 200


def test_abgelaufene_sitzung_gilt_auch_bei_vollem_speicher_nicht(app, uhr, monkeypatch):
    with client(app) as c:
        anmelden(c)
        uhr[0] += 8 * TAG
        _db_fehler(monkeypatch, "DELETE FROM sitzung")
        assert c.get("/api/konto").status_code == 401


@pytest.mark.messung
def test_schreibsperre_haelt_anfragen_nicht_auf(app, env, uhr):
    with client(app) as c:
        anmelden(c)
        uhr[0] += 61
        con = sqlite3.connect(Path(env["LOTWISE_PFAD"]) / "konten.sqlite", isolation_level=None)
        con.execute("BEGIN IMMEDIATE")
        t0 = time.monotonic()
        assert c.get("/api/konto").status_code == 200
        assert time.monotonic() - t0 < 3
        con.execute("ROLLBACK")
        con.close()
        c.get("/api/konto")                                          # wieder frei: der Zeitpunkt wird nachgetragen
        assert app.state.konten.sitzungen(1, None)[0]["zuletzt"] == konten._zeit(uhr[0])


def test_unlesbare_sitzung_ist_ein_fehler_keine_abmeldung(app, monkeypatch):
    with client(app) as c:
        anmelden(c)
        with monkeypatch.context() as m:
            _db_fehler(m, "SELECT s.id", "disk I/O error")
            r = c.get("/api/konto")
            assert r.status_code == 503 and "set-cookie" not in r.headers
            assert "Abgemeldet bist du dadurch nicht" in r.json()["fehler"]["text"]
            r = c.get("/", follow_redirects=False)
            assert r.status_code == 503 and "location" not in r.headers and "set-cookie" not in r.headers
            assert "Abgemeldet bist du dadurch nicht" in r.text and r.headers["content-type"] == "text/plain; charset=utf-8"
            assert "content-security-policy" in r.headers and r.headers["cache-control"] == "no-store"
            assert c.get("/api/anmeldung/zustand").status_code >= 500
        assert c.get("/api/konto").status_code == 200


# --- Bremse: keine einzelne Adresse sperrt jemanden aus ---

def test_eine_adresse_sperrt_den_inhaber_nicht_aus(k, uhr):
    """Der Angreifer rät sofort nach jeder Wartezeit wieder; der Inhaber kommt sieben Tage lang jederzeit hinein (neuer Browser)."""
    k.anlegen("erika", PW)
    start, naechst, versuche = uhr[0], uhr[0], 0
    for stunde in range(1, 7 * 24 + 1):
        while naechst <= start + stunde * 3600:
            uhr[0] = naechst
            try:
                k.anmelden("erika", FALSCH, "192.0.2.66")
            except Abgewiesen:
                versuche += 1
                naechst += 0.5
            except Gebremst as e:
                naechst += e.daten["warten"]
        uhr[0] = start + stunde * 3600
        # ohne Erfolg des Inhabers zählen: der setzte die Bremse zurück und machte den Test zu leicht
        with k._con() as con:
            assert not k._pruefen(con, k._bremse("erika", "198.51.100.7"), uhr[0])[0]
    assert versuche < 800                                            # für den Angreifer selbst bleibt die Bremse eng
    assert k.anmelden("erika", PW, "198.51.100.7")


def test_name_insgesamt_begrenzt_und_wieder_frei(k, uhr):
    """Viele Adressen zusammen: je Name ein Vorrat, der langsam nachwächst; bekannte Browser bleiben frei."""
    i = k.anlegen("erika", PW)
    geraet = k.geraet_anlegen(i)
    ergebnis = []
    for n in range(konten.BREMSE_NAME + 20):
        try:
            k.anmelden("erika", FALSCH, f"2001:db8:0:{n:x}::/64")
        except (Abgewiesen, Gebremst) as e:
            ergebnis.append(type(e))
    assert ergebnis.count(Abgewiesen) == konten.BREMSE_NAME
    with pytest.raises(Gebremst) as e:
        k.anmelden("erika", PW, "198.51.100.7")
    assert 0 < e.value.daten["warten"] <= konten.BREMSE_NAME_JE
    assert k.anmelden("erika", PW, "198.51.100.7", geraet) == i
    uhr[0] += konten.BREMSE_NAME_JE
    assert k.anmelden("erika", PW, "198.51.100.7") == i


def test_neues_passwort_loest_alle_bremsen_des_namens(k):
    i = k.anlegen("erika", PW)
    k.anlegen("max", PW)
    for name in ("erika", "max"):
        for _ in range(6):
            with pytest.raises((Abgewiesen, Gebremst)):
                k.anmelden(name, FALSCH, "192.0.2.66" if name == "erika" else "192.0.2.67")
    k.passwort_setzen(i, NEU)
    assert k.anmelden("erika", NEU, "192.0.2.66") == i
    with pytest.raises(Gebremst):
        k.anmelden("max", PW, "192.0.2.67")


# --- bekannte Browser ---

def test_viele_anmeldungen_verdraengen_kein_anderes_geraet(app):
    with client(app) as handy, client(app) as pc, client(app) as fremd:
        anmelden(handy)
        for _ in range(21):
            anmelden(pc)
        with app.state.konten._con() as con:
            assert con.execute("SELECT count(*) FROM geraet").fetchone()[0] == 2
        for _ in range(6):
            fremd.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": FALSCH})
        assert fremd.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": PW}).status_code == 429
        anmelden(handy)
        anmelden(pc)


def test_geraet_wird_erneuert_und_gehoert_einem_konto(k, uhr):
    a, b = k.anlegen("erika", PW), k.anlegen("max", PW)
    t = k.geraet_anlegen(a)
    for _ in range(19):
        uhr[0] += 1
        k.geraet_anlegen(a)
    uhr[0] += 1
    assert k.geraet_anlegen(a, t) == t                               # benutzt: jetzt das neueste, nicht mehr das älteste
    k.geraet_anlegen(a)
    assert k.geraet_anlegen(a, t) == t
    assert k.geraet_anlegen(b, t) != t and k.geraet_anlegen(a, "x" * 43) != "x" * 43


# --- gelöste Verknüpfung ---

def test_loesen_beendet_andere_sso_sitzungen(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c, client(app) as fremd, client(app) as zweiter:
        anmelden(c)
        sso(c, anbieter, verknuepfen=True, passwort=PW)
        assert fehler(sso(fremd, anbieter)) is None
        anmelden(zweiter)
        vid = c.get("/api/konto").json()["verknuepfungen"][0]["id"]
        assert c.request("DELETE", f"/api/konto/sso/{vid}", json={"passwort": PW}).status_code == 200
        assert fremd.get("/api/konto").status_code == 401
        assert c.get("/api/konto").status_code == zweiter.get("/api/konto").status_code == 200


def test_loesen_behaelt_die_eigene_sso_sitzung(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        sso(c, anbieter, verknuepfen=True, passwort=PW)
        assert fehler(sso(c, anbieter)) is None                      # jetzt selbst über SSO angemeldet
        vid = c.get("/api/konto").json()["verknuepfungen"][0]["id"]
        assert c.request("DELETE", f"/api/konto/sso/{vid}", json={"passwort": PW}).status_code == 200
        assert c.get("/api/konto").status_code == 200


# --- Anmeldedienst antwortet nicht mit HTTP ---

def test_kaputte_antwort_des_anmeldedienstes(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    anfragen = []
    anbieter._bearbeiten = lambda h, m: (anfragen.append(1), h.wfile.write(b"quatsch\r\n\r\n"))
    with client(app) as c:
        for _ in range(2):
            r = c.post("/api/anmeldung/oidc/start", json={})
            assert r.status_code == 409 and r.json()["fehler"]["grund"] == "sso_nicht_erreichbar"
    assert len(anfragen) == 1                                        # Pause nach dem Ausfall


# --- Laufwerk im Pfad (unter Windows löste C: den Ordner anmeldung/ auf) ---

@pytest.mark.parametrize("pfad, roh", [
    ("/anmeldung/C:/index.html", None), ("/anmeldung/C:/index.html", "/anmeldung/C%3A/index.html"),
    ("/api/anmeldung/C:/index.html", None), ("/anmeldung/index.html::$DATA", None), ("/C:/index.html", None)])
def test_doppelpunkt_im_pfad_abgewiesen(app, pfad, roh):
    s, _, aus = asgi(app, "GET", pfad, raw=roh)
    assert s == 400 and aus["inhalt"] == b""


def test_doppelpunkt_in_kennungen_der_api_erlaubt(app):
    with client(app) as c:
        anmelden(c)
        assert c.delete("/api/einlesen/zuordnungen/depot:3f9c0a1b2c4d").status_code == 404

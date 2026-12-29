"""Anmeldung: Fristen der Verbindung, Einladung und Hinweise, eigener Ausführer für scrypt, Zwischenablage
für Uploads und Fälle gegen Verfälschungen des Codes."""
import asyncio
import errno
import logging
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import konten
from lotwise.kern.buchen import Konflikt
from lotwise.konten import Einstellungen, Konten
from lotwise.web import schutz
from lotwise.web.app import Konfiguration, StartFehler, erstellen
from tests.oidc_anbieter import Anbieter
from tests.test_anmeldung_oidc import beim_anbieter, fehler, sso
from tests.test_anmeldung_web import BASIS, PW, anmelden, client, neue_app, umgebung

PW2 = "max-passwort-123"
WURZEL = Path(__file__).resolve().parent.parent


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


@pytest.fixture
def server(tmp_path, monkeypatch):
    """Echter Server (uvicorn wie im Betrieb) mit Test-Kopfzeile als Anmeldung; Fristen im Test kurz."""
    import lotwise.__main__ as start
    monkeypatch.setattr(start, "KOPF_FRIST", 0.5)
    monkeypatch.setattr(schutz, "KOERPER_PAUSE", 0.5)
    env = ms.umgebung(tmp_path / "s")
    Konten(Path(env["LOTWISE_PFAD"]), Einstellungen()).anlegen("erika", PW, verwalter=True)
    with ms.laufender_server(env) as url:
        yield url, int(env["LOTWISE_PORT"]), env


def _zu(s, frist=5):
    """Wartet, bis der Server die Verbindung schließt; gibt die Sekunden oder None."""
    s.settimeout(frist)
    t0 = time.monotonic()
    try:
        while s.recv(4096):
            pass
    except OSError:
        return None
    return time.monotonic() - t0


# --- Fristen ---

@pytest.mark.parametrize("teil", [b"G", b"GET / HTTP/1.1\r\nHost: x\r\n"])
@pytest.mark.messung
def test_kopf_muss_vollstaendig_kommen(server, teil):
    url, port, _ = server
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall(teil)
    dauer = _zu(s)
    s.close()
    assert dauer is not None and dauer < 3


@pytest.mark.messung
def test_kopf_frist_auch_fuer_die_naechste_anfrage(server):
    url, port, _ = server
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall(b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n")
    s.settimeout(5)
    assert s.recv(200).startswith(b"HTTP/1.1 200")
    s.sendall(b"GET /healthz HTTP/1.1\r\nHo")
    dauer = _zu(s)
    s.close()
    assert dauer is not None and dauer < 3


@pytest.mark.messung
def test_koerper_pause_gibt_408_und_gibt_upload_frei(server):
    url, port, env = server
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall(f"POST /api/dokumente HTTP/1.1\r\nHost: x\r\nX-Test-Nutzer: muster\r\nOrigin: {env['LOTWISE_BASIS_URL']}\r\n"
              "Content-Type: multipart/form-data; boundary=a\r\nContent-Length: 1000\r\n\r\n--a\r\n".encode())
    s.settimeout(5)
    assert s.recv(200).startswith(b"HTTP/1.1 408")
    s.close()
    for _ in range(3):                                         # Upload-Platz ist wieder frei
        r = httpx.post(url + "/api/dokumente", headers={"X-Test-Nutzer": "muster", "Origin": env["LOTWISE_BASIS_URL"]},
                       files={"dateien": ("a.txt", b"kein pdf")}, timeout=10)
        assert r.status_code != 429


@pytest.mark.messung
def test_koerper_gesamtfrist(monkeypatch, tmp_path):
    app = ms.app(ms.umgebung(tmp_path, basis_url=BASIS))
    monkeypatch.setattr(schutz, "koerper_frist", lambda grenze: 0.6)
    status = {}

    async def lauf():
        erster = [True]

        async def empfangen():
            await asyncio.sleep(0.2)                            # tröpfelt, aber nie 0,5 s Pause
            if erster[0]:
                erster[0] = False
                return {"type": "http.request", "more_body": True,
                        "body": b'--a\r\nContent-Disposition: form-data; name="dateien"; filename="a.pdf"\r\n\r\n'}
            return {"type": "http.request", "body": b"x", "more_body": True}

        async def senden(n):
            if n["type"] == "http.response.start":
                status["s"] = n["status"]
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "https",
                 "path": "/api/dokumente", "raw_path": b"/api/dokumente", "query_string": b"", "root_path": "",
                 "headers": [(b"x-test-nutzer", b"muster"), (b"origin", BASIS.encode()),
                             (b"content-type", b"multipart/form-data; boundary=a"), (b"content-length", b"100000")],
                 "client": ("10.0.0.9", 1), "server": ("lotwise.muster.test", 443)}
        await asyncio.wait_for(app(scope, empfangen, senden), 5)
    asyncio.run(lauf())
    assert status["s"] == 408
    assert app.state.schutz.uploads.get("muster", 0) == 0


def test_gesamtfrist_reicht_fuer_50_mib_bei_1_mbit():
    assert schutz.koerper_frist(schutz.GRENZE_MULTIPART) >= 50 * 1024 * 1024 / 125_000
    assert schutz.koerper_frist(schutz.GRENZE) >= 15


def test_drei_uploads_nacheinander(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        for _ in range(3):
            assert c.post("/api/dokumente", files={"dateien": ("a.txt", b"kein pdf")}).status_code != 429


def test_verbindungsgrenze_unter_der_dateigrenze():
    import lotwise.__main__ as start
    assert start.grenze_verbindungen(1024) <= 512 and start.grenze_verbindungen(65536) == start.GRENZE_VERBINDUNGEN
    assert "nofile" in (WURZEL / "compose.yml").read_text(encoding="utf-8")


def test_logflut_gedrosselt():
    import lotwise.__main__ as start
    uhr = [1000.0]
    f = start.Drossel(uhr=lambda: uhr[0])

    def r(msg):
        return logging.LogRecord("asyncio", logging.ERROR, "x", 1, msg, None, None)
    assert f.filter(r("socket.accept() out of system resource")) is True
    assert [f.filter(r("socket.accept() out of system resource")) for _ in range(100)].count(True) == 0
    uhr[0] += 61
    assert f.filter(r("socket.accept() out of system resource")) is True


# --- Einladung und Hinweise ---

def test_einladung_ungueltig_nach_passwort(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as v:
        anmelden(v)
        lena = v.post("/api/konten", json={"name": "lena"}).json()["konto"]["id"]
        link = v.post(f"/api/konten/{lena}/einladung").json()["einladung"]["link"]
        assert v.put(f"/api/konten/{lena}", json={"passwort": "lenas-eigenes-wort"}).status_code == 200
        assert v.get("/api/konten").json()["konten"][-1]["einladung_offen"] is False   # verfallen, nicht nur verdeckt
    with client(app) as fremd:
        r = fremd.post("/api/anmeldung/oidc/start", json={"einladung": link.split("einladung=")[1]})
        assert r.status_code == 404
    assert not app.state.konten.verknuepfungen(lena)


def test_einladung_beim_einloesen_ohne_zugang_geprueft(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    k = app.state.konten
    lena = k.anlegen("lena", None)
    code = k.einladung_anlegen(lena)
    with client(app) as fremd:
        r = fremd.post("/api/anmeldung/oidc/start", json={"einladung": code})
        pfad = beim_anbieter(anbieter, r.json()["weiter"])
        with k.transaktion() as con:                   # zwischen Start und Rücksprung bekommt lena einen Zugang
            con.execute("UPDATE konto SET hash = 'scrypt$4$8$1$x$y' WHERE id = ?", (lena,))
        assert fehler(fremd.get(pfad, follow_redirects=False)) == "einladung"
    assert not k.verknuepfungen(lena)


def test_einladung_gesperrt_nicht_einloesbar(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    k = app.state.konten
    lena = k.anlegen("lena", None)
    code = k.einladung_anlegen(lena)
    k.sperren(lena, True)
    with client(app) as fremd:
        r = fremd.post("/api/anmeldung/oidc/start", json={"einladung": code})
        assert r.status_code == 404 or fehler(fremd.get(beim_anbieter(anbieter, r.json()["weiter"]),
                                                       follow_redirects=False)) in ("einladung", "gesperrt")
    assert not k.verknuepfungen(lena)


def test_einladung_trotz_sso_abgelehnt(env):
    k = Konten(Path(env["LOTWISE_PFAD"]), Einstellungen())
    lena = k.anlegen("lena", None)
    k.sso_verknuepfen(lena, "https://a.test", "s1")
    with pytest.raises(Konflikt):
        k.einladung_anlegen(lena)


# --- eigener Ausführer für scrypt ---

@pytest.mark.messung
def test_anmeldungen_belegen_den_server_nicht(server, monkeypatch):
    url, port, env = server
    echt = konten.hashlib.scrypt
    monkeypatch.setattr(konten.hashlib, "scrypt", lambda *a, **kw: (time.sleep(1.0), echt(*a, **kw))[1])
    ergebnisse = []

    def an(i):
        r = httpx.post(url + "/api/anmeldung/lokal", headers={"Origin": env["LOTWISE_BASIS_URL"]},
                       json={"name": f"niemand{i}", "passwort": "falsch-falsch-falsch"}, timeout=60)
        ergebnisse.append((r.status_code, r.headers.get("retry-after")))
    t = [threading.Thread(target=an, args=(i,)) for i in range(14)]
    for x in t:
        x.start()
    time.sleep(0.5)
    dauern = []
    for _ in range(3):
        t0 = time.monotonic()
        assert httpx.get(url + "/healthz", timeout=10).status_code == 200
        assert httpx.get(url + "/api/einstellungen", headers={"X-Test-Nutzer": "muster"}, timeout=10).status_code == 200
        dauern.append(time.monotonic() - t0)
    for x in t:
        x.join()
    assert max(dauern) < 1
    ueberlast = [e for e in ergebnisse if e[0] == 429 and e[1]]
    assert len(ueberlast) >= 14 - 2 - konten.WARTENDE_MAX


# --- Zwischenablage ---

def test_zwischenablage_unter_dem_datenpfad(tmp_path, monkeypatch):
    import lotwise.__main__ as start
    monkeypatch.setattr(tempfile, "tempdir", None)
    monkeypatch.setenv("TMPDIR", os.environ.get("TMPDIR", tempfile.gettempdir()))   # stellt den Test danach wieder her
    alt = tmp_path / "zwischenablage" / "rest.tmp"
    alt.parent.mkdir()
    alt.write_bytes(b"x")
    ordner = start.zwischenablage(tmp_path)
    assert ordner == tmp_path / "zwischenablage" and ordner.is_dir() and not alt.exists()
    assert tempfile.gettempdir() == str(ordner)
    if os.name != "nt":
        assert oct(ordner.stat().st_mode & 0o777) == "0o700"


def test_voller_datentraeger_klare_meldung(tmp_path):
    app = ms.app(ms.umgebung(tmp_path, basis_url=BASIS))

    @app.post("/api/probe-voll")
    def voll():
        raise OSError(errno.ENOSPC, "voll")
    app.router.routes.insert(0, app.router.routes.pop())
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(ms.umgebung(tmp_path / "x", basis_url=BASIS))) as c:
        r = c.post("/api/probe-voll", json={})
    assert r.status_code == 507 and r.json()["fehler"]["code"] == "speicher_voll"


# --- weitere Fälle ---

def test_kaputte_ca_datei_beim_start(monkeypatch, env, anbieter, tmp_path):
    kaputt = tmp_path / "kaputt.pem"
    kaputt.write_text("kein zertifikat")
    with pytest.raises(StartFehler) as e:
        mit_sso(monkeypatch, env, anbieter, LOTWISE_OIDC_CA_DATEI=str(kaputt))
    assert "LOTWISE_OIDC_CA_DATEI" in str(e.value)


def test_kaputte_kontendatenbank_beim_start(tmp_path):
    env = umgebung(tmp_path / "d")
    (tmp_path / "d" / "konten.sqlite").write_bytes(b"kaputt" * 500)
    with pytest.raises(StartFehler) as e:
        neue_app(env)
    assert "konten.sqlite" in str(e.value)


def test_anbieter_gewechselt_alte_verknuepfung_zaehlt_nicht(monkeypatch, env, tmp_path):
    with Anbieter(tmp_path / "a") as a:
        app = mit_sso(monkeypatch, env, a)
        with client(app) as c:
            anmelden(c)
            sso(c, a, verknuepfen=True, passwort=PW)
            assert c.put("/api/konten/einstellungen", json={"lokal_aus": True}).status_code == 200
    with Anbieter(tmp_path / "b", pfad="/anders/") as b:
        app = mit_sso(monkeypatch, env, b)
        with client(app) as c:
            anmelden(c)


def test_selbst_geloestes_sso_nicht_automatisch_neu(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter, LOTWISE_OIDC_GRUPPE="familie")
    with client(app) as c:
        anmelden(c, "max", PW2)
        sso(c, anbieter, verknuepfen=True, passwort=PW2)
        vid = c.get("/api/konto").json()["verknuepfungen"][0]["id"]
        assert c.request("DELETE", f"/api/konto/sso/{vid}", json={"passwort": PW2}).status_code == 200
    with client(app) as c:
        assert fehler(sso(c, anbieter)) == "kein_konto"
    assert app.state.konten.anzahl() == 2


def test_oidc_start_ohne_bremse_hinterlaesst_nichts(monkeypatch, env, anbieter):
    """Ein Start ist kein Rateversuch. Statt ihn zu bremsen, speichert der Server dafür nichts."""
    app = mit_sso(monkeypatch, env, anbieter)

    def zeilen():
        with app.state.konten._con() as con:
            return {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    with client(app) as c:
        start = lambda: c.post("/api/anmeldung/oidc/start", json={"ziel": "/" + "x" * 400}).status_code      # noqa: E731
        assert start() == 200                                        # legt beim ersten Mal den Schlüssel für das Cookie an
        vorher = zeilen()
        assert {start() for _ in range(80)} == {200}
        assert zeilen() == vorher


def test_sso_loesen_verlangt_passwort(monkeypatch, env, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    with client(app) as c:
        anmelden(c)
        sso(c, anbieter, verknuepfen=True, passwort=PW)
        vid = c.get("/api/konto").json()["verknuepfungen"][0]["id"]
        assert c.request("DELETE", f"/api/konto/sso/{vid}", json={}).status_code == 401
        assert c.request("DELETE", f"/api/konto/sso/{vid}", json={"passwort": "falsch-falsch-falsch"}).status_code == 401
        assert len(c.get("/api/konto").json()["verknuepfungen"]) == 1


def test_lokal_aus_nur_wenn_sso_eingestellt(env):
    k = Konten(Path(env["LOTWISE_PFAD"]), Einstellungen())
    k.sso_verknuepfen(1, "https://a.test", "s1")
    k.sso_aktiv = False
    with pytest.raises(Konflikt):
        k.lokal_setzen(False)


def test_passwort_aendern_gegen_den_geprueften_hash(env, monkeypatch):
    k = Konten(Path(env["LOTWISE_PFAD"]), Einstellungen())
    t = k.sitzung_anlegen(1, "passwort")
    echt = k.bestaetigen

    def dazwischen(i, pw):
        h = echt(i, pw)
        k.passwort_setzen(i, "vom-verwalter-gesetzt")
        return h
    monkeypatch.setattr(k, "bestaetigen", dazwischen)
    with pytest.raises(Konflikt):
        k.passwort_aendern(1, PW, "ganz-neues-wort-1", t)
    assert konten.pruefe_passwort("vom-verwalter-gesetzt", k._hash(1))


def test_basisadresse_unterpfad_gezielt():
    from lotwise.web.app import _basis
    with pytest.raises(StartFehler) as e:
        _basis("https://x.test/lotwise")
    assert "Unterpfad" in str(e.value)
    assert _basis("https://x.test/") == "https://x.test"

"""Eine Datenbank, die neuer ist als der Code, wird nicht geöffnet; ein Umbau läuft auch bei zwei Prozessen nur einmal; ein zweiter
Server auf demselben Datenverzeichnis startet nicht."""
import sqlite3
import subprocess
import sys
import time
import threading

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import __main__ as start, db, konten
from lotwise.betrieb import sperre, zeitplan
from tests.test_betrieb_zeitplan import BASIS, MITTAG, Uhr, env, lage  # noqa: F401  (Fixtures)

NAECHSTE = db.SCHEMA_VERSION + 1      # die erste Umbaustufe, die eine neue Datenbank noch nicht hat


def _version(datei, nr=None):
    con = sqlite3.connect(datei)
    try:
        if nr is not None:
            con.execute(f"PRAGMA user_version = {nr}")
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


# --- neuere Datenbank ---

def test_neuere_datenbank_wird_nicht_geoeffnet_und_nicht_veraendert(tmp_path):
    datei = tmp_path / "d.sqlite"
    db.oeffnen(datei).close()
    _version(datei, db.SCHEMA_VERSION + 1)
    vorher = datei.read_bytes()
    with pytest.raises(db.NeuereDatenbank):
        db.oeffnen(datei)
    assert datei.read_bytes() == vorher
    _version(datei, db.SCHEMA_VERSION)
    db.oeffnen(datei).close()


def test_oberflaeche_nennt_den_grund_und_andere_konten_laufen_weiter(env, lage, caplog):
    app, nutzer, _, _, neu = lage
    _version(ms.datenbank(env, "zweit"), 99)
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env, nutzer="zweit")) as c, caplog.at_level("ERROR"):
        for _ in range(2):                                   # beim ersten Öffnen und danach
            r = c.get("/api/depot")
            assert r.status_code == 503 and r.json()["fehler"]["code"] == "daten_neuer"
            assert "neueren Lotwise-Version" in r.json()["fehler"]["text"]
        assert c.post("/api/buchungen", json={}).status_code == 503
    assert "neuer als diese Lotwise-Version" in caplog.text
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        assert c.get("/api/depot").status_code == 200
    plan = neu(Uhr(MITTAG))
    plan.tick()
    assert plan.zaehler["kurse_nachholen"] == plan.zaehler["wartende"] == plan.zaehler["eingang"] == 1


def test_neuere_kontendatenbank_bricht_den_start_mit_klarer_meldung_ab(tmp_path, monkeypatch, caplog):
    e = ms.umgebung(tmp_path, basis_url=BASIS)
    for k, v in e.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("LOTWISE_ENTWICKLUNG", "0")
    k = konten.Konten(e["LOTWISE_PFAD"], konten.Einstellungen())
    k.liste()
    _version(k.datei, konten.SCHEMA_VERSION + 1)
    monkeypatch.setattr(start.uvicorn.Server, "run", lambda self: pytest.fail("Server wuerde wirklich starten"))
    with caplog.at_level("ERROR"):
        assert start.main([]) == 1
    assert "konten.sqlite" in caplog.text and "neueren Lotwise-Version" in caplog.text
    assert _version(k.datei) == konten.SCHEMA_VERSION + 1


# --- Umbau bei zwei Prozessen ---

def test_umbau_laeuft_bei_zwei_gleichzeitigen_oeffnern_einmal(tmp_path):
    stufen = tmp_path / "m"
    stufen.mkdir()
    (stufen / f"{NAECHSTE:03d}_x.py").write_text(
        "import time\ndef migriere(c):\n    time.sleep(0.5)\n"
        "    c.execute(\"UPDATE einstellung SET wert = CAST(wert AS INTEGER) + 100 WHERE schluessel = 'datenstand'\")\n", encoding="utf-8")
    datei, aus = tmp_path / "d.sqlite", []
    db.oeffnen(datei).close()

    def oeffnen():
        try:
            db.oeffnen(datei, migrationen=stufen).close()
            aus.append("ok")
        except Exception as e:
            aus.append(type(e).__name__)
    faeden = [threading.Thread(target=oeffnen) for _ in range(2)]
    for f in faeden:
        f.start()
    for f in faeden:
        f.join()
    assert aus == ["ok", "ok"] and _version(datei) == NAECHSTE
    con = sqlite3.connect(datei)
    assert con.execute("SELECT wert FROM einstellung WHERE schluessel = 'datenstand'").fetchone()[0] in ("100", 100)
    con.close()


def test_scheiternder_umbau_fuellt_den_datentraeger_nicht(tmp_path):
    stufen = tmp_path / "m"
    stufen.mkdir()
    (stufen / f"{NAECHSTE:03d}_kaputt.sql").write_text("SELECT * FROM gibtsnicht;", encoding="utf-8")
    datei = tmp_path / "d.sqlite"
    db.oeffnen(datei).close()
    erste = None
    for _ in range(5):
        with pytest.raises(sqlite3.Error):
            db.oeffnen(datei, migrationen=stufen)
        kopien = sorted(p.name for p in (tmp_path / "sicherung").iterdir())
        erste = erste or kopien[0]
    assert len(kopien) == 2 and kopien[0] == erste


# --- zwei Server ---

HALTER = "import sys; from lotwise.betrieb import sperre; s = sperre.nehmen(sys.argv[1]); print('da', flush=True); sys.stdin.read()"


def _anderer_prozess(pfad):
    p = subprocess.Popen([sys.executable, "-c", HALTER, str(pfad)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "da"
    return p


def test_zweiter_server_startet_nicht_und_ruehrt_nichts_an(tmp_path, monkeypatch, caplog):
    e = ms.umgebung(tmp_path, basis_url=BASIS)
    for k, v in e.items():
        monkeypatch.setenv(k, v)
    pfad = start.Path(e["LOTWISE_PFAD"])
    (pfad / "zwischenablage").mkdir(exist_ok=True)
    (pfad / "zwischenablage" / "upload").write_text("laeuft gerade")
    gestartet = []
    monkeypatch.setattr(start.uvicorn.Server, "run", lambda self: gestartet.append(1))
    p = _anderer_prozess(pfad)
    try:
        with caplog.at_level("ERROR"):
            assert start.main([]) == 1
        assert not gestartet and "laeuft schon" in caplog.text
        assert (pfad / "zwischenablage" / "upload").exists()
    finally:
        p.kill()                                             # hartes Ende: die Sperre bleibt nicht hängen
        p.wait()
        p.stdin.close()
        p.stdout.close()
    for _ in range(100):                                     # Windows gibt die Sperre eines beendeten Prozesses etwas verzögert frei
        try:
            sperre.nehmen(pfad).close()
            break
        except sperre.Belegt:
            time.sleep(0.1)
    assert start.main([]) == 0 and start.main([]) == 0 and len(gestartet) == 2   # nach dem Ende wieder frei


def test_ohne_unterstuetzung_fuer_sperren_startet_die_app_mit_warnung(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(sperre, "_sperren", lambda f: (_ for _ in ()).throw(OSError(95, "nicht unterstuetzt")))
    with caplog.at_level("WARNING"):
        sperre.nehmen(tmp_path).close()
    assert "sperre" in caplog.text


def test_belegter_port_wird_beim_namen_genannt(tmp_path, monkeypatch, caplog):
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        for k, v in ms.umgebung(tmp_path, muster=False, port=port, entwicklung=True).items():
            monkeypatch.setenv(k, v)
        monkeypatch.setattr(start.uvicorn.Server, "run", lambda self: pytest.fail("Server wuerde wirklich starten"))
        with caplog.at_level("ERROR"):
            assert start.main([]) == 1
    assert f"Port {port} ist schon belegt" in caplog.text and "--port" in caplog.text

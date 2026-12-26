"""Anschluss: Befehle in __main__ und Lebenslauf des Zeitplans an der App."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import __main__ as start
from lotwise.betrieb import zeitplan

BASIS = "https://depot.muster.test"


@pytest.fixture(autouse=True)
def nie_echter_server(monkeypatch):
    """Ein Start, der wider Erwarten durchläuft, endet als Fehler statt endlos zu laufen."""
    monkeypatch.setattr(start.uvicorn.Server, "run", lambda self: pytest.fail("Server wuerde wirklich starten"))


def test_befehle_sicherung_und_pruefen(tmp_path, monkeypatch, capsys):
    ms.umgebung(tmp_path, muster=False, basis_url=BASIS)
    monkeypatch.setenv("LOTWISE_PFAD", str(tmp_path))
    assert start.main(["sicherung"]) == 0 and "nutzer-muster: ok" in capsys.readouterr().out
    kopie = next((tmp_path / "sicherung" / "nutzer-muster" / "taeglich").iterdir())
    assert start.main(["pruefen", "--db", str(kopie)]) == 0 and "hash " in capsys.readouterr().out


def test_zeitplan_startet_und_endet_mit_der_app(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS)
    app = ms.app(env)
    plan = zeitplan.anbinden(app, env={})
    assert plan._thread is None
    with TestClient(app, base_url=BASIS) as c:
        assert plan._thread.is_alive() and c.get("/healthz").status_code == 200
    assert not plan._thread.is_alive()


def test_falsche_einstellung_bricht_den_start_ab(tmp_path, monkeypatch):
    env = ms.umgebung(tmp_path, basis_url=BASIS)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("LOTWISE_ZEIT_KURSE", "abends")
    assert start.main([]) == 1


def test_datenpfad_ohne_schreibrecht_gibt_eine_verstaendliche_meldung(tmp_path, monkeypatch, caplog):
    env = ms.umgebung(tmp_path, basis_url=BASIS)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(start.os, "access", lambda p, m: False)
    with caplog.at_level("ERROR"):
        assert start.main([]) == 1
    assert "nicht beschreibbar" in caplog.text and "10001" in caplog.text


def test_fehlender_datenpfad_wird_angelegt(tmp_path, monkeypatch):
    env = ms.umgebung(tmp_path / "x", basis_url=BASIS)
    env["LOTWISE_PFAD"] = str(tmp_path / "neu" / "daten")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("LOTWISE_ZEIT_KURSE", "abends")   # stoppt den Start nach der Prüfung des Datenpfads
    assert start.main([]) == 1 and (tmp_path / "neu" / "daten").is_dir()


@pytest.mark.parametrize("fehler, wort, nicht", [
    (sqlite3.OperationalError("database or disk is full"), "nicht verfuegbar", "beschaedigt"),
    (sqlite3.OperationalError("database is locked"), "nicht verfuegbar", "beschaedigt"),
    (OSError(28, "No space left on device"), "nicht verfuegbar", "beschaedigt"),
    (sqlite3.DatabaseError("database disk image is malformed"), "beschaedigt", "nicht verfuegbar")])
def test_voller_speicher_heisst_nicht_beschaedigte_anmeldung(tmp_path, monkeypatch, caplog, fehler, wort, nicht):
    """Sonst holte der Betreiber grundlos eine alte Anmeldung zurück und verlöre neuere Konten und Passwörter."""
    from lotwise import konten
    for k, v in ms.umgebung(tmp_path, basis_url="https://depot.muster.test").items():
        monkeypatch.setenv(k, v)

    def scheitert(self):
        raise fehler
    monkeypatch.setattr(konten.Konten, "starten", scheitert)
    with caplog.at_level("ERROR"):
        assert start.main([]) == 1
    assert wort in caplog.text and nicht not in caplog.text
    assert ("wiederherstellen anmeldung" in caplog.text) == (wort == "beschaedigt")

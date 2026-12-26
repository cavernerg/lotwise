"""Trennung der Konten: zwei Nutzer, jede Route; keiner sieht oder ändert etwas vom anderen,
auch nicht über Zwischenspeicher, ETag oder Fehlermeldung."""
import re
import threading

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from tests.muster import depot as muster
from tests.test_web_schutz import api_routen

BASIS = "https://depot.muster.test"
FREMD = (*(p["isin"] for p in muster.PAPIERE), *(p["name"] for p in muster.PAPIERE))   # nicht "ZZ00": die Importvorlage hat ein Beispiel


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def app(env):
    return ms.app(env)


@pytest.fixture
def a(app, env):
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env, nutzer="muster")) as c:
        yield c


@pytest.fixture
def b(app, env):
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env, nutzer="zweit")) as c:
        yield c


def _stand(env, nutzer="muster"):
    con = db.oeffnen(ms.datenbank(env, nutzer))
    try:
        return db.datenstand(con), con.execute("SELECT count(*) FROM buchung").fetchone()[0], \
            con.execute("SELECT count(*) FROM korrektur").fetchone()[0], con.execute("SELECT count(*) FROM papier WHERE isin NOT LIKE 'IDX-%'").fetchone()[0]   # Vergleichsindizes beim ersten Öffnen
    finally:
        con.close()


def _sauber(text):
    for w in FREMD:
        assert w not in text, w


def test_jede_route_als_zweiter_nutzer(app, env, a, b):
    kid = a.post("/api/buchungen/4/korrekturen", json={"aenderungen": {"notiz": "x"}}).json()["korrekturen"][0]
    a.get("/api/depot")                                   # Zwischenspeicher von A gefüllt
    vorher = _stand(env)
    werte = {"buchung_id": "1", "korrektur_id": str(kid), "isin": "ZZ00WELT0001", "dokument_id": "1"}
    aufrufe = 0
    for r in api_routen(app):
        pfad = re.sub(r"\{(\w+)\}", lambda m: werte.get(m.group(1), "1"), r.path)
        for methode in r.methods:
            for inhalt in ({}, {"buchung": {"art": "kauf", "isin": "ZZ00WELT0001", "datum": "2026-12-01", "stueck": 1, "netto": 1},
                               "aenderungen": {"netto": 1}, "felder": {"name": "x"}, "einstellungen": {"verbrauchsfolge": "lifo"}}):
                antwort = b.request(methode, pfad, json=inhalt if methode not in ("GET", "HEAD") else None)
                aufrufe += 1
                assert antwort.status_code != 500, (methode, pfad)
                _sauber(antwort.text)
    assert aufrufe > 30
    assert _stand(env) == vorher
    assert a.get("/api/einstellungen").json()["einstellungen"]["verbrauchsfolge"] == "fifo"


def test_fremde_ids_wie_unbekannte(a, b):
    """Fehlermeldung verrät nicht, dass es die ID beim anderen gibt."""
    fremd, unbekannt = b.get("/api/buchungen/1"), b.get("/api/buchungen/99999")
    assert fremd.status_code == unbekannt.status_code == 404 and fremd.json() == unbekannt.json()
    fremd, unbekannt = b.get("/api/papiere/ZZ00WELT0001"), b.get("/api/papiere/ZZ00NEUE0099")
    assert fremd.status_code == 404 and fremd.json()["fehler"] == unbekannt.json()["fehler"]
    assert b.request("DELETE", "/api/buchungen/1").status_code == 404
    assert a.get("/api/buchungen/1").json()["buchung"]["aktiv"] is True


def test_depot_zwischenspeicher_und_etag_je_nutzer(a, b):
    ra = a.get("/api/depot")
    rb = b.get("/api/depot")
    assert rb.json()["tranchen"] == [] and rb.json()["muster"] is False
    _sauber(rb.text)
    assert ra.headers["etag"] != rb.headers["etag"]
    r = b.get("/api/depot", headers={"If-None-Match": ra.headers["etag"]})
    assert r.status_code == 200 and r.json()["tranchen"] == []
    assert "Cookie" in r.headers["vary"]
    assert a.get("/api/depot", headers={"If-None-Match": ra.headers["etag"]}).status_code == 304
    assert a.get("/api/depot").json()["tranchen"]


def test_schreiben_bleibt_beim_eigenen_nutzer(env, a, b):
    vorher = _stand(env)
    etag_a = a.get("/api/depot").headers["etag"]
    assert b.post("/api/papiere", json={"papier": {"isin": "ZZ00NEUE0012"}}).status_code == 201
    assert b.put("/api/einstellungen", json={"einstellungen": {"verbrauchsfolge": "lifo"}}).status_code == 200
    assert _stand(env) == vorher
    assert a.get("/api/depot", headers={"If-None-Match": etag_a}).status_code == 304
    assert a.get("/api/einstellungen").json()["einstellungen"]["verbrauchsfolge"] == "fifo"
    assert "ZZ00NEUE0012" not in a.get("/api/papiere").text
    sb, sa = b.get("/api/status").json(), a.get("/api/status").json()
    assert (sa["muster"], sb["muster"]) == (True, False) and sb["datenstand"] == _stand(env, "zweit")[0]


def test_schreibsperre_je_nutzer(app, env, a, b):
    """Hält A seine Schreibsperre, schreibt B trotzdem."""
    from lotwise.web.app import schreibsperre
    from lotwise.web.schutz import Nutzer
    sperre, ergebnis = schreibsperre(app, Nutzer("muster", "m", True, ms.datenbank(env).parent)), []
    with sperre:
        t = threading.Thread(target=lambda: ergebnis.append(
            b.put("/api/einstellungen", json={"einstellungen": {"verbrauchsfolge": "lifo"}}).status_code))
        t.start()
        t.join(10)
        rechtzeitig = not t.is_alive()
    t.join()
    assert rechtzeitig and ergebnis == [200]

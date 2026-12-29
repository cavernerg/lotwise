"""Statische Oberfläche aus oberflaeche/: MIME-Typen, Cache-Kopfzeilen, kein Weg nach draußen."""
import pytest
from fastapi.testclient import TestClient

import muster_server as ms

BASIS = "https://depot.muster.test"
DATEIEN = {"index.html": "<!doctype html><title>Depot</title>", "js/app.js": "export const a = 1;\n", "app.css": "body{}\n",
           "bild.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>", "js/engine.mjs": "export {};\n"}


@pytest.fixture
def c(tmp_path):
    env = ms.umgebung(tmp_path, muster=False, basis_url=BASIS)
    ordner = tmp_path / "oberflaeche"
    for name, inhalt in DATEIEN.items():
        (ordner / name).parent.mkdir(parents=True, exist_ok=True)
        (ordner / name).write_text(inhalt, encoding="utf-8")
    env["LOTWISE_OBERFLAECHE"] = str(ordner)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env, False)) as c:
        yield c


@pytest.mark.parametrize("pfad, typ", [("/", "text/html; charset=utf-8"), ("/index.html", "text/html; charset=utf-8"),
                                       ("/js/app.js", "text/javascript; charset=utf-8"), ("/js/engine.mjs", "text/javascript; charset=utf-8"),
                                       ("/app.css", "text/css; charset=utf-8"), ("/bild.svg", "image/svg+xml")])
def test_typ_und_cache(c, pfad, typ):
    r = c.get(pfad)
    assert r.status_code == 200
    assert r.headers["content-type"] == typ
    assert r.headers["cache-control"] == ("no-store" if typ.startswith("text/html") else "no-cache")      # „Zurück“ nach dem Abmelden fragt den Server
    assert r.headers["etag"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert c.get(pfad, headers={"If-None-Match": r.headers["etag"]}).status_code == 304


def test_inhalt(c):
    assert c.get("/").text == DATEIEN["index.html"]


@pytest.mark.parametrize("pfad", ["/../nutzer/muster/depot.sqlite", "/%2e%2e/nutzer/muster/depot.sqlite",
                                  "/js/../../nutzer/muster/depot.sqlite", "/..%5cnutzer%5cmuster%5cdepot.sqlite",
                                  "/nutzer/muster/depot.sqlite", "/gibt-es-nicht.js"])
def test_kein_weg_nach_draussen(c, pfad):
    r = c.get(pfad)
    assert r.status_code in (400, 404)               # 400: Schutz weist Punkte und kodierte Formen im Pfad ab
    assert "SQLite" not in r.text


def test_api_bleibt_vorn(c):
    r = c.get("/api/gibt-es-nicht")
    assert r.status_code == 404 and r.json()["fehler"]["code"] == "nicht_gefunden"
    assert c.get("/api/einstellungen").status_code == 200


@pytest.mark.parametrize("modul", ["lotwise.konten", "lotwise.web.routen_import"])
def test_start_bricht_ab_wenn_ein_modul_fehlt(tmp_path, monkeypatch, modul):
    """Eine unvollständige Installation soll nicht ohne Anmeldung oder ohne einen Teil der Schnittstelle weiterlaufen."""
    import sys
    env = ms.umgebung(tmp_path, muster=False, basis_url=BASIS)
    monkeypatch.delitem(sys.modules, modul, raising=False)
    monkeypatch.setitem(sys.modules, modul, None)      # so verhält sich `import` bei einer fehlenden Datei
    monkeypatch.delattr(sys.modules[modul.rpartition(".")[0]], modul.rpartition(".")[2], raising=False)
    with pytest.raises(ModuleNotFoundError):
        ms.app(env)

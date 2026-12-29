"""GET /api/export/{format}: Formate, Anhang, Dateiname mit Folge, Konten getrennt, ohne Anmeldung nichts."""
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

import muster_server as ms

BASIS = "https://depot.muster.test"


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def c(env):
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c


@pytest.mark.parametrize("name,typ", [("pp-depot.csv", "text/csv"), ("pp-konto.csv", "text/csv"), ("wealthfolio.csv", "text/csv"),
                                      ("gesamt.zip", "application/zip"), ("belege.zip", "application/zip")])
def test_alle_formate_als_anhang(c, name, typ):
    r = c.get(f"/api/export/{name}")
    assert r.status_code == 200 and r.headers["content-type"].startswith(typ)
    assert r.headers["content-disposition"] == f'attachment; filename="{name}"'
    assert r.headers["cache-control"] == "no-store" and len(r.content) > 50


def _kopf(r):
    return json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("lotwise-gesamt.json"))


def test_gesamt_ist_gueltiges_json_und_zip_ein_zip(c):
    d = _kopf(c.get("/api/export/gesamt.zip"))
    assert d["format"] == "lotwise-gesamt" and any(t["name"] == "buchung" and t["zeilen"] for t in d["tabellen"])
    assert c.get("/api/export/gesamt.json").status_code == 404
    z = zipfile.ZipFile(io.BytesIO(c.get("/api/export/belege.zip").content))
    assert "FEHLT.txt" in z.namelist()   # das Musterdepot hat erfundene Belege ohne Dateien


def test_folge_im_dateinamen(c):
    assert c.put("/api/einstellungen", json={"einstellungen": {"verbrauchsfolge": "lifo"}}).status_code == 200
    assert 'filename="pp-depot-lifo.csv"' in c.get("/api/export/pp-depot.csv").headers["content-disposition"]
    assert "[lotwise folge=lifo" in c.get("/api/export/wealthfolio.csv").text
    assert _kopf(c.get("/api/export/gesamt.zip"))["folge"] == "lifo"


def test_unbekanntes_format_404(c):
    r = c.get("/api/export/xyz.csv")
    assert r.status_code == 404 and r.json()["fehler"]["code"] == "nicht_gefunden"


def test_konten_getrennt(env):
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env, nutzer="zweit")) as z:
        d = _kopf(z.get("/api/export/gesamt.zip"))
        assert [t["zeilen"] for t in d["tabellen"] if t["name"] == "buchung"] == [0]
        assert z.get("/api/export/pp-depot.csv").text.count("\n") == 1   # nur die Kopfzeile


def test_ohne_anmeldung_401(env):
    with TestClient(ms.app(env), base_url=BASIS) as c:
        assert c.get("/api/export/gesamt.zip").status_code == 401


def test_belege_in_teilen(env, monkeypatch):
    from lotwise.ausgabe import export_belege
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        assert c.get("/api/export/belege").json() == {"teile": 1}
        monkeypatch.setattr(export_belege, "TEIL_DATEIEN", 10)
        n = c.get("/api/export/belege").json()["teile"]
        assert n > 1
        r = c.get("/api/export/belege.zip")                       # nie still nur einen Teil liefern
        assert r.status_code == 422 and "teil" in r.json()["fehler"]["felder"]
        r = c.get("/api/export/belege.zip?teil=2")
        assert r.status_code == 200 and f'filename="belege-teil-2-von-{n}.zip"' in r.headers["content-disposition"]
        for falsch in ("0", str(n + 1)):
            assert c.get(f"/api/export/belege.zip?teil={falsch}").status_code == 422


@pytest.mark.parametrize("pfad", ["/api/export/gesamt.zip", "/api/export/belege.zip", "/api/export/pp-depot.csv", "/api/bewegungen.csv", "/api/depot"])
def test_download_nur_von_der_eigenen_seite(c, pfad):
    """Ein Link auf einer fremden Seite löst keinen Download aus; Lesezeichen, getippte Adressen und Programme ohne die Kopfzeile gehen."""
    for wert, status in (("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200), (None, 200)):
        r = c.get(pfad, headers={"Sec-Fetch-Site": wert} if wert else {})
        assert r.status_code == status and (status == 200 or r.content == b""), wert

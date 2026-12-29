"""GET /api/status (api_formate.md 12, ohne Finanzdaten), /healthz, Einstellungen (10)."""
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.web import routen_status

BASIS = "https://depot.muster.test"


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def c(env):
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c


@pytest.fixture
def con(env):
    con = db.oeffnen(ms.datenbank(env))
    yield con
    con.close()


def test_status(c, con):
    con.executemany("INSERT INTO lauf(aufgabe, start, ende, ergebnis) VALUES (?,?,?,?)", [
        ("kurse_tag", "2026-12-14T23:15:00", "2026-12-14T23:15:30", "ok"), ("kurse_tag", "2026-12-15T23:15:00", "2026-12-15T23:15:40", "ok"),
        ("eingang", "2026-12-16T09:59:00", "2026-12-16T09:59:01", "ok"), ("sicherung", "2026-12-15T23:45:00", None, "fehler")])
    con.execute("UPDATE kurs SET status = 'gesperrt' WHERE (papier_id, datum) IN (SELECT papier_id, datum FROM kurs WHERE datum < '2020-01-01' LIMIT 2)")
    r = c.get("/api/status")
    assert r.status_code == 200
    s = r.json()
    assert s["name"] == "Lotwise"
    assert s["version"] == "test" and s["schema_version"] == db.SCHEMA_VERSION and s["datenstand"] == db.datenstand(con)
    assert s["kurse"] == {"bis": "2026-12-15", "letzter_lauf": "2026-12-15T23:15:40Z", "ergebnis": "ok", "veraltet": 0, "gesperrt": 2, "abgelehnt": False,
                          "nachholen": None}
    assert s["devisen_stand"] == "2026-12-15"
    offen = con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    assert s["pruefliste"]["offen"] == offen == sum(s["pruefliste"]["je_art"].values()) and s["pruefliste"]["wartend"] == 0
    assert s["abgleich"] == {"letzter_stichtag": None, "abweichungen": 0, "je_depot": []}
    assert s["eingangsordner"] == {"letzter_lauf": "2026-12-16T09:59:01Z", "ergebnis": "ok"}
    assert [x["aufgabe"] for x in s["laeufe"]] == ["eingang", "kurse_tag", "sicherung"]
    assert s["laeufe"][1]["start"] == "2026-12-15T23:15:00Z" and s["laeufe"][2]["ende"] is None
    assert s["zustand"] == "warnung" and s["gruende"] == ["sicherung"]
    assert s["muster"] is True and s["entwicklung"] is False and s["ki"] is True
    assert s["belege"] == {"wartend": 0}
    assert "ZZ00" not in r.text


def test_status_ok_ohne_laeufe(c):
    s = c.get("/api/status").json()
    assert s["zustand"] == "ok" and s["gruende"] == [] and s["laeufe"] == []
    assert s["kurse"]["letzter_lauf"] is None


@pytest.mark.parametrize("stand,zeigt", [("voll", None), ("teilweise", "teilweise"), ("fehlt", "fehlt"), (None, None)])
def test_fehlende_abschottung_des_lesers_steht_im_status_des_verwalters(c, monkeypatch, stand, zeigt):
    monkeypatch.setattr(routen_status.sperren, "stand", lambda: stand)
    monkeypatch.setattr(routen_status, "_verwalter", lambda request: True)
    assert c.get("/api/status").json()["leseschutz"] == zeigt
    monkeypatch.setattr(routen_status, "_verwalter", lambda request: False)
    assert c.get("/api/status").json()["leseschutz"] is None


def test_healthz_ohne_datenpfad_503_und_legt_nichts_an(env, tmp_path):
    env["LOTWISE_PFAD"] = str(tmp_path / "fehlt")
    with TestClient(ms.app(env), base_url=BASIS) as c:
        r = c.get("/healthz")
        assert r.status_code == 503 and r.json() == {"ok": False}
    assert not (tmp_path / "fehlt").exists()


def test_healthz_kaputte_kontendatenbank_503(env, tmp_path, c):
    (tmp_path / "konten.sqlite").write_bytes(b"kein SQLite")
    assert c.get("/healthz").status_code == 503


def test_einstellungen(c, con):
    alt = c.get("/api/depot").json()["tranchen"]
    assert c.get("/api/einstellungen").json() == {"einstellungen": {"verbrauchsfolge": "fifo"}}
    vorher = db.datenstand(con)
    r = c.put("/api/einstellungen", json={"einstellungen": {"verbrauchsfolge": "lifo"}})
    assert r.json() == {"einstellungen": {"verbrauchsfolge": "lifo"}, "datenstand": vorher + 1}
    assert c.get("/api/depot").json()["tranchen"] != alt
    c.put("/api/einstellungen", json={"einstellungen": {"verbrauchsfolge": "fifo"}})
    assert c.get("/api/depot").json()["tranchen"] == alt


@pytest.mark.parametrize("inhalt, status", [({"einstellungen": {"verbrauchsfolge": "zufall"}}, 422),
                                             ({"einstellungen": {"farbe": "blau"}}, 422), ({"einstellungen": "lifo"}, 400), ({}, 400)])
def test_einstellungen_falsch(c, inhalt, status):
    r = c.put("/api/einstellungen", json=inhalt)
    assert r.status_code == status
    assert c.get("/api/einstellungen").json()["einstellungen"]["verbrauchsfolge"] == "fifo"


def test_status_nennt_version_und_quellcode(env):
    import lotwise
    with TestClient(ms.app({**env, "LOTWISE_VERSION": "", "LOTWISE_QUELLCODE_URL": "https://code.example.org/lotwise"}),
                    base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        s = c.get("/api/status").json()
    assert s["quellcode"] == "https://code.example.org/lotwise"
    del env["LOTWISE_VERSION"]
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        s = c.get("/api/status").json()
    assert s["version"] == lotwise.__version__ and s["quellcode"] is None

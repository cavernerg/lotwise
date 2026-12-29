"""GET /api/depot (api_formate.md 3): Inhalt, gzip, ETag aus datenstand und Version, 304, Zwischenspeicher."""
import datetime as dt
import zoneinfo

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.ausgabe import depot_json
from lotwise.kern.ableitung import ableiten
from lotwise.web import routen_status
from tests.muster.depot import leere_db, papier, roh

BASIS = "https://depot.muster.test"
FELDER = {"ohne_papier", "version", "datenstand", "stand", "folge", "tage", "papiere", "kurse", "kursstand", "index", "index_standard", "splits", "konto",
          "tranchen", "hinweise", "kontofluss", "muster"}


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


def test_inhalt(c, con):
    r = c.get("/api/depot")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    d = r.json()
    assert set(d) == FELDER
    assert d["version"] == "test" and d["datenstand"] == db.datenstand(con) and d["folge"] == "fifo" and d["muster"] is True
    assert d["stand"] == "2026-12-15" == d["tage"][-1]
    e = ableiten(con, depot_json.reihen.kurs_eur(con))
    # `probe`, `offene_fragen` und `fragen_wartend` kommen dazu (test_ausgabe_belegt.py), sonst ist jede Angabe die der Ableitung
    ohne = lambda x: {k: v for k, v in x.items() if k not in ("probe", "offene_fragen", "fragen_wartend")}
    for t in d["tranchen"]:
        assert all({"probe", "offene_fragen", "fragen_wartend"} <= set(x) for x in (t, *t["abgaenge"], *t["ertraege"]))
    assert [{**ohne(t), "abgaenge": [*map(ohne, t["abgaenge"])], "ertraege": [*map(ohne, t["ertraege"])]} for t in d["tranchen"]] == e.tranchen
    assert d["konto"] == e.konto and d["hinweise"] == e.hinweise
    assert "ZZ00WELT0001" in d["kurse"] and all(len(k) == len(d["tage"]) for k in d["kurse"].values())
    assert set(d["papiere"]) >= set(d["kurse"])
    p = d["papiere"]["ZZ00KUPF0007"]
    assert p["einheit"] == "prozent" and p["name"].startswith("Kupferberg") and "id" not in p
    assert "ZZ00INDX0099" not in d["papiere"]
    assert d["papiere"]["ZZ00MUST0010"]["hat_marktkurs"] is False


def test_gzip_etag_und_kopfzeilen(c, con):
    r = c.get("/api/depot")
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["etag"] == depot_json.etag(db.datenstand(con), "test", "muster")
    assert r.headers["etag"].startswith(f'"{db.datenstand(con)}-test-')
    assert r.headers["cache-control"] == "no-store"
    assert int(r.headers["content-length"]) < len(r.content) / 3


@pytest.mark.parametrize("vorlage", ['{}', 'W/{}', '"1-test", {}', '*'])
def test_304_wenn_unveraendert(c, vorlage):
    etag = c.get("/api/depot").headers["etag"]
    r = c.get("/api/depot", headers={"If-None-Match": vorlage.format(etag)})
    assert r.status_code == 304
    assert r.content == b"" and r.headers["etag"] == etag


def test_neuer_stand_nach_schreiben(c):
    alt = c.get("/api/depot").headers["etag"]
    assert c.put("/api/einstellungen", json={"einstellungen": {"verbrauchsfolge": "lifo"}}).status_code == 200
    r = c.get("/api/depot", headers={"If-None-Match": alt})
    assert r.status_code == 200 and r.headers["etag"] != alt
    assert r.json()["folge"] == "lifo"


def test_andere_version_anderes_etag(env, c):
    alt = c.get("/api/depot").headers["etag"]
    env["LOTWISE_VERSION"] = "neu"
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c2:
        r = c2.get("/api/depot", headers={"If-None-Match": alt})
        assert r.status_code == 200 and r.headers["etag"] != alt


def test_zwischenspeicher(c, monkeypatch):
    gebaut = []
    echt = depot_json.daten
    monkeypatch.setattr(depot_json, "daten", lambda *a: gebaut.append(1) or echt(*a))
    erst = c.get("/api/depot").content
    assert c.get("/api/depot").content == erst
    assert len(gebaut) == 1


def test_leeres_depot(tmp_path):
    env = ms.umgebung(tmp_path, muster=False, basis_url=BASIS)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        d = c.get("/api/depot").json()
        assert d["tranchen"] == [] and d["kurse"] == {} and d["muster"] is False


# --- Buchungen nach dem letzten Kurstag ---

def _umgeschichtet(tmp_path):
    """Freitag 2026-12-11 letzter Kurs (10 €); Montag A für 1.000 € verkauft, B für 1.000 € gekauft."""
    c = leere_db(tmp_path / "u.sqlite")
    papier(c, "ZZ00AAAA0001", pid=1)
    papier(c, "ZZ00BBBB0002", pid=2)
    for pid in (1, 2):
        for tag in ("2026-12-10", "2026-12-11"):
            c.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?,'hand',10,'EUR','ok')", (pid, tag))
    roh(c, "kauf", "2026-12-10", 1, stueck_e6=100_000_000, netto_ct=100_000)
    roh(c, "verkauf", "2026-12-14", 1, stueck_e6=100_000_000, netto_ct=100_000)
    roh(c, "kauf", "2026-12-14", 2, stueck_e6=100_000_000, netto_ct=100_000)
    return c


def test_stand_reicht_bis_zur_letzten_buchung(tmp_path):
    c = _umgeschichtet(tmp_path)
    d = depot_json.daten(c, "t", "2026-12-15")
    assert d["stand"] == d["tage"][-1] == "2026-12-14"
    assert d["kurse"]["ZZ00BBBB0002"][-1] == 10                                    # letzter Kurs gilt weiter
    assert {s["datum"] for s in d["kursstand"].values()} == {"2026-12-11"}         # die Kurse bleiben von Freitag
    assert routen_status._kursstand(c, "2026-12-15")[0] == "2026-12-11"


def test_stand_nie_in_der_zukunft_und_nicht_vor_dem_letzten_kurs(tmp_path):
    c = _umgeschichtet(tmp_path)
    roh(c, "kauf", "2027-03-01", 2, stueck_e6=1_000_000, netto_ct=1_000)
    assert depot_json.daten(c, "t", "2026-12-15")["stand"] == "2026-12-14"
    c.execute("UPDATE buchung SET aktiv = 0 WHERE datum >= '2026-12-14'")
    assert depot_json.daten(c, "t", "2026-12-15")["stand"] == "2026-12-11"


def test_stand_am_wochenende_steht_auf_der_achse(tmp_path):
    c = _umgeschichtet(tmp_path)
    roh(c, "kauf", "2026-12-19", 2, stueck_e6=1_000_000, netto_ct=1_000)           # Samstag
    d = depot_json.daten(c, "t", "2026-12-20")
    assert d["stand"] == d["tage"][-1] == "2026-12-19" and d["tage"][-2] == "2026-12-18"
    assert all(len(k) == len(d["tage"]) for k in d["kurse"].values())


def test_etag_wechselt_mit_dem_tag(tmp_path):
    """Eine vordatierte Buchung zählt ab ihrem Tag, ohne dass jemand schreibt: der alte ETag darf dann nicht mehr passen."""
    a, b = (depot_json.etag(7, "t", "n", tag) for tag in ("2026-12-15", "2026-12-16"))
    assert a != b and a == depot_json.etag(7, "t", "n", "2026-12-15")


@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Pacific/Pago_Pago"])
def test_heute_ist_der_tag_in_der_zeitzone_der_app(env, zone):
    """Die beiden Zonen liegen 25 Stunden auseinander: In mindestens einer ist ein anderer Tag als auf der Uhr des Systems."""
    env = {**env, "LOTWISE_ZEITZONE": zone}
    tage, con = [(dt.datetime.now(zoneinfo.ZoneInfo(zone)).date() + dt.timedelta(n)).isoformat() for n in (0, 1)], db.oeffnen(ms.datenbank(env))
    db.schreibe(con, lambda c: [roh(c, "kauf", t, 1, stueck_e6=1_000_000, netto_ct=100) for t in tage])
    heute = dt.datetime.now(zoneinfo.ZoneInfo(zone)).date().isoformat()
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        r = c.get("/api/depot")
        assert r.json()["stand"] == heute                       # der Kauf von heute zählt schon, der von morgen noch nicht
        assert r.headers["etag"] == depot_json.etag(db.datenstand(con), "test", "muster", heute)
        assert c.get("/api/depot", headers={"If-None-Match": r.headers["etag"]}).status_code == 304
    con.close()

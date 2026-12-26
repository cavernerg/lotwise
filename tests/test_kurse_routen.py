"""Routen Kurse (api_formate.md 8), Abgleich (9) und Stammdaten-Vorschlag bei unbekannter ISIN (7), in der echten App
mit dem Musterdepot."""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.abgleich import bank
from tests.muster.depot import dokument
from tests.test_kurse_quellen import chart
from tests.test_kurse_stammdaten import Netz, suche_antwort

BASIS = "https://depot.muster.test"


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def app(env):
    return ms.app(env)


@pytest.fixture
def c(app, env):
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c


@pytest.fixture
def con(env, c):
    con = db.oeffnen(ms.datenbank(env))
    yield con
    con.close()


def test_kurse_rohwerte(c):
    r = c.get("/api/kurse", params={"isin": "ZZ00POLA0004", "von": "2022-08-01", "bis": "2022-08-31"}).json()
    assert r["anzahl"] == len(r["kurse"]) >= 4
    k = r["kurse"][0]
    assert set(k) == {"isin", "datum", "quelle", "kurs", "roh", "waehrung", "status", "grund"}
    assert (k["isin"], k["quelle"], k["waehrung"], k["status"]) == ("ZZ00POLA0004", "yahoo", "USD", "ok")
    assert all("2022-08-01" <= x["datum"] <= "2022-08-31" for x in r["kurse"])


def test_kurse_unbekannt_404_und_ohne_isin_400(c):
    assert c.get("/api/kurse", params={"isin": "ZZ00NIX00000"}).status_code == 404
    assert c.get("/api/kurse").status_code in (400, 422)


def test_handkurs(c, con):
    vorher = db.datenstand(con)
    r = c.post("/api/kurse", json={"kurs": {"isin": "ZZ00MUST0010", "datum": "2026-12-15", "kurs": 0.42, "waehrung": "EUR"},
                                   "grund": "Kurs der Bank"})
    assert r.status_code == 201
    d = r.json()
    assert d["kurs"] == {"isin": "ZZ00MUST0010", "datum": "2026-12-15", "quelle": "hand", "kurs": 0.42, "roh": None,
                         "waehrung": "EUR", "status": "ok", "grund": "Kurs der Bank"}
    assert d["datenstand"] == vorher + 1
    r = c.post("/api/kurse", json={"kurs": {"isin": "ZZ00MUST0010", "datum": "2026-12-15", "kurs": 0.5}})
    assert r.status_code == 201 and r.json()["kurs"]["kurs"] == 0.5 and r.json()["kurs"]["grund"] == "eigene Angabe"
    from lotwise.kurse import reihen
    assert reihen.alle(con, reihen.tage("2026-12-01", "2026-12-15"))["kursstand"]["ZZ00MUST0010"]["quelle"] == "hand"


@pytest.mark.parametrize("kurs, feld", [({"isin": "ZZ00MUST0010", "datum": "2026-12-15", "kurs": 0}, "kurs"),
                                        ({"isin": "ZZ00MUST0010", "datum": "15.12.2026", "kurs": 1}, "datum"),
                                        ({"isin": "ZZ00MUST0010", "datum": "2026-12-15", "kurs": "1,2"}, "kurs"),
                                        ({"isin": "ZZ00MUST0010", "datum": "2026-12-15", "kurs": 1, "waehrung": "Euro"}, "waehrung")])
def test_handkurs_regeln(c, kurs, feld):
    r = c.post("/api/kurse", json={"kurs": kurs})
    assert r.status_code == 422 and feld in r.json()["fehler"]["felder"]


def _post(c, inhalt):
    return c.post("/api/kurse", content='{"kurs": {"isin": "ZZ00MUST0010", %s}}' % inhalt, headers={"Content-Type": "application/json"})


@pytest.mark.parametrize("inhalt, feld", [('"datum": "2062-12-15", "kurs": 1', "datum"), ('"datum": "0202-12-15", "kurs": 1', "datum"),
                                          ('"datum": "1926-12-15", "kurs": 1', "datum"), ('"datum": "2026-12-15", "kurs": 1e999', "kurs"),
                                          ('"datum": "2026-12-15", "kurs": NaN', "kurs"), ('"datum": "2026-12-15", "kurs": 1e12', "kurs"),
                                          ('"datum": "2026-12-15", "kurs": 1%s' % ("0" * 400), "kurs")])
def test_handkurs_nur_bis_heute_und_endlich(c, con, inhalt, feld):
    vorher = [tuple(r) for r in con.execute("SELECT * FROM kurs WHERE quelle = 'hand'")]
    r = _post(c, inhalt)
    assert r.status_code == 422 and feld in r.json()["fehler"]["felder"]
    assert [tuple(r) for r in con.execute("SELECT * FROM kurs WHERE quelle = 'hand'")] == vorher


def test_handkurs_bis_heute_in_der_zeitzone_der_app(c, app):
    heute = dt.date.fromisoformat(app.state.konfig.heute)
    assert _post(c, f'"datum": "{heute}", "kurs": 1').status_code == 201
    assert _post(c, f'"datum": "{heute + dt.timedelta(1)}", "kurs": 1').status_code == 422


def test_handkurs_loeschen_auch_ein_alter_in_der_zukunft(c, con):
    pid = con.execute("SELECT id FROM papier WHERE isin = 'ZZ00POLA0004'").fetchone()[0]
    stand = c.get("/api/depot").json()["stand"]
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, '2062-12-15', 'hand', 50, 'USD', 'ok')", (pid,))
    ziel, vorher = {"isin": "ZZ00POLA0004", "datum": "2062-12-15"}, db.datenstand(con)
    r = c.delete("/api/kurse", params=ziel)
    assert r.status_code == 200 and r.json() == {"geloescht": ziel, "datenstand": vorher + 1}
    assert c.get("/api/depot").json()["stand"] == stand
    assert c.delete("/api/kurse", params=ziel).status_code == 404 and db.datenstand(con) == vorher + 1


def test_loeschen_nur_kurse_von_hand(c, con):
    k = c.get("/api/kurse", params={"isin": "ZZ00POLA0004"}).json()["kurse"][0]
    assert k["quelle"] == "yahoo"
    assert c.delete("/api/kurse", params={"isin": k["isin"], "datum": k["datum"]}).status_code == 404
    assert c.get("/api/kurse", params={"isin": "ZZ00POLA0004"}).json()["kurse"][0] == k
    assert c.delete("/api/kurse", params={"isin": "ZZ00NIX00000", "datum": k["datum"]}).status_code == 404


def test_abgleich_route_und_haken(c, con):
    dokument(con, 900)
    con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, stueck_e6, kurs,
                   kurs_waehrung, marktwert_ct) VALUES ('eigen', '2021-12-31', 900, 1, 1, 'ZZ00WELT0001', 155000000, 70.0, 'EUR', 1085000)""")
    assert bank.nachbewerten in db.NACHBEWERTUNG          # beim Start angeschlossen
    c.post("/api/kurse", json={"kurs": {"isin": "ZZ00MUST0010", "datum": "2026-12-15", "kurs": 0.4}})   # irgendein Schreibvorgang
    alle = c.get("/api/abgleich").json()
    assert alle["anzahl"] == 1 and set(alle) == {"stichtage", "anzahl", "hinweise"} and alle["hinweise"] == []
    s = alle["stichtage"][0]
    # ein Papier laut Bank, die übrigen gehaltenen fehlen dort: je eine Position
    assert (s["stichtag"], s["dokument_id"], s["marktwert_bank"]) == ("2021-12-31", 900, 10850.0)
    assert s["positionen"] == s["ok"] + s["hinweis"] + s["abweichung"] + s["quittiert"] > 1 and s["marktwert_app"] > 0
    r = c.get("/api/abgleich", params={"stichtag": "2021-12-31"}).json()
    assert r["anzahl"] == len(r["positionen"]) == s["positionen"]
    p = next(x for x in r["positionen"] if x["isin"] == "ZZ00WELT0001")
    assert s["depot"] == "eigen" == p["depot"]
    assert c.get("/api/abgleich", params={"stichtag": "2021-12-31", "depot": "eigen"}).json() == r
    assert c.get("/api/abgleich", params={"stichtag": "2021-12-31", "depot": "anderes"}).json() == {"stichtage": [], "anzahl": 0, "positionen": []}
    assert set(p) == {"stichtag", "depot", "isin", "bank", "app", "status", "ursache", "kurs_bank", "kurs_app", "kursabweichung",
                      "pruefpunkt_id", "grund"}
    assert (p["bank"], p["app"], p["kurs_bank"], p["status"], p["ursache"]) == (155.0, 175.0, 70.0, "abweichung", "U5")
    assert p["pruefpunkt_id"] and p["kursabweichung"] == pytest.approx(p["kurs_app"] / 70.0 - 1)


def test_unbekannte_isin_mit_vorschlag(c, app):
    netz = Netz(suche_antwort(("NEU.DE", "GER", "EQUITY", "Neue Muster AG", "Utilities")),
                {"NEU.DE": chart("NEU.DE", [("2026-12-14", 12.0)])})
    app.state.netz = netz
    r = c.get("/api/papiere/DE000NEU00Z1")
    assert r.status_code == 404 and r.json()["fehler"]["code"] == "nicht_gefunden"
    v = r.json()["vorschlag"]
    assert (v["symbol"], v["art"], v["land"], v["branche"], v["kursquelle"]) == ("NEU.DE", "Aktie", "Deutschland", "Versorger", "yahoo")
    assert "DE000NEU00Z1" not in r.text
    assert c.get("/api/papiere/ZZ00WELT0001").status_code == 200


def test_unbekannt_ohne_isin_form_geht_nicht_hinaus(c, app):
    adressen = []
    app.state.netz = lambda url: adressen.append(url)
    r = c.get("/api/papiere/irgendwas")
    assert r.status_code == 404 and "vorschlag" not in r.json() and adressen == []

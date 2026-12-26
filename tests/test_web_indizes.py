"""Vergleichsindizes (api_formate.md 3a) in der echten App mit dem Musterdepot, Netz als Attrappe."""
import json

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.kurse import indizes, quellen
from tests.test_kurse_quellen import chart
from tests.test_kurse_stammdaten import Netz, suche_antwort

BASIS = "https://depot.muster.test"
VORGABEN = ["msci_world", "dax", "sp_500", "euro_stoxx_50", "msci_europe"]


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def app(env):
    a = ms.app(env)
    a.state.netz = lambda url: (_ for _ in ()).throw(AssertionError("kein Netz erwartet: " + url))
    return a


@pytest.fixture
def c(app, env):
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c


@pytest.fixture
def con(env, c):
    c.get("/api/indizes")                       # erstes Öffnen richtet die Vorgaben ein
    con = db.oeffnen(ms.datenbank(env))
    yield con
    con.close()


def test_vorgaben_ohne_netz_eingerichtet(c, con):
    r = c.get("/api/indizes").json()
    vorgaben = [x for x in r["indizes"] if not x["eigen"]]
    assert [x["schluessel"] for x in vorgaben] == VORGABEN
    assert [x["standard"] for x in vorgaben] == [True, False, False, False, False]
    assert vorgaben[0] == {"schluessel": "msci_world", "name": "MSCI World", "isin": "IE00B4L5Y983",
                           "fonds": "iShares Core MSCI World UCITS ETF USD (Acc)", "standard": True, "hat_kurse": False, "eigen": False}
    zeilen = con.execute("SELECT isin, symbol, kursquelle, ist_index FROM papier WHERE isin LIKE 'IDX-%' ORDER BY id").fetchall()
    assert [tuple(z) for z in zeilen][0] == ("IDX-IE00B4L5Y983", "EUNL.DE", "yahoo", 1) and len(zeilen) == 5
    assert all(not p["isin"].startswith("IDX-") for p in c.get("/api/papiere").json()["papiere"])
    stand = db.datenstand(con)
    indizes.einrichten(con)                      # nur einmal
    assert db.datenstand(con) == stand


def test_kurslauf_holt_die_indizes_zuletzt(con):
    ziele, _ = quellen._ziele(con, __import__("datetime").date(2026, 12, 16))
    symbole = [p["symbol"] for p in ziele]
    erst = min(i for i, p in enumerate(ziele) if p["ist_index"])
    assert all(p["ist_index"] for p in ziele[erst:]) and {"EUNL.DE", "EXS1.DE", "SXR8.DE", "SXRT.DE", "EUNK.DE"} <= set(symbole)


def test_standard_setzen_und_depot_antwort(c, con):
    r = c.put("/api/indizes/standard", json={"schluessel": "dax"})
    assert r.status_code == 200 and next(x for x in r.json()["indizes"] if x["standard"])["schluessel"] == "dax"
    d = c.get("/api/depot").json()
    assert "index_standard" in d and d["index_standard"] is None                 # noch ohne Kurse
    pid = con.execute("SELECT id FROM papier WHERE isin = 'IDX-DE0005933931'").fetchone()[0]
    db.schreibe(con, lambda x: x.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) "
                                         "VALUES (?, '2026-12-01', 'yahoo', 190.0, 'EUR', 'ok')", (pid,)))
    d = c.get("/api/depot").json()
    assert d["index_standard"] == "DAX" and "DAX" in d["index"] and "MSCI World" not in d["index"]   # nur Indizes mit Kursen
    assert c.put("/api/indizes/standard", json={"schluessel": "gibt_es_nicht"}).status_code == 422
    assert c.put("/api/indizes/standard", json={"isin": "IE00B4K48X80"}).json()["indizes"][4]["standard"] is True   # Vorgabe per ISIN


def test_eigene_isin_mit_kursen(c, app, con):
    app.state.netz = Netz(suche_antwort(("ZZIX.DE", "GER", "ETF", "Muster Welt Acc ETF", None)),
                          {"ZZIX.DE": chart("ZZIX.DE", [("2026-12-11", 50.0), ("2026-12-14", 51.0)])})
    r = c.put("/api/indizes/standard", json={"isin": "ZZ00INDE0X07"})
    assert r.status_code == 200, r.text
    x = next(x for x in r.json()["indizes"] if x["standard"])
    assert (x["schluessel"], x["isin"], x["eigen"], x["name"]) == ("eigen_zz00inde0x07", "ZZ00INDE0X07", True, "Muster Welt Acc ETF")
    assert con.execute("SELECT symbol, ist_index FROM papier WHERE isin = 'IDX-ZZ00INDE0X07'").fetchone()[:] == ("ZZIX.DE", 1)


def test_eigene_isin_ohne_kurse_und_ohne_netz(c, app, con):
    vorher = con.execute("SELECT count(*) FROM papier").fetchone()[0]
    app.state.netz = Netz(suche_antwort(), {})
    r = c.put("/api/indizes/standard", json={"isin": "ZZ00LEER0X01"})
    assert r.status_code == 422 and r.json()["fehler"]["felder"] == {"kennung": "Zu dieser Kennung gibt es keine Kurse."}

    def kaputt(url):
        raise quellen.Abruffehler(None)
    app.state.netz = kaputt
    r = c.put("/api/indizes/standard", json={"wkn": "ZZ0X01"})
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "kursquelle"
    assert con.execute("SELECT count(*) FROM papier").fetchone()[0] == vorher                     # nichts halb angelegt
    assert next(x for x in c.get("/api/indizes").json()["indizes"] if x["standard"])["schluessel"] == "msci_world"


def test_gehaltenes_papier_und_index_nebeneinander(c, con):
    """Hält der Nutzer den Fonds selbst, bleibt sein Papier unberührt: der Index ist eine eigene Zeile, eine Buchung mit der
    ISIN des Fonds trifft nie den Index."""
    r = c.post("/api/papiere", json={"papier": {"isin": "IE00B4L5Y983", "name": "Weltfonds", "symbol": "EUNL.DE"}})
    assert r.status_code == 201, r.text
    r = c.post("/api/buchungen", json={"buchung": {"art": "kauf", "isin": "IE00B4L5Y983", "datum": "2026-12-01", "stueck": 2,
                                                   "netto": 200}})
    assert r.status_code == 201, r.text
    assert con.execute("SELECT p.ist_index FROM buchung b JOIN papier p ON p.id = b.papier_id WHERE b.id = ?",
                       (r.json()["buchung"]["id"],)).fetchone()[0] == 0
    assert any(x["schluessel"] == "msci_world" for x in c.get("/api/indizes").json()["indizes"])
    ziele, _ = quellen._ziele(con, __import__("datetime").date(2026, 12, 16))
    assert [p["symbol"] for p in ziele].count("EUNL.DE") == 2           # zwei Papiere, im Lauf ein Abruf je Symbol


def test_gesamtexport_mit_vorgaben_geht_in_eine_neue_app(c, env, tmp_path):
    from lotwise.einlesen import datei_gesamt
    leer = db.oeffnen(tmp_path / "leer.sqlite")
    db.schreibe(leer, indizes.vorgaben_anlegen)
    assert datei_gesamt.leer(leer)
    leer.close()

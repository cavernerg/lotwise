"""Buchungen, Prüfung, Korrekturen, Rücknahme, Lösen gegen api_formate.md 2 und 4, mit dem Musterdepot."""
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.kern import buchen, verknuepfen
from lotwise.kern.regeln import regeln_json
from tests.muster import depot as muster

BASIS = "https://depot.muster.test"
VERKAUF = {"art": "verkauf", "isin": "ZZ00WELT0001", "datum": "2026-12-14", "stueck": 8, "netto": 780.0}
KAUF = {"art": "kauf", "isin": "ZZ00NORD0002", "datum": "2026-12-01", "stueck": 10, "netto": 150.0}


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


def test_regeln(c):
    assert c.get("/api/regeln").json() == regeln_json()


def test_liste(c, con):
    r = c.get("/api/buchungen").json()
    assert r["anzahl"] == len(r["buchungen"]) == con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1").fetchone()[0]
    assert r["buchungen"][0] == buchen.als_api(con, r["buchungen"][0]["id"])
    daten = [(b["datum"], b["zeit"] or "", b["id"]) for b in r["buchungen"]]
    assert daten == sorted(daten)


@pytest.mark.parametrize("filter, pruefe", [
    ("isin=ZZ00WELT0001", lambda b: b["isin"] == "ZZ00WELT0001"),
    ("art=verkauf", lambda b: b["art"] == "verkauf"),
    ("von=2020-01-01&bis=2020-12-31", lambda b: "2020-01-01" <= b["datum"] <= "2020-12-31"),
    ("quelle=hand", lambda b: b["quelle"] == "hand"),
    ("ohne_beleg=1", lambda b: not [x for x in b["belege"] if x["rolle"] in ("haupt", "teil")]),
    ("dokument=3", lambda b: any(x["dokument_id"] == 3 for x in b["belege"])),
])
def test_liste_gefiltert(c, filter, pruefe):
    r = c.get("/api/buchungen?" + filter).json()
    assert r["anzahl"] > 0
    assert all(pruefe(b) for b in r["buchungen"])


def test_liste_aktiv(c, con):
    con.execute("UPDATE buchung SET aktiv = 0 WHERE id = 2")
    assert 2 not in [b["id"] for b in c.get("/api/buchungen").json()["buchungen"]]
    assert [b["id"] for b in c.get("/api/buchungen?aktiv=0").json()["buchungen"]] == [2]
    assert c.get("/api/buchungen?aktiv=alle").json()["anzahl"] == con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    assert c.get("/api/buchungen?aktiv=vielleicht").status_code == 400


def test_einzeln(c, con):
    r = c.get("/api/buchungen/1").json()
    assert r == {"buchung": buchen.als_api(con, 1), "korrekturen": [], "tranche_id": 1, "ki": None}
    v = con.execute("SELECT id FROM buchung WHERE art = 'verkauf'").fetchone()[0]
    assert c.get(f"/api/buchungen/{v}").json()["tranche_id"] is None
    r = c.get("/api/buchungen/99999")
    assert r.status_code == 404 and r.json()["fehler"]["code"] == "nicht_gefunden"


def test_pruefen_speichert_nichts(c, con):
    vorher = db.datenstand(con)
    r = c.post("/api/buchungen?pruefen=1", json={"buchung": VERKAUF})
    assert r.status_code == 200
    p = r.json()
    assert p["gueltig"] and p["datenstand"] == vorher and p["folge"] == "fifo"
    assert sum(v["stueck"] for v in p["vorschau"]) == 8
    assert db.datenstand(con) == vorher
    assert con.execute("SELECT count(*) FROM buchung WHERE datum = '2026-12-14'").fetchone()[0] == 0


def test_pruefen_ungueltig(c):
    p = c.post("/api/buchungen?pruefen=1", json={"buchung": {"art": "kauf", "isin": "ZZ00WELT0001"}}).json()
    assert p["gueltig"] is False and p["fehler"]["datum"] == "Pflichtfeld"


def test_anlegen(c, con):
    vorher = db.datenstand(con)
    r = c.post("/api/buchungen", json={"buchung": {**KAUF, "quelle": "import", "id": 5, "belege": [], "aktiv": False}})
    assert r.status_code == 201
    d = r.json()
    assert d["datenstand"] == vorher + 1 and d["hinweise"] == []
    assert d["buchung"]["quelle"] == "hand" and d["buchung"]["aktiv"] is True and d["buchung"]["id"] != 5
    assert d["buchung"] == buchen.als_api(con, d["buchung"]["id"])


def test_anlegen_mit_datenstand_der_pruefung(c, con):
    p = c.post("/api/buchungen?pruefen=1", json={"buchung": KAUF}).json()
    assert c.post("/api/buchungen", json={"buchung": KAUF, "datenstand": p["datenstand"]}).status_code == 201
    r = c.post("/api/buchungen", json={"buchung": KAUF, "datenstand": p["datenstand"]})
    assert r.status_code == 409
    assert r.json()["fehler"]["grund"] == "veraltet"


def test_anlegen_regelverstoss(c):
    r = c.post("/api/buchungen", json={"buchung": {**KAUF, "netto": 1.234, "zeit": "zehn"}})
    assert r.status_code == 422
    f = r.json()["fehler"]
    assert f["code"] == "regel" and set(f["felder"]) == {"netto", "zeit"}


def test_anlegen_ueberverkauf(c):
    r = c.post("/api/buchungen", json={"buchung": {**VERKAUF, "stueck": 100000}})
    assert r.status_code == 409
    f = r.json()["fehler"]
    assert f["grund"] == "ueberverkauf" and f["ueberverkauf"][0]["fehlend"] > 0


@pytest.mark.parametrize("inhalt", [{}, {"buchung": [1]}, {"buchung": "kauf"}])
def test_anlegen_kaputt(c, inhalt):
    assert c.post("/api/buchungen", json=inhalt).status_code == 400


def test_korrigieren_und_zuruecknehmen(c, con):
    vorher = db.datenstand(con)
    r = c.post("/api/buchungen/4/korrekturen", json={"aenderungen": {"netto": 2475.5}, "grund": ""})
    assert r.status_code == 200
    d = r.json()
    assert d["buchung"]["netto"] == 2475.5 and d["datenstand"] == vorher + 1 and len(d["korrekturen"]) == 1
    k = c.get("/api/korrekturen?buchung=4").json()
    assert k["anzahl"] == 1
    assert k["korrekturen"][0] == {"id": d["korrekturen"][0], "buchung_id": 4, "isin": None, "feld": "netto", "wert_alt": 2480.0,
                                   "wert_neu": 2475.5, "grund": "eigene Angabe", "nimmt_zurueck": None,
                                   "zurueckgenommen_durch": None, "erstellt": k["korrekturen"][0]["erstellt"], "ki": None}
    assert k["angelegt_ki"] is None
    assert k["korrekturen"][0]["erstellt"].endswith("Z") and len(k["korrekturen"][0]["erstellt"]) == 20
    assert c.get("/api/buchungen/4").json()["korrekturen"] == k["korrekturen"]
    r = c.post(f"/api/korrekturen/{d['korrekturen'][0]}/ruecknahme", json={"grund": "Tippfehler"})
    assert r.status_code == 200
    z = r.json()
    assert z["buchung"]["netto"] == 2480.0 and z["datenstand"] == vorher + 2
    k = c.get("/api/korrekturen?buchung=4").json()["korrekturen"]
    assert [x["id"] for x in k] == sorted([x["id"] for x in k], reverse=True)
    assert k[1]["zurueckgenommen_durch"] == k[0]["id"] and k[0]["nimmt_zurueck"] == k[1]["id"]
    r = c.post(f"/api/korrekturen/{d['korrekturen'][0]}/ruecknahme")
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "schon_zurueckgenommen"


def test_korrektur_nicht_korrigierbar(c):
    r = c.post("/api/buchungen/4/korrekturen", json={"aenderungen": {"art": "verkauf"}})
    assert r.status_code == 422 and "art" in r.json()["fehler"]["felder"]


def test_ausser_kraft(c):
    r = c.request("DELETE", "/api/buchungen/4", json={"grund": "doppelt erfasst"})
    assert r.status_code == 200
    assert r.json()["buchung"]["aktiv"] is False and len(r.json()["korrekturen"]) == 1
    r = c.delete("/api/buchungen/4")
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "schon_ausser_kraft"


def test_loesen(c, con):
    bid = c.post("/api/buchungen", json={"buchung": KAUF}).json()["buchung"]["id"]
    muster.dokument(con, 900)
    verknuepfen.verknuepfen(con, bid, 900, {"netto": 151.9, "stueck": 10, "datum": "2026-12-01"})
    assert c.get(f"/api/buchungen/{bid}").json()["buchung"]["netto"] == 151.9
    k = [x for x in c.get(f"/api/korrekturen?buchung={bid}").json()["korrekturen"] if x["feld"] == "beleg_verknuepft"][0]
    assert k["wert_alt"]["netto"] == 150.0 and k["wert_neu"]["werte"]["netto"] == 151.9
    r = c.request("DELETE", f"/api/buchungen/{bid}/belege/900", json={"grund": "anderer Vorgang"})
    assert r.status_code == 200
    d = r.json()
    assert d["buchung"]["netto"] == 150.0 and d["buchung"]["belege"] == []
    assert d["pruefpunkte"] == [r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE dokument_id = 900")]
    assert len(d["pruefpunkte"]) == 1
    assert c.delete(f"/api/buchungen/{bid}/belege/900").status_code == 404


def test_erster_kauf_legt_das_depot_mit_an(tmp_path):
    """Leeres Konto ohne Depot: mit `depot_neu` prüft und speichert der erste Kauf; sonst bleibt das Depot ein Pflichtfeld."""
    env = ms.umgebung(tmp_path, muster=False, basis_url=BASIS)
    con = db.oeffnen(ms.datenbank(env))
    con.execute("DELETE FROM depot")
    kauf = {"art": "kauf", "isin": "ZZ00NEUE0012", "datum": "2026-04-08", "stueck": 10, "kurs": 25, "brutto": 250, "netto": 250}
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.post("/api/papiere", json={"papier": {"isin": "ZZ00NEUE0012"}})
        depots = lambda: [tuple(r) for r in con.execute("SELECT id, name FROM depot")]
        assert c.post("/api/buchungen?pruefen=1", json={"buchung": kauf}).json()["fehler"] == {"depot": "Pflichtfeld"}
        for falsch in ("", "   ", "x" * 81, 7):
            assert c.post("/api/buchungen", json={"buchung": kauf, "depot_neu": falsch}).status_code == 422, falsch
        r = c.post("/api/buchungen?pruefen=1", json={"buchung": kauf, "depot_neu": "Mein Depot"}).json()
        assert r["gueltig"] is True and depots() == []                                   # die Prüfung legt nichts an
        assert c.post("/api/buchungen", json={"buchung": {**kauf, "stueck": -1}, "depot_neu": "Mein Depot"}).status_code == 422
        assert depots() == []                                                            # scheitert die Buchung, bleibt auch kein Depot
        r = c.post("/api/buchungen", json={"buchung": kauf, "depot_neu": " Mein Depot ", "datenstand": r["datenstand"]})
        assert r.status_code == 201 and r.json()["buchung"]["depot"] == "eigen" and depots() == [("eigen", "Mein Depot")]
        r = c.post("/api/buchungen", json={"buchung": {**kauf, "datum": "2026-04-09"}, "depot_neu": "Noch eins"})
        assert r.status_code == 201 and depots() == [("eigen", "Mein Depot")]              # es gibt schon eins: kein zweites
    con.close()


def test_ruecknahme_nennt_eine_gleiche_buchung_die_schon_zaehlt(c):
    """Kauf zurückgenommen, noch einmal eingetragen, dann der alte wieder in Kraft: Beide zählen, das steht in der Antwort."""
    kauf = lambda: c.post("/api/buchungen", json={"buchung": KAUF}).json()["buchung"]["id"]        # noqa: E731
    k = c.request("DELETE", f"/api/buchungen/{kauf()}", json={"grund": "falsch"}).json()["korrekturen"][0]
    ohne = c.post(f"/api/korrekturen/{k}/ruecknahme").json()
    assert "hinweis" not in ohne
    k = c.request("DELETE", f"/api/buchungen/{ohne['buchung']['id']}", json={"grund": "falsch"}).json()["korrekturen"][0]
    kauf()
    r = c.post(f"/api/korrekturen/{k}/ruecknahme").json()
    assert r["buchung"]["aktiv"] and "zählt wieder" in r["hinweis"] and "01.12.2026" in r["hinweis"]


def test_liste_liest_die_papiere_nur_einmal(c, con):
    from lotwise.web import routen_buchungen as rb
    n = []
    con.set_trace_callback(lambda sql: n.append(sql) if "FROM papier" in sql else None)
    assert rb.liste(con=con)["anzahl"] > 5
    con.set_trace_callback(None)
    assert len(n) <= 1

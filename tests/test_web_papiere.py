"""Papiere (api_formate.md 7), ohne Stammdaten-Vorschlag."""
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from tests.muster import depot as muster

BASIS = "https://depot.muster.test"
PAPIERFELDER = {"isin", "wkn", "bankname", "name", "land", "art", "anlageklasse", "branche", "basiswert", "waehrung", "kursquelle",
                "symbol", "boerse", "ist_index", "notiz"}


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


def _bestand(c, isin):
    return sum(t["rest"] for t in c.get("/api/depot").json()["tranchen"] if t["isin"] == isin)


def test_liste(c):
    r = c.get("/api/papiere").json()
    assert r["anzahl"] == len(r["papiere"]) == 12
    p = {x["isin"]: x for x in r["papiere"]}
    assert set(p["ZZ00WELT0001"]) == PAPIERFELDER | {"bestand", "kursstand", "ungeprueft"}
    assert p["ZZ00WELT0001"]["bestand"] == pytest.approx(_bestand(c, "ZZ00WELT0001"))
    assert p["ZZ00WELT0001"]["kursstand"] == {"datum": "2026-12-15", "quelle": "yahoo"}
    assert p["ZZ00INDX0099"]["ist_index"] is True


@pytest.mark.parametrize("q, erwartet", [("nordlicht", ["ZZ00NORD0002"]), ("ZZ00STRNBR08", ["ZZ00STRN0008"]),
                                         ("ZZ00POLA", ["ZZ00POLA0004"]), ("gibtsnicht", [])])
def test_suche(c, q, erwartet):
    assert [p["isin"] for p in c.get("/api/papiere", params={"q": q}).json()["papiere"]] == erwartet


def test_suche_mit_umlaut_und_allen_kennungen(c, con):
    """Groß, klein und „ue“ sind gleich; jede Art von Kennung zählt, die Namen eines getauschten Papiers aber nur bei ihm selbst."""
    alt, neu, mit_wkn = (muster.papier(con, i, name=n) for i, n in (("ZZ00OEST0014", "Österreich Ziegel AG"), ("ZZ00OEST0022", "MÜNCH 5%_Ziegel AG"), ("ZZ00OEST0030", "Ohne Umlaut")))
    con.execute("UPDATE papier SET wkn = 'ZZ8ALP' WHERE id = ?", (mit_wkn,))
    con.executemany("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?, ?, ?)",
                    [("ZOST.X", "symbol", alt), ("ZZ00OESTAN14", "anrecht", alt), ("ÄLTERER NAME", "name", alt), ("ZZ8OLD", "wkn", alt)])
    muster.roh(con, "kennungswechsel", "2026-05-04", papier_id=neu, gegen_papier_id=alt, verh_z=1, verh_n=1)
    finden = lambda q: [p["isin"] for p in c.get("/api/papiere", params={"q": q}).json()["papiere"]]  # noqa: E731
    for q in ("Österreich", "österreich", "OESTERREICH", "Österreich Ziegel AG", "zost.x", "zz00oestan14", "älterer", "zz8old"):
        assert finden(q) == ["ZZ00OEST0014"], q
    for q in ("münch", "MÜNCH", "muench", "5%_z"):
        assert finden(q) == ["ZZ00OEST0022"], q
    assert finden("zz8alp") == ["ZZ00OEST0030"]
    assert finden("ziegel") == ["ZZ00OEST0014", "ZZ00OEST0022"] and finden("5%z") == [] and finden("ag zz00") == []


def test_einzeln(c):
    r = c.get("/api/papiere/ZZ00POLA0004").json()
    assert set(r) == {"papier", "kennungen", "splits", "kursstand", "bestand", "ungeprueft", "zusammengefuehrt", "handkurse"}
    assert r["papier"]["name"] == "Polarstern Software Inc." and set(r["papier"]) == PAPIERFELDER
    assert r["splits"] == [{"datum": "2022-06-21", "z": 4, "n": 1}]
    assert r["bestand"] == pytest.approx(_bestand(c, "ZZ00POLA0004"))


def test_einzeln_ueber_fruehere_kennung(c):
    r = c.get("/api/papiere/ZZ00STRNBR08").json()
    assert r["papier"]["isin"] == "ZZ00STRN0008"
    assert r["kennungen"] == [{"kennung": "ZZ00STRNBR08", "typ": "anrecht", "gueltig_bis": None}]


def test_unbekannt_404(c):
    r = c.get("/api/papiere/ZZ00NEUE0012")
    assert r.status_code == 404 and r.json()["fehler"]["code"] == "nicht_gefunden"


def test_aendern_mit_kennung(c, con):
    vorher = db.datenstand(con)
    r = c.put("/api/papiere/ZZ00ALPG0003", json={"felder": {"name": "Alpenglas Holding AG", "branche": "Glas"},
                                                  "kennungen_neu": [{"kennung": "ZZ00ALPGALT3", "typ": "isin"}], "grund": "Umfirmierung"})
    assert r.status_code == 200
    d = r.json()
    assert d["papier"]["name"] == "Alpenglas Holding AG" and len(d["korrekturen"]) == 3 and d["datenstand"] == vorher + 1
    assert c.get("/api/papiere/ZZ00ALPGALT3").json()["papier"]["isin"] == "ZZ00ALPG0003"
    k = c.get("/api/korrekturen?isin=ZZ00ALPG0003").json()["korrekturen"]
    assert {x["feld"] for x in k} == {"name", "branche", "kennung"} and all(x["isin"] == "ZZ00ALPG0003" for x in k)
    name = next(x for x in k if x["feld"] == "name")
    z = c.post(f"/api/korrekturen/{name['id']}/ruecknahme").json()
    assert z["papier"]["name"] == "Alpenglas Holding" and "buchung" not in z


@pytest.mark.parametrize("inhalt, feld", [({"felder": {"isin": "ZZ00X"}}, "isin"), ({"felder": {"kursquelle": "orakel"}}, "buchung"),
                                          ({"kennungen_neu": [{"kennung": "X1", "typ": "telefon"}]}, "kennungen_neu")])
def test_aendern_regelverstoss(c, inhalt, feld):
    r = c.put("/api/papiere/ZZ00ALPG0003", json=inhalt)
    assert r.status_code == 422 and feld in r.json()["fehler"]["felder"]


def test_kennung_schon_vergeben_409(c):
    r = c.put("/api/papiere/ZZ00ALPG0003", json={"kennungen_neu": [{"kennung": "ZZ00STRNBR08", "typ": "anrecht"}]})
    assert r.status_code == 409


def test_anlegen(c, con):
    vorher = db.datenstand(con)
    r = c.post("/api/papiere", json={"papier": {"isin": "ZZ00NEUE0012"}})
    assert r.status_code == 201
    d = r.json()
    assert d["papier"]["isin"] == "ZZ00NEUE0012" and d["papier"]["name"] == "ZZ00NEUE0012" and d["datenstand"] == vorher + 1
    assert c.post("/api/papiere", json={"papier": {"isin": "ZZ00NEUE0012"}}).status_code == 409
    r = c.post("/api/papiere", json={"papier": {"isin": "ZZ00NEUE0013", "name": "Neu AG", "symbol": "NEU.MU", "waehrung": "USD"}})
    assert r.json()["papier"]["kursquelle"] == "yahoo"


@pytest.mark.parametrize("papier", [{}, {"name": "ohne ISIN"}, {"isin": "Z"}, {"isin": "ZZ00NEUE0014", "farbe": "blau"},
                                    {"isin": "ZZ00NEUE0015", "waehrung": "EURO"}])
def test_anlegen_regelverstoss(c, papier):
    assert c.post("/api/papiere", json={"papier": papier}).status_code == 422


def test_zu_lange_texte_beim_anlegen_und_an_kennungen(c):
    for p, feld in (({"name": "n" * 201}, "name"), ({"notiz": "n" * 2001}, "notiz"), ({"symbol": "s" * 101}, "symbol")):
        r = c.post("/api/papiere", json={"papier": {"isin": "ZZ00LANG0001", **p}})
        assert r.status_code == 422 and list(r.json()["fehler"]["felder"]) == [feld]
    r = c.put("/api/papiere/ZZ00WELT0001", json={"kennungen_neu": [{"kennung": "k" * 201, "typ": "name"}]})
    assert r.status_code == 422 and "kennungen_neu" in r.json()["fehler"]["felder"]


@pytest.mark.parametrize("kennung", ["AB CD", "X/Y1", "Müller Fonds", "-ABC", "ABC\n", "../x"])
def test_anlegen_nur_mit_kennung_die_der_gesamtexport_wieder_einliest(c, kennung):
    r = c.post("/api/papiere", json={"papier": {"isin": kennung, "name": "Neu AG"}})
    assert r.status_code == 422 and "isin" in r.json()["fehler"]["felder"]


def test_anlegen_mit_eigener_kennung_bleibt_moeglich(c):
    for kennung in ("MEIN-FONDS_1", "A1B", "BRK.B"):
        assert c.post("/api/papiere", json={"papier": {"isin": kennung}}).status_code == 201, kennung


def test_suche_nimmt_platzhalter_woertlich(c):
    assert c.get("/api/papiere", params={"q": "WELT0001"}).json()["anzahl"] == 1
    for q in ("%", "_", "ZZ00%0001", "WELT_001"):
        assert all(q in f"{p['isin']} {p['wkn']} {p['name']}" for p in c.get("/api/papiere", params={"q": q}).json()["papiere"]), q


@pytest.mark.parametrize("symbol, gut", [("SAP.DE", True), ("^GDAXI", True), ("EURUSD=X", True), ("BRK-B", True), ("M&M.NS", True), ("0P0000ABCD.F", True), (None, True),
                                         ("../../../x?y=1#", False), ("a@host/", False), ("..", False), ("A B", False), ("Ä.DE", False), ("A" * 101, False)])
def test_kurssymbol_nur_mit_den_zeichen_echter_symbole(c, symbol, gut):
    """Es steht als Teil des Pfads in der Adresse der Kursquelle."""
    r = c.put("/api/papiere/ZZ00WELT0001", json={"felder": {"symbol": symbol, "kursquelle": "yahoo" if symbol else "hand"}})
    assert r.status_code == (200 if gut else 422), r.text
    n = c.post("/api/papiere", json={"papier": {"isin": "ZZ00NEUE0012", "name": "Neu", **({"symbol": symbol} if symbol else {})}})
    assert n.status_code == (201 if gut else 422), n.text
    if not gut:
        assert "symbol" in r.json()["fehler"]["felder"] and "symbol" in n.json()["fehler"]["felder"]


@pytest.mark.parametrize("nummer", ["%201", "+1", "%2B1", "1.0", "01", "1%20", "1_0", "%d9%a1"])
def test_nummern_in_adressen_haben_eine_schreibweise(c, nummer):
    assert c.get("/api/buchungen/1").status_code == 200
    assert c.get(f"/api/buchungen/{nummer}").status_code == 400
    assert c.delete(f"/api/buchungen/{nummer}").status_code == 400
    assert c.get(f"/api/dokumente?seite={nummer}").status_code == 400

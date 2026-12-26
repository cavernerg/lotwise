"""Protokoll der Änderungen über den KI-Zugang und der Probelauf der Datenbank (lotwise/ki/protokoll.py, db.probe)."""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, datei_gesamt
from lotwise.kern import buchen
from lotwise.ki.protokoll import Vermerk, liste, zu

LIND = "ZZ00LIND0009"


@pytest.fixture
def con(tmp_path):
    ms.muster_datei(tmp_path / "depot.sqlite", True)
    c = db.oeffnen(tmp_path / "depot.sqlite")
    yield c
    c.close()


def _abzug(con):
    return list(con.iterdump())


def _kauf(con, **mehr):
    return buchen.anlegen(con, {"art": "kauf", "depot": "eigen", "isin": LIND, "datum": "2026-06-01", "stueck": "3", "netto": "4711.00", **mehr})


def _haengen(con, werkzeug="buchung_anlegen", name="Rechner"):
    v = Vermerk(7, name, werkzeug)
    con.beim_schreiben = v.haken(annahme.beim_schreiben)
    return v


def test_neue_buchung_steht_im_protokoll(con):
    _haengen(con)
    bid = _kauf(con, notiz="ganz geheim")
    p = liste(con)
    assert p["gesamt"] == 1 and p["weiter"] is None
    v = p["vorgaenge"][0]
    assert (v["zugang"], v["zugang_id"], v["werkzeug"], v["umfang"]["buchungen_neu"]) == ("Rechner", 7, "buchung_anlegen", 1)
    assert v["ziele"] == [{"art": "buchung", "id": bid, "isin": LIND, "kauf": True, "was": "kauf", "datum": "2026-06-01", "name": "Lindenhof Immobilien AG"}] and v["zeit"].endswith("Z")
    assert zu(con, "buchung", bid)["zugang"] == "Rechner" and zu(con, "buchung", bid)["neu"]
    assert con.execute("SELECT datenstand FROM ki_vorgang").fetchone()[0] == db.datenstand(con)
    alles = json.dumps([list(r) for t in ("ki_vorgang", "ki_ziel") for r in con.execute(f"SELECT * FROM {t}")])
    assert "4711" not in alles and "geheim" not in alles                       # weder Betrag noch Text


def test_korrektur_und_ausser_kraft_nennen_die_buchung(con):
    bid = _kauf(con)
    assert zu(con, "buchung", bid) is None                                     # von Hand: kein Vermerk
    _haengen(con, "buchung_korrigieren")
    buchen.korrigieren(con, bid, {"notiz": "x"}, "Grund")
    v = liste(con)["vorgaenge"][0]
    assert v["umfang"]["buchungen_geaendert"] == 1 and v["umfang"]["korrekturen"] == 1 and "buchungen_neu" not in v["umfang"]
    assert not zu(con, "buchung", bid)["neu"]
    assert {z["art"] for z in v["ziele"]} == {"buchung"}                       # die Korrektur selbst ist kein eigenes Ziel der Liste
    assert v["ziele"][0]["isin"] == LIND and v["ziele"][0]["kauf"] is True     # für den Verweis der Oberfläche


def test_jede_korrektur_nennt_ihren_zugang(con):
    from lotwise.web.routen_buchungen import _korrekturen
    bid = _kauf(con)
    buchen.korrigieren(con, bid, {"notiz": "von Hand"}, "Grund")
    _haengen(con, "buchung_korrigieren")
    buchen.korrigieren(con, bid, {"notiz": "x"}, "Grund")
    assert [k["ki"] and k["ki"]["zugang"] for k in _korrekturen(con, buchung=bid)] == ["Rechner", None]


def test_ziel_das_es_nicht_mehr_gibt(con):
    """Buchung, Papier, Frage oder Beleg können inzwischen gelöscht sein: Der Verlauf kommt trotzdem und sagt es."""
    _haengen(con)
    bid = _kauf(con)
    vorgang = con.execute("SELECT id FROM ki_vorgang").fetchone()[0]
    con.executemany("INSERT INTO ki_ziel VALUES (?, ?, 99999, 0)", [(vorgang, a) for a in ("frage", "papier", "dokument", "buchung")])
    ziele = liste(con)["vorgaenge"][0]["ziele"]
    assert {(z["art"], z["id"], z.get("weg", False)) for z in ziele} == {("buchung", bid, False), *((a, 99999, True) for a in ("frage", "papier", "dokument", "buchung"))}


def test_buchung_ohne_papier_ist_nicht_weg(con):
    """Gebühren und Zinsen haben kein Papier; das heißt nicht, dass es sie nicht mehr gibt."""
    _haengen(con)
    bid = buchen.anlegen(con, {"art": "gebuehr", "depot": "eigen", "datum": "2026-06-01", "netto": "-5.00", "unterart": "depotentgelt"})
    assert liste(con)["vorgaenge"][0]["ziele"] == [{"art": "buchung", "id": bid, "isin": None, "kauf": False, "was": "gebuehr", "datum": "2026-06-01", "name": None}]


def test_beleg_als_ziel_nennt_seine_datei(con):
    i, name = con.execute("SELECT id, dateiname FROM dokument ORDER BY id LIMIT 1").fetchone()
    _haengen(con)
    _kauf(con)
    vorgang = con.execute("SELECT max(id) FROM ki_vorgang").fetchone()[0]
    con.execute("INSERT INTO ki_ziel VALUES (?, 'dokument', ?, 0)", (vorgang, i))
    assert {"art": "dokument", "id": i, "dateiname": name} in liste(con)["vorgaenge"][0]["ziele"]


def test_frage_als_ziel_nennt_ihren_stand(con):
    i = con.execute("SELECT min(id) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    _haengen(con, "frage_beantworten")
    db.schreibe(con, lambda c: c.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = 'erledigt', erledigt = '2026-06-01T00:00:00' WHERE id = ?", (i,)))
    assert {"art": "frage", "id": i, "offen": False} in liste(con)["vorgaenge"][0]["ziele"]


def test_abbruch_hinterlaesst_keine_zeile(con):
    _haengen(con)
    def kaputt(c):
        c.execute("UPDATE papier SET notiz = 'x'")
        raise RuntimeError
    with pytest.raises(RuntimeError):
        db.schreibe(con, kaputt)
    assert liste(con)["gesamt"] == 0


def test_ein_aufruf_mit_mehreren_schreibvorgaengen_ist_eine_zeile(con):
    _haengen(con)
    a, b = _kauf(con), _kauf(con, datum="2026-06-02")
    p = liste(con)
    assert p["gesamt"] == 1 and p["vorgaenge"][0]["umfang"]["buchungen_neu"] == 2
    _haengen(con)
    _kauf(con, datum="2026-06-03")
    assert liste(con)["gesamt"] == 2 and liste(con, 1)["vorgaenge"][0]["id"] == 1
    assert zu(con, "buchung", a) and zu(con, "buchung", b)


def test_geloeschte_ziele_verschwinden(con):
    v = _haengen(con)
    con.execute("INSERT INTO dokument(id, sha256, dateiname, pfad, quelle) VALUES (900, ?, 'a', 'a', 'upload')", ("a" * 64,))
    v.auch("dokument", 900)
    db.schreibe(con, lambda c: None)
    assert zu(con, "dokument", 900)
    con.beim_schreiben = None
    db.schreibe(con, lambda c: annahme.loeschen_in(c, 900))
    assert zu(con, "dokument", 900) is None and liste(con)["gesamt"] == 1


def test_gesamtexport_hin_und_zurueck(con, tmp_path):
    _haengen(con)
    bid = _kauf(con)
    ziel = db.oeffnen(tmp_path / "ziel.sqlite")
    Vermerk(9, "Alt", "import_uebernehmen")                                     # eine App mit eigenem Protokoll gilt als leer
    ziel.execute("INSERT INTO ki_vorgang(zugang, name, werkzeug, datenstand, umfang) VALUES (9, 'Alt', 'x', 1, '{}')")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    assert zu(ziel, "buchung", bid) == zu(con, "buchung", bid) and liste(ziel)["gesamt"] == 1


# --- Probelauf ---

def test_probe_rechnet_alles_und_verwirft_es(con):
    _haengen(con)
    vorher, stand = _abzug(con), db.datenstand(con)
    andere = sqlite3.connect(con.execute("PRAGMA database_list").fetchone()[2])
    marke = andere.execute("PRAGMA data_version").fetchone()
    with db.probe(con):
        bid = _kauf(con)
        assert db.datenstand(con) == stand + 1 and liste(con)["gesamt"] == 1    # läuft wie echt, samt Protokoll
        with pytest.raises(buchen.Fehler):                                      # ein Fehler verwirft nur seinen Vorgang
            buchen.anlegen(con, {"art": "verkauf", "depot": "eigen", "isin": LIND, "datum": "2026-06-02", "stueck": "99999", "netto": "1", "brutto": "1"})
        assert buchen.als_api(con, bid)["id"] == bid
        buchen.korrigieren(con, bid, {"notiz": "baut auf dem vorigen auf"}, "x")
        assert db.datenstand(con) == stand + 2
    assert _abzug(con) == vorher and db.datenstand(con) == stand
    assert andere.execute("PRAGMA data_version").fetchone() == marke
    assert not con.vorgemerkt and not con.probe and not con.in_transaction
    andere.close()
    assert _kauf(con) == bid                                                    # danach schreibt dieselbe Verbindung wieder echt
    assert db.datenstand(con) == stand + 1


def test_probe_endet_auch_bei_fehlern(con):
    with pytest.raises(RuntimeError):
        with db.probe(con):
            raise RuntimeError
    assert not con.probe and not con.in_transaction


# --- Oberfläche ---

@pytest.fixture
def client(tmp_path):
    env = ms.umgebung(tmp_path)
    with TestClient(ms.app(env), base_url=env["LOTWISE_BASIS_URL"], headers=ms.kopfzeilen(env)) as c:
        c.get("/api/depots")                                                    # erstes Öffnen legt die Vergleichsindizes an
        c.con = db.oeffnen(ms.datenbank(env))
        yield c
        c.con.close()


def test_routen_nennen_den_zugang(client):
    assert client.get("/api/ki/protokoll").json() == {"vorgaenge": [], "gesamt": 0, "ab": 0, "weiter": None}
    _haengen(client.con)
    bid = _kauf(client.con)
    assert client.get(f"/api/buchungen/{bid}").json()["ki"]["zugang"] == "Rechner"
    assert client.get("/api/ki/protokoll").json()["vorgaenge"][0]["werkzeug"] == "buchung_anlegen"
    frage = client.get("/api/pruefliste").json()["pruefpunkte"][0]
    assert frage["ki"] is None
    from lotwise.einlesen import antworten
    _haengen(client.con, "frage_beantworten")
    antworten.antworten(client.con, frage["id"], "wert", {"netto": "10"})
    p = client.get("/api/pruefliste?status=alle").json()["pruefpunkte"]
    assert next(x for x in p if x["id"] == frage["id"])["ki"]["werkzeug"] == "frage_beantworten"


SCHREIBWEGE = [("POST", "/api/buchungen/1/korrekturen", {"aenderungen": {"notiz": "x"}}), ("DELETE", "/api/buchungen/1", None),
               ("POST", "/api/korrekturen/1/ruecknahme", {}), ("POST", "/api/pruefliste/papiere", {"papiere": [{"id": 1}]}),
               ("POST", "/api/pruefliste/splits", {"ids": [1]}), ("POST", "/api/pruefliste/sicher", {"ids": [1]}),
               ("POST", "/api/pruefliste/ablegen", {"ids": [1]}), ("PUT", f"/api/papiere/{LIND}", {"name": "x"}),
               ("POST", "/api/kurse", {}), ("DELETE", "/api/import/stapel/1", None), ("DELETE", "/api/einlesen/zuordnungen/x", None)]


@pytest.mark.parametrize("methode,pfad,daten", SCHREIBWEGE)
def test_veralteter_datenstand_wird_abgewiesen(client, methode, pfad, daten):
    """`?datenstand=` gilt an jedem Schreibweg, weil ihn die gemeinsame Abhängigkeit prüft; geändert wird nichts."""
    vorher = _abzug(client.con)
    r = client.request(methode, pfad, params={"datenstand": db.datenstand(client.con) + 1}, json=daten)
    if r.status_code in (404, 405) and r.json().get("detail"):
        pytest.fail(f"Route gibt es nicht: {pfad}")
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "veraltet", r.text
    assert _abzug(client.con) == vorher


def test_passender_oder_kein_datenstand_schreibt(client):
    bid = client.con.execute("SELECT min(id) FROM buchung").fetchone()[0]
    ziel, daten = f"/api/buchungen/{bid}/korrekturen", {"aenderungen": {"notiz": "x"}}
    assert client.post(ziel, params={"datenstand": db.datenstand(client.con)}, json=daten).status_code == 200
    assert client.post(ziel, json={"aenderungen": {"notiz": "y"}}).status_code == 200
    assert client.post(ziel, params={"datenstand": "x"}, json=daten).status_code == 400

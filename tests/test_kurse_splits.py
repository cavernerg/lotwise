"""Splitvorschläge aus dem Kurslauf gesammelt mit einem Klick buchen: nur wenn Yahoo-Split (Datum, Verhältnis) und
Bankbestand vorher und nachher genau zusammenpassen; nie still. Nur erfundene Daten."""
import json

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.abgleich import bank
from lotwise.kurse import splits
from tests import test_einlesen_muster as m
from tests.muster.depot import bezug, dokument, papier, roh

MIO = 10**6


@pytest.fixture
def c(tmp_path):
    env = ms.umgebung(tmp_path, basis_url="http://testserver", muster=False)
    with TestClient(ms.app(env), base_url="http://testserver", headers=ms.kopfzeilen(env)) as c:
        c.con = db.oeffnen(ms.datenbank(env))
        yield c
        c.con.close()


def _bestand(con, nr, tag, isin, st, pid):
    """Ein Bericht je Stichtag für alle Papiere (maßgeblich ist der jüngste Bericht des Tages)."""
    if not con.execute("SELECT 1 FROM dokument WHERE id = ?", (nr,)).fetchone():
        dokument(con, nr)
    con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, stueck_e6)
                   VALUES ((SELECT id FROM depot LIMIT 1), ?, ?, ?, ?, ?, ?)""", (tag, nr, pid, pid, isin, round(st * MIO)))


def _fall(con, isin, pid, nach_stueck, nr):
    """Kauf 10 Stück; Bank: nach_stueck am 30.06.; Yahoo meldet 4:1 am 10.05. Ohne Depotauszug davor bucht Lotwise nicht von selbst."""
    depot = con.execute("SELECT id FROM depot LIMIT 1").fetchone()[0]
    papier(con, isin, pid=pid, kursquelle="yahoo", symbol=isin[4:8] + ".DE", art="Aktie")
    k = roh(con, "kauf", "2026-01-05", papier_id=pid, stueck_e6=10 * MIO, netto_ct=100000, depot=depot)
    dokument(con, nr)
    bezug(con, k, nr)
    _bestand(con, 902, "2026-06-30", isin, nach_stueck, pid)
    con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                   VALUES ('kapitalmassnahme', 'split', ?, ?, 'Yahoo meldet einen Split 4:1; Split buchen?', ?)""",
                (f"kapitalmassnahme:split:{pid}:2026-05-10", pid, json.dumps({"datum": "2026-05-10", "z": 4, "n": 1})))


def test_passende_splits_gesammelt_mit_einem_klick(c):
    _fall(c.con, "ZZ00SPLA0001", 501, 40, 700)          # passt genau
    _fall(c.con, "ZZ00SPLB0002", 502, 30, 710)          # Bank hat 30: passt nicht zu 4:1
    db.schreibe(c.con, bank.nachbewerten)
    r = c.get("/api/pruefliste/splits").json()
    assert (r["anzahl"], r["passend"]) == (2, 1)
    a = next(s for s in r["splits"] if s["isin"] == "ZZ00SPLA0001")
    assert a["passt"] and a["verhaeltnis"] == "4:1" and a["vorher"] is None and a["nachher"]["bank"] == 40.0
    assert [x[0] for x in c.con.execute("SELECT art FROM pruefpunkt WHERE status = 'offen' AND papier_id = 501")] == ["kapitalmassnahme"]   # nur eine Frage
    ids = [s["id"] for s in r["splits"]]
    e = c.post("/api/pruefliste/splits", json={"ids": ids}).json()["ergebnisse"]
    assert [x["ok"] for x in e] == [True, False]
    assert c.con.execute("SELECT count(*) FROM buchung WHERE art = 'split' AND aktiv = 1").fetchone()[0] == 1
    assert c.con.execute("SELECT status FROM abgleich WHERE papier_id = 501 AND stichtag = '2026-06-30'").fetchone()[0] == "ok"
    assert not c.con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen' AND papier_id = 501").fetchone()
    nochmal = c.post("/api/pruefliste/splits", json={"ids": ids[:1]}).json()["ergebnisse"]
    assert nochmal == [{"id": ids[0], "ok": True, "schon": True}]


def test_ohne_bestandsbericht_kein_fertiger_vorschlag(c):
    papier(c.con, "ZZ00SPLC0003", pid=503, kursquelle="yahoo", symbol="SPLC.DE", art="Aktie")
    c.con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                     VALUES ('kapitalmassnahme', 'split', 'kapitalmassnahme:split:503:2026-05-10', 503, 'Split?', ?)""",
                  (json.dumps({"datum": "2026-05-10", "z": 2, "n": 1}),))
    c.con.commit()
    (s,) = splits.vorschlaege(c.con)
    assert not s["passt"] and s["nachher"] is None


def test_split_ohne_bestand_ist_gegenstandslos_und_oeffnet_sich_wieder(c):
    """Papier vor dem Split ganz verkauft (auch laut Bank): keine offene Frage; kommt später ein Bestand über den Tag dazu
    (z. B. ein vergessener Kauf), ist sie wieder offen."""
    con = c.con
    papier(con, "ZZ00SPLD0004", pid=504, kursquelle="yahoo", symbol="SPLD.DE", art="Aktie")
    depot = con.execute("SELECT id FROM depot LIMIT 1").fetchone()[0]
    roh(con, "kauf", "2026-01-05", papier_id=504, stueck_e6=10 * MIO, netto_ct=100000, depot=depot)
    roh(con, "verkauf", "2026-02-05", papier_id=504, stueck_e6=10 * MIO, netto_ct=110000, depot=depot)
    con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                   VALUES ('kapitalmassnahme', 'split', 'kapitalmassnahme:split:504:2026-05-10', 504, 'Split?', ?)""",
                (json.dumps({"datum": "2026-05-10", "z": 4, "n": 1}),))
    con.commit()
    db.schreibe(con, lambda x: None)
    assert con.execute("SELECT status, loesung FROM pruefpunkt WHERE papier_id = 504").fetchone()[:] == ("erledigt", "gegenstandslos")
    assert c.get("/api/pruefliste/splits").json()["anzahl"] == 0
    db.schreibe(con, lambda x: roh(x, "kauf", "2026-04-01", papier_id=504, stueck_e6=5 * MIO, netto_ct=60000, depot=depot))
    assert con.execute("SELECT status FROM pruefpunkt WHERE papier_id = 504").fetchone()[0] == "offen"
    (s,) = [x for x in c.get("/api/pruefliste").json()["pruefpunkte"] if x["unterart"] == "split"]
    assert s["wieder_offen"]["grund"].startswith("Am Tag des Splits")


def test_zwei_splits_desselben_papiers_in_einem_klick(c):
    """7:2 (2012) und 13:5 (2017): der zweite passt erst nach dem ersten; GET kennzeichnet ihn, POST bucht beide in Datumsfolge."""
    con = c.con
    depot = con.execute("SELECT id FROM depot LIMIT 1").fetchone()[0]
    papier(con, "ZZ00SPLE0005", pid=505, kursquelle="yahoo", symbol="SPLE.DE", art="Aktie")
    k = roh(con, "kauf", "2011-01-05", papier_id=505, stueck_e6=10 * MIO, netto_ct=100000, depot=depot)
    dokument(con, 950)
    bezug(con, k, 950)
    for nr, tag, st in ((952, "2012-12-31", 35), (953, "2018-12-31", 91)):
        _bestand(con, nr, tag, "ZZ00SPLE0005", st, 505)
    ids = []
    for tag, z, n in (("2017-06-10", 13, 5), ("2012-06-10", 7, 2)):
        ids.append(con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                                  VALUES ('kapitalmassnahme', 'split', ?, 505, 'Split?', ?)""",
                               (f"kapitalmassnahme:split:505:{tag}", json.dumps({"datum": tag, "z": z, "n": n}))).lastrowid)
    con.commit()
    db.schreibe(con, lambda x: None)
    s = {x["datum"]: x for x in c.get("/api/pruefliste/splits").json()["splits"]}
    assert s["2012-06-10"]["passt"] and s["2012-06-10"]["passt_nach"] is None
    assert not s["2017-06-10"]["passt"] and s["2017-06-10"]["passt_nach"] == s["2012-06-10"]["id"]
    e = c.post("/api/pruefliste/splits", json={"ids": ids}).json()["ergebnisse"]        # Reihenfolge der Anfrage egal
    assert [x["id"] for x in e] == ids and all(x["ok"] for x in e)
    assert {r[0] for r in con.execute("SELECT status FROM abgleich WHERE papier_id = 505")} == {"ok"}


def test_haken_auch_ohne_web_routen(tmp_path):
    """Ein Schreibvorgang aus einem Skript, das weder Web-Routen noch das Einlesen lädt, hat trotzdem alle Haken (Abgleich)."""
    import subprocess
    import sys
    code = ("import sys; from lotwise import db; con = db.oeffnen(sys.argv[1]); db.schreibe(con, lambda c: None); "
            "from lotwise.abgleich import bank; print(bank.nachbewerten in db.NACHBEWERTUNG)")
    r = subprocess.run([sys.executable, "-c", code, str(tmp_path / "s.sqlite")], capture_output=True, text=True, check=True)
    assert r.stdout.strip() == "True"


def test_zweiter_split_hat_in_der_pruefliste_einen_vorschlag(c):
    con = c.con
    depot = con.execute("SELECT id FROM depot LIMIT 1").fetchone()[0]
    papier(con, "ZZ00SPLF0006", pid=506, kursquelle="yahoo", symbol="SPLF.DE", art="Aktie")
    k = roh(con, "kauf", "2011-01-05", papier_id=506, stueck_e6=10 * MIO, netto_ct=100000, depot=depot)
    dokument(con, 960)
    bezug(con, k, 960)
    for nr, tag, st in ((962, "2012-12-31", 35), (963, "2018-12-31", 91)):
        _bestand(con, nr, tag, "ZZ00SPLF0006", st, 506)
    for tag, z, n in (("2012-06-10", 7, 2), ("2017-06-10", 13, 5)):
        con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kapitalmassnahme', 'split', ?, 506, 'Split?', ?)""",
                    (f"kapitalmassnahme:split:506:{tag}", json.dumps({"datum": tag, "z": z, "n": n})))
    con.commit()
    db.schreibe(con, lambda x: None)
    pp = {x["daten"]["datum"]: x for x in c.get("/api/pruefliste").json()["pruefpunkte"] if x["unterart"] == "split"}
    assert pp["2012-06-10"]["vorschlaege"][0]["antwort"] == "wie_vorschlag"
    zweit = pp["2017-06-10"]["vorschlaege"][0]
    assert zweit["antwort"] == "andere_art" and zweit["fehlt"] == [] and "vorige" in zweit["hinweis"]
    assert zweit["werte"]["buchung"]["verh_z"] == 13

"""Sammelweg für sichere Vorschläge: GET listet die Fragen mit genau einem Ein-Klick-Vorschlag in Buchungsreihenfolge, POST
bucht nacheinander und prüft nach jeder Buchung neu. Ergebnis gleich dem Einzelweg. Nur erfundene Daten."""
import contextlib
import json

from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from tests import test_einlesen_muster as m
from tests.test_web_antworten_depot import _hoch, _offen, _zwei_depots

NORD = m.ISIN["nord"]


@contextlib.contextmanager
def _client(pfad):
    pfad.mkdir()
    env = ms.umgebung(pfad, basis_url="http://testserver", muster=False)
    with TestClient(ms.app(env), base_url="http://testserver", headers=ms.kopfzeilen(env)) as c:
        c.app.state.lesen = m.lesen
        c.con = db.oeffnen(ms.datenbank(env))
        yield c
        c.con.close()


def _aufbau(c):
    """Abhängigkeiten: eine Spitze (Kennung zuerst), ein Split doppelt gefragt (Bestandsfrage und Kursquelle, nur einmal
    buchen), ein Entgelt laut Kontozeile (nach dem Split) und eine Kursfrage mit drei Ein-Klick-Antworten (nicht
    im Sammelweg)."""
    _zwei_depots(c)
    _hoch(c, m.abrechnung(depot="02", stueck="100", beleg="9000001", datum="2026-01-05"))
    _hoch(c, m.bestandsbericht([{**m.position(NORD, "300", depot="02"), "datum_letzte_buchung": "2026-05-10"},
                                {**m.position("ZZ00NOSP0007", "0.4", depot="02"), "name": "NORD AG - SPITZE"}], stichtag="2026-06-30"))
    u = m.umsatz("2026-07-10", "-60.00", "kapitaltransaktion", isin=NORD, stueck="300",
                 vorschlag={"art": "entgelt", "grund": "x", "betrag": "-60.00"})
    _hoch(c, m.kontoauszug([u], von="2026-07-01", bis="2026-07-31"))
    # zuletzt die Kursquelle, noch ohne neuen Abgleich: Bis zum nächsten Schreiben stehen beide Fragen da
    pid = c.con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    c.con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kapitalmassnahme', 'split', ?, ?, 'Split?', ?)""",
                  (f"kapitalmassnahme:split:{pid}:2026-05-10", pid, json.dumps({"datum": "2026-05-10", "z": 3, "n": 1})))
    c.con.commit()


def _buchungen(c):
    return sorted(tuple(r) for r in c.con.execute("""SELECT b.art, p.isin, b.depot_id, b.datum, b.stueck_e6, b.netto_ct, b.verh_z, b.verh_n
                                                     FROM buchung b LEFT JOIN papier p ON p.id = b.papier_id WHERE b.aktiv = 1"""))


def test_sammelweg_gleich_einzelweg_in_richtiger_reihenfolge(tmp_path):
    with _client(tmp_path / "sammel") as a, _client(tmp_path / "einzel") as b:
        _aufbau(a)
        _aufbau(b)
        liste = a.get("/api/pruefliste/sicher").json()["fragen"]
        arten = [(x["antwort"], x["art"]) for x in liste]
        assert arten[0] == ("kennung_von", None)                                         # Kennung zuerst
        assert [x for x in arten if x[1] == "split"] and arten.index(next(x for x in arten if x[1] == "split")) < \
            arten.index(next(x for x in arten if x[1] == "gebuehr"))         # Split vor dem Entgelt
        assert not any(x["antwort"] in ("kurs_ok", "sperren") for x in liste)            # mehrere Ein-Klick: nicht dabei
        r = a.post("/api/pruefliste/sicher", json={"ids": [x["id"] for x in liste], "pruef": {str(x["id"]): x["pruef"] for x in liste}}).json()
        assert r["offen"] == [] and all(x["ok"] or x.get("geaendert") for x in r["ergebnisse"]), r
        # nach jeder Buchung neu geprüft: die zweite Splitfrage hat sich erledigt oder ihr Vorschlag geändert, nie doppelt gebucht
        assert sum(1 for x in r["ergebnisse"] if x.get("schon") or x.get("geaendert")) >= 1
        # Einzelweg: dieselben Fragen in derselben Reihenfolge einzeln, erledigte überspringen
        for x in b.get("/api/pruefliste/sicher").json()["fragen"]:
            p = next((y for y in _offen(b) if y["id"] == x["id"]), None)
            if p is None:
                continue
            v = next((v for v in p["vorschlaege"] if v["einklick"]), None)
            if v is None:
                continue                         # hat sich durch die vorige Buchung geändert: wie im Sammelweg nicht buchen
            assert b.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": v["werte"]}).status_code == 200
        assert _buchungen(a) == _buchungen(b)
        assert sum(1 for z in _buchungen(a) if z[0] == "split") == 1
        nochmal = a.post("/api/pruefliste/sicher", json={"ids": [x["id"] for x in liste]}).json()["ergebnisse"]
        assert all((x["ok"] and x.get("schon")) or x.get("geaendert") for x in nochmal)  # Wiederholen gefahrlos
        assert _buchungen(a) == _buchungen(b)


def test_geaenderter_vorschlag_wird_nicht_gebucht(tmp_path):
    with _client(tmp_path / "a") as a:
        _aufbau(a)
        liste = a.get("/api/pruefliste/sicher").json()["fragen"]
        x = next(y for y in liste if y["art"] == "gebuehr")
        r = a.post("/api/pruefliste/sicher", json={"ids": [x["id"]], "pruef": {str(x["id"]): "anders"}}).json()["ergebnisse"]
        assert r[0]["ok"] is False and r[0]["geaendert"] is True and r[0]["vorschlaege"]
        assert not a.con.execute("SELECT 1 FROM buchung WHERE art = 'gebuehr'").fetchone()

"""Schnelle Lese-Routen an einem großen erfundenen Bestand (tests/muster/ladebestand.py): GET /api/depot,
GET /api/pruefliste, GET /api/pruefliste/sicher und GET /api/status antworten wie der alte Rechenweg (tests/rechenweg_alt
bzw. der alte Weg ohne Zwischenstand); einzige gewollte Änderung: die Kurse in GET /api/depot mit 12 gültigen Stellen.
Laufzeit über die Zahl teurer Aufrufe und das Verhältnis alt zu neu (CPU-Zeit), nie über feste Millisekunden.
Nur erfundene Daten."""
import contextlib
import datetime as dt
import gzip
import json
import random
import shutil
import sqlite3
import time
from fractions import Fraction

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db, lesestand
from lotwise.ausgabe import depot_json
from lotwise.einlesen import pruefliste, sammelweg
from lotwise.kern import ableitung
from lotwise.kern.ableitung import MENGEN_SPALTEN, _buchungen, _Papiere, bestaende
from lotwise.kurse import reihen
from lotwise.web import routen_status
from lotwise.zahlen import rund_e6
from tests.rechenweg_alt import reihen as reihen_alt
from tests.rechenweg_alt import verteile as verteile_alt

STAND = "2026-12-18"


@pytest.fixture(scope="module")
def gross(tmp_path_factory):
    from tests.muster.ladebestand import bauen
    pfad = tmp_path_factory.mktemp("lade") / "lade.sqlite"
    bauen(pfad).close()
    return pfad


@pytest.fixture(scope="module")
def lesen(gross):
    """Nur lesende Verbindung auf den gemeinsamen Bestand (Tests, die schreiben, arbeiten auf einer Kopie)."""
    con = db.oeffnen(gross)
    yield con
    con.close()


@pytest.fixture
def kopie(gross, tmp_path):
    ziel = tmp_path / "kopie.sqlite"
    shutil.copy(gross, ziel)
    con = db.oeffnen(ziel)
    yield con
    con.close()


@pytest.fixture
def c(gross, tmp_path):
    env = ms.umgebung(tmp_path, basis_url="http://testserver", muster=False)
    shutil.copy(gross, ms.datenbank(env))
    with TestClient(ms.app(env), base_url="http://testserver", headers=ms.kopfzeilen(env)) as client:
        client.env = env
        client.con = db.oeffnen(ms.datenbank(env))
        yield client
        client.con.close()


def _cpu(fn, n=2):
    best = None
    for _ in range(n):
        t = time.process_time()
        fn()
        d = time.process_time() - t
        best = d if best is None else min(best, d)
    return max(best, 1e-3)


def _cpu_paar(alt, neu, n=4):
    """CPU-Zeit beider Rechenwege abwechselnd, je die beste: Nacheinander gemessen fiele ein schnellerer Takt des Rechners nur auf einen von beiden."""
    zeiten = [(_cpu(alt, 1), _cpu(neu, 1)) for _ in range(n)]
    return min(a for a, _ in zeiten), min(b for _, b in zeiten)


def _zaehler(monkeypatch, ziel, name):
    """Ersetzt ziel.name durch eine zählende Hülle; gibt die Liste der Aufrufe (eine 1 je Aufruf)."""
    n, echt = [], getattr(ziel, name)

    def huelle(*a, **k):
        n.append(1)
        return echt(*a, **k)
    monkeypatch.setattr(ziel, name, huelle)
    return n


def test_muster_ist_gross(lesen):
    eins = lambda sql: lesen.execute(sql).fetchone()[0]
    assert eins("SELECT count(*) FROM depot") == 2
    assert eins("SELECT count(*) FROM papier WHERE ist_index = 0") >= 140
    assert eins("SELECT count(*) FROM buchung") >= 3000
    assert eins("SELECT count(*) FROM kurs") >= 200_000
    assert eins("SELECT count(*) FROM devisenkurs") >= 18_000
    assert eins("SELECT count(*) FROM bestand_bank") >= 1_300
    assert eins("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'") >= 55
    assert eins("SELECT count(*) FROM pruefpunkt WHERE status = 'offen' AND art = 'kapitalmassnahme' AND unterart = 'konto'") == 38
    assert len(reihen.tage(bis=STAND)) >= 3000


# --- GET /api/depot -------------------------------------------------------------------------------------------------

def _ohne_von_selbst(daten):
    """Welche Splits von selbst gebucht sind, nennt der alte Rechenweg nicht."""
    assert any("von_selbst" in s for l_ in daten["splits"].values() for s in l_)
    return {**daten, "splits": {i: [{k: v for k, v in s.items() if k != "von_selbst"} for s in l_] for i, l_ in daten["splits"].items()}}


def test_reihen_alt_gleich_neu(lesen):
    tage = reihen.tage(bis=STAND)
    frueher = reihen_alt.alle(lesen, tage)
    for s in frueher["kursstand"].values():
        del s["veraltet"]                       # entscheidet seither depot_json je Papier gegen heute (reihen.veraltet)
    assert _ohne_von_selbst(reihen.alle(lesen, tage)) == frueher
    alt, neu = reihen_alt.kurs_eur(lesen), reihen.kurs_eur(lesen)
    rnd = random.Random(5)
    tage_ = rnd.sample(tage, 300) + ["2015-01-02", "2026-12-19", "2026-12-20", "2024-02-29", "2026-11-20"]
    for (pid,) in lesen.execute("SELECT id FROM papier"):
        assert [neu(pid, t) for t in tage_] == [alt(pid, t) for t in tage_], pid


def test_depot_daten_alt_gleich_neu(lesen, monkeypatch):
    """depot_json.daten (vor dem Schreiben der Antwort) ist Wert für Wert gleich dem alten Rechenweg."""
    neu = depot_json.daten(lesen, "t")
    with monkeypatch.context() as m:
        m.setattr(depot_json, "reihen", reihen_alt)
        m.setattr(depot_json, "kein_kurs", reihen_alt.kurs_eur(lesen))     # der alte Rechenweg gibt der Ableitung einen Kursspeicher
        m.setattr(ableitung, "verteile", verteile_alt.verteile)
        alt = depot_json.daten(lesen, "t")
    assert alt["tranchen"] and alt["kurse"] and alt["index"]
    assert _ohne_von_selbst(neu) == alt


def test_depot_antwort_kleiner_kurse_mit_zwoelf_stellen(lesen):
    """Die Antwort ist dasselbe JSON wie bisher, nur jeder Wert in `kurse` und `index` mit 12 gültigen Stellen: Abweichung je
    Wert höchstens das 5e-12-Fache, bei den Beständen des Musters (Stück aller Käufe zusammen) unter 1/100 Cent je Papier und Tag."""
    lesen.execute("BEGIN")
    try:
        d = depot_json.daten(lesen, "t")
    finally:
        lesen.execute("ROLLBACK")
    _, z = depot_json.antwort(lesen, "t", "nutzer")
    neu = json.loads(gzip.decompress(z))
    alt_roh = json.dumps(d, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    alt = json.loads(alt_roh)
    assert {k: v for k, v in neu.items() if k not in ("kurse", "index")} == {k: v for k, v in alt.items() if k not in ("kurse", "index")}
    stueck = {}
    for t in d["tranchen"]:
        stueck[t["isin"]] = stueck.get(t["isin"], 0) + t["stueck"]
    groesste = 0.0
    for teil in ("kurse", "index"):
        assert list(neu[teil]) == list(alt[teil])
        for k, reihe in alt[teil].items():
            assert len(neu[teil][k]) == len(reihe)
            for a, n in zip(reihe, neu[teil][k]):
                if a is None:
                    assert n is None
                    continue
                assert n == float("%.12g" % a) and abs(n - a) <= 5e-12 * abs(a)
                groesste = max(groesste, abs(n - a) * stueck.get(k, 0))
    assert groesste < 0.0001, groesste                                      # Euro je Papier und Tag
    assert len(gzip.decompress(z)) < 0.85 * len(alt_roh)
    assert len(z) < len(gzip.compress(alt_roh, 6, mtime=0))                 # auch gepackt kleiner (Stufe 1 statt 6)


@pytest.mark.messung
def test_depot_weniger_arbeit_und_schneller(lesen, monkeypatch):
    """Ein Kursspeicher statt zwei, die Buchungen einmal gelesen, keine Abfrage je Tag und Papier mehr; CPU-Zeit mindestens 1,5-mal weniger (gemessen rund
    2-mal) als der alte Rechenweg mit Antwort wie bisher."""
    with monkeypatch.context() as m:
        kurse = _zaehler(m, reihen._Kurse, "__init__")
        je_tag = _zaehler(m, reihen._Kurse, "__call__")
        buchungen = _zaehler(m, ableitung, "_buchungen")
        m.setattr(reihen, "_buchungen", ableitung._buchungen)
        depot_json.antwort(lesen, "t", "nutzer")
    assert (len(kurse), len(je_tag), len(buchungen)) == (1, 0, 1)

    def alt():
        with monkeypatch.context() as m:
            m.setattr(depot_json, "reihen", reihen_alt)
            m.setattr(depot_json, "kein_kurs", reihen_alt.kurs_eur(lesen))
            m.setattr(ableitung, "verteile", verteile_alt.verteile)
            lesen.execute("BEGIN")
            try:
                d = depot_json.daten(lesen, "t")
            finally:
                lesen.execute("ROLLBACK")
            gzip.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(), 6, mtime=0)
    t_alt, t_neu = _cpu_paar(alt, lambda: depot_json.antwort(lesen, "t", "nutzer"))
    assert t_alt / t_neu >= 1.5, (t_alt, t_neu)


def test_verteile_alt_gleich_neu():
    rnd = random.Random(9)
    for _ in range(30_000):
        g = [rnd.choice((0, rnd.randint(0, 10**7), Fraction(rnd.randint(0, 10**6), rnd.randint(1, 9)), Fraction(rnd.randint(-3, 40), 3)))
             for _ in range(rnd.randint(1, 6))]
        b = rnd.choice((0, 1, -1, 99, rnd.randint(-10**8, 10**8)))
        try:
            alt = verteile_alt.verteile(b, g)
        except ValueError:
            with pytest.raises(ValueError):
                ableitung.verteile(b, g)
            continue
        assert ableitung.verteile(b, g) == alt, (b, g)


# --- GET /api/pruefliste und /sicher --------------------------------------------------------------------------------

def _bestand_alt(con, depot_id, papier_id, stichtag):
    """ableitung.bestand vor der Beschleunigung (alle Buchungen, jedes Mal neu gelesen)."""
    alle, _ = _buchungen(con, spalten=MENGEN_SPALTEN)
    pap = _Papiere(alle, [])
    summe = bestaende(alle, pap, [stichtag])[stichtag].get((depot_id, papier_id), 0)
    return rund_e6(summe / pap.faktor(papier_id, stichtag))


def test_bestand_alt_gleich_neu(lesen):
    """Bestand je Depot, Papier und Stichtag nur über die eigenen Buchungen gerechnet: derselbe wie über alle (alle Papiere,
    Splits, der Umtausch, Tage davor, daran und danach)."""
    alle, _ = _buchungen(lesen, spalten=MENGEN_SPALTEN)
    pap = _Papiere(alle, [])
    besondere = {b["datum"] for b in alle if b["art"] in ("split", "kennungswechsel", "abspaltung")}
    rnd = random.Random(3)
    nachbarn = {(dt.date.fromisoformat(t) + dt.timedelta(d)).isoformat() for t in besondere for d in (-1, 1)}
    tage = sorted(besondere | nachbarn | set(rnd.sample(reihen.tage(bis=STAND), 25)) | {"2017-01-01", STAND})
    erwartet = bestaende(alle, pap, tage)
    papiere = [p for (p,) in lesen.execute("SELECT id FROM papier WHERE ist_index = 0")] + [None]
    with lesestand.abschnitt(lesen):
        for t in tage:
            for d in ("eigen", "zweit"):
                for p in papiere:
                    soll = rund_e6(erwartet[t].get((d, p), 0) / pap.faktor(p, t))
                    assert ableitung.bestand(lesen, d, p, t) == soll, (d, p, t)
    for d, p, t in [("eigen", p, t) for p in papiere[:40:7] for t in tage[::9]]:       # ohne Abschnitt, gegen den alten Weg
        assert ableitung.bestand(lesen, d, p, t) == _bestand_alt(lesen, d, p, t)


@contextlib.contextmanager
def _alter_weg(monkeypatch):
    """Rechenweg der Prüfliste vor der Beschleunigung: Bestand über alle Buchungen, kein Zwischenstand."""
    with monkeypatch.context() as m:
        m.setattr(ableitung, "bestand", _bestand_alt)
        m.setattr(lesestand, "merken", lambda con, schluessel, fn: fn())
        yield


def _json(x):
    return json.loads(json.dumps(x, ensure_ascii=False, default=jsonable_encoder))


def test_pruefliste_und_sicher_alt_gleich_neu(c, monkeypatch):
    selbst = c.con.execute("SELECT min(id) FROM pruefpunkt WHERE loesung = 'selbst_gebucht'").fetchone()[0]
    assert c.post("/api/pruefliste/wieder_oeffnen", json={"ids": [selbst]}).status_code == 200      # damit auch ein Split offen ist
    neu = {u: c.get(u).json() for u in ("/api/pruefliste", "/api/pruefliste?status=alle", "/api/pruefliste?art=kapitalmassnahme",
                                        "/api/pruefliste/sicher")}
    with _alter_weg(monkeypatch):
        def liste(sql, args=()):
            return _json([pruefliste.als_api(c.con, r) for r in c.con.execute(
                "SELECT * FROM pruefpunkt WHERE 1" + sql + " ORDER BY status <> 'offen', art, erstellt, id", args)])
        alt = {"/api/pruefliste": liste(" AND status = 'offen'"), "/api/pruefliste?status=alle": liste(""),
               "/api/pruefliste?art=kapitalmassnahme": liste(" AND status = 'offen' AND art = ?", ("kapitalmassnahme",)),
               "/api/pruefliste/sicher": _json(sammelweg.liste(c.con))}
    for u in alt:
        if u.endswith("sicher"):
            assert neu[u] == {"fragen": alt[u], "anzahl": len(alt[u])}
        else:
            nur_route = {k for p in neu[u]["pruefpunkte"] for k in p} - {k for p in alt[u] for k in p}
            assert nur_route == {"bereich", "rang"}, u                      # ordnet die Route ein (test_pruefliste_gruppen)
            assert [{k: v for k, v in p.items() if k not in nur_route} for p in neu[u]["pruefpunkte"]] == alt[u], u
    assert len(alt["/api/pruefliste/sicher"]) >= 20 and len(alt["/api/pruefliste"]) >= 55
    assert {v["titel"].split(" ")[0] for p in alt["/api/pruefliste"] for v in p["vorschlaege"]} >= {"Abspaltung", "Rückzahlung", "Split"}


def test_pruefliste_rechnet_einmal_fuer_beide_routen(c, monkeypatch):
    """Die Vorschläge entstehen je Stand der Datenbank einmal; die Buchungen liest eine Anfrage höchstens zweimal (nicht je
    Bestand, Kursspeicher und Splitprüfung neu)."""
    api = _zaehler(monkeypatch, pruefliste, "als_api")
    buchungen = _zaehler(monkeypatch, ableitung, "_buchungen")
    for modul in ("lotwise.kurse.reihen", "lotwise.kurse.splits"):
        import importlib
        mod = importlib.import_module(modul)
        if hasattr(mod, "_buchungen"):
            monkeypatch.setattr(mod, "_buchungen", ableitung._buchungen)
    offen = c.con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    assert c.get("/api/pruefliste").status_code == 200
    assert (len(api), len(buchungen)) == (offen, 2), (len(api), len(buchungen))
    api.clear()
    assert c.get("/api/pruefliste/sicher").status_code == 200
    assert c.get("/api/pruefliste").status_code == 200
    assert c.get("/api/pruefliste?status=alle").status_code == 200
    geschlossen = c.con.execute("SELECT count(*) FROM pruefpunkt WHERE status <> 'offen'").fetchone()[0]
    assert len(api) == geschlossen                                           # nur die erledigten, die offenen nie zweimal


@pytest.mark.messung
def test_pruefliste_schneller_als_alter_weg(c, monkeypatch):
    """Ohne den gemeinsamen Zwischenstand gemessen (jede Runde rechnet neu): mindestens 5-mal weniger CPU-Zeit (gemessen rund
    20-mal)."""
    def neu():
        c.app.state.pruefliste.clear()
        assert c.get("/api/pruefliste").status_code == 200

    def alt():
        with _alter_weg(monkeypatch):
            [pruefliste.als_api(c.con, r) for r in c.con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'")]
    t_alt, t_neu = _cpu_paar(alt, neu)
    assert t_alt / t_neu >= 5, (t_alt, t_neu)


def test_pruefliste_etag_und_304(c):
    r = c.get("/api/pruefliste")
    e = r.headers["etag"]
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    leer = c.get("/api/pruefliste", headers={"If-None-Match": e})
    assert leer.status_code == 304 and leer.content == b"" and leer.headers["etag"] == e
    s = c.get("/api/pruefliste/sicher")
    assert s.headers["etag"] != e and c.get("/api/pruefliste/sicher", headers={"If-None-Match": s.headers["etag"]}).status_code == 304
    assert c.get("/api/pruefliste?status=alle").headers["etag"] not in (e, s.headers["etag"])
    assert c.get("/api/pruefliste?art=kapitalmassnahme", headers={"If-None-Match": e}).status_code == 200
    z = c.get("/api/pruefliste", headers={**ms.kopfzeilen(c.env, nutzer="zweit"), "If-None-Match": e})   # anderes Konto
    assert z.status_code == 200 and z.json()["anzahl"] == 0 and z.headers["etag"] != e
    # eine Antwort (Schreibvorgang): neuer Stand, neuer ETag, Frage nicht mehr offen
    p = next(x for x in r.json()["pruefpunkte"] if x["art"] == "unbekanntes_papier")
    assert c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "ignorieren"}).status_code == 200
    r2 = c.get("/api/pruefliste", headers={"If-None-Match": e})
    assert r2.status_code == 200 and r2.headers["etag"] != e and p["id"] not in {x["id"] for x in r2.json()["pruefpunkte"]}
    assert c.get("/api/pruefliste/sicher", headers={"If-None-Match": s.headers["etag"]}).status_code == 200


def test_pruefliste_neu_auch_ohne_neuen_datenstand(c):
    """Schreibt jemand an db.schreibe vorbei in die Datei (andere Verbindung, kein neuer Datenstand), gilt der Zwischenstand
    nicht mehr und kein alter ETag passt."""
    r = c.get("/api/pruefliste")
    s = c.get("/api/pruefliste/sicher")
    stand = db.datenstand(c.con)
    fremd = sqlite3.connect(ms.datenbank(c.env))
    pid = 70
    neu = fremd.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kapitalmassnahme', 'split',
                           'kapitalmassnahme:split:test', ?, 'Split?', '{"datum": "2026-11-10", "z": 2, "n": 1}')""", (pid,)).lastrowid
    fremd.commit()
    fremd.close()
    assert db.datenstand(c.con) == stand
    r2 = c.get("/api/pruefliste", headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 200 and neu in {x["id"] for x in r2.json()["pruefpunkte"]}
    assert c.get("/api/pruefliste/sicher", headers={"If-None-Match": s.headers["etag"]}).status_code == 200


def test_lesestand_nur_im_abschnitt_und_ohne_schreiben(kopie):
    zaehler = []

    def fn():
        zaehler.append(1)
        return len(zaehler)
    assert lesestand.merken(kopie, "x", fn) == 1 and lesestand.merken(kopie, "x", fn) == 2      # außerhalb: jedes Mal
    with lesestand.abschnitt(kopie):
        assert lesestand.merken(kopie, "x", fn) == 3 and lesestand.merken(kopie, "x", fn) == 3
        kopie.execute("UPDATE einstellung SET wert = wert WHERE schluessel = 'datenstand'")       # geschrieben: neu rechnen
        assert lesestand.merken(kopie, "x", fn) == 4
    assert not kopie.in_transaction and kopie.lesestand is None


# --- GET /api/status ------------------------------------------------------------------------------------------------

def test_status_zaehlt_veraltete_wie_das_depot(kopie):
    """GET /api/status rechnet ohne Kursreihen, zählt aber dieselben Papiere wie `kursstand` in GET /api/depot."""
    kopie.execute("DELETE FROM einstellung WHERE schluessel = 'muster'")

    def beide(heute):
        d = depot_json.daten(kopie, "t", heute)
        gehalten = {t["isin"] for t in d["tranchen"] if t["rest"] > 0}
        return routen_status._kursstand(kopie, heute)[1], sum(s["veraltet"] for i, s in d["kursstand"].items() if i in gehalten)
    yahoo = [p for (p,) in kopie.execute("SELECT id FROM papier WHERE kursquelle = 'yahoo' AND ist_index = 0 ORDER BY id")]
    kopie.execute("DELETE FROM kurs WHERE papier_id IN (?, ?, ?) AND datum > '2026-12-10'", yahoo[1:4])
    kopie.execute("UPDATE kurs SET status = 'gesperrt' WHERE papier_id = ? AND datum > '2026-12-01'", (yahoo[5],))
    kopie.execute("UPDATE kurs SET status = 'gesperrt' WHERE papier_id = ?", (yahoo[7],))               # ohne nutzbaren Kurs: Rückfall
    kopie.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, '2026-12-21', 'hand', 1.0, 'EUR', 'ok')",
                  (yahoo[8],))
    for heute in ("2026-12-21", "2027-01-15", "2027-03-01"):
        status, depot = beide(heute)
        assert status == depot > 0, heute
    assert routen_status._kursstand(kopie, "2026-12-21")[0] == "2026-12-21"
    kopie.execute("DELETE FROM kurs")
    assert routen_status._kursstand(kopie, "2026-12-21")[0] is None

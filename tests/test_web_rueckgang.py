"""GET /api/rueckgang (api_formate.md 3b): dieselben Zahlen wie die Benachrichtigung depot_rueckgang, Zuschnitt auf den Zeitraum,
nur das eigene Konto, Zwischenspeicher. Alles erfunden."""
import concurrent.futures
import contextlib
import json
import threading
import time
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db, plaetze
from lotwise.ausgabe import kennzahlen, rueckgang
from lotwise.web import routen_depot
from lotwise.web.app import Konfiguration
from tests.muster import depot as muster
from tests.test_meldungen_daten import _ausgang, lage  # noqa: F401
from tests.test_meldungen_depot import _ohne_kaufpreis
from tests.test_meldungen_gewinn import NORD, _kurs, _roh, depot  # noqa: F401
from tests.test_meldungen_kurs import MIO, _regel, _tag

BASIS = "https://depot.muster.test"
FELDER = {"datenstand", "stand", "tage", "werte", "jetzt", "tiefster", "frage_offen"}
LEER = {"tage": [], "werte": [], "jetzt": None, "tiefster": None}


def _heute(monkeypatch, tag):
    monkeypatch.setattr(Konfiguration, "heute", property(lambda self: tag))


def _holen(c, **params):
    r = c.get("/api/rueckgang", params=params)
    assert r.status_code == 200, r.text
    assert set(r.json()) == FELDER
    return r.json()


# --- Rückgang gleich Benachrichtigung ---
def test_rueckgang_gleich_benachrichtigung(depot, monkeypatch):  # noqa: F811
    """Jeden Tag, für alles und ein Depot: jetzt.prozent ist der Wert der Regel, Höchststand derselbe. Mit Dividende am Ex-Tag, stillem
    Tag, Papier ohne Kaufpreis, Nachkauf und Verkauf."""
    m, n, c, pn, ps, *_ = depot
    po = _ohne_kaufpreis(c)
    for p, w in ((pn, 100.0), (ps, 50.0), (po, 30.0)):
        _kurs(m, c, p, 0, w)
    c.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, status, daten, text) "
              "VALUES ('kapitalmassnahme', 'unechter_split', 'x', ?, 'erledigt', ?, 'x')", (ps, json.dumps({"datum": _tag(5)})))
    regeln = {(): m.regel_anlegen(n, "depot_rueckgang", parameter={"prozent": 1, "abstand": 0}),
              ("zwei",): m.regel_anlegen(n, "depot_rueckgang", ziel="depot", ziel_id="zwei", parameter={"prozent": 1, "abstand": 0})}
    folge = {1: (104.0, 52.0, 31.0), 2: (99.0, 51.0, 30.0), 5: (97.0, 20.0, 29.0), 6: (101.0, 21.0, 33.0), 7: (90.0, 19.0, 28.0),
             8: (95.0, 22.0, 30.0)}
    meldungen = 0
    with TestClient(m.app, base_url=BASIS, headers={"X-Test-Nutzer": "muster"}) as client:
        for i, werte in folge.items():
            if i == 2:
                _roh(c, "kauf", _tag(2), pn, stueck_e6=5 * MIO, netto_ct=50000)
                _roh(c, "dividende", _tag(2), ps, depot="zwei", brutto_ct=900, netto_ct=900, ex_tag=_tag(2))
            if i == 6:
                _roh(c, "verkauf", _tag(6), pn, stueck_e6=5 * MIO, brutto_ct=50500, netto_ct=50000)
            for p, w in zip((pn, ps, po), werte):
                _kurs(m, c, p, i, w)
            _heute(monkeypatch, _tag(i))
            m.auswerten(n)
            for depots, rid in regeln.items():
                jetzt = _holen(client, depot=list(depots))["jetzt"]
                assert jetzt["tag"] == _tag(i) and jetzt["prozent"] == _regel(n, rid)["letzter_wert"], (i, depots)
            neu = _ausgang(n)[meldungen:]
            meldungen += len(neu)
            for _, _, f in neu:
                jetzt = _holen(client, depot=[] if "depot" not in f else ["zwei"])["jetzt"]
                assert (jetzt["prozent"], jetzt["hoch_tag"]) == (f["prozent"], f["hoch_datum"])
    assert meldungen >= 2


def test_stille_tage_nur_wo_es_etwas_zu_finden_gibt(depot, monkeypatch):  # noqa: F811
    """Ohne Split und ohne Kapitalmaßnahme wird die Kursreihe gar nicht erst gelesen."""
    _, _, c, pn, *_ = depot
    monkeypatch.setattr(rueckgang, "schluss", lambda *a: pytest.fail("Kursreihe gelesen"))
    assert rueckgang.stille_tage(c, {}, NORD, pn) == set()


# --- Zuschnitt, von Hand gerechnet ---
def _reihe(werte, bestand=((("2026-01-01", None),))):
    tage = [f"2026-01-{i:02d}" for i in range(1, len(werte) + 1)]
    hoch = [max(werte[:i + 1]) for i in range(len(werte))]
    return {"datenstand": 1, "stand": tage[-1], "tage": tage, "werte": werte, "hoch": hoch, "bestand": list(bestand), "frage_offen": False}


def test_ausschnitt():
    r = _reihe([1.0, 1.25, 1.0, 0.75, 1.0, 1.25, 1.125])
    a = rueckgang.ausschnitt(r)
    assert a["tage"] == r["tage"] and a["werte"] == [0, 0, 0.2, 0.4, 0.2, 0, 0.1]
    assert a["jetzt"] == {"tag": "2026-01-07", "prozent": 10.0, "hoch_tag": "2026-01-02"}
    assert a["tiefster"] == {"tag": "2026-01-04", "prozent": 40.0, "hoch_tag": "2026-01-02", "aufgeholt_am": "2026-01-06"}
    # ab dem 3.: der Tag davor ist dabei, der Höchststand bleibt der seit dem ersten Kauf; aufgeholt zählt auch nach dem Zeitraum
    b = rueckgang.ausschnitt(r, "2026-01-03", "2026-01-05")
    assert b["tage"] == r["tage"][1:5] and b["werte"] == [0, 0.2, 0.4, 0.2]
    assert b["jetzt"] == {"tag": "2026-01-05", "prozent": 20.0, "hoch_tag": "2026-01-02"}
    assert b["tiefster"]["aufgeholt_am"] == "2026-01-06"
    assert rueckgang.ausschnitt(r, "2026-01-05")["werte"][0] == 0.4
    assert rueckgang.ausschnitt(r, bis="2030-01-01") == a                                 # höchstens der Stand
    assert rueckgang.ausschnitt(r, "2026-01-07")["tiefster"]["aufgeholt_am"] is None
    oben = rueckgang.ausschnitt(r, "2026-01-02", "2026-01-02")
    assert oben["tiefster"] is None and oben["jetzt"]["prozent"] == 0
    davor = rueckgang.ausschnitt(r, "2025-01-01", "2025-12-31")
    assert {k: davor[k] for k in LEER} == LEER


def test_ausschnitt_ohne_bestand_und_gerundet():
    r = _reihe([1.0, 3.0, 2.0], [("2026-01-01", "2026-01-03")])
    a = rueckgang.ausschnitt(r)
    assert a["jetzt"] is None and a["werte"] == [0, 0, 0.33333] and a["tiefster"]["prozent"] == 33.333333
    assert rueckgang.ausschnitt(r, bis="2026-01-02")["jetzt"]["tag"] == "2026-01-02"


def test_genau_wieder_am_hoechststand_ist_aufgeholt():
    """Die Wertentwicklung trägt Rechenrauschen: Sie endet hier knapp unter 1, obwohl der Kurs genau zum alten Hoch zurückkehrt."""
    kurse = [54.02, 15.16, 30.89, 54.02, 60.0]
    tage = [f"2026-01-{i:02d}" for i in range(5, 10)]
    t = {"isin": "ZZ00RAUSCH01", "datum": tage[0], "stueck": 7, "rest": 7, "einstand": 378.14, "abgaenge": [], "ertraege": []}
    werte = [x for _, x in kennzahlen.Rechner({"tage": tage, "stand": tage[-1], "tranchen": [t], "kurse": {"ZZ00RAUSCH01": kurse}}).index_verlauf([t])]
    assert werte[3] < 1
    for n in (4, 5):
        r = {**_reihe(werte[:n]), "tage": tage[:n], "stand": tage[n - 1]}
        assert rueckgang.ausschnitt(r)["tiefster"]["aufgeholt_am"] == tage[3]
    assert rueckgang.ausschnitt({**_reihe(werte[:4]), "tage": tage[:4], "stand": tage[3]})["jetzt"]["prozent"] == 0


def test_kein_rueckgang_ohne_bestand():
    """Nach dem letzten Verkauf bleibt die Wertentwicklung stehen; der Abstand zum Höchststand ist dann keiner mehr. Der Tag des Verkaufs
    zählt noch, auch wenn er auf ein Wochenende fällt (dann der nächste Handelstag)."""
    r = _reihe([1.0, 0.8, 0.8, 0.8, 0.8, 0.8, 0.6, 0.8], [("2026-01-01", "2026-01-02"), ("2026-01-01", "2026-01-01"), ("2026-01-06", None)])
    a = rueckgang.ausschnitt(r)
    assert a["werte"] == [0, 0.2, None, None, None, 0.2, 0.4, 0.2]
    assert a["tiefster"]["tag"] == "2026-01-07" and a["jetzt"]["prozent"] == 20
    leer = rueckgang.ausschnitt(r, "2026-01-03", "2026-01-05")
    assert leer["tage"] == r["tage"][1:5] and leer["werte"] == [0.2, None, None, None] and leer["tiefster"] is leer["jetzt"] is None
    assert rueckgang.ausschnitt(r, "2026-01-04", "2026-01-05")["werte"] == [None] * 3
    woche = {**_reihe([1.0, 0.9, 0.7, 0.7], [("2026-01-08", "2026-01-10")]), "tage": ["2026-01-08", "2026-01-09", "2026-01-12", "2026-01-13"], "stand": "2026-01-13"}
    a = rueckgang.ausschnitt(woche)
    assert a["werte"] == [0, 0.1, 0.3, None] and a["tiefster"]["tag"] == "2026-01-12" and a["jetzt"] is None


# --- die Route ---
@pytest.fixture
def env(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS)
    c = db.oeffnen(ms.datenbank(env, "zweit"))
    c.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('geheim', 'Geheimes Depot', '[]')")
    pid = muster.papier(c, "ZZ00ZWEI0001", kursquelle="yahoo", symbol="ZWEI.X")
    muster.roh(c, "kauf", "2026-12-01", pid, depot="geheim", stueck_e6=10 * MIO, netto_ct=100000)
    c.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?,'yahoo',?,'EUR','ok')",
                  [(pid, "2026-12-01", 100), (pid, "2026-12-02", 50)])
    c.close()
    return env


@pytest.fixture
def app(env, monkeypatch):
    _heute(monkeypatch, "2026-12-15")
    return ms.app(env)


@pytest.fixture
def a(app, env):
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c


@pytest.fixture
def b(app, env):
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env, nutzer="zweit")) as c:
        yield c


def test_nur_das_eigene_konto(app, a, b):
    ra, rb = a.get("/api/rueckgang"), b.get("/api/rueckgang")
    assert rb.json()["jetzt"] == {"tag": "2026-12-02", "prozent": 50.0, "hoch_tag": "2026-12-01"}
    assert ra.json()["tage"][0] < "2017" and ra.json()["jetzt"] != rb.json()["jetzt"]
    assert ra.headers["cache-control"] == "no-store" and "Cookie" in ra.headers["vary"] and "etag" not in ra.headers
    fremd, erfunden = a.get("/api/rueckgang?depot=geheim"), a.get("/api/rueckgang?depot=gibtesnicht")
    assert fremd.status_code == erfunden.status_code == 422 and fremd.json() == erfunden.json()
    assert list(fremd.json()["fehler"]["felder"]) == ["depot"]
    assert b.get("/api/rueckgang?depot=eigen").json()["tage"] == []        # gleiche Kennung in beiden Konten: das eigene, leere
    assert b.get("/api/rueckgang?depot=geheim").json() == {**rb.json()}
    with TestClient(app, base_url=BASIS) as ohne:
        r = ohne.get("/api/rueckgang")
        assert r.status_code == 401


@pytest.mark.parametrize("frage,feld", [("von=1.2.2026", "von"), ("von=", "von"), ("bis=2026-02-30", "bis"), ("von=2026-12-02&bis=2026-12-01", "von"),
                                        ("von=2026-12-16", "von"), ("depot=eigen&depot=x", "depot")])
def test_falsche_angaben(a, frage, feld):
    r = a.get("/api/rueckgang?" + frage, headers={"If-None-Match": "*"})
    assert r.status_code == 422 and list(r.json()["fehler"]["felder"]) == [feld]


def test_nach_dem_letzten_verkauf(env, b):
    c = db.oeffnen(ms.datenbank(env, "zweit"))
    try:
        pid = c.execute("SELECT id FROM papier WHERE isin = 'ZZ00ZWEI0001'").fetchone()[0]
        db.schreibe(c, lambda c: muster.roh(c, "verkauf", "2026-12-03", pid, depot="geheim", stueck_e6=10 * MIO, brutto_ct=50000, netto_ct=50000))
        db.schreibe(c, lambda c: c.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?,'yahoo',50,'EUR','ok')",
                                               [(pid, f"2026-12-{t:02d}") for t in (3, 4, 7, 8)]))
    finally:
        c.close()
    d = _holen(b)
    assert dict(zip(d["tage"], d["werte"]))["2026-12-03"] == 0.5 and d["tiefster"]["prozent"] == 50 and d["jetzt"] is None
    d = _holen(b, von="2026-12-07")
    assert d["tage"][-1] >= "2026-12-08" and set(d["werte"]) == {None} and d["tiefster"] is d["jetzt"] is None


@pytest.mark.parametrize("jahr", [2027, 2025, 2023])
def test_beginn_am_29_februar_eines_gewoehnlichen_jahres(a, monkeypatch, jahr):
    """„letzte 12 Monate“, 3 und 5 Jahre am Stand 29.02.2028: derselbe Tag wie im Browser, der 1. März."""
    _heute(monkeypatch, "2028-02-29")
    d = _holen(a, von=f"{jahr}-02-29", bis="2028-02-29")
    assert d["tage"] and d == _holen(a, von=f"{jahr}-03-01", bis="2028-02-29")
    assert a.get("/api/rueckgang?von=2027-02-29&bis=2027-02-28").status_code == 422


def test_einmal_gerechnet_bis_zum_naechsten_stand(a, monkeypatch):
    gerechnet, echt = [], rueckgang.reihe
    monkeypatch.setattr(rueckgang, "reihe", lambda *x: gerechnet.append(x[1]) or echt(*x))
    erst = a.get("/api/rueckgang")
    jahr = _holen(a, von="2026-01-01")
    assert jahr["tage"][0] == "2025-12-31" and jahr["tage"][-1] == "2026-12-15" == jahr["stand"]
    assert gerechnet == [()]
    assert a.get("/api/rueckgang").json() == erst.json()
    _holen(a, depot="eigen")
    assert gerechnet == [(), ("eigen",)]
    assert a.put("/api/einstellungen", json={"einstellungen": {"verbrauchsfolge": "lifo"}}).status_code == 200
    assert _holen(a)["datenstand"] == erst.json()["datenstand"] + 1 and len(gerechnet) == 3


def test_ohne_kurs_ohne_bestand_mit_offener_frage(env, b):
    c = db.oeffnen(ms.datenbank(env, "zweit"))
    try:
        assert _holen(b)["frage_offen"] is False
        c.execute("INSERT INTO pruefpunkt(art, schluessel, papier_id, status, text) SELECT 'kapitalmassnahme', 'x', id, 'offen', 'x' FROM papier "
                  "WHERE isin = 'ZZ00ZWEI0001'")
        db.schreibe(c, lambda c: None)
        d = _holen(b)
        assert d["frage_offen"] is True and d["jetzt"]["prozent"] == 50
        db.schreibe(c, lambda c: c.execute("DELETE FROM kurs"))
        assert {k: v for k, v in _holen(b).items() if k in LEER} == LEER
        db.schreibe(c, lambda c: c.execute("UPDATE buchung SET aktiv = 0"))
        assert {k: v for k, v in _holen(b).items() if k in LEER} == LEER
    finally:
        c.close()


@pytest.mark.messung
def test_zeit_am_grossen_depot(tmp_path, monkeypatch):
    from tests.muster import tempobestand
    _heute(monkeypatch, "2026-12-22")
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    ms.datenbank(env).unlink()
    tempobestand.bauen(ms.datenbank(env)).close()
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        assert c.get("/api/depots").status_code == 200          # Konto geöffnet

        def dauer(**params):
            t = time.perf_counter()
            d = _holen(c, **params)
            return time.perf_counter() - t, d
        alle, d = dauer()
        warm, _ = dauer(von="2026-01-01")
        eins, _ = dauer(depot="zweit")
        print(f"\nalle {alle:.2f} s, aus dem Speicher {warm * 1000:.0f} ms, ein Depot {eins:.2f} s, {len(d['tage'])} Tage, "
              f"{len(json.dumps(d)) / 1000:.0f} kB")
    assert warm < alle / 10


def test_sehr_grosser_bestand_rechnet_nur_mit_platz(a, monkeypatch):
    """Wie /api/depot; aus dem Zwischenspeicher braucht dieselbe Frage keinen Platz mehr."""
    belegt, genommen, echt, platz = [], [], rueckgang.reihe, plaetze.platz
    monkeypatch.setattr(routen_depot, "GROSSER_BESTAND", 0)
    monkeypatch.setattr(rueckgang, "reihe", lambda *w: (belegt.append(plaetze._belegt.total()), echt(*w))[1])
    monkeypatch.setattr(plaetze, "platz", lambda *w, **kw: (genommen.append(1), platz(*w, **kw))[1])
    assert _holen(a) == _holen(a) and belegt == [1] and genommen == [1] and not plaetze._belegt


# --- Last: ein Konto hält die anderen nicht auf ---
def _depots(env, n):
    c = db.oeffnen(ms.datenbank(env))
    db.schreibe(c, lambda c: c.executemany("INSERT INTO depot(id, name) VALUES (?,?)", [(f"d{i:02d}", f"Depot {i}") for i in range(n)]))
    c.close()


def test_gemerkte_depotwahlen_sind_begrenzt(app, env, a):
    n = routen_depot.RUECKGANG_MERKEN + 5
    _depots(env, n)
    erste = _holen(a)
    for i in range(n):
        assert _holen(a, depot=f"d{i:02d}")["tage"] == []
    assert len(app.state.rueckgang["muster"][1]) == routen_depot.RUECKGANG_MERKEN
    assert _holen(a) == erste                                              # verdrängt: noch einmal gerechnet, gleich


def test_ein_konto_belegt_wenige_plaetze_und_haelt_andere_nicht_auf(app, env, a, b, monkeypatch):
    _depots(env, 8)
    _holen(b)                                                              # das andere Konto hat schon gerechnet
    los, gerechnet, echt = threading.Event(), [], rueckgang.reihe

    def langsam(con, depots, heute):
        gerechnet.append(depots)
        assert los.wait(60)
        return echt(con, depots, heute)
    monkeypatch.setattr(rueckgang, "reihe", langsam)
    grenze = routen_depot.RUECKGANG_JE_KONTO
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        try:
            laufend = [pool.submit(a.get, f"/api/rueckgang?depot=d{i:02d}") for i in range(grenze)]
            ende = time.monotonic() + 60
            while sum(routen_depot._rechnen.values()) < grenze or not gerechnet:
                assert time.monotonic() < ende
                time.sleep(0.01)
            zu_viel = a.get("/api/rueckgang?depot=d07")
            assert zu_viel.status_code == 429 and zu_viel.headers["retry-after"] == "2" and zu_viel.json()["fehler"]["code"] == "bremse"
            assert b.get("/api/rueckgang").status_code == 200              # aus dem Speicher, ohne auf die Rechnung nebenan zu warten
            assert len(gerechnet) == 1                                     # je Konto eine; die übrigen stehen nicht an der gemeinsamen Sperre an
        finally:
            los.set()
        assert [f.result().status_code for f in laufend] == [200] * grenze
    assert not routen_depot._rechnen
    assert a.get("/api/rueckgang?depot=d07").status_code == 200


def test_alle_konten_zusammen_belegen_nur_einen_teil_der_threads(monkeypatch):
    """Jede wartende Rechnung hält einen der Threads, aus denen auch der bedient wird, auf den sie wartet."""
    monkeypatch.setattr(routen_depot, "_rechnen", type(routen_depot._rechnen)())
    offen = contextlib.ExitStack()
    with offen:
        for i in range(routen_depot.RUECKGANG_GESAMT):
            offen.enter_context(routen_depot._dran(i // routen_depot.RUECKGANG_JE_KONTO))
        with pytest.raises(routen_depot.Beschaeftigt), routen_depot._dran("neu"):
            pass
    with routen_depot._dran("neu"):
        assert routen_depot.RUECKGANG_GESAMT < 40 / 2


def test_fehler_beim_rechnen_gibt_den_platz_frei(app, env, monkeypatch):
    monkeypatch.setattr(rueckgang, "reihe", lambda *x: 1 / 0)
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env), raise_server_exceptions=False) as c:
        for _ in range(routen_depot.RUECKGANG_JE_KONTO + 1):
            assert c.get("/api/rueckgang").status_code == 500
    assert not routen_depot._rechnen


@pytest.mark.parametrize("frage", ["depot=%27%20OR%201=1--", "depot=%25", "depot=", "depot=eigen%00", "depot=" + "x" * 5000, "von=2026-01-01%27", "von=" + quote("٢٠٢٦") + "-01-01",
                                   "von=0000-01-01", "bis=2026-1-1", "von=2026-01-01T00:00", "bis=2026-01-01%0A"])
def test_fremder_text_ist_ein_fehler_der_angabe(a, frage):
    assert a.get("/api/rueckgang?" + frage).status_code == 422


def test_kein_zugang_mit_schluessel_und_nur_lesend(app, a):
    """Ein Zugangsschlüssel für KI-Programme gilt nur unter /mcp; die Antwort nennt keinen Betrag, darum ist bei verborgenen Beträgen nichts zu schwärzen."""
    with TestClient(app, base_url=BASIS) as ohne:
        assert ohne.get("/api/rueckgang", headers={"Authorization": "Bearer lw_erfunden"}).status_code == 401
        assert ohne.get("/api/rueckgang?depot=eigen", headers={"If-None-Match": "*"}).status_code == 401
    assert a.post("/api/rueckgang").status_code == 405
    assert a.get("/api/rueckgang", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403

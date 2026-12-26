"""EUR-Reihen aus dem Rohspeicher: kurs_eur für ableiten und die Arrays für GET /api/depot."""
import datetime as dt
import gc
import random
import time

import pytest

from lotwise.ausgabe import depot_json
from lotwise.kurse import reihen
from tests.muster import depot as muster
from tests.muster.depot import leere_db, papier, roh


@pytest.fixture(scope="module")
def mcon():
    return muster.bauen()


def kurs(con, pid, datum, k, quelle="yahoo", status="ok", waehrung="EUR"):
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?,?,?,?,?)",
                (pid, datum, quelle, k, waehrung, status))


def fx(con, w, datum, k):
    con.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES (?,?,?, 'ezb')", (w, datum, k))


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "t.sqlite")
    papier(c, "ZZ00AAAA0001", pid=1, kursquelle="yahoo", symbol="AAAA.DE")
    return c


def test_gleich_der_referenz_im_musterdepot(mcon):
    ref, neu = muster.kurs_eur(mcon), reihen.kurs_eur(mcon)
    pids = [r[0] for r in mcon.execute("SELECT id FROM papier WHERE kursquelle = 'yahoo' AND ist_index = 0")]
    tage = reihen.tage("2015-12-01", muster.STAND)
    for pid in pids:
        for t in tage[::7]:
            a, b = ref(pid, t), neu(pid, t)
            assert (a is None) == (b is None), (pid, t)
            if a is not None:
                assert b == pytest.approx(a, rel=1e-12), (pid, t)


def test_split_aus_buchungen_auf_heutige_stueckelung(con):
    kurs(con, 1, "2026-01-05", 100.0)
    kurs(con, 1, "2026-03-02", 52.0)
    roh(con, "split", "2026-02-02", verh_z=2, verh_n=1)
    k = reihen.kurs_eur(con)
    assert k(1, "2026-01-05") == 50.0 and k(1, "2026-03-02") == 52.0
    assert k(1, "2026-01-04") is None and k(1, "2026-02-10") == 50.0   # vor dem ersten Kurs nichts; danach fortgeschrieben


def test_nur_verwendbare_status(con):
    kurs(con, 1, "2026-01-05", 100.0)
    for t, s in (("2026-01-06", "ausreisser"), ("2026-01-07", "gesperrt"), ("2026-01-08", "verdacht")):
        kurs(con, 1, t, 999.0, status=s)
    kurs(con, 1, "2026-01-09", 101.0, status="vorlaeufig")
    kurs(con, 1, "2026-01-12", 102.0, status="korrigiert")
    k = reihen.kurs_eur(con)
    assert [k(1, t) for t in ("2026-01-06", "2026-01-07", "2026-01-08", "2026-01-09", "2026-01-12")] == [100, 100, 100, 101, 102]


def test_handkurs_vor_yahoo(con):
    kurs(con, 1, "2026-01-05", 100.0)
    kurs(con, 1, "2026-01-05", 90.0, quelle="hand")
    assert reihen.kurs_eur(con)(1, "2026-01-05") == 90.0


def test_fremdwaehrung_gbp_pence_und_fehlender_devisenkurs(con):
    papier(con, "ZZ00GBPX0002", pid=2, waehrung="GBp", kursquelle="yahoo", symbol="GBPX.L")
    kurs(con, 2, "2026-01-05", 500.0, waehrung="GBp")
    kurs(con, 2, "2026-01-07", 510.0, waehrung="GBp")
    fx(con, "GBP", "2026-01-06", 1.2)
    k = reihen.kurs_eur(con)
    assert k(2, "2026-01-05") is None            # kein Devisenkurs bis dahin
    assert k(2, "2026-01-07") == pytest.approx(6.12)


def test_prozent_anleihe_je_euro_nennwert(con):
    papier(con, "ZZ00ANLE0003", pid=3, kursquelle="yahoo", symbol="ANLE.DE")
    roh(con, "kauf", "2026-01-02", papier_id=3, stueck_e6=1000 * 10**6, netto_ct=99000, einheit="prozent")
    kurs(con, 3, "2026-01-05", 99.5)
    assert reihen.kurs_eur(con)(3, "2026-01-05") == pytest.approx(0.995)


def test_bankpapier_linear_zwischen_stuetzstellen(con):
    papier(con, "ZZ00BANK0004", pid=4, kursquelle="bank")
    roh(con, "kauf", "2026-01-05", papier_id=4, stueck_e6=10 * 10**6, netto_ct=1000, kurs=1.0, kurs_waehrung="EUR")
    con.execute("INSERT INTO dokument(id, sha256, dateiname, pfad, quelle) VALUES (1, ?, 'b.pdf', 'b', 'upload')", ("a" * 64,))
    con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, stueck_e6, kurs, kurs_waehrung)
                   VALUES ('eigen', '2026-01-15', 1, 1, 4, 'ZZ00BANK0004', 10000000, 2.0, 'EUR')""")
    kurs(con, 4, "2026-01-25", 1.5, quelle="hand")
    k = reihen.kurs_eur(con)
    assert k(4, "2026-01-04") is None
    assert k(4, "2026-01-10") == pytest.approx(1.5)
    assert k(4, "2026-01-20") == pytest.approx(1.75)
    assert k(4, "2026-03-01") == 1.5


def test_alle_form_und_kursstand(mcon):
    tage = reihen.tage("2015-10-01", muster.STAND)
    a = reihen.alle(mcon, tage)
    assert set(a) == {"kurse", "index", "splits", "kursstand"}
    assert all(len(v) == len(tage) for v in a["kurse"].values())
    assert "ZZ00INDX0099" not in a["kurse"] and list(a["index"]) == ["Muster-Weltindex"]
    assert a["splits"]["ZZ00POLA0004"] == [{"datum": "2022-06-21", "z": 4, "n": 1}]
    assert a["kursstand"]["ZZ00WELT0001"] == {"datum": "2026-12-15", "quelle": "yahoo"}
    assert a["kursstand"]["ZZ00MUST0010"]["quelle"] == "bank"
    k = reihen.kurs_eur(mcon)
    i = tage.index("2020-06-01")
    assert a["kurse"]["ZZ00ALPG0003"][i] == k(3, "2020-06-01")


def test_veraltet_je_papier_gegen_heute(con):
    """Jedes Papier für sich, auch mit Kursen von Hand; ein frischer Kurs eines anderen Papiers ändert daran nichts."""
    papier(con, "ZZ00BBBB0002", pid=2, kursquelle="yahoo", symbol="BBBB.DE")
    papier(con, "ZZ00CCCC0003", pid=3)
    papier(con, "ZZ00DDDD0004", pid=4)
    kurs(con, 1, "2026-01-05", 10.0)
    kurs(con, 2, "2026-01-12", 10.0)
    kurs(con, 3, "2026-01-05", 10.0, quelle="hand")
    kurs(con, 4, "2026-01-12", 10.0, quelle="hand")
    alt = lambda heute: [i[4:8] for i, s in depot_json.daten(con, "t", heute)["kursstand"].items() if s["veraltet"]]
    assert alt("2026-01-12") == ["AAAA", "CCCC"]
    assert alt("2026-01-17") == ["AAAA", "CCCC"]                       # genau fünf Tage alt: noch gut
    assert alt("2026-01-18") == ["AAAA", "BBBB", "CCCC", "DDDD"]       # fällt die Quelle für alle aus, fällt es auf


def test_musterdepot_altert_nicht():
    """Seine Kurse enden an einem festen Tag; er gilt dort als heute."""
    con = muster.bauen()
    con.execute("INSERT INTO einstellung VALUES ('muster', 'true')")
    assert not [i for i, s in depot_json.daten(con, "t", "2030-01-01")["kursstand"].items() if s["quelle"] == "yahoo" and s["veraltet"]]


def _bank(con, pid, stichtag, k, zeile=1):
    con.execute("INSERT OR IGNORE INTO dokument(id, sha256, dateiname, pfad, quelle) VALUES (1, ?, 'b.pdf', 'b', 'upload')", ("a" * 64,))
    con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, stueck_e6, kurs, kurs_waehrung)
                   VALUES ('eigen', ?, 1, ?, ?, 'x', 10000000, ?, 'EUR')""", (stichtag, zeile, pid, k))


def _ohne_yahoo(con):
    """Papier 1 (Yahoo, Symbol) ohne nutzbaren Yahoo-Kurs: Beleg am 05.01. (1,00), Bank am 15.01. (2,00), Hand am 25.01. (1,50)."""
    roh(con, "kauf", "2026-01-05", stueck_e6=10 * 10**6, netto_ct=1000, kurs=1.0, kurs_waehrung="EUR")
    _bank(con, 1, "2026-01-15", 2.0)
    kurs(con, 1, "2026-01-25", 1.5, quelle="hand")
    kurs(con, 1, "2026-01-12", 999.0, status="gesperrt")    # gesperrt zählt nicht als Yahoo-Kurs


def test_yahoo_papier_ohne_yahoo_kurse_wie_ein_bankpapier(con):
    _ohne_yahoo(con)
    tage = reihen.tage("2026-01-01", "2026-01-30")
    a = reihen.alle(con, tage)
    r = dict(zip(tage, a["kurse"]["ZZ00AAAA0001"]))
    assert r["2026-01-02"] is None and r["2026-01-05"] == 1.0
    assert r["2026-01-09"] == pytest.approx(1.4) and r["2026-01-20"] == pytest.approx(1.75)   # linear zwischen den Punkten
    assert r["2026-01-30"] == 1.5                                                           # Hand vorrangig, danach fortgeschrieben
    assert a["kursstand"]["ZZ00AAAA0001"] == {"datum": "2026-01-25", "quelle": "hand"}


def test_rueckfall_nur_fuer_die_anzeige_nicht_fuer_einstand_und_abgleich(con):
    _ohne_yahoo(con)
    assert reihen.kurs_eur(con)(1, "2026-01-20") is None   # Marktwert-Einstand und Kursabweichung bleiben bei der eigenen Quelle


def test_mit_yahoo_kursen_wieder_der_yahoo_weg_ohne_vermischung(con):
    _ohne_yahoo(con)
    kurs(con, 1, "2026-01-19", 3.0)
    tage = reihen.tage("2026-01-01", "2026-01-30")
    a = reihen.alle(con, tage)
    r = dict(zip(tage, a["kurse"]["ZZ00AAAA0001"]))
    assert r["2026-01-16"] is None and r["2026-01-19"] == 3.0 and r["2026-01-22"] == 3.0   # Bank und Beleg zählen nicht, nicht linear
    assert r["2026-01-26"] == 1.5                                                           # Handkurs bleibt vorrangig
    assert a["kursstand"]["ZZ00AAAA0001"]["quelle"] == "hand"
    assert reihen.kurs_eur(con)(1, "2026-01-22") == 3.0


def test_yahoo_papier_ohne_jede_stuetzstelle_ohne_reihe(con):
    kurs(con, 1, "2026-01-12", 999.0, status="gesperrt")
    a = reihen.alle(con, reihen.tage("2026-01-01", "2026-01-30"))
    assert "ZZ00AAAA0001" not in a["kurse"] and "ZZ00AAAA0001" not in a["kursstand"]


def test_kurse_aus_bank_und_beleg_veralten_nach_gut_einem_monat(con):
    _bank(con, 1, "2026-01-05", 2.0)                       # Papier 1: nur ein Bankkurs; Auszüge kommen höchstens monatlich
    alt = lambda heute: depot_json.daten(con, "t", heute)["kursstand"]["ZZ00AAAA0001"]
    assert alt("2026-02-09") == {"datum": "2026-01-05", "quelle": "bank", "veraltet": False}
    assert alt("2026-02-10")["veraltet"] is True


def test_tage_nur_werktage():
    t = reihen.tage("2026-12-11", "2026-12-15")
    assert t == ["2026-12-11", "2026-12-14", "2026-12-15"]


@pytest.mark.messung
def test_schnell_genug_fuer_70_papiere_ueber_11_jahre(tmp_path):
    c = leere_db(tmp_path / "gross.sqlite")
    tage = reihen.tage("2015-10-01", "2026-12-15")
    zufall = random.Random(1)
    c.execute("BEGIN")
    for pid in range(1, 71):
        papier(c, f"ZZ00P{pid:03d}0000", pid=pid, waehrung=("EUR", "USD", "CHF")[pid % 3], kursquelle="yahoo", symbol=f"P{pid}")
        c.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?, 'yahoo', ?, ?, 'ok')",
                      [(pid, t, 10 + zufall.random(), ("EUR", "USD", "CHF")[pid % 3]) for t in tage])
    for w in ("USD", "CHF"):
        c.executemany("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES (?,?,0.9,'ezb')", [(w, t) for t in tage])
    roh(c, "split", "2020-01-02", papier_id=5, verh_z=2, verh_n=1)
    c.execute("COMMIT")
    gc.collect()
    gc.freeze()   # Reste früherer Tests nicht mitmessen (sonst durchsucht jede Speicherbereinigung sie mit)
    try:
        dauer, roh_lesen = 99.0, 99.0
        for _ in range(3):   # bester von drei Läufen, Rechenzeit dieses Prozesses
            t0 = time.process_time()
            a = reihen.alle(c, tage)
            dauer = min(dauer, time.process_time() - t0)
            t0 = time.process_time()
            cur = c.cursor()
            cur.row_factory = None
            cur.execute("SELECT datum, quelle, kurs, waehrung FROM kurs ORDER BY papier_id, datum").fetchall()
            roh_lesen = min(roh_lesen, time.process_time() - t0)
    finally:
        gc.unfreeze()
    # Ziel unter 1 s (ruhiger Rechner: etwa 0,5 s). Weil fremde Last die Messung verschiebt, geprüft als Vielfaches des bloßen
    # Lesens derselben Zeilen (unvermeidbar, heute etwa die Hälfte) und mit fester Obergrenze.
    assert dauer < max(1.0, 3 * roh_lesen) and dauer < 2.5, (dauer, roh_lesen)
    assert len(a["kurse"]) == 70

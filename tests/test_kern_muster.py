"""Musterdepot: deterministisch, vollständig (alle Sonderfälle), stimmig gegen Referenzrechnung, Reihenfolge egal, schnell genug."""
import json
import random
import time

import pytest

from lotwise.kern.ableitung import FOLGEN, ableiten, bestand
from tests import referenz
from tests.muster import depot as muster
from tests.muster.depot import kein_kurs, leere_db

ZEIT_SPALTEN = ("erstellt", "eingang")


@pytest.fixture(scope="module")
def con():
    return muster.bauen()


def dump(c):
    aus = {}
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        zeilen = [{k: v for k, v in dict(r).items() if k not in ZEIT_SPALTEN} for r in c.execute(f"SELECT * FROM {t}")]
        for z in zeilen:
            if z.get("schluessel") == "selbstkontrolle":   # Stand der Selbstkontrolle: nur ihre Uhrzeiten zählen nicht mit
                z["wert"] = {k: v for k, v in json.loads(z["wert"]).items() if k not in ("zeit", "voll")}
        aus[t] = sorted(map(repr, zeilen))
    return aus


def test_deterministisch(con):
    assert dump(muster.bauen()) == dump(con)


def test_enthaelt_alle_sonderfaelle(con):
    zahl = lambda sql: con.execute(sql).fetchone()[0]
    assert zahl("SELECT count(*) FROM papier") == 12 and zahl("SELECT count(*) FROM papier WHERE isin NOT GLOB 'ZZ*'") == 0
    assert zahl("SELECT count(*) FROM buchung WHERE art='kauf'") == 25
    for art in ("verkauf", "split", "wahldividende", "abspaltung", "bezug", "bezugsrecht", "knockout", "einlieferung",
                "dividende", "ausschuettung", "kupon", "vorabpauschale", "thesaurierung", "gebuehr", "steuer"):
        assert zahl(f"SELECT count(*) FROM buchung WHERE art='{art}'"), art
    assert zahl("SELECT count(*) FROM buchung WHERE waehrung_fw IS NOT NULL") >= 3
    assert zahl("SELECT count(*) FROM buchung WHERE einheit='prozent'") == 2
    assert zahl("SELECT count(*) FROM buchung WHERE storno_von IS NOT NULL") == 1
    assert zahl("SELECT count(*) FROM buchung WHERE gehoert_zu IS NOT NULL") == 1
    assert zahl("SELECT count(*) FROM buchung WHERE einstand_quelle='marktwert' AND netto_ct IS NULL") == 1
    assert zahl("SELECT count(DISTINCT substr(datum,1,4)) FROM buchung WHERE art IN ('dividende','ausschuettung','kupon')") >= 9
    assert zahl("SELECT count(*) FROM buchung WHERE quelle='hand'") == 3
    assert zahl("SELECT count(*) FROM buchung WHERE quelle='altbestand' AND beleg_erwartet=0") == 3
    assert zahl("SELECT count(*) FROM kurs") > 5000 and zahl("SELECT count(*) FROM devisenkurs") > 1000


def test_ableitung_stimmig(con):
    e = ableiten(con, muster.kurs_eur(con))
    assert e.ueberverkauf == {}
    assert sorted(h["art"] for h in e.hinweise) == ["einstand_offen", "ohne_ex_tag"]
    for (pid, isin) in con.execute("SELECT id, isin FROM papier WHERE ist_index = 0"):
        rest = round(sum(t["rest"] for t in e.tranchen if t["isin"] == isin) * 10**6)
        assert bestand(con, "eigen", pid, "2099-12-31") == rest, isin
    polar = [t for t in e.tranchen if t["isin"] == "ZZ00POLA0004"]
    assert [t["rest"] for t in polar] == [0, 20, 10]             # Verkauf 10:05 lässt den Kauf um 15:30 in Ruhe
    assert polar[0]["faktor"] == 4 and polar[0]["stueck_orig"] == 10


def test_referenzrechnung_seit_kauf(con):
    e = ableiten(con, muster.kurs_eur(con))
    k = muster.kurs_eur(con)
    kurs = {isin: k(pid, muster.STAND) for pid, isin in con.execute("SELECT id, isin FROM papier")}
    gesamt = referenz.rechne(e.tranchen, kurs, muster.STAND)
    assert gesamt["einsatz"] > 40000 and gesamt["pa"] is not None and -0.5 < gesamt["pa"] < 0.5
    offen = [t for t in e.tranchen if t["einstand_offen"]]
    assert len(offen) == 1 and offen[0]["isin"] == "ZZ00LIND0009"
    ohne = [t for t in e.tranchen if not t["einstand_offen"]]
    assert referenz.rechne(ohne, kurs, muster.STAND) == gesamt   # Tranche ohne Einstand zählt nicht mit
    knock = referenz.rechne([t for t in e.tranchen if t["isin"] == "ZZ00MUST0010"], kurs, muster.STAND)
    assert knock["gewinn"] == pytest.approx(-1666.8) and knock["rendite"] < -99


def test_musterdepot_alle_folgen(con):
    je = {f: ableiten(con, kein_kurs, f) for f in FOLGEN}
    for (isin,) in con.execute("SELECT isin FROM papier"):
        s = {f: referenz.summe_ct([t for t in e.tranchen if t["isin"] == isin]) for f, e in je.items()}
        assert len(set(s.values())) == 1, (isin, s)


def test_einfuegereihenfolge_egal(con):
    """Dieselben Buchungen in zufälliger Reihenfolge ergeben dasselbe Ergebnis."""
    soll = repr(ableiten(con, kein_kurs))
    zeilen = [dict(r) for r in con.execute("SELECT * FROM buchung")]
    for n in range(28):
        c = leere_db(":memory:")
        c.execute("PRAGMA foreign_keys=OFF")   # Verweise (storno_von, gehoert_zu, Schlüssel) dürfen vorauseilen
        for t in ("papier", "papier_kennung", "dokument", "extrakt", "beleg_schluessel"):
            for r in con.execute(f"SELECT * FROM {t}"):
                d = dict(r)
                c.execute(f"INSERT INTO {t}({','.join(d)}) VALUES ({','.join('?' * len(d))})", list(d.values()))
        random.Random(n).shuffle(zeilen)
        verweise = ("storno_von", "gehoert_zu", "ersetzt_durch")   # Trigger verlangen das Ziel; Verweise erst danach
        for d in zeilen:
            d0 = {k: v for k, v in d.items() if k not in verweise}
            c.execute(f"INSERT INTO buchung({','.join(d0)}) VALUES ({','.join('?' * len(d0))})", list(d0.values()))
        for d in zeilen:
            c.execute(f"UPDATE buchung SET {','.join(f'{v} = ?' for v in verweise)} WHERE id = ?", [d[v] for v in verweise] + [d["id"]])
        for r in con.execute("SELECT * FROM beleg_bezug"):
            d = dict(r)
            c.execute(f"INSERT INTO beleg_bezug({','.join(d)}) VALUES ({','.join('?' * len(d))})", list(d.values()))
        assert repr(ableiten(c, kein_kurs)) == soll


@pytest.mark.messung
def test_neubau_unter_einer_sekunde(con):
    """Neubau unter 1 s: rund 3.700 Buchungen, 28 Depots je wie das Musterdepot."""
    c = leere_db(":memory:")
    for t in ("papier", "papier_kennung"):
        for r in con.execute(f"SELECT * FROM {t}"):
            d = dict(r)
            c.execute(f"INSERT INTO {t}({','.join(d)}) VALUES ({','.join('?' * len(d))})", list(d.values()))
    c.execute("PRAGMA foreign_keys=OFF")
    zeilen = [dict(r) for r in con.execute("SELECT * FROM buchung ORDER BY id")]
    n = len(zeilen)
    for k in range(28):
        c.execute("INSERT INTO depot(id, name) VALUES (?, ?)", (f"d{k}", f"Depot {k}"))
        for d in zeilen:
            d = {**d, "id": d["id"] + k * n, "depot_id": f"d{k}",
                 **{f: d[f] + k * n for f in ("storno_von", "gehoert_zu", "ersetzt_durch") if d[f] is not None}}
            c.execute(f"INSERT INTO buchung({','.join(d)}) VALUES ({','.join('?' * len(d))})", list(d.values()))
    t0 = time.perf_counter()
    e = ableiten(c, kein_kurs)
    assert time.perf_counter() - t0 < 1.0 and len(e.tranchen) == 28 * 30

"""Verknüpfen und Lösen: Lösen stellt den Zustand exakt wieder her."""
import json

import pytest

from lotwise import db
from lotwise.kern import buchen
from lotwise.kern.ableitung import ableiten
from lotwise.kern.verknuepfen import loesen, verknuepfen
from tests.muster.depot import dokument, kein_kurs, leere_db, papier

MIO = 10**6
BSP = "ZZ00BSPL0001"


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "v.sqlite")
    papier(c, BSP, "Beispiel AG", pid=1)
    return c


def hand(con, art="kauf", datum="2026-03-02", stueck=10, netto=1000.0, **f):
    return buchen.anlegen(con, {"art": art, "isin": BSP, "datum": datum, "stueck": stueck, "netto": netto, **f})


def zeilen(con):
    return [{k: v for k, v in dict(r).items() if k != "erstellt"} for r in con.execute("SELECT * FROM buchung ORDER BY id")]


def zustand(con):
    return zeilen(con), ableiten(con, kein_kurs), con.execute("SELECT count(*) FROM beleg_bezug").fetchone()[0]


BELEG = {"datum": "2026-03-03", "zeit": "09:01:00", "stueck": 10, "brutto": 990.0, "gebuehren": 10.5, "netto": 1000.5,
         "kurs": 99.0, "kurs_waehrung": "EUR"}


def test_handkauf_teilverkauf_verknuepfen_loesen_identisch(con):
    h = hand(con)
    v = hand(con, "verkauf", "2026-04-01", 4, 520.0)
    buchen.korrigieren(con, h, {"notiz": "Sparplan"}, "eigene Angabe")
    vorher = zustand(con)
    dokument(con, 1, schluessel=["abr:X1"])
    erg = verknuepfen(con, h, 1, BELEG)
    assert {(a["feld"], a["alt"], a["neu"]) for a in erg["aenderungen"]} >= {("netto", 1000.0, 1000.5), ("datum", "2026-03-02", "2026-03-03")}
    t = ableiten(con, kein_kurs).tranchen[0]
    assert (t["id"], t["einstand"], t["rest"], t["beleg"], t["herkunft"], t["notiz"]) == (h, 1000.5, 6, "dok/1", "kauf", "Sparplan")
    assert t["abgaenge"][0]["buchung_id"] == v
    assert con.execute("SELECT buchung_id FROM beleg_schluessel").fetchone()[0] == h
    assert con.execute("SELECT zustand FROM dokument WHERE id=1").fetchone()[0] == "gebucht"
    ds = db.datenstand(con)
    loesen(con, h, 1, "anderer Vorgang")
    assert zustand(con) == vorher and db.datenstand(con) == ds + 1
    pp = con.execute("SELECT art, unterart, dokument_id, status FROM pruefpunkt").fetchall()
    assert [tuple(r) for r in pp] == [("doppelt_verdacht", "geloest", 1, "offen")]
    assert con.execute("SELECT zustand FROM dokument WHERE id=1").fetchone()[0] == "pruefung"
    assert con.execute("SELECT buchung_id FROM beleg_schluessel").fetchone()[0] is None
    verknuepfen(con, h, 1, BELEG)  # zweimal hin und her geht
    loesen(con, h, 1, "anderer Vorgang")
    assert zustand(con) == vorher


def test_loesen_nach_spaeterer_korrektur_am_belegfeld_ist_konflikt(con):
    h = hand(con)
    dokument(con, 1)
    verknuepfen(con, h, 1, BELEG)
    buchen.korrigieren(con, h, {"netto": 1000.0}, "eigene Angabe")
    vorher = zustand(con)
    with pytest.raises(buchen.Konflikt) as f:
        loesen(con, h, 1, "x")
    assert f.value.grund == "spaetere_korrektur" and zustand(con) == vorher


def test_abgeloeste_korrekturen(con):
    h = hand(con)
    (k,) = buchen.korrigieren(con, h, {"netto": 1001.0}, "eigene Angabe")
    dokument(con, 1)
    erg = verknuepfen(con, h, 1, BELEG)
    assert erg["abgeloeste_korrekturen"] == [k]
    with pytest.raises(buchen.Konflikt):
        buchen.ruecknehmen(con, k, "x")


def test_zu_1_aelteste_behaelt_id(con):
    a = hand(con, stueck=6, netto=600.0, datum="2026-05-04")
    b = hand(con, stueck=4, netto=400.0, datum="2026-05-04")
    hand(con, "verkauf", "2026-06-01", 8, 900.0)
    vorher = zustand(con)
    dokument(con, 2)
    verknuepfen(con, a, 2, {"stueck": 10, "netto": 1002.0, "brutto": 998.0, "gebuehren": 4.0, "datum": "2026-05-04"}, weitere_hand=[b])
    e = ableiten(con, kein_kurs)
    assert [t["id"] for t in e.tranchen] == [a] and e.tranchen[0]["rest"] == 2 and e.ueberverkauf == {}
    assert tuple(con.execute("SELECT aktiv, ersetzt_durch FROM buchung WHERE id=?", (b,)).fetchone()) == (0, a)
    loesen(con, a, 2, "x")
    assert zustand(con) == vorher


def test_teilbelege_bleiben_eine_buchung(con):
    h = hand(con)
    vorher = zustand(con)
    dokument(con, 3)
    dokument(con, 4)
    verknuepfen(con, h, 3, {"stueck": 4, "brutto": 398.0, "gebuehren": 4.0, "netto": 402.0, "datum": "2026-03-03", "zeit": "10:00:00"}, rolle="teil")
    assert zeilen(con) == vorher[0]   # Werte erst, wenn die Stückzahl erreicht ist
    verknuepfen(con, h, 4, {"stueck": 6, "brutto": 597.0, "gebuehren": 5.9, "netto": 602.9, "datum": "2026-03-02", "zeit": "15:00:00"}, rolle="teil")
    r = dict(con.execute("SELECT * FROM buchung WHERE id=?", (h,)).fetchone())
    assert (r["stueck_e6"], r["brutto_ct"], r["gebuehren_ct"], r["netto_ct"], r["datum"], r["zeit"], r["kurs"]) == (
        10 * MIO, 99500, 990, 100490, "2026-03-02", "15:00:00", 99.5)
    assert [x[0] for x in con.execute("SELECT rolle FROM beleg_bezug WHERE buchung_id=?", (h,))] == ["teil", "teil"]
    loesen(con, h, 4, "falscher Teil")
    assert zeilen(con) == vorher[0]
    assert [x[0] for x in con.execute("SELECT dokument_id FROM beleg_bezug")] == [3]   # anderer Teil bleibt
    loesen(con, h, 3, "x")
    assert zustand(con) == vorher


def test_verknuepfen_mit_ueberverkauf_wird_zurueckgerollt(con):
    h = hand(con)
    hand(con, "verkauf", "2026-03-05", 10, 1010.0)
    dokument(con, 5)
    vorher = zustand(con)
    with pytest.raises(buchen.Konflikt) as f:
        verknuepfen(con, h, 5, {**BELEG, "datum": "2026-03-09"})
    assert f.value.grund == "ueberverkauf" and zustand(con) == vorher


def test_v1_nur_handeingaben_ohne_beleg(con):
    i = buchen.anlegen(con, {"art": "kauf", "isin": BSP, "datum": "2026-03-02", "stueck": 10, "netto": 1000.0, "quelle": "import"})
    h = hand(con)
    dokument(con, 1)
    dokument(con, 2)
    with pytest.raises(buchen.Konflikt):
        verknuepfen(con, i, 1, BELEG)
    verknuepfen(con, h, 1, BELEG)
    with pytest.raises(buchen.Konflikt):
        verknuepfen(con, h, 2, BELEG)
    with pytest.raises(buchen.NichtGefunden):
        verknuepfen(con, 999, 2, BELEG)


def test_art_und_herkunft_vom_beleg(con):
    h = hand(con, "einlieferung", einstand_quelle="eigen")
    vorher = zustand(con)
    dokument(con, 1)
    verknuepfen(con, h, 1, {**BELEG, "art": "kauf", "einstand_quelle": "abrechnung"})
    r = con.execute("SELECT art, herkunft, einstand_quelle FROM buchung WHERE id=?", (h,)).fetchone()
    assert tuple(r) == ("kauf", "kauf", "abrechnung") and ableiten(con, kein_kurs).tranchen[0]["herkunft"] == "kauf"
    loesen(con, h, 1, "x")
    assert zustand(con) == vorher


def test_bestaetigung_aendert_keine_werte(con):
    i = buchen.anlegen(con, {"art": "kauf", "isin": BSP, "datum": "2026-03-02", "stueck": 10, "netto": 1000.0, "quelle": "import"})
    vorher = zeilen(con)
    dokument(con, 9)
    verknuepfen(con, i, 9, {}, rolle="bestaetigung")
    assert zeilen(con) == vorher and ableiten(con, kein_kurs).tranchen[0]["ohne_beleg"]
    loesen(con, i, 9, "x")
    assert con.execute("SELECT count(*) FROM beleg_bezug").fetchone()[0] == 0


def test_verlauf_haelt_handwerte_fest(con):
    h = hand(con)
    dokument(con, 1)
    verknuepfen(con, h, 1, BELEG, grund="Nutzer: derselbe Kauf")
    k = con.execute("SELECT wert_alt, wert_neu, grund FROM korrektur WHERE feld='beleg_verknuepft'").fetchone()
    assert json.loads(k[0])["netto_ct"] == 100000 and json.loads(k[1])["dokumente"] == [1] and k[2] == "Nutzer: derselbe Kauf"

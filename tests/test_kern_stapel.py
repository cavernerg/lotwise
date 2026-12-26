"""Import von Dateien vorbereitet: Stapel anlegen (alles oder nichts), zurücknehmen mit Hindernissen,
quelle='datei' gilt für Kandidaten und Verknüpfen wie eine Handeingabe."""
import pytest

from lotwise import db
from lotwise.kern import buchen, kandidaten
from lotwise.kern.ableitung import ableiten
from lotwise.kern.verknuepfen import verknuepfen
from tests.muster.depot import dokument, kein_kurs, leere_db, papier

BSP = "ZZ00BSPL0001"
SHA = "c" * 64
ZEILEN = [{"art": "verkauf", "isin": BSP, "datum": "2024-05-02", "stueck": 4, "netto": 450.0},   # vor dem Kauf in der Liste
          {"art": "kauf", "isin": BSP, "datum": "2024-01-10", "stueck": 10, "netto": 1000.0},
          {"art": "dividende", "isin": BSP, "datum": "2024-04-20", "netto": 12.5}]


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "s.sqlite")
    papier(c, BSP, pid=1)
    return c


def zahl(con, sql):
    return con.execute(sql).fetchone()[0]


def test_stapel_anlegen_ueberverkauf_erst_am_ende(con):
    sid = buchen.anlegen_stapel(con, "pp-depot", SHA, ZEILEN)
    assert zahl(con, f"SELECT count(*) FROM buchung WHERE stapel_id={sid} AND quelle='datei'") == 3
    assert db.datenstand(con) == 1
    assert ableiten(con, kein_kurs).tranchen[0]["rest"] == 6
    assert buchen.als_api(con, 2)["stapel_id"] == sid


def test_dieselbe_datei_zweimal_aendert_nichts(con):
    sid = buchen.anlegen_stapel(con, "pp-depot", SHA, ZEILEN)
    assert buchen.anlegen_stapel(con, "pp-depot", SHA, ZEILEN) == sid
    assert zahl(con, "SELECT count(*) FROM buchung") == 3 and db.datenstand(con) == 1


def test_alles_oder_nichts(con):
    with pytest.raises(buchen.Regelverstoss) as f:
        buchen.anlegen_stapel(con, "pp-depot", SHA, ZEILEN + [{"art": "kauf", "isin": BSP, "datum": "2024-01-10", "netto": 1.0}])
    assert f.value.daten["zeile"] == 4 and "stueck" in f.value.felder
    assert zahl(con, "SELECT count(*) FROM buchung") == 0 and zahl(con, "SELECT count(*) FROM stapel") == 0
    with pytest.raises(buchen.Konflikt) as f:
        buchen.anlegen_stapel(con, "pp-depot", SHA, ZEILEN[:1])
    assert f.value.grund == "ueberverkauf" and zahl(con, "SELECT count(*) FROM stapel") == 0


def test_datei_buchung_wie_handeingabe(con):
    buchen.anlegen_stapel(con, "wealthfolio", SHA, ZEILEN[1:2])
    zeile, _ = buchen.aus_api(con, {**ZEILEN[1], "quelle": "import"})
    t = kandidaten.suche(con, {**zeile, "id": None})
    assert [(x["buchung_id"], x["auto"]) for x in t] == [(1, True)] and kandidaten.entscheide(t) == "verknuepfen"
    dokument(con, 1)
    verknuepfen(con, 1, 1, {"netto": 1001.0, "stueck": 10, "datum": "2024-01-10"})
    assert ableiten(con, kein_kurs).tranchen[0]["einstand"] == 1001.0


def test_zuruecknehmen_und_erneut_importieren(con):
    sid = buchen.anlegen_stapel(con, "pp-depot", SHA, ZEILEN)
    assert sorted(buchen.stapel_zuruecknehmen(con, sid, "falsche Datei")) == [1, 2, 3]
    assert zahl(con, "SELECT count(*) FROM buchung WHERE aktiv=1") == 0 and ableiten(con, kein_kurs).tranchen == []
    assert zahl(con, f"SELECT zurueckgenommen IS NOT NULL FROM stapel WHERE id={sid}") == 1
    assert buchen.anlegen_stapel(con, "pp-depot", SHA, ZEILEN) != sid


def test_zuruecknehmen_mit_hindernissen(con):
    sid = buchen.anlegen_stapel(con, "pp-depot", SHA, ZEILEN)
    dokument(con, 1)
    verknuepfen(con, 2, 1, {"netto": 1001.0, "stueck": 10, "datum": "2024-01-10"})
    buchen.korrigieren(con, 3, {"notiz": "x"}, "eigene Angabe")
    with pytest.raises(buchen.Konflikt) as f:
        buchen.stapel_zuruecknehmen(con, sid, "x")
    assert f.value.grund == "stapel_hindernisse"
    assert f.value.daten["hindernisse"] == [{"buchung_id": 2, "hindernis": "verknuepft"}, {"buchung_id": 3, "hindernis": "korrigiert"}]
    assert zahl(con, "SELECT count(*) FROM buchung WHERE aktiv=1") == 3
    with pytest.raises(buchen.NichtGefunden):
        buchen.stapel_zuruecknehmen(con, 99, "x")

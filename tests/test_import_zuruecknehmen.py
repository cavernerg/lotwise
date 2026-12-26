"""Ein Import bleibt rücknehmbar, wenn die App seine Buchungen nur von selbst bestätigt oder verbunden hat (Bankbericht, Kontoauszug,
Bezugsrecht zum Bezug). Was der Nutzer selbst entschieden hat, bleibt ein Hindernis. Nur erfundene Daten."""
import pytest

from lotwise.einlesen import antworten, stapel
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.test_einlesen_einklick import NORD, _fragen, _gebucht, _spaeter, _zeile, con, ein  # noqa: F401  (Fixtures)
from tests.test_import_stapel import KOPF, nimm

KAUF = KOPF + f"2026-03-13;kauf;{NORD};40;1029,90;9,90;;\n"
RECHT = f"2026-03-13;bezugsrecht;{NORD};;-20;;;\n"
BEZUG = f"2026-03-20;bezug;{NORD};10;50;;;\n"


def _hindernisse(con, r):
    with pytest.raises(buchen.Konflikt) as e:
        stapel.zuruecknehmen(con, r["stapel"]["id"])
    assert e.value.grund == "stapel_hindernisse"
    return [(x["buchung_id"], x["hindernis"]) for x in e.value.daten["hindernisse"]]


def test_vom_bankbericht_bestaetigte_buchung_ist_kein_hindernis(con, ein):
    ein(m.bestandsbericht([m.position(NORD, "40")]))
    r = nimm(con, KAUF)
    assert con.execute("SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'").fetchone()[0] == 1
    assert stapel.zuruecknehmen(con, r["stapel"]["id"])["buchungen"] == r["buchungen"]
    assert _gebucht(con) == [] and con.execute("SELECT count(*) FROM beleg_bezug").fetchone()[0] == 0
    assert con.execute("SELECT app_e6, status FROM abgleich").fetchone()[:] == (0, "abweichung")      # die Bank fragt wieder


def test_vom_kontoauszug_bestaetigte_buchung_ist_kein_hindernis_und_die_zeile_fragt_wieder(con, ein, monkeypatch):
    r0 = ein(_zeile("2026-03-13", "-1029.90", "kauf", isin=NORD, stueck="40"))
    dok = r0[0]["dokument_id"]
    _spaeter(con, monkeypatch)
    assert [p["art"] for p in _fragen(con)] == ["beleg_fehlt"]
    r = nimm(con, KAUF)
    assert _fragen(con) == [] and con.execute("SELECT zustand FROM dokument WHERE id = ?", (dok,)).fetchone()[0] == "gebucht"
    stapel.zuruecknehmen(con, r["stapel"]["id"])
    assert _gebucht(con) == [] and [p["art"] for p in _fragen(con)] == ["beleg_fehlt"]
    assert con.execute("SELECT zustand FROM dokument WHERE id = ?", (dok,)).fetchone()[0] != "gebucht"
    nimm(con, KAUF)                                                        # erneut importiert: wieder bestätigt
    assert _fragen(con) == [] and _gebucht(con) == [("kauf", 40, 102990)]


def test_vom_nutzer_zugeordnete_kontozeile_bleibt_ein_hindernis(con, ein, monkeypatch):
    r = nimm(con, KAUF)
    ein(_zeile("2026-03-13", "-1100.00", "kauf", isin=NORD, stueck="40"))
    _spaeter(con, monkeypatch)
    (p,) = _fragen(con)
    antworten.antworten(con, p["id"], "gehoert_zu", {"buchung_id": r["buchungen"][0]})
    assert _hindernisse(con, r) == [(r["buchungen"][0], "verknuepft")]


def test_von_selbst_zum_bezug_gezaehltes_bezugsrecht_ist_kein_hindernis(con):
    r = nimm(con, KOPF + RECHT + BEZUG)
    assert con.execute("SELECT count(*) FROM korrektur WHERE feld = 'gehoert_zu'").fetchone()[0] == 1
    stapel.zuruecknehmen(con, r["stapel"]["id"])
    assert _gebucht(con) == [] and con.execute("SELECT count(*) FROM korrektur").fetchone()[0] == 0


def test_bezugsrecht_ausserhalb_des_imports_verliert_nur_die_automatische_verbindung(con):
    recht = buchen.anlegen(con, {"art": "bezugsrecht", "isin": NORD, "datum": "2026-03-13", "netto": -20, "depot": "eigen", "quelle": "hand"})
    vorher = tuple(con.execute("SELECT * FROM buchung WHERE id = ?", (recht,)).fetchone())
    r = nimm(con, KOPF.replace("Papiername", "Depot") + f"2026-03-20;bezug;{NORD};10;50;;;Eigenes Depot\n")
    assert con.execute("SELECT gehoert_zu FROM buchung WHERE id = ?", (recht,)).fetchone()[0] == r["buchungen"][0]
    stapel.zuruecknehmen(con, r["stapel"]["id"])
    assert tuple(con.execute("SELECT * FROM buchung WHERE id = ?", (recht,)).fetchone()) == vorher


def test_vom_nutzer_verbundenes_bezugsrecht_bleibt_ein_hindernis(con):
    r = nimm(con, KOPF.replace("Papiername", "Depot") + f"2026-03-20;bezug;{NORD};10;50;;;Eigenes Depot\n")
    recht = buchen.anlegen(con, {"art": "bezugsrecht", "isin": NORD, "datum": "2026-01-02", "netto": -20, "depot": "eigen", "quelle": "hand"})
    buchen.korrigieren(con, recht, {"gehoert_zu": r["buchungen"][0]}, "gehört dazu")
    assert _hindernisse(con, r) == [(recht, "verweis")]


def test_eigene_korrektur_neben_der_automatischen_bleibt_ein_hindernis(con):
    r = nimm(con, KOPF + RECHT + BEZUG)
    buchen.korrigieren(con, r["buchungen"][0], {"notiz": "geprüft"}, "eigene Angabe")
    assert _hindernisse(con, r) == [(r["buchungen"][0], "korrigiert")]

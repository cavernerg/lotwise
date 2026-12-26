"""Die Kette richtet sich nach den Salden, nicht nach der Nachbarschaft in der Sortierung: Jahreswechsel, Zwischenauszug mit
eigener Nummer, eintägiger Auszug am Grenztag, innenliegender Auszug mit fremden Zeilen. Nummernsprünge sind bei passenden
Salden nur ein Hinweis; echte Lücken bleiben Lücken, auch wenn ein alter Saldo zufällig wiederkehrt. Alles erfunden."""
import itertools

import pytest

from lotwise.einlesen import saldenkette
from tests.test_bewegungen_identitaet import auszug, nacheinander
from tests.test_saldenkette import guthaben


def _kette(tmp_path, *extrakte, folge=None):
    reihe = list(extrakte) if folge is None else [extrakte[i] for i in folge]
    con, doks = nacheinander(tmp_path, reihe, "d.sqlite")
    k = saldenkette.kette(con, con.execute("SELECT id FROM bankkonto").fetchone()[0])
    return con, k, [doks[reihe.index(e)] for e in extrakte]


def _arten(liste):
    return [x["art"] for x in liste]


def test_jahreswechsel_am_grenztag(tmp_path):
    """Auszug 12 endet am 31.12., Auszug 1 des neuen Jahres beginnt am 31.12.: weder Lücke noch Nummernsprung."""
    _, k, _ = _kette(tmp_path, auszug("2025-12-01", "2025-12-31", "12", 100, [("2025-12-05", -1, None)]),
                     auszug("2025-12-31", "2026-01-31", "1", 99, [("2026-01-05", -1, None)]))
    assert k["luecken"] == [] and k["vermerke"] == [] and k["bereiche"] == [["2025-12-01", "2026-01-31"]]


def test_zwischenauszug_mit_eigener_nummer(tmp_path):
    """Auszug 2 liegt ganz in Auszug 3: nach 1 kommt 3, es fehlt nichts."""
    _, k, _ = _kette(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None)]),
                     auszug("2026-02-01", "2026-02-10", "2", 99, [("2026-02-05", -2, None)]),
                     auszug("2026-02-01", "2026-02-28", "3", 99, [("2026-02-05", -2, None), ("2026-02-20", -3, None)]))
    assert k["luecken"] == [] and k["vermerke"] == []


@pytest.mark.parametrize("folge", list(itertools.permutations(range(3))))
def test_eintaegiger_auszug_am_grenztag(tmp_path, folge):
    """Der Auszug vom 31.01. liegt nach den Tagen ganz im Januarauszug, seine Zeile steht dort aber nicht: er gehört zwischen
    die beiden Nachbarn."""
    _, k, _ = _kette(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None)]),
                     auszug("2026-01-31", "2026-01-31", "2", 99, [("2026-01-31", -5, None)]),
                     auszug("2026-01-31", "2026-02-28", "3", 94, [("2026-02-05", -1, None)]), folge=folge)
    assert k["luecken"] == [] and k["vermerke"] == [] and k["bereiche"] == [["2026-01-01", "2026-02-28"]]


def test_guthaben_am_grenztag(tmp_path):
    con, *_ = _kette(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None)]),
                     auszug("2026-01-31", "2026-01-31", "2", 99, [("2026-01-31", -5, None)]),
                     auszug("2026-01-31", "2026-02-28", "3", 94, [("2026-02-05", -1, None)]))
    assert [guthaben(con, 1, t) for t in ("2026-01-30", "2026-01-31", "2026-02-04", "2026-02-05")] == [9900, 9400, 9400, 9300]


@pytest.mark.parametrize("zeilen, alt", [([("2026-01-10", -7, None)], 99), ([("2026-01-05", -1, None)], 50), ([], 50)])
def test_innenliegender_auszug_mit_fremden_zeilen_ist_ein_hinweis(tmp_path, zeilen, alt):
    """Ein Auszug mitten im Januar nennt eine Zeile, die der Januarauszug nicht hat, oder einen anderen Saldo."""
    _, k, d = _kette(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None), ("2026-01-20", -2, None)]),
                     auszug("2026-01-04", "2026-01-12", "2", alt, zeilen))
    assert k["luecken"] == [] and _arten(k["vermerke"]) == ["innen"] and k["vermerke"][0]["dokumente"] == [d[1]]


def test_nummernsprung_bei_passendem_saldo_ist_nur_ein_hinweis(tmp_path):
    _, k, d = _kette(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None)]),
                     auszug("2026-03-01", "2026-03-31", "3", 99, [("2026-03-05", -1, None)]))
    assert k["luecken"] == [] and k["bereiche"] == [["2026-01-01", "2026-03-31"]]
    assert _arten(k["vermerke"]) == ["nummer"] and k["vermerke"][0]["dokumente"] == d


def test_wiederkehrender_saldo_verdeckt_keine_luecke(tmp_path):
    """Nach jedem Monat ist das Konto leer oder hat 100 Euro; der fehlende März ist trotzdem eine Lücke."""
    _, k, d = _kette(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -100, None)]),
                     auszug("2026-02-01", "2026-02-28", "2", 0, [("2026-02-05", 100, None)]),
                     auszug("2026-04-01", "2026-04-30", "4", 0, [("2026-04-05", 100, None)]))
    assert _arten(k["luecken"]) == ["saldo"] and (k["luecken"][0]["nach_dokument"], k["luecken"][0]["sprung_kw"]) == (d[1], -10000)


def test_zwei_auszuege_am_selben_tag_in_der_richtigen_folge(tmp_path):
    """Zwei eintägige Auszüge, deren Nummern nicht zur Folge passen: die Salden geben sie vor."""
    _, k, _ = _kette(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, []),
                     auszug("2026-02-02", "2026-02-02", "2", 90, [("2026-02-02", -5, None)]),
                     auszug("2026-02-02", "2026-02-02", "3", 100, [("2026-02-02", -10, None)]),
                     auszug("2026-02-03", "2026-02-28", "4", 85, []))
    assert k["luecken"] == [] and set(_arten(k["vermerke"])) == {"nummer"}


def test_ueberlappung_mit_fremden_zeilen_ist_eine_luecke(tmp_path):
    """Der spätere Auszug beginnt mit dem Saldo vor dem 20.01., nennt aber die Zeile vom 25.01. nicht: das passt nicht."""
    _, k, _ = _kette(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None), ("2026-01-25", -2, None)]),
                     auszug("2026-01-20", "2026-02-28", "2", 99, [("2026-02-05", -3, None)]))
    assert _arten(k["luecken"]) == ["saldo"]

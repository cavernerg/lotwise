"""Neuprüfung, Schritt „Kurs von Anleihen aus Wealthfolio“: Bis Regelfassung 21 steht der Preis je 1 € Nennwert (1,0123) als
Prozentkurs da. Nachweis je Buchung: Stück × Kurs ergibt selbst das Brutto. Beträge und Stück bleiben, die Änderung steht im Verlauf."""
import pytest

from lotwise.einlesen import nachpruefung, offen
from lotwise.kern import buchen
from lotwise.kern.ableitung import ANLEIHEKURS
from tests.muster.depot import leere_db, papier, roh

MIO = 10**6


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "n.sqlite")
    papier(c, "ZZ00KUPF0007", pid=1, art="Anleihe")
    papier(c, "ZZ00NORD0002", pid=2, art="Aktie")
    papier(c, "ZZ00ZERT0003", pid=3)
    for i, f in ((1, "wealthfolio"), (2, "lotwise")):
        c.execute("INSERT INTO stapel(id, format, sha256) VALUES (?, ?, ?)", (i, f, str(i) * 64))
    w = dict(quelle="datei", stapel_id=1, kurs_waehrung="EUR", stueck_e6=10_000 * MIO, netto_ct=1012300, brutto_ct=1012300)
    roh(c, "kauf", "2026-03-02", 1, id=1, kurs=1.0123, einheit="prozent", **w)
    roh(c, "kauf", "2026-03-03", 1, id=2, kurs=101.23, einheit="prozent", **w)                    # schon richtig
    roh(c, "kauf", "2026-03-04", 1, id=3, kurs=1.0123, einheit="prozent", **{**w, "stapel_id": 2})  # anderes Format: nie angefasst
    roh(c, "kauf", "2026-03-05", 2, id=4, kurs=1.0123, **w)                                       # Aktie
    roh(c, "verkauf", "2026-03-06", 3, id=5, kurs=1.0123, einheit="prozent", **w)
    roh(c, "kauf", "2026-03-07", 1, id=6, kurs=1.0123, **w)                                       # Anleihe ohne Einheit
    _alt(c)
    return c


def _alt(c):
    c.execute("UPDATE einstellung SET wert = '21' WHERE schluessel = 'regeln_fassung'")
    c.commit()


def _kurse(c):
    return {r[0]: (round(r[1], 6), r[2]) for r in c.execute("SELECT id, kurs, einheit FROM buchung")}


SOLL = {1: (101.23, "prozent"), 2: (101.23, "prozent"), 3: (1.0123, "prozent"), 4: (1.0123, "stueck"), 5: (101.23, "prozent"),
        6: (101.23, "prozent")}


def test_nur_nachweislich_zu_kleine_kurse_werden_berichtigt(con):
    geld = "SELECT id, stueck_e6, brutto_ct, netto_ct, einstand_quelle FROM buchung ORDER BY id"
    vorher = [tuple(r) for r in con.execute(geld)]
    assert nachpruefung.lauf(con)["berichtigt"] == 3
    assert _kurse(con) == SOLL and [tuple(r) for r in con.execute(geld)] == vorher
    assert {r[0] for r in con.execute("SELECT DISTINCT grund FROM korrektur")} == {ANLEIHEKURS}
    assert not offen._korrigiert(con, 1)                       # keine Angabe des Nutzers


def test_wiederholbar_und_eine_ruecknahme_gilt(con):
    nachpruefung.lauf(con)
    _alt(con)
    assert nachpruefung.lauf(con)["berichtigt"] == 0 and _kurse(con) == SOLL
    buchen.ruecknehmen(con, con.execute("SELECT id FROM korrektur WHERE buchung_id = 1 AND zu_korrektur IS NULL").fetchone()[0])
    _alt(con)
    nachpruefung.lauf(con)
    assert _kurse(con) == {**SOLL, 1: (1.0123, "prozent")}

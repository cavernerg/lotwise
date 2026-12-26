"""Überverkaufsprüfung beim Einlesen: die einfache Stückrechnung gibt für Papiere ohne Split,
Umtausch und Gegenpapier dasselbe wie die Ableitung, über Zufallsdepots mit fifo, lifo und anteilig, Staub und Uhrzeiten."""
import datetime as dt
import random

import pytest

from lotwise.einlesen import buchen_aus_extrakt as bx
from lotwise.kern import ableitung
from tests.muster import depot as muster


def _vergleich(seed):
    rnd = random.Random(seed)
    con = muster.leere_db(":memory:")
    muster.papier(con, "ZZ00UEBV0019", pid=1)
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweit')")
    tag, ids, treffer = dt.date(2020, 1, 1), [], []
    for _ in range(rnd.randint(1, 40)):
        tag += dt.timedelta(rnd.randint(0, 3))
        f = dict(depot=rnd.choice(("eigen", "zweit")), zeit=rnd.choice((None, "09:00:00", "15:00:00")),
                 stueck_e6=rnd.randint(1, 30) * 10**6 + rnd.choice((0, 1, 99, 100, 101, -1)), netto_ct=100)
        art = rnd.choice(("kauf", "einlieferung", "verkauf", "verkauf", "rueckgabe", "dividende"))
        if art == "dividende":
            ids.append(muster.roh(con, art, tag.isoformat(), 1, depot=f["depot"], netto_ct=5, brutto_ct=5, ex_tag=tag.isoformat()))
        else:
            ids.append(muster.roh(con, art, tag.isoformat(), 1, **f))
        if ids and rnd.random() < .1:
            o = con.execute("SELECT * FROM buchung WHERE id = ?", (rnd.choice(ids),)).fetchone()
            if o["art"] in ("kauf", "verkauf") and o["storno_von"] is None and not con.execute("SELECT 1 FROM buchung WHERE storno_von = ?", (o["id"],)).fetchone():
                muster.roh(con, o["art"], tag.isoformat(), 1, depot=o["depot_id"], stueck_e6=o["stueck_e6"], netto_ct=100,
                           storno_von=o["id"])
    for folge in ("fifo", "lifo", "anteilig"):
        con.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('verbrauchsfolge', ?) ON CONFLICT(schluessel) "
                    "DO UPDATE SET wert = excluded.wert", (f'"{folge}"',))
        b, h = ableitung._buchungen(con)
        _, _, soll = ableitung._lauf(b, folge, muster.kein_kurs, ableitung._Papiere(b, h), h)
        assert bx.ueberverkauf_einfach(b) == soll, (seed, folge)
        assert bx.ueberverkauf_papier(con, 1) == soll, (seed, folge)
        treffer.append(bool(soll))
    return treffer


@pytest.mark.parametrize("seed", range(200))
def test_einfache_rechnung_gleich_der_ableitung(seed):
    _vergleich(seed)


def test_zufallsdepots_haben_ueberverkauf():
    assert sum(any(_vergleich(s)) for s in range(200)) > 50

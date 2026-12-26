"""Reihenfolge der Importe ist egal, alles zweimal eingereicht ändert nichts, neu gespeicherte Fassungen werden erkannt
(Erkennung über Datei-Hash und Belegnummer). Zufällige Reihenfolgen und Aufteilungen auf Uploads, feste Seeds."""
import json
import random

import pytest

from lotwise import db
from lotwise.einlesen import annahme, depots
from tests import test_einlesen_muster as m

NORD, WELT = m.ISIN["nord"], m.ISIN["welt"]


def belege():
    return [
        m.abrechnung(beleg="11", datum="2026-02-02", stueck="40"),
        m.abrechnung(beleg="12", datum="2026-02-09", stueck="20", kurs="26.00"),
        m.abrechnung(art="verkauf", beleg="13", datum="2026-03-02", stueck="50", kurs="27.00"),
        m.abrechnung(beleg="14", isin=WELT, datum="2026-02-05", stueck="10", kurs="80.00", zusammenfassung=True, ordernummer="88",
                     teile=[("141", "6", "480.00"), ("142", "4", "320.00")]),
        m.ertrag(isin=NORD, zahltag="2026-05-24", stueck="10", brutto="7.00", steuern="1.85", belegdatum="2026-05-25"),
        m.ertrag(isin=NORD, zahltag="2026-05-24", stueck="10", brutto="7.00", steuern="1.85", storno=True, belegdatum="2026-06-02"),
        m.ertrag(art="vorabpauschale", isin=WELT, zahltag="2026-01-02", ex_tag=None, stueck="10", brutto="0", steuern="0.00",
                 netto="1.20", depot="01"),
        m.kontoauszug([m.umsatz("2026-02-02", "-1029.90", "kauf", belegnummer="11"),
                       m.umsatz("2026-03-02", "1340.10", "verkauf", belegnummer="13"),
                       m.umsatz("2026-03-31", "-45.00", "depotentgelt")]),
        m.bestandsbericht([m.position(NORD, "10"), m.position(WELT, "6", depot="01"), m.position(WELT, "4", depot="01")],
                          stichtag="2026-03-31"),
    ]


def neu(tmp_path, name):
    con = m.leer(tmp_path / f"{name}.sqlite")
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    return con


def stand(con):
    """Inhalt ohne IDs: Buchungen, Bezüge (Dokument über SHA), offene Prüfpunkte, Abgleich."""
    sha = dict(con.execute("SELECT id, sha256 FROM dokument").fetchall())
    b = {r["id"]: (r["art"], r["papier_id"], r["datum"], r["stueck_e6"], r["netto_ct"], r["storno_von"] is not None, r["aktiv"])
         for r in con.execute("SELECT * FROM buchung")}
    bezuege = sorted((sha[r[1]], r[2], r[3] or 0, b[r[0]]) for r in con.execute("SELECT buchung_id, dokument_id, rolle, position FROM beleg_bezug"))
    offen = sorted((r[0], r[1] or "") for r in con.execute("SELECT art, unterart FROM pruefpunkt WHERE status = 'offen'"))
    abgleich = sorted(tuple(r) for r in con.execute("SELECT stichtag, papier_id, bank_e6, app_e6, status FROM abgleich"))
    zustand = sorted((sha[r[0]], r[1], r[2] is not None) for r in con.execute("SELECT id, zustand, fassung_von FROM dokument"))
    return sorted(b.values()), bezuege, offen, abgleich, zustand


@pytest.fixture(scope="module")
def soll(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("soll")
    con = neu(tmp, "soll")
    r = annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(belege())], tmp / "b", lesen=m.lesen)
    assert r["summen"]["pruefliste"] == 0, r
    return stand(con)


def test_soll_ist_vollstaendig(soll):
    buchungen, bezuege, offen, abgleich, _ = soll
    assert len(buchungen) == 8 and not offen                  # 5 Käufe/Verkauf/VP, Ertrag, Storno, Depotentgelt
    assert {x[1] for x in bezuege} == {"haupt", "bestaetigung"} and sum(x[1] == "bestaetigung" for x in bezuege) == 2
    assert [a[-1] for a in abgleich] == ["ok", "ok"]


@pytest.mark.parametrize("seed", range(12))
def test_reihenfolge_egal_und_zweimal_folgenlos(tmp_path, soll, seed):
    rnd = random.Random(seed)
    dateien = [m.datei(e) for e in belege()]
    rnd.shuffle(dateien)
    con, ordner = neu(tmp_path, "x"), tmp_path / "b"
    while dateien:
        n = rnd.randint(1, 3)
        annahme.einreichen(con, [(f"{seed}.pdf", d) for d in dateien[:n]], ordner, lesen=m.lesen)
        dateien = dateien[n:]
    assert stand(con) == soll
    vorher = db.datenstand(con)
    alle = [m.datei(e) for e in belege()]
    r = annahme.einreichen(con, [(f"{i}.pdf", d) for i, d in enumerate(alle)], ordner, lesen=m.lesen)
    assert r["summen"]["schon_vorhanden"] == len(alle) and db.datenstand(con) == vorher and stand(con) == soll
    r = annahme.einreichen(con, [(f"{i}.pdf", m.datei(e, salz=" neu gespeichert")) for i, e in enumerate(belege())], ordner, lesen=m.lesen)
    assert r["summen"]["weitere_fassung"] == len(alle), r
    buchungen, bezuege, offen, abgleich, _ = stand(con)
    assert (buchungen, bezuege, offen, abgleich) == soll[:4]

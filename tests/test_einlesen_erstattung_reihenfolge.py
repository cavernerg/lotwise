"""Erstattungen auf dem Kontoauszug ohne gedruckte Depotnummer im echten Ablauf: Kontoauszug, Abrechnungen, Papier anlegen und
Depot zuordnen in jeder Reihenfolge ergeben dasselbe, ohne Eingriff. Solange das Depot noch aus einem wartenden Beleg kommen kann,
wartet die Zeile; eine früh gebuchte Zeile berichtigt sich, wenn sich herausstellt, dass sie in ein anderes Depot gehört; gehört
das Papier nur zu einem ignorierten Depot, wird die Zeile mit ignoriert. Nur erfundene Daten."""
import itertools
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, offen
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.muster import depot as muster

PAPIER, WKN = "ZZ00STEU0001", "ZZSTEU"
SCHRITTE = ("auszug", "abrechnungen", "papier", "depot")


def _erstattung():
    u = m.umsatz("2026-05-10", "6.28", "steuererstattung_wertpapier", wkn=WKN)
    u["text"] = f"Steuererstattung 2026 zu: WP1000000017 0100000023 KESt: 5,49 EUR WKN: {WKN} STEUER AG"
    return m.kontoauszug([u], von="2026-05-01", bis="2026-05-31")


def _abrechnungen():
    return [m.abrechnung(isin=PAPIER, depot="02", beleg="1000000016", stueck="10", datum="2026-03-02", wkn=WKN),
            m.abrechnung(art="verkauf", isin=PAPIER, depot="02", beleg="1000000017", stueck="10", datum="2026-04-02", wkn=WKN)]


def _ein(con, tmp_path, *ex):
    annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b", lesen=m.lesen)


def _offen(con, **w):
    sql, args = "SELECT id FROM pruefpunkt WHERE status = 'offen'", []
    for k, v in w.items():
        sql += f" AND {k} = ?"
        args.append(v)
    return [r[0] for r in con.execute(sql, args)]


def _ablauf(tmp_path, reihe, depot_antwort):
    """depot_antwort: („depot_neu“, Name) legt das zweite Depot erst an, („ignorieren“, None) ignoriert es."""
    con = m.leer(tmp_path / ("-".join(reihe) + depot_antwort[0] + ".sqlite"), papiere=())
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    for s in reihe:
        if s == "auszug":
            _ein(con, tmp_path, _erstattung())
        elif s == "abrechnungen":
            _ein(con, tmp_path, *_abrechnungen())
        elif s == "papier":
            p = [r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'unbekanntes_papier'")]
            if p:
                antworten.antworten(con, p[0], "anlegen", {"papier": {"name": "Steuer AG"}})
            else:
                muster.papier(con, PAPIER, name="Steuer AG", wkn=WKN)
                con.commit()
        else:
            p = [r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND schluessel = 'neues_depot:999999999902'")]
            werte = {"name": depot_antwort[1]} if depot_antwort[1] else None
            if p:
                antworten.antworten(con, p[0], depot_antwort[0], werte)
            else:
                db.schreibe(con, lambda c: depots.depot_zuordnen(c, "999 9999999 02", depot_antwort[0], werte))
        annahme.wartende(con, abschnitt="auto")
        assert offen.offene_vorgaenge(con) == [], (reihe, s)      # auch unterwegs: wartende Zeilen sind keine Lücke
    return con


def _steuer(con):
    return sorted((r[0], r[1]) for r in con.execute(
        "SELECT d.name, b.netto_ct FROM buchung b JOIN depot d ON d.id = b.depot_id WHERE b.art = 'steuer' AND b.aktiv = 1"))


@pytest.mark.parametrize("reihe", list(itertools.permutations(SCHRITTE)), ids="-".join)
@pytest.mark.usefixtures("nur_fragen")
def test_jede_reihenfolge_ergibt_dasselbe(tmp_path, reihe):
    """Auch wenn es am Anfang nur ein Depot gibt (das zweite entsteht erst mit der Antwort): Ergebnis ist die Erstattung im
    zweiten Depot, keine offene Frage, keine Lücke."""
    con = _ablauf(tmp_path, reihe, ("depot_neu", "Zweitdepot"))
    assert _steuer(con) == [("Zweitdepot", 628)], reihe
    assert _offen(con) == [] and offen.offene_vorgaenge(con) == [], reihe


@pytest.mark.parametrize("reihe", list(itertools.permutations(SCHRITTE)), ids="-".join)
def test_papier_nur_im_ignorierten_depot(tmp_path, reihe):
    con = _ablauf(tmp_path, reihe, ("ignorieren", None))
    assert _steuer(con) == [], reihe
    assert _offen(con) == [] and offen.offene_vorgaenge(con) == [], reihe
    zeile = con.execute("""SELECT status, loesung FROM pruefpunkt WHERE unterart = 'ignoriertes_depot'""").fetchall()
    assert [tuple(r) for r in zeile] == [("verworfen", "ignorieren")], reihe       # sichtbar als ignoriert


def _alte_regel(con):
    """So hätte die alte Regel gebucht: die Erstattung im Depot des Kontos."""
    bid = con.execute("SELECT id FROM buchung WHERE art = 'steuer' AND aktiv = 1").fetchone()[0]
    con.execute("UPDATE buchung SET depot_id = 'eigen' WHERE id = ?", (bid,))
    con.commit()
    return bid


def test_falsch_gebuchte_zeile_berichtigt_sich_von_selbst(tmp_path):
    """Bestand mit der alten Regel gebucht: beim nächsten Schreiben berichtigt sich die Zeile, nachvollziehbar im Verlauf."""
    con = _ablauf(tmp_path, SCHRITTE, ("depot_neu", "Zweitdepot"))
    bid = _alte_regel(con)
    db.schreibe(con, lambda c: None)
    assert _steuer(con) == [("Zweitdepot", 628)]
    assert tuple(con.execute("SELECT feld, grund FROM korrektur WHERE buchung_id = ?", (bid,)).fetchone()) == (
        "aktiv", "Depot der Erstattung aus den Belegen berichtigt")
    assert _offen(con) == [] and offen.offene_vorgaenge(con) == []


def test_von_hand_angefasste_buchung_bleibt(tmp_path):
    con = _ablauf(tmp_path, SCHRITTE, ("depot_neu", "Zweitdepot"))
    bid = _alte_regel(con)
    buchen.korrigieren(con, bid, {"notiz": "geprüft"}, "von Hand")
    assert _steuer(con) == [("Eigenes Depot", 628)] or con.execute("SELECT depot_id FROM buchung WHERE id = ?", (bid,)).fetchone()[0] == "eigen"
    assert con.execute("SELECT aktiv, depot_id FROM buchung WHERE id = ?", (bid,)).fetchone()[:] == (1, "eigen")

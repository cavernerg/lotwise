"""Bestandsbericht mit mehreren Depots, U4 aus dem Kontoauszug, EZB-Kurs zur Valuta."""
import datetime as dt
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, konto
from lotwise.kern import buchen
from tests import test_einlesen_muster as m

NORD, WELT = m.ISIN["nord"], m.ISIN["welt"]


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    yield c
    c.close()


def ein(con, tmp_path, *extrakte):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(extrakte)], tmp_path / "b", lesen=m.lesen)["dateien"]


def offen(con):
    return [dict(r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'")]


def test_bestandsbericht_mit_zwei_depots(con, tmp_path):
    r = ein(con, tmp_path, m.bestandsbericht([m.position(NORD, "10", depot="01"), m.position(WELT, "5", depot="05")]))[0]
    assert r["ergebnis"] == "pruefliste" and offen(con)[0]["unterart"] == "neues_depot"
    assert m.zahl(con, "SELECT count(*) FROM bestand_bank") == 0
    antworten.antworten(con, offen(con)[0]["id"], "ignorieren")
    assert [tuple(z) for z in con.execute("SELECT depot_id, stueck_e6 FROM bestand_bank")] == [("eigen", 10_000_000)]
    assert m.zahl(con, "SELECT zustand FROM dokument") == "gebucht"


def test_u4_kontobuchung_kauf_ohne_abrechnung(con, tmp_path, monkeypatch):
    ein(con, tmp_path, m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf", isin=NORD, stueck="40")]))
    monkeypatch.setattr(konto, "heute", lambda: dt.date.today() + dt.timedelta(15))
    ein(con, tmp_path, m.bestandsbericht([m.position(NORD, "40")], stichtag="2026-03-31"))
    assert m.zahl(con, "SELECT ursache FROM abgleich") == "U4"
    p = [x for x in offen(con) if x["art"] == "eingang_ohne_beleg"][0]
    assert json.loads(p["daten"])["ursache"] == "U4" and "Kaufabrechnung fehlt" in p["text"]
    ein(con, tmp_path, m.abrechnung(konto="9999999 03"))      # Partner über Konto, Valuta und Betrag
    assert m.zahl(con, "SELECT status FROM abgleich") == "ok" and not offen(con)


def test_ezb_kurs_zur_valuta_sonst_wartet(con, tmp_path):
    e = m.ertrag(isin=WELT, brutto="10.00", steuern="0", fx_quelle="ezb", waehrung_fw="USD", brutto_eur=None, netto_eur=None,
                 kest_eur=None, betrag_fw_brutto="10.00", betrag_fw_netto="8.00", devisenkurs=None)
    e["vorgaenge"][0].update(brutto="10.00", netto="8.00", brutto_waehrung="USD", netto_waehrung="USD")
    r = ein(con, tmp_path, e)[0]
    assert r["ergebnis"] == "pruefliste" and offen(con)[0]["unterart"] == "devisenkurs_fehlt"
    db.schreibe(con, lambda c: c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-05-22', 0.9, 'ezb')"))
    annahme.wartende(con)
    b = buchen.als_api(con, con.execute("SELECT id FROM buchung").fetchone()[0])
    assert (b["netto"], b["brutto"], b["fx_quelle"], b["betrag_fw_netto"]) == (7.2, 9.0, "ezb", 8.0) and not offen(con)


def test_ignorieren_zuruecknehmen_liest_bestandszeile_trotz_abgleichfrage(con, tmp_path):
    """Offene Fragen des Abgleichs halten das Lesen des Berichts nicht auf."""
    from lotwise.einlesen import offen as grundsatz
    depots.depot_zuordnen(con, "999 9999999 07", "ignorieren")
    ein(con, tmp_path, m.abrechnung(stueck="5", beleg="1"))
    ein(con, tmp_path, m.bestandsbericht([m.position(NORD, "9"), m.position(WELT, "40", depot="07")]))
    assert any(p["art"] == "eingang_ohne_beleg" for p in offen(con))
    kennung = [x["id"] for x in depots.zuordnungen(con) if x["ziel"] is None][0]
    depots.ignorieren_zuruecknehmen(con, kennung)
    p = [x for x in offen(con) if x["unterart"] == "neues_depot"][0]
    antworten.antworten(con, p["id"], "depot_zu", {"depot": "eigen"})
    assert sorted(r[0] for r in con.execute("SELECT zeile FROM bestand_bank")) == [1, 2]
    assert grundsatz.offene_vorgaenge(con) == [] and not [x for x in offen(con) if x["unterart"] == "luecke"]


@pytest.mark.usefixtures("nur_fragen")
def test_gemeinsame_frage_bleibt_erledigt_und_nummer_nie_zweimal(con, tmp_path):
    """Die gemeinsame Frage ist erledigt, sobald entschieden ist, wonach sie fragt; dieselbe
    Nummer nie zwei Depots."""
    x = "ZZ00GEMS0005"
    ein(con, tmp_path, m.abrechnung(isin=x, depot="01", beleg="1"))
    ein(con, tmp_path, m.abrechnung(isin=x, depot="02", beleg="2", stueck="7"))
    p = [o for o in offen(con) if o["unterart"] == "neues_depot"][0]
    antworten.antworten(con, p["id"], "depot_neu", {"name": "Zweit"})
    assert m.zahl(con, "SELECT status FROM pruefpunkt WHERE id = ?", p["id"]) == "erledigt"
    with pytest.raises(buchen.Konflikt):
        antworten.antworten(con, p["id"], "depot_neu", {"name": "Noch eins"})
    with pytest.raises(buchen.Konflikt) as f:
        db.schreibe(con, lambda c: depots.depot_zuordnen(c, "999 9999999 02", "depot_neu"))
    assert f.value.grund == "schon_zugeordnet" and m.zahl(con, "SELECT count(*) FROM depot") == 2
    q = [o for o in offen(con) if o["art"] == "unbekanntes_papier"][0]
    antworten.antworten(con, q["id"], "anlegen", {"papier": {"name": "X"}})
    assert m.zahl(con, "SELECT count(*) FROM buchung WHERE aktiv = 1") == 2
    assert m.zahl(con, "SELECT count(*) FROM dokument WHERE zustand <> 'gebucht'") == 0 and offen(con) == []

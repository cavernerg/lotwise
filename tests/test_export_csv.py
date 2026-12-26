"""Exporte Portfolio Performance und Wealthfolio: Spalten, Zuordnung, Stückelung, Entschärfung."""
import csv
import io
import sqlite3

import pytest

from lotwise.ausgabe import export_pp, export_wealthfolio
from lotwise.kern import buchen
from lotwise.ausgabe.export_pp import zelle
from tests.muster import depot as m


@pytest.fixture(scope="module")
def vorlage():
    c = m.bauen(":memory:")
    yield c
    c.close()


@pytest.fixture
def con(vorlage):
    """Wegwerfkopie: Tests dürfen das Musterdepot verändern."""
    c = sqlite3.connect(":memory:", isolation_level=None)
    c.row_factory = sqlite3.Row
    vorlage.backup(c)
    c.execute("PRAGMA foreign_keys=ON")
    yield c
    c.close()


def _pp(daten):
    return list(csv.DictReader(io.StringIO(daten.decode("utf-8-sig")), delimiter=";"))


def _wf(daten):
    return list(csv.DictReader(io.StringIO(daten.decode("utf-8-sig"))))


def _zahl(text):
    return float(text.replace(",", "."))


def test_pp_depot_kopf_und_typen(con):
    d = export_pp.depot_csv(con).inhalt
    assert d.decode("utf-8-sig").splitlines()[0] == \
        "Datum;Uhrzeit;ISIN;WKN;Wertpapiername;Wert;Buchungswährung;Gebühren;Steuern;Wechselkurs;Stück;Typ;Notiz;Depot"
    zeilen = _pp(d)
    typen = {z["Typ"] for z in zeilen}
    assert typen <= {"Kauf", "Verkauf", "Einlieferung", "Auslieferung"} and {"Kauf", "Verkauf", "Einlieferung"} <= typen
    assert all(z["Buchungswährung"] == "EUR" and z["Depot"] == "Eigenes Depot" for z in zeilen)


def test_pp_stueck_in_heutiger_stueckelung(con):
    """Polarstern: 10 Stück vor dem Split 4:1 sind heute 40."""
    kaeufe = [z for z in _pp(export_pp.depot_csv(con).inhalt) if z["ISIN"] == "ZZ00POLA0004" and z["Typ"] == "Kauf"]
    assert [_zahl(z["Stück"]) for z in sorted(kaeufe, key=lambda z: z["Datum"])] == [40, 40, 10]
    assert _zahl(kaeufe[0]["Wechselkurs"]) > 1


def test_pp_kauf_wert_ist_einstand_mit_gebuehren(con):
    z = next(z for z in _pp(export_pp.depot_csv(con).inhalt) if z["Datum"] == "2016-02-10")
    assert (z["Wert"], z["Gebühren"], z["Steuern"], z["Uhrzeit"]) == ("1657,90", "9,90", "0,00", "10:12:00")


def test_pp_konto_ertrag_steuern_ist_brutto_minus_netto(con):
    zeilen = _pp(export_pp.konto_csv(con).inhalt)
    d = next(z for z in zeilen if z["Datum"] == "2021-06-10" and z["ISIN"] == "ZZ00LIND0009")   # Storno-Paar fällt weg, Neuabrechnung bleibt
    assert (d["Typ"], d["Wert"], d["Steuern"]) == ("Dividende", "44,18", "15,82")
    assert sum(z["Datum"] == "2021-06-10" and z["ISIN"] == "ZZ00LIND0009" for z in zeilen) == 1


def test_pp_konto_gebuehr_und_erstattung(con):
    zeilen = _pp(export_pp.konto_csv(con).inhalt)
    assert any(z["Typ"] == "Gebühren" and z["Wert"] == "45,00" and z["ISIN"] == "" for z in zeilen)
    assert any(z["Typ"] == "Steuerrückerstattung" and z["Wert"] == "12,34" for z in zeilen)
    assert any(z["Typ"] == "Steuern" and z["ISIN"] == "ZZ00HAFN0011" for z in zeilen)   # Thesaurierung


def test_pp_verloren_wird_gemeldet(con):
    e = export_pp.depot_csv(con)
    assert any("Kaufpreis" in h for h in e.hinweise)   # Eingang ohne Einstand (Wert 0 lehnt PP ab)


def test_pp_folge_steht_in_der_notiz(con):
    con.execute("UPDATE einstellung SET wert = '\"lifo\"' WHERE schluessel = 'verbrauchsfolge'")
    assert all("[lotwise folge=lifo" in z["Notiz"] for z in _pp(export_pp.depot_csv(con).inhalt))
    assert all("[lotwise folge=lifo" in z["Notiz"] for z in _pp(export_pp.konto_csv(con).inhalt))


@pytest.mark.parametrize("text", ["=1+1", "+cmd|x", "-HYPERLINK(1)", "@SUMME(A1)", "\tx", "\rx"])
def test_zelle_entschaerft_formeln(text):
    assert zelle(text).startswith("'")


@pytest.mark.parametrize("text", ["-12,50", "+3.5", "-7", "Text", "", "12", None])
def test_zelle_laesst_zahlen_und_text(text):
    assert zelle(text) == ("" if text is None else text)


def test_gefaehrlicher_name_kommt_entschaerft_in_beide_dateien(con):
    con.execute("UPDATE papier SET name = '=HYPERLINK(\"x\")' WHERE isin = 'ZZ00NORD0002'")
    con.execute("UPDATE buchung SET notiz = '@evil' WHERE notiz LIKE 'Aktien statt%'")
    for daten, lesen in ((export_pp.depot_csv(con).inhalt, _pp), (export_pp.konto_csv(con).inhalt, _pp), (export_wealthfolio.csv_datei(con).inhalt, _wf)):
        zeilen = lesen(daten)
        assert zeilen
        for z in zeilen:
            assert not any(w[:1] in "=@+-\t\r" and not _ist_zahl(w) for w in z.values() if w), z
    assert any("'=HYPERLINK" in z["Wertpapiername"] for z in _pp(export_pp.depot_csv(con).inhalt))


def _ist_zahl(w):
    try:
        float(w.replace(",", "."))
        return True
    except ValueError:
        return False


def test_wealthfolio_kopf_und_pflichtfelder(con):
    d = export_wealthfolio.csv_datei(con).inhalt
    assert d.decode("utf-8-sig").splitlines()[0] == "date,symbol,isin,quantity,activityType,unitPrice,currency,fee,tax,amount,fxRate,subtype,account,notes"
    zeilen = _wf(d)
    assert {z["activityType"] for z in zeilen} >= {"BUY", "SELL", "DIVIDEND", "TRANSFER_IN", "TAX", "FEE", "CREDIT", "INTEREST"}
    for z in zeilen:   # Pflichtfelder laut ImportFormat in wealthfolio@572eefe (date, activityType, quantity, unitPrice; symbol nur bei Wertpapieren)
        if z["activityType"] == "SPLIT":   # Verhältnis in amount, quantity unbenutzt (docs/activities/activity-types.md)
            assert z["symbol"] and float(z["amount"]) > 0 and not z["quantity"]
            continue
        assert z["date"] and z["activityType"] and z["quantity"] and z["unitPrice"]
        assert "e" not in (z["unitPrice"] + z["amount"] + z["quantity"]).lower()   # nie Exponentialschreibweise
        if z["activityType"] in ("BUY", "SELL", "DIVIDEND", "TRANSFER_IN"):
            assert z["symbol"]


def test_wealthfolio_kauf_dividende_kupon(con):
    zeilen = _wf(export_wealthfolio.csv_datei(con).inhalt)
    k = next(z for z in zeilen if z["date"] == "2016-02-10")
    assert (k["activityType"], k["quantity"], k["fee"], k["currency"]) == ("BUY", "40", "9.90", "EUR") and abs(float(k["unitPrice"]) - 41.2) < 1e-9
    d = next(z for z in zeilen if z["date"] == "2021-06-10" and z["isin"] == "ZZ00LIND0009")
    assert (d["activityType"], d["quantity"], d["unitPrice"], d["amount"], d["tax"]) == ("DIVIDEND", "1", "60.00", "60.00", "15.82")
    assert any(z["activityType"] == "INTEREST" and z["subtype"] == "COUPON" for z in zeilen)
    assert all("[lotwise folge=fifo" in z["notes"] for z in zeilen)


def test_wealthfolio_erstattung_ist_credit_refund(con):
    con.execute("INSERT INTO buchung(depot_id, art, datum, unterart, brutto_ct, netto_ct, quelle) "
                "VALUES ('eigen','gebuehr','2026-07-01','entgelt_erstattung_depot', 500, 500, 'hand')")
    z = next(z for z in _wf(export_wealthfolio.csv_datei(con).inhalt) if z["date"] == "2026-07-01")
    assert (z["activityType"], z["subtype"], z["amount"]) == ("CREDIT", "REFUND", "5.00")


def test_wealthfolio_kaufsteuer_nicht_doppelt(tmp_path):
    """Kauf ohne Brutto mit Kaufsteuer: unitPrice ohne die Steuer, sonst zählte sie zweimal."""
    c = m.leere_db(tmp_path / "s.sqlite")
    m.papier(c, "ZZ00NORD0002")
    buchen.anlegen(c, {"art": "kauf", "isin": "ZZ00NORD0002", "datum": "2026-03-02", "stueck": 10, "netto": 105, "steuern": 5})
    k = _wf(export_wealthfolio.csv_datei(c).inhalt)[0]
    assert (k["unitPrice"], k["tax"]) == ("10", "5.00") and float(k["unitPrice"]) * 10 + float(k["tax"]) + float(k["fee"]) == 105

"""Wealthfolio-CSV: eigener Export (ausgabe/export_wealthfolio.py) und echter Export von Wealthfolio.
Format des echten Exports laut wealthfolio/wealthfolio (crates/core/src/exports/service/accounts.rs, ActivityDetails in
activities_model.rs): Spalten camelCase, `symbol` ist die interne Kennung des Papiers, Datum RFC 3339 in UTC, Zahlen mit Punkt;
eine ISIN-Spalte gibt es nicht."""
import pytest

from lotwise.ausgabe import export_wealthfolio
from lotwise.einlesen import datei_gemeinsam as g, datei_wealthfolio as wf
from tests.muster import depot as m


def lies(text, optionen=None):
    kopf, daten = g.tabelle(text)
    assert wf.erkennt(kopf)
    return wf.zeilen(kopf, daten, optionen, zeitzone="Europe/Berlin", trenner=g.trenner(text))


@pytest.fixture(scope="module")
def muster():
    c = m.bauen(":memory:")
    yield c
    c.close()


def test_eigener_export(muster):
    zeilen, fragen = lies(export_wealthfolio.csv_datei(muster).inhalt.decode("utf-8-sig"))
    assert fragen == [] and all(z.grund is None for z in zeilen), [z.grund for z in zeilen if z.grund]
    arten = {z.buchung["art"] for z in zeilen}
    assert {"kauf", "verkauf", "einlieferung", "wahldividende", "bezug", "dividende", "kupon", "vorabpauschale",
            "thesaurierung", "gebuehr", "steuer", "bezugsrecht", "ausschuettung"} <= arten
    kauf = next(z for z in zeilen if z.buchung["datum"] == "2016-02-10")
    assert kauf.buchung == {"art": "kauf", "datum": "2016-02-10", "stueck": 40.0, "kurs": 41.2, "kurs_waehrung": "EUR", "brutto": 1648.0, "gebuehren": 9.9,
                            "netto": 1657.9, "einstand_quelle": "abrechnung"}
    assert kauf.kennung["isin"] == "ZZ00WELT0001" and not kauf.heutig and kauf.depot == "Eigenes Depot"
    div = next(z for z in zeilen if z.buchung["art"] == "dividende")
    assert div.buchung["netto"] == round(div.buchung["brutto"] - div.buchung["steuern"], 2)
    entgelt = next(z for z in zeilen if z.buchung["art"] == "gebuehr")
    assert entgelt.buchung["netto"] == -45.0 and entgelt.buchung["unterart"] == "depotentgelt"
    erst = next(z for z in zeilen if z.buchung["art"] == "steuer")
    # Art und Unterart kommen aus der Kennung des eigenen Exports
    assert erst.buchung == {"art": "steuer", "datum": "2023-03-15", "netto": 12.34, "unterart": "quellensteuer_erstattung"}


ECHT = """id,accountId,symbol,activityType,subtype,status,date,quantity,unitPrice,currency,fee,tax,amount,needsReview,comment,fxRate,createdAt,updatedAt,accountName,accountCurrency,assetSymbol,assetName,exchangeMic
a1,k1,3f2a,BUY,,POSTED,2024-03-11T23:00:00+00:00,40,25.5,EUR,9.9,0,,false,erster Kauf,,2024-03-12T08:00:00Z,2024-03-12T08:00:00Z,Mein Depot,EUR,NORD.MU,Nordlicht Energie AG,XMUN
a2,k1,ZZ00WELT0001,SELL,,POSTED,2024-05-02T10:00:00Z,10,64,EUR,12.5,20,,false,,,x,x,Mein Depot,EUR,,Weltaktien ETF,
a3,k1,3f2a,DIVIDEND,,POSTED,2024-05-27T00:00:00+02:00,,,EUR,0,18.44,70,false,,,x,x,Mein Depot,EUR,NORD.MU,Nordlicht Energie AG,
a4,k1,,DEPOSIT,,POSTED,2024-06-01T00:00:00Z,,,EUR,,,1000,false,,,x,x,Mein Depot,EUR,,,
a5,k1,3f2a,BUY,,POSTED,2024-06-02T00:00:00Z,1,100,USD,0,0,,false,,1.1,x,x,Mein Depot,EUR,NORD.MU,Nordlicht Energie AG,
a6,k1,,FEE,,POSTED,2024-06-30T00:00:00Z,,,EUR,,,45,false,,,x,x,Mein Depot,EUR,,,
a7,k1,3f2a,SPLIT,,POSTED,2024-07-01T00:00:00Z,,,EUR,,,2,false,,,x,x,Mein Depot,EUR,NORD.MU,Nordlicht Energie AG,
"""


def test_echter_export():
    kauf, verkauf, div, einlage, usd, geb, split = lies(ECHT)[0]
    assert kauf.buchung == {"art": "kauf", "datum": "2024-03-12", "stueck": 40.0, "kurs": 25.5, "kurs_waehrung": "EUR", "brutto": 1020.0, "gebuehren": 9.9,
                            "netto": 1029.9, "notiz": "erster Kauf"}   # 23:00 UTC ist in Berlin schon der 12.
    assert kauf.kennung == {"symbol": "NORD.MU", "name": "Nordlicht Energie AG"} and kauf.depot == "Mein Depot"
    assert verkauf.kennung["isin"] == "ZZ00WELT0001" and verkauf.buchung["netto"] == 607.5
    assert div.buchung == {"art": "dividende", "datum": "2024-05-27", "brutto": 70.0, "steuern": 18.44, "netto": 51.56}
    assert einlage.buchung is None and einlage.konto == {"art": "einzahlung", "datum": "2024-06-01", "betrag_kw": 100000, "waehrung": "EUR", "name": "Mein Depot", "notiz": None}
    assert not usd.uebersprungen
    assert usd.buchung is None and "USD" in usd.grund
    assert geb.buchung["netto"] == -45.0 and geb.buchung["unterart"] == "depotentgelt"
    # Wealthfolio führt Stück in der Stückelung am Tag; ein Split steht als eigene Zeile mit dem Verhältnis in amount
    assert split.buchung == {"datum": "2024-07-01", "art": "split", "verh_z": 2, "verh_n": 1}


def test_abweichender_amount_wird_genannt():
    text = ECHT.splitlines()[0] + "\n" + "\n".join([
        "b1,k1,ZZ00WELT0001,BUY,,POSTED,2024-03-12T10:00:00Z,10,20,EUR,1,0,201,false,,,x,x,D,EUR,,W,",
        "b2,k1,ZZ00WELT0001,BUY,,POSTED,2024-03-12T10:00:00Z,10,20,EUR,1,0,250,false,,,x,x,D,EUR,,W,"]) + "\n"
    gleich, anders = lies(text)[0]
    assert gleich.buchung["netto"] == 201.0 and not gleich.hinweise
    assert anders.buchung["netto"] == 201.0 and any("amount 250" in h for h in anders.hinweise)


def test_status_in_stuecken_trenner_und_splitverhaeltnis():
    kopf = "symbol;activityType;subtype;status;date;quantity;unitPrice;currency;amount\n"
    zeilen, fragen = lies(kopf + "ZZ00NORD0002;BUY;;VOID;2026-03-02;1;5;EUR;\nZZ00NORD0002;BUY;;DRAFT;2026-03-02;1;5;EUR;\n"
                          "ZZ00NORD0002;DIVIDEND;DIVIDEND_IN_KIND;POSTED;2026-03-02;3;26;EUR;\n"
                          "ZZ00NORD0002;DIVIDEND;DRIP;POSTED;2026-03-02;2;26;EUR;52\n"
                          "ZZ00NORD0002;BUY;;POSTED;2026-03-02;1,234;5;EUR;\n")
    void, draft, sach, drip, mehrdeutig = zeilen
    assert void.uebersprungen and draft.uebersprungen and "VOID" in void.grund
    assert sach.buchung is None and not sach.uebersprungen and drip.buchung is None   # nie als Bardividende
    assert mehrdeutig.frage == "dezimal" and [f["frage"] for f in fragen] == ["dezimal"]   # mit ; gespeichert: nicht raten
    zusammen, krumm = lies("symbol,activityType,date,quantity,unitPrice,currency,amount\n"
                           "ZZ00NORD0002,SPLIT,2026-03-02,,,EUR,0.3333333333\nZZ00NORD0002,SPLIT,2026-03-02,,,EUR,1.4142\n")[0]
    assert (zusammen.buchung["verh_z"], zusammen.buchung["verh_n"]) == (1, 3) and krumm.buchung is None


def test_kaufsteuer_zaehlt_zum_netto_und_riesenwerte_nicht_lesbar():
    kopf = "symbol,activityType,date,quantity,unitPrice,currency,fee,tax,amount\n"
    kauf, verkauf, riesig = lies(kopf + "ZZ00NORD0002,BUY,2026-03-02,10,10,EUR,1,5,\nZZ00NORD0002,SELL,2026-03-03,10,10,EUR,1,5,\n"
                                 f"ZZ00NORD0002,BUY,2026-03-04,{'9' * 20},{'9' * 20},EUR,,,\n")[0]
    assert (kauf.buchung["netto"], verkauf.buchung["netto"]) == (106.0, 94.0)
    assert riesig.buchung is None and riesig.grund   # Überlauf beim Rechnen: nicht lesbar, nie Fehler 500

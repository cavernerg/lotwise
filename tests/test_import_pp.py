"""Portfolio-Performance-CSV: eigene Exporte (Depot- und Kontoumsätze) und echte PP-Exporte deutsch und englisch.
Format der echten Exporte laut portfolio-performance/portfolio, CSVExporter.java: Datum ISO mit Uhrzeit, Typ als Bezeichnung der
Sprache, Wert mit Tausendertrenner und Vorzeichen (Abgänge und Belastungen negativ), Trenner der Sprache (; bzw. ,)."""
import pytest

from lotwise.ausgabe import export_pp
from lotwise.einlesen import datei_gemeinsam as g, datei_pp as pp
from tests.muster import depot as m


def lies(text, format=None, optionen=None):
    kopf, daten = g.tabelle(text)
    return pp.zeilen(kopf, daten, format or pp.erkennt(kopf, daten), optionen)


@pytest.fixture(scope="module")
def muster():
    c = m.bauen(":memory:")
    yield c
    c.close()


def test_eigener_depotexport(muster):
    text = export_pp.depot_csv(muster).inhalt.decode("utf-8-sig")
    kopf, daten = g.tabelle(text)
    assert pp.erkennt(kopf, daten) == "pp-depot"
    zeilen, fragen = lies(text)
    assert fragen == [] and all(z.grund is None for z in zeilen), [z.grund for z in zeilen if z.grund]
    arten = [z.buchung["art"] for z in zeilen]
    assert {"kauf", "verkauf", "einlieferung", "wahldividende", "bezug", "knockout"} <= set(arten) and "abspaltung" not in arten
    assert all(z.heutig for z in zeilen) and all(z.depot == "Eigenes Depot" for z in zeilen)
    erster = zeilen[0]
    assert erster.buchung == {"art": "einlieferung", "datum": "2016-01-04", "stueck": 10000.0, "einheit": "prozent", "einstand_quelle": "nennwert",
                              "netto": 10000.0,
                              "notiz": "Bestand vor Beginn der Unterlagen, Einstand = Nennwert angenommen"}
    offen = next(z for z in zeilen if z.kennung["isin"] == "ZZ00LIND0009" and z.buchung["art"] == "einlieferung")
    assert "netto" not in offen.buchung and any("Kaufpreis fehlt" in h for h in offen.hinweise)
    abspaltung = next(z for z in zeilen if z.kennung["isin"] == "ZZ00MOEN0006" and z.buchung["datum"] == "2021-04-19")
    assert abspaltung.buchung["art"] == "einlieferung" and any("Abspaltung" in h for h in abspaltung.hinweise)
    kauf = next(z for z in zeilen if z.buchung["datum"] == "2016-02-10")
    assert kauf.buchung == {"art": "kauf", "datum": "2016-02-10", "zeit": "10:12:00", "stueck": 40.0, "netto": 1657.9, "gebuehren": 9.9,
                            "einstand_quelle": "abrechnung"}


def test_eigener_kontoexport(muster):
    text = export_pp.konto_csv(muster).inhalt.decode("utf-8-sig")
    kopf, daten = g.tabelle(text)
    assert pp.erkennt(kopf, daten) == "pp-konto"
    zeilen, _ = lies(text)
    assert all(z.grund is None for z in zeilen), [z.grund for z in zeilen if z.grund]
    arten = {z.buchung["art"] for z in zeilen}
    assert {"dividende", "ausschuettung", "kupon", "vorabpauschale", "thesaurierung", "bezugsrecht", "gebuehr", "steuer"} <= arten
    entgelt = next(z for z in zeilen if z.buchung["art"] == "gebuehr")
    assert entgelt.buchung["netto"] == -45.0 and entgelt.buchung["unterart"] == "depotentgelt" and not entgelt.kennung
    erst = next(z for z in zeilen if z.buchung["art"] == "steuer")
    assert erst.buchung["netto"] == 12.34 and erst.buchung["unterart"] == "quellensteuer_erstattung"
    thes = next(z for z in zeilen if z.buchung["art"] == "thesaurierung")
    assert (thes.buchung["brutto"], thes.buchung["steuern"], thes.buchung["netto"]) == (0.0, 3.1, -3.1)
    bzr = next(z for z in zeilen if z.buchung["art"] == "bezugsrecht" and z.buchung["netto"] < 0)
    assert bzr.buchung["netto"] == -7.4 and any("gehört zu" in h for h in bzr.hinweise)
    div = next(z for z in zeilen if z.buchung["art"] == "dividende")
    assert div.buchung["brutto"] == round(div.buchung["netto"] + div.buchung["steuern"], 2)


ECHT_DE = """Datum;Typ;Wert;Buchungswährung;Bruttobetrag;Währung Bruttobetrag;Wechselkurs;Gebühren;Steuern;Stück;ISIN;WKN;Ticker-Symbol;Wertpapiername;Notiz
2024-03-12T10:31;Kauf;1.029,90;EUR;;;;9,90;;40;ZZ00NORD0002;ZZ0002;NORD.MU;Nordlicht Energie AG;
2024-05-02T00:00;Verkauf;-1.210,10;EUR;;;;9,90;30,00;50;ZZ00NORD0002;ZZ0002;NORD.MU;Nordlicht Energie AG;Teilverkauf
2024-06-03T00:00;Einlieferung;500,00;EUR;;;;;;10;ZZ00WELT0001;;;Weltaktien ETF (Beispiel);
2024-06-04T00:00;Umbuchung (Eingang);500,00;EUR;;;;;;10;ZZ00WELT0001;;;Weltaktien ETF (Beispiel);
"""
ECHT_KONTO_EN = """Date,Type,Value,Transaction Currency,Gross Amount,Currency Gross Amount,Exchange Rate,Fees,Taxes,Shares,ISIN,WKN,Ticker Symbol,Security Name,Note
2024-03-12T10:31,Buy,"-1,029.90",EUR,,,,9.90,,40,ZZ00NORD0002,,,Nordlicht Energie AG,
2024-05-27T00:00,Dividend,51.56,EUR,,,,,18.44,,ZZ00NORD0002,,,Nordlicht Energie AG,
2024-06-30T00:00,Fees,-45.00,EUR,,,,,,,,,,,
2024-06-30T00:00,Taxes,-3.10,EUR,,,,,,,ZZ00HAFN0011,,,Hafen Kapital Fonds,
2024-07-01T00:00,Deposit,"2,000.00",EUR,,,,,,,,,,,
2024-07-02T00:00,Tax Refund,12.34,EUR,,,,,,,,,,,
2024-07-03T00:00,Interest,1.00,EUR,,,,,,,,,,,
2024-07-04T00:00,Taxes,-1.00,EUR,,,,,,,,,,,
"""


def test_echter_pp_export_depot_deutsch():
    kopf, daten = g.tabelle(ECHT_DE)
    assert pp.erkennt(kopf, daten) == "pp-depot"
    kauf, verkauf, ein, umb = lies(ECHT_DE)[0]
    assert kauf.buchung == {"art": "kauf", "datum": "2024-03-12", "zeit": "10:31:00", "stueck": 40.0, "netto": 1029.9, "gebuehren": 9.9}
    assert kauf.kennung == {"isin": "ZZ00NORD0002", "wkn": "ZZ0002", "symbol": "NORD.MU", "name": "Nordlicht Energie AG"}
    assert verkauf.buchung == {"art": "verkauf", "datum": "2024-05-02", "stueck": 50.0, "netto": 1210.1,
                               "gebuehren": 9.9, "steuern": 30.0, "notiz": "Teilverkauf"}
    assert ein.buchung["art"] == "einlieferung" and ein.buchung["netto"] == 500.0
    assert umb.buchung is None and "Übertrag zwischen Depots" in umb.grund
    assert "zeit" not in verkauf.buchung   # PP schreibt 00:00, wenn keine Uhrzeit bekannt ist


def test_echter_pp_export_konto_englisch():
    kopf, daten = g.tabelle(ECHT_KONTO_EN)
    assert pp.erkennt(kopf, daten) == "pp-konto"
    kauf, div, geb, steuer, einlage, erst, zins, steuer2 = lies(ECHT_KONTO_EN)[0]
    assert kauf.buchung is None and "Depotumsätze" in kauf.grund and kauf.uebersprungen
    assert div.buchung == {"art": "dividende", "datum": "2024-05-27", "netto": 51.56, "steuern": 18.44, "brutto": 70.0}
    assert geb.buchung["netto"] == -45.0 and geb.buchung["unterart"] == "depotentgelt" and geb.hinweise
    assert steuer.buchung == {"art": "steuer", "datum": "2024-06-30", "netto": -3.1}
    assert einlage.buchung is None and not einlage.uebersprungen and einlage.konto["art"] == "einzahlung" and einlage.konto["waehrung"] == "EUR"
    assert zins.uebersprungen and not steuer2.uebersprungen
    assert erst.buchung["unterart"] == "steuererstattung_sonst"
    assert zins.buchung is None and steuer2.buchung is None


def test_fremdwaehrung_wird_nicht_umgerechnet():
    text = ECHT_DE.replace("1.029,90;EUR", "1.029,90;USD")
    assert "Währung" in lies(text)[0][0].grund


def test_nur_kaeufe_und_verkaeufe_entscheidet_das_vorzeichen():
    text = "\n".join(ECHT_DE.splitlines()[:3]) + "\n"
    assert pp.erkennt(*g.tabelle(text)) == "pp-depot"
    konto = "\n".join(ECHT_KONTO_EN.splitlines()[:2]) + "\n"
    assert pp.erkennt(*g.tabelle(konto)) == "pp-konto"


def test_mehrdeutiger_wert_in_echter_datei_ohne_hinweis():
    text = ECHT_DE.splitlines()[0] + "\n2024-03-12T10:31;Kauf;1.029;EUR;;;;;;40;ZZ00NORD0002;;;Nordlicht;\n"
    zeilen, fragen = lies(text)
    assert zeilen[0].frage == "dezimal" and fragen[0]["frage"] == "dezimal"
    assert lies(text, optionen={"dezimal": "komma"})[0][0].buchung["netto"] == 1029.0


def test_vorzeichen_wird_geprueft():
    """Echte PP-Exporte: Kauf und Einlieferung positiv, Verkauf und Auslieferung negativ; eigene Exporte ohne Vorzeichen."""
    echt = ECHT_DE.splitlines()[0] + "\n2024-03-12T10:31;Kauf;-1.029,90;EUR;;;;;;40;ZZ00NORD0002;;;N;\n" \
        "2024-03-13T10:31;Verkauf;1.029,90;EUR;;;;;;40;ZZ00NORD0002;;;N;\n2024-03-14T10:31;Kauf;1.029,90;EUR;;;;-9,90;;40;ZZ00NORD0002;;;N;\n"
    kauf, verkauf, gebuehr = lies(echt, format="pp-depot")[0]
    assert "Vorzeichen" in kauf.grund and "Vorzeichen" in verkauf.grund and gebuehr.spalte == "Gebühren"
    eigen = "Datum;Uhrzeit;ISIN;WKN;Wertpapiername;Wert;Buchungswährung;Gebühren;Steuern;Wechselkurs;Stück;Typ;Notiz;Depot\n" \
            "2024-03-12;;ZZ00NORD0002;;N;-10,00;EUR;0,00;0,00;;1;Verkauf;;D\n"
    assert "Vorzeichen" in lies(eigen)[0][0].grund

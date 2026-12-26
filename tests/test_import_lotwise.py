"""Lotwise-CSV: eigenes Format für alle Buchungsarten, Spalten deutsch und englisch, Vorlage und verlustarmer Export."""
import csv
import io

import pytest

from lotwise import db
from lotwise.ausgabe import vorlage_lotwise as v
from lotwise.einlesen import datei_gemeinsam as g, datei_lotwise as lw
from lotwise.kern import buchen
from lotwise.kern.ableitung import _buchungen
from lotwise.kern.regeln import REGELN
from tests.muster import depot as m


def lies(text, optionen=None):
    kopf, daten = g.tabelle(text)
    return lw.zeilen(kopf, daten, optionen)


def test_nur_pflichtspalten_deutsch():
    zeilen, fragen = lies("Datum;Art;ISIN;Stück;Betrag\n02.03.2026;Kauf;ZZ00WELT0001;10;1.080,50\n"
                          "2026-03-05;Dividende;ZZ00WELT0001;;12,34\n")
    assert fragen == [] and [z.grund for z in zeilen] == [None, None]
    a, b = zeilen
    assert a.buchung == {"art": "kauf", "datum": "2026-03-02", "stueck": 10.0, "netto": 1080.5}
    assert a.kennung["isin"] == "ZZ00WELT0001" and not a.heutig
    assert b.buchung == {"art": "dividende", "datum": "2026-03-05", "netto": 12.34}


def test_englisch_mit_wkn_und_kurs_statt_betrag():
    zeilen, _ = lies("date,type,wkn,shares,price,fees,account,name\n2026-03-02,buy,ZZ0001,10,20.5,1.5,Main,Muster AG\n"
                     "2026-03-09,sell,ZZ0001,4,25,1,Main,Muster AG\n")
    kauf, verkauf = zeilen
    assert kauf.buchung == {"art": "kauf", "datum": "2026-03-02", "stueck": 10.0, "kurs": 20.5, "gebuehren": 1.5}
    hin = lw.ergaenzen(kauf.buchung, {"waehrung": "EUR"}, {})   # Netto aus dem Kurs erst mit dem Papier (Einheit, Währung)
    assert kauf.buchung == {"art": "kauf", "datum": "2026-03-02", "stueck": 10.0, "kurs": 20.5, "gebuehren": 1.5, "brutto": 205.0,
                            "netto": 206.5}
    lw.ergaenzen(verkauf.buchung, None, {})
    assert verkauf.buchung["netto"] == 99.0 and verkauf.buchung["brutto"] == 100.0
    assert kauf.kennung == {"wkn": "ZZ0001", "name": "Muster AG"} and kauf.depot == "Main"
    assert any("Stück × Kurs" in h for h in hin)


def test_kurs_in_fremdwaehrung_braucht_devisenkurs():
    zeilen, _ = lies("Datum;Art;ISIN;Stück;Kurs;Währung;Devisenkurs\n2026-03-02;kauf;ZZ00POLA0004;10;60;USD;\n"
                     "2026-03-02;kauf;ZZ00POLA0004;10;60;USD;1,2\n")
    with pytest.raises(g.Unlesbar) as e:
        lw.ergaenzen(zeilen[0].buchung, {"waehrung": "USD"}, {})
    assert e.value.spalte == "Devisenkurs"
    lw.ergaenzen(zeilen[1].buchung, {"waehrung": "USD"}, {})
    assert zeilen[1].buchung["netto"] == 500.0 and zeilen[1].buchung["kurs_waehrung"] == "USD"


K = "Datum;Art;ISIN;Stück;Kurs;Währung;Devisenkurs;Einheit;Betrag;Gebühren;Steuern;Stückzinsen\n"


def ergaenzt(zeile, papier=None, optionen=None):
    z = lies(K + zeile + "\n")[0][0]
    assert z.grund is None, z.grund
    lw.ergaenzen(z.buchung, papier, optionen or {})
    return z.buchung


def frage(zeile, papier=None, optionen=None):
    with pytest.raises(g.Unlesbar) as e:
        ergaenzt(zeile, papier, optionen)
    return e.value.frage


def test_anleihe_ohne_einheit_wird_gefragt():
    assert frage("2026-03-02;kauf;ZZ00ANLE0008;10000;98,5;;;;;;;", {"art": "Anleihe", "waehrung": "EUR"}) == "einheit"
    assert frage("2026-03-02;kauf;ZZ00ANLE0008;10000;98,5;;;;;;;", {"waehrung": "EUR"}) == "einheit"   # Kurs um 100
    b = ergaenzt("2026-03-02;kauf;ZZ00ANLE0008;10000;98,5;;;;;;;7,5", {"waehrung": "EUR"}, {"einheit": "prozent"})
    assert (b["einheit"], b["brutto"], b["netto"]) == ("prozent", 9850.0, 9857.5)   # Prozent vom Nennwert, Stückzinsen dazu


def test_betrag_passt_nicht_zum_kurs_wird_gefragt():
    # kleine Abweichung (0,6 %): Frage; mit der Antwort gilt der Betrag
    assert frage("2026-03-02;kauf;ZZ00NORD0002;10;25;;;;251,50;;;", {"waehrung": "EUR"}) == "betrag_kurs"
    assert ergaenzt("2026-03-02;kauf;ZZ00NORD0002;10;25;;;;251,50;;;", {"waehrung": "EUR"}, {"betrag_kurs": "betrag"})["netto"] == 251.5
    # über 1 % (1,6 % und das Zehnfache): nie per Antwort, die Zeile ist nicht lesbar mit Grund
    for betrag in ("254", "2500"):
        with pytest.raises(g.Unlesbar) as e:
            ergaenzt(f"2026-03-02;kauf;ZZ00NORD0002;10;25;;;;{betrag};;;", {"waehrung": "EUR"}, {"betrag_kurs": "betrag"})
        assert e.value.frage is None and "1 %" in e.value.grund
    assert ergaenzt("2026-03-02;kauf;ZZ00NORD0002;10;25;;;;254,90;4,90;;", {"waehrung": "EUR"})["netto"] == 254.9
    # Kurs in USD, Betrag ohne Devisenkurs: ist der Betrag in Euro?
    assert frage("2026-03-02;kauf;ZZ00NORD0002;10;100;USD;;;1000;;;", {"waehrung": "USD"}) == "betrag_kurs"


def test_errechneter_oder_eigener_betrag():
    z, eur = "2026-03-02;kauf;ZZ00NORD0002;10;25;;;;256,40;4,90;;", {"waehrung": "EUR"}
    with pytest.raises(g.Unlesbar) as e:
        ergaenzt(z, eur)
    assert e.value.betraege == {"betrag": "256.40", "errechnet": "254.90"}               # mit den Gebühren der Zeile
    b = ergaenzt(z, eur, {"betrag_kurs": "errechnet"})
    assert (b["netto"], b["brutto"]) == (254.9, 250.0)
    zeile = lies(K + z + "\n")[0][0]
    lw.ergaenzen(zeile.buchung, eur, {"betraege": {"2": 255.9}, "betrag_kurs": "betrag"}, 2)
    assert zeile.buchung["netto"] == 255.9
    with pytest.raises(g.Unlesbar) as e:                                                  # der eigene Betrag hat dieselbe Grenze
        lw.ergaenzen(lies(K + z + "\n")[0][0].buchung, eur, {"betraege": {"2": 2559}}, 2)
    assert e.value.frage == "betrag_kurs" and "1 %" in e.value.grund
    # ohne Devisenkurs lässt sich nichts errechnen: nur der Betrag der Datei oder ein eigener
    fremd = "2026-03-02;kauf;ZZ00NORD0002;10;100;USD;;;1000;;;"
    with pytest.raises(g.Unlesbar) as e:
        ergaenzt(fremd, {"waehrung": "USD"}, {"betrag_kurs": "errechnet"})
    assert e.value.betraege["errechnet"] is None
    zeile = lies(K + fremd + "\n")[0][0]
    lw.ergaenzen(zeile.buchung, {"waehrung": "USD"}, {"betraege": {"2": 920}}, 2)
    assert zeile.buchung["netto"] == 920


def test_waehrung_des_kurses_wird_gefragt():
    assert frage("2026-03-02;kauf;ZZ00USDP0009;10;100;;;;;;;", {"waehrung": "USD"}) == "waehrung"
    assert frage("2026-03-02;kauf;ZZ00NORD0002;10;100;;1,25;;;;;", {"waehrung": "EUR"}) == "waehrung"
    b = ergaenzt("2026-03-02;kauf;ZZ00USDP0009;10;100;;1,25;;;;;", {"waehrung": "USD"}, {"waehrung": "papier"})
    assert (b["kurs_waehrung"], b["netto"]) == ("USD", 800.0)


def test_negative_gebuehren_und_steuern_bei_kauf_nicht_lesbar():
    zeilen, _ = lies(K + "2026-03-02;kauf;ZZ00NORD0002;10;25;;;;;-4,90;;\n2026-03-02;verkauf;ZZ00NORD0002;10;25;;;;;;-3;\n"
                         "2026-02-05;thesaurierung;ZZ00NORD0002;;;;;;3;;-3;\n")
    assert zeilen[0].spalte == "Gebühren" and zeilen[1].spalte == "Steuern" and zeilen[2].grund is None   # Erstattung bei Ertrag erlaubt


def test_split_mit_verhaeltnis_und_umtausch_mit_gegenpapier():
    zeilen, _ = lies("Datum;Art;ISIN;Verhältnis;Gegenpapier\n2026-03-02;split;ZZ00NORD0002;2 für 1;\n"
                     "2026-03-03;kennungswechsel;ZZ00NEU00001;1:3;ZZ00NORD0002\n")
    assert zeilen[0].buchung == {"art": "split", "datum": "2026-03-02", "verh_z": 2, "verh_n": 1}
    assert zeilen[1].buchung["verh_z"] == 1 and zeilen[1].buchung["verh_n"] == 3 and zeilen[1].gegen == {"isin": "ZZ00NORD0002"}


def test_fehler_nennen_spalte_und_grund():
    zeilen, _ = lies("Datum;Art;ISIN;Stück;Betrag\n2026-03-02;Kaufen;ZZ00WELT0001;10;5\n2026-03-02;kauf;;10;5\n"
                     "gestern;kauf;ZZ00WELT0001;10;5\n2026-03-02;kauf;ZZ00WELT0001;zehn;5\n")
    assert [(z.spalte, bool(z.grund)) for z in zeilen] == [("Art", True), ("ISIN", True), ("Datum", True), ("Stück", True)]


def test_mehrdeutig_wird_gefragt_und_mit_antwort_gelesen():
    text = "Datum;Art;ISIN;Stück;Betrag\n03/04/2026;kauf;ZZ00WELT0001;1.080;5000\n"
    zeilen, fragen = lies(text)
    assert zeilen[0].buchung is None and {f["frage"] for f in fragen} == {"datum"}
    zeilen, fragen = lies(text, {"datum": "tag_monat"})
    assert zeilen[0].frage == "dezimal" and [f["frage"] for f in fragen] == ["dezimal"] and fragen[0]["beispiel"] == "1.080"
    zeilen, fragen = lies(text, {"datum": "tag_monat", "dezimal": "komma"})
    assert fragen == [] and zeilen[0].buchung["stueck"] == 1080.0 and zeilen[0].buchung["datum"] == "2026-04-03"


def test_eindeutiger_wert_der_datei_entscheidet():
    zeilen, fragen = lies("Datum;Art;ISIN;Stück;Betrag\n2026-03-02;kauf;ZZ00WELT0001;1.080;5.000,10\n")
    assert fragen == [] and zeilen[0].buchung["stueck"] == 1080.0


def test_beleg_erwartet_einheit_einstandsquelle():
    zeilen, _ = lies("date;type;isin;shares;amount;unit;cost_basis_source;receipt_expected;date_from\n"
                     "2016-01-04;delivery_in;ZZ00KUPF0007;10000;10000;percent;nominal;no;2015-12-01\n")
    b = zeilen[0].buchung
    assert (b["art"], b["einheit"], b["einstand_quelle"], b["beleg_erwartet"], b["datum_von"]) == \
        ("einlieferung", "prozent", "nennwert", False, "2015-12-01")


# --- Vorlage ---

@pytest.mark.parametrize("sprache,trenner", [("de", ";"), ("en", ",")])
def test_vorlage_je_art_eine_beispielzeile_fuer_excel(sprache, trenner):
    roh = v.vorlage(sprache)
    assert roh.startswith(b"\xef\xbb\xbf")                      # BOM: Excel erkennt UTF-8
    text = roh.decode("utf-8-sig")
    assert all(not z.startswith("sep=") for z in text.splitlines())   # sep= ließe Excel die BOM ignorieren
    zeilen_csv = list(csv.reader(io.StringIO(text), delimiter=trenner))
    assert zeilen_csv[0][0].startswith("#") and len(zeilen_csv[0]) == 1   # Erklärung steht in einer Zelle
    zeilen, fragen = lies(text)
    assert fragen == [] and all(z.uebersprungen and "Beispiel" in z.grund for z in zeilen)   # an der Kennung erkannt
    zeilen, fragen = lies(text.replace(" [lotwise beispiel]", ""))
    assert fragen == [] and all(z.grund is None for z in zeilen), [(z.nr, z.grund) for z in zeilen if z.grund]
    assert {(z.buchung or z.konto)["art"] for z in zeilen} == set(REGELN) | set(lw.BANKKONTO)
    assert all(z.kennung.get("isin", "ZZ99").startswith("ZZ99") for z in zeilen)
    # dezimal: Deutsch mit Komma, Englisch mit Punkt; Verhältnis nie als Uhrzeit lesbar
    k = next(i for i, r in enumerate(zeilen_csv) if not r[0].startswith("#"))
    spalte = next(i for i, x in enumerate(zeilen_csv[k]) if x in ("Verhältnis", "ratio"))
    assert ":" not in "".join(r[spalte] for r in zeilen_csv[k + 1:] if len(r) > spalte)
    betrag = next(i for i, x in enumerate(zeilen_csv[k]) if x in ("Betrag", "amount"))
    assert any(("," if sprache == "de" else ".") in r[betrag] for r in zeilen_csv[k + 1:])


def test_vorlage_zeilen_sind_gueltige_buchungen(tmp_path):
    con = m.leere_db(tmp_path / "d.sqlite")
    zeilen, _ = lies(v.vorlage("de").decode("utf-8-sig").replace(" [lotwise beispiel]", ""))
    for isin in {i for z in zeilen for i in (z.kennung.get("isin"), (z.gegen or {}).get("isin")) if i}:
        m.papier(con, isin)
    assert [(z.konto["art"], z.konto["betrag_kw"], z.konto["name"], z.konto["waehrung"]) for z in zeilen if z.konto] == [
        ("einzahlung", 50000, "Mein Bankkonto", "EUR"), ("auszahlung", 20000, "Mein Bankkonto", "EUR")]
    for z in (z for z in zeilen if z.buchung):
        b = {**z.buchung, "quelle": "datei"}
        if "isin" in z.kennung:
            b["isin"] = z.kennung["isin"]
        if z.gegen:
            b["gegen_isin"] = z.gegen["isin"]
        lw.ergaenzen(b, {"waehrung": "EUR"}, {})
        _, fehler = buchen.aus_api(con, b)
        assert not fehler, (z.buchung["art"], fehler)


# --- Export verlustarm ---

@pytest.fixture(scope="module")
def muster():
    c = m.bauen(":memory:")
    yield c
    c.close()


VERGLEICH = ("art", "datum", "zeit", "ex_tag", "datum_von", "datum_bis", "stueck", "einheit", "kurs", "kurs_waehrung", "devisenkurs",
             "brutto", "stueckzinsen", "gebuehren", "steuern", "netto", "betrag_fw_brutto", "betrag_fw_netto", "waehrung_fw", "fx_quelle",
             "einstand_quelle", "unterart", "verh_z", "verh_n", "gegen_isin", "beleg_erwartet", "notiz", "isin")


@pytest.mark.parametrize("sprache", ["de", "en"])
def test_export_und_zurueck_je_feld_gleich(muster, sprache):
    e = v.export(muster, sprache)
    zeilen, fragen = lies(e.inhalt.decode("utf-8-sig"))
    assert fragen == [] and all(z.grund is None for z in zeilen)
    erwartet = [buchen.als_api(muster, b["id"]) for b in sorted(_buchungen(muster)[0], key=lambda b: (b["datum"], b["zeit"] or "", b["id"]))]
    assert len(zeilen) == len(erwartet)
    for z, b in zip(zeilen, erwartet):
        neu = {**z.buchung, "isin": z.kennung.get("isin"), "gegen_isin": (z.gegen or {}).get("isin")}
        neu.setdefault("beleg_erwartet", True)
        neu.setdefault("einheit", "stueck")
        for f in ("gebuehren", "steuern", "stueckzinsen"):
            neu.setdefault(f, 0.0)
        assert {k: neu.get(k) for k in VERGLEICH} == {k: b[k] for k in VERGLEICH}, b["id"]
        assert z.depot == "Eigenes Depot"
    assert any("gehört zu" in h for h in e.hinweise)


def test_export_formelschutz(tmp_path):
    con = m.leere_db(tmp_path / "d.sqlite")
    m.papier(con, "ZZ00WELT0001", "=HYPERLINK(\"x\")")
    buchen.anlegen(con, {"art": "kauf", "isin": "ZZ00WELT0001", "datum": "2026-03-02", "stueck": 1, "netto": 10, "notiz": "@SUMME(1)"})
    buchen.anlegen(con, {"art": "kauf", "isin": "ZZ00WELT0001", "datum": "2026-03-03", "stueck": 1, "netto": 10, "notiz": "'=1+1"})
    text = v.export(con, "de").inhalt.decode("utf-8-sig")
    assert "'=HYPERLINK" in text and "'@SUMME" in text
    zeilen, _ = lies(text)
    assert zeilen[0].buchung["notiz"] == "@SUMME(1)" and zeilen[0].kennung["name"] == '=HYPERLINK("x")'
    assert zeilen[1].buchung["notiz"] == "'=1+1"   # Text, der schon mit ' vor einem Formelzeichen beginnt, bleibt genau so
    assert db.datenstand(con) == 2


def test_beispiel_der_rueckfrage_nennt_den_ganzen_betrag():
    """Das Beispiel steht als Wert auf dem Knopf: große Zahlen dürfen darin nicht gerundet sein (nicht „12345.7“ oder „1e+06“)."""
    with pytest.raises(g.Unlesbar) as e:
        ergaenzt("2026-03-02;kauf;ZZ00NORD0002;1000;12,3;;;;12345,67;;;", {"waehrung": "EUR"})
    assert (e.value.frage, e.value.beispiel) == ("betrag_kurs", "12345.67")
    with pytest.raises(g.Unlesbar) as e:
        ergaenzt("2026-03-02;kauf;ZZ00ANLE0008;1000000;98,5;;;;;;;", {"art": "Anleihe", "waehrung": "EUR"})
    assert (e.value.frage, e.value.beispiel) == ("einheit", "1000000 zu 98.5")

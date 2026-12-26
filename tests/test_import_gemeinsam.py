"""Gemeinsames Lesen von Importdateien: Zeichensatz, Trennzeichen, Zahlen- und Datumsformat, ZIP.
Mehrdeutiges wird nie geraten, sondern als Frage zurückgegeben."""
import hashlib
import io
import zipfile
from decimal import Decimal

import pytest

from lotwise.einlesen import datei_gemeinsam as g


# --- Zeichensatz ---

@pytest.mark.parametrize("roh", ["Stück;Gebühr\n".encode("utf-8"), "﻿Stück;Gebühr\n".encode("utf-8"),
                                 "Stück;Gebühr\n".encode("cp1252")])
def test_zeichensatz_utf8_bom_und_windows(roh):
    assert g.entschluesseln(roh) == "Stück;Gebühr\n"


def test_zeichensatz_unbekannt():
    with pytest.raises(g.Unlesbar):
        g.entschluesseln(b"\x81\x8d\x8f\x90")


# --- Tabelle ---

@pytest.mark.parametrize("trenner", [";", ",", "\t"])
def test_trennzeichen_erkannt(trenner):
    text = trenner.join(["Datum", "Art", "Notiz"]) + "\n" + trenner.join(["2026-03-02", "kauf", '"a; b, c"']) + "\n"
    kopf, zeilen = g.tabelle(text)
    assert kopf == ["Datum", "Art", "Notiz"]
    assert zeilen == [(2, ["2026-03-02", "kauf", "a; b, c"])]


def test_sep_zeile_kommentare_und_leere_zeilen():
    text = "sep=;\n# Erklärung; mit Trenner\nDatum;Art\n\n;\n2026-03-02;kauf\n# noch ein Kommentar\n2026-03-03;verkauf\n"
    kopf, zeilen = g.tabelle(text)
    assert kopf == ["Datum", "Art"]
    assert [nr for nr, _ in zeilen] == [6, 7, 8]   # Datenzeilen mit # vorn bleiben (sie werden „übersprungen“ gezählt)


def test_zeilennummer_bei_mehrzeiliger_zelle():
    kopf, zeilen = g.tabelle('A;B\n1;"x\ny"\n2;z\n')
    assert [nr for nr, _ in zeilen] == [2, 4]


def test_zu_viele_zeilen(monkeypatch):
    monkeypatch.setattr(g, "MAX_ZEILEN", 3)
    with pytest.raises(g.Unlesbar):
        g.tabelle("A\n" + "1\n" * 4)


@pytest.mark.parametrize("text,zeile", [('A;B\n1;"x\n2;y\n3;z\n', 2), ('A;B\n1;2\n3;"x"y\n', 3)])
def test_offenes_anfuehrungszeichen_lehnt_die_datei_ab(text, zeile):
    with pytest.raises(g.Unlesbar) as e:
        g.tabelle(text)
    assert f"Zeile {zeile}" in e.value.grund


def test_riesige_zelle_und_zu_viele_spalten():
    with pytest.raises(g.Unlesbar):
        g.tabelle("A;B\n1;" + "x" * 200_000 + "\n")
    with pytest.raises(g.Unlesbar):
        g.tabelle(";".join(f"S{i}" for i in range(g.MAX_SPALTEN + 1)) + "\n1\n")


def test_leere_datei():
    with pytest.raises(g.Unlesbar):
        g.tabelle("\n\n")


def test_spalten_deutsch_und_englisch():
    aliase = {"datum": ("datum", "date"), "stueck": ("stück", "shares"), "notiz": ("notiz", "note")}
    assert g.spalten(["Date", " Shares ", "Unbekannt"], aliase) == {"datum": 0, "stueck": 1}
    assert g.spalten(["DATUM", "Stück", "Notiz", "Notiz"], aliase) == {"datum": 0, "stueck": 1, "notiz": 2}


def test_formelschutz_wird_zurueckgenommen():
    assert g.zelle("'=SUMME(A1)") == "=SUMME(A1)"
    assert g.zelle("'-x") == "-x"
    assert g.zelle("'normal") == "'normal"
    assert g.zelle("  frei  ") == "frei"


# --- Zahlen ---

@pytest.mark.parametrize("text,wert", [("1.080,50", "1080.50"), ("1080,50", "1080.50"), ("1,080.50", "1080.50"), ("1080.50", "1080.50"),
                                       ("12,5", "12.5"), ("0.125", "0.125"), ("1.234.567", "1234567"), ("1,234,567", "1234567"),
                                       ("-45,00", "-45.00"), ("1 080,50", "1080.50"), ("42", "42"), ("+3", "3")])
def test_zahl_eindeutig(text, wert):
    assert g.zahl(text, None) == Decimal(wert)


@pytest.mark.parametrize("text", ["1.080", "12,500", "999.999"])
def test_zahl_mehrdeutig_wird_gefragt(text):
    with pytest.raises(g.Unlesbar) as e:
        g.zahl(text, None)
    assert e.value.frage == "dezimal"
    assert g.zahl(text, "komma") == Decimal(text.replace(".", "").replace(",", "."))
    assert g.zahl(text, "punkt") == Decimal(text.replace(",", ""))


@pytest.mark.parametrize("text,dezimal", [("12.5", "komma"), ("12,5", "punkt"), ("1.23.4", None), ("abc", None), ("1e5", None),
                                          ("1,2,3", "komma"), ("12 34", None), ("1 0", "komma"), ("١٢", None), ("²", None),
                                          ("9" * 31, None)])
def test_zahl_falsch(text, dezimal):
    with pytest.raises(g.Unlesbar):
        g.zahl(text, dezimal)


def test_zahl_leer():
    assert g.zahl("", None) is None and g.zahl("  ", "komma") is None


def test_dezimalformat_aus_der_datei():
    assert g.dezimal_der_datei(["1.080", "12,50"]) == "komma"
    assert g.dezimal_der_datei(["1,080", "12.50"]) == "punkt"
    assert g.dezimal_der_datei(["1.080", "42"]) is None
    assert g.dezimal_der_datei(["12,5", "12.5"]) is None   # gemischt: nichts ableiten


# --- Datum ---

@pytest.mark.parametrize("text,erwartet", [("2026-03-04", ("2026-03-04", None)), ("2026-03-04T10:31", ("2026-03-04", "10:31:00")),
                                           ("2026-03-04 10:31:05", ("2026-03-04", "10:31:05")), ("04.03.2026", ("2026-03-04", None)),
                                           ("4.3.2026", ("2026-03-04", None)), ("13/04/2026", ("2026-04-13", None)),
                                           ("04/13/2026", ("2026-04-13", None)), ("03/03/2026", ("2026-03-03", None))])
def test_datum_eindeutig(text, erwartet):
    assert g.datum(text, None) == erwartet


def test_datum_mehrdeutig_wird_gefragt():
    with pytest.raises(g.Unlesbar) as e:
        g.datum("03/04/2026", None)
    assert e.value.frage == "datum"
    assert g.datum("03/04/2026", "tag_monat") == ("2026-04-03", None)
    assert g.datum("03/04/2026", "monat_tag") == ("2026-03-04", None)


@pytest.mark.parametrize("text", ["31.02.2026", "2026-13-01", "03/04/26", "gestern", "13/13/2026", "0000-03-02", "1899-12-31",
                                  "٢٠٢٦-٠٣-٠٢"])
def test_datum_falsch(text):
    with pytest.raises(g.Unlesbar):
        g.datum(text, None)


def test_widerspruch_zum_datumsformat_der_datei():
    with pytest.raises(g.Unlesbar):
        g.datum("13/04/2026", "monat_tag")
    with pytest.raises(g.Unlesbar):
        g.datum("04/13/2026", "tag_monat")


def test_ueberzaehlige_zellen_und_rautezeilen():
    aliase = {"datum": ("Datum",), "betrag": ("Betrag",)}
    kopf, daten = g.tabelle("Datum,Betrag\n2026-03-02,1080,50\n2026-03-03,5,\n#2026-03-04,7\n")
    zeilen, _ = g.zeilen_lesen(kopf, daten, aliase, lambda w: g.Zeile(0, buchung={"betrag": w.text("betrag")}))
    a, b, c = zeilen
    assert a.buchung is None and "Komma" in a.grund and not a.uebersprungen
    assert b.buchung == {"betrag": "5"}   # leere überzählige Zelle stört nicht
    assert c.uebersprungen and "#" in c.grund


def test_kennung_der_eigenen_exporte():
    k = g.kennung(folge="fifo", art="bezugsrecht", unterart="Sonder dividende]", offen=True, leer=None)
    assert k == "[lotwise folge=fifo art=bezugsrecht unterart=Sonder%20dividende%5D offen]"
    assert g.kennung_lesen("meine Notiz " + k) == ({"folge": "fifo", "art": "bezugsrecht", "unterart": "Sonder dividende]", "offen": True},
                                                  "meine Notiz")
    assert g.kennung_lesen(k + " danach Text") == ({}, k + " danach Text")   # nur am Ende der Notiz
    assert g.kennung_lesen("verkauf; knockout") == ({}, "verkauf; knockout")   # aus freiem Text wird nie etwas abgeleitet


def test_datumsformat_aus_der_datei():
    assert g.datum_der_datei(["03/04/2026", "13/04/2026"]) == "tag_monat"
    assert g.datum_der_datei(["03/04/2026", "04/13/2026"]) == "monat_tag"
    assert g.datum_der_datei(["03/04/2026", "2026-01-01"]) is None


# --- ZIP ---

def _zip(dateien, methode=zipfile.ZIP_DEFLATED):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", methode) as z:
        for name, daten in dateien:
            z.writestr(name, daten)
    return b.getvalue()


def test_zip_nur_dateinamen_nie_pfade():
    aus = g.zip_dateien(io.BytesIO(_zip([("../../boese.pdf", b"%PDF-1"), ("ordner/a.pdf", b"%PDF-2"), ("ordner/", b"")])))
    assert [(name, holen()) for name, _, holen in aus] == [("boese.pdf", b"%PDF-1"), ("a.pdf", b"%PDF-2")]
    assert [sha for _, sha, _ in aus] == [hashlib.sha256(x).hexdigest() for x in (b"%PDF-1", b"%PDF-2")]


def test_zip_bombe_abgelehnt(monkeypatch):
    monkeypatch.setattr(g, "MAX_ENTPACKT", 1000)
    with pytest.raises(g.Unlesbar):
        g.zip_dateien(io.BytesIO(_zip([("a.pdf", b"\0" * 5000)])))


def test_zip_zu_viele_dateien(monkeypatch):
    monkeypatch.setattr(g, "MAX_ZIP_DATEIEN", 2)
    with pytest.raises(g.Unlesbar):
        g.zip_dateien(io.BytesIO(_zip([(f"{i}.pdf", b"%PDF") for i in range(3)])))


def test_zip_kaputt():
    with pytest.raises(g.Unlesbar):
        g.zip_dateien(io.BytesIO(b"PK\x03\x04kaputt"))


def test_zip_falsche_groessenangabe_wird_nicht_geglaubt(monkeypatch):
    monkeypatch.setattr(g, "MAX_ENTPACKT", 1000)
    roh = bytearray(_zip([("a.pdf", b"\0" * 5000)]))
    # Größe im Zentralverzeichnis und im lokalen Kopf auf 10 Bytes fälschen
    for kopf, versatz in ((b"PK\x01\x02", 24), (b"PK\x03\x04", 22)):
        i = roh.find(kopf)
        roh[i + versatz:i + versatz + 4] = (10).to_bytes(4, "little")
    with pytest.raises(g.Unlesbar):
        g.zip_dateien(io.BytesIO(roh))


@pytest.mark.parametrize("text", [";;;\n;;\n", ",,,\n", "sep=;\n;;;\n", '"";""\n'])
def test_nur_leere_zellen_sind_keine_kopfzeile(text):
    from lotwise.einlesen import stapel
    from lotwise.kern.buchen import Regelverstoss
    with pytest.raises(Regelverstoss) as e:
        stapel.lesen(text.encode())
    assert "Kopfzeile" in str(e.value)

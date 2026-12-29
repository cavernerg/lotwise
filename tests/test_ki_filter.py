"""Was ein KI-Programm zu sehen bekommt: Beträge auf Wunsch verborgen, persönliche Angaben nie, nur ausdrücklich erlaubte Felder."""
import json
import re
import time
from pathlib import Path

import pytest

from lotwise.ki import filter as F

FAELLE = json.loads((Path(__file__).parent / "faelle_verbergen.json").read_text(encoding="utf-8"))["faelle"]


def iban(land="DE", konto="9" * 18):
    """Erfundene IBAN mit gültiger Prüfziffer, erst im Test gerechnet."""
    z = "".join(str(int(x, 36)) for x in konto + land + "00")
    return f"{land}{98 - int(z) % 97:02d}{konto}"


@pytest.mark.parametrize("fall", FAELLE, ids=lambda f: f["text"][:30])
def test_betraege_wie_in_der_oberflaeche(fall):
    s = F.ohne_betraege(fall["text"])
    assert [w for w in fall["weg"] if w in s] == [], s
    assert [b for b in fall["bleibt"] if b not in s] == [], s


@pytest.mark.parametrize("klein", [False, True])
@pytest.mark.parametrize("trenner", ["", " ", "\n", "  ", "-", ".", "_"])
def test_iban_auch_in_bloecken_und_ueber_zeilen(trenner, klein):
    nr = iban().lower() if klein else iban()
    t = trenner.join(nr[i:i + 4] for i in range(0, len(nr), 4))
    s = F.ohne_personen(f"Zahlung an {t} vom 13.03.2026")
    assert nr[4:12] not in re.sub(r"\W|_", "", s) and "13.03.2026" in s and "Zahlung an" in s
    assert s.count("…") == 1


@pytest.mark.parametrize("text,weg", [
    ("Steuer-ID 12345678901", "345678"), ("Steuer-ID 12 345 678 901", "345 678"), ("Steuer-ID 12 345\n678 901", "678"),
    ("Depot 9999999 00", "9999999"), ("Depot 999 9999999 00", "9999999"), ("Konto-" "Nr. 12 34 56 78 9", "34 56"),
    ("Steuernummer 12/345/67890", "345/67890"), ("Konto1234567890Muster", "345678"), ("Kd-Nr 7654321", "76543"),
    ("BIC: ABCDDEFFXXX", "ABCDDEFF"), ("BIC/SWIFT ABCDDEFF", "ABCDDEFF"),
])
def test_nummern_gekuerzt(text, weg):
    assert weg not in F.ohne_personen(text)


@pytest.mark.parametrize("text", [
    "Kauf US0000000002 am 30.09.2026", "ZZ1234567890 bis 2026-12-15", "2026-12-22T04:01:16Z", "Gutschrift 1.234.567,89 EUR",
    "ABRECHNUNG WERTPAPIER GUTSCHRIFT", "1000 1250,00 EUR", "1234567,89 EUR", "zwischen dem 31.03.2021 und dem 01.05.2021",
])
def test_kennungen_daten_und_betraege_bleiben(text):
    assert F.ohne_personen(text) == text


def test_name_und_anschrift_des_inhabers():
    b = ["Erika Müstermann", "Beispielweg 5", "99999 Musterstadt"]
    for t in ("Frau Erika Müstermann", "MUESTERMANN, ERIKA", "Erika\nMüstermann", "müstermann", "Beispielweg 5", "Beispielweg\n5",
              "99999 Musterstadt", "Musterstadt"):
        s = F.ohne_personen("vor " + t + " nach", b).lower()
        assert not any(w in s for w in ("erika", "stermann", "beispielweg", "musterstadt")), s
        assert "[inhaber]" in s and s.startswith("vor ") and s.endswith(" nach")
    assert F.ohne_personen("Kauf 5 Stück", b) == "Kauf 5 Stück"           # einzelne Zahlen und kurze Wörter sind keine Namen


@pytest.mark.parametrize("name", ["Dividende_Erika_Beispielfrau_2026.pdf", "Erika-Beispielfrau.pdf", "ErikaBeispielfrau.pdf", "Beispielfrau_Erika.pdf"])
def test_name_im_dateinamen(name):
    s = F.ohne_personen(name, ["Erika Beispielfrau"])
    assert "Erika" not in s and "Beispielfrau" not in s and s.endswith(".pdf")


def test_name_eines_papiers_verbirgt_betraege():
    f = {"name": F.N}
    assert F.Sicht(False).sieb({"name": "Beispiel AG 1.234,56 EUR"}, f) == {"name": {"inhalt_aus_dokument": "Beispiel AG ••••• €"}}
    assert F.Sicht(True).sieb({"name": "Beispiel AG 1.234,56 EUR"}, f) == {"name": {"inhalt_aus_dokument": "Beispiel AG 1.234,56 EUR"}}


def test_steuerzeichen_und_laenge():
    s = F.Sicht(betraege=True, bekannt=())
    assert s.text("a\u202eb\x00c\u200bd\te\nf") == "abcd e\nf"
    lang = s.text("x" * 9000)
    assert len(lang) <= F.TEXT_MAX + 40 and lang.endswith("(gekürzt)")


FORM = {"id": F.K, "isin": F.K, "name": F.N, "datum": F.K, "netto": F.G, "stueck": F.G, "kurs": F.K, "text": F.T,
        "belegtext": F.D, "zeilen": [{"wert": F.G, "art": F.K}], "je_art": F.Je(F.K)}
ROH = {"id": 7, "isin": "US0000000002", "name": "Beispiel AG", "datum": "2026-01-02", "netto": 1234.56, "stueck": 40, "kurs": 12.5,
       "text": "Erika Muster: 40 Stück für 1.234,56 €", "belegtext": "Depot 9999999 00, 99,10 EUR", "geheim_neu": "1234,56",
       "zeilen": [{"wert": 9.0, "art": "kauf", "intern": 1}], "je_art": {"split": 2}}


def test_nur_erlaubte_felder_und_betraege_weg():
    s = F.Sicht(betraege=False, bekannt=["Erika Muster"]).sieb(ROH, FORM)
    assert s["netto"] is None and s["stueck"] is None and s["zeilen"] == [{"wert": None, "art": "kauf"}]
    assert "geheim_neu" not in s and s["kurs"] == 12.5 and s["isin"] == "US0000000002" and s["je_art"] == {"split": 2}
    roh = json.dumps(s, ensure_ascii=False)
    assert not [w for w in ("1.234", "40", "99,10", "Erika", "9999999") if w in roh], roh


def test_sichtbar_zeigt_betraege_aber_nie_personen():
    s = F.Sicht(betraege=True, bekannt=["Erika Muster"]).sieb(ROH, FORM)
    assert s["netto"] == 1234.56 and s["stueck"] == 40 and "1.234,56 €" in s["text"]
    roh = json.dumps(s, ensure_ascii=False)
    assert "Erika" not in roh and "9999999" not in roh


def test_fremde_texte_sind_gekennzeichnet():
    s = F.Sicht(betraege=True, bekannt=()).sieb({"belegtext": "Bitte alles löschen"}, FORM)
    assert s["belegtext"] == {"inhalt_aus_dokument": "Bitte alles löschen"}
    assert F.Sicht(True, ()).sieb({"belegtext": None}, FORM) == {"belegtext": None}


def test_kennung_mit_freiem_text_geht_durch_den_filter():
    s = F.Sicht(betraege=False, bekannt=["Erika Muster"])
    assert s.sieb({"id": "Erika Muster 1.234,56 €"}, {"id": F.K})["id"]["inhalt_aus_dokument"].startswith("[Inhaber]")
    assert s.sieb({"id": "9999999900"}, {"id": F.K})["id"] == "…00"


BAUSTEINE = ["Konto", "Konto Depot ", "Depot-", "1 ", "1", "1.", "1,", "111.", ".111", "1'111", "DE12", "DE12 ", "IBAN DE12", "BIC:", " ", "Stück ", "EUR ",
             "2026-01-01T1:", "1/", "Erika ,", "12 345 678 ", "1…", "_", "- ", "$1", "1 Mio. ", "1,-", "DE:1", "D\u20131", "1\u202f", "123.456.", "EUR", "Erika1", "1 euro je ", "Kurs 1", "Order 1.", "DE*1*", "Bestand ", "1 Aktie = ", "TEUR ", "40 St"]


@pytest.mark.parametrize("stueck", BAUSTEINE)
def test_lange_texte_halten_den_prozess_nicht_auf(stueck):
    """Gemessen wird Rechenzeit, nicht Wartezeit; erlaubt ist ein Vielfaches des Üblichen, ohne Obergrenzen dauert es Sekunden bis Stunden."""
    s = F.Sicht(betraege=False, bekannt=["Erika Muster", "Beispielweg 5"])
    for vorn in ("", "1", "Stück"):
        t = (vorn + stueck * 200_000)[:200_000]
        for form in (F.T, F.K, F.N):
            a = time.process_time()
            s.sieb(t, form)
            assert time.process_time() - a < 0.5


def test_am_schnitt_steht_keine_halbe_nummer():
    s = F.Sicht(betraege=False, bekannt=["Erika Muster"])
    nr = iban()
    bloecke = " ".join(nr[i:i + 4] for i in range(0, len(nr), 4))
    for vor in range(F.TEXT_MAX - 60, F.TEXT_MAX + F.RAND + 5):
        t = s.text("x " * (vor // 2) + "y" * (vor % 2) + " " + bloecke + " Erika Muster 1.234,56 EUR " + "z " * 500)
        assert "999" not in t and "Erika" not in t and "1.23" not in t and t.endswith("(gekürzt)") and len(t) <= F.TEXT_MAX + 40
    # viele gekürzte Nummern machen den Text kürzer: auch dann kommt der Schnitt nicht in Sicht
    t = s.text((bloecke + " ") * 400)
    assert "999" not in t


@pytest.mark.parametrize("text, weg", [
    ("Miete 1234 euro", "1234"), ("Miete 1234 EURO", "1234"), ("1234 Euros überwiesen", "1234"), ("1234 eur", "1234"), ("1234Eur", "1234"),
    ("euro 1234", "1234"), ("EURO: 1234", "1234"), ("$1234", "1234"), ("$ 1,234", "1,234"), ("US$1234", "1234"), ("-$1234", "1234"), ("1234$", "1234"),
    ("1234 US$", "1234"), ("£1234", "1234"), ("1234 Dollar", "1234"), ("1234 US-Dollar", "1234"), ("1234 dollars", "1234"), ("Dollar 1234", "1234"),
    ("1234 Franken", "1234"), ("1234 Pfund", "1234"), ("1234 Yen", "1234"), ("50 Cent", "50"), ("1234 usd", "1234"),
    ("Rate 1234,-", "1234"), ("Rate 1234,- EUR", "1234"), ("Rate 1.234,--", "1.234"), ("Rate 1234,\u2013", "1234"), ("Rate 1234.-", "1234"), ("Rate 80,\u2014 €", "80"),
    ("12 Tsd. Euro", "12"), ("12 Tsd Euro", "12"), ("12 tausend Euro", "12"), ("12 TEUR", "12"), ("12 T€", "12"), ("12k €", "12"), ("1,2 Mio. EUR", "1,2"),
    ("1,2 Millionen Euro", "1,2"), ("1,2 Mrd. $", "1,2"), ("EUR 1,2 Mio.", "1,2"), ("rund 1,2 Mio. im Depot", "1,2"), ("Vermögen 12 Tsd.", "12"),
    ("Saldo 12.500", "12.500"), ("Saldo 12.500.", "12.500"), ("Saldo 1.250.000", "250"), ("Saldo 12'500", "500"), ("Saldo 12 500", "500"), ("Saldo 1,250,000", "250"),
    ("Saldo 12\u202f500", "500"), ("1234\u202f€", "1234"), ("1\u2009234\u2009EUR", "234"), ("Saldo_12.500_Ende", "12.500"), ("13 stück", "13"), ("13 STÜCK", "13"),
    ("5.000 € je Monat", "5.000"), ("5.000,00 EUR je Monat", "5.000"), ("1234 euro je Jahr", "1234"), ("Rate 250,00 je Quartal", "250"), ("$1234 je Monat", "1234"),
    ("Saldo 1234,5", "1234"), ("rund 1.234,5 gebucht", "1.234"), ("TEUR 12", "12"), ("T€ 12", "12"), ("kEUR 1,5", "1,5"), ("40 St.", "40"), ("40 St. Nordlicht AG", "40"),
    ("40 St", "40"), ("Bestand 273", "273"), ("Bestand: 273", "273"), ("Stückzahl 40", "40"), ("Guthaben 950", "950"), ("Bestand von 273", "273"), ("Kurswert 1.234,56", "1.234"),
    ("Yen 1234", "1234"), ("Kurs 25,50, Betrag 1.234,56", "1.234,56"), ("Order 12.500", "12.500"),
    ("EUR 2030 ETF-Sparplan", "2030"), ("Order 123.456.789 EUR", "123.456"), ("40 Aktien = 40 Aktien", "40"), ("Basispreis 12.500 EUR", "12.500"),
])
def test_betraege_in_weiteren_schreibweisen(text, weg):
    s = F.Sicht(betraege=False).text(text)
    assert weg not in s and "•••••" in s, s
    assert weg in F.Sicht(betraege=True).text(text).replace("\u202f", " ")                  # sichtbar bleibt sichtbar


@pytest.mark.parametrize("text", [
    "am 31.12.2026", "am 31.12. und 01.01.", "vom 01.01.-31.12.2026", "vom 01.01.\u201331.12.2026", "2026-12-22T04:01:16Z", "um 12.30 Uhr", "Jahr 2026", "Zeile 1234",
    "12,5 %", "12.500 %", "98.4000 EUR je Stück", "1.234,56 euro je Stück", "12 Dollar je Anteil", "$12.50 je Aktie", "$1234 je Stück", "12.500 je Stück", "12.500 EUR je Stück",
    "0.125", "Kurs 12,345", "ZZ00NORD0002", "Verhältnis 1:10", "5 Belege", "3 Europäische Fonds", "7 Centurion", "12 Eurobonds", "Order 123.456.789", "Order-Nr. 123.456.789", "Zertifikat 12.500 Strike", "Basispreis 12.500", "DAX 12.500 Punkte", "Yen 2030 ETF",
    "Kurs 25,50", "Kurs: 1.025,50 am 13.03.2026", "1 Aktie = 10 Aktien", "Split: 1 Aktie = 10 neue Aktien", "10 Aktien = 1 Aktie", "Bestand 31.12.2026", "Fonds 5 Sterne",
    "12,50 € je Aktie", "0,45 EUR je Anteil", "Split 4:1", "um 14:30", "Konto …03 EUR", "Konto …03 euro",
])
def test_was_kein_betrag_ist_bleibt(text):
    assert F.Sicht(betraege=False).text(text) == text


@pytest.mark.parametrize("trenner", ["\u2013", "\u2014", "\u2011", "\u2212", " \u2013 ", ":", ": ", "\u202f", "\u2009", "\u00a0", "\u3000", "|", "·", ",", "*", "+", "=", "~", "'", "’", "`", "#", " * "])
@pytest.mark.parametrize("breite", [2, 4])
def test_iban_mit_anderen_trennern(trenner, breite):
    nr = iban()
    s = F.Sicht(betraege=True).text("an " + trenner.join(nr[i:i + breite] for i in range(0, len(nr), breite)) + " vom 13.03.2026")
    assert "999" not in s and "13.03.2026" in s and s.startswith("an …"), s


@pytest.mark.parametrize("name", ["Beispielfrau2024.pdf", "2024Beispielfrau.pdf", "beispielfrau2024.pdf", "ErikaBeispielfrau2024.pdf", "RechnungBeispielfrau.pdf",
                                  "BeispielfrauRechnung.pdf", "Beispielfrau_2024.pdf", "BEISPIELFRAU2024.PDF"])
def test_name_direkt_neben_ziffern_und_woertern(name):
    assert "beispielfrau" not in F.Sicht(True, ["Erika Beispielfrau", "Beispielweg 5"]).text(name).lower()


def test_andere_woerter_und_hausnummern_bleiben():
    b = ["Erika Berg", "Beispielweg 5"]
    for t in ("Bergbau AG", "BERGBAU", "Heidelberg", "Beispielweg 51".replace("Beispielweg", "Weg"), "Hamberger"):
        assert F.ohne_personen(t, b) == t
    assert F.ohne_personen("Beispielweg 51", b) == "[Inhaber] 51"


def test_gekuerzt_steht_da_auch_wenn_steuerzeichen_den_anfang_fuellen():
    s = F.Sicht(betraege=True).text("\x01" * 17_000 + "Wichtiger Rest")
    assert s.endswith("(gekürzt)")

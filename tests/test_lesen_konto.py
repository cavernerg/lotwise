from decimal import Decimal

import pytest

from lotwise.lesen import erkennung, leser_kontoauszug, textgewinnung
from tests.muster import pdf

KV = "Verwendungszweck/ Kundenreferenz"
KAUF = ("13.03.2026", "16.03.2026", "- 874,35", ["WERTPAPIER-KAUF            FIL/DEPOT-NR:",
                                                  "999/999999901BEISPIEL AG INHABER-AKTIEN",
                                                  "O.N.                    BELEGNR: 1234567890"])
ERTRAG = ("16.03.2026", "13.03.2026", "+ 61,20", ["ZINSEN/DIVIDENDEN/ERTRAEGE STK/NOM:         240",
                                                  "BEISPIEL CORP. REGISTERED SHARES DL -,01"])
SEPA = ("20.03.2026", "20.03.2026", "- 50,00", ["Muster, Erika", "IBAN DE00999999990000000001", KV, "Miete"],
        "SEPA Überweisung an")
KO = ("26.03.2026", "25.03.2026", "+ 0,41", ["KAPITALTRANSAKTIONEN          STK/NOM:         410",
                                             "TURBOC O.END ZZBANK 512,3078 (ZZ BANK)",
                                             "WKNZZKN11ISIN:ZZ00KNOC0112             BELEGNR.",
                                             "00000000000      IHRE REF: DEP 999/999999",
                                             "901FIL/DEPOT-NR: 999/999999901"])


def lies(seiten, technik="C", **kw):
    return leser_kontoauszug.lesen(textgewinnung.text(pdf.pdf(seiten, technik, **kw)))


def summe(alt, *umsaetze):
    d = Decimal(alt.replace(" ", "").replace(".", "").replace(",", ".")) + sum(
        Decimal(u[2].replace(" ", "").replace(".", "").replace(",", ".")) for u in umsaetze)
    t = f"{abs(d):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return ("- " if d < 0 else "+ ") + t


def auszug(*umsaetze, alt="+ 1.000,00", **kw):
    return pdf.kontoauszug(list(umsaetze), alt=("28.02.2026", alt), neu=summe(alt, *umsaetze), **kw)


def test_kontoauszug_k3_mehrseitig_ist_sicher_und_saldo_schliesst():
    e = lies(auszug(KAUF, ERTRAG, SEPA, KO, je_seite=2))
    assert e["urteil"] == "sicher", e["gruende"]
    assert (e["leser"], e["belegart"], e["layout"], e["belegdatum"]) == ("db.kontoauszug", "kontoauszug", "C-K3", "2026-03-31")
    assert e["auszug"] == {"konto": "9999999 03", "waehrung": "EUR", "nummer": "3", "von": "2026-03-01", "bis": "2026-03-31",
                           "saldo_alt": "1000.00", "saldo_alt_datum": "2026-02-28", "saldo_neu": "137.26", "seiten": 2}
    assert e["schluessel"]["kontoauszug"] == "9999999 03|EUR|2026-03-01|2026-03-31|3"
    assert [p["name"] for p in e["proben"]] == ["saldo"] and e["proben"][0]["ok"]
    k, r, s, ko = e["konto_umsaetze"]
    assert [u["position"] for u in e["konto_umsaetze"]] == [1, 2, 3, 4]
    assert {f: k[f] for f in ("buchungstag", "valuta", "betrag", "waehrung", "vorgang", "kategorie", "depot", "belegnummer",
                              "name", "stueck", "isin", "wkn")} == {
        "buchungstag": "2026-03-13", "valuta": "2026-03-16", "betrag": "-874.35", "waehrung": "EUR",
        "vorgang": "WERTPAPIER-KAUF", "kategorie": "kauf", "depot": "01", "belegnummer": "1234567890",
        "name": "BEISPIEL AG INHABER-AKTIEN O.N.", "stueck": None, "isin": None, "wkn": None}
    assert k["quelle"]["seite"] == 1 and k["quelle"]["zeile"] > 0
    assert (r["kategorie"], r["stueck"], r["name"], r["depot"]) == ("ertrag", "240", "BEISPIEL CORP. REGISTERED SHARES DL -,01", None)
    assert (s["kategorie"], s["vorgang"], s["betrag"], s["text"]) == ("zahlungsverkehr", "SEPA Überweisung an", "-50.00",
                                                                       "Muster, Erika IBAN DE00999999990000000001 Miete")
    assert s["gegenpartei"] == "Muster, Erika"
    assert ko["quelle"]["seite"] == 2
    assert {f: ko[f] for f in ("kategorie", "stueck", "wkn", "isin", "depot", "belegnummer")} == {
        "kategorie": "kapitaltransaktion", "stueck": "410", "wkn": "ZZKN11", "isin": "ZZ00KNOC0112", "depot": "01",
        "belegnummer": None}
    assert ko["vorschlag"]["art"] == "knock_out" and ko["vorschlag"]["restwert"] == "0.41"


@pytest.mark.parametrize("technik,kopf", [("A", "K1"), ("A", "K2"), ("A", "K2J"), ("A", "K3"), ("B", "K3")])
def test_alle_generationen(technik, kopf):
    e = lies(auszug(KAUF, ERTRAG, kopf=kopf), technik)
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["layout"] == f"{technik}-{kopf}"
    assert [u["buchungstag"] for u in e["konto_umsaetze"]] == ["2026-03-13", "2026-03-16"]


def test_jahr_ohne_jahreszeile_aus_dem_zeitraum_auch_ueber_den_jahreswechsel():
    a = ("30.12.2025", "02.01.2026", "+ 10,00", ["ZINSEN/DIVIDENDEN/ERTRAEGE STK/NOM:         10", "BEISPIEL AG"])
    b = ("02.01.2026", "30.12.2025", "- 3,00", ["VORABPAUSCHALE              FIL/DEPOT-NR:", "999/999999901BEISPIEL ETF"])
    e = lies(auszug(a, b, kopf="K1", von="20.12.2025", bis="05.01.2026"), "A")
    assert e["urteil"] == "sicher", e["gruende"]
    assert [(u["buchungstag"], u["valuta"]) for u in e["konto_umsaetze"]] == [("2025-12-30", "2026-01-02"),
                                                                               ("2026-01-02", "2025-12-30")]


def test_leere_erste_seite():
    t = textgewinnung.text(pdf.pdf(auszug(KAUF, leere_erste_seite=True)))
    assert erkennung.erkenne(t) == "kontoauszug"
    e = leser_kontoauszug.lesen(t)
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["konto_umsaetze"][0]["quelle"]["seite"] == 2


def test_saldo_schliesst_nicht():
    e = lies(pdf.kontoauszug([KAUF], neu="+ 125,66"))
    assert e["urteil"] == "pruefen" and "Rechenprobe: saldo" in e["gruende"]


def test_unbekannte_vorgangsart_wird_nicht_weggelassen():
    neu = ("17.03.2026", "17.03.2026", "+ 5,00", ["SONDERZAHLUNG ZZ"])
    e = lies(auszug(KAUF, neu))
    assert e["urteil"] == "pruefen" and "unbekannter Vorgang: SONDERZAHLUNG ZZ" in e["gruende"]
    assert e["konto_umsaetze"][1]["kategorie"] is None and len(e["konto_umsaetze"]) == 2


def test_text_laeuft_ueber_den_seitenwechsel():
    lang = ("13.03.2026", "16.03.2026", "- 10,00", ["WERTPAPIER-KAUF            FIL/DEPOT-NR:"])
    seiten = auszug(lang, ERTRAG, je_seite=1)
    seiten[1] = [(a, b + 1 if b >= 4 else b, *r) for a, b, *r in seiten[1]] + [
        (37, 4, "999/999999901BEISPIEL AG    BELEGNR: 1234567891")]
    e = lies(seiten)
    u = e["konto_umsaetze"][0]
    assert (u["name"], u["belegnummer"], u["depot"]) == ("BEISPIEL AG", "1234567891", "01")
    assert e["urteil"] == "sicher", e["gruende"]


def test_stueck_in_der_folgezeile_mit_angeklebtem_namen_und_abgeschnittene_isin():
    a = ("24.03.2026", "25.03.2026", "+ 2,36", ["KAPITALTRANSAKTIONEN           STK/NOM:", "0,3125BEISPIEL KLANG RG.SH.(SP.",
                                                "A DRS) WKNZZMU15ISIN:ZZ00MUSI0152", "BELEGNR. 00000000000         IHRE REF: DEP",
                                                "999/999999900"])
    b = ("24.03.2026", "25.03.2026", "- 0,65", ["KAPITALTRANSAKTIONEN           STK/NOM:", "0,3125BEISPIEL KLANG RG.SH.(SP.",
                                                "A DRS) WKNZZMU15ISIN:ZZ00MUSI01", "BELEGNR. 00000000000         IHRE REF: DEP",
                                                "999/999999900"])
    e = lies(auszug(a, b))
    assert e["urteil"] == "sicher", e["gruende"]
    x, y = e["konto_umsaetze"]
    assert (x["stueck"], x["name"], x["wkn"], x["isin"], x["depot"]) == (
        "0.3125", "BEISPIEL KLANG RG.SH.(SP. A DRS)", "ZZMU15", "ZZ00MUSI0152", "00")
    assert (y["isin"], y["wkn"]) == (None, "ZZMU15")
    assert x["vorschlag"]["art"] == "barausgleich" and y["vorschlag"]["art"] == "steuer"


@pytest.mark.parametrize("betrag,stueck,name,art", [
    ("+ 8,40", "28", "BEISPIEL HOLDING AG NAM.-AKT. SF 0,20", "kapitalrueckzahlung"),
    ("- 2.604,00", "62", "BEISPIEL SE NAMENS-AKTIEN O.N.", "bezug"),
    ("- 24,90", "263", "BEISPIEL ELEKTRO CORP.REGISTERED SHARES O.N.", "entgelt"),
    ("+ 5,38", "0,3500", "BEISPIEL HOLDING SPITZE", "barausgleich"),
    ("+ 1.140,00", "1500", "MINIL O.END ZZWERT 186,3 (ZZ BANK)", "knock_out"),
])
def test_vorschlag_fuer_kapitaltransaktionen(betrag, stueck, name, art):
    u = ("15.03.2026", "14.03.2026", betrag, [f"KAPITALTRANSAKTIONEN          STK/NOM:         {stueck}", name,
                                              "WKNZZ0001ISIN:ZZ0000000011            BELEGNR.",
                                              "00000000000      IHRE REF: DEP 999/999999901"])
    v = lies(auszug(u))["konto_umsaetze"][0]["vorschlag"]
    assert v["art"] == art and v["grund"]
    if art == "bezug":
        assert v["kurs"] == "42.00"


def test_faellige_wertpapiere_und_depotentgelt():
    f = ("01.03.2026", "01.03.2026", "+ 17.000,00", ["FAELLIGE WERTPAPIERE           STK/NOM:       17000",
                                                     "0,3-3% ZZ SCHATZBR.A V.10/12            1.3. \"26"])
    d = ("31.03.2026", "31.03.2026", "- 162,75", ["Wertpapier-Depot       999 9999999 00",
                                                  "Basispreis          für das 1. Quartal 2026"])
    e = lies(auszug(f, d))
    assert e["urteil"] == "sicher", e["gruende"]
    x, y = e["konto_umsaetze"]
    assert (x["kategorie"], x["stueck"], x["vorschlag"]["art"]) == ("faellig", "17000", "rueckzahlung")
    assert (y["kategorie"], y["depot"], y.get("vorschlag")) == ("depotentgelt", "00", None)


def test_wertpapierkategorien_fuer_das_einlesen():
    assert {"kauf", "verkauf", "ertrag", "kapitaltransaktion", "faellig", "depotentgelt"} <= leser_kontoauszug.WERTPAPIER
    assert "zahlungsverkehr" not in leser_kontoauszug.WERTPAPIER


def test_umbuchung_zwischen_eigenen_konten_am_namen_des_kontoinhabers():
    u = ("10.03.2026", "09.03.2026", "- 20.000,00", ["Erika Maria Mustermann"])
    v = ("11.03.2026", "11.03.2026", "+ 5,00", ["Mustermann, Erika"])
    e = lies(auszug(u, v))
    assert e["urteil"] == "sicher", e["gruende"]
    assert [x["kategorie"] for x in e["konto_umsaetze"]] == ["uebertrag", "uebertrag"]


def test_erster_auszug_eines_kontos_ohne_zeitraum():
    seiten = auszug(KAUF)
    seiten[0] = [(a, b, {"Kontoauszug vom 01.03.2026 bis 31.03.2026": "Kontoauszug",
                         "Alter Saldo per 28.02.2026": "Alter Saldo"}.get(t, t), *r) for a, b, t, *r in seiten[0]]
    e = lies(seiten)
    assert e["urteil"] == "sicher", e["gruende"]
    assert (e["auszug"]["von"], e["auszug"]["saldo_alt"], e["konto_umsaetze"][0]["buchungstag"]) == (None, "1000.00", "2026-03-13")


def test_depotentgelt_mit_datum_statt_quartal():
    d = ("11.03.2026", "11.03.2026", "- 41,65", ["999 9999999 90 - Verwaltung01.01.2026 - 11.03.2026",
                                                 "Nettobetr.= EUR   35,00 19% MwSt. = EUR       6,65"])
    u = lies(auszug(d))["konto_umsaetze"][0]
    assert (u["kategorie"], u["depot"]) == ("depotentgelt", "90")


def test_gedruckte_depotnummer_wird_ganz_weitergegeben():
    k, r = lies(auszug(KAUF, ERTRAG))["konto_umsaetze"]
    assert (k["depot"], k["depot_nummer"]) == ("01", "999 9999999 01")
    assert (r["depot"], r["depot_nummer"]) == (None, None)


def test_steuererstattung_mit_wkn_ohne_isin():
    s = ("28.02.2026", "03.03.2026", "+ 6,28", ["Steuererstattung 2026 zu: WP1000000017 0100000023",
                                               "6   KESt:      5,49 EUR   KiSt:     0,49 EUR   SolZ:",
                                               "0,30 EUR                  WKN: ZZGO16 BEISPIEL GOLF", "ANLAGEN ETF"])
    u = lies(auszug(s))["konto_umsaetze"][0]
    assert (u["kategorie"], u["wkn"], u["isin"]) == ("steuererstattung_wertpapier", "ZZGO16", None)


PRIVAT = [
    (("02.03.2026", "02.03.2026", "- 1,00", ["Beispielladen Ulmenfried", KV, "Einkauf 0815"], "Kartenzahlung"), "zahlungsverkehr",
     "Beispielladen Ulmenfried Einkauf 0815", None),
    (("03.03.2026", "03.03.2026", "- 2,00", ["Übertrag an Sparkonto"]), "uebertrag", "Übertrag an Sparkonto", None),
    (("04.03.2026", "04.03.2026", "- 3,00", ["Kauf USD 3,30 zu Lasten"]), "devisen", "Kauf USD 3,30 zu Lasten", None),
    (("05.03.2026", "05.03.2026", "- 4,00", ["1234567 / Auszahlung vom 04.03.", "Schalter Ulmenfried"]), "auszahlung",
     "1234567 / Auszahlung vom 04.03. Schalter Ulmenfried", None),
    (("06.03.2026", "06.03.2026", "+ 5,00", ["Scheckeinreichung", "Nummer 77"]), "scheck", "Scheckeinreichung Nummer 77", None),
    (("09.03.2026", "09.03.2026", "+ 6,00", ["Zettelwerk Quorbach GmbH BIC ZZZZDEZZXXX", KV, "Lohn", "März"], "SEPA Gutschrift"),
     "zahlungsverkehr", "Zettelwerk Quorbach GmbH BIC ZZZZDEZZXXX Lohn März", "Zettelwerk Quorbach GmbH"),
    (("10.03.2026", "10.03.2026", "- 7,00", [KV, "Beitrag 2026"], "SEPA Lastschrift"), "zahlungsverkehr", "Beitrag 2026", None),
    (("11.03.2026", "11.03.2026", "- 8,00", ["IBAN DE00999999990000000001", KV, "Beitrag"], "SEPA Lastschrift"),
     "zahlungsverkehr", "IBAN DE00999999990000000001 Beitrag", None),
]


@pytest.mark.parametrize("je_seite", [1, 3, 8])
def test_texte_privater_zeilen_vollstaendig_mit_gegenpartei(je_seite):
    """Jede private Zeile hat ihren ganzen Text; die Gegenpartei nur bei SEPA, ohne IBAN und BIC, nie der Verwendungszweck."""
    e = lies(auszug(*[z for z, *_ in PRIVAT], je_seite=je_seite))
    assert e["urteil"] == "sicher", e["gruende"]
    assert [(u["kategorie"], u["text"], u["gegenpartei"]) for u in e["konto_umsaetze"]] == [tuple(r) for _, *r in PRIVAT]
    for u in e["konto_umsaetze"]:
        assert [u[k] for k in ("name", "stueck", "wkn", "isin", "belegnummer", "depot", "depot_nummer")] == [None] * 7, u


def test_text_einer_privaten_zeile_macht_sie_nicht_zur_wertpapierzeile():
    """Ein Verwendungszweck, der wie eine Wertpapierzeile aussieht, füllt keine Papierfelder."""
    zeile = ("20.03.2026", "20.03.2026", "- 50,00", ["Muster, Erika", KV, "FIL/DEPOT-NR: 999/999999901 WKN: ZZ0001 STK/NOM: 5 BELEGNR: 1234567"],
             "SEPA Überweisung an")
    u = lies(auszug(zeile))["konto_umsaetze"][0]
    assert "WKN: ZZ0001" in u["text"] and (u["wkn"], u["stueck"], u["belegnummer"], u["depot_nummer"]) == (None,) * 4


def test_wertpapierzeilen_bleiben_feldgleich():
    """Der Extrakt der Wertpapierzeilen ist Feld für Feld der bisherige: ihre Bestätigungen hängen am Umsatzschlüssel daraus."""
    e = lies(auszug(KAUF, SEPA, KO, je_seite=3))
    kauf, _, ko = e["konto_umsaetze"]
    q = kauf.pop("quelle")
    assert q["seite"] == 1 and kauf == {
        "position": 1, "buchungstag": "2026-03-13", "valuta": "2026-03-16", "betrag": "-874.35", "waehrung": "EUR",
        "vorgang": "WERTPAPIER-KAUF", "kategorie": "kauf", "name": "BEISPIEL AG INHABER-AKTIEN O.N.", "stueck": None, "wkn": None,
        "isin": None, "belegnummer": "1234567890", "depot": "01", "depot_nummer": "999 9999999 01",
        "text": "WERTPAPIER-KAUF             FIL/DEPOT-NR: 999/999999901BEISPIEL AG INHABER-AKTIEN O.N.             BELEGNR: 1234567890"}
    assert "gegenpartei" not in ko and ko["text"].split() == " ".join(KO[3]).split()

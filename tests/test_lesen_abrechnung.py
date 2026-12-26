import pytest

from lotwise.lesen import leser_abrechnung, textgewinnung
from tests.muster import pdf


def lies(seiten, technik="C", **kw):
    return leser_abrechnung.lesen(textgewinnung.text(pdf.pdf(seiten, technik, **kw)))


def test_kauf_in_euro_ist_sicher():
    e = lies(pdf.abrechnung())
    assert (e["format"], e["leser"], e["belegart"], e["layout"]) == (1, "db.abrechnung", "wertpapierabrechnung", "C-einzel")
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["depot_kennung"] == "01" and e["belegdatum"] == "2026-03-14"
    assert e["schluessel"] == {"belegnummer": "1234567890", "ordernummer": None, "teilbelege": []}
    v, = e["vorgaenge"]
    assert {k: v[k] for k in ("art", "unterart", "isin", "wkn", "name", "stueck", "einheit", "kurs", "kurs_waehrung",
                              "datum", "zeit", "valuta", "buchungskonto", "endbetrag", "endbetrag_waehrung",
                              "endbetrag_eur", "richtung", "devisenkurs", "waehrung_fw", "fx_quelle")} == {
        "art": "kauf", "unterart": None, "isin": "ZZ0000000011", "wkn": "ZZ0001", "name": "BEISPIEL AG INHABER-AKTIEN O.N.",
        "stueck": "40", "einheit": "stueck", "kurs": "25.50", "kurs_waehrung": "EUR", "datum": "2026-03-13",
        "zeit": "09:15:00", "valuta": "2026-03-15", "buchungskonto": "9999999 01", "endbetrag": "1030.51",
        "endbetrag_waehrung": "EUR", "endbetrag_eur": "1030.51", "richtung": "belastung", "devisenkurs": None,
        "waehrung_fw": None, "fx_quelle": None}
    assert [(b["rolle"], b.get("text"), b["betrag"]) for b in v["betraege"]] == [
        ("kurswert", "Kurswert", "1020.00"), ("gebuehr", "Provision", "9.90"), ("gebuehr", "XETRA-Kosten", "0.61")]
    assert all(p["ok"] for p in e["proben"]) and {p["name"] for p in e["proben"]} >= {"kurswert", "endbetrag"}


def test_fundstellen_je_feld_mit_seite_und_zeile():
    e = lies(pdf.abrechnung())
    v = e["vorgaenge"][0]
    zeilen = textgewinnung.text(pdf.pdf(pdf.abrechnung())).zeilen
    text_an = {(s, n): t for s, n, t, _ in zeilen}
    assert "ZZ0000000011" in text_an[(v["fundstellen"]["isin"]["seite"], v["fundstellen"]["isin"]["zeile"])]
    assert "1.030,51" in text_an[tuple(v["fundstellen"]["endbetrag"].values())]
    assert "Provision" in text_an[tuple(v["betraege"][1]["quelle"].values())]


@pytest.mark.parametrize("technik", ["A", "B"])
def test_technik_a_und_b_lesen_gleich(technik):
    e, c = lies(pdf.abrechnung(), technik), lies(pdf.abrechnung())
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["layout"] == f"{technik}-einzel" and e["vorgaenge"] == c["vorgaenge"]


def test_verkauf_mit_steuern():
    e = lies(pdf.abrechnung(titel="Verkauf", geld=(("Kurswert", "EUR", "5.518,40"), ("Provision", "EUR", "-8,90"),
                                                   ("Kapitalertragsteuer", "EUR", "-96,12"),
                                                   ("Solidaritätszuschlag auf Kapitalertragsteuer", "EUR", "-5,28")),
                            stueck="320", kurs="17,245", ende=(("Gutschrift", "EUR", "5.408,10"),)))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert v["art"] == "verkauf" and v["richtung"] == "gutschrift"
    assert [b["rolle"] for b in v["betraege"]] == ["kurswert", "gebuehr", "steuer", "steuer"]


def test_zeichnung_ist_kauf_mit_unterart():
    v = lies(pdf.abrechnung(titel="Zeichnung"))["vorgaenge"][0]
    assert (v["art"], v["unterart"]) == ("kauf", "zeichnung")


def test_fremdwaehrung_mit_gedrucktem_euro_betrag():
    e = lies(pdf.abrechnung(stueck="135", kurs="84,62", kurs_waehrung="USD", schluss="17.09.2026", zone=None, valuta="21.09.2026",
                            geld=(("Kurswert", "USD", "11.423,70"),),
                            ende=(("Gesamtbetrag", "USD", "11.423,70"), ("Belastung", "EUR", "10.504,55")),
                            devisen=("USD/EUR", "1,0875")))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert (v["endbetrag"], v["endbetrag_waehrung"], v["endbetrag_eur"]) == ("11423.70", "USD", "10504.55")
    assert (v["waehrung_fw"], v["betrag_fw_brutto"], v["betrag_fw_netto"]) == ("USD", "11423.70", "11423.70")
    assert (v["devisenkurs"], v["devisenkurs_paar"], v["fx_quelle"], v["endbetrag_eur_berechnet"]) == ("1.0875", "USD/EUR", "beleg", False)
    assert v["zeit"] is None and v["datum"] == "2026-09-17"
    assert any(p["name"] == "umrechnung" and p["ok"] for p in e["proben"])


def test_fremdwaehrung_neue_notation_ohne_euro_betrag_wird_umgerechnet():
    e = lies(pdf.abrechnung(stueck="130", kurs="41,238", kurs_waehrung="USD",
                            geld=(("Kurswert", "USD", "5.360,94"), ("Provision", "USD", "12,15")),
                            ende=(("Belastung", "USD", "5.373,09"),), devisen=("EUR/USD", "1,215")))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert (v["endbetrag_eur"], v["endbetrag_eur_berechnet"], v["fx_quelle"]) == ("4422.30", True, "beleg")
    assert e["layout"] == "C-einzel-devisen_eur"


def test_fremdwaehrung_ohne_devisenkurs_bleibt_offen_fuer_ezb():
    e = lies(pdf.abrechnung(kurs_waehrung="USD", geld=(("Kurswert", "USD", "1.020,00"),),
                            ende=(("Belastung", "USD", "1.020,00"),)))
    v = e["vorgaenge"][0]
    assert (v["endbetrag_eur"], v["fx_quelle"]) == (None, "ezb")


def test_anleihe_in_prozent_mit_stueckzinsen():
    e = lies(pdf.abrechnung(stueck="24.000,00", einheit="EUR", kurs="131,50", kurs_waehrung="%",
                            geld=(("Kurswert", "EUR", "31.560,00"), ("Zinsen für 213 Zinstage", "EUR", "674,14"),
                                  ("Staffelprovision", "EUR", "63,12")),
                            ende=(("Belastung", "EUR", "32.297,26"),)))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert (v["einheit"], v["stueck"], v["nominal_waehrung"], v["kurs"], v["kurs_waehrung"]) == ("prozent", "24000.00", "EUR", "131.50", "EUR")
    assert [b["rolle"] for b in v["betraege"]] == ["kurswert", "stueckzinsen", "gebuehr"]


def test_zusammenfassung_mit_teilausfuehrungen():
    teile = [("15:30:01", "1600000001", "8", "21,45", "171,60", "152,85"), ("15:30:02", "1600000002", "312", "21,45", "6.692,40", "5.961,19")]
    e = lies(pdf.abrechnung(zusammenfassung=True, stueck="320", kurs="21,45", kurs_waehrung="USD", kurs_art="Mischkurs (USD)",
                            schluss="11.05.2026", geld=(("Kurswert", "USD", "6.864,00"), ("Provision", "USD", "14,30")),
                            ende=(("Gesamtbetrag", "USD", "6.878,30"),), devisen=None,
                            nach_geld=(("Devisenkurs zur Handelswährung (EUR/USD)", "USD", "1,1250"),
                                       ("Gesamtbetrag der Teilausführungen", "EUR", "6.114,04")),
                            konto="9999999 03", valuta="13.05.2026", teile=teile))
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["layout"] == "C-zusammenfassung-devisen_eur"
    assert e["schluessel"] == {"belegnummer": None, "ordernummer": "77777777", "teilbelege": ["1600000001", "1600000002"]}
    v = e["vorgaenge"][0]
    assert (v["endbetrag"], v["endbetrag_eur"], v["buchungskonto"], v["valuta"]) == ("6878.30", "6114.04", "9999999 03", "2026-05-13")
    assert v["zeit"] is None and v["mischkurs"] is True
    assert [t["beleg"] for t in v["teilausfuehrungen"]] == ["1600000001", "1600000002"]
    assert any(p["name"] == "teilausfuehrungen" and p["ok"] for p in e["proben"])


def test_unbekannte_geldzeile_fuehrt_zu_pruefen():
    e = lies(pdf.abrechnung(geld=(("Kurswert", "EUR", "1.020,00"), ("Provision", "EUR", "9,90"),
                                  ("Klimaabgabe", "EUR", "0,61"))))
    assert e["urteil"] == "pruefen"
    assert "unbekannte Zeile: Klimaabgabe EUR 0,61" in e["gruende"]
    assert e["unbekannte_zeilen"][0]["seite"] == 1


def test_rechenprobe_falsch_fuehrt_zu_pruefen():
    e = lies(pdf.abrechnung(ende=(("Belastung", "EUR", "1.030,52"),)))
    assert e["urteil"] == "pruefen" and "Rechenprobe: endbetrag" in e["gruende"]


def test_fehlender_endbetrag_bleibt_null():
    e = lies(pdf.abrechnung(ende=()))
    v = e["vorgaenge"][0]
    assert v["endbetrag"] is None and v["richtung"] is None
    assert e["urteil"] == "pruefen" and "fehlt: endbetrag" in e["gruende"]


def test_unbekannter_erzeuger_fuehrt_zu_pruefen():
    e = lies(pdf.abrechnung(), erzeuger="Neuer Drucker 9")
    assert e["urteil"] == "pruefen" and "unbekannter Erzeuger" in e["gruende"]


def test_kurswert_toleranz_folgt_den_gedruckten_stellen_der_stueckzahl():
    # 41,3068 x 72,64 = 3.000,525952 -> gedruckt 3.000,52 (Differenz 0,0060): mit 4 Stellen erklärbar
    bruch = lies(pdf.abrechnung(stueck="41,3068", kurs="72,64", geld=(("Kurswert", "EUR", "3.000,52"),),
                                ende=(("Belastung", "EUR", "3.000,52"),)))
    assert bruch["urteil"] == "sicher", bruch["gruende"]
    ganz = lies(pdf.abrechnung(stueck="40", kurs="25,50", geld=(("Kurswert", "EUR", "1.020,01"),),
                               ende=(("Belastung", "EUR", "1.020,01"),)))
    assert "Rechenprobe: kurswert" in ganz["gruende"]


def test_zusammenfassung_bei_technik_a_ist_unbekanntes_layout():
    e = lies(pdf.abrechnung(zusammenfassung=True, teile=[("10:00:00", "1600000009", "40", "25,50", "1.020,00", "1.030,51")]), "A")
    assert e["layout"] == "A-zusammenfassung" and "unbekanntes Layout: A-zusammenfassung" in e["gruende"]

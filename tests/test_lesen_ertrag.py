import pytest

from lotwise.lesen import leser_ertrag, textgewinnung
from tests.muster import pdf


def lies(seiten, technik="C", **kw):
    return leser_ertrag.lesen(textgewinnung.text(pdf.pdf(seiten, technik, **kw)))


def felder(v, *namen):
    return {k: v[k] for k in namen}


EUR_DIV = dict(je=("Dividende pro Stück", "0,4500000000 EUR"), ursprungsland="DEUTSCHLAND", umrechnung=None,
               geld=(("Bruttoertrag", "108,00 EUR"), ("Kapitalertragsteuer (KESt)", "- 27,00 EUR"),
                     ("Solidaritätszuschlag auf KESt", "- 1,49 EUR")),
               wert=("Gutschrift mit Wert", "12.03.2026", "79,51 EUR"), steuer=(("KESt-pflichtiger Kapitalertrag", "108,00 EUR"),),
               konto_satz="Wir überweisen den Betrag von 79,51 EUR auf Ihr Konto 9999999 00.")


def test_dividende_in_euro_ist_sicher():
    e = lies(pdf.ertrag(**EUR_DIV))
    assert e["urteil"] == "sicher", e["gruende"]
    assert (e["leser"], e["belegart"], e["layout"], e["depot_kennung"], e["belegdatum"]) == (
        "db.ertrag", "dividende", "C-E2", "00", "2026-03-13")
    v, = e["vorgaenge"]
    assert felder(v, "art", "storno", "isin", "wkn", "name", "stueck", "einheit", "je_stueck", "je_stueck_waehrung",
                  "ex_tag", "zahltag", "valuta", "geschaeftsjahr", "brutto", "brutto_waehrung", "kest", "soli", "kist",
                  "quellensteuer", "netto", "netto_waehrung", "brutto_eur", "netto_eur", "buchung", "buchungskonto",
                  "waehrung_fw", "fx_quelle") == {
        "art": "dividende", "storno": False, "isin": "ZZ0000000029", "wkn": "ZZ0002",
        "name": "BEISPIEL CORP. REGISTERED SHARES DL -,01", "stueck": "240.000000", "einheit": "stueck",
        "je_stueck": "0.4500000000", "je_stueck_waehrung": "EUR", "ex_tag": "2026-02-18", "zahltag": "2026-03-12",
        "valuta": "2026-03-12", "geschaeftsjahr": "2025", "brutto": "108.00", "brutto_waehrung": "EUR", "kest": "27.00",
        "soli": "1.49", "kist": None, "quellensteuer": None, "netto": "79.51", "netto_waehrung": "EUR",
        "brutto_eur": "108.00", "netto_eur": "79.51", "buchung": "gutschrift", "buchungskonto": "9999999 00",
        "waehrung_fw": None, "fx_quelle": None}
    assert {p["name"]: p["ok"] for p in e["proben"]} == {"stueck_x_je": True, "netto": True, "konto_betrag": True}
    assert e["schluessel"]["ertrag"] == "00|ZZ0000000029|dividende|2026-03-12|240.000000|108.00|79.51|0"


def test_dividende_in_fremdwaehrung_rechnet_mit_devisenkurs_des_belegs():
    e = lies(pdf.ertrag())
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert felder(v, "brutto", "brutto_waehrung", "netto", "devisenkurs", "devisenkurs_waehrung", "brutto_eur",
                  "netto_eur", "quellensteuer", "quellensteuer_satz", "waehrung_fw", "betrag_fw_brutto",
                  "betrag_fw_netto", "fx_quelle") == {
        "brutto": "64.80", "brutto_waehrung": "USD", "netto": "47.81", "devisenkurs": "1.1250000000",
        "devisenkurs_waehrung": "USD", "brutto_eur": "57.60", "netto_eur": "42.50", "quellensteuer": "9.72",
        "quellensteuer_satz": "15.0000000", "waehrung_fw": "USD", "betrag_fw_brutto": "64.80", "betrag_fw_netto": "47.81",
        "fx_quelle": "beleg"}
    assert "netto_eur" in v["eur_umgerechnet"]
    assert v["steuerangaben"][0] == {"text": "Anrechenbare ausländische Quellensteuer", "betrag": "8.64", "waehrung": "EUR",
                                     "quelle": v["steuerangaben"][0]["quelle"]}


def test_fremdwaehrung_ohne_kurs_bleibt_fuer_ezb_offen():
    v = lies(pdf.ertrag(umrechnung=None))["vorgaenge"][0]
    assert (v["netto_eur"], v["fx_quelle"]) == (None, "ezb")


def test_technik_a_liest_auch_die_zweite_seite():
    e = lies(pdf.ertrag(corp_id=None), "A")
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["layout"] == "A-E1" and e["vorgaenge"][0]["buchungskonto"] == "9999999 00"
    ohne = ("corp_id", "fundstellen", "betraege", "steuerangaben")
    c = lies(pdf.ertrag())["vorgaenge"][0]
    assert {k: x for k, x in e["vorgaenge"][0].items() if k not in ohne} == {k: x for k, x in c.items() if k not in ohne}


def test_storno_wird_markiert():
    e = lies(pdf.ertrag(titel="Storno einer Dividendengutschrift", wert=("Belastung mit Wert", "12.03.2026", "47,81 USD"),
                        konto_satz="Wir belasten den Betrag von 47,81 USD Ihrem Konto 9999999 00."))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert (v["art"], v["storno"], v["buchung"]) == ("dividende", True, "belastung")


def test_ausschuettung_mit_corpid_und_mandat():
    e = lies(pdf.ertrag(titel="Ertragsgutschrift", corp_id="IPP0000000000001", mandat=True, stueck="52,318400",
                        je=("Ausschüttung pro Stück", "0,2650000000 EUR"), ursprungsland=None,
                        rechts=(("Zahlbar", "21.05.2026"), ("Geschäftsjahr", "2025 / 2026")), umrechnung=None,
                        geld=(("Bruttoertrag", "13,86 EUR"), ("Kapitalertragsteuer (KESt)", "- 3,40 EUR"),
                              ("Solidaritätszuschlag auf KESt", "- 0,18 EUR"), ("Kirchensteuer auf KESt", "- 0,30 EUR")),
                        wert=("Gutschrift mit Wert", "21.05.2026", "9,98 EUR"),
                        steuer=(("Steuerpflichtige Ausschüttung", "13,86 EUR"),),
                        konto_satz="Wir überweisen den Betrag von 9,98 EUR auf Ihr Konto 9999999 02."))
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["layout"] == "C-E2"
    v = e["vorgaenge"][0]
    assert felder(v, "art", "corp_id", "mandat", "ex_tag", "zahltag", "geschaeftsjahr") == {
        "art": "ausschuettung", "corp_id": "IPP0000000000001", "mandat": True, "ex_tag": None, "zahltag": "2026-05-21",
        "geschaeftsjahr": "2025 / 2026"}


def test_kupon_auf_nominal_in_prozent():
    e = lies(pdf.ertrag(titel="Kupongutschrift", stueck="36.000,000000", nominal_waehrung="EUR",
                        name=("3,625% ZZ ANLEIHE 29",), je=("Zinsen in %", "3,6250000000"),
                        rechts=(("Zahlbar", "15.06.2026"), ("Ex-Tag", "15.06.2026")), ursprungsland="DEUTSCHLAND",
                        umrechnung=None, geld=(("Bruttoertrag", "1.305,00 EUR"), ("Kapitalertragsteuer (KESt)", "- 326,25 EUR")),
                        wert=("Gutschrift mit Wert", "15.06.2026", "978,75 EUR"), steuer=(),
                        konto_satz="Wir überweisen den Betrag von 978,75 EUR auf Ihr Konto 9999999 00."))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert felder(v, "art", "einheit", "nominal_waehrung", "stueck", "je_stueck", "je_stueck_waehrung") == {
        "art": "kupon", "einheit": "prozent", "nominal_waehrung": "EUR", "stueck": "36000.000000",
        "je_stueck": "3.6250000000", "je_stueck_waehrung": None}


VP = dict(titel="Vorabpauschale", stueck="64,180300", je=("Vorabpauschale Jahreswert (p.St.)", "0,3375400000 EUR"),
          rechts=(("Kalenderjahr", "2025"), ("Steuerjahr", "2026")), ursprungsland=None, umrechnung=None,
          geld=(("KESt-pflichtige Vorabpauschale", "15,16 EUR"), ("Kapitalertragsteuer (KESt)", "- 3,72 EUR"),
                ("Solidaritätszuschlag auf KESt", "- 0,20 EUR"), ("Kirchensteuer auf KESt", "- 0,30 EUR")),
          wert=("Belastung mit Wert", "02.01.2026", "4,22 EUR"),
          steuer=(("Vorabpauschale vor Teilfreistellung*", "21,66 EUR"),
                  ("Abzüglich Teilfreistellung der Vorabpauschale", "6,50 EUR"),
                  ("Vorabpauschale nach Teilfreistellung", "15,16 EUR"), ("KESt-pflichtige Vorabpauschale", "15,16 EUR")),
          konto_satz="Wir belasten den Betrag von 4,22 EUR Ihrem Konto 9999999 02.")


def test_vorabpauschale_mit_belastung():
    e = lies(pdf.ertrag(**VP))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert felder(v, "art", "buchung", "kalenderjahr", "netto", "zahltag") == {
        "art": "vorabpauschale", "buchung": "belastung", "kalenderjahr": 2025, "netto": "4.22", "zahltag": "2026-01-02"}
    assert {p["name"] for p in e["proben"]} >= {"teilfreistellung", "freistellung", "steuer_gleich_belastung", "stueck_x_je"}
    assert e["schluessel"]["ertrag"] == "00|ZZ0000000029|vorabpauschale|2025|4.22"


def test_vorabpauschale_anteilig_ist_nur_hinweis():
    e = lies(pdf.ertrag(**{**VP, "je": ("Vorabpauschale Jahreswert (p.St.)", "0,6750800000 EUR")}))
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["vorgaenge"][0]["haltemonate"] == 6


def test_vorabpauschale_ohne_belastung():
    e = lies(pdf.ertrag(**{**VP, "geld": (("KESt-pflichtige Vorabpauschale", "0,00 EUR"),), "wert": None, "konto_satz": None,
                           "steuer": (("Vorabpauschale vor Teilfreistellung*", "21,66 EUR"),
                                      ("Abzüglich Teilfreistellung der Vorabpauschale", "6,50 EUR"),
                                      ("Vorabpauschale nach Teilfreistellung", "15,16 EUR"),
                                      ("Auf Ihren Freistellungsbetrag angerechnet", "15,16 EUR"),
                                      ("KESt-pflichtige Vorabpauschale", "0,00 EUR"))}))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert (v["buchung"], v["netto"], v["zahltag"]) == ("keine", None, None)


def test_thesaurierung_ohne_geld():
    e = lies(pdf.ertrag(titel="Ertragsthesaurierung", stueck="1.350,000000", je=("Thesaurierung pro Stück", "0,0236000000 USD"),
                        rechts=(("Thesaurierungstag", "31.12.2025"), ("Ex-Tag", "02.01.2026"), ("Geschäftsjahr", "2025")),
                        geld=(), wert=None, steuer=(), konto_satz=None, umrechnung=("USD", "1,1475000000")))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert felder(v, "art", "buchung", "thesaurierungstag", "ex_tag", "je_stueck") == {
        "art": "thesaurierung", "buchung": "keine", "thesaurierungstag": "2025-12-31", "ex_tag": "2026-01-02",
        "je_stueck": "0.0236000000"}


def test_kapitalrueckzahlung_ist_rueckzahlung():
    e = lies(pdf.ertrag(titel="Kapitalrückzahlung Gesamtkündigung", stueck="128,000000", je=("Einlösung pro Stück", "100,0000000000 USD"),
                        rechts=(("Zahlbar", "20.10.2026"),), ursprungsland="DEUTSCHLAND",
                        geld=(("Bruttobetrag", "12.800,00 USD"),), umrechnung=("USD", "1,0960000000"),
                        wert=("Gutschrift mit Wert", "20.10.2026", "12.800,00 USD"), steuer=(("Veräußerungsverlust", "- 271,16 EUR"),),
                        konto_satz="Wir überweisen den Betrag von 12.800,00 USD auf Ihr Konto 9999999 00."))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert (v["art"], v["brutto"], v["netto_eur"], v["zahltag"]) == ("rueckzahlung", "12800.00", "11678.83", "2026-10-20")
    assert e["belegart"] == "kapitalrueckzahlung"


def test_unbekannte_geldzeile_fuehrt_zu_pruefen():
    e = lies(pdf.ertrag(geld=(("Bruttoertrag", "64,80 USD"), ("15,0000000 % Ausländische Quellensteuer", "- 9,72 USD"),
                              ("Kapitalertragsteuer (KESt)", "- 6,35 USD"), ("Solidaritätszuschlag auf KESt", "- 0,35 USD"),
                              ("Kirchensteuer auf KESt", "- 0,57 USD"), ("Sonderabgabe", "- 0,00 USD"))))
    assert e["urteil"] == "pruefen" and any(g.startswith("unbekannte Zeile: Sonderabgabe") for g in e["gruende"])


def test_netto_falsch_fuehrt_zu_pruefen():
    e = lies(pdf.ertrag(wert=("Gutschrift mit Wert", "12.03.2026", "47,82 USD"),
                        konto_satz="Wir überweisen den Betrag von 47,82 USD auf Ihr Konto 9999999 00."))
    assert e["urteil"] == "pruefen" and "Rechenprobe: netto" in e["gruende"]


def test_fehlende_isin_bleibt_null():
    e = lies(pdf.ertrag(isin=""))
    assert e["vorgaenge"][0]["isin"] is None
    assert e["urteil"] == "pruefen" and "fehlt: isin" in e["gruende"]


@pytest.mark.parametrize("technik", ["A", "B"])
def test_alle_techniken(technik):
    assert lies(pdf.ertrag(**{**EUR_DIV, "corp_id": None}), technik)["urteil"] == "sicher"

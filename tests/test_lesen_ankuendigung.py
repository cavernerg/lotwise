import pytest

from lotwise.lesen import erkennung, leser_ankuendigung, textgewinnung
from tests.muster import pdf


def lies(seiten, technik="B"):
    t = textgewinnung.text(pdf.pdf(seiten, technik))
    return leser_ankuendigung.lesen(t), erkennung.erkenne(t)


def test_vorankuendigung_dividende():
    e, typ = lies(pdf.ankuendigung())
    assert typ == "kapitalmassnahme"
    assert e["urteil"] == "sicher", e["gruende"]
    assert (e["leser"], e["belegart"], e["layout"], e["depot_kennung"]) == ("db.ankuendigung", "kapitalmassnahme", "B-KM", "01")
    v, = e["vorgaenge"]
    assert {k: v[k] for k in ("art", "titel", "depot_nummer", "isin", "wkn", "name", "ex_tag", "record_tag", "zahltag",
                              "je_stueck", "je_stueck_waehrung", "corp_id", "coaf")} == {
        "art": "dividende", "titel": "Vorankündigung Dividendenzahlung", "depot_nummer": "999 9999999 01",
        "isin": "ZZ00ELEK0122", "wkn": "ZZEL12", "name": "BEISPIEL ELEKTRO CORP.REGISTERED SHARES O.N.", "ex_tag": "2026-04-24",
        "record_tag": "2026-04-27", "zahltag": "2026-07-15", "je_stueck": "32", "je_stueck_waehrung": "JPY",
        "corp_id": "ZZ20260000000123", "coaf": "ZZ20260000000123"}
    assert v["fundstellen"]["isin"]["seite"] == 1
    assert e["schluessel"]["ankuendigung"] == "01|ZZ00ELEK0122|dividende|2026-04-24"


@pytest.mark.parametrize("titel,art", [
    ("Vorankündigung Dividende, wahlweise in Wertpapieren (Stockdividende)", "stockdividende"),
    ("Vorankündigung Ertragsgutschrift", "ausschuettung"),
    ("Vorankündigung Kapitalerhöhung gegen Bareinzahlung", "bezug")])
def test_arten(titel, art):
    e, _ = lies(pdf.ankuendigung(titel=titel, angaben=(("Ex-Tag:", "11.05.2026"), ("Record Tag:", "12.05.2026"),
                                                       ("Weisungsfrist am Markt:", "28.05.2026"), ("Bezugsverhältnis:", "9 : 1"),
                                                       ("Bezugsrecht:", "ZZ00BEZU0135"))))
    assert e["urteil"] == "sicher", e["gruende"]
    v = e["vorgaenge"][0]
    assert (v["art"], v["weisungsfrist"], v["verhaeltnis"], v["bezugsrecht"]) == (art, "2026-05-28", "9 : 1", "ZZ00BEZU0135")


def test_unbekannte_angabe_fuehrt_zu_pruefen():
    e, _ = lies(pdf.ankuendigung(angaben=(("Ex-Tag:", "24.04.2026"), ("Umtauschkurs:", "1,5"))))
    assert e["urteil"] == "pruefen" and "unbekannte Zeile: Umtauschkurs: 1,5" in e["gruende"]


def test_unbekannte_art_fuehrt_zu_pruefen():
    e, _ = lies(pdf.ankuendigung(titel="Vorankündigung Umtausch"))
    assert e["urteil"] == "pruefen" and "fehlt: art" in e["gruende"]
    assert e["vorgaenge"][0]["titel"] == "Vorankündigung Umtausch"


@pytest.mark.parametrize("technik", ["A"])
def test_vorankuendigung_rueckzahlung(technik):
    e, typ = lies(pdf.ankuendigung_rueckzahlung(), technik)
    assert typ == "ankuendigung_rueckzahlung"
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["layout"] == f"{technik}-RZ"
    v = e["vorgaenge"][0]
    assert {k: v[k] for k in ("art", "stueck", "einheit", "nominal_waehrung", "isin", "je_stueck", "zahltag", "brutto",
                              "brutto_waehrung")} == {
        "art": "rueckzahlung", "stueck": "26000.000000", "einheit": "prozent", "nominal_waehrung": "EUR",
        "isin": "ZZ00ZINS0149", "je_stueck": "100.0000000000", "zahltag": "2026-03-16", "brutto": "26000.00",
        "brutto_waehrung": "EUR"}
    assert [(p["name"], p["ok"]) for p in e["proben"]] == [("brutto", True)]


def test_rueckzahlung_brutto_falsch():
    e, _ = lies(pdf.ankuendigung_rueckzahlung(brutto="26.000,01 EUR"), "A")
    assert e["urteil"] == "pruefen" and "Rechenprobe: brutto" in e["gruende"]


def test_neue_technik_bei_ankuendigung_fuehrt_zu_pruefen():
    e, _ = lies(pdf.ankuendigung(), "C")
    assert e["urteil"] == "pruefen" and "unbekanntes Layout: C-KM" in e["gruende"]

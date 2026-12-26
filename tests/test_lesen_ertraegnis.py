import pytest

from lotwise.lesen import erkennung, leser_ertraegnis, textgewinnung
from tests.muster import pdf

V, E = pdf.veraeusserung, pdf.ea_ertrag
ABSCHNITTE = [
    ("01", "Zinsen aus Einlagen", "konto", [("999999999902", "30.06.2024", "01.04.2024-30.06.2024", "17,35")], None),
    ("02", "Dividenden", "ertrag", [E(), E(datum="23.05.2024", qst="2,07", betrag="13,80", stueck="46,0000")], None),
    ("03", "Erträge aus Kapitalmaßnahmen", "ertrag", [E(datum="23.05.2024", betrag="9,47", stueck="46,0000", einheit="Stück")],
     None),
    ("08", "Veräußerungsgewinne (ggf. inkl. Stückzinsen)", "veraeusserung",
     [V(wkn="ZZTU10", isin="ZZ00TURB0104", vdatum="16.10.2024", vstueck="480,0000", erloes="1.934,40", aufw="7,50",
        adatum="09.10.2024", astueck="480,0000", ak="1.212,00", ergebnis="714,90")], None),
    ("09", "Veräußerungsgewinne aus fiktivem Zwangsumtausch zum 31.12.2017 (Aktienfonds)", "veraeusserung_ohne_preis",
     [V(einheit=None, vdatum="22.10.2024", vstueck="275,0000", adatum="11.08.2016", astueck="275,0000", ergebnis="431,25")], None),
    ("13", "Verluste aus Termingeschäften in Wertpapieren", "veraeusserung",
     [V(vdatum="18.10.2024", vstueck="410,0000", erloes="0,41", aufw="0,00", adatum="08.10.2024", astueck="410,0000",
        ak="1.377,60", ergebnis="-1.377,19")], None),
    ("16", "Veräußerungsgewinne mit Aktientopfzuordnung", "veraeusserung",
     [V(einheit=None), V(einheit=None, erloes="14.588,48", aufw="21,66", astueck="165,0000", ak="5.874,12", ergebnis="8.692,70")],
     None),
    ("17", "Ersatzbemessungsgrundlage bei Veräußerungen mit Aktientopfzuordnung", "ersatz",
     [V(einheit=None, vdatum="22.10.2024", vstueck="130,0000", erloes="21.944,70", aufw="64,30", adatum="19.05.2016",
        astueck="130,0000", ergebnis="6.583,41")], None),
]


def lies(seiten, technik="C"):
    t = textgewinnung.text(pdf.pdf(seiten, technik))
    return leser_ertraegnis.lesen(t), erkennung.erkenne(t)


def test_ertraegnisaufstellung_mit_allen_abschnittsarten():
    e, typ = lies(pdf.ertraegnis(ABSCHNITTE, je_seite=25))
    assert typ == "ertraegnisaufstellung"
    assert e["urteil"] == "sicher", e["gruende"]
    assert (e["leser"], e["belegart"], e["layout"], e["jahr"]) == ("db.ertraegnis", "ertraegnisaufstellung", "C-EA", 2024)
    assert (e["referenz"], e["schluessel"]["ertraegnis"]) == ("9999999999", "9999999999|2024")
    assert all(p["ok"] for p in e["proben"]) and len(e["proben"]) == 10     # 8 Summen, 2 Quellensteuer-Summen
    v = e["veraeusserungen"]
    assert [x["abschnitt"] for x in v] == ["08", "09", "13", "16", "16", "17"]
    assert {k: v[0][k] for k in ("art", "depot", "depot_nummer", "wkn", "isin", "veraeusserungsdatum", "stueck", "einheit",
                                 "erloes", "aufwendungen", "anschaffungsdatum", "stueck_anschaffung", "anschaffungskosten",
                                 "gewinn", "bemessungsgrundlage")} == {
        "art": "gewinn", "depot": "01", "depot_nummer": "999999999901", "wkn": "ZZTU10", "isin": "ZZ00TURB0104",
        "veraeusserungsdatum": "2024-10-16", "stueck": "480.0000", "einheit": "Stück", "erloes": "1934.40",
        "aufwendungen": "7.50", "anschaffungsdatum": "2024-10-09", "stueck_anschaffung": "480.0000",
        "anschaffungskosten": "1212.00", "gewinn": "714.90", "bemessungsgrundlage": None}
    assert (v[1]["erloes"], v[1]["anschaffungskosten"], v[1]["gewinn"]) == (None, None, "431.25")
    assert (v[2]["art"], v[2]["gewinn"], v[2]["erloes"]) == ("verlust", "-1377.19", "0.41")
    assert (v[5]["art"], v[5]["anschaffungskosten"], v[5]["bemessungsgrundlage"], v[5]["gewinn"]) == (
        "ersatzbemessung", None, "6583.41", None)
    r = e["ertraege"]
    assert [(x["abschnitt"], x["datum"], x["betrag"], x["quellensteuer"]) for x in r] == [
        ("01", "2024-06-30", "17.35", None), ("02", "2024-09-18", "45.60", "0.00"), ("02", "2024-05-23", "13.80", "2.07"),
        ("03", "2024-05-23", "9.47", "0.00")]
    assert (r[0]["zeitraum"], r[0]["konto"], r[0]["depot"], r[0]["isin"]) == ("01.04.2024-30.06.2024", "999999999902", None, None)
    assert {k: r[3][k] for k in ("titel", "isin", "wkn", "stueck", "einheit", "depot")} == {
        "titel": "Erträge aus Kapitalmaßnahmen", "isin": "ZZ00DIVI0097", "wkn": "ZZDI09", "stueck": "46.0000",
        "einheit": "Stück", "depot": "01"}
    assert e["jahressummen"][1] == {"text": "Kapitalertragsteuer", "zeile": "37", "betrag": "1234.56",
                                    "quelle": e["jahressummen"][1]["quelle"]}


@pytest.mark.parametrize("technik", ["A", "B"])
def test_alle_generationen(technik):
    e, _ = lies(pdf.ertraegnis(ABSCHNITTE), technik)
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["layout"] == f"{technik}-EA" and len(e["veraeusserungen"]) == 6


def test_einzelzeilen_ergeben_die_summe_nicht():
    ab = [("16", "Veräußerungsgewinne mit Aktientopfzuordnung", "veraeusserung", [V(einheit=None)], "5.266,12")]
    e, _ = lies(pdf.ertraegnis(ab))
    assert e["urteil"] == "pruefen" and "Rechenprobe: summe_16" in e["gruende"]


def test_quellensteuer_summe_falsch():
    ab = [("02", "Dividenden", "ertrag", [E(qst="1,00")], ("1,10", "45,60"))]
    e, _ = lies(pdf.ertraegnis(ab))
    assert e["urteil"] == "pruefen" and "Rechenprobe: summe_quellensteuer_02" in e["gruende"]


def test_unbekannte_zeile_im_abschnitt():
    seiten = pdf.ertraegnis(ABSCHNITTE[:1])
    r = next(b for _, b, t, *_ in seiten[1] if t == "Summe Einnahmen in EUR")
    seiten[1] = [(x, b + 1 if b >= r else b, *rest) for x, b, *rest in seiten[1]] + [(16, r, "Sonderposten   999999999901   12,34")]
    e, _ = lies(seiten)
    assert e["urteil"] == "pruefen" and any(g.startswith("unbekannte Zeile: Sonderposten") for g in e["gruende"])


def test_jahressteuerbescheinigung_mit_jahressummen():
    e, typ = lies(pdf.jahressteuerbescheinigung())
    assert typ == "jahressteuerbescheinigung"
    assert e["urteil"] == "sicher", e["gruende"]
    assert (e["belegart"], e["layout"], e["jahr"], e["schluessel"]["ertraegnis"]) == (
        "jahressteuerbescheinigung", "C-JStB", 2025, "9999999999|2025")
    assert {s["zeile"]: s["betrag"] for s in e["jahressummen"]} == {
        "7": "243806.15", "8": "198472.35", "16 oder 17": "1000.00", "37": "60701.54", "38": "3338.58"}


def test_jahressteuerbescheinigung_ohne_kapitalertragsteuer_ist_pruefen():
    e, _ = lies(pdf.jahressteuerbescheinigung(zeilen=(("Solidaritätszuschlag", "38", "3.338,58"),)))
    assert e["urteil"] == "pruefen" and "fehlt: kapitalertragsteuer" in e["gruende"]


def test_eingang_von_verrechnungstoepfen_ohne_konto():
    ab = [("17", "Eingang von Verrechnungstöpfen Verluste aus Aktien", "konto", [("", "01.01.2022", None, "-14.308,62")], None)]
    e, _ = lies(pdf.ertraegnis(ab))
    assert e["urteil"] == "sicher", e["gruende"]
    assert [(x["datum"], x["betrag"], x["konto"], x["depot"]) for x in e["ertraege"]] == [("2022-01-01", "-14308.62", None, None)]

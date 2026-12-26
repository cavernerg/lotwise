import pytest

from lotwise.lesen import erkennung, leser_bestand, textgewinnung
from tests.muster import pdf

P = pdf.position
POS = [P(),
       P(stueck="1.750", name=("BEISPIEL ASIEN EQU. FUNDS",), wkn="ZZAS02", waehrung="JPY", kurs="8.412,30541",
         devisen="163,25810", marktwert="90.173,38", anteil="5,08", datum="19.02.2024", sitz="Luxemburg", isin="ZZ00ASIA0028"),
       P(stueck="640", name=("BEISPIEL ROBOTIK INC. DL-,0005",), wkn="ZZRO03", kurs="22,31875", marktwert="14.284,00",
         anteil="0,93", datum="12.05.2026", isin="ZZ00ROBO0032"),
       P(stueck="120", name=("BEISPIEL ROBOTIK INC. DL-,0005",), wkn="ZZRO03", waehrung="USD", kurs="25,88000",
         devisen="1,16250", marktwert="2.671,48", anteil="0,17", datum="05.05.2026", isin="ZZ00ROBO0032"),
       P(stueck="12,4068", name=("BEISPIEL-ETF WLD INH.ANT.B-T.",), wkn="ZZFO04", risiko="4", kurs="143,90625",
         marktwert="1.785,42", anteil="2,47", isin="ZZ00FOND0043")]


def lies(seiten, technik="C"):
    t = textgewinnung.text(pdf.pdf(seiten, technik))
    return leser_bestand.lesen(t), erkennung.erkenne(t)


def test_kundenreporting_mit_doppelter_papierzeile_ist_sicher():
    e, typ = lies(pdf.bestand(POS, je_seite=2))
    assert typ == "kundenreporting"
    assert e["urteil"] == "sicher", e["gruende"]
    assert (e["leser"], e["belegart"], e["layout"], e["depot_kennung"]) == ("db.bestand", "kundenreporting", "C-KR-sitz", "01")
    assert e["summen"] == [{"depot": "01", "depot_nummer": "999 9999999 01", "stichtag": "2026-09-30",
                            "gesamtsumme": "118214.28", "quelle": e["summen"][0]["quelle"]}]
    assert [p["name"] for p in e["proben"]] == ["summe_marktwert"] and e["proben"][0]["ok"]
    b = e["bestand"]
    assert [x["zeile"] for x in b] == [1, 2, 3, 4, 5]
    assert {k: b[0][k] for k in ("depot", "stichtag", "stueck", "einheit", "kurs", "waehrung", "devisenkurs", "marktwert", "anteil",
                                 "isin", "wkn", "name", "datum_letzte_buchung", "sitz_emittent", "risikoklasse",
                                 "stueckzinsen")} == {
        "depot": "01", "stichtag": "2026-09-30", "stueck": "250", "einheit": "stueck", "kurs": "37.20000", "waehrung": "EUR",
        "devisenkurs": None, "marktwert": "9300.00", "anteil": "2.15", "isin": "ZZ00WERK0017", "wkn": "ZZWE01",
        "name": "BEISPIEL WERKE AG INHABER-AKT. EO 1", "datum_letzte_buchung": "2026-06-17", "sitz_emittent": "Musterland",
        "risikoklasse": "5", "stueckzinsen": "0.00"}
    assert (b[1]["waehrung"], b[1]["devisenkurs"], b[1]["kurs"]) == ("JPY", "163.25810", "8412.30541")
    assert [x["isin"] for x in b[2:4]] == ["ZZ00ROBO0032"] * 2 and (b[2]["stueck"], b[3]["stueck"]) == ("640", "120")
    assert b[4]["stueck"] == "12.4068"
    assert b[0]["quelle"]["seite"] == 2 and b[2]["quelle"]["seite"] == 3
    assert e["schluessel"]["bestand"] == "01|2026-09-30|kundenreporting"


@pytest.mark.parametrize("technik,kopf", [("A", "zugang"), ("A", "buchung"), ("B", "sitz")])
def test_alle_generationen_kundenreporting(technik, kopf):
    e, _ = lies(pdf.bestand(POS, kopf=kopf), technik)
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["layout"] == f"{technik}-KR-{kopf}"
    assert e["bestand"][0]["datum_letzte_buchung"] == "2026-06-17"
    assert e["bestand"][0]["sitz_emittent"] == ("Musterland" if kopf == "sitz" else None)


@pytest.mark.parametrize("technik", ["B", "C"])
def test_jahresdepotauszug(technik):
    pos = [P(lagerstelle=None), P(stueck="1", name=("BEISPIEL&TÖCHTER NAM.AKT.SF", "50"), wkn="ZZTO05", kurs="98.400,00000",
                                  marktwert="98.400,00", anteil="7,05", isin="ZZ00TOCH0053",
                                  lagerstelle=("Wertpapierrechnung Musterland",)),
           P(stueck="175", name=("BEISPIEL INDEX INH.-ANT. 2D O.N.",), wkn="ZZIN06", kurs="312,44260", marktwert="54.677,46",
             anteil="3,91", isin="ZZ00INDE0067", lagerstelle=("Girosammel / Verwahrer", "EUROCLEAR"))]
    e, typ = lies(pdf.bestand(pos, art="jahresdepotauszug", stichtag="31.12.2025"), technik)
    assert typ == "jahresdepotauszug"
    assert e["urteil"] == "sicher", e["gruende"]
    assert e["layout"] == f"{technik}-JDA"
    b = e["bestand"]
    assert [x["lagerstelle"] for x in b] == [None, "Wertpapierrechnung Musterland", "Girosammel / Verwahrer EUROCLEAR"]
    assert b[1]["name"] == "BEISPIEL&TÖCHTER NAM.AKT.SF 50" and b[1]["datum_letzte_buchung"] is None


def test_kurs_fehlt_und_fussnote():
    pos = [P(), P(stueck="328", name=("ANR.A.BEISPIEL S.A.     8.09.22",), wkn="ZZAN07", kurs="-", marktwert="0,00", anteil="0,00",
                  isin="ZZ00ANRE0077", fussnote="(6)")]
    e, _ = lies(pdf.bestand(pos))
    assert e["urteil"] == "sicher", e["gruende"]
    assert (e["bestand"][1]["kurs"], e["bestand"][1]["marktwert"]) == (None, "0.00")


def test_zwei_depots_in_einem_bericht():
    e, _ = lies(pdf.bestand(POS[:2], weitere_depots=[("9999999 90", POS[2:], None)]))
    assert e["urteil"] == "sicher", e["gruende"]
    assert [s["depot"] for s in e["summen"]] == ["01", "90"] and e["depot_kennung"] is None
    assert [x["depot"] for x in e["bestand"]] == ["01", "01", "90", "90", "90"]
    assert [p["ok"] for p in e["proben"]] == [True, True]


def test_summe_mit_rundung_der_bank_ist_sicher():
    e, _ = lies(pdf.bestand(POS, gesamt="118.214,30"))
    assert e["urteil"] == "sicher", e["gruende"]


def test_summe_stimmt_nicht():
    e, _ = lies(pdf.bestand(POS, gesamt="118.214,34"))
    assert e["urteil"] == "pruefen" and "Rechenprobe: summe_marktwert" in e["gruende"]


def test_unbekannte_zeile_in_der_tabelle():
    seiten = pdf.bestand(POS[:1])
    seiten[1] = [(a, b + 1 if b >= 8 else b, *r) for a, b, *r in seiten[1]] + [(22, 8, "UNBEKANNT   12,34   56,78")]
    e, _ = lies(seiten)
    assert e["urteil"] == "pruefen" and any(g.startswith("unbekannte Zeile: UNBEKANNT") for g in e["gruende"])


def test_ohne_bestandsaufstellung_unlesbar():
    e, _ = lies([[(15, 1, "Ihr Kundenreporting")]])
    assert e["urteil"] == "unlesbar"


def test_jahresdepotauszug_ohne_bestand():
    seiten = pdf.bestand([], art="jahresdepotauszug")
    seiten[1] = [(a, b + 1 if b >= 5 else b, *r) for a, b, *r in seiten[1] if r[0] != "0,00"] + [(22, 5, "Kein Depotbestand")]
    e, _ = lies(seiten)
    assert e["urteil"] == "sicher", e["gruende"]
    assert (e["bestand"], e["summen"][0]["gesamtsumme"], e["depot_kennung"]) == ([], "0.00", "01")

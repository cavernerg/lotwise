import pytest

from lotwise.lesen import erkennung, textgewinnung
from tests.muster import pdf


KOPF = "Ihr Depot Nr. " + "999 9999999 01"


def text(*zeilen, leere_erste_seite=False):
    seite = [(17, i, z) for i, z in enumerate(zeilen)]
    return textgewinnung.text(pdf.pdf([[(17, 1, " ")], seite] if leere_erste_seite else [seite], "C"))


@pytest.mark.parametrize("zeilen,typ", [
    (["Abrechnung: Verkauf von Wertpapieren"], "wertpapierabrechnung"),
    (["Abrechnung: Kauf von Wertpapieren / Zusammenfassung von Teilausführungen"], "wertpapierabrechnung"),
    ([KOPF, "Dividendengutschrift"], "dividende"),
    ([KOPF, "Storno einer Dividendengutschrift"], "dividende"),
    (["Ertragsgutschrift"], "ausschuettung"),
    (["Kupongutschrift"], "kupon"),
    (["Vorabpauschale", "Vorabpauschale Jahreswert (p.St.)    0,72 EUR"], "vorabpauschale"),
    (["Ertragsthesaurierung"], "thesaurierung"),
    (["Kapitalrückzahlung Endfälligkeit"], "kapitalrueckzahlung"),
    (["Vorankündigung Kapitalrückzahlung Endfälligkeit"], "ankuendigung_rueckzahlung"),
    (["Vorankündigung Kapitalerhöhung"], "kapitalmassnahme"),
    (["Kontoauszug vom 01.01.2026 bis 31.01.2026", "Alter Saldo"], "kontoauszug"),
    (["Ihr Jahresdepotauszug zum 31.12.2025"], "jahresdepotauszug"),
    (["Bestandsaufstellung per 30.09.2026"], "kundenreporting"),
    (["Erträgnisaufstellung über Kapitalerträge", "Jahressteuerbescheinigung"], "ertraegnisaufstellung"),
    (["Jahressteuerbescheinigung"], "jahressteuerbescheinigung"),
    (["Liebe Kundin, wir laden Sie ein"], None),
])
def test_belegtyp_nur_aus_dem_inhalt(zeilen, typ):
    assert erkennung.erkenne(text(*zeilen)) == typ


def test_anker_auch_hinter_leerer_erster_seite():
    assert erkennung.erkenne(text("Kontoauszug", "Alter Saldo", leere_erste_seite=True)) == "kontoauszug"


def test_leser_je_typ():
    assert erkennung.LESER["wertpapierabrechnung"].__module__.endswith("leser_abrechnung")
    for typ in ("dividende", "ausschuettung", "kupon", "vorabpauschale", "thesaurierung", "kapitalrueckzahlung"):
        assert erkennung.LESER[typ].__module__.endswith("leser_ertrag")


def test_leser_der_typen():
    namen = {"kontoauszug": "leser_kontoauszug", "kundenreporting": "leser_bestand", "jahresdepotauszug": "leser_bestand",
             "ertraegnisaufstellung": "leser_ertraegnis", "jahressteuerbescheinigung": "leser_ertraegnis",
             "kapitalmassnahme": "leser_ankuendigung", "ankuendigung_rueckzahlung": "leser_ankuendigung"}
    for typ, modul in namen.items():
        assert erkennung.LESER[typ].__module__.endswith(modul)



@pytest.mark.parametrize("zeilen,typ", [
    (["Bericht über die Kosten für das Depot 999 9999999 00"], "kostenbericht"),
    (["Bestandsaufstellung per 30.09.2026", "Bericht über die Kosten für das Depot 999 9999999 00"], "kundenreporting"),
    (["Kontoabschluss", "Wichtige Hinweise zum Kontoabschluss"], "rechnungsabschluss"),
    (["Anlagen zum Kontoauszug"], "anlage_kontoauszug"),
    (["Kontostandsmitteilung: Konto-Nr."], "kontostandsmitteilung"),
    (["Angaben zur Versammlung"], "hv_mitteilung"),
    (["Geeignetheitserklärung"], "beratungsprotokoll"),
    (["Unterrichtung über Wertminderung 999 9999999 00"], "verlustschwellenreport"),
    (["Bericht über die Wertentwicklung Ihrer digitalen Vermögensverwaltung ZZ", "Geeignetheitserklärung"],
     "vermoegensverwaltung_bericht"),
    (["Auskunftsersuchen von Aktiengesellschaften außerhalb des EWR"], "offenlegung"),
    (['mit dem folgenden "Informationsbogen für den Einleger" unterrichten wir Sie'], "einlegerinformation"),
    (["Kontoauszug vom 01.01.2026 bis 31.01.2026", "Alter Saldo", "Informationsbogen für den Einleger"], "kontoauszug"),
])
def test_bekannte_belege_ohne_buchungsinhalt(zeilen, typ):
    assert erkennung.erkenne(text(*zeilen)) == typ


def test_ohne_buchungsinhalt_hat_keinen_leser():
    assert not erkennung.OHNE_BUCHUNGSINHALT & (set(erkennung.LESER) - {"jahressteuerbescheinigung"})
    assert erkennung.OHNE_BUCHUNGSINHALT - {"schreiben"} <= {t for t, _ in erkennung.ANKER}   # schreiben: vom Einlesen gesetzt

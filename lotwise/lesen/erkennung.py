"""Belegtyp nur aus dem Inhalt der ganzen Datei; Anker mit fester Rangfolge, der erste Treffer gilt."""
import re

from . import leser_abrechnung, leser_ankuendigung, leser_bestand, leser_ertraegnis, leser_ertrag, leser_kontoauszug

# Ein Muster, oder (Titelzeile, Merkmal irgendwo danach): Das Merkmal wird nur einmal gesucht, gleich wie oft der Titel vorkommt
ANKER = [
    ("wertpapierabrechnung", r"Abrechnung: (Kauf|Verkauf|Rückgabe|Zeichnung) von Wertpapieren"),
    ("vorabpauschale", (r"\n\s*Vorabpauschale\s*?\n", "Vorabpauschale Jahreswert")),
    ("thesaurierung", r"\n\s*Ertragsthesaurierung\s*\n"),
    ("dividende", r"\n\s*(Storno einer )?Dividendengutschrift\s*\n"),
    ("ausschuettung", r"\n\s*(Storno einer )?Ertragsgutschrift\s*\n"),
    ("kupon", r"\n\s*(Storno einer )?Kupongutschrift\s*\n"),
    ("ankuendigung_rueckzahlung", r"Vorankündigung Kapitalrückzahlung"),
    ("kapitalrueckzahlung", r"\n\s*Kapitalrückzahlung [A-ZÄÖÜa-zäöü]+\s*\n"),
    ("kapitalmassnahme", r"Vorankündigung (Dividende|Dividendenzahlung|Ertragsgutschrift|Kapitalerhöhung|[A-ZÄÖÜ])"),
    ("kontoauszug", (r"\n\s*Kontoauszug( vom \d\d\.\d\d\.\d{4} bis \d\d\.\d\d\.\d{4})?\s*?\n", "Alter Saldo")),
    ("jahresdepotauszug", r"Ihr Jahresdepotauszug\*? zum"),
    ("kundenreporting", r"Bestandsaufstellung\s+per"),
    ("ertraegnisaufstellung", r"Erträgnisaufstellung über Kapitalerträge|Ihre Erträgnisaufstellung für Ihre Steuererklärung"),
    ("jahressteuerbescheinigung", r"Jahressteuerbescheinigung"),
    # bekannt, aber ohne Buchungsinhalt: nur damit das Einlesen sie von „unbekannt“ trennt
    ("kostenbericht", r"Bericht über die Kosten für das Depot|Wertpapierfirmen sind gemäß Art\. 50"),
    ("rechnungsabschluss", r"Wichtige Hinweise zum Kontoabschluss|Genehmigung des Rechnungsabschlusses"),
    ("anlage_kontoauszug", r"Anlagen? zum Kontoauszug"),
    ("kontostandsmitteilung", r"Kontostandsmitteilung: Konto-Nr\."),
    ("hv_mitteilung", r"Angaben zur Versammlung"),
    ("vermoegensverwaltung_bericht", r"Bericht über die Wertentwicklung Ihrer digitalen Vermögensverwaltung"),
    ("beratungsprotokoll", r"Geeignetheitserklärung|Dieses Dokument fasst im Folgenden das Beratungsgespräch"),
    ("verlustschwellenreport", r"Unterrichtung über Wertminderung"),
    ("offenlegung", r"Auskunftsersuchen von Aktiengesellschaften"),
    ("einlegerinformation", r'mit dem folgenden "Informationsbogen für den Einleger"'),
]
OHNE_BUCHUNGSINHALT = {"kostenbericht", "rechnungsabschluss", "anlage_kontoauszug", "kontostandsmitteilung", "hv_mitteilung",
                       "beratungsprotokoll", "verlustschwellenreport", "vermoegensverwaltung_bericht", "offenlegung",
                       "einlegerinformation", "jahressteuerbescheinigung", "schreiben"}
# Schreiben ohne erkannten Belegtyp: Hinweise im Text (entscheidet zusammen mit dem Dateinamen das Einlesen)
_KENNUNG = re.compile(r"\b(?:[A-Z]{2}[A-Z0-9]{9}\d|WKN:?\s?[A-Z0-9]{6})\b")
_VORGANG = re.compile(r"\bSt(?:ück|ueck|k\.?)\b|\bSTK\b|\bKurs\b|Ausführung|Ausfuehrung|Schlusstag|\bValuta\b", re.I)
_GELD = re.compile(r"(?:Gutschrift|Belastung|zu Ihren Gunsten|zu Ihren Lasten|Betrag)[^\n]{0,60}?\d{1,3}(?:\.\d{3})*,\d\d", re.I)
_MASSNAHME = re.compile(r"Umtausch|\bSplit\b|Aktiensplit|Bezugsrecht|Abspaltung|Fusion|Verschmelzung", re.I)


def schreiben_merkmale(text) -> dict:
    """Nur Wahrheitswerte und ISINs, kein Text: Hinweis auf einen Vorgang (Kennung zusammen mit Stück, Kurs, Ausführung oder
    Valuta; oder Gutschrift/Belastung eines Betrags) und Ankündigung einer Kapitalmaßnahme (Kennung zusammen mit Umtausch,
    Split, Bezugsrecht, Abspaltung, Fusion)."""
    ganz = "\n".join(z[2] for z in text.zeilen)
    kennung = bool(_KENNUNG.search(ganz))
    isins = sorted(set(re.findall(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", ganz)))[:10]
    return {"vorgang": bool(kennung and _VORGANG.search(ganz)) or bool(_GELD.search(ganz)),
            "massnahme": bool(kennung and _MASSNAHME.search(ganz)), "isin": isins}
_ANKER = [(typ, re.compile(m if isinstance(m, str) else m[0]), "" if isinstance(m, str) else m[1]) for typ, m in ANKER]

# Belegtyp -> Leser; Kontoauszug, Bestandsberichte, Erträgnisaufstellung und Ankündigungen eingeschlossen
LESER = {"wertpapierabrechnung": leser_abrechnung.lesen,
         **{t: leser_ertrag.lesen for t in ("dividende", "ausschuettung", "kupon", "vorabpauschale", "thesaurierung",
                                            "kapitalrueckzahlung")},
         "kontoauszug": leser_kontoauszug.lesen, "kundenreporting": leser_bestand.lesen,
         "jahresdepotauszug": leser_bestand.lesen, "ertraegnisaufstellung": leser_ertraegnis.lesen,
         "jahressteuerbescheinigung": leser_ertraegnis.lesen, "kapitalmassnahme": leser_ankuendigung.lesen,
         "ankuendigung_rueckzahlung": leser_ankuendigung.lesen}


def erkenne(text):
    ganz = "\n" + "\n".join(z[2] for z in text.zeilen) + "\n"
    return next((typ for typ, m, danach in _ANKER if (t := m.search(ganz)) and ganz.find(danach, t.end()) >= 0), None)

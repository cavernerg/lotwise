"""Regeln je Buchungsart: Pflicht- und erlaubte Felder (API-Namen), Gruppe, Beschriftung.
Speist die Prüfung (buchen.aus_api) und die allgemeine Eingabemaske (GET /api/regeln)."""
import re
from dataclasses import dataclass

# API-Feld -> (Spalte in buchung, Typ, Beschriftung). Typen: betrag (Euro), stueck, datum, zeit, text, zahl, papier, buchung, auswahl, ja_nein
FELDER = {
    "isin":            ("papier_id", "papier", "Wertpapier"),
    "datum":           ("datum", "datum", "Datum"),
    "zeit":            ("zeit", "zeit", "Uhrzeit"),
    # Kaufdatum bei der früheren Bank, nur beim Eingang; steht in der Spalte ex_tag, die ein Eingang sonst nicht braucht. Vor ex_tag, damit
    # die Spalte bei allen anderen Arten Ex-Tag heißt. `datum` bleibt der Eingangstag: daran ist ein Übertrag zu erkennen.
    "kaufdatum":       ("ex_tag", "datum", "Kaufdatum bei der früheren Bank"),
    "ex_tag":          ("ex_tag", "datum", "Ex-Tag"),
    "datum_von":       ("datum_von", "datum", "Frühester möglicher Tag"),
    "datum_bis":       ("datum_bis", "datum", "Spätester möglicher Tag"),
    "stueck":          ("stueck_e6", "stueck", "Stück"),
    "einheit":         ("einheit", "auswahl", "Einheit"),
    "kurs":            ("kurs", "zahl", "Kurs"),
    "kurs_waehrung":   ("kurs_waehrung", "text", "Kurswährung"),
    "devisenkurs":     ("devisenkurs", "zahl", "Devisenkurs"),
    "brutto":          ("brutto_ct", "betrag", "Betrag vor Abzügen"),
    "stueckzinsen":    ("stueckzinsen_ct", "betrag", "Stückzinsen"),
    "gebuehren":       ("gebuehren_ct", "betrag", "Gebühren"),
    "steuern":         ("steuern_ct", "betrag", "Steuern"),
    "netto":           ("netto_ct", "betrag", "Endbetrag"),
    "betrag_fw_brutto": ("betrag_fw_brutto", "betrag", "Betrag vor Abzügen in Fremdwährung"),
    "betrag_fw_netto": ("betrag_fw_netto", "betrag", "Endbetrag in Fremdwährung"),
    "waehrung_fw":     ("waehrung_fw", "text", "Fremdwährung"),
    "fx_quelle":       ("fx_quelle", "auswahl", "Devisenkurs aus"),
    "einstand_quelle": ("einstand_quelle", "auswahl", "Kaufpreis laut"),
    "herkunft":        ("herkunft", "auswahl", "Herkunft"),
    "unterart":        ("unterart", "text", "Unterart"),
    "verh_z":          ("verh_z", "zahl", "Neue Stücke"),
    "verh_n":          ("verh_n", "zahl", "Für alte Stücke"),
    "gegen_isin":      ("gegen_papier_id", "papier", "Gegenpapier"),
    "gehoert_zu":      ("gehoert_zu", "buchung", "gehört zu Bezug"),
    "storno_von":      ("storno_von", "buchung", "storniert Buchung"),
    "beleg_erwartet":  ("beleg_erwartet", "ja_nein", "Beleg kommt noch"),
    "notiz":           ("notiz", "text", "Notiz"),
}
AUSWAHL = {
    "einheit": ["stueck", "prozent"],
    "fx_quelle": ["beleg", "ezb"],
    "einstand_quelle": ["abrechnung", "steuer", "konto", "rechnerisch", "nennwert", "marktwert", "eigen"],
    "herkunft": ["kauf", "einlieferung", "ohne_beleg", "wahldividende", "bezug", "abspaltung"],
}
# Konto-Posten ohne Wertpapier (Gebühr, Steuer): feste Unterarten, sonst entstünden still neue Summen in `konto`
UNTERARTEN_KONTO = {
    "depotentgelt": "Depotentgelt",
    "entgelt_erstattung_depot": "Erstattung Depotentgelt",
    "depotwechselpraemie": "Depotwechselprämie",
    "quellensteuer_erstattung": "Erstattung Quellensteuer",
    "steuererstattung_wertpapier": "Steuererstattung Wertpapiere",
    "steuererstattung_sonst": "Steuererstattung sonstige",
    "steuerbelastung": "Steuerbelastung",
}
# Höchstlänge freier Texte auf allen Schreibwegen; was hier nicht steht, höchstens TEXT_SONST Zeichen
TEXT_LAENGE = {"notiz": 2000, "grund": 500, "name": 200, "bankname": 200, "basiswert": 200}
TEXT_SONST = 100


def zu_lang(felder) -> dict:
    """{feld: Meldung} für jeden zu langen Text."""
    return {k: f"höchstens {TEXT_LAENGE.get(k, TEXT_SONST):,} Zeichen".replace(",", ".") for k, v in felder.items()
            if isinstance(v, str) and len(v) > TEXT_LAENGE.get(k, TEXT_SONST)}


# Kürzel der Kursquelle, wie Yahoo sie schreibt: SAP.DE, ^GDAXI, EURUSD=X, BRK-B, M&M.NS, GC=F. Es steht als Teil des Pfads in ihrer Adresse.
SYMBOL = re.compile(r"(?=.*[A-Za-z0-9])[A-Za-z0-9.^=&_-]+")
SYMBOL_TEXT = "nur Buchstaben ohne Umlaute, Ziffern und . - = ^ & _"


def symbol_fehler(symbol) -> dict:
    return {} if symbol is None or symbol == "" or SYMBOL.fullmatch(symbol) else {"symbol": SYMBOL_TEXT}


ALLGEMEIN = ("datum", "notiz", "beleg_erwartet", "storno_von")
FW = ("betrag_fw_brutto", "betrag_fw_netto", "waehrung_fw", "fx_quelle", "devisenkurs")


@dataclass(frozen=True)
class Regel:
    art: str
    gruppe: str            # zugang | abgang | ertrag | massnahme | konto
    beschriftung: str
    pflicht: tuple
    erlaubt: tuple         # zusätzlich zu pflicht
    hilfe: str = ""


def _r(art, gruppe, beschriftung, pflicht, erlaubt, hilfe=""):
    erlaubt = tuple(f for f in (*erlaubt, *ALLGEMEIN) if f not in pflicht)
    return art, Regel(art, gruppe, beschriftung, tuple(pflicht), tuple(dict.fromkeys(erlaubt)), hilfe)


_ZU = ("zeit", "kurs", "kurs_waehrung", "brutto", "gebuehren", "steuern", "einstand_quelle", "einheit", "datum_von", "datum_bis", *FW)
_AB = ("zeit", "kurs", "kurs_waehrung", "brutto", "gebuehren", "steuern", "einheit", *FW)
_STZ = ("stueckzinsen",)   # nur Kauf, Verkauf, Rückgabe (Anleihen)
_ER = ("ex_tag", "brutto", "gebuehren", "steuern", "unterart", "stueck", *FW)

REGELN = dict([
    _r("kauf", "zugang", "Kauf", ("isin", "datum", "stueck", "netto"), _ZU + _STZ, "Der Kaufpreis enthält Gebühren und Kaufsteuern."),
    _r("einlieferung", "zugang", "Ins Depot erhalten", ("isin", "datum", "stueck"), ("netto", "kaufdatum", *_ZU),
       "Ohne Angabe gilt der Börsenwert am Eingangstag als Kaufpreis. Kommen die Stücke aus einem deiner eigenen Depots, übernimmt Lotwise "
       "Kaufpreis und Kaufdatum von dort."),
    _r("wahldividende", "zugang", "Aktien statt Dividende", ("isin", "datum", "stueck"), ("netto", "ex_tag", "gegen_isin", *_ZU)),
    _r("bezug", "zugang", "Bezug neuer Aktien", ("isin", "datum", "stueck"), ("netto", *_ZU)),
    _r("abspaltung", "zugang", "Abspaltung", ("isin", "datum", "stueck", "gegen_isin"), ("netto", "ex_tag", *_ZU),
       "Wertpapier ist das neue Papier, Gegenpapier das, aus dem es hervorging. Die Steuer zählt beim Gegenpapier."),
    _r("verkauf", "abgang", "Verkauf", ("isin", "datum", "stueck", "netto"), _AB + _STZ, "Der Erlös ist, was nach Gebühren und Steuern auf dem Konto ankam."),
    _r("rueckgabe", "abgang", "Rückgabe", ("isin", "datum", "stueck", "netto"), _AB + _STZ),
    _r("rueckzahlung", "abgang", "Rückzahlung", ("isin", "datum", "stueck", "netto"), _AB),
    _r("knockout", "abgang", "Knock-out", ("isin", "datum", "stueck", "netto"), _AB, "Trag ein, was du noch bekommen hast; 0 ist erlaubt."),
    _r("auslieferung", "abgang", "Aus dem Depot abgegeben", ("isin", "datum", "stueck"), ("netto", *_AB), "Ohne Betrag gilt der Börsenwert an diesem Tag."),
    _r("dividende", "ertrag", "Dividende", ("isin", "datum", "netto"), _ER),
    _r("ausschuettung", "ertrag", "Ausschüttung", ("isin", "datum", "netto"), _ER),
    _r("kupon", "ertrag", "Zinszahlung", ("isin", "datum", "netto"), _ER),
    _r("kapitalrueckzahlung", "ertrag", "Kapitalrückzahlung", ("isin", "datum", "netto"), _ER),
    _r("bezugsrecht", "ertrag", "Bezugsrechte", ("isin", "datum", "netto"), ("gehoert_zu", *_ER),
       "Beim Verkauf ist der Betrag positiv. Beim Zukauf für einen Bezug trag ihn mit Minus ein und dazu „gehört zu Bezug“."),
    _r("sachdividende", "ertrag", "Sachdividende", ("isin", "datum", "netto"), _ER),
    _r("vorabpauschale", "ertrag", "Vorab-Steuer auf Fonds", ("isin", "datum", "netto"), _ER, "Trag die Steuer mit Minus ein, zum Beispiel −3,60."),
    _r("thesaurierung", "ertrag", "Wiederanlage im Fonds", ("isin", "datum", "netto"), _ER,
       "Wurde Steuer belastet, trag sie mit Minus ein, zum Beispiel −3,60."),
    _r("split", "massnahme", "Split oder Zusammenlegung", ("isin", "datum", "verh_z", "verh_n"), ()),
    _r("kennungswechsel", "massnahme", "Umtausch in ein anderes Papier", ("isin", "datum", "verh_z", "verh_n", "gegen_isin"), (),
       "Wertpapier ist das neue Papier, Gegenpapier das alte."),
    _r("gebuehr", "konto", "Gebühr", ("datum", "netto"), ("isin", "unterart", "brutto"), "Ohne Wertpapier brauchst du die Unterart."),
    _r("steuer", "konto", "Steuer", ("datum", "netto"), ("isin", "unterart", "brutto"), "Ohne Wertpapier brauchst du die Unterart."),
])


def regeln_json():
    """Form für GET /api/regeln (allgemeine Maske)."""
    return {
        "arten": {a: {"gruppe": r.gruppe, "beschriftung": r.beschriftung, "pflicht": list(r.pflicht),
                      "erlaubt": list(r.erlaubt), "hilfe": r.hilfe} for a, r in REGELN.items()},
        "unterarten_konto": [{"wert": w, "beschriftung": t} for w, t in UNTERARTEN_KONTO.items()],
        "felder": {f: {"typ": typ, "beschriftung": text, **({"werte": AUSWAHL[f]} if f in AUSWAHL else {})}
                   for f, (_, typ, text) in FELDER.items()},
    }

"""Muster für die Frage `derselbe_umsatz` (Kontoauszug in zwei Textfassungen) für Musterserver und tests/oberflaeche.
Ein erfundener Kontoauszug als PDF mit zwei gleichen Depotentgelten wird eingelesen; beim Neulesen ist der Text
beider Umsätze anders, Tag, Valuta, Betrag und Währung gleich: die Umsätze lassen sich nicht eindeutig zuordnen.
Ergebnis: zwei Fragen `unbekanntes_layout`/`derselbe_umsatz` (je neue Position) und zwei `neu_gelesen` (je alter Umsatz).

    from tests.muster.derselbe_umsatz import einrichten
    ids = einrichten(con, belege_ordner)       # {"dokument_id": …, "derselbe_umsatz": [id, id], "neu_gelesen": [id, id]}
"""
import copy

from lotwise.einlesen import annahme, depots
from tests.muster import pdf

TEXT = "Wertpapier-Depot 999 9999999 01 Basispreis"
ENTGELT = ("10.03.2026", "10.03.2026", "- 12,34", [TEXT])


def einrichten(con, ordner, konto="9999999 03", depot="eigen") -> dict:
    from tests.test_lesen_konto import auszug
    depots.konto_zuordnen(con, konto, depot)
    datei = pdf.pdf(auszug(ENTGELT, ENTGELT))
    dok = annahme.einreichen(con, [("Kontoauszug Depotentgelt.pdf", datei)], ordner)["dateien"][0]["dokument_id"]
    gelesen = annahme._lesen_im_kind(datei)
    neu = copy.deepcopy(gelesen)
    for i, u in enumerate(neu["extrakt"]["konto_umsaetze"]):
        u["text"] = f"{u.get('text') or ''} Fassung {i + 2}"          # zweite Textfassung: anderer Text, gleiche Werte
    annahme.neu_lesen(con, dok, ordner, lesen=lambda _daten: neu)
    fragen = lambda u: [r[0] for r in con.execute(
        "SELECT id FROM pruefpunkt WHERE dokument_id = ? AND unterart = ? AND status = 'offen' ORDER BY id", (dok, u))]
    return {"dokument_id": dok, "derselbe_umsatz": fragen("derselbe_umsatz"), "neu_gelesen": fragen("neu_gelesen")}

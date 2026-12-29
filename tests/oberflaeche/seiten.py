"""Alle Seiten der Oberfläche, für Tests der Gestaltungsrichtlinie (docs/gestaltung.md): was hier steht, wird überall geprüft.
test_richtlinie.py verlangt, dass jede Seite aus texte.js und jeder Reiter der Einstellungen hier vorkommt."""
import muster_server as ms
from lotwise import db
from lotwise.einlesen import kontobuchungen
from tests.muster import kontobewegungen

KAUF, PAPIER, OHNE_PREIS = "#/kaeufe?k=3", "#/papier/ZZ00POLA0004", "#/papier/ZZ00LIND0009"
SEITEN = {
    "uebersicht": "#/uebersicht", "kaeufe": "#/kaeufe", "kaeufe-einzeln": "#/kaeufe?g=kauf", "kauf": KAUF, "papier": PAPIER,
    "papier-ohne-preis": OHNE_PREIS, "papier-unbekannt": "#/papier/ZZ00GIBTS0000", "charts": "#/charts", "charts-vergleich": "#/charts/vergleich", "ertraege": "#/ertraege", "belege": "#/belege", "belege-alle": "#/belege?t=alle",
    "belege-erledigt": "#/belege?t=erledigt", "abgleich": "#/belege?t=bank", "umsaetze": "#/umsaetze", "umsaetze-liste": "#/umsaetze?uf=a%3Dliste",
    "umsaetze-konten": "#/umsaetze?uf=a%3Dkonten",
    "einstellungen": "#/einstellungen", "einstellungen/depots": "#/einstellungen/depots", "einstellungen/papiere": "#/einstellungen/papiere", "einstellungen/berechnung": "#/einstellungen/berechnung",
    "einstellungen/benachrichtigungen": "#/einstellungen/benachrichtigungen", "einstellungen/daten": "#/einstellungen/daten", "importvorschau": "#/einstellungen/daten?vorschau",
    "einstellungen/mcp": "#/einstellungen/mcp", "einstellungen/darstellung": "#/einstellungen/darstellung",
    "einstellungen/ueber": "#/einstellungen/ueber", "konto": "#/konto", "konten": "#/konten", "mehr": "#/mehr", "hilfe": "#/hilfe",
}


IMPORT = """Datum;Art;Konto;Betrag;Währung
2026-01-05;Einzahlung;Tagesgeld;1000;EUR
2026-02-05;Auszahlung;Dollarkonto;250,50;USD
2026-02-31;Einzahlung;Tagesgeld;10;EUR
"""


def _importvorschau(p):
    p.set_input_files("#importDatei", files=[{"name": "zahlungen.csv", "mimeType": "text/csv", "buffer": IMPORT.encode()}])
    p.locator("#importVorschau tbody tr").first.wait_for()


# Zustände, die erst eine Handlung zeigt: Seite.oeffne führt sie nach dem Laden aus
SCHRITTE = {SEITEN["importvorschau"]: _importvorschau}

# Fenster, die man oft öffnet: Fall → was sie öffnet
_EINGABE, _KONTO = "(await import('/js/ansichten/eingabe.js'))", "(await import('/js/ansichten/kontobuchung.js'))"
_NR = "(await (await fetch('/api/kontobuchungen?aktiv=alle')).json()).buchungen.find(b => b.aktiv === %s).id"
FENSTER = {
    "kauf": _EINGABE + ".allgemeineMaske({ art: 'kauf' })",
    "verkauf": _EINGABE + ".allgemeineMaske({ art: 'verkauf' })",
    "dividende": _EINGABE + ".allgemeineMaske({ art: 'dividende' })",
    "hinzufuegen": "document.querySelector('#einBtn, #einBtn2').click()",
    "melden": "[...document.querySelectorAll('#meldenBei')].pop().click()",
    "einzahlung": _KONTO + ".kontobuchungDialog({ art: 'einzahlung' })",
    "auszahlung": _KONTO + ".kontobuchungDialog({ art: 'auszahlung' })",
    "kontobuchung-aendern": _KONTO + ".kontobuchungOeffnen(" + _NR % "true" + ")",          # mit Verlauf
    "kontobuchung-zurueckgenommen": _KONTO + ".kontobuchungOeffnen(" + _NR % "false" + ")",
}


def konto_einrichten(env):
    """Kontoauszüge und zwei Buchungen von Hand: eine zählt, eine ist zurückgenommen."""
    con = db.oeffnen(ms.datenbank(env))
    kontobewegungen.einrichten(con, ms.datenbank(env).parent / "belege")
    kontobuchungen.anlegen(con, {"art": "einzahlung", "datum": "2026-01-05", "betrag": 1000, "notiz": "Startgeld",
                                 "konto_neu": {"name": "Tagesgeld", "waehrung": "EUR"}}, trotzdem=True)
    konto = f"konto:{kontobuchungen.konto_mit_name(con, 'Tagesgeld', 'EUR')}"
    weg = kontobuchungen.anlegen(con, {"art": "auszahlung", "datum": "2026-02-05", "betrag": 70, "konto": konto}, trotzdem=True)
    kontobuchungen.ausser_kraft(con, weg, "Test")
    con.close()

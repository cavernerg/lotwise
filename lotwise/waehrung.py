"""Was als Währung gilt: genau drei Großbuchstaben (USD). Wo ein Kurs notiert, dazu „GBp“, wie die Kursquelle Pence nennt (1/100 GBP).

Geprüft wird an jedem Eingang (Papier, Buchung, Importe, Gesamtexport, Belege, Kursquelle) und noch einmal im Kurslauf: Dort stehen
die Währungen aller Konten in einer gemeinsamen Anfrage. Falsche Werte, die schon in einer Datenbank stehen, ändert Lotwise nie,
auch nicht beim Einspielen ihres Gesamtexports (datei_gesamt.ALTE_WAEHRUNG);
`ungueltige` nennt sie für den Abgleich, immer ohne den Wert."""
import re

FORM = re.compile(r"[A-Z]{3}")
PENCE = "GBp"
TEXT = "drei Großbuchstaben, z. B. USD"
MAX_BEI = 5
_FELDER = {                                 # Feld -> (Wert, wo er steht) je Zeile
    "bankkonto.waehrung": "SELECT waehrung, nummer FROM bankkonto ORDER BY nummer",
    "bestand_bank.kurs_waehrung": "SELECT DISTINCT b.kurs_waehrung, coalesce(p.isin, b.kennung_roh) FROM bestand_bank b "
                                  "LEFT JOIN papier p ON p.id = b.papier_id WHERE b.kurs_waehrung IS NOT NULL ORDER BY 2",
    "buchung.kurs_waehrung": "SELECT b.kurs_waehrung, p.isin FROM buchung b LEFT JOIN papier p ON p.id = b.papier_id "
                             "WHERE b.aktiv = 1 AND b.kurs_waehrung IS NOT NULL ORDER BY p.isin",
    "buchung.waehrung_fw": "SELECT b.waehrung_fw, p.isin FROM buchung b LEFT JOIN papier p ON p.id = b.papier_id "
                           "WHERE b.aktiv = 1 AND b.waehrung_fw IS NOT NULL ORDER BY p.isin",
    "papier.waehrung": "SELECT waehrung, isin FROM papier ORDER BY isin",
}
NOTIERT = {"papier.waehrung", "kurs.waehrung", "buchung.kurs_waehrung", "bestand_bank.kurs_waehrung"}


def gueltig(w) -> bool:
    return isinstance(w, str) and FORM.fullmatch(w) is not None


def notierung(w) -> bool:
    """Währung eines Kurses oder Papiers: auch Pence."""
    return w == PENCE or gueltig(w)


def passt(feld, w) -> bool:
    """feld: Tabelle.Spalte."""
    return notierung(w) if feld in NOTIERT else gueltig(w)


def ungueltige(con) -> list[dict]:
    """[{"art", "feld", "anzahl", "bei"}]: Felder mit falschen Währungen und wo sie stehen (ISIN bzw. Endung der Kontonummer)."""
    from lotwise.einlesen.depots import maskiert
    aus = []
    for feld, sql in _FELDER.items():
        wo = [x for w, x in con.execute(sql) if not passt(feld, w)]
        if wo:
            bei = dict.fromkeys(maskiert(x) if feld == "bankkonto.waehrung" else x for x in wo if x)
            aus.append({"art": "waehrung_ungueltig", "feld": feld, "anzahl": len(wo), "bei": list(bei)[:MAX_BEI]})
    return aus

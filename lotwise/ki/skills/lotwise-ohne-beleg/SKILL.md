---
name: lotwise-ohne-beleg
description: Käufe, Verkäufe, Dividenden oder Bestände ohne Bankbeleg in Lotwise erfassen, als CSV-Import oder einzelne Buchung. Nutze dies, wenn der Nutzer Vorgänge aus einer Tabelle, aus einem anderen Programm (Portfolio Performance, Wealthfolio) oder aus der Erinnerung eintragen will oder Einzahlungen und Auszahlungen nennt.
---

# Vorgänge ohne Beleg erfassen

Ein paar einzelne Vorgänge: `buchung_anlegen`. Ab etwa fünf: eine CSV-Datei, denn sie lässt sich als Ganzes prüfen und zurücknehmen.

## Vorher

1. Such mit `buchungen` und `pruefliste`, ob der Vorgang schon da ist oder eine Frage dazu wartet. Zu einer offenen Frage gehört
   `frage_beantworten`, sonst bleibt sie stehen.
2. Frag, ob es den Beleg bei der Bank noch gibt. Ein Beleg ist immer besser als eine Eingabe von Hand.
3. Klär je Vorgang: Datum, Art, ISIN, Stückzahl, Betrag samt Gebühren, Depot. Was fehlt, fragst du. Schätzwerte kennzeichnest du.

## CSV

1. `import_vorlage` liefert Kopfzeile, Regeln und Beispiele. Halte dich an die Spaltennamen.
2. Schreib in die Notiz jeder Zeile, woher die Angabe stammt, zum Beispiel „laut Nutzer, Depotübersicht Ende 2019“.
3. `import_vorschau` mit `inhalt`. Kommt unter `fragen` etwas zurück (Komma oder Punkt, Reihenfolge des Datums), frag den Menschen, wenn die
   Datei es nicht eindeutig zeigt, und ruf mit `optionen` noch einmal auf.
4. Lies jede Zeile:
   - `neu`: kommt dazu.
   - `schon_gebucht`: ist da, nichts tun.
   - `doppelt_verdacht`: eine ähnliche Buchung gibt es schon. Nur übernehmen, wenn der Mensch sagt, dass es ein weiterer Vorgang ist,
     dann mit `vorschau_id`, `auswahl` und `bestaetigt: true`.
   - `papier_unbekannt`: Papier prüfen und bei der Übernahme unter `papiere` nennen.
   - `nicht_lesbar`: Zeile berichtigen und neu prüfen.
5. Zeig dem Menschen die Zusammenfassung. Steht etwas unter `ueberverkauf`, fehlt ein früherer Kauf: erst den klären.
6. `import_uebernehmen` mit der `vorschau_id`. Ohne `auswahl` kommen nur die Zeilen mit `neu`. Sagt der Fehler `veraltet`
   oder `schon_gebucht`, hat sich seit der Vorschau etwas geändert: neue Vorschau, nichts erzwingen.
7. War es falsch: geh den Weg, den `zuruecknehmen` nennt, nach Zustimmung. Das ist `import_zuruecknehmen` für alles auf einmal oder
   `buchung_ausser_kraft` je Buchung.

Beträge sind in Euro. Dateien aus Portfolio Performance und Wealthfolio liest Lotwise direkt, du musst sie nicht umschreiben.

## Einzelne Buchung

`netto` ist beim Kauf alles, was bezahlt wurde, beim Verkauf und bei Erträgen die Gutschrift. Kennst du Kurswert und Gebühren, gib auch
`brutto` und `gebuehren` an; die Summe muss aufgehen. Lehnt Lotwise wegen einer ähnlichen Buchung ab, sieh sie dir an, bevor du
`trotz_aehnlicher` setzt.

## Einzahlungen und Auszahlungen

Ohne Kontoauszug schätzt Lotwise das investierte Kapital. Weiß der Mensch, wann er wie viel eingezahlt oder entnommen hat, trag es mit
`kontobuchung_anlegen` ein: Name des Bankkontos, Datum, Betrag in der Währung des Kontos. Viele davon gehen in der CSV mit `einzahlung` und
`auszahlung` in der Spalte Konto. Gemeint ist nur Geld von außen, nicht die Bezahlung eines Kaufs. Kommt später der Kontoauszug, bestätigt er
sie, und nichts zählt doppelt. War eine falsch: `kontobuchung_ausser_kraft`, nach Zustimmung.

## Bestand ohne Vorgeschichte

Sind nur Stückzahlen bekannt, nicht aber die Käufe, buche eine `einlieferung` zum frühesten belegten Tag. Den Kaufpreis klärt die
Anleitung einstand.

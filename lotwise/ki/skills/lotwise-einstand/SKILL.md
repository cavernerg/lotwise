---
name: lotwise-einstand
description: Fehlenden oder falschen Kaufpreis (Einstand, Anschaffungskosten, cost basis) in Lotwise klären. Nutze dies, wenn ein Kaufpreis nach Depotübertrag, Einlieferung, Abspaltung oder Wahldividende fehlt oder nicht stimmt oder eine Frage nach dem Kaufpreis in der Prüfliste steht.
---

# Den Kaufpreis klären

Ohne Kaufpreis rechnet Lotwise für diesen Kauf keinen Gewinn und keine Rendite; im Depotwert und bei den Erträgen zählt er trotzdem mit. Ein
falscher Kaufpreis ist schlimmer als ein offener. In den Werkzeugen heißt er `einstand`, bei einer Buchung `netto`.

## Quellen, die beste zuerst

1. **Abrechnung des ursprünglichen Kaufs**, auch von einer früheren Bank. Hochladen oder den Wert eintragen.
2. **Mitteilung der Bank** zum Übertrag, Steuerbescheinigung, Erträgnisaufstellung oder die Abrechnung eines späteren Verkaufs: Dort steht
   der steuerliche Einstandswert. Trag ihn mit `einstand_eintragen` und `laut_steuerunterlage: true` ein.
3. **Angabe des Menschen.** Im Grund nennen.
4. **Börsenwert am Tag des Zugangs**, wenn es keinen Kaufpreis gab oder er nicht zu ermitteln ist, etwa bei einer Dividende in Aktien.
   Antwort `marktwert` auf die offene Frage. Das geht nur, wenn Lotwise einen Kurs für diesen Tag hat; sonst hilft die Anleitung kurse.

## Regeln

- Der Kaufpreis gilt für die **ganze Buchung**, nicht je Stück, und enthält die Gebühren.
- Nimm nie den Wert aus einem Depotauszug, der mehr als sieben Tage nach dem Zugang liegt. Bis dahin hat sich der Kurs bewegt.
- Eine einbehaltene Steuer ist nur eine **Gegenprobe**: Verkaufserlös minus Kaufpreis, davon rund ein Viertel plus Zuschläge. Passt das grob,
  ist der Kaufpreis glaubhaft. Rechne ihn nicht daraus zurück; Freibetrag und Verluste verfälschen das Ergebnis.
- Ein Übertrag zwischen zwei Depots des Menschen in Lotwise nimmt Kaufpreis und Kaufdatum von selbst mit. Trag dort nichts ein. Hat der Mensch
  etwas anderes eingetragen, fragt Lotwise nach: `uebernehmen` nimmt die Werte des alten Depots, `stimmt` lässt den Eintrag.
- Bei einer Abspaltung verteilt sich der Kaufpreis der Mutter. Hat die Bank eine Aufteilung mitgeteilt, gilt die.

## Der Mensch entscheidet, wenn

- mehrere Quellen verschiedene Werte nennen,
- nur eine Schätzung möglich ist,
- es um geerbte oder geschenkte Papiere geht. Dort zählt oft der Kaufpreis des Vorbesitzers.

## Eintragen

Mit offener Frage und Vorschlag: `frage_beantworten`. Sonst `einstand_eintragen` mit der Nummer der Buchung, dem Wert und einem Grund, der
die Quelle nennt. Ein erfundenes Beispiel: „Kaufpreis laut Übertragsmitteilung der früheren Bank vom 3. April“. Bei verborgenen Beträgen trägt
der Mensch den Wert selbst in Lotwise ein; sag ihm, bei welchem Papier und welchem Datum.

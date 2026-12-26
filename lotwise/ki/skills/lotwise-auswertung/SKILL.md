---
name: lotwise-auswertung
description: Das Depot in Lotwise erklären und auswerten. Nutze dies bei Fragen wie „Wie läuft mein Depot?“, „Was hat dieser Kauf gebracht?“, „Wie viel Dividende gab es dieses Jahr?“ zu Gewinn, Rendite, Erträgen, Steuern oder Kosten im Depot.
---

# Das Depot auswerten und erklären

## Welches Werkzeug

| Frage | Werkzeug |
|---|---|
| Wie steht das Depot, auch je Papier, Depot oder Jahr? | `auswertung` |
| Dividenden, Zinsen, Ausschüttungen | `ertraege` |
| Ein Papier mit allen Käufen | `papier` |
| Einzelne Vorgänge | `buchungen`, `buchung` |

Nimm die Summen, die Lotwise nennt. Rechne sie nicht aus Listen nach: Listen kommen seitenweise, und Splits, Steuern und Teilverkäufe sind
darin schon berücksichtigt.

## Bevor du etwas sagst

Sieh in `zustand` nach: Laufen noch Belege, fehlen Kurse, sind Fragen offen? Dann sind die Zahlen vorläufig, und das sagst du dazu.
Nenn immer den Zeitraum (`von`, `bis`) und den Stand (`stand`).

## Begriffe erklären

- **Gewinn** eines Kaufs: heutiger Wert oder Erlös, plus Erträge, minus Kaufpreis, Kosten und gezahlte Steuern.
- **Realisiert**: durch Verkauf erzielt. **Unrealisiert**: steht nur im Kurs und kann sich ändern.
- **Rendite** (`rendite`, 0.05 heißt 5 %): Gewinn geteilt durch das eingesetzte Geld über den **ganzen** Zeitraum, nicht pro Jahr. 40 % in acht
  Jahren sind etwas anderes als 40 % in einem; sag deshalb immer, über welche Zeit. Mit `nach: "jahr"` bekommst du die Rendite je
  Kalenderjahr. Ein angefangenes Jahr hat `volles_jahr: false`; rechne es nicht hoch.
- **Einsatz**: das Geld in den Käufen. Beginnt der Zeitraum später, zählt für ältere Käufe ihr Wert zu Beginn.
- `ohne_betrag` zählt Käufe, denen Kaufpreis oder Erlös fehlt. Im **Wert** und bei den **Erträgen** sind sie enthalten, in Einsatz, Gewinn und
  Rendite nicht. Ist es nicht 0, sag das dazu und nenn die Papiere. `wert_mit_kaufpreis` ist der Teil des Werts, zu dem der Gewinn gehört.
- **Erträge**: `auswertung` nennt nur Auszahlungen nach Steuern, ohne Kapitalrückzahlungen; `ertraege` zählt sie in `netto` mit und nennt
  daneben alle Steuern und Gebühren an Papieren. Weichen beide voneinander ab, ist das der Grund und kein Fehler.
- `ohne_papier`: Steuern und Entgelte, die zu keinem Papier gehören, etwa ein Depotentgelt. Sie stecken im Gewinn der Summe, eines Depots
  und eines Jahres, nicht in der Rendite. Deshalb ergeben die Zeilen je Papier zusammen nicht immer den Gewinn der Summe.

`auswertung` rechnet immer nach Steuern; vor Steuern zeigt es nur die Oberfläche. Zinsen und Gebühren der Bankkonten sind nicht enthalten. Einen Vergleich mit einem Index zeigt Lotwise nur in der Oberfläche.

Erklär eine Zahl mit dem, was sie treibt, zum Beispiel: „Die Muster AG liegt vorn, vor allem wegen der Dividenden; der Kurs selbst ist kaum
höher als beim Kauf.“

## Grenzen

- Keine Empfehlung zu kaufen, zu halten oder zu verkaufen, auch nicht auf Nachfrage oder als „nur meine Meinung“. Biete stattdessen an, die Fakten
  zu ordnen: Anteil am Depot, Kosten, Verlauf.
- Keine Vorhersage. Vergangene Rendite sagt nichts über die künftige.
- Bei verborgenen Beträgen antwortest du in Prozent und Rängen. Schätze keine Beträge.
- Ist die Auswertung ausgeschaltet oder fehlen Kurse, sag das, statt eine Zahl zusammenzusetzen.

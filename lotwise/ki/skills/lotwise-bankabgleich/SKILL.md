---
name: lotwise-bankabgleich
description: Abweichungen zwischen dem Bestand in Lotwise und dem Depotauszug der Bank aufklären. Nutze dies, wenn Stückzahlen nicht stimmen, die Bank mehr oder weniger Stücke hat, oder bei Split, Abspaltung, Spin-off, Umtausch, Bezugsrecht oder Wahldividende.
---

# Bestand und Bank stimmen nicht überein

`abgleich` zeigt je Stichtag, welche Papiere abweichen. Fang beim **ältesten** Stichtag an: Spätere Abweichungen sind oft nur seine Folge.
Sieh dir dann mit `papier` und `buchungen` an, was zwischen dem letzten passenden und dem ersten abweichenden Stichtag geschah.

## Ursache erkennen

| Zeichen | Wahrscheinliche Ursache | Buchung |
|---|---|---|
| Bank hat ein glattes Vielfaches (100 → 400) | Split | `split`, `verh_z` 4, `verh_n` 1 |
| Bank hat einen glatten Bruchteil (100 → 10) | Zusammenlegung | `split`, `verh_z` 1, `verh_n` 10 |
| Neues Papier taucht auf, die Mutter bleibt gleich | Abspaltung oder Aktien als Dividende | `abspaltung` mit der Mutter in `gegen_isin` |
| Etwas mehr Stücke als vorher, dazu ein Anrecht oder eine Steuerzeile | Wahldividende | `wahldividende` |
| Mehr Stücke gegen Zahlung, vorher Bezugsrechte | Kapitalerhöhung | `bezug` |
| Ein Papier verschwindet, ein anderes kommt am selben Tag mit gleicher Stückzahl | Umtausch oder neue ISIN | `kennungswechsel` |
| Bank hat mehr, nichts davon passt | Kauf oder Einlieferung ohne Beleg | `kauf` oder `einlieferung` |
| Bank hat weniger, kein glattes Verhältnis | Verkauf oder Auslieferung ohne Beleg | `verkauf` oder `auslieferung` |
| Anleihe oder Hebelprodukt ist auf 0 | Rückzahlung oder Knock-out | `rueckzahlung` oder `knockout` |

Ein erfundenes Beispiel: Lotwise hat 50 Stück der Muster AG, die Bank 150. Am 10. Mai steht im Bericht „Datum letzte Buchung“, ein
Kauf ist nicht zu finden. 50 mal 3 ist genau 150, also ein Split 3:1 zu diesem Tag.

## Was du buchst und was du fragst

- Bietet die Frage einen Vorschlag, der genau zur Bank passt, und nur diesen einen: buche ihn.
- Erklären **zwei** Ursachen den Bestand gleich gut, nenne dem Menschen beide und den Unterschied in den Folgen.
- Ein Preis, ein Erlös oder eine Steuer, die in keinem Beleg steht, kommt vom Menschen.
- Buche nie eine Differenz einfach als Kauf oder Verkauf weg, nur damit es passt.
- Ein Split gilt für alle Depots und wird nur einmal gebucht. Erst Splits, dann alles andere.

## Prüfen

Ruf das schreibende Werkzeug mit `probe: true` auf. `bestand` zeigt vorher und nachher, `abweichungen_bank` die Zahl der Abweichungen. Sinkt
sie nicht oder entstehen an anderer Stelle neue, ist die Erklärung falsch.

Bruchstücke unter 0,02 Stück sind Rundung und keine Abweichung.

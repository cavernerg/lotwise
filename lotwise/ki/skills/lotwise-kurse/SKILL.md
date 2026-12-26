---
name: lotwise-kurse
description: Fehlende, veraltete oder falsche Kurse in Lotwise beheben. Nutze dies, wenn ein Papier keinen Kurs hat, der Wert unplausibel wirkt, das Kurssymbol falsch ist, ein Kurs von Hand eingetragen werden soll oder der Kurslauf einen Split meldet.
---

# Kurse in Ordnung bringen

## Finden

`papiere` zeigt je Papier `kursstand` und `kurs_veraltet`. In der `pruefliste` stehen Fragen zu Kursen, die sprunghaft oder weit weg von denen
der Bank sind.

## Ursache

1. **Kein Symbol oder das falsche.** Häufigster Fall. Ein gutes Symbol passt zu Papier, Börse **und** Währung. Vergleiche den Kurs, den
   `papier` zeigt, mit dem der Bank am selben Tag. Ändern: `papier_aendern` mit `symbol` und `kursquelle: "yahoo"`. Es wirkt beim nächsten
   Kurslauf; prüfe es danach.
2. **Andere Währung.** Ein Faktor um 1,1 oder 0,9 deutet auf Dollar statt Euro, ein Faktor 100 auf Pence statt Pfund.
3. **Split nicht gebucht.** Der Kurs springt auf die Hälfte, ein Viertel oder ein Zehntel. Dann ist nicht der Kurs falsch, sondern die
   Stückzahl: `sammelfenster` (splits), dann `splits_buchen`.
4. **Keine Quelle.** Zertifikate, manche Fonds und nicht mehr gehandelte Papiere. `kursquelle: "bank"` nimmt die Kurse aus den Depotauszügen,
   `"hand"` nur die eingetragenen.

## Kurs von Hand

`kurs_von_hand` ist der letzte Ausweg, für einzelne Tage. Er gilt **je Stück** in der genannten Währung, geht jedem anderen Kurs dieses Tages vor
und lässt sich nur ersetzen, nicht löschen.

- Der Kurs stammt vom Menschen, aus einem Beleg oder einer Quelle, die du nennst. Nie aus deinem Gedächtnis.
- Bei Anleihen ist der Kurs ein Prozentsatz, zum Beispiel 98.5.
- Weicht er um mehr als 20 % vom nächsten bekannten Kurs ab, lehnt Lotwise ab. Prüfe Währung und Split, bevor du `trotz_abweichung` setzt.
- Zeig ihn dem Menschen vorher mit `probe: true` und setz `bestaetigt` erst nach seinem Ja.

## Frage zu einem unplausiblen Kurs

`kurs_ok`: der Kurs stimmt. `sperren`: diesen Kurs nicht verwenden. `handkurs`: mit `kurs` einen eigenen oder mit `bankkurse: true` die Kurse der Bank
nehmen. Jede dieser Antworten nimmt `frage_wieder_oeffnen` zurück, die späteste zuerst. Stimmt kein Kurs des Papiers, ist das Symbol falsch: erst das ändern, dann die Frage beantworten.

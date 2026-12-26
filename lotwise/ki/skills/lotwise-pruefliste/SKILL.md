---
name: lotwise-pruefliste
description: Offene Fragen der Prüfliste in Lotwise abarbeiten. Nutze dies, wenn der Nutzer Prüfpunkte, offene Fragen, ungeklärte Belege oder Vorschläge im Depot klären will, und um zu wissen, welche Werte eine Antwort braucht.
---

# Offene Fragen klären

## Reihenfolge

`pruefliste` nennt den nächsten Schritt. Spring nicht voraus, denn frühere Antworten lösen oft spätere Fragen:

1. **Zuordnungen**: `sammelfenster` (zuordnungen), `nummern_zuordnen`
2. **Papiere**: `sammelfenster` (papiere), `offene_papiere_anlegen`; hier stehen nur die, die Lotwise nicht selbst angelegt hat (Verdacht auf ein Anrecht oder ein vorhandenes Papier)
3. **Splits**: `sammelfenster` (splits), `splits_buchen`
4. **Sichere Vorschläge**: `sammelfenster` (sicher), dem Menschen zeigen, `sichere_vorschlaege_buchen`
5. **Fälle**: jede Frage einzeln mit `frage`, dann `frage_beantworten`
6. **Schreiben**: Werbung und Bedingungen mit `schreiben_ablegen`

Nach den Schritten 1 bis 3 wartest du, bis `zustand` bei `belege.wartend` 0 meldet.

Fragen unter „wartend“ lösen sich von selbst, sobald ein anderer Beleg kommt. Lass sie stehen.
Nennt eine davon `wartet_beleg`, ist ihr Beleg schon da. Steht dort `antwort_noetig`, beantworte zuerst die Frage `frage_id`, dann löst auch sie sich.

## Was Lotwise von selbst getan hat

Lotwise legt das erste Depot an, ordnet Konten zu, legt Papiere an und bucht Splits und Zeilen des Kontoauszugs, wenn alles feststeht.
`beleg_hochladen` nennt unter `von_selbst_getan`, was durch dein Hochladen geschah: Sag es dem Menschen.
`zustand` zählt alles unter `pruefliste.von_selbst`, `pruefliste` mit `bereich: "von_selbst"` zeigt jedes einzeln. Zweifelt der Mensch an einem,
ruf das Werkzeug auf, das dort unter `selbst.rueckweg` steht, mit den `eingaben`; was unter `fehlt` steht, ergänzt du. Danach ist die Frage
wieder offen, und Lotwise tut es nicht noch einmal. Ein Papier wird mit dem richtigen zusammengeführt; `papier_trennen` macht das rückgängig.
Steht unter `rueckweg` statt eines Werkzeugs ein `hinweis`, sag ihn dem Menschen und such keinen Umweg; in Lotwise geht es unter „Erledigte Fragen“.
Ein Depot oder Konto hat Lotwise von selbst zugeordnet; zurücknehmen kann es der Mensch in der Oberfläche oder ein Schlüssel mit dem Recht für
Schritte ohne Rückweg.
Meldet der Aufruf `ueberverkauf`, braucht eine spätere Buchung die Stücke: Zeig sie dem Menschen, denn sie muss zuerst zurück.

## Eine einzelne Frage

1. `frage` lesen: Was ist unklar, was steht in `quelle`, was in `eintrag`, was ist `abweichend`, welche Vorschläge gibt es?
2. Den Beleg mit `beleg` ansehen, die Nachbarn mit `buchungen` (gleiches Papier, Tage davor und danach).
3. Passt ein Vorschlag, nimm sein Kennzeichen als `vorschlag`. Was unter `fehlt` steht, ergänzt du in `werte.buchung`, zum Beispiel
   `{"buchung": {"netto": 1234.56}}`.
4. Passt keiner, wähle eine der `antworten` und gib die Werte aus der Tabelle mit. Unter `eigene` stehen Antworten, bei denen der Mensch
   den Wert selbst nennt.
5. Bist du nicht sicher, frag den Menschen. Eine offene Frage ist besser als eine falsche Buchung.

## Welche Antwort welche Werte braucht

| Worum es geht | Antworten und ihre `werte` |
|---|---|
| Beleg nicht sicher gelesen | `so_buchen` ohne Werte; `werte_buchen` mit `buchung`; `ablegen`, wenn nichts zu buchen ist; `ignorieren` |
| Buchung zum Beleg außer Kraft oder geändert | `so_buchen` ohne Werte: setzt sie wieder in Kraft, eine geänderte bleibt, wie sie ist; `ignorieren`, wenn sie außer Kraft bleiben soll |
| Rechenprobe geht nicht auf | `beleg_stimmt` (mit `trotzdem: true` erst nach Rückfrage); `korrigieren` mit `buchung`; `ignorieren` |
| Unbekanntes Papier | `anlegen` mit `papier`; `kennung_von` mit `isin` des vorhandenen Papiers und `typ`; `ignorieren` |
| Vielleicht doppelt | `gleich` mit `buchung_ids`: Die Buchung bekommt die Werte des Belegs; `behalten`: derselbe Vorgang, die Werte der Buchung bleiben; `teil` mit `buchung_id`; `weiterer` ohne Werte; `fassung` mit `dokument_id` |
| Einzahlung oder Auszahlung von Hand und Kontoauszug | `dieselbe` mit `bewegung` aus `zeilen`, oder mit `kontobuchung`, wenn eine Zeile auf mehrere Buchungen passt; `andere`, wenn es zwei Zahlungen sind; `ausser_kraft` |
| Zwei Fassungen eines Belegs | `fassung_neu`: die Buchung bekommt die neuen Werte; `fassung_alt`: alles bleibt; `auszug_neu`: Die neue Fassung eines Kontoauszugs gilt; `weiterer`, wenn beide zählen |
| Buchung und ihr Beleg nennen verschiedene Werte | `laut_beleg`; `behalten` |
| Eingang ohne Beleg | `von_hand` mit `buchung`; `gehoert_zu` mit `buchung_id`; `ignorieren` |
| Beleg fehlt | `von_hand` mit `buchung`; `gehoert_zu` mit `buchung_id`; `kommt_nicht`; `ignorieren` |
| Kontoauszug und Buchung nennen verschiedene Beträge | `betrag` mit `netto`, dem richtigen Betrag; `gehoert_zu` mit `buchung_id`; `ignorieren` |
| Kapitalmaßnahme | `wie_vorschlag`; `andere_art` mit `buchung`; `ignorieren` |
| Kaufpreis oder Erlös fehlt | `wert_ea` oder `wert` mit `netto`; `marktwert` |
| Tag einer Wahldividende | `anderer_tag` mit `datum`; `ignorieren` lässt den Tag, wie er ist |
| Anrecht vielleicht am falschen Papier | `anderes_papier` mit `isin`; `stimmt` |
| Kaufpreis oder Kaufdatum weicht vom alten eigenen Depot ab | `uebernehmen`; `stimmt`; `wert` mit `netto` |
| Bestand weicht von der Bank ab | `von_hand` mit `buchung`; `quittieren`; `ignorieren` |
| Kurs unplausibel | `kurs_ok`; `sperren`; `handkurs` mit `kurs` und freiwillig `tag`, oder mit `bankkurse: true` |
| Kurs plötzlich etwa 100-mal so hoch oder niedrig | `prozent`, wenn die Quelle in % vom Nennwert rechnet; `je_stueck`, wenn in Geld je Stück |
| Kursquelle nennt eine andere Währung | `waehrung_neu`; `waehrung_alt`, wenn die Quelle sich irrt |
| Neue Nummer | `depot_neu` mit `name`; `depot_zu` mit `depot`; `ignorieren` |

Meldet eine Antwort `schon_gebucht`, gibt es zu dem Beleg schon eine Buchung: Berichtige sie mit `buchung_korrigieren`, buch keine zweite.

Bei mehreren Depots gehört `depot` in die Buchung, sobald die Frage keins nennt.

## Vorsicht

- **Sicher** heißt: Der Bestand passt danach genau zum nächsten Auszug der Bank. Alles andere entscheidet der Mensch.
- `quittieren` lässt eine Abweichung stehen und erklärt sie für erledigt. Das ist kein Weg, die Liste zu leeren.
- `ignorieren` bucht nichts. Bei einem echten Vorgang fehlt er danach im Depot. `frage_wieder_oeffnen` nimmt es zurück
  (eine ignorierte Depot- oder Kontonummer nur der Mensch oder ein Schlüssel mit dem Recht für Schritte ohne Rückweg),
  ebenso `behalten`, `fassung_alt`, `auszug_neu` und die Antworten zu Einheit und Währung eines Kurses.
- „Vielleicht doppelt“: Zwei Käufe am selben Tag gibt es wirklich. Vergleiche Belegnummer, Uhrzeit und Betrag, bevor du `gleich` wählst.
- Fragen „bitte prüfen“ betreffen vorhandene Buchungen. Zeig dem Menschen Buchung und Beleg nebeneinander; `stimmt` gilt für immer.

## Wenn der Mensch entscheiden soll

Schreib ihm eine kurze Liste, je Frage eine Zeile: worum es geht, was du vorschlägst, warum, und was du von ihm brauchst. Fasse
Gleichartiges zusammen. Er soll mit „ja“, „nein“ oder einer Zahl antworten können.

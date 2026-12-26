---
name: lotwise-erstimport
description: Ein Depot in Lotwise zum ersten Mal füllen oder viele Belege auf einmal einlesen. Nutze dies, wenn der Nutzer PDF-Abrechnungen, Depotauszüge, Kontoauszüge oder ein ZIP der Bank hochladen will oder nach dem Hochladen viele Fragen offen sind.
---

# Belege einlesen und das Depot füllen

## 1. Dateien übertragen

Der Inhalt läuft nie durch das Gespräch. Du gibst Lotwise die Datei und arbeitest dann mit ihrer `datei_id`:

- In Claude Desktop: `datei_uebertragen` mit dem Pfad der Datei. Das Werkzeug kommt aus der Lotwise-Erweiterung.
- In Claude Code: `datei_upload_anfordern`, dann den genannten `befehl` mit dem Pfad ausführen. Die Adresse gilt einmal und zehn Minuten.

Viele PDF gehören in ein ZIP (höchstens 50 MB und 2.000 Dateien). Danach `beleg_hochladen` mit der `datei_id`. Dieselbe Datei noch
einmal zu schicken ändert nichts.

Lade alles hoch, was da ist, auch Depotauszüge und Kontoauszüge: An den Depotauszügen prüft Lotwise den Bestand, und an den
Kontoauszügen erkennt es Vorgänge ohne eigene Abrechnung.

## 2. Erst die gemeinsamen Fragen

Halte diese Reihenfolge ein, denn von den ersten Schritten hängen oft Hunderte Belege ab:

1. **Nummern zuordnen.** Das erste Depot und ein Konto, dessen Belege nur ein Depot nennen, ordnet Lotwise von selbst zu; zurücknehmen
   kann es der Mensch in der Oberfläche oder ein Schlüssel mit dem Recht für Schritte ohne Rückweg. `sammelfenster` (zuordnungen) zeigt die übrigen neuen Depot- und Kontonummern. Frag den Menschen, welche zu welchem Depot
   gehört, dann `nummern_zuordnen`. Ist es dasselbe Depot mit neuer Nummer, nimm `depot_zu`; ist es ein weiteres, `depot_neu`. Eine Zuordnung nimmst du nicht zurück, und eine ignorierte Nummer öffnet nur der Mensch oder ein Schlüssel mit diesem Recht wieder; setz `bestaetigt` erst nach seinem Ja. `ignorieren`
   nur, wenn das Depot jemand anderem gehört oder nicht geführt werden soll.
2. **Papiere anlegen.** Die meisten legt Lotwise selbst an (`ungeprueft` in `papiere`): Zeig sie dem Menschen und vermerk sie mit
   `papiere_durchgesehen`; ist eines ein vorhandenes, nimm `papier_zusammenfuehren` (zurück mit `papier_trennen`). Für den Rest: `sammelfenster` (papiere) nennt ISIN, WKN und Bankname. Höchstens 25 je Aufruf mit `offene_papiere_anlegen`. Ein
   angelegtes Papier bleibt: Zeig dem Menschen die Liste und setz `bestaetigt` nach seinem Ja.
   Gib einen lesbaren Namen, Art und Währung an, das Kurssymbol nur, wenn du es sicher weißt. Bei `recht` mit Stammpapier legst du nichts
   an: Das ist ein Anrecht oder eine Spitze. Beantworte die Frage mit `frage_beantworten`, Antwort `kennung_von`, und der ISIN des Stammpapiers.

## 3. Warten

Nach jedem dieser Schritte laufen die wartenden Belege im Hintergrund. Frag `zustand`, bis `belege.wartend` 0 ist, mit etwas Abstand
zwischen den Aufrufen. Vorher sind Bestände und Fragen nur vorläufig: Beantworte in dieser Zeit keine Einzelfälle.

## 4. Splits, dann der Rest

`sammelfenster` (splits), dann `splits_buchen`. Erst mit den Splits stimmen die Stückzahlen. Danach weiter mit der Anleitung zur
Prüfliste.

## Am Ende

Sag dem Menschen, wie viele Belege gebucht sind, was offen ist und an welchen Stichtagen der Bestand noch von der Bank abweicht
(`abgleich`). Fehlt der Anfang des Depots, weil alte Belege nicht mehr da sind, hilft die Anleitung ohne_beleg.

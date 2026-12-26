# Kontobewegungen

Lotwise liest aus den Kontoauszügen (PDF) nicht nur die Zahlungen für Wertpapiere, sondern jede Zeile. Sie stehen auf der Seite **Bankkonto**: zuerst die
Monate mit Eingängen und Ausgängen, dahinter unter „Kontobewegungen“ jede Zeile, unter „Konten und Regeln“ die Namen der Bankkonten und
deine Regeln. Die Übersicht rechnet daraus, was du wirklich eingezahlt hast.

## Was erfasst wird

- Alle Zeilen aller Bankkonten, von denen Kontoauszüge da sind, auch von Bankkonten ohne Depot (zum Beispiel ein Girokonto): Buchungstag,
  Wertstellung, Betrag, Saldo, Vorgang, Verwendungszweck und Gegenpartei.
- Ein Bankkonto ist eine Nummer **und** eine Währung. Führt die Bank unter einer Nummer Euro und Dollar, sind das zwei Bankkonten.
- Steht ein Umsatz in zwei Auszügen (Zwischenauszug, zweite Fassung), erscheint er einmal.
- Lotwise übernimmt nur sicher gelesene Auszüge, deren Salden aufgehen. Was fehlt, steht über der Liste.
- Beträge in Fremdwährung rechnet Lotwise mit dem Kurs der EZB am Buchungstag in Euro um.

## Einzahlungen und Auszahlungen von Hand

Ohne lesbare Kontoauszüge (andere Bank, alte Jahre) trägst du selbst ein, was du eingezahlt und entnommen hast: **Hinzufügen → Einzahlung** oder
**Auszahlung**, auf der Seite „Bankkonto“ über **Von Hand eintragen**. Nötig sind Bankkonto, Datum und Betrag; die Notiz ist freiwillig. Ein neues
Bankkonto braucht nur Name und Währung, keine Kontonummer. Der Betrag steht immer in der Währung des Bankkontos. Gemeint ist Geld, das von außen
kommt oder dich verlässt, nicht die Bezahlung eines Kaufs. Viele auf einmal gehen über eine CSV-Datei ([import.md](import.md)).

- **Ändern und zurücknehmen:** Eine Buchung von Hand lässt sich ändern, zurücknehmen und danach wieder mitzählen; jede Änderung steht in ihrem Verlauf.
  Alle Buchungen von Hand, auch die zurückgenommenen, stehen unter „Konten und Regeln“.
- **Kein Doppeltzählen:** Nennt später ein Kontoauszug desselben Bankkontos denselben Betrag am selben Tag oder bis zu fünf Tage daneben, bestätigt seine
  Zeile die Buchung von Hand, und nur sie zählt. Ist es nicht eindeutig, fragt „Belege“: wenn mehrere Zahlungen passen, der Betrag um
  höchstens ein Zehntel abweicht, die Zahlung auf einem Bankkonto mit Nummer steht und deine Buchung auf einem ohne, oder ein lückenloser Auszug sie
  nicht nennt. Bis zur Antwort zählt nur der Kontoauszug. Steht die Zahlung beim Eintragen schon da, zeigt Lotwise sie dir vor dem Speichern.
- **Wieder mitzählen:** Steht dieselbe Zahlung inzwischen schon da, fragt Lotwise vorher. Dasselbe gilt, wenn du Betrag, Datum, Art oder Bankkonto änderst.
- **Dasselbe Bankkonto mit und ohne Nummer:** Antwortest du „Dieselbe Zahlung“, werden beide zu einem Bankkonto. Das lässt sich nicht zurücknehmen;
  Lotwise fragt deshalb vorher noch einmal.
- **Wie sicher die Zahl ist:** Deine Angabe ist kein Beleg. Unter Summen, in die sie eingeht, steht deshalb der einfache Strich, bis ein Kontoauszug sie bestätigt.
- **„Investiertes Kapital“ ohne „geschätzt“:** Eine Zeit ohne Kontoauszug gilt als erfasst, wenn deine Einzahlungen dort alle Käufe tragen: Das errechnete
  Guthaben wird an keinem Tag negativ und passt am Beginn des nächsten Kontoauszugs auf den Cent. Sonst fehlt etwas, und es bleibt bei der
  Schätzung. Hat das Depot noch ein Bankkonto, von dem Auszüge fehlen, bleibt es ebenfalls dabei. Zinsen und Entgelte des Bankkontos, die kein
  Auszug nennt, kennt Lotwise nicht; das errechnete Guthaben enthält sie nicht.

## Bankkonto ausblenden

Unter **Bankkonto → Konten und Regeln** lässt sich ein Bankkonto ausblenden. Seine Kontobewegungen werden dann aus Lotwise entfernt, auch
deine Notizen und bestätigten Arten dazu; Käufe, Verkäufe und Erträge ändern sich nicht. Buchungen von Hand auf diesem Bankkonto zählen dann nicht mit und gelten
wieder, sobald du es einblendest. Der schon gelesene Text seiner Auszüge bleibt in der
Datenbank, bis die Auszüge gelöscht sind; das geht beim Ausblenden mit, wenn keine Buchung an ihnen hängt. Wieder einblenden holt die Kontobewegungen
aus den vorhandenen Auszügen zurück, deine Angaben dazu nicht.

Gehört das Bankkonto zu einem Depot, kann die Übersicht „Investiertes Kapital“ für dieses Depot nur noch schätzen.

## Was Export, Sicherung und andere Wege enthalten

| Weg | Inhalt |
|---|---|
| Datenbank, nächtliche Sicherung, Gesamtexport `gesamt.zip` | alle Kontobewegungen mit Verwendungszweck und Gegenpartei im Klartext |
| CSV der Seite „Bankkonto“ (Kontobewegungen) | die gefilterten Zeilen mit Texten, Bankkonto nur mit seiner Endung |
| Lotwise-CSV | Buchungen im Depot und deine Einzahlungen und Auszahlungen von Hand mit Bankkonto und Notiz, keine Zeilen der Kontoauszüge |
| Export für Portfolio Performance und Wealthfolio | nur Buchungen im Depot |
| Logs und Status | nur Anzahlen, nie Beträge, Texte oder Nummern |

„Beträge verbergen“ verbirgt auf der Seite auch Verwendungszweck, Gegenpartei und Notizen; vor der CSV und dem Original eines Belegs fragt Lotwise dann nach. Ein KI-Programm mit Zugang kann
Einzahlungen und Auszahlungen eintragen, die übrigen Kontobewegungen sieht es nicht.

## Abdeckung und Lücken

Ob etwas fehlt, entscheiden die Salden: Passt der alte Saldo eines Auszugs zum neuen Saldo des vorigen, fehlt nichts, auch wenn dazwischen
Zeit liegt (ohne Umsatz schreibt die Bank keinen Auszug). Passt er nicht, ist das eine Lücke, und Lotwise nennt den Zeitraum. Eine
übersprungene Auszugsnummer bei passendem Saldo ist nur ein Hinweis. Lade den fehlenden Auszug hoch, dann schließt sich die Lücke von selbst.

## Arten bestätigen

Jeder Umsatz hat eine Art (Einzahlung, Auszahlung, Umbuchung, Wertpapier, Ertrag, Steuer, Gebühr, Zins, Sonstiges). Was die Bank eindeutig nennt oder
was an einer Buchung hängt, steht fest. Alles andere ist ein **Vorschlag** und als solcher gekennzeichnet. Vorschläge bestätigst du einzeln
oder gesammelt und änderst dabei die Art, wo sie nicht stimmt. Gesammeltes Bestätigen gilt ganz oder gar nicht und lässt sich zurücknehmen.
Zeigt später ein Text, die Gegenseite oder eine Buchung eine andere Art, legt Lotwise dir die Zeile noch einmal vor und nennt, was du bestätigt hattest.
Eine Art, die du selbst gewählt hast, bleibt immer.

Eine **Regel** („Text enthält …“) gibt passenden Kontobewegungen von Bankkonten mit Depot eine Art, auch künftigen. Vor dem Anlegen steht da, wie viele Kontobewegungen sie
trifft. Sie wirkt nur, wo sonst ein Vorschlag stünde. Eine gelöschte Regel holst du mit „Rückgängig“ in der Meldung zurück.

Die Tafel **Vergleich mit den Buchungen** zeigt Buchungen ohne Zahlung, Zahlungen ohne passende Buchung und abweichende Beträge. Sie ändert nichts.

## Investiertes Kapital laut Kontoauszügen

Was du von außen eingezahlt hast, abzüglich dem, was du entnommen hast (in der Fachsprache: netto eingezahlt).

**Rechnung je Depot, in Euro:** Einzahlungen minus Auszahlungen auf allen Bankkonten des Depots, dazu der Wert ins Depot erhaltener minus der ohne Verkauf abgegebenen Stücke.
Umbuchungen zwischen eigenen Bankkonten desselben Depots zählen nicht; zwischen eigenen Depots zählen sie für das einzelne Depot, für alle
zusammen heben sie sich auf. Es genügt, dass eine der beiden Seiten das andere Bankkonto nennt; beide gelten ab dem früheren Tag, auch über den
Jahreswechsel. Käufe, Verkäufe, Erträge, Zinsen, Entgelte
und Steuern zählen nicht. Der Saldo vor dem ersten Auszug ist Guthaben zu Beginn, keine Einzahlung.

**Gewinn** = Depotwert und Guthaben am Ende − Depotwert und Guthaben zu Beginn − „Investiertes Kapital“. Er enthält damit auch Zinsen, Entgelte und
Währungsgewinne auf den Bankkonten; sie stehen in der Rechnung der Übersicht in der Zeile „Zinsen und Entgelte der Bankkonten“. Zahlungen zu einer Buchung zählen ab dem Tag der Buchung, auch wenn die Bank sie später bucht.

**Die Zahl gilt nur, wenn nichts fehlt:** Für den ganzen gewählten Zeitraum müssen von jedem Bankkonto des Depots alle Auszüge und Devisenkurse da
sein, oder deine Einzahlungen von Hand decken die Zeit ab (siehe oben). Sonst zeigt die Übersicht die Schätzung aus den Buchungen und nennt, was fehlt (Bankkonto, Zeitraum, Grund). Beides wird nie gemischt.

- Für „seit Kauf“, „laufendes Jahr“ und „12 Monate“ fehlt meist der Auszug für die Zeit seit dem letzten Auszug. Diese Zeiträume zeigen dann die
  Schätzung. Ein abgeschlossenes Jahr zeigt die genaue Zahl.
- Für den Doppelstrich unter dem Depotwert genügt es, dass alles bis zum Ende des letzten Kontoauszugs belegt ist und jede spätere Buchung ihren
  eigenen Beleg hat. Fährst du über die Zahl oder tippst sie an, steht dort „Belegt bis zum …“; reicht der Auszug bis zum Kurstag, „Alles belegt.“
- Vor seinem ersten Auszug gilt ein Bankkonto nur dann als leer, wenn dieser die Nummer 1 trägt und mit 0,00 beginnt und nichts Früheres das Bankkonto
  nennt. Sonst fehlt ein Auszug.
- Endet ein Bankkonto mit Saldo 0,00, gilt es als leer, solange für ein anderes Bankkonto des Depots Auszüge da sind und nichts
  Späteres es nennt. Steht noch Guthaben darauf, fehlt
  nach seinem letzten Auszug der Nachweis.
- Nennt ein Umsatz ein eigenes Bankkonto und Lotwise findet dort innerhalb von sieben Tagen keine eindeutige Gegenseite, sind diese Tage nicht belegt.
  Wähle dann bei den beteiligten Kontobewegungen selbst „Auszahlung“ und „Einzahlung“; zusammen heben sie sich auf.
- Bezahlt das Bankkonto eines anderen Depots einen Kauf (oder geht ein Erlös oder Ertrag dorthin), zählt das für beide Depots als Zahlung zwischen
  ihnen. Dasselbe gilt für ein Bankkonto ohne Depot, dessen Auszüge Lotwise kennt.
- Steht die Zahlung zu einer Buchung auf keinem Kontoauszug, gelten der Tag der Buchung und die sieben Tage danach nicht als belegt: Der Kauf
  sähe sonst wie Gewinn aus. Oft steht sie erst auf dem nächsten Auszug, dann erledigt sich das mit ihm. Dasselbe gilt für den Tag eines Kaufs oder Verkaufs
  auf dem Bankkonto, den Lotwise noch nicht gebucht hat.
- Bei einer Auswahl von Käufen (Filter, Suche) und solange ein Betrag offen ist, bleibt es bei der Schätzung.
- Sind Zahlungen im Zeitraum noch nicht bestätigt, steht „vorläufig“ dabei.

## Betrieb

**Schutzbedarf:** Mit dieser Funktion stehen Gehalt, Miete und Überweisungen samt Namen in der Datenbank jedes Kontos, in allen Sicherungen und im
Gesamtexport, im Klartext.

- Datenverzeichnis (`/daten`) und Sicherungsziel auf verschlüsselten Datenträgern ablegen.
- Zugriff auf Server, Volume und Sicherungen nur für den Betreiber. Wer Zugriff auf die Dateien hat, liest alles mit.
- Sicherungen und Gesamtexporte nicht weitergeben und nicht unverschlüsselt in eine Cloud legen.
- Alte Sicherungen, die nicht mehr gebraucht werden, löschen: Sie behalten auch Texte, die in der App schon gelöscht sind.

**Nachlesen:** Liest eine neue Version mehr aus den Auszügen, trägt Lotwise die Kontobewegungen einmal nach und liest die PDF-Dateien dafür im Hintergrund neu.
Bei Hunderten Auszügen kann das eine halbe Stunde dauern. Lotwise bleibt dabei benutzbar, die Seite „Bankkonto“ zeigt den Fortschritt, und
nach einem Neustart geht es dort weiter, wo es aufgehört hat. Fehlen PDF-Dateien, etwa weil nach einem Gesamtexport das ZIP der Belege noch nicht
eingespielt ist, holt Lotwise ihre Texte nach, sobald die Dateien da sind. Lege vor jedem Update eine Sicherung des ganzen Volumes an: Zurück
zur alten Version geht es nur mit ihr.

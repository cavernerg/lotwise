# Gestaltungsrichtlinie

Diese Richtlinie gilt für jede neue und jede geänderte Oberfläche von Lotwise. Wer dort etwas baut, Mensch oder KI, liest sie zuerst
und hakt am Ende die [Prüfliste](#13-prüfliste) ab. „Muss“ und „nie“ gelten ohne Ausnahme. „Richtwert“ heißt: Wer abweicht, nennt den Grund.

Wo der heutige Stand der Richtlinie noch nicht folgt, gilt die Richtlinie. Kopiere darum nicht einfach die Nachbarseite.
Stehen Code und Richtlinie bei einem Namen auseinander, prüfe den Code und berichtige die Richtlinie im selben Schritt.

Inhalt: [Grundsätze](#1-grundsätze) · [Sichtbar oder im Darüberfahren](#2-sichtbar-oder-im-darüberfahren) · [Rahmen](#3-rahmen-der-seite) ·
[Rechnung und Strich](#4-die-rechnung-und-ihr-strich) · [Tabellen, Listen, Diagramme](#5-tabellen-listen-diagramme) · [Handeln](#6-handeln) ·
[Zustände](#7-zustände) · [Farbe, Schrift, Maße](#8-farbe-schrift-maße) · [Zahlen](#9-zahlen) · [Text](#10-text) · [Handy](#11-handy) ·
[Barrierefreiheit](#12-barrierefreiheit) · [Prüfliste](#13-prüfliste) · [Tests](#14-tests-die-das-stützen) ·
[Fragen in „Belege“](#15-fragen-in-belege-prüfen) · Anhänge

## 1. Grundsätze

1. **Ruhig.** Sichtbar sind Zahlen, Namen, Zustände und Handlungen. Erklärungen kommen beim Darüberfahren.
2. **Überall gleich.** Dieselbe Sache sieht auf jeder Seite gleich aus, heißt gleich und lässt sich gleich bedienen.
3. **Die Rechnung.** Lotwise zeigt, wie eine Zahl zustande kommt: als Aufstellung mit einem Strich unter der Summe.
4. **Ehrlich.** Was fehlt, geschätzt ist oder nur einen Teil zeigt, ist an der Zahl zu erkennen.
5. **Bänder in Kacheln.** Jeder Inhalt liegt in einer [Kachel](#kacheln) auf getöntem Grund. Darin wechseln Zeilen zwischen `--blatt` und `--durchschlag`. Andere Kästen, Rahmen und Schatten um Inhalte gibt es nicht.
6. **Farbe hat Bedeutung.** Blau heißt Gewinn, Rot heißt Verlust, Gelb heißt offen. Sonst ist alles Tinte.
7. **Alltagssprache.** Eine Sache hat ein Wort, und jeder versteht es ohne Vorwissen.
8. **Nichts geht verloren.** Gestaltung nimmt keine Funktion und keinen Komfort weg. Was von der Fläche verschwindet, bleibt erreichbar.
9. **Nichts von außen.** Die Schrift kommt vom Gerät. Keine Datei, kein Bild und kein Skript kommt von einem fremden Server.

**Im Zweifel** gilt diese Reihenfolge: Erstens wegnehmen, wenn niemand die Angabe vermisst. Zweitens ins Darüberfahren legen.
Drittens den vorhandenen Baustein nehmen. Viertens so lösen, wie es die Übersicht löst. Erst dann etwas Neues bauen, und dann für alle Seiten.

## 2. Sichtbar oder im Darüberfahren

Eine Frage entscheidet: **Muss jemand das lesen, um jetzt richtig zu handeln?** Wenn ja, steht es da. Wenn nein, kommt es ins Darüberfahren.

| Sichtbar | Beispiel |
|---|---|
| Zahl und ihr Name | „Investiertes Kapital 29.033,54 €“ |
| Bezug der Zahl, höchstens sechs Wörter | „142 Stück zu 98,00 €“, „71 Zahlungen“ |
| Was fehlt, mit dem Weg dorthin | „Kaufpreis fehlt“ im Marker, dahinter „Kaufpreis eintragen“ |
| Folge, die man vor dem Klick kennen muss | „Das lässt sich nicht rückgängig machen.“ |
| Was private Daten hinausgibt | „Die Datei enthält auch Verwendungszwecke und Namen.“ |
| Fehler und wie es weitergeht | „Trag die Stückzahl ein.“ |
| Leere Ansicht mit erstem Schritt | „Noch keine Kontoauszüge“, ein Satz und ein Knopf, immer mit `leereAnsicht()` ([Abschnitt 7](#7-zustände)) |

| Im Darüberfahren | Beispiel |
|---|---|
| Was ein Wort bedeutet | Kursgewinn, Vorab-Steuer auf Fonds, Schlusskurs |
| Wie gerechnet wird | „Durchschnitt der vollen Kalenderjahre“ |
| Bis wann etwas belegt ist | „Belegt bis zum 30.11.2026.“ am Doppelstrich |
| Warum ein Strich nur einfach ist | „Mit deinen eigenen Angaben gerechnet.“ am einfachen Strich |
| Woher eine Angabe kommt | Kursquelle, Fonds hinter dem Vergleichsindex |
| Wofür eine Einstellung gut ist | Satz an der Überschrift „Vergleichsindex“ |
| Zweite Zahlen neben der ersten | Dividenden vor Steuern, Betrag aus Käufen ohne Kaufpreis |

Vorher und nachher, an Stellen aus Lotwise:

| Statt sichtbar | besser |
|---|---|
| „Das waren Papiere statt Geld. Sie gingen nicht aufs Konto und zählen oben nicht mit.“ | „Sachausschüttungen 514,00 €“, der Satz am Namen |
| „statt 48.375 € wären es mit dem Muster-Weltindex, das sind 2,0 Prozentpunkte mehr im Jahr. 1 Kauf ohne …“ | „1.087 € mehr als mit dem Muster-Weltindex“ und „Index wechseln“, der Rest am Indexnamen |
| „Diese Angaben ändern Zahlen auf jeder Seite.“ | nichts |

**Grenzen für sichtbaren Text:** ein Satz, höchstens 12 Wörter, und höchstens ein solcher Satz je Abschnitt. Ausgenommen sind Einwilligungen,
Folgen in Rückfragen, Fehler und die Hilfe. Eine Frage auf „Belege“ hat dazu je Antwort eine kurze Zeile (Abschnitt 15). Unter einer Überschrift steht im Normalfall kein Satz.

**Nie nur im Darüberfahren** stehen: Fehler, offene Fragen, Folgen, Warnungen und der einzige Weg zu einer Handlung.

### Der eine Baustein

Erklärungen kommen ausschließlich aus `ui/erklaerung.js`. Das Attribut `title` erklärt nie etwas: Am Finger ist es unsichtbar und an der Tastatur meist auch.
Fragezeichen-Kreise, Info-Symbole und eigene Blasen gibt es nicht.

| Fall | Aufruf |
|---|---|
| Name, Überschrift, Spaltenkopf | `erkl(beschriftung, text)`, Text aus `T.erkl` |
| Knopf oder Link, der schon etwas tut | `erklAn(element, text)` |
| Fachwort mitten im Satz | nichts tun; `begriffeBeobachten()` findet die Wörter aus `T.woerter` |
| Zahl mit doppeltem oder einfachem Strich | nichts tun; `strichEl()` bringt die Erklärung mit |
| Wert unter dem Fadenkreuz im Diagramm | `ttZeigen()` mit `ttK()` und `ttZ()`; dort stehen Werte, keine Erklärungen |

- **Aussehen:** Erklärtes ist gepunktet unterstrichen. Ein Link hat einen durchgezogenen blauen Unterstrich. Andere Zeichen gibt es nicht.
- **Blase** (`.erkl-blase`): dunkel auf hell, im Dunkeln umgekehrt; höchstens 320 px breit, 14 px Schrift, 12 px Innenabstand.
- **Maus:** Sie öffnet nach 120 ms und schließt 200 ms nach dem Verlassen. Ein Klick hält sie fest.
  Sie öffnet nur, wenn sich die Maus bewegt: Schiebt eine neue Seite ein Wort unter die ruhende Maus, bleibt die Blase zu.
- **Tastatur:** Der Fokus öffnet, Enter oder Leertaste hält fest, Esc schließt nur die Blase und nicht das Fenster darunter.
  Danach bleibt sie zu, auch wenn sich die Seite neu aufbaut und der Fokus auf das Wort zurückkommt.
- **Finger:** Antippen öffnet, daneben tippen schließt. Bei `erklAn` löst Antippen die Handlung aus und zeigt keine Erklärung. Dort darf darum nichts stehen, was man wissen muss.
- **Text:** Der erste Satz sagt, was es ist. Richtwert sind drei Sätze und 45 Wörter. Knöpfe und Links gehören nicht hinein.
- **Dieselbe Sache hat denselben Text.** Er steht einmal in `T.erkl` oder `T.woerter`, nie in der Ansicht.
- **Dichte:** Erklärt wird, was ein Neuling nicht weiß. „Papier“, „Tag“ und „Beleg“ brauchen keine Erklärung. Ein Fachwort ist je Abschnitt einmal markiert.

Was länger ist, gehört auf die Seite Hilfe. Selten gebrauchte Angaben und Felder gehören in einen Aufklapper (Abschnitt 5).

## 3. Rahmen der Seite

### Seitenkopf
- **Wann:** auf jeder Seite einmal, mit `kopf(titel, unter, rechts, wahl)` aus `ui/rahmen.js`.
- **Aufbau:** links die `h1`, darunter eine Unterzeile, rechts die Bedienung. Die `h1` heißt wie der Punkt in der Leiste. Die Papierseite zeigt den Namen des Papiers und darüber den Link „Alle Papiere“.
- **Unterzeile:** Sie nennt den Umfang: „Eigenes Depot, 30 Käufe, seit Kauf“. Sie erklärt die Seite nicht. Ohne Umfang bleibt sie weg.
- **Rechts, in dieser Reihenfolge:** Zeitraum (`zeitraumWahl()`), Handlung der Seite, zuletzt als leiser Knopf „Benachrichtigen, wenn …“ (`meldenKnopf()` aus `laden.js`). Dieser Knopf steht auf jeder Seite, die ihn hat, an dieser Stelle und mit diesem Wort. Am Handy steht er auf Übersicht, Kauf- und Papierseite unter den Zahlen, nicht darüber.
- **Darunter:** gesetzte Filter mit `chips()`. Jeder lässt sich einzeln wegnehmen, siehe [Leiste für Suche und Filter](#leiste-für-suche-und-filter).

### Navigation
- **Leiste:** 196 px breit, gebaut in `navigation()`. Punkte und Reihenfolge stehen in `SEITEN`: Übersicht, Papiere, Charts, Dividenden & Zinsen, Konten, Belege, Einstellungen. Unten links stehen Sonne und Mond, „Beträge verbergen“, „Hilfe“ und zuletzt das eigene Konto: ein Personen-Symbol und der Name des angemeldeten Nutzers, vorgelesen „Mein Konto, angemeldet als …“. Ohne Namen steht dort „Mein Konto“, und die Seite heißt immer so.
- **Neue Version:** Gibt es eine, steht über Sonne und Mond eine leise Zeile „Version X.Y.Z verfügbar“, am Handy unter „Mehr“ als erste Zeile über dem eigenen Konto. Sie ist ein Verweis zu Einstellungen › Über Lotwise, ohne Farbe und nie ein Band. Dort lässt sie sich je Gerät für diese Version ausblenden.
- **Handy:** fünf Plätze unten, bei 320 px mit gleich viel Luft um jedes Wort: Übersicht, Papiere, Dividenden, Belege, Mehr. Die Wörter berühren sich auch bei 320 px nicht, und Symbole gibt es nicht. Alles Weitere steht unter „Mehr“, auch „Charts“ sowie Sonne und Mond (rechts neben dem Titel) und das eigene Konto in derselben Form.
- **Das Logo** ist ein Link zur Übersicht, in der Leiste und im Kopf am Handy, ohne Unterstreichung; vorgelesen „Lotwise, zur Übersicht“. Auf der Übersicht geht es nur nach oben. „Beispiel“ steht daneben, nicht darin, und ist auf jeder Breite zu sehen.
- **Der gewählte Punkt** hat in der Leiste die Farbe `--grund`, ist halbfett und trägt `aria-current="page"`.
- **Die gelbe Zahl** steht nur an „Belege“ und zählt Fragen, die du beantworten musst.
- **Eine Sache, eine Seite:** Die Benachrichtigungen stehen nur unter den Einstellungen; jede Adresse und jeder Verweis dazu führt dorthin.
- **Neue Seite:** nur, wenn die Sache zu keiner vorhandenen passt. Sonst wird es ein Reiter oder ein Abschnitt.
- **Tasten:** 1 bis 7 öffnen die Seiten, `/` springt in die Suche, V verbirgt Beträge, N öffnet „Hinzufügen“. Neue Tasten stehen auch in der Hilfe.

### Reiter und Umschalter
| | Reiter `reiter()` | Umschalter `segment()` | Auswahlfeld `auswahl()` |
|---|---|---|---|
| Wann | verschiedene Inhalte einer Seite | dieselben Zahlen, anders gezeigt | mehr als vier Werte oder langer Text |
| Beispiel | Offene Fragen, Alle Belege, Vergleich mit der Bank | Land, Branche, Anlageart | Bankkonto, Depot |
| Anzahl | 2 bis 5 | 2 bis 4 | ab 5 |
| Technik | Links mit eigener Adresse und `aria-current` | Knöpfe mit `aria-pressed` | `select` |

Reiter stehen direkt unter dem Seitenkopf, und nie gibt es Reiter in Reitern. Am Handy tragen sie kurze Namen („Fragen“, „Alle“, „Bankvergleich“), damit alle zu sehen sind; sonst lassen sie sich seitlich verschieben.
Die Einstellungen haben am Rechner eine Spalte mit Bereichen, am Handy eine Liste.

Reiter stehen frei auf dem Grund. Der gewählte liegt auf `--blatt` mit einem Rand in `--rand` und ist halbfett. Das gilt auch für die Spalte der Bereiche in den Einstellungen.

**Der Reiter „MCP“** (KI-Zugang) zeigt genau drei kurze Dinge: Gelesenes geht an den Anbieter des KI-Programms; die Warnung, wenn die Adresse
ohne https läuft; beim Anlegen eines Schlüssels, was das gewählte Recht erlaubt. Alles Weitere steht im Darüberfahren und in der Hilfe,
Anleitungen je Programm bleiben zugeklappt.

### Bänder über der Seite
`baender()` zeigt, was die ganze App betrifft: keine Verbindung, abgelaufene Anmeldung, Störungen. Es steht immer nur eines da, das wichtigste.
Weitere liegen hinter einem Aufklapper. Werbung, Tipps und Neuigkeiten kommen nie in ein Band.

## 4. Die Rechnung und ihr Strich

**Wann:** immer, wenn eine Zahl aus anderen Zahlen entsteht und es höchstens zehn Zeilen sind. **Wann nicht:** bei gleichartigen Zeilen (Tabelle)
und bei einer einzelnen Zahl. Eine Kachel, die nur aus Kennzahlen besteht, gibt es nie.

**Name im Code:** `rechnung({ zeilen, summe, balken, farbig, name })` aus `ui/rechnung.js`. `name` ist Pflicht, Vorleseprogramme brauchen ihn.

- **Zeile:** links der Name, darunter in `--g6` eine Zusatzzeile mit höchstens sechs Wörtern, rechts der Betrag. Die Betragsspalte ist mindestens 128 px breit. In der Rechnung mit Balken steht die Zusatzzeile neben dem Namen, wo beide Platz haben, sonst darunter.
- **Reihenfolge:** wie man rechnet. Die Summe steht zuletzt. Zeilen mit 0 € bleiben weg.
- **Sie geht auf.** Die sichtbaren Zeilen ergeben auf den Cent die Summe. `geprueft()` nimmt sonst den Doppelstrich weg.
- **Balken:** nur in „So kommt der Wert zustande“ auf der Übersicht, sonst `balken: false`.
- **Farbe:** Eine Zeile ist nur farbig, wenn sie für sich schon Gewinn oder Verlust ist: Kursgewinn, Gewinn aus Verkäufen, Dividenden. Gebühren und Steuern in der Rechnung der Übersicht sind rot mit Minus, denn sie mindern den Gewinn. Geld, das nur den Platz wechselt, bleibt Tinte und bekommt `art: 'neutral'`: Investiertes Kapital, Kaufpreis, Zurückbekommen. Auch Steuern zwischen „Vor Steuern“ und „Ausgezahlt“ bleiben Tinte.
- **Nebenzahlen** stehen rechts neben der Rechnung in derselben Kachel, 20 px groß, mit dem Namen dahinter: „+4,8 % im Jahr“. Es sind höchstens drei. Am Handy stehen sie darunter. Für die Übersicht gilt der nächste Punkt.
- **Auf der Übersicht** stehen vier Kennzahlen direkt unter dem Depotwert, vor der Rechnung: Investiertes Kapital, Gewinn, Rendite im Jahr und der Vergleich mit dem Index. Depotwert und Kennzahlen stehen frei auf dem Grund, am Handy zu zweit nebeneinander. Investiertes Kapital und seine Zeile in der Rechnung kommen aus derselben Quelle und tragen denselben Zusatz.
- **Hinweise zu den Zahlen** (`#zahlenHinweise`): Was geschätzt, veraltet oder nicht verglichen ist, steht in einer eigenen Kachel mit seiner Anzahl: „4 Hinweise zu den Zahlen“. Sie steht am Rechner rechts neben Wert und Kennzahlen und ist offen, am Handy darunter und zu. Ohne Hinweis fehlt sie. Stimmt der Vergleich mit der Bank, steht das unter den Kennzahlen und zählt nicht als Hinweis.

### Der Strich
Welcher Strich gilt, entscheidet nur `strich()` in `rechnen.js`. Keine Ansicht setzt ihn selbst, und ohne Zahl gibt es keinen Strich.

| Strich | Bedeutung | Sichtbar daneben | Beim Darüberfahren |
|---|---|---|---|
| doppelt (5 px) | belegt, und die Rechnung geht auf | nichts | „Belegt bis zum …“ oder „Alles belegt.“ |
| einfach (1,5 px) | eigene Angabe oder nur ein Teil, etwa ein gewählter Zeitraum | nichts | der Grund: „Mit deinen eigenen Angaben gerechnet.“ |
| gestrichelt (2 px) | etwas fehlt oder ist geschätzt | ein Satz und der Weg: „Zu 2 Käufen fehlt der Beleg. Ansehen“ | – |

- **Doppelt unter dem Depotwert:** Es genügt, dass alles bis zum Ende des letzten Kontoauszugs belegt ist und aufgeht. Der Auszug muss nicht bis zum
  Kurstag reichen. Jede spätere Buchung braucht ihren eigenen Beleg, und keine Frage dazu darf offen sein; sonst ist der Strich gestrichelt.
- **Die Erklärung am Doppelstrich** nennt den Tag: „Belegt bis zum 30.11.2026. Neuere Kontobewegungen kennt Lotwise erst mit dem nächsten
  Kontoauszug.“ Reicht der Auszug bis zum Kurstag, heißt sie „Alles belegt.“ Sie erscheint nur beim Darüberfahren.
- **Nur der gestrichelte Strich** hat einen sichtbaren Grund mit Weg. Der Satz kommt aus `strichHinweis()`, in einer Zusatzzeile aus `strichZusatz()`. Er nennt **die Lage** und nicht das Zeichen, beginnt also nicht mit „gestrichelt:“.
- Er nennt nur den wichtigsten Grund. An der großen Zahl der Übersicht liegt er im gelben Marker, sonst steht er in `--tinte-2`.
- Einen Grund nennt jede Seite einmal. Wer ihn schon an der Zeile sieht, liest ihn nicht noch einmal am Verlauf und am Gewinn.
- Trennlinien, die wie ein Summenstrich aussehen, gibt es nicht.

## 5. Tabellen, Listen, Diagramme

### Kacheln
**Pflicht** für jeden Inhalt einer Seite: `kachel(id, titel, erklaerung, daneben, …)` aus `ui/bausteine.js`; `abschnitt()` ist dieselbe Kachel ohne etwas daneben. Eine zweite Form gibt es nicht.

| Frei auf dem Grund | In einer Kachel |
|---|---|
| Seitenkopf mit Zeitraum, Depotwahl und Handlungen | Rechnung mit ihren Nebenzahlen |
| Depotwert und Kennzahlen der Übersicht | Diagramm |
| Reiter und die Spalte der Bereiche | Tabelle, Liste, Bandliste |
| Leiste für Suche und Filter mit ihren Schildchen | Formular, Einstellung, Schalter |
| Fläche „Belege hochladen“ | eine Frage mit Quelle, Eintrag und Antworten |
| Hinweis, Fehler und leere Ansicht der ganzen Seite | Text der Hilfe, je Thema eine |

- **Aussehen:** Fläche `--blatt` auf dem Grund `--grund`, Rand 1 px in `--fein`, Radius 12 px, kein Schatten.
- **Abstand:** innen und zwischen den Kacheln `--a5`. Am Handy innen `--a4`, dazwischen `--a3`; unter 360 px Breite auch innen `--a3`.
- **Ein Thema je Kachel,** mit einer `h2` und der Erklärung am Wort. Rechts daneben steht höchstens eins: ein Link, ein Knopf oder ein Umschalter. Hat die Seite nur eine Kachel, bleibt deren Überschrift unsichtbar (Klasse `vh`), denn die `h1` sagt schon, worum es geht.
- **Je Reihe höchstens zwei.** Tabellen, Rechnungen mit Balken und Verläufe stehen allein. Kacheln einer Reihe sind gleich hoch, außer bei einer Liste neben ihrem Inhalt. Klappt darin etwas auf, wächst nur diese Kachel. Bis 1180 px Breite steht jede allein; nur die Liste der Fragen bleibt bis 760 px daneben.
- **Reihenfolge:** am Handy, beim Vorlesen und mit Tab dieselbe wie am Rechner. Auf „Belege“ steht am Handy die Frage vor der Liste.
- **Keine Kachel in einer Kachel.** Was aufklappt, etwa ein Kauf in seiner Tabelle, öffnet sich in derselben Kachel zwischen den Zeilen. Quelle und Eintrag einer Frage sind zwei Spalten, keine Kacheln.
- **Leer oder misslungen:** Eine Kachel ohne Werte zeigt `leereAnsicht('klein', …)`. Scheitert eine, steht der Fehler mit „Noch einmal“ in ihr, und alle anderen erscheinen.

**Tabellen und Listen in der Kachel**
- Tabellen, Bandlisten und Bänder gehen links und rechts **bis an den Rand** der Kachel. Ihr Text beginnt auf der Höhe der Überschrift. Rechnungen, Diagramme und Text halten den Innenabstand ein.
- Die Leiste für Suche und Filter steht frei über der Kachel, wenn sie für die ganze Seite gilt. Gilt sie nur für eine von mehreren Kacheln, steht sie in dieser unter der Überschrift.
- Lange Listen (Papiere, Kontobewegungen, Belege) sind **eine** Kachel, so lang wie ihre Zeilen. Sie rollt nie in sich. Einzige Ausnahme ist die Liste der Linien neben dem Bild unter „Charts“ ([Seite „Charts“](#seite-charts)). „Alle 71 zeigen“ steht als Letztes in ihr. Der Tabellenkopf bleibt beim Rollen oben stehen.
- Summen und Anzahl einer Liste stehen in ihrer Kachel, nicht darüber.

**Ränder in der Kachel**
- Der Text eines leisen Knopfs am Ende einer Zeile, im Seitenkopf oder in der Leiste schließt mit dem Rand ab, nicht sein unsichtbarer Innenabstand. Hinter einem gelben Wort steht der Weg wie ein Verweis, auch wenn er ein Knopf ist.
- Unten bleibt genau der Innenabstand, nach einem Band 12 px. Zahlen an der Achse eines Bildes ragen nicht in den Rand.
- Bänder in einem Aufklapper gehen bis an den Rand wie jede Tabelle.

**Formulare und Einstellungen**
- Je Einstellung mit eigener Überschrift eine Kachel, höchstens 820 px breit. Mehrere kleine Schalter zu einem Thema teilen sich eine.
- „Speichern“ steht in der Kachel, deren Felder es speichert.

**Fenster** bleiben, wie sie sind: eine Fläche in `--blatt`, darin nie Kacheln, nur Bänder. Das gilt auch für Rückfragen, Sammelfenster und Filter.

### Tabellen
- **Wann:** ab drei gleichartigen Zeilen mit mehreren Werten. **Name:** Klasse `t`, am Handy zusätzlich `schmal`. Jede Tabelle hat eine `caption`, notfalls mit Klasse `vh`.
- **Maße:** Bänder im Wechsel, 9 px oben und unten, 10 px seitlich, an den Außenkanten der Kachel so viel wie ihr Innenabstand. Der Kopf hat `--g6` in `--tinte-2` und bleibt beim Rollen stehen. Über der Summe steht eine Linie von 1,5 px.
- **Spalten:** Text links, Zahlen rechts (Klasse `n`). Zuerst steht, worum es geht, zuletzt die Handlung. Zwei Werte in einer Zelle stehen untereinander, der zweite in `.sub`.
- **Gleiche Spalte, gleicher Name, gleiche Erklärung** in jeder Tabelle. In der Spalte „Beleg“ heißt der Link „Beleg ansehen“, am Handy „Beleg“. Tage stehen unter „Tag“, nicht unter „Datum“.
- **Gestapelt am Handy:** Fallen die Spaltenköpfe weg, trägt jede Zahl ihr Wort (`data-wort` an der Zelle): „Wert 1.250,00 €“. Nichts Wichtiges liegt nur hinter seitlichem Schieben.
- **Leerer Wert:** „–“ in jeder Zelle, nie eine leere Zelle. Fehlt etwas, das du nachtragen kannst, steht es gelb da, mit dem Weg.
- **Sortieren:** Hat eine Liste mehr als etwa zehn Zeilen und mehrere Fragen an sie, lässt sie sich sortieren. Das macht der Spaltenkopf (`kopfZellen()`, `sortiert()` und am Handy das Auswahlfeld `sortWahl()`, alle in `ui/sortieren.js`; die Tabelle der Käufe hat mit `sortKoepfe()` ihre eigene Kopfzeile). ▲ und ▼ zeigen die Richtung, `aria-sort` sagt sie an.
- **Aufklappen einer Zeile:** Der Pfeil ▸ steht vor dem Namen und trägt `aria-expanded`. Ein Klick auf die Zeile tut dasselbe.

### Leiste für Suche und Filter
**Pflicht** über jeder Liste mit Suche (wo sie liegt, steht unter [Kacheln](#kacheln)): `leiste({ ansicht, suche, filter, mehr, sortierung, ausgabe })` aus `ui/leiste.js`. Filtern tut die Seite selbst.

- **Reihenfolge, immer gleich:** Ansicht oder Zeitraum, Suchfeld (`suchFeld()`), höchstens zwei offene Filter, Knopf „Filter“ für alles Weitere (`filterKnopf()`), Sortierung. Ausgaben wie „Als CSV laden“ stehen leise rechts. Was eine Liste nicht hat, bleibt weg.
- **Darunter** steht jeder gesetzte Filter als Schildchen mit × (`filterChip()`, die Suche mit `suchChip()`), dahinter „Filter zurücksetzen“. Das Wort heißt überall so und nimmt alles weg, was als Schildchen dasteht. Depot, Bankkonto und „vor Steuern“ sind eine Ansicht und kein Filter: Sie bekommen kein Schildchen und bleiben. Passt nichts, steht der Weg zurück nur in der leeren Ansicht, und die Schildchen bleiben.
- **Die Taste `/`** springt ins Suchfeld. Suche und Filter stehen in der Adresse und überleben Neuladen und Zurück-Taste.
- **Filterfelder bleiben zu,** auch wenn ein Filter gesetzt ist; die Schildchen zeigen ihn. Das Suchfeld steht immer da, auch über kurzen Listen.
- **Gesucht** wird immer in allen Einträgen, nicht nur in den gezeigten.
- **Unter „Monate“ auf „Konten“** steht das Suchfeld ebenfalls: Wer dort tippt, sieht die Treffer als Liste, „Zurück“ zeigt wieder die Monate, und × nimmt die Suche weg.
- **Auf der Seite „Konten“** stehen am Handy nur Suche und „Filter“ offen; Monat und Reihenfolge liegen in den Feldern, die Datei unter der Liste.
- **Zwischen Filter und Ergebnis** steht kein Hinweis. Er steht über den Reitern.

### Gleiche Zahl an zwei Stellen
- Dieselbe Größe kommt überall aus derselben Quelle. Sind es zwei Größen, sagt die Beschriftung den Unterschied in ein bis drei Wörtern: „aus allen Käufen“, „nicht im Bestand“.
- **Vergleich mit dem Index:** Der Satz sagt, wer vorn liegt: „1.087 € mehr als mit dem Muster-Weltindex“, sonst „… weniger als …“. Der Index ist der gewählte.
- **Fehlt etwas in einer Reihe,** steht es dort als Zeile: „Mai 2025: Auszug fehlt“. Ein Hinweis darüber nennt genau so viele.

### Lange Listen
Zuerst stehen 12 Zeilen da (am Papier 8, bei Nachladen vom Server 50). Darunter folgt ein normaler Knopf mit Zahl (`mehrKnopf()` aus `ui/bausteine.js`): „Alle 71 zeigen“,
bei Nachladen in Stücken „24 ältere zeigen“. Zurück geht es mit „Weniger zeigen“. Danach steht der Fokus auf der ersten neuen Zeile.

### Bandlisten
Zeilen ohne Spalten, etwa Geräte, Empfänger und Regeln, sind eine `ul` in Bändern: links fett der Name, darunter der Zustand, rechts die Handlungen.
Dafür gibt es `.bn-liste`. Lege keine weitere Klasse dafür an.

### Aufklapper
Ein `details` mit `summary` und der Klasse `auf` nimmt auf, was selten gebraucht wird: „Weitere Angaben“, „Einzelheiten“. Das Dreieck steht links, der Text ist nicht unterstrichen.
Die Aufschrift nennt den Inhalt und bei Listen die Zahl: „1 früherer Schlüssel“. Was offen ist oder Aufmerksamkeit braucht, liegt nie zugeklappt. Für Kacheln am Handy gilt [Zugeklappte Kacheln](#zugeklappte-kacheln).

**Der Zustand bleibt.** Was jemand auf- oder zugeklappt hat, bleibt so, wenn sich die Seite neu aufbaut, etwa nach dem Speichern, beim Drehen des Handys oder beim Ändern der Fenstergröße. Jeder Aufklapper einer Seite kommt darum aus `aufklapper(schluessel, aufschrift, …)`. Er vergisst seinen Zustand erst beim Neuladen.

### Diagramme
| Baustein in `ui/diagramme.js` | Wann | Beispiel |
|---|---|---|
| `linien()` | Verlauf über die Zeit | Depotwert und Investiertes Kapital |
| `vieleLinien()` | bis zu 50 Linien zum Vergleichen, mit einer Liste daneben | Charts, „Vergleich“ |
| `saeulen()` | Summen je Jahr | Dividenden und Zinsen |
| `jahresBild()` und `jahresTabelle()` aus `ui/jahresbild.js` | Dividenden und Zinsen je Jahr, auf jeder Seite gleich | Übersicht, Dividenden |
| `balken()` | Vergleich benannter Dinge, höchstens zwölf; mit `paare: true` zwei Werte je Ding | Gewinn je Papier, Aufteilung; dein Depot und der Index je Jahr |

- **Wann nicht:** bei weniger als drei Werten. Kreisdiagramme, räumliche Effekte und Bewegung beim Laden gibt es nicht.
- **Höhe:** Verlauf 260 px, Säulen 240 px, am Handy 200 px. Neben einem zweiten Bild sind 170 px erlaubt. `vieleLinien()` ist 420 px hoch, sonst lägen die Linien zu dicht.
- **Beschriftung:** Der Name steht am Ende der Linie oder neben dem Balken. Nur wo das nicht geht, steht ein Wort am Zeichen. Einen Satz, der Farben erklärt, gibt es nicht.
- **Unterscheidbar ohne Farbe:** durch Strichstärke, Schraffur, Beschriftung oder Vorzeichen. Jede Datenfarbe hat mindestens 3 : 1 zu `--blatt`. Ausgenommen sind Linien, die in `vieleLinien()` zurücktreten, solange eine andere hervorgehoben ist: Mit vollem Kontrast ginge die graue Indexlinie zwischen ihnen unter, und ihre Werte stehen in der Liste.
- **Achse:** Ihre Zahlen sind nie gröber gerundet als ihr Abstand. Dafür sorgt `diagramme.js`, auch bei einem neuen `fmt`.
- **Ablesen:** mit Maus, Finger und Tastatur. In `linien()` bewegen die Pfeile das Fadenkreuz um 5 Tage, mit Umschalt um 20, Bild auf und ab um 21. Pos1 und Ende springen, Esc schließt.
- **Dieselben Zahlen als Text:** Unter Säulen steht ein Aufklapper „Zahlen zeigen“ mit einer Tabelle. `aria-label` nennt Zeitraum, ersten und letzten Wert.
- **Dasselbe Bild auf zwei Seiten** hat dieselbe Form und dieselben Wörter, nur eine andere Größe.

### Seite „Charts“
- **Zwei Reiter:** „Depot“ zeigt das ganze oder das gewählte Depot; Filter und Suche gelten dort nicht. „Vergleich“ stellt Papiere, Käufe oder Gruppen nebeneinander. Zeitraum, Depot und Index stehen im Seitenkopf und gelten für beide.
- **Rechenweise:** immer nach Steuern und mit Dividenden und Zinsen. Ist unter „Papiere“ etwas anderes gewählt, sagt es ein Satz unter den Kacheln.
- **Höchstens 50 Linien.** Der Vergleich beginnt mit den zehn größten Papieren. Eine Linie bekommt nie eine eigene Farbe: Stärke, Strichart, Name am Ende und die Liste unterscheiden sie.
- **Was fehlt, steht einmal:** „Kaufpreis fehlt“ mit Weg steht über der Jahresrechnung, die Spalte „Ohne Kaufpreis“ nennt nur die Werte. Jahre ohne Indexbalken nennt ein gemeinsamer Satz. „Neu investiert“ bleibt Tinte.
- **Fehlt ein Indexkurs,** steht hinter dem Satz ein leiser Verweis zum längsten Zeitraum, in dem alle Käufe einen haben: „Zeitraum „5 Jahre“ wählen“ (`indexWeg()` aus `ui/rahmen.js`). Gibt es keinen, steht nur der Satz.
- **Ohne Bestand** gibt es keine Zahl: Die Linie hat dort eine Lücke, das Jahr fehlt unter „Zahlen zeigen“, und der Satz zum Index gilt für den letzten Tag mit Wert.
- **Stricharten** angehefteter Linien laufen entlang der Zeit (`strichProbe()` zeigt dieselbe in der Liste). Lange Namen am Linienende stehen in zwei Zeilen.
- **Die Liste neben dem Bild** nennt dieselben Zahlen als Text und rollt in ihrer Kachel. Das ist die einzige Liste, die das darf, denn Bild und Zeile müssen zugleich zu sehen sein.
- **Die Kachel im Vergleich** zeigt ihre Überschrift, obwohl sie allein steht: „Rendite gesamt im Verlauf“ oder „Gewinn im Verlauf“. Der Spaltenkopf der Liste heißt wie auf „Papiere“, darum steht dort nicht dasselbe.
- **Reiter „Depot“:** vier Kacheln: „Gewinn gegen den Index“, „Jahr für Jahr“ (Balken und Jahresrechnung), „Rückgang vom Höchststand“, „Anteil je Papier“.
- **Reiter „Vergleich“:** eine Kachel mit Bild (`vieleLinien()`) und Liste; darüber die Leiste mit „Linien“, Filter und „Prozent / Euro“.
- **Hin führen** neben Leiste und Taste je ein leiser Verweis: auf der Übersicht „Verlauf ansehen“ am Index und „Jahr für Jahr“ an der Rendite; auf „Papiere“ „Im Vergleich ansehen“ neben der Datei (dieselbe Aufteilung, Suche und Filter); auf der Seite eines Papiers unter dem Kurs und im Auszug eines Kaufs unter dem Bild „Im Vergleich ansehen“ (diese Linie ausgewählt neben „Alles zusammen“). Nie ein Hauptknopf.
- **Die Rendite je Kalenderjahr** steht am Rechner hier. In der Erklärung an der Rendite der Übersicht steht sie nur, wo die Charts sie nicht zeigen: am Handy und bei Suche oder Filter.
- **Die Kacheln klappen nie zu** und stehen darum nicht in der Tabelle unter [Zugeklappte Kacheln](#zugeklappte-kacheln).
- **Am Handy** (bis 760 px) steht statt der Charts nur ein Platzhalter aus `leereAnsicht('anfang', …)`: ein Satz, dass die Seite einen größeren Bildschirm braucht, und „Zur Übersicht“. Hin führen dort nur „Mehr“ und die Hilfe, keine Verweise in den Seiten.

## 6. Handeln

### Knöpfe
| Art | Klasse | Wann |
|---|---|---|
| Hauptknopf | `knopf('…', {…}, 'haupt')` | der eine nächste Schritt; höchstens einer je Ansicht und einer je Fenster |
| Knopf | `knopf('…')` | andere Handlungen |
| leiser Knopf | `knopf('…', {…}, 'leise')` | Nebenwege, Abbrechen, Handlungen in Zeilen (dort auch `mini`) |
| Link | `el('a', { href })` | führt zu einer Adresse, ändert nichts |

- „Hinzufügen“ gehört zum Rahmen und zählt nicht als Hauptknopf der Ansicht. Eine Seite, auf der man nur liest, hat keinen.
- **Maße:** 36 px hoch, am Handy 44 px, Radius 6 px, zwischen Knöpfen 8 px (`.knopfreihe`).
- **Zustände:** Beim Überfahren ändert sich der Rand. Der Fokus ist ein Ring von 3 px. Gesperrt heißt `disabled` und daneben steht der Grund. Während des Speicherns bleibt der Knopf fokussierbar (`aria-disabled`, nicht `disabled`), ein zweiter Klick sendet nichts, und er sagt, was geschieht: „Wird gespeichert …“, „Wird gelöscht …“ (`warten()` aus `ui/maske.js`).
- **Aufschrift:** ein Tuwort mit seiner Sache: „Kauf speichern“, „Belege hochladen“. Nie „OK“, „Ja“ oder „Weiter“ ohne Sache. Ausnahme: „Weiter“ in einem Fenster mit mehreren Schritten.
- **„…“ am Ende** steht nur, wenn vor der Wirkung noch eine Rückfrage oder Wahl kommt: „Zahlung nicht verwenden …“, „Löschen …“. „Kaufpreis eintragen“ und „Ändern“ brauchen es nicht.
- **Symbol allein** nur beim Auge am Handy, beim Pfeil „Nach oben“ und bei Sonne und Mond (`hellDunkel()` aus `ui/rahmen.js`). Alle haben ein `aria-label`.
- **Sonne und Mond** stehen ohne Wort, weil beide Zeichen für hell und dunkel jeder kennt und die Leiste ruhig bleiben soll. Was gerade gilt, ist umrandet, liegt auf `--blatt` und trägt `aria-pressed="true"`; `title` und `aria-label` sagen „Helle Ansicht“ oder „Dunkle Ansicht“. Folgt die Ansicht dem Gerät, sagen sie dazu „folgt dem Gerät“. Ein Klick setzt die Wahl fest; zurück zu „Wie das Gerät“ geht es unter Einstellungen › Darstellung. Eine weitere Ausnahme dieser Art braucht eine eigene Entscheidung.
- **Alles, was schreibt,** trägt `data-schreibt`. Daran erkennt Lotwise, was bei „nur lesen“ gesperrt wird.
- **Mehrere Handlungen in einer Zeile:** höchstens zwei sichtbar, der Rest im Menü aus `zeilenMenue()` (`ui/menue.js`). Es heißt „Mehr“ oder nennt mit `text`, was darin liegt: „Neu lesen, löschen …“. Pfeiltasten wandern darin, Esc schließt.

### Knopf, der sofort etwas sendet
Sendet ein Knopf, ohne vorher ein Fenster zu öffnen, kommt er aus `ui/senden.js`: `sendeKnopf(text, wort, tun, { worte, … }, art)`.
Gibt es den Knopf schon (Menü „Mehr“, Formular in der Seite), nimm `senden(knopf, wort, tun, { worte })`. Beide machen überall dasselbe:

1. **Gesperrt, aber fokussiert:** `aria-disabled` und `aria-busy`, nie `disabled`. Weitere Klicks und Tasten bewirken nichts.
2. **Das Wort beim Warten nennt die Tat:** „Wird eingelesen …“, „Wird gespeichert …“. Die Wörter stehen in `T.wartet`.
3. **Erfolg** ist eine Meldung unten; `tun()` gibt den Text zurück oder `{ text, rueck, danach }`. `rueck` macht daraus „Rückgängig“, `danach` zeichnet neu.
4. **Ein Fehler** steht am Knopf (`fehlerAmKnopf`), nie als Meldung unten. `worte(e)` gibt es nur, wo `fehlerText(e)` nicht reicht.
5. **Danach** ist der Knopf wieder frei, und der Fokus steht auf ihm. Ist er mit seiner Zeile verschwunden, steht der Fokus an der Überschrift des Abschnitts.

Schalter und Auswahlpunkte sind keine Knöpfe: Sie gelten sofort und springen bei einem Fehler zurück.

### Fenster
- **Wann:** für eine kurze Eingabe oder eine Rückfrage, bei der die Seite dahinter stehen bleibt. „Hinzufügen“ ist ein Fenster.
- **Wann nicht:** zum Lesen, für Einstellungen mit einem Schalter, für Erfolgsmeldungen. Über einem Fenster öffnet sich höchstens die Rückfrage `#nachfrage`.
- **Zwei Bausteine, Pflicht:** `formDialog()` für jede Eingabe und `rueckfrage()` für jede Frage vor einem Schritt mit Folgen, beide aus `ansichten/aktionen.js`. Ein Fenster mit eigener Hülle (Kauf, Vorschläge, Regeln, Filter) nimmt Öffnen, Satz am Feld, Zusammenfassung, Fuß und Warten aus `ui/maske.js`. Alle nutzen das eine `dialog` mit der Id `formular`.
- **Breite:** 460 px, für „Hinzufügen“ 560, mit zwei Spalten 640, für Sammellisten 760, für die Papiertabelle 1180. Radius 12 px. Am Handy füllt es den Schirm.
- **Fuß:** links leise „Abbrechen“, rechts der Hauptknopf. Der Fuß hat keine Trennlinie und bleibt beim Rollen sichtbar. Am Handy stehen beide in einer Reihe; ein langer Hauptknopf bricht in sich um.
- **Fokus:** Er geht ins erste Feld, bei Rückfragen auf „Abbrechen“, und Enter in einem Feld löst dort nichts aus; beides macht `rueckfrage`. Beim Schließen kehrt er zum auslösenden Knopf zurück (`ui/fokus.js`).
- **Schließen:** mit Esc oder „Abbrechen“. Ein Klick daneben schließt nicht, damit nichts Getipptes verloren geht.
- **Getipptes** schützt `dialogSchutz()`: „Eingaben verwerfen?“ mit „Verwerfen“ links und „Weiter bearbeiten“ als Hauptknopf rechts. Dieselbe Frage stellt `verlassenFragen()` beim Verlassen der Seite.

### Rückgängig oder Rückfrage
| Lage | Lösung |
|---|---|
| Lässt sich ganz zurücknehmen | keine Rückfrage: ein Klick, dann die Meldung mit „Rückgängig“ (`sofort()`) |
| Lässt sich nicht oder nur zum Teil zurücknehmen | `rueckfrage()` mit der Folge |
| Löscht einen Nutzer mit seinem Depot | zusätzlich den Namen eintippen |

Gleiche Taten verhalten sich gleich. „Ganz“ heißt: Nach „Rückgängig“ ist alles wie vorher. Eine beendete Anmeldung oder gelöschte Zugangsdaten kommen nicht zurück, also wird gefragt.
Ohne Rückfrage gibt es kein Feld „Grund“; im Verlauf steht ein fester, verständlicher Grund: „von Hand zurückgenommen“.
Die Fenster des Browsers (`confirm`, `alert`) nutzt Lotwise nie.

### Vorlage: Rückfrage
`rueckfrage({ frage, gegenstand, folge, zurueck, bleibt, mehr, eintippen, grund, tat, wartet, tun })`, von oben nach unten:
1. **Titel** als Frage mit Tuwort und Sache: „Beleg endgültig löschen?“
2. **Gegenstand** allein in einer Zeile: Dateiname, Name oder Papier mit Stückzahl und Tag.
3. **Folge** in einem Satz.
4. **Zurück:** ein Satz, ob es sich zurücknehmen lässt, immer an dieser Stelle.
5. **Was bleibt,** höchstens ein Satz; mehr steht in der Erklärung am Wort.
6. Nur wo nötig: ein Haken, der Name zum Eintippen und zuletzt „Grund (freiwillig)“.
7. **Fuß:** links leise „Abbrechen“ mit dem Fokus, rechts die Tat mit ihrer Sache: „Endgültig löschen“.

Danach folgt eine Meldung. Eine neue Rückfrage bekommt eine Zeile in `tests/oberflaeche/fenster.py`; ohne sie ist ein Test rot.

### Vorlage: Eingabefenster
`formDialog({ titel, unter, inhalt, grund, danach, speichernText, pruefen, speichern, feldnamen })`, von oben nach unten:
1. **Titel:** dieselben Worte wie der Knopf, der das Fenster öffnet.
2. **Unterzeile,** leise: worum es geht, etwa Papier und Tag.
3. **Felder,** Pflicht zuerst. Freiwilliges trägt „(freiwillig)“, Sternchen gibt es nicht.
4. **Hilfe** direkt unter dem Feld (`mitHilfe()`); eine lange Erklärung hängt am Wort.
5. **„Grund (freiwillig)“** ist immer das letzte Feld. Ist er vorausgefüllt, liegt er zugeklappt unter „Weitere Angaben“.
6. **Fehler:** `pruefen(fd)` gibt `[{ feld, name, satz }]` zurück, bevor etwas gesendet wird. Was der Server ablehnt, ordnet `feldnamen` dem Feld zu.
7. **Fuß:** links leise „Abbrechen“, rechts ein Tuwort mit seiner Sache: „Kurs speichern“, nie nur „Speichern“.

Auch ein neues Eingabefenster steht in `tests/oberflaeche/fenster.py`. Anmelden und Einrichten laden die App nicht; `anmeldung/anmeldung.js` hält dieselben Regeln von Hand.

### Formulare
- **Bausteine** in `ui/felder.js`: `textFeld`, `zahlFeld`, `auswahl`; das Depot mit `depotFeld()`.
- **Beschriftung** steht über dem Feld und bleibt stehen. Ein Platzhalter zeigt höchstens die Form: „Name, ISIN oder WKN“. Einheiten gehören ausgeschrieben in die Beschriftung: „Kurs in Euro“. Ein Datumsfeld heißt „Tag“.
- **Maße:** 36 px hoch, am Handy 44 px mit 16 px Schrift, damit das Handy nicht heranzoomt. Kurze zusammengehörige Felder stehen zu zweit, am Handy untereinander.
- **Pflicht** ist der Normalfall. Was freiwillig ist, trägt „(freiwillig)“ und liegt möglichst unter „Weitere Angaben“.
- **Vorbelegen,** was Lotwise weiß: das heutige Datum, das einzige Depot, den Kurs des Tages.
- **Zahlen** liest `leseZahl()`: „1.234,56“, „1234,56“ und „12,5“ gehen. Bei Mehrdeutigem fragt das Feld nach: „Sind das 1.080 Stück oder 1,08 Stück?“
- **Leere Auswahl** nennt die Tat: „Depot wählen …“. Weiß Lotwise das Depot nicht, ist keines vorgewählt, auch wenn es nur eines gibt.
- **Speichern:** Fenster und Textfelder mit Knopf. Haken und Auswahl in den Einstellungen gelten sofort.

### Auswahl mit Erklärsatz
**Pflicht**, wo jede Möglichkeit einen Satz braucht: `optionen(titel, punkte)` mit `option(eingabe, name, zusatz, vorgabe)` aus `ui/felder.js`.
Es ist ein `fieldset` mit `legend`. Je Zeile stehen der Punkt, der Name in normaler Schrift und darunter leise der Zusatz. Die Vorgabe steht zuerst und trägt „(Vorgabe)“. Am Handy ist jede Zeile mindestens 44 px hoch.

### Einstellung, die sofort gilt
**Pflicht** für jeden Haken und jede Auswahl in den Einstellungen: `schalter()` oder, für eine fertige Auswahl, `sofort()` aus `ui/schalter.js`.

- Die Überschrift trägt die Erklärung am Wort. Einen Knopf „Speichern“ gibt es dazu nicht.
- Ist die Wirkung nicht zu sehen, kommt eine Meldung, mit „Rückgängig“, wo es das gibt.
- Bei einem Fehler springt die Wahl zurück, und der Grund steht daneben.
- Lässt sich etwas gerade nicht umschalten, ist der Schalter gesperrt, und daneben steht, was dafür fehlt.
- Eine Kachel hat entweder sofort geltende Haken oder Felder mit „Speichern“, nie beides.

### Sammelfenster
Für viele gleiche Fälle auf einmal: Papiere, Splits, sichere Vorschläge, Dateien, Kontobewegungen. Die gemeinsamen Teile stehen in `ui/sammel.js`.

- **Von oben nach unten:** Titel ohne Anzahl (sie steht am Knopf), ein leiser Satz, der Stand, der Haken „Alle auswählen“ (`alleHaken()`), die Liste, der Fuß. Diese Hülle baut `sammelFenster()`; beim Öffnen liegt der Fokus auf dem Titel, weil die Liste noch lädt.
- **Der Haken** nimmt nur, was sich auswählen lässt. Ist ein Teil gewählt oder eine Zeile gesperrt, steht er dazwischen; ein Klick wählt alle, der nächste keine.
- **Jede Zeile** sagt, worüber man entscheidet: Datei oder Papier, Tag, der Weg zum Beleg (`belegWeg()`). Gleiche Zeilen nennen, worin sie sich unterscheiden. Am Handy steht vor jeder Zahl und über jedem Feld ihr Wort (`data-sp`). Wo jede Zeile ein Auswahlfeld hat (Depots und Bankkonten zuordnen), gibt es ihn nicht.
- **Fuß:** links „2 ausgewählt“, dann leise „Abbrechen“ (nach dem ersten erledigten Schritt „Schließen“), rechts der Hauptknopf mit Anzahl und Tat: „2 Dateien ablegen“. Ist nichts gewählt, ist er gesperrt und heißt „Dateien ablegen“; der Grund „Erst etwas auswählen“ steht als Erklärung an ihm, sichtbar bleibt „0 ausgewählt“. Beides macht `auswahlStand()`.
- **Schließen mitten im Lauf** fragt mit `schliessenFragen()`: „Anhalten und schließen“ oder „Weiterlaufen lassen“.

### Fehler im Formular
1. Geprüft wird beim Verlassen des Feldes und beim Speichern, nicht beim ersten Buchstaben.
2. Der Satz steht **am Feld** und sagt, was zu tun ist: „Trag die Stückzahl ein.“ Dazu bekommt das Feld einen roten Rand und `aria-invalid`.
3. Über dem Hauptknopf steht einmal die Zusammenfassung mit der Anzahl: „2 Angaben fehlen noch.“ Der Fokus geht ins erste falsche Feld. Beides macht `beanstanden()` aus `ui/maske.js`.
4. Auch Fehler vom Server gehören ans Feld (`vomServer()`). Nur was zu keinem Feld gehört, steht über dem Fuß, und der Fokus bleibt auf dem Knopf.
5. Eingaben bleiben immer stehen.

### Meldung unten
`toast(text, rueck, knopfText)` aus `ui/meldung.js` bestätigt, was gerade geschehen ist: „Kauf gespeichert: Nordlicht Energie AG, 40 Stück.“
Sie steht 6 Sekunden, mit Knopf 9 Sekunden, und wartet, solange Maus oder Fokus darauf ist. Es gibt immer nur eine.
**Nie** steht dort ein Fehler, den man beheben muss. Der gehört dorthin, wo man gedrückt hat.

### Hinweis im Inhalt
**Pflicht** sind genau zwei Formen, beide aus `ui/bausteine.js`. Eigene Kästen gibt es nicht. Die Bänder über der Seite sind etwas anderes.

| Form | Wann | Aufbau |
|---|---|---|
| `nachtragen(wort, erklaerung, folge, wege)` | etwas fehlt, und du kannst es nachtragen | gelbes Wort, ein Satz mit der Folge, dahinter der Weg |
| `hinweis(art, zeichen, titel, inhalt, knoepfe)` | etwas ist geschehen oder gestört | blauer Kasten mit Zeichen, Satz und Knopf |

Auf dem Grund liegen `hinweis()` und Fehlerbänder auf `--blatt` mit einem Rand in `--fein` und Radius 6 px, in einer Kachel auf `--durchschlag`.

- **Der Weg** ist ein Link, wenn er zu einer anderen Stelle führt, und ein gewöhnlicher Knopf, wenn er ein Fenster öffnet. Es sind höchstens zwei.
- Die lange Erklärung steht am Wort. Dieselbe Sache sieht überall gleich aus: „Kaufpreis fehlt“ am Papier und am aufgeklappten Kauf.

### Weg zum Beleg
**Pflicht** für jeden Verweis auf eine Belegdatei: `belegWeg(beleg, { spalte, papier, tag })` aus `ui/beleg.js`.
**Bild einer Belegseite:** immer mit `seitenBild(bild, adresse)`. So fragt der Browser höchstens zwei Seiten zugleich an.

- Er heißt „Beleg ansehen“; nur in einer Spalte „Beleg“ am Handy genügt „Beleg“. In „Alle Belege“ ist der Dateiname der Verweis. Fällt die Spalte am Handy weg, steht „Beleg ansehen“ unter dem Tag. Vorleseprogramme hören Papier und Tag dazu.
- Er öffnet immer die Datei in einem neuen Tab. Sind Beträge verborgen, fragt `ui/dateischutz.js` vorher; darum bleibt er ein echter Link.
- Das Fenster auf der Seite „Konten“ zeigt nur eine Stelle und heißt „Stelle im Auszug“.
- **Fehlt der Beleg,** steht gelb „Beleg fehlt“ und daneben „Beleg anhängen“ (`belegOder()`, `belegAnhaengen()`).
- **Von selbst gebucht:** Was Lotwise ohne Abrechnung aus dem Kontoauszug bucht, trägt dahinter den Verweis „von selbst gebucht“ (`selbstWeg()`). Er führt zur erledigten Frage.

### Von selbst getan
**Pflicht** für alles, was Lotwise ohne Antwort des Nutzers anlegt, zuordnet oder bucht.

- **Ein Wort:** „von selbst“, wo nötig mit „angelegt“, „zugeordnet“ oder „gebucht“. Der Grund steht am Wort. Hat sich eine Frage nur erledigt, heißt es „hat sich erledigt“, ohne Knopf.
- **Ein Ort:** „Erledigte Fragen“ zeigt jede Art gleich aufgebaut: was geschah, „von selbst“, Papier und Tag. „Von selbst getan (5)“ führt gefiltert dorthin. Eine neue Art bekommt eine Zeile in `SELBST` (`ansichten/belege.js`).
- **Ein Rückweg:** rechts in der Zeile „Zurücknehmen“ (`selbstZurueck()`). Danach steht die Frage wieder da. Bei einem Papier steht dort „Papier zusammenführen“.
- **Ein Hinweis:** Nach dem Hochladen steht eine Zeile da, „Von selbst: 1 Depot, 14 Papiere. Ansehen“, ebenso in der Benachrichtigung. Was null ist, fehlt.
- **Geht es gerade nicht,** sagt die Meldung, was zuerst zurückzunehmen ist.

### Belege hochladen
**Pflicht**, wo man Dateien abgibt: `ablage()` aus `ui/ablage.js`, eine gestrichelte Fläche mit „Belege hochladen“, daneben leise „Ganzen Ordner auswählen“, darunter „Oder zieh die Dateien hierher.“

- Jeder Knopf öffnet gleich die Dateiauswahl. Ohne Fläche nimmst du `wahlKnopf()`. Bestimmte Belege heißen beim Namen: „Kontoauszüge hochladen“.
- „Belege hochladen“ ist der Hauptknopf, außer die Ansicht hat schon einen. Am Handy fehlen Ordner und Ziehen.
- `ziehen(bereich, marke)` nimmt Gezogenes auf der ganzen Seite oder im ganzen Fenster an.

## 7. Zustände

Jede Ansicht hat diese Zustände. Baue sie mit und sieh sie dir an.

| Zustand | Was dasteht | Baustein |
|---|---|---|
| **lädt, ganze Seite** | sofort Titel und drei leere Kacheln; dauert es lange, ein Satz dazu | `laedtBaender()` aus `ui/bausteine.js`; vor dem ersten Laden `geruest()` in `app.js` |
| **lädt, ein Teil** | „Lädt …“ an der Stelle des Inhalts | `laedtText()` aus `ui/bausteine.js`; Vorleseprogramme sagen es an |
| **leer, noch nichts da** | Überschrift ohne Punkt, ein Satz, ein Hauptknopf | `leereAnsicht('anfang', …)` |
| **leer durch Suche oder Filter** | „Kein Beleg passt dazu.“ und der Weg zurück | `leereAnsicht('treffer', …)` |
| **leer im Zeitraum** | „In diesem Zeitraum gab es keine Zahlungen.“ und „Seit Kauf zeigen“ | `leereAnsicht('zeitraum', …)` |
| **kleiner Teil leer** | ein leiser Satz | `leereAnsicht('klein', …)` |
| **Laden misslungen** | was fehlt, der Grund und „Noch einmal“, mit `role="alert"` | `ladeFehler(was, e, nochmal)` aus `ui/felder.js`; ganze Seite wie `nichtGeladen()` in `app.js` |
| **ein Teil misslungen** | ein Satz und „Noch einmal“ in diesem Teil, alles andere erscheint | `teil()` und `kasten()` |
| **Speichern misslungen** | Fehler am Knopf oder Feld, Eingaben bleiben | im Fenster `fehlerBand(fehlerText(e))`, am Feld `felderMarkieren()`, bei einem Knopf ohne Fenster `fehlerAmKnopf(e)` |
| **Antwort unklar** | „Es ist entweder alles gespeichert oder nichts.“ und ein gefahrloser zweiter Versuch | `fehlerText()` |

### Leere Ansicht
`leereAnsicht(lage, { satz, titel, knoepfe, flaeche, zurueck, nurSuche })` aus `ui/bausteine.js` ist Pflicht. Eine eigene Klasse dafür gibt es nicht.

| Lage | Aufbau |
|---|---|
| `anfang` | Überschrift ohne Punkt („Noch keine Belege“). Ein Satz: was hier erscheint oder wie es sich füllt. **Genau ein Hauptknopf**, der das Fehlende bringt und zur Seite passt; führt er zur Dateiauswahl, heißt er „… hochladen“. Höchstens ein gewöhnlicher Knopf daneben. Unter „Belege“ steht statt der Knöpfe die Fläche zum Hochladen (`flaeche`). |
| `treffer` | Suche und Filter bleiben stehen, Spaltenköpfe ohne Zeilen nicht. Ein Satz, darunter „Filter zurücksetzen“, bei reiner Suche „Suche leeren“. Diesen Weg gibt es nur an dieser einen Stelle. |
| `zeitraum` | Ein Satz und „Seit Kauf zeigen“. |
| `klein` | Nur ein Satz: ein Bild ohne Werte, eine kleine Liste in einer Einstellung. Keine Überschrift, kein Knopf. |

- Der Weg zurück führt immer zu etwas. Gibt es auch ohne Suche und Filter nichts, liegt es am Zeitraum; `leereAuswahl()` in `ui/rahmen.js` entscheidet das.
- Warten schon Fragen auf dich, ist „Fragen klären“ der Hauptknopf, und „Belege hochladen“ steht als gewöhnlicher Knopf da.
- Ein Fehler sieht nie so aus. Was nicht geladen ist, ist nicht leer: `ladeFehler()`.
- Die Startseite eines leeren Kontos (Begrüßung mit Beispielrechnung) ist die einzige Ausnahme.

### Für alle Zustände
- „Lädt“ steht nie allein auf einer leeren Seite. Ein Rad, das sich dreht, gibt es nicht.
- „Nichts geändert.“ steht nur nach einem Speichern, nie nach einem misslungenen Laden.
- Fehlernummern, englische Texte und Feldnamen aus dem Server erscheinen nie.

### Nur lesen
Ohne Verbindung oder Anmeldung bleibt alles lesbar, und das Band sagt den Grund. `baender()` setzt dafür `nur-lesen` am `body`.
Alles mit `data-schreibt` ist dann gesperrt, und zwar **für Maus, Finger und Tastatur**: blass, `aria-disabled="true"`, ohne Wirkung bei Enter, Leertaste und Pfeiltasten.
Auch Ablegen von Dateien und die Taste N sind gesperrt. Getipptes bleibt stehen und lässt sich später speichern.

### Abgemeldet
- Nach dem Abmelden zeigt kein Tab mehr etwas vom Depot. Jeder geht zur Anmeldung.
- Wartet in einem Tab noch etwas, das nur dort steht (Rest eines Uploads, Vorschau eines Imports, in einem anderen Tab auch eine Eingabe), bleibt er offen: `warteblatt()` in `ui/dialogschutz.js` verdeckt alles, sagt es und führt in einem neuen Tab zur Anmeldung. Meldet sich derselbe Nutzer wieder an, geht es dort weiter, bei einem anderen beginnt der Tab von vorn.
- Was im Speicher eines Moduls wartet, meldet es mit `wartendes()` aus `ui/dialogschutz.js` an.
- Hat der Server das Abmelden nicht bestätigt, bleibt die Seite, und eine Meldung mit „Noch einmal“ sagt es.

### Verborgene Beträge
- Der Schalter „Beträge verbergen“ ersetzt Beträge und Stückzahlen durch „•••••“. Prozente, Kurse je Stück, Daten und Namen bleiben.
- Beträge schreibst du darum nur mit `B()`, `BF()`, `eur()` und `betrag()`, Stückzahlen nur mit `stk()`. Dann verbergen sie sich von selbst, auch im `aria-label`.
- Diagramme in Euro zeigen keine Werte an der Achse. Balkenlängen dürfen bleiben.
- Farbe und Vorzeichen: Die Farbe bleibt, das Vorzeichen verschwindet mit dem Betrag.
- Dateien mit echten Beträgen öffnen sich erst nach der Rückfrage aus `nachfragen()` (`ui/dateischutz.js`).
- Eingabefelder zeigen, was du selbst tippst.

## 8. Farbe, Schrift, Maße

Farben und Größen kommen nur aus den Namen in `oberflaeche/app.css`. Feste Werte im Code sind nicht erlaubt. Gerechnete Maße setzt die Eigenschaft `stil` von `el()`, nie ein `style`-Attribut.

### Farben
| Name | Hell | Dunkel | Wofür | Kontrast zu `--blatt` / `--durchschlag`, hell |
|---|---|---|---|---|
| `--grund` | `#f2f6fa` | `#0e131d` | Grund jeder Seite | Tinte darauf 14,5 |
| `--blatt` | `#ffffff` | `#141a26` | Kachel, Fenster, Felder | – |
| `--durchschlag` | `#e8eff6` | `#1e2737` | Band in einer Kachel, Leiste | – |
| `--tinte` | `#16233b` | `#eaf0f8` | Text, Beträge, Hauptknopf | 15,7 / 13,5 |
| `--tinte-2` | `#4a5872` | `#a9b6ca` | Zusätze, Tabellenköpfe | 7,2 / 6,2 |
| `--kuli` | `#1c4fae` | `#8db6ff` | Gewinn; Unterstrich von Links; Fokusring | 7,6 / 6,5 |
| `--rot` | `#b42318` | `#ff9a8a` | Verlust; Fehler | 6,6 / 5,7 |
| `--marker` | `#ffe26a` | `#5c4b00` | nur Offenes, das du klären kannst | Tinte darauf 12,2 |
| `--rand` | `#7d8aa0` | `#74829b` | Rand von Feldern und Knöpfen | 3,5 / 3,0 |
| `--fein` | `#cfd9e4` | `#323e53` | Rand der Kachel, feine Linien im Diagramm; nie allein wichtig | 1,4 |
| `--kuli-f` | `#2f62c4` | `#6a99f2` | Flächen im Diagramm: Gewinn, Ausgezahltes | 5,7 / 4,9 |
| `--rot-f` | `#c43a2b` | `#e8705f` | Flächen im Diagramm: Verlust | 5,3 / 4,5 |
| `--grau-f` | `#7d8aa0` | `#6b7993` | Flächen ohne Wertung: Investiertes Kapital, Anteile | 3,5 / 3,0 |

- **Blau und Rot** stehen nur für Gewinn und Verlust und nie allein: Das Vorzeichen steht immer dabei. Rot darf außerdem Fehler zeigen, dann mit Satz.
- **Beim Unterschied zum Index** gilt dasselbe: vorn ist blau, hinten ist rot, mit Vorzeichen.
- **Gelb** (`mark`, `.zahl`) steht nur an Offenem und hat immer einen Weg daneben. Geschätztes und Veraltetes ist nicht gelb.
- **Hell und Dunkel** ändern nur die Werte dieser Namen, nie Aufbau oder Bedeutung. Dunkel steht zweimal in `app.css`, für das Gerät und für den Schalter. Beide Stellen müssen gleich sein.

### Schrift
Zwei Familien vom Gerät: `--z` für Überschriften und Zahlen, `--t` für Text. Zahlen stehen mit gleich breiten Ziffern (`.num`).

| Name | Rechner | Handy | Wofür |
|---|---|---|---|
| `--g1` | 52 | 44 | die eine große Zahl der Übersicht |
| `--g2` | 28 | 28 | `h1`; unter 360 px Breite 24 |
| `--g3` | 20 | 20 | `h2`, Nebenzahlen |
| `--g4` | 16 | 16 | `h3`, Betrag der Summe |
| `--g5` | 14 | 15 | Text, Tabellen, Knöpfe |
| `--g6` | 12,5 | 12,5 | Zusätze und Tabellenköpfe; kleiner geht nichts |

Die Schrift ist auf jedem Gerät eine andere, und manche läuft ein Fünftel breiter als die von Windows. Darum hängt nichts davon ab, dass ein Text gerade noch
in seine Zeile passt: Er darf umbrechen, ohne dass etwas darüberliegt oder ein Wort abgeschnitten ist. `test_schmal.py` prüft jede Seite auch mit breiter Schrift.

Der Titel einer Frage auf „Belege“ hat 24 px. Weitere Größen kommen nicht dazu. Kursive Schrift, Großbuchstaben als Schmuck und unterstrichene Überschriften gibt es nicht.

### Abstände und Maße
| Name | px | Wofür |
|---|---|---|
| `--a1` | 4 | Name zu Zusatzzeile |
| `--a2` | 8 | zwischen Knöpfen, Feld zu Hilfe |
| `--a3` | 12 | Überschrift zu Inhalt |
| `--a4` | 16 | zwischen Feldern; Seitenrand am Handy; am Handy in der Kachel |
| `--a5` | 24 | zwischen Gruppen; in und zwischen Kacheln |
| `--a6` | 36 | Seitenrand am Rechner |

- **Breiten:** Inhalt höchstens 1252 px, Einstellungen 820 px, Text höchstens `70ch`.
- **Radius:** 6 px, Fenster und Kacheln 12 px. **Schatten** nur an Schwebendem: `--schwebt` für Menüs, `--fenster` für Fenster.
- **Umbrüche:** 760 px für das Handy (`schmal()` in `ui/breite.js`) und 1180 px für schmale Rechner. Neue Grenzen kommen nicht dazu.
- **Bewegung:** höchstens 120 ms und nur an Rand und Blase. Bei `prefers-reduced-motion` entfällt sie ganz.
- **Ebenen (`z-index`):** Auswahl 15, Kopf am Handy 30, Leiste unten und Menüs 40, Werte im Diagramm 80, Meldung 90, Erklärung 95.

## 9. Zahlen

| Was | So | Baustein |
|---|---|---|
| Betrag | „1.234,56 €“, immer mit Cent in Rechnung und Tabelle | `B()`, `eur()` |
| Gewinn oder Verlust | „+8.363,26 €“, „−1.666,80 €“ mit echtem Minuszeichen | `BF()` |
| Diagramm und Vergleich | ohne Cent: „58.559 €“ | `B(v, 0)`, `kompakt()` |
| Prozent | eine Stelle: „+10,2 %“ | `PF()`, `pct()` |
| Unterschied zweier Prozentwerte | „2,0 Prozentpunkte“ | – |
| Stückzahl | „50,5 Stück“, so viele Stellen wie nötig | `stk()` |
| Tag | „23.12.2026“ | `datum()` |
| Zeitpunkt | „23.12.2026 11:04“ | `zeitpunkt()` |
| Anzahl | „1 Kauf“, „1.250 Käufe“, mit Tausenderpunkt | `toLocaleString('de-DE')` |

- **Abzüge** stehen überall mit Minus, auch in Tabellen und Einzelheiten.
- **Kein Wert:** „–“ aus `leer()`. Null ist „0,00 €“, das ist etwas anderes.
- **Fehlt etwas,** steht in der Rechnung ein leerer gestrichelter Platz und der Grund am Namen.
- **Rendite im Jahr** gibt es erst ab einem Jahr. Vorher steht dort „unter 1 Jahr“ aus `paEl()`.
- **Vor oder nach Steuern:** Lotwise rechnet nach Steuern. Dabei steht das nur, wenn du auf „vor Steuern“ umgestellt hast. Die Wahl gilt, bis du Lotwise neu öffnest; danach gilt wieder „nach Steuern“.
- **Zeitbezug:** Eine Zahl sagt, für wann sie gilt, wenn es nicht heute ist: „Wert am 31.12.2025“. Den Tag der Schlusskurse nennt die Übersicht einmal.
- Gerechnet wird in `rechnen.js` und `engine.js`, nie in einer Ansicht. Gerundet wird erst beim Anzeigen.

## 10. Text

- **Alle Texte** stehen in `oberflaeche/js/texte.js`. Ansichten enthalten keine deutschen Wörter.
- **Anrede:** du, klein geschrieben. Lotwise handelt in der dritten Person: „Lotwise fragt nach.“ Nie „wir“ und nie „ich“.
- **Sätze:** kurz und ganz, Richtwert höchstens 15 Wörter. Tuwörter statt Hauptwörter. Kein Schrägstrich, kein „bzw.“, kein „z. B.“, keine Klammern mit Nebensachen.
- **Trennung:** Angaben in einer Reihe trennt ein Komma. Der Mittelpunkt „·“ und der Gedankenstrich trennen nichts.
- **Fehlersatz:** was ist, dann was du tun kannst. Keine Entschuldigung, kein Ausrufezeichen, keine Schuld.
- **Bedienung:** „Wähle“ statt „Klicke“ oder „Tippe“, denn Lotwise läuft an Maus und Finger.
- **Rat:** Lotwise berichtet, was war. Es empfiehlt keinen Kauf und keinen Verkauf.
- **Ehrlich:** „geschätzt“ und „fehlt“ statt „ca.“ und „n/a“.

### Wortliste
| So heißt es | Nicht |
|---|---|
| Investiertes Kapital | Netto-Einzahlung, eingesetztes Geld |
| Depotwert | Portfoliowert, Gesamtwert |
| Gewinn, Verlust | Performance, G/V, Ergebnis |
| Kaufpreis | Einstand, Anschaffungskosten |
| Erhalten und gezahlt | Zurückbekommen, schon zurückbekommen, Rückflüsse |
| Papier; als Seite „Papiere“ | Titel, Asset, Position, Instrument |
| Kauf | Tranche, Lot |
| Dividenden und Zinsen | Erträge, Income |
| Vor Steuern, Ausgezahlt | brutto, netto |
| nach Steuern, vor Steuern | nach Steuer |
| Buchung (was in deinem Depot steht); das Tuwort heißt „eintragen“ | Eintrag, Handeingabe |
| Kontobewegung | Umsatz, Transaktion, Eintrag |
| Beleg; bei der Bank Depotauszug, Kontoauszug | Dokument; „Abrechnung“ als Linkwort |
| Belege | Prüfliste, Posteingang |
| Frage | Prüfpunkt, Aufgabe |
| Vergleich mit der Bank | Abgleich |
| zurücknehmen | außer Kraft setzen, stornieren; „Storno“ nur für das der Bank |
| nicht verwenden (Beleg, Zahlung, Zeile); Frage schließen | weglassen, ignorieren, verwerfen |
| zuordnen | verknüpfen, umhängen |
| von Hand eintragen, Kurs von Hand | manuell, Handkurs |
| einlesen | importieren |
| Benachrichtigung, Empfänger; „Regel“ nur auf der Seite „Konten“ | Kursregel, Meldeweg, Alarm |
| Konto (Anmeldung), Bankkonto, Depot | Account |
| Verwalter | Admin |
| MCP als Name des Reiters; im Text „KI-Programm“ und „Zugangsschlüssel“ | Token, Client |
| „Beleg fehlt“; kommt keiner, „kein Beleg“ ohne Gelb | ohne Beleg |
| Beleg ansehen; am Handy in der Spalte „Beleg“ nur „Beleg“ | Original öffnen, Ansehen, Abrechnung |
| Beleg anhängen (an eine Buchung) | Beleg hochladen, Beleg nachreichen |
| Belege hochladen, Kontoauszüge hochladen | Belege auswählen, PDFs auswählen |
| Ganzen Ordner auswählen | Ordner auswählen |
| Stelle im Auszug | Beleg der Kontobewegung |
| Filter zurücksetzen | Alle zurücksetzen, Filter löschen |
| (Vorgabe) | (Standard), empfohlen |
| Alle auswählen; „2 ausgewählt“ | Alle vollständigen auswählen, markiert, gewählt |
| Abbrechen; „Schließen“ erst, wenn etwas erledigt ist, und in Fenstern ohne Tat | Zurück, Fertig |

Ein neues Fachwort kommt zuerst mit einer Erklärung in `T.woerter`. Fremde Namen wie ISIN, FIFO und ETF bleiben und sind erklärt.

## 11. Handy

Gebaut wird für 390 px, geprüft auch bei 320 px.

- **Eine Spalte.** Nichts läuft seitlich über, außer Reitern und breiten Zahlentabellen in `.tab-scroll`.
- **Dieselben Zahlen und Handlungen** wie am Rechner. Anders sind nur die Anordnung und was zugeklappt ist. Einzige Ausnahme ist die [Seite „Charts“](#seite-charts), die dort nur einen Platzhalter zeigt.
- **Tabellen** zeigen links Name und Zusätze, rechts höchstens zwei bis drei Werte untereinander (`.schmal`, `.nb`, `.nur-schmal`). Der Rest steht nach dem Antippen.
- **Tippflächen:** 44 px für Knöpfe, Felder, Reiter und Zeilen. Ein erklärtes Wort, das allein steht, bekommt dieselbe Fläche, ohne größer auszusehen. Mitten im Satz sind 24 px genug.
- **Leiste unten:** Der Inhalt endet 128 px darüber. Ein Feld oder Knopf mit Fokus liegt nie unter der Leiste oder dem Kopf.
- **Nichts nur beim Darüberfahren:** Es gibt keine Knöpfe, die erst mit der Maus erscheinen.
- **Nur am Rechner** darf es das Ziehen von Dateien und Tasten geben. Der Text dazu trägt `.nur-breit`.

### Zugeklappte Kacheln
Zugeklappt wird nur am Handy und nur auf Übersicht, Papierseite und „Dividenden & Zinsen“. Am Rechner sind alle Kacheln offen, ohne Pfeil und ohne Kernzeile.
Auf allen anderen Seiten klappt keine Kachel zu, denn dort kommt man zum Arbeiten oder Nachschlagen. Die Listen unter „Papiere“, „Konten“ und „Belege“ bleiben so immer offen.

Die wichtigste Kachel einer Seite ist immer offen und **hat keinen Pfeil**. Ein Pfeil heißt immer: lässt sich auf- und zuklappen.

| Seite | Immer offen, ohne Pfeil | Anfangs offen | Anfangs zu, mit dieser Kernzeile |
|---|---|---|---|
| Übersicht | Verlauf | – | Hinweise: die Anzahl steht in der Überschrift |
| | | | So kommt der Wert zustande: „+10.846,85 € Kursgewinn“ |
| | | | Gewinn je Papier: „+8.363 € Gewinn, Weltaktien ETF (Beispiel)“ |
| | | | Zuletzt eingegangen: „46,38 € am 10.06.2026“ |
| | | | Dividenden und Zinsen je Jahr: „780 € ausgezahlt 2026“ |
| | | | Aufteilung nach Land: „51,4 % Anteil, Deutschland“ |
| Papier | Stand heute | Deine Käufe | Kurs: „98,00 € am 15.12.2026“ |
| | | | Verkäufe: „5.212,35 € ausgezahlt“ |
| | | | Ausschüttungen: „903,91 € ausgezahlt“; gab es nur Abzüge, „nichts ausgezahlt, nur Steuern und Gebühren“ |
| | | | Splits: „Split am …“, der jüngste |
| Dividenden & Zinsen | die Rechnung | Zuletzt | Je Jahr: „780 € ausgezahlt 2026“ |
| | | | Je Papier: „2.484,81 € ausgezahlt, Kupferberg 2,5 % Anleihe 2016/2030“, das Papier mit dem größten Betrag |

- **Aussehen:** Pfeil ▸ und Überschrift, darunter die **Kernzeile**: eine Zahl mit höchstens sechs Wörtern. Sie nennt, was die Kachel am ehesten beantwortet, und keine Zahl, die schon frei auf der Seite steht. Es ist dieselbe Zahl wie in der offenen Kachel und auf den anderen Seiten. Links und Umschalter der Kachel erscheinen erst, wenn sie offen ist.
- **Offen** bleiben Überschrift und Kernzeile stehen, damit nichts springt.
- **Die Erklärung** hängt am Handy am Wort in der Kernzeile und nicht an der Überschrift, denn diese klappt auf und zu.
- **Offenes wird nie versteckt:** Enthält eine zugeklappte Kachel etwas Gelbes, steht es unter der Kernzeile, mit dem Weg dahinter: „Kaufpreis fehlt“, „Kaufpreis eintragen“. Ist sie offen, entfällt diese Zeile, denn es steht dann im Inhalt.
- **Antippen:** Die ganze Zeile klappt auf und zu, außer auf Links und erklärten Wörtern. Sie ist mindestens 44 px hoch.
- **Merken:** Lotwise merkt sich je Gerät, welche Kacheln offen sind, auch nach dem Neuladen. Gemerkt wird nur auf oder zu, nie eine Zahl.
- **Drehen:** Quer ist das Handy meist breiter als 760 px und zeigt die Ansicht für den Rechner mit allen Kacheln. Zurück im Hochformat steht alles wieder wie vorher.
- **Tastatur und Vorlesen:** Die Überschrift ist eine `h2` mit einem Knopf darin, mit `aria-expanded` und `aria-controls`. Enter und Leertaste klappen, der Fokus bleibt auf dem Knopf. Was zu ist, ist `hidden` und mit Tab nicht erreichbar.
- **Sprungziele:** Führt ein Link oder eine Adresse in eine zugeklappte Kachel, geht sie auf.
- **Diagramme** werden erst beim Aufklappen gezeichnet, vorher haben sie keine Breite.
- **Drucken:** Auf Papier steht jede Kachel offen, mit ihrem Bild. Danach ist wieder zu, was zu war.

## 12. Barrierefreiheit

- **Kontrast:** Text 4,5 : 1, Ränder von Feldern und Datenfarben 3 : 1, hell und dunkel.
- **Tastatur:** Alles geht ohne Maus, in der Reihenfolge des Lesens. Zeilen einer Tabelle sind über den Knopf im Namen erreichbar.
- **Fokus:** 3 px in `--kuli` mit 2 px Abstand, immer sichtbar. Nach Neuzeichnen, Schließen und „mehr zeigen“ steht er an einer sinnvollen Stelle, nie auf `body`.
- **Aufbau:** eine `h1` je Seite, keine übersprungene Stufe. Abschnitte sind `section` mit `aria-labelledby`.
- **Echte Elemente:** Was handelt, ist `button`. Was zu einer Adresse führt, ist `a`.
- **Ansagen:** Fehler mit `role="alert"`, Fortschritt mit `role="status"`. Zeichen wie ▸ und ▲ sind `aria-hidden`, daneben steht der Zustand im Attribut.
- **Nie allein Farbe,** nie allein Form, nie allein Ort. Der Strich hat für Vorleseprogramme immer einen Satz.
- **Vergrößern:** Bei 200 % Zoom bleibt alles lesbar und bedienbar. Bleiben dabei höchstens 760 px Breite, zeigen die Charts ihren Platzhalter.

## 13. Prüfliste

Für jede neue und jede geänderte Seite. Sieh sie dir in der laufenden App an, bei 1440 und 390 px, hell und dunkel.

**Sichtbar**
- [ ] Kein sichtbarer Satz hat mehr als 12 Wörter; Ausnahmen stehen in Abschnitt 2.
- [ ] Unter keiner Überschrift steht ein Satz, der nur erklärt.
- [ ] Jede Erklärung kommt aus `erkl`, `erklAn` oder `T.woerter`; `title` erklärt nichts.
- [ ] Jede Tatsache steht auf der Seite nur einmal. Ausgenommen sind Depotwert, Investiertes Kapital und die Kernzeile einer Kachel.
- [ ] Keine Überschrift wiederholt nur das Wort des Knopfs oder Schalters darunter.

**Bausteine**
- [ ] Der Kopf kommt aus `kopf()`; die Unterzeile nennt nur den Umfang.
- [ ] Es gibt höchstens einen Hauptknopf in der Ansicht und einen im Fenster.
- [ ] Jede Summe ist auf den Cent die Summe ihrer Zeilen; ihr Strich kommt aus `strich()`.
- [ ] Am Doppelstrich und am einfachen Strich steht kein sichtbarer Satz; am gestrichelten stehen Grund und Weg.
- [ ] Es gibt keine neue Klasse für Liste, Aufklapper, Menü, Linkknopf oder leere Ansicht.
- [ ] Jeder Inhalt liegt in einer Kachel aus `kachel()` oder `abschnitt()`; Steuerndes steht frei. Keine Kachel liegt in einer anderen, und keine besteht nur aus Kennzahlen.
- [ ] Tabellen und Bänder gehen bis an den Rand der Kachel. Auf dem Grund liegt kein Band aus Zeilen.
- [ ] „Lädt …“ kommt aus `laedtText()`, „Mehr zeigen“ aus `mehrKnopf()`.
- [ ] Ein Knopf, der sofort sendet, kommt aus `sendeKnopf()` oder `senden()`.
- [ ] Leiste, Hinweis, Auswahl, Schalter, Belegverweis, Ablage und Sammelfenster kommen aus ihrem Baustein (Abschnitte 5 und 6).
- [ ] Dieselbe Sache heißt und sieht aus wie auf den anderen Seiten (Wortliste, Spaltennamen, Ort der Knöpfe).

**Farbe und Maße**
- [ ] Blau und Rot stehen nur an Gewinn und Verlust, mit Vorzeichen; Kaufpreis und Steuerabzug sind Tinte.
- [ ] Gelb steht nur an Offenem, und daneben steht der Weg.
- [ ] In `app.css` stehen für Neues nur Namen, keine festen Farben und Schriftgrößen.
- [ ] Keine Schrift ist kleiner als 12,5 px.

**Zustände**
- [ ] „Lädt“, leer, leer durch Filter und Laden misslungen sind gebaut und angesehen; alles Leere kommt aus `leereAnsicht()`.
- [ ] Auf- und Zugeklapptes bleibt beim Neuzeichnen und beim Drehen, wie es war.
- [ ] Ein Fehler beim Speichern steht am Feld oder Knopf, und die Eingaben sind noch da.
- [ ] Alles Schreibende trägt `data-schreibt`; bei „nur lesen“ senden Klick, Enter, Leertaste und Pfeiltasten nichts.
- [ ] Bei „Beträge verbergen“ ist kein Betrag und keine Stückzahl zu lesen, auch nicht in Blase, `aria-label` und Achse.
- [ ] Was sich ganz zurücknehmen lässt, fragt nicht und bietet „Rückgängig“; alles andere fragt mit `rueckfrage()`.
- [ ] Ein neues Fenster entsteht mit `formDialog()` oder `rueckfrage()` und steht in `tests/oberflaeche/fenster.py`.

**Bedienung**
- [ ] Alles geht nur mit Tab, Enter, Leertaste, Pfeilen und Esc.
- [ ] Der Fokus ist immer sichtbar, am Handy auch nicht von der Leiste verdeckt, und nach dem Schließen wieder am Auslöser.
- [ ] Jedes Diagramm lässt sich mit der Tastatur ablesen oder hat eine Tabelle.
- [ ] Ein Bild mit vielen Linien kommt aus `vieleLinien()`, zeigt höchstens 50 und hat seine Liste daneben; keine Linie hat eine eigene Farbe.
- [ ] Es gibt genau eine `h1` und keine übersprungene Überschrift.

**Handy**
- [ ] Bei 320 und 390 px rollt die Seite nicht seitlich, kein Wort ist abgeschnitten oder mitten im Wort getrennt (`test_schmal.py`).
- [ ] Knöpfe, Felder und Zeilen sind mindestens 44 px hoch.
- [ ] In gestapelten Listen trägt jede Zahl ihr Wort.
- [ ] Alles, was am Rechner geht, geht auch hier; nur „Charts“ zeigt den Platzhalter.
- [ ] Jede zugeklappte Kachel hat eine Kernzeile, und Gelbes darin ist auch zugeklappt zu sehen.

**Fragen und Klärungen** (Abschnitt 15)
- [ ] Quelle, Eintrag, Zweifel und Antworten stehen in dieser Reihenfolge da und kommen aus `fragebild.js`.
- [ ] Keine Angabe ist leer: Wo etwas fehlt, steht der Grund.
- [ ] Was in Quelle und Eintrag verschieden ist, ist in beiden markiert und mit „weicht ab“ benannt.
- [ ] Jeder Knopf nennt das Ergebnis mit seinem Wert, und keine zwei heißen gleich.
- [ ] Kein sichtbarer Text enthält eine interne Kennung: kein Wort mit Unterstrich, kein Feld- oder Tabellenname.
- [ ] Jede echte Antwort ist ein Knopf; jede Nebenantwort ist unterstrichen wie „Später entscheiden“.
- [ ] Zweifelhafte Zeilen sind nie vorab angehakt, auch nicht über „Alle auswählen“; daneben steht der Grund.
- [ ] Die hervorgehobene Antwort passt zum Zweifelssatz und zerstört am wenigsten; gibt es keine sichere, ist keine hervorgehoben.
- [ ] Die Zeile in der Liste und die geöffnete Frage sagen dasselbe.
- [ ] Die festen Wörter aus Abschnitt 15 sind eingehalten.
- [ ] Ist die Antwort ein Wert, gibt es daneben eine eigene Eingabe.
- [ ] Auch mit verborgenen Beträgen bleiben Name, Tag und Art zu lesen.
- [ ] Ein Fenster vor einer Antwort hat den Fokus auf „Abbrechen“, Enter im Feld löst nichts aus, und der Knopf nennt die Tat.
- [ ] Keine zwei Zeilen einer Liste lesen sich gleich.

**Technik und Text**
- [ ] Alle Texte stehen in `texte.js`; die Wortliste ist eingehalten.
- [ ] Es gibt kein `innerHTML`, kein `style`-Attribut und keine Anfrage an fremde Server.
- [ ] Die Tests aus Abschnitt 14 laufen; für Neues gibt es einen eigenen.

## 14. Tests, die das stützen

| Was | Test |
|---|---|
| Kontraste, Dunkel an beiden Stellen gleich, kleinste Schrift | `tests/test_farben.py` |
| Erklärung mit Maus, Tastatur, Finger; Esc; Spaltenkopf | `tests/oberflaeche/test_erklaerung_am_wort.py` |
| Wahl des Strichs | `tests/js/strich.test.js`, `tests/oberflaeche/test_doppelstrich.py` |
| Rechnungen gehen auf | `tests/js/rechnung.test.js`, `tests/oberflaeche/test_zahlen_gehen_auf.py` |
| Leiste, Handyleiste, Bänder, „Hinzufügen“ | `tests/oberflaeche/test_rahmen.py` |
| Seitliches Rollen | `tests/oberflaeche/test_breite.py` |
| Kacheln auf jeder Seite: nichts frei auf dem Grund, keine in einer anderen, höchstens zwei je Reihe, Tabellen bis an den Rand | `tests/oberflaeche/test_kacheln.py` |
| Überall gleich: Knöpfe bündig am Rand, Bänder im Wechsel, Beträge ungeteilt, Achsen im Bild, leere Kacheln beim Laden | `tests/oberflaeche/test_kacheln_einheitlich.py` |
| Gleiche Zahlen und Tage in jeder Browsersprache | `tests/oberflaeche/test_browsersprache.py`, `tests/js/sprache.test.js` |
| Abgeschnittene und getrennte Wörter am Handy, auch in breiter Schrift | `tests/oberflaeche/test_schmal.py` |
| Tippflächen und Bedienung am Handy | `tests/oberflaeche/test_handy_bedienung.py`, `tests/oberflaeche/test_handy_links.py` |
| Fokus und Tasten | `tests/oberflaeche/test_tastatur_fokus.py`, `tests/oberflaeche/test_tastatur_und_tempo.py` |
| Verborgene Beträge | `tests/js/verbergen.test.js`, `tests/oberflaeche/test_verbergen.py`, `tests/oberflaeche/test_verbergen_luecken.py` |
| Leere Ansicht auf jeder Seite, nichts gefunden, Zeitraum leer, Fehler sieht nie leer aus | `tests/oberflaeche/test_leere_ansicht.py` |
| Knopf, der sofort sendet: einmal senden, Fokus, Fehler am Knopf | `tests/oberflaeche/test_sendeknopf.py` |
| Laden, keine Verbindung, leere Seite | `tests/oberflaeche/test_leere_seite.py`, `tests/oberflaeche/test_verbindung.py` |
| Eingaben gehen nicht verloren | `tests/oberflaeche/test_eingaben_sicher.py` |
| Hinweis auf eine neue Version, Ausblenden, Schalter des Verwalters | `tests/oberflaeche/test_version_hinweis.py` |
| Suche über alle Belege | `tests/oberflaeche/test_belege_suche.py` |
| Alle Rückfragen nach der Vorlage | `tests/oberflaeche/test_rueckfragen.py`, Liste in `tests/oberflaeche/fenster.py` |
| Alle Eingabefenster nach der Vorlage; jedes Fenster nur mit der Tastatur; Knöpfe am Handy in einer Reihe | `tests/oberflaeche/test_eingabefenster.py`, Liste in `tests/oberflaeche/fenster.py` |
| Ein Klick und „Rückgängig“ statt Rückfrage | `tests/oberflaeche/test_ein_klick.py`, `tests/oberflaeche/test_weglassen_weiter.py` |
| Meldung und „Rückgängig“ | `tests/oberflaeche/test_meldung_dialog.py`, `tests/oberflaeche/test_rueckgaengig_fragen.py` |
| Wörter | `tests/js/woerter.test.js`, `tests/test_woerter_server.py`, `tests/oberflaeche/test_neuling_woerter.py`, `tests/oberflaeche/test_fragen_alltagssprache.py` |
| Von selbst Getanes, alle Arten gleich, mit Grund und Rückweg | `tests/oberflaeche/test_split_von_selbst.py`, `tests/oberflaeche/test_von_selbst.py`, `tests/oberflaeche/test_selbst_gebucht.py` |
| Diagramme | `tests/js/diagramme.test.js` |
| Seite „Charts“: Leiste, Taste, Reiter, Adresse, leere Zustände, Platzhalter am Handy | `tests/oberflaeche/test_charts.py`, `tests/js/charts_adresse.test.js` |
| Charts, Reiter „Depot“ und „Vergleich“, ihre Rechnung und die Verweise dorthin | `tests/oberflaeche/test_charts_depot.py`, `tests/oberflaeche/test_charts_vergleich.py`, `tests/oberflaeche/test_charts_verweise.py`, `tests/js/charts.test.js` |
| Suche unter „Monate“ auf „Konten“ | `tests/oberflaeche/test_umsaetze_gestaltung.py` |
| Wörter an gestapelten Zahlen, Split in der Zeile, „12 von 71“ | `tests/oberflaeche/test_kaufliste_klar.py`, `tests/oberflaeche/test_dividenden_klar.py` |
| Überschrift ungleich Knopf auf jeder Seite, eine Seite für Benachrichtigungen, Importvorschau, gesperrter Schalter | `tests/oberflaeche/test_einstellungen_klar.py` |
| Handyleiste auf jeder Seite, „Beispiel“ bei 320 px, fehlende Auszüge in der Liste, leere Haken im Dunkeln | `tests/oberflaeche/test_seiten_klar.py` |
| Leiste für Suche und Filter | `tests/oberflaeche/test_leiste.py` |
| Hinweis im Inhalt | `tests/oberflaeche/test_hinweise.py` |
| Auswahl mit Erklärsatz, Einstellung, die sofort gilt | `tests/oberflaeche/test_auswahl_schalter.py` |
| Weg zum Beleg, Frage bei verborgenen Beträgen | `tests/oberflaeche/test_belegweg.py` |
| Belege hochladen | `tests/oberflaeche/test_ablage.py` |
| Sammelfenster, Zweifelhaftes nie vorab angehakt | `tests/oberflaeche/test_sammelfenster.py` |
| Keine von Hand gebauten Kopien dieser Bausteine | `tests/oberflaeche/test_bausteine_quelltext.py` |
| Aufbau jeder Frage und jeder Klärung außerhalb der Liste, Antworten mit Wert, keine interne Kennung, Liste und Frage gleich | `tests/oberflaeche/test_fragen_aufbau.py`, `tests/js/fragen.test.js`, `tests/test_fragen_quelle.py` |

**Über alle Seiten:** `tests/oberflaeche/test_richtlinie.py` läuft über die Liste in `tests/oberflaeche/seiten.py`. Fehlt dort eine Seite oder ein Reiter, wird ein Test rot; eine neue Seite prüft er von selbst mit:
„nur lesen“ sperrt Maus, Tastatur und Vorleseprogramm; der Fokus ist nie verdeckt; misslungenes Laden bietet „Noch einmal“; kein `title` als Erklärung; sichtbare Sätze haben höchstens zwölf Wörter; höchstens ein Hauptknopf je Ansicht.
Der Server dieser Tests hat zu den Musterdaten Kontoauszüge und Buchungen von Hand (`konto_einrichten` in `seiten.py`); die leere Seite „Konten“ misst ein eigener Test.
Was erst eine Handlung zeigt, etwa die Vorschau einer Datei, steht dort unter `SCHRITTE`, die Fenster unter `FENSTER`.
`test_handy_links.py` misst auf denselben Seiten die 44 px, `tests/test_farben.py` die Umbrüche und die Textbreite.

**Ausnahmen von der Satzlänge** nennt der Code selbst: `satz(text, art)` aus `ansichten/kurse_tag.js` setzt `data-satz` mit `einwilligung`, `folge`, `fehler`, `frage` oder `warnung`.
Eine Kachel entsteht auf jeder Seite mit `kachel()` oder `abschnitt(id, titel, erklaerung, …)` aus `ui/bausteine.js`; so hängt die Erklärung an der Überschrift, und der Abstand ist überall gleich.

**Noch ohne Test,** also von Hand prüfen: feste Abstände in `app.css` und ob ein Satz überhaupt nötig ist. Wer eine dieser Stellen anfasst, schreibt den Test dazu.

## 15. Fragen und Klärungen

Hier entscheidet der Nutzer, was in seinem Depot stimmt. Jede Frage muss ohne Vorwissen aus sich heraus verständlich sein. Darum haben
alle Arten denselben Aufbau, auch jede künftige. `pruefFall()` in `ansichten/pruefung.js` zeichnet ihn mit den Teilen aus `ansichten/fragebild.js`:

1. **Worum es geht.** Eine kleine Zeile mit Gegenstand und Tag, darunter die Frage. Dieselbe Zeile steht in jeder Liste. Zwei Fragen einer Liste müssen sich daran unterscheiden lassen, ohne sie zu öffnen.
2. **Quelle** (`quelleEl`). Die Überschrift nennt die Quelle: „Auf dem Beleg“, „Auf dem Kontoauszug“, „Im Depotauszug“, „In der Importdatei“, „Bei der Kursquelle“. Darunter steht, was dort steht, wie es dort heißt, und „Beleg ansehen“.
3. **In Lotwise** (`eintragEl`). Die betroffene Buchung, der Bestand oder der Kurs; sonst „Noch nicht eingetragen“.
4. **Der Zweifel** (`zweifelEl`). Ein Satz mit höchstens 12 Wörtern, warum Lotwise fragt. Alles Weitere steht am Wort „Warum?“, höchstens 45 Wörter.
5. **Antworten** (`wegEl`). Je Antwort ein Knopf und höchstens eine kurze Zeile, was sich ändert. Mehr steht unter „Was machen die Antworten?“.

Quelle und Eintrag stehen nebeneinander, sobald beide Platz haben, sonst untereinander. So vergleicht man Zeile für Zeile, und am Laptop ist die erste Antwort ohne Blättern zu sehen. Am Handy steht zuerst, was die Quelle sagt.
Eine Rechnung steht nur dann unter dem Eintrag, wenn sie etwas herleitet, das in Quelle und Eintrag nicht steht.

**Angaben**
- Der Server leitet `quelle` und `eintrag` beim Lesen ab (`lotwise/einlesen/quelle.py`), nie nur beim Anlegen. So hat auch eine längst gespeicherte Frage den vollen Aufbau.
- Lässt sich etwas nicht ermitteln, steht der Grund da: „nicht gelesen“ oder „nicht mehr ermittelbar“. „Steht nicht im Beleg“ heißt es nie, denn Lotwise weiß nur, dass es nichts gelesen hat. Nie bleibt eine Stelle leer.
- Verschiedene Werte tragen in beiden Aufstellungen den Textmarker und die Worte „weicht ab“.

**Antworten**
- Der Knopf nennt das Ergebnis mit dem Wert: „12.09.2023 nehmen“, „Als Steuer behalten“, „Kauf von 10 Stück am 12.03.2026 eintragen“. Ändert der Nutzer ein Feld daneben, ändert sich der Knopf mit.
- „So eintragen“, „Trotzdem so eintragen“, „Übernehmen“ und „Zuordnen“ allein sind keine Antwort. Entscheidet der Nutzer gegen eine Warnung, nennt der Knopf auch dann, was eingetragen wird.
- Ist die Antwort ein Wert (Tag, Betrag, Stück, Kurs, Papier, Depot, Art), steht neben den Vorschlägen eine eigene Eingabe mit dem passenden Feld: „Anderen Tag wählen …“. Der Server prüft sie, der Fehler steht am Feld.
- Der Titel stellt eine Frage, und die Antworten beantworten genau sie: „In welches Depot?“ mit einer Depotwahl, „Je Stück oder in Prozent?“ mit diesen beiden Knöpfen.
- Die empfohlene Antwort steht zuerst und ist der Hauptknopf. Sie passt zum Zweifelssatz und zerstört am wenigsten. Weiß es nur der Nutzer oder ist keine Antwort sicher, gibt es keinen.
- Jede Antwort, die einen Wert setzt oder behält, nennt ihn: „149,90 € laut Beleg nehmen“ und „134,90 € behalten“. Stehen mehrere Buchungen da, sind sie nummeriert, und der Knopf nennt die Nummer.
- Bis zu drei echte Antworten sind Knöpfe. Was die Frage nicht beantwortet („Buchung ansehen“, „Später entscheiden“), steht leise und unterstrichen darunter.
- Fehlt noch eine Wahl oder eine Pflichtangabe, ist der Knopf gesperrt, und daneben steht, was zuerst zu tun ist: „Trag zuerst den Kaufpreis ein.“ Hervorgehoben ist er erst danach.
- Der Wert auf einem Knopf ist immer der Wert, der nach dem Klick gilt: „Ja, meinen Kauf auf 134,90 € vom 10.03.2026 ändern“, „Ja, aber 130,00 € behalten“. `test_der_betrag_auf_einem_knopf_gilt_nach_dem_klick` prüft es über alle Muster.
- Für jede Antwort gelten außerdem die vier Regeln unten.
- Ein Split nennt die Stückzahl davor und danach: „Ja, Split eintragen: aus 10 Stück werden 30“. Es heißt überall „Split“ und „Depotauszug“.
- Darf ein Feld leer bleiben und hat das eine Folge, steht sie dabei: „(freiwillig; leer: Der Gewinn fehlt, bis du ihn nachträgst)“.
- Kommen mehrere Buchungen in Frage, steht jede einzeln unter „In Lotwise“, mit Depot und Beleg oder dem Zeitpunkt der Eingabe. Zuerst fragt Lotwise, ob es eine davon ist, dann folgt „Keine davon: …“. Von mehreren ist nie eine vorgewählt, auch nicht bei Zeilen des Kontoauszugs.
- Zwei Vorschauen nebeneinander stehen in derselben Reihenfolge wie die Tabellen darüber.
- Lässt sich eine Antwort noch ändern, steht am gewählten Knopf „Gewählt:“.
- Sind mehrere Arten gleich gut möglich, wählt man zuerst die Art und sieht nur ihr Formular.
- Löst sich eine Frage von selbst, sagt der Titel, worauf Lotwise wartet, und der Satz „Du musst nichts tun.“ Die Antworten liegen hinter „Trotzdem jetzt entscheiden“, und im Menü zählt sie nicht als offen. Wartet sie auf eine Frage, die eine Antwort braucht, steht statt des Satzes der Weg dorthin.
- „Später entscheiden“ und der Rückweg heißen überall gleich.
- Gibt es zu einem Beleg schon eine Buchung, die abweicht, heißen die Antworten „… laut Beleg nehmen“ und „… behalten“. Eine zweite Buchung daneben bietet Lotwise nicht an, und der Server lehnt sie ab.

**Vier Regeln für jede Antwort.** `test_vier_regeln_gelten_fuer_jede_frage` prüft sie über alle Muster. Passt eine Regel fachlich nicht, steht die Ausnahme mit ihrem Grund hier und im Test.

1. **Geschätzt ist nie empfohlen.** Einen Betrag, Kurs, Tag, eine Stückzahl oder ein Depot, das Lotwise schätzt oder errechnet, bietet es nie als Hauptknopf an und füllt es nie stillschweigend vor. Knopf oder Feld sagen „geschätzt“ oder die Herkunft: „Börsenwert“, „Tag des Depotauszugs“, „Vorgeschlagen, weil …“. „Passt zu den Angaben der Bank“ steht nur, wenn die Bank genau diesen Wert nennt. Ein Tag, den man nachträgt, ist leer und nie mit heute vorbelegt. Dasselbe gilt außerhalb der Fragen: Entscheidet erst eine offene Antwort über einen Wert, steht in der Tabelle „offen“. Fehlt der Kurs, steht am Wert „Kaufpreis, Kurs fehlt“, und der Gewinn ist „–“; eine Summe darüber nennt ihren Anteil „davon zum Kaufpreis“.
2. **Beide Werte sind wählbar.** Nennen Quelle und Lotwise verschiedene Tage, Beträge, Kurse oder Stückzahlen, nimmt eine Antwort den einen und eine den anderen. „Zusätzlich eintragen“ zählt nicht dazu.
3. **Mehrere Zeilen sind alle zu sehen.** Betrifft eine Antwort mehrere Zeilen oder Buchungen, stehen sie da, und der Knopf nennt die Werte: „Beträge der Datei nehmen: 251,50 € und 261,00 €“. Ab vier nennt er Anzahl und Summe. Bei zwei Fassungen eines Kontoauszugs stehen die Zeilen da, in denen sie sich unterscheiden, und der Knopf nennt die Folge: „Beide Zahlungen zählen: −25,00 € und −35,00 €“, nicht zwei Kontostände. Zeilen, die sich in nichts unterscheiden, teilen sich einen Knopf: „Eine der beiden … ist dieselbe“.
4. **Jede Antwort bewirkt etwas anderes.** Der Test führt alle Antworten einer Frage an einer Kopie aus. Hinterlassen zwei denselben Stand, fällt eine weg, oder der Text sagt den Unterschied.

| Ausnahme | Grund |
|---|---|
| Regel 2: Name, Kennnummer, Währung und Text | Sie sagen, worum es geht, und sind kein Wert zum Nehmen. |
| Regel 2: Bestand laut Bank gegen Bestand in Lotwise | Er ist eine Summe. Man trägt den fehlenden Vorgang ein oder nimmt den Unterschied hin. |
| Regel 2: Teil-Storno | Ein Storno trägt seinen eigenen Tag. |
| Regel 2: Buchung in einem anderen Depot | Man ändert sie dort; der Link daneben führt hin. |
| Regel 2: Einzahlung von Hand gegen den Kontoauszug | Auf dem Bankkonto gilt, was der Auszug nennt. Die eigene Buchung bleibt nur, wenn es eine andere Zahlung ist. |
| Regel 2: neue Abrechnung ohne Storno | Bis das Storno kommt, gilt die alte von selbst. |
| Regel 3: mehr als fünf Zeilen einer Importdatei | Fünf stehen an der Frage, dazu wie viele noch folgen. Alle stehen in der Tabelle darunter. |
| Regel 4: dieselbe Antwort zu zwei Zeilen des Kontoauszugs | Der Knopf nennt die Zeile, und nur sie gilt danach als geprüft. |

**Feste Wörter**

| So | Nie |
|---|---|
| „Das lässt sich nicht rückgängig machen.“, nur wenn wirklich etwas verloren geht; sonst steht dort der Weg zurück | „Rückgängig gibt es nicht“, „Rückgängig geht das nicht“ |
| „Werte selbst eintragen …“ | „Werte korrigieren“, „Werte berichtigen“, „Werte ergänzen“ |
| „Diesen Beleg eintragen?“, „eintragen“ | „buchen“ an einem Knopf oder in einer Frage |
| „… ändern“ an einer vorhandenen Buchung | „Buchung korrigieren“ |
| „Erledigte Fragen“ | „beantwortete Fragen“ |
| „Tag des Depotauszugs“ | „Stichtag“ |
| „nicht gelesen“ | „steht nicht im Beleg“ |
| „(freiwillig)“ an jedem Feld, das leer bleiben darf | ein Stern an Pflichtfeldern |

**Lange Hinweise.** Was der Server schreibt, kann mehrere Sätze haben. `kurzEl(text)` zeigt den ersten, höchstens 12 Wörter, und legt den Rest an das Wort „Mehr dazu“. Neue Texte haben von vornherein einen kurzen ersten Satz.

**Listen.** `zusaetze()` aus `fragen.js` beschriftet alle Zeilen einer Liste zusammen. Gleiche Zeilen bekommen nacheinander Art, Stück, Betrag und Datei dazu, zuletzt die Belegnummer. Die interne Nummer einer Frage steht nirgends. Eine Sammelaufgabe gibt es ab zwei Fällen; ein einzelner steht als Frage selbst in der Liste.

**Fenster vor einer Antwort.** Auch hier gilt die Vorlage `rueckfrage()`; `vorher()` in `pruefung.js` schließt sie, bevor die nächste Frage den Fokus bekommt. Der Titel und der Knopf heißen wie die Antwort an der Frage, nie „Trotzdem“ oder „OK“. Ein Haken „Ich habe es geprüft“ steht nur, wo der Server Bedenken hat oder die Rechnung nicht aufgeht; fehlt er, sagt es ein Satz daran.

### Klärungen außerhalb der Fragenliste

Entscheidet der Nutzer anderswo etwas über Buchungen, gilt derselbe Aufbau. `klaerung({ wozu, titel, quelle, eintrag, satz, mehr, antworten })` aus `fragebild.js` zeichnet ihn. `quelle` und `eintrag` haben die Form des Servers, `gegenueber(a, b)` markiert, was verschieden ist.

| Wo | Quelle | In Lotwise | Antworten |
|---|---|---|---|
| Vergleich mit der Bank | Depotauszug | Bestand | die der Frage; `pruefFall()` zeichnet sie unter der Tabelle |
| Eintragen von Hand, „steht schon da“ | was du gerade eingibst | die ähnliche Buchung | „Kauf von 12 Stück am … eintragen“, „Nichts eintragen, zurück zur Eingabe“; passen Tag, Stück und Betrag bis auf Cent, ist das zweite empfohlen |
| Einzahlung oder Auszahlung von Hand, „steht schon da“ | was du gerade eingibst | ähnliche Zahlungen, mit „Kontoauszug“ oder „von Hand“ | „Einzahlung über … eintragen“, „Nichts eintragen, zurück zur Eingabe“ |
| Vorschau einer Importdatei, Frage zur Datei | das Beispiel aus der Datei | noch nicht eingetragen | „75.250 als 75,25 lesen“ |
| Vorschau einer Importdatei, Zeile vielleicht schon gebucht | die Zeile | die ähnliche Buchung | „Zeile 3 nicht verwenden“, „Kauf von … eintragen“; der Haken in der Tabelle ist dieselbe Wahl |


### Eine neue Frageart

Am Aufbau ist nichts zu bauen. Die Art nennt ihre Daten und ihre Texte:

| Was | Wo | Inhalt |
|---|---|---|
| `quelle` | `quelle.py`, `_quelle` | `{art, dokumente: [{id, dateiname}], angaben: [...]}`. Hat die Frage ein `dokument_id`, entsteht das von selbst; sonst ein eigener Zweig. |
| `eintrag` | `quelle.py`, `_eintrag` | `{eintraege: [{art, buchung_id?, angaben}], weitere}`. Stehen die Nummern in `buchung_id` oder `daten.buchungen`, entsteht das von selbst. |
| Angabe | `_a(feld, typ, wert, grund)` | `typ`: `text`, `tag`, `stueck`, `betrag`, `kurs`, `art`, `anzahl`. Ohne Wert steht der Grund da. Der Name zum `feld` steht in `T.fragen.angabe`. |
| Markierung | `_markieren` | welche Felder von Quelle und Eintrag zusammengehören; für Stück, Betrag und Tag schon da |
| Antworten | `pruefliste.antworten_zu` | die festen Antworten der Art; `antworten.py` führt sie aus |
| `eigene` | `pruefliste.eigene_zu` | `{antwort, feld, typ}` für jeden Wert, den der Nutzer selbst nennt; `typ` ist `tag` oder `betrag`. Der Server prüft und meldet Fehler mit 422 am `feld`. |
| Texte | `T.fragen.art['art/unterart']` | `titel`, `satz` (12 Wörter), `mehr` (45 Wörter), `knopf` und `hilfe` je Antwort. `knopf` darf eine Funktion der Werte sein und nennt dann das Ergebnis. |
| Rang | `RANG` in `fragen.js` | `[[erste mögliche ist der Hauptknopf], [höchstens drei weitere], [leise zuerst]]`, der Rest steht leise darunter |
| eigene Eingabe | `EIGENE` in `fragen.js` | die Antwort, mit der man den Wert selbst eingibt, oder `null` |
| Muster | `FAELLE` in `tests/fragen_muster.py` | ein erfundener Fall; damit prüfen ihn alle Tests zum Aufbau |

Fehlt etwas davon, wird ein Test rot.

Passen mehrere Zeilen eines Kontoauszugs zu einer Einzahlung von Hand, hat jede ihren eigenen Knopf mit Betrag und Tag; keine ist dann vorgeschlagen, und keine Angabe ist als abweichend markiert.
Bei einem zweimal gebuchten Beleg stehen beide Buchungen in der Reihenfolge da, in der sie entstanden, mit dem Tag, an dem sie erfasst wurden.

### Der KI-Zugang

`frage` reicht dieselben Angaben durch, damit ein KI-Programm sieht, was der Mensch sieht:

- **Zeigen:** Die Form `FRAGE` in `ki/formen.py` nennt jedes erlaubte Feld von `quelle`, `eintrag` und `eigene`. Was dort fehlt, geht nicht hinaus; ein neues Feld gehört dort hinein.
- **Sorten:** `formen.frage()` legt den Wert einer Angabe unter den Namen seiner Sorte: `betrag` bei Beträgen und Stückzahlen (ohne sichtbare Beträge leer), `name` beim Namen eines Papiers, `vorgang` beim Text aus einem Beleg, sonst `text` oder `wert`.
- **Antworten:** `frage_beantworten` nimmt `antworten` und die Antworten aus `eigene`. Eine neue Antwort braucht ihr Feld in `Werte` und eine Zeile in der Anleitung „pruefliste“.
- **Ablehnung:** 409 `schon_gebucht` heißt: Zu diesem Beleg gibt es schon eine Buchung. Die Hilfe dazu nennt `buchung_korrigieren` statt `trotzdem`.
- `als_api` maskiert Depot- und Kontonummern schon. Text und Namen privater Zahlungen stehen nie in `quelle` und `eintrag`.

## Anhang: Entschiedene Widersprüche

Wo es zwei gute Lösungen gab, gilt diese. Der Grund steht dabei, damit die Frage nicht jedes Mal neu aufkommt.

| Frage | Entscheidung | Grund |
|---|---|---|
| „Buchung“ oder „Eintrag“ | „Buchung“, am Wort in einem Satz erklärt | So nennt es auch die Bank. Das Tuwort „eintragen“ bleibt, wo es natürlich klingt. |
| Was der Reiter „MCP“ immer zeigt | drei Dinge: Anbieter, Warnung ohne https, was das Recht erlaubt | Das muss man vor dem Klick wissen. Alles andere erklärt sich am Wort. |
| „Vor Steuern“ merken | nein | Nach dem Öffnen zeigen alle Seiten wieder dieselbe Rechenweise. |
| Satz am einfachen Strich | nur beim Darüberfahren | Es gibt nichts zu tun, und die Fläche soll ruhig bleiben. |
| Wortlaut am gestrichelten Strich | die Lage, ohne „gestrichelt:“ | Der Satz soll helfen und nicht das Zeichen beschreiben. |
| Ort von „Benachrichtigen, wenn …“ | leise, zuletzt im Seitenkopf; am Handy unter den Zahlen | Dort sucht man es auf jeder Seite. Am Handy kommen zuerst die Zahlen, sonst stünde der Knopf vor dem Wert. |
| Kaufpreis, Erhalten und gezahlt farbig | nein, Tinte | Beides ist weder Gewinn noch Verlust. |
| Steuern und Gebühren farbig | rot nur als Teil des Gewinns auf der Übersicht | Dort mindern sie den Gewinn; zwischen „Vor Steuern“ und „Ausgezahlt“ sind sie nur ein Abzug. |
| „…“ am Knopf | nur vor Rückfrage oder Wahl | So hält es die Mehrheit der Knöpfe, und „eintragen“ kündigt sein Fenster schon an. |
| Klick neben das Fenster | schließt nicht | So ist es heute, und Getipptes bleibt sicher. |
| Rückfrage vor Rücknehmbarem | nein, ein Klick und „Rückgängig“ | Wer immer gefragt wird, liest die wichtigen Fragen nicht mehr. |
| Fokus in Rückfragen | auf „Abbrechen“ | Ein versehentliches Enter löscht dann nichts. |
| Reiter am Handy | seitlich verschieben | So ist es gebaut und getestet; umbrechen kostet eine Zeile auf jeder Seite. |
| Grenzen der Umbrüche | 760 und 1180 px | An ihnen hängt schon heute fast alles. |
| Menü in Zeilen | „Mehr“ als Wort, bei Nutzern „Verwalten“ | Ein Wort versteht jeder, drei Punkte nicht. Bei Nutzern sagt es, worum es geht. |
| Überschrift und Knopf mit demselben Wort | nie; die Überschrift nennt den Bereich | „Anmeldung“ über „Passwort ändern“ hilft, „Abmelden“ über „Abmelden“ nicht. |
| Eintrag des eigenen Kontos | Personen-Symbol und Name des Nutzers, vorgelesen „Mein Konto, angemeldet als …“ | Man sieht, wer angemeldet ist; Seite und Menüpunkt heißen weiter „Mein Konto“. |
| Hell und dunkel in der Leiste | Sonne und Mond ohne Wort, das geltende umrandet | Beide Zeichen kennt jeder; die einzige Schnellwahl, die ohne Wort auskommt. |
| Haken und Auswahlpunkte | Fläche `--blatt` mit Rand, wie Textfelder | Im Dunkeln füllte der Browser leere Haken graubraun; sie sahen gewählt aus. |
| Längere Listen | Knopf mit Zahl | Die Zahl sagt, ob sich das Aufklappen lohnt. |
| `h1` am Handy | 28 px | So steht es in `app.css`, und lange Papiernamen passen. |
| Rendite unter einem Jahr | „unter 1 Jahr“ | Das sagt, warum keine Zahl dasteht. |
| Anzeige beim Laden | sofort | Der Seitenaufbau springt dann nicht. |
| Länge von Texten | 12 Wörter sichtbar, 45 in der Blase | Diese Grenzen lassen sich zählen. |
| Unterschied zum Index farbig | ja, mit Vorzeichen | Vorn oder hinten zu liegen ist Gewinn oder Verlust gegenüber dem Index. |
| Kacheln oder Bänder | Kacheln auf allen Seiten, Bänder darin | Der Besitzer hat es am 28.12.2026 so entschieden. Eine App, ein Aussehen. |
| Tabelle in der Kachel eingerückt | nein, bis an den Rand | Sonst fehlen am Rechner rund 50 px und am Handy 32 px. |
| Überschrift einer zugeklappten Kachel | klappt auf und erklärt nichts | Zwei Wirkungen an einem Wort versteht niemand. |
| Investiertes Kapital zweimal auf der Übersicht | ja, als Kennzahl und in der Rechnung | Die Kennzahl sagt, wie viel es ist, die Rechnung, was daraus wurde. |

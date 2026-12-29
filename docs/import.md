# Import von Dateien

Unter **Einstellungen → Daten** nimmt Lotwise diese Dateien an (eine Route, `POST /api/import`, Format wird erkannt):

| Format | Datei | Was entsteht |
|---|---|---|
| `lotwise` | Lotwise-CSV (eigenes Format, unten) | Buchungen als Stapel |
| `pp-depot`, `pp-konto` | CSV von Portfolio Performance: eigene Exporte von Lotwise und echte Exporte aus PP | Buchungen als Stapel |
| `wealthfolio` | CSV von Wealthfolio: eigener Export von Lotwise und echter Export aus Wealthfolio | Buchungen als Stapel |
| `gesamt` | Gesamtexport `gesamt.zip` (`GET /api/export/gesamt.zip`) | vollständige Wiederherstellung, nur in eine leere App |
| `belege` | ZIP der Belege (`belege.zip`, bei vielen Belegen mehrere Teile, oder jedes ZIP mit PDFs) | jede Datei läuft durch den normalen Belegweg |

## Ablauf

Grundregel: Eine Datei wird nie geraten. Was nicht eindeutig ist, wird eine Frage oder `nicht_lesbar` mit Grund; jede Datenzeile hat
genau ein Ergebnis.

1. **Vorschau** (`?vorschau=1`, speichert nichts). Je Zeile ein Ergebnis:
   - `neu` – wird übernommen, wenn ausgewählt (Vorgabe),
   - `schon_gebucht` – genau derselbe Vorgang ist gebucht: gleiches Depot, Papier, Tag, Art, Stück und Betrag auf den Cent (bei
     PP und Wealthfolio zählt auch die Art, die das Format nicht unterscheiden kann, z. B. Bezug als Einlieferung). Jede vorhandene
     Buchung passt höchstens zu einer Zeile, in der Reihenfolge der Datei. Lässt sich mit ausdrücklichem Haken trotzdem übernehmen,
   - `doppelt_verdacht` – alles Ähnliche: gleiches Papier mit gleicher Stückzahl oder ähnlichem Betrag (5 % oder 25 €) bis 5 Tage
     (Split, Umtausch, Abspaltung, Bezug, Knock-out 10 Tage) entfernt, auch in einem anderen Depot oder bei einer stornierten
     Buchung; gleicher Betrag bei anderem Papier oder bis 40 Tage; eine **gleiche Zeile derselben Datei** (nie still zusammengelegt).
     Wählbar,
   - `papier_unbekannt` – das Papier gibt es noch nicht; Vorschlag aus den Stammdaten (ohne Netz: Name aus der Datei), bei zwei
     neuen Papieren in einer Zeile (Abspaltung) beide in `vorschlaege`; alle werden mit der Übernahme gesammelt bestätigt,
   - `nicht_lesbar` – mit Grund und Spalte, z. B. „Spalte Stück: „zehn“ ist keine Zahl“,
   - `uebersprungen` – lesbar, aber bewusst nicht übernommen (Kontoseite eines Kaufs, Zinsen ohne Papier, Status VOID/DRAFT,
     Zeile mit `#` vorn, Beispielzeile der Vorlage), mit Grund. Nicht wählbar.
   Dazu `ueberverkauf` (wenn alle neuen Zeilen übernommen würden), `verloren` (was das Format nicht kennt) und `fragen`.
2. **Fragen** statt Raten: `1.080` (Tausenderpunkt oder Dezimaltrenner?) und `03/04/2026` (Tag oder Monat zuerst?) fragt
   Lotwise, solange kein eindeutiger Wert derselben Datei es entscheidet (`1.080,50` heißt: Komma ist Dezimaltrenner). Weitere
   Fragen: Einheit bei Anleihen (Papierart Anleihe oder Kurs um 100 bei mindestens 1.000 Stück), Währung des Kurses (Devisenkurs
   ohne Währung, Papier in Fremdwährung ohne Währungsangabe), Betrag gegen Stück × Kurs (Abweichung über 0,1 %, mindestens 5 Cent,
   in Fremdwährung 1 %; die Antwort „Betrag gilt“ wirkt nur bis 1 %, größere Abweichungen sind je Zeile nicht lesbar; oder Kurs in
   Fremdwährung ohne Devisenkurs) und bei PP-Zeilen vor einem Umtausch das Papier (unten). Die
   Antworten kommen als `optionen`: `{"dezimal": "komma"|"punkt", "datum": "tag_monat"|"monat_tag", "einheit": "prozent"|"stueck",
   "waehrung": "papier"|"eur", "betrag_kurs": "betrag", "umtausch": "damalig"|"datei"}`.
3. **Übernehmen** (`POST /api/import` mit `auswahl`, `papiere`, `datenstand` der Vorschau). Hat sich seit der Vorschau etwas
   geändert, antwortet Lotwise 409 `veraltet`. Eine leere Auswahl ist 422. Alles oder nichts; Überverkauf wird am Ende geprüft
   (409 mit Zeilennummer). Dieselbe Datei später noch einmal: weitere gewählte Zeilen kommen in denselben Stapel (Rest nachholen);
   schon übernommene Zeilen merkt sich der Stapel: sie sind `schon_gebucht` („aus dieser Datei schon übernommen“) und dort nicht
   wählbar, auch wenn die Fragen diesmal anders beantwortet sind;
   dieselbe Anfrage zweimal (auch gleichzeitig) ergibt denselben Stapel und ändert nichts.
4. **Zurücknehmen** (`DELETE /api/import/stapel/{id}`) stellt den Stand vor dem Stapel her: seine Buchungen mit Korrekturen und
   Fragen sowie die von ihm angelegten und sonst unbenutzten Papiere (mit automatisch geholten Kursen) und Depots werden
   entfernt, der Stapel bleibt als „zurückgenommen“ stehen. Was die App von selbst getan hat, verschwindet mit:
   Bestätigungen durch einen Bankbericht oder eine Zahlung auf dem Konto (sie ist danach wieder offen) und die Verbindung eines
   Bezugsrechts mit seinem Bezug. Hindernisse (409 `stapel_hindernisse`): Beleg zugeordnet, Zahlung von dir zugeordnet, von Hand
   korrigiert, in einer anderen Buchung aufgegangen, eine andere Buchung verweist darauf (Storno, gehört zu, ersetzt durch), oder
   der Stapel enthält einen Split oder Umtausch und das Papier hat danach Buchungen außerhalb des Stapels (`nach_split`);
   ein Überverkauf danach ist 409 `ueberverkauf`. Danach lässt sich dieselbe Datei wieder importieren.

   Einzahlungen und Auszahlungen des Stapels werden dabei außer Kraft gesetzt, nicht gelöscht: Sie zählen nicht mehr und bleiben mit
   ihrem Bankkonto und Verlauf unter „Konten und Regeln“ stehen; einzeln lassen sie sich dort wieder mitzählen.

**Einzahlungen und Auszahlungen** auf ein Bankkonto übernimmt Lotwise aus allen drei Formaten: `einzahlung`/`auszahlung` der
Lotwise-CSV, Einlage/Entnahme (Deposit/Withdrawal) aus den Kontoumsätzen von Portfolio Performance, `DEPOSIT`/`WITHDRAWAL` aus
Wealthfolio, jeweils in der Währung des Kontos. Das Bankkonto findet Lotwise über Name (oder die gekürzte Nummer „…03“) und Währung;
ein unbekanntes legt es an (höchstens 50 je Datei, insgesamt höchstens 200 ohne Nummer), und ohne Namen gilt das einzige Konto dieser Währung. Echte Exporte aus Portfolio Performance nennen kein Konto:
Exportiere bei mehreren Konten jedes für sich und trage sie über die Lotwise-CSV mit der Spalte Konto ein. Steht dieselbe Zahlung (Konto, Tag,
Betrag) schon da, von Hand oder auf einem Kontoauszug, ist die Zeile `schon_gebucht`; bis fünf Tage daneben, bei ähnlichem Betrag oder
wenn ein Kontoauszug den Tag abdeckt und sie nicht nennt, ist sie `doppelt_verdacht`.

**Umtausch (PP):** PP schreibt an Käufe vor einem Umtausch das heutige Papier und die heutige Stückzahl. Findet sich beim damaligen
Papier am Tag genau diese Buchung (Stück zurückgerechnet, gleicher Betrag), ist die Zeile `schon_gebucht`. Sonst fragt die Vorschau
(`umtausch`), ob auf das damalige Papier oder auf das Papier der Datei gebucht wird; bei mehreren damaligen Papieren geht nur das
Papier der Datei. Nach dem Umtausch gilt ohne Frage das Papier der Datei.

Importierte Buchungen tragen `quelle = datei` und verhalten sich wie Buchungen von Hand: Kommt später der Bankbeleg, wird er der
Buchung zugeordnet. Zeichensatz UTF-8 (mit oder ohne BOM) oder Windows-1252, Trenner `;`, `,` oder Tab werden erkannt; Kommentare
mit `#` vor der Kopfzeile, leere Zeilen und eine `sep=`-Zeile werden übergangen. Eine Zeile mit mehr gefüllten Zellen als die
Kopfzeile ist nicht lesbar (meist ist das Komma zugleich Trenner und Dezimalzeichen); ein nicht geschlossenes Anführungszeichen
lehnt die ganze Datei mit Zeilennummer ab. Zahlen nur mit Ziffern 0–9, Leerzeichen nur als Tausendertrenner (`1 080,50`, nicht
`12 34`). Zeilennummern sind die Zeilen der Datei (wie in Excel).

## Lotwise-CSV

Eine Zeile je Vorgang, für alle Buchungsarten. Vorlage: `GET /api/import/vorlage.csv?sprache=de|en` (erfundene Beispielzeilen
je Art; Zeilen mit der Kennung `[lotwise beispiel]` in der Notiz werden nie importiert). Export im selben Format: `GET /api/export/lotwise.csv?sprache=de|en`.

**Pflicht:** Datum, Art, ISIN oder WKN (außer Gebühr/Steuer ohne Papier), Stück (Zu- und Abgänge), Betrag oder Kurs.
Einzahlung und Auszahlung brauchen nur Datum, Art und Betrag; dazu Konto, Währung und Notiz.

| Deutsch | Englisch | Inhalt |
|---|---|---|
| Datum | date | JJJJ-MM-TT oder TT.MM.JJJJ (TT/MM/JJJJ wird gefragt, wenn mehrdeutig) |
| Uhrzeit | time | HH:MM oder HH:MM:SS |
| Art | type | `kauf`, `verkauf`, `einlieferung`, `wahldividende`, `bezug`, `abspaltung`, `rueckgabe`, `rueckzahlung`, `knockout`, `auslieferung`, `dividende`, `ausschuettung`, `kupon`, `kapitalrueckzahlung`, `bezugsrecht`, `sachdividende`, `vorabpauschale`, `thesaurierung`, `split`, `kennungswechsel`, `gebuehr`, `steuer`; auch die Beschriftungen der App (Kauf, Eingang, …) und englisch (buy, sell, delivery_in, …, fee, tax) |
| ISIN, WKN | isin, wkn | eine von beiden; eine WKN muss in Lotwise schon bekannt sein |
| Papiername | name | Name für ein neues Papier |
| Stück | shares | in der Stückelung am Tag; Anleihen mit Einheit Prozent: Nennwert |
| Einheit | unit | `stueck` (Vorgabe) oder `prozent` |
| Kurs, Währung, Devisenkurs | price, currency, fx_rate | Kurs je Stück; Devisenkurs = Fremdwährung je Euro |
| Betrag | amount | Netto in Euro: Kauf alles Gezahlte mit Gebühren, Verkauf die Gutschrift, Erträge positiv, Belastungen negativ. Fehlt er: Stück × Kurs (÷ Devisenkurs) ± Gebühren, Steuern, Stückzinsen |
| Brutto, Gebühren, Steuern, Stückzinsen | gross, fees, taxes, accrued_interest | wie in der Eingabemaske; Netto, Brutto und Gebühren müssen zusammenpassen (5 Cent); bei Käufen und Verkäufen ohne Vorzeichen (negativ ist nicht lesbar; Ausnahme: eine Steuererstattung beim Verkauf steht mit Minus, wenn Betrag und Brutto dabeistehen), 0 heißt „nicht genannt“ |
| Ex-Tag | ex_date | Erträge; bei `einlieferung` das Kaufdatum bei der früheren Bank (das Datum bleibt der Eingangstag) |
| Unterart | subtype | Gebühr/Steuer ohne Papier: `depotentgelt`, `quellensteuer_erstattung`, …; Bezugsrecht: `kauf`/`verkauf` |
| Verhältnis | ratio | `2 für 1` / `2 for 1` (neue für alte Stücke; nie `2:1`, das liest Excel als Uhrzeit) |
| Gegenpapier | counter_isin | Abspaltung (Mutter), Umtausch (altes Papier), Aktien statt Dividende |
| Einstandsquelle | cost_basis_source | `abrechnung`, `steuer`, `konto`, `rechnerisch`, `nennwert`, `marktwert`, `eigen` |
| Datum von, Datum bis | date_from, date_to | Eingangstag nur eingegrenzt |
| Beleg erwartet | receipt_expected | `ja`/`nein` (Vorgabe ja; nein = „Beleg kommt nicht“) |
| Depot | account | Name des Depots; fehlt er, gilt das einzige Depot (ohne Depot wird „Eigenes Depot“ angelegt) |
| Konto | cash_account | nur bei `einzahlung` (deposit) und `auszahlung` (withdrawal): Name des Bankkontos; ein unbekanntes wird angelegt. Der Betrag steht in der Währung des Kontos (Spalte Währung, Vorgabe EUR) |
| Notiz | note | frei |
| Brutto Fremdwährung, Betrag Fremdwährung, Fremdwährung, Devisenkurs aus | gross_fx, amount_fx, fx_currency, fx_source | Beträge laut Beleg in Fremdwährung |
| Abweichung bestätigt | mismatch_confirmed | `ja`: Netto passt nicht zu Brutto, Gebühren, Steuern (Beleg mit „trotzdem“ gebucht, Vorabpauschale mit Brutto); Brutto und Netto gelten beide |

Excel: Die Vorlage ist UTF-8 mit BOM, deutsch mit `;` und Dezimalkomma, englisch mit `,` und Dezimalpunkt, Datum ISO. Speichert
Excel sie wieder (auch als Windows-1252 oder mit TT.MM.JJJJ bzw. M/T/JJJJ), liest Lotwise sie weiter; Mehrdeutiges wird gefragt.
Zellen, die mit `=`, `+`, `-` oder `@` beginnen und keine Zahl sind, bekommen im Export ein `'` davor (beginnt der Text schon mit
`'` vor einem solchen Zeichen, ein zweites); der Import nimmt genau eins wieder weg. Eine Uhrzeit bei Erträgen, Gebühren und
Maßnahmen wird übergangen (sie haben keine).

**Kennung der eigenen Exporte:** PP- und Wealthfolio-Exporte von Lotwise schreiben in die Notiz eine Kennung wie
`[lotwise folge=fifo art=knockout unterart=… eq=abrechnung stz=150 einheit=prozent offen]` am Ende der Notiz. Nur daraus nimmt
der Rückweg Art, Unterart, Einstandsquelle, Stückzinsen, Einheit und „Kaufpreis fehlt“, und nur in Dateien, die Lotwise selbst
erzeugt hat (PP: Spalte Depot bzw. Konto; Wealthfolio: Spalte isin); aus freiem Notiztext wird nie etwas abgeleitet.
Ebenso liest Lotwise negative Steuern (Erstattungen) bei Verkäufen und Erträgen aus PP und Wealthfolio nur in diesen eigenen Dateien.

## Was beim Rückweg verloren geht

Nachweis: Export des Musterdepots → Import in eine leere App ergibt je Papier denselben Bestand und Einsatz (Einstände plus
gekaufte Bezugsrechte), beim Gesamtexport dasselbe `GET /api/depot` (bis auf den `datenstand`, der immer steigt).

| Format | verloren |
|---|---|
| Lotwise-CSV | Belege und Verlauf (Korrekturen); stornierte Buchungen (Storno und Original fehlen beide); bei gekauften Bezugsrechten die Zuordnung zum Bezug (der Betrag zählt dann als Aufwand des Papiers statt im Einstand des Bezugs) |
| PP Depotumsätze | Ex-Tag, Kurs, Brutto, Uhrzeit 00:00 (gilt als „keine“), Splits (Stück und ISIN kommen in heutiger Stückelung bzw. als heutiges Papier; Lotwise rechnet über die eigenen Splits zurück, eine auf 6 Stellen gerundete Stückzahl bleibt gerundet), Umtausch (siehe oben), Belege und Verlauf. Abspaltung kommt als Einlieferung (Mutter und Steuer fehlen). Bei echten PP-Exporten zusätzlich die Herkunft (Bezug, Aktien statt Dividende → Einlieferung), Art der Abgänge (Knock-out, Rückzahlung → Verkauf), Stückzinsen, Einheit Prozent und Einstandsquelle; Einlieferung mit Wert 0 wird Einstand 0 (nicht „offen“) |
| PP Kontoumsätze | Ex-Tag (bei Erträgen wird damit die Verteilung auf die Käufe nach dem Bestand am Zahltag statt am Ex-Tag gerechnet: Ertrag je Tranche kann abweichen, Summe je Papier gleich; liegt ein Kauf zwischen Ex-Tag und Zahltag, bekommt er nun einen Anteil, und ein Ertrag mit Ex-Tag vor dem ersten Kauf hängt nach dem Rückweg am ersten Kauf statt als Ertrag ohne Bestand), Sachdividende, Zuordnung gekaufter Bezugsrechte, bei Vorabpauschale und Thesaurierung das Brutto (nur die Steuer steht im Format), bei Rückbelastungen (negativer Ertrag) Brutto und Steuer. Bei echten PP-Exporten: Gebühren ohne Papier werden Depotentgelt, Erstattungen ohne Papier „sonstige“ (Hinweis in der Vorschau); Steuern ohne Papier sind nicht lesbar; Zinsen ohne Papier, Einlagen, Entnahmen und die Kontoseite von Käufen und Verkäufen werden übersprungen |
| Wealthfolio | Uhrzeit, Ex-Tag (wie bei PP), Umtausch (Wealthfolio kennt ihn nicht: ohne Zeile), Sachdividende, bei Vorabpauschale, Thesaurierung und Rückbelastungen das Brutto, Belege und Verlauf; Kurs und Brutto werden aus Stück × Preis gesetzt (der Preis enthält Stückzinsen; bei Anleihen steht er je 1 € Nennwert, Lotwise bucht den Kurs in Prozent). Echte Exporte: keine ISIN (Papier über ein ISIN-förmiges `symbol` oder `assetSymbol`, sonst vorher anlegen), Art der Abgänge und Herkunft der Eingänge, Stückzinsen, Einheit Prozent, Einstandsquelle; Bargeld, DRIP und Dividenden in Stücken werden nicht übernommen. Gebucht wird Stück × Preis ± Gebühr und Steuer; weicht `amount` davon ab, steht ein Hinweis an der Zeile; ohne Preis gilt `amount` |
| Gesamtexport | nichts außer den PDF-Dateien (danach das ZIP der Belege einspielen: fehlende Dateien hängt Lotwise über die SHA-256 wieder an) und den Konten |

Fremdwährung: Zeilen in anderer Buchungswährung als Euro (PP, Wealthfolio; außer Einzahlungen und Auszahlungen) rechnet Lotwise nicht selbst um; sie sind nicht lesbar
mit Grund und kommen als Lotwise-CSV mit Betrag in Euro hinein.

## Quellen der fremden Formate (geprüft 16. und 17.12.2026)

- Portfolio Performance: `name.abuchen.portfolio/src/name/abuchen/portfolio/datatransfer/csv/exporter/CSVExporter.java`
  (Spalten, Vorzeichen: Abgänge und Belastungen negativ, Trenner und Zahlen nach der Sprache), Bezeichnungen in
  `messages*.properties` und `model/labels*.properties`.
- Wealthfolio: `crates/core/src/exports/service/accounts.rs` (Spalten aus `ActivityDetails`, `symbol` = interne Kennung),
  `crates/core/src/activities/activities_model.rs`, `activities_constants.rs` (Typen und Unterarten). Splits:
  `docs/activities/activity-types.md` („SPLIT uses amount as a ratio“, Beispiel „2 for 2:1“; DRIP und Dividenden in Stücken werden
  zu Ertrag und Kauf) und `crates/core/src/portfolio/snapshot/positions_model.rs` (`Lot.split_ratio`, `apply_split`: Lots behalten
  die Stückzahl beim Erwerb, der Split wirkt als Faktor). Wealthfolio führt Stück also in der Stückelung am Tag; Lotwise liest sie so
  und schreibt Splits als SPLIT-Zeilen.

## Grenzen und Schutz

- CSV höchstens 10 MiB, 20.000 Datenzeilen, 200 Spalten, 131.072 Zeichen je Zelle, 30 Zeichen je Zahl, Jahr 1900 bis 2199.
- Vorschau: 5.000 Zeilen gegen 5.000 Buchungen in rund 7 s (Suche über einen Index je Papier und Tag); die Übernahme ordnet nicht
  noch einmal ein, solange sich der datenstand seit der Vorschau nicht geändert hat.
- Gesamtexport: ein ZIP mit `lotwise-gesamt.json` (Kopf) und einer JSONL-Datei je Tabelle (erste Zeile die Spalten), zeilenweise
  geschrieben und gelesen. Höchstens 50 MiB gepackt, 1 GiB entpackt, 4 MiB je Zeile, 5 Millionen Zeilen, davon höchstens 2 Millionen
  Kurse. Jede Tabelle des Schemas steht genau einmal im Kopf und als Datei im ZIP. Reine Betriebswerte (zum Beispiel
  `selbstkontrolle`, `wartende_bis`, `kurse_versuche_verkauft`) werden nicht exportiert und beim Einspielen neu gebildet; das Salz der Schlüssel bleibt drin (die Belegschlüssel
  hängen daran) und wird geprüft. Andere Einstellungen nur bekannte mit Form je Schlüssel, `stapel_angelegt` nur mit Verweisen auf
  vorhandene Stapel, Depots und Papiere. Fehler der Nachbewertung sind 422, alles geht zurück. Gemessen: 5.500 Buchungen,
  160 Papiere mit je 2.500 Kurstagen, 4.800 Belege mit Extrakt: Export 5 s, Einspielen 27 s, Speicher zusätzlich 23 MiB.
- Gesamtexport nur in eine leere App (409 `nicht_leer`), als eine Transaktion. Tabellen- und Spaltennamen müssen im Schema
  stehen; jeder Wert wird nach Spalte geprüft (Zahl im Bereich, Datum und Uhrzeit gültig, JSON in der erwarteten Form, keine
  Steuer- oder Ersatzzeichen, Kennung und Dateiname ohne Pfad), Einstellungen nur bekannte mit passender Form, datenstand höchstens
  10^12; alle Regeln des Schemas gelten, Verweise werden am Ende geprüft. Danach rechnet dieselbe Transaktion einmal die Auswertung,
  die Zuordnungen und die offenen Vorgänge; schlägt etwas fehl, geht alles zurück. Pfade der Dokumente setzt Lotwise selbst. Ältere
  Schemastände werden angehoben, neuere abgelehnt.
- Jedes ZIP: Inhaltsverzeichnis höchstens 2 MiB und 2.000 Dateien (geprüft, bevor Lotwise es öffnet), nur Deflate oder ungepackt, nicht
  verschlüsselt, Namen bis 1.000 Zeichen; über 32 MiB hinaus entpackt höchstens das 100-Fache der ZIP-Größe. Ein ZIP im ZIP wird nicht geöffnet.
- ZIP der Belege höchstens 50 MiB (Lotwise teilt den Export selbst in Teile von höchstens 45 MiB; spiele sie nacheinander ein),
  entpackt 160 MiB, 2.000 Dateien, 20 MiB je Datei (gelesen wird nur bis zur Grenze, Größenangaben
  im Archiv zählen nicht); aus dem Archiv zählt nur der Dateiname, nie ein Pfad. Die PDFs werden einzeln aus der hochgeladenen
  Datei gelesen; solange das dauert, kannst du im Konto weiterarbeiten, erst das Übernehmen am Ende sperrt es kurz. Ein ZIP mit vielen
  neuen Belegen braucht trotzdem lange für eine einzige Antwort: Bricht ein Reverse Proxy sie wegen Zeitüberschreitung ab, spiele
  kleinere ZIPs ein. Schon übernommene Belege erkennt Lotwise wieder. Auch Dateien zu Belegen aus einem Gesamtexport prüft Lotwise wie
  jeden Upload; was es nicht annimmt, legt es nicht ab, und das Ergebnis nennt die Zahl der Belege, deren Datei weiter fehlt.
- Kaputte Werte einer Zeile werden `nicht_lesbar`, kaputte Dateien 4xx; ein Zufallstest über alle Formate prüft, dass nie ein
  Fehler 500 entsteht.

## Was Lotwise von selbst tut

Was sich aus deinen Belegen sicher ergibt, fragt Lotwise nicht:

- **Erstes Depot:** Gibt es noch keines, legt Lotwise es zu der Depotnummer mit den meisten Belegen an. Jede weitere Nummer ist eine Frage.
- **Bankkonto:** Nennen alle Abrechnungen mit diesem Konto dasselbe Depot, gehört es dorthin. Nennt später eine ein anderes, wird es wieder zur Frage.
- **Papiere:** Nennt ein Beleg ISIN und Namen, entsteht das Papier und trägt „ungeprüft“, bis du es unter „Papiere“ durchgesehen hast.
  Sieht es nach einem Bezugsrecht oder nach einem Papier aus, das du schon hast, fragt Lotwise.
- **Splits:** Nennt die Kursquelle einen Split und bestätigen ihn die Depotauszüge davor und danach genau, bucht Lotwise ihn.
- **Kontoauszug:** Steuerbelastung, Knock-out und Barausgleich, wenn alles feststeht (Einzelheiten im nächsten Abschnitt).

Alles davon steht unter „Belege → Von selbst getan“, mit dem Grund. „Zurücknehmen“ macht es rückgängig, dann steht die
Frage wieder da. Ein Papier führst du stattdessen mit dem richtigen zusammen; das lässt sich wieder trennen. Was du einmal zurückgenommen hast,
und eine Depot- oder Kontonummer, die du einmal ignoriert hast, entscheidet Lotwise nie wieder von selbst.

Änderst du unter Einstellungen → Depots, wohin eine Nummer gehört, werden ihre Belege neu gebucht. Stornos, Bezugsrechte und zugeordnete Kontozeilen,
die du selbst daran gehängt hast, ziehen mit um. Geht das nicht, nennt die Vorschau das Hindernis.

## Offene Fragen: Vorschläge mit einem Klick

Was die App nicht sicher buchen kann, fragt sie dich. Mit einem Klick (und gesammelt unter „Sichere Vorschläge“) buchst du
nur, was eindeutig ist: Alle Angaben sind da, und der Bestand passt danach **genau** zum nächsten Bestandsbericht der Bank. Rückt er
nur näher, gibt es den einen Klick bloß dann, wenn er nicht über die Bank hinausgeht und die übrigen offenen Vorschläge desselben
Papiers genau den Rest erklären. Steht das Papier in einem späteren Bericht des Depots nicht, hat die Bank davon 0 Stück. Sonst zeigt
der Vorschlag, was nicht passt, und du entscheidest. „Sichere Vorschläge“ prüft jeden Vorschlag unmittelbar vor dem Buchen noch einmal.

Drei Arten von Kontozeilen bucht Lotwise **von selbst**, wenn alles feststeht: Steuerbelastung, Knock-out und
Barausgleich. Dafür muss es genau einen vollständigen Vorschlag ohne Schätzung geben, der zu den sicheren gehört. Das Papier ist eindeutig,
der Bestand reicht, und keine zweite gleiche Zeile steht am selben Tag. Sonst bleibt es bei der Frage. An der Buchung steht „von selbst
gebucht“; der Verweis führt zu ihrer Frage, und dort nimmst du sie zurück. Kommt die Abrechnung später, ersetzt sie die Buchung.
Bei einer Kapitalrückzahlung nennt der Auszug die Art nicht, es gibt also immer mehrere Vorschläge: Lotwise fragt, bis die Abrechnung da ist.

Ist die Abrechnung zu einer Kontozeile schon hochgeladen und nur noch nicht gebucht, fragt Lotwise nicht nach dem Beleg. Die Zeile wartet
auf ihn und zeigt zu der Frage, die ihn aufhält. Das gilt auch für einen Verkauf, dessen Kauf so wartet.

Beträge in fremder Währung rechnet die App zum EZB-Kurs des Tages um; fehlt der Kurs oder die Währung, sagt der Vorschlag das. Nennt
der Kontoauszug die Art einer Gutschrift nicht, wählst du selbst. Tritt beim Einlesen eines Belegs ein Fehler auf, steht nur dieser
Beleg als offene Frage; „Neu lesen“ versucht ihn noch einmal.

Nach einem Update kann Lotwise auch nach **vorhandenen** Buchungen fragen, die vielleicht falsch eingeordnet sind: eine
Belastung, die als Steuer gebucht ist und eher ein Kaufpreis war, eine Gutschrift ohne Art, die als Kapitalrückzahlung gebucht ist, oder
ein Anrecht an einem Papier, dessen Name nur im ersten Wort passt. Geändert ist dabei noch nichts. „Stimmt so“ erledigt die Frage für
immer. Sonst wählst du eine andere Buchung oder ein anderes Papier, oder du nimmst die Buchung zurück und beantwortest die ursprüngliche
Frage neu. Die alte Buchung bleibt im Verlauf. Was du selbst schon bearbeitet hast, fragt Lotwise nicht.

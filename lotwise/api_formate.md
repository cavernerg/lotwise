# API-Formate (verbindlich)

Verbindliche Namen für Routen, Anfragen, Antworten und Fehler; Server und Oberfläche richten sich beide danach. Alle Werte in den Beispielen sind erfunden (Musterdepot `tests/muster/depot.py`).

## 0. Regeln für alle Routen

- JSON in UTF-8. Datum `JJJJ-MM-TT`, Uhrzeit `HH:MM:SS`, Zeitpunkt `JJJJ-MM-TTTHH:MM:SSZ` in UTC (die Oberfläche zeigt Ortszeit). Datum ab 1900 und höchstens ein Jahr in der Zukunft, Uhrzeit 00:00:00 bis 23:59:59. Ein Text mit Nullzeichen oder halbem Zeichen ist 400.
- **`null` heißt „nicht genannt“** und wird angenommen: es gilt die Vorgabe des Feldes (z. B. `gebuehren` 0, `einheit` `stueck`). Ein Feld leeren geht nur über eine Korrektur.
- Zahlen bis 10 Billionen Euro bzw. 1 Milliarde Stück; Text-Zahlen nur mit Punkt (`"1080.50"`), ohne Tausendertrenner, Unterstrich oder Exponent; `Infinity`/`NaN` sind Fehler 422, ganze Zahlen über 64 Bit in jedem Feld ebenso (Abschnitt 18: 400).
- Freie Texte einer Buchung oder eines Papiers sind begrenzt (`notiz` 2.000 Zeichen, `grund` 500, `name`, `bankname` und `basiswert` 200, alle anderen 100, Name eines Depots 80); mehr ist ein Fehler 422 (`regel`). Ein Import kürzt eine längere `notiz` und sagt es im Hinweis der Zeile. Beim Zurückspielen einer Sicherung oder eines Gesamtexports gilt das nicht.
- **Geld in Euro als Zahl** mit höchstens 2 Nachkommastellen, **Stück als Zahl** mit höchstens 6. Mehr Stellen sind ein Fehler 422 (`regel`), nie still gerundet. Der Server rechnet intern in Cent und Millionsteln (`lotwise/zahlen.py`).
- Vorzeichen: Zugänge und Abgänge positiv; Erträge, Gebühren und Steuern aus Anlegersicht (Gutschrift +, Belastung −).
- Papiere heißen nach außen immer `isin` (heutige ISIN). Eingaben dürfen auch eine frühere ISIN, ein Anrecht oder eine WKN aus `papier_kennung` nennen; Antworten nennen die heutige.
- **Eine Form je Route:**
  - Liste: `{"<mehrzahl>": [...], "anzahl": n}`
  - Einzelnes: `{"<einzahl>": {...}, ...Zugehöriges}`
  - Jede schreibende Antwort (POST, PUT, DELETE) enthält `"datenstand": n`. Der Zähler steigt mit jedem Schreibvorgang um 1 (`db.schreibe`).
- **Nur auf dem gelesenen Stand schreiben (freiwillig):** Jede schreibende Route auf Depotdaten nimmt `?datenstand=4719` an; hat sich seitdem etwas geändert, 409 `veraltet`, und nichts geschieht. Ausnahmen: `POST /api/import` nimmt ihn aus der Vorschau im Formular, `POST /api/indizes/standard` gar nicht.
- Dieselben Feldnamen in Anfrage und Antwort. Eine Buchung sieht beim Anlegen, Prüfen, Korrigieren und Lesen gleich aus (Abschnitt 1.1).
- Anmeldung und Kopfzeilen regelt `web/schutz.py`. Ohne Anmeldung gibt es 403 ohne Inhalt.

### Fehlerformat
```json
{"fehler": {"code": "regel", "text": "Buchung unvollständig oder falsch.",
            "felder": {"stueck": "Pflichtfeld", "netto": "mehr als 2 Nachkommastellen"}}}
```
| `code` | HTTP | Bedeutung |
|---|---|---|
| `ungueltig` | 400 | Anfrage kaputt (kein JSON, falscher Typ, kein Objekt; auch halbe Zeichen wie `"\ud800"` an jeder Stelle der Anfrage) |
| `regel` | 422 | Inhalt verletzt eine Regel (Pflichtfeld, Format, Regel der Buchungsart); `felder` je API-Feld, `buchung` für Regeln über mehrere Felder |
| `konflikt` | 409 | Zustand erlaubt es nicht; Unterfall in `grund` (Tabelle unten) |
| `nicht_gefunden` | 404 | ID, ISIN oder Datei unbekannt |
| `daten_neuer` | 503 | Die Datenbank des Kontos stammt aus einer neueren Lotwise-Version (Rückschritt auf ein älteres Image) und bleibt geschlossen; andere Konten laufen weiter. Mit `stoerungen` wie in `GET /api/status` |
| `nicht_geoeffnet` | 503 | Das Depot des Kontos ließ sich beim ersten Öffnen seit dem Start nicht öffnen, z. B. weil der Umbau nach einem Update scheiterte (Grund nur im Log). Der Server versucht es nach 1, 2, 4 … Minuten wieder (höchstens eine Stunde Abstand), nach einem Neustart sofort. Mit `stoerungen` wie in `GET /api/status` |
| `intern` | 500, 503 | Fehler im Server, Datenbank belegt (503). Text ohne Werte, dazu `kennung` zum Nachschlagen im Log |

`konflikt` und seine `grund`-Werte (mit Zusatzfeldern):
| `grund` | Wann | Zusatz |
|---|---|---|
| `veraltet` | Der `datenstand` aus der Prüfung ist überholt (inzwischen wurde etwas gespeichert). Oberfläche prüft neu und zeigt das Ergebnis | – |
| `ueberverkauf` | Anlegen, Korrektur, Rücknahme, Verknüpfen, Lösen erzeugt neuen Überverkauf | `ueberverkauf: [{buchung_id, fehlend}]` |
| `spaetere_korrektur` | Rücknahme oder Lösen, obwohl der Wert danach noch einmal geändert wurde | `korrektur_id` (Hauptzeile der späteren Korrektur, diese zuerst zurücknehmen) |
| `schon_zurueckgenommen`, `schon_ausser_kraft` | doppelt ausgelöst | – |
| `anders_gebucht` | Eine zurückgenommene Buchung soll wieder gelten, ihre Kontozeile, ihr Split (auch ein gleicher zum selben Tag) oder ihr Beleg gehört aber inzwischen zu einer anderen Buchung | `buchung_id` (der Text nennt den nächsten Schritt) |
| `frage_beantwortet` | ebenso, aber die Frage dazu ist inzwischen anders beantwortet oder ignoriert | `frage_id` (diese zuerst wieder öffnen) |
| `neu_entschieden` | Eine Buchung aus einem Beleg soll wieder gelten, den Lotwise seither neu entschieden hat (andere Zuordnung, Beleg statt Kontozeile) | – |
| `ueber_loesen` | Rücknahme einer Verknüpfung: dafür gibt es „Verknüpfung lösen“ | – |
| `kein_kandidat` | Verknüpfen mit einer Buchung, die keine wirksame Handeingabe ohne Beleg ist | – |
| `zu_viele_stuecke` | Teilbelege ergeben mehr Stück als die Handeingabe | – |
| `beleg_schon_gebucht` | Beleg hängt schon an einer Buchung oder ist eine weitere Fassung; ein Bezug ohne Position zählt als Position 1 | – |
| `importbuchung` | Lösen einer Buchung, die aus dem Beleg selbst stammt | – |
| `teil_einer_korrektur` | Rücknahme einer mitgeschriebenen Zeile allein | `korrektur_id` der Hauptzeile |
| `beleg_gilt` | Rücknahme einer Korrektur an einem Belegfeld, solange ein später verknüpfter Beleg gilt | – |
| `geldsatz` | Rücknahme hinterließe einen widersprüchlichen Geldsatz (Hand, Datei) | – |
| `stapel_zurueckgenommen` | Rücknahme einer einzelnen „außer Kraft“-Zeile eines zurückgenommenen Imports | – |
| `dokument_gebucht` | Löschen eines Dokuments mit Buchungsbezug | – |
| `stapel_hindernisse` | Stapel zurücknehmen, obwohl Buchungen daraus verknüpft, korrigiert oder in einer anderen aufgegangen sind oder eine andere Buchung auf sie verweist | `hindernisse: [{buchung_id, hindernis: "verknuepft"\|"korrigiert"\|"ersetzt"\|"verweis"\|"nach_split", auf?}]` (bei `verweis` und `nach_split` ist `buchung_id` die Buchung außerhalb des Stapels, `auf` die des Stapels) |
| `nicht_leer` | Gesamtexport in eine App einspielen, die schon Daten hat | – |

## 1. Gemeinsame Objekte

### 1.1 Buchung (Anfrage und Antwort)
Pflicht- und erlaubte Felder je Art stehen in `GET /api/regeln` (Abschnitt 2). Nicht genannte Felder sind `null`.
```json
{"id": 1, "depot": "eigen", "art": "kauf", "quelle": "import", "aktiv": true, "ersetzt_durch": null, "erstellt": "2026-12-16T09:12:03Z",
 "isin": "ZZ00WELT0001", "datum": "2016-02-10", "zeit": "10:12:00", "ex_tag": null, "kaufdatum": null, "datum_von": null, "datum_bis": null,
 "stueck": 40, "einheit": "stueck", "kurs": 41.2, "kurs_waehrung": "EUR", "devisenkurs": null,
 "brutto": 1648.0, "stueckzinsen": 0.0, "gebuehren": 9.9, "steuern": 0.0, "netto": 1657.9,
 "betrag_fw_brutto": null, "betrag_fw_netto": null, "waehrung_fw": null, "fx_quelle": null,
 "einstand_quelle": "abrechnung", "herkunft": "kauf", "unterart": null, "verh_z": null, "verh_n": null,
 "gegen_isin": null, "gehoert_zu": null, "storno_von": null, "beleg_erwartet": true, "notiz": null,
 "stapel_id": null, "belege": [{"dokument_id": 1, "rolle": "haupt"}], "korrekturen": 0}
```
- `selbst_gebucht`: Nummer der erledigten Frage, wenn Lotwise die Buchung von selbst aus einer Kontozeile gebucht hat (1.5), sonst `null`; in `GET /api/depot` steht das Feld an Abgängen und Erträgen nur, wenn es so ist.
- Nur lesend: `id`, `aktiv`, `ersetzt_durch`, `stapel_id`, `erstellt`, `herkunft`, `belege`, `korrekturen`. `quelle` setzt der Server: Handeingabe über die API immer `hand`, Beleg `import`, Altbestand `altbestand`, Dateiimport `datei` (verhält sich bei Kandidatensuche, Verknüpfen und „ohne Beleg“ wie `hand`).
- `kaufdatum` (nur Einlieferung): Tag des Kaufs bei der früheren Bank, nicht nach `datum`; `datum` bleibt der Eingangstag. In der Datenbank dieselbe Spalte wie `ex_tag`, der bei Einlieferungen deshalb immer `null` ist.
- `netto`: Zugang = Einstand inklusive Gebühren und Kaufsteuern; Abgang = Gutschrift; Ertrag = netto.
- Vorgaben beim Anlegen: `gebuehren`/`steuern` 0; `brutto` fehlt bei Abgang (außer Auslieferung), Ertrag, Gebühr, Steuer → `netto + gebuehren + steuern`; bei Vorabpauschale, Thesaurierung und Steuer immer `brutto` 0, `steuern` = −`netto` − `gebuehren` (kein Ertrag, vor Steuern zählt 0), beim Anlegen, Korrigieren und Verknüpfen, auch wenn `brutto` gleich `netto` genannt ist; ein anderes `brutto` oder andere `steuern` → 422 am Feld; Ausnahme: eine Thesaurierung, die den Rest nach Steuern auszahlt (`brutto` größer als `netto`), rechnet wie eine Ausschüttung; `einstand_quelle` fehlt → `marktwert` ohne `netto`, sonst `eigen` (Hand) bzw. `abrechnung`; `herkunft` = Art; `depot` = das einzige Depot.
- `einheit: "prozent"`: `stueck` ist der Nennwert in Euro, `kurs` in Prozent.
- Währungen sind überall genau drei Großbuchstaben, sonst 422 am Feld. Einzige Ausnahme, wo ein Kurs notiert (Papier, Kurs, `kurs_waehrung`): `GBp` (Pence).
- Fremdwährung: `betrag_fw_*` in Belegwährung `waehrung_fw`; `fx_quelle` `beleg` oder `ezb`. Maßgeblich bleibt `netto` in Euro.
- `beleg_erwartet: false`: „Beleg kommt nicht“; wird nie automatisch verknüpft, keine Hinweise „Beleg fehlt“.
- **Stückzinsen** (`stueckzinsen`, nur Kauf, Verkauf, Rückgabe; Vorgabe 0): beim Kauf gezahlt und Teil des Einstands, beim Verkauf vereinnahmt und Teil des Erlöses vor Steuern (`abgaenge[].brutto` enthält sie, `abgaenge[].stueckzinsen` nennt sie).
- **Geldsatz** (`brutto`, `stueckzinsen`, `gebuehren`, `steuern`, `netto`) muss zusammenpassen: Zugang `netto = brutto + stueckzinsen + gebuehren + steuern` (Einstand = alles Gezahlte), sonst `netto = brutto + stueckzinsen − gebuehren − steuern` (Abspaltung/Wahldividende ausgenommen: dort ist `steuern` die Steuer auf die Sachausschüttung). Handeingabe und Dateiimport mit mehr als 5 Cent Differenz: 422 an `netto`. Aus Belegen: gespeichert, Hinweis `betraege_passen_nicht`. Korrektur oder Beleg ändert eines der Felder → gerechnet wird mit allen GENANNTEN Feldern (auch unveränderten): ist `netto` genannt, folgt `brutto`, sonst folgt `netto`; das Abgeleitete steht als mitgeschriebene Zeile (`zu_korrektur`) im Verlauf. Fehlt nur `netto`, aber `brutto` ist genannt, leitet der Server `netto` ab (genanntes Brutto hat Vorrang vor dem Marktwert).
- **Storno** (`storno_von`): nie auf ein Storno; gleiche Art, gleiches Papier und Depot, gleiche `stueck`; jedes Geldfeld gleich dem Original oder mit umgekehrtem Vorzeichen (Erträge: `brutto: -10.0, steuern: -2.0, netto: -8.0`; Kauf/Verkauf: dieselben positiven Werte). Sonst 422 an `storno_von`. Storno und Original fallen beide aus der Rechnung.
- Regeln der Tabelle, die eine Eingabe verletzen kann, prüft der Server vor dem Schreiben und meldet sie als 422 am Feld (Handeingabe, Prüfung, Korrektur, Dateiimport mit `zeile`): Einstand eines Zugangs nicht negativ und leer nur bei `einstand_quelle: "marktwert"`; Verkauf, Rückgabe, Rückzahlung, Knock-out mit `brutto` ab 0 (zu kleines `netto` ergäbe ein negatives Brutto: Fehler an `netto`); Erlös einer Auslieferung nicht negativ, `brutto` und `netto` nur gemeinsam leer; Erträge, Gebühr, Steuer mit `brutto` und `netto`; `waehrung_fw` (drei Buchstaben) Pflicht bei `betrag_fw_*`; Umtausch nicht in dasselbe Papier; Wahldividende mit `gegen_isin` nur auf dasselbe Papier; `gehoert_zu` nur auf einen Bezug; `datum_von` nicht nach, `datum_bis` nicht vor `datum`; `depot` bekannt; Storno nur auf dieselbe Art, dasselbe Papier und Depot und je Buchung einmal; eine Korrektur leert kein Pflichtfeld.
- Gebühr/Steuer ohne `isin`: `unterart` aus der festen Liste `unterarten_konto` in `GET /api/regeln` (z. B. `depotentgelt`), sonst 422; das gilt auch für Korrekturen.
- Split und Umtausch gelten für das Papier in allen Depots: ein zweiter wirksamer am selben Tag (beim Umtausch: gleiches altes Papier) ist 422 an `datum`; Stornos und stornierte Originale zählen nicht.
- Auslieferung ohne Betrag: Der Server schreibt den Erlös beim Anlegen einmal aus dem Kurs fest (wie den Marktwert-Einstand). Ohne Kurs bleibt er offen (Prüfpunkt `einstand_offen`/`erloes_offen`), bis der Kurslauf ihn festschreibt.

### 1.2 Tranche (in `GET /api/depot`)
Eine Tranche ist ein Zugang mit seinen Abgängen. Tranchen-ID = ID der Zugangsbuchung; besteht ein Übertrag aus mehreren Käufen, haben der zweite und alle weiteren eine eigene ID (Buchung + k · 10⁹). Die Buchung steht immer in `buchung_id`. Erzeugt von `kern.ableitung.ableiten`.
```json
{"id": 19, "depot": "eigen", "isin": "ZZ00POLA0004", "datum": "2016-09-01", "zeit": "16:30:00", "herkunft": "kauf",
 "stueck_orig": 10, "faktor": 4.0, "stueck": 40, "rest": 0,
 "einstand": 553.02, "einstand_offen": false, "gebuehren": 14.9, "steuern": 0.0, "einstand_quelle": "abrechnung",
 "kurs": 60.0, "kurs_waehrung": "USD", "einheit": "stueck", "datum_von": null, "datum_bis": null,
 "quelle": "import", "beleg": "dok/17", "ohne_beleg": false, "korrigiert": [], "notiz": null,
 "abgaenge": [{"buchung_id": 22, "datum": "2024-11-05", "zeit": "15:45:00", "art": "verkauf", "stueck": 40, "stueck_orig": 10,
               "brutto": 1614.68, "netto": 1389.78, "gebuehren": 14.9, "steuern": 210.0, "kurs": 44.0, "kurs_waehrung": "USD",
               "quelle": "import", "beleg": "dok/20", "ohne_beleg": false, "korrigiert": [], "notiz": null}],
 "ertraege": [{"buchung_id": 31, "datum": "2021-06-04", "typ": "dividende", "brutto": 84.0, "netto": 61.85, "gebuehren": 0.0,
               "quelle": "import", "beleg": "dok/25", "ohne_beleg": false, "korrigiert": [], "notiz": null}]}
```
- `kaufdatum`: Tag des Kaufs, bei einer Einlieferung der eingetragene oder aus dem alten Depot übernommene. `eingang` (nur Einlieferung): Tag des Eingangs.
- **Übertrag zwischen eigenen Depots:** Auslieferung und Einlieferung desselben Papiers, gleiche Stückzahl, verschiedene Depots, höchstens 30 Tage auseinander. Weder Verkauf noch Kauf: Je ausgeliefertem Kauf entsteht eine Tranche im neuen Depot mit dessen `einstand` und `kaufdatum` (Reihenfolge der Auslieferung). Sie trägt `uebertrag` (ID der Auslieferung), `seit` (Tag, ab dem das neue Depot rechnet), `uebertrag_wert` und `datum` = Eingangstag. Der Abgang im alten Depot trägt `uebertrag`, `gebucht_am`, `uebertrag_wert` und `kaufgebuehren`; sein `netto` ist der anteilige Einstand, nicht der Wert. Ein von Hand eingetragener Einstand (`einstand_quelle: "eigen"`) oder ein eingetragenes `kaufdatum` gilt; weicht es vom alten Depot ab, entsteht der Prüfpunkt `einstand_offen`/`uebertrag_abweichung`.
- `herkunft`: `ohne_beleg` für Käufe ohne Bezug in Rolle haupt/teil, sonst die gespeicherte Herkunft.
- `einstand_offen: true`: `einstand` ist `null`. Die Tranche zählt mit Stückzahl mal Kurs im Depotwert und mit ihren Erträgen, bleibt aber aus Gewinn, Rendite, „netto eingezahlt“ und dem Vergleich mit dem Index heraus; die Oberfläche nennt das Papier an diesen Zahlen. Nie wird der Einstand mit 0 gerechnet; ohne Kurs hat die Tranche keinen Wert.
- `erloes_offen: true`: eine Auslieferung dieser Tranche hat noch keinen Wert (`abgaenge[].brutto/netto/gebuehren/steuern` sind `null`). Für die Tranche gilt dasselbe wie bei offenem Einstand; was noch im Bestand ist, zählt im Depotwert.
- `rest` unter 0,0001 Stück gilt als geschlossen (Staubgrenze: Die Bank druckt höchstens 4 Nachkommastellen; gemessen in der Stückelung am Abgangstag, je Papier). Je Papier und Depot ist die Summe der `rest` genau der gerundete Bestand, für jede Verbrauchsfolge gleich.
- `stueck`, `rest`, `abgaenge[].stueck` in heutiger Stückelung; `abgaenge[].stueck_orig` = Stück / `faktor`.
- `ertraege[].typ`: Buchungsart; Sachausschüttung aus Abspaltung oder Wahldividende = `sachdividende`; Gebühr oder Steuer mit Papier = `gebuehr` bzw. `steuer`. `gebuehren`: Spesen darin (Steuern = `brutto` − `netto` − `gebuehren`; bei `gebuehr` ist der ganze Betrag außer Steuern Gebühr). `aus` nur bei `sachdividende`: Art der Buchung (`abspaltung`, `wahldividende`, `sachdividende`). Eine `sachdividende` ist kein Geldzufluss, eine `kapitalrueckzahlung` kein Ertrag; die Oberfläche zeigt beide als eigene Posten. Stornierte Paare fehlen ganz.
- `korrigiert`: Felder mit wirksamer eigener Korrektur (`netto`, `datum`, …). Festschreiben des Marktwerts zählt nicht; eine Korrektur an einem Belegfeld fällt erst heraus, wenn die Belegwerte tatsächlich gelten (bei Teilbelegen erst mit dem letzten Teil).
- `fx: "ezb"` an Tranche, Abgang oder Ertrag: Der Beleg nennt keinen Eurobetrag, Lotwise hat mit dem EZB-Kurs umgerechnet (Abrechnung: Handelstag; bis Regelfassung 22 Wertstellung; Ertrag: Zahltag). Fehlt sonst.
- Nur in `GET /api/depot`, an Tranche, Abgang und Ertrag; abgeleitet aus Gespeichertem (`ausgabe.belegt`):
  - `probe`: `"ok"` = jeder Beleg der Buchung trägt eine Rechenprobe, alle gehen auf (auch in jeder späteren Lesung), kein Pflichtfeld fehlt, und die Belege ergeben zusammen in Euro genau das `netto` und die Stück der Buchung. `"bestaetigt"` = geht nicht auf, wurde aber mit `trotzdem` gebucht (`daten.bestaetigte_proben` des erledigten Prüfpunkts). `null` = keine Zusage: kein Beleg, keine gespeicherte Probe oder Werte, die nicht aus dem Beleg stammen.
  - `offene_fragen`: Anzahl offener Prüfpunkte. An Abgang und Ertrag: zu dieser Buchung (selbst, über ihren Beleg oder als möglicher Treffer). An der Tranche: zum Kauf mit allen Abgängen und Erträgen und dazu die Fragen zum Papier als Ganzem, jede einmal. Am Papier (`papiere[isin].offene_fragen`): alle, die das Papier oder eine seiner Buchungen betreffen. `fragen_wartend` daneben: wie viele davon sich von selbst lösen.

### 1.3 Prüfung (Antwort von `POST /api/buchungen?pruefen=1`)
```json
{"gueltig": true, "fehler": {}, "datenstand": 4711, "folge": "fifo",
 "treffer": [{"buchung_id": 812, "art": "kauf", "isin": "ZZ00WELT0001", "datum": "2026-03-03", "stueck": 10, "netto": 1000.5, "mit_beleg": true,
              "abstand_tage": 1, "stufe": "passt", "auto": false, "grund": "gleicher Vorgang"}],
 "vorschau": [{"tranche_id": 640, "kaufdatum": "2025-01-10", "stueck": 6, "einstand_anteil": 612.0, "erloes_anteil": 660.0, "gewinn": 48.0},
              {"tranche_id": 701, "kaufdatum": "2025-06-02", "stueck": 2, "einstand_anteil": 199.2, "erloes_anteil": 220.0, "gewinn": 20.8}],
 "ueberverkauf": null,
 "einstand_vorschlag": null,
 "hinweise": []}
```
- `gueltig: false` → `fehler` je Feld wie im Fehlerformat; dann ist alles andere leer.
- `treffer.stufe`: `passt` (gleicher Vorgang), `betrag` (gleiches Stück, anderer Betrag), `stueck` (Teil eines Vorgangs?), `teil` (Handeingabe sammelt Teilbelege), `abweichend` (gleiche Stückzahl, aber anderes Verhältnis oder Gegenpapier), `andere_art` (gleiches Papier, gleiche Geldrichtung, passender Betrag und Tag, aber andere Ertrags- oder Kontoart, z. B. Hand-Dividende gegen Kupon oder gegen den Sachertrag einer Wahldividende/Abspaltung; nie automatisch), `locker` (anderes Papier oder Datum bis 40 Tage). Treffer blockieren nicht.
- Kandidaten: alle Zugangsarten untereinander, alle Abgangsarten untereinander, Splits/Umtausch nur mit derselben Art; Erträge in Gruppen (Dividende/Ausschüttung/Sachdividende · Kupon · Vorabpauschale/Thesaurierung · Bezugsrecht · Kapitalrückzahlung) mit gleichem Vorzeichen; Gebühr/Steuer gleiche Art und Unterart, Betrag auf den Cent. Fenster ±5 Tage, ±10 bei Split, Umtausch, Abspaltung, Bezug, Knock-out. `auto: true` nur bei `passt`, Handeingabe/Dateiimport mit erwartetem Beleg und gleicher Art (eine Hand-Einlieferung passt auf jeden Zugang). Altbestand ohne Beleg erscheint als Treffer, aber nie `auto`.
- `vorschau` nur bei Abgängen, in der eingestellten Folge (`folge`), Reihenfolge des Verbrauchs. `gewinn` = `erloes_anteil − einstand_anteil` (nach Steuern), `null` bei offenem Einstand.
- `ueberverkauf: {"fehlend": 2}`: Speichern würde mit 409 `ueberverkauf` abgelehnt.
- `einstand_vorschlag: {"wert": 357.65, "quelle": "marktwert", "kurs_vom": "2017-03-15"}` bei Zugängen ohne Einstand, wenn ein Kurs da ist.
- `hinweise`: wie in `GET /api/depot`, nur zu dieser Buchung (z. B. `ohne_ex_tag`).

### 1.4 Korrektur
```json
{"id": 77, "buchung_id": 4, "isin": null, "feld": "netto", "wert_alt": 2480.0, "wert_neu": 2475.5,
 "grund": "eigene Angabe", "nimmt_zurueck": null, "zu_korrektur": null, "zurueckgenommen_durch": null, "erstellt": "2026-12-16T10:01:00Z"}
```
- `feld` in API-Namen (`netto`, `stueck`, `datum`, `aktiv`, `beleg_verknuepft`, `ersetzt_durch`, Stammdatenfelder …). Bei Stammdaten steht `isin` statt `buchung_id`.
- `zu_korrektur`: Diese Zeile wurde mitgeschrieben (abgeleitetes Geldfeld, `einstand_quelle`, `datum_von/bis`). Ein Aufruf ist eine Korrektur: die erste Zeile ist die Hauptzeile, alle weiteren Zeilen desselben Aufrufs (auch weitere genannte Felder) hängen an ihr und gehen nur gemeinsam über die Hauptzeile zurück.
- `aktiv` ist nicht korrigierbar; dafür gibt es außer Kraft setzen (`DELETE /api/buchungen/{id}`) und die Rücknahme dieser Korrektur. Einzelne Buchungen eines zurückgenommenen Imports lassen sich nicht wieder beleben (409 `stapel_zurueckgenommen`).
- Werte in API-Form. Bei `beleg_verknuepft` ist `wert_alt` der Schnappschuss der Handwerte und `wert_neu` `{"dokumente": [5], "rolle": "haupt", "werte": {...}}`, beides in API-Namen.

### 1.5 Prüfpunkt
```json
{"id": 55, "art": "doppelt_verdacht", "unterart": null, "status": "offen", "text": "Beleg passt zu zwei Handeingaben.",
 "dokument_id": 905, "buchung_id": null, "isin": "ZZ00WELT0001", "daten": {"kandidaten": [{"buchung_id": 4, "stufe": "passt"}]},
 "loesung": null, "erstellt": "2026-12-16T10:02:00Z", "erledigt": null, "antworten": ["gleich", "teil", "weiterer", "fassung"]}
```
`antworten`: die erlaubten Antworten dieser Art (Abschnitt 6).

**Worum es geht** (jede Frage, beim Lesen aus Buchung, Dokument und Kontobewegung abgeleitet; auch schon gespeicherte Fragen haben es):
```json
{"quelle": {"art": "kontoauszug", "dokumente": [{"id": 905, "dateiname": "Kontoauszug September 2023.pdf"}],
            "angaben": [{"feld": "name", "typ": "text", "wert": "NORDLICHT ENERGIE AG"}, {"feld": "buchungstag", "typ": "tag", "wert": "2023-09-21"},
                        {"feld": "zahltag", "typ": "tag", "wert": "2023-09-12", "abweichend": true}, {"feld": "wkn", "typ": "text", "wert": null, "grund": "nicht gelesen"}]},
 "eintrag": {"eintraege": [{"art": "buchung", "buchung_id": 12, "angaben": [{"feld": "datum", "typ": "tag", "wert": "2023-09-21", "abweichend": true}]}], "weitere": 0},
 "eigene": [{"antwort": "anderer_tag", "feld": "datum", "typ": "tag"}]}
```
- `quelle.art`: `beleg`, `kontoauszug`, `depotauszug`, `import`, `hand`, `kurse`, `altes_depot`, `unbekannt`. `angaben` ist nie leer. `typ`: `text`, `tag`, `stueck`, `betrag`, `kurs`, `art`, `anzahl`; Beträge und Kurse mit `waehrung`. `bezeichnung` steht nur da, wenn die Quelle die Angabe anders nennt.
- `wert: null` hat immer einen `grund` („nicht gelesen“, „nicht mehr ermittelbar“, „fehlt noch“ …). `abweichend: true`: In Quelle und Eintrag steht Verschiedenes.
- `privat: true` an einer Angabe: Text einer privaten Zahlung vom Kontoauszug. Ihn sieht nur der angemeldete Nutzer; der KI-Zugang bekommt ihn ohne Wert.
- Lassen sich die Angaben einer Frage nicht mehr lesen, steht in Quelle und Eintrag je eine Angabe `name` mit `wert: null` und dem Grund „nicht mehr ermittelbar“; die Frage bleibt beantwortbar.
- `eintrag.eintraege` leer: noch nicht eingetragen. `art`: `buchung` (mit `buchung_id`), `bestand`, `kurs`, `kontobewegung`, `beleg`, `zuordnung`. `belegt: true` (nur bei `doppelt_verdacht`): Die Buchung hat schon ihren Beleg; „gleich“ ändert sie dann nicht. `weitere`: so viele Buchungen betrifft die Frage außerdem. Split-Fragen nennen `stueck_vorher` (Stück in allen Depots am Tag vor dem Split), Fragen ohne neuen Kurs `kurs_herkunft`.
- Zeilen eines Kontoauszugs stehen als einzelne Angaben mit eigener `bezeichnung` („Andere Zeile vom 20.03.2026“) und dem Betrag als `wert`: `andere_zeile` bei `doppelt_verdacht`/`fassung` (was nur diese Fassung hat, in Quelle und Eintrag), `gelesene_zeile` bei `rechenprobe` (was mit „trotzdem“ eingetragen würde). Höchstens zehn; `weitere_zeilen` nennt, wie viele noch fehlen. Mehrere Zeilen einer Frage `kontobuchung` nennen zusätzlich ihren `text`.
- Zu einem Beleg mit einer wirksamen Buchung (`luecke`, `daten.grund` `abweichung`) lehnt der Server `werte_buchen` und `so_buchen` mit 409 `schon_gebucht` ab, auch mit `trotzdem`; erlaubt bleibt `so_buchen` bei `daten.bleibt` und `daten.ausser_kraft`. Die Buchung wird korrigiert oder mit `ignorieren` so gelassen.
- `korrigieren` bei `rechenprobe`/`neu_gelesen` ändert die vorhandene Buchung: `art` und `depot` stehen fest. Unverändert mitgeschickt werden sie übergangen, geändert ist es 422 am Feld.
- `eigene`: Antworten, bei denen der Nutzer den Wert selbst nennt, zusätzlich zu `antworten`. Gesendet werden sie wie jede andere: `{"antwort": "anderer_tag", "werte": {"datum": "2022-05-27"}}`.

**Formularfelder je Prüfpunkt** (alle Arten, auch in der Antwort von `POST /api/pruefliste/{id}`):
```json
{"depot": "eigen" | null,
 "depots": [{"id": "eigen", "name": "Hauptdepot"}, {"id": "zweit", "name": "Zweitdepot"}],
 "depot_hinweis": null | "Welches Depot es ist, steht nicht fest: Hauptdepot oder Zweitdepot.",
 "vorschlaege": [{"titel": "Split 4:1 am 10.05.2026", "antwort": "von_hand",
                  "werte": {"buchung": {"art": "split", "isin": "ZZ00MUST0007", "depot": "eigen", "datum": "2026-05-10", "verh_z": 4, "verh_n": 1}},
                  "fehlt": [], "hinweis": null}]}
```
- `depot`: das Depot der Frage, in dieser Folge: `daten.depot`, das Depot des Belegs (gedruckte Nummer), das Depot des Kontos (Kontoauszug), das Depot des Bestandsberichts oder der Buchung, sonst das einzige nicht ignorierte Depot. Nicht eindeutig: `null`, dazu `depot_hinweis` und in `depots` die in Frage kommenden Depots (sonst nur das eine). Gibt es mehrere Depots und ist eins vorgeschlagen, sagt `depot_hinweis`, warum: „Vorgeschlagen, weil der Beleg die Nummer dieses Depots nennt.“
- Jede Antwort mit `werte.buchung` ohne `depot` bekommt `depot` der Frage. Ist es `null`, antwortet der Server 422 `{"felder": {"depot": "Pflichtfeld: eigen, zweit"}}`; das Formular zeigt deshalb bei `depot: null` eine Auswahl aus `depots`.
- `wartet` (true/false) und `wartet_auf` (Satz): Fragen, die sich von selbst lösen, sobald ein anderer Vorgang gebucht ist (`ueberverkauf`, `anrecht_dividende`, `ankuendigung`, `storno_ohne_original`, `neuabrechnung`, `devisenkurs_fehlt`, `kapitalmassnahme`/`rueckzahlung_wartet`: Kontozeile „fällig“, zu der ein eingelesener Rückzahlungsbeleg wartet; sie bucht nicht selbst und erledigt sich, sobald der Beleg gebucht ist und sie bestätigt; `beleg_fehlt`/`beleg_wartet`: Kontozeile, deren Beleg schon hochgeladen, aber noch nicht gebucht ist. Dort und bei einem `ueberverkauf`, dessen Kauf so wartet, nennt `wartet_beleg` `{"dokument_id", "frage_id", "antwort_noetig"}` diesen Beleg und die offene Frage, die ihn aufhält (`null`, wenn es keine gibt); `antwort_noetig`, wenn diese Frage eine Antwort braucht und sich nicht von selbst löst; außerdem Eingangs- und Bestandsfragen, deren Einstand nur aus einem späteren Bankbericht käme, solange der Kurslauf den Kurs des Tages noch holt: danach haben sie den Ein-Klick-Vorschlag). `von_selbst` (true/false): dasselbe ohne das Warten auf den Kurs, nach dem noch ein Klick nötig ist. Die Oberfläche zeigt die Fragen mit `von_selbst` als eigene Gruppe am Ende und zählt sie nirgends mit; ist `antwort_noetig`, führt die Zeile zu der Frage, die zuerst dran ist; antworten kann der Nutzer trotzdem.
- `selbst`: was Lotwise zu dieser erledigten Frage von selbst getan hat und noch gilt, sonst `null`; Aufbau und Rückweg in Abschnitt 16. Eine Frage, die sich nur erledigt hat, trägt `null`.
- Kontozeilen bucht Lotwise von selbst (`kapitalmassnahme`/`konto`; Steuer, Knock-out, Kapitalrückzahlung und Barausgleich), wenn die Frage in der Gruppe „sicher“ stünde, genau einen vollständigen Ein-Klick-Vorschlag ohne Schätzung hat, das Papier eindeutig ist, der Bestand reicht, keine zweite wortgleiche Zeile am selben Tag steht und kein hochgeladener Beleg dazu wartet. Eine Kapitalrückzahlung hat heute immer mehrere Vorschläge; ihre Frage schließt sich erst, wenn ihr Beleg gebucht ist. Gebucht wird am Ende des Nachlaufs, `loesung` ist `von selbst`. Kommt der Beleg, ersetzt er die Buchung. `wieder_oeffnen` nimmt sie zurück und öffnet die Frage, ebenso jede andere Rücknahme der Buchung; danach bucht Lotwise diese Zeile nicht mehr von selbst.
- `wieder_offen`: `{"am": "2026-12-18T09:00:00Z", "grund": "Der Grund der Frage besteht wieder."}`, wenn eine schon erledigte Frage sich von selbst wieder geöffnet hat (sonst `null`). Beantwortete Fragen öffnen sich nie von selbst.
- Antwort von `POST /api/pruefliste/{id}`: zusätzlich `hinweis` (Satz für den Nutzer), wenn die Frage danach offen bleibt (Teilantwort, Beleg noch nicht fertig) oder eine buchende Antwort nichts gebucht und nichts geändert hat; sonst `null`.
- `einklick` je Vorschlag: nur `true`, wenn `fehlt` leer ist **und** die Buchung zum nächsten Bestandsbericht des Depots passt: danach stimmt der Bestand genau (Toleranz 0,02 Stück), oder er rückt näher an die Bank, geht nicht über sie hinaus und die übrigen offenen Vorschläge desselben Papiers erklären zusammen genau den Rest. „Näher, aber über das Ziel hinaus“ (100 → 119 bei Bank 110) ist nie `true`. Fehlt das Papier in einem späteren Bericht des Depots, zählt der Bestand der Bank als 0; ohne späteren Bericht entscheidet `fehlt` allein. Der `hinweis` nennt, was nicht passt. Bei `false` zeigt die Oberfläche den Vorschlag als Auswahl mit `hinweis`, nicht als Ein-Klick-Knopf. Steuer oder Entgelt zu einer schon gebuchten Kapitalmaßnahme (bis 270 Tage danach) wird als Steuer am Papier vorgeschlagen; hat der Leser in der Zeile neue Stücke zu einem Bezugspreis erkannt (`vorschlag.art` = `bezug` mit Stückzahl), stehen „Steuer“ und „Bezug“ zur Wahl, beide ohne `einklick`; eine Belastung mit der Kennung eines Anrechts, zu dem es eine Dividende gibt, als Wahldividende; ist zu einem Anrecht schon ein Zugang gebucht, keine zweite Wahldividende.
- `wahl: true` (fehlt sonst): Der Vorschlag steht gleichrangig neben anderen, nur der Nutzer kann es wissen; nie `einklick`. Passt der Zugang ohne Beleg zu einem einfachen Verhältnis (1 bis 3 neue auf höchstens 20 alte Stücke, genau aufgehend: 11:10, 21:20, 3:2 …), kommt `split` („Gratisaktien oder Split im Verhältnis …“) vor die Eingänge. Ein Abgang ohne Beleg bringt `verkauf` (bzw. `knockout`, `rueckzahlung`; `netto` fehlt) und daneben `auslieferung` („Auslieferung (Übertrag)“, `datum_geschaetzt`), beide ohne `einklick`.
- Tag einer vorgeschlagenen Wahldividende: das Anschaffungsdatum bzw. der Zahltag aus einem gelesenen Beleg (Erträgnisaufstellung: Ertrag aus Kapitalmaßnahmen am Papier oder Anschaffungsdatum einer Veräußerung derselben Stückzahl; Dividende auf ein Anrecht: Zahltag, sonst Ex-Tag), bis 60 Tage vor der Einbuchung; sonst der Tag der Kontozeile mit dem Hinweis, dass das Anschaffungsdatum früher liegen kann, dann ohne `einklick`; nie der Stichtag eines Bankberichts. Frage `kapitalmassnahme`/`tag_pruefen` (aus der Neuprüfung): eine gebuchte Wahldividende liegt nach dem Anschaffungsdatum laut Beleg (`daten`: `{"datum", "anschaffung", "quelle"}`); Antworten `wie_vorschlag` (Datum per Korrektur auf `anschaffung`) oder `ignorieren` (behalten), beide ohne `einklick`.
- Erkennung bei Kapitalmaßnahmen: Abspaltung mit einem Klick nur, wenn das Papier im Depot zum ersten Mal auftaucht und genau ein gehaltenes Papier im selben Bericht dasselbe „Datum letzte Buchung“ trägt, ohne eigenen Beleg (Kauf, Verkauf, Eingang) an diesem Tag, und nicht alle Zeilen des Berichts dasselbe Datum haben; dann Eingang nie mit einem Klick. Taucht ein Papier zum ersten Mal auf und ist die Mutter nicht eindeutig (bei einer Kapitaltransaktion um den Tag), stehen Eingang (vorn) und Abspaltung als Auswahl ohne Ein-Klick da, mit einem Satz, woran man sie unterscheidet. Mehrbestand eines gehaltenen Papiers ist nie eine Abspaltung. Allgemein: Erklären mehrere Buchungsarten den Bestand gleich gut, bekommt keine `einklick`, außer ein Beleg oder Berichtsmerkmal spricht eindeutig für eine; die Steuerbelastung dazu (auch Monate später, nur WKN der Mutter) hängt an dieser Abspaltung. Bestandsfrage „Split“ nimmt den Tag der Splitfrage der Kursquelle und bucht ihn nur einmal (die Splitfrage erledigt sich danach). Kauf oder Verkauf eines Bezugsrechts: Vorschlag Bezugsrechte (Kauf gehört zum Bezug). Fälligkeit ohne ISIN: nur ein Papier, dessen Bestand die Stückzahl der Zeile ist; eine schon aus dem Beleg gebuchte Rückzahlung derselben Stückzahl wird bestätigt.
- `empfohlen` je Vorschlag (bool): die App empfiehlt diesen unter mehreren Ein-Klick-Antworten (bisher: Kursfrage „Bankkurse nehmen“, wenn die Quelle an allen genannten Stichtagen um denselben Faktor abweicht); sonst überall `false`. `bucht` (nur bei `antwort: "wie_vorschlag"`): die Buchung, die der Server dafür anlegt (zur Anzeige).
- Beträge in Vorschlägen sind immer Euro: Kontozeilen und Belege in fremder Währung rechnet der Server mit dem EZB-Kurs des Tages um (`hinweis` nennt den gedruckten Betrag). Fehlt Kurs oder Währung, steht der Betrag in `fehlt` (`netto`, bei Steuern einer Abspaltung `steuern`), der `hinweis` sagt, was fehlt, und es gibt kein `einklick`; `wie_vorschlag` antwortet dann 409 `kein_kurs` bzw. `keine_waehrung`.
- **Sammelweg** `GET /api/pruefliste/sicher` → `{"fragen": [{"id": 12, "titel": "Split 3:1 am 10.05.2026", "frage": "…", "isin": "ZZ00…", "depot": "eigen", "datum": "2026-05-10", "art": "split", "stueck": null, "betrag": null, "verhaeltnis": "3:1", "antwort": "wie_vorschlag", "dokument_id": 7, "dokumente": [{"id": 7, "dateiname": "…"}], "pruef": "1a2b…"}], "anzahl": 1}`: alle offenen Fragen mit genau EINEM Vorschlag mit `einklick` (Fragen mit mehreren Ein-Klick-Antworten fehlen), in der Reihenfolge, in der sie gebucht werden müssen (Kennungen von Rechten und Spitzen, Splits, Zugänge, Abgänge, Erträge und Steuern, Bezugsrechte; je nach Datum). `POST /api/pruefliste/sicher` mit `{"ids": [...], "pruef": {"12": "1a2b…"}}` (1 bis 200, `pruef` aus dem GET, optional) bucht in dieser Reihenfolge, je Frage eine eigene Antwort; unmittelbar vor jeder Buchung wird der Vorschlag neu gerechnet; gebucht wird nur, wenn er noch Ein-Klick und derselbe ist (`pruef` umfasst auch die Buchung hinter `wie_vorschlag`) und dazwischen nichts anderes geschrieben hat. Ergebnis je Frage: `{"id", "ok": true, "buchungen": [...]}`, `{"id", "ok": true, "schon": true}` (hatte sich erledigt oder war schon beantwortet), `{"id", "ok": false, "geaendert": true, "vorschlaege": [...]}` (Vorschlag ist nicht mehr derselbe oder nicht mehr Ein-Klick: nicht gebucht) oder `{"id", "ok": false, "fehler": {...}}`; dazu `offen: [ids]`, was in rund 4 s nicht mehr dran kam (gefahrlos neu senden).
- `vorschlaege`: fertig vorbelegte Antworten, die zur Frage passen, das beste zuerst; leer, wenn es keinen gibt. `antwort` und `werte` werden so an `POST /api/pruefliste/{id}` geschickt. Ist `fehlt` leer, lässt sich der Vorschlag **unverändert** buchen (ein Klick; der Server prüft das in einem Test über alle Vorschlagsarten). Sonst nennt `fehlt` die Felder von `werte.buchung`, die der Nutzer noch füllen muss (z. B. `netto`, `gegen_isin`); vorbelegte Felder darf er ändern. `hinweis` erklärt die Annahme (z. B. „Einstand = Marktwert am Eingangstag“). `datum_geschaetzt: true` (nur dann vorhanden) heißt: der Tag ist nur der Stichtag des Bankberichts, nicht der wirkliche Tag; dann nie `einklick`. `geschaetzt` (Liste, auch im Sammelweg): was an diesem Vorschlag nur geschätzt oder errechnet ist, `"datum"` und `"netto"`; leer heißt, alles stammt aus einer Quelle. Einen Vorschlag mit Einträgen darin nie als sicher ausgeben.
- Arten der Vorschläge: Kapitaltransaktion laut Kontoauszug (`kapitalmassnahme`/`konto`): eine gültige Buchungsart samt Papier, Depot, Datum und Betrag (`knock_out` → `knockout`, `barausgleich` → Dividende am Stammpapier (eine Spitze bekommt kein eigenes Papier; Banknamen mit „SPITZE“ gelten wie Anrechte: `recht: true`, Stammpapier vorgeschlagen), `entgelt` → `gebuehr` mit Papier, `steuer` → `steuer`; eine Gutschrift, deren Art der Leser nicht erkennt (`kapitalrueckzahlung` oder kein `vorschlag`), ist eine offene Frage: Kapitalrückzahlung, Dividende und, wenn der Bestand reicht, Barabfindung (Verkauf der Stücke) stehen als `andere_art` zur Wahl, keine mit `einklick`, und `wie_vorschlag` antwortet 422; eine Belastung ohne `vorschlag` ebenfalls ohne `einklick`); Belastung am Mutterpapier, wenn im selben Depot um den Tag (±120 Tage) ein neues Papier mit Ursache U2 auftaucht: zuerst Abspaltung (Tochter in `isin`, Mutter in `gegen_isin`, Stück laut Bank, Belastung als `steuern`, Antwort `andere_art`). Dividende auf ein Anrecht bzw. Beleg über ein Anrecht: „Dividende am Stammpapier“ (`so_buchen`, bei unpassender Stückzahl ohne `einklick`) und Wahldividende am Stammpapier (`werte_buchen`, `fehlt: ["stueck"]`). `wie_vorschlag` bucht genau den Vorschlag mit `antwort: "wie_vorschlag"`. Das Papier bestimmt der Server beim Antworten aus ISIN/WKN der Zeile, auch wenn es erst nach der Frage angelegt wurde; die Neuprüfung trägt es an offenen Fragen nach. Bestandsabgleich und Eingang ohne Beleg je Ursache: U1 Split mit Verhältnis; U2 Abspaltung (Mutterpapier in `gegen_isin`, wenn erkennbar) und Sachdividende; U3 Eingang mit Einstand = Marktwert am Eingangstag (ohne `netto`, `einstand_quelle: "marktwert"`) und Eingang mit eigenem Einstand (`fehlt: ["netto"]`), beide ohne `einklick`, solange eine Kapitaltransaktion laut Kontoauszug am Papier um den Stichtag (±60 Tage) offen oder als Steuer bzw. Entgelt ohne Zugang dazu gebucht ist (der Hinweis nennt sie); U5 Verkauf, Knock-out bzw. Rückzahlung (`fehlt: ["netto"]`); U6 Kennungswechsel; `recht` (Recht im Bestand ohne Kapitalmaßnahme, die Bank hat mehr Stücke des Stammpapiers): Wahldividende über die fehlenden Stücke, wenn es seit dem letzten passenden Stichtag eine Spur gibt (gebuchte Steuer- oder Entgeltzeile einer Kapitaltransaktion am Papier ohne Zugang dazu, offene Kapitaltransaktion mit Belastung, jeweils mit passender Stückzahl, sofern die Zeile eine nennt; Dividende auf ein Anrecht), Tag wie unten, Ein-Klick nur mit sicherem Tag und genau einer Spur; ohne Spur keine Vorschläge. Kontozeile ohne Beleg: die Buchung laut Zeile (Art aus der Kategorie, Betrag, Datum); nennt die Zeile die Belegnummer einer vorhandenen Buchung (Betrag weicht ab), stattdessen nur `gehoert_zu` mit dieser Buchung (`werte: {"buchung_id": 4}`), nie eine zweite; steht im Depot eine ähnliche Buchung ohne Kontozeile, `gehoert_zu` und die Buchung laut Zeile, beide ohne `einklick`. Jedes `gehoert_zu` trägt `zu: {"art", "datum", "stueck", "netto", "beleg": true, "weicht_ab": ["netto"]}`: woran man die Buchung erkennt, ob sie einen Beleg hat und worin sie von der Zeile abweicht; die mit dem nächsten Betrag steht zuerst. (auch bei `ohne_depot`: dann ohne `depot` in `werte.buchung` und mit `fehlt: ["depot"]`; die Frage trägt `isin`) Belegfragen (`unbekanntes_layout`, `rechenprobe`): die Werte des Belegs als `werte_buchen`. `so_buchen` auf `anrecht_dividende` bucht die Dividende am Stammpapier auch ohne passenden Bestand (der Nutzer bestätigt es). Kommt bei `so_buchen`/`beleg_stimmt` dieselbe Frage wieder (nichts gebucht), antwortet der Server 409 `nicht_gebucht` mit dem Grund im Text und ändert nichts, statt die Frage stumm wieder zu öffnen.

### 1.6 Hinweis
`{"art": "einstand_offen", "text": "Kaufpreis fehlt: …", "buchung_id": 36}`. Arten aus der Ableitung: `einstand_offen`, `ueberverkauf`, `ertrag_ohne_bestand`, `ohne_ex_tag`, `storno_ohne_original`, `gehoert_zu_fehlt`, `kennungswechsel_kreis`, `sachwert_offen`, `erloes_offen`, `betraege_passen_nicht`, `abgang_ohne_bestand` (Abgang unter der Staubgrenze ohne jeden Bestand), `kennungswechsel_doppelt`.

## 2. `GET /api/regeln`
Regeln je Buchungsart für die allgemeine Maske, aus `kern.regeln.regeln_json()`. Dieselben Regeln prüft der Server. `hilfe` ist ein fertiger Satz für den Nutzer (z. B. Vorabpauschale: „Trag die Steuer mit Minus ein, zum Beispiel −3,60.“) oder leer.
```json
{"arten": {
   "kauf": {"gruppe": "zugang", "beschriftung": "Kauf", "pflicht": ["isin", "datum", "stueck", "netto"],
            "erlaubt": ["zeit", "kurs", "kurs_waehrung", "brutto", "gebuehren", "steuern", "einstand_quelle", "einheit", "datum_von",
                        "datum_bis", "betrag_fw_brutto", "betrag_fw_netto", "waehrung_fw", "fx_quelle", "devisenkurs", "notiz",
                        "beleg_erwartet", "storno_von"],
            "hilfe": "Netto = Kaufpreis inklusive Gebühren und Kaufsteuern."},
   "split": {"gruppe": "massnahme", "beschriftung": "Split oder Zusammenlegung", "pflicht": ["isin", "datum", "verh_z", "verh_n"],
             "erlaubt": ["notiz", "beleg_erwartet", "storno_von"], "hilfe": ""}},
 "felder": {
   "netto": {"typ": "betrag", "beschriftung": "Endbetrag"},
   "einstand_quelle": {"typ": "auswahl", "beschriftung": "Kaufpreis laut", "werte": ["abrechnung", "steuer", "konto", "rechnerisch", "nennwert", "marktwert", "eigen"]}}}
```
(gekürzt; die Antwort enthält alle 22 Arten und alle Felder). Typen: `betrag`, `stueck`, `datum`, `zeit`, `text`, `zahl`, `papier`, `buchung`, `auswahl`, `ja_nein`. Gruppen: `zugang`, `abgang`, `ertrag`, `massnahme`, `konto`. Gebühr und Steuer: ohne `isin` ist `unterart` Pflicht.

## 3. Depot

### `GET /api/depot`
Anfrage: `If-None-Match: "4711"` → 304 ohne Inhalt, wenn unverändert. Antwort gzip, `ETag: "<datenstand>"`, `Cache-Control: no-store`.
```json
{"version": "0.2.0", "datenstand": 4711, "stand": "2026-12-15", "folge": "fifo",
 "tage": ["2016-01-04", "..."],
 "papiere": {"ZZ00WELT0001": {"isin": "ZZ00WELT0001", "wkn": null, "bankname": null, "name": "Weltaktien ETF (Beispiel)", "land": "Welt",
             "region": "Welt", "art": "ETF", "anlageklasse": "Aktienfonds", "branche": null, "waehrung": "EUR", "kursquelle": "yahoo", "hat_marktkurs": true,
             "basiswert": null, "einheit": "stueck", "offene_fragen": 0}},
 "kurse": {"ZZ00WELT0001": [40.1, 40.3, null, "..."]},
 "kursstand": {"ZZ00WELT0001": {"datum": "2026-12-15", "quelle": "yahoo", "veraltet": false}},
 "index": {"Muster-Weltindex": [1000.0, "..."]},
 "splits": {"ZZ00POLA0004": [{"datum": "2022-06-21", "z": 4, "n": 1}]},
 "konto": [{"depot": "eigen", "jahr": "2023", "depotentgelt": -45.0, "quellensteuer_erstattung": 12.34}],
 "ohne_papier": [{"buchung_id": 77, "depot": "eigen", "datum": "2023-01-05", "unterart": "depotentgelt", "betrag": -45.0, "ohne_beleg": false, "probe": "ok"}],
 "tranchen": ["… Abschnitt 1.2 …"],
 "hinweise": ["… Abschnitt 1.6 …"],
 "kontofluss": {"eigen": {"stufen": [["2026-01-05", 1000.0], ["2026-01-20", 800.0]],
                          "guthaben": [["2026-01-05", 1000.0], ["2026-01-20", 800.0], ["2026-01-30", 801.5]], "guthaben_vor": [0.0],
                          "vollstaendig": [[null, "2026-01-31"]],
                          "luecken": [{"konto": "…03", "waehrung": "EUR", "von": "2026-02-01", "bis": null, "grund": "auszug"}],
                          "vorschlaege": [["2026-01-05", 1]]}}}
```
- `kurse`: EUR je Stück heutiger Stückelung, je Eintrag in `tage`; `null` = noch kein Kurs. Prozent-Anleihen: EUR je 1 € Nennwert.
  Werte in `kurse` und `index` mit höchstens 12 gültigen Stellen (gerundet; dahinter steht nur Rechenrauschen).
  Herkunft: Papiere mit `kursquelle = yahoo` nehmen Yahoo-Kurse, der letzte gilt bis zum nächsten weiter. Alle anderen nehmen
  Stützstellen aus Handkursen, Bankberichten und Belegkursen (je Tag hand vor bank vor beleg), linear dazwischen, nach der
  letzten gilt sie weiter. Ein Yahoo-Papier ohne einen einzigen nutzbaren Yahoo-Kurs bekommt dieselben Stützstellen wie ein
  Bankpapier, bis der erste Yahoo-Kurs da ist; dann gilt wieder nur Yahoo. Handkurse gehen in beiden Fällen vor. Ohne jede
  Stützstelle fehlt das Papier in `kurse` und `kursstand`. Diese Stützstellen dienen nur der Anzeige: ein Einstand zum
  Börsenwert und die Kursabweichung im Abgleich (Abschnitt 9) nehmen bei Yahoo-Papieren nur Yahoo- und Handkurse.
- `stand`: bis zu diesem Tag wird gerechnet: der letzte Kurstag oder, wenn später noch gebucht wurde, der Tag der letzten
  Buchung (höchstens heute); ohne Kurse heute. Letzter Eintrag von `tage`. Von wann die Kurse sind, steht in `kursstand` und in
  `GET /api/status` (`kurse.bis`).
- `ohne_papier`: Gebühren und Steuern ohne Papier, je Buchung (`betrag` aus Anlegersicht, Erstattungen positiv); dieselben Beträge wie in `konto`, dort je Jahr. Sie gehören zum Gewinn des Depots, nicht eines Papiers, und nicht zur Rendite. `ohne_beleg` und `probe` wie bei den Buchungen in 1.2.
- `kursstand`: letzte Stützstelle bis `stand`, `quelle` wie im Kursspeicher (`yahoo`, `hand`, `bank`, `beleg`). `veraltet` gilt
  je Papier gegen heute, gleich wie frisch die anderen sind: `yahoo` und `hand` nach mehr als 5 Kalendertagen, `bank` und `beleg` nach
  mehr als 35 (sie kommen höchstens monatlich). Im Musterdepot gilt sein letzter Kurstag als heute. `kurse.veraltet` in
  `GET /api/status` zählt die Papiere im Bestand, für die das gilt; `kurse.bis` ist der jüngste Kurs irgendeines Papiers.
- `papiere[isin].region`: aus `land` abgeleitet, nicht gespeichert (`kurse/stammdaten.py`): Europa, Nordamerika, Lateinamerika, Asien, Afrika oder Ozeanien, bei einer Region im Feld Land diese selbst (auch Welt, Schwellenländer); `null` („Ohne Angabe“) ohne Land, bei freiem Text und bei Ländern ohne Region.
- `folge`: eingestellte Verbrauchsfolge. Bei `lifo`/`anteilig` zeigt die Oberfläche dauerhaft „Verkäufe nach … zugeordnet, Bank und Steuer rechnen nach FIFO“.
- `kontofluss`: je Depot, das Käufe oder ein Bankkonto hat, was seine Bankkonten (Nummer und Währung) an Zahlungen zeigen; Beträge in
  EUR, Fremdwährung mit dem EZB-Kurs des Buchungstags. Bankkonten ohne Depot zählen nie. `{}`, wenn das Rechnen scheitert.
  - `vollstaendig`: `[[von, bis]]`, Zeiträume, in denen von **jedem** Bankkonto des Depots alle Zeilen mit Eurobetrag bekannt sind; `von: null` = von
    Anfang an. Nur wenn ein gewählter Zeitraum ganz in einem davon liegt, gelten die übrigen Zahlen.
  - `stufen`: `[[datum, summe]]`, Einzahlungen minus Auszahlungen (dazu `umbuchung_depot` mit Vorzeichen, am früheren Tag der beiden Seiten und mit demselben Betrag, Einlieferungen und Auslieferungen
    mit ihrem gebuchten Wert, Zahlungen zu Buchungen eines Depots von oder auf das Bankkonto eines anderen oder eines ohne Depot), fortlaufend summiert. Ein Zeitraum ist die Differenz zweier Stände.
  - `guthaben`: `[[datum, guthaben am Ende des Tages]]`, nur Tage mit Änderung in den Zeiträumen von `vollstaendig` (bei Fremdwährung auch jeder neue
    Kurs); `guthaben_vor`: je Zeitraum das Guthaben vor seinem ersten Tag. Zahlungen zu einer Buchung zählen ab dem Tag der Buchung,
    beide Seiten einer Umbuchung ab dem früheren Tag.
  - `luecken`: was fehlt: `konto` (Endung), `waehrung`, `von`, `bis` (`null` = offen) und `grund`: `auszug` (kein Kontoauszug, auch vor dem ersten und nach dem letzten: `von` oder `bis` ist dann `null`), `unsicher` (nicht sicher
    gelesen), `nicht_erfasst` (liegt vor, seine Zeilen aber noch nicht), `ausgeblendet`, `devisenkurs`, `umbuchung` (Umbuchung zwischen eigenen
    Bankkonten, deren Gegenseite an diesen Tagen fehlt oder nicht eindeutig ist), `buchung` (Buchung vom Tag `von`, deren Zahlung auf keinem Kontoauszug steht oder sich nicht auf mehrere Depots aufteilen lässt, `konto: null`;
    gilt bis sieben Tage danach; `anzahl`: so viele Buchungen dieses Tages), `zeile` (Kauf oder Verkauf auf dem Bankkonto ohne Buchung), `kein_konto` (dem Depot ist
    keines zugeordnet, `konto: null`).
  - `vorschlaege`: `[[datum, anzahl]]`, Zeilen, deren Art noch ein Vorschlag ist.
  - `von_hand` (nur vorhanden, wenn es welche gibt): `[datum]`, Tage der Einzahlungen und Auszahlungen von Hand, die kein Auszug bestätigt. Sie decken eine
    Zeit ohne Auszug ab (keine Lücke `auszug`, `bis: null` in `vollstaendig` = bis heute), wenn das Guthaben aus ihnen und den Buchungen des
    Depots an keinem Tag negativ wird und am Beginn des nächsten Auszugs dessen Alten Saldo auf den Cent trifft.
- `konto`: Gebühren und Steuern ohne Papier je Depot und Jahr, Schlüssel = `unterart`.
- `index`: alle eingerichteten Vergleichsindizes mit mindestens einem Kurs, Schlüssel = Anzeigename (z. B. `MSCI World`); `index_standard` (immer vorhanden): Anzeigename des gewählten Index (Abschnitt 3a), dieselbe Zeichenkette wie `name` in `GET /api/indizes` und der Schlüssel in `index`; `null`, wenn kein Index eingerichtet ist oder der gewählte keine Kurse hat. Je Reihe rund 30 kB roh (gzip etwa ein Drittel).

## 3a. Vergleichsindizes
Ein Index ist eine eigene Zeile der Papiere mit `ist_index` und der Kennung `IDX-<ISIN des Fonds>`, nie das Papier, das der Nutzer selbst hält (eine ISIN je Papier; eine Buchung mit der ISIN des Fonds trifft nie den Index; hält er den Fonds, holt der Kurslauf das Symbol nur einmal). Gemessen über einen thesaurierenden Fonds in Euro (Ausschüttungen sind im Vergleich enthalten). Vorgaben, beim ersten Öffnen eines Kontos ohne Netz angelegt, Kurse mit dem nächsten Kurslauf (Indizes zuletzt, in der Grenze von 40 Abrufen; passen nicht alle Papiere und Indizes in einen Lauf, gehen drei der Abrufe vorab an Indizes: zuerst der gewählte, dann die am längsten nicht geholten; haben alle Indizes Kurse, geht einer der drei an eine Historie, die nach einem Update neu geholt wird): `msci_world` MSCI World (IE00B4L5Y983, Standard), `dax` DAX (DE0005933931), `sp_500` S&P 500 (IE00B5BMR087), `euro_stoxx_50` Euro Stoxx 50 (IE00B53L3W79), `msci_europe` MSCI Europe (IE00B4K48X80). `GET /api/papiere` nennt Indizes nicht. Ein Gesamtexport geht auch in eine App, die nur die Vorgaben hat (sie werden ersetzt und fehlende danach wieder angelegt).

### `GET /api/indizes`
`{"indizes": [{"schluessel": "msci_world", "name": "MSCI World", "isin": "IE00B4L5Y983", "fonds": "iShares Core MSCI World UCITS ETF USD (Acc)", "standard": true, "hat_kurse": true, "eigen": false}], "anzahl": 5}`. Eigene Indizes: `schluessel` `eigen_<kennung klein>`, `name` und `fonds` = Name laut Kursquelle, `isin` = die genannte Kennung (auch eine WKN).

### `PUT /api/indizes/standard`
Genau eines von `{"schluessel": "dax"}`, `{"isin": "…"}`, `{"wkn": "…"}` (sonst 400). Antwort wie `GET /api/indizes` plus `datenstand`. Unbekannter Schlüssel: 422 an `schluessel`. Eine Kennung eines eingerichteten Index wählt ihn; eine neue sucht der Server über die Kursquelle (Suche wie beim Papiervorschlag, je Treffer ein Monat Kurse, Euro vor anderen Währungen), ohne dabei die Schreibsperre zu halten, und legt sie dann als eigenen Index an und wählt sie. Keine Kurse: 422 `{"felder": {"kennung": "Zu dieser Kennung gibt es keine Kurse."}}`; Kursquelle nicht erreichbar: 409 `konflikt` mit `grund: "kursquelle"`; in beiden Fällen wird nichts angelegt.

## 3b. Rückgang vom Höchststand

### `GET /api/rueckgang?depot=&von=&bis=`
Lesend, nur das Depot des angemeldeten Kontos. Die Rechnung ist die der Benachrichtigung `depot_rueckgang` (`ausgabe/rueckgang.py`): Wertentwicklung ohne Käufe und Verkäufe, mit Ex-Tagen, stillen Tagen und Käufen ohne Kaufpreis; Rückgang am Tag = 1 − Stand ÷ höchster Stand bis zu diesem Tag. Der Höchststand zählt immer seit dem ersten Kauf; `von` und `bis` schneiden nur zu.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `depot` | Kennung, mehrfach erlaubt | freiwillig, sonst alle |
| `von`, `bis` | `JJJJ-MM-TT` | freiwillig; `bis` nach dem Stand gilt als Stand; `von` am 29. Februar eines gewöhnlichen Jahres gilt als 1. März |

```json
{"datenstand": 4711, "stand": "2026-12-15",
 "tage": ["2024-12-31", "2025-01-01", "2025-01-02"], "werte": [0, 0.00312, 0.00105],
 "jetzt": {"tag": "2026-12-15", "prozent": 3.2, "hoch_tag": "2026-11-12"},
 "tiefster": {"tag": "2025-03-18", "prozent": 21.4, "hoch_tag": "2025-02-19", "aufgeholt_am": "2025-11-07"},
 "frage_offen": false}
```

- `tage`, `werte`: gleich lang, aufsteigend; der erste Tag ist der letzte Handelstag vor `von` (ohne `von`: der Tag des ersten Kaufs). `werte` ist der Rückgang als Anteil von 0 (Höchststand) bis 1, positiv, höchstens fünf Stellen, oder `null` an einem Tag, an dem nichts im Bestand war; der Tag des letzten Verkaufs hat noch einen Wert.
- `prozent`: positiv, in Prozent, auf sechs Stellen wie der Wert der Benachrichtigung, aus der ungerundeten Reihe.
- `jetzt`: der letzte Tag des Zeitraums; `prozent` 0 heißt auf dem Höchststand. `null`, wenn dann nichts im Bestand ist.
- `tiefster`: der tiefste Tag von `von` bis `bis` (bei Gleichstand der erste), nur Tage mit Bestand; `null`, wenn es darin keinen Rückgang gab. `aufgeholt_am`: der erste Tag danach, an dem der Höchststand davor wieder erreicht ist (auf sechs Stellen wie `prozent`), auch wenn er nach `bis` liegt; sonst `null`.
- `frage_offen`: Zu einem gehaltenen Papier ist eine Frage zu einer Kapitalmaßnahme offen; die Benachrichtigung ruht dann, die Zahlen können sich noch ändern.
- Hat kein gehaltenes Papier einen Kurs (ist nichts im Bestand: keines der früheren), sind `tage` und `werte` leer, `jetzt` und `tiefster` `null`; ebenso ohne Kauf oder mit einem Zeitraum vor dem ersten Kauf.
- Fehler 422 mit `felder`: falsches Datum am Feld, leerer Zeitraum (`von` nach `bis` oder nach heute) an `von`, unbekanntes Depot an `depot`.
- Ohne `ETag`, `Cache-Control: no-store`. Die Antwort enthält keine Beträge.
- Gerechnet wird je Konto eine Depotwahl nach der anderen, die letzten zwölf bleiben im Speicher. Höchstens vier Anfragen je Konto (zwölf über alle Konten) rechnen oder warten zugleich: darüber sofort 429 `bremse` mit `grund` `rueckgang` und `Retry-After`; die Oberfläche fragt dann von selbst noch einmal, solange die Kachel zu sehen ist.

## 4. Buchungen und Korrekturen

### `GET /api/buchungen`
Filter: `?isin=&art=&von=&bis=&dokument=&quelle=&ohne_beleg=1&aktiv=1|0|alle` (Standard `aktiv=1`).
Antwort: `{"buchungen": [Buchung 1.1, ...], "anzahl": 131}`.

### `GET /api/buchungen/{id}`
`{"buchung": {...}, "korrekturen": [Korrektur 1.4, ...], "tranche_id": 4, "ki": null}` (`tranche_id` bei Zugängen = id, bei Abgängen und Erträgen `null`; `ki`: letzte Änderung über den KI-Zugang, `{"zugang": "Laptop", "werkzeug": "buchung_anlegen", "zeit": "…Z", "neu": true}`. Ebenso an beantworteten Fragen der Prüfliste).

### `POST /api/buchungen?pruefen=1`
Anfrage: `{"buchung": {"art": "verkauf", "isin": "ZZ00WELT0001", "datum": "2026-12-14", "stueck": 8, "netto": 780.0}}`. Antwort 200: die Prüfung aus Abschnitt 1.3. Speichert nichts.

### `POST /api/buchungen`
Anfrage: `{"buchung": {...}, "datenstand": 4711}`. `datenstand` aus der Prüfung; fehlt er, wird ohne diesen Abgleich gespeichert.
Gibt es im Konto noch kein Depot, legt `"depot_neu": "Mein Depot"` neben `buchung` (1 bis 80 Zeichen, sonst 422 `felder.depot_neu`) es im
selben Schreibvorgang an; auch die Prüfung nimmt es an, ohne es zu speichern. Gibt es schon eines, wirkt `depot_neu` nicht.
Antwort 201: `{"buchung": {...}, "hinweise": [], "datenstand": 4712}`. Fehler: 422 `regel`, 409 `veraltet` oder `ueberverkauf`.

### `POST /api/buchungen/{id}/korrekturen`
Anfrage: `{"aenderungen": {"netto": 2475.5}, "grund": "eigene Angabe"}`. `grund` leer → „eigene Angabe“.
Antwort 200: `{"buchung": {...}, "korrekturen": [78, 79], "datenstand": 4713}`.
- Eigener Einstand bei Zugängen setzt `einstand_quelle: "eigen"` mit (eigene Korrekturzeile).
- Geändertes Datum leert `datum_von`/`datum_bis`; FIFO folgt dem neuen Datum.
- Nicht korrigierbar: `art`, `quelle`, `storno_von`; dafür neu buchen bzw. außer Kraft setzen.

### `DELETE /api/buchungen/{id}`
Außer Kraft setzen (Buchungen werden nie gelöscht). Anfrage `{"grund": "doppelt erfasst"}` (optional).
Antwort 200: `{"buchung": {... "aktiv": false}, "korrekturen": [80], "datenstand": 4714}`. Wieder in Kraft: Rücknahme dieser Korrektur; zählt eine gleiche Buchung schon, sagt es ihre Antwort in `hinweis`.

### `POST /api/buchungen/{id}/belege`
Beleg mit Handeingabe verknüpfen (von Hand, z. B. aus der Buchungsliste).
Anfrage: `{"dokument_id": 902, "rolle": "haupt", "weitere_hand": [5], "papier_wechsel": false, "art_wechsel": false, "grund": "derselbe Kauf"}`. `rolle`: `haupt`, `teil` oder `bestaetigung`. Die Belegwerte nimmt der Server aus dem jüngsten Extrakt des Dokuments; Belegfelder sind auch `isin`, `gegen_isin`, `verh_z`, `verh_n`, `art`, `stueckzinsen`. Ein `haupt`-Beleg mit Betrag nennt Gebühren, Steuern und Stückzinsen immer; fehlt eines, gilt 0.
- Andere Richtung oder Ertragsgruppe, anderes Papier (auch bei `weitere_hand`): 422. Eine andere Art derselben Geldrichtung (Treffer `andere_art`, Prüfantwort „gleich“) nur mit `art_wechsel: true`. Ein anderes Papier nur mit `papier_wechsel: true` (vom Nutzer bestätigter Tippfehler beim Papier); Lösen holt das alte Papier zurück.
- Verknüpfbar sind Handeingaben, Dateiimporte und Altbestand ohne Beleg.
Antwort 200: `{"buchung": {...}, "aenderungen": [{"buchung_id": 4, "feld": "netto", "alt": 2480.0, "neu": 2481.9}], "abgeloeste_korrekturen": [77], "datenstand": 4715}`.
- `teil`: Belegwerte gelten erst, wenn die Teile zusammen die Stückzahl der Handeingabe ergeben; bis dahin ist `aenderungen` leer.
- Konflikte: `kein_kandidat`, `beleg_schon_gebucht`, `zu_viele_stuecke`, `ueberverkauf`.

### `DELETE /api/buchungen/{id}/belege/{dokument_id}`
Verknüpfung lösen. Anfrage `{"grund": "anderer Vorgang"}` (optional).
Antwort 200: `{"buchung": {...}, "pruefpunkte": [56], "datenstand": 4716}`. Die Handwerte sind zurück, für den Beleg steht ein Prüfpunkt `doppelt_verdacht`/`geloest` offen. Mit dem Beleg aufgegangene Handeingaben (`weitere_hand`) sind wieder wirksam. Hängt der Beleg nur als Bestätigung, wird nur der Bezug entfernt. Konflikte: `spaetere_korrektur`, `ueberverkauf`, `importbuchung` (die Buchung stammt aus diesem Beleg, es gibt keine Handwerte; stattdessen außer Kraft setzen).

### `GET /api/korrekturen`
Filter `?buchung=&isin=`. Antwort `{"korrekturen": [Korrektur 1.4, ...], "anzahl": 3, "angelegt_ki": null}`, neueste zuerst. An jeder Korrektur steht zusätzlich `ki` wie bei der Buchung (4), wenn sie über den KI-Zugang kam, sonst `null`; `angelegt_ki` nennt ebenso, wer die Buchung über den KI-Zugang angelegt hat (nur mit `?buchung=`).

### `POST /api/korrekturen/{id}/ruecknahme`
Anfrage `{"grund": "Tippfehler"}` (optional). Antwort 200: `{"korrekturen": [81], "buchung": {...}, "datenstand": 4717}` (bei Stammdaten `"papier"` statt `"buchung"`). Nimmt mitgeschriebene Korrekturen (eigener Einstand) mit zurück. `hinweis` (nur dann vorhanden): Die Buchung zählt wieder, derselbe Beleg ist aber inzwischen aus einer zweiten Datei noch einmal gebucht und zählt damit doppelt. Konflikte: `spaetere_korrektur`, `schon_zurueckgenommen`, `ueber_loesen`, `ueberverkauf`.

## 5. Dokumente

### `GET /api/dokumente`
Filter `?zustand=&jahr=&seit=&seite=` (50 je Seite). `q` sucht über alle Belege, nicht nur über eine Seite: Jedes Wort (höchstens 10, ohne Groß und
Klein, `ü` wie `ue`) muss passen: Es steht im Dateinamen oder in Name, ISIN oder WKN (auch früheren) eines Papiers des Belegs (aller
seiner Buchungen, auch Gegenpapier und nach einem Umtausch das neue Papier; ohne Buchung zählt, was gelesen wurde), ab vier Zeichen
in Beleg-, Teilbeleg- oder Ordernummer, es ist ein Betrag des Belegs (Schreibweisen wie bei `GET /api/bewegungen`, ein Vorzeichen
zählt hier nicht), oder die Belegart passt dazu. Zeilen eines Kontoauszugs ohne Buchung durchsucht `q` hier nicht. Die Namen der Belegarten kennt nur die
Oberfläche; sie schickt darum je Wort ein `art` mit den passenden (`?q=kupon+januar&art=kupon,ertrag&art=`). `anzahl` zählt die Treffer. Antwort:
```json
{"dokumente": [{"id": 901, "dateiname": "Abrechnung_Muster.pdf", "belegart": "wertpapierabrechnung", "belegdatum": "2026-12-14",
                "zustand": "gebucht", "fassung_von": null, "fassungen": 0, "eingang": "2026-12-16T09:00:00Z", "quelle": "upload",
                "buchungen": [{"id": 812, "rolle": "haupt"}]}],
 "anzahl": 1}
```
Zustände: `neu`, `gelesen`, `pruefung`, `gebucht`, `ignoriert`, `fehler`.

### `POST /api/dokumente`
multipart, Feld `dateien` (1 bis 100 Dateien), `?trocken=1` bucht nichts. Je Datei genau eine Zeile mit einem der acht Ergebnisse:
```json
{"dateien": [
  {"datei": "a.pdf", "ergebnis": "neu_gebucht", "dokument_id": 901, "buchungen": [812]},
  {"datei": "b.pdf", "ergebnis": "verknuepft", "dokument_id": 902, "buchungen": [4],
   "aenderungen": [{"buchung_id": 4, "feld": "netto", "alt": 2480.0, "neu": 2481.9}], "abgeloeste_korrekturen": [77]},
  {"datei": "c.pdf", "ergebnis": "bestaetigt", "dokument_id": 903, "buchungen": [812, 4]},
  {"datei": "d.pdf", "ergebnis": "schon_vorhanden", "dokument_id": 880},
  {"datei": "e.pdf", "ergebnis": "weitere_fassung", "dokument_id": 904, "fassung_von": 870, "buchungen": [701]},
  {"datei": "f.pdf", "ergebnis": "pruefliste", "dokument_id": 905, "pruefpunkte": [{"id": 55, "art": "doppelt_verdacht", "text": "…"}]},
  {"datei": "g.pdf", "ergebnis": "ohne_buchungsinhalt", "dokument_id": 906, "belegart": "serienbrief"},
  {"datei": "h.txt", "ergebnis": "abgewiesen", "grund": "kein PDF"}],
 "summen": {"neu_gebucht": 1, "verknuepft": 1, "bestaetigt": 1, "schon_vorhanden": 1, "weitere_fassung": 1, "pruefliste": 1,
            "ohne_buchungsinhalt": 1, "abgewiesen": 1},
 "von_selbst": {"papier": 2, "kontozeile": 1}, "datenstand": 4718}
```
`von_selbst`: was Lotwise dabei von selbst getan hat, je Art (`depot`, `konto`, `papier`, `split`, `kontozeile`); was null ist, fehlt. Arbeitet der Nachlauf noch, kommen weitere dazu, siehe `pruefliste.von_selbst` in `GET /api/status`.
`schon_vorhanden` und `weitere_fassung` nennen zusätzlich `ausser_kraft` (Buchungen), wenn Buchungen des vorhandenen Belegs außer Kraft sind. Sind es
alle, wird eine andere Datei desselben Belegs keine Fassung, sondern eine Frage `doppelt_verdacht`/`fassung` mit `daten.ausser_kraft`; `weiterer` bucht ihn.
Zählt die alte Buchung inzwischen wieder, erledigt sich die Frage von selbst; `weiterer` ergibt dann 409 (`schon_beantwortet` oder `wieder_in_kraft`).
`abgewiesen`-Gründe: `kein PDF`, `zu groß`, `zu viele Seiten`, `aktive Inhalte`, `verschlüsselt`, `nicht lesbar`, `nicht prüfbar` (das Lesen endete, bevor feststand, dass nichts Aktives darin ist, oder ein Teil der Datei ließ sich nicht entpacken). Abgewiesene Dateien werden nicht gespeichert und haben keine `dokument_id`. Der Überverkauf wird am Ende des ganzen Uploads geprüft; ein Beleg, der dazu führt, landet in der Prüfliste.

### `GET /api/dokumente/{id}`
```json
{"dokument": {"id": 902, "dateiname": "…", "belegart": "wertpapierabrechnung", "belegdatum": "2026-12-14", "zustand": "gebucht",
              "fassung_von": null, "eingang": "…", "quelle": "upload", "seiten": 2, "technik": "C"},
 "fassungen": [{"id": 910, "dateiname": "…", "eingang": "…"}],
 "extrakte": [{"id": 1201, "leser": "db.abrechnung", "leser_version": "2026.12.1", "erstellt": "…", "urteil": "sicher",
               "daten": {"…": "Extrakt-Format 1 (lesen/formate.py), je Feld mit quelle {seite, zeile, rechteck: [x0, y0, x1, y1]}"},
               "proben": [{"formel": "kurswert + gebuehren = endbetrag", "soll": 1000.5, "ist": 1000.5, "ok": true}]}],
 "schluessel": ["abr:4711"],
 "buchungen": [{"id": 4, "rolle": "haupt"}],
 "pruefpunkte": [Prüfpunkt 1.5]}
```
Das Rechteck steht in PDF-Punkten (Ursprung oben links), Seiten zählen ab 1.

### `GET /api/dokumente/{id}/datei`
Original-PDF. `Content-Type: application/pdf`, `Content-Disposition: inline`, `Content-Security-Policy: sandbox`, `X-Content-Type-Options: nosniff`. Der Server sendet in Stücken und beantwortet auch Teilanfragen (`Range`). Weitere Fassungen über ihre eigene ID.

### `GET /api/dokumente/{id}/seite/{n}.png`
Seite n (ab 1) als PNG, 110 dpi (Seiten über rund DIN-A3 etwas gröber), im Kindprozess erzeugt. 404 bei unbekannter Seite. Lässt sich die Seite nicht zeichnen (Zeitgrenze, Speicher, beschädigte Datei): 500 `seitenbild`, der Grund steht im Log; für ein `<img>` (`Sec-Fetch-Dest: image`) stattdessen 204 ohne Inhalt, dann zeigt die Oberfläche ihren Ersatz. Startet der zeichnende Prozess nicht, versucht es der Server ein zweites Mal; ist die Seite an Rechenzeit oder Speicher gescheitert, kommt der Fehler bis zum nächsten Neustart sofort. Trennt der Aufrufer die Verbindung, endet das Zeichnen. Höchstens vier Bilder zugleich je Konto (in Arbeit und wartend) und zwölf auf dem ganzen Server: darüber sofort 429 `seitenbilder` mit `Retry-After`; die Oberfläche fragt höchstens zwei zugleich an. Die Markierung zeichnet die Oberfläche selbst aus dem Rechteck.

### `DELETE /api/dokumente/{id}`
Endgültig löschen, nur ohne Buchungsbezug: Dokument, Fassungen, Extrakte, Schlüssel, Datei. Anfrage `{"grund": "versehentlich hochgeladen"}`. Antwort 200 `{"geloescht": [906], "datenstand": 4719}`. Mit Bezug: 409 `dokument_gebucht`.

## 6. Prüfliste

### `GET /api/pruefliste`
Filter `?status=offen|erledigt|verworfen|alle&art=` (Standard offen). Offen zuerst, dann nach Art und Alter.
Wie `GET /api/depot` mit `ETag` und `Cache-Control: no-store`: `If-None-Match` mit dem ETag der letzten Antwort ergibt 304 ohne Inhalt, solange nichts geschrieben wurde (je Filter ein eigener ETag; ebenso `GET /api/pruefliste/sicher`).
`{"pruefpunkte": [Prüfpunkt 1.5, ...], "anzahl": 3, "je_art": {"doppelt_verdacht": 1, "einstand_offen": 1, "kurs_unplausibel": 1}, "naechster_schritt": {"bereich": "faelle", "anzahl": 3, "sammelfenster": false, "frage_id": 55}}`

Offene Fragen tragen zusätzlich `bereich` (`zuordnung` · `papiere` · `splits` · `sicher` · `faelle` · `dateien` · `wartend`, in dieser Reihenfolge zu erledigen) und `rang` (Sortierung über alle Gruppen, kleiner zuerst). `naechster_schritt` nennt die oberste Gruppe, die Zahl ihrer Fragen, ob es dafür ein Sammelfenster gibt, und ihre erste Frage; `null`, wenn nichts zu tun ist oder alles von selbst im Hintergrund wartet. Regel: `lotwise/einlesen/gruppen.py`.

### `POST /api/pruefliste/{id}`
Anfrage: `{"antwort": "gleich", "werte": {...}, "grund": "…", "datenstand": 4719}`. `grund` vorbelegt mit der Beschriftung der Antwort. Antwort 200:
`{"pruefpunkt": {... "status": "erledigt", "loesung": "gleich"}, "buchungen": [4], "korrekturen": [82], "neu": [], "verbunden": [[4, null]], "datenstand": 4720}`.
Jede Antwort wirkt über Buchungen oder Korrekturen und ist darüber rücknehmbar. `neu` nennt davon die Buchungen, die erst durch diese Antwort entstanden sind, `verbunden` die Verbindungen, die erst sie zwischen Beleg und Buchung angelegt hat (`[Buchung, Position im Kontoauszug oder null]`).

### `POST /api/pruefliste/{id}/rueckgaengig`
„Rückgängig“ nach einer Antwort, alles oder nichts: `{"neu": [4], "korrekturen": [82], "verbunden": [[4, null]], "grund": "…"}` aus ihrer Antwort. Korrekturen und Verknüpfungen sind zurückgenommen, neue Buchungen außer Kraft, der Beleg hängt nur noch an dem, woran er vor der Antwort hing, die Frage ist wieder offen; Verkäufe, die auf einen nachgetragenen Zugang gewartet haben, warten wieder. Antwort `{"pruefpunkt": {…}, "datenstand": 4721}`. Baut inzwischen etwas darauf auf: 409 wie bei der einzelnen Rücknahme, nichts ändert sich. `neu` und `korrekturen` leer oder `verbunden` fehlt: 400. Eine schon zurückgenommene Korrektur: 409 `schon_zurueckgenommen`; eine unbekannte Nummer: 404. Es müssen genau die Nummern einer Antwort auf diese Frage sein; andere, nur ein Teil davon oder eine Antwort, die Lotwise nicht mehr kennt (es merkt sich die letzten 1000, nicht über einen Gesamtexport hinweg): 409 `andere_antwort`, nichts ändert sich.
Fehlt nach einer Rücknahme (`POST /api/korrekturen/{id}/ruecknahme`) der Kaufpreis oder Erlös wieder, ist auch die Frage danach wieder offen.

| Art | `antwort` | `werte` | Wirkung |
|---|---|---|---|
| `unbekanntes_layout` | `so_buchen` · `werte_buchen` · `ignorieren` · `spaeter` | `so_buchen`: `{"trotzdem": true}` (optional, siehe 16); `werte_buchen`: `{"buchung": Buchung 1.1}` | Buchung mit den Werten des Belegs; ignorieren → Dokument `ignoriert`; später → bleibt offen |
| `rechenprobe` | `beleg_stimmt` · `korrigieren` · `ignorieren` | `beleg_stimmt`: `{"trotzdem": true}` (optional, siehe 16); `korrigieren`: `{"buchung": …}` | Buchung mit genau den Werten des Belegs, die Abweichung steht in `notiz` (Korrektur) und in `daten.bestaetigte_proben` des Prüfpunkts |
| `unbekanntes_papier` | `anlegen` · `kennung_von` · `ignorieren` | `anlegen`: `{"papier": Papier 7}`; `kennung_von`: `{"isin": "ZZ00STRN0008", "typ": "anrecht"}` | wartende Belege dieses Papiers laufen erneut |
| `doppelt_verdacht` | `gleich` · `teil` · `weiterer` · `fassung` | `gleich`: `{"buchung_ids": [4]}` (mehrere = n:1; ohne `buchung_ids` nimmt der Server den Kandidaten, wenn `daten.kandidaten` genau einen nennt, sonst 422 an `buchung_ids` mit den Kandidaten); `teil`: `{"buchung_id": 4}`; `fassung`: `{"dokument_id": 870}` | verknüpfen; Teil davon (weitere folgen); neu buchen; Dokument wird Fassung |
| `eingang_ohne_beleg` | `von_hand` · `gehoert_zu` · `ignorieren` | `von_hand`: `{"buchung": …}` (vorbelegt, `quelle` hand); `gehoert_zu`: `{"buchung_id": 4}` | Buchung bzw. Bestätigung; „Beleg nachreichen“ ist ein Upload und keine Antwort |
| `beleg_fehlt` | `von_hand` · `kommt_nicht` · `gehoert_zu` · `ignorieren` | `von_hand`: `{"buchung": {…}}`; `gehoert_zu`: `{"buchung_id": 4}` | `kommt_nicht` setzt `beleg_erwartet: false` als Korrektur |
| `kapitalmassnahme` | `wie_vorschlag` · `andere_art` · `ignorieren` | `andere_art`: `{"buchung": …}` | Buchung (knockout, bezug, abspaltung, split …); vorher Suche nach einer schon vorhandenen Buchung desselben Vorgangs |
| `einstand_offen` | `wert_ea` · `wert` · `marktwert` | `wert`: `{"netto": 357.65}` | Korrektur am Einstand (`einstand_quelle` `steuer` bei EA, sonst `eigen`/`marktwert`) |

Unterart `zweimal_gebucht` von `doppelt_verdacht` (aus der Neuprüfung, Fassung 24): ein Beleg, der nach „Rückgängig“ zweimal gebucht ist. Geändert ist nichts. `buchung_id` ist die zweite Buchung, `daten`: `{"buchungen": [alte, zweite], "beide": true}`; `beide: false`, wenn die alte außer Kraft ist und nur die zweite zählt. Zählt die zweite nicht mehr, erledigt sich die Frage. Erkennung: `lotwise/einlesen/zweimal.py`.

- `ausser_kraft`: die zweite Buchung ist außer Kraft; zählt die alte, hängt der Beleg wieder an ihr. Zurück mit `…/rueckgaengig`.
- `erledigt`: alles bleibt, die Frage kommt nie wieder. Zurück mit `wieder_oeffnen`.

Eigene Werte (`eigene` in 1.5), jeweils als Korrektur im Verlauf und mit `rueckgaengig` zurückzunehmen; ein Fehler ist 422 am genannten Feld:

- `anderer_tag` (`kapitalmassnahme`/`tag_pruefen`) mit `{"datum": "JJJJ-MM-TT"}`: der Tag der Buchung. Nicht in der Zukunft und nicht vor dem ersten Kauf des Papiers.
- `betrag` (Unterart `betrag`, `luecke` mit Grund `betrag`) mit `{"netto": 134.9}`: der Betrag der Buchung, größer als 0; die Kontobewegung bestätigt sie danach.
- `wert` (`einstand_offen`/`uebertrag_abweichung`) mit `{"netto": 495}`: der Kaufpreis im neuen Depot.

Weitere Antworten einzelner Unterarten:

| Unterart | `antwort` | Wirkung | Zurück mit |
|---|---|---|---|
| `fassung` (`doppelt_verdacht`) | `fassung_neu` | die Buchung bekommt die Werte des neuen Belegs als Korrektur, er liegt als weitere Fassung dabei | `rueckgaengig` |
| | `fassung_alt` | der vorhandene Beleg gilt, der neue liegt nur dabei | `wieder_oeffnen` |
| | `auszug_neu` | nur bei Kontoauszügen: Kopf und Kontobewegungen der neuen Fassung gelten für den vorhandenen Auszug; an Buchungen ändert sich nichts | `wieder_oeffnen` |
| ohne, `kandidat`, `locker`, `geloest` (`doppelt_verdacht`) | `behalten` | derselbe Vorgang, der Beleg bestätigt die Buchung und ihre Werte bleiben; `{"buchung_ids": [12]}`, sobald mehrere passen | `wieder_oeffnen` |
| `luecke` mit `daten.grund` `abweichung` | `laut_beleg` | die Buchung bekommt die Werte ihres Belegs als Korrektur | `rueckgaengig` |
| `luecke` mit `daten.ausser_kraft` | `laut_beleg` | die zurückgenommene Buchung zählt wieder, mit den Werten des Belegs als Korrektur | `rueckgaengig` |
| `doppelt_verdacht` (`kandidat`, `locker`, `geloest`) | `laut_beleg` | nur bei einer Buchung, die schon ihren Beleg hat: Sie bekommt die Werte dieses Belegs, und er bestätigt sie zusätzlich | `rueckgaengig` |
| | `behalten` | die Buchung bleibt, die Frage kommt nicht wieder | `wieder_oeffnen` |
| `neu_gelesen` (`rechenprobe`) | `behalten` | es bleibt bei den gebuchten Werten | `wieder_oeffnen` |
| `anderes_depot` | `ignorieren` | der Vorgang steht schon im anderen Depot, hier kommt nichts dazu | `wieder_oeffnen` |
| `einheitenwechsel` | `prozent`, `je_stueck` | die Quelle nennt die Kurse ab dem Tag der Frage in dieser Einheit; gespeicherte und künftige werden umgerechnet, der Rohwert bleibt | `wieder_oeffnen` |
| `waehrungswechsel` | `waehrung_neu`, `waehrung_alt` | die Kurse sind in der neu genannten oder weiter in der bisherigen Währung, auch künftig; öffnet die Frage wieder, sind die seither unter dieser Antwort geholten Kurse weg, und der nächste Abruf in der Währung des Papiers holt die ganze Historie, auch bei einem verkauften Papier und nach einem Gesamtexport; hat der Nutzer seither über einen dieser Kurse entschieden: 409 `kurse_geaendert` | `wieder_oeffnen` |
| `split` (`kapitalmassnahme`) | keine: `selbst_gebucht` | von selbst gebucht, weil die Depotauszüge davor und danach den Split genau bestätigen; `daten.selbst`: `{"buchung", "davor", "danach", "dokument"}` (Abschnitt 16) | `wieder_oeffnen` |
| alle von `kurs_unplausibel` | `kurs_ok`, `sperren`, `handkurs` | gelten sofort für die gespeicherten Kurse; die Frage merkt sich den Stand davor; fehlt bei `sperren` einem der Stichtage der Kurs oder gibt es bei `kurs_ok` an keinem einen (nach dem Zurücknehmen einer Währung, vor dem nächsten Abruf): 409 `kurs_fehlt`, die Frage bleibt offen (ein Tag ohne Handel zwischen zwei Kursen zählt nicht als fehlend) | `wieder_oeffnen` |

`fassung_neu`, `fassung_alt`, `laut_beleg` und `behalten` stehen nur zur Wahl, wenn der Beleg genau einen Vorgang und genau eine wirksame Buchung mit gleichem Depot, Papier und gleicher Art hat. Bei zwei Kontoauszügen gibt es `fassung_alt` immer und `auszug_neu`, wenn Zeitraum und alle Zeilen zu Wertpapieren gleich sind. `keine_kurse` und `kurs_veraltet` kennen nur `handkurs`.

Unterarten `steuer_pruefen`, `gutschrift_pruefen` und `anrecht_pruefen` von `kapitalmassnahme` (aus der Neuprüfung, Fassung 11): eine **vorhandene** Buchung, die einem Vorschlag ähnelt, den Lotwise nie mit einem Klick anbietet: Kaufpreis als Steuer gebucht, Gutschrift ohne Art als Kapitalrückzahlung gebucht, Anrecht einem Papier zugeordnet, dessen Name nur im ersten Wort passt. Ein Verdacht, kein Fehler; geändert ist nichts. Je Buchung eine Frage, bei Anrechten je Zuordnung eine; keine für Buchungen, die der Nutzer selbst bearbeitet hat. `daten`: `{"buchungen": [12], "zeilen": [[7, 3]], "kennung": "ZZ00…"|null, "name": "…"|null, "stueck": "50"|null}` (`zeilen`: Dokument und Position; `buchungen` leer: nur die Zuordnung, noch nichts gebucht). `vorschlaege` ist leer, sie stehen nie im Sammelweg. Antworten:

- `stimmt`: nichts ändert sich, die Frage kommt nie wieder (auch nicht bei einer späteren Neuprüfung).
- `andere_art` (`steuer_pruefen`, `gutschrift_pruefen`) mit `{"buchung": …}`: die alte Buchung ist außer Kraft, die neue hängt am selben Beleg. Prüfung auf vorhandene Buchungen wie beim Einlesen.
- `anderes_papier` (`anrecht_pruefen`, mit Rückweg über `rueckgaengig`) mit `{"isin": "…"}`: Zuordnung (samt WKN des Rechts) und die genannten Buchungen gehören zum anderen Papier, als Korrekturen; unbekanntes oder dasselbe Papier: 422.
- `zuruecknehmen`: die Buchungen sind außer Kraft, bei Anrechten ist auch die Zuordnung gelöst; die ursprünglichen Fragen (Kontozeile, unbekanntes Papier) sind wieder offen (`wieder_offen`), ein Beleg wird neu entschieden. Hätte ein Verkauf dann keinen Bestand mehr: 409 `ueberverkauf`, nichts ändert sich.

Sind die Buchungen inzwischen anderswo geändert oder außer Kraft: 409 `schon_geaendert`; `stimmt` geht immer.

Unterart `uebertrag_abweichung` von `einstand_offen`: Bei einem Übertrag zwischen eigenen Depots weicht der eingetragene Kaufpreis oder das Kaufdatum vom alten Depot ab. `daten`: `auslieferung_id`, `alt_ct`, `eigen_ct`, `tage`, `tag_eigen`. Bis zur Antwort gilt der Eintrag. `uebernehmen`: Kaufpreis und Kaufdatum des alten Depots gelten (Korrektur, zurücknehmbar); `stimmt`: der Eintrag bleibt, die Frage kommt für dieselben Werte nicht wieder. Fällt die Abweichung weg, schließt sich die Frage selbst.

Unterart `pruefen` von `einstand_offen` („Kaufpreis prüfen“, aus der Neuprüfung): ein schon gebuchter Einstand zum Börsenwert, für dessen Tag es keinen Kurs gibt (er stammt aus einem späteren Bankbericht). Der Wert bleibt, bis der Nutzer antwortet: `wert` mit dem richtigen Betrag oder mit dem bisherigen (behalten). Vorschläge mit einem Einstand aus einem Bankbericht mehr als 7 Tage nach dem Tag haben nie `einklick`; der Hinweis nennt den Abstand in Tagen. Abspaltungen mit Steuerzeile: Gibt es einen Kurs am Tag, ist der Börsenwert am Tag der Vorschlag (Ein-Klick), der aus der Steuer geschätzte Wert steht als Gegenprobe im Hinweis. Ohne Kurs am Tag gibt es nur eine Auswahl ohne Ein-Klick: „Einstand geschätzt aus der Steuer“ (`einstand_quelle` `steuer`, Steuer ÷ 26,375 %, mit dem Satz, warum das ungenau ist) und „eigener Einstand“ (`fehlt: ["netto"]`). Ein Marktwert-Einstand steht fest, sobald beim Buchen oder einem späteren Schreibvorgang ein Kurs am Tag da ist; `einstand_offen` entsteht nur ohne Kurs. Ein einzelner Kurs der Quelle (z. B. nur heute) gilt nicht als Historie: die Historie wird gezielt geholt, höchstens dreimal; danach wartet die Frage nicht mehr.
| `bestand_abweichung` | `quittieren` · `von_hand` · `ignorieren` | `von_hand`: `{"buchung": …}` | Abgleich `quittiert` bzw. Buchung |
| `kurs_unplausibel` | `kurs_ok` · `sperren` · `handkurs` | `handkurs`: `{"kurs": 98.12, "tag": "JJJJ-MM-TT"}` (`tag` freiwillig, sonst der Tag der Frage) | Kursstatus `ok`/`gesperrt` bzw. Handkurs |

Unterart `anderes_papier` von `kurs_unplausibel`: Unter dem Kürzel meldet die Quelle offenbar ein anderes Papier (die Kurse schon gespeicherter Tage weichen weit ab, oder Name bzw. Handelsplatz sind anders, ohne dass die Kurse das Papier bestätigen; ist die Währung eine andere als die der gespeicherten Kurse, zählt statt der Höhe, wie stark ihr Verhältnis von Tag zu Tag schwankt). Neue Kurse werden nicht übernommen, gespeicherte bleiben. `daten`: `tag` und `herkunft` (`symbol`, `namen`, `boerse`). `kurs_ok` übernimmt die Kurse ab jetzt, `sperren` lässt sie weiter draußen. Liefert die Quelle wieder das bisherige Papier oder ändert sich das Kürzel, erledigt sich die Frage von selbst.

Ein Prüfpunkt „Storno“ erledigt sich nur durch Buchen des Stornos. Antworten außerhalb der Tabelle: 422 `regel` mit `felder.antwort`.

## 7. Papiere

### Papier
```json
{"isin": "ZZ00ALPG0003", "wkn": null, "bankname": null, "name": "Alpenglas Holding", "land": "Schweiz", "art": "Aktie",
 "anlageklasse": "Aktien", "branche": "Industrie", "basiswert": null, "waehrung": "CHF", "kursquelle": "yahoo", "symbol": "ALPG.MU",
 "boerse": null, "ist_index": false, "notiz": null}
```

### `GET /api/papiere`
`?q=` sucht in ISIN, WKN, Name und Kennungen, ohne Groß und Klein, `ü` wie `ue`. Antwort `{"papiere": [{...Papier, "bestand": 25.0, "kursstand": {"datum": "2026-12-11", "quelle": "yahoo"}, "ungeprueft": false}], "anzahl": 12}`. `bestand` in heutiger Stückelung. `ungeprueft`: von Lotwise selbst angelegt, Stammdaten noch nicht durchgesehen (ebenso in `GET /api/depot`, dort nur, wenn es zutrifft). Papiere, die in einem anderen aufgegangen sind, fehlen.

### `GET /api/papiere/{isin}`
Auch frühere ISIN oder Anrecht; die Antwort nennt das heutige Papier.
`{"papier": {...}, "kennungen": [{"kennung": "ZZ00STRNBR08", "typ": "anrecht", "gueltig_bis": null}], "splits": [{"datum": "2022-06-21", "z": 4, "n": 1, "von_selbst": {"frage_id": 31, "davor": "2022-03-31", "danach": "2022-06-30", "dokument_id": 7}}], "kursstand": {...}, "bestand": 30.0, "ungeprueft": false, "zusammengefuehrt": [{"isin": "ZZ00ALTE0009", "name": "…"}], "handkurse": 0}`. `handkurse`: Zahl der Kurse von Hand; beim Zusammenführen bleiben sie beim aufgegangenen Papier und zählen erst nach dem Trennen wieder.
Unbekannte ISIN oder WKN: 404 mit `{"fehler": {"code": "nicht_gefunden", ...}, "vorschlag": {...}}`. Der Vorschlag: `{"name", "art", "land", "branche", "anlageklasse", "waehrung", "kursquelle", "symbol", "kandidaten": [...], "recht": false, "stammpapier": "<ISIN>"|null (nur bei recht), "hinweise": ["…"], "annahmen": ["waehrung"]}`. Bankname, WKN und Kurswährung der wartenden Belege holt der Server selbst aus der Frage `unbekanntes_papier` (nie als Parameter); an Yahoo geht nur ISIN bzw. WKN. `art` aus Yahoo, sonst aus dem Banknamen (nur eindeutige Muster, sonst leer); nennt Yahoo „ETF“, ohne dass Name oder Bankname dazu passt, wird es Fonds bzw. leer und `hinweise` begründet es. `waehrung` aus Yahoo, sonst häufigste Kurswährung der Belege, sonst `"EUR"` mit `annahmen: ["waehrung"]`. `land` darf leer bleiben (bei Fonds und ETFs ohne Stichwort im Namen). `recht: true` (Bankname „ANR.A.“, „BEZR.A.“ …): kein eigenes Papier vorschlagen, sondern die Antwort `kennung_von` mit `{"isin": <Stammpapier>, "typ": "anrecht"}`; `stammpapier` ist ein vorhandenes Papier, wenn der Firmenname des Rechts vollständig mit dem Namen oder Banknamen (ohne Gattung wie „NAMENS-AKTIEN“) genau eines Papiers übereinstimmt, sonst null (der Wortanfang genügt nie); zugeordnet wird nie von selbst. Ist die Kennung als Anrecht zugeordnet, zählen Bestandszeilen als Recht, und ein Beleg über das Recht selbst wird nie als Stück des Stammpapiers gebucht: Prüfpunkt `unbekanntes_layout`/`anrecht` (`daten.stammpapier`; bei Kauf und Verkauf zusätzlich `daten.vorschlag: "bezugsrechte"`), Antwort `werte_buchen` (z. B. Art `bezugsrecht`) oder `ignorieren`. Ausnahme: Eine Dividende oder Ausschüttung auf ein Anrecht wird als Dividende des Stammpapiers gebucht, wenn die Stückzahl zum Bestand des Stammpapiers am Tag vor dem Ex-Tag oder am Zahltag passt (Rechenprobe wie jede Dividende); sonst die Frage `unbekanntes_layout`/`anrecht_dividende` (`daten.stammpapier`, `daten.stueck`, wartet): meist fehlt ein Zugang; ist er gebucht, bucht sich die Dividende von selbst und die Frage erledigt sich. Schon offene Fragen dazu löst die Neuprüfung nach dem Update.

### `PUT /api/papiere/{isin}`
`{"felder": {"name": "Alpenglas Holding AG"}, "kennungen_neu": [{"kennung": "ZZ00ALPGALT3", "typ": "isin"}], "grund": "…"}` → `{"papier": {...}, "korrekturen": [83], "datenstand": 4721}`. Je Feld eine Korrektur (Stammdaten über `korrektur.papier_id`), Werte gegen die Auswahllisten (`kurse/stammdaten.py`) geprüft.

### `POST /api/papiere/bestaetigen`
`{"isins": ["ZZ00NEUE0012"], "bestaetigt": true}` (1 bis 1000) → `{"geaendert": 1, "datenstand": 4722}`: von selbst angelegte Papiere als durchgesehen vermerken, mit `false` wieder als ungeprüft. Andere Papiere bleiben unberührt.

### `POST /api/papiere/{isin}/zusammenfuehren`, `POST /api/papiere/{isin}/trennen`
`{"mit": "ZZ00ALPG0003", "grund": "…"}` → `{"isin": "ZZ00ALPG0003", "buchungen": 3, "datenstand": 4723}`: `isin` ist dasselbe Papier wie `mit`. Alle Buchungen, Bestandszeilen und Kennungen gehen zu `mit`, auch künftige Belege mit der alten ISIN; das leere Papier bleibt und steht in keiner Liste. Seine Splitfragen gehen mit und beim Trennen zurück; fragen beide nach demselben Split, bleibt solange nur eine offen. 409 `verbunden`, wenn eine Buchung beide verbindet (Umtausch), 409 `split_doppelt`, wenn bei beiden derselbe Split gebucht ist, 409 bei neuem Überverkauf, 409 `zusammengefuehrt`, wenn `isin` schon in einem anderen aufgegangen ist. `trennen` (ISIN des aufgegangenen Papiers) hängt genau das zurück, was beim Zusammenführen umzog, auch hingenommene Abweichungen von der Bank. Was seither aus Belegen dazukam, geht nach der ISIN des Belegs, ohne ISIN nach der WKN, zum einen oder anderen; wem der Nutzer selbst ein Papier gegeben hat, der behält es. Zeilen eines seither neu gelesenen Depotauszugs gehen nach ihrer Kennung. 409 `weiter_zusammengefuehrt`, solange das andere selbst in einem dritten aufgegangen ist, 409 `kennung_vergeben`, wenn eine Kennung inzwischen zu einem anderen Papier gehört, 409 bei neuem Überverkauf. Solange zwei zusammengeführt sind, bringt keine Korrektur und keine Rücknahme eine Buchung zum aufgegangenen Papier (409 `zusammengefuehrt`); nach dem Trennen lässt sich eine Papierkorrektur von davor nicht mehr zurücknehmen (409 `getrennt`).

### `POST /api/papiere`
`{"papier": {"isin": "ZZ00NEUE0012", "name": "…"}}`, nur `isin` Pflicht: 3 bis 20 Zeichen aus `A-Z a-z 0-9 . _ -`, vorn Buchstabe oder Ziffer (sonst 422 `felder.isin`; dieselbe Prüfung wie beim Anlegen aus der Prüfliste). `symbol` darf hier und bei `PUT` nur Buchstaben ohne Umlaute, Ziffern und `. - = ^ & _` enthalten, darunter mindestens einen Buchstaben oder eine Ziffer (sonst 422 `felder.symbol`); leer ist erlaubt. Antwort 201 `{"papier": {...}, "datenstand": 4722}`; vorhandene ISIN: 409.

## 8. Kurse

### `GET /api/kurse?isin=&von=&bis=`
Rohwerte in Handelswährung, unbereinigt, alle Quellen:
`{"kurse": [{"isin": "ZZ00POLA0004", "datum": "2022-08-19", "quelle": "yahoo", "kurs": 98.4, "roh": null, "waehrung": "USD", "status": "ok", "grund": null}], "anzahl": 1}`.

### `POST /api/kurse`
Handkurs: `{"kurs": {"isin": "ZZ00MUST0010", "datum": "2026-12-15", "kurs": 0.42, "waehrung": "EUR"}, "grund": "Kurs der Bank"}` → 201 `{"kurs": {... "quelle": "hand", "status": "ok"}, "datenstand": 4723}`. `datum` von 1970-01-01 bis heute (Zeitzone der App), `kurs` endlich, größer 0 und unter 10^12, sonst 422 am Feld.

### `DELETE /api/kurse?isin=&datum=`
Löscht den Handkurs dieses Tages: 200 `{"geloescht": {"isin": "ZZ00MUST0010", "datum": "2026-12-15"}, "datenstand": 4724}`. Nur Quelle `hand`; gibt es dort keinen, 404. Das Datum darf auch in der Zukunft liegen (früher vertippte Kurse).

## 9. Abgleich

### `GET /api/abgleich?stichtag=&depot=`
Ein Auszug ist Stichtag plus Depot: tragen die Auszüge zweier Depots denselben Stichtag, stehen zwei Einträge in `stichtage`. Ohne `stichtag`: alle Auszüge mit Summen. `depot` (Kennung aus `GET /api/depots`, optional) schränkt `stichtage` und `positionen` auf dieses Depot ein.
```json
{"stichtage": [{"stichtag": "2026-09-30", "depot": "eigen", "dokument_id": 930, "positionen": 11, "ok": 10, "hinweis": 1, "abweichung": 0, "quittiert": 0,
                "marktwert_bank": 61234.5, "marktwert_app": 61190.1}],
 "positionen": [{"stichtag": "2026-09-30", "depot": "eigen", "isin": "ZZ00NORD0002", "bank": 188.0, "app": 188.0, "status": "ok", "ursache": null,
                 "kurs_bank": 14.9, "kurs_app": 14.88, "kursabweichung": 0.0013, "pruefpunkt_id": null, "grund": null}],
 "anzahl": 11}
```
Ohne `stichtag` dazu `hinweise`: `[{"art": "waehrung_ungueltig", "feld": "papier.waehrung", "anzahl": 1, "bei": ["ZZ00NORD0002"]}]`, vorhandene Währungen, die nicht aus genau drei Großbuchstaben bestehen (`feld`: `papier.waehrung`, `bankkonto.waehrung`, `buchung.kurs_waehrung`, `buchung.waehrung_fw`, `bestand_bank.kurs_waehrung`; `bei`: höchstens fünf ISIN bzw. Endungen der Kontonummer, nie der Wert). Lotwise ändert sie nicht; der Kurslauf überspringt sie (`lauf.meldung.waehrung_ungueltig`: Felder).

`positionen` nur mit `stichtag`. `status`: `ok`, `hinweis`, `abweichung`, `quittiert`; `ursache` U1 bis U6 (Bedeutung in `abgleich/bank.py`, `_text`).

Recht im Bestand (Anrecht, Bezugsrecht) gilt als durchlaufend, wenn beim Stammpapier eine Wahldividende, ein Bezug oder eine Abspaltung bis 120 Tage vor oder 90 Tage nach dem Stichtag gebucht ist. Fragen aus dem Abgleich (`bestand_abweichung`, `eingang_ohne_beleg`): je Depot und Papier höchstens EINE offene Frage, zur frühesten Abweichung. Spätere Stichtage gehören dazu, solange sie sich aus derselben Ursache erklären könnten (gleiche Ursache und gleiche Stückdifferenz, beim Split gleiches Verhältnis). `daten` der Frage: `{"stichtag": "2019-03-31", "ursache": "U3", "bank": 15.0, "app": 10.0, "stichtage": ["2019-03-31", …], "anzahl": 31, "von": "2019-03-31", "bis": "2026-09-30", "vorschlag": {…}}`; der Text endet bei mehreren mit „Betrifft 31 Stichtage, 31.03.2019 bis 30.09.2026.“ `quittieren` quittiert alle genannten Stichtage. Nach der Antwort wird neu gerechnet; bleibt eine Abweichung anderer Ursache, kommt die nächste Frage. `pruefpunkt_id` in den Positionen zeigt an jedem genannten Stichtag auf diese eine Frage. Ebenso `kurs_unplausibel`/`quelle_pruefen`: EINE offene Frage je Papier, `daten` mit `stichtag`, `stichtage`, `anzahl`, `von`, `bis`; `kurs_ok` und `sperren` gelten für alle genannten Stichtage. `handkurs` mit `werte: {"bankkurse": true}` nimmt an allen genannten Stichtagen den Kurs aus dem Bankbericht als Handkurs (Vorschlag „Bankkurse nehmen“) und setzt die Kurse der Quelle dazwischen je Zeitraum auf Bankniveau, damit der Verlauf nicht springt: Faktor = Quelle ÷ Bank an jedem genannten Stichtag, 1 an jedem anderen Stichtag mit Bankkurs und am letzten Kurs der Quelle; vor dem ersten genannten Stichtag dessen Faktor, dazwischen linear nach Kalendertagen, liegt eine gebuchte Kapitalmaßnahme des Papiers (Bezug, Abspaltung, Sach- oder Wahldividende) dazwischen, als Stufe an ihrem Tag; `kurs.status = "korrigiert"`, `grund` `faktor_bank`, Rohwert bleibt; dazu die Vorschläge „Kurs der Quelle ist richtig“ (`kurs_ok`) und „sperren“. Weicht die Kursquelle über mindestens drei Stichtage in Folge um denselben Faktor ab (Streuung höchstens 0,5 %, z. B. Yahoo rechnet ein Bezugsrecht zurück), setzt die App die Kurse der Quelle in diesem Zeitraum auf Bankniveau (`kurs.status = "korrigiert"`, Rohwert bleibt) und zeigt im Abgleich statt einer Frage `status: "hinweis"` mit `grund` „Kursquelle um Faktor … zurückgerechnet (z. B. Bezugsrecht): Kurse auf Bankniveau gesetzt“.

## 10. Einstellungen

### `GET /api/einstellungen`
`{"einstellungen": {"verbrauchsfolge": "fifo"}}`.

### `PUT /api/einstellungen`
`{"einstellungen": {"verbrauchsfolge": "lifo"}}` → `{"einstellungen": {...}, "datenstand": 4724}`. Erlaubt: `fifo`, `lifo`, `anteilig`. Wirkt rückwirkend auf alle Verkäufe; zurück auf `fifo` ergibt genau den alten Stand.

## 11. Export

### `GET /api/export/{format}`
`pp-depot.csv`, `pp-konto.csv`, `wealthfolio.csv`, `lotwise.csv` (`?sprache=de|en`, Format in Abschnitt 11a), `gesamt.zip`, `belege.zip`. Datei mit `Content-Disposition: attachment`. Passen die Belege nicht in ein ZIP, das sich wieder einspielen lässt (höchstens 45 MiB und 1.900 Dateien je Teil), nennt `GET /api/export/belege` → `{"teile": 3}` die Zahl der Teile; `belege.zip?teil=1` bis `teil=3` liefert sie (`belege-teil-1-von-3.zip`), ohne `teil` dann 422 (`felder.teil`). Spalten und Zuordnung: `ausgabe/export_*.py`. `gesamt.zip`: ZIP mit `lotwise-gesamt.json` `{"format": "lotwise-gesamt", "schema_version": 3, "datenstand": 4724, "folge": "fifo", "tabellen": [{"name": "buchung", "zeilen": 131}, …]}` und je Tabelle `<name>.jsonl` (erste Zeile die Spalten, danach je Zeile eine JSON-Liste), zeilenweise geschrieben. Bei anderer Verbrauchsfolge als FIFO nennt der Dateiname sie (`pp-depot-lifo.csv`; nicht bei `lotwise.csv`, die Stück in der Stückelung am Tag führt, und nicht bei `gesamt.zip`, der Kopf hat `folge`). PP- und Wealthfolio-Exporte tragen in der Notiz die Kennung `[lotwise folge=… art=… unterart=… eq=… stz=… einheit=… offen]`.

## 11a. Import von Dateien
Formate (`format`): `lotwise`, `pp-depot`, `pp-konto`, `wealthfolio` (CSV, als Stapel), `gesamt` (ZIP aus `GET /api/export/gesamt.zip`), `belege` (ZIP der Belege). Ohne `format` erkennt der Server es (ZIP mit `lotwise-gesamt.json` = Gesamtexport, jedes andere ZIP = Belege, sonst CSV an den Spalten). Grundregel: eine Datei wird nie geraten; was nicht eindeutig ist, wird Frage oder `nicht_lesbar`; jede Datenzeile hat genau ein Ergebnis. Leser: `einlesen/datei_*.py`, Ablauf `einlesen/stapel.py`; Anleitung, Lotwise-CSV und Verluste je Format in `docs/import.md`. Vorlage der Lotwise-CSV: `GET /api/import/vorlage.csv?sprache=de|en`.

### `POST /api/import?vorschau=1`
multipart: `datei` (eine Datei), `format` (optional), `optionen` (optional, JSON: Antworten auf `fragen`). Speichert nichts. Je Zeile ein Ergebnis:
```json
{"format": "pp-depot", "sha256": "3f9c…", "schon_importiert": null,
 "zeilen": [
  {"nr": 2, "ergebnis": "neu", "buchung": {"art": "kauf", "isin": "ZZ00WELT0001", "datum": "2016-02-10", "stueck": 40, "netto": 1657.9, "depot": "eigen"}, "hinweise": [], "treffer": []},
  {"nr": 3, "ergebnis": "schon_gebucht", "buchung": {"…": "…"}, "treffer": [{"buchung_id": 7, "stufe": "passt", "mit_beleg": true, "depot": "eigen", "…": "…"}]},
  {"nr": 4, "ergebnis": "doppelt_verdacht", "buchung": {"…": "…"}, "treffer": [{"buchung_id": 4, "stufe": "betrag", "…": "…"}]},
  {"nr": 5, "ergebnis": "doppelt_verdacht", "buchung": {"…": "…"}, "treffer": [{"zeile": 3, "stufe": "gleich", "grund": "gleiche Zeile in derselben Datei"}]},
  {"nr": 6, "ergebnis": "nicht_lesbar", "grund": "Spalte Wert: „1.080“ ist mehrdeutig (Tausenderpunkt oder Dezimaltrenner?)", "spalte": "Wert", "roh": "2026-03-02;…"},
  {"nr": 7, "ergebnis": "neu", "buchung": {"art": "einlieferung", "…": "…"}, "hinweise": ["Abspaltung kommt als Einlieferung (Mutterpapier und Steuer fehlen im Format)"]},
  {"nr": 8, "ergebnis": "papier_unbekannt", "buchung": {"…": "…"}, "vorschlag": {"isin": "ZZ00NEUE0012", "name": "…", "waehrung": "EUR", "kursquelle": "bank", "symbol": null, "…": "…"}, "vorschlaege": [{"isin": "ZZ00NEUE0012", "…": "…"}]},
  {"nr": 9, "ergebnis": "uebersprungen", "grund": "kein Wertpapiervorgang", "roh": "…"}],
 "summen": {"neu": 2, "schon_gebucht": 1, "doppelt_verdacht": 2, "nicht_lesbar": 1, "papier_unbekannt": 1, "uebersprungen": 1},
 "ueberverkauf": null, "verloren": ["Ex-Tag", "…"],
 "fragen": [{"frage": "dezimal", "text": "Zahlen wie 1.080: …", "beispiel": "1.080",
             "antworten": [{"wert": "komma", "text": "…"}, {"wert": "punkt", "text": "…"}]}],
 "datenstand": 4724}
```
- `nr`: Zeile der Datei (wie in Excel, Kopfzeile = 1).
- `ergebnis`: `neu`, `schon_gebucht` (genau gleich: Depot, Papier, Tag, Art, Stück und Betrag auf den Cent; jede Buchung höchstens einmal), `doppelt_verdacht` (Ähnliches, auch in einem anderen Depot, bei stornierten Buchungen oder eine gleiche Zeile der Datei), `nicht_lesbar` (mit `grund`, `spalte`, `roh`), `papier_unbekannt`, `uebersprungen` (lesbar, aber bewusst nicht übernommen: Kontoseite eines Kaufs, Status VOID/DRAFT, Zeile mit `#` vorn, Beispielzeile der Vorlage). Wählbar sind `neu`, `schon_gebucht` (nur ausdrücklich; nicht, wenn die Zeile aus dieser Datei schon in ihren Stapel übernommen ist: Hinweis „aus dieser Datei schon übernommen“), `doppelt_verdacht` und `papier_unbekannt`; vorgewählt ist nur `neu`. `betrag_kurs` wirkt nur bis 1 % Abweichung.
- Einzahlung und Auszahlung (`einzahlung`, `auszahlung`): `buchung` ist `{art, datum, betrag, waehrung, bankkonto: Name, notiz?}` (ein neues Bankkonto steht in `hinweise`), `treffer` nennen statt `buchung_id` `kontobuchung` (Abschnitt 17) oder `bewegung` (Zeile eines Kontoauszugs); `stufe` dort `passt`, `aehnlich`, `storniert` (außer Kraft) oder `nicht_im_auszug` (ohne Nummer).
- Grenzen: höchstens 50 neue Bankkonten und 50 neue Depots je Datei, höchstens 200 Bankkonten ohne Nummer je Konto. Darüber lehnen Vorschau und Übernahme die ganze Datei ab (422, der Text nennt die Zeile).
- `vorschlag`/`vorschlaege` an jeder Zeile mit neuem Papier (auch bei `doppelt_verdacht`; Abspaltung mit neuer Mutter: zwei): Stammdaten-Vorschlag, ohne Netz mit dem Namen aus der Datei.
- `treffer`: eigene, strengere Suche als bei Belegen, Felder wie in 1.3 plus `depot`. `stufe`: `passt`, `umtausch` (beim damaligen Papier vor einem Umtausch), `verbraucht` (passt genau, gehört aber schon zu einer früheren Zeile), `aehnlich`, `anderes_depot`, `storniert`, `andere_art`, `locker` (anderes Papier oder bis 40 Tage). Eine gleiche Zeile derselben Datei erscheint als `{"zeile": nr, "stufe": "gleich", "grund"}` ohne `buchung_id`: nie still zusammengelegt.
- `fragen`: Mehrdeutiges, das die Datei nicht selbst entscheidet: `dezimal` (`1.080`), `datum` (`03/04/2026`), `einheit` (Anleihe ohne Einheit, Kurs um 100), `waehrung` (Kurs ohne Währung bei Fremdwährungspapier oder mit Devisenkurs), `betrag_kurs` (Betrag passt nicht zu Stück × Kurs oder Kurs in Fremdwährung ohne Devisenkurs), `umtausch` (PP-Zeile vor einem Umtausch ohne passende Buchung). Betroffene Zeilen sind `nicht_lesbar`, bis die Antwort als `optionen` kommt: `{"dezimal": "komma"|"punkt", "datum": "tag_monat"|"monat_tag", "einheit": "prozent"|"stueck", "waehrung": "papier"|"eur", "betrag_kurs": "betrag"|"errechnet", "umtausch": "damalig"|"datei", "betraege": {"2": 812.40}}` (andere Werte 422). `gegenstand` nennt die erste betroffene Zeile laut Datei (`{nr, name?, datum?, stueck?, kurs?}`; bei `dezimal` und `datum` nur `nr`), `betroffen` alle in derselben Form (nicht bei `dezimal` und `datum`). `betrag_kurs` nennt dazu `zeilen: [{nr, betrag, errechnet}]` (`errechnet: null` ohne Devisenkurs; die Antwort `errechnet` gibt es nur, wenn es bei allen Zeilen geht); `betraege` ist der eigene Betrag je Zeile, höchstens 1 % neben Stück × Kurs, und geht der Antwort `betrag_kurs` vor. Dieselben `optionen` gehören zur Übernahme.
- `schon_importiert`: Stapel-ID, wenn genau diese Datei schon übernommen ist (dann ändert Übernehmen nichts).
- `ueberverkauf`: `[{nr, fehlend}]` für die Auswahl „alle neuen Zeilen“ (eine vorhandene Buchung, die erst dadurch überverkauft wäre: `nr: null` und `buchung_id`); sonst `null`. `verloren`: was das Format nicht kennt.
- PP nennt Stück in heutiger Stückelung und das heutige Papier: der Server rechnet über die Splits zurück; vor einem Umtausch zählt eine genau passende Buchung des damaligen Papiers als `schon_gebucht`, sonst kommt die Frage `umtausch`. Wealthfolio führt Stück in der Stückelung am Tag und Splits als eigene Zeilen.
- Gesamtexport: statt `zeilen` `{"format": "gesamt", "sha256", "schon_importiert": null, "tabellen": {"buchung": 131, …}, "schema_version": 1, "leer": true, "verloren": […], "datenstand"}` (aus dem Kopf; jeder Wert wird erst beim Einspielen geprüft). Was Lotwise selbst einmal gespeichert haben kann, hält das Einspielen nicht auf: Ein unmöglicher Tag (Form `JJJJ-MM-TT`) als Belegdatum, in den Kopfdaten eines Kontoauszugs oder als letzte Buchung wird leer, eine Bestandszeile mit unmöglichem Stichtag bleibt weg, ein Nullzeichen fällt aus dem Text; Währungen und Kennungen in alter Schreibweise bleiben stehen. `schema_version` ist die der Datei (ältere werden angehoben, neuere 422; Tabellen, die eine spätere Stufe anlegt, bleiben beim Anheben leer).
- ZIP der Belege: `{"format": "belege", "sha256", "schon_importiert": null, "dateien": 12, "neu": 3, "schon_vorhanden": 7, "anhaengen": 2, "datenstand"}`; `anhaengen` = bekannte Dokumente, deren Datei fehlt (nach einem Gesamtexport).

### `POST /api/import`
Große CSV-Dateien (über 128 KiB) und Gesamtexporte ordnet der Server nacheinander ein, auch über Konten hinweg; die Anfrage wartet solange. Durch einen Import kommen höchstens 30.000 Buchungen je Konto zusammen (ein Gesamtexport darf bis 50.000 haben), sonst 422 (`felder.datei`).

multipart: `datei`, `format`, `optionen`, `auswahl` (JSON-Liste der übernommenen `nr`, Standard: alle `neu`; leer ist 422), `datenstand` aus der Vorschau (Pflicht bei CSV), `papiere` (JSON `{nr: Vorschlag oder Liste von Vorschlägen}`, bestätigte neue Papiere; gilt je ISIN, Felder wie `POST /api/papiere`).
- CSV: Antwort 201 `{"stapel": Stapel, "buchungen": [140, 141], "kontobuchungen": [7], "datenstand": 4725}` (`buchungen`: alle des Stapels, `kontobuchungen`: seine Einzahlungen und Auszahlungen). Alles oder nichts; Überverkauf erst am Ende geprüft (409 `ueberverkauf`, je Eintrag `{buchung_id, fehlend, nr}`). Anderer `datenstand` als in der Vorschau: 409 `veraltet`. Nicht wählbare Zeile oder unbestätigtes Papier: 422 (`felder.auswahl` bzw. `felder.papiere`). Fehler einer Zeile: 422 mit `zeile`. Wird eine Zeile erst durch die bestätigten Papiere mehrdeutig (z. B. Währung eines neuen Papiers erst beim Übernehmen auf USD gesetzt), enthält die 422 zusätzlich `fragen` in derselben Form wie die Vorschau; die Oberfläche stellt sie und sendet mit den Antworten in `optionen` erneut. Steht die Währung schon durch Vorschlag oder Datei fest und ist nicht EUR, kommt die Frage `waehrung` bereits in der Vorschau. Ist die Datei schon ein Stapel, kommen weitere gewählte Zeilen in denselben Stapel (Rest später nachholen); dieselbe Anfrage zweimal (auch gleichzeitig) ergibt denselben Stapel und ändert nichts.
- Gesamtexport: nur in eine leere App (409 `nicht_leer`; zurückgenommene, leere Stapel zählen nicht), eine Transaktion; jeder Wert wird nach Spalte geprüft, im Verlauf (`korrektur`, `kontobuchung_verlauf`) auch jedes Feld nach Name und Typ, bei zusammengeführten Papieren ob Folgezeilen und Papiere zusammenpassen, danach Auswertung, Zuordnungen und offene Vorgänge einmal gerechnet (Fehler: 422, alles zurück). Antwort 201 `{"tabellen": {...}, "datenstand": …}`; `datenstand` danach größer als vorher und als im Export.
- ZIP der Belege: Antwort 201 wie `POST /api/dokumente` (`dateien`, `summen`, `datenstand`) plus `angehaengt` (Anzahl) und `nicht_angehaengt` (bekannte Dokumente, deren Datei weiter fehlt, weil sie wie ein Upload geprüft und nicht angenommen wurde; ihre Zeile steht als `abgewiesen` mit `grund`); eine wieder abgelegte Datei steht als `{"datei", "ergebnis": "schon_vorhanden", "dokument_id", "angehaengt": true}`. Aus dem ZIP zählt nur der Dateiname. Gelesen wird ohne Schreibsperre des Kontos, erst das Übernehmen am Ende nimmt sie; die Vorschau braucht sie nicht.

### Stapel
`{"id": 3, "format": "lotwise", "sha256": "3f9c…", "erstellt": "2026-12-16T11:00:00Z", "zurueckgenommen": null, "buchungen": 2, "aktiv": 2}`; `format` ist eines der CSV-Formate; `buchungen` und `aktiv` zählen Einzahlungen und Auszahlungen mit.

### `GET /api/import/stapel`
`{"stapel": [Stapel, ...], "anzahl": 1}`, neueste zuerst.

### `DELETE /api/import/stapel/{id}`
Anfrage `{"grund": "falsche Datei"}` (optional). Antwort 200 `{"stapel": {... "zurueckgenommen": "2026-12-16T11:05:00Z", "buchungen": 0}, "buchungen": [140, 141], "datenstand": 4726}`: stellt den Stand vor dem Stapel her; Einzahlungen und Auszahlungen des Stapels sind danach außer Kraft und bleiben mit Verlauf stehen; Bestätigungen durch Bestandsbericht oder Kontozeile und die Verbindung Bezugsrecht → Bezug, die die App von selbst angelegt hat, sind kein Hindernis und werden mit entfernt (die Kontozeile ist danach wieder offen); seine Buchungen mit Korrekturen und Prüfpunkten und die von ihm angelegten, sonst unbenutzten Papiere (mit automatisch geholten Kursen) und Depots werden gelöscht, der Stapel bleibt als zurückgenommen stehen (`buchungen` in der Antwort: die gelöschten IDs). Dieselbe Datei lässt sich danach wieder importieren. 409 `stapel_hindernisse` mit der Liste (verknüpft, korrigiert, ersetzt, Verweis einer anderen Buchung); 409 `ueberverkauf`, wenn spätere Verkäufe die Käufe des Stapels brauchen; 409 `schon_zurueckgenommen`.

### `GET /api/import/vorlage.csv?sprache=de|en`
Vorlage der Lotwise-CSV mit Erklärzeilen (`#`) und einer erfundenen Beispielzeile je Art (Notiz „Beispiel …“, werden nie importiert). UTF-8 mit BOM; deutsch `;` und Dezimalkomma, englisch `,` und Dezimalpunkt.

## 12. Status

### `GET /api/status`
Ohne Finanzdaten.
```json
{"zustand": "ok", "gruende": [], "version": "1.0.0", "quellcode": null,
 "versionspruefung": {"an": true, "fest": false, "neu": "1.1.0", "geprueft": "2026-12-15T22:15:03Z", "schalten": false}, "leseschutz": null, "schema_version": 3, "datenstand": 4724,
 "kurse": {"bis": "2026-12-15", "letzter_lauf": "2026-12-15T23:15:40Z", "ergebnis": "ok", "abgelehnt": false, "veraltet": 0, "gesperrt": 0},
 "devisen_stand": "2026-12-15",
 "pruefliste": {"offen": 3, "wartend": 1, "neu_24h": 1, "je_art": {"doppelt_verdacht": 1}, "von_selbst": {"depot": 1, "papier": 14}},
 "abgleich": {"letzter_stichtag": "2026-09-30", "abweichungen": 0,
              "je_depot": [{"depot_id": "eigen", "stichtag": "2026-09-30", "abweichungen": 0}]},
 "eingangsordner": {"letzter_lauf": "2026-12-16T09:59:00Z", "ergebnis": "ok", "abgewiesen": 2},
 "laeufe": [{"aufgabe": "kurse_tag", "start": "2026-12-15T23:15:00Z", "ende": "2026-12-15T23:15:40Z", "ergebnis": "ok"}],
 "meldungen": {"gestoert": 0, "wartend": 1, "unklar": 0, "ungelesen": 2,
   "kurse_tag": {"an": true, "grund": null, "bestaetigen": false}},
 "stoerungen": [{"konto": "2", "name": "lena", "eigen": false, "art": "neupruefung"}],
 "kontobewegungen": {"schritt": "erfassen", "fertig": 120, "gesamt": 525, "fehler": 0, "laeuft": true}}
```
`versionspruefung`: Einmal je Kurslauf liest der Zeitplan anonym die Tags des Images bei `ghcr.io` (`betrieb/version.py`). `neu`: neueste
veröffentlichte Version, wenn sie höher ist als `version`, sonst `null`; immer drei Zahlen. `an`: ob nachgesehen wird; `fest`: mit
`LOTWISE_VERSIONSPRUEFUNG=aus` abgeschaltet, der Schalter wirkt dann nicht; `geprueft`: letzter gelungener Abruf oder `null`; `schalten`: ob
dieses Konto Verwalter ist und umschalten darf. Lässt sich der Stand nicht lesen, ist das Ganze `null`.
`PUT /api/versionspruefung` mit `{"an": false}` (nur Verwalter, sonst 403 `verboten`) schaltet um und antwortet mit
`{"versionspruefung": {…}}`. Keine Route löst einen Abruf aus.
`eingangsordner.abgewiesen`: Dateien im Unterordner `abgewiesen` des Eingangs; fehlt, wenn dort keine liegen.
`leseschutz`: nur für Verwalter und nur, wenn der Kernel des Servers den Leser der PDFs nicht ganz abschotten kann (`lesen/sperren.py`):
`teilweise` (nur Landlock, kein seccomp) oder `fehlt` (beides fehlt), sonst `null`. Gelesen wird trotzdem; der Grund steht beim Start im Log.
`pruefliste.wartend`: wie viele der offenen Fragen sich von selbst lösen (`von_selbst` in `GET /api/pruefliste`). Die Oberfläche zählt überall `offen − wartend`.
`abgleich.je_depot`: je Depot der jüngste Stichtag eines Depotauszugs mit der Zahl seiner Abweichungen, derselbe Vergleich wie `GET /api/abgleich`.
Ein Depot ohne Depotauszug fehlt in der Liste: es ist nicht verglichen.
`stoerungen`: Konten, bei denen nach einem Update etwas offen ist; jeder sieht nur sein eigenes, der Verwalter alle, sonst `[]`. `art`:
`neupruefung` (Neuprüfung oder Nachtragen der Kontobewegungen gescheitert, das Konto bleibt benutzbar) oder `geschlossen` (Depot lässt
sich nicht öffnen oder umstellen). Der Eintrag verschwindet mit dem ersten gelungenen Versuch.
`kontobewegungen`: Fortschritt des Nachtragens der Kontobewegungen aus allen schon eingelesenen Kontoauszügen (nach dem Update
einmal je Konto, auch nach dem Wiedereinblenden eines Bankkontos mit vielen Auszügen), sonst `null`. `fertig` zählt die Auszüge,
deren Zeilen erfasst sind (oder die nichts liefern: nicht sicher gelesen, Bankkonto ausgeblendet); `fehler` die Auszüge, deren
Erfassen scheiterte. Ein Auszug, dessen Erfassen scheitert, wird in höchstens drei
Läufen wieder versucht und steht bis dahin in `fehlende_auszuege` (`GET /api/bankkonten`). Nach einem Lauf mit Fehlern bleibt der Eintrag mit `"laeuft": false` bis zum nächsten Lauf stehen. Die App
bleibt währenddessen benutzbar (Abschnitte von rund 2 s, dazwischen kommen Anfragen dran).
Danach folgt `"schritt": "nachlesen"`: die Dateien aller Kontoauszüge nicht ausgeblendeter Bankkonten werden einmal neu gelesen, um die
Texte und Gegenparteien privater Zeilen zu ergänzen (sonst ändert sich nichts, es entsteht keine Frage). `fertig` zählt dann die mit
dem heutigen Leser gelesenen Auszüge, `fehler` die, deren Datei sich nicht lesen ließ (höchstens drei Versuche je Datei). Der Lauf
arbeitet je Minute höchstens 45 s und setzt nach einem Neustart fort.
`meldungen`: nur Anzahlen (gestörte Meldewege, wartende und unklare Sendungen, ungelesene Meldungen); `null`, wenn der
Betreiber Meldungen abgeschaltet hat (`LOTWISE_MELDUNGEN=aus`). `kurse_tag`: ob das Konto Kurse tagsüber eingeschaltet hat, warum heute
nichts mehr kommt (`grund` wie in `GET /api/kurse-tag`) und ob es die Bedingungen bestätigen darf; `null`, wenn es sie hier nicht gibt. Abschnitt 18.

`kurse.abgelehnt`: die Kursquelle hat den letzten Kurslauf abgelehnt (HTTP 429). Kam dabei kein einziger Kurs an, ist `ergebnis` `fehler` und `gruende` enthält `kurse_tag`. Der Zeitplan versucht es nach 1, 2 und 4 Stunden noch einmal, danach zum nächsten Termin; andere gescheiterte Tagesaufgaben nach 10, 20 und 40 Minuten.

### `GET /healthz`
200 `{"ok": true}`, wenn die Datenbank lesbar ist; sonst 503. Ohne Anmeldung erreichbar (nur intern).

## 13. Kernfunktionen für Server-Aufgaben (Python)
Was die Routen und Hintergrundarbeiten vom Kern benutzen.
- `db.oeffnen(pfad, migrationen=…)`, `db.schreibe(con, fn)`, `db.datenstand(con)`, `db.einstellung(con, schluessel, standard)`. `db.NACHBEWERTUNG`: Liste von `fn(con)`, die nach jedem Schreibvorgang in derselben Transaktion laufen. Ein Fehler darin rollt alles zurück und wird weitergereicht.
- `kern.ableitung.ableiten(con, kurs_eur, folge=None)` → `Ergebnis(tranchen, konto, hinweise, ueberverkauf, folge)`. `kurs_eur(papier_id, datum)` liefert EUR je Stück **heutiger** Stückelung (Prozent-Anleihen: je 1 € Nennwert) oder `None`.
- `kern.ableitung.bestand(con, depot_id, papier_id, stichtag)` → Millionstel in der Stückelung am Stichtag; `faktor(con, papier_id, datum)` → `Fraction`; `verteile(betrag_ct, gewichte)`.
- `kern.buchen.pruefe(con, buchung, kurs_eur=None)` → `Pruefung` (`.als_json()` = 1.3).
- `kern.buchen.anlegen(con, buchung, bezuege=(), *, kurs_eur=None, datenstand=None, ueberverkauf_pruefen=True)` → id. `bezuege`: `[{"dokument_id", "rolle"?, "extrakt_id"?, "position"?}]`. Einlesen ruft es mit `ueberverkauf_pruefen=False` je Datei auf und am Ende des Uploads `kein_neuer_ueberverkauf(con, vorher)` mit `vorher = ueberverkauf(con)` vom Anfang.
- `kern.buchen.korrigieren`, `ausser_kraft`, `ruecknehmen`, `papier_aendern(con, papier_id, felder, grund)`, `marktwert_festschreiben(con, kurs_eur)` (für den Kurslauf), `als_api(con, buchung_id)` (Buchung 1.1), `aus_api(con, buchung)`, `papier_id(con, kennung)`.
- `kern.buchen.Fehler` mit Unterklassen `Ungueltig`, `Regelverstoss`, `Konflikt`, `NichtGefunden`; `.status`, `.als_json()` ergeben genau das Fehlerformat.
- `kern.kandidaten.suche(con, buchung_zeile, gegen="hand"|"alle")`, `locker(con, buchung_zeile)`, `entscheide(treffer)` → `verknuepfen` | `pruefen` | `neu`. Zeilen mit Spaltennamen der Tabelle `buchung` (`aus_api` liefert sie).
- `kern.buchen.anlegen_stapel(con, format, sha256, buchungen, *, kurs_eur=None)` → Stapel-ID (dieselbe Datei: vorhandene ID); Fehler tragen `daten["zeile"]` (ab 1). `stapel_zuruecknehmen(con, stapel_id, grund)` → Buchungs-IDs; Hindernisse als Konflikt.
- `kern.verknuepfen.verknuepfen(con, buchung_id, dokument_id, werte, rolle="haupt", *, weitere_hand=(), extrakt_id=None, position=None, grund="automatisch")`, `loesen(con, buchung_id, dokument_id, grund)`.
- `kern.regeln.REGELN`, `regeln_json()`.
- `vorrang.leser(konto)` (Kontext, gesetzt von `lesend`), `vorrang.warten(konto, rest)`: nur der Nachlauf wartender Belege im Hintergrund (Nachlauf, Zeitplan; `annahme.wartende(…, konto=…)`) wartet zwischen zwei Abschnitten, also ohne Sperre und Transaktion, solange Lese-Anfragen desselben Kontos laufen: je Abschnitt höchstens `vorrang.HOECHSTENS_S` (1,5 s), je Lauf höchstens `vorrang.GESAMT_S` (5 s). Wege unter der Schreibsperre (Anfragen, Sammelweg) warten nie.

## 14. Anmeldung und Konten: Schutz der Routen
Ändert die Regel „Ohne Anmeldung gibt es 403“ in Abschnitt 0.
- **Jede Route verlangt eine Anmeldung**, ausgenommen `GET /healthz` und alles unter `/anmeldung/` (Seiten) und `/api/anmeldung/` (API, auch OIDC-Rückruf). Diese Routen stehen in `web/routen_anmeldung.py`.
- Ohne Anmeldung: `/api/*` und jede Methode außer GET/HEAD → **401 ohne Inhalt**; Seitenaufrufe (GET/HEAD) → **303** mit `Location: /anmeldung/`. Lässt sich die Sitzung gerade nicht lesen (Speicher voll, Datei gesperrt), ist das kein „nicht angemeldet“: **503** mit `fehler` (`code` `intern`, `grund` `anmeldung_unlesbar`, `text` mit Hinweis), bei Seitenaufrufen derselbe Hinweis als Text; keine Umleitung, das Cookie bleibt. Die Oberfläche erkennt 401 an jedem `fetch` und bietet „neu anmelden“ an, Eingaben bleiben im Speicher.
- Pfade mit `..`, Rückstrich, NUL (auch kodiert) oder, außerhalb von `/api/` und unter `/api/anmeldung/`, einem Doppelpunkt: 400 ohne Inhalt.
- Lesende Aufrufe unter `/api/` (außer den Anmeldepfaden), die laut `Sec-Fetch-Site` eine andere Seite auslöst (`cross-site`, `same-site`): 403 ohne Inhalt. Lesezeichen, getippte Adressen und Programme ohne diese Kopfzeile gehen.
- Schreibende Aufrufe, auch auf den Anmeldepfaden: `Origin` gleich `LOTWISE_BASIS_URL`, ohne `Origin` `Sec-Fetch-Site: same-origin`, sonst 403 ohne Inhalt. Mit Inhalt nur `application/json` oder `multipart/form-data` (sonst 415); 1 MiB bzw. 50 MiB (413). Mehr als 50.000 Schlüssel und Werte in einer JSON-Anfrage: 400.
- Jedes Konto hat seine eigene Datenbank und seine eigenen Belege. Alle Routen der Abschnitte 1 bis 13 antworten nur mit Daten des angemeldeten Kontos; eine ID eines anderen Kontos verhält sich wie eine unbekannte (404, gleicher Text).
- `GET /api/depot`: `ETag` ist `"<datenstand>-<version>-<Kontokennung und Tag als Hash>"` (statt `"<datenstand>"`), dazu `Vary: Cookie`. So passt ein ETag nie zu einem anderen Konto im selben Browser.
- `GET /api/depot` und `GET /api/status` enthalten `"muster": true|false` (Musterdepot, erfunden); `GET /api/status` zusätzlich `"name": "Lotwise"` und `"entwicklung": true|false` (Entwicklungsschalter, nur an 127.0.0.1) und `"ki": true|false` (false: `LOTWISE_KI=aus`, die Einstellungen haben dann keinen Bereich „MCP“).
- `GET /healthz`: 200 `{"ok": true}`, wenn der Datenpfad les- und schreibbar und die Kontendatenbank (falls vorhanden) lesbar ist; sonst 503 `{"ok": false}`. Sagt nichts über einzelne Konten.

## 15. Konten und Anmeldung
Antworten dieses Abschnitts tragen kein `datenstand` (sie ändern kein Depot). Zeitpunkte in UTC mit `Z`. Konto-IDs sind ganze Zahlen und werden nie wiederverwendet; der Ordner eines Kontos ist `nutzer/<id>/`.

**Cookies** (alle `HttpOnly`, `SameSite=Lax`, `Path=/`, bei `https` in `LOTWISE_BASIS_URL` zusätzlich `Secure` und Präfix `__Host-`): `__Host-lotwise` bzw. `lotwise` = Sitzung (256 Bit Zufall, im Server nur SHA-256); `…-geraet` = Browser mit früherer erfolgreicher Anmeldung (eigene Bremse, 400 Tage ab der letzten Anmeldung; bleibt bei erneuter Anmeldung desselben Kontos gleich, je Konto die 20 zuletzt benutzten); `…-oidc` = Bindung einer laufenden SSO-Anmeldung (10 Minuten). Die Oberfläche liest keines davon. Der Server nimmt sie nur mit genau diesem Namen an.

**Fehler** zusätzlich zu Abschnitt 0: `anmeldung` 401 (Name/Passwort/Code falsch; bei unbekanntem Namen, gesperrtem Konto und falschem Passwort gleich), `bremse` 429 mit `warten` (Sekunden; Anmeldung: ab 5 Fehlversuchen je Name und Adresse, 20 je Adresse (dort hat jeder Name danach noch 3 Versuche am Tag, je Adresse einen alle 10 Sekunden), je Name über alle Adressen 100 und danach 30 je Stunde; bekannte Browser zählen nur für sich), `verboten` 403 (nur Verwalter). `konflikt`-Gründe: `schon_eingerichtet`, `nicht_eingerichtet`, `name_vergeben`, `lokal_aus`, `kein_sso_verwalter`, `letzter_zugang`, `letzter_verwalter`, `selbst`, `sso_vergeben`, `sso_nicht_erreichbar`, `kein_sso`, `hat_zugang`, `frische_anmeldung`, `veraltet`, `belegt`. Passwörter: 12 bis 1024 Zeichen, häufige und Wiederholungen werden mit 422 abgelehnt (`felder.passwort` bzw. `felder.neu`).

Schreibende Aufrufe unter `/api/anmeldung/` nehmen nur `application/json` bis 16 KiB (sonst 415/413, ohne den Inhalt zu lesen). Uploads (multipart) höchstens zwei zugleich je Konto, sonst 429 ohne Inhalt; über 10 MB nur einer zugleich auf dem ganzen Server (Oberfläche und KI-Zugang gemeinsam), sonst 429 mit `grund` `grosser_upload` und `Retry-After`. Belege liest der Server höchstens drei zugleich, davon höchstens zwei je Konto; weitere warten der Reihe nach. Trennt der Aufrufer vorher die Verbindung, endet das Lesen und nichts wird gespeichert. Stockt der Inhalt einer Anfrage 15 s oder braucht er zu lange, kommt 408 ohne Inhalt; ist der Datenträger voll, 507 `speicher_voll`. Jede 429 trägt `Retry-After` (Sekunden): Bremse, zu viele gleichzeitige Anmeldungen (höchstens zwei Rechnungen und acht Wartende). SSO-Starts und Einladungen haben keine Bremse.

Hinweise (`GET /api/konto`): `DELETE /api/konto/hinweise` bestätigt alle und antwortet `{"hinweise": []}`. Die Spur hält `"verlauf": [{"art", "durch", "zeit"}]` in `GET /api/konto` (neueste zuerst, je Art höchstens 50, nur echte Änderungen, über keine Route löschbar); `art`: `passwort_gesetzt`, `passwort_geaendert`, `passwort_zurueckgesetzt`, `sso_verknuepft`, `sso_geloest`, `einladung_erzeugt`, `einladung_eingeloest`, `gesperrt`, `entsperrt`; `durch`: `selbst`, `verwalter`, `container`, `einladung`, `automatisch`. Der SSO-Vorgang liegt im signierten Cookie `__Host-lotwise-oidc` (Path=/, ohne Domain, 10 Minuten; SSO ohne https nur auf localhost, dort `lotwise-oidc`). Einladungen verfallen, sobald das Konto ein Passwort oder SSO bekommt; `POST /api/anmeldung/oidc/start {"einladung"}` gibt dann 404.

### 15.1 Ohne Sitzung erreichbar (`/api/anmeldung/…`, schreibend nur mit passendem `Origin`)
| Route | Anfrage | Antwort |
|---|---|---|
| `GET /api/anmeldung/zustand` | – | `{"einrichtung": false, "lokal": true, "sso": {"name": "Authelia"} \| null, "https": true, "angemeldet": false, "quellcode": "https://…" \| null}` (`quellcode` aus `LOTWISE_QUELLCODE_URL`) |
| `GET /anmeldung/lizenz.txt` | – | Wortlaut der Lizenz (AGPL-3.0) als Text, ohne Anmeldung |
| `POST /api/anmeldung/einrichten` | `{"code", "name", "passwort"}` | `{"konto": {…15.3}, "ziel": "/"}` + Cookies; nur ohne Konten, Code aus dem Log |
| `POST /api/anmeldung/lokal` | `{"name", "passwort", "ziel"?}` | `{"ziel": "/…"}` + Cookies. `ziel` wird zu `/`, wenn es nicht die Oberfläche selbst ist (`/` oder `/index.html`, mit Abfrage und Anker) |
| `POST /api/anmeldung/abmelden` | – | `{"abgemeldet": true}`, Sitzung serverseitig gelöscht |
| `POST /api/anmeldung/oidc/start` | `{"ziel"?, "verknuepfen"?: true, "passwort"?, "einladung"?}` | `{"weiter": "<Adresse beim Anbieter>"}`; die Seite navigiert dorthin. Vor der Einrichtung 409 `nicht_eingerichtet`. `verknuepfen` nur mit Sitzung und, wenn das Konto ein Passwort hat, mit `passwort` (sonst 401); ohne Passwort nur bis 10 Minuten nach einer Anmeldung über SSO (sonst 409 `frische_anmeldung`). Eine neue Verknüpfung beendet beim Rücksprung alle anderen Sitzungen des Kontos. Unbekannte Einladung 404, Anbieter nicht erreichbar 409 `sso_nicht_erreichbar` (nach einem Ausfall 30 s lang sofort) |
| `GET /api/anmeldung/oidc/rueckruf` | vom Anbieter | 303 auf `ziel` oder auf `/anmeldung/?fehler=<grund>`: `kein_konto`, `gesperrt`, `sso_vergeben`, `state`, `browser`, `anbieter`, `einladung`, `abgemeldet`, `sso` (Technisches, Grund im Log) |

### 15.2 Eigenes Konto (Sitzung nötig) – Seite „Mein Konto“
| Route | Anfrage | Antwort |
|---|---|---|
| `GET /api/konto` | – | `{"konto": {…15.3}, "verknuepfungen": [{"id", "anbieter": "<issuer>", "angelegt"}], "hinweise": [{"id", "art": "sso_verknuepft"\|"passwort_zurueckgesetzt"\|"passwort_gesetzt", "zeit"}], "sitzungen": [{"id", "art": "passwort"\|"sso"\|"einrichtung", "geraet", "angelegt", "zuletzt", "aktuell"}], "lokal_aus": false}`. Hinweise nach der Anmeldung zeigen, bis sie bestätigt sind |
| `DELETE /api/konto/hinweise` | – | `{"hinweise": []}` (gelesen) |
| `PUT /api/konto/passwort` | `{"alt", "neu"}` (`alt` entfällt, wenn das Konto noch kein Passwort hat) | `{"konto", "ki_schluessel": 2}`; beendet alle anderen Sitzungen, aber keinen Zugangsschlüssel für KI-Programme (`ki_schluessel`: Zahl der gültigen). Das erste Passwort geht nur bis 10 Minuten nach einer Anmeldung über SSO (sonst 409 `frische_anmeldung`) und erzeugt den Hinweis `passwort_gesetzt`. Falsches `alt` 401, zu kurz 422 `felder.neu` |
| `DELETE /api/konto/sitzungen/{id}` | – | `{"sitzungen": [...]}`; fremde ID 404 |
| `DELETE /api/konto/sitzungen` | – | alle außer der aktuellen beenden; `{"sitzungen": [...]}` |
| `DELETE /api/konto/sso/{id}` | `{"passwort"?}` | `{"konto", "verknuepfungen"}`; eine Verknüpfung lösen; beendet alle anderen Sitzungen der Art `sso` dieses Kontos. Passwort wie beim Verknüpfen (401, 409 `frische_anmeldung`); die letzte Verknüpfung eines Kontos ohne Passwort 409 `letzter_zugang`; fremde ID 404 |
| SSO verknüpfen | – | `POST /api/anmeldung/oidc/start {"verknuepfen": true, "passwort": "…", "ziel": "/#konto"}`, dann zu `weiter` navigieren |

### 15.3 Verwaltung (nur Verwalter, sonst 403 `verboten`) – Seite „Konten“
Konto: `{"id": 2, "name": "Max", "verwalter": false, "gesperrt": false, "lokal": true, "sso": false, "einladung_offen": false, "angelegt": "…Z", "zuletzt": "…Z" | null}`. Verwalter sehen nie Depotdaten anderer Konten.

| Route | Anfrage | Antwort |
|---|---|---|
| `GET /api/konten` | – | `{"konten": [...], "anzahl": n, "lokal_aus": false, "proxy_fehlt": false}`; `proxy_fehlt`: diese Anfrage trägt `X-Forwarded-For`, kam aber von einer Adresse, die `LOTWISE_PROXY` nicht nennt (alle Nutzer zählen dann für die Bremse als eine Adresse). Jeder Eintrag von `LOTWISE_PROXY` gilt für einen Sprung in `X-Forwarded-For` |
| `POST /api/konten` | `{"name", "passwort"?, "verwalter"?}` (ohne Passwort: nur SSO über Einladung) | `{"konto"}`; Name doppelt (ohne Groß/Klein) 409 `name_vergeben`, Passwort unter 12 Zeichen 422 |
| `PUT /api/konten/{id}` | `{"gesperrt"?, "verwalter"?, "passwort"?}` | `{"konto"}`. Sperren und neues Passwort beenden sofort alle Sitzungen des Kontos; ein neues Passwort sieht der Inhaber als Hinweis. Sich selbst sperren, zurückstufen oder ein neues Passwort geben 409 `selbst` (das eigene Passwort nur über `PUT /api/konto/passwort`); der letzte entsperrte Verwalter bleibt (409 `letzter_verwalter`) |
| `POST /api/konten/{id}/einladung` | – | `{"einladung": {"link": "<BASIS>/anmeldung/#einladung=…", "gueltig_tage": 7}}`; Einmal-Link nur für Konten ohne Passwort und ohne SSO (sonst 409 `hat_zugang`), verknüpft beim ersten SSO das Konto (ersetzt einen älteren Link). Ohne SSO 409 `kein_sso` |
| `DELETE /api/konten/{id}` | `{"bestaetigung": "<Name des Kontos>"}` | `{"geloescht": id}`; Ordner wandert nach `geloescht/<id>-<Zeit>/`, nichts wird vernichtet. Falsche Bestätigung 422, sich selbst 409 `selbst` |
| `PUT /api/konten/einstellungen` | `{"lokal_aus": true}` | `{"lokal_aus": true}`; nur, wenn ein entsperrter Verwalter SSO verknüpft hat (sonst 409 `kein_sso_verwalter`). Fällt dieser weg, gilt die Anmeldung mit Passwort automatisch wieder. Im Container: `python -m lotwise konto lokal-an` |

## 16. Einlesen – Ergänzungen
- **Depot- und Kontonummern:** zugeordnet wird nach der vollen gedruckten Nummer (nur Ziffern, `depot.bank_nummern`, Einstellungen `depot_ignoriert` und `verrechnungskonten`); zwei Depots mit gleicher Endung bleiben getrennt. Nach außen (Prüfpunkte, `GET /api/dokumente/{id}`, auch in gelesenem Text) erscheint nur die Endung `…34`, in Logs gar nicht.
- **Prüfpunkt `unbekanntes_layout`, Unterart `neues_depot` bzw. `neues_konto`:** eine noch nicht zugeordnete Depotnummer bzw. ein Verrechnungskonto mit Wertpapierumsatz. `daten`: `{"nummer": "…01", "vorschlag": {"antwort": "depot_neu", "name": "Eigenes Depot"} | {"antwort": "depot_zu", "depot": "eigen"} | null}` (Konto: `"konto"` statt `"nummer"`). Zwei Fragen beantwortet Lotwise selbst, sobald alle Dateien einer Anfrage gelesen sind (auch schon offene, beim nächsten Durchgang): Gibt es noch kein Depot, legt es eines für die unbekannte Nummer mit den meisten Belegen an (bei Gleichstand die kleinste); nennen alle Belege mit einem Buchungskonto dasselbe Depot, gehört das Konto dorthin. Der Prüfpunkt hat dann `loesung: "von selbst"`, `daten.selbst` (Depot-ID) und `wieder_oeffenbar`; `wieder_oeffnen` gibt die Nummer wieder frei (mit einem Depot auch die ihm von selbst zugeordneten Konten), die Frage kommt neu. Nennt später ein Beleg zu einem von selbst zugeordneten Konto ein anderes Depot, nimmt Lotwise die Zuordnung zurück und fragt (nicht, wenn an den Buchungen von Hand gearbeitet wurde); das erste Depot bleibt. Was so oder unter Einstellungen aufgehoben wurde, ordnet Lotwise nicht wieder von selbst zu. Antworten: `depot_neu` (`werte: {"name": "…"}`, optional) legt ein Depot an, `depot_zu` (`werte: {"depot": "eigen"}`) ordnet zu (Nachfolger), `ignorieren`; die Antwort gilt künftig ohne Frage. Belege eines ignorierten Depots oder Kontos enden als `ohne_buchungsinhalt` mit `dokument.grund` „Depot ignoriert“ bzw. „Konto ignoriert“. Wartende Belege laufen nach der Antwort von selbst weiter.
- **`offen`** in der Ergebniszeile eines Kontoauszugs (`POST /api/dokumente`): Zahl der Umsätze, die noch auf ihren Beleg warten (Ergebnis dann `bestaetigt`, Dokument `gelesen`). Nach 14 Tagen ohne Partner: Prüfpunkt `beleg_fehlt`.
- **Lesefehler** (Zeitlimit, Speicher, Absturz im Kindprozess): Dokument wird gespeichert mit `zustand: "fehler"` und `grund`, Ergebnis `pruefliste` mit Prüfpunkt `unbekanntes_layout`, Unterart `fehler`. „Neu lesen“ ist möglich.
- **`POST /api/dokumente/{id}/neu_lesen`** (ohne Inhalt): liest die Datei erneut. Antwort 200 `{"dokument": {...}, "geaendert": false, "extrakt_id": null, "buchungen": [], "pruefpunkte": [], "datenstand": n}`. Gleicher Extrakt: nichts ändert sich. Sonst neue Extrakt-Zeile (`extrakt_id`); ein noch nicht gebuchter Beleg wird neu entschieden (`buchungen`, `pruefpunkte`); ändern sich Belegfelder einer gebuchten Buchung, entsteht `rechenprobe`/`neu_gelesen` mit `daten.aenderungen: [{feld, alt, neu}]`, nie stilles Umbuchen. Höchstens zwei zugleich je Konto (in Arbeit und wartend) und sechs auf dem ganzen Server, `beleg_neu_lesen` des KI-Zugangs mitgezählt: darüber sofort 429 `bremse` mit `grund` `neu_lesen` und `Retry-After`. Antworten dort: `beleg_stimmt` (neue Werte als Korrektur), `korrigieren` (`werte: {"buchung": {...}}`), `ignorieren`.
- Weitere Unterarten des Einlesens: `doppelt_verdacht`/`kandidat`, `locker`, `fassung`, `neuabrechnung` (wartet auf das Storno); `eingang_ohne_beleg`/`storno_ohne_original` (wartet, erledigt sich nur durch Buchen des Stornos), `teilstorno`; `bestand_abweichung`/`ueberverkauf` (wartet auf den Kauf); `rechenprobe`/`devisenkurs_fehlt` (wartet auf den EZB-Kurs); `kapitalmassnahme`/`konto` (Vorschlag in `daten.vorschlag`), `ankuendigung`.
- **Zuordnungen (Einstellungen):** `GET /api/einlesen/zuordnungen` → `{"zuordnungen": [{"id": "depot:3f9c0a1b2c4d", "art": "depot"|"konto", "nummer": "…01", "ziel": "eigen"|null}], "anzahl": n}` (`ziel: null` = ignoriert; die `id` ist ein Hash, nie die Nummer). `DELETE /api/einlesen/zuordnungen/{id}` nimmt ein „Ignorieren“ zurück: Die Nummer ist wieder unbekannt, betroffene Belege werden neu entschieden, die Frage kommt wieder. Antwort 200 `{"dokumente": [ids], "datenstand": n}`; eine Zuordnung zu einem Depot: 409 `zugeordnet`; unbekannt: 404.
- **Mehrere Belege in einer Datei:** `belegart: "mehrere"`; es wird nichts gebucht und nichts zugeordnet. Prüfpunkt `unbekanntes_layout`/`mehrere_belege` mit dem Text „Diese Datei enthält mehrere Belege. Bitte einzeln speichern und hochladen.“ Antworten `ein_beleg` („Das ist nur ein Beleg“: die Datei wird als ein Beleg gelesen und geht mit ihren Werten in die Prüfliste – Urteil `pruefen`, Grund „mehrere Belege vermutet: …“ mit dem, was doppelt gefunden wurde, z. B. „Belegnummer zweimal: … und …“, Nummern nur mit Endung; `so_buchen`/`beleg_stimmt` dort ohne `trotzdem` 409 `mehrere_belege` mit `merkmale: [Text, …]`, mit `trotzdem` steht der Hinweis im Verlauf), `erledigt` (die Einzeldateien sind hochgeladen) und `ignorieren`; die letzten beiden schließen das Dokument. Erkannt wird über Merkmale, die je Beleg einmal vorkommen, mit zwei verschiedenen Werten (Belegnummer, Ordernummer, Depotnummer im Kopf, Gutschrift- bzw. Belastungszeile, CorpID, Alter Saldo, IBAN im Auszugskopf, Referenznummer), über zwei verschiedene Titel (nur als eigene Zeile, nie im Fließtext) und über zwei Seiten mit Anschrift und Titel; gleiche Werte auf Folgeseiten zählen einmal. Im Zweifel „mehrere“.
- **Zusammenfassung nach Einzelabrechnungen:** Die gebuchten Einzelabrechnungen bestätigt sie (Position = Nummer der Teilausführung), den Rest bucht sie als eine Buchung, aber nur, wenn er in jedem Feld aufgeht (Stück, Kurswert, jede Gebühren- und Steuerzeile, Endbetrag, je Währung); sonst `doppelt_verdacht`/`zusammenfassung`. „weiterer“ entscheidet den Beleg neu ohne Kandidaten (Fassung, Zusammenfassung, Überverkauf gelten weiter).
- **Neu lesen eines Kontoauszugs:** Bezüge und Fragen folgen dem Umsatzschlüssel; was so nicht wiederzufinden ist (z. B. anderer Text), wird eins zu eins über Buchungstag, Valuta, Betrag und Währung zugeordnet. Bleibt es mehrdeutig, entsteht je neuer Position `unbekanntes_layout`/`derselbe_umsatz` (`daten`: `{"position": 2, "positionen_alt": [-1, -2]}`) mit den Antworten `ist_derselbe` (`werte: {"position_alt": -1}`, bei nur einem Kandidaten ohne `werte`) und `ist_neu` (wird wie ein neuer Umsatz behandelt); bis dahin bucht die Position nichts. Jeder alte Umsatz, der so übrig bleibt (auch neben `derselbe_umsatz`), wird `unbekanntes_layout`/`neu_gelesen` (`daten.position_alt`) mit den Antworten `faellt_weg` (setzt außer Kraft, was nur an ihm hing) und `bleibt`; `ist_derselbe` erledigt sie. Ein alter Umsatz lässt sich nur einmal verwenden (zugeordnet, fällt weg oder bleibt): sonst 409 `schon_verwendet`. Muster für die Oberfläche: `tests.muster.derselbe_umsatz.einrichten(con, belege_ordner)`. Kontonummern stehen in Schlüsseln (`GET /api/dokumente/{id}` → `schluessel`) nur als gesalzener Hash.
- **Storno eines Teils** (`eingang_ohne_beleg`/`storno_ohne_original` bzw. `teilstorno`): Antworten `gehoert_zu`, `teil_storniert`, `von_hand`, `ignorieren`. `gehoert_zu` (`{"buchung_id": 4}`) hebt die ganze Buchung auf und geht nur bei gleicher Stückzahl und gleichem Betrag (sonst 422). `teil_storniert` (`{"buchung_id": 4}`, bei einem zweiten Storno mit gleichem Datum, gleicher Stückzahl und gleichem Betrag auf dieselbe Buchung 409 `doppelt_verdacht` mit `dokument_id`, anrechnen nur mit `"trotzdem": true`) verringert die Buchung um genau die Werte des Stornos in jedem Feld (Stück, Brutto, Gebühren, Steuern, Netto …) als Korrektur mit Verlauf; der Stornobeleg bestätigt sie. Verringert wird, was Buchung und Storno beide haben (Stück und Netto in EUR Pflicht, sonst 422); was nur das Storno nennt (z. B. Fremdwährungsbeträge einer Handeingabe), bleibt leer und steht in der Notiz; was nur die Buchung hat, wird nicht geraten: 409 `storno_ohne_feld` mit `felder_offen`. Größer als die Buchung: 422.
- **Zusammenfassung, deren Teil schon in einer Handeingabe steckt:** keine Automatik, `doppelt_verdacht`/`zusammenfassung`; `gleich` auf diese Handeingabe bestätigt sie bei gleicher Stückzahl, `behalten` lässt ihre Werte stehen und legt den Beleg dazu, `weiterer` bucht die Zusammenfassung zusätzlich. `fassung` geht nur bei gleichen Buchungswerten (sonst 422); Fassungen zeigen immer auf das erste Dokument, ein Dokument mit Buchungsbezug wird nie Fassung.
- **`POST /api/pruefliste/wieder_oeffnen`** `{"ids": [3, 4]}`: öffnet ignorierte oder als erledigt markierte Prüfpunkte wieder (alles oder nichts). Das Ignorieren ist zurückgenommen (auch eines Depots, Kontos oder Papiers; eine einmal ignorierte Depot- oder Kontonummer ordnet Lotwise danach nie von selbst zu, auch nicht nach einem Gesamtexport), der Beleg wird neu entschieden wie beim ersten Einlesen; ignorieren und wieder öffnen ergibt denselben Inhalt bis auf den Verlauf. Antwort 200 `{"pruefpunkte": [Prüfpunkt, …], "datenstand": n}`. Schon offene werden übergangen. Schon über die Zuordnungen zurückgenommen (es gibt eine neue Frage): 409 `zurueckgenommen`. Ebenso `behalten`, `fassung_alt`, `prozent`, `je_stueck`, `waehrung_neu` und `waehrung_alt`. Was Lotwise von selbst getan hat, nimmt dieser Weg ebenso zurück: Ein Split oder eine Kontozeile ist danach außer Kraft, ein Depot oder Konto wieder frei, und die Frage steht wieder da. Braucht eine spätere Buchung die Stücke: 409 `ueberverkauf` mit `zuerst: [{"buchung_id", "art", "datum"}]`, den Buchungen, die zuerst zurückzunehmen sind; nichts geschieht. Ein von selbst angelegtes Papier: 409 `papier_angelegt`, es wird stattdessen zusammengeführt. `kurs_ok`, `sperren` und `handkurs` (auch mit `bankkurse`) stellen jeden Kurs genau so wieder her, wie er vor der Antwort war; haben sich die Kurse seither geändert: 409 `kurse_geaendert`, nichts geschieht; Antworten aus einer Fassung ohne diesen Rückweg: 409 `kein_rueckweg`, ebenso `waehrung_neu` ohne gespeicherte Währung davor und jede dieser Antworten, deren gespeicherte Angaben (Papier, Tag, Währung) fehlen oder unlesbar sind. Hat der Nutzer nach einer Währungsantwort noch über einen der Kurse entschieden, die ihre Rücknahme löschte: 409 `kurse_geaendert`, erst diese Antwort zurücknehmen. Lässt sich diese nicht mehr zurücknehmen, geht sie mit verloren, und die Antwort trägt `verworfen: true`. Jeder Prüfpunkt sagt mit `wieder_oeffenbar`, ob dieser Weg für seine Antwort in Frage kommt. Hat die Antwort zu einer Buchung oder Zuordnung geführt (jede andere Lösung): 409 `gebucht` – dann die Buchung korrigieren. Falsche `ids`: 400.
- **Verknüpfung lösen** (`DELETE /api/buchungen/{id}/belege/{dokument_id}` bzw. Kern `verknuepfen.loesen`): was Lotwise selbst bestätigt hat (Kontozeile, Bestandsbericht), wird mit gelöst und sucht danach neu. Hat der Mensch die Kontozeile selbst zugeordnet oder bestätigt ein anderer Beleg diese Buchung mit den Werten des zu lösenden, lehnt der Server ab, statt still umzubuchen: 409 `teil_einer_zusammenfassung` (die Buchung ist Teil einer schon gebuchten Zusammenfassung) bzw. `bestaetigt_durch` (z. B. ein Kontoumsatz), mit `dokument_id` des anderen Belegs und `buchungen` (bei der Zusammenfassung: ihre übrigen Buchungen). Reihenfolge: erst diese `buchungen` außer Kraft setzen, dann die Bestätigung des anderen Belegs lösen (geht immer), dann diesen Beleg. Dokument löschen (409 `dokument_gebucht`), Wieder öffnen (409 `gebucht`) und neu lesen (nur Frage) führen nicht zu diesem Zustand; Handeingabe außer Kraft setzen oder stornieren fällt als Lücke auf.
- **Gemeinsame Fragen** (`neues_depot`, `neues_konto`, `unbekanntes_papier`) sind erledigt, sobald entschieden ist, wonach sie fragen; was ein einzelner Beleg danach noch braucht, steht in seinen eigenen Fragen. Wieder offen nur über `wieder_oeffnen`. Dieselbe Bank- oder Kontonummer gehört nie zwei Depots: 409 `schon_zugeordnet` (`depot`).
- **Wartende Belege nach einer Antwort:** der Beleg der Frage läuft sofort, die übrigen danach in Abschnitten zu je 50 (je eine Transaktion); in der Anfrage höchstens etwa 2 s, der Rest im Hintergrund; nach einem Neustart setzt der Zeitplan (Aufgabe `wartende`, beim Start und jede Minute) fort, bis dahin gibt es für sie keine Lücken-Fragen. Ein Durchgang versucht jeden Beleg höchstens `annahme.VERSUCHE`-mal und hört auf, wenn ein Beleg nur zu einem früheren Stand zurückkehrt: Seine Fragen bleiben offen, im Protokoll steht `einlesen nachlauf_beendet` mit Zahlen, ohne Inhalte. `GET /api/status` → `belege.wartend`: Zahl dieser Belege (nicht die, die auf eine Antwort warten). Die Antwort nennt in `buchungen` nur, was der eigene Beleg gebucht hat; neu laden über `datenstand`.
- **Wartende Belege nach jedem anderen Schreibweg:** Ändert ein Schreibvorgang über die API Buchungen (anlegen, korrigieren, außer Kraft setzen, Import übernehmen oder zurücknehmen, Split), Papiere oder Kennungen, werden die wartenden Belege in derselben Transaktion vorgemerkt (`belege.wartend` gleich danach > 0, eine obere Grenze) und nach der Antwort im Hintergrund neu versucht (ein Nachlauf je Konto, wie oben). Ändert er nichts davon oder wartet nichts, geschieht nichts.
- **Zuordnung ändern:** `PUT /api/einlesen/zuordnungen/{id}` mit `{"ziel": "<depot-id>" | null, "trotzdem": false}` (null = ignorieren) hängt eine Depot- oder Kontonummer um; `DELETE /api/einlesen/zuordnungen/{id}` gibt eine zugeordnete Nummer wieder frei (die Frage kommt wieder; bei einer ignorierten wie bisher: Ignorieren zurücknehmen). Die Belege mit dieser Nummer werden neu entschieden: was das Einlesen daraus gebucht hat, wird außer Kraft gesetzt (Verlauf, Grund „Zuordnung der Nummer geändert“; in der Antwort schon geschehen) und danach im Hintergrund in Abschnitten im richtigen Depot neu gebucht (Fortschritt `belege.wartend` in `GET /api/status`). Antwort 200 `{"belege": n, "buchungen": m, "hindernisse": [], "datenstand": n}`. `?vorschau=1` (bei DELETE auch `&trotzdem=1`) ändert nichts und nennt `{"belege", "buchungen", "hindernisse", "vorschau": true}`. Hängen Folgen daran, 409 `zuordnung_hat_folgen` mit `hindernisse: [{"buchung_id": 7, "grund": "korrigiert" | "handeingabe" | "verkauf" | "verweis"}]` und `trotzdem_moeglich`: nur bei `handeingabe` (der Beleg wird von der Handeingabe gelöst, sie bleibt wie eingetragen; im neuen Depot entsteht dann eine Frage); bei `korrigiert` (Korrektur ginge verloren) und `verkauf` (ein Verkauf hätte keinen Bestand mehr) erst die Buchung ändern. Verweise des Nutzers auf diese Buchungen ziehen auf die neue Buchung desselben Belegs um (`einlesen/verweise.py`): ein Storno von Hand samt seinem Depot, ein Bezugsrecht mit `gehoert_zu`, eine Kontozeile eines anderen Belegs. Bis der Beleg wieder gebucht ist (Nummer frei oder ignoriert), zeigen sie auf die alte Buchung und wirken nicht. Hängt die alte Buchung an mehreren Belegen oder Zeilen, ist das Ziel nicht eindeutig: Hindernis `verweis` mit der verweisenden Buchung, auch mit `trotzdem` 409. Unbekanntes Depot als Ziel: 422; unbekannte `id`: 404; ohne `ziel`: 400.
- **Unsichtbarer Text** (weiß, winzig, außerhalb der Seite) wird nie gelesen. Urteil `pruefen` mit Grund „unsichtbarer Text“ nur, wenn er nach Belegwerten aussieht (Betrag, Datum, ISIN, Nummer ab 4 Ziffern, Stückzahl, Feldname einer Abrechnung); sonst steht am Extrakt nur `vermerke: ["unsichtbarer Text ohne Belegwerte (nicht gelesen)"]`. **Mehrere Belege** bei Erträgnisaufstellung, Steuerbescheinigung, Jahresdepotauszug und Kundenreporting nur bei harten Widersprüchen (zwei Depotnummern oder Stichtage im Titel, dazu eine buchende Belegart); ein Titel zählt nur als ganze Zeile.
- **Gesammelt neu lesen** (nach einer neuen Leserversion): `python -m lotwise neu-lesen --grund "unsichtbarer Text" [--probe]` liest je Konto alle Dokumente neu, deren Extrakt diesen Grund nennt („mehrere“ trifft auch als mehrere Belege erkannte Dateien); vom Nutzer ignorierte bleiben, offene Fragen, die nicht mehr entstehen, schließen sich, Antworten bleiben. Ausgabe nur Anzahlen; `--probe` zählt nur.
- **Zurück aus einer Sicherung** (nur bei gestopptem Dienst): `python -m lotwise wiederherstellen` zeigt je Konto die vorhandenen Stände, `python -m lotwise wiederherstellen <Kontonummer>|alle|anmeldung <Stand>|neueste` spielt einen zurück (Prüfung vorher, jetziger Stand nach `sicherung/<Ziel>/vor-wiederherstellung-<Zeit>/`). `datenstand` liegt danach über dem bisherigen, damit kein alter ETag passt; bei `anmeldung` gelten keine Sitzungen und Einmal-Links aus der Sicherung. `alle` lässt die Anmeldung stehen und nennt den Befehl für sie, wenn ihr Schema neuer ist als in der Sicherung desselben Stands (Rückweg auf eine ältere Version). Vor dem Umbau einer Schemastufe entsteht für jede der drei Datenbanken eine Kopie: `nutzer/<id>/sicherung/vor-migration-…sqlite` und `…/meldungen-vor-migration-…sqlite`, `<LOTWISE_PFAD>/sicherung/konten-vor-migration-…sqlite`; je Stufe bleiben die erste und die letzte. Sie stehen als Stände in der Liste, die der Meldungen als eigenes Ziel `meldungen-<Kontonummer>`; `neueste` meint nie eine von ihnen.
- **Depots:** `GET /api/depots` → `{"depots": [{"id": "eigen", "name": "Eigenes Depot", "nummern": ["…01"], "konten": ["…03"], "buchungen": 12}], "anzahl": n}` (alle Depots, auch ohne Buchung; Nummern gekürzt, `buchungen` = wirksame). `PUT /api/depots/{id}` `{"name": "…"}` (1 bis 80 Zeichen, sonst 422) → `{"depot": {...}, "datenstand": n}`. `DELETE /api/depots/{id}` nur für ein Depot ohne Nummern, Konten und Buchungen (auch außer Kraft gesetzte): sonst 409 `depot_mit_nummern`, `depot_mit_buchungen` bzw. `letztes_depot`; 200 `{"geloescht": "<id>", "datenstand": n}`.
- **Nicht erkannte Schreiben:** Beim Lesen entstehen für Dateien ohne erkannten Belegtyp nur Merkmale (`extrakt.schreiben`: `vorgang`, `massnahme`, `isin`; kein Text). Kündigt das Schreiben eine Kapitalmaßnahme an (ISIN mit Umtausch, Split, Bezugsrecht, Abspaltung, Fusion): Frage `kapitalmassnahme`/`ankuendigung` wie bei einer erkannten Ankündigung. Nennt der Dateiname eine Schriftstückart (Serienbrief, Individualkorrespondenz, Vertragsunterlagen, Datenaktualisierung, Kontoeröffnungsunterlagen, Transaktionsprotokoll …) UND zeigt der Text keinen Vorgang (Kennung mit Stück, Kurs, Ausführung oder Valuta; Gutschrift/Belastung eines Betrags): von selbst abgelegt, `belegart: "schreiben"`, Zustand `ignoriert`, Grund „ohne Buchungsinhalt“. Sonst die Frage `unbekanntes_layout`/`unbekannt` mit der zusätzlichen Antwort `ablegen` (Zustand `ignoriert`, Grund „abgelegt (ohne Buchungsinhalt)“). Gesammelt: `POST /api/pruefliste/ablegen` `{"ids": [...]}` (1 bis 200) → `{"ergebnisse": [{"id": 5, "ok": true}], "datenstand": …}`, Wiederholen `schon: true`. Abgelegte Dateien bleiben in `GET /api/dokumente`; `POST /api/pruefliste/wieder_oeffnen` nimmt das Ablegen zurück. Schon offene Fragen dazu liest die Neuprüfung einmal neu.
- **Erstattungen ohne Papierangabe** (keine ISIN, WKN oder Belegnummer im Text, z. B. Erstattung ausländischer Quellensteuer zu einer Referenznummer) bei mehr als einem Depot: EINE gemeinsame Frage `eingang_ohne_beleg`/`ohne_papier`, Text „16 Erstattungen ohne Papierangabe: welches Depot?“, `daten`: `{"zeilen": [{"dokument_id": 812, "position": 3, "umsatz": {…}, "text": "…"}], "anzahl": 16}` (Einzelansicht). Antworten: `depot_zu` mit `{"depot": "eigen"}` für alle oder mit `{"depot": "eigen", "zeilen": [[812, 3], …]}` nur für diese (die Frage bleibt dann mit den übrigen offen); `ignorieren` für alle (je Zeile sichtbar als `ignoriertes_depot`, `verworfen`). Die Zeilen werden sofort gebucht; geraten wird nie. Spätere Zeilen ohne Papier kommen in eine neue Frage. Mit nur einem Depot wird wie bisher dort gebucht.
- **Neuprüfung nach einem Update:** Ändern sich Regeln, deren Ergebnis schon gebuchte Belege betrifft, zählt `REGELN_FASSUNG` hoch. Der Zeitplan prüft dann jedes Konto einmal im Hintergrund nach (vorher Sicherung `sicherung/vor-nachpruefung-…sqlite`, je Fassung genau eine, die letzten zwei Fassungen bleiben; unterbrochen: beim nächsten Lauf noch einmal, die erste Sicherung bleibt und `berichtigt`/`fragen_neu` zählen ab dem ersten Anlauf). Findet ein älteres Image eine höhere Fassung als seine eigene, schreibt es seine eigene hinein: Das nächste Update prüft dann wieder nach, auch was unter dem älteren Image dazukam (dafür entsteht eine neue Sicherung). Ein Beleg, bei dem dabei oder im Nachlauf ein unerwarteter Fehler auftritt, wird für sich gekennzeichnet (Zustand `fehler`, Grund „interner Fehler“, Frage `unbekanntes_layout`/`fehler`); alle anderen laufen weiter. „Neu lesen“ versucht ihn auch bei gleichem Inhalt erneut. Scheitert die Neuprüfung selbst, steht in `lauf` die Aufgabe `neupruefung` mit `fehler` (`zustand: "warnung"`, `gruende: ["neupruefung"]`), das Konto in `stoerungen`, und der Herzschlag meldet `down`; wiederholt wird nach 1, 2, 4 … Minuten (höchstens sechs Stunden Abstand), nach einem Neustart sofort. `GET /api/status` → `"nachpruefung": {"fassung": 2, "zeit": "2026-12-18T09:00:00Z", "berichtigt": 25, "fragen_neu": 3}` oder `null`, wenn nichts zu melden war. Hinweis in der App etwa: „Nach dem Update geprüft: 25 Buchungen berichtigt, 3 Fragen neu“; Verweis auf die Prüfliste (neue Fragen) und den Verlauf (Grund „Depot der Erstattung aus den Belegen berichtigt“).
- **Erstattungen auf dem Kontoauszug** (Steuererstattung zu einem Wertpapier, Quellensteuer-Erstattung) ohne gedruckte Depotnummer: das Depot kommt aus allen Belegen, auch noch nicht gebuchten: der Abrechnung „zu: WP<Belegnummer>“, sonst den Depots, in denen das Papier (ISIN oder WKN) auf Belegen oder in Buchungen vorkommt. Steht ein solcher Beleg in einem noch nicht zugeordneten Depot, wartet die Zeile (keine Frage, keine Lücke). Nur ignorierte Depots: die Zeile wird mit ignoriert (`eingang_ohne_beleg`/`ignoriertes_depot`, Status `verworfen`, Lösung `ignorieren`). Mehrere Depots: Frage `eingang_ohne_beleg`/`ohne_depot`; sie schließt sich von selbst, sobald es eindeutig ist. Ohne jeden Hinweis: das Depot des Kontos, wenn es nur eines gibt, sonst die Frage. Automatisch gebuchte Erstattungen, die der Nutzer nicht angefasst hat, folgen späteren Belegen: die alte Buchung wird außer Kraft gesetzt (Grund „Depot der Erstattung aus den Belegen berichtigt“) und im richtigen Depot neu gebucht. Von Hand geänderte bleiben.
- **Ohne Frage zugeordnet:** Fällige Wertpapiere ohne ISIN auf dem Konto bestätigen die eine schon aus einem Beleg gebuchte Rückzahlung im Depot mit gleichem Betrag (±5 Tage). Eine Belastung, die der Auszug einer Gutschrift desselben Papiers am selben Tag zuordnet (Vorschlag Steuer mit `zu_position`), wird als Steuer an diesem Papier gebucht. Eine Erstattung zu einem Papier in mehreren Depots gehört zum Depot, in dem das Papier am Tag (±3 Tage) verkauft wurde, wenn das genau eines ist. Angekündigte Kapitalmaßnahmen (`kapitalmassnahme`/`ankuendigung`) und „unechter Split“ schließen sich von selbst, sobald am Papier ein passender Vorgang gebucht ist (14 Tage vor bis 90 Tage nach dem Tag).
- **Teilausführungen auf dem Konto:** Mehrere Kauf- bzw. Verkaufszeilen desselben Auszugs mit gleicher Valuta und Kennung, deren Summe genau der Betrag eines Belegs für dieses Konto und diese Valuta ist, bestätigen gemeinsam diese eine Buchung (je Zeile ein Bezug `bestaetigung`); die Selbstkontrolle prüft dann die Summe statt jeder Zeile.
- **Lotwise-CSV ohne ISIN- und WKN-Spalte** wird angenommen, wenn alle Zeilen Kontobuchungen (Gebühr, Steuer) mit Betrag sind. **Doppelverdacht:** Kapitalrückzahlung und Dividende desselben Papiers am selben Tag gelten als zwei Vorgänge, wenn die vorhandene Buchung aus einem Beleg stammt (bei einer Handeingabe bleibt der Prüfpunkt: die Art kann vertippt sein).
- **Überverkauf beim Einlesen** (`bestand_abweichung`/`ueberverkauf`): EINE gemeinsame Frage je Depot und Papier, Schlüssel `bestand_abweichung:ueberverkauf:papier:<depot>:<papier_id>`, `papier_id` gesetzt, Text nennt das Papier („Verkauf von … ohne ausreichenden Bestand: fehlt ein Kauf, Eingang oder Split? … Betrifft 3 Belege.“), `daten`: `{"wartet": true, "depot": "eigen", "isin": "…", "belege": [12, 15, 19], "anzahl": 3}`; `dokument_id` ist der erste wartende Beleg. Die Belege werden nach jedem Schreibvorgang neu versucht; ist der fehlende Zugang oder Split da, buchen sie und die Frage erledigt sich von selbst. `ignorieren` ignoriert alle genannten Belege; `von_hand` bucht den fehlenden Zugang, danach laufen die Belege weiter.
- **Was Lotwise von selbst getan hat** (`einlesen/von_selbst.py`): An der erledigten Frage steht `selbst` `{"art", "depot" | "papier" | "buchung", "rueckweg"}`, für alle fünf Arten an derselben Stelle:

  | `art` | Was geschah | Rückweg | im KI-Zugang |
  |---|---|---|---|
  | `depot` | Depot angelegt, Nummer zugeordnet | `wieder_oeffnen` | `frage_wieder_oeffnen` |
  | `konto` | Verrechnungskonto einem Depot zugeordnet | `wieder_oeffnen` | `frage_wieder_oeffnen` |
  | `papier` | Papier angelegt | `zusammenfuehren` | `papier_zusammenfuehren` |
  | `split` | Split gebucht | `wieder_oeffnen` | `buchung_ausser_kraft` |
  | `kontozeile` | Zeile eines Kontoauszugs gebucht | `wieder_oeffnen` | `buchung_ausser_kraft` |

  Nach dem Rückweg steht die Frage wieder da, und Lotwise tut dasselbe nicht noch einmal von selbst. Zusammengeführte Papiere lassen sich trennen. Im KI-Zugang darf ein Schlüssel, der ändern darf, Papier, Split und Kontozeile immer zurücknehmen, Depot und Konto nur mit dem Recht für Schritte ohne Rückweg; sonst steht unter `rueckweg` `{"werkzeug": null, "hinweis": "Das Depot hat Lotwise von selbst zugeordnet; zurücknehmen kann es der Mensch in der Oberfläche oder ein Schlüssel mit dem Recht für Schritte ohne Rückweg."}`, und der Aufruf ergibt 409 `nur_oberflaeche` mit demselben Satz. Neu zuordnen verlangt immer das Recht, ebenso, eine Depot- oder Kontonummer zu ignorieren oder eine ignorierte wieder zu öffnen. In der Liste der Änderungen steht nach dem Einspielen eines Exports `zugang_id` 0 mit dem Namen von dort. Ändert sich eine Zuordnung, entsteht eine zurückgenommene Buchung zurückgenommen neu, beantwortete Fragen zu ihren Belegen stehen wieder da (`wieder_offen`), und eine von selbst getroffene Zuordnung, auf der Antworten, Korrekturen oder Rücknahmen beruhen, macht Lotwise nicht von selbst wieder zur Frage. `GET /api/status` zählt unter `pruefliste.von_selbst`, was noch gilt, die Antwort auf das Hochladen, was dabei geschah. `loesung` „von selbst“ ohne `selbst` heißt: Die Frage hat sich erledigt, oder es ist schon zurückgenommen. Mit den Depotauszügen einer geänderten Zuordnung geht auch der Split, der auf ihnen beruht, wenn zu seinem Papier sonst nichts gebucht ist, ebenso die Kontozeilen eines Kontos, das keinem Depot mehr gehört; stimmt die Zuordnung wieder, bucht Lotwise beides neu.
- **Reihenfolge im Nachlauf:** erstes Depot, Konten, Papiere, wartende Belege, Splits, zuletzt die Kontozeilen, wenn alle Belege entschieden sind. Das Ergebnis hängt darum nicht davon ab, was zuerst hochgeladen wurde.
- **Splits von selbst gebucht:** Nennt die Kursquelle Tag und Verhältnis und bestätigen die Depotauszüge genau das, bucht Lotwise den Split bei jedem Schreibvorgang ohne Frage (Haken `splits.selbst_buchen`). Bedingung in mindestens einem Depot: Der letzte Auszug davor stimmt mit Lotwise überein, der erste danach nennt genau das z/n-fache davon, und dazwischen gibt es zu dem Papier keinen Zugang, Abgang, Split oder Umtausch. Kein anderes Depot darf widersprechen; eines ohne Auszug danach zählt nicht. Eine Frage bleibt es immer bei einem Verhältnis nahe 1, bei einer offenen Frage zu Währung, Einheit oder „anderes Papier?“, bei einer anderen Maßnahme (Split, Umtausch, Abspaltung, Bezug, Wahl- oder Sachdividende) bis 10 Tage davor oder danach, bei einer offenen Frage zu einer Maßnahme oder einem Kauf oder Verkauf ohne Beleg im Zeitraum, bei Bruchstücken aus einem Verhältnis wie 3:2 oder 1:10, wenn der Nutzer die Abweichung schon beantwortet hat und wenn er denselben Split schon zurückgenommen hat. Die Frage ist dann `erledigt` mit `loesung: "selbst_gebucht"`; `splits` in `/api/depot` und `/api/papiere/{isin}` nennen `von_selbst` `{"frage_id", "davor", "danach", "dokument_id"}` (fehlt bei allen anderen). Zurück: `wieder_oeffnen` mit `frage_id` oder die Buchung zurücknehmen; beides stellt die Frage wieder her, und Lotwise bucht diesen Split nicht noch einmal von selbst.
- **Zu einem Split eine Frage:** Hat die Kursquelle schon nach dem Split gefragt, stellt der Abgleich keine zweite (gleiches Papier, gleiches Verhältnis, Tag zwischen den Auszügen, 10 Tage Spielraum); `pruefpunkt_id` in den Positionen zeigt dann auf die Splitfrage. Eine schon offene Bestandsfrage dazu schließt sich mit der Lösung `von selbst`. Verschiebt die Quelle den Tag um bis zu 5 Tage, fragt sie nicht noch einmal.
- **Splits aus dem Kurslauf gesammelt:** `GET /api/pruefliste/splits` → `{"splits": [{"id": 31, "isin": "ZZ00MUST0007", "name": "Muster AG", "datum": "2026-05-10", "verhaeltnis": "4:1", "passt": true, "depot": "eigen", "vorher": {"stichtag": "2026-03-31", "bank": 10.0, "app": 10.0, "status": "ok"}, "nachher": {"stichtag": "2026-06-30", "bank": 40.0, "app": 10.0, "status": "abweichung"}}], "anzahl": 7, "passend": 5}`. `passt` nur, wenn am letzten Stichtag vor dem Split der Bestand stimmt und am ersten danach die Bank genau im Verhältnis abweicht; ohne Bestandsbericht `passt: false`, `nachher: null`. `POST /api/pruefliste/splits` `{"ids": [31, 32]}` (1 bis 100) bucht die passenden in EINEM Schreibvorgang (je Eintrag ein Sicherungspunkt) → `{"ergebnisse": [{"id": 31, "ok": true, "buchungen": [812]}, {"id": 32, "ok": false, "fehler": {...}}], "datenstand": …}`; ein nicht passender Eintrag ergibt `ok: false` (422, Antwort `andere_art`), Wiederholen `schon: true`. Einzeln: `POST /api/pruefliste/{id}` mit `wie_vorschlag` wirkt genauso. Zwei Splits desselben Papiers: passt ein späterer erst, wenn ein früherer gebucht ist, steht bei ihm `"passt": false, "passt_nach": <ID des vorigen>` (sonst `passt_nach: null`); die Oberfläche hakt ihn mit an, `POST` bucht in Datumsfolge und rechnet den Abgleich nach jedem Split neu (Ergebnisse in der Reihenfolge der Anfrage). Ein Split für einen Tag ohne Bestand (in keinem Depot und laut letztem Bericht davor nicht) ist gegenstandslos: die Frage schließt sich von selbst (Lösung `gegenstandslos`) und öffnet sich wieder, wenn später ein Bestand über diesen Tag dazukommt. Ebenso vermerkt ist ein Split vor der ersten Buchung des Papiers: Ein älterer Kauf kann noch kommen. Danach rechnet der Abgleich neu; die Bestandsfrage zum Split erledigt sich. `GET /api/status` → `kurse.nachholen`: `{"mit_kurs": 12, "gesamt": 48, "laeuft": true}`, solange Kurse nachgeholt werden (`gesamt`: Papiere mit Bestand und Kursquelle Yahoo, dazu verkaufte Yahoo-Papiere ohne jeden Kurs, deren Historie einmalig bis 10 Tage nach dem letzten Abgang nachgeholt wird (nach den gehaltenen, höchstens drei Versuche, danach nie wieder); ein Papier nach drei erfolglosen Versuchen nicht mehr offen), sonst `null`. Nach dem ersten Import läuft der Kurslauf von selbst, sobald der Nachlauf fertig ist (Papiere ohne Kurs zuerst, bei mehr als 40 im Abstand von 10 Minuten weiter).
- **`POST /api/pruefliste/papiere`** (gesammelt anlegen, höchstens 25): ein Paket ist EIN Schreibvorgang mit einer Nachbewertung, je Eintrag ein Sicherungspunkt (ein fehlerhafter Eintrag hält die übrigen nicht auf). Wiederholen ist gefahrlos: ein schon mit „anlegen“ erledigter Eintrag, dessen Papier existiert, kommt als `{"id": 7, "ok": true, "schon": true}` zurück. Die wartenden Belege laufen danach im Hintergrund; je Konto läuft höchstens ein Nachlauf (weitere Anstöße merken nur vor), jeder Abschnitt hält die Schreibsperre höchstens rund 2 s, dazwischen kommen Anfragen dran. Fortschritt über `GET /api/status` → `belege.wartend`.
- **Papiere von selbst angelegt** (`einlesen/papier_selbst.py`): Nennt ein Beleg ISIN und Namen, legt Lotwise das unbekannte Papier an und bucht weiter. `unbekanntes_papier` bleibt bei: keiner gültigen ISIN, keinem Namen, Anrechten, Bezugs- und Teilrechten, Zwischengattungen und Dividenden in Stücken, einer WKN oder einem Namen, den schon ein anderes Papier trägt, einem Schreiben über eine Kapitalmaßnahme mit dieser und einer anderen ISIN, gleicher Stückzahl eines Papiers, das im selben Depotauszug fehlt, und nach einer Antwort oder deren Rücknahme. Offene Fragen, auf die das zutrifft, löst der nächste Nachlauf (`loesung`: „von selbst“, `daten.selbst`: `{"papier": <ISIN>}`). Im Verlauf steht es als Korrektur `kennung` am Papier. Der Kurslauf ergänzt Symbol, Art, Land und Branche, soweit eindeutig und leer (höchstens drei Versuche); erst nach allen Kursen, die Konten reihum, höchstens eine Minute, und beim ersten Netzfehler ist für diesen Lauf Schluss. Zu jedem gefundenen Symbol holt derselbe Lauf gleich danach die Kurse, innerhalb derselben Minute; reicht sie nicht für alle, holt der nächste den Rest.
- **`GET /api/pruefliste/papiere`** trägt je Papier zusätzlich `recht` (Anrecht oder Bezugsrecht laut Bankname) und `stammpapier` (ISIN eines eindeutig passenden vorhandenen Papiers oder null); den übrigen Vorschlag liefert `GET /api/papiere/{isin}`.
- **Zuordnungen** enthalten auch ignorierte Papiere (`art: "papier"`, `nummer` = ISIN); `DELETE` nimmt das Ignorieren zurück, die Frage `unbekanntes_papier` kommt wieder.
- **Lücke (`unbekanntes_layout`/`luecke`)** nennt im Text, was fehlt, und in `daten.grund`: `betrag` (Kontozeile mit einer Buchung verknüpft, Beträge passen nicht; `daten.buchung_id`), `ohne_buchung` (Kontozeile ohne Beleg und Buchung; Vorschlag „Buchung laut Zeile“ mit `werte_buchen`, an die Position gebunden), `abweichung` (gebuchte Werte decken den Beleg nicht), `ignoriert` (ohne passenden Grund beiseitegelegt), `ungebucht`. `ignorieren` an einer Lücke mit Position betrifft nur diese Zeile, nie den ganzen Auszug. `abweichung` nennt, was `so_buchen` tut: Mit `daten.ausser_kraft` (Buchungs-IDs) setzt es diese Buchungen über die Rücknahme wieder in Kraft (Antwort zusätzlich `wieder_in_kraft`: IDs; passen die Werte danach noch nicht zum Beleg, bleibt die Frage offen); 409 mit Satz, wenn das nicht geht (`doppelt_gebucht`, `ueberverkauf`, `stapel_zurueckgenommen` …). Mit `daten.bleibt` bleibt die geänderte Buchung, wie sie ist; `buchungen` und `korrekturen` sind leer.
- **Grundsatz:** Jeder gelesene Vorgang ist gebucht, zugeordnet, ausdrücklich ignoriert, eine offene Frage oder befristet wartend. Findet die Nachbewertung eine Lücke, entsteht `unbekanntes_layout`/`luecke` (Antworten wie `unbekanntes_layout`); ist die Lücke überholt, erledigt sich die Frage von selbst. Die Kontrolle vergleicht jede Buchung mit ihrem Beleg (Depot, Papier, Art, Datum, Stück, Beträge); ohne Korrektur oder bestätigte Abweichung ist ein Unterschied eine Lücke. Ein `teil` deckt nur seine Stückzahl, `ignorieren` nur die Frage und Position, für die es gegeben wurde. Ein Beleg in `pruefung` hat immer eine offene Frage; eine Antwort, die ihn nicht erledigt (z. B. `von_hand` mit anderen Werten), bleibt offen.
- **Weitere Unterarten:** `eingang_ohne_beleg`/`betrag` (Belegnummer passt, Betrag auf dem Konto weicht mehr als 1 % ab), `doppelt_verdacht`/`anderes_depot` (gleicher Vorgang als Handeingabe in einem anderen Depot; `gleich` dort 422, `weiterer` bucht), `rechenprobe`/`waehrung` (Betrag in einer Währung ohne Kurs). `gleich` auf eine schon aus einem Beleg gebuchte Buchung hängt den Beleg als Bestätigung an; auf einen Treffer `andere_art` übernimmt die Buchung die Art des Belegs.
- **Proben** (`extrakte[].proben`, `extrakt.daten.proben`): `{"name": "netto", "soll": "36.97", "ist": "36.99", "ok": false, "abweichung": "0.02", "toleranz": "0.01"}`. `soll` ist immer der errechnete Wert, sobald die Felder da sind; fehlt eines, ist `soll` (bzw. `ist`) `null`, `abweichung` fehlt und `fehlt` nennt das Feld (z. B. `"devisenkurs"`).
- **`so_buchen` und `beleg_stimmt`** buchen nur, wenn alle Proben aufgehen und kein Pflichtfeld fehlt. Sonst 409 `{"fehler": {"code": "konflikt", "grund": "probe_offen", "text": "…", "proben": [Probe, …], "fehlend": ["kurswert", …]}}` (`proben`: nur die nicht aufgehenden). Mit `werte: {"trotzdem": true}` wird bei nicht aufgehender Probe trotzdem gebucht, und zwar genau mit den Werten des Belegs; die Abweichung steht in der `notiz` der Buchung (als Korrektur im Verlauf) und in `daten.bestaetigte_proben` des Prüfpunkts (Verlauf des Dokuments). Fehlende Pflichtfelder (`fehlend` nicht leer) lassen sich auch mit `trotzdem` nicht übergehen (409 wie oben): dann `werte_buchen` bzw. `korrigieren`.
- **Ungültige Antworten** sind immer 4xx und ändern nichts. Prüfpunkte eines gelöschten Dokuments schließen sich (`verworfen`, Lösung „Dokument gelöscht“); gemeinsame Fragen (neues Depot, unbekanntes Papier) bleiben für andere Belege.
- **Eingangsordner:** `einlesen.ordner.lauf(con, eingang, belege, sperre=...)` liest und prüft außerhalb der Schreibsperre; nur das Übernehmen läuft unter `sperre`. Je Lauf höchstens 100 Dateien und zusammen 50 MiB, der Rest im nächsten. Ließ sich eine Datei nur gerade nicht prüfen (Zeit oder Speicher), bleibt sie liegen und wird höchstens dreimal versucht, auch über einen Neustart hinweg; alles andere Abgewiesene kommt sofort nach `abgewiesen/`. Höchstens zwei Kindprozesse gleichzeitig.

## 17. Kontobewegungen

Jede Zeile jedes Kontoauszugs ist eine Kontobewegung, einmal, auch wenn sie in mehreren Auszügen steht (Fundstellen).
Dieselbe Zeile erkennt sich an Bankkonto, Buchungstag, Valuta, Betrag und dem Saldo nach der Zeile (Alter Saldo plus Zeilen bis
dorthin); ist auch der am selben Tag gleich, zählt ihre Stelle in der Tagesfolge. Fehlt einem Auszug der Alte oder Neue Saldo oder
gehen sie mit den Zeilen nicht auf, liefert er keine Bewegungen, auch nach einer Bestätigung nicht, und steht als `unsicher` in
`luecken` (ohne Zeitraum in `fehlende_auszuege`). Erfasst
werden alle Bankkonten, auch ohne Depot; ein Bankkonto lässt sich ausblenden (seine Bewegungen samt eigener Angaben werden
gelöscht, die Auszüge bleiben). Kontobewegungen buchen nie; die Verbindung zu einer Buchung kommt aus den Belegbezügen. Ein
**Bankkonto ist Nummer und Währung**: unter einer Nummer führt die Bank je Währung ein eigenes Konto (eigene Auszüge, eigene
Nummerierung, eigene Saldenkette); Summen und Guthaben stehen immer je Währung. Die Zuordnung zum Depot hängt an der Nummer, alle
Währungskonten einer Nummer gehören also demselben Depot. Ein Auszug ohne gelesene Währung wird keinem Bankkonto zugeschlagen
(keine Bewegungen, nicht in der Kette), auch wenn unter der Nummer nur ein Währungskonto bekannt ist. Ein Bankkonto heißt nach
außen nur über seine Kennung (`konto:<interne Id>`, aus der Nummer nicht zu errechnen) und gekürzt („…03“ mit Währung), nie mit der vollen Nummer. IBAN in Texten (Land, Länge und Prüfziffer gültig oder ausdrücklich als IBAN bezeichnet) stehen in Antworten immer gekürzt („…1234“), auch Konto- und Depotnummern; Wertpapierkennungen bleiben.

### `GET /api/bewegungen`
Filter (alle optional, alle im Server): `konto` (Kennung, mehrere mit Komma), `depot` (Depot-ID: dessen Verrechnungskonten;
nur ohne `konto`), `von`, `bis` (Buchungstag), `q` (höchstens zehn Wörter, jedes muss passen; siehe unten), `min`, `max` (Betrag ohne Vorzeichen in Kontowährung), `richtung` (`ein` | `aus`),
`art` (mehrere mit Komma), `zustand` (`vorschlag`: Art nur vorgeschlagen; `ohne_buchung`: Wertpapierzeile ohne Buchung),
(`depot` umfasst alle Währungskonten seiner Verrechnungskonten)
`folge` (`neu` Vorgabe, `alt`), `ab` (Marke aus `weiter`), `je_seite` (Vorgabe 80, höchstens 500). Ohne `konto` und `depot`:
alle nicht ausgeblendeten Bankkonten. Ausgeblendete Bankkonten liefern nie etwas. Unbekannte Kennung: 404.
```json
{"bewegungen": [{"id": 812, "bankkonto": "konto:3", "konto": "…03", "buchungstag": "2026-03-13", "valuta": "2026-03-16",
   "betrag": -1030.51, "waehrung": "EUR", "betrag_eur": -1030.51, "saldo": 4457.15, "vorgang": "WERTPAPIER-KAUF", "vorgang_allgemein": null,
   "text": "WERTPAPIER-KAUF FIL/DEPOT-NR: …01 …", "gegenpartei": null, "bankkategorie": "kauf", "wertpapier": true,
   "art": "wertpapier", "art_quelle": "buchung", "bestaetigt_als": null, "zustand": "buchung",
   "fundstelle": {"dokument_id": 31, "position": 1, "seite": 1, "rechteck": [71.4, 242.0, 464.1, 251.0]}, "fundstellen": 2,
   "buchungen": [{"id": 77, "rolle": "bestaetigung", "beleg": 29}], "notiz": null}],
 "anzahl": 1240, "summen": [{"waehrung": "EUR", "ein": 15000.0, "aus": -12000.5, "summe": 2999.5, "anzahl": 1200}],
 "weiter": "2026-03-13.812"}
```
- `q`: Ein Wort passt, wenn es vorkommt (auch als Wortteil, ohne Groß- und Kleinschreibung, Umlaute gleich ae/oe/ue) in Vorgang, Text
  oder Gegenpartei, in der Notiz, in Name, ISIN oder WKN (auch früheren) eines Papiers der zugehörigen Buchungen oder im Dateinamen der
  Abrechnung dazu (nicht des Kontoauszugs). Es passt auch als **Betrag** in Kontowährung (`12,50`, `12,5`, `12.50`, `1.234,56`, `1.234`, mit
  oder ohne `€`; nur mit Vorzeichen zählt die Richtung) und als **Buchungstag** (`03.11.2025`, `03.11.25`, `3.11.` in jedem Jahr,
  `11.2025`, `2025`). Kann ein Wort mehreres sein, reicht eines davon. Gilt gleich für Liste, Summen, Monate und CSV.
- `betrag`, `saldo` in Kontowährung (Saldo nach dieser Zeile laut ihrem ersten Auszug), `betrag_eur` mit dem EZB-Kurs des
  Buchungstags (`null`, solange er fehlt; der Kurslauf holt die Kurse auch für die Währungen der Bankkonten und trägt die Beträge nach). `wertpapier`: Zeile mit Depotbezug; sonst eine private Zeile.
- `vorgang_allgemein`: allgemeine Bezeichnung („Zahlung“, „Übertrag“, „Umsatz“ …), die bei „Beträge verbergen“ statt `vorgang`
  erscheint; `null` nur, wenn die Zeile sicher als Wertpapier- oder Bankvorgang erkannt ist (sonst kann der Vorgang der Anfang
  eines privaten Verwendungszwecks sein). Wege nach außen (KI-Zugang, Meldungen) bekommen nur diese.
- `zustand`: `buchung` (mit einer Buchung verbunden), `frage` (offene Frage zu dieser Zeile), `ohne_buchung` (Wertpapierzeile
  ohne Buchung und ohne Frage), `null` bei privaten Zeilen.
- `fundstelle`: der erste Auszug mit Seite und Rechteck der Zeile (für die Belegansicht); `fundstellen`: Zahl der Auszüge.
- `buchungen[].beleg`: Dokument-Id der Abrechnung zu dieser Buchung (nie ein Kontoauszug); `null`, wenn keine da ist.
- `anzahl` und `summen` über ALLE gefilterten Zeilen, nicht nur die Seite (`ein` Summe der Eingänge, `aus` der Ausgänge, je
  Währung). `weiter`: Marke für die nächste Seite (Buchungstag und Id der letzten Zeile) oder `null`.

### `GET /api/bewegungen/monate`
Dieselben Filter (ohne `folge`, `ab`, `je_seite`) → `{"monate": [{"monat": "2026-03", "waehrung": "EUR", "ein": 3210.0, "aus": -950.0, "summe": 2260.0,
"anzahl": 14}]}`: je Monat und Währung über alle gefilterten Zeilen, neueste zuerst. Überweisungen zwischen eigenen Konten zählen auf
beiden Seiten mit.

### `GET /api/bewegungen.csv`
Dieselben Filter (ohne `ab`, `je_seite`), `sprache=de|en`; alle Zeilen, zeilenweise geschrieben. Spalten: Bankkonto (gekürzt),
Buchungstag, Wertstellung, Vorgang, Text, Gegenpartei, Betrag, Währung, Betrag in EUR, Saldo, Art, Bestätigt, Dokument, Position,
Buchung, Notiz. Deutsch `;` und Dezimalkomma, englisch `,` und Dezimalpunkt, UTF-8 mit BOM. Die Datei enthält Verwendungszwecke
und Gegenparteien privater Zahlungen.

### Art einer Zeile
`art`: `einzahlung`, `auszahlung` (Geld von außen auf ein Konto des Depots bzw. nach außen), `umbuchung` (zwischen Konten desselben
Depots, auch Devisen), `umbuchung_depot` (zwischen zwei Depots), `wertpapier`, `ertrag`, `steuer`, `gebuehr`, `zins`, `sonstiges`.
`art_quelle` nach Vorrang: `hand` (bleibt immer), `bestaetigt` (bis ein besserer Beleg kommt), `buchung` (folgt der verbundenen Buchung), `bank`
(sicher aus der Bankkategorie oder einem erkannten eigenen Gegenkonto, auch wenn nur die Gegenseite der Umbuchung es nennt), `regel`, `vorschlag`. Ein Vorschlag bleibt als solcher
sichtbar, bis er bestätigt oder geändert ist. Zeigen eine Buchung oder ein Gegenkonto später eine andere
Art als die bestätigte, ist die Zeile wieder ein Vorschlag und `bestaetigt_als` nennt die früher bestätigte Art (sonst `null`). Auf Konten ohne Depot gibt es keinen Vorschlag (`sonstiges`, `bank`). Es entstehen nie Fragen
in der Prüfliste.

### `PUT /api/bewegungen/{id}`
`{"art"?: "umbuchung" | null, "notiz"?: "…" | null, "grund"?: "…"}` → `{"bewegung": {...}, "datenstand": n}`. `art: null` stellt die
automatische Einordnung wieder her. Bei `art_quelle = buchung` 409 `art_aus_buchung` (die Notiz geht). `notiz` bis 1.000, `grund` bis 200
Zeichen. `GET /api/bewegungen/{id}/verlauf` → `{"verlauf": [{"art_alt", "quelle_alt", "art_neu", "quelle_neu", "grund", "erstellt"}]}`, neueste
zuerst.

### `GET /api/bewegungen/vorschlaege?konto=konto:3`
Zeilen eines Bankkontos, deren Art nur vorgeschlagen ist: `{"bewegungen": [...], "anzahl": 41, "weiter": null, "arten": {"einzahlung": 12,
"auszahlung": 29}, "bestaetigt": 3}`; bis 500 je Antwort, `ab` wie oben. `bestaetigt`: schon bestätigte Zeilen dieses Bankkontos.

### `POST /api/bewegungen/bestaetigen`
`{"ids": [812, 813], "arten"?: {"812": "einzahlung"}, "neu"?: {"814": "zins"}}` (zusammen höchstens 500) →
`{"bestaetigt": [812], "von_hand": [814], "geaendert": [813], "datenstand": n}`. `neu` legt statt der vorgeschlagenen eine andere Art fest. Ein
Schreibvorgang, der ganz gilt oder gar nicht; Wiederholen ist gefahrlos (nur Vorschläge werden bestätigt). `arten` nennt, was der Nutzer gesehen hat: ist der Vorschlag
inzwischen ein anderer, bleibt die Zeile offen und steht in `geaendert`; ebenso eine Zeile aus `neu`, die kein Vorschlag mehr ist. Rücknahme,
ebenfalls in einem Schreibvorgang: `{"ids": [...], "von_hand"?: [...], "zuruecknehmen": true}` →
`{"zurueckgenommen": [...]}`; mit `"konto": "konto:3"` statt `ids` alle Bestätigungen dieses Bankkontos (je Aufruf bis 500).

### `GET /api/kontoregeln`, `POST /api/kontoregeln`, `DELETE /api/kontoregeln/{id}`
Regel „Text enthält …“ → Art: `{"muster": "fitness", "art": "auszahlung", "konto"?: "konto:3", "richtung"?: "ein" | "aus"}` →
`{"id": 4, "treffer": 12, "datenstand": n}`. Verglichen wird wie bei `q` ohne Groß- und Kleinschreibung (mindestens drei Zeichen). Sie wirkt
auch auf künftige Zeilen, aber nur, wo sonst ein Vorschlag stünde; eine Regel für ein Bankkonto geht vor einer allgemeinen, unter
gleichen die neuere. `?vorschau=1` legt nichts an und nennt nur `treffer`. Dieselbe Regel noch einmal: 409 `regel_vorhanden`. Löschen
stellt die Zeilen auf ihre automatische Einordnung zurück. In der Liste nennt `treffer` die Zeilen, die jetzt an der Regel hängen.

### `GET /api/bankkonten`
```json
{"bankkonten": [{"id": "konto:3", "nummer": "…03", "waehrung": "EUR", "name": null, "depot": "eigen",
   "zuordnung": "konto:0f3a…", "umfang": "alle", "ausgeblendet": null, "zeilen": 412, "auszuege": 26, "ohne_nummer": false, "von_hand": 0,
   "abdeckung": {"von": "2025-06-01", "bis": "2026-02-28"}, "bereiche": [["2025-01-01", "2025-04-30"], ["2025-06-01", "2026-02-28"]],
   "luecken": [{"art": "saldo", "von": "2025-04-30", "bis": "2025-06-01", "sprung": -300.0, "dokument_id": null}],
   "hinweise": [{"art": "nummer", "von": "2025-08-31", "bis": "2025-10-01", "dokumente": [12, 14]}],
   "vorschlaege": 0, "bestaetigt": 0}], "anzahl": 1,
 "fehlende_auszuege": [{"dokument_id": 41, "grund": "ohne_waehrung", "nummer": "…03", "waehrung": null, "bankkonto": null,
   "von": "2026-03-01", "bis": "2026-03-31", "frage": 57}]}
```
`fehlende_auszuege`: Kontoauszüge, deren Umsätze fehlen und die auch nicht als Lücke in einer Kette stehen. `grund`:
`fassungsfrage` (offene Frage, ob er eine Fassung eines anderen ist), `ohne_waehrung`, `nicht_gelesen` (keine Kontonummer), `unsicher`
(nicht sicher gelesen und ohne Zeitraum), `fehler` (Erfassen gescheitert), `steht_aus` (noch nicht erfasst; während eines
Nachtragslaufs nicht aufgeführt). `bankkonto`: seine Kennung, wenn Nummer und Währung zu einem bekannten Bankkonto passen.
`frage`: die offene Frage zu diesem Auszug (seine Datei ist also da), sonst `null`.
Alle Bankkonten, auch ausgeblendete, je Nummer und Währung ein Eintrag. `ohne_nummer`: vom Nutzer nur mit Namen angelegt (`nummer` ist dann der Name,
auch in `konto` der Kontobewegungen); `von_hand`: gültige Buchungen von Hand. `depot`: Depot der Nummer, `null` für weitere Konten (ohne Depot oder
ignoriert). `abdeckung`: jüngster lückenloser Bereich, `bereiche` alle. `luecken[].art`: `saldo` (Saldensprung, `sprung` in
Kontowährung), `unsicher` (Auszug nicht sicher gelesen oder seine Salden gehen nicht auf, `dokument_id`). Ein Auszug schließt an,
wenn sein Alter Saldo der Neue Saldo eines Vorgängers ist oder er mitten in ihm beginnt und dessen Zeilen wiederholt.
`hinweise[].art` (nie eine Lücke, `dokumente` die betroffenen Auszüge): `nummer` (die Auszugsnummer springt, die Salden passen),
`innen` (ein Auszug liegt im Zeitraum eines anderen, seine Zeilen oder Salden passen aber nicht zu ihm), `saldo_fundstellen`
(zwei Auszüge nennen für denselben Umsatz verschiedene Salden). `vorschlaege`: Zeilen, deren Art nur vorgeschlagen ist.

### `GET /api/bankkonten/{id}/abgleich`
Buchungen gegen Kontozeilen, nur Anzeige (bucht nie, ändert nichts, keine Fragen):
```json
{"bankkonto": "konto:3", "waehrung": "EUR", "mit_zeile": 412, "anzahl": {"ohne_zeile": 1, "zeilen_ohne_buchung": 2, "abweichungen": 0},
 "ohne_zeile": [{"buchung_id": 77, "art": "kauf", "datum": "2025-06-10", "valuta": "2025-06-12", "depot": "eigen", "isin": "ZZ0000000011",
   "name": "BEISPIEL AG", "betrag": -256.0, "waehrung": "EUR"}],
 "zeilen_ohne_buchung": [{"id": 812, "...": "wie GET /api/bewegungen"}],
 "abweichungen": [{"buchungen": [{"buchung_id": 78, "...": ""}], "bewegungen": [{"id": 820, "...": ""}], "betrag_buchung": -1029.9, "betrag_zeilen": -1029.92,
   "differenz": -0.02}]}
```
Eine Kontozeile wird nur erwartet, wenn der Beleg ein Buchungskonto nennt (ohne Beleg: das Depot genau ein Verrechnungskonto in der Währung
hat), dieses Bankkonto erfasst ist und die Valuta samt sieben Tagen davor und danach im lückenlosen Zeitraum liegt. Mehrere Zeilen einer
Buchung (Teilausführungen) zählen als eine. `abweichungen` vergleicht in der Währung des Bankkontos; Unterschiede, die nur aus der
Rundung einer Umrechnung kommen, stehen nicht darin. Listen nennen höchstens 200 Einträge, `anzahl` zählt alle. Ausgeblendetes
oder unbekanntes Bankkonto: 404.

### `PUT /api/bankkonten/{id}`
`{"name"?: "Girokonto" | null, "umfang"?: "alle" | "aus", "auszuege_loeschen"?: true}` →
`{"bankkonto": {...}, "geloescht": {"zeilen": 6, "eigene_angaben": 1, "regeln": 0, "dokumente": 2}, "datenstand": n}`.
Gilt für dieses eine Währungskonto; die übrigen Währungskonten derselben Nummer bleiben. `aus` blendet aus (löscht Bewegungen, Fundstellen, Notizen, Arten von Hand und Bestätigungen und die Regeln nur dieses Kontos;
PDF, Extrakte, Auszüge und alles der Wertpapierzeilen bleiben); `alle` blendet wieder ein (die Bewegungen kommen aus den
Extrakten zurück, die gelöschten eigenen Angaben nicht; bei vielen Auszügen im Hintergrund, Fortschritt in
`GET /api/status` → `kontobewegungen`). `auszuege_loeschen` (nur zusammen mit oder nach `aus`) löscht zusätzlich die Auszüge
dieses Kontos samt Dateien, Fassungen und Extrakten wie `DELETE /api/dokumente/{id}`; hat einer einen Buchungsbezug, 409
`dokument_gebucht` mit `anzahl` und nichts ändert sich. `?vorschau=1` ändert nichts und nennt dieselben Zahlen, dazu
`"auszuege": {"anzahl": n, "loeschbar": true | false, "gebucht": n, "ohne_waehrung": n}`. Zu den
Auszügen zählen auch die nicht erfassten dieser Nummer und Währung (offene Fassungsfrage); ein Auszug ohne gelesene Währung nur, wenn
kein anderes sichtbares Bankkonto dieselbe Nummer hat, sonst bleibt er liegen und `ohne_waehrung` zählt ihn. `name` höchstens 60 Zeichen (leer = kein Name; bei `ohne_nummer` Pflicht).

### Einzahlungen und Auszahlungen von Hand: `/api/kontobuchungen`
Eine eigene Angabe des Nutzers. Solange kein Auszug sie bestätigt, steht sie als Kontobewegung in allen Wegen dieses Abschnitts
(`saldo` und `fundstelle` `null`, `art_quelle` `hand`, dazu die nur bei solchen Zeilen vorhandenen Felder `"von_hand": true` und
`"kontobuchung": <id>`). Nennt ein Auszug desselben Bankkontos denselben Betrag höchstens fünf Tage daneben und ist die Zuordnung
eindeutig, bestätigt seine Zeile sie: Dann zählt nur noch die Zeile des Auszugs (`"von_hand": false`, `"kontobuchung"` nennt die
Buchung, `notiz` ist deren Notiz, solange die Zeile keine eigene hat). Fällt der Auszug weg, zählt wieder die Buchung.
```json
{"buchung": {"id": 4, "art": "einzahlung", "bankkonto": "konto:3", "konto_name": "Tagesgeld", "waehrung": "EUR", "datum": "2025-03-10",
   "betrag": 500.0, "notiz": null, "quelle": "hand", "stapel_id": null, "aktiv": true, "erstellt": "2026-03-13T10:00:00Z", "bewegung": 912, "frage": null,
   "bestaetigt": null, "ki": null, "verlauf": [{"id": 9, "ereignis": "angelegt", "alt": {}, "neu": {}, "grund": null, "nimmt_zurueck": null,
     "zurueckgenommen_durch": null, "erstellt": "2026-03-13T10:00:00Z"}]}, "datenstand": 31}
```
- `betrag` ist immer größer als 0; `art` (`einzahlung` | `auszahlung`) gibt die Richtung. `bewegung`: Id ihrer eigenen Kontobewegung
  (`null`, wenn ein Auszug sie bestätigt, sie außer Kraft ist oder eine Frage offen ist: `frage`). `bestaetigt`: `{"bewegung", "buchungstag", "betrag"}`.
  `verlauf[].ereignis`: `angelegt`, `geaendert`, `ausser_kraft`, `antwort`, `bestaetigt`, `geloest`, `zurueckgenommen`.
- `GET /api/kontobuchungen?aktiv=1|0|alle&ab=&je_seite=` → `{"buchungen": [...], "anzahl", "weiter"}`, neueste zuerst; `je_seite` Vorgabe 80, höchstens
  500, `weiter` ist das `ab` der nächsten Seite (`null`: Ende), wie bei `GET /api/bewegungen`. `GET /api/kontobuchungen/{id}` → wie oben.
- `POST /api/kontobuchungen` `{"buchung": {"art", "datum", "betrag", "konto": "konto:3" | "konto_neu": {"name", "waehrung", "depot"?}, "waehrung"?,
  "notiz"?}, "trotzdem"?: true, "datenstand"?, "depot_neu"?}` → 201. Ein neues Bankkonto braucht keine Nummer (`ohne_nummer`); `depot` ist Pflicht,
  sobald es mehrere gibt. Die Währung eines vorhandenen Bankkontos ist fest. Ohne `trotzdem` 409 mit `zeilen` (jede mit `bankkonto_name`), wenn die Zahlung schon dasteht
  (`schon_da`), eine ähnliche dasteht (`aehnlich`) oder ein Auszug den Tag abdeckt und sie nicht nennt (`nicht_im_auszug`).
- `POST /api/kontobuchungen/{id}/korrekturen` `{"aenderungen": {...}, "grund"?, "trotzdem"?: true}`, `DELETE /api/kontobuchungen/{id}` `{"grund"?}` (außer Kraft, nie gelöscht),
  `POST /api/kontobuchungen/{id}/ruecknahme` `{"verlauf": 12, "weitere"?: [{"id", "verlauf"}], "grund"?, "trotzdem"?: true}`: Antwort wie oben und `"verlauf": <Id im Verlauf>` für „Rückgängig“ (`null`: nichts
  geändert). 409 `inzwischen_geaendert`, `schon_zurueckgenommen`, `nicht_zuruecknehmbar`, `bankkonto_vereint` (das Bankkonto von damals ist in einem
  anderen aufgegangen). `weitere` nur mit genau den Einträgen derselben Antwort, sonst 409 `andere_antwort`. Zählte dieselbe Zahlung nach der Änderung oder Rücknahme zweimal: 409 `schon_da` mit `zeilen`, außer mit `trotzdem`.
  Ein neues Bankkonto über 200 ohne Nummer: 422.
- Frage `doppelt_verdacht`/`kontobuchung` (`daten`: `kontobuchung`, `grund`, `art`, `buchungstag`, `betrag`, `waehrung`, `bankkonto`, `bankkonto_name`,
  `ziel_name`?, `zeilen`): `mehrere`, `betrag`, `konto` (die Zahlung steht auf dem Auszug eines Bankkontos mit Nummer, die Buchung auf einem ohne), `fehlt`.
  Antworten `dieselbe` (`werte: {"bewegung": 812}`, bei nur einer Zeile ohne `werte`; passt eine Zeile auf mehrere Buchungen, nennt
  `{"kontobuchung": 4}`, welche es ist, sonst gilt die gefragte; mit `{"alle": true}` sind alle diese eine Zahlung: Eine zählt mit der Zeile,
  die übrigen sind zurückgenommen; bei `konto` werden die beiden Bankkonten eines, nicht
  zurücknehmbar; mit `{"getrennt": true}`, nur bei `konto`, sonst 422, bleiben beide, die Zahlung zählt einmal beim Konto des Auszugs, zurücknehmbar), `andere` (gilt dann für alle diese Buchungen), `ausser_kraft`. Die Antwort nennt `"kontobuchung": {"id", "verlauf", "weitere"?: [{"id", "verlauf"}]}`
  für die Rücknahme; `weitere` geht dort mit, alles oder nichts. Bis dahin zählt nur der Auszug.

## 18. Meldungen

Lotwise meldet Ereignisse über Dienste des Nutzers (Apprise). Alles liegt je Konto in `nutzer/<id>/meldungen.sqlite`:
die Routen schreiben nur dort (eigene Sperre), nie in `depot.sqlite`. **Schreibende Antworten hier enthalten keinen
`datenstand`**; Datenstand und ETag von `GET /api/depot` bleiben. Mit `LOTWISE_MELDUNGEN=aus` antwortet jede Route 404.
Ein GET legt die Datei nicht an (ohne Datei: leere Listen und Vorgaben).

Die Adresse eines Meldewegs (mit Zugangsdaten) kommt nie in eine Antwort; der Browser sieht nur `anzeige`. Ändern heißt
neu eingeben (`felder`).

Ist die Schlüsseldatei der Zugangsdaten leer oder beschädigt, antworten die Routen, die sie brauchen, 409
`schluessel_unlesbar`; `text` nennt die Datei.

Meldeweg: `{"id": 1, "name": "Handy", "dienst": "pushover", "anzeige": "Pushover · Nutzer …k3", "stufe": "prozente",
"aktiv": true, "zustand": "ok", "gestoert_seit": null, "zuletzt_ok": "…Z", "angelegt": "…Z"}`. `dienst`: `pushover`, `ntfy`,
`gotify`, `telegram`, `mail`, `apprise` (freie Adresse). `stufe`: `betraege`, `prozente` (Vorgabe), `hinweis`. `zustand`:
`ok`, `gestoert` (mehrere Nachrichten in Folge samt Wiederholungen gescheitert: fünf, oder drei über mindestens 24 Stunden; eine gelungene
oder mehr als zwei Tage ohne Fehlschlag beginnen neu; eine erfolgreiche Testmeldung hebt das auf),
`zugang_neu` (Zugangsdaten nicht lesbar, z. B. Schlüssel verloren: neu eingeben), `aus`.

Regel: `{"id": 3, "art": "pruefpunkt_neu", "gruppe": "daten", "ziel": "alle", "ziel_id": null, "parameter": {}, "name": null,
"zustand": "scharf", "pause_bis": null, "einmalig": false, "ausloesungen": 0, "ausgewertet": "…Z" | null, "angelegt": "…Z",
"wege": [1]}`. `wege` leer heißt: alle aktiven Meldewege. `zustand`: `scharf`, `ausgeloest`, `pausiert`, `erledigt`, `ruht`,
`verwaist`. Arten der Gruppe Daten: `beleg_gebucht`, `pruefpunkt_neu`, `abgleich`, `kurse_veraltet`, `kurslauf_fehler`,
`sicherung_fehler`. Den Satz in Alltagssprache baut die Oberfläche aus `art` und `parameter`.

Meldung (Verlauf): `{"id": 41, "zeit": "…Z", "art": "pruefpunkt_neu", "gruppe": "daten", "regel_id": 3, "regel": null,
"zustand": "gebuendelt", "gelesen": false, "titel": "Neue Frage", "text": "Neue Frage zu Muster AG wartet auf deine Antwort.",
"verspaetet": false, "ziel": {"art": "pruefpunkt" | "von_selbst" | …, "id": 812 | null} | null, "wege": [{"id": 1, "name": "Handy", "zustand": "gesendet", "grund": null}]}`.
`text` in voller Form (Stufe `betraege`). `zustand` der Meldung: `wartet`, `gebuendelt`, `ausgelassen` (Pause, „Meldungen
aus“ oder Termin älter als sieben Tage), `vermerk`; je Meldeweg `wartet`, `sendet`, `gesendet`, `fehler`, `unklar`
(vielleicht angekommen, wird nie wiederholt: Neustart mitten im Versand oder keine Antwort des Dienstes), `trocken` (nur Probe),
`verfallen` (nie versucht; `grund`: `abgestellt` – „Alle Meldungen aus“, Meldeweg aus, Regel pausiert oder gelöscht –, `gestoert`
oder `zurueckgespielt`). `ziel.art`: `pruefpunkt`, `dokument`,
`buchung`, `papier`, `abgleich`, `von_selbst`.

Die Art `von_selbst` gibt es ohne Regel (`regel_id: null`): Was Lotwise außerhalb eines Uploads von selbst tut (Kurslauf, Ordner, Update, KI-Programm,
eine Antwort in der Prüfliste), steht je Durchgang als eine Meldung im Verlauf, auch ohne Regel, ohne Empfänger und in der Pause. Nach außen geht
sie an die Empfänger der Regeln `beleg_gebucht`. Was bei einem Upload samt Nachlauf geschieht, nennt dessen Antwort (`von_selbst`).

| Route | Anfrage | Antwort |
|---|---|---|
| `GET /api/meldungen` | – | `{"meldewege": [...], "regeln": [...], "einstellungen": {...}, "ungelesen": n, "dienste": [{"dienst", "frei", "felder": [{"name", "pflicht", "geheim", "art"}]}], "server": ["ntfy.example.org:443", ...], "liste_unlesbar": false, "verwalter": true, "arten": [{"art", "gruppe", "einmalig", "ziele": ["alle" \| "papier" \| "kauf"]}]}`; `server`: erlaubte eigene Server (Einträge wie unten); `liste_unlesbar`: die Liste der App ist nicht lesbar, Sendungen an eigene Server warten; `verwalter`: das Konto darf die Liste pflegen |
| `POST /api/meldungen/wege` | `{"dienst", "felder": {...}, "name", "stufe"?}` | 201 `{"meldeweg"}`. Felder je Dienst laut `dienste`; fehlend oder kaputt 400 mit `felder`. Ziel nicht erlaubt 422 `ziel_nicht_erlaubt` mit `grund`: `schema`, `form` (nicht lesbar oder mehrere Empfänger), `parameter` (Zusatz in der Adresse nicht erlaubt), `verwalter` (freie Adresse auf einen eigenen Server, nur für Verwalter), `server` (eigener Server für diesen Dienst nicht auf der Liste), `port` (dort nur mit anderem Port), `adresse` (löst ins eigene Netz auf), `aufloesen`, `liste` (Liste gerade nicht lesbar), `tls` (Adresse ohne TLS, der Eintrag erlaubt das nicht), `tls_netz` (ohne TLS, aber nicht im eigenen Netz). Bei `server`, `port` und `tls` nennt `server` den Eintrag, der genau dieses Ziel erlauben würde (`"nas.example.org:8080 gotify"`), und `ohne_tls`, ob er dazu die Angabe `ohne-tls` braucht |
| `PUT /api/meldungen/wege/{id}` | `{"name"?, "stufe"?, "aktiv"?, "felder"?}` | `{"meldeweg"}`; neue `felder`: neue Zugangsdaten, Störung beginnt neu |
| `DELETE /api/meldungen/wege/{id}` | – | `{"geloescht": id}` |
| `POST /api/meldungen/wege/{id}/test` | – | `{"ok": true, "fehler": null}` oder `{"ok": false, "fehler": "zugang_abgelehnt" \| "nicht_erreichbar" \| "ziel_nicht_erlaubt" \| "zugangsdaten" \| "umgeleitet" \| "zertifikat" \| "unklar" \| "liste_unlesbar" \| "trocken" \| "abgestellt" \| "dienst_fehler"}`; `abgestellt`: „Alle Meldungen aus“, nichts gesendet; `trocken`: Trockenmodus, nichts gesendet und nichts geändert; höchstens eine je Minute und Meldeweg (sonst 429 `zu_oft`) |
| `POST /api/meldungen/regeln` | `{"art", "name"?, "wege"?, "ziel"?, "ziel_id"?, "parameter"?, "einmalig"?}` | 201 `{"regel"}`; was es beim Anlegen schon gibt, meldet nie. Ziel und Parameter je Art: Tabelle unten. Unbekannte Art, Meldeweg, Ziel oder Parameter 400 mit `felder`. `einmalig: true` (nach der ersten Meldung `erledigt`) nur bei Arten, die in `arten` `einmalig` tragen, sonst 400 |
| `PUT /api/meldungen/regeln/{id}` | `{"name"?, "wege"?, "pause"?: "1d" \| "1w" \| "dauerhaft" \| "JJJJ-MM-TT" \| null, "scharf"?: true}` | `{"regel"}`; `pause: null` hebt die Pause auf, `scharf` macht eine erledigte einmalige Regel wieder scharf |
| `DELETE /api/meldungen/regeln/{id}` | – | `{"geloescht": id}`; der Verlauf bleibt |
| `POST /api/meldungen/regeln/{id}/wieder` | – | `{"regel"}`: die zuletzt gelöschte Regel mit Zustand, Zähler, Empfängern und Verlauf („Rückgängig“); ihre Nummer ist neu, wenn die alte inzwischen vergeben ist. 404, wenn seitdem eine andere gelöscht oder aufgeräumt wurde |
| `POST /api/meldungen/vorschau` | `{"art", "name"?, "ziel"?, "ziel_id"?, "parameter"?}` | `{"vorschau": {"betraege": {"titel", "text"}, "prozente": {...}, "hinweis": {...}}, "parameter": {...}}`; sendet und schreibt nichts. `parameter`: geprüft und mit den Vorgaben ergänzt, wie die Regel sie bekäme (Marke = letzter Schlusskurs) |
| `GET /api/meldungen/verlauf?seite=` | – | `{"meldungen": [...], "anzahl": n, "seite": 1, "seiten": m}`; 50 je Seite, neueste zuerst; `seite` höchstens 1.000.000, sonst 400 |
| `GET /api/meldungen/verlauf/{id}` | – | `{"meldung"}`; gilt danach als gelesen |
| `PUT /api/meldungen/einstellungen` | `{"ruhe_von"?, "ruhe_bis"?: "HH:MM", "sammel_min"?: 0–120, "max_tag"?: 1–1000, "aus"?: bool, "kurse_tag"?: bool}` | `{"einstellungen"}`; Vorgaben 22:00, 07:00, 5, 10, false, false. `kurse_tag: true` 409 `nicht_bestaetigt`, solange kein Verwalter die Bedingungen der Quelle bestätigt hat oder der Betreiber es verbietet. `aus: true`: Wartendes verfällt und wird später nicht nachgeholt |
| `GET /api/meldungen/server` | – | nur Verwalter (sonst 403 `verboten`): `{"server": [...], "umgebung": [...], "unlesbar": false}` (`umgebung` aus `LOTWISE_MELDUNG_SERVER`) |
| `POST /api/meldungen/server` | `{"server": "host[:port][ dienst][ ohne-tls][ zertifikat-ungeprueft]", "ohne_tls"?: bool, "zertifikat_ungeprueft"?: bool}` | nur Verwalter: 201, wie GET; ergänzt genau diesen Eintrag (steht er schon da, kommen nur neue Angaben dazu), höchstens 50, sonst 400. Die Oberfläche schickt nach Zustimmung den Eintrag aus der 422-Antwort von `POST /api/meldungen/wege` und speichert den Meldeweg danach noch einmal |
| `PUT /api/meldungen/server` | `{"server": ["host[:port][ dienst][ ohne-tls][ zertifikat-ungeprueft]", ...]}` | nur Verwalter: wie GET. Ein Eintrag gilt für genau einen Port (ohne Angabe 443) und auf Wunsch nur für einen Dienst (`ntfy`, `gotify`, `mail`, `apprise`). Angaben, Vorgabe aus: `ohne-tls` erlaubt unverschlüsselten Versand, nur an Adressen im eigenen Netz; `zertifikat-ungeprueft` verzichtet auf die Prüfung des Zertifikats. Eine Adresse mit `http://` (Port 80) oder `https://` wird gelesen, ihr Pfad zählt nicht. Unlesbares 400; ist die gespeicherte Liste nicht lesbar, 409 `liste_unlesbar` (nichts wird überschrieben) |

Regelarten mit Ziel oder Parametern (alle anderen: Ziel `alle`, keine Parameter). `ziel_id` ist die ISIN (auch eine frühere), die ID
eines Depots oder die Buchungsnummer eines offenen Kaufs. Der Server ergänzt `papier` bzw. `depot` (Name), bei Regeln zu Kurs, Gewinn und Depot `ab` (Tag des letzten Schlusskurses beim
Anlegen; erst ein jüngerer meldet), bei der Marke `waehrung` (`%` bei Anleihen), bei einem Kauf `datum`,
bei `fall` `einstand` `anfang` (Rendite in Prozent beim Anlegen).

| Art | Ziel | Parameter |
|---|---|---|
| `kurs_marke` | `papier` | `marke` > 0 (Vorgabe letzter Schlusskurs), `richtung` `ueber` (Vorgabe) oder `unter`, `einheit` `handel` (Vorgabe) oder `eur`, `abstand` 0–20 % der Marke bis zum Zurücksetzen (Vorgabe 2) |
| `kurs_tag` | `papier` | `prozent` über 0 bis 100 (Vorgabe 5), nach oben oder unten |
| `kurs_hoch_abstand` | `papier` | `prozent` über 0 bis 99,9 (Vorgabe 10), `abstand` 0–20 Prozentpunkte (Vorgabe 1) |
| `ertrag_eingang`, `ertrag_ausgeblieben` | `alle` oder `papier` | – |
| `kauf_jahrestag` | `alle` oder `kauf` (jünger als ein Jahr, sonst 400) | – |
| `gewinn` | `alle`, `depot`, `papier` oder `kauf` | `fall` `ab` (Vorgabe) oder `einstand` (wieder bei 0, von unten), `einheit` `prozent` (Vorgabe) oder `eur`, `wert` > 0 (Vorgabe: nächste runde Zahl über dem heutigen Stand; bei `einstand` immer 0), `abstand` 0–20 Prozentpunkte (Vorgabe 1), bei `eur` Prozent des Betrags (Vorgabe 2) |
| `depot_hoch` | `alle` oder `depot` | `abstand` 0–20 (Vorgabe 1): so viel Prozent unter dem Höchststand, bis der nächste wieder meldet |
| `depot_rueckgang` | `alle` oder `depot` | `prozent` über 0 bis 99,9 (Vorgabe 10), `abstand` 0–20 Prozentpunkte (Vorgabe 1) |
| `depot_anteil` | `papier` | `prozent` über 0 bis 100 (Vorgabe: nächste durch 5 teilbare Zahl über dem heutigen Anteil), `abstand` 0–20 Prozentpunkte (Vorgabe 1) |
| `rueckblick` | `alle` | `zeitraum` `monat` (Vorgabe) oder `quartal` |

`gewinn` und `rueckblick` rechnen immer nach Steuern und mit Erträgen, ohne das Guthaben der Bankkonten (`kontofluss`); Prozent ist die Rendite, bei `gewinn` Gewinn durch Kaufpreis. Sie haben dafür keinen Schalter. `depot_hoch` und
`depot_rueckgang` beziehen sich auf die Wertentwicklung ohne Käufe und Verkäufe.

Eine Regel ohne Grundlage (kein Bestand, kein Kurs, andere Währung, offene Frage zu einer Kapitalmaßnahme) `ruht`; gibt es Papier, Kauf oder Depot nicht mehr, ist sie `verwaist`.

### Kurse tagsüber

Verzögerte Kurse eines Börsenplatzes für Kursregeln, nur in `meldungen.sqlite`. Keine Route fragt die Quelle ab, das tut nur der
Zeitplan, und erst nach der Bestätigung durch einen Verwalter. Diese Kurse stehen in keiner anderen Antwort als hier und im Text einer Meldung.

`GET /api/kurse-tag`: `{"erlaubt": false}`, wenn der Betreiber sie verbietet (`LOTWISE_KURSE_TAG=aus`), sonst
```json
{"erlaubt": true, "verwalter": true, "an": true, "stand": {"grund": null, "ruht": {}, "anfragen": 120, "hoechstens": 3000},
 "quelle": {"name": "Deutsche Börse", "link": "https://…", "fassung": "2026-12-21", "satz": "…", "verzoegerung_min": 15, "takt_min": 10,
            "plaetze": ["Tradegate", "Xetra", "Frankfurt"], "hosts": ["…"]},
 "zustimmung": {"zeit": "…Z", "konto": "erika"},
 "regeln": {"3": {"stand": "platz", "platz": "Tradegate"}},
 "kurse": {"ZZ00NORD0001": {"preis": 105.3, "waehrung": "EUR", "zeit": "…Z", "platz": "Tradegate"}}}
```
`zustimmung`: `null` ohne gültige Bestätigung der jetzigen `fassung`; `konto` nur für Verwalter. `stand.grund`: `null`,
`zu_viele_anfragen` (Quelle hat abgelehnt), `grenze` (Höchstzahl des Tages), sonst der erste zutreffende Grund aus `ruht`: `{Platz: Grund}` der Plätze, die ruhen,
`fehler` (dreimal in Folge abgelehnt oder kaputte Antwort, bis morgen), `netz` (dreimal in Folge keine Antwort, eine Stunde) oder `feiertag` (45 Minuten nach Beginn kein Handel in den Dateien, bis morgen). `regeln`: nur scharfe und
ausgelöste Kursregeln, nur wenn eingeschaltet und bestätigt; `stand` `platz`, `sucht`, `kein_platz`, `abweichend` (letzter Kurs mehr als 25 % neben dem
letzten Schlusskurs, löst nicht aus; der zweite in Folge ergibt einmal je Papier und Tag eine Meldung der Art `kurs_ungewoehnlich` mit `regel_id` `null`),
`frage` (Frage zu einer Kapitalmaßnahme oder einem Split offen), `waehrung` (Marke nicht in Euro) oder `abends` (Art des Papiers). `kurse`: nur bis zum Kurslauf am Abend des Handelstags.

`PUT /api/kurse-tag/zustimmung` `{"fassung": "2026-12-21"}`: nur Verwalter (sonst 403 `verboten`); eine andere als die geltende Fassung 400;
`{"fassung": null}` nimmt die Bestätigung zurück. Antwort wie `GET /api/kurse-tag`.

## 19. KI-Zugang

Anleitung für den Nutzer: `docs/ki-zugang.md`. Verwaltet wird der Zugang mit der Browser-Sitzung unter `/api/ki…`; die Werkzeuge selbst liegen unter
`/mcp` und nehmen nur einen Zugangsschlüssel an, nie ein Cookie. Ohne Konto (Entwicklungsmodus) antworten die Routen mit 404.

### `GET /api/ki`
`{"erlaubt": true, "geheim": ["Musterweg 1"], "schluessel": [Schlüssel, ...], "adresse": "https://lotwise.example.org/mcp", "server_aus": false,
"https": true, "anleitungen": [{"name": "lotwise-grundlagen", "titel": "…"}], "tage_vorgabe": 180, "tage_max": 730}`

Schlüssel: `{"id": 3, "name": "Laptop", "anfang": "lw_abcd", "recht": "lesen" | "schreiben", "betraege": "verborgen" | "sichtbar", "ohne_rueckweg": false,
"angelegt": "…Z", "bis": "…Z", "zuletzt": null, "widerrufen": null, "gueltig": true, "nutzung": [{"tag": "2026-12-16", "werkzeug": "zustand", "aufrufe": 4, "abgelehnt": 0}]}`.
Alle gültigen und die letzten 20 beendeten, neueste zuerst. `server_aus`: `LOTWISE_KI=aus`.

### `PUT /api/ki`
`{"erlaubt": true}` und/oder `{"geheim": ["…"]}` (höchstens 30 Zeilen mit je 200 Zeichen). Antwort wie `GET /api/ki`.

### `POST /api/ki/schluessel`
`{"name": "Laptop", "recht": "lesen", "betraege": "verborgen", "ohne_rueckweg": false, "tage": 180, "passwort": "…"}` (`ohne_rueckweg` nur mit
`schreiben`, sonst 422; Vorgabe false) → `{"klartext": "lw_…", "schluessel": {...}}`. Der Klartext
kommt nur hier. Nachweis wie beim Verknüpfen von SSO (15): das Passwort, ohne Passwort eine frische Anmeldung (409 `frische_anmeldung`). 409 `zu_viele`
ab 20 gültigen.

### `PUT /api/ki/schluessel/{id}`, `DELETE /api/ki/schluessel/{id}`, `DELETE /api/ki/schluessel`
`{"betraege": "sichtbar", "passwort": "…"}` → `{"schluessel": {...}}`; `verborgen` geht ohne Nachweis. Löschen widerruft sofort (ohne Nummer alle) und antwortet wie `GET /api/ki`.

### `GET /api/ki/protokoll?ab=0`
`{"vorgaenge": [{"id": 9, "zeit": "…Z", "zugang": "Laptop", "zugang_id": 3, "werkzeug": "buchung_anlegen", "titel": "Buchung anlegen", "umfang": {"buchungen_neu": 1},
"ziele": [{"art": "buchung", "id": 132, "isin": "ZZ00WELT0001", "kauf": true, "was": "kauf", "datum": "2026-06-01", "name": "Weltindex ETF"}]}], "gesamt": 61, "ab": 0, "weiter": 50}`. Neueste zuerst, 50 je Seite, je Vorgang
höchstens fünf Ziele (`buchung`, `papier`, `frage` mit `offen`, `dokument` mit `dateiname`, `stapel`, `kontobuchung`); gibt es eins nicht mehr, steht dort nur `"weg": true`. Ohne Beträge und Texte; der Dateiname steht nur hier für den angemeldeten Menschen, nie in Antworten an KI-Programme.

### `GET /api/ki/anleitungen/{name}.zip`, `GET /api/ki/lotwise.mcpb`
Eine Arbeitsanleitung als ZIP; die Erweiterung für die Desktop-App mit der Adresse dieses Servers, ohne Schlüssel.

### `POST /mcp`
MCP (Streamable HTTP, ohne Sitzung, Antworten als JSON), Revisionen 2024-11-05 bis 2025-11-25 (mit `initialize`) und 2026-07-28, Kopf `Authorization: Bearer lw_…`. Ohne gültigen Schlüssel 401
ohne Inhalt, bei fremdem `Host` 421, bei fremdem `Origin` 403, mit `LOTWISE_KI=aus` 404. Ein Werkzeug antwortet mit JSON als Text; ein Fehler ist
`{"fehler": {"code", "text", "grund", "felder", "hilfe", "zitate"}}` mit `isError`. Was nicht Lotwise bestimmt (Text aus Dokumenten und Dateien, Namen, Notizen, Gründe, freie Stammdaten), steht als `{"inhalt_aus_dokument": "…"}`; was ein Fehler oder der `hinweis` eines ändernden Werkzeugs in „…“ nennt, unter `zitate`, im Satz seine Nummer; ein Feldname, der keiner ist, ebenso. Unbekannte Eingaben
werden abgewiesen. Listen nehmen `ab` und `anzahl` und nennen `gesamt` und `weiter`.

Skills (nur Revision 2026-07-28; Erweiterung `io.modelcontextprotocol/skills`, ohne `directoryRead`): `skills/list` nennt die acht Anleitungen auf einer Seite,
`skills/get` mit `{"uri": "skill://lotwise-kurse/SKILL.md"}` eine davon, `resources/read` liefert die Datei, `resources/list` dieselben acht Adressen. Je Skill
`{"uri", "frontmatter": {"name", "description"}, "resources": [{"uri", "digest": "sha256:…", "size"}]}`. Jeder gültige Schlüssel darf das. Jede andere Adresse, falsche
Typen und jeder `cursor` (bei `skills/list` und `resources/list`) ergeben den Fehler -32602, ohne die Adresse zu wiederholen. Zu den Grenzen je Schlüssel
(darüber Fehler -32000) zählt nur `resources/read` mit einer der acht Adressen, in `nutzung` als `skill`; `skills/list`, `skills/get`, `resources/list` und unbekannte
Adressen zählen nicht. Eine Anfrage an `skills/list`, `skills/get`, `resources/list`, `resources/read` oder `tools/list` mit mehr als 1000 Schlüsseln und Werten, einer Zahl über 64 Bit oder einem halben Zeichen
ergibt in jeder Revision -32602 und zählt zu den Grenzen, in `nutzung` als `unbekannt` und abgelehnt; im Protokoll der Änderungen steht nichts davon, wie bei jedem lesenden Aufruf. Ältere Revisionen sehen die Erweiterung nicht, ihr `resources/list` bleibt leer.

Alle ändernden Werkzeuge außer `datei_upload_anfordern` nehmen zusätzlich `probe` (nur zeigen, nichts ändern) und `datenstand` (nur ausführen, wenn sich seither nichts geändert hat; der Nachlauf wartender Belege zählt
nicht als Änderung, sonst 409 `veraltet`). Jede Antwort, auch jede lesende, nennt ihren `datenstand`. Ihre Antwort
nennt `umfang`, `buchungen`, `kontobuchungen` (Einzahlungen und Auszahlungen), `fragen_neu`, `fragen_wartend` (Zahl neuer Fragen, die sich von selbst lösen; sie zählen nirgends als offen), `fragen_erledigt`, `bestand`, `abweichungen_bank`, `zuruecknehmen` und `endgueltig` (etwas davon hat keinen Rückweg; verglichen wird die Datenbank vorher und nachher samt dem, was wartende Belege danach auslösen; `hinweis` nennt, was bleibt; `null`: es warten Belege, und was sie danach im Hintergrund ändern, ist nicht geprüft). `?` heißt freiwillig.
Art `bestaetigt`: ohne `bestaetigt` = true oder `probe` 409 `bestaetigung_fehlt`; bei `frage_beantworten` und `papier_aendern` nur, wenn die
Antwort oder Änderung keinen Rückweg hat, bei `buchung_anlegen` nur mit `trotz_aehnlicher`, bei `kontobuchung_anlegen` nur mit `trotz_vorhandener`. Alles ohne Rückweg verlangt bei jedem ändernden Werkzeug das Recht `ohne_rueckweg` am Schlüssel, sonst 409 `nur_oberflaeche`,
auch mit `bestaetigt`; warten so viele Belege, dass sich die Folgen in rund 3 Sekunden nicht prüfen lassen, 409 `belege_warten`; `probe` geht immer. `import_zuruecknehmen` nimmt nur Importe, deren Buchungen alle derselbe Schlüssel angelegt hat, sonst ebenfalls `nur_oberflaeche`.
`import_uebernehmen` lehnt Zeilen, die schon gebucht sind (aus einer Datei, einem Beleg oder von Hand), mit 409 `schon_gebucht` ab und nennt sie unter `felder`
(`zeile 2`). Verdächtig doppelte Zeilen gehen nur mit `vorschau_id` und `bestaetigt`; gab es den Verdacht in der Vorschau noch nicht, 409 `veraltet`.
`frage_beantworten` mit `von_hand` lehnt einen Vorgang, der schon im Depot steht, mit 409 `aehnliche_buchung` ab.
`beleg_hochladen` nimmt aus einem ZIP je Aufruf nur, was in kurzer Zeit geht; `offen_geblieben` zählt den Rest (Ergebnis `offen`), derselbe Aufruf holt ihn nach. Die Antwort wartet bis zu 15 Sekunden auf den Nachlauf und nennt unter `von_selbst_getan` alles, was durch dieses Hochladen von selbst geschah: `[{"frage_id", "art", "depot" | "papier" | "buchung", "rueckweg": {"werkzeug", "eingaben", "fehlt"}}]`. Dauert er länger oder wartet für dieses Konto schon ein anderer Aufruf oder warten über alle Konten schon vier (dann antwortet dieser sofort), sagt es `hinweis`; der Rest steht dann in `pruefliste` mit `bereich: "von_selbst"`.
Rechnet schon eine große Importdatei, wartet je Konto höchstens ein Aufruf bis zu 20 Sekunden darauf; danach und für alle weiteren 409 `beschaeftigt`.
Ist die Platte voll, ist `code` `speicher_voll`; der Text sagt, ob schon etwas gebucht wurde. `destructiveHint` tragen alle Werkzeuge, die Vorhandenes ändern,
löschen oder viel auf einmal anlegen.

| Werkzeug | Titel | Art | Eingaben |
|---|---|---|---|
| `zustand` | Zustand von Lotwise | liest | – |
| `depots` | Depots | liest | – |
| `auswertung` | Auswertung | liest | `nach?`, `von?`, `bis?`, `papier?`, `depot?`, `ab?`, `anzahl?` |
| `ertraege` | Erträge | liest | `nach?`, `von?`, `bis?`, `papier?`, `depot?`, `ab?`, `anzahl?` |
| `papiere` | Papiere | liest | `suche?`, `nur?`, `ab?`, `anzahl?` |
| `papier` | Papier | liest | `papier`, `kurse_von?`, `kurse_bis?` |
| `buchungen` | Buchungen | liest | `papier?`, `depot?`, `art?`, `von?`, `bis?`, `herkunft?`, `ohne_beleg?`, `beleg?`, `ausser_kraft?`, `aelteste_zuerst?`, `ab?`, `anzahl?` |
| `buchung` | Buchung | liest | `buchung_id` |
| `belege` | Belege | liest | `zustand?`, `jahr?`, `seit?`, `ab?`, `anzahl?` |
| `beleg` | Beleg | liest | `beleg_id`, `ab?` |
| `abgleich` | Vergleich mit der Bank | liest | `stichtag?`, `depot?`, `nur_abweichungen?`, `ab?`, `anzahl?` |
| `pruefliste` | Offene Fragen | liest | `bereich?`, `papier?`, `ab?`, `anzahl?` |
| `frage` | Frage | liest | `frage_id` |
| `sammelfenster` | Sammelfenster | liest | `art`, `ab?`, `anzahl?` |
| `import_vorlage` | Vorlage für den Import | liest | `sprache?` |
| `frage_beantworten` | Frage beantworten | ändert | `frage_id`, `grund`, `vorschlag?`, `antwort?`, `werte?`, `bestaetigt?` |
| `sichere_vorschlaege_buchen` | Sichere Vorschläge buchen | ändert | `vorschlaege` |
| `splits_buchen` | Splits buchen | ändert | `frage_ids` |
| `offene_papiere_anlegen` | Unbekannte Papiere anlegen | ändert, `bestaetigt` | `papiere`, `bestaetigt?` |
| `nummern_zuordnen` | Nummern zuordnen | ändert, `bestaetigt` | `zuordnungen`, `bestaetigt?` |
| `schreiben_ablegen` | Schreiben ablegen | ändert | `frage_ids` |
| `frage_wieder_oeffnen` | Frage wieder öffnen | ändert | `frage_ids` |
| `buchung_anlegen` | Buchung anlegen | ändert | `buchung`, `trotz_aehnlicher?`, `bestaetigt?` |
| `kontobuchung_anlegen` | Einzahlung oder Auszahlung eintragen | ändert | `art`, `datum`, `betrag`, `bankkonto`, `waehrung?`, `neues_bankkonto?`, `depot?`, `notiz?`, `trotz_vorhandener?`, `bestaetigt?` |
| `kontobuchung_ausser_kraft` | Einzahlung oder Auszahlung zurücknehmen | ändert, `bestaetigt` | `kontobuchung_id`, `grund`, `wieder_in_kraft?`, `bestaetigt?` |
| `buchung_korrigieren` | Buchung korrigieren | ändert | `buchung_id`, `aenderungen`, `grund` |
| `buchung_ausser_kraft` | Buchung zurücknehmen | ändert, `bestaetigt` | `buchung_id`, `grund`, `bestaetigt?` |
| `korrektur_zuruecknehmen` | Korrektur zurücknehmen | ändert | `korrektur_id`, `grund` |
| `einstand_eintragen` | Kaufpreis eintragen | ändert | `buchung_id`, `einstand`, `grund`, `laut_steuerunterlage?` |
| `import_vorschau` | Datei prüfen | liest | `datei_id?`, `inhalt?`, `format?`, `optionen?`, `nur?`, `ab?`, `anzahl?` |
| `import_uebernehmen` | Datei einlesen | ändert | `vorschau_id?`, `datei_id?`, `inhalt?`, `format?`, `optionen?`, `auswahl?`, `papiere?`, `bestaetigt?` |
| `import_zuruecknehmen` | Eingelesene Datei zurücknehmen | ändert, `bestaetigt` | `stapel_id`, `grund`, `bestaetigt?` |
| `beleg_hochladen` | Beleg hochladen | ändert | `datei_id?`, `inhalt_base64?`, `dateiname?` |
| `beleg_neu_lesen` | Beleg neu lesen | ändert | `beleg_id` |
| `papier_anlegen` | Papier anlegen | ändert, `bestaetigt` | `papier`, `bestaetigt?` |
| `papier_aendern` | Papier ändern | ändert | `papier`, `grund`, `aenderungen?`, `kennungen_neu?`, `bestaetigt?` |
| `papiere_durchgesehen` | Papiere durchgesehen | ändert | `papiere`, `durchgesehen?` |
| `papier_zusammenfuehren` | Papiere zusammenführen | ändert | `papier`, `mit`, `grund` |
| `papier_trennen` | Papiere trennen | ändert | `papier` |
| `kurs_von_hand` | Kurs von Hand | ändert, `bestaetigt` | `papier`, `datum`, `kurs`, `grund`, `waehrung?`, `trotz_abweichung?`, `bestaetigt?` |
| `datei_upload_anfordern` | Adresse zum Hochladen | ändert | – |
| `anleitung` | Anleitung | liest | `thema?` |

### `POST /mcp/datei`, `POST /mcp/datei/{adresse}`
Formular mit einem Feld `datei` (höchstens 50 MB), mit Zugangsschlüssel (Recht schreiben) oder an die einmalige Adresse aus `datei_upload_anfordern`. Antwort 201:
`{"datei_id": "…", "bytes": 1234, "gueltig_minuten": 30, "weiter": "…"}`. Die Datei wartet in `<LOTWISE_PFAD>/ki-ablage`, bis ein Werkzeug sie einliest.

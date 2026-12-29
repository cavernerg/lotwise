# Benachrichtigungen

Lotwise schreibt dir von selbst, wenn in deinem Depot etwas passiert: ein Beleg ist eingetragen, eine neue Frage wartet auf dich,
ein neuer Vergleich mit der Bank ist da, Kurse sind veraltet, der Abruf neuer Kurse oder die Sicherung ist gescheitert.
Die Nachricht geht über einen Dienst, den du schon hast (Pushover, ntfy, Gotify, Telegram, Mail oder einen anderen Dienst
über eine Apprise-Adresse). Lotwise hat keinen eigenen Push-Dienst; die Nachricht geht direkt von deinem Server an den
Dienst.

**Keine Anlageberatung.** Benachrichtigungen berichten, was ist („ist eingegangen“, „liegt über deiner Marke“). Sie empfehlen nie
einen Kauf oder Verkauf und schätzen nichts ein.

Anlässe, Empfänger, Nachtruhe, Kurse tagsüber und den Verlauf findest du unter **Einstellungen → Benachrichtigungen**
(`#/einstellungen/benachrichtigungen`), auch über das Menü an deinem Namen und am Handy unter „Mehr“. Jedes Konto hat eigene
Empfänger, Regeln und Ruhezeiten; kein Konto sieht die Empfänger eines anderen, auch ein Verwalter nicht.

## Kurzanleitung

1. **Einstellungen → Benachrichtigungen** öffnen und den Anlass wählen („Benachrichtige mich, wenn …“).
2. Unter „Empfänger eintragen“ den Dienst wählen, Zugangsdaten eintragen (Tabelle unten) und festlegen, wie viel die Nachricht verrät.
3. Speichern: Eine Testmeldung geht hinaus. Kommt sie an, ist der Empfänger fertig.
4. Weitere Anlässe einschalten, wenn dich noch etwas interessiert.
5. Bei einem eigenen Server fragt Lotwise den Verwalter beim Speichern, ob er erlaubt ist.

## Anlass und Empfänger

Zuerst wählst du den Anlass („Benachrichtige mich, wenn …“). Weiß Lotwise noch nicht, wohin es schreiben soll, fragt es danach
„Wohin sollen wir schreiben?“. Der Anlass ist dann schon gespeichert; ohne Empfänger steht alles nur im Verlauf.

„Empfänger eintragen“ fragt zuerst nach dem Dienst und zeigt erst danach, was er braucht, jedes Feld mit einer Erklärung; dazu wählst du,
wie viel die Nachricht verrät. Danach geht eine Testmeldung
hinaus; kommt sie an, ist alles richtig. Die Zugangsdaten zeigt Lotwise danach nie wieder, nur eine kurze Erkennung
(z. B. „ntfy · Thema …k3“). Ändern heißt neu eingeben. Scheitert die Testmeldung, steht der
Grund am Empfänger, bis eine ankommt. Lehnt Lotwise deine Eingaben ab, bleiben sie im Fenster stehen; beim Abbrechen fragt es nach.

| Dienst | Was du brauchst | Server |
|---|---|---|
| Pushover | Nutzerschlüssel (Startseite nach der Anmeldung) und das API-Token einer eigenen Anwendung | fest |
| ntfy | ein Thema, das niemand erraten kann; ein Token, wenn das Thema geschützt ist | ntfy.sh oder ein eigener Server, z. B. `https://ntfy.example.org` (im eigenen Netz auch `http://`, siehe unten) |
| Gotify | Server und das Token einer Anwendung | eigener Server, z. B. `https://gotify.example.org` |
| Telegram | Bot-Token von @BotFather und die Chat-ID deines Chats mit dem Bot | fest |
| Mail | SMTP-Server, Benutzer, Passwort, Absender, Empfänger (verschlüsselt, Port 587 oder 465) | eigener Server, z. B. `mail.example.org` |
| Andere | eine Apprise-Adresse, z. B. `discord://…`, `matrixs://…@matrix.example.org/…`, `json://hook.example.org/…` | je nach Dienst; auf eigene Server nur für Verwalter |

Ein eigener Server (ntfy, Gotify, Mail und andere) muss **erlaubt** sein. Bist du Verwalter, also auch, wenn du Lotwise
allein betreibst, fragt Lotwise dich beim Speichern und trägt genau diesen Server mit seinem Port für diesen Dienst ein; deine
Eingaben bleiben stehen. Sonst nennt die Meldung die Zeile, die ein Verwalter in die Liste **erlaubter eigener Server**
einträgt (unten).

## Wie viel eine Nachricht verrät

Je Empfänger wählst du eine Stufe:

| Stufe | Inhalt | Beispiel (erfunden) |
|---|---|---|
| Mit Beträgen | alles, auch Euro-Werte, Gewinne, Erträge | „Dividende von Muster AG eingegangen: 12,34 € am 21.12.2026.“ |
| Nur Prozente (Vorgabe) | Papiername, Prozente, Kurs je Stück, deine Marken; keine Werte, Gewinne oder Erträge in Euro | „Dividende von Muster AG eingegangen am 21.12.2026.“ |
| Nur Hinweis | nur, dass es etwas gibt | „Lotwise: 1 neue Meldung.“ |

Jede Nachricht endet mit einem Link in die App (`…/#meldung/<nummer>`). Er nennt kein Papier und braucht die normale
Anmeldung; dort steht die Meldung vollständig. „Mit Beträgen“ passt zu einem Dienst, den du selbst betreibst.

## Regeln

Eine Regel sagt, wann Lotwise schreibt, z. B. „Wenn eine neue Frage zu deinen Belegen auf dich wartet“. Was es beim Anlegen
einer Regel schon gibt, meldet Lotwise nie (ein Beleg, der da noch offen ist, meldet sich, sobald er gebucht ist); nach einem großen Import kommen keine tausend Nachrichten, sondern eine:
„300 Belege eingetragen, 4 neue Fragen.“ Was Lotwise dabei von selbst getan hat, steht in derselben Nachricht: „Von selbst: 1 Depot, 14 Papiere, 9 Buchungen aus Kontoauszügen.“ Geschieht so etwas, ohne dass du gerade etwas hochgeladen hast (nach dem Kurslauf, nach einem Update oder weil du eine Frage beantwortet hast), steht es immer im Verlauf, auch ohne Regel und in der Pause, gebündelt in einer Meldung mit dem Weg zur Liste. Nach außen geht es nur mit der Regel für eingetragene Belege. Fragen, die sich von selbst lösen, melden sich nicht. Jede Regel meldet ein Ereignis genau einmal, auch nach einem Neustart.

Kursregeln gelten für ein Papier, das du hältst, und prüfen Schlusskurse nach dem abendlichen Kurslauf, auf Wunsch auch
[Kurse tagsüber](#kurse-tagsüber):

- **Kursmarke:** Der Kurs schließt über oder unter deiner Marke. Danach meldet sich die Regel erst wieder, wenn der Kurs um den
  Abstand (Vorgabe 2 % der Marke) zurückgegangen war; pendelt er um die Marke, bleibt es bei einer Nachricht. Nach einem Split
  rechnet Lotwise die Marke um; in der Liste der Regeln steht weiter die ursprüngliche.
- **Tagesveränderung:** Der Kurs ändert sich an einem Tag um mindestens x Prozent, nach oben oder unten.
- **Abstand zum Höchststand:** Der Kurs schließt mindestens x Prozent unter dem höchsten Schlusskurs seit deinem ersten offenen Kauf,
  nach einer Abspaltung oder einem Bezugsrecht seit diesem Tag.

Erst ein neuer Schlusskurs nach dem Anlegen zählt; der Preis, zu dem du selbst gekauft oder verkauft hast, ist keiner. Hast du das Papier verkauft oder gibt es keinen Kurs, ruht die Regel. Holt
ein Kurslauf mehrere Tage nach, prüft Lotwise jeden davon und nennt den Tag; älter als eine Woche meldet nur noch der letzte Kurs.
Einen ungewöhnlich großen Sprung hält Lotwise zuerst für fraglich; bestätigt ihn der nächste Kurslauf, kommt die Nachricht dann.

Kapitalmaßnahmen lösen nichts aus: Solange zu dem Papier eine Frage dazu offen ist (Split, Abspaltung, Bezugsrecht), ruht die Regel,
und nach deiner Antwort kommt nichts Altes nach. Auch der Kurssprung am Tag einer gebuchten Kapitalmaßnahme meldet nicht.

- **Ertrag eingegangen:** Eine Dividende, Ausschüttung, eine Zinszahlung oder eine Kapitalrückzahlung ist gebucht, aus einem Beleg, einem
  Import oder von Hand.
- **Ertrag ausgeblieben:** Im selben Monat des Vorjahrs kam eine Ausschüttung, dieses Jahr vom Monat davor bis zum Monat danach
  keine. Lotwise prüft das am Ersten danach. Hat eine Firma ihren Zahlmonat verschoben, ist die Meldung harmlos.
- **Jahrestag:** Ein Kauf, den du noch hältst, wird ein Jahr alt, für alle Käufe oder nur für einen.
- **Rückblick:** Am ersten Tag nach einem Monat oder Quartal: Gewinn, Erträge und Wert am Ende dieses Zeitraums. Erträge
  sind Dividenden, Zinsen und Ausschüttungen nach Steuern; Kapitalrückzahlungen und Papiere aus einer Abspaltung stecken nur im Gewinn. Fehlen
  dafür Kurse oder ist eine Frage zu einer Kapitalmaßnahme offen, sagt die Nachricht das und lässt die betroffene Zahl weg.

Regeln zu Gewinn und Depot nennen dieselben Zahlen wie die App: Gewinn und Rendite (Gewinn geteilt durch den
Kaufpreis) der Papiere wie die Seite „Papiere“, im Rückblick die Rendite wie die Angabe „im Jahr“ der Übersicht für diesen Zeitraum. Bei einem
Depot und bei allem zusammen gehören, wie in der Übersicht, Steuern und Entgelte ohne Papier zum Gewinn (Depotentgelt,
Steuererstattung); auf der Seite „Papiere“ steht das unter der Summe. Zinsen und Entgelte
deiner Bankkonten zählen nicht mit, auch wenn die Übersicht sie bei lückenlosen Kontoauszügen einrechnet: Sonst spränge der Gewinn,
sobald ein Auszug fehlt oder dazukommt. Sie rechnen deshalb immer nach Steuern und mit Erträgen, auch
wenn du auf einer anderen Seite einen Schalter umgestellt hast; die Nachricht sagt es dazu:

- **Gewinn:** Der Gewinn eines Kaufs, eines Papiers, eines Depots oder von allem erreicht x Euro oder x Prozent Rendite. Oder: Er war im Minus
  und kommt wieder auf null (wieder beim Kaufpreis); dafür muss er vorher um den Abstand (Vorgabe 1 Prozentpunkt) im Minus gewesen sein.
- **Höchststand des Depots:** Die Wertentwicklung erreicht einen neuen Höchststand. Danach meldet sich die Regel erst wieder, wenn sie um
  den Abstand (Vorgabe 1 %) darunter lag; sonst käme in guten Wochen jeden Tag eine Nachricht.
- **Rückgang des Depots:** Die Wertentwicklung liegt mindestens x Prozent unter ihrem Höchststand.
- **Anteil am Depot:** Ein Papier macht mindestens x Prozent vom Wert deines ganzen Depots aus.

Papiere, deren Kaufpreis fehlt, zählen im Depotwert, bei Höchststand, Rückgang und Anteil mit, denn dafür reichen Stückzahl und Kurs.
Im Gewinn fehlen sie; Gewinnmeldung und Rückblick sagen dann, wie viele es sind.

Mit Wertentwicklung ist nicht der Wert des Depots gemeint, sondern wie sich das Angelegte entwickelt hat: Ein Kauf ist kein
Höchststand, ein Verkauf kein Rückgang. Erträge zählen nach Steuern am Ex-Tag mit, denn an dem fällt der Kurs; die Steuer auf einen Verkauf zählt wie der Verkauf selbst nicht.
Wie bei den Kursregeln zählt erst ein neuer Schlusskurs nach dem Anlegen, und solange zu einem Papier darin eine Frage zu einer
Kapitalmaßnahme offen ist, ruht die Regel. „Nur Prozente“ nennt auch hier keinen Betrag und nicht den Namen eines Depots.

Am schnellsten legst du solche Regeln dort an, wo du gerade bist: „Benachrichtigen, wenn …“ steht am Rechner oben rechts und am Handy unter den Zahlen auf der Seite eines Papiers (die Marke ist mit
dem letzten Kurs vorbelegt), bei den Dividenden, bei den Belegen, beim Vergleich mit der Bank und in der Übersicht (dort für das
gewählte Depot oder alles; mit anderen Filtern gibt es den Knopf nicht). An einem Kauf heißt es „Am Jahrestag benachrichtigen“ und „Bei Gewinn benachrichtigen …“. Der Dialog zeigt an einem Beispiel, wie die
Nachricht bei jedem Empfänger aussieht. Gibt es mehrere Empfänger, gehen Nachrichten an alle oder nur an bestimmte. Der Abstand bis zur
nächsten Nachricht und ein eigener Name stehen unter „Genauer einstellen“.

Eine Regel lässt sich pausieren (ein Tag, eine Woche). Während der Pause wertet Lotwise weiter aus, sendet aber nichts;
nach der Pause kommt nichts Altes nach. Was beim Pausieren, Löschen einer Regel oder Abschalten eines Empfängers schon wartet,
verfällt; der Verlauf vermerkt es. Scheitern bei einem Empfänger mehrere Nachrichten hintereinander, jede samt ihren
Wiederholungen, gilt er als gestört: fünf Nachrichten, oder drei, wenn das schon einen Tag dauert. Kommt eine dazwischen an oder
liegen mehr als zwei Tage zwischen zwei Fehlschlägen, beginnt die Zählung neu. Einen
gestörten Empfänger benutzt Lotwise nicht mehr und zeigt es oben in der App. Eine erfolgreiche Testmeldung hebt das auf.

Nach einem Update prüft Lotwise die Belege neu. Daraus entstehen keine Meldungen über schon gebuchte Belege; neue Fragen kommen
gesammelt („Nach dem Update: 3 neue Fragen“).

Kommt eine Nachricht sicher nicht an (Server nicht erreichbar, klare Ablehnung), versucht Lotwise es nach 1, 5, 15 und 60
Minuten noch einmal. Ging sie hinaus und nur die Antwort des Dienstes fehlt, steht im Verlauf „vielleicht nicht angekommen“,
und Lotwise wiederholt sie nicht: lieber einmal zu wenig als doppelt.

## Kurse tagsüber

Kursregeln (Marke, Tagesveränderung, Abstand zum Höchststand) können auch während des Handels prüfen, etwa alle zehn Minuten. Die
Kurse kommen aus den Handelsdateien der Deutschen Börse und sind **15 Minuten verzögert**. Von selbst passiert nichts:

1. Ein **Verwalter** liest unter **Einstellungen → Papiere & Kurse**, Abschnitt „Kurse tagsüber“, die Bedingungen der Deutschen Börse und bestätigt sie. Vorher geht
   keine einzige Anfrage dorthin. Die Kurse sind kostenlos, solange du sie nicht verkaufst oder weitergibst. Ändern sich die
   Bedingungen in einer neuen Fassung von Lotwise, ruht der Abruf bis zur neuen Bestätigung; der Haken lässt sich jederzeit zurücknehmen.
   Holst du die Anmeldung aus einer nächtlichen Sicherung zurück, ist der Haken weg und muss neu gesetzt werden. Spielst du dagegen das
   ganze Volume zurück, gilt der Stand von damals: Hattest du die Bestätigung seitdem zurückgenommen, nimm sie danach noch einmal zurück.
2. Jedes **Konto** schaltet es unter **Einstellungen → Benachrichtigungen** für sich ein („Kursregeln auch tagsüber prüfen“).

Lotwise sucht für jedes Papier mit einer aktiven Kursregel den Börsenplatz: zuerst Tradegate, dann Xetra, dann Frankfurt. Der erste, an dem es
gehandelt wird, bleibt sein Platz. An jeder Kursregel steht, ob und wo sie tagsüber prüft oder warum nur am Abend.

**Nur am Abend** prüft Lotwise weiter:

- Fonds, Anleihen, Zertifikate und Hebelprodukte sowie Papiere, deren Kurs von der Bank kommt. Zertifikate werden an anderen Plätzen
  gehandelt, deren Dateien Lotwise nicht liest.
- Papiere, die an keinem der drei Plätze gehandelt werden. Lotwise sucht fünf Kalendertage lang (Wochenenden und Feiertage zählen mit) und
  eine Woche nach Beginn der Suche noch einmal.
- Kursmarken, die nicht in Euro gelten, z. B. in Dollar für eine US-Aktie. Wähle beim Anlegen „in Euro“, wenn die Marke auch tagsüber gelten soll.
- Alles außer den Kursregeln: Gewinn, Depot, Anteil und Rückblick rechnen immer mit Schlusskursen.

Eine Nachricht aus einem Kurs tagsüber nennt immer Platz, Uhrzeit und Verzögerung: „Muster AG über deiner Marke 105,00 €: Kurs 105,30 €
um 14:20 am 22.12.2026 (Tradegate, 15 Minuten verzögert).“ Für den Kurs gilt die Stufe des Empfängers wie sonst auch. Hat eine Regel
tagsüber gemeldet, meldet der Schlusskurs am Abend dasselbe nicht noch einmal. Tagesveränderung und Abstand zum Höchststand vergleichen
mit Schlusskursen in Euro; bei einem Papier, das in einer anderen Währung notiert, sind sie mit dem Kurs der Europäischen Zentralbank umgerechnet.

Ein Kurs zählt nur, wenn der Handel höchstens 45 Minuten her ist. Außerhalb der Benachrichtigungen steht der letzte Kurs nur auf der Seite des Papiers.
Übersicht, Wertpapiere, Wert, Gewinn, Rendite und Exporte rechnen nie damit; mit dem Kurslauf am Abend werden
die Kurse tagsüber gelöscht, und bis zum nächsten Handelstag fragt Lotwise nicht mehr. Stellst du `LOTWISE_ZEIT_KURSE` auf eine Uhrzeit vor 17:30, gilt dieser Lauf
nicht als Abend.

Liegt ein Kurs mehr als 25 % neben dem letzten Schlusskurs, löst er keine Regel aus: Es kann ein Ausreißer sein oder ein Split, der noch nicht
gebucht ist. Zeigt der nächste Kurs, den Lotwise abholt, denselben Sprung, bekommst du einmal je Papier und Tag die Nachricht „ungewöhnlicher Kurs,
bitte prüfen“ auf den Empfängern deiner Kursregeln für dieses Papier. Auch am Abend zählt ein so großer Sprung erst, wenn ihn der nächste
Schlusskurs bestätigt. Solange zu dem Papier eine Frage zu einer Kapitalmaßnahme offen ist oder der Vergleich mit der Bank einen Split vorschlägt,
prüft Lotwise tagsüber nicht; das steht dann an der Regel.

Was hinausgeht: Lotwise lädt die Liste der Dateien und je Handelsminute eine Datei mit den Geschäften **aller** Papiere eines Platzes. Welche Papiere du
hältst, steht in keiner Anfrage; die Börse sieht nur die Internetadresse deines Servers und den Namen „Lotwise“. Erlaubt sind genau zwei Rechner:
`mfs.deutsche-boerse.com` und `storage.googleapis.com`, wohin die Börse jeden Download weiterleitet. Ohne passende Kursregel, am Wochenende, an
Feiertagen (nach 45 Minuten ohne jeden Handel in den gelesenen Dateien) und außerhalb der Handelszeit geht keine Anfrage hinaus. An einem ganzen Handelstag sind es für Tradegate höchstens
rund 960 Anfragen an die Börse und rund 35 MB, mehr als 3000 am Tag macht Lotwise nie. Kommen die Dateien einmal verspätet, fragt Lotwise weiter, bis sie da sind. Ruht ein Platz, steht der Grund unter **Einstellungen → Benachrichtigungen**.
Ist die Börse dreimal hintereinander nicht zu erreichen, etwa weil dein Internet ausgefallen ist, macht Lotwise dort eine Stunde Pause und versucht es
wieder. Sagt die Börse, dass es zu viele Anfragen sind, ist bis zum nächsten Tag Schluss; ebenso an einem Platz, der dreimal hintereinander ablehnt
oder Unlesbares schickt. Die Regeln prüfen dann am Abend.

## Nachtruhe und Häufigkeit

- **Ruhezeit** (Vorgabe 22:00 bis 7:00, Ortszeit der App): Was in dieser Zeit entsteht, kommt am Ende der Ruhezeit als eine
  Nachricht. Meldungen aus dem nächtlichen Kurslauf kommen also morgens.
- **Zusammenfassen** (Vorgabe 5 Minuten): Was kurz nacheinander entsteht, kommt in einer Nachricht.
- **Nach einem Ausfall:** War Lotwise aus, gilt die Ruhezeit auch für alles, was dann nachkommt. Was schon vorher wartete und
  älter als ein Tag ist, kommt zusammen in einer Nachricht („3 Meldungen während der Pause“).
- **Höchstzahl** (Vorgabe 10 Nachrichten je Tag und Empfänger): Darüber wird bis zum nächsten Morgen gesammelt.
- **Alle Benachrichtigungen aus** (eigene Tafel „Alle Benachrichtigungen“, der Haken gilt sofort): Ab dem Umschalten verlässt nichts mehr den Server, auch keine Testmeldung und nichts, was schon
  wartet. Wartendes verfällt mit einem Vermerk im Verlauf und kommt nach dem Einschalten nicht nach. Der Verlauf in der App
  zeigt weiter, was entstanden wäre. Eine Regel, die nur einmal meldet, ist dadurch nicht verbraucht: Sie wartet, bis sie wirklich
  melden kann. Nur eine Nachricht, die in diesem Moment gerade hinausgeht, ist nicht mehr aufzuhalten.

## Erlaubte eigene Server

Ein Empfänger mit frei wählbarem Server könnte Lotwise dazu bringen, Adressen in deinem eigenen Netz aufzurufen (Router,
NAS, andere Container). Deshalb gilt:

- Dienste mit festem Server (Pushover, Telegram, Discord, ntfy.sh) darf jedes Konto eintragen.
- Eigene Server nur, wenn sie auf der Liste stehen. Die Liste pflegt ein Verwalter unter **Einstellungen → Benachrichtigungen**; dazu kommt, was
  der Betreiber in `LOTWISE_MELDUNG_SERVER` vorgibt (mit Komma getrennt).
- **Was ein Eintrag erlaubt:** Alle Konten dürfen über Lotwise Nachrichten an diesen Rechner senden, und zwar an genau einen
  Port. Ohne Angabe ist das 443; jeden anderen schreibst du dazu: `Name:Port`. Dahinter kann der Dienst stehen, für den der
  Eintrag gilt (`ntfy`, `gotify`, `mail` oder `apprise`). Beispiele: `ntfy.example.org`, `nas.example.org:8080 gotify`,
  `mail.example.org:587 mail`. Eine eingefügte Adresse mit `http://` oder `https://` liest Lotwise auch.
- **Ohne TLS und mit selbst signiertem Zertifikat:** Beides ist aus, bis ein Verwalter es für diesen einen Server erlaubt, im
  Dialog mit einem Haken oder in der Liste mit einem Wort hinter dem Dienst, z. B. `nas.example.org:8080 ntfy ohne-tls`.
  - `ohne-tls` („Ohne TLS erlauben“): Nachrichten und Zugangsdaten gehen unverschlüsselt durch dein Netz. Das geht nur, wenn
    der Name auf eine Adresse in deinem eigenen Netz zeigt, nie ins Internet.
  - `zertifikat-ungeprueft` („Zertifikat nicht prüfen“): Die Verbindung ist verschlüsselt, aber Lotwise merkt nicht, wenn sich
    ein anderer Rechner als dieser Server ausgibt. Besser ist ein Zertifikat, das überall gilt.

  Über eine Apprise-Adresse (`verify=no`, `mode=insecure`) lässt sich beides nicht einschalten, auch nicht von einem Verwalter.
- Gewöhnliche Konten erreichen eigene Server nur über ntfy, Gotify und Mail; dort gibt Lotwise Pfad und Methode vor. Eine
  freie Apprise-Adresse auf einen eigenen Server (Matrix, Signal-REST, Webhooks mit `json://` oder `form://`) darf nur ein
  Verwalter anlegen. Verliert ein Konto die Rechte als Verwalter, senden solche Empfänger nicht mehr.
- Vor jedem Versand löst Lotwise den Namen auf. Zeigt er auf Loopback, Link-Local (auch 169.254.169.254), ein privates
  Netz oder eine andere nicht öffentliche Adresse, wird nur gesendet, wenn genau dieser Server mit diesem Port auf der
  Liste steht.
- Die Liste liegt in `/daten/meldungen-server.json`; bei jeder Änderung bleibt die vorige Fassung als
  `meldungen-server.json.vorher` daneben. Ist die Datei nicht lesbar, überschreibt Lotwise sie nicht: Eigene Server bleiben
  gesperrt (außer denen aus `LOTWISE_MELDUNG_SERVER`), Nachrichten dorthin warten, und Verwalter sehen einen Hinweis unter
  **Einstellungen → Benachrichtigungen**. Wie du sie wiederherstellst, steht unten.
- Keine Konfigurationsdateien von Apprise, keine Anhänge, keine Dateipfade.

- Weiterleitungen folgt Lotwise nicht. Leitet dein Server von `http://` auf `https://` um, trage gleich die Adresse mit
  `https://` ein.
- Von einer Apprise-Adresse nimmt Lotwise nur bekannte Dienste und wenige Zusätze hinter dem Fragezeichen an; alles andere
  wird abgelehnt.

Was bleibt: Die Namensauflösung kann sich zwischen Prüfung und Versand ändern. Wer das ausschließen will, erlaubt dem
Container nur den Weg zu den Diensten, die er wirklich nutzt.

## Zugangsdaten, Schlüssel und Sicherung

Die Zugangsdaten der Empfänger liegen verschlüsselt (AES-GCM) in `nutzer/<id>/meldungen.sqlite`. Der Schlüssel liegt nicht
in einer Datenbank:

- Vorgabe: `/daten/geheim/meldewege.schluessel`, beim ersten Bedarf angelegt, nur für den Container-Nutzer lesbar.
- Besser, wenn du das Volume außer Haus sicherst: `LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI` auf eine Datei außerhalb des
  Volumes, z. B. ein Docker-Secret mit 64 Hexziffern (`openssl rand -hex 32`). Fehlt die genannte Datei, startet Lotwise
  nicht.

Die nächtliche Sicherung (`/daten/sicherung`) kopiert die Datenbanken, also nur den verschlüsselten Text, und die Liste
erlaubter eigener Server (`/daten/sicherung/meldungen-server`, 7 tägliche und 12 monatliche Fassungen). **Ehrlich:** Wer
das ganze Volume sichert, sichert mit der Vorgabe-Datei auch den Schlüssel mit; wer beides hat, kann die Zugangsdaten lesen.
Der Gesamtexport eines Kontos enthält keine Meldungen und keine Zugangsdaten.

Ist die Schlüsseldatei leer oder beschädigt, legt Lotwise keine neue an, sondern nennt die Datei auf der Seite Benachrichtigungen (bei
einer selbst angegebenen Datei schon beim Start); Nachrichten warten so lange. Spiele die Datei aus deiner Sicherung
zurück. Gibt es keine, lösche sie: Lotwise erzeugt eine neue, und du gibst die Zugangsdaten der Empfänger neu ein.

Geht der Schlüssel verloren, bleiben Regeln und Verlauf; die Empfänger stehen auf „Zugangsdaten neu eingeben“.

**Zurück auf eine nächtliche Kopie:** `python -m lotwise wiederherstellen <Konto> <Tag>` holt mit dem Depot auch die Empfänger, Regeln
und den Verlauf dieses Tages zurück. Gab es damals noch keine, bleiben die jetzigen stehen; der Befehl sagt es dir.

**Zurück auf die vorige Lotwise-Version:** Die Schritte stehen im [README](../README.de.md#zurück-auf-die-vorige-version). Hat das Update
die Meldungen umgestellt und die Sicherung von davor enthält noch keine, öffnet die vorige Version sie nicht: Das Depot läuft, die Meldungen
schweigen. Vor dem Umstellen hat Lotwise eine Kopie angelegt; `python -m lotwise wiederherstellen` zeigt sie als „Meldungen zu Konto 1“,
und `python -m lotwise wiederherstellen meldungen-1 <Stand>` holt sie zurück.

**Sicherung zurückgespielt oder Gesamtexport eingespielt:** Lotwise erkennt das und sendet nichts, was im alten Stand noch
wartete; der Verlauf vermerkt es. Alles, was in diesem Stand schon da ist, gilt als bekannt und meldet nichts. Regeln,
Empfänger und Einstellungen (auch „Kursregeln auch tagsüber prüfen“) bleiben, wie sie im Stand der Sicherung waren; Kurse tagsüber von damals
verwirft Lotwise. Der Gesamtexport enthält nichts davon. Die kleine Datei `/daten/meldungen.marke` hilft beim Erkennen; lass sie
liegen und sichere sie mit. Kopierst du das Volume auf einen anderen Rechner, gilt das ebenso als zurückgespielt.

**Liste erlaubter Server wiederherstellen:** `python -m lotwise wiederherstellen server <Tag>` holt eine nächtliche Fassung zurück
(bei gestopptem Lotwise). Oder kopiere die vorige Fassung (`/daten/meldungen-server.json.vorher`) nach
`/daten/meldungen-server.json`. Willst du neu anfangen, lösche
die unlesbare Datei und trage die Server in der App wieder ein. Beides gilt sofort, ohne Neustart; was gewartet hat, geht
danach hinaus. Die Datei `/daten/meldungen.json` enthält nur, wann Lotwise zuletzt lief und zuletzt aus war; sie braucht keine Sicherung.

Im Log stehen nie Adressen, Tokens, Papiere oder Beträge, nur Aufgabe, Anzahl und Fehlerklasse.

## Für Betreiber

Diese Einstellungen gehören in die Datei `.env` neben `compose.yml`, danach `docker compose up -d`:

| Variable | Vorgabe | Bedeutung |
|---|---|---|
| `LOTWISE_MELDUNGEN` | `an` | `aus` schaltet Seite, Routen und Aufgaben ab |
| `LOTWISE_MELDUNGEN_TROCKEN` | `0` | `1`: nichts geht hinaus, Sendungen stehen im Verlauf als „nur Probe“ |
| `LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI` | `/daten/geheim/meldewege.schluessel` | Schlüssel der Zugangsdaten |
| `LOTWISE_MELDUNG_SERVER` | leer | erlaubte eigene Server zusätzlich zur Liste in der App |
| `LOTWISE_ZEIT_MELDUNGEN_TERMINE` | `08:00` | tägliche Prüfung der Termine und Aufräumen des Verlaufs (älter als 400 Tage) |
| `LOTWISE_KURSE_TAG` | `an` | `aus` verbietet Kurse tagsüber ganz: keine Einstellung in der App, kein Abruf. `an` allein ruft noch nichts ab |
| `LOTWISE_KURSE_TAG_TAKT` | `600` | Sekunden zwischen zwei Abrufen tagsüber, mindestens 300 |

Der **Trockenmodus** ist für Proben gedacht: Regeln werten aus, der Verlauf füllt sich, aber keine Nachricht verlässt den
Server. Eine Testmeldung sagt dann, dass nichts gesendet wurde, und hebt keine Störung auf. `LOTWISE_MELDUNGEN=aus` blendet alles aus; vorhandene Daten bleiben in `meldungen.sqlite` liegen.

Lotwise wertet einmal je Minute aus, und nur für Konten, deren Daten sich geändert haben und seit einer Minute ruhig sind;
das Speichern in der App wird dadurch nicht langsamer. Apprise lädt erst, wenn der erste Empfänger
angelegt oder die erste Nachricht gesendet wird (etwa 20 MB Speicher mehr).

# KI-Zugang

Ein KI-Programm auf deinem Rechner kann über das Protokoll MCP in deinem Depot lesen und, wenn du es erlaubst, auch buchen, Fragen der
Prüfliste klären und Belege einlesen. Es arbeitet über dieselben Wege wie die Oberfläche: Was dort geprüft wird, wird auch hier geprüft.

Ohne einen Zugangsschlüssel, den du selbst anlegst, kommt kein Programm an dein Depot. Lotwise ruft von sich aus keinen KI-Dienst auf.

## Was hinausgeht und was nicht

Was ein KI-Programm liest, geht an den Anbieter dieses Programms. Lotwise begrenzt deshalb, was es herausgibt:

| Angabe | An das KI-Programm |
|---|---|
| Verwendungszweck, Empfänger und Notizen zu Kontobewegungen | nie |
| IBAN, volle Depot- und Kontonummern, Steuer-ID | nur die letzten zwei Ziffern |
| Name deines Lotwise-Kontos und deine Zeilen unter „Was nie an ein KI-Programm geht“ | ersetzt durch „[Inhaber]“ |
| Beträge und Stückzahlen | nur bei einem Schlüssel mit „Beträge sichtbar“ |
| Kurse je Stück, Prozente, Kaufdaten, Namen der Wertpapiere | immer |

Zwei Grenzen solltest du kennen:

- **„Beträge verborgen“ ist ein Sichtschutz, keine Garantie.** Lotwise lässt die Beträge im Server weg, nicht erst im Programm. Aus Kursen,
  Prozenten und Daten lässt sich trotzdem manches schließen. In freien Texten (Notizen, Hinweise aus Belegen) erkennt Lotwise Beträge an ihrer
  Schreibweise.
- **Namen und Anschrift erkennt Lotwise nur, wenn du sie einträgst.** Trage unter Einstellungen › MCP deinen vollen Namen, deine Anschrift
  und andere Namen ein, die in Belegen oder Notizen stehen können, eine Angabe je Zeile.

Auf demselben Rechner kann ein KI-Programm mit weiteren Rechten auch anderes lesen, zum Beispiel PDF-Dateien in deinen Ordnern. Davor schützt
Lotwise nicht.

## Einschalten und Schlüssel anlegen

1. Öffne Einstellungen › MCP und setze den Haken bei „KI-Programme dürfen …“.
2. Klicke auf „Schlüssel anlegen“. Gib ihm einen Namen, an dem du Programm und Rechner erkennst, und wähle:
   - **Nur lesen**, **Lesen und ändern** oder **Lesen und ändern, auch ohne Rückweg**. Nur lesen reicht, um das Depot erklären zu lassen; zum
     dritten Recht siehe „Was das Programm tun kann“.
   - **Beträge verbergen**: ab Werk an. Zum Buchen von Beträgen, für Importe und genaue Auswertungen muss das Programm sie sehen.
   - **Gültig**: danach ist der Schlüssel ungültig, und du legst einen neuen an.
3. Bestätige mit deinem Passwort. Ein Konto ohne Passwort braucht dafür eine frische Anmeldung über SSO.
4. Kopiere den Schlüssel sofort. Lotwise zeigt ihn nur dieses eine Mal und speichert nur eine Prüfsumme.

Nimm je Programm und Rechner einen eigenen Schlüssel. Gib ihn niemandem und schreibe ihn nicht in ein Gespräch mit dem Programm.

## Claude Code

Lotwise zeigt nach dem Anlegen den fertigen Befehl. Er sieht so aus:

```sh
claude mcp add --transport http --scope user lotwise https://lotwise.example.org/mcp --header "Authorization: Bearer DEIN-SCHLÜSSEL"
```

1. Füge ihn in ein Terminal auf deinem Rechner ein.
2. Starte Claude Code neu und gib `/mcp` ein. Dort steht `lotwise` als verbunden.
3. Frag zum Beispiel: „Was ist in Lotwise gerade offen?“

Der Schlüssel steht danach lesbar in der Einstellungsdatei von Claude Code in deinem Benutzerordner und vielleicht im Verlauf des Terminals.
Einen neuen Schlüssel trägst du ein, indem du zuerst `claude mcp remove --scope user lotwise` aufrufst.

Die Arbeitsanleitungen von Lotwise bekommt Claude Code als Skills gleich mit, siehe „Skills direkt von Lotwise“.

## Claude Desktop

1. Lade unter Einstellungen › MCP › Claude Desktop die Erweiterung `lotwise.mcpb` herunter.
2. Öffne die Datei mit Claude Desktop (Doppelklick, oder in den Einstellungen unter Erweiterungen) und klicke auf Installieren.
3. Die Adresse ist schon eingetragen. Füge deinen Zugangsschlüssel ein; Claude Desktop bewahrt ihn als vertrauliche Angabe auf.
4. Freiwillig: Wähle einen Ordner mit Belegen. Nur daraus kann das Programm Dateien (PDF, ZIP, CSV) an Lotwise übertragen.
5. Schalte die Erweiterung ein und beginne ein neues Gespräch.

Die Erweiterung ist ein kleines Programm ohne fremde Pakete; es leitet nur zwischen Claude Desktop und deinem Lotwise weiter. Nach einem Update von
Lotwise lade sie bei Bedarf neu herunter.

Damit das Programm die Regeln von Lotwise von Anfang an kennt, kannst du die Arbeitsanleitungen als Skills hinzufügen: auf derselben Seite
herunterladen und in Claude Desktop, ohne sie zu entpacken, bei den Skills hochladen. Das ist freiwillig: Dieselben Texte liefert auch das Werkzeug
`anleitung`.

## Skills direkt von Lotwise

Ein Skill ist eine Arbeitsanleitung, die das KI-Programm von selbst lädt, wenn sie zu deiner Frage passt. Lotwise hat acht davon, zum Beispiel für den
ersten Import, offene Fragen, fehlende Kurse und den Vergleich mit der Bank. Programme, die Skills über MCP kennen, holen sie direkt aus Lotwise. Du
musst dann nichts hochladen, und nach einem Update von Lotwise ist die neue Fassung da.

| Programm | Skills |
|---|---|
| Claude Code ab 2.1.331 im Terminal, in VS Code und im Bereich „Code“ der Desktop-App (Sitzung auf deinem Rechner) | direkt von Lotwise |
| Claude Code mit `claude -p`, eigene Programme mit dem SDK dazu | nicht als Skills; das Werkzeug `anleitung` liefert dieselben Texte |
| Claude Desktop mit der Erweiterung `lotwise.mcpb` | hochladen wie oben, oder das Werkzeug `anleitung` |
| Andere Programme | wenn sie die MCP-Erweiterung `io.modelcontextprotocol/skills` kennen; sonst als Prompts oder mit dem Werkzeug `anleitung` |

- **Ansehen:** Gib in Claude Code `/mcp` ein, wähle `lotwise` und dann „View skills“. Mit `/lotwise:lotwise-kurse` rufst du einen Skill selbst auf.
- **Rückfrage:** Je nach Einstellung fragt Claude Code, bevor es einen Skill lädt, und nach einem Update von Lotwise noch einmal.
- **Team und Enterprise:** Dort muss die Organisation Skills von MCP-Servern vielleicht erst einschalten.
- **Doppelt:** Hast du die Skills in Claude Code schon selbst abgelegt, erscheinen sie zweimal. Lösche dann die eigenen.

Die Skills enthalten nur allgemeine Regeln und erfundene Beispiele, nie etwas aus deinem Depot. Ein Schlüssel mit „Nur lesen“ reicht.

## Andere Programme

Das Programm muss MCP über HTTP (Streamable HTTP) sprechen und einen festen Kopf mitschicken können:

- Adresse: `https://lotwise.example.org/mcp`
- Kopf: `Authorization: Bearer DEIN-SCHLÜSSEL`

Programme, die nur eine Anmeldung im Browser anbieten (OAuth) oder aus der Cloud zugreifen, können Lotwise nicht erreichen. Das gilt auch für die
Konnektoren von claude.ai und die Apps auf dem Handy.

## Was das Programm tun kann

Lesen: Überblick, Depots, Papiere, Buchungen, Belege, Erträge, Vergleich mit der Bank, offene Fragen, Auswertung. Mit „Lesen und ändern“ dazu: Fragen
beantworten, Buchungen anlegen und korrigieren, CSV-Dateien und Belege einlesen, Papiere und Kurse pflegen. Die ganze Liste steht in
[`lotwise/api_formate.md`](../lotwise/api_formate.md), Abschnitt 19.

- **Probelauf:** Jedes ändernde Werkzeug kann zuerst zeigen, was geschehen würde, ohne etwas zu ändern. Verlange das bei allem, was dir wichtig ist.
- **Rückweg:** Jede Antwort nennt, wie sich die Änderung zurücknehmen lässt, oder sagt, dass es keinen Rückweg gibt. Was Lotwise von selbst
  getan hat (Depot angelegt, Konto zugeordnet, Papier angelegt, Split oder Zeile eines Kontoauszugs gebucht), ist als solches erkennbar, und daneben steht
  der Aufruf, der es zurücknimmt, wenn dieser Schlüssel ihn gehen darf. Danach steht die Frage wieder da. Ein Papier wird stattdessen mit dem richtigen zusammengeführt.
  Papier, Split und Zeile darf jedes Programm mit „Lesen und ändern“ zurücknehmen. Für ein Depot oder Konto steht
  dort: „Das Depot hat Lotwise von selbst zugeordnet; zurücknehmen kann es der Mensch in der Oberfläche oder ein Schlüssel mit dem Recht für
  Schritte ohne Rückweg.“
- **Schritte ohne Rückweg:** Ein Papier anlegen (auch durch einen Import), eine Depot- oder Kontonummer zuordnen oder ignorieren, eine ignorierte wieder öffnen, einen Kurs von Hand eintragen, einen
  Import löschen, eine Kennung ergänzen, einen Beleg hochladen, dessen Werte eine von Hand eingetragene Buchung ersetzen, einen Beleg neu lesen und
  manche Antworten auf Fragen lassen sich nicht zurücknehmen. Lotwise prüft das vor dem Speichern bei jedem ändernden Werkzeug am
  Ergebnis, auch was wartende Belege danach auslösen, und verlässt sich nicht auf Angaben des Programms. Das darf ein Programm nur, wenn du am Schlüssel „Lesen und ändern, auch ohne
  Rückweg“ gewählt hast. Ohne dieses Recht lehnt Lotwise ab und verweist auf die Oberfläche; zeigen, was geschähe, kann das Programm trotzdem.
  Der Grund: Ob es dich vorher fragt, entscheidet das Programm selbst, und ein Text in einem Beleg kann es dazu bringen, die Zustimmung zu
  behaupten.
- **Rückfrage:** Diese Schritte und das Außerkraftsetzen einer Buchung verlangen im Aufruf außerdem eine Bestätigung. Alles, was
  vorhandene Buchungen ändert, etwas löscht oder viele Buchungen auf einmal anlegt, ist für das KI-Programm als eingreifend gekennzeichnet:
  Erlaube solche Werkzeuge dort nicht dauerhaft, dann fragt es dich jedes Mal.
- **Neue Belege** bleiben gespeichert, auch wenn du ihre Buchung zurücknimmst; ganz löschen kannst nur du sie in Lotwise. Hochladen darf das Programm sie
  ohne das eigene Recht, solange sie nichts Vorhandenes ersetzen. Dass ein Beleg eine schon gebuchte Buchung bestätigt, ohne sie zu ändern, zählt nicht dazu.
- **Importe:** Was schon gebucht ist, bucht ein Import über den KI-Zugang nie noch einmal, auch wenn der Beleg dazu erst nach der Vorschau kam. Ähnliche
  Zeilen verlangen die Vorschau und eine Bestätigung. Löschen kann das Programm mit dem eigenen Recht nur Importe, deren Buchungen alle von seinem Schlüssel stammen.
- **Verlauf:** Unter Einstellungen › MCP steht, welcher Schlüssel wann was geändert hat, ohne Beträge und Texte. An der Buchung, der Korrektur und
  der beantworteten Frage steht „über KI-Zugang“ mit dem Namen des Schlüssels.

Texte in Belegen und Notizen können versuchen, einem KI-Programm Anweisungen zu geben. Lotwise kennzeichnet Text aus Dokumenten deshalb als Inhalt. Ein
vollständiger Schutz ist das nicht; prüfe, was das Programm ändern will.

## Beträge umstellen, widerrufen, abschalten

- **Beträge** lassen sich je Schlüssel jederzeit verbergen, das wirkt sofort. Zeigen verlangt dein Passwort. Was das Programm schon gelesen hat, bleibt
  gelesen.
- **Widerrufen** sperrt einen Schlüssel sofort und endgültig.
- **Der Haken „KI-Programme dürfen auf dieses Depot zugreifen“** lässt alle Schlüssel des Kontos ruhen, bis du ihn wieder setzt.
- Setzt ein Verwalter dein Passwort zurück oder sperrt dein Konto, sind alle Schlüssel widerrufen. Änderst du dein Passwort selbst, gelten sie
  weiter; Lotwise nennt dir direkt danach ihre Zahl und bietet an, alle zu widerrufen. Tu das, wenn jemand anderes Zugang gehabt haben könnte.
- Wird die Anmeldung aus einer Sicherung zurückgespielt, sind danach alle Schlüssel ungültig.

## Betrieb

`LOTWISE_KI=aus` schaltet den KI-Zugang auf dem ganzen Server ab; `/mcp` und den Bereich „MCP“ in den Einstellungen gibt es dann nicht. Vorgabe ist `an`: Offen ist er trotzdem erst, wenn ein
Konto ihn erlaubt und einen Schlüssel anlegt.

Grenzen je Schlüssel: 120 Aufrufe in der Minute, davon 30 ändernde (einen Skill zu laden zählt mit, die Liste der Skills oder Werkzeuge anzusehen nicht); 4 laufen zugleich, weitere warten kurz auf einen Platz; eine Datei höchstens 50 MB, und
von Dateien über 10 MB nur eine zugleich auf dem ganzen Server (Uploads in der Oberfläche zählen mit). Nach mehreren Versuchen mit falschem
Schlüssel wartet Lotwise wie bei der Anmeldung.

Gespeichert wird: in der Datenbank der Konten die Prüfsumme und die Einstellungen jedes Schlüssels und wie oft welches Werkzeug gelaufen ist und ein Skill geladen wurde (90 Tage); in
der Datenbank des Depots der Verlauf der Änderungen. Beides ist in der nächtlichen Sicherung, der Verlauf auch im Gesamtexport. Hochgeladene Dateien liegen
höchstens eine halbe Stunde in `/daten/ki-ablage`, bis ein Werkzeug sie einliest; sie sind in keinem Export.

### Im eigenen Netz

- Der Rechner mit dem KI-Programm muss Lotwise unter genau der Adresse aus `LOTWISE_BASIS_URL` erreichen. Eine andere Adresse (etwa die IP statt des
  Namens) weist Lotwise ab.
- Nimm https. Ohne https gehen Schlüssel und Antworten lesbar durchs Netz. Nur auf demselben Rechner (`localhost`) ist es unbedenklich;
  die Erweiterung für Claude Desktop sendet ohne https nirgendwo anders hin.
- **Eigenes Zertifikat:** Stammt es von einer eigenen Zertifizierungsstelle, muss der Rechner ihr vertrauen. Installiere ihr Zertifikat im
  Betriebssystem. Für Claude Code geht auch die Umgebungsvariable `NODE_EXTRA_CA_CERTS` mit dem Pfad der PEM-Datei, in der Erweiterung für Claude Desktop
  das Feld „Zertifikat deiner eigenen Zertifizierungsstelle“. Schalte die Prüfung von Zertifikaten nie ab.

### Reverse Proxy

- `Host` unverändert weiterreichen, bei nginx `proxy_set_header Host $http_host;`. Sonst antwortet Lotwise mit 421.
- Die Kopfzeilen `Authorization`, `MCP-Protocol-Version` und alle, die mit `Mcp-` beginnen, durchlassen.
- `Authorization` nicht ins Zugriffslog schreiben.
- Lesefrist mindestens 60 Sekunden, bei großen Belegen besser 120; Größe der Anfrage mindestens 51 MB.
- **Gleichzeitige Verbindungen nicht knapp begrenzen.** Ein KI-Programm ruft oft mehrere Werkzeuge auf einmal auf, und über HTTP/2 zählt nginx bei
  `limit_conn` jede gleichzeitige Anfrage als eigene Verbindung. Ein kleiner Wert je Adresse weist dann mitten in der Arbeit Aufrufe ab (503, je nach
  Einstellung 429), und die Oberfläche auf demselben Rechner zählt mit. Lotwise begrenzt `/mcp` schon selbst je Schlüssel. Am besten gilt `limit_conn`
  für `/mcp` deshalb nicht oder nur als weite Obergrenze: mindestens 100 je Adresse, bei mehreren Personen oder Rechnern hinter derselben Adresse
  entsprechend mehr. Dasselbe gilt für `limit_req`: Lass Spitzen zu (`burst` mit `nodelay`).

  ```nginx
  # Eine eigene Zeile limit_conn in einem location-Block ersetzt die des server-Blocks.
  location /mcp {
      limit_conn lotwise_je_adresse 200;
      proxy_pass http://lotwise:8000;
      proxy_set_header Host $http_host;
      proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
      proxy_read_timeout 120s;
      client_max_body_size 51m;
  }
  ```
- Steht vor Lotwise eine eigene Anmeldung (Authelia, Authentik als Vorschaltseite), nimm `/mcp` und `/mcp/datei` davon aus: Ein KI-Programm kann sich dort
  nicht anmelden. Der Schutz ist dann der Zugangsschlüssel.

## Wenn es nicht klappt

| Meldung | Ursache |
|---|---|
| 401, „nimmt den Zugangsschlüssel nicht an“ | falsch kopiert, abgelaufen, widerrufen, oder der Haken unter Einstellungen › MCP fehlt |
| 403, 421 | die Adresse passt nicht zu `LOTWISE_BASIS_URL`, oder der Proxy ändert `Host` |
| 404 | `LOTWISE_KI=aus`, oder eine falsche Adresse (es fehlt `/mcp`) |
| 429 | zu viele Aufrufe oder zu viele falsche Schlüssel; kurz warten |
| 503 oder 429 nur, wenn mehrere Werkzeuge zugleich laufen | der Proxy begrenzt gleichzeitige Verbindungen zu knapp, siehe „Reverse Proxy“ |
| Zertifikat nicht anerkannt | siehe „Eigenes Zertifikat“ |
| Claude Code zeigt die Werkzeuge, aber keine Skills | Claude Code ist älter als 2.1.331, läuft mit `claude -p`, oder deine Organisation erlaubt Skills von MCP-Servern nicht; mehr zeigt `claude --debug=mcp` |
| Das Programm kann nichts ändern | der Schlüssel darf nur lesen; lege einen mit „Lesen und ändern“ an |
| „Es warten zu viele Belege“ | Lotwise konnte in der kurzen Zeit nicht prüfen, was der Schritt bei wartenden Belegen auslöst; kläre die offenen Fragen zu ihnen oder lade die fehlenden Belege (oft die Käufe) selbst in Lotwise hoch, danach geht der Schritt wieder |
| „Dieser Zugang darf solche Schritte nicht“ | der Schritt hat keinen Rückweg; mach ihn in Lotwise, oder lege einen Schlüssel mit „Lesen und ändern, auch ohne Rückweg“ an |

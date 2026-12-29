# Lotwise

**Jeder Kauf zählt.** Lotwise ist eine selbst gehostete Web-App, die für jeden einzelnen Wertpapierkauf die Rendite zeigt:
seit dem Kauf und pro Jahr, mit Dividenden, Gebühren und Steuern. Die PDF-Belege der Deutschen Bank liest sie selbst
ein; Käufe bei anderen Banken trägst du von Hand ein oder liest sie aus einer CSV-Datei ein.

[English](README.md)

![Übersicht mit dem Musterdepot](docs/bilder/uebersicht.png)

## Was Lotwise ist

- **Rendite je Kauf:** Jeder Kauf bleibt einzeln sichtbar, mit seinem Anteil an Dividenden, Gebühren und Steuern.
  Filtern nach Papier, Jahr oder Depot, Käufe zusammenlegen.
- **Liest Belege der Deutschen Bank (PDF):** Abrechnungen, Dividenden- und Zinsgutschriften, Kontoauszüge und
  Bestandsberichte. Hochladen im Browser oder in einen automatisch überwachten Ordner legen.
- **Andere Banken:** Käufe, Verkäufe und Erträge von Hand eintragen oder eine CSV-Datei einlesen (eigenes Lotwise-Format mit
  Vorlage, Portfolio Performance, Wealthfolio).
- **Vorsichtig bei Doppelten:** Derselbe Beleg zweimal hochgeladen, ein Beleg, der nach deiner Buchung von Hand kommt, derselbe
  Kauf in einer Importdatei: Lotwise erkennt das. Was nicht sicher ist, wird zur Frage an dich; geraten wird nie.
- **Wenige Fragen:** Was sich aus deinen Belegen sicher ergibt, tut Lotwise von selbst: das erste Depot, Bankkonten, neue Papiere,
  bestätigte Splits und einige Zeilen des Kontoauszugs. Alles davon steht an einem Ort und lässt sich zurücknehmen.
- **Charts** (am Tablet oder Rechner): dein Gewinn neben einem Index, jedes Jahr mit seiner Rechnung, der Rückgang vom Höchststand, der Anteil je
  Papier und bis zu 50 Papiere, Käufe oder Gruppen im Vergleich in einem Bild.
- **Tägliche Kurse** von Yahoo Finance und Devisenkurse der Europäischen Zentralbank; Vergleich mit den Bestandsberichten
  deiner Bank.
- **Kontobewegungen:** Jede Zeile der hochgeladenen Kontoauszüge ist durchsuchbar, Lücken sind benannt, und die Übersicht
  rechnet mit den wirklichen Ein- und Auszahlungen, wenn kein Auszug fehlt. Ohne Auszüge trägst du Einzahlungen und
  Auszahlungen von Hand ein; ein späterer Auszug bestätigt sie, statt sie doppelt zu zählen ([docs/kontobewegungen.md](docs/kontobewegungen.md)).
- **Deine Daten bleiben bei dir:** ein Container, eine SQLite-Datenbank je Konto, jederzeit Export für Portfolio Performance,
  Wealthfolio und eine vollständige Sicherung.

![Wertpapiere mit ihren Käufen, Gewinn und Rendite im Jahr](docs/bilder/kaeufe.png)

## Was Lotwise nicht ist

- **Keine Anlage- oder Steuerberatung.** Lotwise rechnet, was in deinen Belegen steht. Prüfe die Zahlen, bevor du danach
  handelst. Nutzung auf eigene Verantwortung.
- **Kurse ohne Gewähr.** Die Kurse kommen von Yahoo Finance über eine Schnittstelle, die nicht offiziell ist und sich
  jederzeit ändern oder wegfallen kann. Fällt sie aus, gilt der letzte Kurs weiter und ist als veraltet markiert; Kurse
  lassen sich von Hand eintragen.
- **Kein Produkt der Deutschen Bank** und mit ihr in keiner Weise verbunden. Lotwise liest nur die PDF-Dateien, die du ihm
  gibst. Es meldet sich nie bei deiner Bank an.

![Ein Kauf im Detail, von Hand eingetragen, der Beleg fehlt noch](docs/bilder/kauf.png)

## Schnellstart

Nur ausprobieren? `uv run python tools/muster_server.py --port 8791` zeigt auf <http://127.0.0.1:8791> ein erfundenes Depot,
getrennt von deiner Installation. Das braucht [uv](https://docs.astral.sh/uv/) und kein Docker.

Du brauchst Docker mit dem Compose-Plugin ab Version 2.24 (`docker compose version` zeigt sie).

1. Dieses Repository herunterladen und in den Ordner wechseln (zum Betreiben genügt auch `compose.yml` allein in einem eigenen
   Ordner `lotwise`):
   ```sh
   git clone https://github.com/cavernerg/lotwise.git
   cd lotwise
   ```
2. Lotwise starten; Docker lädt das fertige Image für amd64 oder arm64 herunter:
   ```sh
   docker compose up -d
   ```
3. Den einmaligen Einrichtungscode aus dem Log lesen (Zeile `einrichtung code=XXXX-XXXX-XXXX-XXXX`):
   ```sh
   docker compose logs lotwise
   ```
4. <http://localhost:8000> öffnen, Code, Name und Passwort (mindestens 12 Zeichen) eingeben. Dieses erste Konto verwaltet
   die anderen.
5. Belege hochladen („Hinzufügen → Belege hochladen“) oder einen Kauf von Hand eintragen („Hinzufügen → Kauf“).

Am besten lädst du alles auf einmal hoch, was du hast, auch Kontoauszüge und Depotauszüge. Lotwise legt dein erstes Depot und die Papiere
an und trägt die Buchungen ein. Übrig bleiben Fragen unter „Belege“, zum Beispiel zu einer zweiten Depotnummer. Was Lotwise von selbst
getan hat, steht dort unter „Von selbst getan“, mit Grund und „Zurücknehmen“; danach ist die Frage wieder offen.
Neue Papiere tragen „ungeprüft“: Sieh sie unter „Papiere“ durch, und führe eines, das du schon hast, mit dem richtigen zusammen.
Einzelheiten: [docs/import.md](docs/import.md#was-lotwise-von-selbst-tut).

Weitere Personen: „Mein Konto → Nutzer verwalten → Nutzer anlegen“.

Der Code gilt bis zum nächsten Neustart des Containers; danach steht ein neuer im Log. Ohne Zugriff aufs Log:
`docker compose exec lotwise python -m lotwise konto anlegen <name>`.

Zunächst ist Lotwise nur auf diesem Rechner erreichbar. Für andere Geräte setzt du einen Reverse Proxy mit https davor oder
gibst den Port im Netz frei (siehe [Einstellungen](#einstellungen) und [docs/anmeldung.md](docs/anmeldung.md)).

KI-Programme haben keinen Zugang, bis du für eines einen Schlüssel anlegst. Willst du das ganz ausschließen, trage `LOTWISE_KI=aus` in `.env`
ein (siehe [Einstellungen](#einstellungen)): Dann gibt es den Zugang auf diesem Server nicht.
### Selbst bauen

Statt das fertige Image zu laden, kannst du es aus dem Repository bauen. Schreibe `LOTWISE_IMAGE=lotwise:local` in die Datei
`.env` neben `compose.yml`, dann ersetzt dies Schritt 2:

```sh
docker compose -f compose.yml -f compose.build.yml build
docker compose up -d
```

## Einstellungen

Einstellungen gehören in eine Datei `.env` neben `compose.yml` (je Zeile `NAME=wert`), danach noch einmal
`docker compose up -d`. Die wichtigsten:

| Variable | Vorgabe | Bedeutung |
|---|---|---|
| `LOTWISE_BASIS_URL` | `http://localhost:8000` | Adresse, die du im Browser eintippst, z. B. `https://lotwise.example.org` |
| `LOTWISE_PORT_AUSSEN` | `8000` | Port auf deinem Rechner; `LOTWISE_BASIS_URL` mit ändern, sonst scheitert die Anmeldung |
| `LOTWISE_ZEITZONE` | `Europe/Berlin` | Zeitzone für die nächtlichen Arbeiten |
| `LOTWISE_IMAGE` | `ghcr.io/cavernerg/lotwise:latest` | Image, das läuft; `ghcr.io/cavernerg/lotwise:0.3.1` legt eine Version fest |
| `LOTWISE_KI` | `an` | `aus` schaltet den Zugang für KI-Programme auf diesem Server ganz ab |
| `LOTWISE_VERSIONSPRUEFUNG` | `an` | `aus`: Lotwise sieht nie nach neuen Versionen (siehe [Datenschutz](#datenschutz-was-deinen-server-verlässt)) |
| `LOTWISE_QUELLCODE_URL` | `https://github.com/cavernerg/lotwise` | Adresse des Quellcodes, den du betreibst; nur ändern, wenn du Lotwise veränderst (siehe [Lizenz](#lizenz)) |

Um Lotwise ohne Proxy im eigenen Netz zu erreichen, in `compose.yml` `"127.0.0.1:${LOTWISE_PORT_AUSSEN:-8000}:8000"` durch
`"${LOTWISE_PORT_AUSSEN:-8000}:8000"` ersetzen und `LOTWISE_BASIS_URL` auf die Adresse setzen, die die anderen benutzen.
Ohne https gehen Passwörter lesbar durchs Netz; die Anmeldeseite weist darauf hin.

Alle weiteren Einstellungen (Sitzungen, Proxy, überwachter Ordner, Zeitplan, Lebenszeichen, Benachrichtigungen, SSO) gehören ebenfalls in
`.env`. Sie stehen mit ihren Vorgaben als Kommentar in `compose.yml`; Anmeldung und Proxy erklärt
[docs/anmeldung.md](docs/anmeldung.md#einstellungen).

**Benachrichtigungen:** Lotwise kann dir über Pushover, ntfy, Gotify, Telegram, Mail oder einen anderen Dienst (Apprise) Bescheid
geben, wenn ein Beleg gebucht ist, eine neue Frage wartet oder die Sicherung scheitert. Jedes Konto richtet das selbst ein
(Einstellungen → Benachrichtigungen), je Empfänger mit einer Stufe, wie viel die Nachricht verrät (Vorgabe: ohne Beträge). Eigene
Server als Ziel nur, wenn ein Verwalter sie erlaubt hat. Einzelheiten, Schlüsseldatei und Sicherung:
[docs/meldungen.md](docs/meldungen.md).

## Reverse Proxy und SSO

**Konten in Lotwise haben nur ein Passwort, keinen zweiten Faktor.** Ist Lotwise aus dem Internet erreichbar, melde dich über
deinen eigenen Anmeldedienst mit zweitem Faktor an und schalte die Anmeldung mit Passwort ab
([so geht es](docs/anmeldung.md#aus-dem-internet-erreichbar-dann-mit-zweitem-faktor)).

Lotwise hat eigene Konten mit Passwort. Anmelden über einen OIDC-Anbieter (Authelia, Authentik, Keycloak …) lässt sich
zuschalten; beides geht gleichzeitig. Reverse Proxy, OIDC und die Befehle für Konten: [docs/anmeldung.md](docs/anmeldung.md).
Ein Beispiel für Proxy-Netz und SSO: [`compose.override.example.yml`](compose.override.example.yml).

**Nenne Lotwise deinen Proxy:** Setze `LOTWISE_PROXY` in `.env` auf das Docker-Netz, das er mit Lotwise teilt, zum Beispiel `172.18.0.0/16`,
oder auf seine Adresse, wenn er auf einem anderen Rechner läuft. Trage nie ein Netz ein, aus dem auch Besucher kommen, und zwei Proxys
hintereinander einzeln ([so geht es](docs/anmeldung.md#lotwise_proxy-richtig-eintragen)). Ohne die Angabe zählen alle Besucher als einer,
und wer Passwörter rät, lässt auch die anderen warten; ein Verwalter sieht dann unter
„Nutzer verwalten“ einen Hinweis ([Abhilfe](docs/anmeldung.md#alle-müssen-bei-der-anmeldung-warten)).

## Zugang für KI-Programme (MCP)

Ein KI-Programm auf deinem Rechner kann dein Depot lesen, erklären und, wenn du es erlaubst, offene Fragen beantworten, Buchungen eintragen und
Belege einlesen. Jeder Schlüssel aus „Einstellungen → MCP“ kann auf Lesen beschränkt sein und Beträge verbergen, läuft ab und lässt sich
widerrufen; jede Änderung steht im Verlauf. Was das Programm liest, geht an seinen Anbieter. Einrichten, Grenzen und Hinweise zum
Reverse Proxy: [docs/ki-zugang.md](docs/ki-zugang.md).

## Sicherung und Wiederherstellung

Lotwise kopiert seine Datenbanken jede Nacht (23:45) nach `/daten/sicherung` in seinem Volume. Das schützt vor
Bedienfehlern, nicht vor dem Verlust des Volumes. Sichere deshalb regelmäßig das ganze Volume, zum Beispiel in den
aktuellen Ordner:

```sh
docker compose stop
docker run --rm -v lotwise_lotwise-daten:/daten:ro -v "$PWD":/ziel alpine tar czf /ziel/lotwise-backup-$(date +%F).tar.gz -C /daten .
docker compose start
```

Das Datum im Dateinamen verhindert, dass eine Sicherung die vorige überschreibt. Sie enthält auch den Schlüssel deiner
Empfänger, außer du bewahrst ihn außerhalb des Volumes auf.

**Diese Dateien sind vertraulich.** Lege das Volume und die Sicherungen auf verschlüsselte Datenträger, auf die nur der Betreiber zugreifen kann. Die
Datenbank, jede Sicherung (auch die unter `/daten/sicherung`) und der Gesamtexport enthalten Verwendungszweck und Gegenpartei jeder Zeile
der hochgeladenen Kontoauszüge im Klartext, auch private Zahlungen (Gehalt, Miete, Überweisungen). Gib sie nicht weiter. Blendest du ein
Bankkonto aus, verschwinden seine Kontobewegungen aus der App; der schon gelesene Text bleibt in der Datenbank, bis die Auszüge gelöscht sind.

### Zurück auf eine nächtliche Kopie

Mit den nächtlichen Kopien (die letzten 7 Tage und ein Jahr lang eine je Monat) holst du ein einzelnes Konto oder alle zurück. Halte Lotwise
zuerst an; der erste Aufruf von `wiederherstellen` zeigt jedes Konto mit seinen Kopien:

```sh
docker compose stop
docker compose run --rm lotwise python -m lotwise wiederherstellen
docker compose run --rm lotwise python -m lotwise wiederherstellen 1 2026-12-16
docker compose start
```

`1` ist die Nummer des Kontos, `2026-12-16` der Tag der Kopie (`neueste` nimmt die jüngste). `alle` statt der Nummer holt alle
Konten zurück, aber nicht die Anmeldung; `anmeldung` holt die Namen, Passwörter und Rechte, danach müssen sich alle neu anmelden. Mit einem Konto
kommen auch seine Empfänger und Regeln dieses Tages zurück; `server` holt die Liste erlaubter eigener Server für Meldungen. Lotwise prüft die Kopie,
bevor es etwas ändert, und hebt den jetzigen Stand auf; der Befehl nennt dessen Namen, und du kannst ihn genauso zurückholen.
Die nächtlichen Kopien enthalten die Datenbanken, nicht die PDF-Dateien: Diese bleiben unverändert im Volume, und der Befehl
sagt dir, wenn welche fehlen. Kopiere die Datenbanken nicht von Hand: Reste der alten Datenbank können die zurückgeholte
beschädigen.

### Zurück auf eine Sicherung des Volumes

Das ersetzt alles in Lotwise durch die Sicherung (setze das Datum deiner Datei ein):

```sh
docker compose down
docker volume rm lotwise_lotwise-daten
docker compose create
docker run --rm -v lotwise_lotwise-daten:/daten -v "$PWD":/quelle alpine tar xzf /quelle/lotwise-backup-2026-12-16.tar.gz -C /daten
docker compose start
```

Das Volume heißt `lotwise_lotwise-daten`, solange du den Projektnamen nicht geändert hast (`docker volume ls` zeigt es).

Jeder Nutzer kann seine Daten auch in Lotwise sichern: „Einstellungen → Daten“ bietet den Gesamtexport
(`gesamt.zip`) und alle Belege (`belege.zip`, bei vielen Belegen mehrere Teile). Beides lässt sich in ein leeres Konto wieder
einlesen: zuerst der Gesamtexport, dann jeder Teil der Belege; eine Datei darf dabei höchstens 50 MiB groß sein. Einzelheiten in
[docs/import.md](docs/import.md).

## Aktualisieren

```sh
docker compose pull
docker compose up -d
```

Gibt es eine neuere Version, steht es unten in der Leiste, am Handy unter „Mehr“. Hast du mit `LOTWISE_IMAGE` eine Version
festgelegt, trage dort zuerst die neue ein.

Baust du selbst, hole den neuen Stand mit `git pull` und führe die beiden Befehle aus [Selbst bauen](#selbst-bauen) aus.

Die Daten bleiben im Volume. Ändert eine neue Version die Datenbank, stellt Lotwise sie beim Start um und legt vorher eine
Kopie des alten Stands ab, von jeder Datenbank, die es umstellt. Vor dem Aktualisieren lohnt ein Blick ins
[Changelog](CHANGELOG.md). Scheitert das Umstellen oder die Neuprüfung der Belege danach, zeigt Lotwise einen Hinweis (dem
Verwalter für alle Konten) und versucht es von selbst wieder; den Grund nennt das Log. Auf demselben Datenverzeichnis läuft immer nur ein Container; ein zweiter bricht beim Start ab.

### Zurück auf die vorige Version

Eine Datenbank, die neuer ist als das Programm, öffnet Lotwise nicht. Zurück geht es deshalb nur zusammen mit den Kopien von
vor dem Update, und zwar mit beiden: den Konten **und** der Anmeldung. Nimm den Tag der letzten nächtlichen Kopie vor dem Update
(hier `2026-12-21`):

```sh
docker compose stop
docker compose run --rm lotwise python -m lotwise wiederherstellen alle 2026-12-21
docker compose run --rm lotwise python -m lotwise wiederherstellen anmeldung 2026-12-21
```

Trage danach die vorige Version in `.env` ein (`LOTWISE_IMAGE=…/lotwise:<Version>`) und starte sie:

```sh
docker compose up -d
```

Starte dazwischen nicht die neuere Version, sie würde alles wieder umstellen. Was seit diesem Tag dazukam, fehlt danach: Belege
lädst du noch einmal hoch, Konten und Passwörter gelten wie an diesem Tag, und alle melden sich neu an. Der verworfene Stand liegt
als Kopie bereit; mit der neueren Version kannst du ihn zurückholen. Gab es vor dem Update noch keine nächtliche Kopie, zeigt
`wiederherstellen` die Kopien, die Lotwise vor dem Umstellen angelegt hat (`vor-migration-…`, für die Anmeldung
`konten-vor-migration-…`).

### Entfernen

`docker compose down -v` löscht den Container und alle Daten samt den nächtlichen Kopien. Sichere vorher das Volume (oben).
`docker rmi ghcr.io/cavernerg/lotwise` entfernt das Image (selbst gebaut: `docker rmi lotwise:local`).

## Datenschutz: was deinen Server verlässt

- **Yahoo Finance:** die ISIN, wenn Lotwise ein neues Papier nachschlägt, und die Kürzel der Papiere für die Tageskurse. Nie
  Stückzahlen, Beträge oder Namen.
- **Europäische Zentralbank:** Abfragen der Devisenkurse.
- **GitHub (`ghcr.io`):** Einmal am Tag, im nächtlichen Kurslauf, fragt Lotwise anonym nach, welche Versionen seines Images es gibt,
  und zeigt einen kleinen Hinweis, wenn eine neuere dabei ist. Die Anfrage enthält kein Konto, keine Kennung und nicht deine
  Version; GitHub sieht die Internetadresse deines Servers, wie bei jedem Laden des Images. Abschalten kannst du es als Verwalter
  unter Einstellungen → Über Lotwise oder mit `LOTWISE_VERSIONSPRUEFUNG=aus` in `.env`.
- **Nur wenn du sie einrichtest:** dein OIDC-Anbieter (Anmeldung), eine Adresse deiner Wahl für ein Lebenszeichen
  (`LOTWISE_HERZSCHLAG_URL_DATEI`) und die Dienste deiner Empfänger (Text der Nachricht in der gewählten Stufe, siehe
  [docs/meldungen.md](docs/meldungen.md)).

Sonst nichts: keine Telemetrie, kein Tracking, keine Schriften oder Skripte von fremden Servern. Belege werden im Container
gelesen, ohne Cloud-Dienst. Wer den Server oder den Docker-Host verwaltet, kann alle Daten lesen; die Konten schützen die
Nutzer voreinander, nicht vor dem Betreiber.

## Entwickeln und testen

Voraussetzungen: Python 3.13, [uv](https://docs.astral.sh/uv/), Node.js 22 oder neuer, Google Chrome (Browsertests).

```sh
uv sync
uv run python tools/pruefen.py          # alle Tests, auf mehrere Prozesse verteilt: pytest und node --test
uv run python tools/muster_server.py    # App mit dem erfundenen Musterdepot auf http://127.0.0.1:8765
```

Alle Daten in Tests, Beispielen und Bildschirmfotos sind erfunden (Musterdepot von „Erika Mustermann“, Papiere mit ISIN ab
`ZZ`). Belege für Tests erzeugt `tests/muster/pdf.py`.

Mitmachen: [CONTRIBUTING.md](CONTRIBUTING.md). Eine Schwachstelle melden: [SECURITY.md](SECURITY.md).

## Lizenz

Lotwise ist freie Software unter der [GNU Affero General Public License v3.0](LICENSE). Es nutzt PyMuPDF, das selbst unter
der AGPL steht; alle Abhängigkeiten mit ihren Lizenzen stehen in [NOTICE.md](NOTICE.md). Bietest du ein verändertes Lotwise
anderen übers Netz an, verlangt die AGPL, dass du ihnen deinen Quellcode gibst: Trage in `LOTWISE_QUELLCODE_URL` ein, wo er
zu holen ist. Lotwise verlinkt ihn auf der Anmeldeseite und unter „Einstellungen → Über Lotwise“.

# Anmeldung in Lotwise

Lotwise hat eigene Konten mit Passwort. Anmelden über einen OIDC-Anbieter (SSO, zum Beispiel Authelia oder Authentik) lässt sich zusätzlich einschalten; beides geht gleichzeitig. Jedes Konto hat sein eigenes, vollständig getrenntes Depot; wer in Lotwise Konten verwaltet, sieht die anderen Depots nicht, solange er sich nicht mit einem zurückgesetzten Passwort dort anmeldet (siehe „Was ein Verwalter kann“).

**Ehrlich gesagt:** Wer den Server oder Container verwaltet (Dateien, Docker, Sicherungen), kommt immer an alle Daten, auch ohne Passwort. Die Trennung der Konten schützt die Nutzer untereinander, nicht vor dem Betreiber. Gib dein Depot nur auf einen Server, dessen Betreiber du vertraust.

## Erster Start

1. Container starten (siehe Schnellstart im [README](../README.de.md#schnellstart)). Ohne Konten steht im Log (`docker compose logs lotwise`) eine Zeile `einrichtung code=XXXX-XXXX-XXXX-XXXX`. Der Code gilt bis zum nächsten Neustart.
2. Im Browser die Adresse von Lotwise öffnen, Code, Name und Passwort (mindestens 12 Zeichen) eingeben. Dieses erste Konto verwaltet die anderen. Es sieht ihre Depots nicht, kann aber ein Passwort zurücksetzen und sich damit anmelden; das steht dann im Verlauf des betroffenen Kontos. Wo der Code steht, sagt die Seite auch selbst unter „Für Verwalter“.

Ohne Zugriff aufs Log geht es im Container:

```sh
docker compose exec lotwise python -m lotwise konto anlegen <name>
```

Weitere Befehle im Container: `konto passwort <name>` (Passwort vergessen; beendet alle Sitzungen), `konto entsperren <name>`, `konto liste`, `konto lokal-an` (Anmeldung mit Passwort wieder einschalten).

## Vor die App gehört ein Reverse Proxy

Betreibe Lotwise hinter einem Reverse Proxy mit https (nginx, Caddy, Traefik) und veröffentliche den Port des Containers nicht direkt. Der Proxy nimmt langsame oder stumme Verbindungen ab und begrenzt Anfragen. Lotwise selbst schließt eine Verbindung, deren Anfragekopf nicht binnen 10 Sekunden vollständig ist, und bricht einen Anfrageinhalt ab, der 15 Sekunden lang stockt oder insgesamt zu lange braucht (ein Upload von 50 MiB darf mit rund 1 MBit/s kommen). Gleichzeitig nimmt es höchstens halb so viele Verbindungen an, wie der Container Dateien öffnen darf (in `compose.yml` 4096, also 1000 Verbindungen). Trage das Docker-Netz oder die Adresse des Proxys in `LOTWISE_PROXY` ein ([so geht es](#lotwise_proxy-richtig-eintragen)). Sonst sieht Lotwise nur den Proxy, und für die Bremse gegen Durchprobieren zählen alle Nutzer als eine Adresse (Lotwise warnt dann einmal im Log). Begrenze außerdem am Proxy die gleichzeitigen Verbindungen je Adresse, aber nicht knapp: Über HTTP/2 zählt nginx jede gleichzeitige Anfrage, und schon ein Seitenaufruf lädt rund 50 Dateien auf einmal. Nimm mindestens 100, hinter einer gemeinsamen Adresse mehr; für KI-Programme siehe [docs/ki-zugang.md](ki-zugang.md). Zum Beispiel bei nginx:

```nginx
limit_conn_zone $binary_remote_addr zone=lotwise_je_adresse:10m;
server {
    listen 443 ssl;
    server_name lotwise.example.org;
    ssl_certificate     /etc/nginx/lotwise.crt;      # dein Zertifikat
    ssl_certificate_key /etc/nginx/lotwise.key;
    client_max_body_size 50m;                        # sonst lehnt nginx Uploads ab 1 MB ab
    limit_conn lotwise_je_adresse 100;               # nicht kleiner, siehe unten
    client_header_timeout 10s;
    client_body_timeout 15s;
    location / { proxy_pass http://lotwise:8000; proxy_set_header Host $http_host; proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for; }
}
```

Nimm für die gleichzeitigen Verbindungen je Adresse mindestens 100. Über HTTP/2 zählt nginx jede gleichzeitige Anfrage als eigene Verbindung, und beim Öffnen lädt die Oberfläche bis zu 25 Dateien auf einmal; mehrere Tabs und alle Geräte hinter demselben Anschluss zählen zusammen. Ist die Grenze zu klein, bekommt ein Teil der Dateien den Fehler 503. **Bleibt die Seite auf „Lotwise wird geladen …“ stehen, prüfe zuerst die Begrenzungen des Proxys** (`limit_conn`, `limit_req` und ihre Entsprechungen bei Caddy oder Traefik); im Fehlerprotokoll von nginx steht dann „limiting connections by zone“.

### `LOTWISE_PROXY` richtig eintragen

- **Proxy im selben Docker-Netz (üblich):** Trage das Netz ein, zum Beispiel `172.18.0.0/16`. Du findest es mit `docker network inspect <proxy-netz>` in der Zeile `Subnet`. Die Adresse eines einzelnen Containers kann sich ändern, wenn Docker ihn neu anlegt; das Netz bleibt.
- **Proxy auf einem anderen Rechner:** Trage seine Adresse ein, zum Beispiel `192.0.2.10`, und nicht das ganze Netz bei dir zu Hause. Ein Netz, aus dem auch Besucher kommen, gehört nie in die Liste.
- **Zwei Proxys hintereinander:** Trage jeden für sich ein, mit Komma getrennt, zum Beispiel `172.18.0.0/16,192.0.2.10`. Jeder Eintrag gilt für einen Proxy. Stehen beide im selben Docker-Netz, gib ihnen feste Adressen und trage beide Adressen ein; mit dem Netz allein hielte Lotwise den vorderen Proxy für den Besucher, und alle zählten als einer.

## Aus dem Internet erreichbar? Dann mit zweitem Faktor

Konten in Lotwise haben **nur ein Passwort**, einen zweiten Faktor kennt Lotwise selbst nicht. Ist deine Installation aus dem Internet erreichbar, empfehlen wir deshalb:

1. Anmeldung über deinen eigenen Anmeldedienst einrichten (Authelia, Authentik, Keycloak …) und dort den zweiten Faktor verlangen, bei Authelia mit `authorization_policy: 'two_factor'` ([unten](#sso-mit-authelia)).
2. Als Verwalter SSO verbinden und dann unter „Nutzer verwalten“ (Menü am eigenen Namen) die Anmeldung mit Passwort abschalten. Solange sie an ist, kommt man auch ohne zweiten Faktor hinein.

Im eigenen Netz oder über ein VPN genügt ein gutes Passwort.

## Betrieb ohne SSO

Nichts weiter einstellen. Konten legt der Verwalter unter „Nutzer verwalten“ (Menü am eigenen Namen) an. Ohne https warnt die Anmeldeseite, dass Passwörter lesbar durchs Netz gehen; dann nur im eigenen Netz betreiben, besser hinter einem Proxy mit https.

## Einstellungen

Alle gehören in die Datei `.env` neben `compose.yml` (je Zeile `NAME=wert`), danach `docker compose up -d`. Einstellungen auf `_DATEI` nennen eine Datei im Container; wie du sie als Docker-Secret hineingibst, zeigt `compose.override.example.yml`. Nimm für Geheimnisse immer die Datei statt der Variable: Variablen zeigt `docker inspect`, und jeder Prozess im Container kann sie erben. Dem Prozess, der deine PDFs liest, gibt Lotwise sie nicht mit.

| Variable | Vorgabe | Bedeutung |
|---|---|---|
| `LOTWISE_BASIS_URL` | – (Pflicht) | Adresse im Browser, z. B. `https://lotwise.example.org`, nur Schema, Host und Port (kein Unterpfad). Mit `https` bekommt das Cookie `Secure` und das Präfix `__Host-`. |
| `LOTWISE_SITZUNG_UNTAETIG_TAGE` | `7` | Abmelden nach so vielen Tagen ohne Nutzung |
| `LOTWISE_SITZUNG_MAX_TAGE` | `30` | Abmelden spätestens nach so vielen Tagen |
| `LOTWISE_PROXY` | leer | Netz oder Adresse des Reverse-Proxys (z. B. `172.18.0.0/16`), mehrere mit Komma getrennt; jeder Eintrag gilt für einen Proxy ([so trägst du ihn ein](#lotwise_proxy-richtig-eintragen)). Nur dann zählt für die Bremse gegen Durchprobieren die Adresse aus `X-Forwarded-For`; sonst wird diese Kopfzeile nie geglaubt. |
| `LOTWISE_HSTS` | `an` | Beginnt `LOTWISE_BASIS_URL` mit `https`, sagt Lotwise dem Browser, dass er diesen Rechnernamen ein Jahr lang nur noch mit https öffnen soll. Das gilt für **alle** Dienste unter diesem Namen, auch an anderen Ports. Läuft dort noch etwas ohne https, setze `aus`, bevor du Lotwise zum ersten Mal mit https öffnest: Der Browser merkt sich die Regel, auch wenn du sie später abstellst. `unterdomains` schließt alle Unterdomains ein. |
| `LOTWISE_OIDC_ANBIETER` | leer = kein SSO | Issuer des Anbieters, nur `https`, z. B. `https://auth.example.org` (Authelia) oder `https://authentik.example.org/application/o/lotwise/` (Authentik); Schrägstrich am Ende egal |
| `LOTWISE_OIDC_CLIENT_ID` | – | Client-ID beim Anbieter |
| `LOTWISE_OIDC_SECRET` oder `LOTWISE_OIDC_SECRET_DATEI` | – | Client-Geheimnis, direkt oder als Datei (Docker-Secret); genau eines von beiden |
| `LOTWISE_OIDC_CLIENT_AUTH` | `client_secret_basic` | oder `client_secret_post` |
| `LOTWISE_OIDC_NAME` | `SSO` | Text auf dem Knopf: „Mit … anmelden“ |
| `LOTWISE_OIDC_CA_DATEI` | System | eigene CA-Datei, wenn der Anbieter ein Zertifikat einer eigenen CA hat |
| `LOTWISE_KI` | `an` | `aus`: kein Zugang für KI-Programme auf diesem Server ([docs/ki-zugang.md](ki-zugang.md)) |
| `LOTWISE_VERSIONSPRUEFUNG` | `an` | `aus`: Lotwise sieht nie nach neuen Versionen. Sonst fragt es einmal am Tag im Kurslauf anonym bei `ghcr.io` nach; ein Verwalter kann es auch unter „Einstellungen → Über Lotwise“ abschalten. |
| `LOTWISE_QUELLCODE_URL` | mit `compose.yml` das Repository des Projekts, sonst leer | Adresse des Quellcodes dieser Installation; Lotwise verlinkt sie auf der Anmeldeseite und unter „Einstellungen → Über Lotwise“. Wer ein verändertes Lotwise anderen übers Netz anbietet, muss nach der AGPL den Quellcode anbieten. |
| `LOTWISE_OIDC_GRUPPE` | leer = aus | Konten automatisch anlegen für SSO-Nutzer in dieser Gruppe (Anspruch `groups`) |

Falsche Werte brechen den Start ab; das Log nennt die Einstellung, nie ihren Wert.

## SSO mit Authelia

Rücksprungadresse ist immer `<LOTWISE_BASIS_URL>/api/anmeldung/oidc/rueckruf`. SSO braucht https: Ohne https könnte jede Seite derselben Domain einem Browser eine fremde Anmeldung unterschieben; Lotwise startet SSO ohne https deshalb nur auf `localhost`. Client in der Authelia-Konfiguration (ab 4.38):

```yaml
identity_providers:
  oidc:
    clients:
      - client_id: 'lotwise'
        client_name: 'Lotwise'
        client_secret: '$pbkdf2-sha512$...'   # Hash des Geheimnisses: authelia crypto hash generate pbkdf2
        public: false
        authorization_policy: 'two_factor'
        require_pkce: true
        pkce_challenge_method: 'S256'
        redirect_uris:
          - 'https://lotwise.example.org/api/anmeldung/oidc/rueckruf'
        scopes: ['openid', 'profile', 'groups']
        response_types: ['code']
        grant_types: ['authorization_code']
        token_endpoint_auth_method: 'client_secret_basic'
```

Dazu für Lotwise in `.env`:

```sh
LOTWISE_OIDC_ANBIETER=https://auth.example.org
LOTWISE_OIDC_CLIENT_ID=lotwise
LOTWISE_OIDC_SECRET_DATEI=/run/secrets/lotwise_oidc
LOTWISE_OIDC_NAME=Authelia
```

Das Geheimnis steht im Klartext nur in der Datei für Lotwise, in Authelia nur als Hash. Wer überhaupt bis zu Lotwise kommt, lässt sich in Authelia zusätzlich über `authorization_policies` einschränken.

## Wie ein SSO-Konto zu einem Lotwise-Konto kommt

Lotwise verbindet nur über Anbieter und dessen feste Kennung (`iss` und `sub`), nie über Name oder Mail. Drei Wege:

- **Selbst verbinden:** mit Passwort anmelden, unter „Mein Konto“ „Mit … verknüpfen“ (Bereich „Anmeldung“) und das Passwort noch einmal eingeben.
- **Einladung:** nur für Konten ohne Passwort und ohne SSO. Der Verwalter erzeugt unter „Nutzer verwalten“ (Menü am eigenen Namen) einen Einmal-Link (7 Tage gültig) und gibt ihn weiter. Wer ihn öffnet und sich beim Anbieter anmeldet, ist mit diesem Konto verbunden.
- **Automatisch:** nur mit `LOTWISE_OIDC_GRUPPE` und erst nach der Einrichtung. Ein SSO-Nutzer dieser Gruppe ohne Verbindung bekommt ein neues, leeres Konto (nie ein vorhandenes mit gleichem Namen, nie wieder nach Löschen seines Kontos).

Unter „Mein Konto“ steht jede Verbindung mit Anbieter und Datum und lässt sich einzeln lösen (mit Passwort; ohne Passwort nur kurz nach einer Anmeldung, und die letzte Verbindung bleibt). Beim Lösen werden alle anderen Geräte abgemeldet, die über SSO angemeldet sind.

Wer einem Konto einen neuen Anmeldeweg gibt, muss sich frisch ausweisen: Passwort ändern und SSO verbinden gehen nur mit dem bisherigen Passwort. Hat das Konto noch keines (auch beim Festlegen des ersten), geht es nur in den ersten zehn Minuten nach einer Anmeldung über SSO; „Neu anmelden“ führt dorthin. Danach sind alle anderen Geräte abgemeldet. Ob der Anbieter dabei wirklich noch einmal nach dem Passwort fragt, bestimmt er selbst: Ist der Browser dort noch angemeldet, geht es ohne Rückfrage. Sperre deshalb deinen Bildschirm.

Jede neue Verbindung, jedes erste Passwort und jedes Zurücksetzen des Passworts durch den Verwalter zeigt Lotwise dem Kontoinhaber als Hinweis an, den er bestätigen kann. Dazu steht unter „Mein Konto“ der Verlauf der Änderungen am Zugang (je Art die letzten 50) (Passwort gesetzt, geändert oder zurückgesetzt, SSO verbunden oder gelöst, Einladung erzeugt oder eingelöst, gesperrt, entsperrt), jeweils mit Zeit und ob es selbst, durch den Verwalter, im Container, über eine Einladung oder automatisch geschah. Den Verlauf kann niemand über die App löschen. Eine Einladung verfällt, sobald das Konto auf anderem Weg einen Zugang bekommt.

**Was ein Verwalter kann:** Er kann das Passwort eines Kontos zurücksetzen und sich damit anmelden, also das Depot sehen. Das geht aber nicht ohne Spur: Der Inhaber sieht es im Verlauf. Sein eigenes Passwort ändert auch ein Verwalter nur unter „Mein Konto“ mit dem bisherigen. Wer den Server betreibt (Dateien, Docker, Sicherungen), kommt immer an alle Daten, auch ganz ohne Spur in der App.

Verbindungen zu einem Anbieter, der nicht mehr eingestellt ist, zählen nicht als Zugang: Nach einem Wechsel des Anbieters gilt die Anmeldung mit Passwort wieder, bis ein Verwalter SSO beim neuen Anbieter verbunden hat. Wer seine Verbindung selbst löst, bekommt über automatisches Anlegen kein neues, leeres Konto.

Hat ein Verwalter SSO verbunden, kann er unter „Nutzer verwalten“ (Menü am eigenen Namen) die Anmeldung mit Passwort abschalten. Fällt dieser Verwalter weg (gesperrt, Verbindung gelöst) oder ist SSO nicht mehr eingestellt, gilt die Anmeldung mit Passwort automatisch wieder. Der Befehl im Container geht immer.

## Schutz

- **Texte privater Zahlungen:** Die Datenbank jedes Kontos, alle Sicherungen (auch die unter `/daten/sicherung`) und der Gesamtexport enthalten den Verwendungszweck und die Gegenpartei jeder Zeile der eingelesenen Kontoauszüge im Klartext, also auch Gehalt, Miete und Überweisungen. In der App sieht sie nur, wer als dieses Konto angemeldet ist; im Log und im Status stehen sie nie. Bewahre Sicherungen und Gesamtexporte verschlüsselt auf und gib sie nicht weiter. Ein ausgeblendetes Bankkonto zeigt seine Umsätze nicht mehr; der schon gelesene Text seiner Auszüge bleibt in der Datenbank, bis die Auszüge gelöscht sind (das geht beim Ausblenden mit).
- Passwörter mit scrypt (32 MiB, höchstens zwei Rechnungen gleichzeitig, weitere warten kurz), ohne Regeln zur Zusammensetzung, mindestens 12 Zeichen; häufige Passwörter und Wiederholungen lehnt Lotwise ab. Falscher Name und falsches Passwort sehen gleich aus.
- Nach fünf Fehlversuchen für einen Namen von derselben Adresse (oder 20 von einer Adresse über alle Namen, bei IPv6 je /64) wachsende Wartezeit, höchstens 15 Minuten; bleibt es danach ruhig, klingt sie in einigen Stunden ab. Passwort ändern hat eine eigene Bremse. Wer von einer einzelnen Adresse aus rät, bremst damit nur sich und in Grenzen andere an derselben Adresse (Büro, Mobilfunk): Für einen Namen, der dort noch nicht falsch eingegeben wurde, sind auch dann drei Versuche am Tag frei, je Adresse einer alle zehn Sekunden. Damit niemand mit immer neuen Namen den ganzen Tag weiterrät, ist auch das begrenzt: Nach 300 solchen Fehlversuchen von einer Adresse geht dort nur noch einer alle fünf Minuten. Von einer Adresse sind so über alle Namen zusammen am ersten Tag höchstens rund 700 Versuche möglich, danach rund 400 am Tag. Hört das Raten auf, wartet höchstens fünf Minuten, wer sich dort zum ersten Mal anmeldet. Rät jemand pausenlos weiter, kann er diesen einen Versuch jedes Mal zuerst nehmen; so lange kommt an dieser Adresse womöglich kein neuer Browser mit Passwort hinein. Dann helfen ein bekannter Browser, die Anmeldung über SSO oder eine andere Adresse, und den Störer sperrst du am besten am Proxy. Ein Browser, in dem das Konto sich schon einmal mit Passwort angemeldet hat, wird davon nicht getroffen (je Konto die 20 zuletzt benutzten Browser).
- Über alle Adressen zusammen sind je Name 100 Versuche frei, danach 30 je Stunde. Nur wer dauerhaft von vielen Adressen aus rät, kann damit die Anmeldung mit Passwort aus einem **neuen** Browser verhindern. Dann helfen ein bekannter Browser, die Anmeldung über SSO (sie hat keine Bremse, denn dort gibt es kein Passwort zu raten) oder `konto passwort <name>` im Container; am besten sperrst du solche Adressen am Proxy.
- **Dafür muss Lotwise die Adressen unterscheiden können.** Steht ein Reverse Proxy davor und nennt `LOTWISE_PROXY` ihn nicht, zählen alle Besucher als eine Adresse, und wer Passwörter rät, bremst jeden neuen Browser mit. Ein Verwalter sieht das unter „Nutzer verwalten“ als Hinweis, im Log steht eine Warnung. Abhilfe: [Alle müssen bei der Anmeldung warten](#alle-müssen-bei-der-anmeldung-warten).
- Sitzung nach Anmeldung immer neu, im Server nur als Hash. Unter „Mein Konto“ stehen alle Sitzungen und lassen sich beenden. Passwort ändern beendet alle anderen Sitzungen, Sperren alle Sitzungen des Kontos.
- Ist der Speicher des Servers voll oder die Kontendatenbank gesperrt, meldet Lotwise niemanden ab: Bestehende Sitzungen gelten weiter, oder es erscheint ein Hinweis auf die Störung. Neu anmelden geht erst wieder, wenn Platz ist.
- Konto löschen verlangt den Namen als Bestätigung und verschiebt den Ordner nach `geloescht/`.

## Alle müssen bei der Anmeldung warten

Heißt es bei der Anmeldung „Zu viele Fehlversuche“, obwohl du dich nicht vertippt hast, sieht Lotwise vermutlich alle Besucher unter derselben Adresse.

- **Reverse Proxy:** Trage ihn als `LOTWISE_PROXY` in `.env` ein ([so geht es](#lotwise_proxy-richtig-eintragen)), lass ihn `X-Forwarded-For` mitschicken und starte mit `docker compose up -d` neu. Danach verschwindet der Hinweis unter „Nutzer verwalten“.
- **Zwei Proxys hintereinander:** Hier kommt kein Hinweis. Prüfe, ob beide einzeln in `LOTWISE_PROXY` stehen.
- **Tunnel oder Weiterleitung ohne `X-Forwarded-For`:** Lotwise kann die Besucher dann nicht unterscheiden. Setz einen Reverse Proxy dazwischen, der die echte Adresse kennt.
- **Sofort hinein** kommst du mit einem Browser, in dem du dich schon einmal mit Passwort angemeldet hast, über SSO oder aus einem anderen Netz (etwa Mobilfunk). Hat jemand gerade deinen Namen zu oft falsch eingegeben, löst `docker compose exec lotwise python -m lotwise konto passwort <name>` dessen Bremse.

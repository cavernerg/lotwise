# Lotwise

**Every purchase counts.** Lotwise is a self-hosted web app that shows the return of every single securities purchase:
since you bought it and per year, including dividends, fees and taxes. It reads the PDF statements of Deutsche Bank by
itself; purchases at other banks you enter by hand or import from a CSV file.

[Deutsch](README.de.md)

![Overview with the sample portfolio](docs/bilder/uebersicht.png)

## What Lotwise is

- **Return per purchase (lot):** every purchase stays visible on its own, with its share of dividends, fees and taxes.
  Filter by security, year or account, or combine lots.
- **Reads Deutsche Bank statements (PDF):** trade confirmations, dividend and coupon notices, account statements and
  holdings reports. Upload them in the browser or drop them into an inbox folder.
- **Other banks:** enter purchases, sales and income by hand, or import a CSV file (Lotwise's own format with a template,
  Portfolio Performance, Wealthfolio).
- **Careful with duplicates:** the same statement uploaded twice, a statement that arrives after you entered the purchase
  by hand, the same purchase in an import file: Lotwise recognises them. Anything it is not sure about becomes a
  question for you; it never guesses.
- **Few questions:** what follows for certain from your statements Lotwise does by itself: the first portfolio, bank accounts, new
  securities, confirmed splits and some lines of the account statement. All of it is listed in one place and can be taken back.
- **Charts** (on a tablet or computer): your gain next to an index, each calendar year with its statement, the drawdown from the peak, the share of each
  security, and up to 50 securities, purchases or groups compared in one picture.
- **Daily prices** from Yahoo Finance and exchange rates from the European Central Bank; a check against the holdings
  reports of your bank.
- **Bank account lines:** every line of the uploaded account statements is searchable, gaps are named, and the overview uses the
  real deposits and withdrawals when no statement is missing. Without statements you enter deposits and withdrawals by hand;
  a later statement confirms them instead of counting them twice ([docs/kontobewegungen.md](docs/kontobewegungen.md), German).
- **Your data stays with you:** one container, one SQLite database per account, exports for Portfolio Performance,
  Wealthfolio and a full backup at any time.

The user interface is in German.

![Securities with their purchases, gain and return per year](docs/bilder/kaeufe.png)

## What Lotwise is not

- **No investment or tax advice.** Lotwise calculates what your statements say. Check the figures before you act on them.
  Use at your own risk.
- **Prices without guarantee.** Prices come from Yahoo Finance through an interface that is not official and may change or
  stop working at any time. If it fails, Lotwise keeps the last price and marks it as outdated; you can enter prices by hand.
- **Not a product of Deutsche Bank** and not connected with it in any way. Lotwise only reads the PDF files you give it.
  It never logs into your bank.

![One purchase in detail, entered by hand and waiting for its statement](docs/bilder/kauf.png)

## Quick start

Just want to try it? `uv run python tools/muster_server.py --port 8791` shows an invented portfolio on
<http://127.0.0.1:8791>, separate from your installation. It needs [uv](https://docs.astral.sh/uv/) and no Docker.

You need Docker with the Compose plugin, version 2.24 or newer (`docker compose version` shows it).

1. Download this repository and change into its folder (to run Lotwise, `compose.yml` alone in a folder of its own named
   `lotwise` is enough):
   ```sh
   git clone https://github.com/cavernerg/lotwise.git
   cd lotwise
   ```
2. Start Lotwise; Docker downloads the ready-made image for amd64 or arm64:
   ```sh
   docker compose up -d
   ```
3. Read the one-time setup code from the log (a line `einrichtung code=XXXX-XXXX-XXXX-XXXX`):
   ```sh
   docker compose logs lotwise
   ```
4. Open <http://localhost:8000>, enter the code, a name and a password (at least 12 characters). This first account
   manages the others.
5. Upload your statements („Hinzufügen → Belege hochladen“) or enter a purchase by hand („Hinzufügen → Kauf“).

It is best to upload everything you have at once, including account statements and holdings reports. Lotwise creates your first portfolio
and the securities and enters the transactions. What is left are questions under „Belege“, for example about a second portfolio number.
What Lotwise did by itself is listed there under „Von selbst getan“, with the reason and „Zurücknehmen“; the question is then open
again. New securities are marked „ungeprüft“: look through them under „Papiere“, and merge one that you already have with the right one.
Details: [docs/import.md](docs/import.md#was-lotwise-von-selbst-tut) (German).

More people: „Mein Konto → Nutzer verwalten → Nutzer anlegen“.

The setup code is valid until the container restarts; after a restart the log shows a new one. Without access to the log:
`docker compose exec lotwise python -m lotwise konto anlegen <name>`.

Lotwise is only reachable from this computer at first. To use it from other devices, put it behind a reverse proxy with
https or publish the port in your network (see [Settings](#settings) and [docs/anmeldung.md](docs/anmeldung.md)).

AI programs have no access until you create a key for one. To rule it out completely, put `LOTWISE_KI=aus` into `.env` (see
[Settings](#settings)): the server then has no such endpoint at all.
### Building it yourself

Instead of downloading the image you can build it from the repository. Put `LOTWISE_IMAGE=lotwise:local` into the file `.env`
next to `compose.yml`; this then replaces step 2:

```sh
docker compose -f compose.yml -f compose.build.yml build
docker compose up -d
```

## Settings

Put settings into a file named `.env` next to `compose.yml` (one `NAME=value` per line), then run `docker compose up -d`
again. The most important ones:

| Variable | Default | Meaning |
|---|---|---|
| `LOTWISE_BASIS_URL` | `http://localhost:8000` | Address you type into the browser, e.g. `https://lotwise.example.org` |
| `LOTWISE_PORT_AUSSEN` | `8000` | Port on your computer; change `LOTWISE_BASIS_URL` with it, or signing in fails |
| `LOTWISE_ZEITZONE` | `Europe/Berlin` | Time zone for the nightly jobs |
| `LOTWISE_IMAGE` | `ghcr.io/cavernerg/lotwise:latest` | Image to run; `ghcr.io/cavernerg/lotwise:0.3.1` pins a version |
| `LOTWISE_KI` | `an` | `aus` removes the access for AI programs from this server |
| `LOTWISE_VERSIONSPRUEFUNG` | `an` | `aus`: Lotwise never looks for new versions (see [Privacy](#privacy-what-leaves-your-server)) |
| `LOTWISE_QUELLCODE_URL` | `https://github.com/cavernerg/lotwise` | Address of the source code you run; only change it if you modify Lotwise (see [Licence](#licence)) |

To reach Lotwise from your network without a proxy, change `"127.0.0.1:${LOTWISE_PORT_AUSSEN:-8000}:8000"` in
`compose.yml` to `"${LOTWISE_PORT_AUSSEN:-8000}:8000"` and set `LOTWISE_BASIS_URL` to the address the others use. Without
https, passwords travel readable through the network; Lotwise warns about it on the login page.

All other settings (sessions, proxy, inbox folder, schedule, heartbeat, notifications, SSO) go into `.env` as well. They are
listed with their defaults as comments in `compose.yml`; signing in and the proxy are explained in
[docs/anmeldung.md](docs/anmeldung.md#einstellungen) (German).

**Notifications:** Lotwise can tell you through Pushover, ntfy, Gotify, Telegram, mail or another service (Apprise) when a
statement is booked, a new question waits or the backup fails. Each account sets this up itself (Einstellungen →
Benachrichtigungen), per channel with a level of how much the message reveals (default: no amounts). Own servers as a target only
if an administrator allowed them. Details, key file and backup: [docs/meldungen.md](docs/meldungen.md) (German).

## Reverse proxy and single sign-on

**Accounts in Lotwise only have a password, no second factor.** If Lotwise can be reached from the internet, sign in through your
own identity provider with a second factor and switch off signing in with a password
([how to](docs/anmeldung.md#aus-dem-internet-erreichbar-dann-mit-zweitem-faktor), German).

Lotwise has its own accounts with password. Signing in through an OIDC provider (Authelia, Authentik, Keycloak …) can be
added; both work at the same time. How to set up a reverse proxy, OIDC and the account commands:
[docs/anmeldung.md](docs/anmeldung.md) (German). An example for a proxy network and SSO:
[`compose.override.example.yml`](compose.override.example.yml).

**Tell Lotwise about your proxy:** set `LOTWISE_PROXY` in `.env` to the Docker network it shares with Lotwise, for example `172.18.0.0/16`, or
to its address if it runs on another machine. Never enter a network that visitors come from as well, and list two proxies in a row one by
one ([how to](docs/anmeldung.md#lotwise_proxy-richtig-eintragen), German). Without the setting all visitors count as one, and somebody
guessing passwords makes the others wait as well; an administrator then sees a notice under „Nutzer verwalten“
([what to do](docs/anmeldung.md#alle-müssen-bei-der-anmeldung-warten), German).

## Access for AI programs (MCP)

An AI program on your computer can read your portfolio, explain it and, if you allow it, answer open questions, enter transactions and
read statements. It is closed until you create an access key under „Einstellungen → MCP“. Each key can be read-only, can hide
all amounts, expires and can be revoked; every change is logged and labelled. What the program reads goes to its provider. Setup, limits and
notes for reverse proxies: [docs/ki-zugang.md](docs/ki-zugang.md) (German). `LOTWISE_KI=aus` switches it off for the whole server.

## Backup and restore

Lotwise copies its databases every night (23:45) to `/daten/sicherung` inside its volume. That protects against mistakes,
not against losing the volume. Back up the whole volume regularly, for example into the current folder:

```sh
docker compose stop
docker run --rm -v lotwise_lotwise-daten:/daten:ro -v "$PWD":/ziel alpine tar czf /ziel/lotwise-backup-$(date +%F).tar.gz -C /daten .
docker compose start
```

The date in the file name keeps a backup from overwriting the previous one. The backup also contains the key of your
notification channels, unless you keep that key outside the volume.

**These files are sensitive.** Keep the volume and the backups on encrypted storage that only the operator can access. The database, every backup (also the ones in `/daten/sicherung`) and the full export contain the
purpose and the counterparty of every line of the uploaded bank statements, including private payments (salary, rent, transfers),
in plain text. Store backups encrypted and share neither them nor the full export. Hiding a bank account removes its lines from the
app, but the text already read from its statements stays in the database until the statements are deleted.

### Going back to a nightly copy

The nightly copies (the last 7 days and one per month for a year) bring back a single account or all of them. Stop Lotwise first; the
first command below lists every account with its copies:

```sh
docker compose stop
docker compose run --rm lotwise python -m lotwise wiederherstellen
docker compose run --rm lotwise python -m lotwise wiederherstellen 1 2026-12-16
docker compose start
```

`1` is the account number, `2026-12-16` the day of the copy (`neueste` takes the latest). `alle` instead of the number restores
every account but not the sign-in; `anmeldung` restores names, passwords and permissions, and everybody then has to sign in again. An
account comes back with its notification channels and rules of that day; `server` restores the list of allowed own servers. Lotwise checks
the copy before it changes anything and keeps the current state; the command names that copy, and you can restore it the same
way. The nightly copies contain the databases, not the PDF files: those stay in the volume as they are, and the command tells
you if any are missing. Do not copy the database files by hand: leftovers of the old database can damage the restored one.

### Going back to a backup of the volume

This replaces everything in Lotwise with the backup (use the date of your file):

```sh
docker compose down
docker volume rm lotwise_lotwise-daten
docker compose create
docker run --rm -v lotwise_lotwise-daten:/daten -v "$PWD":/quelle alpine tar xzf /quelle/lotwise-backup-2026-12-16.tar.gz -C /daten
docker compose start
```

The volume is called `lotwise_lotwise-daten` if you did not change the project name (`docker volume ls` shows it).

Each user can also export their own data in Lotwise: „Einstellungen → Daten“ offers the full export
(`gesamt.zip`) and all statements (`belege.zip`, several parts if there are many). Both can be imported again into an empty
account: the full export first, then each part of the statements; a file may be at most 50 MiB. Details in
[docs/import.md](docs/import.md).

## Updating

```sh
docker compose pull
docker compose up -d
```

Lotwise tells you when there is a newer version (at the bottom of the menu, on a phone under „Mehr“). If you pinned a version with
`LOTWISE_IMAGE`, raise it there first.

If you build it yourself, get the new state with `git pull` and run the two commands from
[Building it yourself](#building-it-yourself).

Your data stays in the volume. If a new version changes the database, Lotwise converts it on start and keeps a copy of
the old state of every database it converts first. Read the [changelog](CHANGELOG.md) before updating. If converting or the re-check of your statements afterwards fails, Lotwise
shows a notice (to an administrator for every account) and tries again by itself; the log names the reason. Only one
container can run on the same data directory; a second one stops at start.

### Going back to the previous version

Lotwise does not open a database that is newer than the program. Going back therefore only works together with the copies from
before the update, and you need both: the accounts **and** the sign-in. Take the day of the last nightly copy before the update
(here `2026-12-21`):

```sh
docker compose stop
docker compose run --rm lotwise python -m lotwise wiederherstellen alle 2026-12-21
docker compose run --rm lotwise python -m lotwise wiederherstellen anmeldung 2026-12-21
```

Then put the previous version into `.env` (`LOTWISE_IMAGE=ghcr.io/cavernerg/lotwise:<version>`) and start it:

```sh
docker compose up -d
```

Do not start the newer version in between, it would convert everything again. Whatever was added since that day is missing
afterwards: upload those statements again; accounts and passwords are those of that day, and everybody signs in again. The
discarded state is kept as a copy, and the newer version can restore it. If there was no nightly copy before the update,
`wiederherstellen` lists the copies Lotwise made before converting (`vor-migration-…`, for the sign-in `konten-vor-migration-…`).

### Removing Lotwise

`docker compose down -v` deletes the container and all data including the nightly copies. Back up the volume first (above).
`docker rmi ghcr.io/cavernerg/lotwise` removes the image (built yourself: `docker rmi lotwise:local`).

## Privacy: what leaves your server

- **Yahoo Finance:** the ISIN when Lotwise looks up a new security, and the ticker symbols for the daily prices. Never
  quantities, amounts or names.
- **European Central Bank:** requests for exchange rates.
- **GitHub (`ghcr.io`):** once a day, during the nightly price run, Lotwise asks anonymously which versions of its image exist and
  shows a small note if there is a newer one. The request carries no account, no identifier and not your version; GitHub sees the
  internet address of your server, as with every download of the image. Switch it off under Einstellungen → Über Lotwise (as an
  administrator) or with `LOTWISE_VERSIONSPRUEFUNG=aus` in `.env`.
- **Only after an administrator accepted the terms in the app:** Deutsche Börse (`mfs.deutsche-boerse.com`, downloads through
  `storage.googleapis.com`) for prices during trading hours. The files contain the trades of all securities; no request names yours.
- **Only if you set them up:** your OIDC provider (sign-in), a heartbeat address of your choice (`LOTWISE_HERZSCHLAG_URL_DATEI`)
  and the services of your notification channels (the message text at the level you chose, see [docs/meldungen.md](docs/meldungen.md)).
- **AI programs, only with an access key you create:** they fetch data from Lotwise and send it to their provider; Lotwise itself never
  contacts an AI service.

Nothing else: no telemetry, no tracking, no fonts or scripts from other servers. Statements are read inside the container
without any cloud service. Whoever administers the server or the Docker host can read all data; accounts protect users
from each other, not from the operator.

## Development and tests

Requirements: Python 3.13, [uv](https://docs.astral.sh/uv/), Node.js 22 or newer, Google Chrome (browser tests).

```sh
uv sync
uv run python tools/pruefen.py          # all tests, spread over several processes: pytest and node --test
uv run python tools/muster_server.py    # app with the invented sample portfolio on http://127.0.0.1:8765
```

All data in tests, examples and screenshots is invented (sample portfolio of „Erika Mustermann“, securities with ISINs
starting with `ZZ`). Statements for tests are generated by `tests/muster/pdf.py`.

How to contribute: [CONTRIBUTING.md](CONTRIBUTING.md). How to report a vulnerability: [SECURITY.md](SECURITY.md) (both in German,
English is welcome).

## Licence

Lotwise is free software under the [GNU Affero General Public License v3.0](LICENSE). It uses PyMuPDF, which is itself
licensed under the AGPL; see [NOTICE.md](NOTICE.md) for all dependencies and their licences. If you offer a modified
Lotwise to others over a network, the AGPL requires you to give them your source code: set `LOTWISE_QUELLCODE_URL` to
where it can be downloaded. Lotwise links to it on the login page and in its settings.

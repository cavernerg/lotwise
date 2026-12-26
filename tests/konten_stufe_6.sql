-- Konten und Sitzungen: eigene kleine Datenbank <LOTWISE_PFAD>/konten.sqlite, getrennt von den Depots.
-- Zeiten: REAL Sekunden seit 1970 (UTC). Geheimnisse (Sitzung, Gerät, Einladung) nur als SHA-256.
PRAGMA user_version = 6;

CREATE TABLE IF NOT EXISTS konto (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,          -- nie wiederverwendet: Ordner nutzer/<id>/ gehört nie zwei Konten
  name        TEXT NOT NULL,
  schluessel  TEXT NOT NULL UNIQUE,                       -- name nach NFKC und casefold: „Erika“ und „erika“ sind dasselbe Konto
  hash        TEXT,                                       -- scrypt$<log2 n>$<r>$<p>$<salz>$<hash>; NULL = kein lokales Passwort
  verwalter   INTEGER NOT NULL DEFAULT 0 CHECK (verwalter IN (0, 1)),
  gesperrt    INTEGER NOT NULL DEFAULT 0 CHECK (gesperrt IN (0, 1)),
  angelegt    REAL NOT NULL,
  zuletzt     REAL                                        -- letzte erfolgreiche Anmeldung
) STRICT;

CREATE TABLE IF NOT EXISTS sso (                                         -- Verknüpfung nur über iss und sub
  iss         TEXT NOT NULL,
  sub         TEXT NOT NULL,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  angelegt    REAL NOT NULL,
  PRIMARY KEY (iss, sub)
) STRICT;

CREATE TABLE IF NOT EXISTS einladung (                                   -- Verwalter erlaubt SSO vorab für ein Konto: Einmal-Link
  hash        BLOB PRIMARY KEY,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  bis         REAL NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS sitzung (
  id          INTEGER PRIMARY KEY,
  hash        BLOB NOT NULL UNIQUE,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  art         TEXT NOT NULL CHECK (art IN ('passwort', 'sso', 'einrichtung')),
  geraet      TEXT NOT NULL DEFAULT '',                   -- gekürzter User-Agent, nur zum Wiedererkennen in der Liste
  angelegt    REAL NOT NULL,
  zuletzt     REAL NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS geraet (                                      -- Gerät mit früherer erfolgreicher Anmeldung: eigene Bremse
  hash        BLOB PRIMARY KEY,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  angelegt    REAL NOT NULL                               -- letzte Anmeldung mit Passwort; die 20 neuesten je Konto bleiben
) STRICT;

CREATE TABLE IF NOT EXISTS bremse (                                      -- na:<hash des Namens>:<Adresse>, n:<hash des Namens> (Vorrat: zuletzt = wann er wieder voll ist), a:<Adresse>, g:<Gerät>
  schluessel  TEXT PRIMARY KEY,
  fehler      INTEGER NOT NULL,
  zuletzt     REAL NOT NULL
) STRICT;

DROP TABLE IF EXISTS oidc_ablauf;                                     -- SSO-Vorgänge stehen im signierten Cookie

CREATE TABLE IF NOT EXISTS einstellung (
  name        TEXT PRIMARY KEY,
  wert        TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS hinweis (                                     -- zeigt der Kontoinhaber bei der nächsten Anmeldung
  id          INTEGER PRIMARY KEY,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  art         TEXT NOT NULL CHECK (art IN ('sso_verknuepft', 'passwort_zurueckgesetzt', 'passwort_gesetzt')),
  zeit        REAL NOT NULL
) STRICT;
-- Version 5: 'passwort_gesetzt' kam dazu. Die Prüfung einer Spalte ändert SQLite nur über eine neue Tabelle; der Inhalt bleibt.
CREATE TABLE hinweis_neu (
  id          INTEGER PRIMARY KEY,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  art         TEXT NOT NULL CHECK (art IN ('sso_verknuepft', 'passwort_zurueckgesetzt', 'passwort_gesetzt')),
  zeit        REAL NOT NULL
) STRICT;
INSERT INTO hinweis_neu SELECT id, konto_id, art, zeit FROM hinweis;
DROP TABLE hinweis;
ALTER TABLE hinweis_neu RENAME TO hinweis;

CREATE TABLE IF NOT EXISTS verlauf (                                     -- Zugangsänderungen je Konto, letzte 50; keine Route löscht
  id          INTEGER PRIMARY KEY,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  art         TEXT NOT NULL,                              -- passwort_gesetzt|_geaendert|_zurueckgesetzt, sso_verknuepft|_geloest, einladung_erzeugt|_eingeloest, gesperrt, entsperrt
  durch       TEXT NOT NULL CHECK (durch IN ('selbst', 'verwalter', 'container', 'einladung', 'automatisch')),
  zeit        REAL NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS sso_geloescht (                               -- Identitäten gelöschter Konten: nie automatisch neu
  iss         TEXT NOT NULL,
  sub         TEXT NOT NULL,
  PRIMARY KEY (iss, sub)
) STRICT;

-- Bedingungen einer Kursquelle tagsüber, die ein Verwalter bestätigt hat (lotwise/kurse/tag/zustimmung.py). Ohne Zeile keine Anfrage.
CREATE TABLE IF NOT EXISTS zustimmung (
  quelle      TEXT PRIMARY KEY,
  fassung     TEXT NOT NULL,
  konto_id    INTEGER REFERENCES konto(id) ON DELETE CASCADE,       -- NULL nur im Entwicklungsmodus (Musternutzer ohne Konto)
  zeit        REAL NOT NULL
) STRICT;

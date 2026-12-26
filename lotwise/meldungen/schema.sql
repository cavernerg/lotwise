-- Meldungen je Konto: nutzer/<id>/meldungen.sqlite. Zeiten in UTC als Text 'JJJJ-MM-TTTHH:MM:SSZ'.
-- Verweise auf depot.sqlite (ISIN, Buchungs-, Dokument- oder Prüfpunkt-ID) ohne Fremdschlüssel; fehlt das Ziel, wird die
-- Regel 'verwaist'. Der Verlauf ist ausgang mit seinen Zustellungen und Sendungen.

CREATE TABLE meldeweg (
  id             INTEGER PRIMARY KEY,
  name           TEXT NOT NULL,
  dienst         TEXT NOT NULL CHECK (dienst IN ('pushover','ntfy','gotify','telegram','mail','apprise')),
  adresse        BLOB,                                    -- Apprise-Adresse, verschlüsselt (geheim.py); nie im Klartext
  anzeige        TEXT NOT NULL,                           -- kurze Erkennung ohne Geheimnis
  stufe          TEXT NOT NULL DEFAULT 'prozente' CHECK (stufe IN ('betraege','prozente','hinweis')),
  aktiv          INTEGER NOT NULL DEFAULT 1 CHECK (aktiv IN (0,1)),
  gestoert_seit  TEXT,
  fehler_folge   INTEGER NOT NULL DEFAULT 0,
  fehler_seit    TEXT,                                    -- erste gescheiterte Sendung der laufenden Folge
  zuletzt_ok     TEXT,
  test_zuletzt   TEXT,
  angelegt       TEXT NOT NULL,
  fehler_zuletzt TEXT                                     -- jüngster Fehlschlag der laufenden Folge
) STRICT;

CREATE TABLE regel (
  id            INTEGER PRIMARY KEY,
  art           TEXT NOT NULL,
  gruppe        TEXT NOT NULL,
  ziel          TEXT NOT NULL DEFAULT 'alle',             -- alle | depot | papier | kauf
  ziel_id       TEXT,                                     -- ISIN oder Buchungs-ID
  parameter     TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(parameter)),
  name          TEXT,
  zustand       TEXT NOT NULL DEFAULT 'scharf'
                CHECK (zustand IN ('scharf','ausgeloest','pausiert','erledigt','ruht','verwaist')),
  zustand_vor   TEXT,                                     -- Zustand vor der Pause (ausgewertet wird weiter)
  pause_bis     TEXT,
  einmalig      INTEGER NOT NULL DEFAULT 0 CHECK (einmalig IN (0,1)),
  ausloesungen  INTEGER NOT NULL DEFAULT 0,
  letzter_wert  REAL,
  ausgewertet   TEXT,
  angelegt      TEXT NOT NULL,
  merk          TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(merk))   -- bis, still, schwelle: siehe migrationen/003_merk.sql
) STRICT;

CREATE TABLE regel_weg (                                  -- leer für eine Regel = alle aktiven Meldewege
  regel_id  INTEGER NOT NULL REFERENCES regel(id) ON DELETE CASCADE,
  weg_id    INTEGER NOT NULL REFERENCES meldeweg(id) ON DELETE CASCADE,
  PRIMARY KEY (regel_id, weg_id)
) STRICT, WITHOUT ROWID;

CREATE TABLE ausgang (
  id         INTEGER PRIMARY KEY,
  regel_id   INTEGER REFERENCES regel(id) ON DELETE SET NULL,
  art        TEXT NOT NULL,
  gruppe     TEXT NOT NULL,
  anlass     TEXT NOT NULL,                               -- eindeutig je Regel, z. B. pruefpunkt:812:2026-12-16T11:00:00
  fakten     TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(fakten)),
  erstellt   TEXT NOT NULL,
  zustand    TEXT NOT NULL DEFAULT 'wartet'
             CHECK (zustand IN ('wartet','gebuendelt','ausgelassen','grundstand','vermerk')),
  gelesen    INTEGER NOT NULL DEFAULT 0 CHECK (gelesen IN (0,1)),
  UNIQUE (regel_id, anlass)
) STRICT;
CREATE INDEX ausgang_erstellt ON ausgang(erstellt);

CREATE TABLE sendung (                                    -- eine Nachricht an einen Meldeweg, bündelt Anlässe
  id                 INTEGER PRIMARY KEY,
  weg_id             INTEGER NOT NULL REFERENCES meldeweg(id) ON DELETE CASCADE,
  zustand            TEXT NOT NULL DEFAULT 'wartet'
                     CHECK (zustand IN ('wartet','sendet','gesendet','fehler','unklar','trocken')),
  versuche           INTEGER NOT NULL DEFAULT 0,
  naechster_versuch  TEXT,
  erstellt           TEXT NOT NULL,
  gesendet           TEXT,
  fehlerklasse       TEXT,
  hinweis            TEXT                                 -- fester Zusatz (z. B. Lotwise war aus), nie freier Text
) STRICT;
CREATE INDEX sendung_zustand ON sendung(zustand, naechster_versuch);

CREATE TABLE zustellung (                                 -- welcher Anlass an welchen Meldeweg, in welcher Sendung
  ausgang_id  INTEGER NOT NULL REFERENCES ausgang(id) ON DELETE CASCADE,
  weg_id      INTEGER NOT NULL REFERENCES meldeweg(id) ON DELETE CASCADE,
  sendung_id  INTEGER REFERENCES sendung(id) ON DELETE CASCADE,
  PRIMARY KEY (ausgang_id, weg_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX zustellung_offen ON zustellung(weg_id, sendung_id);
CREATE INDEX zustellung_sendung ON zustellung(sendung_id);

CREATE TABLE einstellung (
  schluessel  TEXT PRIMARY KEY,
  wert        TEXT NOT NULL CHECK (json_valid(wert))
) STRICT, WITHOUT ROWID;

CREATE TABLE kurs_tag (                                   -- je Papier nur der letzte Kurs tagsüber; nie in kurs der depot.sqlite
  isin     TEXT PRIMARY KEY,
  preis    REAL NOT NULL,
  waehrung TEXT NOT NULL,
  zeit     TEXT NOT NULL,
  quelle   TEXT NOT NULL,
  platz    TEXT
) STRICT, WITHOUT ROWID;

CREATE TABLE quellplatz (
  isin      TEXT PRIMARY KEY,
  quelle    TEXT NOT NULL,
  platz     TEXT,
  bestimmt  TEXT NOT NULL
) STRICT, WITHOUT ROWID;

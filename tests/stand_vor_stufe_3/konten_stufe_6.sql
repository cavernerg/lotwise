-- Konten, wie sie Lotwise mit Schemastufe 6 hinterlassen hat (erfundene Daten, aus dem damaligen Code erzeugt). Ändert sich nie mehr.
PRAGMA foreign_keys=OFF;
BEGIN TRANSACTION;
CREATE TABLE bremse (                                      -- na:<hash des Namens>:<Adresse>, n:<hash des Namens> (Vorrat: zuletzt = wann er wieder voll ist), a:<Adresse>, g:<Gerät>
  schluessel  TEXT PRIMARY KEY,
  fehler      INTEGER NOT NULL,
  zuletzt     REAL NOT NULL
) STRICT;
CREATE TABLE einladung (                                   -- Verwalter erlaubt SSO vorab für ein Konto: Einmal-Link
  hash        BLOB PRIMARY KEY,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  bis         REAL NOT NULL
) STRICT;
INSERT INTO "einladung" VALUES(X'CB531BFE5996735E63284953E451194C461C579EDB3D3E8AEA35EFBD5EEA13D9',3,1798620997.7866504);
CREATE TABLE einstellung (
  name        TEXT PRIMARY KEY,
  wert        TEXT NOT NULL
) STRICT;
CREATE TABLE geraet (                                      -- Gerät mit früherer erfolgreicher Anmeldung: eigene Bremse
  hash        BLOB PRIMARY KEY,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  angelegt    REAL NOT NULL                               -- letzte Anmeldung mit Passwort; die 20 neuesten je Konto bleiben
) STRICT;
INSERT INTO "geraet" VALUES(X'474B05F1F0A1E03DE72BB20FDEFAF59045AE38FE48CEF1C2CEB62C3D8628EBC7',1,1798016198.8666339);
CREATE TABLE "hinweis" (
  id          INTEGER PRIMARY KEY,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  art         TEXT NOT NULL CHECK (art IN ('sso_verknuepft', 'passwort_zurueckgesetzt', 'passwort_gesetzt')),
  zeit        REAL NOT NULL
) STRICT;
INSERT INTO "hinweis" VALUES(1,2,'passwort_zurueckgesetzt',1798016197.7574861);
INSERT INTO "hinweis" VALUES(2,2,'sso_verknuepft',1798016197.7665501);
CREATE TABLE konto (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,          -- nie wiederverwendet: Ordner nutzer/<id>/ gehört nie zwei Konten
  name        TEXT NOT NULL,
  schluessel  TEXT NOT NULL UNIQUE,                       -- name nach NFKC und casefold: „Erika“ und „erika“ sind dasselbe Konto
  hash        TEXT,                                       -- scrypt$<log2 n>$<r>$<p>$<salz>$<hash>; NULL = kein lokales Passwort
  verwalter   INTEGER NOT NULL DEFAULT 0 CHECK (verwalter IN (0, 1)),
  gesperrt    INTEGER NOT NULL DEFAULT 0 CHECK (gesperrt IN (0, 1)),
  angelegt    REAL NOT NULL,
  zuletzt     REAL                                        -- letzte erfolgreiche Anmeldung
) STRICT;
INSERT INTO "konto" VALUES(1,'erika','erika','scrypt$4$8$1$qxDwMs4bHlFiX03BebmtFw$phaa1tc5Hy78i0WwpCNKQdJYbdLCDJy5DDuN_uoi51o',1,0,1798016197.7363758,1798016198.8559372);
INSERT INTO "konto" VALUES(2,'max','max','scrypt$4$8$1$7Xi0R67RTAWmq0-Fc1Q35w$geehZBptboFKfjy8989xnEW0IK8HamuBDGuirs45AFc',0,0,1798016197.7469447,1798016197.8148515);
INSERT INTO "konto" VALUES(3,'lena','lena',NULL,0,0,1798016197.7763579,NULL);
CREATE TABLE sitzung (
  id          INTEGER PRIMARY KEY,
  hash        BLOB NOT NULL UNIQUE,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  art         TEXT NOT NULL CHECK (art IN ('passwort', 'sso', 'einrichtung')),
  geraet      TEXT NOT NULL DEFAULT '',                   -- gekürzter User-Agent, nur zum Wiedererkennen in der Liste
  angelegt    REAL NOT NULL,
  zuletzt     REAL NOT NULL
) STRICT;
INSERT INTO "sitzung" VALUES(1,X'AFE2D9BE6F37DAF26CCC7C2E1407A021B0A75EBA851888C9D2463A96158A111D',1,'passwort','testclient',1798016198.8559372,1798016198.8559372);
CREATE TABLE sso (                                         -- Verknüpfung nur über iss und sub
  iss         TEXT NOT NULL,
  sub         TEXT NOT NULL,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  angelegt    REAL NOT NULL,
  PRIMARY KEY (iss, sub)
) STRICT;
INSERT INTO "sso" VALUES('https://sso.example.org','muster-max',2,1798016197.7663739);
CREATE TABLE sso_geloescht (                               -- Identitäten gelöschter Konten: nie automatisch neu
  iss         TEXT NOT NULL,
  sub         TEXT NOT NULL,
  PRIMARY KEY (iss, sub)
) STRICT;
CREATE TABLE verlauf (                                     -- Zugangsänderungen je Konto, letzte 50; keine Route löscht
  id          INTEGER PRIMARY KEY,
  konto_id    INTEGER NOT NULL REFERENCES konto(id) ON DELETE CASCADE,
  art         TEXT NOT NULL,                              -- passwort_gesetzt|_geaendert|_zurueckgesetzt, sso_verknuepft|_geloest, einladung_erzeugt|_eingeloest, gesperrt, entsperrt
  durch       TEXT NOT NULL CHECK (durch IN ('selbst', 'verwalter', 'container', 'einladung', 'automatisch')),
  zeit        REAL NOT NULL
) STRICT;
INSERT INTO "verlauf" VALUES(1,1,'passwort_gesetzt','verwalter',1798016197.7379246);
INSERT INTO "verlauf" VALUES(2,2,'passwort_gesetzt','verwalter',1798016197.7479575);
INSERT INTO "verlauf" VALUES(3,2,'passwort_zurueckgesetzt','verwalter',1798016197.7575419);
INSERT INTO "verlauf" VALUES(4,2,'sso_verknuepft','selbst',1798016197.7664566);
INSERT INTO "verlauf" VALUES(5,3,'einladung_erzeugt','verwalter',1798016197.7866948);
CREATE TABLE zustimmung (
  quelle      TEXT PRIMARY KEY,
  fassung     TEXT NOT NULL,
  konto_id    INTEGER REFERENCES konto(id) ON DELETE CASCADE,       -- NULL nur im Entwicklungsmodus (Musternutzer ohne Konto)
  zeit        REAL NOT NULL
) STRICT;
INSERT INTO "zustimmung" VALUES('quelle','2026-01-01',1,5.0);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('konto',3);
COMMIT;
PRAGMA user_version = 6;

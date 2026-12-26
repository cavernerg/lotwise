-- Schemastufe 4: Einzahlungen und Auszahlungen von Hand. Gleich lautend am Ende von schema.sql (neue Datenbanken).
CREATE TABLE kontobuchung (                         -- Einzahlung oder Auszahlung, die der Nutzer nennt (von Hand oder aus einer Importdatei)
  id           INTEGER PRIMARY KEY,
  konto        INTEGER NOT NULL REFERENCES bankkonto(id),
  art          TEXT NOT NULL CHECK (art IN ('einzahlung','auszahlung')),
  datum        TEXT NOT NULL CHECK (datum GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
  betrag_kw    INTEGER NOT NULL CHECK (betrag_kw > 0),      -- Hundertstel der Kontowaehrung, immer positiv: die Richtung sagt art
  notiz        TEXT,
  quelle       TEXT NOT NULL CHECK (quelle IN ('hand','datei')),
  stapel_id    INTEGER REFERENCES stapel(id),
  aktiv        INTEGER NOT NULL DEFAULT 1 CHECK (aktiv IN (0,1)),       -- 0 = ausser Kraft: zaehlt nicht, bleibt mit Verlauf stehen
  dieselbe     TEXT,                                -- Schluessel der Auszugszeile, die der Nutzer als dieselbe Zahlung genannt hat
  andere       TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(andere)),   -- Schluessel der Zeilen, die nach Angabe des Nutzers andere Zahlungen sind
  bewegung_id  INTEGER REFERENCES kontobewegung(id) ON DELETE SET NULL, -- Auszugszeile, die sie bestaetigt: dann zaehlt nur diese
  erstellt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  CHECK ((quelle = 'datei') = (stapel_id IS NOT NULL))
) STRICT;
CREATE INDEX kontobuchung_konto ON kontobuchung(konto, datum);
CREATE UNIQUE INDEX kontobuchung_bewegung ON kontobuchung(bewegung_id) WHERE bewegung_id IS NOT NULL;

CREATE TABLE kontobuchung_verlauf (                 -- jede Aenderung mit den Werten davor und danach
  id           INTEGER PRIMARY KEY,
  kontobuchung_id INTEGER NOT NULL REFERENCES kontobuchung(id),
  ereignis     TEXT NOT NULL CHECK (ereignis IN ('angelegt','geaendert','ausser_kraft','antwort','bestaetigt','geloest','zurueckgenommen')),
  wert_alt     TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(wert_alt)),
  wert_neu     TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(wert_neu)),
  grund        TEXT,
  nimmt_zurueck INTEGER UNIQUE REFERENCES kontobuchung_verlauf(id),
  erstellt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
) STRICT;
CREATE INDEX kontobuchung_verlauf_buchung ON kontobuchung_verlauf(kontobuchung_id);

-- ki_ziel kennt eine Art mehr: Tabelle neu anlegen, die Zeilen bleiben
CREATE TABLE ki_ziel_alt AS SELECT * FROM ki_ziel;
DROP TABLE ki_ziel;
CREATE TABLE ki_ziel (                              -- was der Aufruf angelegt oder geaendert hat
  vorgang_id   INTEGER NOT NULL REFERENCES ki_vorgang(id),
  art          TEXT NOT NULL CHECK (art IN ('buchung','frage','papier','dokument','stapel','korrektur','kontobuchung')),
  ziel_id      INTEGER NOT NULL,
  neu          INTEGER NOT NULL CHECK (neu IN (0,1)),
  PRIMARY KEY (art, ziel_id, vorgang_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX ki_ziel_vorgang ON ki_ziel(vorgang_id);
INSERT INTO ki_ziel(vorgang_id, art, ziel_id, neu) SELECT vorgang_id, art, ziel_id, neu FROM ki_ziel_alt;
DROP TABLE ki_ziel_alt;

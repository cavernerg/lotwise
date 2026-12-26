-- Schemastufe 3: Protokoll der Aenderungen ueber den KI-Zugang. Gleich lautend am Ende von schema.sql (neue Datenbanken).
CREATE TABLE ki_vorgang (                           -- je schreibendem Aufruf eines KI-Programms eine Zeile, ohne Betraege und Texte
  id           INTEGER PRIMARY KEY,
  zugang       INTEGER NOT NULL,                    -- Nummer des Schluessels in der Datei der Konten
  name         TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
  werkzeug     TEXT NOT NULL CHECK (length(werkzeug) BETWEEN 1 AND 40),
  erstellt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  datenstand   INTEGER NOT NULL,                    -- nach dem letzten Schreibvorgang des Aufrufs
  umfang       TEXT NOT NULL CHECK (json_valid(umfang))     -- Zahlen je Art, z. B. {"buchungen_neu": 2, "fragen_erledigt": 2}
) STRICT;

CREATE TABLE ki_ziel (                              -- was der Aufruf angelegt oder geaendert hat
  vorgang_id   INTEGER NOT NULL REFERENCES ki_vorgang(id),
  art          TEXT NOT NULL CHECK (art IN ('buchung','frage','papier','dokument','stapel','korrektur')),
  ziel_id      INTEGER NOT NULL,
  neu          INTEGER NOT NULL CHECK (neu IN (0,1)),
  PRIMARY KEY (art, ziel_id, vorgang_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX ki_ziel_vorgang ON ki_ziel(vorgang_id);
-- Nummern geloeschter Zeilen kann SQLite neu vergeben: der Vermerk geht mit
CREATE TRIGGER ki_ziel_buchung AFTER DELETE ON buchung BEGIN DELETE FROM ki_ziel WHERE art = 'buchung' AND ziel_id = OLD.id; END;
CREATE TRIGGER ki_ziel_frage AFTER DELETE ON pruefpunkt BEGIN DELETE FROM ki_ziel WHERE art = 'frage' AND ziel_id = OLD.id; END;
CREATE TRIGGER ki_ziel_papier AFTER DELETE ON papier BEGIN DELETE FROM ki_ziel WHERE art = 'papier' AND ziel_id = OLD.id; END;
CREATE TRIGGER ki_ziel_dokument AFTER DELETE ON dokument BEGIN DELETE FROM ki_ziel WHERE art = 'dokument' AND ziel_id = OLD.id; END;
CREATE TRIGGER ki_ziel_stapel AFTER DELETE ON stapel BEGIN DELETE FROM ki_ziel WHERE art = 'stapel' AND ziel_id = OLD.id; END;

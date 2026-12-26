-- Schemastufe 2: Kontobewegungen. Jede Zeile jedes Kontoauszugs einmal, mit Fundstellen, Saldenkette je Bankkonto und Regeln.
-- Kontobewegungen sind Nachweise, keine Buchungen: die Verbindung zur Buchung steht nur in beleg_bezug (Sicht kontobewegung_buchung).
-- Gleich lautend am Ende von schema.sql (neue Datenbanken).
CREATE TABLE bankkonto (                            -- je Nummer UND Währung (unter einer Nummer kann die Bank mehrere Währungskonten
  id           INTEGER PRIMARY KEY,                 -- führen, je mit eigener Nummerierung und Saldenkette); das Depot weiter nur
  nummer       TEXT NOT NULL CHECK (length(nummer) BETWEEN 3 AND 40 AND nummer NOT GLOB '*[^0-9]*'),   -- aus verrechnungskonten (je Nummer)
  waehrung     TEXT NOT NULL CHECK (length(waehrung) = 3),
  name         TEXT CHECK (name IS NULL OR length(name) <= 60),     -- vom Nutzer
  umfang       TEXT NOT NULL DEFAULT 'alle' CHECK (umfang IN ('alle','aus')),   -- aus = ausgeblendet
  ausgeblendet TEXT,                                -- Zeitpunkt des Ausblendens
  UNIQUE (nummer, waehrung)
) STRICT;

CREATE TABLE kontoauszug (                          -- je Auszug (erstes Dokument, keine Fassung) für die Saldenkette
  dokument_id  INTEGER PRIMARY KEY REFERENCES dokument(id),
  konto        INTEGER NOT NULL REFERENCES bankkonto(id),
  nummer       TEXT, von TEXT, bis TEXT,
  saldo_alt_kw INTEGER, saldo_alt_datum TEXT, saldo_neu_kw INTEGER,   -- Hundertstel der Kontowaehrung
  sicher       INTEGER NOT NULL CHECK (sicher IN (0,1)),              -- Urteil sicher oder vom Nutzer bestaetigt, und die Salden gehen auf
  erfasst      INTEGER NOT NULL DEFAULT 0 CHECK (erfasst IN (0,1))    -- 1 = seine Zeilen sind als Kontobewegungen erfasst
) STRICT;
CREATE INDEX kontoauszug_konto ON kontoauszug(konto, von);

CREATE TABLE kontoregel (                           -- „Text enthält …“ -> Art
  id           INTEGER PRIMARY KEY,
  muster       TEXT NOT NULL CHECK (length(trim(muster)) > 0),
  konto        INTEGER REFERENCES bankkonto(id),    -- NULL = alle Bankkonten
  richtung     TEXT CHECK (richtung IN ('ein','aus')),
  art          TEXT NOT NULL CHECK (art IN ('einzahlung','auszahlung','umbuchung','umbuchung_depot','wertpapier',
                 'ertrag','steuer','gebuehr','zins','sonstiges')),
  angelegt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
) STRICT;

CREATE TABLE kontobewegung (
  id           INTEGER PRIMARY KEY,
  schluessel   TEXT NOT NULL UNIQUE,                -- bew:<Konto-Hash>|<Waehrung>|<Buchungstag>|<Valuta>|<Betrag>|<Saldo danach>#<Zaehler>, ohne Text
  konto        INTEGER NOT NULL REFERENCES bankkonto(id),
  buchungstag  TEXT NOT NULL CHECK (buchungstag GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
  valuta       TEXT CHECK (valuta IS NULL OR valuta GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
  betrag_kw    INTEGER NOT NULL,                    -- Hundertstel der Kontowaehrung, Vorzeichen wie im Auszug
  waehrung     TEXT NOT NULL CHECK (length(waehrung) = 3),   -- die des Bankkontos
  betrag_ct    INTEGER,                             -- EUR-Cent; Fremdwaehrung mit EZB-Kurs des Buchungstags, NULL solange er fehlt
  saldo_kw     INTEGER,                             -- Saldo nach dieser Zeile laut ihrem ersten Auszug
  vorgang      TEXT, text TEXT,                     -- Verwendungszweck, soweit das Extrakt ihn hat
  gegenpartei  TEXT,
  bankkategorie TEXT,
  wertpapier   INTEGER NOT NULL CHECK (wertpapier IN (0,1)),   -- 1 = Zeile mit Depotbezug
  gegen_konto  TEXT,                                -- volle Nummer eines eigenen Bankkontos, wenn der Text es nennt
  suchtext     TEXT,                                -- klein, Umlaute ersetzt: Vorgang, Text, Gegenpartei
  art          TEXT NOT NULL CHECK (art IN ('einzahlung','auszahlung','umbuchung','umbuchung_depot','wertpapier',
                 'ertrag','steuer','gebuehr','zins','sonstiges')),
  art_quelle   TEXT NOT NULL CHECK (art_quelle IN ('bank','buchung','vorschlag','regel','bestaetigt','hand')),
  bestaetigt_als TEXT,                              -- frueher so bestaetigt, inzwischen spricht ein besserer Beleg fuer art (dann Vorschlag)
  regel_id     INTEGER REFERENCES kontoregel(id),
  notiz        TEXT,
  quelle       TEXT NOT NULL DEFAULT 'auszug' CHECK (quelle IN ('auszug','csv'))
) STRICT;
CREATE INDEX kontobewegung_liste ON kontobewegung(konto, buchungstag, id, betrag_kw, waehrung);   -- Betrag und Waehrung: Summen ohne die Zeilen
CREATE INDEX kontobewegung_art ON kontobewegung(art, buchungstag);

CREATE TABLE kontobewegung_fundstelle (             -- Auszug und Zeile, in denen eine Kontobewegung steht (eine oder mehrere)
  dokument_id  INTEGER NOT NULL REFERENCES dokument(id),
  position     INTEGER NOT NULL,
  bewegung_id  INTEGER NOT NULL REFERENCES kontobewegung(id),
  extrakt_id   INTEGER REFERENCES extrakt(id),
  saldo_kw     INTEGER,                             -- Saldo nach dieser Zeile laut diesem Auszug (Vermerk, wenn Fundstellen abweichen)
  PRIMARY KEY (dokument_id, position)
) STRICT, WITHOUT ROWID;
CREATE INDEX kontobewegung_fundstelle_bewegung ON kontobewegung_fundstelle(bewegung_id);

CREATE TABLE kontobewegung_verlauf (                -- Angaben des Nutzers zur Art (von Hand, bestaetigt, zurueckgenommen) mit Grund und Zeit
  id           INTEGER PRIMARY KEY,
  bewegung_id  INTEGER NOT NULL REFERENCES kontobewegung(id) ON DELETE CASCADE,
  art_alt      TEXT NOT NULL, quelle_alt TEXT NOT NULL,
  art_neu      TEXT NOT NULL, quelle_neu TEXT NOT NULL,
  grund        TEXT,
  erstellt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
) STRICT;
CREATE INDEX kontobewegung_verlauf_bewegung ON kontobewegung_verlauf(bewegung_id);

CREATE INDEX beleg_bezug_position ON beleg_bezug(dokument_id, position);

-- Bewegung -> Buchungen, nie kopiert. Je Fundstelle eine Zeile: steht eine Bewegung in zwei Auszuegen, kann dieselbe Buchung zweimal vorkommen
-- (wer zaehlt oder auflistet, fasst zusammen). Ohne DISTINCT, damit eine Unterabfrage je Bewegung ueber die Indizes laeuft
CREATE VIEW kontobewegung_buchung(bewegung_id, buchung_id, rolle) AS
  SELECT f.bewegung_id, z.buchung_id, z.rolle
  FROM kontobewegung_fundstelle f JOIN beleg_bezug z ON z.dokument_id = f.dokument_id AND z.position = f.position;

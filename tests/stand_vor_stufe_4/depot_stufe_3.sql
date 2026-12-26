BEGIN TRANSACTION;
CREATE TABLE abgleich (                             -- Ergebnis je Stichtag und Papier, Bankseite summiert
  depot_id     TEXT NOT NULL REFERENCES depot(id),
  stichtag     TEXT NOT NULL,
  papier_id    INTEGER NOT NULL REFERENCES papier(id),
  bank_e6      INTEGER, app_e6 INTEGER,
  kursabweichung REAL,
  status       TEXT NOT NULL CHECK (status IN ('ok','hinweis','abweichung','quittiert')),
  ursache      TEXT, grund TEXT,
  PRIMARY KEY (depot_id, stichtag, papier_id)
) STRICT, WITHOUT ROWID;
CREATE TABLE bankkonto (                            -- je Nummer UND Währung (unter einer Nummer kann die Bank mehrere Währungskonten
  id           INTEGER PRIMARY KEY,                 -- führen, je mit eigener Nummerierung und Saldenkette); das Depot weiter nur
  nummer       TEXT NOT NULL CHECK (length(nummer) BETWEEN 3 AND 40 AND nummer NOT GLOB '*[^0-9]*'),   -- aus verrechnungskonten (je Nummer)
  waehrung     TEXT NOT NULL CHECK (length(waehrung) = 3),
  name         TEXT CHECK (name IS NULL OR length(name) <= 60),     -- vom Nutzer
  umfang       TEXT NOT NULL DEFAULT 'alle' CHECK (umfang IN ('alle','aus')),   -- aus = ausgeblendet
  ausgeblendet TEXT,                                -- Zeitpunkt des Ausblendens
  UNIQUE (nummer, waehrung)
) STRICT;
INSERT INTO "bankkonto" VALUES(1,'999999903','EUR',NULL,'alle',NULL);
CREATE TABLE beleg_bezug (                          -- Buchung <-> Dokument, n:m
  id           INTEGER PRIMARY KEY,
  buchung_id   INTEGER NOT NULL REFERENCES buchung(id),
  dokument_id  INTEGER NOT NULL REFERENCES dokument(id),   -- immer das erste Dokument, nie eine Fassung
  extrakt_id   INTEGER REFERENCES extrakt(id),
  position     INTEGER,                             -- Zeile im Extrakt (Kontoauszug-Umsatz); NULL = ganzer Beleg
  rolle        TEXT NOT NULL CHECK (rolle IN ('haupt','teil','bestaetigung'))
) STRICT;
INSERT INTO "beleg_bezug" VALUES(1,1,1,1,NULL,'haupt');
INSERT INTO "beleg_bezug" VALUES(2,2,2,2,NULL,'haupt');
INSERT INTO "beleg_bezug" VALUES(3,3,3,3,NULL,'haupt');
INSERT INTO "beleg_bezug" VALUES(4,4,4,4,NULL,'haupt');
CREATE TABLE beleg_schluessel (                     -- Ebene 2: Belegnummer, Ordernummer, Teilbelegnummer, Ertragsschluessel
  schluessel   TEXT PRIMARY KEY,                    -- z. B. 'abr:<belegnr>', 'order:<nr>', 'ertrag:<depot>|<isin>|<art>|<zahltag>|<stueck>|<brutto>|<netto>|<storno>'
  dokument_id  INTEGER NOT NULL REFERENCES dokument(id),
  buchung_id   INTEGER REFERENCES buchung(id)       -- NULL bei Berichten oder solange in der Pruefliste
) STRICT, WITHOUT ROWID;
INSERT INTO "beleg_schluessel" VALUES('abr:muster1',1,1);
INSERT INTO "beleg_schluessel" VALUES('abr:muster2',2,2);
INSERT INTO "beleg_schluessel" VALUES('abr:muster3',3,3);
INSERT INTO "beleg_schluessel" VALUES('abr:muster4',4,4);
CREATE TABLE bestand_bank (                         -- Stichtagsbestaende laut Bank (aus Bestandsberichten, fuer den Abgleich)
  id           INTEGER PRIMARY KEY,
  depot_id     TEXT NOT NULL REFERENCES depot(id),
  stichtag     TEXT NOT NULL,
  dokument_id  INTEGER NOT NULL REFERENCES dokument(id),
  zeile        INTEGER NOT NULL,                    -- Position im Bericht; dasselbe Papier kann mehrere Zeilen haben
  papier_id    INTEGER REFERENCES papier(id),       -- NULL = Kennung noch nicht zugeordnet
  kennung_roh  TEXT NOT NULL, name_roh TEXT,
  stueck_e6    INTEGER NOT NULL,
  kurs         REAL, kurs_waehrung TEXT, marktwert_ct INTEGER,
  datum_letzte_buchung TEXT, sitz_emittent TEXT,
  UNIQUE (dokument_id, zeile)
) STRICT;
CREATE TABLE buchung (
  id            INTEGER PRIMARY KEY,                -- zugleich Tranchen-ID bei Zugaengen
  depot_id      TEXT NOT NULL REFERENCES depot(id),
  papier_id     INTEGER REFERENCES papier(id),
  art           TEXT NOT NULL CHECK (art IN (
                  'kauf','einlieferung','wahldividende','bezug','abspaltung',               -- Zugaenge
                  'verkauf','rueckgabe','rueckzahlung','knockout','auslieferung',           -- Abgaenge
                  'dividende','ausschuettung','kupon','kapitalrueckzahlung','bezugsrecht',  -- Ertraege
                  'sachdividende','vorabpauschale','thesaurierung',
                  'split','kennungswechsel',                                                -- Kapitalmassnahmen
                  'gebuehr','steuer')),                                                     -- Gebuehr/Steuer
  unterart      TEXT,                               -- Konto-Kategorie, barspitze, zeichnung, kauf/verkauf (Bezugsrecht)
  datum         TEXT NOT NULL CHECK (datum GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
  zeit          TEXT CHECK (zeit IS NULL OR zeit GLOB '[0-2][0-9]:[0-5][0-9]:[0-5][0-9]'),
  ex_tag        TEXT CHECK (ex_tag IS NULL OR ex_tag GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
  datum_von     TEXT, datum_bis TEXT,               -- Eingangstag nur eingegrenzt
  stueck_e6     INTEGER CHECK (stueck_e6 IS NULL OR stueck_e6 > 0),  -- laut Beleg, Stueckelung am datum
  kurs          REAL, kurs_waehrung TEXT, devisenkurs REAL,          -- nur Anzeige/Export
  brutto_ct     INTEGER,
  stueckzinsen_ct INTEGER NOT NULL DEFAULT 0,        -- Anleihen: gezahlte (Kauf) bzw. vereinnahmte (Verkauf, Rückgabe) Stückzinsen
  gebuehren_ct  INTEGER NOT NULL DEFAULT 0,
  steuern_ct    INTEGER NOT NULL DEFAULT 0,
  netto_ct      INTEGER,                            -- Zugang: Einstand; Abgang: Gutschrift; Ertrag: netto (Vorzeichen Anlegersicht)
  einstand_quelle TEXT CHECK (einstand_quelle IN ('abrechnung','steuer','konto','rechnerisch','nennwert','marktwert','eigen')),
  herkunft      TEXT CHECK (herkunft IN ('kauf','einlieferung','ohne_beleg','wahldividende','bezug','abspaltung')),
  verh_z        INTEGER CHECK (verh_z IS NULL OR verh_z > 0),  -- z neue ...
  verh_n        INTEGER CHECK (verh_n IS NULL OR verh_n > 0),  -- ... fuer n alte
  gegen_papier_id INTEGER REFERENCES papier(id),    -- Abspaltung/Wahldividende: Papier, das die Sachdividende erhaelt; Kennungswechsel: altes Papier
  gehoert_zu    INTEGER REFERENCES buchung(id),     -- Bezugsrechte-Kauf -> Bezug (Betrag fliesst in den Einstand)
  storno_von    INTEGER UNIQUE REFERENCES buchung(id),
  ersetzt_durch INTEGER REFERENCES buchung(id),     -- Handeingabe ist in einer anderen aufgegangen (n:1 Verknuepfung)
  quelle        TEXT NOT NULL CHECK (quelle IN ('import','hand','altbestand','datei')),   -- datei: aus einer Importdatei, verhaelt sich wie hand
  stapel_id     INTEGER REFERENCES stapel(id),
  aktiv         INTEGER NOT NULL DEFAULT 1 CHECK (aktiv IN (0,1)),
  notiz         TEXT,
  einheit       TEXT NOT NULL DEFAULT 'stueck' CHECK (einheit IN ('stueck','prozent')),   -- prozent = stueck_e6 ist Nominal
  beleg_erwartet INTEGER NOT NULL DEFAULT 1 CHECK (beleg_erwartet IN (0,1)),              -- 0 = "Beleg kommt nicht"
  betrag_fw_brutto INTEGER, betrag_fw_netto INTEGER,    -- Betraege in Belegwaehrung, Hundertstel
  waehrung_fw   TEXT CHECK (waehrung_fw IS NULL OR length(waehrung_fw) = 3),
  fx_quelle     TEXT CHECK (fx_quelle IN ('beleg','ezb')),
  erstellt      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  CHECK ((quelle = 'datei') = (stapel_id IS NOT NULL)),
  CHECK (stueckzinsen_ct = 0 OR art IN ('kauf','verkauf','rueckgabe')),
  CHECK ((betrag_fw_brutto IS NULL AND betrag_fw_netto IS NULL) OR waehrung_fw IS NOT NULL),
  -- Regeln je Art
  CHECK (papier_id IS NOT NULL OR art IN ('gebuehr','steuer')),
  CHECK (art NOT IN ('kauf','einlieferung','wahldividende','bezug','abspaltung',
                     'verkauf','rueckgabe','rueckzahlung','knockout','auslieferung') OR stueck_e6 IS NOT NULL),
  CHECK (art NOT IN ('kauf','einlieferung','wahldividende','bezug','abspaltung')
         OR (einstand_quelle IS NOT NULL AND herkunft IS NOT NULL
             AND coalesce(netto_ct >= 0, einstand_quelle = 'marktwert'))),  -- leer nur bei Marktwert ohne Kurs
  CHECK (art IN ('kauf','einlieferung','wahldividende','bezug','abspaltung') OR (einstand_quelle IS NULL AND herkunft IS NULL)),
  CHECK (art NOT IN ('verkauf','rueckgabe','rueckzahlung','knockout')
         OR (brutto_ct IS NOT NULL AND brutto_ct >= 0 AND netto_ct IS NOT NULL)),
  CHECK (art <> 'auslieferung' OR netto_ct IS NULL OR netto_ct >= 0),
  CHECK (art NOT IN ('verkauf','rueckgabe','rueckzahlung','knockout','auslieferung') OR (netto_ct IS NULL) = (brutto_ct IS NULL)),
  CHECK (art NOT IN ('dividende','ausschuettung','kupon','kapitalrueckzahlung','bezugsrecht',
                     'sachdividende','vorabpauschale','thesaurierung','gebuehr','steuer')
         OR (brutto_ct IS NOT NULL AND netto_ct IS NOT NULL)),
  CHECK (art NOT IN ('split','kennungswechsel') OR (verh_z IS NOT NULL AND verh_n IS NOT NULL)),
  CHECK (art IN ('split','kennungswechsel') OR (verh_z IS NULL AND verh_n IS NULL)),
  CHECK (art <> 'abspaltung' OR gegen_papier_id IS NOT NULL),
  CHECK (art <> 'kennungswechsel' OR (gegen_papier_id IS NOT NULL AND gegen_papier_id <> papier_id)),
  CHECK (art <> 'wahldividende' OR gegen_papier_id IS NULL OR gegen_papier_id = papier_id),
  CHECK (gegen_papier_id IS NULL OR art IN ('abspaltung','wahldividende','kennungswechsel')),
  CHECK (gehoert_zu IS NULL OR art = 'bezugsrecht'),
  CHECK (art NOT IN ('gebuehr','steuer') OR papier_id IS NOT NULL OR unterart IS NOT NULL),
  CHECK (storno_von IS NULL OR storno_von <> id),
  CHECK (ersetzt_durch IS NULL OR (ersetzt_durch <> id AND aktiv = 0)),
  CHECK (datum_von IS NULL OR datum_von <= datum),
  CHECK (datum_bis IS NULL OR datum_bis >= datum)
) STRICT;
INSERT INTO "buchung" VALUES(1,'eigen',1,'kauf',NULL,'2025-03-14',NULL,NULL,NULL,NULL,40000000,NULL,NULL,NULL,NULL,0,0,0,100000,'abrechnung','kauf',NULL,NULL,NULL,NULL,NULL,NULL,'import',NULL,1,NULL,'stueck',1,NULL,NULL,NULL,NULL,'2026-12-23T08:56:37');
INSERT INTO "buchung" VALUES(2,'eigen',2,'kauf',NULL,'2025-06-20',NULL,NULL,NULL,NULL,10000000,NULL,NULL,NULL,NULL,0,0,0,27000,'abrechnung','kauf',NULL,NULL,NULL,NULL,NULL,NULL,'import',NULL,1,NULL,'stueck',1,NULL,NULL,NULL,NULL,'2026-12-23T08:56:37');
INSERT INTO "buchung" VALUES(3,'eigen',2,'dividende',NULL,'2026-03-13',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,1400,0,0,300,1100,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'import',NULL,1,NULL,'stueck',1,NULL,NULL,NULL,NULL,'2026-12-23T08:56:37');
INSERT INTO "buchung" VALUES(4,'eigen',2,'verkauf',NULL,'2026-05-15',NULL,NULL,NULL,NULL,4000000,NULL,NULL,NULL,12000,0,0,0,12000,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'import',NULL,1,NULL,'stueck',1,NULL,NULL,NULL,NULL,'2026-12-23T08:56:37');
INSERT INTO "buchung" VALUES(5,'eigen',1,'kauf',NULL,'2025-07-01',NULL,NULL,NULL,NULL,4000000,NULL,NULL,NULL,NULL,0,0,0,12000,'eigen','kauf',NULL,NULL,NULL,NULL,NULL,NULL,'hand',NULL,1,NULL,'stueck',1,NULL,NULL,NULL,NULL,'2026-12-23T08:56:37');
INSERT INTO "buchung" VALUES(6,'eigen',1,'kauf',NULL,'2025-07-02',NULL,NULL,NULL,NULL,6000000,NULL,NULL,NULL,NULL,0,0,0,16000,'eigen','kauf',NULL,NULL,NULL,NULL,NULL,NULL,'hand',NULL,0,NULL,'stueck',1,NULL,NULL,NULL,NULL,'2026-12-23T08:56:37');
INSERT INTO "buchung" VALUES(7,'eigen',1,'verkauf',NULL,'2026-02-03',NULL,NULL,NULL,NULL,12000000,NULL,NULL,NULL,33000,0,0,0,33000,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'hand',NULL,1,NULL,'stueck',1,NULL,NULL,NULL,NULL,'2026-12-23T08:56:37');
CREATE TABLE depot (
  id          TEXT PRIMARY KEY CHECK (id GLOB '[a-z]*'),        -- 'eigen'
  name        TEXT NOT NULL,
  bank_nummern TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(bank_nummern)) -- JSON-Liste der Depotnummern-Endungen, z. B. ["00","01"]
) STRICT;
INSERT INTO "depot" VALUES('eigen','Eigenes Depot','["999999999900","999999999901"]');
CREATE TABLE devisenkurs (                          -- EUR je 1 Einheit Fremdwaehrung
  waehrung     TEXT NOT NULL CHECK (length(waehrung) = 3),
  datum        TEXT NOT NULL CHECK (datum GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
  kurs         REAL NOT NULL CHECK (kurs > 0),
  quelle       TEXT NOT NULL CHECK (quelle IN ('ezb','hand')),
  status       TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok','verdacht','gesperrt')),
  PRIMARY KEY (waehrung, datum)
) STRICT, WITHOUT ROWID;
CREATE TABLE dokument (                             -- eine hochgeladene Datei, unveraenderlich
  id           INTEGER PRIMARY KEY,
  sha256       TEXT NOT NULL UNIQUE CHECK (length(sha256) = 64),     -- Ebene 1
  md5          TEXT,                                -- fuer einen spaeteren Abgleich mit einer Dokumentenablage
  dateiname    TEXT NOT NULL,
  pfad         TEXT NOT NULL,                       -- relativ unter dem Belegordner des Kontos
  quelle       TEXT NOT NULL CHECK (quelle IN ('upload','ordner','altbestand','paperless')),
  paperless_id INTEGER,
  belegart     TEXT,
  belegdatum   TEXT,
  technik      TEXT,                                -- Textgewinnung/Generator
  fassung_von  INTEGER REFERENCES dokument(id),     -- Ebene 2: weitere Fassung desselben Belegs
  zustand      TEXT NOT NULL DEFAULT 'neu' CHECK (zustand IN ('neu','gelesen','pruefung','gebucht','ignoriert','fehler')),
  grund        TEXT,                                -- bei ignoriert/fehler
  eingang      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  CHECK (fassung_von IS NULL OR fassung_von <> id)
) STRICT;
INSERT INTO "dokument" VALUES(1,'0000000000000000000000000000000000000000000000000000000000000001',NULL,'beleg-1.pdf','belege/0000000000000000000000000000000000000000000000000000000000000001','upload',NULL,NULL,NULL,NULL,NULL,'gelesen',NULL,'2026-12-23T08:56:37');
INSERT INTO "dokument" VALUES(2,'0000000000000000000000000000000000000000000000000000000000000002',NULL,'beleg-2.pdf','belege/0000000000000000000000000000000000000000000000000000000000000002','upload',NULL,NULL,NULL,NULL,NULL,'gelesen',NULL,'2026-12-23T08:56:37');
INSERT INTO "dokument" VALUES(3,'0000000000000000000000000000000000000000000000000000000000000003',NULL,'beleg-3.pdf','belege/0000000000000000000000000000000000000000000000000000000000000003','upload',NULL,NULL,NULL,NULL,NULL,'gelesen',NULL,'2026-12-23T08:56:37');
INSERT INTO "dokument" VALUES(4,'0000000000000000000000000000000000000000000000000000000000000004',NULL,'beleg-4.pdf','belege/0000000000000000000000000000000000000000000000000000000000000004','upload',NULL,NULL,NULL,NULL,NULL,'gelesen',NULL,'2026-12-23T08:56:37');
INSERT INTO "dokument" VALUES(5,'0000000000000000000000000000000000000000000000000000000000000005',NULL,'beleg-5.pdf','belege/0000000000000000000000000000000000000000000000000000000000000005','upload',NULL,NULL,NULL,NULL,NULL,'gelesen',NULL,'2026-12-23T08:56:37');
INSERT INTO "dokument" VALUES(6,'0000000000000000000000000000000000000000000000000000000000000006',NULL,'beleg-6.pdf','belege/0000000000000000000000000000000000000000000000000000000000000006','upload',NULL,NULL,NULL,NULL,NULL,'gelesen',NULL,'2026-12-23T08:56:37');
INSERT INTO "dokument" VALUES(7,'0000000000000000000000000000000000000000000000000000000000000007',NULL,'beleg-7.pdf','belege/0000000000000000000000000000000000000000000000000000000000000007','upload',NULL,NULL,NULL,NULL,NULL,'gelesen',NULL,'2026-12-23T08:56:37');
CREATE TABLE einstellung (                         -- auch interne Zaehler (datenstand)
  schluessel   TEXT PRIMARY KEY,
  wert         TEXT NOT NULL CHECK (json_valid(wert))
) STRICT, WITHOUT ROWID;
INSERT INTO "einstellung" VALUES('datenstand','8');
INSERT INTO "einstellung" VALUES('einordnung_stand','"4b95cef862094bb4"');
INSERT INTO "einstellung" VALUES('konto_nachbewertung','{"tag": "2026-12-23", "bezug": 4, "bezug_n": 4, "best_n": 0, "hand": [7, 2], "korr": 5, "extrakt": 7, "zuordnung": ["eigen=[\"999999999900\",\"999999999901\"]", null]}');
INSERT INTO "einstellung" VALUES('regeln_fassung','23');
INSERT INTO "einstellung" VALUES('selbstkontrolle','{"dokument": 7, "beleg_bezug": 4, "buchung": 7, "korrektur": 5, "pruefpunkt": 2, "extrakt": 7, "bestand_bank": 0, "zeit": "2026-12-23T08:56:37", "voll": "2026-12-23T08:56:37.914552+00:00"}');
INSERT INTO "einstellung" VALUES('verbrauchsfolge','"fifo"');
INSERT INTO "einstellung" VALUES('vergleichsindizes_vorgaben','1');
CREATE TABLE extrakt (                              -- unveraenderlich; neuer Parserlauf = neue Zeile
  id           INTEGER PRIMARY KEY,
  dokument_id  INTEGER NOT NULL REFERENCES dokument(id),
  parser       TEXT NOT NULL,
  parser_version TEXT NOT NULL,
  daten        TEXT NOT NULL CHECK (json_valid(daten)),
  erstellt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
) STRICT;
INSERT INTO "extrakt" VALUES(1,1,'muster','1','{}','2026-12-23T08:56:37');
INSERT INTO "extrakt" VALUES(2,2,'muster','1','{}','2026-12-23T08:56:37');
INSERT INTO "extrakt" VALUES(3,3,'muster','1','{}','2026-12-23T08:56:37');
INSERT INTO "extrakt" VALUES(4,4,'muster','1','{}','2026-12-23T08:56:37');
INSERT INTO "extrakt" VALUES(5,5,'muster','1','{}','2026-12-23T08:56:37');
INSERT INTO "extrakt" VALUES(6,6,'muster','1','{}','2026-12-23T08:56:37');
INSERT INTO "extrakt" VALUES(7,7,'muster','1','{}','2026-12-23T08:56:37');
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
CREATE TABLE kontoauszug (                          -- je Auszug (erstes Dokument, keine Fassung) für die Saldenkette
  dokument_id  INTEGER PRIMARY KEY REFERENCES dokument(id),
  konto        INTEGER NOT NULL REFERENCES bankkonto(id),
  nummer       TEXT, von TEXT, bis TEXT,
  saldo_alt_kw INTEGER, saldo_alt_datum TEXT, saldo_neu_kw INTEGER,   -- Hundertstel der Kontowaehrung
  sicher       INTEGER NOT NULL CHECK (sicher IN (0,1)),              -- Urteil sicher oder vom Nutzer bestaetigt, und die Salden gehen auf
  erfasst      INTEGER NOT NULL DEFAULT 0 CHECK (erfasst IN (0,1))    -- 1 = seine Zeilen sind als Kontobewegungen erfasst
) STRICT;
INSERT INTO "kontoauszug" VALUES(7,1,'1','2026-01-01','2026-01-31',0,NULL,50000,1,0);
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
INSERT INTO "kontobewegung" VALUES(1,'bew:muster1',1,'2026-01-05','2026-01-05',70000,'EUR',NULL,NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,'sonstiges','bank',NULL,NULL,NULL,'auszug');
INSERT INTO "kontobewegung" VALUES(2,'bew:muster2',1,'2026-01-20','2026-01-20',-20000,'EUR',NULL,NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,'sonstiges','bank',NULL,NULL,NULL,'auszug');
CREATE TABLE kontobewegung_fundstelle (             -- Auszug und Zeile, in denen eine Kontobewegung steht (eine oder mehrere)
  dokument_id  INTEGER NOT NULL REFERENCES dokument(id),
  position     INTEGER NOT NULL,
  bewegung_id  INTEGER NOT NULL REFERENCES kontobewegung(id),
  extrakt_id   INTEGER REFERENCES extrakt(id),
  saldo_kw     INTEGER,                             -- Saldo nach dieser Zeile laut diesem Auszug (Vermerk, wenn Fundstellen abweichen)
  PRIMARY KEY (dokument_id, position)
) STRICT, WITHOUT ROWID;
INSERT INTO "kontobewegung_fundstelle" VALUES(7,1,1,7,NULL);
INSERT INTO "kontobewegung_fundstelle" VALUES(7,2,2,7,NULL);
CREATE TABLE kontobewegung_verlauf (                -- Angaben des Nutzers zur Art (von Hand, bestaetigt, zurueckgenommen) mit Grund und Zeit
  id           INTEGER PRIMARY KEY,
  bewegung_id  INTEGER NOT NULL REFERENCES kontobewegung(id) ON DELETE CASCADE,
  art_alt      TEXT NOT NULL, quelle_alt TEXT NOT NULL,
  art_neu      TEXT NOT NULL, quelle_neu TEXT NOT NULL,
  grund        TEXT,
  erstellt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
) STRICT;
CREATE TABLE kontoregel (                           -- „Text enthält …“ -> Art
  id           INTEGER PRIMARY KEY,
  muster       TEXT NOT NULL CHECK (length(trim(muster)) > 0),
  konto        INTEGER REFERENCES bankkonto(id),    -- NULL = alle Bankkonten
  richtung     TEXT CHECK (richtung IN ('ein','aus')),
  art          TEXT NOT NULL CHECK (art IN ('einzahlung','auszahlung','umbuchung','umbuchung_depot','wertpapier',
                 'ertrag','steuer','gebuehr','zins','sonstiges')),
  angelegt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now'))
) STRICT;
CREATE TABLE korrektur (                            -- Verlauf aller Aenderungen; nie geaendert oder geloescht
  id           INTEGER PRIMARY KEY,
  buchung_id   INTEGER REFERENCES buchung(id),
  papier_id    INTEGER REFERENCES papier(id),
  feld         TEXT NOT NULL CHECK (feld IN (
                 'aktiv','datum','zeit','ex_tag','datum_von','datum_bis','stueck_e6','kurs','kurs_waehrung','devisenkurs',
                 'brutto_ct','gebuehren_ct','steuern_ct','netto_ct','einstand_quelle','herkunft','unterart',
                 'verh_z','verh_n','gegen_papier_id','gehoert_zu','papier_id','notiz',
                 'beleg_verknuepft','ersetzt_durch','einheit','beleg_erwartet','stueckzinsen_ct','betrag_fw_brutto','betrag_fw_netto','waehrung_fw','fx_quelle',
                 'name','wkn','land','art','anlageklasse','branche','basiswert','waehrung','kursquelle','symbol','boerse','kennung')),
  wert_alt     TEXT CHECK (wert_alt IS NULL OR json_valid(wert_alt)),
  wert_neu     TEXT CHECK (wert_neu IS NULL OR json_valid(wert_neu)),
  grund        TEXT NOT NULL CHECK (length(trim(grund)) > 0),   -- API belegt vor
  nimmt_zurueck INTEGER UNIQUE REFERENCES korrektur(id),
  zu_korrektur INTEGER REFERENCES korrektur(id),     -- mitgeschriebene Zeile (abgeleitetes Feld); Rücknahme nimmt sie mit
  erstellt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  CHECK ((buchung_id IS NULL) <> (papier_id IS NULL))
) STRICT;
INSERT INTO "korrektur" VALUES(1,5,NULL,'netto_ct','11000','12000','Zahl laut Abrechnung',NULL,NULL,'2026-12-23T08:56:37');
INSERT INTO "korrektur" VALUES(2,5,NULL,'stueck_e6','4000000','5000000','vertippt',NULL,NULL,'2026-12-23T08:56:37');
INSERT INTO "korrektur" VALUES(3,5,NULL,'stueck_e6','5000000','4000000','doch richtig',2,NULL,'2026-12-23T08:56:37');
INSERT INTO "korrektur" VALUES(4,6,NULL,'aktiv','1','0','doppelt eingetragen',NULL,NULL,'2026-12-23T08:56:37');
INSERT INTO "korrektur" VALUES(5,NULL,1,'name','"Muster A AG"','"Muster Nord AG"','neuer Name',NULL,NULL,'2026-12-23T08:56:37');
CREATE TABLE kurs (                                 -- Schlusskurs in Handelswaehrung, Stueckelung AM TAG, eingefroren (nie nachtraeglich bereinigt)
  papier_id    INTEGER NOT NULL REFERENCES papier(id),
  datum        TEXT NOT NULL CHECK (datum GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
  quelle       TEXT NOT NULL CHECK (quelle IN ('yahoo','bank','beleg','hand')),
  kurs         REAL NOT NULL CHECK (kurs > 0),      -- verwendeter Wert
  roh          REAL,                                -- Wert wie geliefert, wenn korrigiert
  waehrung     TEXT NOT NULL,
  status       TEXT NOT NULL CHECK (status IN ('ok','vorlaeufig','korrigiert','ausreisser','verdacht','gesperrt')),
  symbol       TEXT,
  abgerufen    TEXT,
  grund        TEXT,
  PRIMARY KEY (papier_id, datum, quelle)
) STRICT, WITHOUT ROWID;
INSERT INTO "kurs" VALUES(1,'2025-03-14','hand',26.0,NULL,'EUR','ok',NULL,NULL,NULL);
INSERT INTO "kurs" VALUES(1,'2025-12-19','hand',28.0,NULL,'EUR','ok',NULL,NULL,NULL);
INSERT INTO "kurs" VALUES(1,'2026-12-18','hand',32.0,NULL,'EUR','ok',NULL,NULL,NULL);
INSERT INTO "kurs" VALUES(2,'2025-03-14','hand',27.0,NULL,'EUR','ok',NULL,NULL,NULL);
INSERT INTO "kurs" VALUES(2,'2025-12-19','hand',29.0,NULL,'EUR','ok',NULL,NULL,NULL);
INSERT INTO "kurs" VALUES(2,'2026-12-18','hand',33.0,NULL,'EUR','ok',NULL,NULL,NULL);
INSERT INTO "kurs" VALUES(3,'2025-03-14','hand',28.0,NULL,'EUR','ok',NULL,NULL,NULL);
INSERT INTO "kurs" VALUES(3,'2025-12-19','hand',30.0,NULL,'EUR','ok',NULL,NULL,NULL);
INSERT INTO "kurs" VALUES(3,'2026-12-18','hand',34.0,NULL,'EUR','ok',NULL,NULL,NULL);
CREATE TABLE lauf (
  id           INTEGER PRIMARY KEY,
  aufgabe      TEXT NOT NULL,
  start        TEXT NOT NULL, ende TEXT,
  ergebnis     TEXT CHECK (ergebnis IN ('ok','warnung','fehler')),
  meldung      TEXT
) STRICT;
CREATE TABLE papier (
  id           INTEGER PRIMARY KEY,
  isin         TEXT NOT NULL UNIQUE CHECK (length(isin) BETWEEN 3 AND 20), -- heutige Kennung; Vergleichsindizes mit eigener Kennung
  wkn          TEXT,
  bankname     TEXT,
  name         TEXT NOT NULL,
  land         TEXT, art TEXT, anlageklasse TEXT, branche TEXT,
  basiswert    TEXT,                                -- Hebelprodukte/Zertifikate
  waehrung     TEXT NOT NULL DEFAULT 'EUR' CHECK (length(waehrung) = 3 OR waehrung = 'GBp'),
  kursquelle   TEXT NOT NULL DEFAULT 'yahoo' CHECK (kursquelle IN ('yahoo','bank','hand')),
  symbol       TEXT,                                -- Yahoo-Symbol bei kursquelle = yahoo
  boerse       TEXT,
  ist_index    INTEGER NOT NULL DEFAULT 0 CHECK (ist_index IN (0,1)),
  notiz        TEXT,
  CHECK (kursquelle <> 'yahoo' OR symbol IS NOT NULL OR ist_index = 1)
) STRICT;
INSERT INTO "papier" VALUES(1,'ZZ00TEST0001',NULL,NULL,'Muster Nord AG',NULL,NULL,NULL,NULL,NULL,'EUR','hand',NULL,NULL,0,NULL);
INSERT INTO "papier" VALUES(2,'ZZ00TEST0002',NULL,NULL,'Muster B AG',NULL,NULL,NULL,NULL,NULL,'EUR','hand',NULL,NULL,0,NULL);
INSERT INTO "papier" VALUES(3,'ZZ00TEST0003',NULL,NULL,'Muster C AG',NULL,NULL,NULL,NULL,NULL,'EUR','hand',NULL,NULL,0,NULL);
INSERT INTO "papier" VALUES(4,'IDX-IE00B4L5Y983',NULL,NULL,'MSCI World',NULL,'Index','Index',NULL,NULL,'EUR','yahoo','EUNL.DE',NULL,1,'Vergleichsindex über iShares Core MSCI World UCITS ETF USD (Acc) (IE00B4L5Y983)');
INSERT INTO "papier" VALUES(5,'IDX-DE0005933931',NULL,NULL,'DAX',NULL,'Index','Index',NULL,NULL,'EUR','yahoo','EXS1.DE',NULL,1,'Vergleichsindex über iShares Core DAX UCITS ETF (DE) EUR (Acc) (DE0005933931)');
INSERT INTO "papier" VALUES(6,'IDX-IE00B5BMR087',NULL,NULL,'S&P 500',NULL,'Index','Index',NULL,NULL,'EUR','yahoo','SXR8.DE',NULL,1,'Vergleichsindex über iShares Core S&P 500 UCITS ETF USD (Acc) (IE00B5BMR087)');
INSERT INTO "papier" VALUES(7,'IDX-IE00B53L3W79',NULL,NULL,'Euro Stoxx 50',NULL,'Index','Index',NULL,NULL,'EUR','yahoo','SXRT.DE',NULL,1,'Vergleichsindex über iShares Core EURO STOXX 50 UCITS ETF EUR (Acc) (IE00B53L3W79)');
INSERT INTO "papier" VALUES(8,'IDX-IE00B4K48X80',NULL,NULL,'MSCI Europe',NULL,'Index','Index',NULL,NULL,'EUR','yahoo','EUNK.DE',NULL,1,'Vergleichsindex über iShares Core MSCI Europe UCITS ETF EUR (Acc) (IE00B4K48X80)');
CREATE TABLE papier_kennung (                       -- fruehere ISIN, WKN, Symbol, Anrecht -> Stammpapier
  kennung      TEXT NOT NULL,
  typ          TEXT NOT NULL CHECK (typ IN ('isin','wkn','symbol','anrecht','name')),
  papier_id    INTEGER NOT NULL REFERENCES papier(id),
  gueltig_bis  TEXT CHECK (gueltig_bis IS NULL OR gueltig_bis GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
  notiz        TEXT,
  PRIMARY KEY (typ, kennung)
) STRICT, WITHOUT ROWID;
CREATE TABLE pruefpunkt (
  id           INTEGER PRIMARY KEY,
  art          TEXT NOT NULL CHECK (art IN ('unbekanntes_layout','rechenprobe','unbekanntes_papier','doppelt_verdacht',
                 'bestand_abweichung','eingang_ohne_beleg','beleg_fehlt','kurs_unplausibel','einstand_offen','kapitalmassnahme')),
  unterart     TEXT,                                -- z. B. storno_ohne_original, geloest, ueberverkauf
  schluessel   TEXT NOT NULL UNIQUE,                -- macht das Anlegen idempotent, z. B. 'einstand_offen:buchung:812'
  dokument_id  INTEGER REFERENCES dokument(id),
  buchung_id   INTEGER REFERENCES buchung(id),
  papier_id    INTEGER REFERENCES papier(id),
  text         TEXT NOT NULL,
  daten        TEXT CHECK (daten IS NULL OR json_valid(daten)),
  status       TEXT NOT NULL DEFAULT 'offen' CHECK (status IN ('offen','erledigt','verworfen')),
  loesung      TEXT,
  erstellt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  erledigt     TEXT
) STRICT;
INSERT INTO "pruefpunkt" VALUES(1,'rechenprobe',NULL,'rechenprobe:muster',5,NULL,NULL,'Die Summe auf dem Beleg passt nicht zu den Posten.',NULL,'offen',NULL,'2026-12-23T08:56:37',NULL);
INSERT INTO "pruefpunkt" VALUES(2,'doppelt_verdacht','fassung','doppelt:muster',6,NULL,NULL,'Ist das derselbe Beleg?',NULL,'offen',NULL,'2026-12-23T08:56:37',NULL);
CREATE TABLE stapel (                               -- Import einer Datei (CSV, Gesamtexport); als Ganzes ruecknehmbar
  id           INTEGER PRIMARY KEY,
  format       TEXT NOT NULL CHECK (format IN ('pp-depot','pp-konto','wealthfolio','gesamt','lotwise')),
  sha256       TEXT NOT NULL CHECK (length(sha256) = 64),
  erstellt     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  zurueckgenommen TEXT
) STRICT;
CREATE INDEX dokument_fassung ON dokument(fassung_von) WHERE fassung_von IS NOT NULL;
CREATE TRIGGER dokument_sha_unveraenderlich BEFORE UPDATE OF sha256 ON dokument WHEN NEW.sha256 IS NOT OLD.sha256
BEGIN SELECT RAISE(ABORT, 'sha256 ist unveraenderlich'); END;
CREATE TRIGGER dokument_fassung_flach_i BEFORE INSERT ON dokument WHEN NEW.fassung_von IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'fassung_von muss auf das erste Dokument zeigen')
  WHERE (SELECT fassung_von FROM dokument WHERE id = NEW.fassung_von) IS NOT NULL; END;
CREATE TRIGGER dokument_fassung_flach_u BEFORE UPDATE OF fassung_von ON dokument WHEN NEW.fassung_von IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'fassung_von muss auf das erste Dokument zeigen')
  WHERE (SELECT fassung_von FROM dokument WHERE id = NEW.fassung_von) IS NOT NULL; END;
CREATE INDEX extrakt_dokument ON extrakt(dokument_id);
CREATE TRIGGER extrakt_unveraenderlich BEFORE UPDATE ON extrakt
BEGIN SELECT RAISE(ABORT, 'extrakt ist unveraenderlich'); END;
CREATE UNIQUE INDEX stapel_datei_einmal ON stapel(sha256) WHERE zurueckgenommen IS NULL;
CREATE INDEX buchung_papier ON buchung(papier_id, datum);
CREATE INDEX buchung_gegen ON buchung(gegen_papier_id) WHERE gegen_papier_id IS NOT NULL;
CREATE INDEX buchung_hand ON buchung(depot_id, papier_id, datum) WHERE quelle IN ('hand','datei') AND aktiv = 1;
CREATE INDEX buchung_stapel ON buchung(stapel_id) WHERE stapel_id IS NOT NULL;
CREATE TRIGGER buchung_nicht_loeschen BEFORE DELETE ON buchung
BEGIN SELECT RAISE(ABORT, 'buchung wird nicht geloescht'); END;
CREATE TRIGGER buchung_storno_passt_i BEFORE INSERT ON buchung WHEN NEW.storno_von IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'storno nur auf gleiches Depot, Papier und Art')
  WHERE NOT EXISTS (SELECT 1 FROM buchung o WHERE o.id = NEW.storno_von AND o.depot_id = NEW.depot_id
                    AND o.papier_id IS NEW.papier_id AND o.art = NEW.art); END;
CREATE TRIGGER buchung_storno_passt_u BEFORE UPDATE OF storno_von, papier_id, art, depot_id ON buchung
BEGIN SELECT RAISE(ABORT, 'storno nur auf gleiches Depot, Papier und Art')
  WHERE (NEW.storno_von IS NOT NULL AND NOT EXISTS (SELECT 1 FROM buchung o WHERE o.id = NEW.storno_von
           AND o.depot_id = NEW.depot_id AND o.papier_id IS NEW.papier_id AND o.art = NEW.art))
     OR EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = NEW.id
           AND (s.depot_id <> NEW.depot_id OR s.papier_id IS NOT NEW.papier_id OR s.art <> NEW.art)); END;
CREATE TRIGGER buchung_gehoert_zu_bezug_i BEFORE INSERT ON buchung WHEN NEW.gehoert_zu IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'gehoert_zu nur auf einen Bezug')
  WHERE NOT EXISTS (SELECT 1 FROM buchung o WHERE o.id = NEW.gehoert_zu AND o.art = 'bezug'); END;
CREATE TRIGGER buchung_gehoert_zu_bezug_u BEFORE UPDATE OF gehoert_zu, art ON buchung
BEGIN SELECT RAISE(ABORT, 'gehoert_zu nur auf einen Bezug')
  WHERE (NEW.gehoert_zu IS NOT NULL AND NOT EXISTS (SELECT 1 FROM buchung o WHERE o.id = NEW.gehoert_zu AND o.art = 'bezug'))
     OR (NEW.art <> 'bezug' AND EXISTS (SELECT 1 FROM buchung s WHERE s.gehoert_zu = NEW.id)); END;
CREATE UNIQUE INDEX beleg_bezug_eindeutig ON beleg_bezug(buchung_id, dokument_id, ifnull(position, 1));
CREATE UNIQUE INDEX beleg_bezug_einmal_gebucht ON beleg_bezug(dokument_id, ifnull(position, 1)) WHERE rolle IN ('haupt','teil');
CREATE INDEX beleg_bezug_dokument ON beleg_bezug(dokument_id);
CREATE INDEX beleg_bezug_buchung ON beleg_bezug(buchung_id);
CREATE TRIGGER beleg_bezug_keine_fassung_i BEFORE INSERT ON beleg_bezug
BEGIN SELECT RAISE(ABORT, 'Bezug nur auf das erste Dokument, nie auf eine Fassung')
  WHERE (SELECT fassung_von FROM dokument WHERE id = NEW.dokument_id) IS NOT NULL; END;
CREATE TRIGGER beleg_bezug_keine_fassung_u BEFORE UPDATE OF dokument_id ON beleg_bezug
BEGIN SELECT RAISE(ABORT, 'Bezug nur auf das erste Dokument, nie auf eine Fassung')
  WHERE (SELECT fassung_von FROM dokument WHERE id = NEW.dokument_id) IS NOT NULL; END;
CREATE TRIGGER dokument_mit_bezug_keine_fassung BEFORE UPDATE OF fassung_von ON dokument WHEN NEW.fassung_von IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'Dokument mit Buchungsbezug kann keine Fassung werden')
  WHERE EXISTS (SELECT 1 FROM beleg_bezug WHERE dokument_id = NEW.id); END;
CREATE TRIGGER dokument_loeschen_nur_ohne_bezug BEFORE DELETE ON dokument
BEGIN SELECT RAISE(ABORT, 'Dokument mit Buchungsbezug wird nicht geloescht')
  WHERE EXISTS (SELECT 1 FROM beleg_bezug WHERE dokument_id = OLD.id); END;
CREATE TRIGGER extrakt_loeschen_nur_ohne_bezug BEFORE DELETE ON extrakt
BEGIN SELECT RAISE(ABORT, 'extrakt ist unveraenderlich')
  WHERE EXISTS (SELECT 1 FROM beleg_bezug WHERE dokument_id = OLD.dokument_id); END;
CREATE INDEX beleg_schluessel_dokument ON beleg_schluessel(dokument_id);
CREATE INDEX korrektur_buchung ON korrektur(buchung_id, feld) WHERE buchung_id IS NOT NULL;
CREATE INDEX korrektur_papier ON korrektur(papier_id) WHERE papier_id IS NOT NULL;
CREATE TRIGGER korrektur_unveraenderlich BEFORE UPDATE ON korrektur
BEGIN SELECT RAISE(ABORT, 'korrektur ist unveraenderlich'); END;
CREATE TRIGGER korrektur_nicht_loeschen BEFORE DELETE ON korrektur
BEGIN SELECT RAISE(ABORT, 'korrektur wird nicht geloescht'); END;
CREATE INDEX bestand_bank_tag ON bestand_bank(depot_id, stichtag, papier_id);
CREATE INDEX pruefpunkt_offen ON pruefpunkt(status, art);
CREATE INDEX lauf_aufgabe ON lauf(aufgabe, start);
CREATE TRIGGER einstellung_verbrauchsfolge_i BEFORE INSERT ON einstellung
  WHEN NEW.schluessel = 'verbrauchsfolge' AND json_extract(NEW.wert, '$') NOT IN ('fifo','lifo','anteilig')
BEGIN SELECT RAISE(ABORT, 'verbrauchsfolge: fifo, lifo oder anteilig'); END;
CREATE TRIGGER einstellung_verbrauchsfolge BEFORE UPDATE ON einstellung
  WHEN NEW.schluessel = 'verbrauchsfolge' AND json_extract(NEW.wert, '$') NOT IN ('fifo','lifo','anteilig')
BEGIN SELECT RAISE(ABORT, 'verbrauchsfolge: fifo, lifo oder anteilig'); END;
CREATE INDEX kontoauszug_konto ON kontoauszug(konto, von);
CREATE INDEX kontobewegung_liste ON kontobewegung(konto, buchungstag, id, betrag_kw, waehrung);
CREATE INDEX kontobewegung_art ON kontobewegung(art, buchungstag);
CREATE INDEX kontobewegung_fundstelle_bewegung ON kontobewegung_fundstelle(bewegung_id);
CREATE INDEX kontobewegung_verlauf_bewegung ON kontobewegung_verlauf(bewegung_id);
CREATE INDEX beleg_bezug_position ON beleg_bezug(dokument_id, position);
CREATE VIEW kontobewegung_buchung(bewegung_id, buchung_id, rolle) AS
  SELECT f.bewegung_id, z.buchung_id, z.rolle
  FROM kontobewegung_fundstelle f JOIN beleg_bezug z ON z.dokument_id = f.dokument_id AND z.position = f.position;
CREATE INDEX ki_ziel_vorgang ON ki_ziel(vorgang_id);
CREATE TRIGGER ki_ziel_buchung AFTER DELETE ON buchung BEGIN DELETE FROM ki_ziel WHERE art = 'buchung' AND ziel_id = OLD.id; END;
CREATE TRIGGER ki_ziel_frage AFTER DELETE ON pruefpunkt BEGIN DELETE FROM ki_ziel WHERE art = 'frage' AND ziel_id = OLD.id; END;
CREATE TRIGGER ki_ziel_papier AFTER DELETE ON papier BEGIN DELETE FROM ki_ziel WHERE art = 'papier' AND ziel_id = OLD.id; END;
CREATE TRIGGER ki_ziel_dokument AFTER DELETE ON dokument BEGIN DELETE FROM ki_ziel WHERE art = 'dokument' AND ziel_id = OLD.id; END;
CREATE TRIGGER ki_ziel_stapel AFTER DELETE ON stapel BEGIN DELETE FROM ki_ziel WHERE art = 'stapel' AND ziel_id = OLD.id; END;
COMMIT;
PRAGMA user_version = 3;

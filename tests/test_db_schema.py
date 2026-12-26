"""Schema lotwise/schema.sql: gültige Buchungen aller Arten, ungültige abgelehnt, Trigger (Fassungen, Unveränderlichkeit, Löschsperren)."""
import pathlib
import sqlite3

import pytest

from lotwise import db

COLS = ("id,art,papier_id,datum,stueck_e6,brutto_ct,gebuehren_ct,steuern_ct,netto_ct,einstand_quelle,herkunft,"
        "verh_z,verh_n,gegen_papier_id,gehoert_zu,storno_von,unterart,ex_tag")

GUELTIG = [
    (1, 'kauf', 1, '2020-03-02', 10_000000, 99000, 1000, 0, 100000, 'abrechnung', 'kauf', None, None, None, None, None, None, None),
    (2, 'kauf', 1, '2020-06-01', 5_000000, 59000, 1000, 0, 60000, 'abrechnung', 'kauf', None, None, None, None, None, None, None),
    (3, 'verkauf', 1, '2021-01-04', 12_000000, 144000, 1200, 2800, 140000, None, None, None, None, None, None, None, None, None),
    (4, 'split', 1, '2022-07-01', None, None, 0, 0, None, None, None, 3, 1, None, None, None, None, None),
    (5, 'dividende', 1, '2021-05-20', None, 1500, 0, 395, 1105, None, None, None, None, None, None, None, None, '2021-05-17'),
    (6, 'abspaltung', 2, '2020-10-07', 3_000000, None, 0, 300, None, 'marktwert', 'abspaltung', None, None, 1, None, None, None, None),
    (7, 'einlieferung', 1, '2017-03-15', 2_250000, None, 0, 0, None, 'marktwert', 'einlieferung', None, None, None, None, None, None, None),
    (8, 'bezug', 1, '2023-05-17', 6_000000, None, 0, 0, 21000, 'konto', 'bezug', None, None, None, None, None, None, None),
    (9, 'bezugsrecht', 1, '2023-05-04', 4_000000, -88, 0, 0, -88, None, None, None, None, None, 8, None, 'kauf', None),
    (10, 'knockout', 1, '2024-09-18', 1_000000, 30, 0, 0, 30, None, None, None, None, None, None, None, None, None),
    (11, 'gebuehr', None, '2024-12-31', None, -4500, 0, 0, -4500, None, None, None, None, None, None, None, 'depotentgelt', None),
    (12, 'dividende', 1, '2021-05-20', None, -1500, 0, -395, -1105, None, None, None, None, None, None, 5, None, '2021-05-17'),
    (13, 'wahldividende', 1, '2019-08-14', 7_000000, None, 0, 0, 11235, 'rechnerisch', 'wahldividende', None, None, 1, None, None, None, '2019-07-23'),
    (14, 'kennungswechsel', 1, '2023-01-02', None, None, 0, 0, None, None, None, 1, 1, 3, None, None, None, None),
    (15, 'vorabpauschale', 1, '2024-01-02', None, 0, 0, 0, -512, None, None, None, None, None, None, None, None, None),
    (16, 'thesaurierung', 1, '2024-01-02', None, 0, 0, 0, -100, None, None, None, None, None, None, None, None, None),
    (17, 'rueckzahlung', 1, '2025-01-02', 1_000000, 100, 0, 0, 100, None, None, None, None, None, None, None, None, None),
    (18, 'auslieferung', 1, '2025-01-07', 1_000000, None, 0, 0, None, None, None, None, None, None, None, None, None, None),
]

UNGUELTIG = {
    'Kauf ohne Stueck': (50, 'kauf', 1, '2020-01-01', None, 100, 0, 0, 100, 'abrechnung', 'kauf', None, None, None, None, None, None, None),
    'Kauf ohne Einstand, Quelle abrechnung': (51, 'kauf', 1, '2020-01-01', 1, 100, 0, 0, None, 'abrechnung', 'kauf', None, None, None, None, None, None, None),
    'Kauf mit negativem Einstand': (66, 'kauf', 1, '2020-01-01', 1, 100, 0, 0, -5, 'abrechnung', 'kauf', None, None, None, None, None, None, None),
    'Zugang ohne Herkunft': (52, 'einlieferung', 1, '2020-01-01', 1, None, 0, 0, None, 'marktwert', None, None, None, None, None, None, None, None),
    'Verkauf mit Herkunft': (53, 'verkauf', 1, '2020-01-01', 1, 1, 0, 0, 1, None, 'kauf', None, None, None, None, None, None, None),
    'Split ohne Verhaeltnis': (54, 'split', 1, '2020-01-01', None, None, 0, 0, None, None, None, None, None, None, None, None, None, None),
    'Abspaltung ohne Mutter': (55, 'abspaltung', 2, '2020-01-01', 1, None, 0, 0, None, 'marktwert', 'abspaltung', None, None, None, None, None, None, None),
    'Dividende ohne Papier': (56, 'dividende', None, '2020-01-01', None, 1, 0, 0, 1, None, None, None, None, None, None, None, None, None),
    'Gebuehr ohne Papier und Kategorie': (57, 'gebuehr', None, '2020-01-01', None, -1, 0, 0, -1, None, None, None, None, None, None, None, None, None),
    'zweiter Storno derselben Buchung': (58, 'dividende', 1, '2021-05-20', None, -1500, 0, -395, -1105, None, None, None, None, None, None, 5, None, None),
    'Datum falsch': (59, 'kauf', 1, '20.03.2020', 1, 1, 0, 0, 1, 'abrechnung', 'kauf', None, None, None, None, None, None, None),
    'gehoert_zu bei Kauf': (60, 'kauf', 1, '2020-01-01', 1, 1, 0, 0, 1, 'abrechnung', 'kauf', None, None, None, 8, None, None, None),
    'Verhaeltnis bei Kauf': (61, 'kauf', 1, '2020-01-01', 1, 1, 0, 0, 1, 'abrechnung', 'kauf', 2, 1, None, None, None, None, None),
    'unbekannte Art': (62, 'tausch', 1, '2020-01-01', 1, 1, 0, 0, 1, None, None, None, None, None, None, None, None, None),
    'Stueck negativ': (63, 'verkauf', 1, '2020-01-01', -1, 1, 0, 0, 1, None, None, None, None, None, None, None, None, None),
    'Papier fehlt (FK)': (64, 'kauf', 99, '2020-01-01', 1, 1, 0, 0, 1, 'abrechnung', 'kauf', None, None, None, None, None, None, None),
    'Verkauf ohne Brutto': (65, 'verkauf', 1, '2020-01-01', 1, None, 0, 0, 1, None, None, None, None, None, None, None, None, None),
    # Storno nur auf gleiches Papier und passende Art, gehoert_zu nur auf einen Bezug
    'Storno auf Kauf eines anderen Papiers': (70, 'kauf', 2, '2020-03-02', 10_000000, 99000, 1000, 0, 100000, 'abrechnung', 'kauf', None, None, None, None, 1, None, None),
    'Storno mit anderer Art': (71, 'verkauf', 1, '2020-03-02', 10_000000, 99000, 0, 0, 100000, None, None, None, None, None, None, 1, None, None),
    'gehoert_zu auf einen Kauf statt Bezug': (72, 'bezugsrecht', 1, '2023-05-04', None, -88, 0, 0, -88, None, None, None, None, None, 1, None, 'kauf', None),
    'Kennungswechsel auf sich selbst': (73, 'kennungswechsel', 1, '2023-01-02', None, None, 0, 0, None, None, None, 1, 1, 1, None, None, None, None),
    'Wahldividende mit fremdem gegen_papier': (74, 'wahldividende', 1, '2019-08-14', 1_000000, None, 0, 0, 100, 'marktwert', 'wahldividende', None, None, 2, None, None, None, None),
}


@pytest.fixture
def con(tmp_path):
    con = db.oeffnen(tmp_path / "t.sqlite")
    x = con.execute
    x("INSERT INTO depot VALUES ('eigen','Eigenes Depot','[\"00\",\"01\"]')")
    for i, isin in enumerate(['ZZ00TEST0001', 'ZZ00TEST0002', 'ZZ00TEST0003'], 1):
        x("INSERT INTO papier(id,isin,name,kursquelle) VALUES (?,?,?,'bank')", (i, isin, f'Papier {i}'))
    x("INSERT INTO dokument(id,sha256,dateiname,pfad,quelle) VALUES (1,?,'a.pdf','a','upload')", ('a' * 64,))
    x("INSERT INTO extrakt(id,dokument_id,parser,parser_version,daten) VALUES (1,1,'p','1','{}')")
    return con


def ins(con, r, quelle='import'):
    con.execute(f"INSERT INTO buchung(depot_id,quelle,{COLS}) VALUES ('eigen',?,{','.join('?' * len(r))})", (quelle, *r))


def test_alle_arten_gueltig(con):
    for r in GUELTIG:
        ins(con, r)
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == len(GUELTIG)


@pytest.mark.parametrize("name", UNGUELTIG)
def test_ungueltig_abgelehnt(con, name):
    for r in GUELTIG:
        ins(con, r)
    with pytest.raises(sqlite3.IntegrityError):
        ins(con, UNGUELTIG[name])


def test_neue_felder(con):
    ins(con, GUELTIG[0])
    r = con.execute("SELECT einheit, beleg_erwartet FROM buchung WHERE id=1").fetchone()
    assert tuple(r) == ('stueck', 1)
    con.execute("UPDATE buchung SET betrag_fw_brutto=108900, betrag_fw_netto=110000, waehrung_fw='USD', fx_quelle='beleg', einheit='prozent' WHERE id=1")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE buchung SET fx_quelle='raten' WHERE id=1")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE buchung SET waehrung_fw=NULL WHERE id=1")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE buchung SET einheit='kilo' WHERE id=1")


def test_einstellung_verbrauchsfolge_fifo(con):
    assert db.einstellung(con, 'verbrauchsfolge') == 'fifo'


def test_fassung_nicht_als_beleg(con):
    ins(con, GUELTIG[0]); ins(con, GUELTIG[1])
    con.execute("INSERT INTO dokument(id,sha256,dateiname,pfad,quelle,fassung_von) VALUES (2,?,'b','b','upload',1)", ('b' * 64,))
    con.execute("INSERT INTO beleg_bezug(buchung_id,dokument_id,rolle) VALUES (1,1,'haupt')")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO beleg_bezug(buchung_id,dokument_id,rolle) VALUES (2,2,'haupt')")
    con.execute("INSERT INTO dokument(id,sha256,dateiname,pfad,quelle) VALUES (3,?,'c','c','upload')", ('c' * 64,))
    con.execute("INSERT INTO beleg_bezug(buchung_id,dokument_id,rolle) VALUES (2,3,'haupt')")
    with pytest.raises(sqlite3.IntegrityError):  # Dokument mit Bezug kann keine Fassung werden
        con.execute("UPDATE dokument SET fassung_von=1 WHERE id=3")


def test_unveraenderlich_und_nicht_loeschbar(con):
    ins(con, GUELTIG[0])
    con.execute("INSERT INTO beleg_bezug(buchung_id,dokument_id,rolle) VALUES (1,1,'haupt')")
    for sql in ("DELETE FROM extrakt WHERE id=1", "UPDATE dokument SET sha256='" + 'c' * 64 + "' WHERE id=1",
                "DELETE FROM buchung WHERE id=1", "DELETE FROM dokument WHERE id=1", "UPDATE extrakt SET daten='[]'"):
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(sql)


def test_dokument_ohne_bezug_loeschbar(con):
    con.execute("DELETE FROM extrakt WHERE id=1")
    con.execute("DELETE FROM dokument WHERE id=1")
    assert con.execute("SELECT count(*) FROM dokument").fetchone()[0] == 0


def test_storno_per_update_auf_fremdes_papier(con):
    ins(con, GUELTIG[0]); ins(con, GUELTIG[1])
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE buchung SET storno_von=1, papier_id=2 WHERE id=2")
    con.execute("UPDATE buchung SET storno_von=1 WHERE id=2")
    with pytest.raises(sqlite3.IntegrityError):  # Original nachträglich auf anderes Papier
        con.execute("UPDATE buchung SET papier_id=2 WHERE id=1")


def test_korrektur_unveraenderlich_und_ruecknahme_einmal(con):
    ins(con, GUELTIG[6])
    x = con.execute
    x("INSERT INTO korrektur(id,buchung_id,feld,wert_alt,wert_neu,grund) VALUES (1,7,'netto_ct','null','52000','Kaufbeleg gefunden')")
    x("INSERT INTO korrektur(id,buchung_id,feld,wert_alt,wert_neu,grund,nimmt_zurueck) VALUES (2,7,'netto_ct','52000','null','Tippfehler',1)")
    for sql in ("INSERT INTO korrektur(buchung_id,feld,grund) VALUES (7,'notiz','  ')",
                "INSERT INTO korrektur(buchung_id,feld,grund,nimmt_zurueck) VALUES (7,'netto_ct','x',1)",
                "INSERT INTO korrektur(buchung_id,papier_id,feld,grund) VALUES (7,1,'notiz','x')",
                "INSERT INTO korrektur(buchung_id,feld,grund) VALUES (7,'id','x')",
                "UPDATE korrektur SET grund='y' WHERE id=1", "DELETE FROM korrektur WHERE id=1"):
        with pytest.raises(sqlite3.IntegrityError):
            x(sql)


def test_doppelte_schluessel_und_bezuege(con):
    ins(con, GUELTIG[0]); ins(con, GUELTIG[1])
    x = con.execute
    with pytest.raises(sqlite3.IntegrityError):
        x("INSERT INTO dokument(sha256,dateiname,pfad,quelle) VALUES (?,'b','b','upload')", ('a' * 64,))
    x("INSERT INTO beleg_schluessel VALUES ('abr:4711',1,1)")
    with pytest.raises(sqlite3.IntegrityError):
        x("INSERT INTO beleg_schluessel VALUES ('abr:4711',1,2)")
    x("INSERT INTO beleg_bezug(buchung_id,dokument_id,rolle) VALUES (1,1,'haupt')")
    with pytest.raises(sqlite3.IntegrityError):  # derselbe Beleg zweimal gebucht
        x("INSERT INTO beleg_bezug(buchung_id,dokument_id,rolle) VALUES (2,1,'haupt')")
    x("INSERT INTO beleg_bezug(buchung_id,dokument_id,rolle) VALUES (2,1,'bestaetigung')")


def test_bestand_bank_zwei_zeilen_ein_papier(con):
    x = con.execute
    x("INSERT INTO bestand_bank(depot_id,stichtag,papier_id,zeile,kennung_roh,stueck_e6,dokument_id) VALUES ('eigen','2026-09-30',1,4,'ZZ00TEST0001',7000000,1),('eigen','2026-09-30',1,9,'ZZ00TEST0001',3000000,1)")
    with pytest.raises(sqlite3.IntegrityError):
        x("INSERT INTO bestand_bank(depot_id,stichtag,papier_id,zeile,kennung_roh,stueck_e6,dokument_id) VALUES ('eigen','2026-09-30',1,4,'x',1,1)")


def test_kurs_quellen_und_status(con):
    x = con.execute
    x("INSERT INTO kurs(papier_id,datum,quelle,kurs,roh,waehrung,status,symbol,abgerufen) VALUES (1,'2026-12-15','yahoo',10.5,1050,'EUR','korrigiert','ZZ.DE','2026-12-15T23:15:02')")
    x("INSERT INTO kurs(papier_id,datum,quelle,kurs,waehrung,status) VALUES (1,'2026-12-15','beleg',10.4,'EUR','ok')")
    for sql in ("INSERT INTO kurs(papier_id,datum,quelle,kurs,waehrung,status) VALUES (1,'2026-12-14','yahoo',1,'EUR','endlos')",
                "INSERT INTO kurs(papier_id,datum,quelle,kurs,waehrung,status) VALUES (1,'2026-12-14','eodhd',1,'EUR','ok')",
                "INSERT INTO kurs(papier_id,datum,quelle,kurs,waehrung,status) VALUES (1,'2026-12-14','hand',0,'EUR','ok')"):
        with pytest.raises(sqlite3.IntegrityError):
            x(sql)


def test_datum_vor_spanne_nur_nach_leeren(con):
    x = con.execute
    x("INSERT INTO buchung(id,depot_id,papier_id,art,datum,datum_von,datum_bis,stueck_e6,netto_ct,einstand_quelle,herkunft,quelle) VALUES (1,'eigen',1,'einlieferung','2017-03-15','2017-01-02','2017-04-28',1000000,100,'marktwert','einlieferung','altbestand')")
    with pytest.raises(sqlite3.IntegrityError):
        x("UPDATE buchung SET datum='2016-09-06' WHERE id=1")
    x("UPDATE buchung SET datum='2016-09-06', datum_von=NULL, datum_bis=NULL WHERE id=1")


def test_datei_nur_mit_stapel_und_datei_einmal(con):
    x = con.execute
    with pytest.raises(sqlite3.IntegrityError):
        ins(con, GUELTIG[0], quelle='datei')
    x("INSERT INTO stapel(id, format, sha256) VALUES (1, 'pp-depot', ?)", ('d' * 64,))
    with pytest.raises(sqlite3.IntegrityError):
        x("INSERT INTO stapel(format, sha256) VALUES ('pp-depot', ?)", ('d' * 64,))
    x("UPDATE stapel SET zurueckgenommen = '2026-12-16T10:00:00' WHERE id = 1")
    x("INSERT INTO stapel(format, sha256) VALUES ('pp-depot', ?)", ('d' * 64,))


# --- Schemastufe 2: Kontobewegungen ---

NEU_2 = ("bankkonto", "kontoauszug", "kontoregel", "kontobewegung", "kontobewegung_fundstelle", "kontobewegung_verlauf", "kontobewegung_buchung")


def _als_version(pfad, nr):
    """Datenbank im echten Stand einer früheren Stufe: ihr letztes schema.sql als feste Datei; sie ändert sich nie mehr."""
    c = sqlite3.connect(pfad, isolation_level=None)
    c.executescript(pathlib.Path(__file__).with_name(f"schema_stufe_{nr}.sql").read_text(encoding="utf-8"))
    assert c.execute("PRAGMA user_version").fetchone()[0] == nr
    return c


def _als_version_1(pfad):
    c = _als_version(pfad, 1)
    assert not set(NEU_2) & {n for (n,) in c.execute("SELECT name FROM sqlite_master")}
    c.execute("INSERT INTO depot VALUES ('eigen','Eigenes Depot','[]')")
    c.execute("INSERT INTO dokument(id,sha256,dateiname,pfad,quelle,belegart) VALUES (1,?,'a.pdf','a','upload','kontoauszug')", ('a' * 64,))
    c.execute("INSERT INTO extrakt(id,dokument_id,parser,parser_version,daten) VALUES (1,1,'p','1','{}')")
    c.close()


def _schema(c):
    return sorted(tuple(r) for r in c.execute("SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))


def test_stufe_2_neu_und_migriert_gleich(tmp_path):
    neu = db.oeffnen(tmp_path / "neu.sqlite")
    assert neu.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert set(NEU_2) <= {r[0] for r in neu.execute("SELECT name FROM sqlite_master")}
    (tmp_path / "alt").mkdir()
    _als_version_1(tmp_path / "alt" / "depot.sqlite")
    alt = db.oeffnen(tmp_path / "alt" / "depot.sqlite")
    assert alt.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert _schema(alt) == _schema(neu)
    assert not alt.execute("PRAGMA foreign_key_check").fetchall()
    assert alt.execute("SELECT count(*) FROM dokument").fetchone()[0] == 1          # Daten bleiben
    assert len(list((tmp_path / "alt" / "sicherung").glob("vor-migration-002-*.sqlite"))) == 1


def test_stufe_3_neu_und_migriert_gleich(tmp_path):
    neu = db.oeffnen(tmp_path / "neu.sqlite")
    (tmp_path / "alt").mkdir()
    c = _als_version(tmp_path / "alt" / "depot.sqlite", 2)
    c.execute("INSERT INTO depot VALUES ('eigen','Eigenes Depot','[]')")
    c.close()
    alt = db.oeffnen(tmp_path / "alt" / "depot.sqlite")
    assert _schema(alt) == _schema(neu) and {"ki_vorgang", "ki_ziel"} <= {r[1] for r in _schema(neu)}
    assert alt.execute("SELECT count(*) FROM depot").fetchone()[0] == 1
    assert len(list((tmp_path / "alt" / "sicherung").glob("vor-migration-003-*.sqlite"))) == 1


def test_stufe_4_neu_und_migriert_gleich(tmp_path):
    neu = db.oeffnen(tmp_path / "neu.sqlite")
    (tmp_path / "alt").mkdir()
    c = _als_version(tmp_path / "alt" / "depot.sqlite", 3)
    c.execute("INSERT INTO ki_vorgang(id, zugang, name, werkzeug, datenstand, umfang) VALUES (1, 1, 'Test', 'buchung_anlegen', 2, '{}')")
    c.execute("INSERT INTO ki_ziel VALUES (1, 'buchung', 7, 1)")
    c.close()
    alt = db.oeffnen(tmp_path / "alt" / "depot.sqlite")
    assert _schema(alt) == _schema(neu) and {"kontobuchung", "kontobuchung_verlauf"} <= {r[1] for r in _schema(neu)}
    assert [tuple(r) for r in alt.execute("SELECT * FROM ki_ziel")] == [(1, "buchung", 7, 1)]
    alt.execute("INSERT INTO ki_ziel VALUES (1, 'kontobuchung', 1, 1)")
    assert len(list((tmp_path / "alt" / "sicherung").glob("vor-migration-004-*.sqlite"))) == 1


def test_stufe_2_regeln(con):
    x = con.execute
    x("INSERT INTO bankkonto(id, nummer, waehrung) VALUES (1, '999999903', 'EUR'), (2, '999999903', 'USD')")   # zwei Währungskonten
    x("INSERT INTO kontoauszug(dokument_id, konto, nummer, von, bis, saldo_alt_kw, saldo_neu_kw, sicher) "
      "VALUES (1, 1, '1', '2026-01-01', '2026-01-31', 0, 100, 1)")
    x("INSERT INTO kontobewegung(id, schluessel, konto, buchungstag, valuta, betrag_kw, waehrung, wertpapier, art, art_quelle) "
      "VALUES (1, 'bew:k|2026-01-02|2026-01-02|1.00#0', 1, '2026-01-02', '2026-01-02', 100, 'EUR', 0, 'einzahlung', 'vorschlag')")
    x("INSERT INTO kontobewegung_fundstelle(dokument_id, position, bewegung_id, extrakt_id) VALUES (1, 1, 1, 1)")
    for sql in ("INSERT INTO bankkonto(nummer, waehrung) VALUES ('12-34', 'EUR')",                    # nur Ziffern
                "INSERT INTO bankkonto(nummer, waehrung) VALUES ('999999903', 'USD')",                 # Nummer und Währung einmal
                "INSERT INTO bankkonto(nummer) VALUES ('999999904')",                                   # ohne Währung kein Bankkonto
                "UPDATE bankkonto SET umfang = 'halb'",
                "INSERT INTO kontobewegung(schluessel, konto, buchungstag, betrag_kw, waehrung, wertpapier, art, art_quelle) "
                "VALUES ('x', 1, '2026-01-02', 1, 'EUR', 0, 'haushalt', 'hand')",              # keine freien Arten
                "INSERT INTO kontobewegung(schluessel, konto, buchungstag, betrag_kw, waehrung, wertpapier, art, art_quelle) "
                "VALUES ('y', 1, '02.01.2026', 1, 'EUR', 0, 'sonstiges', 'bank')",
                "INSERT INTO kontobewegung(schluessel, konto, buchungstag, betrag_kw, waehrung, wertpapier, art, art_quelle) "
                "VALUES ('bew:k|2026-01-02|2026-01-02|1.00#0', 1, '2026-01-02', 1, 'EUR', 0, 'sonstiges', 'bank')",   # Schlüssel einmal
                "INSERT INTO kontobewegung_fundstelle(dokument_id, position, bewegung_id) VALUES (1, 1, 1)",
                "DELETE FROM dokument WHERE id = 1"):                                                 # nur mit den Fundstellen
        with pytest.raises(sqlite3.IntegrityError):
            x(sql)
    x("INSERT INTO buchung(id,depot_id,papier_id,art,datum,stueck_e6,brutto_ct,netto_ct,einstand_quelle,herkunft,quelle) "
      "VALUES (1,'eigen',1,'kauf','2026-01-02',1000000,100,100,'abrechnung','kauf','import')")
    x("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (1, 1, 1, 1, 'bestaetigung')")
    assert [tuple(r) for r in x("SELECT bewegung_id, buchung_id, rolle FROM kontobewegung_buchung")] == [(1, 1, "bestaetigung")]

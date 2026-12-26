"""db.py: Öffnen mit PRAGMAs, Migrationen mit Sicherung, schreibe mit datenstand und Nachbewertung."""
import sqlite3

import pytest

from lotwise import db


def test_oeffnen_setzt_pragmas_und_schema(tmp_path):
    con = db.oeffnen(tmp_path / "d.sqlite")
    assert con.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert con.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    assert con.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert db.datenstand(con) == 0
    con.close()
    con = db.oeffnen(tmp_path / "d.sqlite")  # zweites Öffnen legt nichts neu an
    assert db.datenstand(con) == 0


def _migrationen(ordner, *stufen):
    ordner.mkdir()
    for name, sql in stufen:
        (ordner / name).write_text(sql, encoding="utf-8")
    return ordner


def test_migration_mit_sicherung(tmp_path):
    pfad = tmp_path / "d.sqlite"
    db.oeffnen(pfad).close()
    m = _migrationen(tmp_path / "m", ("005_notiz.sql", "ALTER TABLE depot ADD COLUMN farbe TEXT;"))   # nach der letzten echten Stufe
    con = db.oeffnen(pfad, migrationen=m)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 5
    assert "farbe" in {r[1] for r in con.execute("PRAGMA table_info(depot)")}
    assert len(list((tmp_path / "sicherung").glob("vor-migration-005-*.sqlite"))) == 1


def test_fehlerhafte_migration_laesst_db_unveraendert(tmp_path):
    pfad = tmp_path / "d.sqlite"
    db.oeffnen(pfad).close()
    m = _migrationen(tmp_path / "m", ("005_gut.sql", "ALTER TABLE depot ADD COLUMN farbe TEXT;"),
                     ("006_kaputt.sql", "ALTER TABLE depot ADD COLUMN x TEXT; SELECT * FROM gibtsnicht;"))
    with pytest.raises(sqlite3.Error):
        db.oeffnen(pfad, migrationen=m)
    con = sqlite3.connect(pfad)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 5  # Stufe 5 blieb, Stufe 6 zurückgerollt
    assert "x" not in {r[1] for r in con.execute("PRAGMA table_info(depot)")}


@pytest.fixture
def con(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "NACHBEWERTUNG", [])
    c = db.oeffnen(tmp_path / "d.sqlite")
    c.execute("INSERT INTO depot(id,name) VALUES ('eigen','E')")
    return c


def test_schreibe_erhoeht_datenstand_und_gibt_ergebnis(con):
    assert db.schreibe(con, lambda c: c.execute("INSERT INTO depot(id,name) VALUES ('b','B')").lastrowid) > 0
    assert db.datenstand(con) == 1


def test_schreibe_rollt_bei_fehler_zurueck(con):
    def kaputt(c):
        c.execute("INSERT INTO depot(id,name) VALUES ('b','B')")
        raise ValueError("x")
    with pytest.raises(ValueError):
        db.schreibe(con, kaputt)
    assert db.datenstand(con) == 0
    assert con.execute("SELECT count(*) FROM depot").fetchone()[0] == 1


def test_nachbewertung_laeuft_nach_jedem_schreiben(con):
    gesehen = []
    db.NACHBEWERTUNG.append(lambda c: gesehen.append(c.execute("SELECT count(*) FROM depot").fetchone()[0]))
    db.schreibe(con, lambda c: c.execute("INSERT INTO depot(id,name) VALUES ('b','B')"))
    assert gesehen == [2]


def test_fehler_im_haken_schlaegt_durch_und_rollt_alles_zurueck(con):
    def haken(c):
        raise RuntimeError("Haken kaputt")
    db.NACHBEWERTUNG.append(haken)
    with pytest.raises(RuntimeError):
        db.schreibe(con, lambda c: c.execute("INSERT INTO depot(id,name) VALUES ('b','B')"))
    assert con.execute("SELECT count(*) FROM depot").fetchone()[0] == 1
    assert db.datenstand(con) == 0


def test_verschachteltes_schreiben_zaehlt_einmal(con):
    aufrufe = []
    db.NACHBEWERTUNG.append(lambda c: aufrufe.append(1))

    def innen(c):
        c.execute("INSERT INTO depot(id,name) VALUES ('c','C')")
        raise ValueError("innen")

    def aussen(c):
        c.execute("INSERT INTO depot(id,name) VALUES ('b','B')")
        with pytest.raises(ValueError):
            db.schreibe(c, innen)  # inneres Scheitern rollt nur das Innere zurück
        db.schreibe(c, lambda c2: c2.execute("INSERT INTO depot(id,name) VALUES ('d','D')"))
    db.schreibe(con, aussen)
    assert db.datenstand(con) == 1 and aufrufe == [1]
    assert sorted(r[0] for r in con.execute("SELECT id FROM depot")) == ['b', 'd', 'eigen']

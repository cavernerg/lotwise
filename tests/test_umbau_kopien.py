"""Kopie vor dem Umbau einer Schemastufe: für jede der drei Datenbanken, nie als Bruchstück unter dem Namen, der zählt."""
import os
import sqlite3
import time

import pytest

from lotwise import db, konten
from lotwise.meldungen import db as mdb
from lotwise.web.schutz import Nutzer

NAECHSTE = db.SCHEMA_VERSION + 1


class Voll(db.Verbindung):
    """Der Datenträger läuft beim Kopieren voll: ein Bruchstück entsteht, dann bricht SQLite ab."""
    def execute(self, sql, *a):
        if sql.startswith("VACUUM INTO"):
            open(a[0][0], "wb").close()
            raise sqlite3.OperationalError("database or disk is full")
        return super().execute(sql, *a)


@pytest.fixture
def stufen(tmp_path):
    ordner = tmp_path / "stufen"
    ordner.mkdir()
    (ordner / f"{NAECHSTE:03d}_x.sql").write_text("CREATE TABLE neu_x(a TEXT) STRICT;", encoding="utf-8")
    return ordner


def test_abgebrochene_kopie_hinterlaesst_kein_bruchstueck(tmp_path, stufen, monkeypatch):
    datei = tmp_path / "k" / "depot.sqlite"
    datei.parent.mkdir()
    db.oeffnen(datei).close()
    with monkeypatch.context() as m:
        m.setattr(db, "Verbindung", Voll)
        for _ in range(4):
            with pytest.raises(sqlite3.OperationalError):
                db.oeffnen(datei, migrationen=stufen)
    assert list((datei.parent / "sicherung").iterdir()) == []
    db.oeffnen(datei, migrationen=stufen).close()                       # Platz ist wieder da
    (kopie,) = (datei.parent / "sicherung").iterdir()
    assert kopie.name.startswith(f"vor-migration-{NAECHSTE:03d}-") and kopie.stat().st_size > 0


def test_frueher_liegengebliebene_bruchstuecke_verschwinden_und_zaehlen_nicht_als_erste_kopie(tmp_path, stufen):
    datei = tmp_path / "k" / "depot.sqlite"
    datei.parent.mkdir()
    db.oeffnen(datei).close()
    ordner = datei.parent / "sicherung"
    ordner.mkdir()
    for i in range(3):
        (ordner / f"vor-migration-{NAECHSTE:03d}-2026122{i}T000000000000Z.sqlite").write_bytes(b"")
    alt = ordner / f"vor-migration-{NAECHSTE:03d}-20261220T000000000000Z.tmp"      # hartes Ende mitten in der Kopie
    alt.write_bytes(b"halb")
    os.utime(alt, (time.time() - 7200,) * 2)
    db.oeffnen(datei, migrationen=stufen).close()
    (kopie,) = ordner.iterdir()
    assert kopie.stat().st_size > 0


# --- meldungen.sqlite und konten.sqlite ---

@pytest.fixture
def nutzer(tmp_path):
    ordner = tmp_path / "nutzer" / "7"
    ordner.mkdir(parents=True)
    return Nutzer("7", "sieben", False, ordner)


def _version(datei, nr=None):
    con = sqlite3.connect(datei)
    try:
        if nr is not None:
            con.execute(f"PRAGMA user_version = {nr}")
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def test_neuere_meldungen_werden_nicht_geoeffnet_und_nicht_veraendert(nutzer):
    mdb.oeffnen(nutzer).close()
    datei = nutzer.ordner / mdb.DATEI
    _version(datei, mdb.SCHEMA_VERSION + 1)
    vorher = datei.read_bytes()
    with pytest.raises(db.NeuereDatenbank):
        mdb.oeffnen(nutzer)
    assert datei.read_bytes() == vorher and [p.name for p in nutzer.ordner.iterdir()] == [mdb.DATEI]


def _alte_meldungen(nutzer):
    """Eine Datei der ersten Stufe (ohne die Spalten der Stufen 2 und 3)."""
    mdb.oeffnen(nutzer).close()
    con = sqlite3.connect(nutzer.ordner / mdb.DATEI)
    con.execute("ALTER TABLE meldeweg DROP COLUMN fehler_zuletzt")
    con.execute("ALTER TABLE regel DROP COLUMN merk")
    con.execute("INSERT INTO regel(art, gruppe, name, angelegt) VALUES ('kurs_marke', 'kurs', 'damals', 'z')")
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()


def test_vor_dem_umbau_der_meldungen_entsteht_eine_kopie(nutzer):
    _alte_meldungen(nutzer)
    assert not (nutzer.ordner / "sicherung").exists()                   # eine neue Datei braucht keine
    for _ in range(2):
        mdb.oeffnen(nutzer).close()
    (kopie,) = (nutzer.ordner / "sicherung").iterdir()
    assert kopie.name.startswith("meldungen-vor-migration-002-") and _version(kopie) == 1
    assert _version(nutzer.ordner / mdb.DATEI) == mdb.SCHEMA_VERSION


def test_vor_dem_umbau_der_anmeldung_entsteht_eine_kopie(tmp_path):
    k = konten.Konten(tmp_path, konten.Einstellungen())
    k.liste()
    assert not (tmp_path / "sicherung").exists()                        # eine neue Datei braucht keine
    _version(k.datei, konten.SCHEMA_VERSION - 1)
    for _ in range(2):
        k.liste()
    (kopie,) = (tmp_path / "sicherung").iterdir()
    assert kopie.name.startswith(f"konten-vor-migration-{konten.SCHEMA_VERSION:03d}-") and _version(kopie) == konten.SCHEMA_VERSION - 1
    assert _version(k.datei) == konten.SCHEMA_VERSION


def test_zwischendatei_eines_anderen_oeffners_darf_waehrenddessen_verschwinden(tmp_path, stufen, monkeypatch):
    datei = tmp_path / "depot.sqlite"
    db.oeffnen(datei).close()
    weg = tmp_path / "sicherung" / f"vor-migration-{NAECHSTE:03d}-20261222T000000000000Z.tmp"
    echt = db.Path.glob
    monkeypatch.setattr(db.Path, "glob", lambda self, m: [*echt(self, m), weg] if m.startswith("vor-") else echt(self, m))
    con = db.oeffnen(datei, migrationen=stufen)
    assert con.execute("PRAGMA user_version").fetchone()[0] == NAECHSTE
    con.close()

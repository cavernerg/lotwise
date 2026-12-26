"""Sicherung: VACUUM INTO je Konto und für konten.sqlite, Integritätsprüfung, 7 tägliche und 12 monatliche."""
import datetime as dt
import errno
import os
import sqlite3

import pytest

from lotwise import db
from lotwise.betrieb import sicherung

TAG = dt.datetime(2026, 12, 16, 23, 45)


def _konto(pfad, nr, buchungen=3):
    ordner = pfad / "nutzer" / str(nr)
    ordner.mkdir(parents=True)
    con = db.oeffnen(ordner / "depot.sqlite")
    con.execute("INSERT INTO depot(id, name) VALUES ('eigen', 'x')")
    con.execute("INSERT INTO papier(id, isin, name, kursquelle) VALUES (1, 'ZZ00NORD0002', 'n', 'hand')")
    for i in range(buchungen):
        con.execute("INSERT INTO buchung(depot_id, papier_id, art, datum, brutto_ct, netto_ct, quelle) "
                    "VALUES ('eigen', 1, 'dividende', '2024-01-01', 100, 100, 'hand')")
    con.close()
    return ordner / "depot.sqlite"


@pytest.fixture
def pfad(tmp_path):
    _konto(tmp_path, 1)
    _konto(tmp_path, 2, buchungen=5)
    k = sqlite3.connect(tmp_path / "konten.sqlite")
    k.execute("CREATE TABLE konto(id INTEGER PRIMARY KEY, name TEXT)")
    k.execute("INSERT INTO konto VALUES (1, 'a')")
    k.commit()
    k.close()
    return tmp_path


def test_sichert_jedes_konto_und_die_kontendatenbank(pfad):
    erg = sicherung.sichern(pfad, TAG)
    assert sorted(e["ziel"] for e in erg) == ["konten", "nutzer-1", "nutzer-2"] and all(e["ergebnis"] == "ok" for e in erg)
    d = pfad / "sicherung" / "nutzer-2" / "taeglich" / "depot-20261216.sqlite"
    con = sqlite3.connect(d)
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 5 and con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert (pfad / "sicherung" / "konten" / "taeglich" / "konten-20261216.sqlite").is_file()
    assert next(e for e in erg if e["ziel"] == "nutzer-2")["tabellen"]["buchung"] == 5


def test_kopie_ist_unabhaengig_von_spaeteren_aenderungen(pfad):
    sicherung.sichern(pfad, TAG)
    con = db.oeffnen(pfad / "nutzer" / "1" / "depot.sqlite")
    con.execute("DELETE FROM beleg_bezug")
    con.execute("UPDATE einstellung SET wert = '99' WHERE schluessel = 'datenstand'")
    con.close()
    alt = sqlite3.connect(pfad / "sicherung" / "nutzer-1" / "taeglich" / "depot-20261216.sqlite")
    assert alt.execute("SELECT wert FROM einstellung WHERE schluessel = 'datenstand'").fetchone()[0] == "0"


def test_sieben_taegliche_zwoelf_monatliche(pfad):
    tage = [dt.datetime(2025, 1, 1, 23, 45) + dt.timedelta(days=i) for i in range(0, 500, 9)] + \
           [dt.datetime(2026, 5, 10, 23, 45) + dt.timedelta(days=i) for i in range(1, 8)]   # zuletzt sieben Tage hintereinander
    for t in tage:
        sicherung.sichern(pfad, t)
    ordner = pfad / "sicherung" / "nutzer-1"
    taeglich, monatlich = sorted(p.name for p in (ordner / "taeglich").iterdir()), sorted(p.name for p in (ordner / "monatlich").iterdir())
    assert taeglich == [f"depot-{t:%Y%m%d}.sqlite" for t in tage[-7:]]
    assert monatlich == [f"depot-{m}.sqlite" for m in sorted({f"{t:%Y%m}" for t in tage})[-12:]] and len(monatlich) == 12


def test_zweiter_lauf_am_selben_tag_ersetzt_nur_diesen_tag(pfad):
    sicherung.sichern(pfad, TAG)
    sicherung.sichern(pfad, TAG)
    assert len(list((pfad / "sicherung" / "nutzer-1" / "taeglich").iterdir())) == 1
    assert not list((pfad / "sicherung").rglob("*.tmp"))


def test_lauf_zeile_im_konto(pfad):
    sicherung.sichern(pfad, TAG)
    con = sqlite3.connect(pfad / "nutzer" / "1" / "depot.sqlite")
    r = con.execute("SELECT aufgabe, ergebnis, meldung FROM lauf").fetchone()
    assert r[:2] == ("sicherung", "ok") and "buchung" in r[2]


def test_kaputte_quelle_wird_gemeldet_und_alte_kopie_bleibt(pfad):
    sicherung.sichern(pfad, TAG)
    quelle = pfad / "nutzer" / "2" / "depot.sqlite"
    gross = bytearray(quelle.read_bytes())
    for i in range(4096 * 3, len(gross), 4096):    # Seiten hinter dem Kopf zerstören
        gross[i:i + 200] = os.urandom(200)
    quelle.write_bytes(bytes(gross))
    (quelle.parent / "depot.sqlite-wal").unlink(missing_ok=True)
    erg = sicherung.sichern(pfad, TAG + dt.timedelta(days=1))
    assert next(e for e in erg if e["ziel"] == "nutzer-2")["ergebnis"] == "fehler"
    assert next(e for e in erg if e["ziel"] == "nutzer-1")["ergebnis"] == "ok"
    ordner = pfad / "sicherung" / "nutzer-2" / "taeglich"
    assert [p.name for p in ordner.iterdir()] == ["depot-20261216.sqlite"]   # nur die alte, unversehrte Kopie


def test_befehl_gibt_nur_anzahlen_und_rueckgabewert(pfad, capsys):
    assert sicherung.befehl([], {"LOTWISE_PFAD": str(pfad)}) == 0
    aus = capsys.readouterr().out
    assert "nutzer-1" in aus and "ok" in aus and "ZZ00" not in aus
    assert sicherung.befehl([], {"LOTWISE_PFAD": str(pfad / "gibtsnicht")}) == 1


@pytest.mark.skipif(os.name == "nt", reason="Dateirechte nur unter Linux")
def test_rechte_nur_fuer_den_besitzer(pfad):
    sicherung.sichern(pfad, TAG)
    d = pfad / "sicherung" / "nutzer-1" / "taeglich" / "depot-20261216.sqlite"
    assert d.stat().st_mode & 0o077 == 0 and d.parent.stat().st_mode & 0o077 == 0


def _meldungen(pfad, nr, text="erfundenes-token-zz"):
    con = sqlite3.connect(pfad / "nutzer" / str(nr) / "meldungen.sqlite")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE meldeweg(id INTEGER PRIMARY KEY, adresse BLOB)")
    con.execute("INSERT INTO meldeweg(adresse) VALUES (?)", (text.encode(),))
    con.commit()
    con.close()


def test_meldungen_je_konto_im_selben_ordner(pfad):
    _meldungen(pfad, 1)
    erg = sicherung.sichern(pfad, TAG)
    assert [(e["ziel"], e["art"]) for e in erg if e["ziel"] == "nutzer-1"] == [("nutzer-1", "depot"), ("nutzer-1", "meldungen")]
    assert all(e["ergebnis"] == "ok" for e in erg) and not any(e["art"] == "meldungen" for e in erg if e["ziel"] == "nutzer-2")
    kopie = pfad / "sicherung" / "nutzer-1" / "taeglich" / "meldungen-20261216.sqlite"
    con = sqlite3.connect(kopie)
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and con.execute("SELECT count(*) FROM meldeweg").fetchone()[0] == 1
    con.close()
    assert (pfad / "sicherung" / "nutzer-1" / "monatlich" / "meldungen-202612.sqlite").is_file()


def test_meldungen_verdraengen_keine_depot_sicherung(pfad):
    """Beide Dateien liegen in denselben Ordnern; jede behält ihre sieben täglichen Kopien."""
    _meldungen(pfad, 1)
    for i in range(9):
        sicherung.sichern(pfad, TAG + dt.timedelta(days=i))
    namen = [p.name for p in (pfad / "sicherung" / "nutzer-1" / "taeglich").iterdir()]
    assert sum(n.startswith("depot-") for n in namen) == 7 and sum(n.startswith("meldungen-") for n in namen) == 7


def test_monatskopie_bei_vollem_datentraeger_nie_halb(pfad, monkeypatch):
    echt = sicherung.shutil.copyfile

    def halb(quelle, ziel):
        with open(quelle, "rb") as q, open(ziel, "wb") as z:
            z.write(q.read(20_000))
        raise OSError(errno.ENOSPC, "voll")
    monkeypatch.setattr(sicherung.shutil, "copyfile", halb)
    assert {e["ergebnis"] for e in sicherung.sichern(pfad, TAG)} == {"fehler"}
    monatlich = pfad / "sicherung" / "nutzer-1" / "monatlich"
    assert list(monatlich.iterdir()) == []
    monkeypatch.setattr(sicherung.shutil, "copyfile", echt)
    assert {e["ergebnis"] for e in sicherung.sichern(pfad, TAG + dt.timedelta(days=1))} == {"ok"}
    con = sqlite3.connect(monatlich / "depot-202612.sqlite")
    assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)] and con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 3
    con.close()


def test_ordner_eines_kontos_nicht_anlegbar_trifft_nur_dieses(pfad):
    (pfad / "sicherung").mkdir()
    (pfad / "sicherung" / "nutzer-1").write_text("im Weg")       # wie ein Ordner, der einem anderen Nutzer gehört
    erg = {e["ziel"]: e["ergebnis"] for e in sicherung.sichern(pfad, TAG)}
    assert erg == {"konten": "ok", "nutzer-1": "fehler", "nutzer-2": "ok"}


def test_reste_abgebrochener_sicherungen_verschwinden(pfad):
    sicherung.sichern(pfad, TAG)
    ordner = pfad / "sicherung" / "nutzer-1"
    reste = [ordner / "taeglich" / "depot-20261201.tmp", ordner / "taeglich" / "depot-20261201.tmp-journal", ordner / "monatlich" / "depot-202611.tmp"]
    for r in reste:
        r.write_bytes(b"halb")
        os.utime(r, (1, 1))
    frisch = ordner / "taeglich" / "depot-20261202.tmp"          # könnte zu einem zweiten, eben laufenden Befehl gehören
    frisch.write_bytes(b"laeuft")
    sicherung.sichern(pfad, TAG)
    assert not any(r.exists() for r in reste) and frisch.exists()

"""Eigene Datenbank für Meldungen je Konto (nutzer/<id>/meldungen.sqlite): Schema, eigene Sperre, Anlass nur einmal,
nie Datenstand oder Gesamtexport der depot.sqlite. Nur erfundene Daten."""
import datetime as dt
import sqlite3
import threading
import types

import pytest

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.kern.buchen import NichtGefunden
from lotwise.meldungen import db as mdb
from lotwise.web.schutz import Nutzer

TABELLEN = {"meldeweg", "regel", "regel_weg", "ausgang", "zustellung", "sendung", "einstellung", "kurs_tag", "quellplatz"}


@pytest.fixture
def nutzer(tmp_path):
    ordner = tmp_path / "nutzer" / "7"
    ordner.mkdir(parents=True)
    db.oeffnen(ordner / "depot.sqlite").close()
    return Nutzer("7", "sieben", False, ordner)


def _regel(con, art="pruefpunkt_neu"):
    return mdb.schreibe(con, lambda c: c.execute(
        "INSERT INTO regel(art, gruppe, angelegt) VALUES (?, 'daten', '2026-12-01T08:00:00Z')", (art,)).lastrowid)


def test_neue_datei_bekommt_das_schema(nutzer):
    con = mdb.oeffnen(nutzer)
    try:
        namen = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert TABELLEN <= namen
        assert con.execute("PRAGMA user_version").fetchone()[0] == mdb.SCHEMA_VERSION >= 1
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert mdb.einstellungen(con) == {"ruhe_von": "22:00", "ruhe_bis": "07:00", "sammel_min": 5, "max_tag": 10, "aus": False, "kurse_tag": False}
    finally:
        con.close()
    assert (nutzer.ordner / "meldungen.sqlite").is_file()
    mdb.oeffnen(nutzer).close()   # zweites Öffnen ändert nichts


def test_ohne_konto_ordner_keine_datei(tmp_path):
    n = Nutzer("8", "acht", False, tmp_path / "nutzer" / "8")
    with pytest.raises(NichtGefunden):
        mdb.oeffnen(n)
    assert not (tmp_path / "nutzer").exists()


def test_zustaende_und_stufen_sind_fest(nutzer):
    con = mdb.oeffnen(nutzer)
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO regel(art, gruppe, zustand, angelegt) VALUES ('x', 'daten', 'kaputt', 'z')")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO meldeweg(name, dienst, anzeige, stufe, angelegt) VALUES ('n', 'ntfy', 'a', 'alles', 'z')")
    for z in ("scharf", "ausgeloest", "pausiert", "erledigt", "ruht", "verwaist"):
        con.execute("INSERT INTO regel(art, gruppe, zustand, angelegt) VALUES ('x', 'daten', ?, 'z')", (z,))
    con.close()


def test_doppelter_anlass_scheitert_still(nutzer):
    con = mdb.oeffnen(nutzer)
    r = _regel(con)
    erst = mdb.schreibe(con, lambda c: mdb.anlass(c, r, "pruefpunkt:812", {"anzahl": 1}, "2026-12-01T09:00:00Z"))
    zweit = mdb.schreibe(con, lambda c: mdb.anlass(c, r, "pruefpunkt:812", {"anzahl": 2}, "2026-12-01T09:01:00Z"))
    assert erst and zweit is None
    assert con.execute("SELECT count(*), max(fakten) FROM ausgang").fetchone()[:] == (1, '{"anzahl": 1}')
    con.close()


def test_schreiben_ohne_datenstand_der_depot_datenbank(nutzer):
    depot = db.oeffnen(nutzer.ordner / "depot.sqlite")
    vorher = db.datenstand(depot)
    con = mdb.oeffnen(nutzer)
    r = _regel(con)
    mdb.schreibe(con, lambda c: mdb.anlass(c, r, "beleg:1", {}, "2026-12-01T09:00:00Z"))
    mdb.schreibe(con, lambda c: mdb.setze_einstellung(c, "max_tag", 3))
    assert db.datenstand(depot) == vorher and mdb.einstellungen(con)["max_tag"] == 3
    con.close()
    depot.close()


def test_schreibe_rollt_bei_fehler_zurueck(nutzer):
    con = mdb.oeffnen(nutzer)

    def kaputt(c):
        c.execute("INSERT INTO regel(art, gruppe, angelegt) VALUES ('x', 'daten', 'z')")
        raise ValueError
    with pytest.raises(ValueError):
        mdb.schreibe(con, kaputt)
    assert con.execute("SELECT count(*) FROM regel").fetchone()[0] == 0 and not con.in_transaction
    con.close()


def test_eigene_sperre_je_konto_nicht_die_schreibsperre(nutzer, tmp_path):
    from lotwise.web import app as webapp
    app = types.SimpleNamespace(state=types.SimpleNamespace(sperren={}, sperren_sperre=threading.Lock()))
    andere = Nutzer("9", "neun", False, tmp_path / "nutzer" / "9")
    s = mdb.sperre(app, nutzer)
    assert s is mdb.sperre(app, nutzer) and s is not mdb.sperre(app, andere)
    assert s is not webapp.schreibsperre(app, nutzer)


def test_aufraeumen_nach_400_tagen_grundstand_bleibt(nutzer):
    con = mdb.oeffnen(nutzer)
    r = _regel(con)
    heute = dt.date(2026, 12, 21)
    alt, neu = "2025-11-01T09:00:00Z", "2025-11-30T09:00:00Z"   # 415 und 386 Tage alt

    def fuellen(c):
        c.execute("INSERT INTO meldeweg(name, dienst, anzeige, angelegt) VALUES ('w', 'ntfy', 'ntfy', 'z')")
        for i, (zeit, zustand) in enumerate(((alt, "gebuendelt"), (neu, "gebuendelt"), (alt, "grundstand"))):
            a = mdb.anlass(c, r, f"beleg:{i}", {}, zeit, zustand)
            if zustand != "grundstand":
                s = c.execute("INSERT INTO sendung(weg_id, zustand, erstellt) VALUES (1, 'gesendet', ?)", (zeit,)).lastrowid
                c.execute("INSERT INTO zustellung(ausgang_id, weg_id, sendung_id) VALUES (?, 1, ?)", (a, s))
    mdb.schreibe(con, fuellen)
    mdb.schreibe(con, lambda c: mdb.aufraeumen(c, heute))
    assert [r[0] for r in con.execute("SELECT anlass FROM ausgang ORDER BY id")] == ["beleg:1", "beleg:2"]
    assert con.execute("SELECT count(*) FROM sendung").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM zustellung").fetchone()[0] == 1
    con.close()


def test_gesamtexport_kennt_keine_tabelle_der_meldungen(nutzer):
    con = mdb.oeffnen(nutzer)
    mdb.schreibe(con, lambda c: c.execute("INSERT INTO meldeweg(name, dienst, anzeige, angelegt) VALUES "
                                          "('erfundenerwegname', 'ntfy', 'ntfy', 'z')"))
    con.close()
    depot = db.oeffnen(nutzer.ordner / "depot.sqlite")
    daten = b"".join(export_gesamt.strom(depot))
    depot.close()
    assert b"erfundenerwegname" not in daten and b"meldeweg" not in daten and b"zustellung" not in daten


def test_datei_der_ersten_stufe_bekommt_die_neue_spalte(nutzer):
    mdb.oeffnen(nutzer).close()
    con = sqlite3.connect(nutzer.ordner / "meldungen.sqlite")
    con.execute("ALTER TABLE meldeweg DROP COLUMN fehler_zuletzt")
    con.execute("ALTER TABLE regel DROP COLUMN merk")
    con.execute("INSERT INTO regel(art, gruppe, angelegt) VALUES ('kurs_marke', 'kurs', 'z')")
    con.execute("INSERT INTO meldeweg(name, dienst, anzeige, angelegt) VALUES ('w', 'ntfy', 'ntfy', 'z')")
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()
    con = mdb.oeffnen(nutzer)
    assert con.execute("SELECT name, fehler_zuletzt FROM meldeweg").fetchone()[:] == ("w", None)
    assert con.execute("SELECT merk FROM regel").fetchone()[0] == "{}"
    assert con.execute("PRAGMA user_version").fetchone()[0] == mdb.SCHEMA_VERSION == 3
    con.close()

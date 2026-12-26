"""Weg zurück aus der nächtlichen Sicherung: `python -m lotwise wiederherstellen`. Auch wenn nach einem harten Ende noch eine
-wal-Datei neben der Datenbank liegt, steht danach genau der gesicherte Stand da; der jetzige bleibt als Kopie."""
import datetime as dt
import io
import json
import shutil
import sqlite3

import pytest

from lotwise import __main__ as start, db, konten
from lotwise.betrieb import sicherung, sperre, wiederherstellen
from tests.test_betrieb_sicherung import TAG, _konto

STAND = f"{TAG:%Y%m%d}"


@pytest.fixture
def pfad(tmp_path, monkeypatch):
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))         # die Stärke prüft test_konten.py; hier kostete sie je Test Sekunden
    k = konten.Konten(tmp_path, konten.Einstellungen())
    for name in ("erika", "lena"):
        k.anlegen(name, "ein langes Kennwort 42", verwalter=False, durch="container")
    for nr in (1, 2):
        shutil.rmtree(tmp_path / "nutzer" / str(nr))
        _konto(tmp_path, nr, buchungen=3)
    sicherung.sichern(tmp_path, TAG)
    return tmp_path


def _befehl(pfad, *argv):
    aus = io.StringIO()
    rc = wiederherstellen.befehl(list(argv), {"LOTWISE_PFAD": str(pfad)}, aus)
    return rc, aus.getvalue()


def _buchungen(datei):
    con = sqlite3.connect(datei)
    try:
        assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        return con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    finally:
        con.close()


def _hart_beendet(datei, buchungen=400):
    """Viele Buchungen nach der Sicherung, die nur in der -wal-Datei stehen, wie nach einem abgeschossenen Container."""
    con = db.oeffnen(datei)
    con.execute("PRAGMA wal_autocheckpoint=0")
    con.execute("BEGIN")
    for i in range(buchungen):
        con.execute("INSERT INTO buchung(depot_id, papier_id, art, datum, brutto_ct, netto_ct, quelle, notiz) "
                    "VALUES ('eigen', 1, 'dividende', '2024-01-02', 100, 100, 'hand', ?)", ("x" * 500,))
    con.execute("UPDATE einstellung SET wert = '77' WHERE schluessel = 'datenstand'")
    con.execute("COMMIT")
    wal = datei.with_name(datei.name + "-wal").read_bytes()
    haupt = datei.read_bytes()
    con.close()
    datei.write_bytes(haupt)
    datei.with_name(datei.name + "-wal").write_bytes(wal)
    return datei


def test_zurueckkopieren_neben_altem_wal_waere_kaputt(pfad):
    """Der Grund für den Befehl: die Sicherung nur an die Stelle der Datenbank zu kopieren ergibt nicht den gesicherten Stand."""
    datei = _hart_beendet(pfad / "nutzer" / "1" / "depot.sqlite")
    shutil.copyfile(pfad / "sicherung" / "nutzer-1" / "taeglich" / f"depot-{STAND}.sqlite", datei)
    try:
        con = sqlite3.connect(datei)
        ergebnis = (con.execute("PRAGMA integrity_check").fetchall(), con.execute("SELECT count(*) FROM buchung").fetchone()[0])
    except sqlite3.DatabaseError:
        ergebnis = "kaputt"
    finally:
        con.close()
    assert ergebnis != ([("ok",)], 3)


def test_ein_konto_aus_der_sicherung(pfad):
    datei, andere = _hart_beendet(pfad / "nutzer" / "1" / "depot.sqlite"), pfad / "nutzer" / "2" / "depot.sqlite"
    vorher = andere.read_bytes()
    rc, text = _befehl(pfad, "1", "2026-12-16")
    assert rc == 0, text
    assert _buchungen(datei) == 3 and andere.read_bytes() == vorher
    con = db.oeffnen(datei)                                  # die App öffnet und schreibt wieder
    assert db.datenstand(con) == 78                          # höher als je zuvor: der Browser zeigt nichts Altes aus dem Speicher
    db.schreibe(con, lambda c: None)
    con.close()
    # und wieder zurück auf den Stand davor, samt dem, was nur in der -wal-Datei stand
    (kopie,) = (pfad / "sicherung" / "nutzer-1").glob("vor-wiederherstellung-*")
    assert kopie.name in text
    assert _befehl(pfad, "1", kopie.name)[0] == 0
    assert _buchungen(datei) == 403


def test_alle_konten_und_die_anmeldung(pfad):
    _konto(pfad, 3, buchungen=1)                             # erst nach der Sicherung entstanden: bleibt, wie es ist
    for nr in (1, 2):
        _hart_beendet(pfad / "nutzer" / str(nr) / "depot.sqlite")
    rc, text = _befehl(pfad, "alle", STAND)
    assert rc == 0 and "Konto 3" in text
    assert [_buchungen(pfad / "nutzer" / str(nr) / "depot.sqlite") for nr in (1, 2, 3)] == [3, 3, 1]
    k = konten.Konten(pfad, konten.Einstellungen())
    k.anlegen("neu", "ein langes Kennwort 42", verwalter=False, durch="container")
    assert _befehl(pfad, "anmeldung", "neueste")[0] == 0
    assert [x["name"] for x in k.liste()] == ["erika", "lena"]


def test_zurueckgespielte_anmeldung_macht_keine_alte_sitzung_gueltig(pfad):
    con = sqlite3.connect(pfad / "konten.sqlite")
    con.execute("INSERT INTO sitzung(hash, konto_id, art, angelegt, zuletzt) VALUES (x'00', 1, 'passwort', 1, 1)")
    con.execute("""INSERT INTO ki_zugang(konto_id, name, anfang, hash, recht, angelegt, bis)
                   VALUES (1, 'Rechner', 'lw_', x'01', 'lesen', 1, 9e9)""")
    con.commit()
    con.close()
    sicherung.sichern(pfad, TAG)
    assert _befehl(pfad, "anmeldung", STAND)[0] == 0
    con = sqlite3.connect(pfad / "konten.sqlite")
    assert con.execute("SELECT count(*) FROM sitzung").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM ki_zugang WHERE widerrufen IS NULL").fetchone()[0] == 0
    con.close()


def test_beschaedigte_sicherung_aendert_bei_keinem_konto_etwas(pfad):
    kaputt = pfad / "sicherung" / "nutzer-2" / "taeglich" / f"depot-{STAND}.sqlite"
    kaputt.write_bytes(kaputt.read_bytes()[:20_000])
    dateien = [pfad / "nutzer" / str(nr) / "depot.sqlite" for nr in (1, 2)]
    for d in dateien:
        _hart_beendet(d)
    rc, text = _befehl(pfad, "alle", STAND)
    assert rc == 1 and "Konto 2" in text and "beschädigt" in text
    assert [_buchungen(d) for d in dateien] == [403, 403] and not list(pfad.rglob("*.neu"))


def test_beschaedigte_oder_fehlende_datenbank_laesst_sich_ersetzen(pfad):
    datei = pfad / "nutzer" / "1" / "depot.sqlite"
    datei.write_bytes(b"kein sqlite" * 1000)
    assert _befehl(pfad, "1", "neueste")[0] == 0 and _buchungen(datei) == 3
    shutil.rmtree(datei.parent)
    assert _befehl(pfad, "1", "neueste")[0] == 0 and _buchungen(datei) == 3


def test_neuere_sicherung_als_das_programm_wird_abgelehnt(pfad):
    con = sqlite3.connect(pfad / "sicherung" / "nutzer-1" / "taeglich" / f"depot-{STAND}.sqlite")
    con.execute("PRAGMA user_version = 99")
    con.close()
    rc, text = _befehl(pfad, "1", STAND)
    assert rc == 1 and "neuer" in text


def test_leeres_bruchstueck_heisst_beschaedigt_und_nicht_speicher_voll(pfad):
    ordner = pfad / "nutzer" / "1" / "sicherung"
    ordner.mkdir()
    (ordner / "vor-migration-002-20261221T000000000000Z.sqlite").write_bytes(b"")
    rc, text = _befehl(pfad, "1", "vor-migration-002-20261221T000000000000Z")
    assert rc == 1 and "beschädigt" in text and "Speicher voll" not in text


def test_waehrend_lotwise_laeuft_passiert_nichts(pfad):
    datei = pfad / "nutzer" / "1" / "depot.sqlite"
    vorher = datei.read_bytes()
    with sperre.nehmen(pfad):
        rc, text = _befehl(pfad, "1", STAND)
    assert rc == 1 and "docker compose stop" in text and datei.read_bytes() == vorher


def test_uebersicht_hilfe_und_falsche_angaben(pfad):
    sicherung.sichern(pfad, TAG + dt.timedelta(days=1))
    rc, text = _befehl(pfad)
    assert rc == 0 and "Konto 1 (erika)" in text and "2026-12-17" in text and "2026-12-16" in text and "wiederherstellen" in text
    for falsch in (("9", STAND), ("../1", STAND), ("1", "20200101"), ("1", "../../x"), ("1",)):
        assert _befehl(pfad, *falsch)[0] != 0, falsch


def test_fehlende_belegdateien_werden_genannt(pfad):
    con = db.oeffnen(pfad / "nutzer" / "1" / "depot.sqlite")
    con.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle) VALUES (?, 'x.pdf', 'aa/x.pdf', 'upload')", ("a" * 64,))
    con.close()
    sicherung.sichern(pfad, TAG)
    rc, text = _befehl(pfad, "1", STAND)
    assert rc == 0 and "1 Beleg" in text


def test_befehl_ist_angeschlossen(pfad, monkeypatch, capsys):
    monkeypatch.setenv("LOTWISE_PFAD", str(pfad))
    assert start.main(["wiederherstellen", "1", STAND]) == 0 and "Konto 1" in capsys.readouterr().out


# --- Meldungen: Datenbank je Konto und Liste erlaubter Server ---
def _meldungen(pfad, nr, *namen):
    """Regeln mit diesen Namen; die Datenbank der Meldungen des Kontos trägt danach genau sie."""
    from lotwise.meldungen import db as mdb
    from lotwise.web.schutz import Nutzer
    con = mdb.oeffnen(Nutzer(str(nr), "x", False, pfad / "nutzer" / str(nr)))

    def tun(c):
        c.execute("DELETE FROM regel")
        c.executemany("INSERT INTO regel(art, gruppe, name, angelegt) VALUES ('beleg_gebucht', 'daten', ?, '2026-12-01T00:00:00Z')", [(n,) for n in namen])
        mdb.setze_einstellung(c, "herkunft", "dieses Volume")
    mdb.schreibe(con, tun)
    con.close()


def _regeln(pfad, nr):
    con = sqlite3.connect(pfad / "nutzer" / str(nr) / "meldungen.sqlite")
    try:
        return ([r[0] for r in con.execute("SELECT name FROM regel ORDER BY id")],
                con.execute("SELECT wert FROM einstellung WHERE schluessel = 'herkunft'").fetchone()[0])
    finally:
        con.close()


def test_meldungen_kommen_mit_dem_konto_zurueck_und_gelten_als_zurueckgespielt(pfad):
    _meldungen(pfad, 1, "damals")
    sicherung.sichern(pfad, TAG)
    _meldungen(pfad, 1, "heute")
    rc, text = _befehl(pfad, "1", STAND)
    assert rc == 0, text
    assert _regeln(pfad, 1) == (["damals"], '"sicherung"')
    (kopie,) = (pfad / "sicherung" / "nutzer-1").glob("vor-wiederherstellung-*")
    assert _befehl(pfad, "1", kopie.name)[0] == 0            # und zurück: auch das ist ein alter Stand
    assert _regeln(pfad, 1) == (["heute"], '"sicherung"')


def test_jede_einstellung_der_meldungen_kommt_unveraendert_zurueck(pfad):
    from lotwise.meldungen import db as mdb
    from tests.test_export_rueckweg import MELDUNGEN_BETRIEB
    from tests.test_meldungen_zurueckgespielt import WERTE
    damals = WERTE | {k: f"{k} damals" for k in MELDUNGEN_BETRIEB}
    datei = pfad / "nutzer" / "1" / mdb.DATEI

    def alle(neu=None):
        con = sqlite3.connect(datei)
        try:
            for k, w in (neu or {}).items():
                mdb.setze_einstellung(con, k, w)
            con.commit()
            return {k: json.loads(w) for k, w in con.execute("SELECT schluessel, wert FROM einstellung")}
        finally:
            con.close()
    _meldungen(pfad, 1, "damals")
    assert alle(damals) == damals
    sicherung.sichern(pfad, TAG)
    alle({k: "heute" for k in damals})
    assert _befehl(pfad, "1", STAND)[0] == 0
    assert alle() == damals | {"herkunft": "sicherung"}       # nur das Kennzeichen ist neu


def test_stand_ohne_meldungen_laesst_die_jetzigen_stehen_und_kennzeichnet_sie(pfad):
    _meldungen(pfad, 1, "heute")                             # erst nach der Sicherung eingerichtet
    rc, text = _befehl(pfad, "1", STAND)
    assert rc == 0 and "Meldungen" in text
    assert _regeln(pfad, 1) == (["heute"], '"sicherung"')     # sonst ginge hinaus, was zum verworfenen Stand gehört


def test_beschaedigte_meldungen_halten_das_konto_nicht_auf(pfad):
    _meldungen(pfad, 1, "damals")
    sicherung.sichern(pfad, TAG)
    kaputt = pfad / "sicherung" / "nutzer-1" / "taeglich" / f"meldungen-{STAND}.sqlite"
    kaputt.write_bytes(kaputt.read_bytes()[:5000])
    _meldungen(pfad, 1, "heute")
    _hart_beendet(pfad / "nutzer" / "1" / "depot.sqlite")
    rc, text = _befehl(pfad, "1", STAND)
    assert rc == 0 and "Meldungen" in text and _buchungen(pfad / "nutzer" / "1" / "depot.sqlite") == 3
    assert _regeln(pfad, 1) == (["heute"], '"sicherung"') and not list(pfad.rglob("*.neu"))


def test_sicherung_nur_der_meldungen_ist_kein_stand_des_kontos(pfad):
    _meldungen(pfad, 1, "damals")
    tag = pfad / "sicherung" / "nutzer-1" / "taeglich"
    sicherung.sichern(pfad, TAG + dt.timedelta(days=1))
    (tag / "depot-20261217.sqlite").unlink()                 # in dieser Nacht scheiterte nur die Kopie des Depots
    rc, text = _befehl(pfad, "1", "2026-12-17")
    assert rc == 1 and "keine Sicherung" in text
    assert _befehl(pfad, "1", "neueste")[0] == 0 and _buchungen(pfad / "nutzer" / "1" / "depot.sqlite") == 3


def test_liste_erlaubter_server_zurueckspielen(pfad):
    liste = pfad / "meldungen-server.json"
    assert "Server" not in _befehl(pfad)[1].split("Zurückspielen")[0]        # ohne Liste steht sie nicht da
    liste.write_text('{"server": ["damals.example.org:443"]}', encoding="utf-8")
    sicherung.sichern(pfad, TAG)
    liste.write_text("{kaputt", encoding="utf-8")
    assert "Liste erlaubter Server: 2026-12-16" in _befehl(pfad)[1]
    rc, text = _befehl(pfad, "server", STAND)
    assert rc == 0 and "damals.example.org" in liste.read_text(encoding="utf-8")
    (kopie,) = (pfad / "sicherung" / "meldungen-server").glob("vor-wiederherstellung-*")
    assert (kopie / "meldungen-server.json").read_text(encoding="utf-8") == "{kaputt"
    assert _befehl(pfad, "server", kopie.name)[0] == 1 and "damals" in liste.read_text(encoding="utf-8")     # beschädigt: nichts geändert


@pytest.mark.parametrize("vor_dem_update", [False, True])
def test_zurueckgespielte_anmeldung_bestaetigt_keine_bedingungen(pfad, vor_dem_update):
    """Seitdem kann der Verwalter die Bestätigung der Kursquelle zurückgenommen haben. Ältere Sicherungen kennen die Tabelle nicht."""
    con = sqlite3.connect(pfad / "konten.sqlite")
    if vor_dem_update:
        con.executescript("DROP TABLE zustimmung; PRAGMA user_version = 5;")
    else:
        con.execute("INSERT INTO zustimmung(quelle, fassung, konto_id, zeit) VALUES ('erfunden', '2026-12', 1, 1)")
    con.commit()
    con.close()
    sicherung.sichern(pfad, TAG + dt.timedelta(1))
    rc, text = _befehl(pfad, "anmeldung", f"{TAG + dt.timedelta(1):%Y-%m-%d}")
    assert rc == 0, text
    assert konten.Konten(pfad, konten.Einstellungen()).konto(1)      # hebt eine ältere Fassung an
    con = sqlite3.connect(pfad / "konten.sqlite")
    assert con.execute("SELECT count(*) FROM zustimmung").fetchone()[0] == 0
    con.close()
    kopien = list((pfad / "sicherung").glob(f"konten-vor-migration-{konten.SCHEMA_VERSION:03d}-*"))
    assert len(kopien) == vor_dem_update                             # vor der Tabelle entsteht die Kopie für den Weg zurück
    if vor_dem_update:
        assert _befehl(pfad, "anmeldung", kopien[0].stem)[0] == 0
        con = sqlite3.connect(pfad / "konten.sqlite")
        assert con.execute("PRAGMA user_version").fetchone()[0] == 5 and con.execute("SELECT count(*) FROM konto").fetchone()[0] == 2
        assert con.execute("SELECT 1 FROM sqlite_master WHERE name = 'zustimmung'").fetchone() is None
        con.close()


# --- zurück auf die vorige Version ---
def _version(datei, nr=None):
    con = sqlite3.connect(datei)
    try:
        if nr is not None:
            con.execute(f"PRAGMA user_version = {nr}")
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def test_alle_weist_auf_die_anmeldung_hin_wenn_nur_sie_noch_neuer_ist(pfad):
    kopie = pfad / "sicherung" / "konten" / "taeglich" / f"konten-{STAND}.sqlite"
    rc, text = _befehl(pfad, "alle", STAND)
    assert rc == 0 and "wiederherstellen anmeldung" not in text          # gleiches Schema: nichts zu sagen
    _version(kopie, konten.SCHEMA_VERSION - 1)                           # gesichert vor dem Update
    for stand in (STAND, "neueste"):
        rc, text = _befehl(pfad, "alle", stand)
        assert rc == 0 and "wiederherstellen anmeldung 2026-12-16" in text
    assert "wiederherstellen anmeldung" not in _befehl(pfad, "1", STAND)[1]
    assert _befehl(pfad, "anmeldung", STAND)[0] == 0
    assert _version(pfad / "konten.sqlite") == konten.SCHEMA_VERSION - 1  # damit startet die vorige Version


def test_kopien_vor_dem_umbau_von_anmeldung_und_meldungen_lassen_sich_zurueckspielen(pfad):
    from lotwise.meldungen import db as mdb
    from lotwise.web.schutz import Nutzer
    k = konten.Konten(pfad, konten.Einstellungen())
    _version(k.datei, konten.SCHEMA_VERSION - 1)
    k.anlegen("neu", "ein langes Kennwort 42", verwalter=False, durch="container")      # öffnet, kopiert und baut um
    (kopie,) = (pfad / "sicherung").glob("konten-vor-migration-*")
    rc, text = _befehl(pfad)
    assert kopie.stem in text and "Meldungen zu Konto 1" not in text
    assert _befehl(pfad, "anmeldung", "neueste")[0] == 0 and "2026-12-16" in _befehl(pfad, "anmeldung", "neueste")[1]   # nie die Kopie vor dem Umbau
    assert _befehl(pfad, "anmeldung", kopie.stem)[0] == 0
    assert _version(k.datei) == konten.SCHEMA_VERSION - 1 and [x["name"] for x in k.liste()] == ["erika", "lena"]

    _meldungen(pfad, 1, "damals")
    datei = pfad / "nutzer" / "1" / mdb.DATEI
    con = sqlite3.connect(datei)
    con.execute("ALTER TABLE regel DROP COLUMN merk")
    con.execute("PRAGMA user_version = 2")
    con.commit()
    con.close()
    mdb.oeffnen(Nutzer("1", "x", False, datei.parent)).close()
    _meldungen(pfad, 1, "heute")
    (kopie,) = (datei.parent / "sicherung").glob("meldungen-vor-migration-*")
    text = _befehl(pfad)[1]
    assert "Meldungen zu Konto 1" in text and "Konto 1 (erika): 2026-12-16, 2026-12\n" in text   # kein Stand des Depots
    assert "Meldungen" not in _befehl(pfad, "alle", kopie.stem)[1]                       # das Depot bringt seine Meldungen selbst mit
    rc, text = _befehl(pfad, "meldungen-1", kopie.stem)
    assert rc == 0 and _regeln(pfad, 1) == (["damals"], '"sicherung"') and _version(datei) == 2


def test_zurueckspielen_vor_der_ersten_naechtlichen_sicherung(tmp_path, monkeypatch):
    """Vormittags eingerichtet, nachmittags aktualisiert: sicherung/nutzer-1 gibt es noch nicht, die Kopie vor dem Umbau schon."""
    _konto(tmp_path, 1, buchungen=3)
    datei = tmp_path / "nutzer" / "1" / "depot.sqlite"
    con = db.oeffnen(datei)
    db.umbaukopie(con, 2)
    con.close()
    (kopie,) = (datei.parent / "sicherung").iterdir()
    _hart_beendet(datei)
    besitzer = []
    monkeypatch.setattr(sperre, "wie_ordner", lambda p: besitzer.append(p))
    rc, text = _befehl(tmp_path, "1", kopie.stem)
    assert rc == 0, text
    assert _buchungen(datei) == 3
    (jetzt,) = (tmp_path / "sicherung" / "nutzer-1").glob("vor-wiederherstellung-*")
    assert _buchungen(jetzt / "depot.sqlite") == 403
    assert {tmp_path / "sicherung", tmp_path / "sicherung" / "nutzer-1", jetzt} <= set(besitzer)    # jeder neue Ordner, nicht nur der unterste

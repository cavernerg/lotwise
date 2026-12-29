"""Umstellung eines Servers mit Bestand auf Depot-Stufe 3 und Konten-Stufe 7 (KI-Zugang) und weiter auf die heutige. Ausgang sind Dateien, die der Code davor
geschrieben hat (tests/stand_vor_stufe_3): 7 Buchungen, 7 Belege, offene Fragen, Korrekturen mit Rücknahme, eine außer Kraft gesetzte
Buchung, Kontobewegungen; dazu die Antwort, die der damalige Server auf GET /api/depot gab. Alles erfunden."""
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lotwise import db, konten
from lotwise.einlesen import nachpruefung, nachtragen
from lotwise.ki import zugang
from lotwise.web.app import Konfiguration, erstellen

STAND = Path(__file__).with_name("stand_vor_stufe_3")
BASIS, PW = "https://lotwise.muster.test", "erika-passwort-1"
NEU_DEPOT, NEU_KONTEN = {"ki_vorgang", "ki_ziel", "kontobuchung", "kontobuchung_verlauf"}, {"ki_einstellung", "ki_zugang", "ki_nutzung"}
# belegte Zahlen (Strich unter der Rechnung): kamen nach diesem Stand zur Antwort dazu
NEUE_FELDER = {"papiere[].region", "papiere[].offene_fragen", "papiere[].fragen_wartend", *(f"{x}.{f}"
                                              for x in ("tranchen[]", "tranchen[].abgaenge[]", "tranchen[].ertraege[]") for f in ("probe", "offene_fragen", "fragen_wartend"))}
UHR = 1798016198.0 + 20       # kurz nach dem Schreiben der Dateien: Sitzung und Einladung darin gelten noch


@pytest.fixture
def ordner(tmp_path, monkeypatch):
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))
    monkeypatch.setattr(konten, "uhr", lambda: UHR)
    monkeypatch.setattr(Konfiguration, "heute", property(lambda s: "2026-12-23"))
    o = tmp_path / "daten"
    (o / "nutzer" / "1").mkdir(parents=True)
    for datei, vorlage in ((_depot(o), "depot_stufe_2.sql"), (_konten(o), "konten_stufe_6.sql")):
        con = sqlite3.connect(datei)
        con.executescript((STAND / vorlage).read_text(encoding="utf-8"))
        con.close()
    return o


def _depot(o):
    return o / "nutzer" / "1" / "depot.sqlite"


def _konten(o):
    return o / "konten.sqlite"


def _lesen(datei, fn):
    con = sqlite3.connect(datei)
    try:
        return fn(con)
    finally:
        con.close()


def _version(datei):
    return _lesen(datei, lambda c: c.execute("PRAGMA user_version").fetchone()[0])


def _inhalt(datei):
    """Je Tabelle die Spalten und alle Zeilen, wie sie dastehen."""
    def fn(con):
        namen = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {n: ([s[1] for s in con.execute(f"PRAGMA table_info({n})")], sorted(con.execute(f"SELECT * FROM {n}").fetchall(), key=repr)) for n in namen}
    return _lesen(datei, fn)


def _alles(datei):
    """Die ganze Datei als Text: Tabellen, Regeln, Zeilen, Stufe. Sortiert: eine Kopie legt Indizes und Regeln in anderer Folge ab."""
    return _lesen(datei, lambda c: [*sorted(c.iterdump()), c.execute("PRAGMA user_version").fetchone()[0]])


def _kopien(ordner_):
    return sorted((ordner_ / "sicherung").glob("*")) if (ordner_ / "sicherung").exists() else []


def _oeffnen(o):
    konten.Konten(o, konten.Einstellungen()).liste()
    db.oeffnen(_depot(o)).close()


def _start(o):
    """Der Server startet, erika meldet sich an: (Depot, Status, Prüfliste)."""
    app = erstellen(Konfiguration.aus_umgebung({"LOTWISE_PFAD": str(o), "LOTWISE_BASIS_URL": BASIS, "LOTWISE_HOST": "127.0.0.1",
                                                "LOTWISE_PORT": "8000", "LOTWISE_VERSION": "test"}))
    with TestClient(app, base_url=BASIS) as c:
        assert c.post("/api/anmeldung/lokal", headers={"Origin": BASIS}, json={"name": "erika", "passwort": PW}).status_code == 200
        antworten = [c.get(p) for p in ("/api/depot", "/api/status", "/api/pruefliste")]
        assert [r.status_code for r in antworten] == [200, 200, 200]
        return [r.json() for r in antworten]


def test_der_ausgangsstand_hat_von_allem_etwas(ordner):
    assert (_version(_depot(ordner)), _version(_konten(ordner))) == (2, 6)
    zahl = lambda sql: _lesen(_depot(ordner), lambda c: c.execute(sql).fetchone()[0])  # noqa: E731
    assert zahl("SELECT count(*) FROM buchung") == 7 and zahl("SELECT count(*) FROM buchung WHERE aktiv = 0") == 1
    assert zahl("SELECT count(*) FROM dokument") == 7 and zahl("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'") == 2
    assert zahl("SELECT count(*) FROM korrektur") == 5 and zahl("SELECT count(*) FROM korrektur WHERE nimmt_zurueck IS NOT NULL") == 1
    assert zahl("SELECT count(*) FROM kontobewegung") == 2
    assert zahl("SELECT wert FROM einstellung WHERE schluessel = 'regeln_fassung'") == "23"


def test_vorher_entsteht_je_eine_kopie_im_alten_stand(ordner):
    vorher = _alles(_depot(ordner)), _alles(_konten(ordner))
    _oeffnen(ordner)
    (depot,), (anmeldung,) = _kopien(_depot(ordner).parent), _kopien(ordner)
    assert re.fullmatch(r"vor-migration-003-\d{8}T\d+Z\.sqlite", depot.name)
    assert re.fullmatch(r"konten-vor-migration-007-\d{8}T\d+Z\.sqlite", anmeldung.name)
    assert (_alles(depot), _alles(anmeldung)) == vorher


def test_keine_zeile_aendert_sich(ordner):
    depot, anmeldung = _inhalt(_depot(ordner)), _inhalt(_konten(ordner))
    _oeffnen(ordner)
    assert (_version(_depot(ordner)), _version(_konten(ordner))) == (4, 7) == (db.SCHEMA_VERSION, konten.SCHEMA_VERSION)
    for vorher, datei, neu in ((depot, _depot(ordner), NEU_DEPOT), (anmeldung, _konten(ordner), NEU_KONTEN)):
        nachher = _inhalt(datei)
        assert set(nachher) - set(vorher) == neu and all(nachher[t][1] == [] for t in neu)
        assert {t: nachher[t] for t in vorher} == vorher                    # dieselben Spalten, dieselben Zeilen
        assert _lesen(datei, lambda c: c.execute("PRAGMA integrity_check").fetchall()) == [("ok",)]
        assert _lesen(datei, lambda c: c.execute("PRAGMA foreign_key_check").fetchall()) == []


def _vergleiche(alt, neu, weg, neue):
    if isinstance(alt, dict) and isinstance(neu, dict):
        assert not set(alt) - set(neu), weg
        neue |= {re.sub(r"\[[^]]*\]", "[]", f"{weg}.{k}") for k in set(neu) - set(alt)}
        for k in alt:
            _vergleiche(alt[k], neu[k], f"{weg}[{k}]" if weg in ("papiere", "kurse") else f"{weg}.{k}".lstrip("."), neue)
    elif isinstance(alt, list) and isinstance(neu, list):
        assert len(alt) == len(neu), weg
        for i, (a, n) in enumerate(zip(alt, neu)):
            _vergleiche(a, n, f"{weg}[{i}]", neue)
    else:
        assert alt == neu and type(alt) is type(neu), weg


def test_der_server_antwortet_wie_vorher_und_oeffnet_keinen_ki_zugang(ordner):
    vorher = _inhalt(_depot(ordner))
    d, s, fragen = _start(ordner)
    neue = set()
    _vergleiche(json.loads((STAND / "depot_antwort.json").read_text(encoding="utf-8")), d, "", neue)
    assert neue == NEUE_FELDER
    assert s["zustand"] == "ok" and s["stoerungen"] == [] and s["pruefliste"]["offen"] == 2 and s["nachpruefung"] is None
    assert "id" in json.dumps(fragen)
    nachher = _inhalt(_depot(ordner))                                       # auch Anmelden und Ansehen ändern im Depot nichts
    assert {t: nachher[t] for t in vorher} == vorher
    k = konten.Konten(ordner, konten.Einstellungen())
    assert zugang.einstellung(k, 1)["erlaubt"] is False and zugang.liste(k, 1) == []          # zu, bis ein Nutzer ihn erlaubt


def test_neupruefung_aendert_in_einem_gesunden_bestand_nichts(ordner):
    """Fassung 24 sucht nur zweimal gebuchte Belege: Die Neuprüfung läuft einmal und ändert hier keine Zeile, die Nachbewertung auch nicht."""
    vorher = _inhalt(_depot(ordner))
    con = db.oeffnen(_depot(ordner))
    assert nachpruefung.faellig(con) and nachtragen.status(con) is None
    aus = nachpruefung.lauf(con)
    assert (aus["berichtigt"], aus["fragen_neu"]) == (0, 0) and nachpruefung.ergebnis(con) is None
    assert not nachpruefung.faellig(con) and nachtragen.status(con) is None
    db.schreibe(con, lambda c: None)
    con.close()
    nachher = _inhalt(_depot(ordner))
    assert {t for t in vorher if t != "einstellung" and vorher[t] != nachher[t]} == set()


def test_ein_zweiter_start_aendert_nichts_mehr(ordner):
    erste = _start(ordner)
    depot, anmeldung = _alles(_depot(ordner)), _inhalt(_konten(ordner))
    kopien = _kopien(_depot(ordner).parent), _kopien(ordner)
    _oeffnen(ordner)
    assert _inhalt(_konten(ordner)) == anmeldung
    assert _start(ordner) == erste
    assert _alles(_depot(ordner)) == depot
    danach = _inhalt(_konten(ordner))                                       # nur die neue Anmeldung kommt dazu
    assert {t for t in danach if danach[t] != anmeldung[t]} <= {"sitzung", "geraet", "konto", "bremse"}
    assert (_kopien(_depot(ordner).parent), _kopien(ordner)) == kopien


# --- Abbruch mitten in der Umstellung ---

ABBRUCH = "SELECT abbruch();\n"


def _mit_abbruch(quelle, ziel, nach):
    """Kopie der Umstellung, die nach `nach` Sätzen (von hinten bei negativer Zahl) abbricht."""
    saetze = db._saetze(quelle.read_text(encoding="utf-8"))
    saetze.insert(nach if nach >= 0 else len(saetze) + 1 + nach, ABBRUCH)
    ziel.parent.mkdir(exist_ok=True)
    ziel.write_text("".join(saetze), encoding="utf-8")
    return ziel


HART = """
import os, sqlite3, sys
from pathlib import Path
from lotwise import db, konten
echt = sqlite3.connect
def connect(*a, **kw):
    con = echt(*a, **kw)
    con.create_function("abbruch", 0, lambda: os._exit(9))     # wie ein gezogener Stecker: kein ROLLBACK, kein close
    return con
sqlite3.connect = connect
was, ordner, vorlage = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
if was == "depot":
    db.oeffnen(ordner / "nutzer" / "1" / "depot.sqlite", migrationen=vorlage.parent)
else:
    konten.SCHEMA = vorlage
    konten.Konten(ordner, konten.Einstellungen()).liste()
"""


@pytest.mark.parametrize("hart", [False, True])
@pytest.mark.parametrize("nach", [1, 4, -1])
@pytest.mark.parametrize("was", ["depot", "konten"])
def test_abbruch_laesst_den_alten_stand(ordner, tmp_path, monkeypatch, was, nach, hart):
    datei = _depot(ordner) if was == "depot" else _konten(ordner)
    vorher = _alles(datei)
    quelle = db.MIGRATIONEN / "003_ki_protokoll.sql" if was == "depot" else konten.SCHEMA
    vorlage = _mit_abbruch(quelle, tmp_path / "umbau" / quelle.name, nach)
    if hart:
        r = subprocess.run([sys.executable, "-c", HART, was, str(ordner), str(vorlage)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 9, r.stderr
    else:
        with pytest.raises(sqlite3.OperationalError, match="abbruch"):
            if was == "depot":
                db.oeffnen(datei, migrationen=vorlage.parent)
            else:
                with monkeypatch.context() as m:
                    m.setattr(konten, "SCHEMA", vorlage)
                    konten.Konten(ordner, konten.Einstellungen()).liste()
    assert _alles(datei) == vorher
    (kopie,) = _kopien(datei.parent)
    assert _alles(kopie) == vorher
    _oeffnen(ordner)                                                        # der nächste Start holt es nach
    assert (_version(_depot(ordner)), _version(_konten(ordner))) == (4, 7)

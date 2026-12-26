"""Sicherung der SQLite-Datenbanken und der Liste erlaubter Server: `VACUUM INTO` je Konto und für konten.sqlite, danach Integritätsprüfung.

Ablage unter <LOTWISE_PFAD>/sicherung/: nutzer-<id>/ (depot.sqlite und, falls da, meldungen.sqlite) und konten/, darin
taeglich/<name>-JJJJMMTT.sqlite (die letzten 7 je Datei) und monatlich/<name>-JJJJMM.sqlite (die ersten Sicherungen der
letzten 12 Monate). Eine Kopie zählt erst, wenn sie sich öffnen lässt, `PRAGMA integrity_check` ok meldet und (Depot) keine
Fremdschlüssel verletzt; sonst wird sie verworfen und die älteren bleiben.
meldungen-server/ enthält ebenso die Liste erlaubter eigener Server für Meldungen (meldungen-server-JJJJMMTT.json), falls es
sie gibt; eine unlesbare Liste zählt als Fehler und verdrängt keine ältere Kopie.
Belege sichert diese Datei nicht (unveränderlich, im Hostbackup). Aufruf: `python -m lotwise sicherung` (LOTWISE_PFAD, Vorgabe /daten).
Ausgabe und Log nur Anzahlen; die Kopien sind nur für den Besitzer lesbar."""
import contextlib
import datetime as dt
import json
import logging
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from lotwise.meldungen import db as meldungen_db, serverliste

log = logging.getLogger("lotwise.sicherung")
TAEGLICH, MONATLICH = 7, 12
REST_S = 3600        # Zwischendateien, die so lange unberührt liegen, stammen aus einem abgebrochenen Lauf


def _ziele(pfad: Path):
    """[(Name, Datenbankdatei, Stamm)]: jedes Konto mit Datenbank und konten.sqlite; gelöschte Konten (geloescht/) nicht;
    dazu die Liste erlaubter Server (einzige Datei ohne SQLite).
    meldungen.sqlite eines Kontos liegt im selben Ordner wie seine depot.sqlite (Stamm meldungen)."""
    ziele = []
    if (pfad / "konten.sqlite").is_file():
        ziele.append(("konten", pfad / "konten.sqlite", "konten"))
    if (pfad / serverliste.DATEI).is_file():
        ziele.append(("meldungen-server", pfad / serverliste.DATEI, "meldungen-server"))
    wurzel = pfad / "nutzer"
    for d in sorted(wurzel.iterdir()) if wurzel.is_dir() else []:
        if (d / "depot.sqlite").is_file():
            ziele.append((f"nutzer-{d.name}", d / "depot.sqlite", "depot"))
            if (d / "meldungen.sqlite").is_file():
                ziele.append((f"nutzer-{d.name}", d / "meldungen.sqlite", "meldungen"))
    return ziele


def _kopieren(quelle: Path, ziel: Path):
    ziel.unlink(missing_ok=True)
    if quelle.suffix == ".json":
        shutil.copyfile(quelle, ziel)
        return
    con = sqlite3.connect(quelle, timeout=60)
    try:
        con.execute("VACUUM INTO ?", (str(ziel),))
    finally:
        con.close()
    if quelle.name == "meldungen.sqlite":            # wird die Kopie je zurückgespielt, sendet der Melder nichts, was darin wartet
        meldungen_kennzeichnen(ziel)


def meldungen_kennzeichnen(datei: Path):
    """Diese meldungen.sqlite gilt dem Melder als zurückgespielt: Wartendes verfällt, der Grundstand wird neu gesetzt."""
    con = sqlite3.connect(datei, timeout=60)
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'einstellung'").fetchone():
            meldungen_db.setze_einstellung(con, "herkunft", "sicherung")
        con.commit()
    finally:
        con.close()


def _pruefen(datei: Path, stamm: str) -> dict:
    """Öffnet die Kopie nur lesend; gibt Zeilen je Tabelle oder wirft sqlite3.DatabaseError
    (Liste erlaubter Server: Zahl der Einträge, ValueError)."""
    if stamm == "meldungen-server":
        return {"server": len(serverliste.lesen(datei))}
    con = sqlite3.connect(f"{datei.resolve().as_uri()}?mode=ro", uri=True)
    try:
        if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise sqlite3.DatabaseError("integrity_check")
        if stamm == "depot" and con.execute("PRAGMA foreign_key_check").fetchall():
            raise sqlite3.DatabaseError("foreign_key_check")
        namen = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {n: con.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in namen}
    finally:
        con.close()


def _aufraeumen(ordner: Path, behalten: int, stamm: str, endung: str):
    for alt in sorted(ordner.glob(f"{stamm}-*{endung}"))[:-behalten]:
        alt.unlink(missing_ok=True)


def _reste_loeschen(ordner: Path):
    for rest in ordner.glob("*.tmp*"):
        if time.time() - rest.stat().st_mtime > REST_S:
            rest.unlink(missing_ok=True)


def _ordner(pfad):
    pfad.mkdir(mode=0o700, parents=True, exist_ok=True)
    pfad.chmod(0o700)
    return pfad


def _lauf(quelle: Path, start, ende, ergebnis, meldung):
    """Zeile in `lauf` des Kontos (ohne Datenstand zu erhöhen); fehlt die Tabelle, bleibt es still."""
    try:
        con = sqlite3.connect(quelle, timeout=10)
        try:
            con.execute("INSERT INTO lauf(aufgabe, start, ende, ergebnis, meldung) VALUES ('sicherung', ?, ?, ?, ?)",
                        (start, ende, ergebnis, json.dumps(meldung)))
            con.commit()
        finally:
            con.close()
    except sqlite3.Error:
        pass


def sichern(pfad, jetzt=None) -> list[dict]:
    """Alle Datenbanken sichern; je Ziel {ziel, art (Stamm), ergebnis ok|fehler, tabellen}. Wirft nie wegen eines einzelnen Ziels."""
    pfad = Path(pfad)
    jetzt = jetzt or dt.datetime.now()
    wurzel = pfad / "sicherung"
    aus = []
    for name, quelle, stamm in _ziele(pfad):
        start = jetzt.isoformat(timespec="seconds")
        endung = quelle.suffix
        tmp = wurzel / name / "taeglich" / f"{stamm}-{jetzt:%Y%m%d}.tmp"
        m = wurzel / name / "monatlich" / f"{stamm}-{jetzt:%Y%m}{endung}"
        try:
            _ordner(wurzel / name)
            taeglich, monatlich = _ordner(tmp.parent), _ordner(m.parent)
            _reste_loeschen(taeglich)
            _reste_loeschen(monatlich)
            _kopieren(quelle, tmp)
            tabellen = _pruefen(tmp, stamm)
            tmp.chmod(0o600)
            os.replace(tmp, taeglich / f"{stamm}-{jetzt:%Y%m%d}{endung}")
            if not m.exists():                          # erst daneben, dann umbenennen: unter dem Namen steht nie ein Bruchstück
                shutil.copyfile(taeglich / f"{stamm}-{jetzt:%Y%m%d}{endung}", m.with_suffix(".tmp"))
                m.with_suffix(".tmp").chmod(0o600)
                os.replace(m.with_suffix(".tmp"), m)
            _aufraeumen(taeglich, TAEGLICH, stamm, endung)
            _aufraeumen(monatlich, MONATLICH, stamm, endung)
            erg = {"ziel": name, "art": stamm, "ergebnis": "ok", "tabellen": tabellen}
            log.info("sicherung ziel=%s ergebnis=ok tabellen=%d zeilen=%d", name, len(tabellen), sum(tabellen.values()))
        except (sqlite3.Error, OSError, ValueError) as e:
            for rest in (tmp, m.with_suffix(".tmp")):
                with contextlib.suppress(OSError):
                    rest.unlink(missing_ok=True)
            erg = {"ziel": name, "art": stamm, "ergebnis": "fehler", "tabellen": {}}
            log.error("sicherung ziel=%s ergebnis=fehler klasse=%s", name, type(e).__name__)
        if stamm == "depot":
            _lauf(quelle, start, dt.datetime.now().isoformat(timespec="seconds"), erg["ergebnis"],
                  {"tabellen": erg["tabellen"]} if erg["tabellen"] else {})
        aus.append(erg)
    return aus


def befehl(argv, env=None, ausgabe=None) -> int:
    """`python -m lotwise sicherung`: 0, wenn alle Sicherungen gelungen sind (und es welche gab), sonst 1."""
    env = os.environ if env is None else env
    ausgabe = ausgabe or sys.stdout
    pfad = Path(env.get("LOTWISE_PFAD", "/daten"))
    if not pfad.is_dir():
        print("Datenpfad fehlt (LOTWISE_PFAD).", file=ausgabe)
        return 1
    erg = sichern(pfad)
    for e in erg:
        print(f"{e['ziel']}: {e['ergebnis']} ({len(e['tabellen'])} Tabellen, {sum(e['tabellen'].values())} Zeilen)", file=ausgabe)
    return 0 if erg and all(e["ergebnis"] == "ok" for e in erg) else 1

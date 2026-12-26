"""Zurück aus einer Sicherung (betrieb/sicherung.py): `python -m lotwise wiederherstellen`, bei gestopptem Dienst.

Eine Sicherung einfach an die Stelle der Datenbank zu kopieren kann sie zerstören: liegt noch eine -wal-Datei daneben (nach einem
harten Ende), wendet SQLite deren Änderungen auf die Kopie an. Dieser Befehl geht deshalb so vor:
1. Jede gewählte Sicherung wird neben die Datenbank kopiert und geprüft (integrity_check, Fremdschlüssel, Schemaversion).
2. Der jetzige Stand (Datenbank mit -wal) kommt nach sicherung/<Ziel>/vor-wiederherstellung-<Zeit>/; er lässt sich genauso zurückspielen.
3. Erst dann wird getauscht: -wal und -shm weg, geprüfte Kopie an ihren Platz.
Scheitert 1 oder 2 bei einem Ziel, ändert sich bei keinem etwas. Belegdateien sind unveränderlich und bleiben, wo sie sind; fehlen
welche, die der alte Stand kennt, nennt der Befehl ihre Zahl. Ausgabe ohne Finanzdaten.
Mit einem Konto kommt seine meldungen.sqlite desselben Stands zurück. Gibt es keine oder ist sie beschädigt, bleibt die jetzige: Die
Buchungen sind wichtiger. In beiden Fällen gilt sie dem Melder als zurückgespielt, damit nichts Altes hinausgeht."""
import contextlib
import datetime as dt
import os
import re
import shutil
import sqlite3
import sys
from pathlib import Path

from lotwise import db, konten
from lotwise.betrieb import sicherung, sperre
from lotwise.meldungen import db as meldungen_db, serverliste

NEBEN = ("-wal", "-shm", "-journal")
HILFE = """
Zurückspielen (vorher `docker compose stop`, danach `docker compose start`):
  python -m lotwise wiederherstellen <Konto> <Stand>      ein Konto, z. B. wiederherstellen 1 2026-12-16
  python -m lotwise wiederherstellen alle <Stand>         alle Konten
  python -m lotwise wiederherstellen anmeldung <Stand>    Namen, Passwörter und Rechte der Konten
  python -m lotwise wiederherstellen server <Stand>       Liste erlaubter eigener Server für Meldungen
Zurück auf die vorige Lotwise-Version: `alle` und `anmeldung` mit dem Tag vor dem Update, erst danach das ältere Image starten.
<Stand>: ein Eintrag aus der Liste oben oder `neueste`. Der jetzige Stand wird vorher kopiert."""


class Abbruch(Exception):
    pass


def _namen(pfad):
    """Kontonamen für die Anzeige; ohne lesbare konten.sqlite keine."""
    with contextlib.suppress(sqlite3.Error):
        con = sqlite3.connect(f"{(pfad / 'konten.sqlite').resolve().as_uri()}?mode=ro", uri=True)
        try:
            return {str(i): n for i, n in con.execute("SELECT id, name FROM konto")}
        finally:
            con.close()
    return {}


def _ziele(pfad) -> dict:
    """{Kennung: (Anzeige, Ordner der Sicherungen, Datenbank)}: jedes Konto und die Anmeldung."""
    namen, wurzel = _namen(pfad), pfad / "nutzer"
    aus = {}
    ordner = {d.name for d in wurzel.iterdir() if d.is_dir() and d.name.isdecimal()} if wurzel.is_dir() else set()
    for nr in sorted(ordner | set(namen), key=int):          # auch ein Konto, dessen Ordner verloren ging
        anzeige = f"Konto {nr}" + (f" ({namen[nr]})" if nr in namen else "")
        aus[nr] = (anzeige, pfad / "sicherung" / f"nutzer-{nr}", wurzel / nr / "depot.sqlite")
        if any((wurzel / nr / "sicherung").glob("meldungen-vor-*.sqlite")):     # sonst kommen sie nur mit dem Konto zurück
            aus[f"meldungen-{nr}"] = (f"Meldungen zu Konto {nr}", pfad / "sicherung" / f"nutzer-{nr}", wurzel / nr / meldungen_db.DATEI)
    aus["anmeldung"] = ("Anmeldung", pfad / "sicherung" / "konten", pfad / "konten.sqlite")
    server = ("Liste erlaubter Server", pfad / "sicherung" / "meldungen-server", pfad / serverliste.DATEI)
    return aus | ({"server": server} if server[1].is_dir() or server[2].is_file() else {})


def _tag(ziffern):
    return "-".join(x for x in (ziffern[:4], ziffern[4:6], ziffern[6:]) if x)


def _staende(ordner, datei) -> dict:
    """{Stand: Datei}, neueste zuerst: tägliche und monatliche Sicherungen, dann Kopien vor einer Wiederherstellung oder einem Update."""
    aus = {}
    for art in ("taeglich", "monatlich"):
        for p in sorted((ordner / art).glob(f"{datei.stem}-*{datei.suffix}"), reverse=True):
            if m := re.fullmatch(rf"{datei.stem}-(\d{{6}}|\d{{8}})", p.stem):
                aus[_tag(m.group(1))] = p
    for p in sorted(ordner.glob("vor-wiederherstellung-*"), reverse=True):
        if (p / datei.name).is_file():
            aus[p.name] = p / datei.name
    vor = "vor-" if datei.name == "depot.sqlite" else f"{datei.stem}-vor-"
    for p in sorted((datei.parent / "sicherung").glob(f"{vor}*.sqlite"), reverse=True):
        aus[p.stem] = p
    return aus


def _waehlen(staende, stand):
    """Name des Stands; `neueste` meint die jüngste nächtliche Sicherung, nie eine Kopie vor einem Update oder Zurückspielen."""
    return next((s for s in staende if s[0].isdigit()), None) if stand == "neueste" else stand


def _anmeldung_neuer(ziele, stand):
    """Hinweis nach `alle`: Die Anmeldung bleibt dabei stehen. Hat ein Update sie seit diesem Stand umgestellt, startet die vorige
    Version erst, wenn auch sie zurück ist."""
    _, ordner, datei = ziele["anmeldung"]
    staende = _staende(ordner, datei)
    tag = _waehlen(staende, stand)
    if tag not in staende or not datei.is_file():
        return None
    try:
        neuer = _version(datei) > _version(staende[tag])
    except sqlite3.Error:
        return None
    return ("Die Anmeldung ist noch auf dem Stand der neueren Version. Willst du zurück auf die vorige Lotwise-Version, führe auch das aus:\n"
            f"  python -m lotwise wiederherstellen anmeldung {tag}\n"
            "Starte danach das ältere Image; das jetzige würde alles wieder umstellen.\n"
            "Bleibst du bei der jetzigen Version, ist alles fertig: Starte Lotwise wieder (docker compose start).") if neuer else None


def _meldungen_zu(quelle):
    """Sicherung der Meldungen zum selben Stand wie diese Sicherung des Depots; None, wenn es keine gibt."""
    p = quelle.with_name(re.sub(r"^depot", "meldungen", quelle.name))
    return p if p != quelle and p.is_file() else None


def _version(datei) -> int:
    con = sqlite3.connect(datei)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def _version_ok(datei):
    if datei.name.startswith("meldungen-server"):
        return True
    bekannt = konten.SCHEMA_VERSION if datei.name.startswith("konten") else \
        meldungen_db.SCHEMA_VERSION if datei.name.startswith("meldungen") else max([db.SCHEMA_VERSION, *(n for n, _ in db._stufen(db.MIGRATIONEN))])
    return _version(datei) <= bekannt


def _vorbereiten(anzeige, quelle, datei) -> Path:
    """Geprüfte Kopie der Sicherung neben der Datenbank; der gewählte Stand selbst bleibt unverändert."""
    neu = datei.with_name(datei.name + ".neu")
    try:
        sperre.ordner_anlegen(datei.parent)
        sicherung._kopieren(quelle, neu)
        if not sicherung._pruefen(neu, datei.stem):
            raise ValueError("leer")                         # Bruchstück einer abgebrochenen Kopie: eine Datenbank ohne Tabellen
        if not _version_ok(neu):
            raise Abbruch(f"{anzeige}: Die Sicherung ist neuer als dieses Lotwise. Starte zuerst die neuere Version.")
        if datei.name == meldungen_db.DATEI:
            sicherung.meldungen_kennzeichnen(neu)
        neu.chmod(0o600)
        sperre.wie_ordner(neu)
    except (sqlite3.Error, OSError, ValueError) as e:
        grund = "ist beschädigt" if isinstance(e, (ValueError, sqlite3.DatabaseError)) and not isinstance(e, sqlite3.OperationalError) else \
            f"lässt sich nicht kopieren ({type(e).__name__}; Speicher voll?)"
        raise Abbruch(f"{anzeige}: Die Sicherung {grund}. Wähle einen anderen Stand.") from None
    return neu


def _meldungen_vorbereiten(anzeige, quelle, mdatei):
    """(geprüfte Kopie neben der jetzigen Datenbank der Meldungen oder None, Hinweis oder None)."""
    m = _meldungen_zu(quelle)
    if m is None:
        return None, f"{anzeige}: Dieser Stand enthält keine Meldungen; Empfänger und Regeln bleiben, wie sie sind." if mdatei.is_file() else None
    try:
        return _vorbereiten(anzeige, m, mdatei), None
    except Abbruch:
        mdatei.with_name(mdatei.name + ".neu").unlink(missing_ok=True)
        return None, f"{anzeige}: Die Sicherung der Meldungen ist nicht lesbar; Empfänger und Regeln bleiben, wie sie sind."


def _kopie_des_jetzigen(ordner, datei, zeit):
    """Datenbank und -wal, wie sie daliegen (auch wenn sie beschädigt sind), beim Depot auch die der Meldungen; None ohne Datenbank."""
    if not datei.is_file():
        return None
    dateien = [datei] + ([datei.with_name(meldungen_db.DATEI)] if datei.name == "depot.sqlite" else [])
    ziel = ordner / f"vor-wiederherstellung-{zeit}"
    sperre.ordner_anlegen(ziel)                              # vor der ersten nächtlichen Sicherung fehlt auch der Ordner darüber
    for quelle in [d.with_name(d.name + e) for d in dateien for e in ("", "-wal")]:
        if quelle.is_file():
            shutil.copyfile(quelle, ziel / quelle.name)
            (ziel / quelle.name).chmod(0o600)
            sperre.wie_ordner(ziel / quelle.name)
    return ziel.name


def _anpassen(neu, datei):
    """Depot: datenstand über den jetzigen heben, sonst passte später ein ETag des verworfenen Stands wieder. Anmeldung: keine
    Sitzung, keinen Einmal-Link, keinen Zugangsschlüssel für KI-Programme und keine Bestätigung von Bedingungen aus der Sicherung
    wieder gültig machen."""
    if datei.name in (serverliste.DATEI, meldungen_db.DATEI):
        return
    con = sqlite3.connect(neu, isolation_level=None)
    try:
        if datei.name != "depot.sqlite":
            con.execute("DELETE FROM sitzung")
            con.execute("DELETE FROM einladung")
            if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'ki_zugang'").fetchone():    # fehlt in älteren Sicherungen
                con.execute("UPDATE ki_zugang SET widerrufen = unixepoch() WHERE widerrufen IS NULL")
            if con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'zustimmung'").fetchone():     # fehlt in älteren
                con.execute("DELETE FROM zustimmung")
            return
        lesen = "SELECT CAST(wert AS INTEGER) FROM einstellung WHERE schluessel = 'datenstand'"
        stand = con.execute(lesen).fetchone()[0]
        try:
            alt = sqlite3.connect(datei) if datei.is_file() else None
            jetzt = alt.execute(lesen).fetchone()[0] if alt else stand
        except (sqlite3.Error, TypeError):
            jetzt = stand + 1_000_000                        # nicht lesbar: mit großem Abstand
        finally:
            if alt:
                alt.close()
        con.execute("UPDATE einstellung SET wert = ? WHERE schluessel = 'datenstand'", (str(max(stand, jetzt) + 1),))
    finally:
        con.close()


def _tauschen(neu, datei):
    for endung in NEBEN:                                     # zuerst: ein altes -wal darf nie neben der neuen Datenbank liegen
        datei.with_name(datei.name + endung).unlink(missing_ok=True)
    os.replace(neu, datei)


def _meldungen_tauschen(anzeige, mdatei, neu, hinweis):
    """Vor dem Tausch des Depots: Kein Augenblick, in dem zum alten Depot noch wartende Meldungen des neuen gehören."""
    if neu:
        _tauschen(neu, mdatei)
    elif mdatei.is_file():
        try:
            sicherung.meldungen_kennzeichnen(mdatei)
        except sqlite3.Error as e:
            return f"{anzeige}: Die Datenbank der Meldungen ist nicht lesbar ({type(e).__name__}); lösche {mdatei.name} oder wähle einen Stand mit Meldungen."
    return hinweis


def _fehlende_belege(datei) -> int:
    con = sqlite3.connect(datei)
    try:
        return sum(not (datei.parent / "belege" / p).is_file() for (p,) in con.execute("SELECT pfad FROM dokument"))
    finally:
        con.close()


def zurueckspielen(auswahl, zeit=None) -> list[str]:
    """auswahl: [(Anzeige, Ordner, Datenbank, Stand, Sicherungsdatei)]. Gibt die Meldungen; wirft Abbruch, bevor etwas getauscht ist."""
    zeit = zeit or f"{dt.datetime.now(dt.UTC):%Y%m%dT%H%M%S%fZ}"
    bereit, meldungen, dabei = [], [], {}
    try:
        for anzeige, ordner, datei, stand, quelle in auswahl:
            bereit.append(datei.with_name(datei.name + ".neu"))
            _vorbereiten(anzeige, quelle, datei)
            if datei.name == "depot.sqlite":
                dabei[datei] = _meldungen_vorbereiten(anzeige, quelle, datei.with_name(meldungen_db.DATEI))
        kopien = []
        for (anzeige, ordner, datei, _, _), neu in zip(auswahl, bereit):
            try:
                kopien.append(_kopie_des_jetzigen(ordner, datei, zeit))
                _anpassen(neu, datei)
            except (sqlite3.Error, OSError) as e:
                raise Abbruch(f"{anzeige}: Der jetzige Stand lässt sich nicht kopieren ({type(e).__name__}; Speicher voll?).") from None
    except Abbruch:
        for neu in bereit + [m for m, _ in dabei.values() if m]:
            neu.unlink(missing_ok=True)
        raise
    for (anzeige, _, datei, stand, _), neu, kopie in zip(auswahl, bereit, kopien):
        hinweis = _meldungen_tauschen(anzeige, datei.with_name(meldungen_db.DATEI), *dabei[datei]) if datei in dabei else None
        _tauschen(neu, datei)
        meldungen.append(f"{anzeige}: Stand {stand} zurückgespielt." + (f" Der bisherige Stand liegt als {kopie} bereit." if kopie else ""))
        if hinweis:
            meldungen.append(hinweis)
        if datei.name == "depot.sqlite" and (n := _fehlende_belege(datei)):
            meldungen.append(f"{anzeige}: Zu {n} {'Beleg' if n == 1 else 'Belegen'} dieses Stands fehlt die Datei; "
                             "die Buchungen sind trotzdem da. Lade die PDF-Dateien noch einmal hoch, um sie wieder abzulegen.")
    return meldungen


def _uebersicht(ziele, ausgabe):
    for kennung, (anzeige, ordner, datei) in ziele.items():
        staende = _staende(ordner, datei)
        print(f"{anzeige}: " + (", ".join(staende) if staende else "keine Sicherung"), file=ausgabe)
    print(HILFE, file=ausgabe)


def befehl(argv, env=None, ausgabe=None) -> int:
    env, ausgabe = os.environ if env is None else env, ausgabe or sys.stdout
    pfad = Path(env.get("LOTWISE_PFAD", "/daten"))
    if not pfad.is_dir():
        print("Datenpfad fehlt (LOTWISE_PFAD).", file=ausgabe)
        return 1
    ziele = _ziele(pfad)
    if len(argv) != 2:
        _uebersicht(ziele, ausgabe)
        return 0 if not argv else 2
    wer, stand = argv[0], re.sub(r"^(\d{4})(\d{2})(\d{2})?$", lambda m: _tag(m.group(0)), argv[1])
    if wer != "alle" and wer not in ziele:
        print(f"Ein Konto „{wer}“ gibt es nicht. `python -m lotwise wiederherstellen` zeigt alle.", file=ausgabe)
        return 1
    auswahl, ohne = [], []
    for kennung in [k for k in ziele if k != "anmeldung" and not k.startswith("meldungen-")] if wer == "alle" else [wer]:
        anzeige, ordner, datei = ziele[kennung]
        staende = _staende(ordner, datei)
        gewaehlt = _waehlen(staende, stand)
        if gewaehlt in staende:
            auswahl.append((anzeige, ordner, datei, gewaehlt, staende[gewaehlt]))
        else:
            ohne.append(f"{anzeige}: keine Sicherung mit dem Stand {stand}, nichts geändert.")
    print("\n".join(ohne), end="\n" if ohne else "", file=ausgabe)
    if not auswahl:
        return 1
    try:
        with sperre.nehmen(pfad):
            print("\n".join(zurueckspielen(auswahl)), file=ausgabe)
    except sperre.Belegt:
        print("Lotwise läuft noch. Halte es zuerst an (docker compose stop) und versuche es dann noch einmal.", file=ausgabe)
        return 1
    except Abbruch as e:
        print(f"{e} Nichts geändert.", file=ausgabe)
        return 1
    if wer == "alle" and (hinweis := _anmeldung_neuer(ziele, stand)):
        print(hinweis, file=ausgabe)
        return 0
    print("Fertig. Starte Lotwise wieder (docker compose start).", file=ausgabe)
    return 0

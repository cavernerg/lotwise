"""SQLite: Öffnen, Migrationen, ein Schreibweg mit datenstand und Nachbewertung.

Genau eine Verbindung je Thread bzw. Anfrage: eine Verbindung hat genau eine offene Transaktion, zwei Fäden auf derselben
Verbindung würden sich gegenseitig in die Transaktion schreiben. Mehrere Verbindungen auf dieselbe Datei sind richtig
(WAL, BEGIN IMMEDIATE, busy_timeout)."""
import contextlib
import datetime
import importlib.util
import json
import re
import sqlite3
import time
from pathlib import Path

from lotwise.betrieb import sperre

SCHEMA = Path(__file__).with_name("schema.sql")
MIGRATIONEN = Path(__file__).with_name("migrationen")
REST_S = 3600        # Zwischendateien von Kopien, die so lange unberührt liegen, stammen aus einem hart beendeten Lauf
SCHEMA_VERSION = 4

# Funktionen fn(con), die nach jedem Schreibvorgang in derselben Transaktion laufen (Abgleich, Prüfpunkte).
# Ein Fehler darin rollt den ganzen Schreibvorgang zurück und wird weitergereicht.
NACHBEWERTUNG = []


class NeuereDatenbank(Exception):
    """Die Datei hat ein neueres Schema als dieser Code (nach dem Rückschritt auf ein älteres Image): nie öffnen, nie schreiben."""

    def __init__(self, version, bekannt):
        super().__init__(f"Datenbank ist neuer als diese Lotwise-Version (Schema {version}, bekannt bis {bekannt}): Lotwise aktualisieren")


class NichtGeoeffnet(Exception):
    """Das erste Öffnen seit dem Start (mit dem Umbau nach einem Update) ist gescheitert; klasse: Fehlerklasse, ohne Werte."""

    def __init__(self, klasse):
        super().__init__(f"Datenbank laesst sich nicht oeffnen oder umstellen ({klasse})")
        self.klasse = klasse


class Verbindung(sqlite3.Connection):
    """Verbindung aus oeffnen(). beim_schreiben: optional fn(con) -> fn(con) | None, gerufen vor dem Inhalt jedes äußeren
    Schreibvorgangs; die zurückgegebene Funktion läuft nach Inhalt und Nachbewertung in derselben Transaktion. Gesetzt nur von
    der Web-Schicht (lotwise.web.app.schreibend). vorgemerkt: wie oft auf dieser Verbindung wartende Belege vorgemerkt wurden
    (einlesen.annahme); danach entscheidet die Web-Schicht, ob sie den Nachlauf anstößt."""
    beim_schreiben = None
    vorgemerkt = 0
    probe = False             # Probelauf (probe): alles wird gerechnet und am Ende verworfen
    nur_vormerken = None      # KI-Zugang: Datenstand am Anfang des Aufrufs; wartende Belege laufen dann nie im Aufruf selbst (einlesen.annahme)
    zugang = None             # KI-Zugang: Nummer des Schlüssels, der hier schreibt
    upload = False            # gerade lädt der Nutzer etwas hoch, oder der Nachlauf dazu läuft (einlesen.von_selbst.merken)
    im_vorgang = False        # im Probelauf: gerade innerhalb eines äußeren Schreibvorgangs
    lesestand = None          # Zwischenstand eines Lese-Abschnitts (lotwise.lesestand), sonst None


def _haken_laden():
    """Die Haken hängt lotwise.einlesen beim Import an. Damit jeder Schreibvorgang sie hat, auch auf der Kommandozeile, im
    Zeitplan oder in einem Skript ohne Web-Routen, wird das Paket vor dem ersten Schreiben einmal geladen."""
    if not NACHBEWERTUNG:
        import lotwise.einlesen  # noqa: F401  (hängt Abgleich, Kontoumsätze, Selbstkontrolle und Splitprüfung an)


def _stufen(ordner):
    if not ordner or not Path(ordner).is_dir():
        return []
    return sorted((int(m.group(1)), p) for p in Path(ordner).iterdir()
                  if (m := re.match(r"(\d{3})_.+\.(sql|py)$", p.name)))


def oeffnen(pfad, migrationen=MIGRATIONEN) -> sqlite3.Connection:
    """Verbindung mit PRAGMAs; neue Datei bekommt das Schema, ältere die fehlenden Stufen (vorher VACUUM INTO).
    Jede Stufe läuft mit foreign_keys=OFF in einer eigenen Transaktion und endet mit foreign_key_check;
    nach einem Fehlschlag lässt sich der Start mit reparierter Stufe wiederholen. Eine Verbindung je Thread/Anfrage.
    Eine Datei mit neuerem Schema bleibt unberührt: NeuereDatenbank."""
    pfad = Path(pfad)
    con = sqlite3.connect(pfad, isolation_level=None, check_same_thread=False, factory=Verbindung)
    stufen = _stufen(migrationen)
    version, bekannt = con.execute("PRAGMA user_version").fetchone()[0], max([SCHEMA_VERSION, *(n for n, _ in stufen)])
    if version > bekannt:
        con.close()
        raise NeuereDatenbank(version, bekannt)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("PRAGMA recursive_triggers=ON")   # sonst umgeht INSERT OR REPLACE die Lösch-Sperren
    if not con.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
        con.executescript("BEGIN;" + SCHEMA.read_text(encoding="utf-8") + ";COMMIT;")
    version = con.execute("PRAGMA user_version").fetchone()[0]
    offen = [(n, p) for n, p in stufen if n > version]
    if offen:
        try:
            umbaukopie(con, offen[0][0])
        except BaseException:
            con.close()
            raise
        con.execute("PRAGMA busy_timeout=60000")   # baut gerade ein anderer Prozess um, auf ihn warten
    for nr, datei in offen:
        con.execute("PRAGMA foreign_keys=OFF")   # wirkt nur außerhalb einer Transaktion
        # Umbau einer Tabelle (neu anlegen, kopieren, alte löschen, umbenennen): Trigger anderer Tabellen, die sie nennen,
        # bleiben beim Umbenennen unangetastet und gelten danach für die neue Tabelle
        con.execute("PRAGMA legacy_alter_table=ON")
        con.execute("BEGIN IMMEDIATE")
        try:
            erledigt = con.execute("PRAGMA user_version").fetchone()[0] >= nr   # ein anderer Prozess war schneller
            if erledigt:
                pass
            elif datei.suffix == ".sql":
                for satz in _saetze(datei.read_text(encoding="utf-8")):
                    con.execute(satz)
            else:
                spec = importlib.util.spec_from_file_location(datei.stem, datei)
                modul = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(modul)
                modul.migriere(con)
            if con.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("Fremdschlüssel nach der Migration verletzt")
            if not erledigt:
                con.execute(f"PRAGMA user_version = {nr}")
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            con.close()
            raise
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA legacy_alter_table=OFF")
    if offen:
        con.execute("PRAGMA busy_timeout=5000")
    return con


def umbaukopie(con, stufe, stamm=""):
    """Kopie vor dem Umbau auf Schemastufe `stufe` nach sicherung/<stamm>vor-migration-<Stufe>-<Zeit>.sqlite daneben. Scheitert die
    Stufe bei jedem Öffnen, bleiben die erste und die letzte Kopie. Bricht die Kopie ab, bleibt keine Datei zurück."""
    ordner = Path(con.execute("PRAGMA database_list").fetchone()[2]).parent / "sicherung"
    sperre.ordner_anlegen(ordner)
    name = f"{stamm}vor-migration-{stufe:03d}"
    for p in list(ordner.glob(f"{name}-*")):         # Bruchstücke: leere Dateien und die eines hart beendeten Laufs (.tmp)
        with contextlib.suppress(FileNotFoundError):  # die Datei eines anderen Öffners, inzwischen umbenannt
            st = p.stat()
            if not st.st_size if p.suffix == ".sqlite" else time.time() - st.st_mtime > REST_S:
                p.unlink()
    zeit = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    _kopie(con, ordner / f"{name}-{zeit}.tmp", ordner / f"{name}-{zeit}.sqlite")    # eigene Zwischendatei: zwei Öffner stören sich nicht
    for alt in sorted(ordner.glob(f"{name}-*.sqlite"))[1:-1]:
        alt.unlink(missing_ok=True)


def _kopie(con, tmp, ziel):
    """VACUUM INTO unter einem Zwischennamen; erst fertig bekommt die Kopie den Namen, der zählt."""
    try:
        con.execute("VACUUM INTO ?", (str(tmp),))
        tmp.chmod(0o600)
        sperre.wie_ordner(tmp)
        tmp.replace(ziel)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def sicherungskopie(con, name, behalten=2):
    """Kopie der Datenbank nach sicherung/<name>-<Zeit>.sqlite daneben (VACUUM INTO: ein fester Stand, ohne Schreibsperre). Von
    Namen, die sich nur in den Ziffern am Ende unterscheiden, bleiben zusammen die letzten `behalten`. Bricht die Kopie ab, bleibt keine
    Datei zurück: erst fertig bekommt sie den Namen, der zählt."""
    ordner = Path(con.execute("PRAGMA database_list").fetchone()[2]).parent / "sicherung"
    sperre.ordner_anlegen(ordner)
    stamm = name.rstrip("-0123456789")
    zeit, tmp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%S%fZ"), ordner / f"{stamm}.tmp"
    tmp.unlink(missing_ok=True)                      # Rest eines hart beendeten Laufs
    _kopie(con, tmp, ordner / f"{name}-{zeit}.sqlite")
    for alt in sorted(ordner.glob(f"{stamm}-*.sqlite"))[:-behalten]:
        alt.unlink(missing_ok=True)


def _saetze(sql):
    # executescript würde COMMIT erzwingen; deshalb Satz für Satz in der eigenen Transaktion
    rest, saetze = "", []
    for zeile in sql.splitlines(keepends=True):
        rest += zeile
        if sqlite3.complete_statement(rest):
            saetze.append(rest)
            rest = ""
    return saetze + ([rest] if rest.strip() else [])


def schreibe(con, fn):
    """fn(con) in einer Transaktion, datenstand+1, dann NACHBEWERTUNG; alles oder nichts.
    Verschachtelt (schon in einer Transaktion): nur ein SAVEPOINT, gezählt und nachbewertet wird außen."""
    if in_schreibvorgang(con):
        con.execute("SAVEPOINT schreibe")
        try:
            ergebnis = fn(con)
        except BaseException:
            con.execute("ROLLBACK TO schreibe")
            con.execute("RELEASE schreibe")
            raise
        con.execute("RELEASE schreibe")
        return ergebnis
    _haken_laden()
    probe = getattr(con, "probe", False)
    con.execute("SAVEPOINT vorgang" if probe else "BEGIN IMMEDIATE")
    if probe:
        con.im_vorgang = True
    try:
        danach = con.beim_schreiben(con) if getattr(con, "beim_schreiben", None) else None
        ergebnis = fn(con)
        con.execute("UPDATE einstellung SET wert = CAST(wert AS INTEGER) + 1 WHERE schluessel = 'datenstand'")
        for haken in NACHBEWERTUNG:
            haken(con)
        if danach:
            danach(con)
        con.execute("RELEASE vorgang" if probe else "COMMIT")
    except BaseException:
        if probe:
            con.execute("ROLLBACK TO vorgang")
            con.execute("RELEASE vorgang")
        else:
            con.execute("ROLLBACK")
        raise
    finally:
        if probe:
            con.im_vorgang = False
    return ergebnis


def in_schreibvorgang(con) -> bool:
    """Läuft auf dieser Verbindung schon ein Schreibvorgang (dann nur noch ein SAVEPOINT)? Der Rahmen eines Probelaufs zählt nicht."""
    return con.in_transaction and not (getattr(con, "probe", False) and not con.im_vorgang)


@contextlib.contextmanager
def probe(con):
    """Probelauf: jeder Schreibvorgang darin läuft ganz (Prüfungen, Nachbewertung, Datenstand) und sieht die vorigen; am Ende
    wird alles verworfen, auch die Vormerkung für den Nachlauf. Nichts davon sieht je eine andere Verbindung. Nicht um Wege
    legen, die selbst BEGIN rufen oder Dateien schreiben."""
    _haken_laden()
    vorgemerkt = con.vorgemerkt
    con.execute("BEGIN IMMEDIATE")
    con.probe = True
    try:
        yield
    finally:
        con.probe = con.im_vorgang = False
        con.vorgemerkt = vorgemerkt
        con.execute("ROLLBACK")


def datenstand(con) -> int:
    return int(con.execute("SELECT wert FROM einstellung WHERE schluessel = 'datenstand'").fetchone()[0])


def einstellung(con, schluessel, standard=None):
    r = con.execute("SELECT wert FROM einstellung WHERE schluessel = ?", (schluessel,)).fetchone()
    return standard if r is None else json.loads(r[0])

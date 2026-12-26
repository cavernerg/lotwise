"""meldungen.sqlite je Konto: Öffnen, Stufen nur vorwärts, eigene Sperre, Schreiben ohne Datenstand, Aufräumen.

Eine Verbindung je Thread bzw. Anfrage (wie lotwise/db.py). Geschrieben wird nur über schreibe(con, fn) unter
`with sperre(app, nutzer):`; nie unter der Schreibsperre der depot.sqlite, nie mit deren Datenstand."""
import datetime as dt
import importlib.util
import json
import sqlite3
import threading
from pathlib import Path

from lotwise import db as depot_db
from lotwise.kern.buchen import NichtGefunden

DATEI = "meldungen.sqlite"
SCHEMA = Path(__file__).with_name("schema.sql")
MIGRATIONEN = Path(__file__).with_name("migrationen")
SCHEMA_VERSION = 3
AUFBEWAHRUNG_TAGE = 400
# Einstellungen je Konto, die der Nutzer sieht (Ruhezeit, Sammelfenster in Minuten, Höchstzahl je Tag und Meldeweg, alles aus,
# Kurse tagsüber)
VORGABEN = {"ruhe_von": "22:00", "ruhe_bis": "07:00", "sammel_min": 5, "max_tag": 10, "aus": False, "kurse_tag": False}
KURSE_TAG_ABWEICHEND = "kurse_tag_abweichend"           # Betriebswert von kurse/tag/lauf.py: ungewöhnliche Kurse von heute
_sperren_sperre = threading.Lock()


def jetzt_utc(zeit=None) -> str:
    """Zeitpunkt (Sekunden seit 1970 oder datetime) als Text in UTC mit Z."""
    if zeit is None:
        zeit = dt.datetime.now(dt.UTC)
    elif not isinstance(zeit, dt.datetime):
        zeit = dt.datetime.fromtimestamp(zeit, dt.UTC)
    return zeit.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def zeit_aus(text) -> dt.datetime:
    return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.UTC)


def oeffnen(nutzer) -> sqlite3.Connection:
    """Verbindung zu nutzer.ordner/meldungen.sqlite; neue Datei bekommt das Schema, ältere die fehlenden Stufen (vorher eine
    Kopie nach sicherung/meldungen-vor-migration-…). Fehlt der
    Konto-Ordner (Konto gelöscht), entsteht nichts: NichtGefunden. Eine Datei mit neuerem Schema bleibt unberührt: NeuereDatenbank."""
    if not Path(nutzer.ordner).is_dir():
        raise NichtGefunden("Konto nicht gefunden.")
    con = sqlite3.connect(Path(nutzer.ordner) / DATEI, isolation_level=None, check_same_thread=False)
    try:
        version, bekannt = con.execute("PRAGMA user_version").fetchone()[0], max([SCHEMA_VERSION, *(n for n, _ in depot_db._stufen(MIGRATIONEN))])
        if version > bekannt:
            raise depot_db.NeuereDatenbank(version, bekannt)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=5000")
        if not con.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
            con.execute("BEGIN IMMEDIATE")
            if not con.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:   # zwei Fäden zugleich beim ersten Mal
                for satz in depot_db._saetze(SCHEMA.read_text(encoding="utf-8")):
                    con.execute(satz)
                con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            con.execute("COMMIT")
        version = con.execute("PRAGMA user_version").fetchone()[0]
        offen = [(nr, datei) for nr, datei in depot_db._stufen(MIGRATIONEN) if nr > version]
        if offen:
            depot_db.umbaukopie(con, offen[0][0], "meldungen-")
        for nr, datei in offen:
            con.execute("BEGIN IMMEDIATE")
            try:
                if con.execute("PRAGMA user_version").fetchone()[0] < nr:
                    if datei.suffix == ".sql":
                        for satz in depot_db._saetze(datei.read_text(encoding="utf-8")):
                            con.execute(satz)
                    else:
                        spec = importlib.util.spec_from_file_location(datei.stem, datei)
                        modul = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(modul)
                        modul.migriere(con)
                    con.execute(f"PRAGMA user_version = {nr}")
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
    except BaseException:
        con.close()
        raise
    return con


def sperre(app, nutzer) -> threading.Lock:
    """Eigene Sperre je Konto für meldungen.sqlite; nie die Schreibsperre der depot.sqlite."""
    with _sperren_sperre:
        sperren = getattr(app.state, "meldungen_sperren", None)
        if sperren is None:
            sperren = app.state.meldungen_sperren = {}
        return sperren.setdefault(nutzer.id, threading.Lock())


def schreibe(con, fn):
    """fn(con) in einer Transaktion; alles oder nichts. Kein Datenstand, keine Nachbewertung."""
    if con.in_transaction:
        return fn(con)
    con.execute("BEGIN IMMEDIATE")
    try:
        ergebnis = fn(con)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return ergebnis


def wert(con, schluessel, standard=None):
    r = con.execute("SELECT wert FROM einstellung WHERE schluessel = ?", (schluessel,)).fetchone()
    return standard if r is None else json.loads(r[0])


def setze_einstellung(con, schluessel, w):
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?) ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert",
                (schluessel, json.dumps(w)))


def kurse_tag_vergessen(con):
    """Kurse tagsüber eines zurückgespielten Stands. quellplatz bleibt: Er spart die Suche und gilt ohnehin nur eine Woche."""
    con.execute("DELETE FROM kurs_tag")
    con.execute("DELETE FROM einstellung WHERE schluessel = ?", (KURSE_TAG_ABWEICHEND,))


def einstellungen(con) -> dict:
    gespeichert = {r[0]: json.loads(r[1]) for r in con.execute("SELECT schluessel, wert FROM einstellung")}
    return {k: gespeichert.get(k, v) for k, v in VORGABEN.items()}


def anlass(con, regel_id, schluessel, fakten, erstellt, zustand="wartet", art=None, gruppe=None):
    """Eine Zeile in ausgang; gibt die ID oder None, wenn es den Anlass dieser Regel schon gibt (scheitert still).
    art und gruppe kommen ohne Angabe aus der Regel (der Verlauf behält sie, auch wenn die Regel gelöscht wird)."""
    if art is None or gruppe is None:
        r = con.execute("SELECT art, gruppe FROM regel WHERE id = ?", (regel_id,)).fetchone()
        art, gruppe = art or r["art"], gruppe or r["gruppe"]
    cur = con.execute("INSERT OR IGNORE INTO ausgang(regel_id, art, gruppe, anlass, fakten, erstellt, zustand) VALUES (?,?,?,?,?,?,?)",
                      (regel_id, art, gruppe, schluessel, json.dumps(fakten, ensure_ascii=False, sort_keys=True), erstellt, zustand))
    return cur.lastrowid if cur.rowcount else None


def verfallen(con, grund, wo="1", werte=()):
    """Offene Zustellungen (noch in keiner Sendung oder in einer, die wartet) beenden: Sie gehen nie mehr hinaus und stehen im
    Verlauf mit dem Grund (Fehlerklasse) an einer Sendung ohne Versuch. wo: Bedingung über z (zustellung), a (ausgang)."""
    offen = con.execute(f"""SELECT z.ausgang_id, z.weg_id, z.sendung_id FROM zustellung z JOIN ausgang a ON a.id = z.ausgang_id
                            LEFT JOIN sendung s ON s.id = z.sendung_id
                            WHERE (z.sendung_id IS NULL OR s.zustand = 'wartet') AND ({wo})""", werte).fetchall()
    neu = {}
    for aid, weg, _ in offen:
        if weg not in neu:
            neu[weg] = con.execute("INSERT INTO sendung(weg_id, zustand, erstellt, fehlerklasse) VALUES (?, 'fehler', "
                                   "(SELECT erstellt FROM ausgang WHERE id = ?), ?)", (weg, aid, grund)).lastrowid
        con.execute("UPDATE zustellung SET sendung_id = ? WHERE ausgang_id = ? AND weg_id = ?", (neu[weg], aid, weg))
    for sid in {o[2] for o in offen if o[2] is not None}:
        con.execute("DELETE FROM sendung WHERE id = ? AND NOT EXISTS (SELECT 1 FROM zustellung WHERE sendung_id = ?)", (sid, sid))
    for aid in {o[0] for o in offen}:                  # an keinen Meldeweg gegangen: ausgelassen; was in der App stehen soll, bleibt dort neu
        con.execute("""UPDATE ausgang SET zustand = 'ausgelassen' WHERE id = ? AND art != 'von_selbst' AND NOT EXISTS
                        (SELECT 1 FROM zustellung z LEFT JOIN sendung s ON s.id = z.sendung_id WHERE z.ausgang_id = ausgang.id
                         AND (s.id IS NULL OR s.versuche > 0 OR s.zustand != 'fehler'))""", (aid,))


def abgestelltes_verfallen(con):
    """Nach jedem Abstellen, in derselben Transaktion: „Alle Meldungen aus“, Meldeweg aus, Regel pausiert oder gelöscht (die
    Meldung über einen ungewöhnlichen Kurs gehört zu allen Kursregeln des Papiers: erst, wenn keine mehr läuft; ebenso, was von
    selbst geschah, zu den Regeln für eingetragene Belege). Was
    dafür wartet, verfällt und kommt nach dem Einschalten nicht nach. Eine Sendung, die gerade hinausgeht, wird bei „Alle
    Meldungen aus“ und „Meldeweg aus“ so markiert, dass ihr kein neuer Versuch folgt."""
    aus = bool(einstellungen(con)["aus"])
    con.execute("UPDATE sendung SET fehlerklasse = 'Abgestellt' WHERE zustand = 'sendet' AND "
                "(? OR weg_id IN (SELECT id FROM meldeweg WHERE aktiv = 0))", (aus,))
    verfallen(con, "Abgestellt", """? OR z.weg_id IN (SELECT id FROM meldeweg WHERE aktiv = 0)
              OR (a.regel_id IS NULL AND NOT (a.art = 'kurs_ungewoehnlich' AND EXISTS (SELECT 1 FROM regel g WHERE g.gruppe = 'kurs'
                  AND g.zustand != 'pausiert' AND a.anlass LIKE 'ungewoehnlich:' || g.ziel_id || ':%'))
                  AND NOT (a.art = 'von_selbst' AND EXISTS (SELECT 1 FROM regel g WHERE g.art = 'beleg_gebucht' AND g.zustand != 'pausiert')))
              OR a.regel_id IN (SELECT id FROM regel WHERE zustand = 'pausiert')""", (aus,))


REGEL_GELOESCHT = "regel_geloescht"      # Einstellung: die zuletzt gelöschte Regel, für „Rückgängig“


def regel_loeschen(con, rid):
    """Regel löschen und bis zum nächsten Löschen oder Aufräumen merken: Zeile, Empfänger und ihre Einträge im Verlauf (die
    bleiben, verlieren aber den Bezug)."""
    zeile = dict(con.execute("SELECT * FROM regel WHERE id = ?", (rid,)).fetchone())
    setze_einstellung(con, REGEL_GELOESCHT, {
        "regel": zeile, "wege": [r[0] for r in con.execute("SELECT weg_id FROM regel_weg WHERE regel_id = ?", (rid,))],
        "ausgang": [r[0] for r in con.execute("SELECT id FROM ausgang WHERE regel_id = ?", (rid,))]})
    con.execute("DELETE FROM regel WHERE id = ?", (rid,))


def regel_wieder(con, rid):
    """Die zuletzt gelöschte Regel zurückholen, wenn es `rid` war; gibt ihre Nummer (eine neue, falls die alte vergeben ist) oder
    None. Was beim Löschen noch auf den Versand wartete, bleibt verfallen."""
    g = wert(con, REGEL_GELOESCHT)
    if g is None or g["regel"]["id"] != rid:
        return None
    z = g["regel"]
    if con.execute("SELECT 1 FROM regel WHERE id = ?", (rid,)).fetchone():
        z = {**z, "id": None}
    neu = con.execute(f"INSERT INTO regel({', '.join(z)}) VALUES ({', '.join('?' * len(z))})", tuple(z.values())).lastrowid
    con.executemany("INSERT INTO regel_weg(regel_id, weg_id) SELECT ?, id FROM meldeweg WHERE id = ?", [(neu, w) for w in g["wege"]])
    con.executemany("UPDATE ausgang SET regel_id = ? WHERE id = ? AND regel_id IS NULL", [(neu, a) for a in g["ausgang"]])
    con.execute("DELETE FROM einstellung WHERE schluessel = ?", (REGEL_GELOESCHT,))
    return neu


def aufraeumen(con, heute: dt.date):
    """Verlauf und Sendungen älter als AUFBEWAHRUNG_TAGE löschen; Grundstand bleibt (sonst wäre Altbestand wieder neu).
    Gemeldete Belege werden zu Grundstand ohne Inhalt: eine Neuprüfung kann einen alten Beleg jederzeit neu buchen. Ebenso
    Jahrestage: der Kauf bleibt offen."""
    con.execute("DELETE FROM einstellung WHERE schluessel = ?", (REGEL_GELOESCHT,))
    grenze = jetzt_utc(dt.datetime.combine(heute - dt.timedelta(days=AUFBEWAHRUNG_TAGE), dt.time(), dt.UTC))
    belege = "erstellt < ? AND zustand != 'grundstand' AND (anlass LIKE 'dokument:%' OR anlass LIKE 'jahrestag:%') AND regel_id IS NOT NULL"
    con.execute(f"DELETE FROM zustellung WHERE ausgang_id IN (SELECT id FROM ausgang WHERE {belege})", (grenze,))
    b = con.execute(f"UPDATE ausgang SET zustand = 'grundstand', fakten = '{{}}' WHERE {belege}", (grenze,)).rowcount
    a = con.execute("DELETE FROM ausgang WHERE erstellt < ? AND zustand != 'grundstand'", (grenze,)).rowcount
    s = con.execute("DELETE FROM sendung WHERE erstellt < ? AND zustand NOT IN ('wartet','sendet')", (grenze,)).rowcount
    return a + b + s

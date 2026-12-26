"""Belege, die nach „Rückgängig“ zweimal gebucht sind: finden und danach fragen. Geändert wird nichts von selbst.

In Beständen bis Regelfassung 23 kann „Rückgängig“ die Buchung auch von ihrem Beleg gelöst haben. Der galt damit als ungebucht,
und der Nachlauf buchte ihn noch einmal. An ihm hängt dann nur die zweite Buchung; „ein Beleg an zwei Buchungen“ fände
die Fälle also nicht, sondern nur gewollte Mehrfachverbindungen (Zusammenfassung mit Teilen, Bestätigung durch den Kontoauszug).

erkennen() ist der eine Ort der Erkennung; die Neuprüfung legt mit anlegen() einmal je Fall eine Frage an."""
import datetime as dt
import json

from lotwise.einlesen import pruefliste
from lotwise.kern import buchen
from lotwise.kern.buchen import Konflikt

UNTERART = "zweimal_gebucht"
NACHLAUF_S = 120           # so bald nach „Rückgängig“ buchte der Nachlauf; später hat eine zweite Buchung einen anderen Grund
WERTE = ("datum", "stueck_e6", "brutto_ct", "gebuehren_ct", "steuern_ct", "netto_ct")
TEXT = {True: "Dieser Beleg ist zweimal gebucht, und beide Buchungen zählen. Die zweite zurücknehmen?",
        False: "Du hattest die Buchung zu diesem Beleg zurückgenommen, eine zweite zählt noch. Soll sie zählen?"}


def _anfangswerte(c, b):
    """Werte einer Buchung, wie sie entstand: vor der jeweils ersten Korrektur."""
    w = {f: b[f] for f in WERTE}
    for feld, alt in c.execute("SELECT feld, wert_alt FROM korrektur WHERE buchung_id = ? ORDER BY id DESC", (b["id"],)):
        if feld in w:
            w[feld] = None if alt is None else json.loads(alt)
    return w


def _gehoerte_dazu(c, a, b, dok) -> bool:
    """Eine Frage zu diesem Beleg beweist, dass a einmal seine Buchung war."""
    for unterart, bid, daten in c.execute("""SELECT unterart, buchung_id, daten FROM pruefpunkt WHERE dokument_id = ?
                                             AND unterart IN ('luecke', 'neu_gelesen') ORDER BY id""", (dok,)).fetchall():
        d = json.loads(daten or "{}")
        if unterart == "neu_gelesen" and bid == a["id"] or a["id"] in (d.get("ausser_kraft") or []):
            return True
        if unterart == "luecke" and d.get("position") is None and _anfangswerte(c, a) == _anfangswerte(c, b):
            return True
    return False


def erkennen(c) -> list[tuple]:
    """[(Beleg, alte Buchung, zweite Buchung, ob die alte noch zählt)]. Die alte hat eine zurückgenommene Korrektur und keine Verbindung
    mehr zum Beleg; die zweite entstand danach aus ihm, mit gleichem Depot, Papier und gleicher Art; eine Frage zum Beleg beweist, dass
    die alte zu ihm gehörte. Zählt die alte nicht, war „Rückgängig“ das Letzte an ihr, und die zweite folgte sofort."""
    aus, vergeben = [], set()
    for a in c.execute("""SELECT a.*, min(r.erstellt) AS zurueck FROM buchung a JOIN korrektur k ON k.buchung_id = a.id
                          JOIN korrektur r ON r.nimmt_zurueck = k.id
                          WHERE a.quelle = 'import' AND a.storno_von IS NULL AND a.ersetzt_durch IS NULL
                          AND NOT (k.feld = 'aktiv' AND k.wert_neu = '0')
                          AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = a.id AND s.aktiv = 1)
                          GROUP BY a.id ORDER BY a.id DESC""").fetchall():
        seit = a["zurueck"]
        if not a["aktiv"]:
            r = c.execute("""SELECT r.erstellt, k.wert_neu FROM korrektur r LEFT JOIN korrektur k ON k.id = r.nimmt_zurueck
                             WHERE r.buchung_id = ? AND r.feld = 'aktiv' ORDER BY r.id DESC LIMIT 1""", (a["id"],)).fetchone()
            if r is None or r["wert_neu"] != "1":
                continue                       # zuletzt eigens zurückgenommen, nicht über „Rückgängig“
            seit = r["erstellt"]
        for b in c.execute("""SELECT b.*, z.dokument_id AS dok FROM buchung b JOIN beleg_bezug z ON z.buchung_id = b.id
                              WHERE b.id > ? AND b.aktiv = 1 AND b.quelle = 'import' AND b.storno_von IS NULL AND b.ersetzt_durch IS NULL
                              AND b.depot_id = ? AND b.papier_id IS ? AND b.art = ? AND b.erstellt >= ?
                              AND z.rolle IN ('haupt', 'teil') AND z.position IS NULL
                              AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)
                              AND NOT EXISTS (SELECT 1 FROM beleg_bezug y WHERE y.buchung_id = ? AND y.dokument_id = z.dokument_id)
                              ORDER BY b.id""", (a["id"], a["depot_id"], a["papier_id"], a["art"], seit, a["id"])).fetchall():
            spaet = (dt.datetime.fromisoformat(b["erstellt"]) - dt.datetime.fromisoformat(seit)).total_seconds() > NACHLAUF_S
            if b["id"] in vergeben or not a["aktiv"] and spaet or not _gehoerte_dazu(c, a, b, b["dok"]):
                continue
            vergeben.add(b["id"])
            aus.append((b["dok"], a["id"], b["id"], bool(a["aktiv"])))
            break
    return sorted(aus)


def anlegen(c):
    """Je Fall eine Frage; wiederholbar (Schlüssel). Der Schlüssel nennt den Beleg nicht: Der ist entschieden, die Frage deckt keine
    Lücke und schließt sich nicht, wenn er neu entschieden wird."""
    for dok, alt, neu, beide in erkennen(c):
        papier = c.execute("SELECT papier_id FROM buchung WHERE id = ?", (neu,)).fetchone()[0]
        pruefliste.anlegen(c, "doppelt_verdacht", f"{UNTERART}:{alt}:{neu}", TEXT[beide], unterart=UNTERART, dokument_id=dok, buchung_id=neu,
                           papier_id=papier, daten={"buchungen": [alt, neu], "beide": beide})


def nachfuehren(c):
    """Haken nach jedem Schreibvorgang: Zählt die zweite Buchung nicht mehr, ist die Frage erledigt; sonst sagt sie, was gerade zählt."""
    for pid, daten in c.execute("SELECT id, daten FROM pruefpunkt WHERE status = 'offen' AND unterart = ?", (UNTERART,)).fetchall():
        d = json.loads(daten)
        alt, neu = (c.execute("SELECT aktiv FROM buchung WHERE id = ?", (b,)).fetchone()[0] for b in d["buchungen"])
        if not neu:
            pruefliste.erledigen(c, pid)
        elif bool(alt) != d["beide"]:
            c.execute("UPDATE pruefpunkt SET text = ?, daten = ? WHERE id = ?", (TEXT[bool(alt)], json.dumps({**d, "beide": bool(alt)}), pid))


def _umziehen(c, dok, von, nach):
    """Ein Beleg bucht höchstens eine Buchung (Schema): Er wechselt samt seinen Nummern von der einen zur anderen."""
    c.execute("UPDATE beleg_bezug SET buchung_id = ? WHERE buchung_id = ? AND dokument_id = ? AND position IS NULL", (nach, von, dok))
    c.execute("UPDATE beleg_schluessel SET buchung_id = ? WHERE buchung_id = ? AND dokument_id = ?", (nach, von, dok))


def zurueck(c, p):
    """„Rückgängig“ (antworten.rueckgaengig): Der Beleg hängt wieder an der zweiten Buchung."""
    alt, neu = json.loads(p["daten"])["buchungen"]
    _umziehen(c, p["dokument_id"], alt, neu)


def antworten(c, p, antwort, grund) -> list[int]:
    """erledigt: alles bleibt. ausser_kraft: Die zweite Buchung zählt nicht mehr; zählt die alte, hängt der Beleg wieder an ihr (samt der
    Kontozeile, die danach neu sucht)."""
    if antwort == "erledigt":
        return []
    alt, neu = json.loads(p["daten"])["buchungen"]
    if not c.execute("SELECT aktiv FROM buchung WHERE id = ?", (neu,)).fetchone()[0]:
        raise Konflikt("Die zweite Buchung ist schon zurückgenommen.", grund="schon_geaendert")
    buchen.ausser_kraft(c, neu, grund)
    if c.execute("SELECT aktiv FROM buchung WHERE id = ?", (alt,)).fetchone()[0]:
        _umziehen(c, p["dokument_id"], neu, alt)
        buchen._bestaetigungen_loesen(c, buchen._von_selbst_bestaetigt(c, neu))
    return []


def _wieder_verbinden(c, p):
    """Frage zu einem neu gelesenen Beleg, den der Fehler schon von seiner Buchung gelöst hat: Sie nennt die Buchung, also gehört er
    wieder zu ihr. Sonst entstünde die zweite Buchung mit dieser Antwort."""
    if c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ? AND rolle IN ('haupt', 'teil')", (p["dokument_id"],)).fetchone() or \
            not c.execute("SELECT 1 FROM buchung WHERE id = ? AND quelle = 'import' AND aktiv = 1", (p["buchung_id"],)).fetchone():
        return
    c.execute("""INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, rolle)
                 SELECT ?, dokument_id, max(id), 'haupt' FROM extrakt WHERE dokument_id = ? GROUP BY dokument_id""", (p["buchung_id"], p["dokument_id"]))

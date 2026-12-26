"""Verweise auf Buchungen aus Belegen: ein Storno von Hand (`storno_von`), ein Bezugsrecht (`gehoert_zu`), eine Kontozeile eines anderen Belegs.

Entscheidet Lotwise einen Beleg neu, weil sich eine Zuordnung geändert hat, entsteht seine Buchung neu. Hier steht bis dahin, zu welchem Beleg die
alte gehörte (`merken`); sobald er wieder gebucht ist, ziehen die Verweise auf die neue Buchung um (`umhaengen`). So steht danach alles so da, als
hätte die Zuordnung von Anfang an gegolten. Was der Nutzer dazwischen an den Verweisen ändert, gilt."""
import json

from lotwise import db
from lotwise.kern import buchen

MERKER = "verweise_umhaengen"        # Einstellung {"<Dokument>:<Position oder 0>": alte Buchung}, bis der Beleg wieder gebucht ist
GRUND = "Zuordnung der Nummer geändert"


def _setzen(c, karte):
    if karte:
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (MERKER, json.dumps(karte)))
    else:
        c.execute("DELETE FROM einstellung WHERE schluessel = ?", (MERKER,))


def merken(c, buchungen, doks) -> list:
    """Bevor diese Buchungen außer Kraft gehen: festhalten, aus welchem Vorgang jede stammt, auf die etwas verweist. Was selbst aus den Belegen `doks`
    kommt, entsteht mit ihnen neu und zählt nicht. Gibt die Hindernisse: Verweise auf eine Buchung, die an mehreren Vorgängen hängt."""
    karte, hindernisse = dict(db.einstellung(c, MERKER, None) or {}), []
    neu, platz = set(buchungen), ",".join("?" * len(doks)) or "NULL"
    for bid in sorted(neu):
        von = [i for (i,) in c.execute("SELECT id FROM buchung WHERE ? IN (storno_von, gehoert_zu) ORDER BY id", (bid,)) if i not in neu]
        if c.execute(f"SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'bestaetigung' AND dokument_id NOT IN ({platz})", (bid, *doks)).fetchone():
            von.append(bid)
        if not von:
            continue
        orte = c.execute("SELECT dokument_id, coalesce(position, 0) FROM beleg_bezug WHERE buchung_id = ? AND rolle IN ('haupt', 'teil')", (bid,)).fetchall()
        if len(orte) == 1:
            karte[f"{orte[0][0]}:{orte[0][1]}"] = bid
        else:
            hindernisse += [{"buchung_id": i, "grund": "verweis"} for i in von]
    _setzen(c, karte)
    return hindernisse


def vergessen(c, dok):
    if alt := db.einstellung(c, MERKER, None):
        _setzen(c, {k: v for k, v in alt.items() if k.split(":")[0] != str(dok)})


def storniert(c, dok, position) -> bool:
    """Hatte der Nutzer die alte Buchung dieses Vorgangs von Hand storniert? Dann zählt auch die neue nicht und kann nichts überziehen."""
    alt = (db.einstellung(c, MERKER, None) or {}).get(f"{dok}:{position or 0}")
    return alt is not None and c.execute("SELECT 1 FROM buchung WHERE storno_von = ? AND aktiv = 1", (alt,)).fetchone() is not None


def umhaengen(c):
    """Gleich nach dem Buchen eines Belegs und nach jedem Schreibvorgang (db.NACHBEWERTUNG): Ist ein gemerkter Vorgang wieder gebucht, ziehen die Verweise um."""
    karte = db.einstellung(c, MERKER, None) or {}
    for k, bid in list(karte.items()):
        dok, pos = map(int, k.split(":"))
        neu = c.execute("""SELECT b.* FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id AND b.aktiv = 1 AND b.id <> ? WHERE z.dokument_id = ?
                           AND coalesce(z.position, 0) = ? AND z.rolle IN ('haupt', 'teil')""", (bid, dok, pos)).fetchone()
        alt = c.execute("SELECT * FROM buchung WHERE id = ? AND aktiv = 0", (bid,)).fetchone()
        if neu is None or alt is None:
            continue
        _ziehen(c, alt, neu)
        del karte[k]
        _setzen(c, karte)


def _ziehen(c, alt, neu):
    gleich = all(alt[f] == neu[f] for f in ("art", "papier_id", "stueck_e6", *buchen.GELD))
    if gleich and not c.execute("SELECT 1 FROM buchung WHERE storno_von = ?", (neu["id"],)).fetchone():       # sonst nennt der Hinweis das Storno ohne Original
        c.execute("UPDATE buchung SET storno_von = ?, depot_id = ? WHERE storno_von = ? AND (quelle <> 'import' OR aktiv = 1)", (neu["id"], neu["depot_id"], alt["id"]))
    if neu["art"] == "bezug":
        for bid, quelle, depot in c.execute("SELECT id, quelle, depot_id FROM buchung WHERE gehoert_zu = ? AND aktiv = 1", (alt["id"],)).fetchall():
            if c.execute("""SELECT 1 FROM korrektur WHERE id = (SELECT max(id) FROM korrektur WHERE buchung_id = ? AND feld = 'gehoert_zu') AND grund = ?""",
                         (bid, buchen.ZUM_BEZUG)).fetchone():
                buchen.korrigieren(c, bid, {"gehoert_zu": None}, buchen.ZUM_BEZUG)       # von selbst verbunden: massnahmen.py sucht neu
                continue
            buchen.korrigieren(c, bid, {"gehoert_zu": neu["id"]}, GRUND)
            if quelle in buchen.HAND and depot == alt["depot_id"]:              # von Hand steht es im Depot seines Bezugs
                c.execute("UPDATE buchung SET depot_id = ? WHERE id = ?", (neu["depot_id"], bid))
    c.execute("UPDATE OR IGNORE beleg_bezug SET buchung_id = ? WHERE buchung_id = ? AND rolle = 'bestaetigung'", (neu["id"], alt["id"]))

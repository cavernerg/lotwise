"""Angekündigte Kapitalmaßnahmen und „unechter Split“ laut Kursquelle schließen sich von selbst, sobald der Vorgang gebucht
ist: eine Buchung einer passenden Art am Papier in der Nähe des Tages (Haken nach jedem Schreibvorgang, nur offene Fragen)."""
import json

GEBUCHT = ("wahldividende", "bezug", "abspaltung", "split", "kennungswechsel", "einlieferung", "sachdividende", "bezugsrecht",
           "kapitalrueckzahlung", "dividende")
VOR_TAGE, NACH_TAGE = 14, 90     # Ankündigung: Vorgang bis 14 Tage davor (Ex-Tag) bis 90 Tage danach (Zuteilung)


def nachbewerten(c):
    # Splitfrage der Kursquelle: ist ein Split desselben Verhältnisses um den Tag (±10 Tage) gebucht, erledigt sie sich
    for pid, papier, daten in c.execute("""SELECT id, papier_id, daten FROM pruefpunkt WHERE status = 'offen' AND art = 'kapitalmassnahme'
                                          AND unterart = 'split'""").fetchall():
        d = json.loads(daten or "{}")
        if d.get("datum") and c.execute("""SELECT 1 FROM buchung WHERE aktiv = 1 AND art = 'split' AND papier_id = ? AND verh_z * ? = verh_n * ?
                                           AND abs(julianday(datum) - julianday(?)) <= 10""",
                                        (papier, d.get("n") or 1, d.get("z") or 1, d["datum"])).fetchone():
            c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                         WHERE id = ?""", (pid,))
    _ankuendigungen(c)
    _bezugsrechte_zum_bezug(c)
    _marktwert_nachziehen(c)


def _marktwert_nachziehen(c):
    """Offene Marktwert-Einstände, für deren Tag inzwischen ein Kurs da ist, beim nächsten Schreibvorgang festschreiben (nicht
    erst im Kurslauf); erledigt einstand_offen."""
    if c.execute("""SELECT 1 FROM pruefpunkt p JOIN buchung b ON b.id = p.buchung_id WHERE p.status = 'offen' AND p.art = 'einstand_offen'
                    AND b.aktiv = 1 AND b.netto_ct IS NULL LIMIT 1""").fetchone():
        from lotwise.kern import buchen
        from lotwise.kurse import reihen
        buchen.marktwert_festschreiben(c, reihen.kurs_eur(c))


BEZUG_TAGE = 14      # Kauf von Bezugsrechten und Bezug desselben Papiers im selben Depot höchstens so weit auseinander


def _bezugsrechte_zum_bezug(c):
    """Ein Kauf von Bezugsrechten ohne „gehört zu Bezug“ und genau ein Bezug desselben Papiers im selben Depot wenige Tage
    davor oder danach: verknüpfen (der Betrag fließt in den Einstand des Bezugs), mit Korrekturzeile."""
    from lotwise.kern import buchen
    for bid, papier, depot, datum in c.execute("""SELECT id, papier_id, depot_id, datum FROM buchung WHERE aktiv = 1 AND art = 'bezugsrecht'
                                                  AND gehoert_zu IS NULL AND netto_ct < 0""").fetchall():
        bezug = c.execute("""SELECT id FROM buchung WHERE aktiv = 1 AND art = 'bezug' AND papier_id = ? AND depot_id IS ?
                             AND abs(julianday(datum) - julianday(?)) <= ?""", (papier, depot, datum, BEZUG_TAGE)).fetchall()
        if len(bezug) == 1:
            buchen.korrigieren(c, bid, {"gehoert_zu": bezug[0][0]}, buchen.ZUM_BEZUG)


def _ankuendigungen(c):
    platz = ",".join("?" * len(GEBUCHT))
    from lotwise.einlesen.buchen_aus_extrakt import ANKUENDIGUNG
    for pid, papier, daten, dok in c.execute("""SELECT id, papier_id, daten, dokument_id FROM pruefpunkt WHERE status = 'offen' AND art = 'kapitalmassnahme'
                                          AND unterart IN ('ankuendigung', 'unechter_split')""").fetchall():
        d = json.loads(daten or "{}")
        tag = d.get("tag") or d.get("datum")
        if papier is None and d.get("isin"):
            r = c.execute("SELECT id FROM papier WHERE isin = ?", (d["isin"],)).fetchone()
            papier = r[0] if r else None
        if papier is None or not tag:
            continue
        if c.execute(f"""SELECT 1 FROM buchung WHERE aktiv = 1 AND art IN ({platz}) AND (papier_id = ? OR gegen_papier_id = ?)
                         AND julianday(datum) - julianday(?) BETWEEN ? AND ? LIMIT 1""",
                     (*GEBUCHT, papier, papier, tag, -VOR_TAGE, NACH_TAGE)).fetchone():
            c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                         WHERE id = ?""", (pid,))
            r = c.execute("SELECT belegart, zustand FROM dokument WHERE id = ?", (dok,)).fetchone() if dok else None
            if r and r[1] == "pruefung" and not c.execute("SELECT 1 FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'", (dok,)).fetchone():
                if r[0] in ANKUENDIGUNG:            # die Ankündigung selbst bucht nichts
                    c.execute("UPDATE dokument SET zustand = 'ignoriert', grund = 'Ankündigung ohne Buchung' WHERE id = ?", (dok,))
                elif r[0] is None:                   # nicht erkanntes Schreiben, das die Maßnahme ankündigte
                    c.execute("UPDATE dokument SET belegart = 'schreiben', zustand = 'ignoriert', grund = 'ohne Buchungsinhalt' WHERE id = ?",
                              (dok,))

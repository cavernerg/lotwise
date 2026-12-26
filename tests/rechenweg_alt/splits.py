"""Eingefrorene Fassung von lotwise/kurse/splits.py vor dem schnelleren Rechenweg (nur Referenz im Test).

Splitvorschläge aus dem Kurslauf, gesammelt bestätigen.

Der Kurslauf legt für jeden von Yahoo gemeldeten, nicht gebuchten Split eine Frage `kapitalmassnahme`/`split` an
(daten: datum, z, n). Hier wird geprüft, ob die Bestandsberichte der Bank genau dazu passen: am letzten Stichtag vor dem Split
stimmt der Bestand, am ersten danach weicht er genau im Verhältnis z:n ab (Ursache U1). Nur solche Vorschläge lassen sich mit
einem Klick für alle Papiere buchen; gebucht wird nie von selbst."""
import datetime as dt
import json
from fractions import Fraction

from lotwise import db
from lotwise.kern.ableitung import ABGANG, ZUGANG, _buchungen, _lauf, _Papiere
from lotwise.zahlen import rund_e6
from lotwise.zahlen import stueck

GEGENSTANDSLOS = "gegenstandslos"


def bestand(con, depot_id, papier_id, stichtag) -> int:
    """Alte Fassung von ableitung.bestand: je Aufruf ein vollständiger Lauf über die Buchungen bis zum Stichtag."""
    buchungen, hinweise = _buchungen(con, bis=stichtag)
    alle, _ = _buchungen(con)
    pap = _Papiere(alle, [])
    tranchen, _, _ = _lauf([b for b in buchungen if b["art"] in ZUGANG + ABGANG], "fifo", lambda p, d: None, pap, [])
    summe = sum(t["rest"] for t in tranchen.values()
                if t["b"]["depot_id"] == depot_id and pap.am(t["papier_id"], stichtag) == papier_id)
    return rund_e6(summe / pap.faktor(papier_id, stichtag))

STIMMT = ("ok", "hinweis", "quittiert")


def _pruefen(con, pid, datum, z, n, vorige=()):
    """{"passt": bool, "depot", "vorher", "nachher"} aus dem Abgleich; vorher/nachher: {stichtag, bank, app, status}.
    vorige: [(datum, Fraction)] noch nicht gebuchter früherer Splits desselben Papiers, so gerechnet, als wären sie gebucht."""
    def faktor(tag):
        f = Fraction(1)
        for d, v in vorige:
            if d <= tag:
                f *= v
        return f
    aus = {"passt": False, "depot": None, "vorher": None, "nachher": None}
    for (depot,) in con.execute("SELECT DISTINCT depot_id FROM abgleich WHERE papier_id = ? ORDER BY depot_id", (pid,)).fetchall():
        vor = con.execute("""SELECT stichtag, bank_e6, app_e6, status FROM abgleich WHERE depot_id = ? AND papier_id = ? AND stichtag < ?
                             ORDER BY stichtag DESC LIMIT 1""", (depot, pid, datum)).fetchone()
        nach = con.execute("""SELECT stichtag, bank_e6, app_e6, status, ursache FROM abgleich WHERE depot_id = ? AND papier_id = ?
                              AND stichtag >= ? ORDER BY stichtag LIMIT 1""", (depot, pid, datum)).fetchone()
        if nach is None:
            continue
        zeile = lambda r: r and {"stichtag": r[0], "bank": stueck(r[1]), "app": stueck(r[2]), "status": r[3]}
        if vorige:
            passt = (nach[2] and Fraction(nach[1], nach[2]) == faktor(nach[0]) * Fraction(z, n)
                     and (vor is None or vor[3] in STIMMT or (vor[2] and Fraction(vor[1], vor[2]) == faktor(vor[0]))))
        else:
            passt = (nach[3] == "abweichung" and nach[2] and Fraction(nach[1], nach[2]) == Fraction(z, n)
                     and (vor is None or vor[3] in STIMMT))
        if passt or aus["depot"] is None:
            aus = {"passt": bool(passt), "depot": depot, "vorher": zeile(vor), "nachher": zeile(nach)}
        if passt:
            break
    return aus


def vorschlaege(con) -> list[dict]:
    """Offene Splitfragen des Kurslaufs mit Prüfung gegen die Bank, je Papier in Datumsfolge. Passt ein Split erst, wenn ein
    früherer (passender) desselben Papiers gebucht ist, steht `passt_nach` (ID der vorigen Frage) dabei: die Oberfläche hakt
    ihn mit an, das gesammelte Buchen geht in Datumsfolge vor."""
    aus, vorige = [], {}
    for r in con.execute("""SELECT p.id, p.papier_id, p.daten, x.isin, x.name FROM pruefpunkt p JOIN papier x ON x.id = p.papier_id
                            WHERE p.status = 'offen' AND p.art = 'kapitalmassnahme' AND p.unterart = 'split'
                            ORDER BY x.name, p.papier_id, json_extract(p.daten, '$.datum'), p.id""").fetchall():
        d = json.loads(r["daten"] or "{}")
        if not (d.get("datum") and d.get("z") and d.get("n")):
            continue
        pr = _pruefen(con, r["papier_id"], d["datum"], d["z"], d["n"])
        kette = vorige.get(r["papier_id"], [])
        passt_nach = None
        if not pr["passt"] and kette:
            mit = _pruefen(con, r["papier_id"], d["datum"], d["z"], d["n"], [(x[0], x[1]) for x in kette])
            if mit["passt"]:
                pr, passt_nach = {**mit, "passt": False}, kette[-1][2]
        if pr["passt"] or passt_nach:
            vorige.setdefault(r["papier_id"], []).append((d["datum"], Fraction(d["z"], d["n"]), r["id"]))
        aus.append({"id": r["id"], "isin": r["isin"], "name": r["name"], "datum": d["datum"], "verhaeltnis": f"{d['z']}:{d['n']}",
                    **pr, "passt_nach": passt_nach})
    return aus


def buchung(con, p) -> dict | None:
    """Split-Buchung zur Frage, wenn die Bank genau passt (sonst None)."""
    d = json.loads(p["daten"] or "{}")
    pr = _pruefen(con, p["papier_id"], d["datum"], d["z"], d["n"])
    if not pr["passt"]:
        return None
    isin = con.execute("SELECT isin FROM papier WHERE id = ?", (p["papier_id"],)).fetchone()[0]
    return {"art": "split", "depot": pr["depot"], "isin": isin, "datum": d["datum"], "verh_z": d["z"], "verh_n": d["n"]}


def gegenstandslos(con, pid, datum) -> bool:
    """Am Tag vor dem Split kein Bestand, weder in der App (in keinem Depot) noch laut letztem Bestandsbericht der Bank davor."""
    vortag = (dt.date.fromisoformat(datum) - dt.timedelta(days=1)).isoformat()
    if any(bestand(con, d, pid, vortag) > 0 for (d,) in con.execute("SELECT id FROM depot")):
        return False
    for (depot,) in con.execute("SELECT DISTINCT depot_id FROM bestand_bank WHERE papier_id = ?", (pid,)).fetchall():
        tag = con.execute("SELECT max(stichtag) FROM bestand_bank WHERE depot_id = ? AND stichtag <= ?", (depot, vortag)).fetchone()[0]
        if tag and con.execute("""SELECT coalesce(sum(stueck_e6), 0) FROM bestand_bank WHERE depot_id = ? AND stichtag = ? AND papier_id = ?
                                  AND dokument_id = (SELECT max(dokument_id) FROM bestand_bank WHERE depot_id = ? AND stichtag = ?)""",
                               (depot, tag, pid, depot, tag)).fetchone()[0] > 0:
            return False
    return True


def nachbewerten(c):
    """Haken für db.NACHBEWERTUNG: Splitfragen für einen Tag ohne Bestand schließen sich (gegenstandslos); kommt später ein
    Bestand über diesen Tag dazu, öffnen sie sich wieder. Gerechnet nur, wenn sich Buchungen, Berichte oder Splitfragen geändert
    haben (sonst wäre jeder Schreibvorgang teurer)."""
    pps = c.execute("""SELECT id, papier_id, status, loesung, daten FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND unterart = 'split'
                       AND (status = 'offen' OR loesung = ?)""", (GEGENSTANDSLOS,)).fetchall()
    if not pps:
        return
    stand = list(c.execute("""SELECT (SELECT coalesce(max(id), 0) FROM buchung), (SELECT count(*) FROM buchung WHERE aktiv = 1),
                                     (SELECT coalesce(max(id), 0) FROM bestand_bank),
                                     (SELECT coalesce(max(id), 0) FROM pruefpunkt WHERE unterart = 'split')""").fetchone())
    if db.einstellung(c, "split_pruefstand", None) == stand:
        return
    for pid, papier, status, loesung, daten in pps:
        d = json.loads(daten or "{}")
        if not papier or not d.get("datum"):
            continue
        weg = gegenstandslos(c, papier, d["datum"])
        if status == "offen" and weg:
            c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = ?, erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                         WHERE id = ? AND status = 'offen'""", (GEGENSTANDSLOS, pid))
        elif status != "offen" and not weg:
            c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ?", (pid,))
    c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('split_pruefstand', ?)", (json.dumps(stand),))

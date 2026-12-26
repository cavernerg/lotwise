"""Rückweg der Antworten zu einem Kurs („Kurs ist richtig“, „Kurs nicht verwenden“, eigener Kurs, Kurse der Bank; api_formate 6).

Diese Antworten ändern gespeicherte Kurse. Was vorher da stand, merkt sich die Frage in `daten.kurse_vorher`; damit gilt nach
`wieder_oeffnen` genau wieder der alte Stand. Hat sich an den Kursen seither etwas geändert (eine spätere Antwort, ein gelöschter
Kurs), wird nichts zurückgenommen: Der alte Stand passte nicht mehr dazu."""
import hashlib
import json
import re

from lotwise import db
from lotwise.kern.buchen import Konflikt
from lotwise.kurse import herkunft, regeln

ANTWORTEN = ("kurs_ok", "sperren", "handkurs")
MERKER = "kurse_vorher"        # {"zeilen": [[Tag, Quelle, Kennung des Stands danach, *SPALTEN vorher], …], "herkunft": Eintrag|null, "anzahl": n}
SPALTEN = ("kurs", "roh", "waehrung", "status", "grund")
STATUS = ("ok", "vorlaeufig", "korrigiert", "ausreisser", "verdacht", "gesperrt")


def _zeilen(c, pid) -> dict:
    return {(r[0], r[1]): tuple(r)[2:] for r in c.execute(f"SELECT datum, quelle, {', '.join(SPALTEN)} FROM kurs WHERE papier_id = ?", (pid,))}


def _kennung(werte) -> str:
    return hashlib.sha256(json.dumps(werte).encode()).hexdigest()[:12]


def vorher(c, p) -> tuple:
    return _zeilen(c, p["papier_id"]), herkunft.eintrag(c, p["papier_id"])


def merken(c, p, alt):
    zeilen, eintrag = alt
    neu = _zeilen(c, p["papier_id"])
    anders = [[*k, _kennung(w), *zeilen.get(k, ())] for k, w in sorted(neu.items()) if zeilen.get(k) != w]
    c.execute("UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.' || ?, json(?)) WHERE id = ?",
              (MERKER, json.dumps({"zeilen": anders, "herkunft": eintrag, "anzahl": len(neu)}, ensure_ascii=False), p["id"]))


def moeglich(loesung, daten) -> bool:
    """Antworten aus der Zeit vor diesem Merker haben keinen Rückweg."""
    return loesung not in ANTWORTEN or MERKER in (daten or {})


def tage(p) -> set:
    """{(Papier, Tag, Quelle)}: Kurse, die sich mit der Frage zurücknehmen lassen."""
    return {(p["papier_id"], z[0], z[1]) for z in (json.loads(p["daten"] or "{}").get(MERKER) or {}).get("zeilen", ())}


def _in_ordnung(z) -> bool:
    """Der Merker kann aus einer eingespielten Datei stammen."""
    if not (isinstance(z, list) and len(z) in (3, 3 + len(SPALTEN)) and all(isinstance(x, str) for x in z[:3])):
        return False
    if len(z) == 3:
        return z[1] == "hand"                     # neu dazu kommen nur Kurse von Hand
    kurs, roh, waehrung, status, grund = z[3:]
    return regeln.handkurs_ok(kurs) and (roh is None or regeln.handkurs_ok(roh)) and isinstance(waehrung, str) \
        and re.fullmatch(r"[A-Za-z]{3}", waehrung) is not None and status in STATUS and (grund is None or isinstance(grund, str))


def _passt(m, jetzt) -> bool:
    """Ob die Kurse noch so sind, wie die Antwort sie hinterlassen hat."""
    return isinstance(m, dict) and isinstance(m.get("zeilen"), list) and all(map(_in_ordnung, m["zeilen"])) \
        and all((z[0], z[1]) in jetzt and _kennung(jetzt[z[0], z[1]]) == z[2] for z in m["zeilen"])


def entschieden(c, pid) -> tuple:
    """Die beantworteten Fragen zu den Kursen eines Papiers: ({(Tag, Quelle)}, die sich noch zurücknehmen lassen; ob bei einer
    „eigener Kurs“ oder „Bankkurse“ das nicht mehr geht)."""
    jetzt, tage, ohne = _zeilen(c, pid), set(), False
    for loesung, daten in c.execute(f"SELECT loesung, daten FROM pruefpunkt WHERE papier_id = ? AND status <> 'offen' AND loesung IN ({', '.join('?' * len(ANTWORTEN))})",
                                    (pid, *ANTWORTEN)).fetchall():
        m = json.loads(daten or "{}").get(MERKER)
        if _passt(m, jetzt):
            tage |= {(z[0], z[1]) for z in m["zeilen"]}
        else:
            ohne = ohne or loesung == "handkurs"
    return tage, ohne


def zurueck(c, p):
    if p["loesung"] not in ANTWORTEN:
        return
    pid, daten = p["papier_id"], json.loads(p["daten"] or "{}")
    if not moeglich(p["loesung"], daten):
        raise Konflikt("Welche Kurse vor dieser Antwort galten, ist nicht gespeichert. Es ist nichts geschehen. "
                       "Einen eigenen Kurs kannst du auf der Seite des Papiers eintragen oder löschen.", grund="kein_rueckweg")
    m = daten[MERKER]
    jetzt = _zeilen(c, pid)
    if not _passt(m, jetzt):
        raise Konflikt("Die Kurse dieses Papiers haben sich seit dieser Antwort geändert. Es ist nichts geschehen. "
                       "Hast du danach noch eine Frage zu diesen Kursen beantwortet, nimm zuerst diese Antwort zurück.", grund="kurse_geaendert")
    if p["unterart"] == herkunft.UNTERART and p["loesung"] == "kurs_ok":
        if m.get("anzahl") != len(jetzt) or not herkunft.zuruecknehmen(c, pid, daten, m.get("herkunft")):
            raise Konflikt("Inzwischen sind neue Kurse der Quelle gespeichert. Es ist nichts geschehen. "
                           "Ist es ein anderes Papier, ändere die Kursquelle des Papiers.", grund="kurse_geaendert")
    for tag, quelle, _, *alt in m["zeilen"]:
        if alt:
            c.execute(f"UPDATE kurs SET {', '.join(s + ' = ?' for s in SPALTEN)} WHERE papier_id = ? AND datum = ? AND quelle = ?", (*alt, pid, tag, quelle))
        else:
            c.execute("DELETE FROM kurs WHERE papier_id = ? AND datum = ? AND quelle = ?", (pid, tag, quelle))
    c.execute("UPDATE abgleich SET kursabweichung = NULL WHERE papier_id = ?", (pid,))      # neu gerechnet mit den alten Kursen
    c.execute("UPDATE pruefpunkt SET daten = nullif(json_remove(daten, '$.' || ?), '{}') WHERE id = ?", (MERKER, p["id"]))

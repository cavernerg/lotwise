"""Sammelweg für sichere Vorschläge (api_formate 1.5, „sicher“): alle offenen Fragen mit genau EINEM Ein-Klick-Vorschlag, in
der Reihenfolge, in der sie gebucht werden müssen; Buchen einzeln nacheinander, nach jeder Buchung wird der nächste Vorschlag
neu geprüft (er kann sich erledigt oder geändert haben)."""
import hashlib
import json
import time

from lotwise import db
from lotwise.einlesen import pruefliste
from lotwise.kern.ableitung import ABGANG, ZUGANG

GRUND = "Sammelweg: sicherer Vorschlag"
VERSUCHE = 3         # so oft neu prüfen, wenn dazwischen etwas anderes geschrieben hat
ZEIT_S = 4.0         # je Anfrage höchstens so lange buchen (Proxy-Grenze), der Rest kommt mit `offen` zurück


def _pruef(v) -> str:
    """Kennzeichen des Vorschlags samt der Buchung hinter „wie Vorschlag“ (bucht): ändert er sich, wird nicht gebucht."""
    return hashlib.sha256(json.dumps([v["antwort"], v["werte"], v.get("bucht")], sort_keys=True).encode()).hexdigest()[:16]


def _rang(p, v):
    """Reihenfolge der Abhängigkeiten: Kennungen (Rechte, Spitzen) und Splits zuerst, dann Zugänge (vor Dividenden auf
    Anrechte und vor Bezugsrechten), Abgänge, zuletzt Erträge, Steuern und alles ohne Buchung."""
    b = _bucht(v)
    art = b.get("art")
    if v["antwort"] == "kennung_von":
        return 0
    if art == "split" or (p["art"] == "kapitalmassnahme" and p["unterart"] == "split"):
        return 1
    if art in ZUGANG:
        return 2
    if art in ABGANG:
        return 3
    if art == "bezugsrecht":
        return 5
    return 4


def _bucht(v):
    """Was der Vorschlag bucht: werte.buchung, bei „wie Vorschlag“ das Feld bucht."""
    return v.get("bucht") or (v.get("werte") or {}).get("buchung") or {}


def _datum(p, v):
    b = _bucht(v)
    d = p.get("daten") or {}
    return b.get("datum") or d.get("datum") or d.get("stichtag") or d.get("tag") or ""


def _verhaeltnis(p, v):
    """„4:1“ bei einem Split, sonst None."""
    b, d = _bucht(v), p.get("daten") or {}
    if not (b.get("art") == "split" or p.get("unterart") == "split"):
        return None
    z, n = b.get("verh_z") or d.get("z"), b.get("verh_n") or d.get("n")
    return f"{float(z):g}:{float(n):g}" if z and n else None


def _sicherer(p):
    """Der eine Ein-Klick-Vorschlag der Frage oder None (keiner oder mehrere)."""
    ein = [v for v in p.get("vorschlaege") or [] if v.get("einklick")]
    return ein[0] if len(ein) == 1 else None


def liste(con, offene=None) -> list[dict]:
    """offene: als_api aller offenen Prüfpunkte nach id, wenn schon gerechnet (GET /api/pruefliste teilt sie); sonst hier."""
    if offene is None:
        offene = [pruefliste.als_api(con, r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' ORDER BY id").fetchall()]
    aus = []
    for p in offene:
        v = _sicherer(p)
        if v is None:
            continue
        b = _bucht(v)
        aus.append({"id": p["id"], "titel": v["titel"], "frage": p["text"], "isin": b.get("isin") or p.get("isin"),
                    "depot": b.get("depot") or p.get("depot"),
                    "datum": _datum(p, v), "art": b.get("art"), "stueck": b.get("stueck"), "betrag": b.get("netto"),
                    "verhaeltnis": _verhaeltnis(p, v), "geschaetzt": v.get("geschaetzt") or [], "antwort": v["antwort"], "dokument_id": p.get("dokument_id"),
                    "dokumente": (p.get("quelle") or {}).get("dokumente") or [], "pruef": _pruef(v),
                    "_rang": _rang(p, v)})
    aus.sort(key=lambda x: (x["_rang"], x["datum"] or "", x["id"]))
    for x in aus:
        x.pop("_rang")
    return aus


def _eine(con, pid, pruef) -> dict:
    """Eine Frage: Vorschlag jetzt neu rechnen und nur buchen, wenn er noch der angezeigte ist und sich seit dem Rechnen nichts
    geändert hat (datenstand, sonst Fehler „veraltet“)."""
    from lotwise.einlesen import antworten
    stand = db.datenstand(con)
    r = pruefliste.zeile(con, pid)
    if r["status"] != "offen":
        return {"id": pid, "ok": True, "schon": True}       # durch eine vorige Buchung erledigt oder schon beantwortet
    p = pruefliste.als_api(con, r)
    v = _sicherer(p)
    if v is None or (pid in pruef and pruef[pid] != _pruef(v)):
        return {"id": pid, "ok": False, "geaendert": True, "vorschlaege": p["vorschlaege"]}
    e = antworten.antworten(con, pid, v["antwort"], v["werte"], GRUND, datenstand=stand)
    return {"id": pid, "ok": True, "buchungen": e.get("buchungen") or []}


def buchen(con, ids, pruef=None, zeit_s=ZEIT_S) -> dict:
    """Bucht die genannten Fragen in der Reihenfolge von liste(); je Frage eine eigene Antwort (mit Nachbewertung), danach der
    nächste Vorschlag neu geprüft. Ergebnis je Frage: ok (gebucht), schon (hatte sich erledigt oder war schon beantwortet),
    geaendert (Vorschlag anders als angezeigt: nicht gebucht, neuer Vorschlag dabei), fehler. Was die Zeit nicht schafft:
    `offen` (gefahrlos neu senden)."""
    from lotwise.kern.buchen import Fehler
    pruef = pruef or {}
    folge = {x["id"]: i for i, x in enumerate(liste(con))}
    reihe = sorted(dict.fromkeys(ids), key=lambda i: (folge.get(i, len(folge)), i))
    start, aus, offen = time.monotonic(), [], []
    for pid in reihe:
        if time.monotonic() - start > zeit_s:
            offen.append(pid)
            continue
        for versuch in range(VERSUCHE):
            try:
                aus.append(_eine(con, pid, pruef))
                break
            except Fehler as f:
                if f.grund != "veraltet" or versuch == VERSUCHE - 1:
                    aus.append({"id": pid, "ok": False, "fehler": f.als_json()["fehler"]})
                    break
    folge_ids = {pid: i for i, pid in enumerate(ids)}
    return {"ergebnisse": sorted(aus, key=lambda x: folge_ids.get(x["id"], 0)), "offen": offen}

"""Stammdaten von selbst angelegter Papiere (einlesen.papier_selbst) im Kurslauf nachziehen: Kurssymbol, Börse, Art, Land, Branche und
Anlageart, dazu gleich die Kurse zum gefundenen Symbol. Nach außen gehen nur ISIN und Symbol. Übernommen wird nur, was eindeutig ist und was niemand schon selbst eingetragen hat."""
import json
import logging
import time

from lotwise import db
from lotwise.einlesen import papier_selbst
from lotwise.kern import buchen
from lotwise.kurse import quellen, stammdaten

log = logging.getLogger("lotwise.kurse")
GRUND = "Vom Kursabruf ergänzt"
VERSUCHE = "stammdaten_versuche"     # Einstellung {papier_id: Antworten ohne brauchbares Symbol}
HOECHSTENS = 3
JE_LAUF = 30                         # Papiere je Lauf und Konto
ABRUFE = 120                         # je Lauf für alle Konten zusammen; ein Papier braucht bis zu fünf
ZEIT_S = 60                          # so lange darf es höchstens dauern; danach beginnt kein Abruf mehr


def offene(con) -> list[int]:
    """Von selbst angelegte Papiere, denen das Symbol fehlt und deren Kursquelle niemand gewählt hat; am seltensten versuchte zuerst."""
    versuche = db.einstellung(con, VERSUCHE, None) or {}
    ids = [i for (i,) in con.execute(f"""SELECT id FROM papier p WHERE symbol IS NULL AND kursquelle = 'bank' AND NOT {buchen.AUFGEGANGEN}
        AND EXISTS (SELECT 1 FROM korrektur k WHERE k.papier_id = p.id AND k.feld = 'kennung' AND k.grund = ?)
        AND NOT EXISTS (SELECT 1 FROM korrektur k WHERE k.papier_id = p.id AND k.feld IN ('symbol', 'kursquelle')) ORDER BY id""", (papier_selbst.GRUND,))]
    return sorted((i for i in ids if versuche.get(str(i), 0) < HOECHSTENS), key=lambda i: versuche.get(str(i), 0))[:JE_LAUF]


def _felder(con, pid, v) -> dict:
    """Was aus dem Vorschlag ans Papier darf: das Symbol nur in der Währung des Papiers, das Übrige nur in leere Felder."""
    p = con.execute("SELECT * FROM papier WHERE id = ?", (pid,)).fetchone()
    k = next((k for k in v["kandidaten"] if k["waehrung"] == p["waehrung"]), None)
    if k is None or p["symbol"] or p["kursquelle"] != "bank":
        return {}
    neu = {"symbol": k["symbol"], "boerse": k["boerse"], "kursquelle": "yahoo"}
    if not v["hinweise"] and v["art"] and p["art"] in (None, v["art"]):
        selbst = {f for (f,) in con.execute("SELECT feld FROM korrektur WHERE papier_id = ?", (pid,))}
        neu.update({f: v[f] for f in ("art", "land", "branche", "anlageklasse") if v[f] and p[f] is None and f not in selbst})
    return neu


def nachziehen(cons, netz, schlafen, schreiben, name, heute) -> dict:
    """Nach den Kursen eines Laufs, denn die gehen vor. Zu jedem Papier erst das Symbol, dann gleich seine Kurse: Reicht die Zeit nicht für alle,
    sind die ersten fertig. Die Konten kommen reihum dran, je ein Papier. Antwortet die Quelle nicht oder ist ZEIT_S um, ist für diesen Lauf
    Schluss. Gibt {id(Verbindung): Zahl der Papiere, die dabei Kurse bekamen}."""
    offen, ergebnis, gesucht, kurse, geholt = {}, {}, {}, {}, {}      # gesucht: jede ISIN einmal für alle Konten; kurse: jedes Symbol ebenso
    nr = lambda con: (name or {}).get(id(con))                                    # noqa: E731
    laeufe = 0
    for con in cons:
        try:
            if ids := offene(con):
                n = con.execute("SELECT count(*) FROM lauf WHERE aufgabe = 'kurse_tag'").fetchone()[0]
                laeufe, ergebnis[id(con)] = max(laeufe, n), {}
                offen[id(con)] = con, _gedreht(ids, n)
        except Exception as e:
            log.error("stammdaten nachziehen konto=%s klasse=%s", nr(con), type(e).__name__)
    if not offen:
        return geholt
    abruf, bis = quellen.Abruf(netz, schlafen, ABRUFE), time.monotonic() + ZEIT_S

    def hole(url):
        """Ein Abruf ohne Wiederholung. Ist die Zeit um oder antwortet die Quelle nicht, endet das Nachziehen (_Abbruch)."""
        if time.monotonic() >= bis:
            raise quellen._Abbruch("zeit")
        try:
            return abruf.yahoo(url, wiederholen=False)
        except quellen.Abruffehler as e:
            raise quellen._Abbruch("netz") from e
    # jeder Lauf beginnt bei einem anderen Konto und Papier: Eines, das die Quelle immer wieder stört, hält so nicht alle anderen auf
    reihe = _gedreht(list(offen.values()), laeufe)
    for con, pid in ((con, ids[i]) for i in range(JE_LAUF) for con, ids in reihe if i < len(ids)):
        try:
            v, _ = ergebnis[id(con)][pid] = _suchen(con, pid, hole, gesucht)
            symbol = _felder(con, pid, v).get("symbol")
            if symbol and symbol not in kurse and con.execute("SELECT 1 FROM buchung WHERE papier_id = ? AND aktiv = 1", (pid,)).fetchone():
                kurse[symbol] = _kurse(symbol, hole, heute)
        except quellen._Abbruch:
            break
        except Exception as e:
            log.error("stammdaten nachziehen konto=%s klasse=%s", nr(con), type(e).__name__)
    for con, _ in reihe:
        try:
            if ergebnis[id(con)]:
                geholt[id(con)] = schreiben(con, lambda c, e=ergebnis[id(con)]: (_speichern(c, e), quellen.nachtragen(c, set(e), kurse, heute))[1])
        except Exception as e:
            log.error("stammdaten nachziehen konto=%s klasse=%s", nr(con), type(e).__name__)
    return geholt


def _gedreht(liste, n):
    n %= len(liste)
    return liste[n:] + liste[:n]


def _suchen(con, pid, hole, gesucht):
    """(Vorschlag, hat die Quelle geantwortet)"""
    p = con.execute("SELECT isin, bankname, waehrung FROM papier WHERE id = ?", (pid,)).fetchone()
    if p["isin"] not in gesucht:
        antworten = []

        def netz(url):
            daten = hole(url)
            antworten.append(url)
            if daten is None:
                raise quellen.Abruffehler(404)
            return daten
        v = stammdaten.vorschlag(p["isin"], netz, bankname=p["bankname"], beleg_waehrung=p["waehrung"], schlafen=lambda s: None)
        gesucht[p["isin"]] = v, bool(antworten)
    return gesucht[p["isin"]]


def _kurse(symbol, hole, heute):
    """Die ganze Historie zum gefundenen Symbol, wie sie ein Kurslauf für ein Papier ohne Kurse holt."""
    try:
        daten = hole(quellen.chart_url(symbol, True, heute))
        return "404" if daten is None else quellen.chart(daten)
    except ValueError:
        return "format"


def _speichern(c, ergebnis):
    versuche = db.einstellung(c, VERSUCHE, None) or {}
    for pid, (v, geantwortet) in ergebnis.items():
        if neu := _felder(c, pid, v):
            buchen.papier_aendern(c, pid, neu, GRUND)
            versuche.pop(str(pid), None)
        elif geantwortet:
            versuche[str(pid)] = versuche.get(str(pid), 0) + 1
    c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (VERSUCHE, json.dumps(versuche)))

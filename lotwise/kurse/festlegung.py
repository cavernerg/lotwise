"""Was der Nutzer zu den Kursen eines Papiers festgelegt hat (Antworten der Prüfliste, api_formate 6). Es gilt auch für die Kurse der
nächsten Abrufe und lässt sich zurücknehmen; der gelieferte Rohwert bleibt immer stehen. Mit einer Währung gehen dabei auch die Kurse, die
seither unter ihr gespeichert wurden, die falschen wie die richtigen: Das Papier ist danach vorgemerkt, und der nächste Abruf, der zur
Währung des Papiers passt, holt die ganze Historie und schließt die Lücke, auch bei einem verkauften Papier.

- `prozent`, `je_stueck` (Frage einheitenwechsel): In dieser Einheit nennt die Quelle die Kurse ab dem Tag der Frage. Ist es nicht die
  des Papiers, werden sie umgerechnet; 1 Stück einer Anleihe ist 1 € Nennwert (reihen.py teilt Prozentkurse durch 100).
- `waehrung_neu`, `waehrung_alt` (Frage waehrungswechsel): Die Kurse sind in der Währung, die die Quelle jetzt nennt, oder weiter in der
  bisherigen, und die Quelle nennt sie falsch."""
import datetime as dt
import json

from lotwise import db
from lotwise.kern.buchen import Konflikt, Regelverstoss
from lotwise.kurse import regeln, rueckweg
from lotwise.waehrung import notierung

EINHEIT = "kurs_einheit"            # Einstellung {papier_id: [[ab, faktor], …]}
WAEHRUNG = "kurs_waehrung"          # Einstellung {papier_id: {gemeldet: gemeint}}
EINHEITEN, WAEHRUNGEN = ("prozent", "je_stueck"), ("waehrung_neu", "waehrung_alt")
ANTWORTEN = EINHEITEN + WAEHRUNGEN


def _setze_einstellung(c, name, alle):
    alle = {k: w for k, w in alle.items() if w}
    if alle:
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (name, json.dumps(alle)))
    else:
        c.execute("DELETE FROM einstellung WHERE schluessel = ?", (name,))


def einheiten(c, pid) -> list:
    """[(ab, Faktor)] in der Folge der Tage; Faktor 1: der Sprung an dem Tag ist geklärt."""
    return sorted(map(tuple, (db.einstellung(c, EINHEIT, None) or {}).get(str(pid), [])))


def faktor(stufen, tag) -> float:
    return next((f for ab, f in reversed(stufen) if ab <= tag), 1)


def gemeinte_waehrung(c, pid, gemeldet) -> str:
    return (db.einstellung(c, WAEHRUNG, None) or {}).get(str(pid), {}).get(gemeldet, gemeldet)


def in_prozent(c, pid) -> bool:
    """Führt Lotwise die Kurse dieses Papiers in Prozent vom Nennwert? Wie reihen._Kurse."""
    return c.execute("SELECT 1 FROM papier WHERE id = ? AND (art = 'Anleihe' OR EXISTS (SELECT 1 FROM buchung WHERE papier_id = papier.id AND einheit = 'prozent'))",
                     (pid,)).fetchone() is not None


def _neu_bewerten(c, pid):
    from lotwise.kurse import quellen
    quellen.neu_bewerten(c, pid, dt.date.today())


def _gemeldet(p, daten):
    w = daten.get("waehrung") or p["schluessel"].rsplit(":", 1)[-1]
    if not isinstance(w, str) or len(w) != 3 or not notierung(w):              # kann aus einer eingespielten Datei stammen
        raise Regelverstoss("Mit dieser Währung kann Lotwise nicht rechnen.", {"antwort": "nicht möglich"})
    return w


def _tag(daten):
    """Der Tag, ab dem die Einheit gilt."""
    t = daten.get("tag")
    try:
        if dt.date.fromisoformat(t).isoformat() == t:
            return t
    except (TypeError, ValueError):
        pass
    raise Regelverstoss("Zu dieser Frage ist kein Tag gespeichert.", {"antwort": "nicht möglich"})


def wirken(c, p, daten, antwort):
    pid = p["papier_id"]
    if not pid:                                            # kann aus einer eingespielten Datei stammen
        raise Regelverstoss("Zu dieser Frage gehört kein Papier.", {"antwort": "nicht möglich"})
    if antwort in EINHEITEN:
        soll, tag = in_prozent(c, pid), _tag(daten)
        f = 1 if soll == (antwort == "prozent") else 100 if soll else 0.01
        alle = db.einstellung(c, EINHEIT, None) or {}
        alle[str(pid)] = sorted([x for x in alle.get(str(pid), []) if x[0] != tag] + [[tag, f]])
        _setze_einstellung(c, EINHEIT, alle)
        _neu_bewerten(c, pid)
        return
    neu, alt = _gemeldet(p, daten), c.execute("SELECT waehrung FROM papier WHERE id = ?", (pid,)).fetchone()[0]
    if antwort == "waehrung_neu":
        c.execute("UPDATE papier SET waehrung = ? WHERE id = ?", (neu, pid))
        c.execute("UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.waehrung_vorher', ?) WHERE id = ?", (alt, p["id"]))
    else:
        alle = db.einstellung(c, WAEHRUNG, None) or {}
        alle.setdefault(str(pid), {})[neu] = alt
        _setze_einstellung(c, WAEHRUNG, alle)
    from lotwise.kurse import quellen
    if pid in quellen.vorgemerkt(c):                       # ab jetzt können die Kurse passen: Die Versuche davor zählen nicht mehr
        quellen.neu_holen_vormerken(c, [pid])


def _seit(p) -> str:
    """Wann die Frage beantwortet wurde, in der Uhr von kurs.abgerufen (Ortszeit)."""
    try:
        return dt.datetime.fromisoformat(p["erledigt"]).replace(tzinfo=dt.UTC).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError):
        raise Konflikt("Seit wann diese Antwort gilt, ist nicht gespeichert. Es ist nichts geschehen.", grund="kein_rueckweg") from None


def _seither_geholte_weg(c, p, falsch) -> bool:
    """Kurse der Quelle löschen, die seit der Antwort in einer Währung gespeichert sind, für die falsch(Währung) gilt. Darunter können richtige sein:
    Was die Quelle inzwischen selbst so nennt, sieht gleich aus. Darum holt der nächste passende Abruf die ganze Historie. Hat der Nutzer seither über
    einen davon entschieden, geht diese Antwort vor: Mit dem Kurs ginge sie verloren, und niemand fragte noch einmal. Lässt sie sich selbst nicht
    mehr zurücknehmen, stünde die Währung für immer fest: Dann geht sie mit verloren, und das Ergebnis ist True.

    `faktor_bank` entsteht auch von selbst; als Entscheidung zählt es nur, wenn eine beantwortete Frage den Tag geändert hat."""
    from lotwise.abgleich import bank
    from lotwise.kurse import quellen
    pid, seit = p["papier_id"], _seit(p)
    zeilen = [z for z in c.execute("SELECT datum, waehrung, grund FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' AND abgerufen >= ?", (pid, seit)).fetchall()
              if falsch(z[1])]
    weg = {w for _, w, _ in zeilen}
    tage, ohne_rueckweg = rueckweg.entschieden(c, pid)
    if any(g in ("pruefliste", bank.FAKTOR_GRUND) and (t, "yahoo") in tage for t, _, g in zeilen):
        raise Konflikt("Du hast danach noch über einen Kurs dieses Papiers entschieden. Es ist nichts geschehen. Nimm zuerst diese Antwort zurück.",
                       grund="kurse_geaendert")
    bankkurse = ohne_rueckweg and c.execute("SELECT 1 FROM kurs WHERE papier_id = ? AND quelle = 'hand' AND grund = ?", (pid, bank.BANKKURS_GRUND)).fetchone()
    verworfen = any(g == "pruefliste" or g == bank.FAKTOR_GRUND and bankkurse for _, _, g in zeilen)
    quellen.neu_holen_vormerken(c, [pid])               # auch ohne Gelöschtes: Unter der falschen Antwort kann der Lauf Tage abgewiesen haben
    if not weg:
        return False
    c.executemany("DELETE FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' AND abgerufen >= ? AND waehrung = ?", [(pid, seit, w) for w in weg])
    c.execute("UPDATE abgleich SET kursabweichung = NULL WHERE papier_id = ?", (pid,))
    _neu_bewerten(c, pid)
    return verworfen


def zurueck(c, p):
    """Die Festlegung aus der Antwort auf diese Frage gilt nicht mehr. True: Eine spätere Entscheidung zu einem Kurs ging dabei mit verloren."""
    if p["loesung"] not in ANTWORTEN:
        return
    pid, daten = p["papier_id"], json.loads(p["daten"] or "{}")
    if not pid:
        raise Konflikt("Zu dieser Frage gehört kein Papier. Es ist nichts geschehen.", grund="kein_rueckweg")
    try:
        angabe = _tag(daten) if p["loesung"] in EINHEITEN else _gemeldet(p, daten)
    except Regelverstoss:
        raise Konflikt("Was diese Antwort festgelegt hat, ist nicht lesbar gespeichert. Es ist nichts geschehen.", grund="kein_rueckweg") from None
    if p["loesung"] in EINHEITEN:
        alle = db.einstellung(c, EINHEIT, None) or {}
        alle[str(pid)] = [x for x in alle.get(str(pid), []) if x[0] != angabe]
        _setze_einstellung(c, EINHEIT, alle)
        _neu_bewerten(c, pid)
    elif p["loesung"] == "waehrung_neu":
        alt = daten.get("waehrung_vorher")                 # kann aus einer eingespielten Datei stammen
        if not isinstance(alt, str) or not notierung(alt):
            raise Konflikt("Die Währung vor dieser Antwort ist nicht gespeichert. Es ist nichts geschehen.", grund="kein_rueckweg")
        c.execute("UPDATE papier SET waehrung = ? WHERE id = ?", (alt, pid))
        c.execute("UPDATE pruefpunkt SET daten = json_remove(daten, '$.waehrung_vorher') WHERE id = ?", (p["id"],))
        return _seither_geholte_weg(c, p, lambda w: not regeln.gleiche_waehrung(w, alt))
    elif p["loesung"] == "waehrung_alt":
        alle = db.einstellung(c, WAEHRUNG, None) or {}
        gemeint = alle.get(str(pid), {}).pop(angabe, None)
        _setze_einstellung(c, WAEHRUNG, alle)
        return _seither_geholte_weg(c, p, lambda w: w == gemeint)

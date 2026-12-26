"""Ist es noch dasselbe Papier? Kürzel werden neu vergeben; dann kämen unter dem alten Kürzel still die Kurse eines fremden Papiers.

Je Papier merkt sich die Einstellung HERKUNFT, was die Quelle zuletzt unter seinem Kürzel gemeldet hat (Namen, Handelsplatz).
Verglichen wird dazu der Rohkurs an den Tagen, die schon in derselben Währung gespeichert sind:
- Kurse stimmen überein: dasselbe Papier, auch wenn es umbenannt wurde oder die Quelle den Handelsplatz anders schreibt.
- Kurse weichen an den meisten Tagen weit ab: ein anderes. Ausgenommen ein fester Faktor, der nach Einheit (100) oder Split aussieht;
  dafür gibt es eigene Regeln (regeln.py).
- in einer anderen Währung sagt die Höhe nichts, aber der Verlauf: Beim selben Papier ändert sich das Verhältnis von Tag zu Tag nur wie der Devisenkurs.
- zu wenige gemeinsame Tage oder kein klares Bild: es zählt, ob Name und Handelsplatz gleich geblieben sind.
Ein anderes Papier: keine Kurse übernehmen, Prüfpunkt `kurs_unplausibel` / `anderes_papier`. Die Währung prüft quellen._papier_speichern."""
import datetime as dt
import json
import statistics

from lotwise import db
from lotwise.kurse import regeln

HERKUNFT = "kurs_herkunft"     # Einstellung {papier_id: {symbol, namen, boerse, ab}}; ab: nur spätere Tage vergleichen
UNTERART = "anderes_papier"
MIN_TAGE = 3                   # so viele gemeinsame Tage braucht ein Urteil über die Kurse
GLEICH = 0.05                  # Abweichung am mittleren Tag bis hier: dasselbe Papier
ANDERS = 0.20                  # an den meisten Tagen darüber: ein anderes
RUHIG = 0.01                   # so weit ändert sich ein Devisenkurs am mittleren Tag nie; das Verhältnis zweier Papiere tut es
PAUSE = 7                      # nur Tage, die höchstens so weit auseinander liegen: Über Wochen bewegt sich auch der Devisenkurs
FAKTOREN = (100, 1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 25, 30, 40, 50)   # Einheit und übliche Splits


def _alle(c) -> dict:
    return db.einstellung(c, HERKUNFT, None) or {}


def _merken(c, pid, eintrag):
    alle = _alle(c)
    if alle.get(str(pid)) != eintrag:
        alle[str(pid)] = eintrag
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (HERKUNFT, json.dumps(alle, ensure_ascii=False)))


def eintrag(c, pid):
    return _alle(c).get(str(pid))


def _kurse_gleich(c, p, punkte, splits, ab, waehrung):
    """True: dieselben Kurse, False: andere, None: nicht zu entscheiden. Fehlte beim Speichern ein Split, den die Quelle jetzt meldet
    (quellen._historie_berichtigen), wird er vorher herausgerechnet, je Tag."""
    alt = dict(c.execute("""SELECT datum, coalesce(roh, kurs) FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' AND symbol = ?
                            AND status <> 'vorlaeufig' AND datum > ? AND upper(waehrung) = upper(?)""", (p["id"], p["symbol"], ab or "", waehrung)).fetchall())
    verh = [(v := k / alt[t]) / regeln.split_faktor(v, t, splits) for t, k in punkte if t in alt]
    if len(verh) < MIN_TAGE:
        return False if _anderer_verlauf(c, p, punkte, ab, waehrung) else None
    mitte = statistics.median(verh)
    if abs(mitte - 1) <= GLEICH:
        return True
    if max(verh) / min(verh) - 1 <= 0.01 and any(abs(max(mitte, 1 / mitte) / f - 1) <= 0.01 for f in FAKTOREN):
        return True                                  # an jedem Tag derselbe Faktor: Einheit oder Split, kein anderes Papier
    return False if sum(abs(v - 1) > ANDERS for v in verh) * 2 > len(verh) else None


def _anderer_verlauf(c, p, punkte, ab, waehrung) -> bool:
    """Gespeichert ist eine andere Währung: Schwankt das Verhältnis der Kurse von Tag zu Tag stärker als ein Devisenkurs? Ein Split oder ein Wechsel der
    Einheit ist nur ein einzelner Sprung und fällt in der Mitte nicht auf."""
    je = {}
    for t, w, k in c.execute("""SELECT datum, upper(waehrung), coalesce(roh, kurs) FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' AND symbol = ?
                                AND status <> 'vorlaeufig' AND datum > ? AND upper(waehrung) <> upper(?)""", (p["id"], p["symbol"], ab or "", waehrung)):
        je[t] = w, k
    tage = [(dt.date.fromisoformat(t), je[t][0], k / je[t][1]) for t, k in sorted(punkte) if t in je]
    spruenge = [abs(b / a - 1) for (s, v, a), (t, w, b) in zip(tage, tage[1:]) if v == w and (t - s).days <= PAUSE]
    return len(spruenge) >= MIN_TAGE and statistics.median(spruenge) > RUHIG


def _text(p, alt, neu):
    name = lambda x: f"„{x['namen'][0]}“" if x and x["namen"] else "ein anderes Papier"          # noqa: E731
    if alt and alt["namen"] and neu["namen"] and not set(alt["namen"]) & set(neu["namen"]):
        was = f"meldet die Kursquelle jetzt {name(neu)} statt {name(alt)}"
    elif alt and alt["boerse"] and neu["boerse"] and alt["boerse"] != neu["boerse"]:
        was = f"meldet die Kursquelle jetzt den Handelsplatz {neu['boerse']} statt {alt['boerse']}"
    else:
        was = "meldet die Kursquelle für schon bekannte Tage ganz andere Kurse als bisher"
    return (f"Unter dem Kürzel {p['symbol']} {was}. Neue Kurse werden nicht übernommen, die bisherigen bleiben. "
            "„Kurs ist richtig“ übernimmt sie ab jetzt; ist es ein anderes Papier, sperre die Kurse und ändere die Kursquelle.")


def dasselbe_papier(c, p, ch, heute) -> bool:
    """Vor dem Speichern: darf die Antwort `ch` (quellen.chart) zu Papier `p`? Merkt sich die Herkunft oder stellt die Frage."""
    pid, alt = p["id"], _alle(c).get(str(p["id"]))
    if alt and alt["symbol"] != p["symbol"]:
        alt = None                                   # Kürzel geändert: neuer Anfang
    neu = {"symbol": p["symbol"], "namen": ch["namen"], "boerse": ch["boerse"]}
    gleich = _kurse_gleich(c, p, ch["punkte"], ch["splits"], alt and alt["ab"], ch["waehrung"])
    if gleich is None:
        gleich = not alt or not (alt["namen"] and neu["namen"] and not set(alt["namen"]) & set(neu["namen"])
                                 or alt["boerse"] and neu["boerse"] and alt["boerse"] != neu["boerse"])
    if gleich:
        _merken(c, pid, {"symbol": p["symbol"], "namen": neu["namen"] or (alt or neu)["namen"], "boerse": neu["boerse"] or (alt or neu)["boerse"],
                         "ab": alt["ab"] if alt else None})
        c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                     WHERE papier_id = ? AND unterart = ? AND status = 'offen'""", (pid, UNTERART))
        return True
    if not p.get("ist_index"):                       # Vergleichsindex: keine Prüffrage, die Kurse bleiben stehen
        tag = ch["punkte"][-1][0] if ch["punkte"] else heute.isoformat()
        kennung = "|".join([p["symbol"], *neu["namen"], neu["boerse"] or "", (alt or {}).get("ab") or ""])
        c.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kurs_unplausibel', ?, ?, ?, ?, ?)
                     ON CONFLICT(schluessel) DO UPDATE SET status = 'offen', loesung = NULL, erledigt = NULL, text = excluded.text,
                       daten = excluded.daten WHERE pruefpunkt.status = 'offen' OR pruefpunkt.loesung = 'von selbst'""",
                  (UNTERART, f"kurs_unplausibel:{UNTERART}:{pid}:{kennung}", pid, _text(p, alt, neu),
                   json.dumps({"tag": tag, "herkunft": neu, **({"kurs": ch["punkte"][-1][1], "waehrung": ch["waehrung"]} if ch["punkte"] else {})}, ensure_ascii=False)))
    return False


def beantwortet(c, pid, daten, antwort):
    """`kurs_ok`: ab dem Tag der Frage gilt die neue Herkunft. `sperren`: nichts zu tun, die fremden Kurse kamen nie herein."""
    if antwort == "kurs_ok":
        _merken(c, pid, {**daten["herkunft"], "ab": daten["tag"]})


def zuruecknehmen(c, pid, daten, alt) -> bool:
    """`kurs_ok` gilt nicht mehr: wieder der Eintrag davor. False: Inzwischen gilt schon ein anderer, dann ändert sich nichts."""
    if eintrag(c, pid) != {**daten["herkunft"], "ab": daten["tag"]} or not (
            alt is None or isinstance(alt, dict) and {"symbol", "namen", "boerse", "ab"} == set(alt) and isinstance(alt["namen"], list)):
        return False
    alle = _alle(c)
    alle.pop(str(pid))
    if alt:
        alle[str(pid)] = alt
    if alle:
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (HERKUNFT, json.dumps(alle, ensure_ascii=False)))
    else:
        c.execute("DELETE FROM einstellung WHERE schluessel = ?", (HERKUNFT,))
    return True

"""Was der Nutzer zu Belegen entschieden hat: beantwortete Fragen, korrigierte und zurückgenommene Buchungen. Ändert sich die Zuordnung einer
Nummer, werden ihre Belege neu entschieden (zuordnung.aendern). Dabei soll nichts davon still verloren gehen: Eine zurückgenommene Buchung entsteht
neu, aber zurückgenommen (`merken`, `noch_zurueckgenommen`), und eine beantwortete Frage stellt sich noch einmal (`noch_einmal_fragen`)."""
import json
import re

from lotwise import db
from lotwise.einlesen import pruefliste
from lotwise.kern import buchen

ZURUECKGENOMMEN = "zurueckgenommene_belege"     # Einstellung {"<Dokument>:<Position oder 0>": Korrektur}: bis der Beleg wieder gebucht ist
NUMMERN = "(schluessel LIKE 'neues_%' OR schluessel LIKE 'unbekanntes_papier:%')"        # diese Antworten bleiben, wenn sich eine Zuordnung ändert


def _platz(x):
    return ",".join("?" * len(x)) or "NULL"


def entschieden(c, doks) -> bool:
    """Hat der Nutzer zu diesen Belegen eine Frage beantwortet (außer nach einer Nummer oder einem Papier, das gilt auch mit einer anderen Zuordnung),
    eine Buchung daraus geändert oder zurückgenommen, oder eine Buchung angelegt, die auf eine von ihnen verweist?"""
    from lotwise.einlesen import annahme, konto, offen
    from lotwise.kurse import splits
    doks = sorted(doks)
    buchungen = c.execute(f"""SELECT DISTINCT b.id, b.aktiv FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id
                              WHERE z.dokument_id IN ({_platz(doks)})""", doks).fetchall()
    ids = [b[0] for b in buchungen]
    if any(not aktiv or offen._korrigiert(c, bid) for bid, aktiv in buchungen):
        return True
    if c.execute(f"SELECT 1 FROM buchung WHERE quelle <> 'import' AND (storno_von IN ({_platz(ids)}) OR gehoert_zu IN ({_platz(ids)})) LIMIT 1", (*ids, *ids)).fetchone():
        return True
    if c.execute(f"SELECT 1 FROM dokument WHERE id IN ({_platz(doks)}) AND zustand = 'ignoriert' AND grund IN (?, ?)", (*doks, *annahme.NUTZER_IGNORIERT)).fetchone():
        return True
    if c.execute(f"""SELECT 1 FROM pruefpunkt WHERE (dokument_id IN ({_platz(doks)}) OR buchung_id IN ({_platz(ids)}))
                     AND (status <> 'offen' AND coalesce(loesung, '') NOT IN ('von selbst', ?) AND coalesce(unterart, '') <> 'ignoriertes_depot'
                          OR status = 'offen' AND json_extract(daten, '$.selbst_zurueck') IS NOT NULL)
                     AND NOT {NUMMERN} LIMIT 1""", [*doks, *ids, splits.SELBST]).fetchone():
        return True
    return any(int(k.split(":")[0]) in doks for k in {**(db.einstellung(c, konto.ENTSCHIEDEN, None) or {}), **(db.einstellung(c, ZURUECKGENOMMEN, None) or {})})


def form_ok(w) -> bool:
    return isinstance(w, dict) and all(re.fullmatch(r"[0-9]{1,15}:-?[0-9]{1,9}", k) and type(v) is int for k, v in w.items())


def _setzen(c, karte):
    if karte:
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (ZURUECKGENOMMEN, json.dumps(karte)))
    else:
        c.execute("DELETE FROM einstellung WHERE schluessel = ?", (ZURUECKGENOMMEN,))


def merken(c, doks):
    """Bevor sich an diesen Belegen etwas ändert: Welche Vorgänge hat der Nutzer zurückgenommen? Wer selbst etwas zurücknimmt, löst auch den Bezug;
    hängt ein Vorgang nur noch an Buchungen außer Kraft, war es der Nutzer."""
    alt = db.einstellung(c, ZURUECKGENOMMEN, None) or {}
    neu = {f"{dok}:{pos or 0}": k for dok, pos, k in c.execute(f"""SELECT z.dokument_id, z.position,
            max((SELECT max(k.id) FROM korrektur k WHERE k.buchung_id = b.id AND k.feld = 'aktiv' AND k.wert_neu = '0')) FROM beleg_bezug z
            JOIN buchung b ON b.id = z.buchung_id WHERE z.dokument_id IN ({_platz(doks)}) AND z.rolle IN ('haupt', 'teil') AND b.quelle = 'import'
            GROUP BY z.dokument_id, z.position HAVING max(b.aktiv) = 0 AND max(b.ersetzt_durch) IS NULL""", doks) if k is not None}
    if neu:
        _setzen(c, {**alt, **neu})


def vergessen(c, dok, position=None):
    """Der Nutzer beantwortet eine Frage zu diesem Beleg (oder zu einer Zeile darin): Was er jetzt sagt, gilt."""
    alt = db.einstellung(c, ZURUECKGENOMMEN, None) if dok is not None else None
    if alt and (neu := {k: v for k, v in alt.items() if k.split(":")[0] != str(dok) or position is not None and k != f"{dok}:{position}"}) != alt:
        _setzen(c, neu)


def noch_zurueckgenommen(c, dok, position, ergebnis_buchen) -> dict | None:
    """Hatte der Nutzer diesen Vorgang zurückgenommen, ihn buchen und gleich wieder zurücknehmen, mit seinem Grund von damals. Sonst None."""
    karte, k = db.einstellung(c, ZURUECKGENOMMEN, None) or {}, f"{dok}:{position or 0}"
    if k not in karte:
        return None
    r = ergebnis_buchen()
    if r["ergebnis"] == "neu_gebucht":
        (grund,) = c.execute("SELECT grund FROM korrektur WHERE id = ?", (karte.pop(k),)).fetchone() or (None,)
        for bid in r["buchungen"]:
            buchen.ausser_kraft(c, bid, grund, ueberverkauf_pruefen=False)
        _setzen(c, karte)
    return r


def noch_einmal_fragen(c, dok):
    """Antworten, die über einen eben gelösten Bezug wirkten, gelten nicht mehr: Besteht der Grund der Frage weiter, steht sie wieder da, und Lotwise
    beantwortet sie nicht selbst. Was über die Frage wirkt (ignorieren, so buchen, Beleg stimmt), gilt weiter."""
    for (pid,) in c.execute(f"""SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status <> 'offen' AND schluessel LIKE ? AND schluessel NOT LIKE '%#%'
            AND NOT {NUMMERN} AND coalesce(loesung, '') NOT IN ('von selbst', 'ignorieren', 'kommt_nicht', 'so_buchen', 'beleg_stimmt', 'ablegen')
            AND coalesce(unterart, '') NOT IN ('neu_gelesen', 'derselbe_umsatz')
            AND NOT (loesung = 'behalten' AND (art <> 'doppelt_verdacht' OR unterart = 'zusammenfassung'))""", (dok, f"%dok:{dok}%")).fetchall():
        c.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', daten = json_remove(coalesce(daten, '{}'), '$.selbst') WHERE id = ?", (pid,))
        pruefliste.wieder_offen(c, pid, pruefliste.NOCH_EINMAL)

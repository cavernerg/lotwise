"""Beleg und Buchung nennen verschiedene Werte: Der Nutzer nimmt die einen oder behält die anderen (api_formate 6).

- `fassung_neu`: Der neue Beleg gilt. Die Buchung bekommt seine Werte als Korrektur, er liegt als weitere Fassung bei ihrem Beleg.
- `fassung_alt`: Der vorhandene Beleg gilt. Der neue liegt nur dabei, gebucht ist wie vorher.
- `laut_beleg`: Die Buchung bekommt die Werte dieses Belegs als Korrektur. Hängt schon ein anderer an ihr, bestätigt er sie zusätzlich;
  ist sie zurückgenommen, zählt sie damit wieder.
- `behalten`: Die Buchung bleibt, wie sie ist; die Frage ist beantwortet.

Angeboten wird nur, was eindeutig ist: ein Beleg mit einem Vorgang und genau eine wirksame Buchung dazu, gleiches Depot, Papier und
gleiche Art. Der Rückweg: `rueckgaengig` nimmt die Korrekturen zurück, `wieder_oeffnen` alles, was nichts geändert hat."""
import json

from lotwise.kern import buchen
from lotwise.kern.ableitung import BELEGFELDER

FASSUNG = ("fassung_neu", "fassung_alt", "auszug_neu")
ANTWORTEN = (*FASSUNG, "laut_beleg", "behalten")
FEST = ("depot_id", "papier_id", "art")            # weicht das ab, ist es ein anderer Vorgang und keine Korrektur


def _buchung(c, dok) -> dict | None:
    """Die eine wirksame Buchung aus diesem Beleg; None bei keiner, mehreren oder einer zurückgenommenen."""
    r = c.execute("SELECT b.* FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id WHERE z.dokument_id = ? AND z.rolle = 'haupt'", (dok,)).fetchall()
    return dict(r[0]) if len(r) == 1 and r[0]["aktiv"] else None


def _tote(c, daten) -> dict | None:
    """Die eine zurückgenommene Buchung dieses Belegs, nach der die Frage fragt; keine, wenn er noch an anderen hängt."""
    ids = daten.get("ausser_kraft")
    if isinstance(ids, list) and len(ids) == 1 and c.execute("""SELECT count(*) FROM beleg_bezug WHERE dokument_id IN
            (SELECT dokument_id FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'haupt')""", (ids[0],)).fetchone()[0] != 1:
        return None
    r = c.execute("SELECT * FROM buchung WHERE id = ? AND aktiv = 0", (ids[0],)).fetchone() if isinstance(ids, list) and len(ids) == 1 else None
    return r and dict(r)


def _schon_belegt(c, p, daten) -> dict | None:
    """Die eine Buchung, die derselbe Vorgang sein kann und schon ihren Beleg hat: „gleich“ bestätigte sie nur und änderte nichts."""
    ids = _eigene(c, p, daten)
    r = c.execute("SELECT * FROM buchung WHERE id = ?", (ids[0],)).fetchone() if len(ids) == 1 else None
    return dict(r) if r and (r["quelle"] not in ("hand", "datei", "altbestand") or c.execute(
        "SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'haupt'", (r["id"],)).fetchone()) else None


def aenderungen(c, ist, dok, ganz=False) -> dict | None:
    """Was sich an der Buchung ändert, wenn sie die Werte dieses Belegs bekommt (Felder der Schnittstelle); None, wenn er sich nicht
    vergleichen lässt. ganz: Die Buchung steht für den ganzen Beleg, auch für eine Zusammenfassung."""
    from lotwise.einlesen import buchen_aus_extrakt as bx, depots
    e = bx.jungster_extrakt(c, dok)[1] or {}
    v = e.get("vorgaenge") or []
    if len(v) != 1 or v[0].get("storno") or v[0].get("zusammenfassung") and not ganz:
        return None
    try:
        soll, fehler = buchen.aus_api(c, {**bx.buchung_aus(c, e, v[0], depots.depot_zu(c, e.get("depot_nummer"))), "quelle": "import"})
    except (bx.Problem, bx.Ignoriert, *bx.UNVERWERTBAR):
        return None
    if fehler or any(soll.get(f) != ist[f] for f in FEST):
        return None
    return {buchen.SPALTE_ZU_API[f]: buchen._api_wert(f, soll[f]) for f in BELEGFELDER
            if f not in FEST and f in buchen.SPALTE_ZU_API and soll.get(f) is not None and soll[f] != ist[f]}


def _auszug_tauschbar(c, dok, ander) -> bool:
    """Beide sind Auszüge desselben Zeitraums, und jede Zeile zu Wertpapieren steht in beiden gleich an derselben Stelle: Dann hängen
    alle Buchungen weiter richtig, wenn der andere gilt."""
    from lotwise.einlesen import buchen_aus_extrakt as bx, schluessel
    a, b = (bx.jungster_extrakt(c, d)[1] or {} for d in (dok, ander))
    kopf = lambda e: [(e.get("auszug") or {}).get(f) for f in ("konto", "waehrung", "von", "bis")]        # noqa: E731
    zeilen = lambda e: [{k: w for k, w in u.items() if k != "quelle"} for u in e.get("konto_umsaetze") or [] if schluessel.relevant(u)]        # noqa: E731
    return kopf(a) == kopf(b) and zeilen(a) == zeilen(b)


def _eigene(c, p, daten) -> list[int]:
    """Buchungen, die derselbe Vorgang sein können und mitzählen: Bei ihnen können die eingetragenen Werte bleiben. Hat eine schon ihren
    Beleg, ist das der einzige Weg, denn ein zweiter Beleg ändert sie nicht."""
    ids = [k["buchung_id"] for k in daten.get("kandidaten") or [] if isinstance(k, dict) and isinstance(k.get("buchung_id"), int)]
    return [i for i in dict.fromkeys(ids) if c.execute("SELECT 1 FROM buchung WHERE id = ? AND aktiv = 1", (i,)).fetchone()]


def zusatz(c, p) -> list[str]:
    """Antworten dieser einen Frage neben denen ihrer Art (pruefliste.antworten_zu)."""
    from lotwise.einlesen import buchen_aus_extrakt as bx
    daten, dok = json.loads(p["daten"] or "{}"), p["dokument_id"]
    if p["status"] != "offen" or not dok:
        return []
    if daten.get("ausser_kraft"):
        tot = _tote(c, daten) if p["unterart"] == "luecke" and daten.get("position") is None else None
        return ["laut_beleg"] if tot and aenderungen(c, tot, dok, ganz=True) else []
    if p["art"] == "doppelt_verdacht" and p["unterart"] in (None, "kandidat", "locker", "geloest"):
        ist = _schon_belegt(c, p, daten) if daten.get("position") is None else None
        return ([] if not _eigene(c, p, daten) else ["laut_beleg", "behalten"] if ist and aenderungen(c, ist, dok) else ["behalten"])
    if daten.get("position") is not None:
        return []
    if p["unterart"] == "zusammenfassung":            # meine Werte bleiben, auch wenn der Beleg mehr umfasst
        return ["behalten"] if _eigene(c, p, daten) else []
    if p["unterart"] == "fassung" and daten.get("dokument_id"):
        ander = bx.wurzel(c, daten["dokument_id"])
        if c.execute("SELECT count(*) FROM dokument WHERE id IN (?, ?) AND belegart = 'kontoauszug'", (dok, ander)).fetchone()[0] == 2:
            return (["auszug_neu"] if _auszug_tauschbar(c, dok, ander) else []) + ["fassung_alt"]
        ist = _buchung(c, bx.wurzel(c, daten["dokument_id"]))
        neu = ist and aenderungen(c, ist, dok)
        return [] if neu is None else ["fassung_neu", "fassung_alt"] if neu else ["fassung_alt"]
    if p["unterart"] == "luecke" and daten.get("grund") == "abweichung":
        ist = _buchung(c, dok)
        return [] if ist is None else (["laut_beleg"] if aenderungen(c, ist, dok) else []) + ["behalten"]
    return []


def dazulegen(c, p, dok, ziel):
    """dok wird mit allen seinen Fassungen eine weitere Fassung von ziel; mitgenommene stehen in der Frage, für den Rückweg."""
    zustand = c.execute("SELECT zustand FROM dokument WHERE id = ?", (ziel,)).fetchone()[0]
    mit = [r[0] for r in c.execute("SELECT id FROM dokument WHERE fassung_von = ? ORDER BY id", (dok,))]
    c.execute("DELETE FROM beleg_schluessel WHERE dokument_id = ?", (dok,))
    c.execute(f"UPDATE dokument SET fassung_von = ?, zustand = ? WHERE id IN ({','.join('?' * (len(mit) + 1))})", (ziel, zustand, dok, *mit))
    if mit:
        c.execute("UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.mitgenommen', json(?)) WHERE id = ?", (json.dumps(mit), p["id"]))


def _behalten(c, p, werte) -> list[int]:
    """Der Beleg gehört zu dieser Buchung und bestätigt sie; ihre Werte bleiben. Merkt sich die Buchung in der Frage, für den Rückweg."""
    from lotwise.einlesen import buchen_aus_extrakt as bx
    daten = json.loads(p["daten"] or "{}")
    moeglich, ids = _eigene(c, p, daten), (werte or {}).get("buchung_ids")
    if ids is None and len(moeglich) == 1:
        ids = moeglich
    if not isinstance(ids, list) or len(ids) != 1 or ids[0] not in moeglich or isinstance(ids[0], bool):
        raise buchen.Regelverstoss("Welche Buchung ist derselbe Vorgang?", {"buchung_ids": "eine von " + ", ".join(map(str, moeglich))})
    c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?, 'bestaetigung')",
              (ids[0], p["dokument_id"], bx.jungster_extrakt(c, p["dokument_id"])[0], daten.get("position")))
    if daten.get("position") is None:            # sonst ist nur dieser eine Vorgang des Belegs entschieden
        c.execute("UPDATE dokument SET zustand = 'gebucht', grund = NULL WHERE id = ?", (p["dokument_id"],))
    c.execute("UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.behalten', ?) WHERE id = ?", (ids[0], p["id"]))
    return ids


def wirken(c, p, antwort, grund, werte=None) -> list[int]:
    from lotwise.einlesen import buchen_aus_extrakt as bx
    dok, daten = p["dokument_id"], json.loads(p["daten"] or "{}")
    if antwort in FASSUNG:
        if c.execute("SELECT 1 FROM beleg_bezug WHERE dokument_id = ?", (dok,)).fetchone():
            raise buchen.Regelverstoss("Der Beleg hängt an einer Buchung und kann keine Fassung werden.", {"antwort": "nicht möglich"})
        ziel = bx.wurzel(c, daten["dokument_id"])
        ist = _buchung(c, ziel)
        if antwort == "fassung_neu":
            buchen.korrigieren(c, ist["id"], aenderungen(c, ist, dok), grund)
        dazulegen(c, p, dok, ziel)
        return [ist["id"]] if antwort == "fassung_neu" else []
    if p["art"] == "doppelt_verdacht":
        ids = _behalten(c, p, werte)
        if antwort == "laut_beleg":
            buchen.korrigieren(c, ids[0], aenderungen(c, _schon_belegt(c, p, daten), dok), grund)
        return ids
    if daten.get("ausser_kraft"):
        tot = _tote(c, daten)
        neu = aenderungen(c, tot, dok, ganz=True)
        bx.wieder_in_kraft(c, [tot["id"]], grund)
        buchen.korrigieren(c, tot["id"], neu, grund)
        c.execute("UPDATE dokument SET zustand = 'gebucht', grund = NULL WHERE id = ? AND fassung_von IS NULL", (dok,))
        return [tot["id"]]
    if p["unterart"] == "neu_gelesen":
        from lotwise.einlesen import zweimal
        zweimal._wieder_verbinden(c, p)
        return []
    ist = _buchung(c, dok)
    if antwort == "laut_beleg":
        buchen.korrigieren(c, ist["id"], aenderungen(c, ist, dok), grund)
    c.execute("UPDATE dokument SET zustand = 'gebucht', grund = NULL WHERE id = ? AND fassung_von IS NULL", (dok,))      # entschieden, auch wenn die Werte abweichen
    return [ist["id"]] if antwort == "laut_beleg" else []


def zurueck(c, p):
    """Eine dazugelegte Fassung ist wieder ein eigener, offener Beleg; ihre Schlüssel vergibt das nächste Entscheiden."""
    daten = json.loads(p["daten"] or "{}")
    if p["art"] == "doppelt_verdacht" and p["loesung"] in ("behalten", "laut_beleg"):
        c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ? AND position IS ? AND rolle = 'bestaetigung'",
                  (daten.get("behalten"), p["dokument_id"], daten.get("position")))
        c.execute("UPDATE pruefpunkt SET daten = json_remove(daten, '$.behalten') WHERE id = ?", (p["id"],))
        return
    if p["loesung"] not in FASSUNG:
        return
    mit, ziel = daten.get("mitgenommen") or [], c.execute("SELECT fassung_von FROM dokument WHERE id = ?", (p["dokument_id"],)).fetchone()[0]
    c.execute("UPDATE dokument SET fassung_von = NULL, zustand = 'pruefung', grund = NULL WHERE id = ?", (p["dokument_id"],))
    for d in mit:
        c.execute("UPDATE dokument SET fassung_von = ? WHERE id = ?", (p["dokument_id"], d))
    if mit:
        c.execute("UPDATE pruefpunkt SET daten = json_remove(daten, '$.mitgenommen') WHERE id = ?", (p["id"],))
    if p["loesung"] == "auszug_neu" and ziel:       # der frühere Auszug gilt wieder
        from lotwise.einlesen import bewegungen
        bewegungen.versuchen(c, ziel)

"""Zuordnung einer Depot- oder Kontonummer nachträglich ändern (Einstellungen › Zuordnungen).

Eine falsch zugeordnete Nummer (z. B. ein Konto versehentlich als neues Depot angelegt) lässt sich umhängen, ignorieren oder
wieder freigeben (dann kommt die Frage wieder). Die Belege mit dieser Nummer werden neu entschieden: was das Einlesen aus ihnen
automatisch gebucht hat, wird außer Kraft gesetzt (mit Verlauf) und im richtigen Depot neu gebucht. Geht dabei etwas verloren
(von Hand korrigierte Buchung) oder bliebe ein Verkauf ohne Bestand, lehnt der Server ab und nennt die Buchungen; mit einer
Handeingabe verknüpfte Belege werden nur mit `trotzdem` gelöst (die Handeingabe bleibt, wie sie eingetragen war). Was der Nutzer
zurückgenommen hat, entsteht zurückgenommen neu, und was er beantwortet hat, wird noch einmal gefragt (von_hand.py). Sein Storno, sein Bezugsrecht und
eine Kontozeile eines anderen Belegs ziehen auf die neue Buchung um (verweise.py)."""
import json

from lotwise import db
from lotwise.einlesen import annahme, buchen_aus_extrakt as bx, depots, offen, pruefliste, schluessel, selbst, verweise, von_hand
from lotwise.kern import buchen, verknuepfen
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss
from lotwise.kurse import splits

GRUND = verweise.GRUND
NUTZER_IGNORIERT = ("ignoriert (Prüfliste)", "mehrere Belege, einzeln hochgeladen")


FREI = object()            # Ziel „wieder unbekannt“ (die Frage kommt wieder)


class _Vorschau(Exception):
    pass


def _finden(c, kennung):
    for z in depots.zuordnungen(c):
        if z["id"] == kennung and z["art"] in ("depot", "konto"):
            n = z.get("nummer_voll") or _voll(c, z["art"], kennung)
            return z["art"], n, z["ziel"]
    raise NichtGefunden("Zuordnung nicht gefunden")


def _voll(c, art, kennung):
    kandidaten = depots._ignoriert(c) + [n for (j,) in c.execute("SELECT bank_nummern FROM depot") for n in json.loads(j)] \
        if art == "depot" else list(db.einstellung(c, "verrechnungskonten", {}))
    return next(n for n in kandidaten if depots._kennung(art, n) == kennung)


def _belege(c, nummer):
    """Dokumente (keine Fassungen), auf denen die Nummer steht, in der Reihenfolge des Einlesens."""
    aus = []
    for dok, daten in c.execute("""SELECT d.id, x.daten FROM dokument d JOIN extrakt x ON x.dokument_id = d.id
                                   AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
                                   WHERE d.fassung_von IS NULL AND NOT (d.zustand = 'ignoriert' AND d.grund IN (?, ?))""",
                                NUTZER_IGNORIERT).fetchall():
        e = json.loads(daten)
        if nummer in depots._nummern(e):
            aus.append((dok, e))
    return [d for d, _ in sorted(aus, key=lambda x: schluessel.reihenfolge(x[1]) + (x[0],))]


def _folgen(c, doks):
    """Buchungen, die an diesen Belegen hängen: (automatisch gebuchte, mit Handeingabe verknüpfte, Bestätigungen anderer)."""
    platz = ",".join("?" * len(doks)) or "NULL"
    auto, hand, bestaetigt, hindernisse = set(), set(), set(), []
    for bid, dok, rolle, quelle, aktiv in c.execute(f"""SELECT z.buchung_id, z.dokument_id, z.rolle, b.quelle, b.aktiv FROM beleg_bezug z
                                                       JOIN buchung b ON b.id = z.buchung_id WHERE z.dokument_id IN ({platz})""", doks):
        if not aktiv:
            continue
        if rolle == "bestaetigung":
            bestaetigt.add((bid, dok))
        elif quelle == "import" and not c.execute("""SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle IN ('haupt', 'teil')
                                                     AND dokument_id NOT IN ({})""".format(platz), (bid, *doks)).fetchone():
            auto.add(bid)
            if offen._korrigiert(c, bid):
                hindernisse.append({"buchung_id": bid, "grund": "korrigiert"})
        else:
            hand.add((bid, dok))
            hindernisse.append({"buchung_id": bid, "grund": "handeingabe"})
    return auto, hand, bestaetigt, hindernisse


def aendern(con, kennung, ziel=FREI, *, trotzdem=False, vorschau=False, nachlauf=None) -> dict:
    """ziel: Depot-ID, None (ignorieren) oder FREI (wieder unbekannt, die Frage kommt wieder). vorschau: nichts ändern, nur
    zählen. Antwort {"belege": n, "buchungen": m, "hindernisse": [...]} (bei vorschau) bzw. dazu "datenstand". Die Belege werden
    danach in Abschnitten neu entschieden: nachlauf() (Web: im Hintergrund), sonst hier."""
    if ziel is not FREI and ziel is not None and not isinstance(ziel, str):
        raise Regelverstoss("Ziel als Depot oder null.", {"ziel": "Depot-ID oder null"})
    if not isinstance(trotzdem, bool):
        raise Regelverstoss("trotzdem als ja/nein.", {"trotzdem": "ja oder nein"})
    aus = {}

    def fn(c):
        art, nummer, alt = _finden(c, kennung)
        if isinstance(ziel, str) and not c.execute("SELECT 1 FROM depot WHERE id = ?", (ziel,)).fetchone():
            raise Regelverstoss("Depot unbekannt.", {"ziel": "unbekannt"})
        doks = _belege(c, nummer)
        auto, hand, bestaetigt, hindernisse = _folgen(c, doks)
        hindernisse += verweise.merken(c, auto, doks)
        aus.update(belege=len(doks), buchungen=len(auto) + len(hand), hindernisse=hindernisse)
        verloren = [h for h in hindernisse if h["grund"] in ("korrigiert", "verweis")]
        if not vorschau and (verloren or (hindernisse and not trotzdem)):
            raise Konflikt("Die Änderung hätte Folgen für Buchungen, die von Hand korrigiert oder von Hand eingetragen "
                           "sind." + (" Diese Korrekturen, Stornos und Verweise zuerst zurücknehmen." if verloren else " Mit „trotzdem“ werden die Belege von "
                                                                               "den Buchungen von Hand gelöst; diese bleiben, wie eingetragen."),
                           grund="zuordnung_hat_folgen", hindernisse=hindernisse, trotzdem_moeglich=not verloren)
        von_hand.merken(c, doks)
        # 1. was aus den Belegen gebucht ist, zurücknehmen: Abgänge zuerst, damit kein Überverkauf entsteht
        for bid, dok in sorted(hand):
            verknuepfen.loesen(c, bid, dok, GRUND)
        vorher = buchen.ueberverkauf(c)       # einmal vorher und einmal nachher statt je Buchung (sonst quadratisch)
        for bid in sorted(auto):
            buchen.ausser_kraft(c, bid, GRUND, ueberverkauf_pruefen=False)
        aus["buchungen"] += splits.ohne_auszug(c, doks, GRUND) + selbst.mitgehen(c, doks, auto, GRUND)
        neu_ueber = sorted(b for b, n in buchen.ueberverkauf(c).items() if n > vorher.get(b, 0))
        if neu_ueber:
            hindernisse += [{"buchung_id": b, "grund": "verkauf"} for b in neu_ueber]
            aus["hindernisse"] = hindernisse
            if not vorschau:
                raise Konflikt("Ein Verkauf hätte sonst keinen Bestand mehr; zuerst den Verkauf ändern.", grund="zuordnung_hat_folgen",
                               hindernisse=hindernisse, trotzdem_moeglich=False)
        platz = ",".join("?" * len(doks)) or "NULL"
        for bid, dok in bestaetigt:
            c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = ? AND rolle = 'bestaetigung'", (bid, dok))
        c.execute(f"DELETE FROM beleg_bezug WHERE dokument_id IN ({platz})", doks)
        c.execute(f"DELETE FROM beleg_schluessel WHERE dokument_id IN ({platz})", doks)
        c.execute(f"DELETE FROM bestand_bank WHERE dokument_id IN ({platz})", doks)
        # 2. neue Zuordnung
        if art == "depot":
            for did, j in c.execute("SELECT id, bank_nummern FROM depot").fetchall():
                if nummer in json.loads(j):
                    c.execute("UPDATE depot SET bank_nummern = ? WHERE id = ?", (json.dumps([n for n in json.loads(j) if n != nummer]), did))
            ign = [n for n in depots._ignoriert(c) if n != nummer]
            depots._setze_einstellung(c, "depot_ignoriert", ign)
            if ziel is None:
                depots._setze_einstellung(c, "depot_ignoriert", sorted(ign + [nummer]))
            elif ziel is not FREI:
                j = c.execute("SELECT bank_nummern FROM depot WHERE id = ?", (ziel,)).fetchone()[0]
                c.execute("UPDATE depot SET bank_nummern = ? WHERE id = ?", (json.dumps(sorted(set(json.loads(j)) | {nummer})), ziel))
        else:
            konten = db.einstellung(c, "verrechnungskonten", {})
            konten.pop(nummer, None)
            if ziel is not FREI:
                konten[nummer] = ziel
            depots._setze_einstellung(c, "verrechnungskonten", konten)
        frage = f"neues_{art}:{nummer}"           # die alte Frage bleibt im Verlauf, eine neue kann entstehen
        c.execute("UPDATE pruefpunkt SET schluessel = schluessel || '#geaendert:' || id WHERE schluessel = ?", (frage,))
        if vorschau:
            raise _Vorschau                  # gezählt und Folgen geprüft; neu entschieden wird erst wirklich
        # 3. die Belege neu entscheiden wie beim ersten Einlesen: hier nur vormerken, entschieden wird danach in Abschnitten
        # (Nachlauf), damit die Schreibsperre nie lange gehalten wird
        for dok in doks:
            selbst.zeilen_von_vorn(c, dok)
            von_hand.noch_einmal_fragen(c, dok)
            for (pid,) in c.execute("""SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'
                                       AND schluessel NOT LIKE 'neues_%' AND schluessel NOT LIKE 'unbekanntes_papier:%'""",
                                    (dok,)).fetchall():
                pruefliste.erledigen(c, pid)
            c.execute("UPDATE dokument SET zustand = 'pruefung', grund = NULL WHERE id = ? AND zustand <> 'fehler'", (dok,))
        annahme.vormerken(c)

    if vorschau:
        con.execute("BEGIN IMMEDIATE")
        try:
            fn(con)
        except _Vorschau:
            pass
        finally:
            con.execute("ROLLBACK")
        return {**aus, "vorschau": True}
    db.schreibe(con, fn)
    if nachlauf is not None:
        nachlauf()
    else:
        annahme.wartende(con, abschnitt="auto")
    return {**aus, "datenstand": db.datenstand(con)}

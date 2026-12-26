"""Einordnung (Art) der Kontobewegungen: Einzahlung, Auszahlung, Umbuchung, Wertpapier, Ertrag, Steuer, Gebühr, Zins, Sonstiges.

Vorrang: `hand` (vom Nutzer gewählt) bleibt immer. `bestaetigt` hält fest, was der Nutzer gesehen hat: kommt später ein besserer Beleg
(Buchung, Gegenkonto im Text, Gegenseite) für eine andere Art, ist die Zeile wieder ein Vorschlag, und `bestaetigt_als` nennt die
frühere Art; fällt der Beleg weg, gilt die Bestätigung wieder. Eine Regel ist kein besserer Beleg. Dann `buchung` (die Zeile hängt an einer wirksamen Buchung), `bank`
(sicher aus der Bankkategorie, aus einem erkannten eigenen Gegenkonto oder weil die Zeile die Gegenseite einer Umbuchung ist,
`umbuchungen.py`), `regel` („Text enthält …“) und zuletzt `vorschlag`. Eine
Regel wirkt nur, wo sonst ein Vorschlag stünde. Ein Vorschlag ist nie eine stille Festlegung: er bleibt als solcher sichtbar, bis der
Nutzer ihn bestätigt (einzeln oder gesammelt, zurücknehmbar) oder ändert. Auf Konten ohne Depot gibt es keinen Vorschlag: was
dort nicht sicher erkannt ist, ist `sonstiges`.

Nachgezogen wird beim Erfassen eines Auszugs und als Haken nach jedem Schreibvorgang, dort nur für Betroffene: alle, wenn sich
Zuordnungen, Bankkonten oder Regeln geändert haben (`einordnung_stand`), sonst nur Zeilen, deren Buchung dazukam oder wegfiel. Es entstehen nie
Prüfpunkte und nie Buchungen; ein Fehler hier bricht den Schreibvorgang nicht ab. Logs nennen nur die Fehlerklasse."""
import hashlib
import json
import logging

from lotwise import db
from lotwise.einlesen import depots, umbuchungen
from lotwise.einlesen.umbuchungen import ZAHLUNG
from lotwise.kern.buchen import Konflikt, NichtGefunden

log = logging.getLogger("lotwise.einlesen")
STAND = "einordnung_stand"
AUS_BANK = {**dict.fromkeys(("kauf", "verkauf", "faellig", "kapitaltransaktion", "storno_sonst"), "wertpapier"),
            **dict.fromkeys(("ertrag", "ertrag_storno"), "ertrag"),
            **dict.fromkeys(("vorabpauschale", "steuerbelastung", "steuererstattung_wertpapier", "steuererstattung_sonst",
                             "quellensteuer_erstattung"), "steuer"),
            **dict.fromkeys(("depotentgelt", "entgelt_erstattung_depot", "kontoentgelt"), "gebuehr"),
            "abschluss": "zins", "depotwechselpraemie": "sonstiges", "kulanz": "sonstiges"}
AUS_BUCHUNG = {**dict.fromkeys(("dividende", "ausschuettung", "kupon", "kapitalrueckzahlung", "bezugsrecht", "sachdividende"), "ertrag"),
               **dict.fromkeys(("vorabpauschale", "thesaurierung", "steuer"), "steuer"), "gebuehr": "gebuehr"}   # sonst wertpapier
RANG = ("wertpapier", "ertrag", "steuer", "gebuehr")          # mehrere Buchungen an einer Zeile: die erste dieser Arten
JE_TEIL = 500


class Lage:
    """Was für die Einordnung vieler Zeilen gleich bleibt: Depot je Kontonummer, Bankkonten, Regeln. gegenseiten: {Zeile: Zeile} der
    Umbuchungen; ohne sie (beim Erfassen eines Auszugs) holt der Haken am Ende des Schreibvorgangs sie nach."""
    def __init__(self, c, neue_regel=None, gegenseiten=False):
        self.depot = {k: d for k, d in (db.einstellung(c, "verrechnungskonten", {}) or {}).items() if d}
        self.konten = {i: (n, w) for i, n, w in c.execute("SELECT id, nummer, waehrung FROM bankkonto")}
        self.gegenseiten = umbuchungen.paare(c, self)[0] if gegenseiten else {}
        regeln = [dict(r) for r in c.execute("SELECT id, muster, konto, richtung, art FROM kontoregel")]
        if neue_regel:
            regeln.append({**neue_regel, "id": 2**62})
        # die eines Bankkontos vor den allgemeinen, unter gleichen die neuere
        self.regeln = [(r, _muster(r["muster"])) for r in sorted(regeln, key=lambda r: (r["konto"] is None, -r["id"]))]

    def regel(self, b):
        for r, muster in self.regeln:
            if r["konto"] in (None, b["konto"]) and r["richtung"] in (None, "ein" if b["betrag_kw"] > 0 else "aus") \
                    and muster in (b["suchtext"] or ""):
                return r
        return None


def _muster(text):
    from lotwise.einlesen.bewegungen import suchform
    return suchform(text)


def _ohne_nutzer(lage, b, buchungsarten) -> tuple[str, str, int | None]:
    """(Art, Quelle, Regel) ohne Rücksicht auf Angaben des Nutzers."""
    if buchungsarten:
        arten = {AUS_BUCHUNG.get(a, "wertpapier") for a in buchungsarten}
        return next(a for a in RANG if a in arten), "buchung", None
    k = b["bankkategorie"]
    if k in AUS_BANK:
        return AUS_BANK[k], "bank", None
    depot = lage.depot.get(lage.konten[b["konto"]][0])
    if depot is None:
        return "sonstiges", "bank", None
    if eigene := umbuchungen.beleg(lage, b):
        return eigene[0], "bank", None
    richtung = "einzahlung" if b["betrag_kw"] >= 0 else "auszahlung"
    if k in ZAHLUNG and b["gegen_konto"]:
        return richtung, "bank", None
    if g := lage.gegenseiten.get(b["id"]):
        return "umbuchung" if lage.depot[lage.konten[g["konto"]][0]] == depot else "umbuchung_depot", "bank", None
    if r := lage.regel(b):
        return r["art"], "regel", r["id"]
    return richtung if k in ZAHLUNG else "sonstiges", "vorschlag", None


def _buchungsarten(c, ids) -> dict:
    """{Bewegung: Arten ihrer wirksamen Buchungen}."""
    aus = {}
    for bid, art in c.execute(f"""SELECT v.bewegung_id, u.art FROM kontobewegung_buchung v JOIN buchung u ON u.id = v.buchung_id
                                  WHERE u.aktiv = 1 AND v.bewegung_id IN ({','.join('?' * len(ids))})""", ids):
        aus.setdefault(bid, set()).add(art)
    return aus


def _setzen(c, ids, lage=None) -> int:
    """Art dieser Bewegungen neu bestimmen (Angaben des Nutzers bleiben, eine Bestätigung bis zu einem besseren Beleg); Zahl der geänderten."""
    ids, n = sorted(set(ids)), 0
    if not ids:
        return 0
    lage = lage or Lage(c)
    for i in range(0, len(ids), JE_TEIL):
        teil = ids[i:i + JE_TEIL]
        gebucht, neu = _buchungsarten(c, teil), []
        for b in c.execute(f"""SELECT id, konto, betrag_kw, bankkategorie, vorgang, text, gegen_konto, suchtext, art, art_quelle, regel_id, bestaetigt_als
                               FROM kontobewegung WHERE art_quelle <> 'hand' AND id IN ({','.join('?' * len(teil))})""", teil):
            soll = (*_ohne_nutzer(lage, b, gebucht.get(b["id"])), None)
            if frueher := b["art"] if b["art_quelle"] == "bestaetigt" else b["bestaetigt_als"]:
                besser = soll[0] != frueher and (soll[1] == "buchung" or soll[1] == "bank" and lage.konten[b["konto"]][0] in lage.depot)
                soll = (soll[0], "vorschlag", None, frueher) if besser else (frueher, "bestaetigt", None, None)
            if soll != (b["art"], b["art_quelle"], b["regel_id"], b["bestaetigt_als"]):
                neu.append((*soll, b["id"]))
        c.executemany("UPDATE kontobewegung SET art = ?, art_quelle = ?, regel_id = ?, bestaetigt_als = ? WHERE id = ?", neu)
        n += len(neu)
    return n


def einordnen(c, ids):
    """Nach dem Erfassen: genau diese Bewegungen."""
    _setzen(c, ids)


def _fingerabdruck(c):
    """Ändert sich, wenn sich Zuordnungen, Bankkonten oder Regeln ändern (nur ein Hash, keine Nummern)."""
    teile = [sorted((db.einstellung(c, "verrechnungskonten", {}) or {}).items()),
             [tuple(r) for r in c.execute("SELECT id, nummer, waehrung FROM bankkonto ORDER BY id")],
             [tuple(r) for r in c.execute("SELECT id, muster, konto, richtung, art FROM kontoregel ORDER BY id")]]
    return hashlib.sha256(json.dumps(teile, ensure_ascii=False).encode()).hexdigest()[:16]


def alles(c):
    """Alle Bewegungen neu einordnen und den Stand der Zuordnungen und Regeln merken."""
    _setzen(c, [r[0] for r in c.execute("SELECT id FROM kontobewegung WHERE art_quelle <> 'hand'")])
    depots._setze_einstellung(c, STAND, _fingerabdruck(c))


def _betroffene(c) -> list[int]:
    """Zeilen, deren Buchung dazukam, wegfiel, außer Kraft gesetzt wurde oder eine andere Art hat."""
    je_art = "CASE u.art " + " ".join(f"WHEN '{a}' THEN '{x}'" for a, x in AUS_BUCHUNG.items()) + " ELSE 'wertpapier' END"
    return [r[0] for r in c.execute(f"""
        SELECT b.id FROM beleg_bezug z JOIN buchung u ON u.id = z.buchung_id AND u.aktiv = 1
        JOIN kontobewegung_fundstelle f ON f.dokument_id = z.dokument_id AND f.position = z.position
        JOIN kontobewegung b ON b.id = f.bewegung_id
        WHERE z.position IS NOT NULL AND b.art_quelle <> 'hand'
              AND (b.art <> {je_art} OR b.art_quelle <> 'buchung' AND b.art_quelle <> 'bestaetigt' AND b.bestaetigt_als IS NULL)
        UNION SELECT b.id FROM kontobewegung b WHERE (b.art_quelle = 'buchung' OR b.bestaetigt_als IS NOT NULL) AND NOT EXISTS (SELECT 1 FROM kontobewegung_buchung v
        JOIN buchung u ON u.id = v.buchung_id AND u.aktiv = 1 WHERE v.bewegung_id = b.id)""")]


def _gegenseiten(c):
    """Zeilen, die nur als Gegenseite einer Umbuchung erkannt sind: neue eintragen, weggefallene zurücknehmen."""
    lage = Lage(c, gegenseiten=True)
    ist = {b["id"]: b for b in c.execute(f"SELECT {umbuchungen.FELDER} FROM kontobewegung b WHERE b.art IN {umbuchungen.ARTEN}")}
    if ids := {i for i in lage.gegenseiten if i not in ist} | {i for i, b in ist.items() if i not in lage.gegenseiten
                                                               and b["art_quelle"] in ("bank", "vorschlag") and not umbuchungen.beleg(lage, b)}:
        _setzen(c, ids, lage)


def nachbewerten(c):
    """Haken nach jedem Schreibvorgang; ein Fehler ändert nichts und wird beim nächsten Mal nachgeholt."""
    if not c.execute("SELECT 1 FROM kontobewegung LIMIT 1").fetchone():
        return
    c.execute("SAVEPOINT einordnung")
    try:
        if db.einstellung(c, STAND, None) != _fingerabdruck(c):
            alles(c)
        elif ids := _betroffene(c):
            _setzen(c, ids)
        _gegenseiten(c)
    except Exception as e:
        c.execute("ROLLBACK TO einordnung")
        log.error("kontobewegungen einordnen klasse=%s", type(e).__name__)
    c.execute("RELEASE einordnung")


# --- Angaben des Nutzers ---

def _zeile(c, bid):
    r = c.execute("SELECT id, art, art_quelle FROM kontobewegung WHERE id = ?", (bid,)).fetchone()
    if r is None:
        raise NichtGefunden("Kontobewegung nicht gefunden")
    return r


def _verlauf(c, vorher, grund=None):
    """Je geänderter Zeile ein Eintrag mit Art und Quelle davor und danach. vorher: [(Id, Art, Quelle)]."""
    for bid, art, quelle in vorher:
        n = _zeile(c, bid)
        c.execute("""INSERT INTO kontobewegung_verlauf(bewegung_id, art_alt, quelle_alt, art_neu, quelle_neu, grund)
                     VALUES (?,?,?,?,?,?)""", (bid, art, quelle, n["art"], n["art_quelle"], grund))


def von_hand(c, bid, art, grund):
    """Art von Hand; None: wieder automatisch. An einer Zeile mit Buchung gilt die Buchung."""
    alt = tuple(_zeile(c, bid))
    if c.execute("SELECT 1 FROM kontobewegung WHERE id = ? AND schluessel LIKE 'hand:%'", (bid,)).fetchone():
        raise Konflikt("Diese Kontobewegung ist von Hand eingetragen. Ändere die Buchung selbst.", grund="von_hand")
    if alt[2] == "buchung":
        raise Konflikt("Diese Kontobewegung gehört zu einer Buchung, ihre Art kommt von dort.", grund="art_aus_buchung")
    if art is None:
        _automatisch(c, [bid])
    else:
        c.execute("UPDATE kontobewegung SET art = ?, art_quelle = 'hand', regel_id = NULL, bestaetigt_als = NULL WHERE id = ?", (art, bid))
    if tuple(_zeile(c, bid)) != alt:
        _verlauf(c, [alt], grund)


def _automatisch(c, ids):
    c.executemany("UPDATE kontobewegung SET art_quelle = 'vorschlag', bestaetigt_als = NULL WHERE id = ?", [(i,) for i in ids])
    _setzen(c, ids, Lage(c, gegenseiten=True))


def _mit_quelle(c, ids, quelle):
    if not ids:
        return []
    return [tuple(r) for r in c.execute(f"""SELECT id, art, art_quelle FROM kontobewegung WHERE art_quelle = ? AND schluessel NOT LIKE 'hand:%'
                                            AND id IN ({','.join('?' * len(ids))}) ORDER BY id""", (quelle, *ids))]


def bestaetigen(c, ids, arten=None) -> dict:
    """Vorschläge bestätigen; schon bestätigte und alle übrigen bleiben, wie sie sind (Wiederholen gefahrlos). arten {Id: Art}: was der
    Nutzer gesehen hat; ist der Vorschlag inzwischen ein anderer, wird die Zeile nicht bestätigt."""
    offen = _mit_quelle(c, ids, "vorschlag")
    ja = [z for z in offen if arten is None or arten.get(z[0], z[1]) == z[1]]
    c.executemany("UPDATE kontobewegung SET art_quelle = 'bestaetigt', bestaetigt_als = NULL WHERE id = ?", [(z[0],) for z in ja])
    _verlauf(c, ja)
    return {"bestaetigt": [z[0] for z in ja], "geaendert": sorted({z[0] for z in offen} - {z[0] for z in ja})}


def sammeln(c, ids, arten=None, neu=None) -> dict:
    """Sammelfenster in einem Schreibvorgang: `ids` bestätigen (wie bestaetigen), dazu `neu` {Id: Art} von Hand festlegen. Eine Zeile
    aus `neu`, die kein Vorschlag mehr ist, bleibt, wie sie ist, und steht in `geaendert`; steht dort schon genau diese Art von Hand
    (Antwort ging verloren, zweiter Versuch), gilt sie als erledigt."""
    aus = {**bestaetigen(c, ids, arten), "von_hand": []}
    for bid, art in sorted((neu or {}).items()):
        z = c.execute("SELECT art, art_quelle FROM kontobewegung WHERE id = ?", (bid,)).fetchone()
        if z and z["art_quelle"] == "vorschlag":
            von_hand(c, bid, art, None)
        elif z is None or tuple(z) != (art, "hand"):
            aus["geaendert"].append(bid)
            continue
        aus["von_hand"].append(bid)
    return aus


def zuruecknehmen(c, ids, hand=()) -> dict:
    """Bestätigungen zurücknehmen, dazu die von Hand festgelegten Arten in `hand`: die Zeilen sind wieder, was sie ohne Zutun wären."""
    alt = _mit_quelle(c, ids, "bestaetigt") + _mit_quelle(c, list(hand), "hand")
    _automatisch(c, [z[0] for z in alt])
    _verlauf(c, alt)
    return {"zurueckgenommen": [z[0] for z in alt]}


# --- Regeln ---

def treffer(c, regel) -> int:
    """Wie viele Zeilen eine neue Regel jetzt einordnen würde (nur wo sonst ein Vorschlag oder eine andere Regel gilt)."""
    lage = Lage(c, neue_regel=regel)
    ids = [r[0] for r in c.execute("SELECT id FROM kontobewegung WHERE art_quelle IN ('vorschlag','regel')")]
    n = 0
    for i in range(0, len(ids), JE_TEIL):
        teil = ids[i:i + JE_TEIL]
        gebucht = _buchungsarten(c, teil)
        n += sum(_ohne_nutzer(lage, b, gebucht.get(b["id"]))[2] == 2**62 for b in c.execute(
            f"SELECT * FROM kontobewegung WHERE id IN ({','.join('?' * len(teil))})", teil))
    return n


def regel_anlegen(c, regel) -> int:
    if any(_muster(m) == _muster(regel["muster"]) for (m,) in c.execute(
            "SELECT muster FROM kontoregel WHERE konto IS ? AND richtung IS ?", (regel["konto"], regel["richtung"]))):
        raise Konflikt("Für diesen Text gibt es schon eine Regel.", grund="regel_vorhanden")
    rid = c.execute("INSERT INTO kontoregel(muster, konto, richtung, art) VALUES (?,?,?,?)",
                    (regel["muster"], regel["konto"], regel["richtung"], regel["art"])).lastrowid
    alles(c)
    return rid


def regel_loeschen(c, rid):
    if not c.execute("SELECT 1 FROM kontoregel WHERE id = ?", (rid,)).fetchone():
        raise NichtGefunden("Regel nicht gefunden")
    c.execute("UPDATE kontobewegung SET regel_id = NULL WHERE regel_id = ?", (rid,))
    c.execute("DELETE FROM kontoregel WHERE id = ?", (rid,))
    alles(c)


# --- Meldungen ---

def ereignisse(con) -> list[dict]:
    """Für Meldungen nach außen: Zahlungen, die auf Bestätigung warten, und Lücken in den Auszügen, je Bankkonto. Nur Anzahl, Kontoendung,
    Währung und Zeitraum; nie Betrag, Text, Gegenpartei oder Vorgang."""
    from lotwise.einlesen import saldenkette
    aus = [{"art": "zahlungen_warten", "konto": depots.maskiert(n), "waehrung": w, "anzahl": anzahl, "von": von, "bis": bis}
           for n, w, anzahl, von, bis in con.execute(
               """SELECT k.nummer, k.waehrung, count(*), min(b.buchungstag), max(b.buchungstag) FROM kontobewegung b
                  JOIN bankkonto k ON k.id = b.konto WHERE b.art_quelle = 'vorschlag' AND k.umfang = 'alle'
                  GROUP BY k.id ORDER BY k.nummer, k.waehrung""")]
    return aus + [{"art": "auszug_fehlt", **x} for x in saldenkette.luecken_oeffentlich(con)]

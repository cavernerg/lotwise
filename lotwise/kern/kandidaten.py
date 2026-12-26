"""Kandidatensuche Beleg <-> Handeingabe für alle Buchungsarten.
Einziger Ort dieser Regeln: Einlesen (Beleg sucht Handeingabe) und Prüfen einer Handeingabe (gegen="alle") nutzen sie."""
import datetime as dt
import json
from fractions import Fraction

from lotwise.kern.ableitung import ABGANG, ERTRAG, KONTO, ZUGANG
from lotwise.zahlen import euro, stueck

PROZENT = Fraction(5, 100)     # Betrag: 5 % oder 25 Euro
SOCKEL_CT = 2500
TAGE, TAGE_WEIT = 5, 10       # Split, Abspaltung, Bezug, Knock-out (und Umtausch) ±10 Tage
WEIT = ("split", "kennungswechsel", "abspaltung", "bezug", "knockout")
LOCKER_TAGE = 40
OHNE_BELEG_QUELLEN = ("hand", "datei")            # Dateibuchungen verhalten sich wie Handeingaben
KANDIDAT_QUELLEN = ("hand", "datei", "altbestand")  # Altbestand ohne Beleg: Kandidat, aber nur über Prüfpunkt
ERTRAGSGRUPPE = {"dividende": "dividende", "ausschuettung": "dividende", "sachdividende": "dividende", "kupon": "kupon",
                 "vorabpauschale": "vorabpauschale", "thesaurierung": "vorabpauschale", "bezugsrecht": "bezugsrecht",
                 "kapitalrueckzahlung": "kapitalrueckzahlung"}
GRUND = {"passt": "gleicher Vorgang", "betrag": "gleicher Vorgang, anderer Betrag?", "stueck": "Teil eines Vorgangs?",
         "abweichend": "gleicher Vorgang, anderes Verhältnis oder Gegenpapier?",
         "andere_art": "gleicher Betrag und Tag, aber andere Art: derselbe Vorgang?",
         "teil": "Teil einer gesammelten Buchung von Hand", "locker": "ähnlich, aber anderes Papier oder Datum: Tippfehler?"}


def gruppe(art):
    """Vergleichsgruppe: alle Zugänge untereinander, alle Abgänge untereinander, Erträge in engen Gruppen."""
    if art in ("split", "kennungswechsel"):
        return "massnahme"
    return "zugang" if art in ZUGANG else "abgang" if art in ABGANG else ERTRAGSGRUPPE.get(art) or ("konto" if art in KONTO else art)


EIGENSTAENDIG = {frozenset({"kapitalrueckzahlung", "dividende"})}   # am selben Tag üblich (z. B. Schweizer Aktien), nie derselbe Vorgang


def eigenstaendig(a, b, quelle_vorhanden=None) -> bool:
    """Zwei Ertragsarten, die zusammen am selben Tag vorkommen und nie derselbe Vorgang sind (kein Doppelverdacht), wenn die
    vorhandene Buchung aus einem Beleg stammt; eine Handeingabe kann sich in der Art vertan haben (dann bleibt der Prüfpunkt)."""
    return quelle_vorhanden == "import" and frozenset({gruppe(a), gruppe(b)}) in EIGENSTAENDIG


def richtung(art):
    return "zugang" if art in ZUGANG else "abgang" if art in ABGANG else "massnahme" if art in ("split", "kennungswechsel") \
        else "ertrag" if art in ERTRAG else "konto"


def _fenster(b, c):
    return TAGE_WEIT if b["art"] in WEIT or c["art"] in WEIT else TAGE


def _tage(a, b):
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)


def _abstand(b, c):
    if richtung(b["art"]) == "ertrag" or richtung(c["art"]) == "ertrag":   # Ex- oder Zahltag
        return min(_tage(x, y) for x in (b["datum"], b.get("ex_tag")) if x for y in (c["datum"], c["ex_tag"]) if y)
    return _tage(b["datum"], c["datum"])


def _nah(a, b, prozent=PROZENT, sockel=SOCKEL_CT):
    return a is not None and b is not None and abs(a - b) <= max(sockel, prozent * max(abs(a), abs(b)))


def betraege(x):
    """Beträge zum Vergleich. Brutto 0 neben einem Netto (Steuer ohne Ertrag) sagt nichts: sonst wären alle Steuerzeilen gleich."""
    return [x.get(f) for f in ("netto_ct", "brutto_ct") if x.get(f) is not None and not (f == "brutto_ct" and x[f] == 0 and x.get("netto_ct"))]


def _betrag_passt(b, c):
    if any(_nah(x, y) for x in betraege(b) for y in betraege(c)):
        return True
    return richtung(b["art"]) != "ertrag" and bool(b.get("kurs") and c["kurs"]) and _nah(b["kurs"], c["kurs"], sockel=0)


def _vorzeichen_gleich(b, c):
    return (b.get("netto_ct") or 0) * (c["netto_ct"] or 0) >= 0


def _hat_betrag(x):
    return x.get("netto_ct") is not None or x.get("brutto_ct") is not None


def _bezuege(con, bid):
    return {r[0] for r in con.execute("SELECT rolle FROM beleg_bezug WHERE buchung_id = ? AND rolle IN ('haupt','teil')", (bid,))}


def gesammelt_e6(con, buchung_id) -> int:
    """Stück aus Teilbelegen, die schon an dieser Handeingabe hängen."""
    s = 0
    for (neu,) in con.execute("""SELECT wert_neu FROM korrektur k WHERE buchung_id = ? AND feld = 'beleg_verknuepft'
            AND nimmt_zurueck IS NULL AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)""", (buchung_id,)):
        w = json.loads(neu)
        if w.get("rolle") == "teil":
            s += w["werte"].get("stueck_e6") or 0
    return s


def _treffer(c, stufe, abstand, mit_beleg, auto):
    return {"buchung_id": c["id"], "art": c["art"], "isin": c["isin"], "datum": c["datum"], "stueck": stueck(c["stueck_e6"]), "netto": euro(c["netto_ct"]),
            "mit_beleg": mit_beleg, "abstand_tage": abstand, "stufe": stufe, "auto": auto, "grund": GRUND[stufe]}


def _vorhandene(con, b, nur_hand, papier_gleich=True):
    # Stornos und stornierte Buchungen sind nie Kandidaten
    sql = """SELECT b.*, (SELECT isin FROM papier p WHERE p.id = b.papier_id) AS isin
             FROM buchung b WHERE aktiv = 1 AND storno_von IS NULL AND depot_id = ? AND id IS NOT ?
             AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)"""
    args = [b["depot_id"], b.get("id")]
    if papier_gleich:
        sql += " AND papier_id IS ?"
        args.append(b["papier_id"])
    if nur_hand:
        sql += " AND quelle IN ('hand','datei','altbestand')"
    return [dict(r) for r in con.execute(sql + " ORDER BY id", args)]


def _sach(b):
    """Sachertrag einer Abspaltung (auf die Mutter) oder Wahldividende (auf dasselbe Papier) als Ertrag, sonst None."""
    sach = b["art"] == "abspaltung" or (b["art"] == "wahldividende" and b.get("gegen_papier_id") is not None
                                        and b.get("gegen_papier_id") == b.get("papier_id"))
    if not sach or b.get("netto_ct") is None:
        return None
    return {"art": "sachdividende", "papier_id": b["gegen_papier_id"], "datum": b["datum"], "ex_tag": b.get("ex_tag"),
            "brutto_ct": b["netto_ct"], "netto_ct": b["netto_ct"] - (b.get("steuern_ct") or 0), "kurs": None}


def _sachertrag(con, b, gegen, schon):
    """Dividende gegen Sachertrag (Wahldividende, Abspaltung) und umgekehrt: nie automatisch, immer ein Treffer `andere_art`."""
    paare = []   # (Ertrag der neuen Buchung, Ertrag der vorhandenen, vorhandene Buchung)
    if s := _sach(b):
        paare = [(s, c, c) for c in _vorhandene(con, {**b, "papier_id": s["papier_id"]}, gegen == "hand") if gruppe(c["art"]) == "dividende"]
    elif gruppe(b["art"]) == "dividende" and (b.get("netto_ct") or 0) > 0:
        sql = """SELECT b.*, (SELECT isin FROM papier p WHERE p.id = b.papier_id) AS isin
             FROM buchung b WHERE aktiv = 1 AND storno_von IS NULL AND depot_id = ? AND id IS NOT ?
                 AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)
                 AND ((art = 'abspaltung' AND gegen_papier_id = ?) OR (art = 'wahldividende' AND papier_id = ? AND gegen_papier_id = papier_id))"""
        if gegen == "hand":
            sql += " AND quelle IN ('hand','datei','altbestand')"
        for c in con.execute(sql + " ORDER BY id", (b["depot_id"], b.get("id"), b["papier_id"], b["papier_id"])):
            if sc := _sach(dict(c)):
                paare.append((b, sc, dict(c)))
    aus = []
    for x, y, c in paare:
        if c["id"] in schon or (gegen == "hand" and "haupt" in _bezuege(con, c["id"])):
            continue
        abstand = _abstand({**x, "art": "dividende"}, {**y, "ex_tag": y.get("ex_tag")})
        if abstand <= TAGE_WEIT and _betrag_passt({**x, "art": "dividende"}, {**y, "kurs": None}):
            aus.append(_treffer(c, "andere_art", abstand, bool(_bezuege(con, c["id"])), False))
    return aus


def suche(con, b, gegen="hand") -> list[dict]:
    """Kandidaten zu Buchung b (Spaltennamen wie Tabelle buchung, id None wenn neu).
    gegen="hand": Handeingaben ohne Beleg (Beleg sucht Partner); gegen="alle": alle wirksamen Buchungen (Handeingabe warnt)."""
    if b.get("storno_von"):
        return []
    g, r = gruppe(b["art"]), richtung(b["art"])
    aus = []
    for c in _vorhandene(con, b, gegen == "hand"):
        rc = richtung(c["art"])
        if r in ("ertrag", "konto") and rc in ("ertrag", "konto"):
            # Grundsatz: gleiches Papier, gleiche Geldrichtung, passender Betrag und Tag ist mindestens ein Prüfpunkt;
            # die engen Gruppen begrenzen nur die Automatik
            if not _vorzeichen_gleich(b, c):
                continue
            fremd = gruppe(c["art"]) != g or (r == "konto" and (c["art"] != b["art"] or c["unterart"] != b.get("unterart")))
        else:
            if gruppe(c["art"]) != g or (r == "massnahme" and c["art"] != b["art"]):
                continue
            fremd = False
        abstand = _abstand(b, c)
        if abstand > _fenster(b, c):
            continue
        rollen = _bezuege(con, c["id"])
        if fremd:
            if not _betrag_passt(b, c) or eigenstaendig(b["art"], c["art"], c["quelle"]):
                continue
            stufe = "andere_art"
        elif r == "konto":
            if not set(betraege(c)) & set(betraege(b)):
                continue
            stufe = "passt"
        elif r == "massnahme":
            gleich = (c["verh_z"], c["verh_n"], c["gegen_papier_id"]) == (b.get("verh_z"), b.get("verh_n"), b.get("gegen_papier_id"))
            stufe = "passt" if gleich else "abweichend"
        elif r == "ertrag":
            stufe = "passt" if _betrag_passt(b, c) else "betrag"
        elif c["stueck_e6"] != b.get("stueck_e6"):
            stufe = "stueck"
        elif _hat_betrag(b) and _hat_betrag(c) and not _betrag_passt(b, c):
            stufe = "betrag"
        elif b.get("gegen_papier_id") is not None and c["gegen_papier_id"] is not None and b["gegen_papier_id"] != c["gegen_papier_id"]:
            stufe = "abweichend"
        else:
            stufe = "passt"
        if gegen == "hand":
            if "haupt" in rollen:
                continue
            if "teil" in rollen:   # sammelt Teilbelege, bleibt Kandidat bis die Stückzahl erreicht ist
                if not b.get("stueck_e6") or b["stueck_e6"] > c["stueck_e6"] - gesammelt_e6(con, c["id"]):
                    continue
                stufe = "teil"
        # automatisch nur bei Handeingabe/Datei mit erwartetem Beleg und gleicher Art (ein Handeingang darf jeder Zugang sein)
        auto = gegen == "hand" and stufe == "passt" and c["beleg_erwartet"] == 1 and not rollen and \
            c["quelle"] in OHNE_BELEG_QUELLEN and (r not in ("zugang", "abgang") or c["art"] in (b["art"], "einlieferung"))
        aus.append(_treffer(c, stufe, abstand, bool(rollen), auto))
    aus += _sachertrag(con, b, gegen, {t["buchung_id"] for t in aus})
    return sorted(aus, key=lambda t: (t["abstand_tage"], t["buchung_id"]))


def locker(con, b) -> list[dict]:
    """Gibt es keinen Kandidaten, aber eine Handeingabe ohne Beleg mit gleichem Stück und Betrag bei anderem Papier
    oder Datum bis 40 Tage, wird das ein doppelt_verdacht statt einer stillen Neubuchung."""
    g, r = gruppe(b["art"]), richtung(b["art"])
    if b.get("storno_von") or r not in ("zugang", "abgang", "ertrag"):
        return []
    aus = []
    for c in _vorhandene(con, b, True, papier_gleich=False):
        if gruppe(c["art"]) != g or _bezuege(con, c["id"]) or (r == "ertrag" and not _vorzeichen_gleich(b, c)):
            continue
        abstand = _tage(b["datum"], c["datum"])
        if abstand > LOCKER_TAGE or (c["papier_id"] == b["papier_id"] and abstand <= _fenster(b, c)):
            continue
        if (r != "ertrag" and c["stueck_e6"] != b.get("stueck_e6")) or not _betrag_passt(b, c):
            continue
        aus.append(_treffer(c, "locker", abstand, False, False))
    return sorted(aus, key=lambda t: (t["abstand_tage"], t["buchung_id"]))


def entscheide(treffer) -> str:
    """verknuepfen: genau ein Treffer passt automatisch und alle übrigen haben eine andere Stückzahl (automatisch nur
    1:1; Teilausführungen klärt ein Prüfpunkt); der Partner ist der mit auto. pruefen: sonst bei Treffern; neu: keine."""
    passend = [t for t in treffer if t["stufe"] == "passt"]
    if len(passend) == 1 and passend[0]["auto"] and all(t["stufe"] == "stueck" for t in treffer if t is not passend[0]):
        return "verknuepfen"
    return "pruefen" if treffer else "neu"

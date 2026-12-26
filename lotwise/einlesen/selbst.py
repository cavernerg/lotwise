"""Kontozeilen, die Lotwise ohne Frage bucht: Der Kontoauszug nennt den Vorgang selbst, eine Abrechnung gibt es dazu oft nicht.

Gebucht wird genau das, was ein Klick auf den Vorschlag bucht, aber nur, wenn alles feststeht (`_vorschlag`). Die Frage dazu schließt sich
„von selbst“ und merkt sich ihre Buchung (daten.selbst). Diese Buchung gilt nur, bis es besser belegt ist: Ein Beleg geht ihr vor
(`mit_vorrang`), und wer sie zurücknimmt, bekommt die Frage zurück (`nachbewerten`); danach bucht Lotwise diese Zeile nicht mehr von selbst."""
import contextlib
import datetime as dt
import functools
import json
import logging
import time

from lotwise import db
from lotwise.einlesen import depots, pruefliste, sammelweg, verweise, wartebeleg
from lotwise.kern import buchen, kandidaten
from lotwise.kern.ableitung import ABGANG, ERTRAG

log = logging.getLogger(__name__)

# Art laut Kontoauszug -> gebuchte Art. Nur diese vier: Papier, Betrag und Tag stehen vollständig in der Zeile, und ihr Text lässt keine
# andere Deutung zu. Nur bei der Kapitalrückzahlung rät der Leser (vorschlaege.unklare_gutschrift): Sie hat heute immer mehrere Vorschläge und bleibt
# darum eine Frage, bis ihr Beleg gebucht ist. Bezug, Entgelt und Rückzahlung brauchen Angaben, die nur ein Beleg oder der Nutzer kennt, und bleiben eine Frage.
ARTEN = {"steuer": "steuer", "knock_out": "knockout", "kapitalrueckzahlung": "kapitalrueckzahlung", "barausgleich": "dividende"}
GRUND = "Von selbst gebucht (Kontoauszug)"
BELEG_DA = "Der Beleg dazu ist da (von selbst)"
ZURUECK = "Du hast die Buchung zurückgenommen, die Lotwise von selbst eingetragen hat."
UMGEZOGEN = "Depot neu bestimmt: weitere Buchungen zu diesem Papier (von selbst)"
ZIEL_S = 2.0         # so lange hält ein Schreibvorgang höchstens die Sperre, der Rest kommt im nächsten


class _Nichts(Exception):
    """Es war nichts zu buchen: kein Schreibvorgang."""


# --- Buchen ---

def _offen(c) -> list[dict]:
    """Offene Fragen zu Kontozeilen der vier Arten, die noch nie wieder aufgegangen sind."""
    return [dict(r) for r in c.execute(f"""SELECT * FROM pruefpunkt WHERE status = 'offen' AND art = 'kapitalmassnahme' AND unterart = 'konto'
        AND dokument_id IS NOT NULL AND json_extract(daten, '$.vorschlag.art') IN ({','.join('?' * len(ARTEN))})
        AND json_extract(daten, '$.wieder_offen') IS NULL ORDER BY id""", tuple(ARTEN))]


def steht_an(c) -> bool:
    return bool(_offen(c)) or bool(_im_falschen_depot(c))


def _zeile_des_auszugs(c, p):
    from lotwise.einlesen.buchen_aus_extrakt import jungster_extrakt
    _, e = jungster_extrakt(c, p["dokument_id"])
    pos = json.loads(p["daten"]).get("position")
    return e, next((u for u in (e or {}).get("konto_umsaetze") or [] if u["position"] == pos), None)


def _wortgleich(e, u) -> bool:
    """Eine zweite Zeile desselben Tages mit demselben Text und Betrag: Welche gebucht ist und welche nicht, ließe sich nicht mehr sagen."""
    gleich = ("buchungstag", "betrag", "text", "vorgang", "isin", "wkn")
    return sum(all(x.get(k) == u.get(k) for k in gleich) for x in e["konto_umsaetze"]) > 1


def _eindeutig(c, u, isin) -> bool:
    """Das Papier steht mit seiner Kennung in der Zeile, und sie gehört nur zu ihm. Führt nur eine zugeordnete Kennung zu ihm (Anrecht, Spitze),
    muss auch der Name in der Zeile passen: Die Zuordnung kann falsch sein, danach fragt sonst erst die Neuprüfung."""
    from lotwise.einlesen import papiervorschlag
    papier = c.execute("SELECT isin, wkn, name, bankname FROM papier WHERE id = ?", (buchen.papier_id(c, isin),)).fetchone()
    if papier and not {papier["isin"], papier["wkn"]} & {k for k in (u.get("isin"), u.get("wkn")) if k} \
            and papiervorschlag.firma(u.get("name") or "") not in papiervorschlag.namen(papier["name"], papier["bankname"]):
        return False
    for k in (u.get("isin"), u.get("wkn")):
        if k:
            pid = buchen.papier_id(c, k)
            ids = {pid} if pid is not None else {i for (i,) in c.execute("SELECT id FROM papier WHERE wkn = ? AND ist_index = 0", (k,))}
            if ids:
                return ids == {buchen.papier_id(c, isin)}
    return False


def _vorschlag(c, p, wartende):
    """Der Vorschlag der Frage, wenn alles feststeht, sonst None: genau einer mit einem Klick, vollständig, nichts geschätzt, Gruppe
    „sicher“, das Papier eindeutig, keine zweite gleiche Zeile, und kein hochgeladener Beleg wartet noch, der dieselbe Zahlung erklärt (wartende: liefert wartebeleg.index).
    Ob der Bestand reicht, zeigt sich beim Buchen."""
    from lotwise.einlesen import gruppen
    from lotwise.einlesen.vorschlaege import unklare_gutschrift
    a = pruefliste.als_api(c, p)
    if unklare_gutschrift(json.loads(p["daten"])):      # mehrere Deutungen: nur ein schon gebuchter Beleg entscheidet
        passend = [v for v in a["vorschlaege"] if sammelweg._bucht(v).get("isin") and _beleg_dazu(c, sammelweg._bucht(v))[0] is not None]
        return {**passend[0], "_b": sammelweg._bucht(passend[0]), "_rang": (0, "", p["id"])} if len(passend) == 1 else None
    v = sammelweg._sicherer(a)
    if v is None or v["antwort"] not in ("wie_vorschlag", "andere_art") or v.get("fehlt") or v.get("geschaetzt"):
        return None
    b, daten = sammelweg._bucht(v), json.loads(p["daten"])
    if b.get("art") != ARTEN[daten["vorschlag"]["art"]] or not b.get("isin") or gruppen.offene(c, [a])[0]["bereich"] != "sicher":
        return None
    e, u = _zeile_des_auszugs(c, p)
    if u is None or _wortgleich(e, u) or not _eindeutig(c, u, b["isin"]):
        return None
    arten = ABGANG if b["art"] in ABGANG else ERTRAG
    if wartebeleg.zu(c, wartende, {"dok": p["dokument_id"], "auszug": e.get("auszug") or {}}, u, b.get("depot"), arten, {}):
        return None
    return {**v, "_b": b, "_rang": (sammelweg._rang(a, v), b.get("datum") or "", p["id"])}


def _beleg_dazu(c, b) -> tuple[int | None, bool]:
    """(Buchung aus einem Beleg, die genau diesen Vorgang schon enthält und noch keine Kontozeile hat, ob es überhaupt eine passende
    Buchung gibt)."""
    from lotwise.einlesen.konto import _schon_bestaetigt
    zeile, fehler = buchen.aus_api(c, {**b, "quelle": "import"})
    if fehler:
        return None, True
    treffer = [t["buchung_id"] for t in kandidaten.suche(c, {**zeile, "id": None}, "alle") if t["stufe"] == "passt"]
    if len(treffer) == 1 and not _schon_bestaetigt(c, treffer[0]) and c.execute(
            "SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle IN ('haupt', 'teil') AND position IS NULL", (treffer[0],)).fetchone():
        return treffer[0], True
    return None, bool(treffer)


def _merken(c, pid, bid, ersetzt=False):
    """ersetzt: Die Buchung stammt aus dem Beleg, die Zeile bestätigt sie nur."""
    c.execute("""UPDATE pruefpunkt SET daten = json_set(json_remove(daten, '$.selbst_zurueck'), '$.selbst',
                 json_object('buchung', ?, 'ersetzt', json(?))) WHERE id = ?""", (bid, "true" if ersetzt else "false", pid))
    if not ersetzt:
        from lotwise.einlesen import von_selbst
        von_selbst.merken(c, pid)


def _eine(c, p, v) -> int | None:
    """Eine Frage wie mit einem Klick beantworten; None, wenn sie dabei nicht genau eine Buchung ergibt (dann ist nichts geschehen)."""
    from lotwise.einlesen import antworten, formular
    from lotwise.einlesen.buchen_aus_extrakt import Problem, jungster_extrakt
    vorhanden, irgendeine = _beleg_dazu(c, v["_b"])
    if irgendeine and vorhanden is None:
        return None
    c.execute("SAVEPOINT selbst")
    try:
        if vorhanden is not None:
            c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?, 'bestaetigung')",
                      (vorhanden, p["dokument_id"], jungster_extrakt(c, p["dokument_id"])[0], json.loads(p["daten"])["position"]))
            bid = vorhanden
        else:
            b0 = c.execute("SELECT coalesce(max(id), 0) FROM buchung").fetchone()[0]
            ids = antworten._wirken(c, p, v["antwort"], formular.mit_depot(c, p, v["werte"]), GRUND)
            if len(ids) != 1 or ids[0] <= b0:
                raise _Nichts
            bid = ids[0]
        pruefliste.erledigen(c, p["id"])
        _merken(c, p["id"], bid, ersetzt=vorhanden is not None)
    except (_Nichts, Problem, buchen.Fehler, antworten._TeilBeantwortet):
        c.execute("ROLLBACK TO selbst")
        return None
    finally:
        c.execute("RELEASE selbst")
    return bid


def buchen_(con, sperre=None) -> dict:
    """Alle Fragen beantworten, bei denen alles feststeht: {Kontoauszug: neues Ergebnis}. Ist
    nichts zu tun, gibt es keinen Schreibvorgang."""
    from lotwise.einlesen import annahme
    from lotwise.kurse import splits
    sperre, aus, erledigt = sperre or contextlib.nullcontext, {}, set()

    def ein_stueck(c, start):
        splits.selbst_buchen(c)                       # erst die Splits: Danach stimmt der Bestand, gegen den eine Zeile gebucht wird
        wartende = functools.cache(lambda: wartebeleg.index(c))
        reihe = [(v, p) for p in _offen(c) if p["id"] not in erledigt and (v := _vorschlag(c, p, wartende))]
        doks, rest = {}, False
        for v, p in sorted(reihe, key=lambda x: x[0]["_rang"]):
            if doks and time.monotonic() - start > ZIEL_S:
                rest = True
                break
            erledigt.add(p["id"])
            if doks:                                  # die vorige Buchung kann ihn geändert haben
                v = _vorschlag(c, p, wartende)
            if v and (bid := _eine(c, p, v)):
                neue = doks.setdefault(p["dokument_id"], [])
                if not json.loads(pruefliste.zeile(c, p["id"])["daten"])["selbst"]["ersetzt"]:
                    neue.append(bid)
        if not doks:
            raise _Nichts
        for dok, neue in doks.items():
            r = annahme.versuchen(c, dok)
            aus[dok] = {**r, "buchungen": [*r.get("buchungen", ()), *neue], "ergebnis": "neu_gebucht" if neue and r["ergebnis"] == "bestaetigt" else r["ergebnis"]}
        return rest
    while True:
        with sperre():
            if not _offen(con):
                break
            try:
                rest = db.schreibe(con, lambda c: ein_stueck(c, time.monotonic()))
            except _Nichts:
                break
        if not rest:
            break
    if aus:
        log.info("kontozeilen von_selbst=%d", len(erledigt))
    return aus


# --- Ein Beleg geht vor ---

def _vorlaeufige(c, depot, papier) -> dict:
    """{Buchung: (Frage, Kontoauszug, Position)} der von selbst gebuchten Zeilen dieses Papiers im Depot, die der Nutzer nicht geändert hat."""
    aus = {}
    for pid, dok, pos, bid in c.execute("""SELECT p.id, p.dokument_id, json_extract(p.daten, '$.position'), b.id FROM pruefpunkt p
            JOIN buchung b ON b.id = json_extract(p.daten, '$.selbst.buchung')
            WHERE p.art = 'kapitalmassnahme' AND p.unterart = 'konto' AND p.status = 'erledigt' AND p.loesung = 'von selbst'
            AND json_extract(p.daten, '$.selbst.ersetzt') = 0 AND b.aktiv = 1 AND b.depot_id IS ? AND b.papier_id IS ?""", (depot, papier)).fetchall():
        if not c.execute("SELECT 1 FROM korrektur WHERE buchung_id = ?", (bid,)).fetchone():
            aus[bid] = (pid, dok, pos)
    return aus


def mit_vorrang(c, zeile, beleg_buchen) -> dict:
    """Einen Beleg buchen; was Lotwise vorher von selbst aus einer Kontozeile gebucht hat, steht ihm nicht im Weg. Derselbe Vorgang: Der Beleg
    ersetzt die Buchung, die Kontozeile bestätigt ihn. Ein anderer, der wegen ihr nicht ginge (Bestand, zweiter Ertrag zum Termin): Sie
    weicht, und ihre Frage ist wieder offen, wie wenn der Beleg zuerst da gewesen wäre. zeile: der Beleg in Spalten der Tabelle buchung."""
    from lotwise.einlesen.buchen_aus_extrakt import Problem
    vorl = _vorlaeufige(c, zeile["depot_id"], zeile["papier_id"]) if zeile.get("papier_id") and not zeile.get("storno_von") else {}
    if not vorl:
        return beleg_buchen()
    gleich = [t["buchung_id"] for t in kandidaten.suche(c, {**zeile, "id": None}, "alle") if t["stufe"] == "passt" and t["buchung_id"] in vorl]

    def versuch(weg):
        c.execute("SAVEPOINT vorrang")
        try:
            for bid in weg:
                buchen.ausser_kraft(c, bid, BELEG_DA, ueberverkauf_pruefen=False)
            r = beleg_buchen()
            if r["ergebnis"] == "pruefliste":
                raise _Nichts
        except (_Nichts, Problem):
            c.execute("ROLLBACK TO vorrang")
            c.execute("RELEASE vorrang")
            return None
        c.execute("RELEASE vorrang")
        return r
    if len(gleich) == 1 and (r := versuch(gleich)) is not None:
        frage, dok, pos = vorl[gleich[0]]
        c.execute("UPDATE beleg_bezug SET buchung_id = ?, rolle = 'bestaetigung' WHERE dokument_id = ? AND position = ?", (r["buchungen"][0], dok, pos))
        _merken(c, frage, r["buchungen"][0], ersetzt=True)
        return r
    if (r := versuch([])) is not None:
        return r
    im_weg = [b for b in vorl if (c.execute("SELECT art FROM buchung WHERE id = ?", (b,)).fetchone()[0] in ABGANG) == (zeile["art"] in ABGANG)]
    for weg in [[b] for b in im_weg] + ([im_weg] if len(im_weg) > 1 else []):       # so wenige wie möglich
        if (r := versuch(weg)) is not None:
            for bid in weg:
                _wieder_fragen(c, *vorl[bid])
            return r
    return beleg_buchen()


# --- Zeigen ---

VON_SELBST = """art = 'kapitalmassnahme' AND unterart = 'konto' AND status = 'erledigt' AND loesung = 'von selbst'
                AND json_extract(daten, '$.selbst.ersetzt') = 0"""


def fragen(c) -> dict:
    """{Buchung: Frage} aller Buchungen, die Lotwise von selbst aus dem Kontoauszug eingetragen hat."""
    return dict(c.execute(f"SELECT json_extract(daten, '$.selbst.buchung'), id FROM pruefpunkt WHERE {VON_SELBST}").fetchall())


# --- Rückweg ---

def _wieder_fragen(c, frage, dok, pos, buchung=None):
    """Die Zeile ist wieder eine offene Frage. buchung: vom Nutzer zurückgenommen, dann bleibt es bei der Frage."""
    c.execute("DELETE FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, pos))
    c.execute("""UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL, daten = json_remove(daten, '$.selbst') WHERE id = ?""", (frage,))
    if buchung is not None:
        c.execute("UPDATE pruefpunkt SET daten = json_set(daten, '$.selbst_zurueck', ?) WHERE id = ?", (buchung, frage))
        pruefliste.wieder_offen(c, frage, ZURUECK)
    c.execute("UPDATE dokument SET zustand = 'pruefung', grund = NULL WHERE id = ? AND zustand IN ('gebucht', 'gelesen')", (dok,))


def _eigene(p) -> int | None:
    """Die Buchung, die Lotwise zu dieser (erledigten) Frage von selbst eingetragen hat und die noch von ihr abhängt, sonst None."""
    if p["status"] == "offen" or p["loesung"] != "von selbst" or p["art"] != "kapitalmassnahme" or p["unterart"] != "konto":
        return None
    s = json.loads(p["daten"] or "{}").get("selbst") or {}
    return None if s.get("ersetzt") else s.get("buchung")


def zurueck(c, p) -> bool:
    """„Wieder öffnen“ an einer solchen Frage: ihre Buchung zurücknehmen; die Frage öffnet `nachbewerten` im selben Schreibvorgang."""
    bid = _eigene(p)
    if bid is None:
        return False
    buchen.ausser_kraft(c, bid, ZURUECK)
    return True


def von_vorn(c, frage):
    """Die offene Frage gilt nicht mehr, das neue Entscheiden stellt sie noch einmal, mit dem Depot von dann. Hatte der Nutzer sie schon wieder
    geöffnet, bleibt sie dieselbe, und Lotwise bucht die Zeile auch danach nicht von selbst."""
    pruefliste.erledigen(c, frage)
    c.execute("UPDATE pruefpunkt SET schluessel = schluessel || '#geaendert:' || id WHERE id = ? AND json_extract(daten, '$.wieder_offen') IS NULL", (frage,))


def _neu_entscheiden(c, frage, dok, pos, bid, grund):
    """Eine Zeile beginnt von vorn. bid: was Lotwise dazu von selbst gebucht hat und nicht mehr gilt, sonst None."""
    if bid is not None:
        verweise.merken(c, [bid], [dok])
        buchen.ausser_kraft(c, bid, grund, ueberverkauf_pruefen=False)
    if pruefliste.zeile(c, frage)["status"] != "offen":
        _wieder_fragen(c, frage, dok, pos)
    for (luecke,) in c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ? AND status = 'offen'", (f"luecke:dok:{dok}:{pos}",)).fetchall():
        pruefliste.erledigen(c, luecke)        # sonst gälte die Zeile als schon gefragt; besteht der Grund danach noch, steht sie wieder da
    von_vorn(c, frage)
    c.execute("UPDATE dokument SET zustand = 'pruefung', grund = NULL WHERE id = ? AND zustand IN ('gebucht', 'gelesen')", (dok,))


def _im_falschen_depot(c) -> list:
    """[(Frage, Auszug, Position, von selbst gebucht oder None)] der offenen und der von selbst gebuchten Zeilen, die nach den heutigen Buchungen
    in ein anderes Depot gehören, etwa weil ein Kauf im Depot des Kontos erst später kam. Was der Nutzer geändert hat, bleibt."""
    from lotwise.einlesen import konto
    if c.execute("SELECT count(*) FROM depot").fetchone()[0] < 2:
        return []
    aus, holen, auszuege = [], konto._einmal(c), {}
    for frage, dok, pos, bid, depot, papier in c.execute("""SELECT p.id, p.dokument_id, json_extract(p.daten, '$.position'), b.id,
            coalesce(b.depot_id, json_extract(p.daten, '$.depot')), coalesce(b.papier_id, p.papier_id) FROM pruefpunkt p
            LEFT JOIN buchung b ON p.status = 'erledigt' AND b.id = json_extract(p.daten, '$.selbst.buchung')
            WHERE p.art = 'kapitalmassnahme' AND p.unterart = 'konto' AND p.schluessel NOT LIKE '%#%' AND p.dokument_id IS NOT NULL
            AND (p.status = 'offen' OR p.loesung = 'von selbst' AND json_extract(p.daten, '$.selbst.ersetzt') = 0 AND b.aktiv = 1
                 AND NOT EXISTS (SELECT 1 FROM korrektur k WHERE k.buchung_id = b.id))""").fetchall():
        if papier is None:
            continue
        pap, gruppen = holen("bestand")
        if not any(d != depot and p == pap.heute(papier) for d, p in gruppen):       # liegt nirgends sonst: der übliche Fall, ohne den Auszug zu lesen
            continue
        if dok not in auszuege:
            auszuege[dok] = konto.jungster_extrakt(c, dok)[1] or {}
        e = auszuege[dok]
        u = next((x for x in e.get("konto_umsaetze") or [] if x["position"] == pos), None)
        zu = depots.konto_zu(c, (e.get("auszug") or {}).get("konto"))
        if u is None or zu in (None, depots.IGNORIERT):
            continue
        if konto._depot_der_zeile(c, u, zu, holen) not in (None, depots.IGNORIERT, depot):
            aus.append((frage, dok, pos, bid))
    return aus


def umziehen(con, sperre=None) -> bool:
    """Diese Zeilen neu entscheiden lassen, so als wären alle Belege zusammen gekommen. Gibt, ob etwas geschah."""
    from lotwise.einlesen import annahme
    with (sperre or contextlib.nullcontext)():
        if not _im_falschen_depot(con):
            return False
        db.schreibe(con, lambda c: ([_neu_entscheiden(c, *z, UMGEZOGEN) for z in _im_falschen_depot(c)], annahme.vormerken(c)))
    return True


def mitgehen(c, doks, buchungen, grund) -> int:
    """Diese Buchungen gehen mit ihren Belegen `doks` in ein anderes Depot. In welches Depot eine Kontozeile gehört, sagt der Bestand ihres
    Papiers: Zeilen anderer Auszüge zu diesen Papieren werden darum neu entschieden, und was Lotwise dazu von selbst gebucht hat, gilt nicht
    mehr. Was der Nutzer daran geändert hat, bleibt. Gibt die Zahl der Buchungen."""
    nrn = lambda x: ",".join(map(str, sorted(x))) or "NULL"        # noqa: E731
    n = 0
    for frage, dok, pos, status, ersetzt, bid in c.execute(f"""SELECT p.id, p.dokument_id, json_extract(p.daten, '$.position'), p.status,
            json_extract(p.daten, '$.selbst.ersetzt'), b.id FROM pruefpunkt p LEFT JOIN buchung b ON b.id = json_extract(p.daten, '$.selbst.buchung')
            WHERE p.art = 'kapitalmassnahme' AND p.unterart = 'konto' AND p.schluessel NOT LIKE '%#%' AND p.dokument_id NOT IN ({nrn(doks)})
            AND (p.status = 'offen' OR p.loesung = 'von selbst' AND b.aktiv = 1)
            AND EXISTS (SELECT 1 FROM buchung x WHERE x.id IN ({nrn(buchungen)}) AND x.papier_id = coalesce(b.papier_id, p.papier_id)
                        AND x.depot_id = coalesce(b.depot_id, json_extract(p.daten, '$.depot')))""").fetchall():
        if status != "offen":
            if not ersetzt and c.execute("SELECT 1 FROM korrektur WHERE buchung_id = ?", (bid,)).fetchone():
                continue
            n += not ersetzt
        _neu_entscheiden(c, frage, dok, pos, None if status == "offen" or ersetzt else bid, grund)
    return n


def zeilen_von_vorn(c, dok):
    """Alle Zeilen dieses Auszugs, die offen sind oder die Lotwise von selbst entschieden hat, beginnen von vorn; ihre Bezüge sind schon weg."""
    for frage, pos in c.execute("""SELECT id, json_extract(daten, '$.position') FROM pruefpunkt WHERE dokument_id = ? AND art = 'kapitalmassnahme'
            AND unterart = 'konto' AND schluessel NOT LIKE '%#%' AND (status = 'offen' OR loesung = 'von selbst' AND json_extract(daten, '$.selbst') IS NOT NULL)""",
                                (dok,)).fetchall():
        _neu_entscheiden(c, frage, dok, pos, None, None)


def _neue_buchung(c, b):
    """Die Buchung, die der Beleg von b trägt, seit b den Bezug zu ihm verloren hat, oder None. Sie ist jünger und
    erkannt an den Werten: jenen von heute oder, wo
    der Nutzer etwas geändert hat, jenen des Belegs."""
    from lotwise.einlesen import zweimal
    werte = lambda x, alt: [{x[f], alt.get((x["id"], f), x[f])} for f in ("art", "papier_id", "datum", "stueck_e6", *buchen.GELD)]        # noqa: E731
    alt = {}
    for bid, feld, w in c.execute("SELECT buchung_id, feld, wert_alt FROM korrektur WHERE buchung_id IS NOT NULL ORDER BY id DESC"):
        alt[bid, feld] = json.loads(w) if w else None
    if c.execute("SELECT 1 FROM pruefpunkt, json_each(daten, '$.buchungen') j WHERE status = 'offen' AND unterart = ? AND j.value = ?", (zweimal.UNTERART, b["id"])).fetchone():
        return None                     # die offene Frage „zweimal gebucht“ zeigt beide, dort entscheidet der Nutzer
    hier = werte(b, alt)
    return next((r for r in c.execute("""SELECT DISTINCT b.* FROM buchung b JOIN beleg_bezug z ON z.buchung_id = b.id AND z.rolle IN ('haupt', 'teil')
                                         WHERE b.id > ? ORDER BY b.aktiv DESC, b.id DESC""", (b["id"],)).fetchall()
                 if all(x & y for x, y in zip(hier, werte(r, alt)))), None)


def vor_wieder(c, b, grund):
    """Für buchen.VOR_WIEDER: Eine von selbst gebuchte Kontozeile gilt nur wieder, wenn der Nutzer zu ihr nichts anderes entschieden hat, und was
    Lotwise zurücknahm, weil es den Beleg neu entschied, gar nicht; ebenso, was der Nutzer zurücknahm, wenn der Beleg inzwischen eine andere
    Buchung trägt. Seine Antwort zählt nicht mehr, wenn er ihre Buchung selbst zurückgenommen hat."""
    from lotwise.einlesen import zuordnung
    from lotwise.einlesen.antworten import WIEDER_OEFFENBAR
    if b["quelle"] != "import" or c.execute("SELECT 1 FROM beleg_bezug WHERE buchung_id = ?", (b["id"],)).fetchone():
        return
    p = c.execute("""SELECT id, status, loesung, dokument_id, json_extract(daten, '$.position') FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND unterart = 'konto'
                     AND schluessel NOT LIKE '%#%' AND json_extract(daten, '$.selbst_zurueck') = ?""", (b["id"],)).fetchone()
    if p is None and grund not in (UMGEZOGEN, BELEG_DA, zuordnung.GRUND):
        if r := _neue_buchung(c, b):
            raise buchen.Konflikt(f"Es ist nichts geschehen. Der Beleg dazu gehört inzwischen zu Buchung {r['id']} vom {dt.date.fromisoformat(r['datum']):%d.%m.%Y}; beide zusammen "
                                  "zählten doppelt. " + ("Stimmt an jener etwas nicht, ändere sie." if r["aktiv"] else "Soll der Vorgang wieder gelten, nimm bei jener die Rücknahme zurück."),
                                  grund="anders_gebucht", buchung_id=r["id"])
        return
    if p is None:
        raise buchen.Konflikt("Es ist nichts geschehen. Der Beleg dazu ist inzwischen neu entschieden; diese Buchung stünde doppelt neben dem, was jetzt gilt. "
                              "Ändere die neue Buchung oder beantworte die offene Frage zum Beleg.", grund="neu_entschieden")
    frage, status, loesung, *zeile = p
    if r := c.execute("SELECT b.id FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id AND b.aktiv = 1 WHERE z.dokument_id = ? AND z.position = ?", zeile).fetchone():
        raise buchen.anders_gebucht(c, "Die Zahlung", r[0])
    if status != "offen" and loesung in WIEDER_OEFFENBAR:
        raise buchen.frage_beantwortet("dieser Zahlung", frage)
    c.execute("DELETE FROM beleg_bezug WHERE dokument_id = ? AND position = ?", zeile)
    c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ?", (frage,))       # nachbewerten schließt sie


def nachbewerten(c):
    """Haken nach jedem Schreibvorgang: Ist die Buchung zurückgenommen (gleich auf welchem Weg) oder der Beleg wieder weg, der sie ersetzt hat,
    steht die Frage wieder da; gilt eine zurückgenommene wieder, ist sie es nicht mehr."""
    for p in [dict(r) for r in c.execute("""SELECT * FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND unterart = 'konto' AND dokument_id IS NOT NULL
            AND (json_extract(daten, '$.selbst.buchung') IS NOT NULL AND status = 'erledigt' AND loesung = 'von selbst'
                 OR json_extract(daten, '$.selbst_zurueck') IS NOT NULL AND status = 'offen')""").fetchall()]:
        d = json.loads(p["daten"])
        dok, pos = p["dokument_id"], d["position"]
        bezug = c.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, pos)).fetchone()
        bid = d["selbst_zurueck"] if p["status"] == "offen" else d["selbst"]["buchung"]
        r = c.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()
        aktiv = bool(r and r[0])
        if p["status"] == "offen":
            if aktiv and bezug is None:
                from lotwise.einlesen.buchen_aus_extrakt import jungster_extrakt
                c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?, 'haupt')",
                          (bid, dok, jungster_extrakt(c, dok)[0], pos))
                pruefliste.erledigen(c, p["id"])
                _merken(c, p["id"], bid)
                c.execute("UPDATE pruefpunkt SET daten = json_remove(daten, '$.wieder_offen') WHERE id = ?", (p["id"],))
        elif bezug is None:
            _wieder_fragen(c, p["id"], dok, pos)
        elif not aktiv and not d["selbst"]["ersetzt"] and bezug[0] == bid:
            _wieder_fragen(c, p["id"], dok, pos, buchung=bid)

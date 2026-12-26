"""Wie sicher eine Rechnung ist (api_formate.md 1.2, 3 und 12): `probe` und `offene_fragen` je Buchung und Papier, `je_depot`.
Alles aus Gespeichertem abgeleitet. Die Oberfläche verspricht damit „belegt und geht auf“; deshalb gilt im Zweifel `None`."""
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from lotwise import lesestand
from lotwise.einlesen.pruefliste import HINTERGRUND
from lotwise.kern.ableitung import ALLE_BUCHUNGEN, _buchungen, _Papiere

OHNE_GELDFLUSS = ("thesaurierung", "vorabpauschale")     # dort darf der Beleg ohne Nettobetrag sein: gebucht wird 0


def je_depot(con) -> list[dict]:
    """Je Depot mit Depotauszug der jüngste Stichtag und seine Abweichungen (derselbe Vergleich wie GET /api/abgleich)."""
    return [{"depot_id": d, "stichtag": s, "abweichungen": n} for d, s, n in con.execute(
        """SELECT b.depot_id, b.stichtag, (SELECT count(*) FROM abgleich a WHERE a.depot_id = b.depot_id AND a.stichtag = b.stichtag
                                             AND a.status = 'abweichung')
           FROM (SELECT depot_id, max(stichtag) stichtag FROM bestand_bank GROUP BY depot_id) b ORDER BY b.depot_id""")]


def ergaenzen(con, tranchen, papiere, ohne_papier=()):
    """Setzt `probe`, `offene_fragen` und `fragen_wartend` (davon lösen sich von selbst) an jedem Kauf, Abgang und Ertrag, die
    Zahlen der Fragen auch an jedem Papier (nach ISIN), dazu `selbst_gebucht` (die Frage), wo Lotwise eine Kontozeile von selbst
    eingetragen hat. Gebühren und Steuern ohne Papier bekommen `ohne_beleg` und `probe`."""
    proben = _proben(con)
    beleg = {b for (b,) in con.execute("SELECT DISTINCT buchung_id FROM beleg_bezug WHERE rolle IN ('haupt','teil')")} if ohne_papier else ()
    for x in ohne_papier:
        x["ohne_beleg"], x["probe"] = x["buchung_id"] not in beleg, proben.get(x["buchung_id"])
    from lotwise.einlesen.selbst import fragen as selbst_gebuchte
    je_buchung, ganz, je_papier, selbst = _fragen(con)
    aus_konto = selbst_gebuchte(con)
    for t in tranchen:
        teile = t["abgaenge"] + t["ertraege"]
        for x in teile:
            if x["buchung_id"] in aus_konto:
                x["selbst_gebucht"] = aus_konto[x["buchung_id"]]
            fragen = je_buchung[x["buchung_id"]]
            x["probe"], x["offene_fragen"], x["fragen_wartend"] = proben.get(x["buchung_id"]), len(fragen), len(fragen & selbst)
        # der Kauf mit allem, was zu ihm gehört: eine Frage zählt nur einmal, auch wenn sie Kauf und Verkauf betrifft
        alle = je_buchung[t["buchung_id"]].union(ganz[t["isin"]], *(je_buchung[x["buchung_id"]] for x in teile))
        t["probe"], t["offene_fragen"], t["fragen_wartend"] = proben.get(t["buchung_id"]), len(alle), len(alle & selbst)
    for isin, p in papiere.items():
        p["offene_fragen"], p["fragen_wartend"] = len(je_papier[isin]), len(je_papier[isin] & selbst)


def fragen_zu(con, buchung_id=None, isin=None) -> tuple[list[int], list[int]]:
    """Nummern der offenen Fragen zu einer Buchung oder einem Papier: (zu beantworten, lösen sich von selbst); gezählt wie ergaenzen."""
    je_buchung, _, je_papier, selbst = _fragen(con)
    alle = je_papier[isin] if buchung_id is None else je_buchung[buchung_id]
    return sorted(alle - selbst), sorted(alle & selbst)


def _proben(con) -> dict:
    """buchung_id -> 'ok' oder 'bestaetigt'; fehlt sie, ist nichts zugesagt."""
    extrakte = defaultdict(list)
    for dok, eid, daten in con.execute("""SELECT dokument_id, id, daten FROM extrakt WHERE dokument_id IN
                                          (SELECT dokument_id FROM beleg_bezug WHERE rolle IN ('haupt','teil')) ORDER BY id"""):
        extrakte[dok].append((eid, json.loads(daten)))
    bestaetigt = {d for (d,) in con.execute("""SELECT dokument_id FROM pruefpunkt WHERE status = 'erledigt' AND dokument_id IS NOT NULL
                                               AND json_array_length(daten, '$.bestaetigte_proben') > 0""")}
    bezuege = defaultdict(list)
    for r in con.execute("""SELECT z.buchung_id, z.dokument_id, z.extrakt_id, z.position, b.netto_ct, b.stueck_e6 FROM beleg_bezug z
                            JOIN buchung b ON b.id = z.buchung_id WHERE b.aktiv = 1 AND z.rolle IN ('haupt','teil')"""):
        bezuege[r["buchung_id"]].append(r)
    aus = {}
    for bid, zeilen in bezuege.items():
        if any(z["extrakt_id"] is None for z in zeilen):
            continue
        # auch jede spätere Lesung desselben Belegs muss aufgehen
        lesungen = [[e for eid, e in extrakte[z["dokument_id"]] if eid >= z["extrakt_id"]] for z in zeilen]
        juengste = [(x[-1], z["position"]) for x, z in zip(lesungen, zeilen) if x]
        if len(juengste) == len(zeilen) and all(_proben_ok(e) for x in lesungen for e in x) and _geht_auf(juengste, zeilen[0]):
            aus[bid] = "ok"
        elif any(z["dokument_id"] in bestaetigt for z in zeilen):
            aus[bid] = "bestaetigt"
    return aus


def _proben_ok(e) -> bool:
    proben = e.get("proben") if isinstance(e, dict) else None
    return bool(proben) and all(p.get("ok") is True for p in proben) and not e.get("fehlend")


def _geht_auf(belege, buchung) -> bool:
    """Gehen die Belege [(Extrakt, Position)] in sich auf und ergeben zusammen Betrag und Stück der Buchung? Von Hand
    eingegebene Werte zu einem Beleg bekommen so keine Zusage."""
    try:
        if not all(_proben_ok(e) for e, _ in belege):
            return False
        werte = [_werte(e, position) for e, position in belege]
        if any(betrag is None for betrag, _ in werte) or buchung["netto_ct"] is None:
            return False
        if sum(betrag for betrag, _ in werte) * 100 != abs(buchung["netto_ct"]):
            return False
        return buchung["stueck_e6"] is None or any(n is None for _, n in werte) or sum(n for _, n in werte) * 10**6 == abs(buchung["stueck_e6"])
    except (InvalidOperation, TypeError, ValueError, KeyError, AttributeError, IndexError):
        return False


def _werte(e, position):
    """(Betrag in Euro, Stück) des Vorgangs, je None, wenn der Beleg es nicht nennt."""
    if e["belegart"] == "kontoauszug":
        u, = [u for u in e["konto_umsaetze"] if u["position"] == position]
        return _euro(u["betrag"], u["waehrung"]), _zahl(u.get("stueck"))
    v, = e["vorgaenge"]
    if e["belegart"] == "wertpapierabrechnung":
        betrag = _zahl(v.get("endbetrag_eur")) or _euro(v.get("endbetrag"), v.get("endbetrag_waehrung"))
    else:
        betrag = _zahl(v.get("netto_eur"))
        if betrag is None:
            betrag = Decimal(0) if v.get("netto") is None and v["art"] in OHNE_GELDFLUSS else _euro(v.get("netto"), v.get("netto_waehrung"))
    return betrag, _zahl(v.get("stueck"))


def _zahl(x):
    return None if x is None else abs(Decimal(str(x)))


def _euro(x, waehrung):
    return _zahl(x) if waehrung == "EUR" else None


def _fragen(con):
    """Offene Fragen als Mengen ihrer Nummern: je Buchung; je ISIN nur zum Papier als Ganzem; je ISIN alle; dazu die Nummern der wartenden.
    Eine Frage gehört zu einer Buchung über die Buchung selbst, ihren Beleg oder als möglicher Treffer. Nur ohne eine solche
    Buchung gilt sie dem Papier als Ganzem und damit jedem Kauf davon."""
    je_buchung, ganz, je_papier = defaultdict(set), defaultdict(set), defaultdict(set)
    offene = con.execute("SELECT id, dokument_id, buchung_id, papier_id, daten, unterart FROM pruefpunkt WHERE status = 'offen'").fetchall()
    selbst = {r["id"] for r in offene if r["unterart"] in HINTERGRUND}
    if not offene:
        return je_buchung, ganz, je_papier, selbst
    pap = _Papiere(lesestand.merken(con, ALLE_BUCHUNGEN, lambda: _buchungen(con))[0], [])
    isin = dict(con.execute("SELECT id, isin FROM papier").fetchall())
    pid_von = {i: p for p, i in isin.items()}
    papier_von = dict(con.execute("SELECT id, papier_id FROM buchung WHERE aktiv = 1").fetchall())
    belege = defaultdict(list)
    for dok, position, bid in con.execute("SELECT dokument_id, position, buchung_id FROM beleg_bezug WHERE rolle IN ('haupt','teil')"):
        belege[dok].append((position, bid))
    for r in offene:
        d = json.loads(r["daten"] or "{}")
        d = d if isinstance(d, dict) else {}
        buchungen = {r["buchung_id"], *_nummern(d.get("kandidaten")), *_nummern(d.get("buchungen"))}
        for dok in {r["dokument_id"], *_nummern(d.get("belege"))}:
            # Frage zu EINER Zeile eines Kontoauszugs: nur die Buchung aus dieser Zeile
            buchungen |= {bid for position, bid in belege.get(dok, ()) if None in (position, d.get("position")) or position == d["position"]}
        buchungen = {b for b in buchungen if b in papier_von}
        papiere = {r["papier_id"], pid_von.get(d.get("isin")) if isinstance(d.get("isin"), str) else None}
        for b in buchungen:
            je_buchung[b].add(r["id"])
        for ziel, pids in ((je_papier, papiere | {papier_von[b] for b in buchungen}), (ganz, () if buchungen else papiere)):
            for p in pids:
                if p in isin:
                    ziel[isin[pap.heute(p)]].add(r["id"])
    return je_buchung, ganz, je_papier, selbst


def _nummern(liste):
    """Buchungs- oder Belegnummern aus [1, 2] oder [{"buchung_id": 1, …}]."""
    werte = (x.get("buchung_id") if isinstance(x, dict) else x for x in (liste if isinstance(liste, list) else ()))
    return {x for x in werte if isinstance(x, int)}

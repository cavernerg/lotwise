"""Schnellere Ableitung: _lauf sucht nur unter den offenen Posten. Ergebnisse bitgleich mit der alten Fassung
(unten wörtlich eingefroren), über Zufallsdepots mit fifo, lifo, anteilig, Splits, Umtausch, Abspaltung, Storno, Erträgen."""
import datetime as dt
import random
from collections import defaultdict

import pytest

from lotwise.kern import ableitung
from lotwise.kern.ableitung import (ABGANG, ERTRAG, KONTO, MIT_EX_TAG, NACHLAUF_TAGE, RANG, STAUB_E6, TOLERANZ_SATZ_CT, ZUGANG,
                                  _hinweis, _zuordnen, rund_e6, satz_abweichung, verteile)
from tests.muster import depot as muster

ISINS = ["ZZ00SCHN0011", "ZZ00SCHN0029", "ZZ00SCHN0037"]


# --- alte Fassung, eingefroren (Stand vor der Änderung) ---
def _lauf_alt(buchungen, folge, kurs_eur, pap, hinweise, mit_beleg=None):
    """Kern der Ableitung: Ereignisse in fester Reihenfolge, Tranchen als interne dicts (Cent, Millionstel)."""
    zuschlag, ereignisse, konto = defaultdict(int), [], defaultdict(lambda: defaultdict(int))
    bezug_ids = {b["id"] for b in buchungen if b["art"] == "bezug"}
    for b in buchungen:
        art, tag = b["art"], b["datum"]
        if abs(satz_abweichung(b)) > TOLERANZ_SATZ_CT:
            hinweise.append(_hinweis("betraege_passen_nicht", b["id"]))
        if art == "bezugsrecht" and b["gehoert_zu"] is not None:   # fließt in den Einstand des Bezugs
            if b["gehoert_zu"] in bezug_ids:
                zuschlag[b["gehoert_zu"]] += abs(b["netto_ct"])
            else:
                hinweise.append(_hinweis("gehoert_zu_fehlt", b["id"]))
        elif art in ZUGANG:
            ereignisse.append((tag, RANG["kauf" if art == "kauf" else "zu"], b["zeit"] or "", b["id"], "zu", b))
            if art == "abspaltung" or (art == "wahldividende" and b["gegen_papier_id"] == b["papier_id"] and b["ex_tag"]):
                ereignisse.append((b["ex_tag"] or tag, RANG["er"], "", b["id"], "sach", b))
        elif art in ABGANG:
            ereignisse.append((tag, RANG["ab"], b["zeit"] or "", b["id"], "ab", b))
        elif art in ERTRAG or (art in KONTO and b["papier_id"] is not None):
            if art in MIT_EX_TAG and not b["ex_tag"]:
                hinweise.append(_hinweis("ohne_ex_tag", b["id"]))
            ereignisse.append((b["ex_tag"] or tag, RANG["er"], "", b["id"], "er", b))
        elif art in KONTO:
            konto[b["depot_id"], tag[:4]][b["unterart"]] += b["netto_ct"]
    ereignisse.sort(key=lambda e: e[:4])

    tranchen, offen, ueber = {}, defaultdict(list), {}
    for tag, rang, zeit, bid, op, b in ereignisse:
        p = b["gegen_papier_id"] if op == "sach" and b["art"] == "abspaltung" else b["papier_id"]   # Sachausschüttung: Mutter
        gruppe, p_tag = (b["depot_id"], pap.heute(p)), pap.am(p, tag)
        passend = [t for t in offen[gruppe] if pap.am(t["papier_id"], tag) == p_tag]
        if op == "zu":
            f = pap.faktor(b["papier_id"], tag)
            n = b["stueck_e6"] * f          # exakter Bruch, heutige Stückelung
            einstand = None if b["netto_ct"] is None else b["netto_ct"] + zuschlag[bid]
            if einstand is None:
                hinweise.append(_hinweis("einstand_offen", bid))
            sach = b["art"] == "abspaltung" or (b["art"] == "wahldividende" and b["gegen_papier_id"] == b["papier_id"] and b["ex_tag"])
            t = dict(b=b, id=bid, papier_id=b["papier_id"], schluessel=(tag, rang, zeit, bid), faktor=f, stueck=n, rest=n,
                     einstand=einstand, steuern=0 if sach else b["steuern_ct"], abgaenge=[], ertraege=[])
            tranchen[bid] = t
            offen[gruppe].append(t)
        elif op == "ab":
            f = pap.faktor(b["papier_id"], tag)
            n = b["stueck_e6"] * f
            offen_ = sorted((t for t in passend if t["rest"] > 0), key=lambda t: t["schluessel"], reverse=folge == "lifo")
            # bei lifo/anteilig zuerst nur Zugänge, die zur Uhrzeit des Abgangs schon da waren; spätere desselben
            # Tages nur nachrangig, wenn der Bestand sonst nicht reicht (so bleiben Bestand, Erlöse und Rendite je Papier in jeder Folge gleich)
            vorher = [t for t in offen_ if folge == "fifo" or t["schluessel"][0] < tag or not zeit or not t["schluessel"][2]
                      or t["schluessel"][2] <= zeit]
            mengen, fehlt = _zuordnen(n, vorher, folge)
            frueh = {t["id"] for t in vorher}
            spaeter = [t for t in offen_ if t["id"] not in frueh]
            if fehlt and spaeter:
                m2, fehlt = _zuordnen(fehlt, spaeter, folge)
                vorher, mengen = vorher + spaeter, mengen + m2
            if fehlt / f > STAUB_E6:
                ueber[bid] = rund_e6(fehlt / f)
                hinweise.append(_hinweis("ueberverkauf", bid))
            else:
                fehlt = 0
            paare = sorted(((t, m) for t, m in zip(vorher, mengen) if m), key=lambda x: x[0]["id"])
            if not paare and not fehlt:
                hinweise.append(_hinweis("abgang_ohne_bestand", bid))
            gewichte = [m for _, m in paare] + [fehlt or (0 if paare else 1)]   # letzte Stelle: nicht gebuchter Teil
            if b["netto_ct"] is None:   # Auslieferung ohne Betrag und ohne Kurs: Erlös offen, nie 0
                hinweise.append(_hinweis("erloes_offen", bid))
                teile = {feld: [None] * len(paare) for feld in ("brutto", "stueckzinsen", "gebuehren", "steuern", "netto")}
            else:   # Erlös vor Steuern = Brutto + vereinnahmte Stückzinsen (der Rechenkern nimmt brutto - gebuehren)
                teile = {feld: verteile(betrag, gewichte)[:-1] for feld, betrag in
                         (("brutto", b["brutto_ct"] + b["stueckzinsen_ct"]), ("stueckzinsen", b["stueckzinsen_ct"]),
                          ("gebuehren", b["gebuehren_ct"]), ("steuern", b["steuern_ct"]), ("netto", b["netto_ct"]))}
            for i, (t, m) in enumerate(paare):
                t["rest"] -= m
                t["abgaenge"].append(dict(b=b, m=m, **{k: v[i] for k, v in teile.items()}))
            if sum(t["rest"] for t in passend) / f <= STAUB_E6:   # Staub je Papier in Stückelung am Tag: gleich für jede Folge
                for t in passend:
                    t["rest"] = 0
        else:   # er, sach
            if op == "sach":
                if b["netto_ct"] is None:
                    hinweise.append(_hinweis("sachwert_offen", bid))
                    continue
                typ, brutto, netto = "sachdividende", b["netto_ct"], b["netto_ct"] - b["steuern_ct"]
            else:
                typ, brutto, netto = b["art"], b["brutto_ct"], b["netto_ct"]
            if not passend:   # Ertrag schon unter der neuen Kennung gebucht, Stichtag vor dem Umtausch
                passend = offen[gruppe]
            ziel = [t for t in passend if t["rest"] > 0 and t["schluessel"][0] < tag]
            gew = [t["rest"] for t in ziel]
            if not ziel:
                ziel = [t for t in passend if t["rest"] > 0]
                gew = [t["rest"] for t in ziel]
            if not ziel:
                grenze = (dt.date.fromisoformat(tag) - dt.timedelta(NACHLAUF_TAGE)).isoformat()
                ziel = [t for t in passend if t["abgaenge"] and t["abgaenge"][-1]["b"]["datum"] >= grenze]
                gew = [t["stueck"] for t in ziel]
            if not ziel:
                hinweise.append(_hinweis("ertrag_ohne_bestand", bid))
                continue
            paare = sorted(zip(ziel, gew), key=lambda x: x[0]["id"])
            bt = verteile(brutto, [g for _, g in paare])
            nt = verteile(netto, [g for _, g in paare])
            for (t, _), x, y in zip(paare, bt, nt):
                t["ertraege"].append(dict(b=b, typ=typ, brutto=x, netto=y))
    return tranchen, konto, ueber




def _zufall(rnd):
    con = muster.leere_db(":memory:")
    for i, isin in enumerate(ISINS, 1):
        muster.papier(con, isin, pid=i)
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweit')")
    tag = dt.date(2018, 1, 2)
    ids = []
    for _ in range(rnd.randint(5, 60)):
        tag += dt.timedelta(rnd.randint(0, 20))
        t, p, dep = tag.isoformat(), rnd.randint(1, 3), rnd.choice(("eigen", "eigen", "zweit"))
        zeit = rnd.choice((None, "09:00:00", "15:00:00"))
        w = rnd.random()
        if w < .35:
            ids.append(muster.roh(con, "kauf", t, p, depot=dep, zeit=zeit, stueck_e6=rnd.randint(1, 400) * 10**6 + rnd.choice((0, 1, 50)),
                                  netto_ct=rnd.randint(0, 10**6)))
        elif w < .6:
            ids.append(muster.roh(con, rnd.choice(("verkauf", "verkauf", "rueckgabe")), t, p, depot=dep, zeit=zeit,
                                  stueck_e6=rnd.randint(1, 300) * 10**6 + rnd.choice((0, 99, 101)), netto_ct=rnd.randint(0, 10**6),
                                  gebuehren_ct=rnd.randint(0, 999)))
        elif w < .75:
            ids.append(muster.roh(con, "dividende", t, p, depot=dep, ex_tag=(tag - dt.timedelta(rnd.randint(0, 50))).isoformat()
                                  if rnd.random() < .8 else None, netto_ct=rnd.randint(-500, 9000), brutto_ct=9000))
        elif w < .82:
            z, n = rnd.choice(((2, 1), (1, 3), (5, 2), (1, 10)))
            ids.append(muster.roh(con, "split", t, p, verh_z=z, verh_n=n))
        elif w < .86 and ids:
            q = rnd.choice([x for x in (1, 2, 3) if x != p])
            ids.append(muster.roh(con, "kennungswechsel", t, q, gegen_papier_id=p, verh_z=rnd.choice((1, 2)), verh_n=1))
        elif w < .9:
            q = rnd.choice([x for x in (1, 2, 3) if x != p])
            ids.append(muster.roh(con, "abspaltung", t, q, depot=dep, gegen_papier_id=p, stueck_e6=rnd.randint(1, 50) * 10**6,
                                  netto_ct=rnd.randint(0, 9000), ex_tag=t))
        elif w < .95 and ids:
            o = con.execute("SELECT * FROM buchung WHERE id = ?", (rnd.choice(ids),)).fetchone()
            if o["art"] in ("kauf", "verkauf", "dividende") and not con.execute("SELECT 1 FROM buchung WHERE storno_von = ?", (o["id"],)).fetchone():
                f = {k: o[k] for k in ("zeit", "stueck_e6", "netto_ct", "brutto_ct", "gebuehren_ct", "steuern_ct", "ex_tag") if o[k] is not None}
                if o["art"] == "dividende":
                    f = {**f, "netto_ct": -o["netto_ct"], "brutto_ct": -o["brutto_ct"]}
                ids.append(muster.roh(con, o["art"], t, o["papier_id"], depot=o["depot_id"], storno_von=o["id"], **f))
        else:
            ids.append(muster.roh(con, "gebuehr", t, None, depot=dep, unterart="depotentgelt", netto_ct=-rnd.randint(1, 999)))
    return con


# Angaben, die es erst seit den Überträgen gibt (tests/test_uebertrag.py); ohne Übertrag stehen sie für sich
NEU = ("gebuehren", "quelle", "kauftag", "uebertrag", "wert", "seit")


def _form(tranchen):
    return {k: {f: (v if f != "b" else v["id"]) for f, v in t.items() if f not in ("abgaenge", "ertraege", *NEU)} | {
        "abgaenge": [{f: (x if f != "b" else x["id"]) for f, x in a.items() if f not in ("uebertrag", "tag")} for a in t["abgaenge"]],
        "ertraege": [{f: (x if f != "b" else x["id"]) for f, x in e.items() if f not in NEU} for e in t["ertraege"]]} for k, t in tranchen.items()}


@pytest.mark.parametrize("seed", range(300))
def test_neue_ableitung_bitgleich_mit_der_alten(seed):
    rnd = random.Random(seed)
    con = _zufall(rnd)
    for folge in ("fifo", "lifo", "anteilig"):
        erg = []
        for lauf in (_lauf_alt, ableitung._lauf):
            b, h = ableitung._buchungen(con)
            pap = ableitung._Papiere(b, h)
            t, k, u = lauf(b, folge, muster.kein_kurs, pap, h)
            erg.append((_form(t), {x: dict(y) for x, y in k.items()}, u, h))
        assert erg[0] == erg[1], (seed, folge)
    con.close()

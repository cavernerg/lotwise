"""Leser Bestandsberichte: Kundenreporting (Bestandsaufstellung) und Jahresdepotauszug.

Je Position eine Zeile `bestand` (dasselbe Papier kann zweimal vorkommen),
je Depot eine Zeile `summen` mit der gedruckten Gesamtsumme; Probe Summe der Marktwerte = Gesamtsumme auf den Cent.
Die Depotnummer wird nur weitergegeben, wie sie gedruckt ist (nichts setzt eine bestimmte Bank-Nummernform voraus).
"""
import re
from decimal import Decimal as D

from . import formate as f

VERSION = "2026.12.1"
ZAHL = r"-|\d[\d.]*,\d+"
TOLERANZ = D("0.05")
LAYOUT = {
    # Technik-Bericht-Kopf: KR-zugang „Datum letzter Zugang“, KR-buchung ohne, KR-sitz mit „Sitz des Emittenten“
    "layouts": {"A-KR-zugang", "A-KR-buchung", "A-KR-sitz", "B-KR-sitz", "C-KR-sitz", "B-JDA", "C-JDA"},
    "seite": re.compile(r"^(Bestandsaufstellung|Jahresdepotauszug)\s+per\s+(\d\d\.\d\d\.\d{4})$"),
    "position": re.compile(r"^(\d[\d.]*(?:,\d+)?)\s{2,}(\S.*?)\s{2,}([A-Z0-9]{6})\s+(?:(\d|-)\s+)?([A-Z]{3})\s*"
                           r"((?:" + ZAHL + r")(?:\s+(?:" + ZAHL + r")){2,3})$"),
    "isin": re.compile(r"^(?:(\d\d\.\d\d\.\d{4})\s*)?(.*?)\s*\b([A-Z]{2}[A-Z0-9]{9}\d)\b(?:\s+(" + ZAHL + r"))?$"),
    "ende": re.compile(r"^(In dieser Übersicht|Ist keine Verwahrart|Bitte beachten|Erstellt am|Depot \d{3} \d{7} \d\d)"),
    "kopfzeilen": re.compile(r"^(Kein Depotbestand$|\(\d\)|Bestand\s+Bezeichnung|Datum letzte|Lagerstelle\s|%$|Depotinhaber:|\d - \d$|"
                             r"Risikoklasse Depot)"),
}


def lesen(text):
    z = f.Zeilen(text)
    e = f.extrakt("db.bestand", VERSION, text, None)
    e["summen"] = []
    seiten = {}
    for i, s in enumerate(z.glatt):
        m = LAYOUT["seite"].match(s)
        if m and z.ort[i][0] not in seiten:
            seiten[z.ort[i][0]] = (i, m)
    if not seiten:
        e["urteil"], e["gruende"] = "unlesbar", ["Anker fehlt"]
        return e
    jda = next(iter(seiten.values()))[1].group(1) == "Jahresdepotauszug"
    e["belegart"] = "jahresdepotauszug" if jda else "kundenreporting"
    e["belegdatum"] = f.belegdatum(z, letztes=False)[0]
    kopf = "JDA"
    if not jda:
        kopf = ("KR-zugang" if z.suche(r"^Datum letzter Zugang")[0] else
                "KR-sitz" if z.suche(r"Sitz des Emittenten")[0] else "KR-buchung")
    e["layout"] = f"{text.technik}-{kopf}"
    gruppe = []                                            # Positionen seit der letzten Gesamtsumme
    for seite, (start, m) in sorted(seiten.items()):
        stichtag = f.datum(m.group(2))
        bis = next((i for i in range(start + 1, len(z.glatt)) if z.ort[i][0] != seite), len(z.glatt))
        neu, summe, depot = _seite(z, e, start + 1, bis, stichtag)
        for p in neu:
            p["zeile"] = len(e["bestand"]) + 1
            e["bestand"].append(p)
        gruppe += neu
        for p in gruppe if depot else ():
            p["depot"], p["depot_nummer"] = depot[1], depot[0]
        if summe:
            e["summen"].append({"depot": depot and depot[1], "depot_nummer": depot and depot[0], "stichtag": stichtag,
                                "gesamtsumme": summe[0], "quelle": summe[1]})
            ist = sum((D(p["marktwert"]) for p in gruppe if p["marktwert"]), D(0))
            # die Bank summiert ungerundete Marktwerte: gemessen bis 0,02 Abweichung, Toleranz wie beim Lesen der Erträgnisaufstellung
            f.probe(e, "summe_marktwert", ist, D(summe[0]), abs(ist - D(summe[0])) <= TOLERANZ, TOLERANZ)
            gruppe = []
    depots = {p["depot"] for p in e["bestand"]} | {s["depot"] for s in e["summen"]}
    e["depot_kennung"] = depots.pop() if len(depots) == 1 else None
    e["fehlend"] = ["gesamtsumme"] * (not e["summen"] or bool(gruppe)) + ["depot (Summe)"] * any(
        x["depot"] is None for x in e["summen"])
    for p in e["bestand"]:
        e["fehlend"] += [f"{k} (Zeile {p['zeile']})" for k in ("isin", "marktwert", "depot") if p[k] is None]
    if e["depot_kennung"] and e["summen"]:
        e["schluessel"]["bestand"] = f"{e['depot_kennung']}|{e['summen'][0]['stichtag']}|{e['belegart']}"
    return f.urteil(e, LAYOUT["layouts"])


def _seite(z, e, ab, bis, stichtag):
    aus, cur, summe, depot = [], None, None, None
    for i in range(ab, bis):
        s = z.glatt[i]
        if not s:
            continue
        m = LAYOUT["position"].match(s)
        if m:
            zahlen = [None if x == "-" else f.zahl(x) for x in m.group(6).split()]
            kurs, *dev, mw, anteil = zahlen
            cur = {"zeile": None, "depot": None, "depot_nummer": None, "stichtag": stichtag, "stueck": f.zahl(m.group(1)),
                   "einheit": "stueck", "kurs": kurs, "waehrung": m.group(5), "devisenkurs": dev[0] if dev else None,
                   "marktwert": mw, "anteil": anteil, "isin": None, "wkn": m.group(3), "name": m.group(2),
                   "datum_letzte_buchung": None, "sitz_emittent": None, "lagerstelle": None, "risikoklasse": m.group(4),
                   "stueckzinsen": None, "quelle": z.quelle(i)}
            aus.append(cur)
            continue
        mg = re.match(r"^Gesamtsumme(?:\s+(\d[\d.]*,\d\d))?(\s|$)", s)
        md = re.match(r"^Depot (\d{3}) (\d{7}) (\d\d)\b", s)
        if mg:
            # „Kein Depotbestand“: Gesamtsumme ohne Betrag
            summe, cur = (f.zahl(mg.group(1)) if mg.group(1) else "0.00", z.quelle(i)), None
        elif md:
            depot, cur = (" ".join(md.groups()), md.group(3)), None
        elif LAYOUT["ende"].match(s):
            cur = None
        elif LAYOUT["kopfzeilen"].match(s) or cur is None:
            continue
        elif (mi := LAYOUT["isin"].match(s)) and cur["isin"] is None:
            cur["isin"] = mi.group(3)
            cur["datum_letzte_buchung"] = f.datum(mi.group(1))
            links = mi.group(2)
            if links.startswith("Verwahrung:"):
                cur["lagerstelle"] = links[len("Verwahrung:"):].strip() or None
            elif links:
                cur["sitz_emittent"] = links
            if mi.group(4):
                cur["stueckzinsen"] = f.zahl(mi.group(4))
        elif len(re.findall(r"\d,\d\d", s)) >= 2:
            e["unbekannte_zeilen"].append({"text": s, **z.quelle(i)})
        elif cur["isin"] is None:
            cur["name"] += " " + s
        elif cur["lagerstelle"]:
            cur["lagerstelle"] += " " + s
        else:
            e["unbekannte_zeilen"].append({"text": s, **z.quelle(i)})
    return aus, summe, depot

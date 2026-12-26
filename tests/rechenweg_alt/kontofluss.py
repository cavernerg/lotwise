"""Eingefrorene Fassungen vor dem schnelleren Rechenweg für GET /api/depot (nur Referenz im Test): die Suche nach der Gegenseite einer
Umbuchung unter allen Zeilen des Zielkontos (einlesen/umbuchungen.py) und das Guthaben je Tag (ausgabe/kontofluss.py)."""
import bisect
import datetime as dt
import itertools

from lotwise.ausgabe.kontofluss import ANFANG, _tag, _teil
from lotwise.einlesen.umbuchungen import TAGE, _gleich_viel


def _tage(a, b):
    return abs((dt.date.fromisoformat(a["buchungstag"]) - dt.date.fromisoformat(b["buchungstag"])).days)


def nahe(lage, wurzeln, ziele, je_konto):
    return {i: [m for k in ziele[i] for m in je_konto[k] if m["id"] != i and _gleich_viel(lage, z, m) and _tage(z, m) <= TAGE]
            for i, z in wurzeln.items()}


def guthaben(konten, bereiche, unterwegs):
    vor, reihe, tage_u = [], [], sorted(unterwegs)
    summe_u = [0, *itertools.accumulate(unterwegs[t] for t in tage_u)]
    mit_zeile = sorted({t for k in konten for _, _, ts, _ in k.salden for t in ts}.union(tage_u))
    for von, bis in bereiche:
        def summe(tag):
            aus = summe_u[bisect.bisect_right(tage_u, tag)]
            for k in konten:
                s = k.saldo(tag, von)
                aus += s and s * (k.kurs(tag) or 0)
            return round(aus) / 100
        tage = set(_teil(mit_zeile, von, bis))
        tage |= {t for k in konten for t in _teil(k.kurs.tage, von, bis) if k.saldo(t, von)}
        zuletzt = summe(_tag(von, -1)) if von > ANFANG else 0.0
        vor.append(zuletzt)
        for t in sorted(tage):
            if (s := summe(t)) != zuletzt:
                reihe.append([t, s])
                zuletzt = s
    return vor, reihe

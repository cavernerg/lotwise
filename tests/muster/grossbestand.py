"""Erfundener großer Bestand für Last- und Gleichheitsprüfungen des Einlesens: rund 1.600 Dokumente, 1.000 Kontozeilen und
80 unbekannte Papiere, deren Belege (Abrechnungen und Kontozeilen) auf „anlegen“ warten. Nur erfundene Daten.

    from tests.muster.grossbestand import bauen
    con, ordner, unbekannt = bauen(pfad)          # unbekannt: Liste der ISINs, die auf „anlegen“ warten
"""
import datetime as dt
import random
from decimal import Decimal as D

from lotwise.einlesen import annahme, depots
from tests import test_einlesen_muster as m
from tests.muster import depot as muster

KONTO = "9999999 03"


def _isin(art, i):
    return f"ZZ00{art}{i:05d}0"


def belege(bekannt=70, je_bekannt=14, unbekannt=80, je_unbekannt=6, dividenden=130, auszuege=45, saat=7):
    rnd = random.Random(saat)
    start = dt.date(2019, 1, 2)
    aus, zeilen, n = [], [], 0
    papiere = [(_isin("KN", i), True) for i in range(bekannt)] + [(_isin("UN", i), False) for i in range(unbekannt)]
    for isin, gekannt in papiere:
        for j in range(je_bekannt if gekannt else je_unbekannt):
            n += 1
            tag = (start + dt.timedelta(days=rnd.randrange(0, 2500))).isoformat()
            st = str(rnd.randint(1, 400))
            e = m.abrechnung(isin=isin, datum=tag, stueck=st, kurs=f"{rnd.randint(500, 30000) / 100:.2f}", beleg=str(1_000_000 + n),
                             konto=KONTO, zeit=None, name="MUSTER " + isin[-6:])
            aus.append(e)
            if gekannt and len(zeilen) < 800 or not gekannt and j < 3:
                zeilen.append(m.umsatz(tag, "-" + e["vorgaenge"][0]["endbetrag"], "kauf", isin=isin,
                                       stueck=st, depot="01"))
    for i in range(dividenden):
        isin = _isin("KN", i % bekannt)
        tag = (start + dt.timedelta(days=rnd.randrange(0, 2500))).isoformat()
        aus.append(m.ertrag(isin=isin, zahltag=tag, ex_tag=tag, stueck=str(rnd.randint(1, 50)), brutto=f"{rnd.randint(100, 9000) / 100:.2f}",
                            steuern="0.00", depot="01"))
    zeilen.sort(key=lambda u: u["buchungstag"])
    je = -(-len(zeilen) // auszuege)
    for k in range(auszuege):
        teil = zeilen[k * je:(k + 1) * je]
        if teil:
            aus.append(m.kontoauszug(teil, konto=KONTO, von=teil[0]["buchungstag"], bis=teil[-1]["buchungstag"], nummer=str(k + 1)))
    return aus, [isin for isin, gekannt in papiere if not gekannt]


def bauen(pfad, **kw):
    con = m.leer(pfad, papiere=())
    for i in range(kw.get("bekannt", 70)):
        muster.papier(con, _isin("KN", i), name=f"Muster {i}")
    depots.konto_zuordnen(con, KONTO, "eigen")
    liste, unbekannt = belege(**kw)
    ordner = pfad.parent / "belege"
    for i in range(0, len(liste), 50):
        annahme.einreichen(con, [(f"g{i + j}.pdf", m.datei(e)) for j, e in enumerate(liste[i:i + 50])], ordner, lesen=m.lesen)
    return con, ordner, unbekannt

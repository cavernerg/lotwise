"""Erfundener großer Bestand, für die Dauer von Schreibvorgängen und für den Vergleich alter gegen
neuer Rechenweg: zwei Depots, 140 Papiere, rund 3.200 Buchungen, je Depot 13 Bestandsberichte (Quartalsenden), Splits,
Abspaltungen, ein Kennungswechsel, Teilverkäufe, Stornos, außer Kraft gesetzte Buchungen, Handbuchungen ohne Beleg,
Abweichungen zur Bank (Split nicht gebucht, Eingang ohne Beleg, Abgang ohne Beleg, Recht, Zeitversatz) und offene
Splitfragen des Kurslaufs, die genau zur Bank passen. Nur erfundene Daten, fest über die Saat.

    from tests.muster.schreibbestand import bauen
    con, info = bauen(pfad)          # info: {"splitfragen": [pruefpunkt_id, …], "stichtage": [...], ...}
"""
import datetime as dt
import json
import random
from fractions import Fraction

from lotwise.kern.ableitung import _buchungen as alle_buchungen, _Papiere, bestaende
from tests.muster import depot as muster

MIO = 10**6
DEPOTS = ("eigen", "zweit")
VERHAELTNISSE = ((2, 1), (3, 1), (1, 2), (5, 2), (10, 1), (1, 3))


def _isin(i):
    return f"ZZ00SB{i:05d}0"


def _stichtage(anzahl, bis=dt.date(2026, 9, 30)):
    tage, j, q = [], bis.year, (bis.month - 1) // 3
    while len(tage) < anzahl:
        m = 3 * (q + 1)
        ende = dt.date(j, m, 1) + dt.timedelta(days=32)
        tage.append((dt.date(ende.year, ende.month, 1) - dt.timedelta(days=1)).isoformat())
        q -= 1
        if q < 0:
            q, j = 3, j - 1
    return sorted(tage)


def _buchungen(con, rnd, papiere, anzahl, start, ende, ruhig):
    """Zufällige, aber feste Folge; Bestand je (Depot, Papier) in heutiger Stückelung mitgeführt, damit Verkäufe meist passen."""
    bestand = {}                      # (depot, papier) -> Fraction Stück am Tag
    ids, kaeufe, n_split, n_absp = [], [], 0, 0
    tage = (ende - start).days
    daten = sorted(start + dt.timedelta(days=rnd.randrange(tage)) for _ in range(anzahl))
    for tag in daten:
        t = tag.isoformat()
        dep = rnd.choice(DEPOTS + ("eigen",))
        frei = [p for p in papiere if not (p in ruhig and t >= ruhig[p])]
        p = rnd.choice(frei)
        zeit = rnd.choice((None, None, "09:12:00", "15:40:00"))
        hand = rnd.random() < .03
        quelle = {"quelle": "hand"} if hand else {}
        w = rnd.random()
        halten = [k for k, v in bestand.items() if v > 0 and k[1] in frei]
        if w < .42 or not halten:
            st = rnd.randint(1, 300) * MIO + rnd.choice((0, 0, 0, 500_000, 1))
            ids.append(muster.roh(con, "kauf", t, p, depot=dep, zeit=zeit, stueck_e6=st, netto_ct=rnd.randint(5_000, 2_000_000),
                                  gebuehren_ct=rnd.randint(0, 2_000), **quelle))
            kaeufe.append(ids[-1])
            bestand[dep, p] = bestand.get((dep, p), 0) + Fraction(st, MIO)
        elif w < .62:
            dep, p = rnd.choice(halten)
            hat = bestand[dep, p]
            st = hat if rnd.random() < .25 else Fraction(rnd.randint(1, max(1, int(hat * MIO) - 1)), MIO)
            st_e6 = int(st * MIO)
            if rnd.random() < .01:
                st_e6 += 3 * MIO               # selten: mehr verkauft als im Bestand
            art = rnd.choice(("verkauf",) * 8 + ("rueckgabe", "auslieferung"))
            betrag = {} if art == "auslieferung" and rnd.random() < .5 else {"netto_ct": rnd.randint(1_000, 2_500_000),
                                                                              "gebuehren_ct": rnd.randint(0, 1_500),
                                                                              "steuern_ct": rnd.randint(0, 9_000)}
            if art == "auslieferung" and betrag:
                betrag = {"netto_ct": betrag["netto_ct"], "brutto_ct": betrag["netto_ct"]}
            ids.append(muster.roh(con, art, t, p, depot=dep, zeit=zeit, stueck_e6=max(st_e6, 1), **betrag, **quelle))
            bestand[dep, p] = max(Fraction(0), hat - Fraction(st_e6, MIO))
        elif w < .82:
            dep, p = rnd.choice(halten)
            ex = (tag - dt.timedelta(rnd.randint(0, 20))).isoformat() if rnd.random() < .85 else None
            ids.append(muster.roh(con, rnd.choice(("dividende", "dividende", "ausschuettung")), t, p, depot=dep, ex_tag=ex,
                                  brutto_ct=rnd.randint(100, 90_000), netto_ct=rnd.randint(50, 70_000)))
        elif w < .85:
            ids.append(muster.roh(con, "gebuehr", t, None, depot=dep, unterart="depotentgelt", netto_ct=-rnd.randint(100, 5_000)))
        elif w < .87:
            st = rnd.randint(1, 80) * MIO
            ids.append(muster.roh(con, "einlieferung", t, p, depot=dep, stueck_e6=st, netto_ct=rnd.randint(1_000, 400_000)))
            bestand[dep, p] = bestand.get((dep, p), 0) + st / MIO
        elif w < .885 and n_split < 10:
            _, p = rnd.choice(halten)
            z, n = rnd.choice(VERHAELTNISSE)
            ids.append(muster.roh(con, "split", t, p, verh_z=z, verh_n=n))
            for k in bestand:
                if k[1] == p:
                    bestand[k] *= Fraction(z, n)
            n_split += 1
        elif w < .895 and n_absp < 6:
            dep, mutter = rnd.choice(halten)
            kind = rnd.choice([q for q in frei if q != mutter])
            st = rnd.randint(1, 40) * MIO
            ids.append(muster.roh(con, "abspaltung", t, kind, depot=dep, gegen_papier_id=mutter, stueck_e6=st,
                                  netto_ct=rnd.randint(100, 50_000), steuern_ct=rnd.randint(0, 900), ex_tag=t))
            bestand[dep, kind] = bestand.get((dep, kind), 0) + st / MIO
            n_absp += 1
        elif w < .93 and kaeufe:
            o = con.execute("SELECT * FROM buchung WHERE id = ?", (rnd.choice(kaeufe),)).fetchone()
            if not con.execute("SELECT 1 FROM buchung WHERE storno_von = ? OR id = ? AND aktiv = 0", (o["id"], o["id"])).fetchone():
                f = {k: o[k] for k in ("zeit", "stueck_e6", "netto_ct", "brutto_ct", "gebuehren_ct", "steuern_ct") if o[k] is not None}
                ids.append(muster.roh(con, "kauf", t if t >= o["datum"] else o["datum"], o["papier_id"], depot=o["depot_id"],
                                      storno_von=o["id"], **f))
        elif w < .96 and kaeufe:
            con.execute("UPDATE buchung SET aktiv = 0 WHERE id = ? AND NOT EXISTS (SELECT 1 FROM buchung WHERE storno_von = ?)",
                        (k := rnd.choice(kaeufe), k))
        else:
            dep, p = rnd.choice(halten)
            ids.append(muster.roh(con, "steuer", t, p, depot=dep, unterart="kapitalertragsteuer", brutto_ct=-900, netto_ct=-900))
    return ids


def bauen(pfad, saat=11, papiere=140, buchungen=3200, stichtage=13, splitfragen=6, wartende=40):
    rnd = random.Random(saat)
    con = muster.leere_db(pfad)
    con.execute("BEGIN")
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweites Depot')")
    pids = []
    for i in range(1, papiere + 1):
        yahoo = i % 4 == 0
        pids.append(muster.papier(con, _isin(i), name=f"Schreibmuster {i}", pid=i, art="Aktie",
                                  **({"kursquelle": "yahoo", "symbol": f"SB{i}.DE"} if yahoo else {})))
    neu = muster.papier(con, _isin(999), name="Schreibmuster Nachfolger", pid=999, art="Aktie")
    tage = _stichtage(stichtage)
    # Papiere mit einer offenen Splitfrage: ab Jahresanfang 2026 keine Buchungen mehr, die Bank zählt ab dem Split neu
    kandidaten = [pids[3 * k + 1] for k in range(2 * splitfragen)]
    ids = _buchungen(con, rnd, pids, buchungen, dt.date(2018, 1, 2), dt.date(2026, 9, 25), {p: "2026-01-01" for p in kandidaten})
    b, _ = alle_buchungen(con)
    jan = bestaende(b, _Papiere(b, []), ["2026-01-01"])["2026-01-01"]
    mit = [p for p in kandidaten if any(n > MIO and q == p for (_, q), n in jan.items())]
    fragen = {p: (f"2026-0{4 + k % 2}-{10 + k:02d}", *((2, 1), (3, 1), (4, 1), (10, 1), (5, 1))[k % 5])
              for k, p in enumerate(mit[:splitfragen])}
    # Kennungswechsel: das Papier mit den meisten Buchungen wird 2023 umgetauscht (1 alt -> 1 neu)
    alt = con.execute("""SELECT papier_id FROM buchung WHERE papier_id NOT IN (%s) AND art = 'kauf' AND datum < '2023-01-01'
                         GROUP BY papier_id ORDER BY count(*) DESC, papier_id LIMIT 1""" % ",".join(map(str, kandidaten))).fetchone()[0]
    muster.roh(con, "kennungswechsel", "2023-06-15", neu, gegen_papier_id=alt, verh_z=1, verh_n=1)
    # Belege: die meisten Importbuchungen haben einen Beleg (Rolle haupt)
    nr = 10_000
    for (bid,) in con.execute("SELECT id FROM buchung WHERE quelle = 'import' ORDER BY id").fetchall():
        if rnd.random() < .8:
            nr += 1
            muster.dokument(con, nr)
            con.execute("UPDATE dokument SET zustand = 'gebucht' WHERE id = ?", (nr,))
            muster.bezug(con, bid, nr)
    # Bestandsberichte: der Bestand laut App, dazu feste Abweichungen
    b, _ = alle_buchungen(con)
    pap = _Papiere(b, [])
    je_tag = bestaende(b, pap, tage)
    abweichend = pids[50:53]                   # U3, U5 und Zeitversatz
    nr = 90_000
    for depot in DEPOTS:
        for s in tage:
            nr += 1
            muster.dokument(con, nr)
            con.execute("UPDATE dokument SET zustand = 'gebucht', belegart = 'bestandsbericht' WHERE id = ?", (nr,))
            zeile = 0
            for (d, p), menge in sorted(je_tag[s].items()):
                if d != depot or menge <= 100:
                    continue
                st = round(menge / pap.faktor(p, s))
                letzte = None
                if p in fragen and s > fragen[p][0]:
                    st = st * fragen[p][1] // fragen[p][2]
                if p == abweichend[0] and s >= "2024-06-30":
                    st += 5 * MIO
                    letzte = "2024-05-02"
                if p == abweichend[1] and s >= "2025-03-31":
                    st = max(st - 2 * MIO, 0)
                zeile += 1
                isin = con.execute("SELECT isin FROM papier WHERE id = ?", (p,)).fetchone()[0]
                yahoo = p % 4 == 0
                con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, name_roh, stueck_e6,
                               kurs, marktwert_ct, datum_letzte_buchung) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                            (depot, s, nr, zeile, p, isin, f"SCHREIBMUSTER {p}", st, 20.0 if yahoo else None,
                             st * 20 // 10_000 if yahoo else None, letzte))
            if depot == "eigen" and s == "2025-09-30":      # durchlaufendes Recht ohne Kapitalmaßnahme
                zeile += 1
                con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, name_roh, stueck_e6)
                               VALUES (?,?,?,?,NULL,'XF000SB00011','ANR. SCHREIBMUSTER',?)""", (depot, s, nr, zeile, 7 * MIO))
    # Zeitversatz: Kauf drei Tage nach dem Stichtag, die Bank führt ihn schon (Datum letzte Buchung vor dem Stichtag)
    p = abweichend[2]
    muster.roh(con, "kauf", "2025-12-03", p, depot="eigen", stueck_e6=4 * MIO, netto_ct=40_000)
    r = con.execute("SELECT id, stueck_e6 FROM bestand_bank WHERE depot_id = 'eigen' AND stichtag = '2025-09-30' AND papier_id = ?",
                    (p,)).fetchone()
    if r:
        con.execute("UPDATE bestand_bank SET stueck_e6 = ?, datum_letzte_buchung = '2025-09-29' WHERE id = ?", (r[1] + 4 * MIO, r[0]))
    # Kurse der Quelle an den Stichtagen für die Yahoo-Papiere (einige weit daneben)
    for p in pids:
        if p % 4:
            continue
        for s in tage:
            k = 20.0 * (1.3 if p % 20 == 0 and s >= "2025-01-01" else 1.0)
            con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?, 'yahoo', ?, 'EUR', 'ok')", (p, s, k))
    # offene Splitfragen des Kurslaufs, passend zur Bank
    splitfragen_ids = []
    for p, (datum, z, n) in sorted(fragen.items()):
        splitfragen_ids.append(con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                                              VALUES ('kapitalmassnahme', 'split', ?, ?, ?, ?)""",
                                           (f"kapitalmassnahme:split:{p}:{datum}", p, f"Yahoo meldet einen Split {z}:{n}; Split buchen?",
                                            json.dumps({"datum": datum, "z": z, "n": n}))).lastrowid)
    # eine Splitfrage für eine Zeit ohne Bestand (gegenstandslos)
    leer = con.execute("""SELECT id FROM papier WHERE id NOT IN (SELECT papier_id FROM buchung WHERE papier_id IS NOT NULL)
                          AND id < 999 LIMIT 1""").fetchone()
    if leer:
        con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kapitalmassnahme', 'split', ?, ?,
                       'Yahoo meldet einen Split 2:1; Split buchen?', ?)""",
                    (f"kapitalmassnahme:split:{leer[0]}:2024-02-02", leer[0], json.dumps({"datum": "2024-02-02", "z": 2, "n": 1})))
    con.execute("COMMIT")
    if wartende:          # Belege unbekannter Papiere: sie warten auf „anlegen“ und laufen bei jedem Nachlauf mit
        from lotwise.einlesen import annahme
        from tests import test_einlesen_muster as m
        belege = [m.abrechnung(isin=f"ZZ00SBUN{i % 10:03d}0", datum=f"2026-0{1 + i % 8}-{1 + i % 27:02d}", stueck=str(1 + i),
                               beleg=str(7_000_000 + i), depot="00", zeit=None, name=f"UNBEKANNT {i % 10}") for i in range(wartende)]
        annahme.einreichen(con, [(f"w{i}.pdf", m.datei(e)) for i, e in enumerate(belege)], pfad.parent / "belege-schreib", lesen=m.lesen)
    return con, {"splitfragen": splitfragen_ids, "stichtage": tage, "buchungen": len(ids)}

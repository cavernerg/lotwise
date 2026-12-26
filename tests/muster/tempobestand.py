"""Erfundenes sehr großes Depot für die Tempo-Messungen von GET /api/depot: 20 Jahre, 150 Papiere, 6.000 Buchungen, 10.000
Kontobewegungen, 3 Depots mit je einem EUR-Konto, drei Konten in Fremdwährung und einem Tagesgeldkonto. Papiere mit täglichen
Kursen (EUR, USD, CHF), Bankpapiere mit wenigen Stützstellen, Splits, Umtausch, Überträge zwischen den Depots, Umbuchungen.
Direkt in die Datenbank gelegt wie tests/muster/kontofluss_gross.py. Nur erfundene Daten, fest über die Saat.

    from tests.muster.tempobestand import bauen
    con = bauen(pfad)                 # teil=0.25: ein Viertel davon (Papiere, Buchungen, Bewegungen)
"""
import datetime as dt
import json
import math
import random

from lotwise import db
from lotwise.einlesen import depots
from tests.muster.depot import leere_db, papier, roh

ANFANG, BIS = dt.date(2006, 12, 18), dt.date(2026, 12, 18)
DEPOTS = ("eigen", "zweit", "dritt")
# (Nummer, Währung, Depot, Auszüge): je Depot ein Hauptkonto, dazu Fremdwährung und Tagesgeld
KONTEN = [("999999911", "EUR", "eigen", 240), ("999999921", "EUR", "zweit", 240), ("999999931", "EUR", "dritt", 240),
          ("999999911", "USD", "eigen", 80), ("999999921", "CHF", "zweit", 80), ("999999912", "EUR", "eigen", 80),
          ("999999931", "USD", "dritt", 80)]
PAPIERE, BUCHUNGEN, BEWEGUNGEN = 150, 6000, 10_000


def _werktage(von):
    return [d.isoformat() for i in range((BIS - von).days + 1) if (d := von + dt.timedelta(i)).weekday() < 5]


def _pfad(rnd, n, start):
    aus = []
    for _ in range(n):
        start *= math.exp(rnd.gauss(0.0002, 0.012))
        aus.append(start)
    return aus


def _papiere(con, rnd, anzahl):
    tage = _werktage(dt.date(2015, 1, 2))
    for w, start in (("USD", 0.9), ("CHF", 0.95)):
        ft = _werktage(dt.date(2006, 1, 2))
        con.executemany("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES (?,?,?,'ezb')", [(w, t, k) for t, k in zip(ft, _pfad(rnd, len(ft), start))])
    for p in range(1, anzahl + 1):
        w = "USD" if p % 5 == 3 else "CHF" if p % 11 == 5 else "EUR"
        bank = p % 6 == 1
        papier(con, f"ZZ00TB{p:05d}0", name=f"Tempomuster {p}", pid=p, waehrung=w, art="Aktie", land="Welt",
               **({} if bank else {"kursquelle": "yahoo", "symbol": f"TB{p}.DE"}))
        if not bank:
            ab = rnd.randrange(300, 1800) if p % 3 == 0 else 0
            con.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?,'yahoo',?,?,'ok')",
                            [(p, t, k, w) for t, k in zip(tage[ab:], _pfad(rnd, len(tage) - ab, rnd.uniform(10, 200)))])
    for i in range(3):
        papier(con, f"ZZ00IDX{i:04d}0", name=f"Muster-Index {i}", pid=900 + i, kursquelle="yahoo", symbol=f"^TB{i}", ist_index=1)
        con.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?,'yahoo',?,'EUR','ok')",
                        [(900 + i, t, k) for t, k in zip(tage, _pfad(rnd, len(tage), 1000.0 * (i + 1)))])


def _vorgaenge(rnd, papiere, anzahl):
    """[(Tag, Depot, Papier, Art, Felder)]: je Papier Käufe, Teilverkäufe und Erträge, dazu wenige Kapitalmaßnahmen und Überträge."""
    aus, spanne = [], (BIS - ANFANG).days
    je = anzahl // papiere
    for p in range(1, papiere + 1):
        depot, w = DEPOTS[p % 3], None
        start = rnd.randrange(0, spanne // 2)
        tage = sorted(rnd.sample(range(start, spanne - 40), je - (2 if p % 10 in (2, 4) else 0)))
        bestand, preis = 0, rnd.randrange(1000, 20000)
        for n, tag in enumerate(tage):
            w, t = n % 5, (ANFANG + dt.timedelta(tag)).isoformat()
            stk = rnd.randrange(1, 60)
            if w in (0, 2) or bestand < 2:
                bestand += stk
                ct = stk * preis
                felder = dict(stueck_e6=stk * 10**6, brutto_ct=ct, gebuehren_ct=990, netto_ct=ct + 990, kurs=preis / 100, kurs_waehrung="EUR")
                aus.append((t, depot, p, "kauf", felder))
            elif w == 3:
                stk = max(1, min(bestand - 1, stk))
                bestand -= stk
                ct = stk * preis + rnd.randrange(0, 5000)
                aus.append((t, depot, p, "verkauf", dict(stueck_e6=stk * 10**6, brutto_ct=ct, gebuehren_ct=990, steuern_ct=ct // 50,
                                                          netto_ct=ct - 990 - ct // 50, kurs=preis / 100, kurs_waehrung="EUR")))
            else:
                ct = bestand * rnd.randrange(20, 300)
                aus.append((t, depot, p, "dividende", dict(ex_tag=t, brutto_ct=ct, steuern_ct=ct // 4, netto_ct=ct - ct // 4)))
        ende = (ANFANG + dt.timedelta(spanne - 30)).isoformat()
        if p % 10 == 2:                                    # alles in ein anderes Depot übertragen
            aus.append((ende, depot, p, "auslieferung", dict(stueck_e6=bestand * 10**6)))
            aus.append((ende, DEPOTS[(p + 1) % 3], p, "einlieferung", dict(stueck_e6=bestand * 10**6, netto_ct=bestand * preis)))
        elif p % 10 == 4:                                  # zwei Splits
            aus += [((ANFANG + dt.timedelta(start + (spanne - start) * k // 3)).isoformat(), depot, p, "split", dict(verh_z=2 + k, verh_n=1)) for k in (1, 2)]
    aus += [(t, d, p, a, f) for t, d, p, a, f in
            ((f"{2008 + k % 19}-0{1 + k % 9}-15", DEPOTS[k % 3], None, "steuer", dict(unterart="steuer", netto_ct=-(500 + k))) for k in range(anzahl - len(aus)))]
    return sorted(aus, key=lambda x: (x[0], x[1], x[2] or 0))


def _dokument(con, nr, art, daten):
    con.execute("INSERT INTO dokument(id,sha256,dateiname,pfad,quelle,belegart,zustand) VALUES (?,?,?,?,'upload',?,'gebucht')",
                (nr, f"{nr:064x}", f"{nr}.pdf", f"{nr}.pdf", art))
    con.execute("INSERT INTO extrakt(id,dokument_id,parser,parser_version,daten) VALUES (?,?,'muster','1',?)", (nr, nr, json.dumps(daten)))


def bauen(pfad, teil=1.0, saat=31):
    rnd, papiere = random.Random(saat), round(PAPIERE * teil)
    con = leere_db(pfad)
    con.execute("BEGIN")
    con.executemany("INSERT INTO depot(id, name) VALUES (?,?)", [("zweit", "Zweites Depot"), ("dritt", "Drittes Depot")])
    _papiere(con, rnd, papiere)
    haupt = {d: k for k, (_, w, d, _) in reversed(list(enumerate(KONTEN, 1))) if w == "EUR"}
    zeilen = []                                            # (Konto, Tag, Cent, Kategorie, Art, Quelle, Buchung, Gegenkonto)
    for tag, depot, p, art, felder in _vorgaenge(rnd, papiere, round(BUCHUNGEN * teil)):
        bid = roh(con, art, tag, papier_id=p, depot=depot, **felder)
        if felder.get("netto_ct") and art not in ("einlieferung",):
            ct = -felder["netto_ct"] if art == "kauf" else felder["netto_ct"]
            bank = {"kauf": ("kauf", "wertpapier"), "verkauf": ("verkauf", "wertpapier"), "dividende": ("ertrag", "ertrag")}.get(art, ("steuer", "steuer"))
            zeilen.append((haupt[depot], tag, ct, *bank, "buchung", bid, None))
    fehlt, spanne = round(BEWEGUNGEN * teil) - len(zeilen), (BIS - ANFANG).days
    for n in range(fehlt // 2 // 5):                       # Umbuchungen zum Tagesgeldkonto, zwei Tage unterwegs
        tag, ct = ANFANG + dt.timedelta(5 + n * (spanne - 20) // max(1, fehlt // 10)), 10_000 + 7 * n
        zeilen.append((1, tag.isoformat(), -ct, "zahlungsverkehr", "umbuchung", "bank", None, KONTEN[5][0]))
        zeilen.append((6, (tag + dt.timedelta(2)).isoformat(), ct, "zahlungsverkehr", "umbuchung", "bank", None, KONTEN[0][0]))
    for n in range(round(BEWEGUNGEN * teil) - len(zeilen)):
        k, ein = (1, 2, 3, 4, 5, 7)[n % 6], n % 3 > 0
        zeilen.append((k, (ANFANG + dt.timedelta(n * spanne // fehlt)).isoformat(), (1 if ein else -1) * (20_000 + n % 9_777),
                       "zahlungsverkehr", "einzahlung" if ein else "auszahlung", "vorschlag" if n % 9 == 0 else "bank", None, None))
    _konten(con, zeilen)
    con.execute("COMMIT")
    db.schreibe(con, lambda c: depots._setze_einstellung(c, "verrechnungskonten", {n: d for n, _, d, _ in KONTEN}))
    return con


def _konten(con, zeilen):
    """Bankkonten, Auszüge, Kontozeilen mit Fundstelle; je Buchung ein Beleg, verbunden mit ihrer Zeile."""
    spanne, dok, wechsel = (BIS - ANFANG).days, 0, {w: 0.9 for w in ("USD", "CHF")}
    je, wo, bewegung = {k: [] for k in range(1, len(KONTEN) + 1)}, {}, 0
    for z in sorted(zeilen, key=lambda z: z[1]):
        je[z[0]].append(z)
    for k, (nummer, w, _, anzahl) in enumerate(KONTEN, 1):
        con.execute("INSERT INTO bankkonto(id, nummer, waehrung) VALUES (?,?,?)", (k, nummer, w))
        saldo, i = 0, 0
        for a in range(anzahl):
            von, bis = (ANFANG + dt.timedelta(x) for x in (a * (spanne + 1) // anzahl, (a + 1) * (spanne + 1) // anzahl - 1))
            dok, alt, pos = dok + 1, saldo, 0
            von, bis = von.isoformat(), bis.isoformat()
            _dokument(con, dok, "kontoauszug", {"auszug": {"konto": nummer, "waehrung": w, "nummer": str(a + 1), "von": von, "bis": bis}, "konto_umsaetze": []})
            con.execute("INSERT INTO kontoauszug(dokument_id, konto, nummer, von, bis, saldo_alt_kw, saldo_neu_kw, sicher, erfasst) VALUES (?,?,?,?,?,?,?,1,1)",
                        (dok, k, str(a + 1), von, bis, alt, alt))
            while i < len(je[k]) and je[k][i][1] <= bis:
                _, tag, ct, kategorie, art, quelle, bid, gegen = je[k][i]
                i, pos, bewegung, saldo = i + 1, pos + 1, bewegung + 1, saldo + ct
                con.execute("""INSERT INTO kontobewegung(id, schluessel, konto, buchungstag, valuta, betrag_kw, waehrung, betrag_ct, saldo_kw, vorgang, text,
                               bankkategorie, wertpapier, suchtext, art, art_quelle, gegen_konto) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (bewegung, f"bew:{k}|{w}|{tag}|{tag}|{ct}|{saldo}#{bewegung}", k, tag, tag, ct, w, round(ct * wechsel.get(w, 1)), saldo,
                             kategorie.upper(), f"Zeile {bewegung}", kategorie, int(bid is not None), f"zeile {bewegung}", art, quelle, gegen))
                con.execute("INSERT INTO kontobewegung_fundstelle(dokument_id, position, bewegung_id, extrakt_id, saldo_kw) VALUES (?,?,?,?,?)",
                            (dok, pos, bewegung, dok, saldo))
                if bid is not None:
                    wo[bid] = dok, pos, nummer, tag
            con.execute("UPDATE kontoauszug SET saldo_neu_kw = ? WHERE dokument_id = ?", (saldo, dok))
    for bid, (auszug, pos, nummer, tag) in wo.items():
        dok += 1
        _dokument(con, dok, "abrechnung", {"vorgaenge": [{"buchungskonto": nummer, "valuta": tag}], "text": "x" * 1500})
        con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, rolle) VALUES (?,?,?,'haupt')", (bid, dok, dok))
        con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?,'bestaetigung')", (bid, auszug, auszug, pos))

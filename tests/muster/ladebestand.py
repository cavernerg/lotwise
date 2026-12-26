"""Erfundener großer Bestand für die Ladezeit der Lese-Routen (GET /api/depot, Prüfliste, Sammelweg):
der Schreibbestand (zwei Depots, 140 Papiere, rund 3.200 Buchungen, Bestandsberichte, Splitfragen, wartende Belege), dazu
tägliche Kurse über die ganze Zeitachse (rund 210.000 Zeilen, Papiere in USD und CHF, drei Indizes, Lücken, gesperrte Kurse,
Yahoo-Papiere ganz ohne Yahoo-Kurs), Devisenkurse ab 2003, Bankpapiere mit Kursen aus Berichten und Belegen (linear), einige
Anleihen und rund 40 offene Fragen zu Kapitaltransaktionen laut Kontoauszug (fällige Anleihen ohne ISIN, Belastungen am
Mutterpapier einer Abspaltung, Knock-outs, Kapitalrückzahlungen, Steuern und Entgelte). Nur erfundene Daten, fest über die Saat.

    from tests.muster.ladebestand import bauen
    con = bauen(pfad)
"""
import datetime as dt
import json
import math
import random

from lotwise import db
from tests.muster import depot as muster
from tests.muster import schreibbestand

BIS = dt.date(2026, 12, 18)
BANK = lambda i: i % 4 == 1                      # rund 35 Bankpapiere (linear zwischen Stützstellen)
ANLEIHEN = (5, 9, 13, 17, 21, 25, 29, 33)          # Bankpapiere, die als Anleihe gelten (fällige Wertpapiere ohne ISIN)
OHNE_YAHOO = (6, 7)                               # Yahoo-Papiere ganz ohne Yahoo-Kurs (Rückfall auf Bankstützstellen)
TOECHTER = ((998, 30, "2025-09-30"), (997, 42, "2025-06-30"), (996, 58, "2024-12-31"))   # (Tochter, Mutter, Stichtag)


def _werktage(von, bis=BIS):
    d, aus = von, []
    while d <= bis:
        if d.weekday() < 5:
            aus.append(d.isoformat())
        d += dt.timedelta(1)
    return aus


def _reihe(rnd, tage, start):
    """Zufallspfad mit vielen Nachkommastellen (wie Yahoo und umgerechnete Kurse)."""
    k, aus = start, []
    for _ in tage:
        k *= math.exp(rnd.gauss(0.0002, 0.015))
        aus.append(k)
    return aus


def _kurse(con, rnd):
    papiere = [r[0] for r in con.execute("SELECT id FROM papier WHERE kursquelle = 'yahoo' ORDER BY id")]
    alle = _werktage(dt.date(2015, 10, 1))
    for pid in papiere:
        if pid in OHNE_YAHOO:
            continue
        ab = rnd.randrange(500, 2400) if pid % 3 else 0          # ein Drittel ab Beginn der Zeitachse, der Rest später
        tage = alle[ab:]
        if pid % 10 == 3:                                         # Lücke von gut einem Jahr
            tage = tage[:300] + tage[600:]
        werte = _reihe(rnd, tage, rnd.uniform(5, 400))
        status = ["gesperrt" if pid % 9 == 0 and i % 97 == 0 else "ok" for i in range(len(tage))]
        w = con.execute("SELECT waehrung FROM papier WHERE id = ?", (pid,)).fetchone()[0]
        con.executemany("INSERT OR IGNORE INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?, 'yahoo', ?,?,?)",
                        [(pid, t, k, w, s) for t, k, s in zip(tage, werte, status)])
    for i, name in enumerate(("Muster-Weltindex", "Muster-Europaindex", "Muster-Technikindex")):
        pid = muster.papier(con, f"ZZ00IDX{i:04d}0", name=name, pid=900 + i, kursquelle="yahoo", symbol=f"^MI{i}", ist_index=1)
        con.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?, 'yahoo', ?, 'EUR', 'ok')",
                        list(zip([pid] * len(alle), alle, _reihe(rnd, alle, 1000.0 * (i + 1)))))


def _devisen(con, rnd):
    tage = _werktage(dt.date(2003, 1, 2))
    for w, start in (("USD", 0.9), ("CHF", 0.7), ("GBP", 1.2)):
        con.executemany("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES (?,?,?, 'ezb')",
                        [(w, t, k) for t, k in zip(tage, _reihe(rnd, tage, start))])


def _bankkurse(con, rnd):
    """Bankpapiere: Kurs in jeder Berichtszeile und in Kauf/Verkauf, dazu ein paar Handkurse."""
    for (pid,) in con.execute("SELECT id FROM papier WHERE kursquelle <> 'yahoo' AND ist_index = 0").fetchall():
        basis = rnd.uniform(10, 200)
        con.execute("""UPDATE bestand_bank SET kurs = round(? * (1 + (julianday(stichtag) - julianday('2018-01-01')) / 4000.0), 4),
                       kurs_waehrung = 'EUR' WHERE papier_id = ?""", (basis, pid))
        con.execute("""UPDATE buchung SET kurs = round(? * (1 + (julianday(datum) - julianday('2018-01-01')) / 3900.0), 3), kurs_waehrung = 'EUR'
                       WHERE papier_id = ? AND art IN ('kauf', 'verkauf')""", (basis, pid))
        if pid % 8 == 1:
            con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, '2026-11-20', 'hand', ?, 'EUR', 'ok')",
                        (pid, round(basis * 1.3, 2)))


def _toechter(con):
    """Abspaltungen, die die Bank führt, die App nicht: Tochter taucht im Bericht mit demselben „Datum letzte Buchung“ wie die
    Mutter auf (der Abgleich fragt nach dem Eingang); die Steuer darauf kommt als Kontozeile am Mutterpapier."""
    zeilen = []
    for kind, mutter_, stichtag in TOECHTER:
        muster.papier(con, f"ZZ00SBTO{kind:03d}0", name=f"Tochter {kind}", pid=kind, art="Aktie", kursquelle="yahoo", symbol=f"T{kind}.DE")
        tag = (dt.date.fromisoformat(stichtag) - dt.timedelta(40)).isoformat()
        r = con.execute("""SELECT id, dokument_id, zeile FROM bestand_bank WHERE depot_id = 'eigen' AND stichtag = ? AND papier_id = ?""",
                        (stichtag, mutter_)).fetchone()
        if r is None:
            continue
        con.execute("UPDATE bestand_bank SET datum_letzte_buchung = ? WHERE id = ?", (tag, r[0]))
        nr = con.execute("SELECT max(zeile) FROM bestand_bank WHERE dokument_id = ?", (r[1],)).fetchone()[0] + 1
        con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, name_roh, stueck_e6, kurs,
                       marktwert_ct, datum_letzte_buchung) VALUES ('eigen', ?, ?, ?, ?, ?, ?, ?, 12.5, ?, ?)""",
                    (stichtag, r[1], nr, kind, f"ZZ00SBTO{kind:03d}0", f"TOCHTER {kind}", 8 * 10**6, 8 * 1250, tag))
        tage = _werktage(dt.date.fromisoformat(tag) - dt.timedelta(5))
        con.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?, 'yahoo', ?, 'EUR', 'ok')",
                        [(kind, t, 12.5 + (i % 50) / 7) for i, t in enumerate(tage)])
        zeilen.append((mutter_, tag))
    return zeilen


def _kontofragen(con, rnd, toechter):
    """Offene Fragen kapitalmassnahme/konto, so wie konto.py sie anlegt (ohne Auszug: Schlüssel mit eigener Nummer)."""
    isin = dict(con.execute("SELECT id, isin FROM papier").fetchall())
    gehalten = [r[0] for r in con.execute("""SELECT papier_id FROM buchung WHERE depot_id = 'eigen' AND art = 'kauf' AND aktiv = 1
                                             GROUP BY papier_id ORDER BY papier_id""")]
    fragen = []

    def frage(pid, tag, betrag, kategorie, vorschlag, stueck=None, mit_isin=True):
        u = {"position": len(fragen) + 1, "buchungstag": tag, "valuta": tag, "betrag": betrag, "waehrung": "EUR",
             "vorgang": kategorie.upper(), "kategorie": kategorie, "stueck": stueck, "isin": isin.get(pid) if mit_isin else None,
             "wkn": None, "belegnummer": None, "name": f"SCHREIBMUSTER {pid}" if pid else "ANLEIHE FAELLIG"}
        fragen.append((pid if mit_isin else None, {"position": u["position"], "depot": "eigen", "umsatz": u, "vorschlag": vorschlag,
                                                  "tag": tag, "waehrung": "EUR"}))

    for k in range(4):                    # fällig ohne ISIN: welche Anleihe?
        tag = f"202{3 + k % 3}-0{3 + k}-15"
        frage(None, tag, "1000.00", "faellig", {"art": "rueckzahlung", "grund": "fällige Wertpapiere", "betrag": "1000.00"},
              stueck=str(10 + k), mit_isin=False)
    for mutter_, tag in toechter:          # Steuer auf die Abspaltung, gebucht am Mutterpapier
        frage(mutter_, tag, "-12.34", "kapitaltransaktion", {"art": "entgelt", "grund": "kleine Belastung je Stück", "betrag": "-12.34"})
        frage(mutter_, tag, "-80.00", "kapitaltransaktion", {"art": "bezug", "grund": "Belastung je Stück wie ein Bezugspreis",
                                                             "stueck": "4", "kurs": "20.00", "betrag": "-80.00"}, stueck="4")
    for k in range(10):                   # Knock-outs mit und ohne Stückzahl
        pid = gehalten[(7 * k) % len(gehalten)]
        tag = f"202{2 + k % 4}-{1 + k:02d}-1{k % 9}"
        frage(pid, tag, f"{rnd.randint(0, 900)}.50", "kapitaltransaktion",
              {"art": "knock_out", "grund": "Hebelprodukt ausgebucht", "restwert": f"{rnd.randint(0, 900)}.50",
               "stueck": str(5 + k) if k % 2 else None}, stueck=str(5 + k) if k % 2 else None)
    for k in range(8):                    # Kapitalrückzahlungen
        pid = gehalten[(11 * k + 3) % len(gehalten)]
        frage(pid, f"202{1 + k % 5}-0{1 + k}-2{k % 8}", f"{rnd.randint(5, 300)}.00", "kapitaltransaktion",
              {"art": "kapitalrueckzahlung", "grund": "Gutschrift ohne Abgang der Stücke", "betrag": "1.00"})
    for k in range(10):                   # Entgelte und Steuern am Papier, einige ohne bekanntes Papier
        pid = gehalten[(13 * k + 5) % len(gehalten)]
        frage(pid, f"202{k % 6}-1{k % 3}-0{1 + k % 9}", f"-{rnd.randint(1, 60)}.{k}0", "kapitaltransaktion",
              {"art": "entgelt" if k % 2 else "steuer", "grund": "kleine Belastung je Stück", "betrag": "-1.00"}, mit_isin=k % 4 != 0)
    for i, (pid, d) in enumerate(fragen):
        con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kapitalmassnahme', 'konto', ?, ?,
                       'Kapitaltransaktion laut Kontoauszug: wie vorgeschlagen buchen?', ?)""",
                    (f"kapitalmassnahme:konto:muster:{i}", pid, json.dumps(d)))


def _unbekannte(con):
    """Fragen nach unbekannten Papieren, wie das Einlesen sie anlegt (ohne die Belege selbst einzulesen: das dauert)."""
    for i in range(10):
        isin = f"ZZ00SBUN{i:03d}0"
        con.execute("""INSERT INTO pruefpunkt(art, schluessel, text, daten) VALUES ('unbekanntes_papier', ?, ?, ?)""",
                    (f"unbekanntes_papier:{isin}", f"Unbekanntes Papier {isin}: anlegen?",
                     json.dumps({"isin": isin, "wkn": None, "bankname": f"UNBEKANNT {i}"})))


def bauen(pfad, saat=23):
    rnd = random.Random(saat)
    con, _ = schreibbestand.bauen(pfad, wartende=0)
    con.execute("BEGIN")
    for (pid,) in con.execute("SELECT id FROM papier WHERE ist_index = 0 AND id < 900").fetchall():
        if BANK(pid):
            con.execute("UPDATE papier SET art = ? WHERE id = ?", ("Anleihe" if pid in ANLEIHEN else "Aktie", pid))
        else:
            w = "USD" if pid % 7 == 3 else "CHF" if pid % 11 == 5 else "EUR"
            con.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = ?, waehrung = ? WHERE id = ?", (f"SB{pid}.DE", w, pid))
    _kurse(con, rnd)
    _devisen(con, rnd)
    _bankkurse(con, rnd)
    toechter = _toechter(con)
    _kontofragen(con, rnd, toechter)
    _unbekannte(con)
    con.execute("COMMIT")
    db.schreibe(con, lambda c: None)       # Nachbewertung: Abgleich und Fragen dazu wie nach einem Schreibvorgang
    return con

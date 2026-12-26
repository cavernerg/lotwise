"""Großes Muster für die Ein- und Auszahlungen: 3.100 Buchungen, 4.700 Kontobewegungen aus 947 Auszügen, 9 Bankkonten (4 EUR, 3 CHF, 2 USD)
in 2 Depots. Direkt in die Datenbank gelegt, in der Form, die das Einlesen hinterlässt: je Buchung eine Abrechnung mit Extrakt (rolle haupt,
ohne Position), je Kontozeile eine Fundstelle, die Verbindung als rolle bestaetigung mit Position. Alles erfunden."""
import datetime as dt
import json

from lotwise import db
from lotwise.einlesen import depots
from tests.muster.depot import leere_db, papier, roh

KONTEN = [("999999911", "EUR", "eigen", 317), ("999999912", "EUR", "eigen", 120), ("999999911", "USD", "eigen", 90), ("999999911", "CHF", "eigen", 60),
          ("999999912", "CHF", "eigen", 60), ("999999921", "EUR", "zweit", 140), ("999999921", "USD", "zweit", 70), ("999999922", "CHF", "zweit", 50),
          ("999999931", "EUR", None, 40)]
BUCHUNGEN, BEWEGUNGEN, OHNE_ZAHLUNG = 3100, 4700, 170
ANFANG = dt.date(2012, 1, 1)
ARTEN = (("kauf", "kauf", -1), ("dividende", "ertrag", 1), ("verkauf", "verkauf", 1), ("dividende", "ertrag", 1))


def _dokument(con, nr, art, daten):
    con.execute("INSERT INTO dokument(id,sha256,dateiname,pfad,quelle,belegart,zustand) VALUES (?,?,?,?,'upload',?,'gebucht')",
                (nr, f"{nr:064x}", f"{nr}.pdf", f"{nr}.pdf", art))
    con.execute("INSERT INTO extrakt(id,dokument_id,parser,parser_version,daten) VALUES (?,?,'muster','1',?)", (nr, nr, json.dumps(daten)))


def bauen(pfad, faktor=1):
    """faktor: so viel Mal so viele Auszüge, Bewegungen und Buchungen."""
    con = leere_db(pfad)
    con.execute("BEGIN")
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweites Depot')")
    papier(con, "ZZ0000000011", pid=1)
    for w, kurs in (("USD", 0.9), ("CHF", 1.0)):
        con.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES (?,'2011-12-30',?,'ezb')", (w, kurs))
    auszuege, ort = [], {}
    for k, (nummer, waehrung, _, anzahl) in enumerate(KONTEN, 1):
        con.execute("INSERT INTO bankkonto(id, nummer, waehrung) VALUES (?,?,?)", (k, nummer, waehrung))
        n = anzahl * faktor
        auszuege += [(k, i, ANFANG + dt.timedelta(i * 5000 // n), ANFANG + dt.timedelta((i + 1) * 5000 // n - 1)) for i in range(n)]
    auszuege.sort(key=lambda a: (a[2], a[0]))
    saldo = {k: 0 for k in range(1, len(KONTEN) + 1)}
    dok = len(auszuege)
    buchungen, zeilen = 0, 0
    mit_zeile, ziel = (BUCHUNGEN - OHNE_ZAHLUNG) * faktor, BEWEGUNGEN * faktor
    for nr, (k, i, von, bis) in enumerate(auszuege, 1):
        nummer, waehrung, depot, _ = KONTEN[k - 1]
        alt, us = saldo[k], []
        for pos in range(1, ziel * nr // len(auszuege) - ziel * (nr - 1) // len(auszuege) + 1):
            tag = (von + dt.timedelta(min(pos, (bis - von).days))).isoformat()
            zeilen += 1
            bucht = depot and buchungen < mit_zeile and pos > 1
            art, kategorie, vz = ARTEN[zeilen % 4] if bucht else (None, "zahlungsverkehr", 1 if zeilen % 3 else -1)
            betrag = vz * (1000 + zeilen % 977)
            saldo[k] += betrag
            con.execute("""INSERT INTO kontobewegung(id, schluessel, konto, buchungstag, valuta, betrag_kw, waehrung, betrag_ct, saldo_kw, vorgang, text,
                           bankkategorie, wertpapier, suchtext, art, art_quelle) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (zeilen, f"bew:{k}|{waehrung}|{tag}|{tag}|{betrag}|{saldo[k]}#{zeilen}", k, tag, tag, betrag, waehrung, betrag, saldo[k],
                         kategorie.upper(), f"Zeile {zeilen}", kategorie, int(bool(bucht)), f"zeile {zeilen}",
                         ("ertrag" if art == "dividende" else "wertpapier") if bucht else "einzahlung" if vz > 0 else "auszahlung",
                         "buchung" if bucht else "vorschlag"))
            us.append((pos, zeilen, saldo[k]))
            if bucht:
                buchungen += 1
                ort[zeilen] = (nr, pos, depot, art, tag, abs(betrag), nummer)
        daten = {"auszug": {"konto": nummer, "waehrung": waehrung, "nummer": str(i + 1), "von": von.isoformat(), "bis": bis.isoformat()}, "konto_umsaetze": []}
        _dokument(con, nr, "kontoauszug", daten)
        con.execute("""INSERT INTO kontoauszug(dokument_id, konto, nummer, von, bis, saldo_alt_kw, saldo_neu_kw, sicher, erfasst)
                       VALUES (?,?,?,?,?,?,?,1,1)""", (nr, k, str(i + 1), von.isoformat(), bis.isoformat(), alt, saldo[k]))
        con.executemany("INSERT INTO kontobewegung_fundstelle(dokument_id, position, bewegung_id, extrakt_id, saldo_kw) VALUES (?,?,?,?,?)",
                        [(nr, pos, z, nr, s) for pos, z, s in us])
    fehlt = BUCHUNGEN * faktor - buchungen
    ohne = [(None, None, "eigen", "dividende", (ANFANG + dt.timedelta(40 + j * 4900 // fehlt)).isoformat(), 1500, "999999911") for j in range(fehlt)]
    for nr, pos, depot, art, tag, cent, nummer in [*ort.values(), *ohne]:
        dok += 1
        bid = roh(con, art, tag, depot=depot, netto_ct=cent, **({} if art == "dividende" else {"stueck_e6": 1_000_000}))
        _dokument(con, dok, "abrechnung", {"vorgaenge": [{"buchungskonto": nummer, "valuta": tag}], "text": "x" * 1500})
        con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, rolle) VALUES (?,?,?,'haupt')", (bid, dok, dok))
        if nr:
            con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?,'bestaetigung')", (bid, nr, nr, pos))
    con.execute("COMMIT")
    db.schreibe(con, lambda c: depots._setze_einstellung(c, "verrechnungskonten", {n: d for n, _, d, _ in KONTEN if d}))
    return con

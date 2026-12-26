"""Muster mit ZWEI Depots und zwei Verrechnungskonten: das Musterdepot („eigen“, Eigenes Depot) und ein Zweitdepot („zweit“).
Nur erfundene Nummern (999999…)."""
import json
import sqlite3

from lotwise import db
from lotwise.einlesen import depots

import muster_server as ms

ZWEIT = ("zweit", "Zweitdepot")
KONTEN = {"9999999 01": "eigen", "9999999 02": "zweit"}


def einrichten(env):
    pfad = ms.datenbank(env)
    con = sqlite3.connect(pfad)
    con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES (?, ?, ?)", (*ZWEIT, json.dumps(["999999999902"])))
    con.commit(); con.close()
    con = db.oeffnen(pfad)
    for konto, depot in KONTEN.items():
        depots.konto_zuordnen(con, konto, depot)
    con.close()


def frage(env, art, unterart=None, *, isin=None, daten=None, dokument=False, text="Frage im Muster."):
    """Prüfpunkt anlegen wie der Server (papier_id aus der ISIN); dokument=True hängt den ersten Musterbeleg an. Gibt die ID."""
    con = sqlite3.connect(ms.datenbank(env))
    pid = con.execute("SELECT id FROM papier WHERE isin = ?", (isin,)).fetchone()[0] if isin else None
    dok = con.execute("SELECT min(id) FROM dokument").fetchone()[0] if dokument else None
    n = con.execute("SELECT count(*) FROM pruefpunkt").fetchone()[0]
    i = con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, dokument_id, text, daten) VALUES (?,?,?,?,?,?,?)",
                    (art, unterart, f"{art}:{unterart}:muster:{n}", pid, dok, text, json.dumps(daten) if daten else None)).lastrowid
    con.commit(); con.close()
    return i


def buchungen(env, **wo):
    con = sqlite3.connect(ms.datenbank(env)); con.row_factory = sqlite3.Row
    sql = "SELECT * FROM buchung WHERE aktiv = 1" + "".join(f" AND {k} = ?" for k in wo)
    r = [dict(x) for x in con.execute(sql + " ORDER BY id", tuple(wo.values()))]; con.close()
    return r


# Erfundene Belege des Zweitdepots (Depot und Konto 999 9999999 02), für Wege mit echten Vorschlägen des Servers
from tests.muster import pdf as M  # noqa: E402

KRAN = ("ZZ00KRAN0005", "ZZKRAN", "KRANICH LOGISTIK AG")
LIND = ("ZZ00LIND0009", "ZZLIND", "LINDENHOF IMMOBILIEN AG")
MOEN = ("ZZ00MOEN0006", "ZZMOEN", "MOEWE NETZE AG")


def kauf(papier, stueck, kurs, kurswert, belastung, datum, beleg):
    isin, wkn, name = papier
    return M.pdf(M.abrechnung(name=(name,), wkn=wkn, isin=isin, stueck=stueck, kurs=kurs, schluss=f"{datum} / 10:00",
                              geld=(("Kurswert", "EUR", kurswert), ("Provision", "EUR", "9,90")), ende=(("Belastung", "EUR", belastung),),
                              datum=datum, valuta=datum, beleg=beleg, konto="9999999 02", depot="9999999 02"))


def kauf_kranich():
    return kauf(KRAN, "10", "12,00", "120,00", "129,90", "05.01.2026", "7100000001 / 000001")


def kauf_lindenhof():
    return kauf(LIND, "10", "20,00", "200,00", "209,90", "06.01.2026", "7100000002 / 000002")


def bericht(stichtag, positionen, depot="9999999 02"):
    """positionen = [(papier, stueck, kurs, marktwert)] als Kundenreporting des Zweitdepots (oder des genannten Depots)."""
    return M.pdf(M.bestand([M.position(stueck=s, name=(p[2],), wkn=p[1], isin=p[0], waehrung="EUR", kurs=k, marktwert=mw, anteil="1,00", datum=stichtag)
                            for p, s, k, mw in positionen], stichtag=stichtag, depot=depot))


def bericht_maerz():
    return bericht("31.03.2026", [(KRAN, "10", "12,00000", "120,00"), (LIND, "10", "20,00000", "200,00")])


def bericht_juni():
    """Kranich 4:1 geteilt (Bank 40 statt 10), Lindenhof 5 Stück mehr (Eingang ohne Beleg)."""
    return bericht("30.06.2026", [(KRAN, "40", "3,00000", "120,00"), (LIND, "15", "20,00000", "300,00")])


def bericht_september():
    """Dazu 30 Möwe, die die App im Zweitdepot nicht kennt (nach einer Kapitalmaßnahme: Abspaltung oder Sachdividende)."""
    return bericht("30.09.2026", [(KRAN, "40", "3,00000", "120,00"), (LIND, "15", "20,00000", "300,00"), (MOEN, "30", "20,00000", "600,00")])


KAPITAL = ("15.07.2026", "14.07.2026", "+ 6,00", ["KAPITALTRANSAKTIONEN          STK/NOM:          10", "LINDENHOF IMMOBILIEN AG",
                                                 "WKNZZLINDISIN:ZZ00LIND0009             BELEGNR.", "00000000000      IHRE REF: DEP 999/999999902"])
# dieselbe Zeile als kleine Belastung (Entgelt am Papier): ein fertiger Vorschlag; die Gutschrift oben ist eine Auswahl
KAPITAL_ENTGELT = (KAPITAL[0], KAPITAL[1], "- 6,00", KAPITAL[3])
ERSTATTUNG = ("20.07.2026", "20.07.2026", "+ 3,20", ["ERSTATTUNG AUSL. QUELLENSTEUER", "KRANICH LOGISTIK AG", "WKNZZKRANISIN:ZZ00KRAN0005"])


def auszug(zeilen, von, bis, datum, nummer):
    summe = sum(float(z[2].replace(" ", "").replace(".", "").replace(",", ".")) for z in zeilen)
    neu = f"{'+' if 1000 + summe >= 0 else '-'} {abs(1000 + summe):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return M.pdf(M.kontoauszug(list(zeilen), konto="9999999 02", von=von, bis=bis, alt=(von, "+ 1.000,00"), neu=neu, datum=datum, auszug=nummer))


ENTGELT = ("31.08.2026", "31.08.2026", "- 18,40", ["Wertpapier-Depot       999 9999999 02", "Basispreis          für das 2. Quartal 2026"])
OHNE_ISIN = ("17.08.2026", "16.08.2026", "+ 4,00", ["KAPITALTRANSAKTIONEN          STK/NOM:          10", "UNBEKANNTE BEZEICHNUNG",
                                                   "00000000000      IHRE REF: DEP 999/999999902"])


# Kauf Lindenhof laut Konto mit der Belegnummer der Abrechnung, aber anderem Betrag (dort 209,90)
KAUFZEILE = ("06.01.2026", "06.01.2026", "- 250,00", ["WERTPAPIER-KAUF            FIL/DEPOT-NR:", "999/9999999 02          STK/NOM:          10",
                                                      "LINDENHOF IMMOBILIEN AG", "WKNZZLINDISIN:ZZ00LIND0009             BELEGNR.", "7100000002"])


def auszug_august(*zeilen):
    return auszug(zeilen, "01.08.2026", "31.08.2026", "31. August 2026", "8")


def bericht_turbo():
    """März mit 5 Turbo (Kurs nur von der Bank, an dem Tag kein Börsenkurs): Eingang zum Börsenwert laut Bankbericht."""
    turbo = ("ZZ00MUST0010", "ZZMUST", "TURBO LONG MUSTER-INDEX")
    return bericht("31.03.2026", [(KRAN, "10", "12,00000", "120,00"), (turbo, "5", "1,20000", "6,00")])


def auszug_juli(*zeilen):
    """Kontoauszug des Zweitdepot-Kontos: Kapitaltransaktion (Lindenhof) und Quellensteuer-Erstattung ohne Depotnummer (Kranich,
    das in beiden Depots liegt: Depot nicht eindeutig)."""
    zeilen = zeilen or (KAPITAL, ERSTATTUNG)
    summe = sum(float(z[2].replace(" ", "").replace(",", ".")) for z in zeilen)
    neu = f"+ {1000 + summe:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return M.pdf(M.kontoauszug(list(zeilen), konto="9999999 02", von="01.07.2026", bis="31.07.2026", alt=("30.06.2026", "+ 1.000,00"), neu=neu,
                               datum="31. Juli 2026"))


def dividende_anrecht(zahltag="10.08.2026", extag="05.08.2026", datum="11. August 2026", stueck="10"):
    """Dividende auf Anrechte des Lindenhof (eigene Kennung ZZ00LINDBR01) im Zweitdepot; mehr Stück als im Bestand: die Frage
    wartet auf den Zugang (anrecht_dividende)."""
    betrag = f"{int(stueck) * 0.5:.2f}".replace(".", ",") + " EUR"
    return M.pdf(M.ertrag(stueck=f"{stueck},000000", wkn="ZZLIBR", isin="ZZ00LINDBR01", name=("LINDENHOF IMMOBILIEN AG ANRECHTE",),
                          je=("Dividende pro Stück", "0,5000000000 EUR"), rechts=(("Zahlbar", zahltag), ("Ex-Tag", extag), ("Geschäftsjahr", zahltag[-4:])),
                          ursprungsland="Deutschland", geld=(("Bruttoertrag", betrag),), umrechnung=None, wert=("Gutschrift mit Wert", zahltag, betrag),
                          steuer=(), konto_satz=f"Wir überweisen den Betrag von {betrag} auf Ihr Konto 9999999 02.", datum=datum,
                          depot="999 9999999 02"))

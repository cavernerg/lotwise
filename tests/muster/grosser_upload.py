"""Bestand eines neuen Nutzers in wählbarer Größe, frei erfunden: Kontoauszüge, Abrechnungen und Erträge aus zwei Depots.

Je Kontoauszug ein Kauf im ersten und einer im zweiten Depot, dazu jeder zweite Auszug eine Dividende. Jeder Auszug nennt seine Käufe
und eine Steuererstattung; je nach Zeile gehört sie eindeutig in ein Depot oder zu einem Papier in beiden (Frage)."""
import datetime as dt

from tests import test_einlesen_muster as m

KONTO = "8888888 03"
DEPOTS = ("888 8888888 01", "888 8888888 02")
PAPIERE = 12        # so viele je Depot
BEIDE = 5           # so viele davon liegen in beiden Depots


def isin(nr):
    return f"ZZ00GU{nr:04d}07"


def belege(auszuege, jeder=5):
    """[(Dateiname, Extrakt)], Auszüge zuerst. jeder: jeder wievielte Auszug eine Erstattung ohne Papierangabe und eine zu einem Papier
    in beiden Depots hat; 0 = keiner."""
    n, aus, rest = PAPIERE, [], []
    for i in range(auszuege):
        tag = (dt.date(2004, 1, 5) + dt.timedelta(days=11 * i)).isoformat()
        eins, zwei = i % n, i % BEIDE if i % 2 else n + i % n
        zeilen = []
        for k, p in enumerate((eins, zwei)):
            nr, stueck, kurs = f"{7_000_000 + 2 * i + k}", str(3 + (i + k) % 17), f"{11 + (i * 7 + k) % 40}.40"
            e = m.abrechnung(isin=isin(p), datum=tag, stueck=stueck, kurs=kurs, gebuehren=("4.35",), beleg=nr, depot=DEPOTS[k],
                             konto=KONTO, wkn=None, name=f"Muster {p} AG")
            rest.append((f"abrechnung-{i:04d}-{k}.pdf", e))
            zeilen.append(m.umsatz(tag, "-" + e["vorgaenge"][0]["endbetrag"], "kauf", belegnummer=nr, stueck=stueck, isin=isin(p)))
        if i % 2:
            rest.append((f"ertrag-{i:04d}.pdf", m.ertrag(isin=isin(eins), zahltag=tag, ex_tag=tag, stueck="2", brutto=f"{4 + i % 9}.80",
                                                          steuern="0.60", depot=DEPOTS[0], buchungskonto="8888888 09", wkn=None)))
        zeilen.append(m.umsatz(tag, f"{1 + i % 5}.{17 + i % 70}", "steuererstattung_wertpapier", isin=isin(BEIDE + i % (n - BEIDE))))
        if jeder and i % jeder == 0:
            zeilen.append(m.umsatz(tag, f"{2 + i % 7}.{11 + i % 80}", "steuererstattung_wertpapier"))
            zeilen.append(m.umsatz(tag, f"{3 + i % 6}.{13 + i % 80}", "steuererstattung_wertpapier", isin=isin(i % BEIDE)))
        aus.append((f"auszug-{i:04d}.pdf", m.kontoauszug(zeilen, konto=KONTO, von=tag, bis=tag, nummer=str(i + 1))))
    return aus + rest

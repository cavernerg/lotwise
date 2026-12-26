"""Abgleich der Buchungen mit den Zeilen eines Bankkontos. Er bucht nie, ändert nichts und stellt keine Frage: nur eine Übersicht.

Eine Kontozeile wird für jede wirksame Buchung mit Geldfluss erwartet, wenn
(a) ihr Beleg ein Buchungskonto nennt (bei Buchungen ohne Beleg: das Depot genau ein Verrechnungskonto in dieser Währung hat),
(b) dieses Bankkonto erfasst ist und
(c) die Valuta mit RAND_TAGE Abstand in einem lückenlosen Zeitraum der Auszüge liegt (Buchungstag und Valuta liegen einige Tage
auseinander: am Rand kann die Zeile in einem Auszug stehen, der nicht da ist).
Sonst wird nichts erwartet und nichts gemeldet. Unter einer Nummer mit mehreren Währungen zählt das Währungskonto des Belegbetrags, gibt es
keines, das Eurokonto.

Beträge vergleicht der Abgleich in der Währung des Bankkontos und nur, wenn der Beleg (oder die Buchung) ihn darin nennt. Hat die Bank
umgerechnet, ist ein Unterschied bis zur Rundung des gedruckten Devisenkurses keine Abweichung."""
import datetime as dt
import json
from collections import defaultdict
from decimal import Decimal as D

from lotwise import db
from lotwise.einlesen import depots, saldenkette

RAND_TAGE = 7
ZUGANG = ("kauf", "bezug")
GELDFLUSS = (*ZUGANG, "verkauf", "rueckgabe", "rueckzahlung", "knockout", "dividende", "ausschuettung", "kupon", "kapitalrueckzahlung",
             "bezugsrecht", "vorabpauschale", "thesaurierung", "gebuehr", "steuer")


def _cent(x):
    return None if x in (None, "") else int((D(str(x)) * 100).to_integral_value())


def _kursrundung(vorgang, cent) -> D:
    """Größter Unterschied in Cent, der nur aus dem gerundet gedruckten Devisenkurs und dem Runden des Ergebnisses kommt."""
    kurs = vorgang.get("devisenkurs")
    if not kurs or not D(str(kurs)):
        return D(1)
    k = D(str(kurs))
    halbe = D(5).scaleb(k.as_tuple().exponent - 1)          # halbe Einheit der letzten gedruckten Stelle
    return D(1) + abs(D(cent)) * halbe / k


def _betraege(v) -> dict:
    """{Währung: (Cent ohne Vorzeichen, erlaubte Rundung)} eines Belegvorgangs."""
    aus = {}
    for w, x in ((v.get("endbetrag_waehrung"), v.get("endbetrag")), (v.get("netto_waehrung"), v.get("konto_betrag") or v.get("netto"))):
        if w and x not in (None, ""):
            aus[w] = (abs(_cent(x)), D(0))
    eur = v.get("endbetrag_eur") or v.get("netto_eur")
    if eur and "EUR" not in aus:
        aus["EUR"] = (abs(_cent(eur)), _kursrundung(v, _cent(eur)))
    return aus


def _belege(con) -> dict:
    """{Buchung: [Vorgang]} der Belege (ohne Kontozeilen), je Dokument der Vorgang dieser Buchung."""
    netto = dict(con.execute("SELECT id, netto_ct FROM buchung"))
    aus = defaultdict(list)
    for bid, daten in con.execute("""SELECT z.buchung_id, json_extract(x.daten, '$.vorgaenge') FROM beleg_bezug z
            JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = z.dokument_id)
            WHERE z.rolle IN ('haupt','teil') AND z.position IS NULL"""):
        vs = json.loads(daten or "[]")
        if len(vs) > 1:                       # mehrere Vorgänge in einem Beleg: der mit dem Betrag der Buchung
            vs = [v for v in vs if netto[bid] is not None and _betraege(v).get("EUR", (None,))[0] == abs(netto[bid])][:1]
        aus[bid].append(vs[0] if vs else {})
    return aus


class _Lage:
    def __init__(self, con):
        self.konten = {(n, w): (i, u) for i, n, w, u in con.execute("SELECT id, nummer, waehrung, umfang FROM bankkonto")}
        self.je_depot = defaultdict(list)
        zu = db.einstellung(con, "verrechnungskonten", {}) or {}
        for (n, w), (i, _) in self.konten.items():
            if zu.get(n):
                self.je_depot[zu[n], w].append(i)
        self.belege = _belege(con)


def _ziel(lage, b):
    """(Bankkonto-Id, Währung, früheste und späteste Valuta, {Währung: (Cent, Rundung)}) der erwarteten Zeile oder None."""
    vs = lage.belege.get(b["id"])
    if not vs:                                # ohne Beleg: das einzige Verrechnungskonto des Depots in dieser Währung
        w = b["waehrung_fw"] or "EUR"
        ids = lage.je_depot.get((b["depot_id"], w), [])
        betrag = b["betrag_fw_netto"] if b["waehrung_fw"] else b["netto_ct"]
        return (ids[0], w, b["datum"], b["datum"], {} if betrag is None else {w: (abs(betrag), D(0))}) if len(ids) == 1 else None
    nummern, tage = {depots.nummer(v.get("buchungskonto")) for v in vs}, [v.get("valuta") or v.get("zahltag") for v in vs]
    if len(nummern) != 1 or None in nummern or not all(tage):
        return None
    [nummer], je = nummern, [_betraege(v) for v in vs]
    summe = {w: (sum(x[w][0] for x in je), sum(x[w][1] for x in je)) for w in je[0] if all(w in x for x in je)}
    # der Beleg nennt seinen Betrag zuerst in der Währung, in der die Bank abrechnet
    w = next((w for w in summe if (nummer, w) in lage.konten), None)
    return (lage.konten[nummer, w][0], w, min(tage), max(tage), summe) if w else None


def _im_bereich(bereiche, von, bis):
    rand = dt.timedelta(RAND_TAGE)
    a, b = (dt.date.fromisoformat(von) - rand).isoformat(), (dt.date.fromisoformat(bis) + rand).isoformat()
    return any(x <= a and b <= y for x, y in bereiche)


def _gruppen(con, konto):
    """Zusammenhängende Gruppen ([Buchungen], [Zeilen]) dieses Bankkontos: Teilausführungen und Sammelzeilen gehören zusammen."""
    paare = [tuple(r) for r in con.execute("""SELECT DISTINCT v.buchung_id, v.bewegung_id FROM kontobewegung_buchung v
             JOIN buchung u ON u.id = v.buchung_id AND u.aktiv = 1
             JOIN kontobewegung b ON b.id = v.bewegung_id WHERE b.konto = ? ORDER BY 1, 2""", (konto,))]
    gruppe = {}
    for u, z in paare:
        a, b = gruppe.get(("u", u)), gruppe.get(("z", z))
        g = a or b or (set(), set())
        if a and b and a is not b:
            a[0].update(b[0])
            a[1].update(b[1])
            for k in [("u", x) for x in b[0]] + [("z", x) for x in b[1]]:
                gruppe[k] = a
        g[0].add(u)
        g[1].add(z)
        gruppe[("u", u)] = gruppe[("z", z)] = g
    return [(sorted(g[0]), sorted(g[1])) for g in {id(g): g for g in gruppe.values()}.values()]


def _abweichungen(con, konto, waehrung, lage, buchungen, bereiche):
    aus = []
    zeilen = dict(con.execute("SELECT id, betrag_kw FROM kontobewegung WHERE konto = ?", (konto,)))
    for us, zs in _gruppen(con, konto):
        bs = [buchungen[u] for u in us if u in buchungen]
        if len(bs) != len(us) or len({b["art"] for b in bs}) != 1:
            continue                          # verschiedene Arten in einer Zeile (z. B. Ertrag und Steuer): nicht vergleichbar
        ziele = [_ziel(lage, b) for b in bs]
        if not all(z and z[0] == konto and waehrung in z[4] and _im_bereich(bereiche, z[2], z[3]) for z in ziele):
            continue
        ist = sum(zeilen[z] for z in zs)
        soll = sum(z[4][waehrung][0] for z in ziele) * (-1 if ist < 0 else 1)
        erlaubt = sum(z[4][waehrung][1] for z in ziele)
        if erlaubt:
            erlaubt += len(zs) - 1            # jede Teilzeile rundet für sich
        if abs(ist - soll) > erlaubt:
            aus.append({"buchungen": us, "bewegungen": zs, "betrag_buchung_kw": soll, "betrag_zeilen_kw": ist, "differenz_kw": ist - soll})
    return aus


def abgleich(con, konto) -> dict:
    """{"mit_zeile": Anzahl, "ohne_zeile": [Buchung], "zeilen_ohne_buchung": [Bewegung], "abweichungen": [...], "valuta": {Buchung: Tag}} für ein
    Bankkonto (Id). Nur lesend. Beträge in Hundertsteln der Kontowährung, Vorzeichen wie auf dem Konto."""
    waehrung = con.execute("SELECT waehrung FROM bankkonto WHERE id = ?", (konto,)).fetchone()[0]
    lage, bereiche = _Lage(con), saldenkette.kette(con, konto)["bereiche"]
    buchungen = {b["id"]: b for b in con.execute(f"""SELECT id, depot_id, art, datum, netto_ct, waehrung_fw, betrag_fw_netto FROM buchung
        WHERE aktiv = 1 AND coalesce(netto_ct, 0) <> 0 AND art IN ({','.join('?' * len(GELDFLUSS))}) ORDER BY datum DESC, id DESC""", GELDFLUSS)}
    mit = {r[0] for r in con.execute("SELECT buchung_id FROM beleg_bezug WHERE position > 0")}      # auf irgendeinem Bankkonto
    ohne, valuta = [], {}
    for bid, b in buchungen.items():
        if bid not in mit and (z := _ziel(lage, b)) and z[0] == konto and _im_bereich(bereiche, z[2], z[3]):
            ohne.append(bid)
            valuta[bid] = z[3]
    return {"mit_zeile": con.execute("""SELECT count(DISTINCT v.buchung_id) FROM kontobewegung_buchung v JOIN kontobewegung b ON b.id = v.bewegung_id
                                        JOIN buchung u ON u.id = v.buchung_id AND u.aktiv = 1 WHERE b.konto = ?""", (konto,)).fetchone()[0],
            "ohne_zeile": ohne, "valuta": valuta,
            "zeilen_ohne_buchung": [r[0] for r in con.execute(
                """SELECT b.id FROM kontobewegung b WHERE b.konto = ? AND b.wertpapier = 1 AND NOT EXISTS
                   (SELECT 1 FROM kontobewegung_buchung v WHERE v.bewegung_id = b.id) ORDER BY b.buchungstag DESC, b.id DESC""", (konto,))],
            "abweichungen": _abweichungen(con, konto, waehrung, lage, buchungen, bereiche)}

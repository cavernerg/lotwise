"""Ein- und Auszahlungen, Guthaben und Abdeckung je Depot aus seinen Bankkonten: Schlüssel `kontofluss` in GET /api/depot
(api_formate.md 3). Liest nur. Beträge in EUR, Ausgabe ohne Kontonummern, Texte und Gegenparteien (nur Endung und Währung).

`vollstaendig` sind die Zeiträume, in denen von jedem Bankkonto des Depots alle Zeilen mit Eurobetrag bekannt sind; nur dort
gelten `stufen` und `guthaben`. Was sonst fehlt, steht mit Bankkonto, Zeitraum und Grund in `luecken`. Offene Enden sind None.

Vor dem ersten und nach dem letzten Auszug ist nichts bekannt, mit zwei Ausnahmen, weil die Bank ohne Umsatz keinen Auszug
schreibt: ein Bankkonto, dessen erster Auszug die Nummer 1 trägt und bei 0,00 beginnt, war vorher leer (außer das Depot hatte
da schon Käufe und kein anderes Bankkonto); eines, das bei 0,00 endet, bleibt leer, solange ein anderes noch Auszüge hat. Beides gilt
nicht, wenn etwas aus dieser Zeit das Bankkonto nennt (eine Umbuchung ohne Gegenseite oder die Abrechnung einer Buchung ohne
Kontozeile): die Auszugsnummern beginnen jedes Jahr bei 1, dann fehlen Auszüge.

Zahlungen zu einer Buchung zählen im Guthaben ab dem Tag der Buchung, nicht erst ab dem Buchungstag der Bank: sonst fehlte am
Jahresende der Erlös eines Verkaufs, den die Bank erst im Januar bucht, in Depotwert und Guthaben.

Beide Seiten einer Umbuchung zählen am früheren der beiden Tage; innerhalb eines Depots ist sie keine Zahlung, zwischen zwei Depots für jedes
eine mit demselben Betrag. Ist die Gegenseite nicht sicher zu finden (umbuchungen.py), sind die Tage, an denen sie stehen kann,
nicht belegt (Grund `umbuchung`).

Steht die Zahlung zu einer Buchung auf dem Bankkonto eines anderen Depots (oder auf einem ohne Depot), ist sie eine Zahlung zwischen beiden.

Eine Buchung, deren Zahlung auf gar keinem Bankkonto steht, erschiene als Gewinn oder Verlust: ihr Tag und die RAND_TAGE danach, in
denen die Bank sie bucht, sind nicht belegt (Grund `buchung`). Ebenso der Tag eines Kaufs oder Verkaufs auf dem Bankkonto, zu dem es
noch keine Buchung gibt (Grund `zeile`).

Einzahlungen und Auszahlungen von Hand (kontobuchungen.py), die kein Auszug bestätigt, decken eine Zeit ohne Auszug ab, wenn sie dort die Käufe
tragen: Das errechnete Guthaben wird an keinem Tag negativ und trifft am Beginn des nächsten Auszugs dessen Alten Saldo auf den Cent. Sonst fehlt
sicher etwas, und die Zeit bleibt eine Lücke. `von_hand` nennt ihre Tage; ohne solche Buchungen fehlt der Schlüssel."""
import bisect
import datetime as dt
import itertools
import json
import logging
from collections import Counter, defaultdict

from lotwise import db
from lotwise.einlesen import bewegungen, depots, einordnung, kontoabgleich, saldenkette, umbuchungen

ZAHLUNG = ("einzahlung", "auszahlung", "umbuchung_depot")
log = logging.getLogger(__name__)
ANFANG, ENDE = "0000-00-00", "9999-12-31"            # offene Enden, nur beim Rechnen


def _tag(t, n):
    return t if t in (ANFANG, ENDE) else (dt.date.fromisoformat(t) + dt.timedelta(n)).isoformat()


def _ohne(bereiche, von, bis):
    """Bereiche ohne die Tage von..bis (alles einschließlich)."""
    aus = []
    for a, b in bereiche:
        if bis < a or von > b:
            aus.append((a, b))
            continue
        if a < von:
            aus.append((a, _tag(von, -1)))
        if b > bis:
            aus.append((_tag(bis, 1), b))
    return aus


def _schnitt(x, y):
    return sorted((max(a, c), min(b, d)) for a, b in x for c, d in y if max(a, c) <= min(b, d))


class _Kurs:
    """EUR je Einheit einer Währung am Tag: der letzte gültige Kurs bis dahin."""
    def __init__(self, con, waehrung):
        self.fest = waehrung == "EUR"
        z = [] if self.fest else con.execute("SELECT datum, kurs FROM devisenkurs WHERE status = 'ok' AND waehrung = ? ORDER BY datum",
                                              (waehrung,)).fetchall()
        self.tage, self.kurse = [r[0] for r in z], [r[1] for r in z]

    def __call__(self, tag):
        if self.fest:
            return 1.0
        i = bisect.bisect_right(self.tage, tag)
        return self.kurse[i - 1] if i else None


class _Konto:
    """Ein Bankkonto: lückenlose Bereiche, Lücken und Saldo in Kontowährung am Ende eines Tages."""
    def __init__(self, con, zeile, fehlend):
        self.id, self.waehrung = zeile["id"], zeile["waehrung"]
        self.name = {"konto": depots.kontoname(con, zeile["nummer"]), "waehrung": self.waehrung}
        self.kurs, self.bereiche, self.luecken, self.salden = _Kurs(con, self.waehrung), [], [], []
        self.neu = self.leer = False
        if zeile["umfang"] == "aus":
            return self.luecke("ausgeblendet")
        folge, k = saldenkette.verketten(saldenkette._auszuege(con, self.id))
        if not folge:
            return self.luecke("auszug")
        self.bereiche = [tuple(b) for b in k["bereiche"]]
        unsicher = [(lu["von"], lu["bis"]) for lu in k["luecken"] if lu["art"] == "unsicher"]
        erster, letzter = self.bereiche[0][0], self.bereiche[-1][1]
        davor, danach = any(a < erster for a, _ in unsicher), any(b > letzter for _, b in unsicher)
        self.neu = not davor and folge[0]["saldo_alt_kw"] == 0 and saldenkette._nr(folge[0]) == 1
        self.leer = not danach and folge[-1]["saldo_neu_kw"] == 0
        self.davor, self.danach = "unsicher" if davor else "auszug", "unsicher" if danach else "auszug"
        for (_, a), (b, _) in zip(self.bereiche, self.bereiche[1:]):
            von, bis = (_tag(a, 1), _tag(b, -1)) if _tag(a, 1) < b else (a, b)
            self.luecke("unsicher" if any(x <= bis and y >= von for x, y in unsicher) else "auszug", von, bis)
        self._salden(folge)
        if self.waehrung != "EUR":
            self._ohne_eurobetrag(con)
        for f in fehlend:                                         # Auszug da, seine Zeilen aber nicht
            von, bis = f["von"] or ANFANG, f["bis"] or ENDE
            self.bereiche = _ohne(self.bereiche, von, bis)
            self.luecke("nicht_erfasst", von, bis)

    def luecke(self, grund, von=ANFANG, bis=ENDE):
        self.luecken.append((von, bis, grund))

    def _salden(self, folge):
        """[(Bereich, Saldo davor, [Tage], [Salden])], je Auszug der Kette fortgeschrieben."""
        i, tage = -1, {}
        for a in folge:
            if i + 1 < len(self.bereiche) and a["von"] == self.bereiche[i + 1][0] and (i < 0 or a["saldo_alt_kw"] != stand or a["von"] > self.bereiche[i][1]):
                i, tage = i + 1, {}
                self.salden.append((self.bereiche[i], a["saldo_alt_kw"], tage))
            for _, saldo, tag in a["zeilen"] or ():
                tage[tag] = saldo
            stand = a["saldo_neu_kw"]
        self.salden = [(b, vor, sorted(t), [t[x] for x in sorted(t)]) for b, vor, t in self.salden]

    def bereich(self, bereich_ab):
        """(Saldo davor, [Tage], [Salden]) des Bereichs, in dem bereich_ab liegt."""
        passend = [s for s in self.salden if s[0][0] <= bereich_ab]
        return (passend[-1] if passend else self.salden[0])[1:]      # neues Bankkonto: davor 0

    def saldo(self, tag, bereich_ab):
        """Saldo am Ende des Tages, gesehen aus dem Bereich, in dem bereich_ab liegt (am Tag vor seinem Beginn: der Saldo davor)."""
        vor, tage, salden = self.bereich(bereich_ab)
        i = bisect.bisect_right(tage, tag)
        return salden[i - 1] if i else vor

    def _ohne_eurobetrag(self, con):
        """Zeilen (oder ein Anfangssaldo) ohne Devisenkurs: ihre Tage sind Lücken."""
        lauf = None
        for tag, fehlt in con.execute("""SELECT buchungstag, max(betrag_ct IS NULL) FROM kontobewegung WHERE konto = ?
                                         GROUP BY buchungstag ORDER BY buchungstag""", (self.id,)):
            if fehlt:
                lauf = (lauf[0] if lauf else tag, tag)
            elif lauf:
                self._devisenkurs(*lauf)
                lauf = None
        if lauf:
            self._devisenkurs(*lauf)
        (von, _), vor, _, _ = self.salden[0]
        if vor and self.kurs(_tag(von, -1)) is None:
            self._devisenkurs(von, max(von, self.kurs.tage[0]) if self.kurs.tage else ENDE)

    def _devisenkurs(self, von, bis):
        self.bereiche = _ohne(self.bereiche, von, bis)
        self.luecke("devisenkurs", von, bis)

    def abdecken(self, von, bis, stand, tage, staende):
        """Lücke von..bis schließen: Saldo davor und an ihren Tagen; angrenzende Bereiche werden einer."""
        self.luecken.remove((von, bis, "auszug"))
        a, b, vor, t, s = von, bis, stand, list(tage), list(staende)
        for x in [x for x in self.salden if x[0][1] == _tag(von, -1) and von != ANFANG]:
            a, vor, t, s = x[0][0], x[1], x[2] + t, x[3] + s
            self.salden.remove(x)
        for x in [x for x in self.salden if x[0][0] == _tag(bis, 1) and bis != ENDE]:
            b, t, s = x[0][1], t + x[2], s + x[3]
            self.salden.remove(x)
        self.salden = sorted([*self.salden, ((a, b), vor, t, s)], key=lambda x: x[0])
        for x in [x for x in self.bereiche if x[1] == _tag(von, -1) and von != ANFANG or x[0] == _tag(bis, 1) and bis != ENDE]:
            von, bis = min(von, x[0]), max(bis, x[1])
            self.bereiche.remove(x)
        self.bereiche = sorted([*self.bereiche, (von, bis)])

    def raender(self, beginn, ende, kaeufe_davor, genannt):
        """Offene Enden: bekannt (leer) oder Lücke; beginn und ende gelten für alle Bankkonten des Depots zusammen. genannt: Tage, an denen
        etwas anderes dieses Bankkonto nennt, ohne dass hier eine Zeile dazu steht."""
        if not self.salden:
            return
        (erster, _), letzter = self.salden[0][0], self.salden[-1][0][1]
        if self.neu and not (erster == beginn and kaeufe_davor) and not any(t < erster for t in genannt):
            self.bereiche = [(ANFANG, b) if a == erster else (a, b) for a, b in self.bereiche]
        elif erster > ANFANG:
            self.luecke(self.davor, ANFANG, _tag(erster, -1))
        if self.leer and letzter < ende and not any(t > letzter for t in genannt):
            self.bereiche = [(a, ende) if b == letzter else (a, b) for a, b in self.bereiche]
            letzter = ende
        self.luecke(self.danach, _tag(letzter, 1), ENDE)


class _Zahlungen:
    """Kontozeilen und die Buchungen, die sie belegen, einmal für alle Depots gelesen."""
    def __init__(self, con, konten):
        self.depot = {k.id: d for d, ks in konten.items() for k in ks}
        self.verbunden = defaultdict(list)                        # {Kontozeile: [wirksame Buchung]}
        for z in con.execute("""SELECT DISTINCT v.bewegung_id, b.konto, b.buchungstag, b.betrag_ct, b.art, u.id, u.datum, u.depot_id
                                FROM kontobewegung_buchung v JOIN buchung u ON u.id = v.buchung_id AND u.aktiv = 1
                                JOIN kontobewegung b ON b.id = v.bewegung_id"""):
            self.verbunden[z["bewegung_id"]].append(z)
        self.fremd, self.unklar = [], []                          # Zeilen, die Buchungen eines anderen Depots bezahlen; die mehrerer Depots
        bezahlt = set()
        for zs in self.verbunden.values():
            hier, ziele = self.depot.get(zs[0]["konto"]), {z["depot_id"] for z in zs}
            if len(ziele) > 1:
                self.unklar.append(zs)                            # welcher Teil wohin gehört, sagt die Zeile nicht
                continue
            if ziele != {hier}:
                if zs[0]["betrag_ct"] is None:
                    continue
                self.fremd.append((hier, *ziele, min(z["datum"] for z in zs), zs[0]["betrag_ct"], zs[0]["art"]))
            bezahlt |= {z["id"] for z in zs}
        self.unbezahlt = self._unbezahlt(con, bezahlt)

    def _unbezahlt(self, con, bezahlt):
        """{Depot: {Buchung: Tag}} der wirksamen Buchungen mit Geldfluss, zu denen auf keinem Bankkonto eine Zeile steht."""
        aus, storno = {d: {} for d in self.depot.values()}, {}
        for bid, depot, tag, von in con.execute(f"""SELECT id, depot_id, datum, storno_von FROM buchung WHERE aktiv = 1 AND coalesce(netto_ct, 0) <> 0
                                                    AND art IN {kontoabgleich.GELDFLUSS} ORDER BY datum"""):
            if depot in aus and bid not in bezahlt:
                aus[depot][bid] = tag
                if von is not None:
                    storno[bid] = depot, von
        for bid, (depot, von) in storno.items():
            if von in aus[depot]:                                 # beide ohne Zeile: es floss nie Geld
                del aus[depot][bid], aus[depot][von]
        return aus

    def zwischen_depots(self, depot, stufen):
        """Bezahlt das Bankkonto eines anderen Depots (oder eines ohne Depot) eine Buchung, ist das für ihr Depot eine Einzahlung und für das des
        Bankkontos eine Auszahlung, bei Erlösen und Erträgen umgekehrt, beides am Tag der Buchung."""
        for hier, ziel, tag, ct, art in self.fremd:
            if ziel == depot:
                stufen[tag] -= ct
            elif hier == depot and art not in ZAHLUNG:            # von Hand als Zahlung eingeordnet: zählt schon
                stufen[tag] += ct

    def unterwegs(self, depot):
        """{Tag: Cent}: Zahlungen zu Buchungen an anderem Tag, ab dem Tag der Buchung statt ab dem Buchungstag der Bank."""
        aus = defaultdict(int)
        for zs in self.verbunden.values():
            bank, ct, tag = zs[0]["buchungstag"], zs[0]["betrag_ct"], min(z["datum"] for z in zs)
            if self.depot.get(zs[0]["konto"]) == depot and ct is not None and tag != bank:
                aus[tag] += ct
                aus[bank] -= ct
        return aus

    def luecken(self, con, depot, konten, gedeckt=()):
        """[(Bankkonto oder None, von, bis, Grund, Zahl der Buchungen)]: Buchungen ohne Kontozeile und Käufe oder Verkäufe auf dem Bankkonto ohne Buchung.
        gedeckt: Zeiten, in denen Buchungen von Hand sie tragen."""
        if not konten:
            return []
        ids, name = [k.id for k in konten], {k.id: k.name for k in konten}
        aus = [(None, tag, _tag(tag, kontoabgleich.RAND_TAGE), "buchung", n) for tag, n in Counter(self.unbezahlt[depot].values()).items()
               if not any(a <= tag <= b for a, b in gedeckt)]
        ohne = {(tag, k) for i, k, tag in con.execute(f"""SELECT id, konto, buchungstag FROM kontobewegung WHERE konto IN ({','.join('?' * len(ids))})
                                                          AND bankkategorie IN ('kauf','verkauf','faellig')""", ids) if i not in self.verbunden}
        ohne |= {(min(z["datum"] for z in zs), zs[0]["konto"]) for zs in self.unklar if zs[0]["konto"] in name}
        return aus + [(name[k], tag, tag, "zeile", None) for tag, k in sorted(ohne)]


def _von_hand(con) -> dict:
    """{Bankkonto: [(Tag, Hundertstel der Kontowährung, Cent)]} der Buchungen von Hand, die kein Auszug bestätigt."""
    aus = defaultdict(list)
    for k, tag, kw, ct in con.execute("""SELECT konto, buchungstag, betrag_kw, betrag_ct FROM kontobewegung WHERE schluessel LIKE 'hand:%'
                                         ORDER BY buchungstag, id"""):
        aus[k].append((tag, kw, ct))
    return aus


def _stand(vor, fluesse):
    """([Tage], [Stände am Ende des Tages]) aus [(Tag, Betrag)]."""
    je = defaultdict(int)
    for tag, w in fluesse:
        je[tag] += w
    tage = sorted(je)
    return tage, list(itertools.accumulate((je[t] for t in tage), initial=vor))[1:]


def _abdecken(con, ks, hand, unbezahlt) -> list:
    """Lücken ohne Auszug schließen, in denen die Buchungen von Hand die Käufe tragen; gibt die Zeiten, in denen Buchungen ohne Kontozeile damit bezahlt
    sind. unbezahlt: {Buchung: Tag}. Mehrere Bankkonten mit Buchungen von Hand zählen nur zusammen, wenn keines einen Auszug hat und alle Euro führen:
    Welches einen Kauf bezahlt hat, weiß sonst niemand."""
    mit = [k for k in ks if hand.get(k.id)]
    if not mit:
        return []
    fluss = [(unbezahlt[b], -ct if art in kontoabgleich.ZUGANG else ct) for b, art, ct in con.execute(
        "SELECT id, art, netto_ct FROM buchung WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(list(unbezahlt)),))]
    if len(mit) > 1:
        ganz = all((ANFANG, ENDE, "auszug") in k.luecken and not k.salden and k.waehrung == "EUR" for k in mit)
        if not ganz or min(_stand(0, [(t, kw) for k in mit for t, kw, _ in hand[k.id]] + fluss)[1], default=0) < -1:
            return []
        for n, k in enumerate(mit):                                # die Käufe zählen einmal, die Summe stimmt
            k.abdecken(ANFANG, ENDE, 0, *_stand(0, [(t, kw) for t, kw, _ in hand[k.id]] + ([] if n else fluss)))
        return [(ANFANG, ENDE)]
    [k], gedeckt = mit, []
    for von, bis, grund in list(k.luecken):
        eigene = [z for z in hand[k.id] if von <= z[0] <= bis]
        kaeufe = [x for x in fluss if von <= x[0] <= bis]
        if grund != "auszug" or not eigene or any(ct is None for _, _, ct in eigene) or kaeufe and k.waehrung != "EUR":
            continue
        links = [x for x in k.salden if x[0][1] == _tag(von, -1)]
        rechts = [x for x in k.salden if x[0][0] == _tag(bis, 1)]
        if von != ANFANG and not links or bis != ENDE and not rechts:
            continue                                               # die Auszüge daneben sind selbst nicht sicher
        vor = 0 if von == ANFANG else (links[0][3] or [links[0][1]])[-1]
        tage, staende = _stand(vor, [(t, kw) for t, kw, _ in eigene] + kaeufe)
        if min(staende) < -1 or bis != ENDE and abs(staende[-1] - rechts[0][1]) > 1:
            continue
        k.abdecken(von, bis, vor, tage, staende)
        gedeckt.append((von, bis))
    return gedeckt


def _genannt(con, unbezahlt, offen) -> tuple[dict, dict]:
    """({Kontonummer: [Tage]} aus den Abrechnungen unbezahlter Buchungen, {Bankkonto-Id: [Tage]} aus offenen Umbuchungen)."""
    je_nummer, je_id = defaultdict(list), defaultdict(list)
    for bid, konto in con.execute("""SELECT z.buchung_id, json_extract(x.daten, '$.vorgaenge[0].buchungskonto') FROM beleg_bezug z
            JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = z.dokument_id)
            WHERE z.position IS NULL AND z.buchung_id IN (SELECT value FROM json_each(?))""", (json.dumps(list(unbezahlt)),)):
        if konto:
            je_nummer[depots.nummer(konto)].append(unbezahlt[bid])
    for o in offen:
        for k in o["ziele"]:
            je_id[k].append(o["zeile"]["buchungstag"])
    return je_nummer, je_id


def _teil(tage, von, bis):
    """Die Tage von..bis aus einer sortierten Liste."""
    return tage[bisect.bisect_left(tage, von):bisect.bisect_right(tage, bis)]


def _guthaben(konten, bereiche, unterwegs):
    """(Guthaben vor jedem Bereich, [[Tag, EUR]] je Tag mit Änderung in den Bereichen)."""
    vor, reihe, tage_u = [], [], sorted(unterwegs)
    summe_u = [0, *itertools.accumulate(unterwegs[t] for t in tage_u)]
    mit_zeile = sorted({t for k in konten for _, _, ts, _ in k.salden for t in ts}.union(tage_u))
    for von, bis in bereiche:
        teile = [(*k.bereich(von), k.kurs) for k in konten]        # der Bereich je Bankkonto einmal gesucht, nicht je Tag

        def summe(tag):
            aus = summe_u[bisect.bisect_right(tage_u, tag)]
            for saldo_vor, tage_k, salden, kurs in teile:
                i = bisect.bisect_right(tage_k, tag)
                s = salden[i - 1] if i else saldo_vor
                aus += s and s * (kurs(tag) or 0)
            return round(aus) / 100
        tage = set(_teil(mit_zeile, von, bis))
        tage |= {t for k in konten for t in _teil(k.kurs.tage, von, bis) if k.saldo(t, von)}      # Guthaben in Fremdwährung: jeder neue Kurs
        zuletzt = summe(_tag(von, -1)) if von > ANFANG else 0.0
        vor.append(zuletzt)
        for t in sorted(tage):
            if (s := summe(t)) != zuletzt:
                reihe.append([t, s])
                zuletzt = s
    return vor, reihe


class _Umbuchungen:
    """Paare und offene Umbuchungen aller Depots."""
    def __init__(self, con, konten):
        self.lage = einordnung.Lage(con)
        self.depot = {i: self.lage.depot.get(n) for i, (n, _) in self.lage.konten.items()}
        self.konto = {k.id: k for ks in konten.values() for k in ks}
        self.gegenseite, self.offen = umbuchungen.paare(con, self.lage)
        self.paare, self.zeilen = [], set(self.gegenseite)

    def pruefen(self):
        """Nach den Rändern der Bankkonten: Paare, zwischen deren Tagen ein Auszug fehlt, gelten als offen."""
        for z in self.gegenseite.values():
            g = self.gegenseite[z["id"]]
            if (z["buchungstag"], z["id"]) > (g["buchungstag"], g["id"]):
                continue                                          # jedes Paar einmal, die frühere Zeile zuerst
            if all(any(a <= z["buchungstag"] and g["buchungstag"] <= b for a, b in self.konto[x["konto"]].bereiche)
                   or umbuchungen.beleg(self.lage, x)
                   for x in (z, g)):
                self.paare.append((z, g))
            else:                                                 # dazwischen fehlt ein Auszug: es kann auch eine andere Zeile sein
                self.offen.append({"zeile": z, "ziele": {g["konto"]}, "belegt": True, "von": z["buchungstag"], "bis": g["buchungstag"]})

    def verschieben(self, depot, stufen, unterwegs):
        """Beide Zeilen auf den früheren Tag legen: das Geld ist nie weder hier noch dort."""
        for z, g in self.paare:
            tag, ct = z["buchungstag"], z["betrag_ct"]
            if ct is None or g["betrag_ct"] is None:
                continue                                          # ohne Devisenkurs ist der Tag schon eine Lücke
            if self.depot[g["konto"]] == depot and g["buchungstag"] != tag:
                unterwegs[tag] += g["betrag_ct"]
                unterwegs[g["buchungstag"]] -= g["betrag_ct"]
            if self.depot[z["konto"]] != self.depot[g["konto"]]:
                for x, wert in ((z, ct), (g, -ct)):
                    if self.depot[x["konto"]] == depot:
                        stufen[tag] += wert

    def luecken(self, depot):
        """[(Name des Bankkontos, von, bis, Grund)] der offenen Umbuchungen. Zwischen Depots fehlt sie dem Depot, auf dem sie stehen müsste: für das
        andere ist sie eine Zahlung und damit bekannt."""
        aus = []
        for o in self.offen:
            hier = self.depot[o["zeile"]["konto"]]
            ziel = {self.depot[k] for k in o["ziele"]} if o["belegt"] else {hier}
            if depot in (ziel or {hier}):
                aus.append((self.konto[o["zeile"]["konto"]].name, o["von"], o["bis"], "umbuchung"))
        return sorted(aus, key=lambda x: x[1:])


def _lieferungen(tranchen):
    """{Depot: {Tag: Cent}}: Ein- und Auslieferungen mit dem Wert, zu dem sie gebucht sind (ohne Betrag: Kauf zählt nirgends);
    ein Übertrag zwischen eigenen Depots geht mit demselben Wert hinaus und herein (uebertrag_wert) und hebt sich über beide auf."""
    aus = defaultdict(lambda: defaultdict(int))
    for t in tranchen:
        if t["herkunft"] == "einlieferung" and t["einstand"] is not None:
            aus[t["depot"]][t["datum"]] += round((t["uebertrag_wert"] if t.get("uebertrag") else t["einstand"]) * 100)
        for a in t["abgaenge"]:
            if a["art"] == "auslieferung" and a["netto"] is not None:
                aus[t["depot"]][a["datum"]] -= round((a["uebertrag_wert"] if a.get("uebertrag") else a["netto"]) * 100)
    return aus


def _offen(t):
    return None if t in (ANFANG, ENDE) else t


def versuchen(con, tranchen) -> dict:
    """`kontofluss` für die Depotantwort: ein Fehler hier lässt das Depot nie ausfallen; ohne Angaben schätzt die Übersicht."""
    try:
        return kontofluss(con, tranchen)
    except Exception as e:
        log.error("kontofluss klasse=%s", type(e).__name__)
        return {}


def kontofluss(con, tranchen) -> dict:
    """{Depot: {"stufen", "guthaben", "guthaben_vor", "vollstaendig", "luecken", "vorschlaege"}} für jedes Depot mit Bankkonto
    oder Käufen; tranchen wie von kern.ableitung.ableiten."""
    zu = {n: d for n, d in (db.einstellung(con, "verrechnungskonten", {}) or {}).items() if d}
    fehlend = defaultdict(list)
    for f in bewegungen.nicht_erfasst(con):
        fehlend[f["nummer"], f["waehrung"]].append(f)
    konten, bekannt = defaultdict(list), set()
    hand = _von_hand(con)
    for z in con.execute("SELECT id, nummer, waehrung, umfang FROM bankkonto ORDER BY nummer, waehrung").fetchall():
        if z["nummer"] in zu:
            bekannt.add(z["nummer"])
            if depots.ohne_nummer(z["nummer"]) and not hand.get(z["id"]):
                continue                                          # nur mit Namen angelegt und ohne gültige Buchung: Da fehlt nichts
            konten[zu[z["nummer"]]].append(_Konto(con, z, fehlend[z["nummer"], z["waehrung"]] + fehlend[z["nummer"], None]))
    lieferungen, erster_kauf = _lieferungen(tranchen), {}
    for t in tranchen:
        erster_kauf[t["depot"]] = min(t["datum"], erster_kauf.get(t["depot"], t["datum"]))
    um, zahlungen, aus = _Umbuchungen(con, konten), _Zahlungen(con, konten), {}
    je_nummer, je_id = _genannt(con, {b: t for u in zahlungen.unbezahlt.values() for b, t in u.items()}, um.offen)
    for depot, ks in konten.items():
        if da := [k.salden for k in ks if k.salden]:
            beginn, ende = min(s[0][0][0] for s in da), max(s[-1][0][1] for s in da)
            for k in ks:
                k.raender(beginn, ende, erster_kauf.get(depot, ENDE) < beginn, je_nummer[um.lage.konten[k.id][0]] + je_id[k.id])
    belegt_von = {k.id: list(k.bereiche) for ks in konten.values() for k in ks}      # laut Auszügen, vor den Buchungen von Hand
    gedeckt = {depot: _abdecken(con, ks, hand, zahlungen.unbezahlt.get(depot, {})) for depot, ks in konten.items()} if hand else {}
    um.pruefen()
    for depot in sorted({*zu.values(), *erster_kauf}):
        ks = konten[depot]
        luecken = [{"konto": depots.maskiert(n), "waehrung": None, "von": None, "bis": None, "grund": "auszug"}
                   for n, d in sorted(zu.items()) if d == depot and n not in bekannt]
        bereiche = [] if luecken or not ks else [(ANFANG, ENDE)]
        if not ks and not luecken:
            luecken = [{"konto": None, "waehrung": None, "von": None, "bis": None, "grund": "kein_konto"}]
        for k in ks:
            bereiche = _schnitt(bereiche, k.bereiche)
            luecken += [{**k.name, "von": _offen(a), "bis": _offen(b), "grund": g} for a, b, g in sorted(k.luecken)]
        belegt = bereiche
        for name, von, bis, grund, n in [(*x, None) for x in um.luecken(depot)] + zahlungen.luecken(con, depot, ks, gedeckt.get(depot, ())):
            if any(a <= bis and von <= b for a, b in belegt):     # sonst steht dort schon eine Lücke
                bereiche = _ohne(bereiche, von, bis)
                luecken.append({**(name or {"konto": None, "waehrung": None}), "von": von, "bis": bis, "grund": grund, **({"anzahl": n} if n else {})})
        je, vorschlaege, ids = lieferungen[depot], [], [k.id for k in ks]
        unterwegs = zahlungen.unterwegs(depot)
        um.verschieben(depot, je, unterwegs)
        eigene = [(k, *z) for k in ks for z in hand.get(k.id, ())]
        for k, tag, _, ct in eigene:                              # neben einem Auszug, der sie nicht nennt: Das Geld ist trotzdem da
            if ct is not None and any(a <= tag <= b for a, b in belegt_von[k.id]):
                unterwegs[tag] += ct
        zahlungen.zwischen_depots(depot, je)
        platz = ",".join("?" * len(ids))
        for tag, ct in con.execute(f"""SELECT buchungstag, sum(betrag_ct) FROM kontobewegung WHERE konto IN ({platz})
                AND art IN {ZAHLUNG} AND betrag_ct IS NOT NULL AND id NOT IN (SELECT value FROM json_each(?)) GROUP BY buchungstag""",
                                   (*ids, json.dumps(list(um.zeilen)))):
            je[tag] += ct
        vorschlaege = [list(r) for r in con.execute(f"""SELECT buchungstag, count(*) FROM kontobewegung WHERE konto IN ({platz})
                AND art_quelle = 'vorschlag' GROUP BY buchungstag ORDER BY buchungstag""", ids)]
        stufen, s = [], 0
        for tag in sorted(je):
            s += je[tag]
            stufen.append([tag, s / 100])
        vor, guthaben = _guthaben(ks, bereiche, unterwegs) if bereiche else ([], [])
        aus[depot] = {"stufen": stufen, "guthaben": guthaben, "guthaben_vor": vor,
                      "vollstaendig": [[_offen(a), _offen(b)] for a, b in bereiche], "luecken": luecken, "vorschlaege": vorschlaege,
                      **({"von_hand": sorted({tag for _, tag, *_ in eigene})} if eigene else {})}
    return aus

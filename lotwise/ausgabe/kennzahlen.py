"""Kennzahlen der Oberfläche im Server: Nachbau von oberflaeche/js/engine.js und rechnen.js, soweit ihn die Meldungen brauchen,
denn sie müssen dieselbe Zahl nennen wie die Übersicht: immer nach Steuern und mit Erträgen. Der Browser ist die Vorgabe;
tests/test_kennzahlen_gleich.py schickt dieselben Bestände durch beide. Namen und Reihenfolge der Rechenschritte folgen deshalb
den Modulen dort: Wer dort etwas ändert, ändert es hier mit.

Rechner(D): D ist der Inhalt von GET /api/depot (depot_json.daten). Tranchen mit offenem Einstand oder Erlös
zählen im Depotwert, bei den Erträgen und in der Wertentwicklung mit (offene), in Gewinn, Rendite und Einsatz nicht.

index_verlauf hat im Browser kein Gegenstück: Wertentwicklung ohne Käufe und Verkäufe (zeitgewichtet), Tag für Tag aus dem,
was am Vorabend da war. Ein Kauf zählt erst ab dem nächsten Tag, ein Verkauf mit seinem Erlös vor Gebühren und Steuern (so
zählt auch, was ein Papier wertlos macht), eine Auslieferung zum Tageskurs, ein Ertrag nach Steuern an seinem Ex-Tag, denn da
fällt der Kurs um ihn. Ohne Ex-Tag zählt er am Zahltag, aber nur, solange das Papier da ist: Auf ein fast leeres Depot bezogen wäre
die Dividende eines verkauften Papiers ein Sprung. Papiere ohne Kurs an einem der beiden Tage fehlen für diesen Tag."""
import bisect
import datetime as dt
import math

EPS = 1e-7
KOSTENARTEN = ("vorabpauschale", "thesaurierung", "steuer", "gebuehr")   # keine Auszahlung des Papiers
KEIN_ERTRAG = (*KOSTENARTEN, "sachdividende", "kapitalrueckzahlung")        # eigene Posten: Sachwert ohne Geldzufluss, eigenes Geld zurück


def ord_(s) -> int:
    """Tagesnummer wie Date.UTC: der 29. Februar eines gewöhnlichen Jahres ist der 1. März (Zeitraum „letzte 12 Monate“)."""
    return dt.date(int(s[:4]), int(s[5:7]), 1).toordinal() + int(s[8:10]) - 1


def gezaehlt(t) -> bool:
    return t["einstand"] is not None and not t["einstand_offen"] and not t["erloes_offen"]


def _barwert(fl, t0, b):
    try:
        return sum(v * b ** (-(t - t0) / 365) for t, v in fl)
    except OverflowError:                       # im Browser ist das Infinity, die Summe womöglich NaN
        s = 0.0
        for t, v in fl:
            try:
                s += v * b ** (-(t - t0) / 365)
            except OverflowError:
                s += v * math.inf
        return s


def xirr(fl):
    if not fl:
        return None
    t0 = min(t for t, _ in fl)
    a, b = -0.999999, 1e4
    ga = _barwert(fl, t0, 1 + a)
    if not ga * _barwert(fl, t0, 1 + b) <= 0:   # auch NaN
        return None
    m = a
    for _ in range(200):
        m = (a + b) / 2
        if m in (a, b):                         # feiner geht es nicht: jeder weitere Schritt des Browsers bleibt hier stehen
            break
        gm = _barwert(fl, t0, 1 + m)
        if ga * gm <= 0:
            b = m
        else:
            a, ga = m, gm
    return m


class Rechner:
    def __init__(self, D):
        self.tage, self.stand, self.tranchen = D["tage"], D["stand"], D["tranchen"]
        self.kursstand = {i: s["datum"] for i, s in (D.get("kursstand") or {}).items() if s and s.get("datum")}      # Tag des letzten Kurses
        self.ex_tage = {}                       # Buchung eines Ertrags -> Ex-Tag; nur aus der Datenbank (rechner)
        self.ohne_papier = D.get("ohne_papier") or []      # Steuern und Entgelte, die zu keinem Papier gehören
        leer = [None] * len(self.tage)
        self.kurse = {**{t["isin"]: leer for t in self.tranchen}, **(D.get("kurse") or {})}

    # --- Tage und Kurse ---
    def tag_boden(self, d):
        return bisect.bisect_right(self.tage, d) - 1

    def tag_decke(self, d):
        return bisect.bisect_left(self.tage, d)

    def _an(self, isin, i):
        return None if i < 0 else self.kurse[isin][i]

    def _start_index(self, d):
        i = self.tag_decke(d) - 1
        return i if i >= 0 else self.tag_boden(d)

    # --- eine Tranche, eine Summe (rechnen.js: tranche und gruppe, darunter engine.js) ---
    def tranche(self, t, von, bis):
        """Wie _kern, dazu die Überträge zwischen eigenen Depots: Im neuen Depot zählt der Kauf, seit er in den Büchern steht (seit), aus
        dem alten geht er mit genau dem hinaus, was im neuen ankommt."""
        if t["datum"] > bis:
            return None
        u = {**t, "datum": t["seit"]} if t.get("uebertrag") else t
        r = self._kern(u, von, bis)
        if not r or not t.get("uebertrag") and not any(a.get("uebertrag") for a in r["ab_in"]):
            return r
        if not r["neu"] and r["start_stk"] > 0:
            je = r["einsatz"] / r["start_stk"]

            def zum_beginn(a):
                if not a.get("uebertrag") or a["datum"] < von:
                    return a
                wert, gebuehren = a["stueck"] * je, a["gebuehren"] + a["kaufgebuehren"]
                return {**a, "brutto": wert, "gebuehren": gebuehren, "kaufgebuehren": 0, "netto": wert - gebuehren - a["steuern"]}
            r = self._kern({**u, "abgaenge": [zum_beginn(a) for a in u["abgaenge"]]}, von, bis)
        return {**r, "t": t, "herein": bool(t.get("uebertrag")) and (not von or t["datum"] >= von)}

    def _kern(self, t, von, bis):
        stand = self.stand
        if t["datum"] > bis:
            return None
        neu, stk = not von or t["datum"] >= von, t["stueck"]
        klein = EPS * max(1, stk)
        if neu:
            start_stk, einsatz, start = stk, t["einstand"], t["datum"]
        else:
            start_stk, start = stk - sum(a["stueck"] for a in t["abgaenge"] if a["datum"] < von), von
            if start_stk <= klein:              # kein Bestand mehr, aber Ertrag im Zeitraum: nur der zählt
                if not any(e["datum"] >= von and (e["datum"] <= bis or bis >= stand) for e in t["ertraege"]):
                    return None
                start_stk, einsatz = 0, 0
            else:
                k = self._an(t["isin"], self._start_index(von))
                einsatz = t["einstand"] * start_stk / stk if k is None else start_stk * k
        dabei = lambda d: not (d > bis and bis < stand) and (neu or d >= von)   # noqa: E731
        ab_in, ert_in = [a for a in t["abgaenge"] if dabei(a["datum"])], [e for e in t["ertraege"] if dabei(e["datum"])]
        fl = [(ord_(start), -einsatz)] + [(ord_(x["datum"]), x["netto"]) for x in ab_in + ert_in]
        end_stk = t["rest"] if bis >= stand else start_stk - sum(a["stueck"] for a in ab_in)
        if abs(end_stk) <= klein or not start_stk:
            end_stk = 0
        wert, kurs_ende = 0, None
        if end_stk > 0:
            kurs_ende = self._an(t["isin"], self.tag_boden(bis))
            wert = einsatz * end_stk / start_stk if kurs_ende is None else end_stk * kurs_ende
            fl.append((ord_(bis), wert))
        return {"t": t, "fl": fl, "einsatz": einsatz, "wert": wert, "gewinn": sum(v for _, v in fl), "start": start,
                "ende": bis if end_stk > 0 else max((a["datum"] for a in ab_in), default=bis), "start_stk": start_stk, "end_stk": end_stk,
                "kurs_ende": kurs_ende, "neu": neu, "ab_in": ab_in, "ert_in": ert_in}

    def gruppe(self, rs):
        """Summe; sind bei einem Übertrag zwischen eigenen Depots beide Seiten dabei, zählt das Geld nur einmal."""
        g = {k: sum(r[k] for r in rs) for k in ("einsatz", "wert", "gewinn")}
        fl = [x for r in rs for x in r["fl"]]
        hinaus = {(a["uebertrag"], r["t"].get("seit") or r["t"]["datum"]) for r in rs for a in r["ab_in"] if a.get("uebertrag")}
        for r in rs if hinaus else ():
            if r["t"].get("uebertrag") and (r["t"]["uebertrag"], r["t"]["seit"]) in hinaus:
                g["einsatz"] -= r["einsatz"]
                fl += [(ord_(r["start"]), r["einsatz"]), (ord_(r["t"]["datum"]), -r["einsatz"])]
        return {**g, "fl": fl, "rendite": g["gewinn"] / g["einsatz"] if g["einsatz"] > 0 else None}

    def berechne(self, von, bis, tranchen=None):
        return [r for t in (self.tranchen if tranchen is None else tranchen) if gezaehlt(t) and (r := self.tranche(t, von, bis))]

    def offene(self, von, bis, tranchen=None):
        """Tranchen, denen Kaufpreis oder Erlös fehlt (rechnen.js: offeneRechnen): nur Stückzahl, Wert (Stück mal Kurs, ohne Kurs und
        Kaufpreis 0) und Erträge gelten; einsatz und gewinn sind ohne Bedeutung und gehören in keine Summe."""
        aus = []
        for t in self.tranchen if tranchen is None else tranchen:
            if gezaehlt(t):
                continue
            ersatz = {**t, "einstand": 0 if t["einstand_offen"] or t["einstand"] is None else t["einstand"],
                      "abgaenge": [{**a, "netto": a["netto"] or 0} for a in t["abgaenge"]]}
            if r := self._kern(ersatz, von, bis):
                aus.append({**r, "t": t})
        return aus

    # --- Zahlen der Übersicht für einen Zeitraum (rechnen.js) ---
    def ohne_papier_summe(self, von, bis, depots=None):
        """Steuern und Entgelte ohne Papier im Zeitraum (rechnen.js: ohnePapier); gehören zum Gewinn eines Depots, nicht eines Papiers."""
        return sum(x["betrag"] for x in self.ohne_papier if (depots is None or x["depot"] in depots)
                   and (not von or x["datum"] >= von) and (x["datum"] <= bis or bis >= self.stand))

    def kopfzahlen(self, rs, offen=(), ohne=0):
        """Wert am Ende und zu Beginn, Gewinn, ausgezahlte Erträge und die Rendite der Kachel „pro Jahr“ für diesen Zeitraum, der in
        einem Kalenderjahr liegt. ohne (aus ohne_papier_summe) zählt im Gewinn, nicht in der Rendite. offen (aus offene): zählt nur in depotwert, depotwert_anfang und ertraege_alle."""
        g = self.gruppe(rs)
        z = {"wert": g["wert"], "gewinn": g["gewinn"] + ohne, "anfang": self._anfang(rs), "ertraege": self._ertraege(rs), "rendite": self._ergebnis_in(rs, g)}
        return {**z, "depotwert": z["wert"] + sum(r["wert"] for r in offen), "depotwert_anfang": z["anfang"] + self._anfang(offen),
                "ertraege_alle": z["ertraege"] + self._ertraege(offen)}

    def _anfang(self, rs):
        """Wert zu Beginn; was erst im Zeitraum aus einem eigenen Depot kam, lag damals dort."""
        return sum(r["einsatz"] for r in rs if not r["neu"] and not r.get("herein"))

    def _ertraege(self, rs):
        return sum(e["netto"] for r in rs for e in r["ert_in"] if e["typ"] not in KEIN_ERTRAG)

    def _ergebnis_in(self, rs, g):
        """Ergebnis eines Zeitraums in Prozent des eingesetzten Geldes, geldgewichtet, nicht aufs Jahr hochgerechnet."""
        mit = [r for r in rs if r["start_stk"] > 0 and r["einsatz"] > 0]
        if not mit:
            return None
        a0, a1 = min(ord_(r["start"]) for r in mit), max(ord_(r["ende"]) for r in mit)
        einsatz = g["einsatz"]
        if a1 == a0:                            # am selben Tag gekauft und bewertet
            return max(-1, g["gewinn"] / einsatz)
        fl = [((min(max(t, a0), a1) - a0) * 365 / (a1 - a0), v) for t, v in g["fl"]]
        r = xirr(fl)
        if r is not None and r * g["gewinn"] >= 0:
            return r
        gebunden = sum(-(v * (365 - t) / 365) for t, v in fl)
        return max(-1, g["gewinn"] / (gebunden if gebunden > 0 else einsatz))

    # --- Wertentwicklung ohne Käufe und Verkäufe ---
    def index_verlauf(self, ts, ohne=None):
        """[(Tag, Index)], 1,0 am ersten Tag mit Bestand; bis zum Stand. ohne: {ISIN: Tage}, deren Kursänderung eine Kapitalmaßnahme
        erklärt; das Papier fehlt an diesen Tagen (was dabei hinausgeht, kommt als eigener Zugang an)."""
        n = len(self.tage)
        je, erst = {}, n
        for t in ts:
            ia = self.tag_decke(t["datum"])
            if ia >= n:
                continue
            erst = min(erst, ia)
            m = je.setdefault(t["isin"], {"stk": [0.0] * (n + 1), "weg": {}, "ertrag": {}})
            m["stk"][ia + 1] += t["stueck"]     # was am Morgen eines Tages da ist
            for a in t["abgaenge"]:
                ib = self.tag_decke(a["datum"])
                if ib >= n:
                    continue
                m["stk"][ib + 1] -= a["stueck"]
                if ib > ia and a["art"] != "auslieferung" and a["brutto"] is not None:
                    s, v = m["weg"].get(ib, (0, 0))
                    m["weg"][ib] = (s + a["stueck"], v + a["brutto"])
            for e in t["ertraege"]:
                ex = self.ex_tage.get(e["buchung_id"])
                i = self.tag_decke(ex if ex and ex > t["datum"] else e["datum"])
                m["ertrag"][i] = m["ertrag"].get(i, 0) + e["netto"]
        vorher, danach = [0.0] * n, [0.0] * n
        for isin, m in je.items():
            kurse, s, still = self.kurse[isin], 0.0, {self.tag_decke(t) for t in (ohne or {}).get(isin, ())}
            for i in range(erst + 1, n):
                s += m["stk"][i]
                p, q = kurse[i - 1], kurse[i]
                if s > 1e-9:
                    if p is None or q is None or i in still:
                        continue
                    weg, erloes = m["weg"].get(i, (0, 0))
                    vorher[i] += s * p
                    danach[i] += (s - weg) * q + erloes + m["ertrag"].get(i, 0)
        aus, x = [], 1.0
        for i in range(erst, n):
            if i > erst and vorher[i] > 0:
                x = (x or 1.0) * max(0.0, danach[i] / vorher[i])     # nach einem Totalverlust beginnt er mit neuem Geld neu
            aus.append((self.tage[i], x))
        return aus


def rechner(con, heute) -> Rechner:
    """heute: Ortsdatum (JJJJ-MM-TT); derselbe Stand wie GET /api/depot an diesem Tag."""
    from lotwise.ausgabe import depot_json
    r = Rechner(depot_json.daten(con, None, heute))
    r.ex_tage = dict(con.execute("SELECT id, ex_tag FROM buchung WHERE aktiv = 1 AND ex_tag IS NOT NULL"))
    return r

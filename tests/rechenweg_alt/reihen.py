"""Eingefrorene Fassung von lotwise/kurse/reihen.py vor dem schnelleren Rechenweg für GET /api/depot (nur Referenz im Test).

EUR-Reihen aus dem Rohspeicher (Kurse unbereinigt eingefroren): Kurs je Stück heutiger Stückelung, Prozent-Anleihen je 1 € Nennwert.
Gespeichert ist der Schlusskurs in Handelswährung und Stückelung am Tag; Splits kommen aus den Buchungen, Devisen von der EZB.
Vorrang je Tag: hand vor yahoo vor bank vor beleg. Yahoo-Papiere: letzter Kurs gilt weiter; Bank- und Handpapiere: linear.
Rückfall (nur Anzeige, `alle`): ein Yahoo-Papier ohne einen einzigen nutzbaren Yahoo-Kurs bekommt die Stützstellen eines
Bankpapiers. `kurs_eur` (Marktwert-Einstand, Kursabweichung im Abgleich) bleibt ohne Rückfall: sonst stünde ein Einstand still
aus einem Wochen späteren Bankkurs fest und die Kursabweichung vergliche den Bankkurs mit sich selbst."""
import bisect
import datetime as dt

from lotwise.kern.ableitung import ABGANG, ZUGANG, _buchungen, _Papiere

NUTZBAR = ("ok", "korrigiert", "vorlaeufig")
RANG = {"hand": 0, "yahoo": 1, "bank": 2, "beleg": 3}
VERALTET_TAGE = 5     # älter als 5 Kalendertage bei sonst frischen Kursen
START = "2015-01-01"  # gemeinsame Zeitachse aller Papiere, ab dort holt auch der Kurslauf (quellen.HISTORIE_AB)


def tage(von=START, bis=None):
    """Werktage Mo-Fr von bis einschließlich bis (gemeinsame Zeitachse)."""
    d, b = dt.date.fromisoformat(von), dt.date.fromisoformat(bis or dt.date.today().isoformat())
    aus = []
    while d <= b:
        if d.weekday() < 5:
            aus.append(d.isoformat())
        d += dt.timedelta(1)
    return aus


class _Kurse:
    def __init__(self, con, rueckfall=False):
        self.con = con
        self.papier = {r["id"]: dict(r) for r in con.execute("SELECT id, isin, name, waehrung, kursquelle, art, ist_index FROM papier")}
        self.prozent = {r[0] for r in con.execute("SELECT DISTINCT papier_id FROM buchung WHERE einheit = 'prozent'")} | \
            {p for p, r in self.papier.items() if r["art"] == "Anleihe"}
        buchungen, _ = _buchungen(con)
        self.buchungen = buchungen
        self.pap = _Papiere(buchungen, [])
        self.fx = {}
        for w, t, k in con.execute("SELECT waehrung, datum, kurs FROM devisenkurs WHERE status = 'ok' ORDER BY waehrung, datum"):
            self.fx.setdefault(w, ([], []))
            self.fx[w][0].append(t)
            self.fx[w][1].append(k)
        self.cache, self.fx_tab = {}, {}
        self.mit_yahoo = {r[0] for r in con.execute(
            f"SELECT DISTINCT papier_id FROM kurs WHERE quelle = 'yahoo' AND status IN ({','.join('?' * len(NUTZBAR))})", NUTZBAR)}
        self.rueckfall = rueckfall

    def yahoo(self, pid):
        """Gilt der Yahoo-Weg? Yahoo-Papier und (ohne Rückfall oder mit mindestens einem nutzbaren Yahoo-Kurs)."""
        return self.papier[pid]["kursquelle"] == "yahoo" and (not self.rueckfall or pid in self.mit_yahoo)

    def _gruppen(self, pid):
        """({waehrung: ([tage], [kurse])}, {tag: quelle, wo nicht die übliche}): je Tag nur die beste Stützstelle."""
        cur = self.con.cursor()
        cur.row_factory = None   # schlichte Tupel: deutlich schneller als sqlite3.Row
        if self.yahoo(pid):
            hand = cur.execute("SELECT datum, kurs, waehrung FROM kurs WHERE papier_id = ? AND quelle = 'hand'", (pid,)).fetchall()
            handtage, gruppen = {t for t, _, _ in hand}, {}
            for (w,) in cur.execute("SELECT DISTINCT waehrung FROM kurs WHERE papier_id = ? AND quelle = 'yahoo'", (pid,)).fetchall():
                # nur Tag und Kurs je Zeile holen: das Lesen ist der größte Teil der Arbeit
                zeilen = cur.execute(f"""SELECT datum, kurs FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' AND waehrung = ?
                                         AND status IN ({','.join('?' * len(NUTZBAR))}) ORDER BY datum""", (pid, w, *NUTZBAR)).fetchall()
                if handtage:
                    zeilen = [z for z in zeilen if z[0] not in handtage]
                if zeilen:
                    tt, kk = zip(*zeilen)
                    gruppen[w] = (list(tt), list(kk))
            for t, k, w in hand:
                g = gruppen.setdefault(w, ([], []))
                g[0].append(t)
                g[1].append(k)
            return gruppen, {t: "hand" for t in handtage}
        aus = [(t, RANG[q], q, k, w) for t, q, k, w in cur.execute(
            "SELECT datum, quelle, kurs, waehrung FROM kurs WHERE papier_id = ? AND quelle IN ('hand','bank','beleg')", (pid,))]
        aus += [(t, RANG["bank"], "bank", k, w) for t, k, w in cur.execute(
            "SELECT stichtag, kurs, kurs_waehrung FROM bestand_bank WHERE papier_id = ? AND kurs > 0 AND kurs_waehrung IS NOT NULL", (pid,))]
        aus += [(b["datum"], RANG["beleg"], "beleg", b["kurs"], b["kurs_waehrung"]) for b in self.buchungen
                if b["papier_id"] == pid and b["art"] in ZUGANG + ABGANG and b["kurs"] and b["kurs_waehrung"]]
        aus.sort()
        aus = [z for i, z in enumerate(aus) if not i or z[0] != aus[i - 1][0]]
        gruppen = {}
        for t, _, _, k, w in aus:
            g = gruppen.setdefault(w, ([], []))
            g[0].append(t)
            g[1].append(k)
        return gruppen, {t: q for t, _, q, _, _ in aus if q != "bank"}

    def _fx_tabelle(self, w):
        """{Kalendertag: letzter Devisenkurs bis dahin}, dazu letzter Tag und Kurs; einmal je Währung."""
        if w not in self.fx_tab:
            ts, ks = self.fx.get(w, ((), ()))
            tab = {}
            if ts:
                d, ende, j = dt.date.fromisoformat(ts[0]), dt.date.fromisoformat(ts[-1]), 0
                while d <= ende:
                    t = d.isoformat()
                    while j + 1 < len(ts) and ts[j + 1] <= t:
                        j += 1
                    tab[t] = ks[j]
                    d += dt.timedelta(1)
            self.fx_tab[w] = (tab, ts[-1] if ts else None, ks[-1] if ts else None)
        return self.fx_tab[w]

    def punkte(self, pid):
        """(tage, eur, quellen): je Tag die beste Stützstelle in EUR heutiger Stückelung; quellen nur, wo nicht die übliche."""
        if pid in self.cache:
            return self.cache[pid]
        ueblich = "yahoo" if self.yahoo(pid) else "bank"
        teiler = 100 if pid in self.prozent else 1
        gruppen, qs = self._gruppen(pid)
        ts, eur = [], []
        for w, (tt, kk) in gruppen.items():   # meist genau eine Währung: Umrechnung als Listen statt Zeile für Zeile
            if w == "GBp":
                kk, w = [k / 100 for k in kk], "GBP"
            if w.upper() != "EUR":
                tab, bis, letzter = self._fx_tabelle(w.upper())
                xs = [letzter if bis and t >= bis else tab.get(t) for t in tt]
                tt, kk = [t for t, x in zip(tt, xs) if x is not None], [k * x for k, x in zip(kk, xs) if x is not None]
            ts += tt
            eur += kk
        if len(gruppen) > 1 or qs:
            paare = sorted(zip(ts, eur))
            ts, eur = [t for t, _ in paare], [e for _, e in paare]
        stufen = sorted(d for d, _ in self.pap.splits.get(pid, ()))
        if not stufen and pid not in self.pap.wechsel:
            f = float(self.pap.faktor(pid, "0000-00-00")) * teiler
            eur = [e / f for e in eur] if f != 1 else eur
        else:
            faktoren = {}
            for i, t in enumerate(ts):
                s = t if pid in self.pap.wechsel else bisect.bisect_right(stufen, t)   # zwischen zwei Splits gleich
                if s not in faktoren:
                    faktoren[s] = float(self.pap.faktor(pid, t)) * teiler
                eur[i] /= faktoren[s]
        self.cache[pid] = (ts, eur, (qs, ueblich))
        return self.cache[pid]

    def linear(self, pid):
        return not self.yahoo(pid)

    def __call__(self, pid, datum):
        if pid not in self.papier:
            return None
        ts, eur, _ = self.punkte(pid)
        j = bisect.bisect_right(ts, datum)
        if not j:
            return None
        if j == len(ts) or ts[j - 1] == datum or not self.linear(pid):
            return eur[j - 1]
        a, b = dt.date.fromisoformat(ts[j - 1]), dt.date.fromisoformat(ts[j])
        anteil = (dt.date.fromisoformat(datum) - a).days / (b - a).days
        return eur[j - 1] + (eur[j] - eur[j - 1]) * anteil


def kurs_eur(con):
    """Funktion (papier_id, datum) -> EUR je Stück heutiger Stückelung oder None; für kern.ableitung.ableiten.
    Liest beim ersten Aufruf je Papier; für einen Stand der Datenbank gedacht (nach Schreibvorgängen neu holen)."""
    return _Kurse(con)


def alle(con, tage_):
    """Arrays für GET /api/depot: kurse, index, splits und kursstand je ISIN (mit Rückfall für Yahoo-Papiere ohne Yahoo-Kurse)."""
    k = _Kurse(con, rueckfall=True)
    kurse, index, stand = {}, {}, {}
    for pid, p in sorted(k.papier.items()):
        ts, eur, qs = k.punkte(pid)
        if not ts:
            continue
        reihe = _reihe(k, pid, tage_, ts, eur)
        if p["ist_index"]:
            index[p["name"]] = reihe
            continue
        kurse[p["isin"]] = reihe
        j = bisect.bisect_right(ts, tage_[-1]) if tage_ else 0
        if j:
            stand[p["isin"]] = {"datum": ts[j - 1], "quelle": qs[0].get(ts[j - 1], qs[1]), "yahoo": k.yahoo(pid)}
    frisch = max((s["datum"] for s in stand.values() if s["yahoo"]), default=None)
    for s in stand.values():
        alt = s.pop("yahoo") and (dt.date.fromisoformat(frisch) - dt.date.fromisoformat(s["datum"])).days > VERALTET_TAGE
        s["veraltet"] = bool(alt)
    splits = {}
    for b in sorted(k.buchungen, key=lambda b: (b["datum"], b["id"])):
        if b["art"] == "split":
            splits.setdefault(k.papier[b["papier_id"]]["isin"], []).append({"datum": b["datum"], "z": b["verh_z"], "n": b["verh_n"]})
    return {"kurse": kurse, "index": index, "splits": splits, "kursstand": stand}


def _reihe(k, pid, tage_, ts, eur):
    if k.linear(pid):
        return [k(pid, t) for t in tage_]
    aus = [None] * len(tage_)
    grenzen = [bisect.bisect_left(tage_, t) for t in ts] + [len(tage_)]   # ab hier gilt der Punkt, bis der nächste kommt
    for i in range(len(ts)):
        if grenzen[i + 1] > grenzen[i]:
            aus[grenzen[i]:grenzen[i + 1]] = [eur[i]] * (grenzen[i + 1] - grenzen[i])
    return aus

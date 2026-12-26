"""EUR-Reihen aus dem Rohspeicher (Kurse unbereinigt eingefroren): Kurs je Stück heutiger Stückelung, Prozent-Anleihen je 1 € Nennwert.
Gespeichert ist der Schlusskurs in Handelswährung und Stückelung am Tag; Splits kommen aus den Buchungen, Devisen von der EZB.
Vorrang je Tag: hand vor yahoo vor bank vor beleg. Yahoo-Papiere: letzter Kurs gilt weiter; Bank- und Handpapiere: linear.
Rückfall (nur Anzeige, `alle`): ein Yahoo-Papier ohne einen einzigen nutzbaren Yahoo-Kurs bekommt die Stützstellen eines
Bankpapiers. `kurs_eur` (Marktwert-Einstand, Kursabweichung im Abgleich) bleibt ohne Rückfall: sonst stünde ein Einstand still
aus einem Wochen späteren Bankkurs fest und die Kursabweichung vergliche den Bankkurs mit sich selbst."""
import bisect
import contextlib
import datetime as dt

from lotwise import db, lesestand
from lotwise.kern.ableitung import ABGANG, ALLE_BUCHUNGEN, MENGEN_SPALTEN, ZUGANG, _buchungen, _Papiere, bestaende, je_gruppe, rund_e6

NUTZBAR = ("ok", "korrigiert", "vorlaeufig")
RANG = {"hand": 0, "yahoo": 1, "bank": 2, "beleg": 3}
# So viele Kalendertage darf der letzte Kurs eines Papiers alt sein. Kurse aus Bank und Beleg kommen höchstens monatlich.
VERALTET_TAGE = {"yahoo": 5, "hand": 5, "bank": 35, "beleg": 35}
START = "2015-01-01"  # gemeinsame Zeitachse aller Papiere, ab dort holt auch der Kurslauf (quellen.HISTORIE_AB)
SPALTEN = MENGEN_SPALTEN + ", kurs, kurs_waehrung"   # was _Kurse aus den Buchungen liest


def tage(von=START, bis=None):
    """Werktage Mo-Fr von bis einschließlich bis (gemeinsame Zeitachse)."""
    d, b = dt.date.fromisoformat(von), dt.date.fromisoformat(bis or dt.date.today().isoformat())
    aus = []
    while d <= b:
        if d.weekday() < 5:
            aus.append(d.isoformat())
        d += dt.timedelta(1)
    return aus


def letzter_kurstag(con):
    """Jüngster Tag in der Kurstabelle oder None; je Papier ein Griff in den Schlüssel statt einmal durch alle Kurse."""
    return con.execute("SELECT max((SELECT max(datum) FROM kurs WHERE papier_id = p.id)) FROM papier p").fetchone()[0]


class _Bisher(dict):
    """{Tag: Wert des letzten Tages bis dahin, None vor dem ersten} aus aufsteigenden (Tag, Wert); Tage dazwischen erst beim Bedarf."""
    def __init__(self, zeilen):
        super().__init__(map(tuple, zeilen))
        self.tage, self.werte = list(self), list(self.values())

    def __missing__(self, tag):
        i = bisect.bisect_right(self.tage, tag)
        wert = self[tag] = self.werte[i - 1] if i else None
        return wert


class _Kurse:
    def __init__(self, con, rueckfall=False):
        self.con = con
        self.papier = {r["id"]: dict(r) for r in con.execute("SELECT id, isin, name, waehrung, kursquelle, art, ist_index FROM papier")}
        self.prozent = {r[0] for r in con.execute("SELECT DISTINCT papier_id FROM buchung WHERE einheit = 'prozent'")} | \
            {p for p, r in self.papier.items() if r["art"] == "Anleihe"}
        # nur die Spalten, die Splits, Umtausch und Belegkurse brauchen (dieselben Buchungen in derselben Folge): liest sich schneller
        # im Lese-Abschnitt der Depotantwort hat die Ableitung sie schon gelesen (kern.ableitung.ableiten)
        buchungen, _ = lesestand.gemerkt(con, ALLE_BUCHUNGEN) or _buchungen(con, spalten=SPALTEN)
        self.buchungen = buchungen
        self.pap = _Papiere(buchungen, [])
        self.cache, self.fx_tab, self._mit_yahoo = {}, {}, {}   # Devisen je Währung erst beim ersten Bedarf gelesen
        self.rueckfall = rueckfall

    def mit_yahoo(self, pid) -> bool:
        """Mindestens ein nutzbarer Yahoo-Kurs? Je Papier über den Schlüssel gelesen statt einmal über die ganze Tabelle."""
        if pid not in self._mit_yahoo:
            self._mit_yahoo[pid] = self.con.execute(
                f"SELECT 1 FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' AND status IN ({','.join('?' * len(NUTZBAR))}) LIMIT 1",
                (pid, *NUTZBAR)).fetchone() is not None
        return self._mit_yahoo[pid]

    def yahoo(self, pid):
        """Gilt der Yahoo-Weg? Yahoo-Papier und (ohne Rückfall oder mit mindestens einem nutzbaren Yahoo-Kurs)."""
        return self.papier[pid]["kursquelle"] == "yahoo" and (not self.rueckfall or self.mit_yahoo(pid))

    def _gruppen(self, pid):
        """({waehrung: ([tage], [kurse])}, {tag: quelle, wo nicht die übliche}): je Tag nur die beste Stützstelle."""
        cur = self.con.cursor()
        cur.row_factory = None   # schlichte Tupel: deutlich schneller als sqlite3.Row
        if self.yahoo(pid):
            hand = cur.execute("SELECT datum, kurs, waehrung FROM kurs WHERE papier_id = ? AND quelle = 'hand'", (pid,)).fetchall()
            handtage, gruppen = {t for t, _, _ in hand}, {}
            erste = cur.execute("SELECT waehrung FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' LIMIT 1", (pid,)).fetchone()
            # Alle Währungen in einer Abfrage. Das Lesen ist der größte Teil der Arbeit, darum steht die Währung nur in Zeilen, in
            # denen sie von der ersten abweicht (selten: das Papier wurde umgestellt)
            zeilen = cur.execute(f"""SELECT datum, kurs, nullif(waehrung, ?) FROM kurs WHERE papier_id = ? AND quelle = 'yahoo'
                                     AND status IN ({','.join('?' * len(NUTZBAR))}) ORDER BY datum""", (*erste, pid, *NUTZBAR)).fetchall() if erste else []
            if handtage:
                zeilen = [z for z in zeilen if z[0] not in handtage]
            if zeilen:
                tt, kk, andere = zip(*zeilen)
                if any(andere):
                    for t, k, w in zeilen:
                        g = gruppen.setdefault(w or erste[0], ([], []))
                        g[0].append(t)
                        g[1].append(k)
                else:
                    gruppen[erste[0]] = (list(tt), list(kk))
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

    def devisenkurs(self, w):
        """Tabelle {Tag: letzter Devisenkurs bis dahin oder None}, einmal je Währung (erst beim Bedarf gelesen)."""
        if w not in self.fx_tab:
            self.fx_tab[w] = _Bisher(self.con.execute("SELECT datum, kurs FROM devisenkurs WHERE status = 'ok' AND waehrung = ? ORDER BY datum",
                                                      (w,)).fetchall())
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
                xs = list(map(self.devisenkurs(w.upper()).__getitem__, tt))
                if None in xs:                    # vor dem ersten Devisenkurs: kein Kurs in EUR
                    tt, kk, xs = [t for t, x in zip(tt, xs) if x is not None], [k for k, x in zip(kk, xs) if x is not None], [x for x in xs if x is not None]
                kk = [k * x for k, x in zip(kk, xs)]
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


def eur_je(con, waehrung, tag):
    """EUR je Einheit der Währung am Tag nach demselben Weg wie die Anzeige (_Kurse.devisenkurs): der letzte gültige
    EZB-Kurs bis zum Tag, GBp als GBP/100; vor dem ersten Kurs None (kein Raten)."""
    w, teiler = (waehrung or "").upper(), 100 if waehrung == "GBp" else 1
    if w == "EUR":
        return 1.0
    if not w:
        return None
    r = con.execute("SELECT kurs FROM devisenkurs WHERE status = 'ok' AND waehrung = ? AND datum <= ? ORDER BY datum DESC LIMIT 1",
                    (w, tag)).fetchone()
    return r[0] / teiler if r else None


def kurs_eur(con):
    """Funktion (papier_id, datum) -> EUR je Stück heutiger Stückelung oder None; für kern.ableitung.ableiten.
    Liest beim ersten Aufruf je Papier; für einen Stand der Datenbank gedacht (nach Schreibvorgängen neu holen)."""
    return _Kurse(con)


def bezugstag(con, heute) -> str:
    """Der Tag, gegen den das Alter der Kurse zählt: heute. Die Kurse des Musterdepots enden an einem festen Tag; dort gilt dieser."""
    if db.einstellung(con, "muster", False):
        return min(heute, letzter_kurstag(con) or heute)
    return heute


def veraltet(datum, quelle, bezug) -> bool:
    """Je Papier für sich, gleich wie frisch die Kurse der anderen sind."""
    return (dt.date.fromisoformat(bezug) - dt.date.fromisoformat(datum)).days > VERALTET_TAGE[quelle]


def _letzter(con, pid, yahoo, bis):
    """(datum, quelle) der letzten Stützstelle bis zum Tag wie im `kursstand` von alle, ohne die Reihe zu rechnen."""
    if yahoo:
        r = con.execute(f"""SELECT datum, quelle FROM kurs WHERE papier_id = ? AND datum <= ? AND (quelle = 'hand' OR quelle = 'yahoo'
                            AND status IN {NUTZBAR}) ORDER BY datum DESC, quelle LIMIT 1""", (pid, bis)).fetchone()
        if r and con.execute(f"SELECT 1 FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' AND status IN {NUTZBAR} LIMIT 1", (pid,)).fetchone():
            return r[0], r[1]
    arten = ZUGANG + ABGANG
    zeilen = con.execute(f"""SELECT datum, quelle FROM kurs WHERE papier_id = :p AND quelle IN ('hand', 'bank', 'beleg')
                             UNION ALL SELECT stichtag, 'bank' FROM bestand_bank WHERE papier_id = :p AND kurs > 0 AND kurs_waehrung IS NOT NULL
                             UNION ALL SELECT datum, 'beleg' FROM buchung WHERE papier_id = :p AND aktiv = 1 AND kurs > 0
                                              AND kurs_waehrung IS NOT NULL AND art IN {tuple(arten)}""", {"p": pid}).fetchall()
    return max(((d, q) for d, q in zeilen if d <= bis), key=lambda z: (z[0], -RANG[z[1]]), default=None)


def anzahl_veraltet(con, heute) -> int:
    """Papiere im Bestand, deren letzter Kurs veraltet ist (GET /api/status, Meldung „Kurse veraltet“)."""
    pap, gruppen = je_gruppe(con)
    gehalten = {pid for (depot, pid), b in gruppen.items() if rund_e6(bestaende(b, pap, [heute])[heute].get((depot, pid), 0)) > 0}
    bezug, n = bezugstag(con, heute), 0
    for pid, quelle in con.execute("SELECT id, kursquelle FROM papier WHERE ist_index = 0").fetchall():
        letzter = _letzter(con, pid, quelle == "yahoo", heute) if pid in gehalten else None
        n += bool(letzter) and veraltet(*letzter, bezug)
    return n


def alle(con, tage_):
    """Arrays für GET /api/depot: kurse, index, splits und kursstand je ISIN (mit Rückfall für Yahoo-Papiere ohne Yahoo-Kurse)."""
    k = _Kurse(con, rueckfall=True)
    kurse, index, stand = {}, {}, {}
    ordinal = [dt.date.fromisoformat(t).toordinal() for t in tage_]   # einmal für alle linearen Reihen
    stelle = {t: i for i, t in enumerate(tage_)}                     # Tag -> Stelle auf der Achse
    for pid, p in sorted(k.papier.items()):
        ts, eur, qs = k.punkte(pid)
        k.cache.clear()                  # jedes Papier kommt einmal dran: nicht alle Tage und Kurse bis zum Ende behalten
        if not ts:
            continue
        reihe = _reihe(k, pid, tage_, ts, eur, ordinal, stelle)
        if p["ist_index"]:
            index[p["name"]] = reihe
            continue
        kurse[p["isin"]] = reihe
        j = bisect.bisect_right(ts, tage_[-1]) if tage_ else 0
        if j:
            stand[p["isin"]] = {"datum": ts[j - 1], "quelle": qs[0].get(ts[j - 1], qs[1])}
    from lotwise.kurse import splits as _splits
    splits, selbst = {}, _splits.von_selbst(con)
    for b in sorted(k.buchungen, key=lambda b: (b["datum"], b["id"])):
        if b["art"] == "split":
            splits.setdefault(k.papier[b["papier_id"]]["isin"], []).append(
                {"datum": b["datum"], "z": b["verh_z"], "n": b["verh_n"], **({"von_selbst": selbst[b["id"]]} if b["id"] in selbst else {})})
    return {"kurse": kurse, "index": index, "splits": splits, "kursstand": stand}


def _reihe(k, pid, tage_, ts, eur, ordinal, stelle):
    if k.linear(pid):
        return _linear(tage_, ordinal, ts, eur)
    aus = list(map(dict(zip(ts, eur)).get, tage_))
    if len(aus) - aus.count(None) == len(ts):     # jeder Kurs an einem Tag der Achse (üblich): nur noch Feiertage auffüllen
        i = stelle[ts[0]]
        with contextlib.suppress(ValueError):     # kein None mehr
            while True:
                i = aus.index(None, i)
                aus[i] = aus[i - 1]
        return aus
    aus = [None] * len(tage_)
    # ab hier gilt der Punkt, bis der nächste kommt; ein Punkt auf einem Tag der Achse ohne Suche (wie bisect_left)
    grenzen = [stelle[t] if t in stelle else bisect.bisect_left(tage_, t) for t in ts] + [len(tage_)]
    for i in range(len(ts)):
        n = grenzen[i + 1] - grenzen[i]
        if n == 1:                       # der übliche Fall (ein Kurs je Handelstag): ohne Zwischenliste
            aus[grenzen[i]] = eur[i]
        elif n > 1:
            aus[grenzen[i]:grenzen[i + 1]] = [eur[i]] * n
    return aus


def _linear(tage_, ordinal, ts, eur):
    """Wie _Kurse.__call__ je Tag (gleiche Rechnung, gleiche Zahlen), aber in einem Durchgang über die aufsteigenden Tage statt
    einer Suche und zweier Datumsumwandlungen je Tag: vor der ersten Stützstelle None, auf einer Stützstelle und nach der
    letzten ihr Wert, dazwischen linear nach Kalendertagen."""
    n, j, aus = len(ts), 0, []
    ords = [dt.date.fromisoformat(t).toordinal() for t in ts]
    for t, o in zip(tage_, ordinal):
        while j < n and ts[j] <= t:      # j = bisect_right(ts, t)
            j += 1
        if not j:
            aus.append(None)
        elif j == n or ts[j - 1] == t:
            aus.append(eur[j - 1])
        else:
            a, b = ords[j - 1], ords[j]
            aus.append(eur[j - 1] + (eur[j] - eur[j - 1]) * ((o - a) / (b - a)))
    return aus

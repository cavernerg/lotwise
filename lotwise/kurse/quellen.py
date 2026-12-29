"""Kurslauf: Yahoo-Schlusskurse und EZB-Devisen holen, unbereinigt einfrieren, Regeln anwenden.
Netz nur über die eingespritzte Funktion netz(url) -> bytes. Nach außen gehen nur Symbole und Währungen (Suche: ISIN),
nie Bestände. Höchstens 40 Yahoo-Abrufe je Lauf, 1,5 s Abstand; HTTP 429 bricht den Lauf ab."""
import contextlib
import csv
import datetime as dt
import functools
import http.client
import io
import json
import logging
import math
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

from lotwise import db
from lotwise.kern import buchen
from lotwise.kern.ableitung import ABGANG, ableiten
from lotwise.kern.regeln import symbol_fehler
from lotwise.kurse import festlegung, herkunft, regeln, reihen, splits
from lotwise.netz import oeffne
from lotwise.waehrung import PENCE, gueltig, notierung

log = logging.getLogger("lotwise.kurse")
YAHOO = "https://query2.finance.yahoo.com"
EZB = "https://data-api.ecb.europa.eu"
ZIELE = ("query2.finance.yahoo.com", "data-api.ecb.europa.eu")
KOPF = {"User-Agent": "Mozilla/5.0", "Accept": "application/json, text/csv"}   # generisch, ohne persönliche Angaben
MAX_YAHOO = 40
INDEX_ABRUFE = 3           # davon für Vergleichsindizes, wenn nicht alle Symbole in einen Lauf passen (siehe _indizes_zuerst)
ABSTAND = 1.5
WARTEN = (2, 5, 15)
HISTORIE_AB = "2015-01-01"
EZB_RUECKBLICK = 10        # Tage vor dem letzten Devisenstand neu holen
ABGANG_TAGE = 7            # Papier mit Abgang in den letzten 7 Tagen wird noch geholt
MELDEN_TAGE = 45           # ältere Kurstage bekommen Status, aber keine neuen Prüfpunkte
SPLIT_FRAGE_ABSTAND = 30            # höchstens ein "Split nicht gebucht?" je Papier in 30 Tagen
KEINE_KURSE_TAGE = 14      # etwa 10 Handelstage ohne Kurs bei sonst frischen Kursen
VERKAUFT_NACH_TAGE = 10    # Historie verkaufter Papiere: bis so viele Tage nach dem letzten Abgang
VERKAUFT_VERSUCHE = 3      # so oft wird die Historie eines verkauften Papiers versucht, danach nie wieder
EZB_AB = "kurse_ezb_ab"               # Einstellung {Währung: ab wann ihre Devisenkurse schon angefragt sind}
EZB_BEGINN = "1999-01-04"             # erster Referenzkurs der EZB
VERSUCHE = "kurse_versuche_verkauft"   # Einstellung {papier_id: Versuche}
NEU_HOLEN = "kurse_neu_holen"          # Einstellung {papier_id: Versuche}: gespeicherte Historie einmal neu holen (neu_holen_vormerken)


class Abruffehler(Exception):
    """HTTP-Status (int), 'zu_gross', 'zu_lang', 'ziel' oder None (Verbindung)."""

    def __init__(self, status=None):
        super().__init__(status)
        self.status = status


class _Abbruch(Exception):
    pass


def holen(url, *, timeout=20, grenze=8_000_000, gesamt=60):
    """Standard-Netz: nur Yahoo und EZB, keine Weiterleitungen, Antwort höchstens `grenze` Bytes und `gesamt` Sekunden."""
    if urllib.parse.urlsplit(url).hostname not in ZIELE or not url.startswith("https://"):
        raise Abruffehler("ziel")
    ende = time.monotonic() + gesamt
    try:
        with oeffne(urllib.request.Request(url, headers=KOPF), timeout=timeout) as r:
            teile, n = [], 0
            while True:
                stueck = r.read(65536)
                if not stueck:
                    break
                n += len(stueck)
                if n > grenze:
                    raise Abruffehler("zu_gross")
                if time.monotonic() > ende:
                    raise Abruffehler("zu_lang")
                teile.append(stueck)
            return b"".join(teile)
    except urllib.error.HTTPError as e:
        raise Abruffehler(e.code) from None
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):   # auch mitten in der Antwort abgebrochen
        raise Abruffehler(None) from None


# --- Lesen der Antworten ---

def _antwort(fn):
    """Antworten sind fremde Eingabe: was sich nicht lesen lässt, gleich warum, ist ein ValueError (Format)."""
    @functools.wraps(fn)
    def lesen(daten):
        try:
            return fn(daten)
        except Exception as e:
            raise ValueError(f"Antwort in unerwarteter Form ({type(e).__name__})") from None
    return lesen


def _zone(meta):
    try:
        return ZoneInfo(meta["exchangeTimezoneName"])
    except Exception:   # ohne tzdata (Windows): heutiger Abstand, ändert bei Tageskursen das Datum nicht
        return dt.timezone(dt.timedelta(seconds=meta.get("gmtoffset") or 0))


def _tag(sekunden, zone):
    return dt.datetime.fromtimestamp(sekunden, zone).date().isoformat()


@_antwort
def chart(daten):
    """Antwort von /v8/finance/chart -> {waehrung, punkte [(tag, kurs unbereinigt)], splits [(tag, z, n)], namen, boerse}.
    Yahoo liefert splitbereinigt; Kurse vor einem gemeldeten Split werden mit z/n zurückgerechnet.
    Ein leerer letzter Schluss wird nur als vorläufiger Marktpreis genommen, wenn der Handel des Tages vorbei ist."""
    r = json.loads(daten)["chart"]["result"][0]
    meta, zone = r["meta"], _zone(r["meta"])
    schluss = r["indicators"]["quote"][0]["close"] if r.get("timestamp") else []
    tage = [_tag(t, zone) for t in r.get("timestamp") or []]
    splits = sorted((_tag(s["date"], zone), int(s["numerator"]), int(s["denominator"]))
                    for s in (r.get("events") or {}).get("splits", {}).values())
    if any(z <= 0 or n <= 0 for _, z, n in splits):
        raise ValueError("Split-Verhältnis")
    punkte, vorlaeufig = [], None
    for i, (t, c) in enumerate(zip(tage, schluss)):
        if c is not None and 0 < c < 1e12:
            punkte.append((t, c))
        elif i == len(tage) - 1 and (meta.get("regularMarketPrice") or 0) > 0 and meta.get("regularMarketTime"):
            mz, regulaer = meta["regularMarketTime"], (meta.get("currentTradingPeriod") or {}).get("regular") or {}
            vorbei = mz >= regulaer.get("end", mz + 1) or regulaer.get("start", 0) > mz
            if _tag(mz, zone) == t and vorbei:
                vorlaeufig = (t, meta["regularMarketPrice"])
    zurueck = []
    for t, c in punkte + ([vorlaeufig] if vorlaeufig else []):
        f = 1.0
        for st, z, n in splits:
            if t < st:
                f *= z / n
        zurueck.append((t, round(c * f, 6)))
    return {"waehrung": meta["currency"], "punkte": zurueck[:len(punkte)], "vorlaeufig": zurueck[len(punkte):][0] if vorlaeufig else None,
            "splits": splits, "namen": [n for n in (meta.get("longName"), meta.get("shortName")) if isinstance(n, str) and n.strip()],
            "boerse": meta.get("exchangeName") if isinstance(meta.get("exchangeName"), str) else None}


@_antwort
def ezb(daten):
    """CSV der EZB (format=csvdata) -> [(waehrung, tag, EUR je Einheit)]; leere und unbrauchbare Werte entfallen."""
    aus = []
    for z in csv.DictReader(io.StringIO(daten.decode("utf-8"))):
        wert = float(z["OBS_VALUE"] or 0)
        if math.isfinite(wert) and wert > 0:
            aus.append((z["CURRENCY"], z["TIME_PERIOD"], 1 / wert))
    if not aus and "TIME_PERIOD" not in daten[:2000].decode("utf-8", "replace"):
        raise ValueError("EZB-Format")
    return aus


@_antwort
def suche(daten):
    """Antwort von /v1/finance/search -> Kandidaten (nur die Felder, die die Stammdaten brauchen)."""
    felder = ("symbol", "quoteType", "exchange", "longname", "shortname", "sector", "industry")
    return [{k: q.get(k) for k in felder} for q in json.loads(daten).get("quotes", []) if q.get("symbol") and not symbol_fehler(q["symbol"])]


def chart_url(symbol, historie, heute):
    """Historie immer bis heute, auch für verkaufte Papiere: Yahoo nennt einen Split nur, wenn sein Tag im Abruf liegt, liefert die
    Kurse davor aber immer splitbereinigt. Endete der Abruf vorher, ließe sich der Split nicht herausrechnen."""
    s = urllib.parse.quote(symbol, safe="")
    if historie:
        von = int(dt.datetime.fromisoformat(HISTORIE_AB + "T00:00:00+00:00").timestamp())
        bis = int(dt.datetime.combine(heute + dt.timedelta(1), dt.time(), dt.timezone.utc).timestamp())
        return f"{YAHOO}/v8/finance/chart/{s}?period1={von}&period2={bis}&interval=1d&events=split"
    return f"{YAHOO}/v8/finance/chart/{s}?range=1mo&interval=1d&events=split"


def suche_url(isin):
    return f"{YAHOO}/v1/finance/search?q={urllib.parse.quote(isin, safe='')}&quotesCount=10&newsCount=0"


def ezb_url(waehrungen, ab):
    return f"{EZB}/service/data/EXR/D.{'+'.join(sorted(waehrungen))}.EUR.SP00.A?startPeriod={ab}&format=csvdata"


# --- Abruf mit Zähler, Abstand und Wiederholung ---

class Abruf:
    """Zählt Yahoo-Abrufe, hält Abstand, wiederholt Störungen nach 2, 5, 15 s; 429 bricht ab. Was die Quelle für dieses Symbol
    ablehnt (404, andere 3xx/4xx, Antwort zu groß), wird nicht wiederholt: Die Grenze gilt für alle Konten zusammen."""

    def __init__(self, netz, schlafen, grenze=MAX_YAHOO):
        self.netz, self.schlafen, self.grenze, self.anzahl = netz, schlafen, grenze, 0

    def yahoo(self, url, wiederholen=True):
        for warte in (0, *WARTEN) if wiederholen else (0,):
            if self.anzahl >= self.grenze:
                raise _Abbruch("grenze")
            if warte:
                self.schlafen(warte)
            elif self.anzahl:
                self.schlafen(ABSTAND)
            self.anzahl += 1
            try:
                return self.netz(url)
            except Abruffehler as e:
                if e.status == 429:
                    raise _Abbruch("429") from None
                if e.status == 404:
                    return None   # Symbolproblem, keine Wiederholung
                if e.status == "zu_gross" or isinstance(e.status, int) and 300 <= e.status < 500 and e.status != 408:
                    raise         # beim nächsten Mal dieselbe Antwort
                fehler = e
        raise fehler


# --- der Lauf ---

def _indizes_zuerst(reihenfolge, plan):
    """Passen nicht alle Symbole in einen Lauf, kämen die Indizes hinter vielen Papieren nie dran. INDEX_ABRUFE Abrufe gehören deshalb
    ihnen: höchstens bis auf einen den gewählten (Standard je Konto), der Rest den übrigen; jeweils zuerst, was in einem Konto noch
    nie, dann, was am längsten nicht geholt wurde. Alle anderen Symbole behalten ihre Reihenfolge.
    Vorgemerkte Historien (nachrangig) zählen nicht mit, ob alles in den Lauf passt. Passt es nicht, kämen auch sie nie dran: haben
    alle Indizes Kurse, geht einer der reservierten Abrufe an die erste von ihnen, nie einer der Papiere mit Bestand."""
    laufend = {p["symbol"] for _, ziele, _, _, _ in plan for p in ziele if not p.get("nachrangig")}
    if len(laufend) <= MAX_YAHOO:
        return reihenfolge
    from lotwise.kurse import indizes
    gewaehlt, zuletzt = set(), {}
    for con, ziele, _, _, _ in plan:
        standard = None
        with contextlib.suppress(Exception):      # ein Konto mit unlesbarer Einstellung hält die übrigen nicht auf
            standard = next((x["isin"] for x in indizes.liste(con) if x["standard"]), None)
        for p in ziele:
            if p["ist_index"]:
                zuletzt[p["symbol"]] = min(zuletzt.get(p["symbol"], "9"), p["zuletzt"] or "")
                if p["isin"].removeprefix(indizes.PRAEFIX) == standard:
                    gewaehlt.add(p["symbol"])
    nach_alter = sorted(zuletzt, key=lambda s: (zuletzt[s], reihenfolge.index(s)))
    vorgemerkt = [s for s in reihenfolge if s not in laufend][:1] if all(zuletzt.values()) else []
    plaetze = INDEX_ABRUFE - len(vorgemerkt)
    vorn = [s for s in nach_alter if s in gewaehlt][:plaetze - 1]
    vorn += [s for s in nach_alter if s not in gewaehlt][:plaetze - len(vorn)] + vorgemerkt
    return vorn + [s for s in reihenfolge if s not in vorn]


def hat_historie(con, papier_id) -> bool:
    """Mindestens zwei Kurse der Quelle: ein einzelner Kurs (z. B. nur heute) ist keine Historie."""
    return con.execute("SELECT count(*) FROM (SELECT 1 FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' LIMIT 2)",
                       (papier_id,)).fetchone()[0] >= 2


def _ziele(con, heute):
    """Yahoo-Papiere mit Bestand oder Abgang in den letzten 7 Tagen, dazu die Vergleichsindizes (zuletzt; bei
    zu vielen Symbolen siehe _indizes_zuerst). Danach, einmalig:
    verkaufte Papiere ohne jeden Kurs (ihre Historie fehlt sonst im Wertverlauf), gespeichert nur bis kurz nach dem letzten
    Abgang (`bis`), höchstens VERKAUFT_VERSUCHE Mal; haben sie Kurse, werden sie nie wieder geholt. Ganz zuletzt, nach den
    Indizes: Papiere, deren Historie einmal neu geholt wird (NEU_HOLEN)."""
    isin = dict(con.execute("SELECT isin, id FROM papier").fetchall())
    mit_bestand = {isin[t["isin"]] for t in ableiten(con, buchen.kein_kurs).tranchen if t["rest"] > 0}
    grenze = (heute - dt.timedelta(ABGANG_TAGE)).isoformat()
    kuerzlich = {r[0] for r in con.execute(f"SELECT papier_id FROM buchung WHERE aktiv = 1 AND datum >= ? AND art IN "
                                           f"({','.join('?' * len(ABGANG))})", (grenze, *ABGANG))}
    # Papiere vor Indizes; ohne jeden Kurs zuerst, dann am längsten nicht abgerufen: reicht die Grenze von MAX_YAHOO Abrufen
    # nicht, kommen die übrigen im nächsten Lauf zuerst dran
    papiere = [dict(r) for r in con.execute("""SELECT p.id, p.isin, p.waehrung, p.symbol, p.ist_index,
                                                      (SELECT max(abgerufen) FROM kurs k WHERE k.papier_id = p.id AND k.quelle = 'yahoo') AS zuletzt
                                               FROM papier p WHERE kursquelle = 'yahoo' AND symbol IS NOT NULL
                                               ORDER BY ist_index, zuletzt IS NOT NULL, zuletzt, id""")]
    # gezielt: Papiere offener Bestands- und Eingangsfragen ohne Historie (Einstand zum Börsenwert braucht den Kurs des Tages);
    # auch mit Bestand wird dann die Historie geholt, höchstens VERKAUFT_VERSUCHE Mal
    gezielt = {r[0] for r in con.execute("""SELECT DISTINCT papier_id FROM pruefpunkt WHERE status = 'offen' AND papier_id IS NOT NULL
                                            AND art IN ('eingang_ohne_beleg', 'bestand_abweichung')""")}
    versuche = {int(k): v for k, v in (db.einstellung(con, VERSUCHE, None) or {}).items()}
    aus = [{**p, "gezielt": True} if p["id"] in gezielt and versuche.get(p["id"], 0) < VERKAUFT_VERSUCHE and not hat_historie(con, p["id"])
           else p for p in papiere if not p["ist_index"] and p["id"] in mit_bestand | kuerzlich]
    letzter_abgang = lambda pid: con.execute(f"""SELECT max(datum) FROM buchung WHERE aktiv = 1 AND papier_id = ?
                                                 AND art IN ({','.join('?' * len(ABGANG))})""", (pid, *ABGANG)).fetchone()[0]
    nach_verkauf = lambda tag: {"verkauft": True, "bis": dt.date.fromisoformat(tag) + dt.timedelta(VERKAUFT_NACH_TAGE)}
    for p in papiere:
        if p["ist_index"] or p["id"] in mit_bestand | kuerzlich or versuche.get(p["id"], 0) >= VERKAUFT_VERSUCHE:
            continue
        if p["id"] in gezielt and not hat_historie(con, p["id"]):
            aus.append({**p, "verkauft": True, "bis": heute})   # gezielt bis heute, gleiche Grenzen und Versuche
            continue
        if con.execute("SELECT 1 FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' LIMIT 1", (p["id"],)).fetchone():
            continue
        letzter = letzter_abgang(p["id"])
        if letzter is None:
            continue                       # nie gehalten (z. B. nur angelegt): nichts nachzuholen
        aus.append({**p, **nach_verkauf(letzter)})
    aus += [p for p in papiere if p["ist_index"]]
    neu, dabei = vorgemerkt(con), {p["id"] for p in aus}
    # Nach VERKAUFT_VERSUCHE vergeblichen Versuchen steht nur noch da, wessen Währung offen ist (_vermerken): Dort genügt der letzte Monat, bis sie passt
    wie = lambda p: {"wartet": True} if neu[p["id"]] >= VERKAUFT_VERSUCHE and _waehrung_offen(con, p["id"]) else {"neu_holen": True}      # noqa: E731
    aus = [{**p, **wie(p)} if p["id"] in neu else p for p in aus]
    for p in sorted(papiere, key=lambda p: (neu.get(p["id"], 0), p["id"])):
        if p["id"] in neu and p["id"] not in dabei and not p["ist_index"] and (letzter := letzter_abgang(p["id"])):
            aus.append({**p, **nach_verkauf(letzter), **wie(p), "nachrangig": True})
    return aus, mit_bestand


def historie_neu_holen(c):
    """Einmaliger Schritt der Neuprüfung: Historien verkaufter Papiere können kurz nach dem Verkauf enden; einen späteren Split
    nannte die Quelle dann nicht, die Kurse sind um sein Verhältnis falsch. Alle ganz verkauften Papiere mit gespeicherten
    Kursen und alle, deren Historie schon einmal so geholt wurde (VERSUCHE, auch wenn sie heute wieder im Bestand sind), vormerken;
    die Kursläufe holen sie nach und nach (_ziele) und ändern nur, was ein Split erklärt (_historie_berichtigen)."""
    mit_bestand = {t["isin"] for t in ableiten(c, buchen.kein_kurs).tranchen if t["rest"] > 0}
    versucht = {int(k) for k in db.einstellung(c, VERSUCHE, None) or {}}
    ids = [pid for pid, isin in c.execute(f"""SELECT p.id, p.isin FROM papier p WHERE p.kursquelle = 'yahoo' AND p.symbol IS NOT NULL
               AND p.ist_index = 0 AND EXISTS (SELECT 1 FROM kurs k WHERE k.papier_id = p.id AND k.quelle = 'yahoo')
               AND EXISTS (SELECT 1 FROM buchung b WHERE b.papier_id = p.id AND b.aktiv = 1 AND b.art IN ({','.join('?' * len(ABGANG))}))
               ORDER BY p.id""", ABGANG).fetchall() if isin not in mit_bestand or pid in versucht]
    neu_holen_vormerken(c, ids)


def vorgemerkt(c) -> dict:
    """{Papier: Versuche}, ohne Einträge, zu denen es kein Papier gibt."""
    papiere = {i for (i,) in c.execute("SELECT id FROM papier")}
    return {int(k): v for k, v in (db.einstellung(c, NEU_HOLEN, None) or {}).items() if k.isdecimal() and int(k) in papiere}


def neu_holen_vormerken(c, ids):
    """Der nächste Kurslauf holt für diese Papiere die ganze Historie; was schon gespeichert ist, bleibt (_papier_speichern)."""
    if ids:
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (NEU_HOLEN, json.dumps(vorgemerkt(c) | dict.fromkeys(ids, 0))))


def nach_dem_einspielen(c):
    """Ein Gesamtexport enthält die Vormerkungen nicht. Nach der Rücknahme einer Währungsantwort fehlen aber Kurse, und welche Papiere das trifft,
    sagen nur die Fragen dazu: Jedes davon holt einmal die ganze Historie."""
    neu_holen_vormerken(c, [i for (i,) in c.execute("""SELECT DISTINCT papier_id FROM pruefpunkt q WHERE unterart = 'waehrungswechsel' AND papier_id IS NOT NULL
                                                       AND EXISTS (SELECT 1 FROM kurs k WHERE k.papier_id = q.papier_id AND k.quelle = 'yahoo')""")])


def _vermerken(c, p, ch, gespeichert, neu):
    """Was der Abruf für die Vormerkung in neu ({Papier: Versuche}) heißt."""
    pid = p["id"]
    if gespeichert and p.get("wartet"):
        neu[pid] = 0                          # die Währung passt wieder: Der nächste Lauf holt die ganze Historie
    elif gespeichert:
        neu.pop(pid, None)
    elif ch not in ("ausgelassen", "netz"):
        neu[pid] = neu.get(pid, 0) + 1        # rückt damit nach hinten (_ziele)
        if neu[pid] >= VERKAUFT_VERSUCHE and not _waehrung_offen(c, pid):
            del neu[pid]                      # aussichtslos (Symbol unbekannt, andere Währung, fremdes Papier)


def _waehrung_offen(c, pid) -> bool:
    """Fragt Lotwise gerade nach der Währung der Kurse? So lange bleibt die Vormerkung bestehen."""
    return c.execute("SELECT 1 FROM pruefpunkt WHERE papier_id = ? AND unterart = 'waehrungswechsel' AND status = 'offen'", (pid,)).fetchone() is not None


def _devisen_bedarf(con):
    """(Währungen, Startdatum der Anfrage, Felder mit falschen Währungen): die der Papiere und der sichtbaren Bankkonten. Üblich ab EZB_RUECKBLICK Tagen vor dem
    letzten Stand; weiter zurück nur, was noch nie angefragt ist: eine neue Währung ganz, ein Bankkonto ab seinem ersten Umsatz
    ohne Eurobetrag. Falsche Währungen fehlen in der Anfrage: Sie steht für alle Konten in einer Adresse."""
    papiere = {"GBP" if w == PENCE else w for (w,) in con.execute("SELECT DISTINCT waehrung FROM papier")} - {"EUR"}
    konten = {w for (w,) in con.execute("SELECT DISTINCT waehrung FROM bankkonto WHERE umfang = 'alle'")} - {"EUR"}
    falsch = [feld for feld, w in (("bankkonto.waehrung", konten), ("papier.waehrung", papiere)) if not all(map(gueltig, w))]
    papiere, konten = set(filter(gueltig, papiere)), set(filter(gueltig, konten))
    letzt = con.execute("SELECT max(datum) FROM devisenkurs WHERE quelle = 'ezb'").fetchone()[0]
    starts = [(dt.date.fromisoformat(letzt) - dt.timedelta(EZB_RUECKBLICK)).isoformat() if letzt else HISTORIE_AB]
    angefragt = db.einstellung(con, EZB_AB, None) or {}
    for w in sorted(papiere | konten):
        bekannt = angefragt.get(w) or con.execute("SELECT min(datum) FROM devisenkurs WHERE waehrung = ? AND quelle = 'ezb'", (w,)).fetchone()[0]
        if w in papiere and bekannt is None:
            starts.append(HISTORIE_AB)
        tag = w in konten and con.execute("SELECT min(buchungstag) FROM kontobewegung WHERE waehrung = ? AND betrag_ct IS NULL", (w,)).fetchone()[0]
        if tag:
            ab = max((dt.date.fromisoformat(tag) - dt.timedelta(EZB_RUECKBLICK)).isoformat(), EZB_BEGINN)
            if bekannt is None or ab < bekannt:
                starts.append(ab)
    return papiere | konten, min(starts), falsch


def _devisen_holen(netz, bedarf):
    """bedarf {Konto: (Währungen, ab)} -> ({Konto: (Kurse, None | netz | format, ab)}, Zahl der Anfragen). Eine Anfrage für alle; scheitert
    sie, holt jedes Konto seine eigene: Die vielen Währungen oder die lange Historie eines Kontos (Antwort zu groß) treffen nur dieses.
    Nicht nach HTTP 429: Die EZB hat genug."""
    abgelehnt = False

    def hole(waehrungen, ab):
        nonlocal abgelehnt
        try:
            return ezb(netz(ezb_url(waehrungen, ab))), None, ab
        except Abruffehler as e:
            abgelehnt = e.status == 429
            return [], "netz", ab
        except ValueError:
            return [], "format", ab
    if not bedarf:
        return {}, 0
    erg = hole(set().union(*(w for w, _ in bedarf.values())), min(ab for _, ab in bedarf.values()))
    if erg[1] is None or len(set(bedarf.values())) == 1:
        return dict.fromkeys(bedarf, erg), 1
    je, anfragen = {}, 1
    for b in dict.fromkeys(bedarf.values()):
        if abgelehnt:
            je[b] = [], "netz", b[1]
        else:
            je[b] = hole(*b)
            anfragen += 1
    return {k: je[b] for k, b in bedarf.items()}, anfragen


def lauf(con, netz=holen, *, schlafen=time.sleep, heute=None, schreiben=db.schreibe):
    """Kurslauf für eine Datenbank; siehe lauf_alle."""
    return lauf_alle([con], netz, schlafen=schlafen, heute=heute, schreiben=schreiben)[0]


def lauf_alle(cons, netz=holen, *, schlafen=time.sleep, heute=None, schreiben=db.schreibe, namen=None):
    """Ein Kurslauf über mehrere Datenbanken (je Konto eine): Symbole und Währungen aller Verbindungen sammeln,
    jedes Symbol und die EZB nur EINMAL holen (die Grenze von 40 Yahoo-Abrufen gilt für alle zusammen), dann je Datenbank in
    EINER Transaktion speichern, prüfen, Marktwerte festschreiben und die Zeile in `lauf` schreiben. Geholt wird ohne
    Schreibsperre; `schreiben(con, fn)` darf eine Sperre um db.schreibe legen. Gibt je Verbindung die Zusammenfassung (Anzahlen).
    namen: Nummern der Konten in der Reihenfolge von cons, nur für das Log.
    Lässt sich eine Datenbank nicht lesen oder schreiben, trifft das nur sie: ihr Ergebnis ist `fehler`."""
    heute = heute or dt.date.today()
    start = dt.datetime.now().isoformat(timespec="seconds")
    abruf = Abruf(netz, schlafen)
    plan, ausfall, falsch = [], {}, {}
    name = dict(zip(map(id, cons), namen or ()))

    def vormerken(con):
        ziele, mit_bestand = _ziele(con, heute)
        waehrungen, ab, felder = _devisen_bedarf(con)
        if felder:
            falsch[id(con)] = felder
            for feld in felder:
                log.warning("kurse waehrung uebersprungen konto=%s feld=%s", name.get(id(con)), feld)
        for p in ziele:
            p["historie"] = not p.get("wartet") and bool(p.get("verkauft") or p.get("gezielt") or p.get("neu_holen") or not con.execute("SELECT 1 FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' LIMIT 1",
                                                                 (p["id"],)).fetchone())
        plan.append((con, ziele, mit_bestand, waehrungen, ab))

    def ausgefallen(con, e):
        log.error("kurse konto ausgefallen konto=%s klasse=%s", name.get(id(con)), type(e).__name__)
        ausfall[id(con)] = {"abrufe_yahoo": abruf.anzahl, "abrufe_ezb": 0, "papiere": 0, "fehlgeschlagen": 0, "ausgelassen": 0,
                            "abgebrochen": None, "ergebnis": "fehler"}
        with contextlib.suppress(Exception):      # im Status des Kontos zeigen, wenn sich wenigstens das schreiben lässt
            con.execute("INSERT INTO lauf(aufgabe, start, ende, ergebnis) VALUES ('kurse_tag', ?, ?, 'fehler')",
                        (start, dt.datetime.now().isoformat(timespec="seconds")))
    for con in cons:
        try:
            vormerken(con)
        except Exception as e:
            ausgefallen(con, e)

    devisen_je, abrufe_ezb = _devisen_holen(netz, {id(con): (frozenset(w), ab) for con, _, _, w, ab in plan if w})

    symbole = {}   # Symbol -> braucht Historie; Reihenfolge wie in den Verbindungen, Vorgemerktes (neu_holen) zuletzt
    for _, ziele, _, _, _ in plan:
        for p in ziele:
            symbole[p["symbol"]] = symbole.get(p["symbol"], False) or p["historie"]
    # über alle Konten: Papiere mit Bestand, einmalige Historien verkaufter Papiere, Indizes, Vorgemerktes
    reihenfolge = sorted(symbole, key=lambda s: min((p.get("nachrangig", False), p["ist_index"], p.get("verkauft", False), i)
                                                    for _, z, _, _, _ in plan for i, p in enumerate(z) if p["symbol"] == s))
    reihenfolge = _indizes_zuerst(reihenfolge, plan)
    ergebnis, abgebrochen = {}, None
    for s in reihenfolge:
        if abgebrochen is not None:
            ergebnis[s] = "ausgelassen"
            continue
        try:
            daten = abruf.yahoo(chart_url(s, symbole[s], heute))
        except _Abbruch as e:
            abgebrochen = str(e)
            ergebnis[s] = "ausgelassen"
            continue
        except Abruffehler:
            ergebnis[s] = "netz"
            continue
        if daten is None:
            ergebnis[s] = "404"
            continue
        try:
            ergebnis[s] = chart(daten)
        except ValueError:
            ergebnis[s] = "format"

    fertig = {}
    for con, ziele, mit_bestand, waehrungen, _ in plan:
        r = [ergebnis[p["symbol"]] for p in ziele if not (p.get("nachrangig") and ergebnis[p["symbol"]] == "ausgelassen")]
        devisen, ezb_stand, ezb_ab = devisen_je.get(id(con), ([], None, None))
        erg = {"abrufe_yahoo": abruf.anzahl, "abrufe_ezb": abrufe_ezb, "papiere": 0,
               "fehlgeschlagen": sum(x in ("netz", "404", "format") for x in r) + (1 if waehrungen and ezb_stand else 0),
               "ausgelassen": r.count("ausgelassen"), "abgebrochen": None if abgebrochen == "grenze" else abgebrochen,
               **({"waehrung_ungueltig": falsch[id(con)]} if id(con) in falsch else {})}
        formatfehler = r.count("format") + (1 if waehrungen and ezb_stand == "format" else 0)
        abgelehnt = abgebrochen == "429" and not any(isinstance(x, dict) for x in r)      # kein einziger Kurs kam an
        fehler = formatfehler or (ziele and abgelehnt) or (r and r.count("netz") == len(r))

        from lotwise.einlesen import bewegungen

        def speichern(c, ziele=ziele, mit_bestand=mit_bestand, waehrungen=waehrungen, erg=erg, fehler=fehler,
                      devisen=devisen, ezb_stand=ezb_stand, ezb_ab=ezb_ab):
            c.executemany("INSERT OR REPLACE INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES (?,?,?, 'ezb')",
                          [d for d in devisen if d[0] in waehrungen])
            if waehrungen and ezb_stand is None:
                angefragt = db.einstellung(c, EZB_AB, None) or {}
                neu = {**angefragt, **{w: min(ezb_ab, angefragt.get(w) or ezb_ab) for w in waehrungen}}
                if neu != angefragt:
                    c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (EZB_AB, json.dumps(neu)))
                bewegungen.eurobetraege_nachfuellen(c)
            fehler = _ziele_speichern(c, ziele, ergebnis, erg, heute) or fehler
            _keine_kurse(c, ziele, mit_bestand)
            buchen.marktwert_festschreiben(c, reihen.kurs_eur(c))
            erg["ergebnis"] = "fehler" if fehler else \
                "warnung" if erg["fehlgeschlagen"] or erg["abgebrochen"] or erg["ausgelassen"] or "waehrung_ungueltig" in erg else "ok"
            c.execute("INSERT INTO lauf(aufgabe, start, ende, ergebnis, meldung) VALUES ('kurse_tag', ?, ?, ?, ?)",
                      (start, dt.datetime.now().isoformat(timespec="seconds"), erg["ergebnis"],
                       json.dumps({k: v for k, v in erg.items() if k != "ergebnis"})))
        try:
            schreiben(con, speichern)
            fertig[id(con)] = erg
        except Exception as e:
            ausgefallen(con, e)
    if abgebrochen != "429":                       # die Quelle hat genug: heute nichts weiter fragen
        from lotwise.kurse import nachziehen
        for konto, anzahl in nachziehen.nachziehen(cons, netz, schlafen, schreiben, name, heute).items():
            if konto in fertig:
                fertig[konto]["papiere"] += anzahl
    return [ausfall.get(id(con)) or fertig[id(con)] for con in cons]


def _ziele_speichern(c, ziele, ergebnis, erg, heute) -> bool:
    """Kurse der Ziele speichern und Versuche zählen; zählt in erg mit und gibt, ob sich etwas nicht speichern ließ."""
    fehler = False
    versuche = {int(k): v for k, v in (db.einstellung(c, VERSUCHE, None) or {}).items()}
    neu = vorgemerkt(c)
    for p in ziele:
        ch = ergebnis[p["symbol"]]
        gespeichert = False
        try:      # je Papier ein Sicherungspunkt: scheitert eines, bleiben die übrigen
            gespeichert = isinstance(ch, dict) and db.schreibe(c, lambda c, p=p, ch=ch: _papier_speichern(c, p, ch, heute))
            erg["papiere"] += bool(gespeichert)
        except sqlite3.OperationalError:       # Datenträger voll, Datei gesperrt: trifft das ganze Konto
            raise
        except Exception as e:
            log.error("kurse papier nicht gespeichert klasse=%s", type(e).__name__)
            erg["fehlgeschlagen"] += 1
            fehler = True
        if p.get("neu_holen") or p.get("wartet"):
            _vermerken(c, p, ch, gespeichert, neu)
            continue
        if (p.get("verkauft") or p.get("gezielt")) and ch != "ausgelassen":   # ein Versuch, gleich ob mit Kursen oder nicht
            versuche[p["id"]] = versuche.get(p["id"], 0) + 1
    if any(p.get("verkauft") or p.get("gezielt") for p in ziele):
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)",
                  (VERSUCHE, json.dumps({str(k): v for k, v in versuche.items()})))
    if {str(k): v for k, v in neu.items()} != (db.einstellung(c, NEU_HOLEN, None) or {}):
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (NEU_HOLEN, json.dumps(neu)))
    return fehler


def nachtragen(c, ids, kurse, heute) -> int:
    """Kurse {Symbol: Antwort} zu Papieren, deren Symbol dieser Lauf eben erst gefunden hat (nachziehen). Gibt, wie viele Papiere jetzt Kurse haben."""
    erg = {"papiere": 0, "fehlgeschlagen": 0}
    if ziele := [p for p in _ziele(c, heute)[0] if p["id"] in ids and p["symbol"] in kurse]:
        _ziele_speichern(c, ziele, kurse, erg, heute)
        buchen.marktwert_festschreiben(c, reihen.kurs_eur(c))
    return erg["papiere"]


def _pruefpunkt(c, art, unterart, schluessel, papier_id, text, daten=None):
    c.execute("""INSERT OR IGNORE INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES (?,?,?,?,?,?)""",
              (art, unterart, schluessel, papier_id, text, None if daten is None else json.dumps(daten)))


def _papier_speichern(c, p, ch, heute):
    from lotwise.einlesen import pruefliste
    pid, abgerufen = p["id"], dt.datetime.now().isoformat(timespec="seconds")     # Zeit des Speicherns: nie vor der Antwort, die gilt (festlegung.zurueck)
    ch = {**ch, "waehrung": festlegung.gemeinte_waehrung(c, pid, ch["waehrung"])}
    waehrung = c.execute("SELECT waehrung FROM papier WHERE id = ?", (pid,)).fetchone()[0]      # von jetzt: Während des Abrufs kann sich die Antwort geändert haben
    if not notierung(ch["waehrung"]) or not regeln.gleiche_waehrung(ch["waehrung"], waehrung):   # Währung gewechselt: nicht übernehmen, prüfen
        if p.get("ist_index"):
            return False                   # Vergleichsindex: keine Prüffrage, die Kurse bleiben stehen
        _pruefpunkt(c, "kurs_unplausibel", "waehrungswechsel", f"kurs_unplausibel:waehrungswechsel:{pid}:{ch['waehrung']}", pid,
                    "Yahoo meldet eine andere Währung; neue Kurse werden nicht übernommen.",
                    {**({"tag": ch["punkte"][-1][0], "kurs": ch["punkte"][-1][1]} if ch["punkte"] else {}), "waehrung": ch["waehrung"]})
        return False
    if not herkunft.dasselbe_papier(c, p, ch, heute):      # vor dem Kürzen und Berichtigen: mit allen gelieferten Tagen
        return False
    if p.get("verkauft") and p["bis"] < heute:      # nur der Zeitraum mit Bestand; die Splits danach sind in den Kursen schon verrechnet
        bis = p["bis"].isoformat()
        ch = {**ch, "punkte": [x for x in ch["punkte"] if x[0] <= bis], "vorlaeufig": None}
    berichtigt = p.get("neu_holen") and _historie_berichtigen(c, pid, ch)
    vorhanden = dict(c.execute("SELECT datum, status FROM kurs WHERE papier_id = ? AND quelle = 'yahoo'", (pid,)).fetchall())
    neu = [(t, k, "ok") for t, k in ch["punkte"]] + ([(*ch["vorlaeufig"], "vorlaeufig")] if ch["vorlaeufig"] else [])
    for t, k, status in neu:
        if t in vorhanden and vorhanden[t] != "vorlaeufig":
            continue   # eingefroren: ein gespeicherter Kurs ändert sich nie mehr
        if t in vorhanden and status == "vorlaeufig":
            c.execute("UPDATE kurs SET kurs = ?, roh = ?, abgerufen = ? WHERE papier_id = ? AND datum = ? AND quelle = 'yahoo'",
                      (k, k, abgerufen, pid, t))
            continue
        c.execute("""INSERT OR REPLACE INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, symbol, abgerufen)
                     VALUES (?,?, 'yahoo', ?,?,?,?,?,?)""", (pid, t, k, k, ch["waehrung"], status, p["symbol"], abgerufen))
    gebucht = [r[0] for r in c.execute("SELECT datum FROM buchung WHERE papier_id = ? AND art = 'split' AND aktiv = 1", (pid,))]
    erste = c.execute("SELECT min(datum) FROM buchung WHERE papier_id = ?", (pid,)).fetchone()[0]
    for t, z, n in ch["splits"]:
        if not erste or t < erste:
            # Die ganze Historie kommt nur einmal, ein älterer Kauf vielleicht noch: vermerkt, und mit einem Bestand an diesem Tag wird
            # daraus eine offene Frage (splits.nachbewerten)
            if not (p.get("ist_index") or regeln.unechter_split(z, n) or splits.schon_gefragt(c, pid, t, z, n)):
                _pruefpunkt(c, "kapitalmassnahme", "split", f"kapitalmassnahme:split:{pid}:{t}", pid,
                            f"Yahoo meldet einen Split {z}:{n}; Split buchen?", {"datum": t, "z": z, "n": n})
                pruefliste.erledigen(c, c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ?", (f"kapitalmassnahme:split:{pid}:{t}",)).fetchone()[0],
                                     splits.GEGENSTANDSLOS)
            continue
        if p.get("verkauft"):
            if splits.gegenstandslos(c, pid, t):
                continue                   # Historie eines verkauften Papiers: kein Split für eine Zeit ohne Bestand
        if regeln.unechter_split(z, n):
            _pruefpunkt(c, "kapitalmassnahme", "unechter_split", f"kapitalmassnahme:unechter_split:{pid}:{t}", pid,
                        f"Yahoo meldet {z}:{n} – vermutlich Abspaltung oder Aktiendividende, kein Split.",
                        {"datum": t, "z": z, "n": n})
        elif not regeln.split_nah(t, gebucht) and not splits.schon_gefragt(c, pid, t, z, n):
            _pruefpunkt(c, "kapitalmassnahme", "split", f"kapitalmassnahme:split:{pid}:{t}", pid,
                        f"Yahoo meldet einen Split {z}:{n}; Split buchen?", {"datum": t, "z": z, "n": n})
    _bewerten(c, pid, gebucht + [t for t, _, _ in ch["splits"]], heute, fragen=not p.get("ist_index"))
    if berichtigt:                             # Antworten „Bankkurse nehmen“ gelten weiter, jetzt mit den richtigen Kursen
        from lotwise.abgleich import bank
        bank.faktor_je_zeitraum(c, pid, [])
    return True


def _historie_berichtigen(c, pid, ch) -> bool:
    """Neu geholte Historie: gespeicherte Kurse, die genau um einen (oder mehrere) gemeldete spätere Splits zu niedrig oder zu hoch
    sind, durch die neuen ersetzen; alle anderen bleiben eingefroren. Ein Tag, den die Quelle nicht mehr nennt, folgt dem Tag
    davor. Handkurse und vom Nutzer entschiedene Kurse bleiben. Ein Faktor zur Bank beruhte auf den falschen Kursen: er entfällt und
    wird bei Bedarf neu erkannt. Wiederholbar. True, wenn sich etwas geändert hat."""
    neu, geaendert, zuletzt = dict(ch["punkte"]), [], 1.0
    for t, alt, grund in c.execute("""SELECT datum, coalesce(roh, kurs), grund FROM kurs WHERE papier_id = ? AND quelle = 'yahoo'
                                      AND upper(waehrung) = upper(?) ORDER BY datum""", (pid, ch["waehrung"])).fetchall():
        if t in neu:
            zuletzt = regeln.split_faktor(neu[t] / alt, t, ch["splits"])
        if zuletzt != 1.0 and grund != "pruefliste":
            geaendert.append((neu.get(t, round(alt * zuletzt, 6)), pid, t))
    if not geaendert:
        return False
    c.executemany("""UPDATE kurs SET kurs = ?1, roh = ?1, status = 'ok', grund = NULL
                     WHERE papier_id = ?2 AND datum = ?3 AND quelle = 'yahoo'""", geaendert)
    from lotwise.abgleich import bank
    karte = db.einstellung(c, bank.FAKTOR, None) or {}
    if karte.pop(str(pid), None) is not None:
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (bank.FAKTOR, json.dumps(karte)))
    c.execute("UPDATE abgleich SET kursabweichung = NULL WHERE papier_id = ?", (pid,))
    return True


def neu_bewerten(c, pid, heute):
    """Nach einer Festlegung des Nutzers: dieselben Regeln noch einmal über die gespeicherten Kurse, ohne neue Fragen."""
    gebucht = [r[0] for r in c.execute("SELECT datum FROM buchung WHERE papier_id = ? AND art = 'split' AND aktiv = 1", (pid,))]
    _bewerten(c, pid, gebucht, heute, fragen=False)


def _bewerten(c, pid, splits, heute, fragen=True):
    """Regeln über die ganze gespeicherte Reihe; ändert nur Status und verwendeten Kurs, nie den Rohwert
    (fehlt er, ist der bisherige Kurs der Rohwert; sonst ließe sich eine Umrechnung nicht zurücknehmen).
    Zeilen mit grund 'pruefliste' hat der Nutzer entschieden; sie bleiben, wie sie sind."""
    zeilen = c.execute("SELECT datum, coalesce(roh, kurs), status, kurs, grund FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' "
                       "ORDER BY datum", (pid,)).fetchall()
    melden_ab = (heute - dt.timedelta(MELDEN_TAGE)).isoformat()
    stufen = festlegung.einheiten(c, pid)            # Einheit ab einem Tag, vom Nutzer festgelegt: der Sprung dort ist geklärt
    ergebnis, meldungen = regeln.pruefe([(z[0], z[1] * festlegung.faktor(stufen, z[0])) for z in zeilen], [*splits, *(ab for ab, _ in stufen)], melden_ab)
    if any(f != 1 for _, f in stufen):
        ergebnis = [(t, "korrigiert" if status == "ok" and festlegung.faktor(stufen, t) != 1 else status, round(kurs, 10)) for t, status, kurs in ergebnis]
    for z, (t, status, kurs) in zip(zeilen, ergebnis):
        if z[4] in ("pruefliste", "faktor_bank"):     # vom Nutzer entschieden bzw. auf Bankniveau gesetzt (abgleich.bank)
            continue
        if z[2] == "vorlaeufig" and status == "ok":
            status = "vorlaeufig"
        if (status, kurs) != (z[2], z[3]):
            c.execute("UPDATE kurs SET roh = coalesce(roh, kurs), status = ?, kurs = ? WHERE papier_id = ? AND datum = ? AND quelle = 'yahoo'", (status, kurs, pid, t))
    for m in meldungen if fragen else ():    # Vergleichsindizes: nur Status, keine Prüffragen
        if m["unterart"] == "split_verdacht":
            frueher = [json.loads(d)["tag"] for (d,) in c.execute(
                "SELECT daten FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND unterart = 'split_verdacht' AND papier_id = ?", (pid,))]
            if any(abs((dt.date.fromisoformat(m["tag"]) - dt.date.fromisoformat(f)).days) < SPLIT_FRAGE_ABSTAND for f in frueher):
                continue
        _pruefpunkt(c, m["art"], m["unterart"], f"{m['art']}:{m['unterart']}:{pid}:{m['tag']}", pid, m["text"], {"tag": m["tag"]})


def _keine_kurse(c, ziele, mit_bestand):
    """Prüfpunkt, wenn ein gehaltenes Papier seit etwa 10 Handelstagen keinen Kurs hat, andere aber schon."""
    letzte = {pid: t for pid, t in c.execute("SELECT papier_id, max(datum) FROM kurs WHERE quelle = 'yahoo' AND status IN "
                                             "('ok','korrigiert','vorlaeufig') GROUP BY papier_id")}
    ref = max((letzte[p["id"]] for p in ziele if p["id"] in letzte), default=None)
    for p in ziele:
        if p["id"] in mit_bestand and ref and (p["id"] not in letzte or
                                               (dt.date.fromisoformat(ref) - dt.date.fromisoformat(letzte[p["id"]])).days > KEINE_KURSE_TAGE):
            _pruefpunkt(c, "kurs_unplausibel", "keine_kurse", f"kurs_unplausibel:keine_kurse:{p['id']}:{letzte.get(p['id'])}", p["id"],
                        "Keine Kurse mehr: Symbol prüfen oder Kurs von Hand eintragen.")

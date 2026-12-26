"""Tranchen aus Buchungen ableiten. Liest nur, schreibt nie."""
import bisect
import datetime as dt
import math
from collections import defaultdict
from dataclasses import dataclass, field
from fractions import Fraction

from lotwise import db, lesestand
from lotwise.kern.regeln import FELDER
from lotwise.zahlen import euro, rund_ct, rund_e6, stueck

ZUGANG = ("kauf", "einlieferung", "wahldividende", "bezug", "abspaltung")
ABGANG = ("verkauf", "rueckgabe", "rueckzahlung", "knockout", "auslieferung")
ERTRAG = ("dividende", "ausschuettung", "kupon", "kapitalrueckzahlung", "bezugsrecht", "sachdividende",
          "vorabpauschale", "thesaurierung")
KONTO = ("gebuehr", "steuer")
STEUERARTEN = ("vorabpauschale", "thesaurierung", "steuer")   # ohne genanntes Brutto: kein Ertrag (0), das Netto ist allein Steuer
FOLGEN = ("fifo", "lifo", "anteilig")
STAUB_E6 = 100             # Rest oder Fehlmenge bis 0,0001 Stück (Stückelung am Abgangstag, je Papier) gilt als 0;
                           # die Bank druckt höchstens 4 Nachkommastellen
TOLERANZ_SATZ_CT = 5      # brutto, Gebühren, Steuern, netto dürfen so weit auseinander liegen
NACHLAUF_TAGE = 400        # Ertrag nach vollständigem Verkauf
MIT_EX_TAG = ("dividende", "ausschuettung", "kupon")   # ohne Ex-Tag zählt der Zahltag, mit Hinweis
KEIN_KORRIGIERT = ("beleg_verknuepft", "ersetzt_durch")
FESTGESCHRIEBEN = "Marktwert festgeschrieben"          # Grund beim Festschreiben, keine Angabe des Nutzers
STEUER_OHNE_ERTRAG = "Steuer ohne Ertrag: vor Steuern zählt 0"   # Gründe der Neuprüfung, ebenso
DEVISENKURS_RICHTUNG = "Devisenkurs als Fremdwährung je Euro"
ANLEIHEKURS = "Anleihekurs in Prozent vom Nennwert"
NEUPRUEFUNG = (STEUER_OHNE_ERTRAG, DEVISENKURS_RICHTUNG, ANLEIHEKURS)
# Felder, die ein Beleg liefert; Verknüpfen setzt sie, Lösen holt sie zurück
BELEGFELDER = ("art", "herkunft", "papier_id", "datum", "zeit", "ex_tag", "stueck_e6", "kurs", "kurs_waehrung", "devisenkurs",
               "brutto_ct", "stueckzinsen_ct", "gebuehren_ct", "steuern_ct", "netto_ct", "einstand_quelle", "einheit", "betrag_fw_brutto",
               "betrag_fw_netto", "waehrung_fw", "fx_quelle", "verh_z", "verh_n", "gegen_papier_id")
API_NAME = {spalte: api for api, (spalte, _, _) in FELDER.items()}
UEBERTRAG_TAGE = 30        # Aus- und Einlieferung eines Übertrags: die Banken buchen selten am selben Tag
LOS = 10**9                # Kennung des k-ten übertragenen Kaufs einer Einlieferung: Buchung + k * LOS (der erste: die Buchung selbst)
PREIS_GLEICH_CT = 100      # bis hier gilt ein von Hand eingetragener Kaufpreis als derselbe wie im alten Depot (gerundet abgeschrieben)
RANG = {"zu": 0, "kauf": 1, "er": 2, "ab": 3}


@dataclass
class Ergebnis:
    tranchen: list                                   # Form wie in GET /api/depot, Euro und Stück als Zahl
    konto: list                                      # [{depot, jahr, <unterart>: euro}]
    ohne_papier: list                                # dieselben Buchungen einzeln: [{buchung_id, depot, datum, unterart, betrag}]
    hinweise: list                                   # [{art, text, buchung_id}]
    ueberverkauf: dict = field(default_factory=dict)  # buchung_id -> fehlende Millionstel (Stückelung am Buchungstag)
    folge: str = "fifo"
    uebertraege: list = field(default_factory=list)  # Einlieferungen aus einem eigenen Depot, siehe _einliefern


def verteile(betrag_ct, gewichte) -> list[int]:
    """Betrag exakt nach Gewichten aufteilen: Restcent an die größten Nachkommareste, bei Gleichstand an den
    kleineren Index (Aufrufer reichen Tranchen nach ID sortiert). Vorzeichen bleibt; Summe immer exakt."""
    s = sum(gewichte)
    if s == 0:
        if betrag_ct:
            raise ValueError("Betrag ohne Gewichte")
        return [0] * len(gewichte)
    if type(betrag_ct) is int:                 # häufig und ohne Rechnung klar: nichts zu verteilen oder alles an einen
        if not betrag_ct:
            return [0] * len(gewichte)
        if len(gewichte) == 1:
            return [betrag_ct]
    b = abs(betrag_ct)
    ganz = _ganz(gewichte) if isinstance(b, int) else None
    if ganz is not None:
        # dieselbe Rechnung in ganzen Zahlen (Gewichte mit dem gemeinsamen Nenner erweitert, Verhältnisse gleich): Anteil
        # b*g/s abgerundet, Restcent nach dem größten Rest b*g mod s, bei Gleichstand der kleinere Index; ohne Bruchrechnung
        w, n = ganz, sum(ganz)
        teile = [b * x // n for x in w]
        if fehlt := b - sum(teile):
            rest = [b * x - t * n for x, t in zip(w, teile)]
            for i in sorted(range(len(w)), key=lambda i: (-rest[i], i))[:fehlt]:
                teile[i] += 1
        return [-t for t in teile] if betrag_ct < 0 else teile
    q = [Fraction(b * g, s) for g in gewichte]
    teile = [int(x) for x in q]
    for i in sorted(range(len(q)), key=lambda i: (teile[i] - q[i], i))[:b - sum(teile)]:
        teile[i] += 1
    return [-t for t in teile] if betrag_ct < 0 else teile


def _ganz(gewichte):
    """Gewichte (ganze Zahlen oder Brüche, keines negativ, Summe > 0) mit dem gemeinsamen Nenner erweitert als ganze Zahlen;
    sonst None (dann rechnet verteile mit Brüchen wie bisher)."""
    if set(map(type, gewichte)) == {int}:      # schon ganze Zahlen
        return gewichte if min(gewichte) >= 0 and sum(gewichte) > 0 else None
    try:
        nenner = math.lcm(*(g.denominator for g in gewichte))
        w = [g.numerator * (nenner // g.denominator) for g in gewichte]
    except (AttributeError, TypeError):
        return None
    return w if w and min(w) >= 0 and sum(w) > 0 else None


EINS = Fraction(1)


def _ganzzahl(n):
    """Bruch mit Nenner 1 als ganze Zahl: derselbe Wert, rechnet schneller; andere Brüche bleiben."""
    return n.numerator if n.denominator == 1 else n


class _Papiere:
    """Splits und Umtausch (kennungswechsel) je Papier: Faktor z/n und Papier zum Tag."""

    def __init__(self, buchungen, hinweise):
        self.splits = defaultdict(list)
        self.wechsel = {}   # altes Papier -> (datum, Fraction, neues Papier)
        for b in buchungen:
            if b["art"] == "split":
                self.splits[b["papier_id"]].append((b["datum"], Fraction(b["verh_z"], b["verh_n"])))
            elif b["art"] == "kennungswechsel":
                frueher = self.wechsel.get(b["gegen_papier_id"])
                if frueher and frueher[0] <= b["datum"]:   # dasselbe Papier zweimal umgetauscht: der erste gilt
                    hinweise.append(_hinweis("kennungswechsel_doppelt", b["id"]))
                    continue
                if frueher:
                    hinweise.append(_hinweis("kennungswechsel_doppelt", frueher[3]))
                self.wechsel[b["gegen_papier_id"]] = (b["datum"], Fraction(b["verh_z"], b["verh_n"]), b["papier_id"], b["id"])
        for alt in list(self.wechsel):
            p, gesehen = alt, set()
            while p in self.wechsel and p not in gesehen:
                gesehen.add(p)
                p = self.wechsel[p][2]
            if p in gesehen:  # Kreis
                hinweise.append(_hinweis("kennungswechsel_kreis", self.wechsel[alt][3]))
                del self.wechsel[alt]

    def faktor(self, p, t) -> Fraction:
        f = EINS
        while True:
            for d, v in self.splits[p]:
                if d > t:
                    f *= v
            w = self.wechsel.get(p)
            if not w or w[0] <= t:
                return f
            f *= w[1]
            p, t = w[2], w[0]

    def am(self, p, t):
        while p in self.wechsel and self.wechsel[p][0] <= t:
            p = self.wechsel[p][2]
        return p

    def heute(self, p):
        return self.am(p, "9999-12-31")


HINWEIS_TEXT = {
    "einstand_offen": "Kaufpreis fehlt: kein Kurs am Eingangstag; bleibt aus Summen und Renditen heraus.",
    "ueberverkauf": "Mehr verkauft als im Bestand; nur der vorhandene Teil ist gebucht.",
    "ertrag_ohne_bestand": "Ertrag ohne Bestand an diesem Tag; nicht verteilt.",
    "ohne_ex_tag": "Ex-Tag fehlt; verteilt nach dem Bestand am Zahltag.",
    "storno_ohne_original": "Storno ohne wirksames Original; übersprungen.",
    "gehoert_zu_fehlt": "Bezugsrechte-Kauf ohne wirksamen Bezug; übersprungen.",
    "kennungswechsel_kreis": "Kennungswechsel im Kreis; übersprungen.",
    "kennungswechsel_doppelt": "Dasselbe Papier wurde zweimal umgetauscht; der spätere Umtausch ist übersprungen.",
    "sachwert_offen": "Wert der Sachausschüttung offen; nicht verteilt.",
    "erloes_offen": "Erlös fehlt: ohne Verkauf abgegeben, ohne Betrag und ohne Kurs; bleibt aus Summen und Renditen heraus.",
    "betraege_passen_nicht": "Betrag vor Abzügen, Stückzinsen, Gebühren, Steuern und Endbetrag passen nicht zusammen.",
    "abgang_ohne_bestand": "Abgang ohne jeden Bestand (unter der Staubgrenze); nicht zugeordnet.",
}


def netto_soll(art, brutto, gebuehren, steuern, stueckzinsen=0):
    """Netto aus dem Geldsatz: Zugang = Brutto + Stückzinsen + Gebühren + Steuern (Einstand, alles Gezahlte),
    sonst Brutto + Stückzinsen - Gebühren - Steuern (vereinnahmte Stückzinsen gehören zum Erlös)."""
    return brutto + stueckzinsen + gebuehren + steuern if art in ZUGANG else brutto + stueckzinsen - gebuehren - steuern


def satz_abweichung(b) -> int:
    """Cent zwischen netto und dem aus brutto, Gebühren, Steuern abgeleiteten Netto; 0 wenn nicht prüfbar.
    Abspaltung und Wahldividende: steuern ist die Steuer auf die Sachausschüttung, gehört nicht zum Satz."""
    if b["brutto_ct"] is None or b["netto_ct"] is None or b["art"] in ("abspaltung", "wahldividende"):
        return 0
    return b["netto_ct"] - netto_soll(b["art"], b["brutto_ct"], b["gebuehren_ct"], b["steuern_ct"], b.get("stueckzinsen_ct") or 0)


def _hinweis(art, buchung_id):
    return {"art": art, "text": HINWEIS_TEXT[art], "buchung_id": buchung_id}


# Spalten, die _Papiere und _mengen brauchen: reicht für Bestand und Überverkauf und liest sich mehrfach schneller als alle
MENGEN_SPALTEN = "id, storno_von, art, datum, zeit, depot_id, papier_id, stueck_e6, verh_z, verh_n, gegen_papier_id"


ALLE_BUCHUNGEN = "alle_buchungen"      # Schlüssel im Lese-Abschnitt (lesestand): _buchungen(con) mit allen Spalten


def _buchungen(con, bis=None, spalten="*"):
    """Wirksame Buchungen ohne Storno-Paare; Storno ohne wirksames Original wird gemeldet. spalten: nur diese Spalten lesen
    (mindestens id und storno_von); dieselben Buchungen in derselben Folge."""
    cur = con.cursor()
    cur.row_factory = None       # schlichte Tupel: dict(sqlite3.Row) sucht jede Spalte einzeln nach ihrem Namen
    cur.execute(f"SELECT {spalten} FROM buchung WHERE aktiv = 1 ORDER BY id")
    namen = [d[0] for d in cur.description]
    alle = [dict(zip(namen, r)) for r in cur]
    ids = {b["id"] for b in alle}
    hinweise, raus = [], set()
    for b in alle:
        if b["storno_von"] is not None:
            raus.add(b["id"])
            if b["storno_von"] in ids:
                raus.add(b["storno_von"])
            else:
                hinweise.append(_hinweis("storno_ohne_original", b["id"]))
    return [b for b in alle if b["id"] not in raus and (bis is None or b["datum"] <= bis)], hinweise


def _zuordnen(n, kandidaten, folge):
    """Stückzahl n (exakter Bruch, Millionstel heutiger Stückelung) auf offene Tranchen verteilen; Mengen und Fehlmenge.
    anteilig: exakt im Verhältnis der Reste (kein Runden: Bestand, Erlöse und Rendite je Papier bleiben in jeder Folge gleich)."""
    if folge == "anteilig":
        vorhanden = sum(t["rest"] for t in kandidaten)
        nimm = min(n, vorhanden)
        return [nimm * t["rest"] / vorhanden for t in kandidaten] if vorhanden else [0] * len(kandidaten), n - nimm
    mengen = []
    for t in kandidaten:
        if not n:                      # alles zugeordnet: der Rest bekommt 0 (gleiches Ergebnis, ohne Bruchrechnung)
            mengen += [0] * (len(kandidaten) - len(mengen))
            break
        m = min(t["rest"], n)
        mengen.append(m)
        n -= m
    return mengen, n


def uebertragspaare(buchungen, pap) -> dict:
    """Überträge zwischen eigenen Depots: {Auslieferung: [Einlieferungen]} (Buchungsnummern). Ein Paar ist eine Auslieferung und eine
    Einlieferung (oder alle desselben Tages zusammen) desselben Papiers in ein anderes Depot mit derselben Stückzahl, höchstens
    UEBERTRAG_TAGE auseinander; der nächstliegende Eingang gilt. Gezählt wird der Eingangstag (datum), nie das Kaufdatum."""
    ein, aus, je_tag = defaultdict(list), [], defaultdict(list)
    for b in buchungen:
        if b["art"] == "auslieferung":
            aus.append(b)
        elif b["art"] == "einlieferung":
            je_tag[b["depot_id"], pap.heute(b["papier_id"]), b["datum"]].append(b)
    if not aus or not je_tag:
        return {}
    menge = lambda b: b["stueck_e6"] * pap.faktor(b["papier_id"], b["datum"])   # noqa: E731  heutige Stückelung
    for (depot, papier, tag), bs in je_tag.items():
        for teil in ([bs] if len(bs) > 1 else []) + [[b] for b in bs]:
            ein[papier].append((depot, tag, sum(menge(b) for b in teil), [b["id"] for b in teil]))
    tage = lambda a, b: abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)   # noqa: E731
    paare, vergeben = {}, set()
    for a in sorted(aus, key=lambda b: (b["datum"], b["id"])):
        n, staub = menge(a), STAUB_E6 * pap.faktor(a["papier_id"], a["datum"])
        passend = [(tage(tag, a["datum"]), -len(ids), ids) for depot, tag, m, ids in ein[pap.heute(a["papier_id"])]
                   if depot != a["depot_id"] and abs(m - n) <= staub and not vergeben & set(ids) and tage(tag, a["datum"]) <= UEBERTRAG_TAGE]
        if passend:
            paare[a["id"]] = min(passend)[2]
            vergeben |= set(paare[a["id"]])
    return paare


def _abtrennen(lose, n):
    """Von den übertragenen Käufen (in ihrer Reihenfolge) n Stück wegnehmen; ein angebrochener Kauf teilt sich, auch in der Liste des
    Abgangs, aus dem er stammt."""
    aus = []
    while lose and n > 0:
        x = lose[0]
        if x["m"] > n:
            rest = {**x, "m": x["m"] - n}
            for k in ("ct", "geb"):
                if x[k] is not None:
                    x[k], rest[k] = verteile(x[k], [n, rest["m"]])
            x["m"] = n
            if x["abgang"] is not None:
                x["abgang"]["lose"].append(rest)
            lose[0] = rest
        else:
            lose.pop(0)
        n -= x["m"]
        aus.append(x)
    return aus


def _einliefern(b, lose, f, auslieferung):
    """Einlieferung aus einem eigenen Depot: je übertragenem Kauf eine Tranche mit dessen Kaufpreis und Kaufdatum. Was der Nutzer von
    Hand eingetragen hat (Kaufpreis „eigen“, Kaufdatum), gilt; weicht es ab, steht das im Bericht (Prüfliste). x["wert"] ist, womit das
    Stück hier ankommt, und genau damit verlässt es das alte Depot: beides hebt sich immer auf, nie zählt Gewinn doppelt.
    Fehlt im alten Depot ein Kaufpreis, gilt für dieses Stück der Wert der Einlieferung. Gibt (Tranchen, Bericht)."""
    kosten, eigen = b["gebuehren_ct"] + b["steuern_ct"], None if b["netto_ct"] is None else b["netto_ct"] - b["gebuehren_ct"] - b["steuern_ct"]
    hand, mengen = b["einstand_quelle"] == "eigen" and eigen is not None, [x["m"] for x in lose]
    bekannt = all(x["ct"] is not None for x in lose)
    alt = sum(x["ct"] for x in lose) if bekannt else None
    if eigen is None:
        anteile = [None] * len(lose)
    else:
        vorzeichen = 1 if eigen >= 0 else -1
        anteile = verteile(abs(eigen), [x["ct"] for x in lose] if hand and bekannt and alt > 0 else mengen)
        anteile = [vorzeichen * a for a in anteile]
    tage = [x["tag"] for x in lose]
    tag_eigen = b["ex_tag"] if b["ex_tag"] and b["ex_tag"] not in tage else None
    geb, dazu = verteile(b["gebuehren_ct"], mengen), verteile(kosten, mengen)
    aus = []
    for k, (x, anteil) in enumerate(zip(lose, anteile)):
        x["wert"] = anteil if hand or x["ct"] is None else x["ct"]
        aus.append(dict(b=b, id=b["id"] + k * LOS, papier_id=b["papier_id"], faktor=f, stueck=x["m"], rest=x["m"],
                        einstand=None if x["wert"] is None else x["wert"] + dazu[k], steuern=b["steuern_ct"] if k == 0 else 0,
                        gebuehren=x["geb"] + geb[k], quelle=x["quelle"] if not hand and x["ct"] is not None else b["einstand_quelle"],
                        kauftag=tag_eigen or x["tag"] or b["ex_tag"] or b["datum"], seit=x["seit"] or b["datum"], uebertrag=auslieferung,
                        wert=x["wert"], abgaenge=[], ertraege=[]))
    bericht = {"buchung_id": b["id"], "auslieferung_id": auslieferung, "bekannt": bekannt, "alt_ct": alt, "eigen_ct": eigen if hand else None,
               "tage": sorted({t for t in tage if t}), "tag_eigen": tag_eigen,
               "abweichung": bool(bekannt and (hand and abs(eigen - alt) > PREIS_GLEICH_CT or tag_eigen))}
    return aus, bericht


def _folge(e):
    """Reihenfolge der Ereignisse in _lauf: Tag, Rang, Uhrzeit, Buchung."""
    return e[:4]


def _lauf(buchungen, folge, kurs_eur, pap, hinweise, berichte=None):
    """Kern der Ableitung: Ereignisse in fester Reihenfolge, Tranchen als interne dicts (Cent, Millionstel).
    berichte: Liste, an die je Einlieferung aus einem eigenen Depot der Vergleich mit den übertragenen Käufen kommt (_einliefern)."""
    paare = uebertragspaare(buchungen, pap)
    zu_aus, je_id = {e: a for a, es in paare.items() for e in es}, {b["id"]: b for b in buchungen}
    unterwegs, erledigt, berichte = {}, set(), [] if berichte is None else berichte     # Auslieferung -> Käufe, die noch nicht angekommen sind
    zuschlag, ereignisse, konto = defaultdict(int), [], defaultdict(lambda: defaultdict(int))
    bezug_ids = {b["id"] for b in buchungen if b["art"] == "bezug"}
    for b in buchungen:
        art, tag = b["art"], b["datum"]
        if abs(satz_abweichung(b)) > TOLERANZ_SATZ_CT:
            hinweise.append(_hinweis("betraege_passen_nicht", b["id"]))
        if art == "bezugsrecht" and b["gehoert_zu"] is not None:   # fließt in den Einstand des Bezugs
            if b["gehoert_zu"] in bezug_ids:
                zuschlag[b["gehoert_zu"]] += abs(b["netto_ct"])
            else:
                hinweise.append(_hinweis("gehoert_zu_fehlt", b["id"]))
        elif art in ZUGANG:
            ereignisse.append((tag, RANG["kauf" if art == "kauf" else "zu"], b["zeit"] or "", b["id"], "zu", b))
            if art == "abspaltung" or (art == "wahldividende" and b["gegen_papier_id"] == b["papier_id"] and b["ex_tag"]):
                ereignisse.append((b["ex_tag"] or tag, RANG["er"], "", b["id"], "sach", b))
        elif art in ABGANG:
            ereignisse.append((tag, RANG["ab"], b["zeit"] or "", b["id"], "ab", b))
        elif art in ERTRAG or (art in KONTO and b["papier_id"] is not None):
            if art in MIT_EX_TAG and not b["ex_tag"]:
                hinweise.append(_hinweis("ohne_ex_tag", b["id"]))
            ereignisse.append((b["ex_tag"] or tag, RANG["er"], "", b["id"], "er", b))
        elif art in KONTO:
            konto[b["depot_id"], tag[:4]][b["unterart"]] += b["netto_ct"]
    ereignisse.sort(key=_folge)

    # offen: alle Tranchen je Gruppe (für den Nachlauf von Erträgen); aktiv: nur die mit Rest, beim Abgang verdichtet.
    # So sucht ein Ereignis nur unter den offenen Posten statt unter allen (vorher quadratisch über einen ganzen Bestand)
    tranchen, offen, aktiv, ueber = {}, defaultdict(list), defaultdict(list), {}
    sortiert, angekommen = set(), defaultdict(int)     # Gruppen mit übertragenen Käufen; Auslieferung -> schon verbuchte Eingänge
    fest = {}      # Auslieferung -> Werte ihrer Eingänge, wenn die Käufe nicht zu bestimmen sind
    ganz = folge != "anteilig"      # wie in _mengen: ganze Zahlen statt Brüchen mit Nenner 1, wo _zuordnen nicht teilt; exakt gleich

    def abgang(b, tag, zeit):
        bid, p_tag = b["id"], pap.am(b["papier_id"], tag)
        gruppe = b["depot_id"], pap.heute(b["papier_id"])
        aktiv[gruppe] = [t for t in aktiv[gruppe] if t["rest"] > 0]
        passend = [t for t in aktiv[gruppe] if pap.am(t["papier_id"], tag) == p_tag]
        if gruppe in sortiert:              # übertragene Käufe: nach ihrem Kaufdatum, nicht nach dem Eingangstag
            passend.sort(key=lambda t: (t["kauftag"], t["schluessel"]))
        f = pap.faktor(b["papier_id"], tag)
        n = _ganzzahl(b["stueck_e6"] * f) if ganz else b["stueck_e6"] * f
        offen_ = [t for t in passend if t["rest"] > 0]      # schon nach schluessel geordnet (Reihenfolge der Ereignisse)
        if folge == "lifo":
            offen_.reverse()
        # bei lifo/anteilig zuerst nur Zugänge, die zur Uhrzeit des Abgangs schon da waren; spätere desselben
        # Tages nur nachrangig, wenn der Bestand sonst nicht reicht (so bleiben Bestand, Erlöse und Rendite je Papier in jeder Folge gleich)
        vorher = [t for t in offen_ if folge == "fifo" or t["schluessel"][0] < tag or not zeit or not t["schluessel"][2]
                  or t["schluessel"][2] <= zeit]
        mengen, fehlt = _zuordnen(n, vorher, folge)
        frueh = {t["id"] for t in vorher}
        spaeter = [t for t in offen_ if t["id"] not in frueh]
        if fehlt and spaeter:
            m2, fehlt = _zuordnen(fehlt, spaeter, folge)
            vorher, mengen = vorher + spaeter, mengen + m2
        if fehlt and fehlt / f > STAUB_E6:
            ueber[bid] = rund_e6(fehlt / f)
            hinweise.append(_hinweis("ueberverkauf", bid))
        else:
            fehlt = 0
        paare_ = sorted(((t, m) for t, m in zip(vorher, mengen) if m), key=lambda x: x[0]["id"])
        if not paare_ and not fehlt:
            hinweise.append(_hinweis("abgang_ohne_bestand", bid))
        gewichte = [m for _, m in paare_] + [fehlt or (0 if paare_ else 1)]   # letzte Stelle: nicht gebuchter Teil
        lose = []
        if bid in paare and bid not in fest:
            for t, m in paare_:
                weg, lauf = t["stueck"] - t["rest"], lambda ct: rund_ct(Fraction(ct * (weg + m)) / t["stueck"]) - rund_ct(Fraction(ct * weg) / t["stueck"])   # noqa: B023
                lose.append(dict(m=m, ct=None if t["einstand"] is None else lauf(t["einstand"]), geb=lauf(t["gebuehren"]), quelle=t["quelle"],
                                 tag=t["kauftag"], seit=t["seit"], wert=None, abgang=None))
            unterwegs[bid] = lose + ([dict(m=fehlt, ct=None, geb=0, quelle=None, tag=None, seit=None, wert=None, abgang=None)] if fehlt else [])
        if b["netto_ct"] is None:   # Auslieferung ohne Betrag und ohne Kurs: Erlös offen, nie 0
            hinweise.append(_hinweis("erloes_offen", bid))
            teile = {feld: [None] * len(paare_) for feld in ("brutto", "stueckzinsen", "gebuehren", "steuern", "netto")}
        else:   # Erlös vor Steuern = Brutto + vereinnahmte Stückzinsen (der Rechenkern nimmt brutto - gebuehren)
            teile = {feld: verteile(betrag, gewichte)[:-1] for feld, betrag in
                     (("brutto", b["brutto_ct"] + b["stueckzinsen_ct"]), ("stueckzinsen", b["stueckzinsen_ct"]),
                      ("gebuehren", b["gebuehren_ct"]), ("steuern", b["steuern_ct"]), ("netto", b["netto_ct"]))}
        for i, (t, m) in enumerate(paare_):
            t["rest"] -= m
            a = dict(b=b, m=m, uebertrag=None, tag=b["datum"], **{k: v[i] for k, v in teile.items()})
            if lose:
                a["lose"], lose[i]["abgang"] = [lose[i]], a
            t["abgaenge"].append(a)
        if sum(t["rest"] for t in passend) / f <= STAUB_E6:   # Staub je Papier in Stückelung am Tag: gleich für jede Folge
            for t in passend:
                t["rest"] = 0

    def vorziehen(a, bis):
        """Darf die Auslieferung schon beim früheren Eingang abgehen? Nur, wenn der Bestand da ist und dazwischen weder Kauf noch Verkauf liegt."""
        gruppe, p_tag = (a["depot_id"], pap.heute(a["papier_id"])), pap.am(a["papier_id"], a["datum"])
        n, ende = a["stueck_e6"] * pap.faktor(a["papier_id"], a["datum"]), (a["datum"], RANG["ab"], a["zeit"] or "", a["id"])
        if sum(t["rest"] for t in aktiv[gruppe] if pap.am(t["papier_id"], a["datum"]) == p_tag) < n:
            return False
        dazwischen = ereignisse[bisect.bisect_right(ereignisse, bis, key=_folge):bisect.bisect_left(ereignisse, ende, key=_folge)]
        return not any(e[4] in ("zu", "ab") and (e[5]["depot_id"], pap.heute(e[5]["papier_id"])) == gruppe for e in dazwischen)

    for tag, rang, zeit, bid, op, b in ereignisse:
        p = b["gegen_papier_id"] if op == "sach" and b["art"] == "abspaltung" else b["papier_id"]   # Sachausschüttung: Mutter
        gruppe, p_tag = (b["depot_id"], pap.heute(p)), pap.am(p, tag)
        if op != "zu":
            aktiv[gruppe] = [t for t in aktiv[gruppe] if t["rest"] > 0]
            passend = [t for t in aktiv[gruppe] if pap.am(t["papier_id"], tag) == p_tag]
        if op == "zu":
            f = pap.faktor(b["papier_id"], tag)
            n = _ganzzahl(b["stueck_e6"] * f) if ganz else b["stueck_e6"] * f          # exakt, heutige Stückelung
            aid = zu_aus.get(bid)
            if aid is not None and aid not in erledigt and aid not in unterwegs:       # der Eingang ist vor dem Ausgang gebucht
                a = je_id[aid]
                if aid not in fest and vorziehen(a, (tag, rang, zeit, bid)):
                    abgang(a, a["datum"], a["zeit"] or "")
                    erledigt.add(aid)
                else:                       # dazwischen liegt anderes: die Käufe sind nicht sicher zu bestimmen, der Wert geht aber gleich hinaus
                    fest.setdefault(aid, []).append(None if b["netto_ct"] is None else b["netto_ct"] - b["gebuehren_ct"] - b["steuern_ct"])
            if unterwegs.get(aid):
                angekommen[aid] += 1
                lose = _abtrennen(unterwegs[aid], n)
                if angekommen[aid] == len(paare[aid]):                 # der letzte Eingang nimmt, was die Banken anders gerundet haben
                    lose += unterwegs.pop(aid)
                    lose[-1]["m"] += n - sum(x["m"] for x in lose)
                neu, bericht = _einliefern(b, lose, f, aid)
                berichte.append(bericht)
                if any(t["einstand"] is None for t in neu):
                    hinweise.append(_hinweis("einstand_offen", bid))
                for t in neu:
                    t["schluessel"] = (tag, rang, zeit, bid)
                    tranchen[t["id"]] = t
                    offen[gruppe].append(t)
                    aktiv[gruppe].append(t)
                sortiert.add(gruppe)
                continue
            if b["art"] == "einlieferung" and b["ex_tag"]:
                sortiert.add(gruppe)
            einstand = None if b["netto_ct"] is None else b["netto_ct"] + zuschlag[bid]
            if einstand is None:
                hinweise.append(_hinweis("einstand_offen", bid))
            sach = b["art"] == "abspaltung" or (b["art"] == "wahldividende" and b["gegen_papier_id"] == b["papier_id"] and b["ex_tag"])
            t = dict(b=b, id=bid, papier_id=b["papier_id"], schluessel=(tag, rang, zeit, bid), faktor=f, stueck=n, rest=n,
                     einstand=einstand, steuern=0 if sach else b["steuern_ct"], abgaenge=[], ertraege=[], gebuehren=b["gebuehren_ct"],
                     quelle=b["einstand_quelle"], kauftag=(b["ex_tag"] if b["art"] == "einlieferung" else None) or tag, uebertrag=None, wert=None)
            t["seit"] = t["kauftag"]
            tranchen[bid] = t
            offen[gruppe].append(t)
            aktiv[gruppe].append(t)
        elif op == "ab":
            if bid not in erledigt:
                abgang(b, tag, zeit)
        else:   # er, sach
            if op == "sach":
                if b["netto_ct"] is None:
                    hinweise.append(_hinweis("sachwert_offen", bid))
                    continue
                typ, brutto, netto = "sachdividende", b["netto_ct"], b["netto_ct"] - b["steuern_ct"]
            else:
                typ, brutto, netto = b["art"], b["brutto_ct"], b["netto_ct"]
            # was die Bank außer Steuern einbehielt; eine Gebühr zum Papier ist selbst eine
            spesen = 0 if op == "sach" else -netto - b["steuern_ct"] if typ == "gebuehr" else b["gebuehren_ct"]
            ziel = [t for t in passend if t["rest"] > 0 and t["schluessel"][0] < tag]
            if not ziel and not [t for t in passend if t["rest"] > 0]:   # selten: auch geschlossene Tranchen nötig
                passend = [t for t in offen[gruppe] if pap.am(t["papier_id"], tag) == p_tag]
                if not passend:   # Ertrag schon unter der neuen Kennung gebucht, Stichtag vor dem Umtausch
                    passend = offen[gruppe]
                ziel = [t for t in passend if t["rest"] > 0 and t["schluessel"][0] < tag]
            gew = [t["rest"] for t in ziel]
            if not ziel:
                ziel = [t for t in passend if t["rest"] > 0]
                gew = [t["rest"] for t in ziel]
            if not ziel:
                grenze = (dt.date.fromisoformat(tag) - dt.timedelta(NACHLAUF_TAGE)).isoformat()
                ziel = [t for t in passend if t["abgaenge"] and t["abgaenge"][-1]["b"]["datum"] >= grenze]
                gew = [t["stueck"] for t in ziel]
            if not ziel:
                hinweise.append(_hinweis("ertrag_ohne_bestand", bid))
                continue
            anteile = sorted(zip(ziel, gew), key=lambda x: x[0]["id"])
            bt = verteile(brutto, [g for _, g in anteile])
            nt = verteile(netto, [g for _, g in anteile])
            gt = verteile(spesen, [g for _, g in anteile])
            for (t, _), x, y, z in zip(anteile, bt, nt, gt):
                t["ertraege"].append(dict(b=b, typ=typ, brutto=x, netto=y, gebuehren=z))
    _ausliefern(tranchen, je_id, paare, fest, hinweise)
    return tranchen, konto, ueber


def _ausliefern(tranchen, je_id, paare, fest, hinweise):
    """Die Abgänge erkannter Überträge mit dem Wert ansetzen, mit dem die Stücke im neuen Depot ankommen, am Tag des Eingangs. Die
    Kaufgebühr geht mit: Sie steht danach beim Kauf im neuen Depot und nicht mehr hier (gebuehren negativ, die Summe bleibt)."""
    gedeckt, je = set(), defaultdict(list)
    for t in tranchen.values():
        for a in t["abgaenge"]:
            if a["b"]["id"] in paare:
                je[a["b"]["id"]].append((t, a))
    for aid, teile in je.items():
        if aid in fest:
            if None in fest[aid]:
                continue
            werte = verteile(sum(fest[aid]), [a["m"] for _, a in teile])
        else:
            werte = [None if any(x["wert"] is None for x in a["lose"]) else sum(x["wert"] for x in a["lose"]) for _, a in teile]
        for (t, a), wert in zip(teile, werte):
            if wert is None:
                continue
            gedeckt.add(aid)
            geb, eigene, steuern = sum(x["geb"] for x in a.get("lose", ())), a["b"]["gebuehren_ct"], a["b"]["steuern_ct"]
            if len(teile) > 1:
                eigene, steuern = a["gebuehren"] or 0, a["steuern"] or 0
            if aid not in fest:
                a.update(uebertrag=aid, tag=max(je_id[paare[aid][0]]["datum"], t["b"]["datum"]))
            a.update(wert=wert, kaufgebuehren=geb, brutto=wert - geb, stueckzinsen=0, gebuehren=eigene - geb, steuern=steuern, netto=wert - eigene - steuern)
    hinweise[:] = [h for h in hinweise if h["art"] != "erloes_offen" or h["buchung_id"] not in gedeckt]


def _mengen(buchungen, folge, pap, stichtage=()):
    """Nur die Stückzahlen aus _lauf: dieselben Zu- und Abgänge in derselben Reihenfolge und Zuordnung, ohne Beträge, Erträge
    und Hinweise (keine Verteilung auf Cent). Liefert (Überverkauf je Buchung wie in _lauf, Bestand je Stichtag); der Bestand
    je Stichtag ist {(depot, papier am Stichtag): Rest in heutiger Stückelung, exakt} nach allen Buchungen bis einschließlich
    Stichtag, für alle Stichtage in EINEM Durchlauf. Das ist dasselbe wie ein eigener Lauf über die Buchungen bis zum Stichtag:
    Zu- und Abgänge laufen an ihrem Buchungstag, jeder Lauf ist also ein Anfang dieses Laufs."""
    ereignisse = []
    for b in buchungen:
        if b["art"] in ZUGANG:
            ereignisse.append((b["datum"], RANG["kauf" if b["art"] == "kauf" else "zu"], b["zeit"] or "", b["id"], b))
        elif b["art"] in ABGANG:
            ereignisse.append((b["datum"], RANG["ab"], b["zeit"] or "", b["id"], b))
    ereignisse.sort(key=lambda e: e[:4])
    tage, i = sorted(set(stichtage)), 0
    aktiv, ueber, stand = defaultdict(list), {}, {}
    # Ganze Zahlen statt Brüchen mit Nenner 1, außer bei anteilig: dort teilt _zuordnen, und int / int wäre eine Kommazahl.
    # Sonst wird nur abgezogen, verglichen und durch den Faktor (immer ein Bruch) geteilt: exakt gleich.
    ganz = folge != "anteilig"

    def aufnehmen(stichtag):
        summe = defaultdict(int)
        for (depot, _), liste in aktiv.items():
            for t in liste:
                if t["rest"]:
                    summe[depot, pap.am(t["papier_id"], stichtag)] += t["rest"]
        stand[stichtag] = dict(summe)

    for tag, rang, zeit, bid, b in ereignisse:
        while i < len(tage) and tage[i] < tag:
            aufnehmen(tage[i])
            i += 1
        p = b["papier_id"]
        gruppe, f = (b["depot_id"], pap.heute(p)), pap.faktor(p, tag)
        n = b["stueck_e6"] * f              # exakter Bruch, heutige Stückelung
        if ganz:
            n = _ganzzahl(n)
        if rang != RANG["ab"]:
            aktiv[gruppe].append({"id": bid, "papier_id": p, "tag": tag, "zeit": zeit, "rest": n})
            continue
        p_tag = pap.am(p, tag)
        aktiv[gruppe] = [t for t in aktiv[gruppe] if t["rest"] > 0]
        passend = [t for t in aktiv[gruppe] if pap.am(t["papier_id"], tag) == p_tag]
        offen_ = [t for t in passend if t["rest"] > 0]
        if folge == "lifo":
            offen_.reverse()
        vorher = [t for t in offen_ if folge == "fifo" or t["tag"] < tag or not zeit or not t["zeit"] or t["zeit"] <= zeit]
        mengen, fehlt = _zuordnen(n, vorher, folge)
        frueh = {t["id"] for t in vorher}
        spaeter = [t for t in offen_ if t["id"] not in frueh]
        if fehlt and spaeter:
            m2, fehlt = _zuordnen(fehlt, spaeter, folge)
            vorher, mengen = vorher + spaeter, mengen + m2
        if fehlt and fehlt / f > STAUB_E6:
            ueber[bid] = rund_e6(fehlt / f)
        for t, m in zip(vorher, mengen):
            t["rest"] -= m
        if sum(t["rest"] for t in passend) / f <= STAUB_E6:   # Staub wie in _lauf
            for t in passend:
                t["rest"] = 0
    for s in tage[i:]:
        aufnehmen(s)
    return ueber, stand


def bestaende(buchungen, pap, stichtage) -> dict:
    """{stichtag: {(depot, papier am Stichtag): Rest in heutiger Stückelung}} für alle Stichtage in einem Durchlauf (FIFO wie
    die Bank). buchungen: wirksame Buchungen aus _buchungen, pap: _Papiere über dieselben Buchungen."""
    return _mengen(buchungen, "fifo", pap, stichtage)[1]


def ueberverkauf(con, folge=None) -> dict:
    """buchung_id -> fehlende Millionstel, wie ableiten(...).ueberverkauf, aber nur aus Stückzahlen (ohne Beträge und Ausgabe)."""
    folge = folge or db.einstellung(con, "verbrauchsfolge", "fifo")
    if folge not in FOLGEN:
        raise ValueError("verbrauchsfolge")
    buchungen, hinweise = _buchungen(con, spalten=MENGEN_SPALTEN)
    return _mengen(buchungen, folge, _Papiere(buchungen, hinweise))[0]


def _bezuege(con):
    beleg, korr = {}, defaultdict(set)
    for r in con.execute("SELECT buchung_id, min(dokument_id) FROM beleg_bezug WHERE rolle IN ('haupt','teil') GROUP BY buchung_id"):
        beleg[r[0]] = r[1]
    wirksam = "nimmt_zurueck IS NULL AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)"
    for r in con.execute(f"""SELECT buchung_id, feld, (SELECT art FROM buchung WHERE id = k.buchung_id) FROM korrektur k WHERE buchung_id IS NOT NULL AND {wirksam}
            AND grund <> ? AND feld NOT IN ({','.join('?' * len(KEIN_KORRIGIERT))})
            AND NOT (feld IN ({','.join('?' * len(BELEGFELDER))}) AND EXISTS (SELECT 1 FROM korrektur v WHERE
                     v.buchung_id = k.buchung_id AND v.feld = 'beleg_verknuepft' AND v.id > k.id AND v.nimmt_zurueck IS NULL
                     AND json_extract(v.wert_neu, '$.angewandt')
                     AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = v.id)))""",
                         (FESTGESCHRIEBEN, *KEIN_KORRIGIERT, *BELEGFELDER)):   # abgelöste Korrekturen zählen nicht
        korr[r[0]].add("kaufdatum" if r[2] == "einlieferung" and r[1] == "ex_tag" else API_NAME.get(r[1], r[1]))
    return beleg, korr


def ableiten(con, kurs_eur, folge=None) -> Ergebnis:
    """Alle Tranchen neu ableiten. kurs_eur(papier_id, datum) -> EUR je Stück heutiger Stückelung oder None; die Ableitung
    selbst braucht keinen Kurs mehr (Werte sind beim Anlegen festgeschrieben), der Parameter bleibt für Aufrufer gleich.
    folge None = Einstellung `verbrauchsfolge`. Liest nur; die Buchungen in einem Lese-Abschnitt (lesestand) einmal."""
    folge = folge or db.einstellung(con, "verbrauchsfolge", "fifo")
    if folge not in FOLGEN:
        raise ValueError("verbrauchsfolge")
    buchungen, hinweise = lesestand.merken(con, ALLE_BUCHUNGEN, lambda: _buchungen(con))
    hinweise = list(hinweise)           # gemerkt bleiben die der Buchungen allein
    pap = _Papiere(buchungen, hinweise)
    uebertraege = []
    tranchen, konto, ueber = _lauf(buchungen, folge, kurs_eur, pap, hinweise, uebertraege)
    isin = dict(con.execute("SELECT id, isin FROM papier").fetchall())
    beleg, korr = _bezuege(con)

    gemerkt = {}                 # eine Dividende steht in jeder Tranche des Papiers: Herkunft je Buchung einmal

    def herkunft(b):
        if b["id"] not in gemerkt:
            gemerkt[b["id"]] = _herkunft(b)
        return gemerkt[b["id"]]

    def _herkunft(b):
        return {"quelle": b["quelle"], "beleg": f"dok/{beleg[b['id']]}" if b["id"] in beleg else None,
                "ohne_beleg": b["id"] not in beleg, "korrigiert": sorted(korr[b["id"]]), "notiz": b["notiz"],
                **({"fx": "ezb"} if b["fx_quelle"] == "ezb" else {})}        # Betrag geschätzt: Fremdwährung mit dem EZB-Kurs umgerechnet

    # Anzeige-Rest in Millionsteln: je Papier und Depot so gerundet, dass die Summe der gerundete exakte Bestand ist
    # (größte Restzahl wie verteile); so ist der Bestand je Papier für jede Folge gleich
    gruppen, rest_e6 = defaultdict(list), {}
    for tid in sorted(tranchen):
        gruppen[tranchen[tid]["b"]["depot_id"], pap.heute(tranchen[tid]["papier_id"])].append(tid)
    for ids in gruppen.values():
        summe = sum(tranchen[i]["rest"] for i in ids)
        rest_e6.update(zip(ids, verteile(rund_e6(summe), [tranchen[i]["rest"] for i in ids]) if summe else [0] * len(ids)))
    aus = []
    for tid in sorted(tranchen):
        t, b = tranchen[tid], tranchen[tid]["b"]
        f, uebertrag, bid = t["faktor"], t["uebertrag"], b["id"]
        am_tag = rund_e6 if f == 1 else lambda m, f=f: rund_e6(m / f)      # Stückelung am Tag des Kaufs
        # Verkäufe und Rest zusammen gerundet: sie ergeben genau die Stück des Kaufs (einzeln gerundet bliebe nach dem letzten
        # Verkauf ein Millionstel übrig); ein als Staub gestrichener Rest zählt zu den Verkäufen
        weg = max(rund_e6(t["stueck"]) - rest_e6[tid], 0) if t["abgaenge"] else 0
        ab_e6 = verteile(weg, [a["m"] for a in t["abgaenge"]]) if weg else [0] * len(t["abgaenge"])
        aus.append({
            "id": tid, "buchung_id": bid, "depot": b["depot_id"], "isin": isin[pap.heute(b["papier_id"])],
            # Übertrag: datum ist der Eingangstag (vorher liegen die Stücke im alten Depot), sonst das Kaufdatum
            "datum": b["datum"] if uebertrag else t["kauftag"], "zeit": b["zeit"],
            "kaufdatum": t["kauftag"], **({"eingang": b["datum"]} if b["art"] == "einlieferung" else {}),
            **({"uebertrag": uebertrag, "seit": t["seit"], "uebertrag_wert": euro(t["wert"])} if uebertrag else {}),
            "herkunft": "ohne_beleg" if b["herkunft"] == "kauf" and bid not in beleg else b["herkunft"],
            "stueck_orig": stueck(am_tag(t["stueck"]) if uebertrag else b["stueck_e6"]), "faktor": float(f), "stueck": stueck(rund_e6(t["stueck"])),
            "rest": stueck(rest_e6[tid]),
            "einstand": euro(t["einstand"]), "einstand_offen": t["einstand"] is None,
            "erloes_offen": any(a["netto"] is None for a in t["abgaenge"]),
            "gebuehren": euro(t["gebuehren"]), "steuern": euro(t["steuern"]), "einstand_quelle": t["quelle"],
            "kurs": b["kurs"], "kurs_waehrung": b["kurs_waehrung"], "einheit": b["einheit"],
            "datum_von": b["datum_von"], "datum_bis": b["datum_bis"], **herkunft(b),
            "abgaenge": [{"buchung_id": a["b"]["id"], "datum": a["tag"], "zeit": a["b"]["zeit"], "art": a["b"]["art"],
                          "stueck": stueck(n), "stueck_orig": stueck(am_tag(a["m"])),
                          "brutto": euro(a["brutto"]), "stueckzinsen": euro(a["stueckzinsen"]), "netto": euro(a["netto"]),
                          "gebuehren": euro(a["gebuehren"]),
                          "steuern": euro(a["steuern"]), "kurs": a["b"]["kurs"], "kurs_waehrung": a["b"]["kurs_waehrung"],
                          **({"uebertrag": a["uebertrag"], "gebucht_am": a["b"]["datum"], "uebertrag_wert": euro(a["wert"]),
                              "kaufgebuehren": euro(a["kaufgebuehren"])} if a["uebertrag"] else {}),
                          **herkunft(a["b"])} for a, n in zip(t["abgaenge"], ab_e6)],
            "ertraege": [{"buchung_id": e["b"]["id"], "datum": e["b"]["datum"], "typ": e["typ"],
                          "brutto": euro(e["brutto"]), "netto": euro(e["netto"]), "gebuehren": euro(e["gebuehren"]),
                          **({"aus": e["b"]["art"]} if e["typ"] == "sachdividende" else {}), **herkunft(e["b"])} for e in t["ertraege"]],
        })
    konto_aus = [{"depot": d, "jahr": j, **{k: euro(v) for k, v in sorted(werte.items())}} for (d, j), werte in sorted(konto.items())]
    ohne_papier = [{"buchung_id": b["id"], "depot": b["depot_id"], "datum": b["datum"], "unterart": b["unterart"], "betrag": euro(b["netto_ct"])}
                   for b in sorted(buchungen, key=lambda b: (b["datum"], b["id"])) if b["art"] in KONTO and b["papier_id"] is None]
    return Ergebnis(aus, konto_aus, ohne_papier, hinweise, ueber, folge, uebertraege)


def faktor(con, papier_id, datum) -> Fraction:
    """Produkt z/n aller Splits und Umtausche des Papiers nach `datum` (heutige Stückelung je Stück am Tag)."""
    buchungen, hinweise = _buchungen(con)
    return _Papiere(buchungen, hinweise).faktor(papier_id, datum)


def bestand(con, depot_id, papier_id, stichtag, gruppen=None) -> int:
    """Bestand in Millionsteln, Stückelung am Stichtag, nach allen Buchungen bis einschließlich Stichtag.
    Gerechnet nur über die Zu- und Abgänge desselben Depots und heutigen Papiers: nur sie berühren diesen Bestand (die
    Zuordnung in _mengen bleibt je Depot und heutigem Papier unter sich), das Ergebnis ist dasselbe wie über alle Buchungen.
    Die Buchungen liest ein Lese-Abschnitt (lesestand) nur einmal, sonst jeder Aufruf. gruppen: ein noch gültiges Ergebnis von je_gruppe."""
    pap, gruppen = gruppen or je_gruppe(con)
    eigene = gruppen.get((depot_id, pap.heute(papier_id)), [])
    summe = bestaende(eigene, pap, [stichtag])[stichtag].get((depot_id, papier_id), 0)
    return rund_e6(summe / pap.faktor(papier_id, stichtag))


def je_gruppe(con):
    """_je_gruppe, im Lese-Abschnitt (lesestand) für alle Leser einmal; nur lesen, nicht ändern."""
    return lesestand.merken(con, "bestand_buchungen", lambda: _je_gruppe(con))


def _je_gruppe(con):
    """(_Papiere über alle wirksamen Buchungen, {(Depot, heutiges Papier): Zu- und Abgänge in Buchungsfolge})."""
    alle, _ = _buchungen(con, spalten=MENGEN_SPALTEN)
    pap = _Papiere(alle, [])
    gruppen = defaultdict(list)
    for b in alle:
        if b["art"] in ZUGANG or b["art"] in ABGANG:
            gruppen[b["depot_id"], pap.heute(b["papier_id"])].append(b)
    return pap, dict(gruppen)

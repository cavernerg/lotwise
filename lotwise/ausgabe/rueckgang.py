"""Rückgang vom Höchststand: dieselbe Rechnung für die Benachrichtigung depot_rueckgang (meldungen/ausloeser_depot) und für
GET /api/rueckgang (api_formate.md 3b). Grundlage ist die Wertentwicklung ohne Käufe und Verkäufe (kennzahlen.index_verlauf) mit den
stillen Tagen, also den Kursänderungen, die eine Kapitalmaßnahme erklärt.
merk ist ein Wörterbuch des Aufrufers für eine Auswertung: Kurse und Kapitalmaßnahmen werden darin nur einmal gelesen."""
import bisect
import datetime as dt
import itertools

from lotwise import db, lesestand
from lotwise.ausgabe import kennzahlen
from lotwise.kern import buchen
from lotwise.kurse.regeln import SPLIT_TAGE, SPRUNG
from lotwise.kurse.reihen import _Kurse


def kurse(dcon, merk):
    if "kurse" not in merk:
        merk["kurse"] = _Kurse(dcon, rueckfall=True)       # dieselben Kurse wie die Anzeige
    return merk["kurse"]


def schluss(kk, pid):
    """([(Tag, Schlusskurs je Stück heutiger Stückelung, Währung)], falsche Tage) in Handelswährung; Anleihen in Prozent ('%'). Ohne
    Kurse aus eigenen Belegen. Falsch: Rund um einen gebuchten Split passt die Stückelung eines Kurses nicht zu seinem Tag, er liegt
    um das Verhältnis des Splits neben dem Kurs davor."""
    prozent, (gruppen, quellen) = pid in kk.prozent, kk._gruppen(pid)
    reihe = sorted((t, round(w / float(kk.pap.faktor(pid, t)), 6), "%" if prozent else waehrung)
                   for waehrung, (tage, werte) in gruppen.items() for t, w in zip(tage, werte) if quellen.get(t) != "beleg")
    falsch, nah = set(), lambda x: SPRUNG[0] <= x <= SPRUNG[1]
    for split, f in kk.pap.splits.get(pid, ()):
        von, bis = ((dt.date.fromisoformat(split) + dt.timedelta(n)).isoformat() for n in (-SPLIT_TAGE, SPLIT_TAGE))
        vorher = [w for t, w, _ in reihe if t < von][-1:]
        falsch |= {t for t, w, _ in reihe if vorher and von <= t <= bis and not nah(x := w / vorher[0]) and (nah(x * float(f)) or nah(x / float(f)))}
    return [x for x in reihe if x[0] not in falsch], falsch


def massnahmen(dcon, merk):
    """(ISIN mit einer offenen Frage zu einer Kapitalmaßnahme, {ISIN: Tage einer Kapitalmaßnahme, die den Kurs erklärt}). Ein Split
    gehört nicht dazu: Er ist in den Kursen verrechnet. Eine von der Kursquelle gemeldete Abspaltung zählt auch, wenn nichts zu buchen war."""
    if "massnahmen" not in merk:
        offen = {r[0] for r in dcon.execute("SELECT p.isin FROM pruefpunkt f JOIN papier p ON p.id = f.papier_id "
                                            "WHERE f.status = 'offen' AND f.art = 'kapitalmassnahme'")}
        tage = {}
        for isin, tag in dcon.execute("""
                SELECT p.isin, coalesce(b.ex_tag, b.datum) FROM buchung b JOIN papier p ON p.id IN (b.papier_id, b.gegen_papier_id)
                WHERE b.aktiv = 1 AND b.storno_von IS NULL AND b.art IN ('abspaltung', 'sachdividende', 'bezug', 'bezugsrecht', 'kennungswechsel')
                  AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)
                UNION SELECT p.isin, json_extract(f.daten, '$.datum') FROM pruefpunkt f JOIN papier p ON p.id = f.papier_id
                WHERE f.art = 'kapitalmassnahme' AND f.unterart = 'unechter_split' AND json_extract(f.daten, '$.datum') IS NOT NULL"""):
            tage.setdefault(isin, []).append(tag)
        merk["massnahmen"] = offen, tage
    return merk["massnahmen"]


def stille_tage(dcon, merk, isin, pid):
    """Kurstage, deren Veränderung eine Kapitalmaßnahme erklärt: der erste Kurs ab ihrem Tag, dazu Tage, an denen ein Split im Kurs
    schon da, aber erst Tage später gebucht ist (oder umgekehrt), und der Tag danach."""
    if ("still", isin) not in merk:
        kk, erklaert = kurse(dcon, merk), massnahmen(dcon, merk)[1].get(isin, ())
        aus = set()
        if erklaert or kk.pap.splits.get(pid):       # sonst gibt es nichts zu finden, und die Kursreihe zu lesen dauert
            tage, (_, falsch) = kk.punkte(pid)[0], schluss(kk, pid)
            aus = set(falsch)
            for t in erklaert:
                aus.update(tage[bisect.bisect_left(tage, t):][:1])
            for t in falsch:
                aus.update(tage[bisect.bisect_right(tage, t):][:1])
        merk["still", isin] = aus
    return merk["still", isin]


# --- Höchststand und Rückgang ---
def verlauf(dcon, merk, r, ts):
    """(Tage, Wertentwicklung, Höchststand bis zu jedem Tag) der Tranchen ts; r: kennzahlen.Rechner desselben Kontos."""
    ohne = {i: stille_tage(dcon, merk, i, buchen.papier_id(dcon, i)) for i in {t["isin"] for t in ts}}
    v = r.index_verlauf(ts, ohne)
    return [t for t, _ in v], [x for _, x in v], list(itertools.accumulate((x for _, x in v), max))


def stand_am(tage, werte, hoch, i):
    """(Rückgang am Tag i als Anteil, Tag des Höchststands davor)."""
    return 1 - werte[i] / hoch[i], tage[werte.index(hoch[i])]


def reihe(con, depots, heute) -> dict:
    """Alles, was nicht vom gezeigten Zeitraum abhängt (der Teil, den die Route im Speicher hält). depots: Kennungen oder leer für alle."""
    with lesestand.abschnitt(con):       # ein Schnappschuss: Buchungen, Kurse und datenstand passen zusammen
        r, merk = kennzahlen.rechner(con, heute), {}
        datenstand = db.datenstand(con)
        ts = [t for t in r.tranchen if not depots or t["depot"] in depots]
        gehalten = {x["t"]["isin"] for x in r.berechne(None, r.stand, tranchen=ts) + r.offene(None, r.stand, tranchen=ts) if x["end_stk"] > 0}
        aus = {"datenstand": datenstand, "stand": r.stand, "frage_offen": bool(gehalten & massnahmen(con, merk)[0]),
               "tage": [], "werte": [], "hoch": [], "bestand": []}
        # Ohne einen einzigen Kurs wäre die Reihe eine glatte Linie, die wie „kein Rückgang“ aussähe; auch die Benachrichtigung ruht dann
        if any(x is not None for i in gehalten or {t["isin"] for t in ts} for x in r.kurse[i]):
            aus["tage"], aus["werte"], aus["hoch"] = verlauf(con, merk, r, ts)
            aus["bestand"] = [_bestand(t) for t in ts]
        return aus


def _bestand(t):
    """(erster Tag mit Bestand, erster Tag ohne oder None)."""
    leer = t["rest"] <= kennzahlen.EPS * max(1, t["stueck"])
    return t["datum"], max((a["datum"] for a in t["abgaenge"]), default=t["datum"]) if leer else None


def _mit_bestand(tage, bestand):
    """Je Tag, ob etwas im Depot lag. Der Tag des letzten Verkaufs zählt noch, denn sein Erlös steckt in der Wertentwicklung; an einem
    Tag ohne Kurse zählen Kauf und Verkauf wie dort am nächsten Handelstag."""
    plus = [0] * (len(tage) + 2)
    for a, b in bestand:
        plus[bisect.bisect_left(tage, a)] += 1
        if b is not None:
            plus[bisect.bisect_left(tage, b) + 1] -= 1
    return [n > 0 for n in itertools.accumulate(plus[:len(tage)])]


def ausschnitt(r, von=None, bis=None) -> dict:
    """Antwort für einen Zeitraum aus reihe(). Der Höchststand zählt immer seit dem ersten Kauf; der Zeitraum schneidet nur zu.
    Der erste Tag ist der letzte Handelstag vor von. Tage ohne Bestand haben keinen Rückgang."""
    tage, werte, hoch = r["tage"], r["werte"], r["hoch"]
    bis = min(bis or r["stand"], r["stand"])
    ende, da = bisect.bisect_right(tage, bis), _mit_bestand(tage, r["bestand"])
    anfang = max(bisect.bisect_left(tage, von) - 1, 0) if von else 0
    jetzt = tiefster = None
    if ende and any(a <= bis and (b is None or bis < b) for a, b in r["bestand"]):
        anteil, hoch_tag = stand_am(tage, werte, hoch, ende - 1)
        jetzt = {"tag": tage[ende - 1], "prozent": round(anteil * 100, 6), "hoch_tag": hoch_tag}
    erster = bisect.bisect_left(tage, von) if von else 0      # der Tag davor gehört zum Bild, nicht zum Zeitraum
    if any(da[erster:ende]):
        i = max((i for i in range(erster, ende) if da[i]), key=lambda i: 1 - werte[i] / hoch[i])
        anteil, hoch_tag = stand_am(tage, werte, hoch, i)
        if round(anteil * 100, 6) > 0:
            tiefster = {"tag": tage[i], "prozent": round(anteil * 100, 6), "hoch_tag": hoch_tag,
                        "aufgeholt_am": next((tage[j] for j in range(i + 1, len(tage)) if round((1 - werte[j] / hoch[i]) * 100, 6) <= 0), None)}
    return {"datenstand": r["datenstand"], "stand": r["stand"], "tage": tage[anfang:ende],
            "werte": [round(1 - v / h, 5) if d else None for v, h, d in zip(werte[anfang:ende], hoch[anfang:ende], da[anfang:ende])],
            "jetzt": jetzt, "tiefster": tiefster, "frage_offen": r["frage_offen"]}

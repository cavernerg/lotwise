"""Plausibilität einer Kursreihe in Handelswährung: feste Regeln, feste Schwellen.
Der Rohwert bleibt immer stehen; die Regeln setzen nur Status und verwendeten Kurs. Verwendet werden ok, korrigiert, vorlaeufig."""
import datetime as dt

SPRUNG = (0.8, 1.25)        # Tagesänderung außerhalb -> prüfen
ZURUECK = (0.95, 1.05)      # Folgetag wieder beim Vortag -> Eintagesausreißer
GROSS = (0.55, 1.8)         # großer Sprung -> Prüfpunkt "Split nicht gebucht?"
F100 = (50, 200)            # Verhältnis im Band -> Einheitenfehler Faktor 100
NORMAL = (0.67, 1.5)        # wieder im Rahmen des letzten guten Kurses
F100_TAGE = 5               # länger falsch -> Einheitenwechsel
GLEICH = 0.02               # so nah gilt ein neu gelieferter Kurs als derselbe wie der gespeicherte (Rundung der Quelle)
SPLIT_TAGE = 5              # gebuchter oder gemeldeter Split in diesem Abstand erklärt einen Sprung


def _f100(r):
    return F100[0] <= r <= F100[1] or F100[0] <= 1 / r <= F100[1]


def unechter_split(z, n):
    """Yahoo-"Split" nahe 1: Abspaltung oder Aktiendividende, keine Teilung."""
    return 0.8 < z / n < 1.25


def gleiche_waehrung(a, b):
    return (a or "").upper() == (b or "").upper()


def split_nah(tag, splits):
    d = dt.date.fromisoformat(tag)
    return any(abs((d - dt.date.fromisoformat(s)).days) <= SPLIT_TAGE for s in splits)


def split_faktor(verh, tag, splits):
    """Neuer durch gespeicherten Kurs eines Tages: das Verhältnis der jüngsten gemeldeten Splits (tag, z, n) nach diesem Tag, wenn es
    `verh` genau erklärt (sie fehlten beim Speichern); sonst 1."""
    g = 1.0
    if abs(verh - 1) > GLEICH:
        for _, z, n in reversed([s for s in splits if s[0] > tag]):
            g *= z / n
            if abs(verh / g - 1) <= GLEICH:
                return g
    return 1.0


def pruefe(punkte, splits=(), melden_ab=None):
    """punkte: [(tag, rohwert)] aufsteigend. Gibt ([(tag, status, kurs)], meldungen).
    meldungen: [{art, unterart, tag, text}] nur für Tage ab melden_ab (ältere Tage bekommen nur ihren Status)."""
    aus, meldungen = [], []
    letzter, i = None, 0

    def melde(art, unterart, tag, text):
        if melden_ab is None or tag >= melden_ab:
            meldungen.append({"art": art, "unterart": unterart, "tag": tag, "text": text})

    while i < len(punkte):
        tag, v = punkte[i]
        if letzter is None or split_nah(tag, splits):
            aus.append((tag, "ok", v))
            letzter, i = v, i + 1
            continue
        r = v / letzter
        if _f100(r):
            folge = punkte[i + 1:i + 1 + F100_TAGE]
            zurueck = next((m for m, (_, w) in enumerate(folge) if NORMAL[0] < w / letzter < NORMAL[1]), None)
            if zurueck is None and len(folge) == F100_TAGE:
                j = i
                while j < len(punkte) and _f100(punkte[j][1] / letzter):
                    aus.append((punkte[j][0], "gesperrt", punkte[j][1]))
                    j += 1
                melde("kurs_unplausibel", "einheitenwechsel", tag, "Einheit gewechselt (Faktor 100)? Kurse gesperrt.")
                i = j
                continue
            ende = i + 1 + (len(folge) if zurueck is None else zurueck)
            for t, w in punkte[i:ende]:
                aus.append((t, "korrigiert", w * 100 if w < letzter else w / 100))
            i = ende
            continue
        if not SPRUNG[0] <= r <= SPRUNG[1]:
            if i + 1 == len(punkte):
                aus.append((tag, "verdacht", v))
                i += 1
                continue
            if ZURUECK[0] <= punkte[i + 1][1] / letzter <= ZURUECK[1]:
                aus.append((tag, "ausreisser", letzter))
                i += 1
                continue
            if r <= GROSS[0] or r >= GROSS[1]:
                melde("kapitalmassnahme", "split_verdacht", tag, "Großer Kurssprung: Split oder Kapitalmaßnahme nicht gebucht?")
        aus.append((tag, "ok", v))
        letzter, i = v, i + 1
    return aus, meldungen


def handkurs_ok(k) -> bool:
    """Endliche Zahl größer 0 (auch NaN und Unendlich fallen am Vergleich durch); Grenze wie bei Yahoo-Kursen."""
    return isinstance(k, (int, float)) and not isinstance(k, bool) and 0 < k < 10**12

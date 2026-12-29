"""Was die Suchfelder der Kontobewegungen und der Belege gemeinsam haben: Suchwörter lesen (Text, Betrag, Tag) und die Wörter, unter
denen ein Papier zu finden ist. Ein Wort kann mehreres zugleich sein („2025“: Text, Betrag und Jahr); es trifft, wenn eines davon passt."""
import calendar
import datetime as dt
import re
from typing import NamedTuple

from lotwise.einlesen.bewegungen import suchform
from lotwise.kern.ableitung import _Papiere

HOECHSTENS = 10                          # so viele Wörter zählen
_VZ, _EURO = "[-+\u2212\u2013]", ("€", "eur", "euro")
# „12,50“, „12,5“, „12“, „12.5“, „1.234,56“, „1.234“; davor ein Vorzeichen, danach ein €
_BETRAG = re.compile(rf"({_VZ})?(?:(\d{{1,3}}(?:\.\d{{3}}){{1,3}}|\d{{1,12}})(?:,(\d\d?))?|(\d{{1,12}})\.(\d\d?))€?", re.ASCII)
_TAG = re.compile(r"(\d\d?)\.(\d\d?)\.(\d{4}|\d\d)?|(\d\d?)\.(\d\d?)", re.ASCII)
_MONAT, _JAHR = re.compile(r"(\d\d?)\.([12]\d{3})", re.ASCII), re.compile(r"[12]\d{3}", re.ASCII)


class Wort(NamedTuple):
    nr: int                              # Stelle im Suchtext, für Angaben je Wort
    text: str
    betrag: int | None = None            # Hundertstel; mit Vorzeichen nur, wenn eines getippt ist
    vorzeichen: bool = False
    tage: tuple[str, str] | None = None  # von und bis
    jahrestag: str | None = None         # „-MM-TT“ in jedem Jahr


def _betrag(w):
    m = _BETRAG.fullmatch(w)
    if not m:
        return None, False
    ganz, rest = (m[2].replace(".", ""), m[3]) if m[2] else (m[4], m[5])
    return (-1 if m[1] and m[1] != "+" else 1) * (int(ganz) * 100 + int((rest or "").ljust(2, "0"))), bool(m[1])


def _tage(w):
    """(von und bis, Tag in jedem Jahr); was es im Kalender nicht gibt, ist kein Tag."""
    try:
        if m := _TAG.fullmatch(w):
            tag, monat, jahr = int(m[1] or m[4]), int(m[2] or m[5]), m[3]
            if not jahr:
                return None, dt.date(2000, monat, tag).isoformat()[4:]                    # Schaltjahr: auch der 29.02.
            jahr = int(jahr) if len(jahr) == 4 else int(jahr) + (2000 if int(jahr) < 70 else 1900)
            t = dt.date(jahr, monat, tag).isoformat()
            return (t, t), None
        if m := _MONAT.fullmatch(w):
            jahr, monat = int(m[2]), int(m[1])
            return (dt.date(jahr, monat, 1).isoformat(), dt.date(jahr, monat, calendar.monthrange(jahr, monat)[1]).isoformat()), None
    except ValueError:                   # auch calendar.IllegalMonthError
        return None, None
    return ((f"{w}-01-01", f"{w}-12-31") if _JAHR.fullmatch(w) else None), None


def worte(q) -> list[Wort]:
    """Die Suchwörter. Ein Vorzeichen oder „€“ für sich gehört zum Betrag daneben und ist dann kein eigenes Wort."""
    roh, aus, vz = suchform(q).split()[:HOECHSTENS], [], ""
    zahl = [_betrag(w)[0] is not None for w in roh] + [False]
    for i, w in enumerate(roh):
        if w in _EURO and (zahl[i + 1] or i and zahl[i - 1]):
            continue
        if re.fullmatch(_VZ, w) and zahl[i + 1] and roh[i + 1][0].isdigit():
            vz = w
            continue
        betrag, mit = _betrag(vz + w)
        aus.append(Wort(i, w.removesuffix("€") if betrag is not None else w, betrag, mit, *_tage(w)))
        vz = ""
    return aus


def kennungen(con, typen=("isin", "wkn", "name")) -> dict[int, list]:
    """{Papier: Name, ISIN und WKN, dazu seine Kennungen dieser Arten}. Zwei Abfragen: Sie gehören in einen lesestand.abschnitt."""
    aus = {r[0]: [x for x in r[1:] if x] for r in con.execute("SELECT id, name, isin, wkn FROM papier").fetchall()}
    for p, kennung in con.execute(f"SELECT papier_id, kennung FROM papier_kennung WHERE typ IN ({','.join('?' * len(typen))})", typen):
        aus[p].append(kennung)
    return aus


def papiere(con) -> dict[int, str]:
    """{Papier: Name, ISIN und WKN, auch frühere, in der Form der Suche}; nach einem Umtausch auch die des neuen Papiers (dort zeigt
    das Depot alte Käufe; welcher Umtausch gilt, sagt der Rechenkern). Drei Abfragen."""
    eigen = kennungen(con)
    neu = {alt: w[2] for alt, w in _Papiere(con.execute("""SELECT * FROM buchung b WHERE art = 'kennungswechsel' AND aktiv = 1 AND storno_von IS NULL
        AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1) ORDER BY id""").fetchall(), []).wechsel.items()}
    aus = {}
    for p in eigen:
        kette, q = {}, p                 # jedes einmal, auch wenn Papiere im Kreis getauscht sind
        while q is not None and q not in kette:
            kette[q] = True
            q = neu.get(q)
        aus[p] = suchform(" ".join(x for k in kette for x in eigen[k]))
    return aus

"""GET /api/depot (api_formate.md 3): ganzer Stand in einem Stück, gzip, im Speicher gehalten bis zum nächsten Schreibvorgang.
ETag = datenstand, Anwendungsversion, Nutzer und Tag; gebaut in EINEM Lese-Schnappschuss, damit Inhalt und ETag zusammenpassen."""
import datetime as dt
import hashlib
import json
import zlib
from concurrent.futures import ThreadPoolExecutor
from itertools import islice

from lotwise import db, lesestand
from lotwise.ausgabe import belegt, kontofluss
from lotwise.einlesen import papier_selbst
from lotwise.kern import buchen
from lotwise.kern.ableitung import ableiten
from lotwise.kern.buchen import kein_kurs
from lotwise.kurse import indizes, reihen, stammdaten
from lotwise.kurse.reihen import bezugstag, letzter_kurstag, veraltet

GZIP_STUFE = 1          # gut 5-mal schneller als 6 bei kaum größerer Antwort (die Zahlen selbst lassen sich kaum packen)
KURS_STELLEN = 12       # gültige Stellen je Kurs in der Antwort (json_text)
KURS_FORMAT = f"%.{KURS_STELLEN}g"
REIHEN_JE_TEIL = 20     # Kursreihen je Stück der Antwort (rund 700 kB Text): so läuft das Packen neben dem Schreiben her
PAPIERFELDER = ("isin", "wkn", "bankname", "name", "land", "art", "anlageklasse", "branche", "waehrung", "kursquelle", "basiswert")


def stand_tag(con, heute) -> str:
    """Bis zu diesem Tag rechnet der Browser: der letzte Kurstag oder, wenn später noch gebucht wurde, der Tag der letzten
    Buchung (höchstens heute). Sonst fehlte ein Kauf nach dem letzten Kurs in allen Zahlen, während ein Verkauf schon zählt.
    Von wann die Kurse sind, sagen `kursstand` und GET /api/status (kurse.bis), nicht dieser Tag."""
    kurs = letzter_kurstag(con)
    if kurs is None:
        return heute
    return max(kurs, con.execute("SELECT max(datum) FROM buchung WHERE aktiv = 1 AND datum <= ?", (heute,)).fetchone()[0] or kurs)


def daten(con, version, heute=None) -> dict:
    """Inhalt der Antwort, in einem Lese-Abschnitt: was mehrere Teile brauchen (die Buchungen), wird einmal gelesen."""
    with lesestand.abschnitt(con):
        return _daten(con, version, heute)


def _daten(con, version, heute):
    heute = heute or dt.date.today().isoformat()
    stand = stand_tag(con, heute)
    tage = reihen.tage(bis=stand)
    if tage and tage[-1] < stand:       # Stand am Wochenende: der letzte Tag des Verlaufs ist immer der Stand
        tage.append(stand)
    e = ableiten(con, kein_kurs)        # die Ableitung braucht keinen Kurs (Werte sind festgeschrieben): kein zweiter Kursspeicher
    r = reihen.alle(con, tage)          # nach der Ableitung: nimmt deren Buchungen
    bezug = bezugstag(con, heute)
    for s in r["kursstand"].values():
        s["veraltet"] = veraltet(s["datum"], s["quelle"], bezug)
    prozent = {p for (p,) in con.execute("SELECT DISTINCT papier_id FROM buchung WHERE einheit = 'prozent'")}
    neu = papier_selbst.ungeprueft(con)
    papiere = {p["isin"]: {**{k: p[k] for k in PAPIERFELDER}, "region": stammdaten.region(p["land"]), "hat_marktkurs": p["kursquelle"] == "yahoo",
                           "einheit": "prozent" if p["id"] in prozent else "stueck", **({"ungeprueft": True} if p["id"] in neu else {})}
               for p in con.execute(f"SELECT * FROM papier p WHERE ist_index = 0 AND NOT {buchen.AUFGEGANGEN} ORDER BY isin")}
    fluss = kontofluss.versuchen(con, e.tranchen)
    belegt.ergaenzen(con, e.tranchen, papiere, e.ohne_papier)
    return {"version": version, "datenstand": db.datenstand(con), "stand": stand, "folge": e.folge, "tage": tage,
            "papiere": papiere, "kurse": r["kurse"], "kursstand": r["kursstand"], "index": r["index"], "index_standard": indizes.standard_name(con), "splits": r["splits"],
            "konto": e.konto, "ohne_papier": e.ohne_papier, "tranchen": e.tranchen, "hinweise": e.hinweise, "kontofluss": fluss,
            "muster": bool(db.einstellung(con, "muster", False))}


def etag(datenstand, version, nutzer_id, heute=None):
    """Teil je Nutzer gehasht: verrät die Kontokennung nicht, unterscheidet aber jedes Konto. Der Tag gehört dazu: der Stand
    kann ohne Schreibvorgang weiterrücken (vordatierte Buchung, Depot ohne Kurse)."""
    teil = f"{nutzer_id}|{heute or dt.date.today().isoformat()}"
    return f'"{datenstand}-{version}-{hashlib.sha256(teil.encode()).hexdigest()[:12]}"'


def antwort(con, version, nutzer_id, heute=None) -> tuple[str, bytes]:
    """(ETag, gzip-JSON) aus einem Schnappschuss der Datenbank."""
    heute = heute or dt.date.today().isoformat()      # einmal: Inhalt und ETag gelten auch um Mitternacht für denselben Tag
    con.execute("BEGIN")
    try:
        d = daten(con, version, heute)
    finally:
        con.execute("ROLLBACK")
    return etag(d["datenstand"], version, nutzer_id, heute), _gepackt(_teile(d))


def _gepackt(teile) -> bytes:
    """gzip in einem zweiten Faden, während hier der nächste Teil geschrieben wird (zlib gibt die Sperre des Interpreters frei).
    Der ganze Text steht so auch nie am Stück im Speicher."""
    z = zlib.compressobj(GZIP_STUFE, zlib.DEFLATED, zlib.MAX_WBITS | 16)      # | 16: gzip, ohne Uhrzeit im Kopf
    with ThreadPoolExecutor(1) as faden:
        stuecke = [faden.submit(z.compress, t) for t in teile]
        stuecke.append(faden.submit(z.flush))
        return b"".join(s.result() for s in stuecke)


def json_text(d) -> bytes:
    """JSON wie json.dumps (kompakt, UTF-8, ohne NaN), nur die Kursreihen (`kurse`, `index`) mit KURS_STELLEN gültigen Stellen
    statt bis zu 17. Hinten tragen die Kurse nur Rechenrauschen (Yahoo liefert rund 7 gültige Stellen, Umrechnung und Teilung
    machen 17 daraus); so ist die Antwort ein Fünftel kleiner und schneller geschrieben. Abweichung je Kurs höchstens das
    5e-12-Fache: bei 1 Mio. € Marktwert höchstens 0,0005 Cent."""
    return b"".join(_teile(d))


def _teile(d):
    """json_text in Stücken, eines nach dem anderen geschrieben."""
    trenner = "{"
    for k, v in d.items():
        yield (trenner + _text(k) + ":").encode()
        trenner = ","
        if k in ("kurse", "index"):
            for i in range(0, len(v), REIHEN_JE_TEIL):
                yield (",{"[not i] + ",".join(_text(name) + ":" + _reihe(r) for name, r in islice(v.items(), i, i + REIHEN_JE_TEIL))).encode()
            yield b"}" if v else b"{}"
        else:
            yield _text(v).encode()
    yield b"}"


def _text(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _reihe(r):
    leer = next((i for i, x in enumerate(r) if x is not None), len(r))       # vor dem ersten Kurs nichts, danach jeder Tag
    werte = tuple(r[leer:])
    if None in werte:
        s = "[" + ",".join(["null" if x is None else KURS_FORMAT % x for x in r]) + "]"
    else:                                                                    # ein Format für die ganze Reihe: schneller, gleiches Ergebnis
        s = "[" + ",".join(["null"] * leer + [KURS_FORMAT] * len(werte)) % werte + "]"
    if "nan" in s or "inf" in s:          # wie allow_nan=False: nie ungültiges JSON ausliefern
        raise ValueError("Kurs ist keine endliche Zahl")
    return s

"""Import von CSV-Dateien als Stapel (api_formate 11a).

Grundregel: Eine Datei wird nie geraten. Was nicht eindeutig ist, wird Frage oder `nicht_lesbar` mit Grund; jede Datenzeile hat
genau ein Ergebnis.

Ablauf: `lesen` erkennt Format, Zeichensatz, Trenner und liest jede Zeile (datei_*.py). `vorschau` ordnet jede Zeile in einer
Transaktion ein, die am Ende zurückgerollt wird: Depot und Papier finden (unbekannte Papiere als Platzhalter), bei PP Stück aus
heutiger Stückelung zurückrechnen, dieselbe Prüfung wie bei Handeingaben (buchen.aus_api) und eine eigene, strengere Doppelprüfung
als beim Beleg (kandidaten.py bleibt für Belege):
- `schon_gebucht` nur bei gleichem Depot, Papier, Tag, Art (bei PP/Wealthfolio auch die Art, die das Format nicht unterscheiden
  kann), Stück und Betrag auf den Cent; jede vorhandene Buchung höchstens einmal, in der Reihenfolge der Datei.
- alles Ähnliche (gleiches Papier in einem Fenster von 5 bzw. 10 Tagen, auch in einem anderen Depot, auch storniert; gleicher Betrag
  bei anderem Papier oder bis 40 Tage) und gleiche Zeilen derselben Datei sind `doppelt_verdacht`.
- Liegt eine PP-Zeile vor einem Umtausch in ihr Papier, gilt sie als gebucht, wenn das damalige Papier am Tag genau diese Buchung
  hat (Stück umgerechnet); sonst fragt die Vorschau, auf welches Papier gebucht wird.
Gesucht wird über einen Index je Papier und Tag. Neue Zeilen werden am Ende probeweise eingefügt, damit der Überverkauf aller neuen
Zeilen bekannt ist. Das Ergebnis der Vorschau bleibt kurz im Speicher: hat sich der datenstand nicht geändert, ordnet die Übernahme
nicht noch einmal ein.
`uebernehmen` prüft den datenstand der Vorschau, legt die bestätigten Papiere und nötigen Depots an und bucht die Auswahl
(alles oder nichts, Überverkauf erst am Ende geprüft). Dieselbe Datei später noch einmal: ausgewählte weitere Zeilen kommen in denselben
Stapel. `zuruecknehmen` stellt den Stand vor dem Stapel her, mit den von ihm angelegten und sonst unbenutzten Papieren und Depots."""
import bisect
import collections
import datetime as dt
import hashlib
import json
import re
import sqlite3
import threading
import time
import zlib
from dataclasses import dataclass
from fractions import Fraction

from lotwise import db, plaetze
from lotwise.einlesen import bewegungen, datei_gemeinsam as g, datei_lotwise, datei_pp, datei_wealthfolio, kontobuchungen
from lotwise.kern import ableitung, buchen, kandidaten
from lotwise.kern.ableitung import ABGANG, ERTRAG, KONTO
from lotwise.kern.buchen import Konflikt, Regelverstoss, Ungueltig, genannt, zitat
from lotwise.kern.regeln import FELDER, TEXT_LAENGE, zu_lang
from lotwise.kurse import stammdaten
from lotwise.zahlen import e6, euro, rund_e6, stueck

CSV_FORMATE = ("lotwise", "pp-depot", "pp-konto", "wealthfolio")
ERGEBNISSE = ("neu", "schon_gebucht", "doppelt_verdacht", "nicht_lesbar", "papier_unbekannt", "uebersprungen")
WAEHLBAR = ("neu", "schon_gebucht", "doppelt_verdacht", "papier_unbekannt")
OPTIONEN = {"dezimal": ("komma", "punkt"), "datum": ("tag_monat", "monat_tag"), "einheit": ("prozent", "stueck"),
            "waehrung": ("papier", "eur"), "betrag_kurs": ("betrag", "errechnet"), "umtausch": ("damalig", "datei")}
MAX_BYTES = 10 * 2**20
GROSS_AB = 128 * 2**10        # Bytes: Eine größere Datei braucht beim Einordnen bis zu 140 MiB und dafür einen großen Platz (lotwise/plaetze.py)
NEUE_DEPOTS = 50              # so viele Depots legt eine Datei höchstens an
VORSCHLAG_FRIST = 15          # Sekunden Stammdaten-Suche je Vorschau; danach gilt der Name aus der Datei
PAPIERFELDER = ("isin", "name", "wkn", "waehrung", "art", "land", "branche", "anlageklasse", "kursquelle", "symbol", "boerse")
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
FREMD = ("pp-depot", "pp-konto", "wealthfolio")
GLEICHWERTIG = {"einlieferung": {"einlieferung", "wahldividende", "bezug", "abspaltung"},   # was PP/Wealthfolio nicht unterscheiden
                "verkauf": {"verkauf", "rueckgabe", "rueckzahlung", "knockout"}}
TAGE, TAGE_WEIT, LOCKER_TAGE = 5, 10, 40
WEIT = ("split", "kennungswechsel", "abspaltung", "bezug", "knockout")
GRUND = {"passt": "gleicher Vorgang (Depot, Papier, Tag, Art, Stück, Betrag)",
         "umtausch": "gleicher Vorgang beim damaligen Papier vor dem Umtausch",
         "gleich": "gleiche Zeile in derselben Datei", "aehnlich": "ähnlicher Vorgang: derselbe?",
         "anderes_depot": "gleicher oder ähnlicher Vorgang in einem anderen Depot", "storniert": "ähnlich einer stornierten Buchung",
         "andere_art": "gleicher Betrag und Tag, aber andere Art: derselbe Vorgang?",
         "locker": "gleiche Stückzahl und gleicher Betrag bei anderem Papier oder Datum: Tippfehler?",
         "verbraucht": "gleicher Vorgang, aber diese Buchung passt schon zu einer anderen Zeile der Datei"}
VERLOREN = {"lotwise": ["Belege und Verlauf", "Stornos (Storno und Original fehlen beide)", "Zuordnung gekaufter Bezugsrechte zum Bezug",
                        "bei Buchungen mit bestätigter Abweichung das Brutto (wird aus dem Netto gerechnet)"],
            **datei_pp.VERLOREN, "wealthfolio": datei_wealthfolio.VERLOREN}
ZEILENFEHLER = (ValueError, ArithmeticError)   # kaputte Werte einer Zeile werden nicht_lesbar, nie 500
_VORSCHAUEN = collections.OrderedDict()        # (Datenbank, sha256, Antworten) -> (datenstand, Zeilen gepackt: _packen)
_merken_sperre = threading.Lock()              # alle Konten teilen sich _VORSCHAUEN, die Schreibsperre gilt nur je Konto
VORSCHAUEN_BYTES = 8 * 2**20                   # alle zusammen; eine Datei mit 20.000 Zeilen braucht rund 1 MiB


@dataclass
class Datei:
    format: str
    sha256: str
    zeilen: list
    fragen: list
    optionen: dict


def _text_ok(s):
    return isinstance(s, str) and "\0" not in s and not any(0xD800 <= ord(ch) <= 0xDFFF for ch in s)


def _optionen(optionen):
    if optionen is None:
        return {}
    betraege = optionen.get("betraege") if isinstance(optionen, dict) else None      # {Zeile: Betrag}: der eigene Betrag je Zeile zu betrag_kurs
    if betraege is not None and (not isinstance(betraege, dict) or not all(
            isinstance(k, str) and k.isdecimal() and isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 10**12 for k, v in betraege.items())):
        raise Regelverstoss("Antworten unbekannt.", {"betraege": "je Zeile ein Betrag größer 0"})
    if not isinstance(optionen, dict) or any(k not in OPTIONEN or not isinstance(v, str) or v not in OPTIONEN[k]
                                             for k, v in optionen.items() if k != "betraege"):
        raise Regelverstoss("Antworten unbekannt.", {"optionen": "; ".join(f"{k}: {'|'.join(v)}" for k, v in OPTIONEN.items())})
    return optionen


def erkennen(kopf, daten) -> str | None:
    if datei_wealthfolio.erkennt(kopf):
        return "wealthfolio"
    if f := datei_pp.erkennt(kopf, daten):
        return f
    return "lotwise" if datei_lotwise.erkennt(kopf, daten) else None


def lesen(roh: bytes, format=None, optionen=None, zeitzone="Europe/Berlin") -> Datei:
    """CSV-Datei lesen; Fehler der Datei als Regelverstoss (422), Fehler einzelner Zeilen stehen in den Zeilen."""
    if len(roh) > MAX_BYTES:
        raise Regelverstoss("Datei zu groß.", {"datei": f"höchstens {MAX_BYTES // 2**20} MiB"})
    if format is not None and format not in CSV_FORMATE:
        raise Regelverstoss("Format unbekannt.", {"format": "erlaubt: " + ", ".join(CSV_FORMATE)})
    optionen = _optionen(optionen)
    try:
        text = g.entschluesseln(roh)
        kopf, daten = g.tabelle(text)
    except g.Unlesbar as e:
        raise Regelverstoss("Datei nicht lesbar: " + e.grund, {"datei": e.grund}) from None
    format = format or erkennen(kopf, daten)
    if format is None:
        raise Regelverstoss("Format nicht erkannt: Spalten passen zu keinem bekannten Format.", {"format": "nicht erkannt"})
    if format == "lotwise":
        zeilen, fragen = datei_lotwise.zeilen(kopf, daten, optionen)
    elif format == "wealthfolio":
        zeilen, fragen = datei_wealthfolio.zeilen(kopf, daten, optionen, zeitzone, g.trenner(text))
    else:
        zeilen, fragen = datei_pp.zeilen(kopf, daten, format, optionen)
    return Datei(format, hashlib.sha256(roh).hexdigest(), zeilen, fragen, optionen)


# --- Depot und Papier ---

def _neues_depot(c, name, angelegt):
    if len(angelegt["depots"]) >= NEUE_DEPOTS:
        raise Regelverstoss(f"Die Datei legt mehr als {NEUE_DEPOTS} neue Depots an. Prüfe die Spalte mit dem Depot.",
                            {"datei": f"höchstens {NEUE_DEPOTS} neue Depots je Datei"})
    ids = {r[0] for r in c.execute("SELECT id FROM depot")}
    did = "eigen" if "eigen" not in ids else next(f"depot{n}" for n in range(2, 10**6) if f"depot{n}" not in ids)
    c.execute("INSERT INTO depot(id, name) VALUES (?, ?)", (did, name[:100]))
    angelegt["depots"].append(did)
    return did


def _depot(c, name, hin, angelegt):
    if name:
        r = c.execute("SELECT id FROM depot WHERE lower(name) = lower(?) OR id = ?", (name, name)).fetchone()
        if r:
            return r[0]
        hin.append(f"Depot {zitat(name)} wird angelegt")
        return _neues_depot(c, name, angelegt)
    ids = [r[0] for r in c.execute("SELECT id FROM depot")]
    if len(ids) > 1:
        raise g.Unlesbar("Depot fehlt: es gibt mehrere Depots, bitte die Spalte Depot füllen", spalte="Depot")
    if ids:
        return ids[0]
    hin.append("Depot „Eigenes Depot“ wird angelegt")
    return _neues_depot(c, "Eigenes Depot", angelegt)


def _papier(c, k, spalte, platzhalter):
    """(papier_id, heutige ISIN, neu). Unbekannte ISIN: Platzhalter (in der Vorschau zurückgerollt); platzhalter sammelt sie,
    damit auch spätere Zeilen desselben Papiers als neu gelten."""
    if k.get("isin"):
        if not ISIN.fullmatch(k["isin"]):
            raise g.Unlesbar(f"{zitat(k['isin'][:20])} ist keine ISIN", spalte=spalte)
        pid = buchen.papier_id(c, k["isin"])
        if pid is not None and k["isin"] in platzhalter:
            return pid, k["isin"], True
        if pid is None:
            if not _text_ok(k.get("name") or ""):
                raise g.Unlesbar("Name mit unzulässigen Zeichen", spalte="Papiername")
            name = (k.get("name") or k["isin"])[:200]
            w = k.get("waehrung") if re.fullmatch(r"[A-Z]{3}", k.get("waehrung") or "") else "EUR"
            pid = c.execute("INSERT INTO papier(isin, name, wkn, waehrung, kursquelle) VALUES (?, ?, ?, ?, 'hand')",
                            (k["isin"], name, (k.get("wkn") or None) and k["wkn"][:20], w)).lastrowid
            platzhalter.add(k["isin"])
            return pid, k["isin"], True
    elif k.get("wkn") or k.get("symbol"):
        typ = "wkn" if k.get("wkn") else "symbol"
        r = c.execute(f"SELECT id FROM papier p WHERE {typ} = ? AND ist_index = 0 AND NOT {buchen.AUFGEGANGEN}", (k[typ],)).fetchone() or \
            c.execute("""SELECT k.papier_id FROM papier_kennung k JOIN papier p ON p.id = k.papier_id
                         WHERE k.typ = ? AND k.kennung = ? AND p.ist_index = 0""", (typ, k[typ])).fetchone()
        if r is None:
            raise g.Unlesbar(f"{typ.upper() if typ == 'wkn' else 'Symbol'} {zitat(k[typ][:20])} unbekannt: Papier unter Einstellungen "
                             "anlegen oder ISIN angeben", spalte="WKN" if typ == "wkn" else "Symbol")
        pid = r[0]
    else:
        return None, None, False
    return pid, c.execute("SELECT isin FROM papier WHERE id = ?", (pid,)).fetchone()[0], False


def _vorgaenger(pap, pid, datum):
    """Papiere, die nach `datum` per Umtausch in pid aufgegangen sind (die ganze Kette zurück)."""
    aus, offen = [], [pid]
    while offen:
        p = offen.pop()
        for alt, w in pap.wechsel.items():
            if w[2] == p and w[0] > datum and alt not in aus:
                aus.append(alt)
                offen.append(alt)
    return aus


class _Kontext:
    def __init__(self, c, datei, vorschlaege=None):
        self.c, self.datei, self.optionen, self.vorschlaege = c, datei, datei.optionen, vorschlaege or {}
        self.platzhalter, self.angelegt = set(), {"depots": [], "papiere": []}
        self.pap = ableitung._Papiere(ableitung._buchungen(c)[0], [])
        self.bestand, self.lauf = _Bestand(c), kontobuchungen.Lauf(c)


def _api(ctx, z: g.Zeile):
    """Zeile -> (API-Buchung, neue ISINs, Hinweise, papier_id, Vorgänger [(papier_id, isin, stueck_e6, faktor)], heute).
    heute = (Stück der Datei in Millionsteln heutiger Stückelung, Faktor) bei PP, sonst None. Wirft g.Unlesbar."""
    c, hin = ctx.c, list(z.hinweise)
    k = z.kennung
    if k.get("isin") and not k.get("waehrung") and (ctx.vorschlaege.get(k["isin"]) or {}).get("waehrung"):
        k = {**k, "waehrung": ctx.vorschlaege[k["isin"]]["waehrung"]}   # Währung aus dem Vorschlag: die Frage kommt schon in der Vorschau
    pid, isin, neu = _papier(c, k, "ISIN", ctx.platzhalter)
    gpid, gisin, gneu = _papier(c, z.gegen, "Gegenpapier", ctx.platzhalter) if z.gegen else (None, None, False)
    api = {k: v for k, v in z.buchung.items() if not k.startswith("_")}
    if len(api.get("notiz") or "") > TEXT_LAENGE["notiz"]:      # alte, längere Notiz aus dem eigenen Export
        api["notiz"] = api["notiz"][:TEXT_LAENGE["notiz"] - 1] + "…"
        hin.append("Notiz auf 2.000 Zeichen gekürzt")
    api.update(quelle="datei", depot=_depot(c, z.depot, hin, ctx.angelegt))
    if isin:
        api["isin"] = isin
    if gisin:
        api["gegen_isin"] = gisin
    if ctx.datei.format == "lotwise":
        p = c.execute("SELECT waehrung, art FROM papier WHERE id = ?", (pid,)).fetchone() if pid else None
        hin += datei_lotwise.ergaenzen(api, dict(p) if p else {"waehrung": z.kennung.get("waehrung")}, ctx.optionen, z.nr)
    elif ctx.datei.format == "wealthfolio" and pid and api.get("kurs") is not None and (
            api.get("einheit") == "prozent" or c.execute("SELECT art FROM papier WHERE id = ?", (pid,)).fetchone()[0] == "Anleihe"):
        api.update(einheit="prozent", kurs=round(api["kurs"] * 100, 10))   # dort je 1 € Nennwert, hier in Prozent (reihen.py teilt)
    vorgaenger, heute_ = [], None
    if z.buchung.get("_abweichung"):
        api["abweichung_bestaetigt"] = True   # Brutto und Netto gelten beide (Export bestätigt die Abweichung)
    if z.heutig and pid and api.get("stueck") is not None:
        try:
            heute = Fraction(e6(api["stueck"]))
        except ValueError:
            raise g.Unlesbar("mehr als 6 Nachkommastellen", spalte="Stück") from None
        f = ctx.pap.faktor(pid, api["datum"])
        heute_ = (int(heute), f)
        if f != 1:
            api["stueck"] = stueck(rund_e6(heute / f))
            hin.append("Stück auf die Stückelung am Tag umgerechnet (Split danach)" + ("" if (heute / f).denominator == 1 else ", gerundet"))
        for alt in _vorgaenger(ctx.pap, pid, api["datum"]):
            fa = ctx.pap.faktor(alt, api["datum"])
            vorgaenger.append((alt, c.execute("SELECT isin FROM papier WHERE id = ?", (alt,)).fetchone()[0], rund_e6(heute / fa), fa))
    return api, {i for i, n in ((isin, neu), (gisin, gneu)) if n}, hin, pid, vorgaenger, heute_


def _fehlertext(fehler):
    return "; ".join(f"{FELDER[k][2] if k in FELDER else k}: {v}" for k, v in fehler.items())


def _unlesbar(z, grund, spalte=None):
    return {"nr": z.nr, "ergebnis": "nicht_lesbar", "grund": f"Spalte {spalte}: {grund}" if spalte else grund, "spalte": spalte,
            "roh": z.roh, "zeile": z}


# --- Doppelprüfung des Dateiimports ---

def _tag(t, n):
    return (dt.date.fromisoformat(t) + dt.timedelta(n)).isoformat()


def _nah(a, b):
    """5 % oder 25 Euro (wie bei Belegen, kandidaten.py)."""
    return a is not None and b is not None and (abs(a - b) <= 2500 or 100 * abs(a - b) <= 5 * max(abs(a), abs(b)))


_betraege = kandidaten.betraege


class _Bestand:
    """Vorhandene wirksame Buchungen (ohne Stornos), Index je (Papier, Tag) und nach Tag sortiert je Papier und gesamt."""

    def __init__(self, c):
        storniert = {r[0] for r in c.execute("SELECT storno_von FROM buchung WHERE aktiv = 1 AND storno_von IS NOT NULL")}
        self.beleg = {r[0] for r in c.execute("SELECT DISTINCT buchung_id FROM beleg_bezug WHERE rolle IN ('haupt','teil')")}
        self.isin = dict(c.execute("SELECT id, isin FROM papier").fetchall())
        self.alle = []
        for r in c.execute("""SELECT id, depot_id, papier_id, art, unterart, datum, zeit, ex_tag, stueck_e6, netto_ct, brutto_ct, verh_z, quelle,
                                     verh_n, gegen_papier_id, stapel_id FROM buchung WHERE aktiv = 1 AND storno_von IS NULL
                              ORDER BY datum, id"""):
            self.alle.append({**dict(r), "storniert": r["id"] in storniert})
        self.genau = collections.defaultdict(list)
        self.je_papier = collections.defaultdict(list)
        for d in self.alle:
            self.genau[(d["papier_id"], d["datum"])].append(d)
            self.je_papier[d["papier_id"]].append(d)
        self.tage = {p: [d["datum"] for d in liste] for p, liste in self.je_papier.items()}
        self.alle_tage = [d["datum"] for d in self.alle]

    def fenster(self, pid, datum, n):
        liste, tage = (self.je_papier.get(pid, []), self.tage.get(pid, [])) if pid is not False else (self.alle, self.alle_tage)
        return liste[bisect.bisect_left(tage, _tag(datum, -n)):bisect.bisect_right(tage, _tag(datum, n))]


def _gleich(z, d, format, heute=None):
    """Genau derselbe Vorgang. heute=(Stück heutiger Stückelung, Faktor): PP rundet die heutige Stückzahl; gleich ist dann, was
    vorwärts gerechnet genau die Zahl der Datei ergibt."""
    if d["storniert"] or d["depot_id"] != z["depot_id"]:
        return False
    if d["art"] != z["art"] and not (format in FREMD and d["art"] in GLEICHWERTIG.get(z["art"], ())):
        return False
    if d["netto_ct"] != z.get("netto_ct"):
        return False
    if d["stueck_e6"] != z.get("stueck_e6") and not (heute and d["stueck_e6"] is not None
                                                     and rund_e6(d["stueck_e6"] * heute[1]) == heute[0]):
        return False
    if z["art"] in KONTO and d["unterart"] != z.get("unterart"):
        return False
    return z["art"] not in ("split", "kennungswechsel") or \
        (d["verh_z"], d["verh_n"], d["gegen_papier_id"]) == (z.get("verh_z"), z.get("verh_n"), z.get("gegen_papier_id"))


def _abstand(z, d):
    ertrag = z["art"] in ERTRAG or d["art"] in ERTRAG
    tage_z = [x for x in (z["datum"], z.get("ex_tag") if ertrag else None) if x]
    tage_d = [x for x in (d["datum"], d["ex_tag"] if ertrag else None) if x]
    return min(abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days) for a in tage_z for b in tage_d)


def _aehnlich(z, d):
    """Stufe, wenn d dem Vorgang z ähnelt (gleiches Papier), sonst None."""
    r = kandidaten.richtung(z["art"])
    fenster = TAGE_WEIT if z["art"] in WEIT or d["art"] in WEIT else TAGE
    if _abstand(z, d) > fenster:
        return None
    if kandidaten.gruppe(d["art"]) != kandidaten.gruppe(z["art"]):
        if kandidaten.eigenstaendig(z["art"], d["art"], d.get("quelle")):
            return None                  # Kapitalrückzahlung und Dividende am selben Tag: zwei Vorgänge
        if r in ("ertrag", "konto") and kandidaten.richtung(d["art"]) in ("ertrag", "konto") and \
                any(_nah(a, b) for a in _betraege(z) for b in _betraege(d)) and (z.get("netto_ct") or 0) * (d["netto_ct"] or 0) >= 0:
            return "andere_art"
        return None
    if r == "massnahme":
        passt = d["art"] == z["art"]
    elif r in ("zugang", "abgang"):
        passt = d["stueck_e6"] == z.get("stueck_e6") or any(_nah(a, b) for a in _betraege(z) for b in _betraege(d))
    else:
        passt = (z.get("netto_ct") or 0) * (d["netto_ct"] or 0) >= 0 and any(_nah(a, b) for a in _betraege(z) for b in _betraege(d))
    if not passt:
        return None
    return "storniert" if d["storniert"] else "anderes_depot" if d["depot_id"] != z["depot_id"] else "aehnlich"


def _locker(z, d):
    r = kandidaten.richtung(z["art"])
    if r not in ("zugang", "abgang", "ertrag") or kandidaten.gruppe(d["art"]) != kandidaten.gruppe(z["art"]) or d["storniert"]:
        return False
    if r != "ertrag" and d["stueck_e6"] != z.get("stueck_e6"):
        return False
    return (z.get("netto_ct") or 0) * (d["netto_ct"] or 0) >= 0 and any(_nah(a, b) for a in _betraege(z) for b in _betraege(d))


def _treffer(ctx, d, stufe, z):
    return {"buchung_id": d["id"], "art": d["art"], "isin": ctx.bestand.isin.get(d["papier_id"]), "datum": d["datum"],
            "stueck": stueck(d["stueck_e6"]), "netto": euro(d["netto_ct"]), "depot": d["depot_id"], "mit_beleg": d["id"] in ctx.bestand.beleg,
            "abstand_tage": _abstand(z, d), "stufe": stufe, "grund": GRUND[stufe]}


def _vergleichen(ctx, z, verbraucht, vorgaenger, heute=None):
    """(Ergebnis-Treffer, genau passende Buchung oder None)."""
    b, fmt = ctx.bestand, ctx.datei.format
    genau = [d for d in b.genau.get((z["papier_id"], z["datum"]), []) if _gleich(z, d, fmt, heute)]
    frei = [d for d in genau if d["id"] not in verbraucht]
    stufe = "passt"
    if not frei:
        for alt, _, _, fa in vorgaenger:
            frei = [d for d in b.genau.get((alt, z["datum"]), []) if d["id"] not in verbraucht
                    and _gleich({**z, "papier_id": alt}, d, fmt, (heute[0], fa))]   # vorwärts gerechnet = Stück der Datei
            if frei:
                stufe = "umtausch"
                break
    if frei:
        bester = min(frei, key=lambda d: (d["zeit"] != z.get("zeit"), d["id"]))
        return [_treffer(ctx, bester, stufe, z)], bester
    treffer = [_treffer(ctx, d, "verbraucht", z) for d in genau]
    gesehen = {d["id"] for d in genau}
    if z["papier_id"] is not None or z["art"] in KONTO:
        weite = TAGE_WEIT + (40 if z["art"] in ERTRAG else 0)   # Erträge auch über den Ex-Tag
        for d in b.fenster(z["papier_id"], z["datum"], weite):
            if d["id"] not in gesehen and (s := _aehnlich(z, d)):
                treffer.append(_treffer(ctx, d, s, z))
                gesehen.add(d["id"])
    if not treffer:
        for d in b.fenster(False, z["datum"], LOCKER_TAGE):
            if d["id"] not in gesehen and (d["papier_id"] != z["papier_id"] or _abstand(z, d) > TAGE_WEIT) and _locker(z, d):
                treffer.append(_treffer(ctx, d, "locker", z))
    return sorted(treffer, key=lambda t: (t["abstand_tage"], t["buchung_id"])), None


def _pseudo(c, api, pid):
    """Split oder Umtausch, den aus_api wegen eines vorhandenen am selben Tag ablehnt: Zeile nur für den Vergleich."""
    gpid = buchen.papier_id(c, api["gegen_isin"]) if api.get("gegen_isin") else None
    return {"depot_id": api["depot"], "papier_id": pid, "art": api["art"], "datum": api["datum"], "zeit": None, "ex_tag": None,
            "stueck_e6": None, "netto_ct": None, "brutto_ct": None, "unterart": None, "verh_z": api.get("verh_z"),
            "verh_n": api.get("verh_n"), "gegen_papier_id": gpid}


def _konto(ctx, z, hin) -> dict:
    """Einzahlung oder Auszahlung -> Werte der Buchung mit der Id ihres Bankkontos; ein unbekanntes entsteht (in der Vorschau zurückgerollt)."""
    c, k = ctx.c, z.konto
    if not all(_text_ok(k[x] or "") for x in ("name", "notiz")):
        raise g.Unlesbar("Name oder Notiz mit unzulässigen Zeichen", spalte="Konto")
    try:
        buchen._datum(k["datum"])
    except ValueError as e:
        raise g.Unlesbar(str(e), spalte="Datum") from None
    try:
        i, name, w = kontobuchungen.konto_der_datei(c, k["name"], k["waehrung"], ctx.lauf)
    except ValueError as e:
        raise g.Unlesbar(str(e), spalte="Konto") from None
    if i is None:
        depot = _depot(c, z.depot, hin, ctx.angelegt)
        try:
            i = kontobuchungen.konto_anlegen(c, name, w, depot, ctx.lauf)
        except Regelverstoss as e:                # eine Grenze lehnt die ganze Datei ab, nicht nur die Zeile
            raise Regelverstoss(f"Zeile {z.nr}: {e.text}", {"datei": "; ".join(e.felder.values())}) from None
        hin.append(f"Bankkonto {zitat(name)} wird angelegt")
    notiz = k["notiz"]
    if notiz and len(notiz) > kontobuchungen.NOTIZ_MAX:
        notiz = notiz[:kontobuchungen.NOTIZ_MAX - 1] + "…"
        hin.append("Notiz auf 1.000 Zeichen gekürzt")
    return {"konto": i, "art": k["art"], "datum": k["datum"], "betrag_kw": k["betrag_kw"], "notiz": notiz, "name": name, "waehrung": w}


def _ordne_konto(ctx, z, verbraucht, gesehen):
    hin = list(z.hinweise)
    w = _konto(ctx, z, hin)
    schluessel = tuple(str(w[x]) for x in ("konto", "art", "datum", "betrag_kw", "notiz"))
    erste = gesehen.setdefault(schluessel, z.nr)
    genau, treffer, sid = kontobuchungen.treffer_der_datei(ctx.c, w, verbraucht, ctx.lauf)
    if not genau and erste != z.nr:
        treffer.append({"zeile": erste, "stufe": "gleich", "grund": GRUND["gleich"]})
    return {"nr": z.nr, "ergebnis": "schon_gebucht" if genau else "doppelt_verdacht" if treffer else "neu", "hinweise": hin, "treffer": treffer,
            "buchung": {"art": w["art"], "datum": w["datum"], "betrag": euro(w["betrag_kw"]), "waehrung": w["waehrung"], "bankkonto": w["name"],
                        **({"notiz": w["notiz"]} if w["notiz"] else {})},
            "zeile": z, "neue_papiere": set(), "zeile_db": None, "stapel_treffer": sid}


def _gegenstand(c, z):
    """Um welche Zeile es in einer Frage zur Datei geht: Papier, Tag, Stück und Kurs, wie sie dort stehen."""
    b, k = z.buchung or {}, z.kennung or {}
    r = c.execute("SELECT name FROM papier WHERE isin = ?", (k["isin"],)).fetchone() if k.get("isin") else None
    werte = {"name": r[0] if r else k.get("name") or k.get("isin") or k.get("wkn"), **{f: b.get(f) for f in ("datum", "stueck", "kurs")}}
    return {"nr": z.nr, **{f: w for f, w in werte.items() if w is not None}}


def _einordnen(c, datei, vorschlaege):
    """Alle Zeilen einordnen; legt danach die neuen Zeilen probeweise an (Aufrufer rollt zurück). Gibt (Zeilen, Überverkauf, Fragen)."""
    ctx = _Kontext(c, datei, vorschlaege)
    aus, verbraucht, gesehen, fragen, zahlungen = [], set(), {}, {}, set()
    sid = _vorhanden(c, datei.sha256)
    uebernommen = _uebernommene_zeilen(c, sid)
    for z in datei.zeilen:
        if z.nr in uebernommen:   # aus dieser Datei schon in diesem Stapel: egal, wie die Fragen jetzt beantwortet sind
            aus.append({"nr": z.nr, "ergebnis": "schon_gebucht", "hinweise": ["aus dieser Datei schon übernommen"], "treffer": [],
                        "roh": z.roh, "zeile": z, "uebernommen": True, "stapel_treffer": sid, "neue_papiere": set()})
            continue
        if z.uebersprungen:
            aus.append({"nr": z.nr, "ergebnis": "uebersprungen", "grund": z.grund, "roh": z.roh, "zeile": z})
            continue
        if z.grund:
            aus.append(_unlesbar(z, z.grund, z.spalte))
            continue
        try:
            e = _ordne_konto(ctx, z, zahlungen, gesehen) if z.konto else _ordne(ctx, z, verbraucht, gesehen, vorschlaege)
        except g.Unlesbar as x:
            if x.frage:
                alt = fragen.get(x.frage) or {}
                fragen[x.frage] = g.frage(x.frage, alt.get("beispiel", x.beispiel), [*alt.get("zeilen", ()), *([{"nr": z.nr, **x.betraege}] if x.betraege else [])],
                                          alt.get("gegenstand") or _gegenstand(c, z), [*alt.get("betroffen", ()), _gegenstand(c, z)])
            e = _unlesbar(z, x.grund, x.spalte)
        except ZEILENFEHLER:
            e = _unlesbar(z, "Wert außerhalb des Bereichs")
        aus.append(e)
    # Überverkauf, wenn alle neuen Zeilen übernommen würden (erst am Ende geprüft); nur Abgänge und Maßnahmen können ihn auslösen
    im_depot = lambda e: e["ergebnis"] in ("neu", "papier_unbekannt") and not e["zeile"].konto
    if not any(im_depot(e) and e["zeile_db"]["art"] in ABGANG + ("split", "kennungswechsel")
               for e in aus):
        return aus, [], list(fragen.values())
    vorher = buchen.ueberverkauf(c)
    probe_stapel = c.execute("INSERT INTO stapel(format, sha256, zurueckgenommen) VALUES (?, ?, 'probe')",
                             (datei.format, datei.sha256)).lastrowid   # zurückgenommen: berührt den Eindeutigkeitsindex nicht
    probe = {}
    for i, e in enumerate(aus):
        if im_depot(e):
            zeile = {**e["zeile_db"], "stapel_id": probe_stapel}
            try:
                probe[c.execute(f"INSERT INTO buchung({','.join(zeile)}) VALUES ({','.join('?' * len(zeile))})",
                                list(zeile.values())).lastrowid] = e["nr"]
            except sqlite3.IntegrityError:
                aus[i] = _unlesbar(e["zeile"], "verletzt eine Regel ihrer Art")
    nachher = buchen.ueberverkauf(c)
    ueber = [{"nr": probe.get(b), "fehlend": stueck(n)} | ({} if b in probe else {"buchung_id": b})
             for b, n in sorted(nachher.items()) if n > vorher.get(b, 0)]
    return aus, ueber, list(fragen.values())


def _ordne(ctx, z, verbraucht, gesehen, vorschlaege):
    c = ctx.c
    api, neue, hin, pid, vorgaenger, heute = _api(ctx, z)
    zeile, fehler = buchen.aus_api(c, api)
    if fehler:
        if set(fehler) == {"datum"} and api["art"] in ("split", "kennungswechsel"):
            zeile = _pseudo(c, api, pid)
        else:
            return _unlesbar(z, _fehlertext(fehler))
    treffer, genau = _vergleichen(ctx, zeile, verbraucht, vorgaenger, heute)
    e = {"nr": z.nr, "buchung": {k: v for k, v in api.items() if k != "quelle"}, "hinweise": hin, "zeile": z, "neue_papiere": neue,
         "zeile_db": zeile, "stapel_treffer": None}
    erste = gesehen.setdefault(tuple(sorted((k, str(v)) for k, v in zeile.items())), z.nr)
    if genau is not None:
        verbraucht.add(genau["id"])
        return {**e, "ergebnis": "schon_gebucht", "treffer": treffer, "stapel_treffer": genau["stapel_id"]}
    if vorgaenger and not treffer:   # vor einem Umtausch und nirgends genau gebucht: auf welches Papier?
        antwort = ctx.optionen.get("umtausch")
        if antwort is None:
            raise g.Unlesbar(f"Vorgang vor dem Umtausch in {api['isin']}: auf welches Papier buchen?", spalte="ISIN", frage="umtausch",
                             beispiel=f"{vorgaenger[0][1]} → {api['isin']}")
        if antwort == "damalig":
            if len(vorgaenger) > 1:
                raise g.Unlesbar("mehrere damalige Papiere: bitte als Lotwise-CSV mit dem damaligen Papier", spalte="ISIN")
            alt, aisin, st, _ = vorgaenger[0]
            api = {**api, "isin": aisin, "stueck": stueck(st)}
            zeile, fehler = buchen.aus_api(c, api)
            if fehler:
                return _unlesbar(z, _fehlertext(fehler))
            hin.append(f"auf das damalige Papier {aisin} gebucht")
            e.update(buchung={k: v for k, v in api.items() if k != "quelle"}, zeile_db=zeile)
            treffer, _ = _vergleichen(ctx, zeile, verbraucht, [])
    if fehler:   # Split am selben Tag in einem anderen Depot: nur als Verdacht
        return {**e, "ergebnis": "doppelt_verdacht", "treffer": treffer or [{"stufe": "anderes_depot", "grund": GRUND["anderes_depot"]}]}
    if erste != z.nr:
        treffer = treffer + [{"zeile": erste, "stufe": "gleich", "grund": GRUND["gleich"]}]
    e["treffer"] = treffer
    if neue:   # jedes neue Papier der Zeile mit Vorschlag, auch beim Verdacht (wählbar) und für das Gegenpapier
        liste = [vorschlaege.get(i) or _ohne_netz(i, z.kennung if i == api.get("isin") else {})
                 for i in sorted(neue, key=lambda i: i != api.get("isin"))]
        e["vorschlag"], e["vorschlaege"] = liste[0], liste
    if treffer:
        return {**e, "ergebnis": "doppelt_verdacht"}
    return {**e, "ergebnis": "papier_unbekannt" if neue else "neu"}


def _ohne_netz(isin, k):
    return {"isin": isin, "name": k.get("name") or isin, "wkn": k.get("wkn"), "waehrung": k.get("waehrung") or "EUR",
            "kursquelle": "hand", "symbol": None, "art": None, "land": None, "branche": None, "anlageklasse": None}


def vorschlaege(con, datei, netz, frist=VORSCHLAG_FRIST) -> dict:
    """Stammdaten-Vorschläge für unbekannte ISINs der Datei (nur lesend, vor der Schreibsperre). Nach `frist` Sekunden keine
    weiteren Abfragen; ohne Netz bleibt der Name aus der Datei."""
    ende, aus = time.monotonic() + frist, {}
    for z in datei.zeilen:
        isin = (z.kennung.get("isin") or "") if z.buchung else ""
        if not ISIN.fullmatch(isin) or isin in aus or buchen.papier_id(con, isin) is not None:
            continue
        if time.monotonic() > ende:
            break
        v = stammdaten.vorschlag(isin, netz, bankname=z.kennung.get("name"))
        v = {k: x for k, x in v.items() if k != "kandidaten"}
        v["name"] = v.get("name") or z.kennung.get("name") or isin
        v["waehrung"] = v.get("waehrung") or z.kennung.get("waehrung") or "EUR"
        v.setdefault("wkn", z.kennung.get("wkn"))
        aus[isin] = v
    return aus


def _oeffentlich(e):
    return {k: v for k, v in e.items() if k not in ("zeile", "neue_papiere", "zeile_db", "stapel_treffer", "uebernommen")}


def _schluessel(con, datei):
    return (con.execute("PRAGMA database_list").fetchone()[2], datei.format, datei.sha256, json.dumps(datei.optionen, sort_keys=True))


def einheiten(groesse) -> int:
    """Plätze (lotwise/plaetze.py), die eine CSV-Datei dieser Größe beim Lesen und Einordnen braucht."""
    return plaetze.GROSS if groesse is None or groesse > GROSS_AB else 0


def _packen(zeilen) -> bytes:
    """Was die Übernahme von einer Vorschau braucht, gepackt: Als Objekte belegten 20.000 Zeilen rund 100 MiB, und das, bis vier andere
    Vorschauen kamen. Die Zeilen der Datei selbst liest die Übernahme ohnehin noch einmal."""
    felder = ("nr", "ergebnis", "treffer", "stapel_treffer", "uebernommen")
    return zlib.compress(json.dumps([[*(e.get(f) for f in felder), sorted(e.get("neue_papiere") or ()),
                                      {k: v for k, v in (e.get("buchung") or {}).items() if k in ("isin", "stueck")}] for e in zeilen]).encode(), 1)


def _auspacken(gepackt, datei) -> list:
    aus_datei = {z.nr: z for z in datei.zeilen}
    return [{"nr": nr, "ergebnis": ergebnis, "treffer": treffer or [], "stapel_treffer": sid, "uebernommen": uebernommen, "neue_papiere": set(neue),
             "buchung": buchung, "zeile": aus_datei[nr]} for nr, ergebnis, treffer, sid, uebernommen, neue, buchung in json.loads(zlib.decompress(gepackt))]


def _merken(con, datei, stand, zeilen):
    k, gepackt = _schluessel(con, datei), _packen(zeilen)
    with _merken_sperre:
        _VORSCHAUEN[k] = (stand, gepackt)
        _VORSCHAUEN.move_to_end(k)
        while len(_VORSCHAUEN) > 4 or sum(len(z) for _, z in _VORSCHAUEN.values()) > VORSCHAUEN_BYTES:
            _VORSCHAUEN.popitem(last=False)


def vorschau(con, datei: Datei, vorschlaege_=None) -> dict:
    """Ergebnis je Zeile (api_formate 11a); speichert nichts."""
    schon = _vorhanden(con, datei.sha256)
    con.execute("BEGIN")
    try:
        zeilen, ueber, fragen = _einordnen(con, datei, vorschlaege_ or {})
        stand = db.datenstand(con)
    finally:
        con.execute("ROLLBACK")
    _merken(con, datei, stand, zeilen)
    alle_fragen = {f["frage"]: f for f in datei.fragen + fragen}
    zeilen = [_oeffentlich(e) for e in zeilen]
    return {"format": datei.format, "sha256": datei.sha256, "schon_importiert": schon, "zeilen": zeilen,
            "summen": {k: sum(z["ergebnis"] == k for z in zeilen) for k in ERGEBNISSE}, "ueberverkauf": ueber or None,
            "verloren": VERLOREN[datei.format], "fragen": list(alle_fragen.values()), "datenstand": stand}


# --- Übernehmen ---

def _papiere_pruefen(papiere) -> dict:
    """Bestätigte Papiere {nr: Vorschlag} -> {ISIN: Felder}; nur bekannte Felder, Auswahllisten wie bei PUT /api/papiere."""
    if papiere is None:
        return {}
    if not isinstance(papiere, dict):
        raise Ungueltig("papiere als Objekt {nr: {isin, name, …} oder [{…}, …]} erwartet")
    alle = [x for v in papiere.values() for x in (v if isinstance(v, list) else [v])]
    if len(alle) > 10_000 or not all(isinstance(v, dict) and isinstance(v.get("isin"), str) for v in alle):
        raise Ungueltig("papiere als Objekt {nr: {isin, name, …} oder [{…}, …]} erwartet")
    aus = {}
    for v in alle:
        f = {k: v[k] for k in PAPIERFELDER if v.get(k) not in (None, "")}
        isin = f["isin"].upper()
        if any(not _text_ok(x) for x in f.values()) or not ISIN.fullmatch(isin):
            raise Regelverstoss("Papier unvollständig oder falsch.", {"papiere": f"{genannt(isin[:20])}: nur Text, gültige ISIN"})
        if fehler := zu_lang(f):
            raise Regelverstoss("Papier unvollständig oder falsch.", {"papiere": f"{isin}: " + "; ".join(f"{k} {v}" for k, v in fehler.items())})
        if fehler := stammdaten.pruefe({k: f[k] for k in ("art", "anlageklasse", "waehrung", "symbol") if k in f}):
            raise Regelverstoss("Papier unvollständig oder falsch.", {"papiere": f"{isin}: " + _fehlertext(fehler)})
        f["isin"] = isin
        f.setdefault("name", isin)
        f["kursquelle"] = f.get("kursquelle") or ("yahoo" if f.get("symbol") else "hand")
        aus[isin] = f
    return aus


def _papier_anlegen(c, f):
    try:
        return c.execute(f"INSERT INTO papier({','.join(f)}) VALUES ({','.join('?' * len(f))})", list(f.values())).lastrowid
    except sqlite3.IntegrityError:
        raise Regelverstoss("Papier verletzt eine Regel.", {"papiere": f"{f['isin']}: Währung, Kursquelle oder Symbol prüfen"}) from None


class _Vorhanden(Exception):
    pass


def _vorhanden(con, sha):
    r = con.execute("SELECT id FROM stapel WHERE sha256 = ? AND zurueckgenommen IS NULL", (sha,)).fetchone()
    return r[0] if r else None


def _auswahl(auswahl):
    if auswahl is None:
        return None
    if not isinstance(auswahl, list) or not all(isinstance(n, int) and not isinstance(n, bool) and 0 < n < 10**9 for n in auswahl):
        raise Ungueltig("auswahl als Liste von Zeilennummern erwartet")
    return sorted(set(auswahl))


LEER = {"depots": [], "papiere": [], "zeilen": []}


def angelegt_form_ok(w) -> bool:
    """Form der Einstellung stapel_angelegt: {"<Stapel-ID>": {"depots": [Text], "papiere": [Zahl], "zeilen": [Zahl]}}."""
    return isinstance(w, dict) and all(
        isinstance(k, str) and k.isdigit() and isinstance(v, dict) and set(v) <= set(LEER)
        and all(isinstance(x, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,39}", x) for x in v.get("depots", []))
        and all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in v.get("papiere", []) + v.get("zeilen", []))
        and all(isinstance(v.get(f, []), list) for f in LEER) for k, v in w.items())


def _angelegt(c) -> dict:
    w = db.einstellung(c, "stapel_angelegt", {})
    return w if angelegt_form_ok(w) else {}


def _uebernommene_zeilen(c, sid) -> set:
    return set(_angelegt(c).get(str(sid), {}).get("zeilen", [])) if sid else set()


def _angelegt_merken(c, sid, angelegt):
    alle = _angelegt(c)
    alt = {**LEER, **alle.get(str(sid), {})}
    alle[str(sid)] = {k: alt[k] + angelegt.get(k, []) for k in LEER}
    c.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('stapel_angelegt', ?) "
              "ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert", (json.dumps(alle),))


def uebernehmen(con, datei: Datei, *, auswahl, datenstand, papiere, kurs_eur=None, pruefen=None) -> dict:
    """Auswahl (Zeilennummern; None = alle neuen) buchen. Ist die Datei schon ein Stapel, kommen die Zeilen dazu; dieselbe Anfrage
    noch einmal (alle gewählten Zeilen stehen schon in diesem Stapel) ändert nichts. pruefen(gewählte Zeilen, wie sie jetzt eingeordnet
    sind) kann vor dem Buchen ablehnen (KI-Zugang); in der Oberfläche entscheidet der Mensch über schon Gebuchtes und Verdächtiges."""
    papiere = _papiere_pruefen(papiere)
    auswahl = _auswahl(auswahl)
    if not isinstance(datenstand, int) or isinstance(datenstand, bool):
        raise Ungueltig("datenstand aus der Vorschau fehlt")

    def fn(c):
        sid, stand = _vorhanden(c, datei.sha256), db.datenstand(c)
        gemerkt = _VORSCHAUEN.get(_schluessel(c, datei))
        if gemerkt and gemerkt[0] == stand:
            zeilen = _auspacken(gemerkt[1], datei)
        else:
            c.execute("SAVEPOINT einordnen")
            try:
                zeilen, _, _ = _einordnen(c, datei, {})
            finally:
                c.execute("ROLLBACK TO einordnen")
                c.execute("RELEASE einordnen")
        nach_nr = {e["nr"]: e for e in zeilen}
        if datenstand != stand:
            if sid and auswahl and all(nach_nr.get(n, {}).get("stapel_treffer") == sid for n in auswahl):
                raise _Vorhanden(sid)
            raise Konflikt("Inzwischen hat sich etwas geändert; bitte die Vorschau neu laden.", grund="veraltet")
        wahl = auswahl if auswahl is not None else [e["nr"] for e in zeilen if e["ergebnis"] == "neu"]
        if not wahl:
            raise Regelverstoss("Keine Zeile ausgewählt (oder keine neue in der Datei).", {"auswahl": "mindestens eine Zeile"})
        if falsch := [n for n in wahl if nach_nr.get(n, {}).get("ergebnis") not in WAEHLBAR or nach_nr[n].get("uebernommen")]:
            raise Regelverstoss("Diese Zeilen lassen sich nicht übernehmen.", {"auswahl": "Zeile " + ", ".join(map(str, falsch[:20]))})
        g.nicht_zu_viele(c.execute("SELECT count(*) FROM buchung").fetchone()[0] + sum(not nach_nr[n]["zeile"].konto for n in wahl))
        if pruefen:
            pruefen([nach_nr[n] for n in wahl])
        noetig = {i for n in wahl for i in nach_nr[n]["neue_papiere"]}
        if fehlt := sorted(noetig - set(papiere)):
            raise Regelverstoss("Neue Papiere bitte bestätigen.", {"papiere": "nicht bestätigt: " + ", ".join(fehlt[:20])})
        ctx = _Kontext(c, datei, {i: papiere[i] for i in noetig})   # bestätigte Papiere mit ihrer Währung
        ctx.angelegt["papiere"] = [_papier_anlegen(c, papiere[isin]) for isin in sorted(noetig)]
        buchungen, zahlungen = [], [n for n in wahl if nach_nr[n]["zeile"].konto]
        im_depot = [n for n in wahl if not nach_nr[n]["zeile"].konto]
        for n in im_depot:
            try:
                api = _api(ctx, nach_nr[n]["zeile"])[0]
            except g.Unlesbar as e:
                # z. B. Währung erst beim Übernehmen geändert: dieselbe Frage wie in der Vorschau, die Oberfläche stellt sie und sendet neu
                raise Regelverstoss(f"Zeile {n}: {e.grund}", {"auswahl": f"Zeile {n}"}, zeile=n,
                                    fragen=[g.frage(e.frage, e.beispiel, [{"nr": n, **e.betraege}] if e.betraege else (), _gegenstand(c, nach_nr[n]["zeile"]), [_gegenstand(c, nach_nr[n]["zeile"])])]
                                    if e.frage else []) from None
            buchungen.append({**api, **{k: v for k, v in nach_nr[n]["buchung"].items() if k in ("isin", "stueck")}})
        try:
            if sid is None:
                sid = buchen.anlegen_stapel(c, datei.format, datei.sha256, buchungen, kurs_eur=kurs_eur)
            else:
                _anhaengen(c, sid, buchungen, kurs_eur)
        except buchen.Fehler as e:
            if "zeile" in e.daten:
                e.daten["zeile"] = im_depot[e.daten["zeile"] - 1]
            for u in e.daten.get("ueberverkauf") or []:
                u["nr"] = im_depot[u["nr"] - 1] if u.get("nr") else None
            raise
        for n in zahlungen:
            _zahlung_anlegen(ctx, nach_nr[n]["zeile"], sid)
        _angelegt_merken(c, sid, {**ctx.angelegt, "zeilen": wahl})
        return sid
    try:
        sid = db.schreibe(con, fn)
    except _Vorhanden as v:
        sid = v.args[0]
    return antwort(con, sid)


def _zahlung_anlegen(ctx, z, sid):
    try:
        w = _konto(ctx, z, [])
        kontobuchungen.anlegen(ctx.c, {"art": w["art"], "datum": w["datum"], "betrag": euro(w["betrag_kw"]), "konto": bewegungen.kennung(w["konto"]),
                                       "notiz": w["notiz"]}, trotzdem=True, quelle="datei", stapel_id=sid, lauf=ctx.lauf)
    except g.Unlesbar as e:
        raise Regelverstoss(f"Zeile {z.nr}: {e.grund}", {"auswahl": f"Zeile {z.nr}"}, zeile=z.nr) from None
    except buchen.Fehler as e:
        e.daten["zeile"] = z.nr
        raise


def _anhaengen(c, sid, buchungen, kurs_eur):
    """Weitere Zeilen derselben Datei in den vorhandenen Stapel (Teilübernahme nachholen)."""
    vorher, nr = buchen.ueberverkauf(c), {}
    for i, b in enumerate(buchungen, 1):
        try:
            nr[buchen.anlegen(c, {**b, "quelle": "datei", "stapel_id": sid}, kurs_eur=kurs_eur, ueberverkauf_pruefen=False)] = i
        except buchen.Fehler as e:
            e.daten["zeile"] = i
            raise
    try:
        buchen.kein_neuer_ueberverkauf(c, vorher)
    except Konflikt as e:
        for u in e.daten["ueberverkauf"]:
            u["nr"] = nr.get(u["buchung_id"])
        raise


# --- Stapel ---

def stapel_api(con, sid) -> dict:
    if not isinstance(sid, int) or not 0 < sid < 2**62:
        raise buchen.NichtGefunden("Stapel nicht gefunden")
    s = con.execute("SELECT * FROM stapel WHERE id = ?", (sid,)).fetchone()
    if s is None:
        raise buchen.NichtGefunden("Stapel nicht gefunden")
    n, aktiv = con.execute("""SELECT count(*), coalesce(sum(aktiv), 0) FROM (SELECT aktiv FROM buchung WHERE stapel_id = ?
                              UNION ALL SELECT aktiv FROM kontobuchung WHERE stapel_id = ?)""", (sid, sid)).fetchone()
    return {"id": s["id"], "format": s["format"], "sha256": s["sha256"], "erstellt": s["erstellt"] + "Z",
            "zurueckgenommen": s["zurueckgenommen"] + "Z" if s["zurueckgenommen"] else None, "buchungen": n, "aktiv": aktiv}


def antwort(con, sid) -> dict:
    ids = [r[0] for r in con.execute("SELECT id FROM buchung WHERE stapel_id = ? ORDER BY id", (sid,))]
    zahlungen = [r[0] for r in con.execute("SELECT id FROM kontobuchung WHERE stapel_id = ? ORDER BY id", (sid,))]
    return {"stapel": stapel_api(con, sid), "buchungen": ids, "kontobuchungen": zahlungen, "datenstand": db.datenstand(con)}


def liste(con) -> list:
    return [stapel_api(con, r[0]) for r in con.execute("SELECT id FROM stapel ORDER BY id DESC")]


def _benutzt(c, tabelle_spalten, wert):
    return any(c.execute(f"SELECT 1 FROM {t} WHERE {s} = ? LIMIT 1", (wert,)).fetchone() for t, s in tabelle_spalten)


def _im_verlauf(c, pid):
    """Nennt eine Korrektur einer Buchung dieses Papier als alten oder neuen Wert? Gelöscht bekäme das nächste neue Papier dieselbe Id, und
    die Rücknahme der Korrektur führte die Buchung dorthin."""
    return c.execute("""SELECT 1 FROM korrektur WHERE buchung_id IS NOT NULL AND (
            feld IN ('papier_id', 'gegen_papier_id') AND CAST(? AS TEXT) IN (wert_alt, wert_neu)
         OR feld = 'beleg_verknuepft' AND ? IN (json_extract(wert_alt, '$.papier_id'), json_extract(wert_alt, '$.gegen_papier_id'))) LIMIT 1""",
                     (pid, pid)).fetchone() is not None


def zuruecknehmen(con, sid, grund=None) -> dict:
    """Stapel ungeschehen machen (buchen.stapel_zuruecknehmen) und die von ihm angelegten, sonst unbenutzten Papiere (mit automatisch
    geholten Kursen und ihren Prüfpunkten) und Depots entfernen: danach ist der Stand wie vorher. Einzahlungen und Auszahlungen sind
    danach außer Kraft: Sie zählen nicht mehr und bleiben mit ihrem Bankkonto und Verlauf stehen."""
    stapel_api(con, sid)
    if grund is not None and (not _text_ok(grund) or len(grund) > 500):
        raise Regelverstoss("Grund ungültig.", {"grund": "Text bis 500 Zeichen"})

    def fn(c):
        ids = buchen.stapel_zuruecknehmen(c, sid, grund)
        for (i,) in c.execute("SELECT id FROM kontobuchung WHERE stapel_id = ? AND aktiv = 1 ORDER BY id", (sid,)).fetchall():
            kontobuchungen.ausser_kraft(c, i, grund or "Eingelesene Datei zurückgenommen")
        alle = _angelegt(c)
        angelegt = {**LEER, **alle.pop(str(sid), {})}
        for pid in angelegt["papiere"]:
            if not _benutzt(c, (("buchung", "papier_id"), ("buchung", "gegen_papier_id"), ("papier_kennung", "papier_id"),
                                ("bestand_bank", "papier_id"), ("abgleich", "papier_id"), ("korrektur", "papier_id")), pid) \
                    and not c.execute("SELECT 1 FROM kurs WHERE papier_id = ? AND quelle = 'hand'", (pid,)).fetchone() \
                    and not _im_verlauf(c, pid):
                for t in ("kurs", "pruefpunkt"):
                    c.execute(f"DELETE FROM {t} WHERE papier_id = ?", (pid,))
                c.execute("DELETE FROM papier WHERE id = ?", (pid,))
        mit_konto = set((db.einstellung(c, "verrechnungskonten", {}) or {}).values())
        for did in angelegt["depots"]:
            if did not in mit_konto and not _benutzt(c, (("buchung", "depot_id"), ("bestand_bank", "depot_id"), ("abgleich", "depot_id")), did):
                c.execute("DELETE FROM depot WHERE id = ?", (did,))
        if alle:
            c.execute("UPDATE einstellung SET wert = ? WHERE schluessel = 'stapel_angelegt'", (json.dumps(alle),))
        else:
            c.execute("DELETE FROM einstellung WHERE schluessel = 'stapel_angelegt'")
        return ids
    ids = db.schreibe(con, fn)
    return {"stapel": stapel_api(con, sid), "buchungen": ids, "datenstand": db.datenstand(con)}

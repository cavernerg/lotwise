"""Export für Portfolio Performance: Depotumsätze und Kontoumsätze als CSV, `;`, Dezimalkomma, Datum ISO, UTF-8 mit BOM.

Stück in heutiger Stückelung, heutige ISIN, Beträge in EUR; Storno-Paare fallen weg. Die eingestellte Verbrauchsfolge
steht in jeder Notiz in der Kennung „[lotwise folge=… art=…]“ (der Import liest Art und Unterart nur daraus); sie ändert die Zeilen nicht, nur die Zuordnung zu Käufen, die PP selbst bildet.
Nicht exportiert (hingenommen): Sachdividende, Splits und Umtausch (stecken in der Stückelung), Ex-Tag, Verlauf, Belege.
Jede Zelle läuft durch `zelle`: Text, der mit = + - @ Tab oder Zeilenumbruch beginnt und keine Zahl ist, bekommt ein ' davor,
damit Tabellenprogramme ihn nie als Formel lesen."""
import csv
import io
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction

from lotwise import db
from lotwise.kern import ableitung
from lotwise.kern.ableitung import STEUERARTEN

BOM = "﻿"
DEPOT_KOPF = "Datum;Uhrzeit;ISIN;WKN;Wertpapiername;Wert;Buchungswährung;Gebühren;Steuern;Wechselkurs;Stück;Typ;Notiz;Depot".split(";")
KONTO_KOPF = "Datum;ISIN;Wertpapiername;Wert;Buchungswährung;Gebühren;Steuern;Typ;Notiz;Konto".split(";")
DEPOT_TYP = {"kauf": "Kauf", "einlieferung": "Einlieferung", "wahldividende": "Einlieferung", "bezug": "Einlieferung",
             "abspaltung": "Einlieferung", "verkauf": "Verkauf", "rueckgabe": "Verkauf", "rueckzahlung": "Verkauf",
             "knockout": "Verkauf", "auslieferung": "Auslieferung"}
_ZAHL = re.compile(r"[+-]?\d+([.,]\d+)?")


@dataclass
class Export:
    inhalt: bytes
    hinweise: list = field(default_factory=list)


@dataclass
class Zeile:
    b: dict            # Zeile der Tabelle buchung
    papier: dict | None
    isin: str | None   # heutige ISIN
    stueck: Fraction | None   # heutige Stückelung
    depot: str


def zelle(wert) -> str:
    """Eine CSV-Zelle als Text; Formelanfänge werden entschärft, Zahlen bleiben. Beginnt der Text schon mit ' vor einem
    Formelzeichen, kommt ein weiteres ' davor: der Import nimmt genau eins weg (datei_gemeinsam.zelle)."""
    w = "" if wert is None else str(wert)
    formel = ("=", "+", "-", "@", "\t", "\r")
    return "'" + w if (w[:1] in formel and not _ZAHL.fullmatch(w)) or (w[:1] == "'" and w[1:2] in formel and w[1:2]) else w


def schreibe(kopf, zeilen, trenner) -> bytes:
    aus = io.StringIO()
    w = csv.writer(aus, delimiter=trenner)
    w.writerow(kopf)
    w.writerows([zelle(z) for z in r] for r in zeilen)
    return (BOM + aus.getvalue()).encode("utf-8")


def geld(ct, komma=True) -> str:
    """Cent als Text mit zwei Stellen; Vorzeichen bleibt."""
    s = f"{abs(ct) // 100}.{abs(ct) % 100:02d}"
    s = "-" + s if ct < 0 else s
    return s.replace(".", ",") if komma else s


def stueck_text(x: Fraction, komma=True) -> str:
    s = format(Decimal(x.numerator) / Decimal(x.denominator), "f") if x.denominator == 1 else \
        format((Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal("0.000001"), ROUND_HALF_EVEN), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",") if komma else s


def folge(con) -> str:
    return db.einstellung(con, "verbrauchsfolge", "fifo")


def lese(con) -> list[Zeile]:
    """Wirksame Buchungen in Reihenfolge Datum, Uhrzeit, Nummer."""
    buchungen, _ = ableitung._buchungen(con)   # ohne Storno-Paare; gleiche Sicht wie die Ableitung
    pap = ableitung._Papiere(buchungen, [])
    papiere = {r["id"]: dict(r) for r in con.execute("SELECT * FROM papier")}
    depots = dict(con.execute("SELECT id, name FROM depot").fetchall())
    aus = []
    for b in sorted(buchungen, key=lambda b: (b["datum"], b["zeit"] or "", b["id"])):
        pid = b["papier_id"]
        heute = papiere[pap.heute(pid)] if pid is not None else None
        st = Fraction(b["stueck_e6"], 10**6) * pap.faktor(pid, b["datum"]) if b["stueck_e6"] is not None and pid is not None else None
        aus.append(Zeile(b, papiere.get(pid), heute["isin"] if heute else None, st, depots.get(b["depot_id"], b["depot_id"])))
    return aus


def notiz(folge_, z, **felder) -> str:
    """Eigene Notiz, am Ende die Kennung „[lotwise folge=… art=… unterart=… offen]“ (Rückweg ohne Raten aus freiem Text)."""
    from lotwise.einlesen.datei_gemeinsam import kennung
    return " ".join(t for t in (z.b["notiz"], kennung(folge=folge_, **felder)) if t)


def depot_csv(con) -> Export:
    f, hin, zeilen = folge(con), [], []
    for z in lese(con):
        b = z.b
        typ = DEPOT_TYP.get(b["art"])
        if typ is None:
            continue
        wert = b["netto_ct"]
        offen = wert is None
        if offen:
            wert = 0
            hin.append("Kaufpreis fehlt: Wert 0, PP lehnt die Zeile ab")
        zeilen.append([b["datum"], b["zeit"] or "", z.isin, z.papier["wkn"] or "", z.papier["name"], geld(wert), "EUR",
                       geld(b["gebuehren_ct"]), geld(b["steuern_ct"]),
                       "" if b["devisenkurs"] is None else format(Decimal(repr(b["devisenkurs"])), "f").replace(".", ","),
                       stueck_text(z.stueck), typ, notiz(f, z, art=b["art"], offen=offen, stz=b["stueckzinsen_ct"] or None, eq=b["einstand_quelle"],
                                                                  einheit=None if b["einheit"] == "stueck" else b["einheit"]), z.depot])
    return Export(schreibe(DEPOT_KOPF, zeilen, ";"), sorted(set(hin)))


def konto_csv(con) -> Export:
    f, hin, zeilen = folge(con), [], []
    for z in lese(con):
        b, art, netto = z.b, z.b["art"], z.b["netto_ct"]
        if art in DEPOT_TYP or art in ("split", "kennungswechsel"):
            continue
        if art == "sachdividende":
            hin.append("Sachdividende nicht exportiert")
            continue
        steuern, gebuehren = 0, 0
        if art in STEUERARTEN or art == "gebuehr":
            typ = ("Steuern" if netto < 0 else "Steuerrückerstattung") if art != "gebuehr" else \
                  ("Gebühren" if netto < 0 else "Gebührenerstattung")
            wert = abs(netto)
        elif netto >= 0:
            typ, wert, gebuehren = "Dividende", netto, b["gebuehren_ct"]
            steuern = b["brutto_ct"] - netto - gebuehren
        else:
            typ, wert = "Gebühren", -netto
        zeilen.append([b["datum"], z.isin or "", z.papier["name"] if z.papier else "", geld(wert), "EUR", geld(gebuehren), geld(steuern),
                       typ, notiz(f, z, art=art, unterart=b["unterart"]), f"{z.depot} (Konto)"])
    return Export(schreibe(KONTO_KOPF, zeilen, ";"), sorted(set(hin)))

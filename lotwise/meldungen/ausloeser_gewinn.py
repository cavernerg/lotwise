"""Auslöser gewinn, für einen Kauf, ein Papier, ein Depot oder alles; geprüft nach dem Kurslauf und nach Änderungen am Depot:
- fall ab: der Gewinn erreicht x Prozent (vom Einstand) oder x Euro.
- fall einstand: der Gewinn kommt von unten wieder auf 0; dazu muss er vorher mindestens um den Abstand darunter gelegen haben.
Der Gewinn ist der der Papiere wie auf der Seite Papiere (ausgabe/kennzahlen.py), bei einem Depot oder allem
samt Steuern und Entgelten ohne Papier wie dort in der letzten Zeile, ohne das Guthaben der Bankkonten, das die Übersicht
bei lückenlosen Kontoauszügen einrechnet: Der Wechsel zwischen beiden Rechnungen sähe aus wie ein Sprung. Er gilt seit dem ersten Kauf, nach Steuern und mit Erträgen, auch aus schon
verkauften Teilen. Eine andere Rechnung gibt es für Regeln nicht, und der Text sagt es dazu. Käufe mit offenem Einstand zählen
wie dort nicht mit; der Text nennt ihre Zahl (fehlende).
Welche Tage geprüft werden, was still bleibt und wann eine Regel ruht: wie bei den Kursregeln (ausloeser_kurs), hier für alle
gehaltenen Papiere darin. Jeder Tag zählt mit den Buchungen, wie sie jetzt sind."""
import math

from lotwise.kern import buchen
from lotwise.kern.buchen import Ungueltig
from lotwise.meldungen.ausloeser_kurs import (_abstand, _kurse, fehlende, massnahmen, neue_tage, nur, offene, papier, rechner, ruht, schwellen, stille_tage,
                                              zahl, ziel_papier)
from lotwise.meldungen.ausloeser_termine import kauf_heute, papiername
from lotwise.meldungen.melder import AUSLOESER, Ausloeser, Pruefung
from lotwise.meldungen.regeln import zustand_der_schwelle

LETZTE = 15          # so viele Kurse je Papier reichen für die Tage, die noch melden dürfen (ALT_TAGE)


def _depot(dcon, ziel_id):
    return dcon.execute("SELECT id, name FROM depot WHERE id = ?", (ziel_id,)).fetchone() if isinstance(ziel_id, str) else None


def auswahl(dcon, ziel, ziel_id, k):
    """(Tranchen, Fakten zum Ziel) oder None, wenn es das Ziel nicht mehr gibt."""
    alle = rechner(dcon, k).tranchen
    if ziel == "papier":
        p = papier(dcon, ziel_id)
        return p and ([t for t in alle if t["isin"] == p["isin"]], {"papier": p["name"], "isin": p["isin"]})
    if ziel == "kauf":
        bid = kauf_heute(dcon, int(ziel_id))
        ts = [t for t in alle if t["buchung_id"] == bid]
        return (ts, {"papier": papiername(dcon, ts[0]["isin"]), "isin": ts[0]["isin"], "buchung_id": bid, "kauf_datum": min(t["kaufdatum"] for t in ts)}) if ts else None
    if ziel == "depot":
        d = _depot(dcon, ziel_id)
        return d and ([t for t in alle if t["depot"] == d["id"]], {"depot": d["name"]})
    return alle, {}


def lage(dcon, regel, k, ohne_kaufpreis=False):
    """(Tranchen, Fakten, neue Tage, Tag -> Ende der Rechnung) oder die fertige Pruefung, wenn es nichts zu prüfen gibt.
    ohne_kaufpreis: Käufe ohne Kaufpreis oder Erlös gehören dazu (Regeln zum Depotwert), sonst nicht (Gewinn)."""
    aus = auswahl(dcon, regel["ziel"], regel["ziel_id"], k)
    if aus is None:
        return Pruefung(zustand="verwaist")
    r = rechner(dcon, k)
    rs = r.berechne(None, r.stand, tranchen=aus[0]) + (r.offene(None, r.stand, tranchen=aus[0]) if ohne_kaufpreis else [])
    mit_kurs = {x["t"]["isin"] for x in rs if x["kurs_ende"] is not None}
    if not mit_kurs:
        return Pruefung(zustand="ruht", merk={"bis": k.heute.isoformat()})
    letzter = max(r.kursstand.get(i, "") for i in mit_kurs)
    gehalten = {x["t"]["isin"] for x in rs if x["end_stk"] > 0}
    if gehalten & massnahmen(dcon, k)[0]:
        return ruht(k, letzter)
    ids = {i: buchen.papier_id(dcon, i) for i in gehalten}
    tage = sorted({t for i in ids.values() for t in _kurse(dcon, k).punkte(i)[0][-LETZTE:] if t <= letzter})
    stille = set().union(*(stille_tage(dcon, k, i, pid) for i, pid in ids.items()))
    return aus[0], aus[1], neue_tage(regel, k, tage, stille), lambda tag: r.stand if tag == letzter else tag


def summe(r, ts, tag, ziel, ziel_id):
    """Gewinn und Rendite der Käufe bis zum Tag; bei einem Depot oder allem samt Steuern und Entgelten ohne Papier, wie in der Übersicht."""
    g = r.gruppe(r.berechne(None, tag, tranchen=ts))
    if ziel in ("alle", "depot") and (ohne := r.ohne_papier_summe(None, tag, None if ziel == "alle" else {ziel_id})):
        g["gewinn"] += ohne
        g["rendite"] = g["gewinn"] / g["einsatz"] if g["einsatz"] > 0 else None
    return g


def letzter_kurstag(dcon, k):
    return max(rechner(dcon, k).kursstand.values(), default=None)


def ziel_einrichten(dcon, ziel, ziel_id, k):
    """(ziel_id, Parameter zum Ziel) einer neuen Regel; Ungueltig, wenn es das Ziel nicht gibt."""
    if ziel == "papier":
        p = ziel_papier(dcon, ziel_id)
        return p["isin"], {"papier": p["name"]}
    if ziel == "kauf":
        t = next((t for liste in offene(dcon, k).values() for t in liste if str(t["id"]) == str(ziel_id)), None)
        if t is None:
            raise Ungueltig("Kauf nicht gefunden oder schon verkauft.", felder={"ziel_id": "unbekannt"})
        return str(t["buchung_id"]), {"papier": papiername(dcon, t["isin"]), "datum": t["kaufdatum"]}
    if ziel == "depot":
        d = _depot(dcon, ziel_id)
        if d is None:
            raise Ungueltig("Depot nicht gefunden.", felder={"ziel_id": "unbekannt"})
        return d["id"], {"depot": d["name"]}
    return None, {}


def _gewinn(dcon, regel, k):
    aus = lage(dcon, regel, k)
    if isinstance(aus, Pruefung):
        return aus
    (ts, fakten, tage, ende), par, r = aus, regel["parameter"], rechner(dcon, k)
    grenze, eur = par["wert"], par["einheit"] == "eur"

    def wert_am(tag):
        g = summe(r, ts, ende(tag), regel["ziel"], regel["ziel_id"])
        pct = None if g["rendite"] is None else g["rendite"] * 100       # kein Einsatz: kein Prozent
        return g["gewinn"] if eur else pct, {**fakten, "datum": tag, "fall": par["fall"], "gewinn_eur": g["gewinn"], "gewinn_pct": pct,
                                                       **fehlende(r.offene(None, ende(tag), tranchen=ts))}
    if par["fall"] == "einstand" and zustand_der_schwelle(regel) == "scharf" and (
            regel["letzter_wert"] >= 0 if regel["letzter_wert"] is not None else par.get("anfang") is None or par["anfang"] >= -par["abstand"]):
        regel = {**regel, "zustand": "ausgeloest"}           # war noch nicht unter dem Einstand: erst dann ist es eine Rückkehr
    return schwellen(regel, tage, wert_am, grenze, "ueber", grenze * par["abstand"] / 100 if eur else par["abstand"])


def _einrichten(dcon, ziel_id, par, k):
    nur(par, "fall", "einheit", "wert", "abstand")
    fall, einheit = par.get("fall", "ab"), par.get("einheit", "prozent")
    if fall not in ("ab", "einstand"):
        raise Ungueltig("fall ist ab oder einstand.", felder={"fall": "ungueltig"})
    if einheit not in ("prozent", "eur") or (fall == "einstand" and einheit != "prozent"):
        raise Ungueltig("Einheit ist prozent oder eur; beim Kaufpreis prozent.", felder={"einheit": "ungueltig"})
    ziel_id, zum_ziel = ziel_einrichten(dcon, k.ziel, ziel_id, k)
    r = rechner(dcon, k)
    g = summe(r, auswahl(dcon, k.ziel, ziel_id, k)[0], r.stand, k.ziel, ziel_id)
    if fall == "einstand":
        wert = 0
        if g["rendite"] is not None:
            zum_ziel["anfang"] = round(g["rendite"] * 100, 6)      # schon im Minus: Der nächste Kurs kann die Rückkehr sein
    else:
        heute, schritt = (g["gewinn"], 100) if einheit == "eur" else ((g["rendite"] or 0) * 100, 10)
        wert = zahl(par, "wert", (max(math.floor(heute / schritt), 0) + 1) * schritt, 0, 1e9)      # die nächste runde Zahl über dem heutigen Stand
    return ziel_id, {"fall": fall, "einheit": einheit, "wert": wert, "abstand": _abstand(par, 2 if einheit == "eur" else 1), **zum_ziel,
                     "ab": letzter_kurstag(dcon, k)}


def beispiel_ziel(par):
    """Fakten zum Ziel für die Vorschau; datum der Parameter ist hier das des Kaufs."""
    return {k: par[v] for k, v in (("depot", "depot"), ("kauf_datum", "datum")) if par.get(v)}


def _beispiel(par, heute):
    eur, einstand = par["einheit"] == "eur", par["fall"] == "einstand"
    return {**beispiel_ziel(par), "fall": par["fall"], "gewinn_eur": par["wert"] if eur else 1.0 if einstand else 1000.0,
            "gewinn_pct": 10.0 if eur else 0.1 if einstand else par["wert"]}


AUSLOESER["gewinn"] = Ausloeser("gewinn", _gewinn, einmalig=True, nach_nachlauf=True, ziele=("alle", "depot", "papier", "kauf"),
                                einrichten=_einrichten, beispiel=_beispiel)

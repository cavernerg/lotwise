"""Gemeinsames der Leser: Zahlen und Daten wie gedruckt, Zeilen mit Fundstelle, Extrakt-Format 1, Urteil."""
import re
from decimal import Decimal

FORMAT = 1
MAX_ZEILE = 400                      # Regex nur auf begrenzte Zeilen
BEKANNTE_ERZEUGER = ("XEP 4.19 build 20110414", "XEP 4.28.759")
MONATE = {m: i + 1 for i, m in enumerate(["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
                                          "September", "Oktober", "November", "Dezember"])}
_DATUM = re.compile(r"(\d\d)\.(\d\d)\.(\d{4})")


def zahl(s):
    """'1.234,56' -> '1234.56', '- 630,00' -> '-630.00'; Nachkommastellen wie gedruckt."""
    s = s.replace(" ", "")
    neg = s.startswith("-") or s.endswith("-")
    s = s.strip("-+").replace(".", "").replace(",", ".")
    Decimal(s)                        # wirft bei Unsinn
    return "-" + s if neg else s


def dez(s):
    return None if s is None else Decimal(s)


def text_dez(d):
    return None if d is None else format(d, "f")


def datum(s):
    m = _DATUM.search(s or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None


def zeit(s):
    return None if s is None else (s if len(s) == 8 else s + ":00")


class Zeilen:
    """Zeilen der Textgewinnung mit Seitenmarken, wie sie der alte Zeilenaufbau lieferte."""

    def __init__(self, text):
        self.roh, self.ort = [], []
        for s in range(1, text.seiten + 1):
            self.roh.append(f"=== Seite {s} ===")
            self.ort.append((s, 0))
            for seite, nr, z, _ in text.zeilen:
                if seite == s:
                    self.roh.append(z[:MAX_ZEILE].replace("\0", ""))      # manche Schrift im PDF liefert Nullzeichen
                    self.ort.append((seite, nr))
        self.glatt = [z.strip() for z in self.roh]

    def quelle(self, i):
        return None if i is None else {"seite": self.ort[i][0], "zeile": self.ort[i][1]}

    def suche(self, muster, ab=0, bis=None):
        """Erste Zeile, auf die das Muster passt -> (match, index) oder (None, None)."""
        r = re.compile(muster)
        for i in range(ab, len(self.glatt) if bis is None else bis):
            m = r.search(self.glatt[i])
            if m:
                return m, i
        return None, None


def extrakt(leser, version, text, belegart):
    return {"format": FORMAT, "leser": leser, "leser_version": version, "layout": None, "textweg": text.textweg,
            "technik": text.technik, "erzeuger": text.erzeuger, "belegart": belegart, "depot_kennung": None, "depot_nummer": None, "belegdatum": None,
            "schluessel": {"belegnummer": None, "ordernummer": None, "teilbelege": []},
            "vorgaenge": [], "bestand": [], "konto_umsaetze": [], "proben": [], "fehlend": [],
            "unbekannte_zeilen": [], "urteil": None, "gruende": [], "unsichtbar": getattr(text, "unsichtbar", False),
            "unsichtbar_bedenklich": getattr(text, "unsichtbar_bedenklich", None), "vermerke": []}


def probe(e, name, soll, ist, ok=None, toleranz=None, fehlt=None):
    """soll ist immer der errechnete Wert, sobald die Felder da sind; fehlt eines, ist soll bzw. ist null und `fehlt` nennt
    das Feld. `abweichung` = ist − soll."""
    ok = (soll == ist and soll is not None) if ok is None else ok
    p = {"name": name, "soll": text_dez(soll), "ist": text_dez(ist), "ok": bool(ok)}
    if soll is not None and ist is not None:
        p["abweichung"] = text_dez(ist - soll)
    elif fehlt or soll is None or ist is None:
        p["fehlt"] = fehlt or ("soll" if soll is None else "ist")
    if toleranz is not None:
        p["toleranz"] = text_dez(toleranz)
    e["proben"].append(p)


def belegdatum(zeilen, bis=None, letztes=True):
    """Datum im Kopf als 'TT. Monat JJJJ' vor `bis`, das letzte oder das erste."""
    muster = re.compile(r"^(\d{1,2})\.\s*(" + "|".join(MONATE) + r")\s+(\d{4})$")
    treffer = None
    for i in range(len(zeilen.glatt) if bis is None else bis):
        m = muster.search(zeilen.glatt[i])
        if m:
            treffer = (f"{m.group(3)}-{MONATE[m.group(2)]:02d}-{int(m.group(1)):02d}", i)
            if not letztes:
                break
    return treffer or (None, None)


def urteil(e, layouts):
    """Setzt urteil und gruende: sicher nur ohne jeden Grund ."""
    g = e["gruende"]
    if e["technik"] == "unbekannt":
        g.append("unbekannte Technik")
    if e.get("erzeuger") not in BEKANNTE_ERZEUGER:
        g.append("unbekannter Erzeuger")
    if e["layout"] not in layouts:
        g.append(f"unbekanntes Layout: {e['layout']}")
    g += [f"unbekannte Zeile: {z['text']}" for z in e["unbekannte_zeilen"]]
    g += [f"fehlt: {f}" for f in e["fehlend"]]
    g += [f"Rechenprobe: {p['name']}" for p in e["proben"] if not p["ok"]]
    if e.get("unsichtbar"):
        if e.get("unsichtbar_bedenklich") is False:      # ohne Zahlen und Feldnamen: nicht gelesen, nur vermerkt
            e.setdefault("vermerke", []).append("unsichtbarer Text ohne Belegwerte (nicht gelesen)")
        else:
            g.append("unsichtbarer Text")
    e["urteil"] = "sicher" if not g else "pruefen"
    return e

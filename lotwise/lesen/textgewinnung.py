"""PDF -> Zeilen mit Seite, Nummer und Rechteck. Einziger Ort mit PyMuPDF.

Defekte Textebene der Bank (Technik A): einfache TrueType-Schrift, nicht eingebettet, mit ToUnicode nach Glyphnummer.
Für solche Schriften wird die ToUnicode-Tabelle im Speicher entfernt, dann gilt WinAnsi. Beide Lesarten
werden verglichen, genommen wird die mit mehr Beträgen, Daten und bekannten Wörtern.
"""
import re
from dataclasses import dataclass

import pymupdf

pymupdf.TOOLS.mupdf_display_errors(False)   # MuPDF-Meldungen enthalten Dateiinhalte
pymupdf.TOOLS.mupdf_display_warnings(False)

MAX_SEITEN = 300
SPALTE = 4.2
# auch Anhänge ohne /Type (/EF im Filespec) und Aktionen, die fremde Dateien oder Medien öffnen
_AKTIV = re.compile(r"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia|SubmitForm|XFA|GoToR|GoToE|ImportData|Rendition|EF)\b")
WEISS = 0.95            # Farbanteil, ab dem Text als weiß gilt
KLEIN = 2               # Schriftgröße in Punkt, darunter unsichtbar
RAND = 10               # Zeichen ganz außerhalb der Seite um mehr als so viele Punkt: unsichtbar
_PROBE = re.compile(r"\d{1,3}(?:\.\d{3})*,\d{2}|\d\d\.\d\d\.\d{4}|\b(?:Deutsche|Bank|Depot|Abrechnung|Kurswert|Stück|"
                    r"Betrag|Wertpapier\w*|Konto\w*|Gutschrift|Belastung|EUR|WKN|ISIN)\b")
SCHRIFTEN = ("ArialMT", "Arial-BoldMT", "Arial-ItalicMT", "Arial-BoldItalicMT", "CourierNewPSMT")


class Abgewiesen(Exception):
    def __init__(self, grund):
        super().__init__(grund)
        self.grund = grund


@dataclass
class Text:
    zeilen: list          # (seite, nr, text, (x0, y0, x1, y1)); nr ab 1 je Seite
    technik: str          # A, B, C oder unbekannt
    seiten: int
    textweg: str          # normal | tounicode_entfernt
    erzeuger: str
    unsichtbar: bool = False   # es gab weißen, winzigen, unsichtbaren oder außerhalb der Seite stehenden Text (nicht gelesen)
    unsichtbar_bedenklich: bool | None = None   # er sieht nach Belegwerten aus (None: nicht bestimmt, gilt als bedenklich)


# Unsichtbarer Text ist nur bedenklich, wenn er nach Belegwerten aussieht: Betrag, Datum, ISIN, Nummer ab 4 Ziffern, Stückzahl
# oder ein Feldname einer Abrechnung. Sonst (z. B. Schriftgröße 0 ohne Ziffern, weiße Beschriftung auf farbigem Grund) nur Vermerk.
BEDENKLICH = re.compile(
    r"\d+[.,]\d{2}\b|\d{1,2}\.\d{1,2}\.\d{2,4}|\b[A-Z]{2}[A-Z0-9]{9}\d\b|\d{4,}|\b\d+\s*(?:St(?:ück|k)?\.?)(?!\w)|"
    r"(?i:\b(?:Kurswert|Kurs|Provision|Gebühr|Belastung|Gutschrift|Endbetrag|Betrag|Stück|Nominal|Kapitalertrag\w*|Solidarit\w*|"
    r"Kirchensteuer|Steuer\w*|Brutto\w*|Netto\w*|Zahlbar|Ex-Tag|Valuta|Schlusstag|ISIN|WKN|Depot\w*|Konto\w*|Wert)\b)")


def bedenklich(versteckt: str) -> bool:
    return bool(BEDENKLICH.search(versteckt))


class KeineSeite(Exception):
    """So viele Seiten hat die Datei nicht."""


def _oeffnen(daten):
    if b"%PDF-" not in daten[:1024]:
        raise Abgewiesen("kein PDF")
    try:
        doc = pymupdf.open(stream=daten, filetype="pdf")
    except Exception:
        raise Abgewiesen("nicht lesbar") from None
    if doc.needs_pass or doc.metadata.get("encryption") or doc.xref_get_key(-1, "Encrypt")[0] != "null":
        raise Abgewiesen("verschlüsselt")
    if doc.page_count > MAX_SEITEN:
        raise Abgewiesen("zu viele Seiten")
    if doc.embfile_count():
        raise Abgewiesen("aktive Inhalte")
    for x in range(1, doc.xref_length()):
        try:
            if _AKTIV.search(doc.xref_object(x)):
                raise Abgewiesen("aktive Inhalte")
        except Abgewiesen:
            raise
        except Exception:
            continue
    return doc


def _kaputte_schriften(doc):
    for x in range(1, doc.xref_length()):
        try:
            if doc.xref_get_key(x, "Subtype")[1] != "/TrueType" or doc.xref_get_key(x, "ToUnicode")[0] == "null":
                continue
            fd = doc.xref_get_key(x, "FontDescriptor")
            if fd[0] == "xref" and all(doc.xref_get_key(int(fd[1].split()[0]), k)[0] == "null"
                                       for k in ("FontFile", "FontFile2", "FontFile3")):
                yield x
        except Exception:
            continue


def _technik(doc):
    schriften = {(f[3].split("+")[-1], f[2]) for seite in doc for f in seite.get_fonts()}
    arten = {art for name, art in schriften if name in SCHRIFTEN}
    if not schriften or len(arten) != 1 or any(n not in SCHRIFTEN + ("GlyphLessFont",) for n, _ in schriften):
        return "unbekannt"
    if arten == {"TrueType"}:
        return "A" if ("GlyphLessFont", "Type0") not in schriften else "unbekannt"
    return "C" if ("GlyphLessFont", "Type0") in schriften else "B"


def _versteckt(s, rand):
    farbe = s.get("color") or (0,)
    return s.get("type") == 3 or s["size"] < KLEIN or (len(farbe) >= 3 and min(farbe[:3]) >= WEISS) or s.get("opacity", 1) == 0


def _zeilen(doc, merke=None):
    aus = []
    for pn, p in enumerate(doc, 1):
        zs, rand = {}, p.rect
        for s in p.get_texttrace():
            if abs(s["dir"][0]) < 0.9:
                continue
            sz = s["size"]
            cur = None
            versteckt = _versteckt(s, rand)
            if merke is not None:
                merke.append(" ")
            for u, _, o, b in s["chars"]:
                c = chr(u)
                if c.isspace():
                    if merke is not None:
                        merke.append(" ")
                    continue
                if versteckt or b[2] < rand.x0 - RAND or b[0] > rand.x1 + RAND or b[3] < rand.y0 - RAND or b[1] > rand.y1 + RAND:
                    if merke is not None:
                        merke.append(c)
                    continue
                y = round(o[1] * 2) / 2
                if cur and cur[3] == y and -0.5 * sz < o[0] - cur[1] < 0.12 * sz:
                    cur[2] += c
                    cur[1] = b[2]
                    cur[5] = [min(cur[5][0], b[0]), min(cur[5][1], b[1]), max(cur[5][2], b[2]), max(cur[5][3], b[3])]
                else:
                    cur = [o[0], b[2], c, y, sz, list(b)]
                    zs.setdefault(y, []).append(cur)
        gruppen = []
        for y in sorted(zs):
            if gruppen and y - gruppen[-1][0] <= 1.5:
                gruppen[-1][1].extend(zs[y])
            else:
                gruppen.append([y, list(zs[y])])
        for nr, (_, stuecke) in enumerate(gruppen, 1):
            stuecke.sort(key=lambda s: s[0])
            z, px = "", None
            for x0, x1, t, _, sz, _ in stuecke:
                gap = None if px is None else x0 - px
                if gap is None:
                    z = " " * int(x0 / SPALTE) + t
                elif gap < 0.12 * sz:
                    z += t
                elif gap < 0.75 * sz:
                    z += " " + t
                else:
                    z += " " * max(3, int(x0 / SPALTE) - len(z)) + t
                px = x1
            r = [s[5] for s in stuecke]
            rechteck = tuple(round(v, 1) for v in (min(a[0] for a in r), min(a[1] for a in r),
                                                   max(a[2] for a in r), max(a[3] for a in r)))
            aus.append((pn, nr, z.rstrip(), rechteck))
    return aus


def _probe(zeilen):
    return sum(len(_PROBE.findall(z[2])) for z in zeilen)


def text(daten: bytes) -> Text:
    doc = _oeffnen(daten)
    meta = doc.metadata or {}
    technik = _technik(doc)
    versteckt = []
    zeilen, weg = _zeilen(doc, versteckt), "normal"
    kaputt = list(_kaputte_schriften(doc))
    if kaputt:
        for x in kaputt:
            doc.xref_set_key(x, "ToUnicode", "null")
        andere = _zeilen(doc)
        if _probe(andere) > _probe(zeilen):
            zeilen, weg = andere, "tounicode_entfernt"
    verborgen = " ".join("".join(versteckt).split())
    return Text(zeilen, technik, doc.page_count, weg, meta.get("producer") or "", bool(verborgen), bedenklich(verborgen))


def seitenbild(daten, seite, dpi=110) -> bytes:
    doc = _oeffnen(daten)
    if not 1 <= seite <= doc.page_count:
        raise KeineSeite
    return doc[seite - 1].get_pixmap(dpi=dpi).tobytes("png")

"""PDF -> Zeilen mit Seite, Nummer und Rechteck. Einziger Ort mit PyMuPDF.

Defekte Textebene der Bank (Technik A): einfache TrueType-Schrift, nicht eingebettet, mit ToUnicode nach Glyphnummer.
Für solche Schriften wird die ToUnicode-Tabelle im Speicher entfernt, dann gilt WinAnsi. Beide Lesarten
werden verglichen, genommen wird die mit mehr Beträgen, Daten und bekannten Wörtern.
"""
import re
import zlib
from dataclasses import dataclass

import pymupdf

pymupdf.TOOLS.mupdf_display_errors(False)   # MuPDF-Meldungen enthalten Dateiinhalte
pymupdf.TOOLS.mupdf_display_warnings(False)

MAX_SEITEN = 300
PIXEL_HOECHSTENS = 2 * 2**20        # je Seitenbild: DIN-A4 mit 110 dpi hat 1,2 Millionen; größere Seiten werden etwas gröber gezeichnet
SPALTE = 4.2
# auch Anhänge ohne /Type (/EF im Filespec) und Aktionen, die fremde Dateien oder Medien öffnen
_AKTIV = re.compile(r"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia|SubmitForm|XFA|GoToR|GoToE|ImportData|Rendition|EF|OnInstantiate)\b")
# Dieselben Namen in den rohen Bytes; kurze (JS, EF, XFA) kämen in gepackten Daten auch zufällig vor
_AKTIV_ROH = re.compile(r"/(JavaScript|Launch|EmbeddedFile|RichMedia|SubmitForm|GoToR|GoToE|ImportData|Rendition|OnInstantiate)\b", re.ASCII)
_UMSCHRIFT = re.compile(rb"#([0-9A-Fa-f]{2})")          # so darf ein Name Zeichen umschreiben
STUECK, UEBERHANG = 2**20, 64         # Bytes, die auf einmal durchsucht werden; der Überhang ist länger als jeder umschriebene Name
_STROM = re.compile(rb"(?<!end)stream[ \t]*\r?\n?")
_SAMMELKOPF = re.compile(rb"\s*\d+\s+\d+\s")            # so beginnt ein Sammelobjekt: Nummer und Stelle des ersten Objekts darin
GRUENDE = ("kein PDF", "nicht lesbar", "verschlüsselt", "zu viele Seiten", "aktive Inhalte", "nicht prüfbar")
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


_KNAPP = re.compile(r"(?i)alloc[^\n]*failed|out of memory|insufficient memory")


def speicher_fehlt(e=None) -> bool:
    """MuPDF meldet fehlenden Speicher als gewöhnlichen Fehler oder nur als Warnung (dann fehlt ein Bild auf der Seite)."""
    return _knapp(e) or _KNAPP.search(pymupdf.TOOLS.mupdf_warnings(reset=False)) is not None


def _knapp(e) -> bool:
    """Nur dieser eine Fehler; die Warnungen jedes Mal zu durchsuchen dauerte bei vielen kaputten Objekten zu lange."""
    return isinstance(e, MemoryError) or _KNAPP.search(str(e or "")) is not None


def _oeffnen(daten):
    if b"%PDF-" not in daten[:1024]:
        raise Abgewiesen("kein PDF")
    try:
        doc = pymupdf.open(stream=daten, filetype="pdf")
    except Exception as e:
        if speicher_fehlt(e):
            raise MemoryError from None
        raise Abgewiesen("nicht lesbar") from None
    if doc.needs_pass or doc.metadata.get("encryption") or doc.xref_get_key(-1, "Encrypt")[0] != "null":
        raise Abgewiesen("verschlüsselt")
    if doc.page_count > MAX_SEITEN:
        raise Abgewiesen("zu viele Seiten")
    if doc.embfile_count():
        raise Abgewiesen("aktive Inhalte")
    _ohne_aktive_inhalte(doc, daten)
    return doc


def nur_filtern(daten) -> str | None:
    """Der Grund, aus dem ein Upload diese Datei abwiese, sonst None. Räumt hinter sich auf: Danach kommt im selben Prozess die nächste."""
    try:
        _oeffnen(daten).close()
        return None
    except Abgewiesen as e:
        return e.grund
    finally:
        pymupdf.TOOLS.reset_mupdf_warnings()
        pymupdf.TOOLS.store_shrink(100)


def _ohne_aktive_inhalte(doc, daten):
    """Alle Objekte des Dokuments, gleich was auf sie verweist: der Trailer (-1), jedes nummerierte und der Inhalt der Sammelobjekte, in denen
    viele kleine stecken. Dazu die rohen Bytes, auch die gepackten: Dort steht, was MuPDF nicht aufzählt, etwa ein ersetzter Stand der Datei.
    Ein Objekt, das sich nicht zerlegen lässt, wird nie übergangen: Dann zählen in den Bytes auch die kurzen Namen. Lässt sich ein Sammelobjekt
    nicht entpacken, ist die Datei nicht prüfbar. Fehlte dabei nur Speicher, ist das kein Urteil über die Datei: MemoryError, dann liest kind.py mit mehr."""
    if _aktiv_in(daten, _AKTIV_ROH) or _aktiv_gepackt(daten):
        raise Abgewiesen("aktive Inhalte")
    while True:                             # MuPDF repariert eine beschädigte Datei erst beim Zugriff; danach gibt es andere und mehr Objekte
        stand = doc.xref_length(), doc.is_repaired
        unklar = _objekte_pruefen(doc)
        if stand == (doc.xref_length(), doc.is_repaired):
            break
    if speicher_fehlt():                    # nur als Warnung gemeldet: Vielleicht fehlt ein Teil, dann ist nichts geprüft
        raise MemoryError
    if unklar and _aktiv_in(daten):
        raise Abgewiesen("nicht prüfbar")


def _objekte_pruefen(doc) -> bool:
    """Jedes Objekt einmal; True, wenn sich eines nicht zerlegen ließ."""
    unklar = False
    for x in (-1, *range(1, doc.xref_length())):
        try:
            objekt = doc.xref_object(x)
        except Exception as e:
            if _knapp(e):
                raise MemoryError from None
            unklar = True
            continue
        if _AKTIV.search(objekt):
            raise Abgewiesen("aktive Inhalte")
        if (re.search(r"/ObjStm\b", objekt) or re.search(r"/First\b", objekt) and re.search(r"/N\b", objekt)) and doc.xref_is_stream(x):
            try:
                inhalt = doc.xref_stream(x)
            except Exception as e:
                if _knapp(e):
                    raise MemoryError from None
                inhalt = None
            # beginnt immer mit Nummern; sonst ließ er sich nicht entpacken (MuPDF meldet das nicht jedes Mal). /N 0: leer und harmlos
            if not (inhalt or b"").lstrip()[:1].isdigit() and doc.xref_get_key(x, "N")[1] != "0":
                if speicher_fehlt():
                    raise MemoryError
                raise Abgewiesen("nicht prüfbar")
            if _aktiv_in(inhalt or b""):
                raise Abgewiesen("aktive Inhalte")
    return unklar


def _aktiv_in(roh, muster=_AKTIV) -> bool:
    """In Stücken: Eine Datei mit 20 MB brauchte am Stück ein Vielfaches davon, und so viel hat das Kind nicht (kind.STUFEN)."""
    for ab in range(0, len(roh), STUECK):
        teil = _UMSCHRIFT.sub(lambda m: bytes([int(m.group(1), 16)]), roh[ab:ab + STUECK + UEBERHANG]).decode("latin-1")
        m = muster.search(teil)
        if m and (m.end() < len(teil) or ab + STUECK + UEBERHANG >= len(roh)):      # ganz am Schnitt kann der Name weitergehen: das nächste Stück zeigt ihn ganz
            return True
    return False


def _aktiv_gepackt(daten) -> bool:
    """Sammelobjekte, die keine Tabelle nennt oder deren Angaben sich nicht zerlegen lassen, stehen in den Bytes nur gepackt. Nach dem
    Anfang jedes Stroms entscheidet sich, ob er eines sein kann; dann zählen dieselben langen Namen wie in den Bytes."""
    for m in _STROM.finditer(daten):
        z, ab, rest = zlib.decompressobj(), m.end(), b""
        try:
            teil = z.decompress(daten[ab:ab + 1024], 256)
            if not _SAMMELKOPF.match(teil):
                continue
            z, ab = zlib.decompressobj(), m.end()
            while not z.eof and (roh := z.unconsumed_tail or daten[ab:ab + 2**16]):
                ab += 0 if z.unconsumed_tail else len(roh)
                teil = z.decompress(roh, STUECK)
                if _aktiv_in(rest + teil, _AKTIV_ROH):
                    return True
                rest = teil[-UEBERHANG:]
        except zlib.error:                  # nicht so gepackt oder mittendrin beschädigt: Weiter käme auch kein anderes Programm
            continue
    return False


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


def text(daten: bytes, geprueft=None) -> Text:
    """geprueft: wird gerufen, sobald feststeht, dass die Datei keine aktiven Inhalte hat, noch vor dem Lesen des Textes."""
    doc = _oeffnen(daten)
    if geprueft:
        geprueft()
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
    if speicher_fehlt():
        raise MemoryError
    verborgen = " ".join("".join(versteckt).split())
    return Text(zeilen, technik, doc.page_count, weg, meta.get("producer") or "", bool(verborgen), bedenklich(verborgen))


def seitenbild(daten, seite, dpi=110) -> bytes:
    doc = _oeffnen(daten)
    if not 1 <= seite <= doc.page_count:
        raise KeineSeite
    s = doc[seite - 1]
    dpi = max(1, int(min(dpi, 72 * (PIXEL_HOECHSTENS / max(1, s.rect.width * s.rect.height)) ** 0.5)))
    bild = s.get_pixmap(dpi=dpi)
    if speicher_fehlt():                    # sonst käme eine leere Seite als gelungenes Bild an
        raise MemoryError
    return bild.tobytes("png")

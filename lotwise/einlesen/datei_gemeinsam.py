"""Gemeinsames Lesen von Importdateien: Zeichensatz, Trennzeichen, Kopfzeile, Zahlen, Datum, ZIP.

Mehrdeutiges wird nie geraten: `1.080` (Tausenderpunkt oder Dezimalpunkt?) und `03/04/2026` (Tag oder Monat zuerst?) werfen
`Unlesbar` mit `frage` ("dezimal" bzw. "datum"), bis die Datei selbst es entscheidet (ein eindeutiger Wert derselben Art) oder
die Antwort mitkommt. Werte aus Dateien sind nur Text: nie Pfad, nie SQL."""
import csv
import datetime as dt
import hashlib
import io
import lzma
import re
import unicodedata
import urllib.parse
import zipfile
import zlib
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from lotwise import plaetze, waehrung
from lotwise.kern.buchen import Regelverstoss, zitat
from lotwise.zahlen import cent

MAX_ZEILEN = 20_000
MAX_SPALTEN = 200
MAX_BUCHUNGEN = 30_000          # so viele hat ein Konto nach einem Import höchstens; die Auswertung hält sie alle zugleich im Speicher (5 KiB je Buchung)
# Ein Gesamtexport darf mehr: Belege und Einträge von Hand zählen beim Import nicht mit, und was Lotwise exportiert, muss zurück können. Die
# Auswertung eines solchen Depots braucht nach dem Einspielen nicht mehr Speicher als vorher auf dem alten Server
MAX_BUCHUNGEN_GESAMT = 50_000
MAX_ZEICHEN = 30                # je Zahl; längere sind nie Geld oder Stück
MAX_ZIP_DATEIEN = 2_000
MAX_ENTPACKT = 160 * 2**20      # alle Dateien eines ZIP zusammen (PDFs sind schon gepackt: etwa so groß wie das ZIP)
MAX_DATEI = 20 * 2**20          # eine Datei im ZIP (wie annahme.MAX_BYTES)
MAX_VERZEICHNIS = 2 * 2**20     # Inhaltsverzeichnis eines ZIP; Python liest es beim Öffnen ganz (2.000 Dateien mit langen Namen passen)
MAX_ZIP_NAME = 1_000            # Zeichen, mit Pfad
VERHAELTNIS = 100               # entpackt höchstens so viel mal die Größe des ZIP, sobald es mehr als VERHAELTNIS_AB ist
VERHAELTNIS_AB = 32 * 2**20
TRENNER = (";", ",", "\t")
FORMELSCHUTZ = ("=", "+", "-", "@", "\t", "\r")
FRAGEN = {
    "dezimal": {"text": "Zahlen wie {beispiel}: Ist der Punkt ein Tausendertrenner oder ein Dezimaltrenner?",
                "antworten": [{"wert": "komma", "text": "Komma trennt Dezimalstellen (1.080 = tausendachtzig)"},
                              {"wert": "punkt", "text": "Punkt trennt Dezimalstellen (1.080 = eins Komma null acht)"}]},
    "datum": {"text": "Datumsangaben wie {beispiel}: Steht der Tag oder der Monat vorn?",
              "antworten": [{"wert": "tag_monat", "text": "Tag/Monat/Jahr"}, {"wert": "monat_tag", "text": "Monat/Tag/Jahr"}]},
    "einheit": {"text": "Anleihen ({beispiel}): Steht der Kurs in Prozent vom Nennwert oder je Stück?",
                "antworten": [{"wert": "prozent", "text": "Prozent vom Nennwert (Stück = Nennwert in Euro)"},
                              {"wert": "stueck", "text": "je Stück"}]},
    "waehrung": {"text": "Kurs ohne Währung ({beispiel}): In welcher Währung steht der Kurs?",
                 "antworten": [{"wert": "papier", "text": "in der Währung des Papiers"}, {"wert": "eur", "text": "in Euro"}]},
    "betrag_kurs": {"text": "Betrag passt nicht zu Stück × Kurs (z. B. {beispiel}): Soll der Betrag gelten?",
                    "antworten": [{"wert": "betrag", "text": "Betrag in Euro gilt, der Kurs ist nur Anzeige"},
                                  {"wert": "errechnet", "text": "Stück × Kurs gilt, der Betrag wird errechnet"}]},
    "umtausch": {"text": "Vorgänge vor einem Umtausch ({beispiel}): Auf welches Papier werden sie gebucht?",
                 "antworten": [{"wert": "damalig", "text": "auf das damalige Papier (Stück umgerechnet)"},
                               {"wert": "datei", "text": "auf das Papier der Datei, wie dort angegeben"}]},
}


class Unlesbar(Exception):
    """Wert oder Datei nicht lesbar. frage: 'dezimal' oder 'datum', wenn nur eine Antwort fehlt."""

    def __init__(self, grund, spalte=None, frage=None, beispiel=None, uebersprungen=False, betraege=None):
        super().__init__(grund)
        self.grund, self.spalte, self.frage, self.beispiel = grund, spalte, frage, beispiel
        self.betraege = betraege             # {betrag, errechnet}: laut Datei und laut Stück × Kurs (None: nicht errechenbar)
        self.uebersprungen = uebersprungen   # lesbar, aber bewusst nicht übernommen (z. B. Einlage, Kontoseite eines Kaufs)


def nicht_zu_viele(anzahl, hoechstens=None):
    hoechstens = hoechstens or MAX_BUCHUNGEN
    if anzahl > hoechstens:
        raise Regelverstoss(f"Damit hätte dein Depot {anzahl} Buchungen; mehr als {hoechstens} kommen durch einen Import nicht zusammen.",
                            {"datei": f"höchstens {hoechstens} Buchungen"})


def entschluesseln(daten: bytes) -> str:
    """UTF-8 (mit oder ohne BOM), sonst Windows-1252 (Excel „CSV (Trennzeichen-getrennt)“)."""
    for zs in ("utf-8-sig", "cp1252"):
        try:
            return daten.decode(zs)
        except UnicodeDecodeError:
            continue
    raise Unlesbar("Zeichensatz unbekannt (erwartet UTF-8 oder Windows-1252)")


def _trenner(zeile):
    def spalten(t):
        try:
            return len(next(csv.reader([zeile], delimiter=t)))
        except csv.Error:
            return 0
    return max(TRENNER, key=lambda t: (spalten(t), -TRENNER.index(t)))


def _kopfzeile(f):
    """(Position nach den Vorzeilen, erste Zeile ohne Vorzeilen, Trenner), zeilenweise aus f (der Text wird nie zerlegt)."""
    erste, pos, sep = True, 0, None
    while zeile := f.readline():
        z = zeile.strip()
        if erste and z.lower().startswith("sep=") and z[4:5]:
            sep = z[4:5]
        elif z and not z.lstrip('"').startswith("#"):
            return pos, zeile, sep
        erste, pos = False, f.tell()
    return None, None, sep


def trenner(text) -> str:
    """Trennzeichen der Kopfzeile (wie tabelle es wählt)."""
    _, zeile, sep = _kopfzeile(io.StringIO(text, newline=""))
    return sep or (_trenner(zeile) if zeile else ";")


def tabelle(text) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """Kopfzeile und Datenzeilen [(Zeilennummer in der Datei, Werte)]. Überspringt `sep=`, Kommentarzeilen mit `#` vor der Kopfzeile
    und leere Zeilen; Datenzeilen mit `#` vorn bleiben drin (sie werden `uebersprungen`). Ein nicht geschlossenes Anführungszeichen
    oder eine andere kaputte Zeile lehnt die ganze Datei mit Zeilennummer ab (sonst verschwänden Zeilen still in einer Zelle)."""
    f = io.StringIO(text, newline="")
    pos, zeile, sep = _kopfzeile(f)
    if pos is None:
        raise Unlesbar("Datei ohne Kopfzeile")
    start = text.count("\n", 0, pos)   # Zeilen vor der Kopfzeile
    f.seek(pos)
    leser = csv.reader(f, delimiter=sep or _trenner(zeile), strict=True)
    kopf, aus, vorher, gelesen = None, [], 0, 0
    while True:
        try:
            werte = next(leser)
        except StopIteration:
            break
        except csv.Error as e:
            grund = "Zelle zu groß" if "field larger" in str(e) else "Anführungszeichen nicht geschlossen" \
                if not f.read(1) else "Zeile kaputt (Anführungszeichen?)"
            raise Unlesbar(f"Zeile {start + vorher + 1}: {grund}") from None
        nr, vorher = start + vorher + 1, leser.line_num
        gelesen += 1
        if gelesen > 10 * MAX_ZEILEN:
            raise Unlesbar(f"mehr als {10 * MAX_ZEILEN} Zeilen (auch leere)")
        if not any(w.strip() for w in werte):
            continue
        if kopf is None:
            kopf = [w.strip().lstrip("\ufeff") for w in werte]
            if len(kopf) > MAX_SPALTEN:
                raise Unlesbar(f"mehr als {MAX_SPALTEN} Spalten")
            continue
        if len(aus) >= MAX_ZEILEN:
            raise Unlesbar(f"mehr als {MAX_ZEILEN} Zeilen")
        aus.append((nr, werte))
    if kopf is None:                    # nur leere Zellen, z. B. „;;;“
        raise Unlesbar("Datei ohne Kopfzeile")
    return kopf, aus


def norm(s) -> str:
    return " ".join(unicodedata.normalize("NFC", s or "").strip().lower().replace("_", " ").split())


def spalten(kopf, aliase: dict) -> dict:
    """{kanonischer Name: Index} für bekannte Spalten; unbekannte werden übergangen, doppelte zählen beim ersten Mal."""
    namen = {norm(a): k for k, liste in aliase.items() for a in liste}
    aus = {}
    for i, k in enumerate(kopf):
        if (name := namen.get(norm(k))) and name not in aus:
            aus[name] = i
    return aus


def zelle(text) -> str:
    """Wert ohne Rand; der Formelschutz der eigenen Exporte (' vor = + - @) wird zurückgenommen."""
    w = (text or "").strip()
    return w[1:] if w[:1] == "'" and (w[1:2] in FORMELSCHUTZ or (w[1:2] == "'" and w[2:3] in FORMELSCHUTZ)) and w[1:2] else w


# --- Zahlen ---

_ZAHL = re.compile(r"[+-]?[0-9.,]+")
_LEER = re.compile(r"[\s\u00a0\u202f']")


def _art(t):
    """Was ein einzelner Wert über den Dezimaltrenner verrät: komma, punkt, mehrdeutig oder None (ohne Trenner)."""
    punkte, kommas = t.count("."), t.count(",")
    if not punkte and not kommas:
        return None
    if punkte and kommas:
        return "komma" if t.rfind(",") > t.rfind(".") else "punkt"
    sep = "." if punkte else ","
    if t.count(sep) > 1:
        return "komma" if sep == "." else "punkt"     # nur Tausender
    vorn, hinten = t.lstrip("+-").split(sep)
    if len(hinten) == 3 and re.fullmatch(r"[1-9][0-9]{0,2}", vorn):
        return "mehrdeutig"
    return "punkt" if sep == "." else "komma"


def _gruppen(ganz, sep):
    teile = ganz.split(sep)
    return re.fullmatch(r"[0-9]{1,3}", teile[0]) and all(re.fullmatch(r"[0-9]{3}", x) for x in teile[1:])


def zahl(text, dezimal) -> Decimal | None:
    """Text -> Decimal. dezimal: 'komma', 'punkt' oder None (dann nur eindeutige Werte). Leer -> None."""
    if len(text or "") > 5 * MAX_ZEICHEN:             # vor jedem Suchmuster: Leerzeichenketten kosteten sonst Minuten
        raise Unlesbar("Zahl zu lang")
    roh = re.sub(r"\s*(€|EUR)$", "", (text or "").strip())
    if _LEER.search(roh) and not re.fullmatch(r"[+-]?[0-9]{1,3}([\s\u00a0\u202f'][0-9]{3})+([.,][0-9]+)?", roh):
        raise Unlesbar(f"{zitat(text.strip())} ist keine Zahl (Leerzeichen nur als Tausendertrenner)")
    t = _LEER.sub("", roh)
    if not t:
        return None
    if len(t) > MAX_ZEICHEN:
        raise Unlesbar("Zahl zu lang")
    if not _ZAHL.fullmatch(t):
        raise Unlesbar(f"{zitat(text.strip())} ist keine Zahl")
    art = _art(t)
    if art == "mehrdeutig" and dezimal is None:
        raise Unlesbar(f"{zitat(text.strip())} ist mehrdeutig (Tausenderpunkt oder Dezimaltrenner?)", frage="dezimal", beispiel=text.strip())
    if dezimal and art not in (None, "mehrdeutig", dezimal):
        raise Unlesbar(f"{zitat(text.strip())} passt nicht zum Zahlenformat der Datei")
    d = dezimal if art in (None, "mehrdeutig") else art
    dez, tausend = (",", ".") if d == "komma" else (".", ",")
    vz = "-" if t.startswith("-") else ""
    ganz, _, rest = t.lstrip("+-").partition(dez)
    if dez in rest or (tausend in ganz and not _gruppen(ganz, tausend)) or tausend in rest or not ganz.replace(tausend, ""):
        raise Unlesbar(f"{zitat(text.strip())} ist keine Zahl")
    return Decimal(vz + ganz.replace(tausend, "") + ("." + rest if rest else ""))


def dezimal_der_datei(werte) -> str | None:
    arten = {_art(_LEER.sub("", w or "")) for w in werte} - {None, "mehrdeutig"}
    return arten.pop() if len(arten) == 1 else None


# --- Datum ---

_ISO = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})(?:[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.[0-9]+)?)?)?")
_PUNKT = re.compile(r"([0-9]{1,2})\.([0-9]{1,2})\.([0-9]{4})(?: ([0-9]{1,2}):([0-9]{2})(?::([0-9]{2}))?)?")
_STRICH = re.compile(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})(?: ([0-9]{1,2}):([0-9]{2})(?::([0-9]{2}))?)?")


def _tag(j, m, t, text):
    if not 1900 <= int(j) <= 2199:
        raise Unlesbar(f"{zitat(text)}: Jahr außerhalb 1900 bis 2199")
    try:
        return dt.date(int(j), int(m), int(t)).isoformat()
    except ValueError:
        raise Unlesbar(f"{zitat(text)} ist kein gültiges Datum") from None


def _zeit(h, mi, s):
    if h is None:
        return None
    if int(h) > 23 or int(mi) > 59 or int(s or 0) > 59:
        raise Unlesbar("Uhrzeit ungültig")
    return f"{int(h):02d}:{mi}:{s or '00'}"


def _strich_art(a, b):
    a, b = int(a), int(b)
    return "tag_monat" if a > 12 >= b else "monat_tag" if b > 12 >= a else None if a != b else "gleich"


def datum(text, reihenfolge) -> tuple[str, str | None]:
    """Datum (und Uhrzeit) -> ('JJJJ-MM-TT', 'HH:MM:SS' oder None). TT.MM.JJJJ ist deutsch; TT/MM/JJJJ fragt, wenn mehrdeutig."""
    t = (text or "").strip()
    if m := _ISO.fullmatch(t):
        return _tag(m[1], m[2], m[3], t), _zeit(m[4], m[5], m[6])
    if m := _PUNKT.fullmatch(t):
        return _tag(m[3], m[2], m[1], t), _zeit(m[4], m[5], m[6])
    if m := _STRICH.fullmatch(t):
        art = _strich_art(m[1], m[2])
        if art is None and reihenfolge is None:
            raise Unlesbar(f"{zitat(t)} ist mehrdeutig (Tag oder Monat zuerst?)", frage="datum", beispiel=t)
        r = reihenfolge if art is None else art
        if art not in (None, "gleich") and reihenfolge and art != reihenfolge:
            raise Unlesbar(f"{zitat(t)} passt nicht zum Datumsformat der Datei")
        t_, m_ = (m[1], m[2]) if r in ("tag_monat", "gleich") else (m[2], m[1])
        return _tag(m[3], m_, t_, t), _zeit(m[4], m[5], m[6])
    raise Unlesbar(f"{zitat(t)} ist kein Datum (erwartet JJJJ-MM-TT oder TT.MM.JJJJ)")


def datum_der_datei(werte) -> str | None:
    arten = {_strich_art(m[1], m[2]) for w in werte if (m := _STRICH.fullmatch((w or "").strip()))} - {None, "gleich"}
    return arten.pop() if len(arten) == 1 else None


def frage(art, beispiel, zeilen=(), gegenstand=None, betroffen=()) -> dict:
    """zeilen: [{nr, betrag, errechnet}], um die es bei `betrag_kurs` geht; `errechnet` steht nur zur Wahl, wenn es bei allen geht.
    gegenstand: die erste betroffene Zeile, {nr, name?, datum?, stueck?, kurs?} laut Datei; betroffen: alle, in derselben Form."""
    f = FRAGEN[art]
    return {"frage": art, "text": f["text"].format(beispiel=beispiel), "beispiel": beispiel,
            "antworten": [a for a in f["antworten"] if a["wert"] != "errechnet" or zeilen and all(z["errechnet"] is not None for z in zeilen)],
            **({"zeilen": list(zeilen)} if zeilen else {}), **({"gegenstand": gegenstand} if gegenstand else {}), **({"betroffen": list(betroffen)} if betroffen else {})}


# --- ZIP ---

def zip_oeffnen(datei) -> zipfile.ZipFile:
    """Datei-Objekt -> ZipFile. Jedes ZIP von außen geht hier durch. Größe des Verzeichnisses und Zahl der Einträge stehen am Schluss der
    Datei und werden vor dem Öffnen geprüft, mit demselben Leser wie in ZipFile (auch ZIP64): Genau so viele Bytes liest ZipFile, die
    Größe kann also nicht lügen. Die Zahl kann es; darum zählen danach die wirklichen Einträge."""
    try:
        ende = zipfile._EndRecData(datei)
        if ende and ende[zipfile._ECD_SIZE] > MAX_VERZEICHNIS:
            raise Unlesbar("Inhaltsverzeichnis des ZIP zu groß")
        if ende and ende[zipfile._ECD_ENTRIES_TOTAL] > MAX_ZIP_DATEIEN:
            raise Unlesbar(f"mehr als {MAX_ZIP_DATEIEN} Dateien im ZIP")
        datei.seek(0)
        z = zipfile.ZipFile(datei)
    except (zipfile.BadZipFile, EOFError, NotImplementedError, ValueError, OSError):
        raise Unlesbar("ZIP beschädigt oder nicht lesbar") from None
    eintraege = z.infolist()
    if len(eintraege) > MAX_ZIP_DATEIEN:
        raise Unlesbar(f"mehr als {MAX_ZIP_DATEIEN} Dateien im ZIP")
    if any(i.flag_bits & 0x1 for i in eintraege):
        raise Unlesbar("verschlüsseltes ZIP")
    if any(i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for i in eintraege):   # LZMA verlangt Speicher nach Angabe der Datei
        raise Unlesbar("Packverfahren des ZIP nicht unterstützt (nur Deflate oder ungepackt)")
    if any(len(i.filename) > MAX_ZIP_NAME for i in eintraege):
        raise Unlesbar(f"Name im ZIP länger als {MAX_ZIP_NAME} Zeichen")
    return z


def entpackt_hoechstens(z, grenze, ab=None, verhaeltnis=VERHAELTNIS) -> int:
    """Bytes, die alle Dateien von z zusammen entpackt haben dürfen, gemessen an der wirklichen Größe des ZIP, nicht an seinen Angaben.
    ab: so viel geht immer (Vorgabe VERHAELTNIS_AB)."""
    z.fp.seek(0, 2)
    return min(grenze, max(VERHAELTNIS_AB if ab is None else ab, verhaeltnis * z.fp.tell()))


def _inhalt(z, i, hoechstens) -> bytes:
    """Inhalt eines Eintrags, höchstens ein Byte über der Grenze. Entpackt wird auch nie mehr, als der Eintrag angibt: Python schnitte den
    Rest nur ab, und eine zu klein angegebene Datei kostete Speicher und Zeit, ohne in der Summe zu stehen. Nie z.read(i): ohne Grenze."""
    with z.open(i) as f:
        return f.read(min(hoechstens, i.file_size) + 1)


def zip_dateien(datei) -> list[tuple]:
    """Datei-Objekt -> [(Dateiname ohne Pfad, SHA-256, holen)]; holen() liest den Inhalt dieser einen Datei. Hier wird jede Datei
    einmal ganz gelesen und geprüft, aber nie mehr als eine gehalten. Grenzen für Anzahl, Einzel- und Gesamtgröße; gelesen wird
    höchstens bis zur Grenze, die Größenangaben im Archiv werden nicht geglaubt."""
    try:
        z = zip_oeffnen(datei)
        aus, summe, grenze = [], 0, entpackt_hoechstens(z, MAX_ENTPACKT)
        for i in z.infolist():
            if i.is_dir():
                continue
            with plaetze.eine_datei:
                inhalt = _inhalt(z, i, min(MAX_DATEI, grenze - summe))
                laenge, sha = len(inhalt), hashlib.sha256(inhalt).hexdigest()
                del inhalt
            summe += laenge
            if summe > grenze or laenge > MAX_DATEI:
                raise Unlesbar("ZIP entpackt zu groß")
            name = re.split(r"[\\/]", i.filename)[-1]
            aus.append((name, sha, lambda i=i: _inhalt(z, i, MAX_DATEI)))
        return aus
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, NotImplementedError, ValueError, OSError, RuntimeError,
            zlib.error, lzma.LZMAError):
        raise Unlesbar("ZIP beschädigt oder nicht lesbar") from None


# --- Zeilen der Formate ---

@dataclass
class Zeile:
    """Eine Zeile einer Importdatei. buchung in API-Form ohne isin/gegen_isin (die löst stapel.py über kennung/gegen auf)."""
    nr: int
    roh: str = ""
    buchung: dict | None = None
    kennung: dict = field(default_factory=dict)     # isin, wkn, symbol, name, waehrung
    gegen: dict | None = None
    depot: str | None = None                        # Name des Depots laut Datei
    heutig: bool = False                            # Stück in heutiger Stückelung (PP, Wealthfolio)
    grund: str | None = None                        # nicht lesbar
    spalte: str | None = None
    frage: str | None = None
    beispiel: str | None = None
    hinweise: list = field(default_factory=list)
    uebersprungen: bool = False                     # grund sagt, warum
    konto: dict | None = None                       # Einzahlung oder Auszahlung (kontozeile) statt einer Buchung im Depot


class Werte:
    """Eine Zeile als {kanonische Spalte: Text}; Zahlen und Daten im Format der Datei, Fehler nennen die Spalte der Datei."""

    def __init__(self, werte, namen, dezimal, reihenfolge):
        self.w, self.namen, self.dezimal, self.reihenfolge = werte, namen, dezimal, reihenfolge

    def text(self, k) -> str:
        return self.w.get(k, "")

    def _fehler(self, k, e):
        e.spalte = self.namen.get(k, k)
        return e

    def zahl(self, k) -> Decimal | None:
        try:
            return zahl(self.text(k), self.dezimal)
        except Unlesbar as e:
            raise self._fehler(k, e) from None

    def datum(self, k):
        if not self.text(k):
            return None, None
        try:
            return datum(self.text(k), self.reihenfolge)
        except Unlesbar as e:
            raise self._fehler(k, e) from None

    def unlesbar(self, k, grund):
        return Unlesbar(grund, spalte=self.namen.get(k, k))

    def uebersprungen(self, grund):
        return Unlesbar(grund, uebersprungen=True)


def zeilen_lesen(kopf, daten, aliase, zeile_fn, optionen=None, *, dezimal=None, zahlen=(), daten_spalten=()):
    """Alle Zeilen über zeile_fn(Werte) -> Zeile (ohne nr). Zahlen- und Datumsformat: Antwort aus optionen, sonst aus der Datei,
    sonst je Wert (eindeutig) bzw. Frage. Gibt (zeilen, fragen)."""
    optionen = optionen or {}
    idx = spalten(kopf, aliase)
    namen = {k: kopf[i] for k, i in idx.items()}
    roh = [(nr, w, {k: zelle(w[i]) if i < len(w) else "" for k, i in idx.items()}) for nr, w in daten]
    dezimal = optionen.get("dezimal") or dezimal or dezimal_der_datei([v.get(k, "") for _, _, v in roh for k in zahlen])
    reihe = optionen.get("datum") or datum_der_datei([v.get(k, "") for _, _, v in roh for k in daten_spalten])
    aus, fragen = [], {}
    for nr, w, v in roh:
        text = ";".join(w)[:300]
        try:
            if w[0].lstrip().startswith("#"):
                raise Unlesbar("Zeile beginnt mit #", uebersprungen=True)
            if any(x.strip() for x in w[len(kopf):]):
                raise Unlesbar(f"{len(w)} Zellen, die Kopfzeile hat {len(kopf)}: ist das Komma zugleich Trennzeichen und Dezimalzeichen? "
                               "Dann Zahlen in Anführungszeichen setzen oder ; als Trennzeichen nehmen")
            if any("\0" in x for x in w):
                raise Unlesbar("Zeile enthält ein Nullzeichen")
            z = zeile_fn(Werte(v, namen, dezimal, reihe))
            z.nr, z.roh = nr, text
        except (ValueError, ArithmeticError):   # kaputte Werte (Überlauf, ungültige Rechnung): nicht lesbar, nie Fehler 500
            z = Zeile(nr, text, grund="Wert außerhalb des Bereichs")
        except Unlesbar as e:
            z = Zeile(nr, text, grund=e.grund, spalte=e.spalte, frage=e.frage, beispiel=e.beispiel, uebersprungen=e.uebersprungen)
            if e.frage:
                fragen.setdefault(e.frage, frage(e.frage, e.beispiel, gegenstand={"nr": nr}))
        aus.append(z)
    return aus, list(fragen.values())


def kontozeile(w: Werte, art, datum, betrag, *, feld, konto=None, depot=None, notiz=None, hinweise=()) -> Zeile:
    """Einzahlung oder Auszahlung auf ein Bankkonto; feld: Spalte des Betrags. Eine Auszahlung darf ein Minus tragen, eine Einzahlung nie."""
    if datum is None:
        raise w.unlesbar("datum", "Datum fehlt")
    if betrag is None:
        raise w.unlesbar(feld, "Betrag fehlt")
    try:
        ct = cent(betrag)
    except ValueError as e:
        raise w.unlesbar(feld, str(e)) from None
    if not ct or ct < 0 and art == "einzahlung":
        raise w.unlesbar(feld, "Betrag ist 0" if not ct else "negativ; eine Einzahlung steht ohne Vorzeichen")
    return Zeile(0, konto={"art": art, "datum": datum, "betrag_kw": abs(ct), "waehrung": waehrung_von(w), "name": konto or None, "notiz": notiz or None},
                 depot=depot or None, hinweise=list(hinweise))


def waehrung_von(w: Werte):
    """Währung der Zeile (Spalte `waehrung` oder `kurs_waehrung`) oder None."""
    feld = "waehrung" if "waehrung" in w.namen else "kurs_waehrung"
    kuerzel = w.text(feld).upper() or None
    if kuerzel and not waehrung.gueltig(kuerzel):
        raise w.unlesbar(feld, waehrung.TEXT)
    return kuerzel


def runde_ct(d: Decimal) -> Decimal:
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


KENNUNG = re.compile(r"\[lotwise((?: [a-z_]+(?:=[^\s\]]+)?)*)\]\s*$")   # nur am Ende der Notiz


def kennung(**felder) -> str:
    """Eindeutige Kennung der eigenen Exporte in der Notiz, z. B. „[lotwise folge=fifo art=einlieferung offen]“."""
    return "[lotwise" + "".join(f" {k}" if v is True else f" {k}={urllib.parse.quote(str(v), safe='')}"
                                for k, v in felder.items() if v not in (None, False)) + "]"


def kennung_lesen(text) -> tuple[dict, str | None]:
    """Notiz -> (Felder der Kennung am Ende, übrige Notiz). Ohne Kennung bleibt die Notiz unverändert; aus freiem Text wird nie
    etwas abgeleitet. Nur für Dateien, die unser Export erzeugt hat (die Leser prüfen das an der Kopfzeile)."""
    m = KENNUNG.search(text or "")
    if not m:
        return {}, text or None
    felder = {}
    for teil in m[1].split():
        k, _, v = teil.partition("=")
        felder[k] = urllib.parse.unquote(v) if v else True
    rest = (text[:m.start()] + text[m.end():]).strip()
    return felder, rest or None

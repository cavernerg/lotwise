"""Was ein KI-Programm zu sehen bekommt.

Jedes Werkzeug beschreibt seine Antwort als Form: eine Liste der erlaubten Felder mit ihrer Sorte. Was nicht in der Form steht,
geht nicht hinaus; ein neues Feld in der Datenbank ist damit von selbst unsichtbar. Beträge und Stückzahlen fehlen bei „verborgen“,
persönliche Angaben (Name, Anschrift, IBAN, volle Nummern) fehlen immer. In freien Texten ist beides eine Ersetzung nach Mustern:
ein Sichtschutz, keine Garantie.
Was jemand anderes als Lotwise bestimmt haben kann (Text eines Belegs oder einer Datei, Namen, Notizen, Gründe), steht immer in derselben Kapsel
{"inhalt_aus_dokument": …}: So sieht das KI-Programm an jeder Stelle, wo Daten anfangen und Anweisungen enden."""
import functools
import re
import unicodedata
from dataclasses import dataclass

from lotwise.einlesen import bewegungen
from lotwise.kurse.stammdaten import LISTEN

TEXT_MAX = 4000
RAND = 200          # so viel wird über die Grenze hinaus gelesen und danach wieder abgeschnitten: am Schnitt steht nie eine halbe Nummer
PLATZ, PLATZ_Z = "••••• €", "•••••"

# --- Beträge in Texten: dieselbe Regel wie ohneBetraege in oberflaeche/js/format.js, gemeinsame Fälle in tests/faelle_verbergen.json
# Jede Wiederholung hat eine Obergrenze: sonst hielte ein langer Text aus Ziffern oder Punkten den ganzen Prozess auf.
_W = "(?:€|EUR|Euro|USD|CHF|GBP|JPY|CAD|AUD|NZD|SEK|NOK|DKK|PLN|CZK|HUF|HKD|SGD|CNY|ZAR|TRY)"
_Z = r"\d(?:[\d.,]|['’](?=\d{3})|[ \u00a0](?=\d{3}\b)){0,30}"
_TAG = r"(?!\d{1,2}\.\d{1,2}\.\d{2}|\d{4}-\d\d-)"
_GELD = re.compile(rf"(…\d{{2,4}}[ \u00a0](?:(?!€){_W})(?![A-Za-z]))|[-−+]?{_Z}[ \u00a0]?{_W}(?![A-Za-z])(?![ \u00a0]*je\b)", re.A)
_GELD_VOR = re.compile(rf"(^|[^A-Za-z])({_W})[ \u00a0]?[-−+]?[ \u00a0]?{_TAG}{_Z}(?![ \u00a0]*(?:€|[A-Z]{{3}})?[ \u00a0]*je\b)", re.A)
_STUECK = re.compile(rf"{_Z}[ \u00a0]*(Stück|Stk\b\.?|Anteile?\b|Aktien?\b)", re.A)
_STK_NOM = re.compile(rf"\b(STK/NOM|STK|NOM|Stk\.|Stück|Nominale?|Nennwert)(:?)[ \u00a0]*{_TAG}{_Z}", re.A)
_ABGESCHNITTEN = re.compile(r"[-−+]?[ \u00a0]?\b(?:\d{1,3}(?:\.\d{3}){1,8}(?:,\d{0,20})?|\d{1,3}(?:\.\d{3}){0,8}\.\d{0,2}|\d{1,30},\d{0,20})[ \u00a0]?…", re.A)
_OHNE_WAEHRUNG = re.compile(r"[-−+]?[ \u00a0]?\b(?:\d{1,3}(?:\.\d{3}){1,8}|\d{1,30}),\d{2}(?!\d|[,.]\d)(?![ \u00a0]*(?:%|(?:€|[A-Z]{3}|[Ee]uro|EURO)?[ \u00a0]*je\b))", re.A)
# „1029.90“ und „1,029.90“: Punkt und zwei Nachkommastellen, aber kein Tag („31.12.“, „30.09.2026“) und keine Uhrzeit
_MIT_PUNKT = re.compile(r"(^|[^\d.,:])([-−+]?)(?!\d{1,2}\.(?:0[1-9]|1[0-2])\.)(?:\d{1,3}(?:,\d{3}){1,8}|\d{1,30})\.\d{2}(?!\d|[,.]\d)"
                        r"(?![ \u00a0]*(?:%|Uhr\b|(?:€|[A-Z]{3}|Euro)?[ \u00a0]*je\b))", re.A)
# Nur hier, nicht in der Oberfläche: weitere Schreibweisen aus frei geschriebenen Texten. Was hinausgeht, holt niemand zurück; im Zweifel wird
# verborgen. Dieselben Obergrenzen; „+“ hinter einer Wiederholung: einmal gelesen, wird nicht kürzer noch einmal versucht.
_NAME = (r"(?:€|£|¥|(?:US|CA|AU|NZ|HK|C|A|S)?\$|euros?|eur|cents?|(?:US-?)?Dollars?|usd|Pfund|gbp|Schweizer Franken|Franken|sfr|chf|Yen|jpy|Kronen?|nok|dkk|"
         r"Zloty|pln|Forint|huf|Rubel|Rand|Lira)(?![^\W\d_])")
_VIEL = r"(?:Tsd|Tausend|Mio|Mill|Millionen?|Mrd|Milliarden?)(?![^\W\d_])\.?"
# Ein Kurs je Stück bleibt, „5.000 € je Monat“ nicht: Nach „je“ muss etwas stehen, wovon man Stücke hat.
_EINHEIT = (r"(?:je|pro)[ \u00a0]{1,2}(?:\d{1,4}[ \u00a0])?(?:Stück|Stk|St\b|Anteil|Aktie|Fonds|ETF|Wertpapier|Papier|Zertifikat|(?:Options|Genuss)?schein|"
            r"(?:Bezugs)?recht|Einheit|Unze|Gramm|share|unit)")
_JE = rf"(?![ \u00a0]*(?:%|(?:{_NAME})?[ \u00a0]*{_EINHEIT}))"
_STRICH = r"[,.][-‐-―−]{1,2}"
_ZG = _Z + "+"
_ZA = r"(?<!\d)(?<!\d[.,'’])" + _ZG          # nur am Anfang einer Zahl angesetzt, sonst kostet jede Ziffer eines langen Textes einen Versuch
_GELD_FREI = re.compile(rf"(…\d{{2,4}}[ \u00a0]{_NAME})|[-−+]?{_ZA}(?:(?<=[,.])[-‐-―−]{{1,2}})?[ \u00a0]{{0,2}}(?:(?:{_VIEL}|[Tk](?=[ \u00a0]?(?:€|\$|eur)))[ \u00a0]{{0,2}})?{_NAME}{_JE}", re.I)
_GELD_VOR_FREI = re.compile(rf"(^|[^\W\d_]\b|[\W\d_])((?:[Tk](?=€|\$|eur))?{_NAME}):?[ \u00a0]?[-−+]?[ \u00a0]?{_TAG}{_ZG}{_JE}", re.I)
_JE_FREI = re.compile(rf"[-−+]?(?<![\d.,:])(?:\d{{1,3}}(?:[.,'’]\d{{3}}){{1,8}}+(?:[.,]\d{{1,2}})?|\d{{1,30}}+[.,]\d{{2}})(?![\d%])(?=[ \u00a0]{{0,2}}(?:je|pro)\b){_JE}", re.I)
_EINE_STELLE = re.compile(rf"[-−+]?(?<![\d.,:])(?:\d{{1,3}}(?:\.\d{{3}}){{1,8}}+|\d{{4,30}}+),\d(?!\d|[.,]\d){_JE}", re.I)
_BESTAND = re.compile(r"(?<![^\W\d_])((?:Bestand|Stückzahl|Guthaben|Saldo|Kontostand|Depotwert)(?:[ \u00a0](?:zum|am|per|vom)[ \u00a0]\d{1,2}\.\d{1,2}\.\d{4})?"
                      rf"[ \u00a0]?[:=]?[ \u00a0]?(?:(?:von|ist|beträgt)[ \u00a0])?)[-−+]?(?!\d{{1,2}}\.\d{{1,2}}\.|\d{{4}}-\d\d-){_ZG}{_JE}", re.I)
_VIEL_FREI = re.compile(rf"[-−+]?{_ZA}[ \u00a0]{{0,2}}({_VIEL})", re.I)
_STUECK_FREI = re.compile(rf"{_ZA}[ \u00a0]{{0,2}}(Stücke?n?|Stk|St(?!\.?[ \u00a0]?Gallen)|Anteile?n?|Aktien?|shares?)(?![^\W\d_])", re.I)
_STRICH_FREI = re.compile(rf"(?<![\d.,])[-−+]?(?:\d{{1,3}}(?:[.' \u00a0]\d{{3}}){{1,8}}|\d{{1,15}}){_STRICH}(?![-‐-―−]?\d)")
# „12.500“, „12 500“, „12'500“, „1,250,000“ ohne Währung; „12,345“ und „0.125“ bleiben, das sind Kurse
_TAUSENDER = re.compile(r"(?<![\d.,:'’…])(?<!\d[ \u00a0])[-−+]?(?!0)\d{1,3}(?:(?:\.\d{3}){1,8}|(?:['’]\d{3}){1,8}|(?:[ \u00a0]\d{3}){1,8}|(?:,\d{3}){2,8})"
                        rf"(?!\d|[.,:'’]\d|[ \u00a0]\d){_JE}", re.I)

# Zahlen, die weder Betrag noch Stückzahl des Nutzers sind: Auftragsnummer, Basispreis, Laufzeit im Namen, Umtauschverhältnis, Kurs
_ENDE = rf"(?![.,]?\d|[ \u00a0]?…|[ \u00a0]{{0,2}}(?:{_NAME}|{_VIEL}|[Tk](?:€|\$|eur)|Stücke?|Stk|St\b|Anteil|Aktie|shares?))"
_NEU = r"[ \u00a0](?:(?:neue|alte|junge)[ \u00a0])?Aktien?"
_BLEIBT = re.compile(rf"(?<![^\W\d_])(?:(?:Order|Auftrag)(?:s?-?(?:Nr\.?|Nummer))?:?[ \u00a0]\d{{3}}\.\d{{3}}\.\d{{3}}{_ENDE}"
                     rf"|(?:Strike|Basispreis):?[ \u00a0]\d{{1,3}}(?:\.\d{{3}}){{1,2}}{_ENDE}|(?!eur|€){_NAME}[ \u00a0]20\d\d(?=[ \u00a0](?:ETF|ETC|ETN|UCITS|Fonds|Fund|Bond)\b(?!-))"
                     rf"|Kurs:?[ \u00a0](?:\d{{1,3}}(?:\.\d{{3}}){{1,2}}|\d{{1,6}}),\d{{2,4}}(?![.,]?\d|[ \u00a0]?…|[ \u00a0]{{0,2}}{_VIEL}))"
                     rf"|(?<![\d.,:'’])(?<!\d[ \u00a0])(?:\d{{1,3}}(?:\.\d{{3}}){{1,2}}(?=[ \u00a0](?:Strike|Punkten?)\b)|1{_NEU}[ \u00a0]?=[ \u00a0]?\d{{1,3}}{_NEU}\b|\d{{1,3}}{_NEU}[ \u00a0]?=[ \u00a0]?1{_NEU}\b)", re.I)

# Andere Leerzeichen (schmal, Halbgeviert) und Ziffern in voller Breite, Zeichen für Zeichen: so finden alle Muster sie auch
_GLATT = str.maketrans({"_": " ", **{c: " " for c in "\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000"},
                        **{0xFF10 + i: str(i) for i in range(10)}})


def _wie_leerzeichen(ersetzen):
    """Der Unterstrich trennt Wörter (Dateinamen), gilt in Suchmustern aber als Buchstabe: gesucht wird im Text mit Leerzeichen
    an seiner Stelle; findet sich nichts, bleibt der Text, wie er ist."""
    @functools.wraps(ersetzen)
    def fn(text, *mehr):
        glatt = text.translate(_GLATT)
        neu = ersetzen(glatt, *mehr)
        return text if neu == glatt else neu
    return fn


@_wie_leerzeichen
def ohne_betraege(text: str) -> str:
    """Beträge und Stückzahlen durch Platzhalter ersetzt; Prozente, Kurse je Stück und Datum bleiben."""
    aus, i = [], 0
    for m in _BLEIBT.finditer(text):
        aus += _verbergen(text[i:m.start()]), m[0]
        i = m.end()
    return "".join(aus) + _verbergen(text[i:])


def _verbergen(text):
    text = _GELD.sub(lambda m: m[1] or PLATZ, text)          # „…03 EUR“ ist ein Bankkonto, kein Betrag
    text = _GELD_FREI.sub(lambda m: m[1] or PLATZ, text)
    text = _GELD_VOR.sub(rf"\1\2 {PLATZ_Z}", text)
    text = _STUECK.sub(rf"{PLATZ_Z} \1", text)
    text = _STK_NOM.sub(rf"\1\2 {PLATZ_Z}", text)
    text = _ABGESCHNITTEN.sub(f" {PLATZ_Z}…", text)
    text = _MIT_PUNKT.sub(rf"\1{PLATZ_Z}", _OHNE_WAEHRUNG.sub(PLATZ_Z, text))
    text = _BESTAND.sub(rf"\1{PLATZ_Z}", _EINE_STELLE.sub(PLATZ_Z, _JE_FREI.sub(PLATZ_Z, text)))
    text = _GELD_VOR_FREI.sub(rf"\1\2 {PLATZ_Z}", text)
    text = _STUECK_FREI.sub(rf"{PLATZ_Z} \1", _VIEL_FREI.sub(rf"{PLATZ_Z} \1", text))
    return _TAUSENDER.sub(PLATZ_Z, _STRICH_FREI.sub(PLATZ_Z, text))


# --- Persönliche Angaben
_IBAN_TRENNER = "*+=~'’‘`´#\"\\()[]<>&!? \n\u00a0-./:,;|·•\u2010\u2011\u2012\u2013\u2014\u2015\u2212"       # die Prüfziffer entscheidet, nicht der Trenner
_T = f"[{re.escape(_IBAN_TRENNER)}]{{0,3}}"
_IBAN_ANFANG = re.compile(rf"(?:(?<![A-Z0-9])|(?<=IBAN))([A-Z]{{2}}){_T}\d{_T}\d", re.I | re.A)
_KENNUNG = r"(?<![A-Za-z0-9])[A-Z]{2}[A-Z0-9]{9}\d(?![A-Za-z0-9])"
_ISIN_FORM = re.compile(_KENNUNG)
_BIC = re.compile(r"\b(BIC(?:/SWIFT)?(?:-Code)?)[:\s]*[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?\b")
_NACH_WORT = re.compile(r"((?:Konto|Kto|Depot|Kunden|Kd|Steuer|Identifikations|BLZ|IBAN)[\w.-]{0,30}(?:[ \u00a0]?(?:Nr|Nummer|ID)\.?)?[:\s]*)"
                        r"(\d(?:[ /-]?\d){6,}|\d{2}\s{1,2}\d{3}\s{1,2}\d{3}\s{1,2}\d{3}(?!\d))", re.I)
# Kennungen, Tage, Zeitpunkte und Beträge bleiben; was dann noch lang ist, ist eine Nummer.
_NUMMERN = re.compile(
    rf"(?P<bleibt>{_KENNUNG}|(?<!\d)\d{{1,2}}\.\d{{1,2}}\.\d{{4}}(?!\d)|(?<!\d)\d{{4}}-\d\d-\d\d(?:T[\d:.]{1,20}Z?)?(?!\d)"
    r"|(?<!\d)\d{1,3}(?:[.'’]\d{3}){1,8}(?:[.,]\d+)?(?!\d)|(?<!\d)\d+[.,]\d{1,6}(?!\d))"
    r"|(?<!\d)(?:\d{3}[ /])?\d{7} ?\d\d(?!\d)|(?<!\d)\d{2}\s{1,2}\d{3}\s{1,2}\d{3}\s{1,2}\d{3}(?!\d|[.,]\d)"
    r"|(?<!\d)\d{2,3}/\d{3}/\d{4,5}(?!\d)|\d{7,}")


def _kurz(nummer):
    return "…" + re.sub(r"\D", "", nummer)[-2:]


def _ohne_iban(text):
    """Gültige IBAN, auch klein geschrieben, in Blöcken, mit Strichen, Doppelpunkten oder anderen Trennern und über Zeilenumbrüche; danach die Regel der Kontobewegungen (ausdrücklich als IBAN benannt)."""
    i = 0
    while m := _IBAN_ANFANG.search(text, i):
        i = m.start() + 2
        laenge = bewegungen.IBAN_LAENGE.get(m.group(1).upper())
        if laenge is None or _ISIN_FORM.match(text, m.start()):
            continue
        zeichen, j = "", m.start()
        while j < len(text) and len(zeichen) < laenge and (text[j] in _IBAN_TRENNER or re.match("[A-Za-z0-9]", text[j])):
            zeichen += "" if text[j] in _IBAN_TRENNER else text[j].upper()
            j += 1
        if len(zeichen) == laenge and int("".join(str(int(x, 36)) for x in zeichen[4:] + zeichen[:4])) % 97 == 1:
            text = text[:m.start()] + "…" + zeichen[-2:] + text[j:]
    return bewegungen._NACH_IBAN.sub(lambda m: "IBAN …" + re.sub(r"\W", "", m.group(1))[-2:], text)


def _schreibweisen(wort):
    """„Müller“ auch als MUELLER und Muller."""
    um = {"ä": "(?:ä|ae|a)", "ö": "(?:ö|oe|o)", "ü": "(?:ü|ue|u)", "ß": "(?:ß|ss)"}
    return "".join(um.get(z, re.escape(z)) for z in unicodedata.normalize("NFC", wort).lower())


def _personen_muster(bekannt):
    """Ganze Angaben zuerst (auch über Zeilenumbrüche), dann ihre einzelnen Wörter ab vier Buchstaben."""
    ganz, einzeln = set(), set()
    for zeile in bekannt:
        woerter = re.findall(r"[\w.'-]+", zeile or "")
        if not woerter or len("".join(woerter)) < 3:
            continue
        ganz.add(r"[\s,.-]{0,20}".join(_schreibweisen(w) for w in woerter))
        einzeln |= {_schreibweisen(w) for w in woerter if len(w) >= 4 and w[0].isalpha()}
    teile = sorted(ganz, key=len, reverse=True) + sorted(einzeln, key=len, reverse=True)
    # Der Rand: kein Buchstabe daneben („Beispielfrau2024“ zählt, „Bergbau“ nicht), außer ein neues Wort beginnt groß („RechnungBeispielfrau“),
    # und keine Ziffer neben einer Ziffer („Beispielweg 51“ ist nicht „Beispielweg 5“).
    wechsel, zahl = r"(?-i:(?<=[a-zäöüß])(?=[A-ZÄÖÜ]))", r"(?:(?<!\d)|(?!\d))"
    return re.compile(rf"(?:(?<![^\W\d_])|{wechsel}){zahl}(?:{'|'.join(teile)})(?:(?![^\W\d_])|{wechsel}){zahl}", re.I) if teile else None


@_wie_leerzeichen
def ohne_personen(text: str, bekannt=()) -> str:
    """IBAN, BIC, Steuer-ID, Depot- und Kontonummern auf „…12“ gekürzt, bekannte Namen und Anschriften durch [Inhaber] ersetzt."""
    if (m := _personen_muster(bekannt)):
        text = m.sub("[Inhaber]", text)
    text = _BIC.sub(r"\1 …", _ohne_iban(text))
    text = _NACH_WORT.sub(lambda m: m.group(1) + _kurz(m.group(2)), text)
    return _NUMMERN.sub(lambda m: m.group(0) if m.group("bleibt") else _kurz(m.group(0)), text)


def _saeubern(text):
    """Ohne Steuer- und Richtungszeichen (sie könnten Inhalt verstecken); Zeilenumbrüche bleiben."""
    text = text.replace("\r\n", "\n").replace("\t", " ")
    return "".join(z for z in text if z == "\n" or unicodedata.category(z)[0] != "C")


_BUCHSTABEN = str.maketrans("0123456789abcdef", "ghijklmnopabcdef")


def kennung(zufall: bytes) -> str:
    """Kennung, die das KI-Programm zurückgeben muss: nur Buchstaben, sonst kürzt `ohne_personen` sie wie eine Kontonummer."""
    return zufall.hex().translate(_BUCHSTABEN)


# --- Formen
class _Sorte:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return self.name


K = _Sorte("Kennung, Tag, Auswahlwert, Anzahl, Prozent, Kurs je Stück")
G = _Sorte("Betrag oder Stückzahl")
N = _Sorte("Name eines Wertpapiers")
T = _Sorte("Text von Lotwise")
D = _Sorte("Text aus einem Dokument, einer Datei oder einem freien Feld")
W = _Sorte("kurzer Wert aus einem freien Feld: Kürzel und Werte der Auswahllisten offen, alles andere wie D")
F = _Sorte("fester Text von Lotwise selbst (Anleitung, Vorlage), ohne Angaben des Nutzers")


@dataclass(frozen=True)
class Je:
    """Objekt mit freien Schlüsseln (Kennungen) und gleicher Form der Werte."""
    form: object


_ZAHL = re.compile(r"[-+]?\d{1,15}(?:\.\d{1,12})?")          # gelesene Werte stehen als Text im Extrakt
_KENNWORT = re.compile(r"[\w.:+/%-]{0,64}")
_KUERZEL = re.compile(r"[\w.:^=&+/%-]{0,20}")
_BEKANNT = frozenset(w for werte in LISTEN.values() for w in werte)


# Werte von Lotwise in Kennungsfeldern, die keine Kennung sind: Lösung einer Frage, Bankkonto ohne Nummer (depots.maskiert), Trennzeichen der Vorlage.
# Wer einen neuen vergibt, nimmt ein Wort ohne Leerzeichen oder trägt ihn hier ein; sonst steht er als fremder Text in der Kapsel.
FESTE = frozenset(("von selbst", "Dokument gelöscht", "ohne Nummer", ";", ","))
_NUMMER = re.compile(r"…\d{0,4}(?: [A-Z]{3})?")              # „…03“, „…03 EUR“: ein Bankkonto
_ZITAT = re.compile(r"„([^“]*)(?:“|\Z)")               # ohne Ende (gekürzter Satz): bis zum Schluss
_FELDNAME = re.compile(rf"{_KENNWORT.pattern}|zeile \d{{1,6}}|\[\d{{1,4}}\]")          # [1]: Nummer eines Zitats


def kapsel(text):
    return {"inhalt_aus_dokument": text}


def ohne_zitate(x, form):
    """Sätze von Lotwise zitieren in „…“ auch Namen und Zellen einer Datei (buchen.zitat). Hat die Form ein Feld `zitate`, stehen sie dort in der
    Kapsel, im Satz ihre Nummer. Beschriftungen von Lotwise in „…“ wandern mit; die Reihenfolge sagt, was wohin gehört."""
    zitate = []

    def nummer(text):
        if text not in zitate:
            zitate.append(text)
        return f"[{zitate.index(text) + 1}]"

    def ersetzen(text):
        return _ZITAT.sub(lambda m: f"„{nummer(m[1])}“", text) if isinstance(text, str) else text
    aus = {}
    for k, v in x.items():
        if form.get(k) is T:
            v = ersetzen(v)
        elif isinstance(form.get(k), Je) and form[k].form is T and isinstance(v, dict):       # ein Feldname ist ein Wort, sonst hat ihn jemand erfunden
            v = {f if _FELDNAME.fullmatch(f) else nummer(f): ersetzen(t) for f, t in ((str(f), t) for f, t in v.items())}
        aus[k] = v
    return {**aus, "zitate": zitate} if zitate else aus


@dataclass(frozen=True)
class Sicht:
    """Sicht eines Zugangs auf die Daten."""
    betraege: bool
    bekannt: tuple | list = ()

    def text(self, t, grenze=TEXT_MAX):
        if t is None:
            return None
        roh, lesen = str(t), 4 * (grenze + RAND)          # erst kürzen, dann suchen: die Länge bestimmt der Absender
        t = _saeubern(roh[:lesen])
        lang = len(t) > grenze + RAND or len(roh) > lesen
        t = ohne_personen(t[:grenze + RAND], self.bekannt)
        if not self.betraege:
            t = ohne_betraege(t)
        if lang:
            t = t[:-RAND]
        return t if len(t) <= grenze and not lang else t[:grenze] + " … (gekürzt)"

    def _kennung(self, x):
        if not isinstance(x, str):
            return x if isinstance(x, (int, float, bool)) or x is None else None
        if _KENNWORT.fullmatch(x) and ohne_personen(x, self.bekannt) == x:
            return x
        t = self.text(x, 300)                             # keine Kennung: könnte Text von jemand anderem sein
        return t if t in FESTE or t in _BEKANNT or any(m.fullmatch(t) for m in (_KENNWORT, _KUERZEL, _NUMMER)) else kapsel(t)

    def _schluesselwort(self, k):
        return ohne_personen(k, self.bekannt) if _FELDNAME.fullmatch(k) else "unbekannt"

    def sieb(self, x, form):
        if isinstance(form, dict):
            if "zitate" in form and isinstance(x, dict):
                x = ohne_zitate(x, form)
            return {k: self.sieb(x[k], f) for k, f in form.items() if k in x} if isinstance(x, dict) else None
        if isinstance(form, list):
            return [self.sieb(v, form[0]) for v in x] if isinstance(x, (list, tuple)) else None
        if isinstance(form, Je):
            return {self._schluesselwort(str(k)): self.sieb(v, form.form) for k, v in x.items()} if isinstance(x, dict) else None
        if x is None:
            return None
        if form is K:
            return self._kennung(x)
        if form is G:
            return x if self.betraege and (isinstance(x, (int, float)) or isinstance(x, str) and _ZAHL.fullmatch(x)) else None
        if form is N:
            x = ohne_personen(_saeubern(str(x)[:1000])[:400])
            return kapsel((x if self.betraege else ohne_betraege(x))[:200])
        if form is F:
            return x
        if form is D:
            return kapsel(self.text(x))
        if form is W:
            return self._kennung(x) if not isinstance(x, str) or x in _BEKANNT or _KUERZEL.fullmatch(x) else kapsel(self.text(x, 300))
        return self.text(x)

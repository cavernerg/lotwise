"""Nachhandelsdateien der Deutschen Börse: kostenlos, 15 Minuten verzögert, je Platz und Minute eine Datei mit allen Geschäften.

Dateiliste {API}<Kennung> (JSON, CurrentFiles: Namen), Datei {API}download/<Name>: 301 auf eine signierte Adresse beim Speicher.
Erlaubt sind genau diese zwei Rechner, der zweite nur als einzelner Sprung aus einem Download; jede andere Weiterleitung ist ein Fehler.
Vor jeder Anfrage wird der Name aufgelöst und geprüft wie beim Versand der Meldungen (bote.py). Die signierte Adresse steht in keinem Log.
Datei: gzip, je Zeile ein JSON-Objekt. Gelesen wird als Strom mit Obergrenzen, behalten nur der letzte Kurs der gesuchten ISIN.
Als Kurs zählt eine Zeile mit Preis je Stück (MONE) in Euro, Menge und Preis über 0, ohne Storno (CANC); alles andere wird überlesen:
Xetra handelt manche Papiere auch in Dollar.
Die Minute im Namen ist die der Veröffentlichung (UTC), gehandelt wurde nie später: Mit der neuesten Datei beginnen und aufhören, sobald
für jedes gesuchte Papier ein Geschäft da ist, das keine ältere Datei mehr überbieten kann."""
import contextlib
import datetime as dt
import functools
import http.client
import io
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.request
import zlib
from urllib.parse import urlsplit

from lotwise.kurse.tag import Abruf, Abruffehler, Bedingungen, Kurs
from lotwise.meldungen.bote import _nicht_oeffentlich

NAME, KENNUNG = "Deutsche Börse", "deutsche_boerse"
SPEICHER = "storage.googleapis.com"                 # nur als Sprung aus einem Download
HOSTS = ("mfs.deutsche-boerse.com", SPEICHER)
API = f"https://{HOSTS[0]}/api/"
KENNUNGEN = {"Tradegate": "DGAT-posttrade", "Xetra": "DETR-posttrade", "Frankfurt": "DFRA-posttrade"}
PLAETZE = tuple(KENNUNGEN)
WAEHRUNG = "EUR"
VERZOEGERUNG_MIN = 15
KLEINSTER_TAKT = 300
ABSTAND_S = 0.5
MAX_JE_ABRUF = 100                                  # drei Plätze mit je einer Liste und dem ganzen Fenster von 31 Minuten
MAX_JE_TAG = 3000                                   # alle drei Plätze den ganzen Tag sind rund 2.500
BEDINGUNGEN = Bedingungen("https://mfs.deutsche-boerse.com/DGAT-posttrade", "2026-12-21",
                          "Die Kurse sind kostenlos, solange du sie nicht verkaufst oder weitergibst.")
MAX_LISTE = 2_000_000
MAX_GEPACKT, MAX_ENTPACKT, MAX_ZEILE = 3_000_000, 40_000_000, 16_384      # gesehen: 250 KB, 3,8 MB, 500 Zeichen
STUECK = 65_536
WARTEN_S, GESAMT_S = 20, 60                         # auf das nächste Byte; eine Anfrage im Ganzen, samt Sprung
KOPF = {"User-Agent": "Lotwise"}                    # nichts über den Betreiber
_ZEIT = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z")


# --- Netz ---
class _KeinSprung(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None                                 # die 3xx-Antwort kommt als HTTPError


class _BisEnde(io.RawIOBase):
    """Liest vom Socket nur bis zu einem festen Zeitpunkt. Das Zeitlimit des Sockets allein beginnt mit jedem Byte von vorn."""

    def __init__(self, sock, ende):
        self.sock, self.ende, self.roh = sock, ende, sock.makefile("rb", buffering=0)

    def readable(self):
        return True

    def readinto(self, puffer):
        rest = self.ende - time.monotonic()
        if rest <= 0:
            raise TimeoutError
        self.sock.settimeout(min(WARTEN_S, rest))
        return self.roh.readinto(puffer)

    def close(self):
        self.roh.close()
        super().close()


class _Antwort(http.client.HTTPResponse):
    """Statuszeile, Kopfzeilen und Inhalt kommen über _BisEnde."""

    def __init__(self, sock, *a, ende, **kw):
        super().__init__(sock, *a, **kw)
        self.fp.close()
        self.fp = io.BufferedReader(_BisEnde(sock, ende))


class _Verbindung(http.client.HTTPSConnection):
    def __init__(self, *a, ende, **kw):
        super().__init__(*a, **kw)
        self.response_class = functools.partial(_Antwort, ende=ende)


class _MitFrist(urllib.request.HTTPSHandler):
    def https_open(self, anfrage):
        return self.do_open(functools.partial(_Verbindung, ende=anfrage.ende), anfrage, context=self._context)


def oeffner_bauen(kontext=None):
    return urllib.request.build_opener(_KeinSprung, _MitFrist(context=kontext))


_oeffner = oeffner_bauen()


class _Strom:
    """Antwort, deren Fehler mitten im Lesen als Abruffehler kommen."""

    def __init__(self, antwort):
        self.antwort = antwort

    def read(self, n):
        try:
            stueck = self.antwort.read(n)
        except (OSError, ValueError, http.client.HTTPException):
            raise Abruffehler("netz") from None
        if not stueck and getattr(self.antwort, "length", None):      # weniger als angekündigt: die Verbindung ist abgerissen
            raise Abruffehler("netz")
        return stueck

    def close(self):
        self.antwort.close()


def _erlaubt(url, host) -> bool:
    try:
        u = urlsplit(url)
        return u.scheme == "https" and u.hostname == host and u.port in (None, 443) and u.username is None
    except ValueError:
        return False


def _anfragen(url, host, oeffner, aufloesen, kopf, ende):
    """(Antwort, None) oder bei einer Weiterleitung (None, ihr Ziel). ende: Frist der ganzen Anfrage (time.monotonic)."""
    try:
        adressen = {a[4][0].split("%")[0] for a in aufloesen(host, 443, 0, socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise Abruffehler("netz") from None
    if not adressen or any(_nicht_oeffentlich(ipaddress.ip_address(a)) for a in adressen):
        raise Abruffehler("ziel")
    rest = ende - time.monotonic()
    if rest <= 0:
        raise Abruffehler("netz")
    anfrage = urllib.request.Request(url, headers=kopf)
    anfrage.ende = ende
    try:                                            # verbunden wird notfalls mit jeder Adresse nacheinander
        return oeffner.open(anfrage, timeout=min(WARTEN_S, rest / len(adressen))), None
    except urllib.error.HTTPError as e:
        code, wohin = e.code, e.headers.get("Location") if e.headers else None
        e.close()
        if 300 <= code < 400:
            return None, wohin or ""
        raise Abruffehler("429" if code == 429 else "netz" if code >= 500 else "http") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise Abruffehler("netz") from None


def oeffnen(url, *, oeffner=_oeffner, aufloesen=socket.getaddrinfo):
    """Standard-Netz: eine Anfrage an die Börse, bei einem Download dazu der eine Sprung zum Speicher. Gibt etwas mit read(n) und close()."""
    if not _erlaubt(url, HOSTS[0]):
        raise Abruffehler("ziel")
    laden = url.startswith(API + "download/")
    ende = time.monotonic() + GESAMT_S
    kopf = {**KOPF, "Accept-Encoding": "gzip"} if laden else KOPF      # sonst packte der Speicher die Datei womöglich vorher aus
    antwort, wohin = _anfragen(url, HOSTS[0], oeffner, aufloesen, kopf, ende)
    if antwort is None and laden and _erlaubt(wohin, SPEICHER):
        antwort, _ = _anfragen(wohin, SPEICHER, oeffner, aufloesen, kopf, ende)
    if antwort is None:
        raise Abruffehler("umleitung")
    return _Strom(antwort)


# --- Lesen ---
def _minuten(kennung, netz) -> dict:
    """{Minute 'JJJJ-MM-TTTHH_MM': Dateiname} aus der Dateiliste; die Sammeldateien ganzer Tage gehören nicht dazu."""
    with contextlib.closing(netz(API + kennung)) as strom:
        teile, n = [], 0
        while stueck := strom.read(STUECK):
            n += len(stueck)
            if n > MAX_LISTE:
                raise Abruffehler("zu_gross")
            teile.append(stueck)
    try:
        namen = json.loads(b"".join(teile))["CurrentFiles"]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise Abruffehler("format") from None
    muster = re.compile(re.escape(kennung) + r"-(\d{4}-\d\d-\d\dT\d\d_\d\d)\.json\.gz")
    aus = {m[1]: x for x in namen if isinstance(x, str) and (m := muster.fullmatch(x))} if isinstance(namen, list) else {}
    if not aus:                                     # sonst stehen dort immer Hunderte
        raise Abruffehler("format")
    return aus


def _zeilen(strom):
    """Zeilen einer gzip-Datei, nie mehr als ein Stück und eine Zeile im Speicher. Abgeschnitten oder zu groß: Abruffehler."""
    packer, rest, gepackt, entpackt = zlib.decompressobj(zlib.MAX_WBITS | 16), b"", 0, 0
    while stueck := strom.read(STUECK):
        gepackt += len(stueck)
        if gepackt > MAX_GEPACKT:
            raise Abruffehler("zu_gross")
        while stueck:
            if packer.eof:                          # noch ein gzip-Teil dahinter
                packer = zlib.decompressobj(zlib.MAX_WBITS | 16)
            try:
                text = packer.decompress(stueck, STUECK)
            except zlib.error:
                raise Abruffehler("format") from None
            stueck = packer.unconsumed_tail or packer.unused_data
            entpackt += len(text)
            if entpackt > MAX_ENTPACKT:
                raise Abruffehler("zu_gross")
            *ganze, rest = (rest + text).split(b"\n")
            if max(map(len, ganze), default=0) > MAX_ZEILE or len(rest) > MAX_ZEILE:
                raise Abruffehler("zu_gross")
            yield from ganze
    if not packer.eof:
        raise Abruffehler("format")
    yield rest


def _positiv(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0 < x < 1e12


def _geschaeft(z, bis):
    """(Sortierschlüssel der Handelszeit, Handelszeit) einer Zeile, die als Kurs zählt, sonst None."""
    if z.get("priceNotation") != "MONE" or not _positiv(z.get("price")) or not _positiv(z.get("quantity")) or "CANC" in str(z.get("flags") or ""):
        return None
    if z.get("priceCurrency") != WAEHRUNG or not (m := _ZEIT.fullmatch(str(z.get("tradingDateAndTime")))):
        return None
    try:
        zeit = dt.datetime.fromisoformat(m[1]).replace(tzinfo=dt.UTC)
    except ValueError:
        return None
    nano = (m[2] or "").ljust(9, "0")
    return ((m[1], nano), zeit.replace(microsecond=int(nano[:6]))) if zeit < bis else None


def _lesen(strom, isins, bis):
    """({ISIN: (Schlüssel, Zeit, Zeile)}, ob irgendein Papier gehandelt wurde). Jede Zeile muss ein Objekt sein."""
    beste, handel = {}, False
    for roh in _zeilen(strom):
        if not roh.strip():
            continue
        try:
            z = json.loads(roh)
        except (ValueError, RecursionError):
            raise Abruffehler("format") from None
        if not isinstance(z, dict):
            raise Abruffehler("format")
        isin = z.get("instrumentIdentificationCode")
        if handel and not (isinstance(isin, str) and isin in isins):
            continue
        g = _geschaeft(z, bis)
        if g is None:
            continue
        handel = True
        if isinstance(isin, str) and isin in isins and (isin not in beste or g[0] >= beste[isin][0]):
            beste[isin] = *g, z
    return beste, handel


def abrufen(platz, isins, geladen, von, netz) -> Abruf:
    """Letzter Kurs der ISIN an diesem Platz aus den Minutendateien ab `von`, die noch nicht geladen sind. Bei einem Fehler endet der
    Abruf; was vorher gelesen war, gilt. Eine Datei, die sich nicht lesen lässt, ist erledigt und wird nie wieder geladen."""
    erg, beste, minute = Abruf(), {}, None
    try:
        namen = _minuten(KENNUNGEN[platz], netz)
        offen = sorted((m for m in namen if m not in geladen and _zeitpunkt(m) >= von), reverse=True)
        for minute in offen:
            beginn = _zeitpunkt(minute)
            if all(i in beste and beste[i][1] >= beginn + dt.timedelta(minutes=1) for i in isins):
                erg.geladen.update(offen)           # ältere Dateien können nichts Jüngeres mehr enthalten
                break
            with contextlib.closing(netz(f"{API}download/{namen[minute]}")) as strom:
                neu, handel = _lesen(strom, isins, beginn + dt.timedelta(minutes=2))
            erg.geladen.add(minute)
            erg.bis = erg.bis or beginn             # die erste ist die neueste
            erg.handel |= handel
            beste.update({i: x for i, x in neu.items() if i not in beste or x[0] > beste[i][0]})
    except Abruffehler as e:
        erg.fehler = e.klasse
        if minute and e.klasse in ("format", "zu_gross", "http"):
            erg.geladen.add(minute)
    erg.kurse = {i: Kurs(i, float(z["price"]), z["priceCurrency"], zeit, platz) for i, (_, zeit, z) in beste.items()}
    return erg


def _zeitpunkt(minute) -> dt.datetime:
    try:
        return dt.datetime.strptime(minute, "%Y-%m-%dT%H_%M").replace(tzinfo=dt.UTC)
    except ValueError:
        return dt.datetime.min.replace(tzinfo=dt.UTC)

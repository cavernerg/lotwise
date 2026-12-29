"""Konten, Passwörter, Sitzungen, Bremse und Einrichtung. Eine kleine Datenbank <LOTWISE_PFAD>/konten.sqlite.

- Passwort: scrypt mit Werten im Hash (anheben: SCRYPT_VORGABE ändern, alte Hashes werden beim Anmelden neu gerechnet);
  höchstens GLEICHZEITIG_MAX Rechnungen zugleich (Speicher im Container), weitere warten kurz. Unbekannter Name, gesperrtes
  Konto und falsches Passwort: dieselbe Arbeit und dieselbe Antwort. Passwörter nach NFKC, leicht zu ratende abgelehnt.
- Bremse ohne Aussperren: eng je Name und Adresse zusammen (IPv6 je /64), dazu je Adresse über alle Namen; je Name allein nur
  ein großer Vorrat, der nachwächst (BREMSE_NAME, BREMSE_NAME_JE): eine einzelne Adresse kann ihn nicht aufbrauchen, also den
  Inhaber an einer anderen nicht aussperren. Ein Browser mit früherer erfolgreicher Anmeldung (Gerät) zählt nur für sich. Jeder
  Versuch zählt schon beim Start, Erfolg nimmt ihn zurück. Wartezeit wächst, endet aber immer (BREMSE_MAX) und klingt danach ab.
  Ändern (Passwort, SSO) hat eine eigene Bremse je Konto.
- Geteilte Adresse (Büro, Mobilfunk, Proxy): Ist sie gebremst, hat jeder Name dort noch VORTRITT Versuche am Tag, je Adresse einen
  alle VORTRITT_PAUSE Sekunden (begrenzt die Rechenzeit). Fremde Fehlversuche mit anderen Namen halten so meist nur Sekunden auf. Damit mit
  immer neuen Namen niemand den ganzen Tag weiterrät, ist auch das ein Vorrat je Adresse: nach VORTRITT_ADRESSE Fehlversuchen nur noch
  einer alle VORTRITT_JE Sekunden. Hört das Raten auf, wartet niemand länger, der an dieser Adresse noch nichts falsch gemacht hat;
  rät jemand pausenlos weiter, kann er jeden dieser Versuche zuerst nehmen (Ausweg: bekannter Browser, SSO, andere Adresse).
- Springt die Uhr zurück, gilt ein Zeitpunkt in der Zukunft als jetzt (_uhr_gestellt): nie mehr als die gewöhnliche Wartezeit.
- SSO-Start und Einladung haben keine Bremse: dort gibt es nichts zu raten (256 Bit), und auf dem Server bleibt nichts liegen.
- Neuer oder ersetzter Anmeldeweg (Passwort, SSO-Verknüpfung) nur mit dem bisherigen Passwort, ohne Passwort nur mit frischer
  SSO-Anmeldung (FRISCH); danach enden alle anderen Sitzungen des Kontos.
- Anmeldung und Sitzung entstehen in einer Transaktion gegen denselben Hash: ein Passwortwechsel dazwischen gewinnt.
- Sitzung: 256 Bit Zufall im Cookie, gespeichert nur SHA-256; Ablauf nach Untätigkeit und absolut.
- Ordner nutzer/<id>/ entsteht beim Anlegen des Kontos (0700); eine Nummer, deren Ordner schon da ist, wird übersprungen.
- Log: Ereignisse mit Kontonummer, nie Name, Passwort, Token, Adresse. Einzige Ausnahme: der Einrichtungscode."""
import base64
import getpass
import hashlib
import hmac
import ipaddress
import logging
import math
import os
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from lotwise.db import NeuereDatenbank, umbaukopie
from lotwise.kern.buchen import Fehler, Konflikt, NichtGefunden, Regelverstoss
from lotwise.web.schutz import Nutzer

log = logging.getLogger("lotwise.konten")
SCHEMA = Path(__file__).with_name("konten.sql")
SCHEMA_VERSION = 7      # 6: Bestätigung der Bedingungen (Kurse tagsüber), 7: KI-Zugang
uhr = time.time

SCRYPT_VORGABE = (15, 8, 3)    # log2 N, r, p: OWASP-Minimum mit 32 MiB, in WSL rund 0,5 s; im Hash gespeichert, später anhebbar
SCRYPT = SCRYPT_VORGABE
GLEICHZEITIG_MAX = 2
WARTEN_RECHNUNG = 20           # Sekunden, die eine Anmeldung auf freie Rechnung wartet
_gleichzeitig = threading.BoundedSemaphore(GLEICHZEITIG_MAX)
PW_MIN, PW_MAX, NAME_MAX = 12, 1024, 64

BREMSE_FREI = 5           # Versuche je Name und Adresse, Gerät, Konto (Ändern), Einrichtung ohne Wartezeit
BREMSE_ADRESSE = 20       # je Adresse über alle Namen
BREMSE_NAME = 100         # Vorrat an Versuchen je Name über alle Adressen …
BREMSE_NAME_JE = 120      # … und alle so viele Sekunden einer dazu (30 je Stunde; eine gebremste Adresse schafft höchstens 4)
BREMSE_MAX = 900          # längste Wartezeit in Sekunden
BREMSE_STUFEN = 10        # nach so vielen Verdopplungen ist BREMSE_MAX erreicht; höher steigt die Stufe nicht
BREMSE_ABKLINGEN = 1800   # Sekunden Ruhe nach der Wartezeit, in denen die Stufe um eins sinkt (nie kürzer als BREMSE_MAX)
BREMSE_VERGESSEN = 86400  # Einträge der Bremse, die älter sind, zählen nicht mehr und werden gelöscht …
RAEUMEN = 3600            # … höchstens so oft
VORTRITT = 3              # Versuche je Name an einer gebremsten Adresse, bis einen Tag lang keiner mehr kam
VORTRITT_PAUSE = 10       # Sekunden zwischen solchen Versuchen, je Adresse
VORTRITT_ADRESSE = 300    # Vorrat solcher Versuche je Adresse über alle Namen (knapp eine Stunde lang ohne Pause) …
VORTRITT_JE = 300         # … und alle so viele Sekunden Ruhe einer dazu
FRISCH = 600              # Konto ohne Passwort: Zugang ändern nur mit SSO-Anmeldung, die höchstens so alt ist
TAG = 86400
CODE_ZEICHEN = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
VERLAUF_MAX = 50          # Einträge im Verlauf je Konto und Art
WARTENDE_MAX = 8          # Anmeldungen, die auf eine freie Rechnung warten; mehr bekommen sofort 429
_RECHNER = None
_rechner_sperre = threading.Lock()
_im_rechner = [0]

# Häufige Passwörter: Kerne (nur Buchstaben, klein) aus den verbreiteten Listen; davor oder dahinter nur Ziffern und Zeichen.
HAEUFIG = set("""passwort password passwd kennwort geheim secret qwertz qwerty qwertzuiop qwertyuiop asdfgh asdfghjkl yxcvbnm
zxcvbnm hallo hello letmein welcome willkommen admin administrator root login master iloveyou ichliebedich schatz
schatzi liebe love sommer winter fruehling herbst summer fussball football soccer baseball dragon monkey sunshine princess
starwars superman batman pokemon shadow michael jennifer thomas andreas stefan computer internet google abc abcdef
abcdefgh test testtest guest gast lotwise depot aktien boerse geld trustno charlie freedom whatever killer hunter
""".split())


class Abgewiesen(Fehler):
    code, status = "anmeldung", 401


class Gebremst(Fehler):
    code, status = "bremse", 429


class Verboten(Fehler):
    code, status = "verboten", 403


def _abgewiesen():
    return Abgewiesen("Name oder Passwort falsch.")


async def im_rechner(fn, *args, **kw):
    """Alles mit scrypt läuft in einem eigenen Ausführer mit GLEICHZEITIG_MAX Threads; der gemeinsame Thread-Pool (andere
    Anfragen, /healthz) bleibt frei. Höchstens WARTENDE_MAX warten, weitere bekommen sofort 429."""
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    global _RECHNER
    with _rechner_sperre:
        if _im_rechner[0] >= GLEICHZEITIG_MAX + WARTENDE_MAX:
            raise Gebremst("Gerade melden sich viele an. Bitte versuch es gleich noch einmal.", warten=2)
        _im_rechner[0] += 1
        if _RECHNER is None:
            _RECHNER = ThreadPoolExecutor(GLEICHZEITIG_MAX, thread_name_prefix="scrypt")
    try:
        return await asyncio.wrap_future(_RECHNER.submit(fn, *args, **kw))
    finally:
        with _rechner_sperre:
            _im_rechner[0] -= 1


# --- Passwort ---

def _scrypt(passwort, salz, n, r, p):
    if not _gleichzeitig.acquire(timeout=WARTEN_RECHNUNG):
        raise Gebremst("Gerade melden sich viele an. Bitte versuch es gleich noch einmal.", warten=5)
    try:
        return hashlib.scrypt(passwort.encode(), salt=salz, n=2 ** n, r=r, p=p, maxmem=128 * r * (2 ** n + p + 2) + 2 ** 16,
                              dklen=32)
    finally:
        _gleichzeitig.release()


def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _norm(passwort):
    """NFKC (gleiche Eingabe von verschiedenen Tastaturen); None, wenn kein gültiger Text (z. B. einzelne Surrogate)."""
    if not isinstance(passwort, str) or len(passwort) > PW_MAX:
        return None
    try:
        passwort.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return unicodedata.normalize("NFKC", passwort)


def hash_passwort(passwort, stufe=None):
    n, r, p = stufe or SCRYPT
    salz = secrets.token_bytes(16)
    return f"scrypt${n}${r}${p}${_b64(salz)}${_b64(_scrypt(_norm(passwort) or '', salz, n, r, p))}"


def _teile(gespeichert):
    art, n, r, p, salz, wert = gespeichert.split("$")
    if art != "scrypt" or not (1 <= int(n) <= 20 and 1 <= int(r) <= 32 and 1 <= int(p) <= 16):
        raise ValueError
    return int(n), int(r), int(p), _unb64(salz), _unb64(wert)


def pruefe_passwort(passwort, gespeichert):
    """Immer eine volle Rechnung, auch bei ungültiger Eingabe (gleiche Laufzeit)."""
    n, r, p, salz, wert = _teile(gespeichert)
    gut = _norm(passwort)
    ergebnis = _scrypt(gut if gut is not None else "\0ungueltig", salz, n, r, p)
    return hmac.compare_digest(ergebnis, wert) and gut is not None


def veraltet(gespeichert):
    return _teile(gespeichert)[:3] != tuple(SCRYPT)


_attrappen = {}


def _attrappe():
    """Hash zu einem Zufallspasswort mit den aktuellen Werten: gleiche Arbeit, wenn es kein Passwort zu prüfen gibt."""
    if SCRYPT not in _attrappen:
        _attrappen[SCRYPT] = hash_passwort(secrets.token_urlsafe(16))
    return _attrappen[SCRYPT]


def _leicht(pw):
    if len(set(pw)) <= 3:
        return True
    for laenge in range(1, len(pw) // 2 + 1):                     # Wiederholung: abcabc…, passwortpasswort
        if len(pw) % laenge == 0 and pw[:laenge] * (len(pw) // laenge) == pw:
            return True
    kern = re.sub(r"[^a-zäöüß]", "", pw.casefold()).replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    if not kern or kern in HAEUFIG or any(kern == h * (len(kern) // len(h)) for h in HAEUFIG if len(kern) % len(h) == 0):
        return True
    ziffern = re.sub(r"\D", "", pw)
    return len(ziffern) == len(pw.strip()) or ziffern in "01234567890123456789" and len(ziffern) >= len(pw) - 2


def _pw_fehler(passwort):
    gut = _norm(passwort) if isinstance(passwort, str) and len(passwort) <= PW_MAX else None
    if isinstance(passwort, str) and len(passwort) > PW_MAX:
        return f"höchstens {PW_MAX} Zeichen"
    if gut is None or len(gut) < PW_MIN:
        return f"mindestens {PW_MIN} Zeichen"
    if _leicht(gut):
        return "zu leicht zu erraten (häufiges Passwort oder Wiederholung)"
    return None


def _name_fehler(name):
    if not isinstance(name, str) or not name.strip():
        return "Pflichtfeld"
    if len(name.strip()) > NAME_MAX:
        return f"höchstens {NAME_MAX} Zeichen"
    if any(unicodedata.category(z).startswith("C") for z in name):
        return "keine Steuerzeichen"
    return None


def _schluessel(name):
    if not isinstance(name, str):
        return ""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return ""
    return unicodedata.normalize("NFKC", name.strip()).casefold()


def _h(token):
    return hashlib.sha256(token.encode()).digest()


def _token_ok(token):
    return isinstance(token, str) and 20 <= len(token) <= 100 and token.isascii()


# --- Adresse hinter einem Proxy ---

def netze(text, name="LOTWISE_PROXY"):
    """LOTWISE_PROXY: Adressen oder Netze, mit Komma getrennt. Falsches bricht den Start ab (Meldung nur mit Namen)."""
    try:
        return tuple(_ipv4(ipaddress.ip_network(t.strip(), strict=False)) for t in (text or "").split(",") if t.strip())
    except ValueError:
        raise ValueError(name) from None


_ALS_IPV6 = ipaddress.ip_network("::ffff:0:0/96")


def _ipv4(netz):
    """Ein Netz in der Schreibweise ::ffff:a.b.c.d ist das IPv4-Netz (wie _ip)."""
    if netz.version == 6 and netz.subnet_of(_ALS_IPV6):
        return ipaddress.ip_network((int(netz.network_address) & 0xFFFFFFFF, netz.prefixlen - 96))
    return netz


_MIT_PORT = re.compile(r"\[([^\[\]]+)\](?::[0-9]{1,5})?|([0-9.]+):[0-9]{1,5}")


def _ip(text):
    """Adresse ohne Port (a.b.c.d:port, [v6]:port); ::ffff:a.b.c.d ist die IPv4-Adresse. None: unlesbar."""
    try:
        text = text.strip()
        if m := _MIT_PORT.fullmatch(text):
            text = m[1] or m[2]
        ip = ipaddress.ip_address(text)
        return ip.version == 6 and ip.ipv4_mapped or ip
    except (ValueError, AttributeError):
        return None


def _bremsadresse(ip):
    return str(ipaddress.ip_network(f"{ip}/64", strict=False)) if ip.version == 6 else str(ip)


def adresse(client, xff, proxy):
    """Adresse des Browsers für die Bremse (IPv6 je /64). X-Forwarded-For zählt nur, wenn der Absender ein genannter Proxy
    ist; dann der letzte Eintrag, der kein genannter Proxy ist. Jeder Eintrag von LOTWISE_PROXY gilt für einen Sprung: Wer aus
    demselben Netz kommt wie der Proxy davor, ist selbst der Aufrufer.
    Unklares ergibt None (dann bremst nur der Name); weiter links wird nie gesucht."""
    ip = _ip(client) if client else None
    if ip is None:
        return None
    eintraege = ",".join(xff or ()).split(",")              # mehrere Kopfzeilen wie eine zusammengesetzte
    while ip is not None:
        offen = [n for n in proxy if ip not in n]
        if len(offen) == len(proxy):
            return _bremsadresse(ip)
        ip, proxy = _ip(eintraege.pop()) if eintraege else None, offen
    return None


# --- Einstellungen ---

@dataclass(frozen=True)
class Einstellungen:
    untaetig: float = 7 * TAG
    absolut: float = 30 * TAG
    proxy: tuple = ()
    https: bool = False

    @classmethod
    def aus_umgebung(cls, env, basis_url):
        def tage(name, vorgabe):
            try:
                wert = float(env.get(name, vorgabe))
            except ValueError:
                raise ValueError(name) from None
            if not 0 < wert <= 366:
                raise ValueError(name)
            return wert * TAG
        e = cls(untaetig=tage("LOTWISE_SITZUNG_UNTAETIG_TAGE", 7), absolut=tage("LOTWISE_SITZUNG_MAX_TAGE", 30),
                proxy=netze(env.get("LOTWISE_PROXY", "")), https=basis_url.startswith("https://"))
        if e.untaetig > e.absolut:
            raise ValueError("LOTWISE_SITZUNG_UNTAETIG_TAGE")
        return e

    @property
    def cookie(self):
        return "__Host-lotwise" if self.https else "lotwise"


# --- Datenbank ---

class Konten:
    def __init__(self, wurzel, einst):
        self.wurzel, self.einst = Path(wurzel), einst
        self.datei = self.wurzel / "konten.sqlite"
        self.code = None
        self._geraeumt = 0.0          # wann zuletzt alte Einträge der Bremse gelöscht wurden
        self.sso_aktiv = True         # einrichten(app) setzt False, wenn kein Anbieter eingestellt ist
        self.sso_issuer = None        # eingestellter Anbieter; Verknüpfungen mit anderem Issuer zählen nicht als Zugang

    @contextmanager
    def _con(self):
        """Eigene Verbindung je Aufruf; legt Datei und Tabellen an, aber nie den Datenpfad selbst."""
        if not self.wurzel.is_dir():
            raise FileNotFoundError("Datenpfad fehlt")
        neu = not self.datei.exists()
        con = sqlite3.connect(self.datei, isolation_level=None, timeout=5, check_same_thread=False)
        try:
            if neu:
                os.chmod(self.datei, 0o600)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys=ON")
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise NeuereDatenbank(version, SCHEMA_VERSION)
            if version < SCHEMA_VERSION:
                if con.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                    umbaukopie(con, SCHEMA_VERSION, "konten-")      # nach <LOTWISE_PFAD>/sicherung
                con.execute("PRAGMA journal_mode=WAL")
                con.executescript("BEGIN IMMEDIATE;" + SCHEMA.read_text(encoding="utf-8") + ";COMMIT;")
            yield con
        finally:
            con.close()

    @contextmanager
    def _tx(self):
        with self._con() as con:
            con.execute("BEGIN IMMEDIATE")
            try:
                yield con
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise

    def starten(self):
        """Beim Start der App: Tabellen anlegen, Abgelaufenes löschen, ohne Konten einen neuen Einrichtungscode loggen."""
        if not self.wurzel.is_dir():
            log.error("konten datenpfad fehlt")
            return None
        jetzt = uhr()
        with self._tx() as con:
            if not con.execute("SELECT 1 FROM pragma_table_info('ki_zugang') WHERE name = 'ohne_rueckweg'").fetchone():
                # Datenbanken derselben Stufe, deren Tabelle die Spalte noch fehlt (Regel wie in konten.sql)
                con.execute("""ALTER TABLE ki_zugang ADD COLUMN ohne_rueckweg INTEGER NOT NULL DEFAULT 0
                               CHECK (ohne_rueckweg = 0 OR ohne_rueckweg = 1 AND recht = 'schreiben')""")
            con.execute("DELETE FROM sitzung WHERE angelegt < ? OR zuletzt < ?", (jetzt - self.einst.absolut, jetzt - self.einst.untaetig))
            con.execute("DELETE FROM bremse WHERE zuletzt < ?", (jetzt - BREMSE_VERGESSEN,))
            con.execute("DELETE FROM einladung WHERE bis < ?", (jetzt,))
            leer = not con.execute("SELECT count(*) FROM konto").fetchone()[0]
        if not leer:
            return None
        roh = "".join(secrets.choice(CODE_ZEICHEN) for _ in range(16))
        self.code = "-".join(roh[i:i + 4] for i in range(0, 16, 4))
        log.warning("einrichtung code=%s gilt bis zum naechsten Start, im Browser /anmeldung/ oeffnen", self.code)
        return self.code

    # --- Bremse ---

    @staticmethod
    def _zeile(con, s):
        return con.execute("SELECT fehler, zuletzt FROM bremse WHERE schluessel = ?", (s,)).fetchone()

    def _stufe(self, con, s, jetzt):
        """(Stufe, Wartezeit). Die Wartezeit verdoppelt sich je Fehlversuch bis BREMSE_MAX. Ist sie um, sinkt die Stufe je
        BREMSE_ABKLINGEN Sekunden ohne Versuch um eins: Pausen bringen so nie mehr Versuche als sofort weiterzumachen."""
        r = self._zeile(con, s)
        if not r:
            return 0, 0
        frei = BREMSE_ADRESSE if s.startswith(("a:", "k:")) else BREMSE_FREI
        stufe = min(r["fehler"], frei + BREMSE_STUFEN)
        ruhe = jetzt - r["zuletzt"] - (min(2 ** (stufe - frei), BREMSE_MAX) if stufe >= frei else 0)
        return (stufe, math.ceil(-ruhe)) if ruhe < 0 else (max(0, stufe - int(ruhe // BREMSE_ABKLINGEN)), 0)

    def _vortritt(self, con, na, a, jetzt):
        """Wartezeit an einer gebremsten Adresse für einen Namen, der dort in letzter Zeit höchstens VORTRITT Versuche brauchte;
        None: kein Vortritt mehr. Zählt für jeden Namen gleich, ob es das Konto gibt oder nicht."""
        r = self._zeile(con, "v:" + na[3:])
        if r and r["fehler"] >= VORTRITT and r["zuletzt"] >= jetzt - BREMSE_VERGESSEN:
            return None
        vt = self._zeile(con, "vt:" + a[2:])
        zuletzt = max(z["zuletzt"] for z in (self._zeile(con, a), vt) if z)
        frei = vt["zuletzt"] + VORTRITT_JE - jetzt if self._vorrat(vt, jetzt) >= VORTRITT_ADRESSE else 0
        return max(0, math.ceil(zuletzt + VORTRITT_PAUSE - jetzt), math.ceil(frei))

    @staticmethod
    def _vorrat(vt, jetzt):
        """Wie viele Versuche mit Vortritt diese Adresse verbraucht hat; je VORTRITT_JE Sekunden Ruhe einer weniger."""
        return max(0, vt["fehler"] - int((jetzt - vt["zuletzt"]) // VORTRITT_JE)) if vt else 0

    @staticmethod
    def _uhr_gestellt(con, schluessel, jetzt):
        """Die Uhr ging vor und ist gestellt: Einträge aus der Zukunft auf jetzt setzen (den Vorrat je Name, der nie
        weiter voraus liegen kann, auf voll). Gespeichert, sonst begänne die Wartezeit bei jedem Versuch neu."""
        alle = [*schluessel, *("v:" + s[3:] for s in schluessel if s.startswith("na:")), *("vt:" + s[2:] for s in schluessel if s.startswith("a:"))]
        for s in alle:
            spaetestens = jetzt + BREMSE_NAME * BREMSE_NAME_JE if s.startswith("n:") else jetzt
            con.execute("UPDATE bremse SET zuletzt = ? WHERE schluessel = ? AND zuletzt > ?", (jetzt, s, spaetestens))

    def _pruefen(self, con, schluessel, jetzt):
        """(Wartezeit, Schlüssel, die dieser Versuch zählt)"""
        zaehlen = []
        for s in schluessel:
            if s.startswith("n:"):               # zuletzt: Zeitpunkt, zu dem der Vorrat wieder voll ist
                r = self._zeile(con, s)
                warten, dazu = r["zuletzt"] - jetzt - (BREMSE_NAME - 1) * BREMSE_NAME_JE if r else 0, [s]
            else:
                warten, dazu = self._stufe(con, s, jetzt)[1], [s]
                if warten and s.startswith("a:") and (kurz := self._vortritt(con, schluessel[0], s, jetzt)) is not None:
                    warten, dazu = min(warten, kurz), ["v:" + schluessel[0][3:], "vt:" + s[2:]]
            if warten > 0:
                return math.ceil(warten), []
            zaehlen += dazu
        return 0, zaehlen

    @staticmethod
    def _bremse(schluessel, adresse):
        """Schlüssel der Bremse für einen unbekannten Browser; ohne Adresse zählen alle solchen zusammen."""
        name = hashlib.sha256(schluessel.encode()).hexdigest()
        return [f"na:{name}:{adresse or '-'}", "n:" + name] + (["a:" + adresse] if adresse else [])

    def _versuch(self, schluessel, konto_id=None):
        """Prüft die Bremse und zählt den Versuch sofort (eine Transaktion): parallele Versuche umgehen sie nicht. Gibt für
        _erfolg {Schlüssel: (Stand davor oder None, Stand danach)}."""
        gezaehlt = {}
        with self._tx() as con:
            jetzt = uhr()                        # erst mit der Sperre: sonst läge ein gleichzeitiger Versuch, der vorher schreibt, in der Zukunft
            self._uhr_gestellt(con, schluessel, jetzt)
            if not 0 <= jetzt - self._geraeumt < RAEUMEN:
                con.execute("DELETE FROM bremse WHERE zuletzt < ?", (jetzt - BREMSE_VERGESSEN,))
                self._geraeumt = jetzt
            warten, zaehlen = self._pruefen(con, schluessel, jetzt)
            for s in zaehlen:
                r = self._zeile(con, s)
                if s.startswith("n:"):
                    neu = 1, max(r["zuletzt"] if r else jetzt, jetzt) + BREMSE_NAME_JE
                elif s.startswith("v:"):         # klingt nicht ab: VORTRITT Versuche, bis einen Tag lang keiner mehr kam
                    neu = r["fehler"] + 1 if r and r["zuletzt"] >= jetzt - BREMSE_VERGESSEN else 1, jetzt
                elif s.startswith("vt:"):
                    neu = self._vorrat(r, jetzt) + 1, jetzt
                else:
                    neu = self._stufe(con, s, jetzt)[0] + 1, jetzt
                con.execute("INSERT OR REPLACE INTO bremse VALUES (?, ?, ?)", (s, *neu))
                gezaehlt[s] = tuple(r) if r else None, neu
        if warten:
            log.warning("bremse konto=%s warten=%d", konto_id or "-", warten)
            raise Gebremst("Zu viele Fehlversuche. Bitte warte kurz.", warten=warten)
        return gezaehlt

    def _erfolg(self, con, gezaehlt):
        """Erfolg: Name, Gerät, Konto zurücksetzen. Was für die ganze Adresse zählt, steht danach wie vor diesem Versuch, auch der
        Beginn der Wartezeit; kam inzwischen ein anderer Versuch dazu, geht nur dieser eine ab."""
        for s in gezaehlt:
            if not s.startswith(("a:", "v:", "vt:")):
                con.execute("DELETE FROM bremse WHERE schluessel = ?", (s,))
                continue
            davor, danach = gezaehlt[s]
            r = self._zeile(con, s)
            if r and tuple(r) != danach:
                con.execute("UPDATE bremse SET fehler = max(fehler - 1, 0) WHERE schluessel = ?", (s,))
            elif davor:
                con.execute("UPDATE bremse SET fehler = ?, zuletzt = ? WHERE schluessel = ?", (*davor, s))
            else:
                con.execute("DELETE FROM bremse WHERE schluessel = ?", (s,))

    # --- Konten ---

    def nutzer_ordner(self, konto_id):
        return self.wurzel / "nutzer" / str(int(konto_id))

    def _pruefe_neu(self, name, passwort):
        felder = {}
        if f := _name_fehler(name):
            felder["name"] = f
        if passwort is not None and (f := _pw_fehler(passwort)):
            felder["passwort"] = f
        if felder:
            raise Regelverstoss("Angaben unvollständig oder falsch.", felder)

    def _naechste_nummer(self, con):
        """Nie eine Nummer, deren Ordner schon existiert (auch unter geloescht/): konten.sqlite kann neu sein, Daten nicht."""
        vorhanden = [int(m.group(1)) for o in ("nutzer", "geloescht") if (self.wurzel / o).is_dir()
                     for p in (self.wurzel / o).iterdir() if (m := re.match(r"(\d+)(?:-|$)", p.name))]
        seq = con.execute("SELECT seq FROM sqlite_sequence WHERE name = 'konto'").fetchone()
        return max([0, seq[0] if seq else 0, *vorhanden]) + 1

    def _einfuegen(self, con, name, h, verwalter):
        if con.execute("SELECT 1 FROM konto WHERE schluessel = ?", (_schluessel(name),)).fetchone():
            raise Konflikt("Diesen Namen gibt es schon.", grund="name_vergeben")
        i = self._naechste_nummer(con)
        con.execute("INSERT INTO konto (id, name, schluessel, hash, verwalter, angelegt) VALUES (?, ?, ?, ?, ?, ?)",
                    (i, unicodedata.normalize("NFKC", name.strip()), _schluessel(name), h, int(verwalter), uhr()))
        ordner = self.nutzer_ordner(i)
        ordner.parent.mkdir(mode=0o700, exist_ok=True)
        ordner.mkdir(mode=0o700)             # schlägt fehl, wenn es ihn gibt: dann bleibt die Transaktion ungeschrieben
        os.chmod(ordner, 0o700)
        return i

    def anlegen(self, name, passwort=None, verwalter=False, durch="verwalter"):
        self._pruefe_neu(name, passwort)
        h = hash_passwort(passwort) if passwort is not None else None
        with self._tx() as con:
            i = self._einfuegen(con, name, h, verwalter)
            if h:
                self._verlauf(con, i, "passwort_gesetzt", durch)
        log.info("konto angelegt konto=%d verwalter=%d", i, int(verwalter))
        return i

    def _verlauf(self, con, konto_id, art, durch):
        con.execute("INSERT INTO verlauf (konto_id, art, durch, zeit) VALUES (?, ?, ?, ?)", (konto_id, art, durch, uhr()))
        # Grenze je Art: Sperren und Entsperren verdrängen keine Zugangsänderungen, nichts verdrängt Einträge des Verwalters
        con.execute("""DELETE FROM verlauf WHERE konto_id = ? AND art = ? AND id NOT IN
                       (SELECT id FROM verlauf WHERE konto_id = ? AND art = ? ORDER BY id DESC LIMIT ?)""",
                    (konto_id, art, konto_id, art, VERLAUF_MAX))

    def verlauf(self, konto_id):
        """Zugangsänderungen, neueste zuerst; keine Route löscht sie (Spur, auch wenn ein Hinweis bestätigt ist)."""
        with self._con() as con:
            return [{"art": r["art"], "durch": r["durch"], "zeit": _zeit(r["zeit"])}
                    for r in con.execute("SELECT * FROM verlauf WHERE konto_id = ? ORDER BY id DESC", (konto_id,))]

    def pw_kennung(self, konto_id):
        """HMAC über den gespeicherten Hash mit dem Serverschlüssel: ändert sich mit jedem Passwort, offline nicht prüfbar."""
        with self._con() as con:
            h = self._konto(con, konto_id)["hash"]
        return hmac.new(self.geheimnis(), (h or "").encode(), hashlib.sha256).hexdigest() if h else None

    def _konto(self, con, konto_id):
        r = con.execute("SELECT * FROM konto WHERE id = ?", (konto_id,)).fetchone()
        if r is None:
            raise NichtGefunden("Konto nicht gefunden.")
        return r

    def _hash(self, konto_id):
        with self._con() as con:
            return self._konto(con, konto_id)["hash"]

    def ist_verwalter(self, konto_id):
        with self._con() as con:
            return bool(self._konto(con, konto_id)["verwalter"])

    def anzahl(self):
        try:
            with self._con() as con:
                return con.execute("SELECT count(*) FROM konto").fetchone()[0]
        except FileNotFoundError:
            return 0

    def konto(self, konto_id):
        with self._con() as con:
            r = self._konto(con, konto_id)
            return self._als_json(con, r)

    def _als_json(self, con, r):
        return {"id": r["id"], "name": r["name"], "verwalter": bool(r["verwalter"]), "gesperrt": bool(r["gesperrt"]),
                "lokal": r["hash"] is not None, "sso": bool(con.execute("SELECT 1 FROM sso WHERE konto_id = ?", (r["id"],)).fetchone()),
                "einladung_offen": bool(con.execute("SELECT 1 FROM einladung WHERE konto_id = ? AND bis > ?", (r["id"], uhr())).fetchone()),
                "angelegt": _zeit(r["angelegt"]), "zuletzt": _zeit(r["zuletzt"])}

    def liste(self):
        with self._con() as con:
            return [self._als_json(con, r) for r in con.execute("SELECT * FROM konto ORDER BY id")]

    def aktive_verwalter(self, ausser=None, mit_sso=False, con=None):
        sql = "SELECT count(*) FROM konto k WHERE verwalter = 1 AND gesperrt = 0 AND id != ?"
        werte = [ausser or 0]
        if mit_sso:
            sql += " AND EXISTS (SELECT 1 FROM sso s WHERE s.konto_id = k.id AND (? IS NULL OR rtrim(s.iss, '/') = ?))"
            iss = self.sso_issuer.rstrip("/") if self.sso_issuer else None
            werte += [iss, iss]
        if con is not None:
            return con.execute(sql, werte).fetchone()[0]
        with self._con() as c:
            return c.execute(sql, werte).fetchone()[0]

    def setzen(self, konto_id, verwalter=None, gesperrt=None, durch="verwalter"):
        """Rolle und Sperre; der letzte entsperrte Verwalter bleibt (geprüft in derselben Transaktion)."""
        with self._tx() as con:
            r = self._konto(con, konto_id)
            if verwalter is not None:
                con.execute("UPDATE konto SET verwalter = ? WHERE id = ?", (int(verwalter), konto_id))
            if gesperrt is not None:
                con.execute("UPDATE konto SET gesperrt = ? WHERE id = ?", (int(gesperrt), konto_id))
                if gesperrt:
                    con.execute("DELETE FROM sitzung WHERE konto_id = ?", (konto_id,))
                    self._ki_widerrufen(con, konto_id, durch)
                if bool(gesperrt) != bool(r["gesperrt"]):        # nur echte Änderungen in den Verlauf
                    self._verlauf(con, konto_id, "gesperrt" if gesperrt else "entsperrt", durch)
            if r["verwalter"] and not r["gesperrt"] and not self.aktive_verwalter(con=con):
                raise Konflikt("Es muss ein entsperrter Verwalter bleiben.", grund="letzter_verwalter")
        if gesperrt is not None:
            log.info("konto %s konto=%d", "gesperrt" if gesperrt else "entsperrt", konto_id)
        if verwalter is not None:
            log.info("konto verwalter=%d konto=%d", int(verwalter), konto_id)

    def sperren(self, konto_id, gesperrt=True, durch="verwalter"):
        self.setzen(konto_id, gesperrt=gesperrt, durch=durch)

    def loeschen(self, konto_id):
        """Sperrt, beendet Sitzungen, verschiebt den Ordner nach geloescht/ (nichts wird vernichtet), dann ist das Konto weg.
        Seine SSO-Identitäten werden gemerkt: automatisches Anlegen legt sie nie wieder an."""
        self.setzen(konto_id, gesperrt=True)
        quelle, ziel = self.nutzer_ordner(konto_id), None
        if quelle.exists():
            ziel = self.wurzel / "geloescht" / f"{int(konto_id)}-{datetime.now(timezone.utc):%Y%m%d%H%M%S}"
            ziel.parent.mkdir(mode=0o700, exist_ok=True)
            try:
                shutil.move(quelle, ziel)
            except OSError:
                log.error("konto loeschen ordner belegt konto=%d", konto_id)
                raise Konflikt("Der Ordner des Kontos ist gerade belegt. Bitte später noch einmal.", grund="belegt") from None
        with self._tx() as con:
            con.execute("INSERT OR IGNORE INTO sso_geloescht SELECT iss, sub FROM sso WHERE konto_id = ?", (konto_id,))
            con.execute("DELETE FROM konto WHERE id = ?", (konto_id,))
        log.info("konto geloescht konto=%d", konto_id)
        return ziel

    # --- Anmeldung mit Passwort ---

    def lokal_aktiv(self):
        """Lokale Anmeldung ist nur aus, wenn eingestellt, SSO eingestellt ist UND ein entsperrter Verwalter SSO hat."""
        with self._con() as con:
            aus = con.execute("SELECT wert FROM einstellung WHERE name = 'lokal_aus'").fetchone()
        return not (aus and aus[0] == "1" and self.sso_aktiv and self.aktive_verwalter(mit_sso=True))

    def lokal_eingestellt_aus(self):
        with self._con() as con:
            aus = con.execute("SELECT wert FROM einstellung WHERE name = 'lokal_aus'").fetchone()
        return bool(aus and aus[0] == "1")

    def lokal_setzen(self, an):
        if not an and not (self.sso_aktiv and self.aktive_verwalter(mit_sso=True)):
            raise Konflikt("Zuerst muss ein Verwalter mit SSO verknüpft sein.", grund="kein_sso_verwalter")
        with self._tx() as con:
            con.execute("INSERT INTO einstellung VALUES ('lokal_aus', ?) ON CONFLICT(name) DO UPDATE SET wert = excluded.wert",
                        ("0" if an else "1",))
        log.info("lokale anmeldung an=%d", int(an))

    def anmelden(self, name, passwort, adresse=None, geraet=None, sitzung=None):
        """Gibt die Kontonummer; mit sitzung={"geraet": ua, "alt": token} (konto_id, neue Kennung) aus derselben
        Transaktion, die prüft, dass der Hash noch der geprüfte ist und das Konto nicht gesperrt."""
        if not self.lokal_aktiv():
            raise Konflikt("Die Anmeldung mit Passwort ist abgeschaltet.", grund="lokal_aus")
        s = _schluessel(name)
        with self._con() as con:
            r = con.execute("SELECT id, hash, gesperrt FROM konto WHERE schluessel = ?", (s,)).fetchone() if s else None
            vertraut = bool(r and _token_ok(geraet) and con.execute(
                "SELECT 1 FROM geraet WHERE hash = ? AND konto_id = ?", (_h(geraet), r["id"])).fetchone())
        konto_id = r["id"] if r else None
        bremse = ["g:" + _h(geraet).hex()] if vertraut else self._bremse(s, adresse)
        gezaehlt = self._versuch(bremse, konto_id)
        gespeichert = r["hash"] if r and r["hash"] else None
        ok = pruefe_passwort(passwort, gespeichert or _attrappe())
        token = None
        if ok and gespeichert and not r["gesperrt"]:
            neu = hash_passwort(passwort) if veraltet(gespeichert) else gespeichert
            with self._tx() as con:
                if con.execute("UPDATE konto SET hash = ?, zuletzt = ? WHERE id = ? AND hash = ? AND gesperrt = 0",
                               (neu, uhr(), konto_id, gespeichert)).rowcount == 1:
                    self._erfolg(con, gezaehlt)
                    if sitzung is not None:
                        token = self._sitzung(con, konto_id, "passwort", sitzung.get("geraet", ""), sitzung.get("alt"))
                else:
                    ok = False                       # Passwort oder Sperre hat sich inzwischen geändert
        if not (ok and gespeichert and not r["gesperrt"]):
            log.info("anmeldung fehlgeschlagen konto=%s", konto_id or "-")
            raise _abgewiesen()
        log.info("anmeldung ok konto=%d art=passwort", konto_id)
        return (konto_id, token) if sitzung is not None else konto_id

    def geraet_anlegen(self, konto_id, vorhanden=None):
        """Kennung des bekannten Browsers. Ein gültiges Gerät dieses Kontos gilt weiter (nur sein Datum wird erneuert), damit
        viele Anmeldungen in einem Browser die anderen nicht verdrängen."""
        with self._tx() as con:
            if _token_ok(vorhanden) and con.execute("UPDATE geraet SET angelegt = ? WHERE hash = ? AND konto_id = ?",
                                                    (uhr(), _h(vorhanden), konto_id)).rowcount:
                return vorhanden
            t = secrets.token_urlsafe(32)
            con.execute("INSERT INTO geraet VALUES (?, ?, ?)", (_h(t), konto_id, uhr()))
            con.execute("""DELETE FROM geraet WHERE konto_id = ? AND hash NOT IN
                           (SELECT hash FROM geraet WHERE konto_id = ? ORDER BY angelegt DESC, rowid DESC LIMIT 20)""",
                        (konto_id, konto_id))
        return t

    def bestaetigen(self, konto_id, passwort):
        """Passwort des eigenen Kontos vor einer Änderung (eigene Bremse je Konto). Gibt den geprüften Hash zurück."""
        with self._con() as con:
            h = self._konto(con, konto_id)["hash"]
        bremse = [f"p:{int(konto_id)}"]
        self._versuch(bremse, konto_id)
        if not (h and pruefe_passwort(passwort, h)):
            log.info("bestaetigung fehlgeschlagen konto=%d", konto_id)
            raise Abgewiesen("Passwort falsch.")
        with self._tx() as con:
            self._erfolg(con, bremse)
        return h

    def passwort_aendern(self, konto_id, alt, neu, token_aktuell):
        """Eigenes Passwort: altes nötig; ohne bisheriges eine frische SSO-Anmeldung und danach ein Hinweis. Beendet alle
        anderen Sitzungen."""
        if f := _pw_fehler(neu):
            raise Regelverstoss("Passwort zu kurz, zu lang oder zu leicht.", {"neu": f})
        with self._con() as con:
            vorher = self._konto(con, konto_id)["hash"]
        if vorher:
            vorher = self.bestaetigen(konto_id, alt)
        else:
            self.verlange_frisch(token_aktuell, konto_id)
        h = hash_passwort(neu)
        with self._tx() as con:
            if con.execute("UPDATE konto SET hash = ? WHERE id = ? AND hash IS ?", (h, konto_id, vorher)).rowcount != 1:
                raise Konflikt("Das Passwort wurde gerade anderswo geändert.", grund="veraltet")
            self._andere_beenden(con, konto_id, token_aktuell)
            con.execute("DELETE FROM einladung WHERE konto_id = ?", (konto_id,))
            if not vorher:
                con.execute("INSERT INTO hinweis (konto_id, art, zeit) VALUES (?, 'passwort_gesetzt', ?)", (konto_id, uhr()))
            self._verlauf(con, konto_id, "passwort_geaendert" if vorher else "passwort_gesetzt", "selbst")
        log.info("passwort geaendert konto=%d", konto_id)

    def passwort_setzen(self, konto_id, neu, durch="verwalter"):
        """Durch Verwalter oder Befehl im Container: beendet alle Sitzungen, löst die Bremsen, Hinweis an den Inhaber."""
        if f := _pw_fehler(neu):
            raise Regelverstoss("Passwort zu kurz, zu lang oder zu leicht.", {"passwort": f})
        h = hash_passwort(neu)
        with self._tx() as con:
            r = self._konto(con, konto_id)
            con.execute("UPDATE konto SET hash = ? WHERE id = ?", (h, konto_id))
            con.execute("DELETE FROM sitzung WHERE konto_id = ?", (konto_id,))
            con.execute("DELETE FROM einladung WHERE konto_id = ?", (konto_id,))   # jeder neue Zugang beendet Einladungen
            con.execute("INSERT INTO hinweis (konto_id, art, zeit) VALUES (?, 'passwort_zurueckgesetzt', ?)", (konto_id, uhr()))
            self._verlauf(con, konto_id, "passwort_zurueckgesetzt", durch)
            self._ki_widerrufen(con, konto_id, durch)
            name = hashlib.sha256(r["schluessel"].encode()).hexdigest()
            self._erfolg(con, ["n:" + name, f"p:{int(konto_id)}"])
            con.execute("DELETE FROM bremse WHERE schluessel LIKE ? OR schluessel LIKE ?", (f"na:{name}:%", f"v:{name}:%"))
        log.info("passwort gesetzt konto=%d", konto_id)

    # --- Sitzungen ---

    def _sitzung(self, con, konto_id, art, geraet="", alt=None):
        t, jetzt = secrets.token_urlsafe(32), uhr()
        text = "".join(z for z in str(geraet or "")[:120] if z.isprintable() and z.isascii())
        if _token_ok(alt):
            con.execute("DELETE FROM sitzung WHERE hash = ?", (_h(alt),))
        if not con.execute("SELECT 1 FROM konto WHERE id = ? AND gesperrt = 0", (konto_id,)).fetchone():
            raise Abgewiesen("Dieses Konto ist gesperrt.")
        con.execute("INSERT INTO sitzung (hash, konto_id, art, geraet, angelegt, zuletzt) VALUES (?, ?, ?, ?, ?, ?)",
                    (_h(t), konto_id, art, text, jetzt, jetzt))
        con.execute("UPDATE konto SET zuletzt = ? WHERE id = ?", (jetzt, konto_id))   # letzte Anmeldung, gleich auf welchem Weg
        return t

    def sitzung_anlegen(self, konto_id, art, geraet="", alt=None):
        """Neue Kennung bei jeder Anmeldung; eine mitgebrachte alte wird beendet. Gesperrte Konten bekommen keine."""
        with self._tx() as con:
            return self._sitzung(con, konto_id, art, geraet, alt)

    def _nebenbei(self, con, sql, werte):
        """Schreiben neben dem Lesen der Sitzung: scheitert es (Speicher voll, Datei gerade gesperrt), gilt das Gelesene trotzdem.
        Wartet nicht auf eine Sperre; die nächste Anfrage versucht es wieder."""
        try:
            con.execute("PRAGMA busy_timeout = 0")
            con.execute(sql, werte)
        except sqlite3.OperationalError as e:
            log.warning("sitzung nicht nachgefuehrt klasse=%s", getattr(e, "sqlite_errorname", None) or type(e).__name__)

    def nutzer(self, token):
        """Nutzer zur Sitzung oder None (keine, abgelaufen, gesperrt). Ein Fehler beim Lesen ist eine Ausnahme, nie None."""
        if not _token_ok(token) or not self.datei.exists():
            return None
        jetzt = uhr()
        with self._con() as con:
            r = con.execute("""SELECT s.id, s.angelegt, s.zuletzt, k.id AS konto_id, k.name, k.verwalter FROM sitzung s
                               JOIN konto k ON k.id = s.konto_id WHERE s.hash = ? AND k.gesperrt = 0""", (_h(token),)).fetchone()
            if r is None:
                return None
            if jetzt - r["zuletzt"] > self.einst.untaetig or jetzt - r["angelegt"] > self.einst.absolut:
                self._nebenbei(con, "DELETE FROM sitzung WHERE id = ?", (r["id"],))
                return None
            if jetzt - r["zuletzt"] > 60:
                self._nebenbei(con, "UPDATE sitzung SET zuletzt = ? WHERE id = ?", (jetzt, r["id"]))
        return Nutzer(str(r["konto_id"]), r["name"], bool(r["verwalter"]), self.nutzer_ordner(r["konto_id"]))

    def frisch(self, token, konto_id):
        """SSO-Sitzung dieses Kontos, angelegt vor höchstens FRISCH Sekunden (Nachweis für Konten ohne Passwort)."""
        if not _token_ok(token):
            return False
        with self._con() as con:
            r = con.execute("SELECT angelegt FROM sitzung WHERE hash = ? AND konto_id = ? AND art = 'sso'",
                            (_h(token), konto_id)).fetchone()
        return bool(r and uhr() - r["angelegt"] <= FRISCH)

    def verlange_frisch(self, token, konto_id):
        if not self.frisch(token, konto_id):
            raise Konflikt("Bitte melde dich neu an und versuch es dann noch einmal.", grund="frische_anmeldung")

    def sitzung_beenden(self, token):
        if _token_ok(token) and self.datei.exists():
            with self._tx() as con:
                con.execute("DELETE FROM sitzung WHERE hash = ?", (_h(token),))

    def sitzungen(self, konto_id, token_aktuell):
        aktuell = _h(token_aktuell) if _token_ok(token_aktuell) else b""
        with self._con() as con:
            return [{"id": r["id"], "art": r["art"], "geraet": r["geraet"], "angelegt": _zeit(r["angelegt"]),
                     "zuletzt": _zeit(r["zuletzt"]), "aktuell": r["hash"] == aktuell}
                    for r in con.execute("SELECT * FROM sitzung WHERE konto_id = ? ORDER BY id", (konto_id,))]

    def sitzung_beenden_id(self, konto_id, sitzung_id):
        with self._tx() as con:
            if not con.execute("DELETE FROM sitzung WHERE id = ? AND konto_id = ?", (sitzung_id, konto_id)).rowcount:
                raise NichtGefunden("Sitzung nicht gefunden.")

    def _andere_beenden(self, con, konto_id, token_aktuell):
        con.execute("DELETE FROM sitzung WHERE konto_id = ? AND hash != ?",
                    (konto_id, _h(token_aktuell) if _token_ok(token_aktuell) else b""))

    def andere_beenden(self, konto_id, token_aktuell):
        with self._tx() as con:
            self._andere_beenden(con, konto_id, token_aktuell)

    def _ki_widerrufen(self, con, konto_id, durch):
        """Alle Zugangsschlüssel für KI-Programme enden (Passwort neu gesetzt, Konto gesperrt): sonst überlebte ein gestohlener
        Schlüssel das Zurücksetzen. Der Inhaber sieht es als Hinweis und im Verlauf."""
        if con.execute("UPDATE ki_zugang SET widerrufen = ? WHERE konto_id = ? AND widerrufen IS NULL", (uhr(), konto_id)).rowcount:
            con.execute("INSERT INTO hinweis (konto_id, art, zeit) VALUES (?, 'ki_widerrufen', ?)", (konto_id, uhr()))
            self._verlauf(con, konto_id, "ki_schluessel_widerrufen", durch)

    # --- Hinweise an den Kontoinhaber ---

    def hinweise(self, konto_id):
        with self._con() as con:
            return [{"id": r["id"], "art": r["art"], "zeit": _zeit(r["zeit"])}
                    for r in con.execute("SELECT * FROM hinweis WHERE konto_id = ? ORDER BY id", (konto_id,))]

    def hinweise_loeschen(self, konto_id):
        """Der Inhaber bestätigt seine Hinweise immer; die Spur bleibt im Verlauf."""
        with self._tx() as con:
            con.execute("DELETE FROM hinweis WHERE konto_id = ?", (konto_id,))

    # --- Einrichtung ---

    def einrichten(self, code, name, passwort):
        """Erstes Konto mit dem Code aus dem Log; wird Verwalter. Der Code gilt danach nicht mehr."""
        if self.code is None or self.anzahl():
            raise Konflikt("Lotwise ist schon eingerichtet.", grund="schon_eingerichtet")
        bremse = ["e:einrichtung"]
        self._versuch(bremse)
        eingabe = "".join(z for z in str(code or "").upper() if z.isascii() and z.isalnum())
        if not hmac.compare_digest(eingabe.encode(), self.code.replace("-", "").encode()):
            log.info("einrichtung code falsch")
            raise Abgewiesen("Einrichtungscode falsch.")
        self._pruefe_neu(name, passwort)
        h = hash_passwort(passwort)
        with self._tx() as con:
            if con.execute("SELECT count(*) FROM konto").fetchone()[0]:
                raise Konflikt("Lotwise ist schon eingerichtet.", grund="schon_eingerichtet")
            i = self._einfuegen(con, name, h, True)
            self._verlauf(con, i, "passwort_gesetzt", "selbst")
            self._erfolg(con, bremse)
        self.code = None
        log.info("einrichtung fertig konto=%d", i)
        return i

    # --- SSO (Verknüpfung nur über iss und sub) ---

    def sso_konto(self, iss, sub):
        with self._con() as con:
            r = con.execute("SELECT k.id, k.gesperrt FROM sso s JOIN konto k ON k.id = s.konto_id WHERE s.iss = ? AND s.sub = ?",
                            (iss, sub)).fetchone()
        return (r["id"], bool(r["gesperrt"])) if r else (None, False)

    def sso_geloescht(self, iss, sub):
        with self._con() as con:
            return bool(con.execute("SELECT 1 FROM sso_geloescht WHERE iss = ? AND sub = ?", (iss, sub)).fetchone())

    def sso_verknuepfen(self, konto_id, iss, sub, con=None, hinweis=True, durch="selbst", token_aktuell=None):
        """Neue Verknüpfung; alle anderen Sitzungen des Kontos enden (außer token_aktuell). Den Nachweis prüft die Route."""
        def fn(c):
            vorhanden = c.execute("SELECT konto_id FROM sso WHERE iss = ? AND sub = ?", (iss, sub)).fetchone()
            if vorhanden and vorhanden[0] != konto_id:
                raise Konflikt("Diese Anmeldung über SSO gehört schon zu einem anderen Konto.", grund="sso_vergeben")
            if not vorhanden:
                vid = c.execute("INSERT INTO sso VALUES (?, ?, ?, ?)", (iss, sub, konto_id, uhr())).lastrowid
                c.execute("DELETE FROM einladung WHERE konto_id = ?", (konto_id,))   # jeder neue Zugang beendet Einladungen
                self._andere_beenden(c, konto_id, token_aktuell)
                self._verlauf(c, konto_id, "sso_verknuepft", durch)
                if hinweis:
                    c.execute("INSERT INTO hinweis (konto_id, art, zeit) VALUES (?, 'sso_verknuepft', ?)", (konto_id, uhr()))
        if con is not None:
            return fn(con)
        with self._tx() as c:
            fn(c)
        log.info("sso verknuepft konto=%d", konto_id)

    def verknuepfungen(self, konto_id):
        with self._con() as con:
            return [{"id": r["rowid"], "anbieter": r["iss"], "angelegt": _zeit(r["angelegt"])}
                    for r in con.execute("SELECT rowid, iss, angelegt FROM sso WHERE konto_id = ? ORDER BY rowid", (konto_id,))]

    def sso_loesen(self, konto_id, verknuepfung_id, token_aktuell=None):
        """Eine Verknüpfung lösen; die letzte nur, wenn das Konto ein Passwort hat. Beendet alle anderen SSO-Sitzungen des
        Kontos (eine Sitzung merkt sich nicht, über welche Verknüpfung sie entstand)."""
        with self._tx() as con:
            k = self._konto(con, konto_id)
            if not con.execute("SELECT 1 FROM sso WHERE rowid = ? AND konto_id = ?", (verknuepfung_id, konto_id)).fetchone():
                raise NichtGefunden("Verknüpfung nicht gefunden.")
            if k["hash"] is None and con.execute("SELECT count(*) FROM sso WHERE konto_id = ?", (konto_id,)).fetchone()[0] <= 1:
                raise Konflikt("Ohne Passwort bliebe keine Anmeldung übrig.", grund="letzter_zugang")
            # selbst gelöst: diese Identität legt automatisches Anlegen nie als neues, leeres Konto an
            con.execute("INSERT OR IGNORE INTO sso_geloescht SELECT iss, sub FROM sso WHERE rowid = ?", (verknuepfung_id,))
            con.execute("DELETE FROM sso WHERE rowid = ? AND konto_id = ?", (verknuepfung_id, konto_id))
            con.execute("DELETE FROM sitzung WHERE konto_id = ? AND art = 'sso' AND hash != ?",
                        (konto_id, _h(token_aktuell) if _token_ok(token_aktuell) else b""))
            self._verlauf(con, konto_id, "sso_geloest", "selbst")
        log.info("sso geloest konto=%d", konto_id)

    def sso_anlegen(self, name, iss, sub):
        """Automatisch angelegtes Konto (Gruppe passt): ohne Passwort, mit Verknüpfung; Name bei Gleichheit mit Nummer."""
        basis = name if not _name_fehler(name) else "konto"
        with self._tx() as con:
            for n in range(1, 1000):
                kandidat = basis.strip()[:NAME_MAX - 4] + (f" {n}" if n > 1 else "")
                if not con.execute("SELECT 1 FROM konto WHERE schluessel = ?", (_schluessel(kandidat),)).fetchone():
                    break
            i = self._einfuegen(con, kandidat, None, False)
            self.sso_verknuepfen(i, iss, sub, con, hinweis=False, durch="automatisch")
        log.info("konto angelegt konto=%d verwalter=0 art=sso", i)
        return i

    def einladung_anlegen(self, konto_id, tage=7):
        """Nur für Konten ohne jeden Zugang (kein Passwort, kein SSO): sonst könnte ein Link fremdes SSO anhängen."""
        t = secrets.token_urlsafe(32)
        with self._tx() as con:
            k = self._konto(con, konto_id)
            if k["hash"] is not None or k["gesperrt"] or con.execute("SELECT 1 FROM sso WHERE konto_id = ?", (konto_id,)).fetchone():
                raise Konflikt("Einladungen gibt es nur für Konten ohne Passwort und ohne SSO.", grund="hat_zugang")
            con.execute("DELETE FROM einladung WHERE konto_id = ?", (konto_id,))
            con.execute("INSERT INTO einladung VALUES (?, ?, ?)", (_h(t), konto_id, uhr() + tage * TAG))
            self._verlauf(con, konto_id, "einladung_erzeugt", "verwalter")
        log.info("einladung angelegt konto=%d", konto_id)
        return t

    def einladung_einloesen(self, einladung_hash, konto_id, iss, sub):
        """In einer Transaktion: Einladung gültig, Konto entsperrt und noch ohne jeden Zugang, SSO noch frei; dann verknüpfen
        (ohne Hinweis: wer einlöst, ist der erste Inhaber). Gibt die Nummer der Verknüpfung oder None."""
        with self._tx() as con:
            if con.execute("DELETE FROM einladung WHERE hash = ? AND konto_id = ? AND bis > ?",
                           (einladung_hash, konto_id, uhr())).rowcount != 1:
                return None
            k = con.execute("SELECT hash, gesperrt FROM konto WHERE id = ?", (konto_id,)).fetchone()
            if k is None or k["hash"] is not None or k["gesperrt"] or \
                    con.execute("SELECT 1 FROM sso WHERE konto_id = ?", (konto_id,)).fetchone():
                return None
            self._verlauf(con, konto_id, "einladung_eingeloest", "einladung")
            self.sso_verknuepfen(konto_id, iss, sub, con, hinweis=False, durch="einladung")
            return con.execute("SELECT rowid FROM sso WHERE iss = ? AND sub = ?", (iss, sub)).fetchone()[0]

    def einladung_konto(self, token):
        if not _token_ok(token):
            return None
        with self._con() as con:
            r = con.execute("""SELECT e.konto_id FROM einladung e JOIN konto k ON k.id = e.konto_id WHERE e.hash = ? AND e.bis > ?
                               AND k.hash IS NULL AND k.gesperrt = 0""", (_h(token), uhr())).fetchone()
        return r[0] if r else None

    # --- OIDC-Abläufe (oidc.py) ---

    def geheimnis(self):
        """Schlüssel für das signierte Cookie der SSO-Anmeldung; entsteht beim ersten Bedarf in konten.sqlite."""
        with self._tx() as con:
            r = con.execute("SELECT wert FROM einstellung WHERE name = 'oidc_schluessel'").fetchone()
            if r is None:
                r = (secrets.token_hex(32),)
                con.execute("INSERT INTO einstellung VALUES ('oidc_schluessel', ?)", r)
        return bytes.fromhex(r[0])

    @contextmanager
    def transaktion(self):
        with self._tx() as con:
            yield con


def _zeit(t):
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Anschluss an die App (web/app.py) ---

def einrichten(app):
    """Beim Erstellen der App: Konten öffnen, ggf. Einrichtungscode loggen, OIDC lesen. Gibt nutzer_aus_anfrage zurück."""
    from lotwise.web import oidc
    from lotwise.web.app import StartFehler
    konfig = app.state.konfig
    try:
        einst = Einstellungen.aus_umgebung(os.environ, konfig.basis_url)
        app.state.oidc = oidc.Anbieter.aus_umgebung(os.environ, konfig.basis_url)
    except ValueError as e:
        name = e.args[0] if e.args and str(e.args[0]).startswith("LOTWISE_") else "LOTWISE_OIDC_*"
        raise StartFehler(f"Einstellung {name} ungueltig") from None
    k = app.state.konten = Konten(konfig.pfad, einst)
    k.sso_aktiv = app.state.oidc is not None
    k.sso_issuer = app.state.oidc.issuer if app.state.oidc else None
    try:
        k.starten()
    except NeuereDatenbank:
        raise StartFehler("konten.sqlite im Datenpfad stammt aus einer neueren Lotwise-Version: wieder das neuere Image nehmen") from None
    except (sqlite3.OperationalError, OSError) as e:        # voll, gesperrt, kein Zugriff: Eine alte Sicherung hülfe nicht
        raise StartFehler("konten.sqlite im Datenpfad ist nicht verfuegbar "
                          f"({getattr(e, 'sqlite_errorname', None) or type(e).__name__}): freien Speicher und Zugriffsrechte pruefen, "
                          "danach neu starten; die Daten sind unveraendert") from None
    except sqlite3.DatabaseError:
        raise StartFehler("konten.sqlite im Datenpfad ist beschaedigt oder keine SQLite-Datei: aus der Sicherung "
                          "zurueckholen mit: python -m lotwise wiederherstellen anmeldung neueste (README, Sicherung)") from None
    if not einst.https:
        log.warning("ohne https: Passwort und Sitzung gehen unverschluesselt durchs Netz (LOTWISE_BASIS_URL)")
    if not k.sso_aktiv and k.wurzel.is_dir() and k.lokal_eingestellt_aus():
        log.warning("lokale anmeldung wieder an: abgeschaltet, aber kein SSO eingestellt")

    from fastapi.responses import JSONResponse

    async def gebremst(anfrage, e):
        return JSONResponse(e.als_json(), status_code=429, headers={"Retry-After": str(int(e.daten.get("warten", 1)))})
    app.add_exception_handler(Gebremst, gebremst)

    def nutzer_aus_anfrage(anfrage):
        return k.nutzer(anfrage.cookies.get(einst.cookie))
    return nutzer_aus_anfrage


# --- Befehle im Container: python -m lotwise konto … ---

HILFE = """python -m lotwise konto <befehl>
  anlegen <name> [--verwalter]   Konto mit Passwort anlegen (das erste wird immer Verwalter)
  passwort <name>                Passwort neu setzen, beendet alle Sitzungen und löst die Bremse
  entsperren <name>              gesperrtes Konto wieder freigeben
  liste                          Konten mit Nummer, Rolle und Zustand
  lokal-an                       Anmeldung mit Passwort wieder einschalten
Datenpfad: LOTWISE_PFAD (Vorgabe /daten). Passwort wird abgefragt oder von der Standardeingabe gelesen."""


def _passwort_lesen(eingabe, ausgabe):
    if eingabe.isatty():
        a, b = getpass.getpass("Passwort: "), getpass.getpass("Noch einmal: ")
        if a != b:
            raise Regelverstoss("Die Passwörter stimmen nicht überein.", {"passwort": "ungleich"})
        return a
    return eingabe.readline().rstrip("\r\n")


def befehl(argv, env=None, eingabe=None, ausgabe=None):
    env = os.environ if env is None else env
    eingabe, ausgabe = eingabe or sys.stdin, ausgabe or sys.stdout
    k = Konten(Path(env.get("LOTWISE_PFAD", "/daten")), Einstellungen())
    if not argv or argv[0] not in ("anlegen", "passwort", "entsperren", "liste", "lokal-an") or \
            (argv[0] in ("anlegen", "passwort", "entsperren") and len(argv) < 2):
        print(HILFE, file=ausgabe)
        return 2
    if not k.wurzel.is_dir():
        print("Datenpfad fehlt (LOTWISE_PFAD).", file=ausgabe)
        return 1
    try:
        if argv[0] == "liste":
            for x in k.liste():
                rolle = "Verwalter" if x["verwalter"] else "Konto"
                zustand = ", ".join(t for t, an in (("gesperrt", x["gesperrt"]), ("Passwort", x["lokal"]), ("SSO", x["sso"])) if an)
                print(f"{x['id']:>4}  {rolle:<10} {x['name']}  ({zustand})", file=ausgabe)
            return 0
        if argv[0] == "lokal-an":
            k.lokal_setzen(True)
            print("Anmeldung mit Passwort ist eingeschaltet.", file=ausgabe)
            return 0
        if argv[0] == "anlegen":
            pw = _passwort_lesen(eingabe, ausgabe)
            i = k.anlegen(argv[1], pw, verwalter="--verwalter" in argv[2:] or not k.anzahl(), durch="container")
            print(f"Konto {i} angelegt.", file=ausgabe)
            return 0
        with k._con() as con:
            r = con.execute("SELECT id FROM konto WHERE schluessel = ?", (_schluessel(argv[1]),)).fetchone()
        if r is None:
            raise NichtGefunden("Konto nicht gefunden.")
        if argv[0] == "entsperren":
            k.sperren(r[0], False, durch="container")
            print(f"Konto {r[0]} entsperrt.", file=ausgabe)
        else:
            k.passwort_setzen(r[0], _passwort_lesen(eingabe, ausgabe), durch="container")
            print(f"Passwort für Konto {r[0]} gesetzt, alle Sitzungen beendet.", file=ausgabe)
        return 0
    except NeuereDatenbank as e:
        print(e, file=ausgabe)
        return 1
    except Fehler as e:
        print(e.text + "".join(f" {f}: {t}." for f, t in e.felder.items()), file=ausgabe)
        return 1

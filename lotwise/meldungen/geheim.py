"""Zugangsdaten der Meldewege: AES-GCM (Paket cryptography) mit einem Schlüssel aus einer Datei außerhalb jeder Datenbank.

Schlüssel: LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI (z. B. ein Docker-Secret) oder <LOTWISE_PFAD>/geheim/meldewege.schluessel,
beim ersten Bedarf mit 32 Zufallsbytes angelegt (Ordner 0700, Datei 0600). Inhalt: 64 Hexziffern (so legt Lotwise sie an,
so erzeugt sie `openssl rand -hex 32`) oder genau 32 Bytes. Die Sicherung der App kopiert nur Datenbanken, also nur Geheimtext.
Die Kennung (Konto und Meldeweg) geht als zusätzliche Daten ein: Geheimtext eines anderen Meldewegs entschlüsselt nicht.
Apprise loggt Adressen und Hosts; sein Logger hängt deshalb nicht am Wurzel-Logger, und log_senke() gibt je Versand nur
eine Fehlerklasse heraus."""
import logging
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from lotwise.meldungen import dateien
from lotwise.web.app import StartFehler

VORGABE = Path("geheim") / "meldewege.schluessel"
_FORM = b"\x01"                     # Fassung des Geheimtexts: 1 = AES-GCM, 12 Bytes Nonce davor
NAMEN = {"pushover": "Pushover", "ntfy": "ntfy", "gotify": "Gotify", "telegram": "Telegram", "mail": "Mail", "apprise": "Apprise"}
_anlegen = threading.Lock()

# Nie ins allgemeine Log: Apprise nennt Adressen, Hosts und Teile von Tokens, urllib3 Hosts und Pfade (mit Token).
_STUMM = [logging.getLogger(n) for n in ("apprise", "urllib3", "requests_oauthlib", "oauthlib")]
for _lg in _STUMM:
    _lg.propagate = False
    _lg.addHandler(logging.NullHandler())   # ohne Handler schriebe Python Warnungen nach stderr
    _lg.setLevel(logging.WARNING)


class SchluesselFehler(StartFehler):
    """Die Schlüsseldatei ist da, aber unbrauchbar; der Text nennt die Datei bzw. die Variable, nie den Inhalt."""


def _lesen(datei: Path, wo: str) -> bytes:
    roh = datei.read_bytes()
    text = roh.strip()
    if re.fullmatch(rb"[0-9a-fA-F]{64}", text):
        return bytes.fromhex(text.decode())
    if len(roh) == 32:
        return roh
    was = "ist leer" if not text else "ist zu kurz" if len(text) < 32 or re.fullmatch(rb"[0-9a-fA-F]{33,63}", text) else "ist kein Schlüssel"
    raise SchluesselFehler(f"{wo}: Die Schlüsseldatei der Empfänger {was} (erwartet: 64 Hexziffern oder 32 Bytes)")


def schluessel(env, pfad) -> bytes:
    """Schlüssel der Zugangsdaten. Eine ausdrücklich genannte Datei muss es geben (sonst StartFehler, nichts wird angelegt);
    die Vorgabe-Datei wird beim ersten Bedarf erzeugt."""
    genannt = env.get("LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI")
    if genannt:
        datei = Path(genannt)
        if not datei.is_file():
            raise StartFehler("LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI fehlt")
        return _lesen(datei, "LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI")
    datei = Path(pfad) / VORGABE
    with _anlegen:
        if not datei.is_file():
            datei.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            datei.parent.chmod(0o700)
            dateien.schreibe_ganz(datei, (os.urandom(32).hex() + "\n").encode("ascii"))   # nie eine halbe Schlüsseldatei
    return _lesen(datei, VORGABE.as_posix())


def kennung(konto_id, weg_id) -> bytes:
    return f"lotwise-meldeweg:{konto_id}:{weg_id}".encode()


def verschluesseln(schluessel: bytes, klartext: str, kennung: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    return _FORM + nonce + AESGCM(schluessel).encrypt(nonce, klartext.encode(), kennung)


def entschluesseln(schluessel: bytes, geheimtext, kennung: bytes) -> str | None:
    """Klartext oder None (falscher Schlüssel, fremde Kennung, kaputter oder fehlender Geheimtext)."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not isinstance(geheimtext, (bytes, bytearray)) or len(geheimtext) < 1 + 12 + 16 or geheimtext[:1] != _FORM:
        return None
    try:
        return AESGCM(schluessel).decrypt(bytes(geheimtext[1:13]), bytes(geheimtext[13:]), kennung).decode()
    except (InvalidTag, ValueError):
        return None


def _ende(text) -> str:
    text = (text or "").strip("/")
    return f"…{text[-2:]}" if len(text) >= 6 else "…"


def anzeige(dienst, adresse) -> str:
    """Kurze Erkennung ohne Geheimnis, z. B. „ntfy · Thema …k3“: Hosts eigener Server ja, von Schlüsseln, Themen und
    Chat-IDs nur die letzten zwei Zeichen."""
    name = NAMEN.get(dienst, "Apprise")
    try:
        t = urlsplit(adresse)
        host = t.hostname or ""
        pfad = [x for x in t.path.split("/") if x]
    except ValueError:
        return name
    if not t.scheme:
        return name
    if dienst == "ntfy":
        thema = pfad[-1] if pfad else host
        wo = f" · {host}" if pfad and host and host != "ntfy.sh" else ""
        return f"{name}{wo} · Thema {_ende(thema)}"
    if dienst == "pushover":
        return f"{name} · Nutzer {_ende(t.username)}"
    if dienst == "telegram":
        return f"{name} · Chat {_ende(pfad[-1] if pfad else '')}"
    if dienst == "gotify":
        return f"{name} · {host}"
    if dienst == "mail":
        an = (parse_qs(t.query).get("to") or [""])[0]
        return f"{name} · {host}" + (f" · an …@{an.split('@')[-1]}" if "@" in an else "")
    return f"{name} · {t.scheme}"


class _Senke(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.fehlerklasse = None

    def emit(self, record):
        if record.levelno < logging.WARNING or self.fehlerklasse:
            return
        if record.exc_info and record.exc_info[0]:
            self.fehlerklasse = record.exc_info[0].__name__
            return
        text = record.getMessage().casefold()
        if re.search(r"\b40[13]\b|unauthori[sz]ed|forbidden|invalid (api )?(token|key|user)", text):
            self.fehlerklasse = "ZugangAbgelehnt"
        elif re.search(r"connection|timed? ?out|name or service|getaddrinfo|resolve|refused|unreachable|ssl", text):
            self.fehlerklasse = "NichtErreichbar"
        elif record.levelno >= logging.ERROR:
            self.fehlerklasse = "DienstFehler"


_ein_versand = threading.Lock()


@contextmanager
def log_senke():
    """Fängt für die Dauer eines Versands die Meldungen der Logger apprise, urllib3 und requests_oauthlib; heraus kommt nur
    senke.fehlerklasse (ZugangAbgelehnt, NichtErreichbar, DienstFehler oder der Name einer Ausnahme), nie ein Text.
    Apprise loggt aus eigenen Threads; deshalb läuft im Prozess höchstens ein Versand zugleich (Sperre), sonst fiele die
    Fehlerklasse eines Versands dem anderen zu."""
    s = _Senke()
    with _ein_versand:
        for lg in _STUMM:
            lg.addHandler(s)
        try:
            yield s
        finally:
            for lg in _STUMM:
                lg.removeHandler(s)

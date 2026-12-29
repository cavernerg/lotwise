"""Transport unter Apprise: jede Anfrage eines Dienst-Moduls geht durch Lotwise, keine an ihm vorbei.

Die angenommenen Dienst-Module von Apprise rufen `requests` und `smtplib` über ihren Modulnamen auf. einrichten() setzt dort
einmal je Prozess eigene Hüllen ein. Damit gilt das, was Apprise wirklich senden will, nicht das, was eine Adresse
vermuten lässt:
- probelauf(adresse) lässt Apprise eine Nachricht bauen und hält sie vor dem ersten Byte an; heraus kommen die Orte
  (Schema, Host, Port), an die sie gegangen wäre. Kein Netz, keine Namensauflösung.
- senden(adresse, ort, ...) lässt nur Anfragen an genau diesen Ort hinaus, auch bei Diensten mit mehreren Schritten.
Weiterleitungen befolgt keine Anfrage: ein erlaubter Server könnte sonst auf einen Host im eigenen Netz zeigen.
Zeitgrenzen gelten fest, gleich was Adresse oder Dienst-Modul sagen: alle Sendungen laufen nacheinander (geheim.log_senke),
ein hängender Server hielte sonst alle Konten auf. Nach GESAMT_S trennt Lotwise die Verbindung.
Ob eine gescheiterte Sendung sicher nicht ankam, sagt der Transport, nicht Apprise (das nur „nicht ok“ kennt): Solange die
Verbindung nicht steht (Namensauflösung, Verbindungsaufbau, TLS), ging nichts hinaus. Steht sie, und es kommt keine Antwort,
ist es unklar. Bei Mail gilt das ab dem Inhalt der Nachricht (DATA). Eine Antwort mit klarem Nein ist ein Fehlschlag.
Das Zertifikat prüft jede Anfrage, außer senden() bekommt ungeprueft=True (Angabe des Verwalters am erlaubten Server).
Ohne laufenden Versand (Kontextvariable) lehnen die Hüllen jede Anfrage ab."""
import contextvars
import ipaddress
import re
import smtplib
import socket
import ssl
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass

import requests
import urllib3
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

from lotwise.meldungen import dienste

VERBINDEN_S, LESEN_S = 5, 10         # Verbindungsaufbau; Warten auf das nächste Byte (Mail: beides LESEN_S)
GESAMT_S = 25                        # ein Versand mit allen seinen Schritten
UNKLARER_STATUS = (500, 502, 504)    # der Dienst (oder ein Proxy davor) kann die Nachricht trotzdem verarbeitet haben
_lauf = contextvars.ContextVar("lotwise_versand", default=None)   # Apprise gibt den Kontext an seine Arbeitsfäden weiter
_laden = threading.Lock()
_apprise = None


@dataclass(frozen=True)
class Ort:
    schema: str                      # http | https | smtp (ohne TLS) | smtps (ssl oder starttls)
    host: str                        # klein, IPv6 ohne Klammern und gekürzt
    port: int


class Angehalten(requests.ConnectionError, smtplib.SMTPException):
    """Diese Anfrage geht nicht hinaus (Probelauf, fremder Ort oder kein Versand). Apprise fängt beide Oberklassen."""


def host_form(host) -> str:
    """Host in einer Schreibweise: klein, IPv6 ohne Klammern und gekürzt."""
    host = str(host or "").strip("[]").lower()
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        return host


class Lauf:
    """Ein Versand. ort=None: Probelauf, jede Anfrage wird nur notiert."""

    def __init__(self, ort=None, ungeprueft=False):
        self.ungeprueft, self.zertifikat = ungeprueft, False      # nicht prüfen; der Server zeigte eines, das nicht gilt
        self.mail_offen = False          # Mail ohne TLS (aus dem Dienst-Modul, _ausfuehren)
        self.ort, self.orte, self.verletzt = ort, [], False
        self.status = None               # HTTP-Status der letzten Antwort
        self.ohne_antwort = 0            # abgeschickte Anfragen, auf die (noch) keine Antwort kam
        self.abgelehnt = self.zugang = False      # Mail: der Server sagte klar nein, oder nein zur Anmeldung
        self.abgelaufen, self._leitungen, self._socken = False, [], []

    def fehlerklasse(self, aus_log):
        """Klasse eines Fehlschlags; aus_log: was die Meldungen von Apprise hergeben (geheim.log_senke)."""
        s = self.status
        if self.verletzt:
            return "ZielNichtErlaubt"
        if self.ohne_antwort or s in UNKLARER_STATUS or (s or 0) >= 520:
            return "Unklar"
        if self.zertifikat:                          # ohne gültiges Zertifikat ging nichts hinaus
            return "Zertifikat"
        if self.zugang or s in (401, 403):
            return "ZugangAbgelehnt"
        if s is not None and 300 <= s < 400:
            return "Umgeleitet"
        if s is not None and s < 300:                # angenommen, aber Apprise ist nicht zufrieden
            return aus_log if aus_log == "ZugangAbgelehnt" else "Unklar"
        if s is not None or self.abgelehnt:
            return "DienstFehler"
        return "NichtErreichbar" if self.orte else aus_log or "DienstFehler"

    def leitung(self, verbindung):
        """Vor dem Verbinden: merken, damit abbrechen() sie trennen kann."""
        self._leitungen.append(verbindung)

    def verbunden(self, sock):
        """Nach dem Verbinden auch den Socket selbst merken: Bei `Connection: close` gibt urllib3 ihn an die Antwort ab, und die
        Verbindung kennt ihn nicht mehr, während der Inhalt noch tropft."""
        self._socken.append(sock)
        if self.abgelaufen:
            raise Angehalten("abgelaufen")

    def abbrechen(self):
        """Gesamtgrenze erreicht: offene Verbindungen trennen, neue Anfragen ablehnen."""
        self.abgelaufen = True
        for sock in [*(v.sock for v in self._leitungen), *self._socken]:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except (AttributeError, OSError):       # nicht oder nicht mehr verbunden
                pass

    def pruefe(self, schema, host, port):
        if self.abgelaufen:
            raise Angehalten("abgelaufen")
        ort = Ort(schema, host_form(host), int(port))
        self.orte.append(ort)
        if self.ort is None:
            raise Angehalten("Probelauf")
        if ort != self.ort:
            self.verletzt = True
            raise Angehalten("fremder Ort")


def _aktiv() -> Lauf:
    lauf = _lauf.get()
    if lauf is None:
        raise Angehalten("kein Versand")
    return lauf


@contextmanager
def _zertifikat(lauf):
    try:
        yield
    except ssl.SSLCertVerificationError:
        lauf.zertifikat = True
        raise


def _gemerkt(klasse):
    class Verbindung(klasse):
        def connect(self):
            lauf = _aktiv()
            lauf.leitung(self)
            with _zertifikat(lauf):
                super().connect()                   # samt TLS; erst danach geht die Anfrage hinaus
            lauf.verbunden(self.sock)
            self.is_verified = True                 # sonst warnt urllib3 bei ungeprueft, und die Warnung nennt den Server
            lauf.ohne_antwort += 1
    return Verbindung


class _Pool(HTTPConnectionPool):
    ConnectionCls = _gemerkt(HTTPConnection)


class _PoolTls(HTTPSConnectionPool):
    ConnectionCls = _gemerkt(HTTPSConnection)


class _Adapter(HTTPAdapter):
    _POOLS = {"http": _Pool, "https": _PoolTls}

    def init_poolmanager(self, *a, **kw):
        super().init_poolmanager(*a, **kw)
        self.poolmanager.pool_classes_by_scheme = self._POOLS

    def proxy_manager_for(self, proxy, **kw):
        m = super().proxy_manager_for(proxy, **kw)
        m.pool_classes_by_scheme = self._POOLS
        return m


def _absenden(methode, url, **kw):
    with requests.Session() as s:
        s.mount("http://", _Adapter())
        s.mount("https://", _Adapter())
        return s.request(methode, url, **{**kw, "allow_redirects": False, "timeout": (VERBINDEN_S, LESEN_S)})


class _Requests:
    """Steht in den Dienst-Modulen an der Stelle von `requests`; Ausnahmen und Statuscodes kommen vom Original."""

    def __getattr__(self, name):
        wert = getattr(requests, name)
        if name in ("Session", "session", "Request", "api", "sessions", "adapters"):   # andere Wege hinaus gibt es nicht
            raise Angehalten("nicht vorgesehen")
        return wert

    def request(self, method, url, **kw):
        lauf = _aktiv()
        # die Adresse in der Form, in der requests sie benutzt (IDNA, Zugangsdaten abgetrennt), zerlegt wie von urllib3
        teile = urllib3.util.parse_url(requests.Request(method, url).prepare().url)
        lauf.pruefe(teile.scheme, teile.host, teile.port or {"http": 80, "https": 443}[teile.scheme])
        antwort = _absenden(method, url, **{**kw, "verify": not lauf.ungeprueft})
        lauf.ohne_antwort -= 1
        lauf.status = antwort.status_code
        return antwort

    def get(self, url, params=None, **kw):
        return self.request("GET", url, params=params, **kw)

    def options(self, url, **kw):
        return self.request("OPTIONS", url, **kw)

    def head(self, url, **kw):
        return self.request("HEAD", url, **kw)

    def post(self, url, data=None, json=None, **kw):
        return self.request("POST", url, data=data, json=json, **kw)

    def put(self, url, data=None, **kw):
        return self.request("PUT", url, data=data, **kw)

    def patch(self, url, data=None, **kw):
        return self.request("PATCH", url, data=data, **kw)

    def delete(self, url, **kw):
        return self.request("DELETE", url, **kw)


def _smtp(klasse):
    class Smtp(klasse):
        def __init__(self, host="", port=0, local_hostname=None, **kw):
            lauf = _aktiv()
            lauf.pruefe("smtp" if lauf.mail_offen else "smtps", host, port)
            lauf.leitung(self)
            try:
                with _zertifikat(lauf):
                    super().__init__(host, port, local_hostname, **{**kw, "timeout": LESEN_S})
            except smtplib.SMTPConnectError:         # der Server lehnt schon in der Begrüßung ab
                lauf.abgelehnt = True
                raise
            lauf.verbunden(self.sock)

        def starttls(self, *a, **kw):
            with _zertifikat(_aktiv()):
                return super().starttls(*a, **kw)

        def login(self, *a, **kw):
            try:
                return super().login(*a, **kw)
            except smtplib.SMTPAuthenticationError:
                _aktiv().zugang = True
                raise

        def mail(self, *a, **kw):
            code, text = super().mail(*a, **kw)
            _aktiv().abgelehnt = code >= 400
            return code, text

        def rcpt(self, *a, **kw):
            code, text = super().rcpt(*a, **kw)
            _aktiv().abgelehnt = code >= 400
            return code, text

        def data(self, *a, **kw):
            lauf = _aktiv()
            lauf.ohne_antwort += 1
            try:
                code, text = super().data(*a, **kw)
            except smtplib.SMTPDataError:            # klares Nein schon auf DATA
                lauf.ohne_antwort -= 1
                lauf.abgelehnt = True
                raise
            lauf.ohne_antwort -= 1
            lauf.abgelehnt = code >= 400
            return code, text
    return Smtp


class _Smtplib:
    SMTP, SMTP_SSL = _smtp(smtplib.SMTP), _smtp(smtplib.SMTP_SSL)

    def __getattr__(self, name):
        return getattr(smtplib, name)


def einrichten():
    """Apprise laden (erst beim ersten Bedarf: es lädt alle seine Dienst-Module) und die Hüllen einsetzen."""
    global _apprise
    with _laden:
        if _apprise is None:
            import apprise
            from apprise.manager_plugins import NotificationManager
            from apprise.plugins.email import smtp
            verwalter, huelle = NotificationManager(), _Requests()
            for schema in dienste.SCHEMATA:
                modul = sys.modules[verwalter[schema].__module__]
                if hasattr(modul, "requests"):
                    modul.requests = huelle
            smtp.smtplib = _Smtplib()
            _apprise = apprise
        return _apprise


def _dienst(adresse):
    """Das von Apprise erzeugte Objekt oder None."""
    apprise = einrichten()
    a = apprise.Apprise(asset=apprise.AppriseAsset(async_mode=False, http_redirects=False, service_timeout=GESAMT_S + 5))
    if not a.add(adresse) or len(a) != 1:
        return None, None
    if hasattr(a[0], "discovery"):        # Matrix: .well-known dürfte einen anderen Server nennen, der dann das Token bekäme
        a[0].discovery = False
    return a, a[0]


_DISCORD = re.compile(r"(?P<adresse>https?://[^\s\\\[\]()<>*`|@]+)|(?P<zeichen>[\\*_~`|\[\]<>]|^(?:#|-))|@", re.M)


def _fuer_discord(text):
    """Discord liest jeden Text als Markdown: Zeichen mit Bedeutung bekommen einen Schrägstrich, ein @ spricht niemanden an."""
    return _DISCORD.sub(lambda m: m["adresse"] or ("\\" + m["zeichen"] if m["zeichen"] else "@\u200b"), text)


def _ausfuehren(a, lauf, titel, text):
    """Titel und Text sind schlichter Text, auch wenn ein Papier „<b>“ heißt: Als TEXT angegeben, maskiert Apprise sie dort, wo der Dienst
    HTML oder eigene Auszeichnung liest (Telegram, Slack), und schickt Mail ohne HTML-Teil. Ohne die Angabe gingen sie ungesehen durch."""
    a[0].verify_certificate = not lauf.ungeprueft         # Mail baut seinen TLS-Kontext daraus
    lauf.mail_offen = getattr(a[0], "secure_mode", None) == "insecure"
    marke = _lauf.set(lauf)
    uhr = threading.Timer(GESAMT_S, lauf.abbrechen)
    uhr.daemon = True
    uhr.start()
    try:
        return bool(a.notify(title=titel, body=text, body_format="text"))
    finally:
        uhr.cancel()
        _lauf.reset(marke)


def probelauf(adresse) -> set:
    """Orte, an die Apprise mit dieser Adresse sendet; leer, wenn Apprise sie nicht annimmt oder mehrere Empfänger hat."""
    a, dienst = _dienst(adresse)
    if a is None or len(dienst) != 1:
        return set()
    lauf = Lauf()
    _ausfuehren(a, lauf, "Lotwise", "Probe")
    return set(lauf.orte)


def senden(adresse, ort, titel, text, ungeprueft=False) -> tuple[bool, Lauf]:
    lauf = Lauf(ort, ungeprueft)
    try:
        a, _ = _dienst(adresse)
        if adresse.lower().startswith("discord:"):
            titel, text = _fuer_discord(titel), _fuer_discord(text)
        return (_ausfuehren(a, lauf, titel, text) if a is not None else False), lauf
    except Exception:                                # Apprise darf den Melder nie aufhalten; was hinausging, weiß der Lauf
        return False, lauf

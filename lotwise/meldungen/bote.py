"""Der einzige Weg nach draußen: Zielprüfung und Versand über Apprise.

pruefen(adresse, erlaubte_server) wirft ZielNichtErlaubt(grund), bevor irgendeine Anfrage hinausgeht:
- Schema nicht in dienste.SCHEMATA (schema), kaputte Adresse oder verbotene Zeichen (form), ein Parameter, der für dieses
  Schema nicht erlaubt ist, doppelt vorkommt oder einen unerlaubten Wert hat (parameter);
- Apprise nimmt die Adresse nicht an, nennt mehrere Empfänger oder gar keinen Ort (form);
- freie Adresse (Dienst apprise) auf einen eigenen Server, und das Konto ist kein Verwalter (verwalter);
- eigener Server, der für diesen Dienst nicht auf der Liste steht (server), oder dort mit einem anderen Port (port);
- ohne TLS (http, Mail ohne ssl/starttls), und der Eintrag trägt nicht ohne-tls (tls), oder der Host liegt nicht im eigenen
  Netz (tls_netz): unverschlüsselt geht nichts über das Internet;
- Host löst auf Loopback, Link-Local (auch 169.254.169.254), private, Multicast- oder reservierte Adressen auf, außer genau
  dieser Host steht auf der Liste (adresse); nicht auflösbar (aufloesen).
Das Ziel liest Lotwise nicht selbst aus der Adresse: Apprise baut die Nachricht im Probelauf (transport.py), und geprüft
wird der Ort, an den es sie schicken will. Bote.senden prüft unmittelbar vor jedem Versand erneut (DNS kann sich ändern)
und lässt dann nur Anfragen an genau den geprüften Ort hinaus, ohne Anhänge und Konfigurationsdateien, in geheim.log_senke().
Das Zertifikat wird immer geprüft (Zertifikat), außer der Eintrag trägt zertifikat-ungeprueft.
Weiterleitungen befolgt Lotwise nicht (Umgeleitet). Restrisiko (Anleitung): DNS kann sich zwischen Prüfung und Versand
ändern."""
import ipaddress
import re
import socket
from dataclasses import dataclass, replace
from urllib.parse import unquote

from lotwise.meldungen import dienste, geheim, transport

_ADRESSE = re.compile(r"([A-Za-z]{1,20})://([^?]+)(?:\?(.*))?")
_KOPFZEILE = re.compile(r"\+[A-Za-z0-9-]{1,60}")
LISTE = ("server", "port", "tls")          # Gründe, die ein Eintrag der Liste behebt
_KOPF_NIE = ("host", "content-length", "transfer-encoding", "connection", "proxy-authorization")


class ZielNichtErlaubt(Exception):
    """ziel: der bestimmte Ort, wenn ihn ein Eintrag der Liste erlauben würde (server, port), sonst None."""
    def __init__(self, grund, ziel=None):
        super().__init__(grund)
        self.grund, self.ziel = grund, ziel


@dataclass(frozen=True)
class Ergebnis:
    ok: bool
    fehlerklasse: str | None = None


@dataclass(frozen=True)
class Ziel:
    host: str
    port: int
    frei: bool                       # eigener Server (nur aus der Liste), kein fester Host des Dienstes
    schema: str = "https"            # https | http | smtps (Mail mit ssl oder starttls) | smtp
    ungeprueft: bool = False         # der Eintrag der Liste verzichtet auf die Prüfung des Zertifikats

    @property
    def offen(self):
        return self.schema in ("http", "smtp")


def server_liste(text) -> list[str]:
    """'a.example.org, http://b.example.org:8080 ntfy' -> ['a.example.org:443', 'b.example.org:8080 ntfy']; Unlesbares fällt weg."""
    return [dienste.eintrag_text(*e) for e in map(dienste.eintrag, (text or "").split(",")) if e]


def _auf_liste(z, erlaubte, dienst):
    """(der Host steht für diesen Dienst auf der Liste, die Einträge davon mit genau diesem Port)."""
    host = [e for e in map(dienste.eintrag, erlaubte) if e and transport.host_form(e.host) == z.host and e.dienst in (None, dienst)]
    return bool(host), [e for e in host if e.port == z.port]


def _form(adresse) -> tuple[str, bool]:
    """(Schema der Adresse, ob sie einen Port nennt); wirft bei verbotenen Zeichen, fremdem Schema und jedem nicht ausdrücklich erlaubten Parameter."""
    if not isinstance(adresse, str) or not 0 < len(adresse) <= 2000 or not adresse.isascii() \
            or any(c in adresse for c in " \\,#") or any(ord(c) < 32 or ord(c) == 127 for c in adresse + unquote(adresse)):
        raise ZielNichtErlaubt("form")
    m = _ADRESSE.fullmatch(adresse)
    if not m:
        raise ZielNichtErlaubt("form")
    schema, rest, abfrage = m.group(1).lower(), m.group(2), m.group(3)
    s = dienste.SCHEMATA.get(schema)
    if s is None:
        raise ZielNichtErlaubt("schema")
    gesehen = set()
    for teil in abfrage.split("&") if abfrage else ():
        name, gleich, wert = teil.partition("=")
        if not gleich or name.lower() in gesehen or any(c in teil for c in "?;"):
            raise ZielNichtErlaubt("parameter")
        gesehen.add(name.lower())
        if s.kopfzeilen and _KOPFZEILE.fullmatch(name) and name[1:].lower() not in _KOPF_NIE:
            continue
        if name not in s.parameter or not re.fullmatch(s.parameter[name], unquote(wert)):
            raise ZielNichtErlaubt("parameter")
    return schema, bool(re.search(r":\d{1,5}$", rest.split("/")[0]))


def ziel(adresse) -> tuple[str, Ziel]:
    """(schema, Ziel): wohin Apprise mit dieser Adresse sendet, ohne Netz."""
    schema, port_genannt = _form(adresse)
    with geheim.log_senke():
        orte = transport.probelauf(adresse)
    if len(orte) != 1:                               # nicht angenommen, mehrere Empfänger oder nicht sicher bestimmbar
        raise ZielNichtErlaubt("form")
    ort = next(iter(orte))
    fest = ort.schema == "https" and ort.port == 443 and ort.host in dienste.SCHEMATA[schema].feste_hosts
    if fest and port_genannt:                        # Apprise überginge ihn still
        raise ZielNichtErlaubt("port")
    return schema, Ziel(ort.host, ort.port, not fest, ort.schema)


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _nicht_oeffentlich(ip) -> bool:
    if ip.version == 6:                              # eingebettete IPv4: gilt sie als nicht öffentlich, gilt es für beide
        v4 = ip.ipv4_mapped or ip.sixtofour or (ipaddress.ip_address(int(ip) & 0xFFFFFFFF) if ip in _NAT64 else None)
        if v4 is not None:
            return _nicht_oeffentlich(v4)
    return (ip.is_loopback or ip.is_link_local or ip.is_private or ip.is_multicast or ip.is_reserved or ip.is_unspecified
            or not ip.is_global)


def pruefen(adresse, erlaubte_server, aufloesen=socket.getaddrinfo, dienst="apprise", verwalter=False) -> Ziel:
    """Wirft ZielNichtErlaubt(grund) oder gibt das geprüfte Ziel. Freie Server, die nicht auf der Liste stehen, werden
    ohne jede Anfrage (auch ohne DNS) abgelehnt. aufloesen=None: ohne Auflösung (trockener Lauf, nichts geht hinaus)."""
    schema, z = ziel(adresse)
    if schema not in dienste.DIENSTE[dienst].schemata:
        raise ZielNichtErlaubt("schema")
    if z.frei and dienst == "apprise" and not verwalter:
        raise ZielNichtErlaubt("verwalter")
    drauf, eintraege = _auf_liste(z, erlaubte_server or (), dienst)
    if z.frei and not eintraege:
        raise ZielNichtErlaubt("port" if drauf else "server", z)
    if z.offen and not any(e.ohne_tls for e in eintraege):
        raise ZielNichtErlaubt("tls", z)
    if z.frei and any(e.ungeprueft for e in eintraege):
        z = replace(z, ungeprueft=True)
    if aufloesen is None:
        return z
    try:
        adressen = {a[4][0] for a in aufloesen(z.host, z.port, 0, socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise ZielNichtErlaubt("aufloesen") from None
    if not adressen:
        raise ZielNichtErlaubt("aufloesen")
    for a in adressen:
        try:
            ip = ipaddress.ip_address(a.split("%")[0])
        except ValueError:
            raise ZielNichtErlaubt("adresse") from None
        if ip.is_unspecified or ip.is_multicast:
            raise ZielNichtErlaubt("adresse")
        if _nicht_oeffentlich(ip) and not eintraege:
            raise ZielNichtErlaubt("adresse")
        if z.offen and not _nicht_oeffentlich(ip):
            raise ZielNichtErlaubt("tls_netz")
    return z


class Bote:
    """Versand an genau eine geprüfte Adresse. trocken=True sendet nie (Proben), Ergebnis ok mit fehlerklasse 'trocken'.
    erlaubte: Funktion ohne Argumente, die die aktuelle Liste erlaubter eigener Server gibt. liste_unlesbar: True, wenn sie
    gerade nicht zu lesen ist; dann heißt eine Ablehnung wegen der Liste ListeUnlesbar statt ZielNichtErlaubt."""

    def __init__(self, trocken=False, erlaubte=lambda: (), aufloesen=socket.getaddrinfo, liste_unlesbar=lambda: False):
        self.trocken, self.erlaubte, self.aufloesen, self.liste_unlesbar = trocken, erlaubte, aufloesen, liste_unlesbar

    def senden(self, adresse, titel, text, dienst="apprise", verwalter=False) -> Ergebnis:
        try:
            z = pruefen(adresse, self.erlaubte(), None if self.trocken else self.aufloesen, dienst, verwalter)
        except ZielNichtErlaubt as e:
            if e.grund in LISTE and self.liste_unlesbar():
                return Ergebnis(False, "ListeUnlesbar")
            return Ergebnis(False, "NichtErreichbar" if e.grund == "aufloesen" else "ZielNichtErlaubt")
        if self.trocken:
            return Ergebnis(True, "trocken")
        with geheim.log_senke() as senke:
            ok, lauf = transport.senden(adresse, transport.Ort(z.schema, z.host, z.port), titel, text, z.ungeprueft)
        return Ergebnis(True, None) if ok else Ergebnis(False, lauf.fehlerklasse(senke.fehlerklasse))

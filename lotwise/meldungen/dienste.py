"""Dienste der Meldewege: Formulare, Bau der Apprise-Adresse, erlaubte Schemata, Hosts und Ports.

Zwei Arten von Zielen (Schutz vor Anfragen ins eigene Netz):
- fester Host (Pushover, Telegram, Discord, Slack, ntfy.sh): jedes Konto darf sie eintragen; die Adresse enthält nur
  Schlüssel, keinen Server und keinen Port.
- frei wählbarer Server (eigenes ntfy oder Gotify, Mail, Matrix, Signal-REST, JSON- oder Formular-Webhook): nur Server der
  Liste „erlaubte eigene Server“ (Verwalter in der App und LOTWISE_MELDUNG_SERVER). Ein Eintrag erlaubt genau einen Port,
  auf Wunsch nur für einen Dienst („nas.example.org:8080 ntfy“). Gewöhnliche Konten nur über die Formulare, die Pfad und
  Methode vorgeben; eine freie Adresse auf einen eigenen Server (auch jeden Webhook) legt nur ein Verwalter an.
Angenommen werden nur die Schemata und Parameter aus SCHEMATA; alles andere lehnt bote.pruefen ab.
Sichtbare Texte (Beschriftung, Hilfe) stehen in der Oberfläche (texte.js), hier nur Feldnamen."""
import ipaddress
import re
from dataclasses import dataclass, field
from typing import NamedTuple
from urllib.parse import quote

from lotwise.kern.buchen import Ungueltig


@dataclass(frozen=True)
class Schema:
    """Ein angenommenes Schema. parameter: erlaubte Parameter der Adresse mit der Form ihres Werts (nach dem Entschlüsseln
    der %-Zeichen); jeder andere Parameter wird abgelehnt. kopfzeilen: +Name=Wert ist erlaubt (nur Webhooks)."""
    feste_hosts: tuple = ()          # Hosts des Dienstes (https, Port 443); jeder andere Host ist ein eigener Server
    parameter: dict = field(default_factory=dict)
    kopfzeilen: bool = False


_WORT, _MAIL = r"[A-Za-z0-9_-]{1,40}", r"[^@\s,;<>\"]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
_NTFY = {"token": r"[!-~]{1,500}", "priority": _WORT}
_MAILTO = {"smtp": r"\[?[A-Za-z0-9.:-]{1,253}\]?", "from": _MAIL, "to": _MAIL, "mode": "ssl|starttls"}
_HOOK = {"method": "GET|POST|PUT|PATCH"}

# Was Lotwise überhaupt annimmt. Wohin eine Adresse wirklich geht, sagt Apprise selbst (transport.probelauf); die festen Hosts
# hier heißen nur: dorthin darf jedes Konto. Parameter für Ziel (to, mode bei ntfy), Weiterleitung (redirect), Zeitgrenzen
# (rto, cto), Zertifikate (verify), Dateien und Anhänge (attach, pgppub, template), Wiederholung (retry, wait) und Erfolg
# trotz Fehler (optional) stehen auf keiner Liste. smtp und mode bei Mail braucht das Formular.
SCHEMATA = {
    "pover": Schema(("api.pushover.net",), parameter={"priority": _WORT, "sound": _WORT}),
    "tgram": Schema(("api.telegram.org",), parameter={"silent": "yes|no", "thread": r"\d{1,20}"}),
    "discord": Schema(("discord.com",), parameter={"thread": r"\d{1,30}"}),
    "slack": Schema(("hooks.slack.com", "slack.com")),
    "ntfy": Schema(("ntfy.sh",), _NTFY), "ntfys": Schema(("ntfy.sh",), _NTFY),
    "gotify": Schema((), {"priority": _WORT}), "gotifys": Schema((), {"priority": _WORT}),
    "json": Schema((), _HOOK, True), "jsons": Schema((), _HOOK, True),
    "form": Schema((), _HOOK, True), "forms": Schema((), _HOOK, True),
    "matrix": Schema(()), "matrixs": Schema(()),
    "signal": Schema(()), "signals": Schema(()),
    "mailto": Schema((), _MAILTO), "mailtos": Schema((), _MAILTO),
}


@dataclass(frozen=True)
class Feld:
    name: str
    pflicht: bool = True
    geheim: bool = False
    art: str = "text"                # text | server (host[:port], frei) | mail


@dataclass(frozen=True)
class Dienst:
    felder: tuple
    frei: bool = False               # True: Server frei wählbar (nur aus der Liste erlaubter Server)
    schemata: tuple = field(default=())


DIENSTE = {
    "pushover": Dienst((Feld("nutzer", geheim=True), Feld("token", geheim=True)), schemata=("pover",)),
    "ntfy": Dienst((Feld("thema", geheim=True), Feld("server", pflicht=False, art="server"), Feld("token", pflicht=False, geheim=True)),
                   schemata=("ntfy", "ntfys")),
    "gotify": Dienst((Feld("server", art="server"), Feld("token", geheim=True)), frei=True, schemata=("gotify", "gotifys")),
    "telegram": Dienst((Feld("bot_token", geheim=True), Feld("chat_id")), schemata=("tgram",)),
    "mail": Dienst((Feld("server", art="server"), Feld("benutzer"), Feld("passwort", geheim=True), Feld("von", art="mail"),
                    Feld("an", art="mail")), frei=True, schemata=("mailtos",)),
    "apprise": Dienst((Feld("adresse", geheim=True),), frei=True, schemata=tuple(SCHEMATA)),
}
EIGENE = ("ntfy", "gotify", "mail", "apprise")      # Dienste, die einen eigenen Server haben können
_ZEICHEN = re.compile(r"[\x00-\x1f\x7f]")      # Werte gehen kodiert (quote) oder nach eigener Prüfung in die Adresse
_SERVER = re.compile(r"(?:(https?)://)?(\[[0-9a-fA-F:.]+\]|[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?)(?::(\d{1,5}))?/?")


def liste():
    """Für GET /api/meldungen: je Dienst die Felder (ohne Texte)."""
    return [{"dienst": d, "frei": x.frei, "felder": [{"name": f.name, "pflicht": f.pflicht, "geheim": f.geheim, "art": f.art}
                                                    for f in x.felder]} for d, x in DIENSTE.items()]


def server_teilen(text):
    """'https://ntfy.example.org:8443' -> ('https', 'ntfy.example.org', 8443); None, wenn es kein Server ist."""
    m = _SERVER.fullmatch((text or "").strip())
    if not m:
        return None
    port = int(m.group(3)) if m.group(3) else None
    if port is not None and not 0 < port < 65536:
        return None
    return m.group(1), m.group(2).strip("[]").lower(), port


def _host_gueltig(host):
    """Keine Zahl, die nur manche als Adresse lesen (2130706433, 0177.0.0.1, 0x7f000001)."""
    if not re.fullmatch(r"(0x[0-9a-f]*|\d+)(\.(0x[0-9a-f]*|\d+))*", host) and ":" not in host:
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


OHNE_TLS, UNGEPRUEFT = "ohne-tls", "zertifikat-ungeprueft"      # Angaben eines Eintrags; ohne sie gilt beides nicht


class Eintrag(NamedTuple):
    host: str
    port: int
    dienst: str | None = None
    ohne_tls: bool = False           # unverschlüsselt senden, nur an Adressen im eigenen Netz (bote.pruefen)
    ungeprueft: bool = False         # jedes Zertifikat gilt, z. B. ein selbst signiertes


def eintrag(text) -> Eintrag | None:
    """Eintrag der Liste erlaubter Server: 'Name', 'Name:Port', dahinter auf Wunsch der Dienst und die Angaben ohne-tls und
    zertifikat-ungeprueft; auch eine eingefügte Adresse mit http:// oder https:// (der Pfad zählt nicht; http:// allein
    erlaubt noch nichts ohne TLS). None, wenn es kein Eintrag ist. Ohne Port: 443, mit http:// 80."""
    teile = (text or "").split()
    woerter = [w.lower() for w in teile[1:]]
    angaben = [w for w in woerter if w in (OHNE_TLS, UNGEPRUEFT)]
    fuer = [w for w in woerter if w not in angaben]
    if not teile or len(set(angaben)) != len(angaben) or len(fuer) > 1 or any(w not in EIGENE for w in fuer):
        return None
    server = re.sub(r"^(https?://[^/?#]+)[/?#].*$", r"\1", teile[0], flags=re.IGNORECASE)
    t = server_teilen(re.sub(r"^https?://", lambda m: m[0].lower(), server, flags=re.IGNORECASE))
    if not t or not _host_gueltig(t[1]):
        return None
    return Eintrag(t[1], t[2] or (80 if t[0] == "http" else 443), fuer[0] if fuer else None, OHNE_TLS in angaben, UNGEPRUEFT in angaben)


def eintrag_text(host, port, dienst=None, ohne_tls=False, ungeprueft=False):
    return " ".join([_host_port(host, port), *([dienst] if dienst else []), *([OHNE_TLS] if ohne_tls else []),
                     *([UNGEPRUEFT] if ungeprueft else [])])


def _wert(felder, name, pflicht=True):
    w = felder.get(name)
    w = "" if w is None else str(w).strip()
    if pflicht and not w:
        raise Ungueltig("Pflichtfeld fehlt.", felder={name: "fehlt"})
    if _ZEICHEN.search(w) or len(w) > 500 or any("\ud800" <= z <= "\udfff" for z in w):
        raise Ungueltig("Ungültige Zeichen.", felder={name: "ungueltig"})
    return w


def _q(text):
    return quote(text, safe="")


def _host_port(host, port):
    h = f"[{host}]" if ":" in host else host
    return f"{h}:{port}" if port else h


def adresse_bauen(dienst, felder) -> str:
    """Apprise-Adresse aus den Feldern eines Formulars; Ungueltig mit Feldnamen bei fehlenden oder kaputten Werten.
    Geprüft wird das Ziel danach mit bote.pruefen."""
    if dienst not in DIENSTE:
        raise Ungueltig("Unbekannter Dienst.", felder={"dienst": "ungueltig"})
    felder = felder if isinstance(felder, dict) else {}
    if dienst == "pushover":
        return f"pover://{_q(_wert(felder, 'nutzer'))}@{_q(_wert(felder, 'token'))}"
    if dienst == "telegram":
        chat = _wert(felder, "chat_id")
        if not re.fullmatch(r"-?\d{1,20}|@[A-Za-z0-9_]{3,64}", chat):
            raise Ungueltig("Chat-ID ungültig.", felder={"chat_id": "ungueltig"})
        return f"tgram://{_q(_wert(felder, 'bot_token'))}/{_q(chat)}"
    if dienst == "ntfy":
        thema, token, server = _wert(felder, "thema"), _wert(felder, "token", False), _wert(felder, "server", False)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", thema):
            raise Ungueltig("Thema ungültig.", felder={"thema": "ungueltig"})
        zusatz = f"?token={_q(token)}" if token else ""
        if not server:
            return f"ntfys://{thema}{zusatz}"
        teile = server_teilen(server)
        if not teile:
            raise Ungueltig("Server ungültig.", felder={"server": "ungueltig"})
        schema, host, port = teile
        return f"{'ntfy' if schema == 'http' else 'ntfys'}://{_host_port(host, port)}/{thema}{zusatz}"
    if dienst == "gotify":
        teile = server_teilen(_wert(felder, "server"))
        if not teile:
            raise Ungueltig("Server ungültig.", felder={"server": "ungueltig"})
        schema, host, port = teile
        return f"{'gotify' if schema == 'http' else 'gotifys'}://{_host_port(host, port)}/{_q(_wert(felder, 'token'))}"
    if dienst == "mail":
        teile = server_teilen(_wert(felder, "server"))
        if not teile or teile[0]:
            raise Ungueltig("Server ungültig.", felder={"server": "ungueltig"})
        _, host, port = teile
        von, an = _wert(felder, "von"), _wert(felder, "an")
        for name, w in (("von", von), ("an", an)):
            if not re.fullmatch(r"[^@\s,;]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", w):
                raise Ungueltig("Mailadresse ungültig.", felder={name: "ungueltig"})
        port = port or 587
        modus = "&mode=ssl" if port == 465 else ""
        return (f"mailtos://{_q(_wert(felder, 'benutzer'))}:{_q(_wert(felder, 'passwort'))}@{_host_port(host, port)}"
                f"?smtp={_q(host)}&from={_q(von)}&to={_q(an)}{modus}")
    return _wert(felder, "adresse")      # apprise: freie Adresse, nur Schemata der Liste (bote.pruefen)

"""Start: `python -m lotwise`. Konfiguration nur aus der Umgebung (web/app.py); fehlt Nötiges, Exit 1.
`python -m lotwise konto …` reicht an lotwise.konten.befehl(argumente) weiter, `sicherung` an betrieb.sicherung,
`wiederherstellen [<Konto>|alle|anmeldung <Stand>]` an betrieb.wiederherstellen,
`neu-lesen --grund <Text> [--probe]` an einlesen.annahme.befehl, `pruefen --db <datei>`
an lotwise.pruefen. Beim Start hängt sich der Zeitplan (betrieb.zeitplan) an den Lebenslauf der App.
Ein Worker, kein Zugriffslog (Pfade enthalten ISIN und IDs), kein Server-Kopf, keine Proxy-Kopfzeilen.
Start-Meldungen nennen den NAMEN einer falschen Einstellung, nie ihren Wert. Ausgabe immer UTF-8, umask 077.
Fristen: der Kopf einer Anfrage muss KOPF_FRIST Sekunden nach Verbindungsaufbau bzw. nach Beginn der nächsten Anfrage
vollständig sein (hier im Protokoll; uvicorn kennt dafür keine Einstellung, auch nicht mit httptools), Fristen für den Körper
setzt web/schutz.py. Zwei Server auf demselben Datenpfad gibt es nicht (betrieb/sperre.py). Verbindungen höchstens bis zur halben Dateigrenze; Fehler beim Annehmen höchstens einmal je Minute im
Log. Uploads liegen in <LOTWISE_PFAD>/zwischenablage (beim Start geleert). Davor gehört ein Reverse Proxy (docs/anmeldung.md)."""
import errno
import logging
import os
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

KOPF_FRIST = 10             # Sekunden, bis der Kopf einer Anfrage vollständig ist
GRENZE_VERBINDUNGEN = 1000


def grenze_verbindungen(dateien=None):
    """Höchstens die halbe Dateigrenze des Prozesses (Datenbanken, Belege, Zeitplan brauchen auch welche)."""
    if dateien is None:
        try:
            import resource
            dateien = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
        except (ImportError, ValueError, OSError):   # Windows
            dateien = 2 * GRENZE_VERBINDUNGEN
    if dateien <= 0:                                 # RLIM_INFINITY
        return GRENZE_VERBINDUNGEN
    return max(16, min(GRENZE_VERBINDUNGEN, dateien // 2))


class Protokoll(H11Protocol):
    """h11 mit Frist für den Kopf: läuft ab Verbindungsaufbau und ab dem ersten Byte jeder weiteren Anfrage, endet, sobald
    uvicorn eine vollständige Anfrage erkannt hat (neuer cycle)."""
    def connection_made(self, transport):
        super().connection_made(transport)
        self._kopf = None
        self._kopf_starten()

    def _kopf_starten(self):
        self._kopf_beenden()
        self._kopf = self.loop.call_later(KOPF_FRIST, self._kopf_abgelaufen)

    def _kopf_beenden(self):
        if self._kopf is not None:
            self._kopf.cancel()
            self._kopf = None

    def _kopf_abgelaufen(self):
        self._kopf = None
        if not self.transport.is_closing():
            self.transport.close()

    def data_received(self, data):
        if self._kopf is None and self.cycle is not None and self.cycle.response_complete:
            self._kopf_starten()                     # nächste Anfrage auf derselben Verbindung beginnt
        vorher = self.cycle
        super().data_received(data)
        if self.cycle is not None and self.cycle is not vorher:
            self._kopf_beenden()

    def connection_lost(self, exc):
        self._kopf_beenden()
        super().connection_lost(exc)


class Drossel(logging.Filter):
    """Dieselbe Meldung eines Loggers höchstens einmal je Minute (z. B. „accept“ bei erschöpfter Dateigrenze);
    mit `nur` nur für diese Meldungen, alle anderen gehen durch."""
    def __init__(self, uhr=time.monotonic, abstand=60, nur=None):
        super().__init__()
        self.uhr, self.abstand, self.nur, self.zuletzt = uhr, abstand, nur, {}

    def filter(self, r):
        if self.nur is not None and r.msg not in self.nur:
            return True
        schluessel, jetzt = (r.name, str(r.msg)[:80]), self.uhr()
        if jetzt - self.zuletzt.get(schluessel, -self.abstand - 1) < self.abstand:
            return False
        self.zuletzt[schluessel] = jetzt
        return True


def zwischenablage(pfad):
    """Eigener Ordner für Uploads und andere Zwischendateien auf dem Datenträger statt in /tmp (0700, beim Start geleert;
    die Sicherung nimmt nur die Datenbanken)."""
    ordner = Path(pfad) / "zwischenablage"
    shutil.rmtree(ordner, ignore_errors=True)
    ordner.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(ordner, 0o700)
    os.environ["TMPDIR"] = str(ordner)
    tempfile.tempdir = str(ordner)
    return ordner


def server(konfig) -> uvicorn.Server:
    from lotwise.web.app import erstellen
    return uvicorn.Server(uvicorn.Config(
        erstellen(konfig), host=konfig.host, port=konfig.port, workers=1, log_config=None, access_log=False, http=Protokoll,
        server_header=False, proxy_headers=False, timeout_keep_alive=5, limit_concurrency=grenze_verbindungen(),
        lifespan="on"))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    for strom in (sys.stdout, sys.stderr):
        if hasattr(strom, "reconfigure"):
            strom.reconfigure(encoding="utf-8", errors="backslashreplace")
    os.umask(0o077)
    from lotwise.betrieb import protokoll
    from lotwise.web.app import Konfiguration, StartFehler
    protokoll.einrichten()
    for name, nur in (("asyncio", None), ("uvicorn.error", ("Exceeded concurrency limit.",))):
        lg = logging.getLogger(name)
        if not any(isinstance(f, Drossel) for f in lg.filters):
            lg.addFilter(Drossel(nur=nur))
    log = logging.getLogger("lotwise")
    if argv[:1] == ["konto"]:
        from lotwise import konten
        return konten.befehl(argv[1:])
    if argv[:1] == ["sicherung"]:
        from lotwise.betrieb import sicherung
        return sicherung.befehl(argv[1:])
    if argv[:1] == ["wiederherstellen"]:
        from lotwise.betrieb import wiederherstellen
        return wiederherstellen.befehl(argv[1:])
    if argv[:1] == ["neu-lesen"]:
        from lotwise.einlesen import annahme
        return annahme.befehl(argv[1:])
    if argv[:1] == ["pruefen"]:
        from lotwise import pruefen
        return pruefen.befehl(argv[1:])
    try:
        konfig = Konfiguration.aus_umgebung()
    except StartFehler as e:
        log.error("start abgebrochen grund=%s", e)   # Text aus unserem Code, ohne Werte
        return 1
    try:
        konfig.pfad.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        pass
    if not os.access(konfig.pfad, os.R_OK | os.W_OK | os.X_OK):
        log.error("start abgebrochen grund=Datenpfad nicht beschreibbar; der Container laeuft als Nutzer 10001: "
                  "den Ordner dieser Nummer geben (chown 10001:10001), ein benanntes Volume nehmen oder LOTWISE_UID und LOTWISE_GID setzen")
        return 1
    from lotwise.betrieb import sperre
    try:
        with sperre.nehmen(konfig.pfad):             # vor allem, was schreibt; frei erst, wenn der Server zu Ende ist
            return _betreiben(konfig, log)
    except sperre.Belegt:
        log.error("start abgebrochen grund=In diesem Datenpfad laeuft schon ein Lotwise: zwei Container duerfen sich keinen "
                  "Datenpfad teilen; den anderen zuerst stoppen")
        return 1


def port_belegt(host, port) -> bool:
    """Vor dem Start gefragt: uvicorn meldet den belegten Port nur mit einem Text, den das Protokoll unterdrückt."""
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as s:
        if os.name != "nt":            # wie uvicorn: ein eben beendeter Server hält den Port nicht auf (unter Windows hieße es: teilen)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError as e:
            return e.errno in (errno.EADDRINUSE, errno.EACCES, getattr(errno, "WSAEADDRINUSE", None))
    return False


def _betreiben(konfig, log):
    from lotwise.web.app import StartFehler
    if port_belegt(konfig.host, konfig.port):
        log.error("start abgebrochen grund=Port %d ist schon belegt; das andere Programm beenden oder einen anderen Port waehlen "
                  "(LOTWISE_PORT, beim Musterdepot --port)", konfig.port)
        return 1
    zwischenablage(konfig.pfad)
    if konfig.entwicklung:
        log.warning("entwicklung anmeldung=musternutzer")
    from lotwise.betrieb import zeitplan
    from lotwise.lesen import sperren
    sperren.melden()
    try:
        s = server(konfig)
    except StartFehler as e:
        log.error("start abgebrochen grund=%s", e)
        return 1
    try:
        zeitplan.anbinden(s.config.app)
    except ValueError as e:   # Name der falschen Einstellung, kein Wert
        log.error("start abgebrochen grund=Einstellung %s ungueltig", e)
        return 1
    s.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

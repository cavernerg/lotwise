"""Startet die App lokal auf 127.0.0.1 mit dem ERFUNDENEN Musterdepot in einer Wegwerf-Datenbank (Oberfläche, Tests).

    uv run python tools/muster_server.py [--port 8765] [--leer]

Im Entwicklungsmodus ist jeder Aufruf von 127.0.0.1 der Musternutzer (nur an 127.0.0.1, Daten im Temp-Ordner); schreibende
Aufrufe brauchen weiter Origin = http://127.0.0.1:<port>. Die Hilfen unten benutzen auch die Tests: zwei Konten
(NUTZER: Musterdepot und ein leeres zweites), angemeldet über die Test-Kopfzeile X-Test-Nutzer (nur hier, nie im Betrieb)."""
import argparse
import atexit
import itertools
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
if str(WURZEL) not in sys.path:
    sys.path.insert(0, str(WURZEL))

from lotwise import db  # noqa: E402

NUTZER = ("muster", "zweit")   # muster = Musterdepot des Entwicklungsschalters, zweit = leeres Depot
FRIST_S = 60                   # Start und Ende eines Servers
_VORLAGE = {}


BLOCK = 250
_BESETZT = []                  # je Block ein offener Anschluss, der ihn bis zum Ende des Prozesses besetzt


def _ports():
    """Ports nur für diesen Prozess: Er besetzt den ersten Port eines Blocks, solange er lebt, und vergibt die übrigen reihum. So nimmt weder
    ein anderer Arbeiter noch ein zweiter Testlauf nebenan den Port zwischen der Frage und dem Start des Servers weg. Die Blöcke liegen
    unter dem Bereich, aus dem Windows (ab 49152) und Linux (ab 32768) ausgehende Verbindungen bedienen, etwa die des Browsers."""
    for anfang in range(32000 - BLOCK, 11000 - 1, -BLOCK):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", anfang))
        except OSError:                              # besetzt oder von Windows gesperrt
            s.close()
            continue
        _BESETZT.append(s)
        return itertools.cycle(range(anfang + 1, anfang + BLOCK))
    raise RuntimeError("kein freier Block von Ports")


_PORTS = None


def freier_port():
    global _PORTS
    _PORTS = _PORTS or _ports()
    for port in itertools.islice(_PORTS, BLOCK):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:                          # belegt oder von Windows gesperrt
                continue
        return port
    raise RuntimeError("kein freier Port")


def muster_datei(ziel: Path, muster=True):
    """Datenbank nach ziel: Musterdepot (einmal je Prozess gebaut, dann kopiert) oder leeres Depot."""
    ziel.parent.mkdir(parents=True, exist_ok=True)
    if muster not in _VORLAGE:
        from tests.muster import depot as m
        vorlage = Path(tempfile.mkdtemp(prefix="lotwise-vorlage-")) / "depot.sqlite"
        atexit.register(shutil.rmtree, vorlage.parent, ignore_errors=True)
        con = m.bauen(vorlage) if muster else m.leere_db(vorlage, m.DEPOT)
        if muster:
            con.execute("INSERT INTO einstellung VALUES ('muster', 'true')")
        con.close()
        _VORLAGE[muster] = vorlage
    shutil.copyfile(_VORLAGE[muster], ziel)
    return ziel


def umgebung(ordner, *, muster=True, port=None, entwicklung=False, basis_url=None):
    """Wegwerf-Ordner mit nutzer/muster (Musterdepot oder leer) und nutzer/zweit (leer); gibt die Umgebungsvariablen."""
    ordner = Path(ordner)
    muster_datei(ordner / "nutzer" / "muster" / "depot.sqlite", muster)
    muster_datei(ordner / "nutzer" / "zweit" / "depot.sqlite", False)
    port = port or freier_port()
    return {"LOTWISE_PFAD": str(ordner), "LOTWISE_BASIS_URL": basis_url or f"http://127.0.0.1:{port}", "LOTWISE_HOST": "127.0.0.1",
            "LOTWISE_PORT": str(port), "LOTWISE_ENTWICKLUNG": "1" if entwicklung else "0", "LOTWISE_VERSION": "test"}


def datenbank(env, nutzer="muster"):
    return Path(env["LOTWISE_PFAD"]) / "nutzer" / nutzer / "depot.sqlite"


def anmeldung_ueber_kopfzeile(app):
    """Ersatz für die Kontenverwaltung in Tests: X-Test-Nutzer: <id aus NUTZER> meldet an. Gibt die App zurück."""
    from lotwise.web.schutz import Nutzer
    wurzel = app.state.konfig.pfad / "nutzer"

    def nutzer_aus_anfrage(anfrage):
        i = anfrage.headers.get("x-test-nutzer")
        return Nutzer(i, i, i == "muster", wurzel / i) if i in NUTZER else None
    app.state.nutzer_aus_anfrage = nutzer_aus_anfrage
    return app


def app(env):
    from lotwise.web.app import Konfiguration, erstellen
    return anmeldung_ueber_kopfzeile(erstellen(Konfiguration.aus_umgebung(env)))


def kopfzeilen(env, schreibend=True, nutzer="muster"):
    """Angemeldet als nutzer, dazu Origin wie aus der Oberfläche."""
    k = {"X-Test-Nutzer": nutzer}
    if schreibend:
        k["Origin"] = env["LOTWISE_BASIS_URL"]
    return k


@contextmanager
def im_faden(s):
    """Ein uvicorn-Server im Hintergrund-Thread, bis er antwortet; am Ende ist er wirklich zu Ende. Die Fristen sind weit, weil ein
    ausgelasteter Rechner beides verlangsamt."""
    t = threading.Thread(target=s.run, daemon=True)
    t.start()
    ende = time.monotonic() + FRIST_S
    while not s.started:
        if time.monotonic() > ende or not t.is_alive():
            raise RuntimeError("Server startet nicht")
        time.sleep(0.02)
    try:
        yield s
    finally:
        s.should_exit = True
        t.join(FRIST_S)
    if t.is_alive():                                 # sonst liefe er neben allen folgenden Tests weiter
        raise RuntimeError("Server endet nicht")


@contextmanager
def laufender_server(env, huelle=None):
    """uvicorn im Hintergrund-Thread, wie im Betrieb über lotwise.__main__; gibt die Basis-URL. huelle(app): legt etwas um die App (Tests)."""
    from lotwise.__main__ import server
    from lotwise.web.app import Konfiguration
    s = server(Konfiguration.aus_umgebung(env))
    anmeldung_ueber_kopfzeile(s.config.app)
    if huelle:
        s.config.app = huelle(s.config.app)
    with im_faden(s):
        yield f"http://127.0.0.1:{env['LOTWISE_PORT']}"


def main():
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--port", type=int, default=8765)
    a.add_argument("--leer", action="store_true", help="leeres Depot statt Musterdepot")
    args = a.parse_args()
    ordner = Path(tempfile.mkdtemp(prefix="lotwise-muster-"))
    env = umgebung(ordner, muster=not args.leer, port=args.port, entwicklung=True)
    os.environ.update(env)
    from lotwise.__main__ import main as starten
    print(f"Musterdepot (erfunden): http://127.0.0.1:{args.port}/  Daten: {ordner}", flush=True)
    try:
        return starten()
    finally:
        shutil.rmtree(ordner, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

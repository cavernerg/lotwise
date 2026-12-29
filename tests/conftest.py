import asyncio
import contextlib
import os
import re
import socket
import sys
from pathlib import Path

import pytest

_verbinden = socket.socket.connect
# gelesen, bevor ein Test die Umgebung leert
FEHLERFOTOS = Path(os.environ.get("LOTWISE_FOTOS") or Path(__file__).parent / "oberflaeche" / "fotos") / "fehler"


def pytest_configure(config):
    config.addinivalue_line("markers", "messung: misst Zeit; läuft nie neben anderen Tests desselben Laufs (tools/pruefen.py)")
    if sys.platform == "win32":
        # Wie im Betrieb (Linux) mit der Selector-Schleife: die Proactor-Schleife von Windows endet nicht mehr, wenn ein Browser
        # seine Verbindung abreißt (_call_connection_lost bricht in shutdown() ab, Server.wait_closed wartet dann für immer).
        import uvicorn.loops.asyncio
        uvicorn.loops.asyncio.asyncio_loop_factory = lambda use_subprocess=False: asyncio.SelectorEventLoop


def pytest_xdist_auto_num_workers(config):
    """-n auto: gut ein Drittel der Kerne, denn zu jedem Browsertest rechnen Chrome, der Server und das Lesen der PDFs mit.
    Gemessen auf 22 Kernen neben anderer Last: 8 Arbeiter sind schneller als 13, und nichts läuft in eine Zeitgrenze."""
    return int(os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS") or max(2, (os.cpu_count() or 2) * 4 // 10))


def _je_datei(t):
    """Teilt sich der Test teure Vorbereitungen mit anderen seiner Datei?"""
    return any(d[-1].scope in ("module", "class") for d in t._fixtureinfo.name2fixturedefs.values() if d)


def teil(gruppen, k, n):
    """Welche Tests gehören in den k-ten von n gleich großen Teilen? gruppen: je Test seine Gruppe oder None. Eine Gruppe bleibt ganz;
    die großen zuerst, dann füllen die einzelnen Tests reihum auf, damit auch Nachbarn einer Datei auf alle Teile kommen."""
    zusammen = {}
    for i, g in enumerate(gruppen):
        zusammen.setdefault(i if g is None else g, []).append(i)
    lasten, mein = [0] * n, []
    for tests in sorted(zusammen.values(), key=len, reverse=True):
        wo = lasten.index(min(lasten))
        lasten[wo] += len(tests)
        if wo == k - 1:
            mein += tests
    return sorted(mein)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """TESTTEIL=2/8 lässt nur den zweiten von acht Teilen laufen, gezählt nach der Auswahl mit -m und -k: So verteilt der Ablauf auf GitHub die
    Tests auf mehrere Rechner."""
    _verteilen(config, items)
    ergebnis = yield
    angabe = os.environ.get("TESTTEIL")
    if angabe:
        m = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", angabe)
        if not m or int(m[1]) > int(m[2]):
            raise pytest.UsageError(f"TESTTEIL={angabe}: erwartet wird etwa 2/8")
        mein = set(teil([str(t.path) if _je_datei(t) else None for t in items], int(m[1]), int(m[2])))
        config.hook.pytest_deselected(items=[t for i, t in enumerate(items) if i not in mein])
        items[:] = [t for i, t in enumerate(items) if i in mein]
    return ergebnis


def _verteilen(config, items):
    """Paralleler Lauf (-n): je Test ein freier Arbeiter; nur was sich teure Vorbereitungen je Datei teilt, bleibt beisammen, und
    alles, was misst, läuft nacheinander. Tests mit langer Frist zuerst: am Ende wartet sonst alles auf einen einzigen."""
    if not hasattr(config, "workerinput"):
        return
    for t in items:
        if t.get_closest_marker("messung"):
            t.add_marker(pytest.mark.xdist_group("messung"))
        elif _je_datei(t):
            t.add_marker(pytest.mark.xdist_group(t.nodeid.split("::")[0]))
    items.sort(key=lambda t: -max((m.args[0] for m in t.iter_markers("frist") if m.args[0] >= 900), default=0))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """Scheitert ein Test mit Browser, liegt danach ein Foto jeder noch offenen Seite in FEHLERFOTOS."""
    bericht = yield
    browser = getattr(item, "funcargs", {}).get("browser")
    if browser and bericht.failed and bericht.when == "call":
        name = re.sub(r"[^\w.-]+", "-", item.path.name + "-" + item.name)[:150]
        with contextlib.suppress(Exception):                        # ein abgestürzter Browser verdeckt den eigentlichen Fehler nicht
            FEHLERFOTOS.mkdir(parents=True, exist_ok=True)
            for n, seite in enumerate((s for k in browser.contexts for s in k.pages), 1):
                seite.screenshot(path=str(FEHLERFOTOS / f"{name}-{n}.png"), timeout=10_000)
    return bericht


@pytest.fixture(autouse=True)
def kein_netz(monkeypatch):
    """Im Test nur localhost: alles andere scheitert sofort."""
    def sperre_dns():
        raise OSError("Netz im Test gesperrt")

    def sperre(self, adresse):
        if self.family in (socket.AF_INET, socket.AF_INET6) and adresse[0] not in ("127.0.0.1", "::1", "localhost"):
            raise OSError("Netz im Test gesperrt")
        return _verbinden(self, adresse)
    monkeypatch.setattr(socket.socket, "connect", sperre)
    monkeypatch.setattr("lotwise.betrieb.version._aufloesen", lambda *a: sperre_dns())    # auch die Frage nach dem Namen geht nicht hinaus


@pytest.fixture
def nur_fragen(monkeypatch):
    """Lotwise legt kein Papier selbst an: für Tests, deren Thema die Frage nach einem unbekannten Papier und ihre Antworten sind."""
    from lotwise.einlesen import papier_selbst
    monkeypatch.setattr(papier_selbst, "anlegen", lambda *a, **k: None)

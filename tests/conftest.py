import asyncio
import os
import socket
import sys

import pytest

_verbinden = socket.socket.connect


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


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Paralleler Lauf (-n): je Test ein freier Arbeiter; nur was sich teure Vorbereitungen je Datei teilt, bleibt beisammen, und
    alles, was misst, läuft nacheinander. Tests mit langer Frist zuerst: am Ende wartet sonst alles auf einen einzigen."""
    if not hasattr(config, "workerinput"):
        return
    for t in items:
        if t.get_closest_marker("messung"):
            t.add_marker(pytest.mark.xdist_group("messung"))
        elif any(d[-1].scope in ("module", "class") for d in t._fixtureinfo.name2fixturedefs.values() if d):
            t.add_marker(pytest.mark.xdist_group(t.nodeid.split("::")[0]))
    items.sort(key=lambda t: -max((m.args[0] for m in t.iter_markers("frist") if m.args[0] >= 900), default=0))


@pytest.fixture(autouse=True)
def kein_netz(monkeypatch):
    """Im Test nur localhost: alles andere scheitert sofort."""
    def sperre(self, adresse):
        if self.family in (socket.AF_INET, socket.AF_INET6) and adresse[0] not in ("127.0.0.1", "::1", "localhost"):
            raise OSError("Netz im Test gesperrt")
        return _verbinden(self, adresse)
    monkeypatch.setattr(socket.socket, "connect", sperre)


@pytest.fixture
def nur_fragen(monkeypatch):
    """Lotwise legt kein Papier selbst an: für Tests, deren Thema die Frage nach einem unbekannten Papier und ihre Antworten sind."""
    from lotwise.einlesen import papier_selbst
    monkeypatch.setattr(papier_selbst, "anlegen", lambda *a, **k: None)

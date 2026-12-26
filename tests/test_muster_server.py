"""Der Server der Tests endet sofort und ganz, und Arbeiter eines parallelen Laufs kommen sich nicht in die Quere."""
import errno
import os
import socket
import subprocess
import sys
import time

import pytest

import muster_server as ms


@pytest.mark.messung
def test_server_endet_auch_wenn_der_browser_die_verbindung_abreisst(tmp_path, monkeypatch):
    """Unter Windows scheitert shutdown() an einer Verbindung, die Chrome abgerissen hat (WinError 10054). Der Server blieb dann
    für immer stehen, der Test wartete zehn Sekunden, und die Leiche lief neben allen folgenden Tests weiter."""
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)

    def abgerissen(self, wie):
        raise ConnectionResetError(errno.ECONNRESET, "abgerissen")
    with ms.laufender_server(env):
        with socket.create_connection(("127.0.0.1", int(env["LOTWISE_PORT"]))) as s:
            s.sendall(b"GET /gesund HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            assert s.recv(100).startswith(b"HTTP/1.1")
            monkeypatch.setattr(socket.socket, "shutdown", abgerissen)
            beginn = time.monotonic()
    assert time.monotonic() - beginn < 8


def test_zwei_laeufe_nebeneinander_teilen_keinen_port():
    """Zwei Testläufe zugleich, je mit einem Arbeiter gw0: Solange beide leben, bekommt keiner einen Port des anderen. Sonst nimmt der
    eine den Port, nach dem der andere eben gefragt hat, bevor dessen Server startet."""
    frage = "import sys; sys.path[:0] = ['.', 'tools']; import muster_server as m; print(*{m.freier_port() for _ in range(300)}, flush=True); input()"
    laeufe = [subprocess.Popen([sys.executable, "-c", frage], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=ms.WURZEL,
                               env={**os.environ, "PYTEST_XDIST_WORKER": "gw0"}) for _ in range(2)]
    try:
        a, b = (set(x.stdout.readline().split()) for x in laeufe)
    finally:
        for x in laeufe:
            x.communicate("\n", timeout=60)
    assert len(a) >= 100 and len(b) >= 100 and not a & b


def test_jeder_block_hat_eigene_ports(monkeypatch):
    """Jeder Block ist besetzt, solange sein Prozess lebt; der nächste nimmt einen anderen."""
    monkeypatch.setattr(ms, "_BESETZT", besetzt := [])
    bloecke = [{p for p, _ in zip(ms._ports(), range(1000))} for _ in range(3)]
    for s in besetzt:
        s.close()
    assert [len(b) for b in bloecke] == [ms.BLOCK - 1] * 3 and len(set().union(*bloecke)) == 3 * (ms.BLOCK - 1)
    assert max(set().union(*bloecke)) < 32768                   # ab dort vergeben Linux und Windows Ports an ausgehende Verbindungen

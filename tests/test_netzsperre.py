import socket

import pytest


def test_fremde_adresse_gesperrt():
    with pytest.raises(OSError, match="gesperrt"):
        socket.create_connection(("192.0.2.1", 80), timeout=1)


def test_localhost_erlaubt():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        socket.create_connection(server.getsockname(), timeout=1).close()

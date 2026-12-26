"""Bauhilfen für die Tests des KI-Zugangs: App mit zwei echten Konten (1 erika mit Musterdepot, 2 max leer), Zugangsschlüssel und
ein Aufrufer, der wie ein KI-Programm über HTTP spricht (ohne Netz, im Prozess)."""
import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import konten
from lotwise.ki import zugang
from lotwise.web.app import Konfiguration, erstellen

BASIS = "https://lotwise.muster.test"
PW, PW2 = "erika-passwort-1", "max-passwort-123"
KOPF = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}


def bauen(ordner, monkeypatch, muster=(True, False), **umwelt):
    """Fertige App; `muster` je Konto True (Musterdepot), False (leer) oder eine Funktion, die die Datei baut."""
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))
    for name in [n for n in os.environ if n.startswith("LOTWISE_")]:
        monkeypatch.delenv(name)
    ordner = Path(ordner) / "daten"
    ordner.mkdir()
    k = konten.Konten(ordner, konten.Einstellungen())
    for name, pw, m in zip(("erika", "max"), (PW, PW2), muster):
        i = k.anlegen(name, pw, verwalter=name == "erika")
        datei = k.nutzer_ordner(i) / "depot.sqlite"
        m(datei) if callable(m) else ms.muster_datei(datei, m)
        zugang.einstellen(k, i, erlaubt=True)
    return erstellen(Konfiguration.aus_umgebung({"LOTWISE_PFAD": str(ordner), "LOTWISE_BASIS_URL": BASIS, "LOTWISE_HOST": "127.0.0.1",
                                                 "LOTWISE_PORT": "8000", "LOTWISE_VERSION": "test", **umwelt}))


def schluessel(app, recht="lesen", betraege="sichtbar", konto=1, name="Rechner", ohne_rueckweg=None):
    """ohne_rueckweg: Vorgabe der Tests ist „darf auch das“, sobald der Schlüssel schreiben darf; ab Werk ist es aus."""
    darf = recht == "schreiben" if ohne_rueckweg is None else ohne_rueckweg
    return zugang.anlegen(app.state.konten, konto, name, recht, betraege, ohne_rueckweg=darf)[1]


class Ki:
    """Ein KI-Programm mit einem Schlüssel."""
    def __init__(self, client, klartext):
        self.c, self.kopf, self.klartext = client, {**KOPF, "Authorization": f"Bearer {klartext}"}, klartext

    def post(self, methode, params=None, **kopf):
        return self.c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": methode, "params": params or {}}, headers={**self.kopf, **kopf})

    def anfrage(self, methode, params=None):
        r = self.post(methode, params)
        assert r.status_code == 200, (r.status_code, r.text)
        return r.json()["result"]

    def werkzeuge(self):
        return {w["name"]: w for w in self.anfrage("tools/list")["tools"]}

    def roh(self, name, **werte):
        """(Fehler?, Text der Antwort)"""
        r = self.anfrage("tools/call", {"name": name, "arguments": werte})
        assert len(r["content"]) == 1 and "structuredContent" not in r
        return bool(r.get("isError")), r["content"][0]["text"]

    def __call__(self, name, **werte):
        fehler, text = self.roh(name, **werte)
        assert not fehler, text
        return json.loads(text)

    def fehler(self, name, **werte):
        fehler, text = self.roh(name, **werte)
        assert fehler, text
        return json.loads(text)["fehler"]


@contextmanager
def ki(app, *args, **kw):
    with TestClient(app, base_url=BASIS) as c:
        yield Ki(c, schluessel(app, *args, **kw))


@contextmanager
def laufend(ordner, monkeypatch, vorher=lambda app: None, **umwelt):
    """Dieselbe App als echter Server auf 127.0.0.1, freier Port: (Adresse, App)."""
    from lotwise.__main__ import server
    port = ms.freier_port()
    basis = f"http://127.0.0.1:{port}"
    vorher(bauen(ordner, monkeypatch))
    s = server(Konfiguration.aus_umgebung({"LOTWISE_PFAD": str(Path(ordner) / "daten"), "LOTWISE_BASIS_URL": basis, "LOTWISE_HOST": "127.0.0.1",
                                           "LOTWISE_PORT": str(port), "LOTWISE_VERSION": "test", **umwelt}))
    t = threading.Thread(target=s.run, daemon=True)
    t.start()
    ende = time.monotonic() + 15
    while not s.started:
        assert time.monotonic() < ende and t.is_alive()
        time.sleep(0.02)
    try:
        yield basis, s.config.app
    finally:
        s.should_exit = True
        t.join(10)

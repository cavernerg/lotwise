"""Herzschlag: wahlweise an eine beliebige URL, Text ohne Werte; ohne Einstellung passiert nichts."""
import datetime as dt
import http.server
import re
import threading
import urllib.parse

import pytest

from lotwise.betrieb import herzschlag

JETZT = dt.datetime(2026, 12, 17, 12, 0).timestamp()


def _zustand(**mehr):
    z = {"gestartet": JETZT - 100 * 3600, "kurse": JETZT - 13 * 3600, "sicherung": JETZT - 12 * 3600, "sicherung_ok": True,
         "eingang_ok": True, "schreibbar": True}
    return z | mehr


def test_gesund_meldet_up_mit_uhrzeiten():
    s, t = herzschlag.bewerten(_zustand(), JETZT, 10 * 2**30)
    assert s == "up" and re.fullmatch(r"Kurse \d\d:\d\d, Sicherung \d\d:\d\d", t)


@pytest.mark.parametrize("aenderung,wort", [
    ({"kurse": JETZT - 31 * 3600}, "Kurse fehlen seit 31 h"),
    ({"sicherung": JETZT - 27 * 3600}, "Sicherung fehlt seit 27 h"),
    ({"sicherung_ok": False}, "Sicherung fehlgeschlagen"),
    ({"schreibbar": False}, "Datenpfad nicht schreibbar"),
    ({"eingang_ok": False}, "Eingang nicht lesbar"),
])
def test_down_gruende(aenderung, wort):
    s, t = herzschlag.bewerten(_zustand(**aenderung), JETZT, 10 * 2**30)
    assert s == "down" and wort in t


def test_wenig_platz_ist_down():
    s, t = herzschlag.bewerten(_zustand(), JETZT, 400 * 2**20)
    assert s == "down" and "Speicher knapp" in t


def test_frischer_start_hat_schonfrist_alter_nicht():
    neu = _zustand(gestartet=JETZT - 3600, kurse=None, sicherung=None)
    assert herzschlag.bewerten(neu, JETZT, 10 * 2**30)[0] == "up"
    alt = _zustand(gestartet=JETZT - 40 * 3600, kurse=None, sicherung=None)
    s, t = herzschlag.bewerten(alt, JETZT, 10 * 2**30)
    assert s == "down" and "Kurse" in t and "Sicherung" in t


def test_text_nur_aus_festen_woertern_und_zahlen():
    for z in (_zustand(), _zustand(kurse=JETZT - 40 * 3600, sicherung_ok=False, eingang_ok=False, schreibbar=False)):
        assert re.fullmatch(r"[A-Za-z ,:0-9äöü]+", herzschlag.bewerten(z, JETZT, 1)[1])


@pytest.fixture
def server():
    anfragen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            anfragen.append(self.path)
            if self.path.startswith("/um"):
                self.send_response(302)
                self.send_header("Location", "/woanders")
                return self.end_headers()
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", anfragen
    s.shutdown()


def test_ohne_einstellung_passiert_nichts(server):
    basis, anfragen = server
    assert herzschlag.senden_wenn_eingestellt({}, "up", "x") is False
    assert herzschlag.senden_wenn_eingestellt({"LOTWISE_HERZSCHLAG_URL_DATEI": "/gibt/es/nicht"}, "up", "x") is False
    assert anfragen == []


def test_sendet_an_beliebige_url_und_behaelt_die_adresse(server, tmp_path):
    basis, anfragen = server
    datei = tmp_path / "url"
    datei.write_text(f"{basis}/api/push/GEHEIMTOKEN?x=1\n")
    assert herzschlag.senden_wenn_eingestellt({"LOTWISE_HERZSCHLAG_URL_DATEI": str(datei)}, "down", "Sicherung fehlt seit 27 h") is True
    pfad, _, q = anfragen[0].partition("?")
    assert pfad == "/api/push/GEHEIMTOKEN"
    assert urllib.parse.parse_qs(q, keep_blank_values=True) == {"x": ["1"], "status": ["down"], "msg": ["Sicherung fehlt seit 27 h"], "ping": [""]}


def test_folgt_keiner_weiterleitung(server, tmp_path):
    basis, anfragen = server
    datei = tmp_path / "url"
    datei.write_text(basis + "/um", encoding="utf-8")
    assert herzschlag.senden_wenn_eingestellt({"LOTWISE_HERZSCHLAG_URL_DATEI": str(datei)}, "up", "gut") is False
    assert len(anfragen) == 1 and anfragen[0].startswith("/um?")


def test_fehler_wird_ohne_adresse_geloggt(tmp_path, caplog):
    datei = tmp_path / "url"
    datei.write_text("http://127.0.0.1:9/api/push/GEHEIMTOKEN")
    with caplog.at_level("INFO"):
        assert herzschlag.senden_wenn_eingestellt({"LOTWISE_HERZSCHLAG_URL_DATEI": str(datei)}, "up", "x") is False
    assert "GEHEIMTOKEN" not in caplog.text and "127.0.0.1" not in caplog.text and "klasse=" in caplog.text


@pytest.mark.parametrize("inhalt", ["ftp://x/y", "file:///etc/passwd", "kein url", ""])
def test_nur_http_und_https(tmp_path, inhalt):
    datei = tmp_path / "url"
    datei.write_text(inhalt)
    assert herzschlag.url({"LOTWISE_HERZSCHLAG_URL_DATEI": str(datei)}) is None

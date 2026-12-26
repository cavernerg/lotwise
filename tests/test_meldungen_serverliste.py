"""Liste der erlaubten eigenen Server: eigene Datei, getrennt vom Lebenszeichen; geschrieben nur bei einer Änderung, unter
einer Sperre, mit der vorigen Fassung daneben. Eine unlesbare Liste wird nie überschrieben, Sendungen an eigene Server
warten bis zur Klärung. Bote ohne Netz (Transport ersetzt), DNS als Attrappe, alle Hosts erfunden."""
import json
import logging
import socket
import threading

import pytest

import muster_server as ms
from lotwise.betrieb import sicherung
from lotwise.meldungen import db as mdb, melder, serverliste, transport
from lotwise.web.schutz import Nutzer

SERVER = "nas.example.org:8080 gotify ohne-tls"
MITTAG = 1797505200.0                            # 2026-12-17 12:00 Ortszeit


class Uhr:
    t = MITTAG

    def __call__(self):
        return self.t


@pytest.fixture
def lage(tmp_path, monkeypatch):
    app = ms.app(ms.umgebung(tmp_path))
    n = Nutzer("muster", "muster", True, app.state.konfig.pfad / "nutzer" / "muster")
    uhr, hinaus = Uhr(), []

    class Lauf:
        def fehlerklasse(self, k):
            return k
    monkeypatch.setattr(transport, "senden", lambda adresse, ort, titel, text, ungeprueft=False: (hinaus.append(ort.host), (True, Lauf()))[1])

    def neu():
        return melder.Melder(app, env={}, jetzt=uhr, nutzer_liste=lambda: [n], gesperrt=lambda: set(), warten=lambda *a: 0,
                             aufloesen=lambda h, p, *a: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", p))])
    return app.state.konfig.pfad, n, uhr, hinaus, neu


def _q(n, sql, *a):
    con = mdb.oeffnen(n)
    try:
        return [tuple(r) for r in con.execute(sql, a)]
    finally:
        con.close()


def _sendung(m, n):
    """Ein Gotify-Meldeweg auf den eigenen Server und eine fällige Sendung."""
    con = mdb.oeffnen(n)
    s = m.schluessel()

    def fn(c):
        wid = melder.weg_anlegen(c, n.id, s, "gotify", "gotify://nas.example.org:8080/erfunden", "NAS", "hinweis", m.jetzt_text())
        rid = c.execute("INSERT INTO regel(art, gruppe, angelegt) VALUES ('kurslauf_fehler', 'daten', ?)", (m.jetzt_text(),)).lastrowid
        aid = mdb.anlass(c, rid, "probe:1", {}, m.jetzt_text())
        c.execute("INSERT INTO zustellung(ausgang_id, weg_id) VALUES (?, ?)", (aid, wid))
    mdb.schreibe(con, fn)
    con.close()


def test_liste_in_eigener_datei_lebenszeichen_getrennt(lage):
    pfad, n, uhr, hinaus, neu = lage
    m = neu()
    m.lauf()
    assert not (pfad / "meldungen-server.json").exists()          # nur bei einer Änderung geschrieben
    m.setze_server([SERVER])
    m.lauf()
    assert json.loads((pfad / "meldungen-server.json").read_text(encoding="utf-8")) == {"server": [SERVER]}
    assert json.loads((pfad / "meldungen.json").read_text(encoding="utf-8")) == {"zuletzt": uhr.t}
    assert neu().server_der_app() == [SERVER]


def test_vorige_fassung_bleibt_daneben(lage):
    pfad, n, uhr, hinaus, neu = lage
    m = neu()
    m.setze_server(["a.example.org:443"])
    m.setze_server(["b.example.org:443"])
    m.setze_server(["b.example.org:443"])                         # keine Änderung: die Kopie bleibt die vorige Fassung
    assert json.loads((pfad / "meldungen-server.json.vorher").read_text(encoding="utf-8")) == {"server": ["a.example.org:443"]}
    assert not list(pfad.glob("*.tmp"))


@pytest.mark.parametrize("inhalt", [b"", b"{\"server\": [\"nas.exa", b"[]", b"{\"server\": \"nas\"}", b"\xff\xfe\x00"])
def test_unlesbare_liste_nie_ueberschrieben_sendung_wartet_und_geht_nach_der_klaerung(lage, caplog, inhalt):
    pfad, n, uhr, hinaus, neu = lage
    m = neu()
    m.setze_server([SERVER])
    _sendung(m, n)
    gut = (pfad / "meldungen-server.json").read_bytes()
    (pfad / "meldungen-server.json").write_bytes(inhalt)
    m = neu()                                                     # auch nach einem Neustart
    uhr.t += 600
    with caplog.at_level(logging.INFO, logger="lotwise.meldungen"):
        for _ in range(8):
            m.lauf()
            assert m.senden_lauf() == "ok"
            uhr.t += 4 * 3600
    assert (pfad / "meldungen-server.json").read_bytes() == inhalt
    with pytest.raises(serverliste.ListeUnlesbar):
        m.setze_server(["b.example.org:443"])
    assert (pfad / "meldungen-server.json").read_bytes() == inhalt and m.liste_unlesbar()
    assert not hinaus and m.erlaubte_server() == []
    assert _q(n, "SELECT zustand, versuche FROM sendung") == [("wartet", 0)]
    assert _q(n, "SELECT fehler_folge, fehler_seit, gestoert_seit FROM meldeweg") == [(0, None, None)]
    zeilen = [r.getMessage() for r in caplog.records if "serverliste" in r.getMessage()]
    assert len(zeilen) == 1 and "nas" not in zeilen[0] and caplog.records[0].levelno == logging.ERROR
    (pfad / "meldungen-server.json").write_bytes(gut)             # wiederhergestellt: gilt ohne Neustart
    uhr.t = MITTAG + 5 * 86400
    m.senden_lauf()
    assert hinaus == ["nas.example.org"] and _q(n, "SELECT zustand, versuche FROM sendung") == [("gesendet", 1)]
    assert not m.liste_unlesbar()


def test_gleichzeitiges_aendern_und_lebenszeichen(lage):
    pfad, n, uhr, hinaus, neu = lage
    m = neu()
    fehler = []

    def lauf(fn):
        try:
            for i in range(12):
                fn(i)
        except Exception as e:
            fehler.append(e)
    faeden = [threading.Thread(target=lauf, args=(lambda i, k=k: m.server_erlauben(f"s{k}-{i}.example.org:443"),)) for k in range(4)]
    faeden.append(threading.Thread(target=lauf, args=(lambda i: m.lauf(),)))
    for f in faeden:
        f.start()
    for f in faeden:
        f.join()
    assert not fehler and len(m.server_der_app()) == 48          # kein Eintrag ging verloren


def test_sicherung_nimmt_die_liste_mit_eine_kaputte_verdraengt_keine_gute(lage):
    pfad, n, uhr, hinaus, neu = lage
    neu().setze_server([SERVER])
    ordner = pfad / "sicherung" / "meldungen-server"
    e = next(x for x in sicherung.sichern(pfad) if x["ziel"] == "meldungen-server")
    assert e["ergebnis"] == "ok" and e["tabellen"] == {"server": 1}
    kopien = list(ordner.rglob("meldungen-server-*.json"))
    assert sorted(k.parent.name for k in kopien) == ["monatlich", "taeglich"]
    (pfad / "meldungen-server.json").write_bytes(b"kaputt")
    e = next(x for x in sicherung.sichern(pfad) if x["ziel"] == "meldungen-server")
    assert e["ergebnis"] == "fehler"
    assert all(json.loads(k.read_text(encoding="utf-8")) == {"server": [SERVER]} for k in kopien)
    assert not list(ordner.rglob("*.tmp"))

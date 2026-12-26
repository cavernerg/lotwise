"""Leser haben Vorrang: der Nachlauf wartender Belege im Hintergrund wartet vor dem nächsten Abschnitt, solange Lese-Anfragen
DESSELBEN Kontos laufen; nur zwischen zwei Abschnitten, also ohne Sperre und Transaktion, je Abschnitt höchstens
vorrang.HOECHSTENS_S und je Lauf höchstens vorrang.GESAMT_S. Wege, die die Schreibsperre halten (Anfragen, Sammelweg), warten
nie. Geprüft wird die Reihenfolge, nicht Millisekunden."""
import threading

import pytest

from lotwise import vorrang
from lotwise.einlesen import annahme


@pytest.fixture
def protokoll(monkeypatch):
    """Abschnitte über drei Dokumente, je einer: die Fakes zeichnen auf, wann ein Abschnitt läuft."""
    log, runde = [], {"n": 0}

    def warten_auf(con, nur):
        runde["n"] += 1
        return [1, 2, 3] if runde["n"] == 1 else []

    def abschnitt(con, teil, rest=None, **_):
        log.append(("abschnitt", tuple(teil)))
        return {}
    monkeypatch.setattr(annahme, "_warten_auf", warten_auf)
    monkeypatch.setattr(annahme, "_abschnitt", abschnitt)
    monkeypatch.setattr(annahme, "PAUSE_S", 0)
    return log


def _nichts():
    import contextlib
    return contextlib.nullcontext()


def test_zaehler_je_konto():
    assert vorrang.laufend("a") == 0
    with vorrang.leser("a"):
        with vorrang.leser("a"), vorrang.leser("b"):
            assert (vorrang.laufend("a"), vorrang.laufend("b")) == (2, 1)
        assert (vorrang.laufend("a"), vorrang.laufend("b")) == (1, 0)
    assert vorrang.laufend("a") == 0


def test_abschnitt_wartet_bis_der_leser_desselben_kontos_fertig_ist(protokoll, monkeypatch):
    monkeypatch.setattr(vorrang, "HOECHSTENS_S", 60)          # endet sicher durch den Leser, nicht durch die Grenze
    monkeypatch.setattr(vorrang, "GESAMT_S", 60)
    drin, raus = threading.Event(), threading.Event()

    def lesen():
        with vorrang.leser("a"):
            drin.set()
            raus.wait(10)
            protokoll.append(("leser_fertig",))
    t = threading.Thread(target=lesen)
    t.start()
    drin.wait(10)
    lauf = threading.Thread(target=lambda: annahme._abschnitte(None, None, 1, _nichts, None, {}, konto="a"))
    lauf.start()
    raus.set()
    lauf.join(30)
    t.join(10)
    assert protokoll[0] == ("leser_fertig",)
    assert [x[1] for x in protokoll[1:]] == [(1,), (2,), (3,)]


def test_leser_eines_anderen_kontos_verzoegert_nichts(protokoll, monkeypatch):
    gewartet = []
    echt = vorrang.warten
    monkeypatch.setattr(vorrang, "warten", lambda konto, rest=None: gewartet.append(echt(konto, rest)) or gewartet[-1])
    monkeypatch.setattr(vorrang, "HOECHSTENS_S", 60)
    with vorrang.leser("a"):                                    # liest die ganze Zeit, aber in Konto a
        annahme._abschnitte(None, None, 1, _nichts, None, {}, konto="b")
    assert len(protokoll) == 3 and gewartet == [0.0, 0.0, 0.0]


def test_gesamtwartezeit_je_lauf_begrenzt(protokoll, monkeypatch):
    monkeypatch.setattr(vorrang, "HOECHSTENS_S", 60)
    monkeypatch.setattr(vorrang, "GESAMT_S", 0.05)
    gewartet = []
    echt = vorrang.warten
    monkeypatch.setattr(vorrang, "warten", lambda konto, rest=None: gewartet.append(rest) or echt(konto, rest))
    with vorrang.leser("a"):                                    # Dauerleser: ohne Gesamtgrenze dreimal je 60 s
        annahme._abschnitte(None, None, 1, _nichts, None, {}, konto="a")
    assert len(protokoll) == 3
    assert gewartet[0] == pytest.approx(0.05) and all(r is not None and r <= 0.05 for r in gewartet)


def test_unter_der_sperre_wartet_niemand(protokoll, monkeypatch):
    """Ohne Konto (Aufruf aus einer Anfrage, die die Schreibsperre hält) und im Sammelweg: kein Warten auf Leser."""
    from lotwise.einlesen import antworten, pruefliste, sammelweg
    gefragt = []
    monkeypatch.setattr(vorrang, "warten", lambda *a, **k: gefragt.append(a) or 0.0)
    with vorrang.leser("a"):
        annahme._abschnitte(None, None, 1, _nichts, None, {})
        monkeypatch.setattr(sammelweg, "liste", lambda con: [])
        monkeypatch.setattr(sammelweg.db, "datenstand", lambda con: 1)
        monkeypatch.setattr(pruefliste, "zeile", lambda con, pid: {"status": "offen"})
        monkeypatch.setattr(pruefliste, "als_api", lambda con, r: {"vorschlaege": [{"einklick": True, "antwort": "x", "werte": None}]})
        monkeypatch.setattr(antworten, "antworten", lambda *a, **k: {"buchungen": []})
        sammelweg.buchen(None, [1, 2])
    assert gefragt == [] and len(protokoll) == 3


def test_nachlauf_und_zeitplan_nennen_ihr_konto(monkeypatch):
    from lotwise.web import nachlauf
    gesehen = []
    monkeypatch.setattr(annahme, "wartende", lambda c, **k: gesehen.append(k.get("konto")))
    monkeypatch.setattr(nachlauf, "oeffne", lambda app, n: type("C", (), {"close": lambda self: None})())
    n = type("N", (), {"id": "konto-x"})()
    app = type("A", (), {"state": type("S", (), {})()})()
    nachlauf.anstossen(app, n, warten=True)
    assert gesehen == ["konto-x"]


def test_lesend_zaehlt_die_anfrage_beim_konto():
    from lotwise.web import app as web
    gesehen = []

    class Anfrage:
        class app:
            pass
    web_oeffne, web_nutzer = web.oeffne, web.nutzer
    try:
        web.oeffne = lambda a, n: type("C", (), {"close": lambda self: None})()
        web.nutzer = lambda r: type("N", (), {"id": "konto-l"})()
        g = web.lesend(Anfrage())
        next(g)
        gesehen.append(vorrang.laufend("konto-l"))
        with pytest.raises(StopIteration):
            next(g)
        gesehen.append(vorrang.laufend("konto-l"))
    finally:
        web.oeffne, web.nutzer = web_oeffne, web_nutzer
    assert gesehen == [1, 0]


def test_pruefliste_zaehlt_als_leser_auch_im_lese_abschnitt_und_beim_waechter(tmp_path, monkeypatch):
    """GET /api/pruefliste und /api/pruefliste/sicher rechnen im Lese-Abschnitt (lotwise/lesestand.py) und fragen die eigene
    Wächter-Verbindung des Kontos (PRAGMA data_version): beides läuft innerhalb von `lesend`, das Konto zählt die ganze Zeit
    als Leser, danach nicht mehr; auch bei 304 und bei einem Fehler mitten im Rechnen."""
    from fastapi.testclient import TestClient

    import muster_server as ms
    from lotwise.einlesen import pruefliste
    from lotwise.web import routen_pruefliste as rp
    env = ms.umgebung(tmp_path, basis_url="https://depot.muster.test")
    gesehen = []
    marke, als_api = rp._marke, pruefliste.als_api
    monkeypatch.setattr(rp, "_marke", lambda request, n: gesehen.append(("waechter", dict(vorrang._n))) or marke(request, n))

    def zaehlend(con, r):
        gesehen.append(("abschnitt", dict(vorrang._n), getattr(con, "lesestand", None) is not None))
        return als_api(con, r)
    monkeypatch.setattr(pruefliste, "als_api", zaehlend)
    with TestClient(ms.app(env), base_url="https://depot.muster.test", headers=ms.kopfzeilen(env)) as c:
        con = __import__("lotwise.db", fromlist=["db"]).oeffnen(ms.datenbank(env))
        n = con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
        con.close()
        r = c.get("/api/pruefliste")
        assert r.status_code == 200 and vorrang._n == {}
        assert r.json()["anzahl"] == n and n > 0
        assert c.get("/api/pruefliste", headers={"If-None-Match": r.headers["etag"]}).status_code == 304
        assert c.get("/api/pruefliste/sicher").status_code == 200 and vorrang._n == {}
        monkeypatch.setattr(pruefliste, "als_api", lambda con, r: 1 / 0)
        monkeypatch.setattr(rp, "_marke", lambda request, n: None)      # ohne Zwischenstand: rechnet neu und scheitert
        assert c.get("/api/pruefliste").status_code == 500
        assert vorrang._n == {}
    konten = {k for _, z, *_ in gesehen for k in z}
    assert len(konten) == 1 and all(z == {next(iter(konten)): 1} for _, z, *_ in gesehen), gesehen
    assert [x for x in gesehen if x[0] == "abschnitt"] and all(x[2] for x in gesehen if x[0] == "abschnitt")
    assert sum(1 for x in gesehen if x[0] == "waechter") == 3

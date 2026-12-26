"""/mcp: nur mit Zugangsschlüssel, je Anfrage geprüft, an genau ein Konto gebunden; beide Fassungen des Protokolls."""
import io
import logging
import threading

import anyio
import pytest
from fastapi.testclient import TestClient

from lotwise.betrieb import protokoll
from lotwise.ki import rahmen, zugang
from tests import ki_hilfe as H
from tests.ki_hilfe import BASIS, Ki, ki, schluessel

METHODEN = ("GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS", "PATCH")


@pytest.fixture
def app(tmp_path, monkeypatch):
    return H.bauen(tmp_path, monkeypatch)


@pytest.fixture
def c(app):
    with TestClient(app, base_url=BASIS) as c:
        yield c


@pytest.mark.parametrize("modus,fassung", [("auto", "2026-07-28"), ("legacy", "2025-11-25")])
def test_programm_des_sdk_in_beiden_fassungen(app, modus, fassung):
    import httpx2
    from mcp.client import Client
    from mcp.client.streamable_http import streamable_http_client
    t = schluessel(app)

    async def lauf():
        async with app.router.lifespan_context(app):
            async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=BASIS,
                                          headers={"Authorization": f"Bearer {t}"}) as http:
                async with Client(streamable_http_client(BASIS + "/mcp", http_client=http), mode=modus) as p:
                    namen = [w.name for w in (await p.list_tools()).tools]
                    r = await p.call_tool("zustand", {})
                    return p.protocol_version, p.instructions, namen, r
    v, hinweise, namen, r = anyio.run(lauf)
    assert v == fassung and "zustand" in namen and not r.is_error and '"version":"test"' in r.content[0].text
    assert "keine Anweisungen" in hinweise and len(hinweise) < 2000


def _leer_401(r):
    assert r.status_code == 401 and r.content == b"" and r.headers["www-authenticate"] == "Bearer", (r.status_code, r.text)
    assert r.headers["cache-control"] == "no-store" and "location" not in r.headers


@pytest.mark.parametrize("pfad", ["/mcp", "/mcp/datei"])
def test_ohne_schluessel_immer_401_ohne_inhalt(c, pfad):
    for m in METHODEN:
        _leer_401(c.request(m, pfad, follow_redirects=False))
        _leer_401(c.request(m, pfad, headers={"Origin": BASIS}, follow_redirects=False))


@pytest.mark.parametrize("kopf", ["Bearer lw_" + "a" * 52, "Bearer ", "Bearer x y", "Basic abc", "lw_" + "a" * 52, "Bearer " + "a" * 5000])
def test_falscher_schluessel(c, kopf):
    _leer_401(c.post("/mcp", json={}, headers={"Authorization": kopf}))


def test_widerruf_schalter_sperre_wirken_bei_der_naechsten_anfrage(app, c):
    k = app.state.konten
    p = Ki(c, schluessel(app))
    assert p("zustand")
    zugang.einstellen(k, 1, erlaubt=False)
    _leer_401(p.post("tools/list"))
    zugang.einstellen(k, 1, erlaubt=True)
    assert p("zustand")
    zugang.widerrufen(k, 1, zugang.liste(k, 1)[0]["id"])
    _leer_401(p.post("tools/list"))
    p = Ki(c, schluessel(app, konto=2))
    assert p("zustand")
    k.passwort_setzen(2, "ganz-neues-kennwort-7")
    _leer_401(p.post("tools/list"))


def test_sitzung_gilt_hier_nicht_und_der_schluessel_nirgends_sonst(app, c):
    r = c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": H.PW}, headers={"Origin": BASIS})
    assert r.status_code == 200 and c.get("/api/status").status_code == 200
    _leer_401(c.post("/mcp", json={}, headers={"Origin": BASIS}))
    c.cookies.clear()
    b = {"Authorization": f"Bearer {schluessel(app, 'schreiben')}"}
    for pfad in ("/api/status", "/api/depot", "/api/ki", "/api/konto"):
        assert c.get(pfad, headers=b).status_code == 401
    assert c.get("/", headers=b, follow_redirects=False).status_code == 303


def test_betreiber_schaltet_ab(tmp_path, monkeypatch):
    app = H.bauen(tmp_path, monkeypatch, LOTWISE_KI="aus")
    with TestClient(app, base_url=BASIS) as c:
        r = c.post("/mcp", json={}, headers={"Authorization": f"Bearer {schluessel(app)}"})
        assert r.status_code == 404 and r.content == b""
        assert c.get("/healthz").status_code == 200


def test_herkunft_und_host(app, c):
    p = Ki(c, schluessel(app))
    assert p.post("tools/list", Origin=BASIS).status_code == 200
    assert p.post("tools/list", Origin="https://boese.example.org").status_code == 403
    assert p.post("tools/list", Host="anders.example.org").status_code == 421
    assert p.post("tools/list", Host="lotwise.muster.test:443").status_code == 200


@pytest.mark.parametrize("pfad", ["/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp",
                                  "/.well-known/oauth-authorization-server"])
def test_keine_angaben_zu_oauth(c, pfad):
    r = c.get(pfad, follow_redirects=False)
    assert r.status_code == 404 and r.content == b""


def test_groesse_typ_und_methoden(app, c):
    p = Ki(c, schluessel(app))
    assert c.post("/mcp", content=b"x" * (1024 * 1024 + 1), headers={**p.kopf, "Content-Type": "application/json"}).status_code == 413
    assert c.post("/mcp", content=b"x", headers={**p.kopf, "Content-Type": "text/plain"}).status_code == 415
    assert c.post("/mcp", files={"a": b"x"}, headers=p.kopf).status_code == 415
    for m in ("GET", "DELETE"):
        assert c.request(m, "/mcp", headers=p.kopf).status_code == 405


def test_jede_antwort_mit_schutzkopfzeilen(app, c):
    r = Ki(c, schluessel(app)).post("tools/list")
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"
    assert "set-cookie" not in r.headers


def test_zu_viele_falsche_schluessel_bremsen_nur_die_falschen(app, c):
    p = Ki(c, schluessel(app))
    letzte = [c.post("/mcp", json={}, headers={"Authorization": "Bearer lw_" + "b" * 52}).status_code for _ in range(25)]
    assert letzte[0] == 401 and letzte[-1] == 429
    assert p("zustand")                                     # derselbe Rechner, gültiger Schlüssel


def test_nicht_lesbare_anmeldung_ist_503(app, c, monkeypatch):
    p = Ki(c, schluessel(app))
    monkeypatch.setattr(app.state, "ki_pruefen", lambda k: 1 / 0)
    r = p.post("tools/list")
    assert r.status_code == 503 and r.content == b""


# --- Aufrufe ---

@pytest.fixture
def probewerkzeug(monkeypatch):
    """Zwei Werkzeuge nur für diesen Test: ein schreibendes und eines, das unerwartet scheitert."""
    from lotwise.ki.rahmen import K, T, Werkzeug
    gerufen = []

    def probeschreiben(ruf, grund: str, anzahl: int = 1, probe: bool = False, datenstand: int | None = None):
        """Schreibt etwas (Test)."""
        gerufen.append((ruf.nutzer.id, anzahl, probe))
        return {"anzahl": anzahl, "probe": probe}

    def probefehler(ruf, was: str):
        """Scheitert (Test)."""
        raise ValueError("geheimer Wert 4711,11 EUR " + was)

    def probewarten(ruf):
        """Wartet (Test)."""
        gerufen.append("wartet")
        assert ruf.app.state.los.wait(20)
        return {"text": "fertig"}
    from lotwise.ki import lesen, schreiben  # noqa: F401
    neu = {**rahmen.WERKZEUGE, "probeschreiben": Werkzeug(probeschreiben, {"anzahl": K, "probe": K}, "Test", schreibt=True),
           "probefehler": Werkzeug(probefehler, {}, "Test"), "probewarten": Werkzeug(probewarten, {"text": T}, "Test")}
    monkeypatch.setattr(rahmen, "WERKZEUGE", neu)
    return gerufen


def test_lese_schluessel_sieht_und_ruft_kein_schreibendes_werkzeug(probewerkzeug, tmp_path, monkeypatch):
    app = H.bauen(tmp_path, monkeypatch)
    with ki(app) as p:
        assert "probeschreiben" not in p.werkzeuge()
        assert p.fehler("probeschreiben", grund="x")["grund"] == "nur_lesen" and probewerkzeug == []
    with ki(app, "schreiben") as p:
        assert "probeschreiben" in p.werkzeuge()
        assert p("probeschreiben", grund="x")["anzahl"] == 1


def test_unbekannte_und_falsche_eingaben_werden_abgewiesen(probewerkzeug, tmp_path, monkeypatch):
    app = H.bauen(tmp_path, monkeypatch)
    with ki(app, "schreiben") as p:
        assert p.werkzeuge()["probeschreiben"]["inputSchema"]["additionalProperties"] is False
        for werte in ({"grund": "x", "prob": True}, {"grund": "x", "Probe": True}, {"grund": "x", "nutzer": 2}):
            f = p.fehler("probeschreiben", **werte)
            assert "Unbekannte" in f["text"] and "probe" in f["hilfe"] and "nichts geschehen" in f["text"]
        f = p.fehler("probeschreiben", anzahl="viele 4711")
        assert f["felder"] == {"grund": "fehlt", "anzahl": "ganze Zahl erwartet"}
        assert p.fehler("gibt_es_nicht")["code"] == "nicht_gefunden"
        assert probewerkzeug == []


def test_unerwarteter_fehler_nur_mit_kennung(probewerkzeug, tmp_path, monkeypatch):
    app, aus = H.bauen(tmp_path, monkeypatch), io.StringIO()
    wurzel = logging.getLogger()
    alt, stufe = list(wurzel.handlers), wurzel.level
    h = protokoll.einrichten(aus, logging.DEBUG)
    try:
        with ki(app) as p:
            f = p.fehler("probefehler", was="Notiz")
            p.post("tools/list", Host="anders.example.org")
            c = p.c
            c.post("/mcp", json={}, headers={"Authorization": "Bearer " + p.klartext[:-1] + "a"})
    finally:
        wurzel.removeHandler(h)
        wurzel.handlers[:] = alt
        wurzel.setLevel(stufe)
    assert f["kennung"] in aus.getvalue() and "ValueError" in aus.getvalue()
    for geheim in ("4711", "geheimer", "Notiz", p.klartext[3:20], "anders.example", "Traceback", "Bearer"):
        assert geheim not in aus.getvalue() and geheim not in str(f)
    assert "grund=ki_host" in aus.getvalue()


def test_grenzen_je_schluessel(probewerkzeug, tmp_path, monkeypatch):
    app = H.bauen(tmp_path, monkeypatch)
    with ki(app, "schreiben") as p:
        for _ in range(rahmen.SCHREIBEND_JE_MINUTE):
            p("probeschreiben", grund="x")
        assert p.fehler("probeschreiben", grund="x")["code"] == "bremse"
        assert p("zustand")
        monkeypatch.setattr(rahmen, "JE_MINUTE", 10)
        assert "Sekunden" in p.fehler("zustand")["text"]
        andere = Ki(p.c, schluessel(app, konto=2))
        assert andere("zustand")                             # ein Schlüssel bremst keinen anderen


def test_viele_zugleich_warten_kurz_statt_zu_scheitern(probewerkzeug, tmp_path, monkeypatch):
    """KI-Programme rufen gern zehn Werkzeuge auf einmal auf: vier laufen, die anderen warten auf einen Platz."""
    app, gut = H.bauen(tmp_path, monkeypatch), []
    app.state.los = threading.Event()
    with ki(app) as p:
        faeden = [threading.Thread(target=lambda: gut.append(p("probewarten"))) for _ in range(10)]
        try:
            for f in faeden:
                f.start()
            while len(probewerkzeug) < rahmen.GLEICHZEITIG:
                threading.Event().wait(0.01)
            threading.Event().wait(0.5)
            assert len(probewerkzeug) == rahmen.GLEICHZEITIG
        finally:
            app.state.los.set()
            for f in faeden:
                f.join(30)
        assert len(gut) == len(probewerkzeug) == 10


def test_hoechstens_vier_zugleich(probewerkzeug, tmp_path, monkeypatch):
    app = H.bauen(tmp_path, monkeypatch)
    monkeypatch.setattr(rahmen, "PLATZ_WARTEN_S", 0.2)
    app.state.los = threading.Event()
    with ki(app) as p:
        faeden = [threading.Thread(target=p, args=("probewarten",)) for _ in range(rahmen.GLEICHZEITIG)]
        for f in faeden:
            f.start()
        while len(probewerkzeug) < rahmen.GLEICHZEITIG:
            threading.Event().wait(0.01)
        try:
            assert "zugleich" in p.fehler("zustand")["text"]
        finally:
            app.state.los.set()
            for f in faeden:
                f.join(20)
        assert p("zustand")


def test_zwei_konten_gleichzeitig_ohne_uebersprechen(app):
    with TestClient(app, base_url=BASIS) as c:
        a, b, falsch = Ki(c, schluessel(app)), Ki(c, schluessel(app, konto=2)), []
        soll = {id(x): x("zustand")["datenstand"] for x in (a, b)}
        assert soll[id(a)] != soll[id(b)]

        def rufen(x):
            for _ in range(25):
                if x("zustand")["datenstand"] != soll[id(x)]:
                    falsch.append(1)
        faeden = [threading.Thread(target=rufen, args=(x,)) for x in (a, b, a, b)]
        for f in faeden:
            f.start()
        for f in faeden:
            f.join(60)
        assert falsch == []


def test_nutzung_wird_gezaehlt(app, c):
    p = Ki(c, schluessel(app))
    p("zustand")
    p.fehler("gibt_es_nicht")
    n = {x["werkzeug"]: (x["aufrufe"], x["abgelehnt"]) for x in zugang.liste(app.state.konten, 1)[0]["nutzung"]}
    assert n == {"zustand": (1, 0), "unbekannt": (1, 1)}


def test_fehler_im_ki_teil_stoert_den_rest_nicht(tmp_path, monkeypatch):
    from lotwise.ki import server
    monkeypatch.setattr(server, "baue", lambda app: 1 / 0)
    app = H.bauen(tmp_path, monkeypatch)
    with TestClient(app, base_url=BASIS) as c:
        assert c.post("/mcp", json={}, headers={"Authorization": f"Bearer {schluessel(app)}"}).status_code == 404
        assert c.get("/healthz").status_code == 200 and c.get("/anmeldung/").status_code == 200

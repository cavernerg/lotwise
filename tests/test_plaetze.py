"""Ein Konto stört die anderen nicht: Leseplätze je Konto, Speicher des Containers, abgebrochene Anfragen, gemerktes Scheitern.
Alle Dateien sind hier gebaut und erfunden."""
import asyncio
import collections
import contextlib
import io
import json
import re
import socket
import sys
import threading
import time
import tracemalloc
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import anyio
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import plaetze
from lotwise.ausgabe import depot_json
from lotwise.einlesen import annahme, datei_gemeinsam, datei_gesamt, stapel
from lotwise.kern.buchen import Regelverstoss
from lotwise.lesen import erkennung, kind, textgewinnung
from lotwise.web import app as app_modul, routen_depot, routen_dokumente, routen_import, schutz
from lotwise.web.abbruch import abbrechbar, faeden
from tests import test_einlesen_muster as em
from tests.muster import pdf
from tests.test_import_routen import kein_netz, senden

BASIS = "https://depot.muster.test"
WURZEL = Path(__file__).resolve().parent.parent
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Grenzen gibt es nur unter Linux")
GELESEN = json.dumps({"zustand": "gelesen", "technik": "C", "textweg": "normal", "seiten": 1, "rechtecke": {}, "belegart": None, "extrakt": None}).encode()


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def c(env):
    kind._GEMERKT.clear()
    kind._BILDER.clear()
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.app.state.netz = kein_netz
        yield c


def _brief(i):
    return pdf.pdf([[(15, 1, "Mitteilung der Musterbank"), (15, 3, f"Schreiben Nummer {i:04d}")]])


def _hoch(c, *dateien, **kw):
    return c.post("/api/dokumente", files=[("dateien", (f"b{i}.pdf", d, "application/pdf")) for i, d in enumerate(dateien)], **kw)


def _warten(bedingung, frist=20):
    ende = time.monotonic() + frist
    while not bedingung():
        assert time.monotonic() < ende, "Frist"
        time.sleep(0.01)


class _Kinder:
    """Ersatz für den Kindprozess: hält die Dateien eines Kontos an, bis der Test sie freigibt."""

    def __init__(self, langsam=()):
        self.langsam, self.frei, self.sperre = langsam, threading.Event(), threading.Lock()
        self.laeuft = self.hoechstens = self.rufe = 0

    def __call__(self, auftrag, daten, kw, **mehr):
        with self.sperre:
            self.rufe += 1
        if any(x in daten for x in self.langsam):
            with self.sperre:
                self.laeuft += 1
                self.hoechstens = max(self.hoechstens, self.laeuft)
            try:
                assert self.frei.wait(60)
            finally:
                with self.sperre:
                    self.laeuft -= 1
        return GELESEN if auftrag == "lesen" else b"\x89PNG"


def test_ein_konto_belegt_nie_alle_leseplaetze(c, env, monkeypatch):
    """Zwei Uploads und Seitenbilder eines Kontos laufen und warten; der Beleg eines anderen Kontos wird trotzdem sofort gelesen."""
    dok = _hoch(c, _brief(1)).json()["dateien"][0]["dokument_id"]
    marke, kinder = b"%LANGSAM", _Kinder([b"%LANGSAM", _brief(1)[-40:]])
    monkeypatch.setattr(kind, "_starte", kinder)
    with ThreadPoolExecutor(8) as pool:
        try:
            offen = [pool.submit(_hoch, c, _brief(10 + i) + marke, _brief(20 + i) + marke) for i in range(2)]
            _warten(lambda: kinder.laeuft == 2)
            offen += [pool.submit(c.get, f"/api/dokumente/{dok}/seite/1.png") for _ in range(2)]
            time.sleep(0.3)
            r = pool.submit(_hoch, c, _brief(30), headers=ms.kopfzeilen(env, nutzer="zweit")).result(timeout=20)
            assert r.status_code == 200 and kinder.laeuft == plaetze.JE_KONTO == 2
        finally:
            kinder.frei.set()
        assert [x.result().status_code for x in offen] == [200] * 4
    assert kinder.hoechstens == 2 and not plaetze._belegt and not plaetze._schlange


def _arbeiter(pool, konto, einheiten, ende, reihenfolge):
    def lauf():
        with plaetze.fuer(konto), plaetze.platz(einheiten):
            reihenfolge.append(konto)
            assert ende.wait(20)
    return pool.submit(lauf)


def test_wer_viel_braucht_wird_nicht_dauernd_ueberholt():
    """Ein großer Import wartet auf zwei Plätze: Kleine, die nach ihm kommen, gehen nicht vor. Wer sein Kontingent hat, hält niemanden auf."""
    folge, a, b = [], threading.Event(), threading.Event()
    with ThreadPoolExecutor(6) as pool:
        try:
            alle = [_arbeiter(pool, "a", 1, a, folge), _arbeiter(pool, "a", 1, a, folge)]
            _warten(lambda: folge == ["a", "a"])
            alle.append(_arbeiter(pool, "a", 1, b, folge))                    # über dem Kontingent
            _warten(lambda: len(plaetze._schlange) == 1)
            alle.append(_arbeiter(pool, "b", 2, b, folge))                    # sammelt zwei
            _warten(lambda: len(plaetze._schlange) == 2)
            alle.append(_arbeiter(pool, "c", 1, b, folge))
            _warten(lambda: len(plaetze._schlange) == 3)
            time.sleep(0.3)
            assert folge == ["a", "a"]
            a.set()
            _warten(lambda: len(folge) == 4)
            assert sorted(folge[2:]) == ["a", "b"]                             # c kam nach beiden
        finally:
            a.set()
            b.set()
        [x.result() for x in alle]
    assert not plaetze._belegt and not plaetze._schlange


def test_der_eigene_import_wartet_nicht_auf_den_ganzen_eigenen_upload():
    """Während viele Belege eines Kontos nacheinander gelesen werden, kommt sein großer Import nach dem laufenden Beleg an die Reihe."""
    folge, erster, zweiter = [], threading.Event(), threading.Event()
    with ThreadPoolExecutor(3) as pool:
        try:
            a = _arbeiter(pool, "a", 1, erster, folge)
            _warten(lambda: folge)
            b = _arbeiter(pool, "a", 2, zweiter, folge)
            _warten(lambda: len(plaetze._schlange) == 1)
            c = _arbeiter(pool, "a", 1, zweiter, folge)
            _warten(lambda: len(plaetze._schlange) == 2)
            time.sleep(0.3)
            assert len(folge) == 1
            erster.set()
            _warten(lambda: len(folge) == 2)
            assert plaetze._belegt == {"a": 2}
        finally:
            erster.set()
            zweiter.set()
        [x.result() for x in (a, b, c)]


def test_wer_wartet_und_geht_gibt_seinen_wunsch_auf():
    weg, halt = threading.Event(), threading.Event()
    with ThreadPoolExecutor(2) as pool:
        x = _arbeiter(pool, "a", 2, halt, [])
        _warten(lambda: plaetze._belegt["a"] == 2)

        def wartender():
            with plaetze.fuer("b", weg), plaetze.platz(2):
                pass
        y = pool.submit(wartender)
        _warten(lambda: plaetze._schlange)
        weg.set()
        with pytest.raises(plaetze.Abgebrochen):
            y.result(timeout=10)
        halt.set()
        x.result()
    assert not plaetze._belegt and not plaetze._schlange


def test_abbruch_beendet_den_kindprozess():
    """Ist der Aufrufer weg, endet das Kind mitten in der Arbeit."""
    weg = threading.Event()
    threading.Timer(1.5, weg.set).start()
    start = time.monotonic()
    with plaetze.fuer("a", weg), pytest.raises(plaetze.Abgebrochen):
        kind._starte("schlafen", b"%PDF-", {}, modul="tests.test_lesen_kind", wanduhr=50)
    assert time.monotonic() - start < 30


GEMEINSAM = 40                     # Threads, die sich alle Anfragen teilen (Vorgabe von anyio)


def _loesen(c):
    """Nur wenn der Test rot ist: mehr Threads, damit ein Stillstand endet und der Test nicht hängt."""
    c.portal.call(lambda: setattr(anyio.to_thread.current_default_thread_limiter(), "total_tokens", 10 * GEMEINSAM))


def test_viele_anfragen_eines_grossen_kontos_waehrend_seines_imports_halten_den_server_nicht_an(c, env, monkeypatch):
    """Der Import hat beide Plätze des Kontos, mehr Anfragen als Threads warten auf einen: Die anderen Konten bekommen weiter Antworten, der
    Import kommt zu Ende und gibt seine Plätze frei, und das Depot wird für alle Wartenden einmal gerechnet."""
    monkeypatch.setattr(routen_depot, "GROSSER_BESTAND", 0)
    frei, halten, gerechnet, echt = threading.Event(), stapel.vorschau, [], depot_json.antwort

    def langsam(con, datei, v):
        assert frei.wait(120)
        return halten(con, datei, v)
    monkeypatch.setattr(stapel, "vorschau", langsam)
    monkeypatch.setattr(depot_json, "antwort", lambda con, version, konto, heute: (gerechnet.append(konto), echt(con, version, konto, heute))[1])
    zweit = ms.kopfzeilen(env, nutzer="zweit")
    with ThreadPoolExecutor(GEMEINSAM + 20) as pool:
        try:
            import_ = pool.submit(senden, c, _csv(3000))
            _warten(lambda: plaetze._belegt.total() == plaetze.GROSS)
            viele = [pool.submit(c.get, "/api/depot") for _ in range(GEMEINSAM + 10)]
            _warten(lambda: plaetze._schlange)
            time.sleep(1.5)                                                   # alle sind da
            assert pool.submit(c.get, "/api/depot", headers=zweit).result(timeout=20).status_code == 200
            assert pool.submit(c.get, "/api/status", headers=zweit).result(timeout=20).status_code == 200
            assert not any(x.done() for x in viele) and len(plaetze._schlange) == 1
            frei.set()
            assert import_.result(timeout=60).status_code == 200
            assert {x.result(timeout=60).status_code for x in viele} == {200}
        except BaseException:
            _loesen(c)
            raise
        finally:
            frei.set()
    assert sorted(gerechnet) == ["muster", "zweit"] and not plaetze._belegt and not plaetze._schlange


def test_wartende_schreiber_eines_kontos_halten_andere_nicht_auf(c, env):
    sperre, zweit = app_modul._sperre(c.app, SimpleNamespace(id="muster")), ms.kopfzeilen(env, nutzer="zweit")
    weg = "/api/dokumente/999999"
    assert c.delete(weg).status_code == 404
    with ThreadPoolExecutor(90) as pool:
        with sperre:
            viele = [pool.submit(c.delete, weg) for _ in range(80)]
            time.sleep(1.5)
            anderer = pool.submit(c.delete, weg, headers=zweit)
            with contextlib.suppress(TimeoutError):
                anderer.result(timeout=20)
            war_da = anderer.done()
        assert war_da and anderer.result().status_code == 404
        assert {x.result(timeout=60).status_code for x in viele} == {404}


def test_wer_beim_warten_auf_einen_thread_geht_fuer_den_wird_nicht_mehr_gearbeitet():
    async def ablauf():
        app, gerufen = SimpleNamespace(state=SimpleNamespace(faeden={})), []

        async def weg():
            return {"type": "http.disconnect"}
        grenze = faeden(app, "a", "depot", 1)
        assert faeden(app, "a", "depot", 1) is grenze is not faeden(app, "b", "depot", 1)
        async with grenze:
            wartet = asyncio.create_task(abbrechbar(SimpleNamespace(app=app, receive=weg), "a", gerufen.append, 1, grenze=grenze))
            await asyncio.sleep(0.2)
        with pytest.raises(plaetze.Abgebrochen):
            await wartet
        assert not gerufen and grenze.borrowed_tokens == 0
    asyncio.run(ablauf())


class _Bytes(bytes):
    """Bytes, die sagen, ob sie noch im Speicher liegen."""
    da = 0

    def __new__(cls, x):
        cls.da += 1
        return super().__new__(cls, x)

    def __del__(self):
        type(self).da -= 1


def test_wer_auf_den_grossen_platz_wartet_haelt_die_datei_nicht_im_speicher(monkeypatch):
    """Auch danach liegt sie nur einmal da: Hat das Kind sie bekommen, gibt der Server seine Kopie her."""
    halt, gesehen = threading.Event(), []

    class Kind:
        returncode, stdin = 0, io.BytesIO()

        def __init__(self):
            self.stdout = self

        def read(self, n):
            _warten(lambda: self.stdin.closed)
            time.sleep(0.2)
            gesehen.append(_Bytes.da)
            return b""

        def wait(self, timeout=None):
            return 0
        kill = wait
    monkeypatch.setattr(kind, "_prozess", lambda *a, **kw: Kind())
    gross = b"%PDF-" + bytes(kind.STUFEN[0][2])

    def lesen():
        with plaetze.fuer("b"):
            return kind.im_kind("seitenbild", lambda: _Bytes(gross), seite=1)
    with ThreadPoolExecutor(2) as pool:
        try:
            a = _arbeiter(pool, "a", 2, halt, [])
            _warten(lambda: plaetze._belegt["a"] == 2)
            b = pool.submit(lesen)
            _warten(lambda: ["b", plaetze.GROSS] in plaetze._schlange)
            time.sleep(0.3)
            wartend = _Bytes.da
        finally:
            halt.set()
        a.result()
        assert b.result(timeout=20) == b"" and wartend == 0 and gesehen == [0]


def test_zwei_vorschauen_zugleich_stoeren_sich_nicht(tmp_path, monkeypatch):
    """Während ein Konto die Größe der gemerkten Vorschauen zusammenzählt, merkt sich ein anderes seine."""
    con = em.leer(tmp_path / "a.sqlite", papiere=())
    faeden_ = []

    class Gepackt(bytes):
        def __len__(self):
            if not faeden_:
                faeden_.append(threading.Thread(target=lambda: stapel._VORSCHAUEN.get("b") or stapel._merken(con, SimpleNamespace(format="b"), 1, [])))
                faeden_[0].start()
                faeden_[0].join(1)
            return 5
    monkeypatch.setattr(stapel, "_VORSCHAUEN", collections.OrderedDict(x=(1, Gepackt(b"x"))))
    monkeypatch.setattr(stapel, "_schluessel", lambda con, d: d.format)
    stapel._merken(con, SimpleNamespace(format="a"), 1, [])
    faeden_[0].join(10)
    assert list(stapel._VORSCHAUEN) == ["x", "a", "b"]
    con.close()


def _zip(anzahl):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for i in range(anzahl):
            z.writestr(f"b{i}.pdf", _brief(i))
    return b.getvalue()


@pytest.mark.parametrize("weg, feld", [("/api/import", "datei"), ("/api/dokumente", "dateien")])
def test_getrennte_verbindung_beendet_das_lesen(tmp_path, monkeypatch, weg, feld):
    """Über eine echte Verbindung: Der Aufrufer schickt 30 Belege und geht. Danach wird kein weiterer gelesen und nichts gespeichert."""
    env, rufe = ms.umgebung(tmp_path), []

    def starte(auftrag, daten, kw, **mehr):
        rufe.append(auftrag)
        time.sleep(0.3)
        return GELESEN
    monkeypatch.setattr(kind, "_starte", starte)
    dateien = [("a.zip", _zip(30))] if feld == "datei" else [(f"b{i}.pdf", _brief(i)) for i in range(30)]
    teile = b"".join(b'--grenze\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n%s\r\n'
                     % (feld.encode(), n.encode(), d) for n, d in dateien) + b"--grenze--\r\n"
    with ms.laufender_server(env):
        kopf = {**ms.kopfzeilen(env), "Host": f"127.0.0.1:{env['LOTWISE_PORT']}", "Content-Type": "multipart/form-data; boundary=grenze", "Content-Length": len(teile)}
        s = socket.create_connection(("127.0.0.1", int(env["LOTWISE_PORT"])))
        s.sendall(f"POST {weg} HTTP/1.1\r\n".encode() + "".join(f"{k}: {v}\r\n" for k, v in kopf.items()).encode() + b"\r\n" + teile)
        _warten(lambda: len(rufe) >= 2)
        s.close()
        time.sleep(1)
        danach = len(rufe)
        time.sleep(1.5)
        assert len(rufe) == danach < 12
        import sqlite3
        con = sqlite3.connect(ms.datenbank(env))
        assert con.execute("SELECT count(*) FROM dokument WHERE dateiname GLOB 'b[0-9]*.pdf'").fetchone()[0] == 0
        con.close()
        _warten(lambda: not plaetze._belegt)


@pytest.mark.parametrize("fehler", [("speicher", kind._SPEICHER), ("ausgabe_zu_gross", None)])
def test_was_an_seinen_grenzen_scheitert_rechnet_nicht_noch_einmal(c, monkeypatch, fehler):
    dok = _hoch(c, _brief(2)).json()["dateien"][0]["dokument_id"]
    rufe = []

    def starte(auftrag, daten, kw, **mehr):
        rufe.append(auftrag)
        raise kind.KindFehler(*fehler)
    monkeypatch.setattr(kind, "_starte", starte)
    weg = f"/api/dokumente/{dok}/seite/1.png"
    assert c.get(weg).status_code == 500
    einmal = len(rufe)
    assert [c.get(weg).status_code for _ in range(3)] == [500] * 3 and len(rufe) == einmal <= len(kind.STUFEN)


def test_last_des_rechners_wird_nicht_gemerkt(monkeypatch):
    """Wanduhr abgelaufen oder vom Kernel beendet: Das lag nicht an der Datei, der nächste Aufruf versucht es wieder."""
    kind._GEMERKT.clear()
    for fehler in (("zeitlimit",), ("speicher", -9), ("abbruch", 1)):
        rufe = []

        def starte(auftrag, daten, kw, fehler=fehler, rufe=rufe, **mehr):
            rufe.append(auftrag)
            raise kind.KindFehler(*fehler)
        monkeypatch.setattr(kind, "_starte", starte)
        for _ in range(2):
            with pytest.raises(kind.KindFehler):
                kind.im_kind("seitenbild", b"%PDF-", seite=1)
        assert len(rufe) == 2 and not kind._GEMERKT


def test_teures_seitenbild_wird_gemerkt_und_das_gemerkte_bleibt_klein(monkeypatch):
    kind._BILDER.clear()
    rufe = []
    monkeypatch.setattr(kind, "BILD_TEUER_S", 0)
    monkeypatch.setattr(kind, "BILDER_BYTES", 250)
    monkeypatch.setattr(kind, "_starte", lambda auftrag, daten, kw, **mehr: (rufe.append(kw["seite"]), b"x" * 100)[1])
    for seite in (1, 1, 2, 3, 3, 1):
        assert len(kind.im_kind("seitenbild", b"%PDF-", seite=seite)) == 100
    assert rufe == [1, 2, 3, 1] and sum(map(len, kind._BILDER.values())) <= 250
    kind._BILDER.clear()


def test_wenig_speicher_zuerst_und_mehr_nur_bei_bedarf(monkeypatch):
    """Ein gewöhnlicher Beleg belegt einen Platz; reicht der Speicher nicht oder ist die Datei groß, sind es zwei."""
    stufen = []

    def starte(auftrag, daten, kw, grenzen, **mehr):
        stufen.append((plaetze._belegt.total(), grenzen["speicher"] // 2**20))
        if b"SCAN" in daten and len(stufen) == 1:
            raise kind.KindFehler("speicher", kind._SPEICHER)
        return b"\x89PNG"
    monkeypatch.setattr(kind, "_starte", starte)
    for daten, soll in ((b"%PDF-a", [(1, 152)]), (b"%PDF-SCAN", [(1, 152), (2, 240)]), (b"%PDF-" + bytes(3 * 2**20), [(2, 240)])):
        stufen.clear()
        kind.im_kind("seitenbild", daten, seite=1)
        assert stufen == soll


def test_grosse_seite_wird_groeber_statt_gross():
    import pymupdf
    doc = pymupdf.open()
    doc.new_page(width=8000, height=8000).insert_text((100, 400), "Plan", fontsize=300)
    bild = pymupdf.Pixmap(textgewinnung.seitenbild(doc.tobytes(), 1))
    assert 0.9 * textgewinnung.PIXEL_HOECHSTENS < bild.width * bild.height <= textgewinnung.PIXEL_HOECHSTENS
    a4 = pymupdf.Pixmap(textgewinnung.seitenbild(_brief(1), 1))
    assert (a4.width, a4.height) == (910, 1287)                       # DIN-A4 wie immer mit 110 dpi


@pytest.mark.messung
def test_erkennung_waechst_nicht_mit_der_zahl_der_titel():
    """Titelzeile zehntausendfach, das zweite Merkmal fehlt: Suche in einem Zug statt je Titel bis zum Ende."""
    for titel in ("Kontoauszug", "Vorabpauschale"):
        text = SimpleNamespace(zeilen=[(1, n, titel, (0, 0, 0, 0)) for n in range(60_000)])
        start = time.process_time()
        assert erkennung.erkenne(text) is None
        assert time.process_time() - start < 2


# --- Speicher ---

def _csv(n, notiz="n" * 20):
    return ("Datum;Art;ISIN;Stück;Betrag;Papiername;Notiz\n" + "".join(
        f"{2005 + i % 20}-{1 + i % 12:02d}-{1 + i % 28:02d};kauf;ZZ00GR{i % 40:05d}1;{1 + i};{100 + i};Neu {i % 40};{notiz}\n" for i in range(n))).encode()


def test_gemerkte_vorschau_ist_klein_und_gilt_trotzdem(tmp_path):
    con = em.leer(tmp_path / "a.sqlite", papiere=())
    stapel._VORSCHAUEN.clear()
    d = stapel.lesen(_csv(3000))
    tracemalloc.start()
    try:
        v = stapel.vorschau(con, d, {})
        stand, anzahl = v["datenstand"], len(v["zeilen"])
        del v
        bleibt = tracemalloc.get_traced_memory()[0]
    finally:
        tracemalloc.stop()
    assert anzahl == 3000 and bleibt < 2**20, f"{bleibt / 2**20:.1f} MiB"
    papiere = {str(i): {"isin": f"ZZ00GR{i:05d}1", "name": f"Neu {i}"} for i in range(40)}
    wahl = list(range(2, 12))
    papiere = {k: v for k, v in papiere.items() if int(k) < 10}
    r = stapel.uebernehmen(con, stapel.lesen(_csv(3000)), auswahl=wahl, datenstand=stand, papiere=papiere)
    assert len(r["buchungen"]) == 10
    stapel._VORSCHAUEN.clear()
    con.close()


def test_uebernahme_nimmt_die_gemerkte_vorschau(tmp_path, monkeypatch):
    con = em.leer(tmp_path / "a.sqlite", papiere=())
    d = stapel.lesen(_csv(30))
    v = stapel.vorschau(con, d, {})
    monkeypatch.setattr(stapel, "_einordnen", lambda *a: pytest.fail("noch einmal eingeordnet"))
    papiere = {str(i): {"isin": f"ZZ00GR{i:05d}1", "name": f"Neu {i}"} for i in range(30)}
    r = stapel.uebernehmen(con, stapel.lesen(_csv(30)), auswahl=[z["nr"] for z in v["zeilen"]], datenstand=v["datenstand"], papiere=papiere)
    assert len(r["buchungen"]) == 30
    con.close()


def test_grosse_importe_laufen_nacheinander_und_kleine_daneben(c, env, monkeypatch):
    echt, sperre, stand, frei = stapel.vorschau, threading.Lock(), {"gross": 0, "hoechstens": 0}, threading.Event()

    def langsam(con, datei, v):
        if len(datei.zeilen) < 100:
            return echt(con, datei, v)
        with sperre:
            stand["gross"] += 1
            stand["hoechstens"] = max(stand["hoechstens"], stand["gross"])
        assert frei.wait(60)
        with sperre:
            stand["gross"] -= 1
        return {"zeilen": []}
    monkeypatch.setattr(stapel, "vorschau", langsam)
    gross, andere = _csv(3000), ms.kopfzeilen(env, nutzer="zweit")
    assert len(gross) > stapel.GROSS_AB
    with ThreadPoolExecutor(3) as pool:
        try:
            offen = [pool.submit(senden, c, gross)]
            _warten(lambda: stand["gross"] == 1)
            offen.append(pool.submit(lambda: c.post("/api/import?vorschau=1", files={"datei": ("a.csv", gross)}, headers=andere)))
            _warten(lambda: len(plaetze._schlange) == 1)
            klein = c.post("/api/import?vorschau=1", files={"datei": ("b.csv", _csv(3))}, headers=andere)
            assert klein.status_code == 200 and len(klein.json()["zeilen"]) == 3
        finally:
            frei.set()
        assert [x.result().status_code for x in offen] == [200, 200]
    assert stand["hoechstens"] == 1 and not plaetze._belegt


def test_antwort_in_stuecken_ist_dieselbe():
    import asyncio

    from fastapi.responses import JSONResponse

    async def lesen(r):
        return b"".join([t async for t in r.body_iterator])
    for inhalt in ({"zeilen": ["ä" * 100, {"b": 1.5, "c": None}] * 600, "summen": {"neu": 3}, "leer": []}, {"a": [1]}, {}):
        soll, r = JSONResponse(inhalt), routen_import._antwort(201, lambda: inhalt)
        assert asyncio.run(lesen(r)) == soll.body and r.status_code == 201
        assert {k: r.headers[k] for k in ("content-type", "content-length")} == dict(soll.headers)


def _gesamt(export, tabelle, zeilen):
    z = zipfile.ZipFile(io.BytesIO(export))
    kopf, b = json.loads(z.read(datei_gesamt.KOPF)), io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as neu:
        for t in kopf["tabellen"]:
            t["zeilen"] += len(zeilen) if t["name"] == tabelle else 0
        neu.writestr(datei_gesamt.KOPF, json.dumps(kopf))
        for n in z.namelist():
            if n != datei_gesamt.KOPF:
                neu.writestr(n, z.read(n) + (b"".join(json.dumps(x).encode() + b"\n" for x in zeilen) if n == f"{tabelle}.jsonl" else b""))
    return b.getvalue()


def test_kleiner_gesamtexport_wird_keine_grosse_datenbank(c, env):
    export = c.get("/api/export/gesamt.zip").content
    z = zipfile.ZipFile(io.BytesIO(export))
    entpackt = sum(i.file_size for i in z.infolist())
    assert entpackt < datei_gesamt.VERHAELTNIS / 3 * len(export)                                # echte Exporte haben reichlich Abstand
    spalten = json.loads(z.open("lauf.jsonl").readline())
    text = "x" * 2000
    zeilen = [[{"id": 10_000 + i, "aufgabe": f"a{i}", "ergebnis": "ok", "meldung": text, "start": "2026-01-01T00:00:00"}.get(s) for s in spalten] for i in range(12_000)]
    roh = _gesamt(export, "lauf", zeilen)
    assert len(roh) < 300_000
    zweit = ms.kopfzeilen(env, nutzer="zweit")
    r = c.post("/api/import", files={"datei": ("g.zip", roh)}, headers=zweit)
    assert r.status_code == 422 and "entpackt zu groß" in r.text
    assert ms.datenbank(env, "zweit").stat().st_size < 3 * 2**20
    assert c.post("/api/import", files={"datei": ("g.zip", export)}, headers=zweit).status_code == 201


def test_zahl_der_buchungen_nach_einem_import_ist_begrenzt(tmp_path, monkeypatch):
    con = em.leer(tmp_path / "a.sqlite", papiere=())
    papiere = {str(i): {"isin": f"ZZ00GR{i:05d}1", "name": f"Neu {i}"} for i in range(40)}
    monkeypatch.setattr(datei_gemeinsam, "MAX_BUCHUNGEN", 50)

    def nimm(n, ab):
        d = stapel.lesen(_csv(n, f"n{ab}"))
        v = stapel.vorschau(con, d, {})
        stapel.uebernehmen(con, d, auswahl=[z["nr"] for z in v["zeilen"]], datenstand=v["datenstand"], papiere=papiere)
    nimm(30, 0)
    with pytest.raises(Regelverstoss, match="60 Buchungen"):
        nimm(30, 1)
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 30
    con.close()


def test_alle_grenzen_zusammen_passen_in_den_container():
    """Was gleichzeitig höchstens belegt sein kann, in MiB. Gemessen sind der Server und ein Import, alles andere sind Grenzen im Code."""
    mib = 2**20
    container = int(re.search(r"mem_limit: (\d+)m", (WURZEL / "compose.yml").read_text(encoding="utf-8"))[1])
    server, passwoerter = 125, 2 * 32                       # nach großen Depots und Importen; scrypt (konten.GLEICHZEITIG_MAX)
    programm = 83                                           # Adressraum eines Kinds, der kein eigener Speicher ist (Programmcode)
    klein, gross = ((s // mib - programm) for _, s, _ in kind.STUFEN)
    bild = kind.MAX_AUSGABE["seitenbild"] / mib
    datei_klein = kind.STUFEN[0][2] / mib + bild
    csv_import = 140                                        # 20.000 Zeilen, 10 MiB: Spitze beim Einordnen samt Antwort
    assert plaetze.EINHEITEN == 3 and plaetze.GROSS == 2 == plaetze.JE_KONTO
    datei = annahme.MAX_BYTES / mib                         # höchstens eine ganze Datei ohne Platz (plaetze.eine_datei): Upload, Eingangsordner, ZIP
    kleiner = max(klein + datei_klein, datei)               # die kleine Stufe holt auch eine große Datei, stellt das fest und legt sie wieder weg
    grosser = max(gross + bild, csv_import)                 # die Datei selbst hat dann nur noch das Kind (kind._starte)
    zugleich = max(3 * kleiner, grosser + kleiner)
    konten = 5                                              # so viele laden zugleich so viel hoch, wie sie dürfen
    formulare = konten * schutz.UPLOADS_JE_KONTO * (routen_dokumente.MAX_DATEIEN + 1) * schutz.MultiPartParser.spool_max_size / mib
    gemerkt = (stapel.VORSCHAUEN_BYTES + kind.BILDER_BYTES) / mib
    summe = server + passwoerter + zugleich + datei + formulare + gemerkt
    print(f"Summe {summe:.0f} von {container} MiB")
    assert container == 512 and summe < container - 20


@linux
@pytest.mark.parametrize("seite", [1, 2])
def test_fehlender_speicher_ist_kein_leeres_bild(seite):
    """Ein großer Scan mit zu wenig Speicher: Fehler „speicher“ statt einer weißen Seite; mit der zweiten Stufe gelingt er."""
    import random

    import pymupdf
    w, h = 2481, 3507                                                       # DIN-A4 mit 300 dpi
    reihe = random.Random(1).randbytes(w * 3)
    pix = pymupdf.Pixmap(pymupdf.csRGB, w, h, b"".join(reihe[y % 97:] + reihe[:y % 97] for y in range(h)), False)
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page(width=595, height=842).insert_image((0, 0, 595, 842), stream=pix.tobytes("jpeg", jpg_quality=20))
    daten = doc.tobytes()
    with pytest.raises(kind.KindFehler) as e:
        kind._starte("seitenbild", daten, {"seite": seite}, grenzen={"speicher": 140 * 2**20, "cpu": 15})
    assert e.value.grund == "speicher"
    assert len(kind.im_kind("seitenbild", daten, seite=seite, dpi=110)) > 200_000

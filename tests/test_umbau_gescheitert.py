"""Scheitert nach einem Update die Neuprüfung oder der Umbau eines Kontos, erfahren es der Nutzer, der Verwalter und die Überwachung;
wiederholt wird mit wachsendem Abstand. Nur erfundene Daten."""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.betrieb import herzschlag, zeitplan
from lotwise.einlesen import nachpruefung
from lotwise.web import app as web
from tests.test_betrieb_zeitplan import BASIS, MITTAG, Uhr, env, lage  # noqa: F401  (Fixtures)
from tests.muster.depot import dokument


def _faellig(env, nutzer="zweit"):  # noqa: F811
    con = db.oeffnen(ms.datenbank(env, nutzer))
    if not con.execute("SELECT 1 FROM dokument WHERE id = 9001").fetchone():
        dokument(con, 9001)
    con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('regeln_fassung', '10')")
    con.close()


def _status(app, env, nutzer):  # noqa: F811
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env, nutzer=nutzer)) as c:
        return c.get("/api/status")


def _herzschlag(plan, monkeypatch):
    aus = []
    monkeypatch.setattr(herzschlag, "url", lambda env: "https://zz.test/x")
    monkeypatch.setattr(herzschlag, "senden_wenn_eingestellt", lambda env, status, text: aus.append((status, text)))
    plan._herzschlag()
    return aus[-1]


def test_gescheiterte_neupruefung_steht_im_status_und_wiederholt_sich_immer_seltener(env, lage, monkeypatch):  # noqa: F811
    app, _, _, _, neu = lage
    _faellig(env)
    aufrufe = []

    def scheitert(c):
        aufrufe.append(1)
        raise ValueError
    echt = nachpruefung.fragliche_buchungen
    monkeypatch.setattr(nachpruefung, "fragliche_buchungen", scheitert)
    uhr = Uhr(MITTAG)
    plan = neu(uhr)
    for _ in range(24 * 60):                                 # ein Tag, jede Minute ein Takt
        plan._wartende()
        uhr.t += 60
    assert 5 <= len(aufrufe) <= 15
    s = _status(app, env, "zweit").json()
    assert s["zustand"] == "warnung" and s["gruende"] == ["neupruefung"]
    assert s["stoerungen"] == [{"konto": "zweit", "name": "zweit", "eigen": True, "art": "neupruefung"}]
    verwalter = _status(app, env, "muster").json()           # sein eigenes Konto ist in Ordnung
    assert verwalter["zustand"] == "ok" and [(x["konto"], x["eigen"], x["art"]) for x in verwalter["stoerungen"]] == [("zweit", False, "neupruefung")]
    status, text = _herzschlag(plan, monkeypatch)
    assert status == "down" and "Neuprüfung gescheitert" in text and "zweit" not in text

    monkeypatch.setattr(nachpruefung, "fragliche_buchungen", echt)
    uhr.t += zeitplan.NACH_UPDATE_HOECHSTENS
    assert plan._wartende() == "ok"
    s = _status(app, env, "zweit").json()
    assert s["zustand"] == "ok" and s["stoerungen"] == []
    assert "Neuprüfung" not in _herzschlag(plan, monkeypatch)[1]


def test_nach_neustart_heilt_ein_gelungener_lauf_die_alte_zeile(env, lage, monkeypatch):  # noqa: F811
    app, _, _, _, neu = lage
    _faellig(env)
    with monkeypatch.context() as m:
        m.setattr(nachpruefung, "fragliche_buchungen", lambda c: 1 / 0)
        neu(Uhr(MITTAG))._wartende()
    assert neu(Uhr(MITTAG + 5))._wartende() == "ok"          # neuer Zeitplan: versucht es sofort
    assert _status(app, env, "zweit").json()["gruende"] == []


def test_ohne_fehlschlag_keine_zeile(env, lage):  # noqa: F811
    app, _, _, _, neu = lage
    neu(Uhr(MITTAG))._wartende()
    assert _status(app, env, "zweit").json()["laeufe"] == []


@pytest.fixture
def umbau(env, monkeypatch):  # noqa: F811
    """Der Umbau von „zweit“ scheitert, solange zustand["kaputt"] gilt; gezählt wird jedes echte Öffnen."""
    zustand, echt = {"kaputt": True, "versuche": 0, "zeit": 1000.0}, db.oeffnen
    datei = ms.datenbank(env, "zweit")

    def oeffnen(pfad, *a, **kw):
        if db.Path(pfad) == datei:
            zustand["versuche"] += 1
            if zustand["kaputt"]:
                raise sqlite3.OperationalError("no such table: gibtsnicht")
        return echt(pfad, *a, **kw)
    monkeypatch.setattr(db, "oeffnen", oeffnen)
    monkeypatch.setattr(web, "_uhr", lambda: zustand["zeit"])
    return zustand


def test_gescheiterter_umbau_nennt_den_grund_und_der_verwalter_sieht_ihn(env, lage, umbau, monkeypatch, caplog):  # noqa: F811
    app, _, _, _, neu = lage
    with caplog.at_level("ERROR"):
        r = _status(app, env, "zweit")
    assert r.status_code == 503 and r.json()["fehler"]["code"] == "nicht_geoeffnet"
    assert "Update" in r.json()["fehler"]["text"] and "gibtsnicht" not in r.text + caplog.text
    assert [(x["konto"], x["eigen"], x["art"]) for x in r.json()["fehler"]["stoerungen"]] == [("zweit", True, "geschlossen")]
    s = _status(app, env, "muster").json()
    assert [(x["konto"], x["eigen"], x["art"]) for x in s["stoerungen"]] == [("zweit", False, "geschlossen")]
    status, text = _herzschlag(neu(Uhr(MITTAG)), monkeypatch)
    assert status == "down" and "Depot nicht zu öffnen" in text


def test_umbau_wird_mit_abstand_wiederholt_und_heilt_von_selbst(env, lage, umbau):  # noqa: F811
    app, _, _, _, _ = lage
    for _ in range(10):                                      # jede Anfrage und jede Aufgabe, aber nur ein Versuch
        assert _status(app, env, "zweit").status_code == 503
    assert umbau["versuche"] == 1
    umbau["zeit"] += web.UMBAU_ABSTAND
    assert _status(app, env, "zweit").status_code == 503 and umbau["versuche"] == 2
    umbau["zeit"] += web.UMBAU_ABSTAND                       # der zweite Abstand ist doppelt so lang
    assert _status(app, env, "zweit").status_code == 503 and umbau["versuche"] == 2
    umbau["kaputt"] = False
    umbau["zeit"] += web.UMBAU_ABSTAND
    r = _status(app, env, "zweit")
    assert r.status_code == 200 and r.json()["stoerungen"] == []
    assert _status(app, env, "muster").json()["stoerungen"] == []


def test_geloeschtes_konto_stoert_nicht_weiter(env, lage, umbau):  # noqa: F811
    app, nutzer, _, _, neu = lage
    _status(app, env, "zweit")
    del nutzer[1:]
    neu(Uhr(MITTAG))._wartende()
    assert _status(app, env, "muster").json()["stoerungen"] == []


def test_wer_nicht_verwalter_ist_erfaehrt_nichts_ueber_andere(env, lage, monkeypatch):  # noqa: F811
    app, _, _, _, neu = lage
    _faellig(env, "muster")
    monkeypatch.setattr(nachpruefung, "lauf", lambda con, **kw: 1 / 0 if nachpruefung.faellig(con) else None)
    neu(Uhr(MITTAG))._wartende()
    assert _status(app, env, "zweit").json()["stoerungen"] == [] and json.dumps(_status(app, env, "muster").json()["stoerungen"]).count("neupruefung") == 1

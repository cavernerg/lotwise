"""Wartende Belege nach jedem Schreibweg der Oberfläche: ein Verkauf, dem der Zugang fehlt, wartet; kommt der Zugang über
Import oder Handbuchung, merkt der Schreibvorgang die wartenden Belege vor und stößt den Nachlauf an (im Hintergrund, einer
je Konto). Schreibvorgänge, die keine Bestände ändern, stoßen nichts an. Nur erfundene Daten."""
import inspect
import json
import time

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.web import app as webapp, nachlauf
from tests import test_einlesen_muster as m
from tests.muster import depot as muster
from tools import muster_server as ms

BASIS = "http://testserver"
KOPF = "Datum;Art;ISIN;Stück;Betrag;Papiername\n"
NORD = m.ISIN["nord"]
ZUGANG = (KOPF + f"2026-03-02;kauf;{NORD};20;500;Nord\n").encode()


@pytest.fixture
def c(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    con = db.oeffnen(ms.datenbank(env))
    muster.papier(con, NORD, "Nord")
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.app.state.lesen = m.lesen
        c.con = con
        yield c
    con.close()


def _fertig(c):
    for _ in range(400):
        if not any(z["laeuft"] for z in getattr(c.app.state, "nachlauf", {}).values()):
            return
        time.sleep(0.05)
    raise AssertionError("Nachlauf läuft noch")


def _verkauf_wartet(c):
    ex = m.abrechnung(art="verkauf", stueck="10", beleg="11", datum="2026-04-02")
    c.post("/api/dokumente", files=[("dateien", ("v.pdf", m.datei(ex), "application/pdf"))])
    assert _ueberverkauf(c) and c.get("/api/status").json()["belege"]["wartend"] == 0


def _ueberverkauf(c):
    return [x for x in c.get("/api/pruefliste").json()["pruefpunkte"] if x.get("unterart") == "ueberverkauf"]


def _verkaeufe(c):
    return c.con.execute("SELECT count(*) FROM buchung WHERE art = 'verkauf' AND aktiv = 1").fetchone()[0]


def _importieren(c, text=ZUGANG):
    def senden(vorschau, **felder):
        return c.post("/api/import" + ("?vorschau=1" if vorschau else ""), files={"datei": ("z.csv", text)},
                      data={k: v if isinstance(v, str) else json.dumps(v) for k, v in felder.items()})
    a = senden(True).json()
    r = senden(False, auswahl=[2], datenstand=str(a["datenstand"]))
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def angestossen(c, monkeypatch):
    """Anstöße zählen, ohne dass der Nachlauf läuft (der Stand direkt nach der Antwort der Route)."""
    aus = []
    monkeypatch.setattr(nachlauf, "anstossen", lambda app, n, warten=False: aus.append(n.id) or True)
    return aus


# --- (1) Import des fehlenden Zugangs ----------------------------------------------------------------------------------

def test_import_bucht_den_wartenden_verkauf_ohne_weiteres_zutun(c):
    _verkauf_wartet(c)
    _importieren(c)
    _fertig(c)
    assert _verkaeufe(c) == 1 and _ueberverkauf(c) == []
    assert c.con.execute("SELECT loesung FROM pruefpunkt WHERE unterart = 'ueberverkauf'").fetchone()[0] == "von selbst"
    assert c.get("/api/status").json()["belege"]["wartend"] == 0


def test_nach_dem_import_meldet_der_status_wartende_bis_der_nachlauf_fertig_ist(c, angestossen):
    _verkauf_wartet(c)
    _importieren(c)
    assert angestossen == ["muster"]                                   # genau ein Anstoß, die Route wartet nicht darauf
    assert c.get("/api/status").json()["belege"]["wartend"] == 1      # „Weitere Belege werden noch verarbeitet“
    assert _verkaeufe(c) == 0
    from lotwise.web.schutz import Nutzer
    nachlauf._lauf(c.app, Nutzer("muster", "muster", True, c.app.state.konfig.pfad / "nutzer" / "muster"),
                   {"laeuft": True, "nochmal": False, "laeufe": 0})
    assert _verkaeufe(c) == 1 and c.get("/api/status").json()["belege"]["wartend"] == 0


# --- (2) Handbuchung des fehlenden Zugangs ------------------------------------------------------------------------------

def test_handbuchung_bucht_den_wartenden_verkauf_ohne_weiteres_zutun(c):
    _verkauf_wartet(c)
    r = c.post("/api/buchungen", json={"buchung": {"art": "kauf", "isin": NORD, "datum": "2026-03-02", "stueck": 20,
                                                   "netto": 500.0, "depot": "eigen"}})
    assert r.status_code == 201, r.text
    _fertig(c)
    assert _verkaeufe(c) == 1 and _ueberverkauf(c) == []


# --- (3) Import zurücknehmen -------------------------------------------------------------------------------------------

def test_import_zuruecknehmen_nach_dem_gebuchten_verkauf_wird_abgelehnt(c):
    """Der Verkauf ist gebucht und braucht den Zugang: die Rücknahme würde einen Überverkauf erzeugen und wird abgelehnt;
    alles bleibt, wie es ist."""
    _verkauf_wartet(c)
    s = _importieren(c)["stapel"]
    _fertig(c)
    r = c.request("DELETE", f"/api/import/stapel/{s['id']}", json={"grund": "falsche Datei"})
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "ueberverkauf", r.text
    _fertig(c)
    assert _verkaeufe(c) == 1 and _ueberverkauf(c) == [] and c.get("/api/import/stapel").json()["stapel"][0]["aktiv"] == 1


def test_import_zuruecknehmen_bevor_der_verkauf_gebucht_ist(c, angestossen):
    """Noch nicht nachgelaufen: die Rücknahme geht, der Verkauf wartet weiter auf seinen Zugang (dieselbe Frage)."""
    _verkauf_wartet(c)
    frage = _ueberverkauf(c)[0]["id"]
    s = _importieren(c)["stapel"]
    r = c.request("DELETE", f"/api/import/stapel/{s['id']}", json={"grund": "falsche Datei"})
    assert r.status_code == 200, r.text
    from lotwise.web.schutz import Nutzer
    nachlauf._lauf(c.app, Nutzer("muster", "muster", True, c.app.state.konfig.pfad / "nutzer" / "muster"),
                   {"laeuft": True, "nochmal": False, "laeufe": 0})
    assert _verkaeufe(c) == 0 and [x["id"] for x in _ueberverkauf(c)] == [frage]
    assert c.get("/api/status").json()["belege"]["wartend"] == 0


# --- nichts anstoßen, wenn es nichts zu tun gibt ------------------------------------------------------------------------

def test_schreiben_ohne_bestandsaenderung_stoesst_nichts_an(c, angestossen):
    _verkauf_wartet(c)
    assert c.put("/api/depots/eigen", json={"name": "Anders"}).status_code == 200
    assert angestossen == [] and c.get("/api/status").json()["belege"]["wartend"] == 0


def test_ohne_wartende_belege_kein_anstoss_und_kein_vormerken(c, angestossen):
    vorher = db.datenstand(c.con)
    r = c.post("/api/buchungen", json={"buchung": {"art": "kauf", "isin": NORD, "datum": "2026-03-02", "stueck": 20,
                                                   "netto": 500.0, "depot": "eigen"}})
    assert r.status_code == 201 and angestossen == [] and r.json()["datenstand"] == db.datenstand(c.con) == vorher + 1
    assert db.einstellung(c.con, "wartende_bis") is None


# --- (4) jede schreibende Route geht über den gemeinsamen Schreibweg ----------------------------------------------------

# bewusst neben `schreibend`: sucht erst im Netz, ohne die Schreibsperre zu halten, und schreibt dann unter schreibsperre
# (Vergleichsindex; berührt keine wartenden Belege)
AUSNAHMEN = {"/api/indizes/standard": "routen_indizes"}
# schreiben nur in meldungen.sqlite des Kontos (eigene Sperre, kein Datenstand, keine Bestände): weder `schreibend` noch
# eine Verbindung zur depot.sqlite; die Vorschau schreibt gar nichts
NUR_MELDUNGEN = {"/api/meldungen/wege", "/api/meldungen/wege/{wid}", "/api/meldungen/wege/{wid}/test", "/api/meldungen/regeln",
                 "/api/meldungen/regeln/{rid}", "/api/meldungen/regeln/{rid}/wieder",
                 "/api/meldungen/vorschau", "/api/meldungen/einstellungen", "/api/meldungen/server"}
# schreibt nur in konten.sqlite: Ein Verwalter bestätigt die Bedingungen der Kursquelle für den ganzen Server (kurse/tag/zustimmung.py).
# Kein Depot ändert sich, also gibt es weder einen neuen Datenstand noch wartende Belege, die der Schreibweg vormerken müsste
NUR_KONTEN = {"/api/kurse-tag/zustimmung", "/api/versionspruefung"}      # der Schalter der Versionsprüfung (betrieb/version.py)
KONTEN = ("/api/anmeldung/", "/api/konto/", "/api/konten", "/api/ki")      # Kontenverwaltung und Zugangsschlüssel: eigene Datenbank, keine Depotdaten


def _routen(app):
    stapel, aus = list(app.routes), []
    while stapel:
        r = stapel.pop()
        if isinstance(r, APIRoute):
            aus.append(r)
        elif hasattr(r, "original_router"):
            stapel += r.original_router.routes
    return aus


def _haengt_an(dependant, fn):
    return any(d.call is fn or _haengt_an(d, fn) for d in dependant.dependencies)


def test_jede_schreibende_route_schreibt_ueber_schreibend(c):
    """Nur der Schreibweg `schreibend` merkt wartende Belege vor und stößt den Nachlauf an. Eine neue schreibende Route, die
    an ihm vorbei schreibt (lesend, oeffne), fällt hier auf."""
    schreibende = [r for r in _routen(c.app) if r.methods & {"POST", "PUT", "PATCH", "DELETE"} and r.path.startswith("/api/")
                   and not r.path.startswith(KONTEN)]
    assert len(schreibende) > 20
    ohne = [r.path for r in schreibende if r.path not in AUSNAHMEN and r.path not in NUR_MELDUNGEN | NUR_KONTEN
            and not (_haengt_an(r.dependant, webapp.schreibend) or "asynccontextmanager(schreibend)" in inspect.getsource(r.endpoint))]
    assert ohne == []
    meldungen = [r for r in schreibende if r.path in NUR_MELDUNGEN | NUR_KONTEN]
    assert {r.path for r in meldungen} == NUR_MELDUNGEN | NUR_KONTEN
    assert not [r.path for r in meldungen if _haengt_an(r.dependant, webapp.schreibend) or "schreibend" in inspect.getsource(r.endpoint)]
    neben = [r.path for r in schreibende if _haengt_an(r.dependant, webapp.lesend) or "oeffne(" in inspect.getsource(r.endpoint)]
    assert neben == list(AUSNAHMEN)

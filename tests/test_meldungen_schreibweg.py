"""Meldungen kosten die Schreibwege nichts: ein POST /api/buchungen führt mit 20 aktiven Regeln genau so viele
SQL-Anweisungen aus wie ohne Regeln, und meldungen.sqlite wird dabei nicht einmal geöffnet. Gezählt über
set_trace_callback, keine Millisekunden. Nur erfundene Daten."""
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.meldungen import db as mdb, melder
from lotwise.web.schutz import Nutzer
from tests.attrappen_bote import BoteAttrappe
from tests import test_einlesen_muster as em
from tests.muster import depot as muster

BASIS = "http://testserver"
NORD = em.ISIN["nord"]


def _anweisungen(tmp_path, monkeypatch, regeln):
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    con = db.oeffnen(ms.datenbank(env))
    muster.papier(con, NORD, "Nord")
    con.close()
    app = ms.app(env)
    n = Nutzer("muster", "muster", True, app.state.konfig.pfad / "nutzer" / "muster")
    m = app.state.meldungen = melder.Melder(app, env={}, bote=BoteAttrappe(), nutzer_liste=lambda: [n], gesperrt=lambda: set())
    if regeln:
        mc = mdb.oeffnen(n)
        s = m.schluessel()
        mdb.schreibe(mc, lambda c: melder.weg_anlegen(c, n.id, s, "ntfy", "ntfys://erfunden_thema", "Weg", "prozente", m.jetzt_text()))
        for i in range(regeln):
            mdb.schreibe(mc, lambda c: c.execute("INSERT INTO regel(art, gruppe, angelegt) VALUES ('pruefpunkt_neu', 'daten', ?)",
                                                 (m.jetzt_text(),)))
        mc.close()
    gezaehlt, geoeffnet = [], []
    echt, echt_m = db.oeffnen, mdb.oeffnen

    def oeffnen(*a, **kw):
        c = echt(*a, **kw)
        c.set_trace_callback(lambda sql: gezaehlt.append(sql))
        return c
    monkeypatch.setattr(db, "oeffnen", oeffnen)
    monkeypatch.setattr(mdb, "oeffnen", lambda *a, **kw: geoeffnet.append(1) or echt_m(*a, **kw))
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.get("/api/depot")                       # erstes Öffnen (Schema, Indizes) nicht mitzählen
        gezaehlt.clear()
        r = c.post("/api/buchungen", json={"buchung": {"art": "kauf", "isin": NORD, "datum": "2026-03-02", "stueck": 20,
                                                       "netto": 500.0, "depot": "eigen"}})
        assert r.status_code == 201, r.text
    monkeypatch.undo()
    return len(gezaehlt), len(geoeffnet)


def test_gleiche_zahl_anweisungen_mit_und_ohne_20_regeln(tmp_path, monkeypatch):
    ohne = _anweisungen(tmp_path / "ohne", monkeypatch, 0)
    mit = _anweisungen(tmp_path / "mit", monkeypatch, 20)
    assert ohne[0] > 10 and ohne == mit and mit[1] == 0


@pytest.mark.parametrize("pfad", ["/api/depot", "/api/pruefliste"])
def test_lesewege_oeffnen_keine_meldungen(tmp_path, monkeypatch, pfad):
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    geoeffnet = []
    echt = mdb.oeffnen
    monkeypatch.setattr(mdb, "oeffnen", lambda *a, **kw: geoeffnet.append(1) or echt(*a, **kw))
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        assert c.get(pfad).status_code == 200
    assert geoeffnet == []

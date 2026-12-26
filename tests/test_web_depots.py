"""Routen Depots und Zuordnungen ändern (api_formate 16). Nur erfundene Daten."""
import pytest
from fastapi.testclient import TestClient

from tests import test_einlesen_muster as m
from tools import muster_server as ms

BASIS = "http://testserver"


@pytest.fixture
def c(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.app.state.lesen = m.lesen
        yield c


def _hoch(c, *ex):
    return c.post("/api/dokumente", files=[("dateien", (f"{i}.pdf", m.datei(e), "application/pdf")) for i, e in enumerate(ex)]).json()


def _nachlauf_fertig(c):
    import time
    for _ in range(200):
        if not any(z["laeuft"] for z in getattr(c.app.state, "nachlauf", {}).values()):
            return
        time.sleep(0.05)
    raise AssertionError("Nachlauf läuft noch")


def test_depots_liste_name_loeschen(c):
    d = c.get("/api/depots").json()
    assert d["anzahl"] >= 1 and {"id", "name", "nummern", "konten", "buchungen"} <= set(d["depots"][0])
    _hoch(c, m.abrechnung(depot="05", beleg="1"))
    p = next(x for x in c.get("/api/pruefliste").json()["pruefpunkte"] if x["unterart"] == "neues_depot")
    assert c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "depot_neu", "werte": {"name": "Versehen"}}).status_code == 200
    for x in c.get("/api/pruefliste").json()["pruefpunkte"]:
        if x["art"] == "unbekanntes_papier":
            c.post(f"/api/pruefliste/{x['id']}", json={"antwort": "anlegen", "werte": {"papier": {"name": "Nord AG"}}})
    neu = next(x for x in c.get("/api/depots").json()["depots"] if x["name"] == "Versehen")
    assert neu["nummern"] == ["…05"] and neu["buchungen"] == 1
    assert c.put(f"/api/depots/{neu['id']}", json={"name": "  Anders  "}).json()["depot"]["name"] == "Anders"
    assert c.put(f"/api/depots/{neu['id']}", json={"name": ""}).status_code == 422
    assert c.delete(f"/api/depots/{neu['id']}").json()["fehler"]["grund"] == "depot_mit_nummern"
    # Zuordnung ändern: Vorschau, dann ins erste Depot
    z = next(x for x in c.get("/api/einlesen/zuordnungen").json()["zuordnungen"] if x["ziel"] == neu["id"])
    erstes = next(x["id"] for x in c.get("/api/depots").json()["depots"] if x["id"] != neu["id"])
    v = c.put(f"/api/einlesen/zuordnungen/{z['id']}?vorschau=1", json={"ziel": erstes}).json()
    assert (v["belege"], v["buchungen"], v["vorschau"]) == (1, 1, True)
    r = c.put(f"/api/einlesen/zuordnungen/{z['id']}", json={"ziel": erstes})
    assert r.status_code == 200, r.text
    _nachlauf_fertig(c)                       # neu entschieden wird im Hintergrund (ein Nachlauf je Konto)
    liste = {x["id"]: x for x in c.get("/api/depots").json()["depots"]}
    assert liste[neu["id"]]["buchungen"] == 0 and liste[erstes]["buchungen"] == 1
    assert c.delete(f"/api/depots/{neu['id']}").json()["fehler"]["grund"] == "depot_mit_buchungen"   # außer Kraft gesetzte
    # freigeben: die Frage kommt wieder
    assert c.delete(f"/api/einlesen/zuordnungen/{z['id']}").status_code == 200
    _nachlauf_fertig(c)
    assert any(x["unterart"] == "neues_depot" for x in c.get("/api/pruefliste").json()["pruefpunkte"])
    assert c.put("/api/einlesen/zuordnungen/depot:000000000000", json={"ziel": None}).status_code == 404
    assert c.put(f"/api/einlesen/zuordnungen/{z['id']}", json={}).status_code == 400

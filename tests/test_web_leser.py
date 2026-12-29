"""Was beim Hochladen ankommt, wenn der Leser abstürzt, Unsinn antwortet oder die Datei etwas Aktives enthält: eine klare Antwort, nie ein Fehler 500."""
import muster_server as ms
import pytest
from fastapi.testclient import TestClient

from lotwise.lesen import kind
from tests.muster import pdf
from tests.test_lesen_aktive_inhalte import AKTIV
from tests.test_lesen_kind import _als_leser

BASIS = "https://depot.muster.test"


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def c(env):
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c


def hoch(c, daten):
    r = c.post("/api/dokumente", files=[("dateien", ("a.pdf", daten, "application/pdf"))])
    assert r.status_code == 200, r.text
    return r.json()["dateien"][0]


def _dateien(env):
    from pathlib import Path
    return {p.name for p in Path(env["LOTWISE_PFAD"]).rglob("*.pdf")}


@pytest.mark.parametrize("name", ["im_trailer", "feld_300_tief", "nirgends_genannt"])
def test_aktives_wird_nicht_gespeichert(c, env, name):
    vorher = _dateien(env)
    z = hoch(c, AKTIV[name])
    assert (z["ergebnis"], z["grund"]) == ("abgewiesen", "aktive Inhalte") and "dokument_id" not in z
    assert _dateien(env) == vorher


@pytest.mark.parametrize("einstieg,rest", [("_kind", b""), ("_kind_antwort", b"|[1]"), ("_kind_antwort", b"|" + b"[" * 2**18)])
def test_gescheiterter_leser_ist_eine_frage_und_haelt_niemanden_auf(c, monkeypatch, einstieg, rest):
    _als_leser(monkeypatch, einstieg)
    z = hoch(c, b"%PDF- SPAET" + rest)
    assert z["ergebnis"] == "pruefliste" and c.get(f"/api/dokumente/{z['dokument_id']}").json()["dokument"]["zustand"] == "fehler"
    r = c.get(f"/api/dokumente/{z['dokument_id']}/seite/1.png")          # das echte Zeichnen: kein lesbares PDF
    assert r.status_code == 500 and r.json()["fehler"]["code"] == "seitenbild"
    monkeypatch.undo()
    assert hoch(c, pdf.pdf(pdf.abrechnung(isin="ZZ00NORD0002")))["ergebnis"] == "neu_gebucht"
    assert kind.im_kind("seitenbild", pdf.pdf(pdf.abrechnung()), seite=1, dpi=20).startswith(b"\x89PNG")


def test_ungeprueftes_wird_nicht_gespeichert(c, env, monkeypatch):
    vorher = _dateien(env)
    _als_leser(monkeypatch)
    z = hoch(c, b"%PDF- frueh")
    assert (z["ergebnis"], z["grund"]) == ("abgewiesen", "nicht prüfbar") and _dateien(env) == vorher

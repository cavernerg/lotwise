"""Was die KI-Werkzeuge „offene Fragen“ nennen, ist dieselbe Zahl wie in der Oberfläche: ohne die Fragen, die sich von selbst lösen."""
import base64

import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.ki import folgen, rahmen, schreiben, zugang  # noqa: F401  (schreiben meldet die Werkzeuge an)
from lotwise.web import app as webapp
from tests import ki_hilfe as h
from tests import test_einlesen_muster as m

NORD = m.ISIN["nord"]


@pytest.fixture
def lage(tmp_path, monkeypatch):
    app = h.bauen(tmp_path, monkeypatch)
    app.state.lesen, app.state.netz = m.lesen, lambda *a, **k: None
    with TestClient(app, base_url=h.BASIS) as c:
        webapp.oeffne(app, webapp.Nutzer("1", "x", False, app.state.konten.nutzer_ordner(1))).close()
        con = db.oeffnen(app.state.konten.nutzer_ordner(1) / "depot.sqlite")
        assert c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": h.PW}, headers={"Origin": h.BASIS}).status_code == 200
        yield c, h.Ki(c, h.schluessel(app, "schreiben")), con
        con.close()


def _wartende(con):
    """Eine Frage, die sich von selbst löst, am ersten Kauf des Papiers und seinem Beleg."""
    papier = con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    buchung = con.execute("SELECT id FROM buchung WHERE papier_id = ? AND aktiv = 1 ORDER BY id", (papier,)).fetchone()[0]
    dok = con.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle, zustand) VALUES (?, 'w.pdf', 'w.pdf', 'upload', 'pruefung')", ("a" * 64,)).lastrowid
    ids = [con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, buchung_id, dokument_id, text) VALUES (?, ?, ?, ?, ?, ?, 'Erfunden')",
                       (art, unterart, f"probe:{unterart}", papier, buchung, dok)).lastrowid
           for art, unterart in (("rechenprobe", "devisenkurs_fehlt"), ("beleg_fehlt", None))]
    db.schreibe(con, lambda c: None)
    return buchung, dok, *ids


def test_zahl_der_offenen_fragen_wie_die_oberflaeche(lage):
    c, ki, con = lage
    buchung, dok, wartet, offen = _wartende(con)
    s = c.get("/api/status").json()["pruefliste"]
    z = ki("zustand")["pruefliste"]
    assert s["wartend"] == 1 and z["offen"] == s["offen"] - s["wartend"] and z["wartend"] == 1
    assert sum(z["je_art"].values()) == z["offen"] and "rechenprobe" not in z["je_art"] and z["neu_24h"] == s["neu_24h"] - 1
    p = ki("pruefliste", anzahl=200)
    assert sum(n for b, n in p["je_bereich"].items() if b != "wartend") == z["offen"] and p["je_bereich"]["wartend"] == 1
    d = c.get("/api/depot").json()["papiere"][NORD]
    for antwort in (ki("papier", papier=NORD), ki("buchung", buchung_id=buchung), ki("beleg", beleg_id=dok)):
        assert offen in antwort["offene_fragen"] and wartet not in antwort["offene_fragen"] and antwort["fragen_wartend"] == [wartet]
    assert len(ki("papier", papier=NORD)["offene_fragen"]) == d["offene_fragen"] - d["fragen_wartend"]


def test_neue_wartende_frage_ist_keine_neue_frage(lage):
    """Ein Verkauf ohne Bestand wartet auf den Kauf: Der Beleg ist da, zu beantworten ist nichts."""
    c, ki, con = lage
    inhalt = base64.b64encode(m.datei(m.abrechnung(art="verkauf", stueck="5000", datum="2026-03-02"))).decode()
    r = ki("beleg_hochladen", inhalt_base64=inhalt, dateiname="v.pdf")
    assert r["fragen_neu"] == [] and r["fragen_wartend"] == 1, r
    assert "fragen_offen" not in r["umfang"] and r["umfang"]["fragen_wartend"] == 1
    assert "nichts geändert" not in r.get("hinweis", "")

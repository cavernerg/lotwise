"""Ein Auszug, der nicht erfasst ist, steht auf der Seite „Umsätze“ als fehlend (GET /api/bankkonten fehlende_auszuege): ohne
gelesene Währung, mit offener Fassungsfrage, gescheitert. „Auszüge löschen“ nimmt sie mit; die Kennung eines Bankkontos lässt
sich nicht aus seiner Nummer errechnen. Alles erfunden."""
import hashlib

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.einlesen import annahme, bewegungen, nachtragen
from tests import test_einlesen_muster as m
from tests.test_bewegungen_identitaet import auszug

BASIS = "https://depot.muster.test"


@pytest.fixture
def welt(tmp_path):
    env = ms.umgebung(tmp_path, muster=False, basis_url=BASIS)
    con = db.oeffnen(ms.datenbank(env))

    def einlesen(*extrakte):
        n = con.execute("SELECT count(*) FROM dokument").fetchone()[0]
        r = annahme.einreichen(con, [(f"{n + i}.pdf", m.datei(e, salz=str(n + i))) for i, e in enumerate(extrakte)],
                               ms.datenbank(env).parent / "belege", lesen=m.lesen)
        return [z["dokument_id"] for z in r["dateien"]]
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c, con, einlesen
    con.close()


def _ohne_waehrung(**kw):
    e = auszug("2026-03-01", "2026-03-31", "3", 97, [("2026-03-05", -3, None)], waehrung=None, **kw)
    e["schluessel"]["kontoauszug"] = None
    e.update(urteil="pruefen", fehlend=["waehrung"], gruende=["fehlt: waehrung"])
    return e


def _drei(einlesen):
    return einlesen(auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None)]),
                    auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-06", -2, None)]),        # gleiche Nummer, anderer Inhalt
                    _ohne_waehrung())


def test_fehlende_auszuege_stehen_bei_den_bankkonten(welt, monkeypatch):
    c, con, einlesen = welt
    _, frage, ohne = _drei(einlesen)
    monkeypatch.setattr(bewegungen, "_ableiten", lambda *a: 1 / 0)
    gescheitert, = einlesen(auszug("2026-02-01", "2026-02-28", "2", 99, [("2026-02-05", -1, None)]))
    d = c.get("/api/bankkonten").json()
    konto = d["bankkonten"][0]["id"]
    zur = lambda dok: con.execute("SELECT min(id) FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'", (dok,)).fetchone()[0]
    assert d["fehlende_auszuege"] == [
        {"dokument_id": frage, "grund": "fassungsfrage", "nummer": "…07", "waehrung": "EUR", "bankkonto": konto, "von": "2026-01-01", "bis": "2026-01-31", "frage": zur(frage)},
        {"dokument_id": ohne, "grund": "ohne_waehrung", "nummer": "…07", "waehrung": None, "bankkonto": None, "von": "2026-03-01", "bis": "2026-03-31", "frage": zur(ohne)},
        {"dokument_id": gescheitert, "grund": "fehler", "nummer": "…07", "waehrung": "EUR", "bankkonto": konto, "von": "2026-02-01", "bis": "2026-02-28", "frage": None}]
    assert zur(frage) and zur(ohne)                                           # diese beiden sind da, nur eine Frage ist offen
    monkeypatch.undo()
    nachtragen.lauf(con)
    assert [x["dokument_id"] for x in c.get("/api/bankkonten").json()["fehlende_auszuege"]] == [frage, ohne]


def test_auszuege_loeschen_nimmt_auch_die_nicht_erfassten_mit(welt):
    c, con, einlesen = welt
    _drei(einlesen)
    konto = c.get("/api/bankkonten").json()["bankkonten"][0]["id"]
    v = c.put(f"/api/bankkonten/{konto}", params={"vorschau": 1}, json={"umfang": "aus", "auszuege_loeschen": True}).json()
    assert v["auszuege"] == {"anzahl": 3, "loeschbar": True, "gebucht": 0, "ohne_waehrung": 0}
    r = c.put(f"/api/bankkonten/{konto}", json={"umfang": "aus", "auszuege_loeschen": True}).json()
    assert r["geloescht"]["dokumente"] == 3 and con.execute("SELECT count(*) FROM dokument").fetchone()[0] == 0
    assert c.get("/api/bankkonten").json()["fehlende_auszuege"] == []


def test_auszug_ohne_waehrung_bleibt_solange_ein_anderes_waehrungskonto_sichtbar_ist(welt):
    """Unter der Nummer gibt es ein Euro- und ein Dollarkonto: zu welchem der Auszug ohne Währung gehört, ist offen. Er geht erst
    mit dem letzten der beiden, und die Vorschau nennt ihn."""
    c, con, einlesen = welt
    dollar = auszug("2026-01-01", "2026-01-31", "1", 5, [("2026-01-05", -1, None)], waehrung="USD")
    dollar["schluessel"]["kontoauszug"] = "9999999 07|USD|2026-01-01|2026-01-31|1"
    _drei(einlesen), einlesen(dollar)
    k = {b["waehrung"]: b["id"] for b in c.get("/api/bankkonten").json()["bankkonten"]}
    v = c.put(f"/api/bankkonten/{k['EUR']}", params={"vorschau": 1}, json={"umfang": "aus", "auszuege_loeschen": True}).json()
    assert v["auszuege"] == {"anzahl": 2, "loeschbar": True, "gebucht": 0, "ohne_waehrung": 1}
    assert c.put(f"/api/bankkonten/{k['EUR']}", json={"umfang": "aus", "auszuege_loeschen": True}).json()["geloescht"]["dokumente"] == 2
    assert c.put(f"/api/bankkonten/{k['USD']}", json={"umfang": "aus", "auszuege_loeschen": True}).json()["geloescht"]["dokumente"] == 2


def test_kennung_nicht_aus_der_nummer_zu_errechnen(welt):
    c, con, einlesen = welt
    _drei(einlesen)
    kennung = c.get("/api/bankkonten").json()["bankkonten"][0]["id"]
    for n in ("999999907", "9999999 07"):
        for text in (n, f"{n}|EUR", f"{n}EUR"):
            assert hashlib.sha256(text.encode()).hexdigest()[:12] not in kennung
    assert kennung == f"konto:{con.execute('SELECT id FROM bankkonto').fetchone()[0]}"
    assert c.get("/api/bewegungen", params={"konto": kennung}).json()["bewegungen"][0]["bankkonto"] == kennung

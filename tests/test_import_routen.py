"""Routen des Imports (api_formate 11a): Vorschau, Übernahme, Stapel, Vorlage; Konten getrennt, Gesamtexport mit gleichem /api/depot."""
import json

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise.kurse import quellen
from tests import test_einlesen_muster as em

BASIS = "https://depot.muster.test"
KOPF = "Datum;Art;ISIN;Stück;Betrag;Papiername\n"


def kein_netz(url):
    raise quellen.Abruffehler(None)


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


def client(env, nutzer="muster"):
    c = TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env, nutzer=nutzer))
    c.app.state.netz = kein_netz
    c.app.state.lesen = em.lesen
    return c


@pytest.fixture
def c(env):
    with client(env) as c:
        yield c


def senden(c, inhalt, name="datei.csv", vorschau=True, **felder):
    return c.post("/api/import" + ("?vorschau=1" if vorschau else ""), files={"datei": (name, inhalt)},
                  data={k: v if isinstance(v, str) else json.dumps(v) for k, v in felder.items()})


def test_vorschau_uebernahme_stapel_ruecknahme(env):
    with client(env, "zweit") as c:
        text = (KOPF + "2026-03-02;kauf;ZZ00NEUE0012;10;250;Neue Muster AG\n2026-03-04;kauf;ZZ00NEUE0012;zehn;1;\n").encode()
        v = senden(c, text)
        assert v.status_code == 200
        a = v.json()
        assert [z["ergebnis"] for z in a["zeilen"]] == ["papier_unbekannt", "nicht_lesbar"] and a["format"] == "lotwise"
        papiere = {z["nr"]: z["vorschlag"] for z in a["zeilen"] if z.get("vorschlag")}
        r = senden(c, text, vorschau=False, format="lotwise", auswahl=[2], datenstand=str(a["datenstand"]), papiere=papiere)
        assert r.status_code == 201, r.text
        s = r.json()["stapel"]
        assert s["buchungen"] == 1 and s["format"] == "lotwise" and r.json()["datenstand"] > a["datenstand"]
        assert senden(c, text).json()["schon_importiert"] == s["id"]
        assert c.get("/api/import/stapel").json() == {"stapel": [s], "anzahl": 1}
        d = c.request("DELETE", f"/api/import/stapel/{s['id']}", json={"grund": "falsche Datei"})
        assert d.status_code == 200 and d.json()["stapel"]["aktiv"] == 0
        assert c.request("DELETE", f"/api/import/stapel/{s['id']}").json()["fehler"]["grund"] == "schon_zurueckgenommen"
    # anderes Konto sieht den Stapel nicht
    with client(env) as m:
        assert m.get("/api/import/stapel").json()["anzahl"] == 0
        assert m.request("DELETE", f"/api/import/stapel/{s['id']}").status_code == 404


def test_fehler_der_uebernahme(c):
    text = (KOPF + "2026-03-02;kauf;ZZ00WELT0001;10;250;\n2026-03-05;verkauf;ZZ00WELT0001;100000;1;\n").encode()
    a = senden(c, text).json()
    assert a["ueberverkauf"] == [{"nr": 3, "fehlend": pytest.approx(a["ueberverkauf"][0]["fehlend"])}]
    r = senden(c, text, vorschau=False, auswahl=[2, 3], datenstand=str(a["datenstand"]))
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "ueberverkauf" and r.json()["fehler"]["ueberverkauf"][0]["nr"] == 3
    r = senden(c, text, vorschau=False, auswahl=[2], datenstand=str(a["datenstand"] - 1))
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "veraltet"
    assert senden(c, text, vorschau=False, auswahl=[2]).status_code == 400
    assert senden(c, text, vorschau=False, auswahl="{kaputt", datenstand="1").status_code == 400
    assert senden(c, text, format="unbekannt").status_code == 422
    assert senden(c, b"Spalte;Andere\n1;2\n").status_code == 422
    assert c.post("/api/import?vorschau=1", files={"anders": ("a.csv", b"x")}).status_code == 400


def test_fragen_und_antworten(c):
    text = (KOPF + "03/04/2026;kauf;ZZ00WELT0001;1.080;5000;\n").encode()
    a = senden(c, text).json()
    assert {f["frage"] for f in a["fragen"]} == {"datum"} and a["zeilen"][0]["ergebnis"] == "nicht_lesbar"
    a = senden(c, text, optionen={"datum": "tag_monat", "dezimal": "komma"}).json()
    assert a["fragen"] == [] and a["zeilen"][0]["buchung"]["stueck"] == 1080
    assert senden(c, text, optionen={"datum": "raten"}).status_code == 422


@pytest.mark.parametrize("sprache", ["de", "en"])
def test_vorlage_und_lotwise_export(c, sprache):
    r = c.get(f"/api/import/vorlage.csv?sprache={sprache}")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    assert r.content.startswith(b"\xef\xbb\xbf#") or r.content.startswith(b'\xef\xbb\xbf"#')
    e = c.get(f"/api/export/lotwise.csv?sprache={sprache}")
    assert e.headers["content-disposition"] == 'attachment; filename="lotwise.csv"'
    assert c.get("/api/import/lotwise.csv").status_code in (404, 405)
    assert e.status_code == 200 and e.headers["x-hinweise"] != "0"
    a = senden(c, e.content).json()
    assert a["format"] == "lotwise" and {z["ergebnis"] for z in a["zeilen"]} == {"schon_gebucht"}
    assert c.get("/api/import/vorlage.csv?sprache=fr").status_code == 422


def test_gesamtexport_in_leeres_konto_gibt_gleiches_depot(env):
    with client(env) as m:
        export = m.get("/api/export/gesamt.zip").content
        alt = m.get("/api/depot").json()
    with client(env, "zweit") as z:
        v = senden(z, export, name="gesamt.zip")
        assert v.status_code == 200 and v.json()["leer"] and v.json()["tabellen"]["buchung"] > 100
        r = senden(z, export, name="gesamt.zip", vorschau=False)
        assert r.status_code == 201, r.text
        neu = z.get("/api/depot").json()
        assert neu["datenstand"] > alt["datenstand"]
        assert {**neu, "datenstand": 0} == {**alt, "datenstand": 0}
        r = senden(z, export, name="gesamt.zip", vorschau=False)
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "nicht_leer"


def test_zip_der_belege_ueber_die_import_route(env, tmp_path):
    import io
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as zf:
        zf.writestr("a/../../abrechnung.pdf", em.datei(em.abrechnung()))
        zf.writestr("FEHLT.txt", "x")
    with client(env, "zweit") as z:
        v = senden(z, b.getvalue(), name="belege.zip")
        assert v.status_code == 200 and (v.json()["format"], v.json()["dateien"]) == ("belege", 2)
        r = senden(z, b.getvalue(), name="belege.zip", vorschau=False)
        assert r.status_code == 201 and [d["ergebnis"] for d in r.json()["dateien"]][1] == "abgewiesen"
        assert r.json()["dateien"][0]["datei"] == "abrechnung.pdf"
    assert not (tmp_path / "abrechnung.pdf").exists()


def test_zip_der_belege_sperrt_das_konto_nicht_beim_lesen(env):
    """Während ein PDF gelesen wird, ist die Schreibsperre des Kontos frei: andere Änderungen warten nicht darauf."""
    import io
    import zipfile

    from lotwise.web.app import schreibsperre
    b, gesperrt = io.BytesIO(), []
    with zipfile.ZipFile(b, "w") as zf:
        zf.writestr("a.pdf", em.datei(em.abrechnung()))
    with client(env) as c:
        def lesen(daten):
            gesperrt.append(schreibsperre(c.app, c.app.state.konfig.musternutzer).locked())
            return em.lesen(daten)
        c.app.state.lesen = lesen
        assert senden(c, b.getvalue(), name="belege.zip", vorschau=False).status_code == 201
    assert gesperrt == [False]


def test_ohne_anmeldung_nichts(env):
    with TestClient(ms.app(env), base_url=BASIS) as c:
        assert c.get("/api/import/stapel").status_code == 401
        assert c.get("/api/import/vorlage.csv").status_code == 401
        assert c.post("/api/import?vorschau=1", files={"datei": ("a.csv", b"x")}).status_code in (401, 403)

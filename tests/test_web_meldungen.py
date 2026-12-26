"""Routen der Meldungen (api_formate.md, Abschnitt Meldungen): Meldewege ohne Adresse in jeder Antwort, Regeln, Vorschau,
Verlauf, Einstellungen, erlaubte Server nur für Verwalter. Alles schreibt nur in meldungen.sqlite: Datenstand und ETag von
GET /api/depot bleiben. Bote als Attrappe, DNS als Attrappe, alle Tokens und Hosts erfunden."""
import json
import socket

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.meldungen import db as mdb, melder
from lotwise.web.schutz import Nutzer
from tests.attrappen_bote import BoteAttrappe

BASIS = "https://depot.muster.test"
TOKEN = "zzErfundenerToken0815qq"
OEFFENTLICH = "93.184.215.14"


def _dns(host, port, *a):
    ip = "172.16.1.20" if host.endswith(".intern.example.org") else OEFFENTLICH
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def lage(env):
    app = ms.app(env)
    nutzer = [Nutzer(n, n, n == "muster", app.state.konfig.pfad / "nutzer" / n) for n in ms.NUTZER]
    bote = BoteAttrappe()
    app.state.meldungen = melder.Melder(app, env={"LOTWISE_MELDUNG_SERVER": "ntfy.example.org"}, bote=bote,
                                        nutzer_liste=lambda: nutzer, gesperrt=lambda: set(), aufloesen=_dns)
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.bote = bote
        yield c


def _weg(c, **mehr):
    daten = {"dienst": "pushover", "felder": {"nutzer": "uErfunden1", "token": TOKEN}, "name": "Handy", **mehr}
    r = c.post("/api/meldungen/wege", json=daten)
    assert r.status_code == 201, r.text
    return r.json()["meldeweg"]


def test_meldeweg_anlegen_ohne_adresse_in_irgendeiner_antwort(lage, env):
    w = _weg(lage)
    assert w["stufe"] == "prozente" and w["zustand"] == "ok" and w["dienst"] == "pushover" and "adresse" not in w
    antworten = [lage.get("/api/meldungen"), lage.put(f"/api/meldungen/wege/{w['id']}", json={"name": "Neu", "stufe": "hinweis"}),
                 lage.post(f"/api/meldungen/wege/{w['id']}/test"), lage.get("/api/meldungen/verlauf"), lage.get("/api/status"),
                 lage.post("/api/meldungen/wege", json={"dienst": "apprise", "felder": {"adresse": f"json://10.20.30.1/{TOKEN}"}, "name": "x"}),
                 lage.put(f"/api/meldungen/wege/{w['id']}", json={"felder": {"nutzer": "uErfunden1", "token": TOKEN + "x"}})]
    for r in antworten:
        assert TOKEN not in r.text and "uErfunden1" not in r.text, r.request.url
    assert lage.bote.gesendet[0][0] == f"pover://uErfunden1@{TOKEN}"
    liste = lage.get("/api/meldungen").json()
    assert [x["name"] for x in liste["meldewege"]] == ["Neu"] and liste["meldewege"][0]["stufe"] == "hinweis"
    assert {d["dienst"] for d in liste["dienste"]} >= {"pushover", "ntfy", "gotify", "telegram", "mail", "apprise"}
    assert liste["server"] == ["ntfy.example.org:443"] and liste["einstellungen"]["ruhe_von"] == "22:00"


def test_testmeldung_mit_attrappe_und_hoechstens_einmal_je_minute(lage):
    w = _weg(lage)
    r = lage.post(f"/api/meldungen/wege/{w['id']}/test")
    assert r.status_code == 200 and r.json() == {"ok": True, "fehler": None}
    assert lage.post(f"/api/meldungen/wege/{w['id']}/test").status_code == 429
    lage.bote.fehlerklasse = "ZugangAbgelehnt"
    lage.app.state.meldungen.uhr = lambda: 4e9
    r = lage.post(f"/api/meldungen/wege/{w['id']}/test")
    assert r.json() == {"ok": False, "fehler": "zugang_abgelehnt"}


def test_testmeldung_im_trockenmodus(lage):
    w = _weg(lage)
    lage.app.state.meldungen.trocken = True
    assert lage.post(f"/api/meldungen/wege/{w['id']}/test").json() == {"ok": False, "fehler": "trocken"}
    assert lage.bote.aufrufe == 0


@pytest.mark.parametrize("daten, grund", [
    ({"dienst": "apprise", "felder": {"adresse": "json://10.20.30.1/x"}}, "server"),
    ({"dienst": "apprise", "felder": {"adresse": "json://169.254.169.254/latest"}}, "server"),
    ({"dienst": "apprise", "felder": {"adresse": "file:///etc/passwd"}}, "schema"),
    ({"dienst": "gotify", "felder": {"server": "gotify.intern.example.org", "token": "t"}}, "server"),
    ({"dienst": "ntfy", "felder": {"thema": "t", "server": "https://ntfy.example.org:2222"}}, "port"),
    ({"dienst": "apprise", "felder": {"adresse": "ntfy://10.0.0.5?mode=private&to=x"}}, "parameter"),
])
def test_nicht_erlaubtes_ziel_422(lage, daten, grund):
    r = lage.post("/api/meldungen/wege", json={**daten, "name": "x"})
    assert r.status_code == 422 and r.json()["fehler"]["code"] == "ziel_nicht_erlaubt" and r.json()["fehler"]["grund"] == grund
    assert lage.get("/api/meldungen").json()["meldewege"] == []


def test_eigener_server_auf_der_liste(lage):
    r = lage.post("/api/meldungen/wege", json={"dienst": "ntfy", "felder": {"thema": "erfunden", "server": "https://ntfy.example.org"},
                                               "name": "eigen", "stufe": "betraege"})
    assert r.status_code == 201 and r.json()["meldeweg"]["anzeige"].startswith("ntfy · ntfy.example.org")


def test_felder_fehlen_400_oder_422(lage):
    r = lage.post("/api/meldungen/wege", json={"dienst": "pushover", "felder": {"nutzer": "u"}, "name": "x"})
    assert r.status_code == 400 and "token" in r.json()["fehler"]["felder"]
    assert lage.post("/api/meldungen/wege", json={"dienst": "pushover", "felder": {"nutzer": "u", "token": "t"}, "name": "x",
                                                  "stufe": "alles"}).status_code == 400


def test_regeln_anlegen_pausieren_loeschen(lage):
    w = _weg(lage)
    r = lage.post("/api/meldungen/regeln", json={"art": "pruefpunkt_neu", "name": "Fragen", "wege": [w["id"]]})
    assert r.status_code == 201, r.text
    regel = r.json()["regel"]
    assert regel["zustand"] == "scharf" and regel["gruppe"] == "daten" and regel["wege"] == [w["id"]]
    r = lage.put(f"/api/meldungen/regeln/{regel['id']}", json={"pause": "1w"})
    assert r.json()["regel"]["zustand"] == "pausiert" and r.json()["regel"]["pause_bis"]
    r = lage.put(f"/api/meldungen/regeln/{regel['id']}", json={"pause": None})
    assert r.json()["regel"]["zustand"] == "scharf" and r.json()["regel"]["pause_bis"] is None
    assert lage.put(f"/api/meldungen/regeln/{regel['id']}", json={"pause": "morgen"}).status_code == 400
    assert lage.post("/api/meldungen/regeln", json={"art": "gibtsnicht"}).status_code == 400
    assert lage.post("/api/meldungen/regeln", json={"art": "abgleich", "wege": [99]}).status_code == 400
    assert lage.delete(f"/api/meldungen/regeln/{regel['id']}").status_code == 200
    assert lage.get("/api/meldungen").json()["regeln"] == []
    assert lage.delete(f"/api/meldungen/regeln/{regel['id']}").status_code == 404


def test_vorschau_in_allen_stufen(lage):
    r = lage.post("/api/meldungen/vorschau", json={"art": "pruefpunkt_neu", "name": "Fragen"})
    v = r.json()["vorschau"]
    assert set(v) == {"betraege", "prozente", "hinweis"} and v["hinweis"]["titel"] == "Lotwise" and v["prozente"]["titel"] == "Fragen"
    assert "wartet auf deine Antwort" in v["betraege"]["text"]


def test_verlauf_und_eine_meldung(lage):
    w = _weg(lage)
    rid = lage.post("/api/meldungen/regeln", json={"art": "pruefpunkt_neu"}).json()["regel"]["id"]
    m = lage.app.state.meldungen
    n = Nutzer("muster", "muster", True, lage.app.state.konfig.pfad / "nutzer" / "muster")
    from lotwise.meldungen import db as mdb
    con = mdb.oeffnen(n)
    aid = mdb.schreibe(con, lambda c: mdb.anlass(c, rid, "pruefpunkt:1", {"pruefpunkt_id": 1, "papier": "Erfundene AG"}, m.jetzt_text()))
    mdb.schreibe(con, lambda c: c.execute("INSERT INTO zustellung(ausgang_id, weg_id) VALUES (?, ?)", (aid, w["id"])))
    con.close()
    v = lage.get("/api/meldungen/verlauf").json()
    assert v["anzahl"] == 1 and v["seiten"] == 1
    e = v["meldungen"][0]
    assert e["id"] == aid and e["art"] == "pruefpunkt_neu" and "Erfundene AG" in e["text"] and e["ziel"] == {"art": "pruefpunkt", "id": 1}
    assert e["wege"] == [{"id": w["id"], "name": "Handy", "zustand": "wartet", "grund": None}] and e["gelesen"] is False
    assert lage.get("/api/meldungen").json()["ungelesen"] == 1
    assert lage.get(f"/api/meldungen/verlauf/{aid}").json()["meldung"]["id"] == aid
    assert lage.get("/api/meldungen").json()["ungelesen"] == 0
    assert lage.get("/api/meldungen/verlauf/9999").status_code == 404


def test_einstellungen(lage):
    r = lage.put("/api/meldungen/einstellungen", json={"ruhe_von": "21:30", "ruhe_bis": "06:00", "sammel_min": 10, "max_tag": 3, "aus": True})
    assert r.json()["einstellungen"] == {"ruhe_von": "21:30", "ruhe_bis": "06:00", "sammel_min": 10, "max_tag": 3, "aus": True, "kurse_tag": False}
    for falsch in ({"ruhe_von": "25:00"}, {"sammel_min": -1}, {"max_tag": 0}, {"aus": "ja"}, {"gibts": 1}):
        assert lage.put("/api/meldungen/einstellungen", json=falsch).status_code == 400, falsch


def test_server_nur_verwalter(lage, env):
    zweit = ms.kopfzeilen(env, nutzer="zweit")
    assert lage.get("/api/meldungen/server", headers=zweit).status_code == 403
    assert lage.put("/api/meldungen/server", json={"server": ["x.example.org"]}, headers=zweit).status_code == 403
    r = lage.put("/api/meldungen/server", json={"server": ["Gotify.intern.example.org:8443", "http://ntfy.example.org/ ntfy"]})
    assert r.status_code == 200 and r.json() == {"server": ["gotify.intern.example.org:8443", "ntfy.example.org:80 ntfy"],
                                                 "umgebung": ["ntfy.example.org:443"], "unlesbar": False}
    for falsch in ("x.example.org/pfad", "x.example.org gibtsnicht", "https://u:p@x.example.org", "2130706433"):
        assert lage.put("/api/meldungen/server", json={"server": [falsch]}).status_code == 400, falsch
    assert lage.get("/api/meldungen", headers=zweit).json()["server"] == ["ntfy.example.org:443", "gotify.intern.example.org:8443",
                                                                        "ntfy.example.org:80 ntfy"]
    r = lage.post("/api/meldungen/wege", headers=zweit, json={"dienst": "gotify", "name": "g",
                                                              "felder": {"server": "gotify.intern.example.org:8443", "token": "t"}})
    assert r.status_code == 201                      # Konten wählen aus der Liste; der Server darf im eigenen Netz liegen


def test_einen_server_erlauben_ergaenzt_die_liste(lage, env):
    lage.put("/api/meldungen/server", json={"server": ["a.example.org"]})
    r = lage.post("/api/meldungen/server", json={"server": "http://nas.intern.example.org:8080 ntfy"})
    assert r.status_code == 201 and r.json()["server"] == ["a.example.org:443", "nas.intern.example.org:8080 ntfy"]
    assert lage.post("/api/meldungen/server", json={"server": "nas.intern.example.org:8080 ntfy"}).json()["server"] == r.json()["server"]
    for falsch in ("", "a b c", "x.example.org,y.example.org", None, 7, ["x.example.org"]):
        assert lage.post("/api/meldungen/server", json={"server": falsch}).status_code == 400, falsch
    zweit = ms.kopfzeilen(env, nutzer="zweit")
    assert lage.post("/api/meldungen/server", json={"server": "x.example.org"}, headers=zweit).status_code == 403
    lage.put("/api/meldungen/server", json={"server": [f"s{i}.example.org" for i in range(50)]})
    assert lage.post("/api/meldungen/server", json={"server": "zuviel.example.org"}).status_code == 400
    assert len(lage.get("/api/meldungen/server").json()["server"]) == 50


def test_unlesbare_serverliste_hinweis_und_nichts_wird_ueberschrieben(lage):
    datei = lage.app.state.konfig.pfad / "meldungen-server.json"
    datei.write_bytes(b"{kaputt")
    d = lage.get("/api/meldungen").json()
    assert d["liste_unlesbar"] is True and d["verwalter"] is True and d["server"] == ["ntfy.example.org:443"]
    assert lage.get("/api/meldungen/server").json() == {"server": [], "umgebung": ["ntfy.example.org:443"], "unlesbar": True}
    r = lage.put("/api/meldungen/server", json={"server": ["x.example.org"]})
    assert r.status_code == 409 and r.json()["fehler"]["code"] == "liste_unlesbar" and datei.read_bytes() == b"{kaputt"
    r = lage.post("/api/meldungen/wege", json={"dienst": "gotify", "name": "g", "felder": {"server": "x.example.org", "token": "t"}})
    assert r.status_code == 422 and r.json()["fehler"]["grund"] == "liste" and "server" not in r.json()["fehler"]


def test_ablehnung_nennt_name_und_port_und_eintrag_gilt_je_dienst(lage):
    gotify = {"dienst": "gotify", "name": "g", "felder": {"server": "http://nas.intern.example.org:8080", "token": TOKEN}}
    f = lage.post("/api/meldungen/wege", json=gotify).json()["fehler"]
    assert f["grund"] == "server" and f["server"] == "nas.intern.example.org:8080 gotify" and TOKEN not in str(f)
    lage.put("/api/meldungen/server", json={"server": ["nas.intern.example.org:8080 ntfy", "nas.intern.example.org gotify"]})
    assert lage.post("/api/meldungen/wege", json=gotify).json()["fehler"]["grund"] == "port"
    lage.put("/api/meldungen/server", json={"server": [f["server"]]})
    f = lage.post("/api/meldungen/wege", json=gotify).json()["fehler"]                # der Server ist erlaubt, aber nur mit TLS
    assert (f["grund"], f["server"], f["ohne_tls"]) == ("tls", "nas.intern.example.org:8080 gotify", True)
    lage.put("/api/meldungen/server", json={"server": [f["server"] + " ohne-tls"]})
    assert lage.post("/api/meldungen/wege", json=gotify).status_code == 201


def test_angaben_eines_servers_setzt_nur_ein_verwalter(lage, env):
    """Ohne TLS und ohne Zertifikatsprüfung: Vorgabe aus; ein gewöhnliches Konto setzt sie auf keinem Weg."""
    zweit = ms.kopfzeilen(env, nutzer="zweit")
    server = "nas.intern.example.org:8080 gotify"
    alles = {"server": server, "ohne_tls": True, "zertifikat_ungeprueft": True}
    assert lage.post("/api/meldungen/server", json=alles, headers=zweit).status_code == 403
    assert lage.put("/api/meldungen/server", json={"server": [server + " ohne-tls"]}, headers=zweit).status_code == 403
    assert lage.post("/api/meldungen/server", json={"server": server}).json()["server"] == [server]
    gotify = {"dienst": "gotify", "name": "g", "felder": {"server": "http://nas.intern.example.org:8080", "token": TOKEN}}
    for kopf in ({}, zweit):
        for mehr in ({}, {"ohne_tls": True, "zertifikat_ungeprueft": True}):
            assert lage.post("/api/meldungen/wege", json={**gotify, **mehr}, headers=kopf).json()["fehler"]["grund"] == "tls"
            felder = {**gotify["felder"], **mehr, "verify": "no"}
            assert lage.post("/api/meldungen/wege", json={**gotify, "felder": felder}, headers=kopf).json()["fehler"]["grund"] == "tls"
    assert lage.get("/api/meldungen/server").json()["server"] == [server]
    assert lage.post("/api/meldungen/server", json={"server": server, "ohne_tls": "ja"}).status_code == 400
    assert lage.post("/api/meldungen/server", json={"server": server, "ohne_tls": True}).json()["server"] == [server + " ohne-tls"]
    assert lage.post("/api/meldungen/server", json={"server": server, "zertifikat_ungeprueft": True}).json()["server"] == \
        [server + " ohne-tls zertifikat-ungeprueft"]                                # ergänzt denselben Eintrag, kein zweiter
    for kopf in ({}, zweit):                                                          # danach darf ihn jedes Konto benutzen
        assert lage.post("/api/meldungen/wege", json=gotify, headers=kopf).status_code == 201


def test_ohne_tls_nie_ins_internet(lage):
    lage.put("/api/meldungen/server", json={"server": ["gotify.example.org:80 ohne-tls"]})
    r = lage.post("/api/meldungen/wege", json={"dienst": "gotify", "name": "g", "felder": {"server": "http://gotify.example.org", "token": TOKEN}})
    assert r.status_code == 422 and r.json()["fehler"]["grund"] == "tls_netz"


@pytest.mark.parametrize("adresse", ["jsons://ntfy.example.org/x?method=PUT", "forms://ntfy.example.org/x?+X-A=1", "ntfys://ntfy.example.org/t"])
def test_freie_adresse_auf_eigenen_server_nur_verwalter(lage, env, adresse):
    daten = {"dienst": "apprise", "name": "x", "felder": {"adresse": adresse}}
    r = lage.post("/api/meldungen/wege", json=daten, headers=ms.kopfzeilen(env, nutzer="zweit"))
    assert r.status_code == 422 and r.json()["fehler"]["grund"] == "verwalter" and "server" not in r.json()["fehler"]
    assert lage.post("/api/meldungen/wege", json=daten).status_code == 201


def test_konto_a_sieht_nichts_von_konto_b(lage, env):
    w = _weg(lage)
    rid = lage.post("/api/meldungen/regeln", json={"art": "abgleich"}).json()["regel"]["id"]
    zweit = ms.kopfzeilen(env, nutzer="zweit")
    d = lage.get("/api/meldungen", headers=zweit).json()
    assert d["meldewege"] == [] and d["regeln"] == []
    assert lage.put(f"/api/meldungen/wege/{w['id']}", json={"name": "x"}, headers=zweit).status_code == 404
    assert lage.delete(f"/api/meldungen/wege/{w['id']}", headers=zweit).status_code == 404
    assert lage.post(f"/api/meldungen/wege/{w['id']}/test", headers=zweit).status_code == 404
    assert lage.delete(f"/api/meldungen/regeln/{rid}", headers=zweit).status_code == 404
    assert lage.get("/api/meldungen").json()["meldewege"][0]["name"] == "Handy"


def test_falscher_schluessel_zugangsdaten_neu_eingeben(lage):
    w = _weg(lage)
    (lage.app.state.konfig.pfad / "geheim" / "meldewege.schluessel").write_text("ab" * 32)
    x = lage.get("/api/meldungen").json()["meldewege"][0]
    assert x["zustand"] == "zugang_neu"
    assert lage.post(f"/api/meldungen/wege/{w['id']}/test").json() == {"ok": False, "fehler": "zugangsdaten"}
    r = lage.put(f"/api/meldungen/wege/{w['id']}", json={"felder": {"nutzer": "uErfunden1", "token": TOKEN}})
    assert r.json()["meldeweg"]["zustand"] == "ok"


def test_kaputte_schluesseldatei_wird_benannt(lage):
    _weg(lage)
    (lage.app.state.konfig.pfad / "geheim" / "meldewege.schluessel").write_text("")
    for r in (lage.get("/api/meldungen"), lage.post("/api/meldungen/wege/1/test")):
        f = r.json()["fehler"]
        assert r.status_code == 409 and f["code"] == "schluessel_unlesbar" and "geheim/meldewege.schluessel" in f["text"]


@pytest.mark.parametrize("zahl", [10**6 + 1, 2**63, 10**40])
def test_riesige_zahlen_werden_sauber_abgelehnt(lage, zahl):
    _weg(lage)
    antworten = [lage.get(f"/api/meldungen/verlauf?seite={zahl}")]
    if zahl >= 2**63:                                 # mehr, als die Datenbank als Nummer kennt
        rid = lage.post("/api/meldungen/regeln", json={"art": "abgleich"}).json()["regel"]["id"]
        antworten += [lage.get(f"/api/meldungen/verlauf/{zahl}"), lage.put(f"/api/meldungen/wege/{zahl}", json={}),
                      lage.delete(f"/api/meldungen/wege/{zahl}"), lage.post(f"/api/meldungen/wege/{zahl}/test"),
                      lage.put(f"/api/meldungen/regeln/{zahl}", json={}), lage.delete(f"/api/meldungen/regeln/{zahl}"),
                      lage.put(f"/api/meldungen/regeln/{rid}", json={"wege": [zahl]}),
                      lage.post("/api/meldungen/regeln", json={"art": "abgleich", "wege": [zahl]})]
    for r in antworten:
        assert r.status_code == 400 and r.json()["fehler"]["code"] == "ungueltig", (r.request.method, r.request.url, r.text)
    assert lage.get("/api/meldungen/verlauf?seite=1000000").json()["meldungen"] == []


def test_datenstand_und_etag_bleiben(lage, env):
    con = db.oeffnen(ms.datenbank(env))
    vorher = db.datenstand(con)
    etag = lage.get("/api/depot").headers["etag"]
    w = _weg(lage)
    rid = lage.post("/api/meldungen/regeln", json={"art": "beleg_gebucht"}).json()["regel"]["id"]
    lage.put(f"/api/meldungen/regeln/{rid}", json={"pause": "1d"})
    lage.post(f"/api/meldungen/wege/{w['id']}/test")
    lage.put("/api/meldungen/einstellungen", json={"max_tag": 4})
    lage.post("/api/meldungen/vorschau", json={"art": "abgleich"})
    lage.put("/api/meldungen/server", json={"server": ["ntfy.example.org"]})
    lage.delete(f"/api/meldungen/regeln/{rid}")
    lage.delete(f"/api/meldungen/wege/{w['id']}")
    assert db.datenstand(con) == vorher and lage.get("/api/depot").headers["etag"] == etag
    con.close()


def test_schreiben_nur_mit_passendem_origin(lage, env):
    ohne = {"X-Test-Nutzer": "muster"}
    assert lage.post("/api/meldungen/wege", json={}, headers={**ohne, "Origin": "https://fremd.example.org"}).status_code == 403
    assert lage.put("/api/meldungen/einstellungen", json={"aus": True}, headers={**ohne, "Origin": "https://fremd.example.org"}).status_code == 403


def test_abgeschaltet_404(env):
    app = ms.app(env)
    app.state.meldungen = melder.Melder(app, env={"LOTWISE_MELDUNGEN": "aus"}, bote=BoteAttrappe(), nutzer_liste=lambda: [])
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        for methode, pfad in (("GET", "/api/meldungen"), ("POST", "/api/meldungen/wege"), ("GET", "/api/meldungen/verlauf"),
                              ("PUT", "/api/meldungen/einstellungen"), ("GET", "/api/meldungen/server")):
            assert c.request(methode, pfad, json={}).status_code == 404, pfad


def test_get_legt_keine_datei_an(lage, env):
    assert lage.get("/api/meldungen", headers=ms.kopfzeilen(env, nutzer="zweit")).json()["meldewege"] == []
    assert lage.get("/api/meldungen/verlauf", headers=ms.kopfzeilen(env, nutzer="zweit")).json()["anzahl"] == 0
    assert not (lage.app.state.konfig.pfad / "nutzer" / "zweit" / "meldungen.sqlite").exists()


def test_meldewege_und_regel_mit_json_fehlern(lage):
    assert lage.post("/api/meldungen/wege", content=b"kaputt", headers={"content-type": "application/json"}).status_code == 400
    assert lage.put("/api/meldungen/wege/abc", json={}).status_code in (404, 422, 400)
    assert json.loads(lage.get("/api/meldungen").text)["regeln"] == []


@pytest.mark.parametrize("abstellen", ["aus", "weg", "pause", "loeschen"])
def test_abstellen_laesst_wartendes_verfallen_mit_vermerk(lage, abstellen):
    """Über die Schnittstelle: danach steht im Verlauf je Meldeweg „verfallen“, und Einschalten holt nichts nach."""
    w = _weg(lage)
    regel = lage.post("/api/meldungen/regeln", json={"art": "pruefpunkt_neu", "wege": [w["id"]]}).json()["regel"]
    m = lage.app.state.meldungen
    n = m.nutzer_liste()[0]
    con = mdb.oeffnen(n)

    def warten(c):
        a = mdb.anlass(c, regel["id"], "pruefpunkt:1:x", {}, m.jetzt_text())
        c.execute("INSERT INTO zustellung(ausgang_id, weg_id) VALUES (?, ?)", (a, w["id"]))
    mdb.schreibe(con, warten)
    con.close()
    schalten = {"aus": lambda an: lage.put("/api/meldungen/einstellungen", json={"aus": not an}),
                "weg": lambda an: lage.put(f"/api/meldungen/wege/{w['id']}", json={"aktiv": an}),
                "pause": lambda an: lage.put(f"/api/meldungen/regeln/{regel['id']}", json={"pause": None if an else "1d"}),
                "loeschen": lambda an: None if an else lage.delete(f"/api/meldungen/regeln/{regel['id']}")}[abstellen]
    schalten(False)
    e = lage.get("/api/meldungen/verlauf").json()["meldungen"][0]
    assert e["zustand"] == "ausgelassen" and [(x["zustand"], x["grund"]) for x in e["wege"]] == [("verfallen", "abgestellt")]
    schalten(True)
    m.uhr = lambda: 4e9
    m.senden_lauf()
    assert lage.bote.aufrufe == 0


def test_testmeldung_bei_allen_meldungen_aus(lage):
    w = _weg(lage)
    lage.put("/api/meldungen/einstellungen", json={"aus": True})
    assert lage.post(f"/api/meldungen/wege/{w['id']}/test").json() == {"ok": False, "fehler": "abgestellt"}


@pytest.mark.parametrize("daten, status", [
    ({"wege": [1, 1]}, 200), ({"pause": "9999-12-31"}, 400), ({"pause": ["1d"]}, 400), ({"pause": {"a": 1}}, 400),
    ({"name": "x\ud800"}, 400), ({"name": "x\ny"}, 400)])
def test_regel_aendern_mit_ungewoehnlichen_eingaben(lage, daten, status):
    _weg(lage)
    rid = lage.post("/api/meldungen/regeln", json={"art": "abgleich"}).json()["regel"]["id"]
    kopf = {"content-type": "application/json"}
    r = lage.put(f"/api/meldungen/regeln/{rid}", content=json.dumps(daten), headers=kopf)
    assert r.status_code == status, r.text
    if status == 200:
        assert r.json()["regel"]["wege"] == [1]
    if "name" in daten:                                    # derselbe Name geht auch sonst nirgends durch
        neu = {"art": "abgleich", **daten}
        assert lage.post("/api/meldungen/regeln", content=json.dumps(neu), headers=kopf).status_code == 400
        assert lage.post("/api/meldungen/vorschau", content=json.dumps(neu), headers=kopf).status_code == 400
        weg = {"dienst": "pushover", "felder": {"nutzer": "u", "token": "t"}, **daten}
        assert lage.post("/api/meldungen/wege", content=json.dumps(weg), headers=kopf).status_code == 400
        assert lage.put("/api/meldungen/wege/1", content=json.dumps(daten), headers=kopf).status_code == 400


def test_felder_eines_meldewegs_mit_ungueltigem_zeichen(lage):
    weg = {"dienst": "pushover", "felder": {"nutzer": "u\ud800", "token": "t"}, "name": "x"}
    r = lage.post("/api/meldungen/wege", content=json.dumps(weg), headers={"content-type": "application/json"})
    assert r.status_code == 400


@pytest.mark.parametrize("wert", [["ntfy"], {"a": 1}, 7])
def test_art_und_dienst_sind_text(lage, wert):
    assert lage.post("/api/meldungen/regeln", json={"art": wert}).status_code == 400
    assert lage.post("/api/meldungen/vorschau", json={"art": wert}).status_code == 400
    assert lage.post("/api/meldungen/wege", json={"dienst": wert, "name": "x", "felder": {}}).status_code == 400


def test_einmalig_nur_wo_es_wirkt(lage):
    liste = lage.get("/api/meldungen").json()["arten"]
    arten, ziele = ({a["art"]: a[x] for a in liste} for x in ("einmalig", "ziele"))
    assert arten["kurse_veraltet"] is True and arten["beleg_gebucht"] is False
    for art, geht in arten.items():
        ziel = {} if "alle" in ziele[art] else {"ziel": "papier", "ziel_id": _papier(lage)["isin"]}
        r = lage.post("/api/meldungen/regeln", json={"art": art, "einmalig": True, **ziel})
        assert (r.status_code == 201 and r.json()["regel"]["einmalig"]) if geht else r.status_code == 400, art
        if not geht:
            assert r.json()["fehler"]["felder"] == {"einmalig": "ungueltig"}
    assert lage.post("/api/meldungen/regeln", json={"art": "kurse_veraltet", "einmalig": "ja"}).status_code == 400


# --- Regeln zu einem Papier oder Kauf ---
def _papier(lage):
    return next(p for p in lage.get("/api/papiere").json()["papiere"] if p["bestand"] > 0 and p["kursstand"])


def test_kursregel_ueber_die_route_mit_vorbelegung(lage):
    p = _papier(lage)
    ziel = {"art": "kurs_marke", "ziel": "papier", "ziel_id": p["isin"]}
    r = lage.post("/api/meldungen/vorschau", json=ziel).json()                       # ohne Marke: der letzte Kurs
    assert r["parameter"]["marke"] > 0 and r["parameter"]["papier"] == p["name"] and r["parameter"]["abstand"] == 2
    assert p["name"] in r["vorschau"]["prozente"]["text"] and "deiner Marke" in r["vorschau"]["prozente"]["text"]
    assert p["name"] not in r["vorschau"]["hinweis"]["text"]
    r = lage.post("/api/meldungen/regeln", json={**ziel, "parameter": {"marke": 123.4, "richtung": "unter"}, "einmalig": True})
    regel = r.json()["regel"]
    assert r.status_code == 201 and (regel["ziel"], regel["ziel_id"], regel["gruppe"], regel["einmalig"]) == ("papier", p["isin"], "kurs", True)
    assert regel["parameter"]["marke"] == 123.4 and regel["parameter"]["papier"] == p["name"]


@pytest.mark.parametrize("daten", [
    {"art": "kurs_marke"}, {"art": "kurs_marke", "ziel": "papier", "ziel_id": "ZZ00FEHLT003"}, {"art": "kurs_marke", "ziel": "papier", "ziel_id": {"a": 1}},
    {"art": "kurs_marke", "ziel": ["papier"], "ziel_id": "x"}, {"art": "kurs_tag", "ziel": "papier", "ziel_id": 5}, {"art": "kauf_jahrestag", "ziel": "kauf", "ziel_id": 10**30},
    {"art": "abgleich", "parameter": {"marke": 5}}, {"art": "abgleich", "parameter": [1]}, {"art": "ertrag_eingang", "parameter": {"x": 1}},
    {"art": "ertrag_eingang", "ziel": "kauf", "ziel_id": "1"}])
def test_regel_mit_falschem_ziel_oder_parametern_wird_abgelehnt(lage, daten):
    for route in ("regeln", "vorschau"):
        assert lage.post(f"/api/meldungen/{route}", json=daten).status_code == 400, route
    assert lage.get("/api/meldungen").json()["regeln"] == []


def test_vorschau_kennt_jede_art(lage):
    p = _papier(lage)
    for a in lage.get("/api/meldungen").json()["arten"]:
        ziel = {} if "alle" in a["ziele"] else {"ziel": "papier", "ziel_id": p["isin"]}
        r = lage.post("/api/meldungen/vorschau", json={"art": a["art"], **ziel})
        assert r.status_code == 200 and "None" not in r.text and "Neue Meldung in Lotwise" not in r.text, a


def test_geloeschte_regel_kommt_ganz_zurueck(lage):
    """„Rückgängig“ nach dem Löschen: dieselbe Regel mit Name, Empfängern, Zustand, Zähler und Verlauf, nicht eine neue."""
    wid, zweite = _weg(lage)["id"], _weg(lage, name="Zweites")["id"]
    regel = lage.post("/api/meldungen/regeln", json={"art": "pruefpunkt_neu", "name": "Erfunden", "wege": [zweite]}).json()["regel"]
    rid, n = regel["id"], Nutzer("muster", "muster", True, lage.app.state.konfig.pfad / "nutzer" / "muster")
    con = mdb.oeffnen(n)
    aid = mdb.schreibe(con, lambda c: (c.execute("UPDATE regel SET ausloesungen = 3, merk = '{\"bis\": \"2026-01-01\"}' WHERE id = ?", (rid,)),
                                       mdb.anlass(c, rid, "probe:1", {}, lage.app.state.meldungen.jetzt_text(), art="pruefpunkt_neu", gruppe="daten"))[1])
    vorher = dict(con.execute("SELECT * FROM regel WHERE id = ?", (rid,)).fetchone())
    assert wid and lage.delete(f"/api/meldungen/regeln/{rid}").status_code == 200
    r = lage.post(f"/api/meldungen/regeln/{rid}/wieder")
    assert r.status_code == 200, r.text
    assert r.json()["regel"]["id"] == rid and r.json()["regel"]["wege"] == [zweite] and r.json()["regel"]["ausloesungen"] == 3
    assert dict(con.execute("SELECT * FROM regel WHERE id = ?", (rid,)).fetchone()) == vorher
    assert con.execute("SELECT regel_id FROM ausgang WHERE id = ?", (aid,)).fetchone()[0] == rid
    assert lage.post(f"/api/meldungen/regeln/{rid}/wieder").status_code == 404                  # nur einmal
    con.close()


def test_geloeschte_regel_neben_neuer_mit_gleicher_nummer(lage):
    """Inzwischen hat eine neue Regel ihre Nummer, und ihr Empfänger ist weg: zurück kommt sie trotzdem, mit eigener Nummer."""
    wid = _weg(lage)["id"]
    rid = lage.post("/api/meldungen/regeln", json={"art": "pruefpunkt_neu", "name": "Alt", "wege": [wid]}).json()["regel"]["id"]
    assert lage.post(f"/api/meldungen/regeln/{rid}/wieder").status_code == 404                  # nicht gelöscht
    lage.delete(f"/api/meldungen/regeln/{rid}")
    lage.delete(f"/api/meldungen/wege/{wid}")
    assert lage.post("/api/meldungen/regeln", json={"art": "pruefpunkt_neu", "name": "Neu"}).json()["regel"]["id"] == rid
    r = lage.post(f"/api/meldungen/regeln/{rid}/wieder")
    assert r.status_code == 200 and r.json()["regel"]["id"] != rid and r.json()["regel"]["wege"] == []
    assert sorted(x["name"] for x in lage.get("/api/meldungen").json()["regeln"]) == ["Alt", "Neu"]

"""Routen Dokumente, Prüfliste, Belege verknüpfen (api_formate 4, 5, 6) und Auswahllisten der Papier-Routen, im echten App-Aufbau."""
import hashlib
import json
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from tests import test_einlesen_muster as m

BASIS = "https://depot.muster.test"


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def c(env):
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c


@pytest.fixture
def con(env):
    con = db.oeffnen(ms.datenbank(env))
    yield con
    con.close()


# --- Papiere: art und anlageklasse nur aus den festen Listen, land und branche frei ---

@pytest.mark.parametrize("feld, wert, status", [("art", "Quatsch", 422), ("anlageklasse", "Quatsch", 422), ("art", "Aktie", 200),
                                                ("land", "Atlantis", 200), ("branche", "Raumfahrt", 200)])
def test_papier_aendern_auswahllisten(c, feld, wert, status):
    r = c.put("/api/papiere/ZZ00NORD0002", json={"felder": {feld: wert}})
    assert r.status_code == status, r.json()
    if status == 422:
        assert r.json()["fehler"]["felder"] == {feld: "nicht in der Auswahlliste"}


@pytest.mark.parametrize("feld, wert, status", [("art", "Quatsch", 422), ("anlageklasse", "Quatsch", 422), ("land", "Atlantis", 201)])
def test_papier_anlegen_auswahllisten(c, feld, wert, status):
    r = c.post("/api/papiere", json={"papier": {"isin": "ZZ00NEUE0012", feld: wert}})
    assert r.status_code == status, r.json()


# --- Dokumente ---

def hoch(c, *dateien, **kw):
    return c.post("/api/dokumente", files=[("dateien", (n, d, "application/pdf")) for n, d in dateien], **kw)


@pytest.fixture
def ersatz(c):
    c.app.state.lesen = m.lesen
    return c


def test_hochladen_acht_ergebnisse_form(ersatz, con):
    c = ersatz
    r = hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9001"))), ("b.txt", b"nein"),
             ("c.pdf", m.datei(belegart="serienbrief")))
    assert r.status_code == 200, r.text
    j = r.json()
    assert [d["ergebnis"] for d in j["dateien"]] == ["neu_gebucht", "abgewiesen", "pruefliste"]
    assert j["summen"]["neu_gebucht"] == 1 and j["datenstand"] == db.datenstand(con)
    assert set(j["dateien"][0]) == {"datei", "ergebnis", "dokument_id", "buchungen"}
    d = c.get(f"/api/dokumente/{j['dateien'][0]['dokument_id']}").json()
    assert d["dokument"]["zustand"] == "gebucht" and d["schluessel"] == ["abr:9001"]
    assert d["extrakte"][0]["daten"]["vorgaenge"][0]["fundstellen"]["isin"]["rechteck"] == [10.0, 20.0, 30.0, 40.0]
    assert "rechtecke" not in d["extrakte"][0]["daten"]
    assert d["extrakte"][0]["daten"]["depot_nummer"] == "…01" and d["extrakte"][0]["daten"]["vorgaenge"][0]["buchungskonto"] == "…01"
    assert "9999999" not in r.text + str(d)
    liste = c.get("/api/dokumente?zustand=gebucht").json()
    assert j["dateien"][0]["dokument_id"] in [x["id"] for x in liste["dokumente"]]


def test_datei_nur_im_eigenen_konto(ersatz, env):
    c = ersatz
    daten = m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9002"))
    dok = hoch(c, ("a.pdf", daten)).json()["dateien"][0]["dokument_id"]
    r = c.get(f"/api/dokumente/{dok}/datei")
    assert r.status_code == 200 and r.content == daten
    assert r.headers["content-security-policy"] == "sandbox" and r.headers["x-content-type-options"] == "nosniff"
    fremd = c.get(f"/api/dokumente/{dok}/datei", headers=ms.kopfzeilen(env, nutzer="zweit"))
    assert fremd.status_code == 404
    assert c.get(f"/api/dokumente/{dok}", headers=ms.kopfzeilen(env, nutzer="zweit")).status_code == 404
    assert c.get(f"/api/dokumente/{dok}/seite/1.png", headers=ms.kopfzeilen(env, nutzer="zweit")).status_code == 404


def test_seitenbild_echtes_pdf(c):
    from tests.muster import pdf
    r = hoch(c, ("echt.pdf", pdf.pdf(pdf.abrechnung(isin="ZZ00NORD0002"))))
    dok = r.json()["dateien"][0]["dokument_id"]
    png = c.get(f"/api/dokumente/{dok}/seite/1.png")
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG") and png.headers["content-type"] == "image/png"
    assert c.get(f"/api/dokumente/{dok}/seite/2.png").status_code == 404


class _Kind:
    """Zeichnender Prozess, der der Reihe nach so endet, wie der Test es sagt (Fehler werfen, sonst Bild)."""
    def __init__(self, *enden):
        self.enden, self.rufe = list(enden), 0

    def __call__(self, auftrag, daten, **kw):
        self.rufe += 1
        ende = self.enden.pop(0) if self.enden else b"\x89PNG"
        if isinstance(ende, Exception):
            raise ende
        return ende


@pytest.mark.parametrize("fehler, rufe", [(lambda k: k.KindFehler("abbruch", 0xC0000142), 2), (lambda k: k.KindFehler("abbruch", 1), 2), (lambda k: OSError("kein Speicher"), 2),
                                          (lambda k: k.KindFehler("abbruch", k._ABBRUCH), 1), (lambda k: k.KindFehler("zeitlimit"), 1), (lambda k: k.KindFehler("speicher", 3), 1)])
def test_seitenbild_das_sich_nicht_zeichnen_laesst(ersatz, monkeypatch, caplog, fehler, rufe):
    """Kein „nicht gefunden“: Die Seite gibt es. Der Grund steht im Log, und nur ein gar nicht erst gestarteter Prozess bekommt einen zweiten Versuch."""
    from lotwise.lesen import kind
    c = ersatz
    dok = hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9002")))).json()["dateien"][0]["dokument_id"]
    weg = f"/api/dokumente/{dok}/seite/1.png"
    for kopf in ({}, {"Sec-Fetch-Dest": "image"}):
        k = _Kind(fehler(kind), fehler(kind))
        monkeypatch.setattr(kind, "im_kind", k)
        caplog.clear()
        r = c.get(weg, headers=kopf)
        assert k.rufe == rufe
        zeilen = [x.getMessage() for x in caplog.records if "seitenbild" in x.getMessage()]
        assert len(zeilen) == rufe and all("grund=" in z and "ende=" in z for z in zeilen)
        if kopf:
            assert r.status_code == 204 and r.content == b""                # ein <img> kann den Grund nicht lesen; die Seite zeigt ihren Ersatz
        else:
            assert r.status_code == 500 and r.json()["fehler"]["code"] == "seitenbild" and "Original" in r.json()["fehler"]["text"]
    if rufe == 2:
        monkeypatch.setattr(kind, "im_kind", _Kind(fehler(kind)))
        assert c.get(weg).content.startswith(b"\x89PNG")                    # der zweite Versuch gelingt


def test_loeschen_route(ersatz):
    c = ersatz
    privat = hoch(c, ("p.pdf", m.datei(belegart="serienbrief"))).json()["dateien"][0]["dokument_id"]
    gebucht = hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9003")))).json()["dateien"][0]["dokument_id"]
    assert c.request("DELETE", f"/api/dokumente/{privat}", json={"grund": "versehentlich"}).json()["geloescht"] == [privat]
    r = c.request("DELETE", f"/api/dokumente/{gebucht}")
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "dokument_gebucht"


def test_gleiche_datei_gleichzeitig_in_mehreren_anfragen(ersatz, con):
    import time
    from concurrent.futures import ThreadPoolExecutor
    c = ersatz
    c.app.state.lesen = lambda d: (time.sleep(0.3), m.lesen(d))[1]
    daten = m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9004"))
    vorher = con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    with ThreadPoolExecutor(6) as pool:
        antworten = list(pool.map(lambda i: hoch(c, (f"a{i}.pdf", daten)), range(6)))
    assert {a.status_code for a in antworten} <= {200, 429}          # Schutz: höchstens zwei Uploads je Konto zugleich
    gut = [a for a in antworten if a.status_code == 200]
    assert len(gut) >= 2
    ergebnisse = sorted(a.json()["dateien"][0]["ergebnis"] for a in gut)
    assert ergebnisse == ["neu_gebucht"] + ["schon_vorhanden"] * (len(gut) - 1)
    assert {a.json()["dateien"][0]["dokument_id"] for a in gut} == {gut[0].json()["dateien"][0]["dokument_id"]}
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == vorher + 1


def test_beleg_von_hand_verknuepfen(ersatz, con):
    c = ersatz
    h = c.post("/api/buchungen", json={"buchung": {"art": "kauf", "isin": "ZZ00NORD0002", "datum": "2026-03-13", "stueck": 40,
                                                   "netto": 1030, "beleg_erwartet": False}}).json()["buchung"]["id"]
    r = hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9005")))).json()["dateien"][0]
    assert r["ergebnis"] == "pruefliste"
    v = c.post(f"/api/buchungen/{h}/belege", json={"dokument_id": r["dokument_id"], "rolle": "haupt"})
    assert v.status_code == 200, v.text
    assert v.json()["buchung"]["belege"] == [{"dokument_id": r["dokument_id"], "rolle": "haupt"}]
    assert {"buchung_id": h, "feld": "netto", "alt": 1030.0, "neu": 1029.9} in v.json()["aenderungen"]
    assert c.get("/api/pruefliste").json()["anzahl"] == 0 or all(
        p["dokument_id"] != r["dokument_id"] for p in c.get("/api/pruefliste").json()["pruefpunkte"])
    nochmal = c.post(f"/api/buchungen/{h}/belege", json={"dokument_id": r["dokument_id"]})
    assert nochmal.status_code == 409


@pytest.mark.usefixtures("nur_fragen")
def test_pruefliste_route(ersatz):
    c = ersatz
    r = hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NEUE0099", beleg="9006")))).json()["dateien"][0]
    p = c.get("/api/pruefliste?art=unbekanntes_papier").json()
    assert p["anzahl"] == 1 and p["je_art"] == {"unbekanntes_papier": 1}
    pp = p["pruefpunkte"][0]
    assert pp["antworten"] == ["anlegen", "kennung_von", "ignorieren"] and pp["dokument_id"] == r["dokument_id"]
    falsch = c.post(f"/api/pruefliste/{pp['id']}", json={"antwort": "gleich"})
    assert falsch.status_code == 422 and "antwort" in falsch.json()["fehler"]["felder"]
    a = c.post(f"/api/pruefliste/{pp['id']}", json={"antwort": "anlegen", "werte": {"papier": {"name": "Neu AG", "art": "Aktie"}}})
    assert a.status_code == 200, a.text
    assert a.json()["pruefpunkt"]["status"] == "erledigt"
    assert c.get(f"/api/dokumente/{r['dokument_id']}").json()["dokument"]["zustand"] == "gebucht"
    assert c.post(f"/api/pruefliste/{pp['id']}", json={"antwort": "anlegen"}).status_code == 409
    gebucht = c.post("/api/pruefliste/wieder_oeffnen", json={"ids": [pp["id"]]})
    assert gebucht.status_code == 409 and gebucht.json()["fehler"]["grund"] == "gebucht"


@pytest.mark.usefixtures("nur_fragen")
def test_wieder_oeffnen_route(ersatz):
    c = ersatz
    hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NEUE0098", beleg="9007"))))
    pp = c.get("/api/pruefliste?art=unbekanntes_papier").json()["pruefpunkte"][0]
    assert c.post(f"/api/pruefliste/{pp['id']}", json={"antwort": "ignorieren"}).status_code == 200
    r = c.post("/api/pruefliste/wieder_oeffnen", json={"ids": [pp["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["pruefpunkte"][0]["status"] == "offen" and isinstance(r.json()["datenstand"], int)
    assert c.post("/api/pruefliste/wieder_oeffnen", json={"ids": "x"}).status_code == 400


def test_nummern_im_extrakt_text_verkuerzt():
    from lotwise.web.routen_dokumente import _mit_rechteck
    aus = _mit_rechteck({"text": "WERTPAPIER-KAUF FIL/DEPOT-NR: 999/999999901 BELEGNR: 1234567890", "satz": "Konto 9999999 00.",
                         "konto": "9999999 03"}, {})
    assert aus == {"text": "WERTPAPIER-KAUF FIL/DEPOT-NR: …01 BELEGNR: 1234567890", "satz": "Konto …00.", "konto": "…03"}


def test_neu_lesen_route(ersatz, env):
    c = ersatz
    dok = hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9007")))).json()["dateien"][0]["dokument_id"]
    r = c.post(f"/api/dokumente/{dok}/neu_lesen")
    assert r.status_code == 200 and r.json()["geaendert"] is False and r.json()["pruefpunkte"] == []
    c.app.state.lesen = lambda d: {**m.lesen(d), "extrakt": m.abrechnung(isin="ZZ00NORD0002", beleg="9007", gebuehren=("1.00",))}
    p = c.post(f"/api/dokumente/{dok}/neu_lesen").json()["pruefpunkte"]
    assert [x["art"] for x in p] == ["rechenprobe"]
    assert c.post(f"/api/dokumente/{dok}/neu_lesen", headers=ms.kopfzeilen(env, nutzer="zweit")).status_code == 404


def test_ignorieren_zuruecknehmen_route(ersatz):
    c = ersatz
    hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9100", depot="77"))))
    p = [x for x in c.get("/api/pruefliste").json()["pruefpunkte"] if x["unterart"] == "neues_depot"][0]
    c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "ignorieren"})
    z = [x for x in c.get("/api/einlesen/zuordnungen").json()["zuordnungen"] if x["ziel"] is None]
    assert [x["nummer"] for x in z] == ["…77"]
    # die volle Nummer steht nur in nummer_voll (für den angemeldeten Inhaber), sonst nirgends in der Antwort
    roh = c.get("/api/einlesen/zuordnungen").json()["zuordnungen"]
    assert all(x["nummer_voll"].endswith(x["nummer"][1:]) for x in roh if x["art"] != "papier")
    assert "9999999" not in json.dumps([{k: v for k, v in x.items() if k != "nummer_voll"} for x in roh])
    r = c.request("DELETE", f"/api/einlesen/zuordnungen/{z[0]['id']}")
    assert r.status_code == 200 and len(r.json()["dokumente"]) == 1
    assert any(x["unterart"] == "neues_depot" for x in c.get("/api/pruefliste").json()["pruefpunkte"])
    eigen = [x for x in c.get("/api/einlesen/zuordnungen").json()["zuordnungen"] if x["ziel"] == "eigen"][0]
    v = c.request("DELETE", f"/api/einlesen/zuordnungen/{eigen['id']}?vorschau=1")      # zugeordnet: freigeben geht (Vorschau)
    assert v.status_code == 200 and v.json()["vorschau"] is True
    assert c.request("DELETE", "/api/einlesen/zuordnungen/depot:000000000000").status_code == 404



def test_offene_depot_und_kontofragen_mit_voller_nummer_nur_dort(ersatz):
    """GET /api/pruefliste/zuordnungen nennt dem Inhaber die volle Nummer (nummer_voll), Belege, Zeitraum und Belegarten;
    die Prüfliste selbst bleibt gekürzt."""
    c = ersatz
    hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9100", depot="77"))))
    r = c.get("/api/pruefliste/zuordnungen").json()
    z = r["zuordnungen"][0]
    assert z["unterart"] == "neues_depot" and z["nummer"] == "…77" and z["nummer_voll"].endswith("77") and len(z["nummer_voll"]) > 4
    assert z["belege"] == 1 == r["belege"] and z["von"] and z["belegarten"]
    assert "9999999" not in c.get("/api/pruefliste").text
    assert "9999999" not in json.dumps([{k: v for k, v in x.items() if k != "nummer_voll"} for x in r["zuordnungen"]])


# --- Suche über alle Belege (Seite „Alle Belege“) ---

def test_seitenzahl_ist_begrenzt(c):
    assert c.get("/api/dokumente?seite=1000000").json()["dokumente"] == []
    assert c.get(f"/api/dokumente?seite={10**19}").status_code == 400


def test_suche_geht_ueber_alle_seiten(c, con):
    for i in range(130):
        con.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle, belegart, zustand, eingang) VALUES (?,?,?,?,?,?,?)",
                    (hashlib.sha256(b"suche %d" % i).hexdigest(), "Müller_50%.pdf" if i == 0 else f"Brief {i:03d}.pdf", f"m/{i}", "upload", "kupon" if i == 1 else "serienbrief",
                     "ignoriert", f"2020-01-01T00:{i // 60:02d}:{i % 60:02d}"))
    b, name = con.execute("SELECT b.id, p.name FROM buchung b JOIN papier p ON p.id = b.papier_id ORDER BY b.id LIMIT 1").fetchone()
    dok = con.execute("SELECT id FROM dokument WHERE dateiname = 'Brief 002.pdf'").fetchone()[0]
    con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle, position) VALUES (?,?,'bestaetigung',99)", (b, dok))
    con.commit()
    suche = lambda **p: c.get("/api/dokumente", params=p).json()  # noqa: E731
    namen = lambda r: [d["dateiname"] for d in r["dokumente"]]  # noqa: E731
    assert namen(suche(q="mueller")) == namen(suche(q="MÜLLER 50%")) == ["Müller_50%.pdf"]
    assert suche(q="gibtesnicht") == {"dokumente": [], "anzahl": 0}
    r = suche(q="brief", seite=3)
    assert (r["anzahl"], len(r["dokumente"]), r["dokumente"][-1]["dateiname"]) == (129, 29, "Brief 001.pdf")
    assert suche(q="brief", zustand="gebucht")["anzahl"] == 0
    assert "Brief 002.pdf" in namen(suche(q=name.lower()))
    # Namen der Belegarten kennt nur die Oberfläche: je Wort die passenden Belegarten
    assert namen(suche(q="zinsgutschrift 001", art=["kupon", ""])) == ["Brief 001.pdf"]
    assert suche(q="zinsgutschrift 002", art=["kupon", ""])["anzahl"] == 0
    # was die Liste als Papier zeigt (aus dem Depot), findet die Suche: auch bei einer Abspaltung, die beim Kauf der Mutter steht,
    # und nach einem Umtausch, der alte Käufe unter dem neuen Papier zeigt
    alt = con.execute("SELECT p.isin FROM buchung b JOIN papier p ON p.id = b.papier_id WHERE b.id = ?", (b,)).fetchone()[0]
    neu, neuer_name = con.execute("SELECT isin, name FROM papier WHERE isin = 'ZZ00HAFN0011'").fetchone()
    r = c.post("/api/buchungen", json={"buchung": {"art": "kennungswechsel", "isin": neu, "gegen_isin": alt, "datum": "2026-12-01", "verh_z": 1, "verh_n": 1}})
    assert r.status_code == 201, r.text
    d, gezeigt = c.get("/api/depot").json(), {}
    for t in d["tranchen"]:
        for nr in [t["buchung_id"], *[x["buchung_id"] for x in t["abgaenge"] + t["ertraege"]]]:
            gezeigt.setdefault(nr, d["papiere"][t["isin"]]["name"])
    assert gezeigt[b] == neuer_name != name
    alle = [x for s in range(1, 9) for x in suche(seite=s)["dokumente"]]
    je_name = {}
    for x in alle:
        if x["buchungen"] and (n := gezeigt.get(x["buchungen"][0]["id"])):
            je_name.setdefault(n, set()).add(x["id"])
    fehlt = {n: ids - {x["id"] for s in range(1, 9) for x in suche(q=n, seite=s)["dokumente"]} for n, ids in je_name.items()}
    assert not any(fehlt.values()), fehlt
    assert len(je_name) > 3
    assert suche(q="  ")["anzahl"] == suche()["anzahl"] >= 130


def test_seitenbilder_warten_nicht_ohne_grenze(env, ersatz, monkeypatch):
    """Mehr Bilder zugleich, als ein Konto und als alle zusammen warten dürfen: sofort 429, ohne die Datei zu lesen; andere Konten kommen weiter durch."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from lotwise.lesen import kind
    from lotwise.web import routen_dokumente as rd
    c = ersatz
    dok = hoch(c, ("a.pdf", m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9002")))).json()["dateien"][0]["dokument_id"]
    weg, weiter, gelesen, drin = f"/api/dokumente/{dok}/seite/1.png", threading.Event(), [], threading.Semaphore(0)

    def langsam(auftrag, daten, **kw):
        drin.release()
        assert weiter.wait(20)
        gelesen.append(len(daten()))
        return b"\x89PNG"
    monkeypatch.setattr(kind, "im_kind", langsam)
    with ThreadPoolExecutor(8) as pool:
        try:
            offen = [pool.submit(c.get, weg) for _ in range(rd.BILDER_JE_KONTO)]
            assert all(drin.acquire(timeout=20) for _ in offen)
            r = c.get(weg)
            assert r.status_code == 429 and r.json()["fehler"]["code"] == "seitenbilder" and "gleich noch einmal" in r.json()["fehler"]["text"]
            assert int(r.headers["retry-after"]) >= 1 and not gelesen
            assert c.get("/api/status", headers=ms.kopfzeilen(env, nutzer="zweit")).status_code == 200
            monkeypatch.setattr(rd, "BILDER_JE_KONTO", 99)
            monkeypatch.setattr(rd, "BILDER_GESAMT", len(offen))
            assert c.get(weg).status_code == 429
        finally:
            weiter.set()
        assert [x.result().status_code for x in offen] == [200] * len(offen) and len(gelesen) == len(offen)
    assert c.get(weg).status_code == 200                                        # die Plätze sind wieder frei


def test_neu_lesen_wartet_nicht_ohne_grenze(env, ersatz, monkeypatch):
    """Mehr Anfragen zugleich, als warten dürfen: sofort 429. Wer wartet, hat die Datei noch nicht gelesen; andere Konten kommen weiter durch."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from lotwise.lesen import kind
    from lotwise.web import routen_dokumente as rd
    c = ersatz
    daten = m.datei(m.abrechnung(isin="ZZ00NORD0002", beleg="9003"))
    dok = hoch(c, ("a.pdf", daten)).json()["dateien"][0]["dokument_id"]
    weg, weiter, gelesen, drin = f"/api/dokumente/{dok}/neu_lesen", threading.Event(), [], threading.Semaphore(0)

    def langsam(auftrag, inhalt, **kw):
        drin.release()
        assert weiter.wait(20)
        gelesen.append(len(inhalt()))
        return m.lesen(daten)
    c.app.state.lesen = None
    monkeypatch.setattr(kind, "im_kind", langsam)
    with ThreadPoolExecutor(8) as pool:
        try:
            offen = [pool.submit(c.post, weg) for _ in range(rd.LESEN_JE_KONTO)]
            assert all(drin.acquire(timeout=20) for _ in offen)
            r = c.post(weg)
            assert r.status_code == 429 and r.json()["fehler"]["grund"] == "neu_lesen" and "gleich noch einmal" in r.json()["fehler"]["text"]
            assert int(r.headers["retry-after"]) >= 1 and not gelesen
            assert c.get("/api/status", headers=ms.kopfzeilen(env, nutzer="zweit")).status_code == 200
            monkeypatch.setattr(rd, "LESEN_JE_KONTO", 99)
            monkeypatch.setattr(rd, "LESEN_GESAMT", len(offen))
            assert c.post(weg).status_code == 429
        finally:
            weiter.set()
        assert [x.result().status_code for x in offen] == [200] * len(offen) and gelesen == [len(daten)] * len(offen)
    assert c.post(weg).status_code == 200                                       # die Plätze sind wieder frei
    assert c.post("/api/dokumente/99999/neu_lesen").status_code == 404
    assert c.post(weg).status_code == 200                                       # auch nach einem Fehler


def test_original_kommt_in_stuecken(env, ersatz):
    """Nie die ganze Datei im Speicher: Wer sie nicht annimmt, hält nur ein Stück fest."""
    import asyncio
    c = ersatz
    daten = m.datei({**m.abrechnung(isin="ZZ00NORD0002", beleg="9004"), "fuellung": "x" * 600_000})
    dok = hoch(c, ("a.pdf", daten)).json()["dateien"][0]["dokument_id"]
    weg = f"/api/dokumente/{dok}/datei"
    r = c.get(weg)
    assert r.content == daten and r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"] == "inline"
    assert (r.headers["content-security-policy"], r.headers["cache-control"], r.headers["x-content-type-options"]) == ("sandbox", "private, no-store", "nosniff")
    teile = []

    async def ruf():
        kopf = [(k.lower().encode(), str(w).encode()) for k, w in {**ms.kopfzeilen(env), "Host": "depot.muster.test"}.items()]
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "https", "path": weg, "raw_path": weg.encode(),
                 "query_string": b"", "root_path": "", "headers": kopf, "client": ("127.0.0.1", 5), "server": ("depot.muster.test", 443), "state": {}}

        async def empfangen():
            await asyncio.sleep(30)

        async def senden(x):
            teile.append(x)
        await c.app(scope, empfangen, senden)
    c.portal.call(ruf)
    stuecke = [len(x.get("body", b"")) for x in teile if x["type"] == "http.response.body"]
    assert teile[0]["status"] == 200 and sum(stuecke) == len(daten) and max(stuecke) <= 2**18

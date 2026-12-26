"""Routen der Einzahlungen und Auszahlungen von Hand (api_formate 17) im echten App-Aufbau, und wie sie auf den vorhandenen Wegen erscheinen:
Kontobewegungen, Monate, CSV, Bankkonten, Belege, Gesamtexport und Wiedereinlesen. Alle Werte erfunden."""
import csv
import io

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.einlesen import annahme, depots
from tests import test_einlesen_muster as m

BASIS = "https://depot.muster.test"


@pytest.fixture
def web(tmp_path):
    env = ms.umgebung(tmp_path, muster=False, basis_url=BASIS)
    con = db.oeffnen(ms.datenbank(env))
    if not con.execute("SELECT 1 FROM depot").fetchone():
        con.execute("INSERT INTO depot(id, name) VALUES ('eigen', 'Eigen')")
        con.commit()
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.con, c.belege = con, ms.datenbank(env).parent / "belege"
        yield c
    con.close()


def neu(c, **mehr):
    b = {"art": "einzahlung", "datum": "2025-03-10", "betrag": 500, "konto_neu": {"name": "Tagesgeld", "waehrung": "EUR"}, **mehr}
    return c.post("/api/kontobuchungen", json={"buchung": {k: v for k, v in b.items() if v is not None}, **({"trotzdem": True} if mehr.pop("_", None) else {})})


def auszug(c, zeilen, von="2025-03-01", bis="2025-03-31"):
    e = m.kontoauszug([m.umsatz(t, b, "zahlungsverkehr", vorgang="SEPA Gutschrift") for t, b in zeilen], von=von, bis=bis)
    annahme.einreichen(c.con, [("a.pdf", m.datei(e, salz=von.replace("-", "")))], c.belege, lesen=m.lesen)


def test_anlegen_aendern_ausser_kraft_und_zurueck(web):
    r = neu(web, notiz="Startgeld")
    assert r.status_code == 201, r.text
    b = r.json()["buchung"]
    assert (b["konto_name"], b["betrag"], b["notiz"], b["bestaetigt"]) == ("Tagesgeld", 500.0, "Startgeld", None) and r.json()["datenstand"] == db.datenstand(web.con)
    r = web.post(f"/api/kontobuchungen/{b['id']}/korrekturen", json={"aenderungen": {"betrag": 600}, "grund": "vertippt"}).json()
    assert r["buchung"]["betrag"] == 600.0 and r["buchung"]["verlauf"][-1]["id"] == r["verlauf"]
    assert web.post(f"/api/kontobuchungen/{b['id']}/ruecknahme", json={"verlauf": r["verlauf"]}).json()["buchung"]["betrag"] == 500.0
    r = web.request("DELETE", f"/api/kontobuchungen/{b['id']}", json={"grund": "doppelt"}).json()
    assert r["buchung"]["aktiv"] is False and web.get("/api/bewegungen").json()["anzahl"] == 0
    assert [x["id"] for x in web.get("/api/kontobuchungen?aktiv=0").json()["buchungen"]] == [b["id"]] and web.get("/api/kontobuchungen").json()["anzahl"] == 0
    assert web.post(f"/api/kontobuchungen/{b['id']}/ruecknahme", json={"verlauf": r["verlauf"]}).json()["buchung"]["aktiv"]
    assert web.get(f"/api/kontobuchungen/{b['id']}").json()["buchung"]["verlauf"][0]["ereignis"] == "angelegt"


def test_fehler_haben_ihren_status(web):
    r = neu(web, betrag=0)
    assert r.status_code == 422 and "betrag" in r.json()["fehler"]["felder"]
    assert web.get("/api/kontobuchungen/9").status_code == 404 and web.post("/api/kontobuchungen", json={"buchung": 1}).status_code == 400
    assert neu(web).status_code == 201
    konto = web.get("/api/bankkonten").json()["bankkonten"][0]["id"]
    r = neu(web, konto_neu=None, konto=konto)
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "schon_da" and r.json()["fehler"]["zeilen"][0]["von_hand"]
    r = web.post("/api/kontobuchungen", json={"trotzdem": True, "buchung": {"art": "einzahlung", "datum": "2025-03-10", "betrag": 500, "konto": konto}})
    assert r.status_code == 201 and web.get("/api/bewegungen").json()["anzahl"] == 2
    assert web.post("/api/kontobuchungen", json={"trotzdem": True, "datenstand": 1, "buchung": {"art": "einzahlung", "datum": "2025-03-10", "betrag": 5, "konto": konto}}).status_code == 409


def test_steht_auf_allen_wegen_der_kontobewegungen(web):
    neu(web, notiz="Startgeld")
    b = web.get("/api/bewegungen", params={"q": "startgeld"}).json()["bewegungen"][0]
    assert (b["konto"], b["betrag"], b["betrag_eur"], b["saldo"], b["art"], b["von_hand"], b["fundstelle"], b["notiz"], b["vorgang"]) \
        == ("Tagesgeld", 500.0, 500.0, None, "einzahlung", True, None, "Startgeld", "Einzahlung") and b["kontobuchung"] == 1
    assert web.get("/api/bewegungen/monate").json()["monate"] == [{"monat": "2025-03", "waehrung": "EUR", "ein": 500.0, "aus": 0.0, "summe": 500.0, "anzahl": 1}]
    zeile = list(csv.reader(io.StringIO(web.get("/api/bewegungen.csv").content.decode("utf-8-sig")), delimiter=";"))[1]
    assert zeile[0] == "Tagesgeld" and "500,00" in zeile and "Startgeld" in zeile
    k = web.get("/api/bankkonten").json()["bankkonten"][0]
    assert (k["nummer"], k["name"], k["ohne_nummer"], k["depot"], k["zeilen"], k["luecken"], k["von_hand"]) == ("Tagesgeld", "Tagesgeld", True, "eigen", 1, [], 1)
    assert web.get("/api/depots").json()["depots"][0]["konten"] == ["Tagesgeld"]
    alle = "".join(web.get(p).text for p in ("/api/bewegungen", "/api/bankkonten", "/api/depots", "/api/zuordnungen", "/api/depot", "/api/kontobuchungen"))
    assert depots.OHNE_NUMMER not in alle


def test_notiz_geht_ueber_den_verlauf_und_die_art_bleibt(web):
    neu(web)
    b = web.get("/api/bewegungen").json()["bewegungen"][0]
    r = web.put(f"/api/bewegungen/{b['id']}", json={"notiz": "von Oma"})
    assert r.json()["bewegung"]["notiz"] == "von Oma"
    assert web.get("/api/kontobuchungen/1").json()["buchung"]["verlauf"][-1]["neu"] == {"notiz": "von Oma"}
    assert web.put(f"/api/bewegungen/{b['id']}", json={"art": "zins"}).status_code == 409


def test_auszugszeile_nennt_die_bestaetigte_buchung_und_ihre_notiz(web):
    depots.konto_zuordnen(web.con, "9999999 03", "eigen")
    auszug(web, [("2025-02-03", "10.00")], "2025-02-01", "2025-02-28")
    konto = web.get("/api/bankkonten").json()["bankkonten"][0]["id"]
    neu(web, konto_neu=None, konto=konto, notiz="Startgeld")
    auszug(web, [("2025-03-11", "500.00")])
    b = web.get("/api/bewegungen").json()["bewegungen"][0]
    assert (b["buchungstag"], b["von_hand"], b["kontobuchung"], b["notiz"]) == ("2025-03-11", False, 1, "Startgeld") and b["fundstelle"]
    andere = web.get("/api/bewegungen").json()["bewegungen"][1]                    # ohne Buchung von Hand bleibt die Antwort, wie sie war
    assert "von_hand" not in andere and "kontobuchung" not in andere


def test_frage_beantworten_und_rueckgaengig(web):
    depots.konto_zuordnen(web.con, "9999999 03", "eigen")
    auszug(web, [("2025-02-03", "10.00")], "2025-02-01", "2025-02-28")
    konto = web.get("/api/bankkonten").json()["bankkonten"][0]["id"]
    neu(web, konto_neu=None, konto=konto)
    auszug(web, [("2025-03-09", "500.00"), ("2025-03-12", "500.00")])
    (p,) = [x for x in web.get("/api/pruefliste").json()["pruefpunkte"] if x["unterart"] == "kontobuchung"]
    assert p["antworten"] == ["dieselbe", "andere", "ausser_kraft"] and "500" not in p["text"] and len(p["daten"]["zeilen"]) == 2
    r = web.post(f"/api/pruefliste/{p['id']}", json={"antwort": "dieselbe"})
    assert r.status_code == 422 and "bewegung" in r.json()["fehler"]["felder"]
    r = web.post(f"/api/pruefliste/{p['id']}", json={"antwort": "dieselbe", "werte": {"bewegung": p["daten"]["zeilen"][0]["bewegung"]}})
    assert r.status_code == 200 and r.json()["pruefpunkt"]["status"] == "erledigt" and r.json()["kontobuchung"] == {"id": 1, "verlauf": 2}, r.text
    assert web.post("/api/kontobuchungen/1/ruecknahme", json={"verlauf": r.json()["kontobuchung"]["verlauf"]}).status_code == 200
    assert web.get("/api/pruefliste").json()["anzahl"] == 1


def test_name_eines_kontos_ohne_nummer_bleibt_pflicht_und_ausblenden_verliert_nichts(web):
    neu(web)
    k = web.get("/api/bankkonten").json()["bankkonten"][0]["id"]
    assert web.put(f"/api/bankkonten/{k}", json={"name": None}).status_code == 422
    v = web.put(f"/api/bankkonten/{k}?vorschau=1", json={"umfang": "aus"}).json()
    assert v["geloescht"]["eigene_angaben"] == 0
    web.put(f"/api/bankkonten/{k}", json={"umfang": "aus"})
    assert web.get("/api/bewegungen").json()["anzahl"] == 0
    web.put(f"/api/bankkonten/{k}", json={"umfang": "alle"})
    assert web.get("/api/bewegungen").json()["anzahl"] == 1


def test_gesamtexport_und_wiedereinlesen(web, tmp_path):
    neu(web, notiz="Startgeld")
    web.post("/api/kontobuchungen/1/korrekturen", json={"aenderungen": {"betrag": 600}})
    roh = web.get("/api/export/gesamt.zip").content
    from lotwise.einlesen import datei_gesamt
    ziel = db.oeffnen(tmp_path / "neu.sqlite")
    datei_gesamt.einspielen(ziel, roh)
    from lotwise.einlesen import kontobuchungen
    alt, neu_ = (kontobuchungen.als_api(x, 1) for x in (web.con, ziel))
    assert alt == neu_ and neu_["betrag"] == 600.0 and ziel.execute("SELECT count(*) FROM kontobewegung").fetchone()[0] == 1
    ziel.close()


def test_wieder_mitzaehlen_nennt_die_vorhandene_zahlung(web):
    """Import zurückgenommen, dieselbe Zahlung neu eingetragen, dann die alte wieder in Kraft: erst nach einem Ja."""
    i = neu(web).json()["buchung"]["id"]
    v = web.request("DELETE", f"/api/kontobuchungen/{i}", json={}).json()["verlauf"]
    konto = web.get("/api/bankkonten").json()["bankkonten"][0]["id"]
    assert neu(web, konto_neu=None, konto=konto).status_code == 201
    r = web.post(f"/api/kontobuchungen/{i}/ruecknahme", json={"verlauf": v})
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "schon_da" and r.json()["fehler"]["zeilen"][0]["von_hand"]
    assert web.post(f"/api/kontobuchungen/{i}/ruecknahme", json={"verlauf": v, "trotzdem": "ja"}).status_code == 400
    r = web.post(f"/api/kontobuchungen/{i}/ruecknahme", json={"verlauf": v, "trotzdem": True})
    assert r.status_code == 200 and r.json()["buchung"]["aktiv"]
    r = web.post(f"/api/kontobuchungen/{i}/korrekturen", json={"aenderungen": {"betrag": 7}}).json()
    aendern = {"aenderungen": {"betrag": 500}}
    assert web.post(f"/api/kontobuchungen/{i}/korrekturen", json=aendern).status_code == 409
    assert web.post(f"/api/kontobuchungen/{i}/korrekturen", json={**aendern, "trotzdem": True}).status_code == 200


def _viele(web, n):
    from lotwise.einlesen import kontobuchungen
    neu(web)
    konto = web.get("/api/bankkonten").json()["bankkonten"][0]["id"]
    def fn(c):
        for i in range(n - 1):
            k = kontobuchungen.anlegen(c, {"art": "einzahlung", "datum": f"2025-02-{1 + i % 5:02d}", "betrag": 10 + i, "konto": konto}, trotzdem=True)
            if i % 3 == 0:
                kontobuchungen.ausser_kraft(c, k, None)
    db.schreibe(web.con, fn)


def test_liste_hat_seiten_wie_die_kontobewegungen(web):
    _viele(web, 100)
    alle, marke = [], None
    for je, soll in ((40, 40), (40, 40), (40, 20)):
        r = web.get("/api/kontobuchungen", params={"aktiv": "alle", "je_seite": je, **({"ab": marke} if marke else {})}).json()
        assert len(r["buchungen"]) == soll and r["anzahl"] == 100
        alle, marke = alle + r["buchungen"], r["weiter"]
    assert marke is None and len({b["id"] for b in alle}) == 100
    assert [(b["datum"], b["id"]) for b in alle] == sorted(((b["datum"], b["id"]) for b in alle), reverse=True)
    assert alle[7] == {k: v for k, v in web.get(f"/api/kontobuchungen/{alle[7]['id']}").json()["buchung"].items() if k != "ki"}
    assert len(web.get("/api/kontobuchungen?aktiv=alle").json()["buchungen"]) == 80            # ohne Angabe wie /api/bewegungen
    nur = web.get("/api/kontobuchungen?aktiv=0&je_seite=500").json()
    assert nur["anzahl"] == len(nur["buchungen"]) == 33 and nur["weiter"] is None
    assert web.get("/api/kontobuchungen?je_seite=501").status_code == 422 and web.get("/api/kontobuchungen?ab=x").status_code == 400


def test_liste_fragt_gleich_oft_wie_lang_sie_auch_ist(web):
    from lotwise.web import routen_kontobuchungen as rk
    _viele(web, 60)
    zahl = []
    for je in ("5", "50"):
        n = []
        web.con.set_trace_callback(n.append)
        rk.liste(aktiv="alle", ab=None, je_seite=je, con=web.con)
        web.con.set_trace_callback(None)
        zahl.append(len(n))
    assert zahl[0] == zahl[1] <= 10, zahl

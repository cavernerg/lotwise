"""Zugangsschlüssel für KI-Programme: gehasht, einmal gezeigt, mit Ablauf, je Schlüssel Recht und Sicht, widerrufbar."""
import logging
import sqlite3
from pathlib import Path

import pytest

from lotwise import konten
from lotwise.kern.buchen import Regelverstoss
from lotwise.ki import zugang
from lotwise.konten import Einstellungen, Konten
from tests.test_anmeldung_web import PW, PW2, anmelden, client, env, app, schnell  # noqa: F401

NEU = "ganz-neues-kennwort-7"


@pytest.fixture
def uhr(monkeypatch):
    jetzt = [1_800_000_000.0]
    monkeypatch.setattr(konten, "uhr", lambda: jetzt[0])
    return jetzt


@pytest.fixture
def k(tmp_path):
    k = Konten(tmp_path, Einstellungen())
    k.anlegen("erika", PW, verwalter=True)
    k.anlegen("max", PW2)
    zugang.einstellen(k, 1, erlaubt=True)
    zugang.einstellen(k, 2, erlaubt=True)
    return k


def test_vorgaben(tmp_path):
    k = Konten(tmp_path, Einstellungen())
    k.anlegen("erika", PW)
    assert zugang.einstellung(k, 1) == {"erlaubt": False, "geheim": []}
    i, t = zugang.anlegen(k, 1, "Rechner")
    z = zugang.liste(k, 1)[0]
    assert (z["recht"], z["betraege"], z["gueltig"]) == ("lesen", "verborgen", True)
    assert zugang.pruefen(k, t) is None                      # Zugang ist noch nicht erlaubt
    zugang.einstellen(k, 1, erlaubt=True)
    assert zugang.pruefen(k, t).id == i


def test_schluessel_nur_gehasht_und_einmal(k):
    i, t = zugang.anlegen(k, 1, "Rechner", "schreiben", "sichtbar", tage=30)
    assert t.startswith("lw_") and len(t) == 55 and t == t.lower()
    assert t not in str(zugang.liste(k, 1))
    for datei in k.wurzel.glob("konten.sqlite*"):
        assert t.encode() not in datei.read_bytes() and t[12:].encode() not in datei.read_bytes()
    z = zugang.pruefen(k, t)
    assert (z.id, z.konto_id, z.name, z.recht, z.betraege) == (i, 1, "Rechner", "schreiben", "sichtbar")
    assert z.nutzer.id == "1" and z.nutzer.ordner == k.nutzer_ordner(1)


@pytest.mark.parametrize("falsch", [None, "", "lw_", "x" * 55, "lw_" + "a" * 52, "lw_" + "ä" * 52, "lw_" + "a" * 5000])
def test_falscher_schluessel(k, falsch):
    assert zugang.pruefen(k, falsch) is None


def test_ablauf_widerruf_schalter_sperre(k, uhr):
    _, t = zugang.anlegen(k, 1, "a", tage=30)
    uhr[0] += 30 * 86400 - 1
    assert zugang.pruefen(k, t)
    uhr[0] += 2
    assert zugang.pruefen(k, t) is None and zugang.liste(k, 1)[0]["gueltig"] is False
    i, t = zugang.anlegen(k, 1, "b")
    zugang.einstellen(k, 1, erlaubt=False)
    assert zugang.pruefen(k, t) is None
    zugang.einstellen(k, 1, erlaubt=True)
    with pytest.raises(konten.NichtGefunden):                # ein Konto widerruft nie den Schlüssel eines anderen
        zugang.widerrufen(k, 2, i)
    assert zugang.pruefen(k, t)
    zugang.widerrufen(k, 1, i)
    assert zugang.pruefen(k, t) is None


@pytest.mark.parametrize("was", ["passwort", "sperre", "loeschen"])
def test_zuruecksetzen_sperren_loeschen_beenden_alle_schluessel(k, was):
    t = [zugang.anlegen(k, 2, n)[1] for n in "ab"]
    _, andere = zugang.anlegen(k, 1, "x")
    if was == "passwort":
        k.passwort_setzen(2, NEU)
    elif was == "sperre":
        k.sperren(2)
        k.sperren(2, False)                                  # entsperrt gelten sie nicht wieder
    else:
        k.loeschen(2)
    assert [zugang.pruefen(k, x) for x in t] == [None, None] and zugang.pruefen(k, andere)
    if was != "loeschen":
        assert "ki_widerrufen" in [h["art"] for h in k.hinweise(2)]
        assert "ki_schluessel_widerrufen" in [v["art"] for v in k.verlauf(2)]
    else:
        with k.transaktion() as con:
            assert con.execute("SELECT count(*) FROM ki_zugang WHERE konto_id = 2").fetchone()[0] == 0


def test_eigener_passwortwechsel_laesst_schluessel_gelten(k):
    _, t = zugang.anlegen(k, 1, "a")
    k.passwort_aendern(1, PW, NEU, None)
    assert zugang.pruefen(k, t)


def test_zuletzt_hoechstens_einmal_je_minute(k, uhr):
    _, t = zugang.anlegen(k, 1, "a")
    zugang.pruefen(k, t)
    erste = zugang.liste(k, 1)[0]["zuletzt"]
    uhr[0] += 30
    zugang.pruefen(k, t)
    assert zugang.liste(k, 1)[0]["zuletzt"] == erste
    uhr[0] += 40
    zugang.pruefen(k, t)
    assert zugang.liste(k, 1)[0]["zuletzt"] > erste


@pytest.mark.parametrize("werte,feld", [
    (dict(name=""), "name"), (dict(name="x" * 65), "name"), (dict(name="a\u202eb"), "name"), (dict(recht="alles"), "recht"),
    (dict(betraege="ja"), "betraege"), (dict(tage=0), "tage"), (dict(tage=1000), "tage"), (dict(tage=True), "tage"), (dict(name=5), "name")])
def test_eingaben(k, werte, feld):
    with pytest.raises(konten.Regelverstoss) as e:
        zugang.anlegen(k, 1, **{"name": "a", **werte})
    assert feld in e.value.felder


def test_hoechstzahl(k):
    for i in range(zugang.SCHLUESSEL_MAX):
        zugang.anlegen(k, 1, f"n{i}")
    with pytest.raises(konten.Konflikt):
        zugang.anlegen(k, 1, "einer zu viel")
    zugang.widerrufen(k, 1, zugang.liste(k, 1)[0]["id"])
    zugang.anlegen(k, 1, "passt wieder")


def test_nutzung_je_tag_ohne_inhalt(k, uhr):
    i, _ = zugang.anlegen(k, 1, "a")
    for ok in (True, True, False):
        zugang.vermerken(k, i, "buchungen", ok)
    uhr[0] += 86400
    zugang.vermerken(k, i, "zustand", True)
    n = zugang.liste(k, 1)[0]["nutzung"]
    assert [(x["werkzeug"], x["aufrufe"], x["abgelehnt"]) for x in n] == [("zustand", 1, 0), ("buchungen", 3, 1)]
    uhr[0] += 91 * 86400
    zugang.vermerken(k, i, "zustand", True)
    assert len(zugang.liste(k, 1)[0]["nutzung"]) == 1


def test_bestand_aus_fassung_5(tmp_path):
    k = Konten(tmp_path, Einstellungen())
    k.anlegen("erika", PW)
    con = sqlite3.connect(tmp_path / "konten.sqlite", isolation_level=None)
    con.executescript("""DROP TABLE ki_nutzung; DROP TABLE ki_zugang; DROP TABLE ki_einstellung;
        INSERT INTO hinweis (konto_id, art, zeit) VALUES (1, 'passwort_gesetzt', 1); PRAGMA user_version = 5;""")
    con.close()
    k = Konten(tmp_path, Einstellungen())
    assert zugang.einstellung(k, 1)["erlaubt"] is False and [h["art"] for h in k.hinweise(1)] == ["passwort_gesetzt"]


# --- Routen ---

def _an(c, **mehr):
    return c.post("/api/ki/schluessel", json={"name": "Rechner", "passwort": PW, **mehr})


def test_routen(app, caplog):
    caplog.set_level(logging.DEBUG)
    with client(app) as c, client(app) as m:
        anmelden(c)
        anmelden(m, "max", PW2)
        d = c.get("/api/ki").json()
        assert d["erlaubt"] is False and d["schluessel"] == [] and d["adresse"].endswith("/mcp") and d["server_aus"] is False
        assert _an(c, passwort="falsch").status_code == 401 and c.get("/api/ki").json()["schluessel"] == []
        assert c.post("/api/ki/schluessel", json={"name": "ohne Nachweis"}).status_code == 401
        r = _an(c, recht="schreiben")
        t = r.json()["klartext"]
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store" and t.startswith("lw_")
        assert t not in c.get("/api/ki").text and t[3:] not in caplog.text
        i = r.json()["schluessel"]["id"]
        assert m.get("/api/ki").json()["schluessel"] == [] and m.delete(f"/api/ki/schluessel/{i}").status_code == 404
        assert c.put("/api/ki", json={"erlaubt": True, "geheim": ["Erika Muster", " Beispielweg 5 ", ""]}).json()["geheim"] == \
            ["Erika Muster", "Beispielweg 5"]
        assert m.get("/api/ki").json()["geheim"] == []
        assert c.put("/api/ki", json={"erlaubt": "ja"}).status_code == 400
        # Beträge sichtbar machen verlangt wie das Anlegen einen Nachweis, verbergen nicht
        assert c.put(f"/api/ki/schluessel/{i}", json={"betraege": "sichtbar"}).status_code == 401
        assert c.put(f"/api/ki/schluessel/{i}", json={"betraege": "sichtbar", "passwort": PW}).json()["schluessel"]["betraege"] == "sichtbar"
        assert c.put(f"/api/ki/schluessel/{i}", json={"betraege": "verborgen"}).json()["schluessel"]["betraege"] == "verborgen"
        assert c.delete(f"/api/ki/schluessel/{i}").json()["schluessel"][0]["widerrufen"]
        arten = [v["art"] for v in c.get("/api/konto").json()["verlauf"]]
        assert {"ki_schluessel_angelegt", "ki_schluessel_widerrufen", "ki_erlaubt", "ki_schluessel_geaendert"} <= set(arten)


def test_ohne_passwort_nur_mit_frischer_anmeldung(app):
    k = app.state.konten
    with k.transaktion() as con:
        con.execute("UPDATE konto SET hash = NULL WHERE id = 1")
    t = k.sitzung_anlegen(1, "sso")
    with client(app) as c:
        c.cookies.set(k.einst.cookie, t)
        assert _an(c).status_code == 200
        with k.transaktion() as con:
            con.execute("UPDATE sitzung SET angelegt = angelegt - 700")
        r = _an(c)
        assert r.status_code == 409 and r.json()["fehler"]["grund"] == "frische_anmeldung"


def test_datei_der_stufe_davor_bekommt_die_tabellen_nachtraeglich(tmp_path):
    """Stufe 6 (Bestätigung der Bedingungen) kannte noch keinen KI-Zugang: beim ersten Öffnen kommt er dazu, der Rest bleibt."""
    con = sqlite3.connect(tmp_path / "konten.sqlite")
    con.executescript((Path(__file__).parent / "konten_stufe_6.sql").read_text(encoding="utf-8"))
    assert con.execute("PRAGMA user_version").fetchone()[0] == 6
    con.execute("INSERT INTO konto(id, name, schluessel, verwalter, angelegt) VALUES (1, 'erika', 'erika', 1, 1)")
    con.execute("INSERT INTO zustimmung VALUES ('quelle', '2026-01-01', 1, 5)")
    con.commit()
    con.close()
    k = Konten(tmp_path, Einstellungen())
    assert zugang.einstellung(k, 1)["erlaubt"] is False
    with k._con() as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == konten.SCHEMA_VERSION > 6
        assert c.execute("SELECT count(*) FROM zustimmung").fetchone()[0] == 1
        alt = {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
    (tmp_path / "neu").mkdir()
    with Konten(tmp_path / "neu", Einstellungen())._con() as c:
        assert {r[0] for r in c.execute("SELECT name FROM sqlite_master")} == alt >= {"ki_zugang", "ki_einstellung", "ki_nutzung"}


def test_recht_ohne_rueckweg_nur_ausdruecklich_und_nur_mit_schreiben(k):
    nr, klar = zugang.anlegen(k, 1, "Laptop", "schreiben")
    assert zugang.pruefen(k, klar).ohne_rueckweg is False and zugang.liste(k, 1)[0]["ohne_rueckweg"] is False
    nr, klar = zugang.anlegen(k, 1, "Turm", "schreiben", ohne_rueckweg=True)
    assert zugang.pruefen(k, klar).ohne_rueckweg is True and zugang.liste(k, 1)[0]["ohne_rueckweg"] is True
    for recht, wert in (("lesen", True), ("schreiben", "ja"), ("schreiben", 1)):
        with pytest.raises(Regelverstoss) as e:
            zugang.anlegen(k, 1, "Falsch", recht, ohne_rueckweg=wert)
        assert "ohne_rueckweg" in e.value.felder


def test_nach_dem_passwortwechsel_alle_widerrufen(app):
    """Der eigene Wechsel beendet keinen Schlüssel, nennt aber die Zahl der gültigen; dann lassen sich alle auf einmal widerrufen."""
    k = app.state.konten
    k.anlegen("otto", PW2)
    zugang.einstellen(k, 1, erlaubt=True)
    _, a = zugang.anlegen(k, 1, "a")
    _, b = zugang.anlegen(k, 1, "b", "schreiben")
    zugang.widerrufen(k, 1, zugang.anlegen(k, 1, "alt")[0])
    andere = next(z["id"] for z in k.liste() if z["name"] == "otto")
    zugang.einstellen(k, andere, erlaubt=True)
    _, fremd = zugang.anlegen(k, andere, "fremd")
    with client(app) as c:
        assert c.delete("/api/ki/schluessel").status_code == 401
        anmelden(c)
        r = c.put("/api/konto/passwort", json={"alt": PW, "neu": NEU})
        assert r.status_code == 200 and r.json()["ki_schluessel"] == 2
        assert zugang.pruefen(k, a) and zugang.pruefen(k, b)
        r = c.delete("/api/ki/schluessel")
        assert r.status_code == 200 and not any(z["gueltig"] for z in r.json()["schluessel"])
        assert zugang.pruefen(k, a) is None and zugang.pruefen(k, b) is None and zugang.pruefen(k, fremd)
        assert c.delete("/api/ki/schluessel").status_code == 200                       # nichts mehr da: kein Fehler
        arten = [v["art"] for v in c.get("/api/konto").json()["verlauf"]]
        assert arten.count("ki_schluessel_widerrufen") == 2                           # der alte einzeln, dann beide auf einmal
        assert c.put("/api/konto/passwort", json={"alt": NEU, "neu": PW}).json()["ki_schluessel"] == 0


def test_kontodatei_eines_zwischenstands_bekommt_die_spalte(tmp_path):
    """Eine Datei derselben Stufe, aber noch ohne die Spalte für das dritte Recht: beim Start ergänzt, vorhandene Schlüssel behalten das kleinere."""
    schema = "\n".join(z for z in konten.SCHEMA.read_text(encoding="utf-8").split("\n") if not z.strip().startswith("ohne_rueckweg"))
    con = sqlite3.connect(tmp_path / "konten.sqlite")
    con.executescript(schema)
    con.close()
    k = Konten(tmp_path, Einstellungen())
    k.anlegen("erika", PW)
    zugang.einstellen(k, 1, erlaubt=True)
    with k._tx() as c:
        c.execute("INSERT INTO ki_zugang(konto_id, name, anfang, hash, recht, angelegt, bis) VALUES (1, 'Alt', 'x', x'00', 'schreiben', 1, 2)")
    for _ in range(2):
        k.starten()
    zugang.anlegen(k, 1, "Neu", recht="schreiben", ohne_rueckweg=True)
    assert {z["name"]: z["ohne_rueckweg"] for z in zugang.liste(k, 1)} == {"Alt": False, "Neu": True}
    with pytest.raises(sqlite3.IntegrityError), k._tx() as c:
        c.execute("UPDATE ki_zugang SET recht = 'lesen' WHERE name = 'Neu'")

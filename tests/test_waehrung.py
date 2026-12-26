"""Eine Währung sind genau drei Großbuchstaben (Kurse und Papiere kennen dazu Pence, GBp): geprüft an jedem Eingang und noch einmal im
Kurslauf. Der Wert eines Kontos verhindert nie den Abruf für andere Konten. Alles erfunden."""
import json
import logging

import pytest

from lotwise import db
from lotwise.einlesen import antworten, datei_gesamt, stapel
from lotwise.kern import buchen
from lotwise.kern.buchen import Regelverstoss
from lotwise.kurse import indizes, quellen, stammdaten
from lotwise.meldungen import db as mdb
from tests.muster.depot import leere_db, papier, roh
from tests.test_import_gesamt import _geaendert, _setz, _spalte, export, frisch  # noqa: F401
from tests.test_kurse_quellen import HEUTE, Netz, Schlaf, chart, ezb
from tests.test_kurse_tag import konto_an, papier_mit_regel, tag  # noqa: F401
from tests.test_meldungen_daten import lage  # noqa: F401
from tests.test_web_papiere import c, con, env  # noqa: F401

FALSCH = ["A B", "A?B", "usd", "US", "USDT", "ÄÖÜ", "U\nD", "US1", "USD\n"]


def konto(tmp_path, name, *waehrungen):
    k = leere_db(tmp_path / f"{name}.sqlite")
    for i, w in enumerate(waehrungen, 1):
        papier(k, f"ZZ00{name.upper()[:4]:0<4}{i:04d}", pid=i, waehrung=w)
    return k


def alle(cons, netz, **kw):
    return quellen.lauf_alle(cons, netz, schlafen=Schlaf(), heute=HEUTE, **kw)


def ezb_adressen(netz):
    return [u for u in netz.adressen if u.startswith(quellen.EZB)]


# --- Kurslauf ---
def test_falsche_waehrung_eines_kontos_haelt_die_devisen_der_anderen_nicht_auf(tmp_path, caplog):
    boese, gut = konto(tmp_path, "boes", "A B", "CHF"), konto(tmp_path, "gutt", "USD")
    boese.execute("INSERT INTO bankkonto(nummer, waehrung) VALUES ('99900', 'A?B')")
    netz = Netz(ezb_antwort=ezb(("USD", "2026-12-14", "1.25"), ("CHF", "2026-12-14", "0.95")))
    with caplog.at_level(logging.WARNING):
        a, b = alle([boese, gut], netz, namen=["7", "8"])
    assert len(ezb_adressen(netz)) == 1 and "/D.CHF+USD.EUR." in ezb_adressen(netz)[0]
    assert gut.execute("SELECT count(*) FROM devisenkurs").fetchone()[0] == 1 and b["ergebnis"] == "ok" and "waehrung_ungueltig" not in b
    assert a["ergebnis"] == "warnung" and a["waehrung_ungueltig"] == ["bankkonto.waehrung", "papier.waehrung"]
    assert boese.execute("SELECT waehrung FROM devisenkurs").fetchall()[0][0] == "CHF"       # die richtigen Währungen bekommt es weiter
    meldung = boese.execute("SELECT meldung FROM lauf ORDER BY id DESC").fetchone()[0]
    assert json.loads(meldung)["waehrung_ungueltig"] == a["waehrung_ungueltig"]
    assert "konto=7 feld=papier.waehrung" in caplog.text and "konto=8" not in caplog.text
    assert "A B" not in caplog.text + meldung and "A?B" not in caplog.text + meldung
    assert boese.execute("SELECT waehrung FROM papier WHERE id = 1").fetchone()[0] == "A B"  # nie still geändert


def test_pence_zaehlen_im_kurslauf_als_pfund(tmp_path):
    netz = Netz()
    erg, = alle([konto(tmp_path, "penc", "GBp")], netz)
    assert "/D.GBP.EUR." in ezb_adressen(netz)[0] and "waehrung_ungueltig" not in erg


@pytest.mark.parametrize("fehler", [quellen.Abruffehler("zu_gross"), quellen.Abruffehler(414), quellen.Abruffehler(None), ValueError("Format")])
def test_scheitert_die_gemeinsame_devisenanfrage_holt_jedes_konto_seine_eigene(tmp_path, fehler):
    """Zu viele Währungen oder zu lange Historie eines Kontos machen die gemeinsame Antwort zu groß."""
    viele, gut = konto(tmp_path, "viel", "XAA", "XAB"), konto(tmp_path, "gutt", "USD")
    adressen = []

    def netz(url):
        adressen.append(url)
        if "XAA" in url:
            raise fehler
        return ezb(("USD", "2026-12-14", "1.25"))
    a, b = alle([viele, gut], netz)
    assert gut.execute("SELECT count(*) FROM devisenkurs").fetchone()[0] == 1 and b["ergebnis"] == "ok"
    assert a["ergebnis"] in ("warnung", "fehler") and len(adressen) == 3 and a["abrufe_ezb"] == 3
    assert db.einstellung(viele, quellen.EZB_AB, None) is None and set(db.einstellung(gut, quellen.EZB_AB, None)) == {"USD"}


def test_abgelehnte_devisenanfrage_wird_nicht_je_konto_wiederholt(tmp_path):
    netz = Netz(ezb_antwort=429)
    alle([konto(tmp_path, "eins", "CHF"), konto(tmp_path, "zwei", "USD")], netz)
    assert len(ezb_adressen(netz)) == 1


def test_unlesbarer_quellplatz_eines_kontos_haelt_die_kurse_tagsueber_der_anderen_nicht_auf(tag):  # noqa: F811
    papier_mit_regel(tag.m, tag.alle[1], tag.dcons["zweit"])
    konto_an(tag.alle[1])
    k = mdb.oeffnen(tag.alle[1])
    k.execute("INSERT INTO quellplatz(isin, quelle, platz, bestimmt) SELECT ziel_id, ?, 'Tradegate', 'kaputt' FROM regel", (tag.quelle.KENNUNG,))
    k.close()
    tag.uhr_test.t += 1200
    tag.quelle.setze("Tradegate", "ZZ00NORD0001", 105.5, tag.uhr_test.t - 900)
    assert tag.lauf() == "fehler"                        # das andere Konto; dieses bekommt seinen Kurs
    k = mdb.oeffnen(tag.konto)
    assert k.execute("SELECT preis FROM kurs_tag").fetchone()[0] == 105.5
    k.close()


# --- Eingänge ---
@pytest.mark.parametrize("w", FALSCH)
def test_papier_anlegen_und_aendern(c, w):  # noqa: F811
    r = c.post("/api/papiere", json={"papier": {"isin": "ZZ00NEUE0012", "waehrung": w}})
    assert r.status_code == 422 and "waehrung" in r.json()["fehler"]["felder"]
    r = c.put("/api/papiere/ZZ00POLA0004", json={"felder": {"waehrung": w}})
    assert r.status_code == 422 and "waehrung" in r.json()["fehler"]["felder"]


@pytest.mark.parametrize("w", ["USD", "GBp"])
def test_richtige_waehrungen_gehen_weiter(c, w):  # noqa: F811
    assert c.post("/api/papiere", json={"papier": {"isin": "ZZ00NEUE0012", "waehrung": w}}).status_code == 201


def test_vorhandener_falscher_wert_hindert_andere_aenderungen_nicht(tmp_path):
    k = konto(tmp_path, "altt", "A B")
    buchen.papier_aendern(k, 1, {"name": "Neuer Name", "waehrung": "A B"})
    assert tuple(k.execute("SELECT name, waehrung FROM papier").fetchone()) == ("Neuer Name", "A B")


@pytest.mark.parametrize("w", FALSCH)
def test_buchung_von_hand_und_korrektur(tmp_path, w):
    k = konto(tmp_path, "hand", "EUR")
    b = {"art": "dividende", "isin": "ZZ00HAND0001", "datum": "2026-01-02", "netto": 1}
    for feld in ("kurs_waehrung", "waehrung_fw"):
        art = {**b, "art": "kauf", "stueck": 1} if feld == "kurs_waehrung" else b
        assert feld in buchen.aus_api(k, {**art, feld: w})[1]
        assert feld not in buchen.aus_api(k, {**art, feld: "USD"})[1]
    bid = roh(k, "kauf", "2026-01-02", stueck_e6=10**6, netto_ct=100)
    with pytest.raises(Regelverstoss) as e:
        buchen.korrigieren(k, bid, {"kurs_waehrung": w})
    assert "kurs_waehrung" in e.value.felder


@pytest.mark.parametrize("w", FALSCH)
def test_papier_aus_import_und_aus_der_frage(tmp_path, w):
    with pytest.raises(Regelverstoss):
        stapel._papiere_pruefen({"2": {"isin": "ZZ00NEUE0012", "waehrung": w}})
    with pytest.raises(Regelverstoss) as e:
        antworten._papier_anlegen(konto(tmp_path, "frag"), None, {}, {"papier": {"isin": "ZZ00NEUE0012", "waehrung": w}})
    assert "waehrung" in e.value.felder


def test_lotwise_csv_mit_falscher_waehrung_ist_nicht_lesbar(tmp_path):
    k = konto(tmp_path, "csvv", "EUR")
    def zeile(w):
        text = f"Datum;Art;ISIN;Stück;Kurs;Währung;Devisenkurs;Betrag\n2026-03-02;kauf;ZZ00CSVV0001;10;25;{w};1,25;200\n"
        return stapel.vorschau(k, stapel.lesen(text.encode()))["zeilen"][0]
    assert zeile("USD")["ergebnis"] == "neu" and zeile("usd")["buchung"]["kurs_waehrung"] == "USD"      # die Datei darf klein schreiben
    for w in ("A B", "A?B", "US", "U1D"):
        z = zeile(w)
        assert z["ergebnis"] == "nicht_lesbar" and "Großbuchstaben" in str(z)


@pytest.mark.parametrize("w", ["A B", "usd", "A?B"])
@pytest.mark.parametrize("tabelle, spalte", [("devisenkurs", "waehrung")])      # was in alten Beständen stehen kann: test_export_schlechte_werte.py
def test_gesamtexport_mit_falscher_waehrung(export, tmp_path, tabelle, spalte, w):  # noqa: F811
    ziel = frisch(tmp_path)
    with pytest.raises(Regelverstoss) as e:
        datei_gesamt.einspielen(ziel, _geaendert(export, _setz(tabelle, spalte, w)))
    assert f"Spalte {spalte}" in str(e.value) and w not in str(e.value)


@pytest.mark.parametrize("tabelle", ["bankkonto", "kontobewegung"])
def test_gesamtexport_bankkonto_und_pence(tabelle):
    assert datei_gesamt._wert(tabelle, "waehrung", "A B") and datei_gesamt._wert(tabelle, "waehrung", "GBp")
    assert datei_gesamt._wert(tabelle, "waehrung", "USD") is None and datei_gesamt._wert("papier", "waehrung", "GBp") is None


def test_kursquelle_mit_falscher_waehrung_wird_nicht_vorgeschlagen(tmp_path):
    suche = json.dumps({"quotes": [{"symbol": "NEU.X", "quoteType": "EQUITY", "exchange": "JNB", "longname": "Neu"}]}).encode()

    def netz(url):
        return suche if "/search" in url else chart("NEU.X", [("2026-12-14", 5.0)], waehrung="ZAc")
    v = stammdaten.vorschlag("ZZ00NEUE0012", netz, beleg_waehrung="A B", schlafen=Schlaf())
    assert v["waehrung"] == "EUR" and v["kandidaten"] == [] and "waehrung" in v["annahmen"]
    with pytest.raises(Regelverstoss):
        indizes.suchen("ZZ00NEUE0012", netz)


def test_kurse_in_falscher_waehrung_werden_nicht_gespeichert(tmp_path):
    k = leere_db(tmp_path / "k.sqlite")
    papier(k, "ZZ00AAAA0001", pid=1, waehrung="ZAC", kursquelle="yahoo", symbol="A.X")
    roh(k, "kauf", "2026-01-05", papier_id=1, stueck_e6=10**6, netto_ct=100)
    alle([k], Netz({"A.X": chart("A.X", [("2026-12-14", 5.0)], waehrung="ZAc")}))
    assert k.execute("SELECT count(*) FROM kurs").fetchone()[0] == 0


# --- Hinweis im Abgleich ---
def test_abgleich_meldet_vorhandene_falsche_waehrungen(c, con):  # noqa: F811
    assert c.get("/api/abgleich").json()["hinweise"] == []
    con.execute("UPDATE papier SET waehrung = 'A B' WHERE isin = 'ZZ00POLA0004'")
    con.execute("INSERT INTO bankkonto(nummer, waehrung) VALUES ('123456799', 'x?y')")
    con.commit()
    r = c.get("/api/abgleich")
    assert r.json()["hinweise"] == [{"art": "waehrung_ungueltig", "feld": "bankkonto.waehrung", "anzahl": 1, "bei": ["…99"]},
                                    {"art": "waehrung_ungueltig", "feld": "papier.waehrung", "anzahl": 1, "bei": ["ZZ00POLA0004"]}]
    assert "A B" not in r.text and "x?y" not in r.text

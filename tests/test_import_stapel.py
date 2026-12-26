"""Import von CSV-Dateien als Stapel (Vorschau, Doppelprüfung, Stapel, Rückweg).
Vorschau je Zeile, dieselbe Doppelprüfung wie Handeingabe und Beleg, Übernahme nur mit dem datenstand der Vorschau."""
import json
import time
from collections import defaultdict

import pytest

from lotwise import db
from lotwise.ausgabe import export_pp, export_wealthfolio, vorlage_lotwise
from lotwise.einlesen import annahme, stapel
from lotwise.kern import buchen
from lotwise.kern.ableitung import ableiten
from lotwise.kurse import quellen, reihen
from tests import test_einlesen_muster as em
from tests.muster import depot as m

KOPF = "Datum;Art;ISIN;Stück;Betrag;Gebühren;Notiz;Papiername\n"


def kein_netz(url):
    raise quellen.Abruffehler(None)


def datei(text, **kw):
    return stapel.lesen(text.encode("utf-8"), **kw)


def vorschau(con, text, **kw):
    d = datei(text, **kw)
    return stapel.vorschau(con, d, stapel.vorschlaege(con, d, kein_netz))


def nimm(con, text, auswahl=None, papiere=None, **kw):
    d = datei(text, **kw)
    v = stapel.vorschau(con, d, stapel.vorschlaege(con, d, kein_netz))
    if papiere is None:   # alle vorgeschlagenen Papiere bestätigen
        papiere = {z["nr"]: z["vorschlag"] for z in v["zeilen"] if z.get("vorschlag")}
    if auswahl is None:
        auswahl = [z["nr"] for z in v["zeilen"] if z["ergebnis"] in ("neu", "papier_unbekannt")]
    return stapel.uebernehmen(con, d, auswahl=auswahl, datenstand=v["datenstand"], papiere=papiere)


@pytest.fixture
def con(tmp_path):
    c = em.leer(tmp_path / "depot.sqlite")
    yield c
    c.close()


def ergebnisse(v):
    return [z["ergebnis"] for z in v["zeilen"]]


# --- Vorschau ---

def test_vorschau_speichert_nichts(con):
    stand = db.datenstand(con)
    v = vorschau(con, KOPF + "2026-03-02;kauf;ZZ00NORD0002;10;250;;;\n2026-03-03;kauf;ZZ00NEUE0012;5;100;;;Neue Muster AG\n"
                       "2026-03-04;kauf;ZZ00NORD0002;zehn;1;;;\n")
    assert ergebnisse(v) == ["neu", "papier_unbekannt", "nicht_lesbar"]
    assert v["zeilen"][0]["buchung"]["isin"] == "ZZ00NORD0002" and v["zeilen"][0]["buchung"]["netto"] == 250.0
    assert v["zeilen"][1]["vorschlag"]["isin"] == "ZZ00NEUE0012" and v["zeilen"][1]["vorschlag"]["name"] == "Neue Muster AG"
    assert v["zeilen"][2]["grund"].startswith("Spalte Stück:") and v["zeilen"][2]["spalte"] == "Stück" and v["zeilen"][2]["roh"]
    assert v["summen"] == {"neu": 1, "schon_gebucht": 0, "doppelt_verdacht": 0, "nicht_lesbar": 1, "papier_unbekannt": 1,
                          "uebersprungen": 0}
    assert v["datenstand"] == stand == db.datenstand(con) and v["format"] == "lotwise" and len(v["sha256"]) == 64
    assert em.zahl(con, "SELECT count(*) FROM buchung") == 0
    assert em.zahl(con, "SELECT count(*) FROM papier") == 3 and not con.in_transaction


def test_gleiche_zeilen_derselben_datei_werden_gefragt(con):
    v = vorschau(con, KOPF + "2026-03-02;kauf;ZZ00NORD0002;10;250;;;\n2026-03-02;kauf;ZZ00NORD0002;10;250;;;\n")
    assert ergebnisse(v) == ["neu", "doppelt_verdacht"]
    assert v["zeilen"][1]["treffer"] == [{"zeile": 2, "stufe": "gleich", "grund": "gleiche Zeile in derselben Datei"}]
    r = nimm(con, KOPF + "2026-03-02;kauf;ZZ00NORD0002;10;250;;;\n2026-03-02;kauf;ZZ00NORD0002;10;250;;;\n", auswahl=[2, 3])
    assert len(r["buchungen"]) == 2   # zwei echte Käufe: nach Bestätigung beide gebucht


def test_mehrdeutig_als_frage(con):
    text = KOPF + "03/04/2026;kauf;ZZ00NORD0002;1.080;5000;;;\n"
    v = vorschau(con, text)
    assert ergebnisse(v) == ["nicht_lesbar"] and [f["frage"] for f in v["fragen"]] == ["datum"]
    v = vorschau(con, text, optionen={"datum": "tag_monat", "dezimal": "komma"})
    assert ergebnisse(v) == ["neu"] and v["zeilen"][0]["buchung"]["stueck"] == 1080 and v["zeilen"][0]["buchung"]["datum"] == "2026-04-03"


def test_beispielzeilen_der_vorlage_werden_nie_importiert(con):
    v = stapel.vorschau(con, stapel.lesen(vorlage_lotwise.vorlage("de")), {})
    assert set(ergebnisse(v)) == {"uebersprungen"} and all("Beispiel" in z["grund"] for z in v["zeilen"])


def test_ueberverkauf_in_der_vorschau_und_bei_uebernahme(con):
    text = KOPF + "2026-03-02;kauf;ZZ00NORD0002;10;250;;;\n2026-03-05;verkauf;ZZ00NORD0002;15;400;;;\n"
    v = vorschau(con, text)
    assert v["ueberverkauf"] == [{"nr": 3, "fehlend": 5.0}]
    with pytest.raises(buchen.Konflikt) as e:
        nimm(con, text)
    assert e.value.grund == "ueberverkauf" and e.value.daten["ueberverkauf"][0]["nr"] == 3
    assert em.zahl(con, "SELECT count(*) FROM buchung") == 0 and em.zahl(con, "SELECT count(*) FROM stapel") == 0


def test_unbekannte_wkn_und_unbekanntes_depot(con):
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweitdepot')")
    v = vorschau(con, "Datum;Art;WKN;ISIN;Stück;Betrag\n2026-03-02;kauf;ZZ9999;;1;10\n2026-03-02;kauf;;ZZ00NORD0002;1;10\n")
    assert ergebnisse(v) == ["nicht_lesbar", "nicht_lesbar"]
    assert "WKN" in v["zeilen"][0]["grund"] and "Depot" in v["zeilen"][1]["grund"]


# --- Übernahme ---

def test_uebernahme_als_stapel_und_dieselbe_datei_zweimal(con):
    text = KOPF + "2026-03-02;kauf;ZZ00NORD0002;10;250;;eigene Notiz;\n2026-03-03;kauf;ZZ00NEUE0012;5;100;;;Neue Muster AG\n"
    r = nimm(con, text)
    assert len(r["buchungen"]) == 2 and r["stapel"]["format"] == "lotwise" and r["stapel"]["buchungen"] == 2
    b = buchen.als_api(con, r["buchungen"][0])
    assert (b["quelle"], b["stapel_id"], b["notiz"], b["einstand_quelle"]) == ("datei", r["stapel"]["id"], "eigene Notiz", "eigen")
    assert em.zahl(con, "SELECT count(*) FROM papier WHERE isin = 'ZZ00NEUE0012' AND name = 'Neue Muster AG'") == 1
    stand = db.datenstand(con)
    v = vorschau(con, text)
    assert v["schon_importiert"] == r["stapel"]["id"] and ergebnisse(v) == ["schon_gebucht", "schon_gebucht"]
    with pytest.raises(buchen.Regelverstoss):   # nichts Neues ausgewählt: leere Auswahl ist ein Fehler
        nimm(con, text)
    assert db.datenstand(con) == stand


def test_uebernahme_nur_mit_datenstand_der_vorschau(con):
    d = datei(KOPF + "2026-03-02;kauf;ZZ00NORD0002;10;250;;;\n")
    v = stapel.vorschau(con, d, {})
    buchen.anlegen(con, {"art": "kauf", "isin": "ZZ00WELT0001", "datum": "2026-01-02", "stueck": 1, "netto": 1})
    with pytest.raises(buchen.Konflikt) as e:
        stapel.uebernehmen(con, d, auswahl=None, datenstand=v["datenstand"], papiere={})
    assert e.value.grund == "veraltet"


def test_auswahl_und_papiere_werden_geprueft(con):
    d = datei(KOPF + "2026-03-02;kauf;ZZ00NORD0002;10;250;;;\n2026-03-03;kauf;ZZ00NEUE0012;5;100;;;\nkaputt;kauf;;;;;;\n")
    stand = db.datenstand(con)
    with pytest.raises(buchen.Regelverstoss):
        stapel.uebernehmen(con, d, auswahl=[4], datenstand=stand, papiere={})          # nicht lesbare Zeile
    with pytest.raises(buchen.Regelverstoss):
        stapel.uebernehmen(con, d, auswahl=[3], datenstand=stand, papiere={})          # Papier nicht bestätigt
    with pytest.raises(buchen.Regelverstoss):
        stapel.uebernehmen(con, d, auswahl=[3], datenstand=stand,
                           papiere={"3": {"isin": "ZZ00NEUE0012", "name": "X", "art": "Raumschiff"}})   # Wert außerhalb der Liste
    with pytest.raises(buchen.Regelverstoss):
        stapel.uebernehmen(con, d, auswahl=[3], datenstand=stand, papiere={"3": {"isin": "ZZ00ANDERS01", "name": "X"}})
    r = stapel.uebernehmen(con, d, auswahl=None, datenstand=stand, papiere={})       # Standard: alle neuen
    assert len(r["buchungen"]) == 1


def test_ohne_netz_mit_dem_namen_aus_der_datei(con):
    r = nimm(con, KOPF + "2026-03-03;kauf;ZZ00NEUE0012;5;100;;;Neue Muster AG\n")
    p = con.execute("SELECT name, kursquelle, symbol FROM papier WHERE isin = 'ZZ00NEUE0012'").fetchone()
    assert (p["name"], p["symbol"]) == ("Neue Muster AG", None) and p["kursquelle"] in ("bank", "hand") and r["buchungen"]


def test_vorschlag_aus_den_stammdaten(con, monkeypatch):
    monkeypatch.setattr(stapel.stammdaten, "vorschlag", lambda isin, netz, bankname=None: {
        "isin": isin, "name": "Gefunden AG", "art": "Aktie", "land": "Deutschland", "branche": None, "anlageklasse": "Aktien",
        "waehrung": "EUR", "kursquelle": "yahoo", "symbol": "GEF.DE", "kandidaten": [{"symbol": "GEF.DE"}]})
    v = vorschau(con, KOPF + "2026-03-03;kauf;ZZ00NEUE0012;5;100;;;Name aus Datei\n")
    assert v["zeilen"][0]["vorschlag"]["name"] == "Gefunden AG" and v["zeilen"][0]["vorschlag"]["symbol"] == "GEF.DE"


def test_neues_depot_aus_dem_namen(tmp_path):
    c = db.oeffnen(tmp_path / "leer.sqlite")   # frische App ohne Depot
    r = nimm(c, "Datum;Art;ISIN;Stück;Betrag;Depot\n2026-03-02;kauf;ZZ00NORD0002;10;250;Familie\n")
    assert c.execute("SELECT name FROM depot").fetchall()[0][0] == "Familie" and r["buchungen"]
    c.close()


# --- Doppelte über Belege ---

def test_datei_nach_gebuchten_belegen_ist_schon_gebucht(con, tmp_path):
    em.nummern_eintragen(con)
    annahme.einreichen(con, [("a.pdf", em.datei(em.abrechnung()))], tmp_path / "belege", lesen=em.lesen)
    v = vorschau(con, KOPF + "2026-03-13;kauf;ZZ00NORD0002;40;1029,90;9,90;;\n")
    assert ergebnisse(v) == ["schon_gebucht"] and v["zeilen"][0]["treffer"][0]["mit_beleg"]


def test_beleg_nach_datei_wird_verknuepft(con, tmp_path):
    r = nimm(con, KOPF + "2026-03-13;kauf;ZZ00NORD0002;40;1029,90;9,90;;\n")
    bid = r["buchungen"][0]
    aus = annahme.einreichen(con, [("a.pdf", em.datei(em.abrechnung()))], tmp_path / "belege", lesen=em.lesen)
    assert aus["dateien"][0]["ergebnis"] == "verknuepft" and aus["dateien"][0]["buchungen"] == [bid]
    assert em.zahl(con, "SELECT count(*) FROM buchung WHERE aktiv = 1") == 1


# --- Stapel zurücknehmen ---

def test_stapel_zuruecknehmen_ohne_und_mit_hindernis(con, tmp_path):
    r = nimm(con, KOPF + "2026-03-13;kauf;ZZ00NORD0002;40;1029,90;9,90;;\n2026-03-20;kauf;ZZ00WELT0001;1;50;;;\n")
    annahme.einreichen(con, [("a.pdf", em.datei(em.abrechnung()))], tmp_path / "belege", lesen=em.lesen)
    with pytest.raises(buchen.Konflikt) as e:
        stapel.zuruecknehmen(con, r["stapel"]["id"], None)
    assert e.value.grund == "stapel_hindernisse" and e.value.daten["hindernisse"] == [{"buchung_id": r["buchungen"][0], "hindernis": "verknuepft"}]
    r2 = nimm(con, KOPF + "2026-04-01;kauf;ZZ00KRAN0005;3;30;;;\n")
    aus = stapel.zuruecknehmen(con, r2["stapel"]["id"], "falsche Datei")
    assert aus["stapel"]["zurueckgenommen"] and aus["stapel"]["aktiv"] == 0 and aus["buchungen"] == r2["buchungen"]
    assert [s["id"] for s in stapel.liste(con)] == [r2["stapel"]["id"], r["stapel"]["id"]]
    # danach lässt sich dieselbe Datei wieder importieren
    assert nimm(con, KOPF + "2026-04-01;kauf;ZZ00KRAN0005;3;30;;;\n")["stapel"]["id"] != r2["stapel"]["id"]


# --- Rückweg der eigenen Exporte ---

def kennzahlen(con):
    """Je Papier: Bestand und Einsatz (Einstände plus zugekaufte Bezugsrechte, offene Einstände gezählt)."""
    aus = defaultdict(lambda: [0, 0.0, 0])
    for t in ableiten(con, m.kein_kurs).tranchen:
        k = aus[t["isin"]]
        k[0] += round(t["rest"] * 10**6)
        if t["einstand"] is None:
            k[2] += 1
        else:
            k[1] += t["einstand"]
        k[1] -= sum(e["netto"] for e in t["ertraege"] if e["typ"] == "bezugsrecht" and e["netto"] < 0)
    return {i: (b, round(e, 2), o) for i, (b, e, o) in aus.items()}


@pytest.fixture(scope="module")
def muster():
    c = m.bauen(":memory:")
    yield c
    c.close()


def _alles_nehmen(c, roh):
    d = stapel.lesen(roh)
    v = stapel.vorschau(c, d, {})
    assert {z["ergebnis"] for z in v["zeilen"]} <= {"neu", "papier_unbekannt"}, [z for z in v["zeilen"] if z["ergebnis"] not in ("neu", "papier_unbekannt")][:3]
    papiere = {z["nr"]: z["vorschlag"] for z in v["zeilen"] if z.get("vorschlag")}
    return stapel.uebernehmen(c, d, auswahl=[z["nr"] for z in v["zeilen"]], datenstand=v["datenstand"], papiere=papiere)


@pytest.mark.parametrize("format", ["pp", "wealthfolio", "lotwise"])
def test_rueckweg_gleicher_bestand_und_einsatz(muster, tmp_path, format):
    c = db.oeffnen(tmp_path / "leer.sqlite")
    if format == "pp":
        _alles_nehmen(c, export_pp.depot_csv(muster).inhalt)
        _alles_nehmen(c, export_pp.konto_csv(muster).inhalt)
    elif format == "wealthfolio":
        _alles_nehmen(c, export_wealthfolio.csv_datei(muster).inhalt)
    else:
        _alles_nehmen(c, vorlage_lotwise.export(muster).inhalt)
    assert kennzahlen(c) == kennzahlen(muster)
    c.close()


@pytest.mark.parametrize("format", ["pp-depot", "pp-konto", "wealthfolio", "lotwise"])
def test_eigener_export_in_dieselbe_app_ist_schon_gebucht(muster, format):
    roh = {"pp-depot": lambda: export_pp.depot_csv(muster).inhalt, "pp-konto": lambda: export_pp.konto_csv(muster).inhalt,
           "wealthfolio": lambda: export_wealthfolio.csv_datei(muster).inhalt, "lotwise": lambda: vorlage_lotwise.export(muster).inhalt}[format]()
    v = stapel.vorschau(muster, stapel.lesen(roh), {})
    assert v["format"] == format
    # Ausnahme: was das Format verliert und dabei eingeordnet wird (Unterart einer Erstattung), ist ein Fall für die Frage
    anders = [z for z in v["zeilen"] if z["ergebnis"] != "schon_gebucht"]
    assert all(z["ergebnis"] == "doppelt_verdacht" and any("eingeordnet" in h for h in z["hinweise"]) for z in anders), anders[:3]
    assert len(anders) <= 1 and len(v["zeilen"]) > 30


def test_lotwise_rueckweg_gleiche_tranchen(muster, tmp_path):
    c = db.oeffnen(tmp_path / "leer.sqlite")
    _alles_nehmen(c, vorlage_lotwise.export(muster).inhalt)
    felder = ("isin", "datum", "zeit", "stueck", "rest", "faktor", "einheit", "kurs", "datum_von", "datum_bis", "notiz", "einstand_quelle")

    def sicht(con):
        return sorted((tuple(t[f] for f in felder), t["einstand"] if t["isin"] != "ZZ00STRN0008" else None,
                       tuple((a["datum"], a["stueck"], a["netto"]) for a in t["abgaenge"]),
                       tuple(sorted((e["datum"], e["typ"], e["netto"]) for e in t["ertraege"] if e["typ"] != "bezugsrecht")))
                      for t in ableiten(con, m.kein_kurs).tranchen)
    assert sicht(c) == sicht(muster)
    c.close()


# --- Größe ---

@pytest.mark.messung
def test_5000_zeilen_vorschau_unter_10_sekunden(tmp_path):
    c = em.leer(tmp_path / "gross.sqlite", papiere=())
    zeilen = [KOPF.rstrip("\n").replace(";Papiername", "")]
    for i in range(5000):
        isin = f"ZZ00GR{i % 25:04d}01"
        zeilen.append(f"{2010 + i // 400}-{1 + i % 12:02d}-{1 + i % 28:02d};kauf;{isin};{1 + i};{100 + i},50;1,00;")
    d = stapel.lesen(("\n".join(zeilen) + "\n").encode())
    start = time.monotonic()
    v = stapel.vorschau(c, d, {})
    dauer = time.monotonic() - start
    assert len(v["zeilen"]) == 5000 and set(ergebnisse(v)) == {"papier_unbekannt"}
    assert dauer < 10, dauer
    c.close()


def test_uebersprungen_ist_eigenes_ergebnis_und_nicht_waehlbar(con):
    text = ("Date,Type,Value,Transaction Currency,Fees,Taxes,Shares,ISIN,Security Name,Note\n"
            "2026-03-02T00:00,Interest Charge,\"-1,000.00\",EUR,,,,,,\n2026-03-05T00:00,Dividend,5.00,EUR,,,,ZZ00NORD0002,Nordlicht,\n")
    d = datei(text)
    v = stapel.vorschau(con, d, {})
    assert ergebnisse(v) == ["uebersprungen", "neu"] and v["summen"]["uebersprungen"] == 1 and "Wertpapiervorgang" in v["zeilen"][0]["grund"]
    with pytest.raises(buchen.Regelverstoss):
        stapel.uebernehmen(con, d, auswahl=[2], datenstand=v["datenstand"], papiere={})


def test_umtausch_alter_kauf_mit_heutiger_isin_ist_schon_gebucht(tmp_path):
    """PP schreibt an Käufe vor einem Umtausch die heutige ISIN und heutige Stück: Lotwise geht die Umtauschkette zurück."""
    c = m.leere_db(tmp_path / "u.sqlite")
    for isin in ("ZZ00ALTA0001", "ZZ00ZWIS0002", "ZZ00NEUE0003"):
        m.papier(c, isin, "Papier " + isin[4:8])
    buchen.anlegen(c, {"art": "kauf", "isin": "ZZ00ALTA0001", "datum": "2020-03-02", "stueck": 10, "netto": 1000, "quelle": "import"})
    buchen.anlegen(c, {"art": "kennungswechsel", "isin": "ZZ00ZWIS0002", "gegen_isin": "ZZ00ALTA0001", "datum": "2021-06-01",
                       "verh_z": 2, "verh_n": 1, "quelle": "import"})
    buchen.anlegen(c, {"art": "kennungswechsel", "isin": "ZZ00NEUE0003", "gegen_isin": "ZZ00ZWIS0002", "datum": "2022-06-01",
                       "verh_z": 3, "verh_n": 1, "quelle": "import"})
    roh = export_pp.depot_csv(c).inhalt
    assert b"ZZ00NEUE0003" in roh and b"ZZ00ALTA0001" not in roh
    v = stapel.vorschau(c, stapel.lesen(roh), {})
    z = v["zeilen"][0]
    assert z["ergebnis"] == "schon_gebucht" and z["buchung"]["isin"] == "ZZ00NEUE0003" and z["treffer"][0]["stufe"] == "umtausch"
    c.close()


# --- strenge Doppelprüfung des Dateiimports ---

I = "ZZ00NORD0002"


def h(c, **b):
    return buchen.anlegen(c, {"quelle": "import", **b})


def test_schon_gebucht_nur_bei_genau_gleichem_vorgang(con):
    h(con, art="kauf", isin=I, datum="2026-03-02", stueck=10, netto=250)
    h(con, art="dividende", isin=I, datum="2026-05-04", netto=3)
    v = vorschau(con, KOPF + f"2026-03-05;kauf;{I};10;255;;;\n2026-03-02;kauf;{I};10;250,01;;;\n2026-03-02;kauf;{I};10;250;;;\n")
    assert ergebnisse(v) == ["doppelt_verdacht", "doppelt_verdacht", "schon_gebucht"]
    assert v["zeilen"][0]["treffer"][0]["stufe"] == "aehnlich" and v["zeilen"][2]["treffer"][0]["stufe"] == "passt"
    v = vorschau(con, "Datum;Art;ISIN;Betrag\n" + f"2026-05-04;dividende;{I};20\n2026-05-04;dividende;{I};3\n")
    assert ergebnisse(v) == ["doppelt_verdacht", "schon_gebucht"]   # Sonderdividende nicht verschluckt, die gebuchte passt genau


def test_jede_vorhandene_buchung_nur_einmal(con):
    h(con, art="kauf", isin=I, datum="2026-03-02", stueck=10, netto=250)
    v = vorschau(con, KOPF + (f"2026-03-02;kauf;{I};10;250;;;\n" * 3))
    assert ergebnisse(v) == ["schon_gebucht", "doppelt_verdacht", "doppelt_verdacht"]
    assert {t["stufe"] for t in v["zeilen"][1]["treffer"]} == {"verbraucht", "gleich"}


def test_schon_gebucht_laesst_sich_ausdruecklich_uebernehmen(con):
    h(con, art="kauf", isin=I, datum="2026-03-02", stueck=10, netto=250)
    d = datei(KOPF + f"2026-03-02;kauf;{I};10;250;;;\n2026-03-03;kauf;{I};1;20;;;\n")
    v = stapel.vorschau(con, d, {})
    with pytest.raises(buchen.Regelverstoss):
        stapel.uebernehmen(con, d, auswahl=[], datenstand=v["datenstand"], papiere={})
    r = stapel.uebernehmen(con, d, auswahl=[2], datenstand=v["datenstand"], papiere={})   # schon_gebucht, ausdrücklich gewählt
    assert len(r["buchungen"]) == 1 and em.zahl(con, "SELECT count(*) FROM buchung WHERE stueck_e6 = 10000000") == 2


def test_nicht_waehlbar_sind_nur_uebersprungen_und_nicht_lesbar(con):
    d = datei(KOPF + f"2026-03-02;kauf;{I};10;250;;;\n#2026-03-02;kauf;{I};10;250;;;\nkaputt;kauf;{I};1;1;;;\n")
    stand = db.datenstand(con)
    for nr in (3, 4, 99):
        with pytest.raises(buchen.Regelverstoss):
            stapel.uebernehmen(con, d, auswahl=[nr], datenstand=stand, papiere={})


def test_rest_derselben_datei_spaeter(con):
    text = KOPF + f"2026-03-02;kauf;{I};10;250;;;\n2026-04-02;kauf;{I};11;260;;;\n"
    r = nimm(con, text, auswahl=[2])
    v = vorschau(con, text)
    assert v["schon_importiert"] == r["stapel"]["id"] and ergebnisse(v) == ["schon_gebucht", "neu"]
    r2 = nimm(con, text, auswahl=[3])
    assert r2["stapel"]["id"] == r["stapel"]["id"] and r2["stapel"]["buchungen"] == 2


def test_gleiche_anfrage_gleichzeitig_ergibt_einen_stapel(con):
    import threading
    pfad = con.execute("PRAGMA database_list").fetchone()[2]
    d = datei(KOPF + f"2026-03-02;kauf;{I};10;250;;;\n")
    v = stapel.vorschau(con, d, {})
    erg = []

    def lauf():
        x = db.oeffnen(pfad)
        try:
            erg.append(stapel.uebernehmen(x, d, auswahl=[2], datenstand=v["datenstand"], papiere={})["stapel"]["id"])
        finally:
            x.close()
    t = [threading.Thread(target=lauf) for _ in range(6)]
    [x.start() for x in t]
    [x.join() for x in t]
    assert len(erg) == 6 and len(set(erg)) == 1 and em.zahl(con, "SELECT count(*) FROM buchung") == 1


def test_gleicher_vorgang_in_anderem_depot_ist_verdacht(con):
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweit')")
    h(con, art="kauf", isin=I, datum="2026-03-02", stueck=10, netto=250, depot="eigen")
    h(con, art="split", isin=I, datum="2026-06-01", verh_z=2, verh_n=1, depot="eigen")
    v = vorschau(con, "Datum;Art;ISIN;Stück;Betrag;Verhältnis;Depot\n" + f"2026-03-02;kauf;{I};10;250;;Zweit\n"
                 f"2026-06-02;split;{I};;;2 für 1;Zweit\n2026-06-01;split;{I};;;2 für 1;Zweit\n2026-06-01;split;{I};;;2 für 1;Eigenes Depot\n")
    assert ergebnisse(v) == ["doppelt_verdacht", "doppelt_verdacht", "doppelt_verdacht", "schon_gebucht"]
    assert v["zeilen"][0]["treffer"][0]["stufe"] == "anderes_depot"


def test_lockere_suche_bei_anderem_papier(con):
    h(con, art="kauf", isin="ZZ00WELT0001", datum="2026-03-02", stueck=10, netto=250)
    v = vorschau(con, KOPF + f"2026-03-20;kauf;{I};10;250;;;\n")
    assert ergebnisse(v) == ["doppelt_verdacht"] and v["zeilen"][0]["treffer"][0]["stufe"] == "locker"


def test_stornierte_buchung_ist_nicht_schon_gebucht(con):
    o = h(con, art="kauf", isin=I, datum="2026-03-02", stueck=10, netto=250)
    h(con, art="kauf", isin=I, datum="2026-03-03", stueck=10, netto=250, storno_von=o)
    v = vorschau(con, KOPF + f"2026-03-02;kauf;{I};10;250;;;\n")
    assert ergebnisse(v) == ["doppelt_verdacht"] and v["zeilen"][0]["treffer"][0]["stufe"] == "storniert"


def _umtausch(tmp_path, a_nach_c=True):
    c = m.leere_db(tmp_path / "u.sqlite")
    for isin in ("ZZ00ALTA0001", "ZZ00ALTB0002", "ZZ00CNEU0003"):
        m.papier(c, isin, "Papier " + isin[4:8])
    if a_nach_c:   # C gab es schon und hatte einen eigenen Kauf; A wird in C getauscht
        h(c, art="kauf", isin="ZZ00CNEU0003", datum="2020-03-02", stueck=10, netto=1000)
        h(c, art="kauf", isin="ZZ00ALTA0001", datum="2020-05-04", stueck=40, netto=800)
        h(c, art="kennungswechsel", isin="ZZ00CNEU0003", gegen_isin="ZZ00ALTA0001", datum="2022-06-01", verh_z=1, verh_n=2)
    else:          # A und B gehen beide in C auf
        h(c, art="kauf", isin="ZZ00ALTA0001", datum="2020-05-04", stueck=40, netto=800)
        h(c, art="kauf", isin="ZZ00ALTB0002", datum="2020-07-06", stueck=30, netto=900)
        h(c, art="kennungswechsel", isin="ZZ00CNEU0003", gegen_isin="ZZ00ALTA0001", datum="2022-06-01", verh_z=1, verh_n=2)
        h(c, art="kennungswechsel", isin="ZZ00CNEU0003", gegen_isin="ZZ00ALTB0002", datum="2022-06-01", verh_z=1, verh_n=3)
    return c


@pytest.mark.parametrize("a_nach_c", [True, False])
def test_umtauschkette_pp_export_in_dieselbe_app(tmp_path, a_nach_c):
    c = _umtausch(tmp_path, a_nach_c)
    vorher = em.zahl(c, "SELECT count(*) FROM buchung")
    v = stapel.vorschau(c, stapel.lesen(export_pp.depot_csv(c).inhalt), {})
    assert ergebnisse(v) == ["schon_gebucht", "schon_gebucht"], v["zeilen"]
    assert v["fragen"] == []
    with pytest.raises(buchen.Regelverstoss):   # nichts Neues: es wird nie still doppelt gebucht
        stapel.uebernehmen(c, stapel.lesen(export_pp.depot_csv(c).inhalt), auswahl=None, datenstand=v["datenstand"], papiere={})
    assert em.zahl(c, "SELECT count(*) FROM buchung") == vorher
    c.close()


def test_umtausch_ohne_passende_buchung_wird_gefragt(tmp_path):
    c = _umtausch(tmp_path, True)
    text = "Datum;Typ;Wert;Buchungswährung;Stück;ISIN\n2021-01-04T00:00;Kauf;500,00;EUR;5;ZZ00CNEU0003\n"
    v = stapel.vorschau(c, stapel.lesen(text.encode()), {})
    assert ergebnisse(v) == ["nicht_lesbar"] and [f["frage"] for f in v["fragen"]] == ["umtausch"]
    v = stapel.vorschau(c, stapel.lesen(text.encode(), optionen={"umtausch": "damalig"}), {})
    assert ergebnisse(v) == ["neu"] and v["zeilen"][0]["buchung"]["isin"] == "ZZ00ALTA0001" and v["zeilen"][0]["buchung"]["stueck"] == 10
    v = stapel.vorschau(c, stapel.lesen(text.encode(), optionen={"umtausch": "datei"}), {})
    assert ergebnisse(v) == ["neu"] and v["zeilen"][0]["buchung"]["isin"] == "ZZ00CNEU0003" and v["zeilen"][0]["buchung"]["stueck"] == 5
    # nach dem Umtausch gekauft: keine Frage, gilt das Papier der Datei
    v = stapel.vorschau(c, stapel.lesen(text.replace("2021-01-04", "2023-01-04").encode()), {})
    assert ergebnisse(v) == ["neu"] and v["fragen"] == []
    c.close()


@pytest.mark.messung
def test_5000_zeilen_gegen_5000_buchungen_unter_15_sekunden(tmp_path):
    c = em.leer(tmp_path / "voll.sqlite", papiere=())
    for i in range(50):
        m.papier(c, f"ZZ00GR{i:04d}01")

    def text(ab):
        return "Datum;Art;ISIN;Stück;Betrag\n" + "".join(
            f"{2005 + i % 20}-{1 + i % 12:02d}-{1 + i % 28:02d};kauf;ZZ00GR{i % 50:04d}01;{1 + ab + i};{100 + ab + i}\n" for i in range(5000))
    nimm(c, text(0))
    d = stapel.lesen(text(50000).encode())
    start = time.monotonic()
    v = stapel.vorschau(c, d, {})
    assert time.monotonic() - start < 15 and set(ergebnisse(v)) == {"neu"}
    start = time.monotonic()
    stapel.uebernehmen(c, d, auswahl=None, datenstand=v["datenstand"], papiere={})
    assert time.monotonic() - start < 15
    c.close()


# --- Rücknahme stellt den alten Stand her ---

def inhalt(c):
    """Vollständiger Datenbankinhalt; ausgenommen nur der Stapel selbst (bleibt als zurückgenommen stehen) und der Zähler."""
    aus = {}
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
        if t not in ("stapel", "lauf"):
            aus[t] = sorted(tuple(r) for r in c.execute(f'SELECT * FROM "{t}"') if not (t == "einstellung" and r[0] == "datenstand"))
    # die Uhrzeit der letzten Selbstkontrolle gehört zum Betrieb: Sie ist nach jedem Schreibvorgang eine andere, sobald eine Sekunde vergangen ist
    aus["einstellung"] = [(k, {**json.loads(w), "zeit": None} if k == "selbstkontrolle" else w) for k, w in aus["einstellung"]]
    aus["trigger"] = sorted(tuple(r) for r in c.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"))
    return aus


def test_ruecknahme_stellt_den_vollstaendigen_alten_stand_her(con):
    h(con, art="kauf", isin=I, datum="2026-01-02", stueck=1, netto=10)
    vorher = inhalt(con)
    r = nimm(con, "Datum;Art;ISIN;Stück;Betrag;Depot;Papiername\n2026-03-02;kauf;ZZ00NEUE0012;10;250;Mein Depot;Neue AG\n"
                  f"2026-03-05;einlieferung;{I};3;;Mein Depot;\n2026-03-06;kauf;{I};2;20;Eigenes Depot;\n")
    assert em.zahl(con, "SELECT count(*) FROM pruefpunkt") >= 1 and em.zahl(con, "SELECT count(*) FROM depot") == 2
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) "
                "SELECT id, '2026-03-02', 'yahoo', 25, 'EUR', 'ok' FROM papier WHERE isin = 'ZZ00NEUE0012'")   # vom Kurslauf geholt
    time.sleep(1.1)                              # die Uhr läuft weiter; sonst hinge das Ergebnis am Sekundenwechsel
    stapel.zuruecknehmen(con, r["stapel"]["id"], None)
    assert inhalt(con) == vorher
    assert stapel.liste(con)[0]["zurueckgenommen"] and stapel.liste(con)[0]["buchungen"] == 0


def test_ruecknahme_hindernisse(con):
    r = nimm(con, KOPF + f"2026-03-02;kauf;{I};10;250;;;\n2026-03-02;bezug;{I};5;100;;;\n2026-03-03;kauf;{I};1;9;;;\n")
    kauf, bezug, dritter = r["buchungen"]
    s = buchen.anlegen(con, {"art": "kauf", "isin": I, "datum": "2026-03-03", "stueck": 10, "netto": 250, "storno_von": kauf})
    buchen.anlegen(con, {"art": "bezugsrecht", "isin": I, "datum": "2026-03-01", "netto": -5, "gehoert_zu": bezug})
    buchen.korrigieren(con, dritter, {"netto": 9.5}, "Marktwert festgeschrieben")   # Grund wie beim Kurslauf, aber Wert vorhanden
    stand = inhalt(con)
    with pytest.raises(buchen.Konflikt) as e:
        stapel.zuruecknehmen(con, r["stapel"]["id"], None)
    h_ = {(x["buchung_id"], x["hindernis"]) for x in e.value.daten["hindernisse"]}
    assert (s, "verweis") in h_ and (dritter, "korrigiert") in h_ and any(x == "verweis" for b_, x in h_ if b_ != s)
    assert inhalt(con) == stand


def test_ruecknahme_mit_spaeterem_verkauf_ist_ueberverkauf(con):
    r = nimm(con, KOPF + f"2026-03-02;kauf;{I};10;250;;;\n")
    h(con, art="verkauf", isin=I, datum="2026-05-02", stueck=5, netto=200)
    stand = inhalt(con)
    with pytest.raises(buchen.Konflikt) as e:
        stapel.zuruecknehmen(con, r["stapel"]["id"], None)
    assert e.value.grund == "ueberverkauf" and inhalt(con) == stand


def test_zwei_neue_papiere_in_einer_zeile_und_verdacht_mit_neuem_papier(con):
    d = datei("Datum;Art;ISIN;Gegenpapier;Stück;Betrag\n2026-08-03;abspaltung;ZZ00TOCH0012;ZZ00MUTT0013;10;250\n")
    v = stapel.vorschau(con, d, {})
    z = v["zeilen"][0]
    assert z["ergebnis"] == "papier_unbekannt" and [x["isin"] for x in z["vorschlaege"]] == ["ZZ00TOCH0012", "ZZ00MUTT0013"]
    with pytest.raises(buchen.Regelverstoss):   # nur ein Papier bestätigt
        stapel.uebernehmen(con, d, auswahl=[2], datenstand=v["datenstand"], papiere={2: z["vorschlag"]})
    r = stapel.uebernehmen(con, d, auswahl=[2], datenstand=v["datenstand"], papiere={2: z["vorschlaege"]})
    assert len(r["buchungen"]) == 1
    h(con, art="kauf", isin=I, datum="2026-03-02", stueck=10, netto=250)
    d = datei(KOPF + "2026-03-03;kauf;ZZ00NEUE0014;10;250;;;\n")   # locker ähnlich, Papier neu
    v = stapel.vorschau(con, d, {})
    z = v["zeilen"][0]
    assert z["ergebnis"] == "doppelt_verdacht" and z["vorschlag"]["isin"] == "ZZ00NEUE0014"
    assert stapel.uebernehmen(con, d, auswahl=[2], datenstand=v["datenstand"], papiere={2: z["vorschlaege"]})["buchungen"]


def test_pp_mit_gerundeter_heutiger_stueckzahl_ist_schon_gebucht(con):
    """Zusammenlegung 1:3: PP schreibt 33,333333 Stück; zurückgerechnet ungleich 100, vorwärts gerechnet aber genau die Zahl der Datei."""
    h(con, art="kauf", isin=I, datum="2026-01-02", stueck=100, netto=1000)
    h(con, art="split", isin=I, datum="2026-02-02", verh_z=1, verh_n=3)
    v = stapel.vorschau(con, stapel.lesen(export_pp.depot_csv(con).inhalt), {})
    assert ergebnisse(v) == ["schon_gebucht"] and v["zeilen"][0]["buchung"]["stueck"] == 99.999999


# --- Grenzfälle (Rest mit anderer Antwort, Cache, Papier in Gebrauch, Split, Kennung) ---

def test_rest_spaeter_mit_anderer_antwort_bucht_nie_doppelt(con):
    text = (KOPF + f"2026-03-02;kauf;{I};1.234;500;;;\n2026-03-04;kauf;{I};2;30;;;\n").encode()
    for opt, wahl in (({"dezimal": "punkt"}, [2]), ({"dezimal": "komma"}, [2, 3])):
        d = stapel.lesen(text, optionen=opt)
        v = stapel.vorschau(con, d, {})
        if opt["dezimal"] == "komma":
            z = v["zeilen"][0]
            assert z["ergebnis"] == "schon_gebucht" and z["hinweise"] == ["aus dieser Datei schon übernommen"]
            with pytest.raises(buchen.Regelverstoss):   # in diesem Stapel nicht wählbar, egal wie beantwortet
                stapel.uebernehmen(con, d, auswahl=wahl, datenstand=v["datenstand"], papiere={})
            wahl = [3]
        stapel.uebernehmen(con, d, auswahl=wahl, datenstand=v["datenstand"], papiere={})
    assert em.zahl(con, "SELECT count(*) FROM buchung") == 2


def test_vorschau_im_speicher_gilt_nur_fuer_dieselben_antworten(con):
    text = (KOPF + f"2026-03-02;kauf;{I};1.080;5000;;;\n").encode()
    v = stapel.vorschau(con, stapel.lesen(text), {})
    assert v["zeilen"][0]["ergebnis"] == "nicht_lesbar"   # Frage offen
    d = stapel.lesen(text, optionen={"dezimal": "komma"})   # gleicher datenstand, andere Antwort: nicht aus dem Speicher
    r = stapel.uebernehmen(con, d, auswahl=[2], datenstand=v["datenstand"], papiere={})
    assert len(r["buchungen"]) == 1


def test_ruecknahme_laesst_inzwischen_benutztes_papier_stehen(con):
    r = nimm(con, KOPF + "2026-03-02;kauf;ZZ00NEUE0012;10;250;;;Neue AG\n")
    h(con, art="dividende", isin="ZZ00NEUE0012", datum="2026-05-02", netto=5)   # von Hand, gehört nicht zum Stapel
    stapel.zuruecknehmen(con, r["stapel"]["id"], None)
    assert em.zahl(con, "SELECT count(*) FROM papier WHERE isin = 'ZZ00NEUE0012'") == 1


def test_ruecknahme_laesst_ein_papier_aus_dem_verlauf_stehen(con):
    """Sonst bekäme das nächste neue Papier dieselbe Id, und eine zurückgenommene Korrektur führte die Buchung dorthin."""
    r = nimm(con, KOPF + "2026-03-02;kauf;ZZ00NEUE0012;10;250;;;Neue AG\n")
    b = h(con, art="dividende", isin="ZZ00NEUE0012", datum="2026-05-02", netto=5)
    (k, *_) = buchen.korrigieren(con, b, {"isin": I}, "falsches Papier")
    stapel.zuruecknehmen(con, r["stapel"]["id"], None)
    buchen.ruecknehmen(con, k)
    assert buchen.als_api(con, b)["isin"] == "ZZ00NEUE0012"


def test_ruecknahme_eines_splits_mit_spaeteren_buchungen_ist_hindernis(con):
    h(con, art="kauf", isin=I, datum="2026-01-02", stueck=10, netto=100)
    r = nimm(con, "Datum;Art;ISIN;Verhältnis\n" + f"2026-02-02;split;{I};2 für 1\n")
    v = h(con, art="verkauf", isin=I, datum="2026-05-02", stueck=5, netto=60)
    with pytest.raises(buchen.Konflikt) as e:
        stapel.zuruecknehmen(con, r["stapel"]["id"], None)
    assert {(x["buchung_id"], x["hindernis"]) for x in e.value.daten["hindernisse"]} == {(v, "nach_split")}


def test_kennung_nur_aus_eigenen_exporten_und_nur_am_ende(con):
    h(con, art="kauf", isin=I, datum="2024-01-02", stueck=100, netto=1000)
    fremd = "Datum;Typ;Wert;Buchungswährung;Stück;ISIN;Notiz\n2024-05-02T00:00;Verkauf;-500,00;EUR;10;" + I + ";[lotwise art=knockout]\n"
    z = stapel.vorschau(con, stapel.lesen(fremd.encode()), {})["zeilen"][0]
    assert z["buchung"]["art"] == "verkauf" and z["buchung"]["notiz"] == "[lotwise art=knockout]"
    eigen = "Datum;Uhrzeit;ISIN;WKN;Wertpapiername;Wert;Buchungswährung;Gebühren;Steuern;Wechselkurs;Stück;Typ;Notiz;Depot\n" \
            f"2024-05-02;;{I};;N;500,00;EUR;0,00;0,00;;10;Verkauf;[lotwise art=knockout] danach;D\n" \
            f"2024-05-03;;{I};;N;500,00;EUR;0,00;0,00;;10;Verkauf;Notiz [lotwise art=knockout];D\n"
    a, b = stapel.vorschau(con, stapel.lesen(eigen.encode()), {})["zeilen"]
    assert a["buchung"]["art"] == "verkauf" and b["buchung"]["art"] == "knockout" and b["buchung"]["notiz"] == "Notiz"


def test_vorabpauschale_mit_anderem_brutto_im_lotwise_rueckweg_nennt_den_grund(con):
    """So kann sie in einem Bestand stehen; beim Einlesen gibt es dafür einen Feldfehler statt einer stillen Änderung."""
    h(con, art="kauf", isin=I, datum="2026-01-02", stueck=1, netto=100)
    v = h(con, art="vorabpauschale", isin=I, datum="2026-01-25", netto=-2)
    con.execute("UPDATE buchung SET brutto_ct = 1200 WHERE id = ?", (v,))
    con.commit()
    z = stapel.vorschau(con, stapel.lesen(vorlage_lotwise.export(con).inhalt), {})["zeilen"][-1]
    assert z["ergebnis"] == "nicht_lesbar" and "vor Steuern zählt hier nichts" in z["grund"]


def test_waehrung_des_neuen_papiers_fragt_in_vorschau_oder_bei_uebernahme(con):
    text = "Datum;Art;ISIN;Papiername;Stück;Kurs;Betrag\n2026-03-02;kauf;ZZ00NEUU0011;Neu US;10;100;1000\n"
    d = datei(text)
    usd = {"isin": "ZZ00NEUU0011", "name": "Neu US", "waehrung": "USD", "kursquelle": "hand"}
    v = stapel.vorschau(con, d, {"ZZ00NEUU0011": usd})   # Vorschlag kennt die Währung: Frage schon in der Vorschau
    assert [f["frage"] for f in v["fragen"]] == ["waehrung"] and v["zeilen"][0]["ergebnis"] == "nicht_lesbar"
    v = stapel.vorschau(con, d, {})                        # ohne Netz: EUR, keine Frage
    assert v["zeilen"][0]["ergebnis"] == "papier_unbekannt"
    with pytest.raises(buchen.Regelverstoss) as e:         # Nutzer bestätigt USD erst beim Übernehmen
        stapel.uebernehmen(con, d, auswahl=[2], datenstand=v["datenstand"], papiere={2: usd})
    assert e.value.daten["zeile"] == 2 and [f["frage"] for f in e.value.daten["fragen"]] == ["waehrung"]
    assert e.value.als_json()["fehler"]["fragen"][0]["antworten"]
    antworten = {"waehrung": "papier"}
    for _ in range(3):   # wie die Oberfläche: Frage beantworten und neu senden, bis nichts mehr offen ist
        try:
            r = stapel.uebernehmen(con, datei(text, optionen=antworten), auswahl=[2], datenstand=v["datenstand"], papiere={2: usd})
            break
        except buchen.Regelverstoss as f:
            antworten |= {x["frage"]: x["antworten"][0]["wert"] for x in f.daten["fragen"]}
    assert r["buchungen"] and antworten == {"waehrung": "papier", "betrag_kurs": "betrag"}
    assert con.execute("SELECT kurs_waehrung, netto_ct FROM buchung").fetchone()[:] == ("USD", 100000)


def test_betrag_gegen_kurs_nennt_beide_betraege_und_nimmt_einen_eigenen(con):
    text = "Datum;Art;ISIN;Stück;Kurs;Währung;Betrag\n2026-03-02;kauf;ZZ00NORD0002;10;25;EUR;251,50\n2026-03-03;kauf;ZZ00NORD0002;10;26;EUR;261,00\n"
    (f,) = stapel.vorschau(con, datei(text))["fragen"]
    assert f["zeilen"] == [{"nr": 2, "betrag": "251.50", "errechnet": "250.00"}, {"nr": 3, "betrag": "261.00", "errechnet": "260.00"}]
    assert [a["wert"] for a in f["antworten"]] == ["betrag", "errechnet"]
    assert f["gegenstand"] == {"nr": 2, "name": con.execute("SELECT name FROM papier WHERE isin = 'ZZ00NORD0002'").fetchone()[0], "datum": "2026-03-02", "stueck": 10, "kurs": 25}
    netto = lambda o: [z["buchung"]["netto"] for z in stapel.vorschau(con, datei(text, optionen=o))["zeilen"]]        # noqa: E731
    assert netto({"betrag_kurs": "errechnet"}) == [250, 260] and netto({"betrag_kurs": "betrag"}) == [251.5, 261]
    eigen = {"betrag_kurs": "betrag", "betraege": {"2": 250.75}}
    assert netto(eigen) == [250.75, 261]
    v = stapel.vorschau(con, datei(text, optionen=eigen))
    r = stapel.uebernehmen(con, datei(text, optionen=eigen), auswahl=[2, 3], datenstand=v["datenstand"], papiere={})
    assert [x[0] for x in con.execute("SELECT netto_ct FROM buchung WHERE id IN (?, ?) ORDER BY datum", r["buchungen"])] == [25075, 26100]
    stapel.zuruecknehmen(con, r["stapel"]["id"])
    assert con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1").fetchone()[0] == 0
    for falsch in ({"2": 0}, {"2": True}, {"x": 5}, [5], {"2": "251"}):
        with pytest.raises(buchen.Regelverstoss):
            datei(text, optionen={"betraege": falsch})


def test_csv_ohne_isin_spalte_nur_mit_kontobuchungen(con):
    """Ohne ISIN- oder WKN-Spalte wird eine Datei angenommen, wenn alle Zeilen Kontobuchungen (Gebühr, Steuer) sind."""
    text = "Datum;Art;Betrag;Unterart\n2016-05-20;Steuer;-12,30;steuerbelastung\n2016-07-01;Steuer;-4,10;steuerbelastung\n"
    r = nimm(con, text)
    assert len(r["buchungen"]) == 2
    with pytest.raises(Exception):
        datei("Datum;Art;Betrag\n2016-05-20;Kauf;-12,30\n")             # ein Kauf ohne Kennung: kein bekanntes Format


def test_kapitalrueckzahlung_und_dividende_am_selben_tag_sind_kein_doppelverdacht(con):
    isin = em.ISIN["nord"]
    nimm(con, f"Datum;Art;ISIN;Stück;Betrag\n2026-01-05;Kauf;{isin};100;1000\n")
    from lotwise.kern import buchen
    buchen.anlegen(con, {"art": "dividende", "isin": isin, "datum": "2026-04-20", "netto": 50.0, "quelle": "import"})   # aus einem Beleg
    v = vorschau(con, f"Datum;Art;ISIN;Betrag\n2026-04-20;Kapitalrückzahlung;{isin};50,00\n")
    assert ergebnisse(v) == ["neu"]


def test_zu_lange_notiz_wird_gekuerzt_und_gesagt(con):
    """Alte Notizen dürfen länger sein als heute erlaubt; der eigene Export muss sich trotzdem einlesen lassen."""
    text = KOPF + f"2026-03-02;kauf;ZZ00NORD0002;10;250;;{'n' * 2500};\n2026-03-03;kauf;ZZ00NORD0002;5;100;;{'n' * 2000};\n"
    v = vorschau(con, text)
    assert ergebnisse(v) == ["neu", "neu"] and "Notiz auf 2.000 Zeichen gekürzt" in v["zeilen"][0]["hinweise"] and v["zeilen"][1]["hinweise"] == []
    nimm(con, text)
    assert [len(n) for (n,) in con.execute("SELECT notiz FROM buchung ORDER BY id")] == [2000, 2000]


@pytest.mark.parametrize("feld, grenze", [("wkn", 100), ("symbol", 100), ("branche", 100), ("name", 200)])
def test_papier_im_import_hat_dieselben_grenzen_wie_sonst(con, feld, grenze):
    text = KOPF + "2026-03-02;kauf;ZZ00KN000036;10;250;;;\n"
    p = {"isin": "ZZ00KN000036", "name": "Neu AG", "waehrung": "EUR", "kursquelle": "hand"}
    with pytest.raises(buchen.Regelverstoss) as e:
        nimm(con, text, auswahl=[2], papiere={"2": {**p, feld: "x" * (grenze + 1)}})
    assert str(grenze) in e.value.felder["papiere"]
    nimm(con, text, auswahl=[2], papiere={"2": {**p, feld: "x" * grenze}})


def test_lange_leerzeichenkette_in_einer_zahl_haelt_nicht_auf(con):
    a = time.process_time()
    v = vorschau(con, KOPF + f"2026-03-02;kauf;ZZ00NORD0002;1{' ' * 100_000}x;250;;;\n")
    assert ergebnisse(v) == ["nicht_lesbar"] and time.process_time() - a < 2


# --- Rückweg: Anleihen und Steuererstattungen ---

def _rueckweg(quelle, ziel, format):
    """Eigener Export in eine leere Datenbank; gibt die Vorschauzeilen, die sich nicht übernehmen ließen."""
    aus, schlecht = {"pp": lambda: (export_pp.depot_csv(quelle), export_pp.konto_csv(quelle)),
                     "wealthfolio": lambda: (export_wealthfolio.csv_datei(quelle),),
                     "lotwise": lambda: (vorlage_lotwise.export(quelle),)}[format](), []
    for x in aus:
        d = stapel.lesen(x.inhalt)
        v = stapel.vorschau(ziel, d, stapel.vorschlaege(ziel, d, kein_netz))
        schlecht += [z["grund"] for z in v["zeilen"] if z["ergebnis"] == "nicht_lesbar"]
        nimm_ = [z["nr"] for z in v["zeilen"] if z["ergebnis"] in ("neu", "papier_unbekannt")]
        if nimm_:
            stapel.uebernehmen(ziel, d, auswahl=nimm_, datenstand=v["datenstand"],
                               papiere={z["nr"]: z["vorschlag"] for z in v["zeilen"] if z.get("vorschlag")})
    return schlecht


@pytest.mark.parametrize("format, einheit", [("wealthfolio", "prozent"), ("wealthfolio", "stueck"), ("lotwise", "prozent")])
def test_anleihe_behaelt_ihren_wert_auf_dem_rueckweg(tmp_path, format, einheit):
    """Ohne Kurs von Yahoo oder Bank zählt der Kurs der Buchung: 10.000 € Nennwert zu 101,23 % sind 10.123 €."""
    alt, neu = m.leere_db(tmp_path / "alt.sqlite"), m.leere_db(tmp_path / "neu.sqlite")
    for c in (alt, neu):
        m.papier(c, "ZZ00KUPF0007", "Musteranleihe", pid=1, art="Anleihe")
    m.roh(alt, "kauf", "2026-03-02", stueck_e6=10_000 * 10**6, kurs=101.23, kurs_waehrung="EUR", einheit=einheit,
          brutto_ct=1012300, netto_ct=1012300)
    assert _rueckweg(alt, neu, format) == []
    wert = [reihen.kurs_eur(c)(1, "2026-03-02") * 10_000 for c in (alt, neu)]
    assert wert == [pytest.approx(10123), pytest.approx(10123)]
    b = neu.execute("SELECT kurs, einheit, netto_ct FROM buchung").fetchone()
    assert tuple(b) == (pytest.approx(101.23), "prozent", 1012300)


def test_fremder_wealthfolio_export_einer_bekannten_anleihe(tmp_path):
    c = m.leere_db(tmp_path / "neu.sqlite")
    m.papier(c, "ZZ00KUPF0007", "Musteranleihe", pid=1, art="Anleihe")
    nimm(c, "symbol,activityType,date,quantity,unitPrice,currency\nZZ00KUPF0007,BUY,2026-03-02,10000,1.0123,EUR\n")
    assert reihen.kurs_eur(c)(1, "2026-03-02") * 10_000 == pytest.approx(10123)


@pytest.mark.parametrize("format", ["pp", "wealthfolio", "lotwise"])
def test_steuererstattung_kommt_auf_dem_rueckweg_zurueck(tmp_path, format):
    alt, neu = m.leere_db(tmp_path / "alt.sqlite"), m.leere_db(tmp_path / "neu.sqlite")
    for c in (alt, neu):
        m.papier(c, "ZZ00NORD0002", "Muster AG", pid=1)
    for b in (dict(art="kauf", datum="2026-03-02", stueck=10, netto=100), dict(art="verkauf", datum="2026-03-20", stueck=4, brutto=80, steuern=-5, netto=85),
              dict(art="dividende", datum="2026-05-20", brutto=10, steuern=-2, netto=12)):
        buchen.anlegen(alt, {"isin": "ZZ00NORD0002", "quelle": "hand", **b})
    assert _rueckweg(alt, neu, format) == []
    sicht = "SELECT art, datum, stueck_e6, brutto_ct, steuern_ct, netto_ct FROM buchung ORDER BY datum"
    if format == "pp":                            # PP kennt kein Brutto bei Käufen
        sicht = sicht.replace("brutto_ct", "CASE WHEN art = 'kauf' THEN NULL ELSE brutto_ct END")
    if format == "wealthfolio":                   # Brutto des Kaufs aus Stück × Preis
        sicht = sicht.replace("brutto_ct", "coalesce(brutto_ct, netto_ct)")
    assert [tuple(r) for r in neu.execute(sicht)] == [tuple(r) for r in alt.execute(sicht)]


def test_negative_steuer_ohne_nachweis_bleibt_unlesbar():
    lotwise = "Datum;Art;ISIN;Stück;Brutto;Steuern;Betrag\n2026-03-20;verkauf;ZZ00NORD0002;4;{};-5;{}\n"
    assert datei(lotwise.format("", "85")).zeilen[0].spalte == datei(lotwise.format("80", "")).zeilen[0].spalte == "Steuern"
    fremd = "symbol,activityType,date,quantity,unitPrice,currency,tax\nZZ00NORD0002,SELL,2026-03-20,4,20,EUR,-5\n"
    assert datei(fremd).zeilen[0].spalte == "tax"


def test_falsches_vorzeichen_der_steuer_faellt_am_betrag_auf(con):
    v = vorschau(con, "Datum;Art;ISIN;Stück;Brutto;Steuern;Betrag\n2026-03-20;verkauf;ZZ00NORD0002;4;80;-5;75\n")
    assert ergebnisse(v) == ["nicht_lesbar"] and "passen nicht zusammen" in v["zeilen"][0]["grund"]

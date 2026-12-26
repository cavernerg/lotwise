"""Vorschläge für unbekannte Papiere: Art aus dem Banknamen, ETF nur mit passendem Namen, Währung aus den Belegen, Anrechte als
Kennung des Stammpapiers. Nach außen (Yahoo) geht nur ISIN oder WKN, nie ein Bankname. Nur erfundene Daten."""
import json

import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.einlesen import annahme, antworten, papiervorschlag
from lotwise.kurse import stammdaten
from tests import test_einlesen_muster as m
from tests.test_kurse_quellen import chart
from tests.test_kurse_stammdaten import Netz, suche_antwort
from tools import muster_server as ms

BASIS = "http://testserver"
LEER = suche_antwort()
OHNE = lambda s: None


@pytest.mark.parametrize("bankname, art", [
    ("MUSTER MSCI WORLD UCITS ETF REGISTERED SHS USD (ACC) O.N.", "ETF"),
    ("MUSTERETF-CORE BEISPIEL WORLD U.ETF REGISTERED SHS O.N.", "ETF"),
    ("MUSTERFONDS TOP DIVIDENDE INH.-ANT. LD", "Fonds"),
    ("BEISPIEL RENTENFONDS ANTEILE A", "Fonds"),
    ("BEISPIEL AG NAMENS-AKTIEN O.N.", "Aktie"),
    ("BEISPIEL CORP. REGISTERED SHARES DL -,01", "Aktie"),
    ("BEISPIEL WERKE AG STAMMAKT. EO 1", "Aktie"),
    ("BEISPIEL HOLDING", None),                         # im Zweifel leer
    ("BEISPIEL AG ANR.A.NAM.-AKT.", "recht"), ("BEISPIEL SE BEZR.A.", "recht"),
    ("TURBOC O.END ZZBANK", "Hebelprodukt"), ("4,5% BEISPIEL ANLEIHE 26/30", "Anleihe"),
])
def test_art_aus_bankname(bankname, art):
    assert stammdaten.art_aus_bankname(bankname) == art


def _yahoo(typ, name, symbol="MUS.DE", waehrung="EUR"):
    return Netz(suche_antwort((symbol, "GER", typ, name, None)), {symbol: chart(symbol, [("2026-12-14", 10.0)], waehrung=waehrung)})


def test_yahoo_etf_fuer_aktiven_fonds_wird_fonds_mit_begruendung():
    v = stammdaten.vorschlag("ZZ00FOND0004", _yahoo("ETF", "Musterfonds Top Dividende LD"),
                             bankname="MUSTERFONDS TOP DIVIDENDE INH.-ANT. LD", schlafen=OHNE)
    assert v["art"] == "Fonds" and v["hinweise"] and "ETF" in v["hinweise"][0]
    v = stammdaten.vorschlag("ZZ00FOND0004", _yahoo("ETF", "Musterfonds Top Dividende LD"), schlafen=OHNE)
    assert v["art"] is None and "bitte prüfen" in v["hinweise"][0]
    v = stammdaten.vorschlag("ZZ00ETF00007", _yahoo("ETF", "Muster MSCI World UCITS ETF"), schlafen=OHNE)
    assert (v["art"], v["hinweise"], v["land"]) == ("ETF", [], "Welt")


def test_ohne_yahoo_waehrung_aus_belegen_sonst_eur_als_annahme_land_darf_leer_bleiben():
    v = stammdaten.vorschlag("ZZ00FOND0004", Netz(LEER, {}), bankname="BEISPIEL RENTENFONDS ANTEILE A", beleg_waehrung="USD",
                             schlafen=OHNE)
    assert (v["art"], v["waehrung"], v["annahmen"], v["land"], v["anlageklasse"], v["kursquelle"]) == ("Fonds", "USD", [], None, None, "bank")
    v = stammdaten.vorschlag("ZZ00FOND0004", Netz(LEER, {}), bankname="BEISPIEL RENTENFONDS ANTEILE A", schlafen=OHNE)
    assert (v["waehrung"], v["annahmen"]) == ("EUR", ["waehrung"])


def test_recht_ohne_netz_und_ohne_eigenes_papier():
    netz = Netz(LEER, {})
    v = stammdaten.vorschlag("ZZ00NORDBR02", netz, bankname="MUSTER AG ANR.A.NAM.-AKT.", schlafen=OHNE)
    assert v["recht"] is True and v["art"] is None and netz.adressen == []


@pytest.fixture
def c(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.app.state.lesen = m.lesen
        c.con = db.oeffnen(ms.datenbank(env))
        yield c
        c.con.close()


def _hoch(c, *ex):
    return c.post("/api/dokumente", files=[("dateien", (f"{i}.pdf", m.datei(e), "application/pdf")) for i, e in enumerate(ex)]).json()


@pytest.mark.usefixtures("nur_fragen")
def test_route_holt_bankname_und_waehrung_selbst_und_schickt_nur_die_isin(c):
    _hoch(c, m.abrechnung(isin="ZZ00TURB0006", depot="00", beleg="1", name="BEISPIEL MINI LONG ZZBANK", kurs_waehrung="USD"))
    netz = Netz(LEER, {})
    c.app.state.netz = netz
    v = c.get("/api/papiere/ZZ00TURB0006").json()["vorschlag"]
    assert (v["art"], v["waehrung"], v["annahmen"]) == ("Hebelprodukt", "USD", [])
    assert all("MINI" not in a and "BEISPIEL" not in a for a in netz.adressen) and any("ZZ00TURB0006" in a for a in netz.adressen)


def test_route_recht_mit_vermutetem_stammpapier_und_pruefliste_papiere(c):
    r = c.post("/api/papiere", json={"papier": {"isin": "ZZ00MUST0007", "name": "Muster AG", "kursquelle": "bank", "waehrung": "EUR"}})
    assert r.status_code in (200, 201), r.text
    _hoch(c, m.abrechnung(isin="ZZ00MUSTBR07", depot="00", beleg="1", name="MUSTER AG ANR.A.NAM.-AKT."))
    netz = Netz(LEER, {})
    c.app.state.netz = netz
    v = c.get("/api/papiere/ZZ00MUSTBR07").json()["vorschlag"]
    assert v["recht"] is True and v["stammpapier"] == "ZZ00MUST0007" and netz.adressen == []
    p = c.get("/api/pruefliste/papiere").json()["papiere"][0]
    assert (p["recht"], p["stammpapier"]) == (True, "ZZ00MUST0007")
    # zweites passendes Papier: nicht eindeutig, nur gekennzeichnet
    c.post("/api/papiere", json={"papier": {"isin": "ZZ00MUST0015", "name": "MUSTER AG NAMENS-AKTIEN O.N.", "kursquelle": "bank", "waehrung": "EUR"}})
    assert c.get("/api/papiere/ZZ00MUSTBR07").json()["vorschlag"]["stammpapier"] is None
    assert c.con.execute("SELECT count(*) FROM papier_kennung WHERE typ = 'anrecht'").fetchone()[0] == 0   # nichts zugeordnet


@pytest.mark.usefixtures("nur_fragen")
def test_kennung_von_anrecht_bestand_als_recht_und_abrechnung_nie_als_stammstueck(tmp_path):
    """Wie es nach kennung_von typ anrecht weiterläuft: Bestandszeilen des Rechts zählen als Recht (nicht als Stück des
    Stammpapiers), ein Beleg über das Recht selbst wird nie als Kauf oder Verkauf des Stammpapiers gebucht, sondern gefragt."""
    con = m.leer(tmp_path / "a.sqlite")
    recht = "ZZ00NORDBR02"
    ein = lambda *ex: annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b",
                                         lesen=m.lesen)["dateien"]
    ein(m.abrechnung(stueck="40", beleg="1"))
    ein(m.bestandsbericht([m.position(m.ISIN["nord"], "40"), m.position(recht, "40")]))
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'unbekanntes_papier'").fetchone()[0]
    antworten.antworten(con, p, "kennung_von", {"isin": m.ISIN["nord"], "typ": "anrecht"})
    assert [tuple(r) for r in con.execute("SELECT bank_e6, app_e6, ursache FROM abgleich")] == [(40_000_000, 40_000_000, "recht")]
    r = ein(m.abrechnung(art="verkauf", isin=recht, stueck="40", beleg="9"))[0]
    assert r["ergebnis"] == "pruefliste"
    assert con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1").fetchone()[0] == 1
    q = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'anrecht'").fetchone()[0]
    antworten.antworten(con, q, "werte_buchen", {"buchung": {"art": "bezugsrecht", "isin": m.ISIN["nord"], "datum": "2026-03-13",
                                                          "netto": 12.5, "brutto": 12.5}})
    assert con.execute("SELECT art FROM buchung WHERE aktiv = 1 ORDER BY id DESC").fetchone()[0] == "bezugsrecht"
    assert papiervorschlag.recht(con, "MUSTER AG BEZR.A.")["recht"] is True


@pytest.mark.parametrize("recht, name, bankname, passt", [
    ("BEISPIEL BANK AG BZR.", "Beispiel Technik AG", None, False),             # nur das erste Wort ist gleich
    ("BEISPIEL BANK AG BZR.", "Beispiel Bank AG", None, True),
    ("BEISPIEL BANK AG BZR.", "Beispiel Bank", None, False),                   # unvollständig: der Nutzer entscheidet
    ("BEISPIEL BANK AG BZR.", "Beispiel", "BEISPIEL BANK AG NAMENS-AKTIEN O.N.", True),
    ("BEISPIEL BANK AG BZR.", "Beispiel Bank AG VZ", None, False),
    ("ÜBERSEE S.A. ANR.A.NAM.-AKT.", "Uebersee SA", None, True),
    ("ANR.A.BEISPIEL S.A.     5.04.19", "Beispiel S.A.", None, True),            # Kennzeichen vor dem Namen, Datum dahinter
    ("BEISPIEL HOLDING - SPITZE", "Beispiel Holding", None, True),
    ("BZR.", "Beispiel Holding", None, False),
])
def test_stammpapier_nur_mit_vollstaendigem_namen(tmp_path, recht, name, bankname, passt):
    con = m.leer(tmp_path / "s.sqlite", papiere=("nord",))
    con.execute("UPDATE papier SET name = ?, bankname = ? WHERE isin = ?", (name, bankname, m.ISIN["nord"]))
    con.commit()
    assert papiervorschlag.recht(con, recht) == {"recht": True, "stammpapier": m.ISIN["nord"] if passt else None}


def _mit_recht(tmp_path):
    con = m.leer(tmp_path / "r.sqlite")
    ein = lambda *ex: annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b",
                                         lesen=m.lesen)["dateien"]
    ein(m.abrechnung(stueck="40", beleg="1", datum="2026-03-02"))
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00NORDBR02', 'anrecht', ?)",
                (con.execute("SELECT id FROM papier WHERE isin = ?", (m.ISIN["nord"],)).fetchone()[0],))
    con.commit()
    return con, ein


def test_dividende_auf_ein_anrecht_ist_dividende_des_stammpapiers(tmp_path):
    con, ein = _mit_recht(tmp_path)
    r = ein(m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38"))[0]
    assert r["ergebnis"] == "neu_gebucht"
    assert con.execute("""SELECT p.isin FROM buchung b JOIN papier p ON p.id = b.papier_id
                          WHERE b.art = 'dividende' AND b.aktiv = 1""").fetchone()[0] == m.ISIN["nord"]


def test_dividende_auf_ein_anrecht_mit_anderer_stueckzahl_bleibt_frage(tmp_path):
    con, ein = _mit_recht(tmp_path)
    assert ein(m.ertrag(isin="ZZ00NORDBR02", stueck="55", brutto="38.50", steuern="10.15"))[0]["ergebnis"] == "pruefliste"
    assert con.execute("SELECT unterart FROM pruefpunkt WHERE status = 'offen'").fetchone()[0] == "anrecht_dividende"


def test_dividende_auf_ein_anrecht_bucht_sich_nach_dem_fehlenden_zugang(tmp_path):
    from lotwise.einlesen import offen
    con, ein = _mit_recht(tmp_path)                                            # Bestand 40
    ein(m.ertrag(isin="ZZ00NORDBR02", stueck="55", brutto="38.50", steuern="10.15"))
    assert offen.offene_vorgaenge(con) == []
    ein(m.abrechnung(stueck="15", beleg="2", datum="2026-04-02"))               # der fehlende Kauf: jetzt 55
    annahme.wartende(con, abschnitt="auto")
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0] == 0
    assert con.execute("""SELECT p.isin, b.stueck_e6 FROM buchung b JOIN papier p ON p.id = b.papier_id
                          WHERE b.art = 'dividende' AND b.aktiv = 1""").fetchone()[:] == (m.ISIN["nord"], 55_000_000)
    assert offen.offene_vorgaenge(con) == []


def test_kauf_eines_rechts_bleibt_frage_mit_vorschlag_bezugsrechte(tmp_path):
    con, ein = _mit_recht(tmp_path)
    assert ein(m.abrechnung(isin="ZZ00NORDBR02", stueck="40", beleg="7", datum="2026-03-05"))[0]["ergebnis"] == "pruefliste"
    d = json.loads(con.execute("SELECT daten FROM pruefpunkt WHERE status = 'offen' AND unterart = 'anrecht'").fetchone()[0])
    assert d["vorschlag"] == "bezugsrechte"


def test_offene_frage_zur_dividende_auf_ein_anrecht_loest_die_neupruefung(tmp_path, monkeypatch):
    """Bestand, in dem jede Dividende auf ein Anrecht eine Frage ist: die Neuprüfung nach dem Update bucht sie."""
    from lotwise.einlesen import buchen_aus_extrakt, nachpruefung
    con, ein = _mit_recht(tmp_path)
    with monkeypatch.context() as alt:
        alt.setattr(buchen_aus_extrakt, "DIVIDENDE_AUF_RECHT", ())          # die alte Regel
        assert ein(m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38"))[0]["ergebnis"] == "pruefliste"
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    con.commit()
    nachpruefung.lauf(con)
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen' AND unterart = 'anrecht'").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM buchung WHERE art = 'dividende' AND aktiv = 1").fetchone()[0] == 1

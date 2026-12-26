"""Unbekannte Papiere mit ISIN und Namen legt Lotwise beim Einlesen selbst an; im Zweifel fragt es. Dazu durchsehen, zusammenführen
und trennen. Nur erfundene Daten."""
import json

import pytest

from lotwise import db
from lotwise.ausgabe import depot_json, export_gesamt
from lotwise.einlesen import annahme, antworten, datei_gesamt
from lotwise.kern import buchen
from lotwise.kurse import quellen
from tests import test_einlesen_muster as m
from tests.test_kurse_quellen import chart
from tests.test_kurse_stammdaten import Netz, suche_antwort

NEU, ALT = "ZZ00NEUE0001", "ZZ00ALTE0009"
NAME = "BEISPIEL WERKE AG NAMENS-AKTIEN O.N."


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "t.db")
    yield c
    c.close()


def ein(con, tmp_path, *extrakte):
    return annahme.einreichen(con, [(f"{i}-{id(e)}.pdf", m.datei(e)) for i, e in enumerate(extrakte)], tmp_path / "belege", lesen=m.lesen)


def kauf(isin=NEU, name=NAME, wkn="ZZN001", beleg="2000001", **mehr):
    return m.abrechnung(isin=isin, beleg=beleg, name=name, wkn=wkn, **mehr)


def offen(con):
    return [r[0] for r in con.execute("SELECT art FROM pruefpunkt WHERE status = 'offen' ORDER BY id")]


def selbst():
    from lotwise.einlesen import papier_selbst
    return papier_selbst


def papier(con, isin):
    return con.execute("SELECT * FROM papier WHERE isin = ?", (isin,)).fetchone()


# --- Anlegen ---

def test_beleg_mit_isin_und_name_legt_das_papier_an_und_bucht(con, tmp_path):
    r = ein(con, tmp_path, kauf())
    assert r["dateien"][0]["ergebnis"] == "neu_gebucht" and offen(con) == []
    p = papier(con, NEU)
    assert (p["name"], p["bankname"], p["wkn"], p["art"], p["kursquelle"], p["symbol"]) == (NAME, NAME, "ZZN001", "Aktie", "bank", None)
    assert r["von_selbst"] == {"papier": 1} and selbst().ungeprueft(con) == {p["id"]}


def test_zweiter_beleg_desselben_papiers_legt_nichts_mehr_an(con, tmp_path):
    ein(con, tmp_path, kauf())
    r = ein(con, tmp_path, kauf(beleg="2000002", datum="2026-03-20"))
    assert r["von_selbst"] == {} and m.zahl(con, "SELECT count(*) FROM papier WHERE isin = ?", NEU) == 1
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 2


@pytest.mark.parametrize("name", [None, "", NEU, "BEISPIEL WERKE AG ANR.A.NAM.-AKT.", "BEISPIEL WERKE AG BEZR.A.", "BEISPIEL WERKE AG TEILRECHTE",
                                  "BEISPIEL WERKE AG Z.UMTAUSCH", "BEISPIEL WERKE WAHLDIVIDENDE", "BEISPIEL WERKE DIVIDENDENRECHTE"])
def test_ohne_namen_und_bei_rechten_bleibt_die_frage(con, tmp_path, name):
    r = ein(con, tmp_path, kauf(name=name))
    assert r["dateien"][0]["ergebnis"] == "pruefliste" and offen(con) == ["unbekanntes_papier"] and papier(con, NEU) is None


def test_nur_wkn_bleibt_frage(con, tmp_path):
    ein(con, tmp_path, m.bestandsbericht([{**m.position(None, "5"), "name": NAME, "wkn": "ZZN001"}]))
    assert offen(con) == ["unbekanntes_papier"]


@pytest.mark.parametrize("neu", [{"wkn": "ZZA001", "name": "GANZ ANDERER NAME AG"}, {"wkn": "ZZN001", "name": "MUSTERWERK SE O.N."}])
def test_gleiche_wkn_oder_gleicher_name_bei_anderer_isin_bleibt_frage(con, tmp_path, neu):
    with con:
        con.execute("INSERT INTO papier(isin, wkn, name, bankname, kursquelle) VALUES (?, 'ZZA001', 'Musterwerk', 'MUSTERWERK AG NAMENS-AKTIEN O.N.', 'bank')", (ALT,))
    ein(con, tmp_path, kauf(**neu))
    assert offen(con) == ["unbekanntes_papier"] and papier(con, NEU) is None


def test_schreiben_ueber_eine_umstellung_auf_diese_isin_bleibt_frage(con, tmp_path):
    from tests.test_einlesen_schreiben import _schreiben
    ein(con, tmp_path, _schreiben(massnahme=True, isin=[ALT, NEU]))
    ein(con, tmp_path, kauf())
    assert "unbekanntes_papier" in offen(con) and papier(con, NEU) is None


def test_depotauszug_legt_an_und_fragt_nicht(con, tmp_path):
    ein(con, tmp_path, m.bestandsbericht([{**m.position(NEU, "5"), "name": NAME, "wkn": "ZZN001"}]))
    assert "unbekanntes_papier" not in offen(con)
    assert m.zahl(con, "SELECT count(*) FROM bestand_bank WHERE papier_id = ?", papier(con, NEU)["id"]) == 1


def test_depotauszug_in_dem_ein_papier_gleicher_stueckzahl_fehlt_bleibt_frage(con, tmp_path):
    ein(con, tmp_path, m.abrechnung(stueck="40"))
    ein(con, tmp_path, m.bestandsbericht([{**m.position(NEU, "40"), "name": NAME, "wkn": "ZZN001"}]))
    assert "unbekanntes_papier" in offen(con) and papier(con, NEU) is None


# --- Schon offene Fragen ---

def _alte_frage(con, tmp_path, monkeypatch, **mehr):
    """Eine offene Frage, wie sie ohne das Anlegen entstanden ist."""
    with monkeypatch.context() as mp:
        mp.setattr(selbst(), "verdacht", lambda *a, **k: "aus")
        ein(con, tmp_path, kauf(**mehr))
    selbst()._GEPRUEFT.clear()                             # wie nach einem Neustart
    assert offen(con) == ["unbekanntes_papier"]


def test_offene_frage_loest_der_naechste_nachlauf(con, tmp_path, monkeypatch):
    _alte_frage(con, tmp_path, monkeypatch)
    annahme.wartende_bis(con)
    assert offen(con) == [] and m.zahl(con, "SELECT count(*) FROM buchung") == 1
    assert m.zahl(con, "SELECT loesung FROM pruefpunkt WHERE art = 'unbekanntes_papier'") == "von selbst"


def test_offene_frage_mit_verdacht_bleibt_beim_nachlauf(con, tmp_path, monkeypatch):
    _alte_frage(con, tmp_path, monkeypatch, name="BEISPIEL WERKE AG BEZR.A.")
    annahme.wartende_bis(con)
    assert offen(con) == ["unbekanntes_papier"]


def test_beantwortete_frage_bleibt_wie_sie_ist(con, tmp_path, monkeypatch):
    _alte_frage(con, tmp_path, monkeypatch)
    antworten.antworten(con, m.zahl(con, "SELECT id FROM pruefpunkt"), "ignorieren", {}, None)
    vorher = [tuple(r) for r in con.execute("SELECT id, status, loesung FROM pruefpunkt")]
    annahme.wartende_bis(con)
    ein(con, tmp_path, kauf(beleg="2000002", datum="2026-03-20"))
    assert papier(con, NEU) is None and [tuple(r) for r in con.execute("SELECT id, status, loesung FROM pruefpunkt")][:1] == vorher


# --- Durchsehen ---

def test_bestaetigen_und_zuruecknehmen(con, tmp_path):
    ein(con, tmp_path, kauf())
    pid = papier(con, NEU)["id"]
    assert selbst().bestaetigen(con, [NEU]) == 1 and selbst().ungeprueft(con) == set()
    assert selbst().bestaetigen(con, [NEU]) == 0
    assert selbst().bestaetigen(con, [NEU], False) == 1 and selbst().ungeprueft(con) == {pid}


def test_depot_nennt_ungepruefte_papiere(con, tmp_path):
    ein(con, tmp_path, kauf())
    d = depot_json.daten(con, "test", "2026-12-14")
    assert d["papiere"][NEU]["ungeprueft"] is True and "ungeprueft" not in d["papiere"][m.ISIN["nord"]]


# --- Zusammenführen und trennen ---

def bild(con):
    return ([tuple(r) for r in con.execute("SELECT id, papier_id, gegen_papier_id, storno_von, stueck_e6, aktiv FROM buchung ORDER BY id")],
            [tuple(r) for r in con.execute("SELECT id, papier_id FROM bestand_bank ORDER BY id")],
            sorted(tuple(r) for r in con.execute("SELECT kennung, typ, papier_id FROM papier_kennung")))


def _zwei(con, tmp_path):
    ein(con, tmp_path, m.abrechnung(), kauf(), m.bestandsbericht([{**m.position(NEU, "40"), "name": NAME, "wkn": "ZZN001"}, m.position(m.ISIN["nord"], "40")]))


def test_zusammenfuehren_haengt_alles_um_und_trennen_stellt_es_wieder_her(con, tmp_path):
    _zwei(con, tmp_path)
    vorher, nord = bild(con), papier(con, m.ISIN["nord"])["id"]
    assert selbst().zusammenfuehren(con, NEU, m.ISIN["nord"]) == {"isin": m.ISIN["nord"], "buchungen": 1}
    assert buchen.papier_id(con, NEU) == nord == buchen.papier_id(con, "ZZN001")
    assert {r[1] for r in bild(con)[0]} == {nord} and len(bild(con)[0]) == len(vorher[0])
    assert selbst().aufgegangen_in(con, nord) == [{"isin": NEU, "name": NAME}]
    assert selbst().trennen(con, NEU)["buchungen"] == 1
    assert bild(con) == vorher and selbst().aufgegangen_in(con, nord) == []


def test_zusammenfuehren_nimmt_storno_und_original_mit(con, tmp_path):
    ein(con, tmp_path, kauf())
    bid = m.zahl(con, "SELECT id FROM buchung")
    pid = papier(con, NEU)["id"]
    r = dict(con.execute("SELECT * FROM buchung WHERE id = ?", (bid,)).fetchone())
    r.update(id=None, storno_von=bid)
    with con:
        con.execute(f"INSERT INTO buchung({','.join(r)}) VALUES ({','.join('?' * len(r))})", list(r.values()))
    assert m.zahl(con, "SELECT count(*) FROM buchung WHERE papier_id = ?", pid) == 2
    vorher = bild(con)
    selbst().zusammenfuehren(con, NEU, m.ISIN["nord"])
    assert [r[3] for r in bild(con)[0]] == [r[3] for r in vorher[0]] and len({r[1] for r in bild(con)[0]}) == 1
    selbst().trennen(con, NEU)
    assert bild(con) == vorher


def test_beleg_nach_dem_zusammenfuehren_geht_zum_bleibenden_und_beim_trennen_zurueck(con, tmp_path):
    _zwei(con, tmp_path)
    selbst().zusammenfuehren(con, NEU, m.ISIN["nord"])
    ein(con, tmp_path, kauf(beleg="2000002", datum="2026-03-20", stueck="7"))
    nord, neu = papier(con, m.ISIN["nord"])["id"], papier(con, NEU)["id"]
    assert m.zahl(con, "SELECT papier_id FROM buchung WHERE stueck_e6 = 7000000") == nord
    selbst().trennen(con, NEU)
    assert m.zahl(con, "SELECT papier_id FROM buchung WHERE stueck_e6 = 7000000") == neu


def test_kette_trennt_nur_von_aussen(con, tmp_path):
    _zwei(con, tmp_path)
    selbst().zusammenfuehren(con, NEU, m.ISIN["nord"])
    selbst().zusammenfuehren(con, m.ISIN["nord"], m.ISIN["welt"])
    assert buchen.papier_id(con, NEU) == papier(con, m.ISIN["welt"])["id"]
    with pytest.raises(buchen.Konflikt):
        selbst().trennen(con, NEU)
    selbst().trennen(con, m.ISIN["nord"])
    selbst().trennen(con, NEU)
    assert m.zahl(con, "SELECT count(DISTINCT papier_id) FROM buchung") == 2


def test_zusammenfuehren_mit_sich_selbst_oder_unbekanntem_geht_nicht(con, tmp_path):
    _zwei(con, tmp_path)
    for mit in (NEU, "ZZ00NIXX0003"):
        with pytest.raises(buchen.Regelverstoss):
            selbst().zusammenfuehren(con, NEU, mit)


def test_zusammengefuehrtes_papier_steht_in_keiner_liste(con, tmp_path):
    _zwei(con, tmp_path)
    selbst().zusammenfuehren(con, NEU, m.ISIN["nord"])
    d = depot_json.daten(con, "test", "2026-12-14")
    assert NEU not in d["papiere"] and selbst().ungeprueft(con) == set()


# --- Gesamtexport ---

@pytest.mark.parametrize("zusammen", [False, True])
def test_gesamtexport_traegt_kennzeichen_und_rueckweg(con, tmp_path, zusammen):
    _zwei(con, tmp_path)
    if zusammen:
        selbst().zusammenfuehren(con, NEU, m.ISIN["nord"])
    ziel = db.oeffnen(tmp_path / "ziel.db")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    assert bild(ziel) == bild(con) and selbst().ungeprueft(ziel) == selbst().ungeprueft(con)
    fragen = offen(ziel)
    annahme.wartende_bis(ziel)
    assert offen(ziel) == fragen and m.zahl(ziel, "SELECT count(*) FROM papier WHERE ist_index = 0") == 4
    if zusammen:
        selbst().trennen(ziel, NEU)
        assert m.zahl(ziel, "SELECT count(DISTINCT papier_id) FROM buchung") == 2
    ziel.close()


# --- Kurslauf ---

def _lauf(con, netz):
    import datetime as dt
    return quellen.lauf(con, netz, schlafen=lambda x: None, heute=dt.date(2026, 12, 14))


def _yahoo(name="Beispiel Werke AG", waehrung="EUR", typ="EQUITY"):
    return Netz(suche_antwort(("BSP.DE", "GER", typ, name, "Industrials")), {"BSP.DE": chart("BSP.DE", [("2026-12-11", 10.0), ("2026-12-14", 11.0)], waehrung=waehrung)})


def test_kurslauf_zieht_symbol_und_branche_nach(con, tmp_path):
    ein(con, tmp_path, kauf())
    _lauf(con, _yahoo())
    p = papier(con, NEU)
    assert (p["symbol"], p["kursquelle"], p["branche"], p["name"]) == ("BSP.DE", "yahoo", "Industrie", NAME)
    assert m.zahl(con, "SELECT count(*) FROM kurs WHERE papier_id = ? AND quelle = 'yahoo'", p["id"]) > 0
    assert selbst().ungeprueft(con) == {p["id"]}                                                                  # geprüft hat es niemand


def test_kurslauf_laesst_eigene_angaben_und_andere_papiere_in_ruhe(con, tmp_path):
    ein(con, tmp_path, kauf())
    buchen.papier_aendern(con, papier(con, NEU)["id"], {"branche": "Finanzen", "kursquelle": "hand"})
    netz = _yahoo()
    _lauf(con, netz)
    p = papier(con, NEU)
    assert (p["branche"], p["kursquelle"], p["symbol"]) == ("Finanzen", "hand", None)
    assert not any("search" in a for a in netz.adressen)


def test_kurslauf_uebernimmt_bei_widerspruch_oder_anderer_waehrung_nichts(con, tmp_path):
    ein(con, tmp_path, kauf())
    _lauf(con, _yahoo(waehrung="USD"))
    assert (papier(con, NEU)["symbol"], papier(con, NEU)["waehrung"]) == (None, "EUR")


def test_kurslauf_fragt_hoechstens_dreimal_und_ohne_netz_beliebig_oft(con, tmp_path):
    ein(con, tmp_path, kauf())

    class Aus(Netz):
        def __call__(self, url):
            self.adressen.append(url)
            raise quellen.Abruffehler(None)
    for _ in range(4):
        aus = Aus(None, {})
        _lauf(con, aus)
        assert any("search" in a for a in aus.adressen)
    gesucht = []
    for _ in range(5):
        leer = Netz(suche_antwort(), {})
        _lauf(con, leer)
        gesucht.append(any("search" in a for a in leer.adressen))
    assert gesucht == [True, True, True, False, False]


# --- Web und KI-Zugang ---

@pytest.fixture
def web(tmp_path):
    from fastapi.testclient import TestClient
    from tools import muster_server as ms
    umgebung = ms.umgebung(tmp_path, basis_url="http://testserver", muster=False)
    with TestClient(ms.app(umgebung), headers=ms.kopfzeilen(umgebung)) as c:
        c.app.state.lesen = m.lesen
        yield c


def _hoch(c, *extrakte):
    return c.post("/api/dokumente", files=[("dateien", (f"{i}.pdf", m.datei(e), "application/pdf")) for i, e in enumerate(extrakte)]).json()


def test_web_durchsehen_zusammenfuehren_trennen(web):
    f = _hoch(web, m.abrechnung(depot="01"))
    r = web.get("/api/pruefliste").json()["pruefpunkte"]
    for p in r:                                            # die neue Depotnummer beantwortet der Mensch
        if p["art"] == "unbekanntes_layout":
            assert web.post(f"/api/pruefliste/{p['id']}", json={"antwort": "depot_neu", "werte": {"name": "Eigenes"}}).status_code == 200, p
    r = _hoch(web, kauf())
    assert r["von_selbst"]["papier"] >= 1, (f, r)
    l = {p["isin"]: p for p in web.get("/api/papiere").json()["papiere"]}
    assert l[NEU]["ungeprueft"] is True and web.get(f"/api/papiere/{NEU}").json()["ungeprueft"] is True
    assert web.post("/api/papiere/bestaetigen", json={"isins": [NEU]}).json()["geaendert"] == 1
    assert web.get(f"/api/papiere/{NEU}").json()["ungeprueft"] is False
    nord = m.ISIN["nord"]
    assert web.post(f"/api/papiere/{NEU}/zusammenfuehren", json={"mit": nord}).json()["isin"] == nord
    p = web.get(f"/api/papiere/{NEU}").json()
    assert p["papier"]["isin"] == nord and p["zusammengefuehrt"] == [{"isin": NEU, "name": NAME}]
    assert NEU not in {x["isin"] for x in web.get("/api/papiere").json()["papiere"]}
    assert web.post(f"/api/papiere/{NEU}/trennen").status_code == 200
    assert web.get(f"/api/papiere/{NEU}").json()["papier"]["isin"] == NEU
    assert web.post("/api/papiere/bestaetigen", json={"isins": []}).status_code == 400
    assert web.post(f"/api/papiere/{NEU}/trennen").status_code == 404


# --- Kurse zuerst, dann die Stammdaten ---

class Gestoert(Netz):
    """Die Suche der Kursquelle antwortet nicht, ihre Kurse schon."""

    def __call__(self, url):
        if "/v1/finance/search" in url:
            self.adressen.append(url)
            raise quellen.Abruffehler(None)
        return super().__call__(url)


def _konten(tmp_path, n, je):
    """n Konten mit je einem laufenden Papier und `je` von selbst angelegten ohne Kurssymbol."""
    cons = [m.leer(tmp_path / f"k{i}.db") for i in range(n)]
    for i, c in enumerate(cons):
        with c:
            c.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = ? WHERE isin = ?", (f"K{i}.DE", m.ISIN["nord"]))
        ein(c, tmp_path, m.abrechnung(beleg=str(7_000_000 + i)))
        for j in range(je):
            assert db.schreibe(c, lambda c, i=i, j=j: selbst().anlegen(c, {"isin": f"ZZ{i:02}PAP{j:04}1", "wkn": None, "bankname": f"PAPIER {chr(65 + i) * 3}{chr(65 + j) * 3} AG"}))
    return cons


def _alle(cons, netz, schlaf=None):
    import datetime as dt
    return quellen.lauf_alle(cons, netz, schlafen=([] if schlaf is None else schlaf).append, heute=dt.date(2026, 12, 14))


def test_gestoerte_suche_haelt_die_kurse_keines_kontos_auf(tmp_path):
    cons, schlaf = _konten(tmp_path, 2, 3), []
    netz = Gestoert(None, {f"K{i}.DE": chart(f"K{i}.DE", [("2026-12-11", 10.0), ("2026-12-14", 11.0)]) for i in range(2)})
    _alle(cons, netz, schlaf)
    suchen = [i for i, a in enumerate(netz.adressen) if "search" in a]
    kurse = [i for i, a in enumerate(netz.adressen) if "/chart/K" in a]
    assert len(kurse) == 2 and len(suchen) == 1 and max(kurse) < suchen[0]           # erst die Kurse aller Konten; ein Fehler, dann ist Schluss
    assert sum(schlaf) < 5
    for c in cons:
        assert m.zahl(c, "SELECT count(*) FROM kurs WHERE quelle = 'yahoo'") == 2
        c.close()


def test_stammdaten_kommen_reihum_dran(tmp_path, monkeypatch):
    from lotwise.kurse import nachziehen
    monkeypatch.setattr(nachziehen, "ABRUFE", 4)
    cons = _konten(tmp_path, 2, 6)
    netz = Netz(suche_antwort(), {f"K{i}.DE": chart(f"K{i}.DE", [("2026-12-14", 11.0)]) for i in range(2)})
    _alle(cons, netz)
    gesucht = [a for a in netz.adressen if "search" in a]
    assert [sum(f"ZZ0{i}PAP" in a for a in gesucht) for i in range(2)] == [2, 2]
    for c in cons:
        c.close()


def test_ein_papier_ohne_antwort_haelt_die_uebrigen_nur_einen_lauf_auf(tmp_path):
    [con] = _konten(tmp_path, 1, 3)

    class Eines(Netz):
        def __call__(self, url):
            if "PAP00001" in url:
                self.adressen.append(url)
                raise quellen.Abruffehler(503)
            return super().__call__(url)
    gesucht = set()
    for _ in range(3):
        netz = Eines(suche_antwort(), {"K0.DE": chart("K0.DE", [("2026-12-14", 11.0)])})
        _alle([con], netz)
        gesucht |= {j for j in range(3) if any(f"PAP{j:04}1" in a for a in netz.adressen)}
    assert gesucht == {0, 1, 2}
    con.close()


def test_stammdaten_haben_eine_zeitgrenze(tmp_path, monkeypatch):
    from lotwise.kurse import nachziehen
    [con] = _konten(tmp_path, 1, 6)
    uhr = [0.0]
    monkeypatch.setattr(nachziehen.time, "monotonic", lambda: uhr[0])

    class Langsam(Netz):
        def __call__(self, url):
            uhr[0] += 25
            return super().__call__(url)
    netz = Langsam(suche_antwort(), {"K0.DE": chart("K0.DE", [("2026-12-14", 11.0)])})
    _alle([con], netz)
    assert 1 <= sum("search" in a for a in netz.adressen) <= 3
    con.close()


def test_zeitgrenze_gilt_vor_jedem_abruf(tmp_path, monkeypatch):
    from lotwise.kurse import nachziehen
    [con] = _konten(tmp_path, 1, 2)
    uhr = [0.0]
    monkeypatch.setattr(nachziehen.time, "monotonic", lambda: uhr[0])
    symbole = [f"M{i}.DE" for i in range(4)]
    antworten = Netz(suche_antwort(*[(s, "GER", "EQUITY", "Muster AG", None) for s in symbole]),
                     {s: chart(s, [("2026-12-14", 11.0)]) for s in ("K0.DE", *symbole)})
    danach = []

    def langsam(url):
        if "K0.DE" not in url:                             # die Kurse des Laufs sind schon da
            danach.append(url)
            uhr[0] += 25
        return antworten(url)
    _alle([con], langsam)
    assert len(danach) == 3 and "search" in danach[0]      # bei 0, 25 und 50 s; danach ist die Minute um
    con.close()


# --- Kurse zu eben gefundenen Symbolen, noch im selben Lauf ---

class Boerse:
    """Eine Kursquelle, die jede ISIN der Reihe `ZZ0<Konto>NEU…` unter dem Symbol N<Konto><Nummer>.DE kennt. stoerung(url): Abruffehler statt Antwort."""

    def __init__(self, stoerung=lambda url: False, je_abruf=lambda: None):
        self.adressen, self.stoerung, self.je_abruf = [], stoerung, je_abruf

    def __call__(self, url):
        self.adressen.append(url)
        self.je_abruf()
        if self.stoerung(url):
            raise quellen.Abruffehler(None)
        if "/v1/finance/search" in url:
            isin = url.split("q=")[1].split("&")[0]
            return suche_antwort((f"N{isin[3]}{isin[7:11]}.DE", "GER", "EQUITY", f"Neu {_wort(int(isin[7:11]))} AG", "Industrials")) if "NEU" in isin else suche_antwort()
        symbol = url.split("/chart/")[1].split("?")[0]
        return chart(symbol, [("2026-12-11", 10.0), ("2026-12-14", 11.0)])

    def historien(self):
        return [a.split("/chart/")[1].split("?")[0] for a in self.adressen if "/chart/N" in a and "period1" in a]


def _neue_konten(tmp_path, n, je):
    """n Konten, denen der erste Upload je `je` unbekannte Papiere brachte."""
    cons = [m.leer(tmp_path / f"n{i}.db") for i in range(n)]
    for i, c in enumerate(cons):
        ein(c, tmp_path, *[kauf(isin=f"ZZ0{i}NEU{j:04}1", name=f"NEU {_wort(j)} AG", wkn=None, beleg=str(8_000_000 + 100 * i + j)) for j in range(je)])
    return cons


def _mit_kurs(con):
    return {isin for (isin,) in con.execute("SELECT DISTINCT p.isin FROM kurs k JOIN papier p ON p.id = k.papier_id WHERE k.quelle = 'yahoo'")}


def test_kurse_zum_gefundenen_symbol_kommen_im_selben_lauf(tmp_path):
    cons, netz = _neue_konten(tmp_path, 2, 3), Boerse()
    erg = _alle(cons, netz)
    for i, c in enumerate(cons):
        assert _mit_kurs(c) == {f"ZZ0{i}NEU{j:04}1" for j in range(3)} and erg[i]["papiere"] == 3
        assert c.execute("SELECT count(*) FROM lauf WHERE aufgabe = 'kurse_tag'").fetchone()[0] == 1
        c.close()
    assert "".join(s[1] for s in netz.historien()) in ("010101", "101010")          # die Konten reihum, der Anfang wechselt von Lauf zu Lauf


def test_netzfehler_beendet_auch_das_holen_der_neuen_kurse(tmp_path):
    cons = _neue_konten(tmp_path, 2, 3)
    netz = Boerse(lambda url: "period1" in url and len(netz.historien()) == 2)
    _alle(cons, netz)
    erstes, zweites = netz.historien()                              # kein zweiter Versuch
    assert zweites in netz.adressen[-1] and erstes[1] != zweites[1]          # und nichts danach
    assert [len(_mit_kurs(cons[int(s[1])])) for s in (erstes, zweites)] == [1, 0]
    assert {s for c in cons for (s,) in c.execute("SELECT symbol FROM papier WHERE symbol LIKE 'N%'")} == {erstes, zweites}          # gefunden bleibt gefunden
    netz = Boerse()
    _alle(cons, netz)
    for i, c in enumerate(cons):
        assert len(_mit_kurs(c)) == 3
        c.close()


def test_neue_kurse_halten_die_zeitgrenze_ein(tmp_path, monkeypatch):
    from lotwise.kurse import nachziehen
    cons, uhr = _neue_konten(tmp_path, 2, 4), [0.0]
    monkeypatch.setattr(nachziehen.time, "monotonic", lambda: uhr[0])

    def weiter():
        uhr[0] += 8
    netz = Boerse(je_abruf=weiter)
    _alle(cons, netz)
    assert uhr[0] <= nachziehen.ZEIT_S + 8 * 4                    # was begonnen ist, geht noch zu Ende
    je = [len(_mit_kurs(c)) for c in cons]
    assert min(je) >= 1 and max(je) - min(je) <= 1                 # auch wenn die Zeit nicht für alle reicht, hat jedes Konto schon Kurse
    for c in cons:
        c.close()


def test_ohne_buchung_kein_abruf_der_kurse(tmp_path):
    [con] = _konten(tmp_path, 1, 0)
    assert db.schreibe(con, lambda c: selbst().anlegen(c, {"isin": "ZZ00NEU00071", "wkn": None, "bankname": f"NEU {_wort(7)} AG"}))
    netz = Boerse()
    _alle([con], netz)
    assert papier(con, "ZZ00NEU00071")["symbol"] == "N00007.DE" and netz.historien() == []
    con.close()


# --- Viele offene Fragen ---

def _viele_fragen(con, n, name="PAPIER {} AG"):
    db.schreibe(con, lambda c: c.executemany("INSERT INTO pruefpunkt(art, schluessel, text, daten) VALUES ('unbekanntes_papier', ?, 'Unbekannt', ?)",
        [(f"unbekanntes_papier:ZZ00FRAG{i:04}", json.dumps({"isin": f"ZZ00FRAG{i:04}", "wkn": None, "bankname": name.format(_wort(i))})) for i in range(n)]))


def _wort(i):
    return "".join(chr(65 + int(z)) for z in f"{i:05}")


def _abfragen(con, tun):
    zeilen = []
    con.set_trace_callback(zeilen.append)
    try:
        tun()
    finally:
        con.set_trace_callback(None)
    return len(zeilen)


def test_offene_papierfragen_rechnen_einmal_vor_und_ohne_aenderung_gar_nicht(con, tmp_path):
    from contextlib import nullcontext

    from tests.test_einlesen_schreiben import _schreiben
    ein(con, tmp_path, *[_schreiben(massnahme=True, isin=[f"ZZ00SCHR{i:04}", ALT]) for i in range(20)])
    db.schreibe(con, lambda c: c.executemany("INSERT INTO papier(isin, name, kursquelle) VALUES (?, ?, 'bank')", [(f"ZZ00VORH{i:04}", f"Papier {_wort(i)}") for i in range(80)]))
    _viele_fragen(con, 80)                                 # jeder Name ist schon vergeben: Alle bleiben Fragen
    assert _abfragen(con, lambda: selbst().offene_loesen(con, nullcontext)) <= 12
    assert _abfragen(con, lambda: selbst().offene_loesen(con, nullcontext)) <= 3
    assert offen(con).count("unbekanntes_papier") == 80
    buchen.papier_aendern(con, papier(con, "ZZ00VORH0000")["id"], {"name": "Ganz anders"})
    assert _abfragen(con, lambda: selbst().offene_loesen(con, nullcontext)) > 3          # geändert: wieder geprüft


def test_verworfener_vorgang_gilt_nicht_als_geprueft(con, tmp_path, monkeypatch):
    from contextlib import nullcontext
    with monkeypatch.context() as mp:
        mp.setattr(selbst(), "verdacht", lambda *a, **k: "aus")
        ein(con, tmp_path, kauf())
    selbst()._GEPRUEFT.clear()
    monkeypatch.setattr(db, "datenstand", lambda con: 7)          # nach dem Verwerfen trägt ein anderer Stand dieselbe Nummer

    def verworfen(c):
        c.execute("UPDATE pruefpunkt SET status = 'erledigt'")
        selbst().offene_loesen(c, nullcontext)
        raise RuntimeError
    with pytest.raises(RuntimeError):
        db.schreibe(con, verworfen)
    assert offen(con) == ["unbekanntes_papier"]
    selbst().offene_loesen(con, nullcontext)
    assert "unbekanntes_papier" not in offen(con) and papier(con, NEU) is not None


def test_offene_papierfragen_loesen_sich_in_abschnitten(con, tmp_path, monkeypatch):
    from contextlib import contextmanager
    with monkeypatch.context() as mp:
        mp.setattr(selbst(), "verdacht", lambda *a, **k: "aus")
        ein(con, tmp_path, *[kauf(f"ZZ00FRAG{i:04}", f"PAPIER {_wort(i // 2)} AG", None, str(2_100_000 + i)) for i in range(60)])        # je zwei mit demselben Namen
    selbst()._GEPRUEFT.clear()                             # wie nach einem Neustart
    assert len(offen(con)) == 60
    je = []

    @contextmanager
    def sperre():
        davor = len(selbst().ungeprueft(con))
        yield
        je.append(len(selbst().ungeprueft(con)) - davor)
    selbst().offene_loesen(con, sperre)
    assert sum(je) == 30 and max(je) <= selbst().ABSCHNITT and sum(n > 0 for n in je) >= 2
    assert offen(con).count("unbekanntes_papier") == 30                                      # gleicher Name: das zweite bleibt eine Frage


# --- Namen und Handkurse ---

def test_ueberlanger_name_wird_gekuerzt_wie_von_hand_erlaubt(con, tmp_path):
    from lotwise.kern.regeln import TEXT_LAENGE
    ein(con, tmp_path, kauf(name="BEISPIEL WERKE AG " + "LANG " * 1200))
    p = papier(con, NEU)
    assert p["name"] == p["bankname"] and 150 < len(p["name"]) <= TEXT_LAENGE["name"] and p["name"] == p["name"].strip()


def test_web_nennt_kurse_von_hand(web):
    r = web.post("/api/papiere", json={"papier": {"isin": NEU, "name": "Beispiel Werke"}})
    assert r.status_code == 201 and web.get(f"/api/papiere/{NEU}").json()["handkurse"] == 0
    assert web.post("/api/kurse", json={"kurs": {"isin": NEU, "datum": "2026-06-09", "kurs": 12.5}, "grund": "Muster"}).status_code in (200, 201)
    assert web.get(f"/api/papiere/{NEU}").json()["handkurse"] == 1

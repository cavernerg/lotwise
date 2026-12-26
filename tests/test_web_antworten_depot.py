"""Antworten mit Buchung über die echte Schnittstelle bei ZWEI Depots: ohne mitgeschicktes Depot gilt das Depot der Frage;
ist keins eindeutig, sagt die Frage es (depot null, depots, depot_hinweis) und die Antwort ohne Depot ergibt 422 mit den
möglichen Depots. Nur erfundene Daten."""
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.einlesen import depots
from tests import test_einlesen_muster as m


@pytest.fixture
def c(tmp_path):
    env = ms.umgebung(tmp_path, basis_url="http://testserver", muster=False)
    with TestClient(ms.app(env), base_url="http://testserver", headers=ms.kopfzeilen(env)) as c:
        c.app.state.lesen = m.lesen
        c.con = db.oeffnen(ms.datenbank(env))
        yield c
        c.con.close()


def _zwei_depots(c):
    """Hauptdepot (Nummer …01) und Zweitdepot (…02), Konto …03 gehört zum Zweitdepot."""
    con = c.con
    con.execute("DELETE FROM depot WHERE id NOT IN (SELECT depot_id FROM buchung)")       # leeres Konto: nur diese zwei
    for i, n, nr in (("haupt", "Hauptdepot", "999999999901"), ("zweit", "Zweitdepot", "999999999902")):
        con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES (?, ?, ?)", (i, n, f'["{nr}"]'))
    con.commit()
    db.schreibe(con, lambda x: depots.konto_zuordnen(x, "9999999 03", "zweit"))
    for isin, name in ((m.ISIN["nord"], "Nord AG"), (m.ISIN["welt"], "Welt AG")):
        c.post("/api/papiere", json={"papier": {"isin": isin, "name": name, "kursquelle": "bank", "waehrung": "EUR"}})


def _hoch(c, *ex):
    dateien = [("dateien", (f"{i}.pdf", m.datei(e), "application/pdf")) for i, e in enumerate(ex)]
    return c.post("/api/dokumente", files=dateien).json()


def _offen(c, **w):
    r = c.get("/api/pruefliste")
    assert r.status_code == 200 and "pruefpunkte" in r.json(), (r.status_code, r.text[:500])   # sonst nur ein KeyError ohne Antwort
    return [p for p in r.json()["pruefpunkte"] if all(p.get(k) == v for k, v in w.items())]


def _depot_von(c, bid):
    return c.con.execute("SELECT depot_id FROM buchung WHERE id = ?", (bid,)).fetchone()[0]


def test_werte_selbst_eintragen_nimmt_das_depot_des_belegs(c):
    _zwei_depots(c)
    _hoch(c, m.abrechnung(depot="02", urteil="pruefen", gruende=["Layout unsicher"]))
    (p,) = _offen(c, art="unbekanntes_layout")
    assert p["depot"] == "zweit" and [d["id"] for d in p["depots"]] == ["zweit"] and p["depot_hinweis"] == "Vorgeschlagen, weil der Beleg die Nummer dieses Depots nennt."
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "werte_buchen", "werte": {"buchung": {
        "art": "kauf", "isin": m.ISIN["nord"], "datum": "2026-03-13", "stueck": "40", "netto": "1029.90"}}})
    assert r.status_code == 200, r.text
    assert _depot_von(c, r.json()["buchungen"][0]) == "zweit"


def test_andere_buchung_nimmt_das_depot_des_kontos(c):
    _zwei_depots(c)
    u = m.umsatz("2026-03-10", "-12.00", "kapitaltransaktion", isin=m.ISIN["nord"], stueck="40")
    _hoch(c, m.kontoauszug([u]))
    (p,) = _offen(c, art="kapitalmassnahme")
    assert p["depot"] == "zweit"
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "andere_art", "werte": {"buchung": {
        "art": "gebuehr", "isin": m.ISIN["nord"], "datum": "2026-03-10", "netto": "-12.00"}}})
    assert r.status_code == 200, r.text
    assert _depot_von(c, r.json()["buchungen"][0]) == "zweit"


def test_eintrag_anlegen_beim_bestandsabgleich_nimmt_das_depot_des_berichts(c):
    _zwei_depots(c)
    _hoch(c, m.bestandsbericht([m.position(m.ISIN["welt"], "15", depot="02")]))
    (p,) = [x for x in _offen(c) if x["art"] in ("eingang_ohne_beleg", "bestand_abweichung")]
    assert p["depot"] == "zweit"
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "von_hand", "werte": {"buchung": {
        "art": "einlieferung", "isin": m.ISIN["welt"], "datum": "2026-01-02", "stueck": "15", "netto": "150"}}})
    assert r.status_code == 200, r.text
    assert _depot_von(c, r.json()["buchungen"][0]) == "zweit"


def test_ohne_eindeutiges_depot_sagt_die_frage_es_und_422_nennt_die_depots(c):
    _zwei_depots(c)
    u = m.umsatz("2026-05-10", "6.28", "steuererstattung_wertpapier")
    u["text"] = "Steuererstattung 2026 zu: WP5555555555 0100000023"
    _hoch(c, m.kontoauszug([u], von="2026-05-01", bis="2026-05-31"))
    (p,) = _offen(c, unterart="ohne_depot")
    assert p["depot"] is None and {d["id"] for d in p["depots"]} == {"haupt", "zweit"} and "Hauptdepot" in p["depot_hinweis"]
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "von_hand", "werte": {"buchung": {
        "art": "steuer", "datum": "2026-05-10", "netto": "6.28", "unterart": "steuererstattung_sonst"}}})
    assert r.status_code == 422 and "haupt" in r.json()["fehler"]["felder"]["depot"] and "zweit" in r.json()["fehler"]["felder"]["depot"]


def test_kontozeile_ohne_depot_hat_vorschlag_laut_zeile(c):
    _zwei_depots(c)
    nord = m.ISIN["nord"]
    for nr, d in (("7200001", "01"), ("7200002", "02")):
        _hoch(c, m.abrechnung(isin=nord, depot=d, beleg=nr, datum="2026-01-05"))
    u = m.umsatz("2026-07-20", "3.20", "quellensteuer_erstattung", isin=nord)
    u["text"] = "ERSTATTUNG AUSL. QUELLENSTEUER " + nord
    _hoch(c, m.kontoauszug([u], von="2026-07-01", bis="2026-07-31"))
    (p,) = _offen(c, unterart="ohne_depot")
    assert p["isin"] == nord and p["depot"] is None
    (v,) = p["vorschlaege"]
    b = v["werte"]["buchung"]
    assert v["fehlt"] == ["depot"] and "depot" not in b and (b["art"], b["isin"], b["netto"]) == ("steuer", nord, "3.20")
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": {"buchung": {**b, "depot": "haupt"}}})
    assert r.status_code == 200, r.text
    assert _depot_von(c, r.json()["buchungen"][0]) == "haupt"

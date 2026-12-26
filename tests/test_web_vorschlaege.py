"""Vorschläge in der Prüfliste über die echte Schnittstelle (zwei Depots): jeder Vorschlag ohne `fehlt` lässt sich
unverändert buchen, für alle Vorschlagsarten des Kontoauszugs; das Papier wird beim Antworten aus ISIN/WKN der Zeile
bestimmt, auch wenn es erst nach der Frage angelegt wurde. Nur erfundene Daten."""
import pytest

from lotwise.einlesen import selbst
from tests import test_einlesen_muster as m
from tests.test_web_antworten_depot import _hoch, _offen, _zwei_depots, c  # noqa: F401  (Fixture)

NORD = m.ISIN["nord"]


def _bestand(c, stueck="100"):
    _hoch(c, m.abrechnung(depot="02", stueck=stueck, beleg="7000001", datum="2026-01-05"))


ARTEN = {   # Vorschlag des Lesers → Zeile des Kontoauszugs
    "knock_out": ("kapitaltransaktion", "5.00", "100", {"art": "knock_out", "grund": "x", "restwert": "5.00", "stueck": "100"}),
    "barausgleich": ("kapitaltransaktion", "3.20", "0,5", {"art": "barausgleich", "grund": "x", "betrag": "3.20", "stueck": "0.5"}),
    "kapitalrueckzahlung": ("kapitaltransaktion", "20.00", "100", {"art": "kapitalrueckzahlung", "grund": "x", "betrag": "20.00"}),
    "bezug": ("kapitaltransaktion", "-50.00", "10", {"art": "bezug", "grund": "x", "stueck": "10", "kurs": "5.00", "betrag": "-50.00"}),
    "entgelt": ("kapitaltransaktion", "-1.50", "100", {"art": "entgelt", "grund": "x", "betrag": "-1.50"}),
    "rueckzahlung": ("faellig", "1000.00", None, {"art": "rueckzahlung", "grund": "x", "betrag": "1000.00"}),
}


@pytest.mark.parametrize("art", ARTEN)
def test_jeder_vorschlag_ohne_fehlt_laesst_sich_unveraendert_buchen(c, art, monkeypatch):
    monkeypatch.setattr(selbst, "ARTEN", {})          # auch die Vorschläge, die Lotwise sonst ohne Frage bucht
    _zwei_depots(c)
    _bestand(c)
    kat, betrag, stueck, vorschlag = ARTEN[art]
    u = m.umsatz("2026-04-10", betrag, kat, isin=NORD, stueck=stueck, vorschlag=vorschlag)
    _hoch(c, m.kontoauszug([u], von="2026-04-01", bis="2026-04-30"))
    (p,) = _offen(c, art="kapitalmassnahme")
    assert p["vorschlaege"], art
    for v in p["vorschlaege"]:
        assert v["fehlt"] == [] and v["antwort"] in p["antworten"]
    v = p["vorschlaege"][0]
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": v["werte"]})
    assert r.status_code == 200, (art, r.text)
    assert r.json()["buchungen"]


def test_papier_erst_nach_der_frage_angelegt(c):
    """Die Frage entsteht, bevor das Papier existiert (papier_id leer); „wie Vorschlag buchen“ findet es über die ISIN."""
    _zwei_depots(c)
    neu = "ZZ00SPAE0009"
    u = m.umsatz("2026-04-10", "-1.50", "kapitaltransaktion", isin=neu, stueck="10",
                 vorschlag={"art": "entgelt", "grund": "x", "betrag": "-1.50"})
    _hoch(c, m.kontoauszug([u], von="2026-04-01", bis="2026-04-30"))
    (p,) = _offen(c, art="kapitalmassnahme")
    assert p["isin"] is None
    c.post("/api/papiere", json={"papier": {"isin": neu, "name": "Später AG", "kursquelle": "bank", "waehrung": "EUR"}})
    _hoch(c, m.abrechnung(isin=neu, depot="02", stueck="10", beleg="7000002", datum="2026-01-05"))
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "wie_vorschlag"})
    assert r.status_code == 200, r.text
    assert c.con.execute("SELECT p.isin, b.depot_id FROM buchung b JOIN papier p ON p.id = b.papier_id WHERE b.art = 'gebuehr'"
                         ).fetchone()[:] == (neu, "zweit")


def test_neupruefung_traegt_das_papier_nach(c):
    from lotwise.einlesen import nachpruefung
    _zwei_depots(c)
    neu = "ZZ00SPAE0009"
    u = m.umsatz("2026-04-10", "20.00", "kapitaltransaktion", isin=neu, stueck="10",
                 vorschlag={"art": "kapitalrueckzahlung", "grund": "x", "betrag": "20.00"})
    _hoch(c, m.kontoauszug([u], von="2026-04-01", bis="2026-04-30"))
    c.post("/api/papiere", json={"papier": {"isin": neu, "name": "Später AG", "kursquelle": "bank", "waehrung": "EUR"}})
    c.con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    c.con.commit()
    nachpruefung.lauf(c.con)
    (p,) = _offen(c, art="kapitalmassnahme")
    assert p["isin"] == neu


def _bericht(c, stueck, stichtag="2026-09-30"):
    _hoch(c, m.bestandsbericht([m.position(NORD, stueck, depot="02")], stichtag=stichtag))
    (p,) = [x for x in _offen(c) if x["art"] in ("eingang_ohne_beleg", "bestand_abweichung")]
    return p


def _senden(c, p, v, **fuellen):
    werte = v["werte"]
    if fuellen:
        werte = {"buchung": {**werte["buchung"], **fuellen}}
    return c.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": werte})


def test_split_mit_verhaeltnis(c):
    _zwei_depots(c)
    _bestand(c, "10")
    p = _bericht(c, "40")
    (v,) = [x for x in p["vorschlaege"] if x["werte"]["buchung"]["art"] == "split"]
    assert (v["werte"]["buchung"]["verh_z"], v["werte"]["buchung"]["verh_n"], v["fehlt"]) == (4, 1, [])
    assert _senden(c, p, v).status_code == 200


def test_eingang_mit_marktwert_oder_eigenem_einstand(c):
    _zwei_depots(c)
    _bestand(c, "10")
    p = _bericht(c, "15")
    arten = [(x["werte"]["buchung"]["art"], x["fehlt"]) for x in p["vorschlaege"]]
    assert ("einlieferung", []) in arten and ("einlieferung", ["netto"]) in arten
    mw = next(x for x in p["vorschlaege"] if x["fehlt"] == [] and x["werte"]["buchung"]["art"] == "einlieferung")
    assert mw["werte"]["buchung"]["stueck"] == "5" and mw["werte"]["buchung"]["depot"] == "zweit"
    eigen = next(x for x in p["vorschlaege"] if x["fehlt"] == ["netto"])
    assert _senden(c, p, eigen, netto="60").status_code == 200


@pytest.mark.parametrize("vorher, nachher, verh", [("100", "110", (11, 10)), ("100", "105", (21, 20)), ("40", "60", (3, 2)), ("30", "50", (5, 3))])
def test_einfaches_verhaeltnis_gratisaktien_oder_eingang(c, vorher, nachher, verh):
    """100 Aktien, danach 110: Gratisaktien und Eingang stehen nebeneinander, keins mit einem Klick (sonst ein erfundener Kaufpreis)."""
    _zwei_depots(c)
    _bestand(c, vorher)
    p = _bericht(c, nachher)
    arten = [x["werte"]["buchung"]["art"] for x in p["vorschlaege"]]
    assert arten == ["split", "einlieferung", "einlieferung"] and not any(x["einklick"] for x in p["vorschlaege"])
    assert all(x["wahl"] for x in p["vorschlaege"])                       # gleichrangig, die Oberfläche schreibt nicht „Trotzdem“
    v = p["vorschlaege"][0]
    assert (v["titel"], v["werte"]["buchung"]["verh_z"], v["werte"]["buchung"]["verh_n"]) == (f"Gratisaktien oder Split im Verhältnis {verh[0]}:{verh[1]}", *verh)
    assert "Gratisaktien" in p["vorschlaege"][1]["hinweis"]
    vor = c.con.execute("SELECT sum(netto_ct) FROM buchung WHERE aktiv = 1 AND art IN ('kauf', 'einlieferung')").fetchone()[0]
    assert _senden(c, p, v).status_code == 200
    (t,) = [t for t in c.get("/api/depot").json()["tranchen"] if t["isin"] == NORD]
    assert (t["rest"], round(t["einstand"] * 100)) == (float(nachher), vor)          # der Kaufpreis verteilt sich, es kommt keiner dazu


@pytest.mark.parametrize("vorher, nachher", [("100", "137"), ("100", "101"), ("10", "17")])
def test_kein_einfaches_verhaeltnis_bleibt_eingang(c, vorher, nachher):
    _zwei_depots(c)
    _bestand(c, vorher)
    p = _bericht(c, nachher)
    assert {x["werte"]["buchung"]["art"] for x in p["vorschlaege"]} == {"einlieferung"}


def test_abgang_ohne_beleg_verkauf_oder_uebertrag(c):
    """Beide gleichrangig, keins mit einem Klick; die Auslieferung braucht keinen Erlös."""
    _zwei_depots(c)
    _bestand(c, "10")
    p = _bericht(c, "4")
    assert [(x["werte"]["buchung"]["art"], x["titel"], x["fehlt"], x["einklick"]) for x in p["vorschlaege"]] == [
        ("verkauf", "Verkauf", ["netto"], False), ("auslieferung", "Aus dem Depot abgegeben (Übertrag)", [], False)]
    assert _senden(c, p, p["vorschlaege"][1]).status_code == 200
    assert [x for x in _offen(c) if x["art"] in ("eingang_ohne_beleg", "bestand_abweichung")] == []
    b = c.con.execute("SELECT depot_id, stueck_e6 FROM buchung WHERE art = 'auslieferung' AND aktiv = 1").fetchone()
    assert tuple(b) == ("zweit", 6_000_000)


def test_abgang_ohne_beleg(c):
    _zwei_depots(c)
    _bestand(c, "10")
    p = _bericht(c, "4")
    v = p["vorschlaege"][0]
    assert v["werte"]["buchung"]["art"] == "verkauf" and v["werte"]["buchung"]["stueck"] == "6" and v["fehlt"] == ["netto"]
    assert _senden(c, p, v, netto="70").status_code == 200


def test_kontobuchung_ohne_beleg_steuerbelastung(c):
    _zwei_depots(c)
    u = m.umsatz("2026-05-20", "-12.30", "steuerbelastung")
    _hoch(c, m.kontoauszug([u], von="2026-05-01", bis="2026-05-31"))
    (p,) = _offen(c, art="eingang_ohne_beleg")
    (v,) = p["vorschlaege"]
    assert v["fehlt"] == [] and v["werte"]["buchung"]["unterart"] == "steuerbelastung"
    assert _senden(c, p, v).status_code == 200


def _recht(c):
    c.con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00NORDBR02', 'anrecht', (SELECT id FROM papier WHERE isin = ?))",
                  (NORD,))
    c.con.commit()


def test_so_buchen_bei_dividende_auf_ein_anrecht_bucht(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="55", brutto="38.50", steuern="10.15", depot="02"))
    (p,) = _offen(c, unterart="anrecht_dividende")
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "so_buchen"})
    assert r.status_code == 200, r.text
    assert c.con.execute("""SELECT p.isin, b.depot_id FROM buchung b JOIN papier p ON p.id = b.papier_id
                            WHERE b.art = 'dividende' AND b.aktiv = 1""").fetchone()[:] == (NORD, "zweit")
    assert _offen(c, unterart="anrecht_dividende") == []


def test_so_buchen_beim_kauf_eines_rechts_sagt_was_fehlt(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.abrechnung(isin="ZZ00NORDBR02", depot="02", stueck="40", beleg="7000009", datum="2026-03-05"))
    (p,) = _offen(c, unterart="anrecht")
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "so_buchen"})
    assert r.status_code == 409 and "Bezugsrecht" in r.json()["fehler"]["text"]
    assert [x["id"] for x in _offen(c, unterart="anrecht")] == [p["id"]]      # unverändert offen, nichts gebucht


def test_hinweis_wenn_die_frage_offen_bleibt_und_wieder_offen_nie_stumm(c):
    from lotwise import db
    from lotwise.einlesen import pruefliste
    _zwei_depots(c)
    for tag in ("2026-05-10", "2026-05-12"):
        u = m.umsatz(tag, "3.20", "quellensteuer_erstattung")
        u["text"] = "ERSTATTUNG AUSLAENDISCHER QUELLENSTEUER ZU REFERENZNUMMER GUT-1-TAX-" + tag[-2:]
        _hoch(c, m.kontoauszug([u], von="2026-05-01", bis="2026-05-31", nummer=tag[-2:]))
    (p,) = _offen(c, unterart="ohne_papier")
    z = p["daten"]["zeilen"][0]
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "depot_zu", "werte": {"depot": "haupt",
                                                                                     "zeilen": [[z["dokument_id"], z["position"]]]}}).json()
    assert r["pruefpunkt"]["status"] == "offen" and "1 Zeilen" in r["hinweis"]
    assert p["wieder_offen"] is None
    db.schreibe(c.con, lambda x: (pruefliste.erledigen(x, p["id"]), pruefliste.anlegen(x, p["art"], "eingang_ohne_beleg:ohne_papier",
                                                                                       p["text"], unterart="ohne_papier", daten=p["daten"])))
    (q,) = _offen(c, unterart="ohne_papier")
    assert q["wieder_offen"]["grund"] and q["wieder_offen"]["am"].endswith("Z")


def test_barausgleich_einer_spitze_ist_ertrag_des_stammpapiers(c):
    from lotwise.einlesen import papiervorschlag
    _zwei_depots(c)
    _bestand(c)
    assert papiervorschlag.recht(c.con, "NORD AG - SPITZE") == {"recht": True, "stammpapier": NORD}
    u = m.umsatz("2026-04-10", "3.20", "kapitaltransaktion", isin="ZZ00NOSP0007", stueck="0,4", name="NORD AG - SPITZE",
                 vorschlag={"art": "barausgleich", "grund": "x", "betrag": "3.20", "stueck": "0.4"})
    _hoch(c, m.kontoauszug([u], von="2026-04-01", bis="2026-04-30"))
    (p,) = _offen(c, art="kapitalmassnahme")
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "wie_vorschlag"})
    assert r.status_code == 200, r.text
    assert c.con.execute("""SELECT b.art, p.isin, b.netto_ct FROM buchung b JOIN papier p ON p.id = b.papier_id
                            WHERE b.id = ?""", (r.json()["buchungen"][0],)).fetchone()[:] == ("dividende", NORD, 320)
    assert not c.con.execute("SELECT 1 FROM papier WHERE isin = 'ZZ00NOSP0007'").fetchone()


def test_belastung_am_tag_einer_abspaltung_wird_abspaltung(c):
    _zwei_depots(c)
    _bestand(c)
    u = m.umsatz("2026-03-28", "-15.00", "kapitaltransaktion", isin=NORD, stueck="10",
                 vorschlag={"art": "bezug", "grund": "x", "stueck": "10", "kurs": "1.50", "betrag": "-15.00"})
    _hoch(c, m.kontoauszug([u], von="2026-03-01", bis="2026-03-31"))
    _hoch(c, m.bestandsbericht([{**m.position(NORD, "100", depot="02"), "datum_letzte_buchung": "2026-03-20"},
                                {**m.position(m.ISIN["welt"], "30", depot="02"), "datum_letzte_buchung": "2026-03-20"},
                                {**m.position("ZZ00ANDR0001", "5", depot="02"), "datum_letzte_buchung": "2025-11-03"}],
                               stichtag="2026-03-31"))
    (p,) = _offen(c, art="kapitalmassnahme")
    v = p["vorschlaege"][0]
    assert v["werte"]["buchung"]["art"] == "abspaltung" and v["fehlt"] == [] and v["werte"]["buchung"]["datum"] == "2026-03-20"
    assert (v["werte"]["buchung"]["isin"], v["werte"]["buchung"]["gegen_isin"], v["werte"]["buchung"]["stueck"]) == (m.ISIN["welt"], NORD, "30")
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": v["werte"]})
    assert r.status_code == 200, r.text
    assert _offen(c, art="einstand_offen") == []          # Einstand aus dem Depotauszug, nicht offen


def test_anrecht_mit_dividende_als_wahldividende(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="55", brutto="38.50", steuern="10.15", depot="02"))
    (p,) = _offen(c, unterart="anrecht_dividende")
    arten = [(v["antwort"], (v["werte"] or {}).get("buchung", {}).get("art"), v["fehlt"]) for v in p["vorschlaege"]]
    assert arten == [("so_buchen", None, []), ("werte_buchen", "wahldividende", ["stueck"])]
    w = p["vorschlaege"][1]
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "werte_buchen", "werte": {"buchung": {**w["werte"]["buchung"], "stueck": "2"}}})
    assert r.status_code == 200, r.text


def test_eingang_zum_boersenwert_ohne_kurs_nimmt_den_bankkurs(c):
    _zwei_depots(c)
    _bestand(c, "10")
    p = _bericht(c, "15")
    v = next(x for x in p["vorschlaege"] if x["fehlt"] == [] and x["werte"]["buchung"]["art"] == "einlieferung")
    assert "Depotauszug" in v["hinweis"] and v["werte"]["buchung"]["netto"] == "33.33"     # 100,00 EUR für 15 Stück, davon 5
    assert _senden(c, p, v).status_code == 200
    assert _offen(c, art="einstand_offen") == []


def test_spitze_als_unbekanntes_papier_wird_kennung_des_stammpapiers(c):
    _zwei_depots(c)
    _bestand(c)
    _hoch(c, m.bestandsbericht([m.position(NORD, "100", depot="02"), {**m.position("ZZ00NOSP0007", "0.4", depot="02"), "name": "NORD AG - SPITZE"}]))
    (p,) = _offen(c, art="unbekanntes_papier")
    (v,) = p["vorschlaege"]
    assert (v["antwort"], v["werte"], v["fehlt"]) == ("kennung_von", {"isin": NORD, "typ": "anrecht"}, [])
    assert c.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": v["werte"]}).status_code == 200
    assert not c.con.execute("SELECT 1 FROM papier WHERE isin = 'ZZ00NOSP0007'").fetchone()


def test_kapitaltransaktion_ohne_papier_hat_vorschlag_mit_fehlt(c):
    _zwei_depots(c)
    u = m.umsatz("2026-04-10", "20.00", "kapitaltransaktion", isin="ZZ00UNBK0001", stueck="10",
                 vorschlag={"art": "kapitalrueckzahlung", "grund": "x", "betrag": "20.00"})
    _hoch(c, m.kontoauszug([u], von="2026-04-01", bis="2026-04-30"))
    (p,) = _offen(c, art="kapitalmassnahme")
    assert all(v["fehlt"] == ["isin"] and v["einklick"] is False for v in p["vorschlaege"])
    v = p["vorschlaege"][0]
    assert v["antwort"] == "andere_art" and v["werte"]["buchung"]["netto"] == "20.00"
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "andere_art", "werte": {"buchung": {**v["werte"]["buchung"], "isin": NORD}}})
    assert r.status_code == 200, r.text


def test_wahldividende_mit_stueck_aus_dem_bankbericht(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="55", brutto="38.50", steuern="10.15", depot="02", zahltag="2026-05-24"))
    _hoch(c, m.bestandsbericht([m.position(NORD, "42", depot="02")], stichtag="2026-06-30"))
    (p,) = _offen(c, unterart="anrecht_dividende")
    w = next(v for v in p["vorschlaege"] if (v["werte"] or {}).get("buchung", {}).get("art") == "wahldividende")
    assert w["fehlt"] == [] and w["werte"]["buchung"]["stueck"] == "2" and "Depotauszug" in w["hinweis"]
    assert c.post(f"/api/pruefliste/{p['id']}", json={"antwort": w["antwort"], "werte": w["werte"]}).status_code == 200
    assert _offen(c, art="einstand_offen") == []


def test_wartende_fragen_sind_gekennzeichnet(c):
    _zwei_depots(c)
    _hoch(c, m.abrechnung(art="verkauf", depot="02", stueck="10", beleg="7400001", datum="2026-04-02"))
    (p,) = [x for x in _offen(c) if x["unterart"] == "ueberverkauf"]
    assert p["wartet"] is True and "Kauf" in p["wartet_auf"]
    _hoch(c, m.abrechnung(depot="02", urteil="pruefen", gruende=["x"], beleg="7400002"))
    (q,) = _offen(c, unterart="layout")
    assert q["wartet"] is False and q["wartet_auf"] is None


def test_faellige_anleihe_ohne_isin_wird_vorgeschlagen(c):
    _zwei_depots(c)
    anl = "ZZ00ANLE0001"
    c.post("/api/papiere", json={"papier": {"isin": anl, "name": "Anleihe 2026", "kursquelle": "bank", "waehrung": "EUR", "art": "Anleihe"}})
    _hoch(c, m.abrechnung(isin=anl, depot="02", stueck="1000", kurs="1.00", beleg="7500001", datum="2025-01-05"))
    u = m.umsatz("2026-06-01", "1000.00", "faellig", vorschlag={"art": "rueckzahlung", "grund": "x", "betrag": "1000.00"})
    _hoch(c, m.kontoauszug([u], von="2026-06-01", bis="2026-06-30"))
    (p,) = _offen(c, art="kapitalmassnahme")
    (v,) = p["vorschlaege"]
    assert v["fehlt"] == [] and v["werte"]["buchung"]["isin"] == anl and v["werte"]["buchung"]["stueck"] == "1000"
    assert c.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": v["werte"]}).status_code == 200


def test_kapitaltransaktion_mit_unbrauchbarem_wert_hat_vorschlag_mit_fehlt(c):
    _zwei_depots(c)
    _bestand(c)
    u = m.umsatz("2026-04-10", "5.00", "kapitaltransaktion", isin=NORD, stueck="100",
                 vorschlag={"art": "knock_out", "grund": "x", "restwert": "5.00", "stueck": "viele"})
    _hoch(c, m.kontoauszug([u], von="2026-04-01", bis="2026-04-30"))
    (p,) = _offen(c, art="kapitalmassnahme")
    assert p["vorschlaege"] and "stueck" in p["vorschlaege"][0]["fehlt"]


# --- Fertige Vorschläge müssen zur Bank passen und dürfen nichts doppelt buchen (erfunden) ---

def test_belastung_mit_anrechtskennung_und_anrechtsdividende_ist_wahldividende(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38", depot="02", zahltag="2026-05-24"))
    u = m.umsatz("2026-05-26", "-50.00", "kapitaltransaktion", isin="ZZ00NORDBR02", stueck="2",
                 vorschlag={"art": "bezug", "grund": "x", "stueck": "2", "kurs": "25.00", "betrag": "-50.00"})
    _hoch(c, m.kontoauszug([u], von="2026-05-01", bis="2026-05-31", nummer="5"))
    (p,) = _offen(c, art="kapitalmassnahme")
    v = p["vorschlaege"][0]
    assert v["werte"]["buchung"]["art"] == "wahldividende" and v["werte"]["buchung"]["isin"] == NORD
    assert all((x["werte"] or {}).get("buchung", {}).get("art") != "bezug" for x in p["vorschlaege"])


def test_bezug_bleibt_vorn_wenn_er_zur_bank_passt(c):
    _zwei_depots(c)
    _bestand(c, "100")
    u = m.umsatz("2026-03-28", "-150.00", "kapitaltransaktion", isin=NORD, stueck="10",
                 vorschlag={"art": "bezug", "grund": "x", "stueck": "10", "kurs": "15.00", "betrag": "-150.00"})
    _hoch(c, m.kontoauszug([u], von="2026-03-01", bis="2026-03-31"))
    _hoch(c, m.bestandsbericht([m.position(NORD, "110", depot="02"), m.position(m.ISIN["welt"], "30", depot="02")],
                               stichtag="2026-03-31"))
    (p,) = _offen(c, art="kapitalmassnahme")
    v = p["vorschlaege"][0]
    assert v["antwort"] == "wie_vorschlag" and v["einklick"] is True
    assert all(not x["einklick"] for x in p["vorschlaege"][1:])           # die Abspaltung eines anderen Papiers nie mit einem Klick


def test_steuer_nach_einer_gebuchten_abspaltung_haengt_an_der_mutter(c):
    _zwei_depots(c)
    _bestand(c, "100")
    r = c.post("/api/buchungen", json={"buchung": {"art": "abspaltung", "isin": m.ISIN["welt"], "gegen_isin": NORD, "depot": "zweit",
                                                   "datum": "2026-01-20", "stueck": "30", "netto": "300"}})
    assert r.status_code in (200, 201), r.text
    u = m.umsatz("2026-03-28", "-45.00", "kapitaltransaktion", wkn="ZZ0001", stueck="30",
                 vorschlag={"art": "bezug", "grund": "x", "stueck": "30", "kurs": "1.50", "betrag": "-45.00"})
    u["isin"] = NORD
    _hoch(c, m.kontoauszug([u], von="2026-03-01", bis="2026-03-31"))
    (p,) = _offen(c, art="kapitalmassnahme")
    v, neu = p["vorschlaege"]                 # der Leser hat Stücke zu einem Bezugspreis erkannt: Auswahl, nie ein Klick
    assert v["werte"]["buchung"]["art"] == "steuer" and v["werte"]["buchung"]["isin"] == NORD and v["einklick"] is False
    assert neu["bucht"]["art"] == "bezug" and neu["einklick"] is False
    assert c.post(f"/api/pruefliste/{p['id']}", json={"antwort": v["antwort"], "werte": v["werte"]}).status_code == 200
    assert c.con.execute("SELECT count(*) FROM buchung WHERE art = 'abspaltung' AND aktiv = 1").fetchone()[0] == 1


def test_fertiger_vorschlag_der_die_bank_verfehlt_ist_kein_einklick(c):
    _zwei_depots(c)
    _bestand(c, "100")
    _hoch(c, m.bestandsbericht([m.position(NORD, "100", depot="02")], stichtag="2026-03-31"))
    u = m.umsatz("2026-03-20", "-150.00", "kapitaltransaktion", isin=NORD, stueck="10",
                 vorschlag={"art": "bezug", "grund": "x", "stueck": "10", "kurs": "15.00", "betrag": "-150.00"})
    _hoch(c, m.kontoauszug([u], von="2026-03-01", bis="2026-03-31", nummer="7"))
    (p,) = _offen(c, art="kapitalmassnahme")
    v = p["vorschlaege"][0]
    assert v["fehlt"] == [] and v["einklick"] is False and "schlechter zur Bank" in v["hinweis"]

"""Nur erfundene Werte: fertige Vorschläge, die mit einem Klick das Falsche
buchten. Jetzt: das Richtige zuerst oder kein Ein-Klick-Vorschlag, und derselbe Vorgang nie doppelt."""
from tests import test_einlesen_muster as m
from tests.test_web_antworten_depot import _hoch, _offen, _zwei_depots, c  # noqa: F401  (Fixture)

NORD, WELT = m.ISIN["nord"], m.ISIN["welt"]


def _pos(isin, stueck, datum=None):
    return {**m.position(isin, stueck, depot="02"), "datum_letzte_buchung": datum}


def _kauf(c, stueck, isin=NORD, beleg="8000001", datum="2026-01-05"):
    _hoch(c, m.abrechnung(isin=isin, depot="02", stueck=stueck, beleg=beleg, datum=datum))


def _vor(p, i=0):
    v = p["vorschlaege"][i]
    return v, (v["werte"] or {}).get("buchung", {})


def test_wahldividende_mit_einstand_aus_dem_konto(c):
    _zwei_depots(c)
    _kauf(c, "400")
    c.con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00NORDBR02', 'anrecht', (SELECT id FROM papier WHERE isin = ?))",
                  (NORD,))
    c.con.commit()
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="400", brutto="600.00", steuern="100.00", depot="02", zahltag="2026-05-24"))
    u = m.umsatz("2026-05-25", "-495.00", "kapitaltransaktion", isin="ZZ00NORDBR02", stueck="5", valuta="2026-05-24",
                 vorschlag={"art": "bezug", "grund": "x", "stueck": "5", "kurs": "99.00", "betrag": "-495.00"})
    _hoch(c, m.kontoauszug([u], von="2026-05-01", bis="2026-05-31", nummer="5"))
    (p,) = _offen(c, art="kapitalmassnahme")
    v, b = _vor(p)
    assert (b["art"], b["isin"], b["stueck"], b["netto"], b["einstand_quelle"]) == ("wahldividende", NORD, "5", "495.00", "konto")


def test_bezug_mit_bezugsrechten_kein_fremdes_papier_kein_eingang(c):
    _zwei_depots(c)
    _kauf(c, "190")
    _kauf(c, "10", isin=WELT, beleg="8000002")
    c.con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00NORDBR02', 'anrecht', (SELECT id FROM papier WHERE isin = ?))",
                  (NORD,))
    c.con.commit()
    _hoch(c, m.abrechnung(isin="ZZ00NORDBR02", depot="02", stueck="3.3333", kurs="2.16", gebuehren=(), beleg="8000003", datum="2026-03-02"))
    u = m.umsatz("2026-03-08", "-1450.00", "kapitaltransaktion", isin=NORD, stueck="58",
                 vorschlag={"art": "bezug", "grund": "x", "stueck": "58", "kurs": "25.00", "betrag": "-1450.00"})
    _hoch(c, m.kontoauszug([u], von="2026-03-01", bis="2026-03-31", nummer="3"))
    _hoch(c, m.bestandsbericht([_pos(NORD, "248", "2026-03-13"), _pos(WELT, "10"), _pos(m.ISIN["kran"], "30", "2026-01-20")],
                               stichtag="2026-03-31"))
    (k,) = _offen(c, art="kapitalmassnahme")
    v, b = _vor(k)
    assert v["antwort"] == "wie_vorschlag" and v["einklick"] is True                    # der Bezug zuerst, kein fremdes Papier
    assert all((x["werte"] or {}).get("buchung", {}).get("art") != "abspaltung" for x in k["vorschlaege"])
    (r,) = _offen(c, unterart="anrecht")
    v, b = _vor(r)
    assert b["art"] == "bezugsrecht" and b["unterart"] == "kauf" and v["einklick"] is False   # erst der Bezug
    (e,) = [x for x in _offen(c) if x["art"] == "eingang_ohne_beleg" and x["isin"] == NORD]
    assert all(not x["einklick"] for x in e["vorschlaege"])                             # kein Eingang mit einem Klick


def test_abspaltung_am_tag_der_letzten_buchung_mit_der_steuer_genau_einmal(c):
    _zwei_depots(c)
    _kauf(c, "850")
    # Kurs am Tag der Abspaltung (ohne ihn wäre der Einstand nur geschätzt und kein Ein-Klick, siehe test_web_einstand_und_rueckzahlung.py)
    c.con.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = 'ZZ.DE' WHERE isin = ?", (WELT,))
    c.con.execute("""INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status)
                     SELECT id, t, 'yahoo', 1.0, 'EUR', 'ok' FROM papier, (SELECT '2026-01-20' AS t UNION SELECT '2026-03-31') WHERE isin = ?""", (WELT,))
    c.con.commit()
    u = m.umsatz("2026-03-28", "-120.00", "kapitaltransaktion", wkn="ZZ0001", stueck="40",
                 vorschlag={"art": "bezug", "grund": "x", "stueck": "40", "kurs": "3.00", "betrag": "-120.00"})
    u["isin"] = NORD
    _hoch(c, m.kontoauszug([u], von="2026-03-01", bis="2026-03-31", nummer="4"))
    _hoch(c, m.bestandsbericht([_pos(NORD, "850", "2026-01-20"), _pos(WELT, "40", "2026-01-20"), _pos("ZZ00ANDR0001", "5", "2025-11-03")],
                               stichtag="2026-03-31"))
    (k,) = _offen(c, art="kapitalmassnahme")
    v, b = _vor(k)
    assert (b["art"], b["isin"], b["gegen_isin"], b["datum"], b["stueck"], b["steuern"]) == \
        ("abspaltung", WELT, NORD, "2026-01-20", "40", "120.00")
    assert v["einklick"] is True
    assert c.post(f"/api/pruefliste/{k['id']}", json={"antwort": v["antwort"], "werte": v["werte"]}).status_code == 200
    assert c.con.execute("SELECT count(*) FROM buchung WHERE art = 'abspaltung' AND aktiv = 1").fetchone()[0] == 1
    assert [x for x in _offen(c) if x["isin"] == WELT and x["art"] != "kurs_unplausibel"] == []   # die Bestandsfrage erledigt sich


def test_faelligkeit_ohne_isin_bestaetigt_die_gebuchte_rueckzahlung(c):
    _zwei_depots(c)
    zert = "ZZ00FANTZ077"
    c.post("/api/papiere", json={"papier": {"isin": zert, "name": "Kupon-Zertifikat", "kursquelle": "bank", "waehrung": "EUR",
                                            "art": "Zertifikat"}})
    _kauf(c, "120", isin=zert, beleg="8000010", datum="2025-01-05")
    e = m.ertrag(art="rueckzahlung", isin=zert, zahltag="2026-07-25", stueck="120", brutto="12000.00", steuern="0.00", depot="02")
    e["belegart"] = "kupon"
    _hoch(c, e)
    u = m.umsatz("2026-07-26", "12300.00", "faellig", stueck="120", vorschlag={"art": "rueckzahlung", "grund": "x", "betrag": "12300.00"})
    _hoch(c, m.kontoauszug([u], von="2026-07-01", bis="2026-07-31", nummer="7"))
    assert _offen(c, art="kapitalmassnahme") == []
    assert c.con.execute("SELECT count(*) FROM buchung WHERE art = 'rueckzahlung' AND aktiv = 1").fetchone()[0] == 1


def test_split_nur_einmal_mit_dem_tag_der_kursquelle(c):
    import json
    from lotwise import db
    _zwei_depots(c)
    _kauf(c, "100")
    pid = c.con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    c.con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                     VALUES ('kapitalmassnahme', 'split', ?, ?, 'Split?', ?)""",
                  (f"kapitalmassnahme:split:{pid}:2026-05-10", pid, json.dumps({"datum": "2026-05-10", "z": 3, "n": 1})))
    c.con.commit()
    _hoch(c, m.bestandsbericht([_pos(NORD, "300")], stichtag="2026-06-15"))
    (s,) = [x for x in _offen(c) if x["isin"] == NORD and x["art"] in ("bestand_abweichung", "kapitalmassnahme")]      # der Depotauszug fragt nicht noch einmal
    v, _ = _vor(s)
    assert (s["unterart"], s["daten"]["datum"], v["antwort"], v["einklick"]) == ("split", "2026-05-10", "wie_vorschlag", True)
    assert c.post(f"/api/pruefliste/{s['id']}", json={"antwort": v["antwort"], "werte": v["werte"]}).status_code == 200
    db.schreibe(c.con, lambda x: None)
    assert [x for x in _offen(c) if x["unterart"] == "split"] == []                     # die Splitfrage hat sich erledigt
    assert c.con.execute("SELECT count(*) FROM buchung WHERE art = 'split' AND aktiv = 1").fetchone()[0] == 1


def test_neues_papier_mit_datum_der_mutter_ist_abspaltung_kein_eingang(c):
    _zwei_depots(c)
    _kauf(c, "1500")
    _hoch(c, m.bestandsbericht([_pos(NORD, "1500", "2026-03-30"), _pos(WELT, "1500", "2026-03-30"), _pos("ZZ00ANDR0001", "5", "2025-11-03")],
                               stichtag="2026-03-31"))
    (e,) = [x for x in _offen(c) if x["isin"] == WELT]
    v, b = _vor(e)
    assert (b["art"], b["gegen_isin"], b["datum"]) == ("abspaltung", NORD, "2026-03-30")
    assert all(not x["einklick"] for x in e["vorschlaege"] if (x["werte"] or {}).get("buchung", {}).get("art") == "einlieferung")


# --- Abspaltung nur eng (Mehrbestand eines gehaltenen Papiers ist keine Abspaltung) ---

def _eingang_frage(c, isin):
    (e,) = [x for x in _offen(c) if x["isin"] == isin and x["art"] in ("eingang_ohne_beleg", "bestand_abweichung")]
    return e


def test_mehrbestand_eines_gehaltenen_papiers_ist_keine_abspaltung(c):
    _zwei_depots(c)
    _kauf(c, "10")
    _kauf(c, "20", isin=WELT, beleg="8000020")
    _hoch(c, m.bestandsbericht([_pos(NORD, "17", "2026-03-28"), _pos(WELT, "20", "2026-03-28")], stichtag="2026-03-31"))
    e = _eingang_frage(c, NORD)
    arten = [(x["werte"] or {}).get("buchung", {}).get("art") for x in e["vorschlaege"]]
    assert "abspaltung" not in arten
    assert e["vorschlaege"][0]["werte"]["buchung"]["art"] == "einlieferung" and e["vorschlaege"][0]["einklick"] is True


def test_mehrere_papiere_mit_demselben_datum_kein_abspaltung_vorn(c):
    """Depotübertrag oder Sammelkauf: zwei gehaltene Papiere und das neue tragen dasselbe Datum."""
    _zwei_depots(c)
    c.post("/api/papiere", json={"papier": {"isin": m.ISIN["kran"], "name": "Kran AG", "kursquelle": "bank", "waehrung": "EUR"}})
    _kauf(c, "100")
    _kauf(c, "50", isin=m.ISIN["kran"], beleg="8000021")
    _hoch(c, m.bestandsbericht([_pos(NORD, "100", "2026-03-20"), _pos(m.ISIN["kran"], "50", "2026-03-20"), _pos(WELT, "30", "2026-03-20")],
                               stichtag="2026-03-31"))
    e = _eingang_frage(c, WELT)
    assert e["vorschlaege"][0]["werte"]["buchung"]["art"] == "einlieferung"             # Eingang vorn
    assert not any(x["einklick"] for x in e["vorschlaege"] if x["werte"]["buchung"]["art"] == "abspaltung")


def test_eigener_beleg_am_tag_erklaert_das_datum(c):
    """Mutter mit eigenem Kauf genau an diesem Tag: das Datum kommt vom Kauf, nicht von einer Abspaltung."""
    _zwei_depots(c)
    _kauf(c, "100")
    _kauf(c, "20", beleg="8000022", datum="2026-03-20")
    _hoch(c, m.bestandsbericht([_pos(NORD, "120", "2026-03-20"), _pos(WELT, "30", "2026-03-20")], stichtag="2026-03-31"))
    e = _eingang_frage(c, WELT)
    assert e["vorschlaege"][0]["werte"]["buchung"]["art"] == "einlieferung"
    assert not any(x["einklick"] for x in e["vorschlaege"] if x["werte"]["buchung"]["art"] == "abspaltung")


def test_mehrere_arten_erklaeren_den_bestand_gleich_gut_keine_mit_einem_klick(monkeypatch):
    """Regel über alle Fragearten: erklären zwei Arten den Bestand, bekommt keine den Ein-Klick (ohne eindeutiges Merkmal)."""
    from lotwise.einlesen import vorschlaege as vs
    eins = {"titel": "a", "antwort": "von_hand", "fehlt": [], "hinweis": None,
            "werte": {"buchung": {"art": "einlieferung", "isin": "X", "depot": "d", "datum": "2026-01-01", "stueck": "5"}}}
    zwei = {**eins, "werte": {"buchung": {**eins["werte"]["buchung"], "art": "abspaltung"}}}
    monkeypatch.setattr(vs, "_fuer", lambda c, p, d: [dict(eins), dict(zwei)])
    monkeypatch.setattr(vs, "zur_bank", lambda c, b, frage=None: (True, None))
    aus = vs.fuer(None, {}, "d")
    assert [v["einklick"] for v in aus] == [False, False] and all("gleich gut" in v["hinweis"] for v in aus)
    monkeypatch.setattr(vs, "_fuer", lambda c, p, d: [dict(eins), {**zwei, "_eindeutig": True}])
    aus = vs.fuer(None, {}, "d")
    assert [v["einklick"] for v in aus] == [False, True] and "_eindeutig" not in aus[1]


def test_erstes_auftreten_ohne_eindeutige_mutter_mit_kontozeile_beides_zur_auswahl(c):
    """Neues Papier, zwei Kandidaten mit demselben Datum, dazu eine Kapitaltransaktion: Eingang und Abspaltung als Auswahl,
    keins mit einem Klick, mit dem Satz, woran man es unterscheidet."""
    _zwei_depots(c)
    c.post("/api/papiere", json={"papier": {"isin": m.ISIN["kran"], "name": "Kran AG", "kursquelle": "bank", "waehrung": "EUR"}})
    _kauf(c, "100")
    _kauf(c, "50", isin=m.ISIN["kran"], beleg="8000023")
    u = m.umsatz("2026-03-28", "-5.00", "kapitaltransaktion", isin=WELT, stueck="30",
                 vorschlag={"art": "entgelt", "grund": "x", "betrag": "-5.00"})
    _hoch(c, m.kontoauszug([u], von="2026-03-01", bis="2026-03-31", nummer="8"))
    _hoch(c, m.bestandsbericht([_pos(NORD, "100", "2026-03-20"), _pos(m.ISIN["kran"], "50", "2026-03-20"), _pos(WELT, "30", "2026-03-20")],
                               stichtag="2026-03-31"))
    e = _eingang_frage(c, WELT)
    arten = [x["werte"]["buchung"]["art"] for x in e["vorschlaege"]]
    assert arten[0] == "einlieferung" and "abspaltung" in arten and not any(x["einklick"] for x in e["vorschlaege"])
    assert all("Eingang, wenn" in x["hinweis"] for x in e["vorschlaege"])
    assert not any("Abspaltung" in x["hinweis"] for x in e["vorschlaege"] if x["werte"]["buchung"]["art"] == "einlieferung")

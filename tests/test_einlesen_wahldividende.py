"""Wahldividende (Aktien statt Dividende): Tag der neuen Aktien und Vorschläge an der Frage „Recht im Bestand“.
Reihenfolge für den Tag: Anschaffungsdatum bzw. Zahltag aus einem gelesenen Beleg oder einer Erträgnisaufstellung, sonst
der Tag der Kontozeile mit Hinweis und ohne Ein-Klick, nie der Stichtag eines Bankberichts. Nur erfundene Daten."""
from tests import test_einlesen_muster as m
from tests.test_web_antworten_depot import _hoch, _offen, _zwei_depots, c  # noqa: F401  (Fixture)
from tests.test_web_vorschlaege import _bestand, _recht
from tests.zweiter_durchlauf import zweiter_durchlauf  # noqa: F401  (jede Neuprüfung hier auch ein zweites Mal)

NORD = m.ISIN["nord"]


def ertraegnis(ertraege=(), veraeusserungen=(), jahr=2026):
    return m._extrakt("ertraegnisaufstellung", "db.ertraegnis", depot_kennung=None, belegdatum=f"{jahr + 1}-02-20", jahr=jahr,
                      referenz="9999999999", ertraege=list(ertraege), veraeusserungen=list(veraeusserungen), abschnitte=[],
                      jahressummen=[], schluessel={"belegnummer": None, "ordernummer": None, "teilbelege": [],
                                                   "ertraegnis": f"9999999999|{jahr}"})


def ea_kapitalmassnahme(datum, stueck, isin=NORD):
    return {"abschnitt": "03", "titel": "Erträge aus Kapitalmaßnahmen", "datum": datum, "zeitraum": None, "konto": None,
            "depot_nummer": "999999999902", "depot": "02", "betrag": "6.13", "quellensteuer": None, "wkn": "ZZ0001", "isin": isin,
            "name": "NORD AG", "land": "Musterland", "stueck": stueck, "einheit": "Stück", "quelle": None}


def _belastung(tag="2026-05-26", stueck="2", betrag="-50.00"):
    return m.umsatz(tag, betrag, "kapitaltransaktion", isin="ZZ00NORDBR02", stueck=stueck,
                    vorschlag={"art": "bezug", "grund": "x", "stueck": stueck, "kurs": "25.00", "betrag": betrag})


def _wahl(p):
    return next(v for v in p["vorschlaege"] if ((v["werte"] or {}).get("buchung") or {}).get("art") == "wahldividende")


# --- Tag der Wahldividende -------------------------------------------------------------------------------------------

def test_belastung_mit_anrecht_nimmt_den_zahltag_der_dividende_statt_der_einbuchung(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38", depot="02", zahltag="2026-05-10",
                      ex_tag="2026-05-06"))
    _hoch(c, m.kontoauszug([_belastung()], von="2026-05-01", bis="2026-05-31", nummer="5"))
    (p,) = _offen(c, art="kapitalmassnahme")
    w = _wahl(p)
    assert w["werte"]["buchung"]["datum"] == "2026-05-10" and w["einklick"] is True
    assert "Zahltag der Dividende auf das Anrecht" in w["hinweis"] and "26.05.2026" in w["hinweis"]


def test_ertraegnisaufstellung_geht_vor(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, ertraegnis([ea_kapitalmassnahme("2026-05-08", "2")]))
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38", depot="02", zahltag="2026-05-10"))
    _hoch(c, m.kontoauszug([_belastung()], von="2026-05-01", bis="2026-05-31", nummer="5"))
    (p,) = _offen(c, art="kapitalmassnahme")
    w = _wahl(p)
    assert w["werte"]["buchung"]["datum"] == "2026-05-08" and "Jahresübersicht der Bank" in w["hinweis"]


def test_ohne_anschaffungsdatum_tag_der_einbuchung_ohne_einklick(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    # Dividende auf das Anrecht erst nach der Kontozeile: kein Anschaffungsdatum davor bekannt
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38", depot="02", zahltag="2026-06-05",
                      ex_tag="2026-06-01"))
    _hoch(c, m.kontoauszug([_belastung()], von="2026-05-01", bis="2026-05-31", nummer="5"))
    (p,) = _offen(c, art="kapitalmassnahme")
    w = _wahl(p)
    assert w["werte"]["buchung"]["datum"] == "2026-05-26" and w["einklick"] is False
    assert "Tag der Einbuchung" in w["hinweis"] and "früher" in w["hinweis"]


def test_anrecht_dividende_nimmt_nie_den_stichtag_des_bankberichts(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="55", brutto="38.50", steuern="10.15", depot="02", zahltag="2026-05-24"))
    _hoch(c, m.bestandsbericht([m.position(NORD, "42", depot="02")], stichtag="2026-06-30"))
    (p,) = _offen(c, unterart="anrecht_dividende")
    w = _wahl(p)
    assert w["werte"]["buchung"]["datum"] == "2026-05-24" and w["werte"]["buchung"]["stueck"] == "2"


def test_anrecht_dividende_ohne_zahltag_ohne_einklick(c):
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    e = m.ertrag(isin="ZZ00NORDBR02", stueck="55", brutto="38.50", steuern="10.15", depot="02", belegdatum="2026-05-28")
    e["vorgaenge"][0].update(zahltag=None, zahlbar=None, valuta=None, ex_tag=None)   # nur das Belegdatum: Tag nicht sicher
    _hoch(c, e)
    (p,) = _offen(c, unterart="anrecht_dividende")
    w = _wahl(p)
    assert w["werte"]["buchung"]["datum"] == "2026-05-28" and w["einklick"] is False and "Zahltag" in w["hinweis"]


# --- Neuprüfung: früher gebuchte Wahldividenden mit dem Tag der Einbuchung ---------------------------------------------

def test_neupruefung_kennzeichnet_wahldividende_mit_tag_der_einbuchung(c):
    from lotwise.einlesen import nachpruefung
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38", depot="02", zahltag="2026-05-10"))
    r = c.post("/api/buchungen", json={"buchung": {"art": "wahldividende", "isin": NORD, "depot": "zweit", "datum": "2026-05-26",
                                                   "stueck": "2", "netto": "50", "einstand_quelle": "konto"}})
    assert r.status_code == 201, r.text
    bid = r.json()["buchung"]["id"]
    c.con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    c.con.commit()
    nachpruefung.lauf(c.con)
    assert c.get(f"/api/buchungen/{bid}").json()["buchung"]["datum"] == "2026-05-26"        # nie still umgebucht
    (p,) = _offen(c, unterart="tag_pruefen")
    assert p["buchung_id"] == bid and p["antworten"] == ["wie_vorschlag", "ignorieren"]
    assert [v["einklick"] for v in p["vorschlaege"]] == [False, False]
    assert c.get("/api/pruefliste/sicher").json()["anzahl"] == 0
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": "wie_vorschlag"})
    assert r.status_code == 200, r.text
    assert c.get(f"/api/buchungen/{bid}").json()["buchung"]["datum"] == "2026-05-10"


def test_neupruefung_laesst_passende_und_korrigierte_wahldividenden_in_ruhe(c):
    from lotwise.einlesen import nachpruefung
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38", depot="02", zahltag="2026-05-10"))
    for tag in ("2026-05-10", "2026-05-27"):
        c.post("/api/buchungen", json={"buchung": {"art": "wahldividende", "isin": NORD, "depot": "zweit", "datum": tag,
                                                   "stueck": "1", "netto": "25"}})
    bid = c.con.execute("SELECT id FROM buchung WHERE art = 'wahldividende' AND datum = '2026-05-27'").fetchone()[0]
    c.post(f"/api/buchungen/{bid}/korrekturen", json={"aenderungen": {"datum": "2026-05-26"}, "grund": "laut Mitteilung"})
    c.con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    c.con.commit()
    nachpruefung.lauf(c.con)
    assert _offen(c, unterart="tag_pruefen") == []


# --- Frage „Recht im Bestand ohne Kapitalmaßnahme“ ------------------------------------------------------------------------

def _recht_im_bestand(c, steuerzeile=True, recht_name="NORD AG ANR.A."):
    """Kauf 40, Bericht 31.03.2026 stimmt; Steuerzeile einer Kapitaltransaktion über 4 Stück am 26.05.2026 gebucht (ohne
    Zugang); Bericht 31.03.2027 mit 44 Stück und 40 Anrechten."""
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.bestandsbericht([m.position(NORD, "40", depot="02")], stichtag="2026-03-31"))
    if steuerzeile:
        u = m.umsatz("2026-05-26", "-12.00", "kapitaltransaktion", isin=NORD, stueck="4",
                     vorschlag={"art": "entgelt", "grund": "x", "betrag": "-12.00"})
        _hoch(c, m.kontoauszug([u], von="2026-05-01", bis="2026-05-31", nummer="5"))
        (k,) = _offen(c, art="kapitalmassnahme")
        r = c.post(f"/api/pruefliste/{k['id']}", json={"antwort": "andere_art", "werte": {"buchung": {
            "art": "steuer", "isin": NORD, "datum": "2026-05-26", "netto": "-12.00"}}})
        assert r.status_code == 200, r.text
    _hoch(c, m.bestandsbericht([m.position(NORD, "44", depot="02"), {**m.position("ZZ00NORDBR02", "40", depot="02"), "name": recht_name}],
                               stichtag="2027-03-31"))
    (p,) = [x for x in _offen(c, art="bestand_abweichung") if x["daten"]["ursache"] == "recht"]
    return p


def test_recht_mit_gebuchter_steuerzeile_schlaegt_wahldividende_vor(c):
    p = _recht_im_bestand(c)
    w = _wahl(p)
    b = w["werte"]["buchung"]
    assert (b["datum"], b["stueck"], b["isin"]) == ("2026-05-26", "4", NORD)
    assert w["einklick"] is False and "Steuerzeile" in w["hinweis"] and "Tag der Einbuchung" in w["hinweis"]
    assert all(((v["werte"] or {}).get("buchung") or {}).get("art") != "einlieferung" for v in p["vorschlaege"])
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": w["antwort"], "werte": {"buchung": {**b, "netto": "100"}}})
    assert r.status_code == 200, r.text


def test_recht_mit_anschaffungsdatum_aus_der_ertraegnisaufstellung_ein_klick(c):
    _hoch(c, ertraegnis([ea_kapitalmassnahme("2026-05-08", "4")]))
    p = _recht_im_bestand(c)
    c.post("/api/kurse", json={"kurs": {"isin": NORD, "datum": "2026-05-08", "kurs": 25.0, "waehrung": "EUR"}, "grund": "Test"})
    (p,) = [x for x in _offen(c, art="bestand_abweichung") if x["id"] == p["id"]]
    w = _wahl(p)
    assert w["werte"]["buchung"]["datum"] == "2026-05-08" and w["fehlt"] == [] and w["einklick"] is True
    assert "Jahresübersicht der Bank" in w["hinweis"]


def test_recht_ohne_spur_bleibt_wie_bisher(c):
    p = _recht_im_bestand(c, steuerzeile=False)
    assert all(((v["werte"] or {}).get("buchung") or {}).get("art") != "wahldividende" for v in p["vorschlaege"])


# --- höchstens ein Ein-Klick je Wahldividende; Kaufpreis nie als Steuer; Bezugsrecht ist kein Anrecht ---------------------

def _wahl_und_konto(c):
    """Anrecht im Bestand, Dividende darauf gebucht, Kontozeile mit Belastung (Kaufpreis der neuen Aktien) noch offen; Kurs am
    Tag da. Beide Fragen erklären dieselbe Einbuchung."""
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    _hoch(c, m.bestandsbericht([m.position(NORD, "40", depot="02")], stichtag="2026-03-31"))
    _hoch(c, m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38", depot="02", zahltag="2026-05-10"))
    c.post("/api/kurse", json={"kurs": {"isin": NORD, "datum": "2026-05-10", "kurs": 25.0, "waehrung": "EUR"}, "grund": "Test"})
    _hoch(c, m.kontoauszug([_belastung(stueck="2", betrag="-50.00")], von="2026-05-01", bis="2026-05-31", nummer="5"))
    _hoch(c, m.bestandsbericht([m.position(NORD, "42", depot="02"), {**m.position("ZZ00NORDBR02", "40", depot="02"),
                                                                     "name": "NORD AG ANR.A."}], stichtag="2027-03-31"))


def _einklick_wahl(c):
    return [(p["art"], v) for p in _offen(c) for v in p["vorschlaege"]
            if v.get("einklick") and (((v.get("werte") or {}).get("buchung") or v.get("bucht") or {}).get("art") == "wahldividende")]


def test_hoechstens_ein_einklick_je_wahldividende(c):
    _wahl_und_konto(c)
    assert [p["daten"]["ursache"] for p in _offen(c, art="bestand_abweichung")] == ["recht"]
    assert len(_einklick_wahl(c)) <= 1
    assert c.get("/api/pruefliste/sicher").json()["anzahl"] <= 1 or all(
        f["art"] != "wahldividende" for f in c.get("/api/pruefliste/sicher").json()["fragen"][1:])


def test_kaufpreis_nach_gebuchter_wahldividende_nie_als_steuer(c):
    _wahl_und_konto(c)
    (p,) = _offen(c, art="bestand_abweichung")
    w = _wahl(p)
    r = c.post(f"/api/pruefliste/{p['id']}", json={"antwort": w["antwort"], "werte": {"buchung": {**w["werte"]["buchung"], "netto": "50"}}})
    assert r.status_code == 200, r.text
    (k,) = _offen(c, art="kapitalmassnahme")
    arten = [((v.get("werte") or {}).get("buchung") or v.get("bucht") or {}).get("art") for v in k["vorschlaege"]]
    assert "steuer" not in arten and not any(v.get("einklick") for v in k["vorschlaege"])


def test_bezugsrecht_im_bestand_ist_keine_wahldividende(c):
    p = _recht_im_bestand(c, recht_name="NORD AG BZR.")
    assert all(((v["werte"] or {}).get("buchung") or {}).get("art") != "wahldividende" for v in p["vorschlaege"])


def test_recht_ohne_merkmal_im_namen_ohne_einklick(c):
    p = _recht_im_bestand(c, recht_name="NORD AG")
    assert not any(v.get("einklick") for v in p["vorschlaege"])


def test_anschaffungstag_bei_mehreren_kandidaten_nicht_sicher(c):
    from lotwise.einlesen import vorschlaege
    _zwei_depots(c)
    _bestand(c, "40")
    _hoch(c, ertraegnis([ea_kapitalmassnahme("2026-05-08", None), ea_kapitalmassnahme("2026-05-12", None)]))
    pid = c.con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    assert vorschlaege.anschaffungstag(c.con, pid, "2", "2026-05-26") == (None, None)


def test_veraeusserung_mit_zufaellig_gleicher_stueckzahl_nicht_sicher(c):
    from lotwise.einlesen import vorschlaege
    _zwei_depots(c)
    _bestand(c, "40")
    v = {"isin": NORD, "wkn": "ZZ0001", "anschaffungsdatum": None, "stueck_anschaffung": "2"}
    _hoch(c, ertraegnis(veraeusserungen=[{**v, "anschaffungsdatum": "2026-05-08"}, {**v, "anschaffungsdatum": "2026-05-20"}]))
    pid = c.con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    assert vorschlaege.anschaffungstag(c.con, pid, "2", "2026-05-26") == (None, None)


def test_ex_tag_heisst_ex_tag(c):
    from lotwise.einlesen import vorschlaege
    _zwei_depots(c)
    _bestand(c, "40")
    _recht(c)
    e = m.ertrag(isin="ZZ00NORDBR02", stueck="40", brutto="28.00", steuern="7.38", depot="02", zahltag="2026-05-10", ex_tag="2026-05-06")
    e["vorgaenge"][0].update(zahltag=None, zahlbar=None, valuta=None)
    _hoch(c, e)
    pid = c.con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    tag, quelle = vorschlaege.anschaffungstag(c.con, pid, "2", "2026-05-26")
    assert tag == "2026-05-06" and "Ex-Tag" in quelle and "Zahltag" not in quelle

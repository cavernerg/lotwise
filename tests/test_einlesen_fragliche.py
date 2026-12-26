"""Fragliche vorhandene Buchungen (Muster falscher Ein-Klick-Vorschläge): die Neuprüfung legt je Buchung bzw. je Zuordnung eines
Anrechts eine Frage an, ändert aber nichts; Werkzeug und Schritt zählen dasselbe. Nur erfundene Daten."""
import pytest

from lotwise import db
from lotwise.einlesen import antworten, nachpruefung, pruefliste, sammelweg
from lotwise.kern import buchen
from lotwise.kern.buchen import Regelverstoss
from tests import test_einlesen_muster as m
from tests.test_einklick_bestand import _art, werkzeug
from tests.test_einlesen_einklick import NORD, WELT, _bezug, _fragen, _zeile, con, ein  # noqa: F401  (Fixtures)
from tests.zweiter_durchlauf import zweiter_durchlauf  # noqa: F401  (jede Neuprüfung hier auch ein zweites Mal)

RECHT = "ZZ00SPIT0007"
ARTEN = ("steuer_pruefen", "anrecht_pruefen", "gutschrift_pruefen")


def _schritt(con):
    db.schreibe(con, nachpruefung.fragliche_buchungen)
    return [p for p in _fragen(con) if p["unterart"] in ARTEN]


def _antwort(con, p, antwort, werte=None):
    return antworten.antworten(con, p["id"], antwort, werte)


def _wirksam(con):
    return [tuple(r) for r in con.execute("""SELECT b.art, p.isin, b.netto_ct FROM buchung b JOIN papier p ON p.id = b.papier_id
                                             WHERE b.aktiv = 1 AND b.art NOT IN ('kauf', 'bezug') ORDER BY b.id""")]


def _stand(con):
    return [tuple(r) for r in con.execute("SELECT * FROM buchung ORDER BY id")] + [tuple(r) for r in con.execute("SELECT * FROM korrektur ORDER BY id")] \
        + [tuple(r) for r in con.execute("SELECT * FROM papier_kennung ORDER BY kennung")]


@pytest.fixture
def bestand(con, ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))


@pytest.fixture
def steuer(con, ein, bestand):
    ein(_bezug("2026-03-20", "20", "-200.00"))
    antworten.antworten(con, _fragen(con)[0]["id"], "wie_vorschlag")
    ein(_bezug("2026-08-20", "50", "-500.00"))
    return _art(con, "steuer", netto=-500)


@pytest.fixture
def gutschrift(con, ein, bestand):
    ein(_zeile("2026-08-20", "50.00", isin=NORD, stueck="100", nummer="g"))
    return _art(con, "kapitalrueckzahlung", netto=50)


def _anrecht(con, ein, tage=("2026-08-20",), name="NORD HOLZ AG ANR.A."):
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'anrecht', (SELECT id FROM papier WHERE isin = ?))", (RECHT, NORD))
    con.commit()
    aus = []
    for i, tag in enumerate(tage):
        ein(_zeile(tag, "5.00", isin=RECHT, stueck="3", name=name, nummer=f"r{i}", vorschlag={"art": "barausgleich", "betrag": "5.00", "grund": "Spitze"}))
        von_selbst = con.execute("SELECT id FROM buchung WHERE art = 'dividende' AND datum = ? AND aktiv = 1", (tag,)).fetchone()     # passt der Name, fragt Lotwise nicht
        aus.append(von_selbst[0] if von_selbst else _art(con, "dividende", netto=5, datum=tag))
    return aus


@pytest.fixture
def anrecht(con, ein, bestand):
    return _anrecht(con, ein, ("2026-08-20", "2026-09-21"))


# --- Anlegen ---

def test_jedes_muster_wird_eine_frage_und_keine_buchung_aendert_sich(con, steuer, gutschrift, anrecht):
    vorher = _stand(con)
    ps = {p["unterart"]: p for p in _schritt(con)}
    assert set(ps) == set(ARTEN) and _stand(con) == vorher
    s, g, a = ps["steuer_pruefen"], ps["gutschrift_pruefen"], ps["anrecht_pruefen"]
    assert (s["buchung_id"], s["isin"], s["daten"]["buchungen"]) == (steuer, NORD, [steuer])
    assert "als Steuer zu einer Kapitalmaßnahme gebucht" in s["text"] and "Preis neuer Stücke" in s["text"]
    assert g["buchung_id"] == gutschrift and "als Kapitalrückzahlung gebucht" in g["text"] and "keine Art" in g["text"]
    assert a["daten"]["buchungen"] == anrecht and "NORD HOLZ AG ANR.A." in a["text"] and "nur im ersten Wort" in a["text"]
    assert s["antworten"] == g["antworten"] == ["stimmt", "andere_art", "zuruecknehmen"]
    assert a["antworten"] == ["stimmt", "anderes_papier", "zuruecknehmen"]


def test_nichts_davon_ist_ein_klick_oder_steht_im_sammelweg(con, steuer, gutschrift, anrecht):
    ps = _schritt(con)
    assert not any(v.get("einklick") for p in ps for v in p["vorschlaege"])
    assert not {x["id"] for x in sammelweg.liste(con)} & {p["id"] for p in ps}


def test_zahl_der_fragen_ist_die_zaehlung_des_werkzeugs(con, steuer, gutschrift, anrecht, tmp_path):
    con.commit()
    vorher = werkzeug.bestand(tmp_path / "d.sqlite")
    assert vorher["fragen"] == {"kaufpreis_als_steuer": 1, "anrecht_fremdes_papier": 1, "gutschrift_ohne_art": 1}
    assert vorher["muster"]["anrecht_fremdes_papier"]["buchungen"] == 2 and vorher["muster"]["anrecht_fremdes_papier"]["zuordnungen"] == 1
    assert len(_schritt(con)) == sum(vorher["fragen"].values())
    assert werkzeug.bestand(tmp_path / "d.sqlite")["fragen"] == vorher["fragen"]      # offene Fragen zählen weiter
    _antwort(con, _fragen(con, unterart="steuer_pruefen")[0], "stimmt")
    assert werkzeug.bestand(tmp_path / "d.sqlite")["fragen"]["kaufpreis_als_steuer"] == 0


@pytest.mark.parametrize("name", ["NORD ANR.A.", "GANZ ANDERS AG ANR.A."])
def test_anrecht_mit_passendem_oder_ganz_anderem_namen_fragt_nicht(con, ein, bestand, name):
    _anrecht(con, ein, name=name)
    assert _schritt(con) == []


def test_zuordnung_ohne_buchung_wird_auch_gefragt(con, ein, bestand, tmp_path):
    (bid,) = _anrecht(con, ein)
    buchen.ausser_kraft(con, bid, "weg")
    con.commit()
    con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, name_roh, stueck_e6)
                   SELECT 'eigen', '2026-09-30', min(id), 1, (SELECT id FROM papier WHERE isin = ?), ?, 'NORD HOLZ AG ANR.A.', 3000000 FROM dokument""", (NORD, RECHT))
    con.commit()
    assert werkzeug.bestand(tmp_path / "d.sqlite")["fragen"]["anrecht_fremdes_papier"] == 1
    (p,) = _schritt(con)
    assert p["daten"]["buchungen"] == [] and p["isin"] == NORD


# --- Bearbeitet, bestätigt, einmalig ---

def test_vom_nutzer_bearbeitete_buchung_fragt_nicht(con, steuer, gutschrift, anrecht, tmp_path):
    buchen.korrigieren(con, steuer, {"netto": -499})
    buchen.korrigieren(con, gutschrift, {"notiz": "geprüft"}, "eigene Angabe")
    buchen.korrigieren(con, anrecht[0], {"notiz": "geprüft"})
    con.commit()
    (p,) = _schritt(con)
    assert (p["unterart"], p["daten"]["buchungen"]) == ("anrecht_pruefen", anrecht[1:])
    assert sum(werkzeug.bestand(tmp_path / "d.sqlite")["fragen"].values()) == 1


def test_sind_alle_buchungen_der_zuordnung_bearbeitet_fragt_sie_nicht(con, anrecht):
    for bid in anrecht:
        buchen.korrigieren(con, bid, {"notiz": "geprüft"})
    assert _schritt(con) == []


@pytest.mark.parametrize("grund", ["sammelweg", "steuer"])
def test_korrektur_der_app_zaehlt_nicht_als_bearbeitet(con, steuer, grund):
    from lotwise.kern.ableitung import STEUER_OHNE_ERTRAG
    buchen.korrigieren(con, steuer, {"notiz": "x"}, sammelweg.GRUND if grund == "sammelweg" else STEUER_OHNE_ERTRAG)
    assert len(_schritt(con)) == 1


def test_stimmt_so_kommt_nie_wieder(con, steuer, gutschrift, anrecht):
    vorher = _stand(con)
    for p in _schritt(con):
        r = _antwort(con, p, "stimmt")
        assert (r["pruefpunkt"]["status"], r["pruefpunkt"]["loesung"], r["buchungen"], r["korrekturen"]) == ("erledigt", "stimmt", [], [])
    assert _stand(con) == vorher
    assert _schritt(con) == []


def test_neupruefung_laeuft_einmal_und_ein_zweiter_schritt_verdoppelt_nichts(con, steuer, gutschrift):
    con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('regeln_fassung', '10')")
    con.commit()
    aus = nachpruefung.lauf(con)
    assert (aus["fassung"], aus["fragen_neu"], aus["berichtigt"]) == (nachpruefung.REGELN_FASSUNG, 2, 0)
    ids = [p["id"] for p in _fragen(con)]
    assert nachpruefung.lauf(con) is None
    assert [p["id"] for p in _schritt(con)] == ids


# --- Berichtigen ---

def test_andere_art_ersetzt_die_buchung(con, steuer):
    (p,) = _schritt(con)
    r = _antwort(con, p, "andere_art", {"buchung": {"art": "bezug", "isin": NORD, "datum": "2026-08-20", "stueck": 50, "netto": 500}})
    (neu,) = r["buchungen"]
    assert r["pruefpunkt"]["status"] == "erledigt" and _wirksam(con) == []
    assert [tuple(x) for x in con.execute("SELECT art, stueck_e6, netto_ct, depot_id, aktiv FROM buchung WHERE id IN (?, ?) ORDER BY id", (steuer, neu))] \
        == [("steuer", None, -50000, "eigen", 0), ("bezug", 50_000_000, 50000, "eigen", 1)]
    assert con.execute("SELECT count(*) FROM beleg_bezug WHERE buchung_id = ?", (neu,)).fetchone()[0] == 1
    assert _fragen(con) == []                                    # der Beleg ist weiter erledigt, keine Lücke
    db.schreibe(con, lambda c: None)
    assert _fragen(con) == [] and _schritt(con) == []


def test_selbst_gewaehlte_art_wird_nicht_noch_einmal_gefragt(con, gutschrift):
    (p,) = _schritt(con)
    _antwort(con, p, "andere_art", {"buchung": {"art": "kapitalrueckzahlung", "isin": NORD, "datum": "2026-08-20", "netto": 49}})
    assert _wirksam(con) == [("kapitalrueckzahlung", NORD, 4900)] and _schritt(con) == []


def test_andere_art_unvollstaendig_aendert_nichts(con, steuer):
    (p,) = _schritt(con)
    vorher = _stand(con)
    with pytest.raises(Regelverstoss):
        _antwort(con, p, "andere_art", {})
    with pytest.raises(buchen.Fehler):
        _antwort(con, p, "andere_art", {"buchung": {"art": "bezug", "isin": NORD, "datum": "2026-08-20"}})
    assert _stand(con) == vorher and [x["id"] for x in _fragen(con)] == [p["id"]]


@pytest.mark.parametrize("muster", ["steuer", "gutschrift"])
def test_zuruecknehmen_stellt_die_urspruengliche_frage_neu(con, muster, request):
    bid = request.getfixturevalue(muster)
    (p,) = _schritt(con)
    r = _antwort(con, p, "zuruecknehmen")
    assert r["pruefpunkt"]["status"] == "erledigt" and _wirksam(con) == []
    (f,) = _fragen(con)
    assert f["unterart"] == "konto" and f["vorschlaege"] and "zurückgenommen" in f["wieder_offen"]["grund"]
    antworten.antworten(con, f["id"], "andere_art", {"buchung": {"art": "dividende" if muster == "gutschrift" else "gebuehr", "isin": NORD,
                                                                 "datum": "2026-08-20", "netto": 50 if muster == "gutschrift" else -500}})
    assert len(_wirksam(con)) == 1 and _fragen(con) == [] and _schritt(con) == []
    assert con.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()[0] == 0


def test_anderes_papier_haengt_zuordnung_und_buchungen_um(con, ein, anrecht):
    ein(m.abrechnung(isin=WELT, stueck="10", datum="2026-01-06", beleg="1000009"))
    (p,) = _schritt(con)
    for werte in ({}, {"isin": "ZZ00FEHL0000"}, {"isin": NORD}):
        with pytest.raises(Regelverstoss):
            _antwort(con, p, "anderes_papier", werte)
    r = _antwort(con, p, "anderes_papier", {"isin": WELT})
    assert r["buchungen"] == anrecht and _wirksam(con) == [("dividende", WELT, 500)] * 2
    assert buchen.papier_id(con, RECHT) == buchen.papier_id(con, WELT)
    assert _fragen(con) == [] and _schritt(con) == []


def test_zuordnung_zuruecknehmen_fragt_nach_dem_papier_und_den_zeilen(con, anrecht):
    (p,) = _schritt(con)
    _antwort(con, p, "zuruecknehmen")
    assert _wirksam(con) == [] and buchen.papier_id(con, RECHT) is None
    offen = _fragen(con)
    assert sorted(x["unterart"] or x["art"] for x in offen) == ["konto", "konto", "unbekanntes_papier"]
    (f,) = [x for x in offen if x["art"] == "unbekanntes_papier"]
    assert f["daten"]["isin"] == RECHT
    antworten.antworten(con, f["id"], "kennung_von", {"isin": NORD, "typ": "anrecht"})
    assert buchen.papier_id(con, RECHT) == buchen.papier_id(con, NORD) and _schritt(con) == []


def test_unbekannte_antwort_wird_abgelehnt(con, steuer):
    (p,) = _schritt(con)
    with pytest.raises(Regelverstoss):
        _antwort(con, p, "wie_vorschlag")
    assert "ignorieren" not in pruefliste.antworten_zu("kapitalmassnahme", "steuer_pruefen")


# --- Anrecht aus einem Beleg (Dividende auf das Anrecht), mit WKN und mit Handeingabe ---

@pytest.fixture
def beleg(con, ein, bestand):
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'anrecht', (SELECT id FROM papier WHERE isin = ?))", (RECHT, NORD))
    con.commit()
    ein(m.ertrag(isin=RECHT, wkn="ZZSPIT", name="NORD HOLZ AG ANR.A."))
    return con.execute("SELECT id FROM buchung WHERE art = 'dividende' AND aktiv = 1").fetchone()[0]


def test_beleg_nach_zuruecknehmen_fragt_nach_dem_papier_und_bucht_nach_der_antwort(con, beleg):
    (p,) = _schritt(con)
    _antwort(con, p, "zuruecknehmen")
    (f,) = _fragen(con)
    assert (f["art"], f["daten"]["isin"]) == ("unbekanntes_papier", RECHT) and _wirksam(con) == []
    antworten.antworten(con, f["id"], "kennung_von", {"isin": NORD, "typ": "anrecht"})
    assert _wirksam(con) == [("dividende", NORD, 5154)] and _fragen(con) == [] and _schritt(con) == []


def test_beleg_bleibt_am_anderen_papier_erledigt(con, ein, beleg):
    ein(m.abrechnung(isin=WELT, stueck="10", datum="2026-01-06", beleg="1000009"))
    (p,) = _schritt(con)
    _antwort(con, p, "anderes_papier", {"isin": WELT})
    db.schreibe(con, lambda c: None)
    assert _wirksam(con) == [("dividende", WELT, 5154)] and _fragen(con) == []


def test_wkn_des_anrechts_wird_mit_umgehaengt(con, ein, bestand):
    ein(m.ertrag(isin=RECHT, wkn="ZZSPIT", name="NORD HOLZ AG ANR.A."), m.abrechnung(isin=WELT, stueck="10", datum="2026-01-06", beleg="1000009"))
    (f,) = _fragen(con)
    antworten.antworten(con, f["id"], "kennung_von", {"isin": NORD, "typ": "anrecht"})
    assert buchen.papier_id(con, "ZZSPIT") == buchen.papier_id(con, NORD)
    (p,) = _schritt(con)
    _antwort(con, p, "anderes_papier", {"isin": WELT})
    assert buchen.papier_id(con, "ZZSPIT") == buchen.papier_id(con, RECHT) == buchen.papier_id(con, WELT)


def test_buchung_an_einem_anderen_papier_als_die_zuordnung_ist_eine_eigene_frage(con, ein, bestand):
    """Die Zuordnung zeigt auf ein passendes Papier, gebucht ist an einem fremden: gefragt wird nur nach der Buchung."""
    con.execute("UPDATE papier SET name = 'Nord Holz AG', bankname = NULL WHERE isin = ?", (WELT,))
    con.commit()
    ein(_zeile("2026-08-20", "5.00", isin=RECHT, stueck="3", name="NORD HOLZ AG ANR.A.", nummer="r", vorschlag={"art": "barausgleich", "betrag": "5.00"}))
    bid = _art(con, "dividende", netto=5)
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'anrecht', (SELECT id FROM papier WHERE isin = ?))", (RECHT, WELT))
    con.commit()
    (p,) = _schritt(con)
    assert (p["isin"], p["daten"]["buchungen"], p["daten"]["kennung"]) == (NORD, [bid], None)
    _antwort(con, p, "anderes_papier", {"isin": WELT})
    assert _wirksam(con) == [("dividende", WELT, 500)] and buchen.papier_id(con, RECHT) == buchen.papier_id(con, WELT) and _schritt(con) == []

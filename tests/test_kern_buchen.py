"""buchen.py: Prüfen ohne Speichern, Anlegen, Korrektur, Rücknahme, außer Kraft."""
import json

import pytest

from lotwise import db
from lotwise.kern import buchen
from lotwise.kern.ableitung import ableiten
from lotwise.kern.regeln import REGELN, regeln_json
from tests import referenz
from tests.muster.depot import dokument, kein_kurs, leere_db, papier, roh

MIO = 10**6
KAUF = {"art": "kauf", "isin": "ZZ00BSPL0001", "datum": "2026-03-02", "stueck": 10, "netto": 1000.0, "gebuehren": 10, "kurs": 99.0}


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "b.sqlite")
    papier(c, "ZZ00BSPL0001", "Beispiel AG", pid=1)
    papier(c, "ZZ00TOCH0002", "Tochter AG", pid=2)
    c.execute("INSERT INTO papier_kennung(kennung,typ,papier_id) VALUES ('ZZ00BSPLBR01','anrecht',1)")
    return c


def zaehle(con, tabelle="buchung"):
    return con.execute(f"SELECT count(*) FROM {tabelle}").fetchone()[0]


def zeile(con, bid):
    return {k: v for k, v in dict(con.execute("SELECT * FROM buchung WHERE id=?", (bid,)).fetchone()).items() if k != "erstellt"}


def test_regeln_speisen_pruefung_und_maske():
    assert set(REGELN) == {"kauf", "einlieferung", "wahldividende", "bezug", "abspaltung", "verkauf", "rueckgabe",
                           "rueckzahlung", "knockout", "auslieferung", "dividende", "ausschuettung", "kupon",
                           "kapitalrueckzahlung", "bezugsrecht", "sachdividende", "vorabpauschale", "thesaurierung",
                           "split", "kennungswechsel", "gebuehr", "steuer"}
    j = json.loads(json.dumps(regeln_json()))
    assert j["arten"]["kauf"]["pflicht"] == ["isin", "datum", "stueck", "netto"]
    assert j["arten"]["abspaltung"]["gruppe"] == "zugang" and "gegen_isin" in j["arten"]["abspaltung"]["pflicht"]
    assert j["felder"]["netto"]["typ"] == "betrag" and j["felder"]["stueck"]["typ"] == "stueck"
    assert all(f in j["felder"] for r in j["arten"].values() for f in r["pflicht"] + r["erlaubt"])


def test_pruefe_speichert_nichts(con):
    vorher = (zaehle(con), db.datenstand(con))
    p = buchen.pruefe(con, KAUF)
    assert p.gueltig and p.fehler == {} and p.treffer == [] and p.vorschau is None and p.ueberverkauf is None
    assert (zaehle(con), db.datenstand(con)) == vorher and p.datenstand == 0 and not con.in_transaction


@pytest.mark.parametrize("aenderung, feld", [({"stueck": None}, "stueck"), ({"netto": 1.005}, "netto"),
                                             ({"isin": "ZZ00UNBE0000"}, "isin"), ({"farbe": "rot"}, "farbe"),
                                             ({"datum": "02.03.2026"}, "datum"), ({"verh_z": 2}, "verh_z"),
                                             ({"art": "tausch"}, "art"), ({"stueck": -1}, "stueck")])
def test_pruefe_meldet_fehler_je_feld(con, aenderung, feld):
    b = {**KAUF, **aenderung}
    b = {k: v for k, v in b.items() if v is not None}
    p = buchen.pruefe(con, b)
    assert not p.gueltig and feld in p.fehler


def test_pruefe_verkauf_vorschau_und_ueberverkauf(con):
    roh(con, "kauf", "2025-01-10", id=640, stueck_e6=6 * MIO, netto_ct=61200)
    roh(con, "kauf", "2025-06-02", id=701, stueck_e6=4 * MIO, netto_ct=39840)
    p = buchen.pruefe(con, {"art": "verkauf", "isin": "ZZ00BSPL0001", "datum": "2026-03-02", "stueck": 8, "netto": 880.0})
    assert p.gueltig and p.ueberverkauf is None and p.folge == "fifo"
    assert p.vorschau == [{"tranche_id": 640, "kaufdatum": "2025-01-10", "stueck": 6, "einstand_anteil": 612.00, "erloes_anteil": 660.00, "gewinn": 48.00},
                          {"tranche_id": 701, "kaufdatum": "2025-06-02", "stueck": 2, "einstand_anteil": 199.20, "erloes_anteil": 220.00, "gewinn": 20.80}]
    p = buchen.pruefe(con, {"art": "verkauf", "isin": "ZZ00BSPL0001", "datum": "2026-03-02", "stueck": 12, "netto": 1320.0})
    assert p.gueltig and p.ueberverkauf == {"fehlend": 2}


def test_pruefe_warnt_vor_vorhandener_buchung(con):
    b = roh(con, "kauf", "2026-03-03", stueck_e6=10 * MIO, netto_ct=100050)
    dokument(con, 5)
    con.execute("INSERT INTO beleg_bezug(buchung_id,dokument_id,rolle) VALUES (?,5,'haupt')", (b,))
    p = buchen.pruefe(con, KAUF)
    assert p.gueltig and [(t["buchung_id"], t["mit_beleg"], t["abstand_tage"], t["stufe"]) for t in p.treffer] == [(b, True, 1, "passt")]


def test_pruefe_einstand_vorschlag(con):
    p = buchen.pruefe(con, {"art": "einlieferung", "isin": "ZZ00BSPL0001", "datum": "2017-03-15", "stueck": 25,
                            "einstand_quelle": "marktwert"}, kurs_eur=lambda p, d: 14.3058)
    assert p.einstand_vorschlag == {"wert": 357.65, "quelle": "marktwert", "kurs_vom": "2017-03-15"}


def test_anlegen_hand_kauf(con):
    bid = buchen.anlegen(con, KAUF)
    r = zeile(con, bid)
    assert (r["quelle"], r["stueck_e6"], r["netto_ct"], r["gebuehren_ct"], r["einstand_quelle"], r["herkunft"]) == (
        "hand", 10 * MIO, 100000, 1000, "eigen", "kauf")
    assert db.datenstand(con) == 1 and zaehle(con, "korrektur") == 0
    t = ableiten(con, kein_kurs).tranchen[0]
    assert t["id"] == bid and t["herkunft"] == "ohne_beleg" and t["ohne_beleg"]


def test_anlegen_ueber_papier_kennung(con):
    bid = buchen.anlegen(con, {"art": "bezugsrecht", "isin": "ZZ00BSPLBR01", "datum": "2026-03-02", "netto": 12.5, "unterart": "verkauf"})
    assert zeile(con, bid)["papier_id"] == 1 and zeile(con, bid)["brutto_ct"] == 1250


def test_anlegen_veralteter_datenstand_wird_nicht_gespeichert(con):
    p = buchen.pruefe(con, KAUF)
    buchen.anlegen(con, {**KAUF, "datum": "2026-01-02"})
    with pytest.raises(buchen.Konflikt) as f:
        buchen.anlegen(con, KAUF, datenstand=p.datenstand)
    assert f.value.grund == "veraltet" and zaehle(con) == 1
    buchen.anlegen(con, KAUF, datenstand=db.datenstand(con))
    assert zaehle(con) == 2


def test_anlegen_ueberverkauf_abgelehnt(con):
    buchen.anlegen(con, KAUF)
    with pytest.raises(buchen.Konflikt) as f:
        buchen.anlegen(con, {"art": "verkauf", "isin": "ZZ00BSPL0001", "datum": "2026-04-01", "stueck": 11, "netto": 1200})
    assert f.value.grund == "ueberverkauf" and zaehle(con) == 1 and db.datenstand(con) == 1


def test_anlegen_ueberverkauf_spaeter_pruefen(con):
    # Einlesen prüft erst am Ende eines Uploads; ein schon bestehender Überverkauf blockiert nichts
    bid = buchen.anlegen(con, {"art": "verkauf", "isin": "ZZ00BSPL0001", "datum": "2026-04-01", "stueck": 11, "netto": 1200},
                         ueberverkauf_pruefen=False)
    assert buchen.ueberverkauf(con) == {bid: 11 * MIO}
    buchen.anlegen(con, {"art": "dividende", "isin": "ZZ00BSPL0001", "datum": "2026-05-01", "netto": 5})


def test_anlegen_ungueltig(con):
    with pytest.raises(buchen.Regelverstoss) as f:
        buchen.anlegen(con, {**KAUF, "stueck": 0})
    assert "stueck" in f.value.felder and zaehle(con) == 0 and db.datenstand(con) == 0


def test_anlegen_marktwert_einstand_einmal_gespeichert(con):
    bid = buchen.anlegen(con, {"art": "einlieferung", "isin": "ZZ00BSPL0001", "datum": "2017-03-15", "stueck": 25,
                               "einstand_quelle": "marktwert"}, kurs_eur=lambda p, d: 14.3058)
    assert zeile(con, bid)["netto_ct"] == 35765  # 25 x 14,3058 = 357,645 -> half-up 357,65
    ohne = buchen.anlegen(con, {"art": "einlieferung", "isin": "ZZ00BSPL0001", "datum": "2017-03-15", "stueck": 2,
                                "einstand_quelle": "marktwert"}, kurs_eur=kein_kurs)
    assert zeile(con, ohne)["netto_ct"] is None
    assert [tuple(r) for r in con.execute("SELECT art, schluessel, buchung_id FROM pruefpunkt")] == [
        ("einstand_offen", f"einstand_offen:buchung:{ohne}", ohne)]
    assert buchen.marktwert_festschreiben(con, lambda p, d: 10.0) == [ohne]
    assert zeile(con, ohne)["netto_ct"] == 2000
    assert con.execute("SELECT status FROM pruefpunkt").fetchone()[0] == "erledigt"
    assert ableiten(con, kein_kurs).tranchen[1]["korrigiert"] == []


def test_kurs_fehlt_fuer_immer_depotgewinn_steigt_nicht(con):
    buchen.anlegen(con, KAUF)
    vorher = referenz.rechne(ableiten(con, kein_kurs).tranchen, {"ZZ00BSPL0001": 120.0}, "2026-12-15")
    buchen.anlegen(con, {"art": "einlieferung", "isin": "ZZ00BSPL0001", "datum": "2026-05-04", "stueck": 50,
                         "einstand_quelle": "marktwert"}, kurs_eur=kein_kurs)
    nachher = referenz.rechne(ableiten(con, kein_kurs).tranchen, {"ZZ00BSPL0001": 120.0}, "2026-12-15")
    assert nachher == vorher


def test_anlegen_mit_bezuegen(con):
    dokument(con, 7, schluessel=["abr:4711"])
    bid = buchen.anlegen(con, {**KAUF, "quelle": "import"}, bezuege=[{"dokument_id": 7, "extrakt_id": 7}])
    assert con.execute("SELECT rolle FROM beleg_bezug WHERE buchung_id=?", (bid,)).fetchone()[0] == "haupt"
    assert con.execute("SELECT buchung_id FROM beleg_schluessel").fetchone()[0] == bid
    assert con.execute("SELECT zustand FROM dokument WHERE id=7").fetchone()[0] == "gebucht"
    assert zeile(con, bid)["einstand_quelle"] == "abrechnung"
    assert ableiten(con, kein_kurs).tranchen[0]["beleg"] == "dok/7"


def test_korrektur_und_ruecknahme_ergeben_gleichen_stand(con):
    bid = buchen.anlegen(con, KAUF)
    vor_zeile, vor = zeile(con, bid), ableiten(con, kein_kurs)
    ids = buchen.korrigieren(con, bid, {"netto": 1012.5}, "Kaufbeleg gefunden")
    r = zeile(con, bid)
    assert (r["netto_ct"], r["einstand_quelle"]) == (101250, "eigen") and len(ids) == 1
    assert ableiten(con, kein_kurs).tranchen[0]["korrigiert"] == ["netto"]
    buchen.ruecknehmen(con, ids[0], "Tippfehler")
    assert zeile(con, bid) == vor_zeile and ableiten(con, kein_kurs) == vor


def test_eigener_einstand_setzt_quelle_eigen_und_ruecknahme_nimmt_beides_zurueck(con):
    bid = buchen.anlegen(con, {**KAUF, "quelle": "import"})
    vor_zeile, vor = zeile(con, bid), ableiten(con, kein_kurs)
    ids = buchen.korrigieren(con, bid, {"netto": 1012.5}, None)
    assert zeile(con, bid)["einstand_quelle"] == "eigen" and len(ids) == 2
    assert con.execute("SELECT grund FROM korrektur WHERE id=?", (ids[0],)).fetchone()[0] == "eigene Angabe"
    buchen.ruecknehmen(con, ids[0])
    assert zeile(con, bid) == vor_zeile and ableiten(con, kein_kurs) == vor


def test_eingegrenztes_datum_wird_geleert_frueheres_datum_erlaubt(con):
    bid = roh(con, "einlieferung", "2017-03-15", datum_von="2017-01-02", datum_bis="2017-04-28", stueck_e6=MIO, netto_ct=100,
              einstand_quelle="marktwert")
    ids = buchen.korrigieren(con, bid, {"datum": "2016-09-06"}, "Depotauszug gefunden")
    r = zeile(con, bid)
    assert (r["datum"], r["datum_von"], r["datum_bis"]) == ("2016-09-06", None, None) and len(ids) == 3


def test_fifo_folgt_dem_korrigierten_kaufdatum(con):
    a = buchen.anlegen(con, KAUF)
    b = buchen.anlegen(con, {**KAUF, "datum": "2026-03-05"})
    buchen.anlegen(con, {"art": "verkauf", "isin": "ZZ00BSPL0001", "datum": "2026-04-01", "stueck": 10, "netto": 1100})
    buchen.korrigieren(con, a, {"datum": "2026-03-09"}, "Datum laut Beleg")
    assert {t["id"]: t["rest"] for t in ableiten(con, kein_kurs).tranchen} == {a: 10, b: 0}


def test_korrektur_mit_neuem_ueberverkauf_abgelehnt(con):
    a = buchen.anlegen(con, KAUF)
    buchen.anlegen(con, {"art": "verkauf", "isin": "ZZ00BSPL0001", "datum": "2026-04-01", "stueck": 10, "netto": 1100})
    vorher = zeile(con, a)
    with pytest.raises(buchen.Konflikt) as f:
        buchen.korrigieren(con, a, {"stueck": 8}, "x")
    assert f.value.grund == "ueberverkauf" and zeile(con, a) == vorher and zaehle(con, "korrektur") == 0
    with pytest.raises(buchen.Konflikt):
        buchen.ausser_kraft(con, a, "versehentlich")
    with pytest.raises(buchen.Regelverstoss):
        buchen.korrigieren(con, a, {"netto": -5}, "x")


def test_ausser_kraft_und_wieder_in_kraft(con):
    buchen.anlegen(con, KAUF)
    d = buchen.anlegen(con, {"art": "dividende", "isin": "ZZ00BSPL0001", "datum": "2026-05-04", "netto": 7.5})
    vor = ableiten(con, kein_kurs)
    (k,) = buchen.ausser_kraft(con, d, "doppelt erfasst")
    assert ableiten(con, kein_kurs).tranchen[0]["ertraege"] == [] and zeile(con, d)["aktiv"] == 0
    buchen.ruecknehmen(con, k, "doch richtig")
    assert ableiten(con, kein_kurs) == vor


def test_ruecknahme_nach_spaeterer_korrektur_ist_konflikt(con):
    bid = buchen.anlegen(con, KAUF)
    (k1,) = buchen.korrigieren(con, bid, {"notiz": "Sparplan"}, "x")
    buchen.korrigieren(con, bid, {"notiz": "Einmalkauf"}, "x")
    with pytest.raises(buchen.Konflikt) as f:
        buchen.ruecknehmen(con, k1, "x")
    assert f.value.grund == "spaetere_korrektur"


def test_unbekannte_buchung(con):
    with pytest.raises(buchen.NichtGefunden):
        buchen.korrigieren(con, 999, {"notiz": "x"}, "x")
    with pytest.raises(buchen.NichtGefunden):
        buchen.ruecknehmen(con, 999, "x")


def test_als_api_gleiche_form_wie_eingabe(con):
    bid = buchen.anlegen(con, KAUF)
    a = buchen.als_api(con, bid)
    assert {k: a[k] for k in KAUF} == KAUF
    assert (a["id"], a["quelle"], a["aktiv"], a["belege"], a["korrekturen"], a["depot"]) == (bid, "hand", True, [], 0, "eigen")
    assert set(a) >= {"verh_z", "verh_n", "gegen_isin", "gehoert_zu", "storno_von", "ersetzt_durch", "einheit", "beleg_erwartet"}


def test_papier_aendern_als_korrektur(con):
    (k,) = buchen.papier_aendern(con, 1, {"name": "Beispiel SE"}, "Umfirmierung")
    assert con.execute("SELECT name FROM papier WHERE id=1").fetchone()[0] == "Beispiel SE"
    buchen.ruecknehmen(con, k, "x")
    assert con.execute("SELECT name FROM papier WHERE id=1").fetchone()[0] == "Beispiel AG"


# --- Höchstlängen freier Texte ---

def test_zu_lange_texte_abgewiesen(con):
    lang = "x" * 2001
    assert buchen.pruefe(con, {**KAUF, "notiz": lang}).fehler == {"notiz": "höchstens 2.000 Zeichen"}
    with pytest.raises(buchen.Regelverstoss) as e:
        buchen.anlegen(con, {**KAUF, "notiz": lang})
    assert "notiz" in e.value.felder
    bid = buchen.anlegen(con, {**KAUF, "notiz": lang[:2000]})
    for tun, feld in ((lambda: buchen.korrigieren(con, bid, {"notiz": lang}), "notiz"),
                      (lambda: buchen.korrigieren(con, bid, {"notiz": "kurz"}, "g" * 501), "grund"),
                      (lambda: buchen.ausser_kraft(con, bid, "g" * 501), "grund"),
                      (lambda: buchen.papier_aendern(con, 1, {"name": "n" * 201}), "name"),
                      (lambda: buchen.papier_aendern(con, 1, {"notiz": lang}), "notiz"),
                      (lambda: buchen.papier_aendern(con, 1, {"branche": "b" * 101}), "branche")):
        with pytest.raises(buchen.Regelverstoss) as e:
            tun()
        assert list(e.value.felder) == [feld]


def test_vorhandener_langer_text_bleibt_und_stoert_nicht(con):
    alt = "y" * 5000
    bid = buchen.anlegen(con, KAUF)
    con.execute("UPDATE buchung SET notiz = ? WHERE id = ?", (alt, bid))
    con.execute("UPDATE papier SET notiz = ? WHERE id = 1", (alt,))
    k = buchen.korrigieren(con, bid, {"notiz": alt, "zeit": "10:00"})          # die Maske schickt die Notiz unverändert mit
    assert zeile(con, bid)["notiz"] == alt and zeile(con, bid)["zeit"] == "10:00:00"
    k = buchen.korrigieren(con, bid, {"notiz": "kurz"})
    buchen.ruecknehmen(con, k[0])
    assert zeile(con, bid)["notiz"] == alt
    buchen.papier_aendern(con, 1, {"notiz": alt, "branche": "Handel"})


def test_text_aus_einem_beleg_wird_gekuerzt_statt_abgewiesen(con):
    bid = buchen.anlegen(con, {**KAUF, "quelle": "import", "notiz": "x" * 3000})
    assert len(zeile(con, bid)["notiz"]) == 2000 and zeile(con, bid)["notiz"].endswith("…")


def test_an_eine_volle_notiz_angehaengter_text_bleibt_vollstaendig(con):
    assert buchen.notiz_dazu(None, "neu") == "neu" and buchen.notiz_dazu("alt", "neu") == "alt | neu"
    n = buchen.notiz_dazu("x" * 2000, "neu")
    assert len(n) == 2000 and n.endswith("… | neu")


@pytest.mark.parametrize("art", ["einlieferung", "auslieferung"])
def test_ruecknahme_des_werts_stellt_die_frage_wieder(con, art):
    """Ist der Betrag nach der Rücknahme wieder leer, fragt die Prüfliste wieder danach; ein Ignorieren des Nutzers bleibt."""
    buchen.anlegen(con, {**KAUF, "datum": "2025-01-02"})
    bid = buchen.anlegen(con, {"art": art, "isin": KAUF["isin"], "datum": "2026-02-10", "stueck": 1})

    def frage():
        return con.execute("SELECT status, loesung, erledigt IS NULL FROM pruefpunkt WHERE buchung_id = ?", (bid,)).fetchall()
    assert [tuple(r) for r in frage()] == [("offen", None, 1)]
    k = buchen.korrigieren(con, bid, {"netto": 100}, "laut Unterlage")[0]
    assert frage()[0][0] == "erledigt"
    k2 = buchen.korrigieren(con, bid, {"netto": 120}, "besser gelesen")[0]
    buchen.ruecknehmen(con, k2)
    assert frage()[0][0] == "erledigt"                                         # noch ein Betrag da: keine Frage
    zurueck = buchen.ruecknehmen(con, k)[0]
    assert zeile(con, bid)["netto_ct"] is None and [tuple(r) for r in frage()] == [("offen", None, 1)]
    buchen.ruecknehmen(con, zurueck)                                           # die Rücknahme zurück: der Betrag gilt wieder
    assert zeile(con, bid)["netto_ct"] is not None and frage()[0][0] == "erledigt"
    con.execute("UPDATE pruefpunkt SET loesung = 'ignorieren' WHERE buchung_id = ?", (bid,))
    letzte = con.execute("SELECT max(id) FROM korrektur WHERE zu_korrektur IS NULL").fetchone()[0]
    buchen.ruecknehmen(con, letzte)
    assert frage()[0][1] == "ignorieren"

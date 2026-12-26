"""Splits von selbst buchen: nur wenn die Kursquelle Tag und Verhältnis nennt und die Depotauszüge davor und danach genau dieses
Verhältnis bestätigen. Zu demselben Split gibt es höchstens eine Frage, und die Rücknahme stellt sie wieder her. Nur erfundene Daten."""
import json

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import antworten, datei_gesamt
from lotwise.kern import buchen
from lotwise.kurse import festlegung, quellen, splits
from tests.muster.depot import bezug, dokument, papier, roh
from tests.test_kurse_quellen import HEUTE, Netz, Schlaf, chart

MIO = 10**6
ISIN, TAG = "ZZ00SELB0001", "2026-05-10"
VOR, NACH = "2026-03-31", "2026-06-30"


@pytest.fixture
def c(tmp_path):
    env = ms.umgebung(tmp_path, basis_url="http://testserver", muster=False)
    with TestClient(ms.app(env), base_url="http://testserver", headers=ms.kopfzeilen(env)) as c:
        c.con = db.oeffnen(ms.datenbank(env))
        yield c
        c.con.close()


@pytest.fixture
def con(c):
    return c.con


def eigen(con):
    return con.execute("SELECT id FROM depot ORDER BY rowid LIMIT 1").fetchone()[0]


def kauf(con, stueck=10, tag="2026-01-05", pid=1, nr=700, depot=None):
    b = roh(con, "kauf", tag, papier_id=pid, stueck_e6=round(stueck * MIO), netto_ct=100000, depot=depot or eigen(con))
    dokument(con, nr)
    bezug(con, b, nr)
    return b


def auszug(con, nr, tag, stueck, pid=1, isin=ISIN, depot=None):
    if not con.execute("SELECT 1 FROM dokument WHERE id = ?", (nr,)).fetchone():
        dokument(con, nr)
    con.execute("UPDATE dokument SET belegart = 'kundenreporting' WHERE id = ?", (nr,))
    con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, stueck_e6)
                   VALUES (?,?,?,?,?,?,?)""", (depot or eigen(con), tag, nr, pid, pid, isin, round(stueck * MIO)))


def meldung(con, z=4, n=1, tag=TAG, pid=1):
    """So legt der Kursabruf die Frage an."""
    return con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                          VALUES ('kapitalmassnahme', 'split', ?, ?, 'Yahoo meldet einen Split; Split buchen?', ?)""",
                       (f"kapitalmassnahme:split:{pid}:{tag}", pid, json.dumps({"datum": tag, "z": z, "n": n}))).lastrowid


def bestand(con, vorher=10, nachher=40, stueck=10):
    papier(con, ISIN, pid=1, kursquelle="yahoo", symbol="SELB.DE", art="Aktie", name="Selbstwerk AG")
    kauf(con, stueck)
    if vorher is not None:
        auszug(con, 901, VOR, vorher)
    if nachher is not None:
        auszug(con, 902, NACH, nachher)


def lauf(con):
    con.commit()
    db.schreibe(con, lambda c: None)


def gebucht(con, aktiv=1):
    return [tuple(r) for r in con.execute("SELECT datum, verh_z, verh_n FROM buchung WHERE art = 'split' AND aktiv = ? ORDER BY datum", (aktiv,))]


def offen(con):
    return sorted((a, u) for a, u in con.execute("SELECT art, unterart FROM pruefpunkt WHERE status = 'offen'"))


SPLITFRAGE = [("kapitalmassnahme", "split")]


# ---------- Wann von selbst ----------
def test_bestaetigter_split_wird_von_selbst_gebucht(con):
    bestand(con)
    f = meldung(con)
    lauf(con)
    assert gebucht(con) == [(TAG, 4, 1)] and offen(con) == []
    p = con.execute("SELECT status, loesung, daten FROM pruefpunkt WHERE id = ?", (f,)).fetchone()
    s = json.loads(p["daten"])["selbst"]
    assert (p["status"], p["loesung"]) == ("erledigt", splits.SELBST) and (s["davor"], s["danach"]) == (VOR, NACH)
    assert {r[0] for r in con.execute("SELECT status FROM abgleich")} == {"ok"}
    assert {tuple(r) for r in con.execute("SELECT dokument_id, rolle FROM beleg_bezug WHERE buchung_id = ?", (s["buchung"],))} == \
        {(901, "bestaetigung"), (902, "bestaetigung")}
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE art = 'bestand_abweichung'").fetchone()        # auch keine kurz aufgetauchte
    lauf(con)
    assert len(gebucht(con)) == 1


def test_kursabruf_und_auszuege_ergeben_die_buchung_ohne_frage(con):
    bestand(con)
    con.commit()
    netz = Netz({"SELB.DE": chart("SELB.DE", [("2026-05-08", 25.0), ("2026-05-11", 25.2)], splits=[("2026-05-11", 4, 1)])})
    quellen.lauf(con, netz, schlafen=Schlaf(), heute=HEUTE)
    assert gebucht(con) == [("2026-05-11", 4, 1)] and offen(con) == []
    quellen.lauf(con, netz, schlafen=Schlaf(), heute=HEUTE)
    assert len(gebucht(con)) == 1 and offen(con) == []


def test_zusammenlegung_und_krummes_verhaeltnis(con):
    bestand(con, 30, 3, 30)
    meldung(con, 1, 10)
    papier(con, "ZZ00SELB0002", pid=2)
    kauf(con, 10, pid=2, nr=710)
    auszug(con, 901, VOR, 10, 2, "ZZ00SELB0002")
    auszug(con, 902, NACH, 15, 2, "ZZ00SELB0002")
    meldung(con, 3, 2, pid=2)
    lauf(con)
    assert sorted(gebucht(con)) == [(TAG, 1, 10), (TAG, 3, 2)] and offen(con) == []


def test_kette_von_zwei_splits(con):
    papier(con, ISIN, pid=1)
    kauf(con, 8, "2013-01-05")
    for nr, tag, st in ((951, "2013-12-31", 8), (952, "2015-12-31", 18), (953, "2017-12-31", 66)):
        auszug(con, nr, tag, st)
    meldung(con, 11, 3, "2016-06-10")
    meldung(con, 9, 4, "2014-06-10")
    lauf(con)
    assert gebucht(con) == [("2014-06-10", 9, 4), ("2016-06-10", 11, 3)] and offen(con) == []


def test_vorhandene_bruchstuecke_vervielfachen_sich_genau(con):
    bestand(con, 10.125, 40.5, 10.125)
    meldung(con)
    lauf(con)
    assert gebucht(con) == [(TAG, 4, 1)]


# ---------- Wann weiter Frage ----------
@pytest.mark.parametrize("vorher, nachher", [(None, 40), (10, None), (10, 30), (10, 41), (9, 36)])
def test_ohne_genaue_bestaetigung_bleibt_es_eine_frage(con, vorher, nachher):
    bestand(con, vorher, nachher)
    meldung(con)
    lauf(con)
    assert gebucht(con) == [] and ("kapitalmassnahme", "split") in offen(con)


@pytest.mark.parametrize("z, n, vorher, nachher", [(3, 2, 15, 22.5), (1, 10, 25, 2.5), (3, 2, 15, 22)])
def test_bruchstuecke_bleiben_eine_frage(con, z, n, vorher, nachher):
    bestand(con, vorher, nachher, vorher)
    meldung(con, z, n)
    lauf(con)
    assert gebucht(con) == [] and ("kapitalmassnahme", "split") in offen(con)


@pytest.mark.parametrize("tag", ["2026-04-10", "2026-06-10"])
def test_bewegung_zwischen_den_auszuegen_bleibt_eine_frage(con, tag):
    """Zugang und Abgang heben sich auf: Das Verhältnis stimmt, aber es gab eine Bewegung."""
    bestand(con)
    d = eigen(con)
    roh(con, "kauf", tag, stueck_e6=5 * MIO, netto_ct=5000, depot=d)
    roh(con, "verkauf", tag, zeit="18:00:00", stueck_e6=5 * MIO, netto_ct=5000, depot=d)
    meldung(con)
    lauf(con)
    assert gebucht(con) == [] and offen(con) == SPLITFRAGE


def test_offene_kontozeile_zu_einem_kauf_dazwischen_bleibt_eine_frage(con):
    bestand(con)
    con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, text, daten) VALUES ('beleg_fehlt', 'kauf', 'beleg_fehlt:dok:1:1', 'Kauf ohne Beleg', ?)""",
                (json.dumps({"umsatz": {"isin": ISIN, "buchungstag": "2026-04-20", "valuta": "2026-04-22", "betrag": "-900.00"}}),))
    meldung(con)
    lauf(con)
    assert gebucht(con) == []


@pytest.mark.parametrize("art", ["abspaltung", "kennungswechsel"])
def test_abspaltung_oder_umtausch_am_selben_tag_bleibt_eine_frage(con, art):
    bestand(con)
    papier(con, "ZZ00SELB0002", pid=2)
    d = eigen(con)
    if art == "abspaltung":
        roh(con, art, TAG, papier_id=2, gegen_papier_id=1, stueck_e6=2 * MIO, netto_ct=0, depot=d)
    else:
        roh(con, art, TAG, papier_id=2, gegen_papier_id=1, verh_z=1, verh_n=1, depot=d)
    meldung(con)
    lauf(con)
    assert gebucht(con) == [] and ("kapitalmassnahme", "split") in offen(con)


@pytest.mark.parametrize("unterart, art, bucht", [("ankuendigung", "stockdividende", False),
                                                  ("unechter_split", None, False), ("split_verdacht", None, False)])
def test_andere_offene_massnahme_im_selben_zeitraum(con, unterart, art, bucht):
    bestand(con)
    con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kapitalmassnahme', ?, 'x:1', 1, 'Frage', ?)",
                (unterart, json.dumps({"tag": TAG, **({"art": art} if art else {})})))
    meldung(con)
    lauf(con)
    assert bool(gebucht(con)) == bucht


def test_verdacht_ausserhalb_des_zeitraums_stoert_nicht(con):
    bestand(con)
    con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kapitalmassnahme', 'split_verdacht', 'x:1', 1, 'Frage', ?)",
                (json.dumps({"tag": "2026-09-10"}),))
    meldung(con)
    lauf(con)
    assert gebucht(con) == [(TAG, 4, 1)]


def test_fast_eins_zu_eins_ist_kein_split(con):
    bestand(con, 100, 105, 100)
    meldung(con, 21, 20)
    lauf(con)
    assert gebucht(con) == []


@pytest.mark.parametrize("unterart", ["waehrungswechsel", "einheitenwechsel", "anderes_papier"])
def test_offene_frage_zu_den_kursen_haelt_auf(con, unterart):
    bestand(con)
    f = con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text) VALUES ('kurs_unplausibel', ?, 'k:1', 1, 'Frage')",
                    (unterart,)).lastrowid
    meldung(con)
    lauf(con)
    assert gebucht(con) == [] and ("kapitalmassnahme", "split") in offen(con)
    con.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst' WHERE id = ?", (f,))
    lauf(con)
    assert gebucht(con) == [(TAG, 4, 1)]


def test_andere_waehrung_der_quelle_erst_nach_der_antwort(con):
    """Die Quelle meldet Split und andere Währung zugleich: erst die Antwort zur Währung, dann der Split."""
    bestand(con)
    con.commit()
    netz = Netz({"SELB.DE": chart("SELB.DE", [("2026-05-08", 25.0), ("2026-05-11", 25.2)], waehrung="USD", splits=[("2026-05-11", 4, 1)])})
    quellen.lauf(con, netz, schlafen=Schlaf(), heute=HEUTE)
    frage = con.execute("SELECT id FROM pruefpunkt WHERE unterart = 'waehrungswechsel' AND status = 'offen'").fetchone()
    assert frage and gebucht(con) == []
    antworten.antworten(con, frage[0], "waehrung_neu")
    assert festlegung.ANTWORTEN and gebucht(con) == []
    quellen.lauf(con, netz, schlafen=Schlaf(), heute=HEUTE)
    assert gebucht(con) == [("2026-05-11", 4, 1)]


# ---------- Mehrere Depots ----------
def zweites_depot(con, stueck, *staende):
    con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zweit', 'Zweitdepot', '[]')")
    kauf(con, stueck, nr=720, depot="zweit")
    for nr, tag, st in staende:
        auszug(con, nr, tag, st, depot="zweit")


@pytest.mark.parametrize("staende, bucht", [([(911, VOR, 6), (912, NACH, 24)], True), ([], True), ([(911, VOR, 6), (912, NACH, 6)], False),
                                            ([(911, VOR, 6), (912, NACH, 20)], False)])
def test_kein_depot_darf_widersprechen(con, staende, bucht):
    bestand(con)
    zweites_depot(con, 6, *staende)
    meldung(con)
    lauf(con)
    assert bool(gebucht(con)) == bucht


# ---------- Eine Maßnahme, eine Frage ----------
def test_nur_eine_frage_wenn_beide_denselben_split_nennen(c, con):
    bestand(con, None, 40)
    f = meldung(con)
    lauf(con)
    assert offen(con) == SPLITFRAGE
    zeile = next(p for p in c.get(f"/api/abgleich?stichtag={NACH}").json()["positionen"] if p["isin"] == ISIN)
    assert zeile["status"] == "abweichung" and zeile["pruefpunkt_id"] == f          # der Vergleich führt zur gemeinsamen Frage


def test_krummes_verhaeltnis_fragt_nicht_zusaetzlich_nach_einem_eingang(con):
    bestand(con, None, 15)
    meldung(con, 3, 2)
    lauf(con)
    assert offen(con) == SPLITFRAGE


def test_frage_aus_dem_bestand_geht_in_der_meldung_auf(con):
    bestand(con, None, 40)
    lauf(con)
    assert offen(con) == [("bestand_abweichung", None)]
    meldung(con)
    lauf(con)
    assert offen(con) == SPLITFRAGE


def test_spaeterer_auszug_erledigt_die_offene_frage(con):
    bestand(con, 10, None)
    meldung(con)
    lauf(con)
    assert offen(con) == SPLITFRAGE
    auszug(con, 902, NACH, 40)
    lauf(con)
    assert gebucht(con) == [(TAG, 4, 1)] and offen(con) == []


def test_anderes_verhaeltnis_bleibt_eine_eigene_frage(con):
    bestand(con, None, 20)
    meldung(con)
    lauf(con)
    assert offen(con) == [("bestand_abweichung", None), *SPLITFRAGE]


def test_nicht_verwendete_meldung_fragt_nicht_ueber_den_bestand_weiter(con):
    bestand(con, None, 40)
    f = meldung(con)
    lauf(con)
    antworten.antworten(con, f, "ignorieren")
    assert offen(con) == []
    antworten.wieder_oeffnen(con, [f])
    assert offen(con) == SPLITFRAGE


def test_quelle_verschiebt_den_tag_und_fragt_nicht_noch_einmal(con):
    bestand(con, None, None)
    con.commit()
    for tag in ("2026-05-11", "2026-05-12"):
        quellen.lauf(con, Netz({"SELB.DE": chart("SELB.DE", [("2026-05-08", 25.0), ("2026-05-11", 25.2)], splits=[(tag, 4, 1)])}), schlafen=Schlaf(), heute=HEUTE)
    assert offen(con) == SPLITFRAGE


# ---------- Rückweg ----------
def test_zuruecknehmen_stellt_die_frage_wieder_her(c, con):
    bestand(con)
    f = meldung(con)
    lauf(con)
    p = next(x for x in c.get("/api/pruefliste?status=alle").json()["pruefpunkte"] if x["id"] == f)
    assert p["wieder_oeffenbar"] and p["loesung"] == splits.SELBST
    r = c.post("/api/pruefliste/wieder_oeffnen", json={"ids": [f]})
    assert r.status_code == 200 and r.json()["pruefpunkte"][0]["status"] == "offen"
    assert gebucht(con) == [] and gebucht(con, 0) == [(TAG, 4, 1)] and offen(con) == SPLITFRAGE
    lauf(con)
    assert gebucht(con) == [] and offen(con) == SPLITFRAGE                 # nicht gleich wieder von selbst
    antworten.antworten(con, f, "wie_vorschlag")
    assert gebucht(con) == [(TAG, 4, 1)] and offen(con) == []
    assert con.execute("SELECT loesung FROM pruefpunkt WHERE id = ?", (f,)).fetchone()[0] == "wie_vorschlag"


def test_ruecknahme_der_buchung_auf_anderem_weg(con):
    bestand(con)
    f = meldung(con)
    lauf(con)
    b = con.execute("SELECT id FROM buchung WHERE art = 'split'").fetchone()[0]
    k = buchen.ausser_kraft(con, b, "stimmt nicht")
    assert offen(con) == SPLITFRAGE and gebucht(con) == []
    buchen.ruecknehmen(con, k[0])
    assert offen(con) == [] and gebucht(con) == [(TAG, 4, 1)]
    antworten.wieder_oeffnen(con, [f])
    assert offen(con) == SPLITFRAGE and gebucht(con) == []


def test_ruecknahme_mit_spaeterem_verkauf_aendert_nichts(con):
    bestand(con)
    f = meldung(con)
    lauf(con)
    db.schreibe(con, lambda x: roh(x, "verkauf", "2026-07-10", stueck_e6=30 * MIO, netto_ct=5000, depot=eigen(x)))
    with pytest.raises(buchen.Konflikt) as e:
        antworten.wieder_oeffnen(con, [f])
    assert e.value.grund == "ueberverkauf" and gebucht(con) == [(TAG, 4, 1)] and offen(con) == []


# ---------- Vorhandenes bleibt ----------
@pytest.mark.parametrize("loesung", ["ignorieren", "erledigt"])
def test_beantwortete_frage_bleibt_beantwortet(con, loesung):
    bestand(con)
    f = meldung(con)
    con.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = ? WHERE id = ?", (loesung, f))
    lauf(con)
    assert gebucht(con) == [] and con.execute("SELECT loesung FROM pruefpunkt WHERE id = ?", (f,)).fetchone()[0] == loesung


def test_antwort_zur_abweichung_wird_nicht_ueberstimmt(con):
    bestand(con)
    lauf(con)
    f = con.execute("SELECT id FROM pruefpunkt WHERE art = 'bestand_abweichung' AND status = 'offen'").fetchone()[0]
    antworten.antworten(con, f, "ignorieren")
    meldung(con)
    lauf(con)
    assert gebucht(con) == [] and offen(con) == SPLITFRAGE


def test_schon_gebuchter_split_wird_nicht_verdoppelt(con):
    bestand(con)
    roh(con, "split", "2026-05-12", verh_z=4, verh_n=1, depot=eigen(con))
    f = meldung(con)
    lauf(con)
    assert gebucht(con) == [("2026-05-12", 4, 1)] and con.execute("SELECT loesung FROM pruefpunkt WHERE id = ?", (f,)).fetchone()[0] == "von selbst"


@pytest.mark.parametrize("zurueck", [False, True])
def test_eingespielter_export_loest_nichts_noch_einmal_aus(con, tmp_path, zurueck):
    bestand(con)
    f = meldung(con)
    lauf(con)
    if zurueck:
        antworten.wieder_oeffnen(con, [f])
    ziel = db.oeffnen(tmp_path / "ziel.sqlite")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    for _ in range(2):
        db.schreibe(ziel, lambda c: None)
        assert (gebucht(ziel), gebucht(ziel, 0), offen(ziel)) == (gebucht(con), gebucht(con, 0), offen(con))
    if not zurueck:
        antworten.wieder_oeffnen(ziel, [f])
        assert gebucht(ziel) == [] and offen(ziel) == SPLITFRAGE
    ziel.close()


# ---------- Sichtbar ----------
def test_papier_und_depot_nennen_den_von_selbst_gebuchten_split(c, con):
    bestand(con)
    f = meldung(con)
    lauf(con)
    soll = {"frage_id": f, "davor": VOR, "danach": NACH, "dokument_id": 902}
    assert c.get(f"/api/papiere/{ISIN}").json()["splits"] == [{"datum": TAG, "z": 4, "n": 1, "von_selbst": soll}]
    assert c.get("/api/depot").json()["splits"][ISIN] == [{"datum": TAG, "z": 4, "n": 1, "von_selbst": soll}]
    b = next(x for x in c.get(f"/api/buchungen?isin={ISIN}").json()["buchungen"] if x["art"] == "split")
    assert b["notiz"] == "Von selbst gebucht, bestätigt durch den Depotauszug vom 30.06.2026."


def _ohne_feld(con, f, feld):
    con.execute("UPDATE pruefpunkt SET daten = json_remove(daten, ?) WHERE id = ?", (f"$.selbst.{feld}", f))
    con.commit()


@pytest.mark.parametrize("feld", ["davor", "danach", "dokument"])
@pytest.mark.parametrize("zurueck", [False, True])
def test_unvollstaendige_angaben_werden_beim_einspielen_abgelehnt(con, tmp_path, zurueck, feld):
    bestand(con)
    f = meldung(con)
    lauf(con)
    if zurueck:
        antworten.wieder_oeffnen(con, [f])
    _ohne_feld(con, f, feld)
    ziel = db.oeffnen(tmp_path / "ziel.sqlite")
    with pytest.raises(buchen.Regelverstoss):
        datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    assert not ziel.execute("SELECT 1 FROM buchung").fetchone()
    ziel.close()


@pytest.mark.parametrize("feld", ["davor", "danach", "dokument"])
def test_unvollstaendige_angaben_legen_die_depotansicht_nicht_lahm(c, con, feld):
    bestand(con)
    f = meldung(con)
    lauf(con)
    k = buchen.ausser_kraft(con, con.execute("SELECT id FROM buchung WHERE art = 'split'").fetchone()[0], "stimmt nicht")
    _ohne_feld(con, f, feld)
    buchen.ruecknehmen(con, k[0])
    assert gebucht(con) == [(TAG, 4, 1)]
    assert c.get("/api/depot").status_code == 200

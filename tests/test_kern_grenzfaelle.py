"""Grenzfälle des Rechenkerns, je Fall ein Nachweis."""
import datetime as dt
import pathlib
import sqlite3
import threading

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from lotwise import db
from lotwise.kern import buchen, kandidaten
from lotwise.kern.ableitung import ableiten, bestand
from lotwise.kern.regeln import REGELN
from lotwise.kern.verknuepfen import loesen, verknuepfen
from tests import referenz
from tests.muster.depot import dokument, kein_kurs, leere_db, papier, roh

MIO = 10**6
A, B = "ZZ00AAAA0001", "ZZ00BBBB0002"


@pytest.fixture
def con():
    c = leere_db(":memory:")
    papier(c, A, pid=1)
    papier(c, B, pid=2)
    return c


def an(c, art, datum, isin=A, **f):
    return buchen.anlegen(c, {"art": art, "isin": isin, "datum": datum, **f})


def rest(c, folge=None):
    return {t["id"]: t["rest"] for t in ableiten(c, kein_kurs, folge).tranchen}


def zeile(c, bid):
    return dict(c.execute("SELECT * FROM buchung WHERE id = ?", (bid,)).fetchone())


def treffer(c, b):
    z, f = buchen.aus_api(c, {**b, "quelle": "import"})
    assert not f, f
    t = kandidaten.suche(c, {**z, "id": None})
    return [(x["buchung_id"], x["stufe"], x["auto"]) for x in t], kandidaten.entscheide(t or kandidaten.locker(c, {**z, "id": None}))


# --- Auslieferung ohne Betrag: Wert beim Anlegen festgeschrieben, sonst "Erlös offen" ---

def test_auslieferung_wert_beim_anlegen_festgeschrieben(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    b = buchen.anlegen(con, {"art": "auslieferung", "isin": A, "datum": "2025-01-02", "stueck": 10}, kurs_eur=lambda p, d: 120.0)
    assert (zeile(con, b)["netto_ct"], zeile(con, b)["brutto_ct"]) == (120000, 120000)
    for k in (None, 90.0):
        assert ableiten(con, lambda p, d: k).tranchen[0]["abgaenge"][0]["netto"] == 1200.0


def test_auslieferung_ohne_kurs_erloes_offen(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    an(con, "kauf", "2024-01-03", stueck=5, netto=500.0)
    b = buchen.anlegen(con, {"art": "auslieferung", "isin": A, "datum": "2025-01-02", "stueck": 10}, kurs_eur=kein_kurs)
    e = ableiten(con, kein_kurs)
    t1, t2 = e.tranchen
    assert t1["erloes_offen"] and not t2["erloes_offen"] and t1["abgaenge"][0]["netto"] is None
    assert [h["art"] for h in e.hinweise] == ["erloes_offen"]
    assert referenz.rechne(e.tranchen, {A: 100.0}, "2026-01-01") == referenz.rechne([t2], {A: 100.0}, "2026-01-01")
    assert con.execute("SELECT unterart FROM pruefpunkt WHERE buchung_id = ?", (b,)).fetchone()[0] == "erloes_offen"
    assert buchen.marktwert_festschreiben(con, lambda p, d: 110.0) == [b]
    assert ableiten(con, kein_kurs).tranchen[0]["abgaenge"][0]["netto"] == 1100.0


# --- Was gespeichert werden kann, muss ableitbar sein ---

def test_auslieferung_mit_netto_ohne_brutto(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=100.0)
    b = an(con, "auslieferung", "2024-02-02", stueck=5, netto=60.0)
    assert zeile(con, b)["brutto_ct"] == 6000
    assert ableiten(con, kein_kurs).tranchen[0]["abgaenge"][0]["brutto"] == 60.0
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE buchung SET brutto_ct = NULL WHERE id = ?", (b,))


GELD = st.one_of(st.none(), st.integers(-10**6, 10**7).map(lambda x: x / 100))


@st.composite
def beliebige_buchung(draw):
    art = draw(st.sampled_from(sorted(REGELN)))
    r = REGELN[art]
    b = {"art": art, "datum": draw(st.sampled_from(["2024-01-02", "2024-03-05", "2025-06-30"]))}
    for f in r.pflicht + r.erlaubt:
        if f in ("datum", "storno_von", "gehoert_zu", "notiz", "zeit", "kurs_waehrung", "unterart", "datum_von", "datum_bis"):
            continue
        if f in r.pflicht or draw(st.booleans()):
            b[f] = {"isin": draw(st.sampled_from([A, B])), "gegen_isin": draw(st.sampled_from([A, B])),
                    "stueck": draw(st.integers(1, 50)), "verh_z": draw(st.integers(1, 4)), "verh_n": draw(st.integers(1, 4)),
                    "ex_tag": "2024-01-01", "einheit": draw(st.sampled_from(["stueck", "prozent"])), "kurs": 10.0, "devisenkurs": 1.1,
                    "einstand_quelle": draw(st.sampled_from(["eigen", "marktwert"])), "fx_quelle": "beleg",
                    "beleg_erwartet": draw(st.booleans()), "waehrung_fw": "USD"}.get(f, draw(GELD))
    if art in ("gebuehr", "steuer") and "isin" not in b:
        b["unterart"] = "depotentgelt"
    return b


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(beliebige_buchung(), min_size=1, max_size=6))
def test_jede_speicherbare_buchung_ist_ableitbar(liste):
    c = leere_db(":memory:")
    papier(c, A, pid=1)
    papier(c, B, pid=2)
    for b in liste:
        try:
            buchen.anlegen(c, b, ueberverkauf_pruefen=False, kurs_eur=lambda p, d: 3.0)
        except buchen.Fehler:
            pass
        e = ableiten(c, kein_kurs)       # darf nie abstürzen
        for t in e.tranchen:
            for a in t["abgaenge"]:
                assert a["netto"] is None or a["brutto"] is not None


# --- Geldfelder sind ein Satz ---

def test_hand_widerspruch_ueber_5_cent_abgelehnt(con):
    with pytest.raises(buchen.Regelverstoss) as f:
        an(con, "kauf", "2024-01-02", stueck=10, brutto=1000.0, gebuehren=10.0, netto=10100.0)
    assert "netto" in f.value.felder and "passen nicht zusammen" in f.value.felder["netto"]
    an(con, "kauf", "2024-01-02", stueck=10, brutto=1000.0, gebuehren=10.0, netto=1010.05)   # 5 Cent erlaubt


def test_widerspruch_aus_beleg_wird_hinweis(con):
    b = buchen.anlegen(con, {"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 10, "brutto": 1000.0, "gebuehren": 10.0,
                             "netto": 1020.0, "quelle": "import"})
    assert [(h["art"], h["buchung_id"]) for h in ableiten(con, kein_kurs).hinweise] == [("betraege_passen_nicht", b)]


def test_korrektur_leitet_den_satz_neu_ab(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2025-01-02", stueck=10, netto=100.0)
    d = an(con, "dividende", "2024-06-02", ex_tag="2024-06-01", steuern=2.0, netto=8.0)
    buchen.korrigieren(con, v, {"netto": 1100.0})
    buchen.korrigieren(con, d, {"brutto": 100.0})
    assert (zeile(con, v)["brutto_ct"], zeile(con, v)["netto_ct"]) == (110000, 110000)
    assert (zeile(con, d)["brutto_ct"], zeile(con, d)["netto_ct"]) == (10000, 9800)


def test_beleg_leitet_den_satz_neu_ab(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2025-01-02", stueck=10, netto=1000.0, steuern=50.0)
    dokument(con, 1)
    verknuepfen(con, v, 1, {"datum": "2025-01-02", "stueck": 10, "netto": 1040.0})
    r = zeile(con, v)
    assert r["brutto_ct"] - r["gebuehren_ct"] - r["steuern_ct"] == r["netto_ct"] == 104000


def test_ruecknahme_nimmt_abgeleitete_felder_mit(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2025-01-02", stueck=10, netto=100.0)
    vorher = zeile(con, v)
    ids = buchen.korrigieren(con, v, {"netto": 1100.0})
    buchen.ruecknehmen(con, ids[0])
    assert {k: x for k, x in zeile(con, v).items() if k != "erstellt"} == {k: x for k, x in vorher.items() if k != "erstellt"}


# --- Verhältnis, Gegenpapier und Stück sind Belegfelder ---

def test_split_beleg_mit_anderem_verhaeltnis(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    s = an(con, "split", "2024-06-01", verh_z=2, verh_n=1)
    assert treffer(con, {"art": "split", "isin": A, "datum": "2024-06-03", "verh_z": 3, "verh_n": 1}) == ([(s, "abweichend", False)], "pruefen")
    assert treffer(con, {"art": "split", "isin": A, "datum": "2024-06-03", "verh_z": 2, "verh_n": 1}) == ([(s, "passt", True)], "verknuepfen")
    dokument(con, 1)
    verknuepfen(con, s, 1, {"datum": "2024-06-03", "verh_z": 3, "verh_n": 1})
    assert rest(con) == {1: 30}


def test_abspaltung_andere_stueckzahl_oder_mutter(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    h = an(con, "abspaltung", "2024-06-01", isin=B, gegen_isin=A, stueck=2, netto=30.0)
    assert treffer(con, {"art": "abspaltung", "isin": B, "gegen_isin": A, "datum": "2024-06-08", "stueck": 3, "netto": 30.0})[1] == "pruefen"
    assert treffer(con, {"art": "abspaltung", "isin": B, "gegen_isin": A, "datum": "2024-06-08", "stueck": 2, "netto": 31.0})[0] == [(h, "passt", True)]


# --- Kandidaten je Richtung und Ertragsgruppe ---

def test_eingang_von_hand_trifft_abspaltung_und_bezug(con):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    h = an(con, "einlieferung", "2024-01-04", isin=B, stueck=2, netto=30.0)
    assert treffer(con, {"art": "abspaltung", "isin": B, "gegen_isin": A, "datum": "2024-01-04", "stueck": 2, "netto": 30.0}) == ([(h, "passt", True)], "verknuepfen")
    assert treffer(con, {"art": "bezug", "isin": B, "datum": "2024-01-06", "stueck": 2, "netto": 30.0}) == ([(h, "passt", True)], "verknuepfen")


def test_andere_art_nur_ueber_pruefpunkt(con):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2024-03-01", stueck=4, netto=1.0)
    assert treffer(con, {"art": "knockout", "isin": A, "datum": "2024-03-01", "stueck": 4, "netto": 1.0}) == ([(v, "passt", False)], "pruefen")
    k = an(con, "kauf", "2024-05-02", isin=B, stueck=3, netto=30.0)
    assert treffer(con, {"art": "bezug", "isin": B, "datum": "2024-05-02", "stueck": 3, "netto": 30.0}) == ([(k, "passt", False)], "pruefen")


def test_altbestand_ist_kandidat_und_verknuepfbar(con):
    a = buchen.anlegen(con, {"art": "kauf", "isin": A, "datum": "2016-05-12", "stueck": 100, "netto": 1812.0, "quelle": "altbestand",
                             "einstand_quelle": "steuer", "beleg_erwartet": False})
    assert treffer(con, {"art": "kauf", "isin": A, "datum": "2016-05-12", "stueck": 100, "netto": 1812.0}) == ([(a, "passt", False)], "pruefen")
    dokument(con, 1)
    verknuepfen(con, a, 1, {"netto": 1812.5, "stueck": 100, "datum": "2016-05-12"})
    assert ableiten(con, kein_kurs).tranchen[0]["beleg"] == "dok/1"


@pytest.mark.parametrize("beleg", [{"art": "vorabpauschale", "brutto": 0, "steuern": 5.12, "netto": -5.12},
                                   {"art": "bezugsrecht", "netto": -7.4, "unterart": "kauf"},
                                   {"art": "kapitalrueckzahlung", "netto": 12.0},
                                   {"art": "kupon", "netto": 12.0},
                                   {"art": "dividende", "netto": -12.0}])
def test_ertraege_nur_in_ihrer_gruppe_und_mit_gleichem_vorzeichen(con, beleg):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    an(con, "dividende", "2024-01-04", netto=12.0)
    if beleg["netto"] > 0:   # andere Gruppe, gleicher Betrag: nur Prüfpunkt
        assert treffer(con, {**beleg, "isin": A, "datum": "2024-01-02"}) == ([(2, "andere_art", False)], "pruefen")
    else:
        assert treffer(con, {**beleg, "isin": A, "datum": "2024-01-02"}) == ([], "neu")


def test_sachdividende_und_ausschuettung_gehoeren_zur_dividende(con):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    h = an(con, "dividende", "2024-01-04", netto=12.0)
    assert treffer(con, {"art": "sachdividende", "isin": A, "datum": "2024-01-02", "netto": 12.0})[0] == [(h, "passt", True)]


# --- Verknüpfen prüft Richtung, Papier, Gruppe ---

def test_verknuepfen_lehnt_andere_richtung_papier_gruppe_ab(con):
    an(con, "kauf", "2024-01-02", stueck=100, netto=1000.0)
    v = an(con, "verkauf", "2024-02-02", stueck=10, netto=120.0)
    dokument(con, 1)
    with pytest.raises(buchen.Regelverstoss):
        verknuepfen(con, v, 1, {"art": "kauf", "datum": "2024-02-02", "stueck": 10, "netto": 120.0})
    with pytest.raises(buchen.Regelverstoss):
        verknuepfen(con, v, 1, {"isin": B, "datum": "2024-02-02", "stueck": 10, "netto": 120.0})
    k = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    k2 = an(con, "kauf", "2024-01-02", isin=B, stueck=3, netto=33.0)
    d = an(con, "dividende", "2024-06-02", netto=9.0)
    for weitere in ([k2], [d]):
        with pytest.raises(buchen.Regelverstoss):
            verknuepfen(con, k, 1, {"stueck": 13, "netto": 1033.0, "datum": "2024-01-02"}, weitere_hand=weitere)
    assert zeile(con, v)["art"] == "verkauf" and zeile(con, k2)["aktiv"] == 1


def test_papierwechsel_nur_ausdruecklich(con):
    h = an(con, "kauf", "2024-04-02", isin=B, stueck=10, netto=1000.0)
    dokument(con, 1)
    verknuepfen(con, h, 1, {"isin": A, "datum": "2024-03-02", "stueck": 10, "netto": 1000.5}, papier_wechsel=True)
    assert zeile(con, h)["papier_id"] == 1
    loesen(con, h, 1)
    assert zeile(con, h)["papier_id"] == 2


# --- Lösen lässt keine Buchung inaktiv zurück ---

def test_teil_mit_weiterer_handeingabe_loesen(con):
    dokument(con, 1)
    dokument(con, 2)
    a = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    b = an(con, "kauf", "2024-01-02", stueck=6, netto=600.0)
    vorher = bestand(con, "eigen", 1, "2024-12-31")
    verknuepfen(con, a, 1, {"stueck": 4, "netto": 400.0, "datum": "2024-01-02"}, rolle="teil")
    verknuepfen(con, a, 2, {"stueck": 6, "netto": 600.0, "datum": "2024-01-02"}, rolle="teil", weitere_hand=[b])
    loesen(con, a, 2)
    assert zeile(con, b)["aktiv"] == 1 and zeile(con, b)["ersetzt_durch"] is None
    assert bestand(con, "eigen", 1, "2024-12-31") == vorher


# --- Kein Absturz ---

def test_gebuehr_ohne_papier_pruefen(con):
    p = buchen.pruefe(con, {"art": "gebuehr", "datum": "2024-12-31", "unterart": "depotentgelt", "netto": -45.0})
    assert p.gueltig


def test_loesen_einer_importbuchung_und_doppelter_bestaetigung(con):
    dokument(con, 1)
    dokument(con, 2)
    b = buchen.anlegen(con, {"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 10, "netto": 1000.0, "quelle": "import"}, [{"dokument_id": 1}])
    with pytest.raises(buchen.Konflikt) as f:
        loesen(con, b, 1)
    assert f.value.grund == "importbuchung"
    verknuepfen(con, b, 2, {}, rolle="bestaetigung", position=3)
    verknuepfen(con, b, 2, {}, rolle="bestaetigung", position=4)
    loesen(con, b, 2)
    assert con.execute("SELECT count(*) FROM beleg_bezug WHERE dokument_id = 2").fetchone()[0] == 0


def test_teil_ohne_stueck(con):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    h = an(con, "dividende", "2024-02-02", netto=5.0)
    dokument(con, 2)
    with pytest.raises(buchen.Regelverstoss):
        verknuepfen(con, h, 2, {"netto": 5.0}, rolle="teil")


def test_begleiter_schon_zurueckgenommen(con):
    b = buchen.anlegen(con, {"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 10, "netto": 5.0, "quelle": "import"})
    k1, k2 = buchen.korrigieren(con, b, {"netto": 6.0})
    with pytest.raises(buchen.Konflikt):   # eine Korrektur ist eine Einheit
        buchen.ruecknehmen(con, k2)
    buchen.ruecknehmen(con, k1)
    assert (zeile(con, b)["netto_ct"], zeile(con, b)["einstand_quelle"]) == (500, "abrechnung")


@pytest.mark.parametrize("f, feld", [({"stueck": 1e20}, "stueck"), ({"netto": 1e300}, "netto"), ({"kurs": float("inf")}, "kurs"),
                                     ({"zeit": "29:00"}, "zeit"), ({"stueck": "1_0"}, "stueck"), ({"netto": float("nan")}, "netto"),
                                     ({"verh_z": float("inf")}, "verh_z")])
def test_rand_der_zahlen(con, f, feld):
    b = {"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 1, "netto": 1, **f}
    if "verh_z" in f:
        b = {"art": "split", "isin": A, "datum": "2024-01-02", "verh_n": 1, **f}
    with pytest.raises(buchen.Regelverstoss) as e:
        buchen.anlegen(con, b)
    assert feld in e.value.felder


def test_null_heisst_nicht_genannt(con):
    b = an(con, "kauf", "2024-01-02", stueck=1, netto=1, einheit=None, beleg_erwartet=None, gebuehren=None)
    assert (zeile(con, b)["einheit"], zeile(con, b)["beleg_erwartet"], zeile(con, b)["gebuehren_ct"]) == ("stueck", 1, 0)


def test_datum_weit_in_der_zukunft(con):
    zukunft = (dt.date.today() + dt.timedelta(400)).isoformat()
    with pytest.raises(buchen.Regelverstoss) as e:
        an(con, "kauf", zukunft, stueck=1, netto=1)
    assert "datum" in e.value.felder
    an(con, "kauf", (dt.date.today() + dt.timedelta(300)).isoformat(), stueck=1, netto=1)


# --- Reste exakt, Staub 0,0001 Stück am Tag des Abgangs ---

def test_bestand_nach_zusammenlegung_exakt(con):
    an(con, "kauf", "2024-01-01", stueck=1000, netto=100.0)
    an(con, "split", "2025-01-01", verh_z=1, verh_n=3)
    assert bestand(con, "eigen", 1, "2024-12-31") == 1000 * MIO
    an(con, "verkauf", "2024-02-01", stueck=7, netto=100.0)
    an(con, "split", "2025-06-01", verh_z=1, verh_n=30)
    assert ableiten(con, kein_kurs).tranchen[0]["abgaenge"][0]["stueck_orig"] == 7


def test_staub_in_stueckelung_am_tag(con):
    an(con, "kauf", "2024-01-01", stueck=10.000005, netto=100.0)
    an(con, "verkauf", "2024-02-01", stueck=10, netto=400.0)
    an(con, "split", "2024-06-01", verh_z=20, verh_n=1)
    assert rest(con) == {1: 0}
    c2 = leere_db(":memory:")
    papier(c2, A, pid=1)
    an(c2, "kauf", "2024-01-01", stueck=10.0002, netto=100.0)
    an(c2, "verkauf", "2024-02-01", stueck=10, netto=400.0)
    assert rest(c2) == {1: 0.0002}


@pytest.mark.parametrize("anzahl, je", [(30, 1), (33, 1), (60, 1), (30, 2), (60, 2)])
def test_sparplan_zusammenlegung_alles_verkauft(con, anzahl, je):
    for i in range(anzahl):
        roh(con, "kauf", f"20{20 + i // 12:02d}-{i % 12 + 1:02d}-05", stueck_e6=je * MIO, netto_ct=1000)
    roh(con, "split", "2026-01-01", verh_z=1, verh_n=3)
    an(con, "verkauf", "2026-02-01", stueck=round(je * anzahl / 3, 6), netto=100.0)
    assert sum(rest(con).values()) == 0 and ableiten(con, kein_kurs).ueberverkauf == {}


# --- Storno passt zum Original ---

def test_storno_nur_mit_passenden_werten(con):
    k = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    with pytest.raises(buchen.Regelverstoss) as f:
        an(con, "kauf", "2024-01-05", stueck=4, netto=400.0, storno_von=k)
    assert "storno_von" in f.value.felder
    d = an(con, "dividende", "2024-05-02", brutto=10.0, steuern=2.0, netto=8.0)
    an(con, "dividende", "2024-05-02", brutto=-10.0, steuern=-2.0, netto=-8.0, storno_von=d)
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0, storno_von=k)


# --- LIFO/anteilig nehmen spätere Käufe desselben Tages nachrangig ---

@pytest.mark.parametrize("folge", ["lifo", "anteilig"])
def test_kein_ueberverkauf_nur_wegen_der_uhrzeit(con, folge):
    an(con, "kauf", "2024-01-02", stueck=5, netto=100.0, zeit="10:00:00")
    an(con, "kauf", "2024-02-02", stueck=5, netto=100.0, zeit="15:00:00")
    an(con, "verkauf", "2024-02-02", stueck=8, netto=200.0, zeit="10:00:00")
    e = ableiten(con, kein_kurs, folge)
    assert e.ueberverkauf == {} and sum(t["rest"] for t in e.tranchen) == 2 and rest(con, folge)[1] == 0


# --- Migration ---

def test_migration_nach_fehlschlag_wiederholbar_und_tabellenumbau(tmp_path):
    p = tmp_path / "x.sqlite"
    c = leere_db(p)
    papier(c, A, pid=1)
    b = an(c, "kauf", "2024-01-02", stueck=1, netto=1.0)
    buchen.korrigieren(c, b, {"notiz": "x"})
    c.close()
    m = tmp_path / "m"
    m.mkdir()
    (m / "005_x.sql").write_text("SELECT * FROM gibtsnicht;")             # Stufen nach der letzten echten (4)
    with pytest.raises(sqlite3.Error):
        db.oeffnen(p, m)
    (m / "005_x.sql").write_text("ALTER TABLE depot ADD COLUMN farbe TEXT;")
    (m / "006_umbau.sql").write_text("CREATE TABLE depot_neu (id TEXT PRIMARY KEY, name TEXT NOT NULL, bank_nummern TEXT NOT NULL DEFAULT '[]', "
                                     "farbe TEXT) STRICT;\nINSERT INTO depot_neu SELECT * FROM depot;\nDROP TABLE depot;\n"
                                     "ALTER TABLE depot_neu RENAME TO depot;\n")
    c = db.oeffnen(p, m)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 6 and c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert c.execute("SELECT count(*) FROM buchung").fetchone()[0] == 1 and not c.execute("PRAGMA foreign_key_check").fetchall()


def test_migration_mit_kaputtem_fremdschluessel_bricht_ab(tmp_path):
    p = tmp_path / "x.sqlite"
    c = leere_db(p)
    c.close()
    m = tmp_path / "m"
    m.mkdir()
    (m / "005_x.sql").write_text("INSERT INTO buchung(depot_id, papier_id, art, datum, verh_z, verh_n, quelle) VALUES ('eigen', 99, 'split', '2024-01-01', 2, 1, 'hand');")
    with pytest.raises(sqlite3.IntegrityError):
        db.oeffnen(p, m)
    assert sqlite3.connect(p).execute("PRAGMA user_version").fetchone()[0] == 4


# --- Stapel ---

def test_stapel_trotz_festgeschriebenem_marktwert_und_ruecknahme(con):
    sid = buchen.anlegen_stapel(con, "pp-depot", "a" * 64, [{"art": "einlieferung", "isin": A, "datum": "2024-01-02", "stueck": 10}])
    buchen.marktwert_festschreiben(con, lambda p, d: 5.0)
    buchen.stapel_zuruecknehmen(con, sid)
    sid = buchen.anlegen_stapel(con, "pp-depot", "b" * 64, [{"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 10, "netto": 5.0}])
    b = con.execute("SELECT id FROM buchung WHERE stapel_id = ?", (sid,)).fetchone()[0]
    (k,) = buchen.korrigieren(con, b, {"notiz": "x"})
    buchen.ruecknehmen(con, k)
    buchen.stapel_zuruecknehmen(con, sid)


def test_stapelruecknahme_nicht_einzeln_rueckgaengig(con):
    z = [{"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 10, "netto": 5.0}]
    s1 = buchen.anlegen_stapel(con, "pp-depot", "a" * 64, z)
    ids = buchen.stapel_zuruecknehmen(con, s1)
    # die Rücknahme löscht die unberührten Buchungen samt Korrekturen; nichts bleibt einzeln zu beleben
    assert con.execute(f"SELECT count(*) FROM buchung WHERE id IN ({','.join(map(str, ids))})").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM korrektur").fetchone()[0] == 0
    assert buchen.anlegen_stapel(con, "pp-depot", "a" * 64, z) != s1


def test_ueberverkauf_im_stapel_nennt_die_zeile(con):
    with pytest.raises(buchen.Konflikt) as f:
        buchen.anlegen_stapel(con, "pp-depot", "b" * 64, [{"art": "kauf", "isin": B, "datum": "2024-01-02", "stueck": 1, "netto": 5.0},
                                                          {"art": "verkauf", "isin": B, "datum": "2024-01-03", "stueck": 2, "netto": 5.0}])
    assert f.value.daten["ueberverkauf"][0]["nr"] == 2


def test_gleichzeitig_dieselbe_datei(tmp_path):
    p = tmp_path / "x.sqlite"
    c1 = leere_db(p)
    papier(c1, A, pid=1)
    c2 = db.oeffnen(p)
    z = [{"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 10, "netto": 5.0}]
    start, erg = threading.Barrier(2), []

    def lauf(c):
        start.wait(5)
        erg.append(buchen.anlegen_stapel(c, "pp-depot", "a" * 64, z))
    ts = [threading.Thread(target=lauf, args=(c,)) for c in (c1, c2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(set(erg)) == 1 and c1.execute("SELECT count(*) FROM buchung").fetchone()[0] == 1


# --- Kleines ---

def test_position_null_und_1_gleich(con):
    dokument(con, 1)
    k = {"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 10, "netto": 5.0, "quelle": "import"}
    buchen.anlegen(con, k, [{"dokument_id": 1}])
    with pytest.raises(buchen.Konflikt):
        buchen.anlegen(con, k, [{"dokument_id": 1, "position": 1}])


def test_spaetere_korrektur_nie_auf_sich_selbst(con):
    b = an(con, "kauf", "2024-01-02", stueck=10, netto=5.0)
    (k1,) = buchen.korrigieren(con, b, {"netto": 6.0})
    dokument(con, 1)
    verknuepfen(con, b, 1, {"netto": 7.0})
    with pytest.raises(buchen.Konflikt) as f:
        buchen.ruecknehmen(con, k1)
    assert f.value.daten.get("korrektur_id") != k1


def test_korrigiert_ohne_abgeloeste(con):
    b = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    buchen.korrigieren(con, b, {"netto": 1001.0, "notiz": "x"})
    dokument(con, 1)
    verknuepfen(con, b, 1, {"datum": "2024-01-03", "stueck": 10, "netto": 1005.0})
    assert ableiten(con, kein_kurs).tranchen[0]["korrigiert"] == ["notiz"]


def test_mischkurs_in_waehrung_und_prozent(con):
    dokument(con, 1)
    dokument(con, 2)
    a = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    for n, s in ((1, 4), (2, 6)):
        verknuepfen(con, a, n, {"stueck": s, "kurs": 110.0, "kurs_waehrung": "USD", "brutto": s * 100.0, "netto": s * 100.0, "datum": "2024-01-02"}, rolle="teil")
    assert (zeile(con, a)["kurs"], zeile(con, a)["kurs_waehrung"]) == (110.0, "USD")


def test_replace_umgeht_keine_trigger(con):
    b = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    (k,) = buchen.korrigieren(con, b, {"notiz": "x"})
    for sql in (f"INSERT OR REPLACE INTO korrektur(id,buchung_id,feld,wert_alt,wert_neu,grund) VALUES ({k},{b},'notiz','1','2','g')",
                "INSERT OR REPLACE INTO einstellung VALUES ('verbrauchsfolge','\"hifo\"')"):
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(sql)


def test_db_doku_eine_verbindung_je_faden():
    assert "eine Verbindung je" in db.__doc__ + (db.oeffnen.__doc__ or "")


def test_konto_unterart_aus_fester_liste(con):
    with pytest.raises(buchen.Regelverstoss) as f:
        buchen.anlegen(con, {"art": "gebuehr", "datum": "2024-12-31", "unterart": "Depotgebühr", "netto": -45.0})
    assert "unterart" in f.value.felder
    from lotwise.kern.regeln import regeln_json
    assert {"wert": "depotentgelt", "beschriftung": "Depotentgelt"} in regeln_json()["unterarten_konto"]


# --- Nachweise gegen Verfälschungen des Codes, die sonst unentdeckt blieben ---

def test_lifo_gleiche_uhrzeit_zaehlt_als_vorhanden(con):
    an(con, "kauf", "2024-01-02", stueck=5, netto=100.0)
    an(con, "kauf", "2024-02-02", stueck=5, netto=100.0, zeit="10:00:00")
    an(con, "verkauf", "2024-02-02", stueck=5, netto=100.0, zeit="10:00:00")
    assert rest(con, "lifo") == {1: 5, 2: 0}


def test_nachlauf_genau_400_tage(con):
    an(con, "kauf", "2020-01-02", stueck=6, netto=60.0)
    an(con, "verkauf", "2021-03-01", stueck=6, netto=70.0)
    d = an(con, "dividende", "2022-04-08", ex_tag="2022-04-05", netto=9.0)   # 2021-03-01 + 400 Tage
    e = ableiten(con, kein_kurs)
    assert e.tranchen[0]["ertraege"][0]["buchung_id"] == d and not e.hinweise


def test_wahldividende_steuer_nur_am_ertrag(con):
    an(con, "kauf", "2018-02-07", stueck=100, netto=1000.0)
    w = an(con, "wahldividende", "2019-08-14", stueck=4, netto=74.0, steuern=19.5, gegen_isin=A, ex_tag="2019-07-23",
           einstand_quelle="rechnerisch")
    t = {x["id"]: x for x in ableiten(con, kein_kurs).tranchen}
    assert t[w]["steuern"] == 0 and t[1]["ertraege"][0]["netto"] == 54.5


def test_split_des_neuen_papiers_nach_umtausch(con):
    an(con, "kauf", "2020-01-02", stueck=10, netto=1000.0)
    buchen.anlegen(con, {"art": "kennungswechsel", "isin": B, "gegen_isin": A, "datum": "2021-01-04", "verh_z": 1, "verh_n": 2})
    an(con, "split", "2022-01-04", isin=B, verh_z=3, verh_n=1)
    t = ableiten(con, kein_kurs).tranchen[0]
    assert (t["stueck"], t["faktor"]) == (15, 1.5)


def test_ueberverkauf_in_stueckelung_am_tag(con):
    an(con, "kauf", "2020-01-02", stueck=10, netto=1000.0)
    v = buchen.anlegen(con, {"art": "verkauf", "isin": A, "datum": "2020-02-02", "stueck": 12, "netto": 1200.0}, ueberverkauf_pruefen=False)
    an(con, "split", "2021-01-04", verh_z=2, verh_n=1)
    assert ableiten(con, kein_kurs).ueberverkauf == {v: 2 * MIO}


def test_marktwert_mit_splitfaktor(con):
    b = buchen.anlegen(con, {"art": "einlieferung", "isin": A, "datum": "2020-01-02", "stueck": 10}, kurs_eur=kein_kurs)
    an(con, "split", "2021-01-04", verh_z=2, verh_n=1)
    buchen.marktwert_festschreiben(con, lambda p, d: 5.0)   # 5 EUR je Stück heutiger Stückelung, 20 Stück heute
    assert zeile(con, b)["netto_ct"] == 10000


def test_vergroesserter_alter_ueberverkauf_abgelehnt(con):
    an(con, "kauf", "2020-01-02", stueck=10, netto=1000.0)
    v = buchen.anlegen(con, {"art": "verkauf", "isin": A, "datum": "2020-02-02", "stueck": 11, "netto": 1100.0}, ueberverkauf_pruefen=False)
    with pytest.raises(buchen.Konflikt):
        buchen.korrigieren(con, v, {"stueck": 12, "netto": 1200.0})
    buchen.korrigieren(con, v, {"notiz": "bleibt"})


def test_ruecknahme_mit_ueberverkauf_abgelehnt(con):
    k = an(con, "kauf", "2020-01-02", stueck=10, netto=1000.0)
    (kid, *_) = buchen.korrigieren(con, k, {"stueck": 20})
    an(con, "verkauf", "2020-02-02", stueck=15, netto=1500.0)
    with pytest.raises(buchen.Konflikt) as f:
        buchen.ruecknehmen(con, kid)
    assert f.value.grund == "ueberverkauf"


def test_vorschau_in_lifo_reihenfolge(con):
    an(con, "kauf", "2020-01-02", stueck=5, netto=500.0)
    an(con, "kauf", "2020-01-03", stueck=5, netto=500.0)
    con.execute("UPDATE einstellung SET wert = '\"lifo\"' WHERE schluessel = 'verbrauchsfolge'")
    p = buchen.pruefe(con, {"art": "verkauf", "isin": A, "datum": "2020-02-02", "stueck": 7, "netto": 700.0})
    assert [x["tranche_id"] for x in p.vorschau] == [2, 1]


def test_eigener_einstand_auch_bei_marktwert(con):
    b = buchen.anlegen(con, {"art": "einlieferung", "isin": A, "datum": "2020-01-02", "stueck": 10}, kurs_eur=lambda p, d: 5.0)
    buchen.korrigieren(con, b, {"netto": 60.0})
    assert zeile(con, b)["einstand_quelle"] == "eigen"


def test_stapel_ruecknahme_mit_ueberverkauf_abgelehnt(con):
    sid = buchen.anlegen_stapel(con, "pp-depot", "a" * 64, [{"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 10, "netto": 5.0}])
    an(con, "verkauf", "2024-02-02", stueck=5, netto=5.0)
    with pytest.raises(buchen.Konflikt) as f:
        buchen.stapel_zuruecknehmen(con, sid)
    assert f.value.grund == "ueberverkauf"


def test_loesen_mit_ueberverkauf_abgelehnt(con):
    h = an(con, "kauf", "2024-03-10", stueck=10, netto=1000.0)
    dokument(con, 1)
    verknuepfen(con, h, 1, {"datum": "2024-03-01", "stueck": 10, "netto": 1000.0})
    an(con, "verkauf", "2024-03-05", stueck=10, netto=1100.0)
    with pytest.raises(buchen.Konflikt) as f:
        loesen(con, h, 1)
    assert f.value.grund == "ueberverkauf"


def test_teile_mit_zu_vielen_stuecken(con):
    h = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    dokument(con, 1)
    dokument(con, 2)
    verknuepfen(con, h, 1, {"stueck": 6, "netto": 600.0, "datum": "2024-01-02"}, rolle="teil")
    with pytest.raises(buchen.Konflikt) as f:
        verknuepfen(con, h, 2, {"stueck": 5, "netto": 500.0, "datum": "2024-01-02"}, rolle="teil")
    assert f.value.grund == "zu_viele_stuecke"


@pytest.mark.parametrize("hand, beleg", [
    ({"art": "verkauf", "stueck": 4, "netto": 100.0}, {"art": "verkauf", "stueck": 4, "netto": 100.0}),
    ({"art": "dividende", "netto": 12.0}, {"art": "dividende", "netto": 12.0}),
    ({"art": "gebuehr", "isin": None, "unterart": "depotentgelt", "netto": -45.0}, {"art": "gebuehr", "isin": None, "unterart": "depotentgelt", "netto": -45.0})])
def test_fenster_fuenf_tage(con, hand, beleg):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    h = buchen.anlegen(con, {"isin": A, "datum": "2024-03-01", **hand})
    assert treffer(con, {"isin": A, "datum": "2024-03-06", **beleg})[0] == [(h, "passt", True)]
    assert treffer(con, {"isin": A, "datum": "2024-03-07", **beleg})[0] == []


def test_locker_hoechstens_40_tage(con):
    an(con, "kauf", "2024-01-02", isin=B, stueck=10, netto=1000.0)
    assert treffer(con, {"art": "kauf", "isin": A, "datum": "2024-02-11", "stueck": 10, "netto": 1000.0})[1] == "pruefen"
    assert treffer(con, {"art": "kauf", "isin": A, "datum": "2024-02-12", "stueck": 10, "netto": 1000.0})[1] == "neu"


def test_gleichzeitig_schreiben_ueber_zwei_verbindungen(tmp_path):
    p = tmp_path / "x.sqlite"
    c1 = leere_db(p)
    papier(c1, A, pid=1)
    c2 = db.oeffnen(p)
    fehler, start = [], threading.Barrier(2)

    def lauf(c, tag):
        start.wait(5)
        for i in range(15):
            try:
                buchen.anlegen(c, {"art": "kauf", "isin": A, "datum": f"2024-0{tag}-{i + 1:02d}", "stueck": 1, "netto": 1.0})
            except Exception as e:   # noqa: BLE001 - jeder Fehler zählt hier
                fehler.append(type(e).__name__)
    ts = [threading.Thread(target=lauf, args=(c, n)) for n, c in ((1, c1), (2, c2))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert fehler == [] and db.datenstand(c1) == 30


def test_ruecknahme_kombinierter_korrektur_als_ganzes(con):
    b = buchen.anlegen(con, {"art": "einlieferung", "isin": A, "datum": "2017-03-15", "datum_von": "2017-01-02", "datum_bis": "2017-04-28",
                             "stueck": 1, "netto": 1.0, "einstand_quelle": "marktwert"})
    vorher = zeile(con, b)
    ids = buchen.korrigieren(con, b, {"netto": 5.0, "datum": "2016-09-06"})
    with pytest.raises(buchen.Konflikt):   # ein Aufruf ist eine Korrektur
        buchen.ruecknehmen(con, ids[1])
    buchen.ruecknehmen(con, ids[0])
    assert zeile(con, b) == vorher


def test_beleg_ohne_betrag_laesst_einstand_und_quelle(con):
    h = an(con, "einlieferung", "2024-01-02", stueck=10)
    dokument(con, 1)
    verknuepfen(con, h, 1, {"art": "einlieferung", "datum": "2024-01-02", "stueck": 10})
    assert (zeile(con, h)["netto_ct"], zeile(con, h)["einstand_quelle"]) == (None, "marktwert")
    h2 = an(con, "einlieferung", "2024-01-03", stueck=10, netto=100.0)
    dokument(con, 2)
    verknuepfen(con, h2, 2, {"art": "einlieferung", "datum": "2024-01-03", "stueck": 10})
    assert (zeile(con, h2)["netto_ct"], zeile(con, h2)["einstand_quelle"]) == (10000, "eigen")


def test_ertrag_unter_neuer_isin_mit_ex_tag_vor_dem_umtausch(con):
    an(con, "kauf", "2020-01-02", stueck=10, netto=1000.0)
    buchen.anlegen(con, {"art": "kennungswechsel", "isin": B, "gegen_isin": A, "datum": "2021-01-04", "verh_z": 1, "verh_n": 2})
    d = an(con, "dividende", "2021-01-08", isin=B, ex_tag="2020-12-30", netto=5.0)
    e = ableiten(con, kein_kurs)
    assert e.tranchen[0]["ertraege"][0]["buchung_id"] == d and not e.hinweise


def test_zweiter_umtausch_desselben_papiers_wird_gemeldet(con):
    papier(con, "ZZ00CCCC0003", pid=3)
    an(con, "kauf", "2020-01-02", stueck=10, netto=1000.0)
    buchen.anlegen(con, {"art": "kennungswechsel", "isin": B, "gegen_isin": A, "datum": "2021-01-04", "verh_z": 1, "verh_n": 2})
    k = buchen.anlegen(con, {"art": "kennungswechsel", "isin": "ZZ00CCCC0003", "gegen_isin": A, "datum": "2021-01-06", "verh_z": 5, "verh_n": 1})
    e = ableiten(con, kein_kurs)
    assert [(t["isin"], t["rest"]) for t in e.tranchen] == [(B, 5)] and [(h["art"], h["buchung_id"]) for h in e.hinweise] == [("kennungswechsel_doppelt", k)]


def test_geloeste_teile_zaehlen_nicht_mehr_als_gesammelt(con):
    h = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    dokument(con, 1)
    dokument(con, 2)
    verknuepfen(con, h, 1, {"stueck": 4, "netto": 400.0, "datum": "2024-01-02"}, rolle="teil")
    verknuepfen(con, h, 2, {"stueck": 3, "netto": 300.0, "datum": "2024-01-02"}, rolle="teil")
    loesen(con, h, 1)
    assert kandidaten.gesammelt_e6(con, h) == 3 * MIO
    assert treffer(con, {"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 7, "netto": 700.0})[0] == [(h, "teil", False)]

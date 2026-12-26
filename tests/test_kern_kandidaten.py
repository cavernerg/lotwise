"""Kandidatensuche Beleg <-> Handeingabe für alle Buchungsarten. Dieselbe Logik nutzt das Einlesen."""
import pytest

from lotwise.kern import kandidaten
from tests.muster.depot import bezug, dokument, leere_db, papier, roh

MIO = 10**6


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "k.sqlite")
    papier(c, "ZZ00BSPL0001", pid=1)
    papier(c, "ZZ00ANDR0002", pid=2)
    return c


def beleg(art, datum, papier_id=1, **f):
    """Buchung, wie sie ein Beleg ergäbe (noch nicht gespeichert)."""
    b = {"id": None, "depot_id": "eigen", "papier_id": papier_id, "art": art, "datum": datum, "ex_tag": None, "stueck_e6": None,
         "brutto_ct": None, "gebuehren_ct": 0, "steuern_ct": 0, "netto_ct": None, "kurs": None, "unterart": None, "storno_von": None}
    b.update(f)
    return b


def kurz(treffer):
    return [(t["buchung_id"], t["stufe"], t["auto"]) for t in treffer]


def test_kauf_genau_ein_kandidat_wird_verknuepft(con):
    h = roh(con, "kauf", "2026-03-02", quelle="hand", stueck_e6=10 * MIO, netto_ct=100000, einstand_quelle="eigen")
    t = kandidaten.suche(con, beleg("kauf", "2026-03-04", stueck_e6=10 * MIO, brutto_ct=99000, netto_ct=100050))
    assert kurz(t) == [(h, "passt", True)] and t[0]["abstand_tage"] == 2
    assert kandidaten.entscheide(t) == "verknuepfen"


@pytest.mark.parametrize("aenderung, erwartet", [
    ({"datum": "2026-03-08"}, []),                                     # 6 Tage daneben
    ({"netto_ct": 112000, "brutto_ct": 111000}, ["betrag"]),           # 12 % daneben
    ({"stueck_e6": 7 * MIO}, ["stueck"]),                               # Teil eines Vorgangs?
    ({"papier_id": 2}, []),
])
def test_kauf_abweichungen(con, aenderung, erwartet):
    roh(con, "kauf", "2026-03-02", quelle="hand", stueck_e6=10 * MIO, netto_ct=100000, einstand_quelle="eigen")
    f = {"datum": "2026-03-02", "stueck_e6": 10 * MIO, "brutto_ct": 99000, "netto_ct": 100050, **aenderung}
    t = kandidaten.suche(con, beleg("kauf", **f))
    assert [x["stufe"] for x in t] == erwartet
    assert kandidaten.entscheide(t) == ("pruefen" if erwartet else "neu")


def test_betrag_25_euro_oder_kurs(con):
    roh(con, "kauf", "2026-03-02", quelle="hand", stueck_e6=1 * MIO, netto_ct=30000, einstand_quelle="eigen")
    assert kurz(kandidaten.suche(con, beleg("kauf", "2026-03-02", stueck_e6=MIO, netto_ct=32400)))[0][1] == "passt"   # 24 EUR
    roh(con, "kauf", "2026-03-02", papier_id=2, quelle="hand", stueck_e6=1000 * MIO, netto_ct=1000000, kurs=10.0, einstand_quelle="eigen")
    assert kurz(kandidaten.suche(con, beleg("kauf", "2026-03-02", papier_id=2, stueck_e6=1000 * MIO, netto_ct=1200000, kurs=10.4)))[0][1] == "passt"


def test_eingang_von_hand_trifft_kaufbeleg(con):
    h = roh(con, "einlieferung", "2026-03-02", quelle="hand", stueck_e6=10 * MIO, netto_ct=100000, einstand_quelle="eigen")
    assert kurz(kandidaten.suche(con, beleg("kauf", "2026-03-02", stueck_e6=10 * MIO, netto_ct=100000))) == [(h, "passt", True)]
    assert kandidaten.suche(con, beleg("verkauf", "2026-03-02", stueck_e6=10 * MIO, netto_ct=100000)) == []


def test_beleg_kommt_nicht_nie_automatisch(con):
    h = roh(con, "kauf", "2026-03-02", quelle="hand", stueck_e6=10 * MIO, netto_ct=100000, einstand_quelle="eigen", beleg_erwartet=0)
    t = kandidaten.suche(con, beleg("kauf", "2026-03-02", stueck_e6=10 * MIO, netto_ct=100000))
    assert kurz(t) == [(h, "passt", False)] and kandidaten.entscheide(t) == "pruefen"


def test_handeingabe_mit_beleg_ist_kein_kandidat_mehr(con):
    h = roh(con, "kauf", "2026-03-02", quelle="hand", stueck_e6=10 * MIO, netto_ct=100000, einstand_quelle="eigen")
    dokument(con, 1)
    bezug(con, h, 1)
    assert kandidaten.suche(con, beleg("kauf", "2026-03-02", stueck_e6=10 * MIO, netto_ct=100000)) == []


def test_zwei_kandidaten_ergeben_rueckfrage(con):
    roh(con, "kauf", "2026-03-02", quelle="hand", stueck_e6=10 * MIO, netto_ct=100000, einstand_quelle="eigen")
    roh(con, "kauf", "2026-03-03", quelle="hand", stueck_e6=10 * MIO, netto_ct=100000, einstand_quelle="eigen")
    t = kandidaten.suche(con, beleg("kauf", "2026-03-02", stueck_e6=10 * MIO, netto_ct=100000))
    assert len(t) == 2 and kandidaten.entscheide(t) == "pruefen"


def test_hand_dividende_und_beleg_mit_anderem_betrag(con):
    h = roh(con, "dividende", "2026-05-15", quelle="hand", netto_ct=8000)   # Handeingabe mit Ex-Tag und rund 80 EUR
    b = beleg("dividende", "2026-05-19", ex_tag="2026-05-14", brutto_ct=10500, steuern_ct=2732, netto_ct=7768)
    t = kandidaten.suche(con, b)
    assert kurz(t) == [(h, "passt", True)] and kandidaten.entscheide(t) == "verknuepfen"
    assert kandidaten.suche(con, beleg("ausschuettung", "2026-05-19", netto_ct=7768))[0]["buchung_id"] == h
    assert kandidaten.suche(con, beleg("dividende", "2026-05-28", netto_ct=7768)) == []
    assert [x["stufe"] for x in kandidaten.suche(con, beleg("dividende", "2026-05-19", netto_ct=4000))] == ["betrag"]


def test_storno_ist_kein_kandidat(con):
    roh(con, "dividende", "2026-05-15", quelle="hand", netto_ct=7768)
    o = roh(con, "dividende", "2026-05-19", netto_ct=7768)
    assert kandidaten.suche(con, beleg("dividende", "2026-05-19", netto_ct=-7768, storno_von=o)) == []


def test_gebuehr_und_steuer_auf_den_cent(con):
    h = roh(con, "gebuehr", "2026-06-30", papier_id=None, unterart="depotentgelt", netto_ct=-4500, quelle="hand")
    assert kurz(kandidaten.suche(con, beleg("gebuehr", "2026-07-02", papier_id=None, unterart="depotentgelt", netto_ct=-4500))) == [(h, "passt", True)]
    assert kandidaten.suche(con, beleg("gebuehr", "2026-07-02", papier_id=None, unterart="depotentgelt", netto_ct=-4501)) == []
    # andere Art, gleicher Betrag und Tag: nie automatisch, aber Prüfpunkt
    assert kurz(kandidaten.suche(con, beleg("steuer", "2026-07-02", papier_id=None, unterart="depotentgelt", netto_ct=-4500))) == [(h, "andere_art", False)]


@pytest.mark.parametrize("art, f", [("split", dict(verh_z=2, verh_n=1)), ("abspaltung", dict(stueck_e6=MIO, netto_ct=100, gegen_papier_id=2)),
                                    ("bezug", dict(stueck_e6=MIO, netto_ct=100)), ("knockout", dict(stueck_e6=MIO, netto_ct=0))])
def test_kapitalmassnahmen_papier_und_zehn_tage(con, art, f):
    h = roh(con, art, "2026-06-01", quelle="hand", **f)
    assert kurz(kandidaten.suche(con, beleg(art, "2026-06-11", **f))) == [(h, "passt", True)]
    if "stueck_e6" in f:   # andere Stückzahl: nur über Prüfpunkt
        assert kandidaten.entscheide(kandidaten.suche(con, beleg(art, "2026-06-11", **{**f, "stueck_e6": 3 * MIO}))) == "pruefen"
    assert kandidaten.suche(con, beleg(art, "2026-06-12", **f)) == []


def test_lockere_suche_bei_tippfehler(con):
    h = roh(con, "kauf", "2026-04-02", papier_id=2, quelle="hand", stueck_e6=10 * MIO, netto_ct=100000, einstand_quelle="eigen")
    b = beleg("kauf", "2026-03-02", stueck_e6=10 * MIO, netto_ct=100050)
    assert kandidaten.suche(con, b) == []
    t = kandidaten.locker(con, b)
    assert kurz(t) == [(h, "locker", False)] and kandidaten.entscheide(t) == "pruefen"
    assert kandidaten.locker(con, beleg("kauf", "2026-03-02", stueck_e6=9 * MIO, netto_ct=100050)) == []
    assert kandidaten.locker(con, beleg("kauf", "2026-01-02", stueck_e6=10 * MIO, netto_ct=100050)) == []  # > 40 Tage


def test_handeingabe_sammelt_teilbelege(con):
    h = roh(con, "kauf", "2026-03-02", quelle="hand", stueck_e6=10 * MIO, netto_ct=100000, einstand_quelle="eigen")
    dokument(con, 1)
    con.execute("INSERT INTO beleg_bezug(buchung_id,dokument_id,rolle) VALUES (?,1,'teil')", (h,))
    con.execute("""INSERT INTO korrektur(buchung_id,feld,wert_alt,wert_neu,grund) VALUES (?, 'beleg_verknuepft', '{}',
                   '{"dokumente":[1],"rolle":"teil","werte":{"stueck_e6":4000000}}', 'Teil davon')""", (h,))
    assert kandidaten.gesammelt_e6(con, h) == 4 * MIO
    assert kurz(kandidaten.suche(con, beleg("kauf", "2026-03-02", stueck_e6=6 * MIO, netto_ct=60000))) == [(h, "teil", False)]
    assert kandidaten.suche(con, beleg("kauf", "2026-03-02", stueck_e6=7 * MIO, netto_ct=70000)) == []


def test_gegenrichtung_findet_vorhandene_belegbuchung(con):
    b = roh(con, "kauf", "2026-03-03", stueck_e6=10 * MIO, netto_ct=100050)
    dokument(con, 1)
    bezug(con, b, 1)
    hand = beleg("kauf", "2026-03-02", stueck_e6=10 * MIO, netto_ct=100000)
    assert kandidaten.suche(con, hand) == []
    t = kandidaten.suche(con, hand, gegen="alle")
    assert [(x["buchung_id"], x["mit_beleg"], x["stufe"]) for x in t] == [(b, True, "passt")]

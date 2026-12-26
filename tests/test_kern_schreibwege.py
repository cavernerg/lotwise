"""Schreibwege (Anlegen, Korrigieren, Verknüpfen, Stapel): je Grenzfall ein Nachweis."""
import pathlib
import sqlite3

import pytest

from lotwise import db
from lotwise.kern import buchen, kandidaten
from lotwise.kern.ableitung import ableiten
from lotwise.kern.verknuepfen import loesen, verknuepfen
from tests.muster.depot import dokument, kein_kurs, leere_db, papier, roh

MIO = 10**6
A, B = "ZZ00AAAA0001", "ZZ00BBBB0002"
GELD = "SELECT brutto_ct, stueckzinsen_ct, gebuehren_ct, steuern_ct, netto_ct FROM buchung WHERE id = ?"


@pytest.fixture
def con():
    c = leere_db(":memory:")
    papier(c, A, pid=1)
    papier(c, B, pid=2)
    return c


def an(c, art, datum, isin=A, **f):
    return buchen.anlegen(c, {"art": art, "isin": isin, "datum": datum, **f})


def geld(c, b):
    return tuple(c.execute(GELD, (b,)).fetchone())


def zeile(c, b):
    return {k: v for k, v in dict(c.execute("SELECT * FROM buchung WHERE id = ?", (b,)).fetchone()).items() if k != "erstellt"}


def entscheid(c, b):
    z, f = buchen.aus_api(c, {**b, "quelle": "import"})
    assert not f, f
    t = kandidaten.suche(c, {**z, "id": None}) or kandidaten.locker(c, {**z, "id": None})
    return kandidaten.entscheide(t), [x["stufe"] for x in t]


# Genanntes Netto bleibt

def test_korrektur_mit_genanntem_unveraendertem_netto(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2025-01-02", stueck=10, netto=1000.0)
    buchen.korrigieren(con, v, {"netto": 1000.0, "steuern": 50.0})
    assert geld(con, v) == (105000, 0, 0, 5000, 100000)


def test_beleg_mit_genanntem_netto_und_steuer(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2025-01-02", stueck=10, netto=1000.0)
    dokument(con, 1)
    verknuepfen(con, v, 1, {"datum": "2025-01-02", "stueck": 10, "netto": 1000.0, "steuern": 50.0})
    assert geld(con, v) == (105000, 0, 0, 5000, 100000)


# Korrektur ist eine Einheit

def test_begleitzeile_nicht_allein_zuruecknehmbar(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2025-01-02", stueck=10, netto=100.0)
    ids = buchen.korrigieren(con, v, {"netto": 1100.0})
    with pytest.raises(buchen.Konflikt) as f:
        buchen.ruecknehmen(con, ids[1])
    assert f.value.grund == "teil_einer_korrektur" and f.value.daten["korrektur_id"] == ids[0]


def test_hinweis_zeigt_auf_hauptzeile_und_satz_bleibt_stimmig(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2025-01-02", stueck=10, netto=100.0)
    k1 = buchen.korrigieren(con, v, {"netto": 200.0})
    k2 = buchen.korrigieren(con, v, {"brutto": 300.0})
    with pytest.raises(buchen.Konflikt) as f:
        buchen.ruecknehmen(con, k1[0])
    assert f.value.daten["korrektur_id"] == k2[0]
    buchen.ruecknehmen(con, k2[0])
    buchen.ruecknehmen(con, k1[0])
    assert geld(con, v) == (10000, 0, 0, 0, 10000)


def test_ruecknahme_mit_widerspruechlichem_satz_abgelehnt(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2025-01-02", stueck=10, netto=1000.0)
    (k1, *_) = buchen.korrigieren(con, v, {"brutto": 1100.0, "netto": 1100.0})
    buchen.korrigieren(con, v, {"steuern": 50.0, "netto": 1050.0})
    with pytest.raises(buchen.Konflikt) as f:
        buchen.ruecknehmen(con, k1)
    assert f.value.grund in ("spaetere_korrektur", "geldsatz")


# Gleicher Betrag und Tag ist immer mindestens ein Prüfpunkt

@pytest.mark.parametrize("art", ["kupon", "kapitalrueckzahlung", "bezugsrecht", "thesaurierung", "sachdividende"])
def test_hand_dividende_gegen_andere_ertragsart(con, art):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    an(con, "dividende", "2024-01-04", netto=80.0)
    entscheidung, stufen = entscheid(con, {"art": art, "isin": A, "datum": "2024-01-04", "netto": 80.0})
    assert entscheidung == ("verknuepfen" if art == "sachdividende" else "pruefen")


def test_gegenrichtung_hand_dividende_findet_kupon(con):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    k = buchen.anlegen(con, {"art": "kupon", "isin": A, "datum": "2024-06-04", "netto": 33.0, "quelle": "import"})
    assert [t["buchung_id"] for t in buchen.pruefe(con, {"art": "dividende", "isin": A, "datum": "2024-06-04", "netto": 33.0}).treffer] == [k]


def test_gebuehr_und_steuer_gleichen_betrags(con):
    buchen.anlegen(con, {"art": "gebuehr", "datum": "2024-12-31", "unterart": "depotentgelt", "netto": -45.0})
    assert entscheid(con, {"art": "steuer", "datum": "2024-12-31", "unterart": "depotentgelt", "netto": -45.0})[0] == "pruefen"


# Stückzinsen

def test_stueckzinsen_im_geldsatz_und_im_erloes(con):
    k = an(con, "kauf", "2024-01-02", stueck=1000, brutto=980.0, stueckzinsen=50.0, gebuehren=10.0, netto=1040.0, einheit="prozent")
    v = an(con, "verkauf", "2024-06-03", stueck=1000, brutto=990.0, stueckzinsen=20.0, gebuehren=10.0, netto=1000.0, einheit="prozent")
    t = ableiten(con, kein_kurs).tranchen[0]
    assert t["einstand"] == 1040.0 and t["abgaenge"][0]["brutto"] == 1010.0 and t["abgaenge"][0]["stueckzinsen"] == 20.0
    assert geld(con, k)[1] == 5000 and geld(con, v)[1] == 2000
    with pytest.raises(buchen.Regelverstoss) as f:
        an(con, "kauf", "2024-01-02", stueck=1000, brutto=980.0, gebuehren=10.0, netto=1040.0)
    assert "netto" in f.value.felder
    with pytest.raises(buchen.Regelverstoss) as f:
        an(con, "dividende", "2024-01-02", netto=1.0, stueckzinsen=1.0)
    assert "stueckzinsen" in f.value.felder


def test_stueckzinsen_korrektur_leitet_netto_ab(con):
    k = buchen.anlegen(con, {"art": "kauf", "isin": A, "datum": "2024-01-02", "stueck": 1000, "brutto": 980.0, "stueckzinsen": 50.0,
                             "gebuehren": 10.0, "netto": 1040.0, "quelle": "import"})
    assert not ableiten(con, kein_kurs).hinweise
    buchen.korrigieren(con, k, {"gebuehren": 11.0})
    assert geld(con, k) == (98000, 5000, 1100, 0, 104100)


# Migration

def test_sicherung_vor_jeder_migration_neu(tmp_path):
    p = tmp_path / "x.sqlite"
    c = leere_db(p)
    papier(c, A, pid=1)
    c.close()
    m = tmp_path / "m"
    m.mkdir()
    (m / "005_x.sql").write_text("SELECT * FROM gibtsnicht;")   # nach der letzten echten Stufe
    with pytest.raises(sqlite3.Error):
        db.oeffnen(p, m)
    c = db.oeffnen(p, None)
    an(c, "kauf", "2024-01-02", stueck=1, netto=1.0)
    c.close()
    (m / "005_x.sql").write_text("ALTER TABLE depot ADD COLUMN farbe TEXT;")
    db.oeffnen(p, m).close()
    sicherungen = sorted((tmp_path / "sicherung").glob("vor-migration-005-*.sqlite"))
    assert len(sicherungen) == 2
    assert sqlite3.connect(sicherungen[-1]).execute("SELECT count(*) FROM buchung").fetchone()[0] == 1


def _tabellen_mit_regeln():
    c = leere_db(":memory:")
    namen = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    return [t for t in namen if c.execute(f"SELECT count(*) FROM pragma_foreign_key_list('{t}')").fetchone()[0]
            or c.execute("SELECT count(*) FROM sqlite_master WHERE type = 'trigger' AND (tbl_name = ? OR sql LIKE ?)", (t, f"% {t}%")).fetchone()[0]]


@pytest.mark.parametrize("tabelle", _tabellen_mit_regeln())
def test_jede_tabelle_in_einer_stufe_umbaubar(tmp_path, tabelle):
    p = tmp_path / "x.sqlite"
    c = leere_db(p)
    papier(c, A, pid=1)
    dokument(c, 1)
    b = an(c, "kauf", "2024-01-02", stueck=1, netto=1.0)
    verknuepfen(c, b, 1, {"netto": 2.0})
    sql = c.execute("SELECT sql FROM sqlite_master WHERE name = ?", (tabelle,)).fetchone()[0]
    neben = [r[0] for r in c.execute("SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN ('index','trigger') AND sql IS NOT NULL",
                                     (tabelle,))]
    c.close()
    m = tmp_path / "m"
    m.mkdir()
    (m / "002_umbau.sql").write_text(sql.replace(f"CREATE TABLE {tabelle}", "CREATE TABLE neu_", 1) + f";\nINSERT INTO neu_ SELECT * FROM {tabelle};\n"
                                     f"DROP TABLE {tabelle};\nALTER TABLE neu_ RENAME TO {tabelle};\n" + ";\n".join(neben) + ";\n", encoding="utf-8")
    c = db.oeffnen(p, m)
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1 and not c.execute("PRAGMA foreign_key_check").fetchall()
    buchen.korrigieren(c, b, {"notiz": "danach"})
    loesen(c, b, 1)
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("DELETE FROM buchung")


# aktiv nur über außer Kraft und Rücknahme

def test_aktiv_nicht_ueber_korrektur(con):
    b = an(con, "kauf", "2024-01-02", stueck=10, netto=5.0)
    with pytest.raises(buchen.Regelverstoss):
        buchen.korrigieren(con, b, {"aktiv": 0})
    (k,) = buchen.ausser_kraft(con, b)
    buchen.ruecknehmen(con, k)
    assert zeile(con, b)["aktiv"] == 1


# Kleines

def test_vorschau_der_auslieferung_mit_kurs(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    p = buchen.pruefe(con, {"art": "auslieferung", "isin": A, "datum": "2025-01-02", "stueck": 10}, kurs_eur=lambda p, d: 120.0)
    assert p.vorschau[0]["erloes_anteil"] == 1200.0


def test_genanntes_brutto_vor_marktwert(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    x = {"art": "auslieferung", "isin": A, "datum": "2025-01-02", "stueck": 10, "brutto": 500.0, "gebuehren": 5.0}
    assert buchen.pruefe(con, x, kurs_eur=lambda p, d: 120.0).gueltig
    b = buchen.anlegen(con, x, kurs_eur=lambda p, d: 120.0)
    assert geld(con, b) == (50000, 0, 500, 0, 49500)


def test_pruefpunkt_offen_schliesst_nach_korrektur(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    b = an(con, "auslieferung", "2025-01-02", stueck=10)
    e = an(con, "einlieferung", "2025-02-02", stueck=1)
    buchen.korrigieren(con, b, {"netto": 700.0})
    buchen.korrigieren(con, e, {"netto": 7.0})
    assert [r[0] for r in con.execute("SELECT status FROM pruefpunkt ORDER BY id")] == ["erledigt", "erledigt"]


def test_hauptbeleg_ohne_steuerfeld_heisst_null(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = an(con, "verkauf", "2025-01-02", stueck=10, netto=1000.0, steuern=50.0)
    dokument(con, 1)
    verknuepfen(con, v, 1, {"datum": "2025-01-02", "stueck": 10, "brutto": 1040.0, "netto": 1040.0})
    assert geld(con, v) == (104000, 0, 0, 0, 104000)


def test_korrigiert_bleibt_bis_handwerte_abgeloest(con):
    b = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    buchen.korrigieren(con, b, {"netto": 1001.0})
    dokument(con, 1)
    verknuepfen(con, b, 1, {"stueck": 4, "netto": 400.0, "datum": "2024-01-02"}, rolle="teil")
    t = ableiten(con, kein_kurs).tranchen[0]
    assert t["einstand"] == 1001.0 and t["korrigiert"] == ["netto"]


def test_konto_unterart_per_korrektur_nur_aus_liste(con):
    b = buchen.anlegen(con, {"art": "gebuehr", "datum": "2024-12-31", "unterart": "depotentgelt", "netto": -45.0})
    with pytest.raises(buchen.Regelverstoss):
        buchen.korrigieren(con, b, {"unterart": "quatsch"})


def test_winziger_verkauf_ohne_bestand_gibt_hinweis(con):
    v = an(con, "verkauf", "2024-01-02", stueck=0.0001, netto=1000.0)
    assert [(h["art"], h["buchung_id"]) for h in ableiten(con, kein_kurs).hinweise] == [("abgang_ohne_bestand", v)]


def test_split_nur_einmal_fuer_alle_depots(con):
    con.execute("INSERT INTO depot(id, name) VALUES ('zwei', 'Z')")
    buchen.anlegen(con, {"art": "split", "isin": A, "depot": "eigen", "datum": "2024-06-02", "verh_z": 2, "verh_n": 1})
    with pytest.raises(buchen.Regelverstoss) as f:
        buchen.anlegen(con, {"art": "split", "isin": A, "depot": "zwei", "datum": "2024-06-02", "verh_z": 2, "verh_n": 1})
    assert "datum" in f.value.felder


def test_storno_eines_stornos_abgelehnt(con):
    k = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    s = an(con, "kauf", "2024-01-03", stueck=10, netto=1000.0, storno_von=k)
    with pytest.raises(buchen.Regelverstoss) as f:
        an(con, "kauf", "2024-01-04", stueck=10, netto=1000.0, storno_von=s)
    assert "storno_von" in f.value.felder


def test_storno_mit_anderem_betrag_abgelehnt(con):
    d = an(con, "dividende", "2024-05-02", brutto=10.0, steuern=2.0, netto=8.0)
    with pytest.raises(buchen.Regelverstoss):
        an(con, "dividende", "2024-05-02", brutto=-11.0, steuern=-3.0, netto=-8.0, storno_von=d)


def test_ruecknahme_trotz_geltendem_beleg_abgelehnt(con):
    b = an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    (k,) = buchen.korrigieren(con, b, {"netto": 1001.0})
    dokument(con, 1)
    verknuepfen(con, b, 1, {"datum": "2024-01-03", "stueck": 10, "netto": 1001.0})
    with pytest.raises(buchen.Konflikt) as f:
        buchen.ruecknehmen(con, k)
    assert f.value.grund == "beleg_gilt"


def test_staub_fehlmenge_in_stueckelung_am_tag(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = buchen.anlegen(con, {"art": "verkauf", "isin": A, "datum": "2024-02-02", "stueck": 10.0005, "netto": 1000.0}, ueberverkauf_pruefen=False)
    an(con, "split", "2025-01-02", verh_z=1, verh_n=10)
    assert ableiten(con, kein_kurs).ueberverkauf == {v: 500}


def test_staub_rest_in_stueckelung_am_tag(con):
    an(con, "kauf", "2024-01-02", stueck=10.0005, netto=1000.0)
    an(con, "verkauf", "2024-02-02", stueck=10, netto=1000.0)
    an(con, "split", "2025-01-02", verh_z=1, verh_n=10)
    assert ableiten(con, kein_kurs).tranchen[0]["rest"] == 0.00005


def test_festgeschriebene_auslieferung_mit_gebuehren(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    b = buchen.anlegen(con, {"art": "auslieferung", "isin": A, "datum": "2025-01-02", "stueck": 10, "gebuehren": 5.0}, kurs_eur=kein_kurs)
    buchen.marktwert_festschreiben(con, lambda p, d: 100.0)
    assert geld(con, b) == (100500, 0, 500, 0, 100000)


def test_brutto_aus_netto_beim_zugang(con):
    k = an(con, "kauf", "2024-01-02", stueck=10, brutto=988.0, netto=1000.0, gebuehren=10.0, steuern=2.0)
    v = an(con, "verkauf", "2024-03-02", stueck=10, netto=1000.0, gebuehren=10.0, steuern=2.0)
    buchen.korrigieren(con, k, {"netto": 1100.0})
    assert geld(con, k) == (108800, 0, 1000, 200, 110000) and geld(con, v) == (101200, 0, 1000, 200, 100000)


# --- Art, Geldfelder und Splits ---

def test_art_wechsel_nur_ausdruecklich(con):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    h = an(con, "dividende", "2024-01-04", netto=80.0)
    dokument(con, 1)
    with pytest.raises(buchen.Regelverstoss):
        verknuepfen(con, h, 1, {"art": "kupon", "datum": "2024-01-04", "netto": 80.0})
    verknuepfen(con, h, 1, {"art": "kupon", "datum": "2024-01-04", "netto": 80.0}, art_wechsel=True)
    assert zeile(con, h)["art"] == "kupon"
    loesen(con, h, 1)
    assert zeile(con, h)["art"] == "dividende"
    v = an(con, "verkauf", "2024-02-02", stueck=1, netto=100.0)
    with pytest.raises(buchen.Regelverstoss):   # andere Geldrichtung bleibt verboten
        verknuepfen(con, v, 1, {"art": "kauf", "datum": "2024-02-02", "stueck": 1, "netto": 100.0}, art_wechsel=True)


@pytest.mark.parametrize("quelle", ["hand", "import"])
def test_mehrere_geldfelder_eine_einheit(con, quelle):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    v = buchen.anlegen(con, {"art": "verkauf", "isin": A, "datum": "2025-01-02", "stueck": 10, "netto": 1000.0, "quelle": quelle})
    vorher = geld(con, v)
    ids = buchen.korrigieren(con, v, {"netto": 900.0, "steuern": 50.0})
    zu = [r[0] for r in con.execute(f"SELECT zu_korrektur FROM korrektur WHERE id IN ({','.join(map(str, ids))}) ORDER BY id")]
    assert zu[0] is None and set(zu[1:]) == {ids[0]}
    buchen.ruecknehmen(con, ids[0])
    assert geld(con, v) == vorher


def test_split_sperre_ohne_stornos(con):
    s = an(con, "split", "2024-06-02", verh_z=2, verh_n=1)
    an(con, "split", "2024-06-02", verh_z=2, verh_n=1, storno_von=s)
    an(con, "split", "2024-06-02", verh_z=3, verh_n=1)   # Neuabrechnung nach Storno


def test_zwei_papiere_in_dasselbe_neue(con):
    papier(con, "ZZ00CCCC0003", pid=3)
    an(con, "kauf", "2020-01-02", stueck=10, netto=100.0)
    an(con, "kauf", "2020-01-02", isin=B, stueck=10, netto=100.0)
    for alt in (A, B):
        buchen.anlegen(con, {"art": "kennungswechsel", "isin": "ZZ00CCCC0003", "gegen_isin": alt, "datum": "2021-01-04", "verh_z": 1, "verh_n": 1})
    assert {t["isin"] for t in ableiten(con, kein_kurs).tranchen} == {"ZZ00CCCC0003"}


def test_hand_dividende_gegen_sachertrag(con):
    an(con, "kauf", "2023-01-02", stueck=100, netto=1000.0)
    h = an(con, "dividende", "2024-06-01", netto=74.0)
    assert entscheid(con, {"art": "wahldividende", "isin": A, "gegen_isin": A, "datum": "2024-06-03", "ex_tag": "2024-06-01",
                           "stueck": 4, "netto": 74.0, "einstand_quelle": "rechnerisch"}) == ("pruefen", ["andere_art"])
    assert entscheid(con, {"art": "abspaltung", "isin": B, "gegen_isin": A, "datum": "2024-06-03", "stueck": 2, "netto": 74.0,
                           "einstand_quelle": "konto"}) == ("pruefen", ["andere_art"])
    con.execute("UPDATE buchung SET aktiv = 0 WHERE id = ?", (h,))
    a = buchen.anlegen(con, {"art": "abspaltung", "isin": B, "gegen_isin": A, "datum": "2024-07-03", "stueck": 2, "netto": 30.0,
                             "steuern": 5.0, "einstand_quelle": "konto"})
    assert entscheid(con, {"art": "dividende", "isin": A, "datum": "2024-07-03", "netto": 25.0}) == ("pruefen", ["andere_art"])
    assert a


def test_notiz_und_ausser_kraft_trotz_widerspruechlichem_beleg(con):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    h = an(con, "verkauf", "2024-01-04", stueck=1, netto=100.0)
    dokument(con, 1)
    verknuepfen(con, h, 1, {"datum": "2024-01-04", "stueck": 1, "brutto": 120.0, "gebuehren": 0.0, "steuern": 0.0, "netto": 100.0})
    buchen.korrigieren(con, h, {"notiz": "Beleg rechnet anders"})
    buchen.ausser_kraft(con, h)


def test_eingang_nur_mit_brutto_und_beleg_nur_brutto(con):
    e = an(con, "einlieferung", "2024-01-02", stueck=10, brutto=500.0)
    assert (zeile(con, e)["netto_ct"], zeile(con, e)["einstand_quelle"]) == (50000, "eigen")
    h = an(con, "einlieferung", "2024-02-02", stueck=10, netto=100.0)
    dokument(con, 1)
    verknuepfen(con, h, 1, {"datum": "2024-02-02", "stueck": 10, "brutto": 120.0})
    assert (zeile(con, h)["netto_ct"], zeile(con, h)["einstand_quelle"]) == (12000, "abrechnung")


def test_stueckzinsen_vorzeichen_beim_abgang_ohne_brutto(con):
    an(con, "kauf", "2024-01-02", stueck=1000, netto=1000.0)
    v = an(con, "verkauf", "2024-06-03", stueck=1000, stueckzinsen=20.0, gebuehren=10.0, netto=1000.0)
    assert geld(con, v) == (99000, 2000, 1000, 0, 100000)


def test_stueckzinsen_summe_der_teilbelege(con):
    h = an(con, "kauf", "2024-01-02", stueck=1000, netto=1040.0, einheit="prozent")
    dokument(con, 1)
    dokument(con, 2)
    for n, (s, b, z) in ((1, (400, 392.0, 20.0)), (2, (600, 588.0, 40.0))):
        verknuepfen(con, h, n, {"datum": "2024-01-02", "stueck": s, "brutto": b, "stueckzinsen": z, "netto": b + z}, rolle="teil")
    assert geld(con, h) == (98000, 6000, 0, 0, 104000)


def test_andere_art_braucht_passenden_betrag(con):
    an(con, "kauf", "2023-01-02", stueck=10, netto=1000.0)
    an(con, "dividende", "2024-01-04", netto=80.0)
    assert entscheid(con, {"art": "kupon", "isin": A, "datum": "2024-01-04", "netto": 300.0}) == ("neu", [])


def test_sachertrag_braucht_passenden_betrag(con):
    an(con, "kauf", "2023-01-02", stueck=100, netto=1000.0)
    an(con, "dividende", "2024-06-01", netto=74.0)
    assert entscheid(con, {"art": "abspaltung", "isin": B, "gegen_isin": A, "datum": "2024-06-03", "stueck": 2, "netto": 300.0,
                           "einstand_quelle": "konto"}) == ("neu", [])


# Steuer ohne Ertrag: vor Steuern 0, das Netto ist allein Steuer

@pytest.mark.parametrize("art, netto, satz", [
    ("vorabpauschale", -5.12, (0, 0, 0, 512, -512)),        # vorher −5,12 € vor Steuern
    ("thesaurierung", -26.38, (0, 0, 0, 2638, -2638)),
    ("steuer", 50.0, (0, 0, 0, -5000, 5000)),               # Erstattung: vorher 50 € Gewinn vor Steuern
    ("steuer", -12.0, (0, 0, 0, 1200, -1200)),
    ("gebuehr", -20.0, (-2000, 0, 0, 0, -2000))])           # eine Gebühr mindert auch den Gewinn vor Steuern
def test_steuer_ohne_genanntes_brutto(con, art, netto, satz):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    b = an(con, art, "2024-05-02", netto=netto)
    assert geld(con, b) == satz
    (t,) = ableiten(con, kein_kurs).tranchen
    assert [(e["brutto"], e["netto"]) for e in t["ertraege"]] == [(satz[0] / 100, netto)]


def test_brutto_gleich_netto_zaehlt_0_nur_ausgezahlte_thesaurierung_hat_eines(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    assert geld(con, an(con, "thesaurierung", "2024-05-02", brutto=100.0, steuern=26.38, netto=73.62)) == (10000, 0, 0, 2638, 7362)
    assert geld(con, an(con, "vorabpauschale", "2024-05-03", steuern=2.0, netto=-2.0)) == (0, 0, 0, 200, -200)
    assert geld(con, an(con, "steuer", "2024-05-04", brutto=-7.0, netto=-7.0)) == (0, 0, 0, 700, -700)
    assert geld(con, an(con, "steuer", "2024-05-05", brutto=0, netto=-7.0)) == (0, 0, 0, 700, -700)


def test_korrektur_des_betrags_laesst_vor_steuern_0(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    for art in ("steuer", "vorabpauschale"):
        b = an(con, art, "2024-05-02", netto=-5.12)
        ids = buchen.korrigieren(con, b, {"netto": -6.0})
        assert geld(con, b) == (0, 0, 0, 600, -600)
        buchen.ruecknehmen(con, ids[0])
        assert geld(con, b) == (0, 0, 0, 512, -512)
    alt = roh(con, "steuer", "2024-06-02", papier_id=1, brutto_ct=5000, netto_ct=5000)      # so stehen ältere Buchungen da
    buchen.korrigieren(con, alt, {"brutto": 0})                         # der Nutzer stellt sie selbst um
    assert geld(con, alt) == (0, 0, 0, -5000, 5000)


def test_storno_einer_aelteren_buchung_passt_weiter(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    alt = roh(con, "steuer", "2024-06-02", papier_id=1, brutto_ct=5000, netto_ct=5000)
    assert geld(con, an(con, "steuer", "2024-06-03", netto=-50.0, storno_von=alt)) == (-5000, 0, 0, 0, -5000)
    neu = an(con, "steuer", "2024-07-02", netto=50.0)
    assert geld(con, an(con, "steuer", "2024-07-03", netto=-50.0, storno_von=neu)) == (0, 0, 0, 5000, -5000)


def test_verschiedene_steuerbetraege_sind_nicht_derselbe_vorgang(con):
    """Vor Steuern steht bei beiden 0; verglichen wird der bezahlte Betrag."""
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    an(con, "steuer", "2024-05-02", netto=-300.0)
    assert entscheid(con, {"art": "steuer", "isin": A, "datum": "2024-05-03", "netto": -80.0})[1] == []
    an(con, "vorabpauschale", "2024-01-03", isin=A, netto=-300.0)
    assert entscheid(con, {"art": "vorabpauschale", "isin": A, "datum": "2024-01-04", "netto": -80.0})[1] == ["betrag"]


def test_beleg_zur_handeingabe_laesst_vor_steuern_0(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    b = an(con, "steuer", "2024-05-02", netto=-12.0)
    dokument(con, 1)
    verknuepfen(con, b, 1, {"datum": "2024-05-02", "netto": -12.5})
    assert geld(con, b) == (0, 0, 0, 1250, -1250)


def test_eigener_export_nennt_den_betrag_noch_einmal(con):
    an(con, "kauf", "2024-01-02", stueck=10, netto=1000.0)
    assert geld(con, an(con, "steuer", "2024-05-02", brutto=0.0, steuern=12.0, netto=-12.0)) == (0, 0, 0, 1200, -1200)
    with pytest.raises(buchen.Regelverstoss) as f:
        an(con, "steuer", "2024-05-02", steuern=5.0, netto=-12.0)
    assert "steuern" in f.value.felder

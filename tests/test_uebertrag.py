"""Übertrag zwischen eigenen Depots: weder Verkauf noch Kauf. Kaufpreis und Kaufdatum gehen mit, der Gewinn zählt einmal.
Alle Papiere, Kurse und Beträge sind erfunden."""
import datetime as dt

import pytest

from lotwise import db
from lotwise.ausgabe import depot_json, kennzahlen
from lotwise.einlesen import antworten, nachpruefung, uebertraege
from lotwise.kern import buchen, regeln
from lotwise.kern.ableitung import LOS, ableiten
from tests.muster import depot as muster

ISIN = "ZZ00UEBR0001"


@pytest.fixture
def con(tmp_path):
    con = muster.leere_db(tmp_path / "u.sqlite", "alt")
    con.execute("INSERT INTO depot(id, name) VALUES ('neu', 'Neu')")
    pid = muster.papier(con, ISIN, kursquelle="yahoo", symbol="UEBR")
    tage = [("2020-01-02", 50), ("2022-01-03", 60), ("2024-01-02", 70), ("2024-06-03", 80), ("2024-12-30", 80)]
    con.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, ?, 'yahoo', ?, 'EUR', 'ok')", [(pid, t, k) for t, k in tage])
    yield con
    con.close()


def b(con, art, tag, stueck, netto, depot="alt", **f):
    ct = None if netto is None else round(netto * 100)
    if art == "auslieferung":
        f.setdefault("brutto_ct", ct)
    if art == "einlieferung":
        f.setdefault("einstand_quelle", "marktwert")
    return muster.roh(con, art, tag, 1, depot=depot, stueck_e6=round(stueck * 1e6), netto_ct=ct, **f)


def zahlen(con, von=None, bis=None, depot=None):
    r = kennzahlen.Rechner(depot_json.daten(con, "x", "2024-12-30"))
    ts = [t for t in r.tranchen if depot in (None, t["depot"])]
    rs = r.berechne(von, bis or r.stand, ts)
    return r.kopfzahlen(rs)


def lose(con, depot="neu", folge=None):
    return [(t["kaufdatum"], t["stueck"], t["einstand"], t["rest"]) for t in ableiten(con, None, folge).tranchen if t["depot"] == depot]


@pytest.mark.parametrize("ein", [
    dict(netto=8000), dict(netto=5000, einstand_quelle="eigen"), dict(netto=5000, einstand_quelle="eigen", ex_tag="2020-01-02"),
    dict(netto=None), dict(netto=8000, einstand_quelle="eigen")])
@pytest.mark.parametrize("tag", ["2024-06-03", "2024-06-07", "2024-05-31"])
def test_gewinn_zaehlt_einmal(con, ein, tag):
    """5.000 € Kauf, Übertrag beim Wert von 8.000 €: 3.000 € Gewinn, gleich was im neuen Depot eingetragen ist und wer zuerst bucht."""
    b(con, "kauf", "2020-01-02", 100, 5000)
    b(con, "auslieferung", "2024-06-03", 100, 8000)
    b(con, "einlieferung", tag, 100, depot="neu", **ein)
    z = zahlen(con)
    assert (z["gewinn"], z["wert"]) == pytest.approx((3000, 8000))
    assert zahlen(con, "2024-01-01")["gewinn"] == pytest.approx(8000 - 6000)              # Beginn zum Kurs vom Vortag (60 €)
    assert zahlen(con, "2024-07-01")["gewinn"] == pytest.approx(0)
    (alt,) = [t for t in ableiten(con, None).tranchen if t["depot"] == "alt"]
    (neu,) = [t for t in ableiten(con, None).tranchen if t["depot"] == "neu"]
    assert alt["abgaenge"][0]["netto"] == neu["einstand"] and neu["kaufdatum"] == "2020-01-02"
    assert alt["abgaenge"][0]["datum"] == neu["datum"] == neu["eingang"] == tag           # im Verlauf nie doppelt und nie weg
    assert neu["einstand"] == (8000 if ein == dict(netto=8000, einstand_quelle="eigen") else 5000)


def test_mehrere_kaeufe_behalten_preis_datum_und_reihenfolge(con):
    b(con, "kauf", "2020-01-02", 60, 3000, gebuehren_ct=1000)
    b(con, "kauf", "2022-01-03", 60, 3600)
    b(con, "auslieferung", "2024-06-03", 90, 7200)
    bid = b(con, "einlieferung", "2024-06-05", 90, 7200, depot="neu")
    assert lose(con) == [("2020-01-02", 60, 3000, 60), ("2022-01-03", 30, 1800, 30)]
    assert [t["id"] for t in ableiten(con, None).tranchen if t["depot"] == "neu"] == [bid, bid + LOS]
    b(con, "kauf", "2021-01-04", 10, 600, depot="neu")                                    # zwischen den beiden übertragenen
    b(con, "verkauf", "2024-07-01", 65, 5200, depot="neu")
    assert sorted(lose(con)) == [("2020-01-02", 60, 3000, 0), ("2021-01-04", 10, 600, 5), ("2022-01-03", 30, 1800, 30)]
    z = zahlen(con)
    assert z["gewinn"] == pytest.approx(5200 + 65 * 80 - 7200)
    assert sum(t["gebuehren"] + sum(a["gebuehren"] for a in t["abgaenge"]) for t in ableiten(con, None).tranchen) == pytest.approx(10)


def test_weitergereicht_und_zwei_eingaenge_am_selben_tag(con):
    con.execute("INSERT INTO depot(id, name) VALUES ('drei', 'Drei')")
    b(con, "kauf", "2020-01-02", 50, 2500)
    b(con, "kauf", "2022-01-03", 50, 3000)
    b(con, "auslieferung", "2023-01-02", 100, 6000)
    b(con, "einlieferung", "2023-01-04", 30, 1800, depot="neu")
    b(con, "einlieferung", "2023-01-04", 70, 4200, depot="neu")
    assert lose(con) == [("2020-01-02", 30, 1500, 30), ("2020-01-02", 20, 1000, 20), ("2022-01-03", 50, 3000, 50)]
    b(con, "auslieferung", "2024-06-03", 100, 8000, depot="neu")
    b(con, "einlieferung", "2024-06-04", 100, 8000, depot="drei")
    assert [x[:3] for x in lose(con, "drei")] == [("2020-01-02", 30, 1500), ("2020-01-02", 20, 1000), ("2022-01-03", 50, 3000)]
    assert zahlen(con)["gewinn"] == pytest.approx(8000 - 5500)


def test_unbekannter_kaufpreis_im_alten_depot(con):
    b(con, "einlieferung", "2020-01-02", 100, None)
    b(con, "auslieferung", "2024-06-03", 100, 8000)
    b(con, "einlieferung", "2024-06-04", 100, 8000, depot="neu")
    assert lose(con) == [("2020-01-02", 100, 8000, 100)]                                   # der eigene Wert, wie bisher
    con.execute("UPDATE buchung SET netto_ct = 500000, einstand_quelle = 'eigen' WHERE id = 1")
    assert lose(con) == [("2020-01-02", 100, 5000, 100)] and zahlen(con)["gewinn"] == pytest.approx(3000)


def test_kein_paar(con):
    """Andere Stückzahl, dasselbe Depot oder mehr als 30 Tage: Ausgang und Eingang stehen für sich; das Kaufdatum von Hand gilt."""
    b(con, "kauf", "2020-01-02", 100, 5000)
    b(con, "auslieferung", "2024-06-03", 100, 8000)
    b(con, "einlieferung", "2024-07-15", 100, 8000, depot="neu", ex_tag="2020-01-02")
    alt, neu = ableiten(con, None).tranchen
    assert alt["abgaenge"][0]["netto"] == 8000 and "uebertrag" not in neu
    assert (neu["datum"], neu["kaufdatum"], neu["eingang"]) == ("2020-01-02", "2020-01-02", "2024-07-15")


def test_buchungen_zwischen_eingang_und_ausgang(con):
    """Der Eingang ist zuerst gebucht und dazwischen kauft das alte Depot noch: Die Käufe sind nicht sicher, der Wert hebt sich trotzdem auf."""
    b(con, "kauf", "2020-01-02", 100, 5000)
    b(con, "einlieferung", "2024-06-03", 100, 5000, depot="neu", einstand_quelle="eigen")
    b(con, "kauf", "2024-06-04", 10, 800)
    b(con, "auslieferung", "2024-06-06", 100, 8000)
    assert zahlen(con)["gewinn"] == pytest.approx(110 * 80 - 5800)


# --- von Hand eingetragenes: gilt, wird nie still überschrieben, eine Abweichung ist eine Frage ---
def _paar(con, **ein):
    b(con, "kauf", "2020-01-02", 100, 5000)
    b(con, "auslieferung", "2024-06-03", 100, 8000)
    return b(con, "einlieferung", "2024-06-05", 100, 8000, depot="neu", **ein)


def _fragen(con):
    return [dict(r) for r in con.execute("SELECT id, unterart, text FROM pruefpunkt WHERE status = 'offen'")]


def test_echter_kaufpreis_und_kaufdatum_von_hand(con):
    """Der Weg des Dialogs „Kaufpreis eintragen“: derselbe Gewinn, das Paar bleibt erkannt, keine Frage."""
    bid = _paar(con)
    buchen.korrigieren(con, bid, {"netto": 5000, "kaufdatum": "2020-01-02"})
    (alt, neu) = ableiten(con, None).tranchen
    assert (neu["uebertrag"], neu["kaufdatum"], neu["einstand"], neu["einstand_quelle"]) == (2, "2020-01-02", 5000, "eigen")
    assert {"netto", "kaufdatum"} <= set(neu["korrigiert"]) and zahlen(con)["gewinn"] == pytest.approx(3000) and _fragen(con) == []
    x = buchen.als_api(con, bid)
    assert (x["datum"], x["kaufdatum"], x["ex_tag"]) == ("2024-06-05", "2020-01-02", None)
    with pytest.raises(buchen.Regelverstoss) as e:
        buchen.korrigieren(con, bid, {"kaufdatum": "2024-06-06"})
    assert list(e.value.felder) == ["kaufdatum"]


def test_abweichung_wird_gefragt(con):
    bid = _paar(con)
    buchen.korrigieren(con, bid, {"netto": 5200, "kaufdatum": "2019-05-06"})
    (p,) = _fragen(con)
    assert p["unterart"] == "uebertrag_abweichung" and "5.200,00 €, Kaufdatum 06.05.2019. Laut altem Depot: 5.000,00 €, Kaufdatum 02.01.2020" in p["text"]
    assert lose(con) == [("2019-05-06", 100, 5200, 100)] and zahlen(con)["gewinn"] == pytest.approx(3000)
    buchen.korrigieren(con, bid, {"netto": 5300})                       # anderer Wert: die alte Frage geht, eine neue kommt
    (q,) = _fragen(con)
    assert q["id"] != p["id"] and "5.300,00 €" in q["text"]
    r = antworten.antworten(con, q["id"], "uebernehmen")
    assert r["korrekturen"] and _fragen(con) == [] and lose(con) == [("2020-01-02", 100, 5000, 100)]
    buchen.ruecknehmen(con, r["korrekturen"][0])                        # zurückgenommen gilt wieder der eigene Eintrag
    assert lose(con) == [("2019-05-06", 100, 5300, 100)]


def test_eigener_wert_stimmt(con):
    bid = _paar(con)
    buchen.korrigieren(con, bid, {"netto": 5200})
    antworten.antworten(con, _fragen(con)[0]["id"], "stimmt")
    db.schreibe(con, lambda c: None)
    assert _fragen(con) == [] and lose(con) == [("2020-01-02", 100, 5200, 100)]


def test_kaufpreis_fehlt_erledigt_sich(con):
    b(con, "kauf", "2020-01-02", 100, 5000)
    bid = buchen.anlegen(con, dict(art="einlieferung", isin=ISIN, datum="2019-06-05", stueck=100, depot="neu"))      # vor dem ersten Kurs
    assert len(_fragen(con)) == 1
    con.execute("UPDATE buchung SET datum = '2024-06-05', netto_ct = NULL WHERE id = ?", (bid,))
    con.execute("DELETE FROM kurs")
    buchen.anlegen(con, dict(art="auslieferung", isin=ISIN, datum="2024-06-04", stueck=100, netto=8000, depot="alt"))
    assert [p for p in _fragen(con) if p["unterart"] is None] == [] and lose(con) == [("2020-01-02", 100, 5000, 100)]


def test_vorschau_eines_verkaufs_nennt_das_kaufdatum(con):
    _paar(con)
    p = buchen.pruefe(con, dict(art="verkauf", isin=ISIN, datum="2024-07-01", stueck=10, netto=800, depot="neu"))
    assert p.vorschau == [{"tranche_id": 3, "kaufdatum": "2020-01-02", "stueck": 10, "einstand_anteil": 500, "erloes_anteil": 800, "gewinn": 300}]


# --- einmaliger Schritt ---
def test_eingangstag_und_kaufdatum_werden_einmal_getrennt(con):
    bid = _paar(con)
    buchen.korrigieren(con, bid, {"netto": 5000, "datum": "2020-01-02"})          # so trug es der Dialog bisher ein
    assert "uebertrag" not in ableiten(con, None).tranchen[1]
    con.execute("UPDATE einstellung SET wert = '21' WHERE schluessel = 'regeln_fassung'")
    r = nachpruefung.lauf(con)
    assert r["berichtigt"] == 1 and zahlen(con)["gewinn"] == pytest.approx(3000) and lose(con) == [("2020-01-02", 100, 5000, 100)]
    x, n = buchen.als_api(con, bid), con.execute("SELECT count(*) FROM korrektur").fetchone()[0]
    assert (x["datum"], x["kaufdatum"]) == ("2024-06-05", "2020-01-02")
    db.schreibe(con, uebertraege.kaufdatum_trennen)                               # noch einmal: keine Wirkung
    assert con.execute("SELECT count(*) FROM korrektur").fetchone()[0] == n
    erste = con.execute("SELECT id FROM korrektur WHERE grund = ? AND zu_korrektur IS NULL", (uebertraege.KAUFDATUM_GETRENNT,)).fetchone()[0]
    buchen.ruecknehmen(con, erste)
    assert buchen.als_api(con, bid)["datum"] == "2020-01-02"


def test_trennen_laesst_kleine_berichtigungen_und_fruehere_verkaeufe(con):
    klein = b(con, "einlieferung", "2024-06-05", 10, 800, depot="neu")
    buchen.korrigieren(con, klein, {"datum": "2024-06-01"})
    gross = b(con, "einlieferung", "2024-06-05", 100, 8000, depot="alt")
    buchen.korrigieren(con, gross, {"datum": "2020-01-02"})
    b(con, "verkauf", "2022-01-03", 50, 3000, depot="alt")
    db.schreibe(con, uebertraege.kaufdatum_trennen)
    assert [tuple(r) for r in con.execute("SELECT datum, ex_tag FROM buchung WHERE art = 'einlieferung' ORDER BY id")] == [("2024-06-01", None), ("2020-01-02", None)]


def test_kaufdatum_uebersteht_die_eigene_csv(con):
    from lotwise.ausgabe import vorlage_lotwise
    from tests.test_import_lotwise import lies
    _paar(con, ex_tag="2020-01-02")
    (z,) = [z.buchung for z in lies(vorlage_lotwise.export(con).inhalt.decode("utf-8-sig"))[0] if z.buchung["art"] == "einlieferung"]
    assert (z["kaufdatum"], z["datum"]) == ("2020-01-02", "2024-06-05") and "ex_tag" not in z
    assert buchen.aus_api(con, {**{k: v for k, v in z.items() if k in regeln.FELDER}, "art": "einlieferung", "isin": ISIN, "depot": "neu", "quelle": "datei"})[1] == {}


def test_jahrestag_und_gewinnregel_nennen_den_kauf(con):
    from types import SimpleNamespace
    from lotwise.meldungen import melder  # noqa: F401  (zuerst: er lädt die Auslöser in der richtigen Reihenfolge)
    from lotwise.meldungen import ausloeser_termine as at
    _paar(con)
    b(con, "kauf", "2023-08-01", 5, 300)
    b(con, "auslieferung", "2024-06-20", 5, 400)
    b(con, "einlieferung", "2024-06-21", 5, 400, depot="neu")
    k = SimpleNamespace(merk={}, heute=dt.date(2024, 8, 5), zone=dt.UTC)
    regel = {"ziel": "alle", "ziel_id": None, "angelegt": "2020-06-01T00:00:00Z"}
    assert [(a.fakten["datum"], a.termin.isoformat()) for a in at._jahrestag(con, regel, k)] == [("2023-08-01", "2024-08-01")]      # 2021 lag der andere im alten Depot


def test_von_fassung_21_laufen_anleihekurs_und_kaufdatum_genau_einmal(con):
    from lotwise.kern.ableitung import ANLEIHEKURS
    bid = _paar(con)
    buchen.korrigieren(con, bid, {"netto": 5000, "datum": "2020-01-02"})
    pid = muster.papier(con, "ZZ00KUPF0007", art="Anleihe")
    con.execute("INSERT INTO stapel(id, format, sha256) VALUES (1, 'wealthfolio', ?)", ("1" * 64,))
    anleihe = muster.roh(con, "kauf", "2024-03-04", pid, depot="alt", quelle="datei", stapel_id=1, kurs=1.0123, kurs_waehrung="EUR",
                         einheit="prozent", stueck_e6=10_000 * 10**6, netto_ct=1012300, brutto_ct=1012300)
    con.execute("UPDATE einstellung SET wert = '21' WHERE schluessel = 'regeln_fassung'")
    con.commit()
    vorher = con.execute("SELECT max(id) FROM korrektur").fetchone()[0]
    assert nachpruefung.lauf(con)["berichtigt"] == 2 and db.einstellung(con, "regeln_fassung") == nachpruefung.REGELN_FASSUNG

    def neu():
        return [tuple(r) for r in con.execute("SELECT buchung_id, grund FROM korrektur WHERE id > ? ORDER BY id", (vorher,))]
    erst = neu()
    assert list(dict.fromkeys(erst)) == [(anleihe, ANLEIHEKURS), (bid, uebertraege.KAUFDATUM_GETRENNT)]      # 22 vor 23
    assert con.execute("SELECT kurs FROM buchung WHERE id = ?", (anleihe,)).fetchone()[0] == pytest.approx(101.23)
    nachpruefung.lauf(con)
    assert neu() == erst


def test_hoch_seit_kauf_beginnt_nach_einem_uebertrag_beim_kauf(con):
    """Gilt abends wie tagsüber: beide lesen die Schlusskurse aus _seit_kauf."""
    from types import SimpleNamespace
    from lotwise.meldungen import melder  # noqa: F401
    from lotwise.meldungen import ausloeser_kurs as ak
    _paar(con)
    k = SimpleNamespace(merk={}, heute=dt.date(2024, 12, 30), zone=dt.UTC)
    kk, p = ak._kurse(con, k), con.execute("SELECT * FROM papier WHERE isin = ?", (ISIN,)).fetchone()
    reihe, _ = ak._seit_kauf(con, k, p, kk, ak._schluss(kk, p["id"])[0])
    assert reihe[0][0] == "2020-01-02"


# --- Erträge vor, zwischen und nach dem Übertrag ändern nichts daran, dass er erkannt wird ---
ANDERES = "ZZ00UEBR0002"


@pytest.fixture
def anderes(con):
    """Ein zweites Papier im alten Depot: 10 Stück zu 40 €, ohne Kursänderung."""
    pid = muster.papier(con, ANDERES, kursquelle="yahoo", symbol="UEBA")
    con.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, ?, 'yahoo', 40, 'EUR', 'ok')",
                    [(pid, t) for t in ("2020-01-02", "2024-12-30")])
    muster.roh(con, "kauf", "2020-01-02", pid, depot="alt", stueck_e6=10_000000, netto_ct=40000)
    return pid


def dividende(con, tag, papier=1, depot="alt", betrag=20):
    return muster.roh(con, "dividende", tag, papier, depot=depot, netto_ct=betrag * 100, ex_tag=tag)


def offen(con):
    return [h["art"] for h in ableiten(con, None).hinweise if h["art"] in ("erloes_offen", "einstand_offen")]


@pytest.mark.parametrize("tag", ["2023-05-02", "2024-06-04"])        # vor dem Ausgang und zwischen Ausgang und Eingang
@pytest.mark.parametrize("wert", [8000, None])                       # mit Börsenwert und ohne jeden Betrag
def test_dividende_eines_anderen_papiers_und_der_uebertrag(con, anderes, tag, wert):
    b(con, "kauf", "2020-01-02", 100, 5000)
    dividende(con, tag, anderes)
    b(con, "auslieferung", "2024-06-03", 100, wert)
    b(con, "einlieferung", "2024-06-05", 100, wert, depot="neu")
    assert lose(con) == [("2020-01-02", 100, 5000, 100)]
    assert offen(con) == []
    (ab,) = [a for t in ableiten(con, None).tranchen for a in t["abgaenge"]]
    assert (ab["netto"], ab["datum"]) == (5000, "2024-06-05")
    assert zahlen(con)["gewinn"] == pytest.approx(3000 + 20)
    assert zahlen(con, depot="neu")["gewinn"] == pytest.approx(3000)


def test_dividende_desselben_papiers_zwischen_ausgang_und_eingang(con):
    b(con, "kauf", "2020-01-02", 100, 5000)
    b(con, "auslieferung", "2024-06-03", 100, 8000)
    dividende(con, "2024-06-04", betrag=150)                              # noch im alten Depot gutgeschrieben
    b(con, "einlieferung", "2024-06-05", 100, 8000, depot="neu")
    assert lose(con) == [("2020-01-02", 100, 5000, 100)] and offen(con) == []
    assert [(t["depot"], e["netto"]) for t in ableiten(con, None).tranchen for e in t["ertraege"]] == [("alt", 150)]
    assert zahlen(con)["gewinn"] == pytest.approx(3000 + 150)
    assert zahlen(con, depot="alt")["gewinn"] == pytest.approx(150)       # das alte Depot gibt zum Kaufpreis ab


@pytest.mark.parametrize("tag", ["2024-06-05", "2024-06-01"])             # Eingang nach dem Ausgang oder davor gebucht
def test_ertrag_nach_dem_uebertrag_und_verkauf_im_neuen_depot(con, tag):
    b(con, "kauf", "2020-01-02", 100, 5000)
    b(con, "auslieferung", "2024-06-03", 100, 8000)
    b(con, "einlieferung", tag, 100, 8000, depot="neu")
    dividende(con, "2024-07-01", depot="neu", betrag=120)
    b(con, "verkauf", "2024-08-01", 100, 8500, depot="neu")
    assert lose(con) == [("2020-01-02", 100, 5000, 0)] and offen(con) == []
    assert zahlen(con)["gewinn"] == pytest.approx(8500 - 5000 + 120)      # der Gewinn bis zum Übertrag zählt nur einmal
    assert zahlen(con, depot="neu")["gewinn"] == pytest.approx(8500 - 5000 + 120)
    assert zahlen(con, depot="alt")["gewinn"] == pytest.approx(0)


def test_ertrag_zwischen_zwei_eingaengen(con, anderes):
    """Der Übertrag kommt an einem Tag in zwei Teilen an, davor und danach Erträge: Jeder Teil behält Kaufpreis und Kaufdatum."""
    b(con, "kauf", "2020-01-02", 40, 2000)
    b(con, "kauf", "2022-01-03", 60, 3600)
    dividende(con, "2023-05-02")
    b(con, "auslieferung", "2024-06-03", 100, 8000)
    dividende(con, "2024-06-04", anderes)
    b(con, "einlieferung", "2024-06-05", 40, 3200, depot="neu")
    b(con, "einlieferung", "2024-06-05", 60, 4800, depot="neu")
    dividende(con, "2024-07-01", depot="neu")
    assert lose(con) == [("2020-01-02", 40, 2000, 40), ("2022-01-03", 60, 3600, 60)]
    assert zahlen(con)["gewinn"] == pytest.approx(8000 - 5600 + 60)

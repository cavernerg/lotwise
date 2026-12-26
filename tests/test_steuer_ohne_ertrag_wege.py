"""Steuer, Vorabpauschale, Thesaurierung ohne Auszahlung: auf jedem Weg steht nach dem Speichern Brutto 0 und Steuer = −Netto, auch wenn
die Eingabe Brutto gleich Netto nennt. Ein anderes Brutto ist ein Feldfehler, keine stille Änderung. Beträge in Cent, von Hand."""
import json

import pytest

from lotwise.ausgabe import export_pp, export_wealthfolio, vorlage_lotwise
from lotwise.einlesen import antworten, depots, stapel
from lotwise.kern import buchen
from lotwise.kern.verknuepfen import loesen, verknuepfen
from tests import test_einlesen_muster as m
from tests.muster.depot import dokument, leere_db, papier, roh
from tests.test_einlesen_konto import ein

A = "ZZ00AAAA0001"
WELT, NORD = m.ISIN["welt"], m.ISIN["nord"]
ARTEN = ("steuer", "vorabpauschale", "thesaurierung")
MIO = 10**6


@pytest.fixture
def con():
    c = leere_db(":memory:")
    papier(c, A, pid=1)
    roh(c, "kauf", "2024-01-02", id=1, papier_id=1, stueck_e6=10 * MIO, netto_ct=100000)
    c.commit()
    return c


@pytest.fixture
def belege(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    yield c
    c.close()


def an(c, art, netto, **f):
    if f.get("quelle") == "datei":
        c.execute("INSERT OR IGNORE INTO stapel(id, format, sha256) VALUES (1, 'lotwise', ?)", ("1" * 64,))
        f["stapel_id"] = 1
    return buchen.anlegen(c, {"art": art, "isin": A, "datum": "2024-05-02", "netto": netto, **f})


def satz(c, bid):
    return tuple(c.execute("SELECT brutto_ct, steuern_ct, netto_ct FROM buchung WHERE id = ?", (bid,)).fetchone())


def saetze(c, art):
    return [tuple(r) for r in c.execute("SELECT brutto_ct, steuern_ct, netto_ct FROM buchung WHERE art = ? ORDER BY id", (art,))]


# --- Handeingabe ---

@pytest.mark.parametrize("quelle", ["hand", "datei", "import"])
@pytest.mark.parametrize("art", ARTEN)
def test_anlegen_brutto_gleich_netto(con, art, quelle):
    for netto, ct in ((-7.0, -700), (50.0, 5000)):
        for felder in ({}, {"brutto": 0}, {"brutto": netto}, {"brutto": netto, "steuern": 0}, {"steuern": -netto}):
            assert satz(con, an(con, art, netto, quelle=quelle, **felder)) == (0, -ct, ct), felder


@pytest.mark.parametrize("quelle", ["hand", "datei", "import"])
@pytest.mark.parametrize("art, felder, feld", [
    ("steuer", dict(netto=-7, brutto=12), "brutto"), ("vorabpauschale", dict(netto=-2, brutto=12, steuern=2), "brutto"),
    ("vorabpauschale", dict(netto=-2, brutto=0, steuern=5), "steuern"), ("steuer", dict(netto=-12, steuern=5), "steuern"),
    ("thesaurierung", dict(netto=0, brutto=100), "brutto"), ("thesaurierung", dict(netto=-26.38, brutto=100, steuern=26.38), "brutto")])
def test_anlegen_anderes_brutto_ist_ein_feldfehler(con, art, felder, feld, quelle):
    n = con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    with pytest.raises(buchen.Regelverstoss) as f:
        an(con, art, quelle=quelle, **felder)
    assert set(f.value.felder) == {feld} and ("vor Steuern" in f.value.felder[feld] or "Endbetrag" in f.value.felder[feld])
    assert not buchen.pruefe(con, {"art": art, "isin": A, "datum": "2024-05-02", "quelle": quelle, **felder}).gueltig
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == n


def test_ausgezahlte_thesaurierung_behaelt_brutto(con):
    b = an(con, "thesaurierung", 73.62, brutto=100.0, steuern=26.38)
    assert satz(con, b) == (10000, 2638, 7362)
    buchen.korrigieren(con, b, {"netto": 70.0})
    assert satz(con, b) == (9638, 2638, 7000)


def test_gebuehr_neben_der_steuer(con):
    assert satz(con, an(con, "vorabpauschale", -6.0, gebuehren=1.0)) == (0, 500, -600)


# --- Korrektur ---

@pytest.mark.parametrize("art", ARTEN)
def test_korrektur(con, art):
    b = an(con, art, -5.12)
    ids = buchen.korrigieren(con, b, {"netto": -6.0, "brutto": -6.0})
    assert satz(con, b) == (0, 600, -600)
    buchen.ruecknehmen(con, ids[0])
    assert satz(con, b) == (0, 512, -512)
    assert buchen.korrigieren(con, b, {"brutto": -5.12}) == []
    with pytest.raises(buchen.Regelverstoss) as f:
        buchen.korrigieren(con, b, {"brutto": 12.0})
    assert "vor Steuern" in f.value.felder["brutto"] and satz(con, b) == (0, 512, -512)


@pytest.mark.parametrize("art", ARTEN)
def test_korrektur_einer_alten_buchung(con, art):
    alt = roh(con, art, "2024-05-03", papier_id=1, brutto_ct=5000, netto_ct=5000)
    buchen.korrigieren(con, alt, {"notiz": "x"})
    assert satz(con, alt) == (5000, 0, 5000)                     # der Betrag war nicht Teil der Änderung
    buchen.korrigieren(con, alt, {"netto": 60.0})
    assert satz(con, alt) == (0, -6000, 6000)


def test_korrektur_nur_der_steuern_aendert_den_betrag(con):
    b = an(con, "vorabpauschale", -5.12)
    buchen.korrigieren(con, b, {"steuern": 6.0})
    assert satz(con, b) == (0, 600, -600)


# --- Verknüpfen mit einem Beleg und Lösen ---

@pytest.mark.parametrize("art", ARTEN)
def test_verknuepfen_und_loesen(con, art):
    alt = roh(con, art, "2024-05-02", papier_id=1, brutto_ct=-1200, netto_ct=-1200, quelle="hand")
    dokument(con, 1)
    verknuepfen(con, alt, 1, {"datum": "2024-05-02", "netto": -12.5, "brutto": -12.5})
    assert satz(con, alt) == (0, 1250, -1250)
    loesen(con, alt, 1)
    assert satz(con, alt) == (0, 1200, -1200)                    # der alte Handwert kommt zurück, vor Steuern 0
    with pytest.raises(buchen.Regelverstoss) as f:
        verknuepfen(con, alt, 1, {"netto": -12.5, "brutto": 30.0})
    assert "brutto" in f.value.felder


# --- Storno: hebt sein Original auf, auch wenn das alt ist ---

def test_storno_uebernimmt_die_aufteilung_des_originals(con):
    alt = roh(con, "steuer", "2024-05-02", papier_id=1, brutto_ct=5000, netto_ct=5000)
    assert satz(con, an(con, "steuer", -50.0, brutto=-50.0, storno_von=alt)) == (-5000, 0, -5000)
    neu = an(con, "steuer", 30.0)
    assert satz(con, an(con, "steuer", -30.0, brutto=-30.0, storno_von=neu)) == (0, 3000, -3000)


# --- Dateien ---

def _nehmen(tmp_path, inhalt):
    from lotwise import db
    from tests.test_import_stapel import _alles_nehmen
    c = db.oeffnen(tmp_path / "neu.sqlite")
    _alles_nehmen(c, inhalt)
    return c


def test_datei_lotwise_brutto_gleich_netto_und_anderes_brutto(tmp_path):
    kopf = "Datum;Art;ISIN;Papiername;Stück;Brutto;Steuern;Betrag\n"
    zeilen = [f"2024-01-02;kauf;{A};N;10;1000;;1000"] + [f"2024-05-0{i};{a};{A};N;;-7;;-7" for i, a in enumerate(ARTEN, 2)]
    c = _nehmen(tmp_path, (kopf + "\n".join(zeilen) + "\n").encode())
    assert [saetze(c, a) for a in ARTEN] == [[(0, 700, -700)]] * 3
    v = stapel.vorschau(c, stapel.lesen((kopf + f"2024-06-02;vorabpauschale;{A};N;;12;2;-2\n").encode()), {})["zeilen"][0]
    assert v["ergebnis"] == "nicht_lesbar" and "vor Steuern" in v["grund"]
    c.close()


@pytest.mark.parametrize("bauen", [vorlage_lotwise.export, export_pp.konto_csv, export_wealthfolio.csv_datei])
def test_datei_rueckweg_alter_buchungen(tmp_path, con, bauen):
    """Auch der Export eines Bestands ohne Neuprüfung (Brutto gleich Netto) kommt mit Brutto 0 zurück."""
    for a in ARTEN:
        roh(con, a, "2024-05-02", papier_id=1, brutto_ct=-700, netto_ct=-700)
    con.commit()
    c = _nehmen(tmp_path, bauen(con).inhalt)
    assert [saetze(c, a) for a in ARTEN] == [[(0, 700, -700)]] * 3
    c.close()


# --- Belege, Kontozeile, Prüfliste ---

@pytest.mark.parametrize("kat", ["steuererstattung_wertpapier", "quellensteuer_erstattung"])
def test_kontozeile(belege, tmp_path, kat):
    ein(belege, tmp_path, m.abrechnung(konto="9999999 03"))
    ein(belege, tmp_path, m.kontoauszug([m.umsatz("2026-03-20", "12.34", kat, isin=NORD, depot="01")]))
    assert saetze(belege, "steuer") == [(0, -1234, 1234)]


@pytest.mark.parametrize("art, felder, soll", [
    ("vorabpauschale", dict(brutto="17.38", steuern="3.40", netto="3.40"), (0, 340, -340)),
    ("thesaurierung", dict(brutto="100.00", steuern="26.38", netto="26.38", buchung="belastung"), (0, 2638, -2638)),
    ("thesaurierung", dict(brutto="100.00", steuern="0", netto="0", buchung="keine"), (0, 0, 0)),
    ("thesaurierung", dict(brutto="100.00", steuern="26.38", netto="73.62"), (10000, 2638, 7362))])
def test_beleg(belege, tmp_path, art, felder, soll):
    ein(belege, tmp_path, m.ertrag(art=art, isin=WELT, **felder))
    assert saetze(belege, art) == [soll]


def test_antwort_der_pruefliste(belege, tmp_path):
    ein(belege, tmp_path, m.abrechnung(konto="9999999 03"))
    ein(belege, tmp_path, m.kontoauszug([m.umsatz("2026-03-20", "-12.00", "kapitaltransaktion", isin=NORD, depot="01")]))
    pid = belege.execute("SELECT id FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND status = 'offen'").fetchone()[0]
    werte = {"art": "steuer", "isin": NORD, "datum": "2026-03-20", "netto": "-12.00"}
    with pytest.raises(buchen.Regelverstoss) as f:
        antworten.antworten(belege, pid, "andere_art", {"buchung": {**werte, "brutto": "30.00"}})
    assert "vor Steuern" in json.dumps(f.value.felder, ensure_ascii=False)
    antworten.antworten(belege, pid, "andere_art", {"buchung": {**werte, "brutto": "-12.00"}})
    assert saetze(belege, "steuer") == [(0, 1200, -1200)]

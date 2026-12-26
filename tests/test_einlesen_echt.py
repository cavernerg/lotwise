"""Ende zu Ende mit erfundenen PDFs (tests/muster/pdf.py) durch Kindprozess und echte Leser: die Abbildung Extrakt -> Buchung
stimmt mit dem, was die Leser wirklich liefern (Fremdwährung, Kontoauszug, Bestandsbericht mit zwei Zeilen desselben Papiers)."""
import pytest

from lotwise.einlesen import annahme, depots
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.muster import depot as muster, pdf
from tests.test_lesen_konto import KAUF, KO, auszug


@pytest.fixture(scope="module")
def lauf(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("echt")
    con = muster.leere_db(tmp / "depot.sqlite")
    for isin, w in (("ZZ0000000011", "EUR"), ("ZZ0000000029", "USD"), ("ZZ00WERK0017", "EUR")):
        muster.papier(con, isin, waehrung=w)
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    pos = [pdf.position(), pdf.position(stueck="80", marktwert="2.976,00")]
    dateien = [("abr.pdf", pdf.pdf(pdf.abrechnung())), ("div.pdf", pdf.pdf(pdf.ertrag())),
               ("konto.pdf", pdf.pdf(auszug((*KAUF[:2], "- 1.030,51", KAUF[3]), KO))), ("bestand.pdf", pdf.pdf(pdf.bestand(pos)))]
    r = annahme.einreichen(con, dateien, tmp / "belege")
    yield con, {d["datei"]: d for d in r["dateien"]}
    con.close()


def test_abrechnung(lauf):
    con, r = lauf
    assert r["abr.pdf"]["ergebnis"] == "neu_gebucht"
    b = buchen.als_api(con, r["abr.pdf"]["buchungen"][0])
    assert (b["art"], b["isin"], b["stueck"], b["brutto"], b["gebuehren"], b["netto"], b["datum"], b["zeit"], b["kurs"]) == \
        ("kauf", "ZZ0000000011", 40, 1020.0, 10.51, 1030.51, "2026-03-13", "09:15:00", 25.5)


def test_dividende_in_fremdwaehrung(lauf):
    con, r = lauf
    assert r["div.pdf"]["ergebnis"] == "neu_gebucht"
    b = buchen.als_api(con, r["div.pdf"]["buchungen"][0])
    assert (b["art"], b["datum"], b["ex_tag"], b["stueck"], b["waehrung_fw"], b["betrag_fw_netto"], b["fx_quelle"]) == \
        ("dividende", "2026-03-12", "2026-02-18", 240, "USD", 47.81, "beleg")
    assert b["netto"] == 42.5 and b["brutto"] == 57.6
    assert abs(b["brutto"] - b["steuern"] - b["gebuehren"] - b["netto"]) <= 0.05


def test_kontoauszug_bestaetigt_und_fragt(lauf):
    con, r = lauf
    k = r["konto.pdf"]
    assert k["ergebnis"] == "pruefliste" and [p["art"] for p in k["pruefpunkte"]] == ["kapitalmassnahme"]
    assert m.zahl(con, "SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung' AND dokument_id = ? AND buchung_id = ?",
                  k["dokument_id"], r["abr.pdf"]["buchungen"][0]) == 1


def test_bestandsbericht_zwei_zeilen_ein_papier(lauf):
    con, r = lauf
    assert r["bestand.pdf"]["ergebnis"] == "bestaetigt"
    zeilen = con.execute("SELECT zeile, stueck_e6, depot_id FROM bestand_bank ORDER BY zeile").fetchall()
    assert [tuple(z) for z in zeilen] == [(1, 250_000_000, "eigen"), (2, 80_000_000, "eigen")]
    a = con.execute("SELECT bank_e6, app_e6, status FROM abgleich a JOIN papier p ON p.id = a.papier_id WHERE isin = 'ZZ00WERK0017'").fetchone()
    assert (a[0], a[1], a[2]) == (330_000_000, 0, "abweichung")


@pytest.mark.parametrize("seiten, leser", [
    (lambda: pdf.abrechnung(depot="1234567 01"), "abrechnung"),
    (lambda: pdf.ertrag(depot="999 1234567 01"), "ertrag"),
    (lambda: pdf.ankuendigung(depot="999 1234567 01"), "ankuendigung"),
])
def test_leser_liefern_volle_depotnummer(seiten, leser):
    from lotwise.lesen import leser_abrechnung, leser_ankuendigung, leser_ertrag, textgewinnung
    lies = {"abrechnung": leser_abrechnung, "ertrag": leser_ertrag, "ankuendigung": leser_ankuendigung}[leser].lesen
    e = lies(textgewinnung.text(pdf.pdf(seiten())))
    assert (e["depot_nummer"], e["depot_kennung"]) == ("999 1234567 01", "01")

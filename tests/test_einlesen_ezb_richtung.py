"""Abrechnung ohne eigenen Kurs, umgerechnet zum EZB-Kurs: der Devisenkurs der Buchung nennt Fremdwährung je Euro (wie auf Belegen,
wie bei Erträgen und wie der Import ihn liest). Beispiel: 100 USD, 1 USD = 0,80 €, also 80 € und Devisenkurs 1,25."""
import datetime as dt

import pytest

from lotwise import db
from lotwise.ausgabe import depot_json, vorlage_lotwise
from lotwise.einlesen import depots, nachpruefung, offen, stapel
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.muster.depot import leere_db, papier, roh
from tests.test_einlesen_konto import ein
from tests.zweiter_durchlauf import zweiter_durchlauf  # noqa: F401  (jede Neuprüfung hier auch ein zweites Mal)

MIO = 10**6
NORD = m.ISIN["nord"]


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-03-13', 0.8, 'ezb')")
    c.commit()
    yield c
    c.close()


def _abrechnung_usd(**mehr):
    usd = {"waehrung": "USD"}
    return m.abrechnung(stueck="10", kurs="10.00", gebuehren=(), kurs_waehrung="USD", kurswert_waehrung="USD", endbetrag="-100.00",
                        endbetrag_waehrung="USD", endbetrag_eur=None, waehrung_fw="USD", fx_quelle="ezb", betrag_fw_brutto="100.00",
                        betrag_fw_netto="100.00", betraege=[{"rolle": "kurswert", "text": "Kurswert", "betrag": "100.00", **usd}], **mehr)


def _kurs(con, bid):
    return con.execute("SELECT devisenkurs FROM buchung WHERE id = ?", (bid,)).fetchone()[0]


def test_devisenkurs_nennt_fremdwaehrung_je_euro(con, tmp_path):
    ein(con, tmp_path, _abrechnung_usd())
    b = buchen.als_api(con, con.execute("SELECT id FROM buchung").fetchone()[0])
    assert (b["netto"], b["devisenkurs"], b["fx_quelle"]) == (80.0, 1.25, "ezb")            # vorher 0,80


def test_umgerechnet_wird_zum_handelstag(con, tmp_path):
    """Handel am 11., Wertstellung am 13.: Es zählt der Kurs des Handelstags; die Antwort kennzeichnet ihn als EZB-Kurs."""
    con.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-03-11', 0.92, 'ezb')")
    con.commit()
    ein(con, tmp_path, _abrechnung_usd(datum="2026-03-11", valuta="2026-03-13"))
    (t,) = depot_json.daten(con, "x", "2026-03-31")["tranchen"]
    assert (t["einstand"], t["fx"]) == (92.0, "ezb")                                         # vorher 80 € zum Kurs vom 13.


def test_vorhandene_buchung_zum_kurs_der_wertstellung_bleibt(con, tmp_path):
    """Schon Gebuchtes wird nicht umgerechnet und auch nicht zur Frage; es ist nur gekennzeichnet."""
    con.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-03-11', 0.92, 'ezb')")
    con.commit()
    ein(con, tmp_path, _abrechnung_usd(datum="2026-03-11", valuta="2026-03-13"))
    con.execute("UPDATE buchung SET netto_ct = 8000, brutto_ct = 8000, devisenkurs = 1.25")      # Kurs verkehrt herum angewandt
    con.execute("UPDATE einstellung SET wert = '21' WHERE schluessel = 'regeln_fassung'")
    con.commit()
    nachpruefung.lauf(con)
    assert offen.offene_vorgaenge(con, dt.date(2026, 12, 31)) == []
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0] == 0
    (t,) = depot_json.daten(con, "x", "2026-03-31")["tranchen"]
    assert (t["einstand"], t["fx"]) == (80.0, "ezb")


def test_betrag_aus_stueck_mal_kurs_beim_import_stimmt(con, tmp_path):
    """Export, Betrag und Brutto geleert, wieder eingelesen: 10 × 10 USD ÷ 1,25 = 80 € (mit dem alten Kurs 0,80 waren es 125 €)."""
    ein(con, tmp_path, _abrechnung_usd())
    kopf, zeile = vorlage_lotwise.export(con).inhalt.decode("utf-8-sig").splitlines()[:2]
    w = zeile.split(";")
    for feld in ("Betrag", "Brutto"):
        w[kopf.split(";").index(feld)] = ""
    z = stapel.vorschau(db.oeffnen(tmp_path / "neu.sqlite"), stapel.lesen("\n".join([kopf, ";".join(w)]).encode()), {})["zeilen"][0]
    assert z["buchung"]["netto"] == 80.0


def _alt(tmp_path):
    c = leere_db(tmp_path / "alt.sqlite")
    papier(c, "ZZ00AAAA0001", pid=1, waehrung="USD")
    c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-03-13', 0.8, 'ezb')")
    fw = dict(papier_id=1, stueck_e6=10 * MIO, waehrung_fw="USD", betrag_fw_netto=10000)
    roh(c, "kauf", "2026-03-11", id=1, netto_ct=8000, devisenkurs=0.8, fx_quelle="ezb", **fw)          # Kurs zur Valuta am 13.
    roh(c, "verkauf", "2026-07-01", id=2, netto_ct=8500, devisenkurs=0.85, fx_quelle="ezb", **{**fw, "stueck_e6": MIO})  # kein Kurs mehr da
    roh(c, "kauf", "2026-03-11", id=3, netto_ct=8000, devisenkurs=1.25, fx_quelle="ezb", **fw)         # schon richtig
    roh(c, "kauf", "2026-03-11", id=4, netto_ct=12500, devisenkurs=0.8, fx_quelle="beleg", **fw)       # gedruckter Kurs: nie angefasst
    roh(c, "dividende", "2026-03-13", id=5, papier_id=1, netto_ct=800, devisenkurs=1.25, fx_quelle="ezb", waehrung_fw="USD", betrag_fw_netto=1000)
    roh(c, "kauf", "2025-01-02", id=6, papier_id=1, stueck_e6=MIO, netto_ct=5000, devisenkurs=0.9, fx_quelle="ezb", waehrung_fw="USD")  # nicht belegbar
    c.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
    c.commit()
    return c


def test_neupruefung_dreht_nur_was_nachweislich_falsch_herum_steht(tmp_path):
    c = _alt(tmp_path)
    vorher = [tuple(r) for r in c.execute("SELECT id, netto_ct, brutto_ct, datum, stueck_e6, einstand_quelle FROM buchung ORDER BY id")]
    nachpruefung.lauf(c)
    soll = {1: 1.25, 2: pytest.approx(1 / 0.85), 3: 1.25, 4: 0.8, 5: 1.25, 6: 0.9}
    assert {i: _kurs(c, i) for i in soll} == soll
    assert [tuple(r) for r in c.execute("SELECT id, netto_ct, brutto_ct, datum, stueck_e6, einstand_quelle FROM buchung ORDER BY id")] == vorher
    assert not offen._korrigiert(c, 1)
    k = c.execute("SELECT id, feld FROM korrektur WHERE buchung_id = 1").fetchall()
    assert [r[1] for r in k] == ["devisenkurs"]
    for zurueck in (False, True):                                           # wiederholbar; eine Rücknahme gilt
        if zurueck:
            buchen.ruecknehmen(c, k[0][0])
        c.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
        c.commit()
        nachpruefung.lauf(c)
        assert _kurs(c, 1) == (0.8 if zurueck else 1.25)

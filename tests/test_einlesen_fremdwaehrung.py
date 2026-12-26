"""Kontozeilen und Belege in fremder Währung: ein Vorschlag nennt immer Euro (EZB-Kurs des Tages); fehlt Kurs oder Währung, sagt
er, was fehlt, und ist nie mit einem Klick buchbar. Nur erfundene Daten."""
import json

import pytest

from lotwise import db
from lotwise.einlesen import vorschlaege
from tests import test_einlesen_muster as m
from tests.test_einlesen_einklick import NORD, _bezug, _bezug_im_maerz, _fragen, _gebucht, _sammeln, _zeile, con, ein  # noqa: F401  (Fixtures)


def _usd(con, tag, kurs=0.5):
    db.schreibe(con, lambda c: c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', ?, ?, 'ezb')", (tag, kurs)))


def _wert(p, feld="netto"):
    (v,) = p["vorschlaege"]
    return (v.get("bucht") or v["werte"]["buchung"]).get(feld), v["fehlt"], v["einklick"], v["hinweis"]


def test_steuer_in_fremder_waehrung_wird_umgerechnet(con, ein):
    _usd(con, "2026-05-20")
    ein(_zeile("2026-05-20", "-100.00", "steuerbelastung", "USD"))
    (p,) = _fragen(con)
    netto, fehlt, _, hinweis = _wert(p)
    assert (netto, fehlt) == ("-50.00", []) and "USD" in hinweis
    _sammeln(con)
    assert _gebucht(con) == [("steuer", None, -5000)]


def test_steuer_in_fremder_waehrung_ohne_kurs_sagt_was_fehlt(con, ein):
    ein(_zeile("2026-05-20", "-100.00", "steuerbelastung", "USD"))
    (p,) = _fragen(con)
    netto, fehlt, einklick, hinweis = _wert(p)
    assert (netto, fehlt, einklick) == (None, ["netto"], False) and "Devisenkurs" in hinweis and "USD" in hinweis
    assert _sammeln(con) == [] and _gebucht(con) == []


def test_unbekannte_waehrung_wird_nie_als_euro_gebucht(con):
    daten = {"position": 1, "umsatz": {"buchungstag": "2026-05-20", "betrag": "-100.00", "kategorie": "steuerbelastung"}}
    p = {"id": 1, "art": "eingang_ohne_beleg", "unterart": "steuerbelastung", "schluessel": "eingang_ohne_beleg:steuerbelastung:dok:9:1",
         "dokument_id": None, "papier_id": None, "daten": json.dumps(daten)}
    (v,) = vorschlaege.fuer(con, p, "eigen")
    assert v["fehlt"] == ["netto"] and v["einklick"] is False and "netto" not in v["werte"]["buchung"] and "Währung" in v["hinweis"]


@pytest.mark.parametrize("kurs", [True, False])
def test_steuer_zur_gebuchten_massnahme_in_fremder_waehrung(con, ein, kurs):
    _bezug_im_maerz(con, ein)
    if kurs:
        _usd(con, "2026-08-20")
    ein(_zeile("2026-08-20", "-7.00", waehrung="USD", isin=NORD, vorschlag={"art": "entgelt", "grund": "x", "betrag": "-7.00"}))
    (p,) = _fragen(con, art="kapitalmassnahme")
    netto, fehlt, einklick, _ = _wert(p)
    assert (netto, fehlt, einklick) == (("-3.50", [], True) if kurs else (None, ["netto"], False))


def test_kapitalmassnahme_in_fremder_waehrung_ohne_kurs(con, ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_bezug("2026-08-20", "10", "-200.00", waehrung="USD"))
    (p,) = _fragen(con, art="kapitalmassnahme")
    netto, fehlt, einklick, hinweis = _wert(p)
    assert (netto, fehlt, einklick) == (None, ["netto"], False) and "Devisenkurs" in hinweis


def _anrecht_kauf(con, ein):
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00NORDBR02', 'anrecht', (SELECT id FROM papier WHERE isin = ?))", (NORD,))
    con.commit()
    ein(m.abrechnung(isin=NORD, stueck="100", datum="2026-01-05"))
    ein(m.abrechnung(isin="ZZ00NORDBR02", stueck="40", beleg="7000009", datum="2026-03-05", kurs="1.00", gebuehren=(),
                     endbetrag_waehrung="USD", endbetrag_eur=None))
    return _fragen(con, unterart="anrecht")[0]


def test_bezugsrecht_mit_endbetrag_in_fremder_waehrung(con, ein):
    netto, fehlt, einklick, hinweis = _wert(_anrecht_kauf(con, ein))
    assert (netto, fehlt, einklick) == (None, ["netto"], False) and "Devisenkurs" in hinweis
    _usd(con, "2026-03-05")
    netto, fehlt, _, hinweis = _wert(_fragen(con, unterart="anrecht")[0])
    assert (netto, fehlt) == ("-20.00", []) and "USD" in hinweis

"""Auslöser der Gruppe Depot (Höchststand und Rückgang der Wertentwicklung, Anteil eines Papiers) und der Rückblick auf Monat
oder Quartal. Käufe und Verkäufe ändern die Wertentwicklung nicht. Alles erfunden."""
import datetime as dt

import pytest

from lotwise.ausgabe import depot_json
from lotwise.kern.buchen import Ungueltig
from lotwise.meldungen import texte
from tests.muster import depot as muster
from tests.test_meldungen_daten import _ausgang, lage  # noqa: F401
from tests.test_kennzahlen_gleich import browser, fall
from tests.test_meldungen_gewinn import NORD, SUED, _kurs, _roh, depot  # noqa: F401
from tests.test_meldungen_kurs import MIO, _regel, _tag


HANDELSTAGE = [1, 2, 5, 6, 7, 8, 9]                        # ab Donnerstag, 17.12.2026; der Verlauf kennt kein Wochenende


def _satz(n, art, stufe="prozente", i=-1):
    return texte.text(art, _ausgang(n)[i][2], stufe, "x")[1].split("\n")[0]


def _uhr(m, tag):
    m.uhr.t = dt.datetime.combine(dt.date.fromisoformat(tag), dt.time(9), tzinfo=m.zone).timestamp()


def test_hoechststand_einmal_und_erst_nach_einem_rueckgang_wieder(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    rid = m.regel_anlegen(n, "depot_hoch")
    folge = [(105.0, 1), (106.0, 0), (105.9, 0), (107.0, 0),  # neue Hochs hintereinander: eine Meldung
             (103.0, 0), (106.9, 0), (107.5, 1)]
    for i, (wert, neu) in zip(HANDELSTAGE, folge, strict=True):
        _kurs(m, c, pn, i, wert)
        assert m.auswerten(n) == neu, (i, wert)
    assert _regel(n, rid)["ausloesungen"] == 2
    assert _satz(n, "depot_hoch") == ("Dein Depot: Die Wertentwicklung hat am 25.12.2026 einen neuen Höchststand erreicht. "
                                      "Erträge zählen nach Steuern mit, Käufe und Verkäufe nicht.")


def test_kauf_und_verkauf_sind_weder_hoechststand_noch_rueckgang(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    m.regel_anlegen(n, "depot_hoch")
    m.regel_anlegen(n, "depot_rueckgang", parameter={"prozent": 5})
    for p, w in ((pn, 99.0), (ps, 49.5)):
        _kurs(m, c, p, 1, w)
    m.auswerten(n)
    muster.roh(c, "kauf", _tag(2), pn, stueck_e6=100 * MIO, netto_ct=990000)
    muster.roh(c, "verkauf", _tag(2), ps, depot="zwei", stueck_e6=10 * MIO, brutto_ct=49500, steuern_ct=9500, netto_ct=40000)
    for p, w in ((pn, 99.0), (ps, 49.5)):
        _kurs(m, c, p, 2, w)
    assert m.auswerten(n) == 0 and _ausgang(n) == []


def test_rueckgang_ab_prozent(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    rid = m.regel_anlegen(n, "depot_rueckgang", ziel="depot", ziel_id="zwei", parameter={"prozent": 10})
    _kurs(m, c, pn, 1, 50.0)                                     # im anderen Depot
    for i, (wert, neu) in zip(HANDELSTAGE, [(45.1, 0), (45.0, 1), (44.0, 0), (45.3, 0), (45.6, 0), (44.9, 1)]):
        _kurs(m, c, ps, i, wert)
        assert m.auswerten(n) == neu, (i, wert)
    assert _regel(n, rid)["zustand"] == "ausgeloest"
    f = _ausgang(n)[0][2]
    assert _satz(n, "depot_rueckgang", "betraege", 0).startswith("Depot „Zweites Depot“: Die Wertentwicklung liegt am 18.12.2026 10,0 % unter ihrem Höchststand vom ")
    assert f["hoch_datum"] < "2026-12-17"


def test_anteil_sinkt_durch_kauf_eines_anderen_papiers_und_setzt_zurueck(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    assert m.regel_pruefen(n, "depot_anteil", "papier", NORD, {})[1]["prozent"] == 70          # heute 66,7 %
    rid = m.regel_anlegen(n, "depot_anteil", ziel="papier", ziel_id=NORD, parameter={"prozent": 70})
    _kurs(m, c, pn, 1, 120.0)                                    # 1.200 von 1.700 €
    assert m.auswerten(n) == 1
    assert _satz(n, "depot_anteil") == "Erfundene Nord AG macht 70,6 % vom Wert deines Depots aus (deine Grenze: 70,0 %), Kurse vom 17.12.2026."
    _roh(c, "kauf", _tag(1), ps, stueck_e6=10 * MIO, netto_ct=50000)
    assert m.auswerten(n) == 0 and _regel(n, rid)["zustand"] == "scharf"
    _kurs(m, c, pn, 2, 240.0)
    assert m.auswerten(n) == 1


def test_leeres_depot_ruht_fehlendes_ist_verwaist(depot):  # noqa: F811
    m, n, c, pn, ps, kn, ks = depot
    ids = [m.regel_anlegen(n, a, ziel="depot", ziel_id="zwei") for a in ("depot_hoch", "depot_rueckgang", "gewinn")]
    _kurs(m, c, ps, 1, 51.0)
    muster.roh(c, "verkauf", _tag(1), ps, depot="zwei", stueck_e6=10 * MIO, netto_ct=50000)
    m.auswerten(n)
    assert {_regel(n, i)["zustand"] for i in ids} == {"ruht"}
    c.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('leer', 'Leeres Depot', '[]')")
    ids = [m.regel_anlegen(n, a, ziel="depot", ziel_id="leer") for a in ("depot_hoch", "depot_rueckgang", "gewinn")]
    c.execute("DELETE FROM depot WHERE id = 'leer'")
    m.auswerten(n)
    assert {_regel(n, i)["zustand"] for i in ids} == {"verwaist"}


@pytest.mark.parametrize("art, ziel, par", [("depot_hoch", "alle", {"prozent": 1}), ("depot_rueckgang", "alle", {"prozent": 100}),
                                            ("depot_anteil", "alle", {}), ("rueckblick", "alle", {"zeitraum": "jahr"}), ("rueckblick", "alle", {"x": 1})])
def test_ungueltiges_wird_abgelehnt(depot, art, ziel, par):  # noqa: F811
    m, n = depot[:2]
    with pytest.raises(Ungueltig):
        m.regel_anlegen(n, art, ziel=ziel, parameter=par)


# --- Rückblick ---
def test_rueckblick_einmal_je_monat_mit_den_zahlen_der_uebersicht(depot, tmp_path):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    m.regel_anlegen(n, "rueckblick")
    muster.roh(c, "dividende", "2026-12-18", pn, brutto_ct=3000, steuern_ct=750, netto_ct=2250, ex_tag="2026-12-17")
    for p, vorher, ende in ((pn, 100.0, 110.0), (ps, 50.0, 50.0)):
        _kurs(m, c, p, -16, vorher)                              # 30.11.
        _kurs(m, c, p, 14, ende)                                 # 30.12.
    _uhr(m, "2026-12-31")
    assert m.termine() == "ok" and _ausgang(n) == []
    for tag in ("2027-01-01", "2027-01-02", "2027-01-20"):
        _uhr(m, tag)
        m.termine()
    [(anlass, zustand, f)] = _ausgang(n)
    assert (anlass, zustand) == ("rueckblick:2026-12", "wartet")
    e, = browser(depot_json.daten(c, "x", "2027-01-01"), [fall("2026-12-01", "2026-12-31")], tmp_path)
    assert f["gewinn_eur"] == pytest.approx(e["kopf"]["gewinn"]) and f["gewinn_pct"] == pytest.approx(e["jahre"][-1] * 100)
    assert f["ertrag_eur"] == pytest.approx(37.5) and f["wert_eur"] == pytest.approx(1600)
    voll, knapp = _satz(n, "rueckblick", "betraege"), _satz(n, "rueckblick")
    assert voll.startswith("Rückblick Dezember 2026: Gewinn 137,50 €, Rendite +") and "nach Steuern und mit Erträgen" in voll
    assert "Erträge 37,50 €" in voll and "Wert am Ende 1.600,00 €" in voll
    assert knapp.startswith("Rückblick Dezember 2026: Rendite +") and "€" not in knapp


def test_rueckblick_quartal_verspaetet_und_ohne_bestand(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    m.regel_anlegen(n, "rueckblick", parameter={"zeitraum": "quartal"})
    _uhr(m, "2027-01-04")
    m.termine()
    [(anlass, _, f)] = _ausgang(n)
    assert anlass == "rueckblick:2026-Q4" and f["verspaetet"] and f["zeitraum"] == "2026-Q4"
    assert _satz(n, "rueckblick").startswith("Rückblick 4. Quartal 2026: ")
    _uhr(m, "2027-02-01")
    m.termine()
    assert len(_ausgang(n)) == 1
    c.execute("UPDATE buchung SET aktiv = 0")
    _uhr(m, "2027-04-01")
    assert m.termine() == "ok" and len(_ausgang(n)) == 1


def test_rueckblick_nicht_fuer_zeiten_vor_der_regel(depot):  # noqa: F811
    m, n, *_ = depot
    m.regel_anlegen(n, "rueckblick")                          # am 16.12.: der November ist vorbei
    _uhr(m, "2026-12-17")
    m.termine()
    assert _ausgang(n) == []


def test_das_depot_wird_je_auswertung_nur_einmal_gerechnet(depot, monkeypatch):  # noqa: F811
    m, n, c, pn, *_ = depot
    for art, z, i in (("gewinn", "alle", None), ("gewinn", "papier", NORD), ("depot_hoch", "alle", None), ("depot_rueckgang", "alle", None),
                      ("depot_anteil", "papier", SUED)):
        m.regel_anlegen(n, art, ziel=z, ziel_id=i)
    gezaehlt, echt = [], depot_json.daten
    monkeypatch.setattr(depot_json, "daten", lambda *a, **k: gezaehlt.append(1) or echt(*a, **k))
    _kurs(m, c, pn, 1, 101.0)
    m.auswerten(n)
    assert len(gezaehlt) == 1


# --- Papier ohne Kaufpreis: zählt im Depotwert, im Gewinn nicht ---
def _ohne_kaufpreis(c, isin="ZZ00OHNE0003", kurs=True):
    p = muster.papier(c, isin, "Erfundene Ohne AG", kursquelle="yahoo", symbol="OHNE.X")
    muster.roh(c, "einlieferung", _tag(-30), p, stueck_e6=50 * MIO, einstand_quelle="marktwert")
    return p


def test_anteil_und_uebersicht_rechnen_mit_demselben_depotwert(depot, tmp_path):  # noqa: F811
    """Nord 1.000 €, Süd 500 €, Ohne 50 × 30 = 1.500 €: genau die Hälfte des Depots."""
    m, n, c, pn, ps, *_ = depot
    po = _ohne_kaufpreis(c)
    m.regel_anlegen(n, "depot_anteil", ziel="papier", ziel_id="ZZ00OHNE0003", parameter={"prozent": 50})
    m.regel_anlegen(n, "depot_anteil", ziel="papier", ziel_id=NORD, parameter={"prozent": 40})
    for p, w in ((pn, 100.0), (ps, 50.0), (po, 30.0)):
        _kurs(m, c, p, 1, w)
    assert m.auswerten(n) == 1                                   # Nord: 33,3 % von 3.000 €, nicht 66,7 % von 1.500 €
    assert _satz(n, "depot_anteil") == "Erfundene Ohne AG macht 50,0 % vom Wert deines Depots aus (deine Grenze: 50,0 %), Kurse vom 17.12.2026."
    e, papier = browser(depot_json.daten(c, "x", _tag(1)), [fall(), fall(isin="ZZ00OHNE0003")], tmp_path)
    assert (e["kopf"]["depotwert"], e["kopf"]["wert"]) == (3000, 1500)
    assert _ausgang(n)[-1][2]["prozent"] == pytest.approx(papier["kopf"]["depotwert"] / e["kopf"]["depotwert"] * 100)


def test_rueckgang_sieht_auch_das_papier_ohne_kaufpreis(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    po = _ohne_kaufpreis(c)
    for p, w in ((pn, 100.0), (ps, 50.0), (po, 30.0)):
        _kurs(m, c, p, 1, w)
    m.regel_anlegen(n, "depot_rueckgang", parameter={"prozent": 10})
    _kurs(m, c, po, 2, 22.0)                                     # 3.000 → 2.600 €
    assert m.auswerten(n) == 1 and _ausgang(n)[-1][2]["prozent"] == pytest.approx(400 / 3000 * 100, abs=1e-5)


def test_rueckblick_nennt_was_im_gewinn_fehlt(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    po = _ohne_kaufpreis(c)
    m.regel_anlegen(n, "rueckblick")
    muster.roh(c, "dividende", "2026-12-18", po, brutto_ct=1000, netto_ct=1000, ex_tag="2026-12-17")
    for p, vorher, ende in ((pn, 100.0, 110.0), (ps, 50.0, 50.0), (po, 28.0, 30.0)):
        _kurs(m, c, p, -16, vorher)
        _kurs(m, c, p, 14, ende)
    _uhr(m, "2027-01-01")
    m.termine()
    f = _ausgang(n)[-1][2]
    assert (f["wert_eur"], f["wert_vorher_eur"], f["ertrag_eur"]) == pytest.approx((3100, 2900, 25))        # Dividenden: Nord 15 €, Ohne 10 €
    assert f["gewinn_eur"] == pytest.approx(115) and f["ohne_kaufpreis"] == 1       # Nord: 100 € Kurs, 15 € Dividende
    for stufe in ("betraege", "prozente"):
        assert "nach Steuern und mit Erträgen. Nicht enthalten: 1 Papier, dessen Kaufpreis fehlt." in _satz(n, "rueckblick", stufe)


def test_rueckblick_nur_mit_papier_ohne_kaufpreis(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    c.execute("UPDATE buchung SET aktiv = 0")
    po = _ohne_kaufpreis(c)
    m.regel_anlegen(n, "rueckblick")
    _kurs(m, c, po, -16, 28.0)
    _kurs(m, c, po, 14, 30.0)
    _uhr(m, "2027-01-01")
    m.termine()
    f = _ausgang(n)[-1][2]
    assert "gewinn_eur" not in f and f["wert_eur"] == pytest.approx(1500)
    assert _satz(n, "rueckblick") == "Rückblick Dezember 2026: Ohne Gewinn, denn es gibt nur 1 Papier, dessen Kaufpreis fehlt."


def test_rueckblick_papier_ohne_kaufpreis_und_ohne_kurs_haelt_den_gewinn_nicht_auf(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    _ohne_kaufpreis(c)
    m.regel_anlegen(n, "rueckblick")
    for p, w in ((pn, 100.0), (ps, 50.0)):
        _kurs(m, c, p, -16, w)
        _kurs(m, c, p, 14, w)
    _uhr(m, "2027-01-01")
    m.termine()
    f = _ausgang(n)[-1][2]
    assert f["gewinn_eur"] == pytest.approx(15) and "wert_eur" not in f and f["ohne_kurs"] == 1
    assert "Rendite +1,0 %" in _satz(n, "rueckblick") and "deshalb" not in _satz(n, "rueckblick")
    assert "Für 1 Papier fehlen Kurse, deshalb stehen Wert am Ende und Wert zu Beginn nicht dabei." in _satz(n, "rueckblick", "betraege")


def test_gewinnregel_nennt_was_fehlt(depot):  # noqa: F811
    m, n, c, pn, ps, *_ = depot
    po = _ohne_kaufpreis(c)
    m.regel_anlegen(n, "gewinn", parameter={"einheit": "eur", "wert": 100})
    for p, w in ((pn, 110.0), (ps, 50.0), (po, 30.0)):
        _kurs(m, c, p, 1, w)
    assert m.auswerten(n) == 1
    assert _ausgang(n)[-1][2]["gewinn_eur"] == pytest.approx(115)       # 100 € Kursgewinn, 15 € Dividende
    assert _satz(n, "gewinn").endswith("17.12.2026. Nicht enthalten: 1 Papier, dessen Kaufpreis fehlt.")

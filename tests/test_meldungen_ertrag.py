"""Auslöser Erträge (eingegangen, ausgeblieben) und Jahrestag eines Kaufs: Altes meldet nie, jedes Ereignis einmal, auch wenn
ein Beleg neu gebucht wird. Alles erfunden."""
import datetime as dt

import pytest

from lotwise.kern.buchen import Ungueltig
from lotwise.meldungen import db as mdb, texte
from tests.muster import depot as muster
from tests.test_meldungen_daten import BERLIN, START, _ausgang, _utc, _weg, lage  # noqa: F401

NORD, WEST = "ZZ00NORD0001", "ZZ00WEST0002"
MIO = 1_000_000


def _uhr(uhr, tag, stunde=8):
    uhr.t = dt.datetime.combine(dt.date.fromisoformat(tag), dt.time(stunde), tzinfo=BERLIN).timestamp()


@pytest.fixture
def depot(lage):  # noqa: F811
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    muster.papier(c, NORD, "Erfundene Nord AG", pid=1)
    muster.papier(c, WEST, "Erfundene West Inc.", pid=2)
    for p in (1, 2):
        muster.roh(c, "kauf", "2024-01-10", p, stueck_e6=10 * MIO, netto_ct=100000)
    _weg(m, n)
    return m, n, uhr, bote, c


def _buchung(c, uhr, art="dividende", papier=1, datum="2026-12-15", **f):
    b = muster.roh(c, art, datum, papier, **{"netto_ct": 1234, **f})
    c.execute("UPDATE buchung SET erstellt = ? WHERE id = ?", (_utc(uhr.t), b))
    return b


def _zustand(n, rid):
    con = mdb.oeffnen(n)
    try:
        return con.execute("SELECT zustand FROM regel WHERE id = ?", (rid,)).fetchone()[0]
    finally:
        con.close()


def test_ertrag_ueber_drei_wege_je_einmal(depot):
    m, n, uhr, bote, c = depot
    _buchung(c, uhr, datum="2026-12-01")                    # schon da
    uhr.t += 60
    m.regel_anlegen(n, "ertrag_eingang")
    assert m.auswerten(n) == 0
    uhr.t += 60
    stapel = c.execute("INSERT INTO stapel(format, sha256) VALUES ('pp-konto', ?)", ("0" * 64,)).lastrowid
    drei = [_buchung(c, uhr), _buchung(c, uhr, "ausschuettung", 2, quelle="hand"), _buchung(c, uhr, "kupon", 2, "2026-12-14", quelle="import")]
    c.execute("UPDATE buchung SET quelle = 'datei', stapel_id = ? WHERE id = ?", (stapel, drei[2]))
    _buchung(c, uhr, "vorabpauschale", 2)                   # kein Geldeingang
    assert m.auswerten(n) == 3 and m.auswerten(n) == 0
    assert [a for a, *_ in _ausgang(n)] == [f"ertrag:buchung:{b}" for b in drei]
    f = _ausgang(n)[0][2]
    assert "Dividende von Erfundene Nord AG eingegangen: 12,34 € am 15.12.2026." in texte.text("ertrag_eingang", f, "betraege", "x")[1]
    assert "12,34" not in texte.text("ertrag_eingang", f, "prozente", "x")[1]


def test_ertrag_nur_fuer_ein_papier(depot):
    m, n, uhr, bote, c = depot
    m.regel_anlegen(n, "ertrag_eingang", ziel="papier", ziel_id=NORD)
    uhr.t += 60
    _buchung(c, uhr, papier=2)
    assert m.auswerten(n) == 0
    _buchung(c, uhr, papier=1)
    assert m.auswerten(n) == 1


def test_neu_gebuchter_beleg_meldet_seinen_ertrag_nicht_noch_einmal(depot):
    m, n, uhr, bote, c = depot
    alt = _buchung(c, uhr)
    uhr.t += 60
    m.regel_anlegen(n, "ertrag_eingang")
    uhr.t += 60
    c.execute("UPDATE buchung SET aktiv = 0 WHERE id = ?", (alt,))      # Neuprüfung: außer Kraft und neu gebucht
    _buchung(c, uhr)
    assert m.auswerten(n) == 0
    neu = _buchung(c, uhr, datum="2026-12-16")
    assert m.auswerten(n) == 1
    c.execute("UPDATE buchung SET aktiv = 0 WHERE id = ?", (neu,))
    _buchung(c, uhr, datum="2026-12-16", netto_ct=1200)
    assert m.auswerten(n) == 0


def test_storno_meldet_nichts(depot):
    m, n, uhr, bote, c = depot
    m.regel_anlegen(n, "ertrag_eingang")
    uhr.t += 60
    b = _buchung(c, uhr)
    _buchung(c, uhr, netto_ct=-1234, storno_von=b)
    assert m.auswerten(n) == 0


def test_ausgebliebener_ertrag_einmal_nach_dem_monat_danach(depot):
    m, n, uhr, bote, c = depot
    for p in (1, 2):
        _buchung(c, uhr, papier=p, datum="2025-11-15")
    _buchung(c, uhr, papier=2, datum="2026-12-05")          # erfüllt
    rid = m.regel_anlegen(n, "ertrag_ausgeblieben")
    _uhr(uhr, "2026-12-31")
    assert m.termine() == "ok" and _ausgang(n) == []
    _uhr(uhr, "2027-01-01")
    m.termine()
    _uhr(uhr, "2027-01-02")
    m.termine()
    assert [(a, z) for a, z, _ in _ausgang(n)] == [(f"ausgeblieben:{NORD}:2026-11", "wartet")] and _zustand(n, rid) == "scharf"
    satz = texte.text("ertrag_ausgeblieben", _ausgang(n)[0][2], "prozente", "x")[1]
    assert "Erfundene Nord AG: Im November 2026 kam keine Ausschüttung; im November 2025 gab es eine." in satz


def test_ausgeblieben_vor_dem_anlegen_der_regel_meldet_nicht(depot):
    m, n, uhr, bote, c = depot
    _buchung(c, uhr, datum="2025-10-15")                    # fällig am 1. Dezember, die Regel entsteht am 16.
    m.regel_anlegen(n, "ertrag_ausgeblieben")
    _uhr(uhr, "2026-12-17")
    m.termine()
    assert _ausgang(n) == []


@pytest.mark.parametrize("tag, stand, verspaetet", [("2026-12-20", "wartet", None), ("2026-12-27", "wartet", True), ("2026-12-28", "ausgelassen", None)])
def test_jahrestag_einmal_auch_verspaetet(depot, tag, stand, verspaetet):
    m, n, uhr, bote, c = depot
    b = muster.roh(c, "kauf", "2025-12-20", 1, stueck_e6=MIO, netto_ct=100)
    m.regel_anlegen(n, "kauf_jahrestag")
    _uhr(uhr, "2026-12-19")
    m.termine()
    assert _ausgang(n) == []
    _uhr(uhr, tag)
    m.termine()
    uhr.t += 86400
    m.termine()
    [(anlass, z, f)] = _ausgang(n)
    assert (anlass, z, f.get("verspaetet")) == (f"jahrestag:buchung:{b}", stand, verspaetet)
    assert "Erfundene Nord AG: Dein Kauf vom 20.12.2025 ist ein Jahr alt." in texte.text("kauf_jahrestag", f, "prozente", "x")[1]


def test_jahrestag_eines_kaufs(depot):
    m, n, uhr, bote, c = depot
    b, anderer = (muster.roh(c, "kauf", "2025-12-20", 1, stueck_e6=MIO, netto_ct=100) for _ in range(2))
    rid = m.regel_anlegen(n, "kauf_jahrestag", ziel="kauf", ziel_id=str(b))
    _uhr(uhr, "2026-12-20")
    m.termine()
    assert [a for a, *_ in _ausgang(n)] == [f"jahrestag:buchung:{b}"] and _zustand(n, rid) == "erledigt"
    for falsch in ("999", "x", None, str(muster.roh(c, "kauf", "2024-05-01", 1, stueck_e6=MIO, netto_ct=100))):      # der letzte ist älter als ein Jahr
        with pytest.raises(Ungueltig):
            m.regel_anlegen(n, "kauf_jahrestag", ziel="kauf", ziel_id=falsch)


def test_jahrestag_verkauft_ruht_kauf_weg_verwaist_neu_gebucht_bleibt(depot):
    m, n, uhr, bote, c = depot
    muster.papier(c, "ZZ00OST00003", "Erfundene Ost AG", pid=3)
    b = muster.roh(c, "kauf", "2025-12-20", 3, stueck_e6=MIO, netto_ct=100)
    rid = m.regel_anlegen(n, "kauf_jahrestag", ziel="kauf", ziel_id=str(b))
    v = muster.roh(c, "verkauf", "2026-12-15", 3, stueck_e6=MIO, netto_ct=100)
    m.auswerten(n, "termine")
    assert _zustand(n, rid) == "ruht"
    c.execute("UPDATE buchung SET aktiv = 0 WHERE id IN (?, ?)", (v, b))
    neu = muster.roh(c, "kauf", "2025-12-20", 3, stueck_e6=MIO, netto_ct=100)
    m.auswerten(n, "termine")
    assert _zustand(n, rid) == "scharf"
    c.execute("UPDATE buchung SET aktiv = 0 WHERE id = ?", (neu,))
    m.auswerten(n, "termine")
    assert _zustand(n, rid) == "verwaist"


def test_jahrestag_am_29_februar(depot):
    from lotwise.meldungen.ausloeser_termine import ein_jahr_spaeter
    assert ein_jahr_spaeter("2024-02-29") == dt.date(2025, 3, 1) and ein_jahr_spaeter("2025-12-20") == dt.date(2026, 12, 20)


def test_jahrestag_bleibt_nach_dem_aufraeumen_bekannt(depot):
    m, n, uhr, bote, c = depot
    b = muster.roh(c, "kauf", "2025-12-20", 1, stueck_e6=MIO, netto_ct=100)
    m.regel_anlegen(n, "kauf_jahrestag")
    _uhr(uhr, "2026-12-20")
    m.termine()
    _uhr(uhr, "2028-03-01")
    m.termine()
    m.termine()
    assert [(a, z) for a, z, _ in _ausgang(n)] == [(f"jahrestag:buchung:{b}", "grundstand")]

"""Devisenkurse auch für die Währungen der Bankkonten: ein Frankenkonto ohne Papier in Franken bekommt seine Kurse aus derselben
Quelle, und fehlende Eurobeträge füllt der Kurslauf nach, ohne dass ein Auszug neu erfasst wird. Alles erfunden."""
import urllib.parse

from lotwise import db
from lotwise.kurse import quellen
from tests.muster.depot import papier
from tests.test_bewegungen_identitaet import auszug, lesen
from tests.test_kurse_quellen import HEUTE, Netz, Schlaf, ezb


def _franken(tmp_path, *tage, konto_waehrung="CHF"):
    e = auszug(tage[0], tage[-1], "1", 1000, [(t, -100, None) for t in tage], waehrung=konto_waehrung)
    e["schluessel"]["kontoauszug"] = f"9999999 07|{konto_waehrung}|{tage[0]}|{tage[-1]}|1"
    return lesen(tmp_path, e)[0]


def _lauf(con, netz, heute=HEUTE):
    return quellen.lauf(con, netz, schlafen=Schlaf(), heute=heute)


def _ezb_anfragen(netz):
    return [urllib.parse.unquote(u) for u in netz.adressen if u.startswith(quellen.EZB)]


def _euro(con):
    return [r[0] for r in con.execute("SELECT betrag_ct FROM kontobewegung ORDER BY buchungstag, id")]


def test_frankenkonto_ohne_papier_bekommt_eurobetraege(tmp_path):
    con = _franken(tmp_path, "2012-03-05", "2026-12-14")
    assert _euro(con) == [None, None]
    fundstellen = con.execute("SELECT count(*) FROM kontobewegung_fundstelle").fetchone()[0]
    netz = Netz(ezb_antwort=ezb(("CHF", "2012-03-02", "1.2500"), ("CHF", "2026-12-14", "0.8000")))
    assert _lauf(con, netz)["ergebnis"] == "ok"
    a, = _ezb_anfragen(netz)
    assert "D.CHF.EUR.SP00.A" in a and "startPeriod=2012-02-24" in a       # ab zehn Tage vor dem ersten Umsatz
    assert _euro(con) == [-8000, -12500]                                   # am Montag gilt der Kurs vom Freitag
    assert con.execute("SELECT count(*) FROM kontobewegung_fundstelle").fetchone()[0] == fundstellen


def test_ohne_passenden_kurs_bleibt_der_eurobetrag_leer(tmp_path):
    con = _franken(tmp_path, "2026-11-02", "2026-12-14")
    _lauf(con, Netz(ezb_antwort=ezb(("CHF", "2026-10-20", "1.2500"), ("CHF", "2026-12-14", "0.8000"))))
    assert _euro(con) == [None, -12500]                                    # 13 Tage alt ist zu alt


def test_historie_wird_nur_einmal_geholt(tmp_path):
    """Ein Kurs, den es nicht gibt, holt nicht jeden Tag wieder die ganze Historie."""
    con = _franken(tmp_path, "2012-03-05", "2026-12-14")
    antwort = ezb(("CHF", "2026-12-14", "0.8000"))
    _lauf(con, Netz(ezb_antwort=antwort))
    netz = Netz(ezb_antwort=antwort)
    _lauf(con, netz)
    assert "startPeriod=2026-12-04" in _ezb_anfragen(netz)[0]


def test_gescheiterter_abruf_holt_die_historie_beim_naechsten_mal(tmp_path):
    con = _franken(tmp_path, "2012-03-05", "2026-12-14")
    _lauf(con, Netz(ezb_antwort=503))
    netz = Netz(ezb_antwort=ezb(("CHF", "2012-03-05", "1.2500")))
    _lauf(con, netz)
    assert "startPeriod=2012-02-24" in _ezb_anfragen(netz)[0] and _euro(con) == [-8000, None]


def test_neue_waehrung_neben_einer_bekannten_bekommt_ihre_historie(tmp_path):
    """Dollarkurse gibt es schon bis gestern; das neue Frankenkonto braucht trotzdem seine eigenen von früher."""
    con = _franken(tmp_path, "2020-05-04", "2026-12-14")
    papier(con, "ZZ00USD00002", pid=99, waehrung="USD")
    db.schreibe(con, lambda c: c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-12-14', 0.8, 'ezb')"))
    netz = Netz(ezb_antwort=ezb(("CHF", "2020-05-04", "1.2500")))
    _lauf(con, netz)
    a, = _ezb_anfragen(netz)
    assert "D.CHF+USD.EUR" in a and a.split("startPeriod=")[1][:10] <= "2020-04-24" and _euro(con)[0] == -8000


def test_eurokonto_und_ausgeblendetes_konto_fragen_nichts_an(tmp_path):
    con = _franken(tmp_path, "2026-12-01", "2026-12-14", konto_waehrung="EUR")
    netz = Netz()
    _lauf(con, netz)
    assert _ezb_anfragen(netz) == [] and _euro(con) == [-10000, -10000]
    (tmp_path / "zweites").mkdir()
    con = _franken(tmp_path / "b", "2026-12-01", "2026-12-14")
    db.schreibe(con, lambda c: c.execute("UPDATE bankkonto SET umfang = 'aus'"))
    _lauf(con, netz)
    assert _ezb_anfragen(netz) == []

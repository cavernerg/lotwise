"""Vorschläge ohne Depot werden mit einem vorhandenen Depot gegen die Regeln geprüft (nicht mit einem Platzhalter, an dem die
Prüfung auf doppelten Split am selben Tag oder Storno vorbei ginge)."""
from lotwise.einlesen import vorschlaege
from lotwise.kern import buchen
from tests import test_einlesen_muster as m

NORD = m.ISIN["nord"]


def test_doppelter_split_am_selben_tag_ist_kein_vorschlag(tmp_path):
    con = m.leer(tmp_path / "v.sqlite")
    buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-01-05", "stueck": 10, "netto": 100})
    split = {"art": "split", "isin": NORD, "datum": "2026-05-10", "verh_z": 2, "verh_n": 1}
    assert vorschlaege.eintrag(con, "von_hand", dict(split)) is not None
    buchen.anlegen(con, dict(split))
    assert vorschlaege.eintrag(con, "von_hand", dict(split)) is None
    con.close()

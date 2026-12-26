"""Das Muster für derselbe_umsatz liefert die Fragen, die die Oberfläche zeigen soll."""
from lotwise.einlesen import antworten, offen, pruefliste
from tests import test_einlesen_muster as m
from tests.muster.derselbe_umsatz import einrichten


def test_muster_derselbe_umsatz(tmp_path):
    con = m.leer(tmp_path / "x.sqlite")
    ids = einrichten(con, tmp_path / "b")
    assert len(ids["derselbe_umsatz"]) == 2 and len(ids["neu_gelesen"]) == 2
    p = pruefliste.als_api(con, pruefliste.zeile(con, ids["derselbe_umsatz"][0]))
    assert p["antworten"] == ["ist_derselbe", "ist_neu"] and p["daten"]["positionen_alt"] == [-1, -2]
    assert offen.offene_vorgaenge(con) == []
    antworten.antworten(con, ids["derselbe_umsatz"][0], "ist_derselbe", {"position_alt": -1})
    antworten.antworten(con, ids["derselbe_umsatz"][1], "ist_derselbe", {"position_alt": -2})
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM buchung WHERE art = 'gebuehr' AND aktiv = 1").fetchone()[0] == 2

"""Für Vergleichsindizes gibt es keine Prüffragen: weder Kurssprung (Split nicht gebucht?) noch Währungswechsel der Quelle."""
from tests.muster.depot import papier
from tests.test_kurse_quellen import Netz, chart, con, lauf  # noqa: F401  (Fixture)


def test_index_ohne_pruefpunkte(con):
    papier(con, "IDX-ZZ00INDX0001", name="Muster-Index", pid=50, kursquelle="yahoo", symbol="IDXX.DE", ist_index=1)
    reihe = [("2026-12-07", 10.0), ("2026-12-08", 10.0), ("2026-12-09", 20.0), ("2026-12-10", 20.1), ("2026-12-11", 20.2),
             ("2026-12-14", 20.3), ("2026-12-15", 20.4)]
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-15", 10.0)]), "IDXX.DE": chart("IDXX.DE", reihe)}))
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-15", 10.0)]), "IDXX.DE": chart("IDXX.DE", reihe, waehrung="USD")}))
    assert con.execute("SELECT count(*) FROM kurs WHERE papier_id = 50").fetchone()[0] == len(reihe)
    assert con.execute("SELECT art, unterart FROM pruefpunkt WHERE papier_id = 50").fetchall() == []

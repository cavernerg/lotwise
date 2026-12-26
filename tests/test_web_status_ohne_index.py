"""Status: „Kurse bis“ und „veraltet“ zählen nur echte Papiere, keine Vergleichsindizes (deren Stand nennt GET /api/indizes)."""
from lotwise.web import routen_status
from tests.muster.depot import leere_db, papier, roh


def test_kursstand_ohne_indizes(tmp_path):
    con = leere_db(tmp_path / "s.sqlite")
    papier(con, "ZZ00AAAA0001", pid=1, kursquelle="yahoo", symbol="A.DE")
    papier(con, "IDX-ZZ00INDX0001", name="Alter Index", pid=2, kursquelle="yahoo", symbol="TOT.DE", ist_index=1)
    papier(con, "IDX-ZZ00INDX0002", name="Neuer Index", pid=3, kursquelle="yahoo", symbol="NEU.DE", ist_index=1)
    for pid, tag in ((1, "2026-12-10"), (2, "2025-01-02"), (3, "2026-12-18")):
        con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, ?, 'yahoo', 1.0, 'EUR', 'ok')",
                    (pid, tag))
    assert routen_status._kursstand(con, "2026-12-10") == ("2026-12-10", 0)
    con.close()


def test_veraltet_zaehlt_je_gehaltenem_papier(tmp_path):
    """Alte Handkurse zählen auch dann, wenn heute ein anderes Papier gekauft wurde; Verkauftes und nie Gehaltenes zählt nie."""
    con = leere_db(tmp_path / "s.sqlite")
    for pid in (1, 2, 3, 4, 5):
        papier(con, f"ZZ00AAAA000{pid}", pid=pid)
    for pid in (1, 2, 3, 4):
        con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, '2025-10-01', 'hand', 10, 'EUR', 'ok')", (pid,))
        if pid < 4:
            roh(con, "kauf", "2025-09-01", pid, stueck_e6=10_000_000, netto_ct=10_000)
    roh(con, "verkauf", "2025-11-01", 3, stueck_e6=10_000_000, netto_ct=10_000)
    roh(con, "kauf", "2026-12-22", 5, stueck_e6=10_000_000, netto_ct=10_000, kurs=10.0, kurs_waehrung="EUR")
    assert routen_status._kursstand(con, "2026-12-22")[1] == 2                 # Papier 1 und 2
    assert routen_status._kursstand(con, "2025-10-06")[1] == 0
    con.close()

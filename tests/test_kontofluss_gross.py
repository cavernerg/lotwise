"""Ein- und Auszahlungen bei vielen Buchungen (tests/muster/kontofluss_gross.py): Zahl der Abfragen und ihr Abfrageplan, dazu dasselbe Ergebnis wie
schlichte Abfragen je Buchung. Gerechnet wird ohne automatische Indizes: ob SQLite sie anlegt, hängt von Daten und Fassung ab, und ohne sie
läse eine ungünstige Abfrage alle Belege einmal je Kontozeile."""
import pytest

from lotwise.ausgabe import kontofluss
from lotwise.einlesen import einordnung, kontoabgleich
from tests.muster import kontofluss_gross as gross

VERBUNDEN = """SELECT DISTINCT f.bewegung_id, z.buchung_id FROM kontobewegung_fundstelle f, beleg_bezug z, buchung u
               WHERE z.dokument_id = f.dokument_id AND z.position = f.position AND u.id = z.buchung_id AND u.aktiv = 1"""


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    con = gross.bauen(tmp_path_factory.mktemp("gross") / "d.sqlite")
    con.execute("PRAGMA automatic_index=OFF")
    yield con
    con.close()


def _abfragen(con, fn):
    sql = []
    con.set_trace_callback(sql.append)
    try:
        fn()
    finally:
        con.set_trace_callback(None)
    return [s for s in sql if s.lstrip().upper().startswith(("SELECT", "WITH"))]


def _schritte(con, fn):
    """Rechenschritte der Datenbank in Tausend: unabhängig von der Maschine."""
    n = [0]
    con.set_progress_handler(lambda: n.__setitem__(0, n[0] + 1), 1000)
    try:
        fn()
    finally:
        con.set_progress_handler(None, 0)
    return n[0]


WEGE = {"kontofluss": lambda con: kontofluss.kontofluss(con, []), "haken": einordnung.nachbewerten, "abgleich": lambda con: kontoabgleich.abgleich(con, 1)}


def test_groesse(con):
    zahl = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("buchung", "kontobewegung", "kontoauszug", "bankkonto")}
    assert zahl == {"buchung": 3100, "kontobewegung": 4700, "kontoauszug": 947, "bankkonto": 9}


@pytest.mark.parametrize("weg", WEGE)
def test_keine_tabelle_je_zeile_ganz_gelesen(con, weg):
    """In einer Unterabfrage, die je Zeile läuft, greift jeder Zugriff über einen Index."""
    for sql in _abfragen(con, lambda: WEGE[weg](con)):
        plan = [(r[0], r[1], r[3]) for r in con.execute("EXPLAIN QUERY PLAN " + sql)]
        je_zeile = set()
        for nr, eltern, text in plan:
            if "CORRELATED" in text or eltern in je_zeile:
                je_zeile.add(nr)
                assert not text.startswith("SCAN"), (sql, plan)
        assert not any("AUTOMATIC" in t for _, _, t in plan), (sql, plan)


@pytest.mark.parametrize("weg", WEGE)
def test_aufwand_waechst_mit_den_daten_nicht_mit_ihrem_quadrat(con, weg, tmp_path):
    doppelt = gross.bauen(tmp_path / "d.sqlite", faktor=2)
    doppelt.execute("PRAGMA automatic_index=OFF")
    fn = WEGE[weg]
    einfach, zweifach = _schritte(con, lambda: fn(con)), _schritte(doppelt, lambda: fn(doppelt))
    assert zweifach < 2.6 * einfach + 5, (einfach, zweifach)
    assert len(_abfragen(doppelt, lambda: fn(doppelt))) == len(_abfragen(con, lambda: fn(con))) <= 5 * len(gross.KONTEN)      # je Bankkonto wenige, je Buchung keine
    doppelt.close()


def test_ergebnis_wie_mit_schlichten_abfragen(con):
    paare = con.execute(VERBUNDEN).fetchall()
    bezahlt = {r[1] for r in paare}
    f = kontofluss.kontofluss(con, [])
    offen = {t for i, t in con.execute("SELECT id, datum FROM buchung WHERE depot_id = 'eigen'") if i not in bezahlt}
    assert {lu["von"] for lu in f["eigen"]["luecken"] if lu["grund"] == "buchung"} == offen and len(offen) == gross.OHNE_ZAHLUNG
    assert {lu["grund"] for lu in f["zweit"]["luecken"]} == {"auszug"}
    for depot, nummern in (("eigen", ("999999911", "999999912")), ("zweit", ("999999921", "999999922"))):
        summe = con.execute("""SELECT sum(betrag_ct) FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto WHERE k.nummer IN (?,?)
                               AND art IN ('einzahlung','auszahlung')""", nummern).fetchone()[0]
        assert f[depot]["stufen"][-1][1] == summe / 100


def test_sicht_nennt_jede_verbindung(con):
    assert sorted(map(tuple, con.execute("SELECT bewegung_id, buchung_id FROM kontobewegung_buchung"))) == sorted(map(tuple, con.execute(VERBUNDEN)))

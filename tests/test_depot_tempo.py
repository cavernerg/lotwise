"""GET /api/depot an einem sehr großen Depot (tests/muster/tempobestand.py: 20 Jahre, 150 Papiere, 6.000 Buchungen, 10.000
Kontobewegungen, 3 Depots) und am Musterdepot: jeder schnellere Schritt liefert dieselbe Antwort wie der alte Rechenweg
(tests/rechenweg_alt). Aufwand als Zahl der Schritte oder als Verhältnis, nie in Sekunden. Nur erfundene Daten."""
import datetime as dt
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise.ausgabe import depot_json, kontofluss
from lotwise.einlesen import umbuchungen
from lotwise.kern import ableitung
from lotwise.kurse import indizes, reihen
from tests.muster import depot as muster
from tests.muster import tempobestand
from tests.rechenweg_alt import kontofluss as kontofluss_alt
from tests.rechenweg_alt import reihen as reihen_alt
from tests.rechenweg_alt import verteile as verteile_alt

HEUTE = "2026-12-22"


@pytest.fixture(scope="module")
def gross(tmp_path_factory):
    con = tempobestand.bauen(tmp_path_factory.mktemp("tempo") / "gross.sqlite")
    yield con
    con.close()


@pytest.fixture(scope="module")
def klein(tmp_path_factory):
    con = muster.bauen(tmp_path_factory.mktemp("tempo") / "muster.sqlite")
    yield con
    con.close()


def _alter_weg(m):
    m.setattr(depot_json, "reihen", reihen_alt)
    m.setattr(ableitung, "verteile", verteile_alt.verteile)
    m.setattr(ableitung, "_ganzzahl", lambda n: n)                # überall Brüche
    m.setattr(kontofluss, "_guthaben", kontofluss_alt.guthaben)
    m.setattr(umbuchungen, "_nahe", kontofluss_alt.nahe)


def _folge(con, folge):
    con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('verbrauchsfolge', ?)", (json.dumps(folge),))


def test_groesse(gross):
    zahl = {t: gross.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("depot", "buchung", "kontobewegung")}
    assert zahl == {"depot": 3, "buchung": 6000, "kontobewegung": 10_000}
    assert gross.execute("SELECT count(*) FROM papier WHERE ist_index = 0").fetchone()[0] == 150
    von, bis = gross.execute("SELECT min(datum), max(datum) FROM buchung").fetchone()
    assert (dt.date.fromisoformat(bis) - dt.date.fromisoformat(von)).days > 19.5 * 365


@pytest.mark.parametrize("bestand", ["gross", "klein"])
@pytest.mark.parametrize("folge", ableitung.FOLGEN)
def test_ganze_antwort_wie_im_alten_rechenweg(bestand, folge, request, monkeypatch):
    con = request.getfixturevalue(bestand)
    _folge(con, folge)
    try:
        neu = depot_json.json_text(depot_json.daten(con, "t", HEUTE))
        with monkeypatch.context() as m:
            _alter_weg(m)
            alt = depot_json.daten(con, "t", HEUTE)
        for s in alt["kursstand"].values():                       # Wert für Wert, auch die Reihenfolge der Felder
            assert "veraltet" in s
        assert alt["tranchen"] and alt["kurse"] and alt["kontofluss"]
        if bestand == "gross":            # beide Wege teilen sich _lauf: Ginge dort ein Übertrag verloren, wären sie gleich falsch
            uebertraege = con.execute("SELECT count(*) FROM buchung WHERE art = 'auslieferung'").fetchone()[0]
            assert len({t["uebertrag"] for t in alt["tranchen"] if "uebertrag" in t}) == uebertraege == 15
        assert neu == depot_json.json_text(alt)
    finally:
        _folge(con, "fifo")


def test_ganzzahl_ersetzt_nur_ganze_brueche(gross):
    """Die Ableitung selbst rechnet bei fifo und lifo mit ganzen Zahlen statt mit Brüchen vom Nenner 1."""
    b, h = ableitung._buchungen(gross)
    tranchen, _, _ = ableitung._lauf(b, "fifo", None, ableitung._Papiere(b, h), h)
    assert {type(t["rest"]) for t in tranchen.values()} == {int}


def test_gegenseite_nur_unter_nahen_zeilen_gesucht(gross, monkeypatch):
    """Je Umbuchung wenige Vergleiche, gleich wie viele Zeilen das andere Bankkonto hat (nicht mit jeder Zeile gleichen Betrags: 1.000)."""
    n, echt = [0], umbuchungen._gleich_viel

    def zaehlt(*a):
        n[0] += 1
        return echt(*a)
    monkeypatch.setattr(umbuchungen, "_gleich_viel", zaehlt)
    kontofluss.kontofluss(gross, [])
    umb = gross.execute("SELECT count(*) FROM kontobewegung WHERE art = 'umbuchung'").fetchone()[0]
    assert umb > 700 and umb <= n[0] < 10 * umb, (n, umb)


def test_nahe_zeilen_wie_beim_vergleich_mit_allen():
    """Zufällige Zeilen in zwei Währungen, dicht um die Grenze von TAGE: dieselben Kandidaten."""
    class Lage:
        konten = {1: ("a", "EUR"), 2: ("b", "EUR"), 3: ("c", "USD")}
    rnd, tag0 = random.Random(4), dt.date(2023, 12, 20)
    for lauf in range(60):
        zeilen = [{"id": i, "konto": rnd.randint(1, 3), "buchungstag": (tag0 + dt.timedelta(rnd.randint(0, 25))).isoformat(),
                   "betrag_kw": (b := rnd.choice((-1, 1)) * rnd.choice((100, 101, 200))), "betrag_ct": rnd.choice((b, b, None))} for i in range(40)]
        je_konto = {k: [z for z in zeilen if z["konto"] == k] for k in (1, 2, 3)}
        wurzeln = {z["id"]: z for z in zeilen[:20]}
        ziele = {i: set(rnd.sample((1, 2, 3), rnd.randint(1, 3))) for i in wurzeln}
        ids = lambda x: {i: sorted(m["id"] for m in ms) for i, ms in x.items()}      # noqa: E731
        assert ids(umbuchungen._nahe(Lage, wurzeln, ziele, je_konto)) == ids(kontofluss_alt.nahe(Lage, wurzeln, ziele, je_konto)), lauf


def _schritte(con, fn):
    """(Ergebnis, Rechenschritte der Datenbank in Tausend)."""
    n = [0]
    con.set_progress_handler(lambda: n.__setitem__(0, n[0] + 1), 1000)
    try:
        return fn(), n[0]
    finally:
        con.set_progress_handler(None, 0)


def test_standardindex_und_stand_lesen_nicht_alle_kurse(gross):
    """Welche Indizes Kurse haben und bis wann es Kurse gibt, sagt je Papier ein Griff in den Schlüssel, nicht die ganze Kurstabelle."""
    aus, schritte = _schritte(gross, lambda: indizes.liste(gross))
    assert len(aus) == 3 and all(x["hat_kurse"] for x in aus)
    assert schritte < 100, schritte
    stand, schritte = _schritte(gross, lambda: depot_json.stand_tag(gross, HEUTE))
    assert stand == gross.execute("SELECT max(datum) FROM kurs").fetchone()[0] == "2026-12-18"
    assert schritte < 100, schritte


def test_devisenkurs_je_tag_wie_die_volle_tabelle(gross):
    """Der letzte Kurs bis zum Tag, auch an Wochenenden, vor dem ersten und nach dem letzten."""
    neu, alt = reihen._Kurse(gross), reihen_alt._Kurse(gross)
    tage = [(dt.date(2005, 12, 25) + dt.timedelta(n)).isoformat() for n in range(0, 7700, 3)]
    for w in ("USD", "CHF", "XXX"):
        tab, bis, letzter = alt._fx_tabelle(w)
        assert [neu.devisenkurs(w)[t] for t in tage] == [letzter if bis and t >= bis else tab.get(t) for t in tage]


def test_buchungen_nur_einmal_gelesen(gross):
    sql = []
    gross.set_trace_callback(sql.append)
    try:
        depot_json.antwort(gross, "t", "nutzer", HEUTE)
    finally:
        gross.set_trace_callback(None)
    assert len([s for s in sql if "FROM buchung WHERE aktiv = 1 ORDER BY id" in s]) == 1
    assert not [s for s in sql if "DISTINCT waehrung" in s]        # Währung und Kurse je Papier in einer Abfrage


def _cpu(fn, n=3):
    best = None
    for _ in range(n):
        t = time.process_time()
        fn()
        d = time.process_time() - t
        best = d if best is None else min(best, d)
    return max(best, 1e-3)


def test_deutlich_schneller_als_der_alte_weg(gross, monkeypatch):
    """Dieselbe Antwort, im selben Lauf auf demselben Rechner gemessen (CPU-Zeit): mindestens 1,2-mal weniger als vorher."""
    def alt():
        with monkeypatch.context() as m:
            _alter_weg(m)
            depot_json.antwort(gross, "t", "nutzer", HEUTE)
    t_alt, t_neu = _cpu(alt), _cpu(lambda: depot_json.antwort(gross, "t", "nutzer", HEUTE))
    print(f"alt {t_alt:.2f} s, neu {t_neu:.2f} s CPU, Verhältnis {t_alt / t_neu:.1f}")
    assert t_alt / t_neu >= 1.2, (t_alt, t_neu)


def test_gleichzeitige_anfragen_bauen_die_antwort_einmal(tmp_path, monkeypatch):
    """Zwei Tabs laden nach einem Schreibvorgang gleichzeitig: einmal rechnen (Zeit und Speicher), beide bekommen dieselbe Antwort."""
    env = ms.umgebung(tmp_path, basis_url="http://testserver")
    gebaut, echt = [], depot_json.antwort

    def langsam(*a):
        gebaut.append(1)
        time.sleep(0.3)
        return echt(*a)
    monkeypatch.setattr(depot_json, "antwort", langsam)
    with TestClient(ms.app(env), base_url="http://testserver", headers=ms.kopfzeilen(env)) as c:
        assert c.get("/api/depots").status_code == 200          # Konto geöffnet
        with ThreadPoolExecutor(4) as faeden:
            antworten = list(faeden.map(lambda _: c.get("/api/depot"), range(4)))
    assert {r.status_code for r in antworten} == {200} and len({r.content for r in antworten}) == 1
    assert len(gebaut) == 1

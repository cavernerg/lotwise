"""Werkzeug tools/einklick_bestand.py: zählt vorhandene Buchungen nach den Mustern falscher Ein-Klick-Vorschläge, nur
Anzahlen, nur lesend. Nur erfundene Daten."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from lotwise import db
from lotwise.einlesen import antworten, sammelweg, selbst
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.test_einlesen_einklick import NORD, WELT, _bezug, _fragen, _gutschrift, _zeile, con, ein  # noqa: F401  (Fixtures)

WURZEL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WURZEL))
from tools import einklick_bestand as werkzeug  # noqa: E402

NICHTS = {"buchungen": 0, "ueber_antwort": 0, "sammelweg_belegt": 0, "sammelweg_vermutet": 0}


@pytest.fixture(autouse=True)
def ohne_eigene_buchungen(monkeypatch):
    monkeypatch.setattr(selbst, "ARTEN", {})          # hier beantwortet der Test jede Frage selbst


@pytest.fixture
def zaehlen(con, tmp_path):
    def fn():
        con.commit()
        return werkzeug.bestand(tmp_path / "d.sqlite")["muster"]
    return fn


def _art(con, art, isin=NORD, frage=None, **b):
    """Die offene Frage der Kontozeile mit dieser Buchung beantworten, wie es ein falscher Vorschlag täte."""
    p = frage or _fragen(con, art="kapitalmassnahme")[0]
    r = antworten.antworten(con, p["id"], "andere_art", {"buchung": {"art": art, "isin": isin, "depot": "eigen", "datum": "2026-08-20", **b}})
    return r["buchungen"][0]


def _eins(**mehr):
    return {**NICHTS, "buchungen": 1, "ueber_antwort": 1, **mehr}


def test_leer_und_richtig_gebuchtes_zaehlt_nirgends(con, ein, zaehlen):
    ein(m.abrechnung(beleg="1000001"))
    ein(_zeile("2026-03-13", "-1029.90", "kauf", isin=NORD, stueck="40", belegnummer="1000001"))
    aus = zaehlen()
    assert set(aus) == {"kauf_doppelt", "kaufpreis_als_steuer", "anrecht_fremdes_papier", "fremdwaehrung_als_euro", "gutschrift_ohne_art"}
    assert {k: {x: v[x] for x in NICHTS} for k, v in aus.items()} == {k: NICHTS for k in aus}


def test_zweite_buchung_desselben_belegs(con, ein, zaehlen):
    ein(m.abrechnung(beleg="1000001"))
    ein(_zeile("2026-03-13", "-1100.00", "kauf", isin=NORD, stueck="40", belegnummer="1000001"))
    (p,) = _fragen(con, unterart="betrag")
    antworten.antworten(con, p["id"], "von_hand", {"buchung": {"art": "kauf", "isin": NORD, "depot": "eigen", "datum": "2026-03-13", "stueck": 40, "netto": 1100}})
    assert zaehlen()["kauf_doppelt"] == _eins()


def test_kaufpreis_als_steuer(con, ein, zaehlen):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_bezug("2026-03-20", "20", "-200.00"))
    antworten.antworten(con, _fragen(con)[0]["id"], "wie_vorschlag")
    ein(_bezug("2026-08-20", "50", "-500.00"))
    _art(con, "steuer", netto=-500)
    ein(_zeile("2026-08-25", "-12.00", isin=NORD, nummer="x", vorschlag={"art": "steuer", "betrag": "-12.00", "grund": "Steuer"}))
    _art(con, "steuer", netto=-12)                      # eine echte Steuer zählt nicht
    assert zaehlen()["kaufpreis_als_steuer"] == _eins(sammelweg_vermutet=1)      # im Test liegen die Antworten dicht beieinander


@pytest.mark.parametrize("name, zahl", [("NORD HOLZ AG ANR.A.", 1), ("NORD ANR.A.", 0), ("GANZ ANDERS AG ANR.A.", 0)])
def test_anrecht_bei_papier_mit_nur_gleichem_ersten_wort(con, ein, zaehlen, name, zahl):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00SPIT0007', 'anrecht', (SELECT id FROM papier WHERE isin = ?))", (NORD,))
    ein(_zeile("2026-08-20", "5.00", isin="ZZ00SPIT0007", stueck="3", name=name, vorschlag={"art": "barausgleich", "betrag": "5.00", "grund": "Spitze"}))
    _art(con, "dividende", netto=5)
    aus = zaehlen()["anrecht_fremdes_papier"]
    assert aus == {**(_eins() if zahl else NICHTS), "zuordnungen": zahl}


@pytest.mark.parametrize("netto, zahl", [(-500, 1), (-450, 0)])
def test_betrag_in_fremder_waehrung_ohne_umrechnung(con, ein, zaehlen, netto, zahl):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_zeile("2026-08-20", "-500.00", waehrung="USD", isin=NORD))
    _art(con, "gebuehr", netto=netto)
    assert zaehlen()["fremdwaehrung_als_euro"] == (_eins() if zahl else NICHTS)


def test_unklare_gutschrift_als_kapitalrueckzahlung_und_herkunft(con, ein, zaehlen):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_gutschrift("50.00"))
    a = _art(con, "kapitalrueckzahlung", netto=50)
    ein(_zeile("2026-08-21", "60.00", isin=WELT, nummer="y"))
    b = _art(con, "kapitalrueckzahlung", isin=WELT, netto=60)
    zeit = lambda bid, t: con.execute("""UPDATE pruefpunkt SET erledigt = ? WHERE (dokument_id, 1) IN
        (SELECT dokument_id, position FROM beleg_bezug WHERE buchung_id = ?)""", (t, bid))
    zeit(a, "2026-09-01T10:00:00"), zeit(b, "2026-09-01T10:05:00")
    assert zaehlen()["gutschrift_ohne_art"] == {**NICHTS, "buchungen": 2, "ueber_antwort": 2}
    zeit(b, "2026-09-01T10:00:01")                      # beide Antworten in derselben Sekunde: so schnell ist nur der Sammelweg
    assert zaehlen()["gutschrift_ohne_art"]["sammelweg_vermutet"] == 2
    buchen.korrigieren(con, a, {"notiz": "x"}, sammelweg.GRUND)
    assert zaehlen()["gutschrift_ohne_art"]["sammelweg_belegt"] == 1
    buchen.ausser_kraft(con, b, "falsch")               # nicht mehr wirksam: zählt nicht
    assert zaehlen()["gutschrift_ohne_art"]["buchungen"] == 1


def test_aufruf_liest_nur_und_nennt_nur_zahlen(con, ein, tmp_path):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_gutschrift("50.00"))
    _art(con, "kapitalrueckzahlung", netto=50)
    db.schreibe(con, lambda c: None)
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    datei = tmp_path / "d.sqlite"
    vorher = hashlib.sha256(datei.read_bytes()).hexdigest()
    r = subprocess.run([sys.executable, "tools/einklick_bestand.py", str(datei)], cwd=WURZEL, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    aus = json.loads(r.stdout)
    assert hashlib.sha256(datei.read_bytes()).hexdigest() == vorher and aus["muster"]["gutschrift_ohne_art"]["buchungen"] == 1

    def nur_zahlen(x):
        return all(nur_zahlen(v) for v in x.values()) if isinstance(x, dict) else type(x) is int
    assert nur_zahlen(aus) and NORD not in r.stdout


def test_falscher_aufruf(tmp_path):
    assert werkzeug.main([]) == 2 and werkzeug.main([str(tmp_path / "fehlt.sqlite")]) == 2
    assert list(tmp_path.iterdir()) == []

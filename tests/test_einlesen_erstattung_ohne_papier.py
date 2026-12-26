"""Erstattungen ohne jede Papierangabe (keine ISIN, WKN oder Belegnummer) bei mehreren Depots: EINE gemeinsame Frage
„N Erstattungen ohne Papierangabe: welches Depot?“, einmal für alle beantwortet oder für einzelne Zeilen; nie geraten.
Nur erfundene Daten."""
import json

import pytest

from lotwise.einlesen import annahme, antworten, depots, offen
from tests import test_einlesen_muster as m

ZEILE = "REF. 123456, ERSTATTUNG AUSLAENDISCHER QUELLENSTEUER ZU REFERENZNUMMER GUT-123-TAX-{} OUR REF: 123WO12345678901"


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "x.sqlite", papiere=())
    c.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zweit', 'Zweitdepot', ?)", ('["999999999902"]',))
    c.commit()
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    yield c
    c.close()


def _auszug(tage):
    zeilen = []
    for i, tag in enumerate(tage):
        u = m.umsatz(tag, "3.20", "quellensteuer_erstattung")
        u["text"] = ZEILE.format(1234560 + i)
        zeilen.append(u)
    return m.kontoauszug(zeilen, von=tage[0][:8] + "01", bis=tage[0][:8] + "28")


def _ein(con, tmp_path, *ex):
    annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b", lesen=m.lesen)


def _frage(con):
    r = con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' AND unterart = 'ohne_papier'").fetchall()
    return [dict(x) for x in r]


def _steuer(con):
    return sorted(tuple(r) for r in con.execute("SELECT depot_id, netto_ct FROM buchung WHERE art = 'steuer' AND aktiv = 1"))


def test_eine_frage_fuer_alle_und_antwort_fuer_alle(con, tmp_path):
    _ein(con, tmp_path, _auszug(["2026-05-10", "2026-05-12"]), _auszug(["2026-06-10"]))
    (f,) = _frage(con)
    d = json.loads(f["daten"])
    assert d["anzahl"] == 3 and f["text"].startswith("3 Erstattungen ohne Papierangabe") and _steuer(con) == []
    assert all("GUT-123-TAX" in z["text"] for z in d["zeilen"])                  # Einzelansicht
    assert offen.offene_vorgaenge(con) == [] and con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0] == 1
    antworten.antworten(con, f["id"], "depot_zu", {"depot": "zweit"})
    assert _steuer(con) == [("zweit", 320)] * 3 and _frage(con) == [] and offen.offene_vorgaenge(con) == []
    _ein(con, tmp_path, _auszug(["2026-07-10"]))                                   # neue Zeile später: neue Frage
    (g,) = _frage(con)
    assert json.loads(g["daten"])["anzahl"] == 1 and g["id"] != f["id"]


def test_antwort_fuer_einzelne_zeilen(con, tmp_path):
    _ein(con, tmp_path, _auszug(["2026-05-10", "2026-05-12"]))
    (f,) = _frage(con)
    z = json.loads(f["daten"])["zeilen"][0]
    antworten.antworten(con, f["id"], "depot_zu", {"depot": "eigen", "zeilen": [[z["dokument_id"], z["position"]]]})
    assert _steuer(con) == [("eigen", 320)]
    (f2,) = _frage(con)
    assert f2["id"] == f["id"] and json.loads(f2["daten"])["anzahl"] == 1 and offen.offene_vorgaenge(con) == []


def test_ignorieren_fuer_alle(con, tmp_path):
    _ein(con, tmp_path, _auszug(["2026-05-10", "2026-05-12"]))
    antworten.antworten(con, _frage(con)[0]["id"], "ignorieren")
    assert _steuer(con) == [] and _frage(con) == [] and offen.offene_vorgaenge(con) == []


def test_alte_einzelfragen_gehen_mit_der_neupruefung_auf(con, tmp_path, monkeypatch):
    from lotwise.einlesen import konto, nachpruefung
    with monkeypatch.context() as alt:
        alt.setattr(konto, "ohne_papier", lambda c, u: False)                     # die alte Regel: je Zeile eine Frage
        _ein(con, tmp_path, _auszug(["2026-05-10", "2026-05-12"]))
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen' AND unterart = 'ohne_depot'").fetchone()[0] == 2
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    con.commit()
    nachpruefung.lauf(con)
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen' AND unterart = 'ohne_depot'").fetchone()[0] == 0
    assert json.loads(_frage(con)[0]["daten"])["anzahl"] == 2 and offen.offene_vorgaenge(con) == []


def test_nur_ein_depot_bucht_wie_bisher(tmp_path):
    c = m.leer(tmp_path / "y.sqlite", papiere=())
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    _ein(c, tmp_path, _auszug(["2026-05-10"]))
    assert _steuer(c) == [("eigen", 320)] and _frage(c) == []

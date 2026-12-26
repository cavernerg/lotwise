"""Überverkauf beim Einlesen: EINE Frage je Depot und Papier, sie nennt das Papier und alle wartenden Belege und löst sich von
selbst, sobald der fehlende Zugang da ist. Nur erfundene Daten."""
import json

from lotwise.einlesen import annahme, antworten, offen
from tests import test_einlesen_muster as m


def _ein(con, tmp_path, *ex):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b", lesen=m.lesen)["dateien"]


def _fragen(con):
    return [dict(r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' AND unterart = 'ueberverkauf'")]


def _zwei_verkaeufe(con, tmp_path):
    _ein(con, tmp_path, m.abrechnung(art="verkauf", stueck="10", beleg="11", datum="2026-04-02"),
         m.abrechnung(art="verkauf", stueck="5", beleg="12", datum="2026-05-02"))


def test_eine_frage_je_papier_mit_papier_und_belegen(tmp_path):
    con = m.leer(tmp_path / "a.sqlite")
    _zwei_verkaeufe(con, tmp_path)
    (f,), nord = _fragen(con), con.execute("SELECT id FROM papier WHERE isin = ?", (m.ISIN["nord"],)).fetchone()[0]
    d = json.loads(f["daten"])
    assert f["papier_id"] == nord and d["anzahl"] == 2 and len(d["belege"]) == 2 and "Betrifft 2 Belege" in f["text"]
    assert offen.offene_vorgaenge(con) == []


def test_loest_sich_nach_dem_fehlenden_kauf_von_selbst(tmp_path):
    con = m.leer(tmp_path / "a.sqlite")
    _zwei_verkaeufe(con, tmp_path)
    _ein(con, tmp_path, m.abrechnung(stueck="20", beleg="10", datum="2026-03-02"))
    annahme.wartende(con, abschnitt="auto")
    assert _fragen(con) == [] and offen.offene_vorgaenge(con) == []
    assert con.execute("SELECT count(*) FROM buchung WHERE art = 'verkauf' AND aktiv = 1").fetchone()[0] == 2
    assert con.execute("SELECT loesung FROM pruefpunkt WHERE unterart = 'ueberverkauf'").fetchone()[0] == "von selbst"


def test_ignorieren_gilt_fuer_alle_wartenden_belege(tmp_path):
    con = m.leer(tmp_path / "a.sqlite")
    _zwei_verkaeufe(con, tmp_path)
    antworten.antworten(con, _fragen(con)[0]["id"], "ignorieren")
    assert {r[0] for r in con.execute("SELECT zustand FROM dokument")} == {"ignoriert"}
    assert _fragen(con) == [] and offen.offene_vorgaenge(con) == []


def test_alte_einzelfragen_gehen_mit_der_neupruefung_in_die_gemeinsame_ueber(tmp_path, monkeypatch):
    from lotwise.einlesen import buchen_aus_extrakt as bx, nachpruefung, pruefliste
    con = m.leer(tmp_path / "a.sqlite")
    with monkeypatch.context() as alt:                     # die alte Regel: je Beleg eine Frage ohne Papier
        alt.setattr(bx, "_ueberverkauf_frage", lambda c, p, dok: pruefliste.anlegen(
            c, p.art, f"bestand_abweichung:ueberverkauf:dok:{dok}", p.text, unterart=p.unterart, dokument_id=dok, daten={"wartet": True}))
        _zwei_verkaeufe(con, tmp_path)
    assert len(_fragen(con)) == 2 and {f["papier_id"] for f in _fragen(con)} == {None}
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    con.commit()
    nachpruefung.lauf(con)
    (f,) = _fragen(con)
    assert f["papier_id"] is not None and json.loads(f["daten"])["anzahl"] == 2 and offen.offene_vorgaenge(con) == []

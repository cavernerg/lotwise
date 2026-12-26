"""Ein Beleg, bei dem ein unerwarteter Fehler auftritt, wird für sich als fehlerhaft gekennzeichnet; andere Belege, die Neuprüfung
nach einem Update und der Zeitplan laufen weiter, und die Sicherung vor dem Update bleibt die ursprüngliche. Nur erfundene Daten."""
import logging
import sqlite3

import pytest

from lotwise import db
from lotwise.einlesen import annahme, buchen_aus_extrakt as bx, nachpruefung, offen
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.test_einlesen_einklick import NORD, WELT, _fragen, _gebucht, con, ein  # noqa: F401  (Fixtures)


def _zustand(con, dok):
    return tuple(con.execute("SELECT zustand, grund FROM dokument WHERE id = ?", (dok,)).fetchone())


def _kaputt(monkeypatch, *doks, fehler=None):
    """Das Entscheiden dieser Belege bricht ab, nachdem es schon etwas geschrieben hat."""
    echt = bx.verarbeiten

    def verarbeiten(c, dok, **k):
        r = echt(c, dok, **k)
        if dok in doks:
            raise fehler or KeyError("geheimer Inhalt")
        return r
    monkeypatch.setattr(bx, "verarbeiten", verarbeiten)
    return lambda: monkeypatch.setattr(bx, "verarbeiten", echt)


def _verkaeufe(ein):
    """Zwei Verkäufe ohne Bestand: beide Belege warten."""
    return [r["dokument_id"] for r in ein(m.abrechnung("verkauf", isin=NORD, beleg="1"), m.abrechnung("verkauf", isin=WELT, beleg="2", datum="2026-03-14"))]


def _zwei_wartende(con, ein):
    """Zu beiden Verkäufen ist der Bestand inzwischen gebucht, beide Belege warten auf ihren Abschnitt."""
    a, b = _verkaeufe(ein)
    for isin in (NORD, WELT):
        buchen.anlegen(con, {"art": "kauf", "isin": isin, "depot": "eigen", "datum": "2026-01-02", "stueck": 100, "netto": 1000, "quelle": "hand"})
    db.schreibe(con, annahme.vormerken)
    assert _gebucht(con, "verkauf") == [] and annahme.wartend(con) == 2
    return a, b


@pytest.mark.parametrize("abschnitt", ["auto", None])
def test_ein_fehlerhafter_beleg_haelt_die_anderen_nicht_auf(con, ein, monkeypatch, caplog, abschnitt):
    a, b = _zwei_wartende(con, ein)
    _kaputt(monkeypatch, a)
    with caplog.at_level(logging.ERROR, "lotwise.einlesen"):
        annahme.wartende(con, abschnitt=abschnitt)
    assert _zustand(con, a) == ("fehler", "interner Fehler") and _zustand(con, b)[0] == "gebucht"
    assert len(_gebucht(con, "verkauf")) == 1                             # vom fehlerhaften Beleg bleibt nichts halb Gebuchtes
    assert [(p["unterart"], p["dokument_id"]) for p in _fragen(con)] == [("fehler", a)]
    assert "KeyError" in caplog.text and "geheimer Inhalt" not in caplog.text and offen.offene_vorgaenge(con) == []


def test_neue_belege_lassen_sich_trotz_eines_fehlerhaften_einreichen(con, ein, monkeypatch):
    a, _ = _zwei_wartende(con, ein)
    _kaputt(monkeypatch, a)
    (r,) = ein(m.abrechnung(beleg="9"))
    assert r["ergebnis"] == "neu_gebucht" and len(_gebucht(con, "verkauf")) == 1 and annahme.wartend(con) == 0


def test_neu_lesen_versucht_den_fehlerhaften_beleg_auch_bei_gleichem_inhalt_wieder(con, ein, monkeypatch, tmp_path):
    a, _ = _zwei_wartende(con, ein)
    heil = _kaputt(monkeypatch, a)
    annahme.wartende(con, abschnitt="auto")
    r = annahme.neu_lesen(con, a, tmp_path / "b", lesen=m.lesen)           # immer noch fehlerhaft: bleibt gekennzeichnet
    assert r["ergebnis"] == "pruefliste" and _zustand(con, a) == ("fehler", "interner Fehler") and len(_fragen(con)) == 1
    heil()
    assert annahme.neu_lesen(con, a, tmp_path / "b", lesen=m.lesen)["geaendert"] is True
    assert _zustand(con, a) == ("gebucht", None) and _fragen(con) == [] and len(_gebucht(con, "verkauf")) == 2
    assert con.execute("SELECT count(*) FROM extrakt WHERE dokument_id = ?", (a,)).fetchone()[0] == 1


def test_stoerung_der_datenbank_ist_kein_fehler_des_belegs_und_der_merker_bleibt(con, ein, monkeypatch):
    a, b = _zwei_wartende(con, ein)
    voll = sqlite3.OperationalError("database or disk is full")
    voll.sqlite_errorcode = sqlite3.SQLITE_FULL
    heil = _kaputt(monkeypatch, a, fehler=voll)
    with pytest.raises(sqlite3.OperationalError):
        annahme.wartende(con, abschnitt="auto")
    assert _zustand(con, a)[0] == "pruefung" and annahme.wartend(con)      # der Zeitplan versucht es wieder
    heil()
    annahme.wartende(con, abschnitt="auto")
    assert {_zustand(con, d)[0] for d in (a, b)} == {"gebucht"} and annahme.wartend(con) == 0


def test_fehlerhafter_kontoauszug_ruht_in_der_nachbewertung(con, ein):
    """Sonst schlüge jeder Schreibvorgang fehl, dessen Haken denselben Auszug wieder anfasst."""
    (r,) = ein(m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf", stueck="40", isin="ZZ00NORD0002", belegnummer="1000001")]))
    con.execute("UPDATE dokument SET zustand = 'fehler', grund = 'interner Fehler' WHERE id = ?", (r["dokument_id"],))
    con.commit()
    ein(m.abrechnung(beleg="1000001"))
    assert con.execute("SELECT count(*) FROM beleg_bezug WHERE dokument_id = ?", (r["dokument_id"],)).fetchone()[0] == 0


def _alte_fassung(con):
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    con.commit()


def _sicherungen(tmp_path):
    return sorted(p.name for p in (tmp_path / "sicherung").iterdir())


def test_neupruefung_laeuft_trotz_eines_fehlerhaften_belegs_zu_ende(con, ein, monkeypatch, tmp_path):
    a, b = _verkaeufe(ein)
    assert {p["unterart"] for p in _fragen(con)} == {"ueberverkauf"}
    _alte_fassung(con)
    _kaputt(monkeypatch, a)
    nachpruefung.lauf(con)
    assert not nachpruefung.faellig(con) and _zustand(con, a) == ("fehler", "interner Fehler") and _zustand(con, b)[0] == "pruefung"
    assert len(_sicherungen(tmp_path)) == 1


def test_je_fassung_nur_eine_sicherung(con, ein, monkeypatch, tmp_path):
    """Bricht die Neuprüfung jede Minute ab, verdrängt sie die Sicherung vor dem Update nicht."""
    ein(m.abrechnung())
    _alte_fassung(con)
    monkeypatch.setattr(nachpruefung, "_papiere_nachtragen", lambda c: 1 / 0)
    namen = set()
    for _ in range(4):
        with pytest.raises(ZeroDivisionError):
            nachpruefung.lauf(con)
        namen.add(tuple(_sicherungen(tmp_path)))
    assert len(namen) == 1 and len(namen.pop()) == 1


def test_halbe_sicherung_zaehlt_nicht(con, ein, tmp_path):
    ein(m.abrechnung())
    (tmp_path / "sicherung").mkdir()
    halb = tmp_path / "sicherung" / "vor-nachpruefung.tmp"
    halb.write_bytes(b"abgebrochen")
    nachpruefung.sichern(con)
    (name,) = _sicherungen(tmp_path)
    assert name.endswith(".sqlite") and sqlite3.connect(tmp_path / "sicherung" / name).execute("SELECT count(*) FROM buchung").fetchone()[0] == 1

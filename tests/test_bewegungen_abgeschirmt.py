"""Kontobewegungen dürfen den bisherigen Weg nie stören: scheitert das Erfassen, bucht und fragt die App wie ohne sie, der
Auszug ist vorgemerkt und der Nachtrag nimmt ihn wieder auf. Dazu: was eine offene Fassungsfrage schließt, erfasst den Auszug,
und ein Wiedereinblenden während eines Laufs geht nicht verloren. Alles erfunden."""
import logging

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, bewegungen, nachtragen
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb
from tests.test_bewegungen_identitaet import auszug, lesen, zeilen


def _stand(con):
    """Was Version 1 kennt: Buchungen, Bezüge, Prüfpunkte, Zustände, Schlüssel."""
    spalten = ",".join(r[1] for r in con.execute("PRAGMA table_info(buchung)") if r[1] != "erstellt")
    return [list(map(tuple, con.execute(sql))) for sql in (
        f"SELECT {spalten} FROM buchung ORDER BY id", "SELECT * FROM beleg_bezug ORDER BY id",
        "SELECT id, art, unterart, schluessel, dokument_id, buchung_id, papier_id, text, daten, status, loesung FROM pruefpunkt ORDER BY id",
        "SELECT id, zustand, grund, fassung_von, belegart FROM dokument ORDER BY id", "SELECT * FROM beleg_schluessel ORDER BY 1")]


def _einrichten(tmp):
    tmp.mkdir()
    con = m.leer(tmp / "depot.sqlite")
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?)", ("schluessel_salz", chr(34) + "00112233445566778899aabbccddeeff" + chr(34)))
    return con, kb.einrichten(con, tmp / "belege")


def test_scheitert_das_erfassen_bleibt_alles_wie_ohne_kontobewegungen(tmp_path, monkeypatch, caplog):
    echt_erfassen, echt_ableiten = bewegungen.erfassen, bewegungen._ableiten
    monkeypatch.setattr(bewegungen, "erfassen", lambda c, dok, **kw: {"neu": 0, "fundstellen": 0, "entfernt": 0})
    ohne, _ = _einrichten(tmp_path / "ohne")
    monkeypatch.setattr(bewegungen, "erfassen", echt_erfassen)

    def scheitert(*a):
        raise RuntimeError("Geheimer Text 4711")           # mitten im Erfassen: Auszug und erste Bewegung stehen schon
    monkeypatch.setattr(bewegungen, "_ableiten", scheitert)
    caplog.set_level(logging.DEBUG)
    con, erw = _einrichten(tmp_path / "scheitert")
    for x, y in zip(_stand(con), _stand(ohne)):
        assert x == y
    assert not con.execute("SELECT 1 FROM kontobewegung").fetchone() and nachtragen.faellig(con)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "RuntimeError" in text and "4711" not in text
    monkeypatch.setattr(bewegungen, "_ableiten", echt_ableiten)
    nachtragen.lauf(con)                                     # der Nachtrag nimmt sie wieder auf
    assert con.execute("SELECT count(*) FROM kontobewegung").fetchone()[0] == sum(x["zeilen"] for x in erw["konten"].values())
    assert nachtragen.status(con) is None and not nachtragen.faellig(con)
    con.close()
    ohne.close()


def test_scheitert_dauerhaft_hoechstens_dreimal(tmp_path, monkeypatch):
    aufrufe, echt = [], bewegungen._ableiten

    def scheitert(*a):
        aufrufe.append(1)
        raise RuntimeError
    monkeypatch.setattr(bewegungen, "_ableiten", scheitert)
    con, _ = lesen(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None)]))
    for _ in range(6):
        nachtragen.lauf(con)
    assert len(aufrufe) == 1 + nachtragen.VERSUCHE and not nachtragen.faellig(con) and nachtragen.status(con)["fehler"] == 1
    monkeypatch.setattr(bewegungen, "_ableiten", echt)
    nachtragen.anstossen(con)                                # ausdrücklich angestoßen: noch einmal
    nachtragen.lauf(con)
    assert len(zeilen(con)) == 1 and nachtragen.status(con) is None
    con.close()


def test_neu_lesen_scheitert_und_wird_nachgetragen(tmp_path, monkeypatch):
    """Ein schon erfasster Auszug, neu gelesen mit einer Zeile mehr: scheitert das Erfassen, bleibt der alte Stand stehen, bis
    der Nachtrag den neuen erfasst."""
    con, (dok,) = lesen(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None)]))
    neu = auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None), ("2026-01-06", -2, None)])
    echt = bewegungen._ableiten
    monkeypatch.setattr(bewegungen, "_ableiten", lambda *a: 1 / 0)
    annahme.neu_lesen(con, dok, tmp_path / "b", lesen=lambda _: {"zustand": "gelesen", "belegart": "kontoauszug", "technik": "C", "extrakt": neu})
    assert len(zeilen(con)) == 1 and nachtragen.faellig(con)
    monkeypatch.setattr(bewegungen, "_ableiten", echt)
    nachtragen.lauf(con)
    assert len(zeilen(con)) == 2 and not nachtragen.faellig(con)
    con.close()


@pytest.mark.parametrize("antwort", ["weiterer", "neu_gelesen"])
def test_antwort_auf_die_fassungsfrage_erfasst_den_auszug(tmp_path, antwort):
    """Zwei Auszüge gleicher Nummer mit verschiedenem Inhalt: nach „weiterer Beleg“ sind auch die Umsätze des zweiten da; ebenso,
    wenn die Frage sich durch erneutes Lesen von selbst erledigt."""
    a = auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None)])
    b = auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-06", -2, None)])
    con, (_, dok) = lesen(tmp_path, a, b)
    p = con.execute("SELECT id FROM pruefpunkt WHERE dokument_id = ? AND unterart = 'fassung' AND status = 'offen'", (dok,)).fetchone()[0]
    assert len(zeilen(con)) == 1
    if antwort != "neu_gelesen":
        antworten.antworten(con, p, antwort)
    else:
        neu = auszug("2026-02-01", "2026-02-28", "2", 99, [("2026-02-06", -2, None)])
        annahme.neu_lesen(con, dok, tmp_path / "b", lesen=lambda _: {"zustand": "gelesen", "belegart": "kontoauszug", "technik": "C", "extrakt": neu})
    assert con.execute("SELECT erfasst FROM kontoauszug WHERE dokument_id = ?", (dok,)).fetchone()[0] == 1
    assert len(zeilen(con)) == 2
    con.close()


def test_andere_belegart_beim_neu_lesen_entfernt_die_umsaetze(tmp_path):
    con, (dok,) = lesen(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 100, [("2026-01-05", -1, None)]))
    assert len(zeilen(con)) == 1
    neu = m.abrechnung()
    annahme.neu_lesen(con, dok, tmp_path / "b", lesen=lambda _: {"zustand": "gelesen", "belegart": "wertpapierabrechnung", "technik": "C", "extrakt": neu})
    assert zeilen(con) == [] and not con.execute("SELECT 1 FROM kontoauszug").fetchone()
    con.close()


def test_einblenden_waehrend_des_laufs_geht_nicht_verloren(tmp_path, monkeypatch):
    """Ein Bankkonto mit mehr Auszügen, als das Einblenden selbst erfasst, wird mitten im Lauf wieder eingeblendet: derselbe
    Lauf (oder der nächste) erfasst auch dessen Auszüge."""
    monkeypatch.setattr(bewegungen, "SOFORT", 2)
    monkeypatch.setattr(nachtragen, "ERSTER_ABSCHNITT", 1)
    monkeypatch.setattr(annahme, "PAUSE_S", 0)
    monate = [(f"2026-{i:02d}-01", f"2026-{i:02d}-28", str(i), 100 - i) for i in range(1, 6)]
    reihe = [auszug(von, bis, nr, alt, [(von, -1, None)], konto=k) for k in ("9999999 07", "9999999 08") for von, bis, nr, alt in monate]
    con, _ = lesen(tmp_path, *reihe)
    eins, zwei = [r[0] for r in con.execute("SELECT id FROM bankkonto ORDER BY nummer")]
    db.schreibe(con, lambda c: bewegungen.ausblenden(c, zwei))
    con.execute("DELETE FROM kontobewegung_fundstelle")
    con.execute("DELETE FROM kontobewegung")
    con.execute("DELETE FROM kontoauszug WHERE konto = ?", (eins,))
    con.commit()
    echt, n = nachtragen._abschnitt, []

    def abschnitt(con_, teil, *a):
        r = echt(con_, teil, *a)
        n.append(1)
        if len(n) == 1:
            db.schreibe(con_, lambda c: bewegungen.einblenden(c, zwei))
        return r
    monkeypatch.setattr(nachtragen, "_abschnitt", abschnitt)
    nachtragen.anstossen(con)
    nachtragen.lauf(con)
    assert \
        [r[0] for r in con.execute("SELECT count(*) FROM kontobewegung GROUP BY konto")] == [5, 5]
    assert not nachtragen.faellig(con)
    con.close()

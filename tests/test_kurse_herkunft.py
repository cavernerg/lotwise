"""Liefert die Quelle unter einem Kürzel ein anderes Papier, bleiben die Kurse draußen und die Prüfliste fragt."""
import datetime as dt
import json

import pytest

from lotwise.einlesen import antworten, pruefliste
from lotwise.kurse import indizes
from tests.test_kurse_quellen import Netz, chart, con, lauf, zeilen  # noqa: F401  (con: Fixture)

TAGE = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
ALT = [100.0, 101.0, 99.5, 100.5, 102.0]
FREMD = [70.0, 71.5, 70.2, 69.0, 70.8]


def antwort(kurse, tage=TAGE, name="Musterpapier", kurzname="MUSTER", boerse="GER", **kw):
    a = json.loads(chart("AAAA.DE", list(zip(tage, kurse)), **kw))
    a["chart"]["result"][0]["meta"].update(longName=name, shortName=kurzname, exchangeName=boerse)
    return json.dumps(a).encode()


def hole(con, *a, **kw):
    return lauf(con, Netz({"AAAA.DE": antwort(*a, **kw)}))


def fragen(con, status="offen"):
    return [dict(r) for r in con.execute("SELECT * FROM pruefpunkt WHERE unterart = 'anderes_papier' AND status = ? ORDER BY id", (status,))]


@pytest.fixture
def alt(con):  # noqa: F811
    hole(con, ALT)
    assert [z["kurs"] for z in zeilen(con)] == ALT and not fragen(con)
    return con


NEU = TAGE[2:] + ["2026-12-14", "2026-12-15"]


@pytest.mark.parametrize("fall", [
    dict(kurse=FREMD),                                                          # gleicher Name, aber andere Kurse an denselben Tagen
    dict(kurse=FREMD, name="Ganz Andere AG", kurzname="ANDERE"),
    dict(kurse=[50.0, 51.0], tage=NEU[3:], name="Ganz Andere AG", kurzname="ANDERE"),      # keine gemeinsamen Tage: der Name reicht
    dict(kurse=[50.0, 51.0], tage=NEU[3:], boerse="PNK"),
], ids=["kurse", "name_und_kurse", "name", "boerse"])
def test_anderes_papier_wird_nicht_uebernommen_und_gefragt(alt, fall):
    fall = {"tage": NEU, **fall}
    hole(alt, **fall)
    hole(alt, **fall)
    assert [z["kurs"] for z in zeilen(alt)] == ALT                              # nichts dazu, nichts geändert
    (f,) = fragen(alt)                                                          # eine Frage, nicht jeden Abend eine neue
    assert f["art"] == "kurs_unplausibel" and f["papier_id"] == 1 and "AAAA.DE" in f["text"]
    assert not alt.execute("SELECT 1 FROM pruefpunkt WHERE unterart = 'split_verdacht'").fetchone()


@pytest.mark.parametrize("fall", [
    dict(name="Neuer Name SE", kurzname="NEU"),                                 # umbenannt, dieselben Kurse
    dict(name=None),                                                            # Name fehlt einmal, Kurzname gleich
    dict(boerse="XET"),
], ids=["umbenannt", "ohne_langnamen", "boersenkuerzel"])
def test_dasselbe_papier_ohne_frage(alt, fall):
    hole(alt, ALT[2:] + [103.0, 104.0], NEU, **fall)
    assert zeilen(alt)[-1]["kurs"] == 104.0 and not fragen(alt)
    hole(alt, [105.0], ["2026-12-16"], **fall)                                  # der neue Name ist jetzt der bekannte
    assert zeilen(alt)[-1]["kurs"] == 105.0 and not fragen(alt)


@pytest.mark.parametrize("faktor", [100, 0.01, 0.5, 0.1])
def test_einheit_und_split_bleiben_bei_den_bisherigen_regeln(alt, faktor):
    hole(alt, [k * faktor for k in ALT[2:] + [103.0, 104.0]], NEU)
    assert not fragen(alt) and len(zeilen(alt)) == 7


def test_normaler_kurssturz_ist_kein_anderes_papier(alt):
    hole(alt, ALT[2:] + [60.0, 61.0], NEU)
    assert not fragen(alt) and zeilen(alt)[-1]["kurs"] == 61.0


def test_bestand_ohne_gemerkte_herkunft_vergleicht_die_kurse(alt):
    """Nach dem Update ist noch nichts gemerkt: die gespeicherten Kurse genügen."""
    alt.execute("DELETE FROM einstellung WHERE schluessel = 'kurs_herkunft'")
    hole(alt, FREMD, NEU)
    assert len(fragen(alt)) == 1 and [z["kurs"] for z in zeilen(alt)] == ALT


def test_antwort_kurs_ist_richtig_uebernimmt_ab_jetzt(alt):
    hole(alt, FREMD, NEU, name="Neu AG", kurzname="NEU")
    (f,) = fragen(alt)
    assert pruefliste.antworten_zu(f["art"], f["unterart"]) == ["kurs_ok", "sperren", "handkurs"]
    antworten.antworten(alt, f["id"], "kurs_ok")
    hole(alt, FREMD + [72.0], NEU + ["2026-12-16"], name="Neu AG", kurzname="NEU")
    assert [z["kurs"] for z in zeilen(alt)] == ALT + [69.0, 70.8, 72.0] and not fragen(alt)
    hole(alt, ALT[2:] + [103.0, 104.0], NEU)                                    # wieder ein anderes: wieder eine Frage
    assert len(fragen(alt)) == 1


def test_antwort_sperren_laesst_die_kurse_draussen_und_die_alten_stehen(alt):
    hole(alt, FREMD[:3], TAGE[2:], name="Neu AG", kurzname="NEU")
    antworten.antworten(alt, fragen(alt)[0]["id"], "sperren")
    hole(alt, FREMD, NEU, name="Neu AG", kurzname="NEU")
    assert [(z["kurs"], z["status"]) for z in zeilen(alt)] == [(k, "ok") for k in ALT] and not fragen(alt)


def test_frage_erledigt_sich_wenn_das_richtige_papier_wieder_kommt_oder_das_kuerzel_wechselt(alt):
    hole(alt, FREMD, NEU, name="Neu AG", kurzname="NEU")
    hole(alt, ALT[2:] + [103.0, 104.0], NEU)
    assert not fragen(alt) and zeilen(alt)[-1]["kurs"] == 104.0
    hole(alt, FREMD, NEU, name="Neu AG", kurzname="NEU")
    assert len(fragen(alt)) == 1                                                # erneut falsch: erneut gefragt
    alt.execute("UPDATE papier SET symbol = 'AAAA.F' WHERE id = 1")
    lauf(alt, Netz({"AAAA.F": antwort([106.0], ["2026-12-16"], name="Musterpapier", boerse="FRA")}))
    assert not fragen(alt) and zeilen(alt)[-1]["kurs"] == 106.0


def test_index_ohne_frage_und_ohne_fremde_kurse(con):  # noqa: F811
    indizes.einrichten(con)
    con.execute("DELETE FROM papier WHERE ist_index = 1 AND symbol <> 'EUNL.DE'")
    hier = lambda *a, **kw: lauf(con, Netz({"AAAA.DE": antwort(ALT), "EUNL.DE": antwort(*a, **kw)}))  # noqa: E731
    hier(ALT)
    hier(FREMD, NEU, name="Anderer Fonds", kurzname="ANDERS")
    pid = con.execute("SELECT id FROM papier WHERE symbol = 'EUNL.DE'").fetchone()[0]
    assert [z["kurs"] for z in zeilen(con, pid)] == ALT and not fragen(con)


KURS_IN_DOLLAR = [1.081, 1.084, 1.079, 1.082, 1.086, 1.083, 1.088]              # ein Euro in Dollar, erfunden
LANG = ["2026-12-03", "2026-12-04", *TAGE]
EIGEN = [98.0, 99.2, *ALT]


@pytest.mark.parametrize("neu, anders", [
    ([round(k * d, 2) for k, d in zip(EIGEN, KURS_IN_DOLLAR)], False),           # dasselbe Papier, nur in Dollar
    ([round(k * d / (4 if t > "2026-12-08" else 1), 2) for t, k, d in zip(LANG, EIGEN, KURS_IN_DOLLAR)], False),      # und mittendrin ein Split
    ([70.0, 74.5, 69.1, 73.8, 68.2, 72.9, 67.5], True),                          # gleicher Name, anderer Verlauf
], ids=["waehrung", "waehrung_und_split", "anderes"])
def test_andere_waehrung_und_vielleicht_ein_anderes_papier(con, neu, anders):  # noqa: F811
    """Über Währungen hinweg sagt die Höhe nichts, der Verlauf schon."""
    hole(con, EIGEN, LANG)
    con.execute("UPDATE papier SET waehrung = 'USD' WHERE id = 1")               # wie nach der Antwort „jetzt in USD“
    con.commit()
    hole(con, neu + [neu[-1]], LANG + ["2026-12-14"], waehrung="USD")
    assert bool(fragen(con)) is anders
    assert [z["waehrung"] for z in zeilen(con)] == ["EUR"] * 7 + ["USD"] * (not anders)
    if anders:
        antworten.antworten(con, fragen(con)[0]["id"], "kurs_ok")                # die Antwort gilt, es fragt nicht noch einmal
        hole(con, neu + [neu[-1], 68.0], LANG + ["2026-12-14", "2026-12-15"], waehrung="USD")
        assert not fragen(con) and zeilen(con)[-1]["waehrung"] == "USD"


def test_wochenkurse_in_anderer_waehrung_sind_kein_anderes_papier(con):  # noqa: F811
    """Zwischen weit auseinander liegenden Tagen bewegt sich auch der Devisenkurs: Daraus folgt nichts."""
    tage = ["2026-08-03", "2026-09-01", "2026-10-01", "2026-11-02", "2026-12-01"]
    hole(con, [100.0] * 5, tage)
    con.execute("UPDATE papier SET waehrung = 'USD' WHERE id = 1")
    con.commit()
    hole(con, [108.0, 111.5, 106.2, 110.4, 105.1, 105.3], tage + ["2026-12-14"], waehrung="USD")
    assert not fragen(con) and zeilen(con)[-1]["waehrung"] == "USD"

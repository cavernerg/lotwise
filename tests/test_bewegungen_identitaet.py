"""Welche Zeilen zweier Auszüge dieselbe Kontobewegung sind: Buchungstag, Valuta, Betrag und der Saldo nach der Zeile. Zwei
Zahlungen gleichen Betrags am Grenztag bleiben zwei, dieselbe Zeile in überlappenden Auszügen bleibt eine, gleich in welcher
Reihenfolge die Auszüge ankommen; ein Auszug mit unsicherem Saldo liefert keine Zeilen und ist sichtbar. Alles erfunden."""
import itertools

import pytest

from lotwise import db
from lotwise.einlesen import annahme, bewegungen, saldenkette
from tests import test_einlesen_muster as m

KONTO = "9999999 07"


def auszug(von, bis, nummer, alt, zeilen, konto=KONTO, **mehr):
    """Extrakt eines Auszugs: alt in Euro, zeilen = [(Tag, Betrag, Text)]; der Neue Saldo ergibt sich."""
    us = []
    for tag, betrag, text in zeilen:
        u = m.umsatz(tag, f"{betrag:.2f}", "zahlungsverkehr", vorgang="SEPA Lastschrift")
        u["text"] = text
        us.append(u)
    e = m.kontoauszug(us, konto=konto, von=von, bis=bis, nummer=nummer)
    e["auszug"].update(saldo_alt=f"{alt:.2f}", saldo_neu=f"{alt + sum(z[1] for z in zeilen):.2f}")
    e["auszug"].update(mehr)
    return e


def lesen(tmp_path, *extrakte, name="depot.sqlite"):
    con = m.leer(tmp_path / name)
    r = annahme.einreichen(con, [(f"{i}.pdf", m.datei(e, salz=str(i))) for i, e in enumerate(extrakte)], tmp_path / "b", lesen=m.lesen)
    return con, [z["dokument_id"] for z in r["dateien"]]


def nacheinander(tmp_path, extrakte, name):
    """Jeder Auszug einzeln hochgeladen, in dieser Reihenfolge."""
    con = m.leer(tmp_path / name)
    doks = []
    for i, e in enumerate(extrakte):
        doks.append(annahme.einreichen(con, [(f"{i}.pdf", m.datei(e, salz=str(i)))], tmp_path / "b", lesen=m.lesen)["dateien"][0]["dokument_id"])
    return con, doks


def zeilen(con):
    return sorted((r[0], r[1], r[2]) for r in con.execute("SELECT buchungstag, betrag_kw, saldo_kw FROM kontobewegung"))


def test_grenztag_zwei_zahlungen_gleichen_betrags(tmp_path):
    """Auszug 1 endet am 31.01., Auszug 2 beginnt am 31.01.; in jedem steht eine andere Zahlung über 50 Euro (ohne Text)."""
    con, _ = lesen(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 1000, [("2026-01-31", -50, None)]),
                   auszug("2026-01-31", "2026-02-28", "2", 950, [("2026-01-31", -50, None), ("2026-02-03", -1, None)]))
    assert zeilen(con) == [("2026-01-31", -5000, 90000), ("2026-01-31", -5000, 95000), ("2026-02-03", -100, 89900)]


@pytest.mark.parametrize("folge", list(itertools.permutations(range(2))))
def test_zwei_gleiche_betraege_der_zweite_auszug_nennt_nur_einen(tmp_path, folge):
    a = auszug("2026-01-01", "2026-01-31", "1", 1000, [("2026-01-31", -50, "Text A"), ("2026-01-31", -50, "Text B")])
    b = auszug("2026-01-31", "2026-02-28", "2", 950, [("2026-01-31", -50, "Text B"), ("2026-02-03", -1, "Text C")])
    con, _ = nacheinander(tmp_path, [(a, b)[i] for i in folge], "d.sqlite")
    assert sorted(r[0] for r in con.execute("SELECT text FROM kontobewegung")) == ["Text A", "Text B", "Text C"]
    assert zeilen(con) == [("2026-01-31", -5000, 90000), ("2026-01-31", -5000, 95000), ("2026-02-03", -100, 89900)]


@pytest.mark.parametrize("folge", list(itertools.permutations(range(3))))
def test_drei_auszuege_dieselbe_zeile_nur_einmal(tmp_path, folge):
    """Auszug 1 enthält A, die Auszüge 2 und 3 enthalten beide B (gleicher Tag und Betrag): A und B je einmal."""
    a = auszug("2026-01-01", "2026-01-31", "1", 1000, [("2026-01-31", -50, "Text A")])
    b = auszug("2026-01-31", "2026-02-10", "2", 950, [("2026-01-31", -50, "Text B")])
    c = auszug("2026-01-31", "2026-02-28", "3", 950, [("2026-01-31", -50, "Text B"), ("2026-02-20", -2, "Text D")])
    con, _ = nacheinander(tmp_path, [(a, b, c)[i] for i in folge], "d.sqlite")
    assert sorted(r[0] for r in con.execute("SELECT text FROM kontobewegung")) == ["Text A", "Text B", "Text D"]
    assert con.execute("SELECT count(*) FROM kontobewegung_fundstelle").fetchone()[0] == 4


@pytest.mark.parametrize("folge", list(itertools.permutations(range(3))))
def test_restfall_gleicher_saldo_am_selben_tag(tmp_path, folge):
    """+50, −50, +50 am selben Tag: die erste und die dritte Zeile haben denselben Saldo danach. Zwei Bewegungen, auch wenn ein
    überlappender Auszug alle drei wiederholt oder der nächste Auszug mitten im Tag beginnt."""
    t = "2026-01-31"
    voll = auszug("2026-01-01", t, "1", 100, [(t, 50, "eins"), (t, -50, "zwei"), (t, 50, "drei")])
    wieder = auszug(t, "2026-02-10", "2", 100, [(t, 50, "eins"), (t, -50, "zwei"), (t, 50, "drei"), ("2026-02-05", -1, "vier")])
    mitten = auszug(t, "2026-02-12", "3", 150, [(t, -50, "zwei"), (t, 50, "drei"), ("2026-02-05", -1, "vier")])
    con, _ = nacheinander(tmp_path, [(voll, wieder, mitten)[i] for i in folge], "d.sqlite")
    assert sorted(r[0] for r in con.execute("SELECT text FROM kontobewegung")) == ["drei", "eins", "vier", "zwei"]
    assert con.execute("SELECT count(*) FROM kontobewegung_fundstelle").fetchone()[0] == 10


@pytest.mark.parametrize("folge", list(itertools.permutations(range(2))))
def test_restfall_ueber_die_grenze(tmp_path, folge):
    """Auszug 1 endet nach +50, Auszug 2 beginnt am selben Tag mit −50, +50: die zweite Gutschrift hat denselben Saldo danach
    wie die erste und ist trotzdem eine eigene Zahlung."""
    t = "2026-01-31"
    a = auszug("2026-01-01", t, "1", 100, [(t, 50, None)])
    b = auszug(t, "2026-02-28", "2", 150, [(t, -50, None), (t, 50, None)])
    con, _ = nacheinander(tmp_path, [(a, b)[i] for i in folge], "d.sqlite")
    assert zeilen(con) == [(t, -5000, 10000), (t, 5000, 15000), (t, 5000, 15000)]


@pytest.mark.parametrize("mehr", [{"saldo_alt": None}, {"saldo_neu": "1.00"}, {"saldo_neu": None}])
def test_unsicherer_saldo_wird_nicht_erfasst_und_ist_sichtbar(tmp_path, mehr):
    """Ohne Alten Saldo oder mit Salden, die nicht aufgehen, ist der Saldo je Zeile nicht bekannt: nichts wird geraten. Der
    Auszug steht als nicht sicher in der Kette (Lücke), auch wenn der Nutzer den Beleg bestätigt hat."""
    a = auszug("2026-01-01", "2026-01-31", "1", 1000, [("2026-01-10", -50, None)])
    b = auszug("2026-02-01", "2026-02-28", "2", 950, [("2026-02-10", -50, None)], **mehr)
    con, (_, dok) = lesen(tmp_path, a, b)
    for _ in range(2):
        assert tuple(con.execute("SELECT sicher, erfasst FROM kontoauszug WHERE dokument_id = ?", (dok,)).fetchone()) == (0, 0)
        assert zeilen(con) == [("2026-01-10", -5000, 95000)]
        k = saldenkette.kette(con, con.execute("SELECT id FROM bankkonto").fetchone()[0])
        assert [(lu["art"], lu["dokument"]) for lu in k["luecken"]] == [("unsicher", dok)]
        db.schreibe(con, lambda c: bewegungen.erfassen(c, dok, trotz_urteil=True))


@pytest.mark.parametrize("anders", [50, -50])
def test_neu_gelesene_salden_behalten_die_angaben(tmp_path, anders):
    """Neu gelesen mit anderem Alten Saldo (beide gehen auf): dieselbe Zeile bleibt dieselbe Bewegung samt Notiz, auch wenn der
    neue Saldo einer Zeile der alte ihrer Nachbarin ist."""
    z = [("2026-01-10", -50, None), ("2026-01-10", -50, None)]
    con, (dok,) = lesen(tmp_path, auszug("2026-01-01", "2026-01-31", "1", 1000, z))
    ids = [r[0] for r in con.execute("SELECT id FROM kontobewegung ORDER BY id")]
    db.schreibe(con, lambda c: c.execute("UPDATE kontobewegung SET notiz = 'n' WHERE id = ?", (ids[0],)))
    neu = auszug("2026-01-01", "2026-01-31", "1", 1000 + anders, z)
    annahme.neu_lesen(con, dok, tmp_path / "b", lesen=lambda _: {"zustand": "gelesen", "belegart": "kontoauszug", "technik": "C", "extrakt": neu})
    assert [tuple(r) for r in con.execute("SELECT id, saldo_kw, notiz FROM kontobewegung ORDER BY id")] == \
        [(ids[0], 95000 + anders * 100, "n"), (ids[1], 90000 + anders * 100, None)]

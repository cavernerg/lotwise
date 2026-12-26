"""Saldenkette je Bankkonto: Lücken (Saldensprung, Nummernsprung, unsicherer Auszug), lückenlose Bereiche, Anfangsguthaben,
Guthaben an einem Tag, Vermerke; Zwischenauszüge und Zeit ohne Auszug bei gleichem Saldo sind keine Lücke."""
import json

import pytest

from lotwise import db
from lotwise.ausgabe import kontofluss
from lotwise.einlesen import saldenkette
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb


@pytest.fixture(scope="module")
def muster(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("kette")
    con = m.leer(tmp / "depot.sqlite")
    erw = kb.einrichten(con, tmp / "belege")
    CON["con"] = con
    yield con, erw
    con.close()


CON = {}


def _konto(k):
    """Id des Bankkontos (Nummer und Währung) eines Musterkontos."""
    return CON["con"].execute("SELECT id FROM bankkonto WHERE nummer = ? AND waehrung = ?",
                              (kb.KONTEN[k][0].replace(" ", ""), kb.KONTEN[k][1])).fetchone()[0]


def test_luecken_und_bereiche(muster):
    con, erw = muster
    d = erw["dokumente"]
    k = saldenkette.kette(con, _konto("03"))
    assert [(lu["art"], lu["nach_dokument"], lu["vor_dokument"]) for lu in k["luecken"]] == [
        ("saldo", d["e04"], d["e06"]), ("unsicher", d["e11"], d["e13"])]
    saldo, unsicher = k["luecken"]
    assert (saldo["von"], saldo["bis"], saldo["sprung_kw"]) == ("2025-04-30", "2025-06-01", -30000)
    assert (unsicher["dokument"], unsicher["von"], unsicher["bis"]) == (d["e12"], "2026-03-01", "2026-03-31")
    assert k["bereiche"] == erw["konten"]["03"]["bereiche"]
    assert (k["von"], k["bis"]) == ("2026-04-01", "2026-04-30")              # der jüngste lückenlose Bereich
    assert k["anfang"] == {"datum": "2024-12-31", "saldo_kw": 0}
    assert k["vermerke"] == [{"art": "nummer", "dokumente": [d["e06"], d["e08"]], "von": "2025-06-30", "bis": "2025-08-01"}]   # nur ein Hinweis


def test_ohne_luecke_zwischenauszug_jahreswechsel_zeit_ohne_auszug(muster):
    con, erw = muster
    for k in ("04", "05", "06"):
        kette = saldenkette.kette(con, _konto(k))
        assert kette["luecken"] == [] and kette["bereiche"] == erw["konten"][k]["bereiche"], k
    assert saldenkette.kette(con, _konto("05"))["anfang"] == {"datum": "2024-12-31", "saldo_kw": 200000}
    k = saldenkette.kette(con, _konto("03"))
    assert erw["dokumente"]["e03z"] not in {d for lu in k["luecken"] for d in (lu["nach_dokument"], lu["vor_dokument"])}   # Zwischenauszug
    assert not any(lu["nach_dokument"] == erw["dokumente"]["e09"] for lu in k["luecken"])  # Okt.–Dez. ohne Auszug, gleicher Saldo
    assert not any(lu["vor_dokument"] == erw["dokumente"]["e11"] for lu in k["luecken"])   # Nummer 10 -> 1 über den Jahreswechsel


def guthaben(con, konto, tag):
    """Saldo am Ende des Tages auf dem Weg, den die Übersicht nutzt; None außerhalb eines lückenlosen Bereichs."""
    k = kontofluss._Konto(con, con.execute("SELECT id, nummer, waehrung, umfang FROM bankkonto WHERE id = ?", (konto,)).fetchone(), [])
    return k.saldo(tag, tag) if any(a <= tag <= b for (a, b), *_ in k.salden) else None


def test_guthaben_am_tag(muster):
    con, erw = muster
    k = _konto("03")
    assert guthaben(con, k, "2025-01-01") == 0
    assert guthaben(con, k, "2025-01-05") == 500000
    assert guthaben(con, k, "2025-01-10") == 600000
    assert guthaben(con, k, "2025-05-15") is None                  # in der Lücke
    e09 = next(x for x in erw["plan"] if x.name == "e09")
    assert guthaben(con, k, "2025-11-15") == kb._cent(e09.neu)       # ohne Auszug, Saldo des letzten
    assert guthaben(con, k, "2026-03-15") is None                  # unsicherer Auszug
    assert guthaben(con, k, "2026-05-01") is None                  # nach dem letzten Auszug
    assert guthaben(con, k, "2024-12-01") is None                  # vor dem ersten


def test_vermerk_bei_abweichenden_fundstellen(muster):
    con, erw = muster
    z = erw["dokumente"]["e03z"]
    pos = con.execute("SELECT position, saldo_kw FROM kontobewegung_fundstelle WHERE dokument_id = ? ORDER BY position LIMIT 1", (z,)).fetchone()
    db.schreibe(con, lambda c: c.execute("UPDATE kontobewegung_fundstelle SET saldo_kw = saldo_kw + 1 WHERE dokument_id = ? AND position = ?",
                                         (z, pos[0])))
    try:
        v = saldenkette.kette(con, _konto("03"))["vermerke"]
        assert [x["art"] for x in v] == ["nummer", "saldo_fundstellen"] and z in v[1]["dokumente"]
    finally:
        db.schreibe(con, lambda c: c.execute("UPDATE kontobewegung_fundstelle SET saldo_kw = ? WHERE dokument_id = ? AND position = ?",
                                             (pos[1], z, pos[0])))


def test_luecken_nach_aussen_ohne_betrag(muster):
    con, erw = muster
    e = saldenkette.luecken_oeffentlich(con)
    assert {x["konto"] for x in e} == {"…03"} and [x["luecke"] for x in e] == ["saldo", "unsicher"]
    text = json.dumps(e, ensure_ascii=False)
    assert "sprung" not in text and "30000" not in text and "9999999" not in text


def test_viele_ueberlappungen_hintereinander(tmp_path):
    """Der häufige Fall: Nachbarauszüge teilen den Grenztag (der spätere wiederholt Zeilen dieses Tages oder
    beginnt nach ihnen), dazu Zwischenauszüge. Jede Zeile einmal, keine falsche Lücke; ein echter Sprung bleibt eine Lücke."""
    from lotwise.einlesen import annahme, depots
    con = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(con, "9999999 07", "eigen")

    def auszug(von, bis, nr, zeilen, alt):
        e = m.kontoauszug([m.umsatz(t, b, "zahlungsverkehr", vorgang="SEPA Überweisung an") for t, b in zeilen],
                          konto="9999999 07", von=von, bis=bis, nummer=nr)
        neu = alt + sum(int(round(float(b) * 100)) for _, b in zeilen)
        e["auszug"].update(saldo_alt=f"{alt / 100:.2f}", saldo_neu=f"{neu / 100:.2f}")
        return e, neu

    dateien, alt, zeilen_gesamt, nr = [], 100000, set(), 0
    for k in range(6):                                  # je Monat: Zwischenauszug, dann Monatsauszug ab demselben Tag
        mon = f"2026-{k + 1:02d}"
        z = [(f"{mon}-05", f"-{10 + k}.00"), (f"{mon}-15", f"{20 + k}.00")]
        rest = [(f"{mon}-20", f"-{30 + k}.00"), (f"{mon}-28", f"{5 + k}.00")]
        nr += 1
        zw, _ = auszug(f"{mon}-01", f"{mon}-15", str(nr), z, alt)          # Zwischenauszug mit der Nummer des Monats
        voll, neu = auszug(f"{mon}-01", f"{mon}-28", str(nr), z + rest, alt)
        dateien += [zw, voll]
        zeilen_gesamt |= set(z + rest)
        alt = neu
        if k == 2:                                      # Grenztag geteilt: der nächste beginnt am 28. und wiederholt dessen Zeile
            nr += 1
            wieder, neu2 = auszug(f"{mon}-28", f"{mon}-30", str(nr), [rest[-1], (f"{mon}-30", "-1.00")],
                                  alt - int(round(float(rest[-1][1]) * 100)))
            dateien.append(wieder)
            zeilen_gesamt.add((f"{mon}-30", "-1.00"))
            alt = neu2
        if k == 4:                                      # Grenztag geteilt, ohne Wiederholung: beginnt am 28. mit dem Neuen Saldo
            nr += 1
            weiter, alt = auszug(f"{mon}-28", f"{mon}-30", str(nr), [(f"{mon}-30", "-3.00")], alt)
            dateien.append(weiter)
            zeilen_gesamt.add((f"{mon}-30", "-3.00"))
    sprung, _ = auszug("2026-08-01", "2026-08-31", str(nr + 1), [("2026-08-03", "-2.00")], alt + 5000)
    dateien.append(sprung)
    annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(dateien)], tmp_path / "b", lesen=m.lesen)
    assert con.execute("SELECT count(*) FROM kontobewegung").fetchone()[0] == len(zeilen_gesamt) + 1
    k = saldenkette.kette(con, con.execute("SELECT id FROM bankkonto WHERE nummer = '999999907'").fetchone()[0])
    assert [lu["art"] for lu in k["luecken"]] == ["saldo"] and k["luecken"][0]["sprung_kw"] == 5000
    assert k["bereiche"] == [["2026-01-01", "2026-06-28"], ["2026-08-01", "2026-08-31"]]


def test_ueberlappung_verdeckt_keine_luecke(tmp_path):
    """Ein Alter Saldo, der zufällig einem früheren Zwischenstand gleicht, ist eine Lücke. Gleiche Nummer zweier Nachbarn ist bei
    passendem Saldo nur ein Hinweis."""
    from lotwise.einlesen import annahme, depots
    con = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(con, "9999999 08", "eigen")

    def auszug(von, bis, nr, zeilen, alt):
        e = m.kontoauszug([m.umsatz(t, b, "zahlungsverkehr") for t, b in zeilen], konto="9999999 08", von=von, bis=bis, nummer=nr)
        e["auszug"].update(saldo_alt=f"{alt / 100:.2f}", saldo_neu=f"{(alt + sum(int(float(b) * 100) for _, b in zeilen)) / 100:.2f}")
        return e
    a = auszug("2026-01-01", "2026-01-28", "1", [("2026-01-05", "-10.00"), ("2026-01-15", "20.00"), ("2026-01-28", "-30.00")], 100000)
    b = auszug("2026-01-20", "2026-01-31", "2", [("2026-01-30", "5.00")], 100000 - 1000)            # Stand nach dem 05.01.
    c = auszug("2026-02-01", "2026-02-28", "2", [("2026-02-03", "1.00")], 100000 - 1000 + 500)       # gleiche Nummer
    annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate((a, b, c))], tmp_path / "b", lesen=m.lesen)
    k = saldenkette.kette(con, con.execute("SELECT id FROM bankkonto WHERE nummer = '999999908'").fetchone()[0])
    assert [lu["art"] for lu in k["luecken"]] == ["saldo"] and [v["art"] for v in k["vermerke"]] == ["nummer"]

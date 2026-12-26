"""Das Muster der Kontobewegungen liest sich mit dem heutigen Stand ein, und seine Erwartungswerte sind in sich stimmig."""
import json
from decimal import Decimal as D

import pytest

from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb


@pytest.fixture(scope="module")
def muster(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("kb")
    con = m.leer(tmp / "depot.sqlite")
    erw = kb.einrichten(con, tmp / "belege")
    yield con, erw
    con.close()


def _extrakt(con, dok):
    return json.loads(con.execute("SELECT daten FROM extrakt WHERE dokument_id = ? ORDER BY id DESC LIMIT 1", (dok,)).fetchone()[0])


def test_liest_sich_ein(muster):
    con, erw = muster
    r = erw["ergebnisse"]
    assert r["abr-kauf"] == r["abr-ohne-konto"] == r["dividende"] == "neu_gebucht"
    assert r["e13-fassung"] == "weitere_fassung" and r["e13-anders"] == "pruefliste" and r["e12"] == "pruefliste"
    grund = dict(con.execute("SELECT dateiname, grund FROM dokument WHERE zustand = 'ignoriert'").fetchall())
    assert grund["e01.pdf"] == grund["g01.pdf"] == grund["g02.pdf"] == "ohne Wertpapierumsatz"
    assert grund["i01.pdf"] == "Konto ignoriert"
    kauf = con.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ?", (erw["dokumente"]["abr-kauf"],)).fetchone()[0]
    assert m.zahl(con, "SELECT count(*) FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'bestaetigung'", kauf) == 1
    assert not m.zahl(con, "SELECT count(*) FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'bestaetigung'", erw["fehlende_kontozeile"])


def test_saldoprobe_und_zeilen_wie_geplant(muster):
    """Jeder Auszug außer dem absichtlich unsicheren schließt; der Leser liest genau die geplanten Zeilen (auch über den
    Jahreswechsel ohne Jahreszeile)."""
    con, erw = muster
    for x in erw["plan"]:
        if x.name in kb.FEHLT:
            continue
        e = _extrakt(con, erw["dokumente"][x.name])
        assert (e["urteil"] == "sicher") == x.sicher, x.name
        a = e["auszug"]
        assert (a["von"], a["bis"], a["nummer"], a["konto"]) == (x.von, x.bis, x.nummer, kb.KONTEN[x.konto][0])
        assert [(u["buchungstag"], u["valuta"], D(u["betrag"])) for u in e["konto_umsaetze"]] == \
            [(z.tag, z.valuta, z.betrag) for z in x.zeilen], x.name
        if x.sicher:
            assert D(a["saldo_alt"]) + sum(D(u["betrag"]) for u in e["konto_umsaetze"]) == D(a["saldo_neu"]) == x.neu


def test_erwartung_in_sich_stimmig(muster):
    """Summe der erwarteten Bewegungen plus Saldensprünge und unsichere Auszüge = Unterschied der Salden; der Saldo je Zeile
    läuft lückenlos innerhalb eines Bereichs."""
    con, erw = muster
    for k, konto in erw["konten"].items():
        bew = erw["bewegungen"][k]
        reihe = [x for x in erw["plan"] if x.konto == k and x.name != "e03z"]
        luecke = sum(kb._cent(x.neu - x.alt) for x in reihe if x.name in kb.FEHLT or not x.sicher)
        assert konto["anfang"] + sum(b[2] for b in bew) + luecke == konto["ende"], k
        assert len(bew) == konto["zeilen"]
        spruenge = sum(1 for (_, _, _, s0, _), (_, _, b, s1, _) in zip(bew, bew[1:]) if s1 - b != s0)
        assert spruenge == sum(1 for x in reihe if (x.name in kb.FEHLT or not x.sicher) and x.neu != x.alt), k
    assert erw["konten"]["03"]["bereiche"] == [["2025-01-01", "2025-04-30"], ["2025-06-01", "2026-02-28"], ["2026-04-01", "2026-04-30"]]
    assert [lu["art"] for lu in erw["konten"]["03"]["luecken"]] == ["saldo", "nummer", "unsicher"]
    assert erw["konten"]["03"]["zeilen"] == 17 and erw["konten"]["05"]["zeilen"] == 6
    # Einzahlungen und Auszahlungen der gelesenen Auszüge (ohne fehlende und unsichere) plus Einlieferung
    assert erw["netto"]["eigen"] == {"gesamt": 645000 + 123450, "2025": 625000 + 123450, "2026": 20000}
    for name in erw["gegenparteien"]:
        assert name in json.dumps([z.text for x in erw["plan"] for z in x.zeilen], ensure_ascii=False)


def test_iban_wird_gerechnet():
    i = kb.iban("9999999 05")
    assert i.startswith("DE") and len(i) == 22 and int(i[4:] + "1314" + i[2:4]) % 97 == 1


def test_gross(tmp_path):
    """Großes Muster: 360 Auszüge mit zusammen rund 20.000 Zeilen, alle sicher gelesen."""
    con = m.leer(tmp_path / "depot.sqlite")
    g = kb._gross(con, tmp_path / "belege", kb._lesen)
    assert g["auszuege"] == 360 and g["zeilen"] == 20520
    assert m.zahl(con, "SELECT count(*) FROM dokument WHERE belegart = 'kontoauszug' AND fassung_von IS NULL") == 360
    assert m.zahl(con, "SELECT count(*) FROM extrakt WHERE json_extract(daten, '$.urteil') <> 'sicher'") == 0
    assert m.zahl(con, "SELECT sum(json_array_length(daten, '$.konto_umsaetze')) FROM extrakt") == 20520
    con.close()

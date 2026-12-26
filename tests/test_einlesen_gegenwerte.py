"""Beleg und Buchung nennen verschiedene Werte: Jede Antwort nimmt oder behält genau die genannten, bucht nichts doppelt und hat einen
Rückweg, der nur zurücknimmt, was sie getan hat. Nur erfundene Daten."""
import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, konto, offen, pruefliste
from lotwise.kern import buchen
from tests import test_einlesen_antworten_eigenschaften as E, test_einlesen_muster as m
from tests.test_einlesen_rueckgaengig import WELTEN, _frage, _neu_gelesen, _wirksam


def _fassung(con, tp):
    E._ein(con, tp, m.abrechnung())
    E._ein(con, tp, m.abrechnung(gebuehren=("9.90", "0.61")))


def _abweichung(con, tp):
    (r,) = E._ein(con, tp, m.abrechnung())
    con.execute("UPDATE buchung SET stueck_e6 = stueck_e6 - 1000000, netto_ct = netto_ct - 2500, brutto_ct = brutto_ct - 2500 WHERE id = ?", (r["buchungen"][0],))
    db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))


def _belegt(con, tp):
    """Ein zweiter Beleg eine Woche später fragt nach der Eingabe von Hand; inzwischen hat sie ihren Beleg, und der neue nennt andere Werte."""
    E._hand(con)
    E._ein(con, tp, m.abrechnung(beleg="1000002", datum="2026-03-20", gebuehren=("9.90", "0.61")))
    E._ein(con, tp, m.abrechnung())


FAELLE = [("fassung", _fassung, "fassung_neu", True), ("fassung", _fassung, "fassung_alt", False), ("neu_gelesen", _neu_gelesen, "behalten", False),
          ("luecke", _abweichung, "laut_beleg", True), ("luecke", _abweichung, "behalten", False),
          ("locker", _belegt, "laut_beleg", True), ("locker", _belegt, "behalten", False)]


@pytest.mark.parametrize("unterart, welt, antwort, aendert", FAELLE)
def test_nehmen_oder_behalten_und_zurueck(tmp_path, unterart, welt, antwort, aendert):
    con = m.leer(tmp_path / "x.sqlite")
    welt(con, tmp_path)
    p = _frage(con)
    assert p["unterart"] == unterart
    assert antwort in pruefliste.als_api(con, p)["antworten"]
    vorher, (bid, netto) = _wirksam(con), con.execute("SELECT id, netto_ct FROM buchung").fetchone()
    from lotwise.einlesen import buchen_aus_extrakt as bx
    e = bx.jungster_extrakt(con, p["dokument_id"])[1]
    laut_beleg = round(float(e["vorgaenge"][0]["endbetrag_eur"] if "endbetrag_eur" in e["vorgaenge"][0] else e["vorgaenge"][0]["endbetrag"]) * 100)
    for _ in range(2):                                                      # hin, zurück und noch einmal
        r = antworten.antworten(con, p["id"], antwort)
        annahme.wartende(con, abschnitt="auto")
        db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))
        assert con.execute("SELECT id, netto_ct FROM buchung WHERE aktiv = 1").fetchall()[0][:] == (bid, laut_beleg if aendert else netto)
        assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 1 and laut_beleg != netto
        assert _frage(con) is None and offen.offene_vorgaenge(con) == []
        assert not r["neu"] and bool(r["korrekturen"]) == aendert
        if aendert:
            antworten.rueckgaengig(con, p["id"], r["neu"], r["korrekturen"], r["verbunden"])
        else:
            antworten.wieder_oeffnen(con, [p["id"]])
        annahme.wartende(con, abschnitt="auto")
        db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))
        assert _wirksam(con) == vorher


def test_zurueckgenommene_buchung_zaehlt_mit_den_werten_des_belegs_und_zurueck(tmp_path):
    """Du hast sie geändert und zurückgenommen: Sie zählt wieder, mit der Stückzahl des Belegs. „Rückgängig“ nimmt beides zurück."""
    con = m.leer(tmp_path / "x.sqlite")
    WELTEN["ausser_kraft_und_geaendert"](con, tmp_path)
    p, vorher = _frage(con), _wirksam(con)
    assert "laut_beleg" in pruefliste.als_api(con, p)["antworten"]
    for _ in range(2):
        r = antworten.antworten(con, p["id"], "laut_beleg")
        annahme.wartende(con, abschnitt="auto")
        assert con.execute("SELECT stueck_e6, aktiv FROM buchung").fetchall()[0][:] == (60 * 10**6, 1)
        assert _frage(con) is None and offen.offene_vorgaenge(con) == []
        antworten.rueckgaengig(con, p["id"], r["neu"], r["korrekturen"], r["verbunden"])
        annahme.wartende(con, abschnitt="auto")
        assert con.execute("SELECT stueck_e6, aktiv FROM buchung").fetchall()[0][:] == (59 * 10**6, 0) and _wirksam(con) == vorher


def test_nur_was_eindeutig_ist_steht_zur_wahl(tmp_path):
    """Andere Stückzahl gibt es als neue Fassung; ein anderes Papier unter derselben Nummer ist ein anderer Beleg."""
    con = m.leer(tmp_path / "x.sqlite")
    E._ein(con, tmp_path, m.abrechnung())
    E._ein(con, tmp_path, m.abrechnung(isin=m.ISIN["kran"]) if "kran" in m.ISIN else m.abrechnung(isin=[i for i in m.ISIN.values() if i != m.ISIN["nord"]][0]))
    p = _frage(con)
    assert p["unterart"] == "fassung" and not {"fassung_neu", "fassung_alt"} & set(pruefliste.als_api(con, p)["antworten"])
    with pytest.raises(buchen.Regelverstoss):
        antworten.antworten(con, p["id"], "fassung_neu")


def test_behalten_zurueck_loest_nur_die_eigene_zeile(tmp_path):
    """Zwei Zeilen desselben Auszugs gehören zu derselben Buchung. Wird eine wieder zur Frage, bleibt die andere verbunden."""
    from lotwise.einlesen import gegenwerte
    con = m.leer(tmp_path / "x.sqlite")
    (r,) = E._ein(con, tmp_path, m.abrechnung())
    E._ein(con, tmp_path, m.kontoauszug([m.umsatz("2026-05-04", "-1.00", "entgelt")], von="2026-05-01", bis="2026-05-31"))
    bid, dok = r["buchungen"][0], con.execute("SELECT max(id) FROM dokument").fetchone()[0]
    for pos in (1, 2):
        con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) VALUES (?, ?, ?, 'bestaetigung')", (bid, dok, pos))
    pid = con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, dokument_id, text, status, loesung, daten) VALUES
                         ('doppelt_verdacht', 'kandidat', 'doppelt_verdacht:x', ?, 'x', 'erledigt', 'behalten', json_object('position', 2, 'behalten', ?))""", (dok, bid)).lastrowid
    con.commit()
    db.schreibe(con, lambda c: gegenwerte.zurueck(c, pruefliste.zeile(c, pid)))
    assert [x[0] for x in con.execute("SELECT position FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'bestaetigung' AND position IN (1, 2)", (dok,))] == [1]

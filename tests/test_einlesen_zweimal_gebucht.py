"""Belege, die nach „Rückgängig“ ein zweites Mal gebucht sind: Die Neuprüfung nach dem Update fragt danach, ändert aber
nichts von selbst. Gewollte Mehrfachverbindungen und gleiche Käufe bleiben ohne Frage. Nur erfundene Daten."""
import pytest

from lotwise.einlesen import annahme, antworten, depots, nachpruefung, offen, pruefliste, zweimal
from lotwise.kern import buchen
from tests import test_einlesen_antworten_eigenschaften as E, test_einlesen_muster as m, test_einlesen_rueckgaengig as R

ANTWORT = {"ausser_kraft": "so_buchen", "ausser_kraft_und_geaendert": "so_buchen", "neu_gelesen": "beleg_stimmt"}


def vom_beleg_loesen(con, dok):
    """Den Beleg von seiner Buchung lösen, wie es in Beständen bis Regelfassung 23 vorkommt: Der Nachlauf hält ihn für ungebucht und bucht ihn neu."""
    con.execute("DELETE FROM beleg_bezug WHERE dokument_id = ? AND position IS NULL", (dok,))
    con.execute("UPDATE dokument SET zustand = 'pruefung' WHERE id = ?", (dok,))
    con.commit()
    annahme.wartende(con)


def _betroffen(tp, welt, noch_einmal=True):
    con = m.leer(tp / f"{welt}.sqlite")
    R.WELTEN[welt](con, tp)
    p = R._frage(con)
    r = antworten.antworten(con, p["id"], ANTWORT[welt])
    antworten.rueckgaengig(con, p["id"], r["neu"], r["korrekturen"], r["verbunden"])
    vom_beleg_loesen(con, p["dokument_id"])
    if welt == "neu_gelesen" and noch_einmal:                # hier entstand die zweite Buchung mit der nächsten Antwort
        c0 = zweimal._wieder_verbinden
        zweimal._wieder_verbinden = lambda c, p: None
        try:
            antworten.antworten(con, p["id"], ANTWORT[welt])
        finally:
            zweimal._wieder_verbinden = c0
    return con


def _pruefen(con):
    con.execute("UPDATE einstellung SET wert = '23' WHERE schluessel = 'regeln_fassung'")
    con.commit()
    nachpruefung.lauf(con)
    annahme.wartende(con)


def _fragen(con):
    return [dict(r) for r in con.execute("SELECT * FROM pruefpunkt WHERE unterart = 'zweimal_gebucht' AND status = 'offen' ORDER BY id")]


def _aktiv(con):
    return [tuple(r) for r in con.execute("SELECT id, aktiv FROM buchung ORDER BY id")]


@pytest.mark.parametrize("welt, aktiv, alte_zaehlt", [("ausser_kraft", [(1, 0), (2, 1)], False),
                                                      ("ausser_kraft_und_geaendert", [(1, 0), (2, 1)], False), ("neu_gelesen", [(1, 1), (2, 1)], True)])
def test_neupruefung_fragt_und_aendert_nichts(tmp_path, welt, aktiv, alte_zaehlt):
    con = _betroffen(tmp_path, welt)
    assert _aktiv(con) == aktiv
    vorher = [tuple(r) for r in con.execute("SELECT * FROM buchung")]
    _pruefen(con)
    (f,) = _fragen(con)
    d = pruefliste.als_api(con, f)
    assert (d["art"], d["dokument_id"], d["buchung_id"], d["antworten"]) == ("doppelt_verdacht", 1, 2, ["ausser_kraft", "erledigt"])
    assert d["daten"] == {"buchungen": [1, 2], "beide": alte_zaehlt}
    assert [tuple(r) for r in con.execute("SELECT * FROM buchung")] == vorher
    assert nachpruefung.ergebnis(con)["fragen_neu"] == 1
    _pruefen(con)                                            # wiederholbar
    assert [x["id"] for x in _fragen(con)] == [f["id"]]


@pytest.mark.parametrize("welt", sorted(ANTWORT))
def test_zuruecknehmen_und_rueckgaengig(tmp_path, welt):
    con = _betroffen(tmp_path, welt)
    _pruefen(con)
    vorher, (f,) = R._wirksam(con), _fragen(con)
    for _ in range(2):                                       # auch nach „Rückgängig“ geht dieselbe Antwort noch einmal
        r = antworten.antworten(con, f["id"], "ausser_kraft")
        annahme.wartende(con)
        assert _aktiv(con) == [(1, 1 if welt == "neu_gelesen" else 0), (2, 0)] and _fragen(con) == []
        # zählten beide, hängt der Beleg wieder an der alten
        assert con.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = 1").fetchall()[0][0] == (1 if welt == "neu_gelesen" else 2)
        offene = [x[0] for x in con.execute("SELECT unterart FROM pruefpunkt WHERE status = 'offen'")]
        # dann ist nichts offen; sonst gilt der Stand von damals: außer Kraft, Frage offen
        assert offene == ([] if welt == "neu_gelesen" else ["luecke"])
        antworten.rueckgaengig(con, f["id"], r["neu"], r["korrekturen"], r["verbunden"])
        annahme.wartende(con)
        assert R._wirksam(con) == vorher


def test_kontozeile_geht_zur_bleibenden_buchung(tmp_path):
    con = _betroffen(tmp_path, "neu_gelesen")
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    E._ein(con, tmp_path, m.kontoauszug([m.umsatz("2026-03-13", "-1030.51", "kauf", isin=m.ISIN["nord"], stueck="40", belegnummer="1000001")], von="2026-03-01", bis="2026-03-31"))
    _pruefen(con)
    (f,) = _fragen(con)
    assert con.execute("SELECT buchung_id FROM beleg_bezug WHERE position IS NOT NULL").fetchone()[0] == 2
    r = antworten.antworten(con, f["id"], "ausser_kraft")
    annahme.wartende(con)
    assert [tuple(r) for r in con.execute("SELECT b.id, b.aktiv FROM beleg_bezug z JOIN buchung b ON b.id = z.buchung_id WHERE z.position IS NOT NULL")] == [(1, 1)]
    assert offen.offene_vorgaenge(con) == [] and not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()
    antworten.rueckgaengig(con, f["id"], r["neu"], r["korrekturen"], r["verbunden"])
    annahme.wartende(con)
    assert [x["id"] for x in _fragen(con)] == [f["id"]] and offen.offene_vorgaenge(con) == [] and _aktiv(con) == [(1, 1), (2, 1)]


def test_beide_behalten_ist_endgueltig_und_laesst_sich_wieder_oeffnen(tmp_path):
    con = _betroffen(tmp_path, "neu_gelesen")
    _pruefen(con)
    vorher, (f,) = R._wirksam(con), _fragen(con)
    antworten.antworten(con, f["id"], "erledigt")
    _pruefen(con)
    assert _fragen(con) == [] and _aktiv(con) == [(1, 1), (2, 1)]
    antworten.wieder_oeffnen(con, [f["id"]])
    annahme.wartende(con)
    assert R._wirksam(con) == vorher


def test_frage_folgt_dem_was_du_an_den_buchungen_tust(tmp_path):
    con = _betroffen(tmp_path, "ausser_kraft")
    _pruefen(con)
    zuletzt = con.execute("SELECT max(id) FROM korrektur WHERE buchung_id = 1 AND feld = 'aktiv'").fetchone()[0]
    (k,) = buchen.ruecknehmen(con, zuletzt, "zählt doch")
    assert pruefliste.als_api(con, _fragen(con)[0])["daten"]["beide"] is True            # jetzt zählen beide
    buchen.ruecknehmen(con, k)
    assert pruefliste.als_api(con, _fragen(con)[0])["daten"]["beide"] is False
    buchen.ausser_kraft(con, 2, "von Hand")                                              # selbst behoben: die Frage ist weg
    assert _fragen(con) == []


def test_steht_die_zweite_buchung_noch_bevor_entsteht_sie_nicht_mehr(tmp_path):
    """Vor dem Update „Rückgängig“ gewählt, die Frage ist noch offen und der Beleg gelöst: Die nächste Antwort bucht nichts Zweites."""
    con = _betroffen(tmp_path, "neu_gelesen", noch_einmal=False)
    assert con.execute("SELECT count(*) FROM beleg_bezug").fetchone()[0] == 0
    _pruefen(con)
    p = R._frage(con)
    antworten.antworten(con, p["id"], "beleg_stimmt")
    annahme.wartende(con)
    assert _aktiv(con) == [(1, 1)] and con.execute("SELECT buchung_id, rolle FROM beleg_bezug").fetchone()[:] == (1, "haupt")
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0] == 0


@pytest.mark.parametrize("welt", sorted(R.WELTEN))
@pytest.mark.usefixtures("nur_fragen")
def test_kein_fehlalarm_je_frageart(tmp_path, welt):
    """Jede Frage mit jeder Antwort, beantwortet, zurückgenommen und noch einmal beantwortet: nie eine solche Frage."""
    con = m.leer(tmp_path / "x.sqlite")
    w = R.WELTEN[welt](con, tmp_path)
    annahme.wartende(con)
    p = R._frage(con)
    for i, antwort in enumerate(pruefliste.antworten_zu(p["art"], p["unterart"])):
        con = m.leer(tmp_path / f"{i}.sqlite")
        (tmp_path / str(i)).mkdir()
        w = R.WELTEN[welt](con, tmp_path / str(i))
        annahme.wartende(con)
        p = R._frage(con)
        for _ in range(2):
            try:
                r = antworten.antworten(con, p["id"], antwort, R.WERTE.get(antwort) or E._werte(antwort, w, con))
            except (buchen.Regelverstoss, buchen.Konflikt, buchen.Ungueltig):
                break
            assert zweimal.erkennen(con) == [], antwort
            if not (r["neu"] or r["korrekturen"]):
                break
            antworten.rueckgaengig(con, p["id"], r["neu"], r["korrekturen"], r["verbunden"])
            annahme.wartende(con)
            assert zweimal.erkennen(con) == [], antwort


def test_gewollte_mehrfache_ohne_frage(tmp_path):
    con = m.leer(tmp_path / "x.sqlite")
    for beleg in ("7000001", "7000002"):                     # zwei gleiche Käufe, jeder mit eigenem Beleg
        E._ein(con, tmp_path, m.abrechnung(beleg=beleg))
    E._ein(con, tmp_path, m.abrechnung(stueck="60", kurs="25.50", datum="2026-04-14", zusammenfassung=True, ordernummer="779",
                                       teile=[("7000095", "20", "510.00"), ("7000096", "40", "1020.00")]))
    for (bid,) in con.execute("SELECT id FROM buchung").fetchall():       # geändert und zurückgenommen, wie es auch der Fehler hinterließ
        buchen.ruecknehmen(con, buchen.korrigieren(con, bid, {"notiz": "x"}, "Test")[0], "Test")
    assert con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1").fetchone()[0] >= 3
    _pruefen(con)
    assert zweimal.erkennen(con) == [] and _fragen(con) == []

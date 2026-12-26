"""Neu lesen: neue Extrakt-Zeile; geänderte Buchungsfelder werden Prüfpunkt, nie stilles Umbuchen."""
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten
from lotwise.kern import buchen
from tests import test_einlesen_muster as m


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    yield c
    c.close()


def _mit(e):
    return lambda daten: {**m.lesen(daten), "extrakt": e}


def _hoch(con, tmp_path, e):
    return annahme.einreichen(con, [("a.pdf", m.datei(e))], tmp_path / "b", lesen=m.lesen)["dateien"][0]


def test_unveraendert_aendert_nichts(con, tmp_path):
    r = _hoch(con, tmp_path, m.abrechnung())
    stand = db.datenstand(con)
    aus = annahme.neu_lesen(con, r["dokument_id"], tmp_path / "b", lesen=m.lesen)
    assert aus["geaendert"] is False and aus["extrakt_id"] is None and db.datenstand(con) == stand
    assert m.zahl(con, "SELECT count(*) FROM extrakt") == 1


def test_neue_leserversion_gleiche_werte(con, tmp_path):
    r = _hoch(con, tmp_path, m.abrechnung())
    neu = {**m.abrechnung(), "leser_version": "2027.1.1"}
    aus = annahme.neu_lesen(con, r["dokument_id"], tmp_path / "b", lesen=_mit(neu))
    assert aus["geaendert"] and aus["pruefpunkte"] == [] and m.zahl(con, "SELECT count(*) FROM extrakt") == 2


def test_geaenderte_buchungsfelder_werden_pruefpunkt(con, tmp_path):
    r = _hoch(con, tmp_path, m.abrechnung())
    bid = r["buchungen"][0]
    aus = annahme.neu_lesen(con, r["dokument_id"], tmp_path / "b", lesen=_mit(m.abrechnung(gebuehren=("9.90", "0.61"))))
    assert len(aus["pruefpunkte"]) == 1 and buchen.als_api(con, bid)["netto"] == 1029.9      # nicht still umgebucht
    p = dict(con.execute("SELECT * FROM pruefpunkt WHERE id = ?", (aus["pruefpunkte"][0],)).fetchone())
    assert (p["art"], p["unterart"], p["buchung_id"]) == ("rechenprobe", "neu_gelesen", bid)
    assert {"feld": "netto", "alt": 1029.9, "neu": 1030.51} in json.loads(p["daten"])["aenderungen"]
    antworten.antworten(con, p["id"], "beleg_stimmt")
    assert buchen.als_api(con, bid)["netto"] == 1030.51 and m.zahl(con, "SELECT count(*) FROM buchung") == 1


@pytest.mark.parametrize("mit", [{}, {"depot": "eigen"}, {"depot": "eigen", "art": "kauf"}])
def test_eigene_werte_zu_einem_neu_gelesenen_beleg(con, tmp_path, mit):
    """Das Formular schickt die ganze Buchung: Art und Depot stehen fest, unverändert mitgeschickt halten sie nichts auf."""
    r = _hoch(con, tmp_path, m.abrechnung())
    bid = r["buchungen"][0]
    aus = annahme.neu_lesen(con, r["dokument_id"], tmp_path / "b", lesen=_mit(m.abrechnung(gebuehren=("9.90", "0.61"))))
    vorher = buchen.als_api(con, bid)
    antworten.antworten(con, aus["pruefpunkte"][0], "korrigieren", {"buchung": {"isin": vorher["isin"], "datum": vorher["datum"], "netto": 1031.0, **mit}})
    nachher = buchen.als_api(con, bid)
    assert (nachher["netto"], nachher["art"], nachher["depot"]) == (1031.0, vorher["art"], vorher["depot"])
    assert m.zahl(con, "SELECT count(*) FROM pruefpunkt WHERE status = 'offen'") == 0


@pytest.mark.parametrize("feld, wert", [("depot", "gibt-es-nicht"), ("art", "verkauf")])
def test_art_und_depot_einer_vorhandenen_buchung_stehen_fest(con, tmp_path, feld, wert):
    r = _hoch(con, tmp_path, m.abrechnung())
    aus = annahme.neu_lesen(con, r["dokument_id"], tmp_path / "b", lesen=_mit(m.abrechnung(gebuehren=("9.90", "0.61"))))
    with pytest.raises(buchen.Regelverstoss) as e:
        antworten.antworten(con, aus["pruefpunkte"][0], "korrigieren", {"buchung": {"netto": 1031.0, feld: wert}})
    assert list(e.value.felder) == [feld]
    assert buchen.als_api(con, r["buchungen"][0])["netto"] == 1029.9


def test_wartender_beleg_wird_mit_neuem_leser_gebucht(con, tmp_path):
    r = _hoch(con, tmp_path, m.abrechnung(urteil="pruefen", gruende=["unbekannte Zeile: Neue Gebühr"]))
    assert r["ergebnis"] == "pruefliste"
    aus = annahme.neu_lesen(con, r["dokument_id"], tmp_path / "b", lesen=_mit(m.abrechnung()))
    assert len(aus["buchungen"]) == 1 and m.zahl(con, "SELECT zustand FROM dokument") == "gebucht"
    assert m.zahl(con, "SELECT count(*) FROM pruefpunkt WHERE status = 'offen'") == 0


def _auszug_neu(con, tmp_path, alt, neu):
    from lotwise.einlesen import depots
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    dok = _hoch(con, tmp_path, m.kontoauszug(alt))["dokument_id"]
    return dok, annahme.neu_lesen(con, dok, tmp_path / "b", lesen=_mit(m.kontoauszug(neu)))


def _gebuehren(con):
    return sorted(r[0] for r in con.execute("SELECT netto_ct FROM buchung WHERE art = 'gebuehr' AND aktiv = 1"))


def _entgelt(tag="2026-03-05", betrag="-50.00", text=None):
    u = m.umsatz(tag, betrag, "depotentgelt")
    if text:
        u["text"] = text
    return u


def test_auszug_mit_anderem_text_bucht_nicht_doppelt(con, tmp_path):
    """Erst Schlüssel, dann eins zu eins über Tag, Valuta, Betrag und Währung."""
    _auszug_neu(con, tmp_path, [_entgelt(), _entgelt("2026-03-07", "-12.00")],
                [_entgelt(text="Depotentgelt Q1 neu gelesen"), _entgelt("2026-03-07", "-12.00", text="anders")])
    assert _gebuehren(con) == [-5000, -1200]
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()
    from lotwise.einlesen import offen
    assert offen.offene_vorgaenge(con) == []


@pytest.mark.parametrize("antwort, soll", [("ist_derselbe", [-5000, -5000]), ("ist_neu", [-5000, -5000, -5000])])
def test_mehrdeutig_fragt_derselbe_oder_neu(con, tmp_path, antwort, soll):
    dok, _ = _auszug_neu(con, tmp_path, [_entgelt(), _entgelt()], [_entgelt(text="neu a"), _entgelt(text="neu b")])
    assert _gebuehren(con) == [-5000, -5000]
    fragen = [r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'derselbe_umsatz'")]
    assert len(fragen) == 2
    from lotwise.einlesen import offen, pruefliste
    assert pruefliste.als_api(con, pruefliste.zeile(con, fragen[0]))["antworten"] == ["ist_derselbe", "ist_neu"]
    assert offen.offene_vorgaenge(con) == []
    antworten.antworten(con, fragen[0], antwort, {"position_alt": -1} if antwort == "ist_derselbe" else None)
    antworten.antworten(con, fragen[1], "ist_derselbe", {"position_alt": -2})
    assert _gebuehren(con) == soll
    assert offen.offene_vorgaenge(con) == []


@pytest.mark.parametrize("erst", ["ist_derselbe", "ist_neu"])
def test_uebrig_gebliebener_alter_umsatz_hat_immer_eine_frage(con, tmp_path, erst):
    """Bleibt ein alter Umsatz übrig, gibt es immer `neu_gelesen` mit einer Antwort, die ihn außer
    Kraft setzt."""
    from lotwise.einlesen import offen, pruefliste
    _auszug_neu(con, tmp_path, [_entgelt(text="a"), _entgelt(text="b")], [_entgelt(text="a2")])
    weg = {json.loads(r[1])["position_alt"]: r[0] for r in con.execute(
        "SELECT id, daten FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neu_gelesen'")}
    assert sorted(weg) == [1, 2]
    assert pruefliste.als_api(con, pruefliste.zeile(con, weg[1]))["antworten"] == ["faellt_weg", "bleibt"]
    frage = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'derselbe_umsatz'").fetchone()[0]
    antworten.antworten(con, frage, erst, {"position_alt": -1} if erst == "ist_derselbe" else None)
    offen_weg = [p for p, i in weg.items() if m.zahl(con, "SELECT status FROM pruefpunkt WHERE id = ?", i) == "offen"]
    assert offen_weg == ([2] if erst == "ist_derselbe" else [1, 2])
    for p in offen_weg:
        antworten.antworten(con, weg[p], "faellt_weg")
    assert _gebuehren(con) == [-5000]
    assert offen.offene_vorgaenge(con) == [] and not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()


def test_alter_umsatz_nur_einmal_verwendbar(con, tmp_path):
    """Fällt ein alter Umsatz weg, kann er nicht danach noch „derselbe“ sein (und umgekehrt): 409."""
    from lotwise.kern.buchen import Konflikt, Regelverstoss
    _auszug_neu(con, tmp_path, [_entgelt(text="a"), _entgelt(text="b")], [_entgelt(text="a2"), _entgelt(text="b2")])
    weg = {json.loads(r[1])["position_alt"]: r[0] for r in con.execute(
        "SELECT id, daten FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neu_gelesen'")}
    du = [r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'derselbe_umsatz' ORDER BY id")]
    antworten.antworten(con, weg[1], "faellt_weg")
    with pytest.raises(Konflikt) as f:
        antworten.antworten(con, du[0], "ist_derselbe", {"position_alt": -1})
    assert f.value.grund == "schon_verwendet"
    antworten.antworten(con, du[0], "ist_derselbe", {"position_alt": -2})
    with pytest.raises((Konflikt, Regelverstoss)):          # -2 ist vergeben (aus den Kandidaten genommen)
        antworten.antworten(con, du[1], "ist_derselbe", {"position_alt": -2})
    antworten.antworten(con, du[1], "ist_neu")
    assert _gebuehren(con) == [-5000, -5000]


def _neuer_leser(daten):
    g = m.lesen(daten)
    return {**g, "extrakt": {**g["extrakt"], "urteil": "sicher", "gruende": [], "leser_version": "neu"}}


def test_gesammelt_neu_lesen_nach_grund(con, tmp_path):
    """Nach einer neuen Leserversion: Dokumente mit einem bestimmten Grund gesammelt neu lesen; offene Fragen schließen sich,
    Antworten des Nutzers bleiben (ein vom Nutzer ignoriertes Dokument bleibt ignoriert)."""
    alt = [m.abrechnung(beleg=str(10 + i), urteil="pruefen", gruende=["unsichtbarer Text"]) for i in range(3)]
    for e in alt:
        _hoch(con, tmp_path, e)
    ign = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' ORDER BY id").fetchall()[-1][0]
    antworten.antworten(con, ign, "ignorieren")
    assert annahme.nach_grund(con, "unsichtbarer Text") == [1, 2]
    aus = annahme.gesammelt_neu_lesen(con, tmp_path / "b", "unsichtbarer Text", probe=True)
    assert aus == {"dokumente": 2, "geaendert": 0, "fehler": 0} and m.zahl(con, "SELECT count(*) FROM buchung") == 0
    aus = annahme.gesammelt_neu_lesen(con, tmp_path / "b", "unsichtbarer Text",
                                      lesen=_neuer_leser)
    assert aus["dokumente"] == 2 and aus["fehler"] == 0
    assert m.zahl(con, "SELECT count(*) FROM buchung WHERE aktiv = 1") == 2
    assert m.zahl(con, "SELECT zustand FROM dokument WHERE id = 3") == "ignoriert"
    assert m.zahl(con, "SELECT count(*) FROM pruefpunkt WHERE status = 'offen' AND dokument_id IN (1, 2) AND art = 'unbekanntes_layout'") == 0


def test_befehl_neu_lesen(tmp_path):
    import io
    from tests.muster import depot as muster
    (tmp_path / "nutzer" / "1").mkdir(parents=True)
    c = muster.leere_db(tmp_path / "nutzer" / "1" / "depot.sqlite")
    c.close()
    out = io.StringIO()
    assert annahme.befehl(["--grund", "unsichtbarer Text", "--probe"], env={"LOTWISE_PFAD": str(tmp_path)}, ausgabe=out) == 0
    assert out.getvalue().strip() == "konto 1: 0 Dokumente"
    assert annahme.befehl([], env={"LOTWISE_PFAD": str(tmp_path)}, ausgabe=io.StringIO()) == 2

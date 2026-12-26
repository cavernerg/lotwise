"""Ändert sich die Zuordnung einer Nummer, geht nichts still verloren, was der Nutzer zu ihren Belegen entschieden hat: Zurückgenommenes bleibt
zurückgenommen, Beantwortetes steht wieder als Frage da, und Lotwise macht eine eigene Zuordnung dann nicht von selbst wieder zur Frage. Nur erfundene Daten."""
import json

import pytest

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, antworten, datei_gesamt, depots, offen, selbst_zuordnen, von_hand, zuordnung
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.test_einlesen_selbst import KONTO, auszug, ein, kauf, zeile
from tests.test_kontozeile_zuordnung import N, aendern, bild, neu, ruhig  # noqa: F401

EINS, ZWEI = depots.nummer(m.voll("01")), depots.nummer(m.voll("02"))


def offene(con):
    return [dict(r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' ORDER BY id")]


def antworte(con, unterart, antwort, werte=None):
    (p,) = [x for x in offene(con) if x["unterart"] == unterart]
    antworten.antworten(con, p["id"], antwort, werte)
    return p["id"]


def wieder(con, nummer, art, ziel):
    """Freigeben oder ignorieren, dann zuordnen."""
    def machen(zwischen):
        aendern(con, zwischen, nummer, art)
        ruhig(con)
        if zwischen is None:
            aendern(con, ziel, nummer, art)
        else:
            antworte(con, "neues_" + art, "depot_zu", {"depot": ziel})
    return machen


WEGE = pytest.mark.parametrize("zwischen", [zuordnung.FREI, None], ids=["frei", "ignoriert"])


@WEGE
@pytest.mark.parametrize("ziel", ["eigen", "zwei"])
@pytest.mark.parametrize("was", ["kauf", "verkauf", "dividende"])
def test_zurueckgenommene_buchung_gilt_nicht_von_selbst_wieder(neu, tmp_path, zwischen, ziel, was):  # noqa: F811
    con = neu("a", "eigen")
    ein(con, kauf(), m.abrechnung(art="verkauf", isin=m.ISIN["kran"], datum="2026-04-14", stueck="7", kurs="4.60", beleg="7400509"),
        m.ertrag(depot="01", isin=m.ISIN["kran"], stueck="60", zahltag="2026-05-21"), kauf(beleg="7400503", stueck="4", datum="2026-02-10"))
    bid = con.execute("SELECT max(id) FROM buchung WHERE art = ?", (was,)).fetchone()[0]
    buchen.ausser_kraft(con, bid, "doppelt erfasst")
    vorher = bild(con)
    wieder(con, EINS, "depot", ziel)(zwischen)
    danach = ruhig(con)
    assert [x[1:] for x in danach["buchungen"]] == [x[1:] for x in vorher["buchungen"]] and {x[0] for x in danach["buchungen"]} == {ziel}
    assert danach["offen"] == [] and offen.offene_vorgaenge(con) == []
    # im neuen Depot steht sie zurückgenommen im Verlauf, mit dem Grund von damals, und lässt sich wieder in Kraft setzen
    (k, grund) = con.execute("""SELECT k.id, k.grund FROM korrektur k JOIN buchung b ON b.id = k.buchung_id AND b.art = ? AND b.depot_id = ? AND b.aktiv = 0
                                JOIN beleg_bezug z ON z.buchung_id = b.id WHERE k.feld = 'aktiv'""", (was, ziel)).fetchone()
    assert grund == "doppelt erfasst"
    buchen.ruecknehmen(con, k, "doch richtig")
    assert len(ruhig(con)["buchungen"]) == len(vorher["buchungen"]) + 1


def test_dazwischen_ein_export(neu, tmp_path):  # noqa: F811
    con = neu("a", "eigen")
    ein(con, kauf(), kauf(beleg="7400503", stueck="4", datum="2026-02-10"))
    buchen.ausser_kraft(con, con.execute("SELECT max(id) FROM buchung").fetchone()[0], "doppelt erfasst")
    aendern(con, zuordnung.FREI, EINS, "depot")
    ziel = db.oeffnen(tmp_path / "ziel.sqlite")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    antworte(ziel, "neues_depot", "depot_zu", {"depot": "eigen"})
    assert len(bild(ziel)["buchungen"]) == 1
    ziel.close()


@WEGE
def test_beantwortete_zeile_steht_wieder_als_frage_da(neu, zwischen):  # noqa: F811
    """Die Bezugszeile war mit „wie vorgeschlagen“ gebucht."""
    con = neu("a", "eigen")
    ein(con, kauf(), auszug(zeile("bezug", "-31.20", stueck="8")))
    vorschlag = [p for p in offene(con) if p["unterart"] == "konto"][0]["daten"]
    pid = antworte(con, "konto", "wie_vorschlag", {"buchung": {"art": "kauf", "isin": m.ISIN["kran"], "datum": "2026-03-17", "stueck": "8", "netto": "31.20"}})
    vorher = bild(con)
    assert len(vorher["buchungen"]) == 2 and vorher["offen"] == []
    wieder(con, N, "konto", "eigen")(zwischen)
    (p,) = offene(con)
    assert (p["id"], p["unterart"]) == (pid, "konto") and json.loads(p["daten"])["vorschlag"] == json.loads(vorschlag)["vorschlag"]
    assert "Antwort" in json.loads(p["daten"])["wieder_offen"]["grund"]
    antworte(con, "konto", "wie_vorschlag", {"buchung": {"art": "kauf", "isin": m.ISIN["kran"], "datum": "2026-03-17", "stueck": "8", "netto": "31.20"}})
    assert ruhig(con) == vorher


@WEGE
@pytest.mark.parametrize("danach_zurueck", [False, True])
def test_von_hand_gebuchte_steuerzeile_bucht_lotwise_danach_nicht_selbst(neu, monkeypatch, zwischen, danach_zurueck):  # noqa: F811
    from lotwise.einlesen import selbst
    con = neu("a", "eigen")
    with monkeypatch.context() as mp:
        mp.setattr(selbst, "ARTEN", {"keine": "keine"})
        ein(con, kauf(), auszug(zeile("steuer", "-5.35")))
        antworte(con, "konto", "wie_vorschlag")
    if danach_zurueck:
        buchen.ausser_kraft(con, con.execute("SELECT max(id) FROM buchung").fetchone()[0], "stimmt nicht")
    wieder(con, N, "konto", "eigen")(zwischen)
    assert [x[1] for x in ruhig(con)["buchungen"]] == ["kauf"] and [p["unterart"] for p in offene(con)] == ["konto"]
    antworte(con, "konto", "wie_vorschlag")
    assert [x[1] for x in ruhig(con)["buchungen"]] == ["kauf", "steuer"] and offene(con) == []


@WEGE
def test_ignorierte_zeile_bleibt_ignoriert(neu, zwischen):  # noqa: F811
    con = neu("a", "eigen")
    ein(con, kauf(), auszug(zeile("bezug", "-31.20", stueck="8")))
    antworte(con, "konto", "ignorieren")
    vorher = bild(con)
    wieder(con, N, "konto", "eigen")(zwischen)
    assert ruhig(con) == vorher


@WEGE
def test_verworfener_verdacht_wird_wieder_gefragt(neu, zwischen):  # noqa: F811
    """„Weiterer Vorgang“ zu einem Beleg, der einer Buchung von Hand gleicht."""
    con = neu("a", "eigen")
    buchen.anlegen(con, {"art": "kauf", "depot": "eigen", "isin": m.ISIN["kran"], "datum": "2026-02-03", "stueck": 60, "netto": 281})
    ein(con, kauf())
    (p,) = offene(con)
    assert p["art"] == "doppelt_verdacht"
    antworten.antworten(con, p["id"], "weiterer")
    vorher = bild(con)
    assert len(vorher["buchungen"]) == 2
    wieder(con, EINS, "depot", "eigen")(zwischen)
    assert [x["id"] for x in offene(con)] == [p["id"]]
    antworten.antworten(con, p["id"], "weiterer")
    assert ruhig(con) == vorher


@pytest.mark.parametrize("was", ["antwort", "korrektur", "ruecknahme", "nichts"])
def test_eigene_zuordnung_bleibt_wenn_der_nutzer_darauf_aufgebaut_hat(neu, was):  # noqa: F811
    """Ein späterer Beleg nennt zu dem Konto ein anderes, neues Depot."""
    con = neu("a", zwei=False)
    ein(con, kauf(konto=KONTO), auszug(zeile("bezug", "-31.20", stueck="8"), zeile("steuer", "-5.35")))
    assert bild(con)["konten"] == "eigen"
    if was == "antwort":
        antworte(con, "konto", "wie_vorschlag", {"buchung": {"art": "kauf", "isin": m.ISIN["kran"], "datum": "2026-03-17", "stueck": "8", "netto": "31.20"}})
    steuer = con.execute("SELECT id FROM buchung WHERE art = 'steuer'").fetchone()[0]
    if was == "korrektur":
        buchen.korrigieren(con, steuer, {"notiz": "geprüft"})
    if was == "ruecknahme":
        buchen.ausser_kraft(con, steuer, "stimmt nicht")
    vorher = bild(con)
    ein(con, kauf(depot="02", beleg="7400503", stueck="9", konto=KONTO))
    danach = ruhig(con)
    if was == "nichts":
        assert danach["konten"] == "frei"
        return
    assert danach["konten"] == "eigen" and danach["buchungen"] == vorher["buchungen"]
    assert {x[1] for x in danach["offen"]} - {x[1] for x in vorher["offen"]} == {"neues_depot"}
    assert selbst_zuordnen._widerlegt(con) == []
    annahme.wartende(con)


def test_geloeschter_beleg_hinterlaesst_nichts(neu, tmp_path):  # noqa: F811
    """Ein anderer Beleg bekäme sonst die Nummer des gelöschten und stünde zurückgenommen da."""
    con = neu("a", "eigen")
    ein(con, kauf())
    buchen.ausser_kraft(con, 1, "doppelt erfasst")
    aendern(con, zuordnung.FREI, EINS, "depot")
    assert db.einstellung(con, von_hand.ZURUECKGENOMMEN, None) == {"1:0": 1}
    annahme.loeschen(con, 1, tmp_path)
    assert db.einstellung(con, von_hand.ZURUECKGENOMMEN, None) is None


def test_antwort_zu_einer_zeile_laesst_die_anderen_zurueckgenommen(neu):  # noqa: F811
    con = neu("a", "eigen")
    ein(con, kauf(), auszug(zeile("bezug", "-31.20", stueck="8"), m.umsatz("2026-03-28", "-12.34", "depotentgelt", depot="01")))
    entgelt = con.execute("SELECT id FROM buchung WHERE art = 'gebuehr'").fetchone()[0]
    buchen.ausser_kraft(con, entgelt, "stimmt nicht")
    aendern(con, zuordnung.FREI, N, "konto")
    vorher = db.einstellung(con, von_hand.ZURUECKGENOMMEN, None)
    assert len(vorher) == 1
    von_hand.vergessen(con, 2, 0)
    assert db.einstellung(con, von_hand.ZURUECKGENOMMEN, None) == vorher
    con.commit()
    antworte(con, "neues_konto", "depot_zu", {"depot": "eigen"})
    assert [x[1] for x in ruhig(con)["buchungen"]] == ["kauf"]

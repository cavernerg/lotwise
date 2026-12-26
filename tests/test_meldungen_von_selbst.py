"""Tut Lotwise außerhalb eines Uploads etwas von selbst, steht das immer als eine gebündelte Meldung in der App, gleich welche Regeln es gibt;
nach außen geht sie nur nach einer Regel. Was beim Hochladen geschieht, sagt dessen Ergebnis. Nur erfundene Daten."""
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, depots, papier_selbst, selbst
from lotwise.kurse import quellen
from lotwise.meldungen import db as mdb
from lotwise.web import nachlauf
from tests import test_einlesen_muster as m
from tests.test_kurse_quellen import chart
from tests.test_meldungen_einleseweg import NORD, _hochladen, _kauf, _minuten, lage  # noqa: F401

KONTO = "9999999 03"
TEXT = "Von selbst: 1 Papier, 1 Buchung aus Kontoauszügen."


def _belege():
    z = m.umsatz("2026-05-19", "-6.45", "kapitaltransaktion", isin=NORD, vorschlag={"art": "steuer", "grund": "erfunden"})
    neu = m.abrechnung(isin="ZZ00SPAE0006", name="SPAETWERK AG", wkn="ZZS006", beleg="7400731", datum="2026-05-06", stueck="6")
    return _kauf(52, NORD), m.kontoauszug([z], konto=KONTO, nummer="5"), neu


def _vorhanden(c, con, mel, uhr):
    """Ein Bestand mit offenen Fragen, wie ihn eine Fassung hinterlässt, die von selbst nichts tut."""
    depots.konto_zuordnen(con, KONTO, "eigen")
    con.commit()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(selbst, "ARTEN", {"keine": "keine"})
        mp.setattr(papier_selbst, "anlegen", lambda *a, **k: None)
        mp.setattr(papier_selbst, "offene_loesen", lambda *a: False)
        _hochladen(c, *_belege())
        _minuten(mel, uhr, 10)
    assert _liste(c) == []


def _regeln_weg(n, ganz=False):
    con = mdb.oeffnen(n)
    con.execute("DELETE FROM regel")
    con.close()
    if ganz:
        for datei in n.ordner.glob(mdb.DATEI + "*"):
            datei.unlink()


def _liste(c):
    return [x for x in c.get("/api/meldungen/verlauf").json()["meldungen"] if x["ziel"] == {"art": "von_selbst", "id": None}]


@pytest.mark.parametrize("eingerichtet", [True, False])
def test_ohne_regel_steht_es_in_der_app_und_geht_nicht_hinaus(lage, eingerichtet):  # noqa: F811
    c, con, mel, n, uhr, bote = lage
    _regeln_weg(n)
    _vorhanden(c, con, mel, uhr)
    _regeln_weg(n, ganz=not eingerichtet)          # auch wer Benachrichtigungen nie eingerichtet hat, erfährt es
    annahme.wartende(con, abschnitt="auto")          # Zeitplan, etwa nach einem neuen Programmstand
    _minuten(mel, uhr, 3)
    [x] = _liste(c)
    assert (x["art"], x["regel_id"], x["text"], x["wege"], x["gelesen"]) == ("von_selbst", None, TEXT, [], False)
    assert c.get("/api/meldungen").json()["ungelesen"] == 1
    db.schreibe(con, lambda c: None)
    _minuten(mel, uhr, 12)
    assert len(_liste(c)) == 1 and bote.aufrufe == 0


def test_mit_regel_ein_eintrag_der_auch_hinausgeht(lage):  # noqa: F811
    c, con, mel, n, uhr, bote = lage
    _vorhanden(c, con, mel, uhr)
    vorher = len(bote.gesendet)
    annahme.wartende(con, abschnitt="auto")
    _minuten(mel, uhr, 12)
    assert len(_liste(c)) == 1 and len(bote.gesendet) == vorher + 1 and "von selbst: 1 Papier, 1 Buchung" in bote.gesendet[-1][2]
    assert [w["zustand"] for w in _liste(c)[0]["wege"]] == ["gesendet"]


@pytest.mark.parametrize("wie", ["regel", "alles"])
def test_in_der_pause_steht_es_nur_in_der_app(lage, wie):  # noqa: F811
    c, con, mel, n, uhr, bote = lage
    _vorhanden(c, con, mel, uhr)
    vorher = len(bote.gesendet)
    if wie == "regel":
        rid = c.get("/api/meldungen").json()["regeln"][0]["id"]
        assert c.put(f"/api/meldungen/regeln/{rid}", json={"pause": "dauerhaft"}).status_code == 200
    else:
        assert c.put("/api/meldungen/einstellungen", json={"aus": True}).status_code == 200
    ungelesen = c.get("/api/meldungen").json()["ungelesen"]
    annahme.wartende(con, abschnitt="auto")
    _minuten(mel, uhr, 12)
    assert [x["text"] for x in _liste(c)] == [TEXT] and len(bote.gesendet) == vorher
    assert c.get("/api/meldungen").json()["ungelesen"] == ungelesen + 1


def test_wer_abstellt_solange_es_wartet_behaelt_es_ungelesen_in_der_app(lage):  # noqa: F811
    c, con, mel, n, uhr, bote = lage
    _vorhanden(c, con, mel, uhr)
    vorher = len(bote.gesendet)
    annahme.wartende(con, abschnitt="auto")
    _minuten(mel, uhr, 2)
    assert [w["zustand"] for w in _liste(c)[0]["wege"]] == ["wartet"]
    assert c.put("/api/meldungen/einstellungen", json={"aus": True}).status_code == 200
    _minuten(mel, uhr, 12)
    [x] = _liste(c)
    assert not x["gelesen"] and x["zustand"] != "ausgelassen" and [w["zustand"] for w in x["wege"]] == ["verfallen"] and len(bote.gesendet) == vorher


@pytest.mark.parametrize("im_hintergrund", [False, True])
def test_beim_hochladen_bleibt_es_beim_ergebnis(lage, monkeypatch, im_hintergrund):  # noqa: F811
    """Auch was erst der Nachlauf des Uploads tut, gehört zu ihm."""
    c, con, mel, n, uhr, bote = lage
    _regeln_weg(n)
    depots.konto_zuordnen(con, KONTO, "eigen")
    con.commit()
    if im_hintergrund:                              # die Route schafft nichts davon, alles bleibt dem Nachlauf
        monkeypatch.setattr(nachlauf, "anstossen", lambda *a, **k: True)
        with monkeypatch.context() as mp:
            echt = annahme.wartende_bis
            mp.setattr(annahme, "wartende_bis", lambda con, **kw: (db.schreibe(con, lambda c: annahme._vormerken(c, 1)), ({}, False))[1])
            mp.setattr(papier_selbst, "anlegen", lambda *a, **k: None)
            _hochladen(c, *_belege())
            mp.setattr(annahme, "wartende_bis", echt)
        assert db.einstellung(con, "wartende_bis", None)["upload"] is True
        nachlauf._lauf(c.app, n, {"laeuft": True, "nochmal": False, "laeufe": 0})
    else:
        _hochladen(c, *_belege())
    assert c.get("/api/status").json()["pruefliste"]["von_selbst"] == {"papier": 1, "kontozeile": 1}
    _minuten(mel, uhr, 5)
    assert _liste(c) == []


def test_split_im_kurslauf_meldet_sich(lage):  # noqa: F811
    c, con, mel, n, uhr, bote = lage
    _regeln_weg(n)
    _hochladen(c, _kauf(53, NORD, "2026-02-10", "30"), m.bestandsbericht([m.position(NORD, "30")], "2026-04-30"), m.bestandsbericht([m.position(NORD, "210")], "2026-07-31"))
    with con:
        con.execute("UPDATE papier SET kursquelle = 'yahoo', symbol = 'NRD.DE' WHERE isin = ?", (NORD,))
    import datetime as dt
    netz = lambda url: chart("NRD.DE", [("2026-08-20", 12.0), ("2026-08-21", 12.5)], splits=[("2026-06-17", 7, 1)])      # noqa: E731
    quellen.lauf(con, netz, schlafen=lambda s: None, heute=dt.date(2026, 8, 21))
    _minuten(mel, uhr, 3)
    assert [x["text"] for x in _liste(c)] == ["Von selbst: 1 Split."]


def test_zurueckgenommenes_meldet_sich_nicht_mehr_und_ein_export_bringt_nichts_mit(lage):  # noqa: F811
    from lotwise.ausgabe import export_gesamt
    c, con, mel, n, uhr, bote = lage
    _regeln_weg(n)
    _vorhanden(c, con, mel, uhr)
    annahme.wartende(con, abschnitt="auto")
    frage = con.execute("SELECT id FROM pruefpunkt WHERE unterart = 'konto' AND loesung = 'von selbst'").fetchone()[0]
    assert c.post("/api/pruefliste/wieder_oeffnen", json={"ids": [frage]}).status_code == 200
    _minuten(mel, uhr, 3)
    assert [x["text"] for x in _liste(c)] == ["Von selbst: 1 Papier."]
    assert "selbst_melden" not in json.dumps([z.decode("utf-8", "replace") for z in export_gesamt.strom(con)])


@pytest.mark.parametrize("liste,neu", [({"kennung": "b2", "nr": 1, "fragen": [[1, 7]]}, 1), ({"kennung": "a1", "nr": 2, "fragen": [[1, 7], [2, 7]]}, 0),
                                       ({"kennung": "a1", "nr": 4, "fragen": [[3, 7], [4, 7]]}, 1)])
def test_nach_dem_zurueckspielen_zaehlt_die_liste_die_da_ist(lage, liste, neu):  # noqa: F811
    """Gemeldet war bis Nummer 3: Eine neue Liste (Export eingespielt) beginnt von vorn, eine ältere derselben Datenbank meldet nichts doppelt."""
    c, con, mel, n, uhr, bote = lage
    mc = mdb.oeffnen(n)
    mdb.setze_einstellung(mc, "selbst_gemeldet", ["a1", 3])
    assert mel._selbst_eintragen(mc, liste, {7: ("papier", "2026-05-06T10:00:00")}) == neu
    assert mdb.wert(mc, "selbst_gemeldet") == [liste["kennung"], liste["nr"]]
    assert mel._selbst_eintragen(mc, {**liste, "nr": liste["nr"] + 1, "fragen": [*liste["fragen"], [liste["nr"] + 1, 7]]}, {7: ("papier", "x")}) == 1
    mc.close()

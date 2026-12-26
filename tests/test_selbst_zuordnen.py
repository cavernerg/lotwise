"""Das erste Depot und ein eindeutiges Konto ordnet Lotwise von selbst zu; das lässt sich zurücknehmen. Nur erfundene Daten."""
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, pruefliste
from tests import test_einlesen_muster as m


def _ein(con, tmp_path, *ex):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b", lesen=m.lesen)["dateien"]


@pytest.fixture
def leer(tmp_path):
    return m.leer(tmp_path / "s.sqlite", depot=False)


def _depots(con):
    return [(r["name"], json.loads(r["bank_nummern"])) for r in con.execute("SELECT name, bank_nummern FROM depot ORDER BY id")]


def _offen(con, unterart):
    return [r[0] for r in con.execute("SELECT schluessel FROM pruefpunkt WHERE status = 'offen' AND unterart = ? ORDER BY 1", (unterart,))]


def _selbst(con, unterart):
    return con.execute("SELECT id FROM pruefpunkt WHERE loesung = 'von selbst' AND unterart = ? AND schluessel NOT LIKE '%#%'", (unterart,)).fetchone()[0]


def _gebucht(con):
    return con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1").fetchone()[0]


def _auszug(konto="9999999 01"):
    return m.kontoauszug([m.umsatz("2026-03-28", "-12.34", "depotentgelt")], konto=konto)


def _voll(endung):
    return depots.nummer(m.abrechnung(depot=endung)["depot_nummer"])


def test_erstes_depot_und_eindeutiges_konto_ohne_frage(leer, tmp_path):
    r = _ein(leer, tmp_path, m.abrechnung(depot="05"), _auszug())
    assert _depots(leer) == [("Eigenes Depot", [_voll("05")])]
    assert db.einstellung(leer, "verrechnungskonten") == {depots.nummer("9999999 01"): "eigen"}
    assert not _offen(leer, "neues_depot") and not _offen(leer, "neues_konto")
    assert _gebucht(leer) == 2 and r[0]["ergebnis"] == "neu_gebucht"
    p = pruefliste.als_api(leer, pruefliste.zeile(leer, _selbst(leer, "neues_depot")))
    assert p["loesung"] == "von selbst" and p["daten"]["selbst"] == {"depot": "eigen"} and p["wieder_oeffenbar"]


@pytest.mark.parametrize("umgekehrt", [False, True])
def test_mehrere_nummern_das_mit_den_meisten_belegen(leer, tmp_path, umgekehrt):
    belege = [m.abrechnung(depot="02", beleg="1"), m.abrechnung(depot="05", beleg="2", stueck="7"),
              m.abrechnung(depot="05", beleg="3", stueck="8")]
    _ein(leer, tmp_path, *(belege[::-1] if umgekehrt else belege))
    assert _depots(leer) == [("Depot …05", [_voll("05")])]
    assert _offen(leer, "neues_depot") == [f"neues_depot:{_voll('02')}"] and _gebucht(leer) == 2


@pytest.mark.parametrize("umgekehrt", [False, True])
def test_gleich_viele_belege_die_kleinste_nummer(leer, tmp_path, umgekehrt):
    belege = [m.abrechnung(depot="05", beleg="1"), m.abrechnung(depot="02", beleg="2", stueck="7")]
    _ein(leer, tmp_path, *(belege[::-1] if umgekehrt else belege))
    assert _depots(leer) == [("Depot …02", [_voll("02")])]


def test_mit_vorhandenem_depot_bleibt_die_frage(tmp_path):
    con = m.leer(tmp_path / "v.sqlite")
    _ein(con, tmp_path, m.abrechnung(depot="05"))
    assert _offen(con, "neues_depot") and len(_depots(con)) == 1 and _gebucht(con) == 0


def test_konto_mit_zwei_depots_oder_ohne_beleg_bleibt_frage(leer, tmp_path):
    _ein(leer, tmp_path, m.abrechnung(depot="05", beleg="1"), m.abrechnung(depot="02", beleg="2", stueck="7"), _auszug(),
         _auszug("9999999 07"))
    assert len(_offen(leer, "neues_konto")) == 2 and not db.einstellung(leer, "verrechnungskonten")


def test_offene_kontofrage_loest_sich_mit_dem_beleg(leer, tmp_path):
    _ein(leer, tmp_path, _auszug())
    assert _offen(leer, "neues_konto")
    _ein(leer, tmp_path, m.abrechnung(depot="05"))
    assert not _offen(leer, "neues_konto") and _gebucht(leer) == 2


def test_konto_zuruecknehmen(leer, tmp_path):
    _ein(leer, tmp_path, m.abrechnung(depot="05"), _auszug())
    antworten.wieder_oeffnen(leer, [_selbst(leer, "neues_konto")])
    annahme.wartende(leer)
    assert _offen(leer, "neues_konto") and not db.einstellung(leer, "verrechnungskonten") and _gebucht(leer) == 1
    _ein(leer, tmp_path, m.abrechnung(depot="05", beleg="9", stueck="3", datum="2026-03-20"))      # kein zweites Mal von selbst
    assert _offen(leer, "neues_konto") and not db.einstellung(leer, "verrechnungskonten")


def test_depot_zuruecknehmen_nimmt_das_konto_mit(leer, tmp_path):
    _ein(leer, tmp_path, m.abrechnung(depot="05"), _auszug())
    antworten.wieder_oeffnen(leer, [_selbst(leer, "neues_depot")])
    annahme.wartende(leer)
    assert _offen(leer, "neues_depot") and _offen(leer, "neues_konto")
    assert _gebucht(leer) == 0 and not db.einstellung(leer, "verrechnungskonten")
    assert [n for _, n in _depots(leer)] in ([], [[]])
    p = leer.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_depot'").fetchone()[0]
    antworten.antworten(leer, p, "depot_neu", {"name": "Meins"})
    assert not _offen(leer, "neues_konto") and _gebucht(leer) == 2       # das Konto folgt wieder aus den Belegen


def test_ignorierte_nummer_und_zuordnung_von_hand_bleiben(leer, tmp_path):
    from lotwise.einlesen import zuordnung
    _ein(leer, tmp_path, m.abrechnung(depot="05"))
    z = next(x["id"] for x in depots.zuordnungen(leer) if x["art"] == "depot")
    zuordnung.aendern(leer, z, zuordnung.FREI)
    assert _offen(leer, "neues_depot") and _gebucht(leer) == 0


def test_eingespielter_export_loest_nichts_noch_einmal_aus(leer, tmp_path):
    from lotwise.ausgabe import export_gesamt
    from lotwise.einlesen import datei_gesamt
    _ein(leer, tmp_path, m.abrechnung(depot="05"), _auszug())
    antworten.wieder_oeffnen(leer, [_selbst(leer, "neues_konto")])
    annahme.wartende(leer)
    neu = db.oeffnen(tmp_path / "neu.sqlite")
    datei_gesamt.einspielen(neu, b"".join(export_gesamt.strom(leer)))
    vorher = [tuple(r) for r in neu.execute("SELECT schluessel, status, loesung FROM pruefpunkt ORDER BY id")]
    annahme.wartende(neu)
    assert [tuple(r) for r in neu.execute("SELECT schluessel, status, loesung FROM pruefpunkt ORDER BY id")] == vorher
    assert _depots(neu) == _depots(leer) and _offen(neu, "neues_konto") and _gebucht(neu) == 1


def test_ki_zugang_zeigt_und_nimmt_zurueck(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from lotwise.web import app as webapp
    from tests import ki_hilfe as h

    def fuellen(datei):
        con = m.leer(datei, depot=False)
        _ein(con, datei.parent, m.abrechnung(depot="05"))
        con.close()

    a = h.bauen(tmp_path, monkeypatch, muster=(fuellen, fuellen))
    a.state.lesen, a.state.netz = m.lesen, lambda *a, **k: None
    with TestClient(a, base_url=h.BASIS) as c:
        for i in (1, 2):
            webapp.oeffne(a, webapp.Nutzer(str(i), "x", False, a.state.konten.nutzer_ordner(i))).close()
        ki = h.Ki(c, h.schluessel(a, "schreiben"))
        con = db.oeffnen(a.state.konten.nutzer_ordner(1) / "depot.sqlite")
        pid = _selbst(con, "neues_depot")
        f = ki("frage", frage_id=pid)["frage"]
        assert f["loesung"] == "von selbst" and f["selbst"] == {"art": "depot", "depot": "eigen", "rueckweg": {"werkzeug": "frage_wieder_oeffnen", "eingaben": {"frage_ids": [pid]}, "fehlt": []}}
        ki("frage_wieder_oeffnen", frage_ids=[pid])
        assert not con.execute("SELECT 1 FROM buchung WHERE aktiv = 1").fetchone()
        con.close()


def test_zuruecknehmen_solange_das_papier_noch_offen_ist(tmp_path):
    con = m.leer(tmp_path / "p.sqlite", papiere=(), depot=False)
    _ein(con, tmp_path, m.abrechnung(depot="05"))
    antworten.wieder_oeffnen(con, [_selbst(con, "neues_depot")])
    annahme.wartende(con)
    assert _offen(con, "neues_depot") and not any(n for _, n in _depots(con))


def _konto_auszug(monat, nummer):
    return m.kontoauszug([m.umsatz(f"2026-{monat}-28", "-12.34", "depotentgelt")], konto="9999999 01",
                         von=f"2026-{monat}-01", bis=f"2026-{monat}-28", nummer=nummer)


def _erstes_paket():
    return [m.abrechnung(depot="05", beleg=str(i), stueck=str(i + 6)) for i in (1, 2, 3)] + [_konto_auszug("03", "3")]


def _zweites_paket():
    return [m.abrechnung(depot="02", beleg="4", stueck="11"), _konto_auszug("04", "4")]


def _bild(con):
    return ([n for _, n in _depots(con)], db.einstellung(con, "verrechnungskonten") or {}, _offen(con, "neues_depot"), _offen(con, "neues_konto"),
            sorted(tuple(r) for r in con.execute("SELECT depot_id, art, datum, netto_ct FROM buchung WHERE aktiv = 1")))


def test_ein_anderes_depot_macht_das_konto_wieder_zur_frage(tmp_path):
    zusammen, nacheinander = (m.leer(tmp_path / f"{n}.sqlite", depot=False) for n in ("a", "b"))
    _ein(zusammen, tmp_path / "a", *_erstes_paket(), *_zweites_paket())
    _ein(nacheinander, tmp_path / "b", *_erstes_paket())
    assert db.einstellung(nacheinander, "verrechnungskonten")
    _ein(nacheinander, tmp_path / "b", *_zweites_paket())
    assert _bild(nacheinander) == _bild(zusammen)
    assert _offen(nacheinander, "neues_konto") and not db.einstellung(nacheinander, "verrechnungskonten")
    assert _gebucht(nacheinander) == 3                                  # nur die Käufe, kein Entgelt in einem geratenen Depot
    antworten.antworten(nacheinander, nacheinander.execute(             # beide Nummern ein Depot: trotzdem nicht noch einmal
        "SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_depot'").fetchone()[0], "depot_zu", {"depot": "eigen"})
    annahme.wartende(nacheinander)
    assert _offen(nacheinander, "neues_konto") and not db.einstellung(nacheinander, "verrechnungskonten")


def test_selbst_getroffene_kontozuordnung_bleibt(leer, tmp_path):
    _ein(leer, tmp_path, m.abrechnung(depot="05"), _auszug("9999999 07"))
    pid = leer.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_konto'").fetchone()[0]
    antworten.antworten(leer, pid, "depot_zu", {"depot": "eigen"})
    _ein(leer, tmp_path, m.abrechnung(depot="02", beleg="4", stueck="11", konto="9999999 07"))
    assert db.einstellung(leer, "verrechnungskonten") == {depots.nummer("9999999 07"): "eigen"} and not _offen(leer, "neues_konto")


def test_das_erste_depot_bleibt_auch_wenn_spaeter_ein_anderes_vorn_liegt(leer, tmp_path):
    _ein(leer, tmp_path, m.abrechnung(depot="05"))
    _ein(leer, tmp_path, *[m.abrechnung(depot="02", beleg=str(i), stueck=str(i)) for i in (4, 5, 6)])
    assert _depots(leer) == [("Eigenes Depot", [_voll("05")])] and _offen(leer, "neues_depot") == [f"neues_depot:{_voll('02')}"]


def test_von_hand_bearbeitete_buchung_haelt_die_kontozuordnung(leer, tmp_path):
    from lotwise.kern import buchen
    _ein(leer, tmp_path, *_erstes_paket())
    bid = leer.execute("SELECT id FROM buchung WHERE art <> 'kauf' AND aktiv = 1").fetchone()[0]
    buchen.korrigieren(leer, bid, {"notiz": "geprüft"})
    stand = db.datenstand(leer)
    _ein(leer, tmp_path, *_zweites_paket())
    assert db.einstellung(leer, "verrechnungskonten") == {depots.nummer("9999999 01"): "eigen"} and not _offen(leer, "neues_konto")
    assert leer.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()[0] == 1 and db.datenstand(leer) > stand


def _ignoriert(leer, tmp_path, monkeypatch, art):
    """Der Nutzer hat die Depotnummer (ohne ein Depot) oder das Konto ignoriert. Gibt die Frage."""
    from lotwise.einlesen import selbst_zuordnen
    with monkeypatch.context() as mp:
        mp.setattr(selbst_zuordnen, "zuordnen", lambda c: False)
        _ein(leer, tmp_path, m.abrechnung(depot="05"), _auszug())
        if art == "konto":
            antworten.antworten(leer, _frage(leer, "depot"), "depot_neu", {"name": "Meins"})
        p = _frage(leer, art)
        antworten.antworten(leer, p, "ignorieren")
    annahme.wartende(leer)
    return p


def _frage(con, art):
    return con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = ?", (f"neues_{art}",)).fetchone()[0]


@pytest.mark.parametrize("weg", ["fragen", "einstellungen"])
@pytest.mark.parametrize("export", [False, True])
@pytest.mark.parametrize("art", ["depot", "konto"])
def test_einmal_ignoriertes_ordnet_lotwise_nie_von_selbst_zu(leer, tmp_path, monkeypatch, art, export, weg):
    """Auch nicht, wenn der Nutzer die Frage selbst wieder öffnet und danach etwas hochlädt."""
    from lotwise.ausgabe import export_gesamt
    from lotwise.einlesen import datei_gesamt
    p = _ignoriert(leer, tmp_path, monkeypatch, art)
    vorher = _depots(leer), _gebucht(leer)
    if weg == "fragen":
        antworten.wieder_oeffnen(leer, [p])
    else:
        depots.ignorieren_zuruecknehmen(leer, next(z["id"] for z in depots.zuordnungen(leer) if z["art"] == art and z["ziel"] is None))
    con = leer
    if export:
        con = db.oeffnen(tmp_path / "neu.sqlite")
        datei_gesamt.einspielen(con, b"".join(export_gesamt.strom(leer)))
    annahme.wartende(con)
    _ein(con, tmp_path, m.abrechnung(depot="05", beleg="9", stueck="3", datum="2026-03-20"))
    annahme.wartende(con)
    assert _frage(con, art) and not (db.einstellung(con, "verrechnungskonten") or {}) and _depots(con) == vorher[0]
    assert _gebucht(con) == vorher[1] + (art == "konto")                # nur der neue Kauf im schon vorhandenen Depot
    # noch einmal ignoriert und wieder geöffnet: ebenso; seine Antwort gilt
    antworten.antworten(con, _frage(con, art), "ignorieren")
    antworten.wieder_oeffnen(con, [con.execute("SELECT max(id) FROM pruefpunkt WHERE loesung = 'ignorieren'").fetchone()[0]])
    annahme.wartende(con)
    assert _depots(con) == vorher[0] and not (db.einstellung(con, "verrechnungskonten") or {})
    antworten.antworten(con, _frage(con, art), *(("depot_neu", {"name": "Meins"}) if art == "depot" else ("depot_zu", {"depot": con.execute("SELECT id FROM depot").fetchone()[0]})))
    annahme.wartende(con)
    assert _gebucht(con) == 3 - (art == "depot" and bool(_offen(con, "neues_konto")))

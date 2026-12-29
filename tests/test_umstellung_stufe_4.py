"""Umstellung eines Depots mit Bestand von Stufe 3 auf Stufe 4 (Einzahlungen und Auszahlungen von Hand). Ausgang sind die Datei, wie sie der
Code davor geschrieben hat (tests/stand_vor_stufe_4), und die Antwort, die er auf GET /api/depot gab. Alles erfunden."""
import json
import re
import sqlite3

import pytest

from lotwise import db
from tests.test_umstellung_bestand import (_alles, _depot, _inhalt, _kopien, _konten, _lesen, _mit_abbruch, _start, _vergleiche, _version,
                                           ordner as _ordner_stufe_3)

STAND = __import__("pathlib").Path(__file__).with_name("stand_vor_stufe_4")
NEU = {"kontobuchung", "kontobuchung_verlauf"}
ordner_davor = _ordner_stufe_3


@pytest.fixture
def ordner(ordner_davor):
    datei = _depot(ordner_davor)
    datei.unlink()
    con = sqlite3.connect(datei)
    con.executescript((STAND / "depot_stufe_3.sql").read_text(encoding="utf-8"))
    con.close()
    return ordner_davor


def test_kopie_vorher_und_keine_zeile_aendert_sich(ordner):
    datei = _depot(ordner)
    ganz, vorher = _alles(datei), _inhalt(datei)
    assert _version(datei) == 3 and len(vorher["buchung"][1]) == 7 and len(vorher["kontobewegung"][1]) == 2
    db.oeffnen(datei).close()
    (kopie,) = _kopien(datei.parent)
    assert re.fullmatch(r"vor-migration-004-\d{8}T\d+Z\.sqlite", kopie.name) and _alles(kopie) == ganz
    nachher = _inhalt(datei)
    assert _version(datei) == 4 and set(nachher) - set(vorher) == NEU and all(nachher[t][1] == [] for t in NEU)
    assert {t: nachher[t] for t in vorher} == vorher
    assert _lesen(datei, lambda c: c.execute("PRAGMA integrity_check").fetchall()) == [("ok",)]


def test_die_depotantwort_bleibt_gleich(ordner):
    """Ohne Einzahlungen von Hand liefert der Server Feld für Feld dieselbe Antwort wie vorher."""
    neue = set()
    d = _start(ordner)[0]
    alt = json.loads((STAND / "depot_antwort.json").read_text(encoding="utf-8"))
    _vergleiche(alt, d, "", neue)
    assert neue == {"papiere[].region"}      # später dazugekommen, aus dem Land abgeleitet
    for p in d["papiere"].values():
        del p["region"]
    assert d == alt


@pytest.mark.parametrize("nach", [1, 3, -1])
def test_abbruch_laesst_den_alten_stand(ordner, tmp_path, nach):
    datei = _depot(ordner)
    vorher = _alles(datei)
    vorlage = _mit_abbruch(db.MIGRATIONEN / "004_kontobuchungen.sql", tmp_path / "umbau" / "004_kontobuchungen.sql", nach)
    with pytest.raises(sqlite3.OperationalError, match="abbruch"):
        db.oeffnen(datei, migrationen=vorlage.parent)
    assert _alles(datei) == vorher
    db.oeffnen(datei).close()
    assert _version(datei) == 4 and _version(_konten(ordner)) == 6


def test_offene_fragen_bleiben_dieselben_und_nennen_ihre_quelle(ordner):
    """Nach der Umstellung und dem ersten Start ist keine Frage dazugekommen; die alten sagen, woher sie kommen."""
    offen = lambda c: c.execute("SELECT id, art, unterart, schluessel, status FROM pruefpunkt WHERE status = 'offen' ORDER BY id").fetchall()  # noqa: E731
    vorher = _lesen(_depot(ordner), offen)
    fragen = _start(ordner)[2]["pruefpunkte"]
    assert len(vorher) == 2 and _lesen(_depot(ordner), offen) == vorher
    assert sorted(p["id"] for p in fragen) == [z[0] for z in vorher]
    for p in fragen:
        assert p["quelle"]["art"] == "beleg" and p["eintrag"] is not None, p["id"]
        assert any(a["wert"] for a in p["quelle"]["angaben"]), p["id"]

"""Routen der Kurse tagsüber (api_formate.md, Abschnitt Meldungen): Bestätigung nur durch einen Verwalter und nur für die geltende
Fassung, Schalter je Konto erst danach, Zustand je Regel, letzter Kurs nur solange kein Schlusskurs jünger ist. Keine Route fragt
die Quelle ab. Quelle als Attrappe, alles erfunden."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.kurse.tag import lauf, zustimmung
from lotwise.meldungen import melder
from lotwise.web.schutz import Nutzer
from tests.attrappe_tagesquelle import Tagesquelle
from tests.attrappen_bote import BoteAttrappe
from tests.test_kurse_tag import papier_mit_regel, um
from tests.test_meldungen_daten import START, Uhr
from tests.test_meldungen_kurs import NORD, _kurs

BASIS = "https://depot.muster.test"


@pytest.fixture
def lage(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    app = ms.app(env)
    nutzer = [Nutzer(n, n, n == "muster", app.state.konfig.pfad / "nutzer" / n) for n in ms.NUTZER]
    m = app.state.meldungen = melder.Melder(app, env={}, jetzt=Uhr(START), bote=BoteAttrappe(), nutzer_liste=lambda: nutzer,
                                            gesperrt=lambda: set(), warten=lambda *a: 0)
    t = app.state.kurse_tag = lauf.Tageskurse(m, [].append, quelle=Tagesquelle(), schlafen=lambda s: None)
    con = db.oeffnen(ms.datenbank(env, "muster"))
    papier_mit_regel(m, nutzer[0], con)
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c, \
            TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env, nutzer="zweit")) as zweit:
        c.t, c.dcon, c.zweit, c.konto = t, con, zweit, nutzer[0]
        yield c
    con.close()


def _bestaetigen(c, fassung="2026-12"):
    return c.put("/api/kurse-tag/zustimmung", json={"fassung": fassung})


def _handel(c, preis=104.0):
    c.t.m.uhr.t += 1200
    c.t.quelle.setze("Tradegate", NORD, preis, c.t.m.uhr.t - 900)
    return c.t.lauf()


def test_vor_der_bestaetigung(lage):
    r = lage.get("/api/kurse-tag").json()
    assert r["erlaubt"] and r["verwalter"] and r["zustimmung"] is None and r["an"] is False and r["regeln"] == {} and r["kurse"] == {}
    assert r["quelle"] == {"name": "Erfundene Börse", "link": "https://boerse.example.org/bedingungen", "fassung": "2026-12",
                           "satz": "Kostenlos, solange du nichts weitergibst.", "verzoegerung_min": 15, "takt_min": 10,
                           "plaetze": ["Tradegate", "Xetra", "Frankfurt"], "hosts": ["boerse.example.org"]}
    r = lage.put("/api/meldungen/einstellungen", json={"kurse_tag": True})
    assert r.status_code == 409 and r.json()["fehler"]["code"] == "nicht_bestaetigt"
    assert lage.get("/api/meldungen").json()["einstellungen"]["kurse_tag"] is False and _handel(lage) == "ohne_zustimmung"


def test_nur_ein_verwalter_bestaetigt_und_nimmt_zurueck(lage):
    assert _bestaetigen(lage.zweit).status_code == 403 and lage.t.zugestimmt() is None
    r = _bestaetigen(lage)
    assert r.status_code == 200 and r.json()["zustimmung"]["zeit"] == "2026-12-16T11:00:00Z"
    fremd = lage.zweit.get("/api/kurse-tag").json()
    assert fremd["verwalter"] is False and "konto" not in fremd["zustimmung"] and "zeit" in fremd["zustimmung"]
    assert _bestaetigen(lage.zweit, None).status_code == 403 and lage.t.zugestimmt()
    assert _bestaetigen(lage, None).json()["zustimmung"] is None and lage.t.zugestimmt() is None


@pytest.mark.parametrize("daten", [{"fassung": "2025-01"}, {"fassung": True}, {}, {"fassung": "2026-12", "mehr": 1}])
def test_nur_die_geltende_fassung(lage, daten):
    assert lage.put("/api/kurse-tag/zustimmung", json=daten).status_code == 400 and lage.t.zugestimmt() is None


def test_einschalten_zustand_je_regel_und_letzter_kurs(lage):
    _bestaetigen(lage)
    vorher = lage.get("/api/depot").headers["etag"]
    assert lage.put("/api/meldungen/einstellungen", json={"kurse_tag": True}).json()["einstellungen"]["kurse_tag"] is True
    assert lage.get("/api/kurse-tag").json()["regeln"] == {"1": {"stand": "sucht", "platz": None}}
    assert _handel(lage) == "ok"
    r = lage.get("/api/kurse-tag").json()
    assert r["an"] and r["stand"]["grund"] is None and r["regeln"] == {"1": {"stand": "platz", "platz": "Tradegate"}}
    assert r["kurse"] == {NORD: {"preis": 104.0, "waehrung": "EUR", "zeit": "2026-12-16T11:05:00Z", "platz": "Tradegate"}}
    assert lage.get("/api/depot").headers["etag"] == vorher and "104.0" not in lage.get("/api/depot").text
    assert lage.zweit.get("/api/kurse-tag").json()["kurse"] == {}
    _kurs(lage.dcon, 1, 0, 103.0)                            # am Mittag nachgeholt: noch kein Schlusskurs
    assert NORD in lage.get("/api/kurse-tag").json()["kurse"]
    uhr = lage.t.m.uhr
    uhr.t += 86400                                           # der Kurslauf am Abend fiel aus, der Schlusskurs kam später
    assert lage.get("/api/kurse-tag").json()["kurse"] == {}
    uhr.t -= 86400
    lage.t.abend(um("2026-12-16", "23:15"))
    assert lage.get("/api/kurse-tag").json()["kurse"] == {}


@pytest.mark.parametrize("wie", ["konto_aus", "zurueckgenommen"])
def test_ausgeschaltet_zeigt_keinen_kurs(lage, wie):
    _bestaetigen(lage)
    lage.put("/api/meldungen/einstellungen", json={"kurse_tag": True})
    _handel(lage)
    if wie == "konto_aus":
        lage.put("/api/meldungen/einstellungen", json={"kurse_tag": False})
    else:
        _bestaetigen(lage, None)
        assert lage.put("/api/meldungen/einstellungen", json={"kurse_tag": False}).status_code == 200      # aus geht immer
    r = lage.get("/api/kurse-tag").json()
    assert r["kurse"] == {} and r["regeln"] == {}


def test_meldungen_einer_neueren_version_halten_die_uebrigen_konten_nicht_auf(lage):
    """Nach dem Weg zurück auf ein älteres Image: Das Konto schweigt, der Status antwortet, ein anderes Konto prüft weiter tagsüber."""
    _bestaetigen(lage)
    lage.put("/api/meldungen/einstellungen", json={"kurse_tag": True})
    con = sqlite3.connect(lage.t.m.nutzer_liste()[1].ordner / "meldungen.sqlite")
    con.execute("PRAGMA user_version = 99")
    con.close()
    assert lage.zweit.get("/api/kurse-tag").status_code == 503
    assert lage.zweit.get("/api/status").json()["meldungen"] is None
    _handel(lage)
    assert NORD in lage.get("/api/kurse-tag").json()["kurse"]


def test_status_nennt_nur_den_grund(lage):
    assert lage.get("/api/status").json()["meldungen"]["kurse_tag"] == {"an": False, "grund": None, "bestaetigen": True}
    assert lage.zweit.get("/api/status").json()["meldungen"]["kurse_tag"]["bestaetigen"] is False
    _bestaetigen(lage)
    lage.put("/api/meldungen/einstellungen", json={"kurse_tag": True})
    lage.t.quelle.fehler = {"Tradegate": "429"}
    _handel(lage)
    assert lage.get("/api/status").json()["meldungen"]["kurse_tag"] == {"an": True, "grund": "zu_viele_anfragen", "bestaetigen": True}


@pytest.mark.parametrize("wie", ["verboten", "ohne_konten"])
def test_verboten_oder_ohne_konten_gibt_es_nichts_zu_sehen(lage, wie):
    if wie == "verboten":
        lage.app.state.kurse_tag = None
    else:
        lage.app.state.konten = None
    assert lage.get("/api/kurse-tag").json() == {"erlaubt": False}
    assert lage.get("/api/status").json()["meldungen"]["kurse_tag"] is None
    assert _bestaetigen(lage).status_code == 404
    assert lage.put("/api/meldungen/einstellungen", json={"kurse_tag": True}).status_code == 409


def test_keine_route_fragt_die_quelle(lage):
    _bestaetigen(lage)
    lage.put("/api/meldungen/einstellungen", json={"kurse_tag": True})
    lage.get("/api/kurse-tag"), lage.get("/api/status"), lage.get("/api/meldungen")
    assert lage.t.quelle.aufrufe == [] and lage.t.stand()["anfragen"] == 0


def test_erledigte_und_pausierte_regeln_ohne_zustand(lage):
    _bestaetigen(lage)
    lage.put("/api/meldungen/einstellungen", json={"kurse_tag": True})
    lage.put("/api/meldungen/regeln/1", json={"pause": "dauerhaft"})
    assert lage.get("/api/kurse-tag").json()["regeln"] == {}
    assert zustimmung.gueltig(lage.app.state.konten, lage.t.quelle)

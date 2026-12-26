"""Nach dem Zurückspielen einer Sicherung (nächtliche Kopie, ganzes Volume, nur das Depot) oder dem Einspielen eines
Gesamtexports: Was im alten Stand wartete, geht nicht hinaus, und was schon da ist, meldet nichts; Neues danach schon.
Uhr eingespritzt, Bote als Attrappe, nur erfundene Daten."""
import datetime as dt
import io
import json
import os
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.betrieb import sicherung
from lotwise.meldungen import db as mdb, melder
from tests.test_meldungen_melder import BASIS, _einrichten, _q, env, lage, probe, um  # noqa: F401

# Alles, was der Nutzer einstellen kann, je anders als die Vorgabe
WERTE = {"ruhe_von": "21:30", "ruhe_bis": "06:00", "sammel_min": 10, "max_tag": 3, "aus": True, "kurse_tag": True}


def _einstellungen(datei):
    con = sqlite3.connect(datei)
    try:
        return {k: json.loads(w) for k, w in con.execute("SELECT schluessel, wert FROM einstellung")}
    finally:
        con.close()


def _tagsueber(n):
    """Was Kurse tagsüber sich je Konto merken: ein ungewöhnlicher Kurs von heute, der letzte Kurs und der Börsenplatz."""
    con = mdb.oeffnen(n)
    mdb.schreibe(con, lambda c: (
        mdb.setze_einstellung(c, "kurse_tag_abweichend", {"tag": "2026-12-16", "isin": {"ZZ00NORD0001": ["2026-12-16T10:00:00Z", False]}}),
        c.execute("INSERT INTO kurs_tag VALUES ('ZZ00NORD0001', 70.0, 'EUR', '2026-12-16T10:00:00Z', 'erfunden', 'Tradegate')"),
        c.execute("INSERT INTO quellplatz VALUES ('ZZ00NORD0001', 'erfunden', 'Tradegate', '2026-12-16T10:00:00Z')")))
    con.close()


def _nur_der_platz_bleibt(n):
    """Der Platz spart Suche und wird nach einer Woche ohnehin neu bestimmt; Kurse eines alten Stands zählen nicht mehr."""
    assert "kurse_tag_abweichend" not in _einstellungen(n.ordner / mdb.DATEI)
    assert _q(n, "SELECT count(*) FROM kurs_tag") == [(0,)] and _q(n, "SELECT platz FROM quellplatz") == [("Tradegate",)]


def _stand(lage, probe):
    """Um 23 Uhr wartet eine Meldung auf das Ende der Ruhezeit."""
    app, nutzer, uhr, bote, neu = lage
    uhr.t = um("2026-12-16", "23:00")
    m = neu()
    _einrichten(m, nutzer[0])
    m.lauf()
    probe["muster"] = [1]
    uhr.t += 60
    m.anstossen("kurse")
    m.lauf()
    m.senden_lauf()
    assert m.status(nutzer[0])["wartend"] == 1
    return app, nutzer[0], uhr, bote, neu, m


def _sendet_nichts_altes_aber_neues(m, n, uhr, bote, probe):
    vorher = bote.aufrufe
    probe["muster"] = [1, 2]                      # 2 geschah nach der Sicherung und ist im Bestand schon da
    m.senden_lauf()                               # der Versand darf der Auswertung zuvorkommen
    for _ in range(3):
        m.lauf()
        uhr.t += 12 * 3600
        m.senden_lauf()
    assert bote.aufrufe == vorher
    assert _q(n, "SELECT anlass, zustand FROM ausgang ORDER BY id") == [("probe:1", "ausgelassen"), ("probe:2", "grundstand")]
    assert _q(n, "SELECT zustand, versuche, fehlerklasse FROM sendung") == [("fehler", 0, "Zurueckgespielt")]
    uhr.t = um("2027-01-25", "12:00")
    probe["muster"] = [1, 2, 3]
    m.anstossen("kurse")
    m.lauf()
    uhr.t += 300
    m.senden_lauf()
    assert bote.aufrufe == vorher + 1 and _q(n, "SELECT ausloesungen FROM regel") == [(0,)]


def test_naechtliche_kopie_zurueckgespielt(lage, probe):
    app, n, uhr, bote, neu, m = _stand(lage, probe)
    sicherung.sichern(app.state.konfig.pfad, dt.datetime(2026, 12, 16, 23, 45))
    uhr.t = um("2026-12-17", "07:01")
    m.senden_lauf()                               # damals zugestellt
    assert bote.aufrufe == 1
    kopie = app.state.konfig.pfad / "sicherung" / "nutzer-muster" / "taeglich" / "meldungen-20261216.sqlite"
    for x in ("", "-wal", "-shm"):
        (n.ordner / f"meldungen.sqlite{x}").unlink(missing_ok=True)
    shutil.copyfile(kopie, n.ordner / "meldungen.sqlite")
    uhr.t = um("2027-01-20", "10:00")
    _sendet_nichts_altes_aber_neues(neu(), n, uhr, bote, probe)


def test_einstellungen_ueberstehen_das_zurueckspielen_und_betriebswerte_entstehen_neu(lage, probe):
    from tests.test_export_rueckweg import MELDUNGEN_BETRIEB
    assert WERTE.keys() == mdb.VORGABEN.keys() and not WERTE.items() & mdb.VORGABEN.items(), "neue Einstellung: in WERTE ergänzen"
    app, n, uhr, bote, neu, m = _stand(lage, probe)
    depot = _einstellungen(n.ordner / "depot.sqlite")
    con = mdb.oeffnen(n)
    mdb.schreibe(con, lambda c: [mdb.setze_einstellung(c, k, w) for k, w in WERTE.items()])
    con.close()
    _tagsueber(n)
    assert _einstellungen(n.ordner / mdb.DATEI).keys() == WERTE.keys() | MELDUNGEN_BETRIEB - {"neuer_grundstand", "regel_geloescht", "selbst_gemeldet"}
    sicherung.meldungen_kennzeichnen(n.ordner / mdb.DATEI)    # wie jede nächtliche Kopie
    m2 = neu()
    for _ in range(3):
        m2.lauf()
        uhr.t += 120
    da = _einstellungen(n.ordner / mdb.DATEI)
    assert da == WERTE | {"herkunft": m2.herkunft, "neuer_grundstand": False, "datenstand": depot["datenstand"],
                          "regeln_fassung": depot.get("regeln_fassung", 0)}
    assert da.keys() == WERTE.keys() | MELDUNGEN_BETRIEB - {"kurse_tag_abweichend", "regel_geloescht", "selbst_gemeldet"}    # entstehen erst mit dem nächsten solchen Kurs, beim Löschen einer Regel und wenn wieder etwas von selbst geschieht
    _nur_der_platz_bleibt(n)
    assert _einstellungen(n.ordner / "depot.sqlite") == depot  # nichts davon landet im Depot und damit im Gesamtexport


def test_ganzes_volume_zurueckgespielt(lage, probe):
    """tar und cp stellen Inhalt und Änderungszeit wieder her, nicht aber die Zeit, zu der die Datei auf dieser Platte entstand."""
    app, n, uhr, bote, neu, m = _stand(lage, probe)
    marke = app.state.konfig.pfad / melder.MARKE
    t = marke.stat()
    marke.rename(marke.with_name("alt"))
    os.utime(shutil.copyfile(marke.with_name("alt"), marke), ns=(t.st_atime_ns, t.st_mtime_ns))
    uhr.t = um("2027-01-20", "10:00")
    m2 = neu()
    m2.herkunft = "andere Zeit"                   # Windows gibt einer Datei gleichen Namens kurz danach die alte Zeit
    _sendet_nichts_altes_aber_neues(m2, n, uhr, bote, probe)


def test_nur_das_depot_zurueckgespielt(lage, probe, env):  # noqa: F811
    app, n, uhr, bote, neu, m = _stand(lage, probe)
    con = mdb.oeffnen(n)
    mdb.schreibe(con, lambda c: mdb.setze_einstellung(c, "datenstand", mdb.wert(c, "datenstand") + 50))   # das Depot ist jetzt älter
    con.close()
    uhr.t = um("2027-01-20", "10:00")
    _sendet_nichts_altes_aber_neues(neu(), n, uhr, bote, probe)


def test_neustart_ohne_zurueckspielen_sendet_wartendes(lage, probe):
    app, n, uhr, bote, neu, m = _stand(lage, probe)
    uhr.t = um("2026-12-17", "07:01")
    neu().senden_lauf()
    assert bote.aufrufe == 1


def test_gesamtexport_einspielen_meldet_nichts_daraus(tmp_path, monkeypatch):
    quelle = tmp_path / "quelle"
    quelle.mkdir()
    e1 = ms.umgebung(quelle, basis_url=BASIS)
    con = db.oeffnen(ms.datenbank(e1))
    roh = io.BytesIO(b"".join(export_gesamt.strom(con)))
    con.close()
    ziel = tmp_path / "ziel"
    ziel.mkdir()
    e2 = ms.umgebung(ziel, basis_url=BASIS, muster=False)
    app = ms.app(e2)
    from lotwise.web.schutz import Nutzer
    n = Nutzer("muster", "muster", True, app.state.konfig.pfad / "nutzer" / "muster")
    monkeypatch.setitem(melder.AUSLOESER, "abgleich", melder.Ausloeser(
        "daten", lambda c, r, k: [melder.Anlass(f"p:{x[0]}") for x in c.execute("SELECT id FROM papier WHERE NOT ist_index")]))
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(e2)) as c:
        m = app.state.meldungen = melder.Melder(app, env={}, nutzer_liste=lambda: [n], gesperrt=lambda: set(), warten=lambda *a: 0)
        m.regel_anlegen(n, "abgleich")
        assert c.put("/api/meldungen/einstellungen", json={k: v for k, v in WERTE.items() if k != "kurse_tag"}).status_code == 200
        mcon = mdb.oeffnen(n)                      # ohne Bestätigung der Bedingungen nimmt die Route das nicht an
        mdb.schreibe(mcon, lambda x: mdb.setze_einstellung(x, "kurse_tag", True))
        mcon.close()
        m.lauf()
        _tagsueber(n)
        r = c.post("/api/import", files={"datei": ("gesamt.zip", roh.getvalue(), "application/zip")}, data={"format": "gesamt"})
        assert r.status_code == 201, r.text
        zeit = m.uhr() + 120
        m.lauf()                                   # sieht den neuen Stand und wartet die Ruhe ab
        m.uhr = lambda: zeit
        m.lauf()
    assert _q(n, "SELECT DISTINCT zustand FROM ausgang") == [("grundstand",)]
    _nur_der_platz_bleibt(n)
    assert WERTE.items() <= _einstellungen(n.ordner / mdb.DATEI).items()   # der Gesamtexport betrifft nur das Depot

"""Melder im Zeitplan: Auswertung je Konto mit eigener Leseverbindung, nie doppelt; Versand mit Sammelfenster, Ruhezeit,
Wiederholung und Störung; Neustart mitten im Versand; mehrere Konten; Ausfallzeit; Status ohne Inhalte. Uhr eingespritzt,
Bote als Attrappe, Auslöser als Probe (die echten Auslöser prüfen eigene Tests). Nur erfundene Daten."""
import datetime as dt
import json
import zoneinfo

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.betrieb import zeitplan
from lotwise.kurse import quellen
from lotwise.meldungen import db as mdb, melder
from lotwise.web.schutz import Nutzer
from tests.attrappen_bote import BoteAttrappe

BASIS = "https://depot.muster.test"
BERLIN = zoneinfo.ZoneInfo("Europe/Berlin")


def um(tag, uhr):
    return dt.datetime.fromisoformat(f"{tag}T{uhr}").replace(tzinfo=BERLIN).timestamp()


MITTAG = um("2026-12-16", "12:00")


class Uhr:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def probe(monkeypatch):
    """Auslöser „probe“ der Gruppe Daten: meldet je Konto die Kennungen aus probe[konto]."""
    kennungen = {}

    def pruefe(dcon, regel, k):
        return [melder.Anlass(f"probe:{i}", {"anzahl": 1}) for i in kennungen.get(k.nutzer.id, [])]
    monkeypatch.setitem(melder.AUSLOESER, "beleg_gebucht", melder.Ausloeser("daten", pruefe, nach_nachlauf=True))
    return kennungen


@pytest.fixture
def lage(env, probe):
    app = ms.app(env)
    nutzer = [Nutzer(n, n, n == "muster", app.state.konfig.pfad / "nutzer" / n) for n in ms.NUTZER]
    uhr = Uhr(MITTAG)
    bote = BoteAttrappe()

    def neu(e=None, **kw):
        kw.setdefault("bote", bote)
        kw.setdefault("gesperrt", lambda: set())
        return melder.Melder(app, env=e or {}, jetzt=uhr, nutzer_liste=lambda: nutzer, warten=lambda *a: 0, **kw)
    return app, nutzer, uhr, bote, neu


def _einrichten(m, n, wege=1, stufe="prozente", art="beleg_gebucht"):
    con = mdb.oeffnen(n)
    s = m.schluessel()
    for i in range(wege):
        mdb.schreibe(con, lambda c, i=i: melder.weg_anlegen(c, n.id, s, "ntfy", f"ntfys://erfunden_thema{i}", f"Weg {i}", stufe,
                                                            m.jetzt_text()))
    rid = mdb.schreibe(con, lambda c: c.execute("INSERT INTO regel(art, gruppe, angelegt) VALUES (?, 'daten', ?)",
                                                (art, m.jetzt_text())).lastrowid)
    con.close()
    return rid


def _q(n, sql, *a):
    con = mdb.oeffnen(n)
    try:
        return [tuple(r) for r in con.execute(sql, a)]
    finally:
        con.close()


def _schreiben(env, nutzer="muster"):
    """Ein beliebiger Schreibvorgang im Depot: der Datenstand steigt."""
    con = db.oeffnen(ms.datenbank(env, nutzer))
    db.schreibe(con, lambda c: None)
    con.close()


def test_zweimal_auswerten_ein_anlass(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1, 2]
    assert m.auswerten(nutzer[0]) == 2
    assert m.auswerten(nutzer[0]) == 0
    assert _q(nutzer[0], "SELECT anlass, zustand FROM ausgang ORDER BY id") == [("probe:1", "wartet"), ("probe:2", "wartet")]
    assert _q(nutzer[0], "SELECT count(*) FROM zustellung")[0][0] == 2


def test_lauf_wertet_erst_nach_60_sekunden_ruhe_aus(lage, probe, env):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    m.lauf()                                     # erster Blick: Stand gemerkt
    probe["muster"] = [1]
    _schreiben(env)
    m.lauf()
    assert _q(nutzer[0], "SELECT count(*) FROM ausgang")[0][0] == 0
    uhr.t += 30
    m.lauf()
    assert _q(nutzer[0], "SELECT count(*) FROM ausgang")[0][0] == 0
    uhr.t += 31
    m.lauf()
    assert _q(nutzer[0], "SELECT count(*) FROM ausgang")[0][0] == 1
    probe["muster"] = [1, 2]
    uhr.t += 120
    m.lauf()                                     # Stand unverändert: keine Auswertung
    assert _q(nutzer[0], "SELECT count(*) FROM ausgang")[0][0] == 1
    m.anstossen("kurse")                         # nach dem Kurslauf: sofort, ohne Ruhe
    m.lauf()
    assert _q(nutzer[0], "SELECT count(*) FROM ausgang")[0][0] == 2


def test_konto_ohne_meldungen_bekommt_keine_datei(lage, env):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _schreiben(env, "zweit")
    for _ in range(3):
        m.lauf()
        m.senden_lauf()
        uhr.t += 61
    assert not (nutzer[1].ordner / "meldungen.sqlite").exists()


def test_versand_nach_sammelfenster_als_eine_nachricht(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0], wege=2)
    probe["muster"] = [1, 2, 3]
    m.auswerten(nutzer[0])
    m.senden_lauf()
    assert bote.aufrufe == 0                     # Sammelfenster 5 Minuten
    uhr.t += 5 * 60
    m.senden_lauf()
    assert bote.aufrufe == 2 and {a for a, _, _ in bote.gesendet} == {"ntfys://erfunden_thema0", "ntfys://erfunden_thema1"}
    assert all("3 Belege eingetragen" in t for _, _, t in bote.gesendet)
    assert _q(nutzer[0], "SELECT zustand, count(*) FROM sendung GROUP BY zustand") == [("gesendet", 2)]
    assert _q(nutzer[0], "SELECT DISTINCT zustand FROM ausgang") == [("gebuendelt",)]
    uhr.t += 3600
    m.senden_lauf()
    assert bote.aufrufe == 2


def test_ruhezeit_haelt_bis_zum_morgen(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    uhr.t = um("2026-12-16", "23:20")
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t = um("2026-12-17", "06:59")
    m.senden_lauf()
    assert bote.aufrufe == 0
    uhr.t = um("2026-12-17", "07:00")
    m.senden_lauf()
    assert bote.aufrufe == 1


def test_neustart_mitten_im_versand_wird_unklar_nie_doppelt(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    bote.ausnahme = KeyboardInterrupt()          # der Prozess endet mitten im Versand
    with pytest.raises(KeyboardInterrupt):
        m.senden_lauf()
    assert _q(nutzer[0], "SELECT zustand FROM sendung") == [("sendet",)]
    bote.ausnahme = None
    m2 = neu()                                   # Neustart
    m2.senden_lauf()
    uhr.t += 3600
    m2.senden_lauf()
    assert _q(nutzer[0], "SELECT zustand FROM sendung") == [("unklar",)] and bote.aufrufe == 1


def test_fehler_wiederholung_und_fehler_nach_dem_letzten_versuch(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    bote.fehlerklasse = "NichtErreichbar"
    m.senden_lauf()
    for warten in (60, 300, 900, 3600):
        uhr.t += warten - 1
        m.senden_lauf()
        vorher = bote.aufrufe
        uhr.t += 1
        m.senden_lauf()
        assert bote.aufrufe == vorher + 1, warten
    assert bote.aufrufe == 5
    assert _q(nutzer[0], "SELECT zustand, versuche, fehlerklasse FROM sendung") == [("fehler", 5, "NichtErreichbar")]
    assert _q(nutzer[0], "SELECT fehler_folge, gestoert_seit IS NULL FROM meldeweg") == [(1, 1)]


def test_unklar_wird_nie_wiederholt(lage, probe):
    """Die Anfrage ging hinaus, nur die Antwort fehlt: vielleicht angekommen, also kein zweites Mal."""
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    bote.fehlerklasse = "Unklar"
    m.senden_lauf()
    for _ in range(5):
        uhr.t += 3600
        m.senden_lauf()
    assert bote.aufrufe == 1 and _q(nutzer[0], "SELECT zustand, versuche FROM sendung") == [("unklar", 1)]
    assert _q(nutzer[0], "SELECT fehler_folge FROM meldeweg") == [(1,)]      # zählt für die Störung mit
    bote.fehlerklasse = None
    probe["muster"] = [1, 2]
    m.auswerten(nutzer[0])
    uhr.t += 300
    m.senden_lauf()
    assert _q(nutzer[0], "SELECT fehler_folge FROM meldeweg") == [(0,)]


def test_ausnahme_im_boten_ist_unklar(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    bote.ausnahme = RuntimeError("Test")
    m.senden_lauf()
    uhr.t += 3600
    m.senden_lauf()
    assert bote.aufrufe == 1 and _q(nutzer[0], "SELECT zustand FROM sendung") == [("unklar",)]


def test_fuenf_sendungen_ohne_erfolg_stoeren_den_meldeweg_testmeldung_hebt_auf(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    bote.fehlerklasse = "ZugangAbgelehnt"
    for i in range(5):
        probe["muster"] = [i]
        m.auswerten(nutzer[0])
        uhr.t += 300
        m.senden_lauf()
        for warten in (60, 300, 900, 3600):      # vier Wiederholungen, zusammen unter 24 Stunden
            uhr.t += warten
            m.senden_lauf()
    assert _q(nutzer[0], "SELECT fehler_folge, gestoert_seit IS NOT NULL FROM meldeweg") == [(5, 1)]
    probe["muster"] = [9]
    m.auswerten(nutzer[0])                       # während der Störung: im Verlauf, nicht zugestellt
    uhr.t += 300
    vorher = bote.aufrufe
    m.senden_lauf()
    assert bote.aufrufe == vorher
    assert m.status(nutzer[0]) == {"gestoert": 1, "wartend": 0, "unklar": 0, "ungelesen": 6}
    bote.fehlerklasse = None
    assert m.testmeldung(nutzer[0], 1).ok
    assert _q(nutzer[0], "SELECT fehler_folge, gestoert_seit FROM meldeweg") == [(0, None)]
    assert bote.gesendet[-1][1:] == ("Lotwise", "Testmeldung von Lotwise. Wenn du das liest, klappt es.")


def _sendungen(lage, probe, m, klassen, abstand):
    """Je Eintrag eine Nachricht mit allen Wiederholungen; danach abstand Sekunden Ruhe. klassen: Fehlerklasse oder None (kommt an)."""
    app, nutzer, uhr, bote, neu = lage
    for klasse in klassen:
        probe["muster"] = [*probe.get("muster", []), len(probe.get("muster", []))]
        beginn = uhr.t
        m.auswerten(nutzer[0])
        uhr.t += 300
        bote.fehlerklasse = klasse
        m.senden_lauf()
        for warten in (60, 300, 900, 3600):
            uhr.t += warten
            m.senden_lauf()
        uhr.t = beginn + abstand


def _gestoert(n):
    return _q(n, "SELECT gestoert_seit IS NOT NULL FROM meldeweg") == [(1,)]


@pytest.mark.parametrize("erste", ["Unklar", "NichtErreichbar"])
def test_zwei_fehlschlaege_im_abstand_von_tagen_stoeren_nicht_und_die_zweite_wird_wiederholt(lage, probe, erste):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    _sendungen(lage, probe, m, [erste], 5 * 86400)
    probe["muster"] = [0, 1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    bote.fehlerklasse = "NichtErreichbar"         # der Server ist eine Minute weg
    m.senden_lauf()
    assert not _gestoert(nutzer[0])
    bote.fehlerklasse = None
    uhr.t += 60
    m.senden_lauf()
    assert _q(nutzer[0], "SELECT zustand, versuche FROM sendung ORDER BY id DESC LIMIT 1") == [("gesendet", 2)]


def test_drei_gescheiterte_nachrichten_ueber_einen_tag_stoeren(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    _sendungen(lage, probe, m, ["NichtErreichbar"] * 2, 86400)
    assert not _gestoert(nutzer[0])
    _sendungen(lage, probe, m, ["NichtErreichbar"], 86400)
    assert _gestoert(nutzer[0])
    assert _q(nutzer[0], "SELECT zustand, versuche FROM sendung ORDER BY id") == [("fehler", 5)] * 3    # auch die auslösende wurde wiederholt


def test_eine_gelungene_dazwischen_oder_eine_lange_luecke_beginnt_neu(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    _sendungen(lage, probe, m, ["NichtErreichbar", "NichtErreichbar", None, "NichtErreichbar", "NichtErreichbar"], 86400)
    assert not _gestoert(nutzer[0]) and _q(nutzer[0], "SELECT fehler_folge FROM meldeweg") == [(2,)]
    uhr.t += 3 * 86400
    _sendungen(lage, probe, m, ["Unklar"], 86400)
    assert not _gestoert(nutzer[0]) and _q(nutzer[0], "SELECT fehler_folge FROM meldeweg") == [(1,)]


def test_testmeldung_hoechstens_einmal_je_minute(lage):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    assert m.testmeldung(nutzer[0], 1).ok
    with pytest.raises(melder.ZuOft):
        m.testmeldung(nutzer[0], 1)
    uhr.t += 60
    assert m.testmeldung(nutzer[0], 1).ok and bote.aufrufe == 2


def test_zwei_konten_getrennt_fehler_im_einen_haelt_das_andere_nicht_auf(lage, probe, env):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    _einrichten(m, nutzer[1])
    probe["muster"], probe["zweit"] = [1], [7, 8]
    (nutzer[0].ordner / "meldungen.sqlite").write_bytes(b"kaputt" * 1000)
    for x in ("-wal", "-shm"):
        (nutzer[0].ordner / f"meldungen.sqlite{x}").unlink(missing_ok=True)
    m.anstossen("kurse")
    m.lauf()
    assert _q(nutzer[1], "SELECT anlass FROM ausgang ORDER BY id") == [("probe:7",), ("probe:8",)]
    uhr.t += 300
    m.senden_lauf()
    assert bote.aufrufe == 1 and bote.gesendet[0][0] == "ntfys://erfunden_thema0"


def test_gesperrtes_konto_meldet_nichts(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu(gesperrt=lambda: {"muster"})
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.anstossen("kurse")
    m.lauf()
    uhr.t += 300
    m.senden_lauf()
    assert _q(nutzer[0], "SELECT count(*) FROM ausgang")[0][0] == 0 and bote.aufrufe == 0


def test_server_drei_tage_aus_ereignisse_gebuendelt_mit_hinweis(lage, probe, env):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    m.lauf()
    probe["muster"] = [1, 2, 3, 4]
    _schreiben(env)                              # kurz vor dem Ende geändert, noch nicht ausgewertet
    m.lauf()
    uhr.t += 3 * 86400                           # Lotwise war aus
    m2 = neu()
    m2.lauf()
    uhr.t += 300
    m2.senden_lauf()
    assert bote.aufrufe == 1
    text = bote.gesendet[0][2]
    assert "4 Belege eingetragen" in text and "Lotwise war von 16.12. bis 19.12. aus." in text
    probe["muster"] = [1, 2, 3, 4, 5]
    m2.anstossen("kurse")
    m2.lauf()
    uhr.t += 300
    m2.senden_lauf()
    assert "war von" not in bote.gesendet[1][2]   # nur nach dem Start


def test_meldungen_aus_und_pause_lassen_aus(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    rid = _einrichten(m, nutzer[0])
    con = mdb.oeffnen(nutzer[0])
    mdb.schreibe(con, lambda c: mdb.setze_einstellung(c, "aus", True))
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    mdb.schreibe(con, lambda c: mdb.setze_einstellung(c, "aus", False))
    mdb.schreibe(con, lambda c: c.execute("UPDATE regel SET zustand = 'pausiert', zustand_vor = 'scharf', pause_bis = ? WHERE id = ?",
                                          (mdb.jetzt_utc(uhr.t + 3600), rid)))
    probe["muster"] = [1, 2]
    m.auswerten(nutzer[0])
    uhr.t += 3601
    probe["muster"] = [1, 2, 3]
    m.auswerten(nutzer[0])
    con.close()
    assert _q(nutzer[0], "SELECT anlass, zustand FROM ausgang ORDER BY id") == [
        ("probe:1", "ausgelassen"), ("probe:2", "ausgelassen"), ("probe:3", "wartet")]
    assert _q(nutzer[0], "SELECT zustand FROM regel") == [("scharf",)]


def test_trocken_sendet_nie(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu(e={"LOTWISE_MELDUNGEN_TROCKEN": "1"}, bote=None, aufloesen=lambda *a: [(2, 1, 6, "", ("93.184.215.14", 443))])
    assert m.bote.trocken
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    m.senden_lauf()
    assert _q(nutzer[0], "SELECT zustand FROM sendung") == [("trocken",)]


def test_testmeldung_im_trockenmodus_sagt_es_und_aendert_nichts(lage):
    app, nutzer, uhr, bote, neu = lage
    m = neu(e={"LOTWISE_MELDUNGEN_TROCKEN": "1"}, bote=None, aufloesen=lambda *a: pytest.fail("aufgelöst"))
    _einrichten(m, nutzer[0])
    con = mdb.oeffnen(nutzer[0])
    mdb.schreibe(con, lambda c: c.execute("UPDATE meldeweg SET gestoert_seit = 'x', fehler_folge = 5, fehler_seit = 'y'"))
    con.close()
    (app.state.konfig.pfad / "geheim" / "meldewege.schluessel").unlink()       # wie in einer Probe ohne Schlüssel
    vorher = _q(nutzer[0], "SELECT * FROM meldeweg")
    erg = m.testmeldung(nutzer[0], 1)
    assert not erg.ok and erg.fehlerklasse == "trocken"
    assert _q(nutzer[0], "SELECT * FROM meldeweg") == vorher
    with pytest.raises(melder.NichtGefunden):
        m.testmeldung(nutzer[0], 99)


def test_versand_im_trockenmodus_aendert_den_meldeweg_nicht(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu(e={"LOTWISE_MELDUNGEN_TROCKEN": "1"}, bote=None)
    _einrichten(m, nutzer[0])
    con = mdb.oeffnen(nutzer[0])
    mdb.schreibe(con, lambda c: c.execute("UPDATE meldeweg SET fehler_folge = 3, fehler_seit = 'y'"))
    con.close()
    vorher = _q(nutzer[0], "SELECT * FROM meldeweg")
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    m.senden_lauf()
    assert _q(nutzer[0], "SELECT zustand FROM sendung") == [("trocken",)] and _q(nutzer[0], "SELECT * FROM meldeweg") == vorher


def test_trocken_ohne_dns_und_ohne_schluesseldatei(lage, probe):
    """Probe in einem Wegwerf-Container ohne Netz und ohne Schlüsseldatei: nichts wird aufgelöst oder entschlüsselt, keine
    Schlüsseldatei angelegt; die Sendungen stehen als trocken im Verlauf, kein Meldeweg wird gestört."""
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    schluessel = app.state.konfig.pfad / "geheim" / "meldewege.schluessel"
    schluessel.unlink()                           # wie in der Kopie eines Kontos ohne Schlüssel

    def kein_dns(*a):
        raise AssertionError("aufgelöst")
    m2 = neu(e={"LOTWISE_MELDUNGEN_TROCKEN": "1"}, bote=None, aufloesen=kein_dns)
    for i in range(6):
        probe["muster"] = list(range(i + 1))
        m2.auswerten(nutzer[0])
        uhr.t += 3600
        m2.senden_lauf()
    assert _q(nutzer[0], "SELECT DISTINCT zustand FROM sendung") == [("trocken",)]
    assert _q(nutzer[0], "SELECT gestoert_seit FROM meldeweg") == [(None,)] and not schluessel.exists()


def test_status_ohne_inhalte(lage, probe, env):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    app.state.meldungen = m
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        s = c.get("/api/status").json()["meldungen"]
        assert s == {"gestoert": 0, "wartend": 1, "unklar": 0, "ungelesen": 1, "kurse_tag": None}
        assert c.get("/api/status", headers=ms.kopfzeilen(env, nutzer="zweit")).json()["meldungen"] == \
            {"gestoert": 0, "wartend": 0, "unklar": 0, "ungelesen": 0, "kurse_tag": None}
    assert not (nutzer[1].ordner / "meldungen.sqlite").exists()


def test_status_bei_abgeschalteten_meldungen(lage, env):
    app, nutzer, uhr, bote, neu = lage
    app.state.meldungen = neu(e={"LOTWISE_MELDUNGEN": "aus"})
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        assert c.get("/api/status").json()["meldungen"] is None


# --- im Zeitplan ---------------------------------------------------------------------------------------------------------

def _kein_netz(url):
    raise quellen.Abruffehler(404)


def _plan(app, nutzer, uhr, e=None):
    return zeitplan.Zeitplan(app, env=e or {}, jetzt=uhr, nutzer_liste=lambda: nutzer, netz=_kein_netz,
                             schlafen=lambda s: None, synchron=True)


def test_aufgaben_im_zeitplan(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    app.state.meldungen = m = neu()
    plan = _plan(app, nutzer, uhr)
    assert plan.melder is m
    assert {"meldungen", "meldungen_senden", "meldungen_termine"} <= set(plan._aufgaben)
    assert plan._takt["meldungen"] == plan._takt["meldungen_senden"] == 60 and plan._taeglich["meldungen_termine"] == "08:00"
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.anstossen("kurse")
    plan.tick()
    assert plan.zaehler["meldungen"] == 1 and _q(nutzer[0], "SELECT count(*) FROM ausgang")[0][0] == 1
    uhr.t += 300
    plan.tick()
    assert bote.aufrufe == 1


def test_abgeschaltet_keine_aufgaben(lage):
    app, nutzer, uhr, bote, neu = lage
    plan = _plan(app, nutzer, uhr, {"LOTWISE_MELDUNGEN": "aus"})
    assert not {"meldungen", "meldungen_senden", "meldungen_termine"} & set(plan._aufgaben)


def test_anstoss_nach_kurslauf_und_nach_endgueltig_gescheiterter_sicherung(lage, monkeypatch):
    app, nutzer, uhr, bote, neu = lage
    app.state.meldungen = m = neu()
    plan = _plan(app, nutzer, uhr)
    gruende = []
    monkeypatch.setattr(m, "anstossen", lambda grund, **kw: gruende.append(grund))
    plan._start["kurse"] = plan._start["sicherung"] = uhr.t
    plan._kurse()
    plan._sicherung()
    assert gruende == ["kurse"]                                 # eine gelungene Sicherung hat nichts zu melden
    monkeypatch.setattr(zeitplan.sicherung, "sichern", lambda *a: [{"ziel": "konten", "ergebnis": "fehler"}])
    for _ in range(zeitplan.WIEDERHOLUNGEN):
        plan._sicherung()
        assert gruende == ["kurse"]
    plan._sicherung()                                           # der letzte Versuch
    assert gruende == ["kurse", "sicherung"]


def test_zeit_der_termine_einstellbar(lage):
    app, nutzer, uhr, bote, neu = lage
    app.state.meldungen = neu()
    assert _plan(app, nutzer, uhr, {"LOTWISE_ZEIT_MELDUNGEN_TERMINE": "09:30"})._taeglich["meldungen_termine"] == "09:30"
    with pytest.raises(ValueError):
        _plan(app, nutzer, uhr, {"LOTWISE_ZEIT_MELDUNGEN_TERMINE": "9 Uhr"})


def test_zustand_der_datei_nur_zeiten(lage, env):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    m.lauf()
    d = json.loads((app.state.konfig.pfad / "meldungen.json").read_text(encoding="utf-8"))
    assert d == {"zuletzt": uhr.t}


def test_termine_verspaetet_bis_sieben_tage_sonst_ausgelassen(lage, monkeypatch):
    app, nutzer, uhr, bote, neu = lage
    heute = dt.date(2026, 12, 16)

    def pruefe(dcon, regel, k):
        return [melder.Anlass(f"jahrestag:{t}", {}, termin=heute - dt.timedelta(days=t)) for t in (0, 3, 10)]
    monkeypatch.setitem(melder.AUSLOESER, "kauf_jahrestag", melder.Ausloeser("termine", pruefe, wann="termine"))
    m = neu()
    _einrichten(m, nutzer[0], art="kauf_jahrestag")
    m.anstossen("kurse")
    m.lauf()                                     # Termine nur in der täglichen Aufgabe
    assert _q(nutzer[0], "SELECT count(*) FROM ausgang")[0][0] == 0
    assert m.termine() == "ok"
    zeilen = {a: (z, json.loads(f).get("verspaetet")) for a, z, f in _q(nutzer[0], "SELECT anlass, zustand, fakten FROM ausgang")}
    assert zeilen == {"jahrestag:0": ("wartet", None), "jahrestag:3": ("wartet", True), "jahrestag:10": ("ausgelassen", None)}


def test_nach_neuer_regelfassung_gilt_die_auswertung_als_nach_dem_update(lage, monkeypatch, env):
    app, nutzer, uhr, bote, neu = lage
    gesehen = []

    def pruefe(dcon, regel, k):
        gesehen.append(k.nach_update)
        return []
    monkeypatch.setitem(melder.AUSLOESER, "pruefpunkt_neu", melder.Ausloeser("daten", pruefe))
    m = neu()
    _einrichten(m, nutzer[0], art="pruefpunkt_neu")
    m.auswerten(nutzer[0])
    m.auswerten(nutzer[0])
    con = mdb.oeffnen(nutzer[0])
    mdb.schreibe(con, lambda c: mdb.setze_einstellung(c, "regeln_fassung", 1))   # ausgewertet mit einer älteren Fassung
    con.close()
    m.auswerten(nutzer[0])
    m.auswerten(nutzer[0])
    assert gesehen == [False, False, True, False]


def test_waehrend_nachlauf_oder_neupruefung_wartet_die_gruppe_daten(lage, probe, env):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    con = db.oeffnen(ms.datenbank(env))
    con.execute("INSERT INTO einstellung VALUES ('wartende_bis', '\"2026-12-16T12:00:00Z\"')")
    assert m.auswerten(nutzer[0]) == 0
    con.execute("DELETE FROM einstellung WHERE schluessel = 'wartende_bis'")
    fassung = db.einstellung(con, "regeln_fassung", 0)
    con.execute("INSERT OR REPLACE INTO einstellung VALUES ('regeln_fassung', '0')")
    assert m.auswerten(nutzer[0]) == 0
    con.execute("INSERT OR REPLACE INTO einstellung VALUES ('regeln_fassung', ?)", (str(fassung),))
    con.close()
    assert m.auswerten(nutzer[0]) == 1


def test_termin_lauf_verschluckt_keine_ereignisse(lage, probe, env):
    """Kurz vor 8 Uhr entsteht etwas (noch keine 60 Sekunden ruhig), dann läuft die tägliche Prüfung der Termine: danach
    wird es trotzdem gemeldet."""
    app, nutzer, uhr, bote, neu = lage
    uhr.t = um("2026-12-16", "07:59")
    m = neu()
    _einrichten(m, nutzer[0])
    m.lauf()
    uhr.t += 30
    probe["muster"] = [1]
    _schreiben(env)
    m.lauf()
    uhr.t += 30
    assert m.termine() == "ok"
    assert _q(nutzer[0], "SELECT count(*) FROM ausgang")[0][0] == 0
    uhr.t += 61
    m.lauf()
    assert _q(nutzer[0], "SELECT anlass FROM ausgang") == [("probe:1",)]


def test_gescheiterte_regel_gilt_nicht_als_ausgewertet(lage, probe, monkeypatch, env):
    app, nutzer, uhr, bote, neu = lage
    kaputt = [True]

    def pruefe(dcon, regel, k):
        if kaputt[0]:
            raise RuntimeError("Test")
        return [melder.Anlass("frage:1")]
    monkeypatch.setitem(melder.AUSLOESER, "pruefpunkt_neu", melder.Ausloeser("daten", pruefe))
    m = neu()
    _einrichten(m, nutzer[0])
    _einrichten(m, nutzer[0], wege=0, art="pruefpunkt_neu")
    probe["muster"] = [1]
    m.lauf()
    assert _q(nutzer[0], "SELECT anlass FROM ausgang") == [("probe:1",)]       # die andere Regel läuft weiter
    kaputt[0] = False
    uhr.t += 61
    m.lauf()
    assert _q(nutzer[0], "SELECT anlass FROM ausgang ORDER BY id") == [("probe:1",), ("frage:1",)]


def test_macht_die_erste_sendung_den_weg_gestoert_geht_die_zweite_nicht_hinaus(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    con = mdb.oeffnen(nutzer[0])

    def zwei_faellige(c):
        c.execute("UPDATE meldeweg SET fehler_folge = 4, fehler_seit = ?1, fehler_zuletzt = ?1", (m.jetzt_text(),))
        for i in (1, 2):
            aid = mdb.anlass(c, 1, f"probe:{i}", {}, m.jetzt_text())
            sid = c.execute("INSERT INTO sendung(weg_id, naechster_versuch, erstellt) VALUES (1, ?, ?)", (m.jetzt_text(),) * 2).lastrowid
            c.execute("INSERT INTO zustellung(ausgang_id, weg_id, sendung_id) VALUES (?, 1, ?)", (aid, sid))
    mdb.schreibe(con, zwei_faellige)
    con.close()
    bote.fehlerklasse = "Unklar"
    m.senden_lauf()
    assert bote.aufrufe == 1
    assert _q(nutzer[0], "SELECT zustand, versuche FROM sendung ORDER BY id") == [("unklar", 1), ("fehler", 0)]
    assert _q(nutzer[0], "SELECT fehler_folge, gestoert_seit IS NOT NULL FROM meldeweg") == [(5, 1)]


def test_geloeschter_meldeweg_waehrend_des_versands_haelt_den_rest_nicht_auf(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0], wege=2)
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    senden = bote.senden

    def loescht(*a, **kw):                        # während der ersten Sendung löscht jemand den zweiten Meldeweg
        con = mdb.oeffnen(nutzer[0])
        mdb.schreibe(con, lambda c: c.execute("DELETE FROM meldeweg WHERE id = 2"))
        con.close()
        return senden(*a, **kw)
    bote.senden = loescht
    assert m.senden_lauf() == "ok" and bote.aufrufe == 1


@pytest.fixture
def laeufe(monkeypatch):
    """Zwei Auslöser, die wie Kurslauf und Sicherung nur auf ihren Anstoß hin melden; scheitert[grund] lässt sie werfen."""
    scheitert = set()

    def art(grund):
        def pruefe(dcon, regel, k):
            if k.grund != grund:
                return []
            if (k.nutzer.id, grund) in scheitert:
                raise RuntimeError("Test")
            return [melder.Anlass(f"{grund}:1")]
        return pruefe
    monkeypatch.setitem(melder.AUSLOESER, "kurslauf_fehler", melder.Ausloeser("daten", art("kurse")))
    monkeypatch.setitem(melder.AUSLOESER, "sicherung_fehler", melder.Ausloeser("daten", art("sicherung")))
    return scheitert


def test_kurslauf_und_sicherung_in_derselben_minute_verdraengen_einander_nicht(lage, laeufe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    for n in nutzer:
        _einrichten(m, n, art="kurslauf_fehler")
        _einrichten(m, n, wege=0, art="sicherung_fehler")
    m.anstossen("kurse")
    m.anstossen("sicherung")
    m.anstossen("kurse", konten=["muster"])
    m.lauf()
    for n in nutzer:
        assert _q(n, "SELECT anlass FROM ausgang ORDER BY anlass") == [("kurse:1",), ("sicherung:1",)], n.id


def test_anstoss_bleibt_bis_die_auswertung_gelungen_ist(lage, laeufe, monkeypatch):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    for n in nutzer:
        _einrichten(m, n, art="kurslauf_fehler")
    laeufe.add(("muster", "kurse"))                       # im ersten Konto scheitert die Regel
    m.anstossen("kurse")
    m.lauf()
    assert _q(nutzer[0], "SELECT count(*) FROM ausgang") == [(0,)] and _q(nutzer[1], "SELECT count(*) FROM ausgang") == [(1,)]
    laeufe.clear()
    echt = m._eintragen
    monkeypatch.setattr(m, "_eintragen", lambda *a: 1 / 0)   # jetzt scheitert die ganze Auswertung
    uhr.t += 60
    assert m.lauf() == "fehler"
    monkeypatch.setattr(m, "_eintragen", echt)
    uhr.t += 60
    m.lauf()
    assert _q(nutzer[0], "SELECT anlass FROM ausgang") == [("kurse:1",)]
    gruende = []
    monkeypatch.setattr(m, "_auswerten", lambda n, grund=None, ruhig=True: gruende.append(grund) or (0, False))
    m.lauf()
    assert gruende == []                                  # danach ist der Anstoß verbraucht
    m.anstossen("kurse", konten=["muster"])

    def waehrenddessen(n, grund=None, ruhig=True):                    # der nächste Kurslauf endet, während noch ausgewertet wird
        gruende.append(grund)
        if len(gruende) == 1:
            m.anstossen("kurse", konten=["muster"])
        return 0, False
    monkeypatch.setattr(m, "_auswerten", waehrenddessen)
    for _ in range(3):
        m.lauf()
    assert gruende == ["kurse", "kurse"]


def test_unlesbarer_schluessel_laesst_sendungen_warten(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    datei = app.state.konfig.pfad / "geheim" / "meldewege.schluessel"
    gut = datei.read_text()
    datei.write_text("")
    assert m.senden_lauf() == "fehler"
    assert _q(nutzer[0], "SELECT zustand, versuche FROM sendung") == [("wartet", 0)]
    datei.write_text(gut)
    m.senden_lauf()
    assert bote.aufrufe == 1 and _q(nutzer[0], "SELECT zustand FROM sendung") == [("gesendet",)]


def _wartend(lage, probe, kennungen=(1,)):
    """Ein Anlass wartet wegen der Ruhezeit; gibt (Melder, Konto, Regel)."""
    app, nutzer, uhr, bote, neu = lage
    uhr.t = um("2026-12-16", "23:00")
    m = neu()
    rid = _einrichten(m, nutzer[0])
    probe["muster"] = list(kennungen)
    m.auswerten(nutzer[0])
    m.senden_lauf()
    assert bote.aufrufe == 0
    return m, nutzer[0], rid


def _abstellen(m, n, fn):
    con = mdb.oeffnen(n)
    mdb.schreibe(con, lambda c: (fn(c), mdb.abgestelltes_verfallen(c)))
    con.close()


@pytest.mark.parametrize("aus, an", [
    ("INSERT INTO einstellung VALUES ('aus', 'true')", "DELETE FROM einstellung WHERE schluessel = 'aus'"),
    ("UPDATE meldeweg SET aktiv = 0", "UPDATE meldeweg SET aktiv = 1"),
    ("UPDATE regel SET zustand = 'pausiert', zustand_vor = 'scharf'", "UPDATE regel SET zustand = 'scharf'"),
    ("DELETE FROM regel", "SELECT 1"),
])
def test_abgestellt_verfaellt_wartendes_und_kommt_nicht_nach(lage, probe, aus, an):
    m, n, _ = _wartend(lage, probe)
    _, _, uhr, bote, _ = lage
    _abstellen(m, n, lambda c: c.execute(aus))
    assert _q(n, "SELECT zustand, versuche, fehlerklasse FROM sendung") == [("fehler", 0, "Abgestellt")]
    assert _q(n, "SELECT zustand FROM ausgang") == [("ausgelassen",)]
    _abstellen(m, n, lambda c: c.execute(an))
    for _ in range(3):
        uhr.t += 12 * 3600
        m.senden_lauf()
    assert bote.aufrufe == 0 and m.status(n)["wartend"] == 0 and m.status(n)["ungelesen"] == 0


def test_abschalten_beendet_auch_wiederholungen(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    bote.fehlerklasse = "NichtErreichbar"
    m.senden_lauf()
    _abstellen(m, nutzer[0], lambda c: mdb.setze_einstellung(c, "aus", True))
    uhr.t += 3600
    m.senden_lauf()
    assert bote.aufrufe == 1 and _q(nutzer[0], "SELECT zustand FROM sendung") == [("fehler",)]


def test_abschalten_waehrend_des_versands_verhindert_die_wiederholung(lage, probe):
    """Was gerade hinausgeht, ist nicht mehr aufzuhalten; scheitert es, folgt kein neuer Versuch, auch nicht nach dem Einschalten."""
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t += 300
    bote.fehlerklasse = "NichtErreichbar"
    echt = bote.senden

    def aus_und_wieder_an(*a, **kw):
        _abstellen(m, nutzer[0], lambda c: mdb.setze_einstellung(c, "aus", True))
        _abstellen(m, nutzer[0], lambda c: mdb.setze_einstellung(c, "aus", False))
        return echt(*a, **kw)
    bote.senden = aus_und_wieder_an
    m.senden_lauf()
    uhr.t += 3600
    m.senden_lauf()
    assert bote.aufrufe == 1 and _q(nutzer[0], "SELECT zustand FROM sendung") == [("fehler",)]


def test_eine_geloeschte_regel_nimmt_nur_ihre_anlaesse_mit(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m, n, rid = _wartend(lage, probe)
    con = mdb.oeffnen(n)
    zwei = mdb.schreibe(con, lambda c: c.execute("INSERT INTO regel(art, gruppe, angelegt) VALUES ('beleg_gebucht', 'daten', ?)",
                                                 (m.jetzt_text(),)).lastrowid)
    con.close()
    m.auswerten(n)
    _abstellen(m, n, lambda c: c.execute("DELETE FROM regel WHERE id = ?", (rid,)))
    uhr.t = um("2026-12-17", "07:01")
    m.senden_lauf()
    assert bote.aufrufe == 1 and "neue Meldungen" not in bote.gesendet[0][1]
    assert _q(n, "SELECT regel_id, zustand FROM ausgang ORDER BY id") == [(None, "ausgelassen"), (zwei, "gebuendelt")]


def test_keine_testmeldung_bei_allen_meldungen_aus(lage):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0])
    _abstellen(m, nutzer[0], lambda c: mdb.setze_einstellung(c, "aus", True))
    erg = m.testmeldung(nutzer[0], 1)
    assert not erg.ok and erg.fehlerklasse == "Abgestellt" and bote.aufrufe == 0


def test_nach_naechtlichem_neustart_wartet_auch_nachgeholtes_bis_zum_morgen(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    uhr.t = um("2026-12-16", "15:00")
    m = neu()
    _einrichten(m, nutzer[0])
    m.lauf()
    probe["muster"] = [1]
    m.auswerten(nutzer[0])
    uhr.t = um("2026-12-17", "02:00")
    m2 = neu()
    m2.senden_lauf()
    assert bote.aufrufe == 0
    uhr.t = um("2026-12-17", "07:01")
    m2.senden_lauf()
    assert bote.aufrufe == 1 and "während der Pause" not in bote.gesendet[0][1]


def test_wiederholung_die_ein_ausfall_verschob_wartet_die_ruhezeit_ab(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    uhr.t = um("2026-12-16", "15:00")
    m = neu()
    _einrichten(m, nutzer[0])
    probe["muster"] = [1]
    m.lauf()
    uhr.t += 300
    bote.fehlerklasse = "NichtErreichbar"
    m.senden_lauf()                               # erster Versuch gescheitert, dann geht Lotwise aus
    bote.fehlerklasse = None
    uhr.t = um("2026-12-17", "02:00")
    m2 = neu()
    m2.senden_lauf()
    assert bote.aufrufe == 1
    uhr.t = um("2026-12-17", "07:01")
    m2.senden_lauf()
    assert bote.aufrufe == 2 and _q(nutzer[0], "SELECT zustand FROM sendung") == [("gesendet",)]


@pytest.mark.parametrize("stufe", ["prozente", "hinweis"])
def test_zu_altes_kommt_nach_dem_ausfall_als_eine_nachricht_waehrend_der_pause(lage, probe, stufe):
    app, nutzer, uhr, bote, neu = lage
    uhr.t = um("2026-12-16", "10:00")
    m = neu()
    _einrichten(m, nutzer[0], stufe=stufe)
    m.lauf()
    bote.fehlerklasse = "NichtErreichbar"
    for i in range(3):                            # drei einzelne Nachrichten stecken in ihren Wiederholungen
        probe["muster"] = [i]
        m.auswerten(nutzer[0])
        uhr.t += 300
        m.senden_lauf()
    m.lauf()
    bote.fehlerklasse, vorher = None, bote.aufrufe
    uhr.t = um("2026-12-19", "02:00")
    m2 = neu()
    m2.senden_lauf()
    assert bote.aufrufe == vorher                 # Ruhezeit
    uhr.t = um("2026-12-19", "06:50")
    probe["muster"] = [9]                         # Neues nach dem Neustart
    m2.auswerten(nutzer[0])
    uhr.t = um("2026-12-19", "07:01")
    m2.senden_lauf()
    neu_gesendet = bote.gesendet[vorher:]
    assert len(neu_gesendet) == 2
    alt = "\n".join(neu_gesendet[0][1:])
    assert "3 Meldungen während der Pause" in alt and "während der Pause" not in "\n".join(neu_gesendet[1][1:])
    assert ("Lotwise war von 16.12. bis 19.12. aus." in alt) == (stufe == "prozente")


def test_300_anlaesse_eine_nachricht_je_meldeweg(lage, probe):
    app, nutzer, uhr, bote, neu = lage
    m = neu()
    _einrichten(m, nutzer[0], wege=2)
    probe["muster"] = list(range(300))
    m.auswerten(nutzer[0])
    uhr.t += 300
    m.senden_lauf()
    assert sorted(a for a, _, _ in bote.gesendet) == ["ntfys://erfunden_thema0", "ntfys://erfunden_thema1"]
    assert all(titel == "Lotwise: 300 neue Meldungen" and "und 290 weitere." in text for _, titel, text in bote.gesendet)

"""Wenn etwas schiefgeht: eine gescheiterte Aufgabe wartet mit wachsendem Abstand und gibt nach wenigen Versuchen bis zum nächsten
Termin auf, ein defektes Konto hält die übrigen nicht auf, und eine dauerhafte Ablehnung der Quelle gilt nicht als Erfolg."""
import dataclasses
import sqlite3
import urllib.parse

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.betrieb import herzschlag, sicherung, zeitplan
from lotwise.kurse import quellen
from lotwise.meldungen import db as mdb, melder
from tests.test_betrieb_zeitplan import BASIS, Uhr, _lauf, _ohne_kurse, env, lage, um  # noqa: F401  (Fixtures)
from tests.test_kurse_quellen import chart, ezb

START = um("2026-12-16", "23:00")


def _kurse_da(url):
    if url.startswith(quellen.EZB):
        return ezb(("USD", "2026-12-15", "1.25"))
    symbol = urllib.parse.unquote(url.split("/chart/")[1].split("?")[0])
    return chart(symbol, [("2026-12-14", 10.0), ("2026-12-15", 10.1)])


def _minuten(plan, uhr, bis, schritt=1):
    """Jede Minute ein Takt; gibt die Minuten seit START, zu denen ein Kurslauf bzw. eine Sicherung begann."""
    begonnen = {"kurse": [], "sicherung": []}
    for m in range(0, bis, schritt):
        uhr.t = START + m * 60
        vorher = {k: plan.gestartet[k] for k in begonnen}
        plan.tick()
        for k, liste in begonnen.items():
            if plan.gestartet[k] > vorher[k]:
                liste.append(m)
    return begonnen


def _voll(*a, **k):
    raise sqlite3.OperationalError("database or disk is full")


def test_gescheiterte_aufgaben_warten_immer_laenger_und_geben_auf(env, lage, monkeypatch):
    app, nutzer, netz, aufrufe, neu = lage
    uhr = Uhr(START)
    plan = neu(uhr)
    plan.tick()
    monkeypatch.setattr(quellen, "lauf_alle", _voll)
    monkeypatch.setattr(sicherung, "sichern", _voll)
    b = _minuten(plan, uhr, 24 * 60, 5)
    assert b == {"kurse": [15, 25, 45, 85], "sicherung": [45, 55, 75, 115]}     # nach 10, 20, 40 Minuten, dann Schluss
    assert plan._stand["kurse"]["ergebnis"] == plan._stand["sicherung"]["ergebnis"] == "fehler"
    assert plan._stand["sicherung_ok"] is False and "kurse_erfolg" not in plan._stand
    uhr.t = um("2026-12-17", "23:15")                                            # neuer Tag, neuer Anlauf
    plan.tick()
    assert plan.gestartet["kurse"] == 5


def test_nach_neustart_gilt_die_wartezeit_weiter(env, lage, monkeypatch):
    app, nutzer, netz, aufrufe, neu = lage
    uhr = Uhr(START)
    plan = neu(uhr)
    plan.tick()
    monkeypatch.setattr(quellen, "lauf_alle", _voll)
    uhr.t = START + 15 * 60
    plan.tick()
    uhr.t += 60
    plan = neu(uhr)
    plan.tick()
    assert plan.gestartet["kurse"] == 0


def test_gescheiterte_sicherung_wird_am_selben_abend_wiederholt(env, lage, monkeypatch):
    app, nutzer, netz, _, neu = lage
    uhr = Uhr(START)
    plan = neu(uhr)
    plan.tick()
    echt = sicherung._kopieren
    monkeypatch.setattr(sicherung, "_kopieren", _voll)
    uhr.t = START + 45 * 60
    plan.tick()
    assert plan._stand["sicherung_ok"] is False
    monkeypatch.setattr(sicherung, "_kopieren", echt)
    uhr.t += 11 * 60
    plan.tick()
    assert plan._stand["sicherung_ok"] is True and plan._stand["sicherung"]["ergebnis"] == "ok"


@pytest.mark.parametrize("defekt", ["muster", "zweit"])
def test_konto_das_sich_nicht_oeffnen_laesst_trifft_nur_sich(env, lage, monkeypatch, defekt):
    app, nutzer, netz, _, neu = lage
    con = db.oeffnen(ms.datenbank(env, "zweit"))
    con.execute("DELETE FROM kurs")
    con.close()
    _ohne_kurse(env)
    echt = zeitplan.oeffne
    monkeypatch.setattr(zeitplan, "oeffne", lambda a, n: _voll() if n.id == defekt else echt(a, n))
    uhr = Uhr(START)
    plan = zeitplan.Zeitplan(app, env={}, jetzt=uhr, nutzer_liste=lambda: nutzer, netz=_kurse_da, schlafen=lambda s: None, synchron=True)
    plan._kurse_nachholen()                                  # Nachholen: das heile Konto kommt dran
    heil = "zweit" if defekt == "muster" else "muster"
    if heil == "muster":
        assert plan.zaehler["kurse"] == 1
    plan._faellig("kurse", uhr.t)
    uhr.t = START + 16 * 60
    plan.tick()
    assert _lauf(env, heil, "kurse_tag")[-1]["ergebnis"] in ("ok", "warnung")
    assert plan._stand["kurse"]["ergebnis"] == "fehler" and "kurse_erfolg" not in plan._stand


def test_fehler_beim_speichern_eines_kontos_trifft_nur_dieses(env, lage, monkeypatch):
    app, nutzer, netz, _, neu = lage
    _ohne_kurse(env)
    echt = zeitplan.db.schreibe
    muster, zweit = (db.oeffnen(ms.datenbank(env, n)) for n in ("muster", "zweit"))

    def schreiben(con, fn):
        if con is zweit:
            _voll()
        return echt(con, fn)
    a, b = quellen.lauf_alle([zweit, muster], _kurse_da, schlafen=lambda s: None, schreiben=schreiben)
    assert a["ergebnis"] == "fehler" and b["papiere"] > 0
    assert muster.execute("SELECT count(*) FROM kurs WHERE quelle = 'yahoo'").fetchone()[0] > 0
    assert _lauf(env, "zweit", "kurse_tag")[-1]["ergebnis"] == "fehler"          # auch dort im Status sichtbar


def test_dauerhafte_ablehnung_ist_kein_erfolg_und_steht_im_status(env, lage):
    app, nutzer, netz, aufrufe, neu = lage
    netz.status = 429
    uhr = Uhr(START)
    plan = neu(uhr)
    plan.tick()
    b = _minuten(plan, uhr, 23 * 60, 5)
    assert b["kurse"] == [15, 75, 195, 435]                  # nach 1, 2 und 4 Stunden, dann Schluss
    assert plan._stand["kurse"]["ergebnis"] == "429" and "kurse_erfolg" not in plan._stand
    z = {"gestartet": START - 40 * 3600, "kurse": plan._stand.get("kurse_erfolg"), "sicherung": uhr.t, "sicherung_ok": True,
         "schreibbar": True, "eingang_ok": True}
    assert herzschlag.bewerten(z, uhr.t, 10**12)[0] == "down"
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        s = c.get("/api/status").json()
    assert s["kurse"]["ergebnis"] == "fehler" and s["kurse"]["abgelehnt"] is True and "kurse_tag" in s["gruende"]


def test_status_nach_erfolg_ohne_ablehnung(env, lage):
    app, nutzer, _, _, _ = lage
    uhr = Uhr(START)
    plan = zeitplan.Zeitplan(app, env={}, jetzt=uhr, nutzer_liste=lambda: nutzer, netz=_kurse_da, schlafen=lambda s: None, synchron=True)
    plan.tick()
    uhr.t = START + 16 * 60
    plan.tick()
    assert plan._stand["kurse_erfolg"] == uhr.t
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        assert c.get("/api/status").json()["kurse"]["abgelehnt"] is False


def test_nur_unbekannte_symbole_sind_kein_erfolg(env, lage):
    app, nutzer, netz, _, neu = lage                         # 404 für alles
    uhr = Uhr(START)
    plan = neu(uhr)
    plan.tick()
    uhr.t = START + 16 * 60
    plan.tick()
    assert plan.zaehler["kurse"] == 1 and "kurse_erfolg" not in plan._stand


def test_nachholen_wartet_nach_429_und_verbraucht_dabei_keinen_versuch(env, lage):
    app, nutzer, netz, aufrufe, neu = lage
    _ohne_kurse(env)
    netz.status = 429
    uhr = Uhr(START - 12 * 3600)
    plan = neu(uhr)
    t0, laeufe = uhr.t, []
    for m in range(0, 8 * 60, 5):
        uhr.t = t0 + m * 60
        vorher = plan.gestartet["kurse"]
        plan.tick()
        if plan.gestartet["kurse"] > vorher:
            laeufe.append(m)
    assert laeufe == [0, 60, 180, 420]
    assert all(v == 0 for je in plan._stand["kurse_nachholen"].values() for v in je.values())


# --- Meldungen folgen denselben Wiederholungsregeln ---
def _regel(plan, n, art):
    m = plan.melder
    con = mdb.oeffnen(n)
    con.close()
    m.regel_anlegen(n, art)


def _anlaesse(n):
    con = mdb.oeffnen(n)
    try:
        return [r[0] for r in con.execute("SELECT anlass FROM ausgang WHERE zustand <> 'grundstand' ORDER BY id")]
    finally:
        con.close()


@pytest.mark.parametrize("art, modul, name", [("sicherung_fehler", sicherung, "_kopieren"), ("sicherung_fehler", sicherung, "sichern"),
                                              ("kurslauf_fehler", quellen, "lauf_alle")])
def test_meldung_ueber_gescheiterten_lauf_erst_nach_dem_letzten_versuch(env, lage, monkeypatch, art, modul, name):
    """Vier Versuche über Mitternacht sind ein Fehlschlag, nicht zwei; und was der zweite Versuch heilt, ist keiner."""
    app, nutzer, netz, _, neu = lage
    uhr = Uhr(START)
    plan = neu(uhr)
    plan.tick()
    _regel(plan, nutzer[0], art)
    echt = getattr(modul, name)
    monkeypatch.setattr(modul, name, _voll)
    _minuten(plan, uhr, 40 if art == "kurslauf_fehler" else 70)
    assert _anlaesse(nutzer[0]) == []
    _minuten(plan, uhr, 24 * 60 - 60, 5)
    tage = [a.rsplit(":", 1)[1] for a in _anlaesse(nutzer[0])]      # ein Verwalter erfährt auch von konten.sqlite
    assert len(set(tage)) == 1
    monkeypatch.setattr(modul, name, echt)


def test_geheilte_sicherung_meldet_nichts(env, lage, monkeypatch):
    app, nutzer, netz, _, neu = lage
    uhr = Uhr(START)
    plan = neu(uhr)
    plan.tick()
    _regel(plan, nutzer[0], "sicherung_fehler")
    echt = sicherung._kopieren
    monkeypatch.setattr(sicherung, "_kopieren", _voll)
    _minuten(plan, uhr, 50)
    monkeypatch.setattr(sicherung, "_kopieren", echt)
    _minuten(plan, uhr, 180, 5)
    assert plan._stand["sicherung_ok"] is True and _anlaesse(nutzer[0]) == []


def test_gescheiterte_termine_werden_wiederholt(env, lage, monkeypatch):
    app, nutzer, netz, _, neu = lage
    uhr = Uhr(START)
    plan = neu(uhr)
    plan.tick()
    laeufe = []
    monkeypatch.setattr(plan.melder, "termine", lambda: laeufe.append(uhr.t) or ("fehler" if len(laeufe) < 3 else "ok"))
    for m in range(8 * 60, 12 * 60):
        uhr.t = um("2026-12-17", "00:00") + m * 60
        plan.tick()
    acht = um("2026-12-17", "08:00")
    assert [round((t - acht) / 60) for t in laeufe] == [0, 10, 30]
    assert plan._stand["meldungen_termine"]["ergebnis"] == "ok"


def test_termine_melden_eine_gescheiterte_regel_als_fehler(env, lage, monkeypatch):
    app, nutzer, netz, _, neu = lage
    uhr = Uhr(START)
    plan = neu(uhr)
    _regel(plan, nutzer[0], "kauf_jahrestag")
    a = melder.AUSLOESER["kauf_jahrestag"]
    monkeypatch.setitem(melder.AUSLOESER, "kauf_jahrestag", dataclasses.replace(a, pruefe=_voll))
    assert plan.melder.termine() == "fehler"

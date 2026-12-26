"""Der Weg eines neuen Nutzers über die Web-Routen: viele Belege in ein leeres Konto laden, Depots und Konto zuordnen, Papiere anlegen,
dazwischen läuft der Zeitplan. Danach ist jeder Beleg gebucht oder hat eine offene Frage, und kein Beleg wurde oft versucht. Alle Daten erfunden."""
import collections
import time

import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.betrieb import zeitplan
from lotwise.einlesen import annahme, konto, offen
from lotwise.kurse import quellen
from lotwise.web.schutz import Nutzer
from tests import test_einlesen_muster as m
from tests.muster import grosser_upload
from tests.test_betrieb_zeitplan import MITTAG, Uhr
from tools import muster_server as ms

BASIS = "http://testserver"


@pytest.fixture
def c(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    pfad = ms.datenbank(env)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.app.state.lesen = m.lesen
        assert c.get("/api/status").status_code == 200                 # erstes Öffnen legt das leere Konto an
        c.con = db.oeffnen(pfad)
        c.uhr = Uhr(MITTAG)

        def netz(url):
            raise quellen.Abruffehler(404)
        nutzer = Nutzer("muster", "muster", True, pfad.parent)
        c.plan = zeitplan.Zeitplan(c.app, env={}, jetzt=c.uhr, nutzer_liste=lambda: [nutzer], netz=netz, schlafen=lambda s: None, synchron=True)
        yield c
        c.con.close()


@pytest.fixture
def versuche(monkeypatch):
    """Je Durchgang gezählt: {Beleg: Versuche}; ein Durchgang ist alles, was ein Lauf der wartenden Belege tut."""
    laeufe, echt, lauf = [], annahme.neu_versuchen, annahme._abschnitte
    monkeypatch.setattr(annahme, "_abschnitte", lambda *a, **kw: (laeufe.append(collections.Counter()), lauf(*a, **kw))[1])

    def zaehlen(c, dok):
        if laeufe:
            laeufe[-1][dok] += 1
        return echt(c, dok)
    monkeypatch.setattr(annahme, "neu_versuchen", zaehlen)
    return laeufe


def _ruhe(c):
    for _ in range(1200):
        if not any(z["laeuft"] for z in getattr(c.app.state, "nachlauf", {}).values()):
            return
        time.sleep(0.05)
    raise AssertionError("Nachlauf läuft noch")


def _minuten(c, n=2):
    for _ in range(n):
        _ruhe(c)
        c.uhr.t += 61
        c.plan.tick()
    _ruhe(c)


def _wechsel_mitschreiben(con):
    con.executescript("""CREATE TABLE test_wechsel(frage INTEGER, auf INTEGER);
        CREATE TRIGGER test_wechsel_mit AFTER UPDATE OF status ON pruefpunkt WHEN (old.status = 'offen') <> (new.status = 'offen')
        BEGIN INSERT INTO test_wechsel VALUES (new.id, new.status = 'offen'); END;""")


def _hochladen(c, belege):
    for i in range(0, len(belege), 25):
        r = c.post("/api/dokumente", files=[("dateien", (name, m.datei(e), "application/pdf")) for name, e in belege[i:i + 25]])
        assert r.status_code == 200 and r.json()["summen"]["abgewiesen"] == 0


def _antworten(c, pid, antwort, werte):
    r = c.post(f"/api/pruefliste/{pid}", json={"antwort": antwort, "werte": werte})
    assert r.status_code == 200, r.text


def _zuordnen_und_anlegen(c):
    namen = iter(("Erstes Depot", "Zweites Depot"))
    for z in c.get("/api/pruefliste/zuordnungen").json()["zuordnungen"]:
        if z["unterart"] == "neues_depot":
            _antworten(c, z["id"], "depot_neu", {"name": next(namen)})
        else:
            _antworten(c, z["id"], "depot_zu", {"depot": "eigen"})
        _minuten(c, 1)
    papiere = [{"id": r[0], "papier": {"name": f"Muster {r[0]} AG"}} for r in
               c.con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'unbekanntes_papier' ORDER BY id")]
    for i in range(0, len(papiere), 25):
        r = c.post("/api/pruefliste/papiere", json={"papiere": papiere[i:i + 25]})
        assert r.status_code == 200 and all(e["ok"] for e in r.json()["ergebnisse"])
    _minuten(c)


def test_neuer_nutzer_laedt_alles_hoch_ordnet_zu_und_ist_fertig(c, versuche):
    belege = grosser_upload.belege(30, jeder=3)
    fehlt = [x for x in belege if x[0].startswith("abrechnung")][::9]           # zu diesen Käufen kommt nie ein Beleg
    _wechsel_mitschreiben(c.con)
    _hochladen(c, [x for x in belege if x not in fehlt])
    _minuten(c, 1)
    _zuordnen_und_anlegen(c)
    con = c.con
    ohne = con.execute("""SELECT d.id, d.belegart, d.zustand FROM dokument d WHERE d.zustand NOT IN ('gebucht', 'gelesen') AND NOT EXISTS
        (SELECT 1 FROM pruefpunkt p WHERE p.status = 'offen' AND (p.dokument_id = d.id OR EXISTS
         (SELECT 1 FROM json_each(p.daten, '$.zeilen') z WHERE json_extract(z.value, '$.dokument_id') = d.id)))""").fetchall()
    assert not ohne and offen.offene_vorgaenge(con) == [] and db.einstellung(con, "wartende_bis") is None
    zustand = dict(con.execute("SELECT zustand, count(*) FROM dokument GROUP BY zustand").fetchall())
    # 10 Auszüge mit Fragen; die übrigen mit einem Kauf ohne Beleg warten noch zwei Wochen auf ihn, danach fragen sie (unten)
    wartet = len({name.split("-")[1] for name, _ in fehlt if int(name.split("-")[1]) % 3})
    assert wartet and zustand == {"gebucht": len(belege) - len(fehlt) - 10 - wartet, "gelesen": wartet, "pruefung": 10}
    fragen = collections.Counter(r[0] for r in con.execute("SELECT unterart FROM pruefpunkt WHERE status = 'offen'"))
    assert fragen == {"ohne_depot": 10, "ohne_papier": 1}
    assert not con.execute("SELECT frage FROM test_wechsel WHERE auf = 1").fetchall()          # nichts ging zu und wieder auf
    assert versuche and max(max(z.values(), default=0) for z in versuche) <= 4
    # zwei Wochen später: jeder Kauf ohne Beleg hat seine Frage, und sie bleibt
    con.execute("UPDATE dokument SET eingang = strftime('%Y-%m-%dT%H:%M:%S', eingang, '-15 days')")
    db.schreibe(con, lambda c: c.execute("DELETE FROM einstellung WHERE schluessel IN ('konto_nachbewertung', 'selbstkontrolle')"))
    for _ in range(3):
        db.schreibe(con, annahme.vormerken)
        _minuten(c)
        db.schreibe(con, lambda c: c.execute("DELETE FROM einstellung WHERE schluessel = 'selbstkontrolle'"))
    fragen = collections.Counter(r[0] for r in con.execute("SELECT unterart FROM pruefpunkt WHERE status = 'offen'"))
    assert fragen == {"ohne_depot": 10, "ohne_papier": 1, "kauf": len(fehlt)}
    assert not con.execute("SELECT frage FROM test_wechsel WHERE auf = 1").fetchall()
    assert max(max(z.values(), default=0) for z in versuche) <= 4


def _nachlauf(tmp_path, monkeypatch, auszuege):
    """Zuordnen und anlegen wie über die Oberfläche: (Sekunden ohne Pausen, längste Transaktion, Aufbauten der Nachschlagewerke)."""
    from lotwise.einlesen import antworten
    con = db.oeffnen(tmp_path / f"{auszuege}.sqlite")
    belege = grosser_upload.belege(auszuege)
    for i in range(0, len(belege), 100):
        annahme.einreichen(con, [(name, m.datei(e)) for name, e in belege[i:i + 100]], tmp_path / f"b{auszuege}", lesen=m.lesen)
    with monkeypatch.context() as mp:
        gebaut, dauer, schreibe = [], [], db.schreibe
        mp.setattr(annahme, "PAUSE_S", 0)
        for name in ("erstattung_index", "belegt_index"):
            echt = getattr(konto, name)
            mp.setattr(konto, name, lambda c, *a, _e=echt: (None if a else gebaut.append(1), _e(c, *a))[1])

        def messen(c, fn):
            if db.in_schreibvorgang(c):
                return schreibe(c, fn)
            start = time.perf_counter()
            try:
                return schreibe(c, fn)
            finally:
                dauer.append(time.perf_counter() - start)
        mp.setattr(db, "schreibe", messen)
        frage = "SELECT id, unterart FROM pruefpunkt WHERE status = 'offen' AND unterart IN ('neues_depot', 'neues_konto') ORDER BY unterart, id"
        start = time.perf_counter()
        while r := con.execute(frage).fetchone():
            antworten.antworten(con, r[0], *(("depot_neu", {"name": "Depot"}) if r[1] == "neues_depot" else ("depot_zu", {"depot": "eigen"})))

        def papiere(c):
            for (pid,) in c.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'unbekanntes_papier'").fetchall():
                antworten.antworten(c, pid, "anlegen", {"papier": {"name": "Muster AG"}}, danach=lambda: None)
            annahme.vormerken(c)
        db.schreibe(con, papiere)
        annahme.wartende(con, abschnitt="auto")
        gesamt = time.perf_counter() - start
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen' AND unterart = 'ohne_depot'").fetchone()[0] == (auszuege + 4) // 5
    con.close()
    return gesamt, max(dauer), len(gebaut)


def test_nachschlagewerke_je_abschnitt_nicht_je_auszug(tmp_path, monkeypatch):
    assert _nachlauf(tmp_path, monkeypatch, 60)[2] <= 40


@pytest.mark.messung
def test_nachlauf_waechst_etwa_linear(tmp_path, monkeypatch):
    klein = _nachlauf(tmp_path, monkeypatch, 100)
    gross = _nachlauf(tmp_path, monkeypatch, 400)
    print("Nachlauf 100/400 Auszüge:", *(f"{s:.1f} s, längste Transaktion {t:.2f} s, Nachschlagewerke {n}" for s, t, n in (klein, gross)))
    assert gross[0] < 7 * klein[0] and gross[0] < 40              # viermal so viele Belege; quadratisch wäre das Sechzehnfache
    assert gross[1] < 5                                           # so lange ist die Schreibsperre höchstens belegt
    assert gross[2] < 100

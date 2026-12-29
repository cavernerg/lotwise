"""Zeitplan im Serverprozess: Eingang jede Minute, Kurse 23:15, Sicherung 23:45, Nachbewertung täglich,
Nachholen nach Neustart, 429 nach einer, zwei und vier Stunden höchstens dreimal, hängender Lauf blockiert nichts."""
import datetime as dt
import json
import threading
import time
import zoneinfo

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.betrieb import zeitplan
from lotwise.kurse import quellen
from lotwise.web.app import belege
from lotwise.web.schutz import Nutzer

BASIS = "https://depot.muster.test"
BERLIN = zoneinfo.ZoneInfo("Europe/Berlin")


def um(tag, uhr):
    return dt.datetime.fromisoformat(f"{tag}T{uhr}").replace(tzinfo=BERLIN).timestamp()


MITTAG = um("2026-12-16", "12:00")  # feste Zeit: mit der echten Uhr löste ein Lauf gegen 23:15 den Kurslauf aus


class Uhr:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    return ms.umgebung(tmp_path, basis_url=BASIS)


@pytest.fixture
def lage(env, monkeypatch):
    app = ms.app(env)
    nutzer = [Nutzer(n, n, n == "muster", app.state.konfig.pfad / "nutzer" / n) for n in ms.NUTZER]
    netz_aufrufe = []

    def netz(url):
        netz_aufrufe.append(url)
        raise quellen.Abruffehler(netz.status)
    netz.status = 404

    def neu(uhr, e=None, **kw):
        return zeitplan.Zeitplan(app, env=e or {}, jetzt=uhr, nutzer_liste=lambda: nutzer, netz=netz, schlafen=lambda s: None,
                                 synchron=kw.pop("synchron", True), **kw)
    return app, nutzer, netz, netz_aufrufe, neu


def _lauf(env, nutzer, aufgabe):
    con = db.oeffnen(ms.datenbank(env, nutzer))
    try:
        return con.execute("SELECT ergebnis FROM lauf WHERE aufgabe = ? ORDER BY id", (aufgabe,)).fetchall()
    finally:
        con.close()


def test_eingang_jede_minute_und_datei_wird_bearbeitet(env, lage):
    app, nutzer, netz, _, neu = lage
    t = MITTAG
    uhr = Uhr(t)
    plan = neu(uhr)
    eingang = nutzer[1].ordner / "eingang"
    eingang.mkdir()
    datei = eingang / "notiz.txt"
    datei.write_bytes(b"kein pdf")
    import os
    os.utime(datei, (t - 600, t - 600))
    plan.tick()
    assert plan.zaehler["eingang"] == 1 and not datei.exists() and list((eingang / "abgewiesen").iterdir())
    uhr.t += 30
    plan.tick()
    assert plan.zaehler["eingang"] == 1
    uhr.t += 31
    plan.tick()
    assert plan.zaehler["eingang"] == 2
    assert len(_lauf(env, "zweit", "eingang")) == 1   # eine Zeile je Konto, nur fortgeschrieben


def test_eingang_liest_ausserhalb_der_schreibsperre(env, lage, monkeypatch):
    """Das Lesen dauert Sekunden je Beleg; solange darf die Oberfläche desselben Kontos schreiben."""
    app, nutzer, _, _, neu = lage
    t = MITTAG
    eingang = nutzer[1].ordner / "eingang"
    eingang.mkdir()
    datei = eingang / "notiz.txt"
    datei.write_bytes(b"kein pdf")
    import os
    os.utime(datei, (t - 600, t - 600))
    gesperrt = {}
    for name in ("vorlesen", "uebernehmen"):
        echt = getattr(zeitplan.annahme, name)
        monkeypatch.setattr(zeitplan.annahme, name,
                            lambda *a, _n=name, _e=echt, **kw: (gesperrt.update({_n: zeitplan.schreibsperre(app, nutzer[1]).locked()}), _e(*a, **kw))[1])
    neu(Uhr(t)).tick()
    assert gesperrt == {"vorlesen": False, "uebernehmen": True} and not datei.exists()


def test_eingang_legt_geloeschtes_konto_nicht_neu_an(env, lage):
    import shutil
    app, nutzer, _, _, neu = lage
    plan = neu(Uhr(MITTAG))
    shutil.rmtree(nutzer[1].ordner)
    plan.tick()
    assert not nutzer[1].ordner.exists()


def test_eingangszeile_aendert_den_datenstand_nicht(env, lage):
    app, nutzer, netz, _, neu = lage
    con = db.oeffnen(ms.datenbank(env))
    vorher = db.datenstand(con)
    uhr = Uhr(MITTAG)
    plan = neu(uhr)
    for _ in range(3):
        plan.tick()
        uhr.t += 61
    assert db.datenstand(con) == vorher
    con.close()


def test_kurslauf_um_23_15_ueber_alle_konten(env, lage):
    app, nutzer, netz, aufrufe, neu = lage
    uhr = Uhr(um("2026-12-16", "23:14"))
    plan = neu(uhr)
    plan.tick()
    assert plan.zaehler["kurse"] == 0                     # erster Start: nichts nachholen
    uhr.t = um("2026-12-16", "23:15:30")
    plan.tick()
    assert plan.zaehler["kurse"] == 1
    assert _lauf(env, "muster", "kurse_tag") and _lauf(env, "zweit", "kurse_tag")
    uhr.t = um("2026-12-17", "08:00")
    plan.tick()
    assert plan.zaehler["kurse"] == 1
    uhr.t = um("2026-12-17", "23:16")
    plan.tick()
    assert plan.zaehler["kurse"] == 2


def test_sicherung_um_23_45_und_nachbewertung_einmal_taeglich(env, lage):
    app, nutzer, netz, _, neu = lage
    uhr = Uhr(um("2026-12-16", "03:00"))
    plan = neu(uhr)
    plan.tick()
    con = db.oeffnen(ms.datenbank(env))
    stand = db.datenstand(con)
    uhr.t = um("2026-12-16", "03:31")
    plan.tick()
    assert plan.zaehler["nachbewertung"] == 1 and db.datenstand(con) == stand + 1
    uhr.t = um("2026-12-16", "12:00")
    plan.tick()
    assert plan.zaehler["nachbewertung"] == 1 and db.datenstand(con) == stand + 1
    uhr.t = um("2026-12-16", "23:46")
    plan.tick()
    assert plan.zaehler["sicherung"] == 1
    assert (app.state.konfig.pfad / "sicherung" / "nutzer-muster" / "taeglich" / "depot-20261216.sqlite").is_file()
    con.close()


def test_versaeumte_laeufe_nach_neustart_nachholen(env, lage):
    app, nutzer, netz, _, neu = lage
    pfad = app.state.konfig.pfad
    alt = um("2026-12-14", "23:15")
    (pfad / "zeitplan.json").write_text(json.dumps({"kurse": {"fertig": alt}, "sicherung": {"fertig": alt}, "nachbewertung": {"fertig": alt}}))
    plan = neu(Uhr(um("2026-12-16", "08:00")))
    plan.tick()
    assert (plan.zaehler["kurse"], plan.zaehler["sicherung"], plan.zaehler["nachbewertung"]) == (1, 1, 1)
    plan.tick()
    assert (plan.zaehler["kurse"], plan.zaehler["sicherung"]) == (1, 1)   # nur einmal, nicht für jeden versäumten Tag
    neu_gestartet = neu(Uhr(um("2026-12-16", "09:00")))
    neu_gestartet.tick()
    assert neu_gestartet.zaehler["kurse"] == 0                           # Stand steht in zeitplan.json


def test_http_429_nach_einer_stunde_hoechstens_dreimal(env, lage):
    app, nutzer, netz, aufrufe, neu = lage
    netz.status = 429
    uhr = Uhr(um("2026-12-16", "23:00"))
    plan = neu(uhr)
    plan.tick()
    laeufe = []
    for minuten in (16, 40, 75, 130, 140, 200, 245, 330, 420, 575, 1200):   # ab 23:00
        uhr.t = um("2026-12-16", "23:00") + minuten * 60
        plan.tick()
        laeufe.append(plan.zaehler["kurse"])
    # 23:16 erster Lauf; 429 -> frühestens 00:16 (zweiter: 01:10), dann zwei Stunden (dritter: 04:30), dann vier (vierter), danach nie mehr
    assert laeufe == [1, 1, 1, 2, 2, 2, 2, 3, 3, 4, 4]


def test_429_nur_einmal_und_ende_wenn_beim_zweiten_mal_alles_geht(env, lage):
    app, nutzer, netz, aufrufe, neu = lage
    netz.status = 429
    uhr = Uhr(um("2026-12-16", "23:00"))
    plan = neu(uhr)
    plan.tick()
    uhr.t = um("2026-12-16", "23:16")
    plan.tick()
    netz.status = 404
    uhr.t = um("2026-12-17", "00:17")
    plan.tick()
    uhr.t = um("2026-12-17", "05:00")
    plan.tick()
    assert plan.zaehler["kurse"] == 2


def test_wartende_belege_nach_dem_kurslauf(env, lage, monkeypatch):
    app, nutzer, netz, _, neu = lage
    reihe = []
    echt = zeitplan.annahme.wartende
    monkeypatch.setattr(zeitplan.annahme, "wartende", lambda con: (reihe.append(con.execute("SELECT count(*) FROM lauf WHERE aufgabe = 'kurse_tag'").fetchone()[0]), echt(con))[1])
    uhr = Uhr(um("2026-12-16", "23:14"))
    plan = neu(uhr)
    plan.tick()
    uhr.t = um("2026-12-16", "23:16")
    plan.tick()
    assert reihe == [1, 1]   # je Konto, erst nachdem der Kurslauf gebucht war


def test_haengender_lauf_blockiert_weder_andere_laeufe_noch_die_app(env, lage):
    app, nutzer, netz, aufrufe, neu = lage
    frei, drin = threading.Event(), threading.Event()

    aufrufe = []

    def haengt(url):
        aufrufe.append(url)
        drin.set()
        frei.wait(30)
        raise quellen.Abruffehler(404)
    uhr = Uhr(um("2026-12-16", "23:14"))
    plan = zeitplan.Zeitplan(app, env={}, jetzt=uhr, nutzer_liste=lambda: nutzer, netz=haengt, schlafen=lambda s: None)
    plan.tick()
    uhr.t = um("2026-12-16", "23:16")
    plan.tick()
    assert drin.wait(10)
    assert plan.laeuft("kurse")
    with TestClient(app, base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        assert c.get("/healthz").status_code == 200 and c.get("/api/status").status_code == 200
    uhr.t += 61
    plan.tick()
    plan.warten("eingang")
    assert plan.gestartet["kurse"] == 1 and plan.zaehler["eingang"] >= 2   # kein zweiter Kurslauf, der Eingang läuft weiter
    frei.set()
    plan.warten()
    assert not plan.laeuft("kurse")


def test_einstellbare_zeiten_und_fehler():
    e = zeitplan.Einstellungen.aus_umgebung({"LOTWISE_ZEIT_KURSE": "07:30", "LOTWISE_ZEIT_SICHERUNG": "08:00",
                                              "LOTWISE_ZEIT_NACHBEWERTUNG": "04:10", "LOTWISE_EINGANG_SEKUNDEN": "120"})
    assert (e.kurse, e.sicherung, e.nachbewertung, e.eingang) == ("07:30", "08:00", "04:10", 120)
    v = zeitplan.Einstellungen.aus_umgebung({})
    assert (v.kurse, v.sicherung, v.nachbewertung, v.eingang, v.herzschlag, v.wiederholung) == ("23:15", "23:45", "03:30", 60, 300, 3600)
    for falsch in ({"LOTWISE_ZEIT_KURSE": "25:00"}, {"LOTWISE_ZEIT_KURSE": "abends"}, {"LOTWISE_EINGANG_SEKUNDEN": "0"},
                   {"LOTWISE_EINGANG_SEKUNDEN": "x"}):
        with pytest.raises(ValueError):
            zeitplan.Einstellungen.aus_umgebung(falsch)


def test_eingestellte_zeit_gilt(env, lage):
    app, nutzer, netz, _, neu = lage
    uhr = Uhr(um("2026-12-16", "07:00"))
    plan = neu(uhr, {"LOTWISE_ZEIT_KURSE": "07:30"})
    plan.tick()
    uhr.t = um("2026-12-16", "07:31")
    plan.tick()
    assert plan.zaehler["kurse"] == 1


def test_herzschlag_wird_gesendet_wenn_eingestellt(env, lage, tmp_path):
    import http.server
    anfragen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            anfragen.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    datei = tmp_path / "url"
    datei.write_text(f"http://127.0.0.1:{s.server_port}/push/x")
    app, nutzer, netz, _, neu = lage
    uhr = Uhr(MITTAG)
    plan = neu(uhr, {"LOTWISE_HERZSCHLAG_URL_DATEI": str(datei)})
    plan.tick()
    uhr.t += 301
    plan.tick()
    s.shutdown()
    assert len(anfragen) == 2 and "status=up" in anfragen[0]


def test_ohne_herzschlag_einstellung_kein_verkehr(env, lage):
    app, nutzer, netz, aufrufe, neu = lage
    uhr = Uhr(MITTAG)
    plan = neu(uhr)
    plan.tick()
    assert plan.zaehler["herzschlag"] == 1 and aufrufe == []   # gerechnet, aber nichts gesendet (kein Netz im Test)


def test_eingang_von_aussen_befuellbar_mit_eigenem_ordner(env, lage, tmp_path):
    """LOTWISE_EINGANG_ORDNER: ein Ordner außerhalb der Daten, darin ein Unterordner je Kontonummer."""
    app, nutzer, netz, _, neu = lage
    aussen = tmp_path / "aussen"
    t = MITTAG
    plan = neu(Uhr(t), {"LOTWISE_EINGANG_ORDNER": str(aussen)})
    plan.tick()
    assert (aussen / "zweit").is_dir() and (aussen / "muster").is_dir() and not (nutzer[1].ordner / "eingang").exists()
    datei = aussen / "zweit" / "x.txt"
    datei.write_bytes(b"kein pdf")
    import os
    os.utime(datei, (t - 600, t - 600))
    plan.jetzt.t += 61
    plan.tick()
    assert not datei.exists() and list((aussen / "zweit" / "abgewiesen").iterdir())


def test_fehler_im_eingang_wird_je_konto_nur_einmal_gemeldet(env, lage, caplog, tmp_path):
    app, nutzer, netz, _, neu = lage
    (tmp_path / "datei").write_text("x")          # unter einer Datei lässt sich kein Ordner anlegen
    uhr = Uhr(MITTAG)
    plan = neu(uhr, {"LOTWISE_EINGANG_ORDNER": str(tmp_path / "datei")})
    with caplog.at_level("ERROR"):
        for _ in range(4):
            plan.tick()
            uhr.t += 61
    assert caplog.text.count("zeitplan konto=muster") == 1


def test_vorgemerkte_wartende_laufen_beim_start_und_jede_minute(env, lage, monkeypatch):
    """Wiederanlauf: nach einem Neustart laufen vorgemerkte wartende Belege von selbst weiter."""
    app, nutzer, _, _, neu = lage
    con = db.oeffnen(ms.datenbank(env, nutzer[1].id))
    db.schreibe(con, lambda c: c.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('wartende_bis', '\"2026-01-01\"')"))
    con.close()
    aufrufe = []
    echt = zeitplan.annahme.wartende
    monkeypatch.setattr(zeitplan.annahme, "wartende", lambda con, **kw: (aufrufe.append(kw.get("abschnitt")), echt(con, **kw))[1])
    uhr = Uhr(MITTAG)
    plan = neu(uhr)
    plan.tick()
    assert aufrufe == ["auto"] and plan.zaehler["wartende"] == 1
    uhr.t += 61
    plan.tick()
    assert aufrufe == ["auto"] and plan.zaehler["wartende"] == 2   # fertig: nichts mehr vorgemerkt


def _ohne_kurse(env, nutzer="muster", wartend=False):
    con = db.oeffnen(ms.datenbank(env, nutzer))
    con.execute("DELETE FROM kurs WHERE quelle = 'yahoo'")
    if wartend:
        con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('wartende_bis', ?)",
                    (json.dumps({"seit": "2026-12-16T11:00:00Z", "wartend": 3}),))
    con.commit()
    con.close()


def test_kurse_nach_dem_ersten_import_sofort_und_mit_abstand_weiter(env, lage):
    """Papiere mit Bestand ohne jeden Kurs: Kurslauf gleich, nicht erst um 23:15; bleiben welche ohne Kurs (Grenze, 404),
    im Abstand weiter, je Papier höchstens dreimal."""
    app, nutzer, netz, aufrufe, neu = lage
    _ohne_kurse(env)
    uhr = Uhr(MITTAG)
    plan = neu(uhr)
    plan.tick()
    assert plan.zaehler["kurse"] == 1 and aufrufe
    con = db.oeffnen(ms.datenbank(env, "muster"))
    muster = next(n for n in nutzer if n.id == "muster")
    st = plan.nachholen_stand(muster.id, con)                 # für GET /api/status: kurse.nachholen
    assert st["laeuft"] and st["mit_kurs"] == 0 and st["gesamt"] > 0
    uhr.t += 61
    plan.tick()
    assert plan.zaehler["kurse"] == 1                      # Abstand 600 s
    for runde in (2, 3):
        uhr.t += 600
        plan.tick()
        assert plan.zaehler["kurse"] == runde
    uhr.t += 600
    plan.tick()
    assert plan.zaehler["kurse"] == 3                      # je Papier höchstens dreimal, dann nur noch abends
    assert plan.nachholen_stand(muster.id, con) is None    # nach drei Versuchen kein Dauersatz in der Oberfläche
    con.close()


def test_kurse_nachholen_erst_wenn_der_nachlauf_fertig_ist(env, lage):
    app, nutzer, netz, aufrufe, neu = lage
    _ohne_kurse(env, wartend=True)
    plan = neu(Uhr(MITTAG))
    assert plan._kurse_nachholen() == "nichts" and plan.zaehler["kurse"] == 0


def test_neue_fassung_bestimmt_die_papiere_neu(env, lage, monkeypatch):
    """Holt eine neue Fassung andere Papiere, gilt nach dem Neustart nicht die Liste der alten, auch wenn sich an den Buchungen
    nichts geändert hat."""
    app, nutzer, netz, aufrufe, neu = lage
    _ohne_kurse(env)
    with monkeypatch.context() as m:
        m.setattr(quellen, "_ziele", lambda con, heute: ([], set()))     # alte Fassung: findet nichts zu holen
        assert neu(Uhr(MITTAG))._kurse_nachholen() == "nichts"
    plan = neu(Uhr(MITTAG))
    plan.tick()
    assert plan.zaehler["kurse"] == 1


def test_kurse_ohne_kurs_kommen_zuerst(env):
    """Reicht die Grenze von 40 Abrufen nicht, kommen Papiere ohne jeden Kurs zuerst, dann die am längsten nicht abgerufenen."""
    con = db.oeffnen(ms.datenbank(env))
    con.execute("DELETE FROM kurs WHERE quelle = 'yahoo'")
    ids = [p["id"] for p in quellen._ziele(con, dt.date(2026, 12, 16))[0] if not p["ist_index"]]
    assert len(ids) >= 3
    for i, pid in enumerate(ids[:-1]):                     # alle außer dem letzten haben einen Kurs, verschieden alt
        con.execute("""INSERT INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, symbol, abgerufen)
                       VALUES (?, '2026-12-15', 'yahoo', 1, 1, 'EUR', 'ok', 'X', ?)""", (pid, f"2026-12-{15 - i:02d}T10:00:00"))
    con.commit()
    ziele = [p["id"] for p in quellen._ziele(con, dt.date(2026, 12, 16))[0] if not p["ist_index"]]
    assert ziele == [ids[-1]] + list(reversed(ids[:-1]))
    con.close()


def test_gescheiterter_nachtrag_haelt_wartende_belege_nicht_auf(env, lage, monkeypatch):
    """Der Nachtrag der Kontobewegungen scheitert (z. B. die Sicherung): die wartenden Belege laufen trotzdem, der Lauf meldet
    den Fehler."""
    app, nutzer, _, _, neu = lage
    con = db.oeffnen(ms.datenbank(env, nutzer[1].id))
    db.schreibe(con, lambda c: c.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('wartende_bis', '\"2026-01-01\"')"))
    con.close()
    aufrufe, echt = [], zeitplan.annahme.wartende
    monkeypatch.setattr(zeitplan.annahme, "wartende", lambda con, **kw: (aufrufe.append(1), echt(con, **kw))[1])

    def scheitert(*a, **kw):
        raise OSError
    monkeypatch.setattr(zeitplan.nachtragen, "lauf", scheitert)
    assert neu(Uhr(MITTAG))._wartende() == "fehler"
    assert aufrufe == [1]


def test_nachlesen_nach_den_wartenden_belegen_mit_budget(env, lage, monkeypatch):
    """Das Nachlesen aller Auszüge dauert Minuten: es kommt nach den wartenden Belegen und je Minute nur mit einem Zeitbudget."""
    app, nutzer, _, _, neu = lage
    con = db.oeffnen(ms.datenbank(env, nutzer[1].id))
    db.schreibe(con, lambda c: c.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('wartende_bis', '\"2026-01-01\"')"))
    con.close()
    folge, echt = [], zeitplan.annahme.wartende
    monkeypatch.setattr(zeitplan.annahme, "wartende", lambda con, **kw: (folge.append("wartende"), echt(con, **kw))[1])

    def nachlesen(con, ordner, *, sperre, konto, budget):
        if konto == nutzer[1].id:
            folge.append("nachlesen")
            assert ordner == belege(nutzer[1]) and 0 < budget < zeitplan.WARTENDE_TAKT
    monkeypatch.setattr(zeitplan.nachtragen, "nachlesen", nachlesen)
    assert neu(Uhr(MITTAG))._wartende() == "ok"
    assert folge == ["wartende", "nachlesen"]


def test_gescheiterte_neupruefung_haelt_wartende_belege_nicht_auf(env, lage, monkeypatch):
    app, nutzer, _, _, neu = lage
    con = db.oeffnen(ms.datenbank(env, nutzer[1].id))
    db.schreibe(con, lambda c: c.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('wartende_bis', '\"2026-01-01\"')"))
    con.close()
    monkeypatch.setattr(zeitplan.nachpruefung, "lauf", lambda *a, **k: 1 / 0)
    plan = neu(Uhr(MITTAG))
    assert plan._wartende() == "fehler"
    con = db.oeffnen(ms.datenbank(env, nutzer[1].id))
    assert db.einstellung(con, "wartende_bis") is None
    con.close()


def test_eingang_merkt_sich_versuche_ueber_einen_neustart_und_sagt_was_beiseite_liegt(env, lage, monkeypatch):
    """Eine nur vorübergehend nicht prüfbare Datei bleibt liegen; nach dem dritten Versuch, auch über Neustarts hinweg, nennt der Status sie."""
    import os
    app, nutzer, _, _, neu = lage
    monkeypatch.setattr(zeitplan.annahme.kind, "im_kind",
                        lambda *a, **kw: {"zustand": "abgewiesen", "grund": "nicht prüfbar", "voruebergehend": True})
    eingang = nutzer[0].ordner / "eingang"
    eingang.mkdir()
    datei = eingang / "a.pdf"
    datei.write_bytes(b"%PDF-a")
    os.utime(datei, (MITTAG - 600, MITTAG - 600))
    kopf = ms.kopfzeilen(env)
    with TestClient(app, base_url=BASIS) as c:
        for i in range(3):
            assert datei.exists()
            app.state.zeitplan = plan = neu(Uhr(MITTAG + 61 * i))                     # jedes Mal ein neuer Zeitplan: wie nach einem Neustart
            assert "abgewiesen" not in c.get("/api/status", headers=kopf).json()["eingangsordner"]
            plan.tick()
        assert not datei.exists() and len(list((eingang / "abgewiesen").iterdir())) == 1
        s = c.get("/api/status", headers=kopf)
        assert s.json()["eingangsordner"]["abgewiesen"] == 1 and "a.pdf" not in s.text
        assert "abgewiesen" not in c.get("/api/status", headers=ms.kopfzeilen(env, nutzer="zweit")).json()["eingangsordner"]

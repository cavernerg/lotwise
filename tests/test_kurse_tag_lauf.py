"""Kurse tagsüber im Zeitplan und in den Kursregeln: Takt, Meldung mit Kurs, Platz, Uhrzeit und Verzögerung, abends nichts doppelt,
Schlusskurse unberührt, ohne Bestätigung keine Anfrage. Quelle und Netz als Attrappe, alles erfunden."""
import dataclasses
import hashlib
import json
import threading

import pytest

from lotwise.betrieb import zeitplan
from lotwise.kurse.tag import deutsche_boerse, lauf, zustimmung
from lotwise.meldungen import db as mdb, melder
from tests.muster import depot as muster
from tests.test_kurse_tag import konto_an, papier_mit_regel, tag, um, zeile  # noqa: F401
from tests.test_meldungen_daten import _ausgang, _weg, lage  # noqa: F401
from tests.test_meldungen_kurs import MIO, NORD, WEST, _kurs, _regel, _tag


def handel(t, preis, isin=NORD, platz="Tradegate", vor=900, weiter=1200):
    """Zwei Takte später: Handel vor einer Viertelstunde, ein Lauf. Gibt die Zahl neuer Anlässe dieses Laufs."""
    t.uhr_test.t += weiter
    vorher = len(_ausgang(t.konto))
    t.quelle.setze(platz, isin, preis, t.uhr_test.t - vor)
    assert t.lauf() == "ok"
    return len(_ausgang(t.konto)) - vorher


def abend(t, kurs, n=0):
    """Schlusskurs des Tages n und der Lauf danach."""
    _kurs(t.dcon, 1, n, kurs)
    t.uhr_test.t = um(_tag(n), "23:20")
    t.m.anstossen("kurse")
    assert t.m.lauf() == "ok"
    t.abend(um(_tag(n), "23:15"))


def ersetze(t, art, **parameter):
    con = mdb.oeffnen(t.konto)
    con.execute("DELETE FROM regel")
    con.close()
    return t.m.regel_anlegen(t.konto, art, ziel="papier", ziel_id=NORD, parameter=parameter)


# --- Auswertung ---
def test_marke_meldet_mit_kurs_platz_uhrzeit_und_verzoegerung(tag):  # noqa: F811
    m, bote = tag.m, tag.m.bote
    assert handel(tag, 104.9) == 0 and handel(tag, 105.3) == 1
    tag.uhr_test.t += 600
    assert m.senden_lauf() == "ok" and bote.aufrufe == 1
    assert "Erfundene ZZ00NORD0001 über deiner Marke 105,00 €: Kurs 105,30 € um 12:25 am 16.12.2026 (Tradegate, 15 Minuten verzögert)." in bote.gesendet[0][2]
    assert _regel(tag.konto, 1)["letzter_wert"] is None      # ohne Platz und Uhrzeit nirgends zu zeigen


def test_kurs_pendelt_tagsueber_eine_meldung_und_abends_keine_zweite(tag):  # noqa: F811
    assert [handel(tag, k) for k in (105.0, 104.0, 105.4, 103.0, 106.0)] == [1, 0, 0, 0, 0]
    abend(tag, 105.5)
    tag.m.anstossen("kurse")
    tag.m.lauf()
    assert [a for a, *_ in _ausgang(tag.konto)] == ["marke:1"] and _regel(tag.konto, 1)["zustand"] == "ausgeloest"


def test_auswertung_mitten_am_tag_setzt_mit_dem_vortageskurs_nicht_zurueck(tag):  # noqa: F811
    assert handel(tag, 105.5) == 1
    assert tag.m.auswerten(tag.konto) == 0                   # etwa nach einem neuen Beleg: letzter Schlusskurs 100
    assert _regel(tag.konto, 1)["zustand"] == "ausgeloest" and handel(tag, 105.6) == 0


def test_abends_unter_dem_abstand_ist_die_regel_wieder_scharf(tag):  # noqa: F811
    assert handel(tag, 105.5) == 1
    abend(tag, 101.0)
    assert _regel(tag.konto, 1)["zustand"] == "scharf"
    tag.uhr_test.t = um(_tag(1), "10:00")
    assert handel(tag, 105.5) == 1 and [a for a, *_ in _ausgang(tag.konto)] == ["marke:1", "marke:2"]


def test_einmalige_regel_ist_nach_der_meldung_tagsueber_erledigt(tag):  # noqa: F811
    con = mdb.oeffnen(tag.konto)
    con.execute("UPDATE regel SET einmalig = 1")
    con.close()
    assert handel(tag, 105.5) == 1 and _regel(tag.konto, 1)["zustand"] == "erledigt"
    vorher = len(tag.anfragen)
    tag.uhr_test.t += 600
    assert tag.lauf() == "nichts" and len(tag.anfragen) == vorher


def test_tagesveraenderung_gegen_den_letzten_schlusskurs_einmal_je_tag(tag):  # noqa: F811
    ersetze(tag, "kurs_tag", prozent=5)
    assert [handel(tag, k) for k in (104.0, 94.5, 94.0)] == [0, 1, 0]
    (schluessel, _, f), = _ausgang(tag.konto)
    assert schluessel == "tag:2026-12-16" and f["prozent"] == -5.5 and f["tagsueber"]
    abend(tag, 93.0)
    assert len(_ausgang(tag.konto)) == 1


def test_abstand_zum_hoechsten_schlusskurs(tag):  # noqa: F811
    _kurs(tag.dcon, 1, -5, 120.0)
    ersetze(tag, "kurs_hoch_abstand", prozent=20)
    assert [handel(tag, k) for k in (97.0, 95.9, 95.0)] == [0, 1, 0]
    f = _ausgang(tag.konto)[0][2]
    assert f["hoch_datum"] == _tag(-5) and f["prozent"] == pytest.approx(20.083333)


@pytest.mark.parametrize("fall", ["frage", "massnahme", "handel_vor_regel", "alt", "nachlauf", "zurueckgespielt", "still"])
def test_was_abends_ruht_oder_wartet_meldet_auch_tagsueber_nicht(tag, fall):  # noqa: F811
    c, vor, weiter = tag.dcon, 900, 1200
    if fall == "frage":
        c.execute("INSERT INTO pruefpunkt(art, schluessel, papier_id, text, erstellt) VALUES ('kapitalmassnahme', 'x', 1, 'Frage', '2026-12-16T08:00:00')")
    elif fall == "massnahme":
        zwei = muster.papier(c, WEST, "Erfundene West")
        muster.roh(c, "abspaltung", _tag(0), 1, gegen_papier_id=zwei, stueck_e6=MIO, netto_ct=0)
    elif fall == "handel_vor_regel":
        vor = 1600
    elif fall == "alt":
        vor, weiter = 46 * 60, 3600
    elif fall == "nachlauf":
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('wartende_bis', '5')")
    else:
        con = mdb.oeffnen(tag.konto)
        if fall == "zurueckgespielt":
            mdb.schreibe(con, lambda x: mdb.setze_einstellung(x, "neuer_grundstand", True))
        else:
            con.execute("UPDATE regel SET merk = json_set(merk, '$.still', '2026-12-16')")
        con.close()
    vorher = _regel(tag.konto, 1)
    assert handel(tag, 106.0, vor=vor, weiter=weiter) == 0
    assert _regel(tag.konto, 1) == vorher


def test_pause_die_vorbei_ist_gilt_auch_tagsueber_als_vorbei(tag):  # noqa: F811
    con = mdb.oeffnen(tag.konto)
    con.execute("UPDATE regel SET zustand = 'pausiert', zustand_vor = 'scharf', pause_bis = '2026-12-16T11:05:00Z'")
    con.close()
    tag.uhr_test.t += 60
    assert tag.lauf() == "nichts" and tag.anfragen == []
    assert handel(tag, 105.5) == 1


def test_nur_die_eigenen_regeln_und_der_eigene_kurs_je_konto(tag):  # noqa: F811
    m, (a, b), dcons = tag.m, tag.alle, tag.dcons
    papier_mit_regel(m, b, dcons["zweit"])
    konto_an(b)
    assert handel(tag, 105.5) == 1 and len(_ausgang(b)) == 1 and [p for p, _ in tag.quelle.aufrufe] == ["Tradegate"]


def test_zwei_auswertungen_zugleich_melden_einmal(tag, monkeypatch):  # noqa: F811
    """Der Lauf jeder Minute und der tagsüber lesen nie denselben Zustand und schreiben dann nacheinander."""
    a, drin, weiter = melder.AUSLOESER["kurs_marke"], threading.Event(), threading.Event()

    def langsam(*x):
        drin.set()
        weiter.wait(10)
        return a.pruefe(*x)
    monkeypatch.setitem(melder.AUSLOESER, "kurs_marke", dataclasses.replace(a, pruefe=langsam))
    f = threading.Thread(target=tag.m.auswerten, args=(tag.konto,))
    f.start()
    assert drin.wait(10)
    g = threading.Thread(target=handel, args=(tag, 105.5))
    g.start()
    g.join(1)
    weiter.set()
    f.join(20)
    g.join(20)
    assert len(_ausgang(tag.konto)) == 1 and _regel(tag.konto, 1)["zustand"] == "ausgeloest"


def _hash(c, *tabellen):
    return hashlib.sha256(repr([[tuple(z) for z in c.execute(f"SELECT * FROM {t}")] for t in tabellen]).encode()).hexdigest()


def test_ein_ganzer_tag_aendert_am_depot_nichts(tag):  # noqa: F811
    c = tag.dcon
    tabellen = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    vorher = _hash(c, *tabellen)
    tag.uhr_test.t = um(_tag(1), "07:00")
    for i in range(100):
        tag.uhr_test.t += 600
        tag.quelle.setze("Tradegate", NORD, 100 + i % 9, tag.uhr_test.t - 900)
        tag.lauf()
    assert _hash(c, *tabellen) == vorher and "kurs" in tabellen and zeile(tag.konto, "kurs_tag", NORD)


# --- ungewöhnlicher Kurs ---
def test_sprung_ueber_die_grenze_meldet_einmal_je_papier_und_tag_die_regel_loest_nicht_aus(tag):  # noqa: F811
    m = tag.m
    m.regel_anlegen(tag.konto, "kurs_tag", ziel="papier", ziel_id=NORD, parameter={"prozent": 5})
    assert [handel(tag, k) for k in (70.0, 71.0, 69.0, 70.0)] == [0, 1, 0, 0]
    (schluessel, _, f), = _ausgang(tag.konto)
    assert schluessel == "ungewoehnlich:ZZ00NORD0001:2026-12-16" and f["prozent"] == -29
    assert [_regel(tag.konto, i)["ausloesungen"] for i in (1, 2)] == [0, 0] and zeile(tag.konto, "kurs_tag", NORD) is None
    assert m.senden_lauf() == "ok" and m.bote.aufrufe == 1
    text = m.bote.gesendet[0][2]
    assert ("Erfundene ZZ00NORD0001: ungewöhnlicher Kurs, bitte prüfen (-29,0 % zum letzten Schlusskurs): Kurs 71,00 € um 12:25 am 16.12.2026 "
            "(Tradegate, 15 Minuten verzögert).") in text and "Split" in text
    tag.uhr_test.t = um(_tag(1), "10:00")
    assert [handel(tag, k) for k in (70.0, 71.0)] == [0, 1]


@pytest.mark.parametrize("folge", [(70.0, 101.0, 70.0), (70.0, 130.0), (70.0, None, None)])
def test_ein_einzelner_ausreisser_meldet_nicht(tag, folge):  # noqa: F811
    for k in folge:
        if k is None:                                        # kein neuer Handel: derselbe wie eben bestätigt nichts
            tag.uhr_test.t += 600
            tag.lauf()
        else:
            assert handel(tag, k) == 0
    assert _ausgang(tag.konto) == []


def test_ungewoehnlicher_kurs_geht_an_die_meldewege_aller_kursregeln_des_papiers(tag):  # noqa: F811
    m, n = tag.m, tag.konto
    _weg(m, n), _weg(m, n)
    con = mdb.oeffnen(n)
    _, zweiter, dritter = [r[0] for r in con.execute("SELECT id FROM meldeweg ORDER BY id")]
    con.execute("DELETE FROM regel")
    for w in (zweiter, dritter):
        m.regel_anlegen(n, "kurs_tag", ziel="papier", ziel_id=NORD, parameter={"prozent": 5}, wege=(w,))
    handel(tag, 70.0)
    assert handel(tag, 70.5) == 1
    assert {r[0] for r in con.execute("SELECT weg_id FROM zustellung")} == {zweiter, dritter}
    con.close()


@pytest.mark.parametrize("pausiert,gesendet", [("id = 1", 1), ("1", 0)])
def test_ungewoehnlicher_kurs_verfaellt_erst_ohne_laufende_kursregel(tag, pausiert, gesendet):  # noqa: F811
    tag.m.regel_anlegen(tag.konto, "kurs_tag", ziel="papier", ziel_id=NORD, parameter={"prozent": 5})
    handel(tag, 70.0)
    assert handel(tag, 70.5) == 1
    con = mdb.oeffnen(tag.konto)
    con.execute(f"UPDATE regel SET zustand = 'pausiert' WHERE {pausiert}")
    con.close()
    tag.uhr_test.t += 600
    assert tag.m.senden_lauf() == "ok" and tag.m.bote.aufrufe == gesendet


@pytest.mark.parametrize("art,daten", [("kapitalmassnahme", {"datum": "2026-12-16", "z": 5, "n": 4}),
                                       ("bestand_abweichung", {"ursache": "U1", "vorschlag": {"art": "split", "verh_z": 5, "verh_n": 4}})])
def test_solange_ein_split_vorgeschlagen_ist_ruht_die_regel_tagsueber(tag, art, daten):  # noqa: F811
    """Ein Split 5:4 sieht aus wie ein Rückgang um genau 20 % und bleibt damit unter der Grenze."""
    ersetze(tag, "kurs_tag", prozent=5)
    tag.dcon.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten, erstellt) VALUES (?, 'split', 'x', 1, 'Split?', ?, "
                     "'2026-12-16T08:00:00')", (art, json.dumps(daten)))
    assert [handel(tag, k) for k in (80.0, 70.0, 70.0)] == [0, 0, 0] and tag.regel_stand(tag.konto).popitem()[1]["stand"] == "frage"
    tag.dcon.execute("UPDATE pruefpunkt SET status = 'erledigt'")
    assert handel(tag, 80.0) == 1


# --- Zeitplan ---
@pytest.fixture
def plan(tag, monkeypatch):  # noqa: F811
    """Der ganze Zeitplan mit der echten Quelle; netz zählt jede Anfrage und antwortet nie."""
    netz = []

    def nie(url, **kw):
        netz.append(url)
        raise deutsche_boerse.Abruffehler("netz")

    def neu(e=None):
        tag.m.app.state.meldungen = None
        p = zeitplan.Zeitplan(tag.m.app, env=e or {}, jetzt=tag.uhr_test, nutzer_liste=lambda: tag.alle, netz=lambda url: b"",
                              netz_tag=nie, schlafen=lambda s: None, synchron=True)
        p.anfragen = netz
        return p
    monkeypatch.setattr(zeitplan.quellen, "lauf_alle", lambda cons, *a, **kw: [{"ergebnis": "ok", "abgebrochen": None, "papiere": 1, "fehlgeschlagen": 0,
                                                                                "ausgelassen": 0} for _ in cons])
    return neu


def _stunden(p, uhr, n):
    for _ in range(6 * n):
        uhr.t += 600
        p.tick()


def test_ohne_bestaetigung_geht_im_ganzen_zeitplan_keine_anfrage_hinaus(tag, plan):  # noqa: F811
    p = plan()                                               # eingeschaltetes Konto, scharfe Regel, nur die Bestätigung fehlt der echten Quelle
    _stunden(p, tag.uhr_test, 24)
    assert p.gestartet["kurse_tag"] > 100 and p.anfragen == []
    zustimmung.setzen(tag.m.app.state.konten, deutsche_boerse, None, tag.uhr_test.t)
    _stunden(p, tag.uhr_test, 2)
    assert p.anfragen and all(u.startswith("https://mfs.deutsche-boerse.com/api/DGAT-") for u in p.anfragen)


@pytest.mark.parametrize("e,da", [({}, True), ({"LOTWISE_KURSE_TAG": "aus"}, False), ({"LOTWISE_MELDUNGEN": "aus"}, False)])
def test_aufgabe_nur_wenn_erlaubt(tag, plan, e, da):  # noqa: F811
    p = plan(e)
    assert ("kurse_tag" in p._aufgaben) is da
    zustimmung.setzen(tag.m.app.state.konten, deutsche_boerse, None, tag.uhr_test.t)
    p.tick()
    assert bool(p.anfragen) is da


def test_takt_aus_der_umgebung(plan):
    assert plan()._takt["kurse_tag"] == 600 and plan({"LOTWISE_KURSE_TAG_TAKT": "900"})._takt["kurse_tag"] == 900
    with pytest.raises(ValueError, match="LOTWISE_KURSE_TAG_TAKT"):
        plan({"LOTWISE_KURSE_TAG_TAKT": "oft"})


def test_der_kurslauf_am_abend_leert_die_kurse_tagsueber_das_nachholen_nicht(tag, plan):  # noqa: F811
    handel(tag, 104.0)
    p = plan()
    p._start["kurse"] = tag.uhr_test.t
    p._kurse()                                               # so ruft ihn auch das Nachholen
    assert zeile(tag.konto, "kurs_tag", NORD)
    p.tick()                                                 # merkt sich den Termin von gestern
    tag.uhr_test.t = um(_tag(0), "23:16")
    p.tick()
    assert zeile(tag.konto, "kurs_tag", NORD) is None and zeile(tag.konto, "quellplatz", NORD)["platz"] == "Tradegate"


@pytest.mark.parametrize("art,parameter,erwartet", [
    ("kurs_marke", {"marke": 105, "richtung": "ueber"}, "marke:1"), ("kurs_tag", {"prozent": 5}, "tag:2026-12-16"),
    ("kurs_hoch_abstand", {"prozent": 5}, None)])
def test_ein_kurs_vom_mittag_beendet_die_pruefung_nicht(tag, art, parameter, erwartet):  # noqa: F811
    """Das Nachholen nach einem Import speichert mittags schon einen Wert für heute, auch bevor eine Regel angelegt wird."""
    _kurs(tag.dcon, 1, 0, 101.0)
    ersetze(tag, art, **parameter)
    assert tag.m.auswerten(tag.konto) == 0
    if erwartet:
        assert handel(tag, 106.0) == 1 and [a for a, *_ in _ausgang(tag.konto)] == [erwartet]
        assert _ausgang(tag.konto)[0][2].get("prozent", 6) == 6      # gegen den Schlusskurs von gestern
    else:
        assert handel(tag, 94.0) == 1


def test_ein_kurs_vom_mittag_verschiebt_die_grenze_fuer_ausreisser_nicht(tag):  # noqa: F811
    _kurs(tag.dcon, 1, 0, 60.0)
    assert handel(tag, 104.0) == 0 and zeile(tag.konto, "kurs_tag", NORD)["preis"] == 104.0


def test_nach_dem_kurslauf_am_abend_ist_fuer_heute_schluss(tag, plan):  # noqa: F811
    zustimmung.setzen(tag.m.app.state.konten, deutsche_boerse, None, tag.uhr_test.t)
    p, uhr = plan({"LOTWISE_ZEIT_KURSE": "18:00"}), tag.uhr_test
    p.tick()
    p._start["kurse"] = uhr.t
    p._kurse()                                               # nachgeholt am Mittag: zählt nicht
    uhr.t += 700
    vorher = len(p.anfragen)
    p.tick()
    assert len(p.anfragen) > vorher
    uhr.t = um(_tag(0), "18:01")
    p.tick()
    vorher = len(p.anfragen)
    _stunden(p, uhr, 4)
    assert len(p.anfragen) == vorher and plan({"LOTWISE_ZEIT_KURSE": "18:00"}).kurse_tag.lauf() == "geschlossen"
    uhr.t = um(_tag(1), "10:00")
    p.tick()
    assert len(p.anfragen) > vorher


@pytest.mark.parametrize("uhrzeit", ["23:15", "02:00", "10:00"])
def test_ein_kurslauf_fuer_gestern_beendet_den_heutigen_tag_nicht(tag, plan, uhrzeit):  # noqa: F811
    zustimmung.setzen(tag.m.app.state.konten, deutsche_boerse, None, tag.uhr_test.t)
    p, uhr = plan({"LOTWISE_ZEIT_KURSE": uhrzeit}), tag.uhr_test
    p.tick()                                                 # Mittwoch 12:00, danach war Lotwise aus
    uhr.t = um(_tag(1), "10:05")
    vorher = p.gestartet["kurse"]
    p.tick()
    assert p.gestartet["kurse"] == vorher + 1 and p.zaehler["kurse"]
    anfragen = len(p.anfragen)
    _stunden(p, uhr, 2)
    assert len(p.anfragen) > anfragen


def test_lehnt_die_quelle_am_abend_ab_ist_er_noch_nicht_gelaufen(tag, plan, monkeypatch):  # noqa: F811
    zustimmung.setzen(tag.m.app.state.konten, deutsche_boerse, None, tag.uhr_test.t)
    p, uhr = plan({"LOTWISE_ZEIT_KURSE": "18:00"}), tag.uhr_test
    p.tick()
    monkeypatch.setattr(zeitplan.quellen, "lauf_alle", lambda cons, *a, **kw: [{"ergebnis": "fehler", "abgebrochen": "429", "papiere": 0,
                                                                                "fehlgeschlagen": 0, "ausgelassen": 1} for _ in cons])
    uhr.t = um(_tag(0), "18:01")
    p.tick()
    vorher = len(p.anfragen)
    uhr.t += 700
    p.tick()
    assert len(p.anfragen) > vorher


def test_scheitert_die_quelle_prueft_der_abend(tag):  # noqa: F811
    tag.quelle.fehler = {"Tradegate": "429"}
    tag.lauf()
    abend(tag, 106.0)
    (_, _, f), = _ausgang(tag.konto)
    assert "tagsueber" not in f and f["kurs"] == 106.0


def test_log_ohne_papier_kurs_und_adresse(tag, caplog):  # noqa: F811
    with caplog.at_level("DEBUG"):
        handel(tag, 105.37)
    assert caplog.text and not any(x in caplog.text for x in (NORD, "Erfundene", "105.37", "105,37", "https"))
    assert lauf.log.name.startswith("lotwise")


def test_zuruecknehmen_mitten_im_lauf_haelt_sofort_an(tag):  # noqa: F811
    """Der erste Platz ist gefragt, da nimmt der Verwalter die Bestätigung zurück: Der nächste wird nicht mehr gefragt."""
    anfragen = []

    def netz(url):
        anfragen.append(url)
        zustimmung.zuruecknehmen(tag.m.app.state.konten, tag.quelle)
    tag._netz = netz
    tag.uhr_test.t += 1200
    assert tag.lauf() == "ohne_zustimmung" and len(anfragen) == 1
    assert all(p["fehler"] == 0 for p in tag._stand["plaetze"].values())

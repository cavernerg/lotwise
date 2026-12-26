"""Auslöser der Gruppe Daten: Beleg eingetragen, neue Frage, Abgleich, Kurse veraltet, Kurslauf und Sicherung gescheitert.
Altbestand meldet nie (Grundstand bzw. Zeitspalte), ein Import mit Nachlauf ergibt eine Nachricht je Meldeweg, die
Neuprüfung nach einem Update meldet keine alten Belege und sammelt neue Fragen. Leeres Depot, alle Daten erfunden."""
import datetime as dt
import hashlib
import json
import zoneinfo

import pytest

import muster_server as ms
from lotwise import db
from lotwise.einlesen import pruefliste
from lotwise.meldungen import db as mdb, melder, texte
from lotwise.web.schutz import Nutzer
from tests.attrappen_bote import BoteAttrappe
from tests.muster import depot as muster

BASIS = "https://depot.muster.test"
BERLIN = zoneinfo.ZoneInfo("Europe/Berlin")
START = dt.datetime(2026, 12, 16, 12, 0, tzinfo=BERLIN).timestamp()


class Uhr:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def _utc(t, z=False):
    return dt.datetime.fromtimestamp(t, dt.UTC).strftime("%Y-%m-%dT%H:%M:%S") + ("Z" if z else "")


@pytest.fixture
def lage(tmp_path):
    env = ms.umgebung(tmp_path, basis_url=BASIS, muster=False)
    app = ms.app(env)
    nutzer = [Nutzer(n, n, n == "muster", app.state.konfig.pfad / "nutzer" / n) for n in ms.NUTZER]
    uhr, bote = Uhr(START), BoteAttrappe()
    m = melder.Melder(app, env={}, jetzt=uhr, bote=bote, nutzer_liste=lambda: nutzer, gesperrt=lambda: set(), warten=lambda *a: 0)
    dcon = {n.id: db.oeffnen(ms.datenbank(env, n.id)) for n in nutzer}
    yield m, nutzer, uhr, bote, dcon
    for c in dcon.values():
        c.close()


def _weg(m, n, stufe="prozente"):
    con = mdb.oeffnen(n)
    s = m.schluessel()
    mdb.schreibe(con, lambda c: melder.weg_anlegen(c, n.id, s, "ntfy", f"ntfys://erfunden_{n.id}", "Weg", stufe, m.jetzt_text()))
    con.close()


def _ausgang(n, zustand=None):
    con = mdb.oeffnen(n)
    try:
        sql = "SELECT anlass, zustand, fakten FROM ausgang" + (" WHERE zustand = ?" if zustand else "") + " ORDER BY id"
        return [(a, z, json.loads(f)) for a, z, f in con.execute(sql, (zustand,) if zustand else ())]
    finally:
        con.close()


_n = [0]


def _roh(c, fn):
    """Wie ein Schreibvorgang (Datenstand + 1), aber ohne die Nachbewertung: die erfundenen Zeilen sollen bleiben, wie sie
    sind (die Selbstkontrolle stellte zu Belegen ohne Buchung sonst eigene Fragen)."""
    c.execute("BEGIN IMMEDIATE")
    fn(c)
    c.execute("UPDATE einstellung SET wert = CAST(wert AS INTEGER) + 1 WHERE schluessel = 'datenstand'")
    c.execute("COMMIT")


def _dokument(c, zustand="gebucht", eingang=None):
    _n[0] += 1
    return c.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle, zustand, belegart, eingang) VALUES (?,?,?,?,?,?,?)",
                     (hashlib.sha256(str(_n[0]).encode()).hexdigest(), f"d{_n[0]}.pdf", f"d{_n[0]}.pdf", "upload", zustand, "kauf",
                      eingang or _utc(START))).lastrowid


def _frage(c, erstellt, papier_id=None):
    _n[0] += 1
    return c.execute("INSERT INTO pruefpunkt(art, schluessel, papier_id, text, erstellt) VALUES ('beleg_fehlt', ?, ?, 'Frage', ?)",
                     (f"probe:{_n[0]}", papier_id, erstellt)).lastrowid


def test_neue_frage_nur_wenn_jemand_antworten_muss(lage):
    """Was sich von selbst löst, zählt nirgends als offene Frage und meldet sich auch nicht; wird daraus eine echte Frage, dann schon."""
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    _weg(m, n)
    m.regel_anlegen(n, "pruefpunkt_neu")
    uhr.t += 60
    fragen = [_frage(c, _utc(uhr.t)) for _ in pruefliste.HINTERGRUND]
    for i, unterart in zip(fragen, pruefliste.HINTERGRUND):
        c.execute("UPDATE pruefpunkt SET unterart = ? WHERE id = ?", (unterart, i))
    assert pruefliste.wartend(c) == len(fragen) and m.auswerten(n) == 0
    echt = _frage(c, _utc(uhr.t))
    c.execute("UPDATE pruefpunkt SET unterart = 'luecke' WHERE id = ?", (fragen[0],))
    assert m.auswerten(n) == 2
    assert {a for a, _, _ in _ausgang(n, "wartet")} == {f"pruefpunkt:{i}:{_utc(uhr.t)}" for i in (fragen[0], echt)}


def test_regel_neu_altbestand_meldet_nichts(lage):
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    alt = [_dokument(c), _dokument(c, "pruefung")]                  # der zweite ist noch nicht gebucht
    pid = muster.papier(c, "ZZ00NORD0001", "Erfundene Nord AG")
    c.execute("INSERT INTO abgleich(depot_id, stichtag, papier_id, bank_e6, app_e6, status) VALUES ('eigen', '2026-12-01', ?, 1, 1, 'ok')", (pid,))
    _frage(c, _utc(START - 3600))
    _weg(m, n)
    for art in ("beleg_gebucht", "pruefpunkt_neu", "abgleich"):
        m.regel_anlegen(n, art)
    assert {a for a, z, _ in _ausgang(n, "grundstand")} == {f"dokument:{alt[0]}:{_utc(START)}", "abgleich:eigen:2026-12-01"}
    uhr.t += 60
    assert m.auswerten(n) == 0
    neu = _dokument(c, eingang=_utc(uhr.t))
    frage = _frage(c, _utc(uhr.t))
    c.execute("INSERT INTO abgleich(depot_id, stichtag, papier_id, bank_e6, app_e6, status) VALUES ('eigen', '2026-12-15', ?, 1, 2, 'abweichung')", (pid,))
    assert m.auswerten(n) == 3
    assert [(a, z) for a, z, _ in _ausgang(n, "wartet")] == [(f"dokument:{neu}:{_utc(uhr.t)}", "wartet"),
                                                            (f"pruefpunkt:{frage}:{_utc(uhr.t)}", "wartet"),
                                                            ("abgleich:eigen:2026-12-15", "wartet")]
    fakten = {a: f for a, _, f in _ausgang(n, "wartet")}
    assert fakten["abgleich:eigen:2026-12-15"]["abweichungen"] == 1 and fakten[f"dokument:{neu}:{_utc(uhr.t)}"]["beleg"] == "kauf"
    assert m.auswerten(n) == 0


def _gebucht(c, dok, erstellt):
    """Der Beleg ist jetzt gebucht: Buchung mit Bezug und Zustand, wie es das Einlesen tut."""
    b = c.execute("INSERT INTO buchung(depot_id, art, unterart, datum, brutto_ct, netto_ct, quelle, erstellt) "
                  "VALUES ('eigen', 'gebuehr', 'depot', '2026-12-01', 100, 100, 'import', ?)", (erstellt,)).lastrowid
    c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle) VALUES (?, ?, 'haupt')", (b, dok))
    c.execute("UPDATE dokument SET zustand = 'gebucht' WHERE id = ?", (dok,))
    return b


@pytest.mark.parametrize("alter_tage", [0, 90])
def test_beleg_der_beim_anlegen_noch_offen_war_meldet_sobald_er_gebucht_ist(lage, alter_tage):
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    offen = _dokument(c, "pruefung", eingang=_utc(START - alter_tage * 86400))
    _weg(m, n)
    m.regel_anlegen(n, "beleg_gebucht")
    uhr.t += 60
    assert m.auswerten(n) == 0
    _gebucht(c, offen, _utc(uhr.t))
    assert m.auswerten(n) == 1 and m.auswerten(n) == 0


def test_neu_gebuchte_alte_belege_melden_auch_nach_dem_aufraeumen_nicht(lage):
    """Eine Neuprüfung legt zu einem längst gebuchten Beleg eine neue Buchung an: weder ein Beleg aus dem Grundstand noch ein
    früher gemeldeter, dessen Meldung schon aus dem Verlauf gelöscht ist, meldet sich noch einmal."""
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    alt = _dokument(c, "pruefung")
    b1 = _gebucht(c, alt, _utc(START))
    _weg(m, n)
    m.regel_anlegen(n, "beleg_gebucht")
    uhr.t += 60
    neu = _dokument(c, "pruefung", eingang=_utc(uhr.t))
    b2 = _gebucht(c, neu, _utc(uhr.t))
    assert m.auswerten(n) == 1
    uhr.t += 300
    m.senden_lauf()
    uhr.t += 500 * 86400
    assert m.termine() == "ok"                                     # räumt den Verlauf auf
    con = mdb.oeffnen(n)
    assert con.execute("SELECT count(*) FROM sendung").fetchone()[0] == con.execute("SELECT count(*) FROM zustellung").fetchone()[0] == 0
    con.close()
    assert _ausgang(n, "gebuendelt") == []
    for dok, b in ((alt, b1), (neu, b2)):
        c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ?", (b,))
        _gebucht(c, dok, _utc(uhr.t))
    assert m.auswerten(n) == 0


def test_wiederverwendete_nummer_meldet_trotzdem(lage):
    """Die Kennungen im Depot sind ohne AUTOINCREMENT: wird die jüngste gemeldete Frage (oder der jüngste Beleg) gelöscht,
    bekommt die nächste dieselbe Nummer. Sie ist trotzdem neu."""
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    _weg(m, n)
    m.regel_anlegen(n, "pruefpunkt_neu")
    m.regel_anlegen(n, "beleg_gebucht")
    uhr.t += 60
    f1, d1 = _frage(c, _utc(uhr.t)), _dokument(c, eingang=_utc(uhr.t))
    assert m.auswerten(n) == 2 and m.auswerten(n) == 0
    c.execute("DELETE FROM pruefpunkt WHERE id = ?", (f1,))
    c.execute("DELETE FROM dokument WHERE id = ?", (d1,))
    uhr.t += 120
    assert _frage(c, _utc(uhr.t)) == f1 and _dokument(c, eingang=_utc(uhr.t)) == d1
    assert m.auswerten(n) == 2 and m.auswerten(n) == 0


def test_nur_dinge_der_letzten_30_tage(lage):
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    _weg(m, n)
    m.regel_anlegen(n, "beleg_gebucht")
    m.regel_anlegen(n, "abgleich")
    pid = muster.papier(c, "ZZ00NORD0001", "Erfundene Nord AG")
    uhr.t += 60
    _dokument(c, eingang=_utc(START - 40 * 86400))                 # nach dem Anlegen hereingekommen, aber alter Eingang
    c.execute("INSERT INTO abgleich(depot_id, stichtag, papier_id, bank_e6, app_e6, status) VALUES ('eigen', '2026-10-01', ?, 1, 1, 'ok')", (pid,))
    assert m.auswerten(n) == 0


def test_import_mit_nachlauf_ergibt_eine_nachricht_je_meldeweg(lage):
    """300 Belege und 4 neue Fragen, solange der Nachlauf läuft: nichts; danach eine Sammelmeldung je Meldeweg."""
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    _weg(m, n)
    _weg(m, n, "hinweis")
    m.regel_anlegen(n, "beleg_gebucht")
    m.regel_anlegen(n, "pruefpunkt_neu")
    uhr.t += 60

    def importieren(c):
        c.execute("INSERT INTO einstellung VALUES ('wartende_bis', ?)", (json.dumps(_utc(uhr.t + 600)),))
        for _ in range(300):
            _dokument(c, eingang=_utc(uhr.t))
        for _ in range(4):
            _frage(c, _utc(uhr.t))
    _roh(c, importieren)
    m.anstossen("kurse")
    m.lauf()
    uhr.t += 300
    m.senden_lauf()
    assert _ausgang(n, "wartet") == [] and bote.aufrufe == 0
    _roh(c, lambda c: c.execute("DELETE FROM einstellung WHERE schluessel = 'wartende_bis'"))
    uhr.t += 61
    m.lauf()
    m.lauf()
    uhr.t += 61
    m.lauf()
    uhr.t += 300
    m.senden_lauf()
    uhr.t += 3600
    m.senden_lauf()
    assert bote.aufrufe == 2
    texte = sorted(t for _, _, t in bote.gesendet)
    assert texte[0].startswith("300 Belege eingetragen, 4 neue Fragen.") and texte[1].startswith("Lotwise: 304 neue Meldungen.")


def test_neupruefung_nach_update_meldet_keine_alten_belege_und_sammelt_neue_fragen(lage):
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    alt = [_dokument(c) for _ in range(5)]
    _weg(m, n)
    m.regel_anlegen(n, "beleg_gebucht")
    m.regel_anlegen(n, "pruefpunkt_neu")
    uhr.t += 60
    assert m.auswerten(n) == 0
    from lotwise.einlesen import nachpruefung
    # bisher lief die ältere Fassung: Depot und Meldungen kennen sie; nach dem Update ist die Neuprüfung fällig
    c.execute("INSERT OR REPLACE INTO einstellung VALUES ('regeln_fassung', ?)", (str(nachpruefung.REGELN_FASSUNG - 1),))
    mc = mdb.oeffnen(n)
    mdb.schreibe(mc, lambda x: mdb.setze_einstellung(x, "regeln_fassung", nachpruefung.REGELN_FASSUNG - 1))
    mc.close()
    assert m.auswerten(n) == 0                                     # Neuprüfung fällig: Gruppe Daten wartet

    def neupruefung(c):                                            # bucht alte Belege neu, stellt drei neue Fragen
        c.executemany("UPDATE dokument SET zustand = 'gebucht' WHERE id = ?", [(i,) for i in alt])
        for _ in range(3):
            _frage(c, _utc(uhr.t))
        c.execute("INSERT OR REPLACE INTO einstellung VALUES ('regeln_fassung', ?)", (str(nachpruefung.REGELN_FASSUNG),))
    _roh(c, neupruefung)
    assert m.auswerten(n) == 3
    assert all(a.startswith("pruefpunkt:") and f["nach_update"] for a, _, f in _ausgang(n, "wartet"))
    uhr.t += 300
    m.senden_lauf()
    assert bote.aufrufe == 1 and bote.gesendet[0][2].startswith("Nach dem Update: 3 neue Fragen.")


def test_frage_zu_vergleichsindex_ist_unsichtbar(lage):
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    _weg(m, n)
    m.regel_anlegen(n, "pruefpunkt_neu")
    from lotwise.web.app import oeffne
    oeffne(m.app, n).close()                                       # beim ersten Öffnen entstehen die Vergleichsindizes
    idx = c.execute("SELECT id FROM papier WHERE ist_index = 1 LIMIT 1").fetchone()
    assert idx, "Vergleichsindizes fehlen im leeren Depot"
    uhr.t += 60
    _frage(c, _utc(uhr.t), idx[0])
    assert m.auswerten(n) == 0


def _kurs(c, pid, datum, kurs=10.0):
    c.execute("INSERT OR REPLACE INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, ?, 'yahoo', ?, 'EUR', 'ok')",
              (pid, datum, kurs))


def test_kurse_veraltet_meldet_einmal_und_setzt_zurueck(lage):
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    a = muster.papier(c, "ZZ00NORD0001", "Nord", kursquelle="yahoo", symbol="NORD.X")
    b = muster.papier(c, "ZZ00SUED0001", "Süd", kursquelle="yahoo", symbol="SUED.X")
    for pid in (a, b):
        muster.roh(c, "kauf", "2026-11-02", pid, stueck_e6=1_000_000, netto_ct=1000)
    heute = dt.date(2026, 12, 16)                                # Tag von START
    vor = lambda tage: (heute - dt.timedelta(tage)).isoformat()
    _kurs(c, a, vor(1))
    _kurs(c, b, vor(14))
    _weg(m, n)
    m.regel_anlegen(n, "kurse_veraltet")
    assert m.auswerten(n, "kurse") == 1 and m.auswerten(n, "kurse") == 0
    assert [(x, f["anzahl"]) for x, _, f in _ausgang(n, "wartet")] == [("marke:1", 1)]
    _kurs(c, b, vor(0))
    assert m.auswerten(n, "kurse") == 0
    con = mdb.oeffnen(n)
    assert con.execute("SELECT zustand FROM regel").fetchone()[0] == "scharf"
    con.close()
    uhr.t += 5.5 * 86400                                         # die Quelle liefert für a nichts mehr
    _kurs(c, b, vor(-5))
    assert m.auswerten(n, "kurse") == 1
    assert [x for x, _, _ in _ausgang(n, "wartet")] == ["marke:1", "marke:2"]


def test_kurslauf_gescheitert_einmal_je_tag(lage):
    m, nutzer, uhr, bote, dcon = lage
    n = nutzer[0]
    _weg(m, n)
    m.regel_anlegen(n, "kurslauf_fehler")
    m.kurslauf_ergebnis = {"muster": "ok", "zweit": "fehler"}
    assert m.auswerten(n, "kurse") == 0
    m.kurslauf_ergebnis = {"muster": "fehler"}
    assert m.auswerten(n) == 0                                     # nur nach dem Kurslauf
    assert m.auswerten(n, "kurse") == 1 and m.auswerten(n, "kurse") == 0
    assert [x for x, _, _ in _ausgang(n)] == ["kurslauf:2026-12-16"]


def test_sicherung_scheitert_fuer_ein_konto_nur_dieses(lage):
    m, nutzer, uhr, bote, dcon = lage
    for n in nutzer:
        _weg(m, n)
        m.regel_anlegen(n, "sicherung_fehler")
    m.sicherung_ergebnis = [{"ziel": "konten", "art": "konten", "ergebnis": "ok"},
                            {"ziel": "nutzer-muster", "art": "depot", "ergebnis": "ok"},
                            {"ziel": "nutzer-muster", "art": "meldungen", "ergebnis": "ok"},
                            {"ziel": "nutzer-zweit", "art": "depot", "ergebnis": "fehler"}]
    assert m.auswerten(nutzer[0], "sicherung") == 0 and m.auswerten(nutzer[1], "sicherung") == 1
    assert [(x, f["datei"]) for x, _, f in _ausgang(nutzer[1])] == [("sicherung:2026-12-16", "depot")]
    m.sicherung_ergebnis = [{"ziel": "konten", "art": "konten", "ergebnis": "fehler"}]
    uhr.t += 86400
    assert m.auswerten(nutzer[0], "sicherung") == 1 and m.auswerten(nutzer[1], "sicherung") == 0   # nur Verwalter
    assert [(x, f["datei"]) for x, _, f in _ausgang(nutzer[0])] == [("sicherung:konten:2026-12-17", "konten")]


def test_unbekannte_art_wird_abgelehnt(lage):
    m, nutzer, uhr, bote, dcon = lage
    with pytest.raises(melder.Ungueltig):
        m.regel_anlegen(nutzer[0], "gibtsnicht")


def test_gescheiterte_sicherung_der_serverliste_erfahren_die_verwalter(lage):
    m, nutzer, uhr, bote, dcon = lage
    for n in nutzer:
        m.regel_anlegen(n, "sicherung_fehler")
    m.sicherung_ergebnis = [{"ziel": "konten", "art": "konten", "ergebnis": "ok"},
                            {"ziel": "meldungen-server", "art": "meldungen-server", "ergebnis": "fehler"}]
    assert m.auswerten(nutzer[0], "sicherung") == 1 and m.auswerten(nutzer[1], "sicherung") == 0
    (anlass, _, f), = _ausgang(nutzer[0])
    assert anlass == "sicherung:meldungen-server:2026-12-16"
    assert "Liste erlaubter Server" in texte.text("sicherung_fehler", f, "prozente", "")[1]

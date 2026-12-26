"""Kurse tagsüber, Baustein: Ohne bestätigte Bedingungen, ohne eingeschaltetes Konto oder ohne scharfe Kursregel geht keine
Anfrage hinaus. Handelszeiten, Feiertag, Quellplatz, Frische, Grenzen. Quelle und Netz als Attrappe, Uhr eingespritzt, alles erfunden."""
import datetime as dt
import sqlite3
import zoneinfo

import pytest

from lotwise import konten as konten_modul
from lotwise.konten import Einstellungen, Konten
from lotwise.kurse.tag import handelszeiten, lauf, zustimmung
from lotwise.meldungen import db as mdb
from tests.attrappe_tagesquelle import Tagesquelle
from tests.muster import depot as muster
from tests.test_meldungen_daten import START, _weg, lage  # noqa: F401
from tests.test_meldungen_kurs import MIO, NORD, WEST, _kurs, _tag

BERLIN = zoneinfo.ZoneInfo("Europe/Berlin")
PW = "erfundenes langes Passwort"


def um(tag, uhr):
    return dt.datetime.fromisoformat(f"{tag}T{uhr}").replace(tzinfo=BERLIN).timestamp()


def konto_an(n, an=True):
    con = mdb.oeffnen(n)
    mdb.schreibe(con, lambda c: mdb.setze_einstellung(c, "kurse_tag", an))
    con.close()


def zeile(n, tabelle, isin):
    con = mdb.oeffnen(n)
    try:
        r = con.execute(f"SELECT * FROM {tabelle} WHERE isin = ?", (isin,)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def papier_mit_regel(m, n, c, isin=NORD, kurs=100.0, regel=True, **felder):
    pid = muster.papier(c, isin, f"Erfundene {isin}", kursquelle="yahoo", symbol=f"{isin}.X", **felder)
    muster.roh(c, "kauf", _tag(-30), pid, stueck_e6=10 * MIO, netto_ct=100000)
    _kurs(c, pid, -1, kurs)
    if regel:
        m.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=isin, parameter={"marke": 105, "richtung": "ueber"})
    return pid


@pytest.fixture
def tag(lage):  # noqa: F811
    """Alles eingerichtet: Bedingungen bestätigt, Konto eingeschaltet, eine scharfe Kursregel. netz zählt jede Anfrage."""
    m, nutzer, uhr, bote, dcon = lage
    n, c = nutzer[0], dcon["muster"]
    papier_mit_regel(m, n, c)
    _weg(m, n)
    konto_an(n)
    quelle, netz = Tagesquelle(), []
    t = lauf.Tageskurse(m, netz.append, quelle=quelle, schlafen=lambda s: None)
    zustimmung.setzen(m.app.state.konten, quelle, None, uhr.t)
    t.anfragen = netz
    t.uhr_test, t.konto, t.dcon, t.alle, t.dcons = uhr, n, c, nutzer, dcon
    return t


# --- keine Anfrage ohne Grund ---
def test_ohne_bestaetigte_bedingungen_keine_einzige_anfrage(tag):
    zustimmung.zuruecknehmen(tag.m.app.state.konten, tag.quelle)
    for _ in range(100):                                    # ein ganzer Tag
        assert tag.lauf() == "ohne_zustimmung"
        tag.uhr_test.t += 900
    assert tag.anfragen == [] and tag.quelle.aufrufe == []


def test_neue_fassung_der_bedingungen_laesst_die_quelle_ruhen(tag):
    from lotwise.kurse.tag import Bedingungen
    tag.quelle.BEDINGUNGEN = Bedingungen(tag.quelle.BEDINGUNGEN.link, "2027-01", "Neuer Satz.")
    assert tag.lauf() == "ohne_zustimmung" and tag.anfragen == []
    zustimmung.setzen(tag.m.app.state.konten, tag.quelle, None, 1.0)
    assert tag.lauf() == "ok" and len(tag.anfragen) >= 1


def test_ohne_kontenverwaltung_oder_mit_unlesbarer_keine_anfrage(tag):
    tag.m.app.state.konten = None
    assert tag.lauf() == "ohne_zustimmung" and tag.anfragen == []


@pytest.mark.parametrize("aenderung", ["konto_aus", "alles_aus", "pausiert", "erledigt", "verkauft", "bank", "fonds", "zertifikat", "anleihe",
                                       "dollar", "gesperrt", "umgebung"])
def test_ohne_zielpapier_keine_anfrage_auch_nicht_fuer_die_liste(tag, aenderung):
    n, c = tag.konto, tag.dcon
    con = mdb.oeffnen(n)
    if aenderung == "konto_aus":
        konto_an(n, False)
    elif aenderung == "alles_aus":
        mdb.schreibe(con, lambda x: mdb.setze_einstellung(x, "aus", True))
    elif aenderung in ("pausiert", "erledigt"):
        con.execute("UPDATE regel SET zustand = ?", (aenderung,))
    elif aenderung == "verkauft":
        muster.roh(c, "verkauf", _tag(-2), 1, stueck_e6=10 * MIO, netto_ct=100000)
    elif aenderung == "bank":
        c.execute("UPDATE papier SET kursquelle = 'bank'")
    elif aenderung in ("fonds", "zertifikat", "anleihe"):
        c.execute("UPDATE papier SET art = ?", (aenderung.capitalize(),))
    elif aenderung == "dollar":
        con.execute("UPDATE regel SET parameter = json_set(parameter, '$.waehrung', 'USD')")
    elif aenderung == "gesperrt":
        tag.m._gesperrt = lambda: {n.id}
    else:
        tag.erlaubt = False
    con.close()
    assert tag.lauf() in ("nichts", "aus") and tag.anfragen == [] and tag.quelle.aufrufe == []


# --- Handelszeiten ---
@pytest.mark.parametrize("platz,uhr,offen", [
    ("Tradegate", "07:29", False), ("Tradegate", "07:30", True), ("Tradegate", "21:59", True), ("Tradegate", "22:00", False),
    ("Xetra", "08:59", False), ("Xetra", "09:00", True), ("Xetra", "17:30", False), ("Frankfurt", "08:00", True)])
def test_handelszeiten_je_platz_auch_in_der_sommerzeit(platz, uhr, offen):
    for datum in ("2026-12-16", "2026-07-15"):
        assert handelszeiten.offen(platz, dt.datetime.fromtimestamp(um(datum, uhr), dt.UTC)) is offen
    assert not handelszeiten.offen(platz, dt.datetime.fromtimestamp(um("2026-12-19", "12:00"), dt.UTC))      # Samstag


def test_nur_offene_plaetze_und_die_verzoegerung_zaehlt(tag):
    tag.uhr_test.t = um("2026-12-17", "07:40")               # Kurse von 07:25: noch kein Handel
    assert tag.lauf() == "geschlossen" and tag.anfragen == []
    tag.uhr_test.t = um("2026-12-19", "12:00")               # Samstag
    assert tag.lauf() == "geschlossen" and tag.anfragen == []
    tag.uhr_test.t = um("2026-12-17", "07:46")
    assert tag.lauf() == "ok" and [p for p, _ in tag.quelle.aufrufe] == ["Tradegate"]


def test_feiertag_nach_45_minuten_ohne_jeden_handel_geschlossen(tag):
    tag.quelle.still = set(tag.quelle.PLAETZE)
    tag.uhr_test.t = um("2026-12-17", "07:46")
    zahl = []
    for _ in range(60):
        vorher = len(tag.anfragen)
        tag.lauf()
        zahl.append(len(tag.anfragen) - vorher)
        tag.uhr_test.t += 600
    assert sum(zahl[:6]) >= 4 and sum(zahl[6:]) == 0
    tag.quelle.still = set()
    tag.uhr_test.t = um("2026-12-18", "10:00")               # nächster Tag: neuer Anlauf
    assert tag.lauf() == "ok" and len(tag.anfragen) > sum(zahl)


# --- Takt, Grenzen, Rückfall ---
def test_takt_auch_ueber_einen_neustart(tag):
    assert tag.lauf() == "ok"
    vorher = len(tag.anfragen)
    tag.uhr_test.t += 300
    assert tag.lauf() == "wartet"
    neu = lauf.Tageskurse(tag.m, tag.anfragen.append, quelle=tag.quelle, schlafen=lambda s: None)
    assert neu.lauf() == "wartet" and len(tag.anfragen) == vorher
    tag.uhr_test.t += 300
    assert neu.lauf() == "ok" and len(tag.anfragen) > vorher


def test_zu_kurzer_takt_wird_angehoben(tag):
    tag.m.env["LOTWISE_KURSE_TAG_TAKT"] = "1"
    assert lauf.Tageskurse(tag.m, None, quelle=tag.quelle).takt == 300
    tag.m.env["LOTWISE_KURSE_TAG_TAKT"] = "schnell"
    with pytest.raises(ValueError, match="LOTWISE_KURSE_TAG_TAKT"):
        lauf.Tageskurse(tag.m, None, quelle=tag.quelle)


def test_429_schaltet_die_quelle_bis_tagesende_aus_auch_nach_neustart(tag):
    tag.quelle.fehler = {"Tradegate": "429"}
    assert tag.lauf() == "fehler"
    assert len(tag.anfragen) == 1 and tag.stand()["grund"] == "zu_viele_anfragen"
    neu = lauf.Tageskurse(tag.m, tag.anfragen.append, quelle=tag.quelle, schlafen=lambda s: None)
    for _ in range(20):
        tag.uhr_test.t += 600
        neu.lauf()
    assert len(tag.anfragen) == 1
    tag.quelle.fehler = {}
    tag.uhr_test.t = um("2026-12-17", "10:00")
    assert neu.lauf() == "ok" and neu.stand()["grund"] is None


def test_drei_fehler_in_folge_schalten_den_platz_aus_ein_erfolg_zaehlt_neu(tag):
    for fehler in ("http", "format", None, "http", "netz", "format", "zu_gross", "http", "http"):
        tag.quelle.fehler = {"Tradegate": fehler}
        tag.lauf()
        tag.uhr_test.t += 600
    assert len([1 for p, _ in tag.quelle.aufrufe if p == "Tradegate"]) == 7 and tag.stand()["grund"] == "fehler"


def test_ohne_internet_pausiert_der_platz_nur_eine_stunde_auch_nach_neustart(tag):
    uhr, q = tag.uhr_test, tag.quelle
    q.fehler = dict.fromkeys(q.PLAETZE, "netz")
    beginn = uhr.t
    for _ in range(3):
        tag.lauf()
        uhr.t += 600
    assert len(tag.anfragen) == 3 and tag.stand()["ruht"] == {"Tradegate": "netz"} and tag.stand()["grund"] == "netz"
    q.fehler = {}
    q.setze("Tradegate", NORD, 101.0, beginn + 3600)
    neu = lauf.Tageskurse(tag.m, tag.anfragen.append, quelle=q, schlafen=lambda s: None)
    while uhr.t < beginn + 1200 + 3600:
        neu.lauf()
        uhr.t += 600
    assert len(tag.anfragen) == 3                            # eine Stunde nach dem dritten Fehlschlag geht es weiter
    assert neu.stand()["ruht"] == {} and neu.lauf() == "ok" and len(tag.anfragen) == 4
    assert zeile(tag.konto, "kurs_tag", NORD)["preis"] == 101.0


def test_hoechstzahl_je_tag(tag):
    tag.quelle.MAX_JE_TAG = 3
    for _ in range(10):
        tag.lauf()
        tag.uhr_test.t += 600
    assert len(tag.anfragen) == 3 and tag.stand()["grund"] == "grenze"


# --- Quellplatz ---
def test_quellplatz_tradegate_vor_xetra_vor_frankfurt_und_gemerkt(tag):
    m, n, c, q, uhr = tag.m, tag.konto, tag.dcon, tag.quelle, tag.uhr_test
    papier_mit_regel(m, n, c, WEST)
    q.setze("Tradegate", NORD, 101.0, uhr.t - 900)
    q.setze("Xetra", NORD, 101.5, uhr.t - 900)
    q.setze("Xetra", WEST, 50.0, uhr.t - 900)                # 50 % unter dem Schlusskurs: der Platz steht trotzdem fest
    assert tag.lauf() == "ok"
    assert zeile(n, "quellplatz", NORD)["platz"] == "Tradegate" and zeile(n, "quellplatz", WEST)["platz"] == "Xetra"
    assert q.aufrufe == [("Tradegate", {NORD, WEST}), ("Xetra", {WEST})]
    q.aufrufe.clear()
    uhr.t += 600
    tag.lauf()
    assert q.aufrufe == [("Tradegate", {NORD}), ("Xetra", {WEST})]
    uhr.t = um("2026-12-16", "19:00")                        # Xetra hat zu: nur noch Tradegate
    q.aufrufe.clear()
    tag.lauf()
    assert q.aufrufe == [("Tradegate", {NORD})]


def test_papier_ohne_handel_an_den_plaetzen_wird_nicht_ewig_gesucht(tag):
    uhr, q = tag.uhr_test, tag.quelle
    tag.lauf()
    assert zeile(tag.konto, "quellplatz", NORD)["platz"] is None and [p for p, _ in q.aufrufe] == list(q.PLAETZE)
    assert tag.regel_stand(tag.konto)[1]["stand"] == "sucht"
    uhr.t += 5 * 86400                                       # Montag: vier Tage vergeblich
    q.aufrufe.clear()
    assert tag.lauf() == "nichts" and q.aufrufe == [] and tag.regel_stand(tag.konto)[1]["stand"] == "kein_platz"
    uhr.t += 2 * 86400                                       # nach einer Woche ein neuer Versuch
    assert tag.lauf() == "ok" and q.aufrufe


def test_suche_ueber_ein_wochenende_dauert_fuenf_kalendertage(tag):
    uhr = tag.uhr_test
    uhr.t = um("2026-12-18", "17:00")                        # Freitag
    tag.lauf()
    uhr.t = um("2026-12-22", "17:05")                        # Dienstag: der dritte Handelstag
    assert tag.regel_stand(tag.konto)[1]["stand"] == "sucht"
    uhr.t = um("2026-12-23", "17:05")
    assert tag.regel_stand(tag.konto)[1]["stand"] == "kein_platz"


def test_scheitert_ein_platz_sucht_der_lauf_nicht_am_naechsten_weiter(tag):
    tag.quelle.fehler = {"Tradegate": "netz"}
    tag.quelle.setze("Xetra", NORD, 101.0, tag.uhr_test.t - 900)
    tag.lauf()
    assert [p for p, _ in tag.quelle.aufrufe] == ["Tradegate"] and zeile(tag.konto, "quellplatz", NORD) is None


# --- Speicher ---
def test_nur_der_letzte_kurs_je_papier_nie_ein_aelterer(tag):
    q, uhr, n = tag.quelle, tag.uhr_test, tag.konto
    q.setze("Tradegate", NORD, 101.0, uhr.t - 900)
    tag.lauf()
    k = zeile(n, "kurs_tag", NORD)
    assert (k["preis"], k["waehrung"], k["zeit"], k["platz"], k["quelle"]) == (101.0, "EUR", "2026-12-16T10:45:00Z", "Tradegate", "erfunden")
    q.setze("Tradegate", NORD, 99.0, uhr.t - 1800)           # älter als der gespeicherte
    uhr.t += 600
    tag.lauf()
    assert zeile(n, "kurs_tag", NORD)["preis"] == 101.0


def test_kurs_weit_neben_dem_schlusskurs_wird_nicht_verwendet(tag):
    tag.quelle.setze("Tradegate", NORD, 126.0, tag.uhr_test.t - 900)
    tag.lauf()
    assert zeile(tag.konto, "kurs_tag", NORD) is None and tag.regel_stand(tag.konto)[1]["stand"] == "abweichend"
    tag.quelle.setze("Tradegate", NORD, 124.0, tag.uhr_test.t - 800)
    tag.uhr_test.t += 600
    tag.lauf()
    assert zeile(tag.konto, "kurs_tag", NORD)["preis"] == 124.0 and tag.regel_stand(tag.konto)[1]["stand"] == "platz"


def test_zwei_konten_ein_abruf_je_konto_nur_eigene_papiere(tag):
    m, (a, b), dcons = tag.m, tag.alle, tag.dcons
    papier_mit_regel(m, b, dcons["zweit"])
    papier_mit_regel(m, b, dcons["zweit"], WEST)
    konto_an(b)
    for i in (NORD, WEST):
        tag.quelle.setze("Tradegate", i, 101.0, tag.uhr_test.t - 900)
    assert tag.lauf() == "ok" and tag.quelle.aufrufe == [("Tradegate", {NORD, WEST})]
    assert zeile(a, "kurs_tag", NORD) and zeile(a, "kurs_tag", WEST) is None and zeile(b, "kurs_tag", WEST)


# --- Zustimmung ---
def test_zustimmung_mit_konto_zeit_und_fassung(tmp_path):
    k, q = Konten(tmp_path, Einstellungen()), Tagesquelle()
    k.anlegen("max", PW, verwalter=True)
    i = k.anlegen("erika", PW, verwalter=True)
    assert zustimmung.gueltig(k, q) is None
    zustimmung.setzen(k, q, i, 1800000000.0)
    assert zustimmung.gueltig(k, q) == {"fassung": "2026-12", "zeit": 1800000000.0, "konto": "erika"}
    zustimmung.zuruecknehmen(k, q)
    assert zustimmung.gueltig(k, q) is None
    zustimmung.setzen(k, q, i, 1.0)
    assert zustimmung.gueltig(k, q)
    k.loeschen(i)                                            # wer bestätigt hat, ist weg: neu bestätigen
    assert zustimmung.gueltig(k, q) is None


def test_konten_der_vorigen_stufe_bekommen_nur_die_neue_tabelle(tmp_path):
    k = Konten(tmp_path, Einstellungen())
    i = k.anlegen("erika", PW)
    con = sqlite3.connect(tmp_path / "konten.sqlite", isolation_level=None)

    def inhalt():
        return {t: con.execute(f"SELECT * FROM {t}").fetchall() for (t,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND name != 'zustimmung'").fetchall()}
    con.executescript("DROP TABLE zustimmung; PRAGMA user_version = 5;")
    vorher = inhalt()
    neu = Konten(tmp_path, Einstellungen())
    assert neu.konto(i)["name"] == "erika" and zustimmung.gueltig(neu, Tagesquelle()) is None
    assert inhalt() == vorher and con.execute("PRAGMA user_version").fetchone()[0] == konten_modul.SCHEMA_VERSION
    con.close()

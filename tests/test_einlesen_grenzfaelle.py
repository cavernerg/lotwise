"""Grenzfälle des Einlesens, je Fall ein Nachweis mit erfundenen Daten."""
import datetime as dt
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, buchen_aus_extrakt as bx, depots, konto, offen as offen_mod, ordner as eo
from lotwise.kern import buchen, verknuepfen
from lotwise.kern.buchen import Fehler
from tests import test_einlesen_muster as m
from tests.muster import depot as muster

NORD, WELT, KRAN = m.ISIN["nord"], m.ISIN["welt"], m.ISIN["kran"]


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    yield c
    c.close()


@pytest.fixture
def ordner(tmp_path):
    return tmp_path / "belege"


def ein(con, ordner, *extrakte, lesen=None):
    return annahme.einreichen(con, [(f"d{i}.pdf", m.datei(e) if isinstance(e, dict) else e) for i, e in enumerate(extrakte)],
                              ordner, lesen=lesen or m.lesen)["dateien"]


def offen(con, art=None):
    return [dict(r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'" + (" AND art = ?" if art else ""),
                                         (art,) if art else ())]


def buchungen(con):
    return [dict(r) for r in con.execute("SELECT * FROM buchung WHERE aktiv = 1 ORDER BY id")]


def spaeter(con, tage=60, monkeypatch=None):
    monkeypatch.setattr(konto, "heute", lambda: dt.date.today() + dt.timedelta(tage))
    db.schreibe(con, lambda c: None)


def keine_luecke(con):
    assert offen_mod.offene_vorgaenge(con) == []


# --- Auszug erst klären, dann buchen; Erledigtes je Position ---------------------------------------------------------

def test_auszug_mit_neuem_depot_bucht_erst_nach_der_antwort_und_verliert_nichts(con, ordner, monkeypatch):
    k = m.kontoauszug([m.umsatz("2026-03-10", "-50.00", "depotentgelt"),
                       m.umsatz("2026-03-11", "-1000.00", "kauf", depot="07", isin=NORD, stueck="40", belegnummer="777"),
                       m.umsatz("2026-03-12", "-33.00", "depotentgelt"),
                       m.umsatz("2026-03-13", "200.00", "kapitaltransaktion", isin=NORD, vorschlag={"art": "kapitalrueckzahlung", "betrag": "200.00"})])
    r = ein(con, ordner, k)[0]
    assert r["ergebnis"] == "pruefliste" and buchungen(con) == []
    keine_luecke(con)
    antworten.antworten(con, offen(con)[0]["id"], "depot_zu", {"depot": "eigen"})
    assert sorted(b["netto_ct"] for b in buchungen(con)) == [-5000, -3300]
    assert [p["art"] for p in offen(con)] == ["kapitalmassnahme"]
    spaeter(con, monkeypatch=monkeypatch)
    assert sorted(p["art"] for p in offen(con)) == ["beleg_fehlt", "kapitalmassnahme"]
    keine_luecke(con)
    assert ein(con, ordner, k)[0]["ergebnis"] == "schon_vorhanden"


# --- zwei Belege in einer Datei --------------------------------------------------------------------------------------

# Mehrere Belege in einer Datei stehen in test_einlesen_mehrere.py: nie gebucht.


# --- Urteil pruefen bucht auch bei Auszug und Bestand nichts -----------------------------------------------------------

def test_auszug_und_bestand_mit_urteil_pruefen_buchen_nichts(con, ordner):
    k = m.kontoauszug([m.umsatz("2026-03-10", "-50.00", "depotentgelt")])
    k.update(urteil="pruefen", gruende=["Rechenprobe: saldo"])
    b = m.bestandsbericht([m.position(NORD, "40")])
    b.update(urteil="pruefen", gruende=["Rechenprobe: summe_marktwert"])
    assert [x["ergebnis"] for x in ein(con, ordner, k, b)] == ["pruefliste", "pruefliste"]
    assert buchungen(con) == [] and m.zahl(con, "SELECT count(*) FROM bestand_bank") == 0
    keine_luecke(con)


# --- Fremdwährung des Kontos ------------------------------------------------------------------------------------------

def _usd_konto(con):
    depots.konto_zuordnen(con, "9999999 04", "eigen")
    db.schreibe(con, lambda c: c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-03-10', 0.9, 'ezb')"))


def test_entgelt_auf_usd_konto_wird_umgerechnet(con, ordner):
    _usd_konto(con)
    k = m.kontoauszug([m.umsatz("2026-03-10", "-50.00", "depotentgelt")], konto="9999999 04")
    k["auszug"]["waehrung"] = k["konto_umsaetze"][0]["waehrung"] = "USD"
    ein(con, ordner, k)
    assert [b["netto_ct"] for b in buchungen(con)] == [-4500]


def test_usd_ohne_kurs_wartet(con, ordner):
    depots.konto_zuordnen(con, "9999999 04", "eigen")
    k = m.kontoauszug([m.umsatz("2026-03-10", "-50.00", "depotentgelt")], konto="9999999 04")
    k["auszug"]["waehrung"] = k["konto_umsaetze"][0]["waehrung"] = "USD"
    assert ein(con, ordner, k)[0]["ergebnis"] == "pruefliste" and buchungen(con) == []
    keine_luecke(con)


def test_wie_vorschlag_rechnet_um(con, ordner):
    _usd_konto(con)
    k = m.kontoauszug([m.umsatz("2026-03-10", "-200.00", "kapitaltransaktion", isin=NORD,
                                vorschlag={"art": "entgelt", "betrag": "-200.00"})], konto="9999999 04")
    k["auszug"]["waehrung"] = k["konto_umsaetze"][0]["waehrung"] = "USD"
    ein(con, ordner, k)
    antworten.antworten(con, offen(con)[0]["id"], "wie_vorschlag")
    assert [b["netto_ct"] for b in buchungen(con)] == [-18000]


# --- Stornierte Buchungen und Stornos sind nie Kandidaten -------------------------------------------------------------

def test_stornierte_handbuchung_ist_kein_kandidat(con, ordner):
    h = buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030, "quelle": "hand"})
    buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030, "quelle": "hand",
                         "storno_von": h})
    r = ein(con, ordner, m.abrechnung())[0]
    assert r["ergebnis"] == "neu_gebucht"
    assert buchen.pruefe(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030}).treffer[0][
        "buchung_id"] == r["buchungen"][0]


# --- jeder Fehler je Datei abgefangen ---------------------------------------------------------------------------------

def test_giftdatei_mitten_im_upload(con, ordner):
    gift = m.abrechnung(beleg="2", datum="2026-03-14")
    gift["vorgaenge"][0]["betraege"][1]["waehrung"] = "USD"            # Zeile in USD ohne Kurs
    datum = m.abrechnung(beleg="3", datum="2026-02-31")                # unmögliches Datum
    r = ein(con, ordner, m.abrechnung(beleg="1"), gift, datum, m.abrechnung(beleg="4", datum="2026-03-15"))
    assert [x["ergebnis"] for x in r] == ["neu_gebucht", "pruefliste", "pruefliste", "neu_gebucht"]
    keine_luecke(con)


def test_dateiname_gesaeubert(con, ordner):
    r = annahme.einreichen(con, [("\udcff‮name\x00.pdf", m.datei(m.abrechnung()))], ordner, lesen=m.lesen)["dateien"][0]
    n = m.zahl(con, "SELECT dateiname FROM dokument")
    assert r["ergebnis"] == "neu_gebucht" and "\x00" not in n and "‮" not in n and n.encode("utf-8")


def test_ordner_bleibt_nie_haengen(con, tmp_path, monkeypatch):
    import os
    import time
    ein_ = tmp_path / "eingang"
    ein_.mkdir()
    gift = m.abrechnung(beleg="2")
    gift["vorgaenge"][0]["datum"] = None
    for n, e in (("1.pdf", m.abrechnung(beleg="1")), ("2.pdf", gift), ("3.pdf", m.abrechnung(beleg="3", datum="2026-03-15"))):
        (ein_ / n).write_bytes(m.datei(e))
        os.utime(ein_ / n, (time.time() - 100,) * 2)
    r = eo.lauf(con, ein_, tmp_path / "b", lesen=m.lesen)
    assert sorted(x["ergebnis"] for x in r["dateien"]) == ["neu_gebucht", "neu_gebucht", "pruefliste"]
    assert not [p for p in ein_.iterdir() if p.is_file()]


# --- beleg_fehlt hängt an der Position ---------------------------------------------------------------------------------

def test_beleg_fehlt_auch_wenn_der_auszug_sonst_erledigt_ist(con, ordner, monkeypatch):
    k = m.kontoauszug([m.umsatz("2026-03-11", "-1000.00", "kauf", isin=NORD, stueck="40", belegnummer="777"),
                       m.umsatz("2026-03-13", "-200.00", "kapitaltransaktion", isin=NORD, vorschlag={"art": "entgelt", "betrag": "-200.00"})])
    ein(con, ordner, k)
    antworten.antworten(con, offen(con)[0]["id"], "wie_vorschlag")
    spaeter(con, monkeypatch=monkeypatch)
    assert [p["art"] for p in offen(con)] == ["beleg_fehlt"]


# --- weiterer bei gleicher Belegnummer ---------------------------------------------------------------------------------

def test_weiterer_mit_gleicher_belegnummer_hat_eigenen_schluessel(con, ordner):
    a = m.abrechnung(beleg="1", kurs="99.00", urteil="pruefen", gruende=["Rechenprobe: kurswert"], proben_ok=False)
    b = m.abrechnung(beleg="1")
    ein(con, ordner, a)
    r = ein(con, ordner, b)[0]
    antworten.antworten(con, r["pruefpunkte"][0]["id"], "weiterer")
    annahme.loeschen(con, 1, ordner)
    assert ein(con, ordner, m.datei(b, salz=" "))[0]["ergebnis"] == "weitere_fassung"
    assert len(buchungen(con)) == 1


# --- Beleg in Prüfung hat immer einen offenen Prüfpunkt ----------------------------------------------------------------

def test_von_hand_mit_zu_wenig_bestand_fragt_weiter(con, ordner):
    ein(con, ordner, m.abrechnung(art="verkauf", stueck="100"))
    antworten.antworten(con, offen(con)[0]["id"], "von_hand",
                        {"buchung": {"art": "kauf", "isin": NORD, "datum": "2026-01-02", "stueck": 50, "netto": 500}})
    assert m.zahl(con, "SELECT zustand FROM dokument") == "pruefung" and len(offen(con)) == 1
    keine_luecke(con)


def test_storno_von_hand_mit_anderen_werten_fragt_weiter(con, ordner):
    ein(con, ordner, m.ertrag(storno=True))
    antworten.antworten(con, offen(con)[0]["id"], "von_hand",
                        {"buchung": {"art": "dividende", "isin": NORD, "datum": "2026-01-02", "stueck": 100, "netto": 51}})
    assert len(offen(con)) == 1
    keine_luecke(con)


# --- Bestand als Stückzahl nur bei Knock-out und vollständiger Rückzahlung -------------------------------------------

def test_barausgleich_ohne_stueck_ist_ertrag_des_papiers(con, ordner):
    """Barausgleich einer Spitze: Ertrag des Stammpapiers (kein Verkauf, keine Stückzahl nötig)."""
    ein(con, ordner, m.abrechnung(stueck="1000", beleg="5", datum="2026-01-05"))
    k = m.kontoauszug([m.umsatz("2026-03-13", "3.20", "kapitaltransaktion", isin=NORD, name="MUSTER AG SPITZENVERWERTUNG",
                                vorschlag={"art": "barausgleich", "betrag": "3.20", "stueck": None})])
    ein(con, ordner, k)
    assert offen(con) == []                # es steht alles fest: Lotwise bucht ohne Frage
    assert len(buchungen(con)) == 2 and con.execute("SELECT art FROM buchung ORDER BY id DESC").fetchone()[0] == "dividende"


# --- Hoch -----------------------------------------------------------------------------------------------------------------

def test_ignorieren_ruecknehmbar_und_neu_lesen(con, ordner):
    ein(con, ordner, m.abrechnung(depot="07"))
    antworten.antworten(con, offen(con)[0]["id"], "ignorieren")
    z = [x for x in depots.zuordnungen(con) if x["ziel"] is None]
    assert [(x["art"], x["nummer"]) for x in z] == [("depot", "…07")]
    depots.ignorieren_zuruecknehmen(con, z[0]["id"])
    assert offen(con)[0]["unterart"] == "neues_depot"
    antworten.antworten(con, offen(con)[0]["id"], "depot_zu", {"depot": "eigen"})
    assert len(buchungen(con)) == 1


def test_keine_sackgasse_bei_so_buchen(con, ordner):
    ein(con, ordner, m.abrechnung(urteil="pruefen", gruende=["unbekannte Zeile: X"]))
    h = buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 41, "netto": 1030, "quelle": "hand"})
    antworten.antworten(con, offen(con)[0]["id"], "so_buchen")
    p = offen(con)
    assert [x["art"] for x in p] == ["doppelt_verdacht"]
    antworten.antworten(con, p[0]["id"], "weiterer")
    assert len(buchungen(con)) == 2 and not offen(con) and h


def test_wie_vorschlag_trifft_belegbuchung_wird_bestaetigung(con, ordner):
    ein(con, ordner, m.abrechnung(stueck="100", beleg="5", datum="2026-01-05"))
    ein(con, ordner, m.abrechnung(art="verkauf", stueck="100", beleg="6", datum="2026-03-12", konto="9999999 01"))
    k = m.kontoauszug([m.umsatz("2026-03-13", "2540.10", "faellig", isin=NORD, vorschlag={"art": "rueckzahlung", "betrag": "2540.10"})])
    ein(con, ordner, k)
    p = offen(con, "kapitalmassnahme")
    if p:   # falls die Frage kommt: keine Sackgasse
        antworten.antworten(con, p[0]["id"], "andere_art", {"buchung": {"art": "verkauf", "isin": NORD, "datum": "2026-03-12",
                                                                         "stueck": 100, "netto": 2540.1}})
        v = offen(con, "doppelt_verdacht")
        if v:
            antworten.antworten(con, v[0]["id"], "gleich", {"buchung_ids": [buchungen(con)[1]["id"]]})
    assert len(buchungen(con)) == 2 and not offen(con)
    keine_luecke(con)


def test_unsinnige_antworten_immer_4xx(con, ordner):
    ein(con, ordner, m.abrechnung(art="verkauf", urteil="pruefen", gruende=["unbekannte Zeile: x"]))
    ein(con, ordner, m.abrechnung(isin="ZZ00NIX00001", beleg="8"))
    werte = [{}, {"buchung_ids": "x"}, {"buchung_ids": [2**70]}, {"buchung_id": 99999}, {"dokument_id": "1"}, {"depot": ["a"]},
             {"isin": {}}, {"papier": {"isin": ""}}, {"papier": {"waehrung": "EURO"}}, {"papier": {"kursquelle": "nix"}},
             {"buchung": {"art": ["kauf"]}}, {"buchung": {"art": "verkauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 100}},
             {"feld": ["a"], "wert": 1}, {"kurs": "x"}, {"netto": []}]
    for p in offen(con):
        for a in ("werte_buchen", "korrigieren", "anlegen", "kennung_von", "gleich", "teil", "fassung", "von_hand", "depot_zu"):
            for w in werte:
                try:
                    antworten.antworten(con, p["id"], a, w)
                except Fehler as f:
                    assert 400 <= f.status < 500
    keine_luecke(con)


def test_ordner_liest_ausserhalb_der_sperre(con, tmp_path):
    import os
    import threading
    import time
    ein_ = tmp_path / "eingang"
    ein_.mkdir()
    (ein_ / "a.pdf").write_bytes(m.datei(m.abrechnung()))
    os.utime(ein_ / "a.pdf", (time.time() - 100,) * 2)
    sperre, gelesen = threading.Lock(), []

    def lesen(d):
        gelesen.append(sperre.locked())
        return m.lesen(d)
    eo.lauf(con, ein_, tmp_path / "b", lesen=lesen, sperre=sperre)
    assert gelesen == [False] and len(buchungen(con)) == 1


def test_hoechstens_zwei_kindprozesse(monkeypatch):
    import threading
    import time
    from lotwise.lesen import kind
    gleichzeitig, hoechst, sperre = [0], [0], threading.Lock()

    def starte(*a, **k):
        with sperre:
            gleichzeitig[0] += 1
            hoechst[0] = max(hoechst[0], gleichzeitig[0])
        time.sleep(0.05)
        with sperre:
            gleichzeitig[0] -= 1
        return b'{"zustand": "abgewiesen", "grund": "x"}'
    monkeypatch.setattr(kind, "_starte", starte)
    ts = [threading.Thread(target=kind.im_kind, args=("lesen", b"%PDF-")) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert hoechst[0] == 2


def test_zusammenfassung_nach_einzelbeleg(con, ordner):
    ein(con, ordner, m.abrechnung(stueck="10", beleg="101", kurs="25.50", gebuehren=("1.00",)))
    z = m.abrechnung(stueck="30", kurs="25.50", zusammenfassung=True, ordernummer="900",
                     teile=[("101", "10", "255.00"), ("102", "20", "510.00")])
    r = ein(con, ordner, z)[0]
    assert r["ergebnis"] in ("neu_gebucht", "bestaetigt") and not offen(con)
    assert sorted(b["stueck_e6"] for b in buchungen(con)) == [10_000_000, 20_000_000]
    assert ein(con, ordner, m.abrechnung(stueck="20", beleg="102", kurs="25.50"))[0]["ergebnis"] == "weitere_fassung"
    assert len(buchungen(con)) == 2
    keine_luecke(con)


# --- Mittel ---------------------------------------------------------------------------------------------------------------

def test_belegnummer_gleich_betrag_anders_ist_frage(con, ordner):
    ein(con, ordner, m.abrechnung(beleg="1000001"))
    r = ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-13", "-9999.00", "kauf", belegnummer="1000001")]))[0]
    assert r["ergebnis"] == "pruefliste" and m.zahl(con, "SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'") == 0


def test_stornozeile_bestaetigt_nie_das_original(con, ordner, monkeypatch):
    ein(con, ordner, m.ertrag(depot="01", buchungskonto="9999999 03"))
    ein(con, ordner, m.kontoauszug([m.umsatz("2026-05-24", "-51.54", "ertrag_storno", isin=NORD)], von="2026-05-01", bis="2026-05-31"))
    assert m.zahl(con, "SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'") == 0


def test_gleicher_vorgang_im_anderen_depot_ist_verdacht(con, ordner):
    con.execute("INSERT INTO depot(id, name) VALUES ('zwei', 'Zwei')")
    buchen.anlegen(con, {"art": "kauf", "depot": "zwei", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030, "quelle": "hand"})
    assert ein(con, ordner, m.abrechnung())[0]["ergebnis"] == "pruefliste" and offen(con)[0]["art"] == "doppelt_verdacht"


def test_neu_lesen_eines_auszugs_bucht_neue_zeilen(con, ordner):
    r = ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-10", "-50.00", "depotentgelt")]))[0]
    k2 = m.kontoauszug([m.umsatz("2026-03-10", "-50.00", "depotentgelt"), m.umsatz("2026-03-12", "-33.00", "depotentgelt")])
    annahme.neu_lesen(con, r["dokument_id"], ordner, lesen=lambda d: {**m.lesen(d), "extrakt": k2})
    assert sorted(b["netto_ct"] for b in buchungen(con)) == [-5000, -3300]


def test_volle_nummern_nie_in_pruefpunkten(con, ordner):
    ein(con, ordner, m.abrechnung(urteil="pruefen", gruende=["unbekannte Zeile: Depot 999 9999999 01 X"]))
    from lotwise.einlesen import pruefliste
    for p in con.execute("SELECT * FROM pruefpunkt"):
        assert "9999999" not in json.dumps(pruefliste.als_api(con, p), ensure_ascii=False)


def test_pruefpunkt_eines_geloeschten_dokuments_schliesst_sich(con, ordner):
    h = buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030, "quelle": "hand"})
    ein(con, ordner, m.abrechnung())
    verknuepfen.loesen(con, h, 1)
    annahme.loeschen(con, 1, ordner)
    assert offen(con) == []


def test_gleich_auf_andere_art(con, ordner):
    h = buchen.anlegen(con, {"art": "kupon", "isin": NORD, "datum": "2026-05-24", "netto": 51.54, "quelle": "hand"})
    ein(con, ordner, m.ertrag())
    p = offen(con, "doppelt_verdacht")
    assert p and json.loads(p[0]["daten"])["kandidaten"][0]["stufe"] == "andere_art"
    antworten.antworten(con, p[0]["id"], "gleich", {"buchung_ids": [h]})
    assert [(b["id"], b["art"]) for b in buchungen(con)] == [(h, "dividende")]


# --- Grundsatz: jeder gelesene Vorgang ist sichtbar -----------------------------------------------------------------------

def test_luecke_wird_in_der_nachbewertung_zum_pruefpunkt(con, ordner):
    r = ein(con, ordner, m.abrechnung(urteil="pruefen", gruende=["unbekannte Zeile: X"]))[0]
    con.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = 'kaputt'")   # Fehler, den es nicht geben dürfte
    assert offen_mod.offene_vorgaenge(con) == [(r["dokument_id"], None)]
    db.schreibe(con, lambda c: offen_mod.nachbewerten(c, alle=True))    # Vollprüfung (sonst jeder 50. Schreibvorgang)
    assert [p["unterart"] for p in offen(con)] == ["luecke"]
    # überholt: ist der Grund weg, erledigt sich die Lücke von selbst (gegen eine Verfälschung des Codes)
    con.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL WHERE unterart IS NOT 'luecke'")
    con.commit()
    db.schreibe(con, lambda c: offen_mod.nachbewerten(c, alle=True))
    assert m.zahl(con, "SELECT status FROM pruefpunkt WHERE unterart = 'luecke'") == "erledigt"

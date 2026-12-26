"""Kurslauf: Yahoo und EZB nur über die eingespritzte Netzfunktion, erfundene Antworten im echten Format."""
import datetime as dt
import json
import urllib.parse

import pytest

from lotwise import db
from lotwise.kurse import quellen
from tests.muster.depot import leere_db, papier, roh

HEUTE = dt.date(2026, 12, 16)


def ts(tag, stunde=8):
    """Unix-Zeit eines Handelstags (Balken beginnt mit Handelsbeginn, hier 8 Uhr UTC wie Xetra im Winter)."""
    return int(dt.datetime.fromisoformat(f"{tag}T{stunde:02d}:00:00+00:00").timestamp())


def chart(symbol, balken, waehrung="EUR", zone="Europe/Berlin", splits=(), marktzeit=None, marktpreis=None, periode_start=None):
    """Antwort von /v8/finance/chart wie am 16.12.2026 aufgezeichnet (Schlüssel vollständig, Werte erfunden)."""
    letzte = balken[-1][0] if balken else "2026-12-15"
    start = periode_start or ts((dt.date.fromisoformat(letzte) + dt.timedelta(1)).isoformat())
    meta = {"currency": waehrung, "symbol": symbol, "exchangeName": "GER", "fullExchangeName": "XETRA", "instrumentType": "EQUITY",
            "firstTradeDate": 820483200, "regularMarketTime": marktzeit or ts(letzte, 16), "hasPrePostMarketData": False,
            "gmtoffset": 3600, "timezone": "CET", "exchangeTimezoneName": zone, "regularMarketPrice": marktpreis or 1.0,
            "fiftyTwoWeekHigh": 2.0, "fiftyTwoWeekLow": 0.5, "regularMarketDayHigh": 1.1, "regularMarketDayLow": 0.9,
            "regularMarketVolume": 1000, "longName": "Musterpapier", "shortName": "MUSTER", "chartPreviousClose": 1.0,
            "priceHint": 2, "currentTradingPeriod": {
                "pre": {"timezone": "CET", "start": start - 7200, "end": start, "gmtoffset": 3600},
                "regular": {"timezone": "CET", "start": start, "end": start + 30600, "gmtoffset": 3600},
                "post": {"timezone": "CET", "start": start + 30600, "end": start + 41400, "gmtoffset": 3600}},
            "dataGranularity": "1d", "range": "1mo", "validRanges": ["1d", "5d", "1mo", "max"]}
    ergebnis = {"meta": meta, "timestamp": [ts(t) for t, _ in balken],
                "indicators": {"quote": [{"close": [c for _, c in balken], "open": [c for _, c in balken], "high": [c for _, c in balken],
                                          "low": [c for _, c in balken], "volume": [1000 for _ in balken]}],
                               "adjclose": [{"adjclose": [c for _, c in balken]}]}}
    if splits:
        ergebnis["events"] = {"splits": {str(ts(t) - 3600): {"date": ts(t), "numerator": float(z), "denominator": float(n),
                                                              "splitRatio": f"{z}:{n}"} for t, z, n in splits}}
    return json.dumps({"chart": {"result": [ergebnis], "error": None}}).encode()


EZB_KOPF = ("KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE,OBS_STATUS,OBS_CONF,OBS_PRE_BREAK,OBS_COM,"
            "TIME_FORMAT,BREAKS,COLLECTION,COMPILING_ORG,DISS_ORG,DOM_SER_IDS,PUBL_ECB,PUBL_MU,PUBL_PUBLIC,UNIT_INDEX_BASE,COMPILATION,"
            "COVERAGE,DECIMALS,NAT_TITLE,SOURCE_AGENCY,SOURCE_PUB,TITLE,TITLE_COMPL,UNIT,UNIT_MULT")


def ezb(*zeilen):
    """CSV von data-api.ecb.europa.eu (format=csvdata) wie aufgezeichnet; Werte erfunden. zeilen: (währung, tag, wert)."""
    aus = [EZB_KOPF]
    for w, t, v in zeilen:
        aus.append(f'EXR.D.{w}.EUR.SP00.A,D,{w},EUR,SP00,A,{t},{v},A,F,,,P1D,,A,,,,,,,99Q1=100,,,4,,4F0,,'
                   f'Muster/Euro ECB reference exchange rate,"ECB reference exchange rate, Muster/Euro, 2.15 pm (C.E.T.)",{w},0')
    return ("\n".join(aus) + "\n").encode()


class Netz:
    """Eingespritztes Netz: Antworten je Symbol (Liste = nacheinander), zeichnet alle Adressen auf."""

    def __init__(self, antworten=None, ezb_antwort=None):
        self.antworten, self.ezb_antwort, self.adressen = dict(antworten or {}), ezb_antwort or ezb(), []

    def __call__(self, url):
        self.adressen.append(url)
        if url.startswith(quellen.EZB):
            return self._gib(self.ezb_antwort)
        symbol = urllib.parse.unquote(url.split("/chart/")[1].split("?")[0])
        a = self.antworten.get(symbol, 404)
        if isinstance(a, list):
            a = a.pop(0) if len(a) > 1 else a[0]
        return self._gib(a)

    @staticmethod
    def _gib(a):
        if isinstance(a, int):
            raise quellen.Abruffehler(a)
        if isinstance(a, Exception):
            raise a
        return a

    def yahoo(self):
        return [u for u in self.adressen if u.startswith(quellen.YAHOO)]


class Schlaf:
    def __init__(self):
        self.pausen = []

    def __call__(self, s):
        self.pausen.append(s)


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "k.sqlite")
    papier(c, "ZZ00AAAA0001", pid=1, kursquelle="yahoo", symbol="AAAA.DE")
    roh(c, "kauf", "2026-01-05", papier_id=1, stueck_e6=10 * 10**6, netto_ct=10000)
    return c


def lauf(con, netz, **kw):
    return quellen.lauf(con, netz, schlafen=kw.pop("schlafen", Schlaf()), heute=kw.pop("heute", HEUTE), **kw)


def zeilen(con, pid=1):
    return [dict(r) for r in con.execute("SELECT * FROM kurs WHERE papier_id = ? ORDER BY datum", (pid,))]


def test_tagesschluesse_roh_und_status(con):
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-11", 10.0), ("2026-12-14", 10.2), ("2026-12-15", 10.1)])})
    erg = lauf(con, netz)
    z = zeilen(con)
    assert [(r["datum"], r["kurs"], r["roh"], r["status"], r["quelle"], r["waehrung"], r["symbol"]) for r in z] == [
        ("2026-12-11", 10.0, 10.0, "ok", "yahoo", "EUR", "AAAA.DE"), ("2026-12-14", 10.2, 10.2, "ok", "yahoo", "EUR", "AAAA.DE"),
        ("2026-12-15", 10.1, 10.1, "ok", "yahoo", "EUR", "AAAA.DE")]
    assert all(r["abgerufen"] for r in z)
    assert erg["ergebnis"] == "ok" and erg["abrufe_yahoo"] == 1 and erg["abrufe_ezb"] == 0   # nur EUR: keine EZB


def test_erster_abruf_holt_historie_danach_ein_monat(con):
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)])})
    lauf(con, netz)
    lauf(con, netz)
    erst, dann = netz.yahoo()
    assert "period1=" in erst and "interval=1d" in erst and "range=1mo" in dann and "interval=1d" in dann
    assert "events=split" in erst


def test_splits_von_yahoo_herausgerechnet(con):
    # Yahoo liefert bereinigt: vor dem Split 2:1 halbe Kurse. Gespeichert wird der Kurs wie am Tag gehandelt.
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-09", 50.0), ("2026-12-10", 50.5), ("2026-12-11", 51.0)],
                                  splits=[("2026-12-11", 2, 1)])})
    lauf(con, netz)
    assert [r["kurs"] for r in zeilen(con)] == [100.0, 101.0, 51.0]


def test_gespeicherte_kurse_eingefroren(con):
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)])}))
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 9.0), ("2026-12-15", 9.1)])}))
    assert [(r["datum"], r["kurs"]) for r in zeilen(con)] == [("2026-12-14", 10.0), ("2026-12-15", 9.1)]


def test_leerer_schluss_vorlaeufig_aus_marktpreis_dann_ersetzt(con):
    # Tagesbalken 15.12. noch leer, Marktzeit nach Handelsschluss des 15.12.
    erst = chart("AAAA.DE", [("2026-12-14", 10.0), ("2026-12-15", None)], marktzeit=ts("2026-12-15", 16) + 2000, marktpreis=10.3,
                 periode_start=ts("2026-12-16"))
    lauf(con, Netz({"AAAA.DE": erst}))
    assert [(r["datum"], r["kurs"], r["status"]) for r in zeilen(con)] == [("2026-12-14", 10.0, "ok"), ("2026-12-15", 10.3, "vorlaeufig")]
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-15", 10.25), ("2026-12-16", 10.4)])}), heute=dt.date(2026, 12, 17))
    assert [(r["datum"], r["kurs"], r["status"]) for r in zeilen(con)][1:] == [("2026-12-15", 10.25, "ok"), ("2026-12-16", 10.4, "ok")]


def test_leerer_schluss_waehrend_des_handels_nie_gespeichert(con):
    # Marktzeit liegt im laufenden Handel des Tages: weder 0 noch leer noch vorläufig speichern
    a = chart("AAAA.DE", [("2026-12-14", 10.0), ("2026-12-15", None)], marktzeit=ts("2026-12-15", 11), marktpreis=10.3,
              periode_start=ts("2026-12-15"))
    lauf(con, Netz({"AAAA.DE": a}))
    assert [r["datum"] for r in zeilen(con)] == ["2026-12-14"]


def test_waehrungswechsel_sperrt_und_meldet(con):
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)], waehrung="USD")}))
    assert zeilen(con) == []
    pp = con.execute("SELECT art, unterart, papier_id FROM pruefpunkt").fetchall()
    assert [tuple(p) for p in pp] == [("kurs_unplausibel", "waehrungswechsel", 1)]


def test_gbp_und_pence_gelten_als_gleich(con):
    papier(con, "ZZ00LOND0002", pid=2, waehrung="GBp", kursquelle="yahoo", symbol="LOND.L")
    roh(con, "kauf", "2026-01-05", papier_id=2, stueck_e6=10**6, netto_ct=100)
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)]),
                    "LOND.L": chart("LOND.L", [("2026-12-14", 500.0)], waehrung="GBp", zone="Europe/London")}))
    assert [r["kurs"] for r in zeilen(con, 2)] == [500.0]


def test_faktor100_korrigiert_rohwert_bleibt(con):
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-09", 10.0), ("2026-12-10", 10.1), ("2026-12-11", 0.102),
                                                 ("2026-12-14", 10.2), ("2026-12-15", 10.1)])}))
    z = zeilen(con)[2]
    assert (z["status"], z["kurs"], z["roh"]) == ("korrigiert", 10.2, 0.102)
    assert con.execute("SELECT count(*) FROM pruefpunkt").fetchone()[0] == 0


def test_grosser_sprung_meldet_hoechstens_einmal_in_30_tagen(con):
    reihe = [("2026-11-02", 100.0), ("2026-11-03", 40.0), ("2026-11-04", 41.0), ("2026-11-05", 100.0), ("2026-11-06", 99.0),
             ("2026-11-09", 30.0), ("2026-11-10", 31.0)]
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", reihe)}))
    pp = con.execute("SELECT art, unterart FROM pruefpunkt").fetchall()
    assert [tuple(p) for p in pp] == [("kapitalmassnahme", "split_verdacht")]


def test_gebuchter_split_erklaert_sprung(con):
    roh(con, "split", "2026-12-11", verh_z=2, verh_n=1)
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-09", 100.0), ("2026-12-10", 101.0), ("2026-12-11", 50.0),
                                                 ("2026-12-14", 50.5)])}))
    assert con.execute("SELECT count(*) FROM pruefpunkt").fetchone()[0] == 0
    assert {r["status"] for r in zeilen(con)} == {"ok"}


def test_yahoo_split_ohne_buchung_wird_vorschlag(con):
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-10", 50.0), ("2026-12-11", 51.0)], splits=[("2026-12-11", 2, 1)])}))
    p = con.execute("SELECT art, unterart, daten FROM pruefpunkt").fetchone()
    assert (p["art"], p["unterart"], json.loads(p["daten"])) == ("kapitalmassnahme", "split", {"datum": "2026-12-11", "z": 2, "n": 1})


def test_unechter_split_wird_kein_splitvorschlag(con):
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-10", 50.0), ("2026-12-11", 51.0)], splits=[("2026-12-11", 51, 50)])}))
    assert [tuple(p) for p in con.execute("SELECT art, unterart FROM pruefpunkt")] == [("kapitalmassnahme", "unechter_split")]


def test_404_wird_nicht_wiederholt(con):
    netz, schlaf = Netz({}), Schlaf()
    erg = lauf(con, netz, schlafen=schlaf)
    assert len(netz.yahoo()) == 1 and erg["fehlgeschlagen"] == 1 and erg["ergebnis"] == "warnung"


def test_wiederholung_nach_2_5_15_sekunden(con):
    netz, schlaf = Netz({"AAAA.DE": [500, 503, 500, chart("AAAA.DE", [("2026-12-14", 10.0)])]}), Schlaf()
    erg = lauf(con, netz, schlafen=schlaf)
    assert len(netz.yahoo()) == 4 and schlaf.pausen == [2, 5, 15] and erg["ergebnis"] == "ok"


@pytest.mark.parametrize("status", [400, 403, 422, "zu_gross"])
def test_abgelehntes_symbol_kostet_nur_einen_der_gemeinsamen_abrufe(con, status):
    """Zehn abgelehnte Symbole zuerst, danach dreißig gute: Wiederholt kosteten die zehn alle 40 Abrufe, die guten bekämen keinen Kurs."""
    antworten = {"AAAA.DE": quellen.Abruffehler(status)}
    for i in range(2, 41):
        papier(con, f"ZZ00C{i:03d}0000", pid=i, kursquelle="yahoo", symbol=f"C{i}.DE")
        roh(con, "kauf", "2026-01-05", papier_id=i, stueck_e6=10**6, netto_ct=100)
        antworten[f"C{i}.DE"] = quellen.Abruffehler(status) if i <= 10 else chart(f"C{i}.DE", [("2026-12-14", 1.0)])
    netz = Netz(antworten)
    erg = lauf(con, netz)
    assert len(netz.yahoo()) == 40 and (erg["papiere"], erg["fehlgeschlagen"], erg["ausgelassen"]) == (30, 10, 0)
    assert erg["ergebnis"] == "warnung"


@pytest.mark.parametrize("status", [408, 500, None, "zu_lang"])
def test_voruebergehende_stoerung_wird_weiter_wiederholt(con, status):
    netz = Netz({"AAAA.DE": [quellen.Abruffehler(status), chart("AAAA.DE", [("2026-12-14", 10.0)])]})
    assert lauf(con, netz)["ergebnis"] == "ok" and len(netz.yahoo()) == 2


def test_429_bricht_den_lauf_ab(con):
    for i in (2, 3):
        papier(con, f"ZZ00BBBB000{i}", pid=i, kursquelle="yahoo", symbol=f"BB{i}.DE")
        roh(con, "kauf", "2026-01-05", papier_id=i, stueck_e6=10**6, netto_ct=100)
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)]), "BB2.DE": 429, "BB3.DE": chart("BB3.DE", [("2026-12-14", 1.0)])})
    erg = lauf(con, netz)
    assert len(netz.yahoo()) == 2 and erg["abgebrochen"] == "429" and erg["ergebnis"] == "warnung"
    assert len(zeilen(con, 1)) == 1   # schon Geholtes bleibt


def test_hoechstens_40_yahoo_abrufe_mit_abstand(con):
    antworten = {"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)])}
    for i in range(2, 52):
        papier(con, f"ZZ00C{i:03d}0000", pid=i, kursquelle="yahoo", symbol=f"C{i}.DE")
        roh(con, "kauf", "2026-01-05", papier_id=i, stueck_e6=10**6, netto_ct=100)
        antworten[f"C{i}.DE"] = chart(f"C{i}.DE", [("2026-12-14", 1.0)])
    netz, schlaf = Netz(antworten), Schlaf()
    erg = lauf(con, netz, schlafen=schlaf)
    assert len(netz.yahoo()) == 40 == erg["abrufe_yahoo"] and erg["ausgelassen"] == 11
    assert schlaf.pausen == [quellen.ABSTAND] * 39


def test_auswahl_bestand_abgang_7_tage_und_indizes(con):
    papier(con, "ZZ00ALT00002", pid=2, kursquelle="yahoo", symbol="ALT.DE")
    roh(con, "kauf", "2026-01-05", papier_id=2, stueck_e6=10**6, netto_ct=100)
    roh(con, "verkauf", "2026-11-02", papier_id=2, stueck_e6=10**6, netto_ct=100)
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (2, '2026-11-02', 'yahoo', 1, 'EUR', 'ok')")
    papier(con, "ZZ00NEU00003", pid=3, kursquelle="yahoo", symbol="NEU.DE")
    roh(con, "kauf", "2026-01-05", papier_id=3, stueck_e6=10**6, netto_ct=100)
    roh(con, "verkauf", "2026-12-12", papier_id=3, stueck_e6=10**6, netto_ct=100)
    papier(con, "ZZ00BANK0004", pid=4, kursquelle="bank")
    roh(con, "kauf", "2026-01-05", papier_id=4, stueck_e6=10**6, netto_ct=100)
    papier(con, "ZZIDX", pid=5, kursquelle="yahoo", symbol="^MUSTER", ist_index=1)
    netz = Netz()
    lauf(con, netz)
    geholt = {urllib.parse.unquote(u.split("/chart/")[1].split("?")[0]) for u in netz.yahoo()}
    assert geholt == {"AAAA.DE", "NEU.DE", "^MUSTER"}    # ALT.DE: verkauft und hat schon Kurse, also nicht mehr


def test_nach_aussen_nur_symbole_und_waehrungen(con):
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)])})
    lauf(con, netz)
    for u in netz.adressen:
        p = urllib.parse.urlsplit(u)
        assert p.scheme == "https" and p.hostname in ("query2.finance.yahoo.com", "data-api.ecb.europa.eu")
        assert "ZZ00" not in u and "10000" not in u


def test_ezb_devisen_als_kehrwert_ab_letztem_stand(con):
    papier(con, "ZZ00USD00002", pid=2, waehrung="USD", kursquelle="yahoo", symbol="U.N")
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)])}, ezb(("USD", "2026-12-14", "1.2500"), ("USD", "2026-12-15", "")))
    lauf(con, netz)
    assert [tuple(r) for r in con.execute("SELECT waehrung, datum, kurs, quelle FROM devisenkurs")] == [("USD", "2026-12-14", 0.8, "ezb")]
    u = [a for a in netz.adressen if a.startswith(quellen.EZB)][0]
    assert "D.USD.EUR.SP00.A" in u and "startPeriod=2015-01-01" in u and "format=csvdata" in u
    lauf(con, netz)
    u = [a for a in netz.adressen if a.startswith(quellen.EZB)][-1]
    assert "startPeriod=2026-12-04" in u


def test_formatfehler_laesst_speicher_unberuehrt(con):
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)])}))
    erg = lauf(con, Netz({"AAAA.DE": b'{"chart": {"result": null, "error": {"code": "Not Found"}}}'}, ezb_antwort=b"kaputt"))
    assert erg["ergebnis"] == "fehler" and len(zeilen(con)) == 1


def test_lauf_zeile_mit_anzahlen(con):
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)])}))
    r = con.execute("SELECT aufgabe, ergebnis, meldung, ende FROM lauf").fetchone()
    assert (r["aufgabe"], r["ergebnis"]) == ("kurse_tag", "ok") and r["ende"]
    assert json.loads(r["meldung"]) == {"abrufe_yahoo": 1, "abrufe_ezb": 0, "papiere": 1, "fehlgeschlagen": 0, "ausgelassen": 0,
                                        "abgebrochen": None}


def test_lauf_zaehlt_datenstand_einmal_und_schreibt_marktwert_fest(con):
    roh(con, "einlieferung", "2026-12-14", stueck_e6=2 * 10**6, einstand_quelle="marktwert", herkunft="einlieferung", netto_ct=None)
    vorher = db.datenstand(con)
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)])}))
    assert db.datenstand(con) == vorher + 1
    assert con.execute("SELECT netto_ct FROM buchung WHERE art = 'einlieferung'").fetchone()[0] == 2000


def test_holen_generisch_begrenzt_und_nur_zwei_ziele(monkeypatch):
    gesehen = {}

    class Antwort:
        status = 200

        def __init__(self, daten):
            self.daten = daten

        def read(self, n=-1):
            d, self.daten = self.daten[:n], self.daten[n:]
            return d

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def oeffne(req, timeout):
        gesehen["ua"], gesehen["timeout"] = req.get_header("User-agent"), timeout
        return Antwort(b"x" * 100)

    monkeypatch.setattr(quellen, "oeffne", oeffne)
    assert quellen.holen(quellen.YAHOO + "/v8/finance/chart/A") == b"x" * 100
    assert gesehen["ua"] == "Mozilla/5.0" and gesehen["timeout"] <= 30
    with pytest.raises(quellen.Abruffehler):
        quellen.holen(quellen.YAHOO + "/v8/finance/chart/A", grenze=50)
    with pytest.raises(quellen.Abruffehler):
        quellen.holen("https://example.org/x")


def test_mehrere_konten_jedes_symbol_nur_einmal(con, tmp_path):
    zweite = leere_db(tmp_path / "konto2.sqlite")
    papier(zweite, "ZZ00AAAA0001", pid=7, kursquelle="yahoo", symbol="AAAA.DE")
    roh(zweite, "kauf", "2026-01-05", papier_id=7, stueck_e6=10**6, netto_ct=100)
    papier(zweite, "ZZ00USD00002", pid=8, waehrung="USD", kursquelle="yahoo", symbol="U.N")
    roh(zweite, "kauf", "2026-01-05", papier_id=8, stueck_e6=10**6, netto_ct=100)
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-11", 9.9)])}))   # erstes Konto hat schon Kurse
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-11", 9.9), ("2026-12-14", 10.0)]),
                 "U.N": chart("U.N", [("2026-12-14", 5.0)], waehrung="USD")}, ezb(("USD", "2026-12-14", "1.25")))
    e1, e2 = quellen.lauf_alle([con, zweite], netz, schlafen=Schlaf(), heute=HEUTE)
    assert sorted(urllib.parse.unquote(u.split("/chart/")[1].split("?")[0]) for u in netz.yahoo()) == ["AAAA.DE", "U.N"]
    assert len([u for u in netz.adressen if u.startswith(quellen.EZB)]) == 1
    assert "period1=" in [u for u in netz.yahoo() if "AAAA" in u][0]   # zweites Konto braucht die Historie
    assert [r["kurs"] for r in zeilen(con)] == [9.9, 10.0] and [r["kurs"] for r in zeilen(zweite, 7)] == [9.9, 10.0]
    assert zeilen(con, 8) == [] and [r["kurs"] for r in zeilen(zweite, 8)] == [5.0]
    assert con.execute("SELECT count(*) FROM devisenkurs").fetchone()[0] == 0 and zweite.execute("SELECT count(*) FROM devisenkurs").fetchone()[0] == 1
    assert e1["abrufe_yahoo"] == e2["abrufe_yahoo"] == 2 and e1["ergebnis"] == e2["ergebnis"] == "ok"


def _verkauft(con):
    """Papier 2: 2025 gekauft und ganz verkauft, nie ein Kurs."""
    papier(con, "ZZ00BBBB0002", pid=2, kursquelle="yahoo", symbol="BBBB.DE")
    roh(con, "kauf", "2025-02-03", papier_id=2, stueck_e6=5 * 10**6, netto_ct=5000)
    roh(con, "verkauf", "2025-06-02", papier_id=2, stueck_e6=5 * 10**6, netto_ct=6000)
    con.commit()


def test_historie_verkaufter_papiere_einmal_nach_den_gehaltenen(con):
    _verkauft(con)
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)]),
                 "BBBB.DE": chart("BBBB.DE", [("2025-05-30", 11.0), ("2025-06-02", 12.0), ("2025-06-13", 13.0)])})   # Letzter: zu spät
    lauf(con, netz)
    a, b = netz.yahoo()
    assert "AAAA.DE" in a and "BBBB.DE" in b                              # gehaltene zuerst
    bis = int(urllib.parse.parse_qs(urllib.parse.urlsplit(b).query)["period2"][0])
    assert dt.date.fromtimestamp(bis) >= HEUTE                             # bis heute, sonst fehlt ein späterer Split
    assert [r["datum"] for r in zeilen(con, 2)] == ["2025-05-30", "2025-06-02"]
    lauf(con, netz)
    assert len(netz.yahoo()) == 3 and "AAAA.DE" in netz.yahoo()[2]          # danach nie wieder


def test_historie_verkaufter_papiere_hoechstens_dreimal(con):
    _verkauft(con)
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)])})    # BBBB.DE: 404
    for _ in range(5):
        lauf(con, netz)
    assert sum("BBBB.DE" in u for u in netz.yahoo()) == 3


def test_kein_split_fuer_zeiten_ohne_bestand_aus_der_historie(con):
    _verkauft(con)
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)]),
                 "BBBB.DE": chart("BBBB.DE", [("2025-05-30", 11.0), ("2025-06-02", 12.0), ("2025-06-10", 6.0)],
                                  splits=[("2025-06-09", 2, 1)])})
    lauf(con, netz)
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE unterart = 'split' AND status = 'offen' AND papier_id = 2").fetchone()


# --- ungewöhnliche Antworten treffen nur ihr Papier ---

def _zweites_papier(con):
    papier(con, "ZZ00BBBB0002", pid=2, kursquelle="yahoo", symbol="BBBB.DE")
    roh(con, "kauf", "2026-01-05", papier_id=2, stueck_e6=10**6, netto_ct=100)


GUT = [("2026-12-14", 10.0), ("2026-12-15", 10.1)]


def _mit(fn):
    d = json.loads(chart("AAAA.DE", GUT, splits=[("2026-12-15", 2, 1)]))
    fn(d["chart"]["result"][0])
    return json.dumps(d).encode()


@pytest.mark.parametrize("antwort", [
    chart("AAAA.DE", GUT, splits=[("2026-12-15", 2, 0)]), chart("AAAA.DE", GUT, splits=[("2026-12-15", 0, 1)]),
    b"[]", b'{"chart": []}', b'{"chart": {"result": ["x"]}}', b"[" * 100_000, _mit(lambda r: r.update(events=[1])),
    _mit(lambda r: r.update(timestamp=[10**30, 10**30])), _mit(lambda r: r["indicators"]["quote"][0].update(close=["a", "b"]))])
def test_unerwartete_antwort_zu_einem_papier_trifft_nur_dieses(con, antwort):
    _zweites_papier(con)
    erg = lauf(con, Netz({"AAAA.DE": antwort, "BBBB.DE": chart("BBBB.DE", GUT)}))
    assert zeilen(con, 1) == [] and len(zeilen(con, 2)) == 2
    assert erg["papiere"] == 1 and erg["fehlgeschlagen"] == 1


def test_fehler_beim_speichern_eines_papiers_trifft_nur_dieses(con, monkeypatch):
    _zweites_papier(con)
    echt = quellen._papier_speichern

    def speichern(c, p, *rest):
        gespeichert = echt(c, p, *rest)
        if p["id"] == 1:
            raise ArithmeticError
        return gespeichert
    monkeypatch.setattr(quellen, "_papier_speichern", speichern)
    erg = lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", GUT), "BBBB.DE": chart("BBBB.DE", GUT)}))
    assert zeilen(con, 1) == [] and len(zeilen(con, 2)) == 2 and erg["papiere"] == 1 and erg["ergebnis"] == "fehler"


@pytest.mark.parametrize("wert", ["NaN", "0", "-1.1", "inf"])
def test_unbrauchbarer_ezb_wert_entfaellt_die_uebrigen_gelten(con, wert):
    papier(con, "ZZ00USD00002", pid=2, waehrung="USD", kursquelle="hand")
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", GUT)}, ezb(("USD", "2026-12-14", "1.25"), ("USD", "2026-12-15", wert))))
    assert len(zeilen(con)) == 2
    assert [tuple(r) for r in con.execute("SELECT datum, kurs FROM devisenkurs")] == [("2026-12-14", 0.8)]


def test_holen_folgt_keiner_weiterleitung(monkeypatch):
    """Die Prüfung des Ziels gilt nur der ersten Adresse; eine Weiterleitung könnte ins eigene Netz zeigen."""
    import http.server
    import threading
    anfragen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            anfragen.append(self.path)
            self.send_response(302 if self.path == "/um" else 200)
            self.send_header("Location", "/woanders")
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    echt = quellen.urllib.request.Request
    monkeypatch.setattr(quellen.urllib.request, "Request", lambda url, **k: echt(f"http://127.0.0.1:{s.server_port}/um", **k))
    try:
        with pytest.raises(quellen.Abruffehler) as e:
            quellen.holen(quellen.YAHOO + "/um")
    finally:
        s.shutdown()
        s.server_close()
    assert e.value.status == 302 and anfragen == ["/um"]


def test_abgebrochene_uebertragung_ist_ein_abruffehler(monkeypatch):
    import http.client

    class Halb:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self, n=-1):
            raise http.client.IncompleteRead(b"halb")
    monkeypatch.setattr(quellen, "oeffne", lambda *a, **k: Halb())
    with pytest.raises(quellen.Abruffehler) as e:
        quellen.holen(quellen.YAHOO + "/x")
    assert e.value.status is None


def _viele(con, n):
    """n gehaltene Papiere und die fünf Vorgaben als Vergleichsindizes; das Netz kennt alle."""
    from lotwise.kurse import indizes
    indizes.einrichten(con)
    con.execute("UPDATE papier SET kursquelle = 'bank' WHERE id = 1")
    symbole = [f"V{i}.DE" for i in range(n)] + [d["symbol"] for d in indizes.VORGABEN]
    for i in range(n):
        papier(con, f"ZZ00V{i:03d}0000", pid=100 + i, kursquelle="yahoo", symbol=f"V{i}.DE")
        roh(con, "kauf", "2026-01-05", papier_id=100 + i, stueck_e6=10**6, netto_ct=100)
    return {s: chart(s, [("2026-12-14", 1.0), ("2026-12-15", 1.0)]) for s in symbole}


def _mit_kurs(con):
    return {r[0] for r in con.execute("SELECT DISTINCT symbol FROM kurs")}


def test_indizes_verhungern_nicht_hinter_vielen_papieren(con):
    from lotwise.kurse import indizes
    antworten = _viele(con, 120)
    con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('index_standard', '\"msci_europe\"')")
    netz, vorgaben = Netz(antworten), {d["symbol"] for d in indizes.VORGABEN}
    erg = lauf(con, netz)
    assert len(netz.yahoo()) == 40 == erg["abrufe_yahoo"]
    assert "EUNK.DE" in _mit_kurs(con)                       # am ersten Abend: der gewählte Index
    assert len(_mit_kurs(con) - vorgaben) == 40 - quellen.INDEX_ABRUFE   # der Rest gehört den Papieren
    lauf(con, netz)
    assert vorgaben <= _mit_kurs(con)                        # nach wenigen Läufen: alle Vorgaben
    lauf(con, netz), lauf(con, netz)
    assert _mit_kurs(con) == set(antworten)                  # und jedes Papier kam dran


def test_reichen_die_abrufe_kommen_die_indizes_wie_bisher_zuletzt(con):
    netz = Netz(_viele(con, 35))
    assert lauf(con, netz)["ausgelassen"] == 0
    assert all("/chart/V" in u for u in netz.yahoo()[:35]) and len(netz.yahoo()) == 40


def test_verschiedene_gewaehlte_indizes_mehrerer_konten_lassen_den_uebrigen_platz(con, tmp_path):
    """Drei Konten mit je eigenem gewähltem Index: höchstens zwei der reservierten Abrufe gehen an gewählte."""
    from lotwise.kurse import indizes
    antworten, cons = _viele(con, 60), [con]
    for wahl in ("dax", "sp_500"):
        c = leere_db(tmp_path / f"{wahl}.sqlite")
        indizes.einrichten(c)
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('index_standard', ?)", (json.dumps(wahl),))
        cons.append(c)
    netz = Netz(antworten)
    for _ in range(3):
        quellen.lauf_alle(cons, netz, schlafen=lambda s: None, heute=HEUTE)
    assert {d["symbol"] for d in indizes.VORGABEN} <= _mit_kurs(con)

"""Vollständig verkaufte Papiere mit einem Split NACH dem Verkauf. Die Quelle liefert alte Kurse splitbereinigt und nennt den Split nur,
wenn der Abruf bis nach seinem Tag reicht. Erfundenes Beispiel: 2022 zu 188 verkauft, Split 8:1 am 17.10.2024, Quelle liefert 23,50."""
import json
import urllib.parse

import pytest

from lotwise import db
from lotwise.einlesen import nachpruefung
from lotwise.kurse import indizes, quellen
from tests.muster.depot import leere_db, papier, roh
from tests.test_kurse_quellen import HEUTE, Netz, chart, lauf, ts, zeilen
from tests.zweiter_durchlauf import zweiter_durchlauf  # noqa: F401  (jede Neuprüfung hier auch ein zweites Mal)

MIO = 10**6
SPLIT = "2024-10-17"
REIHE = [("2022-09-20", 23.0), ("2022-09-21", 24.5), ("2022-09-22", 23.5), ("2022-09-23", 23.5), ("2022-10-21", 26.0), ("2024-10-18", 31.0)]


class Quelle(Netz):
    """Nennt den Split nur, wenn der Abruf bis nach seinem Tag reicht (so verhält sich die echte Quelle)."""

    def __init__(self, reihen, splits):
        super().__init__()
        self.reihen, self.splits, self.fehler = reihen, splits, {}

    def __call__(self, url):
        self.adressen.append(url)
        symbol = urllib.parse.unquote(url.split("/chart/")[1].split("?")[0])
        if symbol in self.fehler:
            raise quellen.Abruffehler(self.fehler[symbol])
        bis = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("period2")
        bis = int(bis[0]) if bis else float("inf")
        return chart(symbol, [(t, k) for t, k in self.reihen[symbol] if ts(t) < bis],
                     splits=[s for s in self.splits.get(symbol, ()) if ts(s[0]) < bis])


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "v.sqlite")
    papier(c, "ZZ00AAAA0001", pid=1, kursquelle="yahoo", symbol="AAAA.DE")
    roh(c, "kauf", "2026-01-05", papier_id=1, stueck_e6=10 * MIO, netto_ct=10000)
    papier(c, "ZZ00BBBB0002", pid=2, kursquelle="yahoo", symbol="BBBB.DE")
    roh(c, "kauf", "2022-03-08", papier_id=2, stueck_e6=5 * MIO, netto_ct=86000)
    roh(c, "verkauf", "2022-09-23", papier_id=2, stueck_e6=5 * MIO, netto_ct=94000)
    c.commit()
    return c


@pytest.fixture
def netz():
    return Quelle({"AAAA.DE": [("2026-12-14", 10.0)], "BBBB.DE": REIHE}, {"BBBB.DE": [(SPLIT, 8, 1)]})


def _kurse(con, pid=2, quelle="yahoo"):
    return {r["datum"]: (r["kurs"], r["status"], r["grund"]) for r in zeilen(con, pid) if r["quelle"] == quelle}


def _alt_gespeichert(con):
    """So kann es im Bestand stehen: Abruf nur bis kurz nach dem Verkauf, der Split fehlt, 23,50 statt 188."""
    for t, k in REIHE[:4]:
        con.execute("""INSERT INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, symbol)
                       VALUES (2, ?, 'yahoo', ?, ?, 'EUR', 'ok', 'BBBB.DE')""", (t, k, k))
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (1, '2026-12-11', 'yahoo', 9.0, 'EUR', 'ok')")
    con.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
    con.commit()


def _geholt(netz, symbol):
    return sum(symbol in u for u in netz.adressen)


def test_split_nach_dem_verkauf_wird_herausgerechnet(con, netz):
    lauf(con, netz)
    assert _kurse(con) == {"2022-09-20": (184.0, "ok", None), "2022-09-21": (196.0, "ok", None),
                           "2022-09-22": (188.0, "ok", None), "2022-09-23": (188.0, "ok", None)}      # vorher 23,50; nichts nach dem 03.10.2022
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE papier_id = 2").fetchone()                 # keine Frage: kein Bestand am Splittag


def test_gespeicherte_historie_wird_einmal_neu_geholt(con, netz):
    _alt_gespeichert(con)
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (2, '2022-09-22', 'hand', 188.4, 'EUR', 'ok')")
    con.execute("UPDATE kurs SET status = 'gesperrt', grund = 'pruefliste' WHERE papier_id = 2 AND datum = '2022-09-21'")
    con.commit()
    nachpruefung.lauf(con)
    assert db.einstellung(con, quellen.NEU_HOLEN) == {"2": 0}
    lauf(con, netz)
    assert _kurse(con) == {"2022-09-20": (184.0, "ok", None), "2022-09-21": (24.5, "gesperrt", "pruefliste"),
                           "2022-09-22": (188.0, "ok", None), "2022-09-23": (188.0, "ok", None)}
    assert _kurse(con, quelle="hand") == {"2022-09-22": (188.4, "ok", None)}
    assert db.einstellung(con, quellen.NEU_HOLEN) == {}
    lauf(con, netz)
    assert _geholt(netz, "BBBB.DE") == 1                                       # danach nie wieder


def test_richtige_historie_bleibt_unberuehrt(con, netz):
    """Als das Papier noch im Bestand war, stimmten die Kurse (188); ein zweites Holen darf sie nicht noch einmal mal 8 nehmen."""
    _alt_gespeichert(con)
    con.execute("UPDATE kurs SET kurs = kurs * 8, roh = roh * 8 WHERE papier_id = 2")
    con.commit()
    vorher = zeilen(con, 2)
    nachpruefung.lauf(con)
    lauf(con, netz)
    assert zeilen(con, 2) == vorher and _geholt(netz, "BBBB.DE") == 1


def test_tag_ohne_neuen_kurs_folgt_seinem_nachbarn(con, netz):
    _alt_gespeichert(con)
    netz.reihen["BBBB.DE"] = [x for x in REIHE if x[0] != "2022-09-22"]
    nachpruefung.lauf(con)
    lauf(con, netz)
    assert _kurse(con)["2022-09-22"][0] == 188.0


def test_automatischer_bankfaktor_faellt_weg_und_bankantwort_bleibt(con, netz):
    """Die Quelle nannte nur ein Achtel des Kurses: ein automatisch gesetzter Faktor ist danach überflüssig; Bankkurse des Nutzers bleiben."""
    _alt_gespeichert(con)
    con.execute("UPDATE kurs SET kurs = roh / 0.125, status = 'korrigiert', grund = 'faktor_bank' WHERE papier_id = 2")
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('kurs_faktor', ?)", (json.dumps({"2": [["1900-01-01", "2022-09-23", 0.125]]}),))
    con.execute("""INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status, grund)
                   VALUES (2, '2022-09-21', 'hand', 196.0, 'EUR', 'ok', 'Bankkurs, Antwort Prüfliste')""")
    con.commit()
    nachpruefung.lauf(con)
    lauf(con, netz)
    assert {t: round(k[0], 6) for t, k in _kurse(con).items()} == {"2022-09-20": 184.0, "2022-09-21": 196.0, "2022-09-22": 188.0, "2022-09-23": 188.0}
    assert db.einstellung(con, "kurs_faktor") == {}
    assert _kurse(con, quelle="hand")["2022-09-21"][0] == 196.0


def test_neu_holen_verdraengt_die_laufenden_papiere_nicht(con, netz, monkeypatch):
    """Grenze 2 Abrufe je Lauf: erst Papier und Vergleichsindex, das verkaufte wartet ohne Warnung auf den nächsten Platz."""
    papier(con, "ZZIDX", pid=5, kursquelle="yahoo", symbol="^MUSTER", ist_index=1)
    netz.reihen["^MUSTER"] = [("2026-12-14", 7.0)]
    _alt_gespeichert(con)
    nachpruefung.lauf(con)
    abruf = quellen.Abruf
    monkeypatch.setattr(quellen, "Abruf", lambda n, s: abruf(n, s, 2))
    erg = lauf(con, netz)
    assert [urllib.parse.unquote(u.split("/chart/")[1].split("?")[0]) for u in netz.adressen] == ["AAAA.DE", "^MUSTER"]
    assert erg["ergebnis"] == "ok" and _kurse(con)["2022-09-23"][0] == 23.5
    monkeypatch.setattr(quellen, "Abruf", abruf)
    lauf(con, netz)
    assert _kurse(con)["2022-09-23"][0] == 188.0


def test_netzfehler_zaehlt_nicht_als_versuch_ein_unbekanntes_symbol_dreimal(con, netz):
    _alt_gespeichert(con)
    nachpruefung.lauf(con)
    netz.fehler["BBBB.DE"] = None
    for _ in range(4):
        lauf(con, netz)
    assert db.einstellung(con, quellen.NEU_HOLEN) == {"2": 0}
    netz.fehler["BBBB.DE"] = 404
    for _ in range(4):
        lauf(con, netz)
    assert db.einstellung(con, quellen.NEU_HOLEN) == {} and _kurse(con)["2022-09-23"][0] == 23.5


def test_wieder_gekauftes_papier_wird_mit_geheilt(con, netz):
    """Verkauft, Historie ohne den Split geholt, danach wieder gekauft: die alten Kurse sind trotzdem falsch."""
    _alt_gespeichert(con)
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?)", (quellen.VERSUCHE, json.dumps({"2": 1})))
    roh(con, "kauf", "2026-11-03", papier_id=2, stueck_e6=MIO, netto_ct=5000)
    con.commit()
    netz.reihen["BBBB.DE"] = [*REIHE, ("2026-12-14", 55.0)]
    nachpruefung.lauf(con)
    lauf(con, netz)
    k = _kurse(con)
    assert k["2022-09-23"][0] == 188.0 and k["2026-12-14"][0] == 55.0 and _geholt(netz, "BBBB.DE") == 1


# --- zusammen mit der Reserve für Indizes, den Wiederholungen und dem Schutz vor einem fremden Papier ---

def _symbole(netz):
    return [urllib.parse.unquote(u.split("/chart/")[1].split("?")[0]) for u in netz.adressen if "/chart/" in u]


def _gehaltene(con, netz, n):
    for i in range(n):
        papier(con, f"ZZ00V{i:03d}0000", pid=100 + i, kursquelle="yahoo", symbol=f"V{i}.DE")
        roh(con, "kauf", "2026-01-05", papier_id=100 + i, stueck_e6=MIO, netto_ct=100)
        netz.reihen[f"V{i}.DE"] = [("2026-12-14", 10.0), ("2026-12-15", 10.0)]
    indizes.einrichten(con)
    for d in indizes.VORGABEN:
        netz.reihen[d["symbol"]] = [("2026-12-14", 7.0), ("2026-12-15", 7.0)]
    con.commit()


def test_vorgemerktes_kommt_auch_bei_vielen_papieren_dran_auf_kosten_der_indizes(con, netz):
    _gehaltene(con, netz, 75)
    _alt_gespeichert(con)
    nachpruefung.lauf(con)
    vorgaben = {d["symbol"] for d in indizes.VORGABEN}
    for _ in range(3):
        netz.adressen.clear()
        lauf(con, netz)
        s = _symbole(netz)
        assert len(s) == quellen.MAX_YAHOO and len(set(s) - vorgaben - {"BBBB.DE"}) == quellen.MAX_YAHOO - quellen.INDEX_ABRUFE
        assert "EUNL.DE" in s
    assert vorgaben <= {r["symbol"] for r in con.execute("SELECT DISTINCT symbol FROM kurs")}
    assert _kurse(con)["2022-09-23"][0] == 188.0 and db.einstellung(con, quellen.NEU_HOLEN) == {}


def test_passt_alles_laufende_in_einen_lauf_aendert_vorgemerktes_nichts(con, netz):
    """34 gehaltene Papiere und 5 Indizes neben 10 vorgemerkten: alle laufenden zuerst, in der gewohnten Reihenfolge."""
    _gehaltene(con, netz, 33)
    _alt_gespeichert(con)
    for i in range(9):
        papier(con, f"ZZ00W{i:03d}0000", pid=300 + i, kursquelle="yahoo", symbol=f"W{i}.DE")
        netz.reihen[f"W{i}.DE"] = REIHE
        roh(con, "kauf", "2022-03-08", papier_id=300 + i, stueck_e6=MIO, netto_ct=100)
        roh(con, "verkauf", "2022-09-23", papier_id=300 + i, stueck_e6=MIO, netto_ct=100)
        con.execute("""INSERT INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, symbol)
                       VALUES (?, '2022-09-22', 'yahoo', 23.5, 23.5, 'EUR', 'ok', ?)""", (300 + i, f"W{i}.DE"))
    con.commit()
    nachpruefung.lauf(con)
    erg, s = lauf(con, netz), _symbole(netz)
    assert all(x[0] in "AV" for x in s[:34]) and set(s[34:39]) == {d["symbol"] for d in indizes.VORGABEN} and s[39:] == ["BBBB.DE"]
    assert erg["ergebnis"] == "ok"


def test_verkaufte_eines_kontos_verdraengen_nicht_den_bestand_eines_anderen(con, netz, tmp_path, monkeypatch):
    zweit = leere_db(tmp_path / "zweit.sqlite")
    for i in range(3):
        papier(zweit, f"ZZ00H{i:03d}0000", pid=10 + i, kursquelle="yahoo", symbol=f"HH{'ABC'[i]}.DE")
        roh(zweit, "kauf", "2026-01-05", papier_id=10 + i, stueck_e6=MIO, netto_ct=100)
        netz.reihen[f"HH{'ABC'[i]}.DE"] = [("2026-12-14", 10.0)]
    zweit.commit()
    abruf = quellen.Abruf
    monkeypatch.setattr(quellen, "Abruf", lambda n, s: abruf(n, s, 4))
    quellen.lauf_alle([con, zweit], netz, schlafen=lambda s: None, heute=HEUTE)
    assert set(_symbole(netz)) == {"AAAA.DE", "HHA.DE", "HHB.DE", "HHC.DE"}


def test_kuerzel_neu_vergeben_die_historie_bleibt_und_die_vormerkung_endet(con, netz):
    _alt_gespeichert(con)
    nachpruefung.lauf(con)
    netz.reihen["BBBB.DE"] = [("2022-09-20", 4.0), ("2022-09-21", 5.5), ("2022-09-22", 3.5), ("2022-09-23", 4.5), ("2026-12-14", 5.0)]
    netz.splits.clear()
    for _ in range(4):
        lauf(con, netz)
    assert {t: k[0] for t, k in _kurse(con).items()} == dict(REIHE[:4])
    assert [r[0] for r in con.execute("SELECT unterart FROM pruefpunkt WHERE papier_id = 2 AND status = 'offen'")] == ["anderes_papier"]
    assert _geholt(netz, "BBBB.DE") == 3 and db.einstellung(con, quellen.NEU_HOLEN) == {}


def test_fehlende_splits_und_richtige_tage_gemischt_sind_kein_fremdes_papier(con, netz):
    """Wieder gekauft: die meisten Tage falsch um 24 (8:1 und 3:1), die jüngsten richtig. Geheilt, ohne Frage."""
    _alt_gespeichert(con)
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?)", (quellen.VERSUCHE, json.dumps({"2": 1})))
    roh(con, "kauf", "2026-11-03", papier_id=2, stueck_e6=MIO, netto_ct=5000)
    con.execute("""INSERT INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, symbol)
                   VALUES (2, '2026-12-11', 'yahoo', 55, 55, 'EUR', 'ok', 'BBBB.DE')""")
    con.commit()
    netz.splits["BBBB.DE"] = [(SPLIT, 8, 1), ("2025-09-04", 3, 1)]
    netz.reihen["BBBB.DE"] = [*REIHE, ("2026-12-11", 55.0), ("2026-12-14", 56.0)]
    nachpruefung.lauf(con)
    lauf(con, netz)
    k = _kurse(con)
    assert k["2022-09-23"][0] == 564.0 and k["2026-12-11"][0] == 55.0 and k["2026-12-14"][0] == 56.0
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE unterart = 'anderes_papier'").fetchone()


def test_scheitert_das_berichtigen_kommen_die_uebrigen_kurse_an(con, netz, monkeypatch):
    _alt_gespeichert(con)
    nachpruefung.lauf(con)
    echt = quellen._historie_berichtigen

    def kaputt(c, pid, ch):
        echt(c, pid, ch)
        raise ValueError("erfunden")
    monkeypatch.setattr(quellen, "_historie_berichtigen", kaputt)
    erg = lauf(con, netz)
    assert erg["ergebnis"] == "fehler" and erg["papiere"] == 1 and _kurse(con, 1)["2026-12-14"][0] == 10.0
    assert _kurse(con)["2022-09-23"][0] == 23.5 and db.einstellung(con, quellen.NEU_HOLEN) == {"2": 1}
    monkeypatch.setattr(quellen, "_historie_berichtigen", echt)
    lauf(con, netz)
    assert _kurse(con)["2022-09-23"][0] == 188.0


def test_ausgelassenes_vorgemerktes_verdeckt_keinen_ausfall_der_quelle(con, netz, monkeypatch):
    """Alle laufenden Abrufe scheitern, das vorgemerkte kommt nicht mehr dran: der Lauf ist gescheitert und wird wiederholt."""
    _alt_gespeichert(con)
    nachpruefung.lauf(con)
    netz.fehler["AAAA.DE"] = None
    abruf = quellen.Abruf
    monkeypatch.setattr(quellen, "Abruf", lambda n, s: abruf(n, s, 1 + len(quellen.WARTEN)))
    assert lauf(con, netz)["ergebnis"] == "fehler" and _geholt(netz, "BBBB.DE") == 0

"""Server und Browser rechnen dasselbe: dieselben erfundenen Bestände einmal durch die Module der Oberfläche (node,
tests/js/kennzahlen_export.js) und einmal durch lotwise/ausgabe/kennzahlen.py. Ausgangspunkt ist immer die Antwort von
GET /api/depot als Text (mit den gerundeten Kursen) bzw. die Datenbank selbst. Dazu tests/referenz.py als dritte Rechnung."""
import copy
import json
import subprocess
import time

import pytest

from lotwise.ausgabe import depot_json, kennzahlen
from tests import referenz
from tests.muster import depot as muster
from tests.oberflaeche import gross_konto

HEUTE = muster.STAND
NORD, SUED, WEG, PLEITE, NEU = "ZZ00GLNO0001", "ZZ00GLSU0002", "ZZ00GLWE0003", "ZZ00GLPL0004", "ZZ00GLNE0005"


def browser(D, faelle, tmp_path):
    datei = tmp_path / "faelle.json"
    datei.write_text('{"depot":' + depot_json.json_text(D).decode() + ',"faelle":' + json.dumps(faelle) + "}", encoding="utf-8")
    r = subprocess.run(["node", "tests/js/kennzahlen_export.js", str(datei)], capture_output=True, encoding="utf-8", timeout=300)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _summe(g):
    return {k: g[k] for k in ("wert", "einsatz", "gewinn", "rendite")}


def _server(r, f):
    """Dieselbe Form wie der Export, ohne die Jahre."""
    bis = min(f["bis"] or r.stand, r.stand)
    von = f["von"] and min(f["von"], bis)
    ts = [t for t in r.tranchen if f["depot"] in (None, t["depot"]) and f["isin"] in (None, t["isin"])]
    rs, offen = r.berechne(von, bis, ts), r.offene(von, bis, ts)
    kopf = r.kopfzahlen(rs, offen, 0 if f["isin"] else r.ohne_papier_summe(von, bis, f["depot"] and {f["depot"]}))
    return {"summe": _summe(r.gruppe(rs)), "kopf": {k: kopf[k] for k in ("wert", "gewinn", "anfang", "ertraege", "depotwert")},
            "offen": [{"id": x["t"]["id"], "wert": x["wert"], "end_stk": x["end_stk"]} for x in offen],
            "tranchen": [{"id": x["t"]["id"], **_summe(r.gruppe([x])), "start": x["start"], "ende": x["ende"], "end_stk": x["end_stk"]} for x in rs]}, kopf["rendite"]


def gleich(server, browser, wo=""):
    """Zahlen bis auf 1e-9 (relativ) bzw. ein Hunderttausendstel; alles andere genau."""
    if isinstance(browser, dict):
        assert isinstance(server, dict) and set(server) == set(browser), wo
        for k in browser:
            gleich(server[k], browser[k], f"{wo}.{k}")
    elif isinstance(browser, list):
        assert isinstance(server, (list, tuple)) and len(server) == len(browser), wo
        for i, (a, b) in enumerate(zip(server, browser)):
            gleich(a, b, f"{wo}[{i}]")
    elif isinstance(browser, (int, float)) and not isinstance(browser, bool):
        assert server is not None and abs(server - browser) <= max(1e-5 if abs(browser) > 1 else 1e-9, 1e-9 * abs(browser)), f"{wo}: {server} statt {browser}"
    else:
        assert server == browser, f"{wo}: {server} statt {browser}"


def fall(von=None, bis=None, depot=None, isin=None):
    return dict(von=von, bis=bis, depot=depot, isin=isin)


def jahr(y, **f):
    return fall(f"{y}-01-01", f"{y}-12-31", **f)


def vergleiche(D, faelle, tmp_path):
    aus, r = browser(D, faelle, tmp_path), kennzahlen.Rechner(json.loads(depot_json.json_text(D)))
    for f, b in zip(faelle, aus, strict=True):
        ist, rendite = _server(r, f)
        gleich(ist, {k: b[k] for k in ist}, str(f))
        if f["von"] and f["von"][:4] == (f["bis"] or r.stand)[:4]:           # die Kachel „pro Jahr“ eines Zeitraums in einem Jahr
            gleich(rendite, b["jahre"][-1] if b["jahre"] else None, f"{f} Rendite")
    return aus


@pytest.fixture(scope="module")
def musterdepot():
    con = muster.bauen()
    yield con
    con.close()


def test_musterdepot_alle_zeitraeume(musterdepot, tmp_path):
    D = depot_json.daten(musterdepot, "x", HEUTE)
    monate = [fall(f"{y}-{m:02}-01", f"{y}-{m:02}-28") for y in (2016, 2019, 2022, 2026) for m in range(1, 13)]
    vergleiche(D, [fall(), fall("2023-12-15"), fall("2019-05-04", "2021-08-15"), fall("2016-02-28", "2016-03-01"), fall(None, "2017-01-01"), fall("2026-12-14")]
               + [jahr(y) for y in range(2015, 2027)] + monate + [f for i in D["papiere"] for f in (fall(isin=i), jahr(2021, isin=i))], tmp_path)


# --- Randfälle, je einer mit fester Zahl ---
@pytest.fixture
def rand(tmp_path):
    """Zwei Depots. Letzter Kurs am Freitag, 11.12.2026; heute ist Dienstag, der 15.12."""
    con = muster.leere_db(tmp_path / "rand.sqlite", "eins")
    con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zwei', 'Zweites', '[]')")
    ids = {i: muster.papier(con, i, kursquelle="yahoo", symbol=i[4:8]) for i in (NORD, SUED, WEG, PLEITE, NEU)}
    freitage = sorted(set(muster._freitage("2024-01-05", "2026-12-11")))
    reihen = {NORD: lambda n: 100 + n * 0.5, SUED: lambda n: 50 - n * 0.1, WEG: lambda n: max(20 - n * 0.4, 0.2), PLEITE: lambda n: max(10 - n * 0.2, 0.01),
              NEU: lambda n: 30}
    zeilen = [(ids[i], t, f(n)) for i, f in reihen.items() for n, t in enumerate(freitage)]
    con.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, ?, 'yahoo', ?, 'EUR', 'ok')", zeilen)

    def b(art, tag, isin, stueck=None, netto=0, **f):
        if stueck:
            f["stueck_e6"] = round(stueck * 1e6)
        return muster.roh(con, art, tag, ids[isin], **{"depot": "eins", "netto_ct": round(netto * 100), **f})
    yield con, b
    con.close()


def _rand_zahlen(con, tmp_path, *faelle):
    return vergleiche(depot_json.daten(con, "x", "2026-12-15"), faelle, tmp_path)


def test_totalverlust_und_neues_geld(rand, tmp_path):
    con, b = rand
    b("kauf", "2024-02-02", PLEITE, 100, 1000)
    b("knockout", "2025-03-07", PLEITE, 100, 0, brutto_ct=0)
    e, *_ = _rand_zahlen(con, tmp_path, fall(), jahr(2024), jahr(2025), jahr(2026))
    assert e["summe"]["gewinn"] == -1000 and e["jahre"][-1] == -1
    b("kauf", "2025-04-04", NORD, 100, 10650)
    _rand_zahlen(con, tmp_path, fall(), jahr(2025), jahr(2026))


def test_kurzer_zeitraum_und_kauf_am_selben_tag(rand, tmp_path):
    con, b = rand
    b("kauf", "2026-12-04", NORD, 10, 1700)
    _, monat, tag = _rand_zahlen(con, tmp_path, fall(), fall("2026-12-01"), fall("2026-12-01", "2026-12-04"))
    assert monat["jahre"][0] is not None and tag["jahre"][0] is not None


def test_kauf_nach_dem_letzten_kurstag(rand, tmp_path):
    con, b = rand
    b("kauf", "2024-02-02", NORD, 10, 1020)
    b("kauf", "2026-12-14", SUED, 10, 400)
    b("kauf", "2026-12-13", NORD, 1, 170)                    # Sonntag
    e, _ = _rand_zahlen(con, tmp_path, fall(), fall("2026-12-01", "2026-12-31"))
    assert e["summe"]["einsatz"] == 1590
    r = kennzahlen.rechner(con, "2026-12-15")
    gleich(r.gruppe(r.berechne(None, r.stand))["gewinn"], e["kopf"]["gewinn"])


def test_uebertrag_zwischen_eigenen_depots(rand, tmp_path):
    con, b = rand
    b("kauf", "2024-02-02", NORD, 10, 1020)
    b("auslieferung", "2025-06-06", NORD, 10, 1370, brutto_ct=137000)
    b("einlieferung", "2025-06-10", NORD, 10, 1020, depot="zwei")
    b("kauf", "2024-06-07", SUED, 20, 960, gebuehren_ct=1000)                               # zwei Käufe, davon geht nur ein Teil hinüber
    b("kauf", "2025-01-10", SUED, 20, 900)
    b("auslieferung", "2025-06-06", SUED, 30, 1300, brutto_ct=130000)
    b("einlieferung", "2025-06-03", SUED, 30, 1300, depot="zwei")
    zeiten = (fall, *(lambda depot, y=y: jahr(y, depot=depot) for y in (2024, 2025, 2026)), lambda depot: fall("2025-03-01", "2025-06-04", depot=depot))
    e, *_ = _rand_zahlen(con, tmp_path, *(f(depot=d) for d in (None, "eins", "zwei") for f in zeiten))
    assert e["summe"]["einsatz"] == pytest.approx(1020 + 960 + 900)                        # der Kaufpreis zählt einmal
    assert e["kopf"]["gewinn"] == pytest.approx(10 * 176.5 + 40 * 34.7 - 2880)


def test_steuerbuchungen_mit_brutto_0(rand, tmp_path):
    con, b = rand
    b("kauf", "2024-02-02", NORD, 10, 1020)
    b("vorabpauschale", "2025-01-03", NORD, None, -4.2, brutto_ct=0, steuern_ct=420)
    b("steuer", "2025-05-02", NORD, None, -1.5, brutto_ct=0, steuern_ct=150, unterart="kapitalertragsteuer")
    b("dividende", "2025-05-09", NORD, None, 15, brutto_ct=2000, steuern_ct=500, ex_tag="2025-05-07")
    b("verkauf", "2025-08-01", NORD, 10, 1700)
    b("dividende", "2026-01-09", NORD, None, 7, brutto_ct=700, ex_tag="2025-07-30")         # erst nach dem Verkauf bezahlt
    e, _, danach = _rand_zahlen(con, tmp_path, fall(), jahr(2025), jahr(2026))
    assert e["kopf"]["ertraege"] == pytest.approx(22) and danach["kopf"]["gewinn"] == pytest.approx(7)


def test_steuern_und_entgelte_ohne_papier(rand, tmp_path):
    """Kauf 10.000 €, Verkauf 11.000 €, Steuer 263,75 €, später erstattet: 1.000 € Gewinn, im Jahr der Erstattung und im Ganzen."""
    con, b = rand
    b("kauf", "2024-02-02", NORD, 100, 10000)
    b("verkauf", "2025-08-01", NORD, 100, 10736.25, brutto_ct=1100000, steuern_ct=26375)
    muster.roh(con, "steuer", "2025-09-01", None, depot="eins", unterart="steuererstattung_wertpapier", netto_ct=26375, brutto_ct=0, steuern_ct=-26375)
    muster.roh(con, "gebuehr", "2025-12-30", None, depot="zwei", unterart="depotentgelt", netto_ct=-1200, brutto_ct=0, gebuehren_ct=1200)
    e = _rand_zahlen(con, tmp_path, fall(depot="eins"), fall(depot="eins", isin=NORD), fall(), jahr(2025, depot="eins"), jahr(2024), fall(None, "2025-08-31"))
    assert [x["kopf"]["gewinn"] for x in e][:3] == pytest.approx([1000, 736.25, 988]) and e[5]["kopf"]["gewinn"] == pytest.approx(736.25)


def test_abspaltung_und_kapitalrueckzahlung_sind_keine_dividende(rand, tmp_path):
    """Beide stehen im Gewinn, aber nicht unter „Dividenden und Zinsen“; Spesen stehen getrennt von Steuern in der Antwort."""
    con, b = rand
    b("kauf", "2024-02-02", NORD, 10, 1020)
    b("dividende", "2025-05-09", NORD, None, 70, brutto_ct=10000, steuern_ct=2000, gebuehren_ct=1000, ex_tag="2025-05-07")
    b("kapitalrueckzahlung", "2025-06-06", NORD, None, 200, brutto_ct=20000)
    b("gebuehr", "2025-06-09", NORD, None, -5, brutto_ct=-500, unterart="depotentgelt")
    b("abspaltung", "2025-07-04", SUED, 5, 175, gegen_papier_id=con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0])
    e, j = _rand_zahlen(con, tmp_path, fall(), jahr(2025))
    assert e["kopf"]["ertraege"] == j["kopf"]["ertraege"] == pytest.approx(70)
    assert e["kopf"]["gewinn"] == pytest.approx(1765 - 1020 + 70 + 200 - 5 + 5 * 34.7)
    D = depot_json.daten(con, "x", "2026-12-15")
    ertraege = {x["typ"]: x for t in D["tranchen"] for x in t["ertraege"]}
    assert {k: x["gebuehren"] for k, x in ertraege.items()} == {"dividende": 10, "kapitalrueckzahlung": 0, "gebuehr": 5, "sachdividende": 0}
    assert ertraege["sachdividende"]["aus"] == "abspaltung" and "aus" not in ertraege["dividende"]


def test_offener_einstand_und_papier_ohne_kurs(rand, tmp_path):
    con, b = rand
    b("kauf", "2024-02-02", NORD, 10, 1020)
    ohne = muster.papier(con, "ZZ00GLOK0010")
    muster.roh(con, "kauf", "2025-01-10", ohne, depot="eins", stueck_e6=3_000_000, netto_ct=30000)
    muster.roh(con, "einlieferung", "2024-03-01", ohne, depot="eins", stueck_e6=10_000_000, einstand_quelle="marktwert")   # Einstand offen
    e, _ = _rand_zahlen(con, tmp_path, fall(), jahr(2026))
    assert len(e["tranchen"]) == 2 and e["summe"]["wert"] == pytest.approx(10 * (100 + 153 * 0.5) + 300)


def _ohne_kaufpreis(con, b, preis=None):
    """Nord 10 Stück für 1.020 €, Süd 10 Stück für 500 €, Neu 50 Stück eingeliefert ohne Kaufpreis (Kurs immer 30 €)."""
    b("kauf", "2024-02-02", NORD, 10, 1020)
    b("kauf", "2024-02-02", SUED, 10, 500)
    return muster.roh(con, "einlieferung", "2024-03-01", con.execute("SELECT id FROM papier WHERE isin = ?", (NEU,)).fetchone()[0], depot="eins",
                      stueck_e6=50_000_000, netto_ct=preis, einstand_quelle="marktwert")


def test_papier_ohne_kaufpreis_zaehlt_im_depotwert_beider_seiten(rand, tmp_path):
    """Am 11.12.2026: Nord 176,50 €, Süd 34,70 €, Neu 30 €: 1.765 + 347 + 1.500 = 3.612 €; mit Kaufpreis 2.112 €, dafür 1.520 €."""
    con, b = rand
    bid = _ohne_kaufpreis(con, b)
    b("dividende", "2025-05-09", NEU, None, 15, ex_tag="2025-05-07")
    faelle = [fall(), jahr(2024), jahr(2025), jahr(2026), fall(None, "2024-06-30"), fall(isin=NEU), fall(depot="zwei")]
    vor = _rand_zahlen(con, tmp_path, *faelle)
    k = vor[0]["kopf"]
    assert (k["depotwert"], k["wert"], k["gewinn"], k["ertraege"]) == pytest.approx((3612, 2112, 592, 0))
    assert vor[0]["offen"] == [{"id": bid, "wert": 1500, "end_stk": 50}] and vor[0]["verlauf"]["wert"][-1] == pytest.approx(3612)
    con.execute("UPDATE buchung SET netto_ct = 90000 WHERE id = ?", (bid,))          # Kaufpreis 900 €: der Depotwert bleibt
    nach = _rand_zahlen(con, tmp_path, *faelle)
    assert [e["kopf"]["depotwert"] for e in nach] == pytest.approx([e["kopf"]["depotwert"] for e in vor])
    assert nach[0]["verlauf"]["wert"] == pytest.approx(vor[0]["verlauf"]["wert"])
    k = nach[0]["kopf"]
    assert (k["wert"], k["gewinn"], k["ertraege"], nach[0]["offen"]) == (pytest.approx(3612), pytest.approx(592 + 600 + 15), pytest.approx(15), [])


def test_ohne_kaufpreis_verkauft_und_auslieferung_ohne_erloes(rand, tmp_path):
    con, b = rand
    _ohne_kaufpreis(con, b)
    b("verkauf", "2025-08-01", NEU, 50, 1500)
    muster.roh(con, "auslieferung", "2025-08-01", con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0], depot="eins", stueck_e6=4_000_000)
    e, _, danach = _rand_zahlen(con, tmp_path, fall(), jahr(2025), jahr(2026))
    assert e["kopf"]["depotwert"] == pytest.approx(6 * 176.5 + 347) and e["kopf"]["wert"] == pytest.approx(347)
    assert len(e["offen"]) == 2 and len(danach["offen"]) == 1                 # 2026 war Neu schon weg
    r = kennzahlen.rechner(con, "2026-12-15")
    assert len(r.index_verlauf(r.tranchen)) > 100                              # fehlender Erlös: zum Tageskurs


def test_wertentwicklung_braucht_keinen_kaufpreis(rand):
    con, b = rand
    bid = _ohne_kaufpreis(con, b)
    vorher = _index(con)
    con.execute("UPDATE buchung SET netto_ct = 90000 WHERE id = ?", (bid,))
    gleich([list(x) for x in vorher], [list(x) for x in _index(con)])


def test_leeres_depot(rand, tmp_path):
    con, _ = rand
    e, _ = _rand_zahlen(con, tmp_path, fall(), jahr(2026))
    assert e["summe"]["wert"] == 0 and _index(con) == []


# --- großes Depot, dritte Rechnung ---
def _gross(D, monkeypatch):
    monkeypatch.setattr(gross_konto, "_hole", lambda basis, pfad: copy.deepcopy(D))
    return gross_konto.depot("")


def test_grosses_depot(musterdepot, tmp_path, monkeypatch, capsys):
    D = _gross(depot_json.daten(musterdepot, "x", HEUTE), monkeypatch)
    vergleiche(D, [fall(), jahr(2026), jahr(2020), fall("2023-12-15", depot="zweit")], tmp_path)


def test_dritte_rechnung(musterdepot):
    D = depot_json.daten(musterdepot, "x", HEUTE)
    r = kennzahlen.Rechner(D)
    kurs = {i: D["kurse"][i][-1] if i in D["kurse"] else None for i in D["papiere"]}
    ts = [t for t in D["tranchen"] if kennzahlen.gezaehlt(t) and (not t["rest"] or kurs[t["isin"]] is not None)]
    soll, ist = referenz.rechne(ts, kurs, HEUTE, True), r.gruppe(r.berechne(None, HEUTE, ts))
    assert ist["gewinn"] == pytest.approx(soll["gewinn"], abs=0.01) and kennzahlen.xirr(ist["fl"]) == pytest.approx(soll["pa"], abs=1e-9)


# --- Wertentwicklung ohne Käufe und Verkäufe ---
def _index(con):
    r = kennzahlen.rechner(con, "2026-12-15")
    return r.index_verlauf(r.tranchen)


def test_index_ohne_zahlungen_ist_der_verlauf_des_browsers(rand, tmp_path):
    con, b = rand
    b("kauf", "2024-02-02", NORD, 10, 1020)
    b("kauf", "2024-02-02", SUED, 10, 500)
    D = depot_json.daten(con, "x", "2026-12-15")
    v = browser(D, [fall()], tmp_path)[0]["verlauf"]
    index = _index(con)
    assert index[0] == (v["ab"], 1.0) and len(index) == len(v["wert"])
    gleich([x for _, x in index], [w / v["wert"][0] for w in v["wert"]])


def test_index_aendert_sich_nicht_durch_kauf_verkauf_und_uebertrag(rand):
    con, b = rand
    b("kauf", "2024-02-02", NORD, 10, 1020)
    vorher = _index(con)
    b("kauf", "2025-02-07", NORD, 50, 7000)                                  # teurer als der Schlusskurs
    b("verkauf", "2025-08-01", NORD, 20, 3000, brutto_ct=round(20 * 141 * 100), steuern_ct=round(20 * 141 * 100) - 300000)   # zum Schlusskurs, mit Steuer
    b("auslieferung", "2026-01-09", NORD, 5, 100, brutto_ct=10000)
    b("einlieferung", "2026-01-09", NORD, 5, 100, depot="zwei")
    nachher = _index(con)
    gleich([list(x) for x in nachher], [list(x) for x in vorher])


def test_index_mit_ertrag_wertlosem_papier_und_neuanfang(rand):
    con, b = rand
    b("kauf", "2024-02-02", NEU, 10, 300)
    b("dividende", "2024-03-01", NEU, None, 22.5, brutto_ct=3000, steuern_ct=750, ex_tag="2024-03-01")
    index = dict(_index(con))
    assert index["2024-02-29"] == 1 and index["2024-03-01"] == pytest.approx(1.075) and index["2026-12-11"] == pytest.approx(1.075)
    b("kauf", "2024-04-05", PLEITE, 100, 740)                                # Schlusskurs 7,40 € am 5.4.
    b("knockout", "2024-04-08", PLEITE, 100, 0, brutto_ct=0)
    index = dict(_index(con))
    assert index["2024-04-08"] == pytest.approx(1.075 * 300 / 1040)
    b("knockout", "2024-05-03", NEU, 10, 0, brutto_ct=0)
    b("kauf", "2024-06-07", NORD, 1, 111)
    index = dict(_index(con))
    assert index["2024-05-03"] == 0 and index["2024-06-14"] == pytest.approx(111.5 / 111)


@pytest.mark.messung
def test_laufzeit_am_grossen_depot(musterdepot, monkeypatch):
    """Alles, was eine Auswertung braucht, dauert ein Vielfaches des einfachen Lesens der Kurse, nicht des Quadrats: zweimal so viele
    Käufe brauchen höchstens gut das Doppelte."""
    D = _gross(depot_json.daten(musterdepot, "x", HEUTE), monkeypatch)

    def dauer(ts):
        r = kennzahlen.Rechner({**D, "tranchen": ts})
        beste = 9e9
        for _ in range(3):
            t = time.perf_counter()
            r.kopfzahlen(r.berechne(None, HEUTE))
            r.index_verlauf(ts)
            beste = min(beste, time.perf_counter() - t)
        return beste
    assert dauer(D["tranchen"] * 2) < 4 * dauer(D["tranchen"])

"""Abgleich mit Quartalsbericht und Jahresdepotauszug: Stück hart, Kurse weich, Hinweise vor Alarm."""
import json
import time

import pytest

from lotwise import db
from lotwise.abgleich import bank
from lotwise.kern import buchen
from tests.muster import depot as muster
from tests.muster.depot import bezug, dokument, leere_db, papier, roh
from tests.zweiter_durchlauf import zweiter_durchlauf  # noqa: F401  (jede Neuprüfung hier auch ein zweites Mal)

MIO = 10**6


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "a.sqlite")
    papier(c, "ZZ00AAAA0001", pid=1, kursquelle="yahoo", symbol="A.DE", art="Aktie")
    papier(c, "ZZ00BBBB0002", pid=2, kursquelle="yahoo", symbol="B.DE", art="Aktie")
    k = roh(c, "kauf", "2026-03-02", papier_id=1, stueck_e6=10 * MIO, netto_ct=100000)
    dokument(c, 100)
    bezug(c, k, 100)
    return c


def bericht(con, nr, stichtag, *zeilen, depot="eigen"):
    """zeilen: (kennung, stück, papier_id|None, dict mit weiteren Spalten)."""
    if not con.execute("SELECT 1 FROM dokument WHERE id = ?", (nr,)).fetchone():
        dokument(con, nr)
    for i, (kennung, st, pid, *rest) in enumerate(zeilen, 1):
        extra = rest[0] if rest else {}
        spalten = {"depot_id": depot, "stichtag": stichtag, "dokument_id": nr, "zeile": i, "papier_id": pid, "kennung_roh": kennung,
                   "stueck_e6": round(st * MIO), **extra}
        con.execute(f"INSERT INTO bestand_bank({','.join(spalten)}) VALUES ({','.join('?' * len(spalten))})", list(spalten.values()))
    return nr


def zeile(con, pid, stichtag="2026-09-30"):
    r = con.execute("SELECT * FROM abgleich WHERE papier_id = ? AND stichtag = ?", (pid, stichtag)).fetchone()
    return dict(r) if r else None


def offen(con):
    return [(r["art"], r["papier_id"], json.loads(r["daten"]) if r["daten"] else None)
            for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' ORDER BY id")]


def test_stimmt(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10, 1))
    bank.abgleichen(con, 200)
    z = zeile(con, 1)
    assert (z["bank_e6"], z["app_e6"], z["status"], z["ursache"]) == (10 * MIO, 10 * MIO, "ok", None)
    assert offen(con) == []


def test_doppelte_papierzeile_summiert(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 6, 1), ("ZZ00AAAA0001", 4, 1))
    bank.abgleichen(con, 200)
    assert zeile(con, 1)["status"] == "ok" and zeile(con, 1)["bank_e6"] == 10 * MIO


def test_staub_bis_zwei_hundertstel(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10.02, 1))
    bank.abgleichen(con, 200)
    assert zeile(con, 1)["status"] == "ok"


def test_eingang_ohne_beleg_mit_eingangstag(con):
    con.execute("UPDATE buchung SET datum = '2023-02-06'")
    bericht(con, 200, "2023-12-29", ("ZZ00AAAA0001", 15, 1, {"datum_letzte_buchung": "2023-11-14"}))
    bank.abgleichen(con, 200)
    z = zeile(con, 1, "2023-12-29")
    assert (z["status"], z["ursache"]) == ("abweichung", "U3")
    assert offen(con) == [("eingang_ohne_beleg", 1, {"stichtag": "2023-12-29", "ursache": "U3", "bank": 15.0, "app": 10.0,
                                                     "stichtage": ["2023-12-29"], "anzahl": 1, "von": "2023-12-29",
                                                     "bis": "2023-12-29", "vorschlag": {"art": "einlieferung", "datum": "2023-11-14", "stueck": 5.0}})]


def test_bank_hat_weniger_abgang_ohne_beleg(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 4, 1))
    bank.abgleichen(con, 200)
    assert zeile(con, 1)["ursache"] == "U5"
    assert offen(con)[0][:2] == ("bestand_abweichung", 1) and offen(con)[0][2]["vorschlag"]["art"] == "verkauf"


def test_neues_papier_bei_der_bank_ohne_buchung(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10, 1), ("ZZ00BBBB0002", 7, 2))
    bank.abgleichen(con, 200)
    assert (zeile(con, 2)["app_e6"], zeile(con, 2)["ursache"]) == (0, "U3")
    assert offen(con)[0][:2] == ("eingang_ohne_beleg", 2)


def test_split_nicht_gebucht(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 30, 1))
    bank.abgleichen(con, 200)
    assert zeile(con, 1)["ursache"] == "U1"
    art, _, daten = offen(con)[0]
    assert art == "bestand_abweichung" and daten["vorschlag"] == {"art": "split", "verh_z": 3, "verh_n": 1}


def test_kennungswechsel(con):
    bericht(con, 200, "2026-09-30", ("ZZ00BBBB0002", 10, 2))
    bank.abgleichen(con, 200)
    assert zeile(con, 1)["ursache"] == "U6" and zeile(con, 2)["ursache"] == "U6"
    assert {a for a, _, _ in offen(con)} == {"bestand_abweichung"}


def test_abspaltung_nach_kapitalmassnahme(con):
    con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten)
                   VALUES ('kapitalmassnahme', 'split_verdacht', 'k:1', 1, 'x', '{"tag": "2026-08-20"}')""")
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10, 1), ("ZZ00BBBB0002", 3, 2))
    bank.abgleichen(con, 200)
    assert zeile(con, 2)["ursache"] == "U2"


def test_durchlaufendes_recht_mit_massnahme_ist_hinweis(con):
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00AAAABR01', 'anrecht', 1)")
    roh(con, "bezug", "2026-10-20", papier_id=1, stueck_e6=1 * MIO, netto_ct=1000, einstand_quelle="konto")
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10, 1), ("ZZ00AAAABR01", 10, None, {"name_roh": "MUSTER ANR."}))
    bank.abgleichen(con, 200)
    z = zeile(con, 1)
    assert (z["status"], z["ursache"], z["bank_e6"]) == ("hinweis", "recht", 10 * MIO)
    assert offen(con) == []


def test_xf_recht_ohne_massnahme_ist_abweichung(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10, 1), ("XF0000000001", 5, 1, {"name_roh": "MUSTER RECHT"}))
    bank.abgleichen(con, 200)
    assert zeile(con, 1)["status"] == "abweichung" and offen(con)[0][:2] == ("bestand_abweichung", 1)


def test_zeitversatz_ist_hinweis(con):
    roh(con, "kauf", "2026-10-02", papier_id=1, stueck_e6=5 * MIO, netto_ct=50000)
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 15, 1, {"datum_letzte_buchung": "2026-09-30"}))
    bank.abgleichen(con, 200)
    z = zeile(con, 1)
    assert (z["status"], z["ursache"], z["grund"]) == ("hinweis", "zeitversatz", "Buchungsdatum laut Bank: 30.09.")
    assert offen(con) == []


def test_handbuchung_wird_bestaetigt_und_beleg_fehlt_noch(con):
    h = roh(con, "kauf", "2026-05-04", papier_id=2, stueck_e6=3 * MIO, netto_ct=3000, quelle="hand", einstand_quelle="eigen")
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10, 1), ("ZZ00BBBB0002", 3, 2))
    bank.abgleichen(con, 200)
    z = zeile(con, 2)
    assert (z["status"], z["grund"]) == ("hinweis", "Beleg fehlt noch")
    assert con.execute("SELECT rolle FROM beleg_bezug WHERE buchung_id = ? AND dokument_id = 200", (h,)).fetchone()[0] == "bestaetigung"
    assert offen(con) == []


def test_beleg_kommt_nicht_ohne_hinweis(con):
    roh(con, "kauf", "2026-05-04", papier_id=2, stueck_e6=3 * MIO, netto_ct=3000, quelle="hand", einstand_quelle="eigen", beleg_erwartet=0)
    bericht(con, 200, "2026-09-30", ("ZZ00BBBB0002", 3, 2), ("ZZ00AAAA0001", 10, 1))
    bank.abgleichen(con, 200)
    assert zeile(con, 2)["status"] == "ok"


def test_handbuchung_zaehlt_im_ist(con):
    roh(con, "kauf", "2026-05-04", papier_id=1, stueck_e6=5 * MIO, netto_ct=3000, quelle="hand", einstand_quelle="eigen")
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 15, 1))
    bank.abgleichen(con, 200)
    assert zeile(con, 1)["app_e6"] == 15 * MIO and zeile(con, 1)["grund"] == "Beleg fehlt noch"


def test_pruefpunkt_erledigt_sich_wenn_buchung_kommt(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 15, 1))
    bank.abgleichen(con, 200)
    roh(con, "kauf", "2026-06-01", papier_id=1, stueck_e6=5 * MIO, netto_ct=50000)
    bank.nachbewerten(con)
    assert offen(con) == [] and zeile(con, 1)["status"] == "ok"
    assert con.execute("SELECT loesung FROM pruefpunkt").fetchone()[0] == "von selbst"


def test_idempotent_und_quittiert_bleibt(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 4, 1))
    bank.nachbewerten(con)
    con.execute("UPDATE abgleich SET status = 'quittiert'")
    vorher = [tuple(r) for t in ("abgleich", "pruefpunkt", "beleg_bezug") for r in con.execute(f"SELECT * FROM {t}")]
    bank.nachbewerten(con)
    bank.nachbewerten(con)
    assert [tuple(r) for t in ("abgleich", "pruefpunkt", "beleg_bezug") for r in con.execute(f"SELECT * FROM {t}")] == vorher


def test_neuer_bericht_gleicher_stichtag_ersetzt_alte_zeilen(con):
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10, 1), ("ZZ00BBBB0002", 2, 2))
    bank.nachbewerten(con)
    bericht(con, 201, "2026-09-30", ("ZZ00AAAA0001", 10, 1))
    bank.nachbewerten(con)
    assert zeile(con, 2) is None and offen(con) == []


def kurs(con, pid, datum, k):
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?, 'yahoo', ?, 'EUR', 'ok')", (pid, datum, k))


def test_kursgegenprobe(con):
    kurs(con, 1, "2026-06-30", 104.0)
    kurs(con, 1, "2026-09-30", 112.0)
    bericht(con, 200, "2026-06-30", ("ZZ00AAAA0001", 10, 1, {"marktwert_ct": 100000, "kurs": 100.0, "kurs_waehrung": "EUR"}))
    bank.nachbewerten(con)
    assert zeile(con, 1, "2026-06-30")["kursabweichung"] == pytest.approx(0.04)
    assert offen(con) == []   # einmal über 3 %: noch nichts
    bericht(con, 201, "2026-09-30", ("ZZ00AAAA0001", 10, 1, {"marktwert_ct": 107000, "kurs": 107.0, "kurs_waehrung": "EUR"}))
    bank.nachbewerten(con)
    assert [(a, p) for a, p, _ in offen(con)] == [("kurs_unplausibel", 1)]   # zweimal in Folge über 3 %


def test_kursgegenprobe_ueber_zehn_prozent_sofort(con):
    kurs(con, 1, "2026-09-30", 120.0)
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 10, 1, {"marktwert_ct": 100000}))
    bank.nachbewerten(con)
    p = con.execute("SELECT art, unterart FROM pruefpunkt").fetchone()
    assert tuple(p) == ("kurs_unplausibel", "quelle_pruefen")


def test_laeuft_als_haken_nach_jedem_schreibvorgang(con, monkeypatch):
    monkeypatch.setattr(db, "NACHBEWERTUNG", [bank.nachbewerten])
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 15, 1))
    buchen.anlegen(con, {"art": "kauf", "isin": "ZZ00AAAA0001", "datum": "2026-06-01", "stueck": 5, "netto": 500.0})
    assert zeile(con, 1)["status"] == "hinweis" and zeile(con, 1)["grund"] == "Beleg fehlt noch"


@pytest.mark.messung
def test_schnell_genug_fuer_den_haken():
    con = muster.bauen()
    isins = [r[0] for r in con.execute("SELECT id FROM papier WHERE ist_index = 0")]
    for q, stichtag in enumerate(f"{j}-{m}" for j in range(2017, 2026) for m in ("03-31", "06-30", "09-30", "12-31")):
        dokument(con, 1000 + q)
        for i, pid in enumerate(isins, 1):
            con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, stueck_e6, marktwert_ct)
                           VALUES ('eigen', ?, ?, ?, ?, 'x', ?, 100000)""", (stichtag, 1000 + q, i, pid, 10 * MIO))
    bank.nachbewerten(con)
    t0 = time.perf_counter()
    bank.nachbewerten(con)
    dauer = time.perf_counter() - t0
    assert dauer < 0.5, dauer


QUARTALE = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]


def _quartale(con, stueck, ab=200, tage=QUARTALE):
    for i, tag in enumerate(tage):
        bericht(con, ab + i, tag, ("ZZ00AAAA0001", stueck, 1))


def test_eine_frage_je_papier_fuer_alle_stichtage_gleicher_ursache(con):
    """Fehlender Eingang vor dem ersten Bericht: jeder Stichtag weicht um dasselbe ab; eine Frage, die alle nennt."""
    con.execute("UPDATE buchung SET datum = '2025-01-02'")
    _quartale(con, 15)
    bank.nachbewerten(con)
    assert len([z for t in QUARTALE if (z := zeile(con, 1, t))["status"] == "abweichung"]) == 7     # Abgleich zeigt jeden
    (art, pid, d), = offen(con)
    assert (art, pid, d["stichtag"], d["anzahl"], d["von"], d["bis"]) == ("eingang_ohne_beleg", 1, "2025-03-31", 7, "2025-03-31", "2026-09-30")
    assert "Betrifft 7 Depotauszüge, 31.03.2025 bis 30.09.2026." in con.execute("SELECT text FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]


def test_quittieren_gilt_fuer_die_ganze_gruppe_danach_die_naechste_ursache(con):
    from lotwise.einlesen import antworten
    con.execute("UPDATE buchung SET datum = '2025-01-02'")
    _quartale(con, 15, tage=QUARTALE[:3])
    _quartale(con, 20, ab=300, tage=QUARTALE[3:])                     # ab Q4 2025 fehlt noch ein zweiter Eingang
    bank.nachbewerten(con)
    (_, _, d), = offen(con)
    assert d["stichtage"] == QUARTALE[:3]
    pp = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    antworten.antworten(con, pp, "von_hand", {"buchung": {"art": "einlieferung", "depot": "eigen", "datum": "2025-01-10",
                                                          "isin": "ZZ00AAAA0001", "stueck": "5", "netto": "50"}})
    assert {zeile(con, 1, t)["status"] for t in QUARTALE[:3]} <= {"ok", "hinweis"}         # Hinweis: Beleg zur Handbuchung fehlt
    (_, _, d), = offen(con)                                         # jetzt die nächste Ursache, wieder eine Frage
    assert d["stichtage"] == QUARTALE[3:] and d["bank"] == 20.0 and d["app"] == 15.0


def test_quittieren_quittiert_alle_stichtage_der_frage(con):
    from lotwise.einlesen import antworten
    con.execute("UPDATE buchung SET datum = '2025-01-02'")
    _quartale(con, 15)
    bank.nachbewerten(con)
    pp = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    con.execute("UPDATE pruefpunkt SET art = 'bestand_abweichung' WHERE id = ?", (pp,))   # quittieren geht bei bestand_abweichung
    con.commit()
    antworten.antworten(con, pp, "quittieren")
    assert {zeile(con, 1, t)["status"] for t in QUARTALE} == {"quittiert"} and offen(con) == []


def test_offene_einzelfragen_gehen_in_der_zusammengefassten_auf(con):
    """Bestand aus der Zeit der Einzelfragen: je Stichtag eine offene Frage; danach nur noch die früheste offen."""
    con.execute("UPDATE buchung SET datum = '2025-01-02'")
    _quartale(con, 15)
    for t in QUARTALE:
        con.execute("""INSERT INTO pruefpunkt(art, schluessel, papier_id, text, daten) VALUES ('eingang_ohne_beleg', ?, 1, 'alt', '{}')""",
                    (f"eingang_ohne_beleg:eigen:{t}:1",))
    bank.nachbewerten(con)
    assert [r[0] for r in con.execute("SELECT schluessel FROM pruefpunkt WHERE status = 'offen'")] == ["eingang_ohne_beleg:eigen:2025-03-31:1"]
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE loesung = 'von selbst'").fetchone()[0] == 6


def _kursreihe(con, paare, ab=300):
    """paare: [(stichtag, yahoo-kurs, bank-kurs)]; Bestand 10 Stück an jedem Stichtag."""
    con.execute("UPDATE buchung SET datum = '2025-01-02'")
    for i, (tag, y, b) in enumerate(paare):
        kurs(con, 1, tag, y)
        bericht(con, ab + i, tag, ("ZZ00AAAA0001", 10, 1, {"marktwert_ct": round(b * 1000), "kurs": b, "kurs_waehrung": "EUR"}))


def _kursfragen(con):
    return [json.loads(r[0]) for r in con.execute(
        "SELECT daten FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel'")]


def test_eine_kursfrage_je_papier(con):
    _kursreihe(con, [("2025-03-31", 120.0, 100.0), ("2025-06-30", 100.0, 100.0), ("2025-09-30", 80.0, 100.0),
                     ("2025-12-31", 100.0, 100.0), ("2026-03-31", 125.0, 100.0)])
    db.schreibe(con, bank.nachbewerten)
    (d,) = _kursfragen(con)
    assert d["stichtage"] == ["2025-03-31", "2025-09-30", "2026-03-31"] and d["anzahl"] == 3


def test_fester_faktor_wird_erkannt_bankniveau_und_hinweis_statt_frage(con):
    """Yahoo rechnet ein Bezugsrecht zurück: vor dem Ereignis alle Kurse um denselben Faktor zu niedrig."""
    _kursreihe(con, [("2025-03-31", 87.0, 100.0), ("2025-06-30", 87.0, 100.0), ("2025-09-30", 87.1, 100.1),
                     ("2025-12-31", 100.0, 100.0)])
    kurs(con, 1, "2025-05-15", 91.35)                                   # ein Tag dazwischen: auch auf Bankniveau
    db.schreibe(con, bank.nachbewerten)
    assert _kursfragen(con) == []
    assert con.execute("SELECT kurs, roh, status, grund FROM kurs WHERE datum = '2025-05-15'").fetchone()[:] == \
        (pytest.approx(105.0, rel=1e-3), 91.35, "korrigiert", "faktor_bank")
    assert con.execute("SELECT kurs, grund FROM kurs WHERE datum = '2025-12-31'").fetchone()[:] == (100.0, None)
    z = zeile(con, 1, "2025-06-30")
    assert z["status"] == "hinweis" and "Faktor" in z["grund"]
    db.schreibe(con, bank.nachbewerten)                                 # bleibt so, auch nach neuem Rechnen
    assert _kursfragen(con) == [] and zeile(con, 1, "2025-06-30")["status"] == "hinweis"
    assert abs(zeile(con, 1, "2025-06-30")["kursabweichung"]) < 0.01


def test_wieder_offen_nur_beim_wiederoeffnen_gesetzt(con):
    """Der Vermerk entsteht nur, wenn eine von selbst erledigte Frage wirklich wieder aufgeht; jede weitere Nachbewertung lässt
    ihn unverändert (Vergleiche bleiben ruhig)."""
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 4, 1))
    bank.nachbewerten(con)
    assert "wieder_offen" not in json.loads(con.execute("SELECT daten FROM pruefpunkt").fetchone()[0])
    con.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst'")
    bank.nachbewerten(con)
    erst = json.loads(con.execute("SELECT daten FROM pruefpunkt").fetchone()[0])["wieder_offen"]
    time.sleep(1.1)
    bank.nachbewerten(con)
    bank.nachbewerten(con)
    assert json.loads(con.execute("SELECT daten FROM pruefpunkt").fetchone()[0])["wieder_offen"] == erst


def test_quelle_pruefen_hat_vorschlaege_und_bankkurse_mit_einem_klick(con):
    from lotwise.einlesen import antworten, pruefliste
    _kursreihe(con, [("2025-03-31", 120.0, 100.0), ("2025-06-30", 100.0, 100.0), ("2025-09-30", 80.0, 100.0)])
    db.schreibe(con, bank.nachbewerten)
    p = pruefliste.als_api(con, con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel'").fetchone())
    assert [v["antwort"] for v in p["vorschlaege"]] == ["handkurs", "kurs_ok", "sperren"] and all(v["fehlt"] == [] for v in p["vorschlaege"])
    with pytest.raises(buchen.Regelverstoss):                  # unendlich (JSON 1e999) machte Depot und Gesamtexport unlesbar
        antworten.antworten(con, p["id"], "handkurs", {"kurs": float("inf")})
    antworten.antworten(con, p["id"], "handkurs", p["vorschlaege"][0]["werte"])
    assert sorted(r[0] for r in con.execute("SELECT datum FROM kurs WHERE quelle = 'hand'")) == ["2025-03-31", "2025-09-30"]


def test_recht_im_bestand_nach_einer_massnahme_vor_dem_stichtag(con):
    """Anrecht im Bericht, die Wahldividende dazu war 30 Tage vor dem Stichtag: durchlaufendes Recht, keine Frage."""
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00AAAABR01', 'anrecht', 1)")
    roh(con, "wahldividende", "2026-08-31", papier_id=1, stueck_e6=MIO, netto_ct=1000, gegen_papier_id=1)
    bericht(con, 200, "2026-09-30", ("ZZ00AAAA0001", 11, 1), ("ZZ00AAAABR01", 10, None))
    bank.nachbewerten(con)
    assert offen(con) == [] and zeile(con, 1)["ursache"] == "recht"


def test_kursfrage_empfiehlt_bankkurse_nur_bei_festem_faktor(con):
    from lotwise.einlesen import pruefliste
    _kursreihe(con, [("2025-03-31", 120.0, 100.0), ("2025-06-30", 120.2, 100.0)])
    db.schreibe(con, bank.nachbewerten)
    p = pruefliste.als_api(con, con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel'").fetchone())
    assert [v["empfohlen"] for v in p["vorschlaege"]] == [True, False, False]


def test_kursfrage_ohne_festen_faktor_empfiehlt_nichts(con):
    from lotwise.einlesen import pruefliste
    _kursreihe(con, [("2025-03-31", 120.0, 100.0), ("2025-06-30", 100.0, 100.0), ("2025-09-30", 80.0, 100.0)])
    db.schreibe(con, bank.nachbewerten)
    p = pruefliste.als_api(con, con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel'").fetchone())
    assert not any(v["empfohlen"] for v in p["vorschlaege"])


def _drei_stichtage_mit_ausnahmen(con):
    """Quelle vor dem Ereignis überall um den Faktor 0,87 zu niedrig; dazwischen Tage, die schon geklärt sind."""
    _kursreihe(con, [("2025-03-31", 87.0, 100.0), ("2025-06-30", 87.0, 100.0), ("2025-09-30", 87.0, 100.0),
                     ("2025-12-31", 100.0, 100.0)])
    for tag, kurs_, roh_, status, grund in (("2025-05-05", 87.0, 0.87, "korrigiert", None),       # Einheitenfehler, schon mal 100
                                            ("2025-05-06", 300.0, 300.0, "gesperrt", None),
                                            ("2025-05-07", 87.0, 130.0, "ausreisser", None),
                                            ("2025-05-08", 98.0, 87.0, "korrigiert", "faktor_bank"),  # Zeitraum schon angeglichen
                                            ("2025-05-09", 87.0, 87.0, "ok", None)):
        con.execute("""INSERT INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, grund)
                       VALUES (1, ?, 'yahoo', ?, ?, 'EUR', ?, ?)""", (tag, kurs_, roh_, status, grund))
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (1, '2025-05-09', 'hand', 77.0, 'EUR', 'ok')")


def _tag(con, tag, quelle="yahoo"):
    return con.execute("SELECT kurs, status, grund FROM kurs WHERE datum = ? AND quelle = ?", (tag, quelle)).fetchone()[:]


def test_fester_faktor_laesst_geklaerte_kurse_in_ruhe(con):
    """87 ÷ 0,87 = 100 für den gewöhnlichen Tag; Einheitenfehler, gesperrte, schon angeglichene und Handkurse bleiben."""
    _drei_stichtage_mit_ausnahmen(con)
    db.schreibe(con, bank.nachbewerten)
    assert _tag(con, "2025-05-09") == (pytest.approx(100.0), "korrigiert", "faktor_bank")
    assert _tag(con, "2025-05-05") == (87.0, "korrigiert", None)            # vorher 0,87 ÷ 0,87 = 1,00
    assert _tag(con, "2025-05-06") == (300.0, "gesperrt", None)             # vorher 300 ÷ 0,87 = 344,83 und wieder nutzbar
    assert _tag(con, "2025-05-07") == (87.0, "ausreisser", None)
    assert _tag(con, "2025-05-08") == (98.0, "korrigiert", "faktor_bank")
    assert _tag(con, "2025-05-09", "hand") == (77.0, "ok", None)


def test_neupruefung_heilt_frueher_ueberschriebene_kurse(con):
    """Bestand mit einem festen Faktor: Rohwert ÷ 0,87 für alle Tage. Der Rohwert ist da, die Regeln setzen ihn neu."""
    from lotwise.einlesen import nachpruefung
    _kursreihe(con, [("2025-03-31", 87.0, 100.0), ("2025-06-30", 87.0, 100.0), ("2025-09-30", 87.0, 100.0),
                     ("2025-12-31", 100.0, 100.0)])
    for tag, roh_ in (("2025-05-05", 0.87), ("2025-05-06", 87.0), ("2025-05-07", 150.0), ("2025-05-08", 87.0), ("2025-05-09", 87.0)):
        con.execute("""INSERT INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, grund)
                       VALUES (1, ?, 'yahoo', ?, ?, 'EUR', 'korrigiert', 'faktor_bank')""", (tag, roh_ / 0.87, roh_))
    con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten, status, loesung)
                   VALUES ('kurs_unplausibel', 'quelle_pruefen', 'k:9', 1, 'x', '{"stichtage": ["2025-05-09"]}', 'erledigt', 'sperren')""")
    con.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
    con.commit()
    for _ in range(2):                                                      # ein zweiter Lauf ändert nichts mehr
        nachpruefung.lauf(con)
        assert _tag(con, "2025-05-05") == (pytest.approx(87.0), "korrigiert", None)      # Einheitenfehler: 0,87 mal 100
        assert _tag(con, "2025-05-06") == (pytest.approx(100.0), "korrigiert", "faktor_bank")    # zu Recht angeglichen
        assert _tag(con, "2025-05-07") == (87.0, "ausreisser", None)        # vorher 150 ÷ 0,87 = 172,41
        assert _tag(con, "2025-05-09") == (87.0, "gesperrt", "pruefliste")  # vom Nutzer gesperrt
        con.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
        con.commit()


def test_gesperrt_bleibt_auch_nach_dem_naechsten_kurslauf(con):
    import datetime as dt

    from lotwise.einlesen import antworten
    from lotwise.kurse import quellen
    _kursreihe(con, [("2025-03-31", 100.0, 100.0), ("2025-06-30", 115.0, 100.0)])
    db.schreibe(con, bank.nachbewerten)
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel'").fetchone()[0]
    antworten.antworten(con, p, "sperren", None)
    db.schreibe(con, lambda c: quellen._bewerten(c, 1, [], dt.date(2025, 7, 1)))
    assert _tag(con, "2025-06-30") == (115.0, "gesperrt", "pruefliste")

"""„Bankkurse nehmen“ an der Kursfrage: die Kurse der Quelle bekommen je Zeitraum zwischen zwei Stichtagen einen Faktor (Verhältnis
Quelle zu Bank am Stichtag), damit der Verlauf ohne Sprünge bleibt; dazwischen linear, an einer gebuchten Kapitalmaßnahme des
Papiers als Stufe; der Rohwert bleibt. Erfundene Kurse: Yahoo rechnet nach einer Kapitalmaßnahme am 01.07.2025 alles davor
um den Faktor 0,8 herunter."""
import datetime as dt

import pytest

from lotwise import db
from lotwise.abgleich import bank
from lotwise.einlesen import antworten, pruefliste
from tests.test_abgleich_bank import bericht, con, kurs  # noqa: F401  (Fixture)
from tests.zweiter_durchlauf import zweiter_durchlauf  # noqa: F401  (jede Neuprüfung hier auch ein zweites Mal)

EREIGNIS = "2025-07-01"


def _tage(von, bis):
    d, b = dt.date.fromisoformat(von), dt.date.fromisoformat(bis)
    while d <= b:
        if d.weekday() < 5:
            yield d.isoformat()
        d += dt.timedelta(1)


def _reihe(con):
    """Wahrer Kurs 100 vor dem Ereignis, 80 danach; Yahoo liefert überall 80 (zurückgerechnet). Bank an drei Stichtagen."""
    con.execute("UPDATE buchung SET datum = '2025-01-02'")
    for t in _tage("2025-01-02", "2025-12-31"):
        kurs(con, 1, t, 80.0)
    for i, (tag, b) in enumerate((("2025-03-31", 100.0), ("2025-06-30", 100.0), ("2025-09-30", 80.0))):
        bericht(con, 300 + i, tag, ("ZZ00AAAA0001", 10, 1, {"marktwert_ct": round(b * 1000), "kurs": b, "kurs_waehrung": "EUR"}))
    db.schreibe(con, bank.nachbewerten)


def _bankkurse_nehmen(con):
    p = pruefliste.als_api(con, con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel'").fetchone())
    assert p["daten"]["stichtage"] == ["2025-03-31", "2025-06-30"]
    antworten.antworten(con, p["id"], "handkurs", {"bankkurse": True})


def _verwendet(con):
    return dict(con.execute("SELECT datum, kurs FROM kurs WHERE papier_id = 1 AND quelle = 'yahoo' ORDER BY datum").fetchall())


def test_faktor_je_zeitraum_ohne_spruenge(con):
    _reihe(con)
    _bankkurse_nehmen(con)
    k = _verwendet(con)
    assert k["2025-03-31"] == pytest.approx(100.0) and k["2025-06-30"] == pytest.approx(100.0) and k["2025-01-02"] == pytest.approx(100.0)
    assert k["2025-09-30"] == pytest.approx(80.0) and k["2025-12-31"] == pytest.approx(80.0)
    werte = list(k.values())
    assert max(abs(b / a - 1) for a, b in zip(werte, werte[1:])) < 0.01       # kein Sprung von Tag zu Tag (sonst 25 %)
    assert {r[0] for r in con.execute("SELECT DISTINCT coalesce(roh, kurs) FROM kurs WHERE papier_id = 1 AND quelle = 'yahoo'")} == {80.0}
    assert con.execute("SELECT count(*) FROM kurs WHERE quelle = 'hand'").fetchone()[0] == 2       # Stichtage wie bisher


def test_gebuchte_massnahme_setzt_die_stufe_auf_ihren_tag(con):
    _reihe(con)
    db.schreibe(con, lambda c: c.execute("""INSERT INTO buchung(depot_id, papier_id, art, datum, stueck_e6, netto_ct, einstand_quelle,
                                            herkunft, quelle) VALUES ('eigen', 1, 'bezug', ?, 1000000, 5000, 'abrechnung', 'bezug', 'hand')""",
                                         (EREIGNIS,)))
    _bankkurse_nehmen(con)
    k = _verwendet(con)
    assert all(v == pytest.approx(100.0) for t, v in k.items() if t < EREIGNIS)
    assert all(v == pytest.approx(80.0) for t, v in k.items() if t >= EREIGNIS)


def test_spaeter_neu_bewertet_bleibt_der_faktor(con):
    _reihe(con)
    _bankkurse_nehmen(con)
    vorher = _verwendet(con)
    db.schreibe(con, bank.nachbewerten)
    from lotwise.kurse import quellen
    db.schreibe(con, lambda c: quellen._bewerten(c, 1, [], dt.date(2026, 1, 1)))
    assert _verwendet(con) == vorher


def test_neupruefung_zieht_frueher_beantwortete_fragen_nach(con):
    from lotwise.einlesen import nachpruefung
    _reihe(con)
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel'").fetchone()[0]
    # so antworteten Bestände bis Regelfassung 8: nur Handkurse an den Stichtagen
    for t in ("2025-03-31", "2025-06-30"):
        con.execute("""INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status, grund)
                       VALUES (1, ?, 'hand', 100.0, 'EUR', 'ok', 'Bankkurs, Antwort Prüfliste')""", (t,))
    con.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = 'handkurs' WHERE id = ?", (p,))
    dokument_da = con.execute("SELECT 1 FROM dokument LIMIT 1").fetchone()
    assert dokument_da
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    con.commit()
    nachpruefung.lauf(con)
    k = _verwendet(con)
    assert k["2025-01-02"] == pytest.approx(100.0) and k["2025-12-31"] == pytest.approx(80.0)


def test_spaetere_antwort_behaelt_die_frueheren_stichtage(con):
    """Zwei Fragen nacheinander mit „Bankkurse nehmen“ beantwortet: alle so beantworteten Stichtage bleiben Stützstellen mit
    ihrem eigenen Faktor; das Ergebnis hängt nicht von der Reihenfolge der Antworten ab."""
    con.execute("UPDATE buchung SET datum = '2025-01-02'")
    for t in _tage("2025-01-02", "2025-12-31"):
        kurs(con, 1, t, 80.0)
    for i, tag in enumerate(("2025-03-31", "2025-06-30")):
        bericht(con, 300 + i, tag, ("ZZ00AAAA0001", 10, 1, {"marktwert_ct": 100000, "kurs": 100.0, "kurs_waehrung": "EUR"}))
    db.schreibe(con, bank.nachbewerten)
    _bankkurse_nehmen(con)
    bericht(con, 310, "2025-09-30", ("ZZ00AAAA0001", 10, 1, {"marktwert_ct": 100000, "kurs": 100.0, "kurs_waehrung": "EUR"}))
    db.schreibe(con, bank.nachbewerten)
    p = pruefliste.als_api(con, con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel'").fetchone())
    assert p["daten"]["stichtage"] == ["2025-09-30"]
    antworten.antworten(con, p["id"], "handkurs", {"bankkurse": True})
    k = _verwendet(con)
    assert all(k[t] == pytest.approx(100.0) for t in ("2025-01-02", "2025-06-30", "2025-07-01", "2025-09-30"))


def _fremdwaehrung(con, devisen_ab="2025-01-01"):
    """Papier mit Quelle in HKD (überall 80 HKD), Bank in EUR: 10 EUR an zwei Stichtagen, 8 EUR danach; 0,1 EUR je HKD."""
    from tests.muster.depot import papier, roh
    papier(con, "ZZ00HKDA0003", pid=3, kursquelle="yahoo", symbol="H.HK", waehrung="HKD", art="Aktie")
    roh(con, "kauf", "2025-01-02", papier_id=3, stueck_e6=10 * 10**6, netto_ct=10000)
    for t in _tage(devisen_ab, "2025-12-31"):
        con.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('HKD', ?, 0.1, 'ezb')", (t,))
    for t in _tage("2025-01-02", "2025-12-31"):
        con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (3, ?, 'yahoo', 80.0, 'HKD', 'ok')", (t,))
    for i, (tag, b) in enumerate((("2025-03-31", 10.0), ("2025-06-30", 10.0), ("2025-09-30", 8.0))):
        bericht(con, 400 + i, tag, ("ZZ00HKDA0003", 10, 3, {"marktwert_ct": round(b * 1000), "kurs": b, "kurs_waehrung": "EUR"}))


def test_quelle_in_fremdwaehrung_wird_umgerechnet_verglichen(con):
    from lotwise.kurse import reihen
    _fremdwaehrung(con)
    db.schreibe(con, bank.nachbewerten)
    p = pruefliste.als_api(con, con.execute("""SELECT * FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel'
                                               AND papier_id = 3""").fetchone())
    assert p["daten"]["stichtage"] == ["2025-03-31", "2025-06-30"]
    antworten.antworten(con, p["id"], "handkurs", {"bankkurse": True})
    z = {t: (k, r, w) for t, k, r, w in con.execute(
        "SELECT datum, kurs, coalesce(roh, kurs), waehrung FROM kurs WHERE papier_id = 3 AND quelle = 'yahoo' ORDER BY datum")}
    assert z["2025-03-31"] == (pytest.approx(100.0), 80.0, "HKD") and z["2025-06-30"][0] == pytest.approx(100.0)
    k = reihen.kurs_eur(con)
    con.execute("DELETE FROM kurs WHERE papier_id = 3 AND quelle = 'hand'")   # nur die Quelle: umgerechnet exakt beim Bankkurs
    k = reihen.kurs_eur(con)
    assert k(3, "2025-03-31") == pytest.approx(10.0) and k(3, "2025-06-30") == pytest.approx(10.0)
    assert k(3, "2025-09-30") == pytest.approx(8.0)
    werte = [v[0] for v in z.values()]
    assert max(abs(b / a - 1) for a, b in zip(werte, werte[1:])) < 0.01


def test_ohne_waehrungskurs_am_stichtag_keine_stuetzstelle(con):
    _fremdwaehrung(con, devisen_ab="2025-10-01")
    db.schreibe(con, lambda c: None)
    assert db.schreibe(con, lambda c: bank.faktor_je_zeitraum(c, 3, ["2025-03-31", "2025-06-30"])) == 0
    assert {r[0] for r in con.execute("SELECT DISTINCT kurs FROM kurs WHERE papier_id = 3 AND quelle = 'yahoo'")} == {80.0}

"""Einheit und Währung der Kurse festlegen (Antworten der Prüfliste): Wirkung auf gespeicherte und künftige Kurse und der Rückweg.
Nur erfundene Daten."""
import datetime as dt
import json

import pytest

from lotwise import db
from lotwise.einlesen import antworten, pruefliste
from lotwise.kern.buchen import Konflikt, Regelverstoss
from lotwise.kurse import quellen, reihen
from tests.muster.depot import dokument, leere_db, papier, roh
from tests.test_kurse_quellen import Netz, chart, lauf, zeilen

ALT = [("2026-11-30", 0.99), ("2026-12-01", 0.991), ("2026-12-02", 0.992)]
NEU = [("2026-12-03", 99.3), ("2026-12-04", 99.4), ("2026-12-07", 99.2), ("2026-12-08", 99.5), ("2026-12-09", 99.6), ("2026-12-10", 99.7), ("2026-12-11", 99.8)]


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "k.sqlite")
    papier(c, "ZZ00AAAA0001", pid=1, kursquelle="yahoo", symbol="AAAA.DE")
    roh(c, "kauf", "2026-01-05", papier_id=1, stueck_e6=10 * 10**6, netto_ct=10000)
    return c


def _frage(con, unterart):
    r = con.execute("SELECT id FROM pruefpunkt WHERE unterart = ? AND status = 'offen'", (unterart,)).fetchone()
    return r and pruefliste.als_api(con, pruefliste.zeile(con, r[0]))


def _kurse(con):
    return [(z["datum"], z["kurs"], z["roh"], z["status"]) for z in zeilen(con)]


@pytest.mark.parametrize("anleihe, antwort, faktor", [(False, "prozent", 0.01), (False, "je_stueck", 1), (True, "prozent", 1), (True, "je_stueck", 100)])
def test_einheit_ab_dem_tag(con, anleihe, antwort, faktor):
    if anleihe:
        con.execute("UPDATE papier SET art = 'Anleihe'")
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT + NEU)})
    lauf(con, netz)
    p = _frage(con, "einheitenwechsel")
    assert p["antworten"] == ["prozent", "je_stueck", "sperren", "handkurs"] and p["daten"]["tag"] == NEU[0][0]
    vorher = _kurse(con)
    assert {s for t, _, _, s in vorher if t >= NEU[0][0]} == {"gesperrt"}
    for _ in range(2):
        antworten.antworten(con, p["id"], antwort)
        danach = _kurse(con)
        assert danach[:3] == vorher[:3]
        assert danach[3:] == [(t, pytest.approx(k * faktor), k, "ok" if faktor == 1 else "korrigiert") for t, k in NEU]
        antworten.wieder_oeffnen(con, [p["id"]])
        assert _kurse(con) == vorher and _frage(con, "einheitenwechsel")
    antworten.antworten(con, p["id"], antwort)                      # und für die Kurse danach
    netz.antworten["AAAA.DE"] = chart("AAAA.DE", NEU + [("2026-12-14", 99.9)])
    lauf(con, netz)
    assert _kurse(con)[-1][:3] == ("2026-12-14", pytest.approx(99.9 * faktor), 99.9)
    assert _frage(con, "einheitenwechsel") is None


def test_waehrung_neu_und_zurueck(con):
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)], waehrung="USD")})
    lauf(con, netz)
    p = _frage(con, "waehrungswechsel")
    assert p["antworten"] == ["waehrung_neu", "waehrung_alt", "handkurs"]
    assert (p["daten"]["tag"], p["daten"]["kurs"], p["daten"]["waehrung"]) == ("2026-12-14", 10.0, "USD")
    w = lambda: con.execute("SELECT waehrung FROM papier WHERE id = 1").fetchone()[0]          # noqa: E731
    for _ in range(2):
        antworten.antworten(con, p["id"], "waehrung_neu")
        assert w() == "USD"
        antworten.wieder_oeffnen(con, [p["id"]])
        assert w() == "EUR" and _frage(con, "waehrungswechsel")["daten"] == p["daten"]
    lauf(con, netz)
    assert zeilen(con) == []
    antworten.antworten(con, p["id"], "waehrung_neu")
    lauf(con, netz)
    assert [(z["kurs"], z["waehrung"]) for z in zeilen(con)] == [(10.0, "USD")]


def test_waehrung_alt_und_zurueck(con):
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)], waehrung="USD")})
    lauf(con, netz)
    p = _frage(con, "waehrungswechsel")
    antworten.antworten(con, p["id"], "waehrung_alt")
    antworten.wieder_oeffnen(con, [p["id"]])
    assert db.einstellung(con, "kurs_waehrung", None) is None
    lauf(con, netz)
    assert zeilen(con) == []
    antworten.antworten(con, p["id"], "waehrung_alt")
    lauf(con, netz)
    assert [(z["kurs"], z["waehrung"]) for z in zeilen(con)] == [(10.0, "EUR")]


def test_kurs_von_hand_mit_eigenem_tag(con):
    """Eine Frage ohne Kurstag braucht den Tag vom Nutzer; unmögliche Tage weist sie ab."""
    con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text) VALUES ('kurs_unplausibel', 'keine_kurse', 'kurs_unplausibel:keine_kurse:1:None', 1, 'x')")
    con.commit()
    p = _frage(con, "keine_kurse")
    assert p["antworten"] == ["handkurs"]
    morgen = (dt.date.today() + dt.timedelta(1)).isoformat()
    for tag in (None, "", "2026-02-30", morgen, "1969-12-31", 5):
        with pytest.raises(Regelverstoss) as f:
            antworten.antworten(con, p["id"], "handkurs", {"kurs": 12.5, "tag": tag})
        assert list(f.value.felder) == (["antwort"] if tag is None else ["tag"])
    antworten.antworten(con, p["id"], "handkurs", {"kurs": 12.5, "tag": "2026-12-01"})
    assert [(z["datum"], z["kurs"], z["quelle"]) for z in zeilen(con)] == [("2026-12-01", 12.5, "hand")]
    assert reihen.kurs_eur(con)(1, "2026-12-01") == 12.5


def test_waehrung_alt_und_zurueck_nach_einem_abruf(con):
    """Irrtümlich „weiter in Euro“, dann holt der Abruf Kurse: Die Rücknahme entfernt genau diese, und der nächste Abruf holt sie in der richtigen Währung."""
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT)})
    lauf(con, netz)
    con.execute("UPDATE kurs SET abgerufen = '2026-12-02T23:15:00'")
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (1, '2026-12-11', 'hand', 1.0, 'EUR', 'ok')")
    con.commit()
    netz.antworten["AAAA.DE"] = chart("AAAA.DE", ALT + [("2026-12-14", 1.11)], waehrung="USD")
    lauf(con, netz)
    p, vorher = _frage(con, "waehrungswechsel"), zeilen(con)
    antworten.antworten(con, p["id"], "waehrung_alt")
    lauf(con, netz)
    assert [(z["datum"], z["waehrung"]) for z in zeilen(con)][-1] == ("2026-12-14", "EUR")
    antworten.wieder_oeffnen(con, [p["id"]])
    assert zeilen(con) == vorher and _frage(con, "waehrungswechsel")
    antworten.antworten(con, p["id"], "waehrung_neu")
    lauf(con, netz)
    assert [(z["kurs"], z["waehrung"]) for z in zeilen(con)][-1] == (1.11, "USD")


@pytest.mark.parametrize("vorher", [None, 5, "Unsinn", "E1R", ["EUR"]])
def test_waehrung_neu_ohne_brauchbaren_stand_davor(con, vorher):
    """Aus einer beschädigten Datei: Die Frage lässt sich nicht wieder öffnen, und nichts ändert sich."""
    lauf(con, Netz({"AAAA.DE": chart("AAAA.DE", [("2026-12-14", 10.0)], waehrung="USD")}))
    p = _frage(con, "waehrungswechsel")
    antworten.antworten(con, p["id"], "waehrung_neu")
    daten = {k: v for k, v in {**p["daten"], "waehrung_vorher": vorher}.items() if v is not None}
    con.execute("UPDATE pruefpunkt SET daten = ? WHERE id = ?", (json.dumps(daten), p["id"]))
    con.commit()
    with pytest.raises(Konflikt) as f:
        antworten.wieder_oeffnen(con, [p["id"]])
    assert f.value.grund == "kein_rueckweg" and con.execute("SELECT waehrung FROM papier WHERE id = 1").fetchone()[0] == "USD"


def test_waehrung_neu_und_zurueck_nach_einem_abruf(con):
    """Irrtümlich „jetzt in USD“, dann holt der Abruf Kurse: Die Rücknahme entfernt genau diese, und der nächste Abruf holt sie in Euro."""
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT)})
    lauf(con, netz)
    con.execute("UPDATE kurs SET abgerufen = '2026-12-02T23:15:00'")
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (1, '2026-12-11', 'hand', 1.0, 'USD', 'ok')")
    con.commit()
    netz.antworten["AAAA.DE"] = chart("AAAA.DE", ALT + [("2026-12-14", 1.01)], waehrung="USD")
    lauf(con, netz)
    p, vorher = _frage(con, "waehrungswechsel"), zeilen(con)
    antworten.antworten(con, p["id"], "waehrung_neu")
    lauf(con, netz)
    assert [(z["datum"], z["waehrung"]) for z in zeilen(con)][-1] == ("2026-12-14", "USD")
    antworten.wieder_oeffnen(con, [p["id"]])
    assert zeilen(con) == vorher and _frage(con, "waehrungswechsel")
    antworten.antworten(con, p["id"], "waehrung_alt")
    lauf(con, netz)
    assert [(z["datum"], z["kurs"], z["waehrung"]) for z in zeilen(con)][-1] == ("2026-12-14", 1.01, "EUR")


def test_ruecknahme_waehrend_der_abruf_laeuft(con):
    """Der Lauf plante noch mit USD: Nach der Rücknahme darf er unter dieser Währung nichts mehr speichern."""
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT, waehrung="USD")})
    lauf(con, netz)
    p = _frage(con, "waehrungswechsel")
    antworten.antworten(con, p["id"], "waehrung_neu")

    def dazwischen(url):
        antworten.wieder_oeffnen(con, [p["id"]])
        return netz(url)
    lauf(con, dazwischen)
    assert zeilen(con) == [] and _frage(con, "waehrungswechsel")


class Fenster(Netz):
    """Wie die Quelle: Ohne die ganze Historie nennt sie nur den letzten Monat vor `heute`."""
    def __init__(self, punkte, waehrung="EUR"):
        super().__init__()
        self.punkte, self.waehrung, self.heute = punkte, waehrung, None

    def lauf(self, con, heute):
        self.heute = dt.date.fromisoformat(heute)
        return lauf(con, self, heute=self.heute)

    def __call__(self, url):
        if "/chart/" in url:
            ab = "" if "period1" in url else (self.heute - dt.timedelta(31)).isoformat()
            self.antworten["AAAA.DE"] = chart("AAAA.DE", [x for x in self.punkte if ab <= x[0] <= self.heute.isoformat()], waehrung=self.waehrung)
        return super().__call__(url)


TAGE = [("2026-09-28", 10.0), ("2026-09-29", 10.1), ("2026-09-30", 10.2), ("2026-10-05", 10.3), ("2026-10-06", 10.4), ("2026-12-14", 10.5)]


@pytest.mark.parametrize("verkauft", [False, True])
@pytest.mark.parametrize("antwort", ["waehrung_alt", "waehrung_neu"])
def test_ruecknahme_nach_mehr_als_einem_monat_laesst_keine_luecke(con, antwort, verkauft):
    netz = Fenster(TAGE)
    netz.lauf(con, "2026-10-01")
    con.execute("UPDATE kurs SET abgerufen = '2026-10-01T23:15:00'")
    con.commit()
    netz.waehrung = "USD"
    netz.lauf(con, "2026-10-06")
    p = _frage(con, "waehrungswechsel")
    antworten.antworten(con, p["id"], antwort)
    netz.lauf(con, "2026-10-06")
    assert [z["datum"] for z in zeilen(con)] == [t for t, _ in TAGE[:5]]
    if verkauft:
        roh(con, "verkauf", "2026-10-20", papier_id=1, stueck_e6=10 * 10**6, netto_ct=10000)
        con.commit()
    netz.waehrung = "EUR"                                            # die Quelle nennt wieder selbst Euro
    if antwort == "waehrung_alt" and not verkauft:
        netz.lauf(con, "2026-12-16")
        assert len(zeilen(con)) == 6
    antworten.wieder_oeffnen(con, [p["id"]])
    assert [z["datum"] for z in zeilen(con)] == [t for t, _ in TAGE[:3]]
    netz.lauf(con, "2026-12-16")
    assert [(z["datum"], z["kurs"], z["waehrung"]) for z in zeilen(con)] == [(t, k, "EUR") for t, k in TAGE[:5 if verkauft else 6]]
    netz.adressen.clear()
    netz.lauf(con, "2026-12-16")
    assert not any("period1" in u for u in netz.adressen)            # nur einmal die ganze Historie


def test_neu_holen_wartet_auf_die_antwort(con):
    """Solange die Frage nach der Währung offen ist, geht die Vormerkung nicht verloren, auch wenn viele Läufe nichts speichern. Die neue Währung liegt
    weit neben der alten: Das macht daraus kein anderes Papier."""
    netz = Fenster(TAGE[:3])
    netz.lauf(con, "2026-10-01")
    con.execute("UPDATE kurs SET abgerufen = '2026-10-01T23:15:00'")
    con.commit()
    netz.punkte, netz.waehrung = [(t, round(k * 7.46, 4)) for t, k in TAGE], "DKK"
    netz.lauf(con, "2026-10-06")
    p = _frage(con, "waehrungswechsel")
    antworten.antworten(con, p["id"], "waehrung_alt")
    netz.lauf(con, "2026-10-06")
    antworten.wieder_oeffnen(con, [p["id"]])
    for _ in range(4):
        netz.lauf(con, "2026-12-16")
    assert len(zeilen(con)) == 3
    antworten.antworten(con, p["id"], "waehrung_neu")
    netz.lauf(con, "2026-12-16")
    assert [(z["datum"], z["waehrung"]) for z in zeilen(con)] == [(t, "EUR" if i < 3 else "DKK") for i, (t, _) in enumerate(TAGE)]
    assert _frage(con, "anderes_papier") is None


@pytest.mark.parametrize("unterart, antwort, kaputt", [
    ("waehrungswechsel", "waehrung_alt", {"waehrung": 5}), ("waehrungswechsel", "waehrung_alt", {"waehrung": ["USD"]}), ("waehrungswechsel", "waehrung_alt", {"waehrung": "U1D"}),
    ("einheitenwechsel", "prozent", {}), ("einheitenwechsel", "prozent", {"tag": 5}), ("einheitenwechsel", "prozent", {"tag": "2026-02-30"})])
def test_unsinnige_angaben_einer_frage(con, unterart, antwort, kaputt):
    """Aus einer eingespielten Datei: Wieder öffnen und Antworten werden abgewiesen, und nichts ändert sich."""
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT + NEU) if unterart == "einheitenwechsel" else chart("AAAA.DE", [("2026-12-14", 10.0)], waehrung="USD")})
    lauf(con, netz)
    p = _frage(con, unterart)
    antworten.antworten(con, p["id"], antwort)
    con.execute("UPDATE pruefpunkt SET daten = ? WHERE id = ?", (json.dumps(kaputt), p["id"]))
    con.commit()
    stand = lambda: (_kurse(con), [tuple(r) for r in con.execute("SELECT * FROM einstellung ORDER BY 1")], pruefliste.zeile(con, p["id"])["status"])      # noqa: E731
    vorher = stand()
    with pytest.raises(Konflikt) as f:
        antworten.wieder_oeffnen(con, [p["id"]])
    assert f.value.grund == "kein_rueckweg" and stand() == vorher
    con.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ?", (p["id"],))
    con.commit()
    vorher = stand()
    with pytest.raises(Regelverstoss):
        antworten.antworten(con, p["id"], antwort)
    assert stand() == vorher


@pytest.mark.parametrize("unterart, antwort", [("waehrungswechsel", "waehrung_neu"), ("waehrungswechsel", "waehrung_alt"), ("einheitenwechsel", "prozent")])
def test_frage_ohne_papier_legt_den_kurslauf_nicht_lahm(con, unterart, antwort):
    """Aus einer eingespielten Datei: Rücknahme und Antwort werden abgewiesen, und die Kurse kommen weiter."""
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT)})
    nr = con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten, status, loesung, erledigt) VALUES
                        ('kurs_unplausibel', ?, 'kurs_unplausibel:x:9:USD', NULL, 'Frage', ?, 'erledigt', ?, '2026-12-01T10:00:00')""",
                     (unterart, json.dumps({"tag": "2026-12-01", "waehrung": "USD", "waehrung_vorher": "EUR"}), antwort)).lastrowid
    con.commit()
    vorher = [tuple(r) for r in con.execute("SELECT * FROM einstellung ORDER BY 1")]
    with pytest.raises(Konflikt) as f:
        antworten.wieder_oeffnen(con, [nr])
    assert f.value.grund == "kein_rueckweg"
    con.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ?", (nr,))
    con.commit()
    with pytest.raises(Regelverstoss):
        antworten.antworten(con, nr, antwort)
    assert [tuple(r) for r in con.execute("SELECT * FROM einstellung ORDER BY 1")] == vorher
    assert lauf(con, netz)["ergebnis"] == "ok" and len(zeilen(con)) == 3


def test_unbrauchbare_vormerkungen_verschwinden(con):
    """Ein Konto, in dem schon eine steht, bekommt wieder Kurse; die brauchbare wird erledigt."""
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT)})
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?)", (quellen.NEU_HOLEN, json.dumps({"None": 0, "x": 1, "99": 0, "1": 0})))
    con.commit()
    assert lauf(con, netz)["ergebnis"] == "ok" and len(zeilen(con)) == 3
    assert db.einstellung(con, quellen.NEU_HOLEN) == {}
    con.execute("UPDATE einstellung SET wert = ? WHERE schluessel = ?", (json.dumps({"None": 0}), quellen.NEU_HOLEN))
    con.commit()
    lauf(con, netz)                                                  # auch wenn sonst nichts vorgemerkt ist
    assert db.einstellung(con, quellen.NEU_HOLEN) == {}


def _offene_waehrungsfrage(con, pid, symbol):
    con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kurs_unplausibel', 'waehrungswechsel', ?, ?, 'Frage', ?)""",
                (f"kurs_unplausibel:waehrungswechsel:{pid}:USD", pid, json.dumps({"tag": "2026-12-01", "waehrung": "USD"})))


def test_offene_waehrungsfrage_laesst_anderen_vormerkungen_den_vortritt(con, monkeypatch):
    """Ein Platz je Lauf für Vorgemerktes: Das zweite Papier kommt dran, die Vormerkung des ersten bleibt bis zur Antwort."""
    abruf = quellen.Abruf
    monkeypatch.setattr(quellen, "Abruf", lambda n, s: abruf(n, s, 2))
    for pid, s in ((2, "BBBB.DE"), (3, "CCCC.DE")):
        papier(con, f"ZZ00AAAA000{pid}", pid=pid, kursquelle="yahoo", symbol=s)
        roh(con, "kauf", "2026-01-05", papier_id=pid, stueck_e6=10**6, netto_ct=1000)
        roh(con, "verkauf", "2026-11-20", papier_id=pid, stueck_e6=10**6, netto_ct=1000)
        con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, symbol, abgerufen) VALUES (?, '2026-11-18', 'yahoo', 1, 1, 'EUR', 'ok', ?, '2026-11-18T23:00:00')", (pid, s))
    _offene_waehrungsfrage(con, 2, "BBBB.DE")
    quellen.neu_holen_vormerken(con, [2, 3])
    con.commit()
    alle = [("2026-11-18", 1.0), ("2026-11-19", 1.01), ("2026-11-20", 1.02)]
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT), "BBBB.DE": chart("BBBB.DE", alle, waehrung="USD"), "CCCC.DE": chart("CCCC.DE", alle)})
    for _ in range(4):
        lauf(con, netz)
    assert len(zeilen(con, 3)) == 3 and set(db.einstellung(con, quellen.NEU_HOLEN)) == {"2"}
    for _ in range(4):
        lauf(con, netz)
    assert set(db.einstellung(con, quellen.NEU_HOLEN)) == {"2"}
    netz.antworten["BBBB.DE"] = chart("BBBB.DE", alle)
    for _ in range(3):
        lauf(con, netz)
    assert len(zeilen(con, 2)) == 3 and db.einstellung(con, quellen.NEU_HOLEN) == {}


@pytest.mark.parametrize("verkauft", [False, True])
@pytest.mark.parametrize("liefert", ["404", "USD"])
def test_offene_waehrungsfrage_holt_nicht_jedes_mal_alles(con, verkauft, liefert):
    """Höchstens dreimal die ganze Historie, danach nur den letzten Monat; passt die Währung wieder, einmal alles und die Lücke ist zu."""
    netz = Fenster(TAGE[:3])
    netz.lauf(con, "2026-10-01")
    if verkauft:
        roh(con, "verkauf", "2026-10-20", papier_id=1, stueck_e6=10 * 10**6, netto_ct=10000)
    _offene_waehrungsfrage(con, 1, "AAAA.DE")
    quellen.neu_holen_vormerken(con, [1])
    con.commit()
    netz.punkte, netz.waehrung = TAGE, "USD"
    netz.adressen.clear()
    aus = lauf if liefert == "404" else None
    for _ in range(12):
        aus(con, leer := Netz(), heute=dt.date(2026, 12, 16)) if aus else netz.lauf(con, "2026-12-16")
        netz.adressen += leer.adressen if aus else []
    assert sum("period1" in u and "/chart/" in u for u in netz.adressen) == 3 and len(zeilen(con)) == 3
    netz.waehrung = "EUR"
    netz.adressen.clear()
    for _ in range(4):
        netz.lauf(con, "2026-12-16")
    assert [z["datum"] for z in zeilen(con)] == [t for t, _ in TAGE[:5 if verkauft else 6]]
    assert sum("period1" in u and "/chart/" in u for u in netz.adressen) == 1 and db.einstellung(con, quellen.NEU_HOLEN) == {}


def test_antwort_auf_die_waehrung_laesst_wieder_drei_versuche(con):
    _offene_waehrungsfrage(con, 1, "AAAA.DE")
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?)", (quellen.NEU_HOLEN, json.dumps({"1": 9})))
    con.commit()
    antworten.antworten(con, _frage(con, "waehrungswechsel")["id"], "waehrung_neu")
    assert db.einstellung(con, quellen.NEU_HOLEN) == {"1": 0}


@pytest.mark.parametrize("wahl", ["sperren", "kurs_ok"])
@pytest.mark.parametrize("antwort", ["waehrung_alt", "waehrung_neu"])
def test_spaetere_entscheidung_zu_einem_kurs_geht_vor(con, antwort, wahl):
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT)})
    lauf(con, netz)
    con.execute("UPDATE kurs SET abgerufen = '2026-12-02T23:15:00'")
    con.commit()
    netz.antworten["AAAA.DE"] = chart("AAAA.DE", ALT + [("2026-12-14", 1.01)], waehrung="USD")
    lauf(con, netz)
    p = _frage(con, "waehrungswechsel")
    antworten.antworten(con, p["id"], antwort)
    lauf(con, netz)
    nr = con.execute("""INSERT INTO pruefpunkt(art, schluessel, papier_id, text, daten) VALUES ('kurs_unplausibel', 'kurs_unplausibel:1:2026-12-14', 1, 'Frage', ?)""",
                     (json.dumps({"tag": "2026-12-14"}),)).lastrowid
    con.commit()
    antworten.antworten(con, nr, wahl)
    stand = lambda: (zeilen(con), [tuple(r) for r in con.execute("SELECT * FROM einstellung ORDER BY 1")], [tuple(r) for r in con.execute("SELECT * FROM pruefpunkt")],      # noqa: E731
                     con.execute("SELECT waehrung FROM papier WHERE id = 1").fetchone()[0])
    vorher = stand()
    with pytest.raises(Konflikt) as f:
        antworten.wieder_oeffnen(con, [p["id"]])
    assert f.value.grund == "kurse_geaendert" and "Nimm zuerst diese Antwort zurück" in f.value.text and stand() == vorher
    antworten.wieder_oeffnen(con, [nr])
    assert "verworfen" not in antworten.wieder_oeffnen(con, [p["id"]])
    assert [z["datum"] for z in zeilen(con)] == [t for t, _ in ALT]
    vorher = stand()                                    # der Kurs ist noch nicht wieder da: Die Antwort träfe nichts
    with pytest.raises(Konflikt) as f:
        antworten.antworten(con, nr, "sperren")
    assert f.value.grund == "kurs_fehlt" and "noch nicht wieder da" in f.value.text and stand() == vorher


def _nach_der_waehrung(con, antwort):
    """Die Währungsfrage ist beantwortet, der Kurs vom 14.12. unter der Antwort gespeichert. Gibt die Frage."""
    netz = Netz({"AAAA.DE": chart("AAAA.DE", ALT)})
    lauf(con, netz)
    con.execute("UPDATE kurs SET abgerufen = '2026-12-02T23:15:00'")
    con.commit()
    netz.antworten["AAAA.DE"] = chart("AAAA.DE", ALT + [("2026-12-14", 1.01)], waehrung="USD")
    lauf(con, netz)
    p = _frage(con, "waehrungswechsel")
    antworten.antworten(con, p["id"], antwort)
    lauf(con, netz)
    return p


def _kursfrage(con):
    nr = con.execute("""INSERT INTO pruefpunkt(art, schluessel, papier_id, text, daten) VALUES ('kurs_unplausibel', 'kurs_unplausibel:1:2026-12-14', 1, 'Frage', ?)""",
                     (json.dumps({"tag": "2026-12-14", "stichtag": "2026-12-14"}),)).lastrowid
    con.commit()
    return nr


@pytest.mark.parametrize("antwort, waehrung", [("waehrung_alt", "EUR"), ("waehrung_neu", "USD")])
def test_spaetere_bankkurse_gehen_vor(con, antwort, waehrung):
    p = _nach_der_waehrung(con, antwort)
    dokument(con, 900)
    con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, stueck_e6, kurs, kurs_waehrung)
                   VALUES ('eigen', '2026-12-14', 900, 1, 1, 'x', 10000000, 0.85, ?)""", (waehrung,))
    nr = _kursfrage(con)
    antworten.antworten(con, nr, "handkurs", {"bankkurse": True})
    assert "faktor_bank" in {z["grund"] for z in zeilen(con)}
    vorher = zeilen(con)
    with pytest.raises(Konflikt) as f:
        antworten.wieder_oeffnen(con, [p["id"]])
    assert f.value.grund == "kurse_geaendert" and zeilen(con) == vorher
    antworten.wieder_oeffnen(con, [nr])
    assert "verworfen" not in antworten.wieder_oeffnen(con, [p["id"]])


def test_von_selbst_angeglichene_kurse_sperren_nicht(con):
    p = _nach_der_waehrung(con, "waehrung_alt")
    con.execute("UPDATE kurs SET roh = kurs, kurs = 0.9, status = 'korrigiert', grund = 'faktor_bank' WHERE datum = '2026-12-14'")
    con.commit()
    assert "verworfen" not in antworten.wieder_oeffnen(con, [p["id"]])
    assert [z["datum"] for z in zeilen(con)] == [t for t, _ in ALT]


@pytest.mark.parametrize("fehlt", ["merker", "stand"])
def test_entscheidung_ohne_rueckweg_sperrt_die_waehrung_nicht(con, fehlt):
    p = _nach_der_waehrung(con, "waehrung_alt")
    nr = _kursfrage(con)
    antworten.antworten(con, nr, "sperren")
    if fehlt == "merker":       # Antwort ohne gespeicherten Stand davor
        con.execute("UPDATE pruefpunkt SET daten = json_remove(daten, '$.kurse_vorher') WHERE id = ?", (nr,))
    else:                       # der Kurs hat sich seither geändert: Die spätere Antwort lässt sich nicht mehr zurücknehmen
        con.execute("UPDATE kurs SET roh = 1.02 WHERE datum = '2026-12-14'")
    con.commit()
    assert antworten.wieder_oeffnen(con, [p["id"]])["verworfen"] is True
    assert [z["datum"] for z in zeilen(con)] == [t for t, _ in ALT] and _frage(con, "waehrungswechsel")


def _stichtagsfrage(con, stichtage, kurstage):
    for tag in kurstage:
        con.execute("INSERT OR REPLACE INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (1, ?, 'yahoo', 10.0, 'EUR', 'ok')", (tag,))
    nr = con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kurs_unplausibel', 'quelle_pruefen', 'k:1', 1, 'Frage', ?)""",
                     (json.dumps({"stichtag": stichtage[0], "stichtage": stichtage}),)).lastrowid
    con.commit()
    return nr


def _antwort_abgelehnt(con, nr, wahl):
    vorher = zeilen(con)
    with pytest.raises(Konflikt) as f:
        antworten.antworten(con, nr, wahl)
    assert f.value.grund == "kurs_fehlt" and zeilen(con) == vorher
    assert con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (nr,)).fetchone()[0] == "offen"


def test_nicht_verwenden_erst_wenn_jeder_tag_einen_kurs_hat(con):
    nr = _stichtagsfrage(con, ["2026-03-31", "2026-06-30"], ["2026-03-31"])
    _antwort_abgelehnt(con, nr, "sperren")
    antworten.antworten(con, nr, "kurs_ok")                                   # es gibt einen Kurs, den das bestätigt


@pytest.mark.parametrize("wahl", ["sperren", "kurs_ok"])
def test_ohne_jeden_kurs_bleibt_die_frage(con, wahl):
    _antwort_abgelehnt(con, _stichtagsfrage(con, ["2026-03-31", "2026-06-30"], []), wahl)


def test_ein_tag_ohne_handel_haelt_die_antwort_nicht_auf(con):
    """Ein Stichtag am Wochenende hat nie einen eigenen Kurs: Davor und danach gibt es welche."""
    nr = _stichtagsfrage(con, ["2026-03-31", "2026-06-28"], ["2026-03-31", "2026-06-26", "2026-06-29"])
    antworten.antworten(con, nr, "sperren")
    assert [(z["datum"], z["status"]) for z in zeilen(con)][0] == ("2026-03-31", "gesperrt")

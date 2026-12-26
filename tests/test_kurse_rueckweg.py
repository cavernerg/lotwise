"""„Kurs ist richtig“, „Kurs nicht verwenden“, ein eigener Kurs und die Kurse der Bank: Wirkung und Rückweg. Danach gilt genau der Stand
davor, bei jedem Kurs und jeder Frage. Nur erfundene Daten."""
import json

import pytest

from lotwise import db
from lotwise.abgleich import bank
from lotwise.einlesen import antworten, pruefliste
from lotwise.kern.buchen import Konflikt
from lotwise.kurse import herkunft
from tests.muster.depot import leere_db, papier, roh
from tests.test_abgleich_bank import _drei_stichtage_mit_ausnahmen, _kursreihe
from tests.test_abgleich_bank import con as abgleich_con  # noqa: F401  (Fixture)
from tests.test_kurse_quellen import Netz, chart, lauf


def _stand(con):
    return (sorted(tuple(r) for r in con.execute("SELECT * FROM kurs")), con.execute("SELECT wert FROM einstellung WHERE schluessel = 'kurs_herkunft'").fetchall(),
            sorted((*r[:4], json.dumps(json.loads(r[4] or "null"))) for r in con.execute("SELECT id, status, loesung, text, daten FROM pruefpunkt")),
            sorted(tuple(r) for r in con.execute("SELECT depot_id, stichtag, papier_id, status, kursabweichung FROM abgleich")))


def _offene(con):
    return [pruefliste.als_api(con, pruefliste.zeile(con, i)) for (i,) in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'kurs_unplausibel' ORDER BY id").fetchall()]


@pytest.mark.parametrize("antwort, werte, wirkt", [
    ("kurs_ok", None, ("ok", "pruefliste")), ("sperren", None, ("gesperrt", "pruefliste")),
    ("handkurs", {"kurs": 99.5}, ("ok", "Antwort Prüfliste")), ("handkurs", {"bankkurse": True}, ("ok", "Bankkurs, Antwort Prüfliste"))])
def test_wirkung_und_rueckweg(abgleich_con, antwort, werte, wirkt):  # noqa: F811
    con = abgleich_con
    _kursreihe(con, [("2025-03-31", 120.0, 100.0), ("2025-06-30", 100.0, 100.0), ("2025-09-30", 80.0, 100.0)])
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (1, '2025-05-09', 'yahoo', 110.0, 'EUR', 'ok')")
    con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status, grund) VALUES (1, '2025-03-31', 'hand', 77.0, 'EUR', 'ok', 'von mir')")
    con.commit()
    db.schreibe(con, bank.nachbewerten)
    p, vorher = _offene(con)[0], _stand(con)
    for _ in range(2):                                             # nach dem Rückweg geht dieselbe Antwort noch einmal
        antworten.antworten(con, p["id"], antwort, werte)
        assert con.execute("SELECT status, grund FROM kurs WHERE datum = '2025-03-31' AND quelle = ?", ("hand" if werte else "yahoo",)).fetchone()[:] == wirkt
        danach = pruefliste.als_api(con, pruefliste.zeile(con, p["id"]))
        assert danach["wieder_oeffenbar"] is True and "kurse_vorher" not in danach["daten"]
        assert antworten.wieder_oeffnen(con, [p["id"]])["pruefpunkte"][0]["status"] == "offen"
        db.schreibe(con, bank.nachbewerten)
        assert _stand(con) == vorher


def test_nur_die_letzte_antwort_zuerst(abgleich_con):  # noqa: F811
    """Zwei Antworten zu denselben Kursen: Die frühere geht erst zurück, wenn die spätere zurückgenommen ist."""
    con = abgleich_con
    _drei_stichtage_mit_ausnahmen(con)
    con.execute("UPDATE kurs SET kurs = 95.0 WHERE quelle = 'yahoo' AND datum = '2025-06-30'")      # kein fester Faktor: nichts gleicht sich von selbst an
    db.schreibe(con, bank.nachbewerten)
    for i, tag in enumerate(("2025-03-31", "2025-06-30"), 1):
        con.execute("INSERT INTO pruefpunkt(id, art, unterart, schluessel, papier_id, text, daten) VALUES (?, 'kurs_unplausibel', NULL, ?, 1, 'x', ?)",
                    (900 + i, f"k:{i}", json.dumps({"stichtag": tag, "stichtage": [tag]})))
    con.commit()
    kurse = lambda: sorted(tuple(r) for r in con.execute("SELECT * FROM kurs"))          # noqa: E731
    stufen = [kurse()]
    for i in (901, 902):
        antworten.antworten(con, i, "handkurs", {"bankkurse": True})
        stufen.append(kurse())
    with pytest.raises(Konflikt) as e:
        antworten.wieder_oeffnen(con, [901])
    assert e.value.grund == "kurse_geaendert" and kurse() == stufen[2]
    antworten.wieder_oeffnen(con, [902])
    assert kurse() == stufen[1]
    antworten.wieder_oeffnen(con, [901])
    assert kurse() == stufen[0]


def test_frueher_beantwortet_und_fremder_merker(abgleich_con):  # noqa: F811
    """Ohne Merker (Antwort ohne gespeicherten Stand) und mit einem unbrauchbaren (eingespielte Datei): eine Erklärung, nichts ändert sich."""
    con = abgleich_con
    _kursreihe(con, [("2025-03-31", 100.0, 100.0), ("2025-06-30", 115.0, 100.0)])
    db.schreibe(con, bank.nachbewerten)
    p = _offene(con)[0]
    antworten.antworten(con, p["id"], "sperren")
    gut = json.loads(con.execute("SELECT daten FROM pruefpunkt WHERE id = ?", (p["id"],)).fetchone()[0])
    z = gut["kurse_vorher"]["zeilen"][0]
    ohne = {k: w for k, w in gut.items() if k != "kurse_vorher"}
    schlecht = [None, [], {}, {"zeilen": 1}, *({"zeilen": [x]} for x in (None, [], z[:4], z[:3], [*z[:3], -1, *z[4:]], [*z[:3], "x", *z[4:]], [*z[:6], "fremd", z[7]], [*z[:5], 7, *z[6:]]))]
    for daten, grund in [(ohne, "kein_rueckweg"), *(({**ohne, "kurse_vorher": s}, "kurse_geaendert") for s in schlecht)]:
        con.execute("UPDATE pruefpunkt SET daten = ? WHERE id = ?", (json.dumps(daten), p["id"]))
        con.commit()
        vorher = _stand(con)
        with pytest.raises(Konflikt) as e:
            antworten.wieder_oeffnen(con, [p["id"]])
        assert e.value.grund == grund and _stand(con) == vorher, daten
        assert pruefliste.als_api(con, pruefliste.zeile(con, p["id"]))["wieder_oeffenbar"] is (grund != "kein_rueckweg")


@pytest.mark.parametrize("antwort", ["kurs_ok", "sperren"])
def test_anderes_papier(tmp_path, antwort):
    con = leere_db(tmp_path / "k.sqlite")
    papier(con, "ZZ00AAAA0001", pid=1, kursquelle="yahoo", symbol="AAAA.DE")
    roh(con, "kauf", "2026-01-05", papier_id=1, stueck_e6=10 * 10**6, netto_ct=10000)
    tage = [("2026-12-07", 10.0), ("2026-12-08", 10.1), ("2026-12-09", 10.2), ("2026-12-10", 10.3)]
    netz = Netz({"AAAA.DE": chart("AAAA.DE", tage)})
    lauf(con, netz)
    netz.antworten["AAAA.DE"] = chart("AAAA.DE", [(t, k * 7.3) for t, k in tage] + [("2026-12-11", 80.0)])
    lauf(con, netz)
    p = next(x for x in _offene(con) if x["unterart"] == herkunft.UNTERART)
    vorher = _stand(con)
    antworten.antworten(con, p["id"], antwort)
    assert (_stand(con)[1] != vorher[1]) == (antwort == "kurs_ok")
    antworten.wieder_oeffnen(con, [p["id"]])
    assert _stand(con) == vorher
    antworten.antworten(con, p["id"], antwort)
    netz.antworten["AAAA.DE"] = chart("AAAA.DE", [("2026-12-11", 80.0), ("2026-12-14", 81.0)])
    lauf(con, netz)                                                # jetzt kommen Kurse unter der neuen Herkunft dazu
    if antwort == "kurs_ok":
        stand = _stand(con)
        assert len(stand[0]) > len(vorher[0])
        with pytest.raises(Konflikt) as e:
            antworten.wieder_oeffnen(con, [p["id"]])
        assert e.value.grund == "kurse_geaendert" and _stand(con) == stand

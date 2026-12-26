"""Reihenfolge der Prüfliste und „Nächster Schritt“: eine Regel im Server für Oberfläche und KI-Zugang."""
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise.einlesen import gruppen


def p(i, art, unterart=None, **mehr):
    return {"id": i, "art": art, "unterart": unterart, "antworten": [], **mehr}


FAELLE = [
    (p(1, "unbekanntes_layout", "neues_depot"), "zuordnung", 0),
    (p(2, "unbekanntes_layout", "neues_konto"), "zuordnung", 1),
    (p(3, "unbekanntes_papier"), "papiere", 10),
    (p(4, "kapitalmassnahme", "split"), "splits", 20),               # passt
    (p(5, "kapitalmassnahme", "split"), "splits", 20),               # passt nach dem vorigen
    (p(6, "kapitalmassnahme", "split"), "faelle", 45),               # passt nicht
    (p(7, "kapitalmassnahme", "split"), "faelle", 45),               # ohne Prüfung
    (p(8, "eingang_ohne_beleg"), "sicher", 30),
    (p(9, "unbekanntes_layout", "unbekannt"), "sicher", 30),
    (p(10, "eingang_ohne_beleg"), "faelle", 40),
    (p(11, "unbekanntes_layout", "werte"), "faelle", 40),
    (p(12, "unbekanntes_layout", "unlesbar"), "dateien", 50),
    (p(13, "bestand_abweichung", "ueberverkauf", wartet=True, von_selbst=True), "wartend", 60),
    (p(14, "kapitalmassnahme", "anrecht_dividende", wartet=True, von_selbst=True), "wartend", 60),
    (p(15, "unbekanntes_papier"), "papiere", 10),                    # sicher, behält aber sein Fenster
    (p(16, "kapitalmassnahme", "split"), "faelle", 45),              # sicher, passt nicht: kein Sammelweg für Splits
    (p(17, "eingang_ohne_beleg", wartet=True), "faelle", 40),        # wartet nur auf den Kurs, danach fehlt noch ein Klick
]
SPLITS = [{"id": 4, "passt": True}, {"id": 5, "passt": False, "passt_nach": 4}, {"id": 6, "passt": False, "passt_nach": None}]


def test_jede_frage_in_ihrer_gruppe():
    aus = gruppen.einordnen([dict(f) for f, _, _ in FAELLE], {4, 8, 9, 13, 15, 16}, SPLITS)
    assert {x["id"]: (x["bereich"], x["rang"]) for x in aus} == {f["id"]: (b, r) for f, b, r in FAELLE}
    assert [x["id"] for x in aus] == [1, 2, 3, 15, 4, 5, 8, 9, 10, 11, 17, 6, 7, 16, 12, 13, 14]


@pytest.mark.parametrize("ids,schritt", [
    ([], None), ([13, 14], None), ([1, 2, 3], ("zuordnung", 2, True, 1)), ([13, 3, 15], ("papiere", 2, True, 3)),
    ([10, 6], ("faelle", 2, False, 10)), ([6, 7], ("faelle", 2, False, 6)), ([12], ("dateien", 1, False, 12)), ([8, 10], ("sicher", 1, True, 8))])
def test_naechster_schritt(ids, schritt):
    n = gruppen.naechster_schritt(gruppen.einordnen([dict(f) for f, _, _ in FAELLE if f["id"] in ids], {8, 9}, SPLITS))
    assert (n and (n["bereich"], n["anzahl"], n["sammelfenster"], n["frage_id"])) == schritt


def test_ablegen_ist_ein_sammelfenster():
    n = gruppen.naechster_schritt(gruppen.einordnen([p(1, "unbekanntes_layout", "unlesbar"), {**p(2, "unbekanntes_layout", "unbekannt"),
                                                                                        "antworten": ["ablegen"]}], set(), []))
    assert n == {"bereich": "dateien", "anzahl": 2, "sammelfenster": True, "frage_id": 1}


def test_route_nennt_gruppe_und_naechsten_schritt(tmp_path):
    env = ms.umgebung(tmp_path)
    c, k = TestClient(ms.app(env), base_url=env["LOTWISE_BASIS_URL"]), ms.kopfzeilen(env)
    d = c.get("/api/pruefliste", headers=k).json()
    assert [(x["bereich"], x["rang"]) for x in d["pruefpunkte"]] == [("faelle", 40)]
    assert d["naechster_schritt"] == {"bereich": "faelle", "anzahl": 1, "sammelfenster": False, "frage_id": d["pruefpunkte"][0]["id"]}
    assert c.get("/api/pruefliste?status=erledigt", headers=k).json()["naechster_schritt"] is None

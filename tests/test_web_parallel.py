"""Gleichzeitige Anfragen an den echten Server: kein Schreibvorgang geht verloren, kein 500 (Regel in web/app.py)."""
from concurrent.futures import ThreadPoolExecutor

import httpx

import muster_server as ms
from lotwise import db

N = 48


def test_gleichzeitig_schreiben_und_lesen(tmp_path):
    env = ms.umgebung(tmp_path)
    k = ms.kopfzeilen(env)
    con = db.oeffnen(ms.datenbank(env))
    vorher, anzahl = db.datenstand(con), con.execute("SELECT count(*) FROM buchung").fetchone()[0]

    with ms.laufender_server(env) as url, httpx.Client(base_url=url, headers=k, timeout=60) as h:
        def auftrag(i):
            if i % 4 == 3:
                return h.get("/api/depot").status_code, None
            if i % 4 == 2:
                return h.post("/api/buchungen?pruefen=1", json={"buchung": {"art": "verkauf", "isin": "ZZ00WELT0001",
                              "datum": "2026-12-14", "stueck": 1, "netto": 90}}).status_code, None
            r = h.post("/api/buchungen", json={"buchung": {"art": "kauf", "isin": "ZZ00NORD0002", "datum": "2026-12-02",
                                                           "stueck": 1, "netto": 100 + i}})
            return r.status_code, r.json()["buchung"]["netto"] if r.status_code == 201 else None
        with ThreadPoolExecutor(24) as pool:   # uvicorn nimmt höchstens 32 gleichzeitig an, darüber 503
            ergebnisse = list(pool.map(auftrag, range(N)))
        assert {s for s, _ in ergebnisse} <= {200, 201}, ergebnisse
        geschrieben = sorted(n for _, n in ergebnisse if n is not None)
        assert geschrieben == [100 + i for i in range(N) if i % 4 < 2]
        assert db.datenstand(con) == vorher + len(geschrieben)
        assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == anzahl + len(geschrieben)
        assert h.get("/api/depot").json()["datenstand"] == vorher + len(geschrieben)
    con.close()


def test_gleicher_datenstand_nur_einer_gewinnt(tmp_path):
    env = ms.umgebung(tmp_path)
    with ms.laufender_server(env) as url, httpx.Client(base_url=url, headers=ms.kopfzeilen(env), timeout=60) as h:
        stand = h.get("/api/depot").json()["datenstand"]

        def auftrag(i):
            r = h.post("/api/buchungen", json={"datenstand": stand, "buchung": {"art": "kauf", "isin": "ZZ00NORD0002",
                                                                               "datum": "2026-12-02", "stueck": 1, "netto": 100 + i}})
            return r.status_code, r.json().get("fehler", {}).get("grund")
        with ThreadPoolExecutor(12) as pool:
            ergebnisse = list(pool.map(auftrag, range(12)))
        assert sorted(ergebnisse, key=str) == sorted([(201, None)] + [(409, "veraltet")] * 11, key=str)

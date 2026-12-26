"""Last: Zugriffe zählen statt Sekunden messen. Die Nachbewertung liest die Belegdaten je Durchlauf einmal (nicht je
Kontozeile), das gesammelte Anlegen schreibt ein Paket in einer Transaktion mit einer Nachbewertung, Wiederholen ist gefahrlos,
und je Konto läuft höchstens ein Nachlauf. Nur erfundene Daten."""
import threading

import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.einlesen import annahme, depots
from tests import test_einlesen_muster as m
from tools import muster_server as ms

BELEGE_JE_ZEILE = "WHERE z.rolle IN ('haupt','teil') AND z.position IS NULL"   # Belege ohne Position (Abrechnungen, Erträge)


def _zaehlen(con, teil):
    n = []
    con.set_trace_callback(lambda sql: n.append(1) if teil in sql else None)
    return n


def _bestand(con, tmp_path, kaeufe=30, offen=12):
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    ex, zeilen = [], []
    for i in range(kaeufe):
        tag = f"2025-{1 + i % 12:02d}-{1 + i % 27:02d}"
        e = m.abrechnung(beleg=str(500 + i), datum=tag, stueck=str(1 + i), konto="9999999 03", zeit=None)
        ex.append(e)
        zeilen.append(m.umsatz(tag, "-" + e["vorgaenge"][0]["endbetrag"], "kauf"))
    for i in range(offen):          # Kontozeilen, deren Beleg noch fehlt: sie suchen bei jedem Schreiben ihren Partner
        zeilen.append(m.umsatz(f"2026-02-{1 + i:02d}", f"-{100 + i}.00", "kauf"))
    ex.append(m.kontoauszug(zeilen, von="2025-01-01", bis="2026-02-28"))
    annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b", lesen=m.lesen)


@pytest.mark.parametrize("offen", [4, 12])
def test_nachbewertung_liest_belegdaten_einmal_je_durchlauf(tmp_path, offen):
    con = m.leer(tmp_path / "x.sqlite")
    _bestand(con, tmp_path, offen=offen)
    assert con.execute("SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'").fetchone()[0] == 30
    n = _zaehlen(con, BELEGE_JE_ZEILE)
    db.schreibe(con, lambda c: None)                    # irgendein Schreibvorgang: Nachbewertung läuft
    assert len(n) == 1                                 # vorher: einmal je offener Kontozeile


@pytest.fixture
def c(tmp_path):
    env = ms.umgebung(tmp_path, basis_url="http://testserver", muster=False)
    with TestClient(ms.app(env), base_url="http://testserver", headers=ms.kopfzeilen(env)) as c:
        c.app.state.lesen = m.lesen
        c.con = db.oeffnen(ms.datenbank(env))
        yield c
        c.con.close()


def _unbekannte(c, n):
    ex = [m.abrechnung(isin=f"ZZ00LAST{i:03d}9", depot="00", beleg=str(900 + i)) for i in range(n)]
    c.post("/api/dokumente", files=[("dateien", (f"{i}.pdf", m.datei(e), "application/pdf")) for i, e in enumerate(ex)])
    return [p["id"] for p in c.get("/api/pruefliste/papiere").json()["papiere"]]


@pytest.mark.usefixtures("nur_fragen")
def test_sammelanlage_eine_transaktion_eine_nachbewertung_und_wiederholen_gefahrlos(c, monkeypatch):
    ids = _unbekannte(c, 5)
    assert len(ids) == 5
    from lotwise.web import nachlauf
    laeufe, angestossen = [], []
    monkeypatch.setattr(nachlauf, "anstossen", lambda app, n: angestossen.append(n.id))
    monkeypatch.setattr(db, "NACHBEWERTUNG", [lambda con, _h=h: (laeufe.append(1), _h(con)) for h in db.NACHBEWERTUNG])
    paket = {"papiere": [{"id": i, "papier": {"name": f"Neu {i}", "art": "Aktie", "waehrung": "EUR", "kursquelle": "bank"}}
                         for i in ids[:4]] + [{"id": ids[4], "papier": {"name": "X", "art": "Quatsch"}}]}   # ein fehlerhafter Eintrag
    r = c.post("/api/pruefliste/papiere", json=paket).json()
    assert [x["ok"] for x in r["ergebnisse"]] == [True, True, True, True, False]
    assert len(laeufe) == len(db.NACHBEWERTUNG)          # ein Schreibvorgang mit einer Nachbewertung für das ganze Paket
    assert len(angestossen) == 1                          # ein Nachlauf für die wartenden Belege
    # dasselbe Paket noch einmal (Antwort verloren): die angelegten sind ok mit schon, der fehlerhafte bleibt ein Fehler
    r2 = c.post("/api/pruefliste/papiere", json=paket).json()["ergebnisse"]
    assert [(x["ok"], x.get("schon")) for x in r2] == [(True, True)] * 4 + [(False, None)]
    assert c.con.execute("SELECT count(*) FROM papier WHERE name LIKE 'Neu %'").fetchone()[0] == 4
    assert len(angestossen) == 1                          # nichts Neues angelegt: kein weiterer Nachlauf


def test_ein_nachlauf_je_konto(c, monkeypatch):
    from lotwise.web import nachlauf
    from lotwise.web.schutz import Nutzer
    tor, laeufe = threading.Event(), []

    def langsam(con, **kw):
        laeufe.append(1)
        tor.wait(5)
    monkeypatch.setattr(annahme, "wartende", langsam)
    n = Nutzer("muster", "muster", True, c.app.state.konfig.pfad / "nutzer" / "muster")
    assert nachlauf.anstossen(c.app, n) is True
    assert nachlauf.anstossen(c.app, n) is False and nachlauf.anstossen(c.app, n) is False   # nur Merkzeichen
    tor.set()
    for _ in range(100):
        if not c.app.state.nachlauf[n.id]["laeuft"]:
            break
        threading.Event().wait(0.05)
    assert len(laeufe) == 2 and c.app.state.nachlauf[n.id]["laeuft"] is False   # einmal und genau einmal nachgeholt


def test_erstattungen_lesen_die_belege_einmal_je_durchlauf(tmp_path):
    """Erstattungen zu Wertpapieren: das Wissen aus allen Belegen wird je Schreibvorgang höchstens einmal gelesen."""
    con = m.leer(tmp_path / "e.sqlite")
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    zeilen = []
    for i in range(6):
        u = m.umsatz(f"2026-05-{10 + i}", "6.28", "steuererstattung_wertpapier", wkn="ZZNORD")
        u["text"] = f"Steuererstattung 2026 zu: WP{3000000000 + i} WKN: ZZNORD"
        zeilen.append(u)
    annahme.einreichen(con, [("k.pdf", m.datei(m.kontoauszug(zeilen, von="2026-05-01", bis="2026-05-31")))], tmp_path / "b", lesen=m.lesen)
    assert con.execute("SELECT count(*) FROM buchung WHERE art = 'steuer' AND aktiv = 1").fetchone()[0] == 6
    n = _zaehlen(con, "json_each(x.daten, '$.bestand')")
    db.schreibe(con, lambda c: None)
    assert len(n) <= 1

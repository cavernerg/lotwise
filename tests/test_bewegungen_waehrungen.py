"""Ein Bankkonto ist Nummer plus Währung: unter einer Nummer zwei Währungskonten mit eigener Nummerierung und eigener
Saldenkette, gleicher Tag und Betrag in beiden Währungen bleiben zwei Bewegungen; Summen nie über Währungen; ein Auszug ohne
Währung wird keinem Währungskonto zugeschlagen. Nur erfundene Daten."""
import json

import pytest
from fastapi.testclient import TestClient

import kontobestand
import muster_server as ms
from lotwise import db
from lotwise.einlesen import annahme, bewegungen, nachtragen, saldenkette
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb
from tests.test_saldenkette import guthaben

NUMMER = "999999911"


def _konto(con, w):
    return con.execute("SELECT id FROM bankkonto WHERE nummer = ? AND waehrung = ?", (NUMMER, w)).fetchone()[0]


@pytest.fixture
def muster(tmp_path):
    con = m.leer(tmp_path / "depot.sqlite")
    erw = kb.zwei_waehrungen(con, tmp_path / "belege")
    yield con, erw, tmp_path
    con.close()


def test_zwei_waehrungskonten_unter_einer_nummer(muster):
    con, erw, _ = muster
    assert [tuple(r) for r in con.execute("SELECT nummer, waehrung, umfang FROM bankkonto ORDER BY waehrung")] == \
        [(NUMMER, "EUR", "alle"), (NUMMER, "USD", "alle")]
    eur, usd = _konto(con, "EUR"), _konto(con, "USD")
    for k, w in ((eur, "EUR"), (usd, "USD")):
        assert con.execute("SELECT count(*), min(waehrung), max(waehrung) FROM kontobewegung WHERE konto = ?", (k,)).fetchone()[:] == (3, w, w)
    gleich = con.execute("SELECT konto, schluessel FROM kontobewegung WHERE buchungstag = '2025-02-10' AND betrag_kw = -10000").fetchall()
    assert len(gleich) == 2 and len({r[0] for r in gleich}) == 2                      # zwei Bewegungen, je Währung eine


def test_kette_je_waehrung(muster):
    con, erw, _ = muster
    e = saldenkette.kette(con, _konto(con, "EUR"))
    u = saldenkette.kette(con, _konto(con, "USD"))
    assert e["luecken"] == [] and e["bereiche"] == [["2025-01-01", "2025-03-31"]]
    assert [(lu["art"], lu["sprung_kw"]) for lu in u["luecken"]] == [("saldo", erw["sprung_usd"])]
    assert u["bereiche"] == [["2025-01-01", "2025-02-28"], ["2025-04-01", "2025-04-30"]]
    assert guthaben(con, _konto(con, "EUR"), "2025-02-15") == 40000
    assert guthaben(con, _konto(con, "USD"), "2025-02-15") == 80000


def test_auszug_ohne_waehrung_wird_keinem_konto_zugeschlagen(muster):
    """Ohne gelesene Währung (nur nach „so buchen“ sicher) entsteht weder ein Auszug in der Kette noch eine Bewegung, auch wenn
    unter der Nummer nur ein Währungskonto bekannt ist; der Nachtragslauf zählt ihn nicht mit."""
    con, erw, tmp = muster
    for konto in (kb.ZWEI, "9999999 12"):
        e = m.kontoauszug([m.umsatz("2025-05-05", "-1.00", "zahlungsverkehr")], konto=konto, von="2025-05-01", bis="2025-05-31", nummer="9")
        e["auszug"]["waehrung"] = None
        for u in e["konto_umsaetze"]:
            u["waehrung"] = None
        e["schluessel"]["kontoauszug"] = None
        dok = annahme.einreichen(con, [(f"{konto}.pdf", m.datei(e))], tmp / "belege", lesen=m.lesen)["dateien"][0]["dokument_id"]
        db.schreibe(con, lambda c: bewegungen.erfassen(c, dok, trotz_urteil=True))
        assert not con.execute("SELECT 1 FROM kontoauszug WHERE dokument_id = ?", (dok,)).fetchone(), konto
        assert not con.execute("SELECT 1 FROM kontobewegung_fundstelle WHERE dokument_id = ?", (dok,)).fetchone(), konto
        assert dok not in nachtragen.kandidaten(con)[0]
    assert con.execute("SELECT count(*) FROM bankkonto").fetchone()[0] == 2


def test_nachtragen_je_waehrung(muster):
    con, erw, _ = muster
    vorher = sorted(tuple(r) for r in con.execute("SELECT schluessel, betrag_kw, saldo_kw, waehrung FROM kontobewegung"))
    for t in ("kontobewegung_fundstelle", "kontobewegung", "kontoauszug", "bankkonto"):
        con.execute(f"DELETE FROM {t}")
    con.commit()
    nachtragen.anstossen(con)
    nachtragen.lauf(con)
    assert sorted(tuple(r) for r in con.execute("SELECT schluessel, betrag_kw, saldo_kw, waehrung FROM kontobewegung")) == vorher


def test_routen_je_waehrung(tmp_path):
    env = ms.umgebung(tmp_path, muster=False, basis_url="https://depot.muster.test")
    con = db.oeffnen(ms.datenbank(env))
    kb.zwei_waehrungen(con, ms.datenbank(env).parent / "belege")
    usd = bewegungen.kennung(_konto(con, "USD"))
    con.close()
    with TestClient(ms.app(env), base_url="https://depot.muster.test", headers=ms.kopfzeilen(env)) as c:
        k = c.get("/api/bankkonten").json()["bankkonten"]
        assert [(x["nummer"], x["waehrung"], x["depot"]) for x in k] == [("…11", "EUR", "eigen"), ("…11", "USD", "eigen")]
        assert k[0]["id"] != k[1]["id"] == usd
        assert [lu["art"] for lu in k[0]["luecken"]] == [] and [lu["art"] for lu in k[1]["luecken"]] == ["saldo"]
        eur = c.get("/api/bewegungen", params={"konto": k[0]["id"]}).json()
        assert eur["anzahl"] == 3 and {b["waehrung"] for b in eur["bewegungen"]} == {"EUR"} and [s["waehrung"] for s in eur["summen"]] == ["EUR"]
        beide = c.get("/api/bewegungen", params={"depot": "eigen"}).json()
        assert beide["anzahl"] == 6 and [s["waehrung"] for s in beide["summen"]] == ["EUR", "USD"]   # Summen je Währung, nie gemischt
        v = c.put(f"/api/bankkonten/{k[1]['id']}", params={"vorschau": 1}, json={"umfang": "aus"}).json()
        assert v["geloescht"]["zeilen"] == 3
        assert c.put(f"/api/bankkonten/{k[1]['id']}", json={"umfang": "aus"}).status_code == 200
        assert c.get("/api/bewegungen", params={"depot": "eigen"}).json()["anzahl"] == 3         # das Euro-Konto bleibt
        csv = c.get("/api/bewegungen.csv").content.decode("utf-8-sig")
        assert "USD" not in csv and csv.count("\n") == 4


def test_bestandsaufnahme_je_waehrung(muster):
    con, erw, tmp = muster
    con.close()
    aus = kontobestand.bestand(tmp / "depot.sqlite")
    k = sorted((x["waehrung"], x["auszuege"], x["saldensprung"], x["nummernsprung"], x["depot"]) for x in aus["konten"])
    assert k == [("EUR", 3, 0, 0, "mit"), ("USD", 3, 1, 0, "mit")]
    assert aus["nummern"] == 1 and "999999911" not in json.dumps(aus)

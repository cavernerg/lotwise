"""Gesamtexport: vollständig, und in eine leere Datenbank geladen ergibt er dasselbe GET /api/depot."""
import io
import json
import zipfile

import pytest

import muster_server as ms
from lotwise import db
from lotwise.ausgabe import export_gesamt
from tests.muster import depot as m
from tests.muster.gesamt import ohne_datenstand, wiederherstellen_und_vergleichen

BASIS = "https://depot.muster.test"


@pytest.fixture(scope="module")
def vorlage():
    c = m.bauen(":memory:")
    yield c
    c.close()


def test_kopf_und_alle_tabellen(vorlage):
    z = zipfile.ZipFile(io.BytesIO(b"".join(export_gesamt.strom(vorlage))))
    d = json.loads(z.read(export_gesamt.KOPF))
    assert list(d)[:3] == ["format", "schema_version", "datenstand"] and d["format"] == "lotwise-gesamt"
    assert d["schema_version"] == db.SCHEMA_VERSION and d["datenstand"] == db.datenstand(vorlage) and d["folge"] == "fifo"
    echt = [r[0] for r in vorlage.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
    assert [t["name"] for t in d["tabellen"]] == echt and sorted(z.namelist()) == sorted([export_gesamt.KOPF] + [n + ".jsonl" for n in echt])
    for t in d["tabellen"]:
        zeilen = z.read(t["name"] + ".jsonl").decode().splitlines()
        spalten = json.loads(zeilen[0])
        assert len(zeilen) - 1 == t["zeilen"] == vorlage.execute(f"SELECT count(*) FROM {t['name']}"
                                                                 f"{export_gesamt.FILTER.get(t['name'], '')}").fetchone()[0]
        assert all(len(json.loads(x)) == len(spalten) for x in zeilen[1:])
    assert not any(b in z.read("einstellung.jsonl").decode() for b in export_gesamt.BETRIEB)   # Betriebswerte nie im Export


def test_strom_in_stuecken(vorlage):
    stuecke = list(export_gesamt.strom(vorlage, je_stueck=50))
    assert len(stuecke) > 10 and all(isinstance(s, bytes) for s in stuecke)
    assert zipfile.ZipFile(io.BytesIO(b"".join(stuecke))).testzip() is None


def test_export_aendert_nichts(vorlage):
    vorher = db.datenstand(vorlage)
    b"".join(export_gesamt.strom(vorlage))
    assert db.datenstand(vorlage) == vorher and not vorlage.in_transaction


def test_leere_datenbank_ergibt_dasselbe_depot(tmp_path):
    """Export, Import in eine leere App, gleiches GET /api/depot (Byte für Byte)."""
    env = ms.umgebung(tmp_path / "a", basis_url=BASIS)
    alt, neu, export = wiederherstellen_und_vergleichen(env, tmp_path / "b")
    assert ohne_datenstand(alt) == ohne_datenstand(neu) and len(alt) > 100_000
    assert json.loads(neu)["datenstand"] > json.loads(alt)["datenstand"]
    assert json.loads(alt)["tranchen"] and any(t["name"] == "buchung" and t["zeilen"] for t in export["tabellen"])


def test_geaenderte_folge_und_korrektur_ueberleben(tmp_path):
    env = ms.umgebung(tmp_path / "a", basis_url=BASIS)
    con = db.oeffnen(ms.datenbank(env))
    db.schreibe(con, lambda c: c.execute("UPDATE einstellung SET wert = '\"lifo\"' WHERE schluessel = 'verbrauchsfolge'"))
    con.close()
    alt, neu, export = wiederherstellen_und_vergleichen(env, tmp_path / "b")
    assert ohne_datenstand(alt) == ohne_datenstand(neu) and json.loads(neu)["folge"] == "lifo" and export["folge"] == "lifo"

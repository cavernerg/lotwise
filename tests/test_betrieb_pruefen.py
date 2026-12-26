"""Wiederherstellungsprobe: `python -m lotwise pruefen --db <datei>` leitet neu ab und meldet Anzahlen und einen Hash."""
import hashlib
import json
import re
import sqlite3

import pytest

from lotwise import db, pruefen
from lotwise.ausgabe import depot_json
from lotwise.betrieb import sicherung
from tests.muster import depot as m


@pytest.fixture(scope="module")
def muster(tmp_path_factory):
    pfad = tmp_path_factory.mktemp("p") / "nutzer" / "1" / "depot.sqlite"
    pfad.parent.mkdir(parents=True)
    m.bauen(pfad).close()
    return pfad


def _lauf(datei, capsys, *extra):
    rc = pruefen.befehl(["--db", str(datei), *extra])
    return rc, capsys.readouterr().out


def _hash(aus):
    return re.search(r"^hash +([0-9a-f]{64})$", aus, re.M).group(1)


def test_meldet_anzahlen_und_hash(muster, capsys):
    rc, aus = _lauf(muster, capsys)
    assert rc == 0 and re.search(r"^buchung +\d+$", aus, re.M) and re.search(r"^tranchen +[1-9]\d*$", aus, re.M)
    assert len(_hash(aus)) == 64 and "ZZ00" not in aus and "Erika" not in aus


def test_hash_ist_der_des_laufenden_stands(muster, capsys):
    con = db.oeffnen(muster)
    d = depot_json.daten(con, "egal")
    con.close()
    d.pop("version")
    erwartet = hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    assert _hash(_lauf(muster, capsys)[1]) == erwartet == pruefen.hash_depot(d | {"version": "x"})


def test_sicherungskopie_ergibt_denselben_hash(muster, tmp_path, capsys):
    """Die Probe: Kopie aus der Sicherung ableiten und mit dem laufenden Stand vergleichen."""
    (tmp_path / "nutzer" / "1").mkdir(parents=True)
    ziel = tmp_path / "nutzer" / "1" / "depot.sqlite"
    ziel.write_bytes(muster.read_bytes())
    sicherung.sichern(tmp_path)
    kopie = next((tmp_path / "sicherung" / "nutzer-1" / "taeglich").iterdir())
    assert _hash(_lauf(kopie, capsys)[1]) == _hash(_lauf(ziel, capsys)[1])


def test_aenderung_aendert_den_hash(muster, tmp_path, capsys):
    ziel = tmp_path / "d.sqlite"
    ziel.write_bytes(muster.read_bytes())
    vorher = _hash(_lauf(ziel, capsys)[1])
    con = db.oeffnen(ziel)
    con.execute("UPDATE buchung SET stueck_e6 = stueck_e6 + 1000000 WHERE id = (SELECT min(id) FROM buchung WHERE art = 'kauf')")
    con.close()
    assert _hash(_lauf(ziel, capsys)[1]) != vorher


def test_aendert_die_datei_nicht(muster, tmp_path, capsys):
    ziel = tmp_path / "d.sqlite"
    ziel.write_bytes(muster.read_bytes())
    roh = ziel.read_bytes()
    _lauf(ziel, capsys)
    assert ziel.read_bytes() == roh and sorted(p.name for p in tmp_path.iterdir()) == ["d.sqlite"]


def test_fehler_haben_rueckgabewert_1(tmp_path, capsys):
    assert _lauf(tmp_path / "gibtsnicht.sqlite", capsys)[0] == 1
    kaputt = tmp_path / "k.sqlite"
    kaputt.write_bytes(b"kein SQLite " * 500)
    assert _lauf(kaputt, capsys)[0] == 1
    fremd = tmp_path / "f.sqlite"
    sqlite3.connect(fremd).execute("CREATE TABLE x(a)").connection.close()
    assert _lauf(fremd, capsys)[0] == 1
    assert pruefen.befehl([]) == 2

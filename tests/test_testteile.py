"""tests/conftest.py: die Tests in gleich große Teile zerlegen (TESTTEIL) und das Foto eines gescheiterten Browsertests."""
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import conftest

WURZEL = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("n", [1, 3, 8])
def test_jeder_test_steht_in_genau_einem_teil_und_die_teile_sind_gleich_gross(n):
    gruppen = [None] * 40 + ["erste"] * 9 + [None] * 31 + ["zweite"] * 4 + [None] * 5
    teile = [conftest.teil(gruppen, k, n) for k in range(1, n + 1)]
    assert sorted(i for t in teile for i in t) == list(range(len(gruppen)))
    assert max(map(len, teile)) - min(map(len, teile)) <= 1
    for g in ("erste", "zweite"):                                       # was sich eine Vorbereitung teilt, bleibt beisammen
        assert sum(any(gruppen[i] == g for i in t) for t in teile) == 1


def _gesammelt(teil):
    r = subprocess.run([sys.executable, "-m", "pytest", "tests/test_testteile.py", "--collect-only", "-q", "-p", "no:cacheprovider", "-k", "gleich_gross"],
                       cwd=WURZEL, capture_output=True, text=True, encoding="utf-8", env={**os.environ, "TESTTEIL": teil, "PYTEST_ADDOPTS": "", "PYTHONUTF8": "1"})
    return r.returncode, [z for z in r.stdout.splitlines() if "::" in z], r.stdout + r.stderr


def test_testteil_gilt_nach_der_auswahl_und_eine_falsche_angabe_bricht_ab():
    erster, zweiter = _gesammelt("1/2")[1], _gesammelt("2/2")[1]
    assert (len(erster), len(zweiter)) == (2, 1) and not set(erster) & set(zweiter)
    for falsch in ("3/2", "0/2", "2", "a/b"):
        rc, _, aus = _gesammelt(falsch)
        assert rc == 4 and "erwartet wird etwa 2/8" in aus, falsch


def _bericht(item, failed, when="call"):
    """Der Haken von conftest.py um einen fertigen Bericht herum."""
    haken = conftest.pytest_runtest_makereport(item, None)
    next(haken)
    bericht = SimpleNamespace(failed=failed, when=when)
    with pytest.raises(StopIteration) as ende:
        haken.send(bericht)
    assert ende.value.value is bericht


def test_foto_nur_von_einem_gescheiterten_test_mit_browser(tmp_path, monkeypatch):
    monkeypatch.setattr(conftest, "FEHLERFOTOS", tmp_path / "fehler")
    seite = SimpleNamespace(screenshot=lambda path, timeout: Path(path).write_bytes(b"x"))
    browser = SimpleNamespace(contexts=[SimpleNamespace(pages=[seite, seite])])
    item = SimpleNamespace(path=Path("tests/oberflaeche/test_schmal.py"), name="test_y[390/hell]", funcargs={"browser": browser})
    _bericht(item, False)
    _bericht(SimpleNamespace(path=Path("tests/test_pruefen.py"), name="test_z", funcargs={}), True)
    assert not (tmp_path / "fehler").exists()
    _bericht(item, True)
    assert sorted(p.name for p in (tmp_path / "fehler").iterdir()) == [f"test_schmal.py-test_y-390-hell--{n}.png" for n in (1, 2)]


def test_ein_abgestuerzter_browser_verdeckt_den_fehler_nicht(tmp_path, monkeypatch):
    monkeypatch.setattr(conftest, "FEHLERFOTOS", tmp_path / "fehler")

    def weg(**_):
        raise RuntimeError("Target closed")
    browser = SimpleNamespace(contexts=[SimpleNamespace(pages=[SimpleNamespace(screenshot=weg)])])
    _bericht(SimpleNamespace(path=Path("tests/test_pruefen.py"), name="b", funcargs={"browser": browser}), True)

"""Regelkern ohne Datenbank: Schwelle mit Abstand (Hysterese), Anlass-Schlüssel."""
import datetime as dt

import pytest

from lotwise.meldungen import regeln


def _lauf(werte, s=100.0, richtung="ueber", abstand=2.0):
    zustand, aus = "scharf", []
    for w in werte:
        zustand, ausloesen, zurueck = regeln.schwelle(zustand, w, s, richtung, abstand)
        aus.append((zustand, ausloesen, zurueck))
    return aus


def test_ueber_loest_einmal_aus_und_setzt_erst_unter_s_minus_h_zurueck():
    aus = _lauf([99, 100, 101, 99, 98.5, 101, 97.9, 99, 100.5])
    assert [a[1] for a in aus] == [False, True, False, False, False, False, False, False, True]
    assert [a[2] for a in aus] == [False, False, False, False, False, False, True, False, False]
    assert aus[6][0] == "scharf" and aus[5][0] == "ausgeloest"


def test_unter_spiegelbildlich():
    aus = _lauf([101, 100, 99, 101, 102.1, 99.9], richtung="unter")
    assert [a[1] for a in aus] == [False, True, False, False, False, True]
    assert [a[2] for a in aus] == [False, False, False, False, True, False]


def test_pendeln_um_die_marke_meldet_nur_einmal():
    werte = [100 + (0.9 if i % 2 else -0.9) for i in range(50)]
    assert sum(a[1] for a in _lauf(werte)) == 1


def test_ohne_wert_und_andere_zustaende_bleiben():
    assert regeln.schwelle("scharf", None, 100, "ueber", 2) == ("scharf", False, False)
    for z in ("pausiert", "erledigt", "ruht", "verwaist"):
        assert regeln.schwelle(z, 150, 100, "ueber", 2) == (z, False, False)
    with pytest.raises(ValueError):
        regeln.schwelle("scharf", 1, 100, "seitwaerts", 2)


def test_anlass_schluessel():
    assert regeln.anlass_marke(5) == "marke:5"
    assert regeln.anlass_tag(dt.date(2026, 12, 21)) == "tag:2026-12-21"
    assert regeln.anlass_kennung("pruefpunkt", 812, "2026-12-16T11:00:00") == "pruefpunkt:812:2026-12-16T11:00:00"

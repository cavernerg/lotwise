"""zahlen.py: Euro/Stück <-> ganze Cent/Millionstel, exakt; verteile nach größter Restzahl."""
from fractions import Fraction

import pytest
from hypothesis import given, strategies as st

from lotwise import zahlen
from lotwise.kern.ableitung import verteile


@pytest.mark.parametrize("ein, aus", [(1080, 108000), (1080.0, 108000), ("1080.00", 108000), (0.1, 10), (-45, -4500),
                                      (1000.5, 100050), ("0.07", 7), (19.99, 1999)])
def test_cent(ein, aus):
    assert zahlen.cent(ein) == aus


@pytest.mark.parametrize("ein", [1.005, "1,00", "abc", True, float("nan"), 0.1 + 0.2])
def test_cent_lehnt_ab(ein):
    with pytest.raises(ValueError):
        zahlen.cent(ein)


def test_stueck_millionstel():
    assert zahlen.e6(12.5) == 12_500000
    assert zahlen.e6("0.000001") == 1
    with pytest.raises(ValueError):
        zahlen.e6("0.0000001")


def test_zurueck_in_euro_und_stueck():
    assert zahlen.euro(108000) == 1080.0 and zahlen.euro(-7) == -0.07 and zahlen.euro(None) is None
    assert zahlen.stueck(12_500000) == 12.5 and zahlen.stueck(1) == 0.000001


def test_rundungen():
    assert zahlen.rund_e6(Fraction(5, 2)) == 2 and zahlen.rund_e6(Fraction(7, 2)) == 4    # half-even
    assert zahlen.rund_ct(Fraction(5, 2)) == 3 and zahlen.rund_ct(Fraction(-5, 2)) == -3  # half-up (vom Null weg)


@pytest.mark.parametrize("b, w, aus", [(2800, [10, 2], [2333, 467]), (1105, [10, 5], [737, 368]),
                                       (100, [1, 1, 1], [34, 33, 33]), (-1, [1, 1, 1], [-1, 0, 0]),
                                       (0, [3, 4], [0, 0]), (5, [0, 2], [0, 5])])
def test_verteile_feste_faelle(b, w, aus):
    assert verteile(b, w) == aus


def test_verteile_verkauf_auf_zwei_kaeufe():
    # Rechenbeispiel: Verkauf 12 Stück, T1 10, T2 2
    assert [verteile(b, [10, 2]) for b in (144000, 1200, 2800, 140000)] == [
        [120000, 24000], [1000, 200], [2333, 467], [116667, 23333]]


def test_verteile_ohne_gewicht():
    assert verteile(0, [0, 0]) == [0, 0]
    with pytest.raises(ValueError):
        verteile(1, [0, 0])


@given(st.integers(-10**9, 10**9), st.lists(st.integers(0, 10**12), min_size=1, max_size=8).filter(any))
def test_verteile_summe_exakt_und_nah(b, w):
    teile = verteile(b, w)
    assert sum(teile) == b
    for t, g in zip(teile, w):
        assert abs(Fraction(t) - Fraction(b * g, sum(w))) < 1

"""Geld in ganzen Cent, Stück in Millionsteln; die API spricht Euro und Stück als Zahl."""
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import math
import re


GRENZE = 10**15   # ganze Einheiten (Cent bzw. Millionstel); 10 Billionen Euro bzw. 1 Milliarde Stück, passt sicher in int64


def _genau(x, stellen):
    if isinstance(x, bool) or not isinstance(x, (int, float, str, Decimal)):
        raise ValueError("keine Zahl")
    if isinstance(x, str) and not re.fullmatch(r"-?\d+(\.\d+)?", x.strip()):
        raise ValueError("Zahl mit Punkt als Dezimaltrenner")
    try:
        d = Decimal(str(x).strip())
    except InvalidOperation:
        raise ValueError("keine Zahl") from None
    if not d.is_finite():
        raise ValueError("keine Zahl")
    if abs(d) >= Decimal(GRENZE).scaleb(-stellen):
        raise ValueError("Zahl zu groß")
    n = d.scaleb(stellen)
    if n != n.to_integral_value():
        raise ValueError(f"mehr als {stellen} Nachkommastellen")
    return int(n)


def cent(x) -> int:
    """Euro (Zahl oder Text mit Punkt) -> Cent; mehr als 2 Nachkommastellen ist ein Fehler, nie still gerundet."""
    return _genau(x, 2)


def e6(x) -> int:
    """Stück -> Millionstel; mehr als 6 Nachkommastellen ist ein Fehler."""
    return _genau(x, 6)


def euro(ct):
    return None if ct is None else ct / 100


def geld_text(ct) -> str:
    """Cent als deutscher Text für Meldungen: „1.234,56“."""
    return f"{ct / 100:,.2f}".translate(str.maketrans(",.", ".,"))


def stueck(m):
    return None if m is None else m / 10**6


def rund_e6(x: Fraction) -> int:
    """Stückzahl auf ganze Millionstel, half-even."""
    return round(x)


def rund_ct(x: Fraction) -> int:
    """Betrag auf ganze Cent, half-up vom Null weg (Marktwert-Einstand)."""
    return (-1 if x < 0 else 1) * math.floor(abs(x) + Fraction(1, 2))

"""Leser haben Vorrang: der Nachlauf wartender Belege im Hintergrund teilt sich den Kern mit den Lese-Anfragen. Er fragt zwischen
zwei Abschnitten `warten(konto, rest)`, also ohne Schreibsperre und ohne Transaktion: solange Lese-Anfragen DESSELBEN Kontos
laufen, wartet er, je Abschnitt höchstens HOECHSTENS_S und je Lauf höchstens GESAMT_S (`rest`), damit nichts verhungert.
Gezählt werden die Anfragen über `lesend` (web/app.py) je Konto. Wege, die die Schreibsperre halten (Anfragen, Sammelweg),
warten nie: sonst verlängerten Leser einen Schreibweg."""
import contextlib
import threading
import time

HOECHSTENS_S = 1.5
GESAMT_S = 5.0
_n = {}
_bedingung = threading.Condition()


@contextlib.contextmanager
def leser(konto):
    with _bedingung:
        _n[konto] = _n.get(konto, 0) + 1
    try:
        yield
    finally:
        with _bedingung:
            _n[konto] -= 1
            if not _n[konto]:
                del _n[konto]
                _bedingung.notify_all()


def laufend(konto) -> int:
    return _n.get(konto, 0)


def warten(konto, rest=None) -> float:
    """Wartet, bis keine Lese-Anfrage des Kontos mehr läuft, höchstens HOECHSTENS_S bzw. `rest` (übriges Budget des Laufs).
    Gibt die gewartete Zeit."""
    grenze = HOECHSTENS_S if rest is None else min(HOECHSTENS_S, rest)
    if konto is None or not _n.get(konto) or grenze <= 0:
        return 0.0
    start = time.monotonic()
    with _bedingung:
        _bedingung.wait_for(lambda: not _n.get(konto), timeout=grenze)
    return time.monotonic() - start

"""Wer gerade viel Arbeitsspeicher braucht, wartet hier auf seinen Platz: PDF lesen, Seitenbilder zeichnen, große Dateien einspielen.

Der Container hat 512 MiB, der Server selbst braucht davon rund 130. Alles Große zusammen darf deshalb nie mehr belegen als EINHEITEN zu
je rund 80 MiB: ein kleiner Beleg eine, ein großer Beleg (viele Bilder) oder ein großer Import zwei. Ein Konto bekommt höchstens
JE_KONTO, es bleibt also immer ein Platz für die anderen. Vergeben wird der Reihe nach; wer sein Kontingent schon hat, hält die
Schlange nicht auf, und wer zwei Einheiten braucht, wird nicht dauernd überholt. tests/test_plaetze.py rechnet die Summe nach.

Für welches Konto gearbeitet wird und ob der Aufrufer noch da ist, sagt `fuer`. Auch der Zeitplan zählt auf das jeweilige Konto: Liest er
dessen Eingangsordner, hat es so lange weniger Plätze für Uploads. Reihenfolge der Sperren: erst der Platz, dann die Schreibsperre des
Kontos, nie umgekehrt. Gewartet wird nur in eigenen Threads (web/abbruch.py::faeden), nicht in denen, die alle Anfragen teilen; einzige
Ausnahme ist /api/rueckgang mit einer festen Zahl über alle Konten."""
import collections
import contextlib
import contextvars
import ctypes
import gc
import sys
import threading
import time

EINHEITEN, JE_KONTO = 3, 2
GROSS = 2                          # Einheiten für einen großen Beleg oder einen großen Import
eine_datei = threading.Lock()      # Wer ohne Platz eine ganze Datei (bis 20 MB) holt, etwa für ihre Prüfsumme: eine zugleich. Darunter nie auf einen Platz warten
_PRUEFEN_S = 0.2                   # so oft sieht ein Wartender nach, ob sein Aufrufer noch da ist
_bedingung = threading.Condition()
_belegt, _schlange = collections.Counter(), []
_arbeit = contextvars.ContextVar("lotwise_arbeit", default=(None, None))


class Belegt(Exception):
    """In der erlaubten Zeit wurde kein Platz frei."""


class Abgebrochen(Exception):
    """Der Aufrufer hat die Verbindung getrennt; seine Arbeit endet, ohne etwas zu speichern."""


@contextlib.contextmanager
def fuer(konto, abbruch=None):
    """Alles darin zählt für dieses Konto. abbruch: threading.Event, gesetzt, sobald niemand mehr auf das Ergebnis wartet."""
    marke = _arbeit.set((str(konto), abbruch))
    try:
        yield
    finally:
        _arbeit.reset(marke)


def abgebrochen() -> bool:
    abbruch = _arbeit.get()[1]
    return abbruch is not None and abbruch.is_set()


def _an_der_reihe(ich) -> bool:
    belegt, voll = _belegt.copy(), set()              # belegt: mit allen, die vor mir drankommen
    for wartend in _schlange:
        konto, einheiten = wartend
        frei = EINHEITEN - belegt.total()
        if konto in voll or belegt[konto] + einheiten > JE_KONTO:
            voll.add(konto)                           # auch sein nächster, kleinerer Wunsch überholt den ersten nicht
            continue                                  # dieses Konto hat schon seinen Teil: die anderen gehen vor
        if wartend is ich:
            return einheiten <= frei
        if einheiten > frei:
            return False                              # ein Größerer vor mir sammelt gerade
        belegt[konto] += einheiten
    return False


@contextlib.contextmanager
def platz(einheiten=1, aufraeumen=False, hoechstens=None):
    """aufraeumen: für Arbeit im Server selbst; danach gibt er den Speicher sofort zurück, statt ihn für später zu behalten.
    hoechstens: so viele Sekunden warten, dann Belegt."""
    ende = None if hoechstens is None else time.monotonic() + hoechstens
    konto = _arbeit.get()[0]
    ich = [konto, einheiten]
    with _bedingung:
        _schlange.append(ich)
        try:
            while not _an_der_reihe(ich):
                if abgebrochen():
                    raise Abgebrochen
                if ende is not None and time.monotonic() >= ende:
                    raise Belegt
                _bedingung.wait(_PRUEFEN_S)
            _belegt[konto] += einheiten
        finally:
            _schlange[:] = [x for x in _schlange if x is not ich]
            _bedingung.notify_all()
    try:
        yield
    finally:
        if aufraeumen:
            _zurueckgeben()
        with _bedingung:
            _belegt[konto] -= einheiten
            if not _belegt[konto]:
                del _belegt[konto]
            _bedingung.notify_all()


def _zurueckgeben():
    """Reste mit Verweisen im Kreis sofort löschen und unter Linux den freien Speicher dem System geben (glibc behielte ihn)."""
    gc.collect()
    if sys.platform.startswith("linux"):
        with contextlib.suppress(OSError, AttributeError):
            ctypes.CDLL(None).malloc_trim(0)

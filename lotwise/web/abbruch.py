"""Lange Arbeit für eine Anfrage: Sie zählt für das Konto (lotwise/plaetze.py) und endet, sobald der Aufrufer die Verbindung trennt."""
import asyncio
import contextlib
import threading

import anyio
from fastapi.responses import Response

from lotwise import plaetze

JE_KONTO = 8              # Threads für lange Arbeit: vier Seitenbilder, zweimal „Neu lesen“ und zwei Uploads eines Kontos zugleich


def faeden(app, konto, zweck, anzahl):
    """Eigene Thread-Grenze je Konto und Zweck, nur aus der Ereignisschleife. Was auf einen Platz (lotwise/plaetze.py) oder die Schreibsperre
    wartet, darf keinen der Threads belegen, die sich alle Anfragen teilen: Wer den Platz hat, braucht dort selbst einen, um weiterzukommen und
    ihn freizugeben. Wer hier keinen Thread mehr bekommt, wartet ohne einen; ein Konto hält damit nur sich selbst auf."""
    return app.state.faeden.setdefault((str(konto), zweck), anyio.CapacityLimiter(anzahl))


async def abbrechbar(request, konto, fn, *args, grenze=None):
    """fn(*args) in einem Thread des Kontos (grenze: faeden). Der Körper der Anfrage muss schon gelesen sein. Trennt der Aufrufer, wirft fn beim
    nächsten Beleg plaetze.Abgebrochen."""
    weg = threading.Event()

    async def horchen():
        while (await request.receive())["type"] != "http.disconnect":
            pass
        weg.set()

    def arbeiten():
        if weg.is_set():                              # schon gegangen, bevor ein Thread frei war
            raise plaetze.Abgebrochen
        with plaetze.fuer(konto, weg):
            return fn(*args)
    horcher = asyncio.create_task(horchen())
    try:
        return await anyio.to_thread.run_sync(arbeiten, limiter=grenze or faeden(request.app, konto, "lange_arbeit", JE_KONTO))
    finally:
        horcher.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await horcher


async def niemand_da(request, e):
    """Antwort auf eine getrennte Verbindung: Es liest sie keiner mehr, und ein Fehler des Servers ist es nicht."""
    return Response(status_code=499)

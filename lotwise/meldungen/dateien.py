"""Kleine Dateien im Datenverzeichnis so schreiben, dass nach einem Absturz die alte oder die neue Fassung dasteht, nie eine halbe."""
import os
import tempfile
from pathlib import Path


def schreibe_ganz(datei: Path, inhalt: bytes):
    """Erst vollständig in eine eigene Zwischendatei (nur für den Besitzer lesbar), auf den Datenträger, dann umbenennen."""
    fd, tmp = tempfile.mkstemp(prefix=f"{datei.name}.", suffix=".tmp", dir=datei.parent)     # legt mit 0600 an
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(inhalt)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, datei)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    if os.name == "posix":                           # auch der Eintrag im Ordner soll einen Stromausfall überstehen
        ordner = os.open(datei.parent, os.O_RDONLY)
        try:
            os.fsync(ordner)
        finally:
            os.close(ordner)

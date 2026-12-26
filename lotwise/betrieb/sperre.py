"""Eine Sperrdatei im Datenpfad: nur ein Server schreibt in ein Datenverzeichnis (auch über Container hinweg, auf demselben Host).

Die Sperre hängt am offenen Dateigriff; das Betriebssystem löst sie, wenn der Prozess endet, auch nach einem harten Ende. Die Datei
selbst bleibt liegen und bedeutet nichts. Der Server hält sie, solange er läuft; `wiederherstellen` nimmt sie, damit niemand
eine Datenbank austauscht, in die gerade geschrieben wird."""
import errno
import logging
import os
from pathlib import Path

log = logging.getLogger("lotwise.sperre")
DATEI = "lotwise.sperre"
VERGEBEN = (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK)


def wie_ordner(datei):
    """Legt root eine Datei im Datenpfad an (docker run ohne --user), gehört sie danach trotzdem dem Besitzer des Ordners, unter
    dem der Server läuft."""
    if getattr(os, "geteuid", lambda: 1)() == 0:
        st = Path(datei).parent.stat()
        os.chown(datei, st.st_uid, st.st_gid)


def ordner_anlegen(ordner):
    """Ordner samt fehlender darüber, nur für den Besitzer; jeder neue gehört wie der, in dem er liegt."""
    ordner = Path(ordner)
    for o in reversed([o for o in (ordner, *ordner.parents) if not o.exists()]):
        o.mkdir(mode=0o700, exist_ok=True)
        wie_ordner(o)


class Belegt(Exception):
    pass


def _sperren(f):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def nehmen(pfad):
    """Offene Sperrdatei; close() gibt sie frei. Belegt, wenn ein anderer Prozess sie hält. Kennt das Dateisystem keine Sperren
    (manche Netzlaufwerke), geht es mit einer Warnung ohne sie weiter."""
    f = open(Path(pfad) / DATEI, "ab")
    wie_ordner(f.name)
    try:
        f.seek(0)
        _sperren(f)
    except OSError as e:
        if e.errno in VERGEBEN:
            f.close()
            raise Belegt from None
        log.warning("sperre nicht moeglich klasse=%s: nie zwei Container auf demselben Datenverzeichnis starten", type(e).__name__)
    return f

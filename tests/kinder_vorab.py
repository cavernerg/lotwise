"""Für Tests mit sehr vielen PDFs: Kindprozesse zum Lesen starten schon, während das vorige PDF noch gelesen wird.

Am Ablauf ändert sich nichts: je PDF ein eigener, echter Kindprozess mit demselben Aufruf, derselben Umgebung und denselben
Grenzen. Nur die gut eine Sekunde, in der Python und die PDF-Bibliothek laden, wartet niemand mehr ab."""
import contextlib
import subprocess
import threading
import types

VORRAT = 4


@contextlib.contextmanager
def kinder_vorab(kind, vorrat=VORRAT):
    """Solange der Block läuft, holt lotwise.lesen.kind seine Prozesse zum Lesen aus einem Vorrat (Seitenbilder nicht: dort
    wechseln Seite und Auflösung mit jedem Aufruf)."""
    warten, schloss = {}, threading.Lock()

    def popen(befehl, **kw):
        if "lesen" not in befehl:
            return subprocess.Popen(befehl, **kw)
        art = (tuple(befehl), repr(sorted(kw.items(), key=lambda x: x[0])))
        with schloss:
            schlange = warten.setdefault(art, [])
            while len(schlange) <= vorrat:
                schlange.append(subprocess.Popen(befehl, **kw))
            return schlange.pop(0)

    echt = kind.subprocess
    kind.subprocess = types.SimpleNamespace(**{**vars(subprocess), "Popen": popen})
    try:
        yield
    finally:
        kind.subprocess = echt
        with schloss:
            for p in (p for schlange in warten.values() for p in schlange):
                p.kill()
                p.wait()
                p.stdin.close()
                p.stdout.close()

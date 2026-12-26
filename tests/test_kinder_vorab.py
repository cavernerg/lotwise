"""Der Vorrat an Kindprozessen (tests/kinder_vorab.py) liefert dasselbe wie der gewöhnliche Weg und lässt nichts zurück."""
import subprocess

from lotwise.lesen import kind
from tests.kinder_vorab import kinder_vorab
from tests.muster import pdf as M


def _pdf(i):
    return M.pdf([[(15, 1, "Mitteilung der Musterbank"), (15, 3, f"Schreiben Nummer {i:04d}")]])


def test_je_pdf_ein_eigenes_kind_mit_gleichem_ergebnis(monkeypatch):
    gestartet, echt = [], subprocess.Popen

    def popen(*a, **k):
        gestartet.append(echt(*a, **k))
        return gestartet[-1]
    ohne = [kind.im_kind("lesen", _pdf(i)) for i in range(3)]
    monkeypatch.setattr(subprocess, "Popen", popen)
    with kinder_vorab(kind, vorrat=2):
        assert [kind.im_kind("lesen", _pdf(i)) for i in range(3)] == ohne
        assert ohne[0]["zustand"] == "gelesen"
        assert kind.im_kind("seitenbild", _pdf(0), seite=1).startswith(b"\x89PNG")      # geht am Vorrat vorbei
        benutzt = [p for p in gestartet if p.poll() == 0]
        assert len(benutzt) == 4 and len(gestartet) == 4 + 2                             # keins liest zwei PDFs, zwei warten noch
    assert all(p.poll() is not None for p in gestartet)
    assert kind.subprocess is subprocess

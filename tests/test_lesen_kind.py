"""Kindprozess. Grenzen wirken nur unter Linux; die Schnittstelle ist überall gleich.

Die bösartigen Aufträge unten laufen im Kind mit genau denselben Grenzen wie das Lesen (kind._kind).
"""
import io
import os
import socket
import sys
import time

import pytest

from lotwise.lesen import kind
from tests.muster import pdf

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Grenzen nur unter Linux")


def _datei(daten):
    try:
        open(__file__, "rb").close()
        return b"offen"
    except OSError as e:
        return b"gesperrt " + type(e).__name__.encode()


def _netz(daten):
    try:
        socket.socket(socket.AF_INET, socket.SOCK_STREAM).close()
        return b"offen"
    except OSError as e:
        return b"gesperrt " + type(e).__name__.encode()


def _prozess(daten):
    try:
        pid = os.fork()
    except OSError as e:
        return b"gesperrt " + type(e).__name__.encode()
    if pid == 0:
        os._exit(0)
    return b"offen"


def _speicher(daten):
    return bytes(bytearray(1 << 30))[:2]


def _schleife(daten):
    while True:
        pass


def _umgebung(daten):
    return "\n".join(sorted(os.environ)).encode() + b"|" + "|".join(os.environ.values()).encode()


def _schlafen(daten):
    time.sleep(30)


def _laut(daten):
    sys.stderr.write("GEHEIM-STDERR\n")
    sys.stderr.flush()
    return b"x" * (kind.MAX_AUSGABE["lesen"] + 10)


BOESE = {"datei": _datei, "netz": _netz, "prozess": _prozess, "speicher": _speicher, "schleife": _schleife,
         "schlafen": _schlafen, "laut": _laut, "umgebung": _umgebung}


def _kind():
    kind._kind(BOESE)


def boese(auftrag, **kw):
    return kind._starte(auftrag, b"%PDF-", {}, modul="tests.test_lesen_kind", **kw)


def test_lesen_im_kind_liefert_extrakt_und_rechtecke():
    r = kind.im_kind("lesen", pdf.pdf(pdf.abrechnung(), "A"))
    assert (r["zustand"], r["belegart"], r["technik"], r["textweg"]) == ("gelesen", "wertpapierabrechnung", "A", "tounicode_entfernt")
    assert r["extrakt"]["urteil"] == "sicher", r["extrakt"]["gruende"]
    q = r["extrakt"]["vorgaenge"][0]["fundstellen"]["isin"]
    x0, y0, x1, y1 = r["rechtecke"][f"{q['seite']}/{q['zeile']}"]
    assert x0 < x1 and y0 < y1


def test_ertrag_im_kind():
    r = kind.im_kind("lesen", pdf.pdf(pdf.ertrag(), "C"))
    assert r["belegart"] == "dividende" and r["extrakt"]["urteil"] == "sicher"


def test_unbekannter_beleg_nur_mit_merkmalen():
    """Ohne erkannten Belegtyp: kein Leser, nur Merkmale des Schreibens (Wahrheitswerte, ISINs), nie Text."""
    r = kind.im_kind("lesen", pdf.pdf([[(17, 1, "Liebe Kundin")]], "C"))
    assert (r["zustand"], r["belegart"], r["extrakt"]["belegart"], r["extrakt"]["urteil"]) == ("gelesen", None, None, "pruefen")
    assert r["extrakt"]["schreiben"] == {"vorgang": False, "massnahme": False, "isin": []} and r["extrakt"]["vorgaenge"] == []


@pytest.mark.parametrize("daten,grund", [(b"kein pdf", "kein PDF"),
                                         (pdf.mit_javascript(pdf.pdf(pdf.abrechnung())), "aktive Inhalte"),
                                         (pdf.verschluesselt(pdf.pdf(pdf.abrechnung())), "verschlüsselt")])
def test_abgewiesen(daten, grund):
    assert kind.im_kind("lesen", daten) == {"zustand": "abgewiesen", "grund": grund}


@pytest.mark.parametrize("technik", ["A", "C"])
def test_seitenbild_im_kind(technik):
    assert kind.im_kind("seitenbild", pdf.pdf(pdf.abrechnung(), technik), seite=1, dpi=60).startswith(b"\x89PNG")


def test_seitenbild_ausserhalb_ist_fehler():
    with pytest.raises(kind.KindFehler) as e:
        kind.im_kind("seitenbild", pdf.pdf(pdf.abrechnung()), seite=5)
    assert e.value.grund == "seite"
    with pytest.raises(kind.KindFehler) as e:
        kind.im_kind("seitenbild", b"kein PDF", seite=1)
    assert (e.value.grund, e.value.ende) == ("abbruch", kind._ABBRUCH)


def test_kind_erbt_keine_geheimnisse(monkeypatch):
    """Ein PDF ist fremde Eingabe: der Prozess, der es liest, bekommt weder Geheimnisse noch andere Einstellungen."""
    monkeypatch.setenv("LOTWISE_OIDC_SECRET", "geheim-im-test")
    monkeypatch.setenv("IRGENDEIN_TOKEN", "geheim-im-test")
    namen, werte = boese("umgebung").split(b"|", 1)
    assert b"geheim-im-test" not in werte and b"LOTWISE_" not in namen and b"IRGENDEIN_TOKEN" not in namen


@pytest.mark.messung
def test_wanduhr_beendet_das_kind():
    t = time.monotonic()
    with pytest.raises(kind.KindFehler) as e:
        boese("schlafen", wanduhr=1)
    assert e.value.grund == "zeitlimit" and time.monotonic() - t < 10


def test_zu_viel_ausgabe_und_stderr_wird_nie_weitergereicht(capfd):
    with pytest.raises(kind.KindFehler) as e:
        boese("laut", wanduhr=300)    # unter Last braucht schon der Start des Kinds viele Sekunden
    assert e.value.grund == "ausgabe_zu_gross"
    assert "GEHEIM" not in capfd.readouterr().err


class _StockenderLeser:
    """Unter Last kommt der Lesefaden erst lange nach dem Ende des Kinds an die Reihe."""

    def __init__(self, daten):
        self.daten, self.erstes = io.BytesIO(daten), True

    def read(self, n):
        if self.erstes:
            self.erstes = False
            time.sleep(6)
        return self.daten.read(n)


class _BeendetesKind:
    returncode = 0

    def __init__(self, *a, **kw):
        self.stdin, self.stdout = io.BytesIO(), _StockenderLeser(b"x" * (kind.MAX_AUSGABE["lesen"] + 10))

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


def test_zu_viel_ausgabe_auch_wenn_der_leser_erst_nach_dem_kind_fertig_wird(monkeypatch):
    monkeypatch.setattr(kind.subprocess, "Popen", _BeendetesKind)
    with pytest.raises(kind.KindFehler) as e:
        kind._starte("lesen", b"%PDF-", {})
    assert e.value.grund == "ausgabe_zu_gross"


def test_fehler_beim_lesen_ist_zustand_fehler(monkeypatch):
    monkeypatch.setattr(kind, "WANDUHR", 0.001)
    assert kind.im_kind("lesen", pdf.pdf(pdf.abrechnung()))["zustand"] == "fehler"


@linux
@pytest.mark.parametrize("auftrag", ["datei", "netz", "prozess"])
def test_kind_kann_keine_dateien_netz_oder_prozesse_oeffnen(auftrag):
    assert boese(auftrag).startswith(b"gesperrt")


@linux
def test_speicherbombe_wird_beendet():
    with pytest.raises(kind.KindFehler) as e:
        boese("speicher")
    assert e.value.grund == "speicher"


@linux
@pytest.mark.messung
def test_endlosschleife_endet_an_der_cpu_grenze():
    t = time.monotonic()
    with pytest.raises(kind.KindFehler) as e:
        boese("schleife", grenzen={**kind.GRENZEN, "cpu": 1}, wanduhr=30)
    assert e.value.grund == "zeitlimit" and time.monotonic() - t < 20


@linux
def test_grenzen_sind_im_kind_gesetzt():
    assert kind.GRENZEN == {"speicher": 256 * 2**20, "cpu": 30} and kind.WANDUHR == 60


def _a3_belege():
    from tests.test_lesen_bestand import POS
    from tests.test_lesen_ertraegnis import ABSCHNITTE
    from tests.test_lesen_konto import ERTRAG, KAUF, KO, auszug
    return [("kontoauszug", pdf.pdf(auszug(KAUF, ERTRAG, KO, je_seite=2), "A")), ("kundenreporting", pdf.pdf(pdf.bestand(POS))),
            ("ertraegnisaufstellung", pdf.pdf(pdf.ertraegnis(ABSCHNITTE))),
            ("jahressteuerbescheinigung", pdf.pdf(pdf.jahressteuerbescheinigung())),
            ("kapitalmassnahme", pdf.pdf(pdf.ankuendigung(), "B"))]


@pytest.mark.parametrize("typ,daten", _a3_belege(), ids=lambda x: x if isinstance(x, str) else "")
def test_belege_unter_den_grenzen_des_kinds(typ, daten):
    r = kind.im_kind("lesen", daten)
    assert (r["zustand"], r["belegart"]) == ("gelesen", typ)
    assert r["extrakt"]["urteil"] == "sicher", r["extrakt"]["gruende"]

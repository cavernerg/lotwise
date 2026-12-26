"""Grenzen eines ZIP aus fremder Hand, für alle drei Stellen, die eines öffnen (Erkennen, Gesamtexport, Belege): Verzeichnis und Zahl der
Einträge vor dem Öffnen, gepackt zu entpackt, Packverfahren, Namen, Pfade, ZIP im ZIP; gelesen wird nie im Ereignisfaden.
Nur erfundene Daten."""
import asyncio
import io
import struct
import tracemalloc
import zipfile
import zlib

import pytest

from lotwise.einlesen import annahme, datei_gemeinsam as g, datei_gesamt as gs, stapel
from lotwise.kern.buchen import Regelverstoss
from lotwise.web import routen_import
from tests.test_import_gesamt import export, frisch  # noqa: F401
from tests.test_import_routen import c, env, senden  # noqa: F401


def verzeichnis_zip(anzahl, gemeldet=None, zip64=False):
    """ZIP fast nur aus Inhaltsverzeichnis: `anzahl` Einträge zu 47 Byte; das Ende der Datei meldet `gemeldet`."""
    gemeldet = anzahl if gemeldet is None else gemeldet
    kopf = b"PK\x03\x04" + struct.pack("<5H3L2H", 20, 0, 0, 0, 0, 0, 0, 0, 1, 0) + b"a"
    cd = (b"PK\x01\x02" + struct.pack("<6H3L5H2L", 20, 20, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0) + b"a") * anzahl
    ende64 = b""
    if zip64:
        ende64 = b"PK\x06\x06" + struct.pack("<Q2H2L4Q", 44, 45, 45, 0, 0, gemeldet, gemeldet, len(cd), len(kopf)) + \
            b"PK\x06\x07" + struct.pack("<LQL", 0, len(kopf) + len(cd), 1)
        ende = struct.pack("<4H2LH", 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0)
    else:
        ende = struct.pack("<4H2LH", 0, 0, gemeldet & 0xFFFF, gemeldet & 0xFFFF, len(cd), len(kopf), 0)
    return kopf + cd + ende64 + b"PK\x05\x06" + ende


def packen(dateien, verfahren=zipfile.ZIP_DEFLATED):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", verfahren) as z:
        for n, d in dateien:
            z.writestr(n, d)
    return b.getvalue()


def als_gesamt(roh):
    gs._datei(roh)


def als_belege(roh):
    gs._zip(roh)


def erkennen(roh):
    assert routen_import._art(io.BytesIO(roh), None) == "belege"      # der Belegweg nennt den Fehler


@pytest.mark.parametrize("zip64", (False, True))
@pytest.mark.parametrize("gemeldet", (None, 1))
@pytest.mark.parametrize("stelle", (als_gesamt, als_belege, erkennen))
def test_grosses_verzeichnis_wird_nie_gelesen(stelle, gemeldet, zip64):
    roh = verzeichnis_zip(60_000, gemeldet, zip64)
    assert len(roh) < 3 * 2**20
    tracemalloc.start()
    try:
        if stelle is erkennen:
            stelle(roh)
        else:
            with pytest.raises(Regelverstoss, match="Inhaltsverzeichnis"):
                stelle(roh)
        spitze = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert spitze < 2 * len(roh), spitze      # die Kopie für BytesIO, nicht 60.000 Einträge


@pytest.mark.parametrize("gemeldet", (None, 1))
@pytest.mark.parametrize("stelle", (als_gesamt, als_belege))
def test_zu_viele_eintraege_auch_bei_gefaelschter_zahl(stelle, gemeldet):
    with pytest.raises(Regelverstoss, match="mehr als 2000 Dateien"):
        stelle(verzeichnis_zip(g.MAX_ZIP_DATEIEN + 1, gemeldet))


def test_gefaelschte_zahl_scheitert_vor_dem_oeffnen(monkeypatch):
    monkeypatch.setattr(zipfile, "ZipFile", lambda *a, **k: pytest.fail("geöffnet"))
    with pytest.raises(Regelverstoss, match="mehr als 2000 Dateien"):
        als_belege(verzeichnis_zip(1, 50_000))


@pytest.mark.parametrize("verfahren", (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA))
@pytest.mark.parametrize("stelle", (als_gesamt, als_belege))
def test_nur_die_ueblichen_packverfahren(stelle, verfahren):
    with pytest.raises(Regelverstoss, match="Packverfahren"):
        stelle(packen([("a.pdf", b"%PDF-1.4 x")], verfahren))


@pytest.mark.parametrize("stelle", (als_gesamt, als_belege))
def test_sehr_langer_name(stelle):
    with pytest.raises(Regelverstoss, match="Name"):
        stelle(packen([("a" * 5000 + ".pdf", b"%PDF-1.4 x")]))


def test_verhaeltnis_gepackt_zu_entpackt_belege(monkeypatch):
    monkeypatch.setattr(g, "VERHAELTNIS_AB", 2**20, raising=False)
    with pytest.raises(Regelverstoss, match="entpackt zu groß"):
        als_belege(packen([("a.pdf", b"%PDF-1.4" + bytes(3 * 2**20))]))
    assert len(gs._zip(packen([("a.pdf", b"%PDF-1.4" + bytes(2**19))]))) == 1      # kleine Dateien dürfen sich gut packen lassen


def test_verhaeltnis_gepackt_zu_entpackt_gesamt(monkeypatch):
    monkeypatch.setattr(g, "VERHAELTNIS_AB", 2**20, raising=False)
    z = gs._datei(packen([("papier.jsonl", b"[" + b" " * 1000 + b"]\n") for _ in range(1)] + [("kurs.jsonl", (b"[" + b" " * 1000 + b"]\n") * 4000)]))
    leser = gs._Leser(z)
    assert len(list(leser.zeilen_von("papier.jsonl"))) == 1
    with pytest.raises(Regelverstoss, match="entpackt zu groß"):
        list(leser.zeilen_von("kurs.jsonl"))


def test_eigener_gesamtexport_geht_weiter(tmp_path, export):  # noqa: F811
    con = frisch(tmp_path)
    assert gs.vorschau(con, export)["format"] == "gesamt"
    assert routen_import._art(io.BytesIO(export), None) == "gesamt"


def test_pfade_und_zip_im_zip():
    innen = packen([("b.pdf", b"%PDF-1.4 x")])
    dateien = gs._zip(packen([("../../x/a.pdf", b"%PDF-1.4 y"), ("..\\c.pdf", b"%PDF-1.4 z"), ("innen.zip", innen)]))
    assert [n for n, _, _ in dateien] == ["a.pdf", "c.pdf", "innen.zip"]
    v = annahme.vorlesen([(n, h) for n, _, h in dateien], lambda d: {"zustand": "gelesen"})
    assert [x.abgewiesen for x in v][2] == "kein PDF"
    with pytest.raises(Regelverstoss):
        gs.kopf(gs._datei(packen([("../lotwise-gesamt.json", b"{}")])))


def _im_ereignisfaden():
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


def test_erkennen_laeuft_nicht_im_ereignisfaden(c, monkeypatch):  # noqa: F811
    wo, alt = [], routen_import._art
    monkeypatch.setattr(routen_import, "_art", lambda *a: (wo.append(_im_ereignisfaden()), alt(*a))[1])
    r = senden(c, verzeichnis_zip(60_000), "a.zip")
    assert r.status_code == 422 and "Inhaltsverzeichnis" in r.json()["fehler"]["text"], r.text
    assert wo == [False]


def test_grosse_vorschau_entsteht_nicht_im_ereignisfaden(c, monkeypatch):  # noqa: F811
    wo, alt = [], stapel.vorschau

    class Merkt(dict):
        def items(self):
            wo.append(_im_ereignisfaden())
            return super().items()
    monkeypatch.setattr(stapel, "vorschau", lambda *a: Merkt(alt(*a)))
    r = senden(c, "Datum;Art;ISIN;Stück;Betrag\n2026-03-02;kauf;ZZ00WELT0001;10;250\n".encode())
    assert r.status_code == 200 and len(r.json()["zeilen"]) == 1
    assert wo and not any(wo)


def gefaelscht(anzahl, echt):
    """Einträge, die entpackt `echt` Bytes haben, aber (mit passender Prüfsumme) nur 10 angeben."""
    b = io.BytesIO(packen([(f"{i}.pdf", b"%PDF-1.4 x" + bytes(echt)) for i in range(anzahl)]))
    with zipfile.ZipFile(b, "a") as z:
        for i in z.infolist():
            i.file_size, i.CRC = 10, zlib.crc32(b"%PDF-1.4 x")
        z._didModify = True      # Verzeichnis mit den falschen Angaben neu schreiben
    return b.getvalue()


def test_gefaelschte_groesse_entpackt_nie_mehr_als_angegeben():
    roh = gefaelscht(1, 100 * 2**20)
    assert len(roh) < 2**20
    tracemalloc.start()
    try:
        (_, _, holen), = gs._zip(roh)
        erst = tracemalloc.get_traced_memory()[1]
        tracemalloc.reset_peak()
        assert holen() == b"%PDF-1.4 x"
        dann = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert max(erst, dann) < 2 * 2**20, (erst, dann)

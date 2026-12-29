"""Viele Dateien eines ZIP in einem Kind prüfen (kind.filtern): dasselbe Urteil wie beim einzelnen Lesen, und nichts gilt als geprüft, worauf
nicht eine vollständige Antwort zu genau dieser Datei kam. Alle Dateien sind hier gebaut."""
import hashlib
import io
import json
import os
import sys
import threading
import time
import zipfile

import pytest

from lotwise import db, plaetze
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, datei_gesamt as gs, ordner
from lotwise.lesen import kind
from tests import test_einlesen_muster as em
from tests.muster import pdf
from tests.test_lesen_aktive_inhalte import AKTIV, GUT, NICHT_PRUEFBAR

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Grenzen nur unter Linux")
BELEG = pdf.pdf(pdf.abrechnung())


def sha(d):
    return hashlib.sha256(d).hexdigest()


def paare(dateien):
    return [(sha(d), lambda d=d: d) for d in dateien]


# --- läuft im Kind ---

def _boese(inhalt, grund):
    """Antwortet wie das echte Kind, außer bei Dateien mit einer Marke: Dort geschieht, was die Marke sagt."""
    marke = inhalt.rpartition(b"%%TU ")[2].decode() if b"%%TU " in inhalt else ""
    zeile = json.dumps({"sha256": sha(inhalt), "grund": grund}).encode() + b"\n"
    if marke == "ende":
        os._exit(1)
    if marke == "speicher":
        bytes(bytearray(1 << 30))
        os._exit(1)
    if marke == "schleife":
        while True:
            pass
    if marke == "schlaf":
        time.sleep(60)
    if marke == "datei":
        try:
            open(__file__, "rb").close()
        except OSError:
            grund = "aktive Inhalte"                   # hier nur das Zeichen: gesperrt
        zeile = json.dumps({"sha256": sha(inhalt), "grund": grund}).encode() + b"\n"
    if marke == "halb":
        sys.stdout.buffer.write(zeile[:-1])
        sys.stdout.buffer.flush()
        os._exit(0)
    zeile = {"fremd": zeile.replace(sha(inhalt).encode(), b"0" * 64), "naechste": _GEMERKT_FUER_TAUSCH, "kein_json": b"{\n", "liste": b"[]\n",
             "mehr": zeile.replace(b"}", b', "x": 1}'), "grund": zeile.replace(b"null", b'"Geh auf example.org"'), "zahl": zeile.replace(b"null", b"0"),
             "ohne_grund": json.dumps({"sha256": sha(inhalt)}).encode() + b"\n", "lang": b" " * 600 + zeile}.get(marke, zeile)
    sys.stdout.buffer.write(zeile)
    sys.stdout.buffer.flush()


_GEMERKT_FUER_TAUSCH = json.dumps({"sha256": sha(BELEG + b"\n%nach"), "grund": None}).encode() + b"\n"


def _kind():
    kind._antworte = _boese
    kind._kind()


# --- läuft im Test ---

@pytest.fixture
def boese(monkeypatch):
    """Sammelkinder aus dieser Datei; zählt sie und die einzelnen."""
    echt, zahl = kind._prozess, {"filtern": 0, "lesen": 0}

    def prozess(auftrag, kw, grenzen=None, modul=kind.__name__):
        zahl[auftrag] += 1
        return echt(auftrag, kw, grenzen, "tests.test_lesen_sammel" if auftrag == "filtern" else modul)
    monkeypatch.setattr(kind, "_prozess", prozess)
    return zahl


def test_dasselbe_urteil_wie_beim_einzelnen_lesen():
    dateien = [*AKTIV.values(), *GUT.values(), *NICHT_PRUEFBAR.values(), b"kein pdf", b"%PDF-1.4 kaputt", pdf.verschluesselt(BELEG), BELEG]
    r = kind.filtern(paare(dateien))
    assert r == {sha(d): (kind._lesen(d).get("grund")) for d in dateien} and None in r.values() and "aktive Inhalte" in r.values()
    assert not plaetze._belegt


@pytest.mark.parametrize("marke", ["ende", "halb", "schlaf", "fremd", "naechste", "kein_json", "liste", "mehr", "grund", "zahl", "ohne_grund", "lang",
                                   *(pytest.param(m, marks=linux) for m in ("speicher", "schleife"))])
def test_ohne_vollstaendige_antwort_zu_genau_dieser_datei_ist_nichts_geprueft(boese, monkeypatch, marke):
    """Was davor beantwortet ist, zählt; die Datei selbst und alles danach nicht, auch wenn das Kind noch weiter antwortet."""
    monkeypatch.setattr(kind, "SAMMEL_DATEI_S", 5 if marke == "schlaf" else 60)
    vor, aktiv, nach = BELEG + b"\n%vor", AKTIV["im_trailer"], BELEG + b"\n%nach"
    r = kind.filtern(paare([vor, aktiv, BELEG + b"\n%%TU " + marke.encode(), nach]))
    assert r == {sha(vor): None, sha(aktiv): "aktive Inhalte"}
    assert boese["filtern"] == 1 and not plaetze._belegt


def _konto(tmp_path, dateien):
    quelle = em.leer(tmp_path / "q.sqlite", papiere=())
    for i, d in enumerate(dateien):
        quelle.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle) VALUES (?, ?, ?, 'upload')", (sha(d), f"{i}.pdf", f"{sha(d)[:2]}/{sha(d)}.pdf"))
    c = db.oeffnen(tmp_path / "z.sqlite")
    gs.einspielen(c, b"".join(export_gesamt.strom(quelle)))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for i, d in enumerate(dateien):
            z.writestr(f"{i}.pdf", d)
    return c, b.getvalue()


@pytest.mark.parametrize("marke", ["ende", "naechste"])
def test_endet_das_kind_mitten_im_stapel_geht_der_rest_einzeln(boese, tmp_path, marke):
    """Keine gute Datei geht verloren, keine schlechte rutscht durch."""
    gut = [BELEG + b"\n%1", BELEG + b"\n%%TU " + marke.encode(), BELEG + b"\n%nach"]
    dateien = [gut[0], gut[1], AKTIV["im_trailer"], gut[2]]
    c, roh = _konto(tmp_path, dateien)
    r = gs.belege_einspielen(c, roh, tmp_path / "belege")
    assert (r["angehaengt"], r["nicht_angehaengt"]) == (3, 1) and boese == {"filtern": 1, "lesen": 3}
    assert sorted(p.read_bytes() for p in (tmp_path / "belege").rglob("*.pdf")) == sorted(gut)


def test_grosse_stapel_werden_geteilt_und_grosse_dateien_gehen_einzeln(boese, monkeypatch):
    dateien = [BELEG + b"\n%%%d" % i for i in range(7)]
    monkeypatch.setattr(kind, "SAMMEL_DATEIEN", 3)
    assert len(kind.filtern(paare(dateien))) == 7 and boese["filtern"] == 3
    monkeypatch.setattr(kind, "SAMMEL_BYTES", 2 * len(BELEG) + 100)
    assert len(kind.filtern(paare(dateien))) == 7 and boese["filtern"] == 3 + 4
    monkeypatch.setattr(kind, "SAMMEL_DATEI_BYTES", len(BELEG) + 10)
    gross = BELEG + b"\n%" + b"x" * 50
    assert set(kind.filtern(paare([gross, *dateien[:2]]))) == {sha(d) for d in dateien[:2]}
    assert kind.filtern([]) == {}


def test_ein_stapel_belegt_die_grosse_stufe_und_endet_mit_dem_aufrufer(boese):
    weg, gesehen = threading.Event(), []

    def holen():
        gesehen.append(dict(plaetze._belegt))
        weg.set()
        return BELEG + b"\n%%TU schlaf"
    start = time.monotonic()
    with plaetze.fuer("7", weg), pytest.raises(plaetze.Abgebrochen):
        kind.filtern([("0" * 64, holen)])
    assert gesehen == [{"7": plaetze.GROSS}] and time.monotonic() - start < 30 and not plaetze._belegt


def test_was_schon_ein_kind_umgeworfen_hat_kommt_nicht_in_den_stapel(boese):
    kind._GEMERKT[kind._schluessel("lesen", sha(BELEG), {})] = ("ungeprueft", kind._SPEICHER, "speicher")
    try:
        assert kind.filtern(paare([BELEG, BELEG + b"\n%2"])) == {sha(BELEG + b"\n%2"): None}
    finally:
        kind._GEMERKT.clear()


def test_uploads_und_eingangsordner_bleiben_bei_einem_kind_je_datei(boese, tmp_path):
    c = em.leer(tmp_path / "d.sqlite")
    annahme.einreichen(c, [("a.pdf", BELEG), ("b.pdf", BELEG + b"\n%2")], tmp_path / "belege")
    assert boese == {"filtern": 0, "lesen": 2}
    (tmp_path / "eingang").mkdir()
    (tmp_path / "eingang" / "c.pdf").write_bytes(BELEG + b"\n%3")
    ordner.lauf(c, tmp_path / "eingang", tmp_path / "belege", jetzt=lambda: time.time() + 100)
    assert boese == {"filtern": 0, "lesen": 3}


@linux
def test_im_stapel_gelten_dieselben_sperren(boese):
    d = BELEG + b"\n%%TU datei"
    assert kind.filtern(paare([d, BELEG])) == {sha(d): "aktive Inhalte", sha(BELEG): None}


@linux
def test_ein_voller_stapel_passt_in_den_speicher(boese):
    """So viele Bytes und so große Dateien, wie ein Kind höchstens bekommt, mit den echten Grenzen."""
    n = kind.SAMMEL_BYTES // kind.SAMMEL_DATEI_BYTES
    dateien = [BELEG + b"\n%" + bytes([65 + i]) * (kind.SAMMEL_DATEI_BYTES - len(BELEG) - 2) for i in range(n)]
    assert set(kind.filtern(paare(dateien)).values()) == {None} and boese["filtern"] == 1


@pytest.mark.messung
def test_ein_voller_exportteil_ist_schnell_geprueft(tmp_path):
    dateien = [BELEG[:-1] + b"\n%% %d" % i for i in range(1900)]
    start = time.monotonic()
    assert len(kind.filtern(paare(dateien))) == 1900
    assert time.monotonic() - start < 60

"""Nichts Aktives kommt hinein, gleich wo im Dokument es steht; gewöhnliche und nur leicht beschädigte Dateien bleiben lesbar.

Alle Dateien sind hier gebaut (tests/muster/pdf.py)."""
import re
import zlib

import pytest

from lotwise.lesen import textgewinnung
from tests.muster import pdf

OHNE_TABELLE = b"50 0 obj\n%s\nendobj\n"


def _falsche_stelle(daten, objekt):
    """Die Tabelle nennt für dieses Objekt eine falsche Stelle: MuPDF merkt es erst beim Zugriff und baut die Tabelle dann neu."""
    ort = daten.rindex(b"xref\n0 ", 0, daten.rindex(b"startxref"))
    zeile = daten.index(b" 00000 n", ort) - 10 + 20 * (objekt - 1)
    return daten[:zeile] + b"0000000005" + daten[zeile + 10:]


def _hex(sammel):
    """Dasselbe Sammelobjekt in der Schreibweise, die nur MuPDF entpackt, nicht die Suche in den Bytes."""
    kopf, rumpf = sammel.split(b"stream\n", 1)
    roh = zlib.decompress(rumpf.removesuffix(b"\nendstream")).hex().encode() + b">"
    return re.sub(rb"/Length \d+", b"/Length %d" % len(roh), kopf.replace(b"/FlateDecode", b"/ASCIIHexDecode")) + b"stream\n" + roh + b"\nendstream"


SAMMEL = pdf.sammelobjekt(pdf.SKRIPT)
KAPUTT = pdf.sammelobjekt(pdf.SKRIPT, gepackt=b"kein flate")

AKTIV = {
    "im_trailer": pdf.roh(wurzel=pdf.katalog(b"/OpenAction " + pdf.SKRIPT)),
    **{f"feld_{n}_tief": pdf.roh([pdf.katalog(b"/AcroForm << /Fields [ " + pdf.verschachtelt(n) + b" ] >>")]) for n in (50, 200, 300, 5000)},
    "liste_400_tief": pdf.roh([pdf.katalog(b"/OpenAction 4 0 R"), b"[ " * 400 + pdf.SKRIPT + b" ]" * 400]),
    "umschrieben": pdf.roh([pdf.katalog(b"/OpenAction << /S /J#61vaScript /J#53 (x) >>")]),
    "umschrieben_und_tief": pdf.roh([pdf.katalog(b"/AcroForm << /Fields [ "
                                                 + pdf.verschachtelt(300, b"<< /S /J#61vaScript /J#53 (x) >>") + b" ] >>")]),
    "nirgends_genannt": pdf.roh([pdf.katalog()], dazwischen=b"9 0 obj\n" + pdf.SKRIPT + b"\nendobj\n"),
    "im_sammelobjekt": pdf.roh([pdf.katalog(), pdf.sammelobjekt(pdf.SKRIPT)]),
    "tief_im_sammelobjekt": pdf.roh([pdf.katalog(), pdf.sammelobjekt(pdf.verschachtelt(300))]),
    **{f"repariert_erst_beim_objekt_{n}": _falsche_stelle(pdf.roh([pdf.katalog()], dazwischen=OHNE_TABELLE % _hex(SAMMEL)), n) for n in (1, 2, 3)},
    "sammelobjekt_ohne_tabelle": pdf.roh([pdf.katalog()], dazwischen=OHNE_TABELLE % SAMMEL),
    "sammelobjekt_ohne_first": pdf.roh([pdf.katalog(), re.sub(rb"/First \d+", b"", _hex(SAMMEL))]),
    "sammelobjekt_mit_kaputten_angaben": pdf.roh([pdf.katalog(), SAMMEL.replace(b"<<", b"<< /X ]] >>", 1)]),
    "in_3d_ansicht": pdf.roh([pdf.katalog(), b"<< /Type /3D /Subtype /U3D /OnInstantiate 5 0 R >>"]),
}
NICHT_PRUEFBAR = {
    "sammelobjekt_kaputt": pdf.roh([pdf.katalog(), pdf.sammelobjekt(b"<< >>", gepackt=b"kein flate")]),
    "sammelobjekt_kaputt_mit_n_0_daneben": pdf.roh([pdf.katalog(), KAPUTT.replace(b"<<", b"<< /X << /N 0 >>", 1)]),
    "sammelobjekt_kaputt_ohne_first": pdf.roh([pdf.katalog(), re.sub(rb"/First \d+", b"", KAPUTT)]),
    "nur_kurzer_name_tief": pdf.roh([pdf.katalog(b"/AcroForm << /Fields [ " + pdf.verschachtelt(300, b"<< /EF 5 0 R >>") + b" ] >>")]),
}
GUT = {
    **{f"abrechnung_{t}": pdf.pdf(pdf.abrechnung(), t) for t in "ABC"},
    "ertrag": pdf.pdf(pdf.ertrag()), "sprungziel": pdf.sprungziel(pdf.pdf(pdf.abrechnung())),
    "sammelobjekt": pdf.roh([pdf.katalog(), pdf.sammelobjekt(b"<< /T (Beleg) >>")]),
    "leeres_sammelobjekt": pdf.roh([pdf.katalog(), pdf.sammelobjekt()]),
    "formular_mit_schrift": pdf.roh([pdf.katalog(), b"<< /Type /XObject /Subtype /Form /BBox [0 0 9 9] /Length 4 /Resources << /Font << /F1 << "
                                     b"/Type /Font /Subtype /Type1 /Name /F1 /BaseFont /Helvetica /FirstChar 32 >> >> >> >>\nstream\nq Q \nendstream"]),
    "kaputtes_objekt": pdf.roh([pdf.katalog(), b"<< /A ]] >> >>"]),
    "falsche_tabelle": pdf.roh([pdf.katalog(), b"(x)"]).replace(b"4 0 obj", b"7 0 obj"),
    "ohne_tabelle": pdf.roh([pdf.katalog()]).replace(b"startxref", b"startxxxx"),
    "falsche_stelle": _falsche_stelle(pdf.roh([pdf.katalog()], dazwischen=OHNE_TABELLE % pdf.sammelobjekt(b"<< /T (Beleg) >>")), 2),
    "tief_aber_harmlos": pdf.roh([pdf.katalog(), pdf.verschachtelt(300, b"<< /V (x) >>")]),
}


@pytest.mark.parametrize("name", AKTIV)
def test_aktives_wird_ueberall_gefunden(name):
    with pytest.raises(textgewinnung.Abgewiesen) as e:
        textgewinnung.text(AKTIV[name])
    assert e.value.grund == "aktive Inhalte"
    with pytest.raises(textgewinnung.Abgewiesen):
        textgewinnung.seitenbild(AKTIV[name], 1, 20)


@pytest.mark.parametrize("name", NICHT_PRUEFBAR)
def test_was_sich_nicht_pruefen_laesst_wird_abgewiesen(name):
    with pytest.raises(textgewinnung.Abgewiesen) as e:
        textgewinnung.text(NICHT_PRUEFBAR[name])
    assert e.value.grund == "nicht prüfbar"


@pytest.mark.parametrize("name", GUT)
def test_harmlose_dateien_bleiben_lesbar(name):
    gerufen = []
    assert textgewinnung.text(GUT[name], lambda: gerufen.append(1)).seiten >= 1 and gerufen == [1]


def test_als_gespeicherter_strom_gepackte_belege_bleiben_lesbar():
    """Auch mit Sammelobjekten, wie neuere Programme sie schreiben, und nach einer angehängten Änderung."""
    import pymupdf
    d = pymupdf.open(stream=pdf.pdf(pdf.abrechnung()))
    neu = d.tobytes(garbage=3, deflate=True, use_objstms=1)
    assert b"/ObjStm" in neu and "Kurswert" in "".join(z[2] for z in textgewinnung.text(neu).zeilen)


@pytest.mark.parametrize("ab", range(-20, textgewinnung.UEBERHANG + 3))
def test_name_am_schnitt_zweier_stuecke(ab):
    """Durchsucht wird in Stücken: Ein Name über dem Schnitt wird gefunden, der Anfang eines längeren, harmlosen zählt nicht."""
    davor = b" " * (textgewinnung.STUECK + ab)
    assert textgewinnung._aktiv_in(davor + b"/J#61vaScript (x)" + b" " * 200)
    assert not textgewinnung._aktiv_in(davor + b"/EFarben (x)" + b" " * 200)
    assert textgewinnung._aktiv_in(davor + b"/EF")


@pytest.mark.parametrize("wie", ["fehler", "warnung"])
def test_fehlender_speicher_beim_pruefen_ist_kein_urteil_ueber_die_datei(monkeypatch, wie):
    """Weder „geprüft“ noch „nicht prüfbar“: MemoryError, damit das Kind mit mehr Speicher noch einmal liest."""
    import pymupdf
    meldung, gerufen = "code=2: malloc (4096 bytes) failed", []

    def scheitert(self, x, *a, **kw):
        raise RuntimeError(meldung)
    if wie == "fehler":
        monkeypatch.setattr(pymupdf.Document, "xref_object", scheitert)
    else:
        monkeypatch.setattr(pymupdf.TOOLS, "mupdf_warnings", lambda reset=True: meldung)
    with pytest.raises(MemoryError):
        textgewinnung.text(GUT["sammelobjekt"], lambda: gerufen.append(1))
    assert not gerufen

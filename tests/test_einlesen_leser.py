"""Grenzfälle der Leser und der Textgewinnung: Proben, unsichtbarer Text, aktive Inhalte, mehrere Belege, Kindprozess."""
import sys

import pymupdf
import pytest

from lotwise.lesen import kind, leser_abrechnung, leser_ertrag, textgewinnung
from tests.muster import pdf
from tests.test_lesen_ertrag import EUR_DIV


def lies_abr(seiten):
    return leser_abrechnung.lesen(textgewinnung.text(pdf.pdf(seiten)))


def lies_er(seiten):
    return leser_ertrag.lesen(textgewinnung.text(pdf.pdf(seiten)))


def test_fehlende_bruttozeile_ist_pruefen():
    e = lies_er(pdf.ertrag(**{**EUR_DIV, "geld": EUR_DIV["geld"][1:]}))
    assert e["urteil"] == "pruefen" and "fehlt: brutto" in e["gruende"]


def test_summenprobe_je_waehrung():
    e = lies_abr(pdf.abrechnung(geld=(("Kurswert", "EUR", "1.020,00"), ("Provision", "USD", "9,90"), ("XETRA-Kosten", "EUR", "0,61"))))
    assert e["urteil"] == "pruefen"


def test_steuer_in_anderer_waehrung_ist_pruefen():
    geld = (("Bruttoertrag", "97,50 EUR"), ("Kapitalertragsteuer (KESt)", "- 24,38 USD"), ("Solidaritätszuschlag auf KESt", "- 1,34 EUR"))
    assert lies_er(pdf.ertrag(**{**EUR_DIV, "geld": geld}))["urteil"] == "pruefen"


@pytest.mark.parametrize("schluss, urteil", [("13.03.2026 / 09:15", "sicher"), ("13.03.2016 / 09:15", "pruefen"),
                                             ("13.03.0226 / 09:15", "pruefen")])
def test_schlusstag_gegen_valuta(schluss, urteil):
    assert lies_abr(pdf.abrechnung(schluss=schluss))["urteil"] == urteil


def _dazu(daten, texte, **kw):
    d = pymupdf.open(stream=daten)
    s = d[0]
    for x, y, t in texte:
        s.insert_text((x, y), t, fontname="helv", **{"fontsize": 9, **kw})
    return d.tobytes()


@pytest.mark.parametrize("art", [{"color": (1, 1, 1)}, {"fontsize": 1}, {"render_mode": 3}, {"ort": (-500, 60)}])
def test_unsichtbarer_text_wird_nicht_gelesen(art):
    kw = dict(art)
    x, y = kw.pop("ort", (70, 60))
    d = _dazu(pdf.pdf(pdf.abrechnung()), [(x, y, "ISIN    ZZ0000000029    Kurs    EUR    25,50")], **kw)
    t = textgewinnung.text(d)
    assert not any("ZZ0000000029" in z[2] for z in t.zeilen) and t.unsichtbar
    e = leser_abrechnung.lesen(t)
    assert e["urteil"] == "pruefen" and "unsichtbarer Text" in e["gruende"]


@pytest.mark.parametrize("versteckt, kw", [
    ("XXXXXXxxXXX", {"fontsize": 0.1}), ("xxxxxxxx XXXX", {"fontsize": 0.1}),          # Dividenden: Schriftgröße 0, nur Buchstaben
    ("3", {"color": (1, 1, 1)}), ("Seite", {"color": (1, 1, 1)}), ("A 7", {"color": (1, 1, 1)})])   # weiße Beschriftung
def test_harmloser_unsichtbarer_text_nur_vermerkt(versteckt, kw):
    """Kein Fehlalarm: unsichtbarer Text ohne Belegwerte bleibt ungelesen,
    das Urteil bleibt sicher, am Extrakt steht ein Vermerk."""
    d = _dazu(pdf.pdf(pdf.ertrag(**EUR_DIV)), [(70, 60, versteckt)], **kw)
    t = textgewinnung.text(d)
    assert t.unsichtbar and t.unsichtbar_bedenklich is False
    e = leser_ertrag.lesen(t)        # eingefügte Schrift macht die Technik unbekannt; der unsichtbare Text ist kein Grund
    assert "unsichtbarer Text" not in e["gruende"], e["gruende"]
    assert e["vermerke"] == ["unsichtbarer Text ohne Belegwerte (nicht gelesen)"]


@pytest.mark.parametrize("versteckt", ["Kurswert", "25,50", "13.03.2026", "ZZ0000000029", "12345", "40 Stück", "netto"])
def test_unsichtbarer_text_mit_belegwerten_bleibt_pruefen(versteckt):
    d = _dazu(pdf.pdf(pdf.ertrag(**EUR_DIV)), [(70, 60, versteckt)], fontsize=0.1)
    e = leser_ertrag.lesen(textgewinnung.text(d))
    assert e["urteil"] == "pruefen" and "unsichtbarer Text" in e["gruende"]


def _aktion(obj):
    d = pymupdf.open(stream=pdf.pdf(pdf.abrechnung()))
    x = d.get_new_xref()
    d.update_object(x, obj)
    d.xref_set_key(d.pdf_catalog(), "OpenAction", f"{x} 0 R")
    return d.tobytes()


@pytest.mark.parametrize("obj", ["<< /S /GoToR /F (x.pdf) /D [0 /Fit] >>", "<< /S /ImportData /F (x.fdf) >>",
                                 "<< /S /Rendition /OP 0 >>", "<< /S /GoToE /D (x) /F (y.pdf) >>"])
def test_weitere_aktionen_abgewiesen(obj):
    with pytest.raises(textgewinnung.Abgewiesen):
        textgewinnung.text(_aktion(obj))


def test_anhang_ohne_type_abgewiesen():
    d = pymupdf.open(stream=pdf.pdf(pdf.abrechnung()))
    s = d.get_new_xref()
    d.update_object(s, "<< /Length 0 >>")
    d.update_stream(s, b"MZ boese")
    f = d.get_new_xref()
    d.update_object(f, f"<< /Type /Filespec /F (r.exe) /EF << /F {s} 0 R >> >>")
    a = d.get_new_xref()
    d.update_object(a, f"<< /Type /Annot /Subtype /FileAttachment /Rect [10 10 50 50] /FS {f} 0 R >>")
    d.xref_set_key(d[0].xref, "Annots", f"[{a} 0 R]")
    with pytest.raises(textgewinnung.Abgewiesen):
        textgewinnung.text(d.tobytes())


def _loeschen(daten, pfad):
    import os
    os.unlink(pfad)
    return b"geloescht"


def _kind():
    kind._kind({"loeschen": _loeschen, "nichts": lambda daten: b"ok"})


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Landlock nur unter Linux")
def test_kind_kann_keine_dateien_loeschen(tmp_path):
    opfer = tmp_path / "opfer"
    opfer.write_text("x")
    modul = "tests.test_einlesen_leser"
    assert kind._starte("nichts", b"%PDF-", {}, modul=modul) == b"ok"          # das Kind läuft
    with pytest.raises(kind.KindFehler):
        kind._starte("loeschen", b"%PDF-", {"pfad": str(opfer)}, modul=modul)
    assert opfer.exists()

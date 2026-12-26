import re

import pymupdf
import pytest

from lotwise.lesen import textgewinnung as tg
from tests.muster import pdf

SEITE = [(17, 0, "Abrechnung: Kauf von Wertpapieren"),
         (17, 2, "WKN"), (33, 2, "ZZ0001"), (79, 2, "Nominal"), (100, 2, "ST"), (125, 2, "40", "r"),
         (17, 3, "Kurswert"), (100, 3, "EUR"), (125, 3, "1.020,00", "r"),
         (17, 4, "Gebühr für Rückgabe")]


def texte(t, seite=None):
    return [z[2].strip() for z in t.zeilen if seite in (None, z[0])]


@pytest.mark.parametrize("technik", ["A", "B", "C"])
def test_zeilen_mit_spalten_in_allen_techniken(technik):
    t = tg.text(pdf.pdf([SEITE], technik))
    assert [re.split(r"\s{2,}", z) for z in texte(t)] == [
        ["Abrechnung: Kauf von Wertpapieren"], ["WKN", "ZZ0001", "Nominal", "ST", "40"],
        ["Kurswert", "EUR", "1.020,00"], ["Gebühr für Rückgabe"]]
    assert t.zeilen[1][2].index("WKN") == 17
    assert t.technik == technik and t.seiten == 1


def test_schriftfehler_ist_nachgebaut_und_wird_umgangen():
    daten = pdf.pdf([SEITE], "A")
    naiv = pymupdf.open(stream=daten)[0].get_text()
    assert "1.020,00" not in naiv and "Kurswert" not in naiv
    t = tg.text(daten)
    assert t.textweg == "tounicode_entfernt"
    assert tg.text(pdf.pdf([SEITE], "C")).textweg == "normal"


def test_stimmige_tabelle_bei_gleichem_schriftbau_bleibt():
    t = tg.text(pdf.pdf([SEITE], "A", tounicode="richtig"))
    assert t.textweg == "normal"
    assert "Kurswert" in texte(t)[2]


def test_zeile_hat_seite_nummer_und_rechteck():
    t = tg.text(pdf.pdf([SEITE, [(17, 5, "Zweite Seite")]], "B"))
    seite, nr, text, r = t.zeilen[-1]
    assert (seite, nr, text.strip()) == (2, 1, "Zweite Seite")
    x0, y0, x1, y1 = r
    assert abs(x0 - 17 * 4.2) < 1 and y0 < 80 + 5 * 13 < y1 + 1 and x1 > x0 + 30
    assert [z[1] for z in t.zeilen if z[0] == 1] == [1, 2, 3, 4]
    assert t.seiten == 2


def test_unbekannter_erzeuger_und_unbekannte_schrift():
    assert tg.text(pdf.pdf([SEITE], "C")).erzeuger == "XEP 4.28.759"
    assert tg.text(pdf.pdf([SEITE], "C", erzeuger="Neu 1.0")).erzeuger == "Neu 1.0"
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 100), "Helvetica pur")
    assert tg.text(doc.tobytes()).technik == "unbekannt"


@pytest.mark.parametrize("verderben,grund", [(pdf.mit_javascript, "aktive Inhalte"), (pdf.mit_launch, "aktive Inhalte"),
                                             (pdf.mit_anhang, "aktive Inhalte"), (pdf.verschluesselt, "verschlüsselt")])
def test_aktive_inhalte_und_verschluesselung_abgewiesen(verderben, grund):
    with pytest.raises(tg.Abgewiesen) as e:
        tg.text(verderben(pdf.pdf([SEITE], "C")))
    assert e.value.grund == grund


def test_sprungziel_ist_erlaubt():
    assert tg.text(pdf.sprungziel(pdf.pdf([SEITE], "C"))).seiten == 1


def test_kein_pdf_und_zu_viele_seiten():
    with pytest.raises(tg.Abgewiesen):
        tg.text(b"kein pdf")
    with pytest.raises(tg.Abgewiesen) as e:
        tg.text(pdf.pdf([[(17, 1, "x")]] * (tg.MAX_SEITEN + 1), "B"))
    assert e.value.grund == "zu viele Seiten"


def test_serienbrief_mit_300_seiten_wird_gelesen():
    """Schriftstücke ohne Buchungsinhalt (Serienbriefe, Berichte) bis 300 Seiten lassen sich ablegen; 300 dichte Textseiten
    liest der Kindprozess in wenigen Sekunden innerhalb seiner Zeit- und Speichergrenzen."""
    from lotwise.lesen import kind
    r = kind.im_kind("lesen", pdf.pdf([[(17, z, f"Serienbrief Zeile {z} Sehr geehrte Kundin, sehr geehrter Kunde") for z in range(1, 40)]] * 300, "B"))
    assert r["zustand"] == "gelesen" and r["seiten"] == 300


@pytest.mark.parametrize("technik", ["A", "C"])
def test_seitenbild_ist_png(technik):
    b = tg.seitenbild(pdf.pdf([SEITE, SEITE], technik), 2, dpi=50)
    assert b.startswith(b"\x89PNG")
    with pytest.raises(tg.KeineSeite):
        tg.seitenbild(pdf.pdf([SEITE], technik), 2)

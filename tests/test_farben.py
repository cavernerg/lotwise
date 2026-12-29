"""Gestaltungsregeln in app.css: Kontraste hell und dunkel, kleinste Schrift, Grenzen der Seitenbereiche."""
import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parents[1] / "oberflaeche" / "app.css").read_text(encoding="utf-8")


def farben(block):
    return dict(re.findall(r"--([\w-]+):(#[0-9a-f]{6})\b", block))


HELL = farben(re.search(r":root\{(.*?)\n\}", CSS, re.S)[1])
DUNKEL = farben(re.search(r':root\[data-theme="dark"\]\{(.*?)\n\}', CSS, re.S)[1])


def helligkeit(h):
    k = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in k)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def kontrast(a, b):
    x, y = sorted((helligkeit(a), helligkeit(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


@pytest.mark.parametrize("name,f", [("hell", HELL), ("dunkel", DUNKEL)])
def test_kontraste(name, f):
    for grund in ("blatt", "durchschlag"):
        for schrift in ("tinte", "tinte-2", "kuli", "rot"):
            assert kontrast(f[schrift], f[grund]) >= 4.5, (name, schrift, grund)
        for flaeche in ("kuli-f", "rot-f", "grau-f"):   # Säulen und Balken
            assert kontrast(f[flaeche], f[grund]) >= 3, (name, flaeche, grund, kontrast(f[flaeche], f[grund]))
        assert kontrast(f["rand"], f[grund]) >= 3, (name, "rand", grund, kontrast(f["rand"], f[grund]))
    assert kontrast(f["tinte"], f["marker"]) >= 4.5, name
    for schrift in ("tinte", "tinte-2", "kuli", "rot"):                # frei auf dem Grund steht Text, keine Fläche
        assert kontrast(f[schrift], f["grund"]) >= 4.5, (name, schrift, "grund")
    assert kontrast(f["rand"], f["grund"]) >= 3, (name, "rand", "grund")


def test_dunkel_nach_geraet_wie_nach_schalter():
    geraet = farben(re.search(r"@media \(prefers-color-scheme:dark\)\{(.*?)\n\}", CSS, re.S)[1])
    assert geraet == DUNKEL and set(HELL) >= set(DUNKEL)


def test_im_druck_ist_der_grund_weiss():
    druck = farben(re.search(r"@media print\{(.*?)\n\}", CSS, re.S)[1])
    assert druck.pop("grund") == druck["blatt"] == "#ffffff" and druck == {k: HELL[k] for k in druck}


def test_nichts_kleiner_als_die_kleinste_groesse():
    zu_klein = [m for m in re.findall(r"font(?:-size)?:[^;}]*?([\d.]+)px", CSS) if float(m) < 12.5]
    assert zu_klein == []


def test_grenzen_der_bereiche():
    zeilen = re.findall(r"/\* ═════ (.*?) ═════ \*/", CSS)
    offen = [z for z in zeilen if not z.startswith("ENDE ")]
    assert len(offen) == 6 and zeilen == [x for z in offen for x in (z, "ENDE " + z.split(":")[0])]


def test_umbrueche_und_textbreite():
    """Zwei Umbrüche für alle Seiten; nur der Kopf am Handy darf noch enger werden. Fließtext ist höchstens 70ch breit."""
    assert set(re.findall(r"max-width:(\d+)px\)", CSS)) <= {"760", "1180", "389", "359"}
    assert set(re.findall(r"max-width:(\d+)ch", CSS)) <= {"70", "60"}                    # 60: Dateiname in einer Zeile

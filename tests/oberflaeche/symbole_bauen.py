"""Erzeugt die PNG-Symbole der Oberfläche aus oberflaeche/favicon.svg (Startbildschirm, Favicon-Rückfall).

    uv run python tests/oberflaeche/symbole_bauen.py
"""
from pathlib import Path

from playwright.sync_api import sync_playwright

OBERFLAECHE = Path(__file__).resolve().parents[2] / "oberflaeche"


def main():
    svg = (OBERFLAECHE / "favicon.svg").read_text(encoding="utf-8")
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome")
        for groesse in (32, 180, 192, 512):
            # Startbildschirm: volle Fläche ohne runde Ecken (das System rundet selbst), Favicon mit Ecken
            inhalt = svg if groesse == 32 else svg.replace('rx="14"', 'rx="0"')
            pg = b.new_page(viewport={"width": groesse, "height": groesse})
            pg.set_content(f'<html><body style="margin:0;background:transparent">{inhalt.replace("<svg ", f"<svg width={groesse} height={groesse} ")}</body></html>')
            pg.screenshot(path=str(OBERFLAECHE / f"symbol-{groesse}.png"), omit_background=True)
            pg.close()
        b.close()


if __name__ == "__main__":
    main()

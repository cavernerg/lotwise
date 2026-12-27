"""Der Browser aller Oberflächentests, an einer Stelle: Lotwise ist deutsch, also läuft auch Chrome auf Deutsch, gleich, welche Sprache
der Rechner hat. Davon hängt etwa ab, ob ein Datumsfeld zuerst den Tag oder den Monat erwartet.

    LOTWISE_BROWSERSPRACHE=en-US uv run pytest tests/oberflaeche -m "not messung"

fährt dieselben Tests wie jemand, dessen Browser Englisch spricht: Zahlen und Tage müssen dieselben sein."""
import os

from tests import ersatzschrift

SPRACHE = os.environ.get("LOTWISE_BROWSERSPRACHE") or "de-DE"        # beim Laden gelesen: manche Tests leeren die LOTWISE_-Umgebung


def starten(p, **werte):
    """Windows und macOS lesen den Schalter, Linux die Variable LANGUAGE."""
    return ersatzschrift.einhaengen(p.chromium.launch(args=[f"--lang={SPRACHE}"], env={**os.environ, "LANGUAGE": SPRACHE.replace("-", "_")}, **werte))

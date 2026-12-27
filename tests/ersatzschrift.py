"""Oberflächentests mit einer anderen Schrift, ohne sie zu installieren: So zeigt sich hier, was bei Lesern ohne die Schriften von Windows
anders umbricht oder sich überdeckt.

    LOTWISE_SCHRIFT=/pfad/DejaVuSans.ttf uv run pytest tests/oberflaeche -m "not messung"

Liegt daneben die fette Schrift (DejaVuSans-Bold.ttf, LiberationSans-Bold.ttf zu LiberationSans-Regular.ttf), gilt sie für alles Fette.
Ohne die Variable ändert sich nichts. Die Dateien selbst gehören nicht ins Repo."""
import base64
import os
import re
from pathlib import Path

FAMILIE = re.compile(r"(--[zt]):[^;]+;")


def _stil(pfad):
    p = Path(pfad)
    fett = p.with_name(p.stem.removesuffix("-Regular") + "-Bold" + p.suffix)
    regeln = [(p, "400" if fett.is_file() else "100 900")] + [(fett, "500 900")] * fett.is_file()
    return "".join(f'@font-face{{font-family:Ersatz;font-weight:{w};font-display:block;src:url(data:font/ttf;base64,{base64.b64encode(d.read_bytes()).decode()})}}\n'
                   for d, w in regeln)


def einhaengen(browser):
    """Jeder neue Kontext dieses Browsers zeigt Lotwise in der Schrift aus LOTWISE_SCHRIFT."""
    pfad = os.environ.get("LOTWISE_SCHRIFT")
    if not pfad:
        return browser
    stil, neu = _stil(pfad), browser.new_context

    def css(route):
        antwort = route.fetch()
        route.fulfill(response=antwort, body=stil + FAMILIE.sub(r"\1:Ersatz,sans-serif;", antwort.text()))

    def kontext(**werte):
        ctx = neu(**{"bypass_csp": True, **werte})             # die Regeln der App lassen eine eingebettete Schrift zu Recht nicht zu
        ctx.route(re.compile(r"/(app|anmeldung/anmeldung)\.css(\?|$)"), css)
        return ctx
    browser.new_context = kontext
    return browser

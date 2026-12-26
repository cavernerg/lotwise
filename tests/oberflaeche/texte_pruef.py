"""Beschriftung der Proben wie in oberflaeche/js/texte.js (T.pruef.probe), für die Tests."""
import re
from pathlib import Path

_TEXTE = (Path(__file__).resolve().parents[2] / "oberflaeche" / "js" / "texte.js").read_text(encoding="utf-8")


def probe_text(name):
    block = re.search(r"probe: \{(.*?)\},", _TEXTE).group(1)
    m = re.search(rf"\b{name}: '([^']*)'", block)
    return m.group(1) if m else name

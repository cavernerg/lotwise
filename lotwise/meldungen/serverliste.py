"""Liste der erlaubten eigenen Server, die Verwalter in der App pflegen: <LOTWISE_PFAD>/meldungen-server.json.

Geschrieben wird nur bei einer Änderung, unter einer Sperre und über eine eigene Zwischendatei; die vorige Fassung bleibt als
meldungen-server.json.vorher daneben. Gelesen wird bei jedem Bedarf neu: eine wiederhergestellte Datei gilt ohne Neustart.
Eine unlesbare Liste ist nicht dasselbe wie eine leere: sie wird nie überschrieben (ListeUnlesbar), erlaubt nichts, und
Sendungen an eigene Server warten (melder.py), bis die Datei wiederhergestellt oder gelöscht ist."""
import json
import logging
import threading
from pathlib import Path

from lotwise.kern.buchen import Fehler
from lotwise.meldungen import dateien

log = logging.getLogger("lotwise.meldungen")
DATEI = "meldungen-server.json"


class ListeUnlesbar(Fehler):
    code, status = "liste_unlesbar", 409


def lesen(datei: Path) -> list[str]:
    """Einträge der Datei; ohne Datei leer. OSError oder ValueError, wenn sie nicht lesbar ist."""
    try:
        d = json.loads(datei.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return []
    liste = d.get("server") if isinstance(d, dict) else None
    if not isinstance(liste, list) or not all(isinstance(x, str) for x in liste):
        raise ValueError("Form")
    return liste


class Serverliste:
    def __init__(self, pfad: Path):
        self.datei = Path(pfad) / DATEI
        self._sperre = threading.Lock()
        self._gemeldet = False                       # der Fehler steht einmal im Log, nicht jede Minute

    def _lesen(self) -> list[str] | None:
        try:
            liste = lesen(self.datei)
        except (OSError, ValueError) as e:
            if not self._gemeldet:
                self._gemeldet = True
                log.error("meldungen serverliste ergebnis=unlesbar klasse=%s", type(e).__name__)
            return None
        self._gemeldet = False
        return liste

    def unlesbar(self) -> bool:
        return self._lesen() is None

    def liste(self) -> list[str]:
        """Die Einträge; unlesbar: keine (eigene Server bleiben gesperrt)."""
        return self._lesen() or []

    def aendern(self, fn):
        """fn(alte Einträge) -> neue Einträge."""
        with self._sperre:
            alt = self._lesen()
            if alt is None:
                raise ListeUnlesbar("Die Liste erlaubter Server ist nicht lesbar und wird nicht überschrieben.")
            neu = list(dict.fromkeys(fn(alt)))
            if neu == alt:
                return
            if self.datei.exists():
                dateien.schreibe_ganz(self.datei.with_name(DATEI + ".vorher"), self.datei.read_bytes())
            dateien.schreibe_ganz(self.datei, json.dumps({"server": neu}, ensure_ascii=False).encode("utf-8"))

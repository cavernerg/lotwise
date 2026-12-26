"""Arbeitsanleitungen für KI-Programme. Eine Quelle, lotwise/ki/skills/<name>/SKILL.md; daraus die Prompts (server.py), die
Skills direkt vom MCP-Server (auslieferung.py), das Werkzeug `anleitung` und je Anleitung ein ZIP zum Hochladen. Nur allgemeine Regeln und erfundene Beispiele, nie Daten eines Nutzers."""
import io
import re
import zipfile
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal

from lotwise.ki.rahmen import F, werkzeug

ORDNER = Path(__file__).with_name("skills")
REIHE = ("grundlagen", "erstimport", "pruefliste", "bankabgleich", "ohne_beleg", "einstand", "kurse", "auswertung")


@dataclass(frozen=True)
class Anleitung:
    name: str               # wie der Ordner
    thema: str              # Eingabe des Werkzeugs und Name des Prompts
    titel: str
    beschreibung: str
    text: str               # ohne Kopf
    datei: bytes


@cache
def alle() -> tuple[Anleitung, ...]:
    aus = []
    for thema in REIHE:
        name = "lotwise-" + thema.replace("_", "-")
        roh = (ORDNER / name / "SKILL.md").read_bytes()
        m = re.fullmatch(r"---\nname: (\S+)\ndescription: ([^\n]+)\n---\n\n(# ([^\n]+)\n.*)", roh.decode("utf-8"), re.S)
        if not m or m[1] != name:
            raise ValueError(f"Kopf der Anleitung {name}")
        aus.append(Anleitung(name, thema, m[4], m[2], m[3], roh))
    return tuple(aus)


def als_zip(name) -> bytes | None:
    """Ein ZIP mit dem Ordner an der Spitze; gleiche Bytes bei gleichem Inhalt."""
    a = next((a for a in alle() if a.name == name), None)
    if a is None:
        return None
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo(f"{name}/SKILL.md"), a.datei)
    return b.getvalue()


@werkzeug("Anleitung", {"thema": F, "text": F}, wiederholbar=True, ohne_daten=True)
def anleitung(ruf, thema: Literal[REIHE] = "grundlagen"):
    """Arbeitsanleitung zu einem Thema (guide, how-to); lies zuerst `grundlagen`, dann die zur Aufgabe passende, bevor du etwas änderst.
    erstimport: Belege hochladen und das Depot füllen. pruefliste: offene Fragen, mit den Werten je Antwort. bankabgleich: Bestand weicht von
    der Bank ab. ohne_beleg: Vorgänge von Hand oder als CSV. einstand: fehlender Kaufpreis. kurse: fehlende oder falsche Kurse.
    auswertung: das Depot erklären."""
    return {"thema": thema, "text": next(a.text for a in alle() if a.thema == thema)}

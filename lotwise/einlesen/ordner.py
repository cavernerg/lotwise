"""Eingangsordner: Dateien, die 60 s unverändert liegen, laufen wie ein Upload durch die Annahme.
Danach liegt die Datei unter belege/ (nach SHA-256) und wird aus dem Eingang entfernt; abgewiesene Dateien wandern nach
eingang/abgewiesen/, damit sie nicht jede Minute wiederkommen. Der Zeitplan ruft `lauf` je Nutzer jede Minute unter
dessen Schreibsperre auf. Höchstens 100 Dateien und zusammen BYTES_JE_LAUF je Lauf (sie liegen alle im Speicher), der Rest im
nächsten; von einer zu großen Datei wird nur so viel gelesen, dass die Annahme sie abweist."""
import contextlib
import os
import time
from pathlib import Path

from lotwise.einlesen import annahme

RUHE_S = 60
JE_LAUF = 100
BYTES_JE_LAUF = 50 * 2**20
ABGEWIESEN = "abgewiesen"


def lauf(con, eingang, belege, *, lesen=None, jetzt=time.time, sperre=None) -> dict | None:
    """Lesen und Prüfen der Dateien (Kindprozesse) außerhalb der Schreibsperre; nur das Übernehmen läuft unter `sperre`
    (Schreibsperre des Kontos). Eine Datei, die sich nicht lesen lässt, bleibt bis zum nächsten Lauf liegen."""
    eingang = Path(eingang)
    if not eingang.is_dir():
        return None
    reif = sorted(p for p in eingang.iterdir() if p.is_file() and not p.name.startswith(".") and jetzt() - p.stat().st_mtime >= RUHE_S)
    dateien, summe = [], 0
    for p in reif[:JE_LAUF]:
        try:
            groesse = min(p.stat().st_size, annahme.MAX_BYTES + 1)
            if dateien and summe + groesse > BYTES_JE_LAUF:
                break
            with p.open("rb") as f:
                dateien.append((p, f.read(annahme.MAX_BYTES + 1)))
        except OSError:
            continue
        summe += groesse
    if not dateien:
        return None
    reif = [p for p, _ in dateien]
    paare = [(p.name, d) for p, d in dateien]
    vorlagen = annahme.vorlesen(paare, lesen, annahme.bekannt(con, paare))
    with sperre or contextlib.nullcontext():
        r = annahme.uebernehmen(con, vorlagen, belege, quelle="ordner")
    for p, z in zip(reif, r["dateien"]):
        if z["ergebnis"] == "abgewiesen":
            ziel = eingang / ABGEWIESEN
            ziel.mkdir(exist_ok=True)
            os.replace(p, ziel / f"{time.time_ns()}-{p.name}")
        else:
            p.unlink(missing_ok=True)
    return r

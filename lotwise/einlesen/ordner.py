"""Eingangsordner: Dateien, die 60 s unverändert liegen, laufen wie ein Upload durch die Annahme.
Danach liegt die Datei unter belege/ (nach SHA-256) und wird aus dem Eingang entfernt; abgewiesene Dateien wandern nach
eingang/abgewiesen/, damit sie nicht jede Minute wiederkommen; GET /api/status nennt ihre Zahl (`abgewiesen`). Fehlte dem Leser nur gerade
Zeit oder Speicher, bleibt die Datei liegen und kommt erst nach dem dritten Versuch dorthin. Der Zeitplan ruft `lauf` je Nutzer jede Minute unter
dessen Schreibsperre auf. Höchstens 100 Dateien und zusammen BYTES_JE_LAUF je Lauf, der Rest im nächsten: So kommt jedes Konto an die Reihe.
Im Speicher liegt dabei höchstens eine Datei, und auf einen Leseplatz wartet der Lauf ohne sie; von einer zu großen Datei wird nur so viel
gelesen, dass die Annahme sie abweist. Ändert oder entfernt jemand eine Datei, während der Lauf sie verarbeitet, wird nichts von ihr
gespeichert, gelöscht oder verschoben; der nächste Lauf nimmt sie neu."""
import contextlib
import os
import time
from pathlib import Path

from lotwise.einlesen import annahme

RUHE_S = 60
JE_LAUF = 100
BYTES_JE_LAUF = 50 * 2**20
ABGEWIESEN = "abgewiesen"
VERSUCHE = 3                       # so oft wird eine Datei gelesen, die sich nur vorübergehend nicht prüfen lässt


class _Datei:
    """Holt eine Datei des Eingangs, sooft die Annahme sie braucht; annahme.Geaendert, wenn sie nicht mehr dieselbe oder nicht lesbar ist."""

    def __init__(self, pfad):
        self.pfad, self.stand = pfad, self._stand(pfad)
        self.groesse = min(self.stand[1], annahme.MAX_BYTES + 1)

    @staticmethod
    def _stand(pfad):
        s = pfad.stat()
        return s.st_mtime_ns, s.st_size          # keine Inode: Manche Netzlaufwerke vergeben sie jedes Mal neu

    def unveraendert(self) -> bool:
        try:
            return self._stand(self.pfad) == self.stand
        except OSError:
            return False

    def __call__(self) -> bytes:
        try:
            with self.pfad.open("rb") as f:
                daten = f.read(self.groesse)          # nicht mehr: read legt so viel Speicher an, wie es heißt
        except OSError:
            raise annahme.Geaendert from None
        if not self.unveraendert():
            raise annahme.Geaendert
        return daten


def abgewiesen(eingang) -> int:
    """Wie viele Dateien im Unterordner für Abgewiesenes liegen."""
    try:
        with os.scandir(Path(eingang) / ABGEWIESEN) as eintraege:
            return sum(e.is_file() and not e.name.startswith(".") for e in eintraege)
    except OSError:
        return 0


def _noch_einmal(vorlagen, versuche, alle) -> set:
    """Nummern der Vorlagen, die liegen bleiben. alle: Der Lauf hat jede Datei des Ordners gesehen; was fehlt, wird vergessen."""
    offen = {v.sha for v in vorlagen if (v.gelesen or {}).get("voruebergehend")}
    zahl = {sha: versuche.get(sha, 0) + 1 for sha in offen}
    for sha in set(versuche) if alle else {v.sha for v in vorlagen}:
        versuche.pop(sha, None)
    versuche.update({sha: n for sha, n in zahl.items() if n < VERSUCHE})
    return {v.nr for v in vorlagen if v.sha in offen and zahl[v.sha] < VERSUCHE}


def lauf(con, eingang, belege, *, lesen=None, jetzt=time.time, sperre=None, versuche=None) -> dict | None:
    """Lesen und Prüfen der Dateien (Kindprozesse) außerhalb der Schreibsperre; nur das Übernehmen läuft unter `sperre`
    (Schreibsperre des Kontos). Eine Datei, die sich nicht lesen lässt, bleibt bis zum nächsten Lauf liegen.
    versuche: {SHA-256: bisherige Versuche} der wartenden Dateien; wird hier fortgeschrieben, der Aufrufer hebt es auf."""
    eingang, versuche = Path(eingang), {} if versuche is None else versuche
    if not eingang.is_dir():
        return None
    reif = sorted(p for p in eingang.iterdir() if p.is_file() and not p.name.startswith(".") and jetzt() - p.stat().st_mtime >= RUHE_S)
    dateien, summe = [], 0
    for p in reif[:JE_LAUF]:
        try:
            d = _Datei(p)
        except OSError:
            continue
        if dateien and summe + d.groesse > BYTES_JE_LAUF:
            break
        dateien.append(d)
        summe += d.groesse
    if not dateien:
        if not reif:
            versuche.clear()
        return None
    paare = [(d.pfad.name, d) for d in dateien]
    vorlagen = annahme.vorlesen(paare, lesen, annahme.bekannt(con, paare))
    bleibt = _noch_einmal(vorlagen, versuche, alle=len(dateien) == len(reif) and not any(v.geaendert for v in vorlagen))
    vorlagen = [v for v in vorlagen if v.nr not in bleibt and not v.geaendert]
    if not vorlagen:
        return None
    with sperre or contextlib.nullcontext():
        r = annahme.uebernehmen(con, vorlagen, belege, quelle="ordner")
    for v, z in zip(vorlagen, r["dateien"]):
        p = dateien[v.nr].pfad
        if z["ergebnis"] == "offen" or z["ergebnis"] == "abgewiesen" and not v.abgewiesen or not dateien[v.nr].unveraendert():
            continue                       # noch nicht (so) gelesen: bleibt für den nächsten Lauf liegen
        if z["ergebnis"] == "abgewiesen":
            ziel = eingang / ABGEWIESEN
            ziel.mkdir(exist_ok=True)
            os.replace(p, ziel / f"{time.time_ns()}-{p.name}")
        else:
            p.unlink(missing_ok=True)
    return r

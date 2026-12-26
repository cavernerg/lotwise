"""Gesamtprüfung: pytest parallel, danach allein die Tests, die Zeit messen, dann node --test (nur mit JS-Tests). Eine Ergebniszeile.

    uv run python tools/pruefen.py

Zahl der Arbeiter: tests/conftest.py, zum Ändern die Umgebungsvariable PYTEST_XDIST_AUTO_NUM_WORKERS."""
import os
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent


def js_tests_vorhanden(wurzel=WURZEL):
    return any((Path(wurzel) / "tests" / "js").glob("**/*.js"))


def ergebnis(schritte):
    schlecht = [n for n, rc in schritte if rc]
    return (1, "FEHLER: " + ", ".join(schlecht)) if schlecht else (0, "OK: " + ", ".join(n for n, _ in schritte))


def pytest_schritte():
    pytest = [sys.executable, "-m", "pytest", "-q", "-x"]
    return [("pytest", [*pytest, "-m", "not messung", "-n", "auto"]), ("messung", [*pytest, "-m", "messung"])]


def umgebung():
    """Ohne PYTHONDONTWRITEBYTECODE: sonst übersetzt jeder Arbeiter bei jedem Lauf alle Testdateien neu."""
    return {k: w for k, w in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}


def main():
    befehle = pytest_schritte()
    if js_tests_vorhanden():
        befehle.append(("node", ["node", "--test", "tests/js/**/*.test.js"]))
    rc, zeile = ergebnis([(n, subprocess.run(b, cwd=WURZEL, env=umgebung()).returncode) for n, b in befehle])
    print(zeile)
    return rc


if __name__ == "__main__":
    sys.exit(main())

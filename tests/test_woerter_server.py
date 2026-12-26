"""Sätze des Servers, die in der Oberfläche oder in Nachrichten stehen, benutzen dieselben Wörter wie die Oberfläche."""
import ast
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.einlesen import pruefliste

LOTWISE = Path(__file__).resolve().parents[1] / "lotwise"
LESER = {d.name for d in (LOTWISE / "lesen").glob("*.py")}


def _saetze():
    """Alle Zeichenketten im Code außer den Beschreibungen (Docstrings)."""
    for datei in LOTWISE.rglob("*.py"):
        baum = ast.parse(datei.read_text(encoding="utf-8"))
        doku = {id(n.body[0].value) for n in ast.walk(baum) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        for n in ast.walk(baum):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doku:
                yield datei.name, n.lineno, n.value


def test_kaufpreis_statt_einstand():
    assert [(d, z, s) for d, z, s in _saetze() if re.search(r"\b(Einstand|Einstände)\b", s) and d != "pruefliste.py"] == []   # pruefliste.py übersetzt früher gespeicherte


# Hier stehen die Wörter fremder Dateien (Leser der Bankbelege, Portfolio Performance) oder Gründe, nach denen der Code sucht.
ALTE_WOERTER = re.compile(r"Effekteneing|Auslieferung|Einlieferung|Kupon|Vorabpauschale|Thesaurierung|Verbrauchsfolge|Rechenprobe|Prüffall|Prüffälle|Prüfpunkt|"
                          r"Prüfliste|Erträgnisaufstellung|Kundenreporting|Kontozeile|Wertpapierzeile|Umbuchung|Umsatz|Umsätz|Abgleich|Stammpapier|"
                          r"Eingangsordner|Meldeweg")
FREMD = {"export_pp.py": {"Einlieferung", "Auslieferung"}, "datei_pp.py": {"Einlieferung", "Auslieferung", "Umbuchung (Eingang)", "Umbuchung (Ausgang)"},
         "buchen_aus_extrakt.py": {"Rechenprobe"}, "bewegungen.py": {"Umsatz"}}
GRUND = re.compile(r"ignoriert \(Prüfliste\)|(Bankkurs, )?Antwort Prüfliste|^Prüfliste: $")


def test_keine_fachwoerter_der_bank_in_saetzen_des_servers():
    funde = [(p, z, s[:80]) for p, z, s in _saetze() if ALTE_WOERTER.search(GRUND.sub("", s)) and s not in FREMD.get(p, ())
             and p not in LESER and p != "pruefliste.py"]
    assert funde == []


@pytest.mark.parametrize("alt, neu", [
    ("Kontozeile vom 2024-03-01 über 12 EUR ist offen.", "Die Zahlung vom 2024-03-01 über 12 EUR ist offen."),
    ("Kontozeile ohne Depot: zu welcher Buchung gehört sie?", "Zahlung ohne Depot: zu welcher Buchung gehört sie?"),
    ("Rechenprobe des Belegs stimmt nicht.", "Die Summe im PDF passt nicht."),
    ("Erlös offen: kein Kurs am Tag der Auslieferung.", "Erlös fehlt: kein Kurs am Tag der Abgabe."),
    ("Ein Umsatz fehlt im neu gelesenen Auszug: bitte prüfen.", "Eine Kontobewegung fehlt im neu gelesenen Auszug: bitte prüfen."),
    ("Neu gelesen: ist dieser Umsatz derselbe wie ein schon entschiedener oder ein neuer?", "Neu gelesen: ist diese Kontobewegung dieselbe wie eine schon entschiedene oder eine neue?")])
def test_gespeicherte_texte_uebersetzt(alt, neu):
    assert pruefliste.heutige_woerter(alt) == neu


def test_frueher_gespeicherte_fragen_sprechen_die_heutigen_woerter(tmp_path):
    """Der gespeicherte Text bleibt unverändert; nur die Ausgabe spricht die heutigen Wörter."""
    env = ms.umgebung(tmp_path, basis_url="https://depot.muster.test")
    alt = "Einstand offen: kein Kurs am Eingangstag."
    con = db.oeffnen(ms.datenbank(env))
    assert con.execute("UPDATE pruefpunkt SET text = ? WHERE art = 'einstand_offen'", (alt,)).rowcount == 1
    with TestClient(ms.app(env), base_url="https://depot.muster.test", headers=ms.kopfzeilen(env)) as c:
        texte = [p["text"] for p in c.get("/api/pruefliste").json()["pruefpunkte"] if p["art"] == "einstand_offen"]
    assert texte == ["Kaufpreis fehlt: kein Kurs am Eingangstag."]
    assert con.execute("SELECT text FROM pruefpunkt WHERE art = 'einstand_offen'").fetchone()[0] == alt
    con.close()

"""Gemeinsame Bausteine statt Nachbauten: was es unter oberflaeche/js/ui/ einmal gibt, baut keine Ansicht noch einmal von Hand
(docs/gestaltung.md, Abschnitt 8). Jeder Eintrag nennt, was im Quelltext nur an den genannten Stellen stehen darf."""
import re
from pathlib import Path

import pytest

JS = Path(__file__).parents[2] / "oberflaeche" / "js"
NUR_IN = {
    # Baustein: (Muster, Dateien, in denen es stehen darf)
    # aktionen.js und dialogschutz.js: die Rückfragen haben ihre eigene Vorlage; rahmen.js: die Bänder oben auf der Seite
    "Hinweis im Inhalt": (r"class: *['\"`](?:[\w-]+ )*hinweis[ '\"`]|pa-hinweis|ohne-empfaenger", {"ui/bausteine.js", "ui/rahmen.js", "ui/dialogschutz.js", "ansichten/aktionen.js"}),
    "Etwas fehlt": (r"class: *'fehlt[ ']", {"ui/bausteine.js"}),
    "Auswahl mit Erklärsatz": (r"class: *'option(?:en)?'(?! frage)|stufe-wahl|role: *'radiogroup'", {"ui/felder.js"}),
    "Haken, der sofort gilt": (r"type: *'checkbox'.*onchange: *async", {"ui/schalter.js"}),
    "Weg zum Beleg": (r"/api/dokumente/\$\{[^}]+\}/datei", {"ui/beleg.js"}),
    "Belege hochladen": (r"type: *'file'[^}]*(?:accept: *DATEITYPEN|webkitdirectory|multiple)|\$\('(?:datei|ordner|leOrdner)'\)\.click|-ablage\b", {"ui/ablage.js"}),
    "Suche über einer Liste": (r"type: *'search'(?![^}]*combobox)", {"ui/leiste.js"}),
    "Schildchen": (r"class: *'chips?'", {"ui/leiste.js"}),
    "Kachel": (r"class: *[^,}]*['\"` ](?:kachel|k-kopf|k-inhalt|k-reihe)\b", {"ui/bausteine.js"}),
    # Aufklapper einer Seite merken sich ihren Zustand; Fenster werden nicht neu gezeichnet und bauen ihre selbst, rahmen.js die Bänder über der Seite
    "Aufklapper": (r"el\('details'(?!.*(?:mehrMerkmale|dienstHilfe|\.genauer))", {"ui/bausteine.js", "ui/rahmen.js", "ansichten/aktionen.js", "ansichten/eingabe.js", "ansichten/kontobuchung.js", "ansichten/sicher.js"}),
    "Schließen während des Laufs": (r"\.schliessenJa|\.weiterlaufen", {"ui/sammel.js"}),
}


@pytest.mark.parametrize("baustein", list(NUR_IN))
def test_nur_der_baustein_baut_es(baustein):
    muster, erlaubt = NUR_IN[baustein]
    wo = [f"{n}:{i} {z.strip()[:120]}" for f in sorted(JS.rglob("*.js")) if (n := f.relative_to(JS).as_posix()) != "texte.js" and n not in erlaubt
          for i, z in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if re.search(muster, z)]
    assert wo == [], "\n".join(wo)

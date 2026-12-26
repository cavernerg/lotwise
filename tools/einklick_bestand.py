"""Bestandsaufnahme fraglicher Buchungen: Wie viele vorhandene Buchungen gleichen einem Vorschlag, den Lotwise nie mit einem
Klick anbietet? Nur Anzahlen, nie Beträge, Namen, Kennungen oder Texte; geändert wird nichts.

    uv run python tools/einklick_bestand.py <depot.sqlite>

Öffnet die Datei nur lesend (mode=ro) und gibt JSON aus. Gezählt werden wirksame, nicht stornierte Buchungen je Muster:
  kauf_doppelt             zweite Buchung zu einer Kontozeile, deren Belegnummer schon gebucht ist, mit abweichendem Betrag
  kaufpreis_als_steuer     Belastung als Steuer zu einer Kapitalmaßnahme gebucht, die nach Stück oder Höhe ein Kaufpreis sein kann
  anrecht_fremdes_papier   Vorgang eines Anrechts an einem Papier, dessen Name nur im ersten Wort übereinstimmt
                           (`zuordnungen`: gespeicherte Zuordnungen Anrecht → Papier mit demselben Merkmal)
  fremdwaehrung_als_euro   Zahl einer Kontozeile in fremder Währung unverändert als Euro gebucht
  gutschrift_ohne_art      Kapitalrückzahlung aus einer Gutschrift, deren Art der Leser nicht erkannt hat
Ein Treffer ist ein Verdacht, kein Beweis: die Buchung kann richtig sein.

Je Muster dazu die Herkunft: `ueber_antwort` = zur Zeile oder Kennung gibt es eine vom Nutzer beantwortete Frage der Prüfliste.
Ob einzeln oder über den Sammelweg beantwortet, speichert die App nur an Korrekturen (`sammelweg_belegt`). `sammelweg_vermutet`
zählt deshalb zusätzlich Antworten, zu denen eine andere Antwort höchstens eine Sekunde entfernt liegt.

`fragen` = Fragen, die die Neuprüfung dazu in der Prüfliste stellt (oder gestellt hat und die noch offen sind): je Buchung eine, bei
Anrechten je Zuordnung eine; ohne Buchungen, die der Nutzer selbst bearbeitet oder schon bestätigt hat. Die Erkennung steht in
lotwise/einlesen/fragliche.py, Werkzeug und Neuprüfung benutzen dieselbe."""
import datetime as dt
import json
import sqlite3
import sys
from bisect import bisect_left
from collections import Counter
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
if str(WURZEL) not in sys.path:
    sys.path.insert(0, str(WURZEL))

from lotwise.einlesen import fragliche, sammelweg  # noqa: E402


def bestand(pfad) -> dict:
    con = sqlite3.connect(f"{Path(pfad).resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return _bestand(con)
    finally:
        con.close()


def _antworten(con):
    """Vom Nutzer beantwortete Fragen: {(Dokument, Position)}, {Kennung} je mit der Zeit der Antwort."""
    zeilen, kennungen = {}, {}
    for dok, position, schluessel, erledigt in con.execute("""SELECT dokument_id, json_extract(daten, '$.position'), schluessel, erledigt
            FROM pruefpunkt WHERE status <> 'offen' AND coalesce(loesung, '') NOT IN ('', 'von selbst', 'Dokument gelöscht')"""):
        zeilen[dok, position or 1] = erledigt
        if schluessel.startswith("unbekanntes_papier:"):
            kennungen[schluessel.split(":", 1)[1]] = erledigt
    return zeilen, kennungen


def _bestand(con) -> dict:
    zeilen, kennungen = _antworten(con)
    zeiten = sorted(dt.datetime.fromisoformat(t).timestamp() for t in zeilen.values() if t)
    gesammelt = {r[0] for r in con.execute("SELECT DISTINCT buchung_id FROM korrektur WHERE grund = ? AND buchung_id IS NOT NULL", (sammelweg.GRUND,))}
    erkannt = fragliche.erkennen(con)
    # {Muster: {Buchung: Zeit der Antwort oder None}}
    treffer = {m: {bid: zeilen.get(t["zeile"]) or next((kennungen[k] for k in t["kennungen"] if k in kennungen), None) for bid, t in x.items()}
               for m, x in erkannt["treffer"].items()}

    def schnell(zeit):
        """Liegt eine andere Antwort höchstens eine Sekunde entfernt?"""
        if not zeit:
            return False
        t = dt.datetime.fromisoformat(zeit).timestamp()
        i = bisect_left(zeiten, t - 1)
        return i + 1 < len(zeiten) and zeiten[i + 1] <= t + 1

    aus = {k: {"buchungen": len(x), "ueber_antwort": sum(z is not None for z in x.values()), "sammelweg_belegt": sum(b in gesammelt for b in x),
               "sammelweg_vermutet": sum(b in gesammelt or schnell(z) for b, z in x.items())} for k, x in treffer.items()}
    aus["anrecht_fremdes_papier"]["zuordnungen"] = len(erkannt["zuordnungen"])
    offen = Counter(f["muster"] for f in fragliche.fragen(con, erkannt))
    return {"buchungen_gesamt": con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1").fetchone()[0], "antworten_gesamt": len(zeilen),
            "muster": aus, "fragen": {m: offen[m] for m in fragliche.FRAGEN}}


def main(argv) -> int:
    if len(argv) != 1 or not Path(argv[0]).is_file():
        print("Aufruf: uv run python tools/einklick_bestand.py <depot.sqlite>", file=sys.stderr)
        return 2
    print(json.dumps(bestand(argv[0]), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

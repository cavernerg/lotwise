"""Probe der Meldungen an einer Kopie eines Kontos, ohne Versand: Regeln je Art anlegen, die Uhr über einige Tage vorstellen,
auswerten, bündeln, „senden“ (trocken). Ausgabe nur Anzahlen je Regelart, Zustand und Sendungszustand, nie Inhalte.

    uv run python tools/meldungen_probe.py --pfad <Kopie von LOTWISE_PFAD> --konto <id> [--tage 3]

Gedacht für einen Wegwerf-Container mit `--network none` und einer KOPIE der Daten (ohne Schlüsseldatei): es wird nichts
aufgelöst, nichts entschlüsselt, nichts gesendet; die Meldewege der Probe tragen einen Geheimtext mit einem Wegwerf-Schlüssel.
Schreibt nur in meldungen.sqlite der Kopie."""
import argparse
import os
import sys
import time
from collections import Counter
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
if str(WURZEL) not in sys.path:
    sys.path.insert(0, str(WURZEL))


class Uhr:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def probe(pfad, konto, tage=3, ausgabe=None, start=None):
    """Gibt {"regeln": Counter((art, zustand)), "anlaesse": Counter((art, zustand)), "sendungen": Counter(zustand)}."""
    import threading
    import types
    from lotwise import db
    from lotwise.kern import buchen
    from lotwise.kern.ableitung import ableiten
    from lotwise.meldungen import db as mdb, geheim, melder
    from lotwise.web.app import Konfiguration
    from lotwise.web.schutz import Nutzer
    pfad = Path(pfad)
    n = Nutzer(str(konto), "probe", False, pfad / "nutzer" / str(konto))
    if not (n.ordner / "depot.sqlite").is_file():
        raise SystemExit("Konto nicht gefunden (nutzer/<id>/depot.sqlite).")
    konfig = Konfiguration.aus_umgebung({"LOTWISE_PFAD": str(pfad), "LOTWISE_BASIS_URL": "http://127.0.0.1:8000",
                                         "LOTWISE_ZEITZONE": os.environ.get("LOTWISE_ZEITZONE", "Europe/Berlin")})
    # ohne Web-App und ohne Kontenverwaltung: nur was Melder und oeffne brauchen
    app = types.SimpleNamespace(state=types.SimpleNamespace(konfig=konfig, sperren={}, sperren_sperre=threading.Lock(), geoeffnet=set(),
                                                            nicht_geoeffnet={}, stoerungen={}))
    uhr = Uhr(start or time.time())
    m = melder.Melder(app, env={"LOTWISE_MELDUNGEN_TROCKEN": "1"}, jetzt=uhr, nutzer_liste=lambda: [n], gesperrt=lambda: set(),
                      aufloesen=None)
    con = mdb.oeffnen(n)
    wegwerf = os.urandom(32)

    def weg(c):
        for stufe in ("betraege", "prozente", "hinweis"):
            wid = c.execute("INSERT INTO meldeweg(name, dienst, anzeige, stufe, angelegt) VALUES (?, 'ntfy', 'Probe', ?, ?)",
                            (f"Probe {stufe}", stufe, m.jetzt_text())).lastrowid
            c.execute("UPDATE meldeweg SET adresse = ? WHERE id = ?",
                      (geheim.verschluesseln(wegwerf, "ntfys://probe", geheim.kennung(n.id, wid)), wid))
    mdb.schreibe(con, weg)
    con.close()
    dcon = db.oeffnen(n.ordner / "depot.sqlite")
    papiere = sorted({t["isin"] for t in ableiten(dcon, buchen.kein_kurs).tranchen if t["rest"] > 0})
    dcon.close()
    for art, a in melder.AUSLOESER.items():
        if "alle" in a.ziele:
            m.regel_anlegen(n, art)
        else:                                    # Kursregeln: je gehaltenem Papier eine, mit den Vorgaben
            for isin in papiere:
                try:
                    m.regel_anlegen(n, art, ziel="papier", ziel_id=isin)
                except buchen.Ungueltig:         # ohne Kurs gibt es keine Marke als Vorgabe
                    continue
    for _ in range(tage):
        m.anstossen("kurse")
        m.lauf()
        m.termine()
        for _ in range(12):                      # eine Stunde in Schritten von fünf Minuten
            uhr.t += 300
            m.senden_lauf()
        uhr.t += 86400 - 3600
    con = mdb.oeffnen(n)
    try:
        aus = {"regeln": Counter(tuple(r) for r in con.execute("SELECT art, zustand FROM regel")),
               "anlaesse": Counter(tuple(r) for r in con.execute("SELECT art, zustand FROM ausgang")),
               "sendungen": Counter(r[0] for r in con.execute("SELECT zustand FROM sendung"))}
    finally:
        con.close()
    for titel, zaehler in aus.items():
        print(titel + ":", file=ausgabe)
        for schluessel, anzahl in sorted(zaehler.items()):
            print("  " + " / ".join(schluessel if isinstance(schluessel, tuple) else (schluessel,)) + f": {anzahl}", file=ausgabe)
    return aus


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--pfad", required=True, help="Kopie von LOTWISE_PFAD")
    a.add_argument("--konto", required=True, help="Nummer des Kontos (Ordner unter nutzer/)")
    a.add_argument("--tage", type=int, default=3)
    args = a.parse_args(argv)
    probe(args.pfad, args.konto, args.tage)
    return 0


if __name__ == "__main__":
    sys.exit(main())

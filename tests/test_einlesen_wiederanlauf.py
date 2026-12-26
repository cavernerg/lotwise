"""Wiederanlauf: bricht der Prozess mitten im Weiterlaufen wartender Belege ab, gelten die übrigen weiter als
wartend (keine Lücken-Fragen), und der nächste Lauf (Zeitplan-Aufgabe wartende, beim Start und jede Minute) bucht sie fertig.
Echter Prozessabbruch: der Kindprozess beendet sich selbst über seine Prozessnummer."""
import subprocess
import sys
import textwrap

from lotwise import db
from lotwise.einlesen import annahme, offen
from tests import test_einlesen_muster as m

KIND = textwrap.dedent('''
    import contextlib, os, signal, sys
    sys.path.insert(0, sys.argv[2])
    from pathlib import Path
    from lotwise.einlesen import annahme, antworten
    from tests import test_einlesen_muster as m
    con = m.leer(Path(sys.argv[1]))
    annahme.einreichen(con, [(f"{i}.pdf", m.datei(m.abrechnung(isin="ZZ00ABBR0009", name=None, stueck="1", beleg=str(7000 + i))))
                             for i in range(120)], Path(sys.argv[1]).parent / "b", lesen=m.lesen)
    p = con.execute("SELECT id FROM pruefpunkt WHERE art = 'unbekanntes_papier'").fetchone()[0]
    n = []

    @contextlib.contextmanager
    def sperre():
        n.append(1)
        if len(n) == 4:                       # nach dem ersten Abschnitt: harter Abbruch
            os.kill(os.getpid(), signal.SIGTERM)
        yield
    antworten.antworten(con, p, "anlegen", {"papier": {"name": "Neu"}},
                        danach=lambda: annahme.wartende(con, abschnitt=50, sperre=sperre))
    print("nicht abgebrochen")
''')


def test_abbruch_mitten_im_weiterlaufen(tmp_path):
    skript = tmp_path / "kind.py"
    skript.write_text(KIND, encoding="utf-8")
    pfad = tmp_path / "x.sqlite"
    r = subprocess.run([sys.executable, str(skript), str(pfad), str(__import__("pathlib").Path(__file__).parents[1])],
                       capture_output=True, text=True, timeout=300)
    assert "nicht abgebrochen" not in r.stdout and r.returncode != 0, r.stderr[-500:]
    con = db.oeffnen(pfad)
    gebucht = con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1").fetchone()[0]
    assert 0 < gebucht < 120 and db.einstellung(con, "wartende_bis")
    assert 0 < annahme.wartend(con) <= 120 - gebucht + annahme.ABSCHNITT        # für GET /api/status belege.wartend
    db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))          # Vollprüfung nach dem Neustart
    assert offen.offene_vorgaenge(con) == [] and not con.execute("SELECT 1 FROM pruefpunkt WHERE unterart = 'luecke'").fetchone()
    annahme.wartende(con, abschnitt=annahme.ABSCHNITT)                  # was die Zeitplan-Aufgabe wartende tut
    assert con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1").fetchone()[0] == 120
    assert db.einstellung(con, "wartende_bis") is None and offen.offene_vorgaenge(con) == [] and annahme.wartend(con) == 0
    con.close()

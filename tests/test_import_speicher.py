"""Speicher und Dauer beim Gesamtexport: der Container hat 512 MiB; Export und Einspielen eines großen
Bestands (5.500 Buchungen, 160 Papiere mit je 2.500 Kurstagen, 4.800 Belege mit Extrakt) brauchen höchstens 200 MiB zusätzlich.
Gemessen in einem eigenen Prozess (Spitze des Arbeitsspeichers), erfundene Daten."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent


def spitze_mib() -> float:
    if sys.platform == "win32":
        import ctypes
        import ctypes.wintypes as w

        class Zaehler(ctypes.Structure):
            _fields_ = [("cb", w.DWORD), ("f", w.DWORD)] + [(n, ctypes.c_size_t) for n in "spitze ws a b c d pf ppf".split()]
        z = Zaehler()
        z.cb = ctypes.sizeof(Zaehler)
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = w.HANDLE
        f = ctypes.windll.psapi.GetProcessMemoryInfo
        f.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
        f(k.GetCurrentProcess(), ctypes.byref(z), z.cb)
        return z.spitze / 2**20
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def bestand(pfad):
    """Erfundener großer Bestand direkt per SQL."""
    from tests.muster import depot as m
    con = m.leere_db(pfad)
    con.execute("BEGIN")
    con.executemany("INSERT INTO papier(id, isin, name, kursquelle) VALUES (?, ?, ?, 'hand')",
                    [(i, f"ZZ00SP{i:04d}01", f"Speicher {i}") for i in range(1, 161)])
    import datetime as dt
    tage = [(dt.date(2010, 1, 1) + dt.timedelta(i)).isoformat() for i in range(2500)]
    for p in range(1, 161):
        con.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, ?, 'yahoo', ?, 'EUR', 'ok')",
                        [(p, t, 10 + (i % 97) / 7) for i, t in enumerate(tage)])
    daten = json.dumps({"belegart": "wertpapierabrechnung", "text": "x" * 1500, "vorgaenge": [{"isin": "ZZ00SP000101"}]})
    for d in range(1, 4801):
        con.execute("INSERT INTO dokument(id, sha256, dateiname, pfad, quelle, zustand) VALUES (?, ?, ?, ?, 'upload', 'gebucht')",
                    (d, f"{d:064x}", f"beleg-{d}.pdf", f"{d:064x}"[:2] + f"/{d:064x}.pdf"))
        con.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?, 'muster', '1', ?)", (d, daten))
    con.executemany("""INSERT INTO buchung(depot_id, papier_id, art, datum, stueck_e6, brutto_ct, netto_ct, einstand_quelle, herkunft,
                       quelle) VALUES ('eigen', ?, 'kauf', ?, 1000000, 1000, 1000, 'abrechnung', 'kauf', 'import')""",
                    [(1 + i % 160, tage[i % 2500]) for i in range(5500)])
    con.execute("COMMIT")
    con.close()


def messen(quelle, ziel, datei):
    """Im eigenen Prozess: Export in eine Datei, dann Einspielen in eine leere Datenbank. Gibt Messwerte als JSON aus."""
    import time
    from lotwise import db
    from lotwise.ausgabe import export_gesamt
    from lotwise.einlesen import datei_gesamt
    basis = spitze_mib()
    t = time.monotonic()
    con = db.oeffnen(quelle)
    with open(datei, "wb") as f:
        for stueck in export_gesamt.strom(con):
            f.write(stueck)
    con.close()
    export_s, export_mib = time.monotonic() - t, spitze_mib() - basis
    ziel_con = db.oeffnen(ziel)
    t = time.monotonic()
    with open(datei, "rb") as f:
        r = datei_gesamt.einspielen(ziel_con, f)
    print(json.dumps({"export_s": export_s, "export_mib": export_mib, "import_s": time.monotonic() - t, "mib": spitze_mib() - basis,
                      "groesse_mib": Path(datei).stat().st_size / 2**20, "kurs": r["tabellen"]["kurs"]}))



def test_gesamtexport_bleibt_unter_200_mib(tmp_path):
    bestand(tmp_path / "quelle.sqlite")
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from tests import test_import_speicher as t; "
                        "t.messen(*sys.argv[2:])", str(WURZEL), str(tmp_path / "quelle.sqlite"), str(tmp_path / "ziel.sqlite"),
                        str(tmp_path / "gesamt.zip")], capture_output=True, text=True, cwd=WURZEL, timeout=900)
    assert r.returncode == 0, r.stderr[-2000:]
    w = json.loads(r.stdout.strip().splitlines()[-1])
    print(w)
    assert w["kurs"] == 400_000 and w["mib"] < 200, w

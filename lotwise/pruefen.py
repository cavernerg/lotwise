"""Wiederherstellungsprobe: `python -m lotwise pruefen --db <datei>`.

Öffnet die Datenbank NUR LESEND und unveränderlich (eine Sicherungskopie oder ein Abzug, nicht die laufende Datei), prüft Integrität und Schemastand, leitet die Tranchen neu ab
und gibt aus: Zeilen je Tabelle, Anzahl Tranchen und Hinweise und einen SHA-256 über die Antwort von GET /api/depot ohne das
Feld `version`. Gleiche Daten ergeben denselben Hash; so lässt sich eine Kopie mit dem laufenden Stand vergleichen. Keine Werte.
Rückgabe 0 (ok), 1 (Datei unbrauchbar), 2 (Aufruf falsch)."""
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from lotwise import db
from lotwise.ausgabe import depot_json


def hash_depot(d: dict) -> str:
    d = {k: v for k, v in d.items() if k != "version"}
    return hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def pruefe(datei) -> dict:
    con = sqlite3.connect(f"{Path(datei).resolve().as_uri()}?mode=ro&immutable=1", uri=True)   # keine -wal/-shm, keine Sperren
    con.row_factory = sqlite3.Row
    try:
        if [tuple(r) for r in con.execute("PRAGMA integrity_check")] != [("ok",)]:
            raise sqlite3.DatabaseError("integrity_check")
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version != db.SCHEMA_VERSION:
            raise sqlite3.DatabaseError(f"schema_version {version}")
        con.execute("PRAGMA foreign_keys=ON")
        if con.execute("PRAGMA foreign_key_check").fetchall():
            raise sqlite3.DatabaseError("foreign_key_check")
        tabellen = {r[0]: con.execute(f'SELECT count(*) FROM "{r[0]}"').fetchone()[0] for r in
                    con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()}
        d = depot_json.daten(con, "pruefen")
        return {"schema_version": version, "datenstand": d["datenstand"], "tabellen": tabellen, "tranchen": len(d["tranchen"]),
                "hinweise": len(d["hinweise"]), "hash": hash_depot(d)}
    finally:
        con.close()


def befehl(argv, ausgabe=None) -> int:
    ausgabe = ausgabe or sys.stdout
    if len(argv) != 2 or argv[0] != "--db":
        print("python -m lotwise pruefen --db <datei>", file=ausgabe)
        return 2
    try:
        r = pruefe(argv[1])
    except (sqlite3.Error, OSError) as e:
        print(f"unbrauchbar ({type(e).__name__})", file=ausgabe)
        return 1
    print(f"schema_version {r['schema_version']}\ndatenstand {r['datenstand']}", file=ausgabe)
    for n, z in r["tabellen"].items():
        print(f"{n} {z}", file=ausgabe)
    print(f"tranchen {r['tranchen']}\nhinweise {r['hinweise']}\nhash {r['hash']}", file=ausgabe)
    return 0

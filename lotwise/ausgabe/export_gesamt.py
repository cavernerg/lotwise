"""Gesamtexport: alle Tabellen der Depot-Datenbank, damit eine leere App sich vollständig herstellen lässt.

Form: ein ZIP (`gesamt.zip`), darin
  `lotwise-gesamt.json`  {"format": "lotwise-gesamt", "schema_version": 2, "datenstand": 4724, "folge": "fifo",
                          "tabellen": [{"name": "depot", "zeilen": 1}, ...]}
  `<tabelle>.jsonl`      erste Zeile die Spalten als JSON-Liste, danach je Datenbankzeile eine JSON-Liste der Werte
Tabellen in Schemareihenfolge, Werte so, wie SQLite sie speichert (Cent, Millionstel, Texte, kein BLOB). Ohne die PDF-Dateien (die
liefert das ZIP der Belege) und ohne Konten. Zeilenweise geschrieben und gelesen (einlesen/datei_gesamt.py): der Speicher bleibt klein,
auch bei Hunderttausenden Kurstagen. `strom` liefert Stücke von Bytes aus EINEM Lese-Schnappschuss der übergebenen Verbindung."""
import json
import zipfile

from lotwise import db
from lotwise.ausgabe.export_belege import _Puffer

FORMAT = "lotwise-gesamt"
BETRIEB = ("selbstkontrolle", "wartende_bis", "regeln_fassung", "nachpruefung", "nachpruefung_beginn", "split_pruefstand", "kurs_faktor", "konto_nachbewertung",
           "vergleichsindizes_vorgaben", "kontobewegungen_lauf", "kontobewegungen_gescheitert", "kontobewegungen_nachlesen", "kontobewegungen_lesefehler",
           "einordnung_stand", "kurse_ezb_ab", "kurse_versuche_verkauft", "kurse_neu_holen", "kurs_herkunft", "antworten_zuletzt", "stammdaten_versuche",
           "selbst_melden", "selbst_zugaenge", "wieder_geoeffnet")   # die letzten beiden liest niemand mehr; reine Betriebswerte der Einstellungen: nicht exportiert
FILTER = {"einstellung": f" WHERE schluessel NOT IN ({','.join(repr(b) for b in BETRIEB)})"}
KOPF = "lotwise-gesamt.json"
JE_STUECK = 2000   # Zeilen je Abruf aus der Datenbank


def _json(x) -> bytes:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def tabellen(con) -> list[str]:
    return [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]


def strom(con, je_stueck=JE_STUECK):
    """Der Export als Folge von Bytes. Öffnet einen Lese-Schnappschuss und schließt ihn am Ende (auch bei Abbruch)."""
    eigene = not con.in_transaction
    if eigene:
        con.execute("BEGIN")
    try:
        namen, puffer = tabellen(con), _Puffer()
        kopf = {"format": FORMAT, "schema_version": db.SCHEMA_VERSION, "datenstand": db.datenstand(con),
                "folge": db.einstellung(con, "verbrauchsfolge", "fifo"),
                "tabellen": [{"name": n, "zeilen": con.execute(f'SELECT count(*) FROM "{n}"{FILTER.get(n, "")}').fetchone()[0]}
                             for n in namen]}
        with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            z.writestr(KOPF, _json(kopf))
            yield puffer.leeren()
            for n in namen:
                cur = con.execute(f'SELECT * FROM "{n}"{FILTER.get(n, "")}')
                with z.open(f"{n}.jsonl", "w", force_zip64=True) as f:
                    f.write(_json([d[0] for d in cur.description]) + b"\n")
                    while zeilen := cur.fetchmany(je_stueck):
                        f.write(b"".join(_json(list(r)) + b"\n" for r in zeilen))
                        if len(puffer.teile) > 2**20:
                            yield puffer.leeren()
                yield puffer.leeren()
        yield puffer.leeren()
    finally:
        if eigene:
            con.execute("ROLLBACK")

"""Was Lotwise von selbst getan hat, für alle fünf Arten an einer Stelle: das erste Depot angelegt, ein Konto zugeordnet (selbst_zuordnen.py),
ein Papier angelegt (papier_selbst.py), einen Split gebucht (kurse/splits.py), eine Kontozeile gebucht (selbst.py).

Jedes davon steht an einer erledigten Frage, mit daten.selbst. Hier zählt nur, was noch gilt: Zurückgenommenes ist wieder eine offene
Frage (oder die alte trägt „#“ im Schlüssel), ein zusammengeführtes Papier gibt es nicht mehr, eine durch ihren Beleg ersetzte
Kontozeile hat der Beleg gebucht. Eine Frage, die sich nur erledigt hat, hat kein daten.selbst."""
import json
import secrets

from lotwise import db
from lotwise.kern import buchen
from lotwise.kurse import splits

ARTEN = ("depot", "konto", "papier", "split", "kontozeile")
_UNTERART = {"neues_depot": "depot", "neues_konto": "konto", "split": "split", "konto": "kontozeile"}


MELDEN = "selbst_melden"     # Einstellung {"kennung", "nr", "fragen": [[Nummer, Frage]]}: was außerhalb eines Uploads geschah, für meldungen/melder.py
HOECHSTENS = 5000


def merken(c, frage):
    """Eben hat Lotwise zu dieser Frage etwas von selbst getan. Geschah es nicht beim Hochladen, dessen Ergebnis es nennt, bekommt der Nutzer
    eine Meldung in der App. Die Nummern steigen; an der Kennung erkennt der Melder, dass die Liste neu begonnen hat (eingespielter Export)."""
    if c.upload:
        return
    alt = db.einstellung(c, MELDEN, None) or {"kennung": secrets.token_hex(4), "nr": 0, "fragen": []}
    nr = alt["nr"] + 1
    c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)",
              (MELDEN, json.dumps({**alt, "nr": nr, "fragen": [*alt["fragen"], [nr, frage]][-HOECHSTENS:]})))


def getan(c, p) -> dict | None:
    """Zu einer Frage (Zeile der Tabelle): {"art", "rueckweg", dazu "depot", "papier" oder "buchung"}, sonst None. rueckweg:
    `wieder_oeffnen` (POST /api/pruefliste/wieder_oeffnen, die Frage steht danach wieder da) oder bei Papieren `zusammenfuehren`."""
    if p["status"] != "erledigt" or p["loesung"] not in ("von selbst", splits.SELBST) or "#" in p["schluessel"]:
        return None
    s = json.loads(p["daten"] or "{}").get("selbst")
    art = "papier" if p["art"] == "unbekanntes_papier" else _UNTERART.get(p["unterart"])
    if not isinstance(s, dict) or s.get("ersetzt") or art is None:
        return None
    wert = {"depot": "depot", "konto": "depot", "papier": "papier"}.get(art, "buchung")
    if s.get(wert) is None or art == "papier" and not _eigenes_papier(c, s["papier"]):
        return None
    return {"art": art, wert: s[wert], "rueckweg": "zusammenfuehren" if art == "papier" else "wieder_oeffnen"}


def _eigenes_papier(c, isin) -> bool:
    return c.execute(f"SELECT 1 FROM papier p WHERE isin = ? AND NOT {buchen.AUFGEGANGEN}", (isin,)).fetchone() is not None


def alle(c, seit="") -> dict:
    """{Frage: (Art, Zeitpunkt)} von allem, was seit diesem Zeitpunkt (UTC, wie in der Spalte erledigt) geschah und noch gilt."""
    return {p["id"]: (g["art"], p["erledigt"]) for p in c.execute("""SELECT id, art, unterart, schluessel, status, loesung, daten, erledigt FROM pruefpunkt
        WHERE status = 'erledigt' AND loesung IN ('von selbst', ?) AND erledigt >= ? AND json_extract(daten, '$.selbst') IS NOT NULL
        ORDER BY id""", (splits.SELBST, seit)).fetchall() if (g := getan(c, p))}


def zahlen(arten) -> dict:
    """{Art: Zahl} in fester Reihenfolge; was null ist, fehlt."""
    arten = list(arten)
    return {a: n for a in ARTEN if (n := arten.count(a))}


def stand(c) -> dict:
    return zahlen(a for a, _ in alle(c).values())

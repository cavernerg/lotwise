"""Gibt es eine neuere Version? Einmal am Tag, im täglichen Kurslauf (zeitplan.py), die Tags des Images in der Registry von GitHub.

Zwei anonyme Anfragen an ghcr.io: ein Zugangstoken, das jeder bekommt, dann die Liste der Tags. Rechner und Image stehen fest im Code.
Hinaus geht nichts über diese Installation: kein Konto, keine Kennung, auch nicht die eigene Version.
Die Antworten sind fremder Text. Es zählen nur Tags aus drei Zahlen (1.2.3), und nur diese drei Zahlen werden gemerkt; nichts aus einer
Antwort wird Teil einer Adresse. Darum folgt der Abruf auch dem Verweis auf eine weitere Seite (Link) nicht: Die Registry gibt höchstens
1000 Tags je Seite, je Version kommen etwa zwei dazu.
Gemerkt wird in konten.sqlite, Tabelle einstellung: version_neueste, version_geprueft, version_pruefen ('0' = vom Verwalter abgeschaltet).
LOTWISE_VERSIONSPRUEFUNG=aus schaltet es für den ganzen Server ab und geht dem Schalter vor. Scheitert der Abruf, bleibt der letzte Stand."""
import ipaddress
import json
import logging
import re
import socket
import time
import urllib.request

from lotwise.netz import oeffne

log = logging.getLogger("lotwise.version")
HOST, IMAGE = "ghcr.io", "cavernerg/lotwise"
TOKEN = f"https://{HOST}/token?service={HOST}&scope=repository:{IMAGE}:pull"
TAGS = f"https://{HOST}/v2/{IMAGE}/tags/list?n=1000"
KOPF = {"User-Agent": "Lotwise", "Accept": "application/json"}      # nichts über den Betreiber, keine Version
WARTEN_S, GESAMT_S = 10, 20             # auf das nächste Byte; eine Antwort im Ganzen
MAX_BYTES = 200_000                     # 1000 Tags sind rund 30 KB
_FORM = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{1,8192}")
_aufloesen = socket.getaddrinfo


class Unbrauchbar(Exception):
    pass


def zahlen(text):
    """'1.2.3' → (1, 2, 3); alles andere (latest, 0.2, 1.2.3-rc1, ein v davor) → None."""
    m = _FORM.fullmatch(text) if isinstance(text, str) else None
    return tuple(map(int, m.groups())) if m else None


def neueste(tags):
    """Höchste Version einer Liste von Tags als Text, None ohne eine einzige."""
    beste = max(filter(None, map(zahlen, tags)), default=None)
    return beste and ".".join(map(str, beste))


def _nur_oeffentlich():
    from lotwise.meldungen.bote import _nicht_oeffentlich
    adressen = {a[4][0].split("%")[0] for a in _aufloesen(HOST, 443, 0, socket.SOCK_STREAM)}
    if not adressen or any(_nicht_oeffentlich(ipaddress.ip_address(a)) for a in adressen):
        raise Unbrauchbar("ziel")


def _json(url, kopf, netz):
    _nur_oeffentlich()
    ende = time.monotonic() + GESAMT_S
    with netz(urllib.request.Request(url, headers={**KOPF, **kopf}), timeout=WARTEN_S) as r:
        if r.status != 200 or r.headers.get_content_type() != "application/json":
            raise Unbrauchbar("antwort")
        daten = b""
        while stueck := r.read1(65536):
            daten += stueck
            if len(daten) > MAX_BYTES or time.monotonic() > ende:
                raise Unbrauchbar("zu gross oder zu langsam")
    d = json.loads(daten)
    if not isinstance(d, dict):
        raise Unbrauchbar("form")
    return d


def abrufen(netz=None) -> str:
    """Neueste veröffentlichte Version; wirft, wenn sie sich nicht sicher lesen lässt."""
    netz = netz or oeffne
    token = _json(TOKEN, {}, netz).get("token")
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise Unbrauchbar("token")
    tags = _json(TAGS, {"Authorization": f"Bearer {token}"}, netz).get("tags")
    v = neueste(tags) if isinstance(tags, list) else None
    if v is None:
        raise Unbrauchbar("keine Version")
    return v


# --- Gemerktes ---

def _werte(konten):
    with konten._con() as con:
        return dict(con.execute("SELECT name, wert FROM einstellung WHERE name LIKE 'version@_%' ESCAPE '@'").fetchall())


def _merken(konten, **werte):
    with konten.transaktion() as con:
        con.executemany("INSERT INTO einstellung VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET wert = excluded.wert",
                        [(f"version_{k}", w) for k, w in werte.items()])


def schalten(konten, an: bool):
    _merken(konten, pruefen="1" if an else "0")


def stand(konten, konfig) -> dict:
    """{"an", "fest": von der Variable abgeschaltet, "neu": neuere Version oder None, "geprueft": Zeitstempel oder None}"""
    w = _werte(konten)
    an = konfig.versionspruefung and w.get("version_pruefen") != "0"
    hier, dort = zahlen(konfig.version), zahlen(w.get("version_neueste"))
    neu = w["version_neueste"] if an and hier and dort and dort > hier else None
    return {"an": an, "fest": not konfig.versionspruefung, "neu": neu, "geprueft": float(w["version_geprueft"]) if "version_geprueft" in w else None}


def pruefen(konten, konfig, jetzt: float, holen=abrufen) -> str:
    """Der tägliche Abruf. Darf nie stören: Ein Fehlschlag ist eine Zeile im Log, ohne etwas aus der Antwort."""
    try:
        if not stand(konten, konfig)["an"]:
            return "aus"
        _merken(konten, neueste=holen(), geprueft=str(jetzt))
        return "ok"
    except Exception as e:
        log.warning("versionspruefung fehlgeschlagen klasse=%s", type(e).__name__)
        return "fehler"

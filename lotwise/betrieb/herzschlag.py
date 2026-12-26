"""Herzschlag: alle 5 Minuten ein GET an eine Adresse, die der Betreiber selbst wählt (zum Beispiel ein Push-Monitor
von Uptime Kuma). Eingestellt wird NUR über LOTWISE_HERZSCHLAG_URL_DATEI: eine Datei mit der Adresse (so steht ein geheimes
Token nie in einer Umgebungsvariablen). Ohne Einstellung oder mit unbrauchbarem Inhalt passiert nichts.
An die Adresse werden `status=up|down`, `msg=<Text>` und `ping=` angehängt, vorhandene Parameter bleiben. Der Text enthält nur
feste Wörter, Uhrzeiten und Stunden: nie Beträge, Papiere, Namen. Weiterleitungen folgt der Herzschlag nicht. Die Adresse steht nie im Log, bei Fehlern nur die Klasse.
Gemeldet wird „down“, wenn: letzter Kurslauf älter als 30 h, letzte Sicherung älter als 26 h oder gescheitert, Datenpfad nicht
schreibbar, unter 500 MB frei, Eingangsordner nicht lesbar, ein Depot nicht zu öffnen (auch: Umbau nach einem Update gescheitert)
oder die Neuprüfung eines Kontos nach einem Update gescheitert. Nach dem Start gilt eine Schonfrist (die Läufe stehen erst an)."""
import datetime as dt
import logging
import urllib.parse
import urllib.request
from pathlib import Path

from lotwise.netz import oeffne

log = logging.getLogger("lotwise.herzschlag")
INTERVALL = 300
KURSE_STUNDEN, SICHERUNG_STUNDEN, MIN_FREI = 30, 26, 500 * 2**20
TIMEOUT = 10


def url(env) -> str | None:
    datei = env.get("LOTWISE_HERZSCHLAG_URL_DATEI", "")
    if not datei:
        return None
    try:
        text = Path(datei).read_text(encoding="utf-8").strip()
    except OSError as e:
        log.warning("herzschlag datei nicht lesbar klasse=%s", type(e).__name__)
        return None
    if urllib.parse.urlsplit(text).scheme not in ("http", "https") or not urllib.parse.urlsplit(text).netloc:
        log.warning("herzschlag adresse ungueltig")
        return None
    return text


def _uhr(t):
    return dt.datetime.fromtimestamp(t).strftime("%H:%M")


def bewerten(z: dict, jetzt: float, frei: int) -> tuple[str, str]:
    """z: gestartet, kurse, sicherung (Zeitstempel oder None), sicherung_ok, eingang_ok, schreibbar, stoerungen (Arten aus
    web/stoerungen.py). Gibt (status, Text)."""
    gruende = []
    seit = lambda t: int((jetzt - (t if t is not None else z["gestartet"])) // 3600)   # noqa: E731  ohne Lauf zählt der Start
    if seit(z["kurse"]) > KURSE_STUNDEN:
        gruende.append(f"Kurse fehlen seit {seit(z['kurse'])} h")
    if not z["sicherung_ok"]:
        gruende.append("Sicherung fehlgeschlagen")
    elif seit(z["sicherung"]) > SICHERUNG_STUNDEN:
        gruende.append(f"Sicherung fehlt seit {seit(z['sicherung'])} h")
    if not z["schreibbar"]:
        gruende.append("Datenpfad nicht schreibbar")
    if frei < MIN_FREI:
        gruende.append("Speicher knapp")
    if not z["eingang_ok"]:
        gruende.append("Eingang nicht lesbar")
    if "geschlossen" in z.get("stoerungen", ()):
        gruende.append("Depot nicht zu öffnen")
    if "neupruefung" in z.get("stoerungen", ()):
        gruende.append("Neuprüfung gescheitert")
    if gruende:
        return "down", ", ".join(gruende)
    return "up", f"Kurse {_uhr(z['kurse']) if z['kurse'] else '-'}, Sicherung {_uhr(z['sicherung']) if z['sicherung'] else '-'}"


def senden_wenn_eingestellt(env, status, text, netz=oeffne) -> bool:
    """True, wenn die Gegenstelle mit Erfolg geantwortet hat; ohne Einstellung False und kein Netzverkehr."""
    ziel = url(env)
    if ziel is None:
        return False
    teile = urllib.parse.urlsplit(ziel)
    frage = [(k, v) for k, v in urllib.parse.parse_qsl(teile.query, keep_blank_values=True) if k not in ("status", "msg", "ping")]
    frage += [("status", status), ("msg", text), ("ping", "")]
    voll = urllib.parse.urlunsplit(teile._replace(query=urllib.parse.urlencode(frage)))
    try:
        with netz(urllib.request.Request(voll, headers={"User-Agent": "lotwise"}), timeout=TIMEOUT) as r:
            return 200 <= r.status < 300
    except Exception as e:   # jede Störung beim Melden darf die App nicht stören; ins Log nur die Klasse
        log.warning("herzschlag fehlgeschlagen klasse=%s", type(e).__name__)
        return False

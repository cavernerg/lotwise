"""Eine Prüfung für alles, was von außen kommt, bevor eine Route oder ein KI-Werkzeug es sieht: Halbe Zeichen (allein stehende
Surrogate, in JSON als \\ud800 schreibbar) und Zahlen über 64 Bit fasst keine Datenbank; ungeprüft endeten sie als „Fehler im Server“. Ein Nullzeichen fasst sie, aber
kein Gesamtexport, der sich wieder einspielen lässt."""
import re
from typing import Annotated

from fastapi import Request
from pydantic import BeforeValidator, Field

from lotwise.kern.buchen import Regelverstoss, Ungueltig



def _nur_ziffern(x):
    """Pfad und Abfrage kommen als Text: Nur eine Schreibweise je Zahl, nicht auch „ 1“, „+1“, „01“ oder „1.0“."""
    if isinstance(x, str) and not re.fullmatch(r"0|-?[1-9][0-9]*", x):
        raise ValueError("ganze Zahl erwartet")
    return x


Nummer = Annotated[int, BeforeValidator(_nur_ziffern), Field(ge=-2**53, le=2**53)]        # jede ganze Zahl in Pfad und Abfrage einer Route (tests/test_web_falsche_eingaben.py)
HOECHSTENS = 50_000          # Schlüssel und Werte einer Anfrage; die Prüfung läuft in der Ereignisschleife und hielte sonst alle Konten auf
HALB = re.compile("[\0\ud800-\udfff]")      # und das Nullzeichen


def pruefe(x, zu_gross=Regelverstoss, am_feld="Zahl ist zu groß", hoechstens=None):
    """Fehler, wenn irgendwo in x (Objekte, Listen, Texte, Zahlen) etwas steht, das sich nicht speichern lässt. Eine zu große Zahl verletzt
    die Regel ihres Feldes (422 mit `felder`, wie jede andere zu große Zahl), ein halbes Zeichen macht die Anfrage kaputt (400).
    hoechstens: mehr Schlüssel und Werte als so viele sind ein Fehler, noch bevor sie angesehen oder kopiert werden."""
    offen, gesamt = [(None, x)], 0
    while offen:
        feld, w = offen.pop()
        if hoechstens is not None and isinstance(w, (dict, list, tuple)):
            gesamt += len(w) * (2 if isinstance(w, dict) else 1)
            if gesamt > hoechstens:
                raise Ungueltig("Die Anfrage ist zu groß.")
        if isinstance(w, dict):
            offen += [(None, k) for k in w]
            offen += w.items()
        elif isinstance(w, (list, tuple)):
            offen += [(feld, y) for y in w]
        elif isinstance(w, str) and HALB.search(w):
            raise Ungueltig("Ein Text enthält ein Zeichen, das sich nicht speichern lässt.")
        elif isinstance(w, int) and not -2**63 <= w < 2**63:
            raise zu_gross("Eine Zahl ist zu groß.", {feld: am_feld} if feld else None)


async def anfrage(request: Request):
    """Abhängigkeit der ganzen App: der JSON-Rumpf jeder Route. FastAPI hat ihn schon gelesen, request.json() liest nicht noch einmal."""
    if request.headers.get("content-type", "").lower().startswith("application/json") and await request.body():
        try:
            daten = await request.json()
        except (ValueError, RecursionError):
            return                      # kein JSON: Das meldet FastAPI bei Routen mit Rumpf selbst
        if request.url.path.startswith("/api/meldungen"):
            pruefe(daten, Ungueltig, "ungueltig", HOECHSTENS)               # dort ist jeder Fehler am Feld 400 (api_formate.md, Abschnitt 18)
        else:
            pruefe(daten, hoechstens=HOECHSTENS)

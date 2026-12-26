"""Regelkern ohne Datenbank: Schwelle mit Abstand (Hysterese) und Schlüssel der Anlässe.

Schwellenregeln: „über S“ löst bei Wert >= S aus und setzt erst zurück, wenn der Wert unter S - h fällt; „unter S“
spiegelbildlich. Ein Wechsel nach `ausgeloest` erzeugt genau einen Anlass (marke:<n>, n = Zahl der Auslösungen). Zurücksetzen
meldet nicht. Ereignisregeln haben keinen Zustand `ausgeloest`: jedes Ereignis ist ein eigener Anlass
(<art>:<kennung>:<entstanden>; die Zeit unterscheidet eine wiederverwendete Nummer),
Tagesregeln einen je Tag (tag:<datum>)."""
RICHTUNGEN = ("ueber", "unter")


def schwelle(zustand, wert, s, richtung, abstand):
    """(neuer_zustand, ausloesen, zurueckgesetzt). Nur `scharf` und `ausgeloest` wechseln; ohne Wert bleibt alles."""
    if richtung not in RICHTUNGEN:
        raise ValueError(richtung)
    if wert is None or zustand not in ("scharf", "ausgeloest"):
        return zustand, False, False
    erreicht = wert >= s if richtung == "ueber" else wert <= s
    zurueck = wert < s - abstand if richtung == "ueber" else wert > s + abstand
    if zustand == "scharf" and erreicht:
        return "ausgeloest", True, False
    if zustand == "ausgeloest" and zurueck:
        return "scharf", False, True
    return zustand, False, False


def zustand_der_schwelle(regel) -> str:
    """`scharf` oder `ausgeloest`, von wo aus geprüft wird: während der Pause der gemerkte Zustand; wer ruht, vergisst nicht, dass er
    schon gemeldet hat (merk.schwelle)."""
    z = regel["zustand_vor"] if regel["zustand"] == "pausiert" else regel["zustand"]
    if z == "ruht":
        z = regel["merk"].get("schwelle")
    return z if z in ("scharf", "ausgeloest") else "scharf"


def anlass_marke(nummer) -> str:
    """Schlüssel der n-ten Auslösung einer Schwellenregel."""
    return f"marke:{int(nummer)}"


def anlass_tag(tag) -> str:
    return f"tag:{tag.isoformat()}"


def anlass_kennung(art, kennung, entstanden) -> str:
    """entstanden: Zeit der Zeile in depot.sqlite. Deren Nummern sind ohne AUTOINCREMENT: nach dem Löschen der jüngsten Zeile
    bekommt die nächste dieselbe."""
    return f"{art}:{kennung}:{entstanden}"

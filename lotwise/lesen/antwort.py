"""Die Antwort des Kindprozesses prüfen, bevor der Server mit ihr arbeitet.

Das Kind liest fremde Dateien; deshalb gilt auch seine Antwort als fremde Eingabe. Geprüft wird die Form (welche Felder, welche Typen), nicht,
ob die Werte stimmen: Darüber entscheidet wie immer das Einlesen. Ein neues Feld mit Zahl, Liste oder Unterpunkten gehört hier dazu."""
import json
import re

from . import erkennung, textgewinnung

TIEFE = 8
BELEGARTEN = {typ for typ, _ in erkennung.ANKER} | {"mehrere"}
_TEXT, _WAHR = (str, type(None)), (bool, type(None))
# Der Extrakt (formate.extrakt): immer da
FEST = {"format": int, "leser": str, "leser_version": str, "layout": _TEXT, "textweg": str, "technik": str, "erzeuger": _TEXT, "belegart": _TEXT,
        "depot_kennung": _TEXT, "depot_nummer": _TEXT, "belegdatum": _TEXT, "schluessel": dict, "vorgaenge": list, "bestand": list,
        "konto_umsaetze": list, "proben": list, "fehlend": list, "unbekannte_zeilen": list, "urteil": _TEXT, "gruende": list,
        "unsichtbar": bool, "unsichtbar_bedenklich": _WAHR, "vermerke": list}
# je nach Belegart dazu
DAZU = {"auszug": dict, "summen": list, "jahr": (int, type(None)), "referenz": _TEXT, "veraeusserungen": list, "ertraege": list,
        "abschnitte": list, "jahressummen": list, "mehrere": list, "schreiben": dict}
WORTLISTEN = {"fehlend", "gruende", "vermerke", "mehrere", "teilbelege", "isin", "eur_umgerechnet"}        # Listen aus Text, alle übrigen aus Angaben
# innerhalb der Angaben: was kein Text ist
LISTEN = {"betraege", "steuerangaben", "eur_umgerechnet", "teilausfuehrungen", "teilbelege", "isin"}
ANGABEN = {"quelle", "fundstellen", "teil_summe", "vorschlag"}
ZAHLEN = {"position", "zeile", "seite", "seiten", "haltemonate", "kalenderjahr", "zu_position"}


class Unerwartet(ValueError):
    pass


def _muss(gilt):
    if not gilt:
        raise Unerwartet


def _ganz(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _ist(x, typ):
    """Wie isinstance, aber ein Wahrheitswert ist keine Zahl."""
    typen = typ if isinstance(typ, tuple) else (typ,)
    return isinstance(x, typen) and (not isinstance(x, bool) or bool in typen)


def _liste(name, x, tiefe):
    for y in x:
        _muss(isinstance(y, str if name in WORTLISTEN else dict))
        if isinstance(y, dict):
            _angaben(y, tiefe)


def _angaben(d, tiefe=0):
    _muss(tiefe < TIEFE)
    for k, x in d.items():
        if isinstance(x, dict):
            _muss(k in ANGABEN or _fundstelle(x))
            _angaben(x, tiefe + 1)
        elif isinstance(x, list):
            _muss(k in LISTEN)
            _liste(k, x, tiefe + 1)
        else:
            _muss(isinstance(x, str | bool | None) or _ganz(x) and k in ZAHLEN and abs(x) < 10**6)


def _fundstelle(x):
    return set(x) == {"seite", "zeile"}


def _extrakt(e):
    _muss(isinstance(e, dict) and set(FEST) <= set(e) <= set(FEST) | set(DAZU))
    for k, x in e.items():
        _muss(_ist(x, FEST.get(k) or DAZU[k]))
        if isinstance(x, dict):
            _angaben(x)
        elif isinstance(x, list):
            _liste(k, x, 0)
        elif isinstance(x, int):
            _muss(abs(x) < 10**6)


def _rechteck(k, r):
    return (re.fullmatch(r"\d{1,6}/\d{1,6}", k, re.ASCII) and isinstance(r, list) and len(r) == 4
            and all(isinstance(v, int | float) and not isinstance(v, bool) and abs(v) < 10**6 for v in r))


def pruefen(roh: bytes) -> dict:
    """Die Antwort auf „lesen“ als dict; ValueError, wenn sie nicht genau so aussieht, wie kind._lesen sie baut."""
    try:
        r = json.loads(roh)
        json.dumps(r, ensure_ascii=False).encode()              # halbe Zeichen ließen sich nicht speichern
    except RecursionError:
        raise Unerwartet from None
    _muss(isinstance(r, dict))
    if r.get("zustand") == "abgewiesen":
        _muss(set(r) == {"zustand", "grund"} and r["grund"] in textgewinnung.GRUENDE)
        return r
    _muss(set(r) == {"zustand", "technik", "textweg", "seiten", "rechtecke", "belegart", "extrakt"} and r["zustand"] == "gelesen")
    _muss(r["technik"] in ("A", "B", "C", "unbekannt") and r["textweg"] in ("normal", "tounicode_entfernt"))
    _muss(_ganz(r["seiten"]) and 0 <= r["seiten"] <= textgewinnung.MAX_SEITEN)
    _muss(r["belegart"] is None or isinstance(r["belegart"], str) and r["belegart"] in BELEGARTEN)
    _muss(isinstance(r["rechtecke"], dict) and all(_rechteck(k, x) for k, x in r["rechtecke"].items()))
    if r["extrakt"] is not None:
        _extrakt(r["extrakt"])
    return r

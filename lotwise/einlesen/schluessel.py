"""Ebene 2: fachliche Schlüssel je Belegtyp, Vergleich zweier Fassungen, Reihenfolge innerhalb eines Uploads."""
import hashlib
import json

from lotwise.lesen.leser_kontoauszug import PRIVAT, WERTPAPIER

ERTRAG = ("dividende", "ausschuettung", "kupon", "vorabpauschale", "thesaurierung", "kapitalrueckzahlung")
BESTAND = ("kundenreporting", "jahresdepotauszug")
# Reihenfolge bei gleichem Datum: Abrechnung/Ertrag vor Kontoauszug vor Bestandsbericht
RANG = {"wertpapierabrechnung": 0, **{t: 0 for t in ERTRAG}, "kontoauszug": 1, **{t: 2 for t in BESTAND}}


def umsatz(konto, u) -> str:
    text = hashlib.sha256((u.get("text") or u.get("vorgang") or "").encode()).hexdigest()[:16]
    return f"umsatz:{konto}|{u['buchungstag']}|{u['valuta']}|{u['betrag']}|{text}"


def schluessel(e, c=None) -> list[str]:
    """Schlüssel des Belegs als Ganzes (Umsätze eines Kontoauszugs haben je einen eigenen, siehe umsatz). Die Kontonummer
    eines Auszugs steht darin nur als gesalzener Hash (c: Verbindung für das Salz)."""
    s, art = e.get("schluessel") or {}, e.get("belegart")
    if art == "kontoauszug" and s.get("kontoauszug") and c is not None:
        from lotwise.einlesen import depots
        teile = s["kontoauszug"].split("|")
        return ["kontoauszug:" + "|".join([depots.konto_kennung(c, teile[0])] + teile[1:])]
    if art == "wertpapierabrechnung":
        aus = [f"abr:{s['belegnummer']}"] if s.get("belegnummer") else []
        aus += [f"order:{s['ordernummer']}"] if s.get("ordernummer") else []
        return aus + [f"teil:{t}" for t in s.get("teilbelege") or []]   # Teilbelegnummer = Belegnummer einer Einzelabrechnung
    for name in ("ertrag", "kontoauszug", "bestand", "ankuendigung"):
        if s.get(name):
            return [f"{name}:{s[name]}"]
    return []


def _ohne(d, weg=("quelle", "fundstellen")):
    if isinstance(d, dict):
        return {k: _ohne(v, weg) for k, v in d.items() if k not in weg}
    if isinstance(d, list):
        return [_ohne(x, weg) for x in d]
    return d


def inhalt(e):
    """Was zwei Fassungen desselben Belegs gemeinsam haben müssen: alle gelesenen Werte ohne Fundstellen und Technik. Texte und
    Gegenparteien privater Zeilen zählen nicht: ältere Stände haben sie nicht, und auch die gespeicherten Schlüssel (`eigene_schluessel`)
    müssen nach dem Nachlesen noch passen."""
    werte = {k: e.get(k) for k in ("belegart", "depot_kennung", "depot_nummer", "vorgaenge", "bestand", "auszug", "summen")}
    us = e.get("konto_umsaetze")
    werte["konto_umsaetze"] = us and [{**{k: v for k, v in u.items() if k != "gegenpartei"}, "text": None} if u.get("kategorie") in PRIVAT else u
                                      for u in us]
    return json.dumps(_ohne(werte), sort_keys=True)


def ereignisdatum(e) -> str:
    if not e:
        return ""
    v = (e.get("vorgaenge") or [{}])[0]
    for d in (v.get("datum"), v.get("zahltag"), v.get("ex_tag"), (e.get("auszug") or {}).get("bis"),
              next((b.get("stichtag") for b in e.get("bestand") or []), None), e.get("belegdatum")):
        if d:
            return d
    return ""


def reihenfolge(e) -> tuple:
    """Sortierschlüssel im Upload: Ereignisdatum, Belegrang, Belegdatum, bei Gleichstand Storno vor Neuabrechnung."""
    v = (e.get("vorgaenge") or [{}])[0] if e else {}
    return (ereignisdatum(e), RANG.get((e or {}).get("belegart"), 3), 0 if v.get("zusammenfassung") else 1,   # Zusammenfassung vor Einzel
            (e or {}).get("belegdatum") or "", 0 if v.get("storno") else 1)


def relevant(u) -> bool:
    return u.get("kategorie") in WERTPAPIER

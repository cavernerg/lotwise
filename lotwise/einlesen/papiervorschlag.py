"""Was die Belege über ein unbekanntes Papier wissen (Bankname, WKN, Kurswährung, Anrecht und vermutetes Stammpapier), für
den Stammdaten-Vorschlag. Bleibt im Server: nach außen (Yahoo) geht nur ISIN oder WKN."""
import json
import re

from lotwise.einlesen import buchen_aus_extrakt as bx
from lotwise.kern import buchen
from lotwise.kurse import stammdaten

WKN = re.compile(r"[A-Z0-9]{6}")


def aus_belegen(con, kennung) -> dict:
    """{"bankname", "wkn", "isin", "beleg_waehrung"} aus der Frage unbekanntes_papier und den wartenden Belegen."""
    r = con.execute("SELECT daten FROM pruefpunkt WHERE schluessel = ?", (f"unbekanntes_papier:{kennung}",)).fetchone()
    d = json.loads(r[0]) if r and r[0] else {}
    waehrungen = {}
    for (dok,) in con.execute("SELECT id FROM dokument WHERE zustand = 'pruefung' AND fassung_von IS NULL").fetchall():
        e = bx.jungster_extrakt(con, dok)[1] or {}
        for v in e.get("vorgaenge") or []:
            if kennung in (v.get("isin"), v.get("wkn")):
                d["bankname"] = d.get("bankname") or v.get("name")
                w = v.get("kurs_waehrung") or v.get("je_stueck_waehrung") or v.get("nominal_waehrung")
                if w:
                    waehrungen[w] = waehrungen.get(w, 0) + 1
    for (name,) in con.execute("SELECT name_roh FROM bestand_bank WHERE kennung_roh = ? AND papier_id IS NULL", (kennung,)):
        d["bankname"] = d.get("bankname") or name
    return {"bankname": d.get("bankname"), "wkn": d.get("wkn"), "isin": d.get("isin"),
            "beleg_waehrung": max(waehrungen, key=waehrungen.get) if waehrungen else None}


# Gattung hinter dem Firmennamen im Banknamen; Vorzüge gehören nicht dazu (eine andere Aktie desselben Unternehmens)
GATTUNG = re.compile(r"\s(?:NAMENS-?AKTIEN|INHABER-?AKTIEN|NAM\.?-?AKT|INH\.?-?AKT|STAMMAKT|REG(?:ISTERED)?\.? SH|ACTIONS|AANDELEN|O\.N\.).*", re.I)
DATUM = re.compile(r"\s\d{1,2}\.\d{1,2}\.\d{2,4}\s*$")


def _name(text):
    """Firmenname zum Vergleichen: groß, Umlaute ausgeschrieben, ohne Punkte (S.A. = SA), andere Satzzeichen als Leerraum."""
    t = text.upper().translate(str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", ".": None}))
    return " ".join(re.sub(r"[^\w&]+", " ", t).split())


def firma(bankname):
    """Firmenname aus dem Banknamen eines Rechts, zum Vergleichen; „ANR.A.“ steht auch vor dem Namen."""
    m = stammdaten.BANKNAME_RECHT.search(bankname)
    return _name((bankname[:m.start()].strip() or DATUM.sub("", bankname[m.end():])) if m else bankname)


def namen(*bezeichnungen):
    """Alle Schreibweisen eines Papiers (Name, Bankname; mit und ohne Gattung), zum Vergleichen."""
    return {_name(x) for n in bezeichnungen for x in (n or "", GATTUNG.sub("", n or ""))}


def stammpapier(con, bankname):
    """Vermutetes Stammpapier eines Anrechts: das eine vorhandene Papier, dessen Name oder Bankname (ohne Gattung) vollständig der
    Firmenname des Rechts ist; bei keinem oder mehreren None (nichts wird zugeordnet, der Nutzer wählt)."""
    if not bankname:
        return None
    gesucht = firma(bankname)
    if len(gesucht) < 3:
        return None
    treffer = {isin for isin, name, bank in con.execute(f"SELECT isin, name, bankname FROM papier p WHERE ist_index = 0 AND NOT {buchen.AUFGEGANGEN}") if gesucht in namen(name, bank)}
    return treffer.pop() if len(treffer) == 1 else None


def recht(con, bankname) -> dict:
    """Felder für Listen ohne Netz: {"recht": bool, "stammpapier": ISIN|None}."""
    if stammdaten.art_aus_bankname(bankname) != "recht":
        return {"recht": False, "stammpapier": None}
    return {"recht": True, "stammpapier": stammpapier(con, bankname)}

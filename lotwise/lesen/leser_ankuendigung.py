"""Leser Ankündigungen: Vorankündigung einer Kapitalmaßnahme oder Dividende und Vorankündigung einer Kapitalrückzahlung.

Ergebnis ist ein erwartetes Ereignis für den Prüfpunkt kapitalmassnahme, nie eine Buchung. Geschlossene Welt:
jede Angabe „Name: Wert“ im Datenblock muss bekannt sein.
"""
import re
from decimal import Decimal as D

from . import formate as f

VERSION = "2026.12.1"
LAYOUT = {
    # KM: Kapitalmaßnahme-Schreiben, RZ: Vorankündigung Kapitalrückzahlung; nur diese Layouts gelten als bekannt
    "layouts": {"B-KM", "A-RZ"},
    "arten": [(r"Stockdividende", "stockdividende"), (r"Dividende", "dividende"), (r"Ertragsgutschrift", "ausschuettung"),
              (r"Kapitalerhöhung|Bezugsangebot", "bezug"), (r"Kapitalrückzahlung", "rueckzahlung")],
    # Angabe -> Feld; Datum wird ISO, sonst Text wie gedruckt
    "angaben": {"Ex-Tag": "ex_tag", "Record Tag": "record_tag", "Zahlbarkeitstag": "zahltag", "Zahlung pro Stück": "zahlung",
                "COAF": "coaf", "CorpID": "corp_id", "Weisungsfrist am Markt": "weisungsfrist",
                "Weisungstermin am Markt": "weisungsfrist", "Trennverhältnis": "verhaeltnis", "Bezugsverhältnis": "verhaeltnis",
                "Bezugsrecht": "bezugsrecht"},
}


def lesen(text):
    z = f.Zeilen(text)
    e = f.extrakt("db.ankuendigung", VERSION, text, None)
    m, ti = z.suche(r"^Vorankündigung\s+(.+)$")
    md, di = z.suche(r"^(?:Ihre Depotnummer|Ihr Depot Nr\.)\s+(\d{3}) (\d{7}) (\d\d)$")
    if m is None or md is None:
        e["urteil"], e["gruende"] = "unlesbar", ["Anker fehlt"]
        return e
    titel = z.glatt[ti]
    art = next((a for r, a in LAYOUT["arten"] if re.search(r, titel)), None)
    rz = art == "rueckzahlung"
    e["belegart"] = "ankuendigung_rueckzahlung" if rz else "kapitalmassnahme"
    e["layout"] = f"{text.technik}-{'RZ' if rz else 'KM'}"
    e["depot_kennung"] = md.group(3)
    e["depot_nummer"] = " ".join(md.groups())
    e["belegdatum"] = f.belegdatum(z, bis=di)[0]
    v = {"art": art, "titel": titel, "depot_nummer": " ".join(md.groups()), "isin": None, "wkn": None, "name": None,
         "fundstellen": {"art": z.quelle(ti)}}
    v.update({feld: None for feld in LAYOUT["angaben"].values()})
    (_rueckzahlung if rz else _massnahme)(z, e, v)
    e["vorgaenge"] = [v]
    e["fehlend"] = [k for k in ("art", "isin") if v[k] is None]
    e["fehlend"] += ["zahltag"] * (rz and v["zahltag"] is None) + ["ex_tag"] * (not rz and v["ex_tag"] is None)
    e["schluessel"]["ankuendigung"] = "|".join(str(x) for x in (e["depot_kennung"], v["isin"], art, v["ex_tag"] or v["zahltag"]))
    return f.urteil(e, LAYOUT["layouts"])


def _massnahme(z, e, v):
    m, i = z.suche(r"^Gattungsbezeichnung\s+WKN\s+ISIN$")
    if m:
        mp = re.match(r"^(.+?)\s{2,}([A-Z0-9]{6})\s+([A-Z]{2}[A-Z0-9]{9}\d)$", z.glatt[i + 1])
        if mp:
            v.update(name=mp.group(1), wkn=mp.group(2), isin=mp.group(3))
            v["fundstellen"]["isin"] = z.quelle(i + 1)
    m, start = z.suche(r"^Bereits bekannt sind folgende Daten:$")
    for i in range(start + 1 if start is not None else len(z.glatt), len(z.glatt)):
        ma = re.match(r"^([^:]{2,40}):\s{2,}(.+)$", z.glatt[i])
        if not ma:
            if z.glatt[i] and not z.glatt[i].startswith("==="):
                break
            continue
        feld = LAYOUT["angaben"].get(ma.group(1))
        if feld is None:
            e["unbekannte_zeilen"].append({"text": f"{ma.group(1)}: {ma.group(2)}", **z.quelle(i)})
            continue
        v[feld] = f.datum(ma.group(2)) if re.fullmatch(r"\d\d\.\d\d\.\d{4}", ma.group(2)) else ma.group(2)
        v["fundstellen"][feld] = z.quelle(i)
    zahlung = v.pop("zahlung")
    mz = re.fullmatch(r"([A-Z]{3}) / (\d[\d.]*(?:,\d+)?)", zahlung or "")
    v["je_stueck"], v["je_stueck_waehrung"] = (f.zahl(mz.group(2)), mz.group(1)) if mz else (None, None)
    if zahlung and not mz:
        e["unbekannte_zeilen"].append({"text": f"Zahlung pro Stück: {zahlung}", **v["fundstellen"]["zahlung"]})


def _rueckzahlung(z, e, v):
    v.pop("zahlung")
    m, i = z.suche(r"^Nominal\s+Währung\s+WKN\s+ISIN$")
    if m:
        mp = re.match(r"^(\d[\d.]*,\d+)\s+([A-Z]{3})\s+([A-Z0-9]{6})\s+([A-Z]{2}[A-Z0-9]{9}\d)$", z.glatt[i + 1])
        if mp:
            v.update(stueck=f.zahl(mp.group(1)), einheit="prozent", nominal_waehrung=mp.group(2), wkn=mp.group(3),
                     isin=mp.group(4), name=z.glatt[i + 2] or None)
            v["fundstellen"]["isin"] = z.quelle(i + 1)
    v.setdefault("stueck", None)
    m, i = z.suche(r"^Einlösung in %\s+(\d[\d.]*,\d+)\s+Zahlbar\s+(\d\d\.\d\d\.\d{4})$")
    v["je_stueck"], v["zahltag"] = (f.zahl(m.group(1)), f.datum(m.group(2))) if m else (None, None)
    m, i = z.suche(r"^Bruttobetrag\s+(\d[\d.]*,\d\d) ([A-Z]{3})$")
    v["brutto"], v["brutto_waehrung"] = (f.zahl(m.group(1)), m.group(2)) if m else (None, None)
    if None not in (v["stueck"], v["je_stueck"], v["brutto"]):
        f.probe(e, "brutto", round(D(v["stueck"]) * D(v["je_stueck"]) / 100, 2), D(v["brutto"]))

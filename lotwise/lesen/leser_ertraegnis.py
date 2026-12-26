"""Leser Steuerunterlagen: Erträgnisaufstellung (Einzelposten je Abschnitt) und Jahressteuerbescheinigung (Jahressummen).

Die Abschnittsnummern wechseln je Jahr; maßgeblich ist der Titel. Proben: Summe der
Einzelposten = gedruckte Abschnittssumme (auch Quellensteuer). Zusätzlich zum Extrakt-Format 1: `jahr`, `referenz`,
`veraeusserungen` (je Paar Veräußerung/Anschaffung), `ertraege` (laufende Erträge, Kapitalmaßnahmen, Kontozinsen),
`abschnitte` und `jahressummen` (Zeile der Anlage KAP -> Betrag). Gebucht wird daraus nichts.
"""
import re
from decimal import Decimal as D

from . import formate as f

VERSION = "2026.12.1"
BETRAG = r"-?\d{1,3}(?:\.\d{3})*,\d\d"
DATUM = r"\d\d\.\d\d\.\d{4}"
LAYOUT = {
    "layouts": {"A-EA", "B-EA", "C-EA", "A-JStB", "B-JStB", "C-JStB"},
    "abschnitt": re.compile(r"^(\d\d)\.\)\s+(.+)$"),
    "papier": re.compile(r"^(\d{12})\s+([A-Z0-9]{6})\s+([A-Z]{2}[A-Z0-9]{9}\d)\s+(.+)$"),
    "datum": re.compile(r"^(" + DATUM + r")\s+(\d[\d.]*,\d+)(?:\s+(Stück|[A-Z]{3}))?((?:\s+" + BETRAG + r")*)$"),
    "posten": re.compile(r"^(?:(\d{12})\s+)?(" + DATUM + r")(?:\s+(" + DATUM + "-" + DATUM + r"))?((?:\s+" + BETRAG + r")+)$"),
    "wkn_isin": re.compile(r"^([A-Z0-9]{6})\s+([A-Z]{2}[A-Z0-9]{9}\d)\s+(.+)$"),
    "stueck": re.compile(r"^(\d[\d.]*,\d+)(?:\s+(\S+))?$"),
    "nur_betraege": re.compile(r"^" + BETRAG + r"(?:\s+" + BETRAG + r")*$"),
    "summe": re.compile(r"^Summe (?!laufende|der |negative|Dividenden aus)"),
    "ohne_geld": re.compile(r"^(Teilsumme zu Anlage KAP|Seite \d)"),
    "schluss": re.compile(r"^(Herleitung der Summen|Steuerermittlung$)"),
    "jahressumme": re.compile(r"^(.*?)\s+(\d{1,2}(?: oder \d{1,2})?)\s+(" + BETRAG + r")$"),
}


def _teilen(rest):
    teile = re.split(r"\s{2,}", rest.strip())
    return (" ".join(teile[:-1]), teile[-1]) if len(teile) > 1 else (rest.strip(), None)


def lesen(text):
    z = f.Zeilen(text)
    ea = z.suche(r"Erträgnisaufstellung über Kapitalerträge")[0] is not None
    e = f.extrakt("db.ertraegnis", VERSION, text, "ertraegnisaufstellung" if ea else "jahressteuerbescheinigung")
    m, _ = z.suche(r"(?:für das Jahr|Jahressteuerbescheinigung für)\s+(\d{4})$")
    mr, _ = z.suche(r"^Referenznummer:?\s+(\d+)$")
    e.update(jahr=m and int(m.group(1)), referenz=mr and mr.group(1), veraeusserungen=[], ertraege=[], abschnitte=[],
             jahressummen=[])
    if m is None:
        e["urteil"], e["gruende"] = "unlesbar", ["Anker fehlt"]
        return e
    e["layout"] = f"{text.technik}-{'EA' if ea else 'JStB'}"
    e["belegdatum"] = f.belegdatum(z, letztes=False)[0]
    if ea:
        _abschnitte(z, e)
        start = z.suche(r"^Steuerermittlung$")[1]
        e["fehlend"] = ["abschnitte"] * (not e["abschnitte"]) + ["steuerermittlung"] * (start is None)
    else:
        start = z.suche(r"^Steuerbescheinigung$")[1]
    for i in range(start or len(z.glatt), len(z.glatt)):
        if start is not None and z.ort[i][0] != z.ort[start][0]:
            break
        mj = LAYOUT["jahressumme"].match(z.glatt[i])
        if mj and len(mj.group(1)) > 3:
            e["jahressummen"].append({"text": mj.group(1), "zeile": mj.group(2), "betrag": f.zahl(mj.group(3)), "quelle": z.quelle(i)})
    if not ea:
        # die Zeilennummern der Anlage KAP wechseln mit den Jahren: Pflicht ist die Kapitalertragsteuer
        e["fehlend"] = ["kapitalertragsteuer"] * (not any(s["text"].startswith("Kapitalertragsteuer") for s in e["jahressummen"]))
    if e["referenz"]:
        e["schluessel"]["ertraegnis"] = f"{e['referenz']}|{e['jahr']}"
    return f.urteil(e, LAYOUT["layouts"])


def _abschnitte(z, e):
    ab, papier, offen, posten = None, None, None, None
    for i, s in enumerate(z.glatt):
        m = LAYOUT["abschnitt"].match(s)
        if m:
            ab = {"nr": m.group(1), "titel": m.group(2), "summe": None, "summe_quellensteuer": None, "quelle": z.quelle(i),
                  "_posten": []}
            e["abschnitte"].append(ab)
            papier = offen = posten = None
            continue
        if LAYOUT["schluss"].match(s):
            ab = None
        if ab is None or not s:
            continue
        if (m := LAYOUT["papier"].match(s)):
            name, land = _teilen(m.group(4))
            papier, offen = {"depot_nummer": m.group(1), "depot": m.group(1)[-2:], "wkn": m.group(2), "isin": m.group(3),
                             "name": name, "land": land}, None
        elif (m := LAYOUT["datum"].match(s)) and papier:
            betraege = [f.zahl(x) for x in m.group(4).split()]
            zeile = {"datum": f.datum(m.group(1)), "stueck": f.zahl(m.group(2)), "einheit": m.group(3), "betraege": betraege}
            if offen is None:
                offen = zeile
                offen["quelle"] = z.quelle(i)
            else:
                ab["_posten"].append(_veraeusserung(e, ab, papier, offen, zeile))
                offen = None
        elif (m := LAYOUT["posten"].match(s)):
            betraege = [f.zahl(x) for x in m.group(4).split()]
            konto = ab["titel"].startswith("Zinsen") or "Transaktionskosten" in ab["titel"] or m.group(1) is None
            posten = {"abschnitt": ab["nr"], "titel": ab["titel"], "datum": f.datum(m.group(2)), "zeitraum": m.group(3),
                      "konto": m.group(1) if konto else None, "depot_nummer": None if konto else m.group(1),
                      "depot": None if konto else m.group(1)[-2:], "betrag": betraege[-1],
                      "quellensteuer": betraege[0] if len(betraege) == 2 else None, "wkn": None, "isin": None, "name": None,
                      "land": None, "stueck": None, "einheit": None, "quelle": z.quelle(i)}
            e["ertraege"].append(posten)
            ab["_posten"].append(posten)
            papier = None
        elif posten and posten["isin"] is None and (m := LAYOUT["wkn_isin"].match(s)):
            posten["name"], posten["land"] = _teilen(m.group(3))
            posten.update(wkn=m.group(1), isin=m.group(2))
        elif posten and posten["isin"] and posten["stueck"] is None and (m := LAYOUT["stueck"].match(s)):
            posten.update(stueck=f.zahl(m.group(1)), einheit=m.group(2))
        elif LAYOUT["summe"].match(s):
            werte = next((x for x in z.glatt[i + 1:i + 4] if LAYOUT["nur_betraege"].match(x)), None)
            if werte and ab["summe"] is None:
                w = [f.zahl(x) for x in werte.split()]
                ab["summe"], ab["summe_quellensteuer"] = w[-1], w[0] if len(w) == 2 else None
            papier = offen = posten = None
        elif LAYOUT["nur_betraege"].match(s) or LAYOUT["ohne_geld"].match(s):
            continue
        elif re.search(BETRAG + r"$", s):
            e["unbekannte_zeilen"].append({"text": s, **z.quelle(i)})
    for ab in e["abschnitte"]:
        posten = ab.pop("_posten")
        if not posten:
            continue
        werte = [p.get("gewinn") or p.get("bemessungsgrundlage") or p.get("betrag") for p in posten]
        ist = sum((D(w) for w in werte if w), D(0))
        f.probe(e, f"summe_{ab['nr']}", ist, None if ab["summe"] is None else D(ab["summe"]), fehlt=None if ab["summe"] else "summe")
        if ab["summe_quellensteuer"] is not None:
            f.probe(e, f"summe_quellensteuer_{ab['nr']}", sum((D(p["quellensteuer"] or 0) for p in posten), D(0)),
                    D(ab["summe_quellensteuer"]))


def _veraeusserung(e, ab, papier, v, a):
    ersatz = "Ersatzbemessung" in ab["titel"]
    art = "ersatzbemessung" if ersatz else "verlust" if re.search(r"[Vv]erlust", ab["titel"]) else "gewinn"
    vb, ab_ = v["betraege"], a["betraege"]
    r = {"abschnitt": ab["nr"], "titel": ab["titel"], "art": art, **papier, "veraeusserungsdatum": v["datum"],
         "stueck": v["stueck"], "einheit": v["einheit"], "erloes": vb[0] if vb else None,
         "aufwendungen": vb[1] if len(vb) > 1 else None, "anschaffungsdatum": a["datum"], "stueck_anschaffung": a["stueck"],
         "anschaffungskosten": ab_[0] if len(ab_) == 2 else None, "gewinn": None if ersatz else (ab_[-1] if ab_ else None),
         "bemessungsgrundlage": ab_[-1] if ersatz and ab_ else None, "quelle": v["quelle"]}
    e["veraeusserungen"].append(r)
    return r

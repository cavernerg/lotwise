"""Leser Wertpapierabrechnung (Kauf, Verkauf, Rückgabe, Zeichnung; einzeln und Zusammenfassung von Teilausführungen).

Neue Gebühren-, Steuer- oder Hinweiszeilen und neue Layouts werden in
LAYOUT ergänzt (Daten), nicht im Code. Jede Zeile im Geldblock muss bekannt sein.
"""
import re
from decimal import Decimal as D

from lotwise.waehrung import gueltig

from . import formate as f

VERSION = "2026.12.1"
VALUTA_TAGE = 15        # Schlusstag bis Valuta höchstens so weit (ein falsch gelesenes Jahr fällt so auf)
WAEHRUNG = r"(?:EUR|USD|CHF|GBP|JPY|CAD|AUD|DKK|NOK|SEK|HKD)"
BETRAG = r"-?\d{1,3}(?:\.\d{3})*,\d+|-?\d+,\d+"
GANZ = r"\d[\d.]*(?:,\d+)?"

LAYOUT = {
    "anker": r"Abrechnung: (Kauf|Verkauf|Rückgabe|Zeichnung) von Wertpapieren( / Zusammenfassung von Teilausführungen)?",
    "arten": {"Kauf": ("kauf", None), "Verkauf": ("verkauf", None), "Rückgabe": ("rueckgabe", None),
              "Zeichnung": ("kauf", "zeichnung")},
    # Technik-Zusammenfassung-Devisennotation: nur diese Layouts gelten als bekannt
    "layouts": {"A-einzel", "B-einzel", "B-zusammenfassung", "C-einzel", "C-zusammenfassung",
                "C-einzel-devisen_eur", "C-zusammenfassung-devisen_eur"},
    "geldblock_ende": r"^(Buchung auf Kontonummer|Die Wertpapiere haben wir|Sind die Wertpapiere verm|"
                      r"Informationen zum Steuerabzug|Vorsitzender des Aufsichtsrats|=== Seite|Detaillierte Auflistung|"
                      r"Summe der in der Abrechnung)",
    # bekannte Geldzeilen: Anfang der Bezeichnung -> Rolle
    "geldzeilen": [(r"Kurswert$", "kurswert"), (r"Zinsen für \d+ Zinstage", "stueckzinsen"),
                   (r"Gesamtbetrag der Teilausführungen$", "gesamt_teil_eur")]
                  + [(re.escape(s), "steuer") for s in (
                      "Kapitalertragsteuer", "Solidaritätszuschlag auf Kapitalertragsteuer",
                      "Kirchensteuer auf Kapitalertragsteuer", "Finanztransaktionssteuer")]
                  + [(re.escape(s), "gebuehr") for s in (
                      "Provision", "Staffelprovision", "Weitere Provision", "XETRA-Kosten", "Fremde Spesen",
                      "Ausgekehrte Zuwendungen", "Preisnachlass", "Courtage", "Börsenplatzgebühr", "Maklercourtage",
                      "Handelsplatzentgelt", "Ausgabeaufschlag", "Rücknahmeabschlag", "Eigene Spesen")],
    "endzeilen": ("Belastung", "Gutschrift", "Gesamtbetrag"),
    "platzhalter": ("0,0000",),
}


def _spalten(s):
    return re.split(r"\s{2,}", s) if s else []


def lesen(text):
    z = f.Zeilen(text)
    e = f.extrakt("db.abrechnung", VERSION, text, "wertpapierabrechnung")
    m, ai = z.suche(LAYOUT["anker"])
    if m is None:
        e["urteil"], e["gruende"] = "unlesbar", ["Anker fehlt"]
        return e
    zus = bool(m.group(2))
    art, unterart = LAYOUT["arten"][m.group(1)]
    v = {"art": art, "unterart": unterart, "zusammenfassung": zus, "fundstellen": {}}
    fund = v["fundstellen"]

    def merke(feld, wert, i):
        v[feld] = wert
        if wert is not None and i is not None:
            fund[feld] = z.quelle(i)

    e["belegdatum"] = f.belegdatum(z, letztes=False)[0]
    m, i = z.suche(r"^(\d{3})\s+(\d{7}) (\d\d)\s+(.*?)\s{2,}\d+/\d+$")
    name = []
    if m:
        e["depot_kennung"] = m.group(3)
        e["depot_nummer"] = " ".join(m.group(1, 2, 3))   # volle Nummer; das Einlesen ordnet danach zu
        name = [m.group(4)]
        for j in range(i + 1, len(z.glatt)):
            if z.glatt[j].startswith("WKN") or z.glatt[j].startswith("==="):
                break
            if z.glatt[j]:
                name.append(z.glatt[j])
    merke("name", " ".join(name) or None, i)

    m, i = z.suche(r"^WKN\s+(\S+)\s+Nominal\s+(?:(\S+)\s+)?(" + GANZ + r")$")
    merke("wkn", m and m.group(1), i)
    merke("stueck", m and f.zahl(m.group(3)), i)
    nominal_einheit = m and m.group(2)
    m, i = z.suche(r"^ISIN\s+(\S+)\s+(Kurs|Mischkurs \((\w+)\))\s+(?:(" + WAEHRUNG + r")\s+)?(" + GANZ + r")( %)?$")
    merke("isin", m and m.group(1), i)
    merke("kurs", m and f.zahl(m.group(5)), i)
    prozent = bool(m and m.group(6))
    v["einheit"] = None if m is None else ("prozent" if prozent else "stueck")
    v["nominal_waehrung"] = nominal_einheit if prozent else None
    v["mischkurs"] = bool(m and m.group(2).startswith("Mischkurs"))
    kw = nominal_einheit if prozent else (m and (m.group(4) or m.group(3)))
    merke("kurs_waehrung", kw if gueltig(kw) else None, i)

    m, i = z.suche(r"^Belegnummer\s+(\d+) / (\d+)\s+Schlusstag(/-zeit)?\s+(?:(MEZ|MESZ)\s+)?(\d\d\.\d\d\.\d{4})"
                   r"(?:\s*/?\s*(\d\d:\d\d(?::\d\d)?))?$")
    if m:
        e["schluessel"]["belegnummer"] = m.group(1)
        merke("datum", f.datum(m.group(5)), i)
        merke("zeit", f.zeit(m.group(6)), i)
        v["zeitzone"] = m.group(4)
    else:
        m, i = z.suche(r"^Schlusstag\s+(\d\d\.\d\d\.\d{4})(?:\s+Ordernummer\s+(\d+))?$")
        merke("datum", m and f.datum(m.group(1)), i)
        v["zeit"] = v["zeitzone"] = None
        e["schluessel"]["ordernummer"] = m and m.group(2)

    m, i = z.suche(r"(?:Buchung auf|Die Verbuchung erfolgt pro Teilausführung auf) Kontonummer (\d+(?: \d\d)?) "
                   r"mit Wertstellung (\d\d\.\d\d\.\d{4})")
    konto = m and m.group(1)
    if konto and re.fullmatch(r"\d{12}", konto):
        konto = konto[3:10] + " " + konto[10:]
    merke("buchungskonto", konto, i)
    merke("valuta", m and f.datum(m.group(2)), i)

    _geldblock(z, e, v)
    _teilausfuehrungen(z, e, v)
    paar = v.get("devisenkurs_paar") or ""
    e["layout"] = f"{text.technik}-{'zusammenfassung' if zus else 'einzel'}" + ("-devisen_eur" if paar.startswith("EUR/") else "")
    e["vorgaenge"] = [v]
    _proben(e, v)
    pflicht = ["isin", "stueck", "kurs", "datum", "kurswert", "endbetrag", "richtung"]
    e["fehlend"] = [k for k in pflicht if v.get(k) is None]
    e["fehlend"] += [k for k in ("depot_kennung",) if e[k] is None]
    if not (e["schluessel"]["belegnummer"] or e["schluessel"]["ordernummer"]):
        e["fehlend"].append("belegnummer")
    return f.urteil(e, LAYOUT["layouts"])


def _geldblock(z, e, v):
    start = next((i for i, s in enumerate(z.glatt) if _spalten(s)[:2] == ["Abrechnung", "Währung"]), None)
    v.update(kurswert=None, endbetrag=None, endbetrag_waehrung=None, endbetrag_eur=None, richtung=None,
             devisenkurs=None, devisenkurs_paar=None, betraege=[], waehrung_fw=None, betrag_fw_brutto=None,
             betrag_fw_netto=None, endbetrag_eur_berechnet=False, fx_quelle=None)
    if start is None:
        return
    ende = next((i for i in range(start + 1, len(z.glatt)) if re.match(LAYOUT["geldblock_ende"], z.glatt[i])), len(z.glatt))
    endposten, offen, gesamt_teil = [], None, None
    for i in range(start + 1, ende):
        s = " ".join(_spalten(z.glatt[i]))
        if not s or s in LAYOUT["platzhalter"]:
            continue
        m = re.match(r"^Devisenkurs zur Handelswährung \((\w+)/(\w+)\)\s+(?:" + WAEHRUNG + r"\s+)?(\d+,\d+)$", s)
        if m:
            v["devisenkurs"], v["devisenkurs_paar"] = f.zahl(m.group(3)), f"{m.group(1)}/{m.group(2)}"
            v["fundstellen"]["devisenkurs"] = z.quelle(i)
            continue
        if s in LAYOUT["endzeilen"]:
            offen = s
            continue
        m = re.match(r"^(" + WAEHRUNG + r")\s+(" + BETRAG + r")$", s)
        if m and offen:
            endposten.append((offen, m.group(1), f.zahl(m.group(2)), i))
            offen = None
            continue
        m = re.match(r"^(.*?)\s+(" + WAEHRUNG + r")\s+(" + BETRAG + r")$", s)
        rolle = m and next((r for muster, r in LAYOUT["geldzeilen"] if re.match(muster, m.group(1))), None)
        if not rolle:
            e["unbekannte_zeilen"].append({"text": s, **z.quelle(i)})
            continue
        betrag = {"rolle": rolle, "text": m.group(1), "betrag": f.zahl(m.group(3)), "waehrung": m.group(2), "quelle": z.quelle(i)}
        if rolle == "gesamt_teil_eur":
            gesamt_teil = (betrag["betrag"], i)
            continue
        if rolle == "kurswert":
            v["kurswert"], v["kurswert_waehrung"] = betrag["betrag"], betrag["waehrung"]
            v["fundstellen"]["kurswert"] = betrag["quelle"]
        v["betraege"].append(betrag)
    if len(endposten) > 2:
        e["gruende"].append("mehr als zwei Endbeträge")
    gesamt = [p for p in endposten if p[0] == "Gesamtbetrag"]
    bg = [p for p in endposten if p[0] in ("Belastung", "Gutschrift")]
    eb, eur = (gesamt[0], bg[-1] if bg else None) if gesamt else (bg[-1] if bg else None, None)
    if v["zusammenfassung"]:
        eur = None
    if eb:
        v["endbetrag"], v["endbetrag_waehrung"] = eb[2], eb[1]
        v["fundstellen"]["endbetrag"] = z.quelle(eb[3])
    if v["zusammenfassung"]:
        v["richtung"] = {"kauf": "belastung"}.get(v["art"], "gutschrift") if eb else None
        if gesamt_teil:
            v["endbetrag_eur"] = gesamt_teil[0]
            v["fundstellen"]["endbetrag_eur"] = z.quelle(gesamt_teil[1])
    elif eb:
        v["richtung"] = (eur or eb)[0].lower() if (eur or eb)[0] != "Gesamtbetrag" else None
        if eur and eur[1] == "EUR":
            v["endbetrag_eur"] = eur[2]
            v["fundstellen"]["endbetrag_eur"] = z.quelle(eur[3])
    if eb and v["endbetrag_waehrung"] == "EUR" and v["endbetrag_eur"] is None:
        v["endbetrag_eur"] = v["endbetrag"]
    # Fremdwährung
    fw = v["endbetrag_waehrung"] not in (None, "EUR")
    v["waehrung_fw"] = v["endbetrag_waehrung"] if fw else None
    v["betrag_fw_brutto"] = v["kurswert"] if fw and v.get("kurswert_waehrung") == v["waehrung_fw"] else None
    v["betrag_fw_netto"] = v["endbetrag"] if fw else None
    v["endbetrag_eur_berechnet"] = False
    v["fx_quelle"] = None
    if fw:
        if v["endbetrag_eur"] is None and v["devisenkurs"]:
            v["endbetrag_eur"] = f.text_dez(round(D(v["endbetrag"]) / D(v["devisenkurs"]), 2))
            v["endbetrag_eur_berechnet"] = True
        v["fx_quelle"] = "beleg" if v["endbetrag_eur"] is not None else "ezb"


def _teilausfuehrungen(z, e, v):
    v["teilausfuehrungen"], v["teil_summe"] = [], None
    _, ti = z.suche(r"Detaillierte Auflistung der Teilausführungen")
    if ti is None:
        return
    for i in range(ti + 1, len(z.glatt)):
        s = z.glatt[i]
        m = re.match(r"^(\d\d:\d\d(?::\d\d)?) (MEZ|MESZ)\s+(\d+)\s+(" + GANZ + r")\s+(" + BETRAG + r")\s+(" + BETRAG + r")\s+("
                     + BETRAG + r")$", s)
        if m:
            v["teilausfuehrungen"].append({"zeit": f.zeit(m.group(1)), "beleg": m.group(3), "stueck": f.zahl(m.group(4)),
                                           "kurs": f.zahl(m.group(5)), "kurswert": f.zahl(m.group(6)),
                                           "betrag_eur": f.zahl(m.group(7)), "quelle": z.quelle(i)})
            continue
        m = re.match(r"^Summe\s+(" + GANZ + r")\s+(" + BETRAG + r")\s+(" + BETRAG + r")\s+(" + BETRAG + r")$", s)
        if m:
            v["teil_summe"] = {"stueck": f.zahl(m.group(1)), "kurs": f.zahl(m.group(2)), "kurswert": f.zahl(m.group(3)),
                               "betrag_eur": f.zahl(m.group(4)), "quelle": z.quelle(i)}
        if s.startswith("Informationen zum Steuerabzug"):
            break
    e["schluessel"]["teilbelege"] = [t["beleg"] for t in v["teilausfuehrungen"]]
    if v["zusammenfassung"] and len({t["zeit"] for t in v["teilausfuehrungen"]}) == 1:
        v["zeit"] = v["teilausfuehrungen"][0]["zeit"]


def _proben(e, v):
    dz = f.dez
    if None not in (v["stueck"], v["kurs"], v["kurswert"]) and not v["mischkurs"]:
        teiler = 100 if v["einheit"] == "prozent" else 1
        soll = dz(v["stueck"]) * dz(v["kurs"]) / teiler
        # gedruckte Stück sind gerundet: halbe letzte Stelle mal Kurs zusätzlich zur Cent-Rundung
        tol = D("0.005") + dz(v["kurs"]) / teiler / 2 * D(1).scaleb(dz(v["stueck"]).as_tuple().exponent)
        tol = tol if "." in v["stueck"] else D("0.005")
        f.probe(e, "kurswert", soll, dz(v["kurswert"]), abs(soll - dz(v["kurswert"])) <= tol, tol)
    if v["kurswert"] is not None:
        soll = sum((dz(b["betrag"]) for b in v["betraege"]), D(0))
        gleich = all(b["waehrung"] == v["endbetrag_waehrung"] for b in v["betraege"])   # Summen nur je Währung
        f.probe(e, "endbetrag", soll, dz(v["endbetrag"]), gleich and v["endbetrag"] is not None and soll == dz(v["endbetrag"]))
    if v.get("datum") and v.get("valuta"):
        from datetime import date
        tage = (date.fromisoformat(v["valuta"]) - date.fromisoformat(v["datum"])).days
        f.probe(e, "valuta", D(0), D(tage), 0 <= tage <= VALUTA_TAGE, D(VALUTA_TAGE))
    if v["waehrung_fw"] and v["devisenkurs"] and v["endbetrag_eur"] is not None and not v["endbetrag_eur_berechnet"]:
        soll = dz(v["endbetrag"]) / dz(v["devisenkurs"])
        tol = D("0.011") + abs(soll) * D("0.00005") / dz(v["devisenkurs"])
        f.probe(e, "umrechnung", round(soll, 4), dz(v["endbetrag_eur"]), abs(soll - dz(v["endbetrag_eur"])) <= tol, round(tol, 4))
    t = v["teilausfuehrungen"]
    if v["zusammenfassung"]:
        s = v["teil_summe"]
        st, kw, be = (sum((dz(x[k]) for x in t), D(0)) for k in ("stueck", "kurswert", "betrag_eur"))
        ok = bool(t) and s is not None and None not in (v["stueck"], v["kurswert"], v["endbetrag_eur"]) and \
            st == dz(v["stueck"]) == dz(s["stueck"]) and kw == dz(v["kurswert"]) == dz(s["kurswert"]) and \
            be == dz(v["endbetrag_eur"]) == dz(s["betrag_eur"])
        f.probe(e, "teilausfuehrungen", be, dz(v["endbetrag_eur"]), ok)
        schlecht = [x["beleg"] for x in t if abs(dz(x["stueck"]) * dz(x["kurs"]) - dz(x["kurswert"])) > D("0.005")]
        f.probe(e, "teilausfuehrungen_kurswert", D(len(schlecht)), D(0), not schlecht)

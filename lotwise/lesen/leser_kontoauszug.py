"""Leser Kontoauszug (Verrechnungskonten): je Umsatz Buchungstag, Valuta, Betrag, Vorgang, Kategorie, Papierangaben.

Konto, Währung und Jahr kommen aus dem Inhalt, nie aus dem Dateinamen.
Geschlossene Welt: jeder Umsatz muss einer bekannten Kategorie zugeordnet werden, sonst `pruefen`.
Kapitaltransaktionen und fällige Wertpapiere bekommen einen Vorschlag; gebucht wird hier nichts.
Zusätzlich zum Extrakt-Format 1: `auszug` (Konto, Währung, Nummer, Zeitraum, Salden, Seiten).
"""
import re
from datetime import date
from decimal import Decimal as D

from . import formate as f

VERSION = "2026.12.2"          # .2: Text aller Zeilen, Gegenpartei bei SEPA
BETRAG = r"[+-]\s?\d{1,3}(?:\.\d{3})*,\d\d"
KV = "Verwendungszweck/ Kundenreferenz"

LAYOUT = {
    # Technik-Kopf: K1 Seite „1/2“ mit BIC, K2 Seite und „von“, K2J K2 mit Spalte Jahr, K3 wie K2 mit Jahreszeile
    # (nur diese Layouts gelten als bekannt)
    "layouts": {"A-K1", "A-K2", "A-K2J", "A-K3", "B-K3", "C-K3"},
    "buchung": re.compile(r"^(\d\d)\.(\d\d)\.\s+(\d\d)\.(\d\d)\.\s+(.*?)\s{2,}(" + BETRAG + r")$"),
    "jahre": re.compile(r"^(\d{4})\s+(\d{4})(?:\s+(.*))?$"),
    "ende": re.compile(r"^(Filialnummer|Neuer Saldo|Wichtige Hinweise)"),
    "seitenkopf": re.compile(r"^(=== Seite|Auszug\s+Seite|Bankleitzahl|BIC \(SWIFT\)$|Kontoinhaber)"),
    "zahlungsverkehr": re.compile(r"^(SEPA |Kartenzahlung|Auszahlung Geldautomat|paydirekt Zahlung)"),
    # Text des Umsatzes -> Kategorie; die erste passende gilt
    "kategorien": [(re.compile(m, re.I), k) for m, k in (
        (r"^STORNO ZINSEN/DIV", "ertrag_storno"), (r"^STORNO", "storno_sonst"),
        (r"^WERTPAPIER-(KAUF|ZEICHNUNG)", "kauf"), (r"^WERTPAPIER-VERKAUF", "verkauf"),
        (r"^KAPITALTRANSAKTIONEN", "kapitaltransaktion"), (r"^FAELLIGE WERTPAPIERE", "faellig"),
        (r"^ZINSEN/DIVIDENDEN/ERTRAEGE", "ertrag"), (r"^VORABPAUSCHALE", "vorabpauschale"),
        (r"^Wertpapier-Depot\s.*Basispreis|Tx-Pausch|\d\d - Verwaltung|^Korrekturabrechnung\s", "depotentgelt"),
        (r"^Steuererstattung \d{4} zu: ?(WP|WKN)", "steuererstattung_wertpapier"),
        (r"ERSTATTUNG AUSL.*QUELLENSTEUER|^AUSL\.ZAHL\..*EIDG\. STEUERV", "quellensteuer_erstattung"),
        (r"^Depotwechselpr", "depotwechselpraemie"), (r"^Erstattung für Depot", "entgelt_erstattung_depot"),
        (r"^Steuererstattung|^STEUERERST", "steuererstattung_sonst"), (r"^Steuerbelastung \d{4} zu", "steuerbelastung"),
        (r"^(Kauf|Verkauf) [A-Z]{3} [\d.,]+ zu (Gunsten|Lasten)", "devisen"),
        (r"^Saldo der Abschlussposten|^KONTOABRECHNUNG", "abschluss"),
        (r"^(SMS-Gebühren|Preis für)", "kontoentgelt"), (r"^Kulanzzahlung", "kulanz"),
        (r"Übertrag|^Überweisung an|Ersteinlage", "uebertrag"), (r"^SORTEN/EDELMETALLE", "sorten"),
        (r"^\d{7} / Auszahlung vom", "auszahlung"), (r"^Scheckeinreichung", "scheck"),
        (r"^AUSL\.ZAHL\.", "zahlungsverkehr"))],
}
# Kategorien mit Wertpapierbezug: nur Auszüge mit solchen Umsätzen sind für das Depot von Belang
WERTPAPIER = {"ertrag_storno", "storno_sonst", "kauf", "verkauf", "kapitaltransaktion", "faellig", "ertrag", "vorabpauschale",
              "depotentgelt", "steuererstattung_wertpapier", "quellensteuer_erstattung", "depotwechselpraemie",
              "entgelt_erstattung_depot", "steuererstattung_sonst", "steuerbelastung"}
# Private Zahlungen: ganzer Text und (bei SEPA) die Gegenpartei, keine Papierfelder
PRIVAT = {"zahlungsverkehr", "uebertrag", "devisen", "auszahlung", "scheck"}
BANKVERBINDUNG = re.compile(r"\s*\b(?:IBAN|BIC)\b.*|\s*\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b.*")
HEBEL = re.compile(r"TURBO|TUBULL|TUBEAR|MINI[LS]|O\.END|KNOCK", re.I)


def _datum(tag, monat, jahr):
    try:
        return date(jahr, monat, tag)
    except ValueError:
        return None


def _jahr(tag, monat, von, bis):
    """Jahr eines Buchungstags ohne Jahreszeile: das Jahr, in dem er im Auszugszeitraum liegt."""
    kandidaten = [d for d in (_datum(tag, monat, j) for j in {von.year, bis.year}) if d]
    drin = [d for d in kandidaten if von <= d <= bis]
    return (drin or sorted(kandidaten, key=lambda d: min(abs((d - von).days), abs((d - bis).days))))[0] if kandidaten else None


def _naechstes(tag, monat, bezug):
    kandidaten = [d for d in (_datum(tag, monat, bezug.year + k) for k in (-1, 0, 1)) if d]
    return min(kandidaten, key=lambda d: abs((d - bezug).days)) if kandidaten else None


def lesen(text):
    z = f.Zeilen(text)
    e = f.extrakt("db.kontoauszug", VERSION, text, "kontoauszug")
    m, _ = z.suche(r"Kontoauszug vom (\d\d\.\d\d\.\d{4}) bis (\d\d\.\d\d\.\d{4})")
    a = e["auszug"] = {"konto": None, "waehrung": None, "nummer": None, "von": m and f.datum(m.group(1)),
                       "bis": m and f.datum(m.group(2)), "saldo_alt": None, "saldo_alt_datum": None, "saldo_neu": None,
                       "seiten": text.seiten}
    ki, _ = z.suche(r"^Auszug\s+(Jahr\s+)?Seite")
    if ki is None:
        e["urteil"], e["gruende"] = "unlesbar", ["Anker fehlt"]
        return e
    e["belegdatum"] = f.belegdatum(z, letztes=False)[0]
    kopf = "K1"
    for i, s in enumerate(z.glatt):
        if re.match(r"^Auszug\s+(Jahr\s+)?Seite", s):
            werte = z.glatt[i + 1] if i + 1 < len(z.glatt) else ""
            kopf = "K1" if "BIC" in s else "K2J" if "Jahr" in s else "K2"
            mw = re.match(r"^(\d+)\s+(?:\d{4}\s+)?\d+(?:/|\s+)\d+\s", werte)
            a["nummer"] = a["nummer"] or (mw and mw.group(1))
            ms = re.search(r"Alter Saldo( per (\d\d\.\d\d\.\d{4}))?", s)
            mb = re.search(r"\s([A-Z]{3})\s+(" + BETRAG + r")$", werte)
            if ms and mb:
                a["saldo_alt_datum"], a["waehrung"], a["saldo_alt"] = f.datum(ms.group(2)), mb.group(1), f.zahl(mb.group(2))
        elif s.startswith("Neuer Saldo"):
            for t in z.glatt[i + 1:i + 4]:
                mb = re.match(r"^([A-Z]{3})\s+(" + BETRAG + r")$", t)
                if mb:
                    a["saldo_neu"] = f.zahl(mb.group(2))
                    a["waehrung"] = a["waehrung"] or mb.group(1)
        else:
            mk = re.match(r"^\d{3}\s+(\d{7} \d\d)$", s)
            if mk:
                a["konto"] = mk.group(1)
    m, _ = z.suche(r"^Kontoinhaber:\s*(.+)$")
    inhaber = set(re.findall(r"\w+", m.group(1).lower())) if m else set()
    umsaetze = _umsaetze(z, a, inhaber)
    if any(u.pop("_jahreszeile") for u in umsaetze):
        kopf = "K3"
    e["layout"] = f"{text.technik}-{kopf}"
    e["konto_umsaetze"] = umsaetze
    for u in umsaetze:
        if u["kategorie"] in ("kapitaltransaktion", "faellig"):
            u["vorschlag"] = _vorschlag(u, umsaetze)
    if a["saldo_alt"] is not None and a["saldo_neu"] is not None:
        f.probe(e, "saldo", D(a["saldo_alt"]) + sum((D(u["betrag"]) for u in umsaetze), D(0)), D(a["saldo_neu"]))
    e["fehlend"] = [k for k in ("konto", "waehrung", "saldo_alt", "saldo_neu") if a[k] is None]
    e["fehlend"] += [f"buchungstag (Position {u['position']})" for u in umsaetze if u["buchungstag"] is None]
    e["gruende"] += [f"unbekannter Vorgang: {u['vorgang']}" for u in umsaetze if u["kategorie"] is None]
    if a["konto"] and a["waehrung"]:
        e["schluessel"]["kontoauszug"] = f"{a['konto']}|{a['waehrung']}|{a['von']}|{a['bis']}|{a['nummer']}"
    return f.urteil(e, LAYOUT["layouts"])


def _umsaetze(z, a, inhaber):
    von, bis = (date.fromisoformat(a[k]) if a[k] else None for k in ("von", "bis"))
    aus, cur, offen = [], None, None
    for i, s in enumerate(z.glatt):
        m = LAYOUT["buchung"].match(s)
        if m:
            cur = offen = {"position": len(aus) + 1, "_m": m, "_zeilen": [], "_name": None, "_jahre": None, "quelle": z.quelle(i)}
            aus.append(cur)
            continue
        if LAYOUT["ende"].match(s):
            cur = offen = None
        elif re.match(r"^Buchung\s+Valuta", s):
            cur = offen                       # Text eines Umsatzes läuft über den Seitenwechsel
        elif LAYOUT["seitenkopf"].match(s):
            cur = None
        elif cur is not None and s:
            mj = LAYOUT["jahre"].match(s)
            if mj and not cur["_zeilen"] and cur["_jahre"] is None:
                cur["_jahre"] = (int(mj.group(1)), int(mj.group(2)))
                s = mj.group(3) or ""
            if s and cur["_name"] is None:         # erste Zeile unter dem Vorgang; steht dort gleich der Verwendungszweck: kein Name
                cur["_name"] = "" if s == KV else s
            if s and s != KV:
                cur["_zeilen"].append(s)
    return [_umsatz(u, a, von, bis, inhaber) for u in aus]


def _umsatz(u, a, von, bis, inhaber):
    m, jahre = u.pop("_m"), u.pop("_jahre")
    bt, bm, vt, vm = (int(m.group(k)) for k in range(1, 5))
    if jahre:
        buchung, valuta = _datum(bt, bm, jahre[0]), _datum(vt, vm, jahre[1])
    else:
        buchung = _jahr(bt, bm, von, bis) if von and bis else None
        valuta = buchung and _naechstes(vt, vm, buchung)
    text, name = " ".join(u.pop("_zeilen")), u.pop("_name") or ""
    spalte = m.group(5).strip()
    if spalte != KV:
        vorgang = spalte
        kategorie = "zahlungsverkehr" if LAYOUT["zahlungsverkehr"].match(spalte) else None
    else:
        vorgang = re.split(r"\s{2,}|\s(?=FIL/DEPOT|STK/NOM)", text)[0].strip() or None
        kategorie = next((k for r, k in LAYOUT["kategorien"] if r.search(text)), None)
        if kategorie is None and inhaber and inhaber <= set(re.findall(r"\w+", text.lower())):
            kategorie = "uebertrag"                # nur der Name des Kontoinhabers: Umbuchung zwischen eigenen Konten
    u.update(buchungstag=buchung and buchung.isoformat(), valuta=valuta and valuta.isoformat(),
             betrag=f.zahl(m.group(6)), waehrung=a["waehrung"], vorgang=vorgang, kategorie=kategorie,
             text=text, name=None, stueck=None, wkn=None, isin=None, belegnummer=None, depot=None, depot_nummer=None, _jahreszeile=bool(jahre))
    if kategorie in PRIVAT:
        u["text"] = text or None
        u["gegenpartei"] = (BANKVERBINDUNG.sub("", name).strip() or None) if spalte.startswith("SEPA ") else None
        return u
    ms = re.search(r"STK/NOM:\s*(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)", text)
    u["stueck"] = ms and f.zahl(ms.group(1))
    mw = re.search(r"WKN:?\s?([A-Z0-9]{6})(?:\s?ISIN:?\s?([A-Z]{2}[A-Z0-9]{9}\d\b)?|\b)", text)
    u["wkn"], u["isin"] = (mw.group(1), mw.group(2)) if mw else (None, None)
    mb = re.search(r"BELEGNR[:.]?\s*(\d{6,})", text)
    u["belegnummer"] = mb.group(1) if mb and mb.group(1).strip("0") else None
    md = (re.search(r"FIL/DEPOT-NR:\s*(\d{3})/(\d{7})\s?(\d\d)", text)
          or re.search(r"(?<![\dA-Z])(\d{3})[ /]?(\d{7}) ?(\d\d)(?!\d)", text))
    if kategorie in WERTPAPIER and md:     # nur die gedruckte Kennung; welche Depots zusammengehören, entscheidet das Einlesen
        u["depot"], u["depot_nummer"] = md.group(3), " ".join(md.groups())
    mn = ms or re.search(r"FIL/DEPOT-NR:\s*\d{3}/\d{7}\s?\d\d", text)
    if mn:
        name = re.split(r"\s*(?:WKN:?\s?[A-Z0-9]{6}|BELEGNR|IHRE REF|FIL/DEPOT-NR|enthält \d)", text[mn.end():])[0]
        u["name"] = re.sub(r"\s+", " ", name).strip() or None
    return u


def _vorschlag(u, alle):
    """Vorschlag für den Prüfpunkt kapitalmassnahme; entscheiden muss der Nutzer."""
    b, st = D(u["betrag"]), D(u["stueck"]) if u["stueck"] else None
    if u["kategorie"] == "faellig":
        return {"art": "rueckzahlung", "grund": "fällige Wertpapiere", "betrag": u["betrag"]}
    partner = [x for x in alle if x is not u and x["kategorie"] == "kapitaltransaktion" and x["buchungstag"] == u["buchungstag"]
               and x["stueck"] == u["stueck"] and x["wkn"] == u["wkn"] and D(x["betrag"]) > 0]
    if b < 0 and partner:
        return {"art": "steuer", "grund": "Gegenbuchung zu einer Gutschrift desselben Papiers am selben Tag",
                "zu_position": partner[0]["position"], "betrag": u["betrag"]}
    if HEBEL.search(u["name"] or "") and b >= 0:
        return {"art": "knock_out", "grund": "Hebelprodukt ausgebucht, Betrag = Restwert", "restwert": u["betrag"],
                "stueck": u["stueck"]}
    if b > 0 and ("SPITZE" in (u["name"] or "").upper() or (st is not None and st != st.to_integral_value())):
        return {"art": "barausgleich", "grund": "Spitze oder Bruchstück gegen Geld", "betrag": u["betrag"], "stueck": u["stueck"]}
    if b > 0:
        return {"art": "kapitalrueckzahlung", "grund": "Gutschrift ohne Abgang der Stücke", "betrag": u["betrag"]}
    if st and -b / st >= 1:
        return {"art": "bezug", "grund": "Belastung je Stück wie ein Bezugspreis", "stueck": u["stueck"],
                "kurs": f.text_dez(round(-b / st, 2)), "betrag": u["betrag"]}
    return {"art": "entgelt", "grund": "kleine Belastung je Stück", "betrag": u["betrag"]}

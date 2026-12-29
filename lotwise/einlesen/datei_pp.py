"""CSV von Portfolio Performance: eigene Exporte (ausgabe/export_pp.py) und echte PP-Exporte, deutsch und englisch.

Echte Exporte (portfolio-performance/portfolio, datatransfer/csv/exporter/CSVExporter.java, geprüft 16.12.2026): Spalten Datum, Typ,
Wert, Buchungswährung, Bruttobetrag, Währung Bruttobetrag, Wechselkurs, Gebühren, Steuern, Stück, ISIN, WKN, Ticker-Symbol,
Wertpapiername, Notiz; Trenner und Zahlen nach der Sprache von PP (`1.234,56` bzw. `1,234.56`), Datum `2024-03-12T10:31`, Typ als
Bezeichnung (Kauf/Buy …); Wert bei Abgängen und Belastungen negativ. Ein Konto-Export enthält Käufe und Verkäufe ein zweites Mal
(Kontoseite); sie werden übersprungen, damit Depot- und Kontodatei zusammen nichts doppelt buchen.
Stück sind in heutiger Stückelung (`heutig`). Art, Unterart, Stückzinsen und Einheit kommen nur aus der Kennung der eigenen Exporte
(„[lotwise art=… …]“ in der Notiz), nie aus freiem Text. Vorzeichen: eigene Exporte ohne, echte wie in PP; Widerspruch ist nicht lesbar."""
import re

from lotwise.einlesen import datei_gemeinsam as g
from lotwise.kern.ableitung import ERTRAG
from lotwise.kern.buchen import genannt, zitat
from lotwise.kern.regeln import REGELN

ALIASE = {
    "datum": ("Datum", "Date"), "zeit": ("Uhrzeit", "Time"), "typ": ("Typ", "Type"), "wert": ("Wert", "Value"),
    "waehrung": ("Buchungswährung", "Transaction Currency"), "gebuehren": ("Gebühren", "Fees"), "steuern": ("Steuern", "Taxes"),
    "stueck": ("Stück", "Shares"), "isin": ("ISIN",), "wkn": ("WKN",), "symbol": ("Ticker-Symbol", "Ticker Symbol"),
    "name": ("Wertpapiername", "Security Name"), "notiz": ("Notiz", "Note"),
    "depot": ("Depot", "Securities Account"), "konto": ("Konto", "Cash Account"),
}
TYPEN = {g.norm(x): t for t, namen in {
    "kauf": ("Kauf", "Buy"), "verkauf": ("Verkauf", "Sell"), "einlieferung": ("Einlieferung", "Delivery (Inbound)"),
    "auslieferung": ("Auslieferung", "Delivery (Outbound)"),
    "umbuchung": ("Umbuchung (Eingang)", "Umbuchung (Ausgang)", "Transfer (Inbound)", "Transfer (Outbound)"),
    "dividende": ("Dividende", "Dividend"), "zinsen": ("Zinsen", "Interest"), "gebuehren": ("Gebühren", "Fees"),
    "gebuehrenerstattung": ("Gebührenerstattung", "Fees Refund"), "steuern": ("Steuern", "Taxes"),
    "steuererstattung": ("Steuerrückerstattung", "Tax Refund"),
    "einzahlung": ("Einlage", "Deposit"), "auszahlung": ("Entnahme", "Withdrawal"), "bar": ("Zinsbelastung", "Interest Charge"),
}.items() for x in namen}
DEPOT_TYPEN = {"kauf", "verkauf", "einlieferung", "auslieferung", "umbuchung"}
VERLOREN = {
    "pp-depot": ["Ex-Tag", "Kurs", "Stückzinsen", "Einheit Prozent bei Anleihen", "bei fremden Exporten die Herkunft (Abspaltung, "
                 "Bezug, Aktien statt Dividende kommen als „Ins Depot erhalten“)", "Belege und Verlauf"],
    "pp-konto": ["Ex-Tag", "Sachdividende", "Zuordnung gekaufter Bezugsrechte zum Bezug", "Belege und Verlauf"],
}


def erkennt(kopf, daten) -> str | None:
    """'pp-depot', 'pp-konto' oder None. Echte Exporte: nach Typen; nur Käufe und Verkäufe: nach dem Vorzeichen (Konto belastet Käufe)."""
    s = g.spalten(kopf, ALIASE)
    if not {"datum", "typ", "wert"} <= set(s):
        return None
    if "depot" in s or "konto" in s:
        return "pp-depot" if "depot" in s else "pp-konto"
    zeilen = [(TYPEN.get(g.norm(w[s["typ"]])), w[s["wert"]].strip()) for _, w in daten if len(w) > max(s["typ"], s["wert"])]
    typen = {t for t, _ in zeilen}
    if typen - DEPOT_TYPEN - {None}:
        return "pp-konto"
    if {"einlieferung", "auslieferung"} & typen:
        return "pp-depot"
    vorzeichen = {(t, w.startswith("-")) for t, w in zeilen if t in ("kauf", "verkauf")}
    return "pp-konto" if ("kauf", True) in vorzeichen or ("verkauf", False) in vorzeichen else "pp-depot"


BANKKONTO = {"einzahlung", "auszahlung"}                      # auf das Bankkonto, in seiner Währung
LIQUIDATION = {"verkauf", "auslieferung"}                     # echte Depotexporte: Wert negativ
BELASTUNG = {"gebuehren", "steuern", "kauf", "auszahlung"}    # echte Kontoexporte: Wert negativ (Kauf = Kontoseite, übersprungen)


def _art(k, standard, erlaubt):
    return k["art"] if k.get("art") in erlaubt else standard


def _zeile(format, eigen):
    def zeile(w: g.Werte) -> g.Zeile:
        typ = TYPEN.get(g.norm(w.text("typ")))
        if typ is None:
            raise w.unlesbar("typ", f"Typ {zitat(w.text('typ'))} unbekannt")
        datum, zeit = w.datum("datum")
        if datum is None:
            raise w.unlesbar("datum", "Datum fehlt")
        if w.text("zeit"):
            m = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})(?::([0-9]{2}))?", w.text("zeit"))
            if not m or int(m[1]) > 23 or int(m[2]) > 59 or int(m[3] or 0) > 59:
                raise w.unlesbar("zeit", "Uhrzeit als HH:MM")
            zeit = f"{int(m[1]):02d}:{m[2]}:{m[3] or '00'}"
        if typ in BANKKONTO and format == "pp-konto":
            wert, name = w.zahl("wert"), re.sub(r" \(Konto\)$", "", w.text("konto"))
            if wert and (wert < 0) != (typ in BELASTUNG and not eigen):
                raise w.unlesbar("wert", "Vorzeichen passt nicht zum Typ")
            return g.kontozeile(w, typ, datum, wert, feld="wert", konto=name, depot=name, notiz=w.text("notiz"))
        waehrung = w.text("waehrung").upper()
        if waehrung and waehrung != "EUR":
            raise w.unlesbar("waehrung", f"Währung {genannt(waehrung)}: Lotwise bucht in Euro (bitte als Lotwise-CSV in Euro)")
        k, notiz = g.kennung_lesen(w.text("notiz")) if eigen else ({}, w.text("notiz") or None)   # Kennung nur aus eigenen Exporten
        kennung = {x: w.text(x).upper() if x == "isin" else w.text(x) for x in ("isin", "wkn", "symbol", "name") if w.text(x)}
        b, hin = {"datum": datum}, []
        if zeit and zeit != "00:00:00" and format == "pp-depot":   # PP schreibt 00:00 ohne Uhrzeit; Erträge haben keine
            b["zeit"] = zeit
        if typ == "bar" or typ in BANKKONTO or (format == "pp-konto" and typ in DEPOT_TYPEN):
            raise w.uebersprungen("Kontoseite eines Wertpapiervorgangs, der kommt mit den Depotumsätzen" if typ in DEPOT_TYPEN
                                  else "kein Wertpapiervorgang")
        if format == "pp-konto" and typ == "zinsen" and not ({"isin", "wkn"} & set(kennung)):
            raise w.uebersprungen("Zinsen ohne Wertpapier sind kein Wertpapiervorgang")
        wert = w.zahl("wert")
        if wert is None:
            raise w.unlesbar("wert", "Wert fehlt")
        for x in ("gebuehren", "steuern"):
            if (w.zahl(x) or 0) < 0 and not (eigen and x == "steuern" and typ in ("verkauf", "dividende", "zinsen")):   # Erstattung
                raise w.unlesbar(x, "negativ; Gebühren und Steuern stehen ohne Vorzeichen")
        geb, st = w.zahl("gebuehren") or 0, w.zahl("steuern") or 0
        negativ = typ in (LIQUIDATION if format == "pp-depot" else BELASTUNG)
        if wert and (wert < 0) != (negativ and not eigen):
            raise w.unlesbar("wert", "Vorzeichen passt nicht zum Typ" + (" (der eigene Export schreibt Beträge ohne Vorzeichen)"
                                                                         if eigen else ""))
        wert = abs(wert)
        if format == "pp-depot":
            _depot(w, typ, k, b, hin, w.zahl("stueck"), wert, geb, st)
        else:
            _konto(w, typ, k, b, hin, wert, geb, st, kennung)
        if notiz:
            b["notiz"] = notiz
        depot = w.text("depot") or re.sub(r" \(Konto\)$", "", w.text("konto")) or None
        return g.Zeile(0, buchung=b, kennung=kennung, depot=depot, heutig=True, hinweise=hin)
    return zeile


def _depot(w, typ, k, b, hin, stueck, wert, geb, st):
    if typ == "umbuchung":
        raise w.unlesbar("typ", "Übertrag zwischen Depots: bitte als „Ins Depot erhalten“ oder „Aus dem Depot abgegeben“ eintragen")
    if typ not in DEPOT_TYPEN:
        raise w.unlesbar("typ", "gehört in die Kontoumsätze")
    if stueck is None:
        raise w.unlesbar("stueck", "Stück fehlt")
    art = {"kauf": "kauf", "verkauf": _art(k, "verkauf", ("verkauf", "rueckgabe", "rueckzahlung", "knockout")),
           "einlieferung": _art(k, "einlieferung", ("einlieferung", "wahldividende", "bezug")), "auslieferung": "auslieferung"}[typ]
    if typ == "einlieferung" and k.get("art") == "abspaltung":
        hin.append("Abspaltung kommt als „Ins Depot erhalten“ (Mutterpapier und Steuer fehlen im Format)")
    b.update(art=art, stueck=float(stueck))
    if k.get("einheit") == "prozent":
        b["einheit"] = "prozent"
    if typ in ("einlieferung", "auslieferung") and k.get("offen"):
        hin.append("Kaufpreis fehlt: Lotwise nimmt den Marktwert am Tag")
    else:
        b["netto"] = float(wert)
        if typ in ("einlieferung", "auslieferung") and not wert:
            hin.append("Wert 0: Kaufpreis bzw. Erlös 0")
    if geb:
        b["gebuehren"] = float(geb)
    if st:
        b["steuern"] = float(st)
    if k.get("eq") in ("abrechnung", "steuer", "konto", "rechnerisch", "nennwert", "marktwert", "eigen") and b["art"] in \
            ("kauf", "einlieferung", "wahldividende", "bezug", "abspaltung"):
        b["einstand_quelle"] = k["eq"]
    if k.get("stz") and art in ("kauf", "verkauf", "rueckgabe"):
        if not str(k["stz"]).isdigit():
            raise w.unlesbar("notiz", "Kennung stz ungültig")
        b["stueckzinsen"] = int(k["stz"]) / 100


def _konto(w, typ, k, b, hin, wert, geb, st, kennung):
    papier = bool({"isin", "wkn"} & set(kennung))
    unterart = k.get("unterart")
    if typ in ("dividende", "zinsen"):
        if not papier:
            raise w.unlesbar("isin", "Ertrag ohne Wertpapier")
        art = _art(k, "dividende" if typ == "dividende" else "kupon", ERTRAG)
        b.update(art=art, netto=float(wert))
        if st:
            b["steuern"] = float(st)
        if geb:
            b["gebuehren"] = float(geb)
        b["brutto"] = float(wert + st + geb)
    elif typ in ("steuern", "steuererstattung"):
        vz = -1 if typ == "steuern" else 1
        art = _art(k, "steuer", ("steuer", "vorabpauschale", "thesaurierung"))
        if art != "steuer":   # Steuer ohne Ertrag: brutto 0, die Steuer ist der Betrag
            b.update(art=art, brutto=0.0, steuern=float(-vz * wert), netto=float(vz * wert))
        else:
            b.update(art=art, netto=float(vz * wert))
            if not papier and not unterart:
                if vz < 0:
                    raise w.unlesbar("isin", "Steuer ohne Wertpapier: Lotwise kennt sie nur als Erstattung")
                unterart = "steuererstattung_sonst"
                hin.append("Erstattung ohne Wertpapier als „steuererstattung_sonst“ eingeordnet")
    else:   # Gebühren und Erstattungen, negative Erträge (Kennung)
        vz = -1 if typ == "gebuehren" else 1
        art = _art(k, "gebuehr", set(REGELN) if vz < 0 else {"gebuehr"})
        b.update(art=art, netto=float(vz * wert))
        if art == "bezugsrecht":
            hin.append("Gekaufte Bezugsrechte: Zuordnung zum Bezug (gehört zu) fehlt im Format")
        elif art != "gebuehr":
            hin.append("Negativer Ertrag (Rückbelastung): nur der Nettobetrag steht im Format")
        if art == "gebuehr" and not papier and not unterart:
            unterart = "depotentgelt" if vz < 0 else "entgelt_erstattung_depot"
            hin.append("Gebühr ohne Wertpapier als „" + unterart + "“ eingeordnet")
    if unterart:
        b["unterart"] = unterart


def zeilen(kopf, daten, format, optionen=None):
    eigen = bool({"depot", "konto"} & set(g.spalten(kopf, ALIASE)))   # eigener Export: immer Dezimalkomma, Beträge ohne Vorzeichen
    return g.zeilen_lesen(kopf, daten, ALIASE, _zeile(format, eigen), optionen, dezimal="komma" if eigen else None,
                          zahlen=("wert", "gebuehren", "steuern", "stueck"), daten_spalten=("datum",))

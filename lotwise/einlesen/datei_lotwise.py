"""Lotwise-CSV: eine Zeile je Vorgang, alle Buchungsarten, Spalten deutsch oder englisch.

Pflicht: Datum, Art, ISIN oder WKN (außer Gebühr/Steuer ohne Papier), Stück (Zu- und Abgänge), Betrag oder Kurs. Alles andere ist
freiwillig. Betrag = netto in Euro wie in der App (Zugang: Einstand mit Gebühren; Abgang: Gutschrift; Ertrag, Gebühr, Steuer:
Anlegersicht, Belastung negativ). Fehlt der Betrag, gilt Stück × Kurs (in Fremdwährung geteilt durch den Devisenkurs, Fremdwährung
je Euro) plus bzw. minus Gebühren, Steuern und Stückzinsen. Stück in der Stückelung am Datum; Splits sind eigene Zeilen.
Einzahlungen und Auszahlungen gehören auf ein Bankkonto (Spalte Konto): Datum, Art, Betrag in der Währung des Kontos, Währung, Notiz.
Zahlen mit Komma oder Punkt, Datum JJJJ-MM-TT oder TT.MM.JJJJ (TT/MM/JJJJ wird gefragt, wenn mehrdeutig)."""
import re
from decimal import Decimal

from lotwise.einlesen import datei_gemeinsam as g
from lotwise.kern.ableitung import ABGANG, ZUGANG, netto_soll
from lotwise.kern.buchen import genannt, zitat
from lotwise.kern.regeln import REGELN

BEISPIEL = ("Beispiel", "Example")   # Notiz der Vorlagenzeilen: werden nie importiert
# kanonisch -> (deutsch, englisch, weitere Schreibweisen); Reihenfolge = Spalten der Vorlage und des Exports
SPALTEN = {
    "datum": ("Datum", "date", ()),
    "zeit": ("Uhrzeit", "time", ("zeit",)),
    "art": ("Art", "type", ("buchungsart", "typ")),
    "isin": ("ISIN", "isin", ()),
    "wkn": ("WKN", "wkn", ()),
    "name": ("Papiername", "name", ("wertpapier", "wertpapiername", "security name")),
    "stueck": ("Stück", "shares", ("stueck", "anzahl", "quantity", "nominal")),
    "einheit": ("Einheit", "unit", ()),
    "kurs": ("Kurs", "price", ("unit price",)),
    "kurs_waehrung": ("Währung", "currency", ("waehrung", "kurswährung")),
    "devisenkurs": ("Devisenkurs", "fx_rate", ("wechselkurs", "exchange rate")),
    "brutto": ("Brutto", "gross", ("kurswert",)),
    "stueckzinsen": ("Stückzinsen", "accrued_interest", ("stueckzinsen",)),
    "gebuehren": ("Gebühren", "fees", ("gebuehren", "fee")),
    "steuern": ("Steuern", "taxes", ("tax",)),
    "netto": ("Betrag", "amount", ("netto",)),
    "ex_tag": ("Ex-Tag", "ex_date", ("ex tag", "extag")),
    "unterart": ("Unterart", "subtype", ()),
    "verhaeltnis": ("Verhältnis", "ratio", ("verhaeltnis",)),
    "gegen": ("Gegenpapier", "counter_isin", ("gegen isin",)),
    "einstand_quelle": ("Einstandsquelle", "cost_basis_source", ("einstand quelle",)),
    "datum_von": ("Datum von", "date_from", ("eingang frühestens",)),
    "datum_bis": ("Datum bis", "date_to", ("eingang spätestens",)),
    "beleg_erwartet": ("Beleg erwartet", "receipt_expected", ()),
    "depot": ("Depot", "account", ("depotname",)),
    "konto": ("Konto", "cash_account", ("bankkonto", "verrechnungskonto")),
    "notiz": ("Notiz", "note", ("notes", "comment")),
    "betrag_fw_brutto": ("Brutto Fremdwährung", "gross_fx", ()),
    "betrag_fw_netto": ("Betrag Fremdwährung", "amount_fx", ()),
    "waehrung_fw": ("Fremdwährung", "fx_currency", ()),
    "fx_quelle": ("Devisenkurs aus", "fx_source", ()),
    "abweichung": ("Abweichung bestätigt", "mismatch_confirmed", ("abweichung",)),
}
ALIASE = {k: (de, en, *mehr) for k, (de, en, mehr) in SPALTEN.items()}
ZAHLEN = ("stueck", "kurs", "devisenkurs", "brutto", "stueckzinsen", "gebuehren", "steuern", "netto", "betrag_fw_brutto", "betrag_fw_netto")
DATEN = ("datum", "ex_tag", "datum_von", "datum_bis")
ART_EN = {"kauf": "buy", "einlieferung": "delivery_in", "wahldividende": "scrip_dividend", "bezug": "rights_issue",
          "abspaltung": "spin_off", "verkauf": "sell", "rueckgabe": "redemption", "rueckzahlung": "repayment", "knockout": "knock_out",
          "auslieferung": "delivery_out", "dividende": "dividend", "ausschuettung": "distribution", "kupon": "coupon",
          "kapitalrueckzahlung": "return_of_capital", "bezugsrecht": "subscription_rights", "sachdividende": "dividend_in_kind",
          "vorabpauschale": "advance_lump_sum", "thesaurierung": "accumulation", "split": "split", "kennungswechsel": "exchange",
          "gebuehr": "fee", "steuer": "tax", "einzahlung": "deposit", "auszahlung": "withdrawal"}
BANKKONTO = ("einzahlung", "auszahlung")     # keine Buchung im Depot, sondern auf einem Bankkonto (einlesen/kontobuchungen.py)
WERTE = {   # Auswahlfelder: Wert in der App -> englisch
    "einheit": {"stueck": "shares", "prozent": "percent"},
    "einstand_quelle": {"abrechnung": "statement", "steuer": "tax", "konto": "account", "rechnerisch": "calculated",
                        "nennwert": "nominal", "marktwert": "market", "eigen": "own"},
    "fx_quelle": {"beleg": "receipt", "ezb": "ecb"},
}
JA, NEIN = ("ja", "yes", "true", "1", "x", "wahr"), ("nein", "no", "false", "0", "falsch")


def _arten():
    aus = {}
    for art, r in REGELN.items():
        for name in (art, r.beschriftung, ART_EN[art], ART_EN[art].replace("_", " ")):
            aus[g.norm(name)] = art
    aus.update({name: art for art in BANKKONTO for name in (art, ART_EN[art])})
    aus.update({"eingang": "einlieferung", "ausgang": "auslieferung", "gebühr": "gebuehr", "rückgabe": "rueckgabe",
                "rückzahlung": "rueckzahlung", "ausschüttung": "ausschuettung", "kapitalrückzahlung": "kapitalrueckzahlung",
                "knock-out": "knockout", "umtausch": "kennungswechsel"})
    return aus


ARTEN = _arten()
AUSWAHL = {feld: {g.norm(x): wert for wert, en in werte.items() for x in (wert, en)} for feld, werte in WERTE.items()}
AUSWAHL["einheit"]["%"] = "prozent"


def _verhaeltnis(w):
    m = re.fullmatch(r"([0-9]{1,7})\s*(?::|für|fuer|for|zu|to)\s*([0-9]{1,7})", w.text("verhaeltnis"), re.I)
    if not m or not int(m[1]) or not int(m[2]):
        raise w.unlesbar("verhaeltnis", "Verhältnis als „2 für 1“ (neue für alte Stücke)")
    return int(m[1]), int(m[2])


def _ja_nein(w, k):
    t = g.norm(w.text(k))
    if t in JA or t in NEIN:
        return t in JA
    raise w.unlesbar(k, "ja oder nein")


def zeile(w: g.Werte) -> g.Zeile:
    if g.kennung_lesen(w.text("notiz"))[0].get("beispiel"):
        raise w.uebersprungen("Beispielzeile der Vorlage (löschen oder eigene Zeile eintragen)")
    art = ARTEN.get(g.norm(w.text("art")))
    if art is None:
        raise w.unlesbar("art", f"Art {zitat(w.text('art'))} unbekannt")
    if art in BANKKONTO:
        return g.kontozeile(w, art, w.datum("datum")[0], w.zahl("netto"), feld="netto", konto=w.text("konto"), depot=w.text("depot"), notiz=w.text("notiz"))
    regel, b, hin = REGELN[art], {"art": art}, []
    b["datum"], zeit = w.datum("datum")
    if b["datum"] is None:
        raise w.unlesbar("datum", "Datum fehlt")
    if w.text("zeit"):
        m = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})(?::([0-9]{2}))?", w.text("zeit"))
        if not m or int(m[1]) > 23 or int(m[2]) > 59 or int(m[3] or 0) > 59:
            raise w.unlesbar("zeit", "Uhrzeit als HH:MM:SS")
        b["zeit"] = f"{int(m[1]):02d}:{m[2]}:{m[3] or '00'}"
    elif zeit:
        b["zeit"] = zeit
    if "zeit" not in regel.pflicht + regel.erlaubt:   # Erträge, Gebühren, Maßnahmen haben keine Uhrzeit
        b.pop("zeit", None)
    for k in ("ex_tag", "datum_von", "datum_bis"):
        if w.text(k):
            b["kaufdatum" if k == "ex_tag" and art == "einlieferung" else k] = w.datum(k)[0]
    zahlen = {k: w.zahl(k) for k in ZAHLEN}
    for k in ZAHLEN:
        if zahlen[k] is not None and not (k in ("gebuehren", "steuern", "stueckzinsen") and zahlen[k] == 0):   # 0 = nicht genannt
            b[k] = float(zahlen[k])
    for k in ("kurs_waehrung", "unterart", "waehrung_fw", "notiz"):
        if w.text(k):
            b[k] = w.text(k).upper() if k in ("kurs_waehrung", "waehrung_fw") else w.text(k)
    for k, werte in AUSWAHL.items():
        if w.text(k):
            if g.norm(w.text(k)) not in werte:
                raise w.unlesbar(k, "erlaubt: " + ", ".join(WERTE[k]))
            b[k] = werte[g.norm(w.text(k))]
    if w.text("beleg_erwartet"):
        b["beleg_erwartet"] = _ja_nein(w, "beleg_erwartet")
    if w.text("verhaeltnis"):
        b["verh_z"], b["verh_n"] = _verhaeltnis(w)
    if w.text("abweichung") and _ja_nein(w, "abweichung"):
        b["_abweichung"] = True
    if art in ZUGANG + ABGANG and "stueck" not in b and "stueck" in regel.pflicht:
        raise w.unlesbar("stueck", "Stück fehlt")
    if art in ZUGANG + ABGANG:
        if (zahlen["netto"] or 0) < 0 or (zahlen["brutto"] or 0) < 0:
            raise w.unlesbar("netto", "negativ; Käufe, Verkäufe und Ein- und Ausgänge stehen ohne Vorzeichen")
        # Steuererstattung beim Verkauf: nur mit Betrag und Brutto, dann belegt der Satz das Vorzeichen (buchen.aus_api prüft ihn)
        erstattung = art in ABGANG and zahlen["netto"] is not None and zahlen["brutto"] is not None
        for k in ("gebuehren", "steuern", "stueckzinsen"):
            if (zahlen[k] or 0) < 0 and not (k == "steuern" and erstattung):
                raise w.unlesbar(k, "negativ; Gebühren, Steuern und Stückzinsen stehen bei Käufen und Verkäufen ohne Vorzeichen")
    if b.get("netto") is None and zahlen["brutto"] is not None and art not in ("abspaltung", "wahldividende"):
        b["netto"] = float(_netto(art, zahlen["brutto"], b))
    if "netto" in regel.pflicht and b.get("netto") is None and (zahlen["kurs"] is None or art not in ZUGANG + ABGANG):
        raise w.unlesbar("netto", "Betrag oder Kurs fehlt")
    kennung = {k: w.text(k) for k in ("isin", "wkn", "name") if w.text(k)}
    if "isin" in kennung:
        kennung["isin"] = kennung["isin"].upper()
    if not ({"isin", "wkn"} & set(kennung)) and "isin" in regel.pflicht:
        raise w.unlesbar("isin", "ISIN oder WKN fehlt")
    gegen = {"isin": w.text("gegen").upper()} if w.text("gegen") else None
    if b.get("kurs_waehrung"):
        kennung["waehrung"] = b["kurs_waehrung"]
    return g.Zeile(0, buchung=b, kennung=kennung, gegen=gegen, depot=w.text("depot") or None, hinweise=hin)


def _d(x):
    return Decimal(0) if x is None else Decimal(repr(x)) if isinstance(x, float) else Decimal(x)


def _netto(art, brutto, b):
    ct = lambda k: int(_d(b.get(k)) * 100)
    return Decimal(netto_soll(art, int(_d(brutto) * 100), ct("gebuehren"), ct("steuern"), ct("stueckzinsen"))) / 100


ABGLEICH = ("kauf", "verkauf", "rueckgabe", "rueckzahlung", "knockout")


def ergaenzen(b, papier, optionen, nr=None) -> list:
    """Was nur mit dem Papier entscheidbar ist (stapel.py, nach dem Finden des Papiers): Einheit bei Anleihen, Währung des Kurses,
    Netto aus Stück × Kurs und der Abgleich von Betrag und Kurs. Mehrdeutiges wird gefragt (g.Unlesbar mit frage). Gibt Hinweise.
    optionen.betraege: der eigene Betrag je Zeile (nr); er gilt nur, wo der Betrag der Datei fraglich ist."""
    optionen, hin, art = optionen or {}, [], b["art"]
    eigen = (optionen.get("betraege") or {}).get(str(nr))
    pw, part = (papier or {}).get("waehrung"), (papier or {}).get("art")
    handel = art in ZUGANG + ABGANG
    if handel and "einheit" not in b and b.get("stueck") is not None:
        kurs_um_100 = b.get("kurs") is not None and 50 <= b["kurs"] <= 150 and b["stueck"] >= 1000
        if part == "Anleihe" or kurs_um_100:
            if not optionen.get("einheit"):
                raise g.Unlesbar("Anleihe? Einheit fehlt (Kurs in Prozent vom Nennwert oder je Stück?)", spalte="Einheit",
                                 frage="einheit", beispiel=f"{b['stueck']:.10g} zu {b.get('kurs', '–')}")
            b["einheit"] = optionen["einheit"]
    if (b.get("kurs") is not None or b.get("devisenkurs") is not None) and not b.get("kurs_waehrung"):
        if b.get("devisenkurs") is not None or (pw and pw != "EUR"):
            antwort = optionen.get("waehrung")
            if not antwort:
                raise g.Unlesbar("Währung des Kurses fehlt" + (f" (Papier in {genannt(pw)})" if pw and pw != "EUR" else " (Devisenkurs ohne Währung)"),
                                 spalte="Währung", frage="waehrung", beispiel=pw or "Devisenkurs")
            if antwort == "eur":
                if b.get("devisenkurs") is not None:
                    raise g.Unlesbar("Devisenkurs bei einem Kurs in Euro", spalte="Devisenkurs")
                b["kurs_waehrung"] = "EUR"
            else:
                if not pw or pw == "EUR":
                    raise g.Unlesbar("Währung des Papiers unbekannt oder Euro", spalte="Währung")
                b["kurs_waehrung"] = pw
    if not (handel and b.get("kurs") is not None and b.get("stueck") is not None):
        return hin
    kw = _d(b["stueck"]) * _d(b["kurs"]) / (100 if b.get("einheit") == "prozent" else 1)
    fremd = b.get("kurs_waehrung", "EUR") != "EUR"
    if fremd:
        if not b.get("devisenkurs"):
            if b.get("netto") is None:
                raise g.Unlesbar(f"Kurs in {genannt(b['kurs_waehrung'])}: Betrag in Euro oder Devisenkurs angeben", spalte="Devisenkurs")
            if eigen is not None:
                b["netto"] = float(eigen)
                b.pop("brutto", None)
            elif optionen.get("betrag_kurs") != "betrag":
                raise g.Unlesbar(f"Kurs in {genannt(b['kurs_waehrung'])} ohne Devisenkurs: ist der Betrag in Euro?", spalte="Betrag",
                                 frage="betrag_kurs", beispiel=f"{b['netto']:.2f}", betraege={"betrag": f"{b['netto']:.2f}", "errechnet": None})
            return hin
        kw = kw / _d(b["devisenkurs"])
    brutto = g.runde_ct(kw)
    if b.get("netto") is None:
        b.setdefault("brutto", float(brutto))
        b["netto"] = float(_netto(art, b["brutto"], b))
        hin.append("Betrag aus Stück × Kurs gerechnet")
        return hin
    if art not in ABGLEICH:
        return hin
    st = _d(b.get("gebuehren")) + _d(b.get("steuern"))
    ohne = lambda netto: _d(netto) - st - _d(b.get("stueckzinsen")) if art == "kauf" else _d(netto) + st - _d(b.get("stueckzinsen"))        # noqa: E731
    impl = _d(b["brutto"]) if b.get("brutto") is not None else ohne(b["netto"])
    toleranz = brutto * Decimal("0.01") if fremd else max(Decimal("0.05"), brutto * Decimal("0.001"))
    if abs(impl - brutto) > toleranz:
        betraege = {"betrag": f"{b['netto']:.2f}", "errechnet": f"{_netto(art, float(brutto), b):.2f}"}
        if eigen is not None and abs(impl - brutto) <= brutto * Decimal("0.01"):
            if abs(ohne(eigen) - brutto) > brutto * Decimal("0.01"):
                raise g.Unlesbar(f"Dein Betrag weicht um mehr als 1 % von Stück × Kurs ab ({betraege['errechnet']})", spalte="Betrag",
                                 frage="betrag_kurs", beispiel=betraege["betrag"], betraege=betraege)
            b["netto"] = float(eigen)
            b.pop("brutto", None)
            hin.append("Betrag von dir genannt")
            return hin
        if abs(impl - brutto) > brutto * Decimal("0.01"):   # mehr als 1 %: nie pauschal per Antwort, je Zeile prüfen
            raise g.Unlesbar(f"Betrag weicht um mehr als 1 % von Stück × Kurs ab ({brutto} ± Gebühren, Steuern, Stückzinsen): "
                             "bitte Zeile prüfen", spalte="Betrag")
        if optionen.get("betrag_kurs") == "errechnet":
            b["brutto"], b["netto"] = float(brutto), float(betraege["errechnet"])
            hin.append("Betrag aus Stück × Kurs gerechnet")
        elif optionen.get("betrag_kurs") != "betrag":
            raise g.Unlesbar(f"Betrag passt nicht ganz zu Stück × Kurs ({brutto} ± Gebühren, Steuern, Stückzinsen)", spalte="Betrag",
                             frage="betrag_kurs", beispiel=betraege["betrag"], betraege=betraege)
    return hin


def zeilen(kopf, daten, optionen=None):
    return g.zeilen_lesen(kopf, daten, ALIASE, zeile, optionen, zahlen=ZAHLEN, daten_spalten=DATEN)


def erkennt(kopf, daten=None) -> bool:
    """Datum, Art und ISIN oder WKN; ohne Kennungsspalte nur, wenn alle Zeilen ohne Papier auskommen (Gebühr,
    Steuer, Einzahlung, Auszahlung) und einen Betrag haben."""
    sp = g.spalten(kopf, ALIASE)
    s = set(sp)
    if {"datum", "art"} <= s and bool({"isin", "wkn"} & s):
        return True
    if not ({"datum", "art", "netto"} <= s) or not daten:
        return False
    zeilen = [z for _, z in daten if any((x or "").strip() for x in z)]     # daten: [(Zeilennummer, Werte)]
    ohne = {*BANKKONTO, *(art for art, r in REGELN.items() if r.gruppe == "konto")}
    return bool(zeilen) and all(len(z) > sp["art"] and ARTEN.get(g.norm(z[sp["art"]])) in ohne for z in zeilen)

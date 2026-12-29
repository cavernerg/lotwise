"""CSV von Wealthfolio: eigener Export (ausgabe/export_wealthfolio.py) und echter Export von Wealthfolio.

Echter Export (wealthfolio/wealthfolio, crates/core/src/exports/service/accounts.rs und ActivityDetails in activities_model.rs,
geprüft 16.12.2026): Spalten camelCase (id, accountId, symbol, activityType, subtype, status, date, quantity, unitPrice, currency,
fee, tax, amount, comment, fxRate, …, accountName, assetSymbol, assetName …), `symbol` ist die interne Kennung des Papiers, Datum
RFC 3339 in UTC (wird in die Zeitzone der App umgerechnet, sonst fiele ein Kauf am Morgen auf den Vortag), Zahlen mit Punkt.
Eine ISIN gibt es dort nicht: das Papier wird über eine ISIN-förmige Kennung oder das Symbol gefunden.
Stück stehen in der Stückelung am Tag; ein Split ist eine Zeile SPLIT mit dem Verhältnis in `amount` (docs/activities/
activity-types.md, geprüft 17.12.2026: „SPLIT uses amount as a ratio“; Lots tragen `split_ratio`, positions_model.rs apply_split).
`amount` ist laut derselben Datei der endgültige Geldbetrag; gebucht wird Stück × Preis ± Gebühr und Steuer, eine Abweichung
steht als Hinweis an der Zeile. Status VOID und DRAFT werden übersprungen, Dividenden in Stücken (DRIP, DIVIDEND_IN_KIND) sind
keine Bardividende. Mit `;` als Trenner (in Excel gespeichert) wird das Zahlenformat erkannt bzw. gefragt, sonst gilt der Punkt.
Art, Unterart, Stückzinsen, Einheit und Verhältnis kommen nur aus der Kennung der eigenen Exporte („[lotwise …]“ in notes)."""
import datetime as dt
import re
import zoneinfo
from decimal import Decimal
from fractions import Fraction

from lotwise.einlesen import datei_gemeinsam as g
from lotwise.kern.ableitung import ERTRAG
from lotwise.kern.buchen import genannt, zitat
from lotwise.kern.regeln import REGELN

ALIASE = {
    "datum": ("date",), "typ": ("activityType",), "subtyp": ("subtype",), "status": ("status",), "stueck": ("quantity",),
    "preis": ("unitPrice",), "waehrung": ("currency",), "gebuehr": ("fee",), "steuer": ("tax",), "betrag": ("amount",),
    "isin": ("isin",), "symbol": ("symbol",), "asset_symbol": ("assetSymbol",), "name": ("assetName",),
    "notiz": ("notes", "comment"), "depot": ("account", "accountName"),
}
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
VERLOREN = ["ISIN (echte Exporte, Papier über das Symbol)", "Uhrzeit", "Ex-Tag", "Umtausch (Wealthfolio kennt ihn nicht)",
            "bei fremden Exporten Art der Abgänge (Knock-out, Rückzahlung, Rückgabe kommen als Verkauf), Herkunft der Eingänge, "
            "Stückzinsen, Einheit Prozent", "Sachdividende", "bei negativen Erträgen Brutto und Steuer",
            "bei Vorab-Steuer und Wiederanlage im Fonds das Brutto", "Belege und Verlauf"]
BANKKONTO = {"DEPOSIT": "einzahlung", "WITHDRAWAL": "auszahlung"}
OHNE_PAPIER = ("ADJUSTMENT", "UNKNOWN", "TRANSFER_IN", "TRANSFER_OUT")
IN_STUECKEN = ("DRIP", "DIVIDEND_IN_KIND", "STAKING_REWARD")


def erkennt(kopf) -> bool:
    return {"datum", "typ", "stueck"} <= set(g.spalten(kopf, ALIASE))


def _datum(w, zone):
    t = w.text("datum")
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", t):
        return w.datum("datum")[0]
    try:
        z = dt.datetime.fromisoformat(t.replace("Z", "+00:00"))
        d = (z.astimezone(zone) if z.tzinfo else z).date()
    except (ValueError, OverflowError):
        raise w.unlesbar("datum", f"{zitat(t[:40])} ist kein Datum") from None
    if not 1900 <= d.year <= 2199:
        raise w.unlesbar("datum", "Jahr außerhalb 1900 bis 2199")
    return d.isoformat()


def _art(k, standard, erlaubt):
    return k["art"] if k.get("art") in erlaubt else standard


def _verhaeltnis(w, k, betrag):
    if k.get("verh") and re.fullmatch(r"[0-9]{1,7}:[0-9]{1,7}", k["verh"]):
        z, n = map(int, k["verh"].split(":"))
    else:
        if betrag is None or betrag <= 0:
            raise w.unlesbar("betrag", "Split ohne Verhältnis in amount")
        f = Fraction(betrag).limit_denominator(1000)
        if abs(f - Fraction(betrag)) > Fraction(1, 10**9) * f:
            raise w.unlesbar("betrag", f"Verhältnis {betrag} lässt sich nicht als ganze Zahlen schreiben")
        z, n = f.numerator, f.denominator
    if not 0 < z <= 10**6 or not 0 < n <= 10**6:
        raise w.unlesbar("betrag", "Verhältnis außerhalb 1 bis 1.000.000")
    return z, n


def _zeile(zone, eigen):
    def zeile(w: g.Werte) -> g.Zeile:
        typ, status = w.text("typ").upper(), w.text("status").upper()
        if status in ("VOID", "DRAFT"):
            raise w.uebersprungen(f"Status {status}")
        datum = _datum(w, zone)
        if typ in BANKKONTO:
            q, preis, betrag = (w.zahl(x) for x in ("stueck", "preis", "betrag"))
            betrag = q * preis if betrag is None and q is not None and preis is not None else betrag
            return g.kontozeile(w, BANKKONTO[typ], datum, betrag, feld="betrag", konto=w.text("depot"), depot=w.text("depot"), notiz=w.text("notiz"),
                                hinweise=["Gebühr und Steuer der Zahlung stehen nicht in Lotwise"] if w.zahl("gebuehr") or w.zahl("steuer") else ())
        if typ in OHNE_PAPIER and not (w.text("symbol") or w.text("isin") or w.text("asset_symbol")):
            raise w.uebersprungen("kein Wertpapiervorgang")
        waehrung = w.text("waehrung").upper()
        if waehrung and waehrung != "EUR":
            raise w.unlesbar("waehrung", f"Währung {genannt(waehrung)}: Lotwise bucht in Euro (bitte als Lotwise-CSV in Euro)")
        k, notiz = g.kennung_lesen(w.text("notiz")) if eigen else ({}, w.text("notiz") or None)   # Kennung nur aus eigenen Exporten
        q, preis, geb, st, betrag = (w.zahl(x) for x in ("stueck", "preis", "gebuehr", "steuer", "betrag"))
        for x, v in (("gebuehr", geb), ("steuer", st)):
            if v is not None and v < 0 and not (eigen and x == "steuer" and typ in ("SELL", "DIVIDEND", "INTEREST")):   # Erstattung
                raise w.unlesbar(x, "negativ; Gebühr und Steuer stehen ohne Vorzeichen")
        geb, st = geb or Decimal(0), st or Decimal(0)
        b, hin, kennung = {"datum": datum}, [], {}
        for x in ("isin", "symbol"):
            if ISIN.fullmatch(w.text(x).upper()):
                kennung["isin"] = w.text(x).upper()
                break
        else:
            if w.text("asset_symbol") or w.text("symbol"):
                kennung["symbol"] = w.text("asset_symbol") or w.text("symbol")
        if w.text("name"):
            kennung["name"] = w.text("name")
        papier = bool(kennung.get("isin") or kennung.get("symbol"))
        if typ == "SPLIT":
            b["art"] = "split"
            b["verh_z"], b["verh_n"] = _verhaeltnis(w, k, betrag)
        elif typ in ("BUY", "SELL", "TRANSFER_IN", "TRANSFER_OUT"):
            _handel(w, typ, k, b, hin, q, preis, geb, st, betrag)
        else:
            summe = betrag if betrag is not None else (q * preis if q is not None and preis is not None else None)
            if summe is None:
                raise w.unlesbar("betrag", "amount fehlt")
            _ertrag(w, typ, k, b, hin, abs(summe), geb, st, papier)
        if notiz:
            b["notiz"] = notiz
        return g.Zeile(0, buchung=b, kennung=kennung, depot=w.text("depot") or None, hinweise=hin)
    return zeile


def _handel(w, typ, k, b, hin, q, preis, geb, st, betrag):
    if q is None or q <= 0:
        raise w.unlesbar("stueck", "Stück fehlt oder nicht größer 0")
    b["stueck"] = float(q)
    if k.get("einheit") == "prozent":
        b["einheit"] = "prozent"
    stz = Decimal(int(k["stz"])) / 100 if str(k.get("stz") or "").isdigit() else Decimal(0)
    if typ in ("BUY", "SELL"):
        b["art"] = "kauf" if typ == "BUY" else _art(k, "verkauf", ("verkauf", "rueckgabe", "rueckzahlung", "knockout"))
        if preis is None:
            if betrag is None:
                raise w.unlesbar("preis", "unitPrice und amount fehlen")
            netto = abs(betrag)
            hin.append("ohne unitPrice: Netto = amount (endgültiger Geldbetrag laut Wealthfolio)")
        else:
            if preis < 0:
                raise w.unlesbar("preis", "unitPrice negativ")
            wert = g.runde_ct(q * preis)
            b.update(kurs=float(preis), kurs_waehrung="EUR", brutto=float(wert - stz))
            netto = wert + geb + st if typ == "BUY" else wert - geb - st
            if betrag is not None and abs(abs(betrag) - netto) > Decimal("0.01"):
                hin.append(f"amount {abs(betrag)} weicht von Stück × Preis ± Gebühr und Steuer ({netto}) ab; "
                           "gebucht wird der gerechnete Betrag")
        if stz and b["art"] in ("kauf", "verkauf", "rueckgabe"):
            b["stueckzinsen"] = float(stz)
    else:
        zu = typ == "TRANSFER_IN"
        b["art"] = _art(k, "einlieferung", ("einlieferung", "wahldividende", "bezug")) if zu else "auslieferung"
        if zu and k.get("art") == "abspaltung":
            hin.append("Abspaltung kommt als „Ins Depot erhalten“ (Mutterpapier und Steuer fehlen im Format)")
        if k.get("offen"):
            hin.append("Kaufpreis fehlt: Lotwise nimmt den Marktwert am Tag")
            netto = None
        elif preis is None and betrag is None:
            raise w.unlesbar("preis", "unitPrice und amount fehlen")
        else:
            netto = g.runde_ct(q * preis) if preis is not None else abs(betrag)
            if not netto:
                hin.append("Wert 0: Kaufpreis bzw. Erlös 0")
    if k.get("eq") in ("abrechnung", "steuer", "konto", "rechnerisch", "nennwert", "marktwert", "eigen") and b["art"] in \
            ("kauf", "einlieferung", "wahldividende", "bezug", "abspaltung"):
        b["einstand_quelle"] = k["eq"]
    if netto is not None:
        b["netto"] = float(netto)
    if geb:
        b["gebuehren"] = float(geb)
    if st:
        b["steuern"] = float(st)


def _ertrag(w, typ, k, b, hin, summe, geb, st, papier):
    sub = w.text("subtyp").upper()
    unterart = k.get("unterart")
    if typ in ("DIVIDEND", "INTEREST"):
        if sub in IN_STUECKEN:
            raise w.unlesbar("subtyp", f"{sub}: Ertrag in Stücken, keine Bardividende (bitte als Aktien statt Dividende bzw. "
                                       "Dividende und Kauf in der Lotwise-CSV)")
        if not papier:
            raise w.uebersprungen("Zinsen ohne Wertpapier sind kein Wertpapiervorgang")
        standard = "kupon" if typ == "INTEREST" else "kapitalrueckzahlung" if sub == "RETURN_OF_CAPITAL" else "dividende"
        b.update(art=_art(k, standard, ERTRAG), brutto=float(summe))
        if st:
            b["steuern"] = float(st)
        if geb:
            b["gebuehren"] = float(geb)
        b["netto"] = float(summe - st - geb)
    elif typ in ("TAX", "FEE", "CREDIT"):
        vz = 1 if typ == "CREDIT" else -1
        if typ == "CREDIT" and k.get("art") not in ("steuer", "gebuehr", "vorabpauschale", "thesaurierung"):
            raise w.unlesbar("typ", "Gutschrift: Steuer- oder Gebührenerstattung? Bitte als Lotwise-CSV")
        erlaubt = {"TAX": ("steuer", "vorabpauschale", "thesaurierung"), "FEE": set(REGELN),
                   "CREDIT": ("steuer", "gebuehr", "vorabpauschale", "thesaurierung")}[typ]
        art = _art(k, {"TAX": "steuer", "FEE": "gebuehr", "CREDIT": None}[typ], erlaubt)
        if art in ("vorabpauschale", "thesaurierung"):
            b.update(art=art, brutto=0.0, steuern=float(-vz * summe), netto=float(vz * summe))
        else:
            b.update(art=art, netto=float(vz * summe))
        if art == "bezugsrecht":
            hin.append("Gekaufte Bezugsrechte: Zuordnung zum Bezug (gehört zu) fehlt im Format")
        elif art in ERTRAG and art not in ("vorabpauschale", "thesaurierung"):
            hin.append("Negativer Ertrag (Rückbelastung): nur der Nettobetrag steht im Format")
        if art == "gebuehr" and not papier and not unterart:
            unterart = "depotentgelt" if vz < 0 else "entgelt_erstattung_depot"
            hin.append("Gebühr ohne Wertpapier als „" + unterart + "“ eingeordnet")
        if art == "steuer" and not papier and not unterart:
            if vz < 0:
                raise w.unlesbar("typ", "Steuer ohne Wertpapier: Lotwise kennt sie nur als Erstattung (Unterart)")
            unterart = "steuererstattung_sonst"
            hin.append("Erstattung ohne Wertpapier als „steuererstattung_sonst“ eingeordnet")
    else:
        raise w.uebersprungen(f"Typ {typ[:20] or '(leer)'} ist kein Wertpapiervorgang")
    if unterart:
        b["unterart"] = unterart


def zeilen(kopf, daten, optionen=None, zeitzone="Europe/Berlin", trenner=","):
    zone = zoneinfo.ZoneInfo(zeitzone)
    eigen = "isin" in g.spalten(kopf, ALIASE)   # nur der Export von Lotwise hat eine Spalte isin
    return g.zeilen_lesen(kopf, daten, ALIASE, _zeile(zone, eigen), optionen, dezimal="punkt" if trenner == "," else None,
                          zahlen=("stueck", "preis", "gebuehr", "steuer", "betrag"), daten_spalten=("datum",))

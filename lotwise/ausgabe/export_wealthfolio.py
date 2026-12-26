"""Export für Wealthfolio: CSV mit `,` und Dezimalpunkt, Spalten nach `ImportFormat` in wealthfolio/wealthfolio
(apps/frontend/src/lib/constants.ts, Stand 572eefe: Pflicht date, activityType, symbol, quantity, unitPrice; Unterarten wie
RETURN_OF_CAPITAL und REFUND stehen dort, COUPON nur in der Beispieldatei der Seite „Import“).
Stück wie bei Wealthfolio in der Stückelung am Tag, Splits als Zeile SPLIT mit dem Verhältnis in `amount` (docs/activities/
activity-types.md: „SPLIT uses amount as a ratio“); Umtausch kennt Wealthfolio nicht (ohne Zeile, Hinweis).
Alles in EUR (currency EUR, ohne fxRate). Zahlen immer ohne Exponent.
Zuordnung: kauf BUY, sonstige Zugänge TRANSFER_IN (unitPrice = Einstand je Stück), Abgänge SELL, auslieferung TRANSFER_OUT,
Erträge DIVIDEND (quantity 1, unitPrice = amount = brutto), kupon INTEREST/COUPON, kapitalrueckzahlung DIVIDEND/RETURN_OF_CAPITAL,
Steuern TAX, Gebühren FEE, Erstattungen CREDIT/REFUND, negative Erträge FEE. unitPrice von Kauf und Verkauf enthält Stückzinsen,
damit Stück × Preis ± Gebühr und Steuer das Netto ergibt. Art, Unterart, Stückzinsen und Einheit stehen in der Kennung in `notes`."""
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction

from lotwise.ausgabe.export_pp import STEUERARTEN, Export, folge, geld, lese, notiz, schreibe, stueck_text

KOPF = "date,symbol,isin,quantity,activityType,unitPrice,currency,fee,tax,amount,fxRate,subtype,account,notes".split(",")
ZUGANG = ("einlieferung", "wahldividende", "bezug", "abspaltung")
ABGANG = ("verkauf", "rueckgabe", "rueckzahlung", "knockout")


def _eur(ct):
    return geld(ct, komma=False)


def _je_stueck(ct, stueck: Fraction):
    x = (Decimal(ct) / 100 / (Decimal(stueck.numerator) / Decimal(stueck.denominator))).quantize(Decimal("1e-8"), ROUND_HALF_EVEN)
    s = format(x, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def _verhaeltnis(z, n):
    s = format((Decimal(z) / Decimal(n)).quantize(Decimal("1e-10")), "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def csv_datei(con) -> Export:
    f, hin, zeilen = folge(con), [], []
    for z in lese(con):
        b, art, netto = z.b, z.b["art"], z.b["netto_ct"]
        isin = z.papier["isin"] if z.papier else ""
        symbol = (z.papier["symbol"] or isin) if z.papier else ""
        st = Fraction(b["stueck_e6"], 10**6) if b["stueck_e6"] is not None else None
        kennung = {"art": art, "unterart": b["unterart"], "einheit": None if b["einheit"] == "stueck" else b["einheit"],
                   "stz": b["stueckzinsen_ct"] or None, "eq": b["einstand_quelle"]}
        sub, q, preis, fee, tax, betrag = "", "1", "1", "0.00", "0.00", ""
        if art == "kennungswechsel":
            hin.append("Umtausch nicht exportiert (Wealthfolio kennt ihn nicht)")
            continue
        if art == "sachdividende":
            hin.append("Sachdividende nicht exportiert")
            continue
        if art == "split":
            typ, q, preis, betrag = "SPLIT", "", "", _verhaeltnis(b["verh_z"], b["verh_n"])
            kennung["verh"] = f"{b['verh_z']}:{b['verh_n']}"
        elif art == "kauf" or art in ABGANG:
            typ, q = ("BUY" if art == "kauf" else "SELL"), stueck_text(st, False)
            fee, tax = _eur(b["gebuehren_ct"]), _eur(b["steuern_ct"])
            rest = b["gebuehren_ct"] + b["steuern_ct"]
            preis = _je_stueck(netto - rest if art == "kauf" else netto + rest, st)
        elif art in ZUGANG or art == "auslieferung":
            typ, q = ("TRANSFER_OUT" if art == "auslieferung" else "TRANSFER_IN"), stueck_text(st, False)
            if netto is None:
                preis, kennung["offen"] = "0", True
                hin.append("Kaufpreis fehlt: unitPrice 0")
            else:
                preis = _je_stueck(netto, st)
        elif art in STEUERARTEN or art == "gebuehr":
            typ = ("TAX" if art != "gebuehr" else "FEE") if netto < 0 else "CREDIT"
            sub = "REFUND" if netto > 0 else ""
            betrag = _eur(abs(netto))
        elif netto >= 0:   # Erträge
            brutto, geb = b["brutto_ct"], b["gebuehren_ct"]
            typ, preis, betrag = ("INTEREST" if art == "kupon" else "DIVIDEND"), _eur(brutto), _eur(brutto)
            fee, tax = _eur(geb), _eur(brutto - netto - geb)
            sub = "COUPON" if art == "kupon" else "RETURN_OF_CAPITAL" if art == "kapitalrueckzahlung" else ""
        else:   # negativer Ertragsposten (gekauftes Bezugsrecht, Rückbelastung): Aufwand
            typ, betrag = "FEE", _eur(-netto)
        zeilen.append([b["datum"], symbol, isin, q, typ, preis, "EUR", fee, tax, betrag, "", sub, z.depot, notiz(f, z, **kennung)])
    return Export(schreibe(KOPF, zeilen, ","), sorted(set(hin)))

"""Erfundene Belege fürs Musterdepot (tests/muster/pdf.py), passend zu dessen Buchungen."""
import sqlite3
from tests.muster import pdf as M

POLA = dict(stueck="90,000000", wkn="ZZPOLA", isin="ZZ00POLA0004", name=("POLARSTERN SOFTWARE INC. REGISTERED SHARES",),
            je=("Dividende pro Stück", "0,5800000000 USD"), rechts=(("Zahlbar", "10.12.2026"), ("Ex-Tag", "04.12.2026"), ("Geschäftsjahr", "2026")),
            geld=(("Bruttoertrag", "52,20 USD"), ("15,0000000 % Ausländische Quellensteuer", "- 7,83 USD"), ("Kapitalertragsteuer (KESt)", "- 5,22 USD"),
                  ("Solidaritätszuschlag auf KESt", "- 0,28 USD")), datum="11. Dezember 2026", depot="999 9999999 01")


def kauf_welt(stueck="12", kurswert="1.057,80", belastung="1.068,40", beleg="4711000001 / 000001"):
    """Abrechnung zum Handkauf Weltaktien vom 07.04.2026 (12 Stück, 1.068 €)."""
    return M.pdf(M.abrechnung(name=("WELTAKTIEN ETF BEISPIEL",), wkn="ZZWELT", isin="ZZ00WELT0001", stueck=stueck, kurs="88,15", schluss="07.04.2026 / 10:05",
                              geld=(("Kurswert", "EUR", kurswert), ("Provision", "EUR", "9,90"), ("XETRA-Kosten", "EUR", "0,70")),
                              ende=(("Belastung", "EUR", belastung),), datum="8. April 2026", valuta="09.04.2026", beleg=beleg))


def dividende_pola(netto="36,97 EUR"):
    """Dividende Polarstern; mit 36,99 statt 36,97 geht die Rechenprobe nicht auf."""
    return M.pdf(M.ertrag(**POLA, umrechnung=("USD", "1,0512000000"), wert=("Gutschrift mit Wert", "10.12.2026", netto),
                          konto_satz=f"Wir überweisen den Betrag von {netto} auf Ihr Konto 9999999 00."))


def datei(name, daten, typ="application/pdf"):
    return {"name": name, "mimeType": typ, "buffer": daten}


def kauf_moewe():
    """Kleiner Kauf, nur um die volle Depotnummer der Abrechnungen dem Musterdepot zuzuordnen."""
    return M.pdf(M.abrechnung(name=("MOEWE NETZE AG",), wkn="ZZMOEN", isin="ZZ00MOEN0006", stueck="5", kurs="20,80", schluss="03.11.2026 / 11:00",
                              geld=(("Kurswert", "EUR", "104,00"), ("Provision", "EUR", "9,90")), ende=(("Belastung", "EUR", "113,90"),),
                              datum="4. November 2026", valuta="05.11.2026", beleg="4711000009 / 000009"))


def _de(v, stellen=2):
    t = f"{v:,.{stellen}f}"
    return t.replace(",", "_").replace(".", ",").replace("_", ".")


def bestandsbericht(depot, stichtag="2026-09-30", mehr=None):
    """Kundenreporting zum Stichtag aus dem Bestand laut App (GET /api/depot); mehr = {isin: Stück}, die die Bank zusätzlich führt."""
    mehr = mehr or {}
    i = max(k for k, t in enumerate(depot["tage"]) if t <= stichtag)
    pos = []
    for isin, p in sorted(depot["papiere"].items()):
        n = sum(t["stueck"] - sum(a["stueck"] for a in t["abgaenge"] if a["datum"] <= stichtag)
                for t in depot["tranchen"] if t["isin"] == isin and t["datum"] <= stichtag) + mehr.get(isin, 0)
        k = (depot["kurse"].get(isin) or [None] * (i + 1))[i]
        if round(n, 6) <= 0 or not k:
            continue
        prozent = p.get("einheit") == "prozent"
        pos.append(M.position(stueck=_de(n, 2) if prozent else _de(n, 0) if n == int(n) else _de(n, 3), name=(p["name"].upper().replace("%", "PROZ.")[:24].strip(),), wkn=isin[4:10], isin=isin,
                              waehrung="EUR", kurs=_de(k * (100 if prozent else 1), 5),
                              marktwert=_de(n * k), anteil="1,00", datum="16.09.2026"))
    tag = f"{stichtag[8:10]}.{stichtag[5:7]}.{stichtag[:4]}"
    return M.pdf(M.bestand(pos, stichtag=tag))


def ohne_depot_und_ohne_automatik(datei):
    """Kein Depot, und eines wurde schon einmal zurückgenommen: Jede Depotnummer bleibt eine Frage."""
    con = sqlite3.connect(datei)
    con.execute("DELETE FROM depot")
    con.execute("""INSERT INTO pruefpunkt (art, unterart, schluessel, text, status, loesung)
                   VALUES ('unbekanntes_layout', 'neues_depot', 'neues_depot:999999990000#zurueckgenommen:0', '', 'verworfen', 'zurückgenommen')""")
    con.commit(); con.close()

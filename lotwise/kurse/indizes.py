"""Vergleichsindizes (api_formate 3a): je Index ein Papier mit `ist_index`, dessen Kurse der Kurslauf wie jedes Yahoo-Papier holt
(Indizes zuletzt, innerhalb der Grenze von 40 Abrufen je Lauf; reicht sie nicht für alle, sind drei Abrufe für Indizes reserviert). Gemessen wird über einen thesaurierenden Fonds in Euro, damit
Ausschüttungen im Vergleich enthalten sind wie die Erträge im Depot.

Ein Index ist eine eigene Zeile der Tabelle papier mit der Kennung „IDX-<ISIN des Fonds>“, nie das Papier, das der Nutzer
vielleicht selbst hält (eine ISIN je Papier): so gibt es keinen Zusammenstoß, eine Buchung findet den Index nie über die ISIN
des Fonds, und hält der Nutzer den Fonds, holt der Kurslauf das Symbol trotzdem nur einmal (gleiches Symbol, ein Abruf).
Die fünf Vorgaben stehen beim ersten Öffnen eines Kontos (auch nach dem Update) ohne Netz bereit; ihre Kurse kommen mit dem
nächsten Kurslauf. Eigene Indizes (eine ISIN oder WKN) sucht `eigener` über die Kursquelle und nimmt sie nur mit Kursen."""
import json

from lotwise import db
from lotwise.kern.buchen import Konflikt, Regelverstoss
from lotwise.waehrung import notierung

PRAEFIX = "IDX-"
STANDARD = "msci_world"
EIGENE = "vergleichsindizes"           # Einstellung: [{schluessel, name, isin, fonds}] eigene Indizes
STANDARD_EINSTELLUNG = "index_standard"
EINGERICHTET = "vergleichsindizes_vorgaben"    # Einstellung: Vorgaben einmal angelegt
VORGABEN = (   # ISIN und Xetra-Kürzel geprüft am 21.12.2026 (justETF, Deutsche Börse): thesaurierend, Handel in Euro
    {"schluessel": "msci_world", "name": "MSCI World", "isin": "IE00B4L5Y983",
     "fonds": "iShares Core MSCI World UCITS ETF USD (Acc)", "symbol": "EUNL.DE"},
    {"schluessel": "dax", "name": "DAX", "isin": "DE0005933931",
     "fonds": "iShares Core DAX UCITS ETF (DE) EUR (Acc)", "symbol": "EXS1.DE"},
    {"schluessel": "sp_500", "name": "S&P 500", "isin": "IE00B5BMR087",
     "fonds": "iShares Core S&P 500 UCITS ETF USD (Acc)", "symbol": "SXR8.DE"},
    {"schluessel": "euro_stoxx_50", "name": "Euro Stoxx 50", "isin": "IE00B53L3W79",
     "fonds": "iShares Core EURO STOXX 50 UCITS ETF EUR (Acc)", "symbol": "SXRT.DE"},
    {"schluessel": "msci_europe", "name": "MSCI Europe", "isin": "IE00B4K48X80",
     "fonds": "iShares Core MSCI Europe UCITS ETF EUR (Acc)", "symbol": "EUNK.DE"},
)


def _anlegen(c, d, symbol, waehrung="EUR"):
    if c.execute("SELECT 1 FROM papier WHERE isin = ?", (PRAEFIX + d["isin"],)).fetchone():
        return
    c.execute("""INSERT INTO papier(isin, name, art, anlageklasse, waehrung, kursquelle, symbol, ist_index, notiz)
                 VALUES (?, ?, 'Index', 'Index', ?, 'yahoo', ?, 1, ?)""",
              (PRAEFIX + d["isin"], d["name"], waehrung, symbol, f"Vergleichsindex über {d['fonds'] or d['isin']} ({d['isin']})"))


def vorgaben_anlegen(c):
    """In einer laufenden Transaktion: fehlende Vorgaben anlegen (auch nach dem Einspielen eines Gesamtexports)."""
    for d in VORGABEN:
        _anlegen(c, d, d["symbol"])
    c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, '1')", (EINGERICHTET,))


def einrichten(con):
    """Einmal je Konto beim ersten Öffnen: die Vorgaben anlegen. Ohne Netz; danach nur noch ein Blick auf die Einstellung.
    Eigene Transaktion ohne neuen Datenstand und ohne Nachbewertung: Indizes ohne Kurse ändern weder Depot noch Abgleich
    (GET /api/depot nennt sie erst mit Kursen, die ein Kurslauf über db.schreibe bringt)."""
    if db.einstellung(con, EINGERICHTET, None):
        return
    con.execute("BEGIN IMMEDIATE")
    try:
        vorgaben_anlegen(con)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def _definitionen(con):
    return [dict(d, eigen=False) for d in VORGABEN] + [dict(d, eigen=True) for d in db.einstellung(con, EIGENE, None) or []]


def liste(con) -> list[dict]:
    """Eingerichtete Indizes: Vorgaben, eigene, dazu andere Papiere mit ist_index (z. B. aus einem älteren Gesamtexport)."""
    standard = db.einstellung(con, STANDARD_EINSTELLUNG, STANDARD)
    zeilen = {r["isin"]: r["id"] for r in con.execute("SELECT id, isin FROM papier WHERE ist_index = 1")}
    # je Index ein Griff in den Schlüssel (papier_id, …) statt einmal durch alle Kurse aller Papiere
    mit_kurs = {pid for pid in zeilen.values() if con.execute(
        "SELECT 1 FROM kurs WHERE papier_id = ? AND status IN ('ok','korrigiert','vorlaeufig') LIMIT 1", (pid,)).fetchone()}
    aus = []
    for d in _definitionen(con):
        pid = zeilen.pop(PRAEFIX + d["isin"], None)
        if pid is None:
            continue
        aus.append({"schluessel": d["schluessel"], "name": d["name"], "isin": d["isin"], "fonds": d["fonds"],
                    "standard": d["schluessel"] == standard, "hat_kurse": pid in mit_kurs, "eigen": d["eigen"]})
    for isin, pid in sorted(zeilen.items()):
        name = con.execute("SELECT name FROM papier WHERE id = ?", (pid,)).fetchone()[0]
        aus.append({"schluessel": isin.lower(), "name": name, "isin": isin, "fonds": None, "standard": isin.lower() == standard,
                    "hat_kurse": pid in mit_kurs, "eigen": True})
    if aus and not any(x["standard"] for x in aus):
        aus[0]["standard"] = True              # gewählter Index fehlt (z. B. nach dem Einspielen): der erste gilt
    return aus


def standard_name(con):
    """Name des gewählten Index für GET /api/depot; None ohne Index oder solange er keine Kurse hat."""
    return next((x["name"] for x in liste(con) if x["standard"] and x["hat_kurse"]), None)


def standard_setzen(con, schluessel):
    if not any(x["schluessel"] == schluessel for x in liste(con)):
        raise Regelverstoss("Index unbekannt.", {"schluessel": "erlaubt: " + ", ".join(x["schluessel"] for x in liste(con))})
    db.schreibe(con, lambda c: c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)",
                                         (STANDARD_EINSTELLUNG, json.dumps(schluessel))))


def vorhanden(con, kennung):
    """Schlüssel eines eingerichteten Index mit dieser ISIN, sonst None."""
    return next((x["schluessel"] for x in liste(con) if x["isin"] == kennung), None)


def suchen(kennung, netz):
    """Symbol und Kurse zur Kennung über die Kursquelle (Suche wie beim Papiervorschlag, dann ein Monat Kurse je Treffer):
    {symbol, name, waehrung}. Keine Kurse: Regelverstoss am Feld; Kursquelle nicht erreichbar: Konflikt `kursquelle`."""
    from lotwise.kurse import quellen, stammdaten
    try:
        treffer = quellen.suche(netz(quellen.suche_url(kennung)))
    except quellen.Abruffehler:
        raise Konflikt("Die Kursquelle ist gerade nicht erreichbar; bitte später noch einmal versuchen.", grund="kursquelle") from None
    except (ValueError, KeyError):
        treffer = []
    treffer.sort(key=lambda q: stammdaten.RANG.index(q["exchange"]) if q["exchange"] in stammdaten.RANG else len(stammdaten.RANG))
    beste, netzfehler = None, 0
    for q in treffer[:stammdaten.MAX_CHARTS]:
        try:
            ch = quellen.chart(netz(quellen.chart_url(q["symbol"], False, None)))
        except quellen.Abruffehler:
            netzfehler += 1
            continue
        except (ValueError, KeyError, IndexError, TypeError):
            continue
        if ch["punkte"] and notierung(ch["waehrung"]) and (beste is None or (beste["waehrung"] != "EUR" and ch["waehrung"] == "EUR")):
            beste = {"symbol": q["symbol"], "name": q["longname"] or q["shortname"] or kennung, "waehrung": ch["waehrung"]}
    if beste is None and netzfehler:
        raise Konflikt("Die Kursquelle ist gerade nicht erreichbar; bitte später noch einmal versuchen.", grund="kursquelle")
    if beste is None:
        raise Regelverstoss("Für diese Kennung liefert die Kursquelle keine Kurse.", {"kennung": "Zu dieser Kennung gibt es keine Kurse."})
    return beste


def eigener(con, kennung, gefunden):
    """Eigenen Index anlegen (nach `suchen`, ohne Netz) und als Standard setzen; gibt den Schlüssel."""
    schluessel = "eigen_" + kennung.lower()
    d = {"schluessel": schluessel, "name": gefunden["name"], "isin": kennung, "fonds": gefunden["name"]}

    def fn(c):
        eigene = [x for x in db.einstellung(c, EIGENE, None) or [] if x["isin"] != kennung] + [d]
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (EIGENE, json.dumps(eigene, ensure_ascii=False)))
        _anlegen(c, d, gefunden["symbol"], gefunden["waehrung"])
        c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (STANDARD_EINSTELLUNG, json.dumps(schluessel)))
    db.schreibe(con, fn)
    return schluessel

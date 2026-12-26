"""Lotwise-CSV als Vorlage zum Herunterladen und als verlustarmer Export; Format in einlesen/datei_lotwise.py.

Excel öffnet beide Sprachfassungen richtig: UTF-8 mit BOM ohne `sep=`-Zeile (sonst ignoriert Excel die BOM), Deutsch mit `;` und
Dezimalkomma, Englisch mit `,` und Dezimalpunkt, Datum ISO, Verhältnis als „2 für 1“ (nie „2:1“, das läse Excel als Uhrzeit).
Jede Zelle läuft durch export_pp.zelle (kein Formelanfang). Der Export schreibt die wirksamen Buchungen ohne Storno-Paare, Stück
in der Stückelung am Tag, Splits als eigene Zeilen; verloren gehen nur Belege, Verlauf und „gehört zu“ der Bezugsrechte.
Einzahlungen und Auszahlungen, die der Nutzer eingetragen hat, stehen als eigene Zeilen am Tag, mit Konto und Währung."""
import csv
import io
from decimal import Decimal
from fractions import Fraction

from lotwise import db
from lotwise.ausgabe.export_pp import BOM, Export, geld, stueck_text, zelle
from lotwise.einlesen.datei_lotwise import ART_EN, BANKKONTO, SPALTEN, WERTE
from lotwise.einlesen.depots import maskiert
from lotwise.kern import ableitung
from lotwise.kern.ableitung import TOLERANZ_SATZ_CT, ZUGANG, satz_abweichung

TRENNER = {"de": ";", "en": ","}
ERKLAERUNG = {
    "de": ["# Lotwise-Vorlage: eine Zeile je Vorgang. Pflicht sind nur Datum, Art, ISIN oder WKN, Stück (bei Käufen, Verkäufen, Ein- "
           "und Ausgängen) und Betrag oder Kurs. Alle anderen Spalten sind freiwillig und dürfen fehlen.",
           "# Betrag in Euro: beim Kauf alles Gezahlte mit Gebühren, beim Verkauf die Gutschrift nach Gebühren und Steuern; Erträge "
           "positiv, Gebühren und Steuern als Belastung negativ. Ohne Betrag rechnet Lotwise Stück × Kurs.",
           "# Datum als JJJJ-MM-TT oder TT.MM.JJJJ. Stück in der Stückelung am Tag; ein Split ist eine eigene Zeile mit Verhältnis "
           "„2 für 1“. Gebühr oder Steuer ohne Papier braucht eine Unterart (z. B. depotentgelt).",
           "# Einzahlung und Auszahlung brauchen kein Papier: Konto (Name des Bankkontos), Datum, Betrag und Währung des Kontos. Ein Konto, "
           "das es noch nicht gibt, legt Lotwise an.",
           "# Die Zeilen mit „[lotwise beispiel]“ in der Notiz sind erfunden und werden nicht importiert: löschen und eigene Zeilen eintragen. "
           "Zeilen mit # vorn überspringt Lotwise."],
    "en": ["# Lotwise template: one row per transaction. Only date, type, ISIN or WKN, shares (for buys, sells, deliveries) and "
           "amount or price are required. All other columns are optional and may be left out.",
           "# Amount in euros: for a buy everything paid including fees, for a sell the credit after fees and taxes; income "
           "positive, fees and taxes charged negative. Without an amount Lotwise uses shares x price.",
           "# Dates as YYYY-MM-DD or DD.MM.YYYY. Shares as held on that day; a split is its own row with a ratio like \"2 for 1\". "
           "A fee or tax without a security needs a subtype (e.g. depotentgelt).",
           "# A deposit or withdrawal needs no security: cash_account (name of the bank account), date, amount and currency of that account. "
           "Lotwise creates an account that does not exist yet.",
           "# Rows with \"[lotwise beispiel]\" in the note are made up and are not imported: delete them and add your own. Lotwise skips rows "
           "starting with #."],
}
# Erfundene Beispiele je Art (Fantasiepapiere ZZ99…, nicht ZZ00 wie das Musterdepot); Werte als Text mit Punkt, Verhältnis als (z, n)
_P = {"A": ("ZZ99BSPL0001", "Beispiel Aktie AG"), "T": ("ZZ99BSPL0002", "Beispiel Tochter AG"), "F": ("ZZ99BSPF0003", "Beispiel Fonds"),
      "B": ("ZZ99BSPA0004", "Beispiel Anleihe 2 % 2030"), "K": ("ZZ99BSPK0005", "Beispiel Turbo Long"), "N": ("ZZ99BSPN0006", "Beispiel Neu AG")}
BEISPIELE = [
    ("kauf", "A", dict(datum="2026-01-15", zeit="10:15:00", stueck="10", kurs="25.5", gebuehren="4.9", netto="259.9")),
    ("einlieferung", "A", dict(datum="2026-01-20", stueck="5", netto="120", datum_von="2025-12-01", beleg_erwartet=False)),
    ("wahldividende", "A", dict(datum="2026-02-02", ex_tag="2026-01-28", stueck="1", netto="26", gegen="A")),
    ("bezug", "A", dict(datum="2026-02-10", stueck="2", netto="40")),
    ("abspaltung", "T", dict(datum="2026-02-12", stueck="3", netto="30", gegen="A")),
    ("verkauf", "A", dict(datum="2026-03-02", zeit="15:40:00", stueck="4", kurs="30", gebuehren="4.9", steuern="2.1", netto="113")),
    ("rueckgabe", "F", dict(datum="2026-03-05", stueck="2", netto="100")),
    ("rueckzahlung", "B", dict(datum="2026-03-06", stueck="1000", einheit="prozent", netto="1000")),
    ("knockout", "K", dict(datum="2026-03-09", stueck="100", netto="0.5")),
    ("auslieferung", "T", dict(datum="2026-03-10", stueck="3")),
    ("dividende", "A", dict(datum="2026-04-20", ex_tag="2026-04-16", brutto="10", steuern="2.64", netto="7.36")),
    ("ausschuettung", "F", dict(datum="2026-04-21", netto="3.2")),
    ("kupon", "B", dict(datum="2026-04-22", netto="25")),
    ("kapitalrueckzahlung", "A", dict(datum="2026-04-23", netto="5")),
    ("bezugsrecht", "A", dict(datum="2026-04-24", unterart="verkauf", netto="1.2")),
    ("sachdividende", "A", dict(datum="2026-04-27", netto="4")),
    ("vorabpauschale", "F", dict(datum="2026-01-02", brutto="0", steuern="0.8", netto="-0.8")),
    ("thesaurierung", "F", dict(datum="2026-01-03", brutto="0", steuern="0.5", netto="-0.5")),
    ("split", "A", dict(datum="2026-05-04", verhaeltnis=(2, 1))),
    ("kennungswechsel", "N", dict(datum="2026-05-05", verhaeltnis=(1, 1), gegen="T")),
    ("gebuehr", None, dict(datum="2026-06-30", unterart="depotentgelt", netto="-15")),
    ("steuer", None, dict(datum="2026-07-01", unterart="quellensteuer_erstattung", netto="3")),
    ("einzahlung", None, dict(datum="2026-07-02", netto="500", kurs_waehrung="EUR")),
    ("auszahlung", None, dict(datum="2026-07-03", netto="200", kurs_waehrung="EUR")),
]
TEXT = {"de": {"beispiel": "Beispiel: {} [lotwise beispiel]", "ja": "ja", "nein": "nein", "fuer": "für", "depot": "Mein Depot", "konto": "Mein Bankkonto"},
        "en": {"beispiel": "Example: {} [lotwise beispiel]", "ja": "yes", "nein": "no", "fuer": "for", "depot": "My account", "konto": "My bank account"}}


def _kopf(sprache):
    return [de if sprache == "de" else en for de, en, _ in SPALTEN.values()]


def _zahl(text, sprache):
    s = format(Decimal(str(text)), "f")
    return s.replace(".", ",") if sprache == "de" else s


def _datei(sprache, kopfzeilen, zeilen) -> bytes:
    aus = io.StringIO()
    w = csv.writer(aus, delimiter=TRENNER[sprache], lineterminator="\r\n")
    for z in kopfzeilen:
        w.writerow([z])
    w.writerow(_kopf(sprache))
    w.writerows([zelle(x) for x in r] for r in zeilen)
    return (BOM + aus.getvalue()).encode("utf-8")


def _art(art, sprache):
    return art if sprache == "de" else ART_EN[art]


def _auswahl(feld, wert, sprache):
    return wert if sprache == "de" or wert is None else WERTE[feld][wert]


def vorlage(sprache="de") -> bytes:
    t, zeilen = TEXT[sprache], []
    for art, p, f in BEISPIELE:
        werte = {k: "" for k in SPALTEN}
        werte.update(art=_art(art, sprache), datum=f["datum"], depot=t["depot"])
        if p:
            werte["isin"], werte["name"] = _P[p]
        if art in BANKKONTO:
            werte["konto"] = t["konto"]
        for k, x in f.items():
            if k in ("stueck", "kurs", "gebuehren", "steuern", "netto", "brutto"):
                werte[k] = _zahl(x, sprache)
            elif k == "gegen":
                werte[k] = _P[x][0]
            elif k == "verhaeltnis":
                werte[k] = f"{x[0]} {t['fuer']} {x[1]}"
            elif k == "beleg_erwartet":
                werte[k] = t["ja" if x else "nein"]
            elif k == "einheit":
                werte[k] = _auswahl(k, x, sprache)
            elif k != "datum":
                werte[k] = x
        werte["notiz"] = t["beispiel"].format(_art(art, sprache))
        zeilen.append(list(werte.values()))
    return _datei(sprache, ERKLAERUNG[sprache], zeilen)


def _zahlungen(con, depots, sprache, komma):
    zu, leer = db.einstellung(con, "verrechnungskonten", {}) or {}, dict.fromkeys(SPALTEN, "")
    for r in con.execute("""SELECT k.art, k.datum, k.betrag_kw, k.notiz, b.nummer, b.name, b.waehrung FROM kontobuchung k
                            JOIN bankkonto b ON b.id = k.konto WHERE k.aktiv = 1 ORDER BY k.datum, k.id"""):
        yield list({**leer, "datum": r["datum"], "art": _art(r["art"], sprache), "netto": geld(r["betrag_kw"], komma), "kurs_waehrung": r["waehrung"],
                    "konto": r["name"] or maskiert(r["nummer"]), "depot": depots.get(zu.get(r["nummer"]), ""), "notiz": r["notiz"] or ""}.values())


def export(con, sprache="de") -> Export:
    """Alle wirksamen Buchungen als Lotwise-CSV (Hin- und Rückweg)."""
    t, komma = TEXT[sprache], sprache == "de"
    buchungen, _ = ableitung._buchungen(con)
    papiere = {r["id"]: dict(r) for r in con.execute("SELECT id, isin, wkn, name FROM papier")}
    depots = dict(con.execute("SELECT id, name FROM depot").fetchall())
    storno = con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1 AND storno_von IS NOT NULL").fetchone()[0]
    hinweise, zeilen = set(), []
    zahl = lambda x: "" if x is None else _zahl(repr(x), sprache)
    ct = lambda x, leer0=False: "" if x is None or (leer0 and x == 0) else geld(x, komma)
    for b in sorted(buchungen, key=lambda b: (b["datum"], b["zeit"] or "", b["id"])):
        p = papiere.get(b["papier_id"]) or {}
        if b["gehoert_zu"] is not None:
            hinweise.add("Bezugsrechte: die Zuordnung zum Bezug (gehört zu) fehlt in der Datei")
        w = {"datum": b["datum"], "zeit": b["zeit"] or "", "art": _art(b["art"], sprache), "isin": p.get("isin", ""),
             "wkn": p.get("wkn") or "", "name": p.get("name", ""),
             "stueck": "" if b["stueck_e6"] is None else stueck_text(Fraction(b["stueck_e6"], 10**6), komma),
             "einheit": "" if b["einheit"] == "stueck" else _auswahl("einheit", b["einheit"], sprache), "kurs": zahl(b["kurs"]),
             "kurs_waehrung": b["kurs_waehrung"] or "", "devisenkurs": zahl(b["devisenkurs"]), "brutto": ct(b["brutto_ct"]),
             "stueckzinsen": ct(b["stueckzinsen_ct"], True), "gebuehren": ct(b["gebuehren_ct"], True),
             "steuern": ct(b["steuern_ct"], True), "netto": ct(b["netto_ct"]), "ex_tag": b["ex_tag"] or "",
             "unterart": b["unterart"] or "",
             "verhaeltnis": f"{b['verh_z']} {t['fuer']} {b['verh_n']}" if b["verh_z"] else "",
             "gegen": papiere[b["gegen_papier_id"]]["isin"] if b["gegen_papier_id"] else "",
             "einstand_quelle": _auswahl("einstand_quelle", b["einstand_quelle"], sprache) if b["art"] in ZUGANG else "",
             "datum_von": b["datum_von"] or "", "datum_bis": b["datum_bis"] or "", "beleg_erwartet": "" if b["beleg_erwartet"] else t["nein"],
             "depot": depots.get(b["depot_id"], b["depot_id"]), "konto": "", "notiz": b["notiz"] or "",
             "betrag_fw_brutto": ct(b["betrag_fw_brutto"]), "betrag_fw_netto": ct(b["betrag_fw_netto"]),
             "waehrung_fw": b["waehrung_fw"] or "", "fx_quelle": _auswahl("fx_quelle", b["fx_quelle"], sprache) or "",
             "abweichung": t["ja"] if b["netto_ct"] is not None and b["brutto_ct"] is not None and b["art"] not in ("split", "kennungswechsel")
             and abs(satz_abweichung(b)) > TOLERANZ_SATZ_CT else ""}
        zeilen.append([w[k] for k in SPALTEN])
    zeilen += _zahlungen(con, depots, sprache, komma)
    zeilen.sort(key=lambda z: z[0])             # stabil: am selben Tag erst die Buchungen im Depot
    if storno:
        hinweise.add("Stornierte Buchungen fehlen (Storno und Original heben sich auf)")
    return Export(_datei(sprache, [], zeilen), sorted(hinweise))

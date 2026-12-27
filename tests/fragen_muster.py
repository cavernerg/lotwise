"""Jede Frageart von „Belege“ einmal, mit erfundenen Daten: Beleg, Kontoauszug oder Depotauszug, die Buchung dazu und die Frage
mit dem kleinsten Datenumfang, den eine gespeicherte Frage haben kann. Eine Quelle für den Server-Test (Quelle und Eintrag beim Lesen), den
Test über alle Fragearten in der Oberfläche und die Bilder. Neue Frageart: hier einen Eintrag in FAELLE ergänzen."""
import contextlib
import hashlib
import json
import sqlite3
import time
from pathlib import Path

from tests.muster import pdf as M

EIGENE_NUMMER = "999999999901"          # Depot und Konto des Musterdepots (tests/muster/depot.py)
FREMDE_NUMMER = "999999988801"
NORD, KRAN, STRN, LIND, MOEN, ALPG, POLA, WELT = ("ZZ00NORD0002", "ZZ00KRAN0005", "ZZ00STRN0008", "ZZ00LIND0009", "ZZ00MOEN0006",
                                                  "ZZ00ALPG0003", "ZZ00POLA0004", "ZZ00WELT0001")


class Bau:
    """Legt Dokumente, Buchungen und Fragen direkt in die Tabellen; `ordner`: Belegordner, dann gibt es zu jedem Beleg auch ein PDF."""
    def __init__(self, con, ordner=None):
        con.row_factory = sqlite3.Row
        self.con, self.ordner = con, ordner and Path(ordner)

    def papier(self, isin):
        return self.con.execute("SELECT id FROM papier WHERE isin = ?", (isin,)).fetchone()[0] if isin else None

    def dokument(self, name, belegart, daten, tag=None, fassung_von=None):
        text = json.dumps(daten, ensure_ascii=False)
        sha = hashlib.sha256(f"{self.con.execute('SELECT count(*) FROM dokument').fetchone()[0]}{name}{text}".encode()).hexdigest()
        dok = self.con.execute("""INSERT INTO dokument(sha256, dateiname, pfad, quelle, belegart, belegdatum, fassung_von, zustand)
                                  VALUES (?,?,?, 'upload', ?,?,?, 'gebucht')""", (sha, name, f"{sha[:2]}/{sha}.pdf", belegart, tag, fassung_von)).lastrowid
        self.con.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?, 'muster', '1', ?)", (dok, text))
        if self.ordner:
            ziel = self.ordner / "belege" / sha[:2] / f"{sha}.pdf"
            ziel.parent.mkdir(parents=True, exist_ok=True)
            ziel.write_bytes(M.pdf([[(12, i * 1.6, z) for i, z in enumerate(_zeilen(name, daten))]]))
        return dok

    def beleg(self, name, vorgang, belegart="wertpapierabrechnung", proben=None, fehlend=(), **mehr):
        v = {"position": 1, **vorgang}
        return self.dokument(name, belegart, {"format": 1, "belegart": belegart, "depot_nummer": EIGENE_NUMMER, "vorgaenge": [v], "fehlend": list(fehlend),
                                              "proben": proben if proben is not None else [{"name": "endbetrag", "soll": "1.00", "ist": "1.00", "ok": True}], **mehr},
                             v.get("datum"))

    def neu_gelesen(self, dok, *umsaetze):
        """Ein zweites Leseergebnis zum selben Kontoauszug mit anderen Zeilen."""
        d = json.loads(self.con.execute("SELECT daten FROM extrakt WHERE dokument_id = ?", (dok,)).fetchone()[0])
        d["konto_umsaetze"] = [{**d["konto_umsaetze"][0], "position": i, **u} for i, u in enumerate(umsaetze, 1)]
        self.con.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?, 'muster', '2', ?)", (dok, json.dumps(d)))

    def auszug(self, *umsaetze, name="Kontoauszug Maerz 2026.pdf", konto=EIGENE_NUMMER, proben=(), **auszug):
        us = [{"position": i, "waehrung": "EUR", "valuta": u.get("buchungstag"), "isin": None, "wkn": None, "stueck": None, "name": None, **u}
              for i, u in enumerate(umsaetze, 1)]
        kopf = {"konto": konto, "von": "2026-03-01", "bis": "2026-03-31", "saldo_alt": "1000.00", "saldo_neu": "1500.00", "waehrung": "EUR", **auszug}
        return self.dokument(name, "kontoauszug", {"format": 1, "belegart": "kontoauszug", "auszug": kopf, "konto_umsaetze": us, "proben": list(proben)}, kopf["bis"])

    def bericht(self, tag, zeilen):
        """Depotauszug; zeilen: [(ISIN, Name laut Bank, Stück, Kurs)]"""
        dok = self.dokument(f"Depotauszug {tag}.pdf", "kundenreporting", {"format": 1, "belegart": "kundenreporting", "stichtag": tag, "depot_nummer": EIGENE_NUMMER,
                            "bestand": [{"zeile": nr, "isin": i, "name": n, "stueck": str(s), "kurs": str(k)} for nr, (i, n, s, k) in enumerate(zeilen, 1)]}, tag)
        for nr, (isin, name, stueck, kurs) in enumerate(zeilen, 1):
            r = self.con.execute("SELECT id FROM papier WHERE isin = ?", (isin,)).fetchone()
            self.con.execute("""INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, papier_id, kennung_roh, name_roh, stueck_e6, kurs, kurs_waehrung,
                                marktwert_ct) VALUES ('eigen',?,?,?,?,?,?,?,?, 'EUR', ?)""", (tag, dok, nr, r and r[0], isin, name, round(stueck * 10**6), kurs, round(stueck * kurs * 100)))
        return dok

    def buchung(self, art, datum, isin, dok=None, position=None, rolle="haupt", aktiv=1, **f):
        netto = f.get("netto_ct")
        zugang = art in ("kauf", "einlieferung", "wahldividende", "bezug", "abspaltung")
        werte = {"depot_id": "eigen", "papier_id": self.papier(isin), "art": art, "datum": datum, "quelle": "import" if dok else "hand", "aktiv": aktiv,
                 **({"einstand_quelle": "abrechnung", "herkunft": art} if zugang and netto is not None else {"einstand_quelle": "marktwert", "herkunft": art} if zugang else {}),
                 **({} if art == "split" else {"brutto_ct": netto}), **f}
        bid = self.con.execute(f"INSERT INTO buchung({','.join(werte)}) VALUES ({','.join('?' * len(werte))})", list(werte.values())).lastrowid
        if not aktiv:                    # wie die Rücknahme: im Verlauf steht, seit wann sie nicht zählt
            self.con.execute("INSERT INTO korrektur(buchung_id, feld, wert_alt, wert_neu, grund) VALUES (?, 'aktiv', '1', '0', 'Von Hand zurückgenommen')", (bid,))
        if dok:
            x = self.con.execute("SELECT max(id) FROM extrakt WHERE dokument_id = ?", (dok,)).fetchone()[0]
            self.con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?,?)", (bid, dok, x, position, rolle))
        return bid

    def frage(self, art, unterart=None, schluessel=None, *, dok=None, buchung=None, isin=None, text="Frage im Muster.", daten=None):
        n = self.con.execute("SELECT count(*) FROM pruefpunkt").fetchone()[0]
        return self.con.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, dokument_id, buchung_id, papier_id, text, daten) VALUES (?,?,?,?,?,?,?,?)""",
                                (art, unterart, schluessel or f"{art}:{unterart}:muster{n}", dok, buchung, self.papier(isin), text,
                                 None if daten is None else json.dumps(daten))).lastrowid


def _zeilen(name, daten):
    """Das Blatt zum Beleg: dieselben Angaben, wie sie „gelesen“ wurden."""
    aus = ["Musterbank AG", name.removesuffix(".pdf"), ""]
    for v in daten.get("vorgaenge") or []:
        aus += [f"{k}: {w}" for k, w in v.items() if isinstance(w, str)]
    a = daten.get("auszug")
    if a:
        aus += [f"Zeitraum {a['von']} bis {a['bis']}", f"Alter Kontostand {a['saldo_alt']} {a['waehrung']}"]
        aus += [f"{u['buchungstag']}   {u.get('text') or u.get('name') or u.get('kategorie')}   {u['betrag']} {u['waehrung']}" for u in daten["konto_umsaetze"]]
        aus += [f"Neuer Kontostand {a['saldo_neu']} {a['waehrung']}"]
    for b in daten.get("bestand") or []:
        aus.append(f"{b['stueck']} Stück   {b['name']}   {b['isin']}   Kurs {b['kurs']}")
    return aus


KAUF = {"art": "kauf", "isin": KRAN, "name": "KRANICH LOGISTIK AG NAMENS-AKTIEN", "datum": "2026-03-10", "valuta": "2026-03-12", "stueck": "10", "kurs": "12.50",
        "kurs_waehrung": "EUR", "endbetrag": "134.90", "endbetrag_waehrung": "EUR", "endbetrag_eur": "134.90"}
DIVI = {"art": "dividende", "isin": NORD, "name": "NORDLICHT ENERGIE AG INHABER-AKTIEN", "ex_tag": "2026-05-15", "zahltag": "2026-05-20", "stueck": "250", "brutto": "50.00",
        "brutto_waehrung": "EUR", "brutto_eur": "50.00", "netto": "36.99", "netto_eur": "36.99", "netto_waehrung": "EUR", "kest_eur": "13.01"}


def _umsatz(**f):
    return {"buchungstag": "2026-03-12", "betrag": "-134.90", "kategorie": "kauf", "text": "Wertpapierkauf", "name": "KRANICH LOGISTIK AG", "isin": KRAN, "stueck": "10", **f}


def _kurz(u, pos=1):
    return {"position": pos, "valuta": u.get("buchungstag"), "waehrung": "EUR", **{k: u.get(k) for k in ("buchungstag", "betrag", "kategorie", "stueck", "isin", "wkn", "name")}}


FAELLE = {}
_nr = lambda name: 11 + list(FAELLE).index(name)      # Nummer im Dateinamen: keine zwei gleich, und keine interne Kennung im sichtbaren Text        # noqa: E731


def fall(name):
    def nimm(fn):
        assert name not in FAELLE, name
        FAELLE[name] = fn
        return fn
    return nimm


def _beleg_fall(name, unterart, vorgang=KAUF, daten=None, art="unbekanntes_layout", isin=None, **mehr):
    @fall(name)
    def _(b):
        dok = b.beleg(f"Beleg {_nr(name)}.pdf", vorgang, **mehr)
        b.con.execute("UPDATE dokument SET zustand = 'pruefung' WHERE id = ?", (dok,))      # noch nicht gebucht
        return b.frage(art, unterart, dok=dok, isin=isin, daten=daten)


# --- unbekanntes_layout
_beleg_fall("unbekanntes_layout", None, {"text": "Mitteilung zu Ihrem Depot"}, belegart=None)


@fall("unbekanntes_layout/unbekannt")
def _(b):
    return b.frage("unbekanntes_layout", "unbekannt", dok=b.dokument("Schreiben der Bank.pdf", None, {"format": 1, "schreiben": {"vorgang": False}}), daten={"schreiben": True, "vorgang": False})


@fall("unbekanntes_layout/unlesbar")
def _(b):
    return b.frage("unbekanntes_layout", "unlesbar", dok=b.dokument("Scan 12.pdf", None, {}), daten={"gruende": ["keine Textebene"]})


@fall("unbekanntes_layout/fehler")
def _(b):
    return b.frage("unbekanntes_layout", "fehler", dok=b.dokument("Beleg defekt.pdf", None, {}), daten={"grund": "Lesen abgebrochen"})


_beleg_fall("unbekanntes_layout/layout", "layout", daten={"gruende": ["fehlt: depot_nummer"]}, depot_nummer=None)
_beleg_fall("unbekanntes_layout/regel", "regel", {**KAUF, "stueck": "0"}, daten={"felder": {"stueck": "Zahl größer 0"}})
_beleg_fall("unbekanntes_layout/mehrere_belege", "mehrere_belege", mehrere=["2 Belegnummern"])


@fall("unbekanntes_layout/neues_depot")
def _(b):
    dok = b.beleg("Abrechnung fremdes Depot.pdf", KAUF, depot_nummer=FREMDE_NUMMER)
    return b.frage("unbekanntes_layout", "neues_depot", f"neues_depot:{FREMDE_NUMMER}", dok=dok, daten={"nummer": FREMDE_NUMMER})


@fall("unbekanntes_layout/neues_konto")
def _(b):
    dok = b.auszug(_umsatz(), name="Kontoauszug fremdes Konto.pdf", konto=FREMDE_NUMMER)
    return b.frage("unbekanntes_layout", "neues_konto", f"neues_konto:{FREMDE_NUMMER}", dok=dok, daten={"konto": FREMDE_NUMMER})


RECHT = {"art": "kauf", "isin": "ZZ00NORDBR02", "wkn": "ZZNOBR", "name": "NORDLICHT ENERGIE AG BZR", "datum": "2026-06-02", "stueck": "250", "endbetrag": "0.00", "endbetrag_waehrung": "EUR"}
_beleg_fall("unbekanntes_layout/anrecht", "anrecht", RECHT, {"stammpapier": NORD, "vorschlag": "bezugsrechte"})
_beleg_fall("unbekanntes_layout/anrecht_dividende", "anrecht_dividende", {**DIVI, "isin": "ZZ00NORDBR02", "name": "NORDLICHT ENERGIE AG ANRECHTE"},
            {"stammpapier": NORD, "stueck": "250", "wartet": True}, belegart="dividende")


@fall("unbekanntes_layout/neu_gelesen")
def _(b):
    dok = b.auszug(_umsatz(), _umsatz(betrag="-62.00", stueck="5"))
    b.buchung("kauf", "2026-03-12", KRAN, dok, -2, stueck_e6=5 * 10**6, netto_ct=6200)
    b.neu_gelesen(dok, _umsatz())
    return b.frage("unbekanntes_layout", "neu_gelesen", dok=dok, daten={"position_alt": 2})


@fall("unbekanntes_layout/derselbe_umsatz")
def _(b):
    dok = b.auszug(_umsatz(text="Wertpapierkauf Sammelauftrag"))
    b.buchung("kauf", "2026-03-12", KRAN, dok, -1, stueck_e6=10**7, netto_ct=13490)
    b.neu_gelesen(dok, _umsatz())                       # die Frage entsteht nur bei gleichem Tag und Betrag: Der Text ist jetzt ein anderer
    return b.frage("unbekanntes_layout", "derselbe_umsatz", dok=dok, daten={"position": 1, "positionen_alt": [-1]})


_beleg_fall("unbekanntes_layout/ankuendigung", "ankuendigung", DIVI, {"art": "dividende"}, belegart="ankuendigung", isin=NORD)


@fall("unbekanntes_layout/luecke/betrag")
def _(b):
    dok = b.auszug(_umsatz())
    bid = b.buchung("kauf", "2026-03-12", KRAN, dok, 1, "bestaetigung", stueck_e6=10**7, netto_ct=10490)
    return b.frage("unbekanntes_layout", "luecke", f"luecke:dok:{dok}:1", dok=dok, daten={"position": 1, "grund": "betrag", "buchung_id": bid})


@fall("unbekanntes_layout/luecke/ohne_buchung")
def _(b):
    u = _umsatz(kategorie="sonstiges", betrag="-25.00", isin=None, stueck=None, name=None, text="Entgelt Orderänderung")
    dok = b.auszug(u)
    return b.frage("unbekanntes_layout", "luecke", f"luecke:dok:{dok}:1", dok=dok, daten={"position": 1, "grund": "ohne_buchung", "umsatz": _kurz(u)})


def _luecke(grund, aktiv=1, gebucht=True, **daten):
    @fall(f"unbekanntes_layout/luecke/{grund}")
    def _(b):
        dok = b.beleg(f"Kauf Kranich {_nr(f'unbekanntes_layout/luecke/{grund}')}.pdf", KAUF)
        bid = gebucht and b.buchung("kauf", "2026-03-10", KRAN, dok, aktiv=aktiv, stueck_e6=9 * 10**6, netto_ct=12140)
        mehr = {k: [bid] if k == "ausser_kraft" else w for k, w in daten.items()}
        return b.frage("unbekanntes_layout", "luecke", f"luecke:dok:{dok}:0", dok=dok, daten={"grund": "abweichung" if gebucht else grund, **mehr})


_luecke("abweichung")
_luecke("ausser_kraft", aktiv=0, ausser_kraft=True)
_luecke("bleibt", bleibt=True)
_luecke("ignoriert", gebucht=False)
_luecke("ungebucht", gebucht=False)

# --- rechenprobe
_beleg_fall("rechenprobe", None, {**DIVI, "kest_eur": "13.03"}, art="rechenprobe", belegart="dividende", proben=[{"name": "netto", "soll": "36.97", "ist": "36.99", "ok": False}])
_beleg_fall("rechenprobe/fehlt", None, {k: w for k, w in KAUF.items() if not k.startswith("endbetrag")}, art="rechenprobe", fehlend=["endbetrag"],
            proben=[{"name": "endbetrag", "fehlt": "endbetrag", "ok": False}])


@fall("rechenprobe/saldo")
def _(b):
    dok = b.auszug(_umsatz(), _umsatz(betrag="600.00", kategorie="einzahlung", isin=None, stueck=None, name=None, text="Gutschrift"), name="Kontoauszug mit Luecke.pdf",
                   proben=[{"name": "saldo", "soll": "1465.10", "ist": "1500.00", "ok": False}])
    return b.frage("rechenprobe", None, dok=dok)


@fall("rechenprobe/neu_gelesen")
def _(b):
    dok = b.beleg("Kauf Kranich neu gelesen.pdf", KAUF)
    bid = b.buchung("kauf", "2026-03-10", KRAN, dok, stueck_e6=10**7, netto_ct=13400)
    return b.frage("rechenprobe", "neu_gelesen", f"rechenprobe:neu_gelesen:dok:{dok}:{b.con.execute('SELECT max(id) FROM extrakt').fetchone()[0]}", dok=dok, buchung=bid, isin=KRAN, daten={"aenderungen": [{"feld": "netto", "alt": "134.00", "neu": "134.90"}]})


_beleg_fall("rechenprobe/waehrung", "waehrung", {**DIVI, "isin": ALPG, "name": "ALPENGLAS HOLDING NAMENS-AKTIEN", "brutto_waehrung": "CHF", "netto_waehrung": "CHF", "brutto_eur": None, "netto_eur": None, "kest_eur": None},
            {"waehrung": "CHF"}, art="rechenprobe", belegart="dividende")
_beleg_fall("rechenprobe/devisenkurs_fehlt", "devisenkurs_fehlt", {**DIVI, "isin": POLA, "name": "POLARSTERN SOFTWARE INC.", "brutto_waehrung": "USD", "netto_waehrung": "USD", "brutto_eur": None, "netto_eur": None, "kest_eur": None},
            {"waehrung": "USD", "tag": "2026-05-20", "wartet": True}, art="rechenprobe", belegart="dividende")

_beleg_fall("unbekanntes_papier", None, {**KAUF, "isin": "ZZ00NEUA0077", "wkn": "ZZNEUA", "name": "NEULAND WERKE AG"}, {"isin": "ZZ00NEUA0077", "wkn": "ZZNEUA", "bankname": "NEULAND WERKE AG", "wartet": True},
            art="unbekanntes_papier", urteil="sicher")


# --- doppelt_verdacht
def _altes_depot(b):
    b.con.execute("INSERT OR IGNORE INTO depot(id, name, bank_nummern) VALUES ('alt', 'Altes Depot', '[]')")
    return "alt"


def _doppelt(name, unterart, dok_da=False, stueck=10, netto_ct=13000, anderswo=False, **daten):
    @fall(name)
    def _(b):
        dok = b.beleg(f"Kauf Kranich {_nr(name)}.pdf", KAUF, urteil="sicher")
        alt = b.beleg(f"Kauf Kranich {_nr(name)} frueher.pdf", KAUF) if dok_da else None
        bid = b.buchung("kauf", "2026-03-09", KRAN, alt, stueck_e6=stueck * 10**6, netto_ct=netto_ct, **({"depot_id": _altes_depot(b)} if anderswo else {}))
        return b.frage("doppelt_verdacht", unterart, dok=dok, isin=KRAN, daten={"kandidaten": [{"buchung_id": bid, "stufe": "passt"}], "position": None,
                       "buchung": {"art": "kauf", "depot": "eigen", "isin": KRAN, "datum": "2026-03-10", "stueck": "10", "netto": "134.90"}, **daten})


_doppelt("doppelt_verdacht", None)
_doppelt("doppelt_verdacht/kandidat", "kandidat", True)
_doppelt("doppelt_verdacht/locker", "locker")
_doppelt("doppelt_verdacht/anderes_depot", "anderes_depot", anderswo=True)
_doppelt("doppelt_verdacht/neuabrechnung", "neuabrechnung", wartet=True)
_doppelt("doppelt_verdacht/zusammenfassung", "zusammenfassung", stueck=6, netto_ct=8010)
_doppelt("doppelt_verdacht/geloest", "geloest")


def _fassung(name, tot):
    @fall(name)
    def _(b):
        alt = b.beleg(f"Kauf Kranich {'erste Fassung' if tot else 'Original'}.pdf", KAUF)
        bid = b.buchung("kauf", "2026-03-10", KRAN, alt, aktiv=0 if tot else 1, stueck_e6=10**7, netto_ct=13490)
        dok = b.beleg(f"Kauf Kranich {'noch einmal' if tot else 'zweite Fassung'}.pdf", {**KAUF, "endbetrag": "135.90", "endbetrag_eur": "135.90"} if not tot else KAUF, urteil="sicher")
        return b.frage("doppelt_verdacht", "fassung", dok=dok, daten={"dokument_id": alt, **({"ausser_kraft": [bid]} if tot else {})})


_fassung("doppelt_verdacht/fassung", False)
_fassung("doppelt_verdacht/fassung/ausser_kraft", True)


@fall("doppelt_verdacht/fassung/auszug")
def _(b):
    """Zwei Fassungen eines Kontoauszugs: Eine Zahlung ohne Wertpapier und damit der Kontostand sind anders."""
    alt, dok = (b.auszug(_umsatz(), _umsatz(buchungstag="2026-03-20", betrag=betrag, kategorie="zahlungsverkehr", name=None, isin=None, stueck=None, text="Lastschrift"),
                         name=name, saldo_alt="4268.28", saldo_neu=saldo)
                for name, betrag, saldo in (("Kontoauszug Maerz erste Fassung.pdf", "-25.00", "4108.38"), ("Kontoauszug Maerz zweite Fassung.pdf", "-35.00", "4098.38")))
    return b.frage("doppelt_verdacht", "fassung", dok=dok, daten={"dokument_id": alt})


def _kontobuchung(name, grund, *zeilen, art="einzahlung", betrag=500.0, **daten):
    """Einzahlung oder Auszahlung von Hand gegen die Zeilen eines Kontoauszugs; zeilen: (Tag, Betrag)"""
    @fall(name)
    def _(b):
        us = [_umsatz(buchungstag=t, betrag=f"{x:.2f}", kategorie="einzahlung", name=None, isin=None, stueck=None, text="Gutschrift") for t, x in zeilen]
        dok = b.auszug(*us or [_umsatz()], name=f"Kontoauszug {_nr(name)}.pdf")
        eins = grund == "mehrere" and len(zeilen) == 1                 # von Hand zwei gleiche Einzahlungen, auf dem Auszug nur eine
        eigen, fremd = [b.con.execute("INSERT INTO bankkonto(nummer, waehrung, name) SELECT 999999000000 + coalesce(max(id), 0), 'EUR', ? FROM bankkonto", (n,)).lastrowid
                        for n in ("Girokonto", None)]                                       # je Fall eigene Bankkonten, die Zeilen stünden sonst mehrfach da
        nummer = [b.con.execute("INSERT INTO kontobuchung(konto, art, datum, betrag_kw, quelle) VALUES (?, ?, ?, ?, 'hand')", (eigen, art, t, abs(round(betrag * 100)))).lastrowid
                  for t in ("2026-03-03", "2026-03-05")[:1 + eins]][0]
        ids = [b.con.execute("""INSERT INTO kontobewegung(schluessel, konto, buchungstag, betrag_kw, waehrung, betrag_ct, wertpapier, art, art_quelle, text)
                                VALUES (?, ?, ?, ?, 'EUR', ?, 0, 'einzahlung', 'bank', 'Gutschrift')""",
                             (f"bew:muster{eigen}|{t}|{x}#{i}", fremd if grund == "konto" else eigen, t, round(x * 100), round(x * 100))).lastrowid for i, (t, x) in enumerate(zeilen)]
        zs = [{"bewegung": ids[i], "buchungstag": t, "betrag": x, "waehrung": "EUR", "dokument_id": dok} for i, (t, x) in enumerate(zeilen)]
        return b.frage("doppelt_verdacht", "kontobuchung", text="Einzahlung von Hand: Bitte prüfen.", daten={"kontobuchung": nummer, "grund": grund, "art": art, "buchungstag": "2026-03-03",
                       "betrag": betrag, "waehrung": "EUR", "bankkonto": f"konto:{eigen}", "bankkonto_name": "Girokonto", "zeilen": zs, **daten})


_kontobuchung("doppelt_verdacht/kontobuchung", "betrag", ("2026-03-03", 505.0))
_kontobuchung("doppelt_verdacht/kontobuchung/mehrere", "mehrere", ("2026-03-02", 500.0), ("2026-03-04", 500.0), ("2026-03-04", 500.0))
_kontobuchung("doppelt_verdacht/kontobuchung/eine_zeile", "mehrere", ("2026-03-04", 500.0))
_kontobuchung("doppelt_verdacht/kontobuchung/konto", "konto", ("2026-03-03", 500.0), ziel_name="Konto …9901")
_kontobuchung("doppelt_verdacht/kontobuchung/fehlt", "fehlt", art="auszahlung", betrag=-250.0)


def _zweimal(name, beide):
    @fall(name)
    def _(b):
        dok = b.beleg(f"Kauf Kranich {'zweimal' if beide else 'wieder'}.pdf", KAUF)
        alt = b.buchung("kauf", "2026-03-10", KRAN, aktiv=int(beide), stueck_e6=10**7, netto_ct=13490, quelle="import")
        neu = b.buchung("kauf", "2026-03-10", KRAN, dok, stueck_e6=10**7, netto_ct=13490)
        return b.frage("doppelt_verdacht", "zweimal_gebucht", f"zweimal_gebucht:{alt}:{neu}", dok=dok, buchung=neu, isin=KRAN, daten={"buchungen": [alt, neu], "beide": beide})


_zweimal("doppelt_verdacht/zweimal_gebucht", True)
_zweimal("doppelt_verdacht/zweimal_gebucht/wieder", False)


# --- eingang_ohne_beleg und beleg_fehlt
@fall("eingang_ohne_beleg")
def _(b):
    dok = b.bericht("2026-06-30", [(LIND, "LINDENHOF IMMOBILIEN AG", 130, 24.0)])
    return b.frage("eingang_ohne_beleg", None, f"eingang_ohne_beleg:eigen:2026-06-30:{b.papier(LIND)}", dok=dok, isin=LIND, daten={"stichtag": "2026-06-30", "ursache": "U3", "bank": 130, "app": 90, "vorschlag": {"art": "einlieferung", "datum": None, "stueck": 40}})


def _konto(name, unterart, umsatz, art="eingang_ohne_beleg", vorher=None, **daten):
    @fall(name)
    def _(b):
        dok = b.auszug(umsatz, name=f"Kontoauszug {_nr(name)}.pdf")
        if vorher:
            vorher(b, dok)
        if unterart == "ohne_depot":
            _altes_depot(b)
        return b.frage(art, unterart, f"{art}:{unterart}:dok:{dok}:1", dok=dok, daten={"position": 1, "depot": "eigen", "umsatz": _kurz(umsatz), **daten})


def _abgerechnet(b, dok):
    """Der Beleg zur Belegnummer der Kontozeile, schon gebucht"""
    alt = b.beleg(f"Kauf Kranich zu Auszug {dok}.pdf", {**KAUF, "endbetrag": "129.90", "endbetrag_eur": "129.90"})
    bid = b.buchung("kauf", "2026-03-10", KRAN, alt, stueck_e6=10**7, netto_ct=12990)
    b.con.execute("INSERT OR REPLACE INTO beleg_schluessel(schluessel, dokument_id, buchung_id) VALUES (?,?,?)", (f"abr:47110{dok}", alt, bid))
    e = b.con.execute("SELECT id, daten FROM extrakt WHERE dokument_id = ?", (dok,)).fetchone()
    daten = json.loads(e["daten"])
    daten["konto_umsaetze"][0]["belegnummer"] = f"47110{dok}"
    b.con.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?, 'muster', '2', ?)", (dok, json.dumps(daten)))


_konto("eingang_ohne_beleg/betrag", "betrag", _umsatz(), vorher=_abgerechnet)
_konto("eingang_ohne_beleg/dividende", "dividende", _umsatz(betrag="36.99", kategorie="ertrag", name="NORDLICHT ENERGIE AG", isin=NORD, stueck="250", text="Dividende"))
_konto("eingang_ohne_beleg/sonstiges", "sonstiges", _umsatz(betrag="12.00", kategorie="sonstiges", name=None, isin=None, stueck=None, text="Gutschrift Bonus"))
_konto("eingang_ohne_beleg/ohne_depot", "ohne_depot", _umsatz(betrag="8.20", kategorie="quellensteuer_erstattung", name="ALPENGLAS HOLDING", isin=ALPG, stueck=None, text="Erstattung Quellensteuer"), depot=None)
_konto("eingang_ohne_beleg/ignoriertes_depot", "ignoriertes_depot", _umsatz(betrag="-45.00", kategorie="depotentgelt", name=None, isin=None, stueck=None, text="Depotentgelt", depot_nummer=FREMDE_NUMMER))
_konto("beleg_fehlt", None, _umsatz(), art="beleg_fehlt")
_konto("beleg_fehlt/kauf", "kauf", _umsatz(), art="beleg_fehlt")
_konto("beleg_fehlt/verkauf", "verkauf", _umsatz(betrag="260.10", kategorie="verkauf", stueck="20", text="Wertpapierverkauf"), art="beleg_fehlt")
_konto("beleg_fehlt/dividende", "dividende", _umsatz(betrag="36.99", kategorie="ertrag", name="NORDLICHT ENERGIE AG", isin=NORD, stueck="250", text="Dividende"), art="beleg_fehlt")
_konto("beleg_fehlt/beleg_wartet", "beleg_wartet", _umsatz(), art="beleg_fehlt", wartet=True)
_konto("beleg_fehlt/betrag", "betrag", _umsatz(), art="beleg_fehlt", vorher=_abgerechnet)


def _storno(name, unterart, mehrere):
    @fall(name)
    def _(b):
        dok = b.beleg(f"Storno {_nr(name)}.pdf", {**DIVI, "storno": True}, belegart="dividende")
        ids = [b.buchung("dividende", t, NORD, stueck_e6=250 * 10**6, netto_ct=3699) for t in (("2026-05-20", "2026-05-21") if mehrere else ("2026-05-21",))]
        buchung = {"art": "dividende", "isin": NORD, "datum": "2026-05-20", "stueck": "250", "netto": "36.99"}
        return b.frage("eingang_ohne_beleg", unterart, dok=dok, isin=NORD, daten={"buchung": buchung, **({"kandidaten": ids} if mehrere else {"wartet": True})})


_storno("eingang_ohne_beleg/storno_ohne_original", "storno_ohne_original", False)
_storno("eingang_ohne_beleg/teilstorno", "teilstorno", True)


@fall("eingang_ohne_beleg/ohne_papier")
def _(b):
    us = [_umsatz(buchungstag=t, betrag=x, kategorie="steuererstattung_wertpapier", name=None, isin=None, stueck=None, text="Steuererstattung")
          for t, x in (("2026-03-05", "4.10"), ("2026-03-19", "7.35"))]
    dok = b.auszug(*us, name="Kontoauszug Erstattungen.pdf")
    zeilen = [{"dokument_id": dok, "position": i, "umsatz": _kurz(u, i), "text": "Steuererstattung"} for i, u in enumerate(us, 1)]
    return b.frage("eingang_ohne_beleg", "ohne_papier", daten={"zeilen": zeilen, "anzahl": 2})


# --- kapitalmassnahme
_beleg_fall("kapitalmassnahme", None, {**RECHT, "art": "abspaltung"}, {"tag": "2026-06-02"}, art="kapitalmassnahme", isin=NORD)
_konto("kapitalmassnahme/konto", "konto", _umsatz(betrag="18.40", kategorie="kapitaltransaktion", name="NORDLICHT ENERGIE AG", isin=NORD, stueck="250", text="Gutschrift Kapitaltransaktion"),
       art="kapitalmassnahme", tag="2026-03-12", waehrung="EUR", vorschlag=None)
_konto("kapitalmassnahme/rueckzahlung_wartet", "rueckzahlung_wartet", _umsatz(betrag="5000.00", kategorie="faellig", name="KUPFERBERG 2,5 % ANLEIHE", isin="ZZ00KUPF0007", stueck="5000", text="Fällige Wertpapiere"),
       art="kapitalmassnahme", wartet=True)
_beleg_fall("kapitalmassnahme/ankuendigung", "ankuendigung", {**DIVI, "art": "dividende"}, {"art": "dividende", "tag": "2026-05-20", "wartet": True}, art="kapitalmassnahme", belegart="ankuendigung", isin=NORD)


def _kursfrage(name, unterart, isin, daten, art="kurs_unplausibel", ende=None, kurse=(), bank=None, bis=None):
    """kurse: [(von, bis, Faktor)], damit der Kurs wirklich springt; bank: Verhältnis, das die Depotauszüge bestätigen;
    bis: letzter Tag mit einem Kurs, danach liefert die Kursquelle nichts mehr."""
    @fall(name)
    def _(b):
        for ab, zu, faktor in kurse:
            b.con.execute("UPDATE kurs SET kurs = round(kurs * ?1, 4), roh = round(coalesce(roh, kurs) * ?1, 4) WHERE papier_id = ?2 AND datum BETWEEN ?3 AND ?4", (faktor, b.papier(isin), ab, zu))
        if bis:
            b.con.execute("DELETE FROM kurs WHERE papier_id = ? AND datum > ?", (b.papier(isin), bis))
        if bank:
            da = b.con.execute("SELECT sum(CASE art WHEN 'kauf' THEN stueck_e6 WHEN 'verkauf' THEN -stueck_e6 ELSE 0 END) FROM buchung WHERE papier_id = ? AND aktiv = 1", (b.papier(isin),)).fetchone()[0]
            b.con.executemany("INSERT OR REPLACE INTO abgleich(depot_id, stichtag, papier_id, bank_e6, app_e6, status) VALUES ('eigen', ?, ?, ?, ?, ?)",
                              [("2026-06-30", b.papier(isin), da, da, "ok"), ("2026-09-30", b.papier(isin), da * bank, da, "abweichung")])
        return b.frage(art, unterart, ende and f"{art}:{unterart}:{b.papier(isin)}:{ende}", isin=isin, daten=daten)


_kursfrage("kapitalmassnahme/split", "split", KRAN, {"datum": "2026-08-20", "z": 3, "n": 1}, "kapitalmassnahme", bank=3)
_kursfrage("kapitalmassnahme/split/unbestaetigt", "split", KRAN, {"datum": "2026-08-19", "z": 3, "n": 1}, "kapitalmassnahme")
_kursfrage("kapitalmassnahme/unechter_split", "unechter_split", KRAN, {"datum": "2026-08-18", "z": 1034, "n": 1000}, "kapitalmassnahme")
_kursfrage("kapitalmassnahme/split_verdacht", "split_verdacht", KRAN, {"tag": "2026-08-21"}, "kapitalmassnahme", kurse=[("2026-08-21", "2026-12-31", 1 / 3)])


@fall("kapitalmassnahme/tag_pruefen")
def _(b):
    """Aktien statt Dividende: im Kontoauszug am 21.09. eingebucht, die Jahresübersicht nennt den 12.09."""
    dok = b.auszug(_umsatz(buchungstag="2023-09-21", valuta="2023-09-21", betrag="-46.20", kategorie="kapitaltransaktion", name="NORDLICHT ENERGIE AG", isin=NORD, stueck="4", text="Kapitalmaßnahme"),
                   name="Kontoauszug September 2023.pdf", von="2023-09-01", bis="2023-09-30")
    b.dokument("Jahresuebersicht 2023.pdf", "ertraegnisaufstellung", {"format": 1, "belegart": "ertraegnisaufstellung", "jahr": 2023, "ertraege": [
        {"titel": "Ertrag aus Kapitalmaßnahme", "isin": NORD, "wkn": "ZZNORD", "datum": "2023-09-12", "stueck": "4"}]}, "2023-12-31")
    bid = b.buchung("wahldividende", "2023-09-21", NORD, dok, 1, stueck_e6=4 * 10**6, netto_ct=4620)
    return b.frage("kapitalmassnahme", "tag_pruefen", f"kapitalmassnahme:tag_pruefen:{bid}", buchung=bid, isin=NORD, text="Der Tag dieser Buchung weicht vom Beleg ab.",
                   daten={"datum": "2023-09-21", "anschaffung": "2023-09-12", "quelle": "Zahltag laut Jahresübersicht der Bank 2023"})


def _fraglich(name, unterart, art, umsatz, isin, text, kennung=None, rohname=None):
    @fall(name)
    def _(b):
        dok = b.auszug(umsatz, name=f"Kontoauszug {_nr(name)}.pdf")
        bid = b.buchung(art, umsatz["buchungstag"], isin, dok, 1, stueck_e6=None if art == "steuer" else round(float(umsatz["stueck"]) * 10**6), netto_ct=round(float(umsatz["betrag"]) * 100))
        if kennung:
            b.con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'anrecht', ?)", (kennung, b.papier(isin)))
        return b.frage("kapitalmassnahme", unterart, f"kapitalmassnahme:{unterart}:{kennung or bid}", buchung=bid, isin=isin, text=text,
                       daten={"buchungen": [bid], "zeilen": [[dok, 1]], "kennung": kennung, "name": rohname, "stueck": umsatz["stueck"]})


_fraglich("kapitalmassnahme/steuer_pruefen", "steuer_pruefen", "steuer", _umsatz(betrag="-120.00", kategorie="kapitaltransaktion", name="STERNWARTE BAU AG", isin=STRN, stueck="6", text="Kapitalmaßnahme"), STRN,
          "Diese Belastung ist als Steuer zu einer Kapitalmaßnahme gebucht. Der Betrag passt eher zum Preis neuer Stücke. Stimmt die Buchung?")
_fraglich("kapitalmassnahme/gutschrift_pruefen", "gutschrift_pruefen", "kapitalrueckzahlung", _umsatz(betrag="17.50", kategorie="kapitaltransaktion", name="KRANICH LOGISTIK AG", stueck="50", text="Kapitaltransaktion"), KRAN,
          "Diese Gutschrift ist als Kapitalrückzahlung gebucht; die Bank nennt keine Art. Stimmt die Buchung?")
_fraglich("kapitalmassnahme/anrecht_pruefen", "anrecht_pruefen", "dividende", _umsatz(betrag="12.80", kategorie="ertrag", name="NORDLICHT WASSERSTOFF SE ANRECHTE", isin=None, wkn="ZZNWAR", stueck="40", text="Dividende"), NORD,
          "Das Anrecht „NORDLICHT WASSERSTOFF SE ANRECHTE“ ist dem Papier „Nordlicht Energie AG“ zugeordnet; der Name stimmt nur im ersten Wort überein.", "ZZNWAR", "NORDLICHT WASSERSTOFF SE ANRECHTE")



def viele_anrechte(pfad, n=12, papiere=(NORD,)):
    """n Fragen derselben Art zu verschiedenen Anrechten (reihum auf die Papiere verteilt): {Name des Anrechts: ID der Frage}. Für die Sammelansicht."""
    con = sqlite3.connect(pfad)
    b, aus = Bau(con, Path(pfad).parent), {}
    for i in range(1, n + 1):
        name, wkn, tag = f"NORDLICHT {'WIND SOLAR WASSER GAS NETZ BAU SEE BERG TAL WALD FELD LUFT'.split()[(i - 1) % 12]} SE ANRECHTE", f"ZZNW{i:02d}", f"2026-03-{i:02d}"
        u = _umsatz(buchungstag=tag, betrag=f"{i}.80", kategorie="ertrag", name=name, isin=None, wkn=wkn, stueck=str(10 + i), text="Dividende")
        dok, isin = b.auszug(u, name=f"Kontoauszug {i:02d}.pdf"), papiere[i % len(papiere)]
        bid = b.buchung("dividende", tag, isin, dok, 1, stueck_e6=(10 + i) * 10**6, netto_ct=i * 100 + 80)
        con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'anrecht', ?)", (wkn, b.papier(isin)))
        aus[name] = b.frage("kapitalmassnahme", "anrecht_pruefen", f"kapitalmassnahme:anrecht_pruefen:{wkn}", buchung=bid, isin=isin, text=f"Das Anrecht „{name}“ ist einem Papier zugeordnet.",
                            daten={"buchungen": [bid], "zeilen": [[dok, 1]], "kennung": wkn, "name": name, "stueck": str(10 + i)})
    con.commit()
    con.close()
    return aus


# --- einstand_offen
@fall("einstand_offen")
def _(b):
    dok = b.beleg("Eingang Lindenhof.pdf", {"art": "einlieferung", "isin": LIND, "name": "LINDENHOF IMMOBILIEN AG", "datum": "2024-02-05", "stueck": "30"}, belegart="depotuebertrag")
    return b.frage("einstand_offen", None, buchung=b.buchung("einlieferung", "2024-02-05", LIND, dok, stueck_e6=30 * 10**6), isin=LIND)


@fall("einstand_offen/erloes_offen")
def _(b):
    dok = b.beleg("Abgang Lindenhof.pdf", {"art": "auslieferung", "isin": LIND, "name": "LINDENHOF IMMOBILIEN AG", "datum": "2025-03-19", "stueck": "5"}, belegart="depotuebertrag")
    return b.frage("einstand_offen", "erloes_offen", buchung=b.buchung("auslieferung", "2025-03-19", LIND, dok, stueck_e6=5 * 10**6, brutto_ct=None), isin=LIND)


@fall("einstand_offen/pruefen")
def _(b):
    return b.frage("einstand_offen", "pruefen", buchung=b.buchung("einlieferung", "2023-02-06", LIND, stueck_e6=10**7, netto_ct=26000, einstand_quelle="marktwert"), isin=LIND)


@fall("einstand_offen/uebertrag_abweichung")
def _(b):
    b.con.execute("INSERT OR IGNORE INTO depot(id, name, bank_nummern) VALUES ('alt', 'Altes Depot', '[]')")
    b.buchung("kauf", "2019-03-04", LIND, depot_id="alt", stueck_e6=20 * 10**6, netto_ct=50000)
    aus = b.buchung("auslieferung", "2024-02-01", LIND, depot_id="alt", stueck_e6=20 * 10**6, brutto_ct=None)
    ein = b.buchung("einlieferung", "2024-02-05", LIND, stueck_e6=20 * 10**6, netto_ct=48000, einstand_quelle="eigen")
    return b.frage("einstand_offen", "uebertrag_abweichung", f"einstand_offen:uebertrag:{ein}:48000:None:50000", buchung=ein, isin=LIND,
                   daten={"auslieferung_id": aus, "alt_ct": 50000, "eigen_ct": 48000, "tage": ["2019-03-04"], "tag_eigen": None})


# --- bestand_abweichung und Kurse
@fall("bestand_abweichung")
def _(b):
    dok = b.bericht("2026-09-30", [(MOEN, "MOEWE NETZE AG", 35, 20.5)])
    return b.frage("bestand_abweichung", None, f"bestand_abweichung:eigen:2026-09-30:{b.papier(MOEN)}", dok=dok, isin=MOEN, daten={"stichtag": "2026-09-30", "ursache": "U5", "bank": 35, "app": 50, "vorschlag": {"art": "verkauf", "stueck": 15}})


@fall("wahl")
def _(b):
    dok = b.bericht("2026-11-30", [(STRN, "STERNWARTE BAU AG", 99, 19.0)])
    b.con.execute("INSERT OR IGNORE INTO abgleich(depot_id, stichtag, papier_id, bank_e6, app_e6, status) VALUES ('eigen', '2026-11-30', ?, 99000000, 66000000, 'abweichung')", (b.papier(STRN),))
    return b.frage("bestand_abweichung", None, f"bestand_abweichung:eigen:2026-11-30:{b.papier(STRN)}", dok=dok, isin=STRN, daten={"stichtag": "2026-11-30", "ursache": "U2", "bank": 99, "app": 66})


@fall("bestand_abweichung/ueberverkauf")
def _(b):
    dok = b.beleg("Verkauf Kranich.pdf", {**KAUF, "art": "verkauf", "stueck": "5000", "endbetrag": "62500.00", "endbetrag_eur": "62500.00"})
    return b.frage("bestand_abweichung", "ueberverkauf", f"bestand_abweichung:ueberverkauf:eigen:{KRAN}", dok=dok, isin=KRAN, daten={"wartet": True, "depot": "eigen", "isin": KRAN, "belege": [dok], "anzahl": 1})


@fall("kurs_unplausibel/quelle_pruefen")
def _(b):
    dok = b.bericht("2026-10-30", [(ALPG, "ALPENGLAS HOLDING", 25, 99.0)])
    return b.frage("kurs_unplausibel", "quelle_pruefen", isin=ALPG, dok=dok, daten={"stichtag": "2026-10-30", "stichtage": ["2026-10-30"], "anzahl": 1, "von": "2026-10-30", "bis": "2026-10-30"})


_kursfrage("kurs_unplausibel", None, POLA, {"tag": "2026-11-06"}, kurse=[("2026-11-06", "2026-11-06", 1.62)])
_kursfrage("kurs_unplausibel/anderes_papier", "anderes_papier", POLA, {"tag": "2026-12-11", "kurs": 8.42, "waehrung": "USD", "herkunft": {"symbol": "POLA.MU", "namen": ["Polarfuchs Brewing Corp."], "boerse": "NYQ"}})
_kursfrage("kurs_unplausibel/waehrungswechsel", "waehrungswechsel", POLA, {"tag": "2026-12-11", "kurs": 58.41, "waehrung": "EUR"}, ende="EUR")
_kursfrage("kurs_unplausibel/keine_kurse", "keine_kurse", MOEN, None, ende="2026-11-20", bis="2026-11-20")
_kursfrage("kurs_unplausibel/kurs_veraltet", "kurs_veraltet", MOEN, {"tag": "2026-11-27"}, bis="2026-11-27")
_kursfrage("kurs_unplausibel/einheitenwechsel", "einheitenwechsel", "ZZ00KUPF0007", {"tag": "2026-11-06"}, kurse=[("2000-01-01", "2026-11-05", 0.01)])


def anlegen(con, ordner=None, nur=None) -> dict:
    """Alle (oder die genannten) Fragen in die Datenbank legen: {Name: ID der Frage}. Kein Beleg wartet danach auf einen Lauf."""
    b = Bau(con, ordner)
    aus = {n: fn(b) for n, fn in FAELLE.items() if nur is None or n in nur}
    con.commit()
    return aus


def in_datei(pfad, nur=None, bilder=False) -> dict:
    """Wie anlegen, in die Kontodatenbank eines Musterservers."""
    con = sqlite3.connect(pfad)
    try:
        return anlegen(con, Path(pfad).parent if bilder else None, nur)
    finally:
        con.close()


def _nachlauf_abwarten(pfad, hoechstens=10):
    """Nach einer Antwort entscheidet der Server die wartenden Belege im Hintergrund; er soll damit nicht in den nächsten Fall schreiben."""
    ende = time.monotonic() + hoechstens
    while time.monotonic() < ende:
        with contextlib.closing(sqlite3.connect(pfad)) as con:
            if not con.execute("SELECT 1 FROM einstellung WHERE schluessel = 'wartende_bis'").fetchone():
                return
        time.sleep(0.05)


def je_fall(pfad, nur=None, bilder=True):
    """Fall für Fall (Name, ID der Frage) im Bestand eines Musterservers; vor jedem steht wieder der Ausgangsstand, damit sich die
    Buchungen der Fälle nicht gegenseitig als „schon eingetragen“ finden."""
    anfang = sqlite3.connect(":memory:")
    con = sqlite3.connect(pfad)
    con.backup(anfang)
    con.close()
    try:
        for name in FAELLE if nur is None else nur:
            con = sqlite3.connect(pfad)
            anfang.backup(con)
            con.close()
            yield name, in_datei(pfad, [name], bilder)[name]
            _nachlauf_abwarten(pfad)
    finally:
        _nachlauf_abwarten(pfad)
        con = sqlite3.connect(pfad)
        anfang.backup(con)
        con.close()
        anfang.close()

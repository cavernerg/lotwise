"""Gesamtexport zurückspielen und ZIP der Belege (Form in ausgabe/export_gesamt.py).

Gesamtexport: nur in eine leere Datenbank des Kontos (sonst 409 nicht_leer), als EINE Transaktion, zeilenweise aus dem ZIP gelesen
(Speicher klein). Die Datei ist fremde Eingabe: Tabellen- und Spaltennamen müssen im Schema stehen (geschrieben werden die Namen aus
dem Schema, nie Text aus der Datei); jeder Wert wird nach Spalte geprüft (Typ, Bereich, Datum, JSON-Form, keine Steuerzeichen);
was Lotwise selbst einmal so gespeichert haben kann, hält dabei nicht auf (_altbestand, OHNE_STICHTAG, ALTE_WAEHRUNG);
Einstellungen nur bekannte mit passender Form; alle CHECKs und Trigger des Schemas gelten, Verweise werden am Ende geprüft. Danach
rechnet dieselbe Transaktion einmal die Auswertung (GET /api/depot), die Zuordnungen und die offenen Vorgänge; schlägt etwas fehl,
geht alles zurück. Pfade der Dokumente setzt Lotwise selbst. Ältere Schemastände hebt ANHEBEN Stufe für Stufe an, neuere werden
abgelehnt. datenstand danach: größer als vorher und als im Export, damit kein ETag eines früheren Stands wieder passt.
ZIP der Belege: jede Datei läuft durch den normalen Belegweg (erst lesen, dann übernehmen); fehlt zu einem vorhandenen Dokument nur die Datei
(nach einem Gesamtexport), wird sie über die SHA-256 wieder abgelegt, aber erst, wenn auch sie gelesen und geprüft ist wie jeder Upload."""
import hashlib
import io
import json
import math
import re
import sqlite3
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path

from lotwise import db, waehrung
from lotwise.ausgabe.export_gesamt import BETRIEB, FORMAT, KOPF   # BETRIEB: beim Einspielen übergangen, neu gebildet
from lotwise.einlesen import annahme, datei_gemeinsam as g, kontobuchungen, papier_selbst
from lotwise.kern.ableitung import BELEGFELDER
from lotwise.kern.buchen import Konflikt, Regelverstoss, tag_oder_leer
from lotwise.kern.regeln import TEXT_SONST
from lotwise.kurse import stammdaten
from lotwise.lesen import kind

MAX_BYTES = 50 * 2**20            # ZIP, wie die Grenze für Uploads
MAX_ENTPACKT = 512 * 2**20        # alle Tabellen zusammen
# Ein echter Export wird entpackt 8- bis 20-mal so groß (gemessen am Musterdepot und an Beständen mit bis zu 4.800 Belegen und 400.000 Kursen)
VERHAELTNIS, VERHAELTNIS_AB = 50, 4 * 2**20
MAX_ZEILE = 4 * 2**20             # eine Zeile (größter Extrakt)
MAX_ZEILEN = 5_000_000
MAX_DATENSTAND = 10**12
GRENZE = 10**15                   # Cent bzw. Millionstel (zahlen.GRENZE)
ANHEBEN = {v: lambda tabelle, spalten, zeile: (spalten, zeile) for v in (1, 2, 3)}   # {Version: fn(tabelle, spalten, zeile) -> (spalten, zeile)}, zeile None = Kopfzeile
# Tabellen, die eine Stufe neu anlegt: ein Export von davor hat sie nicht, sie bleiben leer (Kontobewegungen trägt der Nachlauf nach)
NEU_IN = {2: ("bankkonto", "kontoauszug", "kontoregel", "kontobewegung", "kontobewegung_fundstelle", "kontobewegung_verlauf"),
          3: ("ki_vorgang", "ki_ziel"), 4: ("kontobuchung", "kontobuchung_verlauf")}
ERSETZT = ("ki_ziel", "ki_vorgang", "einstellung", "depot", "lauf", "devisenkurs")   # dürfen in der leeren App schon Zeilen haben; werden ersetzt
VERLOREN = ["PDF-Dateien (danach das ZIP der Belege einspielen)", "Konten und Anmeldung"]
NACHTRAGEN = ("storno_von", "gehoert_zu")   # Trigger prüfen den Bezug beim Einfügen: erst nach allen Buchungen setzen
DATUM = {"datum", "ex_tag", "datum_von", "datum_bis", "gueltig_bis", "belegdatum", "stichtag", "datum_letzte_buchung", "buchungstag", "valuta",
         "von", "bis", "saldo_alt_datum"}
TAG_FORM = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# So wie gelesen gespeichert, ohne Prüfung: Ein Tag, den es nicht gibt, und eine Zahl außerhalb des Bereichs werden hier leer
TAG_LEERBAR = {("dokument", "belegdatum"), ("kontoauszug", "von"), ("kontoauszug", "bis"), ("kontoauszug", "saldo_alt_datum"), ("bestand_bank", "datum_letzte_buchung")}
ZAHL_LEERBAR = {("kontoauszug", "saldo_alt_kw"), ("kontoauszug", "saldo_neu_kw"), ("bestand_bank", "kurs")}
# Hier ist der Stichtag Pflicht: Gibt es ihn nicht, bleibt die Zeile weg (die Auswertung scheiterte an ihr). Das Leseergebnis des Belegs bleibt
OHNE_STICHTAG = ("bestand_bank", "abgleich")
# Währungen, die hier früher in anderer Form gespeichert wurden, mit ihrer Höchstlänge: Sie bleiben stehen, der Abgleich nennt sie (waehrung.ungueltige)
ALTE_WAEHRUNG = {"papier.waehrung": 3, "kurs.waehrung": 3, "buchung.waehrung_fw": 3, "buchung.kurs_waehrung": TEXT_SONST}
ZEIT = {"zeit"}
ZEITPUNKT = {"eingang", "erstellt", "erledigt", "start", "ende", "abgerufen", "zurueckgenommen", "ausgeblendet", "angelegt"}
BETRAG = re.compile(r".*_(ct|e6|kw)$")
JSON_FORM = {("einstellung", "wert"): None, ("depot", "bank_nummern"): list, ("pruefpunkt", "daten"): dict, ("extrakt", "daten"): dict, ("korrektur", "wert_alt"): None, ("ki_vorgang", "umfang"): dict,
             ("korrektur", "wert_neu"): None, ("kontobuchung", "andere"): list, ("kontobuchung_verlauf", "wert_alt"): dict, ("kontobuchung_verlauf", "wert_neu"): dict}
EINSTELLUNGEN = {
    "verbrauchsfolge": lambda w: w in ("fifo", "lifo", "anteilig"),
    "datenstand": lambda w: isinstance(w, int) and not isinstance(w, bool) and 0 <= w <= MAX_DATENSTAND,
    "muster": lambda w: isinstance(w, bool),
    "zurueckgenommene_belege": lambda w: __import__("lotwise.einlesen.von_hand", fromlist=["x"]).form_ok(w),
    "verweise_umhaengen": lambda w: __import__("lotwise.einlesen.von_hand", fromlist=["x"]).form_ok(w),
    "depot_ignoriert": lambda w: isinstance(w, list) and all(isinstance(x, str) and x.isdigit() and len(x) <= 40 for x in w),
    "verrechnungskonten": lambda w: isinstance(w, dict) and all(k.isdigit() and len(k) <= 40 and (v is None or isinstance(v, str))
                                                                 for k, v in w.items()),
    "schluessel_salz": lambda w: isinstance(w, str) and re.fullmatch(r"[0-9a-f]{16,128}", w) is not None,
    "stapel_angelegt": lambda w: __import__("lotwise.einlesen.stapel", fromlist=["x"]).angelegt_form_ok(w),
    # Antworten auf die Frage nach Erstattungen ohne Papierangabe (konto.ENTSCHIEDEN)
    "erstattung_depot": lambda w: isinstance(w, dict) and all(re.fullmatch(r"[0-9]{1,15}:[0-9]{1,9}", k) and isinstance(v, str)
                                                              and 0 < len(v) <= 200 for k, v in w.items()),
    # was zu den Kursen eines Papiers festgelegt ist (kurse.festlegung)
    "kurs_einheit": lambda w: isinstance(w, dict) and all(re.fullmatch(r"[0-9]{1,15}", k) and isinstance(v, list) and all(
        isinstance(x, list) and len(x) == 2 and _datum_ok(x[0]) and x[1] in (0.01, 1, 100) for x in v) for k, v in w.items()),
    "kurs_waehrung": lambda w: isinstance(w, dict) and all(re.fullmatch(r"[0-9]{1,15}", k) and isinstance(v, dict) and all(
        isinstance(x, str) and re.fullmatch(r"[A-Za-z]{3}", x) for x in (*v, *v.values())) for k, v in w.items()),
    # Vergleichsindizes (kurse.indizes)
    "index_standard": lambda w: isinstance(w, str) and 0 < len(w) <= 60,
    "vergleichsindizes": lambda w: isinstance(w, list) and len(w) <= 50 and all(
        isinstance(x, dict) and set(x) == {"schluessel", "name", "isin", "fonds"}
        and all(isinstance(v, str) and 0 < len(v) <= 200 for v in x.values()) for x in w),
}
MAX_KURSE = 2_000_000


def _fehler(text):
    return Regelverstoss("Gesamtexport ungültig: " + text, {"datei": text})


def _datei(roh):
    """bytes oder Datei-Objekt -> ZipFile (prüft die Größe, ohne alles zu lesen)."""
    f = io.BytesIO(roh) if isinstance(roh, (bytes, bytearray)) else roh
    f.seek(0, 2)
    if f.tell() > MAX_BYTES:
        raise _fehler(f"größer als {MAX_BYTES // 2**20} MiB")
    try:
        return g.zip_oeffnen(f)
    except g.Unlesbar as e:
        raise _fehler(e.grund) from None


class _Leser:
    """Zeilen einer Tabelle aus dem ZIP, mit Grenzen für Zeilenlänge und entpackte Gesamtgröße."""

    def __init__(self, z):
        self.z, self.summe, self.zeilen, self.grenze = z, 0, 0, g.entpackt_hoechstens(z, MAX_ENTPACKT, VERHAELTNIS_AB, VERHAELTNIS)

    @contextmanager
    def _offen(self, name):
        """Ein Eintrag mit falscher Prüfsumme oder kaputtem Datenstrom fällt erst beim Lesen auf."""
        try:
            with self.z.open(name) as f:
                yield f
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError):
            raise _fehler(f"{name[:40]} beschädigt") from None

    def json(self, name, rest_ok=False):
        with self._offen(name) as f:
            roh = f.read(MAX_ZEILE + 1)
        if len(roh) > MAX_ZEILE:
            raise _fehler(f"{name} zu groß")
        self.summe += len(roh)
        return _laden(roh, name)

    def zeilen_von(self, name):
        with self._offen(name) as f:
            nr = 0
            while zeile := f.readline(MAX_ZEILE + 1):
                nr += 1
                self.summe += len(zeile)
                self.zeilen += 1
                if len(zeile) > MAX_ZEILE or not zeile.endswith(b"\n"):
                    raise _fehler(f"{name}, Zeile {nr}: zu lang oder abgeschnitten")
                if self.summe > self.grenze or self.zeilen > MAX_ZEILEN:
                    raise _fehler("entpackt zu groß")
                yield nr, _laden(zeile, f"{name}, Zeile {nr}")


def _laden(roh, wo):
    try:
        return json.loads(roh.decode("utf-8"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise _fehler(f"{wo}: kein gültiges JSON") from None


def _schema(con):
    return {r[0]: [c[1] for c in con.execute(f'PRAGMA table_info("{r[0]}")')]
            for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")}


def kopf(z) -> dict:
    """Kopf lesen und prüfen; gibt ihn mit `schema_original`."""
    try:
        k = _Leser(z).json(KOPF)
    except KeyError:
        raise _fehler("kein Gesamtexport von Lotwise") from None
    if not isinstance(k, dict) or k.get("format") != FORMAT:
        raise _fehler("kein Gesamtexport von Lotwise")
    v = k.get("schema_version")
    if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v < 10**6:
        raise _fehler("schema_version fehlt")
    if v > db.SCHEMA_VERSION:
        raise _fehler(f"aus einer neueren Lotwise-Version (Schema {v}); bitte Lotwise aktualisieren")
    for x in range(v, db.SCHEMA_VERSION):
        if x not in ANHEBEN:
            raise _fehler(f"Schema {x} lässt sich nicht anheben")
    t = k.get("tabellen")
    if not isinstance(t, list) or not all(isinstance(x, dict) and isinstance(x.get("name"), str) and isinstance(x.get("zeilen"), int)
                                          and not isinstance(x.get("zeilen"), bool) for x in t):
        raise _fehler("tabellen fehlen")
    namen = [f"{x['name']}.jsonl" for x in t]
    im_zip = z.namelist()
    if len(set(namen)) != len(namen) or len(set(im_zip)) != len(im_zip):
        raise _fehler("Tabelle doppelt")
    if set(im_zip) - set(namen) - {KOPF}:
        raise _fehler("fremde Datei im ZIP")
    if fehlt := [n for n in namen if n not in im_zip]:
        raise _fehler("Datei fehlt im ZIP: " + ", ".join(n[:40] for n in fehlt[:3]))
    if any(x["zeilen"] < 0 or x["zeilen"] > (MAX_KURSE if x["name"] == "kurs" else MAX_ZEILEN) for x in t):
        raise _fehler(f"zu viele Zeilen (Kurse höchstens {MAX_KURSE})")
    g.nicht_zu_viele(sum(x["zeilen"] for x in t if x["name"] == "buchung"), g.MAX_BUCHUNGEN_GESAMT)
    return {**k, "schema_original": v}


def _datum_ok(w):
    return tag_oder_leer(w) is not None


def _altbestand(tabelle, spalte, w):
    """Der Wert, wie er eingespielt wird. Leer oder gekürzt wird nur, was Lotwise selbst so gespeichert haben kann; alles andere prüft _wert."""
    feld = (tabelle, spalte)
    if isinstance(w, str):
        w = w.replace("\0", "")
        if feld in TAG_LEERBAR and TAG_FORM.fullmatch(w) and not _datum_ok(w):
            return None
        if feld == ("dokument", "dateiname"):          # früher nach dem Kürzen auf 200 Zeichen mit Leerzeichen am Ende
            return w.strip()
    elif feld in ZAHL_LEERBAR and type(w) in (int, float) and abs(w) >= GRENZE and (type(w) is float or abs(w) < 2**63):
        return None
    return w


def _wert(tabelle, spalte, w):
    """Fehlertext oder None. Typen prüft SQLite selbst (STRICT); hier Bereich, Form und Zeichen."""
    if w is None:
        return None
    if isinstance(w, bool) or not isinstance(w, (int, float, str)):
        return "Wert ist weder Zahl noch Text"
    if isinstance(w, int) and not (-2**53 < w < 2**53 and (not BETRAG.match(spalte) or abs(w) < GRENZE)):
        return "Zahl außerhalb des Bereichs"
    if isinstance(w, float) and not (math.isfinite(w) and abs(w) < 1e15):
        return "Zahl außerhalb des Bereichs"
    if isinstance(w, str):
        if spalte in ("waehrung", "kurs_waehrung", "waehrung_fw") and not waehrung.passt(f"{tabelle}.{spalte}", w) \
                and not (len(w) <= ALTE_WAEHRUNG.get(f"{tabelle}.{spalte}", -1) and w.isprintable()):
            return "Währung: " + waehrung.TEXT
        if "\0" in w or any(0xD800 <= ord(ch) <= 0xDFFF for ch in w):
            return "Text mit unzulässigen Zeichen"
        if spalte in DATUM and not _datum_ok(w):
            return "kein gültiges Datum"
        if spalte in ZEIT and not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]", w):
            return "keine gültige Uhrzeit"
        if spalte in ZEITPUNKT and not (re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}", w) and _datum_ok(w[:10])):
            return "kein gültiger Zeitpunkt"
        if (tabelle, spalte) in JSON_FORM:
            try:
                x = json.loads(w)
            except (ValueError, RecursionError):
                return "kein gültiges JSON"
            form = JSON_FORM[(tabelle, spalte)]
            if form is not None and not isinstance(x, form):
                return "JSON in falscher Form"
            if tabelle == "depot" and not all(isinstance(n, str) and n.isdigit() and len(n) <= 40 for n in x):
                return "Depotnummern nur aus Ziffern"
        if (tabelle, spalte) == ("papier", "isin") and not (stammdaten.KENNUNG.fullmatch(w) or w.isprintable()):      # früher war jede Kennung erlaubt
            return "Kennung mit unzulässigen Zeichen"
        if (tabelle, spalte) == ("dokument", "dateiname") and annahme.dateiname(w) != w:
            return "Dateiname mit Pfad oder Steuerzeichen"
    return None


def _passt(art, w):
    """Wert zum Spaltentyp der Tabelle (INTEGER, REAL, TEXT); null geht immer."""
    if w is None:
        return True
    if art == "TEXT":
        return isinstance(w, str)
    if isinstance(w, float):
        return art == "REAL" and math.isfinite(w)
    return isinstance(w, int) and abs(w) < 2**53


def _verlauf_fehler(name, z, arten):
    """Name der ersten Spalte, deren Inhalt kein Verlauf ist, wie Lotwise ihn schreibt, sonst None. Diese Werte setzt eine Rücknahme wieder
    ein, ihre Felder werden dabei Spaltennamen: nur bekannte Felder, je mit dem Typ ihrer Spalte. z: {Spalte: Wert}, Form geprüft (_wert)."""
    lies = lambda s: None if z.get(s) is None else json.loads(z[s])        # noqa: E731
    ganze = lambda w: isinstance(w, list) and all(type(x) is int for x in w)        # noqa: E731
    if name == "kontobuchung":
        return None if z.get("andere") is None or kontobuchungen.schluessel_ok(z["andere"]) else "andere"
    if name == "ki_vorgang":
        return None if all(type(n) is int for n in (lies("umfang") or {}).values()) else "umfang"
    if name == "kontobuchung_verlauf":
        return next((s for s in ("wert_alt", "wert_neu") if z.get(s) is not None and not kontobuchungen.verlauf_ok(lies(s))), None)
    feld = z.get("feld")
    spalten = arten["buchung" if z.get("buchung_id") is not None else "papier"]
    felder = lambda w, erlaubt: isinstance(w, dict) and all(k in erlaubt and _passt(spalten[k], v) for k, v in w.items())        # noqa: E731

    def ok(w):
        if w is None:
            return True
        if feld == "kennung":
            return papier_selbst.verlauf_ok(w)
        if feld == "beleg_verknuepft":            # Werte von Hand davor oder die Verknüpfung (kern/verknuepfen.py)
            return felder(w, BELEGFELDER) or isinstance(w, dict) and set(w) <= {"dokumente", "rolle", "werte", "weitere", "angewandt"} \
                and ganze(w.get("dokumente")) and ganze(w.get("weitere", [])) and isinstance(w.get("rolle"), str) \
                and isinstance(w.get("angewandt", False), bool) and felder(w.get("werte"), spalten)
        return feld in spalten and _passt(spalten[feld], w)
    return next((s for s in ("wert_alt", "wert_neu") if not ok(lies(s))), None)


VERLAEUFE = ("korrektur", "kontobuchung", "kontobuchung_verlauf", "ki_vorgang")
LEERER_STAPEL = "zurueckgenommen IS NOT NULL AND NOT EXISTS (SELECT 1 FROM buchung b WHERE b.stapel_id = stapel.id)"


VORGABE_INDEX = "ist_index = 1 AND isin LIKE 'IDX-%'"     # Vergleichsindizes (kurse.indizes): ersetzbar wie die Einstellungen
NUR_AUSNAHME = {"stapel": LEERER_STAPEL, "papier": VORGABE_INDEX,
                "kurs": f"papier_id IN (SELECT id FROM papier WHERE {VORGABE_INDEX})"}


def leer(con) -> bool:
    """Keine Daten außer ersetzbaren (Einstellungen, Depots, Läufe, Devisen, Vergleichsindizes mit ihren Kursen) und
    zurückgenommenen, leeren Stapeln."""
    return all(con.execute(f'SELECT NOT EXISTS (SELECT 1 FROM "{n}"{" WHERE NOT (" + NUR_AUSNAHME[n] + ")" if n in NUR_AUSNAHME else ""})')
               .fetchone()[0] for n in _schema(con) if n not in ERSETZT)


def _pfad(sha):
    return f"{sha[:2]}/{sha}.pdf"


def _tabellen_lesen(z, k, schema):
    """[(Tabelle, Spalten wie im Schema, Zeilen-Iterator)] in Schemareihenfolge; prüft Namen und Spalten."""
    angesagt = {x["name"]: x["zeilen"] for x in k["tabellen"]}
    if unbekannt := [n for n in angesagt if n not in schema]:
        raise _fehler("Tabelle unbekannt: " + ", ".join(n[:40] for n in unbekannt[:3]))
    neu = {t for v in range(k["schema_original"] + 1, db.SCHEMA_VERSION + 1) for t in NEU_IN.get(v, ())}
    if fehlt := [n for n in schema if n not in angesagt and n not in neu]:
        raise _fehler("Tabelle fehlt: " + ", ".join(fehlt[:5]))
    leser, aus = _Leser(z), []
    for name, echt in schema.items():
        if name not in angesagt:
            continue
        zeilen = leser.zeilen_von(f"{name}.jsonl")
        try:
            _, alt = next(zeilen)
        except StopIteration:
            raise _fehler(f"{name}: Spalten fehlen") from None
        spalten = alt
        for v in range(k["schema_original"], db.SCHEMA_VERSION):
            spalten, _ = ANHEBEN[v](name, spalten, None)
        if not isinstance(spalten, list) or not spalten or not all(isinstance(s, str) and s in echt for s in spalten) \
                or len(set(spalten)) != len(spalten):
            raise _fehler(f"{name}: Spalte unbekannt, doppelt oder keine")
        aus.append((name, alt, [echt[echt.index(s)] for s in spalten], zeilen, angesagt[name]))
    return aus


def vorschau(con, roh) -> dict:
    z = _datei(roh)
    k = kopf(z)
    schema = _schema(con)
    unbekannt = [x["name"] for x in k["tabellen"] if x["name"] not in schema]
    if unbekannt:
        raise _fehler("Tabelle unbekannt: " + ", ".join(n[:40] for n in unbekannt[:3]))
    return {"format": "gesamt", "sha256": _sha(roh), "schon_importiert": None,
            "tabellen": {x["name"]: x["zeilen"] for x in k["tabellen"]}, "schema_version": k["schema_original"], "leer": leer(con),
            "verloren": VERLOREN, "datenstand": db.datenstand(con)}


def _sha(roh):
    if isinstance(roh, (bytes, bytearray)):
        return hashlib.sha256(roh).hexdigest()
    h = hashlib.sha256()
    roh.seek(0)
    while teil := roh.read(2**20):
        h.update(teil)
    return h.hexdigest()


def _einfuegen(c, name, alt, spalten, zeilen, angesagt, version):
    sql = f'INSERT INTO "{name}"({",".join(chr(34) + s + chr(34) for s in spalten)}) VALUES ({",".join("?" * len(spalten))})'
    spaeter, n, stapel = [], 0, []
    arten = {t: {r[1]: r[2] for r in c.execute(f"PRAGMA table_info({t})")} for t in ("buchung", "papier")} if name in VERLAEUFE else None
    for nr, z in zeilen:
        s_ = alt
        for v in range(version, db.SCHEMA_VERSION):
            s_, z = ANHEBEN[v](name, s_, z)
        if not isinstance(z, list) or len(z) != len(spalten):
            raise _fehler(f"{name}, Zeile {nr}: falsche Form")
        z = [_altbestand(name, s, w) for s, w in zip(spalten, z)]
        if name in OHNE_STICHTAG and "stichtag" in spalten and isinstance(t := z[spalten.index("stichtag")], str) and TAG_FORM.fullmatch(t) and not _datum_ok(t):
            n += 1
            continue
        for s, w in zip(spalten, z):
            if f := _wert(name, s, w):
                raise _fehler(f"{name}, Zeile {nr}, Spalte {s}: {f}")
        if arten and (s := _verlauf_fehler(name, dict(zip(spalten, z)), arten)):
            raise _fehler(f"{name}, Zeile {nr}, Spalte {s}: unbekanntes Feld oder Wert in falscher Form")
        if name == "einstellung":
            if not isinstance(z[spalten.index("wert")], str) or not isinstance(z[spalten.index("schluessel")], str):
                raise _fehler(f"einstellung, Zeile {nr}: Schlüssel oder Wert fehlt")
            schluessel, wert = z[spalten.index("schluessel")], json.loads(z[spalten.index("wert")])
            if schluessel in BETRIEB:
                n += 1
                continue
            pruefung = EINSTELLUNGEN.get(schluessel)
            if pruefung is None or not pruefung(wert):
                raise _fehler(f"einstellung, Zeile {nr}: unbekannt oder Wert in falscher Form")
        if name == "ki_vorgang":   # die Schlüssel von dort gelten hier nicht: Keiner von hier hat das hochgeladen. Der Name bleibt für die Anzeige
            z = [0 if s == "zugang" else w for s, w in zip(spalten, z)]
        if name == "dokument":   # Ablage immer in der eigenen Form: der Pfad aus der Datei wird nie benutzt
            sha = z[spalten.index("sha256")]
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise _fehler(f"dokument, Zeile {nr}: sha256 ungültig")
            z = [_pfad(sha) if s == "pfad" else w for s, w in zip(spalten, z)]
        if name == "buchung":
            z = list(z)
            for s in NACHTRAGEN:
                if s in spalten and z[spalten.index(s)] is not None:
                    spaeter.append((z[spalten.index("id")], s, z[spalten.index(s)]))
                    z[spalten.index(s)] = None
        stapel.append(z)
        n += 1
        if len(stapel) >= 1000:
            _schreiben(c, sql, name, stapel)
            stapel = []
    _schreiben(c, sql, name, stapel)
    if n != angesagt:
        raise _fehler(f"{name}: {n} Zeilen statt {angesagt}")
    for id_, s, w in spaeter:
        try:
            c.execute(f"UPDATE buchung SET {s} = ? WHERE id = ?", (w, id_))
        except sqlite3.Error:
            raise _fehler(f"buchung {id_}: {s} verletzt eine Regel") from None
    return n


def _schreiben(c, sql, name, zeilen):
    try:
        c.executemany(sql, zeilen)
    except (sqlite3.Error, OverflowError, UnicodeEncodeError, ValueError):
        raise _fehler(f"{name}: eine Zeile verletzt eine Regel") from None


def _probe(c):
    """Was nach dem Einspielen sofort gebraucht wird, einmal rechnen; ein Fehler rollt alles zurück."""
    from lotwise.ausgabe import depot_json
    from lotwise.einlesen import depots, offen, pruefliste
    from lotwise.kurse import splits
    try:
        json.dumps(depot_json.daten(c, "probe"), allow_nan=False)
        json.dumps(depots.zuordnungen(c), allow_nan=False)
        offen.offene_vorgaenge(c)
        for r in c.execute("SELECT * FROM pruefpunkt").fetchall():
            pruefliste.als_api(c, r, streng=True)
            if r["unterart"] == "split" and "selbst" in (d := json.loads(r["daten"] or "{}")) and not splits.selbst_vollstaendig(d["selbst"]):
                raise KeyError("selbst")
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError, sqlite3.Error):
        raise _fehler("die Daten lassen sich nicht auswerten") from None


def _verweise_angelegt(c):
    """stapel_angelegt nennt nur vorhandene Stapel, Depots und Papiere."""
    w = db.einstellung(c, "stapel_angelegt", {})
    for sid, v in w.items():
        if not c.execute("SELECT 1 FROM stapel WHERE id = ?", (int(sid),)).fetchone() \
                or any(not c.execute("SELECT 1 FROM depot WHERE id = ?", (d,)).fetchone() for d in v.get("depots", [])) \
                or any(not c.execute("SELECT 1 FROM papier WHERE id = ?", (p,)).fetchone() for p in v.get("papiere", [])):
            raise _fehler("stapel_angelegt verweist ins Leere")


def einspielen(con, roh) -> dict:
    z = _datei(roh)
    k = kopf(z)

    def fn(c):
        if not leer(c):
            raise Konflikt("Die App hat schon Daten; ein Gesamtexport geht nur in eine leere App.", grund="nicht_leer")
        vorher = db.datenstand(c)
        tabellen = _tabellen_lesen(z, k, _schema(c))
        c.execute("PRAGMA defer_foreign_keys = ON")
        for n in ERSETZT:
            c.execute(f'DELETE FROM "{n}"')
        c.execute(f"DELETE FROM stapel WHERE {LEERER_STAPEL}")
        c.execute(f"DELETE FROM kurs WHERE {NUR_AUSNAHME['kurs']}")
        c.execute(f"DELETE FROM papier WHERE {VORGABE_INDEX}")
        anzahl = {name: _einfuegen(c, name, alt, spalten, zeilen, angesagt, k["schema_original"])
                  for name, alt, spalten, zeilen, angesagt in tabellen}
        if c.execute("PRAGMA foreign_key_check").fetchone():
            raise _fehler("Verweise ins Leere")
        if f := papier_selbst.verlauf_fehler(c):
            raise _fehler("Verlauf der zusammengeführten Papiere, " + f)
        for schl, w in (("verbrauchsfolge", '"fifo"'), ("datenstand", "0")):
            c.execute("INSERT OR IGNORE INTO einstellung(schluessel, wert) VALUES (?, ?)", (schl, w))
        stand = json.loads(c.execute("SELECT wert FROM einstellung WHERE schluessel = 'datenstand'").fetchone()[0])
        c.execute("UPDATE einstellung SET wert = ? WHERE schluessel = 'datenstand'", (str(max(stand, vorher)),))
        _verweise_angelegt(c)
        _probe(c)
        from lotwise.kurse import indizes, quellen
        quellen.nach_dem_einspielen(c)
        indizes.vorgaben_anlegen(c)        # fehlen sie im Export (ältere Fassung), stehen sie danach wieder bereit
        return anzahl
    try:
        anzahl = db.schreibe(con, fn)   # die Nachbewertung läuft darin mit; scheitert sie, geht alles zurück
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError, sqlite3.Error):
        raise _fehler("die Daten lassen sich nicht nachbewerten") from None
    return {"tabellen": anzahl, "datenstand": db.datenstand(con)}


# --- ZIP der Belege ---

def _fehlt(con, ordner, sha):
    """Dokument mit dieser SHA-256 ist bekannt, aber seine Datei fehlt im Belegordner."""
    r = con.execute("SELECT pfad FROM dokument WHERE sha256 = ?", (sha,)).fetchone()
    return bool(r) and r[0] == _pfad(sha) and not (Path(ordner) / _pfad(sha)).is_file()


def _zip(roh):
    f = io.BytesIO(roh) if isinstance(roh, (bytes, bytearray)) else roh
    f.seek(0, 2)
    if f.tell() > MAX_BYTES:
        raise Regelverstoss("ZIP zu groß.", {"datei": f"höchstens {MAX_BYTES // 2**20} MiB"})
    try:
        return g.zip_dateien(f)
    except g.Unlesbar as e:
        raise Regelverstoss("ZIP nicht lesbar: " + e.grund, {"datei": e.grund}) from None


def belege_vorschau(con, roh, ordner) -> dict:
    dateien = _zip(roh)
    shas = {sha for _, sha, _ in dateien}
    bekannt = annahme.bekannte(con, list(shas))
    anhaengen = sum(_fehlt(con, ordner, s) for s in shas)
    return {"format": "belege", "sha256": _sha(roh), "schon_importiert": None, "dateien": len(dateien),
            "neu": len(shas - bekannt), "schon_vorhanden": len(bekannt) - anhaengen,
            "anhaengen": anhaengen, "datenstand": db.datenstand(con)}


def belege_lesen(con, roh, ordner, lesen=None) -> list:
    """Erster Schritt, ohne Schreibsperre: das ganze ZIP prüfen, dann jedes neue PDF einzeln lesen (ein Kindprozess je Datei). Fehlt zu einem
    bekannten Dokument nur die Datei, genügt der Filter, viele auf einmal (kind.filtern); was dabei offen bleibt, geht einzeln. Behalten werden nur die gelesenen Werte; die Datei holt belege_uebernehmen noch einmal aus dem ZIP."""
    dateien = _zip(roh)
    bekannt = annahme.bekannte(con, [sha for _, sha, _ in dateien])
    fehlend = {sha for sha in bekannt if _fehlt(con, ordner, sha)}
    gefiltert = kind.filtern([(sha, holen) for _, sha, holen in dateien if sha in fehlend]) if fehlend and lesen is None else {}
    bekannt -= fehlend - set(gefiltert)
    vorlagen = annahme.vorlesen([(name, holen) for name, _, holen in dateien], lesen, bekannt)
    for v, (_, sha, holen) in zip(vorlagen, dateien):   # auch abgewiesene: belege_uebernehmen erkennt daran, zu welchem Dokument die Datei weiter fehlt
        v.sha, v.daten = sha, holen
        if sha in gefiltert and not v.abgewiesen:
            v.gelesen, v.abgewiesen = {"zustand": "geprueft"}, gefiltert[sha]
    return vorlagen


def belege_uebernehmen(con, vorlagen, ordner, *, trocken=False, weiter=None) -> dict:
    """Zweiter Schritt, unter der Schreibsperre: fehlende Dateien bekannter Dokumente ablegen, wenn sie geprüft sind, alles andere wie jeder
    Upload (annahme.uebernehmen). Antwort wie POST /api/dokumente, dazu `angehaengt` und `nicht_angehaengt` (Dokumente, deren Datei weiter
    fehlt, weil sie nicht angenommen wurde). trocken: nichts speichern, auch keine Datei. weiter: wie dort."""
    angehaengt, rest, nicht = {}, [], set()
    for v in vorlagen:
        fehlt = v.sha not in angehaengt.values() and _fehlt(con, ordner, v.sha)
        if fehlt and (v.abgewiesen or not v.gelesen):
            nicht.add(v.sha)
        if fehlt and v.sha not in nicht:
            if not trocken:
                annahme.ablegen(ordner, v)
            angehaengt[v.nr] = v.sha
        else:
            rest.append(v)
    aus = annahme.uebernehmen(con, rest, ordner, trocken=trocken, weiter=weiter) if rest else \
        {"dateien": [], "summen": {k: 0 for k in annahme.ERGEBNISSE}, "von_selbst": {}, "datenstand": db.datenstand(con)}
    zeilen = dict(zip((v.nr for v in rest), aus["dateien"]))
    for v in vorlagen:
        if v.nr in angehaengt:
            dok = con.execute("SELECT id FROM dokument WHERE sha256 = ?", (v.sha,)).fetchone()[0]
            zeilen[v.nr] = {"datei": v.datei, "ergebnis": "schon_vorhanden", "dokument_id": dok, "angehaengt": True}
    aus["dateien"] = [zeilen[i] for i in sorted(zeilen)]
    aus["summen"] = {k: sum(z["ergebnis"] == k for z in aus["dateien"]) for k in annahme.ERGEBNISSE}
    aus["angehaengt"], aus["nicht_angehaengt"] = len(angehaengt), len(nicht)
    return aus


def belege_einspielen(con, roh, ordner, lesen=None) -> dict:
    """Beide Schritte auf einer Verbindung (ohne Webserver)."""
    return belege_uebernehmen(con, belege_lesen(con, roh, ordner, lesen), ordner)

"""Buchungen prüfen, anlegen, korrigieren, zurücknehmen.
Eingaben in API-Form (Euro, Stück, ISIN; Namen aus regeln.FELDER); jeder Schreibweg läuft über db.schreibe."""
import datetime as dt
import json
import math
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from fractions import Fraction

from lotwise import db, waehrung
from lotwise.kern import kandidaten
from lotwise.kern.ableitung import (ABGANG, BELEGFELDER, FESTGESCHRIEBEN, KONTO, NEUPRUEFUNG, STEUER_OHNE_ERTRAG, STEUERARTEN, TOLERANZ_SATZ_CT,
                                  ZUGANG, ableiten, faktor, netto_soll, satz_abweichung)
from lotwise.kern.regeln import AUSWAHL, FELDER, REGELN, TEXT_LAENGE, UNTERARTEN_KONTO, symbol_fehler, zu_lang
from lotwise.zahlen import cent, e6, euro, geld_text, rund_ct, rund_e6, stueck

GRUND_VORSCHLAG = "eigene Angabe"
# Gründe, die nur Lotwise selbst vermerkt (einlesen.papier_selbst liest daran den Stand eines Papiers ab): Als Begründung nimmt sie grund_text nicht an
VON_SELBST_ANGELEGT, DURCHGESEHEN, WIEDER_UNGEPRUEFT = "Von selbst angelegt aus einem Beleg", "Stammdaten durchgesehen", "Wieder ungeprüft"
ZUSAMMENGEFUEHRT, WIEDER_GETRENNT = "Mit einem anderen Papier zusammengeführt", "Wieder vom anderen Papier getrennt"
EIGENE_GRUENDE = (VON_SELBST_ANGELEGT, DURCHGESEHEN, WIEDER_UNGEPRUEFT, ZUSAMMENGEFUEHRT, WIEDER_GETRENNT)
SPALTE_ZU_API = {spalte: api for api, (spalte, _, _) in FELDER.items()}
PAPIERFELDER = ("name", "wkn", "land", "art", "anlageklasse", "branche", "basiswert", "waehrung", "kursquelle", "symbol", "boerse", "notiz")
SATZ = ("netto_ct", "brutto_ct", "steuern_ct", "gebuehren_ct")          # Reihenfolge wie steuersatz
DEPOTNAME_MAX = 80
GELD = ("brutto_ct", "stueckzinsen_ct", "gebuehren_ct", "steuern_ct", "netto_ct")
HAND = ("hand", "datei")          # Widersprüche im Geldsatz werden hier abgelehnt, aus Belegen nur gemeldet
ZUKUNFT_TAGE = 366
FRUEHESTENS = 1900


def zitat(text) -> str:
    """Text, den jemand anderes bestimmt hat (Name, Zelle einer Datei), mitten in einem Satz von Lotwise: immer hiermit, nie mit eigenen „…“.
    Seine Anführungszeichen werden zu einfachen; so endet das Zitat genau dort, wo er endet (ki/filter.py trennt danach)."""
    return f"„{str(text).replace('„', '‚').replace('“', '‘')}“"


def genannt(wert) -> str:
    """Ein Kürzel, wie es ist; alles, was mehr sein könnte, als Zitat."""
    return str(wert) if re.fullmatch(r"[\w.-]{1,20}", str(wert)) else zitat(wert)


class Fehler(Exception):
    """Fachlicher Fehler mit API-Code. felder: {api_feld: text}; grund: Unterfall bei Konflikten."""
    code, status = "intern", 500

    def __init__(self, text, felder=None, grund=None, **daten):
        super().__init__(text)
        self.text, self.felder, self.grund, self.daten = text, felder or {}, grund, daten

    def als_json(self):
        f = {"code": self.code, "text": self.text}
        if self.felder:
            f["felder"] = self.felder
        if self.grund:
            f["grund"] = self.grund
        return {"fehler": {**f, **self.daten}}


class Ungueltig(Fehler):
    code, status = "ungueltig", 400


class Regelverstoss(Fehler):
    code, status = "regel", 422


class Konflikt(Fehler):
    code, status = "konflikt", 409


class NichtGefunden(Fehler):
    code, status = "nicht_gefunden", 404


def grund_text(grund, vorgabe=GRUND_VORSCHLAG) -> str:
    """Begründung des Nutzers ohne Rand, sonst die Vorgabe; zu lang: Regelverstoss."""
    if not (grund is None or isinstance(grund, str)):
        raise Ungueltig("grund als Text erwartet", {"grund": "Text"})
    grund = (grund or "").strip() or vorgabe
    if fehler := zu_lang({"grund": grund}):
        raise Regelverstoss("Der Grund ist zu lang.", fehler)
    if grund.startswith(EIGENE_GRUENDE):
        raise Regelverstoss("Diesen Grund vermerkt nur Lotwise selbst. Bitte anders formulieren.", {"grund": "nur von Lotwise selbst"})
    return grund


def notiz_dazu(alt, text) -> str:
    """Notiz mit angehängtem Text der App; wird sie zu lang, weicht das Ende des alten Teils."""
    ganz, voll = f"{alt} | {text}" if alt else text, TEXT_LAENGE["notiz"]
    if len(ganz) <= voll:
        return ganz
    return f"{alt[:max(0, voll - len(text) - 4)]}… | {text}"[:voll]


def kein_kurs(papier_id, datum):
    return None


@dataclass
class Pruefung:
    gueltig: bool
    fehler: dict
    datenstand: int
    folge: str
    treffer: list = field(default_factory=list)
    vorschau: list | None = None          # nur Abgänge: Zuordnung zu Tranchen nach der eingestellten Folge
    ueberverkauf: dict | None = None      # {"fehlend": Stück}; Speichern würde abgelehnt
    einstand_vorschlag: dict | None = None
    hinweise: list = field(default_factory=list)

    def als_json(self):
        return asdict(self)


# --- Umwandeln API <-> Tabelle ---

def tag_oder_leer(v):
    """Ein Tag, den es gibt und den die Tabellen fassen (Jahr 1000 bis 2999), sonst None: für Angaben aus Belegen, die auch fehlen dürfen."""
    try:
        return v if isinstance(v, str) and re.fullmatch(r"[12][0-9]{3}-[0-9]{2}-[0-9]{2}", v) and dt.date.fromisoformat(v) else None
    except ValueError:
        return None


def _datum(v):
    if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise ValueError("Datum als JJJJ-MM-TT")
    try:
        tag = dt.date.fromisoformat(v)
    except ValueError:
        raise ValueError("kein gültiges Datum") from None
    if tag.year < FRUEHESTENS:             # davor ist es ein Tippfehler, und nahe dem Jahr 1 läuft die Rechnung mit Tagen über
        raise ValueError(f"frühestens {FRUEHESTENS}")
    if tag > dt.date.today() + dt.timedelta(ZUKUNFT_TAGE):
        raise ValueError("mehr als ein Jahr in der Zukunft")
    return v


def _zeit(v):
    if not isinstance(v, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?", v):
        raise ValueError("Uhrzeit als HH:MM:SS")
    return v if len(v) == 8 else v + ":00"


# Papier p, das mit einem anderen zusammengeführt ist (einlesen.papier_selbst): Seine ISIN gehört jetzt zu jenem, und keine Buchung hängt mehr an ihm
AUFGEGANGEN = ("(EXISTS (SELECT 1 FROM papier_kennung auf WHERE auf.typ = 'isin' AND auf.kennung = p.isin AND auf.papier_id <> p.id) "
               "AND NOT EXISTS (SELECT 1 FROM buchung bu WHERE bu.papier_id = p.id) AND NOT EXISTS (SELECT 1 FROM buchung bu WHERE bu.gegen_papier_id = p.id))")


def papier_id(con, kennung, index=False):
    """ISIN (auch frühere ISIN, Anrecht, WKN über papier_kennung) -> papier.id oder None. Vergleichsindizes (ist_index) findet
    nur, wer es ausdrücklich will (index=True: Lesen und Pflegen über die Routen); für Buchungen, Einlesen und Vorschläge
    sind sie unsichtbar."""
    nur = "" if index else " AND ist_index = 0"
    r = con.execute(f"SELECT id FROM papier p WHERE isin = ?{nur} AND NOT {AUFGEGANGEN}", (kennung,)).fetchone() or \
        con.execute(f"""SELECT k.papier_id FROM papier_kennung k JOIN papier p ON p.id = k.papier_id WHERE k.kennung = ?{nur.replace('ist_index', 'p.ist_index')}
                        ORDER BY k.typ <> 'isin'""", (kennung,)).fetchone()
    return r[0] if r else None


# Offene Zusammenführung k eines Papiers: die Hauptzeile im Verlauf, die ihm seine ISIN nimmt und nennt, wohin (ziel) und was dabei umzog
OFFEN_ZUSAMMEN = (f"k.feld = 'kennung' AND k.zu_korrektur IS NULL AND k.nimmt_zurueck IS NULL AND k.wert_neu = 'null' AND k.grund LIKE '{ZUSAMMENGEFUEHRT}%' "
                  "AND EXISTS (SELECT 1 FROM papier z WHERE z.id = json_extract(k.wert_alt, '$.ziel')) AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)")


def zusammengefuehrt(con, pid):
    """Die offene Zusammenführung, in der dieses Papier aufging: {"id", "erstellt", "ziel", …}, sonst None."""
    r = con.execute(f"SELECT id, erstellt, wert_alt FROM korrektur k WHERE papier_id = ? AND {OFFEN_ZUSAMMEN} ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
    return r and {**json.loads(r["wert_alt"]), "id": r["id"], "erstellt": r["erstellt"]}


def nicht_zusammengefuehrt(con, *pids):
    """Konflikt, wenn eines dieser Papiere in einem anderen aufgegangen ist: Keine Buchung darf dorthin, solange beide eines sind."""
    for pid in pids:
        if pid is not None and (z := zusammengefuehrt(con, pid)):
            a, b = (con.execute("SELECT name FROM papier WHERE id = ?", (p,)).fetchone()[0] for p in (pid, z["ziel"]))
            raise Konflikt(f"{zitat(a)} ist mit {zitat(b)} zusammengeführt. Trenn die beiden zuerst.", grund="zusammengefuehrt")


def nicht_getrennt(con, pid, seit):
    """Konflikt, wenn sich von diesem Papier seit der Korrektur `seit` eines getrennt hat, das damals darin aufgegangen war: Wohin die
    Buchung jetzt gehört, sagt der alte Wert dann nicht mehr."""
    if con.execute("""SELECT 1 FROM korrektur t JOIN korrektur k ON k.id = t.nimmt_zurueck WHERE t.feld = 'kennung' AND t.id > ? AND k.id < ?
                      AND json_extract(k.wert_alt, '$.ziel') = ?""", (seit, seit, pid)).fetchone():
        raise Konflikt("Das Papier dieser Buchung ist inzwischen getrennt. Ändere sie selbst und wähl dabei das richtige Papier.", grund="getrennt")


def _wert(con, api, v):
    if v is None:
        return None
    _, typ, _ = FELDER[api]
    if typ == "betrag":
        return cent(v)
    if typ == "stueck":
        n = e6(v)
        if n <= 0:
            raise ValueError("muss größer 0 sein")
        return n
    if typ == "datum":
        return _datum(v)
    if typ == "zeit":
        return _zeit(v)
    if typ == "papier":
        p = papier_id(con, v) if isinstance(v, str) else None
        if p is None:
            raise ValueError("unbekanntes Papier")
        return p
    if typ == "zahl":
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 < v < 10**12:
            raise ValueError("Zahl größer 0")
        if api in ("verh_z", "verh_n") and (v != int(v) or v > 10**6):
            raise ValueError("ganze Zahl bis 1.000.000")
        return int(v) if api in ("verh_z", "verh_n") else float(v)
    if typ == "auswahl":
        if v not in AUSWAHL[api]:
            raise ValueError("erlaubt: " + ", ".join(AUSWAHL[api]))
        return v
    if typ == "ja_nein":
        if v not in (True, False, 0, 1):
            raise ValueError("ja oder nein")
        return int(v)
    if typ == "buchung":
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("Buchungsnummer")
        return v
    if not isinstance(v, str):
        raise ValueError("Text")
    if api in ("kurs_waehrung", "waehrung_fw") and not waehrung.passt(f"buchung.{api}", v):
        raise ValueError(waehrung.TEXT)
    return v


def _api_wert(spalte, v):
    api = SPALTE_ZU_API.get(spalte)
    typ = FELDER[api][1] if api else None
    return euro(v) if typ == "betrag" else stueck(v) if typ == "stueck" else v


def aus_api(con, buchung) -> tuple[dict | None, dict]:
    """API-Buchung -> Zeile für Tabelle buchung, mit Vorgaben je Art. Gibt (zeile, fehler je API-Feld)."""
    if not isinstance(buchung, dict):
        raise Ungueltig("Buchung als Objekt erwartet")
    art = buchung.get("art")
    if not isinstance(art, str) or art not in REGELN:
        return None, {"art": "unbekannte Buchungsart"}
    regel, fehler = REGELN[art], {}
    zeile = {"art": art, "quelle": buchung.get("quelle", "hand"), "depot_id": buchung.get("depot")}
    if zeile["quelle"] not in ("import", "hand", "altbestand", "datei"):
        fehler["quelle"] = "import, hand, altbestand oder datei"
    if zeile["depot_id"] is None:
        depots = [r[0] for r in con.execute("SELECT id FROM depot")]
        zeile["depot_id"] = depots[0] if len(depots) == 1 else None
        if zeile["depot_id"] is None:
            fehler["depot"] = "Pflichtfeld"
    for k in ("papier_id", "stapel_id"):   # intern (Einlesen kennt das Papier, Dateiimport den Stapel)
        if k in buchung:
            zeile[k] = buchung[k]
    for k, v in buchung.items():
        if k in ("art", "quelle", "depot", "papier_id", "stapel_id", "abweichung_bestaetigt") or v is None:   # null = nicht genannt
            continue
        if k not in FELDER:
            fehler[k] = "unbekanntes Feld"
        elif k not in regel.pflicht + regel.erlaubt and (art, k) != ("steuer", "steuern"):   # Steuer: der eigene Export nennt sie, steuersatz prüft
            if v is not None:
                fehler[k] = f"nicht erlaubt bei {regel.beschriftung}"
        else:
            try:
                zeile[FELDER[k][0]] = _wert(con, k, v)
            except ValueError as e:
                fehler[k] = str(e)
    for k, meldung in zu_lang({k: zeile.get(FELDER[k][0]) for k in FELDER if FELDER[k][1] == "text"}).items():
        if k == "notiz" and zeile["quelle"] not in HAND:      # aus einem Beleg: kürzen, der Beleg selbst bleibt ja da
            zeile["notiz"] = zeile["notiz"][:TEXT_LAENGE["notiz"] - 1] + "…"
        else:
            fehler.setdefault(k, meldung)
    for k in regel.pflicht:
        if zeile.get(FELDER[k][0]) is None and k not in fehler:
            fehler[k] = "Pflichtfeld"
    if art in KONTO and zeile.get("papier_id") is None and "unterart" not in fehler and "isin" not in fehler:
        if not zeile.get("unterart"):
            fehler["unterart"] = "Pflichtfeld ohne Wertpapier"
        elif zeile["unterart"] not in UNTERARTEN_KONTO:
            fehler["unterart"] = "erlaubt: " + ", ".join(UNTERARTEN_KONTO)
    zeile.setdefault("gebuehren_ct", 0)
    zeile.setdefault("steuern_ct", 0)
    zeile.setdefault("stueckzinsen_ct", 0)
    zeile["gebuehren_ct"] = zeile["gebuehren_ct"] or 0
    zeile["steuern_ct"] = zeile["steuern_ct"] or 0
    for k in ("papier_id", "unterart", "ex_tag", "storno_von", "gegen_papier_id", "verh_z", "verh_n", "kurs", "stueck_e6",
              "brutto_ct", "netto_ct"):
        zeile.setdefault(k, None)
    if art in STEUERARTEN and zeile["netto_ct"] is not None:
        fehler.update({k: v for k, v in _steuerzeile(con, zeile).items() if k not in fehler})
    if art not in ZUGANG and zeile["brutto_ct"] is None and zeile["netto_ct"] is not None and art not in ("split", "kennungswechsel"):
        zeile["brutto_ct"] = brutto_aus_netto(art, zeile)
    if zeile["netto_ct"] is None and zeile["brutto_ct"] is not None and art not in ("abspaltung", "wahldividende"):
        zeile["netto_ct"] = netto_soll(art, zeile["brutto_ct"], zeile["gebuehren_ct"], zeile["steuern_ct"], zeile["stueckzinsen_ct"])
    if art in ZUGANG:
        if zeile.get("einstand_quelle") is None:
            zeile["einstand_quelle"] = ("marktwert" if zeile.get("netto_ct") is None else
                                        "eigen" if zeile["quelle"] in HAND else "abrechnung")
        zeile["herkunft"] = art
    # Dateiimport: eine im Export bestätigte Abweichung (Beleg mit „trotzdem“) behält Brutto und Netto
    bestaetigt = buchung.get("abweichung_bestaetigt") is True and zeile["quelle"] == "datei"
    if not fehler and zeile["quelle"] in HAND and not bestaetigt and abs(satz_abweichung(zeile)) > TOLERANZ_SATZ_CT:
        soll = netto_soll(art, zeile["brutto_ct"], zeile["gebuehren_ct"], zeile["steuern_ct"], zeile["stueckzinsen_ct"])
        fehler["netto"] = f"Betrag vor Abzügen, Stückzinsen, Gebühren, Steuern und Endbetrag passen nicht zusammen: Der Endbetrag müsste {geld_text(soll)} EUR sein"
    if not fehler:
        fehler.update(zeilenregeln(con, zeile, buchung))
    if not fehler and zeile["storno_von"] is not None:
        fehler.update(_storno_passt(con, zeile))
    if not fehler and art in ("split", "kennungswechsel") and zeile["storno_von"] is None and con.execute(
            """SELECT 1 FROM buchung b WHERE aktiv = 1 AND art = ? AND papier_id = ? AND datum = ? AND gegen_papier_id IS ?
               AND storno_von IS NULL AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)""",
            (art, zeile["papier_id"], zeile["datum"], zeile["gegen_papier_id"])).fetchone():
        fehler["datum"] = "an diesem Tag schon gebucht; gilt für alle Depots"
    return (None if fehler else zeile), fehler


ABGANG_MIT_ERLOES = ("verkauf", "rueckgabe", "rueckzahlung", "knockout")


def zeilenregeln(con, z, genannt=()) -> dict:
    """Die Regeln der Tabelle buchung (CHECK, Auslöser, Verweise), die eine Eingabe verletzen kann, als Feldfehler je
    API-Feld, bevor geschrieben wird. z: ganze Zeile (Spaltennamen); genannt: API-Felder, die der Aufrufer selbst genannt
    hat (ein abgeleiteter Wert wird am genannten Feld gemeldet)."""
    f, art = {}, z["art"]
    if z.get("depot_id") is not None and not con.execute("SELECT 1 FROM depot WHERE id = ?", (z["depot_id"],)).fetchone():
        f["depot"] = "unbekanntes Depot"
    if z.get("waehrung_fw") is None and (z.get("betrag_fw_brutto") is not None or z.get("betrag_fw_netto") is not None):
        f["waehrung_fw"] = "Pflichtfeld bei Beträgen in Fremdwährung"
    netto, brutto = z.get("netto_ct"), z.get("brutto_ct")
    if art in ZUGANG:
        if z.get("einstand_quelle") is None:
            f["einstand_quelle"] = "Pflichtfeld bei Zugängen"
        elif netto is None and z["einstand_quelle"] != "marktwert":
            f["netto"] = "Pflichtfeld, leer nur bei Kaufpreis laut Marktwert"
        if netto is not None and netto < 0:
            f["netto"] = "Kaufpreis darf nicht negativ sein"
    if art in ABGANG_MIT_ERLOES or art == "auslieferung":
        if (netto is None) != (brutto is None) or (art in ABGANG_MIT_ERLOES and netto is None):
            f["brutto" if brutto is None else "netto"] = "Pflichtfeld" if art in ABGANG_MIT_ERLOES else "Betrag vor Abzügen und Endbetrag nur gemeinsam leer"
        elif art in ABGANG_MIT_ERLOES and brutto < 0:
            f["brutto" if "brutto" in genannt else "netto"] = (
                "Betrag vor Abzügen darf nicht negativ sein" if "brutto" in genannt else
                "zu klein: Der Betrag vor Gebühren und Steuern wäre negativ")
        if art == "auslieferung" and netto is not None and netto < 0:
            f["netto"] = "Erlös darf nicht negativ sein"
    if art in ("dividende", "ausschuettung", "kupon", "kapitalrueckzahlung", "bezugsrecht", "sachdividende", "vorabpauschale",
               "thesaurierung", "gebuehr", "steuer") and (brutto is None or netto is None):
        f["brutto" if brutto is None else "netto"] = "Pflichtfeld"
    gegen = z.get("gegen_papier_id")
    if art == "kennungswechsel" and gegen is not None and gegen == z.get("papier_id"):
        f["gegen_isin"] = "muss ein anderes Papier sein als das neue"
    if art == "wahldividende" and gegen is not None and gegen != z.get("papier_id"):
        f["gegen_isin"] = "leer oder dasselbe Papier"
    if z.get("gehoert_zu") is not None and not con.execute("SELECT 1 FROM buchung WHERE id = ? AND art = 'bezug'",
                                                            (z["gehoert_zu"],)).fetchone():
        f["gehoert_zu"] = "muss ein Bezug sein"
    if z.get("datum_von") is not None and z["datum_von"] > z["datum"]:
        f["datum_von"] = "liegt nach dem Datum"
    if z.get("datum_bis") is not None and z["datum_bis"] < z["datum"]:
        f["datum_bis"] = "liegt vor dem Datum"
    if art == "einlieferung" and z.get("ex_tag") is not None and z["ex_tag"] > z["datum"]:
        f["kaufdatum"] = "liegt nach dem Eingangstag"
    return f


def brutto_aus_netto(art, z):
    """Umkehrung von netto_soll."""
    rest = z["stueckzinsen_ct"] + z["gebuehren_ct"] + z["steuern_ct"] if art in ZUGANG else z["stueckzinsen_ct"] - z["gebuehren_ct"] - z["steuern_ct"]
    return z["netto_ct"] - rest


BRUTTO_STEUER = "vor Steuern zählt hier nichts: leer lassen oder 0 angeben, der Betrag gehört zum Endbetrag"


def steuersatz(art, netto, brutto=None, steuern=None, gebuehren=0) -> tuple[dict | None, dict]:
    """Vorabpauschale, Thesaurierung und Steuer: es gibt keinen Ertrag, vor Steuern zählt 0, das Netto ist allein Steuer (und Gebühr).
    Beträge in Cent, None = nicht genannt; Brutto gleich Netto ist dieselbe Angabe noch einmal, Steuer 0 keine. Jedes andere Brutto
    und jede andere Steuer ist ein Feldfehler. Ausnahme: eine Thesaurierung, die den Rest nach Steuern auszahlt (Brutto größer als
    das Netto, gleiche Richtung), rechnet wie eine Ausschüttung. Gibt (zu setzende Spalten oder None bei Auszahlung, Fehler)."""
    soll = -netto - gebuehren
    if art == "thesaurierung" and netto:
        voll = netto + gebuehren + (steuern or 0) if brutto is None else brutto
        if voll * netto > 0 and abs(voll) > abs(netto + gebuehren) and (netto > 0 or voll - gebuehren - (steuern or 0) == netto):
            return None, {}
    if brutto not in (None, 0, netto, netto + gebuehren):
        return None, {"brutto": BRUTTO_STEUER}
    if steuern not in (None, 0, soll):
        return None, {"steuern": f"müssen dem Endbetrag mit umgekehrtem Vorzeichen entsprechen ({geld_text(soll)} EUR); oder leer lassen"}
    return {"brutto_ct": 0, "steuern_ct": soll}, {}


def _steuerzeile(con, z) -> dict:
    """steuersatz auf eine neue Zeile anwenden; gibt Feldfehler. Ein Storno übernimmt die Aufteilung seines Originals (auch eines
    alten mit anderem Brutto), sonst höbe es dieses vor Steuern nicht auf."""
    o = con.execute("SELECT * FROM buchung WHERE id = ?", (z["storno_von"],)).fetchone() if z["storno_von"] else None
    if o is not None and o["brutto_ct"] is not None and o["netto_ct"] and abs(o["netto_ct"]) == abs(z["netto_ct"]):
        vz = 1 if o["netto_ct"] == z["netto_ct"] else -1
        if z["brutto_ct"] in (None, z["netto_ct"], vz * o["brutto_ct"]) and z["steuern_ct"] in (None, 0, vz * o["steuern_ct"]):
            z.update({f: vz * o[f] for f in ("brutto_ct", "gebuehren_ct", "steuern_ct")})
            return {}
    satz, fehler = steuersatz(z["art"], z["netto_ct"], z["brutto_ct"], z["steuern_ct"], z["gebuehren_ct"])
    z.update(satz or {})
    return fehler


def _steuerkorrektur(alt, neu) -> dict:
    """Die genannten Geldfelder einer Korrektur (Spalten) als ganzer Satz. Nur Steuern oder Gebühren genannt: der Betrag folgt."""
    if not {"brutto_ct", "netto_ct", "steuern_ct", "gebuehren_ct"} & set(neu):
        return {}
    w = {**alt, **neu}
    netto = w["netto_ct"]
    if None in (netto, w["gebuehren_ct"]) or neu.get("brutto_ct") != 0 and \
            steuersatz(alt["art"], *(alt[f] for f in SATZ)) == (None, {}):
        return {}                            # ausgezahlte Thesaurierung: der gewöhnliche Geldsatz
    if "netto_ct" not in neu and alt["brutto_ct"] == 0 and not neu.get("brutto_ct") and {"steuern_ct", "gebuehren_ct"} & set(neu):
        netto = -(w["steuern_ct"] or 0) - w["gebuehren_ct"]
    satz, fehler = steuersatz(alt["art"], netto, neu.get("brutto_ct"), neu.get("steuern_ct"), w["gebuehren_ct"])
    if fehler:
        raise Regelverstoss("Korrektur nicht möglich.", fehler)
    return {} if satz is None else {**satz, "netto_ct": netto}


def _storno_passt(con, zeile):
    """Storno: gleiche Stückzahl, Beträge gleich oder mit umgekehrtem Vorzeichen wie das Original."""
    o = con.execute("SELECT * FROM buchung WHERE id = ?", (zeile["storno_von"],)).fetchone()
    if o is None:
        return {"storno_von": "Original nicht gefunden"}
    if o["storno_von"] is not None:
        return {"storno_von": "ein Storno lässt sich nicht stornieren"}
    if (o["depot_id"], o["papier_id"], o["art"]) != (zeile["depot_id"], zeile["papier_id"], zeile["art"]):
        return {"storno_von": "Storno nur auf eine Buchung derselben Art, desselben Papiers und Depots"}
    if con.execute("SELECT 1 FROM buchung WHERE storno_von = ?", (o["id"],)).fetchone():
        return {"storno_von": "diese Buchung ist schon storniert"}
    if o["stueck_e6"] != zeile["stueck_e6"] or any(zeile.get(f) not in (o[f], None if o[f] is None else -o[f]) for f in GELD):
        return {"storno_von": "Stück und Beträge müssen dem Original entsprechen (Beträge gleich oder mit umgekehrtem Vorzeichen)"}
    return {}


def isins(con) -> dict:
    """{papier_id: ISIN}, einmal für viele `als_api`."""
    return dict(con.execute("SELECT id, isin FROM papier").fetchall())


def als_api(con, buchung_id, isin=None) -> dict:
    """Eine Buchung in derselben Form wie die Eingabe, dazu id, depot, quelle, aktiv, ersetzt_durch, belege, korrekturen. isin: aus `isins`."""
    r = _zeile(con, buchung_id)
    isin = isin or isins(con)
    aus = {"id": r["id"], "depot": r["depot_id"], "art": r["art"], "quelle": r["quelle"], "aktiv": bool(r["aktiv"]),
           "ersetzt_durch": r["ersetzt_durch"], "stapel_id": r["stapel_id"], "erstellt": r["erstellt"] + "Z"}   # SQLite 'now' ist UTC
    for api, (spalte, typ, _) in FELDER.items():
        v = r[spalte]
        aus[api] = isin.get(v) if typ == "papier" else bool(v) if typ == "ja_nein" else _api_wert(spalte, v)
    aus["kaufdatum" if r["art"] != "einlieferung" else "ex_tag"] = None      # eine Spalte, zwei Bedeutungen (regeln.FELDER)
    aus["belege"] = [{"dokument_id": d, "rolle": rolle} for d, rolle in
                     con.execute("SELECT dokument_id, rolle FROM beleg_bezug WHERE buchung_id = ? ORDER BY id", (buchung_id,))]
    aus["korrekturen"] = con.execute("SELECT count(*) FROM korrektur WHERE buchung_id = ?", (buchung_id,)).fetchone()[0]
    aus["selbst_gebucht"] = _selbst_gebucht(con, buchung_id)
    return aus


def _selbst_gebucht(con, buchung_id):
    """Die Frage zu der Kontozeile (einlesen/selbst.py) oder dem Split (kurse/splits.py), die Lotwise von selbst gebucht hat, sonst None."""
    if r := con.execute("""SELECT id FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND unterart = 'split' AND status = 'erledigt' AND loesung = 'selbst_gebucht'
                           AND json_extract(daten, '$.selbst.buchung') = ?""", (buchung_id,)).fetchone():
        return r[0]
    for dok, pos in con.execute("SELECT dokument_id, position FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'haupt' AND position IS NOT NULL", (buchung_id,)):
        if r := con.execute("""SELECT id FROM pruefpunkt WHERE schluessel = ? AND status = 'erledigt' AND loesung = 'von selbst'
                               AND json_extract(daten, '$.selbst.buchung') = ?""", (f"kapitalmassnahme:konto:dok:{dok}:{pos}", buchung_id)).fetchone():
            return r[0]
    return None


def _zeile(con, buchung_id):
    r = con.execute("SELECT * FROM buchung WHERE id = ?", (buchung_id,)).fetchone()
    if r is None:
        raise NichtGefunden("Buchung nicht gefunden")
    return dict(r)


def _einfuegen(con, zeile):
    try:
        return con.execute(f"INSERT INTO buchung({','.join(zeile)}) VALUES ({','.join('?' * len(zeile))})", list(zeile.values())).lastrowid
    except sqlite3.IntegrityError:
        raise Regelverstoss("Die Buchung verletzt eine Regel ihrer Art.", {"buchung": "Regel verletzt"}) from None


def _marktwert(con, zeile, kurs_eur):
    """Marktwert = Stück heute x Kurs heutiger Stückelung am Tag, half-up auf den Cent: Einstand eines Eingangs
    ohne Betrag und Erlös einer Auslieferung ohne Betrag."""
    k = kurs_eur(zeile["papier_id"], zeile["datum"]) if kurs_eur else None
    if k is None:
        return None
    return rund_ct(zeile["stueck_e6"] * faktor(con, zeile["papier_id"], zeile["datum"]) * Fraction(str(k)) / 10**4)


def ueberverkauf(con) -> dict:
    """buchung_id -> fehlende Millionstel, nach der eingestellten Folge. Das Einlesen prüft erst am Ende eines Uploads (Reihenfolge der Dateien egal).
    Gleich wie ableiten(con, kein_kurs).ueberverkauf, gerechnet nur aus Stückzahlen (ohne Beträge, Erträge und Ausgabe)."""
    from lotwise.kern import ableitung
    return ableitung.ueberverkauf(con)


def kein_neuer_ueberverkauf(con, vorher, zuerst=False):
    """zuerst: Es wird etwas zurückgenommen oder umgehängt; der Fehler nennt dann, was vorher zurückzunehmen ist."""
    neu = {b: n for b, n in ueberverkauf(con).items() if n > vorher.get(b, 0)}
    if neu:
        f = Konflikt("Mehr verkauft als im Bestand.", grund="ueberverkauf",
                     ueberverkauf=[{"buchung_id": b, "fehlend": stueck(n)} for b, n in sorted(neu.items())])
        raise _erst_die_spaeteren(con, f) if zuerst else f


def _pruefpunkt_einstand(con, bid, papier, erloes=False):
    if erloes:
        con.execute("""INSERT OR IGNORE INTO pruefpunkt(art, unterart, schluessel, buchung_id, papier_id, text)
                       VALUES ('einstand_offen', 'erloes_offen', ?, ?, ?, 'Erlös fehlt: kein Kurs am Tag der Abgabe.')""",
                    (f"erloes_offen:buchung:{bid}", bid, papier))
    else:
        con.execute("""INSERT OR IGNORE INTO pruefpunkt(art, schluessel, buchung_id, papier_id, text)
                       VALUES ('einstand_offen', ?, ?, ?, 'Kaufpreis fehlt: kein Kurs am Eingangstag.')""",
                    (f"einstand_offen:buchung:{bid}", bid, papier))


def _offen_ohne_wert(zeile):
    return (zeile["art"] in ZUGANG and zeile["einstand_quelle"] == "marktwert") or zeile["art"] == "auslieferung"


def _wert_festschreiben(con, zeile, kurs_eur):
    """Einstand bzw. Erlös ohne genannten Betrag einmal aus dem Kurs; genannte Beträge haben Vorrang."""
    if zeile["netto_ct"] is None and _offen_ohne_wert(zeile):
        zeile["netto_ct"] = _marktwert(con, zeile, kurs_eur)
        if zeile["netto_ct"] is not None and zeile["art"] == "auslieferung":
            zeile["brutto_ct"] = brutto_aus_netto(zeile["art"], zeile)


def bezug_anlegen(con, buchung_id, dokument_id, rolle="haupt", extrakt_id=None, position=None):
    """Belegbezug; bei haupt/teil gehören die Belegschlüssel zur Buchung und das Dokument gilt als gebucht."""
    try:
        con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, extrakt_id, position, rolle) VALUES (?,?,?,?,?)",
                    (buchung_id, dokument_id, extrakt_id, position, rolle))
    except sqlite3.IntegrityError:
        raise Konflikt("Beleg ist schon gebucht oder eine weitere Fassung.", grund="beleg_schon_gebucht") from None
    if rolle in ("haupt", "teil"):
        con.execute("UPDATE beleg_schluessel SET buchung_id = ? WHERE dokument_id = ?", (buchung_id, dokument_id))
        con.execute("UPDATE dokument SET zustand = 'gebucht' WHERE id = ?", (dokument_id,))


# --- öffentliche Schreib- und Prüfwege ---

def erstes_depot(c, name):
    """Der erste Kauf von Hand in einem leeren Konto legt sein Depot mit an. Gibt es schon eines, gilt dieses."""
    if name is None or c.execute("SELECT 1 FROM depot").fetchone():
        return
    if not isinstance(name, str) or not 0 < len(name.strip()) <= DEPOTNAME_MAX:
        raise Regelverstoss("Name des Depots fehlt oder ist zu lang.", {"depot_neu": f"1 bis {DEPOTNAME_MAX} Zeichen"})
    c.execute("INSERT INTO depot(id, name) VALUES ('eigen', ?)", (name.strip(),))


def pruefe(con, buchung: dict, kurs_eur=None, depot_neu=None) -> Pruefung:
    """Dieselbe Prüfung wie beim Speichern, in einem SAVEPOINT mit Probe-Ableitung; speichert nichts."""
    if depot_neu is not None:
        con.execute("SAVEPOINT depot_neu")
        try:
            erstes_depot(con, depot_neu)
            return pruefe(con, buchung, kurs_eur)
        finally:
            con.execute("ROLLBACK TO depot_neu")
            con.execute("RELEASE depot_neu")
    kurs_eur = kurs_eur or kein_kurs
    folge = db.einstellung(con, "verbrauchsfolge", "fifo")
    zeile, fehler = aus_api(con, buchung)
    p = Pruefung(False, fehler, db.datenstand(con), folge)
    if fehler:
        return p
    p.treffer = kandidaten.suche(con, {**zeile, "id": None}, gegen="alle") or kandidaten.locker(con, {**zeile, "id": None})
    vorher = ableiten(con, kurs_eur).ueberverkauf
    if zeile["art"] == "auslieferung":
        _wert_festschreiben(con, zeile, kurs_eur)
    con.execute("SAVEPOINT pruefe")
    try:
        try:
            bid = _einfuegen(con, zeile)
        except Regelverstoss as e:
            p.fehler = e.felder
            return p
        e = ableiten(con, kurs_eur)
        if zeile["art"] in ABGANG:
            f = faktor(con, zeile["papier_id"], zeile["datum"])
            teile = [(t, a) for t in e.tranchen for a in t["abgaenge"] if a["buchung_id"] == bid]
            teile.sort(key=lambda x: (x[0]["kaufdatum"], x[0]["zeit"] or "", x[0]["id"]), reverse=folge == "lifo")
            p.vorschau = []
            for t, a in teile:
                m = round(a["stueck"] * 10**6)
                ein = None if t["einstand"] is None else rund_ct(Fraction(round(t["einstand"] * 100) * m, round(t["stueck"] * 10**6)))
                erl = None if a["netto"] is None else round(a["netto"] * 100)
                p.vorschau.append({"tranche_id": t["id"], "kaufdatum": t["kaufdatum"], "stueck": stueck(rund_e6(m / f)),
                                   "einstand_anteil": euro(ein), "erloes_anteil": euro(erl),
                                   "gewinn": None if ein is None or erl is None else euro(erl - ein)})
        if e.ueberverkauf.get(bid, 0) > vorher.get(bid, 0):
            p.ueberverkauf = {"fehlend": stueck(e.ueberverkauf[bid])}
        if zeile["art"] in ZUGANG and zeile.get("netto_ct") is None:
            w = _marktwert(con, zeile, kurs_eur)
            if w is not None:
                p.einstand_vorschlag = {"wert": euro(w), "quelle": "marktwert", "kurs_vom": zeile["datum"]}
        p.hinweise = [h for h in e.hinweise if h["buchung_id"] == bid]
        p.gueltig = True
        return p
    finally:
        con.execute("ROLLBACK TO pruefe")
        con.execute("RELEASE pruefe")


def anlegen(con, buchung, bezuege=(), *, kurs_eur=None, datenstand=None, ueberverkauf_pruefen=True, depot_neu=None) -> int:
    """Buchung speichern (Handeingabe ohne Korrekturzeile). bezuege: [{dokument_id, rolle?, extrakt_id?, position?}].
    datenstand: weicht er ab, Konflikt 'veraltet' statt Speichern. Marktwert-Einstand wird einmal festgeschrieben.
    ueberverkauf_pruefen=False: Einlesen prüft erst am Ende eines Uploads mit kein_neuer_ueberverkauf.
    depot_neu: Name für das Depot, falls es noch keines gibt (erstes_depot)."""
    def fn(c):
        if datenstand is not None and datenstand != db.datenstand(c):
            raise Konflikt("Inzwischen hat sich etwas geändert; bitte neu prüfen.", grund="veraltet")
        erstes_depot(c, depot_neu)
        zeile, fehler = aus_api(c, buchung)
        if fehler:
            raise Regelverstoss("Buchung unvollständig oder falsch.", fehler)
        vorher = ueberverkauf(c) if ueberverkauf_pruefen else None
        ke = kurs_eur
        if ke is None and _offen_ohne_wert(zeile) and zeile["netto_ct"] is None:
            from lotwise.kurse import reihen           # Kurs am Tag vorhanden: Einstand im selben Schreibvorgang fest
            ke = reihen.kurs_eur(c)
        _wert_festschreiben(c, zeile, ke)
        bid = _einfuegen(c, zeile)
        for bz in bezuege:
            bezug_anlegen(c, bid, **bz)
        if zeile["netto_ct"] is None and (zeile["art"] in ZUGANG or zeile["art"] == "auslieferung"):
            _pruefpunkt_einstand(c, bid, zeile["papier_id"], erloes=zeile["art"] == "auslieferung")
        if ueberverkauf_pruefen:
            kein_neuer_ueberverkauf(c, vorher)
        return bid
    return db.schreibe(con, fn)


def _korrektur(con, feld, alt, neu, grund, buchung_id=None, papier_id=None, nimmt_zurueck=None, zu_korrektur=None):
    return con.execute("""INSERT INTO korrektur(buchung_id, papier_id, feld, wert_alt, wert_neu, grund, nimmt_zurueck, zu_korrektur)
                          VALUES (?,?,?,?,?,?,?,?)""",
                       (buchung_id, papier_id, feld, json.dumps(alt), json.dumps(neu), grund, nimmt_zurueck, zu_korrektur)).lastrowid


def geldsatz(art, alt, neu) -> dict:
    """Geldfelder sind ein Satz: ändert sich eines, wird netto bzw. brutto neu abgeleitet.
    Geänderter netto ohne brutto -> brutto folgt; sonst folgt netto. Steuer ohne Ertrag: vorher steuersatz.
    Gibt die zusätzlich zu setzenden Felder."""
    if art in ("abspaltung", "wahldividende", "split", "kennungswechsel") or not set(GELD) & set(neu):
        return {}
    w = {f: neu.get(f, alt[f]) for f in GELD}
    if w["gebuehren_ct"] is None or w["steuern_ct"] is None:
        return {}
    if w["stueckzinsen_ct"] is None:
        w["stueckzinsen_ct"] = 0
    if "netto_ct" in neu and "brutto_ct" not in neu:
        if w["netto_ct"] is None or (w["brutto_ct"] is None and art in ZUGANG):
            return {}
        brutto = brutto_aus_netto(art, w)
        return {} if brutto == alt["brutto_ct"] else {"brutto_ct": brutto}
    if "netto_ct" not in neu and w["brutto_ct"] is not None:
        netto = netto_soll(art, w["brutto_ct"], w["gebuehren_ct"], w["steuern_ct"], w["stueckzinsen_ct"])
        return {} if netto == alt["netto_ct"] else {"netto_ct": netto}
    return {}


def _setze(con, tabelle, id_, werte):
    if werte:
        if tabelle == "buchung":
            nicht_zusammengefuehrt(con, werte.get("papier_id"), werte.get("gegen_papier_id"))
        try:
            con.execute(f"UPDATE {tabelle} SET {','.join(f'{k} = ?' for k in werte)} WHERE id = ?", (*werte.values(), id_))
        except sqlite3.IntegrityError:
            raise Regelverstoss("Die Änderung verletzt eine Regel der Buchungsart.", {"buchung": "Regel verletzt"}) from None


def korrigieren(con, buchung_id, aenderungen, grund=None) -> list[int]:
    """Felder ändern, je Feld eine Korrekturzeile (alt, neu, Grund); abgeleitete Felder als mitgeschriebene Zeilen.
    Eigener Einstand setzt einstand_quelle='eigen'; ein geändertes Datum leert datum_von/bis. `aktiv` nur über
    ausser_kraft/ruecknehmen. Regelverstoß 422, neuer Überverkauf 409. Gibt die Korrektur-IDs, Hauptzeilen zuerst."""
    if "aktiv" in aenderungen:
        raise Regelverstoss("Außer Kraft setzen und wieder in Kraft setzen gehen nur über ihre eigenen Wege.", {"aktiv": "nicht korrigierbar"})
    return _korrigieren(con, buchung_id, aenderungen, grund)


def _korrigieren(con, buchung_id, aenderungen, grund=None, ueberverkauf_pruefen=True):
    grund = grund_text(grund)

    def fn(c):
        alt = _zeile(c, buchung_id)
        regel, neu, fehler = REGELN[alt["art"]], {}, {}
        for k, v in aenderungen.items():
            if k == "aktiv":
                neu["aktiv"] = int(bool(v))
            elif k not in FELDER or k in ("storno_von",) or k not in regel.pflicht + regel.erlaubt:
                fehler[k] = "nicht korrigierbar"
            else:
                try:
                    neu[FELDER[k][0]] = _wert(c, k, v)
                except ValueError as e:
                    fehler[k] = str(e)
                if v is None and k in regel.pflicht and k not in fehler:
                    fehler[k] = "Pflichtfeld, lässt sich nicht leeren"
        if alt["art"] in KONTO and alt["papier_id"] is None and "unterart" in neu and neu["unterart"] not in UNTERARTEN_KONTO:
            fehler["unterart"] = "erlaubt: " + ", ".join(UNTERARTEN_KONTO)
        if fehler:
            raise Regelverstoss("Korrektur nicht möglich.", fehler)
        if alt["art"] in STEUERARTEN:
            neu.update(_steuerkorrektur(alt, neu))
        genannt = neu   # Geldsatz mit allen genannten Feldern prüfen, erst danach Unverändertes streichen
        neu = {k: v for k, v in neu.items() if v != alt[k]}
        if fehler := zu_lang({SPALTE_ZU_API[k]: v for k, v in neu.items() if k in SPALTE_ZU_API}):
            raise Regelverstoss("Korrektur nicht möglich.", fehler)
        dazu = {k: v for k, v in geldsatz(alt["art"], alt, genannt).items() if k not in genannt}
        if not neu and not dazu:
            return []
        if not neu:   # nur Abgeleitetes ändert sich: die genannten Felder bilden die Hauptzeile
            neu, dazu = dazu, {}
        if "netto_ct" in {**neu, **dazu} and alt["art"] in ZUGANG and "einstand_quelle" not in neu and alt["einstand_quelle"] != "eigen":
            dazu["einstand_quelle"] = "eigen"
        if "datum" in neu:
            dazu.update({f: None for f in ("datum_von", "datum_bis") if alt[f] is not None and f not in neu})
        ganz = {**alt, **neu, **dazu}
        if alt["quelle"] in HAND and set(GELD) & set({**neu, **dazu}) and abs(satz_abweichung(ganz)) > TOLERANZ_SATZ_CT:
            raise Regelverstoss("Korrektur nicht möglich.", {"netto": "Betrag vor Abzügen, Gebühren, Steuern und Endbetrag passen nicht zusammen"})
        if "aktiv" not in neu and (fehler := zeilenregeln(c, ganz, aenderungen)):
            raise Regelverstoss("Korrektur nicht möglich.", fehler)
        vorher = ueberverkauf(c) if ueberverkauf_pruefen else None
        _setze(c, "buchung", buchung_id, {**neu, **dazu})
        if ganz["netto_ct"] is not None and alt["netto_ct"] is None:
            _offen_erledigt(c, buchung_id, "korrigiert")
        # ein Aufruf = eine Korrektur: alle weiteren Zeilen hängen an der ersten und gehen nur mit ihr zurück
        ids = []
        for k, v in {**neu, **dazu}.items():
            ids.append(_korrektur(c, k, alt[k], v, grund, buchung_id=buchung_id, zu_korrektur=ids[0] if ids else None))
        if ueberverkauf_pruefen:
            kein_neuer_ueberverkauf(c, vorher)
        return ids
    return db.schreibe(con, fn)


def steuer_ohne_ertrag(con, buchung_id) -> list[int]:
    """Aus dem Netto abgeleitetes Brutto einer Steuer auf 0 setzen; die Steuer folgt, Netto bleibt.
    Eine Korrektur wie jede andere (Verlauf, Rücknahme), Grund STEUER_OHNE_ERTRAG."""
    def fn(c):
        z = _zeile(c, buchung_id)
        neu = {"brutto_ct": 0, "steuern_ct": -z["netto_ct"] - z["gebuehren_ct"]}
        _setze(c, "buchung", buchung_id, neu)
        ids = []
        for k, v in neu.items():
            ids.append(_korrektur(c, k, z[k], v, STEUER_OHNE_ERTRAG, buchung_id=buchung_id, zu_korrektur=ids[0] if ids else None))
        return ids
    return db.schreibe(con, fn)


def ausser_kraft(con, buchung_id, grund=None, ueberverkauf_pruefen=True) -> list[int]:
    """aktiv 1 -> 0 als Korrektur; wieder in Kraft durch Rücknahme. ueberverkauf_pruefen=False nur für Sammelwege, die den
    Überverkauf einmal am Ende für alle prüfen (einlesen.zuordnung)."""
    if not _zeile(con, buchung_id)["aktiv"]:
        raise Konflikt("Buchung ist schon zurückgenommen.", grund="schon_ausser_kraft")
    try:
        return _korrigieren(con, buchung_id, {"aktiv": 0}, grund, ueberverkauf_pruefen)
    except Konflikt as f:
        if f.grund != "ueberverkauf":
            raise
        raise _erst_die_spaeteren(con, f) from None


def _erst_die_spaeteren(con, f):
    """Spätere Abgänge brauchen die Stücke dieser Buchung: Der Fehler nennt, was zuerst zurückzunehmen ist (`zuerst`), das Späteste zuerst."""
    ids = [u["buchung_id"] for u in f.daten["ueberverkauf"]]
    zuerst = [{"buchung_id": i, "art": a, "datum": t} for i, a, t in con.execute(
        f"SELECT id, art, datum FROM buchung WHERE id IN ({','.join('?' * len(ids))}) ORDER BY datum DESC, id DESC", ids)]
    wort = ", ".join(f"Buchung {z['buchung_id']} vom {dt.date.fromisoformat(z['datum']):%d.%m.%Y}" for z in zuerst)
    return Konflikt(f"Es ist nichts geschehen. Eine spätere Buchung braucht diese Stücke. Nimm zuerst zurück: {wort}.", grund=f.grund, zuerst=zuerst, **f.daten)


def _offen_erledigt(con, buchung_id, loesung):
    con.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = ?, erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                   WHERE schluessel IN (?, ?) AND status = 'offen'""",
                (loesung, f"einstand_offen:buchung:{buchung_id}", f"erloes_offen:buchung:{buchung_id}"))


def _offen_nach_ruecknahme(con, vorher, danach):
    """Fehlt der Betrag nach der Rücknahme wieder, oder gilt eine Buchung ohne Betrag wieder, ist die Frage danach wieder offen (was der
    Nutzer ignoriert hat, bleibt); steht der Betrag wieder da, ist sie erledigt."""
    if danach["art"] not in ZUGANG and danach["art"] != "auslieferung":
        return
    fehlte = vorher["netto_ct"] is None
    if danach["netto_ct"] is not None:
        return _offen_erledigt(con, danach["id"], "korrigiert") if fehlte else None
    if not danach["aktiv"] or fehlte and vorher["aktiv"]:
        return
    con.execute("""UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE schluessel IN (?, ?) AND status = 'erledigt'
                   AND coalesce(loesung, '') NOT IN ('ignorieren', 'erledigt')""",
                (f"einstand_offen:buchung:{danach['id']}", f"erloes_offen:buchung:{danach['id']}"))
    if not fehlte:
        _pruefpunkt_einstand(con, danach["id"], danach["papier_id"], erloes=danach["art"] == "auslieferung")


def _begleiter(con, k):
    """Mitgeschriebene Zeilen zu k (abgeleitete Geldfelder, eigener Einstand); sie gehen nur mit k zurück."""
    return [dict(r) for r in con.execute("SELECT * FROM korrektur WHERE zu_korrektur = ? ORDER BY id", (k["id"],))]


VOR_WIEDER = []      # Prüfungen anderer Teile (c, Buchung, Grund der Rücknahme), bevor eine zurückgenommene wieder gilt; dürfen mit Konflikt ablehnen (Einlesen, Splits)


def anders_gebucht(c, was, bid):
    """Konflikt: Die Zeile oder der Split ist inzwischen mit einer anderen Buchung eingetragen, beide zusammen zählten doppelt."""
    (tag,) = c.execute("SELECT datum FROM buchung WHERE id = ?", (bid,)).fetchone()
    return Konflikt(f"Es ist nichts geschehen. {was} ist inzwischen mit Buchung {bid} vom {dt.date.fromisoformat(tag):%d.%m.%Y} eingetragen. "
                    "Soll stattdessen diese gelten, nimm zuerst jene zurück.", grund="anders_gebucht", buchung_id=bid)


def frage_beantwortet(was, frage):
    return Konflikt(f"Es ist nichts geschehen. Zu {was} ist die Frage {frage} inzwischen anders beantwortet. Soll die Buchung wieder gelten, öffne zuerst "
                    "die Frage wieder, unter „Belege › Erledigte Fragen“.", grund="frage_beantwortet", frage_id=frage)


def ruecknehmen(con, korrektur_id, grund=None) -> list[int]:
    """Neue Korrektur mit nimmt_zurueck; nur wenn der Wert noch der von damals ist, sonst Konflikt 'spaetere_korrektur'."""
    grund = grund_text(grund)

    def fn(c):
        k = c.execute("SELECT * FROM korrektur WHERE id = ?", (korrektur_id,)).fetchone()
        if k is None:
            raise NichtGefunden("Korrektur nicht gefunden")
        k = dict(k)
        if k["feld"] in ("beleg_verknuepft", "ersetzt_durch", "kennung"):
            raise Konflikt("Den Beleg löst du über „Vom Beleg lösen“.", grund="ueber_loesen")
        if k["zu_korrektur"] is not None:
            raise Konflikt("Diese Zeile gehört zu einer Korrektur und wird nur mit ihr zurückgenommen.",
                           grund="teil_einer_korrektur", korrektur_id=k["zu_korrektur"])
        if c.execute("SELECT 1 FROM korrektur WHERE nimmt_zurueck = ?", (korrektur_id,)).fetchone():
            raise Konflikt("Schon zurückgenommen.", grund="schon_zurueckgenommen")
        if k["buchung_id"] and k["feld"] in BELEGFELDER and c.execute("""SELECT 1 FROM korrektur v WHERE buchung_id = ? AND id > ?
                AND feld = 'beleg_verknuepft' AND nimmt_zurueck IS NULL AND json_extract(wert_neu, '$.angewandt')
                AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = v.id)""", (k["buchung_id"], k["id"])).fetchone():
            raise Konflikt("Inzwischen gelten die Werte des Belegs; erst vom Beleg lösen.", grund="beleg_gilt")
        tabelle, id_ = ("buchung", k["buchung_id"]) if k["buchung_id"] else ("papier", k["papier_id"])
        jetzt = dict(c.execute(f"SELECT * FROM {tabelle} WHERE id = ?", (id_,)).fetchone())
        if k["feld"] == "aktiv" and tabelle == "buchung" and jetzt["stapel_id"] and \
                c.execute("SELECT zurueckgenommen FROM stapel WHERE id = ?", (jetzt["stapel_id"],)).fetchone()[0]:
            raise Konflikt("Der Import ist als Ganzes zurückgenommen; die Datei bitte neu importieren.", grund="stapel_zurueckgenommen")
        gruppe = [k] + (_begleiter(c, k) if tabelle == "buchung" else [])
        for g in gruppe:
            if g["feld"] in ("papier_id", "gegen_papier_id"):
                nicht_zusammengefuehrt(c, json.loads(g["wert_neu"]))
                nicht_getrennt(c, json.loads(g["wert_alt"]), g["id"])
            if jetzt[g["feld"]] != json.loads(g["wert_neu"]):
                spaeter = c.execute(f"""SELECT coalesce(zu_korrektur, id) FROM korrektur WHERE {tabelle}_id = ? AND id > ?
                                        AND feld IN (?, 'beleg_verknuepft') ORDER BY id DESC LIMIT 1""", (id_, g["id"], g["feld"])).fetchone()
                spaeter = spaeter[0] if spaeter else None   # immer die Hauptzeile der späteren Korrektur
                raise Konflikt("Der Wert wurde später noch einmal geändert; erst diese Änderung zurücknehmen.",
                               grund="spaetere_korrektur", **({"korrektur_id": spaeter} if spaeter else {}))
        if k["feld"] == "aktiv" and json.loads(k["wert_alt"]):
            for pruefung in VOR_WIEDER:
                pruefung(c, jetzt, k["grund"])
        vorher = ueberverkauf(c)
        _setze(c, tabelle, id_, {g["feld"]: json.loads(g["wert_alt"]) for g in gruppe})
        ids = []
        for g in gruppe:
            ids.append(_korrektur(c, g["feld"], json.loads(g["wert_neu"]), json.loads(g["wert_alt"]), grund, nimmt_zurueck=g["id"],
                                  zu_korrektur=ids[0] if ids else None, **{f"{tabelle}_id": id_}))
        if tabelle == "buchung":
            danach = _zeile(c, id_)
            if danach["quelle"] in HAND and any(g["feld"] in GELD for g in gruppe) and abs(satz_abweichung(danach)) > TOLERANZ_SATZ_CT:
                raise Konflikt("Nach der Rücknahme passten Betrag vor Abzügen, Gebühren, Steuern und Endbetrag nicht zusammen.", grund="geldsatz")
            _offen_nach_ruecknahme(c, jetzt, danach)
        kein_neuer_ueberverkauf(c, vorher)
        return ids
    return db.schreibe(con, fn)


def papier_aendern(con, papier_id_, felder, grund=None) -> list[int]:
    """Stammdaten ändern, je Feld eine Korrektur mit papier_id."""
    grund = grund_text(grund)

    def fn(c):
        r = c.execute("SELECT * FROM papier WHERE id = ?", (papier_id_,)).fetchone()
        if r is None:
            raise NichtGefunden("Papier nicht gefunden")
        falsch = {k: "nicht änderbar" for k in felder if k not in PAPIERFELDER}
        if falsch:
            raise Regelverstoss("Änderung nicht möglich.", falsch)
        neu = {k: v for k, v in felder.items() if v != r[k]}
        if falsch := {k: "Text" for k, v in neu.items() if not (v is None or isinstance(v, str))} or zu_lang(neu) or symbol_fehler(neu.get("symbol")):
            raise Regelverstoss("Änderung nicht möglich.", falsch)
        if "waehrung" in neu and not waehrung.notierung(neu["waehrung"]):
            raise Regelverstoss("Änderung nicht möglich.", {"waehrung": waehrung.TEXT})
        _setze(c, "papier", papier_id_, neu)
        return [_korrektur(c, k, r[k], v, grund, papier_id=papier_id_) for k, v in neu.items()]
    return db.schreibe(con, fn)


def marktwert_festschreiben(con, kurs_eur) -> list[int]:
    """Offene Marktwert-Einstände einmal festschreiben, sobald ein Kurs da ist; erledigt einstand_offen."""
    def fn(c):
        ids = []
        for r in c.execute("""SELECT * FROM buchung WHERE aktiv = 1 AND netto_ct IS NULL
                              AND (einstand_quelle = 'marktwert' OR art = 'auslieferung') ORDER BY id""").fetchall():
            w = _marktwert(c, dict(r), kurs_eur)
            if w is None:
                continue
            werte = {"netto_ct": w, **({"brutto_ct": brutto_aus_netto(r["art"], {**dict(r), "netto_ct": w})} if r["art"] == "auslieferung" else {})}
            _setze(c, "buchung", r["id"], werte)
            k = _korrektur(c, "netto_ct", None, w, FESTGESCHRIEBEN, buchung_id=r["id"])
            if "brutto_ct" in werte:
                _korrektur(c, "brutto_ct", None, werte["brutto_ct"], FESTGESCHRIEBEN, buchung_id=r["id"], zu_korrektur=k)
            c.execute("""UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst', erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                         WHERE schluessel IN (?, ?) AND status = 'offen'""", (f"einstand_offen:buchung:{r['id']}", f"erloes_offen:buchung:{r['id']}"))
            ids.append(r["id"])
        return ids
    return db.schreibe(con, fn)


# --- Import von Dateien; die Leser für CSV und Gesamtexport stehen in einlesen/datei_*.py ---

def anlegen_stapel(con, format, sha256, buchungen, *, kurs_eur=None) -> int:
    """Alle Buchungen einer Importdatei als ein Stapel, quelle='datei': alles oder nichts, Überverkauf erst am Ende.
    Dieselbe Datei (sha256) noch einmal: der vorhandene Stapel, nichts ändert sich. Fehler nennen die Zeile (ab 1)."""
    class Vorhanden(Exception):
        pass

    def fn(c):
        r = c.execute("SELECT id FROM stapel WHERE sha256 = ? AND zurueckgenommen IS NULL", (sha256,)).fetchone()
        if r:   # in der Transaktion geprüft: auch ein gleichzeitiger Import derselben Datei bekommt den vorhandenen Stapel
            raise Vorhanden(r[0])
        vorher = ueberverkauf(c)
        try:
            sid = c.execute("INSERT INTO stapel(format, sha256) VALUES (?, ?)", (format, sha256)).lastrowid
        except sqlite3.IntegrityError:
            raise Regelverstoss("Format oder Prüfsumme ungültig.", {"format": "unbekannt"}) from None
        nr = {}
        for i, b in enumerate(buchungen, 1):
            try:
                nr[anlegen(c, {**b, "quelle": "datei", "stapel_id": sid}, kurs_eur=kurs_eur, ueberverkauf_pruefen=False)] = i
            except Fehler as e:
                e.daten["zeile"] = i
                raise
        try:
            kein_neuer_ueberverkauf(c, vorher)
        except Konflikt as e:
            for u in e.daten["ueberverkauf"]:
                u["nr"] = nr.get(u["buchung_id"])
            raise
        return sid
    try:
        return db.schreibe(con, fn)
    except Vorhanden as v:
        return v.args[0]


ZUM_BEZUG = "Kauf der Bezugsrechte gehört zum Bezug (von selbst)"      # Grund der automatischen Verbindung (einlesen/massnahmen.py)
NICHT_ZURUECKGENOMMEN = "nimmt_zurueck IS NULL AND NOT EXISTS (SELECT 1 FROM korrektur r WHERE r.nimmt_zurueck = k.id)"


def _von_selbst_bestaetigt(c, bid) -> list:
    """Bezüge einer Buchung, die nur die App angelegt hat: ein Bestandsbericht oder eine Kontozeile bestätigt sie, ohne dass der
    Nutzer zu dieser Zeile etwas beantwortet hat. [(bezug_id, dokument_id, position)]"""
    return c.execute("""SELECT z.id, z.dokument_id, z.position FROM beleg_bezug z JOIN dokument d ON d.id = z.dokument_id
        WHERE z.buchung_id = ? AND z.rolle = 'bestaetigung' AND (d.belegart IN ('kundenreporting', 'jahresdepotauszug')
            OR (d.belegart = 'kontoauszug' AND NOT EXISTS (SELECT 1 FROM pruefpunkt p WHERE p.dokument_id = z.dokument_id
                AND p.status <> 'offen' AND coalesce(p.loesung, '') <> 'von selbst'
                AND json_extract(p.daten, '$.position') IS z.position)))""", (bid,)).fetchall()


def _bestaetigungen_loesen(c, bezuege):
    """Automatische Bestätigungen entfernen; eine Kontozeile ist danach wieder offen, samt der Frage, die sich damit erledigt hatte."""
    for bezug, dok, position in bezuege:
        c.execute("DELETE FROM beleg_bezug WHERE id = ?", (bezug,))
        if position is not None:
            c.execute("UPDATE dokument SET zustand = 'gelesen' WHERE id = ? AND belegart = 'kontoauszug' AND zustand = 'gebucht'", (dok,))
            c.execute("""UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE loesung = 'von selbst'
                         AND schluessel = ?""", (f"beleg_fehlt:dok:{dok}:{position}",))


def stapel_zuruecknehmen(con, stapel_id, grund=None) -> list[int]:
    """Den Stapel ungeschehen machen: seine Buchungen, deren Korrekturen und Prüfpunkte werden gelöscht, der Stapel bleibt als
    „zurückgenommen“ stehen. Geht nur, solange keine Buchung daraus mit einem Beleg verknüpft, von Hand korrigiert, in einer
    anderen aufgegangen oder Ziel eines Verweises (Storno, gehört zu, ersetzt durch) einer anderen Buchung ist; sonst Konflikt
    'stapel_hindernisse' mit hindernisse=[{buchung_id, hindernis}]. Was die App von selbst getan hat, zählt nicht und verschwindet
    mit: Bestätigungen durch Bestandsbericht oder Kontozeile und die Verbindung eines Bezugsrechts mit seinem Bezug. Die Löschsperre wird dafür nur in dieser Transaktion
    und nur für diese Buchungen aufgehoben; ein Überverkauf danach rollt alles zurück."""
    def fn(c):
        s = c.execute("SELECT * FROM stapel WHERE id = ?", (stapel_id,)).fetchone()
        if s is None:
            raise NichtGefunden("Stapel nicht gefunden")
        if s["zurueckgenommen"]:
            raise Konflikt("Stapel ist schon zurückgenommen.", grund="schon_zurueckgenommen")
        ids = [r[0] for r in c.execute("SELECT id FROM buchung WHERE stapel_id = ? ORDER BY id", (stapel_id,))]
        menge = set(ids)
        hindernisse, bestaetigt, verbunden = [], [], []
        for bid in ids:
            automatisch = _von_selbst_bestaetigt(c, bid)
            bestaetigt += automatisch
            b = c.execute("SELECT aktiv, ersetzt_durch FROM buchung WHERE id = ?", (bid,)).fetchone()
            if c.execute("SELECT count(*) FROM beleg_bezug WHERE buchung_id = ?", (bid,)).fetchone()[0] > len(automatisch):
                hindernisse.append({"buchung_id": bid, "hindernis": "verknuepft"})
            elif b["ersetzt_durch"] is not None or not b["aktiv"]:
                hindernisse.append({"buchung_id": bid, "hindernis": "ersetzt" if b["ersetzt_durch"] is not None else "ausser_kraft"})
            elif c.execute(f"""SELECT 1 FROM korrektur k WHERE buchung_id = ? AND {NICHT_ZURUECKGENOMMEN}
                              AND NOT (grund = ? AND (wert_alt IS NULL OR wert_alt = 'null'))   -- Festschreiben des Marktwerts
                              AND grund NOT IN ({','.join('?' * len(NEUPRUEFUNG))})   -- Neuprüfung, nicht der Nutzer
                              AND NOT (grund = ? AND feld = 'gehoert_zu')""", (bid, FESTGESCHRIEBEN, *NEUPRUEFUNG, ZUM_BEZUG)).fetchone():
                hindernisse.append({"buchung_id": bid, "hindernis": "korrigiert"})
            for (andere,) in c.execute("""SELECT id FROM buchung WHERE (storno_von = ? OR gehoert_zu = ? OR ersetzt_durch = ?)
                                          ORDER BY id""", (bid, bid, bid)):
                if andere in menge:
                    continue
                k = c.execute(f"""SELECT id FROM korrektur k WHERE buchung_id = ? AND feld = 'gehoert_zu' AND grund = ? AND wert_neu = ?
                                  AND {NICHT_ZURUECKGENOMMEN} ORDER BY id DESC LIMIT 1""", (andere, ZUM_BEZUG, str(bid))).fetchone()
                if k and c.execute("SELECT 1 FROM buchung WHERE id = ? AND gehoert_zu = ? AND storno_von IS NOT ? AND ersetzt_durch IS NOT ?",
                                   (andere, bid, bid, bid)).fetchone():
                    verbunden.append((k[0], andere))
                else:
                    hindernisse.append({"buchung_id": andere, "hindernis": "verweis", "auf": bid})
            m = c.execute("SELECT art, papier_id, gegen_papier_id, datum FROM buchung WHERE id = ?", (bid,)).fetchone()
            if m["art"] in ("split", "kennungswechsel"):   # spätere Buchungen des Papiers stehen in der Stückelung danach
                for (andere,) in c.execute(f"""SELECT id FROM buchung WHERE aktiv = 1 AND papier_id IN (?, ?) AND datum >= ?
                                               AND id NOT IN ({','.join('?' * len(ids))}) ORDER BY id""",
                                           (m["papier_id"], m["gegen_papier_id"], m["datum"], *ids)):
                    hindernisse.append({"buchung_id": andere, "hindernis": "nach_split", "auf": bid})
        if hindernisse:
            raise Konflikt("Einige Buchungen dieser Datei haben einen Beleg, sind korrigiert oder werden von anderen Buchungen genannt.",
                           grund="stapel_hindernisse", hindernisse=hindernisse)
        vorher = ueberverkauf(c)
        c.execute("UPDATE stapel SET zurueckgenommen = strftime('%Y-%m-%dT%H:%M:%S','now') WHERE id = ?", (stapel_id,))
        _bestaetigungen_loesen(c, bestaetigt)
        if ids:
            platz = ",".join("?" * len(ids))
            with _ohne_loeschsperre(c):
                for k, andere in verbunden:      # Bezugsrecht außerhalb des Stapels: nur die automatische Verbindung fällt weg
                    c.execute("UPDATE buchung SET gehoert_zu = NULL WHERE id = ?", (andere,))
                    c.execute("DELETE FROM korrektur WHERE id = ?", (k,))
                fragen = {s for (s,) in c.execute(f"DELETE FROM pruefpunkt WHERE buchung_id IN ({platz}) RETURNING schluessel", ids).fetchall()}
                c.execute(f"DELETE FROM korrektur WHERE buchung_id IN ({platz})", ids)
                c.execute(f"DELETE FROM buchung WHERE id IN ({platz})", ids)
                _zusammenfuehrungen_ohne(c, menge, fragen)
        kein_neuer_ueberverkauf(c, vorher)
        return ids
    return db.schreibe(con, fn)


def _zusammenfuehrungen_ohne(c, buchungen, fragen):
    """Die Hauptzeilen der Zusammenführungen (papier_selbst.zusammenfuehren) nennen Buchungen und Fragen, die es nicht mehr gibt: herausnehmen.
    Die Nummern der zuletzt gelöschten vergibt SQLite neu; `bis` und `bis_frage` sinken deshalb mit, sonst gälte Neues als schon damals da.
    Nur bei aufgehobener Sperre."""
    hoechste = {k: c.execute(f"SELECT coalesce(max(id), 0) FROM {t}").fetchone()[0] for k, t in (("bis", "buchung"), ("bis_frage", "pruefpunkt"))}
    for k, alt in c.execute("SELECT id, wert_alt FROM korrektur WHERE feld = 'kennung' AND json_type(wert_alt, '$.ziel') = 'integer'").fetchall():
        merk = json.loads(alt)
        neu = {**merk, **{f: min(merk[f], n) for f, n in hoechste.items()}, "fehlt": {b: n for b, n in merk["fehlt"].items() if int(b) not in buchungen},
               **{f: [s for s in merk[f] if s not in fragen] for f in ("fragen", "geschlossen")}}
        if "buchungen" in merk:
            neu["buchungen"] = [z for z in merk["buchungen"] if z[0] not in buchungen]
        if neu != merk:
            c.execute("UPDATE korrektur SET wert_alt = ? WHERE id = ?", (json.dumps(neu, ensure_ascii=False), k))


SPERREN = ("buchung_nicht_loeschen", "korrektur_nicht_loeschen", "korrektur_unveraenderlich")


class _ohne_loeschsperre:
    """Löschsperren nur innerhalb der laufenden Transaktion aufheben und danach genau wiederherstellen."""

    def __init__(self, c):
        if not c.in_transaction:
            raise RuntimeError("nur in einer Transaktion")
        self.c = c

    def __enter__(self):
        self.sql = [r[0] for r in self.c.execute(
            f"SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name IN ({','.join('?' * len(SPERREN))})", SPERREN)]
        for n in SPERREN:
            self.c.execute(f"DROP TRIGGER IF EXISTS {n}")
        return self

    def __exit__(self, *_):
        for sql in self.sql:
            self.c.execute(sql)

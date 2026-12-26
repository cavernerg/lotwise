"""Einzahlungen und Auszahlungen, die der Nutzer selbst nennt (Tabelle kontobuchung), von Hand oder aus einer Importdatei.

Die Angabe steht mit ihrem Verlauf in `kontobuchung`. Solange kein Kontoauszug sie bestätigt, steht sie zusätzlich als Kontobewegung mit dem
Schlüssel `hand:<id>` da, ohne Fundstelle und ohne Saldo: So zählt sie überall mit (Seite „Bankkonto“, investiertes Kapital, CSV), ohne
dass eine Abfrage sie kennen muss. `abgleichen` läuft als Haken nach jedem Schreibvorgang und stellt beides immer aus den Angaben und den
Auszügen her: Nennt ein Auszug desselben Bankkontos denselben Betrag am selben Tag oder höchstens NAEHE Tage daneben, und passt nur diese
eine Zeile zu nur dieser einen Buchung, bestätigt er sie; dann zählt nur seine Zeile. Fällt der Auszug weg, zählt die Buchung wieder.

Im Zweifel fragt „Belege“ (Prüfpunkt doppelt_verdacht/kontobuchung), und bis zur Antwort zählt nur der Auszug. Gründe: `mehrere`
(mehrere Zeilen oder mehrere Buchungen passen), `betrag` (der Betrag weicht etwas ab), `konto` (ein Bankkonto ohne Nummer, und die Zahlung
steht auf dem Auszug eines Bankkontos mit Nummer) und `fehlt` (ein Auszug deckt die Tage ab und nennt die Zahlung nicht)."""
import datetime as dt
import json
import re
from collections import Counter

from lotwise import db, waehrung
from lotwise.einlesen import bewegungen, depots, einordnung, pruefliste, saldenkette
from lotwise.kern import buchen
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss, grund_text
from lotwise.zahlen import GRENZE, cent

ARTEN = {"einzahlung": "Einzahlung", "auszahlung": "Auszahlung"}
FELDER = ("art", "konto", "datum", "betrag", "waehrung", "notiz")
NAEHE = 5                     # Tage zwischen der Angabe des Nutzers und dem Buchungstag der Bank
AEHNLICH = 0.1                # so weit darf ein Betrag abweichen, damit Lotwise nachfragt
NOTIZ_MAX, NAME_MAX = 1000, 60
NEUE_JE_DATEI = 50            # so viele Bankkonten legt eine Importdatei höchstens an
OHNE_NUMMER_MAX = 200         # so viele Bankkonten ohne Nummer führt ein Konto höchstens (sie lassen sich nicht löschen)
FRAGE = "kontobuchung"
AUSZUG = "auszug"             # in `andere`: Der Nutzer weiß, dass der Auszug die Zahlung nicht nennt
SQL = "SELECT k.*, b.nummer, b.waehrung, b.name konto_name, b.umfang FROM kontobuchung k JOIN bankkonto b ON b.id = k.konto"
SPALTE = {"art": "art", "konto": "konto", "datum": "datum", "betrag": "betrag_kw"}


class Lauf:
    """Was ein Lauf über viele Buchungen nur einmal liest: Bankkonten, ihre Depots und die lückenlosen Zeiträume der Auszüge. Gilt, solange
    der Lauf keine Auszüge schreibt; ein neues Bankkonto liest es neu."""
    def __init__(self, c):
        self.c, self.neue, self.bereiche = c, 0, {}
        # ohne Zeile eines Auszugs gibt es auf einem Bankkonto nichts zu vergleichen
        self.mit_auszug = {k for (k,) in c.execute("SELECT DISTINCT konto FROM kontobewegung WHERE schluessel NOT LIKE 'hand:%'")}
        self.laden()

    def laden(self):
        self.konten = {r["id"]: {**dict(r), "form": r["name"] and bewegungen.suchform(r["name"]), "ohne": depots.ohne_nummer(r["nummer"])}
                       for r in self.c.execute("SELECT id, nummer, name, waehrung, umfang FROM bankkonto ORDER BY id")}
        self.zu = db.einstellung(self.c, "verrechnungskonten", {}) or {}
        self._fremde, self.namen = {}, {}

    def fremde(self, k):
        """Bankkonten mit Nummer, auf denen eine Zahlung der Buchung k (Bankkonto ohne Nummer) stehen kann."""
        hier = self.zu.get(k["nummer"])
        if (k["waehrung"], hier) not in self._fremde:
            self._fremde[k["waehrung"], hier] = [
                i for i, b in self.konten.items() if i in self.mit_auszug and b["waehrung"] == k["waehrung"] and b["umfang"] == "alle"
                and not b["ohne"] and (b["nummer"] not in self.zu or hier and self.zu[b["nummer"]] == hier)]
        return self._fremde[k["waehrung"], hier]


# --- Eingaben prüfen ---

def _werte(c, b, pflicht=True, lauf=None) -> dict:
    """Geprüfte Werte für die Tabelle; ein neues Bankkonto entsteht dabei. Fehler nennen ihr Feld."""
    fehler = {k: "unbekanntes Feld" for k in b if k not in (*FELDER, "konto_neu")}
    aus = {}

    def feld(name, fn):
        if b.get(name) is None:
            if pflicht or name in b:
                fehler[name] = "Pflichtfeld"
            return
        try:
            aus[SPALTE[name]] = fn(b[name])
        except ValueError as e:
            fehler[name] = str(e)
    feld("art", _art)
    feld("datum", buchen._datum)
    feld("betrag", _betrag)
    if "notiz" in b:
        n = b["notiz"]
        if n is not None and not (isinstance(n, str) and len(n.strip()) <= NOTIZ_MAX):
            fehler["notiz"] = f"höchstens {NOTIZ_MAX} Zeichen"
        else:
            aus["notiz"] = (n or "").strip() or None
    neu = b.get("konto_neu")
    if neu is None:
        feld("konto", lambda k: _konto(c, k))
        if aus.get("konto") and b.get("waehrung") is not None:
            (w,) = c.execute("SELECT waehrung FROM bankkonto WHERE id = ?", (aus["konto"],)).fetchone()
            if b["waehrung"] != w:
                fehler["waehrung"] = f"Dieses Bankkonto führt {w}."
    elif not isinstance(neu, dict) or b.get("konto") is not None:
        fehler["konto"] = "entweder ein vorhandenes oder ein neues Bankkonto"
    else:
        fehler.update(_neues_konto_fehler(c, neu))
    if fehler:
        raise Regelverstoss("Buchung unvollständig oder falsch.", fehler)
    if neu is not None:
        aus["konto"] = konto_anlegen(c, neu["name"], neu["waehrung"], neu.get("depot"), lauf)
    return aus


def _art(v):
    if not isinstance(v, str) or v not in ARTEN:
        raise ValueError("Einzahlung oder Auszahlung")
    return v


def _betrag(v):
    n = cent(v)
    if n <= 0:
        raise ValueError("muss größer als 0 sein")
    return n


def _konto(c, kennung):
    m = re.fullmatch(r"konto:([1-9][0-9]{0,17})", kennung) if isinstance(kennung, str) else None        # Form aus bewegungen.kennung
    r = m and c.execute("SELECT id FROM bankkonto WHERE id = ? AND umfang = 'alle'", (int(m[1]),)).fetchone()
    if not r:
        raise ValueError("unbekanntes Bankkonto")
    return r[0]


def _neues_konto_fehler(c, k) -> dict:
    fehler = {x: "unbekanntes Feld" for x in k if x not in ("name", "waehrung", "depot")}
    name = k.get("name")
    if not isinstance(name, str) or not 0 < len(name.strip()) <= NAME_MAX:
        fehler["name"] = f"1 bis {NAME_MAX} Zeichen"
    elif waehrung.gueltig(k.get("waehrung")) and konto_mit_name(c, name, k["waehrung"]):
        fehler["name"] = "Ein Bankkonto mit diesem Namen gibt es schon."
    if not waehrung.gueltig(k.get("waehrung")):
        fehler["waehrung"] = waehrung.TEXT
    alle = [d for (d,) in c.execute("SELECT id FROM depot")]
    if k.get("depot") is not None and k["depot"] not in alle:
        fehler["depot"] = "unbekannt"
    elif k.get("depot") is None and len(alle) > 1:
        fehler["depot"] = "Pflichtfeld"
    return fehler


def konto_mit_name(c, name, w):
    """Id des Bankkontos mit diesem Namen und dieser Währung (Groß- und Kleinschreibung egal) oder None."""
    gesucht = bewegungen.suchform(name)
    return next((i for i, n in c.execute("SELECT id, name FROM bankkonto WHERE waehrung = ? AND name IS NOT NULL ORDER BY umfang, id", (w,))
                 if bewegungen.suchform(n) == gesucht), None)


def konto_der_datei(c, name, w, lauf=None):
    """Bankkonto einer Importzeile: (Id oder None für ein neues, Name, Währung). name: Name oder gekürzte Nummer („…03“), wie Lotwise sie
    zeigt; ohne Namen das einzige Bankkonto (dieser Währung). ValueError, wenn es nicht eindeutig ist."""
    lauf, name = lauf or Lauf(c), (name or "").strip()[:NAME_MAX].strip()
    if (name, w) not in lauf.namen:
        lauf.namen[name, w] = _passende(lauf, name, w)
    alle = lauf.namen[name, w]
    if len(alle) > 1:
        raise ValueError("Mehrere Bankkonten passen; bitte Name und Währung angeben.")
    if not alle:
        return None, name or "Bankkonto", w or "EUR"
    if alle[0]["umfang"] != "alle":
        raise ValueError("Lotwise liest von diesem Bankkonto nur die Wertpapierumsätze (unter „Konten und Regeln“ änderbar)")
    return alle[0]["id"], alle[0]["name"] or depots.maskiert(alle[0]["nummer"]), alle[0]["waehrung"]


def _passende(lauf, name, w):
    alle = [r for r in lauf.konten.values() if w in (None, r["waehrung"])]
    if not name:
        return [r for r in alle if r["umfang"] == "alle"]
    gesucht = bewegungen.suchform(name)
    return [r for r in alle if r["name"] and r["form"] == gesucht] or \
        [r for r in alle if not r["ohne"] and name in (depots.maskiert(r["nummer"]), r["nummer"])]


def konto_anlegen(c, name, w, depot=None, lauf=None) -> int:
    """Bankkonto ohne Kontonummer. Ohne Angabe gehört es zum einzigen Depot; gibt es keines, bleibt es ohne Zuordnung. lauf: der Lauf einer
    Importdatei, der seine neuen Bankkonten zählt. Vorhandene über der Grenze gelten weiter, nur neue entstehen nicht."""
    if lauf and lauf.neue >= NEUE_JE_DATEI:
        raise Regelverstoss(f"Die Datei legt mehr als {NEUE_JE_DATEI} neue Bankkonten an. Prüfe die Spalte mit dem Bankkonto.",
                            {"name": f"höchstens {NEUE_JE_DATEI} neue Bankkonten je Datei"})
    if depots.anzahl_ohne_nummer(c) >= OHNE_NUMMER_MAX:
        raise Regelverstoss(f"Mehr als {OHNE_NUMMER_MAX} Bankkonten ohne Nummer gehen nicht. Nimm ein vorhandenes Bankkonto.",
                            {"name": f"höchstens {OHNE_NUMMER_MAX} Bankkonten ohne Nummer"})
    nummer = depots.neue_nummer(c)
    i = c.execute("INSERT INTO bankkonto(nummer, waehrung, name) VALUES (?,?,?)", (nummer, w, name.strip())).lastrowid
    alle = [d for (d,) in c.execute("SELECT id FROM depot")]
    if ziel := depot or (alle[0] if len(alle) == 1 else None):
        depots.konto_zuordnen(c, nummer, ziel)
    if lauf:
        lauf.neue += 1
        lauf.laden()
    return i


# --- Schreiben ---

def zeile(c, i):
    r = c.execute(SQL + " WHERE k.id = ?", (i,)).fetchone()
    if r is None:
        raise NichtGefunden("Buchung nicht gefunden")
    return r


# Felder im Verlauf (wert_alt, wert_neu), je mit der Prüfung ihres Werts. Sie werden beim Zurücknehmen Spalten eines UPDATE und kommen auch
# aus einem Gesamtexport; was nicht hier steht, gilt nie. konto_name: Name eines Bankkontos, das beim Vereinen weggefallen ist.
VERLAUF_FELDER = {
    "konto": lambda w: _zahl(w) and 0 < w < 2**53,
    "konto_name": lambda w: isinstance(w, str),
    "art": lambda w: isinstance(w, str) and w in ARTEN,
    "datum": lambda w: isinstance(w, str) and re.fullmatch(r"[12]\d{3}-\d{2}-\d{2}", w) is not None and _tag_gibt_es(w),
    "betrag_kw": lambda w: _zahl(w) and 0 < w < GRENZE,
    "notiz": lambda w: w is None or isinstance(w, str),
    "aktiv": lambda w: _zahl(w) and w in (0, 1),
    "dieselbe": lambda w: w is None or isinstance(w, str),
    "andere": lambda w: isinstance(w, str) and schluessel_ok(w),
}


def _zahl(w):
    return isinstance(w, int) and not isinstance(w, bool)


def _tag_gibt_es(t):
    try:
        return bool(dt.date.fromisoformat(t))
    except ValueError:
        return False


def schluessel_ok(text) -> bool:
    """Die Spalte `andere`: eine JSON-Liste von Texten."""
    try:
        w = json.loads(text)
    except (ValueError, RecursionError):
        return False
    return isinstance(w, list) and all(isinstance(x, str) for x in w)


def verlauf_ok(w) -> bool:
    return isinstance(w, dict) and all(k in VERLAUF_FELDER and VERLAUF_FELDER[k](v) for k, v in w.items())


def _merken(c, i, ereignis, alt=None, neu=None, grund=None, nimmt_zurueck=None) -> int:
    return c.execute("""INSERT INTO kontobuchung_verlauf(kontobuchung_id, ereignis, wert_alt, wert_neu, grund, nimmt_zurueck)
                        VALUES (?,?,?,?,?,?)""", (i, ereignis, json.dumps(alt or {}, ensure_ascii=False), json.dumps(neu or {}, ensure_ascii=False),
                                                  grund, nimmt_zurueck)).lastrowid


def _setzen(c, i, werte, ereignis, grund, nimmt_zurueck=None) -> int | None:
    """Spalten ändern und die Werte davor und danach festhalten; None, wenn sich nichts ändert."""
    r = zeile(c, i)
    neu = {k: v for k, v in werte.items() if r[k] != v}
    if not neu:
        return None
    # Eine Bestätigung wird danach neu gesucht (abgleichen): Sie kann an der alten Angabe oder Antwort hängen
    c.execute(f"UPDATE kontobuchung SET {', '.join(k + ' = ?' for k in neu)}, bewegung_id = NULL WHERE id = ?", (*neu.values(), i))
    return _merken(c, i, ereignis, {k: r[k] for k in neu}, neu, grund, nimmt_zurueck)


def anlegen(con, buchung, *, trotzdem=False, quelle="hand", stapel_id=None, datenstand=None, depot_neu=None, lauf=None) -> int:
    """Buchung anlegen. Steht die Zahlung schon da, gibt es den Konflikt aus `hinweis`; trotzdem: Der Nutzer sagt, es ist eine weitere."""
    def fn(c):
        if datenstand is not None and datenstand != db.datenstand(c):
            raise Konflikt("Inzwischen hat sich etwas geändert; bitte neu laden.", grund="veraltet")
        buchen.erstes_depot(c, depot_neu)
        im_lauf = lauf or Lauf(c)
        w = _werte(c, buchung, lauf=im_lauf)
        h = hinweis(c, w, im_lauf)
        if h and not trotzdem:
            raise Konflikt(h["text"], grund=h["grund"], zeilen=h["zeilen"])
        andere = sorted({*(z["schluessel"] for z in _kandidaten(c, _wie_zeile(im_lauf, w), im_lauf)["alle"]), AUSZUG} if h else ())
        i = c.execute("INSERT INTO kontobuchung(konto, art, datum, betrag_kw, notiz, quelle, stapel_id, andere) VALUES (?,?,?,?,?,?,?,?)",
                      (w["konto"], w["art"], w["datum"], w["betrag_kw"], w.get("notiz"), quelle, stapel_id, json.dumps(andere))).lastrowid
        _merken(c, i, "angelegt")
        return i
    return db.schreibe(con, fn)


def _nicht_doppelt(c, r, werte, trotzdem) -> dict:
    """Vor dem Ändern oder Wiedereinsetzen der Buchung r: Zählte dieselbe Zahlung danach zweimal, gibt es den Konflikt `schon_da`.
    trotzdem: Der Nutzer sagt, es ist eine weitere; dann stehen die vorhandenen in `andere`. Nennt nur ein Auszug die Zahlung,
    bestätigt er die Buchung; bei allem anderen fragt `abgleichen`."""
    k, lauf = {**dict(r), **werte}, Lauf(c)
    neu = {f: k[f] for f in ("id", "konto", "art", "datum", "betrag_kw", "andere")}
    if not k["aktiv"] or not (h := hinweis(c, neu, lauf)) or h["grund"] != "schon_da":
        return werte
    vergeben = {b for (b,) in c.execute("SELECT bewegung_id FROM kontobuchung WHERE bewegung_id IS NOT NULL AND id <> ?", (r["id"],))}
    da = [z for z in h["zeilen"] if z["von_hand"] or z["bewegung"] in vergeben]
    if not da:
        return werte
    if not trotzdem:
        raise Konflikt(h["text"], grund=h["grund"], zeilen=da)
    weitere = {z["schluessel"] for z in _kandidaten(c, _wie_zeile(lauf, neu), lauf)["alle"] if z["id"] in vergeben}
    return {**werte, "andere": json.dumps(sorted({*json.loads(k["andere"]), *weitere, AUSZUG}))}


def aendern(con, i, aenderungen, grund, *, trotzdem=False) -> int | None:
    """Nur die genannten Felder; gibt die Nummer im Verlauf (None: nichts geändert). Passt die Buchung danach zu einem Auszug,
    bestätigt er sie; trotzdem wie beim Anlegen."""
    def fn(c):
        if not zeile(c, i)["aktiv"]:
            raise Konflikt("Diese Buchung ist zurückgenommen. Sie muss zuerst wieder mitzählen.", grund="ausser_kraft")
        w = _werte(c, aenderungen, pflicht=False)
        r = zeile(c, i)
        if any(r[k] != w[k] for k in ("konto", "art", "datum", "betrag_kw") if k in w):
            w.update(dieselbe=None, andere="[]")            # die Antworten galten der alten Angabe
            w = _nicht_doppelt(c, r, w, trotzdem)
        return _setzen(c, i, w, "geaendert", grund_text(grund))
    return db.schreibe(con, fn)


def ausser_kraft(con, i, grund) -> int:
    def fn(c):
        if not zeile(c, i)["aktiv"]:
            raise Konflikt("Diese Buchung ist schon zurückgenommen.", grund="schon_ausser_kraft")
        return _setzen(c, i, {"aktiv": 0}, "ausser_kraft", grund_text(grund))
    return db.schreibe(con, fn)


def zuruecknehmen(con, i, verlauf_id, grund, *, trotzdem=False, weitere=(), mit=False) -> int:
    """Eine Änderung zurücknehmen, solange keine spätere auf ihr aufbaut. Zählt die Buchung danach wieder oder anders und steht dieselbe
    Zahlung schon da, gibt es den Konflikt `schon_da`; trotzdem wie beim Anlegen. weitere: [(Buchung, Nummer im Verlauf)] derselben Antwort,
    alles oder nichts; andere sind `andere_antwort`. mit: gehört zu so einer Antwort; danach steht deren Frage wieder da, und sie sagt, was doppelt sein kann."""
    def fn(c):
        if weitere:
            pruefliste.antwort_pruefen(c, _verlaeufe(i, verlauf_id, weitere))
        for x, vid in weitere:
            zuruecknehmen(c, x, vid, grund, trotzdem=trotzdem, mit=True)
        r = zeile(c, i)
        v = c.execute("SELECT * FROM kontobuchung_verlauf WHERE id = ? AND kontobuchung_id = ?", (verlauf_id, i)).fetchone()
        if v is None:
            raise NichtGefunden("Änderung nicht gefunden")
        if c.execute("SELECT 1 FROM kontobuchung_verlauf WHERE nimmt_zurueck = ?", (verlauf_id,)).fetchone():
            raise Konflikt("Diese Änderung ist schon zurückgenommen.", grund="schon_zurueckgenommen")
        alt, neu = json.loads(v["wert_alt"]), json.loads(v["wert_neu"])
        if not (verlauf_ok(alt) and verlauf_ok(neu)):
            raise Konflikt("Das lässt sich nicht zurücknehmen.", grund="nicht_zuruecknehmbar")
        if v["ereignis"] not in ("geaendert", "ausser_kraft", "antwort") or v["ereignis"] == "antwort" and "konto" in neu:
            raise Konflikt("Das lässt sich nicht zurücknehmen.", grund="nicht_zuruecknehmbar")
        weg = _vereinte(c)
        if any("konto" in w and _damals(weg, verlauf_id, w["konto"]) for w in (alt, neu)):
            raise Konflikt("Das Bankkonto von damals gibt es nicht mehr; es ist mit dem aus dem Kontoauszug vereint. Ändere stattdessen das Bankkonto.",
                           grund="bankkonto_vereint")
        if any(r[k] != w for k, w in neu.items()) or \
                "konto" in alt and not c.execute("SELECT 1 FROM bankkonto WHERE id = ?", (alt["konto"],)).fetchone():
            raise Konflikt("Inzwischen ist die Buchung noch einmal geändert. Nimm zuerst die spätere Änderung zurück.",
                           grund="inzwischen_geaendert")
        if not mit and {"aktiv", "konto", "art", "datum", "betrag_kw"} & set(alt):
            alt = _nicht_doppelt(c, r, alt, trotzdem)
        return _setzen(c, i, alt, "zurueckgenommen", grund_text(grund), verlauf_id)
    return db.schreibe(con, fn)


# --- Passende Zeilen der Auszüge ---

def _tage(tag, n):
    return (dt.date.fromisoformat(tag) + dt.timedelta(n)).isoformat()


def _mit_vorzeichen(k):
    return k["betrag_kw"] if k["art"] == "einzahlung" else -k["betrag_kw"]


def _wie_zeile(lauf, w):
    """Neue Werte in der Form einer gespeicherten Buchung."""
    b = lauf.konten[w["konto"]]
    return {"id": None, "andere": "[]", **w, "nummer": b["nummer"], "waehrung": b["waehrung"], "konto_name": b["name"], "umfang": b["umfang"]}


def _kandidaten(c, k, lauf, belegt=()) -> dict:
    """Zeilen der Auszüge nahe am Tag: {"genau", "aehnlich", "konto", "alle"}; konto: gleicher Betrag auf einem Bankkonto mit
    Nummer, wenn das der Buchung keine hat. Nie Zeilen, die die Bank sicher als Kauf,
    Ertrag oder Entgelt nennt, und nie solche mit einer Buchung."""
    andere, soll, fremd = set(json.loads(k["andere"])), _mit_vorzeichen(k), []
    if depots.ohne_nummer(k["nummer"]):
        fremd = [i for i in lauf.fremde(k) if bewegungen.kennung(i) not in andere]
    konten, nie = [*({k["konto"]} & lauf.mit_auszug), *fremd], tuple(bewegungen.VORGANG_SICHER)
    aus = {"genau": [], "aehnlich": [], "konto": []}
    for z in () if not konten else c.execute(f"""SELECT id, schluessel, konto, buchungstag, betrag_kw, waehrung, text, vorgang, gegenpartei FROM kontobewegung
                           WHERE konto IN ({','.join('?' * len(konten))}) AND buchungstag BETWEEN ? AND ? AND schluessel NOT LIKE 'hand:%'
                           AND wertpapier = 0 AND art_quelle <> 'buchung'
                           AND coalesce(bankkategorie, '') NOT IN ({','.join('?' * len(nie))}) ORDER BY buchungstag, id""",
                       (*konten, _tage(k["datum"], -NAEHE), _tage(k["datum"], NAEHE), *nie)):
        if z["id"] in belegt or z["schluessel"] in andere or z["betrag_kw"] * soll <= 0:
            continue
        if z["betrag_kw"] == soll:
            aus["konto" if z["konto"] in fremd else "genau"].append(z)
        elif z["konto"] == k["konto"] and abs(z["betrag_kw"] - soll) <= AEHNLICH * abs(soll):
            aus["aehnlich"].append(z)
    return {**aus, "alle": [z for zs in aus.values() for z in zs]}


def _abgedeckt(c, k, lauf) -> bool:
    """Ein lückenloser Auszug nennt jede Zahlung um diesen Tag."""
    bereiche = lauf.bereiche                                             # {Bankkonto: Bereiche}, hier gemerkt
    if k["konto"] not in bereiche:
        bereiche[k["konto"]] = saldenkette.kette(c, k["konto"])["bereiche"]
    return any(a <= _tage(k["datum"], -NAEHE) and _tage(k["datum"], NAEHE) <= b for a, b in bereiche[k["konto"]])


HINWEIS = {"schon_da": "Diese Zahlung steht schon da.", "aehnlich": "Auf dem Kontoauszug steht eine ähnliche Zahlung.",
           "nicht_im_auszug": "Für diesen Tag gibt es einen Kontoauszug, und diese Zahlung steht nicht darauf."}


def hinweis(c, w, lauf) -> dict | None:
    """Was vor dem Speichern zu sagen ist: {"grund", "text", "zeilen"} oder None. w: Werte aus _werte, bei einer vorhandenen mit `id`."""
    k = _wie_zeile(lauf, w)
    treffer = _kandidaten(c, k, lauf)
    hand = c.execute("""SELECT id, datum buchungstag, notiz FROM kontobuchung WHERE aktiv = 1 AND bewegung_id IS NULL AND konto = ? AND art = ?
                        AND datum = ? AND betrag_kw = ? AND id IS NOT ? ORDER BY id""", (w["konto"], w["art"], w["datum"], w["betrag_kw"], w.get("id"))).fetchall()
    zeilen, grund = treffer["genau"] or treffer["konto"], "schon_da"
    if not zeilen and not hand:
        zeilen, grund = treffer["aehnlich"], "aehnlich"
    if not zeilen and not hand:
        if not _abgedeckt(c, k, lauf):
            return None
        grund = "nicht_im_auszug"
    konto = lambda i: next((n or depots.maskiert(nr) for n, nr in c.execute("SELECT name, nummer FROM bankkonto WHERE id = ?", (i,))), None)        # noqa: E731
    return {"grund": grund, "text": HINWEIS[grund], "zeilen": [
        {"bewegung": z["id"], "buchungstag": z["buchungstag"], "betrag": z["betrag_kw"] / 100, "waehrung": z["waehrung"],
         "text": bewegungen.kurz(z["gegenpartei"] or z["text"] or z["vorgang"]), "bankkonto_name": konto(z["konto"]), "von_hand": False} for z in zeilen]
        + [{"kontobuchung": z["id"], "buchungstag": z["buchungstag"], "betrag": _mit_vorzeichen(w) / 100, "waehrung": k["waehrung"],
            "text": z["notiz"], "bankkonto_name": konto(w["konto"]), "von_hand": True} for z in hand]}


def treffer_der_datei(c, w, verbraucht, lauf) -> tuple[bool, list, int | None]:
    """Eine Importzeile gegen das Vorhandene: (genau dieselbe, Treffer [{buchung oder Zeile, stufe, grund}], Import der Buchung).
    verbraucht: Schlüssel schon vergebener Treffer; jeder passt nur zu einer Zeile der Datei."""
    k, tag = _wie_zeile(lauf, w), dt.date.fromisoformat(w["datum"])
    abstand = lambda t: abs((dt.date.fromisoformat(t) - tag).days)
    eigene = c.execute("""SELECT k.id, k.datum, k.aktiv, k.bewegung_id, k.stapel_id FROM kontobuchung k LEFT JOIN stapel s ON s.id = k.stapel_id
                          WHERE k.konto = ? AND k.art = ? AND k.betrag_kw = ? AND k.datum BETWEEN ? AND ?
                          AND (k.aktiv = 1 OR s.zurueckgenommen IS NULL) ORDER BY k.id""",
                       (w["konto"], w["art"], w["betrag_kw"], _tage(w["datum"], -NAEHE), _tage(w["datum"], NAEHE))).fetchall()
    auszug = _kandidaten(c, k, lauf)
    form = lambda art, i, t, stufe, grund, kw=w["betrag_kw"]: {art: i, "art": w["art"], "betrag": abs(kw) / 100, "waehrung": k["waehrung"], "datum": t, "abstand_tage": abstand(t), "stufe": stufe, "grund": grund}
    for r in eigene:
        if r["aktiv"] and r["datum"] == w["datum"] and ("kontobuchung", r["id"]) not in verbraucht:
            verbraucht |= {("kontobuchung", r["id"]), ("bewegung", r["bewegung_id"])}
            return True, [form("kontobuchung", r["id"], r["datum"], "passt", "gleiche Buchung (Bankkonto, Tag, Betrag)")], r["stapel_id"]
    for z in auszug["genau"]:
        if z["buchungstag"] == w["datum"] and ("bewegung", z["id"]) not in verbraucht:
            verbraucht.add(("bewegung", z["id"]))
            return True, [form("bewegung", z["id"], z["buchungstag"], "passt", "steht schon auf dem Kontoauszug")], None
    aus = [form("kontobuchung", r["id"], r["datum"], *(("aehnlich", "ähnliche Buchung: dieselbe?") if r["aktiv"] else
                                                       ("storniert", "Diese Buchung ist zurückgenommen."))) for r in eigene]
    aus += [form("bewegung", z["id"], z["buchungstag"], "aehnlich", "ähnliche Zahlung auf dem Kontoauszug: dieselbe?", z["betrag_kw"]) for z in auszug["alle"]]
    if not aus and _abgedeckt(c, k, lauf):
        aus = [{"stufe": "nicht_im_auszug", "grund": HINWEIS["nicht_im_auszug"]}]
    return False, aus, None


# --- Haken nach jedem Schreibvorgang ---

def abgleichen(c):
    """Bestätigungen, Fragen und die Kontobewegungen `hand:<id>` neu herstellen; wiederholbar, ohne Buchungen von Hand ohne Wirkung."""
    if not c.execute("SELECT 1 FROM kontobuchung LIMIT 1").fetchone():
        return
    alle, belegt, lauf = [dict(r) for r in c.execute(SQL + " ORDER BY k.id")], {}, Lauf(c)
    for k in alle:
        k["vorher"] = k["bewegung_id"]
        if k["bewegung_id"] is not None and _gilt_noch(c, k):
            belegt[k["bewegung_id"]] = k["id"]
        else:
            k["bewegung_id"] = None
    offen = [k for k in alle if k["aktiv"] and k["umfang"] == "alle" and k["bewegung_id"] is None]
    for k in offen:                                                     # was der Nutzer als dieselbe Zahlung genannt hat
        # auch auf einem anderen Bankkonto („Konten getrennt lassen“): Die Zahlung zählt dort, wo der Auszug sie nennt
        z = k["dieselbe"] and c.execute("SELECT id FROM kontobewegung WHERE schluessel = ?", (k["dieselbe"],)).fetchone()
        if z and z[0] not in belegt:
            belegt[z[0]], k["bewegung_id"] = k["id"], z[0]
    offen = [k for k in offen if k["bewegung_id"] is None]
    treffer = {k["id"]: _kandidaten(c, k, lauf, belegt) for k in offen}
    zahl = Counter(z["id"] for t in treffer.values() for z in t["genau"])
    for k in offen:
        genau = treffer[k["id"]]["genau"]
        if len(genau) == 1 and zahl[genau[0]["id"]] == 1:
            belegt[genau[0]["id"]], k["bewegung_id"] = k["id"], genau[0]["id"]
    _bestaetigungen(c, alle)
    fragen = {}
    for k in offen:
        if k["bewegung_id"] is not None:
            continue
        t = treffer[k["id"]]
        aehnlich = [z for z in t["aehnlich"] if z["id"] not in belegt and not zahl[z["id"]]]
        frage = next(((g, zs) for g, zs in (("mehrere", t["genau"]), ("betrag", aehnlich), ("konto", t["konto"])) if zs), None)
        if frage is None and AUSZUG not in json.loads(k["andere"]) and _abgedeckt(c, k, lauf):
            frage = ("fehlt", [])
        if frage:
            fragen[k["id"]] = _fragen(c, k, *frage)
    for (pid,) in c.execute("SELECT id FROM pruefpunkt WHERE unterart = ? AND status = 'offen'", (FRAGE,)).fetchall():
        if pid not in fragen.values():
            pruefliste.erledigen(c, pid)
    _zeilen(c, [k for k in alle if k["aktiv"] and k["umfang"] == "alle" and k["bewegung_id"] is None and k["id"] not in fragen])


def _gilt_noch(c, k):
    z = c.execute("SELECT konto, schluessel, buchungstag, betrag_kw FROM kontobewegung WHERE id = ?", (k["bewegung_id"],)).fetchone()
    return bool(z and k["aktiv"] and (z["schluessel"] == k["dieselbe"] or (
        z["konto"] == k["konto"] and z["betrag_kw"] == _mit_vorzeichen(k) and _tage(k["datum"], -NAEHE) <= z["buchungstag"] <= _tage(k["datum"], NAEHE))))


def _bestaetigungen(c, alle):
    """bewegung_id schreiben (erst alle lösen, dann setzen: eine Zeile bestätigt höchstens eine Buchung) und den Verlauf ergänzen."""
    anders = [k for k in alle if k["bewegung_id"] != k["vorher"]]
    c.executemany("UPDATE kontobuchung SET bewegung_id = NULL WHERE id = ?", [(k["id"],) for k in anders])
    c.executemany("UPDATE kontobuchung SET bewegung_id = ? WHERE id = ?", [(k["bewegung_id"], k["id"]) for k in anders])
    war = {i for i, e in c.execute("""SELECT kontobuchung_id, ereignis FROM kontobuchung_verlauf WHERE id IN (SELECT max(id) FROM kontobuchung_verlauf
                                      WHERE ereignis IN ('bestaetigt','geloest') GROUP BY kontobuchung_id)""") if e == "bestaetigt"}
    for k in alle:
        if k["bewegung_id"] is None:
            if k["id"] in war and k["aktiv"] and k["umfang"] == "alle":
                _merken(c, k["id"], "geloest")
        elif k["bewegung_id"] != k["vorher"]:
            if k["id"] not in war:
                _merken(c, k["id"], "bestaetigt")
            z = c.execute("SELECT art, art_quelle FROM kontobewegung WHERE id = ?", (k["bewegung_id"],)).fetchone()
            if z["art_quelle"] == "vorschlag" and z["art"] == k["art"]:          # der Nutzer hat die Art schon genannt
                einordnung.bestaetigen(c, [k["bewegung_id"]])
            elif z["art_quelle"] == "vorschlag" and z["art"] == "sonstiges":
                einordnung.von_hand(c, k["bewegung_id"], k["art"], "laut Buchung von Hand")


def _zeilen(c, gelten):
    """Genau diese Buchungen stehen als Kontobewegung `hand:<id>` da."""
    da = {r["schluessel"]: r for r in c.execute("""SELECT id, schluessel, konto, buchungstag, betrag_kw, waehrung, betrag_ct, art, notiz
                                                   FROM kontobewegung WHERE schluessel LIKE 'hand:%'""")}
    for k in gelten:
        r, kw = da.pop(f"hand:{k['id']}", None), _mit_vorzeichen(k)
        soll = {"konto": k["konto"], "buchungstag": k["datum"], "betrag_kw": kw, "waehrung": k["waehrung"], "art": k["art"], "notiz": k["notiz"]}
        if r is not None and all(r[f] == w for f, w in soll.items()):
            continue
        soll.update(betrag_ct=bewegungen._in_euro(c, kw, k["waehrung"], k["datum"]), vorgang=ARTEN[k["art"]],
                    suchtext=bewegungen.suchform(f"{ARTEN[k['art']]} {k['notiz'] or ''}"))
        if r is not None:
            c.execute(f"UPDATE kontobewegung SET {', '.join(f + ' = ?' for f in soll)} WHERE id = ?", (*soll.values(), r["id"]))
            continue
        soll.update(schluessel=f"hand:{k['id']}", wertpapier=0, art_quelle="hand")
        c.execute(f"INSERT INTO kontobewegung({', '.join(soll)}) VALUES ({','.join('?' * len(soll))})", tuple(soll.values()))
    c.executemany("DELETE FROM kontobewegung WHERE id = ?", [(r["id"],) for r in da.values()])


# --- Fragen in „Belege“ ---

TEXTE = {"mehrere": "Auf dem Kontoauszug passt mehr als eine Zahlung dazu.", "betrag": "Auf dem Kontoauszug steht ein etwas anderer Betrag.",
         "konto": "Dieselbe Zahlung steht auf dem Kontoauszug eines Bankkontos mit Nummer.",
         "fehlt": "Der Kontoauszug für diese Zeit nennt sie nicht.", "eine_zeile": "Auf dem Kontoauszug steht dafür nur eine Zahlung, von Hand mehrere."}


def _fragen(c, k, grund, zeilen) -> int:
    fund = {z["id"]: c.execute("SELECT min(dokument_id) FROM kontobewegung_fundstelle WHERE bewegung_id = ?", (z["id"],)).fetchone()[0] for z in zeilen}
    daten = {"kontobuchung": k["id"], "grund": grund, "art": k["art"], "buchungstag": k["datum"], "betrag": _mit_vorzeichen(k) / 100,
             "waehrung": k["waehrung"], "bankkonto": bewegungen.kennung(k["konto"]), "bankkonto_name": k["konto_name"] or depots.maskiert(k["nummer"]),
             "zeilen": [{"bewegung": z["id"], "buchungstag": z["buchungstag"], "betrag": z["betrag_kw"] / 100, "waehrung": z["waehrung"],
                         "dokument_id": fund[z["id"]]} for z in zeilen]}
    if grund == "konto":
        r = c.execute("SELECT nummer, name FROM bankkonto WHERE id = ?", (zeilen[0]["konto"],)).fetchone()
        daten["ziel_name"] = r["name"] or depots.maskiert(r["nummer"])
    tag = dt.date.fromisoformat(k["datum"]).strftime("%d.%m.%Y")
    text = TEXTE["eine_zeile" if grund == "mehrere" and len(zeilen) == 1 else grund]
    pid = pruefliste.anlegen(c, "doppelt_verdacht", f"kontobuchung:{k['id']}:{grund}:{'-'.join(str(z['id']) for z in zeilen)}",
                             f"{ARTEN[k['art']]} von Hand vom {tag}: {text}", unterart=FRAGE, daten=daten)
    # Die Frage entsteht immer aus dem heutigen Stand: Ist sie noch nötig, wurde ihre Antwort zurückgenommen
    c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE id = ? AND status <> 'offen'", (pid,))
    return pid


def partner(c, d, hoechstens=20) -> list[int]:
    """Nummern der Buchungen von Hand, auf die die eine Zeile des Auszugs passt, die gefragte zuerst; sonst nur die gefragte."""
    ich, zs = c.execute("SELECT konto, art, betrag_kw FROM kontobuchung WHERE id = ?", (d["kontobuchung"],)).fetchone(), d.get("zeilen") or []
    if d.get("grund") != "mehrere" or len(zs) != 1 or ich is None:
        return [d["kontobuchung"]]
    return [d["kontobuchung"], *(i for (i,) in c.execute("""SELECT id FROM kontobuchung WHERE id <> ? AND konto = ? AND art = ? AND betrag_kw = ? AND aktiv = 1
            AND bewegung_id IS NULL AND abs(julianday(datum) - julianday(?)) <= ? ORDER BY datum, id LIMIT ?""",
                                                         (d["kontobuchung"], *ich, zs[0]["buchungstag"], NAEHE, hoechstens - 1)))]


def antworten(c, pid, antwort, werte, grund) -> tuple[int, int | None, list]:
    """Antwort auf eine Frage: dieselbe {bewegung?, kontobuchung?, alle?, getrennt?} | andere | ausser_kraft. Gibt (Buchung, Nummer in ihrem Verlauf,
    weitere solche Paare). Passt eine Zeile auf mehrere Buchungen, nennt kontobuchung, welche es ist; „andere“ gilt dann für alle, und mit
    alle = ja sind alle diese eine Zahlung: Eine zählt mit der Zeile, die übrigen sind zurückgenommen.
    Steht die Zeile auf einem anderen Bankkonto, werden beide eines; mit getrennt = ja bleiben sie zwei, und die Zahlung zählt beim Auszug."""
    d = json.loads(pruefliste.zeile(c, pid)["daten"])
    alle, ids = partner(c, d), [z["bewegung"] for z in d["zeilen"]]
    i = (werte or {}).get("kontobuchung", d["kontobuchung"])
    if isinstance(i, bool) or i not in alle:
        raise Regelverstoss("Welche Buchung ist es?", {"kontobuchung": "eine von " + ", ".join(map(str, alle))})
    weitere, eine = [], (werte or {}).get("alle", False)
    if not isinstance(eine, bool) or eine and (antwort != "dieselbe" or len(alle) < 2):
        raise Regelverstoss("Hier gibt es nur eine Buchung.", {"alle": "nur bei mehreren Buchungen zu einer Zeile"})
    getrennt = (werte or {}).get("getrennt", False)
    if not isinstance(getrennt, bool) or getrennt and (antwort != "dieselbe" or d["grund"] != "konto"):
        raise Regelverstoss("Hier geht es nur um ein Bankkonto.", {"getrennt": "nur, wenn die Zahlung auf einem anderen Bankkonto steht"})
    k, grund = zeile(c, i), grund_text(grund)
    zeilen = {r["id"]: r for r in c.execute(f"SELECT id, schluessel, konto FROM kontobewegung WHERE id IN ({','.join('?' * len(ids))})", ids)}
    if antwort == "ausser_kraft":
        v = ausser_kraft(c, i, grund)
    elif antwort == "andere":
        weg = {AUSZUG, *(z["schluessel"] for z in zeilen.values())}
        if d["grund"] == "konto":
            weg |= {bewegungen.kennung(z["konto"]) for z in zeilen.values()}
        nicht = lambda x: _setzen(c, x, {"andere": json.dumps(sorted({*json.loads(zeile(c, x)["andere"]), *weg}))}, "antwort", grund)        # noqa: E731
        v = nicht(i)
        weitere = [(x, nicht(x)) for x in alle if x != i]
    else:
        bid = (werte or {}).get("bewegung", ids[0] if len(ids) == 1 else None)
        if isinstance(bid, bool) or not isinstance(bid, int) or bid not in zeilen:
            raise Regelverstoss("Welche Zahlung ist es?", {"bewegung": "bitte wählen" if ids else "Der Kontoauszug nennt keine passende Zahlung."})
        z = zeilen[bid]
        if d["grund"] == "konto" and not getrennt:
            name = _vereinen(c, k["konto"], z["konto"])
            c.execute("UPDATE kontobuchung SET dieselbe = ? WHERE id = ?", (z["schluessel"], i))
            v = None
            _merken(c, i, "antwort", {"konto": k["konto"], "konto_name": name}, {"konto": z["konto"], "dieselbe": z["schluessel"]}, grund)
        else:
            v = _setzen(c, i, {"dieselbe": z["schluessel"]}, "antwort", grund)
            if eine:
                weitere = [(x, ausser_kraft(c, x, grund)) for x in alle if x != i]
    pruefliste.erledigen(c, pid, antwort)
    if weitere:
        pruefliste.antwort_merken(c, pid, _verlaeufe(i, v, weitere))
    return i, v, weitere


def _verlaeufe(i, v, weitere) -> list:
    return sorted([i, v] for i, v in [(i, v), *weitere])


def _vereinte(c) -> list:
    """[(Nummer im Verlauf, Bankkonto, Name)] der beim Vereinen weggefallenen Bankkonten, das älteste zuerst. Ihre Id vergibt SQLite wieder;
    ein Eintrag im Verlauf mit einer kleineren Nummer meint deshalb das alte Bankkonto, nicht das, das heute so heißt."""
    return [tuple(r) for r in c.execute("""SELECT id, json_extract(wert_alt, '$.konto'), json_extract(wert_alt, '$.konto_name')
                                           FROM kontobuchung_verlauf WHERE ereignis = 'antwort' AND json_type(wert_alt, '$.konto') = 'integer'
                                           ORDER BY id""")]


def _damals(vereint, verlauf_id, konto) -> str | None:
    """Name des Bankkontos, wenn es seit diesem Eintrag weggefallen ist, sonst None."""
    return next((name or "" for nr, k, name in vereint if nr >= verlauf_id and k == konto), None)


def _vereinen(c, ohne, mit) -> str:
    """Das Bankkonto ohne Nummer ist das mit Nummer: Buchungen, Regeln, Name und Depot gehen über, soweit dort nichts steht. Gibt den
    Namen des weggefallenen."""
    alt, neu = (c.execute("SELECT * FROM bankkonto WHERE id = ?", (i,)).fetchone() for i in (ohne, mit))
    c.execute("DELETE FROM kontobewegung WHERE konto = ? AND schluessel LIKE 'hand:%'", (ohne,))      # der Haken legt sie neu an
    c.execute("UPDATE kontobuchung SET konto = ? WHERE konto = ?", (mit, ohne))
    c.execute("UPDATE kontoregel SET konto = ? WHERE konto = ?", (mit, ohne))
    c.execute("DELETE FROM bankkonto WHERE id = ?", (ohne,))
    if neu["name"] is None:
        c.execute("UPDATE bankkonto SET name = ? WHERE id = ?", (alt["name"], mit))
    zu = db.einstellung(c, "verrechnungskonten", {}) or {}
    depot = zu.pop(alt["nummer"], None)
    if neu["nummer"] not in zu and depot:
        zu[neu["nummer"]] = depot
    depots._setze_einstellung(c, "verrechnungskonten", zu)
    return alt["name"] or depots.maskiert(alt["nummer"])


# --- Ausgabe ---

def _api_werte(name, w):
    """name: Bankkonto (Id) -> sein Name zur Zeit des Eintrags."""
    aus = {}
    for k, x in w.items():
        if k == "betrag_kw":
            aus["betrag"] = x / 100
        elif k == "konto":
            aus["bankkonto_name"] = name(x)
        elif k not in ("dieselbe", "andere", "konto_name"):
            aus[k] = bool(x) if k == "aktiv" else x
    return aus


def viele_als_api(c, ids) -> list[dict]:
    """Die Buchungen in der Reihenfolge von ids, je mit Bankkonto, Bestätigung, offener Frage und Verlauf (der älteste Eintrag zuerst).
    Eine feste Zahl von Abfragen, gleich wie viele es sind."""
    platz = lambda n: ",".join("?" * n)        # noqa: E731
    alle = {k["id"]: k for k in c.execute(f"{SQL} WHERE k.id IN ({platz(len(ids))})", ids)}
    zeilen = [k["bewegung_id"] for k in alle.values() if k["bewegung_id"]]
    auszug = {z["id"]: z for z in c.execute(f"SELECT id, buchungstag, betrag_kw FROM kontobewegung WHERE id IN ({platz(len(zeilen))})", zeilen)}
    eigene = dict(c.execute(f"SELECT schluessel, id FROM kontobewegung WHERE schluessel IN ({platz(len(ids))})", [f"hand:{i}" for i in ids]).fetchall())
    fragen = dict(c.execute("""SELECT json_extract(daten, '$.kontobuchung'), id FROM pruefpunkt WHERE unterart = ? AND status = 'offen'
                               ORDER BY id DESC""", (FRAGE,)).fetchall())
    verlauf = {i: [] for i in ids}
    for v in c.execute(f"""SELECT v.*, w.id zurueck FROM kontobuchung_verlauf v LEFT JOIN kontobuchung_verlauf w ON w.nimmt_zurueck = v.id
                           WHERE v.kontobuchung_id IN ({platz(len(ids))}) ORDER BY v.id""", ids):
        verlauf[v["kontobuchung_id"]].append(v)
    namen = {i: name or depots.maskiert(n) for i, n, name in c.execute("SELECT id, nummer, name FROM bankkonto")}
    vereint = _vereinte(c)

    def eintrag(v):
        def name(konto):
            damals = _damals(vereint, v["id"], konto)
            return namen.get(konto) if damals is None else damals
        return {"id": v["id"], "ereignis": v["ereignis"], "alt": _api_werte(name, json.loads(v["wert_alt"])),
                "neu": _api_werte(name, json.loads(v["wert_neu"])), "grund": v["grund"], "nimmt_zurueck": v["nimmt_zurueck"],
                "zurueckgenommen_durch": v["zurueck"], "erstellt": v["erstellt"] + "Z"}
    aus = []
    for i in ids:
        k = alle[i]
        z = auszug.get(k["bewegung_id"])
        aus.append({
            "id": i, "art": k["art"], "bankkonto": bewegungen.kennung(k["konto"]), "konto_name": namen[k["konto"]],
            "waehrung": k["waehrung"], "datum": k["datum"], "betrag": k["betrag_kw"] / 100, "notiz": k["notiz"], "quelle": k["quelle"],
            "stapel_id": k["stapel_id"], "aktiv": bool(k["aktiv"]), "erstellt": k["erstellt"] + "Z", "bewegung": eigene.get(f"hand:{i}"),
            "frage": fragen.get(i),
            "bestaetigt": z and {"bewegung": z["id"], "buchungstag": z["buchungstag"], "betrag": z["betrag_kw"] / 100},
            "verlauf": [eintrag(v) for v in verlauf[i]]})
    return aus


def als_api(c, i) -> dict:
    zeile(c, i)                                                          # NichtGefunden
    return viele_als_api(c, [i])[0]

"""Kontobewegungen aus den schon eingelesenen Kontoauszügen nachtragen, im Hintergrund und ohne neues Hochladen.

Angestoßen von der Neuprüfung (Regelfassung 20, einmal je Konto) oder vom Wiedereinblenden eines Bankkontos mit vielen
Auszügen: die Einstellung `kontobewegungen_lauf` (Betriebswert, nicht im Gesamtexport) steht dann auf `laeuft`. Der Zeitplan ruft
`lauf` nach der Neuprüfung. Erfasst werden ALLE Kontoauszüge (auch die heute „ignorierten“ und die von Konten ohne Depot):
zuerst die Verrechnungskonten, je Konto die neuesten Auszüge zuerst. Vorher eine Sicherung wie bei der Neuprüfung (einmal je
Lauf, nicht nach einem Neustart). Abschnitte je eigener Transaktion unter der Schreibsperre, Größe nach Dauer (rund
`annahme.ZIEL_S`), dazwischen `annahme.PAUSE_S` und Vorrang für Leser desselben Kontos (`vorrang.warten`, ohne Sperre).

Fertig ist ein Auszug, wenn `kontoauszug` ihn kennt und er erfasst ist (oder nicht sicher gelesen bzw. sein Konto ausgeblendet
ist); der Lauf merkt sich sonst nichts außer dem Fortschritt und setzt nach einem Neustart einfach fort. Ein neuer Upload
während des Laufs wird beim Einlesen erfasst; der Lauf überspringt ihn dann. Am Ende sieht der Lauf noch einmal nach: was
inzwischen dazukam (z. B. ein wieder eingeblendetes Bankkonto), nimmt er mit. Ein Auszug, dessen Erfassen scheitert (hier oder
beim Einlesen), wird gezählt (`fehler`), hält die übrigen nicht auf und steht mit der Zahl der Versuche in der Einstellung
`kontobewegungen_gescheitert`; höchstens VERSUCHE Läufe versuchen ihn, danach erst wieder ein neu angestoßener. Log: nur Anzahlen und Fehlerklassen.

Zweiter Schritt `nachlesen` (Regelfassung 21, auch nach dem Wiedereinblenden): der heutige Leser liest auch Text und Gegenpartei
privater Zeilen, die Dateien der schon eingelesenen Auszüge werden dafür einmal neu gelesen. Übernommen werden NUR diese beiden
Felder in eine Kopie des bisherigen Extrakts; alles andere bleibt wörtlich, es wird nichts neu entschieden: keine Frage, Buchung oder
Bestätigung ändert sich. Fertig ist ein Auszug, wenn sein jüngster Extrakt die heutige Leserversion trägt. Jeder gelesene
Auszug wird sofort gespeichert (kleine Transaktion ohne Datenstand und Nachbewertung, die kommen einmal am Ende): nach einem Abbruch
wird keiner zweimal gelesen. Eine Datei, die sich nicht lesen lässt, wird höchstens VERSUCHE Mal versucht
(`kontobewegungen_lesefehler`), der bisherige Stand bleibt. Eine Datei, die gar nicht da ist (Gesamtexport eingespielt, das ZIP der
Belege kommt später; ältere Sicherung zurückgespielt), kostet keinen Versuch: sie wird vermerkt und gelesen, sobald sie da ist."""
import contextlib
import json
import logging
import re
import time
from pathlib import Path

from lotwise import db, vorrang
from lotwise.einlesen import annahme, depots

log = logging.getLogger("lotwise.einlesen")
STAND = "kontobewegungen_lauf"
GESCHEITERT = "kontobewegungen_gescheitert"      # {Dokument: Versuche des Nachtragslaufs}
LESEN = "kontobewegungen_nachlesen"              # Fortschritt des zweiten Schritts, Form wie STAND
LESEFEHLER = "kontobewegungen_lesefehler"        # {Dokument: Versuche oder FEHLT}
FEHLT = -1                                       # die Datei ist nicht da
VERSUCHE = 3
BEHALTEN = 2
ERSTER_ABSCHNITT = 5


def vormerken(c, gesichert=False):
    """In einer laufenden Transaktion: einen Lauf anstoßen (der Zeitplan führt ihn aus). Läuft schon einer, sieht er am Ende
    selbst nach. gesichert: ohne eigene Sicherung (ein einzelner Auszug)."""
    alt = db.einstellung(c, STAND, None) or {}
    if not gesichert and (g := _gescheitert(c)):
        annahme._einstellung(c, GESCHEITERT, {d: 0 for d in g})      # neu angestoßen: alle noch einmal
    if not alt.get("laeuft"):
        doks, gesamt = kandidaten(c)
        annahme._einstellung(c, STAND, {"schritt": "erfassen", "fertig": gesamt - len(doks), "gesamt": gesamt, "fehler": 0,
                                        "laeuft": True, "gesichert": gesichert})


def _gescheitert(con) -> dict:
    return db.einstellung(con, GESCHEITERT, None) or {}


def gescheiterte(con) -> list[int]:
    return [int(d) for d in _gescheitert(con)]


def _merke(c, dok, versuche):
    """Zahl der Versuche eines gescheiterten Auszugs merken; None = erfasst."""
    g = _gescheitert(c)
    if versuche is None and str(dok) not in g:
        return
    g.pop(str(dok), None)
    if versuche is not None:
        g[str(dok)] = versuche
    if g:
        annahme._einstellung(c, GESCHEITERT, g)
    else:
        c.execute("DELETE FROM einstellung WHERE schluessel = ?", (GESCHEITERT,))


def gescheitert(c, dok):
    """Das Erfassen beim Einlesen ist gescheitert: der nächste Lauf nimmt den Auszug wieder auf."""
    _merke(c, dok, 0)
    vormerken(c, gesichert=True)


def anstossen(con):
    db.schreibe(con, vormerken)


def faellig(con) -> bool:
    return bool((db.einstellung(con, STAND, None) or {}).get("laeuft"))


def status(con) -> dict | None:
    """Für GET /api/status: {"schritt", "fertig", "gesamt", "fehler", "laeuft"} während eines Laufs (oder nach einem Lauf mit
    Fehlern), sonst None. Erst zählt das Erfassen, danach das Nachlesen."""
    a, b = db.einstellung(con, STAND, None) or {}, db.einstellung(con, LESEN, None) or {}
    s = next((x for x in (a, b) if x.get("laeuft")), a or b)
    if not s:
        return None
    return {k: s.get(k, 0) for k in ("schritt", "fertig", "gesamt", "fehler", "laeuft")}


def kandidaten(con) -> tuple[list[int], int]:
    """(Auszüge, die noch zu erfassen sind, in Lauf-Reihenfolge; Zahl aller Auszüge). Ohne Fassungen, ohne Auszüge ohne
    gelesene Kontonummer oder Währung (die werden keinem Bankkonto zugeschlagen) und ohne Auszüge mit offener Fassungsfrage (die
    liefern erst nach der Antwort etwas). Je Konto (Nummer und Währung) die neuesten zuerst."""
    from lotwise.einlesen import bewegungen
    verrechnung = {k for k, d in (db.einstellung(con, "verrechnungskonten", {}) or {}).items() if d}
    alle, offen, gescheitert_ = 0, [], _gescheitert(con)
    for dok, konto, waehrung, bis, bekannt, sicher, erfasst, umfang in con.execute(
            """SELECT d.id, json_extract(x.daten, '$.auszug.konto'), json_extract(x.daten, '$.auszug.waehrung'),
                      json_extract(x.daten, '$.auszug.bis'),
                      k.dokument_id IS NOT NULL, k.sicher, k.erfasst, b.umfang
               FROM dokument d JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
               LEFT JOIN kontoauszug k ON k.dokument_id = d.id LEFT JOIN bankkonto b ON b.id = k.konto
               WHERE d.belegart = 'kontoauszug' AND d.fassung_von IS NULL
               AND NOT EXISTS (SELECT 1 FROM pruefpunkt p WHERE p.dokument_id = d.id AND p.status = 'offen'
                               AND p.art = 'doppelt_verdacht' AND p.unterart = 'fassung')""").fetchall():
        nummer = depots.nummer(konto)
        if nummer is None or bewegungen.waehrung_von({"auszug": {"waehrung": waehrung}}) is None:
            continue
        alle += 1
        versuche = gescheitert_.get(str(dok))
        if versuche is not None and versuche >= VERSUCHE:
            continue
        if versuche is None and bekannt and (erfasst or not sicher or umfang == "aus"):
            continue
        offen.append((nummer not in verrechnung, nummer, waehrung, _absteigend(bis), dok))
    return [x[-1] for x in sorted(offen)], alle


def _absteigend(tag):
    """Sortierschlüssel: neueste zuerst (Tag als Zahl, verneint)."""
    return -int((tag or "0000-00-00").replace("-", ""))


def _offen(c, dok) -> bool:
    if str(dok) in _gescheitert(c):
        return True
    r = c.execute("""SELECT k.sicher, k.erfasst, b.umfang FROM kontoauszug k JOIN bankkonto b ON b.id = k.konto
                     WHERE k.dokument_id = ?""", (dok,)).fetchone()
    return r is None or (r[0] and not r[1] and r[2] == "alle")


def sichern(con):
    """Sicherung vor dem Nachtragen und vor dem Nachlesen."""
    db.sicherungskopie(con, "vor-kontobewegungen", BEHALTEN)


def _abschnitt(con, teil, stand, versucht=None):
    """Ein Abschnitt in einer Transaktion: erfassen je Auszug in einem eigenen SAVEPOINT (ein Fehler kostet nur diesen
    Auszug), Fortschritt im selben Schreibvorgang (kein zusätzlicher Datenstand). versucht (nur beim letzten Abschnitt): alle
    Auszüge dieses Laufs; gibt die inzwischen dazugekommenen, die der Lauf noch erfasst."""
    from lotwise.einlesen import bewegungen
    neu = []

    def fn(c):
        for dok in teil:
            if not _offen(c, dok):
                stand["fertig"] += 1              # inzwischen beim Einlesen erfasst
                continue
            c.execute("SAVEPOINT nachtragen")
            try:
                bewegungen.erfassen(c, dok)
            except Exception as e:
                c.execute("ROLLBACK TO nachtragen")
                stand["fehler"] += 1
                _merke(c, dok, _gescheitert(c).get(str(dok), 0) + 1)
                log.error("kontobewegungen nachtragen klasse=%s", type(e).__name__)
            else:
                stand["fertig"] += 1
                _merke(c, dok, None)
            c.execute("RELEASE nachtragen")
        if versucht is not None:
            offen, stand["gesamt"] = kandidaten(c)
            neu[:] = [d for d in offen if d not in versucht]
            stand["fertig"] = stand["gesamt"] - len(neu) - stand["fehler"]
            stand["laeuft"] = bool(neu) or any(v < VERSUCHE for v in _gescheitert(c).values())   # gescheiterte im nächsten Lauf
        if stand["laeuft"] or stand["fehler"]:
            annahme._einstellung(c, STAND, stand)  # zu Ende mit Fehlern: der Status nennt sie bis zum nächsten Lauf
        else:
            c.execute("DELETE FROM einstellung WHERE schluessel = ?", (STAND,))
    vorher = dict(stand)
    try:
        db.schreibe(con, fn)
    except BaseException:
        stand.update(vorher)
        raise
    return neu


def lauf(con, sperre=None, konto=None) -> dict | None:
    """Nachtragen, wenn angestoßen; gibt {"fertig", "gesamt", "fehler"} oder None. sperre(): Schreibsperre des Kontos je
    Abschnitt. konto: Lese-Anfragen dieses Kontos haben zwischen den Abschnitten Vorrang (nur im Hintergrund)."""
    if not faellig(con):
        return None
    sperre = sperre or contextlib.nullcontext
    start = time.monotonic()
    alt = db.einstellung(con, STAND, None) or {}
    doks, gesamt = kandidaten(con)
    stand = {"schritt": "erfassen", "fertig": gesamt - len(doks), "gesamt": gesamt, "fehler": 0, "laeuft": True,
             "gesichert": bool(alt.get("gesichert"))}
    if doks and not stand["gesichert"]:
        sichern(con)
        stand["gesichert"] = True
        with sperre():
            db.schreibe(con, lambda c: annahme._einstellung(c, STAND, stand))
    versucht, groesse, budget = set(), ERSTER_ABSCHNITT, vorrang.GESAMT_S
    while True:
        if konto is not None:                     # Leser desselben Kontos zuerst; hier ohne Sperre und Transaktion
            budget -= vorrang.warten(konto, budget)
        teil, doks = doks[:groesse], doks[groesse:]
        versucht.update(teil)
        a = time.monotonic()
        with sperre():
            if doks:
                _abschnitt(con, teil, stand)
            else:
                doks = _abschnitt(con, teil, stand, versucht)
        dauer = time.monotonic() - a
        if not doks:
            break
        groesse = max(1, min(200, int(len(teil) * annahme.ZIEL_S / max(dauer, 0.01))))
        time.sleep(annahme.PAUSE_S)
    log.info("kontobewegungen nachtragen auszuege=%d fertig=%d fehler=%d dauer_ms=%d", len(versucht), stand["fertig"], stand["fehler"],
             (time.monotonic() - start) * 1000)
    return {"fertig": stand["fertig"], "gesamt": stand["gesamt"], "fehler": stand["fehler"]}


# --- Nachlesen: Texte privater Zeilen aus den vorhandenen Dateien ---

def _version(v):
    """Leserversion als Zahlen; eine unbekannte Form gilt als älter."""
    return tuple(map(int, v.split("."))) if re.fullmatch(r"\d+(\.\d+)*", v or "") else ()


def zu_lesen(con) -> tuple[list[int], int, int]:
    """(Auszüge mit älterer Leserversion in Lauf-Reihenfolge, Zahl aller Auszüge, Zahl der aufgegebenen). Ohne Fassungen und ohne
    die ausgeblendeter Bankkonten; schon einmal gescheiterte zuletzt."""
    from lotwise.einlesen import bewegungen
    from lotwise.lesen import leser_kontoauszug
    verrechnung = {k for k, d in (db.einstellung(con, "verrechnungskonten", {}) or {}).items() if d}
    umfang = {}
    for nummer, waehrung, u in con.execute("SELECT nummer, waehrung, umfang FROM bankkonto"):
        umfang.setdefault(nummer, {})[waehrung] = u
    fehler, heute = db.einstellung(con, LESEFEHLER, None) or {}, _version(leser_kontoauszug.VERSION)
    offen, alle, aufgegeben = [], 0, 0
    for dok, version, konto, waehrung, bis in con.execute(
            """SELECT d.id, x.parser_version, json_extract(x.daten, '$.auszug.konto'), json_extract(x.daten, '$.auszug.waehrung'),
                      json_extract(x.daten, '$.auszug.bis')
               FROM dokument d JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
               WHERE d.belegart = 'kontoauszug' AND d.fassung_von IS NULL""").fetchall():
        nummer, waehrung = depots.nummer(konto), bewegungen.waehrung_von({"auszug": {"waehrung": waehrung}})
        hier = umfang.get(nummer, {})
        if hier.get(waehrung) == "aus" or (waehrung is None and hier and set(hier.values()) == {"aus"}):
            continue
        alle += 1
        if _version(version) >= heute:
            continue
        versuche = fehler.get(str(dok), 0)
        if versuche >= VERSUCHE or versuche == FEHLT:
            aufgegeben += 1
        else:
            offen.append((versuche, nummer not in verrechnung, nummer or "", waehrung or "", _absteigend(bis), dok))
    return [x[-1] for x in sorted(offen)], alle, aufgegeben


def nachlesen_vormerken(c, neu=False):
    """In einer laufenden Transaktion: das Nachlesen anstoßen, wenn es etwas zu lesen gibt. neu: auch aufgegebene noch einmal."""
    if neu:
        c.execute("DELETE FROM einstellung WHERE schluessel = ?", (LESEFEHLER,))
    doks, alle, aufgegeben = zu_lesen(c)
    if doks and not (db.einstellung(c, LESEN, None) or {}).get("laeuft"):
        annahme._einstellung(c, LESEN, {"schritt": "nachlesen", "fertig": alle - len(doks) - aufgegeben, "gesamt": alle,
                                        "fehler": aufgegeben, "laeuft": True, "gesichert": False})


def _wieder_da(c, ordner):
    """Vermerkte Dateien, die inzwischen da sind, wieder zum Lesen anmelden."""
    fehler = db.einstellung(c, LESEFEHLER, None) or {}
    fehlend = [d for d, v in fehler.items() if v == FEHLT]
    da = [d for d, pfad in c.execute("SELECT id, pfad FROM dokument WHERE id IN (SELECT value FROM json_each(?))", (json.dumps([int(d) for d in fehlend]),))
          if (Path(ordner) / pfad).is_file()] if fehlend else []
    if da:
        annahme._einstellung(c, LESEFEHLER, {d: v for d, v in fehler.items() if int(d) not in da})
        nachlesen_vormerken(c)


def _still(con, fn):
    """Eine kleine Transaktion ohne neuen Datenstand und ohne Nachbewertung (beides kommt am Ende des Nachlesens)."""
    con.execute("BEGIN IMMEDIATE")
    try:
        aus = fn(con)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return aus


def mit_texten(alt, neu) -> tuple[dict, int]:
    """(bisheriger Extrakt mit Leserversion, Texten und Gegenparteien des neuen, Zahl der privaten Zeilen ohne Gegenstück). Nur private
    Zeilen, die an derselben Stelle mit gleichem Tag, gleicher Valuta und gleichem Betrag stehen."""
    from lotwise.lesen.leser_kontoauszug import PRIVAT
    gleich = lambda u: tuple(u.get(k) for k in ("position", "buchungstag", "valuta", "betrag"))       # noqa: E731
    gelesen, zeilen, ohne = {gleich(u): u for u in neu.get("konto_umsaetze") or []}, [], 0
    for u in alt.get("konto_umsaetze") or []:
        if u.get("kategorie") in PRIVAT:
            if n := gelesen.get(gleich(u)):
                u = {**u, "text": n.get("text"), "gegenpartei": n.get("gegenpartei")}
            else:
                ohne += 1
        zeilen.append(u)
    return {**alt, "leser_version": neu["leser_version"], "konto_umsaetze": zeilen}, ohne


def _gelesen(con, dok, ordner, lesen):
    """Extrakt der Datei durch den heutigen Leser, FEHLT (keine Datei) oder None (nicht lesbar, kein Kontoauszug mehr)."""
    from lotwise.lesen import leser_kontoauszug
    try:
        datei = Path(ordner) / con.execute("SELECT pfad FROM dokument WHERE id = ?", (dok,)).fetchone()[0]
        if not datei.is_file():
            return FEHLT
        e = annahme.extrakt_aus(lesen(datei.read_bytes()))
    except Exception as x:                    # im Log nur die Klasse, nie Pfad oder Inhalt
        log.error("kontobewegungen nachlesen klasse=%s", type(x).__name__)
        return None
    return e if e and e.get("leser_version") == leser_kontoauszug.VERSION and e.get("auszug") else None


def _uebernehmen(c, dok, e, stand) -> int:
    """Einen gelesenen Auszug speichern (oder den Fehlversuch zählen); Zahl der privaten Zeilen ohne Gegenstück."""
    from lotwise.einlesen import bewegungen
    from lotwise.einlesen.buchen_aus_extrakt import jungster_extrakt
    ohne, fehler = 0, db.einstellung(c, LESEFEHLER, None) or {}
    versuche = fehler.pop(str(dok), 0)
    _, alt = jungster_extrakt(c, dok)
    if alt is None:                           # inzwischen gelöscht
        return 0
    if fehlt := e == FEHLT:
        e = None
    if e is not None:
        neu, ohne = mit_texten(alt, e)
        c.execute("SAVEPOINT nachlesen")
        try:
            c.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?,?,?,?)",
                      (dok, neu.get("leser") or "unbekannt", neu["leser_version"], json.dumps(neu, ensure_ascii=False)))
            bewegungen.erfassen(c, dok)
        except Exception as x:
            c.execute("ROLLBACK TO nachlesen")
            log.error("kontobewegungen nachlesen klasse=%s", type(x).__name__)
            e = None
        c.execute("RELEASE nachlesen")
    if e is None:
        fehler[str(dok)] = FEHLT if fehlt else versuche + 1
    else:
        stand["fertig"] += 1
    stand["fehler"] = len(fehler)
    if fehler:
        annahme._einstellung(c, LESEFEHLER, fehler)
    else:
        c.execute("DELETE FROM einstellung WHERE schluessel = ?", (LESEFEHLER,))
    annahme._einstellung(c, LESEN, stand)
    return ohne


def nachlesen(con, ordner, *, sperre=None, konto=None, lesen=None, budget=None) -> dict | None:
    """Angestoßenes Nachlesen; gibt {"fertig", "gesamt", "fehler"} oder None. Lesen im Kindprozess ohne Sperre, Übernehmen je Auszug
    unter `sperre()`. konto: Lese-Anfragen dieses Kontos haben zwischen zwei Auszügen Vorrang. budget: nach so vielen Sekunden
    (mindestens ein Auszug) aufhören, der nächste Aufruf setzt fort."""
    sperre = sperre or contextlib.nullcontext
    if FEHLT in (db.einstellung(con, LESEFEHLER, None) or {}).values():
        with sperre():
            _still(con, lambda c: _wieder_da(c, ordner))
    if not (db.einstellung(con, LESEN, None) or {}).get("laeuft"):
        return None
    lesen, start = lesen or annahme._lesen_im_kind, time.monotonic()
    doks, alle, aufgegeben = zu_lesen(con)
    stand = {"schritt": "nachlesen", "fertig": alle - len(doks) - aufgegeben, "gesamt": alle, "fehler": aufgegeben, "laeuft": True,
             "gesichert": bool(db.einstellung(con, LESEN).get("gesichert"))}
    if doks and not stand["gesichert"]:
        sichern(con)
        stand["gesichert"] = True
        with sperre():
            _still(con, lambda c: annahme._einstellung(c, LESEN, stand))
    n = ohne = 0
    vorrang_s = vorrang.GESAMT_S
    for dok in doks:
        if n and budget is not None and time.monotonic() - start >= budget:
            break
        if konto is not None:
            vorrang_s -= vorrang.warten(konto, vorrang_s)
        if con.execute("""SELECT 1 FROM kontoauszug k JOIN bankkonto b ON b.id = k.konto WHERE k.dokument_id = ? AND b.umfang = 'aus'""",
                       (dok,)).fetchone():
            continue                          # inzwischen ausgeblendet: nicht lesen
        e = _gelesen(con, dok, ordner, lesen)
        with sperre():
            ohne += _still(con, lambda c: _uebernehmen(c, dok, e, stand))
        n += 1

    def ende(c):
        doks, stand["gesamt"], stand["fehler"] = zu_lesen(c)
        if doks:                              # Budget aufgebraucht, gescheiterte oder inzwischen eingeblendete: nächster Aufruf
            return
        stand.update(laeuft=False, fertig=stand["gesamt"] - stand["fehler"])
        if stand["fehler"]:
            annahme._einstellung(c, LESEN, stand)
        else:
            c.execute("DELETE FROM einstellung WHERE schluessel = ?", (LESEN,))
    if not zu_lesen(con)[0]:
        with sperre():                        # ein Schreibvorgang mit Datenstand und Nachbewertung für den ganzen Lauf
            db.schreibe(con, ende)
    log.info("kontobewegungen nachlesen auszuege=%d fertig=%d gesamt=%d fehler=%d zeilen_ohne_text=%d dauer_ms=%d", n, stand["fertig"],
             stand["gesamt"], stand["fehler"], ohne, (time.monotonic() - start) * 1000)
    return {"fertig": stand["fertig"], "gesamt": stand["gesamt"], "fehler": stand["fehler"]}

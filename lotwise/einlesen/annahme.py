"""Dateien annehmen, ablegen, lesen und verbuchen.

Ablauf: `vorlesen` prüft und liest jede Datei im Kindprozess, ohne die Datenbank (läuft ohne Schreibsperre). `uebernehmen`
nimmt die gelesenen Dateien in der Reihenfolge ihrer Ereignisse, jede Datei in einer eigenen Transaktion (ganz oder gar
nicht): Ebene 1 (SHA-256) entscheidet erst hier, so ergibt dieselbe Datei in zwei gleichzeitigen Anfragen ein Dokument.
Am Ende laufen die wartenden Belege erneut (Überverkauf erst am Ende des Uploads, Storno nach dem Original).
Logs: nie Dateinamen, Beträge, Kennungen."""
import collections
import contextlib
import hashlib
import json
import logging
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from lotwise import db, plaetze, vorrang
from lotwise.einlesen import buchen_aus_extrakt as bx, pruefliste, schluessel, selbst_zuordnen
from lotwise.kern import buchen
from lotwise.lesen import kind

log = logging.getLogger("lotwise.einlesen")
MAX_BYTES = 20 * 2**20
KOPF_BEREICH = 1024
ERGEBNISSE = ("neu_gebucht", "verknuepft", "bestaetigt", "schon_vorhanden", "weitere_fassung", "pruefliste", "ohne_buchungsinhalt",
              "abgewiesen")
FELDER = {"neu_gebucht": ("buchungen",), "verknuepft": ("buchungen", "aenderungen", "abgeloeste_korrekturen"),
          "bestaetigt": ("buchungen",), "weitere_fassung": ("fassung_von", "buchungen"), "pruefliste": ("pruefpunkte",),
          "ohne_buchungsinhalt": ("belegart",)}


@dataclass
class Vorlage:
    nr: int
    datei: str
    daten: object = None            # bytes oder holen() -> bytes
    sha: str | None = None
    gelesen: dict | None = None
    abgewiesen: str | None = None
    geaendert: bool = False         # holen() warf Geaendert: nichts gelesen, nichts gespeichert


class Geaendert(Exception):
    """Die Datei ist nicht mehr die, die geprüft wurde, oder gerade nicht lesbar (nur im Eingangsordner möglich): später noch einmal."""


def dateiname(name) -> str:
    """Nur der letzte Teil, ohne Steuerzeichen, höchstens 200 Zeichen; nur Text, nie ein Pfad."""
    n = re.split(r"[\\/]", str(name or ""))[-1]
    n = n.encode("utf-8", "replace").decode("utf-8")                      # einzelne Surrogate aus kaputten Namen
    n = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", "", n).strip()   # Steuer- und Richtungszeichen
    return n[:200].strip() or "beleg.pdf"


def _lesen_im_kind(daten):
    return kind.im_kind("lesen", daten)


def vorlesen(dateien, lesen=None, bekannt=frozenset()) -> list[Vorlage]:
    """dateien: [(name, bytes oder holen)]; holen() liefert die Bytes, sie werden dann nicht behalten (Upload, ZIP der Belege). Liest jede
    neue Datei einmal (auch doppelt im selben Upload nur einmal). Ist der Aufrufer weg (plaetze.fuer), endet es vor der nächsten Datei."""
    aus, gelesen = [], {}
    for nr, (name, inhalt) in enumerate(dateien):
        if plaetze.abgebrochen():
            raise plaetze.Abgebrochen
        v = Vorlage(nr, dateiname(name))
        aus.append(v)
        try:
            kopf, laenge, sha = _ansehen(inhalt)      # wer auf seinen Platz wartet, hält die Datei nicht im Speicher
            if b"%PDF-" not in kopf:
                v.abgewiesen = "kein PDF"
            elif laenge > MAX_BYTES:
                v.abgewiesen = "zu groß"
            else:
                v.daten, v.sha = inhalt, sha
                if sha not in bekannt:
                    if sha not in gelesen:
                        gelesen[sha] = lesen(_bytes(inhalt)) if lesen else _lesen_im_kind(inhalt)
                    v.gelesen = gelesen[sha]
                    if v.gelesen.get("zustand") == "abgewiesen":
                        v.abgewiesen, v.daten = v.gelesen.get("grund") or "nicht lesbar", None
        except Geaendert:
            v.geaendert, v.daten = True, None
    return aus


def _ansehen(inhalt):
    """(Anfang, Länge, SHA-256) einer Datei, ohne sie zu behalten."""
    with plaetze.eine_datei:
        daten = _bytes(inhalt)
        return daten[:KOPF_BEREICH], len(daten), hashlib.sha256(daten).hexdigest()


def _bytes(inhalt) -> bytes:
    return inhalt() if callable(inhalt) else inhalt


def bekannt(con, dateien) -> set:
    shas = []
    for _, d in dateien:
        with contextlib.suppress(Geaendert):
            shas.append(_ansehen(d)[2])
    return bekannte(con, shas)


def bekannte(con, shas) -> set:
    return {r[0] for r in con.execute(f"SELECT sha256 FROM dokument WHERE sha256 IN ({','.join('?' * len(shas))})", shas)} if shas else set()


def extrakt_aus(g):
    return g.get("extrakt")


def _ablegen(ordner, sha, daten):
    """Ablage unter <sha[0:2]>/<sha>.pdf; schreibt über eine Zwischendatei. Gibt den relativen Pfad und ob sie neu ist."""
    rel = f"{sha[:2]}/{sha}.pdf"
    ziel = Path(ordner) / rel
    if ziel.exists():
        return rel, False
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_suffix(f".{os.getpid()}.{time.monotonic_ns()}.tmp")
    try:
        tmp.write_bytes(daten)
        os.replace(tmp, ziel)
    except BaseException:                  # voller Datenträger: Das Bruchstück belegte sonst für immer Platz, bei jedem Versuch ein neues
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    return rel, True


def ablegen(ordner, v: Vorlage):
    """Die Datei der Vorlage holen und ablegen, wie _ablegen; Geaendert, wenn es nicht mehr die geprüfte ist."""
    with plaetze.eine_datei:
        daten = _bytes(v.daten)
        if hashlib.sha256(daten).hexdigest() != v.sha:
            raise Geaendert
        return _ablegen(ordner, v.sha, daten)


def _zeile(v: Vorlage, r: dict) -> dict:
    aus = {"datei": v.datei, "ergebnis": r["ergebnis"]}
    if "dokument_id" in r:
        aus["dokument_id"] = r["dokument_id"]
    for f in FELDER.get(r["ergebnis"], ()):
        aus[f] = r.get(f)
    if r.get("ausser_kraft"):          # nur dazugelegt oder schon da, aber (teils) ohne Wirkung: das muss die Antwort sagen
        aus["ausser_kraft"] = r["ausser_kraft"]
    if r["ergebnis"] == "abgewiesen":
        aus["grund"] = r["grund"]
    return aus


def _eine(con, v: Vorlage, ordner, quelle, trocken):
    if v.abgewiesen:
        return {"ergebnis": "abgewiesen", "grund": v.abgewiesen}
    if v.geaendert:
        return {"ergebnis": "offen"}
    r = con.execute("SELECT id FROM dokument WHERE sha256 = ?", (v.sha,)).fetchone()
    if r:
        return {"ergebnis": "schon_vorhanden", "dokument_id": r[0], "ausser_kraft": bx.unwirksam(con, bx.wurzel(con, r[0]))[0]}
    if v.gelesen is None:                  # war beim Lesen schon vorhanden und ist seitdem gelöscht: Ungeprüftes wird nie gespeichert
        return {"ergebnis": "abgewiesen", "grund": "nicht prüfbar"}
    g = v.gelesen
    e = extrakt_aus(g)
    try:
        pfad, neu = (f"{v.sha[:2]}/{v.sha}.pdf", False) if trocken else ablegen(ordner, v)
    except Geaendert:
        return {"ergebnis": "offen"}

    def fn(c):
        if c.execute("SELECT 1 FROM dokument WHERE sha256 = ?", (v.sha,)).fetchone():   # gleichzeitig angekommen
            return {"ergebnis": "schon_vorhanden", "dokument_id": c.execute("SELECT id FROM dokument WHERE sha256 = ?", (v.sha,)).fetchone()[0]}
        fehler = g.get("zustand") != "gelesen"
        dok = c.execute("""INSERT INTO dokument(sha256, dateiname, pfad, quelle, belegart, belegdatum, technik, zustand, grund)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (v.sha, v.datei, pfad, quelle, g.get("belegart"), buchen.tag_oder_leer((e or {}).get("belegdatum")), g.get("technik"),
                         "fehler" if fehler else "gelesen", (g.get("grund") or "unbekannt") if fehler else None)).lastrowid
        if e is not None:
            c.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?,?,?,?)",
                      (dok, e.get("leser") or "unbekannt", e.get("leser_version") or "?",
                       json.dumps({**e, "seiten": g.get("seiten"), "rechtecke": g.get("rechtecke") or {}}, ensure_ascii=False)))
        return {**bx.verarbeiten(c, dok), "dokument_id": dok}
    try:
        return db.schreibe(con, fn)
    except Exception as x:
        if getattr(x, "durchreichen", False):       # abgelehnt vom KI-Zugang, kein Fehler dieser Datei
            if neu:
                (Path(ordner) / pfad).unlink(missing_ok=True)
            raise
        # Ein Fehler beim Entscheiden hält die übrigen Dateien nie auf. Die Datei bleibt als `fehler`
        # mit Prüfpunkt gespeichert (neu lesen möglich); geht auch das nicht, ist sie ganz weg.
        log.error("einlesen datei_fehler klasse=%s", type(x).__name__)
        try:
            return db.schreibe(con, lambda c: _als_fehler(c, v, pfad, quelle, g, e))
        except BaseException:
            if neu:
                (Path(ordner) / pfad).unlink(missing_ok=True)
            raise
    except BaseException:
        if neu:
            (Path(ordner) / pfad).unlink(missing_ok=True)
        raise


def _als_fehler(c, v, pfad, quelle, g, e):
    r = c.execute("SELECT id FROM dokument WHERE sha256 = ?", (v.sha,)).fetchone()
    if r:
        return {"ergebnis": "schon_vorhanden", "dokument_id": r[0]}
    dok = c.execute("""INSERT INTO dokument(sha256, dateiname, pfad, quelle, belegart, technik, zustand, grund)
                       VALUES (?,?,?,?,?,?, 'fehler', 'interner Fehler')""",
                    (v.sha, v.datei, pfad, quelle, g.get("belegart"), g.get("technik"))).lastrowid
    if e is not None:
        c.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?,?,?,?)",
                  (dok, e.get("leser") or "unbekannt", e.get("leser_version") or "?",
                   json.dumps({**e, "seiten": g.get("seiten"), "rechtecke": g.get("rechtecke") or {}}, ensure_ascii=False)))
    return {**_fehler_vermerken(c, dok), "dokument_id": dok}


INTERN = "interner Fehler"


def _fehler_vermerken(c, dok) -> dict:
    """Den Beleg für sich als fehlerhaft kennzeichnen, sichtbar in der Prüfliste."""
    c.execute("UPDATE dokument SET zustand = 'fehler', grund = ? WHERE id = ?", (INTERN, dok))
    return bx.ergebnis("pruefliste", pruefpunkte=[pruefliste.anlegen(
        c, "unbekanntes_layout", f"unbekanntes_layout:fehler:dok:{dok}",
        "Beim Einlesen ist ein Fehler aufgetreten; der Beleg ist gespeichert und kann neu gelesen werden.",
        unterart="fehler", dokument_id=dok, daten={"grund": INTERN})])


def uebernehmen(con, vorlagen, ordner, *, quelle="upload", trocken=False, weiter=None) -> dict:
    """Je Datei eine Zeile mit genau einem der acht Ergebnisse, dazu Summen und datenstand (api_formate 5). weiter(Zahl der bisher neuen
    Belege): ob noch einer dazu darf; sonst steht bei den übrigen `offen`, nichts davon ist gespeichert (nur KI-Zugang). `offen` heißt auch
    eine Datei des Eingangsordners, die sich inzwischen geändert hat."""
    from lotwise.einlesen import von_selbst
    start = time.monotonic()
    vom_nutzer, con.upload = con.upload, con.upload or quelle == "upload" and con.zugang is None          # Ordner und KI-Programm: Das Ergebnis sieht der Nutzer nicht
    eigene = trocken and not con.in_transaction          # im Probelauf des KI-Zugangs verwirft der Aufrufer
    if eigene:
        con.execute("BEGIN IMMEDIATE")
    try:
        reihe = sorted(vorlagen, key=lambda v: (v.abgewiesen is None,) + schluessel.reihenfolge((v.gelesen or {}).get("extrakt"))
                       + (v.nr,))
        roh, neu, vorher = {}, 0, von_selbst.alle(con)
        for v in reihe:
            if weiter and neu and not v.abgewiesen and not weiter(neu) and not con.execute("SELECT 1 FROM dokument WHERE sha256 = ?", (v.sha,)).fetchone():
                roh[v.nr] = {"ergebnis": "offen"}
                continue
            roh[v.nr] = _eine(con, v, ordner, quelle, trocken)
            neu += roh[v.nr]["ergebnis"] not in ("abgewiesen", "schon_vorhanden", "offen")
        geaendert = wartende(con, abschnitt=None if trocken else "auto")
        for r in roh.values():
            if r.get("dokument_id") in geaendert and r["ergebnis"] == "pruefliste":
                r.update(geaendert[r["dokument_id"]])
        for r in roh.values():
            if r["ergebnis"] == "pruefliste":
                r["pruefpunkte"] = [pruefliste.kurz(con, p) for p in dict.fromkeys(r["pruefpunkte"])]
        zeilen = [_zeile(v, roh[v.nr]) for v in vorlagen]
        summen = {k: sum(z["ergebnis"] == k for z in zeilen) for k in ERGEBNISSE}
        aus = {"dateien": zeilen, "summen": summen, "von_selbst": von_selbst.zahlen(a for p, (a, _) in von_selbst.alle(con).items() if p not in vorher),
               "datenstand": db.datenstand(con)}
    finally:
        con.upload = vom_nutzer
        if eigene:
            con.execute("ROLLBACK")
    log.info("einlesen dateien=%d %s dauer_ms=%d", len(vorlagen), " ".join(f"{k}={n}" for k, n in summen.items() if n),
             (time.monotonic() - start) * 1000)
    return aus


def einreichen(con, dateien, ordner, *, quelle="upload", lesen=None, trocken=False) -> dict:
    return uebernehmen(con, vorlesen(dateien, lesen, bekannt(con, dateien)), ordner, quelle=quelle, trocken=trocken)


class _Unveraendert(Exception):
    pass


def _stand(c, dok):
    """Was ein erneuter Versuch ändern kann; auch eine neue Buchung oder ein neuer Bezug bei gleichem Zustand und gleichen
    Fragen zählt (sonst würde sie zurückgerollt)."""
    return (c.execute("SELECT zustand, fassung_von, belegart FROM dokument WHERE id = ?", (dok,)).fetchone()[:],
            sorted(r[0] for r in c.execute("SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'", (dok,))),
            c.execute("SELECT count(*), coalesce(max(id), 0) FROM beleg_bezug WHERE dokument_id = ?", (dok,)).fetchone()[:],
            sorted(tuple(r) for r in c.execute("SELECT zeile, depot_id, papier_id, stueck_e6 FROM bestand_bank WHERE dokument_id = ?",
                                               (dok,))),
            sorted(r[0] for r in c.execute("SELECT schluessel FROM beleg_schluessel WHERE dokument_id = ?", (dok,))),
            # alles, was ein Versuch anderswo anlegen oder ändern kann
            c.execute("""SELECT (SELECT coalesce(max(id), 0) FROM buchung), (SELECT count(*) FROM buchung WHERE aktiv = 1),
                                (SELECT coalesce(max(id), 0) FROM korrektur), (SELECT coalesce(max(id), 0) FROM pruefpunkt),
                                (SELECT count(*) FROM pruefpunkt WHERE status = 'offen'), (SELECT count(*) FROM beleg_bezug),
                                (SELECT count(*) FROM dokument WHERE fassung_von IS NOT NULL)""").fetchone()[:])


def _warten_auf(c, nur=None):
    # Nur Fragen des Lesens halten einen Beleg an; Fragen des Abgleichs (z. B. zu einer Bestandszeile) und Lücken der
    # Selbstkontrolle nie. Wer auf eine noch offene gemeinsame Frage wartet (neues Depot oder
    # Konto, unbekanntes Papier), braucht keinen neuen Versuch, bis sie beantwortet ist (sonst wüchse die Arbeit quadratisch).
    from lotwise.einlesen import offen
    doks = _kandidaten(c, nur)
    gemeinsam = {r[0] for r in c.execute("""SELECT schluessel FROM pruefpunkt WHERE status = 'offen' AND (schluessel LIKE 'neues_%'
                                            OR schluessel LIKE 'unbekanntes_papier:%')""")}
    extrakte = {d: bx.jungster_extrakt(c, d)[1] for d in doks}
    doks = [d for d in doks if not (gemeinsam and extrakte[d] and offen._wartet_gemeinsam(c, extrakte[d], gemeinsam))]
    return sorted(doks, key=lambda d: schluessel.reihenfolge(extrakte[d]) + (d,))


def _kandidaten(c, nur=None):
    """Der schnelle Teil von _warten_auf (nur SQL): Belege in Prüfung, die keine Frage des Lesens anhält."""
    warten = (*pruefliste.WARTEN, "luecke")
    platz = ",".join("?" * len(warten))
    auswahl = "" if nur is None else f" AND d.id IN ({','.join('?' * len(nur))})"
    return [r[0] for r in c.execute(f"""SELECT id FROM dokument d WHERE zustand = 'pruefung' AND fassung_von IS NULL{auswahl}
            AND NOT EXISTS (SELECT 1 FROM pruefpunkt p WHERE p.dokument_id = d.id AND p.status = 'offen'
                            AND coalesce(p.unterart, '') NOT IN ({platz})
                            AND p.art IN ('unbekanntes_layout', 'rechenprobe', 'doppelt_verdacht', 'kapitalmassnahme'))""",
                                    [*(nur or []), *warten])]


def _bestandsstand(c):
    """Was einen wartenden Beleg wieder buchbar machen kann: Buchungen (neu, außer Kraft, gelöscht), Korrekturen an Buchungen
    und Papieren (auch Kennungen, Außerkraftsetzen), neue Papiere und Kennungen. Nur Schlüssel und Zählungen, keine Werte."""
    return c.execute("""SELECT (SELECT coalesce(max(id), 0) FROM buchung), (SELECT count(*) FROM buchung),
                               (SELECT coalesce(max(id), 0) FROM korrektur),
                               (SELECT coalesce(max(id), 0) FROM papier), (SELECT count(*) FROM papier_kennung)""").fetchone()[:]


def beim_schreiben(c):
    """Für db.Verbindung.beim_schreiben (Web-Schicht): ändert ein Schreibvorgang Bestände oder Stammdaten, werden die wartenden
    Belege in derselben Transaktion vorgemerkt (GET /api/status zeigt sie sofort als wartend); der Nachlauf entscheidet sie
    danach im Hintergrund. Schon vorgemerkt: nur gezählt (ein laufender Nachlauf soll noch einmal beginnen)."""
    stand = _bestandsstand(c)

    def nachher(c):
        if _bestandsstand(c) == stand:
            return
        if db.einstellung(c, "wartende_bis", None):
            _gezaehlt(c)
        elif _etwas_zu_tun(c):
            _vormerken(c, len(_kandidaten(c)))          # obere Grenze; der Nachlauf zählt genau nach oder löscht die Marke
    return nachher


def _gezaehlt(c):
    if isinstance(c, db.Verbindung):
        c.vorgemerkt += 1


def neu_versuchen(c, dok) -> dict:
    """Ein wartendes Dokument erneut entscheiden; Prüfpunkte, die dabei nicht mehr entstehen, erledigen sich von selbst. Eine Lücke
    der Selbstkontrolle erledigt sich nur, wenn es sie nicht mehr gibt: Ein schon gebuchter Beleg, dessen Buchung der Nutzer geändert
    hat, wechselte sonst mit jedem Versuch zwischen „gebucht“ und „in Prüfung“, und kein Nachlauf käme zur Ruhe."""
    from lotwise.einlesen import offen
    alte = c.execute("SELECT id, schluessel, unterart FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen' AND schluessel LIKE ?",
                     (dok, f"%dok:{dok}%")).fetchall()
    r = bx.verarbeiten(c, dok)
    luecken = {s: p for p, s, unterart in alte if unterart == "luecke"}
    for p, s, _ in alte:
        if p not in r["pruefpunkte"] and s not in luecken:
            pruefliste.erledigen(c, p)
    bleibt = {f"luecke:dok:{d}:{pos or 0}" for d, pos in offen.offene_vorgaenge(c, nur=[dok], im_versuch=True)} if luecken else set()
    for s, p in luecken.items():
        if s not in bleibt:
            pruefliste.erledigen(c, p)
    if bleibt & set(luecken):
        c.execute("UPDATE dokument SET zustand = 'pruefung' WHERE id = ? AND zustand IN ('gelesen', 'gebucht')", (dok,))
    return r


# Störungen der Datenbank selbst (gesperrt, voll, nicht lesbar …): kein Fehler des Belegs, der ganze Lauf bricht ab
STOERUNG = {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_NOMEM, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_INTERRUPT,
            sqlite3.SQLITE_IOERR, sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_FULL, sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_NOTADB}


def versuchen(c, dok) -> dict:
    """Wie neu_versuchen, für Schleifen über mehrere Belege: ein unerwarteter Fehler nimmt nur zurück, was dieser Beleg geändert
    hat, und kennzeichnet ihn (Prüfliste; im Log nur die Fehlerklasse). In der Transaktion des Aufrufers."""
    try:
        return db.schreibe(c, lambda c: neu_versuchen(c, dok))
    except Exception as x:
        if (getattr(x, "sqlite_errorcode", None) or 0) & 0xFF in STOERUNG or getattr(x, "durchreichen", False):
            raise
        log.error("einlesen beleg_fehler klasse=%s", type(x).__name__)
        _zurueckgerollt()
        return _fehler_vermerken(c, dok)


def _zurueckgerollt():
    from lotwise.einlesen import konto
    konto.zurueckgerollt()


ABSCHNITT = 50
# Einstellung `wartende_bis` (Zeitpunkt des Vormerkens): gesetzt, solange Belege noch ihren Abschnitt bekommen; gelöscht erst,
# wenn ein Lauf fertig ist. Nach einem Neustart setzt der Zeitplan (Aufgabe wartende, jede Minute) den Lauf fort.


def wartende(con, *, nur=None, abschnitt=None, sperre=None, konto=None) -> dict:
    return wartende_bis(con, nur=nur, abschnitt=abschnitt, sperre=sperre, konto=konto)[0]


def wartende_bis(con, *, nur=None, abschnitt=None, sperre=None, bis=None, konto=None) -> tuple[dict, bool]:
    """Der ganze Nachlauf, immer in dieser Reihenfolge: erstes Depot, Konten, Papiere (_grundlagen), dann die wartenden Belege samt den
    Splits, die ihre Auszüge bestätigen (_wartende_bis). Kommt dabei eine Frage dazu, die sich wieder von selbst beantwortet (ein Konto nennt
    erst der Auszug), noch einmal. Sind alle Belege entschieden, die Kontozeilen, bei denen alles feststeht (selbst.py): So kommt es nicht
    darauf an, in welcher Reihenfolge Auszüge und Abrechnungen hochgeladen wurden. Was danach offen ist, fragt der Haken konto.nachbewerten."""
    ganz, upload = nur is None and getattr(con, "nur_vormerken", None) is None, con.upload
    marke = ganz and db.einstellung(con, "wartende_bis", None)        # vor dem ersten Schritt gelesen: Danach kann sie schon weg sein
    marke = marke if isinstance(marke, dict) else {}
    con.upload = upload or bool(marke.get("upload"))
    try:
        return _nachlauf(con, ganz, nur=nur, abschnitt=abschnitt, sperre=sperre, bis=bis, konto=konto)
    finally:
        con.upload = upload


def _nachlauf(con, ganz, *, nur, abschnitt, sperre, bis, konto) -> tuple[dict, bool]:
    from lotwise.einlesen import selbst
    geaendert = {}
    if ganz:
        _grundlagen(con, sperre)
    for _ in range(GRUNDLAGEN):
        neu, fertig = _wartende_bis(con, nur=nur, abschnitt=abschnitt, sperre=sperre, bis=bis, konto=konto)
        geaendert.update(neu)
        if not ganz or not fertig:
            return geaendert, fertig
        if not (_grundlagen(con, sperre) or selbst.umziehen(con, sperre)):
            break
    geaendert.update(selbst.buchen_(con, sperre))
    return geaendert, fertig


GRUNDLAGEN = 4       # Depot, dann Konto, dann Papier: Öfter kann keine neue Frage dazukommen, die sich von selbst beantwortet


def _grundlagen(con, sperre) -> bool:
    """Was die Belege selbst beantworten, wartet danach nicht mehr. Gibt, ob etwas geschah."""
    from lotwise.einlesen import papier_selbst
    sperre = sperre or contextlib.nullcontext
    with sperre():
        etwas = selbst_zuordnen.zuordnen(con)
    return papier_selbst.offene_loesen(con, sperre) or etwas


def _wartende_bis(con, *, nur=None, abschnitt=None, sperre=None, bis=None, konto=None) -> tuple[dict, bool]:
    """Wartende Belege erneut versuchen, bis sich nichts mehr ändert; je Abschnitt eine Transaktion, nur wenn sich etwas
    ändert. Gibt {dokument_id: neues Ergebnis} der geänderten. nur: nur diese Dokumente. abschnitt: höchstens so viele
    Dokumente je Transaktion, dazwischen können andere schreiben (sperre(): Kontextmanager je Abschnitt, z. B. die
    Schreibsperre des Kontos). In einer laufenden Transaktion immer am Stück. bis (time.monotonic): danach aufhören;
    zweiter Wert False = nicht fertig geworden. konto: nur im Hintergrund (Nachlauf, Zeitplan), wo zwischen den Abschnitten
    keine Sperre gehalten wird: dann haben Lese-Anfragen dieses Kontos Vorrang (vorrang.warten); Wege unter der Schreibsperre
    nennen kein Konto und warten nie."""
    geaendert = {}
    if nur is None and getattr(con, "nur_vormerken", None) is not None:
        _nur_vormerken(con)
        return geaendert, False
    import datetime as dt
    sperre = sperre or contextlib.nullcontext
    if abschnitt is None or db.in_schreibvorgang(con):
        return _abschnitt(con, nur), True
    with sperre():
        if not _warten_auf(con, nur):
            if nur is None and db.einstellung(con, "wartende_bis", None):
                db.schreibe(con, lambda c: c.execute("DELETE FROM einstellung WHERE schluessel = 'wartende_bis'"))
            return geaendert, True
    with sperre():
        db.schreibe(con, lambda c: _vormerken(c, len(_warten_auf(c, nur))))
    fertig = _abschnitte(con, nur, abschnitt, sperre, bis, geaendert, konto=konto)      # bricht er ab, bleibt der Merker
    if fertig:
        with sperre():
            db.schreibe(con, lambda c: c.execute("DELETE FROM einstellung WHERE schluessel = 'wartende_bis'"))
    return geaendert, fertig


def _nur_vormerken(con):
    """Für den KI-Zugang: Sein Aufruf hält die Schreibsperre am Stück, darum entscheidet die wartenden Belege immer der Nachlauf."""
    if db.datenstand(con) == con.nur_vormerken or con.vorgemerkt and db.einstellung(con, "wartende_bis", None):
        return                       # nichts geändert, oder ein Schreibvorgang dieses Aufrufs hat sie schon vorgemerkt
    if _etwas_zu_tun(con):
        db.schreibe(con, lambda c: _vormerken(c, len(_kandidaten(c))))


def _etwas_zu_tun(c) -> bool:
    from lotwise.einlesen import selbst
    return bool(_kandidaten(c)) or selbst.steht_an(c)


def wartet(con) -> bool:
    """Ob ein Nachlauf jetzt etwas zu entscheiden hätte; die Marke wartende_bis ist nur eine obere Grenze."""
    from lotwise.einlesen import selbst
    return bool(db.einstellung(con, "wartende_bis", None)) and (bool(_warten_auf(con)) or selbst.steht_an(con))


def vormerken(c):
    """In der Transaktion einer Antwort: warten danach noch Belege auf ihren Abschnitt, gelten sie bis dahin als wartend."""
    n = len(_warten_auf(c))
    if n:
        _vormerken(c, n)


def _vormerken(c, n):
    """Einstellung wartende_bis = {"seit": Zeitpunkt, "wartend": Zahl der Belege, die noch laufen} (für GET /api/status), dazu "upload":
    er gehört zu einem Upload des Nutzers."""
    import datetime as dt
    alt = db.einstellung(c, "wartende_bis", None)
    alt = alt if isinstance(alt, dict) else {}
    _gezaehlt(c)
    _einstellung(c, "wartende_bis", {"seit": alt.get("seit") or dt.datetime.now(dt.timezone.utc).isoformat(), "wartend": max(0, n),
                                     **({"upload": True} if c.upload or alt.get("upload") else {})})


def wartend(con) -> int:
    """Belege, die nach einer Antwort oder einem Neustart noch im Hintergrund laufen (schnell: nur die Einstellung)."""
    w = db.einstellung(con, "wartende_bis", None)
    return (w.get("wartend", 0) if isinstance(w, dict) else 1) if w else 0


def _einstellung(c, schluessel_, wert):
    c.execute("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?) ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert",
              (schluessel_, json.dumps(wert)))


ZIEL_S = 2.0          # so lange hält ein Abschnitt höchstens die Schreibsperre (abschnitt="auto")
PAUSE_S = 0.05       # zwischen zwei Abschnitten: wartende Anfragen des Nutzers kommen dran


VERSUCHE = 10        # so oft höchstens versucht ein Durchgang denselben Beleg; gewöhnlich reichen zwei bis vier


class Durchgang:
    """Was ein Durchgang über alle seine Abschnitte weiß: welche Stände jeder Beleg schon hatte und wie oft er versucht wurde. Kehrt ein
    Beleg zu einem früheren Stand zurück, ist das kein Fortschritt, auch wenn sich dabei Fragen schließen oder öffnen."""

    def __init__(self):
        self.gesehen, self.versuche = {}, collections.Counter()
        self.wiederkehrend, self.zu_oft = set(), set()
        self.fortschritt = False          # hat der laufende Abschnitt etwas Neues ergeben
        self.rest = []                    # Belege, zu denen der laufende Abschnitt nicht mehr kam (ziel)

    def melden(self):
        if self.wiederkehrend or self.zu_oft:
            log.warning("einlesen nachlauf_beendet wiederkehrend=%d hoechstzahl=%d: Belege kommen bei jedem Versuch auf einen frueheren Stand "
                        "zurueck oder nicht zur Ruhe; ihre Fragen bleiben offen, der Nachlauf geht nicht weiter",
                        len(self.wiederkehrend), len(self.zu_oft))


def _abschnitte(con, nur, abschnitt, sperre, bis, geaendert, konto=None):
    lauf = Durchgang()
    try:
        return _alle_abschnitte(con, nur, abschnitt, sperre, bis, geaendert, konto, lauf)
    finally:
        lauf.melden()


def _alle_abschnitte(con, nur, abschnitt, sperre, bis, geaendert, konto, lauf):
    groesse = 10 if abschnitt == "auto" else abschnitt
    budget = vorrang.GESAMT_S          # Wartezeit auf Leser je Lauf insgesamt
    for _ in range(50):
        with sperre():
            doks = _warten_auf(con, nur)
        neu, i = False, 0
        while i < len(doks):
            if bis is not None and time.monotonic() > bis:
                return False
            teil = doks[i:i + groesse]
            if konto is not None:     # Lese-Anfragen des Kontos zuerst; hier ohne Sperre und Transaktion
                budget -= vorrang.warten(konto, budget)
            start = time.monotonic()
            with sperre():
                g = _abschnitt(con, teil, rest=len(doks) - i - len(teil), lauf=lauf, ziel=ZIEL_S if abschnitt == "auto" else None)
            dauer = time.monotonic() - start
            fertig = teil.index(lauf.rest[0]) if lauf.rest else len(teil)       # kam er nicht zu allen, macht der nächste dort weiter
            i += fertig
            if abschnitt == "auto":   # Abschnittsgröße an die Dauer koppeln: Sperre höchstens rund ZIEL_S
                groesse = max(1, min(200, int(fertig * ZIEL_S / max(dauer, 0.01))))
                time.sleep(PAUSE_S)
            geaendert.update(g)
            neu = neu or lauf.fortschritt
        if not neu:
            break
    return True


def durchgehen(c, nur=None, bis=None, *, lauf=None, ziel=None) -> tuple[dict, bool]:
    """Die wartenden Belege in der Transaktion des Aufrufers neu entscheiden, bis sich nichts mehr ändert: (geänderte, fertig). bis
    (time.monotonic): nach jedem Beleg geprüft. ziel (Sekunden): nach mindestens einem Beleg aufhören, wenn so viel Zeit um ist.
    lauf: der Durchgang, zu dem dieser Abschnitt gehört."""
    from lotwise.einlesen import konto
    eigener, start, geaendert = lauf is None, time.monotonic(), {}
    lauf = lauf or Durchgang()
    lauf.fortschritt, lauf.rest = False, []
    with konto.nachschlagen(c):
        fertig = _runden(c, nur, bis, lauf, None if ziel is None else start + ziel, geaendert)
    if eigener:
        lauf.melden()
    return geaendert, fertig


def _runden(c, nur, bis, lauf, schluss, geaendert) -> bool:
    for runde in range(50):
        neu = False
        doks = _warten_auf(c, nur)
        for i, dok in enumerate(doks):
            jetzt = time.monotonic()
            if bis is not None and jetzt > bis:
                return False
            if schluss is not None and jetzt > schluss and (runde or i):
                lauf.rest = [] if runde else doks[i:]
                return False
            if lauf.versuche[dok] >= VERSUCHE:
                lauf.zu_oft.add(dok)
                continue
            lauf.versuche[dok] += 1
            if (r := _ein_versuch(c, dok, lauf)) is not None:
                geaendert[dok] = r[0]
                neu = neu or r[1]
        if not neu:
            break
        lauf.fortschritt = True
    return True


def _merkmal(stand) -> str:
    """Woran ein früherer Stand wiederzuerkennen ist: ohne die Zahl aller offenen Fragen, denn die ändern auch andere Belege, die hin und
    her wechseln; die eigenen Fragen stehen einzeln darin."""
    *eigen, (*anfang, _, bezuege, fassungen) = stand
    return repr((eigen, anfang, bezuege, fassungen))


def _ein_versuch(c, dok, lauf):
    """(Ergebnis, ob der Stand neu ist), oder None, wenn sich nichts geändert hat. Kehrt der Beleg zu einem früheren Stand zurück und
    hätte er dann weniger offene Fragen, wird der Versuch zurückgenommen: Im Zweifel bleibt eine Frage stehen."""
    vorher = _stand(c, dok)
    gesehen = lauf.gesehen.setdefault(dok, set())
    gesehen.add(_merkmal(vorher))
    c.execute("SAVEPOINT versuch")
    r = versuchen(c, dok)
    nachher = _stand(c, dok)
    wieder = nachher != vorher and _merkmal(nachher) in gesehen
    if wieder:
        if _merkmal(nachher) != _merkmal(vorher):
            lauf.wiederkehrend.add(dok)
        if len(nachher[1]) < len(vorher[1]):
            c.execute("ROLLBACK TO versuch")
            _zurueckgerollt()
            nachher = vorher
    c.execute("RELEASE versuch")
    gesehen.add(_merkmal(nachher))
    return None if nachher == vorher else (r, not wieder)


def _abschnitt(con, nur, rest=None, lauf=None, ziel=None):
    """Ein Abschnitt in einer Transaktion; rest: so viele warten danach noch (für belege.wartend, im selben Schreibvorgang)."""
    geaendert, eigener, lauf = {}, lauf is None, lauf or Durchgang()

    def fn(c):
        geaendert.update(durchgehen(c, nur, lauf=lauf, ziel=ziel)[0])
        if not geaendert:
            raise _Unveraendert
        if rest is not None:
            _vormerken(c, rest + len(lauf.rest))
    lauf.fortschritt, lauf.rest = False, []
    if nur == [] or not _warten_auf(con, nur):
        return {}
    try:
        db.schreibe(con, fn)
    except _Unveraendert:
        return {}
    finally:
        if eigener:
            lauf.melden()
    return geaendert


def loeschen(con, dok, ordner) -> list[int]:
    """Dokument samt Fassungen, Extrakten, Schlüsseln und Datei endgültig löschen, nur ohne Buchungsbezug."""
    ids, pfade = db.schreibe(con, lambda c: loeschen_in(c, dok))
    for p in pfade:
        (Path(ordner) / p).unlink(missing_ok=True)
    return ids


def loeschen_in(c, dok) -> tuple[list[int], list[str]]:
    """Der Datenbankteil von `loeschen` in der Transaktion des Aufrufers: (gelöschte Dokumente, Pfade der Dateien). Die Dateien
    löscht der Aufrufer erst nach dem Commit."""
    from lotwise.kern.buchen import Konflikt, NichtGefunden
    r = c.execute("SELECT fassung_von FROM dokument WHERE id = ?", (dok,)).fetchone()
    if r is None:
        raise NichtGefunden("Dokument nicht gefunden")
    ids = [d for (d,) in c.execute("SELECT id FROM dokument WHERE fassung_von = ? ORDER BY id", (dok,))] + [dok]
    platz = ",".join("?" * len(ids))
    if c.execute(f"SELECT 1 FROM beleg_bezug WHERE dokument_id IN ({platz})", ids).fetchone():
        raise Konflikt("Dokument hängt an einer Buchung und wird nicht gelöscht.", grund="dokument_gebucht")
    pfade = [p for (p,) in c.execute(f"SELECT pfad FROM dokument WHERE id IN ({platz})", ids)]
    from lotwise.einlesen import bewegungen, verweise, von_hand
    for d in ids:
        von_hand.vergessen(c, d)
        verweise.vergessen(c, d)
        bewegungen.entfernen(c, d)          # Fundstellen und Bewegungen ohne weitere Fundstelle
        c.execute("DELETE FROM pruefpunkt WHERE dokument_id = ? AND schluessel LIKE ?", (d, f"%dok:{d}%"))
    # gemeinsame Fragen (neues Depot, Papier) bleiben für andere Belege; alles andere zu diesem Beleg schließt sich
    c.execute(f"""UPDATE pruefpunkt SET status = 'verworfen', loesung = 'Dokument gelöscht',
                  erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                  WHERE dokument_id IN ({platz}) AND status = 'offen' AND substr(schluessel, 1, 6) <> 'neues_'
                  AND substr(schluessel, 1, 19) <> 'unbekanntes_papier:'""", ids)
    c.execute(f"UPDATE pruefpunkt SET dokument_id = NULL WHERE dokument_id IN ({platz})", ids)
    frei = [s for (s,) in c.execute(f"SELECT schluessel FROM beleg_schluessel WHERE dokument_id IN ({platz})", ids)]
    for tabelle in ("bestand_bank", "beleg_schluessel", "extrakt"):
        c.execute(f"DELETE FROM {tabelle} WHERE dokument_id IN ({platz})", ids)
    for d in ids:
        c.execute("DELETE FROM dokument WHERE id = ?", (d,))
    for s in frei:      # ein „weiterer“ Beleg mit derselben Nummer übernimmt sie wieder
        r = c.execute("SELECT dokument_id FROM beleg_schluessel WHERE schluessel LIKE ? ESCAPE '!'",
                      (s.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "~%",)).fetchone()
        if r:
            c.execute("INSERT OR IGNORE INTO beleg_schluessel(schluessel, dokument_id) VALUES (?, ?)", (s, r[0]))
    return ids, pfade


def _zeile_aus(c, e, v):
    from lotwise.einlesen import depots
    try:
        b = bx.buchung_aus(c, e, v, depots.depot_zu(c, e.get("depot_nummer")))
    except (bx.Problem, bx.Ignoriert, KeyError, TypeError, ValueError):
        return None
    z, fehler = buchen.aus_api(c, {**b, "quelle": "import"})
    return None if fehler else z


def datei_lesen(con, dok, ordner, lesen=None) -> dict:
    """Der langsame Teil von „Neu lesen“ (Sekunden, im Kindprozess): ohne die Schreibsperre aufrufen und das Ergebnis neu_lesen geben."""
    from lotwise.kern.buchen import NichtGefunden
    r = con.execute("SELECT pfad FROM dokument WHERE id = ?", (dok,)).fetchone()
    if r is None or not (Path(ordner) / r[0]).is_file():
        raise NichtGefunden("Dokument nicht gefunden")
    datei = Path(ordner) / r[0]
    return lesen(datei.read_bytes()) if lesen else _lesen_im_kind(datei.read_bytes)       # im Kind erst, wenn ein Platz frei ist: wer wartet, hält nichts im Speicher


def neu_lesen(con, dok, ordner, *, lesen=None, gelesen=None) -> dict:
    """Datei erneut lesen; gelesen: das Ergebnis von datei_lesen, dann bleibt nur das Übernehmen. Gleicher Extrakt: nichts ändert sich, außer der Beleg ist wegen eines internen Fehlers gekennzeichnet
    (dann neuer Versuch). Sonst neue Extrakt-Zeile; ein noch nicht gebuchter Beleg wird
    neu entschieden; bei einer gebuchten Buchung werden geänderte Belegfelder ein Prüfpunkt (rechenprobe/neu_gelesen),
    nie stilles Umbuchen."""
    from lotwise.einlesen import bewegungen
    from lotwise.kern.ableitung import BELEGFELDER
    from lotwise.kern.buchen import NichtGefunden, SPALTE_ZU_API, _api_wert
    r = con.execute("SELECT pfad FROM dokument WHERE id = ?", (dok,)).fetchone()
    if r is None or not (Path(ordner) / r[0]).is_file():
        raise NichtGefunden("Dokument nicht gefunden")
    g = datei_lesen(con, dok, ordner, lesen) if gelesen is None else gelesen
    e = extrakt_aus(g)
    alt_id, alt = bx.jungster_extrakt(con, dok)
    neu = None if e is None else {**e, "seiten": g.get("seiten"), "rechtecke": g.get("rechtecke") or {}}
    zustand = con.execute("SELECT zustand, grund FROM dokument WHERE id = ?", (dok,)).fetchone()
    if neu == alt and neu is not None and tuple(zustand) == ("fehler", INTERN):
        def nochmal(c):
            c.execute("UPDATE dokument SET zustand = 'pruefung', grund = NULL WHERE id = ?", (dok,))
            r = versuchen(c, dok)
            bewegungen.versuchen(c, dok)
            return r
        r = db.schreibe(con, nochmal)
        return {"geaendert": True, "extrakt_id": alt_id, "pruefpunkte": r["pruefpunkte"], "buchungen": r["buchungen"], "ergebnis": r["ergebnis"]}
    if neu == alt or (neu is None and g.get("zustand") != "gelesen" and alt is None):
        return {"geaendert": False, "extrakt_id": None, "pruefpunkte": [], "buchungen": []}

    def fn(c):
        aus = {"geaendert": True, "extrakt_id": None, "pruefpunkte": [], "buchungen": []}
        if neu is None:
            c.execute("UPDATE dokument SET zustand = 'fehler', grund = ? WHERE id = ? AND NOT EXISTS (SELECT 1 FROM beleg_bezug "
                      "WHERE dokument_id = ?)", (g.get("grund") or "unbekannt", dok, dok))
            return aus
        aus["extrakt_id"] = c.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?,?,?,?)",
                                      (dok, e.get("leser") or "unbekannt", e.get("leser_version") or "?",
                                       json.dumps(neu, ensure_ascii=False))).lastrowid
        c.execute("UPDATE dokument SET belegart = ?, technik = ?, belegdatum = coalesce(?, belegdatum) WHERE id = ?",
                  (g.get("belegart"), g.get("technik"), buchen.tag_oder_leer(e.get("belegdatum")), dok))
        bezug = c.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'haupt' ORDER BY id", (dok,)).fetchall()
        if g.get("belegart") == "kontoauszug" and alt is not None:
            from lotwise.einlesen import konto
            konto.positionen_umstellen(c, dok, alt, neu)
        if not bezug or g.get("belegart") in ("kontoauszug", *schluessel.BESTAND):
            c.execute("UPDATE dokument SET zustand = 'pruefung' WHERE id = ? AND zustand = 'fehler'", (dok,))
            r = versuchen(c, dok)
            bewegungen.versuchen(c, dok)               # auch wenn das Entscheiden vorher endet: nach dem neuen Extrakt
            aus.update(buchungen=r["buchungen"], pruefpunkte=r["pruefpunkte"], ergebnis=r["ergebnis"])
            return aus
        bewegungen.versuchen(c, dok)                   # war es ein Kontoauszug, gehen seine Bewegungen
        if alt is None or len(bezug) != 1 or len(e.get("vorgaenge") or []) != 1 or len(alt.get("vorgaenge") or []) != 1:
            return aus
        za, zn = _zeile_aus(c, alt, alt["vorgaenge"][0]), _zeile_aus(c, e, e["vorgaenge"][0])
        if za is None or zn is None:
            return aus
        aenderungen = [{"feld": SPALTE_ZU_API.get(f, f), "alt": _api_wert(f, za.get(f)), "neu": _api_wert(f, zn.get(f))}
                       for f in BELEGFELDER if za.get(f) != zn.get(f)]
        if aenderungen:
            aus["pruefpunkte"].append(pruefliste.anlegen(
                c, "rechenprobe", f"rechenprobe:neu_gelesen:dok:{dok}:{aus['extrakt_id']}",
                "Neu gelesen: der Beleg ergibt andere Werte als gebucht. Übernehmen oder lassen?", unterart="neu_gelesen",
                dokument_id=dok, buchung_id=bezug[0][0], daten={"aenderungen": aenderungen}))
        return aus
    return db.schreibe(con, fn)


NUTZER_IGNORIERT = ("ignoriert (Prüfliste)", "mehrere Belege, einzeln hochgeladen")


def nach_grund(con, grund) -> list[int]:
    """Dokumente, deren jüngster Extrakt diesen Grund nennt (Teiltext, z. B. „unsichtbarer Text“, „mehrere Belege“); „mehrere“
    trifft auch Dateien, die als mehrere Belege erkannt wurden. Vom Nutzer ignorierte und Fassungen nicht."""
    aus = []
    for dok, belegart, daten in con.execute("""SELECT d.id, d.belegart, x.daten FROM dokument d JOIN extrakt x ON x.dokument_id = d.id
            AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id) WHERE d.fassung_von IS NULL
            AND NOT (d.zustand = 'ignoriert' AND coalesce(d.grund, '') IN (?, ?)) ORDER BY d.id""", NUTZER_IGNORIERT).fetchall():
        gruende = json.loads(daten).get("gruende") or []
        if any(grund.lower() in g.lower() for g in gruende) or (grund.lower().startswith("mehrere") and belegart == "mehrere"):
            aus.append(dok)
    return aus


def gesammelt_neu_lesen(con, ordner, grund, *, lesen=None, probe=False) -> dict:
    """Nach einer neuen Leserversion: alle Dokumente mit diesem Grund neu lesen (je Dokument wie „Neu lesen“). Offene Fragen,
    die dabei nicht mehr entstehen, schließen sich; Antworten des Nutzers bleiben. probe: nur zählen."""
    doks = nach_grund(con, grund)
    aus = {"dokumente": len(doks), "geaendert": 0, "fehler": 0}
    if probe:
        return aus
    for dok in doks:
        try:
            r = neu_lesen(con, dok, ordner, lesen=lesen)
        except Exception as e:           # eine kaputte Datei hält die übrigen nicht auf; im Log nur die Klasse
            log.error("neu_lesen gesammelt klasse=%s", type(e).__name__)
            aus["fehler"] += 1
            continue
        aus["geaendert"] += bool(r.get("geaendert"))
    return aus


def befehl(argv, env=None, ausgabe=None) -> int:
    """`python -m lotwise neu-lesen --grund <Text> [--probe]`: für jedes Konto unter LOTWISE_PFAD die Dokumente mit diesem Grund
    neu lesen (z. B. nach einer neuen Leserversion). Ausgabe nur Anzahlen. 0 ok, 1 Fehler, 2 Aufruf falsch."""
    import os
    import sys
    env = os.environ if env is None else env
    ausgabe = ausgabe or sys.stdout
    probe = "--probe" in argv
    rest = [a for a in argv if a != "--probe"]
    if len(rest) != 2 or rest[0] != "--grund" or not rest[1].strip():
        print('python -m lotwise neu-lesen --grund "unsichtbarer Text" [--probe]', file=ausgabe)
        return 2
    wurzel = Path(env.get("LOTWISE_PFAD", "/daten")) / "nutzer"
    if not wurzel.is_dir():
        print("Datenpfad fehlt (LOTWISE_PFAD).", file=ausgabe)
        return 1
    fehler = 0
    for ordner_ in sorted(p for p in wurzel.iterdir() if (p / "depot.sqlite").is_file()):
        con = db.oeffnen(ordner_ / "depot.sqlite")
        try:
            r = gesammelt_neu_lesen(con, ordner_ / "belege", rest[1], probe=probe)
            if not probe:
                wartende(con, abschnitt="auto")
        finally:
            con.close()
        fehler += r["fehler"]
        print(f"konto {ordner_.name}: {r['dokumente']} Dokumente" + ("" if probe else f", {r['geaendert']} geändert, {r['fehler']} Fehler"),
              file=ausgabe)
    return 1 if fehler else 0

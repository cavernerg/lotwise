"""Zeitplan im Serverprozess über alle Konten. Kein Cron, keine Warteschlange.

Aufgaben (Zeiten in LOTWISE_ZEITZONE, alle einstellbar):
  eingang        alle LOTWISE_EINGANG_SEKUNDEN (60): <Konto>/eingang lesen (einlesen.ordner.lauf), Übernehmen unter der Schreibsperre des Kontos;
                 mit LOTWISE_EINGANG_ORDNER liegt er stattdessen in <dieser Ordner>/<Kontonummer> (von außen befüllbar)
  kurse          täglich LOTWISE_ZEIT_KURSE (23:15): ein Kurslauf über alle Konten, danach wartende Belege erneut versuchen;
                 davor einmal je Termin betrieb.version (gibt es eine neuere Version?)
  sicherung      täglich LOTWISE_ZEIT_SICHERUNG (23:45): betrieb.sicherung
  nachbewertung  täglich LOTWISE_ZEIT_NACHBEWERTUNG (03:30): db.schreibe mit leerer Änderung, damit zeitabhängige Prüfpunkte
                 (14-Tage-Regel, veraltete Kurse) nachziehen
  wartende       beim Start und jede Minute: Belege, die nach einer Antwort noch ihren Abschnitt bekommen (z. B. nach einem
                 Neustart), weiterlaufen lassen; nur bei Konten, in denen welche vorgemerkt sind (annahme.wartende_bis).
                 Davor die Neuprüfung nach einem Update; scheitert sie, steht es in `lauf` (Aufgabe neupruefung), und der nächste
                 Versuch folgt nach NACH_UPDATE_ABSTAND, danach jeweils nach dem doppelten
  kurse_nachholen  jede Minute: hat ein Konto Papiere mit Bestand ohne jeden Kurs (z. B. nach dem ersten Import) und ist sein
                 Nachlauf fertig, läuft der Kurslauf sofort statt erst am Abend; reicht die Grenze von 40 Abrufen nicht, im Abstand
                 LOTWISE_KURSE_NACHHOLEN_SEKUNDEN (600) weiter, höchstens NACHHOLEN_VERSUCHE je Papier
  herzschlag     alle LOTWISE_HERZSCHLAG_SEKUNDEN (300): betrieb.herzschlag, nur mit LOTWISE_HERZSCHLAG_URL_DATEI
  meldungen, meldungen_senden  jede Minute, meldungen_termine täglich LOTWISE_ZEIT_MELDUNGEN_TERMINE (08:00): meldungen.melder;
                 nach Kurslauf und Sicherung ein Anstoß; mit LOTWISE_MELDUNGEN=aus keine dieser Aufgaben
  kurse_tag      alle LOTWISE_KURSE_TAG_TAKT Sekunden (600, mindestens 300): kurse.tag.lauf, nur nach Bestätigung eines Verwalters in der App;
                 der tägliche Kurslauf leert diese Kurse. Mit LOTWISE_KURSE_TAG=aus oder LOTWISE_MELDUNGEN=aus gibt es die Aufgabe nicht
Jede Aufgabe läuft in einem eigenen Thread und nie doppelt; ein hängender Lauf hält nur sich selbst auf (und die Sperre des Kontos,
das er gerade schreibt). Tägliche Aufgaben merken sich ihren letzten Termin in <LOTWISE_PFAD>/zeitplan.json: wurde ein Termin
versäumt (App war aus), läuft die Aufgabe einmal beim Start nach; beim allerersten Start wird nichts nachgeholt.
Scheitert eine tägliche Aufgabe, folgt der nächste Versuch nach FEHLER_ABSTAND, danach nach dem doppelten und vierfachen Abstand;
nach WIEDERHOLUNGEN Versuchen ist Schluss bis zum nächsten Termin. Bei HTTP 429 im Kurslauf ebenso, mit
LOTWISE_KURSE_WIEDERHOLUNG_SEKUNDEN (3600) als erstem Abstand; solange wartet auch das Nachholen. Ein Kurslauf ohne einen einzigen
Kurs ist kein Erfolg (Herzschlag, Status). Gemeldet (Regeln „Kurslauf gescheitert“, „Sicherung gescheitert“) wird erst, wenn auch der
letzte Versuch eines Termins scheitert. Ein Fehler bei einem Konto trifft nur dieses.
Log: nur Aufgabe, Ergebnis, Anzahl, Dauer, Fehlerklasse."""
import contextlib
import datetime as dt
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import zoneinfo
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from lotwise import db, plaetze
from lotwise.betrieb import herzschlag, sicherung, version
from lotwise.einlesen import annahme, nachpruefung, nachtragen, ordner
from lotwise.kurse import nachziehen, quellen
from lotwise.web import stoerungen
from lotwise.web.app import belege, oeffne, schreibsperre

log = logging.getLogger("lotwise.zeitplan")
WIEDERHOLUNGEN = 3       # weitere Versuche je Termin nach einem Fehlschlag
FEHLER_ABSTAND = 600     # Sekunden bis zum ersten weiteren Versuch, danach jeweils doppelt so lange
HAENGT_S = 3600          # so lange darf ein Lauf dauern, bevor das Log es meldet
TAKT = 1                 # Sekunden zwischen zwei Prüfungen
NACHLESEN_S = 45         # so lange je Takt und Konto die Texte alter Kontoauszüge nachlesen (nach den wartenden Belegen)
WARTENDE_TAKT = 60       # Sekunden zwischen zwei Läufen der Aufgabe wartende
NACH_UPDATE_ABSTAND, NACH_UPDATE_HOECHSTENS = 60, 6 * 3600   # Sekunden bis zum nächsten Versuch der gescheiterten Neuprüfung
NACHHOLEN_TAKT = 60      # Sekunden zwischen zwei Prüfungen, ob Kurse nachzuholen sind
NACHHOLEN_VERSUCHE = 3   # so oft wird ein Papier ohne Kurs nachgeholt (dann nur noch im täglichen Lauf)


def _zeit(env, name, vorgabe):
    w = env.get(name, vorgabe)
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", w):
        raise ValueError(name)
    return w


def _sekunden(env, name, vorgabe):
    try:
        n = int(env.get(name, vorgabe))
    except ValueError:
        raise ValueError(name) from None
    if n < 1:
        raise ValueError(name)
    return n


@dataclass(frozen=True)
class Einstellungen:
    kurse: str = "23:15"
    sicherung: str = "23:45"
    nachbewertung: str = "03:30"
    eingang: int = 60
    herzschlag: int = herzschlag.INTERVALL
    wiederholung: int = 3600
    nachholen: int = 600

    @classmethod
    def aus_umgebung(cls, env):
        return cls(_zeit(env, "LOTWISE_ZEIT_KURSE", "23:15"), _zeit(env, "LOTWISE_ZEIT_SICHERUNG", "23:45"),
                   _zeit(env, "LOTWISE_ZEIT_NACHBEWERTUNG", "03:30"), _sekunden(env, "LOTWISE_EINGANG_SEKUNDEN", 60),
                   _sekunden(env, "LOTWISE_HERZSCHLAG_SEKUNDEN", herzschlag.INTERVALL),
                   _sekunden(env, "LOTWISE_KURSE_WIEDERHOLUNG_SEKUNDEN", 3600),
                   _sekunden(env, "LOTWISE_KURSE_NACHHOLEN_SEKUNDEN", 600))


def letzter_termin(jetzt: float, uhr: str, zone) -> float:
    """Der jüngste Zeitpunkt <= jetzt, der auf `uhr` (HH:MM) in `zone` fällt."""
    d = dt.datetime.fromtimestamp(jetzt, zone)
    h, m = map(int, uhr.split(":"))
    t = dt.datetime.combine(d.date(), dt.time(h, m), zone)
    if t > d:
        t = dt.datetime.combine(d.date() - dt.timedelta(days=1), dt.time(h, m), zone)
    return t.timestamp()


def nutzer_der_app(app):
    """Alle Konten mit Datenbank (auch gesperrte: ihre Daten werden weiter gesichert), im Entwicklungsmodus der Musternutzer."""
    from lotwise.web.schutz import Nutzer
    liste = []
    k = getattr(app.state, "konten", None)
    if k is not None:
        liste += [Nutzer(str(x["id"]), x["name"], x["verwalter"], k.nutzer_ordner(x["id"])) for x in k.liste()]
    if app.state.konfig.entwicklung:
        liste.append(app.state.konfig.musternutzer)
    return [n for n in liste if (n.ordner / "depot.sqlite").is_file()]


class Zeitplan:
    def __init__(self, app, *, env=None, jetzt=time.time, nutzer_liste=None, netz=quellen.holen, schlafen=time.sleep, synchron=False,
                 netz_tag=None, version_holen=version.abrufen):
        self.app, self.env = app, dict(os.environ if env is None else env)
        self.e = Einstellungen.aus_umgebung(self.env)
        self._eingang_wurzel = Path(self.env["LOTWISE_EINGANG_ORDNER"]) if self.env.get("LOTWISE_EINGANG_ORDNER") else None
        self._gemeldet = set()
        self._nach_update = {}     # {Konto: (gescheiterte Versuche, nächster nicht vor)}; nach einem Neustart sofort wieder
        self.konfig = app.state.konfig
        self.zone = zoneinfo.ZoneInfo(self.konfig.zeitzone)
        self.jetzt, self.netz, self.schlafen, self.synchron = jetzt, netz, schlafen, synchron
        self.nutzer_liste = nutzer_liste or (lambda: nutzer_der_app(app))
        self.version_holen = version_holen
        self.zaehler, self.gestartet = Counter(), Counter()   # beendete und begonnene Läufe je Aufgabe
        self._laeuft, self._start, self._threads = {}, {}, []
        self._kurse_ziele = {}     # nur im Arbeitsspeicher: eine neue Fassung kann andere Papiere holen, die alte Liste darf nie weitergelten
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._datei = self.konfig.pfad / "zeitplan.json"
        self._stand = self._lesen()
        self._stand.setdefault("gestartet", self.jetzt())
        self._stand["gestartet"] = self.jetzt()
        self._aufgaben = {"eingang": self._eingang_lauf, "kurse": self._kurse_taeglich, "sicherung": self._sicherung,
                          "nachbewertung": self._nachbewertung, "herzschlag": self._herzschlag, "wartende": self._wartende,
                          "kurse_nachholen": self._kurse_nachholen}
        self._takt = {"eingang": self.e.eingang, "herzschlag": self.e.herzschlag, "wartende": WARTENDE_TAKT,
                      "kurse_nachholen": NACHHOLEN_TAKT}
        self._taeglich = {"kurse": self.e.kurse, "sicherung": self.e.sicherung, "nachbewertung": self.e.nachbewertung}
        self.melder = self._meldungen_einrichten(app)
        self.kurse_tag = app.state.kurse_tag = self._kurse_tag_einrichten(netz_tag)

    # --- Zustand ---
    def _lesen(self):
        try:
            return json.loads(self._datei.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _speichern(self):
        tmp = self._datei.with_name(self._datei.name + ".tmp")
        try:
            tmp.write_text(json.dumps(self._stand), encoding="utf-8")
            os.replace(tmp, self._datei)
        except OSError as e:
            log.warning("zeitplan zustand nicht gespeichert klasse=%s", type(e).__name__)

    def _setze(self, **felder):
        with self._lock:
            self._stand.update(felder)
            self._speichern()

    def _aufgabe(self, name):
        return self._stand.setdefault(name, {})

    # --- Takt ---
    def laeuft(self, name) -> bool:
        return self._laeuft.get(name, False)

    def _faellig(self, name, jetzt) -> bool:
        if name in self._takt:
            return jetzt - self._start.get(name, -1e18) >= self._takt[name]
        termin = letzter_termin(jetzt, self._taeglich[name], self.zone)
        with self._lock:
            a = self._aufgabe(name)
            if "fertig" not in a:        # allererster Start: nichts nachholen
                a["fertig"] = termin
                self._speichern()
            if a.get("termin") != termin and a.get("termin") is not None:
                a["versuche"], a["nicht_vor"] = 0, 0   # neuer Tag, neuer Anlauf
            return termin > a["fertig"] and jetzt >= a.get("nicht_vor", 0)

    def tick(self):
        """Startet jede fällige Aufgabe, die nicht schon läuft. Rückkehr sofort (außer synchron)."""
        jetzt = self.jetzt()
        for name in self._aufgaben:
            if self._laeuft.get(name):
                if jetzt - self._start.get(name, jetzt) > HAENGT_S and not self._stand.get(f"{name}_haengt"):
                    self._stand[f"{name}_haengt"] = True
                    log.error("zeitplan aufgabe=%s haengt seit %d s", name, jetzt - self._start[name])
                continue
            if self._faellig(name, jetzt):
                self._starten(name, jetzt)

    def _starten(self, name, jetzt):
        self._laeuft[name], self._start[name] = True, jetzt
        self.gestartet[name] += 1
        if self.synchron:
            self._rumpf(name)
            return
        t = threading.Thread(target=self._rumpf, args=(name,), name=f"zeitplan-{name}", daemon=True)
        self._threads = [x for x in self._threads if x.is_alive()] + [t]
        t.start()

    def _rumpf(self, name):
        start = time.monotonic()
        try:
            ergebnis = self._aufgaben[name]()
            if name not in ("herzschlag", "eingang", "meldungen", "meldungen_senden", "kurse_tag"):   # diese loggen selbst
                log.info("zeitplan aufgabe=%s ergebnis=%s dauer_s=%.1f", name, ergebnis, time.monotonic() - start)
        except Exception as e:   # eine Aufgabe darf den Zeitplan nie beenden
            log.error("zeitplan aufgabe=%s ergebnis=fehler klasse=%s", name, type(e).__name__)
            if name in self._taeglich:
                if self._gescheitert(name, "fehler", FEHLER_ABSTAND):
                    self._alle_gescheitert(name)
        finally:
            self.zaehler[name] += 1
            self._stand.pop(f"{name}_haengt", None)
            self._laeuft[name] = False

    def _gescheitert(self, name, ergebnis, abstand) -> bool:
        """Fehlschlag merken: wachsender Abstand bis zum nächsten Versuch; nach WIEDERHOLUNGEN den Termin abhaken. Die Wartezeit
        gilt auch danach weiter (für das Nachholen der Kurse). True: Das war der letzte Versuch dieses Termins."""
        with self._lock:
            a = self._aufgabe(name)
            termin = letzter_termin(self._start[name], self._taeglich[name], self.zone)
            versuche = a.get("versuche", 0)
            a.update(termin=termin, ergebnis=ergebnis, versuche=min(versuche + 1, WIEDERHOLUNGEN), nicht_vor=self.jetzt() + abstand * 2**versuche)
            if versuche >= WIEDERHOLUNGEN:
                a["fertig"] = termin
            if name == "sicherung":
                self._stand["sicherung_ok"] = False
            self._speichern()
        return versuche >= WIEDERHOLUNGEN

    def _erledigt(self, name, ergebnis="ok", ende=None):
        """Termin abhaken. ende: Zeitstempel des Abschlusses (für den Herzschlag)."""
        with self._lock:
            a = self._aufgabe(name)
            a.update(fertig=letzter_termin(self._start[name], self._taeglich[name], self.zone), ergebnis=ergebnis, versuche=0,
                     nicht_vor=0, zuletzt=ende or self.jetzt())
            a["termin"] = a["fertig"]
            self._speichern()

    def warten(self, name=None, sekunden=30):
        ende = time.monotonic() + sekunden
        for t in list(self._threads):
            if name and t.name != f"zeitplan-{name}":
                continue
            t.join(max(0, ende - time.monotonic()))

    def start(self):
        if self._thread:
            return
        self._thread = threading.Thread(target=self._schleife, name="zeitplan", daemon=True)
        self._thread.start()
        log.info("zeitplan gestartet")

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(5)

    def _schleife(self):
        while not self._stop.wait(TAKT):
            try:
                self.tick()
            except Exception as e:
                log.error("zeitplan tick klasse=%s", type(e).__name__)

    # --- Aufgaben ---
    def _je_konto(self, fn):
        """fn(nutzer) für jedes Konto; ein Fehler bei einem Konto lässt die anderen laufen. Gibt die Zahl der Fehler."""
        fehler = 0
        for n in self.nutzer_liste():
            try:
                with plaetze.fuer(n.id):
                    fn(n)
            except Exception as e:
                fehler += 1
                if (n.id, type(e).__name__) not in self._gemeldet:   # ein Dauerfehler soll das Log nicht jede Minute füllen
                    self._gemeldet.add((n.id, type(e).__name__))
                    log.error("zeitplan konto=%s klasse=%s%s", n.id, type(e).__name__, f" grund={e}" if isinstance(e, (db.NeuereDatenbank, db.NichtGeoeffnet)) else "")
        return fehler

    def _lauf_zeile(self, con, aufgabe, start, ergebnis, meldung=None):
        """Eine Zeile je Konto und Aufgabe, fortgeschrieben; ohne Datenstand (kein neuer Stand für den Browser)."""
        jetzt = dt.datetime.fromtimestamp(self.jetzt(), dt.UTC).strftime("%Y-%m-%dT%H:%M:%S")
        if con.execute("UPDATE lauf SET start = ?, ende = ?, ergebnis = ?, meldung = ? WHERE aufgabe = ?",
                       (start, jetzt, ergebnis, meldung, aufgabe)).rowcount == 0:
            con.execute("INSERT INTO lauf(aufgabe, start, ende, ergebnis, meldung) VALUES (?,?,?,?,?)", (aufgabe, start, jetzt, ergebnis, meldung))

    def _eingang(self, n=None):
        return (self._eingang_wurzel / n.id) if self._eingang_wurzel else n.ordner / "eingang"

    def abgewiesene(self, n) -> int:
        """Dateien, die der Eingang dieses Kontos beiseitegelegt hat (für GET /api/status)."""
        return ordner.abgewiesen(self._eingang(n))

    def _eingang_lauf(self):
        def konto(n):
            ein = self._eingang(n)
            start = dt.datetime.fromtimestamp(self.jetzt(), dt.UTC).strftime("%Y-%m-%dT%H:%M:%S")
            con = oeffne(self.app, n)  # vor mkdir: ein gelöschtes Konto bekommt keinen neuen Ordner
            sperre = schreibsperre(self.app, n)
            vorher = self._stand.get("eingang_versuche", {}).get(n.id, {})       # nur Prüfsummen, auch nach einem Neustart
            versuche = dict(vorher)
            try:
                ein.mkdir(mode=0o700, parents=True, exist_ok=True)
                try:
                    r = ordner.lauf(con, ein, belege(n), sperre=sperre, versuche=versuche)  # liest ohne Sperre, übernimmt mit
                except Exception:
                    with sperre:
                        self._lauf_zeile(con, "eingang", start, "fehler")
                    raise
                with sperre:
                    self._lauf_zeile(con, "eingang", start, "ok", json.dumps(r["summen"]) if r else None)
            finally:
                con.close()
                if versuche != vorher:
                    andere = {k: w for k, w in self._stand.get("eingang_versuche", {}).items() if k != n.id}
                    self._setze(eingang_versuche={**andere, **({n.id: versuche} if versuche else {})})
        return "fehler" if self._je_konto(konto) else "ok"

    def _version_pruefen(self):
        """Höchstens einmal je Termin des Kurslaufs, auch wenn dieser wiederholt wird; vor ihm, damit sein Scheitern nichts ändert."""
        termin = letzter_termin(self._start["kurse"], self.e.kurse, self.zone)
        if self._stand.get("version_termin") == termin:
            return
        self._setze_stand("version_termin", termin)
        version.pruefen(self.app.state.konten, self.konfig, self.jetzt(), self.version_holen)

    def _kurse_taeglich(self):
        self._version_pruefen()
        erg = self._kurse()
        if self.kurse_tag is not None and erg != "429":       # abgelehnt: der Lauf kommt noch einmal
            self.kurse_tag.abend(letzter_termin(self._start["kurse"], self.e.kurse, self.zone))
        return erg

    def _kurse(self):
        self._setze(kurse_letzter=self.jetzt())
        cons, nutzer = [], []

        def oeffnen(n):
            cons.append(oeffne(self.app, n))
            nutzer.append(n)
        nicht_offen = self._je_konto(oeffnen)
        von = {id(c): n for c, n in zip(cons, nutzer)}

        def schreiben(con, fn):
            with schreibsperre(self.app, von[id(con)]):
                return db.schreibe(con, fn)
        try:
            erg = quellen.lauf_alle(cons, self.netz, schlafen=self.schlafen, schreiben=schreiben, namen=[n.id for n in nutzer])
            for c, n in zip(cons, nutzer):
                try:
                    with schreibsperre(self.app, n):
                        annahme.wartende(c)
                except Exception as e:
                    log.error("zeitplan wartende konto=%s klasse=%s", n.id, type(e).__name__)
        finally:
            for c in cons:
                c.close()
        ergebnisse = {str(n.id): e.get("ergebnis") for n, e in zip(nutzer, erg)}
        sperre429 = any(e["abgebrochen"] == "429" for e in erg)
        jetzt = self.jetzt()
        fehler = nicht_offen or any(e["ergebnis"] == "fehler" for e in erg)
        nichts_zu_holen = not any(e["papiere"] or e["fehlgeschlagen"] or e["ausgelassen"] for e in erg)
        if not fehler and (nichts_zu_holen or any(e["papiere"] for e in erg)):
            self._setze_stand("kurse_erfolg", jetzt)
        if sperre429:
            letzter = self._gescheitert("kurse", "429", self.e.wiederholung)
            self._melden("kurse", ergebnisse if letzter else {})      # angestoßen wird immer: einige Kurse können neu sein
            return "429"
        self._melden("kurse", ergebnisse)
        self._erledigt("kurse", "fehler" if fehler else "ok")
        return "fehler" if fehler else "ok"

    def _kurse_nachholen(self):
        """Kurslauf außer der Reihe, wenn ein Konto Papiere mit Bestand ohne jeden Kurs hat und sein Nachlauf fertig ist
        (nach dem ersten Import gibt es sonst bis zum Abend keine Kurse und keine Splitvorschläge). Abstand zwischen zwei
        Läufen: LOTWISE_KURSE_NACHHOLEN_SEKUNDEN; je Papier höchstens NACHHOLEN_VERSUCHE Mal (z. B. Symbol bei Yahoo unbekannt)."""
        jetzt = self.jetzt()
        with self._lock:
            gesperrt = jetzt < self._aufgabe("kurse").get("nicht_vor", 0)     # die Quelle hat abgelehnt: auch hier warten
        if gesperrt or self.laeuft("kurse") or jetzt - self._stand.get("kurse_letzter", -1e18) < self.e.nachholen:
            return "wartet"
        heute = dt.datetime.fromtimestamp(jetzt, self.zone).date()
        versuche = self._stand.setdefault("kurse_nachholen", {})
        ziele_je = self._kurse_ziele     # je Konto: Merkmal des Stands und die Papiere, die geholt werden
        neu = {}

        def offene(n):
            con = oeffne(self.app, n)
            try:
                if db.einstellung(con, "wartende_bis", None):
                    return                                    # erst wenn der Nachlauf fertig ist
                merkmal = list(con.execute("""SELECT (SELECT coalesce(max(id), 0) FROM buchung), (SELECT count(*) FROM buchung WHERE aktiv = 1),
                                                     (SELECT count(*) FROM papier WHERE kursquelle = 'yahoo' AND symbol IS NOT NULL)""").fetchone())
                alt = ziele_je.get(str(n.id))
                if alt and alt["merkmal"] == merkmal:
                    ids = alt["ids"]                          # Bestand unverändert: die Ableitung nicht jede Minute neu
                else:
                    ziele, _ = quellen._ziele(con, heute)
                    ids = [p["id"] for p in ziele if not (p["ist_index"] or p.get("neu_holen"))]
                    with self._lock:
                        ziele_je[str(n.id)] = {"merkmal": merkmal, "ids": ids}
                ohne = [pid for pid in ids
                        if not con.execute("SELECT 1 FROM kurs WHERE papier_id = ? AND quelle = 'yahoo' LIMIT 1", (pid,)).fetchone()]
                je = versuche.get(str(n.id), {})
                ohne += [pid for pid in nachziehen.offene(con) if pid not in ohne]      # von selbst angelegt, das Kurssymbol fehlt noch
                offen = [pid for pid in ohne if je.get(str(pid), 0) < NACHHOLEN_VERSUCHE]
                if offen:
                    neu[str(n.id)] = offen
            finally:
                con.close()
        self._je_konto(offene)
        if not neu:
            return "nichts"
        with self._lock:
            for konto, pids in neu.items():
                je = versuche.setdefault(konto, {})
                for pid in pids:
                    je[str(pid)] = je.get(str(pid), 0) + 1
            self._stand["kurse_letzter"] = jetzt
            self._speichern()
        self._laeuft["kurse"], self._start["kurse"] = True, jetzt
        self.gestartet["kurse"] += 1
        try:
            ergebnis = self._kurse()
            if ergebnis == "429":        # nichts versucht außer anzuklopfen: die Versuche der Papiere bleiben
                with self._lock:
                    for konto, pids in neu.items():
                        for pid in pids:
                            versuche[konto][str(pid)] -= 1
                    self._speichern()
            return ergebnis
        finally:
            self.zaehler["kurse"] += 1
            self._laeuft["kurse"] = False

    def nachholen_stand(self, konto, con):
        """Für GET /api/status: {"mit_kurs", "gesamt", "laeuft": True}, solange für dieses Konto noch Kurse nachgeholt werden
        (Papiere mit Bestand ohne Kurs, weniger als NACHHOLEN_VERSUCHE Versuche), sonst None."""
        with self._lock:
            ids = list((self._kurse_ziele.get(str(konto)) or {}).get("ids") or [])
            je = dict(self._stand.get("kurse_nachholen", {}).get(str(konto)) or {})
        if not ids:
            return None
        platz = ",".join("?" * len(ids))
        mit = {r[0] for r in con.execute(f"SELECT DISTINCT papier_id FROM kurs WHERE quelle = 'yahoo' AND papier_id IN ({platz})", ids)}
        offen = [pid for pid in ids if pid not in mit and je.get(str(pid), 0) < NACHHOLEN_VERSUCHE]
        return {"mit_kurs": len(mit), "gesamt": len(ids), "laeuft": True} if offen else None

    def _setze_stand(self, schluessel, wert):
        with self._lock:
            self._stand[schluessel] = wert
            self._speichern()

    def _sicherung(self):
        erg = sicherung.sichern(self.konfig.pfad, dt.datetime.fromtimestamp(self.jetzt(), self.zone).replace(tzinfo=None))
        ok = bool(erg) and all(e["ergebnis"] == "ok" for e in erg) or not erg
        if not ok:
            if self._gescheitert("sicherung", "fehler", FEHLER_ABSTAND):
                self._melden("sicherung", erg)
            return "fehler"
        self._erledigt("sicherung")
        self._setze_stand("sicherung_ok", True)
        return "ok"

    def _nachbewertung(self):
        start = dt.datetime.fromtimestamp(self.jetzt(), dt.UTC).strftime("%Y-%m-%dT%H:%M:%S")

        def konto(n):
            con = oeffne(self.app, n)
            try:
                with schreibsperre(self.app, n):
                    db.schreibe(con, lambda c: self._lauf_zeile(c, "nachbewertung", start, "ok"))
            finally:
                con.close()
        fehler = self._je_konto(konto)
        self._erledigt("nachbewertung", "fehler" if fehler else "ok")
        return "fehler" if fehler else "ok"

    def _wartende(self):
        def konto(n):
            con = oeffne(self.app, n)
            try:
                fehler = self._nach_update_pruefen(n, con)      # hält die wartenden Belege nicht auf; gemeldet wird er danach
                if db.einstellung(con, "wartende_bis", None):
                    annahme.wartende(con, abschnitt="auto", sperre=lambda: schreibsperre(self.app, n), konto=n.id)
                nachtragen.nachlesen(con, belege(n), sperre=lambda: schreibsperre(self.app, n), konto=n.id, budget=NACHLESEN_S)
                if fehler is not None:
                    raise fehler
            finally:
                con.close()
        gescheitert = self._je_konto(konto)
        stoerungen.nur(self.app, {n.id for n in self.nutzer_liste()})
        return "fehler" if gescheitert else "ok"

    def _nach_update_pruefen(self, n, con):
        """Neuprüfung und Nachtragen der Kontobewegungen, wenn fällig; gibt den Fehler oder None. Ein Fehlschlag steht in `lauf` (GET
        /api/status: warnung) und in den Störungen; wiederholt wird mit wachsendem Abstand, denn jeder Versuch schreibt."""
        versuche, nicht_vor = self._nach_update.get(n.id, (0, 0))
        if self.jetzt() < nicht_vor:
            return None
        start = dt.datetime.fromtimestamp(self.jetzt(), dt.UTC).strftime("%Y-%m-%dT%H:%M:%S")
        sperre = lambda: schreibsperre(self.app, n)   # noqa: E731
        try:
            nachpruefung.lauf(con, sperre=sperre, ordner=belege(n))
            nachtragen.lauf(con, sperre=sperre, konto=n.id)
        except Exception as e:
            self._nach_update[n.id] = (versuche + 1, self.jetzt() + min(NACH_UPDATE_ABSTAND * 2**versuche, NACH_UPDATE_HOECHSTENS))
            stoerungen.merken(self.app, n, "neupruefung")
            with contextlib.suppress(sqlite3.Error), sperre():   # z. B. Speicher voll: Hinweis und Herzschlag bleiben
                self._lauf_zeile(con, "neupruefung", start, "fehler")
            return e
        self._nach_update.pop(n.id, None)
        stoerungen.weg(self.app, n)
        if con.execute("SELECT 1 FROM lauf WHERE aufgabe = 'neupruefung' AND ergebnis = 'fehler'").fetchone():
            with sperre():
                self._lauf_zeile(con, "neupruefung", start, "ok")
        return None

    # --- Meldungen (lotwise/meldungen/melder.py) ---
    def _meldungen_einrichten(self, app):
        if self.env.get("LOTWISE_MELDUNGEN", "an").strip().lower() == "aus":
            return None
        termine = _zeit(self.env, "LOTWISE_ZEIT_MELDUNGEN_TERMINE", "08:00")
        from lotwise.meldungen import melder
        m = getattr(app.state, "meldungen", None) or melder.Melder(app, env=self.env, jetzt=self.jetzt, nutzer_liste=self.nutzer_liste)
        app.state.meldungen = m
        self._aufgaben.update(meldungen=m.lauf, meldungen_senden=m.senden_lauf, meldungen_termine=self._meldungen_termine)
        self._takt.update(meldungen=60, meldungen_senden=60)
        self._taeglich["meldungen_termine"] = termine
        return m

    def _kurse_tag_einrichten(self, netz):
        if self.melder is None:
            return None
        from lotwise.kurse.tag import deutsche_boerse, lauf
        t = lauf.Tageskurse(self.melder, netz or deutsche_boerse.oeffnen, quelle=deutsche_boerse, schlafen=self.schlafen)
        if not t.erlaubt:
            return None
        self._aufgaben["kurse_tag"], self._takt["kurse_tag"] = t.lauf, t.takt
        return t

    def _meldungen_termine(self):
        erg = self.melder.termine()
        if erg == "ok":
            self._erledigt("meldungen_termine")
        else:                                                 # ein zweiter Lauf am selben Tag meldet nichts doppelt
            self._gescheitert("meldungen_termine", erg, FEHLER_ABSTAND)
        return erg

    def _alle_gescheitert(self, name):
        """Der ganze Lauf brach ab, auch beim letzten Versuch: Er ist für jedes Konto gescheitert."""
        if name == "kurse":
            self._melden("kurse", {str(n.id): "fehler" for n in self.nutzer_liste()})
        elif name == "sicherung":
            self._melden("sicherung", [{"ziel": f"nutzer-{n.id}", "ergebnis": "fehler"} for n in self.nutzer_liste()])

    def _melden(self, grund, ergebnis):
        """Anstoß nach Kurslauf bzw. Sicherung: der nächste Lauf von meldungen wertet sofort aus. Darf nie stören."""
        if self.melder is None:
            return
        try:
            if grund == "kurse":
                self.melder.kurslauf_ergebnis = ergebnis
            else:
                self.melder.sicherung_ergebnis = ergebnis
            self.melder.anstossen(grund)
        except Exception as e:
            log.error("zeitplan meldungen anstoss klasse=%s", type(e).__name__)

    def _herzschlag(self):
        if herzschlag.url(self.env) is None:
            return "aus"
        jetzt = self.jetzt()
        with self._lock:
            s = self._stand
            z = {"gestartet": s["gestartet"], "kurse": s.get("kurse_erfolg"), "sicherung": s.get("sicherung", {}).get("zuletzt"),
                 "sicherung_ok": s.get("sicherung_ok", True)}
        z["stoerungen"] = stoerungen.arten(self.app)
        z["schreibbar"] = os.access(self.konfig.pfad, os.W_OK)
        z["eingang_ok"] = all(os.access(self._eingang(n), os.R_OK) for n in self.nutzer_liste() if self._eingang(n).exists())
        frei = shutil.disk_usage(self.konfig.pfad).free
        status, text = herzschlag.bewerten(z, jetzt, frei)
        herzschlag.senden_wenn_eingestellt(self.env, status, text)
        return status


def anbinden(app, env=None) -> Zeitplan:
    """Hängt den Zeitplan an den Lebenslauf der App: startet mit ihr, hält mit ihr an. Wirft ValueError bei falschen Einstellungen."""
    from contextlib import asynccontextmanager
    plan = Zeitplan(app, env=env)
    alt = app.router.lifespan_context

    @asynccontextmanager
    async def lebenslauf(a):
        async with alt(a) as zustand:
            plan.start()
            try:
                yield zustand
            finally:
                plan.stop()
    app.router.lifespan_context = lebenslauf
    app.state.zeitplan = plan
    return plan

"""Melder: Auswertung und Versand im Zeitplan, je Konto, ohne Last für die Schreibwege.

Aufgaben (betrieb/zeitplan.py):
  meldungen         jede Minute: je Konto mit meldungen.sqlite den Datenstand lesen; geändert und seit RUHE_S ruhig, oder
                    nach Kurslauf/Sicherung angestoßen: auswerten(nutzer); dazu jedes Konto, auch ohne die Datei: selbst_melden
  meldungen_senden  jede Minute: fällige Anlässe je Meldeweg bündeln und senden, Wiederholungen
  meldungen_termine täglich (LOTWISE_ZEIT_MELDUNGEN_TERMINE, 08:00): Termine auswerten, Verlauf aufräumen
Auswerten liest die depot.sqlite über eine eigene Verbindung (vorher vorrang.warten: Leser gehen vor), nie unter der
Schreibsperre, und schreibt Zustände und Anlässe in einer Transaktion der meldungen.sqlite unter deren eigener Sperre.
Versand: vor dem Senden `sendet` (eigene Transaktion), danach `gesendet`, `fehler` oder ein neuer Versuch; die Sperre ist
während des Sendens frei. Findet der erste Lauf nach dem Start eine Sendung in `sendet`, wird sie `unklar`, nie wiederholt;
ebenso eine Sendung, die hinausging und auf die keine Antwort kam (Fehlerklasse Unklar). Letzteres zählt
für die Störung mit. Ist die Liste erlaubter Server unlesbar, warten Sendungen an eigene Server, ohne als Versuch zu zählen.
Zurückgespielter Stand (_zurueckgespielt): Was darin wartet, verfällt, und die nächste Auswertung setzt nur den Grundstand
neu. Erkannt wird er an der Herkunft, die jede meldungen.sqlite nennt: Die nächtliche Kopie trägt eine eigene, und die Marke
(MARKE) hat nach dem Zurückspielen des ganzen Volumes eine andere Zeit im Dateisystem (ctime: tar und cp stellen sie nicht
wieder her). Ein Datenstand kleiner als der ausgewertete heißt: nur das Depot ist alt. Nach einem Gesamtexport ruft die Route.
Dateien: <LOTWISE_PFAD>/meldungen.json nur mit dem Lebenszeichen; die Liste erlaubter Server liegt getrennt (serverliste.py).
Log: nur Aufgabe, Ergebnis, Anzahl, Fehlerklasse."""
import datetime as dt
import json
import logging
import os
import socket
import threading
import time
import zoneinfo
from dataclasses import dataclass, field

from lotwise import db as depot_db, vorrang
from lotwise.kern.buchen import Fehler, NichtGefunden, Ungueltig
from lotwise.meldungen import bote as bote_modul, dateien, db as mdb, dienste, geheim, serverliste, texte, zustellung
from lotwise.meldungen.regeln import zustand_der_schwelle

log = logging.getLogger("lotwise.meldungen")
LANGSAM_S, LANGSAM_PAUSE_S = 2, 300      # dauert eine Auswertung länger, folgt die nächste ohne Anstoß erst nach der Pause
RECHNER_S = 600                          # so lange bleiben die Kennzahlen eines Kontos höchstens im Speicher
RUHE_S = 60                              # so lange muss der Datenstand ruhig sein, bevor ausgewertet wird
AUSFALL_S = 900                          # längere Lücke im Lebenszeichen: Lotwise war aus
WIEDERHOLUNG_MIN = (1, 5, 15, 60)        # Abstand der Wiederholungen nach einem Fehlschlag
STOERUNG_FOLGE = 5                       # so viele Sendungen in Folge ohne Erfolg: Meldeweg gestört
STOERUNG_WENIGER, STOERUNG_S = 3, 24 * 3600   # oder so viele, wenn die Folge schon so lange dauert
STOERUNG_LUECKE_S = 48 * 3600            # liegt mehr dazwischen, gehören zwei Fehlschläge nicht zusammen: die Folge beginnt neu
TEST_ABSTAND_S = 60                      # höchstens eine Testmeldung je Minute und Meldeweg
NACHGEHOLT_S = 24 * 3600                 # wartete schon vor einem Ausfall und ist älter: eine Nachricht „während der Pause“
TERMIN_TAGE = 7                          # verpasste Termine bis so alt gehen „verspätet“ hinaus, ältere nur in den Verlauf
MAX_SERVER = 50                          # Einträge der Liste erlaubter Server
MARKE = "meldungen.marke"                # einmal geschriebene Datei; ihre ctime kennzeichnet dieses Volume
NICHT_WIEDERHOLEN = ("ZielNichtErlaubt", "Zugangsdaten", "Umgeleitet")


class ZuOft(Fehler):
    code, status = "zu_oft", 429


@dataclass
class Anlass:
    schluessel: str
    fakten: dict = field(default_factory=dict)
    termin: dt.date | None = None        # Termine: Tag, für den der Anlass gilt (verspätet, ausgelassen)
    zaehlt: bool = False                 # Schwellenregel: erhöht ausloesungen


@dataclass
class Pruefung:
    anlaesse: list = field(default_factory=list)
    zustand: str | None = None           # neuer Zustand der Regel (scharf, ausgeloest, ruht, verwaist)
    letzter_wert: float | None = None
    merk: dict = field(default_factory=dict)   # was die Regel sich dazu merkt (bis, still)


@dataclass(frozen=True)
class Ausloeser:
    gruppe: str
    pruefe: object                       # pruefe(depot_con, regel: dict, kontext) -> list[Anlass] | Pruefung
    grundstand: object = None            # grundstand(depot_con, regel, kontext) -> list[Anlass] beim Anlegen
    wann: str = "aenderung"              # aenderung (Datenstand, Anstoß) | termine (täglich)
    einmalig: bool = False               # Schwellenregel, deren Anlässe zählen: kann nach der ersten Meldung erledigt sein
    nach_nachlauf: bool = False          # wartet, solange wartende Belege laufen oder die Neuprüfung fällig ist
    ziele: tuple = ("alle",)             # wofür es die Regel gibt: alle | depot (ID) | papier (ISIN) | kauf (Buchungs-ID)
    einrichten: object = None            # einrichten(depot_con, ziel_id, parameter, kontext) -> (ziel_id, parameter): prüft und ergänzt
    beispiel: object = None              # beispiel(parameter, heute) -> Fakten für die Vorschau
    tagsueber: object = None             # tagsueber(depot_con, regel, kontext, kurs) -> Pruefung | None (nichts ändern): mit einem Kurs tagsüber


def aktiv(regel, jetzt) -> bool:
    """Prüft diese Regel gerade tagsüber? Scharf oder ausgelöst, auch nach einer Pause, die vorbei ist."""
    vorbei = regel["zustand"] == "pausiert" and regel["pause_bis"] and regel["pause_bis"] <= jetzt
    return (regel["zustand_vor"] or "scharf" if vorbei else regel["zustand"]) in ("scharf", "ausgeloest")


AUSLOESER = {}                           # art -> Ausloeser; die Auslöser-Module tragen sich ein


@dataclass
class Kontext:
    nutzer: object
    jetzt: dt.datetime                   # UTC
    zone: object
    datenstand: int
    wartende: bool = False               # Nachlauf wartender Belege läuft: Gruppe Daten wartet
    nach_update: bool = False            # erste Auswertung nach einer Neuprüfung (neue Regelfassung)
    grund: str | None = None             # kurse | sicherung | termine | None
    melder: object = None
    merk: dict = field(default_factory=dict)   # was mehrere Regeln derselben Auswertung brauchen (Bestand, Kurse)
    ziel: str = "alle"                   # beim Anlegen einer Regel: worauf sie sich bezieht (für einrichten)
    nur_grundstand: bool = False         # erste Auswertung nach dem Zurückspielen: nichts melden, nur merken, was es gibt

    @property
    def heute(self):
        return self.jetzt.astimezone(self.zone).date()


def weg_anlegen(con, konto_id, schluessel, dienst, adresse, name, stufe, jetzt):
    """Meldeweg mit verschlüsselter Adresse; gibt die ID. Die Adresse muss vorher geprüft sein (bote.pruefen)."""
    wid = con.execute("INSERT INTO meldeweg(name, dienst, anzeige, stufe, angelegt) VALUES (?, ?, ?, ?, ?)",
                      (name, dienst, geheim.anzeige(dienst, adresse), stufe, jetzt)).lastrowid
    con.execute("UPDATE meldeweg SET adresse = ? WHERE id = ?",
                (geheim.verschluesseln(schluessel, adresse, geheim.kennung(konto_id, wid)), wid))
    return wid


def weg_adresse(schluessel, konto_id, weg) -> str | None:
    return geheim.entschluesseln(schluessel, weg["adresse"], geheim.kennung(konto_id, weg["id"]))


class Melder:
    def __init__(self, app, *, env=None, jetzt=time.time, bote=None, nutzer_liste=None, gesperrt=None,
                 aufloesen=socket.getaddrinfo, warten=vorrang.warten):
        self.app = app
        self.env = dict(os.environ if env is None else env)
        self.aus = self.env.get("LOTWISE_MELDUNGEN", "an").strip().lower() == "aus"
        self.trocken = self.env.get("LOTWISE_MELDUNGEN_TROCKEN", "0") == "1"
        konfig = app.state.konfig
        self.pfad, self.basis = konfig.pfad, konfig.basis_url
        self.zone = zoneinfo.ZoneInfo(konfig.zeitzone)
        self.uhr, self.warten = jetzt, warten
        self.env_server = bote_modul.server_liste(self.env.get("LOTWISE_MELDUNG_SERVER", ""))
        if self.env.get("LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI") and not self.aus:
            geheim.schluessel(self.env, self.pfad)          # eine genannte, fehlende Datei hält den Start an
        self.serverliste = serverliste.Serverliste(self.pfad)
        self.bote = bote or bote_modul.Bote(self.trocken, erlaubte=self.erlaubte_server, aufloesen=aufloesen,
                                            liste_unlesbar=self.liste_unlesbar)
        self.aufloesen = aufloesen
        if nutzer_liste is None:
            from lotwise.betrieb.zeitplan import nutzer_der_app
            nutzer_liste = lambda: nutzer_der_app(app)      # noqa: E731
        self.nutzer_liste = nutzer_liste
        self._gesperrt = gesperrt or self._gesperrt_aus_konten
        self._datei = self.pfad / "meldungen.json"
        zuletzt, pause = self._zuletzt()
        self.ausfall = (zuletzt, self.uhr()) if zuletzt and self.uhr() - zuletzt > AUSFALL_S else None
        self.pause = self.ausfall or pause                  # letzter Ausfall, auch über einen weiteren Neustart gemerkt
        self.herkunft = None if self.aus else self._herkunft_lesen()
        self._ausfall_offen = set()                         # Konten, deren erste Auswertung den Ausfall noch vermerkt
        self._dauer = {}                                    # konto -> (Ende, Dauer) der letzten Auswertung
        self._rechner, self._rechner_sperre = None, threading.Lock()      # (Konto, Datenstand, Tag), Kennzahlen, seit
        self._auswerte_sperren = {}                         # konto -> Sperre: nie zwei Auswertungen eines Kontos zugleich
        self._gesehen = {}                                  # konto -> (datenstand, seit)
        self._selbst_gesehen = {}                           # konto -> (datenstand, seit, erledigt), für selbst_melden
        self._angestossen = {}                              # konto oder "*" (alle) -> {Grund: Marke dieses Anstoßes}
        self._anstoss_sperre = threading.Lock()
        self._unklar_erledigt = False
        self.sicherung_ergebnis = {}                        # konto -> ok | fehler; "konten" -> ok | fehler
        self.kurslauf_ergebnis = None

    # --- Hilfen ---
    def jetzt(self) -> dt.datetime:
        return dt.datetime.fromtimestamp(self.uhr(), dt.UTC)

    def jetzt_text(self) -> str:
        return mdb.jetzt_utc(self.uhr())

    def schluessel(self) -> bytes:
        return geheim.schluessel(self.env, self.pfad)

    def _zuletzt(self):
        """(letztes Lebenszeichen, letzter Ausfall (von, bis)) in Sekunden seit 1970, sonst None."""
        def zahl(x):
            return isinstance(x, (int, float)) and not isinstance(x, bool)
        try:
            d = json.loads(self._datei.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, None
        d = d if isinstance(d, dict) else {}
        z, p = d.get("zuletzt"), d.get("pause")
        return z if zahl(z) else None, tuple(p) if isinstance(p, list) and len(p) == 2 and all(map(zahl, p)) else None

    def _herkunft_lesen(self) -> str | None:
        datei = self.pfad / MARKE
        try:
            if not datei.exists():
                dateien.schreibe_ganz(datei, b"Kennzeichnet dieses Volume fuer die Meldungen; nicht aendern.\n")
            return str(datei.stat().st_ctime_ns)
        except OSError as e:
            log.warning("meldungen marke nicht lesbar klasse=%s", type(e).__name__)
            return None

    def _herkunft_pruefen(self, c, stand):
        """Vor jeder Auswertung und jedem Versand: Ist dieser Stand zurückgespielt? stand: Datenstand des Depots."""
        herkunft, ausgewertet = mdb.wert(c, "herkunft"), mdb.wert(c, "datenstand")
        if herkunft == "sicherung" or (self.herkunft and herkunft not in (None, self.herkunft)) or (ausgewertet is not None and stand < ausgewertet):
            self._zuruecksetzen(c)
        elif self.herkunft and herkunft is None:
            mdb.setze_einstellung(c, "herkunft", self.herkunft)

    def _zuruecksetzen(self, c):
        mdb.verfallen(c, "Zurueckgespielt")
        mdb.setze_einstellung(c, "herkunft", self.herkunft)
        mdb.setze_einstellung(c, "neuer_grundstand", True)
        mdb.setze_einstellung(c, "datenstand", None)
        mdb.kurse_tag_vergessen(c)

    def zurueckgespielt(self, n):
        """Nach dem Einspielen eines Gesamtexports (Route, nach dem Schreiben)."""
        if (n.ordner / mdb.DATEI).is_file():
            mcon = mdb.oeffnen(n)
            try:
                with mdb.sperre(self.app, n):
                    mdb.schreibe(mcon, self._zuruecksetzen)
            finally:
                mcon.close()

    def _datenstand(self, n):
        from lotwise.web.app import oeffne
        dcon = oeffne(self.app, n)
        try:
            return depot_db.datenstand(dcon)
        finally:
            dcon.close()

    def _lebenszeichen(self):
        tmp = self._datei.with_name(self._datei.name + ".tmp")
        try:
            tmp.write_text(json.dumps({"zuletzt": self.uhr(), **({"pause": self.pause} if self.pause else {})}), encoding="utf-8")
            os.replace(tmp, self._datei)
        except OSError as e:
            log.warning("meldungen zustand nicht gespeichert klasse=%s", type(e).__name__)

    def erlaubte_server(self) -> list[str]:
        """LOTWISE_MELDUNG_SERVER und die Liste des Verwalters in der App."""
        return list(dict.fromkeys(self.env_server + self.server_der_app()))

    def server_der_app(self) -> list[str]:
        return self.serverliste.liste()

    def liste_unlesbar(self) -> bool:
        return self.serverliste.unlesbar()

    def setze_server(self, liste):
        self.serverliste.aendern(lambda alt: liste)

    def server_erlauben(self, eintrag):
        """Einen Eintrag ergänzen, ohne die übrigen anzufassen. Gibt es ihn schon, kommen nur seine Angaben (ohne-tls,
        zertifikat-ungeprueft) dazu; wegnehmen lassen sie sich nur in der Liste."""
        neu = dienste.eintrag(eintrag)

        def ergaenzen(alt):
            aus = []
            da = False
            for text in alt:
                e = dienste.eintrag(text)
                if e and e[:3] == neu[:3]:
                    da = True
                    text = dienste.eintrag_text(*e[:3], e.ohne_tls or neu.ohne_tls, e.ungeprueft or neu.ungeprueft)
                aus.append(text)
            if da:
                return aus
            if len(alt) >= MAX_SERVER:
                raise Ungueltig(f"Höchstens {MAX_SERVER} erlaubte Server.", felder={"server": "zu_viele"})
            return [*alt, dienste.eintrag_text(*neu)]
        self.serverliste.aendern(ergaenzen)

    def ist_verwalter(self, n) -> bool:
        """Jetzt, nicht beim Anmelden: aus der Kontenverwaltung, wenn es eine gibt."""
        k = getattr(self.app.state, "konten", None)
        return bool(n.verwalter if k is None or not str(n.id).isdigit() else k.ist_verwalter(int(n.id)))

    def _gesperrt_aus_konten(self):
        k = getattr(self.app.state, "konten", None)
        return {str(x["id"]) for x in k.liste() if x.get("gesperrt")} if k is not None else set()

    def _konten(self):
        """Konten mit meldungen.sqlite, ohne gesperrte. Ohne Datei hat ein Konto nichts eingerichtet: kein Öffnen, keine Datei."""
        gesperrt = self._gesperrt()
        return [n for n in self.nutzer_liste() if str(n.id) not in gesperrt and (n.ordner / mdb.DATEI).is_file()]

    def _je_konto(self, fn, konten=None):
        fehler = 0
        for n in self._konten() if konten is None else konten:
            try:
                fn(n)
            except Exception as e:
                fehler += 1
                log.error("meldungen konto=%s klasse=%s", n.id, type(e).__name__)
        return fehler

    def anstossen(self, grund, konten=None):
        """Nach Kurslauf oder Sicherung: beim nächsten Lauf auswerten, ohne auf Ruhe zu warten
        (nur Belege, Fragen und Abgleich warten sie ab). Mehrere Gründe stehen
        nebeneinander; jeder bleibt je Konto stehen, bis eine Auswertung dafür gelungen ist."""
        marke = object()
        with self._anstoss_sperre:
            for k in konten or ["*"]:
                self._angestossen.setdefault(str(k), {})[grund] = marke

    def _anstoesse_verteilen(self):
        """Aus „alle Konten“ je Konto einen eigenen Anstoß machen."""
        konten = [str(n.id) for n in self._konten()]
        with self._anstoss_sperre:
            for grund, marke in self._angestossen.pop("*", {}).items():
                for k in konten:
                    self._angestossen.setdefault(k, {})[grund] = marke

    def _angestossen_fuer(self, n):
        with self._anstoss_sperre:
            return list(self._angestossen.get(str(n.id), {}).items())

    def _anstoss_erledigt(self, n, grund, marke):
        with self._anstoss_sperre:
            offen = self._angestossen.get(str(n.id), {})
            if offen.get(grund) is marke:                     # kam während der Auswertung ein neuer, bleibt er stehen
                del offen[grund]

    # --- Auswertung ---
    def rechner(self, dcon, k):
        """Kennzahlen des Kontos wie in der Oberfläche; einmal je Datenstand und Tag gerechnet, auch für die Vorschau beim Tippen."""
        from lotwise.ausgabe import kennzahlen
        schluessel = (k.nutzer.id, k.datenstand, k.heute)
        with self._rechner_sperre:                            # wer gleichzeitig fragt, wartet auf dasselbe Ergebnis
            if self._rechner is None or self._rechner[0] != schluessel:
                self._rechner = schluessel, kennzahlen.rechner(dcon, k.heute.isoformat()), self.uhr()
            return self._rechner[1]

    def lauf(self) -> str:
        """Aufgabe meldungen."""
        self._lebenszeichen()
        self._anstoesse_verteilen()
        jetzt = self.uhr()
        with self._rechner_sperre:
            if self._rechner and jetzt - self._rechner[2] > RECHNER_S:
                self._rechner = None
        zaehler = {"anlaesse": 0}

        def konto(n):
            stand = self._datenstand(n)
            mcon = mdb.oeffnen(n)
            try:
                with mdb.sperre(self.app, n):
                    mdb.schreibe(mcon, lambda c: self._herkunft_pruefen(c, stand))
                ausgewertet = mdb.wert(mcon, "datenstand")
            finally:
                mcon.close()
            erst = n.id not in self._gesehen                  # erster Blick nach dem Start: was offen ist, gleich nachholen
            if erst or self._gesehen[n.id][0] != stand:
                self._gesehen[n.id] = (stand, jetzt)
            ruhig = erst or jetzt - self._gesehen[n.id][1] >= RUHE_S
            gruende = self._angestossen_fuer(n)
            for grund, marke in gruende or ([(None, None)] if ausgewertet != stand and ruhig else []):
                ende, dauer = self._dauer.get(n.id, (0, 0))
                if grund is None and dauer > LANGSAM_S and jetzt - ende < LANGSAM_PAUSE_S:
                    continue                                  # der Datenstand bleibt unausgewertet, bis die Pause vorbei ist
                beginn = self.uhr()
                neu, gescheitert = self._auswerten(n, grund, ruhig)
                self._dauer[n.id] = (self.uhr(), self.uhr() - beginn)
                zaehler["anlaesse"] += neu
                if grund and not gescheitert:
                    self._anstoss_erledigt(n, grund, marke)
        gesperrt = self._gesperrt()

        def selbst(n):
            zaehler["anlaesse"] += self.selbst_melden(n)
        fehler = self._je_konto(selbst, [n for n in self.nutzer_liste() if str(n.id) not in gesperrt]) + self._je_konto(konto)
        if zaehler["anlaesse"]:
            log.info("meldungen auswertung anlaesse=%d", zaehler["anlaesse"])
        return "fehler" if fehler else "ok"

    def auswerten(self, n, grund=None) -> int:
        """Alle Regeln eines Kontos einmal prüfen; gibt die Zahl neuer Anlässe."""
        return self._auswerten(n, grund)[0]

    def _auswerte_sperre(self, n):
        return self._auswerte_sperren.setdefault(n.id, threading.Lock())

    def auswerten_tagsueber(self, n, kurse, spruenge=None) -> int:
        """Nur die Kursregeln der Papiere in kurse ({ISIN: Kurs, siehe ausloeser_kurs}); gibt die Zahl neuer Anlässe. Der Datenstand gilt
        damit nicht als ausgewertet. Solange der gewöhnliche Lauf etwas abwartet oder nur den Grundstand setzt, geschieht nichts.
        spruenge ({ISIN: Kurs mit prozent}): Kurse, auf die keine Regel auslöst; je Papier und Tag eine eigene Meldung (_sprung_eintragen)."""
        from lotwise.einlesen import nachpruefung
        from lotwise.meldungen import ausloeser_kurs
        from lotwise.web.app import oeffne
        mcon = mdb.oeffnen(n)
        try:
            with self._auswerte_sperre(n):
                self.warten(n.id)
                dcon, ergebnisse, gemeldet = oeffne(self.app, n), {}, {}
                try:
                    dcon.execute("BEGIN")
                    stand = depot_db.datenstand(dcon)
                    with mdb.sperre(self.app, n):
                        mdb.schreibe(mcon, lambda c: self._herkunft_pruefen(c, stand))
                    if mdb.wert(mcon, "neuer_grundstand") or depot_db.einstellung(dcon, "wartende_bis", None) or nachpruefung.faellig(dcon):
                        return 0
                    k = Kontext(n, self.jetzt(), self.zone, stand, grund="kurse_tag", melder=self)
                    alle = [dict(r) for r in mcon.execute("SELECT * FROM regel WHERE gruppe = 'kurs' AND ziel = 'papier' ORDER BY id")]
                    for r in alle:
                        a = AUSLOESER.get(r["art"])
                        if a is None or a.tagsueber is None or not aktiv(r, self.jetzt_text()):
                            continue
                        regel, isin = {**r, "parameter": json.loads(r["parameter"]), "merk": json.loads(r["merk"])}, r["ziel_id"]
                        try:
                            if spruenge and isin in spruenge and (x := ausloeser_kurs.ungewoehnlich(dcon, regel, k, spruenge[isin])):
                                gemeldet.setdefault(x[0], (x[1], []))[1].append(r["id"])
                            aus = a.tagsueber(dcon, regel, k, kurse[isin]) if isin in kurse else None
                        except Exception as e:                # eine Regel hält die übrigen nicht auf; der Abend prüft sie
                            log.error("meldungen regel art=%s klasse=%s", r["art"], type(e).__name__)
                            continue
                        if aus is not None:
                            ergebnisse[r["id"]] = aus
                finally:
                    if dcon.in_transaction:
                        dcon.execute("COMMIT")
                    dcon.close()
                with mdb.sperre(self.app, n):
                    return mdb.schreibe(mcon, lambda c: self._eintragen(c, [r for r in alle if r["id"] in ergebnisse], ergebnisse, k, None)
                                        + sum(self._sprung_eintragen(c, s, *x) for s, x in gemeldet.items()))
        finally:
            mcon.close()

    def _sprung_eintragen(self, c, schluessel, fakten, regeln) -> int:
        """Ein Anlass ohne Regel, einmal je Schlüssel, an die Meldewege aller genannten Regeln."""
        if c.execute("SELECT 1 FROM ausgang WHERE art = 'kurs_ungewoehnlich' AND anlass = ?", (schluessel,)).fetchone():
            return 0
        aid = mdb.anlass(c, None, schluessel, fakten, self.jetzt_text(), art="kurs_ungewoehnlich", gruppe="kurs")
        c.executemany("INSERT OR IGNORE INTO zustellung(ausgang_id, weg_id) VALUES (?, ?)", [(aid, w) for r in regeln for w in self._wege(c, r)])
        return 1

    def selbst_melden(self, n) -> int:
        """Was Lotwise außerhalb eines Uploads von selbst getan hat (einlesen.von_selbst.merken), steht immer in der App, auch ohne Regel, ohne
        Empfänger und in der Pause: eine Meldung je Durchgang, wenn Nachlauf und Neuprüfung fertig sind und es eine Weile ruhig ist. Nach außen
        geht sie an die Empfänger der Regeln für eingetragene Belege."""
        from lotwise.einlesen import nachpruefung, von_selbst
        from lotwise.web.app import oeffne
        jetzt = self.uhr()
        dcon = oeffne(self.app, n)
        try:
            stand = depot_db.datenstand(dcon)
            alt = self._selbst_gesehen.get(n.id)
            if alt is None or alt[0] != stand:
                alt = self._selbst_gesehen[n.id] = stand, jetzt if alt else jetzt - RUHE_S, False
            if alt[2] or jetzt - alt[1] < RUHE_S or depot_db.einstellung(dcon, "wartende_bis", None) or nachpruefung.faellig(dcon):
                return 0
            liste = depot_db.einstellung(dcon, von_selbst.MELDEN, None)
            gilt = von_selbst.alle(dcon) if liste else {}
        finally:
            dcon.close()
        neu = 0
        if liste:
            mcon = mdb.oeffnen(n)
            try:
                with mdb.sperre(self.app, n):
                    neu = mdb.schreibe(mcon, lambda c: self._selbst_eintragen(c, liste, gilt))
            finally:
                mcon.close()
        self._selbst_gesehen[n.id] = *alt[:2], True
        return neu

    def _selbst_eintragen(self, c, liste, gilt) -> int:
        """Alles nach der zuletzt gemeldeten Nummer. Eine andere Kennung oder eine kleinere Nummer: Die Liste ist eine andere (eingespielt)."""
        from lotwise.einlesen import von_selbst
        kennung, bis = mdb.wert(c, "selbst_gemeldet") or (None, 0)
        bis = min(bis, liste["nr"]) if kennung == liste["kennung"] else 0
        mdb.setze_einstellung(c, "selbst_gemeldet", [liste["kennung"], liste["nr"]])
        zahlen = von_selbst.zahlen(gilt[i][0] for i in {i for nr, i in liste["fragen"] if nr > bis} if i in gilt)
        if not zahlen:                                        # schon wieder zurückgenommen
            return 0
        aid = mdb.anlass(c, None, f"selbst:{liste['kennung']}:{liste['nr']}", {"selbst": zahlen}, self.jetzt_text(), art="von_selbst", gruppe="daten")
        if not mdb.einstellungen(c)["aus"]:
            regeln = [r["id"] for r in c.execute("SELECT * FROM regel WHERE art = 'beleg_gebucht'").fetchall() if aktiv(r, self.jetzt_text())]
            c.executemany("INSERT OR IGNORE INTO zustellung(ausgang_id, weg_id) VALUES (?, ?)", [(aid, w) for r in regeln for w in self._wege(c, r)])
        return 1

    def _auswerten(self, n, grund=None, ruhig=True) -> tuple[int, bool]:
        with self._auswerte_sperre(n):
            return self._auswerten_gesperrt(n, grund, ruhig)

    def _auswerten_gesperrt(self, n, grund, ruhig) -> tuple[int, bool]:
        """(Zahl neuer Anlässe, ob eine Regel gescheitert ist). ruhig=False: angestoßen, während sich das Depot noch ändert
        (etwa mitten im Hochladen); Belege, Fragen und Abgleich warten dann auf die Ruhe, damit sie zusammen hinausgehen."""
        gescheitert = False
        mcon = mdb.oeffnen(n)
        try:
            regeln = [dict(r) for r in mcon.execute(
                "SELECT * FROM regel WHERE zustand NOT IN ('verwaist','erledigt') ORDER BY id")]
            if not regeln:
                return 0, False
            self.warten(n.id)                                 # Leser desselben Kontos gehen vor (ohne Sperre)
            from lotwise.einlesen import nachpruefung
            from lotwise.web.app import oeffne
            dcon = oeffne(self.app, n)
            ergebnisse, vollstaendig = {}, grund != "termine"     # der Termin-Lauf wertet nur Termine aus
            try:
                dcon.execute("BEGIN")                         # ein fester Lesestand für alle Regeln, keine Sperre
                stand = depot_db.datenstand(dcon)
                fassung = depot_db.einstellung(dcon, "regeln_fassung", 0)
                k = Kontext(n, self.jetzt(), self.zone, stand, wartende=bool(depot_db.einstellung(dcon, "wartende_bis", None)),
                            grund=grund, melder=self)
                neupruefung = nachpruefung.faellig(dcon)
                bekannt = mdb.wert(mcon, "regeln_fassung")
                k.nach_update = bekannt is not None and fassung > bekannt
                k.nur_grundstand = bool(mdb.wert(mcon, "neuer_grundstand"))
                for r in regeln:
                    a = AUSLOESER.get(r["art"])
                    # Grundstand neu: der gewöhnliche Lauf merkt sich auch die Termine
                    if a is None or ((a.wann == "termine") != (grund == "termine") and (grund == "termine" or not k.nur_grundstand)):
                        continue
                    if a.nach_nachlauf and (k.wartende or neupruefung or not ruhig):
                        vollstaendig = False                  # erst nach Nachlauf, Neuprüfung bzw. Ruhe, dann gesammelt
                        continue
                    try:
                        aus = a.pruefe(dcon, {**r, "parameter": json.loads(r["parameter"]), "merk": json.loads(r["merk"])}, k)
                    except Exception as e:                    # eine Regel hält die übrigen nicht auf
                        log.error("meldungen regel art=%s klasse=%s", r["art"], type(e).__name__)
                        vollstaendig, gescheitert = False, True   # der nächste Lauf versucht sie wieder
                        continue
                    ergebnisse[r["id"]] = aus if isinstance(aus, Pruefung) else Pruefung(list(aus or []))
                    if k.nur_grundstand and a.grundstand is not None:
                        ergebnisse[r["id"]].anlaesse += a.grundstand(dcon, r, k)
            finally:
                if dcon.in_transaction:
                    dcon.execute("COMMIT")
                dcon.close()
            ausfall = None
            if self.ausfall and n.id not in self._ausfall_offen:
                self._ausfall_offen.add(n.id)
                ausfall = self._von_bis(self.ausfall)
            with mdb.sperre(self.app, n):
                neu = mdb.schreibe(mcon, lambda c: self._eintragen(c, regeln, ergebnisse, k, ausfall))
                if vollstaendig:                              # nur dann ist dieser Datenstand wirklich ausgewertet
                    mdb.schreibe(mcon, lambda c: (mdb.setze_einstellung(c, "datenstand", stand),
                                                  mdb.setze_einstellung(c, "regeln_fassung", fassung),
                                                  k.nur_grundstand and mdb.setze_einstellung(c, "neuer_grundstand", False)))
            return neu, gescheitert
        finally:
            mcon.close()

    def _von_bis(self, ausfall):
        von, bis = (dt.datetime.fromtimestamp(t, self.zone).date().isoformat() for t in ausfall)
        return {"aus_von": von, "aus_bis": bis}

    def _wege(self, c, regel_id):
        ids = [r[0] for r in c.execute("SELECT weg_id FROM regel_weg WHERE regel_id = ?", (regel_id,))]
        sql = "SELECT id FROM meldeweg WHERE aktiv = 1 AND gestoert_seit IS NULL AND adresse IS NOT NULL"
        alle = [r[0] for r in c.execute(sql)]
        return [w for w in alle if not ids or w in ids]

    def _eintragen(self, c, regeln, ergebnisse, k, ausfall):
        jetzt, heute = self.jetzt_text(), k.heute
        alles_aus = bool(mdb.einstellungen(c)["aus"])
        neu = 0
        for r in regeln:
            zustand = r["zustand"]
            if zustand == "pausiert" and r["pause_bis"] and r["pause_bis"] <= jetzt:
                zustand = r["zustand_vor"] or "scharf"
                c.execute("UPDATE regel SET zustand = ?, zustand_vor = NULL, pause_bis = NULL WHERE id = ?", (zustand, r["id"]))
            p = ergebnisse.get(r["id"])
            if p is None:
                continue
            pausiert = zustand == "pausiert"
            if not k.nur_grundstand and ((alles_aus and r["einmalig"] and p.anlaesse) or ((alles_aus or pausiert) and p.zustand == "erledigt")):
                # unverbraucht, bis sie wirklich melden kann; dann zählt erst ein Kurs nach den Tagen, die hier schon vorbei sind
                p = Pruefung(zustand=r["zustand_vor"] if pausiert else "scharf", merk={**p.merk, **({"nach": p.merk["bis"]} if p.merk.get("bis") else {})})
            ausloesungen = r["ausloesungen"]
            for a in p.anlaesse:
                fakten = dict(a.fakten)
                stand = "ausgelassen" if pausiert or alles_aus else "wartet"
                if a.termin is not None:
                    alter = (heute - a.termin).days
                    if alter > TERMIN_TAGE:
                        stand = "ausgelassen"
                    elif alter > 0:
                        fakten["verspaetet"] = True
                if ausfall and stand == "wartet":
                    fakten["ausfall"] = ausfall
                if k.nur_grundstand:
                    stand, fakten = "grundstand", {}
                aid = mdb.anlass(c, r["id"], a.schluessel, fakten, jetzt, stand, art=r["art"], gruppe=r["gruppe"])
                if aid is None:
                    continue
                neu += not k.nur_grundstand
                ausloesungen += 1 if a.zaehlt else 0
                if stand == "wartet":
                    c.executemany("INSERT OR IGNORE INTO zustellung(ausgang_id, weg_id) VALUES (?, ?)",
                                  [(aid, w) for w in self._wege(c, r["id"])])
            neuer, merk = p.zustand or zustand, {**json.loads(r["merk"]), **p.merk}
            if p.zustand == "ruht":                           # danach geht es weiter, wo es aufgehört hat
                merk["schwelle"] = zustand_der_schwelle({**r, "merk": json.loads(r["merk"])})
            if merk != json.loads(r["merk"]):
                c.execute("UPDATE regel SET merk = ? WHERE id = ?", (json.dumps(merk), r["id"]))
            if pausiert:                                      # während der Pause wird weiter ausgewertet, gemeldet nicht
                c.execute("UPDATE regel SET zustand_vor = ?, ausloesungen = ?, letzter_wert = coalesce(?, letzter_wert), "
                          "ausgewertet = ? WHERE id = ?",
                          (p.zustand or r["zustand_vor"], ausloesungen, p.letzter_wert, jetzt, r["id"]))
                continue
            if r["einmalig"] and ausloesungen > r["ausloesungen"] and not k.nur_grundstand:
                neuer = "erledigt"
            c.execute("UPDATE regel SET zustand = ?, ausloesungen = ?, letzter_wert = coalesce(?, letzter_wert), ausgewertet = ? "
                      "WHERE id = ?", (neuer, ausloesungen, p.letzter_wert, jetzt, r["id"]))
        return neu

    def regel_anlegen(self, n, art, *, ziel="alle", ziel_id=None, parameter=None, name=None, einmalig=False, wege=()) -> int:
        """Neue Regel mit Grundstand (was es schon gibt, meldet nie); gibt die ID. Ungueltig bei unbekannter Art oder
        unbekanntem Meldeweg."""
        a = AUSLOESER.get(art) if isinstance(art, str) else None
        if a is None:
            raise Ungueltig("Unbekannte Art der Regel.", felder={"art": "unbekannt"})
        if einmalig and not a.einmalig:                       # jedes Ereignis ist ein eigener Anlass: es gibt kein „danach erledigt“
            raise Ungueltig("Diese Art von Regel gibt es nicht einmalig.", felder={"einmalig": "ungueltig"})
        jetzt = self.jetzt_text()
        ziel_id, parameter, grundstand = self.regel_pruefen(n, art, ziel, ziel_id, parameter, jetzt)
        mcon = mdb.oeffnen(n)

        def anlegen(c):
            merk = {"bis": parameter["ab"]} if parameter and parameter.get("ab") else {}      # alles danach ist neu
            rid = c.execute("INSERT INTO regel(art, gruppe, ziel, ziel_id, parameter, name, einmalig, angelegt, merk) VALUES (?,?,?,?,?,?,?,?,?)",
                            (art, a.gruppe, ziel, ziel_id, json.dumps(parameter or {}), name, int(bool(einmalig)), jetzt, json.dumps(merk))).lastrowid
            for w in wege:
                if not c.execute("SELECT 1 FROM meldeweg WHERE id = ?", (w,)).fetchone():
                    raise Ungueltig("Unbekannter Empfänger.", felder={"wege": "unbekannt"})
                c.execute("INSERT OR IGNORE INTO regel_weg(regel_id, weg_id) VALUES (?, ?)", (rid, w))
            for g in grundstand:
                mdb.anlass(c, rid, g.schluessel, g.fakten, jetzt, "grundstand", art=art, gruppe=a.gruppe)
            return rid
        try:
            with mdb.sperre(self.app, n):
                return mdb.schreibe(mcon, anlegen)
        finally:
            mcon.close()

    def regel_pruefen(self, n, art, ziel="alle", ziel_id=None, parameter=None, angelegt=None):
        """(ziel_id, parameter, grundstand) einer neuen Regel: geprüft und ergänzt (Name des Papiers, Währung, letzter Kurs als
        Vorgabe der Marke). Ohne angelegt (Vorschau) kein Grundstand. Ungueltig, wenn etwas nicht passt."""
        a = AUSLOESER.get(art) if isinstance(art, str) else None
        if a is None:
            raise Ungueltig("Unbekannte Art der Regel.", felder={"art": "unbekannt"})
        if ziel not in a.ziele or (ziel == "alle") != (ziel_id is None):
            raise Ungueltig("Diese Art von Regel braucht ein anderes Ziel.", felder={"ziel": "ungueltig"})
        parameter = {} if parameter is None else parameter
        if not isinstance(parameter, dict) or (a.einrichten is None and parameter):
            raise Ungueltig("Parameter passen nicht zu dieser Art von Regel.", felder={"parameter": "ungueltig"})
        if a.einrichten is None and (a.grundstand is None or angelegt is None):
            return ziel_id, parameter, []
        from lotwise.web.app import oeffne
        dcon = oeffne(self.app, n)
        try:
            dcon.execute("BEGIN")
            k = Kontext(n, self.jetzt(), self.zone, depot_db.datenstand(dcon), melder=self, ziel=ziel)
            if a.einrichten is not None:
                ziel_id, parameter = a.einrichten(dcon, ziel_id, parameter, k)
            return ziel_id, parameter, list(a.grundstand(dcon, {"angelegt": angelegt}, k)) if a.grundstand is not None and angelegt else []
        finally:
            if dcon.in_transaction:
                dcon.execute("COMMIT")
            dcon.close()

    def termine(self) -> str:
        """Aufgabe meldungen_termine: Termine auswerten, Verlauf älter als die Aufbewahrung löschen."""
        gescheitert = []

        def konto(n):
            if self._auswerten(n, "termine")[1]:
                gescheitert.append(n.id)
            mcon = mdb.oeffnen(n)
            try:
                with mdb.sperre(self.app, n):
                    mdb.schreibe(mcon, lambda c: mdb.aufraeumen(c, self.jetzt().astimezone(self.zone).date()))
            finally:
                mcon.close()
        return "fehler" if self._je_konto(konto) or gescheitert else "ok"

    # --- Versand ---
    def senden_lauf(self) -> str:
        """Aufgabe meldungen_senden. Der erste Lauf nach dem Start macht aus `sendet` `unklar`."""
        if not self._unklar_erledigt:
            def unklar(n):
                mcon = mdb.oeffnen(n)
                try:
                    stand = self._datenstand(n)
                    with mdb.sperre(self.app, n):
                        mdb.schreibe(mcon, lambda c: (c.execute("UPDATE sendung SET zustand = 'unklar' WHERE zustand = 'sendet'"),
                                                      self._herkunft_pruefen(c, stand)))
                finally:
                    mcon.close()
            self._je_konto(unklar)
            self._unklar_erledigt = True
        zaehler = {"gesendet": 0, "fehler": 0}

        def konto(n):
            for ok in self.senden(n):
                if ok is None:                                # nicht versucht
                    continue
                zaehler["gesendet" if ok else "fehler"] += 1
        fehler = self._je_konto(konto)
        if zaehler["gesendet"] or zaehler["fehler"]:
            log.info("meldungen versand gesendet=%d fehler=%d", zaehler["gesendet"], zaehler["fehler"])
        return "fehler" if fehler or zaehler["fehler"] else "ok"

    def _heute_gesendet(self, c, weg_id):
        mitternacht = dt.datetime.combine(self.jetzt().astimezone(self.zone).date(), dt.time(), tzinfo=self.zone)
        return c.execute("SELECT count(*) FROM sendung WHERE weg_id = ? AND erstellt >= ? AND NOT (zustand = 'fehler' AND versuche = 0)",
                         (weg_id, mdb.jetzt_utc(mitternacht))).fetchone()[0]

    def _buendeln(self, c):
        """Je Meldeweg eine Sendung aus allem, was wartet und fällig ist. Was schon vor einem Ausfall wartete und älter als ein
        Tag ist, geht als eigene Nachricht „während der Pause“ hinaus."""
        mdb.abgestelltes_verfallen(c)
        # Wiederholungen, deren Zeit lange vorbei ist (Lotwise war aus): neu bündeln, damit Ruhezeit und Höchstzahl gelten
        for (sid,) in c.execute("SELECT id FROM sendung WHERE zustand = 'wartet' AND naechster_versuch < ?",
                                (mdb.jetzt_utc(self.uhr() - AUSFALL_S),)).fetchall():
            c.execute("UPDATE zustellung SET sendung_id = NULL WHERE sendung_id = ?", (sid,))
            c.execute("DELETE FROM sendung WHERE id = ?", (sid,))
        e = mdb.einstellungen(c)
        jetzt = self.jetzt()
        for w in c.execute("SELECT id FROM meldeweg WHERE aktiv = 1 AND gestoert_seit IS NULL").fetchall():
            offen = c.execute("""SELECT z.ausgang_id, a.erstellt, a.fakten FROM zustellung z JOIN ausgang a ON a.id = z.ausgang_id
                                 WHERE z.weg_id = ? AND z.sendung_id IS NULL ORDER BY a.erstellt, a.id""", (w[0],)).fetchall()
            grenze = mdb.jetzt_utc(min(self.uhr() - NACHGEHOLT_S, self.pause[1])) if self.pause else ""
            for teil, alt in (([x for x in offen if x[1] < grenze], True), ([x for x in offen if x[1] >= grenze], False)):
                if not teil:
                    continue
                f = zustellung.faellig(mdb.zeit_aus(teil[0][1]), jetzt, e["ruhe_von"], e["ruhe_bis"], self.zone, e["sammel_min"],
                                       self._heute_gesendet(c, w[0]), e["max_tag"])
                if f > jetzt:
                    continue
                hinweis = {"pause": True, **self._von_bis(self.pause)} if alt else \
                    next((json.loads(x[2]).get("ausfall") for x in teil if json.loads(x[2]).get("ausfall")), None)
                sid = c.execute("INSERT INTO sendung(weg_id, zustand, naechster_versuch, erstellt, hinweis) VALUES (?, 'wartet', ?, ?, ?)",
                                (w[0], self.jetzt_text(), self.jetzt_text(), json.dumps(hinweis) if hinweis else None)).lastrowid
                c.executemany("UPDATE zustellung SET sendung_id = ? WHERE ausgang_id = ? AND weg_id = ?", [(sid, x[0], w[0]) for x in teil])
        c.execute("""UPDATE ausgang SET zustand = 'gebuendelt' WHERE zustand = 'wartet' AND EXISTS
                     (SELECT 1 FROM zustellung z WHERE z.ausgang_id = ausgang.id) AND NOT EXISTS
                     (SELECT 1 FROM zustellung z WHERE z.ausgang_id = ausgang.id AND z.sendung_id IS NULL)""")

    def senden(self, n) -> list:
        """Fällige Anlässe des Kontos bündeln und alle fälligen Sendungen versuchen; gibt je Versuch ok/nicht ok, None: nicht versucht."""
        mcon = mdb.oeffnen(n)
        aus = []
        try:
            with mdb.sperre(self.app, n):
                mdb.schreibe(mcon, self._buendeln)
            faellig = mcon.execute("""SELECT s.id FROM sendung s JOIN meldeweg w ON w.id = s.weg_id
                                      WHERE s.zustand = 'wartet' AND s.naechster_versuch <= ? AND w.aktiv = 1 AND w.gestoert_seit IS NULL
                                      ORDER BY s.id""", (self.jetzt_text(),)).fetchall()
            for (sid,) in faellig:
                aus.append(self._eine_sendung(mcon, n, sid))
        finally:
            mcon.close()
        return aus

    def _inhalt(self, c, sid, stufe):
        anlaesse = [{"art": r["art"], "fakten": {**json.loads(r["fakten"]), **({"regelname": r["name"]} if r["name"] else {})},
                     "id": r["id"]}
                    for r in c.execute("""SELECT a.id, a.art, a.fakten, g.name FROM zustellung z JOIN ausgang a ON a.id = z.ausgang_id
                                          LEFT JOIN regel g ON g.id = a.regel_id WHERE z.sendung_id = ? ORDER BY a.erstellt, a.id""", (sid,))]
        h = c.execute("SELECT hinweis FROM sendung WHERE id = ?", (sid,)).fetchone()[0]
        hinweis = json.loads(h) if h else None
        link = f"{self.basis}/#meldung/{anlaesse[0]['id']}" if len(anlaesse) == 1 else f"{self.basis}/#meldungen"
        return texte.sammel(anlaesse, stufe, link, hinweis)

    def _eine_sendung(self, mcon, n, sid) -> bool | None:
        def uebernehmen(c):
            """None, wenn die Sendung nicht mehr wartet: der Meldeweg wurde inzwischen gestört, abgeschaltet oder gelöscht."""
            if not c.execute("""UPDATE sendung SET zustand = 'sendet', versuche = versuche + 1 WHERE id = ? AND zustand = 'wartet'
                                AND EXISTS (SELECT 1 FROM meldeweg w WHERE w.id = weg_id AND w.aktiv = 1 AND w.gestoert_seit IS NULL)""",
                             (sid,)).rowcount:
                return None
            c.execute("UPDATE sendung SET fehlerklasse = NULL WHERE id = ?", (sid,))     # ab hier heißt Abgestellt: währenddessen
            return c.execute("SELECT w.*, s.versuche FROM sendung s JOIN meldeweg w ON w.id = s.weg_id WHERE s.id = ?", (sid,)).fetchone()
        s = None if self.trocken else self.schluessel()       # unlesbar: Ausnahme, bevor die Sendung als versucht gilt
        with mdb.sperre(self.app, n):
            weg = mdb.schreibe(mcon, uebernehmen)
            if weg is None:
                return None
            titel, text = self._inhalt(mcon, sid, weg["stufe"])
        adresse = None if self.trocken else weg_adresse(s, n.id, weg)
        if self.trocken:                                      # Probe: nichts auflösen, nichts entschlüsseln, nichts senden
            erg = bote_modul.Ergebnis(True, "trocken")
        elif adresse is None:
            erg = bote_modul.Ergebnis(False, "Zugangsdaten")
        else:
            try:
                erg = self.bote.senden(adresse, titel, text, dienst=weg["dienst"], verwalter=self.ist_verwalter(n))
            except Exception as e:                            # unerwartet: ob etwas hinausging, weiß niemand
                log.error("meldungen versand klasse=%s", type(e).__name__)
                erg = bote_modul.Ergebnis(False, "Unklar")
        with mdb.sperre(self.app, n):
            mdb.schreibe(mcon, lambda c: self._ergebnis(c, sid, weg, erg))
        return None if erg.fehlerklasse == "ListeUnlesbar" else erg.ok

    def _ergebnis(self, c, sid, weg, erg):
        jetzt = self.jetzt_text()
        abgestellt = c.execute("SELECT fehlerklasse = 'Abgestellt' FROM sendung WHERE id = ?", (sid,)).fetchone()
        abgestellt = bool(abgestellt and abgestellt[0])
        if erg.ok:
            if erg.fehlerklasse == "trocken":                 # nichts gesendet: sagt nichts über den Meldeweg
                c.execute("UPDATE sendung SET zustand = 'trocken', fehlerklasse = NULL WHERE id = ?", (sid,))
                return
            c.execute("UPDATE sendung SET zustand = 'gesendet', gesendet = ?, fehlerklasse = NULL WHERE id = ?", (jetzt, sid))
            c.execute("UPDATE meldeweg SET fehler_folge = 0, fehler_seit = NULL, fehler_zuletzt = NULL, zuletzt_ok = ? WHERE id = ?", (jetzt, weg["id"]))
            return
        if erg.fehlerklasse == "ListeUnlesbar" and not abgestellt:   # nichts versucht: wartet, zählt nicht
            c.execute("UPDATE sendung SET zustand = 'wartet', versuche = versuche - 1, naechster_versuch = ?, fehlerklasse = ? WHERE id = ?",
                      (mdb.jetzt_utc(self.uhr() + 60), erg.fehlerklasse, sid))
            return
        versuche = weg["versuche"]
        if erg.fehlerklasse == "Unklar":                      # vielleicht angekommen: nie ein zweites Mal
            c.execute("UPDATE sendung SET zustand = 'unklar', fehlerklasse = 'Unklar' WHERE id = ?", (sid,))
            self._gescheitert(c, weg["id"], jetzt)
        elif versuche <= len(WIEDERHOLUNG_MIN) and erg.fehlerklasse not in NICHT_WIEDERHOLEN and not abgestellt:
            naechster = mdb.jetzt_utc(self.uhr() + 60 * WIEDERHOLUNG_MIN[versuche - 1])
            c.execute("UPDATE sendung SET zustand = 'wartet', naechster_versuch = ?, fehlerklasse = ? WHERE id = ?",
                      (naechster, erg.fehlerklasse, sid))
        else:
            c.execute("UPDATE sendung SET zustand = 'fehler', fehlerklasse = ? WHERE id = ?", (erg.fehlerklasse, sid))
            self._gescheitert(c, weg["id"], jetzt)

    def _gescheitert(self, c, weg_id, jetzt):
        """Eine Sendung ist endgültig gescheitert (nach allen Wiederholungen). Der Meldeweg gilt als gestört, wenn mehrere in
        Folge scheitern, ohne Erfolg und ohne lange Lücke dazwischen."""
        w = c.execute("SELECT fehler_folge, fehler_seit, fehler_zuletzt FROM meldeweg WHERE id = ?", (weg_id,)).fetchone()
        if w is None:                                         # inzwischen gelöscht
            return

        def her(text):
            return self.uhr() - mdb.zeit_aus(text).timestamp()
        weiter = w["fehler_zuletzt"] and w["fehler_seit"] and her(w["fehler_zuletzt"]) <= STOERUNG_LUECKE_S
        folge, seit = (w["fehler_folge"] + 1, w["fehler_seit"]) if weiter else (1, jetzt)
        c.execute("UPDATE meldeweg SET fehler_folge = ?, fehler_seit = ?, fehler_zuletzt = ? WHERE id = ?", (folge, seit, jetzt, weg_id))
        if folge >= STOERUNG_FOLGE or (folge >= STOERUNG_WENIGER and her(seit) >= STOERUNG_S):
            self._stoeren(c, weg_id, jetzt)

    def _stoeren(self, c, weg_id, jetzt):
        """Meldeweg gestört: er wird nicht mehr benutzt; was für ihn wartet, bleibt im Verlauf, geht aber nicht mehr hinaus."""
        c.execute("UPDATE meldeweg SET gestoert_seit = coalesce(gestoert_seit, ?) WHERE id = ?", (jetzt, weg_id))
        c.execute("UPDATE sendung SET zustand = 'fehler', fehlerklasse = coalesce(fehlerklasse, 'Gestoert') "
                  "WHERE weg_id = ? AND zustand = 'wartet'", (weg_id,))
        c.execute("DELETE FROM zustellung WHERE weg_id = ? AND sendung_id IS NULL", (weg_id,))

    def testmeldung(self, n, weg_id) -> bote_modul.Ergebnis:
        """Fester Text an einen Meldeweg, sofort; höchstens einmal je Minute (ZuOft). Erfolg hebt eine Störung auf.
        Trockenmodus: Ergebnis nicht ok mit „trocken“, nichts gesendet, nichts am Meldeweg geändert."""
        mcon = mdb.oeffnen(n)
        try:
            if self.trocken:
                if not mcon.execute("SELECT 1 FROM meldeweg WHERE id = ?", (weg_id,)).fetchone():
                    raise NichtGefunden("Empfänger nicht gefunden.")
                return bote_modul.Ergebnis(False, "trocken")
            if mdb.einstellungen(mcon)["aus"]:                # „Alle Meldungen aus“: nichts verlässt den Server
                if not mcon.execute("SELECT 1 FROM meldeweg WHERE id = ?", (weg_id,)).fetchone():
                    raise NichtGefunden("Empfänger nicht gefunden.")
                return bote_modul.Ergebnis(False, "Abgestellt")
            jetzt = self.jetzt_text()
            grenze = mdb.jetzt_utc(self.uhr() - TEST_ABSTAND_S + 1)

            def merken(c):
                w = c.execute("SELECT * FROM meldeweg WHERE id = ?", (weg_id,)).fetchone()
                if w is None:
                    raise NichtGefunden("Empfänger nicht gefunden.")
                if w["test_zuletzt"] and w["test_zuletzt"] >= grenze:
                    raise ZuOft("Höchstens eine Testmeldung je Minute.")
                c.execute("UPDATE meldeweg SET test_zuletzt = ? WHERE id = ?", (jetzt, weg_id))
                return w
            with mdb.sperre(self.app, n):
                w = mdb.schreibe(mcon, merken)
            adresse = weg_adresse(self.schluessel(), n.id, w)
            if adresse is None:
                return bote_modul.Ergebnis(False, "Zugangsdaten")
            try:
                erg = self.bote.senden(adresse, *texte.testmeldung(), dienst=w["dienst"], verwalter=self.ist_verwalter(n))
            except Exception as e:
                log.error("meldungen versand klasse=%s", type(e).__name__)
                erg = bote_modul.Ergebnis(False, "Unklar")
            if erg.ok:
                with mdb.sperre(self.app, n):
                    mdb.schreibe(mcon, lambda c: c.execute(
                        "UPDATE meldeweg SET gestoert_seit = NULL, fehler_folge = 0, fehler_seit = NULL, fehler_zuletzt = NULL, zuletzt_ok = ? WHERE id = ?",
                        (jetzt, weg_id)))
            return erg
        finally:
            mcon.close()

    # --- Status ---
    def status(self, n) -> dict | None:
        """Für GET /api/status: nur Anzahlen (gestörte Meldewege, wartende und unklare Sendungen, ungelesene Meldungen für die
        Glocke). Legt keine Datei an."""
        if self.aus:
            return None
        aus = {"gestoert": 0, "wartend": 0, "unklar": 0, "ungelesen": 0}
        if not (n.ordner / mdb.DATEI).is_file():
            return aus
        mcon = mdb.oeffnen(n)
        try:
            aus["gestoert"] = mcon.execute("SELECT count(*) FROM meldeweg WHERE gestoert_seit IS NOT NULL").fetchone()[0]
            aus["wartend"] = mcon.execute("SELECT (SELECT count(*) FROM zustellung WHERE sendung_id IS NULL) + "
                                          "(SELECT count(*) FROM sendung WHERE zustand IN ('wartet','sendet'))").fetchone()[0]
            aus["unklar"] = mcon.execute("SELECT count(*) FROM sendung WHERE zustand = 'unklar'").fetchone()[0]
            aus["ungelesen"] = mcon.execute("SELECT count(*) FROM ausgang WHERE gelesen = 0 AND zustand IN ('wartet','gebuendelt')").fetchone()[0]
        finally:
            mcon.close()
        return aus


def von_app(app) -> Melder:
    """Der Melder der App (für Routen und Status); ohne Zeitplan einmal aus der Umgebung gebaut."""
    m = getattr(app.state, "meldungen", None)
    if m is None:
        m = app.state.meldungen = Melder(app)
    return m


# tragen die Auslöser ein; brauchen die Namen oben
from lotwise.meldungen import ausloeser_daten, ausloeser_depot, ausloeser_ertrag, ausloeser_gewinn, ausloeser_kurs, ausloeser_termine  # noqa: E402,F401

"""Ein Lauf der Kurse tagsüber (Aufgabe kurse_tag im Zeitplan): Ziele aller Konten sammeln, je Papier höchstens einmal holen, je Konto
speichern und die Kursregeln dieses Kontos auswerten.

Eine Anfrage geht nur hinaus, wenn alles davon gilt: nicht verboten (LOTWISE_KURSE_TAG=aus), Bedingungen von einem Verwalter bestätigt,
ein Platz offen, und dort ein Zielpapier. Zielpapier: Bestand, Aktie oder ETF mit eigener Kursquelle, eine Kursregel, die scharf oder
ausgelöst ist und sich in der Währung der Quelle prüfen lässt, in einem Konto, das Kurse tagsüber eingeschaltet hat.
Quellplatz: Der erste Platz der Reihenfolge, an dem das Papier gehandelt wurde, bleibt sein Platz. Der nächste kommt erst dran, wenn der
davor gelesen ist. Findet sich SUCHE_TAGE lang keiner, ruht die Suche bis NEU_TAGE nach ihrem Beginn; so lange ohne jeden Kurs an seinem
Platz sucht ein Papier auch neu.
Rückfall: HTTP 429 oder die Höchstzahl schalten die Quelle bis Tagesende ab, FEHLER_FOLGE Ablehnungen oder kaputte Antworten in Folge einen
Platz. Kommt so oft gar keine Antwort (Klasse netz: eigene Verbindung, Störung des Servers), pausiert er nur NETZ_PAUSE_S. Danach prüfen die
Regeln wie sonst am Abend.
Ende: Ist der Kurslauf am Abend für heute gelaufen, gilt der Schlusskurs, und tagsüber prüft niemand mehr. Ein Wert für heute, den ein
Nachholen am Mittag gespeichert hat, ist kein Schlusskurs und ändert nichts.
Zustand in <LOTWISE_PFAD>/kurse_tag.json: Zähler und erledigte Minuten je Platz, keine Papiere; so gelten Takt und Grenzen auch nach
einem Neustart. Log: nur Anzahlen und Fehlerklassen."""
import datetime as dt
import json
import logging
import re
import threading
import time

from lotwise import db as depot_db
from lotwise.kurse.tag import FRISCH_MIN, Abruf, Abruffehler, handelszeiten, zustimmung
from lotwise.meldungen import melder                    # vor den Auslösern: sie tragen sich dort ein
from lotwise.meldungen import ausloeser_kurs, dateien, db as mdb

log = logging.getLogger("lotwise.kurse.tag")
SUCHE_TAGE, NEU_TAGE = 5, 7                             # Kalendertage; fünf enthalten auch über ein Wochenende drei Handelstage
FEHLER_FOLGE = 3
NETZ_PAUSE_S = 3600
ABWEICHUNG = 0.25                                       # weiter neben dem letzten Schlusskurs: löst keine Regel aus
OHNE = ("Fonds", "Anleihe", "Zertifikat", "Hebelprodukt")   # Arten, für die die Quelle nichts Brauchbares hat
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}\d")
GRUND = {"429": "zu_viele_anfragen", "grenze": "grenze"}
ABWEICHEND = mdb.KURSE_TAG_ABWEICHEND                    # Einstellung {"tag", "isin": {ISIN: [Zeit, nach oben?]}}: heute nicht verwendete Kurse


class Tageskurse:
    def __init__(self, m, netz, *, quelle, schlafen=time.sleep):
        """m: der Melder (Konten, Uhr, Umgebung, Auswertung). netz: geht je Aufruf genau einmal an die Quelle."""
        self.m, self._netz, self.quelle, self.schlafen = m, netz, quelle, schlafen
        self.erlaubt = m.env.get("LOTWISE_KURSE_TAG", "an").strip().lower() != "aus"
        try:
            takt = int(m.env.get("LOTWISE_KURSE_TAG_TAKT") or 600)
        except ValueError:
            raise ValueError("LOTWISE_KURSE_TAG_TAKT") from None
        self.takt = max(takt, quelle.KLEINSTER_TAKT)
        self._datei = m.pfad / "kurse_tag.json"
        self._sperre = threading.Lock()                 # ein Lauf zur selben Zeit
        self._stand = self._lesen()
        self._im_lauf = 0

    # --- Zustand ---
    def _lesen(self):
        try:
            d = json.loads(self._datei.read_text(encoding="utf-8"))
            if isinstance(d["zuletzt"], (int, float)) and isinstance(d["anfragen"], int) and isinstance(d["plaetze"], dict):
                return d
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return {"tag": None, "zuletzt": 0, "anfragen": 0, "aus": None, "plaetze": {}, "abend": None}

    def _merken(self):
        try:
            dateien.schreibe_ganz(self._datei, json.dumps(self._stand).encode())
        except OSError as e:                            # im Speicher gilt er weiter
            log.warning("kurse_tag zustand nicht gespeichert klasse=%s", type(e).__name__)

    def _heute(self, jetzt):
        tag = jetzt.astimezone(handelszeiten.ZONE).date().isoformat()
        if self._stand.get("tag") != tag:
            self._stand.update(tag=tag, anfragen=0, aus=None, plaetze={})
        return self._stand

    def _platz(self, platz):
        return self._stand["plaetze"].setdefault(platz, {"geladen": [], "handel": False, "fehler": 0, "netz": 0, "zu": None, "bis": None})

    def _ruht(self, p):
        """Warum der Platz gerade ruht (fehler | feiertag bis Tagesende, netz bis zu einer Zeit) oder None."""
        return None if p["bis"] and self.m.uhr() >= p["bis"] else p["zu"]

    def zugestimmt(self):
        return zustimmung.gueltig(getattr(self.m.app.state, "konten", None), self.quelle)

    def stand(self) -> dict:
        """Für die Oberfläche: warum heute nichts mehr kommt (None: alles gut), {Platz: Grund}, der ruht, und die Zahl der Anfragen."""
        s = self._stand
        heute = s.get("tag") == self.m.jetzt().astimezone(handelszeiten.ZONE).date().isoformat()
        ruht = {platz: g for platz, p in s["plaetze"].items() if (g := self._ruht(p))} if heute else {}
        grund = heute and GRUND.get(s["aus"]) or next((g for g in ("fehler", "netz", "feiertag") if g in ruht.values()), None)
        return {"grund": grund, "ruht": ruht, "anfragen": s["anfragen"] if heute else 0, "hoechstens": self.quelle.MAX_JE_TAG}

    # --- Ziele ---
    def _regeln(self, mcon):
        return mcon.execute("SELECT id, ziel_id, zustand, zustand_vor, pause_bis, parameter FROM regel WHERE gruppe = 'kurs' AND ziel = 'papier'").fetchall()

    def _hindernis(self, dcon, p, regel):
        """Warum eine Kursregel tagsüber nie geprüft werden kann: abends (Art des Papiers) | waehrung | None."""
        r = dcon.execute("SELECT art, kursquelle, ist_index FROM papier WHERE id = ?", (p["id"],)).fetchone()
        prozent = dcon.execute("SELECT 1 FROM buchung WHERE papier_id = ? AND einheit = 'prozent' LIMIT 1", (p["id"],)).fetchone()
        if r["art"] in OHNE or r["kursquelle"] != "yahoo" or r["ist_index"] or prozent or not ISIN.fullmatch(p["isin"]):
            return "abends"
        return "waehrung" if json.loads(regel["parameter"]).get("waehrung", self.quelle.WAEHRUNG) != self.quelle.WAEHRUNG else None

    def _ziele(self, n) -> dict:
        """{ISIN: Zeile aus quellplatz oder None} der Zielpapiere eines Kontos."""
        mcon = mdb.oeffnen(n)
        try:
            e = mdb.einstellungen(mcon)
            if not e["kurse_tag"] or e["aus"]:
                return {}
            regeln = [r for r in self._regeln(mcon) if melder.aktiv(r, self.m.jetzt_text())]
            if not regeln:
                return {}
            dcon, k = self._depot(n)
            try:
                isins = {p["isin"] for r in regeln if (p := ausloeser_kurs.papier(dcon, r["ziel_id"])) and not self._hindernis(dcon, p, r)}
                if isins:
                    isins &= ausloeser_kurs.offene(dcon, k).keys()
            finally:
                dcon.close()
            return {i: mcon.execute("SELECT * FROM quellplatz WHERE isin = ? AND quelle = ?", (i, self.quelle.KENNUNG)).fetchone() for i in isins}
        finally:
            mcon.close()

    def _depot(self, n):
        from lotwise.web.app import oeffne
        self.m.warten(n.id)                             # Leser desselben Kontos gehen vor
        dcon = oeffne(self.m.app, n)
        return dcon, melder.Kontext(n, self.m.jetzt(), self.m.zone, depot_db.datenstand(dcon), melder=self.m)

    def _abgelaufen(self, zeile, tage=NEU_TAGE) -> bool:
        return self.m.jetzt() - mdb.zeit_aus(zeile["bestimmt"]) >= dt.timedelta(tage)

    def _suchlage(self, zeile) -> str:
        """platz | sucht | kein_platz"""
        if zeile is None:
            return "sucht"
        if self._abgelaufen(zeile):
            return "sucht"
        return "platz" if zeile["platz"] else "kein_platz" if self._abgelaufen(zeile, SUCHE_TAGE) else "sucht"

    # --- Lauf ---
    def lauf(self) -> str:
        if not self.erlaubt:
            return "aus"
        if self.zugestimmt() is None:                   # vor allem anderen: ohne Bestätigung keine Anfrage
            return "ohne_zustimmung"
        with self._sperre:
            return self._lauf()

    def _lauf(self):
        jetzt = self.m.jetzt()
        boerse = jetzt - dt.timedelta(minutes=self.quelle.VERZOEGERUNG_MIN)      # so weit reichen die Daten
        s = self._heute(jetzt)
        if 0 <= self.m.uhr() - s["zuletzt"] < self.takt - 5:
            return "wartet"
        if self.abgeschlossen(s["tag"]):
            return "geschlossen"
        if s["aus"]:
            return "abgeschaltet"
        offen = [p for p in self.quelle.PLAETZE if handelszeiten.offen(p, boerse) and not self._ruht(self._platz(p))]
        if not offen:
            return "geschlossen"
        ziele, lagen = {}, {}

        def sammeln(n):                                 # auch die Suchlage: eine unlesbare Zeile trifft nur ihr Konto
            papiere = self._ziele(n)
            lagen[n.id] = {i: (self._suchlage(z), z) for i, z in papiere.items()}
            ziele[n.id] = n, papiere
        fehler = self.m._je_konto(sammeln)
        fest, suchend = {}, set()
        for je in lagen.values():
            for isin, (lage, zeile) in je.items():
                if lage == "platz":
                    fest[isin] = zeile["platz"]
                elif lage == "sucht":
                    suchend.add(isin)
        suchend -= fest.keys()
        if not suchend and not set(fest.values()) & set(offen):
            return "fehler" if fehler else "nichts"
        s["zuletzt"], self._im_lauf = self.m.uhr(), 0
        self._merken()
        kurse, gescheitert = {}, False
        for platz in self.quelle.PLAETZE:
            gesucht = {i for i, p in fest.items() if p == platz} | suchend
            if platz not in offen or s["aus"]:
                suchend = set()                         # erst wenn dieser Platz gelesen ist, zählt der nächste
            elif gesucht:
                erg = self._holen(platz, gesucht)
                kurse.update(erg.kurse)
                suchend = set() if erg.fehler or self._ruht(self._platz(platz)) else suchend - erg.kurse.keys()
                gescheitert |= bool(erg.fehler)
        fehler += self.m._je_konto(lambda n: n.id in ziele and ziele[n.id][1] and self._konto_fertig(*ziele[n.id], kurse, suchend))
        log.info("kurse_tag anfragen=%d papiere=%d", self._im_lauf, len(kurse))
        if self.zugestimmt() is None:
            return "ohne_zustimmung"
        return "fehler" if fehler or gescheitert else "ok"

    def _holen(self, platz, isins) -> Abruf:
        p = self._platz(platz)
        p["zu"] = p["bis"] = None                       # eine Pause ist hier vorbei
        try:
            erg = self.quelle.abrufen(platz, isins, set(p["geladen"]), self.m.jetzt() - dt.timedelta(minutes=FRISCH_MIN), self._zaehlen)
        except Exception as e:                          # unerwartet: wie ein Fehlschlag, nichts gespeichert
            log.error("kurse_tag klasse=%s", type(e).__name__)
            erg = Abruf(fehler="unerwartet")
        p["geladen"] = sorted({*p["geladen"], *erg.geladen})[-FRISCH_MIN - 15:]
        p["handel"] = p["handel"] or erg.handel
        if erg.fehler in GRUND:
            if erg.fehler == "429" or self._stand["anfragen"] >= self.quelle.MAX_JE_TAG:
                self._stand["aus"] = erg.fehler
        elif erg.fehler == "netz":
            p["netz"] += 1
            if p["netz"] >= FEHLER_FOLGE:
                p.update(zu="netz", bis=self.m.uhr() + NETZ_PAUSE_S, netz=0)
        elif erg.fehler and erg.fehler != "ohne_zustimmung":
            p["fehler"] += 1
            if p["fehler"] >= FEHLER_FOLGE:
                p["zu"] = "fehler"
        else:
            p["fehler"] = p["netz"] = 0
            if not erg.fehler and not p["handel"] and erg.bis and handelszeiten.anlauf_vorbei(platz, erg.bis):
                p["zu"] = "feiertag"
        if erg.fehler:
            log.warning("kurse_tag fehler=%s", erg.fehler)
        self._merken()
        return erg

    def _zaehlen(self, *a, **kw):
        """Jede Anfrage an die Quelle: Grenzen, Abstand, Zähler."""
        s = self._stand
        if s["anfragen"] >= self.quelle.MAX_JE_TAG or self._im_lauf >= self.quelle.MAX_JE_ABRUF:
            raise Abruffehler("grenze")
        if self._im_lauf:
            self.schlafen(self.quelle.ABSTAND_S)
        if self.zugestimmt() is None:                   # mitten im Lauf zurückgenommen: sofort Schluss
            raise Abruffehler("ohne_zustimmung")
        self._im_lauf += 1
        s["anfragen"] += 1
        if s["anfragen"] == self.quelle.MAX_JE_TAG * 8 // 10:
            log.warning("kurse_tag 80 Prozent der Anfragen dieses Tages verbraucht")
        return self._netz(*a, **kw)

    # --- Speichern ---
    def _speichern(self, n, papiere, kurse, ohne) -> dict:
        """Gibt {ISIN: Kurs mit prozent} der Sprünge über die Grenze, die auch der vorige Kurs schon zeigte (in dieselbe Richtung)."""
        eigene = {i: kurse[i] for i in papiere if i in kurse}
        jetzt, schief, bestaetigt = self.m.jetzt_text(), {}, {}
        if eigene:
            dcon, k = self._depot(n)
            try:
                schief = {i: a for i, x in eigene.items() if abs(a := self._abstand(dcon, k, x)) > ABWEICHUNG}
            finally:
                dcon.close()

        def schreiben(c):
            for i, x in eigene.items():
                c.execute("INSERT OR REPLACE INTO quellplatz(isin, quelle, platz, bestimmt) VALUES (?, ?, ?, ?)", (i, self.quelle.KENNUNG, x.platz, jetzt))
                if i not in schief:
                    c.execute("""INSERT INTO kurs_tag(isin, preis, waehrung, zeit, quelle, platz) VALUES (?, ?, ?, ?, ?, ?)
                                 ON CONFLICT(isin) DO UPDATE SET preis = excluded.preis, waehrung = excluded.waehrung, zeit = excluded.zeit,
                                 quelle = excluded.quelle, platz = excluded.platz WHERE excluded.zeit >= kurs_tag.zeit""",
                              (i, x.preis, x.waehrung, mdb.jetzt_utc(x.zeit), self.quelle.KENNUNG, x.platz))
            for i in ohne & papiere.keys():
                if papiere[i] is None or self._abgelaufen(papiere[i]):      # sonst läuft die Frist der Suche weiter
                    c.execute("INSERT OR REPLACE INTO quellplatz(isin, quelle, platz, bestimmt) VALUES (?, ?, NULL, ?)", (i, self.quelle.KENNUNG, jetzt))
            alt = mdb.wert(c, ABWEICHEND) or {}
            heute = self._stand["tag"]
            bisher = alt.get("isin", {}) if alt.get("tag") == heute else {}
            neu = {i: x for i, x in bisher.items() if i not in eigene}
            for i, a in schief.items():
                x, zeit, vorher = eigene[i], mdb.jetzt_utc(eigene[i].zeit), bisher.get(i)
                neu[i] = [zeit, a > 0]
                if vorher and vorher[0] < zeit and vorher[1] == (a > 0):
                    bestaetigt[i] = {"preis": x.preis, "waehrung": x.waehrung, "zeit": zeit, "platz": x.platz,
                                     "verzoegert": self.quelle.VERZOEGERUNG_MIN, "prozent": round(a * 100, 6)}
            if neu != bisher:
                mdb.setze_einstellung(c, ABWEICHEND, {"tag": heute, "isin": neu})
        mcon = mdb.oeffnen(n)
        try:
            with mdb.sperre(self.m.app, n):
                mdb.schreibe(mcon, schreiben)
        finally:
            mcon.close()
        return bestaetigt

    def _konto_fertig(self, n, papiere, kurse, ohne):
        spruenge = self._speichern(n, papiere, kurse, ohne)
        mcon = mdb.oeffnen(n)
        try:                                            # aus der Tabelle: was beim letzten Lauf warten musste, kommt noch dran
            frisch = {r["isin"]: {**dict(r), "verzoegert": self.quelle.VERZOEGERUNG_MIN} for r in mcon.execute(
                "SELECT * FROM kurs_tag WHERE quelle = ? AND zeit >= ?", (self.quelle.KENNUNG, mdb.jetzt_utc(self.m.uhr() - FRISCH_MIN * 60)))}
        finally:
            mcon.close()
        frisch = {i: r for i, r in frisch.items() if i in papiere}
        if frisch or spruenge:
            self.m.auswerten_tagsueber(n, frisch, spruenge)

    def _abstand(self, dcon, k, x) -> float:
        """Abstand zum letzten Schlusskurs (Euro, heutige Stückelung) als Anteil; 0, wenn er sich nicht rechnen lässt. Zu weit daneben ist es
        ein Ausreißer, ein Split, der noch nicht gebucht ist, oder ein Einbruch: Zwei Kurse nacheinander meldet Lotwise zum Prüfen."""
        p = ausloeser_kurs.papier(dcon, x.isin)
        schluss = ausloeser_kurs.letzter_schluss_eur(dcon, k, p["id"], x.zeit.astimezone(handelszeiten.ZONE).date().isoformat())
        eur = ausloeser_kurs.in_euro(dcon, x.preis, x.waehrung, k.heute.isoformat())
        return eur / schluss[1] - 1 if schluss is not None and eur is not None else 0

    def abgeschlossen(self, tag) -> bool:
        """Ist der Kurslauf am Abend dieses Tages gelaufen?"""
        return (self._stand.get("abend") or "") >= tag

    def abend(self, termin):
        """Nach dem täglichen Kurslauf für diesen Termin (Sekunden seit 1970; ein versäumter läuft am nächsten Morgen nach): Ab jetzt gilt der
        Schlusskurs. Ein Termin, bevor Xetra schließt, bringt für seinen Tag noch keinen."""
        d = dt.datetime.fromtimestamp(termin, handelszeiten.ZONE)
        with self._sperre:                              # ein Lauf, der noch holt, schreibt danach nichts mehr
            if d.time() >= handelszeiten.ZEITEN["Xetra"][1]:
                self._stand["abend"] = d.date().isoformat()
                self._merken()
            self._leeren()

    def _leeren(self):
        def konto(n):
            mcon = mdb.oeffnen(n)
            try:
                with mdb.sperre(self.m.app, n):
                    mdb.schreibe(mcon, lambda c: c.execute("DELETE FROM kurs_tag"))
            finally:
                mcon.close()
        self.m._je_konto(konto)

    # --- für die Oberfläche ---
    def regel_stand(self, n) -> dict:
        """{Regel: {"stand", "platz"}} der scharfen und ausgelösten Kursregeln: platz (wird dort geprüft) | sucht | kein_platz |
        abweichend (letzter Kurs zu weit neben dem Schlusskurs) | frage (zu einer Kapitalmaßnahme oder einem Split offen) | waehrung | abends."""
        mcon = mdb.oeffnen(n)
        try:
            regeln = [r for r in self._regeln(mcon) if melder.aktiv(r, self.m.jetzt_text())]
            if not regeln:
                return {}
            aus, schief = {}, mdb.wert(mcon, ABWEICHEND) or {}
            schief = schief.get("isin", ()) if schief.get("tag") == self.m.jetzt().astimezone(handelszeiten.ZONE).date().isoformat() else ()
            dcon, k = self._depot(n)
            try:
                for r in regeln:
                    p = ausloeser_kurs.papier(dcon, r["ziel_id"])
                    if p is None:
                        continue
                    zeile = mcon.execute("SELECT * FROM quellplatz WHERE isin = ? AND quelle = ?", (p["isin"], self.quelle.KENNUNG)).fetchone()
                    stand = self._hindernis(dcon, p, r) or ("frage" if ausloeser_kurs.frage_offen(dcon, k, p["isin"]) else "abweichend" if p["isin"] in schief else self._suchlage(zeile))
                    aus[r["id"]] = {"stand": stand, "platz": zeile["platz"] if zeile and stand in ("platz", "abweichend") else None}
            finally:
                dcon.close()
            return aus
        finally:
            mcon.close()

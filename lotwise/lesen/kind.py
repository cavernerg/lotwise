"""PDF lesen und Seitenbilder nur im Kindprozess.

Die Datei geht über stdin hinein, das Ergebnis über stdout heraus; stderr wird verworfen.
Von der Umgebung erbt das Kind nur UMGEBUNG. Vor der Arbeit setzt das Kind
RLIMIT_AS, RLIMIT_CPU, RLIMIT_NOFILE=0 und RLIMIT_NPROC=0: danach kann es weder Dateien noch Netzverbindungen noch
Prozesse öffnen. Darüber hinaus sperrt sperren.py alles, was es zum Lesen nicht braucht. Die Wanduhr hält der Elternprozess.
Unter Windows gibt es keine Grenzen, die Schnittstelle ist gleich.
Speicher: Gelesen wird zuerst mit wenig (STUFEN), das reicht für jeden Beleg der Bank; nur eine große Datei oder ein Scan bekommt mehr und
belegt dafür zwei Plätze (lotwise/plaetze.py). Wird der Speicher des Containers trotzdem knapp, beendet der Kernel zuerst ein Kind, nie den Server.
Was an seinen Grenzen gescheitert ist, rechnet nicht noch einmal (_GEMERKT); ein teures Seitenbild auch nicht (_BILDER).
Ein Kind je Datei, mit einer Ausnahme: `filtern` prüft viele Dateien desselben ZIP in einem Kind nur auf aktive Inhalte, ohne sie zu lesen.
"""
import collections
import contextlib
import hashlib
import json
import logging
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from lotwise import plaetze

from . import antwort, erkennung, formate, sperren, textgewinnung

# PyMuPDF lädt Kodierungen erst beim Lesen nach; mit RLIMIT_NOFILE=0 ginge das nicht mehr
for _k in ("raw_unicode_escape", "unicode_escape", "latin_1", "cp1252", "utf_16_be", "utf_16_le", "ascii"):
    __import__("encodings." + _k)
hashlib.sha256(b"")          # ebenso: der erste Aufruf richtet OpenSSL ein

WURZEL = Path(__file__).resolve().parents[2]
# Adressraum je Kind; gut 80 MiB davon sind Programmcode, den sich alle Kinder teilen. (Einheiten, Adressraum, Datei höchstens)
STUFEN = ((1, 152 * 2**20, 2 * 2**20), (plaetze.GROSS, 240 * 2**20, None))
# Rechenzeit: ein Beleg mit 300 Seiten braucht auf einem PC 5 s, auf einem kleinen Einplatinenrechner das Fünffache; ein Seitenbild unter 1 s
CPU = {"lesen": 30, "seitenbild": 15, "filtern": 30}
GRENZEN = {"speicher": STUFEN[-1][1], "cpu": 30}
WANDUHR = 60
# filtern: so viel bekommt ein Kind höchstens; es hat die große Stufe, die eine einzelne Datei mit 20 MB prüft. Größere Dateien gehen einzeln
SAMMEL_DATEIEN, SAMMEL_BYTES, SAMMEL_DATEI_BYTES = 100, 16 * 2**20, STUFEN[0][2]
SAMMEL_DATEI_S = 15               # so lange darf eine Datei darin dauern, die erste mit dem Start des Kinds; der ganze Stapel WANDUHR
MAX_AUSGABE = {"lesen": 2 * 2**20, "seitenbild": 6 * 2**20 + 2**16}      # Seitenbild: textgewinnung.PIXEL_HOECHSTENS zu 3 Byte, auch ungepackt
_SPEICHER, _ABBRUCH, _SEITE = 3, 2, 4         # so beendet sich das Kind selbst; jedes andere Ende kam von außen, etwa beim Start
# Auch SIGTRAP: abort() darf sich mit sperren.aufrufe kein SIGABRT schicken und endet dann am Haltebefehl des Prozessors (amd64 SIGSEGV, arm64 SIGTRAP)
_ABSTURZ = {-getattr(signal, n) for n in ("SIGSEGV", "SIGABRT", "SIGBUS", "SIGFPE", "SIGILL", "SIGTRAP") if hasattr(signal, n)} if os.name != "nt" else set()
_CPU_ENDE = -signal.SIGXCPU if hasattr(signal, "SIGXCPU") else None
UMGEBUNG = ("SYSTEMROOT", "LD_LIBRARY_PATH", "LANG", "LC_ALL", "LC_CTYPE")   # mehr erbt das Kind nicht, vor allem keine Geheimnisse
_GEMERKT, GEMERKT_HOECHSTENS = collections.OrderedDict(), 1000       # (Auftrag, SHA-256, Angaben) -> (Grund, Ende, Ursache)
_BILDER, BILDER_BYTES, BILD_TEUER_S = collections.OrderedDict(), 8 * 2**20, 3      # dieselben Schlüssel -> PNG, das lange gedauert hat
_merken = threading.Lock()
log = logging.getLogger("lotwise.lesen")
GEPRUEFT = b"\n"         # schreibt das Kind vor der Antwort, sobald feststeht: keine aktiven Inhalte (für JSON nur ein Zeilenende)


class KindFehler(Exception):
    def __init__(self, grund, ende=None, ursache=None):
        super().__init__(grund)
        self.grund, self.ende = grund, ende          # ende: Rückgabewert des Prozesses, wenn es einen gab
        self.ursache = ursache or grund              # was wirklich geschah, wenn der Grund nur „ungeprueft“ sagt


def an_der_datei(e) -> bool:
    """Liegt das Scheitern an der Datei selbst (sie risse die Grenzen wieder), nicht an der Last des Rechners?"""
    return e.ende is not None and e.ende in {_SPEICHER, _ABBRUCH, _CPU_ENDE, *_ABSTURZ} or e.ursache in ("ausgabe_zu_gross", "antwort")


def im_kind(auftrag, daten, sha=None, **kw):
    """auftrag "lesen" -> dict (zustand gelesen|abgewiesen|fehler; abgewiesen auch, wenn das Kind endete, bevor es die Datei auf aktive Inhalte
    geprüft hatte: Ungeprüftes wird nie gespeichert; mit `voruebergehend`, wenn das nicht an der Datei lag und ein neuer Versuch lohnt); "seitenbild" (seite, dpi) -> PNG-Bytes oder KindFehler.
    daten: Bytes oder eine Funktion, die sie liefert; sie wird erst gerufen, wenn der Platz frei ist (wer wartet, hält keine Datei im Speicher).
    sha: SHA-256 der Datei, wenn bekannt; was schon gescheitert ist, braucht dann gar keinen Platz.
    Wirft plaetze.Abgebrochen, wenn der Aufrufer weg ist."""
    if auftrag not in AUFTRAEGE:
        raise ValueError("auftrag")
    sperren.melden()
    try:
        aus = _gemerkt(auftrag, sha, kw) if sha else None
        aus = _mit_platz(auftrag, daten, kw) if aus is None else aus
        return _antwort(aus) if auftrag == "lesen" else aus
    except KindFehler as e:
        if auftrag == "lesen":
            if e.grund == "ungeprueft":
                log.warning("lesen abgewiesen grund=ungeprueft ende=%s", e.ende)
                return {"zustand": "abgewiesen", "grund": "nicht prüfbar", **({} if an_der_datei(e) else {"voruebergehend": True})}
            return {"zustand": "fehler", "grund": e.grund}
        raise


def _antwort(aus) -> dict:
    try:
        return antwort.pruefen(aus)
    except ValueError:
        log.warning("lesen antwort in unerwarteter form bytes=%d", len(aus))       # nie den Inhalt
        raise KindFehler("antwort" if aus.startswith(GEPRUEFT) else "ungeprueft", ursache="antwort") from None


def _schluessel(auftrag, sha, kw):
    return auftrag, sha, json.dumps(kw, sort_keys=True)


def _gemerkt(auftrag, sha, kw):
    with _merken:
        k = _schluessel(auftrag, sha, kw)
        if k in _GEMERKT:
            raise KindFehler(*_GEMERKT[k])
        return _BILDER.get(k)


def _mit_platz(auftrag, daten, kw):
    for einheiten, speicher, hoechstens in STUFEN:
        letzte = hoechstens is None
        with plaetze.platz(einheiten):
            inhalt = [daten() if callable(daten) else daten]
            if not letzte and len(inhalt[0]) > hoechstens:
                del inhalt                            # beim Warten auf den großen Platz liegt sie nicht im Speicher
                continue
            sha = hashlib.sha256(inhalt[0]).hexdigest()
            if (aus := _gemerkt(auftrag, sha, kw)) is not None:
                return aus
            start = time.monotonic()
            try:
                aus = _starte(auftrag, inhalt.pop(), kw, grenzen={"speicher": speicher, "cpu": CPU[auftrag]})
            except KindFehler as e:
                if not letzte and (e.ende == _SPEICHER or e.ende in _ABSTURZ):
                    continue                          # mit wenig Speicher ging es nicht: einmal mit mehr
                if an_der_datei(e):
                    with _merken:
                        _GEMERKT[_schluessel(auftrag, sha, kw)] = (e.grund, e.ende, e.ursache)
                        while len(_GEMERKT) > GEMERKT_HOECHSTENS:
                            _GEMERKT.popitem(last=False)
                raise
            if auftrag == "seitenbild" and time.monotonic() - start >= BILD_TEUER_S:
                with _merken:
                    _BILDER[_schluessel(auftrag, sha, kw)] = aus
                    while sum(map(len, _BILDER.values())) > BILDER_BYTES:
                        _BILDER.popitem(last=False)
            return aus


# Als Erstes im Kind: Reicht der Speicher des Containers nicht, wählt der Kernel dieses Kind (den eigenen Wert darf jeder Prozess erhöhen)
_ZUERST = "o = open('/proc/self/oom_score_adj', 'w'); o.write('1000'); o.close(); " if sys.platform.startswith("linux") else ""


def filtern(dateien) -> dict:
    """Viele Dateien aus derselben Quelle (ein ZIP) nur auf das prüfen, was auch „lesen“ vor allem anderen prüft. dateien: [(SHA-256, holen)].
    Zurück {SHA-256: None (darf gespeichert werden) oder der Grund der Abweisung}. Was fehlt, ist nicht geprüft und gehört einzeln durch im_kind:
    zu große Dateien und alles, worauf ein Kind nicht mehr geantwortet hat, weil es vorher endete. Ein Kind bekommt nur diese Dateien, nie die
    eines anderen Uploads. Wirft plaetze.Abgebrochen, wenn der Aufrufer weg ist."""
    sperren.melden()
    with _merken:                                     # was schon einmal ein Kind umgeworfen hat, risse die anderen mit
        offen = [(sha, holen) for sha, holen in dict(dateien).items() if _schluessel("lesen", sha, {}) not in _GEMERKT]
    aus = {}
    while offen:
        with plaetze.platz(plaetze.GROSS):
            offen = _stapel(offen, aus)
    return aus


def _stapel(offen, aus) -> list:
    """Ein Kind für die nächsten Dateien; schreibt die Urteile nach aus und gibt, was für das nächste bleibt."""
    p = _prozess("filtern", {}, {"speicher": STUFEN[-1][1], "cpu": CPU["filtern"]})
    ende, zeilen, erwartet, summe, n = time.monotonic() + WANDUHR, queue.SimpleQueue(), [], 0, 0

    def lies():
        while zeile := p.stdout.readline(500):
            zeilen.put(zeile)
        zeilen.put(b"")
    threading.Thread(target=lies, daemon=True).start()
    try:
        for sha, holen in offen:
            if plaetze.abgebrochen():
                raise plaetze.Abgebrochen
            inhalt = holen()
            if len(inhalt) <= SAMMEL_DATEI_BYTES:
                if len(erwartet) >= SAMMEL_DATEIEN or summe + len(inhalt) > SAMMEL_BYTES:
                    break
                erwartet.append(sha)
                summe += len(inhalt)
                with contextlib.suppress(OSError):     # das Kind ist schon weg: dann fehlt gleich die Antwort
                    p.stdin.write(len(inhalt).to_bytes(4, "big") + inhalt)
            n += 1
        with contextlib.suppress(OSError):
            p.stdin.close()
        for sha in erwartet:
            aus[sha] = _urteil(_warte(zeilen, min(ende, time.monotonic() + SAMMEL_DATEI_S)), sha)
    except ValueError:
        log.warning("filtern abgebrochen dateien=%d geprueft=%d", len(erwartet), sum(s in aus for s in erwartet))
    finally:
        p.kill()
        p.wait()
    return offen[n:]


def _warte(zeilen, bis) -> bytes:
    while True:
        try:
            return zeilen.get(timeout=max(0.01, min(0.2, bis - time.monotonic())))
        except queue.Empty:
            if plaetze.abgebrochen():
                raise plaetze.Abgebrochen from None
            if time.monotonic() >= bis:
                return b""


def _urteil(zeile, sha):
    """Der Grund aus einer Antwortzeile oder None; ValueError, wenn sie nicht ganz da ist, eine andere Form hat oder eine andere Datei meint."""
    r = json.loads(zeile) if zeile.endswith(b"\n") else None
    if not isinstance(r, dict) or set(r) != {"sha256", "grund"} or r["sha256"] != sha:
        raise ValueError
    if r["grund"] is not None and (not isinstance(r["grund"], str) or r["grund"] not in textgewinnung.GRUENDE):
        raise ValueError
    return r["grund"]


def _starte(auftrag, daten, kw, modul=__name__, grenzen=None, wanduhr=None):
    p = _prozess(auftrag, kw, grenzen, modul)
    grenze = MAX_AUSGABE.get(auftrag, MAX_AUSGABE["lesen"])
    teile, zu_gross = [], []

    def lies():
        n = 0
        while block := p.stdout.read(65536):
            n += len(block)
            if n > grenze:
                zu_gross.append(True)
                p.kill()
                break
            teile.append(block)

    def gescheitert(grund, code=None):
        leser.join(5)                 # was das Kind vor seinem Ende noch geschrieben hat
        ungeprueft = auftrag == "lesen" and not b"".join(teile).startswith(GEPRUEFT)
        return KindFehler("ungeprueft" if ungeprueft else grund, code, grund)

    ende = time.monotonic() + (WANDUHR if wanduhr is None else wanduhr)
    leser = threading.Thread(target=lies, daemon=True)
    leser.start()
    try:
        p.stdin.write(daten)
        p.stdin.close()
    except OSError:
        pass
    del daten                     # das Kind hat sie jetzt; zweimal im Speicher wäre sie sonst, solange es liest
    # erst den Leser abwarten: nur er weiß, ob die Ausgabe zu groß war, auch wenn er unter Last spät drankommt
    while leser.is_alive() and time.monotonic() < ende and not plaetze.abgebrochen():
        leser.join(min(0.2, max(0, ende - time.monotonic())))
    if leser.is_alive() and plaetze.abgebrochen():
        p.kill()
        p.wait()
        raise plaetze.Abgebrochen
    try:
        if leser.is_alive():
            raise subprocess.TimeoutExpired("kind", 0)
        p.wait(timeout=max(0, ende - time.monotonic()))
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        raise gescheitert("zeitlimit") from None
    if zu_gross:
        raise gescheitert("ausgabe_zu_gross")
    if p.returncode != 0:
        kernel = -signal.SIGKILL if hasattr(signal, "SIGKILL") else None         # Speicher des Containers war knapp
        gruende = {_SPEICHER: "speicher", kernel: "speicher", _CPU_ENDE: "zeitlimit", _SEITE: "seite"}
        raise gescheitert(gruende.get(p.returncode, "abbruch"), p.returncode)
    return b"".join(teile)


def _prozess(auftrag, kw, grenzen=None, modul=__name__):
    code = f"import sys; sys.path.insert(0, {str(WURZEL)!r}); {_ZUERST}import {modul} as m; m._kind()"
    cfg = json.dumps({"kw": kw, "grenzen": grenzen or GRENZEN})
    return subprocess.Popen([sys.executable, "-I", "-c", code, auftrag, cfg], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            env={k: os.environ[k] for k in UMGEBUNG if k in os.environ}, start_new_session=True)


# --- im Kind ---

# Mehrere Belege in einer Datei: ein Merkmal, das je Beleg einmal vorkommt, mit zwei verschiedenen Werten,
# oder zwei verschiedene Titelzeilen. Gleiche Werte (Kopf auf jeder Seite) zählen einmal; ein Titel zählt nur als eigene Zeile,
# nie im Fließtext. Im Zweifel mehrere: der Nutzer kann mit „Das ist nur ein Beleg“ antworten.
EINMAL = [re.compile(p) for p in (
    r"^Belegnummer (\d+ / \d+)", r"^Schlusstag \S+ Ordernummer (\d+)", r"^Ihr Depot Nr\. ([\d ]+)$", r"^Ihre Depotnummer ([\d ]+)$",
    r"^((?:Gutschrift|Belastung) mit Wert .*)", r"^(Wir (?:überweisen|belasten) den Betrag .*)", r"^CorpID: (\S+)$",
    r"Alter Saldo per (\d\d\.\d\d\.\d{4})", r"^Referenznummer:? (\d+)$", r"^\d+ \d+ \d+ (DE\d\d(?: \d{4}){4} \d\d)\b")]
TITEL = [(art, re.compile(p)) for art, p in (
    ("abrechnung", r"Abrechnung: (?:Kauf|Verkauf|Rückgabe|Zeichnung) von Wertpapieren.*"), ("vorab", r"Vorabpauschale"),
    ("thesaurierung", r"Ertragsthesaurierung"), ("dividende", r"(?:Storno einer )?Dividendengutschrift"),
    ("ausschuettung", r"(?:Storno einer )?Ertragsgutschrift"), ("kupon", r"(?:Storno einer )?Kupongutschrift"),
    ("rueckzahlung", r"Kapitalrückzahlung \S+"), ("ankuendigung", r"Vorankündigung .+"),
    ("konto", r"Kontoauszug(?: vom \d\d\.\d\d\.\d{4} bis \d\d\.\d\d\.\d{4})?"),
    ("jahresdepotauszug", r"Ihr Jahresdepotauszug\*? zum \d{1,2}\. \w+ \d{4}(?: für Depot [\d ]+)?"),
    ("jahresdepotauszug", r"Jahresdepotauszug per \d\d\.\d\d\.\d{4}"),
    ("kundenreporting", r"Ihr Kundenreporting"), ("kundenreporting", r"Bestandsaufstellung per \d\d\.\d\d\.\d{4}"),
    ("ertraegnis", r"Ihre Erträgnisaufstellung für Ihre Steuererklärung"), ("ertraegnis", r"Erträgnisaufstellung über.*"),
    ("steuer", r"(?:Ihre )?Jahressteuerbescheinigung"))]


ANSCHRIFT = re.compile(r"^\d{5} \S")     # Postleitzahl im Anschriftfeld: ein Brief beginnt


EINMAL_NAME = ["Belegnummer", "Ordernummer", "Depotnummer", "Depotnummer", "Gutschrift- bzw. Belastungszeile",
               "Überweisungszeile", "CorpID", "Alter Saldo", "Referenznummer", "IBAN"]
VERDECKT = {"Depotnummer", "IBAN"}          # nach außen nur die Endung


def _zeige(name, wert):
    return "…" + re.sub(r"\D", "", wert)[-2:] if name in VERDECKT else wert


# Belegarten ohne eigene Buchungen (lang, doppelseitig gedruckt, Briefkopf auf jeder Seite): dort zählen nur harte Widersprüche
OHNE_BUCHUNG = {"ertraegnis", "steuer", "jahresdepotauszug", "kundenreporting"}
_DEPOT_IM_TITEL = re.compile(r"\d{3} ?\d{7} ?\d{2}")
_STICHTAG = re.compile(r"\d{1,2}\.(?: \w+ |\d\d\.)\d{4}")


def _harte_widersprueche(titel) -> list[str]:
    """Für Belege ohne eigene Buchungen: zwei verschiedene Depotnummern in Titeln oder zwei Stichtage im selben Titel."""
    aus = []
    nummern = list(dict.fromkeys(re.sub(r"\D", "", m.group()) for _, _, z in titel for m in _DEPOT_IM_TITEL.finditer(z)))
    if len(nummern) > 1:
        aus.append("Depotnummer im Titel zweimal: " + " und ".join("…" + n[-2:] for n in nummern[:3]))
    for p in dict.fromkeys(p for _, p, _ in titel):
        tage = list(dict.fromkeys(d for _, p2, z in titel if p2 == p for d in _STICHTAG.findall(z)))
        if len(tage) > 1:
            aus.append("Tag im Titel zweimal: " + " und ".join(tage[:3]))
    return aus


def mehrere_merkmale(t) -> list[str]:
    """Was auf mehrere Belege in der Datei deutet (leer = ein Beleg): ein Einmal-Merkmal mit zwei Werten, Titel zweier
    Belegarten, ein Titel mit zwei Werten oder zwei Seiten, die mit Anschrift und Titel wie ein Briefanfang aussehen."""
    zeilen = [" ".join(z[2].split()) for z in t.zeilen]
    titel = [(art, m.pattern, z) for z in dict.fromkeys(zeilen) for art, m in TITEL if m.fullmatch(z)]
    if titel and all(art in OHNE_BUCHUNG for art, _, _ in titel):
        return _harte_widersprueche(titel)        # Briefkopf auf jeder Seite allein genügt dort nie (Betrieb, 13 Fehlalarme)
    aus = []
    anfaenge = sorted(s for s in {z[0] for z in t.zeilen}
                      if any(ANSCHRIFT.match(" ".join(z[2].split())) for z in t.zeilen if z[0] == s)
                      and any(m.fullmatch(" ".join(z[2].split())) for z in t.zeilen if z[0] == s for _, m in TITEL))
    if len(anfaenge) > 1:
        aus.append("Briefanfang auf den Seiten " + ", ".join(map(str, anfaenge)))
    for name, muster in zip(EINMAL_NAME, EINMAL):
        werte = list(dict.fromkeys(m.group(1).strip() for z in zeilen if (m := muster.search(z))))
        if len(werte) > 1:
            aus.append(f"{name} zweimal: " + " und ".join(_zeige(name, w) for w in werte[:3]))
    if len({art for art, _, _ in titel}) > 1:
        aus.append("Titel verschiedener Belegarten: " + " | ".join(dict.fromkeys(z for _, _, z in titel)))
    else:
        for p in dict.fromkeys(p for _, p, _ in titel):
            werte = [z for _, p2, z in titel if p2 == p]
            if len(werte) > 1:
                aus.append("Titel zweimal: " + " | ".join(werte[:3]))
    return aus


def mehrere_belege(t) -> bool:
    return bool(mehrere_merkmale(t))


def _ein_beleg(t):
    """Typ und Extrakt. Bricht ein Leser an einem unvollständigen oder seltsamen Text ab, wird daraus ein Extrakt mit Urteil
    pruefen (nie ein Absturz des ganzen Lesens); der Grund nennt nur die Fehlerklasse."""
    typ = erkennung.erkenne(t)
    leser = erkennung.LESER.get(typ)
    if leser is None:
        return typ, None
    try:
        return typ, leser(t)
    except Exception as x:
        e = formate.extrakt(f"db.{typ}", "abbruch", t, typ)
        e.update(urteil="pruefen", gruende=[f"Leser abgebrochen: {type(x).__name__}"])
        return typ, e


def _lesen(daten, geprueft=None):
    try:
        t = textgewinnung.text(daten, geprueft)
    except textgewinnung.Abgewiesen as e:
        return {"zustand": "abgewiesen", "grund": e.grund}
    aus = {"zustand": "gelesen", "technik": t.technik, "textweg": t.textweg, "seiten": t.seiten,
           "rechtecke": {f"{s}/{n}": list(r) for s, n, _, r in t.zeilen}}
    typ, e = _ein_beleg(t)
    merkmale = mehrere_merkmale(t)
    if merkmale:              # nie von selbst gebucht; der Extrakt (als ein Beleg gelesen) dient nur der Antwort „ein_beleg“
        if e is not None:
            e = {**e, "urteil": "pruefen", "mehrere": merkmale,
                 "gruende": [*(e.get("gruende") or []), "mehrere Belege vermutet: " + "; ".join(merkmale)]}
        return {**aus, "belegart": "mehrere", "extrakt": e}
    if typ is None:          # Schreiben ohne erkannten Belegtyp: nur Merkmale (Wahrheitswerte, ISINs), das Einlesen entscheidet
        e = formate.extrakt("schreiben", "1", t, None)
        e.update(urteil="pruefen", gruende=["Belegtyp nicht erkannt"], schreiben=erkennung.schreiben_merkmale(t))
    return {**aus, "belegart": typ, "extrakt": e}


def _geprueft():
    sys.stdout.buffer.write(GEPRUEFT)
    sys.stdout.buffer.flush()


def _filtern(daten):
    """daten: je Datei vier Bytes Länge und der Inhalt. Eine Zeile je Datei, sofort geschrieben: Endet das Kind, gilt das Übrige als ungeprüft."""
    ab = 0
    while ab < len(daten):
        n = int.from_bytes(daten[ab:ab + 4], "big")
        inhalt, ab = daten[ab + 4:ab + 4 + n], ab + 4 + n
        _antworte(inhalt, textgewinnung.nur_filtern(inhalt))
    return b""


def _antworte(inhalt, grund):
    sys.stdout.buffer.write(json.dumps({"sha256": hashlib.sha256(inhalt).hexdigest(), "grund": grund}).encode() + b"\n")
    sys.stdout.buffer.flush()


AUFTRAEGE = {"filtern": _filtern, "lesen": lambda daten: json.dumps(_lesen(daten, _geprueft), ensure_ascii=False).encode(),
             "seitenbild": lambda daten, seite, dpi=110: textgewinnung.seitenbild(daten, seite, dpi)}


def _grenzen(g):
    try:
        import resource
    except ImportError:          # Windows: keine Grenzen
        return
    sperren.dateien()            # vor RLIMIT_NOFILE=0: das Anlegen braucht einen Dateideskriptor
    resource.setrlimit(resource.RLIMIT_AS, (g["speicher"], g["speicher"]))
    resource.setrlimit(resource.RLIMIT_CPU, (g["cpu"], g["cpu"] + 1))
    resource.setrlimit(resource.RLIMIT_NOFILE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
    sperren.aufrufe()            # zuletzt: danach lassen sich auch Grenzen nicht mehr setzen


def _kind(auftraege=AUFTRAEGE):
    auftrag, cfg = sys.argv[1], json.loads(sys.argv[2])
    daten = sys.stdin.buffer.read()
    _grenzen(cfg["grenzen"])
    try:
        aus = auftraege[auftrag](daten, **cfg["kw"])
        sys.stdout.buffer.write(aus)
        sys.stdout.buffer.flush()
    except MemoryError:
        os._exit(_SPEICHER)
    except textgewinnung.KeineSeite:
        os._exit(_SEITE)
    except BaseException as e:
        os._exit(_SPEICHER if textgewinnung.speicher_fehlt(e) else _ABBRUCH)
    os._exit(0)

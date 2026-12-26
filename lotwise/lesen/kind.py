"""PDF lesen und Seitenbilder nur im Kindprozess.

Die Datei geht über stdin hinein, das Ergebnis über stdout heraus; stderr wird verworfen.
Von der Umgebung erbt das Kind nur UMGEBUNG. Vor der Arbeit setzt das Kind
RLIMIT_AS, RLIMIT_CPU, RLIMIT_NOFILE=0 und RLIMIT_NPROC=0: danach kann es weder Dateien noch Netzverbindungen noch
Prozesse öffnen. Die Wanduhr hält der Elternprozess. Unter Windows gibt es keine Grenzen, die Schnittstelle ist gleich.
"""
import ctypes
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import erkennung, formate, textgewinnung

# PyMuPDF lädt Kodierungen erst beim Lesen nach; mit RLIMIT_NOFILE=0 ginge das nicht mehr
for _k in ("raw_unicode_escape", "unicode_escape", "latin_1", "cp1252", "utf_16_be", "utf_16_le", "ascii"):
    __import__("encodings." + _k)

WURZEL = Path(__file__).resolve().parents[2]
GRENZEN = {"speicher": 256 * 2**20, "cpu": 30}
WANDUHR = 60
MAX_AUSGABE = {"lesen": 2 * 2**20, "seitenbild": 20 * 2**20}
_SPEICHER, _ABBRUCH, _SEITE = 3, 2, 4         # so beendet sich das Kind selbst; jedes andere Ende kam von außen, etwa beim Start
UMGEBUNG = ("SYSTEMROOT", "LD_LIBRARY_PATH", "LANG", "LC_ALL", "LC_CTYPE")   # mehr erbt das Kind nicht, vor allem keine Geheimnisse
GLEICHZEITIG = threading.BoundedSemaphore(2)    # höchstens zwei Kindprozesse, der Rest wartet (Speicher)
log = logging.getLogger("lotwise.lesen")
_LANDLOCK = {}
_ISIN = re.compile(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b")


class KindFehler(Exception):
    def __init__(self, grund, ende=None):
        super().__init__(grund)
        self.grund, self.ende = grund, ende          # ende: Rückgabewert des Prozesses, wenn es einen gab


def im_kind(auftrag, daten, **kw):
    """auftrag "lesen" -> dict (zustand gelesen|abgewiesen|fehler); "seitenbild" (seite, dpi) -> PNG-Bytes oder KindFehler.
    daten: Bytes oder eine Funktion, die sie liefert; sie wird erst gerufen, wenn der Platz frei ist (wer wartet, hält keine Datei im Speicher)."""
    if auftrag not in AUFTRAEGE:
        raise ValueError("auftrag")
    _landlock_melden()
    try:
        with GLEICHZEITIG:
            aus = _starte(auftrag, daten() if callable(daten) else daten, kw)
    except KindFehler as e:
        if auftrag == "lesen":
            return {"zustand": "fehler", "grund": e.grund}
        raise
    return json.loads(aus) if auftrag == "lesen" else aus


def _starte(auftrag, daten, kw, modul=__name__, grenzen=None, wanduhr=None):
    code = f"import sys; sys.path.insert(0, {str(WURZEL)!r}); import {modul} as m; m._kind()"
    cfg = json.dumps({"kw": kw, "grenzen": grenzen or GRENZEN})
    p = subprocess.Popen([sys.executable, "-I", "-c", code, auftrag, cfg], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         env={k: os.environ[k] for k in UMGEBUNG if k in os.environ})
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

    ende = time.monotonic() + (WANDUHR if wanduhr is None else wanduhr)
    leser = threading.Thread(target=lies, daemon=True)
    leser.start()
    try:
        p.stdin.write(daten)
        p.stdin.close()
    except OSError:
        pass
    # erst den Leser abwarten: nur er weiß, ob die Ausgabe zu groß war, auch wenn er unter Last spät drankommt
    leser.join(max(0, ende - time.monotonic()))
    try:
        if leser.is_alive():
            raise subprocess.TimeoutExpired("kind", 0)
        p.wait(timeout=max(0, ende - time.monotonic()))
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        raise KindFehler("zeitlimit") from None
    if zu_gross:
        raise KindFehler("ausgabe_zu_gross")
    if p.returncode != 0:
        zeit = {getattr(signal, n) for n in ("SIGXCPU", "SIGKILL") if hasattr(signal, n)}
        raise KindFehler("zeitlimit" if -p.returncode in zeit else {_SPEICHER: "speicher", _SEITE: "seite"}.get(p.returncode, "abbruch"), p.returncode)
    return b"".join(teile)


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


def _lesen(daten):
    try:
        t = textgewinnung.text(daten)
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


AUFTRAEGE = {"lesen": lambda daten: json.dumps(_lesen(daten), ensure_ascii=False).encode(),
             "seitenbild": lambda daten, seite, dpi=110: textgewinnung.seitenbild(daten, seite, dpi)}


LANDLOCK_ABI, LANDLOCK_ANLEGEN, LANDLOCK_EINSCHRAENKEN, KEINE_NEUEN_RECHTE = 1, 444, 446, 38


def _landlock(pruefen=False):
    """Linux: Landlock mit leerer Erlaubnis, danach kein Zugriff auf irgendeine Datei (auch nicht Löschen, Leeren,
    Umbenennen). True, wenn eingeschränkt (bzw. bei pruefen: wenn verfügbar)."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        abi = libc.syscall(LANDLOCK_ANLEGEN, None, 0, LANDLOCK_ABI)
        if abi < 1 or pruefen:
            return abi >= 1
        bits = 13 + (abi >= 2) + (abi >= 3) + (abi >= 5)        # alle Dateirechte der vorhandenen ABI
        attr = ctypes.c_uint64((1 << bits) - 1)
        fd = libc.syscall(LANDLOCK_ANLEGEN, ctypes.byref(attr), ctypes.c_size_t(8), 0)
        if fd < 0 or libc.prctl(KEINE_NEUEN_RECHTE, 1, 0, 0, 0) != 0 or libc.syscall(LANDLOCK_EINSCHRAENKEN, fd, 0) != 0:
            return False
        os.close(fd)
        return True
    except (OSError, AttributeError):
        return False


def _landlock_melden():
    if "geprueft" not in _LANDLOCK:
        _LANDLOCK["geprueft"] = True
        if sys.platform.startswith("linux") and not _landlock(pruefen=True):
            log.warning("landlock nicht verfuegbar, Kindprozess nur mit Ressourcengrenzen")


def _grenzen(g):
    try:
        import resource
    except ImportError:          # Windows: keine Grenzen
        return
    _landlock()                  # vor RLIMIT_NOFILE=0: das Anlegen braucht einen Dateideskriptor
    resource.setrlimit(resource.RLIMIT_AS, (g["speicher"], g["speicher"]))
    resource.setrlimit(resource.RLIMIT_CPU, (g["cpu"], g["cpu"] + 1))
    resource.setrlimit(resource.RLIMIT_NOFILE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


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
    except BaseException:
        os._exit(_ABBRUCH)
    os._exit(0)

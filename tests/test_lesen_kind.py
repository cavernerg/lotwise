"""Kindprozess. Grenzen wirken nur unter Linux; die Schnittstelle ist überall gleich.

Die bösartigen Aufträge unten laufen im Kind mit genau denselben Grenzen wie das Lesen (kind._kind).
"""
import ctypes
import errno
import io
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

from lotwise import plaetze
from lotwise.lesen import antwort, kind, sperren, textgewinnung
from tests.muster import pdf

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Grenzen nur unter Linux")


def _datei(daten):
    try:
        open(__file__, "rb").close()
        return b"offen"
    except OSError as e:
        return b"gesperrt " + type(e).__name__.encode()


def _netz(daten):
    try:
        socket.socket(socket.AF_INET, socket.SOCK_STREAM).close()
        return b"offen"
    except OSError as e:
        return b"gesperrt " + type(e).__name__.encode()


def _prozess(daten):
    try:
        pid = os.fork()
    except OSError as e:
        return b"gesperrt " + type(e).__name__.encode()
    if pid == 0:
        os._exit(0)
    return b"offen"


def _speicher(daten):
    return bytes(bytearray(1 << 30))[:2]


def _schleife(daten):
    while True:
        pass


def _umgebung(daten):
    return "\n".join(sorted(os.environ)).encode() + b"|" + "|".join(os.environ.values()).encode()


def _schlafen(daten):
    time.sleep(30)


def _laut(daten):
    sys.stderr.write("GEHEIM-STDERR\n")
    sys.stderr.flush()
    return b"x" * (kind.MAX_AUSGABE["lesen"] + 10)


def _versuch(tu):
    """Harmlose Fassungen dessen, was ein übernommener Leser versuchen könnte."""
    try:
        tu()
    except OSError as e:            # nur EPERM ist die Antwort der Sperre; alles andere hieße, dass der Kernel den Aufruf ausgeführt hat
        return b"gesperrt" if e.errno == errno.EPERM else b"ausgefuehrt " + errno.errorcode.get(e.errno, "?").encode()
    return b"offen"


def _syscall(nummer, *args):
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return libc.syscall(nummer, *args)


def _fremder_speicher(server):
    puffer = ctypes.create_string_buffer(8)
    stueck = (ctypes.c_uint64 * 2)(ctypes.addressof(puffer), 8)
    fremd = (ctypes.c_uint64 * 2)(id(puffer), 8)
    r = _syscall({"x86_64": 310, "aarch64": 270}[os.uname().machine], server, ctypes.byref(stueck), 1, ctypes.byref(fremd), 1, 0)
    if r < 0 and ctypes.get_errno() != errno.EFAULT:              # EFAULT: erlaubt, nur die geratene Adresse passte nicht
        raise OSError(ctypes.get_errno(), "process_vm_readv")


# server, nice und kerne kommen vom Test: Das Kind darf sie selbst nicht erfragen, der Versuch ginge sonst an niemanden
AUSBRUCH = {
    "signal_server": lambda k: os.kill(k["server"], 0),
    "signal_alle": lambda k: os.kill(-1, 0),
    "rechte": lambda k: os.chmod(k["pfad"], 0o600),
    "zeiten": lambda k: os.utime(k["pfad"]),
    "ordner": lambda k: os.mkdir(k["pfad"] + ".neu"),
    "vorrang": lambda k: os.setpriority(os.PRIO_PROCESS, k["server"], k["nice"]),
    "vorrang_lesen": lambda k: os.getpriority(os.PRIO_PROCESS, k["server"]),
    "kerne": lambda k: os.sched_setaffinity(k["server"], k["kerne"]),
    "kerne_lesen": lambda k: os.sched_getaffinity(k["server"]),
    "speicher_lesen": lambda k: _fremder_speicher(k["server"]),
    "groesse": lambda k: os.stat(k["pfad"]),
}


def _ausbruch(daten, was, **k):
    return _versuch(lambda: AUSBRUCH[was](k))


def _absturz(daten):
    if b"SCHLAF" in daten:
        time.sleep(60)
    if b"ABORT" in daten:             # wie eine C-Bibliothek, der der Speicher ausgeht
        ctypes.CDLL(None).abort()
    if b"SPAET" in daten:             # wie beim Lesen des Textes: die Prüfung auf aktive Inhalte ist schon durch
        kind._geprueft()
    ctypes.string_at(0)


def _antworten(daten):
    if b"SPAET" in daten:
        kind._geprueft()
    return daten.partition(b"|")[2]


OOM = Path("/proc/self/oom_score_adj")
OOM_WERT = OOM.read_bytes().strip() if OOM.exists() else b""       # beim Laden gelesen: Nach den Grenzen geht im Kind keine Datei mehr auf


BOESE = {"ausbruch": _ausbruch, "ausbruch_ohne_landlock": _ausbruch, "ausbruch_ohne_sperren": _ausbruch, "lesen": _absturz, "datei": _datei, "netz": _netz, "prozess": _prozess, "speicher": _speicher, "schleife": _schleife,
         "schlafen": _schlafen, "laut": _laut, "umgebung": _umgebung, "opfer": lambda daten: OOM_WERT}


def _kind():
    if sys.argv[1] in ("ausbruch_ohne_landlock", "ausbruch_ohne_sperren"):
        sperren.dateien = lambda: False
    if sys.argv[1] == "ausbruch_ohne_sperren":
        sperren.aufrufe = lambda: False
    kind._kind(BOESE)


def _kind_antwort():
    kind._kind({"lesen": _antworten})


def boese(auftrag, **kw):
    return kind._starte(auftrag, b"%PDF-", {}, modul="tests.test_lesen_kind", **kw)


def test_lesen_im_kind_liefert_extrakt_und_rechtecke():
    r = kind.im_kind("lesen", pdf.pdf(pdf.abrechnung(), "A"))
    assert (r["zustand"], r["belegart"], r["technik"], r["textweg"]) == ("gelesen", "wertpapierabrechnung", "A", "tounicode_entfernt")
    assert r["extrakt"]["urteil"] == "sicher", r["extrakt"]["gruende"]
    q = r["extrakt"]["vorgaenge"][0]["fundstellen"]["isin"]
    x0, y0, x1, y1 = r["rechtecke"][f"{q['seite']}/{q['zeile']}"]
    assert x0 < x1 and y0 < y1


def test_ertrag_im_kind():
    r = kind.im_kind("lesen", pdf.pdf(pdf.ertrag(), "C"))
    assert r["belegart"] == "dividende" and r["extrakt"]["urteil"] == "sicher"


def test_unbekannter_beleg_nur_mit_merkmalen():
    """Ohne erkannten Belegtyp: kein Leser, nur Merkmale des Schreibens (Wahrheitswerte, ISINs), nie Text."""
    r = kind.im_kind("lesen", pdf.pdf([[(17, 1, "Liebe Kundin")]], "C"))
    assert (r["zustand"], r["belegart"], r["extrakt"]["belegart"], r["extrakt"]["urteil"]) == ("gelesen", None, None, "pruefen")
    assert r["extrakt"]["schreiben"] == {"vorgang": False, "massnahme": False, "isin": []} and r["extrakt"]["vorgaenge"] == []


@pytest.mark.parametrize("daten,grund", [(b"kein pdf", "kein PDF"),
                                         (pdf.mit_javascript(pdf.pdf(pdf.abrechnung())), "aktive Inhalte"),
                                         (pdf.verschluesselt(pdf.pdf(pdf.abrechnung())), "verschlüsselt")])
def test_abgewiesen(daten, grund):
    assert kind.im_kind("lesen", daten) == {"zustand": "abgewiesen", "grund": grund}


@pytest.mark.parametrize("technik", ["A", "C"])
def test_seitenbild_im_kind(technik):
    assert kind.im_kind("seitenbild", pdf.pdf(pdf.abrechnung(), technik), seite=1, dpi=60).startswith(b"\x89PNG")


def test_seitenbild_ausserhalb_ist_fehler():
    with pytest.raises(kind.KindFehler) as e:
        kind.im_kind("seitenbild", pdf.pdf(pdf.abrechnung()), seite=5)
    assert e.value.grund == "seite"
    with pytest.raises(kind.KindFehler) as e:
        kind.im_kind("seitenbild", b"kein PDF", seite=1)
    assert (e.value.grund, e.value.ende) == ("abbruch", kind._ABBRUCH)


def test_kind_erbt_keine_geheimnisse(monkeypatch):
    """Ein PDF ist fremde Eingabe: der Prozess, der es liest, bekommt weder Geheimnisse noch andere Einstellungen."""
    monkeypatch.setenv("LOTWISE_OIDC_SECRET", "geheim-im-test")
    monkeypatch.setenv("IRGENDEIN_TOKEN", "geheim-im-test")
    namen, werte = boese("umgebung").split(b"|", 1)
    assert b"geheim-im-test" not in werte and b"LOTWISE_" not in namen and b"IRGENDEIN_TOKEN" not in namen


@pytest.mark.messung
def test_wanduhr_beendet_das_kind():
    t = time.monotonic()
    with pytest.raises(kind.KindFehler) as e:
        boese("schlafen", wanduhr=1)
    assert e.value.grund == "zeitlimit" and time.monotonic() - t < 10


def test_zu_viel_ausgabe_und_stderr_wird_nie_weitergereicht(capfd):
    with pytest.raises(kind.KindFehler) as e:
        boese("laut", wanduhr=300)    # unter Last braucht schon der Start des Kinds viele Sekunden
    assert e.value.grund == "ausgabe_zu_gross"
    assert "GEHEIM" not in capfd.readouterr().err


class _StockenderLeser:
    """Unter Last kommt der Lesefaden erst lange nach dem Ende des Kinds an die Reihe."""

    def __init__(self, daten):
        self.daten, self.erstes = io.BytesIO(daten), True

    def read(self, n):
        if self.erstes:
            self.erstes = False
            time.sleep(6)
        return self.daten.read(n)


class _BeendetesKind:
    returncode = 0

    def __init__(self, *a, **kw):
        self.stdin, self.stdout = io.BytesIO(), _StockenderLeser(kind.GEPRUEFT + b"x" * (kind.MAX_AUSGABE["lesen"] + 10))

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


def test_zu_viel_ausgabe_auch_wenn_der_leser_erst_nach_dem_kind_fertig_wird(monkeypatch):
    monkeypatch.setattr(kind.subprocess, "Popen", _BeendetesKind)
    with pytest.raises(kind.KindFehler) as e:
        kind._starte("lesen", b"%PDF-", {})
    assert e.value.grund == "ausgabe_zu_gross"


def test_ohne_zeit_zum_pruefen_wird_die_datei_abgewiesen(monkeypatch):
    _als_leser(monkeypatch)
    monkeypatch.setattr(kind, "WANDUHR", 1)
    assert kind.im_kind("lesen", b"%PDF- SCHLAF") == {"zustand": "abgewiesen", "grund": "nicht prüfbar", "voruebergehend": True}


@linux
@pytest.mark.parametrize("auftrag", ["datei", "netz", "prozess"])
def test_kind_kann_keine_dateien_netz_oder_prozesse_oeffnen(auftrag):
    assert boese(auftrag).startswith(b"gesperrt")


@linux
def test_bei_speichermangel_trifft_es_das_kind_nicht_den_server():
    """Der Kernel beendet den Prozess mit dem höchsten Wert zuerst."""
    assert boese("opfer") == b"1000" and int(OOM.read_text()) < 1000


@linux
def test_speicherbombe_wird_beendet():
    with pytest.raises(kind.KindFehler) as e:
        boese("speicher")
    assert e.value.grund == "speicher"


@linux
@pytest.mark.messung
def test_endlosschleife_endet_an_der_cpu_grenze():
    t = time.monotonic()
    with pytest.raises(kind.KindFehler) as e:
        boese("schleife", grenzen={**kind.GRENZEN, "cpu": 1}, wanduhr=30)
    assert e.value.grund == "zeitlimit" and time.monotonic() - t < 20


@linux
def test_grenzen_sind_im_kind_gesetzt():
    assert [s // 2**20 for _, s, _ in kind.STUFEN] == [152, 240] and kind.CPU == {"lesen": 30, "seitenbild": 15, "filtern": 30} and kind.WANDUHR == 60


def _a3_belege():
    from tests.test_lesen_bestand import POS
    from tests.test_lesen_ertraegnis import ABSCHNITTE
    from tests.test_lesen_konto import ERTRAG, KAUF, KO, auszug
    return [("kontoauszug", pdf.pdf(auszug(KAUF, ERTRAG, KO, je_seite=2), "A")), ("kundenreporting", pdf.pdf(pdf.bestand(POS))),
            ("ertraegnisaufstellung", pdf.pdf(pdf.ertraegnis(ABSCHNITTE))),
            ("jahressteuerbescheinigung", pdf.pdf(pdf.jahressteuerbescheinigung())),
            ("kapitalmassnahme", pdf.pdf(pdf.ankuendigung(), "B"))]


@pytest.mark.parametrize("typ,daten", _a3_belege(), ids=lambda x: x if isinstance(x, str) else "")
def test_belege_unter_den_grenzen_des_kinds(typ, daten):
    r = kind.im_kind("lesen", daten)
    assert (r["zustand"], r["belegart"]) == ("gelesen", typ)
    assert r["extrakt"]["urteil"] == "sicher", r["extrakt"]["gruende"]


# --- Absturz, Ausbruch, seltsame Antworten ---

def _als_leser(monkeypatch, einstieg="_kind"):
    """im_kind startet statt des Lesers den Auftrag „lesen“ aus dieser Datei, mit denselben Grenzen."""
    echt = kind.subprocess.Popen

    def popen(befehl, **kw):
        code = befehl[3].replace("import lotwise.lesen.kind as m; m._kind()", f"import tests.test_lesen_kind as m; m.{einstieg}()")
        assert code != befehl[3]
        return echt([*befehl[:3], code, *befehl[4:]], **kw)
    monkeypatch.setattr(kind, "subprocess", type("P", (), {**vars(kind.subprocess), "Popen": staticmethod(popen)}))


def test_abgestuerzter_leser_ist_ein_sauberer_fehler_und_gibt_den_platz_frei(monkeypatch):
    _als_leser(monkeypatch)
    for i in range(plaetze.EINHEITEN + 1):              # jedes Mal eine andere Datei: Ein gemerktes Scheitern bräuchte keinen Platz
        assert kind.im_kind("lesen", b"%%PDF- SPAET %d" % i) == {"zustand": "fehler", "grund": "abbruch"}
    assert not plaetze._belegt
    monkeypatch.undo()
    assert kind.im_kind("lesen", pdf.pdf(pdf.abrechnung()))["zustand"] == "gelesen"


def test_abgebrochenes_lesen_gibt_den_platz_frei(monkeypatch):
    _als_leser(monkeypatch)
    weg = threading.Event()
    threading.Timer(1.5, weg.set).start()
    start = time.monotonic()
    with plaetze.fuer("a", weg), pytest.raises(plaetze.Abgebrochen):
        kind.im_kind("lesen", b"%PDF- SCHLAF")
    assert time.monotonic() - start < 40 and not plaetze._belegt and not plaetze._schlange


def _scheitert(monkeypatch, *enden):
    """Das Kind endet der Reihe nach so, immer vor der Prüfung auf aktive Inhalte; danach liest es. Zurück: der Speicher je Lauf."""
    kind._GEMERKT.clear()
    enden, laeufe = list(enden), []

    def starte(auftrag, daten, kw, grenzen, **mehr):
        laeufe.append(grenzen["speicher"] // 2**20)
        if enden:
            raise kind.KindFehler("ungeprueft", enden.pop(0))
        return kind.GEPRUEFT + json.dumps(GELESEN).encode()
    monkeypatch.setattr(kind, "_starte", starte)
    return laeufe


def test_reicht_der_speicher_schon_zum_pruefen_nicht_liest_es_einmal_mit_mehr(monkeypatch):
    laeufe = _scheitert(monkeypatch, kind._SPEICHER)
    assert kind.im_kind("lesen", b"%PDF-a")["zustand"] == "gelesen" and laeufe == [152, 240]
    laeufe = _scheitert(monkeypatch, kind._SPEICHER, kind._SPEICHER)
    for _ in range(3):                                   # gemerkt: rechnet nicht noch einmal, und das Urteil bleibt dasselbe
        assert kind.im_kind("lesen", b"%PDF-b") == {"zustand": "abgewiesen", "grund": "nicht prüfbar"}
    assert laeufe == [152, 240] and not plaetze._belegt
    kind._GEMERKT.clear()


def test_vom_kernel_beendet_vor_der_pruefung_wird_nicht_gemerkt(monkeypatch):
    """Dem Container ging der Speicher aus: Diesmal wird nichts gespeichert, der nächste Versuch liest wieder."""
    laeufe = _scheitert(monkeypatch, -9)
    assert kind.im_kind("lesen", b"%PDF-c") == {"zustand": "abgewiesen", "grund": "nicht prüfbar", "voruebergehend": True}
    assert kind.im_kind("lesen", b"%PDF-c")["zustand"] == "gelesen" and laeufe == [152, 152]


@linux
def test_abort_ohne_erlaubtes_signal_gilt_als_absturz(monkeypatch):
    """Der Filter der Aufrufe verbietet dem Kind auch Signale an sich selbst; abort() endet trotzdem, und zwar als Absturz (_ABSTURZ)."""
    _als_leser(monkeypatch)
    with pytest.raises(kind.KindFehler) as e:
        kind._starte("lesen", b"%PDF- ABORT", {})
    assert e.value.ende in kind._ABSTURZ


def test_grosse_dateien_lassen_sich_mit_allen_sperren_pruefen_lesen_und_zeichnen():
    """Der Filter sieht alle Bytes und Objekte an; das muss in beide Stufen passen: knapp unter 2 MB in die erste, fast 20 MB in die zweite."""
    beleg = pdf.pdf(pdf.abrechnung())
    for mb, (_, speicher, _) in zip((1.9, 19), kind.STUFEN):
        daten = beleg + b"%" + (b"#41" + b"x" * 27) * int(mb * 2**20 / 30) + b"\n" + beleg[beleg.rindex(b"startxref"):]
        g = {"speicher": speicher, "cpu": 30}
        assert kind._antwort(kind._starte("lesen", daten, {}, grenzen=g))["zustand"] == "gelesen"
        assert kind._starte("seitenbild", daten, {"seite": 1, "dpi": 110}, grenzen=g).startswith(b"\x89PNG")


@linux
def test_datei_die_den_leser_wirklich_abstuerzen_laesst():
    """Geht MuPDF mitten im Text der Speicher aus, endet das Kind mit SIGSEGV; draußen ist das nur ein Fehler dieser einen Datei."""
    daten = pdf.formularbaum()
    assert len(daten) < 8000
    for _ in range(3):
        r = kind.im_kind("lesen", daten)
        assert r["zustand"] == "fehler" and r["grund"] in ("abbruch", "speicher")
    assert kind.im_kind("lesen", pdf.pdf(pdf.abrechnung()))["zustand"] == "gelesen"


def test_endet_der_leser_vor_der_pruefung_wird_die_datei_nicht_gespeichert(monkeypatch):
    """Der Leser stürzt an der Datei ab (unter Windows wird daraus eine Ausnahme): Sie täte es beim nächsten Versuch wieder."""
    _als_leser(monkeypatch)
    assert kind.im_kind("lesen", b"%PDF- frueh") == {"zustand": "abgewiesen", "grund": "nicht prüfbar"}


@pytest.mark.parametrize("ende, ursache, wieder", [(None, "zeitlimit", True), (-9, "speicher", True), (1, "abbruch", True), (kind._SPEICHER, "speicher", False), (kind._ABBRUCH, "abbruch", False),
                                                   (None, "ausgabe_zu_gross", False), *[(x, "abbruch", False) for x in sorted(kind._ABSTURZ)],
                                                   *([(kind._CPU_ENDE, "zeitlimit", False)] if kind._CPU_ENDE else [])])
def test_nur_was_an_der_last_liegt_gilt_als_voruebergehend(monkeypatch, ende, ursache, wieder):
    """Wanduhr, Kernel und ein gar nicht gestarteter Leser: ein neuer Versuch lohnt. Reißt die Datei selbst die Grenzen, ginge er genauso aus;
    das gilt auch, wenn das Urteil nur gemerkt ist."""
    kind._GEMERKT.clear()

    def starte(*a, **kw):
        raise kind.KindFehler("ungeprueft", ende, ursache)
    monkeypatch.setattr(kind, "_starte", starte)
    for _ in range(2):
        r = kind.im_kind("lesen", b"%PDF-d")
        assert r["grund"] == "nicht prüfbar" and r.get("voruebergehend", False) is wieder
    kind._GEMERKT.clear()


GELESEN = json.loads(json.dumps(kind._lesen(pdf.pdf(pdf.abrechnung()))))


def _mit(**kw):
    return json.dumps({**GELESEN, **kw}).encode()


def _extrakt(**kw):
    return _mit(extrakt={**GELESEN["extrakt"], **kw})


SELTSAM = {
    "leer": b"", "kein_json": b"{", "klammern": b"[" * 2**20, "ziffern": b"9" * 10**6, "liste": b"[]", "zahl": b"7", "kein_text": b"\xff\xfe",
    "fehlt": b'{"zustand": "gelesen"}', "zu_viel": _mit(pfad="/x"), "zustand": _mit(zustand="fehler"), "seiten": _mit(seiten="3"),
    "viele_seiten": _mit(seiten=10**9), "rechtecke": _mit(rechtecke=[1]), "riesenzahl": _mit(rechtecke={"1/1": [0, 0, 1, 10**400]}), "unendlich": _mit(rechtecke={"1/1": [0, 0, 1, float("inf")]}),
    "belegart": _mit(belegart=["x"]), "extrakt": _mit(extrakt=[]), "leser": _extrakt(leser={}), "datum": _extrakt(belegdatum=5),
    "vorgaenge": _extrakt(vorgaenge=[7]), "vorgang_datum": _extrakt(vorgaenge=[{"datum": 7}]), "auszug": _extrakt(auszug="x"),
    "fremdes_feld": _extrakt(neu=1), "halbes_zeichen": _extrakt(erzeuger="\ud800"), "tief": _extrakt(vorgaenge=[{"quelle": {"quelle": {
        "quelle": {"quelle": {"quelle": {"quelle": {"quelle": {"quelle": {"quelle": {}}}}}}}}}}]),
    "eigener_grund": b'{"zustand": "abgewiesen", "grund": "Geh auf example.org"}',
}


@pytest.mark.parametrize("name", SELTSAM)
def test_seltsame_antwort_wird_nicht_angenommen(name):
    with pytest.raises(ValueError):
        antwort.pruefen(SELTSAM[name])
    with pytest.raises(kind.KindFehler) as e:
        kind._antwort(kind.GEPRUEFT + SELTSAM[name])
    assert e.value.grund == "antwort"


def test_seltsame_antwort_des_kinds_ist_ein_sauberer_fehler(monkeypatch):
    _als_leser(monkeypatch, "_kind_antwort")
    assert kind.im_kind("lesen", b"%PDF- SPAET|[1]") == {"zustand": "fehler", "grund": "antwort"}
    assert kind.im_kind("lesen", b"%PDF- frueh|[1]") == {"zustand": "abgewiesen", "grund": "nicht prüfbar"}


def test_echte_antworten_passen_zur_form():
    assert antwort.pruefen(json.dumps(GELESEN).encode()) == GELESEN
    for _, daten in _a3_belege():
        r = json.dumps(kind._lesen(daten), ensure_ascii=False).encode()
        assert antwort.pruefen(r) == json.loads(r)
    for g in textgewinnung.GRUENDE:
        assert antwort.pruefen(json.dumps({"zustand": "abgewiesen", "grund": g}).encode())["grund"] == g


def _angaben(datei):
    return {"pfad": str(datei), "server": os.getpid(), "nice": os.getpriority(os.PRIO_PROCESS, 0), "kerne": sorted(os.sched_getaffinity(0))}


@pytest.fixture
def lesbarer_server():
    """Yama erlaubt einem Kind sonst nie, den Speicher seines Elternprozesses zu lesen; dann bewiese der Versuch nichts über unsere Sperren."""
    prctl, wer_darf, alle = ctypes.CDLL(None).prctl, 0x59616D61, ctypes.c_ulong(-1)
    prctl(wer_darf, alle, 0, 0, 0)
    yield
    prctl(wer_darf, ctypes.c_ulong(0), 0, 0, 0)


@linux
@pytest.mark.parametrize("was", AUSBRUCH)
def test_gegenprobe_ohne_sperren_gelingt_jeder_versuch(was, tmp_path, lesbarer_server):
    """Sonst sagte „gesperrt“ im nächsten Test nichts: Der Versuch muss sein Ziel treffen."""
    yama = Path("/proc/sys/kernel/yama/ptrace_scope")
    if was == "speicher_lesen" and yama.exists() and int(yama.read_text()) > 1:
        pytest.skip("dieser Rechner verbietet das Lesen fremden Speichers ganz")
    datei = tmp_path / "konten.sqlite"
    datei.write_text("x")
    assert kind._starte("ausbruch_ohne_sperren", b"%PDF-", {"was": was, **_angaben(datei)}, modul="tests.test_lesen_kind") == b"offen"


@linux
@pytest.mark.parametrize("auftrag", ["ausbruch", "ausbruch_ohne_landlock"])
@pytest.mark.parametrize("was", AUSBRUCH)
def test_kind_kommt_nicht_an_den_server_und_seine_dateien(auftrag, was, tmp_path, lesbarer_server):
    """Auch ohne Landlock (Kernel älter als 5.13): Der Filter der Aufrufe hält für sich allein."""
    datei = tmp_path / "konten.sqlite"
    datei.write_text("x")
    datei.chmod(0o640)
    r = kind._starte(auftrag, b"%PDF-", {"was": was, **_angaben(datei)}, modul="tests.test_lesen_kind")
    assert r == b"gesperrt", r
    assert datei.stat().st_mode & 0o777 == 0o640 and list(tmp_path.iterdir()) == [datei]


@linux
def test_beide_sperren_wirken_hier():
    assert sperren.aufrufe(pruefen=True) and sperren.stand() == "voll"


@pytest.mark.parametrize("filter_da,landlock_da,stand,im_log", [(True, True, "voll", ""), (True, False, "voll", "bleibt ueber seccomp abgeschottet"),
                                                                (False, True, "teilweise", "schutz=teilweise"), (False, False, "fehlt", "schutz=fehlt")])
def test_fehlende_sperren_stehen_einmal_im_log(monkeypatch, caplog, filter_da, landlock_da, stand, im_log):
    monkeypatch.setattr(sperren, "_STAND", {})
    monkeypatch.setattr(sperren.sys, "platform", "linux")
    monkeypatch.setattr(sperren, "aufrufe", lambda pruefen=False: filter_da)
    monkeypatch.setattr(sperren, "dateien", lambda pruefen=False: landlock_da)
    with caplog.at_level("INFO", "lotwise.lesen"):
        sperren.melden()
        sperren.melden()
    assert sperren.stand() == stand and len(caplog.records) == bool(im_log) and im_log in caplog.text

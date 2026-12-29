"""Oberflächentests mit Playwright (installiertes Chrome) gegen den echten Musterserver (Entwicklungsschalter, 127.0.0.1).
Je Test ein frischer Server mit eigener Wegwerf-Datenbank. Prüft nebenbei bei jeder Seite: keine Konsolenfehler, keine
Anfrage nach außen, kein waagerechtes Scrollen."""
import contextlib
import faulthandler
import os
import sys
import threading
import time
from pathlib import Path

import pytest

import muster_server as ms
from lotwise.lesen import kind
from tests import chrome
from tests.oberflaeche import seiten
from tests.oberflaeche.ersatz import Ersatz, am_server

FOTOS = Path(os.environ.get("LOTWISE_FOTOS", Path(__file__).parent / "fotos"))
GROESSEN = {1440: (1440, 900), 390: (390, 844)}

playwright = pytest.importorskip("playwright.sync_api")

if hasattr(time, "tzset"):          # Server und Browser (timezone_id) in derselben Zeitzone, wie im Container: Sonst hätten sie um Mitternacht verschiedene Tage
    os.environ["TZ"] = "Europe/Berlin"
    time.tzset()

# Obergrenzen, damit ein Hänger endet; gewartet wird immer auf einen Zustand, nie auf die Zeit. Sie sind weit, weil ein
# ausgelasteter Rechner alles um ein Vielfaches verlangsamt: eine knappe Grenze prüft dann nur die Last.
WARTEN = 60_000             # Millisekunden bis zu einem erwarteten Zustand
FRIST = int(os.environ.get("LOTWISE_TESTFRIST", "300"))   # Sekunden je Test; @pytest.mark.frist(n) für lange Tests
LAST = 3 if "PYTEST_XDIST_WORKER" in os.environ else 1    # neben anderen Arbeitern dauert jeder Test länger
playwright.expect.set_options(timeout=WARTEN)


def pytest_configure(config):
    config.addinivalue_line("markers", "frist(sekunden): harte Frist eines Oberflächentests")


@pytest.fixture(autouse=True)
def harte_frist(request, monkeypatch):
    """Ein Hänger endet als Fehler mit Testnamen und Stapelauszug, statt den Lauf endlos aufzuhalten. Playwright (sync) lässt
    sich nicht von außen unterbrechen; deshalb beendet die Frist den Prozess mit Rückgabewert 1."""
    m = request.node.get_closest_marker("frist")
    sekunden = (m.args[0] if m else FRIST) * LAST
    monkeypatch.setattr(kind, "WANDUHR", sekunden)      # sonst gilt ein PDF als unlesbar, wenn der Rechner 60 s nicht dazu kommt
    def abbruch():
        sys.stderr.write(f"\nHÄNGER: {request.node.nodeid} nach {sekunden} s abgebrochen\n")
        faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
        sys.stderr.flush()
        os._exit(1)
    t = threading.Timer(sekunden, abbruch)
    t.daemon = True
    t.start()
    yield
    t.cancel()


_BROWSER = {}


def _browser_schliessen():
    if _BROWSER:
        with contextlib.suppress(playwright.Error):     # abgestürzt: dann ist nichts mehr zu schließen
            _BROWSER["b"].close()
        _BROWSER["p"].stop()
        _BROWSER.clear()


@pytest.fixture
def browser():
    """Ein Browser je Prozess (Arbeiter); frisch ist je Test der Kontext (Seite)."""
    if _BROWSER and not _BROWSER["b"].is_connected():
        _browser_schliessen()
    if not _BROWSER:
        _BROWSER["p"] = playwright.sync_playwright().start()
        _BROWSER["b"] = chrome.starten(_BROWSER["p"], channel="chrome")
    return _BROWSER["b"]


@pytest.fixture
def browser_mit_speicher():
    """Ein Browser, der Seiten für „Zurück“ im Speicher behält wie bei jedem Nutzer; Playwright schaltet das sonst ab. Nie neben dem anderen offen."""
    _browser_schliessen()
    _BROWSER["p"] = playwright.sync_playwright().start()
    _BROWSER["b"] = chrome.starten(_BROWSER["p"], channel="chrome", ignore_default_args=["--disable-back-forward-cache"])
    yield _BROWSER["b"]
    _browser_schliessen()


@pytest.hookimpl(trylast=True)
def pytest_runtest_teardown(item, nextitem):
    """Vor einem Test außerhalb dieses Ordners ist der Browser zu: solange Playwright (sync) offen ist, kann im selben Faden niemand
    eine eigene Schleife (asyncio.run) oder ein zweites Playwright starten."""
    if nextitem is None or Path(__file__).parent not in nextitem.path.parents:
        _browser_schliessen()


@pytest.fixture
def server(tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    with ms.laufender_server(env, am_server) as basis:
        yield basis


@pytest.fixture
def server_mit_konto(tmp_path):
    """Musterserver, dazu Kontoauszüge und Buchungen von Hand (seiten.konto_einrichten)."""
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    seiten.konto_einrichten(env)
    with ms.laufender_server(env, am_server) as basis:
        yield basis


def konsolenfehler(m, basis):
    """Text der Meldung und, zu welcher Adresse sie gehört: Den Status nennt der Browser im Text, die Adresse nur daneben."""
    ort = (m.location or {}).get("url", "").removeprefix(basis)
    return f"{m.text} [{ort}]" if ort else m.text


def unterwegs(p, liste):
    """Wartet, bis in der Liste steht, was der Test dort sammelt, meist eine Anfrage, die er anhält. Dass ein Knopf schon „Wird gespeichert …“
    sagt oder eine Seite schon steht, heißt noch nicht, dass die Anfrage beim Test ist: Auf einem langsamen Rechner kommt sie später."""
    ende = time.monotonic() + WARTEN / 1000
    while not liste and time.monotonic() < ende:
        p.wait_for_timeout(20)
    assert liste, "Die erwartete Anfrage oder Meldung kam nicht: Der Test hätte nichts geprüft."


# Zwei Bildaufbauten abwarten: Danach ist geschehen, was die Seite schon vor sich hatte und was keine Anfrage ist. Ein Klick, der die Adresse
# ändert, zeichnet erst mit dem Ereignis danach; Rollen und Aufklappen melden sich ebenfalls erst mit dem nächsten Bild.
RUHE_JS = """async () => {
  for (let i = 0; i < 2; i++) await new Promise(f => requestAnimationFrame(() => setTimeout(f)));
  return !document.documentElement.hasAttribute('data-anfragen') && !document.body.hasAttribute('data-upload'); }"""


def ruhe(p, timeout=WARTEN):
    """Siehe Seite.ruhig."""
    ende = time.monotonic() + timeout / 1000
    while True:
        p.locator("html:not([data-anfragen]) body:not([data-upload])").wait_for(state="attached", timeout=max(1, (ende - time.monotonic()) * 1000))
        try:
            if p.evaluate(RUHE_JS):
                return
        except playwright.Error as f:                                      # inzwischen eine andere Seite geladen: dort weiter warten
            if "Execution context was destroyed" not in str(f):
                raise


def groesse(p, breite, hoehe):
    """Fenster ziehen und warten, bis Lotwise für die neue Breite neu gezeichnet hat (app.js: 150 ms danach), sonst liest der Test
    mitten hinein. Ein Zeichnen aus anderem Grund, etwa nach hell und dunkel, kommt früher und zählt nicht: Sonst hebt die nächste Größe
    diese auf, bevor die Seite sie bemerkt, und das Warten endet nie."""
    war, neu = p.evaluate("() => performance.getEntriesByName('lotwise:gezeichnet').length && performance.now()"), p.viewport_size["width"] != breite
    p.set_viewport_size({"width": breite, "height": hoehe})
    if war and neu:
        p.wait_for_function("war => performance.getEntriesByName('lotwise:gezeichnet').some(m => m.startTime > war + 145)", arg=war)
    ruhe(p)


class Seite:
    """Eine Seite mit Protokoll: Konsolenfehler, Seitenfehler, fremde Anfragen."""
    def __init__(self, browser, basis, breite=1440, schema="light", ersatz=True, auch=(), **kontext):
        w, h = GROESSEN.get(breite, (breite, 900))
        self.ctx = browser.new_context(viewport={"width": w, "height": h}, color_scheme=schema, accept_downloads=True, timezone_id="Europe/Berlin",
                                       is_mobile=breite < 500, has_touch=breite < 500, **{"locale": chrome.SPRACHE, **kontext})
        self.ctx.set_default_timeout(WARTEN)
        self.page = self.ctx.new_page()
        self.basis, self.breite, self.schema = basis, breite, schema
        self.fehler, self.fremd = [], []
        # expect_file_chooser() schaltet das Abfangen der Dateiauswahl erst beim Aufruf ein und wartet nicht darauf: Enter gleich danach
        # war manchmal schneller, und die Auswahl blieb unbemerkt. Mit einem ständigen Zuhörer ist es von Anfang an eingeschaltet.
        self.page.on("filechooser", lambda f: None)
        self.page.on("console", lambda m: self.fehler.append(konsolenfehler(m, basis)) if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.fehler.append(str(e)))
        self.page.on("request", lambda r: None if r.url.startswith((basis, "data:", "blob:", *auch)) else self.fremd.append(r.url))   # auch: z. B. der SSO-Testanbieter
        self.ersatz = Ersatz(basis)
        if ersatz:
            self.ersatz.einhaengen(self.page)
        am_server.fuer[basis] = self.ersatz if ersatz else None

    def oeffne(self, adresse="#/uebersicht"):
        """Frisch laden (ein reiner Wechsel der Sprungmarke lädt die Seite nicht neu). Vorher sind die Belegbilder der alten Seite da: Verlässt
        man sie mitten im Zeichnen, zeichnet der Server sie zu Ende und weist auf einem langsamen Rechner die der neuen Seite ab (429)."""
        self.page.wait_for_function("() => [...document.images].every(b => !b.src || b.complete)")
        self.page.goto("about:blank")
        self.page.goto(self.basis + "/" + adresse)
        self.page.locator("#seite :is(h1, h3)").first.wait_for()
        self.ruhig()
        if adresse in seiten.SCHRITTE:
            seiten.SCHRITTE[adresse](self.page)
            self.ruhig()
        return self.page

    def einzelheiten(self, bereich="#lauf"):
        """Upload-Ergebnis: „Einzelheiten anzeigen“ und jede Gruppe aufklappen; je Datei „Grund der Gruppe\nDateizeile“."""
        b = self.page.locator(bereich)
        e = b.locator("details", has=self.page.locator("summary", has_text="Einzelheiten anzeigen")).first
        if not e.evaluate("d => d.open"):
            e.locator("summary").first.click()
        b.locator(".gruppen > details.gruppe").first.wait_for()                # Inhalt entsteht beim Aufklappen
        aus = []
        gruppen = b.locator(".gruppen > details.gruppe")
        for i in range(gruppen.count()):
            g = gruppen.nth(i)
            kopf = g.locator("summary").inner_text()
            if not g.evaluate("d => d.open"):
                g.locator("summary").click()
            g.locator("li").first.wait_for()
            aus += [kopf + "\n" + t for t in g.locator("li").all_inner_texts()]
        return aus

    def aufklappen(self, *bereiche):
        """Zugeklappte Teile (details oder ein Knopf mit aria-expanded) so öffnen, wie man es mit der Maus tut."""
        for b in bereiche:
            d = self.page.locator(b).first
            d.wait_for()
            if d.evaluate("d => d.matches('button')"):
                if d.get_attribute("aria-expanded") == "false":
                    d.click()
                continue
            if not d.evaluate("d => d.open"):
                d.locator("summary").first.click()
                self.page.evaluate(RUHE_JS)                                    # manche Teile füllen sich erst mit dem Ereignis nach dem Aufklappen

    def ruhig(self, timeout=30000):
        """Wartet, bis keine Anfrage der App mehr läuft und ihre Antworten verarbeitet sind (<html data-anfragen>), kein Upload mehr
        läuft (<body data-upload>) und die Seite fertig gezeichnet hat, was schon angestoßen war (RUHE_JS)."""
        ruhe(self.page, timeout)

    def sauber(self, erlaubt=()):
        """Keine Konsolenfehler (außer erwarteten), keine fremden Anfragen, kein waagerechtes Scrollen."""
        fehler = [f for f in self.fehler if not any(e in f for e in erlaubt)]
        assert fehler == [], fehler
        assert self.fremd == [], self.fremd
        breite, innen = self.page.evaluate("document.documentElement.scrollWidth"), self.breite   # nicht innerWidth: wächst am Handy mit
        assert breite <= innen, f"waagerecht {breite} > {innen}"

    def foto(self, name, ganz=True, ruhig=True):
        """Handy in Bildschirmhöhe: ein Ganzseitenfoto zeigt die mitlaufende Kopfleiste mitten im Bild."""
        ganz = ganz and self.breite > 500
        FOTOS.mkdir(parents=True, exist_ok=True)
        if ganz:   # vom Seitenanfang: sonst stehen klebende Kopfzeilen und die Leiste im Ganzseitenfoto an der Scrollstelle
            self.page.evaluate("() => window.scrollTo(0, 0)")
        if ruhig:   # ruhig=False: z. B. mitten in einem absichtlich angehaltenen Upload
            self.ruhig()
        self.page.evaluate("() => document.fonts.ready")
        self.page.screenshot(path=str(FOTOS / f"{name}-{self.breite}-{'dunkel' if self.schema == 'dark' else 'hell'}.png"), full_page=ganz,
                             animations="disabled")

    def schliessen(self):
        self.page.unroute_all(behavior="ignoreErrors")
        self.ctx.close()


@pytest.fixture
def seite(browser, server):
    offen = []

    def neu(breite=1440, schema="light", ersatz=True):
        s = Seite(browser, server, breite, schema, ersatz)
        offen.append(s)
        return s
    yield neu
    for s in offen:
        s.schliessen()


@pytest.fixture
def seite_konto(browser, server_mit_konto):
    """Wie seite, dazu Kontoauszüge und Buchungen von Hand: so haben auch die Seite „Konten“ und ihre Listen Zeilen."""
    offen = []

    def neu(breite=1440, schema="light"):
        offen.append(Seite(browser, server_mit_konto, breite, schema))
        return offen[-1]
    yield neu
    for s in offen:
        s.schliessen()

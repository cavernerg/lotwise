"""Anfragen beim Start: Über HTTP/2 zählt am Reverse Proxy jede gleichzeitige Anfrage als Verbindung (nginx limit_conn). Lädt
die Oberfläche zu viel auf einmal, weist der Proxy Dateien ab, und die Seite bleibt auf dem Starthinweis stehen. Die Tests
halten jede Anfrage fest, bis keine neue mehr dazukommt, und zählen so, was ein Browser höchstens gleichzeitig offen hat."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

GLEICHZEITIG = 25     # höchstens gleichzeitig offene Anfragen beim ersten Aufbau
GESAMT = 80           # Anfragen des ersten Aufbaus und des ruhigen Nachladens zusammen
ANLEITUNG = Path(__file__).parents[2] / "docs" / "anmeldung.md"


class Zaehler:
    def __init__(self, page):
        self.page, self.offen, self.hoechstens, self.alle, self.welle = page, [], 0, [], []
        page.route(re.compile(r"^http"), self._halten)

    def _halten(self, r):
        self.offen.append(r)
        self.alle.append(re.sub(r"^https?://[^/]+", "", r.request.url))
        if len(self.offen) > self.hoechstens:
            self.hoechstens, self.welle = len(self.offen), [re.sub(r"^https?://[^/]+", "", x.request.url) for x in self.offen]

    def laufen(self, fertig, runden=60):
        """Wellen abarbeiten: warten, bis keine Anfrage mehr dazukommt, dann alle offenen beantworten; bis fertig() und Ruhe."""
        still = 0
        for _ in range(runden):
            n = -1
            while n != len(self.offen):
                n = len(self.offen)
                self.page.wait_for_timeout(120)
            still = 0 if self.offen else still + 1
            if still >= 3 and fertig():
                return
            weg, self.offen = self.offen, []
            for r in weg:
                r.fallback()
        raise AssertionError(f"nicht fertig geworden, offen: {self.offen}")


@pytest.mark.parametrize("breite", [1440, 390])
@pytest.mark.parametrize("adresse, da", [("#/uebersicht", "#depotwert"), ("#/belege", "#pfall, #belegInhalt .pliste li"), ("#/kaeufe?k=3", "#kaufAuszug"), ("#/charts/vergleich", "#seite h1"),
                                         ("#/einstellungen", "#seite h1"), ("#/einstellungen/papiere", "#h-pap"),
                                         ("#/einstellungen/benachrichtigungen", "#h-wege"), ("#/umsaetze", "#seite h1"), ("#/meldungen", "#seite h1")])
def test_wenige_anfragen_gleichzeitig(seite, adresse, da, breite):
    s = seite(breite)
    p = s.page
    z = Zaehler(p)
    p.evaluate("u => { setTimeout(() => { location.href = u; }, 0); }", s.basis + "/" + adresse)
    z.laufen(lambda: p.locator(da).count() > 0)
    print(f"{adresse} {breite}: höchstens {z.hoechstens} gleichzeitig, {len(z.alle)} zusammen")
    assert z.hoechstens <= GLEICHZEITIG, f"{z.hoechstens} gleichzeitig: {z.welle}"
    assert len(z.alle) <= GESAMT, len(z.alle)
    s.sauber()


def test_anleitung_laesst_genug_platz():
    """Was die Anleitung am Proxy empfiehlt, reicht für mehrere Tabs und Geräte hinter einer Adresse."""
    werte = [int(x) for x in re.findall(r"limit_conn \w+ (\d+);", ANLEITUNG.read_text(encoding="utf-8"))]
    assert werte and all(w >= max(100, 4 * GLEICHZEITIG) for w in werte), werte


def test_seite_laesst_sich_nicht_nachladen_sagt_es_ohne_schleife(seite):
    """Ein Teil der Oberfläche kommt nicht an (Proxy antwortet 503): ein Satz und ein Knopf, die übrigen Seiten gehen weiter,
    und die Seite lädt sich nie von selbst neu."""
    s = seite(1440)
    p = s.page
    geladen = []
    p.on("request", lambda r: geladen.append(r.url) if r.is_navigation_request() else None)
    p.route(re.compile(r".*/js/ansichten/belege\.js"), lambda r: r.fulfill(status=503, content_type="text/html", body="503"))
    p.goto(s.basis + "/#/uebersicht")
    p.locator("#depotwert").wait_for()
    p.locator("#nav a[href*=belege]").click()
    band = p.locator("#seite .fehlerband")
    expect(band).to_contain_text("ließ sich nicht laden")
    expect(band.locator("button")).to_have_text("Seite neu laden")
    p.wait_for_timeout(1500)
    assert len(geladen) == 1, geladen
    p.locator("#nav a[href*=uebersicht]").click()
    p.locator("#depotwert").wait_for()
    p.unroute(re.compile(r".*/js/ansichten/belege\.js"))
    p.locator("#nav a[href*=belege]").click()
    expect(band.or_(p.locator("#h-frage")).first).to_be_visible()
    if band.count():                                              # manche Browser merken sich den Fehlschlag bis zum Neuladen
        band.locator("button").click()
    p.locator("#h-frage").wait_for()

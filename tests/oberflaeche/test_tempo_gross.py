"""Neuladen der Seite bei einem erfundenen großen Konto (Größen in tests/oberflaeche/gross_konto.py): sofort ein Gerüst mit
Navigation, alle Anfragen gleichzeitig, Belege warten nicht auf das Depot, die Übersicht nicht auf die Prüfliste, einmal
gerechnet und gezeichnet, lange Kauflisten zuerst gekürzt. Dazu die Seite „Umsätze“ mit 20.000 Kontozeilen aus 360 Auszügen und
die Übersicht mit Zahlungen an jedem Tag aus den Kontoauszügen. Zeiten im Verhältnis zu einer Eichmessung (tempo.py)."""
import json
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche import gross_konto as gk
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.tempo import eichung, pruefe, zeichnungen
from tests.oberflaeche.test_umsaetze import _server

pytestmark = pytest.mark.messung


class Konto:
    """Liefert die Lese-Routen des großen Kontos; Pfade in halten bleiben unbeantwortet, bis freigeben() sie beantwortet
    (so lässt sich zeigen, was die Seite tut, während der Server das Depot noch zusammenstellt)."""
    def __init__(self, s, nur_mit_betrag=False):
        self.basis, self.nur_mit_betrag = s.basis, nur_mit_betrag
        self.antw = gk.Antworten(gk.depot(s.basis), status=gk._hole(s.basis, "/api/status"))
        d = self.antw.d                                           # an jedem Tag eine Zahlung: der teuerste Fall für „laut Kontoauszügen“
        d["kontofluss"] = {k: {"stufen": [[t, 10.0 * i] for i, t in enumerate(d["tage"], 1)], "guthaben": [[t, 5.0 * i] for i, t in enumerate(d["tage"], 1)],
                               "guthaben_vor": [0.0], "vollstaendig": [[None, d["stand"]]], "luecken": [], "vorschlaege": []}
                           for k in sorted({t["depot"] for t in d["tranchen"]})}
        d["tranchen"] = [t for t in d["tranchen"] if not (self.nur_mit_betrag and (t["einstand_offen"] or t["erloes_offen"]))]
        self.depot = json.dumps(d)
        self.halten, self.offen, self.anfragen = set(), [], []
        s.page.route(re.compile(r".*/api/.*"), self._route)

    def _antwort(self, r, pfad):
        r.fulfill(status=200, content_type="application/json", body=self.depot if pfad == "/api/depot" else json.dumps(self.antw.json(pfad)))

    def _route(self, r):
        pfad = r.request.url.split(self.basis, 1)[-1]
        if re.search(r"/seite/\d+\.png$", pfad):
            return r.fulfill(status=404, body="")
        if self.antw.json(pfad) is None:
            return r.fallback()
        self.anfragen.append(pfad)
        if pfad in self.halten:
            self.offen.append((r, pfad))
            return
        self._antwort(r, pfad)

    def freigeben(self):
        self.halten.clear()
        for r, pfad in self.offen:
            self._antwort(r, pfad)
        self.offen.clear()


def test_uebersicht_geruest_sofort_und_einmal_gerechnet(seite):
    s = seite()
    k = Konto(s, nur_mit_betrag=True)                       # ohne offene Beträge: die Übersicht rechnet mit den Kontoauszügen
    p = s.page
    p.goto(s.basis + "/")                                   # Module in den Cache, Eichung im selben Browser
    s.ruhig()
    eich = eichung(p)
    k.halten.add("/api/depot")
    k.anfragen.clear()
    p.goto("about:blank")
    p.goto(s.basis + "/#/uebersicht")
    # Server rechnet noch: Navigation, Seitenkopf und ein ehrlicher Ladezustand stehen schon
    expect(p.locator("#nav a")).to_have_count(7)
    expect(p.locator("#seite h1")).to_have_text("Übersicht")
    expect(p.locator("#seite .geruest")).to_contain_text("Die Zahlen werden geladen")
    expect(p.locator("#nav a[href*=belege] .zahl")).to_have_text(str(gk.FRAGEN))       # Status schon da, Depot nicht
    assert p.locator("#depotwert").count() == 0
    assert zeichnungen(p) == 0
    k.freigeben()
    p.locator("#depotwert").wait_for()
    browser = p.evaluate("""() => performance.now() - performance.getEntriesByType('resource').find(e => e.name.endsWith('/api/depot')).responseEnd""")
    s.ruhig()
    expect(p.locator("#rechnung")).to_contain_text("laut Kontoauszügen")
    eich = min(eich, eichung(p))
    print(f"Übersicht: nach dem Depot {browser:.0f} ms im Browser, Eichung {eich:.0f} ms")
    assert zeichnungen(p) == 1, "einmal rechnen und zeichnen, wenn alles da ist"
    assert [a for a in set(k.anfragen) if k.anfragen.count(a) > 1] == [], "jede Anfrage einmal"
    assert "/api/pruefliste" not in k.anfragen and "/api/pruefliste/sicher" not in k.anfragen   # die Übersicht wartet nicht darauf
    assert k.anfragen.count("/api/depot") == 1
    pruefe("Übersicht nach dem Depot", browser, eich, 40, 6000)
    # Zurück zur Übersicht nach einem Seitenwechsel: nichts neu geladen, gemerkt gerechnet
    vorher = len(k.anfragen)
    dauer = p.evaluate("""async () => { location.hash = '#/kaeufe?g=kauf'; await new Promise(r => setTimeout(r, 0));
      const t = performance.now(); location.hash = '#/uebersicht';
      while (!document.querySelector('#depotwert')) await new Promise(r => setTimeout(r, 5)); return performance.now() - t; }""")
    pruefe("zurück zur Übersicht", dauer, eich, 25, 4000)
    assert [a for a in k.anfragen[vorher:] if a in ("/api/depot", "/api/pruefliste")] == []
    s.sauber()


def test_belege_warten_nicht_auf_das_depot(seite):
    s = seite()
    k = Konto(s)
    p = s.page
    k.halten.add("/api/depot")
    p.goto(s.basis + "/#/belege")
    liste = p.locator("#belegInhalt .pliste li")
    liste.first.wait_for()                                   # Prüfliste steht, das Depot ist noch beim Server
    assert k.offen and k.offen[0][1] == "/api/depot"
    assert "/api/pruefliste" in k.anfragen
    expect(p.locator("#nav a[href*=belege] .zahl")).to_have_text(str(gk.FRAGEN))
    expect(p.locator(".pbereich[data-bereich=sicher] .pgruppen a").first).to_contain_text(f"{gk.SICHER} Vorschläge")
    k.freigeben()
    s.ruhig()
    # mit dem Depot einmal nachgezeichnet (Namen der Papiere), ohne die Listen neu zu holen
    assert k.anfragen.count("/api/pruefliste") == 1 and "/api/pruefliste/sicher" not in k.anfragen     # die Gruppen stehen schon dabei
    assert zeichnungen(p) == 2
    expect(p.locator("#pfall h2")).not_to_be_empty()
    s.sauber(erlaubt=("404",))                                   # Belegbild gibt es im erfundenen Konto nicht


def test_kaeufe_lange_liste_zuerst_gekuerzt(seite):
    s = seite()
    Konto(s)
    p = s.oeffne("#/kaeufe?g=kauf")
    expect(p.locator("table.t tbody tr.klick")).to_have_count(100)
    assert p.locator(".liste").count() == 0                     # am PC nur die Tabelle
    knopf = p.locator("#alleZeilen")
    zeilen = gk.TRANCHEN - gk.TRANCHEN // gk.OFFEN_JE                    # die mit offenem Einstand stehen gesondert
    expect(knopf).to_have_text(f"Alle {zeilen:,} zeigen".replace(",", "."))
    knopf.click()
    expect(p.locator("table.t tbody tr.klick")).to_have_count(zeilen)
    p.evaluate("location.hash = '#/kaeufe?g=kauf&sort=einsatz'")       # andere Sortierung: wieder gekürzt
    expect(p.locator("table.t tbody tr.klick")).to_have_count(100)
    s.sauber()


@pytest.mark.frist(600)
def test_umsaetze_mit_20000_zeilen(browser, tmp_path):
    """Erste Seite, Suche und „weitere laden“ bei 360 Kontoauszügen: je Schritt eine Listenanfrage, einmal gebaut, zügig."""
    env, _ = _server(tmp_path, gross=True)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.oeffne("#/umsaetze?uf=a%3Dliste")                       # Module in den Cache, Eichung im selben Browser
            eich = eichung(p)
            listen = []
            p.on("request", lambda r: listen.append(r.url) if "/api/bewegungen?" in r.url else None)
            p.goto("about:blank")
            p.goto(basis + "/#/umsaetze?uf=a%3Dliste")
            p.locator("#umsFuss").wait_for()
            s.ruhig()
            browser_ms = p.evaluate("""() => performance.getEntriesByName('lotwise:umsaetze')[0].startTime
              - performance.getEntriesByType('resource').find(e => new URL(e.name).pathname === '/api/bewegungen').responseEnd""")
            assert len(listen) == 1 and p.evaluate("performance.getEntriesByName('lotwise:umsaetze').length") == 1
            assert int(re.sub(r"\D", "", re.search(r"[\d.]+ (?:Zeilen|Kontobewegungen)", p.locator("#umsFuss").inner_text()).group(0))) > 20_000
            zeit = """async tun => { const t = performance.now(); document.querySelector(tun).click();
              while (document.querySelectorAll('tbody tr').length < 160) await new Promise(r => setTimeout(r, 5)); return performance.now() - t; }"""
            mehr = p.evaluate(zeit, "#umsWeiter")
            eich = min(eich, eichung(p))
            print(f"Umsätze: nach der Antwort {browser_ms:.0f} ms im Browser, weitere laden {mehr:.0f} ms, Eichung {eich:.0f} ms")
            pruefe("Umsätze nach der Antwort", browser_ms, eich, 40, 6000)
            pruefe("weitere laden mit Server", mehr, eich, 60, 6000)
            assert len(listen) == 2
            s.sauber()
        finally:
            s.schliessen()

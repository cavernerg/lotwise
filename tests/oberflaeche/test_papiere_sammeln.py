"""Erster Import eines gewachsenen Depots: ein Bericht mit 60 erfundenen, unbekannten Papieren ergibt 60 Fragen. Gesammelt
prüfen und anlegen: vollständige Vorschläge vorausgewählt, unvollständige oben mit dem, was fehlt, Name und Art änderbar,
Fortschritt, nur Stammdaten (die Belege laufen danach normal weiter). Am PC und am Handy."""
import json
import re

import pytest
from playwright.sync_api import expect

from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import datei

pytestmark = pytest.mark.usefixtures("nur_fragen")      # Thema ist die Frage; was Lotwise selbst anlegt, prüft test_papier_selbst.py

N, UNVOLLSTAENDIG = 60, 10


def _isin(i):
    return f"ZZ90NEU{i:04d}0"


def _bericht():
    pos = [M.position(stueck="10", name=(f"MUSTERWERT {i:03d} AG",), wkn=f"ZZN{i:03d}", isin=_isin(i), kurs="10,00000", marktwert="100,00")
           for i in range(N)]
    return M.pdf(M.bestand(pos))


def _vorschlag(route):
    """Vorschlag des Servers zu einer unbekannten ISIN, ohne Netz: die ersten zehn ohne Art (unvollständig)."""
    i = int(re.search(r"ZZ90NEU(\d{4})0", route.request.url).group(1))
    v = {"name": f"Musterwert {i:03d} AG", "art": None if i < UNVOLLSTAENDIG else "Aktie", "land": None if i == 2 else "Deutschland",
         "waehrung": None if i < 2 else "EUR", "anlageklasse": "Aktien", "kursquelle": "bank" if i < UNVOLLSTAENDIG else "yahoo",
         "symbol": None if i < UNVOLLSTAENDIG else f"ZZN{i:03d}.DE", "kandidaten": []}
    route.fulfill(status=404, content_type="application/json", body=json.dumps({"fehler": {"code": "nicht_gefunden", "text": "x"}, "vorschlag": v}))


@pytest.mark.frist(900)
@pytest.mark.parametrize("breite", [1440, 390])
def test_hundert_papiere_gesammelt_anlegen(seite, breite):
    s = seite(breite)
    p = s.page
    s.page.route(re.compile(r".*/api/papiere/ZZ90NEU\d{4}0$"), _vorschlag)
    s.oeffne("#/belege")
    p.set_input_files("#datei", files=[datei(f"Kundenreporting {N} Papiere.pdf", _bericht())])
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=120000)
    s.ruhig(timeout=120000)
    s.oeffne("#/belege?pa=papiere")
    bereich = p.locator(".pbereich[data-bereich=papiere]")
    expect(bereich.locator(".pgruppen a")).to_have_text(f"{N} Papiere anlegen")
    oben = p.locator("#naechsterSchritt")
    expect(oben).to_have_text("Papiere ansehen und anlegen")
    expect(p.locator("#pfall .schritt-satz")).to_contain_text("Davon hängen")
    oben.click()
    dlg = p.locator("#formular")
    expect(dlg.locator("[role=status]")).to_contain_text(f"{UNVOLLSTAENDIG} Papiere stehen oben, weil noch etwas fehlt.", timeout=60000)
    zeilen = dlg.locator("table.papiere tbody tr")
    expect(zeilen).to_have_count(N)
    expect(dlg.locator("tbody tr.unvollstaendig")).to_have_count(UNVOLLSTAENDIG)
    expect(zeilen.nth(0)).to_have_class(re.compile("unvollstaendig"))          # unvollständige oben, mit dem, was fehlt
    expect(dlg.locator("thead th").first).to_have_text("Anlegen")                  # wofür die Haken sind, steht sichtbar darüber
    erste = zeilen.filter(has_text=_isin(0))
    expect(erste).to_contain_text("fehlt: Art, Währung")
    expect(erste).to_contain_text("Yahoo kennt diese ISIN nicht")                    # warum etwas fehlt
    expect(dlg).to_contain_text("gelten seine Kurse aus den Bankbelegen")            # und was daraus folgt
    expect(erste.locator("input[type=checkbox]")).not_to_be_checked()
    erste.locator("select").select_option("ETF")
    erste.locator("input[name=waehrung]").fill("usd")                                # Währung lässt sich eintragen
    expect(erste.locator("input[type=checkbox]")).to_be_checked()                     # vollständig: Haken setzt sich selbst
    erste.locator("input[type=checkbox]").uncheck()                                   # bewusst entfernt …
    erste.locator("input[name=land]").fill("Irland")
    expect(erste.locator("input[type=checkbox]")).not_to_be_checked()                 # … bleibt entfernt
    expect(zeilen.filter(has_text="Land fehlt")).to_have_count(1)                    # fehlendes Land nur leiser Hinweis
    alle = dlg.get_by_role("checkbox", name="Alle auswählen", exact=True)
    alle.click()                                                                     # ein Teil ist gewählt: der erste Druck wählt alle vollständigen
    expect(alle).to_have_js_property("indeterminate", True)                         # die unvollständigen bleiben offen
    alle.click()                                                                     # der zweite wählt alle ab
    expect(dlg.locator("button.haupt")).to_have_text("Papiere anlegen")
    alle.click()
    erste = zeilen.filter(has_text=_isin(5))
    expect(dlg.locator("button.haupt")).to_have_text(f"{N - UNVOLLSTAENDIG + 1} Papiere anlegen")
    expect(dlg.locator(".fuss")).to_contain_text(f"{N - UNVOLLSTAENDIG + 1} ausgewählt")
    expect(zeilen.nth(UNVOLLSTAENDIG).locator("td[data-sp=Belege]")).to_have_text("1")   # wartende Belege je Papier
    # eine weitere unvollständige Zeile ergänzen: Haken setzt sich selbst
    erste.locator("select").select_option("Aktie")
    erste.locator("input[name=name]").fill("Musterwert umbenannt AG")
    expect(erste.locator("input[type=checkbox]")).to_be_checked()
    expect(dlg.locator("button.haupt")).to_have_text(f"{N - UNVOLLSTAENDIG + 2} Papiere anlegen")
    s.foto("papiere-sammeln", ganz=False)
    gesendet = []
    p.on("request", lambda r: gesendet.append(json.loads(r.post_data)) if r.url.endswith("/api/pruefliste/papiere") and r.method == "POST" else None)
    dlg.locator("button.haupt").click()
    p.locator("#toast", has_text=f"{N - UNVOLLSTAENDIG + 2} Papiere angelegt").wait_for(timeout=300000)
    papiere = [e["papier"] for g in gesendet for e in g["papiere"]]
    assert len(papiere) == N - UNVOLLSTAENDIG + 2 and max(len(g["papiere"]) for g in gesendet) <= 25
    assert any(x["name"] == "Musterwert umbenannt AG" and x["art"] == "Aktie" for x in papiere)
    assert any(x.get("waehrung") == "USD" and x.get("land") == "Irland" and x["art"] == "ETF" for x in papiere)
    s.ruhig(timeout=120000)
    offen = [x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "unbekanntes_papier"]
    assert len(offen) == UNVOLLSTAENDIG - 2                                      # nur Stammdaten angelegt, der Rest bleibt
    assert s.ersatz.echt(f"/api/papiere/{_isin(50)}")["papier"]["name"] == "Musterwert 050 AG"
    s.sauber(erlaubt=("404",))

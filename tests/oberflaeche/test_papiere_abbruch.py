"""Sammelfenster Papiere bei einem Abbruch am Proxy (504 ohne unser Fehlerformat): nie „Nichts geändert“, sondern nachsehen,
was angelegt ist, und mit dem Rest weitermachen; Schließen mitten im Lauf nur nach Rückfrage. Dazu die zentrale Meldung bei
unklarem Ausgang einer schreibenden Anfrage."""
import json
import re

import pytest
from playwright.sync_api import expect

from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.conftest import unterwegs

pytestmark = pytest.mark.usefixtures("nur_fragen")      # Thema ist die Frage; was Lotwise selbst anlegt, prüft test_papier_selbst.py

N = 12


def _isin(i):
    return f"ZZ91ABB{i:04d}0"


def _vorschlag(route):
    i = int(re.search(r"ZZ91ABB(\d{4})0", route.request.url).group(1))
    v = {"name": f"Abbruchwert {i:03d} AG", "art": "Aktie", "land": "Deutschland", "waehrung": "EUR", "kursquelle": "bank", "symbol": None}
    route.fulfill(status=404, content_type="application/json", body=json.dumps({"fehler": {"code": "nicht_gefunden", "text": "x"}, "vorschlag": v}))


def _vorbereiten(s):
    p = s.page
    p.route(re.compile(r".*/api/papiere/ZZ91ABB\d{4}0$"), _vorschlag)
    s.oeffne("#/belege")
    pos = [M.position(stueck="5", name=(f"ABBRUCHWERT {i:03d} AG",), wkn=f"ZZA{i:03d}", isin=_isin(i), kurs="10,00000", marktwert="50,00") for i in range(N)]
    p.set_input_files("#datei", files=[datei("Bericht Abbruch.pdf", M.pdf(M.bestand(pos)))])
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=120000)
    s.ruhig(timeout=120000)
    s.oeffne("#/belege?pa=papiere")
    p.locator("#naechsterSchritt").click()
    expect(p.locator("#formular button.haupt")).to_have_text(f"{N} Papiere anlegen", timeout=60000)
    return p


def _offen(s):
    return len([x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "unbekanntes_papier"])


def test_504_nachdem_der_server_geschrieben_hat(seite):
    s = seite()
    p = _vorbereiten(s)
    pakete = []
    def proxy(route):
        if route.request.method != "POST":
            return route.continue_()
        pakete.append([e["id"] for e in json.loads(route.request.post_data)["papiere"]])
        if len(pakete) == 1:
            route.fetch()                                                           # der Server schreibt das Paket …
            return route.fulfill(status=504, content_type="text/html", body="<html>Gateway Timeout</html>")   # … der Proxy bricht ab
        route.continue_()
    p.route(re.compile(r".*/api/pruefliste/papiere$"), proxy)
    p.locator("#formular button.haupt").click()
    p.locator("#toast", has_text=f"{N} Papiere angelegt").wait_for(timeout=120000)
    expect(p.locator("body")).not_to_contain_text("Nichts geändert")
    alle = [i for pk in pakete for i in pk]
    assert len(alle) == N and len(set(alle)) == N                                   # das geschriebene Paket nicht noch einmal
    assert _offen(s) == 0
    s.sauber(erlaubt=("504", "404"))


def test_504_ohne_dass_der_server_geschrieben_hat(seite):
    s = seite()
    p = _vorbereiten(s)
    pakete = []
    def proxy(route):
        if route.request.method != "POST":
            return route.continue_()
        pakete.append(1)
        if len(pakete) == 1:
            return route.fulfill(status=504, content_type="text/html", body="<html>Gateway Timeout</html>")   # kam nie an
        route.continue_()
    p.route(re.compile(r".*/api/pruefliste/papiere$"), proxy)
    p.locator("#formular button.haupt").click()
    p.locator("#toast", has_text=f"{N} Papiere angelegt").wait_for(timeout=120000)
    assert len(pakete) == 4                                                          # erstes Paket nach dem Nachsehen erneut
    assert _offen(s) == 0
    s.sauber(erlaubt=("504", "404"))


def test_dreimal_ohne_antwort_haelt_verstaendlich_an_und_schliessen_fragt_nach(seite):
    s = seite()
    p = _vorbereiten(s)
    gehalten, zahl = [], []
    def immer(route):
        if route.request.method != "POST":
            return route.continue_()
        zahl.append(1)
        if len(zahl) == 1:
            gehalten.append(route)                                                 # die erste Antwort bleibt zunächst aus
        else:
            route.fulfill(status=502, content_type="text/html", body="Bad Gateway")   # zweiter und dritter Versuch: Proxy-Fehler
    p.route(re.compile(r".*/api/pruefliste/papiere$"), immer)
    p.locator("#formular button.haupt").click()
    expect(p.locator("#formular button", has_text="Anhalten")).to_be_visible()
    p.keyboard.press("Escape")                                                       # Schließen mitten im Lauf: Rückfrage
    expect(p.locator("#formular")).to_contain_text("Anhalten und schließen?")
    p.locator("#formular button", has_text="Weiterlaufen lassen").click()
    expect(p.locator("#formular[open]")).to_have_count(1)
    unterwegs(p, gehalten)
    gehalten.pop().fulfill(status=502, content_type="text/html", body="Bad Gateway")
    expect(p.locator("#formular")).to_contain_text(f"0 von {N} angelegt, der Rest ist noch ausgewählt", timeout=30000)
    expect(p.locator("#formular button.haupt")).to_have_text("Weiter")
    assert len(zahl) == 3
    p.unroute(re.compile(r".*/api/pruefliste/papiere$"))
    p.locator("#formular button.haupt").click()
    p.locator("#toast", has_text=f"{N} Papiere angelegt").wait_for(timeout=120000)
    s.sauber(erlaubt=("502", "404"))


def test_unklarer_ausgang_einer_schreibenden_anfrage_heisst_nachsehen(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?k=10")
    p.locator("#kaufAuszug button", has_text="Kaufpreis eintragen").click()
    p.fill("#formular input[name=einstand]", "1.900,00")
    p.route(re.compile(r".*/api/buchungen/\d+/korrekturen$"), lambda r: r.fulfill(status=504, content_type="text/html", body="Gateway Timeout"))
    p.locator("#formular button[type=submit]").click()
    expect(p.locator("#formular .fehlerband")).to_contain_text("Ob die Änderung angekommen ist, ist unklar")
    expect(p.locator("#formular")).not_to_contain_text("Nichts geändert")
    s.sauber(erlaubt=("504",))


def test_anrechte_gehoeren_zum_stammpapier(seite):
    """Anrecht mit bekanntem Stammpapier: „gehört zu …“ (kennung_von, typ anrecht); ohne Stammpapier: erst die Aktie anlegen."""
    s = seite()
    p = s.page
    def vorschlag(route):
        i = int(re.search(r"ZZ93RCHT(\d{3})0$", route.request.url).group(1))
        v = {"name": f"Recht {i}", "art": None, "waehrung": "EUR", "kursquelle": "bank", "symbol": None, "recht": True,
             "stammpapier": "ZZ00STRN0008" if i == 1 else None}
        route.fulfill(status=404, content_type="application/json", body=json.dumps({"fehler": {"code": "nicht_gefunden", "text": "x"}, "vorschlag": v}))
    p.route(re.compile(r".*/api/papiere/ZZ93RCHT\d{3}0$"), vorschlag)
    s.oeffne("#/belege")
    namen = {1: "STERNWARTE BAU AG ANRECHTE", 2: "NIRGENDWO AG ANRECHTE"}             # zum zweiten gibt es noch kein Stammpapier
    pos = [M.position(stueck="30", name=(namen[i],), wkn=f"ZZR00{i}", isin=f"ZZ93RCHT00{i}0", kurs="0,10000", marktwert="3,00") for i in (1, 2)]
    p.set_input_files("#datei", files=[datei("Bericht Rechte.pdf", M.pdf(M.bestand(pos)))])
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=120000)
    s.ruhig(timeout=120000)
    s.oeffne("#/belege?pa=papiere")
    p.locator("#naechsterSchritt").click()
    dlg = p.locator("#formular")
    expect(dlg.locator("tr.abschnitt")).to_contain_text("Anrechte und Bezugsrechte")
    eins, zwei = dlg.locator("tr.recht", has_text="ZZ93RCHT0010"), dlg.locator("tr.recht", has_text="ZZ93RCHT0020")
    expect(eins).to_contain_text("gehört zu Sternwarte")
    expect(zwei).to_contain_text("erst die Aktie anlegen")
    expect(zwei.locator("input[type=checkbox]")).to_be_disabled()
    s.foto("papiere-rechte", ganz=False)
    with p.expect_request(lambda r: re.search(r"/api/pruefliste/\d+$", r.url) and r.method == "POST") as a:
        dlg.locator("button.haupt", has_text="1 Papier anlegen").click()
    assert json.loads(a.value.post_data)["antwort"] == "kennung_von"
    assert json.loads(a.value.post_data)["werte"] == {"isin": "ZZ00STRN0008", "typ": "anrecht"}
    expect(eins).to_contain_text("zugeordnet")
    s.sauber(erlaubt=("404",))

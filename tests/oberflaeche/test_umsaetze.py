"""Seite „Umsätze“ am Muster der Kontobewegungen: Filter laden vom Server (eine Anfrage je Änderung, Eingaben entprellt),
Summen wie der Server, Beleglink mit Seite und Markierung, Zurück stellt Filter wieder her, Depotwahl lässt weitere Bankkonten
wählbar, „Beträge verbergen“ dicht (auch Saldo, Summen, Betragsfilter, Lücken, Texte und Gegenparteien privater Zeilen),
am Handy dieselbe Tabelle als Zeilen; großes Muster: erste Seite vor dem Depot, einmal gebaut je Laden. Nur erfundene Daten."""
import re
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from lotwise.einlesen import nachtragen
from tests.muster import kontobewegungen as kb
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_verbergen import _pruefen

GEGEN = kb.ARBEITGEBER
KENNUNG = {}            # Nummer -> Kennung nach außen


def _server(tmp, gross=False):
    env = ms.umgebung(tmp, muster=True, entwicklung=True)
    con = db.oeffnen(ms.datenbank(env))
    erw = kb.einrichten(con, ms.datenbank(env).parent / "belege", gross=gross)
    # Texte und Gegenparteien privater Zahlungen, wie sie das spätere Nachlesen liefert (hier gesetzt)
    db.schreibe(con, lambda c: c.execute("""UPDATE kontobewegung SET gegenpartei = ?, text = 'Lohn Januar 3.210,00 Gehaltsabrechnung',
                                            suchtext = 'sepa gutschrift lohn januar' WHERE konto = (SELECT id FROM bankkonto WHERE nummer = '999999905') AND betrag_kw = 321000""", (GEGEN,)))
    # Zeilen ohne Spalte „Vorgang“: der Leser nimmt den Anfang des Textes, auch bei unbekannter Art
    db.schreibe(con, lambda c: (
        c.execute("UPDATE kontobewegung SET vorgang = 'AUSL.ZAHL. Erika Geheim Miete' WHERE betrag_kw = -95000 AND buchungstag = '2025-01-04'"),
        c.execute("UPDATE kontobewegung SET vorgang = 'Erika Geheim Sparen', bankkategorie = NULL WHERE betrag_kw = -95000 AND buchungstag = '2025-02-04'")))
    KENNUNG.update({r[0]: f"konto:{r[1]}" for r in con.execute("SELECT nummer, id FROM bankkonto")})
    if gross:
        nachtragen.anstossen(con)
        nachtragen.lauf(con)
    con.close()
    return env, erw


@pytest.fixture
def umsatz_server(tmp_path):
    env, erw = _server(tmp_path)
    with ms.laufender_server(env) as basis:
        yield basis, erw


@pytest.fixture
def neu(browser, umsatz_server):
    offen = []

    def oeffnen(breite=1440):
        s = Seite(browser, umsatz_server[0], breite)
        offen.append(s)
        return s
    yield oeffnen, umsatz_server[1]
    for s in offen:
        s.schliessen()


def _anfragen(p):
    liste = []
    p.on("request", lambda r: liste.append(r.url) if "/api/bewegungen?" in r.url else None)
    return liste


def _api(p, basis, **q):
    from urllib.parse import urlencode
    return p.request.get(basis + "/api/bewegungen?" + urlencode(q)).json()


def test_filter_laden_vom_server_und_zurueck(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    expect(p.locator("#umsFuss")).to_contain_text("26 Kontobewegungen")
    s.foto("umsaetze")
    farben = p.evaluate("""() => { const f = n => getComputedStyle(n).color, w = document.querySelector('#seite h1');
      return [...document.querySelectorAll('#umsInhalt .num')].filter(n => n.getClientRects().length && f(n) !== f(w)).map(n => n.textContent); }""")
    assert [t for t in farben if t not in p.locator("#umsFuss").inner_text()] == []      # Geld bewegt sich, das ist kein Gewinn: weder blau noch rot
    assert p.locator("#umsInhalt .pos, #umsInhalt .neg").count() == 0
    alle = _api(p, s.basis)
    eur = next(x for x in alle["summen"] if x["waehrung"] == "EUR")
    text = f"{abs(eur['summe']):,.2f} €".replace(",", "_").replace(".", ",").replace("_", ".")
    expect(p.locator("#umsFuss")).to_contain_text(("−" if eur["summe"] < 0 else "") + text)
    anfragen = _anfragen(p)
    # entprellt: eine Anfrage für das ganze Wort; in einem Zug getippt, sonst läuft die Pause auf einem vollen Rechner zwischen zwei Tasten ab
    p.locator("#umsSuche").evaluate("""n => { n.focus(); for (const z of 'gutschr') { n.value += z; n.dispatchEvent(new Event('input', { bubbles: true })); } }""")
    expect(p.locator("#umsFuss")).to_contain_text("7 Kontobewegungen")
    s.ruhig()
    assert len(anfragen) == 1 and parse_qs(urlsplit(anfragen[0]).query)["q"] == ["gutschr"], anfragen
    s.aufklappen("#umsMehr")
    with p.expect_request(lambda r: "/api/bewegungen?" in r.url):                    # die Fußzeile sagt vorher und nachher 7: erst die Anfrage zeigt, dass gefiltert wird
        p.get_by_role("button", name="Eingänge", exact=True).click()
    expect(p.locator("#umsFuss")).to_contain_text("7 Kontobewegungen")               # alle Gutschriften sind Eingänge
    s.ruhig()
    assert len(anfragen) == 2 and parse_qs(urlsplit(anfragen[1]).query)["richtung"] == ["ein"]
    p.get_by_role("button", name="Ausgänge").click()
    expect(p.locator("#umsInhalt")).to_contain_text("Keine Kontobewegung passt")
    p.go_back()                                                            # Zurück: wieder „Eingänge“
    expect(p.get_by_role("button", name="Eingänge", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(p.locator("#umsFuss")).to_contain_text("7 Kontobewegungen")
    assert p.locator("#umsSuche").input_value() == "gutschr"
    assert p.locator("tbody tr").count() == 7
    s.sauber()


def test_monate_je_waehrung_und_fehlende_auszuege(neu):
    """Je Währung ein Abschnitt mit eigener Summe; ein Monat ohne Auszug steht als Zeile da, oben steht es genau einmal."""
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze")
    expect(p.locator("#umsInhalt h2")).to_have_text(["In Euro", "In US-Dollar"], use_inner_text=True)
    monate = p.request.get(s.basis + "/api/bewegungen/monate").json()["monate"]
    for i, w in enumerate(("EUR", "USD")):
        t = p.locator(".bk-monate").nth(i)
        da = [m for m in monate if m["waehrung"] == w]
        assert t.locator("tbody a[href*=liste]").count() == len(da)
        expect(t.locator("tfoot")).to_contain_text(f"{sum(m['anzahl'] for m in da)} Kontobewegungen")
        summe = f"{sum(m['summe'] for m in da):+,.2f}".replace(",", "_").replace(".", ",").replace("_", ".").replace("-", "−")
        expect(t.locator("tfoot td").last).to_contain_text(summe)
        assert ("USD" in t.inner_text(), "€" in t.inner_text()) == (w == "USD", w == "EUR")
    mai = p.locator("[data-monat='2025-05']")
    expect(mai).to_contain_text("Auszug fehlt")
    expect(mai.locator("a")).to_have_count(0)
    expect(mai.locator(".bk-platz")).to_be_visible()
    juni = p.locator("[data-monat='2025-06'] td")                              # leere Zelle statt 0,00, vorgelesen „keine“
    assert juni.nth(1).inner_text().strip().startswith("+1,23") and "0,00" not in juni.nth(2).inner_text()
    expect(juni.nth(2).locator(".nur-vorlesen")).to_have_text("keine")
    expect(p.locator("#umsAbdeckung mark")).to_have_text("Zwei Monate ohne Kontoauszug.")
    s.aufklappen(".ums-luecken-auf")
    with p.expect_file_chooser():                                               # gleich die Dateiauswahl, kein Fenster dazwischen
        p.locator("#umsAbdeckung").get_by_role("button", name="Kontoauszug hochladen").first.click()
    s.sauber()


def test_fehler_beim_laden_und_noch_einmal(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.page
    p.route("**/api/bankkonten", lambda r: r.fulfill(status=422, content_type="application/json", body='{"fehler": {"code": "x", "text": "Geht gerade nicht."}}'))
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    fehler = p.locator("#umsInhalt [role=alert]")
    expect(fehler).to_contain_text("Die Kontobewegungen ließen sich nicht laden.")
    p.unroute("**/api/bankkonten")
    fehler.get_by_role("button", name="Noch einmal").click()
    expect(p.locator("#umsFuss")).to_contain_text("26 Kontobewegungen")
    s.sauber(erlaubt=("422",))


def test_suche_mit_pause_beim_tippen(neu):
    """Tippen, warten, bis die Liste da ist, weitertippen: das Feld behält Fokus und Text (eine Ziffer wechselt nicht die Seite),
    auch wenn die Antwort langsam ist und mitten im Tippen ankommt."""
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    expect(p.locator("#umsFuss")).to_contain_text("26 Kontobewegungen")
    p.locator("#umsSuche").click()
    p.keyboard.type("gutsch", delay=30)
    expect(p.locator("#umsFuss")).to_contain_text("7 Kontobewegungen")
    s.ruhig()
    p.keyboard.type("2")
    assert p.evaluate("document.activeElement.id") == "umsSuche" and p.locator("#umsSuche").input_value() == "gutsch2"
    expect(p.locator("#umsInhalt")).to_contain_text("Keine Kontobewegung passt")
    assert "#/umsaetze" in p.url
    p.keyboard.press("Backspace")
    expect(p.locator("#umsFuss")).to_contain_text("7 Kontobewegungen")

    def langsam(route):
        time.sleep(0.5)
        route.continue_()
    p.route("**/api/bewegungen?*", langsam)
    for teil in ("r", "i", "f"):                                             # je Buchstabe eine Pause, länger als die Entprellung
        p.keyboard.type(teil)
        p.wait_for_timeout(400)
    s.ruhig()
    assert p.locator("#umsSuche").input_value() == "gutschrif" and p.evaluate("document.activeElement.id") == "umsSuche"
    expect(p.locator("#umsFuss")).to_contain_text("7 Kontobewegungen")
    assert p.locator("#umsSuche").evaluate("n => n.selectionStart") == len("gutschrif")
    s.sauber()


def test_betragsfilter_deutsch_geschrieben(neu):
    """Der Filter steht mit Komma im Feld; geändert wird genau, was dasteht (12,5 → 12,55, nie 1255)."""
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=min%3D12.5")
    s.aufklappen("#umsMehr")
    feld = p.locator("#umsMin")
    expect(feld).to_have_value("12,5")
    for getippt, gesendet, danach in (("12,55", "12.55", "12,55"), ("12.55", None, "12,55"), ("1.234,5", "1234.5", "1234,5"),
                                      ("1.234", "1234", "1234"), ("7.5", "7.5", "7,5")):
        feld.fill(getippt)
        if gesendet:
            with p.expect_request(lambda r: "/api/bewegungen?" in r.url and parse_qs(urlsplit(r.url).query).get("min") == [gesendet]):
                feld.press("Tab")
        else:
            feld.press("Tab")
        s.ruhig()
        expect(p.locator("#umsMin")).to_have_value(danach)
        feld = p.locator("#umsMin")
    s.sauber()


def test_alle_bankkonten_auch_bei_gewaehltem_depot(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?f=depot:eigen&uf=a%3Dliste")
    expect(p.locator("#umsFuss")).to_contain_text("19 Kontobewegungen")
    p.locator("#umsKonto").select_option(label="Alle Bankkonten")
    expect(p.locator("#umsFuss")).to_contain_text("26 Kontobewegungen")
    expect(p.locator("#umsKonto option:checked")).to_have_text("Alle Bankkonten")
    s.sauber()


def test_csv_hinweis_auch_wenn_nur_spaetere_zeilen_privat_sind(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.page

    def nur_wertpapier(route):
        d = route.fetch().json()
        d["bewegungen"] = [b for b in d["bewegungen"] if b["wertpapier"]]
        d["weiter"] = "2025-01-01.1"
        route.fulfill(json=d)
    p.route("**/api/bewegungen?*", nur_wertpapier)
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    p.get_by_role("link", name="Als CSV laden").hover()
    expect(p.locator(".erkl-blase").first).to_contain_text("privater Zahlungen")
    s.sauber()


def test_fehlende_auszuege_sind_sichtbar(neu):
    """Auszüge, die zu keinem Bankkonto gehören oder nicht erfasst sind, nennt die Seite mit Grund."""
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    s.aufklappen(".ums-luecken-auf")
    fehlt = p.locator("#umsFehlend")
    expect(fehlt).to_be_visible()
    expect(fehlt).to_contain_text("01.04.2026 bis 30.04.2026")                 # im Muster: anderer Inhalt, gleiche Nummer
    expect(fehlt).to_contain_text("ob er derselbe Beleg ist")
    expect(fehlt.get_by_role("link", name="Zur Frage")).to_have_count(1)

    def antwort(route):
        d = route.fetch().json()
        d["fehlende_auszuege"] = [{"dokument_id": i, "grund": g, "nummer": "…07", "waehrung": None, "bankkonto": None, "von": v, "bis": v}
                                  for i, (g, v) in enumerate((("ohne_waehrung", "2025-03-01"), ("fehler", None)))]
        route.fulfill(json=d)
    p.route("**/api/bankkonten", antwort)
    p.reload()
    expect(fehlt).to_contain_text("Seine Währung ist nicht gelesen")
    expect(fehlt).to_contain_text("Beim Erfassen ist ein Fehler aufgetreten")
    s.sauber()


def test_beleglink_seite_und_markierung(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/uebersicht")                                              # erst das Depot: Ohne es kennt die Zeile ihren Kauf noch nicht
    p.evaluate("h => { location.hash = h; }", "#/umsaetze?uf=a%3Dliste")
    p.locator("#umsFuss").wait_for()
    s.ruhig()
    zeile = p.locator("tbody tr", has_text="WERTPAPIER-KAUF")
    zeile.get_by_role("button", name="Mehr").click()                        # Kauf und Abrechnung sind sichtbar, der dritte Weg liegt im Menü
    zeile.locator(".ums-beleg").click()
    dlg = p.locator("#formular")
    expect(dlg.locator("img")).to_have_attribute("src", re.compile(r"/api/dokumente/\d+/seite/1\.png$"))
    b = next(x for x in _api(p, s.basis, q="wertpapier-kauf")["bewegungen"])
    assert dlg.locator("img").get_attribute("src") == f"/api/dokumente/{b['fundstelle']['dokument_id']}/seite/1.png"
    expect(dlg.locator(".mark-rect")).to_have_attribute("data-r", ",".join(str(int(x)) if x == int(x) else repr(x) for x in b["fundstelle"]["rechteck"]))
    dlg.get_by_role("button", name="Schließen").click()
    expect(dlg).not_to_be_visible()
    s.sauber()


def test_depotwahl_laesst_weitere_konten_waehlbar(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?f=depot:eigen&uf=a%3Dliste")
    wahl = p.locator("#umsKonto")
    expect(wahl).to_have_value("d:eigen")
    expect(p.locator("#umsFuss")).to_contain_text("19 Kontobewegungen")                # vorgewählt: Bankkonten des Depots
    gruppen = wahl.locator("optgroup").evaluate_all("g => g.map(x => x.label)")
    assert gruppen == ["Zu deinen Depots", "Weitere"]
    weitere = wahl.locator("optgroup[label='Weitere'] option").all_inner_texts()
    assert any("…05" in w for w in weitere) and any("…06" in w for w in weitere)
    giro = wahl.locator("option", has_text="…05").get_attribute("value")
    wahl.select_option(giro)
    expect(p.locator("#umsFuss")).to_contain_text("6 Kontobewegungen")
    expect(p.locator("#umsAbdeckung")).to_contain_text("lückenlos vom 01.01.2025 bis 28.02.2025")
    s.sauber()


def test_abdeckung_luecken_und_hinweise(neu):
    """Der nicht sicher gelesene Auszug am Ende steht „danach“, nicht „davor“; Nummernsprünge, Widersprüche und abweichende
    Salden sind Hinweise, keine Lücken."""
    oeffnen, erw = neu
    s = oeffnen()
    p = s.page

    def antwort(route):
        d = route.fetch().json()
        k = next(x for x in d["bankkonten"] if x["nummer"] == "…05")
        k["luecken"] = [{"art": "unsicher", "von": "2025-03-01", "bis": "2025-03-31", "sprung": None, "dokument_id": 1}]
        k["hinweise"] = [{"art": "innen", "von": "2025-01-03", "bis": "2025-01-05", "dokumente": [1]},
                         {"art": "saldo_fundstellen", "von": "2025-01-04", "bis": "2025-01-04", "dokumente": [1, 2]}]
        route.fulfill(json=d)
    p.route("**/api/bankkonten", antwort)
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    ab = p.locator("#umsAbdeckung")
    expect(ab).to_contain_text("lückenlos vom 01.01.2025 bis 28.02.2025, danach eine Lücke")
    expect(ab).to_contain_text("lückenlos vom 01.04.2026 bis 30.04.2026, davor 2 Lücken")
    expect(ab).to_contain_text("Die Auszugsnummern springen einmal, die Kontostände passen aber")
    expect(ab).to_contain_text("Der Auszug vom 03.01.2025 bis 05.01.2025 passt nicht")
    expect(ab).to_contain_text("für eine Kontobewegung vom 04.01.2025 verschiedene Kontostände")
    s.sauber()


def test_verbergen_dicht(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=min%3D100")
    expect(p.locator("#seite")).to_contain_text(GEGEN)                          # vorher sichtbar
    expect(p.locator("#seite")).to_contain_text("AUSL.ZAHL. Erika Geheim Miete")
    expect(p.locator("#umsMin")).to_have_value("100")
    p.keyboard.press("v")
    expect(p.locator("#verbergenBtn")).to_have_text("Beträge zeigen")
    for adresse in ("#/umsaetze?uf=min%3D100", "#/umsaetze", "#/umsaetze?uf=a%3Dliste", "#/umsaetze?uf=a%3Dkonten", f"#/umsaetze?uf=a%3Dliste%26bk%3D{_kennung('03')}", f"#/umsaetze?uf=a%3Dliste%26bk%3D{_kennung('05')}"):
        p = s.oeffne(adresse)
        for d in p.locator("details").all():
            d.evaluate("d => d.open = true")
        _pruefen(p, adresse)
        text = p.evaluate("document.body.innerText + [...document.querySelectorAll('[title],[aria-label]')].map(n => n.title + n.getAttribute('aria-label')).join(' ')")
        for geheim in (GEGEN, "Lohn Januar", "3.210", "Gehaltsabrechnung", "Erika Geheim"):
            assert geheim not in text, (adresse, geheim)
        assert p.locator("#umsMin").count() == (0 if adresse in ("#/umsaetze", "#/umsaetze?uf=a%3Dkonten") else 1), adresse
        for feld in p.locator("#umsMin").all():
            assert not re.search(r"\d", feld.input_value())
    p = s.oeffne(f"#/umsaetze?uf=min%3D100%26bk%3D{_kennung('05')}")
    expect(p.locator(".ums-verborgen").first).to_have_text("Text verborgen")
    s.aufklappen("#umsMehr")
    p.locator("#umsMin").focus()                                              # bedienbar: mit Fokus der echte Wert
    expect(p.locator("#umsMin")).to_have_value("100")
    s.sauber()


def _kennung(k):
    return KENNUNG[kb.KONTEN[k][0].replace(" ", "")]


def test_handy_zeilen(neu):
    oeffnen, erw = neu
    s = oeffnen(390)
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    zeilen = p.locator("table.ums-t tbody tr[data-id]")
    expect(zeilen.first).to_be_visible()
    assert zeilen.count() == 26
    erste = zeilen.first
    tag, text, betrag = (erste.locator(k).bounding_box() for k in (".bk-tag", ".bk-text", ".bk-betrag"))
    assert betrag["x"] > tag["x"] and text["y"] >= max(tag["y"] + tag["height"], betrag["y"] + betrag["height"]) - 1      # Tag und Betrag oben, darunter der Text
    expect(erste.locator(".bk-betrag")).to_contain_text("danach")               # der Kontostand steht beim Betrag
    s.foto("umsaetze")
    p.locator("#tabbar a", has_text="Mehr").click()
    expect(p.locator("#seite a", has_text="Konten")).to_be_visible()
    s.sauber()


@pytest.mark.frist(600)
def test_gross_erste_seite_vor_dem_depot(browser, tmp_path, monkeypatch):
    from lotwise.ausgabe import depot_json
    env, _ = _server(tmp_path, gross=True)
    echt, weiter = depot_json.antwort, threading.Event()

    def langsam(*a, **kw):
        weiter.wait(300)                              # das Depot-JSON kommt erst, wenn die Liste steht; die Umsätze warten nicht darauf
        return echt(*a, **kw)
    monkeypatch.setattr(depot_json, "antwort", langsam)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            p = s.page
            p.goto(basis + "/#/umsaetze?uf=a%3Dliste")
            p.locator("#umsFuss").wait_for()
            weiter.set()
            s.ruhig()
            gebaut, depot = p.evaluate("""() => [performance.getEntriesByName('lotwise:umsaetze')[0].startTime,
              performance.getEntriesByType('resource').find(e => new URL(e.name).pathname === '/api/depot').responseEnd]""")
            assert gebaut < depot, (gebaut, depot)                                 # die Liste stand vor dem Depot
            assert p.evaluate("performance.getEntriesByName('lotwise:umsaetze').length") == 1   # einmal gebaut, auch nach dem Depot
            expect(p.locator("tbody tr[data-id]")).to_have_count(80)
            p.locator("#umsWeiter").click()
            expect(p.locator("tbody tr[data-id]")).to_have_count(160)
            assert p.evaluate("performance.getEntriesByName('lotwise:umsaetze').length") == 1
            s.sauber()
        finally:
            weiter.set()
            s.schliessen()

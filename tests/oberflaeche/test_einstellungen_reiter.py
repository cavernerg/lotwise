"""Einstellungen in acht Bereichen: am Rechner Reiter links, am Handy erst die Liste, dann der Bereich als eigene Ansicht. Jeder
Bereich zeigt seine Abschnitte und nur diese, hat eine eigene Adresse und geht mit der Tastatur;
Sprungmarken führen zum Abschnitt im richtigen Reiter; ungesendete Eingaben gehen nicht ohne Rückfrage verloren."""
import re

import pytest
from playwright.sync_api import expect

from lotwise import db
from lotwise.kurse.tag import lauf
from lotwise.web.schutz import Nutzer
from tests.attrappe_tagesquelle import Tagesquelle
from tests.oberflaeche.conftest import Seite, groesse
from tests.oberflaeche.test_meldungen_seite import _dienst, meldeserver

NAMEN = {"depots": "Depots", "papiere": "Papiere & Kurse", "berechnung": "Berechnung", "benachrichtigungen": "Benachrichtigungen", "daten": "Daten", "mcp": "MCP",
         "darstellung": "Darstellung", "ueber": "Über Lotwise"}
# Überschriften je Reiter für ein gewöhnliches Konto; der Verwalter sieht dazu VERWALTER
ABSCHNITTE = {
    "depots": ["Depots und ihre Nummern"],
    "papiere": ["Kurse"],
    "berechnung": ["Welche Stücke gelten als zuerst verkauft?", "Vor oder nach Steuern", "Vergleichsindex"],
    "benachrichtigungen": ["Noch kein Empfänger", "Wann Lotwise dir schreibt", "Pause", "Nachtruhe und Häufigkeit", "Kurse tagsüber", "Verlauf"],
    "daten": ["Alles sichern", "Für ein anderes Programm", "Einlesen", "Übernommene Dateien"],
    "mcp": ["KI-Zugang", "Zugangsschlüssel", "Programm verbinden", "Was nie an ein KI-Programm geht", "Was KI-Programme geändert haben"],
    "darstellung": ["Farben"],
    "ueber": ["Stand der Daten", "Version und Lizenz"],
}
VERWALTER = {"papiere": ("Kurse", "Kurse tagsüber"), "ueber": (None, "Neue Versionen"), "benachrichtigungen": ("Verlauf", "Erlaubte eigene Server")}
RUHE = "form.ruhe input[name=max_tag]"


def _reiter(p):
    return p.locator(".es-reiter a")


def _schmal(p):
    return p.viewport_size["width"] <= 760


def _wechsle(p, name):
    """Zum Bereich: am Rechner ein Klick auf den Reiter, am Handy zurück zur Liste und dort antippen."""
    if _schmal(p):
        if p.locator(".es-zurueck").count():
            p.locator(".es-zurueck").click()
        p.locator(".es-liste a", has_text=re.compile(f"^{NAMEN[name]}")).click()
    else:
        _reiter(p).filter(has_text=re.compile(f"^{NAMEN[name]}$")).click()


def _gewaehlt(p, name):
    if _schmal(p):
        expect(p.locator("#seite h1")).to_have_text(NAMEN[name])
    else:
        expect(p.locator(".es-reiter a[aria-current=page]")).to_have_text(NAMEN[name])
    expect(p).to_have_url(re.compile(rf"#/einstellungen/{name}(\?|$)"))


def _titel(p):
    return p.locator("#seite h2")


def _namen(p, soll):
    """Die Überschriften, wie man sie sieht (was sie erklären, steht unsichtbar daneben)."""
    expect(_titel(p)).to_have_text(soll, use_inner_text=True)


@pytest.fixture
def konto(browser, tmp_path):
    """konto(verwalter=True, breite=1440) → Seite mit eingerichteten Benachrichtigungen und Kursen tagsüber."""
    offen, laeuft = [], []

    def oeffnen(verwalter=True, breite=1440):
        s = meldeserver(tmp_path, entwicklung=verwalter)
        basis, app, _, _ = s.__enter__()
        laeuft.append(s)
        app.state.kurse_tag = lauf.Tageskurse(app.state.meldungen, [].append, quelle=Tagesquelle(), schlafen=lambda s: None)
        kopf = {}
        if not verwalter:
            zweit = Nutzer("zweit", "zweit", False, app.state.konfig.pfad / "nutzer" / "zweit")
            db.oeffnen(zweit.ordner / "depot.sqlite").close()
            kopf = {"extra_http_headers": {"X-Test-Nutzer": "zweit"}}
        offen.append(Seite(browser, basis, breite=breite, **kopf))
        return offen[-1]
    yield oeffnen
    for s in offen:
        s.schliessen()
    for s in laeuft:
        s.__exit__(None, None, None)


@pytest.mark.parametrize("breite", [1440, 390])
@pytest.mark.parametrize("verwalter", [True, False])
def test_jeder_reiter_zeigt_seine_abschnitte_und_nur_diese(konto, verwalter, breite):
    s = konto(verwalter, breite)
    p = s.oeffne("#/einstellungen")
    if breite > 760:
        expect(p.locator(".es-reiter a[aria-current=page]")).to_have_text("Depots")      # ohne Zusatz der erste
        assert _reiter(p).all_inner_texts() == list(NAMEN.values())
    for name in NAMEN:
        soll = list(ABSCHNITTE[name])
        if verwalter and name in VERWALTER:
            nach, neu = VERWALTER[name]
            soll.insert(soll.index(nach) + 1 if nach else 0, neu)
        if name == "papiere" and not verwalter:                                             # das leere Konto: die leere Ansicht statt „Kurse“
            soll = ["Noch keine Papiere"]
        _wechsle(p, name)
        _gewaehlt(p, name)
        _namen(p, soll)
        s.ruhig()
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth"), name       # die Seite selbst schiebt sich nie
        p.reload()
        _gewaehlt(p, name)
        _namen(p, soll)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 1024])
def test_reiter_mit_der_tastatur(seite, breite):
    """Links wie in der Leiste: Tab geht von einem zum nächsten, Enter öffnet, der gewählte trägt aria-current und behält den Fokus."""
    s = seite(breite)
    p = s.oeffne("#/einstellungen")
    expect(p.get_by_role("navigation", name="Einstellungen", exact=True).get_by_role("link")).to_have_count(8)
    lagen = p.evaluate("[...document.querySelectorAll('.es-reiter a')].map(n => { const r = n.getBoundingClientRect(); return [r.left, r.top, r.height]; })")
    assert len({x[0] for x in lagen}) == 1 and lagen == sorted(lagen, key=lambda x: x[1])      # untereinander
    assert len({round(x[2]) for x in lagen}) == 1                                              # kein Name bricht um
    assert p.locator(".es-reiter a").evaluate_all("l => l.every(n => n.scrollWidth <= n.clientWidth)")   # und keiner ragt heraus
    _reiter(p).first.focus()
    for taste, ziel in (("Tab", "papiere"), ("Tab", "berechnung"), ("Shift+Tab", "papiere"), ("Shift+Tab", "depots")):
        p.keyboard.press(taste)
        expect(_reiter(p).filter(has_text=NAMEN[ziel])).to_be_focused()
        p.keyboard.press("Enter")
        _gewaehlt(p, ziel)
        gewaehlt = p.locator(".es-reiter a[aria-current=page]")
        expect(gewaehlt).to_have_count(1)
        expect(gewaehlt).to_be_focused()
        expect(gewaehlt).to_be_in_viewport(ratio=1)
        assert gewaehlt.evaluate("n => getComputedStyle(n).outlineStyle") == "solid"
    s.sauber()


def test_zurueck_und_vor_gehen_durch_die_reiter(seite):
    s = seite()
    p = s.oeffne("#/einstellungen/depots")
    for name in ("daten", "ueber"):
        _reiter(p).filter(has_text=re.compile(f"^{NAMEN[name]}$")).click()
        _gewaehlt(p, name)
    p.go_back()
    _gewaehlt(p, "daten")
    p.go_back()
    _gewaehlt(p, "depots")
    p.go_forward()
    _gewaehlt(p, "daten")
    s.sauber()


def test_am_handy_erst_die_liste_dann_der_bereich(seite):
    s = seite(390)
    p = s.oeffne("#/einstellungen")
    expect(p.locator("#seite h1")).to_have_text("Einstellungen")
    expect(p.locator(".es-reiter")).to_have_count(0)
    punkte = p.locator(".es-liste a")
    assert [t.split("\n")[0] for t in punkte.all_inner_texts()] == list(NAMEN.values())
    assert all(len(t.split("\n")[1]) > 10 for t in punkte.all_inner_texts())                    # je ein Halbsatz
    assert all(h >= 44 for h in punkte.evaluate_all("l => l.map(n => n.getBoundingClientRect().height)"))
    punkte.nth(1).click()                                                                       # ein Tippen hin
    _gewaehlt(p, "papiere")
    expect(p.locator(".es-liste")).to_have_count(0)
    p.get_by_role("link", name="Alle Einstellungen").click()                                    # ein Tippen zurück
    expect(p).to_have_url(re.compile(r"#/einstellungen$"))
    expect(punkte).to_have_count(8)
    groesse(p, 1440, 900)                                         # breiter gezogen: Reiter, der erste
    expect(p.locator(".es-reiter a[aria-current=page]")).to_have_text("Depots")
    s.breite = 1440
    s.sauber()


# Sprungmarke → (Reiter, Überschrift, auf der man landet; None: oben im Reiter)
MARKEN = {"einst-meldungen": ("benachrichtigungen", None), "h-zuo": ("depots", "Depots und ihre Nummern"), "h-rech": ("berechnung", None),
           "index-wahl": ("berechnung", "Vergleichsindex"), "h-index": ("berechnung", "Vergleichsindex"),
           "h-folge": ("berechnung", "Welche Stücke gelten als zuerst verkauft?"), "h-steuer": ("berechnung", "Vor oder nach Steuern"),
           "h-ie": ("daten", "Alles sichern"), "import-export": ("daten", "Alles sichern"), "h-import": ("daten", "Einlesen"), "h-pap": ("papiere", "Kurse"),
           "h-stand-daten": ("ueber", "Stand der Daten"), "h-version": ("ueber", "Neue Versionen"),
           "h-einst-0": ("benachrichtigungen", None), "h-einst-5": ("darstellung", None), "h-einst-7": ("ueber", None)}


@pytest.mark.parametrize("breite", [1440, 390])
def test_sprungmarken_fuehren_zum_abschnitt(seite, breite):
    s = seite(breite)
    for marke, (reiter, titel) in MARKEN.items():
        p = s.oeffne("#/einstellungen/" + marke)
        _gewaehlt(p, reiter)
        if titel:
            h = p.locator("#seite h2", has_text=re.compile(f"^{re.escape(titel)}"))
            expect(h, marke).to_be_focused()
            assert h.inner_text() == titel
            expect(h, marke).to_be_in_viewport()
    p = s.oeffne("#/einstellungen/gibt-es-nicht")                                               # unbekannt: wie ohne Zusatz
    expect(p).to_have_url(re.compile(r"#/einstellungen$"))
    expect(p.locator(".es-liste a, .es-reiter a")).to_have_count(8)
    p = s.oeffne("#/einstellungen/bankkonten")
    expect(p).to_have_url(re.compile(r"#/umsaetze\?uf=a%3Dkonten$"))
    s.sauber()


def test_bestaetigung_der_kurse_tagsueber_hat_ihre_alte_adresse(konto):
    s = konto()
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator("#kurseTagHilfe a").click()
    _gewaehlt(p, "papiere")
    expect(p.locator("#h-kurse-tag")).to_be_focused()
    expect(p.locator("input[name=kurse_tag_bedingungen]")).to_be_visible()
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_ungesendete_eingabe_fragt_beim_wechsel_des_reiters(konto, breite):
    s = konto(True, breite)
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    p.locator(RUHE).fill("7")
    frage = p.locator("#nachfrage[open]")
    weg = p.get_by_role("link", name="Alle Einstellungen") if breite == 390 else p.locator(".es-reiter").get_by_role("link", name="Daten")
    weg.click()
    expect(frage).to_contain_text("Eingaben verwerfen?")
    frage.get_by_role("button", name="Weiter bearbeiten").click()
    expect(frage).to_have_count(0)
    _gewaehlt(p, "benachrichtigungen")
    expect(p.locator(RUHE)).to_have_value("7")
    if breite == 390:
        weg.press("Enter")                                                            # auch mit der Tastatur
    else:
        p.locator(".es-reiter a").last.press("Enter")
    expect(frage).to_be_visible()
    p.keyboard.press("Escape")
    expect(p.locator(RUHE)).to_have_value("7")
    p.evaluate("location.hash = '#/uebersicht'")                                      # und beim Verlassen der Seite
    expect(frage).to_be_visible()
    frage.get_by_role("button", name="Weiter bearbeiten").click()
    weg.click()
    frage.get_by_role("button", name="Verwerfen", exact=True).click()
    expect(p.locator(RUHE)).to_have_count(0)                                          # erst wenn der Wechsel geschehen ist, geht es weiter
    _wechsle(p, "daten")
    _gewaehlt(p, "daten")
    _wechsle(p, "benachrichtigungen")
    expect(p.locator(RUHE)).not_to_have_value("7")
    s.sauber()


def test_ohne_offene_eingabe_keine_frage(konto):
    s = konto()
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    vorher = p.locator(RUHE).input_value()
    p.locator(RUHE).fill("7")
    p.locator(RUHE).fill(vorher)                                                       # wieder wie vorher
    p.locator(".es-reiter").get_by_role("link", name="Daten").click()
    _gewaehlt(p, "daten")
    p.locator(".es-reiter").get_by_role("link", name="Benachrichtigungen").click()
    p.locator(RUHE).fill("9")
    p.locator("form.ruhe button[type=submit]").click()
    expect(p.locator("#toast")).to_contain_text("Gespeichert")
    p.locator(".es-reiter").get_by_role("link", name="Daten").click()                                         # gespeichert
    _gewaehlt(p, "daten")
    s.sauber()


def test_betraege_verbergen_in_der_darstellung(seite):
    s = seite()
    p = s.oeffne("#/einstellungen/darstellung")
    haken = p.locator("input[name=verbergen]")
    expect(haken).not_to_be_checked()
    haken.check()
    expect(p.locator("body")).to_have_class(re.compile("verborgen"))
    expect(p.locator("#verbergenBtn")).to_have_text("Beträge zeigen")
    expect(haken).to_be_checked()
    p.locator("#verbergenBtn").click()                                                 # derselbe Schalter wie das Auge oben
    expect(haken).not_to_be_checked()
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_fenster_der_benachrichtigungen_haben_die_knoepfe_immer_im_bild(konto, breite):
    s = konto(True, breite)
    p = s.oeffne("#/meldungen")
    assert _titel(p).all_inner_texts() == ABSCHNITTE["benachrichtigungen"] + ["Erlaubte eigene Server"]      # derselbe Inhalt wie in den Einstellungen
    for knopf in ("#regelNeu", "#wegNeu"):
        p.locator(knopf).click()
        if knopf == "#wegNeu":
            _dienst(p, "pushover")                                                              # vorher ist Speichern gesperrt
        expect(p.locator("#formular button[type=submit]")).to_be_in_viewport(ratio=1)
        p.locator("#formular button[type=submit]").click(trial=True)
        p.keyboard.press("Escape")
        expect(p.locator("#formular")).not_to_be_visible()
    p.locator("#wegNeu").click()
    _dienst(p, "pushover")
    p.locator("#formular button[type=submit]").click()
    expect(p.locator("#formular #esFehlt")).to_be_in_viewport()                                 # was fehlt, steht nicht unter dem Rand
    expect(p.locator("#formular [id^=fehlt-f_] >> nth=0")).to_be_in_viewport()
    p.locator("#formular button", has_text="Abbrechen").click()
    s.sauber()


def test_depots_in_einer_tabelle_und_leere_nummern(seite):
    s = seite()
    s.page.route("**/api/einlesen/zuordnungen", lambda r: r.fulfill(json={"anzahl": 0, "zuordnungen": []}))
    p = s.oeffne("#/einstellungen/depots")
    expect(p.locator("#einstInhalt")).to_contain_text("Die Nummern erscheinen hier mit dem ersten Beleg.")
    expect(p.get_by_role("button", name="Depot umbenennen")).to_have_count(1)
    s.page.unroute("**/api/einlesen/zuordnungen")
    s.page.route("**/api/einlesen/zuordnungen", lambda r: r.fulfill(json={"anzahl": 3, "zuordnungen": [
        {"id": "depot:1", "art": "depot", "nummer": "…01", "nummer_voll": "9999999 01", "ziel": "eigen"},
        {"id": "konto:2", "art": "konto", "nummer": "…03", "nummer_voll": "9999999 03", "ziel": "eigen"},
        {"id": "depot:3", "art": "depot", "nummer": "…05", "nummer_voll": "8888888 05", "ziel": None}]}))
    p = s.oeffne("#/einstellungen/depots")
    expect(p.locator("#einstInhalt table")).to_have_count(1)
    assert [t.strip() for t in p.locator("#einstInhalt thead th").all_inner_texts()][:2] == ["Art", "Steht auf"]
    fremd = p.locator("tbody tr", has_text="wird nicht verwendet")
    expect(fremd.locator(".nr-ende")).to_have_text("05")
    expect(fremd.get_by_role("button", name=re.compile("^Doch verwenden"))).to_be_visible()
    expect(p.locator("tbody tr", has_text="Bankkonto")).to_have_count(0)                         # die stehen unter „Konten“
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_fehlende_angaben_stehen_oben_und_lassen_sich_sammeln(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/einstellungen/papiere")
    expect(p.locator("#h-fehlen")).to_have_count(0)                                              # nur, wenn etwas fehlt
    namenlos = ("ZZ00KRAN0005", "ZZ00NORD0002", "ZZ00WELT0001")

    def ohne(route):
        d = route.fetch().json()
        for x in d["papiere"]:
            if x["isin"] in namenlos:
                x["name"], x["land"] = x["isin"], None
        route.fulfill(json=d)
    gesendet = []

    def annehmen(route):
        if route.request.method != "PUT":
            return route.continue_()
        gesendet.append((route.request.url.rsplit("/", 1)[1], route.request.post_data_json["felder"]))
        if len(gesendet) == 2:                                                                   # das zweite scheitert beim ersten Mal
            return route.fulfill(status=422, json={"fehler": {"code": "regel", "text": "Das ging nicht."}})
        return route.fulfill(json={"papier": {}, "korrekturen": [], "datenstand": 1})
    p.route("**/api/papiere", ohne)
    p.route("**/api/papiere/*", annehmen)
    p = s.oeffne("#/einstellungen/papiere")
    expect(_titel(p).first).to_have_text("Angaben fehlen", use_inner_text=True)
    expect(p.locator("#einstInhalt")).to_contain_text("Drei Papiere haben keinen Namen und kein Land.")
    p.get_by_role("button", name="Drei Papiere ergänzen").click()
    f = p.locator("#formular")
    f.locator("button[type=submit]").click()
    expect(f).to_contain_text("Trag mindestens einen Namen oder ein Land ein.")
    f.locator("[name=name-0]").fill("Erste AG")
    f.locator("[name=land-1]").fill("Musterland")
    f.locator("button[type=submit]").click()
    expect(f).to_contain_text("Das ging nicht.")
    f.locator("button[type=submit]").click()
    expect(p.locator("#toast")).to_contain_text("2 Papiere ergänzt")
    assert gesendet == [("ZZ00KRAN0005", {"name": "Erste AG"}), ("ZZ00NORD0002", {"land": "Musterland"}), ("ZZ00NORD0002", {"land": "Musterland"})]
    s.sauber(erlaubt=("422",))


def test_papiere_suchen_und_steuern_waehlen(seite):
    s = seite()
    p = s.oeffne("#/einstellungen/papiere")
    zeilen = p.locator("table[aria-labelledby=h-pap] tbody tr")
    expect(zeilen).to_have_count(11)
    expect(zeilen.filter(has_text="Kranich")).to_contain_text(re.compile(r"\d,\d\d\s€\s*vom \d\d\.\d\d\.\d{4}"))
    p.locator("#papierSuche").fill("kranich")
    expect(zeilen).to_have_count(1)
    p.locator("#papierSuche").fill("gibt es nicht")
    expect(p.locator("#einstInhalt")).to_contain_text("Kein Papier passt dazu.")
    p.locator(".es-reiter").get_by_role("link", name="Berechnung").click()                                              # eine Suche ist keine Eingabe: keine Rückfrage
    p.locator(".es-reiter").get_by_role("link", name="Daten").click()
    p.locator("#exportFormat").select_option(label="Wealthfolio")
    expect(p.locator("#import-export a", has_text="Datei laden")).to_have_attribute("href", "/api/export/wealthfolio.csv")
    p.locator(".es-reiter").get_by_role("link", name="Berechnung").click()                                              # auch die Wahl des Formats nicht
    p.get_by_label("Vor Steuern").check()
    p.get_by_label("Dividenden und Zinsen mitrechnen").uncheck()
    expect(p).to_have_url(re.compile(r"einstellungen/berechnung\?(?=.*steuer=0)(?=.*div=0)"))
    p.locator("nav a", has_text="Papiere").first.click()
    expect(p.locator("#seite h1")).to_have_text("Papiere")
    assert "steuer=0" in p.url and "div=0" in p.url                                              # die Wahl reist mit
    s.sauber()


# Je Bereich: die Kacheln in ihrer Reihenfolge (Überschrift oder Name) und je Kachel, was darin liegen muss
KACHELN = {
    "depots": [("h-zuo", "table.es-depots")],
    "papiere": [("h-pap", "#papierSuche"), ("h-kurse-tag", "[name=kurse_tag_bedingungen]")],
    "berechnung": [("h-folge", "[name=folge]"), ("h-steuer", "[name=steuer]"), ("h-index", "[name=kennung]")],
    "daten": [("h-ie", "#exportSchutz"), ("h-andere", "#exportFormat"), ("h-import", "#importVorschau"), ("h-stapel", ".leere-ansicht, table.t")],
    "darstellung": [("h-thema", "[name=thema]"), ("Beträge und Stückzahlen verbergen", "[name=verbergen]")],
    "ueber": [("h-version", "[name=versionspruefung]"), ("h-stand-daten", "dl"), ("h-ueber", "a[href='/anmeldung/lizenz.txt']")],
}
WAS = "() => [...document.querySelectorAll('#seite .kachel')].filter(k => k.checkVisibility()).map(k => k.getAttribute('aria-labelledby') || k.getAttribute('aria-label'))"


@pytest.mark.parametrize("breite", [1440, 390])
def test_je_abschnitt_eine_kachel(konto, breite):
    s = konto(True, breite)
    p = s.oeffne("#/einstellungen")
    if breite < 760:                                                                # am Handy ist die Liste der Bereiche eine Kachel
        assert p.evaluate(WAS) == ["Einstellungen"]
    for name, soll in KACHELN.items():
        p = s.oeffne(f"#/einstellungen/{name}")
        s.ruhig()
        assert p.evaluate(WAS) == [k for k, _ in soll], name
        for k, drin in soll:
            kachel = p.locator(f"#seite .kachel[aria-labelledby='{k}'], #seite .kachel[aria-label='{k}']")
            expect(kachel.locator(drin).first).to_be_attached()
        assert p.locator("#seite .es-reiter .kachel, #seite .kachel .es-reiter").count() == 0      # die Spalte der Bereiche bleibt frei
        assert p.locator("#seite .kachel details.auf, #seite .k-knopf").count() == 0, name          # am Handy klappt hier keine Kachel zu
    s.sauber()

"""Umsätze, Einordnung und Bankkonten bequem bedienbar: lange Texte, viele Zeilen, Handy, Tastatur, Rückmeldung nach jedem Schritt,
Rückfrage vor dem Verwerfen und „Beträge verbergen“ ohne verwechselbare Bankkonten. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from lotwise.einlesen import einordnung
from tests.muster import kontobewegungen as kb
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_richtlinie import SAETZE, lange_saetze

ZWECK = "Dauerauftrag Wohnungsverwaltung_Musterstrasse_Hinterhaus_Aufgang_Nordost_Mietkonto_012345678901234567890123456789 und viele Wörter danach bis zum Schluss"
GEGEN = "Wohnungsverwaltungsgesellschaftmitbeschraenkterhaftungundcompagniekommanditgesellschaftnord Beispielstadt"
NAME = "Gemeinsames Haushaltskonto_für_alle_laufenden_Ausgaben_Nord"

# Was aus der Seite, seinem Kasten oder seiner Zelle herausragt oder nur durch Schieben zu erreichen ist
SCHIEF = """wo => { const w = document.querySelector(wo), v = document.documentElement.clientWidth, aus = [];
  if (document.documentElement.scrollWidth > v) aus.push('Seite zu breit');
  for (const s of w.querySelectorAll('.tab-scroll,ul,form')) if (getComputedStyle(s).overflowX !== 'visible' && s.scrollWidth > s.clientWidth + 1) aus.push('schiebt: ' + (s.id || s.className));
  for (const n of w.querySelectorAll('td,th,li,.zeile,.zeile>*,.sub,dd')) { if (!n.getClientRects().length || n.classList.contains('vh')) continue;
    const g = document.createRange(); g.selectNodeContents(n); const t = g.getBoundingClientRect(), k = n.closest('td,th,li').getBoundingClientRect();
    if (t.right > k.right + 1 || t.right > v + 1) aus.push('ragt heraus: ' + n.textContent.slice(0, 40)); }
  return [...new Set(aus)].slice(0, 8); }"""


@pytest.fixture
def neu(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    con = db.oeffnen(ms.datenbank(env))
    kb.einrichten(con, ms.datenbank(env).parent / "belege")

    def fn(c):
        c.execute("""UPDATE kontobewegung SET gegen_konto = NULL, text = 'Sparplan Tante ' || id, suchtext = 'sparplan tante ' || id, gegenpartei = 'Erika Geheim'
                     WHERE bankkategorie = 'zahlungsverkehr' AND konto = (SELECT id FROM bankkonto WHERE nummer = '999999903')""")
        einordnung.alles(c)
        c.execute("UPDATE kontobewegung SET text = ?, gegenpartei = ?, notiz = ? WHERE id % 2 = 0", (ZWECK, GEGEN, "Notiz_" + "x" * 120))
        c.execute("UPDATE bankkonto SET name = ? WHERE nummer = '999999905'", (NAME,))
    db.schreibe(con, fn)
    con.close()
    offen = []
    with ms.laufender_server(env) as basis:
        def oeffnen(breite=1440, schema="light"):
            offen.append(Seite(browser, basis, breite, schema))
            return offen[-1]
        yield oeffnen
        for s in offen:
            s.schliessen()


def _umsaetze(s, uf=""):
    p = s.oeffne("#/umsaetze?uf=" + (uf or "a%3Dliste"))
    p.locator("#umsFuss").wait_for()
    s.ruhig()
    return p


def _vorschlaege(p):
    p.locator("#umsEinordnen button", has_text="bestätigen").first.click()
    p.locator("#formular .ums-vor li").first.wait_for()


@pytest.mark.parametrize("breite,schema", [(1440, "light"), (1440, "dark"), (390, "light"), (390, "dark")])
def test_lange_texte_bleiben_in_ihrer_zeile(neu, breite, schema):
    s = neu(breite, schema)
    p = _umsaetze(s)
    assert p.evaluate(SCHIEF, "#umsInhalt") == []
    text = p.locator("#umsInhalt .ums-text").first
    text.locator("summary").click()
    expect(text).to_contain_text("bis zum Schluss")                          # auch am Handy: der ganze Verwendungszweck
    assert p.evaluate(SCHIEF, "#umsInhalt") == []
    text.locator("summary").focus()                                          # und wieder zu, auch mit der Tastatur
    p.keyboard.press("Enter")
    expect(text).not_to_have_attribute("open", "")
    s.foto("ums-lang")
    _vorschlaege(p)
    assert p.evaluate(SCHIEF, "#formular") == []
    lange = p.locator("#formular .ums-vor li:has(details)")
    zu = [z.bounding_box()["height"] for z in lange.all()]
    p.locator("#formular .ums-vor details").evaluate_all("l => l.forEach(d => { d.open = true; })")
    offen = [z.bounding_box()["height"] for z in lange.all()]
    p.locator("#formular .ums-vor details").evaluate_all("l => l.forEach(d => { d.open = false; })")
    assert zu and all(a < b for a, b in zip(zu, offen)), (zu, offen)                                  # lange Texte eingeklappt
    s.foto("ums-lang-sammel", ganz=False)
    p.keyboard.press("Escape")
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    p.locator("#bankkontenTab").wait_for()
    s.ruhig()
    assert p.evaluate(SCHIEF, "#bankkonten") == []
    p.locator("#bankkonten").screenshot(path=str(_foto(f"ums-bankkonten-{breite}-{schema}")))
    s.sauber()


def _foto(name):
    from tests.oberflaeche.conftest import FOTOS
    FOTOS.mkdir(parents=True, exist_ok=True)
    return FOTOS / f"{name}.png"


def test_bankkonten_bleiben_bei_verborgenen_betraegen_unterscheidbar(neu):
    s = neu()
    p = _umsaetze(s)
    p.keyboard.press("v")
    s.ruhig()
    for endung in ("…03 EUR", "…04 USD", "…05 EUR"):
        expect(p.locator("#umsAbdeckung")).to_contain_text(endung)
        expect(p.locator("#umsKonto option", has_text=endung)).to_have_count(1)
    expect(p.locator("#umsAbdeckung")).not_to_contain_text("300,00")
    expect(p.locator(".ums-notiz").first).to_have_text("Notiz verborgen")
    s.sauber()


def test_csv_der_umsaetze_erst_nach_rueckfrage(neu):
    s = neu()
    p = _umsaetze(s)
    p.keyboard.press("v")
    s.ruhig()
    geladen = []
    p.on("download", lambda d: geladen.append(d))
    for adresse, link in (("#/umsaetze?uf=a%3Dliste", ".ums-csv a"), ("#/einstellungen/daten", "a[href='/api/bewegungen.csv']")):
        p = s.oeffne(adresse)
        p.locator(link).click()
        expect(p.locator("#nachfrage[open]")).to_be_visible()
        p.locator("#nachfrage").get_by_role("button", name="Abbrechen").click()
        assert not geladen
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_beleg_mit_rand_und_einem_weg_zum_original(neu, breite):
    s = neu(breite)
    p = _umsaetze(s)
    stelle = p.locator(".ums-beleg").filter(visible=True).first
    stelle.click()
    dlg = p.locator("#formular")
    expect(dlg.locator("img")).to_be_visible()
    s.ruhig()
    rand = dlg.evaluate("d => d.querySelector('h2').getBoundingClientRect().left - d.getBoundingClientRect().left")
    assert rand >= 14, rand
    assert dlg.locator("a[href$='/datei']:visible").count() == 1
    zu = dlg.get_by_role("button", name="Schließen")
    dlg.locator(".blatt-bild").click()                                       # ganze Seite statt Ausschnitt
    expect(dlg.locator(".blatt-bild")).to_have_attribute("aria-pressed", "true")
    k, d = zu.bounding_box(), dlg.bounding_box()
    assert k["y"] + k["height"] <= d["y"] + d["height"], "„Schließen“ erst nach dem Blättern zu sehen"
    zu.click()
    expect(stelle).to_be_focused()
    p.keyboard.press("v")                                                    # verborgen: kein Bild, der Weg zum Original bleibt (mit Rückfrage)
    s.ruhig()
    stelle.click()
    dlg.locator("a[href$='/datei']").click()
    expect(p.locator("#nachfrage[open]")).to_be_visible()
    s.sauber()


def test_filter_nehmen_nur_lesbares(neu):
    s = neu()
    p = _umsaetze(s)
    zeilen = p.locator("#umsInhalt tbody tr").count()
    s.aufklappen("#umsMehr")
    p.locator("#umsMin").fill("zwölf")
    p.keyboard.press("Tab")
    expect(p.locator("#umsMin")).to_have_attribute("aria-invalid", "true")
    expect(p.locator("#umsFilter")).to_contain_text("Trag einen Betrag wie 12,50 ein.")
    assert p.locator("#umsInhalt tbody tr").count() == zeilen and "min" not in p.url   # die Liste bleibt stehen
    p.locator("#umsMin").fill("-250")                                        # Vorzeichen zählt nicht
    p.keyboard.press("Tab")
    expect(p.locator("#umsFilter")).not_to_contain_text("Trag einen Betrag")
    s.ruhig()
    assert re.search(r"min(=|%3D)250", p.url), p.url
    p = _umsaetze(s)
    s.aufklappen("#umsMehr")
    p.locator("#umsVon").focus()                                             # Datum tippen: das halbe Jahr „0002“ lädt nichts neu
    p.keyboard.type("01012026", delay=60)                                    # Tag und Monat gleich: Ob ein Browser zuerst den Tag erwartet, ist hier egal
    expect(p.locator("#umsVon")).to_have_value("2026-01-01")
    s.ruhig()
    assert "2026-01-01" in p.url
    p = s.oeffne("#/umsaetze?uf=von%3D2026-04-01%26bis%3D2025-04-01")
    expect(p.locator("#umsInhalt")).to_contain_text("Der Anfang liegt nach dem Ende")
    p.locator("#umsInhalt").get_by_role("button", name="Filter zurücksetzen").click()
    expect(p.locator("#umsFuss")).to_contain_text("26 Kontobewegungen")
    s.sauber()


def test_fokus_und_ansage_beim_filtern(neu):
    s = neu()
    p = _umsaetze(s)
    s.aufklappen("#umsMehr")
    k = p.get_by_role("button", name="Eingänge", exact=True)
    k.focus()
    p.keyboard.press("Enter")
    s.ruhig()
    expect(k).to_have_attribute("aria-pressed", "true")
    expect(k).to_be_focused()
    assert p.locator("#umsInhalt[aria-live]").count() == 0                   # angesagt wird die Anzahl, nicht jede Zeile
    expect(p.locator("#umsUnter[role=status]")).to_contain_text("Kontobewegungen")
    s.sauber()


def test_viele_zeilen_behalten_ihren_platz(neu):
    """Weiter unten geladen und dort bestätigt: die Liste bleibt so lang, und der Fokus bleibt in der Zeile."""
    s = neu()

    def kurz(route):                                                         # Seiten zu 10 Zeilen, damit das Muster reicht
        url = route.request.url
        route.continue_(url=url if "je_seite" in url else url + "&je_seite=10")
    s.page.route("**/api/bewegungen?*", kurz)
    p = _umsaetze(s)
    zeilen = p.locator("#umsInhalt tbody tr[data-id]")
    expect(zeilen).to_have_count(10)
    p.locator("#umsWeiter").focus()
    p.keyboard.press("Enter")
    expect(zeilen).to_have_count(20)
    expect(zeilen.nth(10).locator(".ums-art")).to_be_focused()               # weiter bei der ersten neuen Zeile
    zeile = zeilen.nth(11)
    for i in range(10, 20):
        if zeilen.nth(i).get_by_role("button", name="Stimmt").count():
            zeile = zeilen.nth(i)
            break
    bid = zeile.get_attribute("data-id")
    zeile.get_by_role("button", name="Stimmt").click()
    expect(p.locator("#toast")).to_contain_text("Eine Kontobewegung ist bestätigt")
    s.ruhig()
    expect(zeilen).to_have_count(20)
    expect(p.locator(f"#umsInhalt [data-id='{bid}'] .ums-art")).to_be_focused()
    s.sauber()


def test_sammelfenster_rueckfrage_grund_und_fokus(neu):
    s = neu()
    p = _umsaetze(s)
    _vorschlaege(p)
    dlg = p.locator("#formular")
    dlg.get_by_label("Alle auswählen").uncheck()
    expect(dlg.locator("#vorBestaetigen")).to_be_disabled()
    expect(dlg.locator("#vorBestaetigen")).to_have_accessible_description("Erst etwas auswählen.")       # kein gesperrter Knopf ohne Grund
    dlg.get_by_label("Alle auswählen").check()
    expect(dlg.locator("#vorBestaetigen")).to_have_accessible_description("")
    betrag = "n => getComputedStyle(n.querySelector('.num')).color"            # Beträge in derselben Farbe wie in der Liste
    assert dlg.locator(".ums-vor li").first.evaluate(betrag) == p.locator("#umsInhalt tbody tr[data-id]").first.locator("td.n").first.evaluate(betrag)
    kopf = dlg.locator(".ums-vor li").nth(1)
    kopf.locator("label b").click()                                          # der Text wählt mit, nicht nur das kleine Kästchen
    expect(kopf.locator("input[type=checkbox]")).not_to_be_checked()
    kopf.locator("label b").click()
    dlg.locator(".ums-vor select").first.select_option("sonstiges")
    p.keyboard.press("Escape")
    expect(dlg.locator(".verwerfen")).to_be_visible()                        # geänderte Arten gehen nicht still verloren
    dlg.get_by_role("button", name="Weiter bearbeiten").click()
    dlg.locator("#vorBestaetigen").click()
    expect(p.locator("#toast")).to_contain_text("Kontobewegungen sind bestätigt")
    expect(dlg).not_to_be_visible()
    s.ruhig()
    expect(p.locator("#umsEinordnen button", has_text="zurücknehmen").first).to_be_focused()
    s.sauber()


def test_regel_rueckmeldung_und_ruecknahme(neu):
    s = neu()
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    p.locator("#umsEinordnen button", has_text="Regeln").click()
    dlg = p.locator("#formular")
    anlegen = dlg.get_by_role("button", name="Regel anlegen")
    anlegen.click()
    expect(dlg.locator("#fehlt-muster")).to_contain_text("mindestens drei Zeichen")
    dlg.locator("[name=muster]").fill("Sparplan")
    dlg.locator("[name=art]").select_option("umbuchung")
    expect(anlegen).to_be_enabled()
    anlegen.click()
    expect(p.locator("#toast")).to_contain_text("Regel angelegt")
    expect(dlg.locator("#regelListe li")).to_have_count(1)
    dlg.get_by_role("button", name=re.compile("Regel .*löschen")).click()
    expect(dlg).to_contain_text("Noch keine Regel")
    p.locator("#toast").get_by_role("button", name="Rückgängig").click()
    expect(dlg.locator("#regelListe li")).to_contain_text("Zwischen eigenen Konten")
    p.keyboard.press("Escape")                                               # alles gespeichert: keine Frage nach dem Verwerfen
    expect(dlg).not_to_be_visible()
    s.sauber()


def test_bankkonten_tastatur_und_zahlen(neu):
    s = neu()
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    zeile = p.locator("#bankkontenTab tbody tr", has_text="…06")
    knopf = zeile.get_by_role("button", name="Ausblenden …: Bankkonto …06 EUR")      # vier gleiche Knöpfe sind vorgelesen unterscheidbar
    knopf.focus()
    p.keyboard.press("Enter")
    expect(p.locator("#formular h2")).to_have_text("Bankkonto ausblenden und 1 Kontobewegung löschen?")
    p.locator("#formular").get_by_role("button", name="Ausblenden und löschen").click()
    expect(p.locator("#toast")).to_contain_text("Ausgeblendet: 1 Kontobewegung gelöscht")
    s.ruhig()
    expect(zeile.get_by_role("button", name="Wieder einblenden")).to_be_focused()
    s.sauber()


def test_handy_tippflaechen(neu):
    s = neu(390)
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    p.locator("#umsAbgleich summary").first.click()
    expect(p.locator("#umsAbgleich")).to_contain_text("ohne passende Buchung")
    s.ruhig()
    klein = """wo => [...document.querySelectorAll(wo)].filter(n => n.getClientRects().length).map(n => [n.textContent.slice(0, 30), n.getBoundingClientRect().height]).filter(([, h]) => h < 40)"""
    assert p.evaluate(klein, "#umsAbgleich summary, #umsAbgleich li a") == []
    p = _umsaetze(s)
    assert p.locator("#umsInhalt .ums-art").count()
    assert p.evaluate(klein, "#umsInhalt .ums-art, #umsInhalt .bk-zusatz a, #umsInhalt .bk-zusatz .knopf, #umsInhalt .ums-text summary, #umsMehr, #umsFolge, #umsMonat") == []
    _vorschlaege(p)
    assert p.evaluate(klein, "#formular .schalter, #formular .ums-vor select") == []
    s.sauber()


@pytest.mark.parametrize("ansicht", ["", "?uf=a%3Dliste", "?uf=a%3Dkonten"])
def test_richtlinie_auch_mit_kontobewegungen(neu, ansicht):
    """test_richtlinie.py sieht die Seite „Konten“ nur leer (die Musterdaten haben keine Kontoauszüge): dieselben Regeln hier mit Daten."""
    s = neu(1440)
    p = s.oeffne("#/umsaetze" + ansicht)
    p.locator("#umsInhalt table").first.wait_for()
    s.ruhig()
    funde = lange_saetze(p.evaluate(SAETZE))
    assert not funde, " | ".join(funde)
    haupt = p.evaluate("() => [...document.querySelectorAll('#seite .knopf.haupt')].filter(k => k.checkVisibility()).map(k => k.textContent.trim())")
    assert len(haupt) <= 1, haupt


# --- Kacheln und Suche -----------------------------------------------------------------------------------------------
LISTE, KONTEN = "#/umsaetze?uf=a%3Dliste", "#/umsaetze?uf=a%3Dkonten"
FREI = "wo => [...document.querySelectorAll(wo)].filter(n => n.closest('.kachel')).map(n => n.id || n.className)"


@pytest.mark.parametrize("breite", [1440, 390])
def test_was_in_kacheln_steht_und_was_frei_bleibt(seite_konto, breite):
    s = seite_konto(breite)
    for adresse, warten, kacheln in (("#/umsaetze", ".bk-monate", ["In Euro", "In US-Dollar"]), (LISTE, ".ums-t", ["Kontobewegungen"]),
                                     (KONTEN, "#kbTafel", ["Bankkonten", "Buchungen von Hand", "So ordnet Lotwise Bewegungen ein", "Passen Kontobewegungen und Buchungen zusammen?"])):
        p = s.oeffne(adresse)
        p.locator(warten).first.wait_for()
        assert p.locator("#umsInhalt .kachel h2").evaluate_all("l => l.map(h => h.innerText.trim())") == kacheln, adresse
        assert p.locator(".k-knopf").count() == 0, adresse                    # hier klappt am Handy keine Kachel zu
        luecken = p.locator("#umsAbdeckung > details.kachel")
        expect(luecken).to_have_count(1)
        assert luecken.get_attribute("open") is None
        assert p.evaluate(FREI, "#umsWahl, #seite nav.reiter, #umsFilter .leiste, #umsFilter .chips, #umsWerkzeuge > *") == [], adresse
    p = s.oeffne(LISTE)
    expect(p.locator(".kachel #umsFuss")).to_be_visible()                     # Anzahl und Summen gehören zur Liste
    expect(p.locator("#h-liste")).to_have_text("Kontobewegungen")
    assert p.locator(".k-kopf.vh > #h-liste").count() == 1                    # die einzige Kachel: Ihre Überschrift hören nur Vorleseprogramme
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_suche_aus_den_monaten(seite_konto, breite):
    """Wer unter „Monate“ sucht, sieht die Treffer als Liste; das Feld behält Fokus und Text. „Zurück“ zeigt wieder die Monate, × nimmt die Suche weg."""
    s = seite_konto(breite)
    p = s.oeffne("#/umsaetze")
    p.locator(".bk-monate").first.wait_for()
    feld, reiter = p.locator("#umsSuche"), p.locator("#seite nav.reiter [aria-current=page]")
    expect(p.locator("#umsMehr")).to_have_count(0)
    p.keyboard.press("/")
    expect(feld).to_be_focused()
    p.keyboard.type("gutsch", delay=30)
    expect(p.locator("#umsFuss")).to_contain_text("7 Kontobewegungen")
    expect(reiter).to_have_text(re.compile("ewegungen$"))
    expect(feld).to_be_focused()
    p.keyboard.type("rift", delay=30)                                         # weitertippen ohne neuen Griff
    expect(p.locator("#umsFilter .chip")).to_contain_text("gutschrift")
    expect(feld).to_have_value("gutschrift")
    expect(feld).to_be_focused()
    s.ruhig()
    p.go_back()                                                              # die ganze Suche ist ein Schritt im Verlauf
    expect(p.locator(".bk-monate").first).to_be_visible()
    expect(reiter).to_have_text("Monate")
    expect(feld).to_have_value("")
    feld.fill("dividende.pdf")                                               # Dateiname der Abrechnung
    expect(p.locator("#umsFuss")).to_contain_text("1 Kontobewegung")
    p.get_by_role("button", name="Suche entfernen").click()
    expect(p.locator("#umsFuss")).to_contain_text("27 Kontobewegungen")
    expect(feld).to_have_value("")
    s.sauber()


def test_monate_behalten_die_kontowahl_bei_der_suche(seite_konto):
    s = seite_konto()
    p = s.oeffne("#/umsaetze")
    giro = p.locator("#umsKonto option", has_text="…05").get_attribute("value")
    p.locator("#umsKonto").select_option(giro)
    expect(p.locator("#umsInhalt h2")).to_have_count(1)
    s.ruhig()
    p.locator("#umsSuche").fill("miete")
    expect(p.locator("#umsFuss")).to_contain_text("2 Kontobewegungen")
    expect(p.locator("#umsKonto")).to_have_value(giro)
    p.locator("#seite nav.reiter").get_by_role("link", name="Monate").click()        # auch die Reiter behalten sie; die Suche ist dann weg
    expect(p.locator("#umsInhalt h2")).to_have_count(1)
    expect(p.locator("#umsKonto")).to_have_value(giro)
    expect(p.locator("#umsSuche")).to_have_value("")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_weg_zur_abrechnung_an_der_zeile(seite_konto, breite):
    s = seite_konto(breite)
    p = s.oeffne("#/uebersicht")                                              # erst das Depot: Ohne es kennt die Zeile ihren Kauf noch nicht
    p.evaluate("h => { location.hash = h; }", LISTE)
    p.locator("#umsFuss").wait_for()
    s.ruhig()
    zeile = lambda text: p.locator("#umsInhalt tbody tr[data-id]", has_text=text)
    kauf, ertrag = zeile("WERTPAPIER-KAUF"), zeile("ZINSEN/DIVIDENDEN")
    for z in (kauf, ertrag):
        weg = z.locator("a.ums-abrechnung")
        expect(weg).to_have_text("Beleg ansehen")
        r = p.request.get(s.basis + weg.get_attribute("href"))
        assert r.ok and r.body().startswith(b"%PDF")
    namen = {b["art"]: b["buchungen"][0]["beleg"] for b in p.request.get(s.basis + "/api/bewegungen?je_seite=500").json()["bewegungen"] if b["buchungen"]}
    assert kauf.locator("a.ums-abrechnung").get_attribute("href") == f"/api/dokumente/{namen['wertpapier']}/datei"
    expect(zeile("Wertpapier-Depot").locator("a.ums-abrechnung")).to_have_count(0)      # der Auszug hat selbst gebucht: keine Abrechnung
    expect(ertrag.locator(".bn-mehr")).to_have_count(0)                       # zwei Wege: beide sichtbar
    # beim Kauf sind es drei: der dritte liegt im Menü, und nach dem Fenster steht der Fokus wieder dort
    mehr = kauf.locator(".bn-mehr > button")
    expect(kauf.locator(".ums-beleg")).to_be_hidden()
    mehr.click()
    kasten = kauf.locator(".bn-menue").bounding_box()
    assert kasten["x"] >= 0 and kasten["x"] + kasten["width"] <= breite, kasten
    kauf.locator(".ums-beleg").click()
    expect(p.locator("#formular[open] h2")).to_have_text("Stelle im Auszug")
    p.locator("#formular").get_by_role("button", name="Schließen").click()
    expect(mehr).to_be_focused()
    expect(kauf.locator(".bn-menue")).to_be_hidden()
    s.sauber()


def test_hoechstens_zwei_handlungen_je_zeile(seite_konto):
    p = seite_konto().oeffne(LISTE)
    p.locator("#umsFuss").wait_for()
    zuviel = p.locator("#umsInhalt tbody tr[data-id] .bk-zusatz").evaluate_all("""l => l.map(z => [...z.querySelectorAll('a,.knopf')].filter(k => k.checkVisibility() && !k.hasAttribute('aria-expanded')).map(k => k.textContent)).filter(x => x.length > 2)""")
    assert zuviel == []


def test_weniger_zeigen_klappt_die_liste_zurueck(neu):
    s = neu()

    def kurz(route):
        url = route.request.url
        route.continue_(url=url if "je_seite" in url else url + "&je_seite=10")
    s.page.route("**/api/bewegungen?*", kurz)
    p = _umsaetze(s)
    zeilen, knopf = p.locator("#umsInhalt tbody tr[data-id]"), p.locator("#umsWeiter")
    expect(zeilen).to_have_count(10)
    while knopf.inner_text() != "Weniger zeigen":
        vorher = zeilen.count()
        knopf.click()
        expect(zeilen).not_to_have_count(vorher)
        s.ruhig()
    assert zeilen.count() > 20
    knopf.click()
    expect(zeilen).to_have_count(10)
    expect(knopf).to_be_focused()
    s.sauber()


def test_fokus_nach_von_hand_eingetragen_aus_dem_menue(seite_konto):
    """Liegt „von Hand eingetragen“ im Zeilenmenü, steht der Fokus nach dem Fenster wieder auf „Mehr“."""
    s = seite_konto(1440)
    nr = []

    def mit_buchung(route):
        r = route.fetch()
        d = r.json()
        d["bewegungen"][0].update(art_quelle="vorschlag", kontobuchung=nr[0], von_hand=False, buchungen=[], fundstelle=None)
        route.fulfill(response=r, json=d)
    p = s.page
    p.goto(s.basis + "/#/umsaetze")
    nr.append(next(b["id"] for b in p.request.get(s.basis + "/api/kontobuchungen?aktiv=alle").json()["buchungen"] if b["aktiv"]))
    p.route("**/api/bewegungen?*", mit_buchung)
    p = _umsaetze(s)
    zeile = p.locator("#umsInhalt tbody tr[data-id]").first
    mehr = zeile.locator(".bn-mehr > button")
    mehr.focus()
    p.keyboard.press("Enter")
    zeile.locator(".bn-menue button", has_text="von Hand eingetragen").focus()
    p.keyboard.press("Enter")
    expect(p.locator("#formular[open]")).to_be_visible()
    s.ruhig()
    p.keyboard.press("Escape")
    expect(p.locator("#formular[open]")).to_have_count(0)
    expect(mehr).to_be_focused()
    s.sauber()

"""Gliederung aus der Sicht eines Neulings: sieben Hauptpunkte in Alltagssprache, ein Knopf „Hinzufügen“, geprüft wird nur auf
„Belege“, Wertpapiere beginnen je Papier, die Seite „Konten“ beginnt mit den Monaten, und jede weitere Adresse
(Lesezeichen, Verweise in Nachrichten) führt samt Parametern ans richtige Ziel."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.test_umsaetze import neu, umsatz_server  # noqa: F401  (Muster mit Bankkonten)

BREITEN = pytest.mark.parametrize("breite", [1440, 390])
PUNKTE = ["Übersicht", "Papiere", "Charts", "Dividenden & Zinsen", "Konten", "Belege", "Einstellungen"]


def _hinzufuegen(p):
    return p.locator("#einBtn:visible, #einBtn2:visible").first


def _eingabe(p):
    return p.locator("#formular[open] #einForm")


def test_hauptpunkte_reihenfolge_und_tasten(seite):
    s = seite()
    p = s.oeffne()
    links = p.locator("#nav a")
    assert [re.sub(r"\s*\d+$", "", t).strip() for t in links.all_text_contents()] == PUNKTE
    offen = s.ersatz.echt("/api/status")["pruefliste"]["offen"]
    assert offen and p.locator("#nav .zahl").all_text_contents() == [str(offen)]              # eine Zahl, nur an „Belege“
    expect(links.filter(has_text="Belege").locator(".zahl")).to_have_count(1)
    for i, name in enumerate(PUNKTE):
        p.keyboard.press(str(i + 1))
        expect(p.locator("#seite h1")).to_have_text(name)
        expect(links.nth(i)).to_have_attribute("aria-current", "page")
    s.sauber()


def test_leiste_am_handy(seite):
    s = seite(390)
    p = s.oeffne()
    leiste = p.locator("#tabbar a")
    assert [re.sub(r"\s*\d+$", "", t).strip() for t in leiste.all_text_contents()] == ["Übersicht", "Papiere", "Dividenden", "Belege", "Mehr"]
    expect(leiste.nth(2)).to_have_attribute("aria-label", "Dividenden & Zinsen")                 # vorgelesen wird der volle Name
    expect(leiste.nth(3)).to_have_attribute("aria-label", re.compile(r"^Belege, \d+"))
    assert leiste.evaluate_all("l => l.every(a => a.scrollWidth <= a.clientWidth + 1)")          # kein Name ist abgeschnitten
    leiste.nth(4).click()
    for name in ("Charts", "Konten", "Einstellungen", "Hilfe"):
        expect(p.locator("#seite").get_by_role("link", name=name).first).to_be_visible()
    s.sauber()


ALT = [("#/kaeufe", "Papiere", r"#/kaeufe$"),
       ("#/kaeufe?g=papier", "Papiere", r"#/kaeufe\?g=papier$"),
       ("#/kaeufe?zr=seit&f=status:bestand&sort=einsatz&dir=auf", "Papiere", r"f=status:bestand"),
       ("#/ertraege?zr=3j", "Dividenden & Zinsen", r"#/ertraege\?zr=3j$"),
       ("#/umsaetze", "Konten", r"#/umsaetze$"),
       ("#/umsaetze?uf=min%3D100", "Konten", r"min%3D100"),
       ("#/belege", "Belege", r"#/belege$"),
       ("#/belege?t=alle", "Belege", r"t=alle"),
       ("#/belege?t=erledigt", "Belege", r"t=erledigt"),
       ("#/abgleich", "Belege", r"#/belege\?t=bank$"),
       ("#/abgleich?st=abw&f=depot:eigen", "Belege", r"#/belege\?(?=.*t=bank)(?=.*st=abw)(?=.*f=depot:eigen)"),
       ("#/einstellungen/h-pap", re.compile("Einstellungen|Papiere & Kurse"), r"#/einstellungen/papiere$"),
       ("#/einstellungen/h-bk", "Konten", r"#/umsaetze\?uf=a%3Dkonten$"),
       ("#/papier/ZZ00KRAN0005", "Kranich", r"#/papier/ZZ00KRAN0005$"),
       ("#/meldungen", re.compile("Einstellungen|Benachrichtigungen"), r"#/einstellungen/benachrichtigungen$")]


@BREITEN
def test_weitere_adressen_fuehren_ans_ziel(seite, breite):
    s = seite(breite)
    for adresse, titel, ziel in ALT:
        p = s.oeffne(adresse)
        expect(p.locator("#seite h1"), adresse).to_contain_text(titel)
        assert re.search(ziel, p.url), (adresse, p.url)
        s.sauber()


@BREITEN
def test_verweis_auf_kaeufe_zeigt_die_kaeufe(seite, breite):
    """Mit Filter oder Reihenfolge meint die Adresse jeden Kauf, und mit k= öffnet sich weiter genau dieser Kauf."""
    s = seite(breite)
    p = s.oeffne("#/kaeufe?f=einstand:geschaetzt")
    zeilen = p.locator("#seite tbody tr.klick")
    expect(zeilen).to_have_count(3)
    expect(p.locator("tr.gruppe")).to_have_count(0)
    p = s.oeffne("#/kaeufe?k=3")
    expect(p.locator("#kaufAuszug")).to_be_visible()
    s.sauber()


def test_zurueck_nach_einer_weiterleitung(seite):
    """Die Weiterleitung legt keinen Eintrag im Verlauf an: „Zurück“ bleibt nicht an der Weiterleitung hängen."""
    s = seite()
    p = s.oeffne("#/uebersicht")
    p.evaluate("location.hash = '#/abgleich'")
    expect(p.locator("#seite h1")).to_have_text("Belege")
    p.go_back()
    expect(p.locator("#seite h1")).to_have_text("Übersicht")
    s.sauber()


@BREITEN
def test_belege_und_pruefen_hat_drei_reiter(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/belege")
    reiter = p.locator("#seite nav.reiter a")
    assert [re.sub(r"\s*\d+$", "", t).strip() for t in reiter.all_text_contents()] == (["Fragen", "Alle", "Bankvergleich"] if breite <= 760 else ["Offene Fragen", "Alle Belege", "Vergleich mit der Bank"])
    for i, zeigt in ((1, r"beleg-\d+\.pdf"), (2, "Stückzahl|Depotauszug"), (0, "Frage|klären")):
        reiter.nth(i).click()
        expect(reiter.nth(i)).to_have_attribute("aria-current", "page")
        expect(p.locator("#seite")).to_contain_text(re.compile(zeigt))
    p.get_by_role("link", name="Erledigte Fragen").click()
    expect(p).to_have_url(re.compile("t=erledigt"))
    expect(p.locator("#seite h2", has_text="Erledigte Fragen")).to_be_visible()                     # die Adresse wechselt einen Moment vor der Seite
    expect(p.locator("#seite h2")).to_have_text("Erledigte Fragen")
    expect(reiter.nth(0)).to_have_attribute("aria-current", "page")                                 # sie gehören zu „Offene Fragen“
    p.get_by_role("link", name="‹ Offene Fragen").click()
    expect(reiter.nth(0)).to_have_attribute("aria-current", "page")
    s.sauber()


def test_zustaende_der_belege_sind_erklaert(seite):
    s = seite()

    def bunt(r):
        d = r.fetch().json()
        for x, z in zip(d["dokumente"], ("gebucht", "ignoriert", "gelesen", "fehler", "gebucht")):
            x["zustand"] = z
        r.fulfill(json=d)
    s.page.route(re.compile(r".*/api/dokumente\?.*"), bunt)
    p = s.oeffne("#/belege?t=alle")
    for wort, satz in (("eingetragen", "gehört zu einer Buchung"), ("nicht gelesen", "Lies sie neu")):
        k = p.locator(".fr-belege .wort").get_by_text(wort, exact=True)
        expect(k).to_have_count(1)                                                                # einmal erklärt genügt
        assert satz in p.locator("#" + k.get_attribute("data-erkl")).text_content()
    ohne = p.locator(".fr-belege .wort").get_by_text("ohne Buchung", exact=True)                    # zwei Gründe, jeder einmal erklärt
    expect(ohne).to_have_count(2)
    gruende = " ".join(p.locator("#" + k.get_attribute("data-erkl")).text_content() for k in ohne.all())
    assert "nichts einzutragen" in gruende and "Du musst nichts tun" in gruende
    expect(p.locator(".fr-belege").get_by_role("button", name="Mehr")).to_have_count(0)            # der Knopf sagt, was kommt
    s.sauber()


@BREITEN
def test_hinzufuegen_beleg_zuerst(seite, breite):
    s = seite(breite)
    p = s.oeffne()
    k = _hinzufuegen(p)
    expect(k).to_contain_text("Hinzufügen")                                                      # beschriftet, auch am Handy
    k.click()
    menue = p.locator("#formular[open]")
    menue.locator("#ablageFenster").wait_for()                                                   # das Fenster lädt sein Modul erst beim Öffnen
    expect(menue.locator("h2")).to_have_text("Hinzufügen")                                         # die Ansicht wird erst beim Klick geladen
    assert [t for t in menue.locator("button").all_inner_texts() if t != "Ganzen Ordner auswählen"] == [
        "Schließen", "Belege hochladen", "Kauf", "Verkauf", "Dividende, Zinsen", "Einzahlung", "Auszahlung", "Etwas anderes"]
    kasten = menue.bounding_box()
    assert kasten["x"] >= 0 and kasten["x"] + kasten["width"] <= breite
    with p.expect_file_chooser() as wahl:
        menue.get_by_role("button", name="Belege hochladen").click()
    wahl.value.set_files([datei("Rundschreiben.pdf", b"%PDF-1.4\n%%EOF\n")])
    expect(p.locator("#seite h1")).to_have_text("Belege")                                # dort steht, was daraus wird
    p.locator("#lauf button", has_text="Ausblenden").wait_for(timeout=300000)
    s.ruhig(timeout=300000)
    k.click()
    menue.get_by_role("button", name="Kauf", exact=True).click()
    expect(_eingabe(p)).to_be_visible()
    s.sauber()


def test_hinzufuegen_mit_der_tastatur(seite):
    s = seite()
    p = s.oeffne()
    k = _hinzufuegen(p)
    k.focus()
    p.keyboard.press("Enter")
    menue = p.locator("#formular")
    expect(menue.get_by_role("button", name="Belege hochladen")).to_be_focused()
    p.keyboard.press("Escape")
    expect(menue).to_be_hidden()
    expect(k).to_be_focused()
    p.keyboard.press("Enter")
    p.keyboard.press("Tab")
    p.keyboard.press("Tab")
    p.keyboard.press("Enter")
    expect(_eingabe(p)).to_be_visible()
    p.keyboard.press("ArrowDown")
    p.locator("#papierListe [role=option]").first.wait_for()
    p.keyboard.press("Escape")                                                                    # erst die Vorschläge, dann das Fenster
    expect(p.locator("#papierListe")).to_be_hidden()
    p.keyboard.press("Escape")
    expect(_eingabe(p)).to_have_count(0)
    expect(k).to_be_focused()                                                                     # zurück, wo man war
    p.keyboard.press("n")                                                                         # das Kürzel gilt weiter
    expect(menue.get_by_role("button", name="Belege hochladen")).to_be_focused()
    s.sauber()


def test_wertpapiere_beginnen_je_papier(seite):
    s = seite()
    p = s.oeffne("#/kaeufe")
    expect(p.get_by_label("Ansicht", exact=True)).to_have_value("papier")
    depot = s.ersatz.echt("/api/depot")
    gruppen = p.locator("tr.gruppe")
    expect(gruppen).to_have_count(len({t["isin"] for t in depot["tranchen"] if not (t["einstand_offen"] or t["erloes_offen"])}))
    expect(p.locator("tr.klick:not(.gruppe)")).to_have_count(0)
    g = gruppen.filter(has_text="Kranich").first
    g.get_by_role("button", name="aufklappen").focus()
    p.keyboard.press("Enter")
    n = sum(1 for t in depot["tranchen"] if "Kranich" in depot["papiere"][t["isin"]]["name"] and not (t["einstand_offen"] or t["erloes_offen"]))
    kaeufe = p.locator("tr.klick:not(.gruppe)")
    expect(kaeufe).to_have_count(n)
    kaeufe.first.click()
    expect(p.locator("#kaufAuszug")).to_be_visible()
    expect(p.locator("#seite h1")).to_contain_text("Kranich")                                     # der Kauf öffnet sich auf der Seite seines Papiers
    p.keyboard.press("Escape")
    p = s.oeffne("#/kaeufe")
    g.locator("a").first.click()                                                                  # der Name führt zur Seite des Papiers
    expect(p.locator("#seite h1")).to_contain_text("Kranich")
    expect(p.locator("#nav a[aria-current=page]")).to_contain_text("Papiere")
    s.sauber()


def test_wertpapiere_am_handy_vom_papier_zu_seinen_kaeufen(seite):
    s = seite(390)
    p = s.oeffne("#/kaeufe")
    p.locator("#seite tr.gruppe a", has_text="Kranich").first.click()
    expect(p.locator("#seite h1")).to_contain_text("Kranich")
    p.locator("#seite tr.klick button[data-k]").first.click()
    expect(p.locator("#kaufAuszug")).to_be_visible()
    s.sauber()


@BREITEN
def test_uebersicht_sagt_in_einem_satz_was_offen_ist(seite, breite):
    s = seite(breite)
    p = s.oeffne()
    n = s.ersatz.echt("/api/status")["pruefliste"]["offen"]
    zeile = p.locator(".re-satz")
    expect(zeile).to_have_count(1)
    expect(zeile).to_have_text(f"{n} Fragen sind offen. Fragen klären" if n > 1 else "Eine Frage ist offen. Frage klären")
    assert len(re.findall("Fragen? (ist|sind) offen", p.locator("#seite").inner_text())) == 1
    expect(p.locator("#cVerlauf svg")).to_be_visible()
    if breite == 390:
        s.aufklappen("#h-beitrag .k-knopf", "#h-auf .k-knopf", "#h-ertr .k-knopf")
    for k in ("#cBeitrag", "#cAuf", "#cErtrag svg"):
        expect(p.locator(k)).to_be_visible()
    p.locator(".kachel button", has_text="Branche").click()
    expect(p.locator("#cAuf")).to_be_visible()
    zeile.locator("a").click()
    expect(p.locator("#seite h1")).to_have_text("Belege")
    expect(p.locator("#seite nav.reiter a[aria-current=page]")).to_contain_text("Fragen")
    s.sauber()


@BREITEN
def test_bankkonto_beginnt_mit_den_monaten(neu, breite):  # noqa: F811
    oeffnen, _ = neu
    s = oeffnen(breite)
    p = s.oeffne("#/umsaetze")
    monate = p.locator("[data-monat]")
    expect(monate.first).to_be_visible()
    daten = p.request.get(s.basis + "/api/bewegungen/monate").json()["monate"]
    da = p.locator("[data-monat]:has(a)")                                                         # je Währung ein Abschnitt, darin die Monate, neueste zuerst
    for w in ("EUR", "USD"):
        assert [m.get_attribute("data-monat") for m in da.all() if m.get_attribute("data-waehrung") == w] == [d["monat"] for d in daten if d["waehrung"] == w]
    assert [d["monat"] for d in daten] == sorted((d["monat"] for d in daten), reverse=True)
    assert monate.first.bounding_box()["y"] < s.page.viewport_size["height"] - 60                 # auf dem ersten Bildschirm
    ziel = next(d for d in daten if d["monat"] == "2025-01" and d["waehrung"] == "EUR")
    p.locator("[data-monat='2025-01'][data-waehrung=EUR]").locator("a").click()
    zeilen = p.locator("#umsInhalt [data-id]")
    expect(zeilen).to_have_count(sum(d["anzahl"] for d in daten if d["monat"] == ziel["monat"]))
    expect(p.locator("#umsMonat")).to_have_value("2025-01")
    fuss, erste = p.locator("#umsFuss").bounding_box(), zeilen.first.bounding_box()
    assert fuss["y"] < erste["y"]                                                                 # die Summe steht über den Zeilen
    expect(p.locator("#umsMehr")).to_have_attribute("aria-expanded", "false")                               # seltene Filter sind zu
    if s.breite <= 760:
        p.locator("#umsMehr").click()                                                             # am Handy steht der Monat in den Feldern
    p.locator("#umsMonat").select_option("")
    expect(p.locator("#umsFuss")).to_contain_text("26 Kontobewegungen")
    s.sauber()


def test_reihenfolge_ist_ein_knopf(neu):  # noqa: F811
    oeffnen, _ = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    k = p.locator("#umsFolge")
    expect(k).to_contain_text("Neueste zuerst")
    assert k.evaluate("k => parseFloat(getComputedStyle(k).borderTopWidth)") >= 1
    tag = p.locator("#umsInhalt tbody tr > :first-child")
    neueste = tag.first.inner_text()
    k.click()
    expect(k).to_contain_text("Älteste zuerst")
    expect(tag.first).not_to_have_text(neueste)
    s.sauber()


@BREITEN
def test_namen_und_regeln_der_bankkonten_beim_bankkonto(neu, breite):  # noqa: F811
    oeffnen, _ = neu
    s = oeffnen(breite)
    p = s.oeffne("#/umsaetze")
    p.locator("#seite nav.reiter a", has_text=re.compile("^Konten")).click()
    expect(p.locator("#bankkontenTab")).to_contain_text("…05")
    expect(p.locator("#umsEinordnen").get_by_role("button", name="Regeln")).to_be_visible()
    p = s.oeffne("#/einstellungen/depots")
    expect(p.locator("#bankkonten")).to_have_count(0)                                             # nur an einem Ort
    s.sauber()

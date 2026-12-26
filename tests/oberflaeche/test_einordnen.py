"""Einordnung und Abgleich auf der Seite „Umsätze“: Art von Hand, Vorschläge einzeln und gesammelt bestätigen und zurücknehmen,
Regeln mit Trefferzahl vorher, Tafel „Abgleich mit den Buchungen“, alles auch mit der Tastatur, am Handy und mit „Beträge verbergen“ dicht."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from lotwise.einlesen import einordnung
from tests.muster import kontobewegungen as kb
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_verbergen import _pruefen

GEHEIM = ("Erika Geheim", "Quorbach", "Sparplan Tante")


def lage_bauen(tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    con = db.oeffnen(ms.datenbank(env))
    erw = kb.einrichten(con, ms.datenbank(env).parent / "belege")

    def fn(c):
        # Zahlungen des Verrechnungskontos, deren Gegenkonto der Auszug nicht nennt: ihre Art ist nur ein Vorschlag
        c.execute("""UPDATE kontobewegung SET gegen_konto = NULL, text = 'Sparplan Tante ' || id, suchtext = 'sparplan tante ' || id,
                     gegenpartei = 'Erika Geheim' WHERE bankkategorie = 'zahlungsverkehr' AND konto = (SELECT id FROM bankkonto WHERE nummer = '999999903')""")
        einordnung.alles(c)
        # eine gebuchte Zeile, deren Betrag nicht zum Beleg passt
        c.execute("UPDATE kontobewegung SET betrag_kw = betrag_kw - 7 WHERE art_quelle = 'buchung' AND konto = (SELECT id FROM bankkonto WHERE nummer = '999999903')")
    db.schreibe(con, fn)
    erw["konto"] = "konto:" + str(con.execute("SELECT id FROM bankkonto WHERE nummer = '999999903'").fetchone()[0])
    erw["vorschlaege"] = [r[0] for r in con.execute("SELECT id FROM kontobewegung WHERE art_quelle = 'vorschlag' ORDER BY buchungstag DESC, id DESC")]
    erw["gebucht"] = con.execute("SELECT id FROM kontobewegung WHERE art_quelle = 'buchung' ORDER BY id LIMIT 1").fetchone()[0]
    con.close()
    erw["db"] = ms.datenbank(env)
    assert len(erw["vorschlaege"]) >= 4
    return env, erw


@pytest.fixture
def neu(browser, tmp_path):
    env, erw = lage_bauen(tmp_path)
    offen = []
    with ms.laufender_server(env) as basis:
        def oeffnen(breite=1440):
            offen.append(Seite(browser, basis, breite))
            return offen[-1]
        yield oeffnen, erw
        for s in offen:
            s.schliessen()


def _zeile(p, bid):
    return p.locator(f"#umsInhalt [data-id='{bid}']")


def _vom_server(p, s, bid):
    return next(b for b in p.request.get(s.basis + "/api/bewegungen?je_seite=500").json()["bewegungen"] if b["id"] == bid)


def _offen(p, s, erw):
    return p.request.get(s.basis + f"/api/bewegungen/vorschlaege?konto={erw['konto']}").json()


def test_ueberholte_bestaetigung_mit_hinweis(neu):
    """Früher als Auszahlung bestätigt, inzwischen zeigt der Text eine Umbuchung: Vorschlag mit Hinweis in Liste, Dialog und Sammelfenster."""
    oeffnen, erw = neu
    bid, hinweis = erw["vorschlaege"][0], "Du hattest „Auszahlung“ bestätigt; ein Beleg spricht inzwischen dagegen."
    con = db.oeffnen(erw["db"])
    con.execute("UPDATE kontobewegung SET art = 'umbuchung', art_quelle = 'vorschlag', bestaetigt_als = 'auszahlung' WHERE id = ?", (bid,))
    con.commit()
    con.close()
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    expect(_zeile(p, bid)).to_contain_text(hinweis)
    s.foto("einordnen-hinweis")
    _zeile(p, bid).locator(".ums-art").click()
    expect(p.locator("#umsArtHilfe")).to_contain_text(hinweis)
    p.keyboard.press("Escape")
    p.get_by_role("button", name=re.compile("Vorschläge ansehen und bestätigen")).first.click()
    expect(p.locator(f"#formular .ums-vor [data-id='{bid}']")).to_contain_text(hinweis)
    p.keyboard.press("Escape")
    _zeile(p, bid).get_by_role("button", name="Stimmt").click()
    expect(_zeile(p, bid)).not_to_contain_text("Du hattest")
    s.sauber()


def test_art_und_notiz_von_hand_und_wieder_automatisch(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    bid = erw["vorschlaege"][0]
    vorher = _vom_server(p, s, bid)["art"]
    expect(_zeile(p, bid).locator("mark")).to_contain_text("Vermutlich ")            # ein Vorschlag steht im Marker, mit „Stimmt“ und „Ändern“
    expect(_zeile(p, bid).locator(".ums-art")).to_have_text("Ändern")
    _zeile(p, bid).locator(".ums-art").click()
    dlg = p.locator("#formular")
    dlg.locator("[name=art]").select_option("zins")
    dlg.locator("[name=notiz]").fill("Nachfrage bei der Bank")
    dlg.locator("[name=grund]").fill("laut Schreiben")
    dlg.get_by_role("button", name="Kontobewegung speichern").click()
    expect(_zeile(p, bid).locator(".ums-art")).to_contain_text("Zinsen")
    expect(_zeile(p, bid)).to_contain_text("Nachfrage bei der Bank")
    s.aufklappen("#umsMehr")
    p.locator("#umsArt").select_option("zins")                                  # Filter und Summen rechnen mit der neuen Art
    expect(_zeile(p, bid)).to_be_visible()
    _zeile(p, bid).locator(".ums-art").click()
    expect(dlg.locator("#umsVerlauf")).to_contain_text("laut Schreiben")
    dlg.locator("[name=art]").select_option(label="Automatisch bestimmen")
    dlg.get_by_role("button", name="Kontobewegung speichern").click()
    expect(_zeile(p, bid)).to_have_count(0)                                     # passt nicht mehr zum Filter
    s.ruhig()
    b = _vom_server(p, s, bid)
    assert (b["art"], b["art_quelle"], b["notiz"]) == (vorher, "vorschlag", "Nachfrage bei der Bank")
    s.sauber()


def test_speichern_bestaetigt_eine_vermutete_art(neu):
    """Das Fenster nennt die Art vermutet und sagt, dass Speichern sie bestätigt; „Rückgängig“ macht sie samt Notiz wieder zur Vermutung."""
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    bid = erw["vorschlaege"][0]
    _zeile(p, bid).locator(".ums-art").click()
    expect(p.locator("#umsArtHilfe")).to_have_text(re.compile(r"^\S.* ist vermutet\. Mit dem Speichern bestätigst du die Art\.$"))
    p.locator("#formular [name=notiz]").fill("nur eine Notiz")
    p.locator("#formular").get_by_role("button", name="Kontobewegung speichern").click()
    expect(_zeile(p, bid)).to_contain_text("nur eine Notiz")
    assert _vom_server(p, s, bid)["art_quelle"] == "bestaetigt"
    p.locator("#toast").get_by_role("button", name="Rückgängig").click()
    expect(_zeile(p, bid).get_by_role("button", name="Stimmt")).to_be_visible()
    nach = _vom_server(p, s, bid)
    assert nach["art_quelle"] == "vorschlag" and not nach["notiz"]
    s.ruhig()
    _zeile(p, bid).get_by_role("button", name="Stimmt").click()             # einzeln bestätigen, mit Rücknahme
    expect(p.locator("#toast")).to_contain_text("Eine Kontobewegung ist bestätigt.")
    expect(_zeile(p, bid).get_by_role("button", name="Stimmt")).to_have_count(0)
    assert _vom_server(p, s, bid)["art_quelle"] == "bestaetigt"
    p.locator("#toast").get_by_role("button", name="Rückgängig").click()
    expect(_zeile(p, bid).get_by_role("button", name="Stimmt")).to_be_visible()
    assert _vom_server(p, s, bid)["art_quelle"] == "vorschlag"
    s.sauber()


def test_art_einer_gebuchten_zeile_ist_gesperrt(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    _zeile(p, erw["gebucht"]).locator(".ums-art").click()
    dlg = p.locator("#formular")
    expect(dlg.locator("[name=art]")).to_be_disabled()
    expect(dlg).to_contain_text("gehört zu einer Buchung")
    dlg.locator("[name=notiz]").fill("geprüft")
    dlg.get_by_role("button", name="Kontobewegung speichern").click()
    expect(_zeile(p, erw["gebucht"])).to_contain_text("geprüft")
    s.sauber()


def test_vorschlaege_gesammelt_bestaetigen_und_zuruecknehmen(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    n = len(erw["vorschlaege"])
    aus, anders = erw["vorschlaege"][0], erw["vorschlaege"][1]
    oeffner = p.locator("#umsEinordnen").get_by_role("button", name=f"{n} Vorschläge ansehen und bestätigen")
    oeffner.click()
    dlg = p.locator("#formular")
    haupt = dlg.locator("#vorBestaetigen")
    expect(haupt).to_have_text(f"{n} Kontobewegungen bestätigen")                       # vorher steht da, wie viele es betrifft
    s.foto("vorschlaege", ganz=False)
    dlg.locator(f"[data-id='{aus}'] input[type=checkbox]").uncheck()
    expect(haupt).to_have_text(f"{n - 1} Kontobewegungen bestätigen")
    dlg.locator(f"[data-id='{anders}'] select").select_option("sonstiges")
    assert _offen(p, s, erw)["anzahl"] == n                                      # bis zum Klick ist nichts geändert
    haupt.click()
    expect(p.locator("#umsEinordnen").get_by_role("button", name="1 Vorschlag ansehen und bestätigen")).to_be_visible()
    s.ruhig()
    assert [b["id"] for b in _offen(p, s, erw)["bewegungen"]] == [aus]
    b = _vom_server(p, s, anders)
    assert (b["art"], b["art_quelle"]) == ("sonstiges", "hand")
    p.locator("#toast").get_by_role("button", name="Rückgängig").click()         # alles zurück, auch die geänderte Art
    expect(oeffner).to_be_visible()
    s.ruhig()
    assert [b["id"] for b in _offen(p, s, erw)["bewegungen"]] == erw["vorschlaege"]
    # später zurücknehmen: das Fenster nennt die Zahl der bestätigten
    oeffner.click()
    haupt.click()
    knopf = p.locator("#umsEinordnen").get_by_role("button", name=f"{n} Bestätigungen zurücknehmen")
    knopf.click()
    expect(dlg.locator(".rf-gegenstand")).to_contain_text(f"{n} Bestätigungen")
    dlg.get_by_role("button", name="Bestätigungen zurücknehmen").click()
    expect(oeffner).to_be_visible()
    s.sauber()


def test_sammelfenster_abbruch_aendert_nichts_und_laesst_sich_fortsetzen(neu):
    oeffnen, erw = neu
    s = oeffnen()
    anfragen = []
    scheitern = [(422, '{"fehler": {"code": "regel", "text": "Geht gerade nicht."}}'), (503, "")]

    def weg(r):
        if r.request.method == "GET":
            return r.fallback()
        anfragen.append((r.request.method, r.request.url.split("/api/")[1]))
        if scheitern:
            status, text = scheitern.pop(0)
            return r.fulfill(status=status, content_type="application/json", body=text)
        r.fallback()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    p.route("**/api/bewegungen/**", weg)
    n, anders = len(erw["vorschlaege"]), erw["vorschlaege"][1]
    p.locator("#umsEinordnen").get_by_role("button", name=f"{n} Vorschläge ansehen und bestätigen").click()
    dlg = p.locator("#formular")
    dlg.locator(f"[data-id='{anders}'] select").select_option("sonstiges")
    dlg.locator("#vorBestaetigen").click()
    expect(dlg.locator("[role=alert]")).to_contain_text("Es ist nichts gespeichert. Deine Auswahl steht noch hier. Geht gerade nicht.")
    dlg.locator("#vorBestaetigen").click()                                              # Antwort weg: alles oder nichts, offen welches
    expect(dlg.locator("[role=alert]")).to_contain_text("Es ist entweder alles gespeichert oder nichts")
    expect(dlg.locator(f"[data-id='{anders}'] select")).to_have_value("sonstiges")       # die Auswahl steht noch da
    assert [b["id"] for b in _offen(p, s, erw)["bewegungen"]] == erw["vorschlaege"]
    dlg.locator("#vorBestaetigen").click()                                              # fortsetzen: derselbe Knopf
    expect(p.locator("#toast")).to_contain_text(f"{n} Kontobewegungen sind bestätigt")
    s.ruhig()
    assert _offen(p, s, erw)["anzahl"] == 0 and _vom_server(p, s, anders)["art"] == "sonstiges"
    p.locator("#toast").get_by_role("button", name="Rückgängig").click()
    expect(p.locator("#umsEinordnen").get_by_role("button", name=f"{n} Vorschläge ansehen und bestätigen")).to_be_visible()
    assert anfragen == [("POST", "bewegungen/bestaetigen")] * 4                         # je Aktion genau ein Vorgang
    s.sauber(erlaubt=("503", "422"))


def test_regel_mit_trefferzahl_anlegen_und_loeschen(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    n = len(erw["vorschlaege"])
    knopf = p.locator("#umsEinordnen").get_by_role("button", name="Regeln")
    knopf.click()
    dlg = p.locator("#formular")
    expect(dlg).to_contain_text("Noch keine Regel")
    speichern = dlg.get_by_role("button", name="Regel anlegen")
    speichern.click()                                                            # leer: ein Satz am Feld, nichts wird angelegt
    expect(dlg.locator("#fehlt-muster")).to_have_text("Gib mindestens drei Zeichen ein.")
    expect(dlg).to_contain_text("Noch keine Regel")
    dlg.locator("[name=muster]").press_sequentially("SPARPLAN", delay=30)
    dlg.locator("[name=art]").select_option("umbuchung")
    vorschlaege = [_vom_server(p, s, b) for b in erw["vorschlaege"]]
    treffer = sum((b["text"] or "").startswith("Sparplan") for b in vorschlaege)
    expect(dlg.locator("#regelTreffer")).to_contain_text(f"{treffer} Kontobewegungen")
    assert _offen(p, s, erw)["anzahl"] == n                                      # die Vorschau legt nichts an
    speichern.click()
    regel = dlg.locator("#regelListe li")
    expect(regel).to_have_count(1)
    expect(regel).to_contain_text("SPARPLAN")
    expect(regel).to_contain_text(f"{treffer} Kontobewegungen")
    s.foto("regeln", ganz=False)
    dlg.get_by_role("button", name="Abbrechen").click()
    p.locator("#seite nav.reiter a", has_text="Kontobewegungen").click()
    expect(_zeile(p, erw["vorschlaege"][0]).locator(".ums-art")).to_contain_text("Zwischen eigenen Konten")
    p.locator("#seite nav.reiter a", has_text="Konten und Regeln").click()
    knopf.click()
    dlg.get_by_role("button", name=re.compile("Regel .*löschen")).click()
    expect(dlg).to_contain_text("Noch keine Regel")
    p.keyboard.press("Escape")                                                    # auch Esc zeigt danach den neuen Stand
    expect(p.locator("#umsEinordnen").get_by_role("button", name=f"{n} Vorschläge ansehen und bestätigen")).to_be_visible()
    s.sauber()


def test_trefferzahl_gehoert_zur_letzten_eingabe(neu):
    """Eine langsame Antwort auf eine frühere Eingabe überschreibt die spätere nicht."""
    oeffnen, erw = neu
    s = oeffnen()
    p = s.page
    halten = []

    def antwort(route):
        muster = route.request.post_data_json["muster"]
        if muster == "langsam":
            halten.append(route)
        else:
            route.fulfill(json={"treffer": 3, "datenstand": 1})
    p.route("**/api/kontoregeln?vorschau=1", antwort)
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    p.locator("#umsEinordnen").get_by_role("button", name="Regeln").click()
    feld, zahl = p.locator("#formular [name=muster]"), p.locator("#regelTreffer")
    with p.expect_request("**/api/kontoregeln?vorschau=1"):
        feld.fill("langsam")
    feld.fill("schnell")
    expect(zahl).to_contain_text("3 Kontobewegungen")
    halten[0].fulfill(json={"treffer": 99, "datenstand": 1})
    s.ruhig()
    expect(zahl).to_contain_text("3 Kontobewegungen")
    s.sauber()


def test_abgleich_tafel_zahlen_listen_und_links(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    tafel = p.locator("#umsAbgleich")
    tafel.locator("summary").first.click()
    d = p.request.get(s.basis + f"/api/bankkonten/{erw['konto']}/abgleich").json()
    konto = tafel.locator(f"[data-konto='{erw['konto']}']")
    expect(konto).to_contain_text("1 Buchung ohne Zahlung")
    expect(konto).to_contain_text("256,00 €")
    offen = d["anzahl"]["zeilen_ohne_buchung"]
    expect(konto).to_contain_text(f"{offen} Zahlung")
    assert d["anzahl"]["abweichungen"] >= 1
    expect(konto).to_contain_text("0,07 €")
    s.foto("abgleich")
    konto.locator(".ums-ab-zeile a").first.click()                                # Link zur Zeile: die Liste zeigt genau diesen Tag
    b = d["zeilen_ohne_buchung"][0]
    expect(_zeile(p, b["id"])).to_be_visible()
    expect(p.locator("#umsVon")).to_have_value(b["buchungstag"])
    p.go_back()
    konto.locator(".ums-ab-buchung a").first.click()                              # Link zur Buchung: der Kauf oder die Seite des Papiers
    expect(p).to_have_url(re.compile(r"k=\d+|#/papier/ZZ"))
    s.sauber()


def test_mit_der_tastatur(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    bid = erw["vorschlaege"][-1]
    _zeile(p, bid).locator(".ums-art").focus()
    p.keyboard.press("Enter")
    dlg = p.locator("#formular")
    expect(dlg).to_be_visible()
    dlg.locator("[name=art]").focus()
    p.keyboard.type("Zinsen")
    p.keyboard.press("Tab")
    p.keyboard.press("Tab")
    assert p.evaluate("document.activeElement.name") == "grund"
    p.keyboard.press("Enter")
    expect(_zeile(p, bid).locator(".ums-art")).to_contain_text("Zinsen")
    expect(_zeile(p, bid).locator(".ums-art")).to_be_focused()                    # weiter, wo man war
    p.locator("#umsEinordnen button").first.focus()
    p.keyboard.press("Enter")
    expect(dlg.locator("#vorBestaetigen")).to_be_enabled()
    p.keyboard.press("Escape")
    expect(dlg).not_to_be_visible()
    s.sauber()


def test_verbergen_dicht(neu):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    r = p.request.post(s.basis + "/api/kontoregeln", data={"muster": "Quorbach", "art": "einzahlung"}, headers={"Origin": s.basis})
    assert r.ok, r.text()
    r = p.request.put(s.basis + f"/api/bewegungen/{erw['vorschlaege'][0]}", data={"notiz": "Erika Geheim fragen", "art": "zins", "grund": "Erika Geheim sagt"},
                      headers={"Origin": s.basis})
    assert r.ok, r.text()
    p.keyboard.press("v")
    expect(p.locator("#verbergenBtn")).to_have_text("Beträge zeigen")
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")

    def dicht(wo):
        s.ruhig()
        _pruefen(p, wo)
        text = p.evaluate("document.body.textContent + [...document.querySelectorAll('[title],[aria-label]')].map(n => n.title + n.getAttribute('aria-label')).join(' ')")
        for g in GEHEIM:
            assert g not in text, (wo, g)
    dicht("Liste")
    dlg = p.locator("#formular")
    p.locator("#umsEinordnen button").first.click()
    expect(dlg.locator("li[data-id]").first).to_be_visible()
    dicht("Vorschläge")
    p.keyboard.press("Escape")
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    p.locator("#umsEinordnen").get_by_role("button", name="Regeln").click()
    expect(dlg.locator("#regelListe li")).to_contain_text("Text verborgen")
    dicht("Regeln")
    dlg.locator("[name=art]").focus()
    dlg.locator("[name=muster]").evaluate("n => { n.value = 'Quorbach'; }")
    assert dlg.locator("[name=muster]").evaluate("n => getComputedStyle(n).webkitTextSecurity") == "disc"   # Eingabe unlesbar, solange man nicht darin ist
    dlg.locator("[name=muster]").focus()
    assert dlg.locator("[name=muster]").evaluate("n => getComputedStyle(n).webkitTextSecurity") == "none"
    p.keyboard.press("Escape")
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    _zeile(p, erw["vorschlaege"][0]).locator(".ums-art").click()
    expect(dlg.locator("#umsVerlauf li")).to_have_count(1)
    dlg.locator("[name=art]").focus()
    assert dlg.locator("[name=notiz]").evaluate("n => getComputedStyle(n).webkitTextSecurity") == "disc"
    s.ruhig()
    ohne_feld = p.evaluate("(() => { const k = document.body.cloneNode(true); k.querySelectorAll('textarea').forEach(n => n.remove()); return k.textContent; })()")
    assert not any(g in ohne_feld for g in GEHEIM)
    p.keyboard.press("Escape")
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    p.locator("#umsAbgleich summary").first.click()
    expect(p.locator("#umsAbgleich")).to_contain_text("ohne Zahlung")
    dicht("Abgleich")
    s.sauber()


def test_handy(neu):
    oeffnen, erw = neu
    s = oeffnen(390)
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    p.locator("#umsEinordnen button").first.click()
    expect(p.locator("#vorBestaetigen")).to_be_enabled()
    s.foto("vorschlaege")
    s.sauber()
    p.locator("#formular .fuss").get_by_role("button", name="Abbrechen").click()
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    p.locator("#umsAbgleich summary").first.click()
    expect(p.locator("#umsAbgleich")).to_contain_text("ohne Zahlung")
    s.sauber()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    bid = erw["vorschlaege"][0]
    _zeile(p, bid).locator(".ums-art").click()
    expect(p.locator("#formular [name=art]")).to_be_visible()
    s.sauber()


@pytest.mark.parametrize("vorher", ["vorschlag", "bestaetigt", "hand"])
def test_einordnen_rueckgaengig_stellt_art_und_notiz_wieder_her(neu, vorher):
    oeffnen, erw = neu
    s = oeffnen()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    bid = erw["vorschlaege"][0]

    def aendern(art, notiz):
        _zeile(p, bid).locator(".ums-art").click()
        p.locator("#formular [name=art]").select_option(art)
        p.locator("#formular [name=notiz]").fill(notiz)
        p.locator("#formular").get_by_role("button", name="Kontobewegung speichern").click()
        s.ruhig()
    if vorher == "bestaetigt":
        _zeile(p, bid).get_by_role("button", name="Stimmt").click()
        expect(_zeile(p, bid).get_by_role("button", name="Stimmt")).to_have_count(0)
        s.ruhig()
    elif vorher == "hand":
        aendern("steuer", "meine Notiz")
    stand = {k: _vom_server(p, s, bid)[k] for k in ("art", "art_quelle", "notiz")}
    assert stand["art_quelle"] == vorher
    aendern("zins", "etwas anderes")
    assert _vom_server(p, s, bid)["art"] == "zins"
    p.locator("#toast").get_by_role("button", name="Rückgängig").click()
    expect(p.locator("#toast")).to_contain_text("Zurückgenommen")
    s.ruhig()
    assert {k: _vom_server(p, s, bid)[k] for k in stand} == stand
    expect(_zeile(p, bid).locator(".ums-art")).to_be_focused()
    s.sauber()

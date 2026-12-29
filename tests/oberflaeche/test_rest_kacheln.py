"""Benachrichtigungen, KI-Zugang, Mein Konto, Nutzer verwalten, Hilfe und „Mehr“ in Kacheln: was in welcher steht und was frei bleibt.
Die Regeln für alle Seiten prüft test_kacheln.py. Alles erfunden, kein Netz."""
from playwright.sync_api import expect

from tests.oberflaeche.test_kacheln import REGELN
from tests.oberflaeche.test_ki_seite import _anlegen, echt  # noqa: F401
from tests.oberflaeche.test_konto_echt import echter_server  # noqa: F401
from tests.oberflaeche.test_meldungen_seite import lage  # noqa: F401
from tests.oberflaeche.test_meldungen_zusammenhang import WELT, _wege
from tests.oberflaeche.test_neuling_konto import angemeldet  # noqa: F401

NAMEN = "() => [...document.querySelectorAll('#seite .kachel')].map(k => k.getAttribute('aria-labelledby') || k.getAttribute('aria-label'))"


def drin(p, kachel, *stellen):
    """In der Kachel mit diesem Namen (Überschrift oder aria-label) steht jedes davon genau einmal."""
    wo = p.locator(f"#seite .kachel[aria-labelledby='{kachel}'], #seite .kachel[aria-label='{kachel}']")
    for q in stellen:
        expect(wo.locator(q)).to_have_count(1)


def test_benachrichtigungen_und_eine_nachricht(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    app.state.meldungen.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=WELT, parameter={"marke": 100})
    p = s.oeffne("#/einstellungen/benachrichtigungen")
    namen = p.evaluate(NAMEN)
    assert [x for x in namen if x != "h-kurse-tag-an"] == ["h-regeln", "h-wege", "h-pause", "h-ruhe", "h-verlauf", "h-server"], namen
    drin(p, "h-regeln", "li.regel", "#regelNeu")
    drin(p, "h-wege", "li.meldeweg", "#wegNeu")
    drin(p, "h-pause", "input[name=aus]")
    drin(p, "h-ruhe", "form.ruhe")
    drin(p, "h-server", ".meld-server summary, details summary")
    assert p.evaluate(REGELN) == []
    s.sauber()


def test_ki_zugang(echt):  # noqa: F811
    seite, app, _ = echt
    s = seite(1440)
    p = s.oeffne("#/einstellungen/mcp")
    assert p.evaluate(NAMEN) == ["h-ki", "h-ki-schl", "h-ki-prog", "h-ki-geheim", "h-ki-verl"]
    drin(p, "h-ki", "#kiErlaubt")
    drin(p, "h-ki-prog", "#kiProgramme")
    p.locator("#kiErlaubt").click()
    expect(p.locator("#kiAnlegen")).to_be_enabled()
    _anlegen(p)
    assert p.evaluate(NAMEN)[0] == "h-ki-neu"                                        # der neue Schlüssel steht oben, in eigener Kachel
    drin(p, "h-ki-neu", "#kiKlartext", "#kiBefehl")
    drin(p, "h-ki-schl", "#kiSchluessel", "#kiAnlegen")
    assert p.evaluate(REGELN) == []
    s.sauber()


def test_mein_konto_und_nutzer_verwalten(angemeldet):  # noqa: F811
    s = angemeldet("Erika")
    p = s.oeffne("#/konto")
    assert p.evaluate(NAMEN) == ["h-anmeldung", "h-geraete", "h-verlauf", "Nutzer verwalten"]
    drin(p, "h-anmeldung", ".mk-angaben")
    drin(p, "h-geraete", "table.geraete")
    drin(p, "Nutzer verwalten", "a[href='#/konten']")
    assert p.evaluate(REGELN) == []
    s.page.route("**/api/konten", lambda r: r.fulfill(json={**r.fetch().json(), "proxy_fehlt": True}))
    p = s.oeffne("#/konten")
    assert p.evaluate(NAMEN) == ["h-nutzerliste", "h-lokal"]
    drin(p, "h-nutzerliste", "table.t")
    drin(p, "h-lokal", "input[name=lokal]")
    hinweis = p.locator("#seite .hinweis.proxy-fehlt")                              # der Hinweis für Verwalter steht frei, weiß auf dem Grund
    expect(hinweis).to_be_visible()
    assert p.locator(".kachel .proxy-fehlt").count() == 0
    assert hinweis.evaluate("n => getComputedStyle(n).backgroundColor") == "rgb(255, 255, 255)"
    assert p.evaluate(REGELN) == []
    s.sauber()


def test_hilfe_je_thema_eine_kachel(seite):
    s = seite(1440)
    p = s.oeffne("#/hilfe")
    assert p.evaluate(NAMEN) == [f"h-hilfe-{k}" for k in ("wasTitel", "schritteTitel", "rechnungTitel", "wo", "woerterTitel", "fragenTitel", "tastenTitel", "quelleTitel")]
    assert p.evaluate(REGELN) == []
    s.sauber()


def test_mehr_am_handy_wege_und_stand(seite):
    s = seite(390)
    p = s.oeffne("#/mehr")
    assert p.evaluate(NAMEN) == ["Mehr", "h-stand-m"]
    drin(p, "Mehr", "#mehrKonto", "a[href='#/konto']", "a[href='#/hilfe']")
    drin(p, "h-stand-m", ".es-stand")
    assert p.locator(".k-knopf").count() == 0                                        # hier klappt nichts zu
    assert p.evaluate(REGELN) == []
    s.sauber()

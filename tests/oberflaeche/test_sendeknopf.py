"""Knöpfe, die ohne Fenster sofort etwas senden (docs/gestaltung.md, Abschnitt 6): gesperrt, solange die Antwort aussteht, ohne den Fokus
zu verlieren; der Fehler steht am Knopf, der Erfolg unten. Geprüft an den echten Knöpfen gegen den echten Server."""
import json
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite, unterwegs
from tests.oberflaeche.test_ablaeufe import LOTWISE_CSV, datei
from tests.oberflaeche.test_umsaetze import _server


def _einlesen(s, p):
    p.set_input_files("#importDatei", files=[datei("lotwise.csv", LOTWISE_CSV, "text/csv")])
    return p.locator("#importVorschau .knopf.haupt")


def _erledigte_frage(s):
    offen = s.ersatz.echt("/api/pruefliste")["pruefpunkte"]
    p = next(p for p in offen if "ignorieren" in p["antworten"])
    s.ersatz.echt(f"/api/pruefliste/{p['id']}", {"antwort": "ignorieren", "werte": {}, "grund": "Probe"})


def _ausgeblendet(s):
    k = next(k for k in s.ersatz.echt("/api/bankkonten")["bankkonten"] if k["umfang"] == "alle")
    s.ersatz.echt(f"/api/bankkonten/{k['id']}", {"umfang": "aus", "auszuege_loeschen": False}, "PUT")


def _server_tafel(s, p):
    s.aufklappen(".meld-server details")
    return p.locator(".meld-server").get_by_role("button", name=re.compile("Speichern|Wird"))


# Name → (Adresse, vorher am Server, Knopf, Methode, Adresse der Anfrage, Wort beim Warten, Meldung)
FAELLE = {
    "einlesen": ("#/einstellungen/daten", None, _einlesen, "POST", r"/api/import$", "Wird eingelesen", "Buchung"),
    "ruhezeit": ("#/meldungen", None, lambda s, p: p.locator("form.ruhe button[type=submit]"), "PUT", r"/api/meldungen/einstellungen$", "Wird gespeichert", "Gespeichert"),
    "server": ("#/meldungen", None, _server_tafel, "PUT", r"/api/meldungen/server$", "Wird gespeichert", "Gespeichert"),
    "zuruecknehmen": ("#/kaeufe?k=9", None, lambda s, p: p.locator("#kaufAuszug button", has_text=re.compile("Buchung zurücknehmen|Wird")), "DELETE", r"/api/buchungen/\d+$", "Wird zurückgenommen", "zurückgenommen"),
    "bankkonto": ("#/umsaetze?uf=a%3Dkonten", _ausgeblendet, lambda s, p: p.locator("#bankkontenTab button", has_text=re.compile("einblenden|eingeblendet")), "PUT", r"/api/bankkonten/[^/?]+$", "Wird eingeblendet", "eingeblendet|Kontobewegung"),
    "frage": ("#/belege?t=erledigt", _erledigte_frage, lambda s, p: p.locator(".erledigt-l button", has_text=re.compile("Wieder öffnen|Wird")).first, "POST", r"/api/pruefliste/wieder_oeffnen$", "Wird geöffnet", "wieder geöffnet"),
}


@pytest.fixture
def neu(browser, tmp_path):
    env, _ = _server(tmp_path)
    offen = []
    with ms.laufender_server(env) as basis:
        def oeffnen(breite=1440):
            offen.append(Seite(browser, basis, breite))
            return offen[-1]
        yield oeffnen
        for s in offen:
            s.schliessen()


class Halt:
    """Hält die eine schreibende Anfrage an, bis der Test sie beantwortet."""
    def __init__(self, p, methode, muster):
        self.p, self.liste = p, []
        p.route(re.compile(".*" + muster), lambda r: self.liste.append(r) if r.request.method == methode else r.fallback())

    def scheitern(self):
        unterwegs(self.p, self.liste)
        self.liste.pop().fulfill(status=409, content_type="application/json", body=json.dumps({"fehler": {"code": "konflikt", "grund": "probe", "text": "Das ging nicht."}}))

    def gelingen(self):
        unterwegs(self.p, self.liste)
        self.liste.pop().fallback()


def zweimal(p, k, tastatur):
    if tastatur:
        k.focus()
        p.keyboard.press("Enter")
        p.keyboard.press("Enter")
        p.keyboard.press("Space")
    else:
        k.dblclick()


@pytest.mark.parametrize("fall", list(FAELLE))
@pytest.mark.parametrize("tastatur", [True, False], ids=["tastatur", "maus"])
@pytest.mark.parametrize("breite", [1440, 390])
def test_sendet_einmal_und_behaelt_den_fokus(neu, fall, tastatur, breite):
    adresse, vorher, knopf, methode, anfrage, wort, meldung = FAELLE[fall]
    s = neu(breite)
    if vorher:
        vorher(s)
    p = s.oeffne(adresse)
    k = knopf(s, p)
    k.wait_for()
    text = k.inner_text()
    halt = Halt(p, methode, anfrage)

    zweimal(p, k, tastatur)
    expect(k).to_have_attribute("aria-disabled", "true")
    expect(k).to_contain_text(wort)
    expect(k).to_be_focused()
    unterwegs(p, halt.liste)
    p.wait_for_timeout(200)
    assert len(halt.liste) == 1, "doppelt gesendet"
    halt.scheitern()
    band = p.locator("#seite .am-knopf[role=alert]")
    expect(band).to_have_count(1)
    expect(band).to_contain_text("Das ging nicht.")
    expect(p.locator("#toast")).to_be_hidden()
    expect(k).to_have_text(text)
    expect(k).to_be_focused()
    assert k.get_attribute("aria-disabled") is None
    a, b = k.bounding_box(), band.bounding_box()
    unten = k.evaluate("k => Math.max(...[...(k.closest('td,th,li,dd') || k.parentElement).querySelectorAll('button')].filter(b => b.checkVisibility()).map(b => b.getBoundingClientRect().bottom))")   # stehen neben ihm noch Knöpfe, auch in zweiter Reihe
    assert a["y"] + a["height"] <= b["y"] and b["y"] - max(unten, a["y"] + a["height"]) < 60, "der Fehler steht nicht beim Knopf"

    zweimal(p, k, tastatur)
    unterwegs(p, halt.liste)
    p.wait_for_timeout(200)
    assert len(halt.liste) == 1
    expect(band).to_have_count(0)
    halt.gelingen()
    expect(p.locator("#toast")).to_contain_text(re.compile(meldung))
    s.ruhig()
    p.wait_for_function("() => document.activeElement && document.activeElement !== document.body")
    assert halt.liste == []
    if fall in ("ruhezeit", "server"):                                             # der Knopf bleibt stehen, also auch der Fokus
        expect(k).to_be_focused()
        expect(k).to_have_text(text)
    assert not [f for f in s.fehler if "409" not in f], s.fehler


def test_menue_sendet_einmal(neu):
    """Auch eine Handlung im Menü „Verwalten“ sendet einmal; solange heißt der Knopf wie die Tat, und der Fehler steht bei ihm."""
    s = neu()
    p = s.oeffne("#/konten")
    halt = Halt(p, "PUT", r"/api/konten/2$")
    mehr = p.locator("[data-k=menue-konto-2]")
    mehr.click()
    p.get_by_role("button", name="Zum Verwalter machen").click()
    expect(mehr).to_have_attribute("aria-disabled", "true")
    expect(mehr).to_contain_text("Wird gespeichert")
    mehr.click(force=True)
    expect(p.locator("#menue-konto-2")).to_be_hidden()
    halt.scheitern()
    expect(p.locator("#seite .am-knopf")).to_contain_text("Das ging nicht.")
    expect(mehr).to_be_focused()
    expect(mehr).to_have_text("Verwalten")
    mehr.click()
    p.get_by_role("button", name="Zum Verwalter machen").click()
    halt.gelingen()
    expect(p.locator("#toast")).to_contain_text("Rolle geändert")
    expect(p.locator("[data-k=menue-konto-2]")).to_be_focused()


def test_sperre_bei_nur_lesen_bleibt(neu):
    """Fällt die Verbindung aus, während gesendet wird, bleibt der Knopf danach gesperrt, bis sie wieder da ist."""
    s = neu()
    p = s.oeffne("#/meldungen")
    k = p.locator("form.ruhe button[type=submit]")
    halt = Halt(p, "PUT", r"/api/meldungen/einstellungen$")
    k.click()
    expect(k).to_contain_text("Wird gespeichert")
    p.evaluate("async () => (await import('/js/ui/sperre.js')).sperren(true)")
    halt.scheitern()
    expect(k).to_have_text("Speichern")
    expect(k).to_have_attribute("aria-disabled", "true")
    p.evaluate("async () => (await import('/js/ui/sperre.js')).sperren(false)")
    assert k.get_attribute("aria-disabled") is None

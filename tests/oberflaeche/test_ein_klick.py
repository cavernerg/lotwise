"""Was sich ganz zurücknehmen lässt, fragt nicht nach (docs/gestaltung.md 6): ein Klick, eine Meldung mit „Rückgängig“, und „Rückgängig“
stellt den Stand davor her. Im Verlauf steht ein fester, verständlicher Grund. Dazu „Alle … weglassen“ in test_weglassen_weiter.py und
die Regel auf der Seite „Konten“ in test_einordnen.py. Nur erfundene Daten."""
import json
import re

from playwright.sync_api import expect

from tests.oberflaeche.conftest import unterwegs
from tests.oberflaeche.fenster import KONTEN, lage
from tests.oberflaeche.test_meldungen_seite import _menue


def _ohne_fenster(p, meldung):
    """Die Tat ist geschehen, ohne dass sich ein Fenster geöffnet hat; zurück: der Knopf „Rückgängig“."""
    toast = p.locator("#toast", has_text=meldung)
    toast.wait_for()
    expect(p.locator("dialog[open]")).to_have_count(0)
    return toast.get_by_role("button", name="Rückgängig")


def _korrekturen(s, buchung):
    return s.ersatz.echt(f"/api/korrekturen?buchung={buchung}")["korrekturen"]


def test_buchung_zuruecknehmen(seite):
    s = seite()
    vorher = {b["id"]: b["aktiv"] for b in s.ersatz.echt("/api/buchungen")["buchungen"]}
    p = s.oeffne("#/kaeufe?k=9")
    buchung = p.evaluate("import('/js/daten.js').then(m => m.D.tranchen.find(t => t.id === 9).buchung_id)")
    p.locator("#kaufAuszug").get_by_role("button", name="Buchung zurücknehmen").click()
    zurueck = _ohne_fenster(p, "Buchung zurückgenommen.")
    s.ruhig()
    expect(p.locator("#kaufAuszug")).to_have_count(0)
    assert _korrekturen(s, buchung)[-1]["grund"] == "von Hand zurückgenommen"
    zurueck.click()
    p.locator("#toast", has_text="Zurückgenommen.").wait_for()
    s.ruhig()
    assert {b["id"]: b["aktiv"] for b in s.ersatz.echt("/api/buchungen")["buchungen"]} == vorher
    s.sauber()


def test_es_gibt_keinen_beleg(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?k=9")
    a = p.locator("#kaufAuszug")
    a.get_by_role("button", name="Es gibt keinen Beleg").click()
    zurueck = _ohne_fenster(p, "Vermerkt: Es gibt keinen Beleg.")
    expect(a).to_contain_text("Du hast vermerkt, dass kein Beleg kommt.")
    buchung = p.evaluate("import('/js/daten.js').then(m => m.D.tranchen.find(t => t.id === 9).buchung_id)")
    assert _korrekturen(s, buchung)[-1]["grund"] == "von Hand vermerkt: Es gibt keinen Beleg"
    zurueck.click()
    expect(a.locator("mark .wort")).to_have_text("Beleg fehlt")
    s.sauber()


def test_kurs_von_hand_loeschen(seite):
    s = seite()
    isin = "ZZ00KRAN0005"
    s.ersatz.echt("/api/kurse", {"kurs": {"isin": isin, "datum": "2026-12-14", "kurs": 13, "waehrung": "EUR"}, "grund": "Kurs der Bank"})

    def kurse():
        return [(k["datum"], k["kurs"], k["waehrung"]) for k in s.ersatz.echt(f"/api/kurse?isin={isin}")["kurse"] if k["quelle"] == "hand"]
    vorher = kurse()
    p = s.oeffne(f"#/papier/{isin}")
    p.locator("#seite button", has_text="Kurs eintragen").click()
    p.locator("#formular li", has_text="14.12.2026").get_by_role("button").click()
    zurueck = _ohne_fenster(p, "Kurs von Hand gelöscht.")
    s.ruhig()
    assert kurse() == []
    zurueck.click()
    p.locator("#toast", has_text="Zurückgenommen.").wait_for()
    s.ruhig()
    assert kurse() == vorher
    s.sauber()


def test_bankkonto_wieder_einblenden(browser, tmp_path):
    with lage("bank", browser, tmp_path) as s:
        p = s.oeffne(KONTEN)
        zeile = p.locator("#bankkontenTab tbody tr", has_text="…05")
        zeile.get_by_role("button", name="Ausblenden").click()
        p.locator("#formular button[type=submit]").click()
        expect(zeile).to_contain_text("ausgeblendet")
        s.ruhig()
        zeile.get_by_role("button", name="Wieder einblenden").click()
        zurueck = _ohne_fenster(p, "Wieder eingeblendet")
        expect(zeile).not_to_contain_text("ausgeblendet")
        zurueck.click()
        expect(zeile).to_contain_text("ausgeblendet")
        s.sauber()


def test_benachrichtigungsregel_loeschen(browser, tmp_path):
    with lage("meldungen", browser, tmp_path) as s:
        def regeln():
            return s.ersatz.echt("/api/meldungen")["regeln"]
        vorher = regeln()
        p = s.oeffne("#/meldungen")
        _menue(p.locator("li.regel").first, "Löschen")
        zurueck = _ohne_fenster(p, "Benachrichtigung gelöscht.")
        expect(p.locator("li.regel")).to_have_count(0)
        zurueck.click()
        expect(p.locator("li.regel")).to_have_count(1)
        assert regeln() == vorher
        s.sauber()


def _lena(s):
    return s.oeffne("#/konten").locator("tbody tr", has_text="lena")


def test_nutzer_entsperren(seite):
    s = seite()
    s.ersatz.konten[1]["gesperrt"] = True
    zeile = _lena(s)
    _menue(zeile, "Entsperren")
    zurueck = _ohne_fenster(s.page, "Nutzer entsperrt.")
    expect(zeile).not_to_contain_text("gesperrt")
    zurueck.click()
    expect(zeile).to_contain_text("gesperrt")
    s.sauber()


def test_rolle_aendern(seite):
    s = seite()
    zeile = _lena(s)
    _menue(zeile, "Zum Verwalter machen")
    zurueck = _ohne_fenster(s.page, "Rolle geändert.")
    expect(zeile.locator("td.nb").first).to_have_text("Verwalter")
    zurueck.click()
    expect(zeile.locator("td.nb").first).to_have_text("Nutzer")
    assert [json.loads(a[2]) for a in s.ersatz.anfragen if a[0] == "PUT"] == [{"verwalter": True}, {"verwalter": False}]
    s.sauber()


def test_anmeldung_mit_passwort_umschalten(seite):
    s = seite()
    s.ersatz.konto["sso"] = True                                  # ohne Verwalter mit SSO ist der Schalter gesperrt
    p = s.oeffne("#/konten")
    schalter = p.get_by_label("Anmeldung mit Passwort erlauben")
    schalter.uncheck()
    zurueck = _ohne_fenster(p, "Anmeldung mit Passwort ist aus.")
    zurueck.click()
    expect(schalter).to_be_checked()
    assert [json.loads(a[2]) for a in s.ersatz.anfragen if a[0] == "PUT"] == [{"lokal_aus": True}, {"lokal_aus": False}]
    s.sauber()


def test_ein_fehler_steht_beim_knopf(seite):
    """Ohne Fenster steht der Grund dort, wo geklickt wurde; ein zweiter Klick während der Anfrage sendet nicht noch einmal."""
    s = seite()
    p = s.oeffne("#/kaeufe?k=9")
    wartend = []
    p.route(re.compile(r".*/api/buchungen/\d+$"), lambda r: wartend.append(r) if r.request.method == "DELETE" else r.fallback())
    knopf = p.locator("#kaufAuszug button", has_text=re.compile("Buchung zurücknehmen|Wird zurückgenommen"))
    knopf.click()
    knopf.click(force=True)
    unterwegs(p, wartend)
    p.wait_for_timeout(100)                                                    # käme eine zweite, wäre sie jetzt da
    assert len(wartend) == 1
    wartend[0].fulfill(status=500, content_type="application/json", body='{"fehler": {"code": "intern", "text": "Interner Fehler."}}')
    expect(p.locator("#kaufAuszug .fehlerband.am-knopf")).to_contain_text("Interner Fehler.")
    s.sauber(erlaubt=("500",))

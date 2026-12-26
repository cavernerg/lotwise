"""Was Lotwise von selbst aus dem Kontoauszug bucht, ist an der Buchung, nach dem Hochladen und in den Meldungen zu erkennen und lässt sich
zurücknehmen; eine Zeile, deren Beleg schon hochgeladen ist, wartet und zeigt zur Frage dieses Belegs. Erfundene Belege, echte Antworten des Servers."""
import re
import sqlite3
import time

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise.einlesen import konto
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_zwei_depots_echt import _gebucht, _laden

pytestmark = pytest.mark.frist(600)
LIND = "ZZ00LIND0009"
SPITZE = ("15.07.2026", "14.07.2026", "+ 4,30", ["KAPITALTRANSAKTIONEN          STK/NOM:         0,2500", "LINDENHOF IMMOBILIEN AG SPITZE",
                                                 "WKNZZLINDISIN:ZZ00LIND0009             BELEGNR.", "00000000000      IHRE REF: DEP 999/999999902"])
FREMD = ("ZZ00FREM0014", "ZZFREM", "FREMDLAND WERKE AG BZR")          # ein Bezugsrecht legt Lotwise nie selbst an: Der Beleg wartet auf eine Antwort
FREMDZEILE = ("07.01.2026", "07.01.2026", "- 159,90", ["WERTPAPIER-KAUF            FIL/DEPOT-NR:", "999/9999999 02          STK/NOM:          10",
                                                       "FREMDLAND WERKE AG BZR", "WKNZZFREMISIN:ZZ00FREM0014             BELEGNR.", "7100000003"])


@pytest.fixture(params=[1440, 390])
def s(browser, tmp_path, request):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    Z.einrichten(env)
    with ms.laufender_server(env) as basis:
        x = Seite(browser, basis, request.param)
        x.env = env
        try:
            yield x
        finally:
            x.schliessen()


def _ohne_rollen(s):
    assert s.page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_vom_hochladen_zur_buchung_und_zurueck_zur_frage(s):
    _laden(s, Z.kauf_lindenhof(), Z.auszug_juli(SPITZE))
    p = s.page
    zeile = p.locator("#vonSelbst")
    expect(zeile).to_have_text("Von selbst: 1 Buchung aus Kontoauszügen. Ansehen")
    s.foto("selbst-hochladen", ganz=False)
    assert [d for d, _ in _gebucht(s, "dividende", LIND) if d == "zweit"] == ["zweit"]
    zeile.get_by_role("link", name="Ansehen").click()
    s.ruhig()
    eintraege = p.locator("li[data-frage]")
    expect(eintraege).to_have_count(1)
    expect(eintraege.locator(".sub")).to_contain_text("von selbst")
    expect(eintraege.locator("b")).to_have_text("Barausgleich gebucht, 4,30 €")
    expect(eintraege).to_be_in_viewport()                       # darüber steht noch das Ergebnis des Hochladens
    _ohne_rollen(s)
    s.foto("selbst-erledigt", ganz=False)
    if s.breite < 500:
        p.set_viewport_size({"width": 320, "height": 700})
        _ohne_rollen(s)
        p.set_viewport_size({"width": 390, "height": 844})
    else:
        p.locator("#verbergenBtn").click()
        expect(eintraege.locator("b")).to_have_text("Barausgleich gebucht")
        p.locator("#verbergenBtn").click()
        expect(eintraege.locator("b")).to_have_text("Barausgleich gebucht, 4,30 €")
    frage = eintraege.get_attribute("data-frage")

    s.oeffne("#/ertraege")
    weg = p.locator("a.selbst-weg").first
    expect(weg).to_be_attached()
    if s.breite > 500:
        weg.scroll_into_view_if_needed()
        weg.hover()
        expect(p.locator("body")).to_contain_text("Lotwise hat das aus dem Kontoauszug gebucht")
    _ohne_rollen(s)
    s.foto("selbst-dividenden", ganz=False)
    s.oeffne(f"#/papier/{LIND}?dp=alle")
    weg = p.locator("a.selbst-weg:visible").first
    weg.scroll_into_view_if_needed()
    expect(weg).to_have_text("von selbst gebucht")
    _ohne_rollen(s)
    s.foto("selbst-papier", ganz=False)
    weg.click()
    s.ruhig()
    s.foto("selbst-zurueck-zur-frage", ganz=False)
    ziel = p.locator(f"li[data-frage='{frage}']")
    expect(ziel).to_be_focused()
    ziel.get_by_role("button", name="Zurücknehmen").click()
    p.locator("#toast", has_text="Zurückgenommen. Die Frage steht wieder unter „Belege“.").wait_for()
    s.ruhig()
    assert [d for d, _ in _gebucht(s, "dividende", LIND) if d == "zweit"] == []
    offen = [x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if str(x["id"]) == frage]
    assert [x["status"] for x in offen] == ["offen"]
    s.sauber()


def test_ohne_von_selbst_gebuchtes_steht_nichts_da(s):
    _laden(s, Z.kauf_lindenhof())
    expect(s.page.locator("#vonSelbst")).to_have_count(0)
    s.oeffne("#/belege?t=erledigt&pa=selbst")
    expect(s.page.locator("#seite")).to_contain_text("Gerade gilt nichts, was Lotwise von selbst getan hat.")
    s.sauber()


def _aufklappen(p):
    """Ein Wechsel von hell und dunkel zeichnet die Seite neu; die Gruppe ist danach wieder zu."""
    p.wait_for_function("() => !document.querySelector('[aria-busy=true]')")
    if p.locator(".fr-wartend").get_attribute("open") is None:
        p.locator(".fr-wartend > summary").click()
    p.locator(".fr-zuerst").evaluate("e => e.scrollIntoView({ block: 'center' })")


def test_zeile_wartet_auf_den_hochgeladenen_beleg(s):
    _laden(s, Z.kauf(FREMD, "10", "15,00", "150,00", "159,90", "07.01.2026", "7100000003 / 000003"),
           Z.auszug([FREMDZEILE], "01.01.2026", "31.01.2026", "31. Januar 2026", "1"))
    con = sqlite3.connect(ms.datenbank(s.env))
    con.execute("UPDATE dokument SET eingang = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-20 days')")       # die Frist für den Beleg ist um
    con.execute("DELETE FROM einstellung WHERE schluessel = ?", (konto.STAND,))                               # so prüft der nächste Lauf wie an einem neuen Tag
    con.commit()
    con.close()
    _laden(s, Z.kauf_lindenhof())                                                                             # stößt den Nachlauf an
    ende = time.monotonic() + 60
    while s.ersatz.echt("/api/status")["belege"]["wartend"] and time.monotonic() < ende:
        time.sleep(0.2)
    offen = s.ersatz.echt("/api/pruefliste")["pruefpunkte"]
    (w,) = [x for x in offen if x["unterart"] == "beleg_wartet"]
    assert w["wartet"] and not [x for x in offen if x["art"] == "beleg_fehlt" and not x["wartet"]]
    p = s.oeffne("#/belege?t=pruefen")
    wartend = p.locator(".fr-wartend")
    expect(wartend.locator("summary")).to_have_text("Wartet auf eine Antwort von dir (1)")
    wartend.locator("summary").click()
    expect(wartend).to_contain_text("sobald du die Frage zu ihrem Beleg beantwortet hast")
    expect(wartend).not_to_contain_text("Du musst nichts tun")
    zuerst = wartend.get_by_role("link", name="Zuerst diese Frage beantworten")
    expect(zuerst).to_have_attribute("href", re.compile(rf"p={w['wartet_beleg']['frage_id']}\b"))
    _ohne_rollen(s)
    breite, hoehe = s.breite, p.viewport_size["height"]
    for schema in ("light", "dark"):                       # hell und dunkel, am Handy auch ganz schmal
        p.emulate_media(color_scheme=schema)
        s.schema = schema
        for b in (breite, 320) if breite == 390 else (breite,):
            p.set_viewport_size({"width": b, "height": hoehe})
            s.breite = b
            _aufklappen(p)
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
            s.foto("wartet-gruppe", ganz=False)
    p.emulate_media(color_scheme="light")
    p.set_viewport_size({"width": breite, "height": hoehe})
    s.schema, s.breite = "light", breite
    p.reload()
    s.ruhig()
    _aufklappen(p)
    zuerst.focus()
    p.keyboard.press("Enter")                              # mit der Tastatur zur Frage, die zuerst dran ist
    expect(p.locator("#h-frage")).to_have_text("Welches Papier ist das?")
    p = s.oeffne(f"#/belege?t=pruefen&p={w['id']}")
    fall = p.locator("#pfall")
    expect(fall).to_contain_text("Wartet auf den Beleg, den du hochgeladen hast")
    _ohne_rollen(s)
    s.foto("wartet-auf-beleg", ganz=False)
    weg = fall.get_by_role("link", name="Frage zum wartenden Beleg öffnen")
    expect(weg).to_have_attribute("href", re.compile(rf"p={w['wartet_beleg']['frage_id']}\b"))
    weg.click()
    s.ruhig()
    expect(p.locator("#pfall")).to_contain_text("FREMDLAND", ignore_case=True)
    s.sauber()


def test_meldung_fuehrt_zur_liste(s):
    meldung = {"id": 1, "zeit": "2026-12-20T09:00:00Z", "art": "von_selbst", "gruppe": "daten", "regel_id": None, "regel": None, "zustand": "wartet", "gelesen": False,
               "titel": "Von selbst erledigt", "text": "Von selbst: 3 Buchungen aus Kontoauszügen.", "verspaetet": False, "wege": [],
               "ziel": {"art": "von_selbst", "id": None}}
    s.page.route(re.compile(r".*/api/meldungen/verlauf\?.*"), lambda r: r.fulfill(json={"meldungen": [meldung], "seiten": 1, "seite": 1, "anzahl": 1}))
    s.oeffne("#/meldungen")
    weg = s.page.get_by_role("link", name="Ansehen, was von selbst geschah")
    weg.scroll_into_view_if_needed()
    s.foto("selbst-meldung", ganz=False)
    weg.click()
    s.ruhig()
    expect(s.page.locator("#seite")).to_contain_text("Gerade gilt nichts, was Lotwise von selbst getan hat.")
    s.sauber()

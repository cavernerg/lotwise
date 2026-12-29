"""Seite eines Papiers in Kacheln: was in welcher steht, was frei bleibt, und am Handy die Kernzeilen, das Gelbe und die Sprünge zum Kauf.
Die Regeln für alle Seiten prüft test_kacheln.py. Nur Musterdaten."""
import json
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import groesse
from tests.oberflaeche.test_handy_links import ZU_KLEIN

NORD, LIND, KRAN, WELT = "ZZ00NORD0002", "ZZ00LIND0009", "ZZ00KRAN0005", "ZZ00WELT0001"
KACHELN = "() => [...document.querySelectorAll('#seite .kachel')].map(k => k.getAttribute('aria-labelledby') || k.id)"


def offen(p):
    """Je zuklappbare Kachel: ist sie offen?"""
    return dict(p.locator(".k-knopf").evaluate_all("l => l.map(k => [k.closest('h2').id, k.getAttribute('aria-expanded') === 'true'])"))


def kern(p, h):
    return p.locator(f".k-klappt:has(#{h}) .k-kern")


def gelb(p, h):
    return p.locator(f".k-klappt:has(#{h}) .k-gelb")


def geaendert(s, aendern):
    """GET /api/depot mit einer Änderung."""
    def route(r):
        j = json.loads(r.fetch().text())
        aendern(j)
        r.fulfill(status=200, headers={"Content-Type": "application/json", "ETag": '"x"'}, body=json.dumps(j))
    s.page.route(re.compile(r".*/api/depot$"), route)


def alter_kurs(j):
    j["kursstand"][KRAN].update(datum="2026-12-01", veraltet=True)


def test_was_in_welcher_kachel_steht(seite):
    s = seite(1440)
    p = s.oeffne(f"#/papier/{NORD}")
    assert p.evaluate(KACHELN) == ["h-stand", "h-kurs", "h-pk", "h-pv", "h-pe"]
    drin = {"h-stand": ["#standHeute .re", "#standHeute .pa-notiz", "#rechenweise"], "h-kurs": ["#cKurs svg", ".pa-legende", ".k-kopf .knopf"], "h-pk": ["table.pa-kaeufe"], "h-pv": ["table.t"], "h-pe": ["table.t", "#alleErtraege"]}
    for h, stellen in drin.items():
        for q in stellen:
            expect(p.locator(f"section.kachel[aria-labelledby={h}] {q}")).to_have_count(1)
    assert p.locator(".k-knopf, .k-kern, .k-gelb").count() == 0                     # am Rechner klappt nichts
    for frei in ("#seite > .zurueck", "#seite > .seitenkopf", "#seite > .seitenkopf #meldenBei"):
        expect(p.locator(frei)).to_have_count(1)
    s.oeffne(f"#/papier/{LIND}")
    expect(p.locator("#seite > #ohneKaufpreis")).to_be_visible()
    geaendert(s, alter_kurs)
    s.oeffne(f"#/papier/{KRAN}")
    p.reload()
    expect(p.locator("#seite > #kursAlt")).to_contain_text("Kurs vom")
    s.sauber()


def test_kauf_klappt_in_seiner_kachel_auf(seite):
    s = seite(1440)
    p = s.oeffne(f"#/papier/{NORD}")
    p.locator(".pa-kauf").first.click()
    expect(p.locator("section.kachel[aria-labelledby=h-pk] tr#kaufAuszug .re")).to_be_visible()
    assert p.evaluate(KACHELN) == ["h-stand", "h-kurs", "h-pk", "h-pv", "h-pe"]
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_kauf_ausserhalb_des_zeitraums_hat_eine_eigene_kachel(seite, breite):
    s = seite(breite)
    nr = next(t["id"] for t in s.ersatz.echt("/api/depot")["tranchen"] if t["isin"] == WELT and t["datum"] == "2018-11-20")
    p = s.oeffne(f"#/papier/{WELT}?zr=j2017&k={nr}")
    ids = p.evaluate(KACHELN)
    assert ids.index("h-frei") == ids.index("h-pk") - 1, ids                    # über der Tabelle, nicht in ihrer Kachel
    frei = p.get_by_role("region", name="Kauf vom 20.11.2018")
    expect(frei).to_be_focused()
    expect(frei.get_by_role("heading", level=2)).to_have_text("Kauf vom 20.11.2018")
    expect(frei.locator(".k-knopf")).to_have_count(0)
    frei.get_by_role("button", name="Schließen").click()
    expect(p.locator("#kaufAuszug")).to_have_count(0)
    s.sauber()


def test_kernzeilen_am_handy(seite):
    s = seite(390)
    p = s.oeffne(f"#/papier/{NORD}")
    assert offen(p) == {"h-kurs": False, "h-pk": True, "h-pv": False, "h-pe": False}
    expect(p.locator("#h-stand")).to_have_text("Stand heute")
    expect(p.locator("#h-stand button")).to_have_count(0)                           # die wichtigste Kachel hat keinen Pfeil
    expect(kern(p, "h-kurs")).to_have_text(re.compile(r"^15,50\s€ am 15\.12\.2026$"))
    expect(kern(p, "h-pk")).to_have_text("zuletzt am 03.10.2022")
    expect(kern(p, "h-pv")).to_have_text(re.compile(r"^1\.429,80\s€ ausgezahlt"))
    expect(kern(p, "h-pe")).to_have_text(re.compile(r"^1\.192,20\s€ ausgezahlt"))         # ohne die 88 €, die als Papiere kamen: wie auf „Dividenden & Zinsen“
    for h in ("h-pv", "h-pe"):                                                      # die Erklärung hängt am Wort
        expect(kern(p, h).locator(".wort")).to_have_text("ausgezahlt")
    assert p.evaluate(ZU_KLEIN) == []
    assert p.locator("#cKurs").text_content() == ""                                 # gezeichnet wird erst beim Aufklappen
    expect(p.get_by_role("button", name="Kurs eintragen")).to_have_count(0)
    s.aufklappen("#h-kurs .k-knopf")
    expect(p.locator("#cKurs svg")).to_be_visible()
    assert p.locator("#cKurs svg").bounding_box()["width"] > 300
    expect(p.get_by_role("button", name="Kurs eintragen")).to_be_visible()
    expect(kern(p, "h-kurs")).to_be_visible()
    s.sauber()


def test_gelbes_steht_auch_an_der_zugeklappten_kachel(seite):
    s = seite(390)
    p = s.oeffne(f"#/papier/{NORD}")
    expect(gelb(p, "h-pe")).to_have_text(re.compile("^1 Beleg fehlt Beleg anhängen$"))
    expect(gelb(p, "h-pv")).to_have_count(0)                                        # dort fehlt nichts
    expect(gelb(p, "h-pk")).to_be_hidden()                                          # offen: Es steht im Inhalt
    p.locator("#h-pk .k-knopf").tap()
    expect(gelb(p, "h-pk")).to_have_text("1 Beleg fehlt Beleg anhängen")
    assert p.evaluate(ZU_KLEIN) == []
    with p.expect_file_chooser():
        gelb(p, "h-pk").get_by_role("button", name="Beleg anhängen").tap()
    assert not offen(p)["h-pk"]
    s.oeffne(f"#/papier/{LIND}")
    expect(gelb(p, "h-pk")).to_contain_text("Kaufpreis fehlt Kaufpreis eintragen")
    assert p.evaluate(ZU_KLEIN) == []
    s.sauber()


def test_sprung_zum_kauf_oeffnet_die_kachel(seite):
    """Über den gelben Weg, noch einmal bei unveränderter Adresse, und über eine Adresse von außen."""
    s = seite(390)
    p = s.oeffne(f"#/papier/{LIND}")
    zeile = p.locator("tr.akt .pa-kauf")
    for _ in range(2):
        p.locator("#h-pk .k-knopf").tap()
        assert not offen(p)["h-pk"]
        gelb(p, "h-pk").get_by_role("link", name="Kaufpreis eintragen").tap()
        expect(zeile).to_be_focused()
        assert offen(p)["h-pk"]
    expect(p.locator("#kaufAuszug").get_by_role("button", name="Kaufpreis eintragen")).to_be_visible()
    p.locator("#h-pk .k-knopf").tap()
    nr = next(t["id"] for t in s.ersatz.echt("/api/depot")["tranchen"] if t["isin"] == NORD and t["einstand"] is not None)
    s.oeffne(f"#/papier/{NORD}?k={nr}")
    expect(zeile).to_be_focused()
    assert offen(p)["h-pk"]
    bild = p.locator("#cKauf svg")
    expect(bild).to_be_visible()
    assert bild.bounding_box()["width"] > 300                                       # erst gezeichnet, als die Kachel offen war
    s.sauber()


def test_sprung_zum_offenen_kauf_mit_suche_in_der_adresse(seite):
    """Der Verweis lässt die Suche fallen: Die Adresse ändert sich, der offene Kauf bleibt derselbe. Auch dann geht seine Kachel auf."""
    s = seite(390)
    p = s.oeffne(f"#/papier/{LIND}?q=Linden")
    zeile = p.locator("tr.akt .pa-kauf")
    p.locator(".pa-kauf").first.tap()                                                # sein Kaufpreis fehlt
    expect(p.locator("#kaufAuszug")).to_be_visible()
    p.locator("#h-pk .k-knopf").tap()
    assert not offen(p)["h-pk"]
    p.locator("#standHeute").get_by_role("link", name="Kaufpreis eintragen").tap()
    expect(zeile).to_be_focused()
    assert offen(p)["h-pk"] and "q=" not in p.url
    p.locator("#h-pk .k-knopf").tap()
    p.locator("#verbergenBtn2").tap()                                                # der Sprung gilt einmal, nicht bei jedem Neuzeichnen
    s.ruhig()
    assert not offen(p)["h-pk"]
    s.sauber()


def test_offener_kauf_und_kacheln_bleiben_beim_drehen(seite):
    s = seite(390)
    p = s.oeffne(f"#/papier/{NORD}")
    p.locator(".pa-kauf").first.tap()
    expect(p.locator("#kaufAuszug")).to_be_visible()
    p.locator("#h-pk .k-knopf").tap()
    p.locator("#h-pv .k-knopf").tap()
    soll = {"h-kurs": False, "h-pk": False, "h-pv": True, "h-pe": False}
    assert offen(p) == soll
    groesse(p, 844, 390)
    expect(p.locator("#kaufAuszug")).to_be_visible()
    expect(p.locator("#cKurs svg")).to_be_visible()
    groesse(p, 390, 844)
    assert offen(p) == soll
    s.sauber()


def test_verborgene_betraege_in_den_kernzeilen(seite):
    s = seite(390)
    p = s.oeffne(f"#/papier/{NORD}")
    p.locator("#verbergenBtn2").tap()
    for h in ("h-pv", "h-pe"):
        expect(kern(p, h)).to_have_text(re.compile("^•+.*ausgezahlt"))
    expect(kern(p, "h-kurs")).to_have_text(re.compile(r"^15,50\s€ am 15\.12\.2026$"))     # Kurse je Stück bleiben
    text = p.locator("#seite").text_content()
    assert "1.429,80" not in text and "1.192,20" not in text


def test_kernzeile_ohne_kurs_und_ohne_erloes(seite):
    """Ohne Kurs steht keine Zahl da; fehlt ein Erlös, auch keine Summe, denn sie wäre falsch."""
    s = seite(390)

    def aendern(j):
        del j["kurse"][NORD]
        j["kursstand"].pop(NORD, None)
        t = next(t for t in j["tranchen"] if t["isin"] == NORD and t["abgaenge"])
        t["erloes_offen"] = True                                                    # wie vom Server: dann fehlt auch jeder Betrag des Verkaufs
        t["abgaenge"][0].update(brutto=None, netto=None, steuern=None, gebuehren=None, stueckzinsen=None)
    geaendert(s, aendern)
    p = s.oeffne(f"#/papier/{NORD}")
    expect(kern(p, "h-kurs")).to_have_text("noch kein Kurs")
    expect(kern(p, "h-pv")).to_have_text("1 Verkauf, Erlös fehlt")
    s.sauber()


def test_kernzeile_nennt_den_tag_des_kurses(seite):
    """Ist der Kurs alt, steht sein Tag da und nicht der letzte Rechentag; endet der Zeitraum früher, dessen letzter Werktag."""
    s = seite(390)
    geaendert(s, alter_kurs)
    p = s.oeffne(f"#/papier/{KRAN}")
    expect(kern(p, "h-kurs")).to_have_text(re.compile(r"€ am 01\.12\.2026$"))
    s.oeffne(f"#/papier/{NORD}?zr=j2022")
    expect(kern(p, "h-kurs")).to_have_text(re.compile(r"€ am 30\.12\.2022$"))
    s.sauber()

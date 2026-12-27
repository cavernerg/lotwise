"""Ein Kauf klappt in der Tabelle seines Papiers auf, unter seiner Zeile und nie als Fenster: Maus, Tastatur, Adresse, Zurück. Seine
Rechnung, die Zeile in der Tabelle und die Rechnung des Papiers nennen denselben Gewinn. Nur Musterdaten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.belege_muster import datei, kauf_welt
from tests.oberflaeche.conftest import unterwegs

WELT = "ZZ00WELT0001"
BREITEN = pytest.mark.parametrize("breite", [1440, 390])


def cent(text):
    """„+1.095,53 €“ → 109553"""
    z = re.search(r"([+−-]?)\s*([\d.]+),(\d\d)\s*€", text)
    assert z, text
    return (-1 if z[1] in "−-" and z[1] else 1) * int(z[2].replace(".", "") + z[3])


def kauf(p, tag):
    return p.locator("#seite").get_by_role("button", name=re.compile(re.escape(tag)))


def offen(p):
    return p.locator("#kaufAuszug")


def kein_fenster(p):
    assert p.evaluate("document.querySelectorAll('dialog[open]').length") == 0


@BREITEN
def test_klick_klappt_auf_und_wieder_zu(seite, breite):
    s = seite(breite)
    p = s.oeffne(f"#/papier/{WELT}")
    k = kauf(p, "20.11.2018")
    expect(k).to_have_attribute("aria-expanded", "false")
    k.click()
    expect(p.get_by_role("region", name="Kauf vom 20.11.2018")).to_be_visible()
    expect(k).to_have_attribute("aria-expanded", "true")
    expect(p).to_have_url(re.compile(r"k=\d+"))
    expect(offen(p)).to_contain_text("Was dieser Kauf gebracht hat")
    kein_fenster(p)
    # gleich unter seiner Zeile
    assert p.evaluate("document.getElementById('kaufAuszug').previousElementSibling.matches('tr.akt')")
    kauf(p, "15.03.2017").click()                                              # ein anderer: genau einer ist offen
    expect(p.get_by_role("region", name="Kauf vom 15.03.2017")).to_be_visible()
    expect(p.locator("tr.auszug")).to_have_count(1)
    p.go_back()
    expect(p.get_by_role("region", name="Kauf vom 20.11.2018")).to_be_visible()
    p.go_back()
    expect(offen(p)).to_have_count(0)
    k.click()
    expect(offen(p)).to_be_visible()
    k.click()
    expect(offen(p)).to_have_count(0)
    expect(p).not_to_have_url(re.compile(r"k=\d+"))
    s.sauber()


def test_mit_der_tastatur(seite):
    s = seite()
    p = s.oeffne(f"#/papier/{WELT}")
    erste = p.locator("#seite tr.klick button[data-k]").first
    erste.focus()
    p.keyboard.press("ArrowDown")
    k = p.locator("#seite tr.klick button[data-k]").nth(1)
    expect(k).to_be_focused()
    p.keyboard.press("Enter")
    expect(offen(p)).to_be_visible()
    expect(k).to_be_focused()                                                  # der Fokus bleibt, der Auszug folgt im Tabweg
    p.keyboard.press("Tab")
    assert p.evaluate("!!document.activeElement.closest('#kaufAuszug')")
    p.keyboard.press("Escape")                                                 # eine Erklärung am Wort schließt zuerst nur sich
    s.ruhig()
    if offen(p).count():
        p.keyboard.press("Escape")
    expect(offen(p)).to_have_count(0)
    expect(k).to_be_focused()
    s.sauber()


@pytest.mark.parametrize("haengt", ["meldungen", "einstellungen", "hilfe"])
def test_fokus_bleibt_auch_wenn_der_auszug_erst_laedt(seite, haengt):
    """Aufklappen, solange Lotwise die übrigen Seiten noch vorauslädt. Das geschieht in Paketen nacheinander; es hängt am Anfang, in der
    Mitte oder am Ende. Der Teil für den Kauf ist dann noch nicht da: Kurz steht das Gerüst da, der Auszug kommt, und die Tastatur behält
    ihre Stelle, auch wenn danach der Rest geladen wird."""
    s = seite()
    p, wartend, datei_ = s.page, [], f"**/js/ansichten/{haengt}.js*"
    da = lambda name: p.evaluate("async n => !!(await import('/js/laden.js')).geladen(n)", name)
    p.route(datei_, wartend.append)
    p.goto(f"{s.basis}/#/papier/{WELT}")                                       # s.oeffne wartete, bis alles nachgeladen ist
    k = p.locator("#seite tr.klick button[data-k]").nth(1)
    k.focus()
    unterwegs(p, wartend)                                                      # die Seite steht oft, bevor das Paket an der Reihe ist
    assert not da("kauf")
    p.keyboard.press("Enter")
    expect(offen(p)).to_be_visible()
    expect(k).to_be_focused()
    assert da("kauf") and not da(haengt)                                       # aufgeklappt, während das Vorausladen hängt
    p.unroute(datei_)
    for r in wartend:
        r.continue_()
    p.evaluate("""async () => { const { geladen } = await import('/js/laden.js');
      while (!geladen('durchsicht')) await new Promise(r => setTimeout(r, 20)); }""")      # der letzte Teil
    expect(offen(p)).to_be_visible()
    expect(k).to_be_focused()
    s.sauber()


@BREITEN
def test_adresse_rollt_zur_zeile_und_setzt_den_fokus(seite, breite):
    s = seite(breite)
    nr = next(t["id"] for t in s.ersatz.echt("/api/depot")["tranchen"] if t["isin"] == WELT and t["datum"] == "2018-11-20")
    p = s.oeffne(f"#/kaeufe?k={nr}")
    expect(p).to_have_url(re.compile(rf"#/papier/{WELT}\?.*k={nr}"))
    k = kauf(p, "20.11.2018")
    expect(k).to_be_focused()
    expect(k).to_be_in_viewport()
    expect(offen(p)).to_be_visible()
    kein_fenster(p)
    p.locator("body").press("v")                                               # neu gezeichnet: bleibt offen
    expect(p.locator("body")).to_have_class(re.compile("verborgen"))
    expect(offen(p)).to_be_visible()
    assert not re.search(r"\d,\d\d €", re.sub(r"zu [\d.,]+ €", "", offen(p).locator(".re").inner_text()))
    s.sauber()


@pytest.mark.parametrize("steuer", ["1", "0"])
def test_rechnung_zeile_und_papier_nennen_denselben_gewinn(seite, steuer):
    s = seite()
    p = s.oeffne(f"#/papier/{WELT}?steuer={steuer}")
    summe = 0
    for i in range(p.locator("#seite tr.klick").count()):
        zeile = p.locator("#seite tr.klick").nth(i)
        gewinn = cent(zeile.locator("[data-sp=gewinn]").inner_text())
        zeile.locator("button[data-k]").click()
        assert cent(offen(p).locator(".re tr.su td.n").inner_text()) == gewinn
        summe += gewinn
        zeile.locator("button[data-k]").click()
        expect(offen(p)).to_have_count(0)
    papier = cent(p.locator("#standHeute .re tr.su td.n").inner_text())
    assert abs(papier - summe) <= 4                                            # je Zeile gerundet
    p = s.oeffne(f"#/kaeufe?g=papier&steuer={steuer}")
    assert cent(p.locator("tr.gruppe", has_text="Weltaktien").locator("[data-sp=gewinn]").inner_text()) == papier
    s.sauber()


def test_kauf_ausserhalb_des_zeitraums(seite):
    s = seite()
    nr = next(t["id"] for t in s.ersatz.echt("/api/depot")["tranchen"] if t["isin"] == WELT and t["datum"] == "2018-11-20")
    p = s.oeffne(f"#/papier/{WELT}?zr=j2017&k={nr}")
    expect(offen(p)).to_contain_text("Dieser Kauf liegt nicht im gewählten Zeitraum.")
    offen(p).get_by_role("button", name="Seit Kauf zeigen").click()
    expect(p.get_by_role("region", name="Kauf vom 20.11.2018")).to_contain_text("Was dieser Kauf gebracht hat")
    s.sauber()


def test_zahlungen_angaben_und_aenderungen_klappen_auf(seite):
    s = seite()
    p = s.oeffne(f"#/papier/{WELT}")
    kauf(p, "20.11.2018").click()
    a = offen(p)
    a.get_by_role("button", name="Alle zeigen").first.click()
    expect(a.locator(".ka-zahlungen li").nth(1)).to_be_visible()
    a.locator("details.ka-angaben summary").click()
    for wort in ("Haltedauer", "Gebühren", "Steuern", "Kaufkurs"):
        expect(a.locator("details.ka-angaben")).to_contain_text(wort)
    a.get_by_role("button", name="Änderungen ansehen").click()
    expect(a.locator(".verlauf li").first).to_contain_text("Angelegt")
    s.sauber()


def test_verlauf_laedt_nicht_und_noch_einmal(seite):
    s = seite()
    p = s.oeffne(f"#/papier/{WELT}")
    kauf(p, "20.11.2018").click()
    p.route(re.compile(r".*/api/korrekturen\?.*"), lambda r: r.fulfill(status=500, content_type="application/json", body="{}"))
    offen(p).get_by_role("button", name="Änderungen ansehen").click()
    expect(offen(p)).to_contain_text("Der Verlauf ließ sich nicht laden.")
    p.unroute_all()
    offen(p).get_by_role("button", name="Noch einmal").click()
    expect(offen(p).locator(".verlauf li").first).to_contain_text("Angelegt")
    s.sauber(erlaubt=("500",))


def test_es_gibt_keinen_beleg_setzen_und_zuruecknehmen(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?k=9")
    a = offen(p)
    expect(a.locator("mark [role=button]")).to_have_text("Beleg fehlt")
    a.get_by_role("button", name="Es gibt keinen Beleg").click()
    expect(a).to_contain_text("Du hast vermerkt, dass kein Beleg kommt.")
    a.get_by_role("button", name="Doch einen Beleg erwarten").click()
    expect(a.locator("mark [role=button]")).to_have_text("Beleg fehlt")
    s.sauber()


@BREITEN
def test_eintrag_zuruecknehmen_und_wieder_holen(seite, breite):
    s = seite(breite)
    p = s.oeffne(f"#/papier/{WELT}")
    zeilen = p.locator("#seite tr.klick").count()
    kauf(p, "07.04.2026").click()
    offen(p).get_by_role("button", name="Buchung zurücknehmen").click()
    expect(p.locator("#toast")).to_contain_text("Buchung zurückgenommen.")
    expect(kauf(p, "07.04.2026")).to_have_count(0)
    expect(p.locator("#seite tr.klick")).to_have_count(zeilen - 1)
    p.locator("#toast button").first.click()                                   # Rückgängig
    expect(kauf(p, "07.04.2026")).to_have_count(1)
    expect(p.locator("#seite tr.klick")).to_have_count(zeilen)
    s.sauber()


@BREITEN
def test_beleg_anhaengen(seite, breite):
    s = seite(breite)
    p = s.oeffne(f"#/papier/{WELT}")
    kauf(p, "07.04.2026").click()
    with p.expect_file_chooser() as wahl:
        offen(p).get_by_role("button", name="Beleg anhängen").click()
    wahl.value.set_files(datei("Kauf Weltaktien.pdf", kauf_welt()))
    expect(p.locator("#lauf")).to_contain_text("1 deiner Buchung zugeordnet")
    s.oeffne(f"#/papier/{WELT}")
    kauf(p, "07.04.2026").click()
    expect(offen(p)).to_contain_text("Beleg inzwischen zugeordnet")
    expect(offen(p).get_by_role("button", name="Beleg anhängen")).to_have_count(0)
    s.sauber()


def test_papier_gibt_es_nicht(seite):
    s = seite()
    p = s.oeffne("#/papier/ZZ00GIBTSN01")
    expect(p.locator("#seite h1")).to_have_text("Papier nicht gefunden")
    expect(p.locator("#seite")).to_contain_text("Dieses Papier gibt es in deinem Depot nicht.")
    p.get_by_role("link", name="Zu den Papieren").click()
    expect(p.locator("#seite h1")).to_have_text("Papiere")
    s.sauber()


def test_anleihe_in_prozent_und_spalte_nennt_den_stichtag(seite):
    """Der Kurs einer Anleihe steht in Prozent (99,50 %), nicht als gerundeter Euro je Stück; ein Zeitraum, der früher endet, heißt nicht „heute“."""
    s = seite()
    d = s.ersatz.echt("/api/depot")
    t = next(t for t in d["tranchen"] if t["einheit"] == "prozent")
    p = s.oeffne(f"#/papier/{t['isin']}?k={t['id']}")
    expect(p.locator("#standHeute .re")).to_contain_text(re.compile(r"€ Nennwert zu \d{2,3},\d\d %"))
    expect(p.locator("#kaufAuszug .re")).to_contain_text(re.compile(r"zu \d{2,3},\d\d %, Kurs vom"))
    achse = p.locator("#cKurs text.kurs").all_text_contents()
    assert len(set(achse)) == len(achse) > 2 and all("%" in x for x in achse), achse
    p = s.oeffne("#/einstellungen/papiere")
    expect(p.locator("#seite tr", has_text=t["isin"])).to_contain_text(re.compile(r"\d{2,3},\d\d %"))
    p = s.oeffne(f"#/papier/{WELT}?zr=j2017")
    expect(p.locator("section[aria-labelledby=h-pk] thead")).to_contain_text("Wert am 31.12.2017")
    p = s.oeffne("#/kaeufe?zr=j2017&g=papier")
    expect(p.locator("#seite thead")).to_contain_text("Wert am 31.12.2017")
    s.sauber()

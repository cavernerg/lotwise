"""Papiere, die Lotwise selbst angelegt hat: Meldung beim Hochladen, Zeichen am Namen, gesammelt durchsehen, zusammenführen und
trennen. Am Rechner und am Handy."""
import re

import pytest
from playwright.sync_api import expect

from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.sichtbar import abgeschnitten

NEU, ZWEI = "ZZ00FERN0008", "ZZ00BACH0006"
BREITEN = pytest.mark.parametrize("breite", [1440, 390])


def kauf(name="FERNBLICK OPTIK AG NAMENS-AKTIEN O.N.", isin=NEU, wkn="ZZFERN", beleg="4711000021 / 000021"):
    return M.pdf(M.abrechnung(name=(name,), wkn=wkn, isin=isin, stueck="10", kurs="20,00", schluss="03.11.2026 / 11:00",
                              geld=(("Kurswert", "EUR", "200,00"), ("Provision", "EUR", "9,90")), ende=(("Belastung", "EUR", "209,90"),),
                              datum="4. November 2026", valuta="05.11.2026", beleg=beleg))


def hochladen(s, *pdfs):
    p = s.oeffne("#/belege")
    p.set_input_files("#datei", files=[datei(f"Kauf {i}.pdf", d) for i, d in enumerate(pdfs)])
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=60000)
    s.ruhig(timeout=60000)
    return p


def beide(s):
    return hochladen(s, kauf(), kauf("BACHTAL FARBEN AG INHABER-AKTIEN O.N.", ZWEI, "ZZBACH", "4711000022 / 000022"))


@BREITEN
def test_neues_papier_ist_angelegt_gekennzeichnet_und_durchgesehen(seite, breite):
    s = seite(breite)
    p = beide(s)
    expect(p.locator("#vonSelbst")).to_contain_text("Von selbst: 2 Papiere.")
    s.oeffne("#/kaeufe")
    zeile = p.locator("tr.wp-papier", has_text="FERNBLICK")
    expect(zeile.locator(".wort", has_text="ungeprüft")).to_be_visible()
    expect(p.locator("tr.wp-papier", has_text="ungeprüft")).to_have_count(2)
    zeile.locator(".wort", has_text="ungeprüft").click()                                # auch mit dem Finger: Der Link der Zeile liegt nicht darüber
    expect(p.get_by_text("Lotwise hat dieses Papier selbst angelegt").filter(visible=True)).to_have_count(1)
    p.keyboard.press("Escape")
    weg = p.get_by_role("button", name="2 neue Papiere durchsehen")
    expect(weg).to_have_count(1)
    weg.click()
    dlg = p.locator("#formular")
    expect(dlg.locator("h2")).to_have_text("Neue Papiere durchsehen")
    expect(dlg.locator("tbody input:checked")).to_have_count(0)
    dlg.get_by_role("checkbox", name="Alle auswählen").check()
    dlg.get_by_role("button", name="2 Papiere bestätigen").click()
    expect(p.locator("#toast")).to_contain_text("2 Papiere bestätigt")
    expect(p.locator("tr.wp-papier", has_text="ungeprüft")).to_have_count(0)
    expect(weg).to_have_count(0)
    p.locator("#toast button", has_text="Rückgängig").click()
    expect(p.locator("tr.wp-papier", has_text="ungeprüft")).to_have_count(2)
    s.sauber()


@BREITEN
def test_zusammenfuehren_und_trennen(seite, breite):
    s = seite(breite)
    p = hochladen(s, kauf())
    s.oeffne("#/kaeufe")
    p.get_by_role("button", name="1 neues Papier durchsehen").click()
    dlg = p.locator("#formular")
    dlg.get_by_role("button", name="Papier zusammenführen").click()
    expect(dlg.locator("h2")).to_have_text("Papier zusammenführen")
    dlg.get_by_role("button", name="Papiere zusammenführen").click()
    expect(dlg.locator(".feldfehler:visible").first).to_be_visible()                    # ohne Wahl geht nichts
    dlg.locator("[role=combobox]").fill("Polar")
    dlg.locator("[role=option]", has_text="ZZ00POLA0004").click()
    dlg.get_by_role("button", name="Papiere zusammenführen").click()
    expect(p.locator("#toast")).to_contain_text("Zusammengeführt")
    expect(p.locator("tr.wp-papier", has_text="FERNBLICK")).to_have_count(0)
    s.oeffne("#/einstellungen/papiere")
    p.get_by_role("button", name=re.compile("^Ändern: Polarstern")).click()
    dlg.get_by_role("button", name="Trennen: FERNBLICK").click()
    expect(p.locator("#toast")).to_contain_text("Getrennt")
    s.oeffne("#/kaeufe")
    expect(p.locator("tr.wp-papier", has_text="FERNBLICK")).to_have_count(1)
    s.sauber()


@pytest.mark.parametrize("breite,schema", [(1440, "light"), (390, "dark"), (320, "light")])
def test_fenster_nennt_kurse_von_hand_die_nicht_mitgehen(seite, breite, schema):
    s = seite(breite, schema)
    p = hochladen(s, kauf())
    s.oeffne("#/kaeufe")
    p.get_by_role("button", name="1 neues Papier durchsehen").click()
    dlg = p.locator("#formular")
    satz = dlg.get_by_text("Kurse von Hand")
    dlg.get_by_role("button", name="Papier zusammenführen").click()
    expect(dlg.locator("h2")).to_have_text("Papier zusammenführen")
    s.ruhig()
    expect(satz).to_have_count(0)                                                       # ohne solche Kurse steht nichts da
    p.keyboard.press("Escape")
    r = p.evaluate("""async isin => (await fetch('/api/kurse', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Lotwise': '1' },
        body: JSON.stringify({ kurs: { isin, datum: '2026-11-03', kurs: 20.5 }, grund: 'Muster' }) })).status""", NEU)
    assert r in (200, 201)
    s.oeffne("#/kaeufe")
    p.get_by_role("button", name="1 neues Papier durchsehen").click()
    dlg.get_by_role("button", name="Papier zusammenführen").click()
    expect(dlg.get_by_text("ziehen nicht mit um")).to_be_visible()
    s.foto(f"zusammenfuehren-handkurse-{breite}", ganz=False)
    assert abgeschnitten(p, (breite,)) == []
    satz.first.click()
    expect(p.get_by_text("Nach dem Trennen gilt er wieder").filter(visible=True)).to_have_count(1)
    p.keyboard.press("Escape")
    s.sauber()

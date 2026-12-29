"""Belege hochladen (ui/ablage.js): in der Übersicht ohne Käufe, unter „Belege“ und im Fenster „Hinzufügen“ dieselbe Fläche,
dieselben Wörter; jeder Knopf öffnet gleich die Dateiauswahl."""
import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from tests.oberflaeche.conftest import Seite

ANSICHT = pytest.mark.parametrize("breite,schema", [(1440, "light"), (1440, "dark"), (390, "light"), (390, "dark")])
STIL = "n => { const c = getComputedStyle(n); return [c.borderTopStyle, c.borderTopWidth, c.borderTopColor, c.borderRadius, c.padding, c.textAlign]; }"


@pytest.fixture
def leer(browser, tmp_path):
    """Ein Konto ohne einen einzigen Beleg: so steht die Fläche auch in der Übersicht und unter „Belege“."""
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    con = db.oeffnen(ms.datenbank(env))
    con.execute("DELETE FROM depot")
    con.commit()
    con.close()
    offen = []
    with ms.laufender_server(env) as basis:
        def neu(breite=1440, schema="light"):
            offen.append(Seite(browser, basis, breite, schema))
            return offen[-1]
        yield neu
        for s in offen:
            s.schliessen()


def _flaeche(p, ort):
    if ort == "fenster":
        p.locator("#einBtn:visible, #einBtn2:visible").first.click()
        return p.locator("#formular[open] .ablage")
    return p.locator("#seite .ablage")


@ANSICHT
def test_dieselbe_flaeche_mit_denselben_woertern(leer, breite, schema):
    s = leer(breite, schema)
    stile = set()
    for ort, adresse in (("uebersicht", "#/uebersicht"), ("belege", "#/belege"), ("fenster", "#/hilfe")):
        p = s.oeffne(adresse)
        f = _flaeche(p, ort)
        expect(f).to_be_visible()
        haupt = f.get_by_role("button", name="Belege hochladen", exact=True)
        expect(haupt).to_have_class("knopf haupt")
        expect(p.locator("#formular .haupt:visible" if ort == "fenster" else "#seite .haupt:visible")).to_have_count(1)
        ordner = f.get_by_role("button", name="Ganzen Ordner auswählen")
        expect(ordner).to_have_count(1 if breite > 500 else 0)
        satz = f.get_by_text("Oder zieh die Dateien hierher.", exact=True)
        expect(satz).to_have_count(1 if breite > 500 else 0)                     # mit dem Finger zieht niemand etwas
        if breite > 500:
            expect(ordner).to_have_class("knopf leise")
        else:
            assert haupt.bounding_box()["height"] >= 44
        stile.add(tuple(f.evaluate(STIL)))
        haupt.focus()
        with p.expect_file_chooser() as wahl:
            p.keyboard.press("Enter")
        assert wahl.value.is_multiple()
        if breite > 500:
            with p.expect_file_chooser():
                ordner.click()
    assert len(stile) == 1, stile
    s.sauber()


@pytest.mark.parametrize("ort,adresse", [("uebersicht", "#/uebersicht"), ("belege", "#/belege"), ("fenster", "#/hilfe")])
def test_hineinziehen_geht_ueberall(leer, ort, adresse):
    s = leer()
    p = s.oeffne(adresse)
    f = _flaeche(p, ort)
    f.wait_for()
    daten = p.evaluate_handle("() => { const d = new DataTransfer(); d.items.add(new File(['%PDF-1.4 kein Beleg'], 'Gezogen.pdf', { type: 'application/pdf' })); return d; }")
    f.dispatch_event("dragover", {"dataTransfer": daten})
    expect(p.locator(".ablage.drueber")).to_have_count(1)
    f.dispatch_event("drop", {"dataTransfer": daten})
    expect(p.locator(".ablage.drueber")).to_have_count(0)
    p.locator("#lauf button", has_text="Ausblenden").wait_for(timeout=300000)
    expect(p.locator("#seite h1")).to_have_text("Belege")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_knoepfe_ohne_flaeche_oeffnen_auch_die_dateiauswahl(seite_konto, breite):
    """Im Kopf von „Belege“ (es sind Fragen offen) und auf der Seite „Konten“; bestimmte Belege heißen beim Namen."""
    s = seite_konto(breite)
    p = s.oeffne("#/belege")
    expect(p.locator("#seite .ablage")).to_have_count(0)
    expect(p.locator(".fr-kopf button")).to_have_text(["Belege hochladen", "Ganzen Ordner auswählen"] if breite > 500 else ["Belege hochladen"])
    for k in p.locator(".fr-kopf button").all():
        with p.expect_file_chooser():
            k.click()
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    s.aufklappen(".ums-luecken-auf")
    with p.expect_file_chooser():
        p.locator("#umsAbdeckung").get_by_role("button", name="Kontoauszug hochladen").first.click()
    s.sauber()


def test_bankkonto_ohne_auszuege(leer):
    s = leer()
    p = s.oeffne("#/umsaetze")
    with p.expect_file_chooser():
        p.get_by_role("button", name="Kontoauszüge hochladen").click()
    s.sauber()

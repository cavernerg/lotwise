"""Suche und Filter über einer Liste (ui/leiste.js): auf jeder Seite dieselbe Reihenfolge, dieselben Schildchen, dieselben Wörter und
Tasten; der Stand steht in der Adresse."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.seiten import SEITEN

# Jede Liste mit Suche: Seite, ein Suchwort mit Treffern, ein weiterer Filter (Adresse), Schildchen dazu, die Zeilen der Liste
LISTEN = {
    "kaeufe": ("#/kaeufe?g=kauf", "polar", "#/kaeufe?g=kauf&f=land:USA&steuer=0&q=polar", ["Land: USA", "Suche „polar“"], "#seite tbody a[data-k]"),
    "belege-alle": ("#/belege?t=alle", "pdf", "#/belege?t=alle&st=gebucht&q=pdf", ["Zustand: Eingetragen", "Suche „pdf“"], ".fr-belege tbody tr"),
    "umsaetze-liste": ("#/umsaetze?uf=a%3Dliste", "Miete", "#/umsaetze?uf=a%3Dliste%26q%3DMiete%26r%3Daus%26min%3D10",
                       ["Richtung: Ausgänge", "Betrag ab: 10,00", "Suche „Miete“"], "#umsInhalt tbody tr"),
    "einstellungen/papiere": ("#/einstellungen/papiere", "polar", "#/einstellungen/papiere?pq=polar", ["Suche „polar“"], "table[aria-labelledby=h-pap] tbody tr"),
}
LISTE = pytest.mark.parametrize("name", list(LISTEN))
REIHE = ["ansicht", "suche", "filter", "mehr", "sortierung", "ausgabe"]
TEILE = """() => [...document.querySelectorAll('#seite .leiste')].filter(l => l.checkVisibility()).map(l => [...l.children].map(k => [k.dataset.teil || '?', k.checkVisibility()]))"""


def adressen(p):
    return p.evaluate("() => decodeURIComponent(decodeURIComponent(location.hash))")


@pytest.mark.frist(300)
@pytest.mark.parametrize("breite", [1440, 390])
def test_feste_reihenfolge_auf_jeder_seite(seite_konto, breite):
    """Wo eine Liste eine Suche hat, steht sie in der gemeinsamen Leiste, und die Teile stehen überall in derselben Folge."""
    s = seite_konto(breite)
    mit_suche = set()
    for name, adresse in SEITEN.items():
        p = s.oeffne(adresse)
        assert p.locator("#seite input[type=search]:not(.leiste *)").count() == 0, name
        for teile in p.evaluate(TEILE):
            namen = [t for t, _ in teile]
            assert namen == sorted(namen, key=REIHE.index), (name, namen)
            assert namen.count("filter") <= 2, name
            if "suche" in namen:
                mit_suche.add(name)
    assert mit_suche >= set(LISTEN), mit_suche
    s.sauber()


@LISTE
def test_schraegstrich_springt_in_die_suche(seite_konto, name):
    s = seite_konto()
    p = s.oeffne(LISTEN[name][0])
    p.keyboard.press("/")
    feld = p.locator("#seite [data-suche]")
    expect(feld).to_be_focused()
    expect(feld).to_have_value("")
    expect(feld).to_have_attribute("aria-keyshortcuts", "/")
    p.keyboard.type("a/b")                                  # im Feld ist der Schrägstrich ein Zeichen
    expect(feld).to_have_value("a/b")
    s.sauber()


@LISTE
@pytest.mark.parametrize("breite,schema", [(1440, "light"), (390, "dark")])
def test_suche_filtert_steht_als_schildchen_da_und_ueberlebt(seite_konto, name, breite, schema):
    adresse, wort, _, _, zeilen = LISTEN[name]
    s = seite_konto(breite, schema)
    p = s.oeffne(adresse)
    alle = p.locator(zeilen).count()
    expect(p.locator(".chip")).to_have_count(0)
    expect(p.get_by_role("button", name="Filter zurücksetzen")).to_have_count(0)
    feld = p.locator("#seite [data-suche]")
    feld.focus()
    p.keyboard.type(wort, delay=30)
    expect(p.locator(".chip")).to_have_text([re.compile(f"Suche „{wort}“")])
    expect(feld).to_be_focused()                            # weitertippen geht, ohne das Feld neu zu wählen
    s.ruhig()
    treffer = p.locator(zeilen).count()
    # gezeigt werden zuerst 50 Belege, gesucht wird in allen
    ganz = p.evaluate("async () => (await (await fetch('/api/dokumente')).json()).anzahl") if name == "belege-alle" else alle
    assert 0 < treffer <= ganz
    assert wort in adressen(p)
    p.reload()
    s.ruhig()
    expect(feld).to_have_value(wort)
    expect(p.locator(zeilen)).to_have_count(treffer)
    p.get_by_role("button", name="Filter zurücksetzen").click()
    expect(p.locator(zeilen)).to_have_count(alle)
    expect(feld).to_have_value("")
    expect(p.locator(".chip")).to_have_count(0)
    p.wait_for_function("() => document.activeElement !== document.body")
    s.sauber()


@LISTE
def test_jeder_filter_ein_schildchen(seite_konto, name):
    """Jeder gesetzte Filter steht einzeln da und lässt sich einzeln wegnehmen; „Filter zurücksetzen“ räumt alles ab, auch nach Neuladen."""
    adresse, _, gesetzt, texte, zeilen = LISTEN[name]
    s = seite_konto()
    alle = s.oeffne(adresse).locator(zeilen).count()
    p = s.oeffne(gesetzt)
    chip = p.locator(".chip")
    expect(chip).to_have_text([re.compile(re.escape(t)) for t in texte])
    weg = chip.filter(has_text="Suche").get_by_role("button")
    weg.focus()
    p.keyboard.press("Enter")
    expect(chip).to_have_count(len(texte) - 1)
    s.ruhig()
    p.wait_for_function("() => document.activeElement !== document.body")
    p.go_back()
    p = s.oeffne(gesetzt)
    p.get_by_role("button", name="Filter zurücksetzen").click()
    expect(chip).to_have_count(0)
    expect(p.locator(zeilen)).to_have_count(alle)
    p.reload()
    s.ruhig()
    expect(p.locator(zeilen)).to_have_count(alle)
    s.sauber()


def test_betragsfilter_bleibt_verborgen(seite_konto):
    s = seite_konto()
    s.oeffne().locator("#verbergenBtn").click()
    p = s.oeffne(LISTEN["umsaetze-liste"][2])
    expect(p.locator(".chips")).to_contain_text("Betrag ab")
    assert "10" not in p.locator(".chips").inner_html(), p.locator(".chips").inner_html()
    s.sauber()


def test_vor_steuern_ist_eine_ansicht_und_kein_filter(seite_konto):
    """„vor Steuern“ zeigt dieselben Käufe anders: kein Schildchen, und „Filter zurücksetzen“ lässt es stehen (wie die Wahl des Depots)."""
    s = seite_konto()
    p = s.oeffne(LISTEN["kaeufe"][2])
    p.get_by_role("button", name="Filter zurücksetzen").click()
    expect(p.locator(".chip")).to_have_count(0)
    s.ruhig()
    assert "steuer=0" in adressen(p) and "land:" not in adressen(p)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_filterfelder_am_bankkonto_bleiben_zu(seite_konto, breite):
    """Ein gesetzter Filter klappt die Felder nicht auf: die Schildchen zeigen ihn."""
    s = seite_konto(breite)
    p = s.oeffne(LISTEN["umsaetze-liste"][2])
    expect(p.locator(".chip")).to_have_count(3)
    expect(p.locator("#umsMehr")).to_have_attribute("aria-expanded", "false")
    s.sauber()

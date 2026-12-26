"""Suche unter „Alle Belege“: Sie geht über alle Belege, nicht nur über die geladenen 50. Nur erfundene Daten."""
import hashlib
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.tempo import eichung, pruefe


def _belege(env, n, aelteste=("Uralter Beleg.pdf", "Zweiter Uralter.pdf")):
    """n erfundene Belege; die ältesten stehen in der Liste ganz hinten."""
    con = sqlite3.connect(ms.datenbank(env))
    for i in range(n):
        name = aelteste[i] if i < len(aelteste) else f"Mitteilung {i:04d}.pdf"
        con.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle, belegart, zustand, eingang) VALUES (?,?,?,?,?,?,?)",
                    (hashlib.sha256(name.encode()).hexdigest(), name, f"muster/{i}.pdf", "upload", "kupon" if i == 0 else "serienbrief", "ignoriert",
                     "2001-01-01T00:00:00" if i < len(aelteste) else f"2030-01-01T{i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d}"))
    con.commit()
    con.close()


@pytest.fixture
def viele(browser, tmp_path, request):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    _belege(env, getattr(request, "param", 120))
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        yield s
        s.schliessen()


def test_suche_findet_noch_nicht_geladene_belege(viele):
    s = viele
    p = s.oeffne("#/belege?t=alle")
    zeilen = p.locator(".fr-belege tbody tr")
    expect(zeilen).to_have_count(50)
    p.locator("#bsuche").press_sequentially("uralter", delay=30)
    expect(zeilen).to_have_count(2)
    expect(zeilen.first).to_contain_text("Uralter")
    expect(p.locator("#belegeWeiter")).to_have_count(0)
    expect(p.locator("#bsuche")).to_be_focused()
    p.locator("#bsuche").fill("Zinsgutschrift uralter")                              # auch der Name der Belegart, jedes Wort für sich
    expect(zeilen).to_have_count(1)
    p.locator("#bsuche").fill("serienbrief")                                       # interne Kennung, steht nirgends auf der Seite
    expect(zeilen).to_have_count(0)
    p.locator("#bsuche").fill("gibtesnicht")
    expect(p.locator("#belegInhalt")).to_contain_text("Kein Beleg passt dazu.")
    expect(p.locator("#belegeWeiter")).to_have_count(0)
    p.locator("#bsuche").fill("mitteilung")                                        # viele Treffer: 50, der Rest auf Wunsch
    expect(zeilen).to_have_count(50)
    expect(p.locator("#belegeWeiter")).to_have_text("50 weitere zeigen")
    p.locator("#belegeWeiter").click()
    expect(zeilen).to_have_count(100)
    s.sauber()


def test_suche_nach_dem_papier_und_mit_zustand(viele):
    s = viele
    p = s.oeffne("#/belege?t=alle&st=gebucht")
    zeilen = p.locator(".fr-belege tbody tr")
    zeilen.first.wait_for()
    namen = p.locator(".fr-belege tbody tr td:nth-child(3)")
    vorher = namen.all_inner_texts()
    name = "Kranich Logistik AG"                                                     # mit Abspaltung: gebucht ist dort das neue Papier
    assert 0 < vorher.count(name) < len(vorher)
    p.locator("#bsuche").fill(name.upper())
    expect(p.locator(".fr-belege tbody tr td:nth-child(3)", has_not_text=name)).to_have_count(0)
    s.ruhig()
    treffer = namen.all_inner_texts()
    assert set(treffer) == {name} and len(treffer) >= vorher.count(name)
    p.locator("#bsuche").fill("uralter")                                           # abgelegt, nicht eingetragen
    expect(p.locator("#belegInhalt")).to_contain_text("Kein Beleg passt dazu.")
    s.sauber()


def test_getipptes_bleibt_waehrend_die_antwort_aussteht(viele):
    s = viele
    p = s.oeffne("#/belege?t=alle")
    offen = []
    p.route(re.compile(r".*/api/dokumente\?.*q=ur(&|$)"), lambda r: offen.append(r))
    feld = p.locator("#bsuche")
    with p.expect_request(re.compile(r"q=ur(&|$)")):
        feld.press_sequentially("ur")
    expect(feld).to_be_focused()
    p.keyboard.type("alter")
    expect(p.locator(".fr-belege tbody tr")).to_have_count(2)
    expect(feld).to_have_value("uralter")
    offen[0].continue_()                                                             # die späte Antwort ändert nichts mehr
    s.ruhig()
    expect(p.locator(".fr-belege tbody tr")).to_have_count(2)
    s.sauber()


def test_suche_mit_reihenfolge_sortiert_alle_treffer(viele):
    s = viele
    p = s.oeffne("#/belege?t=alle")
    p.locator(".fr-belege thead button", has_text="Beleg").click()
    s.ruhig()
    p.locator("#bsuche").fill("mitteilung")
    expect(p.locator(".fr-belege tbody tr")).to_have_count(118)
    expect(p.locator(".fr-belege tbody tr").first).to_contain_text("Mitteilung 0002.pdf")
    s.sauber()


@pytest.mark.messung
@pytest.mark.parametrize("viele", [2000], indirect=True)
def test_suche_bleibt_bei_2000_belegen_schnell(viele):
    s = viele
    p = s.oeffne("#/belege?t=alle")
    eich = eichung(p)
    dauer = p.evaluate("""async () => { const f = document.querySelector('#bsuche'), t = performance.now();
      f.value = 'uralter'; f.dispatchEvent(new Event('input', { bubbles: true }));
      while (document.querySelectorAll('.fr-belege tbody tr').length !== 2) await new Promise(r => setTimeout(r, 5));
      return performance.now() - t; }""")
    eich = min(eich, eichung(p))
    print(f"Suche über 2.000 Belege: {dauer:.0f} ms (davon 200 ms Warten auf das Tippen), Eichung {eich:.0f} ms")
    pruefe("Suche über 2.000 Belege", dauer - 200, eich, 25, 1500)
    s.sauber()

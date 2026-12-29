"""Wertpapiere als eine Tabelle: Ansicht im Auswahlfeld, Gruppen mit Papieren und Käufen darin, Filter, der mitzählt, mehrere Käufe
zusammen als Auszug über der Tabelle, am Handy Zeilen mit Wert und Gewinn. Nur Musterdaten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import groesse
from tests.oberflaeche.test_kauf_im_blatt import cent

WELT = "ZZ00WELT0001"


def zeile(p, name):
    return p.locator("#seite tbody tr", has=p.get_by_role("link", name=name)).first


def test_spalten_und_zeile_je_papier(seite):
    s = seite()
    p = s.oeffne("#/kaeufe")
    groesse(p, 1280, 800)
    kopf = [t.strip() for t in p.locator("#seite thead th").all_inner_texts()]
    assert len(kopf) == 7 and "Papier" in kopf[0], kopf
    for i, name in enumerate(("Kaufpreis", "Erhalten und gezahlt", "Wert heute", "Gewinn", "Rendite im", "Gegenüber Index"), 1):
        assert kopf[i].startswith(name), kopf
    assert p.evaluate("(() => { const b = document.querySelector('#seite .tab-scroll'); return b.scrollWidth <= b.clientWidth; })()")
    z = zeile(p, "Weltaktien ETF")
    expect(z).to_contain_text("7 Käufe seit 2016")
    expect(z).to_contain_text("142 Stück")
    expect(p.locator("#seite tfoot tr").first).to_contain_text("Im Gewinn fehlt 1 Kauf ohne Kaufpreis")
    expect(p.locator("#seite th[aria-sort=descending]")).to_contain_text("Gewinn")
    p.locator("#seite thead").get_by_role("button", name="Kaufpreis").click()
    expect(p).to_have_url(re.compile("sort=einsatz"))
    expect(p.locator("#seite th[aria-sort=descending]")).to_contain_text("Kaufpreis")
    s.sauber()


def test_gruppe_klappt_zu_papieren_und_kaeufen_auf(seite):
    s = seite()
    p = s.oeffne("#/kaeufe")
    p.get_by_label("Ansicht", exact=True).select_option(label="Je Land")
    expect(p).to_have_url(re.compile("g=land"))
    p.get_by_role("button", name="Welt aufklappen", exact=True).click()
    papier = zeile(p, "Weltaktien ETF")
    expect(papier).to_be_visible()
    papier.get_by_role("button", name="aufklappen").click()
    expect(p.locator("#seite tbody tr:not(.gruppe) a[data-k]")).to_have_count(7)
    # die Zeile nennt denselben Gewinn wie die Rechnung des Kaufs, dorthin führt ihr Link
    kauf = zeile(p, "20.11.2018")
    gewinn = cent(kauf.locator("[data-sp=gewinn]").inner_text())
    kauf.get_by_role("link", name="20.11.2018").click()
    expect(p).to_have_url(re.compile(rf"#/papier/{WELT}\?.*k=\d+"))
    assert cent(p.locator("#kaufAuszug .re tr.su td.n").inner_text()) == gewinn
    p.get_by_role("link", name="Alle Papiere").click()                      # zurück zur letzten Ansicht
    expect(p.get_by_label("Ansicht", exact=True)).to_have_value("land")
    s.sauber()


def test_pfeile_gehen_von_zeile_zu_zeile(seite):
    s = seite()
    p = s.oeffne("#/kaeufe")
    p.locator("#seite tbody .wp-haupt").first.focus()
    p.keyboard.press("ArrowDown")
    expect(p.locator("#seite tbody .wp-haupt").nth(1)).to_be_focused()
    p.keyboard.press("Enter")
    expect(p).to_have_url(re.compile("#/papier/"))
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_filter_zaehlt_mit(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe?g=kauf")
    p.locator("#filterBtn").click()
    f = p.get_by_role("dialog")
    expect(f.get_by_role("heading", name="Filter")).to_be_visible()
    expect(f.get_by_role("button", name="30 Käufe zeigen")).to_be_visible()
    expect(f.get_by_role("group", name="Ansicht")).to_have_count(1 if breite < 500 else 0)
    expect(f.get_by_role("group", name="Währung")).to_be_hidden()                # selten gebraucht: unter „Mehr Merkmale“
    f.get_by_role("checkbox", name=re.compile("^USA")).check()
    f.get_by_role("button", name="3 Käufe zeigen").click()
    expect(p.locator("#filterBtn")).to_have_text("Filter, 1 aktiv")
    expect(p.locator("#seite tbody a[data-k]")).to_have_count(3)
    p.locator("#filterBtn").click()
    f.get_by_role("button", name="Filter zurücksetzen").click()
    expect(p.locator("#filterBtn")).to_have_text("Filter")
    s.sauber()


def test_nichts_gefunden_und_alles_zuruecksetzen(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?q=gibtsnicht&g=papier")
    expect(p.locator("#seite")).to_contain_text("Kein Kauf passt dazu.")
    p.locator("#seite .leere-ansicht").get_by_role("button", name="Suche leeren").click()
    expect(p.locator("#seite tbody tr.gruppe").first).to_be_visible()
    s.sauber()


def test_mehrere_kaeufe_zusammen_ueber_der_tabelle(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    zeilen = [p.locator("#seite tbody tr", has_text=tag) for tag in ("20.11.2018", "05.09.2023")]
    summe = sum(cent(z.locator("[data-sp=gewinn]").inner_text()) for z in zeilen)
    for z in zeilen:
        z.get_by_role("checkbox").check()
    leiste = p.get_by_role("region", name="Auswahl")
    expect(leiste).to_contain_text("2 Käufe")
    leiste.get_by_role("button", name="Zusammen ansehen").click()
    a = p.get_by_role("region", name="2 Käufe zusammen")
    expect(a).to_be_visible()
    assert p.locator("dialog[open]").count() == 0
    assert a.bounding_box()["y"] < p.locator("#seite table.wp-tabelle").bounding_box()["y"]
    assert cent(a.locator(".re tr.su td.n").inner_text()) == summe
    p.keyboard.press("Escape")
    expect(a).to_have_count(0)
    expect(leiste).to_be_visible()                                             # die Auswahl selbst bleibt
    leiste.get_by_role("button", name="Aufheben").click()
    expect(leiste).to_have_count(0)
    s.sauber()


def test_am_handy_wert_und_gewinn_je_papier(seite):
    s = seite(390)
    p = s.oeffne("#/kaeufe")
    z = zeile(p, "Weltaktien ETF")
    assert z.locator("td:visible").evaluate_all("l => l.map(x => x.dataset.sp)") == ["wert", "gewinn"]
    p.get_by_label("Sortieren").select_option(label="Nach Name")
    expect(p).to_have_url(re.compile("sort=papier"))
    expect(p.locator("#seite tbody tr").first).to_contain_text("Alpenglas")
    csv, tabelle = p.locator("#csvBtn").bounding_box(), p.locator("#seite table.wp-tabelle").bounding_box()
    assert csv["y"] > tabelle["y"] + tabelle["height"] - 1                      # unter der Liste
    zeile(p, "Weltaktien ETF").get_by_role("link").first.click()
    expect(p).to_have_url(re.compile(f"#/papier/{WELT}"))
    s.sauber()


# Womit man die Seite steuert, steht frei auf dem Grund; was sie zeigt, liegt in einer Kachel
IN_KACHEL = "q => [...document.querySelectorAll(q)].map(n => !!n.closest('.kachel'))"


@pytest.mark.parametrize("breite", [1440, 390])
def test_tabelle_in_der_kachel_bedienung_frei(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe")
    expect(p.locator("#seite .kachel")).to_have_count(1)
    assert p.evaluate(IN_KACHEL, "#seite table.wp-tabelle, #seite .wp-summe, #seite tfoot .gesamt") == [True] * 3
    assert p.evaluate(IN_KACHEL, "#seite h1, #ansicht, #suche, #filterBtn, #csvBtn") == [False] * 5
    expect(p.locator("#seite .kachel h2#h-tab")).to_have_text("Papiere")
    assert p.locator("#h-tab").bounding_box()["width"] <= 1                     # die h1 sagt es schon
    p = s.oeffne("#/kaeufe?q=gibtsnicht")
    expect(p.locator("#seite .leere-ansicht")).to_be_visible()
    assert p.locator("#seite .kachel").count() == 0                             # nichts gefunden: keine leere Kachel
    s.sauber()


def test_zusammen_ansehen_ist_eine_eigene_kachel(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    for tag in ("20.11.2018", "05.09.2023"):
        p.locator("#seite tbody tr", has_text=tag).get_by_role("checkbox").check()
    p.get_by_role("button", name="Zusammen ansehen").click()
    expect(p.locator("#seite .kachel")).to_have_count(2)
    expect(p.locator("#seite .kachel").first).to_have_id("kaufAuszug")
    assert p.evaluate(IN_KACHEL, "#seite .auswahl, #ankreuzen") == [False]     # die Leiste unten bleibt frei; der Satz entfällt mit der Auswahl
    s.sauber()

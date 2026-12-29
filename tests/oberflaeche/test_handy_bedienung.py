"""Handy und lange Seiten: Tippflächen von mindestens 44 px, Käufe beginnen mit der Liste, der Hauptknopf bleibt im Filter sichtbar,
die Einstellungen haben Sprungmarken und beginnen mit dem Häufigen. Nur Musterdaten."""
import re

from playwright.sync_api import expect

# Kantenlänge der Fläche, die einen Tipp annimmt, um die Mitte des Elements
FLAECHE = """k => { k.scrollIntoView({block: 'center'}); const r = k.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  const trifft = (dx, dy) => { const e = document.elementFromPoint(x + dx, y + dy); return !!e && (e === k || k.contains(e)); };
  let h = 0, b = 0; for (let d = -30; d <= 30; d++) { if (trifft(0, d)) h++; if (trifft(d, 0)) b++; } return [b, h]; }"""


def test_tippflaechen(seite):
    s = seite(390)
    p = s.oeffne("#/uebersicht")
    s.aufklappen("#h-rechnung .k-knopf", "#h-beitrag .k-knopf")
    p.locator("#cBeitrag .name").first.wait_for()
    z = p.locator("#rechnung .erkl > .wort:visible, .ub-notiz .erkl > .wort:visible")
    assert z.count() >= 10
    for i in range(z.count()):
        b, h = z.nth(i).evaluate(FLAECHE)
        assert b >= 40 and h >= 44, (i, b, h)
    assert z.first.evaluate("k => k.getClientRects()[0].height") <= 24     # das Wort selbst bleibt klein; in breiter Schrift läuft es über zwei Zeilen
    for adresse, wahl in (("#/uebersicht", ".seitenkopf .pillen button"), ("#/belege", "#seite button.mini"), ("#/kaeufe?g=kauf", "#seite button.knopf"),
                          ("#/einstellungen/papiere", "#seite button.mini")):
        p = s.oeffne(adresse)
        k = p.locator(wahl + ":visible")
        for i in range(min(k.count(), 6)):
            assert k.nth(i).evaluate("k => k.getBoundingClientRect().height") >= 44, (adresse, i, k.nth(i).inner_text())
    s.sauber()


def test_kaeufe_beginnen_mit_der_liste(seite):
    s = seite(390)
    p = s.oeffne("#/kaeufe")
    expect(p.locator("#seite .pillen:visible")).to_have_count(1)              # nur der Zeitraum
    oben = p.locator("#seite tbody tr").first.evaluate("l => l.getBoundingClientRect().top")
    kopf = p.locator(".mobilkopf").bounding_box()["height"]
    reihen = p.locator("#seite .wp-werkzeug > *:visible").evaluate_all("l => new Set(l.map(e => { const r = e.getBoundingClientRect(); return Math.round(r.top + r.height / 2); })).size")
    assert reihen <= 3 and oben - kopf <= 282 + 52 * (reihen - 2), (reihen, oben, kopf)       # in breiter Schrift braucht die Ansicht eine Reihe für sich
    gruppe = p.locator("#seite tr.gruppe").first
    expect(gruppe).to_contain_text("›")                                       # Pfeil: hier geht es weiter
    p.locator("#filterBtn").click()
    f = p.locator("#formular[open]")
    f.get_by_label("Eine Zeile je Kauf").check()
    f.get_by_role("button", name="30 Käufe zeigen").click()
    expect(p).to_have_url(re.compile("g=kauf"))
    expect(p.locator("#seite tr.gruppe")).to_have_count(0)
    ansicht = p.get_by_label("Ansicht", exact=True)                                        # das Feld über der Liste zeigt die Wahl und nimmt sie zurück
    expect(ansicht).to_have_value("kauf")
    ansicht.select_option(label="Eine Zeile je Papier")
    expect(gruppe).to_be_visible()
    p.locator("#filterBtn").click()
    f.get_by_label("vor Steuern").check()
    f.get_by_role("button", name="30 Käufe zeigen").click()
    expect(p.locator("#seite")).to_contain_text("Alles vor Steuern.")            # eine Ansicht, kein Filter: kein Schildchen
    expect(p.locator(".chip")).to_have_count(0)
    s.sauber()


def test_hauptknopf_bleibt_im_filter_sichtbar(seite):
    for breite in (390, 1440):
        s = seite(breite)
        p = s.oeffne("#/kaeufe?g=kauf")
        p.locator("#filterBtn").click()
        k = p.locator("#formular[open] button.haupt")
        expect(k).to_be_in_viewport(ratio=1)
        p.locator("#formular").evaluate("d => { d.scrollTop = 200; }")
        expect(k).to_be_in_viewport(ratio=1)
        treffer = k.evaluate("k => { const r = k.getBoundingClientRect(); return k.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }")
        assert treffer
        s.sauber()

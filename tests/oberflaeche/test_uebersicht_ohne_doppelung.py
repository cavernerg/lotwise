"""Übersicht: jede Lage steht an einer Stelle, der Satz zum Vergleichsindex sagt, was er zeigt, Hinweise führen genau dorthin,
wo etwas zu tun ist, und die Aufteilung nennt fehlende Angaben beim Namen. Nur Musterdaten."""
import json
import re

from playwright.sync_api import expect


def test_jede_lage_steht_an_einer_stelle(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    p.locator("#cBeitrag .ub-fehlt").wait_for()
    text = p.locator("body").inner_text()
    # Fehlender Kaufpreis: nur die Zeile der Rechnung erklärt ihn; Gewinn, Dividenden, Verlauf und Gewinn je Papier nennen die Stücke
    assert len(re.findall(r"Kaufpreis\s+fehlt|fehlt der Kaufpreis|ohne Kaufpreis", text)) == 1, text
    expect(p.get_by_role("link", name="Kaufpreis eintragen")).to_have_count(1)
    assert len(re.findall(r"offen\.", text)) == 1, text                    # offene Fragen: ein Satz
    assert len(re.findall(r"Schlusskurse vom", text)) == 1
    expect(p.locator("#stand")).to_be_empty()                  # die Notizen neben der Rechnung sagen es schon
    p = s.oeffne("#/kaeufe?g=kauf")
    expect(p.locator("#stand")).to_contain_text("Noch kein Vergleich mit der Bank")   # auf den übrigen Seiten steht das Wichtigste in einer Zeile
    expect(p.locator("#stand")).not_to_contain_text("zu klären")           # diese Zahl steht schon am Menüpunkt
    expect(p.locator("#nav .zahl").first).to_be_visible()
    s.sauber()


def test_weniger_fragezeichen_am_handy(seite):
    s = seite(390)
    p = s.oeffne("#/uebersicht")
    s.aufklappen("#h-rechnung .k-knopf", "#h-beitrag .k-knopf")
    p.locator("#cBeitrag .name").first.wait_for()
    expect(p.locator("#seite button, #seite a", has_text=re.compile(r"^\s*\?\s*$"))).to_have_count(0)      # die Erklärung hängt am Wort selbst
    expect(p.locator("#rechnung")).to_contain_text("eingezahlt minus entnommen")         # die Zeilen erklären sich selbst
    expect(p.locator("#rechnung")).to_contain_text("der Papiere, die du noch hast")
    s.sauber()


def test_satz_zum_vergleichsindex(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    k = p.locator("#n-index")
    expect(k).to_contain_text(re.compile(r"[\d.]+ € (mehr|weniger) als mit dem Muster-Weltindex"))
    expect(k).to_contain_text("1 Kauf ohne Indexkurse zählt nicht im Vergleich.")
    expect(k).not_to_contain_text("zählen in beiden gleich")
    zeile = k.locator("p").last.evaluate("z => z.getBoundingClientRect().height / parseFloat(getComputedStyle(z).lineHeight)")
    assert zeile <= 7.5, zeile
    k.locator(".erkl .wort").first.focus()
    expect(p.locator("#erkl-blase")).to_contain_text("ohne Steuern und Kosten gerechnet")
    s.sauber()


def test_einstand_eintragen_oeffnet_genau_diesen_eingang(seite):
    s = seite()
    offen = [t for t in s.ersatz.echt("/api/depot")["tranchen"] if t["einstand_offen"]]
    assert len(offen) == 1
    p = s.oeffne("#/uebersicht")
    p.locator("#ohneKaufpreis a", has_text="Kaufpreis eintragen").click()
    expect(p).to_have_url(re.compile(rf"k={offen[0]['id']}\b"))
    p.locator("#kaufAuszug button", has_text="Kaufpreis eintragen").click()
    p.locator("#formular[open] input[name=einstand]").wait_for()
    s.sauber()


def test_geschaetzte_einstaende_zeigen_genau_diese_kaeufe(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    link = p.locator("#zahlenHinweise a", has_text="geschätzt")
    n = int(re.search(r"\d+", link.inner_text()).group())
    link.click()
    p.locator(".chip", has_text="geschätzt").wait_for()
    expect(p.locator("#seite tbody tr.klick")).to_have_count(n)
    expect(p.locator("#seite tbody tr.klick", has_text="geschätzt")).to_have_count(n)
    s.sauber()


def test_aufteilung_nennt_fehlende_angaben(seite):
    s = seite()

    def ohne_land(route):
        r = route.fetch()
        j = json.loads(r.text())
        for papier in j["papiere"].values():
            papier["land"] = None
        route.fulfill(status=200, headers={"Content-Type": "application/json", "ETag": '"x"'}, body=json.dumps(j))
    s.page.route(re.compile(r".*/api/depot$"), ohne_land)
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#cAuf")).to_contain_text("Ohne Angabe")
    expect(p.locator("#cAuf .name", has_text=re.compile("^–$"))).to_have_count(0)
    p.locator("#cAuf a", has_text="Angaben ergänzen").click()
    ziel = p.locator("#h-pap")
    ziel.wait_for()
    s.ruhig()
    expect(ziel).to_be_in_viewport()
    s.sauber()


def test_alle_belege_nennt_belegdatum_und_datei(seite):
    s = seite()
    dok = sorted(s.ersatz.echt("/api/dokumente")["dokumente"], key=lambda d: d["eingang"], reverse=True)[:6]
    s.page.route(re.compile(r".*/api/dokumente(\?.*)?$"), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(
        {"dokumente": [{**dok[0], "id": 990, "belegart": None, "zustand": "pruefung", "buchungen": [], "dateiname": "Schreiben ohne Namen.pdf",
                        "eingang": "2026-12-31T08:00:00Z", "belegdatum": "2026-03-02"}, *dok]})))
    s.page.route(re.compile(r".*/api/dokumente/990$"), lambda r: r.fulfill(status=200, content_type="application/json", body='{"extrakte": []}'))
    p = s.oeffne("#/belege?t=alle")
    zeile = p.locator("#seite tr", has_text="Schreiben ohne Namen.pdf")
    expect(zeile).to_contain_text("Schreiben ohne Namen.pdf")
    expect(zeile.locator("td").nth(0)).to_have_text("02.03.2026")            # der Eingang steht beschriftet im Menü der Zeile
    zeile.get_by_role("button", name="Neu lesen, löschen …: ").click()
    expect(zeile.locator(".bn-menue")).to_contain_text(re.compile(r"[Ee]ingelesen .*31\.12\.2026"))
    s.sauber()

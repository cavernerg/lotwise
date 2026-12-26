"""Ein gehaltenes Papier ohne jeden Kurs (GET /api/depot ohne Reihe in `kurse`) oder mit einer Reihe, die erst nach dem Kauf
beginnt: die Übersicht füllt trotzdem alle Diagramme und sagt, dass es zum Kaufpreis bewertet ist, und Papier- und
Kauf-Seite zeigen statt eines Fehlers einen Satz. Nur Musterdaten."""
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

ISIN = "ZZ00KRAN0005"
KAESTEN = ["#cVerlauf svg", "#cBeitrag .name", "#cErtrag svg", "#cAuf .name"]


def _depot(aendern):
    def route(r):
        j = json.loads(r.fetch().text())
        aendern(j)
        r.fulfill(status=200, headers={"Content-Type": "application/json", "ETag": '"x"'}, body=json.dumps(j))
    return route


def _ohne_reihe(j):
    del j["kurse"][ISIN]
    j["kursstand"].pop(ISIN, None)


def test_uebersicht_mit_papier_ohne_jeden_kurs(seite):
    s = seite()
    s.page.route(re.compile(r".*/api/depot$"), _depot(_ohne_reihe))
    p = s.oeffne("#/uebersicht")
    for k in KAESTEN:
        expect(p.locator(k).first).to_be_attached()
    expect(p.locator("#seite")).not_to_contain_text("ließ sich nicht anzeigen")
    s.aufklappen("#zahlenHinweise")
    zeile = p.locator(".ub-stand", has_text="ohne Kurs")
    expect(zeile).to_contain_text("Kranich")
    expect(zeile).to_contain_text("zum Kaufpreis bewertet")
    zeile.locator("a").click()
    expect(p.locator("h1")).to_contain_text("Kranich")
    expect(p.locator("#cKurs")).to_contain_text("noch keinen Kurs")
    p.locator("#seite tr.klick").first.click()
    expect(p.locator("#kaufAuszug")).to_be_visible()
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_wert_ohne_kurs_ist_als_annahme_gekennzeichnet(seite, breite):
    """Ohne Kurs steht als Wert der Kaufpreis da: Das steht dabei, und der Gewinn ist „–“, nicht 0,00 €. In beiden Ansichten, in der
    Summe, an der Auswahl, auf der Seite des Papiers, am Kauf, in der CSV-Datei und auf der Übersicht."""
    s = seite(breite)
    s.page.route(re.compile(r".*/api/depot$"), _depot(_ohne_reihe))
    for ansicht in ("#/kaeufe", "#/kaeufe?g=kauf"):
        p = s.oeffne(ansicht)
        zeilen = p.locator("#seite table.wp-tabelle tbody tr", has_text="Kranich")
        zeilen.first.wait_for()
        ohne = 0
        for z in zeilen.all():
            if "Kaufpreis, Kurs fehlt" in z.locator("td[data-sp=wert]").inner_text():
                ohne += 1
                expect(z.locator("td[data-sp=gewinn]")).to_have_text("–")
        assert ohne, zeilen.all_inner_texts()
        summe = p.locator("#seite tr.wp-summe")
        expect(summe).to_contain_text("davon zum Kaufpreis")
        expect(summe).to_contain_text("1 Papier ohne Kurs")
    with p.expect_download() as d:
        p.locator("#csvBtn").click()
    zeilen = Path(d.value.path()).read_text(encoding="utf-8-sig").splitlines()
    assert zeilen[0].endswith('"Hinweis"') and [z for z in zeilen if "Kranich" in z and z.endswith('"";"";"";"";"Kaufpreis, Kurs fehlt"')], zeilen
    p = s.oeffne(f"#/papier/{ISIN}")
    expect(p.locator("section[aria-labelledby=h-stand]")).to_contain_text("Kaufpreis, Kurs fehlt")
    expect(p.locator("section[aria-labelledby=h-stand] tr", has_text="Gewinn").last).to_contain_text("–")
    p.locator("#seite tr.klick").first.click()
    expect(p.locator("#kaufAuszug")).to_contain_text("den Gewinn kennt Lotwise nicht")
    expect(p.locator("#kaufAuszug").get_by_role("button", name="Kurs eintragen")).to_be_visible()
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#cBeitrag")).to_be_attached()
    s.sauber()


def test_reihe_beginnt_nach_dem_kauf(seite):
    erst = {}

    def spaet(j):
        t = min((t for t in j["tranchen"] if t["isin"] == ISIN), key=lambda t: t["datum"])
        i = next(i for i, d in enumerate(j["tage"]) if d >= t["datum"]) + 30
        j["kurse"][ISIN] = [None if n < i else k for n, k in enumerate(j["kurse"][ISIN])]
        erst["id"] = t["id"]
    s = seite()
    s.page.route(re.compile(r".*/api/depot$"), _depot(spaet))
    p = s.oeffne("#/uebersicht")
    for k in KAESTEN:
        expect(p.locator(k).first).to_be_attached()
    p = s.oeffne(f"#/kaeufe?k={erst['id']}")
    expect(p.locator("#cKauf svg")).to_be_attached()
    s.sauber()

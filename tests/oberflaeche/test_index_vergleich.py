"""Vergleich mit dem Index auf jeder Seite, wenn einem Kauf der Indexkurs fehlt: Übersicht, Käufe (einzeln, Gruppe, Summe, CSV),
Papier und Kauf sagen dasselbe. Zahlen von Hand: zwei Käufe für je 1.000 €, heute je 2.000 € wert, der Index blieb gleich,
nur der zweite Kauf hat einen Indexkurs. Der Unterschied ist 1.000 €, nicht 2.000 €. Nur erfundene Daten."""
import csv
import json
import re
from pathlib import Path

from playwright.sync_api import expect

ISIN = "ZZ00KRAN0005"


def _depot(zusatz=()):
    def route(r):
        j = json.loads(r.fetch().text())
        vorlage = next(t for t in j["tranchen"] if t["isin"] == ISIN)
        kauf = lambda nr, tag, einstand: {**vorlage, "id": nr, "datum": tag, "kaufdatum": tag, "stueck": 10, "stueck_orig": 10, "rest": 10, "faktor": 1.0,
                                          "einstand": einstand, "gebuehren": 0, "steuern": 0, "abgaenge": [], "ertraege": [], "herkunft": "kauf"}
        j["tranchen"] = [kauf(9001, "2017-01-02", 1000.0), kauf(9002, "2019-01-02", 1000.0), *[kauf(*z) for z in zusatz]]
        j["kurse"][ISIN] = [200.0] * len(j["tage"])
        j["index"] = {"Muster-Weltindex": [None if t < "2018-01-01" else 50.0 for t in j["tage"]]}
        r.fulfill(status=200, headers={"Content-Type": "application/json", "ETag": '"x"'}, body=json.dumps(j))
    return route


PUNKTE = re.compile(r"^1\.000\s€ mehr\s*\+\d+,\d Punkte$")                                         # Euro, darunter Prozentpunkte im Jahr


def test_unterschied_ueberall_nur_ueber_vergleichbare_kaeufe(seite):
    s = seite()
    s.page.route(re.compile(r".*/api/depot$"), _depot())
    p = s.oeffne("#/uebersicht")
    k = p.locator("#n-index")
    expect(k.locator(".ub-zahl")).to_have_text(re.compile(r"^1\.000\s€$"))
    expect(k).to_contain_text("mehr als mit dem Muster-Weltindex")
    expect(k).to_contain_text("1 Kauf ohne Indexkurse zählt nicht im Vergleich.")
    p = s.oeffne("#/kaeufe?g=kauf")
    expect(p.locator("table.t tr", has=p.locator("[data-k='9001']")).locator("td").last).to_have_text("–")
    expect(p.locator("table.t tr", has=p.locator("[data-k='9002']")).locator("td").last).to_have_text(PUNKTE)
    expect(p.locator("table.t tfoot tr:first-child td").last).to_have_text(PUNKTE)
    p = s.oeffne("#/kaeufe")
    expect(p.locator("table.t tr.gruppe td").last).to_have_text(PUNKTE)
    with p.expect_download() as d:
        p.get_by_role("button", name="Als CSV laden").click()
    zeilen = list(csv.reader(Path(d.value.path()).read_text(encoding="utf-8-sig").splitlines(), delimiter=";"))
    assert sorted(z[-2].lstrip("'") for z in zeilen[1:]) == ["", "1000", "1000"]             # Gruppe und ihre zwei Käufe; danach kommt nur noch der Hinweis
    p = s.oeffne(f"#/papier/{ISIN}")
    expect(p.locator("#standHeute .pa-notiz")).to_contain_text(re.compile(r"1\.000\s€ mehr als mit dem Muster-Weltindex.*hätte [+±]?0\s€ Gewinn gebracht"))
    p = s.oeffne("#/kaeufe?sel=9001,9002&k=auswahl")
    expect(p.locator("#kaufAuszug .ka-notiz")).to_contain_text(re.compile(
        r"1\.000\s€ mehr als mit dem Muster-Weltindex.*Nur 1 von 2 Käufen hat einen Indexkurs vom Kauftag; dieser brachte selbst \+1\.000\s€\."))
    s.sauber()


def test_csv_laesst_die_rendite_ohne_kaufpreis_leer(seite):
    """Ein Eingang mit Einstand 0 € hat keine Rendite (geteilt durch 0): in der Datei bleibt die Zelle leer statt 0."""
    s = seite()
    s.page.route(re.compile(r".*/api/depot$"), _depot([(9003, "2019-02-01", 0.0)]))
    p = s.oeffne("#/kaeufe?g=kauf")
    with p.expect_download() as d:
        p.get_by_role("button", name="Als CSV laden").click()
    kopf, *zeilen = csv.reader(Path(d.value.path()).read_text(encoding="utf-8-sig").splitlines(), delimiter=";")
    je_tag = {z[1]: z for z in zeilen}
    assert (je_tag["2019-02-01"][2], je_tag["2019-02-01"][5], je_tag["2019-02-01"][6]) == ("0", "2000", "")
    assert je_tag["2019-01-02"][6] == "100"
    s.sauber()

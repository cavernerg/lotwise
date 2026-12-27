"""Kauflisten: was eine Zeile sagt, ohne dass man die Spaltenköpfe braucht oder nachrechnen muss. Nur Musterdaten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.seiten import SEITEN

POLARSTERN = "ZZ00POLA0004"        # 1:4 geteilt, nachdem zwei der drei Käufe da waren
SCHMAL = pytest.mark.parametrize("breite", [390, 320])


@pytest.mark.parametrize("breite", [1440, 390])
def test_ein_split_steht_in_der_zeile(seite, breite):
    """„10 Stück gekauft, noch 20 da“ geht nur mit einem Split auf: Die Zeile nennt ihn, und das Wort erklärt sich."""
    s = seite(breite)
    p = s.oeffne("#/kaeufe?g=kauf&q=Polarstern")
    zeile = p.locator("#seite tbody tr", has_text="96,00")
    expect(zeile).to_contain_text(re.compile(r"10 Stück zu 96,00.USD, nach Split 40, noch 20 da"))
    expect(p.locator("#seite tbody .begriff[data-wort=split]").first).to_be_visible()
    expect(p.locator("#seite tbody tr", has_text="51,00")).not_to_contain_text("Split")      # nach dem Split gekauft
    p = s.oeffne(f"#/papier/{POLARSTERN}")
    zeile = p.locator(".pa-kaeufe tbody tr", has_text="96,00")
    expect(zeile).to_contain_text(re.compile(r"10 Stück zu 96,00.USD, nach Split 40, noch 20 da"))
    zeile.locator(".pa-kauf").click()
    expect(p.locator("#kaufAuszug .re")).to_contain_text(re.compile(r"10 Stück zu 96,00.USD und [\d,]+.€ Gebühren, nach Split 40\."))
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_einzelansicht_nennt_zuerst_das_papier(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe?g=kauf&q=Polarstern")
    zeile = p.locator("#seite tbody tr", has_text="96,00")
    expect(zeile.locator("a.wp-haupt")).to_have_text(re.compile("^Polarstern Software Inc\\."))
    expect(zeile.locator(".sub").first).to_contain_text(re.compile(r"^15\.01\.2019, 10 Stück"))
    zeile.locator("a.wp-haupt").click()
    expect(p.locator("#kaufAuszug .re")).to_be_visible()
    s.sauber()


@pytest.mark.parametrize("adresse", ["#/kaeufe", "#/kaeufe?g=kauf", "#/kaeufe?g=land", f"#/papier/{POLARSTERN}"])
def test_erste_spalte_hat_einen_namen(seite, adresse):
    s = seite()
    p = s.oeffne(adresse)
    expect(p.locator("#seite table:has([data-sp=gewinn]) thead th[scope=col]:not(.wahl):not(.n)")).to_have_count(1)
    expect(p.locator("#seite table:has([data-sp=gewinn]) thead th[scope=col]:not(.wahl):not(.n) button")).to_have_count(1)
    if adresse.endswith("kauf"):          # nach dem Tag sortieren geht weiter, über die Leiste
        p.get_by_label("Sortieren", exact=True).select_option(label="Nach Kaufdatum")
        s.ruhig()                         # die neue Reihenfolge steht erst nach dem Wechsel der Adresse da
        tage = [re.search(r"(\d\d)\.(\d\d)\.(\d{4})", t).group(3, 2, 1) for t in p.locator("#seite tbody tr:not(.offen-z) th .sub").all_inner_texts()]
        assert tage == sorted(tage, reverse=True) and len(tage) > 20
    s.sauber()


def test_filter_zaehlt_die_schildchen(seite):
    s = seite()
    for f, n in (("land=Deutschland~USA", 2), ("land=Deutschland", 1)):
        p = s.oeffne("#/kaeufe")
        werte = f.split("=")[1].split("~")
        p.locator("#filterBtn").click()
        for w in werte:
            p.locator(f"dialog[open] input[name=land][value='{w}']").check()
        if n == 2:
            p.locator("dialog[open] input[name=div]").uncheck()
            n = 3
        p.locator("dialog[open] .fuss .haupt").click()
        expect(p.locator("#seite .chip")).to_have_count(n)
        expect(p.locator("#filterBtn")).to_have_text(f"Filter, {n} aktiv")
    p.locator("#suche").fill("AG")
    expect(p.locator("#seite .chip")).to_have_count(2)
    expect(p.locator("#filterBtn")).to_have_text("Filter, 2 aktiv")
    s.sauber()


def test_davon_im_gewinn_gezaehlt_ist_erklaert(seite):
    s = seite()
    p = s.oeffne("#/kaeufe")
    wort = p.locator("tfoot .erkl .wort", has_text="davon im Gewinn gezählt").first
    wort.hover()
    expect(p.locator("#erkl-blase")).to_contain_text("ohne Kaufpreis")
    s.sauber()


MEHR = re.compile(r"[\d.]+\s€ (mehr|weniger)")


def test_index_ein_satz_der_sagt_wer_vorn_liegt(seite):
    """Überall „1.087 € mehr als mit dem <Index>“; in der Tabelle steht an jeder Zahl, was sie ist."""
    s = seite()
    satz = re.compile(r"[\d.]+\s€ (mehr|weniger) als mit dem Muster-Weltindex")
    p = s.oeffne("#/uebersicht")
    expect(p.locator("#n-index")).to_contain_text(satz)
    p = s.oeffne("#/kaeufe")
    for zelle in p.locator("#seite tbody [data-sp=idx], #seite tfoot [data-sp=idx]").all():
        t = zelle.inner_text().strip()
        assert t in ("–", "") or (MEHR.match(t) and all("Punkte" in z for z in t.split("\n")[1:] if z.strip())), t
    p = s.oeffne(f"#/papier/{POLARSTERN}")
    expect(p.locator("#standHeute .pa-notiz")).to_contain_text(satz)
    summe = p.locator(".pa-kaeufe tfoot [data-sp=idx]").inner_text()
    assert MEHR.match(summe)[0] in p.locator("#standHeute .pa-notiz").inner_text()
    p.locator(".pa-kauf").first.click()
    expect(p.locator("#kaufAuszug .ka-notiz")).to_contain_text(satz)
    s.sauber()
    h = seite(390)
    p = h.oeffne(f"#/papier/{POLARSTERN}")
    expect(p.locator(".pa-kaeufe tfoot [data-sp=gewinn]")).to_contain_text(re.compile(r"[\d.]+\s€ (mehr|weniger) als mit dem Index"))
    h.sauber()


# Beträge in Tabellen, die am Handy zu Zeilen werden: ohne Spaltenkopf muss ein Wort danebenstehen (data-wort davor oder im Text der Zelle)
OHNE_WORT = """() => [...document.querySelectorAll('#seite .t.schmal:not(.t-abgl,.fr-belege) > :is(tbody,tfoot) > tr:not(.auszug) > td')].filter(e => e.checkVisibility() && /\\d[,.]\\d/.test(e.textContent)
    && !/^\\d\\d\\.\\d\\d\\.\\d{4}/.test(e.textContent.trim())).filter(e => { const vor = getComputedStyle(e, '::before').content;
  return !/\\p{L}{2,}/u.test(vor) && !/^\\p{L}{2,}/u.test(e.textContent.trim()); }).map(e => e.closest('table').className + ': ' + e.textContent).slice(0, 3)"""


@pytest.mark.frist(600)
@SCHMAL
def test_jede_zahl_hat_am_handy_ihr_wort(seite_konto, breite):
    s, maengel = seite_konto(breite), []
    for name, adresse in {**SEITEN, "filter": "#/kaeufe?g=kauf&f=land:USA", "monate": "#/umsaetze?uf=a%3Dmonate"}.items():
        p = s.oeffne(adresse)
        if fund := p.evaluate(OHNE_WORT):
            maengel.append(f"{name}: {fund}")
    assert not maengel, "\n".join(maengel)
    p = s.oeffne("#/kaeufe")
    worte = p.locator("#seite tbody tr").first.evaluate("z => [...z.querySelectorAll('td')].filter(e => e.checkVisibility()).map(e => getComputedStyle(e, '::before').content)")
    assert [w.strip('" ') for w in worte] == ["Wert", "Gewinn"]
    s.sauber()


@SCHMAL
def test_wort_vor_der_summe_passt_zur_zeile(seite, breite):
    """„Gewinn“ steht nur vor einem Gewinn, nicht vor Steuern und Entgelten."""
    s = seite(breite)
    p = s.oeffne("#/kaeufe")
    wort = "e => getComputedStyle(e, '::before').content.replaceAll('\"', '').trim()"
    assert p.locator("#seite tr.ohne-papier td[data-sp=gewinn]").evaluate(wort) == "Betrag"
    assert p.locator("#seite tr.gesamt td[data-sp=gewinn]").evaluate(wort) == "Gewinn"
    s.sauber()

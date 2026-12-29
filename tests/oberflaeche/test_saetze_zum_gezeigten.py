"""Sätze und Zahlen zu dem, was gerade gezeigt wird: geschätzte Kaufpreise und der Vergleich mit der Bank je Depot und Filter; ein Wort für
den fehlenden Beleg, Steuern überall mit Minus, Gewinn und Verlust in den Rechnungen auch an der Farbe. Nur erfundene Daten."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.test_kauf_im_blatt import cent
from tests.oberflaeche.test_zwei_depots_echt import _laden, zwei  # noqa: F401  (Fixture)

WELT = "ZZ00WELT0001"


def _geschaetzt(p):
    """Die Zahl im Satz zu geschätzten Kaufpreisen; 0, wenn er fehlt."""
    p.locator(".ub-notizen").wait_for()
    link = p.locator("#zahlenHinweise a", has_text="geschätzt")
    return int(re.search(r"\d+", link.text_content()).group()) if link.count() else 0


@pytest.mark.frist(600)
def test_saetze_zaehlen_nur_das_gezeigte_depot(zwei):  # noqa: F811
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz())
    namen = {d["id"]: d["name"] for d in s.ersatz.echt("/api/depots")["depots"]}
    eigen, zweit = namen["eigen"], namen["zweit"]
    p = s.oeffne("#/uebersicht")
    bank = p.locator("#n-bank")
    expect(p.locator("#zahlenHinweise #n-bank")).to_have_count(1)           # ein Depot ohne Vergleich ist ein Hinweis
    expect(bank).to_contain_text(f"Papiere im Depot „{zweit}“ stimmen mit dem Depotauszug der Bank vom 31.03.2026 überein.", use_inner_text=True)
    expect(bank).to_contain_text(f"Das Depot „{eigen}“ ist noch nicht verglichen.")
    alle = _geschaetzt(p)
    assert alle > 0
    p = s.oeffne("#/uebersicht?f=depot:zweit")
    expect(bank).to_contain_text("Papiere stimmen mit dem Depotauszug")
    expect(p.locator("#zahlenHinweise #n-bank")).to_have_count(0)           # alles verglichen: ein Ergebnis, kein Hinweis
    expect(bank).not_to_contain_text(eigen)
    assert _geschaetzt(p) == 0
    p = s.oeffne("#/uebersicht?f=depot:eigen")
    expect(bank).to_have_text(re.compile("^Noch kein Vergleich mit der Bank"))
    assert _geschaetzt(p) == alle
    s.sauber()


def test_geschaetzte_kaufpreise_je_filter_und_zeitraum(seite):
    s = seite()
    ts = s.ersatz.echt("/api/depot")["tranchen"]
    isins = sorted({t["isin"] for t in ts})
    alle = _geschaetzt(s.oeffne("#/uebersicht"))
    zahlen = {}
    for isin in isins:
        name = s.ersatz.echt("/api/depot")["papiere"][isin]["name"]
        p = s.oeffne(f"#/uebersicht?q={isin}")
        zahlen[isin] = _geschaetzt(p)
        assert not p.locator("#n-bank").count(), name                        # der Auszug vergleicht das ganze Depot, nicht ein Papier
    assert sum(zahlen.values()) == alle > max(zahlen.values())
    # der Link führt zu genau diesen Käufen
    isin = max(zahlen, key=zahlen.get)
    p = s.oeffne(f"#/uebersicht?q={isin}")
    p.locator("#zahlenHinweise a", has_text="geschätzt").click()
    expect(p.locator("#seite tbody tr.klick")).to_have_count(zahlen[isin])
    s.sauber()


def test_ein_wort_fuer_den_fehlenden_beleg(seite):
    s = seite()
    for adresse in ("#/kaeufe?g=kauf", "#/papier/" + WELT, "#/ertraege"):
        p = s.oeffne(adresse)
        assert "ohne Beleg" not in p.locator("#seite").inner_text(), adresse
    t = next(t for t in s.ersatz.echt("/api/depot")["tranchen"] if t["ohne_beleg"])
    p = s.oeffne(f"#/papier/{t['isin']}?k={t['id']}")
    assert p.locator("#seite mark", has_text="Beleg fehlt").count() >= 2                                 # in der Zeile und in der Rechnung darunter
    assert "ohne Beleg" not in p.locator("#seite").inner_text()
    # vermerkt, dass keiner kommt: nicht mehr gelb und ein anderes Wort
    p.locator("#kaufAuszug").get_by_role("button", name="Es gibt keinen Beleg").click()
    expect(p.locator("#kaufAuszug")).to_contain_text("Du hast vermerkt, dass kein Beleg kommt.")
    expect(p.locator(f"#kauf-{t['id']}, .pa-kauf[aria-expanded=true]").first.locator("xpath=ancestor::tr")).to_contain_text("kein Beleg")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_steuern_auf_beiden_seiten_mit_minus(seite, breite):
    s = seite(breite)
    e = next(x for t in s.ersatz.echt("/api/depot")["tranchen"] if t["isin"] == WELT for x in t["ertraege"] if x["brutto"] - x["netto"] > 0.01)
    tag = "{2}.{1}.{0}".format(*e["datum"].split("-"))
    p = s.oeffne("#/papier/" + WELT)
    if breite < 500:
        s.aufklappen("#h-pe .k-knopf")
    auf = p.locator("#alleErtraege")
    if auf.count():
        auf.click()
        s.ruhig()
    zeile = p.locator("tr", has=p.locator("th", has_text=tag)).last
    text = zeile.inner_text() if breite < 500 else zeile.locator("td").nth(2).inner_text()
    assert "−" in text, text
    if breite > 500:
        for t in p.locator("table.t.schmal").all():
            spalten = t.locator("thead th").all_inner_texts()
            for z in t.locator("tbody tr, tfoot tr").all():
                werte = dict(zip(spalten, z.locator("th, td").all_inner_texts()))
                if "€" in werte.get("Ausgezahlt", "") and "€" in werte["Vor Steuern"]:
                    vor = [cent(b) for b in re.findall(r"[\d.,]+\s€", werte["Vor Steuern"])]                 # darunter stehen die Gebühren
                    assert abs(vor[0] - sum(vor[1:]) + cent(werte["Steuern"]) - cent(werte["Ausgezahlt"])) <= 1, werte      # geht auf, auch die Summe
    s.sauber()


PLATZWECHSEL = {"ertraege": ("Steuern", "Spesen"), "papier": ("Kaufpreis", "Kaufpreise", "Erhalten und gezahlt")}


@pytest.mark.parametrize("adresse", ["#/uebersicht", "#/ertraege", "#/papier/" + WELT, "#/papier/ZZ00KRAN0005"])
def test_gewinn_und_verlust_in_der_rechnung_an_der_farbe(seite, adresse):
    s = seite()
    p = s.oeffne(adresse)
    p.locator("table.re").first.wait_for()
    # [Text, Farbe, Farbe von Tinte, Kuli, Rot] je Betrag, der ein Vorzeichen trägt
    zeilen = p.evaluate("""() => { const c = v => { const e = document.createElement('i'); e.className = v; document.body.append(e); const f = getComputedStyle(e).color; e.remove(); return f; };
      return [...document.querySelectorAll('table.re td.n')].map(td => { const x = [...td.querySelectorAll('*')].pop() || td; const t = td.querySelector('.pos,.neg');
        return [td.innerText.trim(), getComputedStyle(t || td).color, c('pos'), c('neg'), !!td.querySelector('.offen'), td.closest('tr').querySelector('th').innerText.split('\\n')[0]]; }); }""")
    farbig = 0
    for text, farbe, blau, rot, offen, name in zeilen:
        if name in PLATZWECHSEL.get(adresse.split("/")[1], ()):
            assert farbe not in (blau, rot), (name, text)            # Geld, das nur den Platz wechselt
        elif text.startswith("+") and farbe != zeilen[0][1]:
            assert farbe == blau, text
            farbig += 1
        elif text.startswith("−"):
            assert farbe == rot, text
            farbig += 1
        elif not text.startswith("+"):
            assert farbe not in (blau, rot), text
    assert farbig or adresse == "#/ertraege", zeilen
    s.sauber()

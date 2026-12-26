"""Zusammengefasste Fragen: eine Bestandsfrage für mehrere Stichtage gleicher Ursache und eine gemeinsame Überverkauf-Frage
für mehrere Belege; die betroffenen Stichtage bzw. Belege stehen zugeklappt dabei."""
import re

from playwright.sync_api import expect

from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import bestandsbericht, datei


def _verkauf(beleg, tag):
    return M.pdf(M.abrechnung(titel="Verkauf", name=("KRANICH LOGISTIK AG",), wkn="ZZKRAN", isin="ZZ00KRAN0005", stueck="5000", kurs="20,00",
                              schluss=f"{tag} / 10:00", geld=(("Kurswert", "EUR", "100.000,00"),), ende=(("Gutschrift", "EUR", "100.000,00"),),
                              beleg=beleg, datum="3. November 2026", valuta="05.11.2026"))


def test_stichtage_und_belege_zugeklappt(seite):
    s = seite()
    p = s.page
    depot = s.ersatz.echt("/api/depot")
    s.oeffne("#/belege")
    p.set_input_files("#datei", files=[datei("Bericht 30.06.2026.pdf", bestandsbericht(depot, "2026-06-30", mehr={"ZZ00LIND0009": 40})),
                                       datei("Bericht 30.09.2026.pdf", bestandsbericht(depot, "2026-09-30", mehr={"ZZ00LIND0009": 40})),
                                       datei("Verkauf 1.pdf", _verkauf("4711000101 / 000101", "02.11.2026")),
                                       datei("Verkauf 2.pdf", _verkauf("4711000102 / 000102", "03.11.2026"))])
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=180000)
    s.ruhig(timeout=180000)
    pp = s.ersatz.echt("/api/pruefliste")["pruefpunkte"]
    bestand = next(x for x in pp if (x["daten"] or {}).get("anzahl", 0) > 1 and (x["daten"] or {}).get("stichtage"))
    ueber = next(x for x in pp if x["unterart"] == "ueberverkauf")
    assert ueber["daten"]["anzahl"] == 2
    s.oeffne(f"#/belege?p={bestand['id']}")
    s.aufklappen("#einzelheiten")
    auf = p.locator("#pfall details.betroffen")
    expect(auf.locator("summary")).to_contain_text("Betrifft 2 Depotauszüge, 30.06.2026 bis 30.09.2026")
    expect(auf.locator("li")).to_have_count(0)                                       # zugeklappt
    auf.locator("summary").click()
    expect(auf.locator("li")).to_have_count(2)
    s.oeffne(f"#/belege?p={ueber['id']}")
    expect(p.locator("#pfall .fr-wozu")).to_contain_text("Kranich")                  # Papier über dem Titel
    s.aufklappen("#einzelheiten")
    auf.locator("summary", has_text="Betrifft 2 Belege").click()
    expect(auf.locator("li")).to_have_count(2)
    expect(auf.locator("li").first).to_contain_text(re.compile(r"Verkauf \d\.pdf"))
    s.foto("ueberverkauf-belege", ganz=False)
    s.sauber()

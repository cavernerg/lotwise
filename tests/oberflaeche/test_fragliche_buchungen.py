"""Fragliche vorhandene Buchungen aus der Neuprüfung in der Prüfliste: verständlicher Satz, was gebucht ist, die Wege zum Bestätigen
und Berichtigen. Erfundene Belege, die Antworten kommen vom Server (Zweitdepot)."""
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from lotwise.einlesen import nachpruefung
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.conftest import unterwegs
from tests.oberflaeche.test_zwei_depots_echt import _frage, _gebucht, _laden, zwei  # noqa: F401  (Fixture)

pytestmark = pytest.mark.frist(600)
LIND = "ZZ00LIND0009"


def _schritt(env):
    con = db.oeffnen(ms.datenbank(env))
    try:
        db.schreibe(con, nachpruefung.fragliche_buchungen)
    finally:
        con.close()


@pytest.fixture
def gutschrift(zwei):  # noqa: F811
    """Gutschrift ohne Art, mit einem Klick als Kapitalrückzahlung gebucht; dann die Neuprüfung."""
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.auszug_juli(Z.KAPITAL))
    s.oeffne("#/belege")
    p = _frage(s, art="kapitalmassnahme", unterart="konto")
    s.page.evaluate("""async ([id, buchung]) => { const { sende } = await import('/js/api.js');
        await sende('/api/pruefliste/' + id, { antwort: 'andere_art', werte: { buchung } }); }""",
                    [p["id"], {"art": "kapitalrueckzahlung", "isin": LIND, "datum": "2026-07-14", "netto": 6}])
    assert [d for d, _ in _gebucht(s, "kapitalrueckzahlung", LIND)] == ["zweit"]
    _schritt(s.env)
    return s, _frage(s, unterart="gutschrift_pruefen")


def test_gutschrift_ohne_art_als_dividende_berichtigen(gutschrift):
    s, f = gutschrift
    page = s.oeffne("#/belege?t=pruefen")
    expect(page.locator("#seite")).to_contain_text("Wofür war diese Gutschrift?")
    page = s.oeffne(f"#/belege?t=pruefen&p={f['id']}")
    fall = page.locator("#pfall")
    expect(fall).to_contain_text("Diese Gutschrift ist als Kapitalrückzahlung gebucht; die Bank nennt keine Art. Stimmt die Buchung?")
    expect(fall.locator(".fr-eintrag table")).to_have_count(1)
    expect(fall.locator(".fr-eintrag table")).to_contain_text(re.compile(r"Kapitalrückzahlung.*6,00", re.S))
    expect(fall.locator("button.haupt")).to_have_count(0)                                             # das weiß nur der Nutzer
    expect(fall.locator("[data-antwort=stimmt]")).to_have_text("6,00 € als Kapitalrückzahlung behalten")
    assert not re.search(r"gutschrift_pruefen|zuruecknehmen|andere_art", fall.inner_text())
    s.foto("fragliche-buchung", ganz=False)
    fall.locator("button", has_text="Andere Art wählen").click()
    expect(page.locator("#formular select[name=art]")).to_have_value("dividende")
    page.locator("#formular button[type=submit]").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    expect(page.locator("#toast button")).to_have_count(0)                     # Rückgängig ginge nur halb (alte Buchung und neue)
    assert _gebucht(s, "kapitalrueckzahlung", LIND) == [] and [b["netto"] for d, b in _gebucht(s, "dividende", LIND) if d == "zweit"] == [6]
    s.sauber()


def test_speichern_wartet_auf_die_depotliste(gutschrift):
    """Wer speichert, bevor die Depots geladen sind, las „Wähl das Depot aus“, obwohl das Depot der Frage gleich danach dastand."""
    s, f = gutschrift
    page = s.oeffne(f"#/belege?t=pruefen&p={f['id']}")
    knopf = page.locator("#pfall button", has_text="Andere Art wählen")
    knopf.wait_for()
    s.ruhig()
    wartend = []
    page.route(re.compile(r"/api/depots(\?|$)"), lambda r: wartend.append(r))
    knopf.click()
    expect(page.locator("#formular select[name=art]")).to_have_value("dividende")
    page.locator("#formular button[type=submit]").click()
    unterwegs(page, wartend)                                                   # die Depotliste wird neu geholt
    page.wait_for_timeout(300)
    expect(page.locator("#formular")).not_to_contain_text("Wähl das Depot aus")
    for r in wartend:
        r.continue_()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [x["netto"] for d, x in _gebucht(s, "dividende", LIND) if d == "zweit"] == [6]
    s.sauber()


def test_stimmt_so_erledigt_die_frage(gutschrift):
    s, f = gutschrift
    page = s.oeffne(f"#/belege?t=pruefen&p={f['id']}")
    page.locator("#pfall button", has_text="Als Kapitalrückzahlung behalten").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert len(_gebucht(s, "kapitalrueckzahlung", LIND)) == 1
    _schritt(s.env)
    assert not [p for p in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if p["unterart"] == "gutschrift_pruefen"]
    s.sauber()


def test_anrecht_einem_anderen_papier_zuordnen(zwei):  # noqa: F811
    s = zwei
    con = sqlite3.connect(ms.datenbank(s.env))
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) SELECT 'ZZ00SPIT0007', 'anrecht', id FROM papier WHERE isin = ?", (LIND,))
    con.commit(); con.close()
    pid = Z.frage(s.env, "kapitalmassnahme", "anrecht_pruefen", isin=LIND, text="Der Name stimmt nur im ersten Wort überein. Stimmt die Zuordnung?",
                  daten={"buchungen": [], "zeilen": [], "kennung": "ZZ00SPIT0007", "name": "LINDENHOF HOLZ AG ANR.", "stueck": None})
    page = s.oeffne(f"#/belege?t=pruefen&p={pid}")
    fall = page.locator("#pfall")
    expect(fall.locator(".fr-eintrag")).to_contain_text(re.compile("Zugeordnet zu.*Lindenhof Immobilien AG", re.S))
    fall.locator("button", has_text="Anderes Papier wählen").click()               # erst das Feld, dann der Klick zum Speichern
    expect(fall.locator("input[name=isin]")).to_be_focused()
    expect(page.locator("#rechtPapierListe li")).to_have_count(0)                  # die Trefferliste kommt erst beim Tippen
    fall.locator("button", has_text="Diesem Papier zuordnen").click()             # ohne Auswahl: ein Satz, nichts geschieht
    expect(fall.locator(".fehlerband")).to_be_visible()
    fall.locator("input[name=isin]").fill("Kranich")
    page.locator("#rechtPapierListe li[data-isin=ZZ00KRAN0005]").click()
    fall.locator("button", has_text="Diesem Papier zuordnen").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    con = sqlite3.connect(ms.datenbank(s.env))
    assert con.execute("SELECT p.isin FROM papier_kennung k JOIN papier p ON p.id = k.papier_id WHERE k.kennung = 'ZZ00SPIT0007'").fetchall() == [("ZZ00KRAN0005",)]
    con.close()
    s.sauber(erlaubt=("422",))

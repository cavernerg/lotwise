"""Zwei Depots, erfundene Belege, Vorschläge vom Server: je ein Antwortweg bis zur Buchung im richtigen Depot. Nichts wird
im Browser nachgestellt (keine abgefangenen Antworten). Nur erfundene Daten (Zweitdepot 999 9999999 02)."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_ablaeufe import hochladen

pytestmark = pytest.mark.frist(600)


@pytest.fixture
def zwei(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    Z.einrichten(env)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        s.env = env
        try:
            yield s
        finally:
            s.schliessen()


def _laden(s, *belege):
    hochladen(s, *[datei(f"Zweitdepot {i}.pdf", b) for i, b in enumerate(belege, 1)])


def _frage(s, **wo):
    ps = [p for p in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if all(p.get(k) == v for k, v in wo.items())]
    assert len(ps) == 1, (wo, [(p["art"], p["unterart"], p["isin"]) for p in ps])
    return ps[0]


def _vorschlag(s, p):
    page = s.oeffne(f"#/belege?t=pruefen&p={p['id']}")
    page.locator(".vorschlaege .vorschlag").first.wait_for(state="attached")
    if page.locator("#trotzdem-jetzt").count():                                          # wartet von selbst: antworten geht trotzdem
        s.aufklappen("#trotzdem-jetzt")
    if page.locator("#pfall input[name=was-war-es]").count():                            # gleichwertige Antworten: erst die Art wählen
        page.locator("#pfall input[name=was-war-es]").first.check()
    expect(page.locator(".vorschlaege .vorschlag:visible").first).to_be_visible()
    return page


def _gebucht(s, art, isin):
    return [(b["depot"], b) for b in s.ersatz.echt(f"/api/buchungen?isin={isin}")["buchungen"] if b["art"] == art]


def test_split_aus_dem_abgleich(zwei):
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni())
    p = _frage(s, art="bestand_abweichung", isin="ZZ00KRAN0005")
    assert p["depot"] == "zweit"
    page = _vorschlag(s, p)
    v = page.locator(".vorschlaege .vorschlag").first
    expect(v.locator("input[name=verh_z]")).to_have_value("4")
    v.locator("button", has_text="(Tag geschätzt) eintragen").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [d for d, _ in _gebucht(s, "split", "ZZ00KRAN0005")] == ["zweit"]
    s.sauber()


def test_eingang_zum_boersenwert(zwei):
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni())
    page = _vorschlag(s, _frage(s, art="eingang_ohne_beleg", isin="ZZ00LIND0009"))
    # 10 → 15 passt auch zu Gratisaktien 3:2: beides steht gleichrangig da, kein Hauptknopf, kein „Trotzdem“
    expect(page.locator(".vorschlaege h4").first).to_have_text("Gratisaktien oder Split im Verhältnis 3:2")
    expect(page.locator(".vorschlaege button.haupt")).to_have_count(0)
    expect(page.locator(".vorschlaege button", has_text="Trotzdem")).to_have_count(0)
    page.get_by_role("radio", name=re.compile("Börsenwert")).check()
    page.locator(".vorschlaege button:visible", has_text="geschätzt) eintragen").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    b = _gebucht(s, "einlieferung", "ZZ00LIND0009")
    assert [(d, x["stueck"], x["einstand_quelle"]) for d, x in b if d == "zweit"] == [("zweit", 5, "marktwert")]
    s.sauber()


def test_abspaltung_mit_mutterpapier(zwei):
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni(), Z.auszug_juli(Z.KAPITAL), Z.bericht_september())
    page = _vorschlag(s, _frage(s, art="eingang_ohne_beleg", isin="ZZ00MOEN0006"))
    v = page.locator(".vorschlaege .vorschlag", has_text="Abspaltung").first
    v.locator("button").click()
    expect(page.locator("#pfall .fehlerband")).to_contain_text("Wähl das Gegenpapier (Mutterpapier) aus.")
    v.locator("input[name=gegen_isin]").fill("Kranich")
    v.locator("[role=option]", has_text="Kranich").first.dispatch_event("mousedown")
    v.locator("button").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    b = [x for d, x in _gebucht(s, "abspaltung", "ZZ00MOEN0006") if d == "zweit"]
    assert len(b) == 1 and b[0]["stueck"] == 30 and b[0]["gegen_isin"] == "ZZ00KRAN0005"
    s.sauber()


def test_wie_vorschlag_bei_kontoauszug_frage(zwei):
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.auszug_juli(Z.KAPITAL_ENTGELT))
    page = _vorschlag(s, _frage(s, art="kapitalmassnahme", unterart="konto"))
    expect(page.locator(".vorschlaege .vorschlag")).to_have_count(1)
    expect(page.locator(".vorschlaege .vorschlag .vorschlag-was").first).to_contain_text("6,00")   # bucht: was der Server anlegt
    page.locator(".vorschlaege .vorschlag button").first.click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [d for d, _ in _gebucht(s, "gebuehr", "ZZ00LIND0009")] == ["zweit"]
    s.sauber()


def test_gutschrift_ohne_erkannte_art_ist_eine_auswahl(zwei):
    """Der Auszug nennt die Art nicht: drei Möglichkeiten zur Wahl, kein Hauptknopf, kein „Wie Vorschlag buchen“."""
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.auszug_juli(Z.KAPITAL))
    page = _vorschlag(s, _frage(s, art="kapitalmassnahme", unterart="konto"))
    expect(page.locator(".vorschlaege .vorschlag h4")).to_have_text(
        ["Kapitalrückzahlung (Stücke bleiben)", "Dividende oder Ausschüttung (Stücke bleiben)", "Barabfindung (Stücke gehen ab)"])
    expect(page.locator(".vorschlaege button.haupt")).to_have_count(0)
    page.locator(".andere-angaben summary").first.click()
    expect(page.locator("#pfall button", has_text="Wie Vorschlag buchen")).to_have_count(0)
    expect(page.locator(".vorschlaege .vorschlag:visible")).to_have_count(3)
    page.locator(".vorschlaege .vorschlag", has_text="Barabfindung").locator("button").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [(d, x["stueck"], x["netto"]) for d, x in _gebucht(s, "verkauf", "ZZ00LIND0009")] == [("zweit", 10, 6)]
    s.sauber()


def test_kontozeile_mit_abweichendem_betrag_gehoert_zur_buchung(zwei):
    """Die Belegnummer passt, der Betrag weicht ab: Der Betrag der Buchung bleibt, die Zeile gehört zu ihr, kein zweiter Kauf."""
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.auszug((Z.KAUFZEILE,), "01.01.2026", "31.01.2026", "31. Januar 2026", "1"))
    page = s.oeffne(f"#/belege?t=pruefen&p={_frage(s, art='eingang_ohne_beleg', unterart='betrag')['id']}")
    expect(page.locator("#pfall .fr-eintrag")).to_contain_text("06.01.2026")
    expect(page.locator("#pfall [data-antwort=gehoert_zu]")).to_have_text("209,90 € behalten")
    page.locator("#pfall [data-antwort=gehoert_zu]").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [d for d, _ in _gebucht(s, "kauf", "ZZ00LIND0009") if d == "zweit"] == ["zweit"]
    s.sauber()


def test_dividende_auf_ein_anrecht(zwei):
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.dividende_anrecht())
    page = s.oeffne("#/belege?pa=papiere")                                              # ein Papier: die Frage selbst, kein Sammelfenster
    expect(page.locator("#h-frage")).to_have_text("Welches Papier ist das?")
    page.locator(".vorschlaege .vorschlag button").first.click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    s.ruhig(timeout=60000)
    # mit dem Stammpapier im Bestand bucht sich die erste Dividende von selbst am Stammpapier im Zweitdepot
    assert [(d, x["datum"]) for d, x in _gebucht(s, "dividende", "ZZ00LIND0009") if d == "zweit"] == [("zweit", "2026-08-10")]
    # mehr Anrechte als Bestand: die Frage wartet auf den Zugang; „So eintragen“ trägt trotzdem ein, und zwar am Stammpapier
    _laden(s, Z.dividende_anrecht("10.09.2026", "05.09.2026", "11. September 2026", stueck="15"))
    p = _frage(s, unterart="anrecht_dividende")
    assert p["depot"] == "zweit"
    page = s.oeffne(f"#/belege?t=pruefen&p={p['id']}")
    expect(page.locator(".pbereich[data-bereich=wartend]")).to_be_visible()
    expect(page.locator("#h-frage")).not_to_contain_text("Devisenkurs")                  # Euro-Dividende: kein Devisenkurs
    expect(page.locator("#wartetAuf")).to_contain_text("Du musst nichts tun.")
    s.aufklappen("#trotzdem-jetzt")
    page.locator(".vorschlaege .vorschlag", has_text="Dividende der Aktie").locator("button").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [x["datum"] for d, x in _gebucht(s, "dividende", "ZZ00LIND0009") if d == "zweit"] == ["2026-08-10", "2026-09-10"]
    s.sauber(erlaubt=("Failed to load resource",))     # das Papierfenster fragt GET /api/papiere/<Kennung>: 404 = noch nicht angelegt


def test_nicht_eindeutiges_depot(zwei):
    """Quellensteuer-Erstattung zu Kranich ohne Depotnummer, Kranich liegt in beiden Depots: die Frage nennt kein Depot,
    die Oberfläche lässt wählen und bucht im gewählten."""
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.auszug_juli(Z.ERSTATTUNG))
    p = _frage(s, art="eingang_ohne_beleg", unterart="ohne_depot")
    assert p["depot"] is None and p["depot_hinweis"]
    page = _vorschlag(s, p)
    depot = page.locator(".vorschlaege select[name=depot]")
    expect(depot).to_have_value("")
    expect(page.locator(".vorschlaege")).to_contain_text("Welches Depot es ist, steht nicht fest: ")
    knopf = page.locator(".vorschlaege .vorschlag button").first
    expect(knopf).to_be_disabled()
    expect(page.locator(".vorschlaege .vorschlag").first).to_contain_text("Wähl zuerst ein Depot.")
    depot.select_option("zweit")
    expect(knopf).to_have_text(re.compile("^Erstattung über .* in „Zweitdepot“ eintragen$"))
    page.locator(".vorschlaege .vorschlag button").first.click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    b = [b for b in s.ersatz.echt("/api/buchungen?isin=ZZ00KRAN0005")["buchungen"] if b["datum"] == "2026-07-20"]
    assert [x["depot"] for x in b] == ["zweit"]
    s.sauber()


# Neue Vorschlagsarten des Servers (Splitfrage, Recht/Spitze, Lücke, Kontozeile mit fehlendem Papier, Wahldividende,
# Börsenwert laut Depotauszug), je ein Weg gegen den echten Server


def _split_fragen(s):
    """Die Splitmeldungen des Kurslaufs (Yahoo) wie dieser sie anlegt: Kranich 4:1 (Bank bestätigt), Lindenhof 2:1 (nicht)."""
    import json
    import sqlite3
    con = sqlite3.connect(ms.datenbank(s.env))
    for isin, z in (("ZZ00KRAN0005", 4), ("ZZ00LIND0009", 2)):
        pid = con.execute("SELECT id FROM papier WHERE isin = ?", (isin,)).fetchone()[0]
        con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES (?,?,?,?,?,?)",
                    ("kapitalmassnahme", "split", f"kapitalmassnahme:split:{pid}:2026-05-10", pid, f"Yahoo meldet einen Split {z}:1; Split buchen?",
                     json.dumps({"datum": "2026-05-10", "z": z, "n": 1})))
    con.commit(); con.close()


def test_splitfrage_wie_vorschlag_und_mit_hinweis(zwei):
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni())
    _split_fragen(s)
    page = _vorschlag(s, _frage(s, unterart="split", isin="ZZ00KRAN0005"))
    v = page.locator(".vorschlaege .vorschlag").first
    expect(v).to_contain_text("Passt genau zu den Depotauszügen")
    expect(page.locator(".vorschlaege select[name=depot]")).to_have_count(0)            # „wie Vorschlag“ braucht keine Wahl
    v.locator("button", has_text="Ja, Split in beiden Depots eintragen: aus ").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [(d, x["datum"]) for d, x in _gebucht(s, "split", "ZZ00KRAN0005")] == [("zweit", "2026-05-10")]
    page = _vorschlag(s, _frage(s, unterart="split", isin="ZZ00LIND0009"))
    v = page.locator(".vorschlaege .vorschlag").first
    expect(page.locator("#wasTun")).to_contain_text("Bestand")                          # der Zweifel steht einmal da, über den Antworten
    expect(v.locator("input[name=verh_z]")).to_have_value("2")
    knopf = v.locator("button")
    expect(knopf).to_contain_text("Ja, Split in beiden Depots eintragen: aus ")                        # einklick false: nur bewusste Wahl
    expect(knopf).not_to_have_class("knopf haupt")
    knopf.click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [(d, x["verh_z"], x["verh_n"]) for d, x in _gebucht(s, "split", "ZZ00LIND0009")] == [("zweit", 2, 1)]
    s.sauber()


def test_unbekanntes_papier_ist_ein_recht_ein_klick(zwei):
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.dividende_anrecht())
    page = _vorschlag(s, _frage(s, art="unbekanntes_papier"))
    v = page.locator(".vorschlaege .vorschlag").first
    expect(v.locator("h4")).to_have_text("Vorschlag: Gehört zu Lindenhof Immobilien AG (kein eigenes Papier)")
    v.locator("button", has_text="Zuordnen").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    s.ruhig(timeout=60000)
    assert [(d, x["datum"]) for d, x in _gebucht(s, "dividende", "ZZ00LIND0009") if d == "zweit"] == [("zweit", "2026-08-10")]
    s.sauber()


def test_luecke_kontozeile_ohne_buchung_laut_zeile(zwei):
    """Die Buchung zur Depotentgelt-Zeile fehlt (hier im Bestand still entfernt samt Belegbezug, wie nach einem Fehler): die Lücke
    nennt den Grund verständlich und bucht die Zeile mit einem Klick."""
    import sqlite3
    from lotwise import db
    from lotwise.einlesen import offen
    s = zwei
    _laden(s, Z.auszug_august(Z.ENTGELT))
    con = db.oeffnen(ms.datenbank(s.env))
    alt = "SELECT id FROM buchung WHERE art = 'gebuehr' AND depot_id = 'zweit' AND datum = '2026-08-31'"
    con.execute(f"DELETE FROM beleg_bezug WHERE buchung_id IN ({alt})")                 # die Zeile hat keine Buchung mehr
    con.execute(f"UPDATE buchung SET aktiv = 0 WHERE id IN ({alt})")
    con.commit()
    db.schreibe(con, lambda x: offen.nachbewerten(x, alle=True))
    con.close()
    p = _frage(s, unterart="luecke")
    assert p["daten"]["grund"] == "ohne_buchung"
    page = _vorschlag(s, p)
    expect(page.locator("#pfall h2")).to_contain_text("Wofür war diese Zahlung?")
    expect(page.locator("#pfall .pfall-text").first).to_contain_text("weder einen Beleg noch eine Buchung")
    expect(page.locator("#pfall")).not_to_contain_text("Beleg ohne Entscheidung")
    v = page.locator(".vorschlaege .vorschlag").first
    expect(v).to_contain_text("18,40")
    v.locator("button").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    con = sqlite3.connect(ms.datenbank(s.env))
    n = con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1 AND art = 'gebuehr' AND depot_id = 'zweit' AND datum = '2026-08-31'").fetchone()[0]
    con.close()
    assert n == 1
    s.sauber()


def test_kontozeile_ohne_papier_papierauswahl(zwei):
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.auszug_august(Z.OHNE_ISIN))
    page = _vorschlag(s, _frage(s, art="kapitalmassnahme", unterart="konto"))
    v = page.locator(".vorschlaege .vorschlag").first
    expect(v.locator("input[name=isin]")).to_be_visible()
    expect(v.locator(".vorschlag-was")).to_contain_text("17.08.2026")
    v.locator("button").click()
    expect(page.locator("#pfall .fehlerband")).to_contain_text("Wähl das Wertpapier aus.")
    v.locator("input[name=isin]").fill("Linden")
    v.locator("[role=option]", has_text="Lindenhof").first.dispatch_event("mousedown")
    v.locator("button").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    b = [(d, x["datum"]) for d, x in _gebucht(s, "kapitalrueckzahlung", "ZZ00LIND0009")]
    assert b == [("zweit", "2026-08-17")], b
    s.sauber()


def test_wahldividende_stueck_aus_dem_bestandsbericht(zwei):
    s = zwei
    _laden(s, Z.kauf_lindenhof(), Z.bericht_maerz(), Z.dividende_anrecht("10.04.2026", "05.04.2026", "11. April 2026", stueck="15"))
    page = _vorschlag(s, _frage(s, art="unbekanntes_papier"))
    page.locator(".vorschlaege button", has_text="Zuordnen").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    s.ruhig(timeout=60000)
    page = _vorschlag(s, _frage(s, unterart="anrecht_dividende"))
    w = page.locator(".vorschlaege .vorschlag", has_text="Wahldividende")
    expect(w.locator("input[name=stueck]")).to_have_value("")                          # noch kein Bericht danach: fehlt stueck
    _laden(s, Z.bericht("30.06.2026", [(Z.LIND, "15", "20,00000", "300,00")]))
    page = _vorschlag(s, _frage(s, unterart="anrecht_dividende"))
    w = page.locator(".vorschlaege .vorschlag", has_text="Wahldividende")
    expect(w.locator("input[name=stueck]")).to_have_value("5")
    expect(w).to_contain_text("laut Depotauszug vom 30.06.2026")
    w.locator("button").click()                                                       # Einstand der neuen Aktien = Börsenwert
    page.locator("#toast", has_text="Erledigt").wait_for()
    assert [(d, x["stueck"]) for d, x in _gebucht(s, "wahldividende", "ZZ00LIND0009")] == [("zweit", 5)]
    s.sauber()


def test_eingang_zum_boersenwert_laut_bankbericht(zwei):
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.bericht_turbo())
    page = _vorschlag(s, _frage(s, art="eingang_ohne_beleg", isin="ZZ00MUST0010"))
    v = page.locator(".vorschlaege .vorschlag", has_text="laut Depotauszug").first
    expect(v.locator(".hinweis")).to_contain_text("Kurs aus dem Depotauszug vom 31.03.2026")
    expect(v.locator(".vorschlag-was")).to_contain_text("6,00")
    v.locator("button", has_text="(geschätzt) eintragen").click()
    page.locator("#toast", has_text="Erledigt").wait_for()
    b = [(d, x["stueck"], x["netto"]) for d, x in _gebucht(s, "einlieferung", "ZZ00MUST0010") if d == "zweit"]
    assert b == [("zweit", 5, 6.0)], b
    s.sauber()

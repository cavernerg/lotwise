"""Einzahlungen und Auszahlungen von Hand in der Oberfläche: Weg im Fenster „Hinzufügen“ und auf der Seite „Bankkonto“, Fehler am Feld,
Hinweis auf eine schon vorhandene Zahlung, Ändern, Zurücknehmen und „Rückgängig“, die Frage in „Belege“, „Beträge verbergen“ und
das Handy. Erfundenes kleines Depot (5 Stück für 500 €, zuletzt 130 € je Stück)."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from lotwise.einlesen import depots, kontobuchungen
from tests.muster.depot import papier, roh
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_richtlinie import netz_weg
from tests.oberflaeche.test_uebersicht_kennzahlen import posten, zahlen
from tests.oberflaeche.test_verbergen import _pruefen
from tests.test_kontofluss import A, _auszug, _hoch

JANUAR = ("2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "1000.00", "einzahlung"), ("2026-01-10", "-500.00", "wertpapier")])


@pytest.fixture
def neu(browser, tmp_path):
    """neu(vor=None, breite=1440, auszuege=()) → Seite; vor(con) trägt vorher etwas ein."""
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    offen, server = [], []

    def oeffnen(vor=None, breite=1440, auszuege=(), schema="light"):
        if server:
            offen.append(Seite(browser, server[0][1], breite, schema))
            return offen[-1]
        con = db.oeffnen(ms.datenbank(env))
        pid = papier(con, "ZZ0000000011", "Beispiel AG")
        con.executemany("INSERT INTO kurs(papier_id, datum, kurs, waehrung, quelle, status) VALUES (?,?,?,'EUR','hand','ok')",
                        [(pid, "2026-01-09", 100.0), (pid, "2026-02-02", 120.0), (pid, "2026-03-31", 130.0)])
        roh(con, "kauf", "2026-01-10", papier_id=pid, stueck_e6=5_000_000, brutto_ct=50_000, netto_ct=50_000, herkunft="kauf")
        con.commit()
        if auszuege:
            depots.konto_zuordnen(con, A, "eigen")
            _hoch(con, tmp_path, *[_auszug(A, *a) for a in auszuege])
        if vor:
            vor(con)
        con.close()
        s = ms.laufender_server(env)
        server.append((s, s.__enter__()))
        offen.append(Seite(browser, server[0][1], breite, schema))
        return offen[-1]
    oeffnen.verbindung = lambda: db.oeffnen(ms.datenbank(env))
    yield oeffnen
    for s in offen:
        s.schliessen()
    for s, _ in server:
        s.__exit__(None, None, None)


def von_hand(betrag=1000, datum="2026-01-05", art="einzahlung", name="Tagesgeld", **mehr):
    def tun(con):
        konto = kontobuchungen.konto_mit_name(con, name, "EUR")
        ziel = {"konto": f"konto:{konto}"} if konto else {"konto_neu": {"name": name, "waehrung": "EUR"}}
        return kontobuchungen.anlegen(con, {"art": art, "datum": datum, "betrag": betrag, **ziel, **mehr}, trotzdem=True)
    return tun


def fenster(p, art="Einzahlung"):
    p.locator("#einBtn:visible, #einBtn2:visible").first.click()
    p.locator("#formular[open]").get_by_role("button", name=art, exact=True).click()
    dlg = p.locator("#formular[open]")
    expect(dlg.locator("h2")).to_have_text(f"{art} eintragen")
    return dlg


def ausfuellen(dlg, betrag="1000", tag="2026-01-05", name="Tagesgeld"):
    dlg.locator("[name=datum]").fill(tag)
    dlg.locator("[name=betrag]").fill(betrag)
    if name:
        dlg.locator("[name=name]").fill(name)


def meldung(p):
    return p.locator("#toast")


@pytest.mark.parametrize("breite", [1440, 390, 320])
def test_eintragen_mit_neuem_bankkonto_und_rueckgaengig(neu, breite):
    s = neu(breite=breite)
    p = s.oeffne()
    dlg = fenster(p)
    expect(dlg.locator(".knopf.haupt")).to_have_count(1)
    expect(dlg.locator("[name=konto]")).to_be_hidden()                         # noch kein Bankkonto: gleich das neue
    speichern = dlg.get_by_role("button", name="Einzahlung speichern")
    expect(speichern).to_be_enabled()
    speichern.click()
    expect(dlg.locator("[name=betrag]")).to_have_attribute("aria-invalid", "true")
    expect(dlg.locator("[name=name]")).to_have_attribute("aria-invalid", "true")
    expect(dlg.locator("[name=datum]")).to_be_focused()                        # das erste falsche Feld
    expect(dlg.locator(".hz-fehlt")).to_have_text(["Trag den Tag ein.", "Gib dem Bankkonto einen Namen.", "Trag den Betrag ein."])
    s.sauber()
    if breite < 500:
        niedrig = dlg.evaluate("d => [...d.querySelectorAll('button, input:not([hidden]), select')].filter(n => n.getClientRects().length && n.getBoundingClientRect().height < 43.5).map(n => n.name || n.textContent)")
        assert niedrig == []
    ausfuellen(dlg)
    speichern.click()
    expect(dlg).to_have_count(0)
    expect(meldung(p)).to_contain_text("Einzahlung gespeichert.")
    p = s.page
    con = neu.verbindung()
    assert tuple(con.execute("SELECT art, datum, betrag_kw, aktiv FROM kontobuchung").fetchone()) == ("einzahlung", "2026-01-05", 100_000, 1)
    meldung(p).get_by_role("button", name="Rückgängig").click()
    expect(meldung(p)).to_contain_text("Zurückgenommen.")
    assert con.execute("SELECT aktiv FROM kontobuchung").fetchone()[0] == 0
    con.close()
    s.sauber()


def test_waehrung_waehlbar_beim_neuen_und_fest_beim_vorhandenen_konto(neu):
    s = neu(von_hand())
    p = s.oeffne()
    dlg = fenster(p, "Auszahlung")
    konto = dlg.locator("[name=konto]")
    expect(konto.locator("option:checked")).to_have_text("Tagesgeld (EUR)")
    expect(dlg.locator("[name=waehrung]")).to_be_hidden()
    expect(dlg.get_by_text("Betrag in Euro")).to_be_visible()
    konto.select_option(label="Neues Bankkonto …")
    dlg.locator("[name=waehrung]").select_option("USD")
    expect(dlg.get_by_text("Betrag in USD")).to_be_visible()
    ausfuellen(dlg, "250,50", "2026-02-03", "Dollarkonto")
    dlg.locator("[name=notiz]").fill("Urlaub")
    dlg.get_by_role("button", name="Auszahlung speichern").click()
    expect(meldung(p)).to_contain_text("Auszahlung gespeichert.")
    con = neu.verbindung()
    assert tuple(con.execute("""SELECT k.art, k.betrag_kw, k.notiz, b.waehrung, b.name FROM kontobuchung k JOIN bankkonto b ON b.id = k.konto
                                ORDER BY k.id DESC""").fetchone()) == ("auszahlung", 25050, "Urlaub", "USD", "Dollarkonto")
    con.close()
    s.sauber()


def test_hinweis_auf_vorhandene_zahlung(neu):
    s = neu(auszuege=[JANUAR])
    p = s.oeffne()
    dlg = fenster(p)
    ausfuellen(dlg, "1000", "2026-01-06", None)
    dlg.get_by_role("button", name="Einzahlung speichern").click()
    frage = dlg.locator("#warnBox")
    expect(frage).to_contain_text(re.compile(r"Eine Zahlung über 1.000,00\s€ steht schon einen Tag früher da."))
    expect(frage).to_contain_text("05.01.2026")
    expect(frage.locator(".fr-eintrag")).to_contain_text("Kontoauszug")
    expect(dlg.locator(".knopf.haupt:visible")).to_have_text("Nichts eintragen, zurück zur Eingabe")
    expect(frage.locator("[data-antwort=zurueck]")).to_be_focused()
    frage.get_by_role("button", name="Nichts eintragen, zurück zur Eingabe").click()
    expect(frage).to_be_empty()
    con = neu.verbindung()
    assert con.execute("SELECT count(*) FROM kontobuchung").fetchone()[0] == 0
    dlg.get_by_role("button", name="Einzahlung speichern").click()
    frage.get_by_role("button", name=re.compile(r"^Einzahlung über 1.000,00\s€ am 06.01.2026 eintragen$")).click()
    expect(dlg).to_have_count(0)
    assert con.execute("SELECT count(*) FROM kontobuchung").fetchone()[0] == 1
    con.close()
    s.sauber(erlaubt=("409",))


def test_seite_bankkonto_leer_dann_eintragen(neu):
    s = neu()
    p = s.oeffne("#/umsaetze")
    expect(p.locator("#seite .knopf.haupt")).to_have_count(1)
    p.get_by_role("button", name="Von Hand eintragen").click()
    dlg = p.locator("#formular[open]")
    dlg.locator("[name=art]").select_option("auszahlung")
    expect(dlg.locator("h2")).to_have_text("Auszahlung eintragen")
    dlg.locator("[name=art]").select_option("einzahlung")
    ausfuellen(dlg)
    dlg.get_by_role("button", name="Einzahlung speichern").click()
    expect(dlg).to_have_count(0)
    expect(p.locator('[data-monat="2026-01"]')).to_contain_text("1.000,00")
    expect(p.locator("#umsAbdeckung")).to_be_empty()                            # ein Konto ohne Kontoauszüge hat keine Lücke
    expect(p.get_by_role("button", name="Von Hand eintragen")).to_be_visible()
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_zeile_aendern_zuruecknehmen_und_verlauf(neu, breite):
    s = neu(von_hand(notiz="Startgeld"), breite)
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    zeile = p.locator("#umsInhalt tbody tr")
    expect(zeile).to_have_count(1)
    expect(zeile).to_contain_text("von Hand, ohne Kontoauszug")
    expect(zeile).to_contain_text("Notiz: Startgeld")
    expect(zeile).not_to_contain_text("Tagesgeld (Tagesgeld")
    zeile.locator(".ums-art").click()
    dlg = p.locator("#formular[open]")
    expect(dlg.locator("h2")).to_have_text("Einzahlung ändern")
    expect(dlg.locator("[name=betrag]")).to_have_value("1.000,00")
    dlg.locator("[name=betrag]").fill("1200")
    dlg.get_by_role("button", name="Änderung speichern").click()
    expect(meldung(p)).to_contain_text("Änderung gespeichert")
    expect(zeile).to_contain_text("1.200,00")
    meldung(p).get_by_role("button", name="Rückgängig").click()
    expect(zeile).to_contain_text("1.000,00")
    zeile.locator(".ums-art").click()
    dlg.locator("summary", has_text="Bisherige Änderungen").click()
    expect(dlg.locator("#kbVerlauf li")).to_have_count(3)
    expect(dlg.locator("#kbVerlauf")).to_contain_text("1.000,00 € → 1.200,00 €")
    for _ in range(2):                                                          # ganz rücknehmbar: ohne Rückfrage, einmal mit „Rückgängig“
        dlg.get_by_role("button", name="Buchung zurücknehmen").click()
        expect(meldung(p)).to_contain_text("Buchung zurückgenommen.")
        expect(p.locator("dialog[open]")).to_have_count(0)
        expect(zeile).to_have_count(0)
        if not _:
            meldung(p).get_by_role("button", name="Rückgängig").click()
            expect(zeile).to_have_count(1)
            zeile.locator(".ums-art").click()
    # zurückgenommen heißt nicht verschwunden: unter „Konten und Regeln“ steht sie weiter und lässt sich zurückholen
    p.locator(".reiter a", has_text=re.compile("^Konten( und Regeln)?$")).click()
    tafel = p.locator("#kbTafel tbody tr")
    expect(tafel).to_have_count(1)
    expect(tafel).to_contain_text("zurückgenommen")
    tafel.get_by_role("button").click()
    dlg.get_by_role("button", name="Wieder mitzählen").click()
    expect(meldung(p)).to_contain_text("Die Buchung zählt wieder.")
    expect(tafel).to_contain_text("zählt, ohne Kontoauszug")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_wieder_mitzaehlen_zeigt_die_vorhandene_zahlung(neu, breite):
    def vor(con):
        kontobuchungen.ausser_kraft(con, von_hand()(con), "Test")
        von_hand()(con)
    s = neu(vor, breite)
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    p.locator("#kbTafel tbody tr", has_text="zurückgenommen").get_by_role("button").click()
    dlg = p.locator("#formular[open]")
    frage = dlg.locator(".hz-doppelt")
    aktiv = lambda: con.execute("SELECT count(*) FROM kontobuchung WHERE aktiv = 1").fetchone()[0]        # noqa: E731
    con = neu.verbindung()
    dlg.get_by_role("button", name="Wieder mitzählen").click()
    expect(frage.locator(".fr-quelle h3")).to_have_text("Zurückgenommene Buchung")
    expect(frage).to_contain_text("Genau diese Zahlung steht schon da.")
    expect(frage).to_contain_text("05.01.2026")
    expect(dlg.locator(".knopf.haupt:visible")).to_have_count(1)
    assert aktiv() == 1
    frage.get_by_role("button", name="Nicht mitzählen, zurück").click()
    expect(frage).to_have_count(0)
    dlg.get_by_role("button", name="Wieder mitzählen").click()
    frage.get_by_role("button", name="Einzahlung über 1.000,00 € am 05.01.2026 wieder mitzählen").click()
    expect(meldung(p)).to_contain_text("Die Buchung zählt wieder.")
    assert aktiv() == 2
    con.close()
    s.sauber(erlaubt=("409",))


def test_aendern_auf_eine_vorhandene_zahlung_fragt(neu):
    def vor(con):
        von_hand()(con)
        von_hand(1200)(con)
    s = neu(vor)
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    p.locator("#umsInhalt tbody tr", has_text="1.200,00").locator(".ums-art").click()
    dlg = p.locator("#formular[open]")
    dlg.locator("[name=betrag]").fill("1000")
    dlg.get_by_role("button", name="Änderung speichern").click()
    expect(dlg.locator("#warnBox")).to_contain_text("Genau diese Zahlung steht schon da.")
    dlg.locator("#warnBox").get_by_role("button", name="Einzahlung über 1.000,00 € am 05.01.2026 speichern").click()
    expect(meldung(p)).to_contain_text("Änderung gespeichert")
    s.sauber(erlaubt=("409",))


def test_tafel_laedt_in_stuecken(neu):
    def vor(con):
        von_hand()(con)
        db.schreibe(con, lambda c: [von_hand(10 + i, f"2025-02-{1 + i % 28:02d}")(c) for i in range(59)])
    s = neu(vor)
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    zeilen = p.locator("#kbTafel tbody tr")
    expect(zeilen).to_have_count(50)
    p.get_by_role("button", name="10 ältere zeigen").click()
    expect(zeilen).to_have_count(60)
    expect(zeilen.nth(50).get_by_role("button")).to_be_focused()
    p.get_by_role("button", name="Weniger zeigen").click()
    expect(zeilen).to_have_count(50)
    expect(p.get_by_role("button", name="10 ältere zeigen")).to_be_focused()
    s.sauber()


def test_bankkonten_ohne_nummer(neu):
    s = neu(von_hand())
    p = s.oeffne("#/umsaetze?uf=a%3Dkonten")
    z = p.locator("#bankkontenTab tbody tr")
    expect(z).to_contain_text("ohne Nummer")
    expect(z).to_contain_text("Tagesgeld")
    expect(p.locator("#seite")).not_to_contain_text("9999999999")
    s.sauber()


FEBRUAR = ("2026-02-01", "2026-02-28", "2", "500.00", [("2026-02-09", "300.00", "einzahlung"), ("2026-02-12", "300.00", "einzahlung")])


def test_frage_welche_zahlung_es_ist(neu, tmp_path):
    def vor(con):
        (k,) = con.execute("SELECT id FROM bankkonto").fetchone()
        kontobuchungen.anlegen(con, {"art": "einzahlung", "datum": "2026-02-10", "betrag": 300, "konto": f"konto:{k}"})
        _hoch(con, tmp_path, _auszug(A, *FEBRUAR))
    s = neu(vor, auszuege=[JANUAR])
    p = s.oeffne("#/belege?t=pruefen")
    (nr,) = [x["id"] for x in p.request.get(s.basis + "/api/pruefliste").json()["pruefpunkte"] if x["unterart"] == "kontobuchung"]
    p = s.oeffne(f"#/belege?t=pruefen&p={nr}")
    fall = p.locator("#pfall")
    expect(fall.locator("h2")).to_have_text("Welche Zahlung hast du von Hand eingetragen?")
    expect(fall.locator(".knopf.haupt")).to_have_count(0)                     # keine ist wahrscheinlicher als die andere
    expect(fall.locator("[data-antwort=dieselbe]")).to_have_text([re.compile(r"^Dieselbe wie die 1\. Zeile: 300,00\s€ vom 09.02.2026$"), re.compile(r"^Dieselbe wie die 2\. Zeile: 300,00\s€ vom 12.02.2026$")])
    fall.locator("[data-antwort=dieselbe]").nth(1).click()
    expect(meldung(p)).to_contain_text("vom Kontoauszug bestätigt")
    con = neu.verbindung()
    assert con.execute("SELECT b.buchungstag FROM kontobuchung k JOIN kontobewegung b ON b.id = k.bewegung_id").fetchone()[0] == "2026-02-12"
    meldung(p).get_by_role("button", name="Rückgängig").click()
    expect(fall.locator("h2")).to_have_text("Welche Zahlung hast du von Hand eingetragen?")
    expect(fall.locator("[data-antwort=ausser_kraft]")).to_have_count(0)      # „dieselbe“ sagt dasselbe: Es zählt nur die Zeile des Auszugs
    con.close()
    s.sauber()


def test_frage_wenn_der_auszug_sie_nicht_nennt(neu, tmp_path):
    def vor(con):
        (k,) = con.execute("SELECT id FROM bankkonto").fetchone()
        kontobuchungen.anlegen(con, {"art": "einzahlung", "datum": "2026-02-18", "betrag": 77, "konto": f"konto:{k}"})
        _hoch(con, tmp_path, _auszug(A, *FEBRUAR))
    s = neu(vor, auszuege=[JANUAR])
    p = s.oeffne("#/belege?t=pruefen")
    (nr,) = [x["id"] for x in p.request.get(s.basis + "/api/pruefliste").json()["pruefpunkte"] if x["unterart"] == "kontobuchung"]
    p = s.oeffne(f"#/belege?t=pruefen&p={nr}")
    fall = p.locator("#pfall")
    expect(fall.locator("h2")).to_have_text("Stimmt diese Buchung von Hand?")
    expect(fall.locator("[data-antwort=dieselbe]")).to_have_count(0)
    expect(fall.locator(".fr-quelle")).to_contain_text("steht nicht im Auszug")
    expect(fall.locator(".fr-quelle a")).to_have_text("Beleg ansehen")
    fall.get_by_role("button", name=re.compile("^Einzahlung über 77,00.* zählen lassen$")).click()
    expect(meldung(p)).to_contain_text("zählt")
    s.sauber()


def test_uebersicht_nennt_deine_angaben_statt_geschaetzt(neu):
    s = neu(von_hand(700))
    p = s.oeffne("#/uebersicht?zr=seit")
    k = posten(p, "Investiertes Kapital")
    assert zahlen(p)["netto"] == 700 and zahlen(p)["wert"] == 850                # 650 Papiere, 200 Guthaben
    expect(k).to_contain_text("eingezahlt minus entnommen, nach deinen Angaben")
    expect(k).not_to_contain_text("geschätzt")
    expect(p.locator(".strich-doppelt, .doppelt")).to_have_count(0)
    s.sauber()


def test_betraege_verborgen(neu):
    s = neu(von_hand(1234.56, notiz="Geheimer Zweck"))
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    p.locator("#verbergenBtn:visible, #verbergenBtn2:visible").first.click()
    expect(p.locator("#umsInhalt")).to_contain_text("Notiz verborgen")
    texte = p.locator("body").inner_text()
    assert "1.234" not in texte and "Geheimer" not in texte
    p.locator("#umsInhalt .ums-art").click()
    dlg = p.locator("#formular[open]")
    expect(dlg.locator("[name=betrag]")).to_have_class(re.compile("geheim"))
    expect(dlg.locator("[name=notiz]")).to_have_class(re.compile("ums-geheim"))
    dlg.locator("summary", has_text="Bisherige Änderungen").click()
    _pruefen(p, "Kontobuchung ändern")
    s.sauber()


def test_importvorschau_zeigt_bankkonto_und_betrag(neu):
    s = neu(von_hand())
    p = s.oeffne("#/einstellungen/daten")
    csv = "Datum;Art;Konto;Betrag;Währung\n2026-01-05;Einzahlung;Tagesgeld;1000;EUR\n2026-02-05;Auszahlung;Dollarkonto;250,50;USD\n"
    p.set_input_files("#importDatei", files=[{"name": "zahlungen.csv", "mimeType": "text/csv", "buffer": csv.encode()}])
    zeilen = p.locator("#importVorschau tbody tr")
    zeilen = zeilen.filter(has=p.locator("td.wahl"))
    expect(zeilen).to_have_count(2)
    expect(zeilen.nth(0)).to_contain_text("schon gebucht")
    expect(zeilen.nth(0)).to_contain_text(re.compile(r"Einzahlung über 1.000,00\s€ am 05.01.2026"))
    expect(zeilen.nth(1)).to_contain_text("Auszahlung")
    expect(zeilen.nth(1)).to_contain_text("Dollarkonto")
    expect(zeilen.nth(1)).to_contain_text(re.compile(r"250,50\s*USD"))
    zeilen.nth(0).get_by_role("button", name="vergleichen").click()          # die Zeile neben der Buchung, im Aufbau jeder Frage
    frage = p.locator("#importVorschau [data-frage=zeile]")
    expect(frage.locator(".fr-quelle")).to_contain_text(re.compile(r"1.000,00\s€"))
    expect(frage.locator(".fr-eintrag")).to_contain_text(re.compile(r"1.000,00\s€"))
    assert "undefined" not in p.locator("#importVorschau").inner_text()
    p.locator("#importVorschau button", has_text="einlesen").click()
    expect(p.locator("#toast")).to_contain_text("1 Buchung übernommen")
    con = neu.verbindung()
    assert con.execute("SELECT count(*) FROM kontobuchung WHERE quelle = 'datei' AND aktiv = 1").fetchone()[0] == 1
    con.close()


@pytest.mark.parametrize("breite", [1440, 390])
def test_tafel_verborgen_tastatur_und_nur_lesen(neu, breite):
    """Die Tafel „Buchungen von Hand“: kein Betrag zu lesen, mit der Tastatur zu bedienen, ohne Verbindung gesperrt."""
    s = neu(von_hand(1234.56, notiz="Geheimer Zweck"), breite)
    p = s.oeffne()
    p.locator("#verbergenBtn:visible, #verbergenBtn2:visible").first.click()
    s.oeffne("#/umsaetze?uf=a%3Dkonten")
    knopf = p.locator("#kbTafel tbody tr button")
    expect(knopf).to_have_count(1)
    assert "1.234" not in p.locator("#seite").inner_html() and "Geheimer" not in p.locator("#seite").inner_html()
    knopf.focus()
    p.keyboard.press("Enter")
    expect(p.locator("#formular[open]")).to_have_count(1)
    p.keyboard.press("Escape")
    expect(p.locator("#formular[open]")).to_have_count(0)
    expect(knopf).to_be_focused()
    netz_weg(p)
    expect(knopf).to_have_attribute("aria-disabled", "true")
    p.keyboard.press("Enter")
    p.keyboard.press("Space")
    expect(p.locator("#formular[open]")).to_have_count(0)

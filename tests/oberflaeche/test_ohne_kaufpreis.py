"""Papier ohne Kaufpreis in der Oberfläche: Der Depotwert enthält es, Gewinn, Rendite, eigenes Geld und Index rechnen ohne es.
Der volle Hinweis mit dem Weg zum Eintragen steht einmal, in der Übersicht als Zeile der Rechnung;
am Gewinn steht nur ein kurzer Vermerk, der dorthin springt. Kleines erfundenes Depot, alle Zahlen von Hand gerechnet:
Nord 10 Stück für 1.000 € (Kurs 100 → 120), Süd 10 Stück für 500 € (50 → 40), Ohne 50 Stück eingeliefert (20 → 30), Kaufpreis fehlt."""
import json
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from lotwise import db
from tests.muster.depot import papier, roh
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_uebersicht_kennzahlen import betrag, euro, notiz, posten, satz, zahlen

OHNE, STUMM = "ZZ0000000033", "ZZ0000000044"
HINWEIS = "#ohneKaufpreis"


@pytest.fixture
def neu(browser, tmp_path):
    """neu(breite=1440, preis=None, stumm=False, weitere=0) → Seite; stumm: dazu 7 Stück ohne Kaufpreis und ohne Kurs; weitere:
    so viele Papiere mehr, denen der Kaufpreis fehlt (je 5 Stück zu 10 €)."""
    env = ms.umgebung(tmp_path, muster=False, entwicklung=True)
    offen, server = [], []

    def oeffnen(breite=1440, preis=None, stumm=False, nur_offen=False, weitere=0):
        con = db.oeffnen(ms.datenbank(env))
        for isin, name, k1, k2 in (("ZZ0000000011", "Nord AG", 100, 120), ("ZZ0000000022", "Süd AG", 50, 40), (OHNE, "Ohne AG", 20, 30), (STUMM, "Stumm AG", None, None)):
            if isin == STUMM and not stumm:
                continue
            pid = papier(con, isin, name)
            if k1:
                con.executemany("INSERT INTO kurs(papier_id, datum, kurs, waehrung, quelle, status) VALUES (?,?,?,'EUR','hand','ok')",
                                [(pid, "2026-01-09", k1), (pid, "2026-02-02", k2), (pid, "2026-03-31", k2)])
            if isin in (OHNE, STUMM):
                roh(con, "einlieferung", "2026-01-12", papier_id=pid, stueck_e6=(50 if isin == OHNE else 7) * 10**6, netto_ct=preis, einstand_quelle="marktwert")
            elif not nur_offen:
                roh(con, "kauf", "2026-01-12", papier_id=pid, stueck_e6=10**7, brutto_ct=k1 * 1000, netto_ct=k1 * 1000)
            if isin == OHNE:
                roh(con, "dividende", "2026-03-02", papier_id=pid, brutto_ct=800, netto_ct=800, ex_tag="2026-02-27")
        for i in range(weitere):
            pid = papier(con, f"ZZ00000001{i:02d}", f"Fehlt {i + 1} AG")
            con.executemany("INSERT INTO kurs(papier_id, datum, kurs, waehrung, quelle, status) VALUES (?,?,10,'EUR','hand','ok')", [(pid, "2026-01-09"), (pid, "2026-03-31")])
            roh(con, "einlieferung", "2026-01-12", papier_id=pid, stueck_e6=5 * 10**6, netto_ct=None, einstand_quelle="marktwert")
        con.commit()
        con.close()
        server.append(ms.laufender_server(env))
        offen.append(Seite(browser, server[-1].__enter__(), breite))
        offen[-1].datenbank = ms.datenbank(env)
        return offen[-1]
    yield oeffnen
    for s in offen:
        s.schliessen()
    for x in server:
        x.__exit__(None, None, None)


@pytest.mark.parametrize("breite", [1440, 390])
def test_uebersicht_wert_vollstaendig_gewinn_benannt(neu, breite):
    s = neu(breite)
    p = s.oeffne("#/uebersicht")
    if breite == 390:                                                                          # die Rechnung ist zu: was fehlt, steht gelb darunter, mit Weg
        expect(p.locator(".kachel[aria-labelledby=h-rechnung] .k-gelb")).to_have_text("Kaufpreis fehlt Kaufpreis eintragen")
        expect(p.locator(".kachel[aria-labelledby=h-rechnung] .k-gelb a")).to_be_visible()
        s.aufklappen("#h-rechnung .k-knopf", "#h-auf .k-knopf")
    z = zahlen(p)
    assert (z["wert"], z["netto"], z["gewinn"], z["summe"]) == (3100, 1500, 100, 100)          # 1.200 + 400 + 1.500; 1.600 − 1.500
    expect(satz(p)).to_contain_text("Davon mit Kaufpreis: 1.600 €. Dafür hast du unterm Strich 1.500 € eingezahlt.")
    expect(satz(p)).not_to_contain_text("geworden")
    expect(notiz(p, "gewinn").locator(".erkl-text")).to_contain_text("Er gilt ohne die 50 Stück Ohne AG.")
    expect(notiz(p, "gewinn").locator(".erkl-text")).to_contain_text("Papiere ohne Kaufpreis oder Erlös zählen nicht mit.")
    assert betrag(p.locator(HINWEIS)) == 1500
    expect(p.locator(HINWEIS)).to_contain_text(re.compile(r"^Kaufpreis fehlt.*50 Stück Ohne AG\. Kaufpreis eintragen"))
    expect(p.locator("h2#h-verlauf .erkl-text")).to_contain_text("Ohne die 50 Stück Ohne AG.")
    expect(p.locator("#cAuf")).to_contain_text("3.100 €")
    p.locator("#cVerlauf").focus()
    p.keyboard.press("End")
    tipp = p.locator("body")
    expect(tipp).to_contain_text(re.compile(r"Depotwert\s*1\.600 €\s*Investiertes Kapital\s*1\.500 €\s*Gewinn bis dahin\s*\+100 €"))
    s.foto("ohne-kaufpreis-uebersicht")
    s.sauber()
    p.locator(HINWEIS).get_by_role("link", name="Kaufpreis eintragen").click()
    expect(p.locator("#kaufAuszug .re")).to_contain_text(re.compile(r"50 Stück sind heute wert.*1\.500,00 €", re.S))
    p.locator("#kaufAuszug button", has_text="Kaufpreis eintragen").click()
    p.fill("#formular[open] input[name=einstand]", "900,00")
    p.locator("#formular[open] button.haupt").click()
    p.locator("#toast").wait_for()
    p = s.oeffne("#/uebersicht")
    z = zahlen(p)
    assert (z["wert"], z["netto"], z["gewinn"]) == (3100, 2392, 708)                          # + 900 − 8 Dividende; der Wert springt nicht
    expect(satz(p)).to_contain_text("Du hast unterm Strich 2.392 € eingezahlt. Daraus sind 3.100 € geworden.")
    expect(p.locator(f".ohne-preis, {HINWEIS}")).to_have_count(0)
    s.sauber()


def test_wertpapierliste_kaeufe_papier_und_ertraege(neu):
    s = neu()
    p = s.oeffne("#/kaeufe?g=kauf")
    zeile = p.locator("tr.offen-z")
    expect(zeile).to_contain_text("1.500,00 €")
    expect(p.locator("tfoot")).to_contain_text("3.100,00 €")
    expect(p.locator("tfoot")).to_contain_text(re.compile(r"davon im Gewinn gezählt.* 1\.600,00\s€"))
    p = s.oeffne("#/kaeufe?g=papier")
    expect(p.locator("tr.gruppe")).to_have_count(3)
    ohne = p.locator("tr.gruppe", has_text="Ohne AG")
    expect(ohne).to_contain_text("1.500,00 €")
    expect(ohne).not_to_contain_text("%")
    s.foto("ohne-kaufpreis-papiere")
    p = s.oeffne(f"#/papier/{OHNE}")
    expect(p.locator(".seitenkopf")).to_contain_text("50 Stück im Bestand")
    zellen = p.locator("#standHeute .re td.n")
    assert [t.strip() for t in zellen.all_inner_texts()[:2]] == ["1.500,00 €", "+8,00 €"]
    expect(zellen).to_have_count(4)
    expect(p.locator("#standHeute .re .platz")).to_have_count(2)                               # Kaufpreise und Gewinn: leerer Platz, keine Null
    expect(p.locator("#seite")).to_contain_text("8,00 €")                                      # die Dividende braucht keinen Kaufpreis
    s.foto("ohne-kaufpreis-papier")
    p = s.oeffne("#/ertraege")
    assert euro(p.locator("#ertrRechnung td.n").first.inner_text()) == 8
    s.sauber()


def test_kaeufe_am_handy(neu):
    s = neu(390)
    for g in ("kauf", "papier"):
        p = s.oeffne(f"#/kaeufe?g={g}")
        expect(p.locator("#seite tbody tr", has_text="Ohne AG")).to_contain_text("1.500,00 €")
        s.sauber()


def test_weder_kurs_noch_kaufpreis_steht_unter_der_rechnung(neu):
    s = neu(stumm=True)
    p = s.oeffne("#/uebersicht")
    assert zahlen(p)["wert"] == 3100
    expect(p.locator("#wertFehlt")).to_contain_text("Nicht im Wert enthalten: 7 Stück Stumm AG. Dafür fehlen Kurs und Kaufpreis.")
    expect(notiz(p, "gewinn")).to_contain_text("ohne 2 Papiere")
    expect(p.locator(HINWEIS)).to_contain_text(re.compile(r"^Kaufpreis fehlt.*2 Papiere\. "))
    p = s.oeffne(f"#/papier/{STUMM}")
    expect(p.locator("#standHeute .re tr").first.locator(".platz")).to_have_count(1)
    s.sauber()


def test_was_im_wert_fehlt_steht_auch_an_der_zugeklappten_rechnung(neu):
    s = neu(390, stumm=True)
    p = s.oeffne("#/uebersicht")
    gelb = p.locator(".k-klappt:has(#h-rechnung) .k-gelb")
    expect(p.locator("#wertFehlt")).to_be_hidden()
    expect(gelb.locator("mark")).to_have_text(["Kaufpreis fehlt", "1 Papier fehlt im Wert"])
    assert gelb.bounding_box()["width"] <= 390
    gelb.locator("a").last.tap()
    expect(p.locator("#kaufAuszug")).to_contain_text("Kaufpreis fehlt")
    assert STUMM in p.url
    s.sauber()


def test_nur_papiere_ohne_kaufpreis_keine_nullen(neu):
    s = neu(nur_offen=True)
    p = s.oeffne("#/uebersicht")
    assert euro(p.locator("#depotwert").inner_text()) == 1500
    expect(p.locator(".ub-notizen")).to_contain_text("Gewinn und Rendite lassen sich erst rechnen, wenn der Kaufpreis eingetragen ist.")
    expect(p.locator("#n-kapital, #n-gewinn, #n-rendite, #n-index")).to_have_count(0)
    expect(p.locator("#rechnung tr")).to_have_count(2)                                         # was fehlt und die Summe, keine Null dazwischen
    expect(posten(p, "Investiertes Kapital")).to_have_count(0)
    s.sauber()


def test_betraege_verborgen(neu):
    s = neu()
    p = s.oeffne("#/uebersicht")
    p.locator("#verbergenBtn").click()
    s.ruhig()
    text = p.locator("#seite").inner_text()
    assert not re.search(r"\d[\d.]* (€|Stück)", text), text
    expect(p.locator(HINWEIS)).to_contain_text("••••• Stück Ohne AG")
    s.sauber()


def test_index_vergleich_nennt_den_verglichenen_teil(neu):
    s = neu()

    def mit_index(route):
        r = route.fetch()
        j = json.loads(r.text())
        j["index"], j["index_standard"] = {"Probe": [100 if t < "2026-02-02" else 110 for t in j["tage"]]}, "Probe"
        route.fulfill(status=200, headers={"Content-Type": "application/json", "ETag": '"x"'}, body=json.dumps(j))
    s.page.route(re.compile(r".*/api/depot$"), mit_index)
    p = s.oeffne("#/uebersicht")
    k = notiz(p, "index")
    assert euro(k.locator(".ub-zahl").inner_text()) == 50                                            # 1.600 € statt 1.500 € × 1,1
    expect(k).to_contain_text("50 € weniger als mit dem Probe")
    expect(k.locator(".erkl-text")).to_contain_text("Papiere ohne Kaufpreis oder Erlös zählen nicht mit.")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
@pytest.mark.parametrize("weitere", [0, 3])
def test_voller_hinweis_einmal_sonst_ein_kurzer_vermerk(neu, breite, weitere):
    """Die Zeile der Rechnung sagt, was fehlt, und führt hin: bei einem Papier zum Kauf, bei mehreren zur Liste. Ohne was der Gewinn gilt, sagt seine Erklärung."""
    s = neu(breite, weitere=weitere)
    p = s.oeffne("#/uebersicht")
    if breite == 390:
        expect(p.locator(".kachel[aria-labelledby=h-rechnung] .k-gelb a")).to_be_visible()          # auch zugeklappt steht der Weg da
        s.aufklappen("#h-rechnung .k-knopf", "#h-beitrag .k-knopf")
    p.locator("#cBeitrag .ub-fehlt").wait_for()
    expect(p.locator("#seite .ohne-preis")).to_have_count(0)
    assert len(re.findall(r"Kaufpreis\s+(eintragen|fehlt)", p.locator("#rechnung").inner_text())) == (1 if weitere else 2)
    assert "nicht mitgezählt" not in p.locator("#seite").inner_text()
    hinweis = p.locator(HINWEIS)
    notiz(p, "gewinn").locator(".wort").first.focus()
    expect(p.locator("#erkl-blase")).to_contain_text("Er gilt ohne 4 Papiere." if weitere else "Er gilt ohne die 50 Stück Ohne AG.")
    expect(p.locator("#erkl-blase")).to_contain_text("Kaufpreis")
    p.keyboard.press("Escape")
    if weitere:
        expect(hinweis).to_contain_text("4 Papiere")
        s.foto(f"ohne-kaufpreis-mehrere-{breite}", ganz=False)
        hinweis.get_by_role("link").click()
        expect(p.locator("#seite h1")).to_have_text("Papiere")
        expect(p.locator("#seite table.t")).not_to_contain_text("Nord AG")
        zeile = p.locator("#seite table.t tbody tr").filter(has_text="Fehlt 2 AG")
        expect(zeile).to_contain_text("Kaufpreis fehlt")
        # am Handy führt der Name zum Kauf, am Rechner steht daneben auch „Kaufpreis eintragen“
        zeile.get_by_role("link", name="Kaufpreis eintragen" if breite == 1440 else re.compile("^Fehlt 2 AG")).click()
        expect(p.locator("#seite h1")).to_have_text("Fehlt 2 AG")
        expect(p.locator("#kaufAuszug")).to_be_visible()
    else:
        hinweis.get_by_role("link", name="Kaufpreis eintragen").click()
        expect(p.locator("#kaufAuszug")).to_be_visible()
        expect(p.locator("#seite h1")).to_have_text("Ohne AG")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
@pytest.mark.parametrize("weitere", [0, 3])
def test_wertpapiere_mit_demselben_muster(neu, breite, weitere):
    s = neu(breite, weitere=weitere)
    for g in ("papier", "kauf"):
        p = s.oeffne(f"#/kaeufe?g={g}")
        expect(p.locator(HINWEIS)).to_have_count(0)                                              # Zeile und Summe sagen es, einen dritten Hinweis gibt es nicht
        assert not re.search(r"(deren|dessen) Kaufpreis fehlt", p.locator("#seite").inner_text())
        fuss = p.locator("tfoot .ohne-preis")
        expect(fuss).to_have_text("Im Gewinn fehlen 4 Käufe ohne Kaufpreis" if weitere else "Im Gewinn fehlt 1 Kauf ohne Kaufpreis")
        fuss.click()                                                                             # ein Kauf: dorthin; mehrere: ihre Liste
        if weitere:
            expect(p.locator("#seite tbody tr")).to_have_count(4)
            expect(p.locator("#seite tbody")).not_to_contain_text("Nord AG")
        else:
            expect(p.locator("#kaufAuszug").get_by_role("button", name="Kaufpreis eintragen")).to_be_visible()
    s.sauber()


def test_seite_eines_papiers_nennt_kaeufe_statt_papiere(neu):
    """Dort geht es um ein einziges Papier: Der Vermerk zählt Käufe und springt zum Hinweis der Seite."""
    s = neu()
    con = db.oeffnen(s.datenbank)
    pid = con.execute("SELECT id FROM papier WHERE isin = ?", (OHNE,)).fetchone()[0]
    for tag in ("2026-02-02", "2026-02-03"):
        roh(con, "kauf", tag, papier_id=pid, stueck_e6=10**6, brutto_ct=3000, netto_ct=3000)
    con.commit()
    con.close()
    p = s.oeffne(f"#/papier/{OHNE}")
    p.reload()
    # der Wert in der Rechnung gehört zu den Stücken daneben; der ganze Bestand steht dahinter
    expect(p.locator("#standHeute .re tr").first).to_have_text(re.compile(r"2 Stück zu 30,00\s€, nur Käufe mit Kaufpreis\. Alle 52 Stück: 1\.560,00\s€\s*60,00\s€"))
    vermerk = p.locator("tfoot .ohne-preis")
    expect(vermerk).to_have_text("Im Gewinn fehlt 1 Kauf ohne Kaufpreis")
    vermerk.click()
    expect(p.locator(HINWEIS)).to_be_focused()
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_keine_luecke_kein_vermerk(neu, breite):
    s = neu(breite, preis=90000)
    for adresse in ("uebersicht", "kaeufe", "ertraege"):
        p = s.oeffne("#/" + adresse)
        s.ruhig()
        expect(p.locator(f".ohne-preis, {HINWEIS}")).to_have_count(0)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_ertraege_brauchen_keinen_kaufpreis(neu, breite):
    s = neu(breite, weitere=3)
    p = s.oeffne("#/ertraege")
    s.ruhig()
    expect(p.locator(f".ohne-preis, {HINWEIS}")).to_have_count(0)                              # Dividenden zählen auch ohne Kaufpreis voll mit
    assert euro(p.locator("#ertrRechnung tr.su td.n").inner_text()) == 8
    assert "Kaufpreis" not in p.locator("#seite").inner_text()                                  # warum die Übersicht sie nicht im Gewinn hat, erklärt das Wort
    expect(p.locator("#ertrRechnung tr.su .erkl-text").first).to_contain_text("Davon kommen 8,00 € aus Käufen ohne Kaufpreis")
    s.sauber()

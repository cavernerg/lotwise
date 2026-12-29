"""Fenster „Hinzufügen“ und Eintragen von Hand: Dateien zuerst, sechs Wege von Hand, „Etwas anderes“ als Liste; das Formular rechnet
mit, sagt am Feld, was fehlt, und fragt bei mehrdeutigen Zahlen und möglichen Doppelten nach. Nur erfundene Daten."""
import json
import re

import pytest
from playwright.sync_api import expect

from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.test_ablaeufe import eingabe_oeffnen, papier_waehlen

BREITEN = pytest.mark.parametrize("breite", [1440, 390])


def _auf(p):
    p.locator("#einBtn:visible, #einBtn2:visible").first.click()
    dlg = p.locator("#formular[open]")
    dlg.wait_for()
    return dlg


def _mitteilung(i):
    return M.pdf([[(15, 1, "Mitteilung der Musterbank"), (15, 3, f"Schreiben Nummer {i:04d}"), (15, 5, "Bitte bewahren Sie dieses Schreiben auf.")]])


@BREITEN
def test_erster_schritt(seite, breite):
    s = seite(breite)
    p = s.oeffne()
    p.evaluate("""async () => { const d = await import('./js/daten.js'); d.STATUS.eingangsordner = { letzter_lauf: '2026-12-16T09:59:00Z', ergebnis: 'ok' }; }""")
    dlg = _auf(p)
    expect(dlg.locator("h2")).to_have_text("Hinzufügen")
    expect(dlg.locator("h3")).to_have_text(["Belege aus dem Onlinebanking", "Ohne Beleg, von Hand"])
    expect(dlg.get_by_role("button", name="Belege hochladen")).to_be_focused()
    expect(dlg.locator(".knopf.haupt")).to_have_count(1)
    expect(dlg.locator(".hz-arten button")).to_have_text(["Kauf", "Verkauf", "Dividende, Zinsen", "Einzahlung", "Auszahlung", "Etwas anderes"])
    expect(dlg.locator("#ablageFenster")).to_be_visible()
    expect(dlg).to_contain_text("16.12.2026")                                      # letzter Lauf des überwachten Ordners
    ordner = dlg.get_by_role("button", name="Ganzen Ordner auswählen")
    expect(ordner).to_have_count(1 if breite > 500 else 0)
    expect(dlg.get_by_role("link", name="CSV oder Gesamtexport einlesen")).to_have_attribute("href", re.compile("#/einstellungen"))
    kasten = dlg.bounding_box()
    assert round(kasten["width"]) == (560 if breite > 500 else breite)
    s.foto("hinzufuegen", ganz=False)
    dlg.get_by_role("button", name="Schließen").click()
    expect(p.locator("#formular[open]")).to_have_count(0)
    s.sauber()


def test_dateien_ins_fenster_ziehen(seite):
    s = seite()
    p = s.oeffne("#/kaeufe")
    dlg = _auf(p)
    p.evaluate("""b => { const dt = new DataTransfer(); dt.items.add(new File([Uint8Array.from(b)], 'Mitteilung 1.pdf', { type: 'application/pdf' }));
      const z = document.getElementById('ablageFenster');
      for (const art of ['dragover', 'drop']) z.dispatchEvent(new DragEvent(art, { bubbles: true, cancelable: true, dataTransfer: dt })); }""", list(_mitteilung(1)))
    expect(dlg).to_have_count(0)
    expect(p.locator("#seite h1")).to_have_text("Belege")
    p.locator("#lauf button", has_text="Ausblenden").wait_for(timeout=300000)
    s.ruhig(timeout=300000)
    s.sauber()


def test_ganzer_ordner_aus_dem_fenster(seite, tmp_path):
    for name in ("Bank/2026/Brief 1.pdf", "Bank/Brief 2.pdf"):
        d = tmp_path / name
        d.parent.mkdir(parents=True, exist_ok=True)
        d.write_bytes(_mitteilung(len(name)))
    (tmp_path / "Bank" / "Notiz.txt").write_text("x")
    s = seite()
    p = s.oeffne()
    dlg = _auf(p)
    with p.expect_file_chooser() as wahl:
        dlg.get_by_role("button", name="Ganzen Ordner auswählen").click()
    with p.expect_request(lambda r: r.url.endswith("/api/dokumente") and r.method == "POST") as a:
        wahl.value.set_files(str(tmp_path / "Bank"))
    assert len(re.findall(rb"filename=", a.value.post_data_buffer)) == 2               # nur die PDFs, auch aus dem Unterordner
    p.locator("#lauf button", has_text="Ausblenden").wait_for(timeout=300000)
    s.ruhig(timeout=300000)
    s.sauber()


@BREITEN
def test_etwas_anderes_ist_eine_liste(seite, breite):
    s = seite(breite)
    p = s.oeffne()
    dlg = _auf(p)
    dlg.get_by_role("button", name="Etwas anderes").click()
    liste = dlg.locator(".hz-liste")
    expect(liste.locator("button", has_text="Split oder Zusammenlegung")).to_be_visible()
    regeln = s.ersatz.echt("/api/regeln")["arten"]
    da = set(liste.locator("button").all_inner_texts())
    vorn = {"kauf", "verkauf", "dividende", "ausschuettung", "kupon"}
    assert da == {r["beschriftung"] for a, r in regeln.items() if a not in vorn}        # jede Art ist erreichbar
    expect(dlg.locator("select")).to_have_count(0)
    s.foto("hinzufuegen-anderes", ganz=False)
    dlg.get_by_role("button", name="Zurück").click()
    expect(dlg.locator("h2")).to_have_text("Hinzufügen")
    dlg.get_by_role("button", name="Etwas anderes").click()
    liste.locator("button", has_text="Gebühr").click()
    expect(dlg.locator("select[name=art]")).to_have_value("gebuehr")
    expect(dlg.locator("button[type=submit]")).to_have_text("Gebühr speichern")
    s.sauber()


@BREITEN
def test_kauf_rechnet_mit_und_sagt_was_fehlt(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe")
    eingabe_oeffnen(p)
    f = p.locator("#einForm")
    expect(f.locator("h2")).to_have_text("Kauf eintragen")
    expect(p.locator("#papierSuche")).to_be_focused()
    expect(p.locator("#papierListe")).to_be_hidden()                                 # verdeckt beim Öffnen nichts
    expect(f.locator("details.weitere")).not_to_have_attribute("open", re.compile(".*"))
    assert f.locator("#rechnung tr").all_inner_texts()[0].startswith("Stück mal Kurs")
    expect(f.locator("#rechnung")).to_contain_text("wartet auf Stückzahl und Kurs")
    expect(p.locator("#speichern")).to_be_enabled()                                   # bedienbar, sagt beim Drücken, was fehlt
    p.click("#speichern")
    expect(p.locator("#papierSuche")).to_be_focused()
    expect(p.locator("#esFehlt")).to_have_text("4 Angaben fehlen noch.")
    expect(f.locator(".hz-fehlt").first).to_have_text("Such das Papier und wähle es aus.")
    s.foto("kauf-es-fehlt", ganz=False)
    papier_waehlen(p, "Welt", "Weltaktien")
    p.fill("#einForm input[name=datum]", "2026-02-03")
    p.fill("#einForm input[name=kurs]", "89,00")
    p.fill("#einForm input[name=gebuehren]", "4,90")
    p.fill("#einForm input[name=stueck]", "1.080")
    expect(p.locator("#fz-stueck")).to_contain_text("Sind das 1.080 Stück oder 1,08 Stück?")
    expect(f.locator("#rechnung")).to_contain_text("wartet auf die Stückzahl")
    expect(p.locator("#esFehlt")).to_have_text("1 Angabe stimmt noch nicht.")
    s.foto("kauf-mehrdeutig", ganz=False)
    p.locator("#fz-stueck button", has_text="1.080 Stück").click()
    expect(p.locator("#einForm input[name=stueck]")).to_have_value("1080")
    expect(f.locator("#rechnung tr.su")).to_contain_text("96.124,90 €")                # 1.080 × 89 + 4,90
    expect(p.locator("#esFehlt")).to_have_text("")
    s.foto("kauf-aufstellung", ganz=False)
    s.sauber()


def test_papierliste_kurz_und_neues_papier(seite):
    s = seite()
    p = s.oeffne("#/kaeufe")
    eingabe_oeffnen(p)
    p.locator("#papierSuche").fill("e")
    p.locator("#papierListe [role=option]").first.wait_for()
    assert p.locator("#papierListe [role=option][data-isin]").count() <= 6
    letzte = p.locator("#papierListe [role=option]").last
    expect(letzte).to_contain_text("Neues Papier anlegen")
    p.locator("#papierSuche").fill("Erfundene Werke")
    expect(p.locator("#papierListe [role=option]")).to_have_count(1)
    p.locator("#papierListe [role=option]").click()
    neu = p.locator(".hz-neu")
    expect(neu.get_by_label("Name")).to_have_value("Erfundene Werke")
    neu.get_by_label("ISIN").fill("ZZ00NEUE00")
    neu.get_by_role("button", name="Papier anlegen").click()
    expect(neu).to_contain_text("12 Zeichen")                                          # unvollständige ISIN: Satz am Feld
    neu.get_by_label("ISIN").fill("ZZ00NEUE0012")
    with p.expect_request(lambda r: r.url.endswith("/api/papiere") and r.method == "POST") as a:
        neu.get_by_role("button", name="Papier anlegen").click()
    assert json.loads(a.value.post_data)["papier"] == {"isin": "ZZ00NEUE0012", "name": "Erfundene Werke"}
    expect(neu).to_have_count(0)
    expect(p.locator("#papierSuche")).to_have_value("Erfundene Werke")
    s.sauber(erlaubt=("Failed to load resource",))


def test_zurueck_nimmt_die_angaben_mit(seite):
    s = seite()
    p = s.oeffne("#/kaeufe")
    eingabe_oeffnen(p)
    papier_waehlen(p, "Welt", "Weltaktien")
    p.fill("#einForm input[name=stueck]", "7")
    p.locator("#einForm").get_by_role("button", name="Zurück").click()
    dlg = p.locator("#formular[open]")
    expect(dlg.locator("h2")).to_have_text("Hinzufügen")
    expect(dlg).to_contain_text("Was du schon eingetragen hast, bleibt stehen.")
    p.keyboard.press("Escape")                                                          # auch hier geht Getipptes nicht still verloren
    dlg.locator(".verwerfen button", has_text="Weiter bearbeiten").click()
    dlg.get_by_role("button", name="Verkauf", exact=True).click()
    expect(p.locator("#einForm h2")).to_have_text("Verkauf eintragen")
    expect(p.locator("#einForm input[name=stueck]")).to_have_value("7")
    expect(p.locator("#papierSuche")).to_have_value(re.compile("Weltaktien"))
    s.sauber()


@BREITEN
def test_dividende_bis_ausgezahlt(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe")
    dlg = _auf(p)
    dlg.get_by_role("button", name="Dividende, Zinsen").click()
    f = p.locator("#einForm")
    expect(f.locator("h2")).to_have_text("Dividende eintragen")
    papier_waehlen(p, "Kranich", "Kranich")
    p.fill("#einForm input[name=datum]", "2026-11-05")
    p.fill("#einForm input[name=brutto]", "100,00")
    f.locator("summary", has_text="Steuern einzeln").click()
    f.get_by_label("Kapitalertragsteuer").fill("25,00")
    f.get_by_label("Solidaritätszuschlag").fill("1,38")
    expect(p.locator("#einForm input[name=steuern]")).to_have_value("26,38")
    expect(f.locator("#rechnung tr.su")).to_contain_text("Ausgezahlt")
    expect(f.locator("#rechnung tr.su")).to_contain_text("73,62 €")
    s.foto("dividende-eintragen", ganz=False)
    f.locator("select[name=art]").select_option("kupon")
    expect(p.locator("#speichern")).to_have_text("Zinszahlung speichern")
    f.locator("select[name=art]").select_option("dividende")
    with p.expect_request(lambda r: r.url.endswith("/api/buchungen") and r.method == "POST") as a:
        p.locator("#speichern").click()
    b = json.loads(a.value.post_data)["buchung"]
    assert (b["art"], b["brutto"], b["steuern"], b["netto"]) == ("dividende", 100, 26.38, 73.62)
    p.locator("#toast", has_text="Dividende gespeichert").wait_for()
    s.sauber()


@pytest.mark.parametrize("schema", ["light", "dark"])
def test_verborgen_steht_im_formular_kein_betrag(seite, schema):
    s = seite(1440, schema)
    p = s.oeffne("#/kaeufe")
    p.locator("#verbergenBtn").click()
    eingabe_oeffnen(p)
    papier_waehlen(p, "Welt", "Weltaktien")
    p.fill("#einForm input[name=datum]", "2026-02-03")
    p.fill("#einForm input[name=stueck]", "3")
    p.fill("#einForm input[name=kurs]", "80")
    expect(p.locator("#rechnung tr.su")).to_contain_text("•")
    assert "240" not in p.locator("#rechnung").inner_text()
    s.foto("kauf-verborgen", ganz=False)
    s.sauber()


ARTTITEL = {"einlieferung": "Eingang ins Depot eintragen", "auslieferung": "Abgabe aus dem Depot eintragen"}
ARTKNOPF = {"einlieferung": "Eingang speichern", "auslieferung": "Abgabe speichern", "kennungswechsel": "Umtausch speichern"}


def test_titel_und_knopf_nennen_die_art(seite):
    """Jeder Eintrag von „Hinzufügen“ öffnet ein Fenster, dessen Titel und Knopf die Art nennen; beide folgen der Auswahl im Fenster."""
    s = seite()
    p = s.oeffne()
    for name, titel in (("Kauf", "Kauf"), ("Verkauf", "Verkauf"), ("Dividende, Zinsen", "Dividende"), ("Einzahlung", "Einzahlung"), ("Auszahlung", "Auszahlung")):
        dlg = _auf(p)
        dlg.get_by_role("button", name=name, exact=True).click()
        expect(dlg.locator("h2").first).to_have_text(f"{titel} eintragen")
        expect(dlg.locator("button[type=submit]")).to_have_text(f"{titel} speichern")
        expect(dlg.locator("label", has_text=re.compile("^Tag")).first).to_be_visible()
        p.keyboard.press("Escape")
        expect(dlg).to_be_hidden()
    arten = s.ersatz.echt("/api/regeln")["arten"]
    dlg = _auf(p)
    dlg.get_by_role("button", name="Etwas anderes").click()
    dlg.locator(".hz-liste button", has_text="Split oder Zusammenlegung").click()
    wahl = dlg.locator("select[name=art]")
    for art, r in arten.items():
        wahl.select_option(art)
        expect(dlg.locator("h2").first).to_have_text(ARTTITEL.get(art, f"{r['beschriftung']} eintragen"))
        expect(dlg.locator("button[type=submit]")).to_have_text(ARTKNOPF.get(art, f"{r['beschriftung']} speichern"))
        felder = dlg.locator(".hz-felder label > span:first-child").all_inner_texts()
        assert any(f.startswith("Tag") for f in felder) and not any(f.startswith(("Datum", "Wertpapier")) for f in felder), (art, felder)
        geld = [f for f in felder if re.match("Gebühren|Steuern|Kaufpreis|Ausgezahlt|Stückzinsen|Betrag", f)]
        assert all("Euro" in f or "Fremdwährung" in f or "laut" in f for f in geld), (art, geld)
    wahl.select_option("dividende")
    dlg.locator("summary", has_text="Weitere Angaben").click()
    expect(dlg.locator("label .begriff", has_text="Ex-Tag")).to_be_visible()                    # das Fachwort ist erklärt
    s.sauber()


def test_jede_art_findet_das_papier_beim_namen(seite):
    s = seite()
    p = s.oeffne()
    dlg = _auf(p)
    dlg.get_by_role("button", name="Etwas anderes").click()
    dlg.locator(".hz-liste button", has_text="Split oder Zusammenlegung").click()
    dlg.locator("input[name=isin]").fill("Kranich")
    dlg.locator("[role=option]", has_text="Kranich").first.click()
    dlg.locator("input[name=datum]").fill("2026-03-04")
    dlg.locator("input[name=verh_z]").fill("2")
    dlg.locator("input[name=verh_n]").fill("1")
    with p.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/buchungen")) as r:
        dlg.locator("button[type=submit]").click()
    assert json.loads(r.value.post_data)["buchung"]["isin"] == "ZZ00KRAN0005"


@BREITEN
@pytest.mark.parametrize("zahl, text", [(2, "2 Dateien aus dem überwachten Ordner nicht eingelesen."), (1, "1 Datei aus dem überwachten Ordner nicht eingelesen."), (0, None)])
def test_beiseitegelegte_dateien_stehen_ueber_den_belegen(seite, breite, zahl, text):
    s = seite(breite)
    s.page.route(re.compile(r".*/api/status$"), lambda r: r.fulfill(json=(lambda d: {**d, "eingangsordner": {
        "letzter_lauf": "2026-12-16T09:59:00Z", "ergebnis": "ok", **({"abgewiesen": zahl} if zahl else {})}})(r.fetch().json())))
    p = s.oeffne("#/belege")
    kasten = p.locator("#beiseite")
    if text is None:
        expect(kasten).to_have_count(0)
        return
    expect(kasten).to_contain_text(text)
    kasten.get_by_role("button", name="Was tun?").click()
    expect(p.locator("#erkl-blase")).to_contain_text("Unterordner „abgewiesen“")
    s.foto("beiseite", ganz=False)
    s.sauber()


def test_ergebnis_nennt_belege_deren_datei_weiter_fehlt(seite):
    p = seite(1440).oeffne("#/belege")
    texte = p.evaluate("""async () => { const { uploadErgebnis } = await import('./js/ansichten/hinzufuegen.js');
        const x = n => ({ dateien: [{ datei: 'a.pdf', ergebnis: 'abgewiesen', grund: 'aktive Inhalte' }], summen: {}, von_selbst: {}, nicht_angehaengt: n });
        return [0, 1, 3].map(n => uploadErgebnis(x(n), () => {}).textContent); }""")
    assert "fehlt die Datei" not in texte[0] and "Bei 1 Beleg fehlt die Datei weiterhin." in texte[1] and "Bei 3 Belegen fehlt die Datei weiterhin." in texte[2]

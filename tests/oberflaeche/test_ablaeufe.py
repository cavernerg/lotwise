"""Hauptabläufe der Oberfläche gegen den echten Musterserver, bei 1440 und 390 px.
Fehlende Routen (Import/Export, Bankbericht, Konten) liefert tests/oberflaeche/ersatz.py."""
import io
import json
import re
import urllib.error
import zipfile

import pytest
from playwright.sync_api import expect

from tests.muster import pdf as M
from tests.oberflaeche.belege_muster import bestandsbericht, datei, dividende_pola, kauf_welt
from tests.oberflaeche.conftest import unterwegs
from tests.oberflaeche.texte_pruef import probe_text

BREITEN = [1440, 390]


def eingabe_oeffnen(p, art="Kauf"):
    p.locator("#einBtn:visible, #einBtn2:visible").first.click()
    p.locator("#formular").get_by_role("button", name=art, exact=True).click()
    p.locator("#formular[open] #einForm").wait_for()


def papier_waehlen(p, text, name):
    p.locator("#papierSuche").fill(text)
    p.locator("#papierListe [role=option]", has_text=name).first.wait_for()
    p.locator("#papierListe [role=option]", has_text=name).first.dispatch_event("mousedown")


def toast(p):
    t = p.locator("#toast")
    t.wait_for(state="visible")
    return t.inner_text()


def hochladen(s, *dateien):
    p = s.page
    if "#/belege" not in p.url:
        s.oeffne("#/belege")
    p.set_input_files("#datei", files=list(dateien))
    p.locator("#lauf button", has_text="Ausblenden").wait_for(timeout=300000)   # erst das Ergebnis am Ende hat diesen Knopf
    s.ruhig(timeout=300000)                                                       # und der neue Stand ist geladen
    return s.einzelheiten()


def zeile_kauf(s, datum):
    """Zeile eines Kaufs nach Datum."""
    return s.page.locator("table.t tbody tr.klick", has_text=datum)


def papier_aufklappen(s, datum):
    """Das Papier aufklappen (am Handy: öffnen), zu dem der Kauf vom datum gehört."""
    t = next(t for t in s.ersatz.echt("/api/depot")["tranchen"] if t["datum"] == "-".join(reversed(datum.split("."))))
    name = s.ersatz.echt("/api/depot")["papiere"][t["isin"]]["name"]
    s.page.locator("tr.gruppe", has_text=name).first.click(position={"x": 12, "y": 20})


@pytest.mark.parametrize("breite", BREITEN)
def test_kauf_von_hand_mit_rueckfrage_und_doppeltem(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe?g=kauf")
    eingabe_oeffnen(p)
    papier_waehlen(p, "Welt", "Weltaktien")
    p.fill("#einForm input[name=datum]", "2026-04-08")
    st = p.locator("#einForm input[name=stueck]")
    st.fill("1.080")                                         # mehrdeutig: Rückfrage statt still 1,08 oder 1080
    expect(p.locator("#fz-stueck")).to_contain_text("Sind das 1.080 Stück oder 1,08 Stück?")
    p.click("#speichern")
    expect(p.locator("#esFehlt")).to_contain_text("1 Angabe stimmt noch nicht.")     # gespeichert wird so nichts
    expect(p.locator("#formular[open]")).to_have_count(1)
    p.locator("#fz-stueck button", has_text="1,08").click()
    expect(st).to_have_value("1,08")
    st.fill("12")
    p.fill("#einForm input[name=kurs]", "88,15")
    p.fill("#einForm input[name=gebuehren]", "10,60")
    expect(p.locator("#einForm input[name=gesamt]")).to_have_value("1.068,40")
    p.locator("#speichern:enabled").wait_for()
    s.foto("eingabe-kauf", ganz=False)
    p.click("#speichern")
    p.locator("#warnBox .fr-beide").wait_for()              # Eingabe und vorhandene Buchung vor dem Speichern
    expect(p.locator("#warnBox")).to_contain_text("Ist das ein weiterer Kauf?")
    expect(p.locator("#speichern")).to_be_hidden()
    s.foto("eingabe-doppelt-warnung", ganz=False)
    p.locator("#warnBox button", has_text="Nichts eintragen, zurück zur Eingabe").click()
    expect(p.locator("#warnBox .fr-beide")).to_have_count(0)
    p.click("#speichern")
    p.locator("#warnBox button", has_text="Kauf von 12 Stück am 08.04.2026 eintragen").click()
    p.locator("#toast", has_text="Kauf gespeichert").wait_for()
    p.wait_for_url(re.compile(r"#/papier/ZZ00WELT0001\?.*k=\d+"))
    expect(p.locator("#kaufAuszug mark")).to_contain_text("Beleg fehlt")
    s.foto("eingabe-gespeichert")
    s.sauber()


@pytest.mark.parametrize("breite", BREITEN)
def test_verkauf_vorschau_in_folge_und_ueberverkauf(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/papier/ZZ00WELT0001")
    eingabe_oeffnen(p, "Verkauf")
    papier_waehlen(p, "Welt", "Weltaktien")
    p.fill("#einForm input[name=datum]", "2026-12-14")
    p.fill("#einForm input[name=stueck]", "5")
    p.fill("#einForm input[name=kurs]", "97,50")
    expect(p.locator("#fifoBox .fifo")).to_contain_text("nach FIFO")
    s.foto("eingabe-verkauf-fifo", ganz=False)
    p.fill("#einForm input[name=stueck]", "10000")        # mehr als der Bestand
    expect(p.locator("#fifoBox .fehlerband")).to_contain_text(re.compile(r"Du hast am 14\.12\.2026 nur [\d.,]+ Stück\."))
    p.click("#speichern")
    expect(p.locator("#einForm input[name=stueck]")).to_be_focused()          # gespeichert wird nichts, das Feld ist dran
    expect(p.locator("#formular[open]")).to_have_count(1)
    s.foto("eingabe-verkauf-zuviel", ganz=False)
    p.fill("#einForm input[name=stueck]", "5")
    p.locator("#fifoBox .fifo").wait_for()
    p.click("#speichern")
    p.locator("#toast", has_text="Verkauf gespeichert").wait_for()
    s.sauber()


def test_verbrauchsfolge_lifo_dauerhaft_angezeigt(seite):
    s = seite()
    p = s.oeffne("#/einstellungen/berechnung")
    p.locator(".option", has_text="LIFO").click()
    s.ruhig()                                            # erst ist gespeichert, dann geht es weiter: Das Neuladen bräche das Speichern ab
    for adresse in ("#/uebersicht", "#/kaeufe?g=kauf", "#/papier/ZZ00WELT0001"):                    # überall dort, wo Gewinne stehen
        s.oeffne(adresse)
        expect(p.locator(".rechen-hinweis")).to_have_count(1)
        expect(p.locator(".rechen-hinweis")).to_contain_text("Gerechnet mit: LIFO")
        expect(p.locator(".rechen-hinweis .erkl-text")).to_contain_text("Bank und Finanzamt rechnen nach FIFO")
    eingabe_oeffnen(p, "Verkauf")
    papier_waehlen(p, "Welt", "Weltaktien")
    p.fill("#einForm input[name=datum]", "2026-12-14")
    p.fill("#einForm input[name=stueck]", "5")
    p.fill("#einForm input[name=kurs]", "97,50")
    expect(p.locator("#fifoBox .fifo")).to_contain_text("nach LIFO")
    s.foto("einstellungen-lifo", ganz=False)
    p.keyboard.press("Escape")
    s.oeffne("#/einstellungen/berechnung")
    p.locator(".option", has_text="FIFO").first.click()
    s.ruhig()
    s.oeffne("#/uebersicht")
    expect(p.locator(".rechen-hinweis")).to_have_count(0)
    s.sauber()


@pytest.mark.parametrize("breite", BREITEN)
def test_handkauf_bekommt_beleg_dann_schon_vorhanden(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe?f=beleg:ohne")
    zeile = zeile_kauf(s, "07.04.2026")
    expect(zeile).to_have_count(1)
    expect(zeile).to_contain_text("Beleg fehlt")
    s.foto("kaeufe-ohne-beleg")
    s.oeffne("#/kaeufe?g=kauf")
    vorher = p.locator("#seite .unter").first.inner_text()
    beleg = kauf_welt()
    erg = hochladen(s, datei("Kauf Weltaktien 2026-04-07.pdf", beleg))
    assert "Deiner Buchung zugeordnet" in erg[0]
    s.foto("upload-verknuepft")
    erg = hochladen(s, datei("Kopie.pdf", beleg))   # dieselbe Datei (gleiche Prüfsumme)
    assert "Schon vorhanden" in erg[0]
    s.foto("upload-schon-vorhanden")
    s.oeffne("#/kaeufe?g=kauf")
    expect(p.locator("#seite .unter").first).to_have_text(vorher)      # Zahl der Käufe unverändert
    zeile_kauf(s, "07.04.2026").first.click()
    p.locator("#kaufAuszug button", has_text="Änderungen ansehen").click()
    p.locator("#kaufAuszug .verlauf li", has_text="Beleg zugeordnet").first.wait_for()
    s.foto("kauf-verknuepft-verlauf")
    s.sauber()


def test_upload_mehrere_ergebnisse(seite):
    s = seite()
    k = kauf_welt()
    erg = hochladen(s, datei("Kauf Weltaktien.pdf", k), datei("Polarstern.pdf", dividende_pola("36,99 EUR")),
                    datei("Notiz.txt", b"keine PDF", "text/plain"), datei("Kauf Weltaktien.pdf", k), datei("Neu geladen.pdf", kauf_welt()))
    text = "\n".join(erg)
    for e in ("Deiner Buchung zugeordnet", "Offene Frage", "Schon vorhanden", "Weitere Fassung"):
        assert e in text
    expect(s.page.locator("#lauf")).to_contain_text("1 Datei ist kein Beleg und wurde nicht hochgeladen.")    # keine PDF: gar nicht erst gesendet
    expect(s.page.locator("#lauf .lauf-summen")).to_have_text("1 deiner Buchung zugeordnet, 1 Frage, 2 schon vorhanden")       # eine Zeile mit Summen
    s.foto("upload-stapel")
    s.sauber(erlaubt=("Failed to load resource",))


def test_derselbe_vorgang_oder_ein_weiterer(seite):
    s = seite()
    p = s.page
    erg = hochladen(s, datei("Kauf Weltaktien 14 Stück.pdf", kauf_welt(stueck="14", kurswert="1.234,10", belastung="1.244,70", beleg="4711000002 / 000002")))
    assert "Offene Frage" in erg[0], erg
    p.locator("#lauf .ergebnisse a", has_text="Frage klären").first.click()
    reihe = p.locator("#pfall .fr-antworten").first
    for a in ("Ja, ", "Nein, ein weiterer Kauf über"):
        expect(reihe).to_contain_text(a)
    expect(reihe).not_to_contain_text("nur dazulegen")                        # die Handeingabe hat keinen Beleg: führt nicht zum Ziel
    expect(p.locator("#pfall .knopf.haupt")).to_have_count(0)                  # andere Stückzahl: Lotwise empfiehlt nichts
    expect(p.locator(".fr-angaben mark").first).to_be_visible()
    s.foto("pruefpunkt-doppelt")
    p.locator("#pfall button", has_text="Nein, ein weiterer Kauf über").click()
    p.locator("#toast", has_text="Erledigt").wait_for()
    s.sauber(erlaubt=("Failed to load resource",))


def _proben_vom_server(s, dok_id):
    return s.ersatz.echt(f"/api/dokumente/{dok_id}")["extrakte"][0]


@pytest.mark.parametrize("breite", BREITEN)
def test_rechenprobe_zeigt_den_beleg_und_die_proben_des_servers(seite, breite):
    """Echter Leser, echtes Muster-PDF: die Gutschrift lautet 36,99 €, gerechnet wären es 36,97 €. Die Seite zeigt genau die
    gelesenen Werte und das Urteil des Servers; „Buchen“ bleibt gesperrt, weil eine Probe nicht aufgeht."""
    s = seite(breite)
    p = s.page
    erg = hochladen(s, datei("Dividende Polarstern.pdf", dividende_pola("36,99 EUR")))
    assert "Offene Frage" in erg[0]
    p.locator("#lauf .ergebnisse a", has_text="Frage klären").first.click()
    p.locator("#probe tr").first.wait_for()
    if breite <= 760:
        p.locator("#belegVorschau > summary").click()                          # am Handy auf Antippen
    p.locator(".blatt-bild img").wait_for()
    s.ruhig()                                                                  # Fall ganz geladen, Proben gerechnet
    dok_id = int(re.search(r"/api/dokumente/(\d+)/", p.locator(".blatt-bild img").get_attribute("src")).group(1))
    ex = _proben_vom_server(s, dok_id)
    v = ex["daten"]["vorgaenge"][0]
    s.aufklappen("#einzelheiten")
    felder = p.locator("#einzelheiten table.felder").inner_text()
    assert "36,99 €" in felder and "36,97" not in felder                     # genau der Wert des Belegs
    assert f"{float(v['brutto_eur']):.2f}".replace(".", ",") + " €" in felder
    assert ex["daten"]["fehlend"] == []
    expect(p.locator("#pfall table.felder input")).to_have_count(0)                  # nichts fehlt, also kein Eingabefeld
    probe = p.locator("#probe").inner_text()
    for pr in ex["proben"]:                                                    # was aufgeht, steht unter den Einzelheiten; was nicht, als Rechnung
        if pr["ok"] and pr["soll"] is not None:
            expect(p.locator("#einzelheiten .fr-stimmt", has_text=probe_text(pr["name"])).locator(".haken.ok")).to_have_count(1)
    assert any(not pr["ok"] for pr in ex["proben"]) and "Unterschied" in probe
    assert "36,97" in probe and "?" not in probe                                # errechneter Wert (soll vom Server) statt Fragezeichen
    expect(p.locator("#probe .r.offen")).to_contain_text("0,02")
    s.foto("pruefpunkt")
    # Sackgasse vermeiden: trotzdem buchen nennt die Abweichung und verlangt eine zweite Bestätigung
    p.locator("#trotzdem").click()
    p.locator("#formular", has_text="Der Beleg sagt 36,99 €, errechnet sind 36,97 €. Unterschied 0,02 €.").wait_for()
    knopf = p.locator("#formular button.haupt")
    expect(knopf).to_have_text("36,99 € laut Beleg nehmen")
    expect(p.locator("#formular button", has_text="Abbrechen")).to_be_focused()
    expect(knopf).to_be_disabled()                                              # ohne den Haken geht nichts hinaus
    s.foto("pruefpunkt-trotzdem", ganz=False)
    p.locator("#formular input[name=bestaetigt]").check()
    with p.expect_request(lambda r: re.search(r"/api/pruefliste/\d+$", r.url) and r.method == "POST") as a:
        knopf.click()
    body = json.loads(a.value.post_data)
    assert body["antwort"] == "beleg_stimmt" and body["werte"] == {"trotzdem": True}
    p.locator("#toast", has_text="Erledigt").wait_for()
    pp = s.ersatz.echt("/api/pruefliste?status=erledigt")["pruefpunkte"]
    assert any(x["art"] == "rechenprobe" and x["daten"].get("bestaetigte_proben") for x in pp)
    s.sauber()


def test_rechenprobe_server_lehnt_buchen_mit_offener_probe_ab(seite):
    """Ohne ausdrückliches „trotzdem“ bucht der Server einen Beleg mit offener Probe nicht (409 probe_offen)."""
    s = seite()
    erg = hochladen(s, datei("Dividende Polarstern.pdf", dividende_pola("36,99 EUR")))
    assert "Offene Frage" in erg[0]
    pp = next(x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "rechenprobe")
    with pytest.raises(urllib.error.HTTPError) as e:
        s.ersatz.echt(f"/api/pruefliste/{pp['id']}", {"antwort": "beleg_stimmt", "werte": {}})
    assert e.value.code == 409 and json.loads(e.value.read())["fehler"]["grund"] == "probe_offen"


@pytest.mark.parametrize("breite", BREITEN)
def test_eingang_ohne_beleg_aus_dem_abgleich(seite, breite):
    """Echter Abgleich: Depotauszug mit 40 Lindenhof mehr als die App; echter Prüfpunkt; nach dem Eintrag stimmt alles."""
    s = seite(breite)
    p = s.page
    erg = hochladen(s, datei("Kundenreporting 30.09.2026.pdf", bestandsbericht(s.ersatz.echt("/api/depot"), mehr={"ZZ00LIND0009": 40})))
    assert len(erg) == 1 and "Depotauszug, mit deinem Bestand verglichen" in erg[0], erg
    expect(p.locator("#lauf")).to_contain_text("1 Frage, 1 Depotauszug verglichen")
    expect(p.locator("#lauf")).to_contain_text("9 von 10 Papieren stimmen")
    s.oeffne("#/abgleich")
    expect(p.locator("#seite")).to_contain_text("1 Abweichung")
    s.foto("abgleich-abweichung")
    pp = next(x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["art"] == "eingang_ohne_beleg")
    s.oeffne(f"#/belege?p={pp['id']}")
    # Vorschläge des Servers: zum Börsenwert oder eigener Einstand (Stück vorbelegt)
    vs = p.locator(".vorschlaege .vorschlag")
    expect(vs.first.locator("button")).to_have_text(re.compile(r"^Eingang von 40 Stück am 16\.09\.2026 mit [\d.]+,\d\d\s€ \(geschätzt\) eintragen$"))
    eigen = vs.filter(has=p.locator("input[name=netto]")).first
    expect(eigen.locator("input[name=stueck]")).to_have_value("40")
    eigen.locator("input[name=netto]").fill("1.080,00")
    s.foto("pruefpunkt-eingang")
    with p.expect_request(lambda r: f"/api/pruefliste/{pp['id']}" in r.url and r.method == "POST") as a:
        eigen.locator("button[data-vorschlag]").click()
    buchung = json.loads(a.value.post_data)["werte"]["buchung"]
    assert buchung["stueck"] == 40 and buchung["netto"] == 1080 and buchung["isin"] == "ZZ00LIND0009"
    p.locator("#toast", has_text="Erledigt").wait_for()
    s.oeffne("#/abgleich")
    expect(p.locator("#seite")).to_contain_text("Papiere stimmen überein")
    s.sauber()


@pytest.mark.parametrize("breite", BREITEN)
def test_einstand_eintragen_und_rueckgaengig(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe?k=10")                          # Nordlicht 2016: Einstand aus den Steuerunterlagen (≈)
    p.locator("#kaufAuszug button", has_text="Kaufpreis eintragen").click()
    p.fill("#formular input[name=einstand]", "1.900,00")
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="Kaufpreis gespeichert").wait_for()
    p.locator("#kaufAuszug .ka-hinweise li", has_text="Kaufpreis von dir eingetragen").wait_for()
    s.foto("einstand-eingetragen", ganz=False)
    p.locator("#toast button", has_text="Rückgängig").click()
    p.locator("#kaufAuszug .ka-hinweise button", has_text="Kaufpreis eintragen").wait_for()
    s.sauber()


def test_einstand_offen_ueber_pruefpunkt(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    expect(p.locator("tr.offen-z")).to_have_count(1)
    s.oeffne("#/belege?t=pruefen&p=1")
    p.fill("#pfall input[name=netto]", "950,00")
    p.locator("#pfall button", has_text="Kaufpreis speichern").click()
    p.locator("#toast", has_text="Erledigt").wait_for()
    s.oeffne("#/kaeufe?g=kauf")
    expect(p.locator("tr.offen-z")).to_have_count(0)
    s.sauber()


def _kurs_veraltet(route):
    r = route.fetch()
    j = json.loads(r.text())
    j["kursstand"]["ZZ00KRAN0005"] = {"datum": "2026-12-01", "quelle": "yahoo", "veraltet": True}
    route.fulfill(status=200, headers={"Content-Type": "application/json", "ETag": '"x"'}, body=json.dumps(j))


@pytest.mark.parametrize("breite", BREITEN)
def test_fehlender_kurs_handkurs(seite, breite):
    s = seite(breite)
    s.page.route(re.compile(r".*/api/depot$"), _kurs_veraltet)
    p = s.oeffne("#/papier/ZZ00KRAN0005")
    expect(p.locator("#kursAlt mark")).to_contain_text("Kurs vom 01.12.2026")
    s.oeffne("#/uebersicht")
    # Der Tag der Schlusskurse bleibt stehen; daneben nennt die Übersicht das Papier mit dem alten Kurs
    expect(p.locator(".ub-kurse")).to_have_text("Schlusskurse vom 15.12.2026", use_inner_text=True)
    expect(p.locator("#seite")).to_contain_text("1 Papier mit altem Kurs, vom 01.12.2026")
    s.oeffne("#/papier/ZZ00KRAN0005")
    p.locator("#kursAlt button", has_text="Kurs eintragen").click()
    expect(p.locator("#formular input[name=datum]")).to_have_value("")           # nie still „heute“
    p.fill("#formular input[name=datum]", "2026-12-15")
    p.fill("#formular input[name=kurs]", "20")
    p.locator("#formular .warn:visible").wait_for()           # über 20 % Abweichung: Warnung, speichern geht trotzdem
    s.foto("handkurs", ganz=False)
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="Kurs von Hand gespeichert").wait_for()
    s.sauber()


@pytest.mark.parametrize("breite", BREITEN)
def test_handkurs_datum_geprueft_und_wieder_geloescht(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/papier/ZZ00KRAN0005")
    knopf = p.locator("#seite button", has_text="Kurs eintragen")
    if breite == 390:
        s.aufklappen("#h-kurs .k-knopf")
    knopf.click()
    p.fill("#formular input[name=kurs]", "13")
    gesendet = []
    p.on("request", lambda r: gesendet.append(r.url) if r.method == "POST" else None)
    for falsch in ("2062-12-15", "0202-12-15", ""):
        p.fill("#formular input[name=datum]", falsch)
        p.locator("#formular button[type=submit]").click()
        expect(p.locator("#formular #fehlt-datum")).to_contain_text("höchstens heute")
    assert gesendet == []
    p.fill("#formular input[name=datum]", "2026-12-14")
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="Kurs von Hand gespeichert").wait_for()
    s.ruhig()
    knopf.click()
    zeile = p.locator("#formular li", has_text="14.12.2026")
    expect(zeile).to_contain_text("13,00")
    s.foto("handkurs-liste", ganz=False)
    zeile.locator("button").click()                                          # ein Klick; „Rückgängig“ steht in der Meldung (test_ein_klick.py)
    p.locator("#toast", has_text="Kurs von Hand gelöscht").wait_for()
    s.ruhig()
    knopf.click()
    s.ruhig()
    assert p.locator("#formular li").count() == 0
    s.sauber()


@pytest.mark.parametrize("breite", BREITEN)
def test_wie_lief_dieser_kauf_in_drei_klicks(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/uebersicht")
    p.locator("#nav a, #tabbar a").filter(has_text=re.compile("^Papiere$")).locator("visible=true").first.click()     # 1
    papier_aufklappen(s, "20.11.2018")                                                              # 2
    zeile_kauf(s, "20.11.2018").first.click()                                                       # 3
    expect(p.get_by_role("region", name="Kauf vom 20.11.2018")).to_contain_text("Was dieser Kauf gebracht hat")
    p.wait_for_url(re.compile(r"k=\d+"))
    p.keyboard.press("Escape")
    p.locator("#kaufAuszug").wait_for(state="detached")
    p.wait_for_url(lambda u: "k=" not in u)
    s.sauber()


@pytest.mark.parametrize("breite", BREITEN)
def test_zeitraum_bleibt_ueber_seiten(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/kaeufe?g=kauf")
    p.locator(".seitenkopf .zeitraum select").select_option(label="3 Jahre")
    ziel = p.locator("#nav a, #tabbar a").filter(has_text="Dividenden").locator("visible=true").first
    expect(ziel).to_have_attribute("href", re.compile("zr=3j"))                    # die Navigation kennt den neuen Zeitraum
    ziel.click()
    p.wait_for_url(re.compile(r"#/ertraege.*zr=3j"))
    expect(p.locator("#seite .unter").first).to_contain_text("letzten 3 Jahren")
    s.oeffne("#/kaeufe?zr=3j&k=3")
    expect(p.locator("#kaufAuszug .re")).to_contain_text("Bestand zu Beginn des Zeitraums")
    s.oeffne("#/uebersicht?zr=j2024")
    expect(p.locator(".ub-titel")).to_contain_text("Depotwert am 31.12.2024")
    s.foto("uebersicht-2024")
    s.sauber()


def test_kaeufe_zusammenlegen_und_auswahl(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    euro = lambda t: float(t.replace("€", "").replace(".", "").replace(",", ".").replace("−", "-").strip() or 0)
    einsatz = [euro(t) for t in p.locator("table.t tbody tr.klick td[data-sp=einsatz]").all_inner_texts()]
    assert abs(sum(einsatz) - euro(p.locator("table.t tfoot td[data-sp=einsatz]").inner_text())) < 0.02   # Summenzeile = Summe der Zeilen
    p.get_by_label("Ansicht", exact=True).select_option(label="Eine Zeile je Papier")
    p.locator("tr.gruppe").first.wait_for()
    s.foto("kaeufe-je-papier")
    p.get_by_label("Ansicht", exact=True).select_option(label="Eine Zeile je Kauf")
    boxen = p.locator("td.wahl input")
    boxen.nth(0).check(); boxen.nth(2).check(); boxen.nth(4).check()
    expect(p.locator(".auswahl")).to_contain_text("3 Käufe")
    s.foto("kaeufe-auswahl")
    p.locator(".auswahl button", has_text="Zusammen ansehen").click()
    expect(p.locator("#kaufAuszug h2")).to_contain_text("3 Käufe zusammen")
    s.foto("kaeufe-auswahl-detail")
    s.sauber()


def test_allgemeine_maske_aus_den_regeln(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    p.locator("#einBtn").click()
    p.locator("#formular").get_by_role("button", name="Etwas anderes").click()
    p.locator("#formular .hz-liste button", has_text="Split oder Zusammenlegung").click()
    p.locator("#formular select[name=art]").wait_for()
    for feld in ("isin", "datum", "verh_z", "verh_n"):
        expect(p.locator(f"#formular [name={feld}]")).to_have_count(1)
    p.fill("#formular [name=isin]", "ZZ00HAFN0011")
    p.fill("#formular [name=datum]", "2026-11-02")
    p.fill("#formular [name=verh_z]", "2")
    p.fill("#formular [name=verh_n]", "1")
    s.foto("allgemeine-maske", ganz=False)
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="gespeichert").wait_for()
    s.sauber()


def test_beleg_kommt_nicht(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?k=9")
    with p.expect_request(lambda r: "/korrekturen" in r.url and r.method == "POST") as a:
        p.locator("#kaufAuszug button", has_text="Es gibt keinen Beleg").click()
    assert json.loads(a.value.post_data)["aenderungen"] == {"beleg_erwartet": False}
    p.locator("#toast", has_text="Vermerkt").wait_for()
    s.sauber()


def test_beleg_endgueltig_loeschen(seite):
    s = seite()
    p = s.page
    erg = hochladen(s, datei("Polarstern.pdf", dividende_pola("36,99 EUR")))
    assert "Offene Frage" in erg[0]
    s.oeffne("#/belege?t=alle")
    zeile = p.locator("table.t tbody tr", has_text="Polarstern.pdf")
    assert zeile.get_by_role("button", name="Neu lesen, löschen …: ").bounding_box()["height"] < 40        # eine Zeile, nicht vier
    zeile.get_by_role("button", name="Neu lesen, löschen …: ").click()
    zeile.get_by_role("button", name="Löschen …", exact=True).click()
    expect(p.locator("#formular")).to_contain_text("nicht rückgängig")
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="gelöscht").wait_for()
    p.locator("table.t tbody tr", has_text="Polarstern.pdf").wait_for(state="detached")
    s.sauber()


LOTWISE_CSV = """Datum;Art;ISIN;Papiername;Stück;Kurs;Gebühren;Betrag;Notiz
2026-06-01;kauf;ZZ00HAFN0011;Hafen Kapital Fonds;5;72;0;360;Import
2016-02-10;kauf;ZZ00WELT0001;Weltaktien ETF;40;41,2;9,9;1657,9;Import
2026-06-01;kauf;ZZ00HAFN0011;Hafen Kapital Fonds;5;72;0;360;Import
2026-07-01;kauf;ZZ00HAFN0011;Hafen Kapital Fonds;1.500;0,1;0;150;Import
2026-08-03;kauf;ZZ00NEUE0012;Neue Muster AG;3;100;0;300;Import
2026-01-15;kauf;ZZ99BSPL0001;Beispiel Aktie AG;10;25,5;4,9;259,9;Beispiel: kauf [lotwise beispiel]
""".encode("utf-8")


def test_import_vorschau_bleibt_wenn_die_seite_sich_neu_aufbaut(seite):
    """Nach einer Übernahme baut sich die Seite neu auf. Wer da schon die nächste Datei gewählt hat, behält deren Vorschau."""
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    p.set_input_files("#importDatei", files=[datei("lotwise.csv", LOTWISE_CSV, "text/csv")])
    p.locator("#importVorschau table.t").wait_for()
    p.locator("#importVorschau tbody tr", has_text="1.500").locator("input").uncheck()

    halten, marken = [], "performance.getEntriesByName('lotwise:gezeichnet').length"
    p.route("**/api/import?vorschau=1", halten.append)
    war = p.evaluate(marken)
    p.locator("#importVorschau button", has_text="einlesen").click()
    p.locator("#toast", has_text="später").wait_for()
    p.set_input_files("#importDatei", files=[datei("lotwise.csv", LOTWISE_CSV, "text/csv")])
    unterwegs(p, halten)
    p.wait_for_function(f"war => {marken} > war && document.documentElement.dataset.anfragen === '1'", arg=war)     # die Seite steht neu, offen ist nur noch die Vorschau
    halten[0].continue_()
    p.locator("#importVorschau tbody tr", has_text="aus dieser Datei schon übernommen").first.wait_for()
    s.sauber()


def test_import_lotwise_csv_mit_frage_treffer_und_neuem_papier(seite):
    """Echte Vorschau und Übernahme: Frage nach dem Zahlenformat, schon gebucht, gleiche Zeile derselben Datei,
    vorausgewählt nur „neu“, unbekanntes Papier und „schon gebucht“ nur ausdrücklich, Stapel zurücknehmen."""
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    expect(p.locator("a", has_text="deutsch")).to_have_attribute("href", "/api/import/vorlage.csv?sprache=de")
    expect(p.locator("a", has_text="englisch")).to_have_attribute("href", "/api/import/vorlage.csv?sprache=en")
    p.set_input_files("#importDatei", files=[datei("lotwise.csv", LOTWISE_CSV, "text/csv")])
    p.locator("#importVorschau table.t").wait_for()
    v = p.locator("#importVorschau")
    for e in ("neu", "schon gebucht", "gleich wie Zeile 2", "Papier unbekannt", "übersprungen", "Beispielzeile"):   # Zeilen zählen ab der Kopfzeile
        expect(v).to_contain_text(e)
    pu = v.locator("tbody tr", has_text="Papier unbekannt").first.locator("input")
    sg = v.locator("tbody tr", has_text="schon gebucht").first.locator("input")
    expect(pu).not_to_be_checked()
    expect(sg).not_to_be_checked()
    expect(sg).to_be_enabled()
    sg.check()
    expect(v.locator("tbody tr", has_text="schon gebucht").first).to_contain_text("Kauf von 40 Stück am 10.02.2016")   # welche Buchung das ist
    vergleich = v.locator("tr.vorschau-z:visible")
    expect(vergleich.filter(has_text="Zeile 3 der Datei")).to_contain_text("Genau so ist die Zeile schon eingetragen.")
    expect(vergleich.filter(has_text="Zeile 4 der Datei")).to_contain_text("Dieselbe Zeile steht in der Datei schon weiter oben.")
    sg.uncheck()
    pu.check()                                                       # neues Papier ausdrücklich mit übernehmen
    v.locator("tbody tr", has_text="1.500").locator("input").uncheck()           # Zeile 5 erst später
    s.foto("import-vorschau")
    with p.expect_request(lambda r: r.url.endswith("/api/import") and r.method == "POST") as anf:
        p.locator("#importVorschau button", has_text="einlesen").click()
    body = anf.value.post_data_buffer.decode("utf-8", "replace")
    assert '"isin": "ZZ00NEUE0012"' in body or '"isin":"ZZ00NEUE0012"' in body
    p.locator("#toast", has_text="später").wait_for()                              # Teilübernahme: Rest später
    p.set_input_files("#importDatei", files=[datei("lotwise.csv", LOTWISE_CSV, "text/csv")])   # dieselbe Datei noch einmal
    zeile2 = p.locator("#importVorschau tbody tr", has_text="aus dieser Datei schon übernommen").first
    expect(zeile2.locator("input")).to_be_disabled()
    expect(zeile2.locator("input")).not_to_be_checked()
    expect(p.locator("#importVorschau .hinweis", has_text="schon übernommen")).to_have_count(1)     # Rest später: Hinweis
    p.locator("#importVorschau button", has_text="Verwerfen").click()
    p.locator("button", has_text="Zurücknehmen").first.click()
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="Einlesen zurückgenommen").wait_for()
    s.ruhig()                                                        # die Meldung kommt vor dem Neuzeichnen, das die Auswahl zurücksetzt
    p.locator("#exportFormat").select_option(label="Wealthfolio")
    with p.expect_download() as d:
        p.locator("a", has_text="Datei laden").click()
    assert d.value.suggested_filename == "wealthfolio.csv"
    with p.expect_download() as d:
        p.locator("a", has_text="Gesamtexport laden").click()
    assert d.value.suggested_filename == "gesamt.zip"
    s.sauber()


def test_gewaehltes_exportformat_bleibt_beim_neuaufbau(seite):
    """Baut sich die Seite neu auf (nach jeder Änderung), bleibt das Format gewählt, und „Datei laden“ gibt genau diese Datei."""
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    p.locator("#exportFormat").select_option(label="Wealthfolio")
    p.evaluate("async () => { document.querySelector('#exportFormat').dataset.alt = '1'; await (await import('/js/ansichten/aktionen.js')).neuLaden(); }")
    p.locator("#exportFormat:not([data-alt])").wait_for()
    expect(p.locator("#exportFormat")).to_have_value("wealthfolio.csv")
    with p.expect_download() as d:
        p.locator("a", has_text="Datei laden").click()
    assert d.value.suggested_filename == "wealthfolio.csv"
    s.sauber()


def test_import_frage_nach_dem_zahlenformat(seite):
    """Nur Zahlen wie 75.250: Tausender oder Dezimal? Die Frage kommt vom Server, die Antwort lädt die Vorschau neu."""
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    csv = "Datum;Art;ISIN;Papiername;Stück;Kurs;Betrag;Notiz\n2026-07-01;kauf;ZZ00HAFN0011;Hafen Kapital Fonds;2;75.250;150.500;Import\n".encode()
    p.set_input_files("#importDatei", files=[datei("frage.csv", csv, "text/csv")])
    p.locator("#importVorschau [data-frage=dezimal]").wait_for()
    expect(p.locator("#importVorschau button", has_text="einlesen")).to_be_disabled()
    s.foto("import-frage", ganz=False)
    with p.expect_request(lambda r: "vorschau=1" in r.url) as a:
        p.locator("#importVorschau [data-antwort=punkt]", has_text="75.250 als 75,25 lesen").click()
    assert b'"dezimal": "punkt"' in a.value.post_data_buffer or b'{"dezimal":"punkt"}' in a.value.post_data_buffer
    p.locator("#importVorschau button:enabled", has_text="1 Zeile einlesen").wait_for()
    expect(p.locator("#importVorschau table.t")).to_contain_text(re.compile(r"75,25|150,50"))
    s.sauber()


def test_import_zip_der_belege(seite):
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        z.writestr("2026/Kauf Weltaktien.pdf", kauf_welt())
        z.writestr("2026/Dividende Polarstern.pdf", dividende_pola())
    p.set_input_files("#importDatei", files=[datei("belege.zip", puffer.getvalue(), "application/zip")])
    expect(p.locator("#importVorschau")).to_contain_text("Belege (ZIP)")
    p.locator("#importVorschau button", has_text="Belege einlesen").click()
    expect(p.locator("#importVorschau .lauf")).to_contain_text("2 Dateien", timeout=300000)   # zwei PDFs im Kindprozess: unter Last langsam
    assert any("Deiner Buchung zugeordnet" in z for z in s.einzelheiten("#importVorschau"))
    s.foto("import-zip")
    s.sauber()


def test_zuordnung_ignorieren_und_zuruecknehmen(seite):
    """Unbekannte Depotnummer: ignorieren, dann unter Einstellungen „Doch verwenden“."""
    s = seite()
    p = s.page
    fremd = M.pdf(M.abrechnung(name=("WELTAKTIEN ETF BEISPIEL",), wkn="ZZWELT", isin="ZZ00WELT0001", stueck="3", kurs="90,00", schluss="01.12.2026 / 10:00",
                              geld=(("Kurswert", "EUR", "270,00"),), ende=(("Belastung", "EUR", "270,00"),), depot="8888888 05", konto="8888888 05",
                              valuta="03.12.2026", datum="2. Dezember 2026"))
    erg = hochladen(s, datei("Fremdes Depot.pdf", fremd))
    assert "Offene Frage" in erg[0], erg
    p.locator("#lauf .ergebnisse a", has_text="Frage klären").first.click()
    p.locator("#pfall", has_text="…05").wait_for()
    s.foto("pruefpunkt-depot", ganz=False)
    p.locator("#pfall button", has_text="Nicht meins").first.click()
    p.locator("#formular button.haupt").click()
    p.locator("#toast", has_text="Erledigt").wait_for()
    s.oeffne("#/einstellungen/depots")
    zeile = p.locator("table.t tbody tr", has_text="wird nicht verwendet")
    zeile.wait_for()
    zeile.locator("button", has_text="Doch verwenden").click()
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="Wird wieder verwendet").wait_for()
    s.sauber()


def test_abgelaufene_anmeldung_eingaben_bleiben(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    eingabe_oeffnen(p)
    papier_waehlen(p, "Kranich", "Kranich")
    p.fill("#einForm input[name=datum]", "2026-12-01")
    p.fill("#einForm input[name=stueck]", "7")
    p.fill("#einForm input[name=kurs]", "12,50")
    p.locator("#speichern:enabled").wait_for()
    p.route(re.compile(r".*/api/buchungen$"), lambda r: r.fulfill(status=401, body=""))
    p.click("#speichern")
    p.locator("#baender .fehlerband", has_text="abgelaufen").wait_for()
    expect(p.locator("#formular[open]")).to_have_count(1)
    expect(p.locator("#einForm input[name=stueck]")).to_have_value("7")
    expect(p.locator("#baender a", has_text="Neu anmelden")).to_have_attribute("target", "_blank")
    s.foto("anmeldung-abgelaufen", ganz=False)
    p.unroute(re.compile(r".*/api/buchungen$"))
    p.locator("#formular .dlg-baender button", has_text="Erneut versuchen").click()     # das Band steht auch im offenen Dialog
    p.locator("#baender .fehlerband").wait_for(state="detached")
    p.click("#speichern")
    p.locator("#toast", has_text="Kauf gespeichert").wait_for()
    s.sauber(erlaubt=("401",))


def test_keine_verbindung_nur_lesen(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    p.route(re.compile(r".*/api/.*"), lambda r: r.abort())
    p.evaluate("window.dispatchEvent(new Event('lotwise:neu'))")
    p.locator("#baender .fehlerband", has_text="Keine Verbindung").wait_for()
    expect(p.locator("table.t tbody tr").nth(5)).to_be_attached()          # geladener Stand bleibt stehen
    expect(p.locator("#einBtn")).to_have_attribute("aria-disabled", "true")
    s.foto("offline", ganz=False)
    s.sauber(erlaubt=("Failed to load resource", "ERR_FAILED"))


def test_stueckzinsen_nur_bei_anleihen(seite):
    s = seite()
    p = s.oeffne("#/kaeufe?g=kauf")
    eingabe_oeffnen(p)
    papier_waehlen(p, "Welt", "Weltaktien")
    expect(p.locator("#einForm input[name=stueckzinsen]")).to_be_hidden()
    papier_waehlen(p, "Kupfer", "Kupferberg")
    p.locator("#einForm input[name=stueckzinsen]").wait_for()
    p.fill("#einForm input[name=datum]", "2026-12-01")
    p.fill("#einForm input[name=stueck]", "1000")
    p.fill("#einForm input[name=kurs]", "99,50")
    p.fill("#einForm input[name=stueckzinsen]", "12,30")
    with p.expect_request(lambda r: "pruefen=1" in r.url) as a:
        p.locator("#speichern:enabled").wait_for()
    b = json.loads(a.value.post_data)["buchung"]
    assert b["stueckzinsen"] == 12.3 and b["einheit"] == "prozent" and b["brutto"] == 995 and b["netto"] == 1007.3
    s.sauber()


def test_storno_ohne_original_und_mehrere_belege(seite):
    """Storno einer Dividende ohne gebuchtes Original: Buchung wählen und zuordnen; mehrere Belege in einer Datei: „nur ein Beleg“."""
    from tests.muster import pdf as M
    from tests.oberflaeche.belege_muster import POLA
    s = seite()
    # Handeingabe der Dividende mit anderer Stückzahl: das Storno passt nicht genau, die Buchung ist aber Kandidat
    s.ersatz.echt("/api/buchungen", {"buchung": {"art": "dividende", "isin": "ZZ00POLA0004", "datum": "2026-12-10", "ex_tag": "2026-12-04",
                                                 "stueck": 120, "brutto": 66.0, "steuern": 16.6, "netto": 49.4, "depot": "eigen", "quelle": "hand"}})
    storno = M.pdf(M.ertrag(**{**POLA, "titel": "Storno einer Dividendengutschrift"}, umrechnung=("USD", "1,0512000000"),
                            wert=("Belastung mit Wert", "10.12.2026", "36,97 EUR"), konto_satz="Wir belasten den Betrag von 36,97 EUR Ihrem Konto 9999999 00."))
    zwei = M.pdf(M.abrechnung() + M.abrechnung(titel="Verkauf", beleg="1234567999 / 123456"))
    erg = hochladen(s, datei("Storno Polarstern.pdf", storno), datei("Zwei Belege.pdf", zwei))
    assert sum("Offene Frage" in e for e in erg) == 2, erg
    pp = s.ersatz.echt("/api/pruefliste")["pruefpunkte"]
    st = next(x for x in pp if x["unterart"] in ("storno_ohne_original", "teilstorno"))
    mb = next(x for x in pp if x["unterart"] == "mehrere_belege")
    p = s.oeffne(f"#/belege?t=pruefen&p={mb['id']}")
    fall = p.locator("#pfall")
    fall.locator("button", has_text="Nur ein Beleg").wait_for()
    expect(fall.locator(".knopf.haupt")).to_have_text("Einzeln hochladen")         # überschreibt nichts und trägt nichts falsch ein
    s.oeffne(f"#/belege?t=pruefen&p={st['id']}")
    s.aufklappen("#trotzdem-jetzt")
    fall.locator("legend", has_text="Zu welcher Buchung").wait_for()
    if not fall.locator("input[name=storno-ziel]:checked").count():
        expect(fall.locator("[data-antwort=gehoert_zu]")).to_be_disabled()
        fall.locator("input[name=storno-ziel]:visible").first.check()
    expect(fall.locator("input[name=storno-ziel]").first).to_be_visible()
    expect(fall.locator("[data-antwort=gehoert_zu]")).to_have_text(re.compile(r"^Dividende vom \d\d\.\d\d\.\d{4} über .* aufheben$"))
    fall.locator("[data-antwort=gehoert_zu]").click()                            # andere Stückzahl: 422, Hinweis, Teil storniert wird Hauptaktion
    fall.locator("mark", has_text="nur ein Teil").wait_for()
    expect(fall.locator(".knopf.haupt")).to_have_text(re.compile(r"^Dividende vom 10\.12\.2026 nur um 36,97\s€ verringern$"))
    expect(fall.locator("h2").first).to_have_text("Wartet auf den stornierten Beleg")
    s.foto("pruefpunkt-storno", ganz=False)
    gesendet = []
    def doppelt(route):                                                           # erstes Senden: Bedenken des Servers (409)
        gesendet.append(json.loads(route.request.post_data))
        if len(gesendet) == 1:
            return route.fulfill(status=409, content_type="application/json",
                                 body=json.dumps({"fehler": {"code": "konflikt", "grund": "doppelt_verdacht", "text": "Gleiches Storno vom 10.12.2026 schon angerechnet."}}))
        route.continue_()
    p.route(re.compile(r".*/api/pruefliste/\d+$"), doppelt)
    fall.locator("button", has_text="nur um").click()
    p.locator("#formular li", has_text="schon angerechnet").wait_for()
    p.locator("#formular input[name=bestaetigt]").check()
    with p.expect_request(lambda r: re.search(r"/api/pruefliste/\d+$", r.url) and r.method == "POST") as zweite:
        p.locator("#formular button.haupt").click()
    werte = json.loads(zweite.value.post_data)["werte"]                       # aus der Anfrage selbst, nicht aus dem Umleiter
    assert werte["trotzdem"] is True and werte["buchung_id"] == gesendet[0]["werte"]["buchung_id"]
    s.sauber(erlaubt=("422", "409"))


def test_verknuepfung_loesen_mit_reihenfolge(seite):
    """Beleg an der Handeingabe: Verknüpfung lösen. Bestätigt ein anderer Beleg die Buchung (409), nennt der Dialog die Schritte."""
    s = seite()
    hochladen(s, datei("Kauf Weltaktien.pdf", kauf_welt()))
    b = next(x for x in s.ersatz.echt("/api/buchungen?isin=ZZ00WELT0001")["buchungen"] if x["datum"] == "2026-04-07")
    p = s.oeffne(f"#/kaeufe?k={b['id']}")
    knopf = p.locator("#kaufAuszug button", has_text="Vom Beleg lösen")
    knopf.wait_for()
    einmal = []
    def konflikt(route):
        if route.request.method != "DELETE" or einmal:
            return route.continue_()
        einmal.append(1)
        route.fulfill(status=409, content_type="application/json",
                      body=json.dumps({"fehler": {"code": "konflikt", "grund": "bestaetigt_durch", "text": "x", "dokument_id": 9, "buchungen": [b["id"], 77]}}))
    p.route(re.compile(r".*/api/buchungen/\d+/belege/\d+$"), konflikt)
    knopf.click()
    p.locator("#formular button[type=submit]").click()
    schritte = p.locator("#formular ol.schritte")
    schritte.wait_for()
    t = schritte.inner_text()
    assert t.index("zurücknehmen") < t.index("anderen Beleg") < t.index("dann diese Zuordnung") and "Buchung 77" in t
    expect(p.locator("#formular ol.schritte a[href='/api/dokumente/9/datei']")).to_have_count(1)
    s.foto("verknuepfung-loesen", ganz=False)
    p.locator("#formular button[type=submit]").click()                          # zweiter Versuch geht an den echten Server
    p.locator("#toast", has_text="Vom Beleg gelöst").wait_for()
    s.sauber(erlaubt=("409",))


def test_import_frage_erst_beim_uebernehmen(seite):
    """422 mit fehler.fragen beim Übernehmen: nacheinander fragen (Währung, dann Betrag), dieselbe Auswahl mit den Antworten erneut senden."""
    s = seite()
    p = s.oeffne("#/einstellungen/daten")
    p.set_input_files("#importDatei", files=[datei("lotwise.csv", LOTWISE_CSV, "text/csv")])
    p.locator("#importVorschau table.t").wait_for()
    v = p.locator("#importVorschau")
    v.locator("tbody tr", has_text="1.500").locator("input").uncheck()
    gesendet, antworten = [], [
        {"frage": "waehrung", "beispiel": "USD", "text": "Kurs ohne Währung: in welcher?", "antworten": [{"wert": "papier", "text": "Währung des Papiers"}, {"wert": "eur", "text": "Euro"}]},
        {"frage": "betrag_kurs", "beispiel": "150.50", "text": "Betrag passt nicht zu Stück × Kurs.", "antworten": [{"wert": "betrag", "text": "Betrag gilt"}]}]
    def fragen(route):
        if route.request.method != "POST" or "vorschau" in route.request.url:
            return route.continue_()
        gesendet.append(route.request.post_data_buffer.decode("utf-8", "replace"))
        if antworten:
            f = antworten.pop(0)
            return route.fulfill(status=422, content_type="application/json", body=json.dumps({"fehler": {"code": "regel", "text": "Frage offen", "fragen": [f]}}))
        route.continue_()
    p.route(re.compile(r".*/api/import(\?.*)?$"), fragen)
    v.locator("button", has_text=re.compile("Zeilen? einlesen$")).click()
    fenster = p.locator("#formular")
    fenster.locator(".fr-titel", has_text="In welcher Währung steht der Kurs?").wait_for()
    expect(fenster.locator("button[type=submit]")).to_be_disabled()                # nichts ist vorgewählt: erst antworten
    fenster.locator("button", has_text="Kurs in USD lesen").click()
    expect(fenster.locator("[data-antwort=papier]")).to_have_attribute("aria-pressed", "true")
    s.foto("import-frage", ganz=False)
    p.locator("#formular button[type=submit]").click()
    fenster.locator(".fr-titel", has_text="Gilt der Betrag aus der Datei?").wait_for()
    fenster.locator("button", has_text="150,50 € aus der Datei nehmen").click()
    p.locator("#formular button[type=submit]").click()
    p.locator("#toast", has_text="übernommen").wait_for()
    assert len(gesendet) == 3
    assert '"waehrung": "papier"' in gesendet[2].replace('":"', '": "') and '"betrag_kurs": "betrag"' in gesendet[2].replace('":"', '": "')
    auswahl = [g.split('name="auswahl"')[1].split("\r\n\r\n")[1].split("\r\n")[0] for g in gesendet]
    assert auswahl[0] == auswahl[1] == auswahl[2]                                  # dieselbe Auswahl
    s.sauber(erlaubt=("422",))


def test_viele_belege_ein_knopf_je_teil(seite):
    s = seite()
    s.page.route("**/api/export/belege", lambda r: r.fulfill(status=200, content_type="application/json", body='{"teile": 3}'))
    p = s.oeffne("#/einstellungen/daten")
    p.locator("a", has_text="Teil 3 von 3").wait_for()
    knoepfe = p.locator("#import-export a", has_text="Alle Belege, Teil")
    assert [k.get_attribute("href") for k in knoepfe.all()] == [f"/api/export/belege.zip?teil={i}" for i in (1, 2, 3)]
    s.sauber()


def test_abgelehnte_kursabrufe_stehen_beim_stand_der_zahlen(seite):
    import json
    s = seite()

    def status(route):
        antwort = route.fetch()
        d = antwort.json()
        d["kurse"]["abgelehnt"] = True
        route.fulfill(response=antwort, body=json.dumps(d))
    s.page.route("**/api/status", status)
    p = s.oeffne("#/uebersicht")
    p.locator("#zahlenHinweise, .ub-titel", has_text="Kursquelle nimmt gerade keine Abrufe an").wait_for()
    s.sauber()

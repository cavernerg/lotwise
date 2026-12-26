"""Hochladen: Was aus jeder Datei wurde, steht in Worten da, mit einem Weg dorthin; Fragen und nicht gelesene Dateien zuerst. Während
des Laufs: Balken, Anhalten und Fortsetzen, Ansage in Schritten. Die Antworten des Servers sind nachgestellt, nur erfundene Daten."""
import json
import re

import pytest
from playwright.sync_api import expect

BREITEN = pytest.mark.parametrize("breite", [1440, 390])


def _pdf(name):
    return {"name": name, "mimeType": "application/pdf", "buffer": b"%PDF-1.4 " + name.encode()}


def _antwort(route, dateien):
    summen = {}
    for d in dateien:
        summen[d["ergebnis"]] = summen.get(d["ergebnis"], 0) + 1
    route.fulfill(status=200, content_type="application/json", body=json.dumps({"dateien": dateien, "summen": summen, "datenstand": 1}))


def _hochladen(s, dateien):
    p = s.page
    p.route(re.compile(r".*/api/dokumente$"), lambda r: _antwort(r, dateien) if r.request.method == "POST" else r.continue_())
    s.oeffne("#/belege")
    p.set_input_files("#datei", files=[_pdf(d["datei"]) for d in dateien])
    p.locator("#lauf button", has_text="Ausblenden").wait_for()
    s.ruhig()
    return p.locator("#lauf")


def _echt(s):
    depot = s.ersatz.echt("/api/depot")
    kauf = next(t for t in depot["tranchen"] if t["isin"] == "ZZ00KRAN0005")
    return kauf, s.ersatz.echt("/api/pruefliste")["pruefpunkte"][0], s.ersatz.echt("/api/dokumente")["dokumente"][0]


def _gemischt(s):
    kauf, frage, dok = _echt(s)
    return [{"datei": "Kauf Kranich.pdf", "ergebnis": "neu_gebucht", "buchungen": [kauf["buchung_id"]], "dokument_id": dok["id"]},
            {"datei": "Dividende.pdf", "ergebnis": "pruefliste", "pruefpunkte": [{"id": frage["id"], "art": frage["art"], "text": frage["text"]}]},
            {"datei": "Steuerbescheinigung.pdf", "ergebnis": "abgewiesen", "grund": "verschlüsselt"},
            {"datei": "Kauf noch einmal.pdf", "ergebnis": "schon_vorhanden", "dokument_id": dok["id"]},
            {"datei": "Rundschreiben mit einem sehr langen Namen, der auf dem Handy nicht in eine Zeile passt.pdf", "ergebnis": "ohne_buchungsinhalt", "dokument_id": dok["id"], "belegart": "serienbrief"}], kauf, dok


@pytest.mark.parametrize("breite,schema", [(1440, "light"), (390, "light"), (1440, "dark"), (390, "dark")])
def test_wenige_dateien_stehen_einzeln_mit_ihrem_weg(seite, breite, schema):
    s = seite(breite, schema)
    dateien, kauf, dok = _gemischt(s)
    lauf = _hochladen(s, dateien)
    p = s.page
    expect(lauf.locator("h2")).to_have_text("1 von 5 Dateien ist eingetragen")
    expect(lauf.locator(".lauf-summen")).to_have_text("1 eingetragen, 1 Frage, 1 nicht gelesen, 1 ohne etwas zum Eintragen, 1 schon vorhanden")
    klaeren = lauf.locator("a.knopf", has_text="Frage klären")
    expect(klaeren).to_have_class("knopf haupt" if breite == 390 else "knopf")     # am Rechner steht die Frage mit ihrem Hauptknopf schon darunter
    zeilen = lauf.locator(":scope > section > .er-liste > li")
    expect(zeilen).to_have_count(5)
    assert "Dividende.pdf" in zeilen.nth(0).inner_text() and "Nicht gelesen" in zeilen.nth(1).inner_text()      # zuerst, was dich braucht
    expect(zeilen.nth(0).get_by_role("link", name="Frage klären")).to_have_attribute("href", re.compile(r"p=\d+"))
    expect(zeilen.nth(1)).to_contain_text("Die Datei ist mit einem Passwort geschützt. Speichere sie ohne Passwort und lade sie noch einmal hoch.")
    eingetragen = zeilen.filter(has_text="Kauf Kranich.pdf")
    expect(eingetragen).to_contain_text(re.compile(r"Kauf, [\d.,]+ Stück Kranich"))
    expect(eingetragen.get_by_role("link", name="Kauf ansehen")).to_have_attribute("href", re.compile(rf"#/papier/ZZ00KRAN0005\?.*k={kauf['id']}"))
    tag = ".".join(reversed(dok["eingang"][:10].split("-")))
    schon = zeilen.filter(has_text="Kauf noch einmal.pdf")
    expect(schon).to_contain_text(f"Schon eingelesen am {tag}")
    expect(schon.get_by_role("link", name="Ansehen")).to_have_attribute("href", f"/api/dokumente/{dok['id']}/datei")
    expect(zeilen.filter(has_text="Rundschreiben")).to_contain_text("Nichts zum Eintragen")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    s.foto("ergebnis-wenige", ganz=False)
    with p.expect_file_chooser():
        zeilen.nth(1).get_by_role("button", name="Neue Datei wählen").click()
    lauf.get_by_role("button", name="Ausblenden").click()
    expect(lauf).to_be_hidden()
    s.sauber()


@BREITEN
def test_viele_dateien_stehen_in_gruppen(seite, breite):
    s = seite(breite)
    dateien, _, dok = _gemischt(s)
    dateien += [{"datei": f"Brief {i}.pdf", "ergebnis": "ohne_buchungsinhalt", "dokument_id": dok["id"]} for i in range(12)]
    lauf = _hochladen(s, dateien)
    gruppen = lauf.locator(".gruppen > details.gruppe")
    assert [t.split("\n")[0].strip() for t in gruppen.locator("summary .marke-s").all_inner_texts()] == [
        "Offene Frage", "Nicht gelesen", "Eingetragen", "Nichts zum Eintragen", "Schon vorhanden"]
    assert [g.evaluate("d => d.open") for g in gruppen.all()] == [True, True, False, False, False]
    expect(gruppen.nth(3).locator("summary")).to_contain_text("13 Dateien")
    s.foto("ergebnis-viele", ganz=False)
    gruppen.nth(3).locator("summary").click()
    expect(gruppen.nth(3).locator("li")).to_have_count(10)
    gruppen.nth(3).get_by_role("button", name="alle 13 zeigen").click()
    expect(gruppen.nth(3).locator("li")).to_have_count(13)
    s.sauber()


def test_ueberschrift_sagt_was_daraus_wurde(seite):
    s = seite()
    neu, brief = {"ergebnis": "neu_gebucht", "buchungen": []}, {"ergebnis": "ohne_buchungsinhalt"}
    for dateien, titel in (([neu], "Die Datei ist eingetragen"), ([neu] * 3, "Alle 3 Dateien sind eingetragen"), ([neu, neu, brief], "2 von 3 Dateien sind eingetragen"),
                           ([brief] * 2, "2 Dateien gelesen, nichts einzutragen"), ([{"ergebnis": "abgewiesen", "grund": "kein PDF"}], "Die Datei ließ sich nicht lesen")):
        s.page.unroute_all()
        lauf = _hochladen(s, [{**d, "datei": f"Datei {i}.pdf"} for i, d in enumerate(dateien)])
        expect(lauf.locator("h2")).to_have_text(titel)
        expect(lauf.locator(".knopf.haupt")).to_have_count(0)
        lauf.get_by_role("button", name="Ausblenden").click()


def test_ordner_anhalten_fortsetzen_und_fokus(seite, tmp_path):
    """60 PDFs im Ordner, dazu fremde und versteckte Dateien: Zahlen stimmen, der Fokus bleibt beim Neuzeichnen auf dem Knopf."""
    for i in range(60):
        d = tmp_path / "Bank" / f"{2020 + i % 3}"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"Brief {i:02d}.pdf").write_bytes(b"%PDF-1.4 " + str(i).encode())
    (tmp_path / "Bank" / "Notiz.txt").write_text("x"); (tmp_path / "Bank" / "desktop.ini").write_text("x"); (tmp_path / "Bank" / "Liste.csv").write_text("x")
    s = seite()
    p = s.oeffne("#/belege")
    offen = []
    p.route(re.compile(r".*/api/dokumente$"), lambda r: offen.append(r) if r.request.method == "POST" else r.continue_())

    def beantworten():
        r = offen.pop(0)
        namen = re.findall(rb'filename="([^"]*)"', r.request.post_data_buffer)
        _antwort(r, [{"datei": n.decode(), "ergebnis": "ohne_buchungsinhalt"} for n in namen])

    def warte_auf_anfrage():
        for _ in range(200):
            if offen:
                return
            p.wait_for_timeout(50)
        raise AssertionError("keine Anfrage")
    p.set_input_files("#ordner", str(tmp_path / "Bank"))
    lauf = p.locator("#lauf")
    warte_auf_anfrage()
    expect(lauf.locator("h2")).to_have_text("0 von 60 Dateien gelesen")
    lauf.get_by_role("button", name="Anhalten").focus()
    beantworten()
    expect(lauf.locator("h2")).to_have_text("25 von 60 Dateien gelesen")
    expect(lauf.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "41")
    expect(lauf.get_by_role("button", name="Anhalten")).to_be_focused()
    expect(lauf.locator("[role=status]")).to_contain_text("25 von 60 Dateien gelesen")
    s.foto("lauf", ganz=False, ruhig=False)
    p.keyboard.press("Enter")
    warte_auf_anfrage(); beantworten()
    expect(lauf).to_contain_text("Angehalten. 10 Dateien warten.")
    expect(lauf.get_by_role("button", name="Fortsetzen")).to_be_focused()
    p.keyboard.press("Enter")
    warte_auf_anfrage(); beantworten()
    expect(lauf.locator("h2")).to_have_text("60 Dateien gelesen, nichts einzutragen")
    expect(lauf).to_contain_text("3 Dateien im Ordner sind keine Belege und wurden nicht hochgeladen. Eine davon ist eine Export-Datei.")
    s.ruhig()
    s.sauber()

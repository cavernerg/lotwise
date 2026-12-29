"""Übersicht: der große Wert und die Rechnung dahinter (jede Zeile auf den Cent), daneben Gewinn, Rendite und Vergleichsindex (auch
gegen abgefangene Antworten der Schnittstelle), Erklärungen an jedem Namen (Maus, Tastatur, Antippen, Vorlesehilfe),
„Kaufpreis“ statt „Einsatz“, Schlusskurse am Wert, und mit „Beträge verbergen“ kein Betrag in den Erklärungen.
Nur Musterdaten."""
import json
import re

import pytest
from playwright.sync_api import expect

GELD = re.compile(r"([−+-]?)\s*([\d.]+)(?:,(\d{2}))?\s*€")


def euro(text):
    m = GELD.search(text)
    assert m, text
    v = float(m.group(2).replace(".", "") + "." + (m.group(3) or "0"))
    return -v if m.group(1) in ("−", "-") else v


def posten(p, name):
    """Zeile der Rechnung mit genau diesem Namen."""
    return p.locator("#rechnung tr", has=p.locator("th .wort", has_text=re.compile(f"^{re.escape(name)}$")))


def notiz(p, name):
    """Notiz neben der Rechnung: gewinn, rendite, index oder bank."""
    return p.locator(f"#n-{name}")


def betrag(zeile):
    return euro(zeile.locator("td.n").inner_text())


def zahlen(p):
    """Die Zahlen der Übersicht; geht die Rechnung nicht auf den Cent auf, scheitert der Test hier. Jede Zeile ist für sich gerundet:
    Kurse haben mehr als zwei Nachkommastellen, darum darf die Summe der gezeigten Zeilen um einen Cent abweichen."""
    zeilen = [betrag(z) for z in p.locator("#rechnung tr:not(.su)").all()]
    wert, summe = euro(p.locator("#depotwert").inner_text()), betrag(p.locator("#rechnung tr.su"))
    assert wert == summe and abs(sum(zeilen) - summe) < 0.015, (zeilen, wert, summe)
    netto = p.locator("#rechnung tr:not(.su)", has=p.locator("th .wort", has_text=re.compile("^Investiertes Kapital$")))
    gewinnzeilen = [betrag(z) for z in netto.locator("xpath=following-sibling::tr[not(contains(@class,'su')) and not(@id='ohneKaufpreis')]").all()]
    aus = {"wert": wert, "netto": betrag(netto), "gewinn": euro(notiz(p, "gewinn").locator(".ub-zahl").inner_text()), "teile": gewinnzeilen,
           "summe": round(sum(gewinnzeilen), 2)}
    assert abs(aus["summe"] - aus["gewinn"]) < 0.015, aus
    return aus


def satz(p):
    """Die Rechnung in einem Satz, den nur Vorleseprogramme hören."""
    return p.locator("#depotwertSatz")


def test_rechnung_geht_bei_jeder_einstellung_auf(seite):
    s = seite()
    offen = [t for t in s.ersatz.echt("/api/depot")["tranchen"] if t["einstand_offen"]]
    kurs = next(k for k in reversed(s.ersatz.echt("/api/depot")["kurse"][offen[0]["isin"]]) if k is not None)
    vorher = None
    for steuer in ("0", "1"):
        for div in ("1", "0"):
            p = s.oeffne(f"#/uebersicht?steuer={steuer}&div={div}")
            expect(satz(p)).to_contain_text(re.compile(r"Davon mit Kaufpreis: [\d.]+ €\. Dafür hast du unterm Strich [\d.]+ € eingezahlt\."))
            expect(p.locator("#seite")).not_to_contain_text("Einsatz")
            expect(p.locator("#rechnung th")).to_have_text([re.compile("^" + t) for t in (
                "Investiertes Kapital.*eingezahlt minus entnommen, geschätzt", "Kursgewinn.*der Papiere, die du noch hast", "Gewinn aus Verkäufen", "Dividenden und Zinsen.*nach Steuer",
                "Abspaltungen und Sachausschüttungen.*Sachwerte aus Abspaltung und Aktien statt Dividende.*kein Geldzufluss", "Gebühren und Steuern.*auf Käufe, Verkäufe und Papiere",
                "Steuern und Entgelte ohne Papier", "Kaufpreis fehlt.*50 Stück .*Kaufpreis eintragen", "Depotwert$")])
            z = zahlen(p)
            assert abs(z["wert"] - z["netto"] - z["gewinn"] - offen[0]["rest"] * kurs) < 0.015, z      # der Rest: 50 Stück mal Kurs
            assert abs(betrag(p.locator("#ohneKaufpreis")) - offen[0]["rest"] * kurs) < 0.01
            if vorher:
                assert z == vorher, (steuer, div)                                         # Übersicht rechnet immer mit dem geflossenen Geld
            vorher = z
            hinweis = p.locator("#immerEcht", has_text="rechnet immer nach Steuern")
            expect(hinweis).to_have_count(0 if (steuer, div) == ("1", "1") else 1)      # Vorgabe ist nach Steuern, mit Erträgen
    expect(notiz(p, "rendite")).to_contain_text(re.compile(r"im Jahr.*, Durchschnitt aus \d+ vollen Kalenderjahren"))
    expect(p.locator(".ub-titel")).to_contain_text(re.compile(r"^Depotwert.*, Schlusskurse vom \d\d\.\d\d\.\d{4}"))
    s.sauber()


def test_ein_strich_und_ein_satz(seite):
    """Der Strich an der großen Zahl und an der Summe ist derselbe; genau ein Satz erklärt ihn, und beide verweisen darauf."""
    s = seite()
    p = s.oeffne("#/uebersicht")
    oben, unten = p.locator("#depotwert .r"), p.locator("#rechnung tr.su .r")
    assert oben.get_attribute("class") == unten.get_attribute("class") == "r offen"
    marke = p.locator(".re-satz mark")
    expect(marke).to_have_text(re.compile(r"^(Eine Frage ist|\d+ Fragen sind) offen\.$"))
    expect(p.locator(".ub-satz, .re-satz")).to_have_count(1)
    assert oben.get_attribute("aria-describedby").split()[0] == unten.get_attribute("aria-describedby") == marke.get_attribute("id")
    p.get_by_role("link", name=re.compile("^Fragen? klären$")).click()
    expect(p).to_have_url(re.compile("#/belege"))
    s.sauber()


def test_ohne_fragen_sagt_der_strich_seinen_grund(seite):
    s = seite()

    def status(route):
        j = route.fetch().json()
        j["pruefliste"]["offen"] = 0
        route.fulfill(json=j)
    s.page.route(re.compile(r".*/api/status$"), status)
    p = s.oeffne("#/uebersicht")
    expect(p.locator(".ub-satz")).to_have_count(0)
    expect(p.locator(".re-satz")).to_have_count(1)
    grund = p.locator(".re-satz mark").inner_text()
    assert "gestrichelt" not in grund                     # die Lage, nicht das Zeichen
    expect(p.locator("#seite mark")).to_have_text([grund, "Kaufpreis fehlt", "Beleg fehlt"])     # Textmarker nur, wo etwas offen ist
    s.sauber()


def test_zeitraum_wert_zu_beginn(seite):
    s = seite()
    for zr in ("3j", "lj", "1j", "j2024"):
        p = s.oeffne(f"#/uebersicht?zr={zr}")
        erste = p.locator("#rechnung tr").first
        expect(erste.locator("th")).to_contain_text(re.compile(r"^Wert am \d\d\.\d\d\.\d{4}"))
        expect(posten(p, "Investiertes Kapital")).to_contain_text(re.compile("seitdem eingezahlt minus entnommen|du hast mehr entnommen als eingezahlt"))
        expect(notiz(p, "gewinn")).to_contain_text("Gewinn im Zeitraum", use_inner_text=True)
        expect(satz(p)).to_contain_text("Zu Beginn des Zeitraums")
        zahlen(p)                                                                          # geht auch mit dem Wert zu Beginn auf
    expect(p.locator(".ub-titel")).to_contain_text("Depotwert am 31.12.2024")
    expect(p.locator("#h-verlauf .wort")).to_have_text("Verlauf im Jahr 2024")
    s.sauber()


def test_zeitraum_ohne_bestand(seite):
    s = seite()
    p = s.oeffne("#/uebersicht?q=gibtesnicht")
    expect(p.locator("#seite .leere-ansicht p").first).to_have_text("Kein Kauf passt dazu.")
    expect(p.locator("#rechnung, #cVerlauf, #n-gewinn")).to_have_count(0)
    expect(p.locator(".zeitraum")).to_be_visible()
    s.sauber()


def test_stand_der_zahlen_schlusskurse(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    kurse = p.locator(".ub-kurse")
    expect(kurse).to_contain_text(re.compile(r"Schlusskurse vom \d\d\.\d\d\.\d{4}"))
    kurse.locator(".erkl .wort").focus()
    expect(p.locator("#erkl-blase")).to_contain_text("Kurse von heute kommen mit dem nächtlichen Kursabruf")   # Muster-Kurse sind älter als heute
    expect(p.locator("#erkl-blase")).to_contain_text("laufende Kurse")
    s.sauber()


BESCHREIBUNG = """el => { const id = (el.getAttribute('aria-describedby') || '').split(' ').pop(), t = id && document.getElementById(id); return t ? t.textContent : ''; }"""


def test_erklaerungen_maus_tastatur_vorlesehilfe(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    zeichen = p.locator("#seite .erkl :is(.wort, .wort-an)")
    assert zeichen.count() >= 18
    for i in range(zeichen.count()):                                                   # jedes Wort: Name und Beschreibung
        z = zeichen.nth(i)
        assert z.inner_text().strip(), i
        assert len(z.evaluate(BESCHREIBUNG)) > 20, (i, z.inner_text())
    for titel in ("Investiertes Kapital", "Kursgewinn", "Gewinn aus Verkäufen", "Dividenden und Zinsen", "Gebühren und Steuern", "Kaufpreis fehlt"):
        expect(posten(p, titel)).to_have_count(1)
    blase = p.locator("#erkl-blase")
    # Tastatur: Fokus zeigt, Esc schließt
    z = posten(p, "Investiertes Kapital").locator(".wort")
    z.focus()
    expect(blase).to_be_visible()
    expect(blase).to_contain_text("Alles, was du für Käufe ausgegeben hast, abzüglich dessen, was aus Verkäufen, Dividenden und Zinsen zurückkam.")
    p.keyboard.press("Escape")
    expect(blase).to_be_hidden()
    # Tab von Wort zu Wort
    z.focus()
    p.keyboard.press("Tab")
    expect(p.locator(":focus")).to_have_text("Kursgewinn")
    notiz(p, "gewinn").locator(".wort").focus()
    expect(blase).to_contain_text("Depotwert minus „Investiertes Kapital“")
    p.keyboard.press("Tab")
    expect(p.locator(":focus")).to_have_text("Rendite")                                     # die nächste Erklärung; ohne was der Gewinn gilt, steht in seiner
    p.locator("h1").click()
    # Maus: Berührung der Beschriftung zeigt, Wegbewegen schließt
    notiz(p, "rendite").locator(".erkl").hover()
    expect(blase).to_be_visible()
    expect(blase).to_contain_text("Je Kalenderjahr gerechnet")
    p.mouse.move(5, 5)
    expect(blase).to_be_hidden()
    # die einzelnen Kalenderjahre zeigt am Rechner „Charts“; der Weg steht hinter dem Satz
    expect(notiz(p, "rendite").get_by_role("link", name="Jahr für Jahr")).to_be_visible()
    # Käufe: jeder Spaltenkopf
    p = s.oeffne("#/kaeufe?g=kauf")
    kopf = p.locator("table.t thead th:not(.rand):not(.wahl)")
    expect(kopf).to_have_count(7)
    for i in range(7):
        assert len(kopf.nth(i).locator(".wort, .wort-an").first.evaluate(BESCHREIBUNG)) > 20, i
    expect(kopf.nth(1)).to_contain_text("Kaufpreis")
    expect(p.locator("table.t thead")).not_to_contain_text("Einsatz")
    kopf.nth(1).locator(".wort, .wort-an").first.hover()
    expect(blase).to_contain_text("Kaufpreis mit Gebühren und gezahlten Stückzinsen")
    # Papier, Erträge, aufgeklappter Kauf
    p = s.oeffne("#/papier/ZZ00POLA0004")
    expect(p.locator("#standHeute .pa-notiz .erkl .wort")).to_have_count(3)                  # insgesamt, im Jahr, der Index
    expect(p.locator("section[aria-labelledby=h-pk] thead :is(.wort, .wort-an)")).to_have_count(8)                  # Kauf, fünf Zahlen, Rendite gesamt, Index
    p = s.oeffne("#/ertraege")
    for zeile in p.locator("#ertrRechnung tr, #ertrSach tr").all():                      # jede Zeile der Rechnung erklärt sich
        expect(zeile.locator("th .erkl .wort")).to_have_count(1)
    expect(p.locator("#ertrRechnung tr.su th")).to_contain_text("Ausgezahlt")
    p = s.oeffne("#/kaeufe?k=3")
    p.locator("#kaufAuszug summary", has_text="Weitere Angaben").click()
    dl = p.locator("#kaufAuszug .ka-angaben")
    expect(dl.locator(".erkl .wort")).to_have_count(6)
    dl.locator(".erkl .wort").first.focus()
    expect(blase).to_be_visible()
    p.keyboard.press("Escape")
    expect(blase).to_be_hidden()
    expect(p.locator("#kaufAuszug")).to_be_visible()                    # Esc schließt zuerst nur die Blase
    s.sauber()


def test_erklaerung_antippen_am_handy(seite):
    s = seite(breite=390)
    p = s.oeffne("#/uebersicht")
    blase = p.locator("#erkl-blase")
    z = notiz(p, "gewinn").locator(".erkl .wort")
    z.tap()
    expect(blase).to_be_visible()
    expect(z).to_have_attribute("aria-expanded", "true")
    p.locator("h1").tap()
    expect(blase).to_be_hidden()
    z.tap()
    z.tap()
    expect(blase).to_be_hidden()
    s.sauber()


def test_verborgen_keine_betraege_in_erklaerungen(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    p.locator("#verbergenBtn").click()
    expect(satz(p)).not_to_contain_text(re.compile(r"\d"))
    texte = p.locator(".erkl-text").all_text_contents()
    funde = [t for t in texte if re.search(r"\d[\d.,]*\s?€", t)]
    assert funde == [], funde
    notiz(p, "index").locator(".erkl .wort").focus()
    expect(p.locator("#erkl-blase")).not_to_contain_text(re.compile(r"\d\s?€"))
    posten(p, "Dividenden und Zinsen").locator(".wort").focus()                          # brutto im Hinweis
    expect(p.locator("#erkl-blase")).to_contain_text("Vor Steuern waren es")
    expect(p.locator("#erkl-blase")).not_to_contain_text(re.compile(r"\d\s?€"))
    s.sauber()


# --- Vergleichsindex: Naht zur Schnittstelle des Servers (api_formate.md 3a) ---------------------------------------------
# Mehrere Indizes mit Kursen gibt es im Muster nicht; dafür antwortet der Browser an Stelle des Servers, in dessen Format:
# Standard ohne Kurse wählbar (index_standard dann null), eigene Kennung mit schluessel eigen_<kennung>, ohne Kurse 422 an
# kennung, Kursquelle nicht erreichbar 409 konflikt mit grund kursquelle, die Liste mit anzahl.
INDIZES = [{"schluessel": "welt", "name": "Muster-Weltindex", "isin": "ZZ00INDX0001", "fonds": "Muster-Weltfonds", "standard": True, "hat_kurse": True, "eigen": False},
           {"schluessel": "zweit", "name": "Zweiter Musterindex", "isin": "ZZ00INDX0002", "fonds": None, "standard": False, "hat_kurse": True, "eigen": False},
           {"schluessel": "dritt", "name": "Dritter Musterindex", "isin": "ZZ00INDX0003", "fonds": None, "standard": False, "hat_kurse": True, "eigen": False},
           {"schluessel": "viert", "name": "Vierter Musterindex", "isin": "ZZ00INDX0004", "fonds": None, "standard": False, "hat_kurse": False, "eigen": False},
           {"schluessel": "fuenft", "name": "Fünfter Musterindex", "isin": "ZZ00INDX0005", "fonds": None, "standard": False, "hat_kurse": True, "eigen": False}]
KEINE_KURSE = "Zu dieser Kennung gibt es keine Kurse."
KURSQUELLE = "Die Kursquelle ist gerade nicht erreichbar. Es wurde nichts angelegt; versuch es später noch einmal."


def _json(route, daten, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(daten))


def _neue_schnittstelle(page, anfragen, kennungen=None):
    """kennungen: Kennung → Antwort des Servers auf PUT mit isin/wkn ("ohne_kurse", "kursquelle" oder ein Name: eigener Index)."""
    liste = [dict(x) for x in INDIZES]

    def depot(route):
        r = route.fetch(headers={**route.request.headers, "if-none-match": ""})
        d = r.json()
        welt = d["index"]["Muster-Weltindex"]
        for i, name in enumerate(["Zweiter Musterindex", "Dritter Musterindex", "Fünfter Musterindex"]):
            d["index"][name] = [None if v is None else v * (0.6 + 0.2 * i) * (1 + k / 4000) for k, v in enumerate(welt)]
        d["index_standard"] = next((x["name"] for x in liste if x["standard"] and x["hat_kurse"]), None)
        _json(route, d)

    def indizes(route):
        if route.request.method != "PUT":
            return _json(route, {"indizes": liste, "anzahl": len(liste)})
        daten = json.loads(route.request.post_data)
        anfragen.append(daten)
        if "schluessel" in daten:
            ziel = next((x for x in liste if x["schluessel"] == daten["schluessel"]), None)
            if not ziel:
                return _json(route, {"fehler": {"code": "regel", "text": "Index unbekannt.", "felder": {"schluessel": "erlaubt: …"}}}, 422)
        else:
            kennung = daten.get("isin") or daten.get("wkn")
            ziel = next((x for x in liste if x["isin"] == kennung), None)
            antwort = (kennungen or {}).get(kennung, "ohne_kurse")
            if ziel is None and antwort == "ohne_kurse":
                return _json(route, {"fehler": {"code": "regel", "text": "Für diese Kennung liefert die Kursquelle keine Kurse.", "felder": {"kennung": KEINE_KURSE}}}, 422)
            if ziel is None and antwort == "kursquelle":
                return _json(route, {"fehler": {"code": "konflikt", "grund": "kursquelle", "text": "Die Kursquelle ist gerade nicht erreichbar; bitte später noch einmal versuchen."}}, 409)
            if ziel is None:
                ziel = {"schluessel": "eigen_" + kennung.lower(), "name": antwort, "isin": kennung, "fonds": antwort, "standard": False, "hat_kurse": False, "eigen": True}
                liste.append(ziel)
        for x in liste:
            x["standard"] = x is ziel
        _json(route, {"indizes": liste, "anzahl": len(liste), "datenstand": 99})
    page.route(re.compile(r".*/api/depot$"), depot)
    page.route(re.compile(r".*/api/indizes(/standard)?$"), indizes)


def toast(p, text):
    expect(p.locator("#toast").filter(has_text=text).first).to_be_visible()


def test_index_auswahl_und_vorgabe_ohne_kurse(seite):
    s = seite()
    anfragen = []
    _neue_schnittstelle(s.page, anfragen)
    p = s.oeffne("#/uebersicht")
    k = notiz(p, "index")
    wahl = k.locator("select.idx-wahl")
    expect(wahl).to_be_hidden()
    k.get_by_role("button", name="Index wechseln").click()                                # klappt an Ort und Stelle auf
    expect(wahl).to_be_focused()
    expect(wahl.locator("option")).to_have_text(["Muster-Weltindex", "Zweiter Musterindex", "Dritter Musterindex", "Fünfter Musterindex"])  # aus der Antwort, nicht fest
    expect(wahl).to_have_value("Muster-Weltindex")
    expect(k.locator(".ub-zahl")).to_contain_text("€")
    expect(k).to_contain_text(re.compile(r"[\d.]+ € (mehr|weniger) als mit dem Muster-Weltindex.*Das sind \d+,\d Prozentpunkte \1 im Jahr\."))
    expect(k).not_to_contain_text("noch keine Kurse")
    k.locator(".erkl .wort").focus()
    expect(p.locator("#erkl-blase")).to_contain_text("Muster-Weltindex (ISIN ZZ00INDX0001)")
    vorher = k.locator(".ub-zahl").inner_text()
    wahl.select_option("Zweiter Musterindex")
    expect(p).to_have_url(re.compile(r"idx=Zweiter"))
    expect(k.locator(".ub-zahl")).not_to_have_text(vorher)
    expect(wahl).to_be_visible()                                                          # bleibt offen, bis man die Seite verlässt
    expect(notiz(p, "gewinn").locator(".ub-zahl")).to_contain_text("€")
    p = s.oeffne("#/uebersicht")                                                         # Auswahl gilt nur in der Adresse
    expect(notiz(p, "index").locator("select")).to_have_value("Muster-Weltindex")
    # Einstellungen: eine Vorgabe mit Kursen, dann eine ohne
    p = s.oeffne("#/einstellungen/berechnung")
    tafel = p.locator("#index-wahl")
    expect(tafel.locator("input[type=radio]")).to_have_count(5)
    expect(tafel.locator("label", has_text="Vierter Musterindex")).to_contain_text("noch keine Kurse")
    tafel.locator("label", has_text="Dritter Musterindex").locator("input").check()
    toast(p, "Vergleichsindex: Dritter Musterindex.")
    assert anfragen[-1] == {"schluessel": "dritt"}
    s.ruhig()                                                                             # neu geladen und gezeichnet
    expect(p.locator("#index-wahl label", has_text="Dritter Musterindex").locator("input")).to_be_checked()
    p.locator("#index-wahl label", has_text="Vierter Musterindex").locator("input").check()
    toast(p, "Vergleichsindex: Vierter Musterindex. Seine Kurse kommen mit dem nächsten Kursabruf.")
    assert anfragen[-1] == {"schluessel": "viert"}
    s.ruhig()
    expect(p.locator("#index-wahl label", has_text="Vierter Musterindex").locator("input")).to_be_checked()
    # Übersicht: index_standard ist null; bis zu den Kursen steht ein anderer Index da, und das steht dabei
    p = s.oeffne("#/uebersicht")
    k = notiz(p, "index")
    expect(p.locator(".ub-index-satz")).to_contain_text("Bis Kurse für Vierter Musterindex da sind, vergleicht Lotwise mit dem Muster-Weltindex.")
    expect(k.locator("select")).to_have_value("Muster-Weltindex")
    expect(k.locator(".ub-zahl")).to_contain_text("€")
    s.sauber()


def test_index_eigene_kennung(seite):
    s = seite()
    anfragen = []
    _neue_schnittstelle(s.page, anfragen, {"ZZ00INDX0009": "ohne_kurse", "ZZ00INDX0008": "kursquelle", "MUSTWK": "Muster-Eigenfonds"})
    p = s.oeffne("#/einstellungen/berechnung")
    feld, fehler = p.locator("#index-wahl input[name=kennung]"), p.locator("#index-fehler")
    knopf = p.locator("#index-wahl .index-eigen button")
    # Kennung ohne Kurse: 422 an kennung, am Feld
    feld.fill("zz00 indx0009")
    knopf.click()
    expect(fehler).to_have_text(KEINE_KURSE)
    expect(feld).to_have_attribute("aria-invalid", "true")
    assert anfragen[-1] == {"isin": "ZZ00INDX0009"}
    # Kursquelle nicht erreichbar: 409 konflikt kursquelle, am Feld, ohne Server-Wortlaut
    feld.fill("ZZ00INDX0008")
    expect(feld).not_to_have_attribute("aria-invalid", "true")
    knopf.click()
    expect(fehler).to_have_text(KURSQUELLE)
    assert anfragen[-1] == {"isin": "ZZ00INDX0008"}
    # weder ISIN noch WKN: gar nicht erst gefragt
    n = len(anfragen)
    feld.fill("ABC")
    knopf.click()
    expect(fehler).to_have_text("Gib eine ISIN (12 Zeichen) oder WKN (6 Zeichen) ein.")
    assert len(anfragen) == n
    # eigene WKN mit Kursen in der Quelle: angelegt und gewählt, Kurse kommen mit dem nächsten Kurslauf
    feld.fill("mustwk")
    knopf.click()
    toast(p, "Vergleichsindex: Muster-Eigenfonds. Seine Kurse kommen mit dem nächsten Kursabruf.")
    assert anfragen[-1] == {"wkn": "MUSTWK"}
    s.ruhig()
    eigen = p.locator("#index-wahl label", has_text="Muster-Eigenfonds")
    expect(eigen.locator("input")).to_be_checked()
    expect(eigen).to_contain_text("eigene Angabe")
    expect(eigen).to_contain_text("WKN MUSTWK")
    expect(eigen).not_to_contain_text("ISIN")
    expect(eigen.locator("input")).to_have_value("eigen_mustwk")
    s.sauber(erlaubt=("422", "409"))


def test_index_echter_server_vorgaben_ohne_kurse(seite):
    """Gegen den echten Musterserver: die Vorgaben stehen ohne Kurse bereit, MSCI World ist Standard (index_standard null),
    Kurse hat nur der Index des Musters."""
    s = seite()
    p = s.oeffne("#/uebersicht")
    k = notiz(p, "index")
    expect(p.locator(".ub-index-satz")).to_have_text("Bis Kurse für MSCI World da sind, vergleicht Lotwise mit dem Muster-Weltindex.")
    assert not any(t.strip().startswith(".") for t in p.locator("#n-index").all_inner_texts())
    expect(k.locator(".ub-zahl")).to_contain_text("€")
    p = s.oeffne("#/einstellungen/berechnung")
    p.locator("#index-wahl label", has_text="DAX").locator("input").check()
    toast(p, "Vergleichsindex: DAX. Seine Kurse kommen mit dem nächsten Kursabruf.")
    s.ruhig()
    expect(p.locator("#index-wahl label", has_text="DAX").locator("input")).to_be_checked()
    p = s.oeffne("#/uebersicht")
    expect(p.locator(".ub-index-satz")).to_contain_text("Bis Kurse für DAX da sind")
    p = s.oeffne("#/einstellungen/berechnung")
    p.locator("#index-wahl label", has_text="Muster-Weltindex").locator("input").check()
    toast(p, "Vergleichsindex: Muster-Weltindex.")
    s.ruhig()
    p = s.oeffne("#/uebersicht")
    k = notiz(p, "index")
    expect(k.locator(".ub-zahl")).to_contain_text("€")
    expect(k).not_to_contain_text("noch keine Kurse")
    s.sauber()


def test_index_noch_gar_keine_indexkurse(seite):
    """Wie nach dem Update vor dem ersten Kurslauf: kein Index hat Kurse, der Satz sagt warum."""
    s = seite()

    def depot(route):
        d = route.fetch(headers={**route.request.headers, "if-none-match": ""}).json()
        d["index"], d["index_standard"] = {}, None
        _json(route, d)
    s.page.route(re.compile(r".*/api/depot$"), depot)
    p = s.oeffne("#/uebersicht")
    k = notiz(p, "index")
    expect(k).to_contain_text("Die Kurse für MSCI World kommen mit dem nächsten Kursabruf.")
    assert not any(t.strip().startswith(".") for t in p.locator("#n-index").all_inner_texts())
    expect(k).not_to_contain_text("Bis dahin")
    expect(k).not_to_contain_text("Kein Vergleichsindex eingerichtet")
    s.sauber()


def test_indexliste_einmal_je_datenstand(seite):
    s = seite()
    angefragt = []
    s.page.on("request", lambda r: angefragt.append(r.url) if "/api/indizes" in r.url else None)
    p = s.oeffne("#/uebersicht")
    for zr in ("1j", "3j", "seit"):                                                      # neu gezeichnet, Datenstand gleich
        p.evaluate(f"location.hash = '#/uebersicht?zr={zr}'")
        expect(p).to_have_url(re.compile("zr=" + zr))
        s.ruhig()
    notiz(p, "index").locator(".erkl .wort").focus()
    expect(p.locator("#erkl-blase")).to_contain_text("Kurse: Muster-Weltindex")
    assert len(angefragt) == 1, angefragt
    s.sauber()


def test_kennzahlen_einmal_je_datenstand(seite):
    """Kopfzahlen und Jahresrenditen rechnen einmal je Datenstand und Ansicht: nicht neu beim Zeichnen (Aufteilung, Seitenwechsel
    und zurück) und nicht beim Umschalten von Steuern oder Erträgen, die die Übersicht nicht ändern; neu bei anderem Zeitraum."""
    from tests.oberflaeche.tempo import zeichnungen
    s = seite()
    p = s.oeffne("#/uebersicht")
    zaehle = lambda: (zeichnungen(p, "lotwise:kopfzahlen"), zeichnungen(p, "lotwise:jahre"))
    assert zaehle() == (1, 1)
    vorher = zeichnungen(p)
    for hash_ in ("#/uebersicht?auf=art", "#/kaeufe?g=kauf", "#/uebersicht", "#/uebersicht?steuer=1", "#/uebersicht?steuer=1&div=0"):
        p.evaluate(f"location.hash = {hash_!r}")
        s.ruhig()
        p.locator("#depotwert").wait_for() if "uebersicht" in hash_ else None
    assert zeichnungen(p) > vorher
    assert zaehle() == (1, 1), zaehle()
    p.evaluate("location.hash = '#/uebersicht?zr=3j'")
    expect(satz(p)).to_contain_text("Zu Beginn des Zeitraums")
    assert zaehle() == (2, 2), zaehle()
    s.sauber()


def test_rendite_pro_jahr_sagt_immer_worauf_sie_sich_bezieht(seite):
    """Überall „im Jahr“ oder „pro Jahr“; dabei steht, woraus: Durchschnitt der Kalenderjahre (Übersicht), seit Kauf oder im Zeitraum (Käufe)."""
    s = seite()
    p = s.oeffne("#/uebersicht")
    expect(notiz(p, "rendite").locator(".ub-zahl")).to_contain_text("%")
    expect(notiz(p, "rendite")).to_contain_text(re.compile("Rendite im Jahr.*vollen Kalenderjahren"))
    p = s.oeffne("#/kaeufe?g=kauf")
    expect(p.locator("table.t thead th", has_text="Rendite im Jahr")).to_contain_text("seit Kauf")
    p = s.oeffne("#/kaeufe?zr=3j&g=kauf")
    expect(p.locator("table.t thead th", has_text="Rendite im Jahr")).to_contain_text("im Zeitraum")
    h = seite(390)
    expect(h.oeffne("#/papier/ZZ00WELT0001").locator("#standHeute .pa-notiz")).to_contain_text("im Jahr")


def test_erster_schirm_am_handy(seite):
    """390 × 844: Wert, Strich, offene Fragen, investiertes Kapital, Gewinn, Rendite, Index und die Zeile der Hinweise ohne Rollen (über der Leiste unten)."""
    s = seite(390)
    p = s.oeffne("#/uebersicht")
    s.ruhig()
    assert p.viewport_size == {"width": 390, "height": 844}
    leiste = p.locator("#tabbar").bounding_box()["y"]
    for k in (p.locator("#depotwert .r"), p.locator(".re-satz mark"), *(p.locator(x) for x in ("#n-kapital", "#n-gewinn", "#n-rendite", "#n-index", "#meldenBei", "#zahlenHinweise"))):
        b = k.bounding_box()
        assert b["y"] >= 0 and b["y"] + b["height"] <= leiste, (k, b, leiste)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_wert_unter_dem_eingezahlten_ist_rot(seite, breite):
    s = seite(breite)

    def gefallen(route):
        j = route.fetch().json()
        j["kurse"] = {i: [None if k is None else k * (1 if n < len(r) - 200 else 0.2) for n, k in enumerate(r)] for i, r in j["kurse"].items()}
        route.fulfill(json=j)
    s.page.route(re.compile(r".*/api/depot$"), gefallen)
    p = s.oeffne("#/uebersicht")
    zahlen(p)
    assert euro(notiz(p, "gewinn").locator(".ub-zahl").inner_text()) < 0
    p.locator("#cVerlauf").focus()
    p.keyboard.press("End")
    expect(p.locator("#ttip")).to_contain_text(re.compile(r"Gewinn bis dahin\s*−[\d.]+ €"))
    if breite == 1440:
        expect(p.locator("#cVerlauf svg")).to_contain_text("Verlust")
    s.foto("verlauf-verlust", ganz=False)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_sehr_lange_namen_passen(seite, breite):
    s = seite(breite)

    def lang(route):
        j = route.fetch().json()
        for x in j["papiere"].values():
            x["name"] = "Donaudampfschifffahrtsgesellschaftsbeteiligungsholding " + x["name"] + " Namens-Aktien ohne Nennwert"
        route.fulfill(json=j)
    s.page.route(re.compile(r".*/api/depot$"), lang)
    p = s.oeffne("#/uebersicht")
    if breite == 390:
        s.aufklappen("#h-rechnung .k-knopf", "#h-beitrag .k-knopf", "#h-zuletzt .k-knopf")
    p.locator("#cBeitrag .ub-fehlt").wait_for()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert p.evaluate("[...document.querySelectorAll('#seite .balken .name, #rechnung th, .ub-notiz p')].filter(k => k.scrollWidth > k.clientWidth + 1).map(k => k.textContent)") == []
    s.foto("lange-namen")
    s.sauber()


@pytest.mark.parametrize("ok, satz_", [(10, "10 von 12 Papieren stimmen mit dem Depotauszug der Bank vom 30.09.2026 überein. Vergleich ansehen"),
                                       (12, "Alle 12 Papiere stimmen mit dem Depotauszug der Bank vom 30.09.2026 überein. Vergleich ansehen")])
def test_vergleich_mit_der_bank_nennt_den_juengsten_auszug(seite, ok, satz_):
    s = seite()
    depot = s.ersatz.echt("/api/depot")["tranchen"][0]["depot"]
    s.page.route(re.compile(r".*/api/abgleich$"), lambda r: r.fulfill(json={"stichtage": [
        {"depot": depot, "stichtag": "2025-09-30", "positionen": 5, "ok": 1}, {"depot": depot, "stichtag": "2026-09-30", "positionen": 12, "ok": ok}]}))

    def stand(route):                                                          # der Status nennt dieselben Auszüge
        j = route.fetch().json()
        j["abgleich"] = {**(j.get("abgleich") or {}), "letzter_stichtag": "2026-09-30", "je_depot": [{"depot_id": depot, "letzter_stichtag": "2026-09-30"}]}
        route.fulfill(json=j)
    s.page.route(re.compile(r".*/api/status$"), stand)
    p = s.oeffne("#/uebersicht")
    expect(notiz(p, "bank")).to_have_text(satz_, use_inner_text=True)
    notiz(p, "bank").get_by_role("link", name="Vergleich ansehen").click()
    expect(p).to_have_url(re.compile("t=bank"))

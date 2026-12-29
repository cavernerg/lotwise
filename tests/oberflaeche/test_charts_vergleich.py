"""Seite „Charts“, Reiter „Vergleich“: Leiste, Filter, Liste neben dem Bild, Hervorheben, Auswahl, Anheften, Grenze von 50 Linien, Adresse,
Tastatur, leere Zustände, verborgene Beträge. Das Ende jeder Linie zeigt die Zahl von „Papiere“, und die Summe passt zur Übersicht."""
import copy
import math
import random
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import groesse
from tests.oberflaeche.tempo import eichung, pruefe, zeichnungen
from tests.oberflaeche.test_kacheln import REGELN

SEITE = "#/charts/vergleich"
ALLES = "Alles zusammen"
LINIEN = "() => [...document.querySelectorAll('#chBild path[data-schluessel]')].map(l => l.dataset.schluessel)"
# je Zeile der Liste: Schlüssel, Name, angehakt, die beiden Zahlen (ohne das, was darunter steht)
ZEILEN = """() => [...document.querySelectorAll('#chListe tbody tr')].map(z => { const n = [...z.querySelectorAll('td.n')].map(c => c.innerText.trim());
  return { k: z.dataset.linie, name: z.querySelector('.ch-name').textContent, an: z.querySelector('input').checked, zahl: n[0], index: n[1] }; })"""


def zeile(p, name):
    return p.locator("#chListe tbody tr", has=p.locator(".ch-name").get_by_text(name, exact=True))


def linie(p, schluessel):
    return p.locator(f'#chBild path[data-schluessel="{schluessel}"]')


def angehakt(p):
    return [z["k"] for z in p.evaluate(ZEILEN) if z["an"]]


def viele(s, n, saat=5):
    """Dem Musterdepot n erfundene Papiere mit eigenem Kursverlauf dazugeben, je eines mit einem oder zwei Käufen."""
    rnd = random.Random(saat)
    d = copy.deepcopy(s.ersatz.echt("/api/depot"))
    vorlage = next(t for t in d["tranchen"] if t["einstand"] and not t["abgaenge"] and not t.get("uebertrag"))
    tage, wo = d["tage"], [("Deutschland", "Europa"), ("USA", "Nordamerika"), ("Japan", "Asien"), ("Brasilien", "Lateinamerika"), (None, None)]
    for i in range(n):
        isin, ab = f"ZZ00CHG{i:04d}0", rnd.randrange(400, len(tage) * 3 // 4)
        kurs, kurse = rnd.uniform(20, 90), []
        for _ in tage:
            kurs *= math.exp(rnd.gauss(0.0002, 0.011))
            kurse.append(round(kurs, 4))
        land, region = wo[i % 5]
        d["papiere"][isin] = {**d["papiere"][vorlage["isin"]], "isin": isin, "name": f"Muster {i + 1:03d} AG", "land": land, "region": region, "branche": f"Branche {i % 7}"}
        d["kurse"][isin] = kurse
        d["kursstand"][isin] = {"datum": d["stand"], "quelle": "yahoo", "veraltet": False}
        for j, tag in enumerate([ab, *([ab + 200] if i % 2 else [])]):
            stueck = rnd.randrange(5, 60)
            d["tranchen"].append({**copy.deepcopy(vorlage), "id": 700_000 + 10 * i + j, "isin": isin, "datum": tage[tag], "stueck": stueck, "rest": stueck, "einstand": round(stueck * kurse[tag] + 9.9, 2),
                                  "gebuehren": 9.9, "ertraege": [], "abgaenge": []})
    s.page.route("**/api/depot", lambda r: r.fulfill(json=d))
    return d


def test_beginnt_mit_den_zehn_groessten_und_allem_zusammen(seite):
    s = seite()
    d = viele(s, 20)
    p = s.oeffne(SEITE)
    zeilen = p.evaluate(ZEILEN)
    assert zeilen[0]["name"] == ALLES and [z["an"] for z in zeilen[:12]] == [True] * 11 + [False]
    assert sum(z["an"] for z in zeilen) == 11
    papiere = {t["isin"] for t in d["tranchen"]}
    assert len(zeilen) == len(papiere) + 1                                           # jedes Papier hat seine Zeile, auch ohne Linie
    assert sorted(p.evaluate(LINIEN)) == sorted(angehakt(p))
    expect(p.locator(".ch-stand [role=status]")).to_have_text(re.compile(r"^11 von \d+ Linien$"))
    expect(p.locator("#chBild")).to_have_attribute("aria-label", re.compile(r"^Rendite gesamt, 11 Linien: Alles zusammen, vom .* am Ende [+−]?\d"))
    assert p.evaluate("() => location.hash") == SEITE                                 # die Vorgabe steht nicht in der Adresse
    assert p.evaluate(REGELN) == []
    # Im Muster liegt ein Kauf vor dem ersten Indexkurs: keine Indexlinie zu allem. Mit Käufen, die alle einen haben, gehört sie zu „Alles zusammen“
    expect(p.locator("#chNotiz")).to_have_text("Ohne Indexlinie: Zu 1 Kauf fehlt der Indexkurs. Zeitraum „5 Jahre“ wählen")
    s.oeffne(f"{SEITE}?f=papier:ZZ00WELT0001,ZZ00NORD0002")
    expect(p.locator("#chBild .ln-index")).to_have_count(1)
    p.locator("#chBild").focus()
    p.keyboard.press("End")
    expect(p.locator("#ttip")).to_contain_text("gleiches Geld wie Alles zusammen")
    assert zeile(p, ALLES).locator("td.n").nth(1).inner_text() in p.locator("#ttip").inner_text()
    s.sauber()


@pytest.mark.parametrize("zr", ["seit", "1j", "lj", "j2024"])
def test_ende_jeder_linie_ist_die_zahl_von_papiere(seite, zr):
    """Prüfungen 1, 3 und 6: Rendite, Gewinn und Vergleich mit dem Index stehen Zeichen für Zeichen so da wie auf „Papiere“."""
    s = seite()
    lies = """() => Object.fromEntries([...document.querySelectorAll('.wp-tabelle :is(tbody tr, tr.wp-summe)')].map(z => { const g = z.querySelector('[data-sp=gewinn]'), i = z.querySelector('[data-sp=idx]'),
      kurz = c => c.firstChild ? [...c.childNodes].filter(n => !(n.classList && n.classList.contains('sub'))).map(n => n.textContent).join('').trim() : '';
      const a = z.querySelector('a.wp-haupt'), wer = z.matches('.wp-summe') ? '*' : a && a.dataset.k || (a ? decodeURIComponent(a.hash.split('?')[0].split('/')[2] || '') : '') || z.querySelector('.wp-name > div').firstChild.textContent;
      return [wer, [kurz(g), (g.querySelector('.sub:not(.wp-eng)') || g).textContent.trim(), kurz(i)]]; }))"""
    ohne = {"–", "fehlt"}
    for li in ("papier", "kauf", "land", "branche"):
        soll = s.oeffne(f"#/kaeufe?g={li}&zr={zr}").evaluate(lies)
        p = s.oeffne(f"{SEITE}?li={li}&zr={zr}")
        prozent = p.evaluate(ZEILEN)
        # „Alle zeigen“, damit jede Linie gezeichnet ist: ihr letzter Punkt steht in der Blase
        if not p.locator("#chAlle").get_attribute("aria-disabled") and p.locator("#chAlle").inner_text() == "Alle zeigen":
            p.locator("#chAlle").click()
        gezeichnet = set(p.evaluate(LINIEN))
        p.get_by_role("button", name="Euro", exact=True).click()
        expect(p.locator("#seite .kachel h2 .wort")).to_have_text("Gewinn im Verlauf")
        s.ruhig()
        euro = p.evaluate(ZEILEN)
        assert len(prozent) == len(euro) > 1
        verglichen = 0
        for r, g in zip(prozent, euro):
            name = r["k"] if li in ("papier", "kauf") or r["k"] == "*" else r["name"]
            gewinn, rendite, index = soll[name]
            if gewinn in ohne:
                assert r["zahl"] == g["zahl"] == "–" and r["k"] not in gezeichnet, name
                continue
            assert (r["zahl"], g["zahl"], g["index"]) == (rendite, gewinn, index), (li, name)
            verglichen += 1
        assert verglichen >= max(2, len(prozent) - 3)
        assert soll["*"][0] == euro[0]["zahl"]
        # die Reihe selbst endet dort, in Euro und in Prozent: gemessen am Vorlesetext des gezeichneten Bildes
        for r in [x for x in euro if x["k"] in gezeichnet][:4]:
            ende_im_bild(p, r, lambda t, r=r: abs(betrag(t) - betrag(r["zahl"])) <= 0.5)                  # im Bild ohne Cent
        p.get_by_role("button", name="Prozent", exact=True).click()
        expect(p.locator("#seite .kachel h2 .wort")).to_have_text("Rendite gesamt im Verlauf")
        s.ruhig()
        for r in [x for x in prozent if x["k"] in gezeichnet][:4]:
            ende_im_bild(p, r, lambda t, r=r: t == r["zahl"])
    s.sauber()


def betrag(t):
    return float(re.sub(r"[^\d,−]", "", t).replace(",", ".").replace("−", "-"))


def ende_im_bild(p, r, stimmt):
    """Die Linie auswählen; der Vorlesetext des Bildes nennt dann ihren letzten Wert."""
    knopf = p.locator(f'#chListe tr[data-linie="{r["k"]}"] button.ch-name')
    if knopf.get_attribute("aria-pressed") == "false":
        knopf.click()
    muster = re.compile(f": {re.escape(r['name'])}, vom .* am Ende (.*?)\\. ")
    expect(p.locator("#chBild")).to_have_attribute("aria-label", muster)
    ende = muster.search(p.locator("#chBild").get_attribute("aria-label")).group(1)
    assert stimmt(ende), (r, ende)


@pytest.mark.parametrize("zr", ["seit", "j2024"])
def test_die_papierseite_nennt_dieselben_zahlen(seite, zr):
    s = seite()
    p = s.oeffne(f"{SEITE}?zr={zr}")
    prozent = p.evaluate(ZEILEN)[1:]
    euro = {z["k"]: z for z in s.oeffne(f"{SEITE}?zr={zr}&ma=eur").evaluate(ZEILEN)}
    for z in prozent[:5]:
        stand = s.oeffne(f"#/papier/{z['k']}?zr={zr}").locator("#standHeute")
        expect(stand.locator(".pa-notiz p").first).to_contain_text(z["zahl"])
        expect(stand).to_contain_text(euro[z["k"]]["zahl"])
        assert euro[z["k"]]["index"].split(" €")[0] in stand.locator(".pa-notiz").inner_text()
    s.sauber()


@pytest.mark.parametrize("ma", ["", "?ma=eur"])
def test_ueberschrift_und_spaltenkopf_heissen_verschieden(seite, ma):
    p = seite().oeffne(SEITE + ma)
    koepfe = p.locator("#chListe thead button").evaluate_all("l => l.map(k => k.textContent.trim())")
    titel = p.locator("#seite .kachel h2 .wort").inner_text()
    assert titel not in koepfe and any(k and titel.startswith(k) for k in koepfe), (titel, koepfe)


def test_verdrehte_adresse_zeigt_die_seite_und_fuehrt_nichts_aus(seite):
    """Was in der Adresse steht, ist nur ein Schlüssel zum Nachsehen: nie Aufbau, Skript oder eine Eigenschaft von Object."""
    s = seite()
    s.page.add_init_script("window.alert = () => { window.ausgefuehrt = true; }")
    boese = "%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E"
    for q in ("wa=%25e0&hl=%25e0", "wa=%e0", "li=constructor&wa=__proto__,constructor&hl=constructor&idx=constructor", f"li={boese}&ma={boese}&wa={boese}&hl={boese}&idx={boese}&zr={boese}"):
        p = s.oeffne(f"{SEITE}?{q}")
        expect(p.locator("#seite .kachel h2 .wort")).to_have_text("Rendite gesamt im Verlauf")
        expect(p.locator("#chLinien")).to_have_value("papier")
        assert p.locator("#seite img").count() == 0 and not p.evaluate("() => window.ausgefuehrt")
        assert p.evaluate(LINIEN) == []
        p.locator("#chListe button.ch-name").nth(1).click()                          # bedienbar bleibt sie auch
        expect(p.locator("#chBild path[data-schluessel]")).to_have_count(1)
    for q in (f"f=land:{boese}", f"q={boese}"):
        p = s.oeffne(f"{SEITE}?{q}")
        expect(p.locator("#seite .chip")).to_contain_text("<img src=x")               # als Text
        assert p.locator("#seite img").count() == 0 and not p.evaluate("() => window.ausgefuehrt")
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 1181])
def test_namen_am_linienende_und_vergleich_in_einer_zeile(seite, breite):
    s = seite(breite)
    p = s.oeffne(f"{SEITE}?hl=ZZ00POLA0004")
    assert re.sub(r"\s+", " ", " ".join(p.locator("#chBild .ende").all_text_contents())).count("Polarstern Software Inc.") == 1
    s.oeffne(f"{SEITE}?ma=eur")
    zeilen = p.evaluate("""() => [...document.querySelectorAll('#chListe tbody td.n')].map(z => { const b = document.createRange(); b.selectNodeContents(z);
      return new Set([...b.getClientRects()].map(r => Math.round(r.bottom / 6))).size; })""")
    assert zeilen and set(zeilen) == {1}, zeilen                                       # „1.087 € weniger“ bricht nicht um
    s.sauber()


def test_summe_der_linien_passt_zur_uebersicht(seite):
    s = seite()
    p = s.oeffne("#/uebersicht")
    gewinn = re.sub(r"[^\d,.+−]", "", p.locator("#n-gewinn .num").first.inner_text())
    s.oeffne(f"{SEITE}?ma=eur")
    fuss = p.locator("#chListe tfoot tr")
    expect(fuss).to_have_count(3)                                                    # Linien, ohne Papier, zusammen
    zahl = lambda t: float(re.sub(r"[^\d,−]", "", t).replace(",", ".").replace("−", "-"))
    summe, ohne, gesamt = (zahl(fuss.nth(i).locator("td.n").first.inner_text()) for i in range(3))
    einzeln = sum(zahl(z["zahl"]) for z in p.evaluate(ZEILEN)[1:] if z["zahl"] != "–")
    assert abs(einzeln - summe) < 0.06 and abs(summe + ohne - gesamt) < 0.011        # die Zeilen sind auf Cent gerundet
    assert abs(zahl(gewinn) - gesamt) <= (0.5 if "," not in gewinn else 0.011)
    expect(p.locator("#chBild .ln-index")).to_have_count(0)                          # in Euro keine Indexlinie
    s.oeffne(SEITE)
    expect(p.locator("#chListe tfoot")).to_have_count(0)                             # Prozente addiert man nicht
    s.oeffne(f"{SEITE}?ma=eur&f=land:USA")
    expect(p.locator("#chListe tfoot tr")).to_have_count(1)                          # mit Filter gehören Kosten ohne Papier zu nichts
    s.sauber()


def test_auswahl_haekchen_und_adresse_ueberleben_das_neuladen(seite):
    s = seite()
    p = s.oeffne(SEITE)
    nord = "ZZ00NORD0002"
    gezeichnet = zeichnungen(p)
    zeile(p, "Nordlicht Energie AG").click()
    expect(linie(p, nord)).to_have_class(re.compile("ln-wahl"))
    expect(zeile(p, "Nordlicht Energie AG").locator("button.ch-name")).to_have_attribute("aria-pressed", "true")
    assert p.locator("#chBild .marke-auf").count() >= 2 and p.locator("#chBild .marke-ab").count() >= 1
    expect(p.locator("#chBild")).to_have_attribute("aria-label", re.compile("Nordlicht Energie AG"))
    zeile(p, "Kranich Logistik AG").get_by_role("checkbox").click()
    expect(linie(p, "ZZ00KRAN0005")).to_have_count(0)
    zeile(p, "Nordlicht Energie AG").get_by_role("button", name="Nordlicht Energie AG anheften").click()
    zeile(p, "Weltaktien ETF (Beispiel)").click()
    expect(linie(p, nord)).to_have_class(re.compile("ln-heft-1"))                    # bleibt kräftig, auch wenn eine andere gewählt ist
    assert zeichnungen(p) == gezeichnet                                              # nur Bild und Zeilen, nie die ganze Seite
    vorher = p.evaluate(ZEILEN)
    p.reload()
    s.ruhig()
    assert p.evaluate(ZEILEN) == vorher
    expect(linie(p, "ZZ00WELT0001")).to_have_class(re.compile("ln-wahl"))
    expect(linie(p, "ZZ00KRAN0005")).to_have_count(0)
    zeile(p, "Weltaktien ETF (Beispiel)").click()                                    # ein zweiter Klick hebt die Wahl auf
    expect(p.locator("#chBild .ln-wahl")).to_have_count(0)
    zeile(p, "Weltaktien ETF (Beispiel)").click()
    zeile(p, "Weltaktien ETF (Beispiel)").get_by_role("checkbox").click()            # wer das Häkchen nimmt, nimmt auch die Wahl
    assert "hl=" not in p.url and "ZZ00WELT0001" not in p.url
    zeile(p, "Weltaktien ETF (Beispiel)").click()                                    # eine Linie ohne Häkchen wählen zeigt sie auch
    expect(linie(p, "ZZ00WELT0001")).to_have_class(re.compile("ln-wahl"))
    p.locator("#chLinien").select_option("region")                                   # andere Linien: Häkchen und Wahl gelten nicht mehr
    expect(zeile(p, "Europa")).to_have_count(1)
    assert "li=region" in p.url and "wa=" not in p.url and "hl=" not in p.url
    assert sorted(p.evaluate(LINIEN)) == sorted(angehakt(p)) and len(angehakt(p)) == len(p.evaluate(ZEILEN))
    s.oeffne(f"{SEITE}?wa={nord}&hl={nord}")                                         # so führt ein Verweis von der Seite eines Papiers hierher
    assert p.evaluate(LINIEN) == [nord]
    expect(p.locator("#chBild .ln-index")).to_have_count(1)
    s.oeffne(f"{SEITE}?li=quatsch&wa=gibts,nicht&hl=nie")
    expect(p.locator("#chLinien")).to_have_value("papier")
    expect(p.locator("#chBild")).to_have_text("Wähle eine Linie aus der Liste.")
    s.sauber()


def test_hervorheben_aus_bild_und_liste(seite):
    s = seite()
    viele(s, 45)
    p = s.oeffne(SEITE)
    p.locator("#chAlle").click()
    expect(p.locator("#chBild path[data-schluessel]")).to_have_count(50)
    erste = p.locator("#chListe tbody tr").nth(3)
    erste.hover()
    k = erste.get_attribute("data-linie")
    expect(linie(p, k)).to_have_class(re.compile("hervor"))
    expect(p.locator("#chBild svg")).to_have_class(re.compile("gedimmt"))
    b = p.locator("#chBild").bounding_box()
    p.mouse.move(b["x"] + b["width"] * .5, b["y"] + b["height"] * .93)               # am unteren Rand: irgendeine schwache Linie, weit unten in der Liste
    hervor = p.locator("#chListe tr.hervor")
    expect(hervor).to_have_count(1)
    k = hervor.get_attribute("data-linie")
    expect(linie(p, k)).to_have_class(re.compile("hervor"))
    p.wait_for_function("""() => { const z = document.querySelector('#chListe tr.hervor').getBoundingClientRect(), r = document.getElementById('chListe').getBoundingClientRect(); return z.top >= r.top && z.bottom <= r.bottom + 1; }""")
    blase = p.locator("#ttip")
    expect(blase).to_be_visible()
    assert 1 <= blase.locator(".tr").count() <= 6
    expect(blase).to_contain_text(re.compile(r"%, [+−]?[\d.]+ €"))                    # Rendite und Gewinn der hervorgehobenen
    p.mouse.down()
    p.mouse.up()
    expect(linie(p, k)).to_have_class(re.compile("ln-wahl"))
    expect(blase).to_be_visible()                                                    # Fadenkreuz und Blase bleiben beim Auswählen stehen
    p.locator("#seite h1").hover()
    expect(blase).to_be_hidden()
    expect(hervor).to_have_count(0)
    s.sauber()


def test_hoechstens_fuenfzig_linien(seite):
    s = seite()
    viele(s, 70)
    p = s.oeffne(SEITE)
    stand, grenze = p.locator(".ch-stand [role=status]"), p.locator("#chGrenze")
    expect(grenze).to_be_hidden()
    p.get_by_role("button", name="50 Linien zeigen").click()
    expect(p.locator("#chBild path[data-schluessel]")).to_have_count(50)
    expect(stand).to_have_text(re.compile(r"^50 von \d+ Linien, die größten$"))
    expect(grenze).to_have_text("Mehr als 50 Linien gehen nicht. Nimm zuerst eine weg.")
    frei = p.locator("#chListe input:not(:checked):not(:disabled)").first
    expect(frei).to_have_attribute("aria-disabled", "true")
    frei.click(force=True)                                                           # gesperrt, aber erreichbar: Der Klick ändert nichts
    assert len(angehakt(p)) == 50
    p.locator("#chListe tbody tr", has=p.locator("input[aria-disabled]")).first.locator("button.ch-name").click()
    assert len(angehakt(p)) == 50
    p.locator("#chListe input:checked").nth(3).click()
    expect(stand).to_have_text(re.compile(r"^49 von \d+ Linien$"))
    expect(grenze).to_be_hidden()
    expect(p.locator("#chListe input[aria-disabled]")).to_have_count(0)
    alle = [z["k"] for z in p.evaluate(ZEILEN) if p.locator(f'#chListe tr[data-linie="{z["k"]}"] input').is_enabled()]
    s.oeffne(f"{SEITE}?wa={','.join(alle[5:56])}")                                   # eine Adresse mit 51: die ersten 50
    assert sorted(angehakt(p)) == sorted(alle[5:55])
    expect(grenze).to_be_visible()
    p.locator("#chListe input:checked").first.click()                                # die 51. rückt nicht nach
    expect(p.locator("#chBild path[data-schluessel]")).to_have_count(49)
    p.locator("#chKeine").click()
    expect(p.locator("#chBild")).to_have_text("Wähle eine Linie aus der Liste.")
    expect(p.locator("#chKeine")).to_be_focused()
    assert p.url.endswith("wa=,")
    p.reload()
    s.ruhig()
    assert angehakt(p) == []
    p.locator("#chAlle").click()
    p.get_by_role("button", name="Die 10 größten zeigen").click()
    assert len(angehakt(p)) == 11
    s.sauber()


def test_filter_leiste_und_schildchen(seite):
    s = seite()
    p = s.oeffne(f"{SEITE}?f=status:bestand")
    alle = len(p.evaluate(ZEILEN))
    p.locator("#filterBtn").click()
    fenster = p.locator("#formular")
    expect(fenster.locator("legend")).to_have_text(["Branche", "Land", "Region", "Papier"])
    fenster.get_by_role("checkbox", name="Deutschland").check()
    fenster.get_by_role("button", name=re.compile(r"^\d+ Käufe? zeigen$")).click()
    expect(p.locator("#seite .chip")).to_have_count(2)                               # der Filter von „Papiere“ bleibt
    expect(p.locator("#filterBtn")).to_have_text("Filter, 2 aktiv")
    expect(p.locator("#filterBtn")).to_be_focused()
    assert 1 < len(p.evaluate(ZEILEN)) < alle
    p.locator("#suche").fill("nordlicht")
    expect(p.locator("#chListe tbody tr")).to_have_count(2)
    expect(p.locator("#suche")).to_be_focused()
    p.get_by_role("button", name="Filter zurücksetzen").click()
    expect(p.locator("#seite .chip")).to_have_count(0)
    p.locator("#suche").fill("gibtsnicht")
    leer = p.locator("#seite [data-lage=treffer]")
    expect(leer).to_be_visible()
    expect(p.locator("#seite .kachel")).to_have_count(0)
    leer.get_by_role("button").click()
    expect(p.locator("#seite .kachel")).to_have_count(1)
    s.sauber()


def test_nur_mit_der_tastatur(seite):
    s = seite()
    p = s.oeffne(SEITE)
    p.locator("#chBild").focus()
    p.keyboard.press("End")
    expect(p.locator("#ttip")).to_be_visible()
    p.keyboard.press("ArrowDown")
    p.keyboard.press("ArrowDown")
    k = p.locator("#chListe tr.hervor").get_attribute("data-linie")
    p.keyboard.press("Enter")
    expect(linie(p, k)).to_have_class(re.compile("ln-wahl"))
    expect(p.locator("#chBild")).to_be_focused()
    p.keyboard.press("Enter")                                                        # noch einmal: Wahl aufgehoben
    expect(p.locator("#chBild .ln-wahl")).to_have_count(0)
    p.keyboard.press("Escape")
    expect(p.locator("#ttip")).to_be_hidden()
    # Liste: ein Halt für das Häkchen, einer für den Namen, dann die Pfeile
    p.locator('#chListe input[tabindex="0"]').focus()
    p.keyboard.press("Tab")
    namen = p.locator("#chListe button.ch-name")
    expect(namen.nth(0)).to_be_focused()
    p.keyboard.press("ArrowDown")
    expect(namen.nth(1)).to_be_focused()
    k = p.locator("#chListe tr", has=p.locator("button:focus")).get_attribute("data-linie")
    expect(linie(p, k)).to_have_class(re.compile("hervor"))                          # der Fokus hebt die Linie hervor
    p.keyboard.press("Space")
    expect(linie(p, k)).to_have_count(0)
    expect(namen.nth(1)).to_be_focused()
    p.keyboard.press("Space")
    expect(linie(p, k)).to_have_class(re.compile("hervor"))
    p.keyboard.press("Enter")
    expect(linie(p, k)).to_have_class(re.compile("ln-wahl"))
    p.keyboard.press("Tab")
    p.keyboard.press("Enter")                                                        # „Anheften“
    expect(p.locator("#chListe button:focus")).to_have_text("Lösen")
    p.locator("#chListe thead button").nth(1).focus()
    p.keyboard.press("Enter")                                                        # sortieren behält Fokus, Wahl und Häkchen
    expect(p.locator("#chListe th[aria-sort=descending]")).to_contain_text("Rendite gesamt")
    expect(p.locator("#chListe thead button").nth(1)).to_be_focused()
    expect(linie(p, k)).to_have_class(re.compile("ln-wahl"))
    werte = [float(z["zahl"].replace("−", "-").replace(".", "").replace(",", ".").rstrip(" %")) for z in p.evaluate(ZEILEN)[1:] if z["zahl"] != "–"]
    assert werte == sorted(werte, reverse=True)
    s.sauber()


def test_was_keine_linie_hat_sagt_die_liste(seite):
    s = seite()
    d = copy.deepcopy(s.ersatz.echt("/api/depot"))
    ohne_kurs, geschenkt = "ZZ00KRAN0005", "ZZ00STRN0008"
    d["kurse"][ohne_kurs] = [None] * len(d["tage"])
    for t in d["tranchen"]:
        if t["isin"] == geschenkt:
            t["einstand"] = 0
    s.page.route("**/api/depot", lambda r: r.fulfill(json=d))
    p = s.oeffne(SEITE)
    fehlt = zeile(p, "Kranich Logistik AG")
    expect(fehlt).to_contain_text("Kurs fehlt")
    expect(fehlt.get_by_role("link", name="Ergänzen")).to_have_attribute("href", re.compile("einstellungen"))
    expect(zeile(p, "Sternwarte Bau AG")).to_contain_text("Kaufpreis null, darum keine Rendite")
    for z in (fehlt, zeile(p, "Sternwarte Bau AG")):
        expect(z.get_by_role("checkbox")).to_be_disabled()
        assert z.get_attribute("data-linie") not in p.evaluate(LINIEN)
    p.locator("#chLinien").select_option("kauf")
    offen = p.locator("#chListe tr", has_text="Kaufpreis fehlt").first
    expect(offen.get_by_role("link", name="Kaufpreis eintragen")).to_be_visible()
    expect(offen.get_by_role("checkbox")).to_be_disabled()
    namen = [(z["name"], p.locator(f'#chListe tr[data-linie="{z["k"]}"] th').inner_text()) for z in p.evaluate(ZEILEN)]
    assert len({t for _, t in namen}) == len(namen)                                  # keine zwei Zeilen lesen sich gleich
    expect(p.locator("#chListe tr", has_text="verkauft am").first).to_contain_text(re.compile(r"verkauft am \d\d\.\d\d\.\d{4}"))
    s.oeffne(f"{SEITE}?f=einstand:offen")                                            # nur Käufe ohne Kaufpreis
    expect(p.locator("#chBild")).to_have_text("Zu diesen Käufen gibt es keine Linie.")
    s.sauber()


def test_ohne_index_und_ohne_indexkurs(seite):
    s = seite()
    d = copy.deepcopy(s.ersatz.echt("/api/depot"))
    name = d["index_standard"] or next(iter(d["index"]))
    halb = {**d, "index": {name: [None] * 800 + d["index"][name][800:]}}
    s.page.route("**/api/depot", lambda r: r.fulfill(json=halb))
    p = s.oeffne(SEITE)
    expect(p.locator("#chBild .ln-index")).to_have_count(0)
    expect(p.locator("#chNotiz")).to_contain_text(re.compile(r"Ohne Indexlinie: Zu \d+ Käufen fehlt der Indexkurs\."))
    halb["index"] = {}
    halb["index_standard"] = None
    s.oeffne(SEITE)
    expect(p.locator("#chListe thead th")).to_have_count(3)                          # die Spalte entfällt
    expect(p.locator("#chNotiz p")).to_have_count(0)
    s.sauber()


def test_eine_linie_die_alle_flach_drueckt(seite):
    s = seite()
    d = copy.deepcopy(s.ersatz.echt("/api/depot"))
    d["kurse"]["ZZ00MOEN0006"] = [k and k * (1 + 60 * i / len(d["tage"])) for i, k in enumerate(d["kurse"]["ZZ00MOEN0006"])]
    s.page.route("**/api/depot", lambda r: r.fulfill(json=d))
    p = s.oeffne(SEITE)
    expect(p.locator("#chFlach")).to_contain_text("Möwe Netze AG drückt die übrigen Linien flach.")
    p.get_by_role("button", name="Linie wegnehmen").click()
    expect(linie(p, "ZZ00MOEN0006")).to_have_count(0)
    expect(p.locator("#chFlach")).to_have_count(0)
    expect(p.locator("#chBild")).to_be_focused()
    s.sauber()


@pytest.mark.parametrize("ma", ["", "&ma=eur"])
def test_betraege_verbergen(seite, ma):
    s = seite()
    p = s.oeffne(f"{SEITE}?hl=ZZ00NORD0002&wa=*,ZZ00NORD0002,ZZ00WELT0001{ma}")
    p.keyboard.press("v")
    p.wait_for_function("() => document.body.classList.contains('verborgen')")
    s.ruhig()
    p.locator("#chBild").focus()
    p.keyboard.press("End")
    expect(p.locator("#ttip")).to_contain_text("•••••")
    text = p.evaluate("""() => [document.getElementById('cVergleich').innerText, document.getElementById('ttip').innerText, ...[...document.querySelectorAll('#cVergleich [aria-label]')].map(n => n.getAttribute('aria-label')),
      ...[...document.querySelectorAll('#chBild text')].map(n => n.textContent)].join('\\n')""")
    assert not re.search(r"\d[\d.,]*\s*(€|Tsd|Mio)", text), text
    if not ma:
        assert re.search(r"[+−]\d+,\d %", text)                                      # Prozente bleiben
    s.sauber()


@pytest.mark.parametrize("schema", ["light", "dark"])
@pytest.mark.parametrize("breite", [1440, 1181, 1180, 761])
def test_bild_und_liste_in_jeder_breite(seite, breite, schema):
    s = seite(breite, schema)
    viele(s, 30)
    p = s.oeffne(f"{SEITE}?hl=ZZ00NORD0002")
    bild, liste = p.locator("#chBild").bounding_box(), p.locator("#chListe").bounding_box()
    assert (liste["x"] > bild["x"] + bild["width"] - 1) == (breite > 1180)
    assert liste["height"] <= 441 and p.evaluate("() => { const l = document.getElementById('chListe'); return l.scrollHeight > l.clientHeight && l.scrollWidth <= l.clientWidth; }")
    assert p.evaluate(REGELN) == []
    # umgeschaltet zwischen Hell und Dunkel bleibt die Rollstelle der Liste
    p.evaluate("() => { document.getElementById('chListe').scrollTop = 300; }")
    s.ruhig()
    groesse(p, breite - 1 if breite not in (1181, 761) else breite + 1, 900)
    assert abs(p.evaluate("() => document.getElementById('chListe').scrollTop") - 300) <= 1
    if breite not in (1181, 761):
        s.breite -= 1
    else:
        s.breite += 1
    s.sauber()


@pytest.mark.messung
def test_tempo_mit_fuenfzig_linien(seite):
    from tests.oberflaeche.test_tempo_gross import Konto
    s = seite()
    Konto(s)
    p = s.oeffne(SEITE)
    eich = eichung(p)
    wechsel = """async li => { const war = performance.getEntriesByName('lotwise:gezeichnet').length, w = document.getElementById('chLinien'), t = performance.now();
      w.value = li; w.dispatchEvent(new Event('change'));
      while (performance.getEntriesByName('lotwise:gezeichnet').length === war) await new Promise(f => setTimeout(f));
      document.body.offsetHeight; return performance.now() - t; }"""
    tut = "async id => { const k = typeof id === 'string' ? document.getElementById(id) : document.querySelectorAll('#chListe input:checked')[5], t = performance.now(); k.click(); document.body.offsetHeight; return performance.now() - t; }"
    zeiten = {"50 Linien zeigen": p.evaluate(tut, "chAlle"), "ein Häkchen weg": p.evaluate(tut, 5)}
    assert p.locator("#chBild path[data-schluessel]").count() == 49
    for li in ("kauf", "land", "region", "branche", "papier"):
        zeiten[f"Linien je {li}"] = p.evaluate(wechsel, li)
    zeiten["alle Käufe, 50 Linien"] = (p.evaluate(wechsel, "kauf"), p.evaluate(tut, "chAlle"))[1]
    zu = """async h => { const war = performance.getEntriesByName('lotwise:gezeichnet').length, t = performance.now(); location.hash = h;
      while (performance.getEntriesByName('lotwise:gezeichnet').length === war) await new Promise(f => setTimeout(f));
      document.body.offsetHeight; return performance.now() - t; }"""
    for was, h in (("Reiter Depot", "#/charts"), ("Reiter Vergleich", SEITE), ("Vergleich, ein Jahr", f"{SEITE}?zr=1j"), ("Depot, ein Jahr", "#/charts?zr=1j"), ("Depot, seit Kauf", "#/charts"), ("Vergleich in Euro", f"{SEITE}?ma=eur")):
        zeiten[was] = p.evaluate(zu, h)
    eich = min(eich, eichung(p))
    print(f"Eichung {eich:.0f} ms; " + ", ".join(f"{k} {v:.0f} ms" for k, v in zeiten.items()))
    for k, v in zeiten.items():
        pruefe(k, v, eich, 40, 3000)
    s.sauber()


def test_auswaehlen_behaelt_die_vorgabe(seite):
    """Eine Linie auszuwählen ist keine Wahl der Häkchen: Nach einem Wechsel von Suche oder Filter gilt weiter die Vorgabe."""
    s = seite()
    p = s.oeffne(SEITE)
    vorgabe = angehakt(p)
    p.locator("#suche").fill("nordlicht")
    expect(p.locator("#chListe tbody tr")).to_have_count(2)
    zeile(p, "Nordlicht Energie AG").click()
    expect(linie(p, "ZZ00NORD0002")).to_have_class(re.compile("ln-wahl"))
    p.locator("#suche").fill("")
    expect(p.locator("#chListe tbody tr")).not_to_have_count(2)
    s.ruhig()
    assert angehakt(p) == vorgabe
    expect(linie(p, "ZZ00NORD0002")).to_have_class(re.compile("ln-wahl"))
    s.oeffne(SEITE)
    viele(s, 30)
    s.oeffne(SEITE)
    p.locator("#chListe input:checked").nth(2).locator("xpath=ancestor::tr").locator("button.ch-name").click()
    expect(p.locator("#chBild .ln-wahl")).to_have_count(1)
    p.evaluate("location.hash += '&f=land:Brasilien'")
    expect(p.locator("#seite .chip")).to_have_count(1)
    s.ruhig()
    assert len(angehakt(p)) == len(p.evaluate(ZEILEN)) > 3                            # die größten aus Brasilien, nicht nur „Alles zusammen“
    s.sauber()


def test_haekchen_unter_einem_filter_laesst_die_uebrigen_stehen(seite):
    s = seite()
    p = s.oeffne(SEITE)
    vorgabe = angehakt(p)
    p.locator("#suche").fill("nordlicht")
    expect(p.locator("#chListe tbody tr")).to_have_count(2)
    zeile(p, "Nordlicht Energie AG").get_by_role("checkbox").click()
    expect(linie(p, "ZZ00NORD0002")).to_have_count(0)
    p.locator("#suche").fill("")
    expect(p.locator("#chListe tbody tr")).not_to_have_count(2)
    s.ruhig()
    assert angehakt(p) == [k for k in vorgabe if k != "ZZ00NORD0002"]
    # eine eigene Wahl bleibt es auch, wenn der Filter gerade genau sie als größte zeigt
    s.oeffne(f"{SEITE}?wa=*,ZZ00NORD0002&q=nordlicht")
    zeile(p, "Nordlicht Energie AG").click()
    p.locator("#suche").fill("")
    expect(p.locator("#chListe tbody tr")).not_to_have_count(2)
    s.ruhig()
    assert angehakt(p) == ["*", "ZZ00NORD0002"]
    # zurück auf die Vorgabe: Die Adresse nennt keine Linien mehr
    s.oeffne(SEITE)
    for _ in range(2):
        zeile(p, "Nordlicht Energie AG").get_by_role("checkbox").click()
        s.ruhig()
    assert "wa=" not in p.url and angehakt(p) == vorgabe
    s.sauber()


def test_nur_eine_zahlung_nach_dem_verkauf_ist_kein_kaufpreis_null(seite):
    """Im Zeitraum liegt nur noch eine Dividende: Der Kaufpreis ist bekannt, es fehlt der Bestand."""
    s = seite()
    d = copy.deepcopy(s.ersatz.echt("/api/depot"))
    t = next(t for t in d["tranchen"] if t["isin"] == "ZZ00STRN0008")
    d["tranchen"] = [x for x in d["tranchen"] if x["isin"] != "ZZ00STRN0008"] + [{**t, "datum": "2023-03-01", "stueck": 10, "rest": 0, "einstand": 1000, "einstand_offen": False, "erloes_offen": False,
        "abgaenge": [{"buchung_id": 910_001, "datum": "2023-12-15", "art": "verkauf", "stueck": 10, "brutto": 1100, "netto": 1100, "gebuehren": 0, "steuern": 0}],
        "ertraege": [{"buchung_id": 910_002, "datum": "2024-01-15", "typ": "dividende", "brutto": 25, "netto": 25}]}]
    s.page.route("**/api/depot", lambda r: r.fulfill(json=d))
    for ma in ("", "&ma=eur"):
        p = s.oeffne(f"{SEITE}?zr=j2024{ma}")
        z = zeile(p, "Sternwarte Bau AG")
        expect(z).to_contain_text("Im Zeitraum kein Bestand, darum keine Linie")
        expect(z).not_to_contain_text("Kaufpreis")
        expect(z.get_by_role("checkbox")).to_be_disabled()
    expect(z.locator("td.n").first).to_have_text("+25,00 €")
    s.sauber()


def test_fusszeile_geht_nach_dem_entfernen_eines_filters_auf(seite):
    s = seite()
    d = copy.deepcopy(s.ersatz.echt("/api/depot"))
    for papier in d["papiere"].values():
        papier["region"] = "Europa"
    s.page.route("**/api/depot", lambda r: r.fulfill(json=d))
    p = s.oeffne(f"{SEITE}?ma=eur&f=region:Europa")
    fuss = p.locator("#chListe tfoot tr")
    expect(fuss).to_have_count(1)
    p.locator("#seite .chip button, #seite button.chip").first.click()
    expect(fuss).to_have_count(3)
    s.ruhig()
    summe, ohne, gesamt = (betrag(fuss.nth(i).locator("td.n").first.inner_text()) for i in range(3))
    assert abs(ohne) > 1 and abs(summe + ohne - gesamt) < 0.011, (summe, ohne, gesamt)
    # und umgekehrt: Mit dem Filter gehört nichts ohne Papier dazu
    p.evaluate("location.hash = '#/uebersicht'")
    p.locator("#n-gewinn").wait_for()
    assert abs(betrag(p.locator("#n-gewinn .num").first.inner_text()) - gesamt) <= 0.5
    p.evaluate("location.hash = '#/uebersicht?f=region:Europa'")
    expect(p.locator("#seite .chip")).to_have_count(1)
    s.ruhig()
    assert abs(betrag(p.locator("#n-gewinn .num").first.inner_text()) - summe) <= 0.5
    s.sauber()


def test_weg_zum_zeitraum_mit_indexlinie(seite):
    s = seite()
    p = s.oeffne(SEITE)
    expect(p.locator("#chBild .ln-index")).to_have_count(0)
    weg = p.locator("#chNotiz").get_by_role("button", name="Zeitraum „5 Jahre“ wählen")
    weg.focus()
    p.keyboard.press("Enter")
    expect(p.locator("#chBild .ln-index")).to_have_count(1)
    expect(p.locator(".zeitraum select")).to_have_value("5j")
    expect(p.locator("#chNotiz")).not_to_contain_text("Ohne Indexlinie")
    expect(p.locator("#chBild")).to_be_focused()
    p.go_back()                                                                      # ein eigener Schritt im Verlauf, wie die Wahl oben
    expect(p.locator("#chBild .ln-index")).to_have_count(0)
    # ohne jeden Indexkurs gibt es keinen solchen Zeitraum und keinen Weg
    d = copy.deepcopy(s.ersatz.echt("/api/depot"))
    d["index"] = {n: [None] * len(r) for n, r in d["index"].items()}
    s.page.route("**/api/depot", lambda r: r.fulfill(json=d))
    s.oeffne(SEITE)
    expect(p.locator("#chNotiz")).to_contain_text("Ohne Indexlinie")
    expect(p.locator("#chNotiz button", has_text="Zeitraum")).to_have_count(0)


def test_auf_papier_steht_die_ganze_liste(seite):
    """Die Liste rollt am Bildschirm in sich; im Ausdruck wäre alles unter ihrem Rand weg."""
    s = seite(1000)
    p = s.oeffne("#/charts/vergleich?li=kauf")
    expect(p.locator("#chListe tbody tr").first).to_be_visible()
    hoch = "e => [e.scrollHeight, e.clientHeight]"
    ganz, zu_sehen = p.locator("#chListe").evaluate(hoch)
    assert ganz > zu_sehen + 100
    p.emulate_media(media="print")
    ganz, zu_sehen = p.locator("#chListe").evaluate(hoch)
    assert ganz <= zu_sehen + 1
    s.sauber()

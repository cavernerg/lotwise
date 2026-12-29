"""Seite „Charts“, Reiter „Depot“: die vier Kacheln am Musterdepot. Die Erwartung rechnet der Test im Browser mit den Funktionen aus
rechnen.js selbst nach, nicht mit dem Code der Seite."""
import re

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche.conftest import Seite, unterwegs
from tests.oberflaeche.test_depotwahl import _zweites_depot_mit_kranich

# Alle Zahlen für „Seit Kauf“ oder einen Zeitraum, über alle Depots oder eines, so wie die Seite sie zeigen muss
ERWARTUNG = """async ({zr, depot}) => {
  const d = await import('/js/daten.js'), R = await import('/js/rechnen.js'), F = await import('/js/format.js');
  const {D, E} = d, ZR = E.zeitraum(zr || 'seit'), idx = D.index_standard || Object.keys(D.index)[0];
  const b = R.berechne(E, D, {von: ZR.von, bis: ZR.bis, steuer: true, div: true, index: idx});
  const dep = t => !depot || t.depot === depot, rs = b.rs.filter(r => dep(r.t)), ts = rs.map(r => r.t);
  const offen = R.offeneRechnen(E, b.offen, {von: ZR.von, bis: ZR.bis, steuer: true, div: true, index: idx}).filter(r => dep(r.t));
  const v = R.gegenIndexReihe(E, D, ts, ZR, idx), n = v.tage.length - 1, j = R.jahreMitIndex(E, ts, ZR, D.stand, idx);
  const jr = R.jahresRechnung(E, D, ts, offen.map(r => r.t), ZR, depot ? [depot] : null);
  const je = new Map();
  for (const r of [...rs, ...offen]) if (r.wert > 0) je.set(r.t.isin, (je.get(r.t.isin) || 0) + r.wert);
  const sum = [...je.values()].reduce((a, b) => a + b, 0), an = [...je].sort((a, b) => b[1] - a[1]);
  return {idx, tag: F.datum(v.tage[n]), gewinn: F.eur(v.gewinn[n], 2, true), index: F.eur(v.index[n], 2, true), abstand: F.eur(Math.abs(v.gewinn[n] - v.index[n]), 0),
    jahre: [...jr].reverse().map(z => [String(z.jahr), F.eur(z.ende)]), balken: j.jahre.filter(x => x.rendite != null).length,
    mittel: F.pct(j.mittel), mittelIndex: F.pct(j.mittelIndex), voll: j.voll,
    anteil: an.slice(0, 12).map(([i, w]) => [d.papier(i).name, F.nf1.format(w / sum * 100) + ' %']), papiere: an.length,
    fuenf: F.nf1.format(an.slice(0, 5).reduce((s, x) => s + x[1], 0) / sum * 100) + ' %'};
}"""


def pruefe_kacheln(s, p, e):
    expect(p.locator("#chIndexSatz")).to_contain_text(e["abstand"])
    expect(p.locator("#chIndexSatz")).to_contain_text(e["idx"])
    p.locator("#cGegenIndex details summary").click()
    erste = p.locator("#cGegenIndex details tbody tr").first
    expect(erste.locator("th")).to_have_text(e["tag"])
    expect(erste.locator("td").nth(0)).to_have_text(e["gewinn"])
    expect(erste.locator("td").nth(1)).to_have_text(e["index"])
    zeilen = p.locator("#chRechnung tbody tr")
    expect(zeilen).to_have_count(len(e["jahre"]))
    for i, (jahr, ende) in enumerate(e["jahre"]):
        expect(zeilen.nth(i).locator("th")).to_contain_text(jahr)
        expect(zeilen.nth(i)).to_contain_text(ende)
    assert p.locator("#chRechnung .r.offen").count() == 0                 # jede Zeile geht auf
    expect(p.locator("#chBalken > .name")).to_have_count(e["balken"] if e["balken"] >= 2 else 0)
    assert p.locator("#chAnteil > .name").count() >= len(e["anteil"])
    for i, (name, anteil) in enumerate(e["anteil"]):
        expect(p.locator("#chAnteil > .name").nth(i)).to_contain_text(name)
        expect(p.locator("#chAnteil > .wert").nth(i)).to_have_text(anteil)


def test_vier_kacheln_wie_selbst_gerechnet(seite):
    s = seite()
    p = s.oeffne("#/charts")
    e = p.evaluate(ERWARTUNG, {})
    pruefe_kacheln(s, p, e)
    expect(p.locator("#chSchnitt")).to_contain_text(f"{e['mittel']} im Jahr, Index {e['mittelIndex']}")
    expect(p.locator("#cJahre p").first).to_contain_text("vollen")
    if e["papiere"] > 5:
        expect(p.locator("#chFuenf")).to_have_text(f"Die fünf größten zusammen: {e['fuenf']}")
    assert p.locator("#seite .kachel").evaluate_all("l => l.map(k => k.innerText).some(t => /Lädt|keinen Bestand/.test(t))") is False
    ueb = s.oeffne("#/uebersicht").locator("#n-index")                 # derselbe Abstand wie auf der Übersicht
    expect(ueb).to_contain_text(e["abstand"])
    s.sauber()


def test_zeitraum(seite):
    s = seite()
    p = s.oeffne("#/charts?zr=1j")
    e = p.evaluate(ERWARTUNG, {"zr": "1j"})
    pruefe_kacheln(s, p, e)
    s.sauber()


def test_depotwahl_und_filter(browser, tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    _zweites_depot_mit_kranich(env)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            anfragen = []
            s.page.on("request", lambda r: anfragen.append(r.url) if "/api/rueckgang" in r.url else None)
            p = s.oeffne("#/charts?f=depot:zweit;land:USA&q=nichts")
            assert anfragen[-1].count("depot=zweit") == 1 and "land" not in anfragen[-1] and "USA" not in anfragen[-1]
            pruefe_kacheln(s, p, p.evaluate(ERWARTUNG, {"depot": "zweit"}))
            expect(p.locator("#chAnteil > .name")).to_have_count(1)
            p.locator(".seitenkopf .depotwahl").select_option(label="Alle Depots")
            expect(p.locator("#chAnteil > .name")).not_to_have_count(1)
            s.ruhig()
            assert "depot=" not in anfragen[-1]
            s.sauber()
        finally:
            s.schliessen()


def test_rueckgang_zeigt_die_antwort(seite):
    s = seite()
    p = s.oeffne("#/charts")
    r = s.ersatz.echt("/api/rueckgang?bis=" + p.evaluate("async () => (await import('/js/daten.js')).D.stand"))
    zeilen = p.locator("#cRueckgang .k-rand tbody tr")
    expect(zeilen).to_have_count((r["jetzt"] is not None) + (r["tiefster"] is not None))
    deutsch = lambda t: ".".join(reversed(t.split("-")))
    prozent = lambda v: ("−" if round(v, 1) else "") + f"{v:.1f}".replace(".", ",") + " %"
    expect(zeilen.last.locator("th")).to_have_text("Am tiefsten, " + deutsch(r["tiefster"]["tag"]))
    expect(zeilen.last.locator("td").nth(0)).to_have_text(prozent(r["tiefster"]["prozent"]))
    expect(zeilen.last.locator("td").nth(1)).to_have_text(deutsch(r["tiefster"]["hoch_tag"]))
    expect(p.locator("#cRueckgang .diagramm")).to_have_attribute("aria-label", re.compile("Rückgang vom Höchststand"))
    expect(p.locator("#chFrage")).to_have_count(0)
    p.locator("#cRueckgang details summary").click()
    assert p.locator("#cRueckgang details tbody tr").count() >= 2
    s.sauber()


@pytest.mark.parametrize("antwort,satz", [
    ({"tage": [], "werte": [], "jetzt": None, "tiefster": None, "frage_offen": False}, "Ohne Kurse lässt sich kein Rückgang zeigen."),
    ({"tage": ["2026-01-01", "2026-01-02"], "werte": [0, 0], "jetzt": {"tag": "2026-01-02", "prozent": 0, "hoch_tag": "2026-01-02"}, "tiefster": None, "frage_offen": True},
     "Offene Fragen können diese Zahl ändern.")])
def test_rueckgang_leer_und_frage(seite, antwort, satz):
    s = seite()
    s.page.route("**/api/rueckgang*", lambda r: r.fulfill(json={"datenstand": 1, "stand": "2026-01-02", **antwort}))
    p = s.oeffne("#/charts")
    expect(p.locator("#cRueckgang")).to_contain_text(satz)
    if antwort["frage_offen"]:
        expect(p.locator("#cRueckgang")).to_contain_text("Im Zeitraum gab es keinen Rückgang.")
        expect(p.locator("#cRueckgang .k-rand tbody th")).to_have_text("Auf dem Höchststand")
        p.locator("#chFrage a").click()
        expect(p.locator("#seite h1")).to_have_text("Belege")


def test_rueckgang_laesst_zeiten_ohne_bestand_leer(seite):
    """`null` ist eine Lücke in der Linie und kein Jahr in der Tabelle; liegt im ganzen Zeitraum nichts im Depot, gibt es keinen Rückgang."""
    s, kopf = seite(), {"datenstand": 1, "stand": "2023-01-03", "frage_offen": False}
    antwort = {**kopf, "tage": ["2020-01-01", "2020-01-02", "2021-01-04", "2022-01-03", "2023-01-02", "2023-01-03"], "werte": [0, 0.2, None, None, 0.2, 0.1],
               "jetzt": {"tag": "2023-01-03", "prozent": 10, "hoch_tag": "2020-01-01"}, "tiefster": {"tag": "2020-01-02", "prozent": 20, "hoch_tag": "2020-01-01", "aufgeholt_am": None}}
    s.page.route("**/api/rueckgang*", lambda r: r.fulfill(json=antwort))
    p = s.oeffne("#/charts")
    assert p.locator("#cRueckgang .diagramm path.ln-s2").get_attribute("d").count("M") == 2
    p.locator("#cRueckgang details summary").click()
    expect(p.locator("#cRueckgang details tbody th")).to_have_text(["2023", "2020"])
    antwort = {**kopf, "tage": ["2023-01-02", "2023-01-03"], "werte": [None, None], "jetzt": None, "tiefster": None}
    p = s.oeffne("#/charts")
    expect(p.locator("#chKeiner")).to_be_visible()
    expect(p.locator("#cRueckgang table")).to_have_count(0)
    s.sauber()


def test_rueckgang_laedt_und_noch_einmal(seite):
    s = seite()
    offen = []
    s.page.route("**/api/rueckgang*", lambda r: offen.append(r))
    p = s.page
    p.goto(s.basis + "/#/charts")
    unterwegs(p, offen)
    expect(p.locator("#cRueckgang")).to_contain_text("Lädt")
    expect(p.locator("#chAnteil > .name").first).to_be_visible()                 # die übrigen Kacheln warten nicht
    offen.pop().fulfill(status=500, json={"fehler": "kaputt"})
    fehler = p.locator("#cRueckgang .fehlerband")
    expect(fehler).to_contain_text("Der Rückgang ließ sich nicht laden.")
    fehler.get_by_role("button", name="Noch einmal").focus()
    p.keyboard.press("Enter")
    unterwegs(p, offen)
    offen.pop().continue_()
    expect(p.locator("#cRueckgang .diagramm svg")).to_be_visible()
    expect(fehler).to_have_count(0)
    s.sauber(erlaubt=("500",))


def depot_mit(seite, aendern):
    """Seite „Charts“ mit verändertem Depot."""
    s = seite()
    d = s.ersatz.echt("/api/depot")
    aendern(d)
    s.page.route("**/api/depot", lambda r: r.fulfill(json=d))
    return s, s.oeffne("#/charts")


def test_ohne_index_und_ohne_kaufpreis(seite):
    def ohne_index(d):
        d["index"], d["index_standard"] = {}, None
    s, p = depot_mit(seite, ohne_index)
    expect(p.locator("#chIndexSatz")).to_contain_text("Kein Vergleichsindex eingerichtet")
    expect(p.locator("#cGegenIndex .diagramm svg")).to_be_visible()
    assert "Index" not in p.locator("#chRechnung thead").inner_text()
    expect(p.locator("#chBalken .wer")).to_have_count(0)
    links = p.locator("#chBalken .spur").evaluate_all("l => l.map(s => s.querySelector('i').getBoundingClientRect().left - s.getBoundingClientRect().left)")
    assert min(links) >= -1, links                                                     # ein Verlust ragt nicht in die Jahre hinein
    s.sauber()

    def ohne_preis(d):
        for t in d["tranchen"]:
            t["einstand"], t["einstand_offen"] = None, True
    s, p = depot_mit(seite, ohne_preis)
    expect(p.locator("#cGegenIndex")).to_contain_text("wenn der Kaufpreis eingetragen ist")
    expect(p.locator("#chRechnung thead")).to_contain_text("Ohne Kaufpreis")
    expect(p.locator("#chBalken")).to_have_count(0)
    expect(p.locator("#chAnteil > .name").first).to_be_visible()


def test_ohne_kaufpreis_steht_einmal_mit_weg(seite):
    """Gelb heißt „tu etwas“: ein Satz mit Weg über der Tabelle; die Werte in der Spalte stehen ruhig da. Neu investiertes Geld ist weder Gewinn noch Verlust."""
    s = seite()
    p = s.oeffne("#/charts")
    expect(p.locator("#seite mark")).to_have_count(1)
    satz = p.locator("#chOhnePreis")
    expect(satz).to_contain_text("Kaufpreis fehlt")
    assert p.locator("#chRechnung tbody tr td:last-child").count() == p.locator("#chRechnung tbody tr").count() > 5
    assert p.locator("#chRechnung tbody tr td:last-child a").count() == 0
    spalte = p.locator("#chRechnung thead th").all_inner_texts().index("Neu investiert")
    klassen = p.locator(f"#chRechnung tbody tr > :nth-child({spalte + 1}) .eur").evaluate_all("l => l.map(e => e.className)")
    assert set(klassen) == {"eur num"}
    satz.get_by_role("link", name="Kaufpreis eintragen").click()
    expect(p.locator("#kaufAuszug")).to_be_visible()
    s.sauber()


def test_ein_depot_das_es_nicht_mehr_gibt(seite):
    s = seite()
    p = s.oeffne("#/charts?f=depot:eigen,weg")
    expect(p.locator("#cRueckgang .diagramm svg")).to_be_visible()                     # der Server lehnte „weg“ ab
    s.sauber()


def test_kaeufe_ohne_indexkurs_nennt_ein_satz(seite):
    def spaet(d):
        for name, reihe in d["index"].items():
            d["index"][name] = [None if i < len(reihe) // 2 else v for i, v in enumerate(reihe)]
    s, p = depot_mit(seite, spaet)
    expect(p.locator("#chIndexFehlt")).to_contain_text("ohne Indexkurse")
    expect(p.locator(".ch-fehlt")).to_have_text(re.compile(r"^Ohne Indexbalken: 2016 bis 20\d\d\. Zu einigen Käufen fehlt der Indexkurs\.$"))   # ein Satz, nicht einer je Jahr
    s.sauber()


@pytest.mark.parametrize("schema", ["light", "dark"])
def test_verborgen_und_tastatur(seite, schema):
    s = seite(1440, schema)
    p = s.oeffne("#/charts")
    bild = p.locator("#cGegenIndex .diagramm")
    bild.focus()
    p.keyboard.press("End")
    tt = p.locator("#ttip")
    expect(tt).to_contain_text("Dein Gewinn")
    expect(tt).to_contain_text(re.compile(r"\d €"))
    p.keyboard.press("Escape")
    p.locator("#verbergenBtn").click()
    s.ruhig()
    for d in p.locator("#chartsInhalt details summary").all():
        d.click()
    p.locator("#cGegenIndex .diagramm").focus()
    p.keyboard.press("Home")
    texte = [p.locator("#chartsInhalt").inner_text(), tt.inner_text(),
             p.evaluate("() => [...document.querySelectorAll('#chartsInhalt [aria-label], #chartsInhalt .erkl-text')].map(e => e.getAttribute('aria-label') || e.textContent).join(' ')")]
    for t in texte:
        assert not re.search(r"\d\s*(Tsd\.\s*|Mio\.\s*)?€", t), t
    assert "•••••" in texte[0] and "%" in texte[0]
    for box in ("#cJahre", "#cRueckgang", "#cAnteil"):
        expect(p.locator(box)).to_contain_text("%")
    p.locator("#cRueckgang .diagramm").focus()
    p.keyboard.press("ArrowLeft")
    expect(tt).to_contain_text("Rückgang")
    s.sauber()


@pytest.mark.parametrize("schema", ["light", "dark"])
@pytest.mark.parametrize("breite", [1440, 1181])
def test_bilder(seite, breite, schema):
    s = seite(breite, schema)
    p = s.oeffne("#/charts")
    expect(p.locator("#cRueckgang .diagramm svg")).to_be_visible()
    s.foto("chf")
    s.sauber()


def verkauft(d, kauf="2020-03-02", verkauf="2022-05-16", einstand=1000, erloes=2000):
    """Ein einziger Kauf, ganz verkauft; der Index bringt demselben Geld ein Fünftel."""
    t = next(t for t in d["tranchen"] if t["einstand"] and not t.get("uebertrag"))
    d["tranchen"] = [{**t, "datum": kauf, "stueck": 10, "rest": 0, "einstand": einstand, "gebuehren": 0, "steuern": 0, "ertraege": [],
                      "abgaenge": [{"buchung_id": 910_001, "datum": verkauf, "art": "verkauf", "stueck": 10, "brutto": erloes, "netto": erloes, "gebuehren": 0, "steuern": 0}]}]
    d["index"] = {n: [100 if tag < verkauf else 120 for tag in d["tage"]] for n in d["index"]}


def test_ganz_verkauft_vergleicht_mit_dem_index(seite):
    s, p = depot_mit(seite, verkauft)
    expect(p.locator("#chIndexSatz")).to_contain_text("800 € mehr")
    p.locator("#cGegenIndex details summary").click()
    zeilen = p.locator("#cGegenIndex details tbody tr")
    expect(zeilen).to_have_count(3)                                                    # 2020 bis 2022, danach ist nichts mehr da
    expect(zeilen.first.locator("th")).to_have_text("16.05.2022")
    assert [t.strip() for t in zeilen.first.locator("td").all_inner_texts()] == ["+1.000,00 €", "+200,00 €", "+800,00 €"]
    expect(s.oeffne("#/uebersicht").locator("#n-index")).to_contain_text("800 € mehr")
    s.sauber()


def test_jahre_vor_dem_ersten_kauf_zeigen_keinen_unterschied(seite):
    def spaet(d):
        t = next(t for t in d["tranchen"] if t["einstand"] and not t.get("uebertrag") and not t["abgaenge"])
        d["tranchen"] = [{**t, "datum": f"{int(d['stand'][:4]) - 2}-02-03", "ertraege": []}]
    s, p = depot_mit(seite, spaet)
    p.evaluate("location.hash = '#/charts?zr=5j'")
    expect(p.locator(".zeitraum select")).to_have_value("5j")
    p.locator("#cGegenIndex details summary").click()
    zeilen = p.locator("#cGegenIndex details tbody tr")
    expect(zeilen).to_have_count(3)
    assert "–" not in " ".join(zeilen.locator("td").all_inner_texts())
    s.sauber()


def test_rueckgang_wartet_wenn_der_server_noch_rechnet(seite):
    """Schnelles Blättern: Der Server weist die Anfrage mit 429 ab, auch die Wiederholung. Die Kachel fragt weiter, statt einen Fehler zu zeigen."""
    s = seite()
    abgewiesen = []

    def antwort(r):
        if len(abgewiesen) < 4:
            abgewiesen.append(r.request.url)
            r.fulfill(status=429, headers={"Retry-After": "1"}, json={"fehler": {"code": "bremse", "text": "Lotwise rechnet gerade noch."}})
        else:
            r.continue_()
    s.page.route("**/api/rueckgang*", antwort)
    p = s.page
    p.goto(s.basis + "/#/charts")
    expect(p.locator("#cRueckgang")).to_contain_text("Lädt")
    expect(p.locator("#cRueckgang :is(.diagramm svg, .fehlerband)")).to_be_visible()
    expect(p.locator("#cRueckgang .fehlerband")).to_have_count(0)
    assert len(abgewiesen) == 4
    s.sauber(erlaubt=("429",))


def test_rueckgang_beim_wechsel_des_depots(browser, tmp_path):
    """Die späte Antwort zur alten Wahl überschreibt die neue nicht."""
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    _zweites_depot_mit_kranich(env)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis)
        try:
            offen, p = [], s.page
            p.route("**/api/rueckgang*", lambda r: offen.append(r))
            p.goto(basis + "/#/charts")
            unterwegs(p, offen)
            alt = offen.pop()
            p.locator(".seitenkopf .depotwahl").select_option("zweit")
            unterwegs(p, offen)
            neu = offen.pop()
            assert "depot=zweit" in neu.request.url and "depot=" not in alt.request.url
            leer = {"datenstand": 1, "stand": "2026-01-02", "frage_offen": False, "tage": [], "werte": [], "jetzt": None, "tiefster": None}
            neu.continue_()
            expect(p.locator("#cRueckgang .diagramm svg")).to_be_visible()
            alt.fulfill(json=leer)
            s.ruhig()
            expect(p.locator("#cRueckgang .diagramm svg")).to_be_visible()
            s.sauber()
        finally:
            s.schliessen()


@pytest.mark.parametrize("zr,von", [("1j", "2027-03-01"), ("3j", "2025-03-01"), ("5j", "2023-03-01")])
def test_am_schalttag_fragt_die_seite_nach_einem_tag_den_es_gibt(seite, zr, von):
    s = seite()
    d, anfragen = s.ersatz.echt("/api/depot"), []
    d["stand"] = "2028-02-29"
    s.page.route("**/api/depot", lambda r: r.fulfill(json=d))
    s.page.route("**/api/rueckgang*", lambda r: (anfragen.append(r.request.url), r.fulfill(json={"datenstand": 1, "stand": d["stand"], "frage_offen": False, "tage": [], "werte": [], "jetzt": None, "tiefster": None})))
    s.oeffne(f"#/charts?zr={zr}")
    assert f"von={von}" in anfragen[-1] and "bis=2028-02-29" in anfragen[-1]
    expect(s.oeffne(f"#/uebersicht?zr={zr}").locator("#seite")).to_contain_text(".".join(reversed(von.split("-"))))
    s.sauber()


def test_weg_zum_zeitraum_in_dem_alle_kaeufe_zaehlen(seite):
    s = seite()
    p = s.oeffne("#/charts")
    satz = p.locator("#chIndexFehlt")
    expect(satz).to_have_text("1 Kauf ohne Indexkurse zählt nicht im Vergleich. Zeitraum „5 Jahre“ wählen")
    satz.get_by_role("button").click()
    expect(p.locator(".zeitraum select")).to_have_value("5j")
    expect(satz).to_have_count(0)
    expect(p.locator("#cGegenIndex .diagramm")).to_be_focused()
    s.sauber()

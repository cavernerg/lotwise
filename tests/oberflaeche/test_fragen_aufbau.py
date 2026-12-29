"""Jede Frage auf „Belege“ hat denselben Aufbau (docs/gestaltung.md, Abschnitt 15): Quelle, Eintrag, Zweifel, Antworten, die ihr
Ergebnis nennen. Geprüft über alle Arten, die die Oberfläche kennt; dazu die zwei Beispiele, an denen es auffiel, und eine Sammelansicht."""
import contextlib
import datetime as dt
import json
import re
import sqlite3
import subprocess
from pathlib import Path

import pytest
from playwright.sync_api import TimeoutError, expect

import muster_server as ms
from lotwise.einlesen import datei_gemeinsam as g
from lotwise.kern import regeln
from tests import fragen_muster as F
from tests.oberflaeche.belege_muster import bestandsbericht, datei
from tests.oberflaeche.conftest import Seite, groesse
from tests.oberflaeche.sichtbar import abgeschnitten
from tests.oberflaeche.test_ablaeufe import eingabe_oeffnen, hochladen, papier_waehlen
from tests.oberflaeche.test_einstellungen_klar import DOPPELT

pytestmark = pytest.mark.frist(600)
WURZEL = Path(__file__).resolve().parents[2]
TEILE = 6
# Sammelwörter: sie sagen nicht, was danach im Depot steht
VERBOTEN = re.compile(r"^(Trotzdem (so )?(eintragen|buchen)|So (eintragen|buchen)|Übernehmen|Zuordnen|OK|Ja|Nein|Weiter|Speichern)( …)?$")


def _aus_der_oberflaeche():
    """Die Arten und ihre eigene Eingabe aus denselben Listen, aus denen die Oberfläche sie nimmt."""
    js = ("Promise.all([import('./oberflaeche/js/texte.js'), import('./oberflaeche/js/ansichten/fragen.js')])"
          ".then(([t, f]) => console.log(JSON.stringify([Object.keys(t.T.fragen.art), f.EIGENE])))")
    return json.loads(subprocess.run(["node", "-e", js], cwd=WURZEL, capture_output=True, text=True, encoding="utf-8", check=True).stdout)


def test_jede_art_der_oberflaeche_hat_ein_muster():
    arten, _ = _aus_der_oberflaeche()
    # wartet/…: dieselbe Frage mit anderem Titel, sie steht unter ihrer Art im Muster; luecke allein ist nur der Rückfall ohne Grund
    fehlt = [a for a in arten if a not in F.FAELLE and not (a.startswith("wartet/") and any(f.endswith("/" + a.split("/")[1]) for f in F.FAELLE)) and a != "unbekanntes_layout/luecke"]
    assert fehlt == [], "Arten ohne Muster in tests/fragen_muster.py"


@pytest.fixture
def muster(tmp_path):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    with ms.laufender_server(env) as basis:
        yield basis, ms.datenbank(env)


# Der Aufbau, wie er auf der Seite steht; aufgeklappt wird vorher
LESEN = """wurzel => { const f = document.querySelector(wurzel), sicht = n => n.checkVisibility(), text = n => n.innerText.trim();
  const zeilen = s => [...f.querySelectorAll(s + ' table.fr-angaben tr')].map(r => [text(r.querySelector('th')), text(r.querySelector('td'))]);
  return { wozu: f.querySelector('.fr-wozu') ? text(f.querySelector('.fr-wozu')) : null, quelle: text(f.querySelector('.fr-quelle h3')), quelleZeilen: zeilen('.fr-quelle'), eintrag: text(f.querySelector('.fr-eintrag h3')),
    eintragZeilen: zeilen('.fr-eintrag'), nichts: f.querySelector('.fr-nichts') ? text(f.querySelector('.fr-nichts')) : null, satz: [...f.querySelectorAll('.pfall-text')].map(text)[0],
    folge: [...f.querySelectorAll('.fr-quelle,.fr-eintrag,.pfall-text,[data-antwort],[data-vorschlag]')].map(n => n.matches('.fr-quelle') ? 1 : n.matches('.fr-eintrag') ? 2 : n.matches('.pfall-text') ? 3 : 4),
    knoepfe: [...f.querySelectorAll('[data-antwort],[data-vorschlag],.fr-antworten .knopf,.fr-leise .knopf')].filter(sicht).map(text),
    zeilenJe: [...f.querySelectorAll('.fr-weg')].map(w => [...w.querySelectorAll(':scope > p')].filter(sicht).length), haupt: [...f.querySelectorAll('.haupt')].filter(sicht).length, eigen: f.querySelectorAll('[data-eigen]').length,
    werte: [...f.querySelectorAll('[data-antwort]')].filter(sicht).map(n => [n.dataset.antwort, text(n)]), titel: f.querySelector('h2') ? text(f.querySelector('h2')) : '',
    leise: [...f.querySelectorAll('.fr-leise .knopf')].filter(sicht).filter(n => !getComputedStyle(n).textDecorationLine.includes('underline')).map(text),
    marken: [...f.querySelectorAll('.fr-angaben mark')].map(m => [m.closest('tr').dataset.feld, m.innerText, m.parentElement.innerText]) }; }"""


# Interne Namen: ein Wort mit Unterstrich, oder eine Art, wie sie in der Datenbank heißt (klein geschrieben, ohne Umlaut)
ROH = re.compile(r"\b[^\W_]+_\w+|\b(?:" + "|".join(sorted({w for f in ("herkunft",) for w in regeln.AUSWAHL[f] if len(w) > 3})) + r")\b")


# Feste Wörter (docs/gestaltung.md, Abschnitt 15): so heißt es nirgends
NIE = re.compile(r"steht nicht im Beleg|Rückgängig (?:gibt|geht)|Buchung korrigieren|Werte (?:korrigieren|berichtigen|ergänzen)|beantwortete Fragen")
MIT_WERT = {"behalten", "laut_beleg", "fassung_neu", "auszug_neu", "fassung_alt", "prozent", "je_stueck"}       # setzt oder behält einen Wert und nennt ihn


def _maengel(p, name, wurzel="#pfall", eigen=None):
    """Was am festen Aufbau fehlt; gilt für jede Frage und für jede Klärung außerhalb der Fragenliste."""
    a = p.evaluate(LESEN, wurzel)
    zweifel = a["satz"].removesuffix("Warum?").split()
    ganz = p.locator(wurzel).evaluate("n => { const k = n.cloneNode(true); k.querySelectorAll('details').forEach(d => { d.open = true; }); k.querySelectorAll('.erkl-text').forEach(x => x.remove()); return [k.innerText, ...[...n.querySelectorAll('[aria-label]')].map(x => x.ariaLabel)].join('\\n'); }")
    schmal = abgeschnitten(p, (p.viewport_size["width"],)) if p.viewport_size["width"] <= 500 else []
    koepfe = p.locator(f"{wurzel} .vorschlag > h4").all_inner_texts()
    roh, doppelt = ROH.findall(re.sub(r"\S+\.(?:pdf|csv|xlsx|json)\b", "", ganz)), p.evaluate(DOPPELT.replace("#seite", wurzel))
    return [f"{name}: {was}" for ok, was in (
        (a["quelle"] and a["quelleZeilen"] and all(n and w for n, w in a["quelleZeilen"]), f"Quelle leer: {a['quelleZeilen']}"),
        (a["eintrag"] == "In Lotwise" and bool(a["nichts"] and re.fullmatch(r"Noch nicht eingetragen|Lotwise rechnet so:", a["nichts"])) != bool(a["eintragZeilen"]), "Eintrag fehlt"),
        (all(n and w for n, w in a["eintragZeilen"]), f"Eintrag leer: {a['eintragZeilen']}"),
        # neben jedem markierten Wert steht, was mit ihm ist; „weicht ab“ immer auf beiden Seiten
        (all(m[2].strip() != m[1].strip() or m[0] == "kurs_vorher" for m in a["marken"]) and sum("weicht ab" in m[2] for m in a["marken"]) != 1, f"nur einseitig oder nur mit Farbe markiert: {a['marken']}"),
        (zweifel and len(zweifel) <= 12, f"Zweifel fehlt oder ist zu lang: {a['satz']}"),
        (a["folge"] == sorted(a["folge"]), f"Reihenfolge {a['folge']}"),
        (a["knoepfe"] and len(set(a["knoepfe"])) == len(a["knoepfe"]), f"gleiche Knöpfe: {a['knoepfe']}"),
        (not [k for k in a["knoepfe"] if VERBOTEN.match(k)], f"Sammelwort: {a['knoepfe']}"),
        (max(a["zeilenJe"], default=0) <= 1, "mehr als eine Zeile unter einer Antwort"),
        (a["haupt"] <= 1, "mehr als ein Hauptknopf"),
        (not eigen or a["eigen"], f"keine eigene Eingabe ({eigen})"),
        (not re.search(r"undefined|null|NaN|\[object", p.locator(wurzel).inner_text()), "Rohwert im Text"),
        (not NIE.search(ganz), f"anderes Wort als sonst: {NIE.findall(ganz)}"),
        (not re.search(r"\bbuchen\b", " ".join([a["titel"], a["satz"], *a["knoepfe"]])), "„buchen“ statt „eintragen“"),
        (not a["leise"], f"Nebenantwort nicht unterstrichen: {a['leise']}"),
        (all(re.search(r"\d", t) for k, t in a["werte"] if k in MIT_WERT), f"Antwort ohne ihren Wert: {a['werte']}"),
        (not roh, f"interner Name im Text: {roh}"),
        (len(set(koepfe)) == len(koepfe), f"gleiche Überschriften: {koepfe}"),
        (not doppelt, f"Überschrift wie ihr Knopf: {doppelt}"),
        (not schmal, f"nicht ganz zu sehen: {schmal}"),
    ) if not ok]


@pytest.mark.parametrize("teil", range(TEILE))
def test_jede_frage_hat_den_vollen_aufbau(browser, muster, teil):
    _, eigene = _aus_der_oberflaeche()
    s, maengel = Seite(browser, muster[0]), []
    try:
        for name, pid in F.je_fall(muster[1], list(F.FAELLE)[teil::TEILE]):
            p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
            p.locator("#pfall #einzelheiten").wait_for(state="attached")
            s.ruhig()
            wartet = p.locator("#trotzdem-jetzt").count()                               # was von selbst weitergeht, verlangt nichts
            if wartet:
                assert p.locator("#pfall :is([data-antwort],[data-vorschlag]):visible").count() == 0, name
            groesse(p, 390, 844)                          # am Handy liegt die erste Antwort höchstens zwei Bildschirme tief
            if wartet:
                s.aufklappen("#trotzdem-jetzt")          # mit der neuen Breite zeichnet die Seite neu, und der Kasten ist wieder zu
            tief = p.locator("#pfall :is([data-antwort],[data-vorschlag],.fr-leise .knopf):visible").first.evaluate("n => n.getBoundingClientRect().top + scrollY")
            if tief > 2 * 844:
                maengel.append(f"{name}: erste Antwort am Handy erst bei {tief:.0f} px")
            groesse(p, 1440, 900)
            if wartet:
                s.aufklappen("#trotzdem-jetzt")
            if p.locator("#pfall .andere-angaben").count():
                s.aufklappen("#pfall .andere-angaben")
            for wahl in p.locator("#pfall input[name=was-war-es]").all()[:1]:
                wahl.check()                                    # gleichwertige Antworten: erst die Art, dann ihr Formular
            maengel += _maengel(p, name, eigen=eigene.get(name, eigene.get(name.split("/")[0])))
            in_liste, offen = p.locator(".pliste a[aria-current=true]").inner_text(), [p.locator("#pfall h2").inner_text(), p.locator("#pfall .fr-wozu").inner_text()]
            if any(" ".join(t.split()) not in " ".join(in_liste.split()) for t in offen):
                maengel.append(f"{name}: Liste „{in_liste}“ und Frage {offen} sagen Verschiedenes")
            if not p.locator("#pfall .fr-wozu").count() or p.locator("#pfall .fr-leise .knopf, #pfall [data-antwort]:visible, #pfall [data-vorschlag]:visible").count() < 2:
                maengel.append(f"{name}: keine Zeile, worum es geht, oder nur eine Antwort")
            lang = [t for t in p.locator("#pfall .vorschlaege p, #wasTun, #wartetAuf").evaluate_all("""l => l.filter(n => n.checkVisibility()).map(n => n.innerText.replace(/Mehr dazu$/, '').trim())
                .flatMap(t => t.split(/[.!?](?=\\s|$)/)).filter(t => t.trim().split(/\\s+/).length > 12)""")]
            if lang:
                maengel.append(f"{name}: sichtbarer Satz zu lang: {lang}")
            s.ruhig()
            p.goto("about:blank")            # die Frage verschwindet gleich wieder aus dem Bestand: nichts lädt sie mehr nach
        s.sauber()
    finally:
        s.schliessen()
    assert maengel == [], "\n".join(maengel)


@pytest.fixture
def frage(muster):
    offen = []

    def lege(name):
        fall = F.je_fall(muster[1], [name])
        offen.append(fall)
        return next(fall)[1]
    yield lege
    for fall in offen:
        fall.close()


KNOPF_ART = {"Kauf": "Kauf", "Verkauf": "Verkauf", "Dividende": "Dividende, Zinsen"}
GROESSEN = pytest.mark.parametrize("breite, schema", [(1440, "light"), (1440, "dark"), (390, "light"), (390, "dark")])
ZEILE = "#pfall {} tr[data-feld={}] td"


@GROESSEN
def test_tag_selbst_waehlen_und_zurueck(browser, muster, frage, breite, schema):
    pid = frage("kapitalmassnahme/tag_pruefen")
    s = Seite(browser, muster[0], breite, schema)
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        fall = p.locator("#pfall")
        expect(fall.locator("#h-frage")).to_have_text("Stimmt der Tag?")
        expect(fall.locator(".fr-wozu")).to_have_text("Nordlicht Energie AG, Wahldividende, 4 Stück, 21.09.2023")
        expect(p.locator(ZEILE.format(".fr-quelle", "anschaffung"))).to_have_text("12.09.2023 weicht ab")
        expect(p.locator(ZEILE.format(".fr-eintrag", "datum"))).to_have_text("21.09.2023 weicht ab")
        expect(fall.locator(".fr-antworten .knopf")).to_have_text(["12.09.2023 nehmen", "21.09.2023 behalten", "Anderen Tag wählen …"])
        s.foto("frage-tag")
        # nur mit der Tastatur: aufdecken, falscher Tag, richtiger Tag
        eigener = fall.locator("[data-antwort=anderer_tag]")
        eigener.focus()
        p.keyboard.press("Enter")
        feld = fall.locator("input[name=datum]")
        expect(feld).to_be_focused()
        expect(eigener).to_have_text("Diesen Tag nehmen")
        eigener.press("Enter")                                                                       # leer
        expect(fall.locator("#ff-datum")).to_be_visible()
        feld.fill("1999-01-04")
        feld.press("Enter")
        expect(fall.locator("#ff-datum")).to_contain_text("vor dem ersten Kauf am")
        expect(feld).to_be_focused()
        assert feld.input_value() == "1999-01-04"
        s.foto("frage-tag-fehler")
        feld.fill((dt.date.today() + dt.timedelta(1)).isoformat())
        feld.press("Enter")
        expect(fall.locator("#ff-datum")).to_contain_text("liegt in der Zukunft")
        feld.fill("2023-09-15")
        if breite == 390:
            assert min(b.bounding_box()["height"] for b in fall.locator(".fr-weg .knopf, input[name=datum]").all()) >= 44
        feld.press("Enter")
        toast = p.locator("#toast")
        expect(toast).to_contain_text("Tag geändert")
        s.ruhig()
        bid = next(b["id"] for b in s.ersatz.echt("/api/buchungen?isin=ZZ00NORD0002&art=wahldividende")["buchungen"] if b["datum"] == "2023-09-15")
        toast.get_by_role("button", name="Rückgängig").click()
        expect(p.locator("#h-frage")).to_have_text("Stimmt der Tag?")
        expect(p.locator(ZEILE.format(".fr-eintrag", "datum"))).to_have_text("21.09.2023 weicht ab")
        assert s.ersatz.echt(f"/api/buchungen/{bid}")["buchung"]["datum"] == "2023-09-21"
        s.sauber(erlaubt=("422",))
    finally:
        s.schliessen()


@GROESSEN
def test_anrecht_nennt_name_und_kennnummer(browser, muster, frage, breite, schema):
    pid = frage("kapitalmassnahme/anrecht_pruefen")
    s = Seite(browser, muster[0], breite, schema)
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        fall = p.locator("#pfall")
        expect(fall.locator("#h-frage")).to_have_text("Gehört dieses Anrecht zu Nordlicht Energie AG?")
        expect(fall.locator(".fr-quelle h3")).to_have_text("Auf dem Kontoauszug")
        expect(p.locator(ZEILE.format(".fr-quelle", "anrecht"))).to_contain_text("NORDLICHT WASSERSTOFF SE ANRECHTE")
        expect(p.locator(ZEILE.format(".fr-quelle", "kennung"))).to_have_text("ZZNWAR")
        expect(p.locator(ZEILE.format(".fr-eintrag", "name"))).to_contain_text("Nordlicht Energie AG")
        expect(fall.locator(".fr-quelle a")).to_have_text("Beleg ansehen")
        warum = fall.locator(".pfall-text .wort", has_text="Warum?")
        warum.focus()
        expect(p.locator("#erkl-blase")).to_contain_text("Papier auf Zeit")
        p.keyboard.press("Escape")
        # mit verborgenen Beträgen bleibt die Frage verständlich: Name, Tag und Art stehen da, Betrag und Stückzahl nicht
        p.locator("#verbergenBtn:visible, #verbergenBtn2:visible").click()
        expect(p.locator("#pfall tr[data-feld=betrag] td").first).not_to_contain_text("12,80")
        text = fall.inner_text()
        assert "12,80" not in text and not re.search(r"\b40\b", text), text
        for bleibt in ("NORDLICHT WASSERSTOFF SE ANRECHTE", "ZZNWAR", "12.03.2026", "Dividende", "Gehört zu Nordlicht Energie AG"):
            assert bleibt in text, bleibt
        s.foto("frage-anrecht-verborgen")
        p.locator("#verbergenBtn:visible, #verbergenBtn2:visible").click()
        # anderes Papier wählen, mit Rückweg
        fall.locator("[data-antwort=anderes_papier]").click()
        feld = fall.locator("input[name=isin]")
        expect(feld).to_be_focused()
        feld.fill("Alpenglas")
        p.locator("[role=option]", has_text="Alpenglas Holding").first.click()
        fall.get_by_role("button", name="Diesem Papier zuordnen").click()
        expect(p.locator("#toast")).to_be_visible()
        s.ruhig()
        p.locator("#toast").get_by_role("button", name="Rückgängig").click()
        expect(p.locator("#h-frage")).to_have_text("Gehört dieses Anrecht zu Nordlicht Energie AG?")
        s.sauber()
    finally:
        s.schliessen()


@pytest.mark.parametrize("breite", [1440, 320])
def test_zuordnen_ist_eine_auswahl_mit_allem_was_die_buchungen_unterscheidet(browser, muster, frage, breite):
    """Jede ähnliche Buchung steht einzeln unter „In Lotwise“, mit Depot und Beleg oder Zeit der Eingabe; darunter eine Auswahl, die passendste
    zuerst. Erst kommt die Frage, ob es eine davon ist, dann das Eintragen; der Knopf nennt die gewählte."""
    with contextlib.closing(sqlite3.connect(muster[1])) as con, con:
        b = F.Bau(con)
        nah = b.buchung("kauf", "2026-03-10", F.KRAN, stueck_e6=10**7, netto_ct=13450)
        b.buchung("kauf", "2026-03-10", F.KRAN, b.beleg("Kauf Kranich Haelfte.pdf", F.KAUF), stueck_e6=5 * 10**6, netto_ct=6200)
    pid = frage("beleg_fehlt/kauf")
    s = Seite(browser, muster[0], breite)
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        fall, wahl = p.locator("#pfall"), p.locator("#pfall .fr-zuordnen")
        expect(wahl.locator("legend")).to_have_text("Ist es eine dieser Buchungen?")
        zeilen = wahl.locator("label")
        n = zeilen.count()
        assert n >= 2
        expect(zeilen.first).to_contain_text("Kauf vom 10.03.2026")
        expect(zeilen.first).to_contain_text("10 Stück")
        expect(zeilen.first).to_contain_text(re.compile(r"134,50\s€"))
        expect(zeilen.first).to_contain_text("ohne Beleg, erfasst am")
        expect(fall.locator(".fr-nichts")).to_have_count(0)
        tafeln = fall.locator(".fr-eintrag table")
        expect(tafeln).to_have_count(min(n, 3))
        expect(tafeln.first.locator("tr[data-feld=betrag] td")).to_have_text(re.compile(r"^134,50\s€ weicht ab$"))
        expect(tafeln.first.locator("tr[data-feld=erfasst] td")).to_have_text(re.compile(r"\d\d:\d\d$"))
        expect(tafeln.first.locator("tr[data-feld=depot] td")).to_have_text("Eigenes Depot")
        expect(fall.locator(".fr-eintrag tr[data-feld=beleg] td", has_text="Kauf Kranich Haelfte.pdf")).to_have_count(1)
        expect(fall.locator(".fr-quelle tr[data-feld=betrag] td")).to_have_text(re.compile(r"^134,90\s€ weicht ab$"))
        assert len(set(tafeln.all_inner_texts())) == min(n, 3) and len(set(zeilen.all_inner_texts())) == n
        expect(wahl.locator("input:checked")).to_have_count(0)
        flaeche = "n => getComputedStyle(n).backgroundColor"
        leer = zeilen.first.locator("input").evaluate(flaeche)                   # noch nichts gewählt: Die Punkte sind leer, nicht gefüllt
        assert leer == fall.evaluate(flaeche)
        zu = wahl.locator("[data-antwort=gehoert_zu]")
        expect(zu).to_be_disabled()
        expect(wahl).to_contain_text("Wähl zuerst eine Buchung.")
        # ja mit Beleg, dann „eine davon“, zuletzt „keine davon“
        namen = [k.replace("\xa0", " ") for k in fall.locator("[data-antwort]:visible,[data-vorschlag]:visible").all_inner_texts()]
        assert namen[:3] == ["Ja, Beleg hochladen", "Buchung zuordnen", "Keine davon: Kauf über 134,90 € eintragen"], namen
        expect(fall.locator(".knopf.haupt")).to_have_text(["Ja, Beleg hochladen"])
        s.foto("frage-zuordnen")
        zeilen.first.click()
        expect(zeilen.first.locator("input")).to_be_checked()
        assert zeilen.first.locator("input").evaluate(flaeche) != leer == zeilen.nth(1).locator("input").evaluate(flaeche)
        expect(zu).to_be_enabled()
        expect(zu).to_have_text(re.compile(r"^Dem Kauf vom 10\.03\.2026 zuordnen, 134,50\s€ bleiben$"))
        with p.expect_request(lambda r: re.search(r"/api/pruefliste/\d+$", r.url) and r.method == "POST") as a:
            zu.click()
        gesendet = json.loads(a.value.post_data)
        assert (gesendet["antwort"], gesendet["werte"]) == ("gehoert_zu", {"buchung_id": nah})
        s.sauber()
    finally:
        s.schliessen()


def test_kleine_formulare_am_handy_und_am_rechner(browser, muster, frage):
    """Storno: je Zeile ein Satz, und warum die Knöpfe gesperrt sind, steht unter ihnen. Die Depotauswahl ist am Handy so breit wie
    der Inhalt des Bands darunter, und das Dreieck eines Aufklappers steht neben seinem Text."""
    storno, depot, zeilen = (frage(f"eingang_ohne_beleg/{x}") for x in ("teilstorno", "ohne_depot", "ohne_papier"))
    s = Seite(browser, muster[0], 320)
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={storno}")
        expect(p.locator("#pfall .fr-wahl label").first).to_contain_text(re.compile(r"Nordlicht Energie AG, gleicher Betrag"))
        assert all(re.match(r"[A-ZÄÖÜ\d]", x) for x in p.locator("#pfall summary").all_inner_texts()), p.locator("#pfall summary").all_inner_texts()
        weitere = p.locator("#pfall .fr-wahl details")                              # Buchungen, die in Betrag und Stück nicht passen
        if weitere.count():
            weitere.locator("summary").click()
            expect(weitere.locator("label").first).to_be_visible()
        knopf = p.locator("#pfall [data-antwort=gehoert_zu]")
        expect(knopf).to_be_disabled()
        expect(knopf).to_have_accessible_description("Wähl zuerst eine Buchung.")
        assert knopf.evaluate("n => document.getElementById(n.getAttribute('aria-describedby')).getBoundingClientRect().top >= n.getBoundingClientRect().bottom")
        p = s.oeffne(f"#/belege?t=pruefen&p={depot}")
        breite = "n => { const s = getComputedStyle(n); return Math.round(n.getBoundingClientRect().width - (n.matches('select') ? 0 : parseFloat(s.paddingLeft) + parseFloat(s.paddingRight))); }"   # das Band geht bis an den Rand der Kachel
        assert p.locator(".vorschlaege select[name=depot]").evaluate(breite) == p.locator(".vorschlaege .vorschlag").first.evaluate(breite)
        p = s.oeffne(f"#/belege?t=pruefen&p={zeilen}")
        expect(p.locator(".ohne-papier-zeilen > summary")).to_be_visible()
        assert p.locator(".ohne-papier-zeilen").evaluate("n => n.classList.contains('auf')")
        s.sauber()
    finally:
        s.schliessen()


@pytest.mark.parametrize("art, nein", [("kauf", "Nein, Kauf über 134,90 € laut Konto eintragen"), ("verkauf", "Nein, Verkauf über 260,10 € laut Konto eintragen"),
                                       ("dividende", "Nein, Dividende über 36,99 € laut Konto eintragen")])
def test_hast_du_den_beleg_wird_mit_ja_oder_nein_beantwortet(browser, muster, frage, art, nein):
    pid = frage(f"beleg_fehlt/{art}")
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        p.locator("#pfall #einzelheiten").wait_for(state="attached")
        namen = [k.replace("\xa0", " ") for k in p.locator("#pfall [data-antwort]:visible,#pfall [data-vorschlag]:visible").all_inner_texts()]
        assert namen[:2] == ["Ja, Beleg hochladen", nein], namen
        s.sauber()
    finally:
        s.schliessen()


@GROESSEN
def test_sammelansicht_unterscheidet_jeden_eintrag(browser, muster, breite, schema):
    ids = F.viele_anrechte(muster[1])
    s = Seite(browser, muster[0], breite, schema)
    try:
        p = s.oeffne("#/belege?t=pruefen&p=g-kapitalmassnahme.anrecht_pruefen")
        zeilen = p.locator("#pfall .pliste a")
        expect(zeilen).to_have_count(len(ids))
        s.ruhig()
        unter = zeilen.locator(".t2").all_inner_texts()
        assert len(set(unter)) == len(ids)
        for name in ids:
            assert any(u.startswith(name) and re.search(r"Dividende, \d+ Stück, \d\d\.03\.2026$", u) for u in unter), (name, unter)
        s.foto("frage-sammel")
        zeilen.nth(3).focus()
        p.keyboard.press("Enter")
        expect(p.locator("#pfall .fr-quelle h3")).to_have_text("Auf dem Kontoauszug")
        expect(p.locator(ZEILE.format(".fr-quelle", "anrecht"))).to_contain_text(unter[3].split(",")[0])
        expect(p.locator("#pfall .fr-eintrag h3")).to_have_text("In Lotwise")
        expect(p.locator("#pfall .fr-zurueck a")).to_be_visible()
        # verborgen: die Einträge bleiben am Namen und am Tag unterscheidbar
        p.locator("#pfall .fr-zurueck a").click()
        p.locator("#verbergenBtn:visible, #verbergenBtn2:visible").click()
        expect(zeilen).to_have_count(len(ids))
        s.ruhig()
        verborgen = zeilen.locator(".t2").all_inner_texts()
        assert len(set(verborgen)) == len(ids) and not any(re.search(r"\d Stück", u) for u in verborgen), verborgen
        s.sauber()
    finally:
        s.schliessen()


def test_sammelansicht_nennt_keine_frage_die_nicht_fuer_alle_gilt(browser, muster):
    F.viele_anrechte(muster[1], papiere=(F.NORD, F.KRAN))
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne("#/belege?t=pruefen&p=g-kapitalmassnahme.anrecht_pruefen")
        expect(p.locator("#pfall .pfall-text")).to_have_text("12 Fragen der gleichen Art, jede zu einem anderen Vorgang.")
        expect(p.locator("#pfall .pliste .t1", has_text="Kranich Logistik AG")).to_have_count(6)
        s.sauber()
    finally:
        s.schliessen()


def test_eigene_werte_zu_einem_neu_gelesenen_beleg(browser, muster, frage):
    """Die Buchung gibt es schon: Art und Depot stehen fest und gehen nicht mit, geändert wird nur der Wert."""
    pid = frage("rechenprobe/neu_gelesen")
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        p.locator("#pfall").get_by_role("button", name="Werte selbst eintragen …").click()
        maske = p.locator("#formular")
        expect(maske.locator("select[name=art]")).to_be_disabled()
        expect(maske.locator("select[name=art]")).to_have_value("kauf")
        expect(maske.locator("select[name=depot]")).to_have_count(0)
        maske.locator("input[name=netto]").fill("135,10")
        with p.expect_request(lambda r: re.search(r"/api/pruefliste/\d+$", r.url) and r.method == "POST") as a:
            maske.locator("#speichern").click()
        buchung = json.loads(a.value.post_data)["werte"]["buchung"]
        assert "art" not in buchung and "depot" not in buchung and buchung["netto"] == 135.1
        expect(p.locator("#toast")).to_contain_text("Erledigt")
        s.sauber()
    finally:
        s.schliessen()


# ───── Klärungen außerhalb der Fragenliste: derselbe Aufbau ─────
@GROESSEN
def test_vergleich_mit_der_bank_klaert_an_ort_und_stelle(browser, muster, breite, schema):
    """Unter der Tabelle steht die Frage zur gewählten Abweichung; nach der Antwort die nächste, zuletzt keine mehr."""
    s = Seite(browser, muster[0], breite, schema)
    try:
        hochladen(s, datei("Kundenreporting 30.09.2026.pdf", bestandsbericht(s.ersatz.echt("/api/depot"), mehr={"ZZ00LIND0009": 40, "ZZ00MOEN0006": 5})))
        p = s.oeffne("#/belege?t=bank")
        p.locator("#pfall #einzelheiten").wait_for(state="attached")
        s.ruhig()
        assert _maengel(p, "bank") == []
        klaeren = p.locator(".t-abgl a", has_text="Klären")
        expect(klaeren).to_have_count(2)
        expect(p.locator(".t-abgl a[aria-current=true]")).to_have_count(1)
        s.foto("bank")
        gewaehlt = p.locator("#pfall .fr-wozu").inner_text()
        p.locator(".t-abgl a:not([aria-current])", has_text="Klären").click()
        expect(p.locator("#pfall .fr-wozu")).not_to_have_text(gewaehlt)
        expect(p).to_have_url(re.compile("t=bank"))
        s.ruhig()
        assert _maengel(p, "bank, zweite") == []
        for rest in (1, 0):
            p.locator("#pfall #einzelheiten").wait_for(state="attached")
            s.ruhig()
            if p.locator("#pfall .andere-angaben").count():
                s.aufklappen("#pfall .andere-angaben")
            p.locator("#pfall").locator("[data-antwort=quittieren], [data-antwort=ignorieren]").first.click()
            expect(p.locator("#formular button", has_text="Abbrechen")).to_be_focused()
            p.locator("#formular button.haupt").click()
            expect(klaeren).to_have_count(rest)
            s.ruhig()
        expect(p).to_have_url(re.compile("t=bank"))
        expect(p.locator("#pfall")).to_have_count(0)
        expect(p.locator("#h-abg")).to_be_focused()
        s.sauber()
    finally:
        s.schliessen()


@pytest.mark.parametrize("art, breite", [("Kauf", 1440), ("Verkauf", 1440), ("Dividende", 1440), ("Kauf", 390)])
def test_steht_schon_da_im_selben_aufbau(browser, muster, art, breite):
    """Eintragen von Hand, was es schon gibt: links die Eingabe, rechts die Buchung, zwei Antworten mit Ergebnis; Fokus auf „zurück“."""
    s = Seite(browser, muster[0], breite)
    try:
        pfad = f"/api/buchungen?isin=ZZ00KRAN0005&art={art.lower()}"
        vorher = s.ersatz.echt(pfad)["buchungen"]
        da = vorher[-1]
        p = s.oeffne("#/kaeufe?g=kauf")
        eingabe_oeffnen(p, KNOPF_ART[art])
        papier_waehlen(p, "Kranich", "Kranich")
        p.fill("#einForm input[name=datum]", da["datum"])
        if art != "Dividende":
            p.fill("#einForm input[name=stueck]", f"{da['stueck']:g}".replace(".", ","))
            p.fill("#einForm input[name=kurs]", f"{abs(da['netto']) / da['stueck']:.2f}".replace(".", ","))
        else:
            p.fill("#einForm input[name=brutto]", f"{abs(da['netto']):.2f}".replace(".", ","))
        p.click("#speichern")
        p.locator("#warnBox [data-antwort]").first.wait_for()
        assert _maengel(p, art, "#warnBox .fr-klaerung") == []
        expect(p.locator("#warnBox .fr-quelle h3")).to_have_text("Was du gerade eingibst")
        expect(p.locator("#warnBox .fr-titel")).to_contain_text(f"weitere{'' if art == 'Dividende' else 'r'} {art}")
        zurueck = p.locator("#warnBox [data-antwort=zurueck]")
        expect(zurueck).to_be_focused()
        # Tag, Stück und Betrag passen bis auf Cent: Lotwise empfiehlt, nichts einzutragen
        assert p.locator("#warnBox .knopf.haupt").evaluate_all("l => l.map(k => k.dataset.antwort)") == ["zurueck"]
        expect(p.locator("#warnBox [data-antwort=weiterer]")).to_have_text(re.compile(rf"^{art} .*{da['datum'][8:]}\.{da['datum'][5:7]}\.{da['datum'][:4]} eintragen$"))
        if art == "Kauf":
            s.foto("steht-schon-da", ganz=False)
        p.keyboard.press("Enter")                                # die ungefährliche Antwort: nichts gespeichert, Eingabe noch da
        expect(p.locator("#warnBox [data-antwort]")).to_have_count(0)
        expect(p.locator("#einForm input[name=datum]")).to_have_value(da["datum"])
        assert len(s.ersatz.echt(pfad)["buchungen"]) == len(vorher)
        s.sauber()
    finally:
        s.schliessen()


BEISPIELE = {"dezimal": "75.250", "datum": "03/04/2026", "einheit": "5000 zu 98.5", "waehrung": "USD", "betrag_kurs": "152.40", "umtausch": "ZZ00NORD0002 → ZZ00KRAN0005"}


@pytest.mark.parametrize("breite", [1440, 390, 320])
def test_jede_rueckfrage_zur_importdatei(browser, muster, breite):
    """Alle Fragen, die der Server zu einer Datei stellen kann: Beispiel aus der Datei, Knöpfe mit dem Ergebnis an diesem Beispiel."""
    assert set(BEISPIELE) == set(g.FRAGEN)
    s = Seite(browser, muster[0], breite)
    try:
        p = s.oeffne("#/einstellungen/daten")

        def dazu(route):
            r = route.fetch()
            zeile = {"nr": 2, "name": "Hafen Kapital Fonds", "datum": "2026-07-01", "stueck": 2, "kurs": 75.25}
            anleihe = {"nr": 3, "name": "Kranich Anleihe", "datum": "2026-07-01", "stueck": 5000, "kurs": 98.5}
            fonds = {"nr": 5, "name": "Hafen Kapital Fonds", "datum": "2026-07-03", "stueck": 1, "kurs": 20.1}
            betraege = [{"nr": 2, "betrag": "152.40", "errechnet": "150.50"}, {"nr": 5, "betrag": "20.00", "errechnet": "20.10"}]
            route.fulfill(response=r, json={**r.json(), "fragen": [g.frage(k, b, betraege if k == "betrag_kurs" else (), {"nr": 2} if k in ("dezimal", "datum") else anleihe if k == "einheit" else zeile, (zeile, fonds) if k == "betrag_kurs" else ()) for k, b in BEISPIELE.items()]})
        p.route("**/api/import?vorschau=1", dazu)
        csv = ("Datum;Art;ISIN;Papiername;Stück;Kurs;Betrag;Notiz\n2026-07-01;kauf;ZZ00HAFN0011;Hafen Kapital Fonds;2;75,25;150,5;Import\n2026-07-01;kauf;ZZ00KRAN0005;Kranich;10;98,5;985;Import\n"
               "2026-07-02;kauf;ZZ00HAFN0011;Hafen Kapital Fonds;3;75;225;Import\n2026-07-03;kauf;ZZ00HAFN0011;Hafen Kapital Fonds;1;20,1;20,1;Import\n").encode()
        p.set_input_files("#importDatei", files=[datei("fragen.csv", csv, "text/csv")])
        p.locator("#importVorschau [data-frage=umtausch]").wait_for()
        assert [m for k in BEISPIELE for m in _maengel(p, k, f"#importVorschau [data-frage={k}]")] == []
        namen = [" ".join(n.split()) for n in p.locator("#importVorschau .fr-klaerung [data-antwort]").all_inner_texts()]
        assert len(namen) == len(set(namen)) == 13, namen
        for n in ("75.250 als 75.250,00 lesen", "75.250 als 75,25 lesen", "Als 03.04.2026 lesen (Tag vorn)", "Als 04.03.2026 lesen (Monat vorn)", "Unter Nordlicht Energie AG (ZZ00NORD0002) eintragen (damaliges Papier)", "98,50 als Prozent lesen", "98,50 als Preis je Stück lesen", "75,25 USD je Stück", "Beträge der Datei nehmen: 152,40 € und 20,00 €", "Errechnete nehmen: 150,50 € und 20,10 €", "Eigene Beträge eintragen …"):
            assert n in namen, (n, namen)
        zeilen = p.locator("#importVorschau [data-frage=betrag_kurs] tr[data-feld=papier]").all_inner_texts()          # jede Zeile, auf die der Knopf wirkt
        assert [z.split()[1].strip(",") for z in zeilen] == ["2", "5"] and "20,10" in zeilen[1], zeilen
        assert "Zeile 5, Hafen Kapital Fonds, 03.07.2026" in zeilen[1] and "Eigene Beträge eintragen …" in namen, (zeilen, namen)
        # Nichts vorweggenommen: Wo erst die Antwort den Wert bestimmt, steht „offen“, in jeder betroffenen Zeile und nur dort
        betraege = {z.locator(".imp-nr").inner_text().split()[-1]: " ".join(z.locator(".imp-betrag").inner_text().split()) for z in p.locator("#importVorschau table.imp tbody tr:not(.vorschau-z)").all()}
        assert betraege == {"2": "offen", "3": "offen", "4": "225,00 €", "5": "offen"}, betraege
        assert not [n for n in namen if n.startswith("Gewählt:")]                  # noch ist nichts beantwortet
        p.locator("#importVorschau [data-frage=einheit] [data-antwort=prozent]").click()
        expect(p.locator("#importVorschau [data-frage=einheit] [data-antwort=prozent]")).to_have_text("Gewählt: 98,50 als Prozent lesen")
        waehrung = p.locator("#importVorschau [data-frage=waehrung] .fr-quelle")
        for feld, wert in (("name", "Hafen Kapital Fonds"), ("tag", "01.07.2026"), ("kurs_datei", "75,25")):
            expect(waehrung.locator(f"tr[data-feld={feld}] td")).to_have_text(wert)
        expect(p.locator("#erstFrage")).to_have_text(re.compile("^Beantworte zuerst die Fragen? oben"))
        expect(p.locator("#importVorschau button", has_text="einlesen")).to_be_disabled()
        s.foto("import-rueckfragen")
        s.sauber()
    finally:
        s.schliessen()


@pytest.mark.parametrize("breite", [1440, 390, 320])
def test_zeile_der_importdatei_gegen_die_buchung(browser, muster, breite):
    """„Vielleicht schon gebucht“: Zeile und Buchung nebeneinander; die Antwort und der Haken in der Tabelle sind dieselbe Wahl."""
    s = Seite(browser, muster[0], breite)
    try:
        p = s.oeffne("#/einstellungen/daten")
        csv = "Datum;Art;ISIN;Papiername;Stück;Kurs;Gebühren;Betrag;Notiz\n2016-02-12;kauf;ZZ00WELT0001;Weltaktien ETF;40;41,2;9,9;1657,9;Import\n2016-02-10;kauf;ZZ00WELT0001;Weltaktien ETF;40;41,2;9,9;1657,9;Import\n".encode()
        p.set_input_files("#importDatei", files=[datei("doppelt.csv", csv, "text/csv")])
        p.locator("#importVorschau table").first.wait_for()
        zeile = p.locator("#importVorschau tbody tr", has_text="12.02.2016").first
        versatz = zeile.locator(".imp-art").evaluate("""z => { const r = document.createRange(); r.selectNodeContents(z.querySelector('.knopf.mini'));
            return r.getBoundingClientRect().left - z.querySelector('.sub').getBoundingClientRect().left; }""")
        assert abs(versatz) < 1, versatz                                    # „Vergleichen“ steht bündig unter dem Text
        haken, frage_ = zeile.locator("input"), p.locator("#importVorschau tr.vorschau-z:visible")
        expect(frage_).to_have_count(1)                          # der Zweifel ist offen, „schon gebucht“ erst auf Wunsch
        assert _maengel(p, "Zeile", "#importVorschau tr.vorschau-z:not([hidden]) .fr-klaerung") == []
        expect(frage_.locator("tr[data-feld=datum] mark")).to_have_text(["12.02.2016", "10.02.2016"])
        # auch wenn die Tabelle breiter ist als das Handy: die Klärung passt ganz ins Bild
        assert frage_.locator(".fr-klaerung").evaluate("k => { const s = k.closest('.tab-scroll').getBoundingClientRect(), r = k.getBoundingClientRect(); return r.left >= s.left - 1 && r.right <= s.right + 1; }")
        assert p.locator("#importVorschau .tab-scroll").evaluate("t => getComputedStyle(t).maskImage") == "none"      # nichts verblasst am Rand
        if breite > 500:                                         # und macht die Tabelle am Rechner nicht breiter als ihren Platz
            assert p.locator("#importVorschau .tab-scroll").evaluate("t => t.scrollWidth <= t.clientWidth")
        expect(haken).not_to_be_checked()
        ja = frage_.get_by_role("button", name="Kauf von 40 Stück am 12.02.2016 eintragen")
        ja.click()
        expect(haken).to_be_checked()
        expect(ja).to_have_attribute("aria-pressed", "true")
        expect(ja).to_have_text("Gewählt: Kauf von 40 Stück am 12.02.2016 eintragen")
        expect(p.locator("#importVorschau button", has_text="1 Zeile einlesen")).to_be_enabled()
        s.foto("import-zeile")
        haken.uncheck()
        expect(ja).to_have_attribute("aria-pressed", "false")
        expect(ja).to_have_text("Kauf von 40 Stück am 12.02.2016 eintragen")
        expect(frage_.locator("[data-antwort=nein]")).to_have_attribute("aria-pressed", "true")
        s.sauber()
        # verborgen: Beträge und Stückzahlen weg, auch auf den Knöpfen; Name, Art und Tag bleiben
        p.evaluate("dispatchEvent(new Event('lotwise:verbergen'))")
        expect(frage_).not_to_contain_text("1.657,90")
        expect(frage_).not_to_contain_text("40")
        for bleibt in ("Kauf", "Weltaktien ETF", "12.02.2016", "10.02.2016"):
            expect(frage_).to_contain_text(bleibt)
    finally:
        s.schliessen()


def test_weglassen_loest_enter_im_feld_nicht_aus(browser, muster, frage):
    """Fenster vor dem Weglassen: Fokus auf „Abbrechen“, Enter im Feld „Grund“ tut nichts, der Knopf nennt die Tat."""
    pid = frage("unbekanntes_layout/luecke/ungebucht")
    s, gesendet = Seite(browser, muster[0]), []
    try:
        p = s.page
        p.on("request", lambda r: gesendet.append(r.url) if r.method == "POST" and "/api/pruefliste/" in r.url else None)
        s.oeffne(f"#/belege?t=pruefen&p={pid}")
        p.locator("#pfall [data-antwort=ignorieren]").click()
        expect(p.locator("#formular button", has_text="Abbrechen")).to_be_focused()
        tat = p.locator("#formular button.haupt").inner_text()
        assert not VERBOTEN.match(tat) and tat not in ("Weglassen", "Nicht verwenden"), tat
        p.locator("#formular input[name=grund]").press("Enter")
        expect(p.locator("#formular[open]")).to_have_count(1)
        assert gesendet == []
        p.locator("#formular button", has_text="Abbrechen").click()
        expect(p.locator("#formular[open]")).to_have_count(0)
        assert gesendet == []
        s.sauber()
    finally:
        s.schliessen()


def test_beleg_mit_buchung_bietet_keine_zweite_an(browser, muster, frage):
    pid = frage("unbekanntes_layout/luecke/abweichung")
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        p.locator("#pfall #einzelheiten").wait_for(state="attached")
        expect(p.locator("#pfall .knopf.haupt")).to_have_count(0)                      # was stimmt, weiß nur der Nutzer
        expect(p.locator("#pfall .fr-antworten .knopf")).to_have_text(["10 Stück für 134,90 € laut Beleg nehmen", "9 Stück für 121,40 € behalten", "Werte selbst eintragen …"])
        expect(p.locator("#pfall [data-antwort=so_buchen], #pfall [data-antwort=werte_buchen], #pfall [data-antwort=ignorieren]")).to_have_count(0)
        s.sauber()
    finally:
        s.schliessen()


def test_alle_arten_zusammen_sind_in_der_liste_verschieden(browser, muster):
    F.in_datei(muster[1])
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne("#/belege?t=pruefen")
        p.locator(".pliste a").first.wait_for()
        s.ruhig()
        zeilen = p.locator(".pliste-box .pliste a:has(.t2)").evaluate_all("l => l.map(a => a.querySelector('.t1').textContent + ' | ' + a.querySelector('.t2').textContent)")
        assert len(zeilen) > 40 and [z for z in set(zeilen) if zeilen.count(z) > 1] == []
        s.sauber()
    finally:
        s.schliessen()


def test_formatwahl_uebersteht_ein_neuzeichnen(browser, muster):
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne("#/einstellungen/daten")
        p.locator("#exportFormat").select_option("wealthfolio.csv")
        p.evaluate("dispatchEvent(new HashChangeEvent('hashchange'))")
        s.ruhig()
        p.locator("#verbergenBtn:visible").click()
        s.ruhig()
        expect(p.locator("#exportFormat")).to_have_value("wealthfolio.csv")
        expect(p.locator("a", has_text="Datei laden")).to_have_attribute("href", "/api/export/wealthfolio.csv")
        s.sauber()
    finally:
        s.schliessen()


# --- Der Wert auf einem Knopf ist der Wert, der danach gilt ---
BETRAG = re.compile(r"(\d{1,3}(?:\.\d{3})*,\d\d)\s€")
# Knöpfe, deren Betrag nicht der einer Buchung ist: ein Kontostand, eine Summe mehrerer Zahlungen, ein Kurs, oder etwas, das danach nicht mehr zählt
ANDERS = {"doppelt_verdacht/fassung/auszug"}        # Zahlungen auf dem Bankkonto, keine Buchungen: tests/test_fragen_jede_seite_waehlbar.py prüft jede der drei Antworten


def _betraege(con):
    return ({abs(x) for (x,) in con.execute("SELECT netto_ct FROM buchung WHERE aktiv = 1 AND netto_ct IS NOT NULL")}
            | {abs(x) for (x,) in con.execute("SELECT betrag_kw FROM kontobuchung WHERE aktiv = 1")})


@pytest.mark.parametrize("teil", range(TEILE))
def test_der_betrag_auf_einem_knopf_gilt_nach_dem_klick(browser, muster, teil):
    """Jede Antwort aller Muster, die einen Betrag nennt und mit einem Klick geht: Danach steht genau dieser Betrag in einer Buchung, die
    zählt, und zwar in der, um die es ging, oder in einer neuen."""
    namen = [n for n in F.FAELLE if n.split("/")[0] not in ("kurs_unplausibel",) and "kontobuchung" not in n and n not in ANDERS][teil::TEILE]
    s, falsch, geprueft = Seite(browser, muster[0]), [], 0
    try:
        for name in namen:
            for nr in range(8):
                fall = F.je_fall(muster[1], [name])                            # bis zum Schließen steht der Fall da
                pid = next(fall)[1]
                p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
                p.locator("#pfall #einzelheiten").wait_for(state="attached")
                s.ruhig()
                kn = p.locator("#pfall :is([data-antwort],[data-vorschlag]):visible:enabled")
                texte = [" ".join(t.split()) for t in kn.all_inner_texts()]
                mit = [i for i, t in enumerate(texte) if BETRAG.search(t) and not t.endswith("…") and "Kontostand" not in t and not re.search("zurücknehmen|nicht verwenden|schließen", t)]
                if nr >= len(mit):
                    fall.close()
                    break
                soll = [int(re.sub(r"\D", "", b)) for b in BETRAG.findall(texte[mit[nr]])]
                ziel = kn.nth(mit[nr])
                try:
                    with p.expect_response(lambda r: re.search(r"/api/pruefliste/\d+$", r.url) and r.request.method == "POST") as a:
                        ziel.click()
                except TimeoutError:                                                           # öffnet erst ein Fenster oder Feld: dann endet er auf „…“
                    falsch.append(f"{name}: „{texte[mit[nr]]}“ sendet nichts")
                    fall.close()
                    continue
                if not a.value.ok:
                    falsch.append(f"{name}: „{texte[mit[nr]]}“ geht nicht: {a.value.text()[:200]}")
                    fall.close()
                    continue
                r, geprueft = a.value.json(), geprueft + 1
                with contextlib.closing(sqlite3.connect(muster[1])) as con:
                    da = _betraege(con)
                s.ruhig()
                fall.close()
                if not set(soll) <= da:
                    falsch.append(f"{name}: „{texte[mit[nr]]}“, { {k: r[k] for k in ('hinweis', 'neu', 'buchungen', 'korrekturen') if k in r} }, {r['pruefpunkt']['status']}")
        assert not falsch, "\n".join(["", *falsch])
        assert geprueft >= 2, geprueft
    finally:
        s.schliessen()


def test_endbetrag_ist_nicht_vorausgefuellt(browser, muster, frage):
    """Was Lotwise nur errechnet, steht mit seiner Herleitung unter dem leeren Feld; hervorgehoben ist der Knopf erst nach der Eingabe."""
    pid = frage("rechenprobe/fehlt")
    s = Seite(browser, muster[0])
    try:
        fall = s.oeffne(f"#/belege?t=pruefen&p={pid}").locator("#pfall")
        feld, kn = fall.locator("input[name=netto]"), fall.locator("[data-antwort=korrigieren]")
        expect(feld).to_have_value("")
        expect(fall).to_contain_text(re.compile(r"10 Stück × 12,50\s€ sind 125,00\s€, ohne Gebühren\. Den Endbetrag findest du auf dem Beleg\."))
        expect(kn).to_be_disabled()
        expect(fall.locator(".haupt")).to_have_count(0)
        feld.fill("134,90")
        expect(kn).to_be_enabled()
        expect(kn).to_have_class(re.compile("haupt"))
        expect(kn).to_have_text(re.compile(r"^Kauf über 134,90\s€ eintragen$"))
        s.sauber()
    finally:
        s.schliessen()


def test_schon_eingetragen_aendern_oder_behalten(browser, muster, frage):
    """Beleg 134,90 € vom 10.03., Buchung 130,00 € vom 09.03.: Jeder Knopf sagt, was danach gilt; „behalten“ geht mit „Rückgängig“ zurück."""
    pid = frage("doppelt_verdacht")
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        fall = p.locator("#pfall")
        expect(fall.locator(".fr-antworten").first.locator("[data-antwort]")).to_have_text([re.compile(r"^Ja, meinen Kauf auf 134,90\s€ vom 10\.03\.2026 ändern$"),
                                                                                           re.compile(r"^Ja, aber 130,00\s€ behalten$"), re.compile(r"^Nein, ein weiterer Kauf über 134,90\s€$")])
        expect(fall.locator(".haupt")).to_have_count(0)
        titel = fall.locator("h2").inner_text()
        fall.locator("[data-antwort=behalten]").click()
        p.locator("#toast").get_by_role("button", name="Rückgängig").click()
        expect(p.locator("#h-frage")).to_have_text(titel)
        s.sauber()
    finally:
        s.schliessen()


def test_eine_zeile_zwei_buchungen_je_ein_knopf(browser, muster, frage):
    pid = frage("doppelt_verdacht/kontobuchung/eine_zeile")
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        fall = p.locator("#pfall")
        je = fall.locator("[data-antwort=dieselbe]")
        expect(je).to_have_text([re.compile(r"^Beide sind diese Zahlung: einmal 500,00\s€ vom 04\.03\.2026 zählen$"), "Nur die Buchung vom 03.03.2026 ist dieselbe", "Nur die Buchung vom 05.03.2026 ist dieselbe"])
        expect(fall.locator(".fr-weg").nth(1)).to_contain_text(re.compile(r"Danach zählen zwei Zahlungen, zusammen 1\.000,00\s€\."))
        expect(fall.locator("[data-antwort=andere]")).to_have_text(re.compile(r"^Keine davon: alle drei zählen \(1\.500,00\s€\)$"))
        expect(fall.locator("[data-antwort=ausser_kraft]")).to_have_count(0)             # täte dasselbe wie „Beide sind diese Zahlung“
        expect(fall.locator(".fr-eintrag tr[data-feld=buchungstag] mark")).to_have_text(["03.03.2026", "05.03.2026"])
        s.sauber()
    finally:
        s.schliessen()


@pytest.mark.parametrize("name", ["unbekanntes_papier", "rechenprobe/waehrung"])
def test_zieldepot_mit_grund(browser, muster, frage, name):
    """Gibt es mehrere Depots, steht schon an der Frage, in welches eingetragen wird und warum."""
    pid, con = frage(name), sqlite3.connect(muster[1])
    s = Seite(browser, muster[0])
    try:
        with contextlib.closing(con), con:
            con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zielprobe', 'Zweites Depot', '[]')")
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        fall = p.locator("#pfall")
        expect(fall).to_contain_text("Vorgeschlagen, weil der Beleg die Nummer dieses Depots nennt.")
        if name == "unbekanntes_papier":
            expect(fall.locator("[data-depot]")).to_contain_text("Eingetragen wird im Depot „")
        else:
            expect(fall.locator("select[name=depot]")).to_have_value("eigen")
        s.sauber()
    finally:
        with contextlib.closing(sqlite3.connect(muster[1])) as c, c:
            c.execute("DELETE FROM depot WHERE id = 'zielprobe'")
        s.schliessen()


def test_gleiche_zeilen_teilen_sich_einen_knopf(browser, muster, frage):
    """Was sich in Tag, Betrag und Text gleicht, kann niemand unterscheiden: ein Knopf, nicht zweimal derselbe."""
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={frage('doppelt_verdacht/kontobuchung/mehrere')}")
        fall = p.locator("#pfall")
        expect(fall.locator("[data-antwort=dieselbe]")).to_have_count(2)
        eine = fall.locator("[data-antwort=dieselbe][data-gleiche='2']")
        expect(eine).to_have_text(re.compile(r"^Eine der beiden vom 04\.03\.2026 über 500,00\s€ ist dieselbe$"))
        expect(fall.locator("[data-antwort=andere]")).to_have_text(re.compile(r"^Keine davon: alle vier zählen \(2\.000,00\s€\)$"))
        titel = fall.locator("h2").inner_text()
        eine.click()
        p.locator("#toast").get_by_role("button", name="Rückgängig").click()
        expect(p.locator("#h-frage")).to_have_text(titel)
        s.sauber()
    finally:
        s.schliessen()


def test_dieselbe_zahlung_und_die_konten_bleiben_getrennt(browser, muster, frage):
    """Mit einem Klick und „Rückgängig“; beide Bankkonten gibt es danach noch."""
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={frage('doppelt_verdacht/kontobuchung/konto')}")
        konten = lambda: len(s.ersatz.echt("/api/bankkonten")["bankkonten"])                 # noqa: E731
        davor = konten()
        knopf = p.locator("#pfall").get_by_role("button", name="Dieselbe Zahlung, Konten getrennt lassen")
        expect(p.locator("#pfall .fr-weg", has=p.get_by_role("button", name="Dieselbe Zahlung, Konten getrennt lassen"))).to_contain_text("Die Zahlung zählt einmal, beim Konto des Auszugs.")
        knopf.click()
        p.locator("#toast").get_by_role("button", name="Rückgängig").wait_for()
        assert konten() == davor
        p.locator("#toast").get_by_role("button", name="Rückgängig").click()                 # dass die Frage wiederkommt: tests/test_kontobuchungen.py
        expect(p.locator("#toast")).to_contain_text("Zurückgenommen")
        s.sauber()
    finally:
        s.schliessen()


def test_zwei_fassungen_eines_kontoauszugs(browser, muster, frage):
    pid = frage("doppelt_verdacht/fassung/auszug")
    s = Seite(browser, muster[0])
    try:
        p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
        fall = p.locator("#pfall")
        expect(fall.locator(".fr-angaben tr[data-feld=saldo_neu] mark")).to_have_text([re.compile(r"4\.098,38\s€"), re.compile(r"4\.108,38\s€")])
        expect(fall.locator(".fr-antworten").first.locator("[data-antwort]")).to_have_text([re.compile(r"^−35,00\s€ laut neuer Fassung nehmen$"), re.compile(r"^−25,00\s€ behalten$"), re.compile(r"^Beide Zahlungen zählen: −25,00\s€ und −35,00\s€$")])
        expect(fall.locator(".fr-angaben tr[data-feld=andere_zeile]")).to_contain_text([re.compile(r"Andere Zeile vom 20\.03\.2026\s*−35,00\s€"), re.compile(r"Andere Zeile vom 20\.03\.2026\s*−25,00\s€")])
        expect(fall.locator(".fassung h3")).to_have_text(["Neu dazugekommen", "Schon vorhanden"])          # wie die Tabellen darüber
        titel = fall.locator("h2").inner_text()
        fall.locator("[data-antwort=auszug_neu]").click()
        p.locator("#toast").get_by_role("button", name="Rückgängig").click()
        expect(p.locator("#h-frage")).to_have_text(titel)
        s.sauber()
    finally:
        s.schliessen()

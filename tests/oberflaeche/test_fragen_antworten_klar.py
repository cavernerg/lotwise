"""Jeder Knopf einer Frage sagt, was danach gilt (docs/gestaltung.md, Abschnitt 15): mit Wert, Depot und Stückzahl. Was Lotwise nicht
weiß, ist nicht vorgewählt, und ein Knopf bleibt gesperrt, bis die Pflichtangabe da ist, mit dem Grund daneben."""
import re

import pytest
from playwright.sync_api import expect

from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_fragen_aufbau import frage, muster  # noqa: F401  (Fixtures)

pytestmark = pytest.mark.frist(600)
E = r"\s€"


@pytest.fixture
def fall(browser, muster, frage):  # noqa: F811
    s = Seite(browser, muster[0])

    def oeffne(name):
        p = s.oeffne(f"#/belege?t=pruefen&p={frage(name)}")
        p.locator("#pfall #einzelheiten").wait_for(state="attached")
        s.ruhig()
        return p.locator("#pfall")
    yield oeffne
    s.sauber()
    s.schliessen()


def _knopf(f, antwort):
    return f.locator(f"[data-antwort={antwort}]")


def _muster(text):
    return re.compile("^" + re.escape(text).replace(r"\ €", E).replace(r"\ ", " ") + "$")


# (Frage, Antwort, Aufschrift): ohne weitere Eingabe
@pytest.mark.parametrize("name,antwort,text", [
    ("kurs_unplausibel/waehrungswechsel", "waehrung_neu", "58,41 € stimmt"),
    ("kurs_unplausibel/waehrungswechsel", "waehrung_alt", "Es sind 58,41 USD"),
    ("kurs_unplausibel/quelle_pruefen", "kurs_ok", "141,0122 € (156,0905 CHF) der Kursquelle nehmen"),
    ("kurs_unplausibel/anderes_papier", "kurs_ok", "8,42 USD gehört zu Polarstern Software Inc."),
    ("kurs_unplausibel/anderes_papier", "sperren", "8,42 USD nicht verwenden"),
    ("unbekanntes_papier", "anlegen", "Papier anlegen und Kauf über 134,90 € eintragen"),
    ("doppelt_verdacht/anderes_depot", "weiterer", "Nein, Kauf über 134,90 € zusätzlich in „Eigenes Depot“ eintragen"),
    ("rechenprobe/saldo", "beleg_stimmt", "2 gelesene Buchungen trotz 34,90 € Unterschied eintragen …"),
    ("unbekanntes_layout/mehrere_belege", "einzeln", "2 Belege einzeln hochladen"),
    ("unbekanntes_layout/mehrere_belege", "ein_beleg", "Nur ein Beleg: Kauf über 134,90 € prüfen …"),
    ("unbekanntes_layout/anrecht", "ignorieren", "Beleg nicht verwenden …"),
])
def test_knopf_nennt_was_danach_gilt(fall, name, antwort, text):
    expect(_knopf(fall(name), antwort)).to_have_text(_muster(text))


def test_zweite_buchung_zuruecknehmen_sagt_dass_dann_keine_mehr_zaehlt(fall):
    f = fall("doppelt_verdacht/zweimal_gebucht/wieder")
    expect(f.locator(".haupt")).to_have_count(0)
    expect(_knopf(f, "ausser_kraft").locator("xpath=..")).to_contain_text("Dann zählt dieser Kauf gar nicht mehr, auch die 1. Buchung ist zurückgenommen.")


@pytest.mark.parametrize("name", ["kapitalmassnahme/split", "kapitalmassnahme/split/unbestaetigt"])
def test_split_nennt_die_stueckzahl_davor_und_danach(fall, name):
    f = fall(name)
    expect(f.locator("h2")).to_have_text("Gab es bei Kranich Logistik AG einen Split?")
    davor = f.locator(".fr-eintrag tr[data-feld=stueck_vorher] td").inner_text()
    n = int(re.sub(r"\D", "", davor))
    expect(f.locator("[data-vorschlag]").first).to_have_text(f"Ja, Split eintragen: aus {n} Stück werden {3 * n}")
    assert not re.search("Bestandsbericht|[Tt]eilung|geteilt|Aktiensplit", f.inner_text())


def test_krummes_verhaeltnis_ist_erklaert(fall):
    f = fall("kapitalmassnahme/unechter_split")
    expect(f.locator(".pfall-text").first).to_contain_text("Das gemeldete Verhältnis ist krumm und passt nicht zu den Kursen.")
    expect(_knopf(f, "andere_art")).to_have_text(re.compile(r"^Ja, Split eintragen: aus [\d.]+ Stück werden [\d.,]+ …$"))


@pytest.mark.parametrize("name", ["bestand_abweichung", "eingang_ohne_beleg"])
def test_fehlender_zugang_bietet_den_beleg_und_nennt_was_freiwillig_ist(fall, name):
    f = fall(name)
    expect(_knopf(f, "hochladen")).to_be_visible()
    if name == "eingang_ohne_beleg":
        erster = f.locator("[data-vorschlag='0']")
        expect(erster).to_have_text(re.compile(r"^Eingang von 40 Stück am 30\.06\.2026 mit [\d.]+,\d\d" + E + r" \(Tag und Preis geschätzt\) eintragen$"))
        vorher = erster.inner_text()
        f.locator("[data-vorschlag='0']").locator("xpath=ancestor::*[contains(@class,'vorschlag')][1]").locator("input[name=stueck]").fill("20")
        expect(erster).to_contain_text("20 Stück")
        assert erster.inner_text() != vorher
        expect(f.locator("[data-vorschlag='1']")).to_be_disabled()                 # der eigene Kaufpreis: daneben steht schon der Börsenwert
        expect(f.locator(".vorschlag").nth(1)).to_contain_text("Trag zuerst den Kaufpreis ein.")
    else:
        verkauf = f.locator("[data-vorschlag='0']")
        expect(verkauf).to_be_disabled()
        expect(f).to_contain_text("Trag zuerst ein, was du dafür bekommen hast.")
        f.locator(".vorschlag").first.locator("input[name=netto]").fill("300")
        expect(verkauf).to_be_enabled()
        expect(verkauf).to_have_text(re.compile(r"^Verkauf von 15 Stück am 30\.09\.2026 für 300,00" + E + r" \(Tag geschätzt\) eintragen$"))


def test_ohne_kurs_am_tag_ist_der_kaufpreis_freiwillig(fall):
    """Kennt Lotwise keinen Kurs, kann es keinen Börsenwert anbieten: Der Eingang geht dann auch ohne Kaufpreis."""
    f = fall("eingang_ohne_beleg")

    def ohne_kurs(route):
        antwort = route.fetch()
        daten = antwort.json()
        for x in daten.get("pruefpunkte") or [daten]:
            x["vorschlaege"] = [v for v in x.get("vorschlaege") or [] if ((v.get("werte") or {}).get("buchung") or {}).get("einstand_quelle") != "marktwert"]
        route.fulfill(response=antwort, json=daten)
    f.page.route(re.compile(r"/api/pruefliste(\?|/\d+$|$)"), ohne_kurs)
    f.page.reload()
    expect(f.locator(".vorschlag")).to_have_count(1)
    expect(f.locator(".vorschlag")).to_contain_text("Kaufpreis (freiwillig; leer: Der Gewinn fehlt, bis du ihn nachträgst)")
    expect(f.locator("[data-vorschlag='0']")).to_be_enabled()


@pytest.mark.parametrize("name,antwort,leer,voll", [
    ("eingang_ohne_beleg/ohne_papier", "depot_zu", "Beide Erstattungen (11,45 €) eintragen", "Beide Erstattungen (11,45 €) in „Eigenes Depot“ eintragen"),
    ("unbekanntes_layout/neues_konto", "depot_zu", "Einem Depot zuordnen", "Zu „Eigenes Depot“ zuordnen"),
])
def test_kein_depot_vorgewaehlt(fall, name, antwort, leer, voll):
    f = fall(name)
    kn, wahl = _knopf(f, antwort), f.locator("select[name=depot]").first
    expect(wahl.locator("option:checked")).to_have_text("Depot wählen …")
    expect(kn).to_be_disabled()
    expect(kn).to_have_text(_muster(leer))
    expect(f.locator(".haupt")).to_have_count(0)
    wahl.select_option(label="Eigenes Depot")
    expect(kn).to_be_enabled()
    expect(kn).to_have_text(_muster(voll))


@pytest.mark.parametrize("name,antwort,feld,wert,grund,text", [
    ("einstand_offen", "wert", "netto", "700", "Trag zuerst den Kaufpreis ein.", "Kaufpreis speichern"),
    ("einstand_offen/erloes_offen", "wert", "netto", "100", "Trag zuerst den Erlös ein.", "Erlös speichern"),
    ("rechenprobe/waehrung", "korrigieren", "devisenkurs", "0,9247", "Trag zuerst eins von beiden ein.", "36,99 CHF als 40,00 € eintragen …"),
    ("kurs_unplausibel/keine_kurse", "handkurs", "kurs", "20,50", "Trag zuerst den Kurs ein.", "Eigenen Kurs speichern"),
    ("unbekanntes_layout/regel", "werte_buchen", "stueck", "10", "Trag zuerst die Stückzahl ein.", "Mit 10 Stück eintragen"),
])
def test_knopf_gesperrt_bis_die_pflichtangabe_da_ist(fall, name, antwort, feld, wert, grund, text):
    f = fall(name)
    kn = _knopf(f, antwort)
    expect(kn).to_be_disabled()
    expect(f).to_contain_text(grund)
    expect(f.locator(".haupt")).to_have_count(0)
    f.locator(f"input[name={feld}]").first.fill(wert)
    if name == "kurs_unplausibel/keine_kurse":
        expect(f.locator("input[name=tag]")).to_have_value("")                   # nachgetragen wird nie von selbst für heute
        expect(kn).to_be_disabled()
        f.locator("input[name=tag]").fill("2026-11-20")
    expect(kn).to_be_enabled()
    expect(kn).to_have_class(re.compile("haupt"))
    expect(kn).to_have_text(_muster(text))
    expect(f.get_by_text(grund)).to_be_hidden()


def test_fremder_betrag_geht_mit_dem_euro_betrag_vom_konto(fall):
    """Wer den Kurs nicht kennt, sieht auf dem Bankkonto, was angekommen ist. Eins von beiden genügt, das andere wird leer."""
    f = fall("rechenprobe/waehrung")
    kurs, euro, kn = f.locator("input[name=devisenkurs]"), f.locator("input[name=euro]"), _knopf(f, "korrigieren")
    kurs.fill("0,9247")
    euro.fill("33,20")
    expect(kurs).to_have_value("")
    expect(kn).to_have_text(_muster("36,99 CHF als 33,20 € eintragen …"))
    kurs.fill("0,9247")
    expect(euro).to_have_value("")
    expect(kn).to_have_text(_muster("36,99 CHF als 40,00 € eintragen …"))


def test_stueckzahl_nachtragen_traegt_den_beleg_ein(fall):
    f = fall("unbekanntes_layout/regel")
    f.locator("input[name=stueck]").first.fill("10")
    with f.page.expect_response(lambda r: re.search(r"/api/pruefliste/\d+$", r.url) and r.request.method == "POST") as a:
        _knopf(f, "werte_buchen").click()
    assert a.value.ok, a.value.text()
    b = f.page.request.get(f"{f.page.url.split('/#')[0]}/api/buchungen/{a.value.json()['buchungen'][0]}").json()["buchung"]
    assert (b["art"], b["stueck"], b["netto"]) == ("kauf", 10, 134.9)


def test_haekchen_jahresuebersicht_sagt_was_es_bewirkt(fall):
    expect(fall("einstand_offen")).to_contain_text("Dann ist der Kaufpreis von der Bank bestätigt. Sonst gilt er als deine eigene Angabe.")


@pytest.mark.parametrize("name,tag", [("keine_kurse", "20.11.2026"), ("kurs_veraltet", "27.11.2026")])
def test_alter_kurs_mit_tag_und_herkunft(fall, name, tag):
    f = fall("kurs_unplausibel/" + name)
    expect(f.locator(".fr-eintrag tr[data-feld=letzter_kurs] td")).to_have_text(tag)
    expect(f.locator(".fr-eintrag tr[data-feld=kurs_herkunft] td")).to_have_text("von der Kursquelle")


def test_euro_gegen_euro_verglichen(fall):
    """Die Bank nennt Euro, die Kursquelle Franken: Markiert ist der Wert in Euro, nicht der in Franken."""
    f = fall("kurs_unplausibel/quelle_pruefen")
    expect(f.locator(".fr-eintrag tr:has(mark)")).to_have_attribute("data-feld", "kurs_eur")


def test_nur_ein_teil_storniert_nennt_buchung_und_betrag(fall):
    f = fall("eingang_ohne_beleg/teilstorno")
    f.locator("input[name=storno-ziel]").first.check()
    expect(_knopf(f, "teil_storniert")).to_have_text(re.compile(r"^Dividende vom \d\d\.05\.2026 nur um 36,99" + E + " verringern$"))

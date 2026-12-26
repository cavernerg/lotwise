"""Fragen auf „Belege“ und das Einlesen eines Gesamtexports: nur Antworten, die gehen, jede mit eigenem Namen, in Alltagssprache.
Nur erfundene Daten."""
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from lotwise.kern.regeln import regeln_json
from lotwise.einlesen import gruppen
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.test_zwei_depots_echt import _laden, zwei  # noqa: F401  (Fixture)

TEXTE = Path(__file__).resolve().parents[2] / "oberflaeche" / "js" / "texte.js"
FACHWORT = re.compile(r"\b(Netto|Brutto|Eingang frühestens|Datum = |Stichtage?|Restwert|der Import|neu:alt|Mutter|Tochter)\b")


def _frage(**mehr):
    return {"id": 9001, "status": "offen", "daten": None, "loesung": None, "erstellt": "2026-11-02T10:00:00Z", "erledigt": None, "wieder_offen": None, "wartet": False,
            "wartet_auf": None, "von_selbst": False, "depot": "eigen", "depots": [], "depot_hinweis": None, "vorschlaege": [], "buchung_id": None, "dokument_id": None,
            "unterart": None, "isin": None, **mehr}


def _stellen(s, frage, antworten):
    gruppen.einordnen([frage], [], [])                                                   # Gruppe und Rang nennt der Server

    def route(r):
        if r.request.method == "POST":
            antworten.append(json.loads(r.request.post_data))
            return r.fulfill(status=422, json={"fehler": {"code": "regel", "text": "nur ein Test", "felder": {}}})
        return r.fulfill(json={"pruefpunkte": [frage], "anzahl": 1})
    s.page.route(re.compile(r".*/api/pruefliste(/\d+)?(\?.*)?$"), route)


@pytest.mark.parametrize("breite", [1440, 390])
@pytest.mark.parametrize("haken", [False, True])
def test_kaufpreis_nur_mit_betrag_und_mit_der_eingabetaste(seite, breite, haken):
    s, gesendet = seite(breite), []
    t = next(t for t in s.ersatz.echt("/api/depot")["tranchen"] if t["einstand_offen"])
    _stellen(s, _frage(art="einstand_offen", isin=t["isin"], buchung_id=t["id"], text="Kaufpreis fehlt.", antworten=["wert_ea", "wert", "marktwert"]), gesendet)
    p = s.oeffne("#/belege?t=pruefen&p=9001")
    fall = p.locator("#pfall")
    expect(fall.locator("input[name=netto]")).to_be_visible()
    expect(fall).not_to_contain_text("Wert der Bank")                                   # einen solchen Wert gibt es nicht
    s.foto("kaufpreis-frage", ganz=False)
    if haken:
        fall.get_by_label("Steht so in der Jahresübersicht der Bank").check()
    fall.locator("input[name=netto]").fill("512,50")
    fall.locator("input[name=netto]").press("Enter")
    expect(fall.locator(".fehlerband")).to_be_visible()                                 # angekommen (der Ersatz lehnt ab)
    assert [(a["antwort"], a["werte"]) for a in gesendet] == [("wert_ea" if haken else "wert", {"netto": 512.5})]
    s.sauber(erlaubt=("422",))


def test_kursquelle_jeder_knopf_mit_eigenem_namen(seite):
    """Der Vorschlag des Servers ist eine der Antworten, kein eigener Kasten; keine ist hervorgehoben."""
    s = seite()
    v = [{"titel": "Kurse der Bank nehmen (3 Tage)", "antwort": "handkurs", "werte": {"bankkurse": True}, "fehlt": [], "empfohlen": True, "einklick": True, "hinweis": "x"},
         {"titel": "Kurs der Quelle ist richtig", "antwort": "kurs_ok", "werte": None, "fehlt": [], "einklick": True, "hinweis": "x"},
         {"titel": "Kurse der Quelle an diesen Tagen sperren", "antwort": "sperren", "werte": None, "fehlt": [], "einklick": True, "hinweis": "x"}]
    _stellen(s, _frage(art="kurs_unplausibel", unterart="quelle_pruefen", isin="ZZ00WELT0001", text="Kurse weichen ab.", antworten=["kurs_ok", "sperren", "handkurs"], vorschlaege=v), [])
    p = s.oeffne("#/belege?t=pruefen&p=9001")
    namen = p.locator("#pfall [data-antwort]").all_inner_texts()
    assert namen == ["Kurse der Bank nehmen", "Kurse der Kursquelle nehmen", "Eigenen Kurs eintragen …", "Kurse der Kursquelle nicht verwenden"]
    expect(p.locator("#pfall .fr-leise")).to_contain_text("Kursquelle ändern …")
    expect(p.locator("#pfall .knopf.haupt, #pfall .vorschlaege")).to_have_count(0)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_buchung_eintragen_fragt_zuerst_nach_der_art(seite, breite):
    s, gesendet = seite(breite), []
    _stellen(s, _frage(art="beleg_fehlt", isin="ZZ00WELT0001", text="Buchung fehlt.", antworten=["von_hand", "kommt_nicht"]), gesendet)
    p = s.oeffne("#/belege?t=pruefen&p=9001")
    p.locator("#pfall").get_by_role("button", name="Von Hand eintragen").click()
    dlg = p.locator("#formular")
    expect(dlg.locator("select[name=art]")).to_have_value("")                            # nichts vorgeschlagen, was niemand weiß
    expect(dlg.locator("input[name=stueck]")).to_have_count(0)
    dlg.locator("button.haupt").click()
    expect(dlg).to_contain_text("Wähl die Art aus.")
    for art, name in (("kauf", "Kaufpreis mit Gebühren, in Euro"), ("verkauf", "Was du dafür bekommen hast, in Euro"), ("dividende", "Vor Steuern in Euro"), ("einlieferung", "Kaufpreis in Euro (freiwillig)")):
        dlg.locator("select[name=art]").select_option(art)
        expect(dlg.get_by_label(name, exact=True)).to_be_visible()
        assert not FACHWORT.search(dlg.inner_text()), dlg.inner_text()
    s.foto("fehlende-buchung", ganz=False)
    assert gesendet == []
    s.sauber()


def test_eine_dividende_hat_ueberall_dasselbe_fenster(seite):
    """Aus „Hinzufügen“ und aus der Antwort auf eine Frage: dieselben Felder in derselben Reihenfolge."""
    s = seite()
    _stellen(s, _frage(art="beleg_fehlt", isin="ZZ00WELT0001", text="Buchung fehlt.", antworten=["von_hand", "kommt_nicht"]), [])
    felder = lambda d: [t.strip() for t in d.locator(".hz-felder label > span:first-child").all_text_contents() if t.strip() != "Name des Depots"]        # noqa: E731, nur ganz ohne Depot
    p = s.oeffne()
    p.locator("#einBtn:visible, #einBtn2:visible").first.click()
    dlg = p.locator("#formular")
    dlg.get_by_role("button", name="Dividende, Zinsen", exact=True).click()
    expect(dlg.locator("[name=brutto]")).to_be_visible()
    frei = felder(dlg)
    p = s.oeffne("#/belege?t=pruefen&p=9001")
    p.locator("#pfall").get_by_role("button", name="Von Hand eintragen").click()
    dlg = p.locator("#formular")
    dlg.locator("select[name=art]").select_option("dividende")
    expect(dlg.locator("[name=brutto]")).to_be_visible()
    assert felder(dlg) == frei and "Vor Steuern in Euro" in frei, (felder(dlg), frei)
    expect(dlg.locator("[name=datum]")).to_have_value("")
    s.sauber()


def test_regeln_des_servers_ohne_fachwoerter():
    r = regeln_json()
    texte = [a["hilfe"] for a in r["arten"].values()] + [f["beschriftung"] for f in r["felder"].values()]
    assert [t for t in texte if FACHWORT.search(t) or " = " in t] == []


@pytest.mark.frist(600)
def test_vorschlaege_ohne_fachwoerter(zwei):  # noqa: F811
    s = zwei
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz(), Z.bericht_juni(), Z.bericht_september())
    fragen = [x for x in s.ersatz.echt("/api/pruefliste")["pruefpunkte"] if x["vorschlaege"]]
    assert fragen
    assert [v for x in fragen for v in x["vorschlaege"] if FACHWORT.search(v["titel"] + " " + (v["hinweis"] or ""))] == []
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_vorschau_des_gesamtexports_in_worten(seite, breite):
    s = seite(breite)
    zip_ = s.page.request.get(s.basis + "/api/export/gesamt.zip").body()
    p = s.oeffne("#/einstellungen/daten")
    p.locator(".import-bereich input[type=file]").set_input_files({"name": "gesamt.zip", "mimeType": "application/zip", "buffer": zip_})
    satz = p.locator(".import-bereich p", has_text="Die Datei enthält")
    d = s.ersatz.echt("/api/depot")
    expect(satz).to_contain_text("1 Depot, ")
    expect(satz).to_contain_text("Wertpapiere")
    expect(satz).to_contain_text("Buchungen")
    text = p.locator(".import-bereich").inner_text()
    assert not re.search(r"\w_\w|extrakt|\bpapier\b|\bdepot\b|pruefpunkt", text), text
    assert d["tranchen"]
    satz.scroll_into_view_if_needed()
    s.foto("gesamtexport-vorschau", ganz=False)
    s.sauber()


def test_kein_text_sagt_stichtag():
    """Der Tag, an dem ein Depotauszug zählt, heißt überall „Tag des Depotauszugs“."""
    assert [z.strip()[:120] for z in TEXTE.read_text(encoding="utf-8").splitlines() if "Stichtag" in z] == []

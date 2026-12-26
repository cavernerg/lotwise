"""Alle Rückfragen und alle Eingabefenster der App als Liste, mit dem Weg dorthin. test_rueckfragen.py und test_eingabefenster.py laufen
darüber; ihr Wächter liest den Quelltext und wird rot, wenn dort ein Fenster steht, das hier fehlt. Nur erfundene Daten."""
import json
import re
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field

import pytest

import muster_server as ms
from lotwise import db
from lotwise.einlesen import datei_gemeinsam as g
from lotwise.ki import zugang
from tests import fragen_muster, ki_hilfe
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_ablaeufe import dividende_pola, hochladen
from tests.oberflaeche.test_einordnen import lage_bauen
from tests.oberflaeche.test_meldungen_seite import TOKEN, _dienst, _menue, meldeserver
from tests.oberflaeche.test_meldungen_zusammenhang import WELT, _wege

KONTEN = "#/umsaetze?uf=a%3Dkonten"
MCP = "#/einstellungen/mcp"
ZEIT = "2026-12-01T10:00:00Z"


def _mit_schluessel(app):
    zugang.einstellen(app.state.konten, 1, erlaubt=True)
    zugang.anlegen(app.state.konten, 1, "Laptop")


@contextmanager
def lage(name, browser, tmp_path, breite=1440, schema="light"):
    """Server und Seite, in denen es das Fenster gibt."""
    if name == "meldungen":
        with meldeserver(tmp_path) as (basis, app, _, n):
            _wege(app, n, "prozente", "hinweis")
            app.state.meldungen.regel_anlegen(n, "kurs_marke", ziel="papier", ziel_id=WELT, parameter={"marke": 100})
            s = Seite(browser, basis, breite, schema)
            try:
                yield s
            finally:
                s.schliessen()
        return
    if name == "ki":                                         # angemeldet mit Konto, KI-Zugang erlaubt, ein Schlüssel
        with pytest.MonkeyPatch.context() as mp, ki_hilfe.laufend(tmp_path, mp, _mit_schluessel) as (basis, _):
            s = Seite(browser, basis, breite, schema, ersatz=False)
            try:
                assert s.ctx.request.post(basis + "/api/anmeldung/lokal", headers={"Origin": basis}, data={"name": "erika", "passwort": ki_hilfe.PW}).status == 200
                yield s
            finally:
                s.schliessen()
        return
    name, _, fall = name.partition(":")                      # „frage:<Name in fragen_muster>“: Belege mit dieser einen Frage
    env, erw = lage_bauen(tmp_path) if name == "bank" else (ms.umgebung(tmp_path, muster=True, entwicklung=True), {})
    if name == "bank":                                       # je eine Bestätigung und ein Vorschlag
        con = db.oeffnen(ms.datenbank(env))
        db.schreibe(con, lambda c: c.execute("UPDATE kontobewegung SET art_quelle = 'bestaetigt' WHERE id = ?", (erw["vorschlaege"][-1],)))
        con.close()
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis, breite, schema)
        s.erw = erw
        s.frage = fragen_muster.in_datei(ms.datenbank(env), [fall], bilder=True)[fall] if fall else None
        try:
            yield s
        finally:
            s.schliessen()


def _json(s, pfad, daten, methode="GET"):
    s.page.route(re.compile(pfad), lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(daten)) if r.request.method == methode else r.fallback())


def _aktion(aufruf, adresse="#/kaeufe"):
    def oeffnen(s):
        s.oeffne(adresse).evaluate(f"import('/js/ansichten/aktionen.js').then(m => {{ m.{aufruf}; }})")
    return oeffnen


def _knopf(adresse, name, ort="#seite"):
    def oeffnen(s):
        s.oeffne(adresse).locator(ort).get_by_role("button", name=name).first.click()
    return oeffnen


def _nutzer(wahl):
    return lambda s: _menue(s.oeffne("#/konten").locator("tbody tr", has_text="lena"), wahl)


def _empfaenger(wahl):
    return lambda s: _menue(s.oeffne("#/einstellungen/benachrichtigungen").locator("li.meldeweg").first, wahl)


# --- Rückfragen ---------------------------------------------------------------------------------------------------
@dataclass
class Rueckfrage:
    kennung: str
    ort: str                      # Datei:Funktion, in der `rueckfrage(` steht
    oeffnen: Callable
    frage: str
    gegenstand: str               # Muster, das in der Zeile des Gegenstands steht
    tat: str
    wartet: str
    felder: tuple = ()            # Textfelder: Enter darin löst nichts aus
    ausfuellen: dict = field(default_factory=dict)
    lage: str = "seite"
    dialog: str = "#formular"
    api: bool = True              # die Tat schreibt über die Schnittstelle
    haken: bool = False           # „Ich habe es geprüft“: ohne ihn wird nichts gesendet


def _beleg(s):
    hochladen(s, datei("Polarstern.pdf", dividende_pola("36,99 EUR")))
    zeile = s.oeffne("#/belege?t=alle").locator("table.t tbody tr", has_text="Polarstern.pdf")
    zeile.get_by_role("button", name="Neu lesen, löschen …: ").click()
    zeile.get_by_role("button", name="Löschen …", exact=True).click()


def _stapel(s):
    _json(s, r".*/api/import/stapel$", {"stapel": [{"id": 1, "format": "lotwise", "buchungen": 2, "aktiv": 2, "erstellt": ZEIT, "zurueckgenommen": None}], "anzahl": 1})
    s.oeffne("#/einstellungen/daten").locator("button", has_text="Zurücknehmen").first.click()


def _leeres_depot(s):
    def dazu(r):
        d = r.fetch().json()
        d["depots"].append({"id": "leer", "name": "Leeres Depot", "nummern": [], "konten": [], "buchungen": 0})
        r.fulfill(json=d)
    s.page.route(re.compile(r".*/api/depots$"), dazu)
    s.oeffne("#/einstellungen/depots").get_by_role("button", name="Löschen …: Leeres Depot").click()


def _nummer(s):
    _json(s, r".*/api/einlesen/zuordnungen$", {"anzahl": 1, "zuordnungen": [{"id": "depot:3", "art": "depot", "nummer": "…05", "nummer_voll": "8888888 05", "ziel": None}]})
    s.oeffne("#/einstellungen/depots").get_by_role("button", name="Doch verwenden").click()


def _sso_loesen(s):
    s.ersatz.verknuepfungen = [{"id": 1, "anbieter": "anmeldung.example.org", "angelegt": ZEIT}]
    s.oeffne("#/konto").get_by_role("button", name="Verknüpfung lösen").click()


def _datei(s):
    p = s.oeffne("#/kaeufe")
    p.keyboard.press("v")
    p.locator("#csvBtn").click()


def _bankkonto(s):
    s.oeffne(KONTEN).locator("#bankkontenTab tbody tr", has_text="…05").get_by_role("button", name="Ausblenden").click()


def _passwort_gewechselt(s):
    p = s.oeffne("#/konto")
    p.locator("button", has_text="Passwort ändern").click()
    for feld, wert in (("alt", ki_hilfe.PW), ("neu", "ganz-neues-kennwort-7"), ("wdh", "ganz-neues-kennwort-7")):
        p.fill(f"#formular input[name={feld}]", wert)
    p.locator("#formular button[type=submit]").click()
    p.locator("#formular", has_text="Zugangsschlüssel").wait_for()


def _antwort(knopf, bedenken=None, wahl=False):
    """Eine Antwort an der Frage; bedenken: (Grund, Text), mit dem der Server zuerst ablehnt."""
    def oeffnen(s):
        p = s.oeffne(f"#/belege?t=pruefen&p={s.frage}")
        if bedenken:
            p.route(re.compile(r".*/api/pruefliste/\d+$"), lambda r: r.fulfill(status=409, json={"fehler": {"code": "konflikt", "grund": bedenken[0], "text": bedenken[1]}}) if r.request.method == "POST" else r.fallback())
        fall = p.locator("#pfall")
        fall.locator("#einzelheiten").wait_for(state="attached")
        if fall.locator(".andere-angaben").count():
            s.aufklappen("#pfall .andere-angaben")
        if wahl:
            fall.locator("input[type=radio]").first.check()
        fall.get_by_role("button", name=knopf).first.click()
    return oeffnen


RUECKFRAGEN = [
    Rueckfrage("beleg_loeschen", "belege.js:loeschDialog", _beleg, "Beleg endgültig löschen?", r"^Polarstern\.pdf$", "Endgültig löschen", "Wird gelöscht …"),
    Rueckfrage("beleg_loesen", "aktionen.js:loesenDialog", _aktion("loesenDialog(10, 1)"), "Buchung vom Beleg lösen?", r", [\d.,]+ Stück vom \d\d\.\d\d\.\d{4}$", "Vom Beleg lösen", "Wird gelöst …", ("grund",)),
    Rueckfrage("stapel", "einstellungen.js:stapelDialog", _stapel, "Einlesen zurücknehmen?", r"^Lotwise-CSV, eingelesen .*2026", "Einlesen zurücknehmen", "Wird zurückgenommen …", ("grund",)),
    Rueckfrage("depot", "einstellungen.js:depotLoeschen", _leeres_depot, "Depot löschen?", "^Leeres Depot$", "Depot löschen", "Wird gelöscht …"),
    Rueckfrage("nummer", "einstellungen.js:nummerVerwenden", _nummer, "Nummer wieder verwenden?", "^Depot …05$", "Nummer verwenden", "Wird übernommen …"),
    Rueckfrage("sso_loesen", "konto.js:loesenDialog", _sso_loesen, "Verknüpfung mit SSO lösen?", r"^anmeldung\.example\.org$", "Verknüpfung lösen", "Wird gelöst …", ("passwort",), {"passwort": "erika-altes-passwort"}),
    Rueckfrage("geraet", "konto.js:geraetAbmelden", _knopf("#/konto", re.compile("^Abmelden: ")), "Gerät abmelden?", "^iOS", "Gerät abmelden", "Wird abgemeldet …"),
    Rueckfrage("geraete", "konto.js:andereAbmelden", _knopf("#/konto", re.compile("^Alle anderen abmelden")), "Alle anderen Geräte abmelden?", "^1 Gerät: iOS", "Geräte abmelden", "Wird abgemeldet …"),
    Rueckfrage("nutzer_sperren", "konto.js:sperrDialog", _nutzer("Sperren …"), "Nutzer sperren?", "^lena$", "Nutzer sperren", "Wird gesperrt …"),
    Rueckfrage("nutzer_loeschen", "konto.js:loeschDialog", _nutzer("Löschen …"), "Nutzer löschen?", "^lena$", "Nutzer löschen", "Wird gelöscht …", ("bestaetigung",), {"bestaetigung": "lena"}),
    Rueckfrage("empfaenger", "meldungen.js:wegLoeschen", _empfaenger("Löschen …"), "Empfänger löschen?", "^Weg prozente$", "Empfänger löschen", "Wird gelöscht …", lage="meldungen"),
    Rueckfrage("bankkonto", "bankkonten.js:ausblendenDialog", _bankkonto, "Bankkonto ausblenden und 6 Kontobewegungen löschen?", "…05 EUR$", "Ausblenden und löschen", "Wird ausgeblendet …", lage="bank"),
    Rueckfrage("bestaetigungen", "einordnen.js:zuruecknehmenDialog", _knopf(KONTEN, re.compile("Bestätigung zurücknehmen")), "Bestätigung zurücknehmen?", ": 1 Bestätigung$", "Bestätigung zurücknehmen", "Wird zurückgenommen …", lage="bank"),
    Rueckfrage("ki_widerrufen", "ki.js:widerrufenDialog", _knopf(MCP, "Widerrufen …: Laptop"), "Schlüssel widerrufen?", "^Laptop$", "Schlüssel widerrufen", "Wird widerrufen …", lage="ki"),
    Rueckfrage("ki_betraege", "ki.js:zeigenDialog", _knopf(MCP, "Beträge zeigen: Laptop"), "Beträge für dieses Programm zeigen?", "^Laptop$", "Beträge zeigen", "Wird gespeichert …", ("passwort",), {"passwort": ki_hilfe.PW}, lage="ki"),
    Rueckfrage("ki_alle", "konto.js:schluesselDialog", _passwort_gewechselt, "Alle Zugangsschlüssel widerrufen?", "^Betrifft 1 Zugangsschlüssel", "Alle Schlüssel widerrufen", "Wird widerrufen …", lage="ki"),
    Rueckfrage("weglassen", "pruefung.js:vorher", _antwort("Datei nicht verwenden …"), "Datei nicht verwenden?", r"\.pdf", "Datei nicht verwenden", "Wird geschlossen …", ("grund",), lage="frage:unbekanntes_layout/mehrere_belege"),
    Rueckfrage("hinnehmen", "pruefung.js:vorher", _antwort("Unterschied hinnehmen …"), "Unterschied hinnehmen?", r"\w", "Unterschied hinnehmen", "Wird gespeichert …", ("grund",), lage="frage:wahl"),
    Rueckfrage("laut_beleg", "pruefung.js:vorher", _antwort(re.compile("laut Beleg nehmen …$")), "36,99 € laut Beleg nehmen?", r"\w", "36,99 € laut Beleg nehmen", "Wird gespeichert …", haken=True, lage="frage:rechenprobe"),
    Rueckfrage("ein_beleg", "pruefung.js:vorher", _antwort(re.compile("^Nur ein Beleg"), ("mehrere_belege", "Zwei Belegnummern.")), "Als einen Beleg eintragen?", r"\.pdf", "Als einen Beleg eintragen", "Wird gespeichert …", haken=True, lage="frage:unbekanntes_layout/mehrere_belege"),
    Rueckfrage("storno", "pruefung.js:vorher", _antwort(re.compile("nur um .* verringern$"), ("doppelt_verdacht", "Gleiches Storno schon angerechnet."), wahl=True), "Storno noch einmal eintragen?", r"\w", "Storno noch einmal eintragen", "Wird gespeichert …", haken=True, lage="frage:eingang_ohne_beleg/teilstorno"),
    Rueckfrage("konten_vereinen", "pruefung.js:vorher", _antwort(re.compile("^Dieselbe(?!.*getrennt)")), "Beide Bankkonten zusammenlegen?", "^„.*“ und ", "Bankkonten zusammenlegen", "Wird zusammengelegt …", lage="frage:doppelt_verdacht/kontobuchung/konto"),
    Rueckfrage("datei", "dateischutz.js:nachfragen", _datei, "Datei mit Beträgen öffnen?", r"\.csv$", "Datei öffnen", "Wird geöffnet …", dialog="#nachfrage", api=False),
]


# --- Eingabefenster -----------------------------------------------------------------------------------------------
@dataclass
class Eingabe:
    kennung: str
    ort: str                      # Datei:Funktion, in der `formDialog(` steht oder die eigene Hülle entsteht
    oeffnen: Callable
    titel: str
    knopf: str
    leeren: tuple = ()            # vorausgefüllte Pflichtfelder, die der Test leert
    pflicht: tuple = ()           # Felder, die leer je einen Satz bekommen, in ihrer Reihenfolge
    ausfuellen: dict = field(default_factory=dict)
    server: tuple = None          # (Feld, das der Server nennt, Feld im Fenster)
    vorher: Callable = None       # Schritt vor dem Abschicken (Auswahl)
    lage: str = "seite"


def _namenlos(s):
    def ohne(r):
        d = r.fetch().json()
        for x in d["papiere"]:
            if x["isin"] in ("ZZ00KRAN0005", "ZZ00NORD0002"):
                x["name"], x["land"] = x["isin"], None
        r.fulfill(json=d)
    s.page.route("**/api/papiere", ohne)
    s.oeffne("#/einstellungen/papiere").get_by_role("button", name="Zwei Papiere ergänzen").click()


def _zusammen(s):
    _knopf("#/einstellungen/papiere", re.compile("^Ändern: "))(s)
    s.page.locator("#formular").get_by_role("button", name="Papier zusammenführen").click()


def _einlesefrage(s):
    p = s.oeffne("#/einstellungen/daten")
    inhalt = s.ctx.request.get(s.basis + "/api/export/lotwise.csv").body().decode("utf-8-sig").splitlines()
    zeile = next(z for z in inhalt[1:] if "kauf" in z.lower())
    neu = re.sub(r"\d{4}-\d\d-\d\d|\d\d\.\d\d\.\d{4}", lambda m: "2026-02-03" if "-" in m.group() else "03.02.2026", zeile, count=1)
    p.set_input_files("#importDatei", {"name": "Muster.csv", "mimeType": "text/csv", "buffer": "\n".join([inhalt[0], neu]).encode()})
    einlesen = p.locator("button.haupt", has_text="einlesen")
    einlesen.wait_for()
    papier = {"nr": 2, "name": "Hafen Kapital Fonds", "datum": "2026-02-03", "stueck": 2, "kurs": 12.5}
    fragen = [g.frage("waehrung", "USD", (), papier, (papier,))]
    p.route(re.compile(r".*/api/import$"), lambda r: r.fulfill(status=422, json={"fehler": {"code": "regel", "text": "x", "fragen": fragen}}))
    p.locator("#seite tbody input[type=checkbox]").first.check()
    einlesen.click()


def _neu(richtung):
    def oeffnen(s):
        p = s.oeffne("#/kaeufe")
        p.locator("#einBtn:visible, #einBtn2:visible").first.click()
        p.locator("#formular").get_by_role("button", name=richtung, exact=True).click()
    return oeffnen


def _erloes(s):
    """Vom Kauf aus, dem der Erlös seines Abgangs fehlt."""
    k = next(t for t in s.ersatz.echt("/api/depot")["tranchen"] if t["erloes_offen"])
    s.oeffne(f"#/papier/{k['isin']}?k={k['id']}").locator("#kaufAuszug").get_by_role("button", name="Erlös eintragen").click()


def _split(s):
    _neu("Etwas anderes")(s)
    s.page.locator("#formular .hz-liste button", has_text="Split oder Zusammenlegung").click()


def _art(s):
    p = s.oeffne("#/umsaetze?uf=a%3Dliste")
    p.locator(f"#umsInhalt [data-id='{s.erw['vorschlaege'][0]}'] .ums-art").click()


def _einladung(s):
    s.ersatz.konten[1].update(lokal=False, sso=False)
    _nutzer("Einladung")(s)


def _bearbeiten(s):
    """Ein Kauf von Hand, dann „Buchung ändern“."""
    b = s.ersatz.echt("/api/buchungen", {"buchung": {"art": "kauf", "isin": WELT, "datum": "2026-02-03", "stueck": 2, "kurs": 50, "kurs_waehrung": "EUR", "brutto": 100, "gebuehren": 0, "steuern": 0, "netto": 100}})
    p = s.oeffne("#/kaeufe")
    p.evaluate("""async id => { const { D } = await import('/js/daten.js'); const m = await import('/js/ansichten/eingabe.js');
      m.eingabeDialog({ bearbeite: D.tranchen.find(t => t.buchung_id === id) }); }""", b["buchung"]["id"])


def _zurueckgenommen(s):
    r = s.ersatz.echt("/api/kontobuchungen", {"buchung": {"art": "einzahlung", "datum": "2026-02-03", "betrag": 100, "konto_neu": {"name": "Tagesgeld", "waehrung": "EUR"}}, "trotzdem": True})
    s.ersatz.echt(f"/api/kontobuchungen/{r['buchung']['id']}", {"grund": "Probe"}, "DELETE")
    s.oeffne(KONTEN).locator("#kbTafel tbody tr").get_by_role("button").click()


def _pushover(p):
    _dienst(p, "pushover")


def _bestimmte(p):
    p.locator("#formular input[name=wem][value=auswahl]").check()


PASSWORT = {"neu": "ein-langes-wort-7", "wdh": "ein-langes-wort-7"}
EINGABEN = [
    Eingabe("kaufpreis", "aktionen.js:einstandDialog", _knopf("#/kaeufe?k=10", "Kaufpreis eintragen", "#kaufAuszug"), "Kaufpreis eintragen", "Kaufpreis speichern", ("einstand",), ("einstand",), {"einstand": "1.900,00"}, ("kaufdatum", "datum")),
    Eingabe("erloes", "aktionen.js:erloesDialog", _erloes, "Erlös eintragen", "Erlös speichern", pflicht=("erloes",), ausfuellen={"erloes": "120,00"}, server=("netto", "erloes"), lage="frage:einstand_offen/erloes_offen"),
    Eingabe("kurs", "aktionen.js:handkursDialog", _aktion("handkursDialog('ZZ00POLA0004', 100)"), "Kurs eintragen", "Kurs speichern", (), ("kurs", "datum"), {"kurs": "101,50", "datum": "2026-01-05"}, ("kurs", "kurs")),
    Eingabe("bankkonto_name", "bankkonten.js:bankkontoName", lambda s: s.oeffne(KONTEN).locator("#bankkontenTab tbody tr", has_text="…05").get_by_role("button", name=re.compile("Umbenennen|Namen geben")).click(), "Bankkonto einen Namen geben", "Namen speichern", server=("name", "name"), lage="bank"),
    Eingabe("art", "einordnen.js:artDialog", _art, "Kontobewegung ändern", "Kontobewegung speichern", ausfuellen={"notiz": "Erfunden"}, server=("notiz", "notiz"), lage="bank"),
    Eingabe("vorschlaege", "einordnen.js:vorschlaegeDialog", _knopf(KONTEN, re.compile("Vorschläge? ansehen und bestätigen")), "Vorschläge ansehen und bestätigen", "Kontobewegungen bestätigen", lage="bank"),
    Eingabe("regeln", "einordnen.js:regelnDialog", _knopf(KONTEN, "Regeln …"), "Regeln für Kontobewegungen", "Regel anlegen", pflicht=("muster",), ausfuellen={"muster": "sparplan"}, server=("muster", "muster"), lage="bank"),
    Eingabe("papiere_ergaenzen", "einstellungen.js:ergaenzenDialog", _namenlos, "Zwei Papiere ergänzen", "Angaben speichern", pflicht=("name-0",), ausfuellen={"name-1": "Erste AG"}, server=("name", "name-1")),
    Eingabe("papier", "einstellungen.js:papierDialog", _knopf("#/einstellungen/papiere", re.compile("^Ändern: ")), "Papier ändern", "Papier speichern", ausfuellen={"branche": "Erfunden"}, server=("branche", "branche")),
    Eingabe("zusammenfuehren", "durchsicht.js:zusammenDialog", _zusammen, "Papier zusammenführen", "Papiere zusammenführen", pflicht=("mit",)),
    Eingabe("einlesefrage", "einstellungen.js:einlesen", _einlesefrage, "Noch eine Frage zur Datei", "1 Zeile einlesen"),
    Eingabe("depot_name", "einstellungen.js:umbenennenDialog", _knopf("#/einstellungen/depots", "Depot umbenennen"), "Depot umbenennen", "Namen speichern", ("name",), ("name",), {"name": "Erfunden"}, ("name", "name")),
    Eingabe("zuordnung", "einstellungen.js:zuordnungAendern", _knopf("#/einstellungen/depots", re.compile("^Ändern: ")), "Zuordnung ändern", "Zuordnung speichern", ausfuellen={"ziel": ""}, server=("ziel", "ziel")),
    Eingabe("verbinden", "konto.js:verbindenDialog", _knopf("#/konto", "Mit Authelia verknüpfen"), "Mit Authelia verknüpfen", "Weiter zu Authelia", pflicht=("passwort",), ausfuellen={"passwort": "erika-altes-passwort"}, server=("passwort", "passwort")),
    Eingabe("passwort", "konto.js:passwortDialog", lambda s: s.oeffne("#/konto").locator("#seite button", has_text="Passwort ändern").click(), "Passwort ändern", "Passwort speichern", pflicht=("alt", "neu", "wdh"), ausfuellen={"alt": "erika-altes-passwort", **PASSWORT}, server=("neu", "neu")),
    Eingabe("nutzer_anlegen", "konto.js:anlegenDialog", _knopf("#/konten", "Nutzer anlegen"), "Nutzer anlegen", "Nutzer anlegen", pflicht=("name",), ausfuellen={"name": "jonas"}, server=("passwort", "neu")),
    Eingabe("passwort_setzen", "konto.js:pwSetzenDialog", _nutzer("Passwort zurücksetzen"), "Passwort zurücksetzen", "Passwort speichern", pflicht=("neu",), ausfuellen={"neu": PASSWORT["neu"]}, server=("passwort", "neu")),
    Eingabe("einladung", "konto.js:einladung", _einladung, "Einladung weitergeben", "Link kopieren"),
    Eingabe("empfaenger_neu", "meldungen.js:wegDialog", _knopf("#/einstellungen/benachrichtigungen", "Empfänger eintragen"), "Empfänger eintragen", "Empfänger speichern", lage="meldungen"),
    Eingabe("empfaenger_felder", "meldungen.js:wegDialog", _knopf("#/einstellungen/benachrichtigungen", "Empfänger eintragen"), "Empfänger eintragen", "Empfänger speichern", ("name",), ("f_nutzer", "f_token", "name"), {"f_nutzer": "uErfunden1", "f_token": TOKEN, "name": "Handy"}, ("token", "f_token"), _pushover, "meldungen"),
    Eingabe("empfaenger_aendern", "meldungen.js:wegDialog", _empfaenger("Ändern"), "Empfänger ändern", "Empfänger speichern", ("name",), ("name",), {"name": "Handy"}, ("name", "name"), lage="meldungen"),
    Eingabe("regel_neu", "meldungen.js:regelDialog", _knopf("#/meldungen", "Benachrichtigung anlegen"), "Benachrichtigung anlegen", "Benachrichtigung anlegen", pflicht=("weg",), server=("name", "name"), vorher=_bestimmte, lage="meldungen"),
    Eingabe("regel_aendern", "meldungen.js:regelAendern", lambda s: _menue(s.oeffne("#/meldungen").locator("li.regel").first, "Ändern"), "Benachrichtigung ändern", "Benachrichtigung speichern", pflicht=("weg",), server=("name", "name"), vorher=_bestimmte, lage="meldungen"),
    Eingabe("ki_schluessel", "ki.js:anlegenDialog", _knopf(MCP, "Schlüssel anlegen"), "Schlüssel anlegen", "Schlüssel anlegen", pflicht=("name", "passwort"), ausfuellen={"name": "Tablet", "passwort": ki_hilfe.PW}, server=("name", "name"), lage="ki"),
    Eingabe("einzahlung_wieder", "kontobuchung.js:kontobuchungOeffnen", _zurueckgenommen, "Einzahlung über 100,00 € wieder mitzählen", "Wieder mitzählen"),
    Eingabe("einzahlung", "eingabe.js:kontobuchungDialog", _neu("Einzahlung"), "Einzahlung eintragen", "Einzahlung speichern", (), ("datum", "name", "betrag")),
    Eingabe("kauf", "eingabe.js:eingabeDialog", _neu("Kauf"), "Kauf eintragen", "Kauf speichern", (), ("isin", "datum", "stueck", "kurs")),
    Eingabe("verkauf", "eingabe.js:eingabeDialog", _neu("Verkauf"), "Verkauf eintragen", "Verkauf speichern", (), ("isin", "datum", "stueck", "kurs")),
    Eingabe("kauf_aendern", "eingabe.js:eingabeDialog", _bearbeiten, "Kauf ändern", "Änderung speichern", ("stueck", "kurs"), ("stueck",), {"stueck": "3", "kurs": "50"}, ("stueck", "stueck")),
    Eingabe("ertrag", "eingabe.js:ertragDialog", _neu("Dividende, Zinsen"), "Dividende eintragen", "Dividende speichern", (), ("isin", "datum", "brutto")),
    Eingabe("etwas_anderes", "eingabe.js:allgemeineMaske", _split, "Split oder Zusammenlegung eintragen", "Split oder Zusammenlegung speichern", ("datum",), ("isin", "datum", "verh_z", "verh_n")),
]

"""Belege aus der Sicht eines Neulings: nach einem Depotauszug steht da, was der Vergleich ergab; sichere Vorschläge tragen kein
Warnzeichen; der nächste Schritt sagt, was wirklich fehlt; bei zwei Fassungen eines Belegs sind beide zu sehen."""
import json
import re
import sqlite3

import pytest
from playwright.sync_api import expect

import muster_server as ms
from tests.oberflaeche import zwei_depots as Z
from tests.oberflaeche.belege_muster import datei
from tests.oberflaeche.conftest import Seite
from tests.oberflaeche.test_rueckgaengig_fragen import _nachlauf_fertig
from tests.oberflaeche.test_zwei_depots_echt import _laden

pytestmark = pytest.mark.frist(600)


@pytest.fixture(params=[1440, 390])
def zweit(browser, tmp_path, request):
    env = ms.umgebung(tmp_path, muster=True, entwicklung=True)
    Z.einrichten(env)
    with ms.laufender_server(env) as basis:
        s = Seite(browser, basis, request.param)
        s.env = env
        yield s
        s.schliessen()


def _hochladen(s, *dateien):
    p = s.oeffne("#/belege")
    p.set_input_files("#datei", files=list(dateien))
    expect(p.locator("#lauf button", has_text="Ausblenden")).to_be_visible(timeout=300000)
    s.ruhig(timeout=300000)
    return p


def test_nach_dem_depotauszug_steht_da_was_der_vergleich_ergab(zweit):
    s = zweit
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof())
    p = _hochladen(s, datei("Auszug März.pdf", Z.bericht_maerz()))
    satz = p.locator("#lauf .auszug-verglichen")
    expect(satz).to_have_count(1)
    expect(satz).to_contain_text("Depotauszug zum 31.03.2026 verglichen: alle 2 Papiere stimmen.")
    p = _hochladen(s, datei("Auszug Juni.pdf", Z.bericht_juni()))
    satz = p.locator("#lauf .auszug-verglichen")
    expect(satz).to_contain_text("Depotauszug zum 30.06.2026 verglichen: 0 von 2 Papieren stimmen.")
    expect(p.locator("#lauf")).not_to_contain_text("ohne etwas zum Eintragen")
    satz.get_by_role("link", name="Abweichungen ansehen").click()
    expect(p.locator("#h-abg")).to_contain_text("30.06.2026")
    s.sauber()


def test_derselbe_depotauszug_noch_einmal_nennt_das_ergebnis_auch(zweit):
    s = zweit
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz())
    p = _hochladen(s, datei("Noch einmal.pdf", Z.bericht_maerz()))
    expect(p.locator("#lauf .auszug-verglichen")).to_contain_text("alle 2 Papiere stimmen")


def test_sichere_vorschlaege_tragen_kein_warnzeichen(zweit):
    s = zweit
    _laden(s, Z.kauf_lindenhof(), Z.auszug_juli(Z.KAPITAL_ENTGELT))
    p = s.oeffne("#/belege?t=pruefen")
    gruppe = p.locator(".pbereich[data-bereich=sicher]")
    expect(gruppe.locator("a").first).to_contain_text("Was ist hier passiert?")      # ein Fall: die Frage selbst, wie sie geöffnet heißt
    expect(p.locator("#h-frage")).to_have_text("Was ist hier passiert?")
    expect(gruppe.locator(".haken, mark")).to_have_count(0)
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_naechster_schritt_sagt_dass_ein_kaufpreis_fehlt(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/belege")
    expect(p.locator("#h-frage")).to_have_text("Was haben diese 50 Stück gekostet?")
    expect(p.locator("#pfall .pfall-text")).to_contain_text("Der Beleg nennt keinen Kaufpreis")
    knopf = p.locator("#pfall [data-antwort=wert]")
    expect(knopf).to_have_text("Kaufpreis speichern")
    expect(knopf).to_be_disabled()                                                     # hervorgehoben erst, wenn er etwas tut
    p.locator("#pfall input").first.fill("1.000,00")
    expect(p.locator("#seite .knopf.haupt")).to_have_count(1)                          # ein Hauptknopf auf der ganzen Seite
    s.sauber()


def _fassungen(s):
    """Zwei Kontoauszüge gleicher Nummer, der zweite mit einer Zeile mehr."""
    eine = ("10.08.2026", "10.08.2026", "+ 20,00", ["SEPA-GUTSCHRIFT", "ERIKA MUSTERMANN"])   # keine Buchung, keine eigene Frage
    a = Z.auszug((eine,), "01.08.2026", "31.08.2026", "31. August 2026", "8")
    b = Z.auszug((eine, ("20.08.2026", "20.08.2026", "+ 50,00", ["SEPA-GUTSCHRIFT", "ERIKA MUSTERMANN"])), "01.08.2026", "31.08.2026", "31. August 2026", "8")
    _hochladen(s, datei("Auszug alt.pdf", a))
    _hochladen(s, datei("Auszug neu.pdf", b))
    con = sqlite3.connect(ms.datenbank(s.env))
    pid, daten = con.execute("SELECT id, daten FROM pruefpunkt WHERE unterart = 'fassung' AND status = 'offen'").fetchone()
    con.close()
    return pid, json.loads(daten)["dokument_id"]


def test_zwei_fassungen_beide_ansehen_und_entscheiden(zweit):
    s = zweit
    pid, alt = _fassungen(s)
    p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
    fall = p.locator("#pfall")
    expect(fall).to_contain_text("Beide tragen dieselbe Nummer, aber der Inhalt ist nicht gleich.")
    blaetter = fall.locator(".fassungen > .fassung")
    if s.breite <= 760:                                                                # am Handy erst auf Antippen
        expect(blaetter.first).to_be_hidden()
        fall.locator("#belegVorschau > summary", has_text="Beide Belege ansehen").click()
    expect(blaetter).to_have_count(2)
    expect(blaetter.nth(0)).to_contain_text("Auszug neu.pdf")                          # wie in den Tabellen darüber: erst der neue Beleg
    expect(blaetter.nth(1)).to_contain_text("Auszug alt.pdf")
    expect(blaetter.nth(1).locator("img")).to_have_attribute("src", re.compile(rf"/api/dokumente/{alt}/seite/1\.png"))
    a, b = blaetter.nth(0).bounding_box(), blaetter.nth(1).bounding_box()
    assert (b["x"] >= a["x"] + a["width"]) if s.breite > 1000 else (b["y"] >= a["y"] + a["height"])
    expect(fall.locator(".vergleich")).to_have_count(0)                                # keine Tabelle aus Strichen
    knoepfe = [t.strip() for t in fall.locator("button.knopf[data-schreibt]").all_inner_texts()]
    assert len(knoepfe) == 3 and knoepfe[0].startswith("Neue Fassung") and knoepfe[1].endswith("behalten") and knoepfe[2].startswith("Beide einlesen, Kontostand "), knoepfe
    expect(fall).not_to_contain_text("Teil davon")
    expect(fall).not_to_contain_text("Derselbe Vorgang")
    fall.get_by_role("button", name=knoepfe[1]).click()                                # keine der drei scheitert, und die Antwort geht zurück
    p.locator("#toast", has_text="Erledigt").wait_for()
    p.locator("#toast button", has_text="Rückgängig").click()
    expect(p.locator("#toast")).not_to_contain_text("Erledigt")
    p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
    p.locator("#pfall").get_by_role("button", name="Beide einlesen").click()
    p.locator("#toast", has_text="Erledigt").wait_for()
    s.sauber()


@pytest.mark.parametrize("wie", ["buchen", "zaehlt_wieder", "dazulegen"])
def test_beleg_einer_unwirksamen_buchung_noch_einmal(zweit, wie):
    """Dieselbe Abrechnung in einer anderen Datei, ihre Buchung ist außer Kraft: eine klare Frage, ein Klick bucht. Zählt danach auch die
    alte wieder, sagt es die Meldung; „Nein, nur dazulegen“ bucht nichts."""
    from lotwise import db
    from lotwise.kern import buchen
    from tests.oberflaeche.test_ablaeufe import kauf_welt
    s = zweit
    d = datei("Kauf.pdf", kauf_welt())
    _hochladen(s, d)
    con = db.oeffnen(ms.datenbank(s.env))
    wirksam = lambda: con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1 AND netto_ct = 106840").fetchone()[0]        # noqa: E731
    assert wirksam() == 1
    (alt,) = con.execute("SELECT id FROM buchung WHERE netto_ct = 106840").fetchone()
    buchen.ausser_kraft(con, alt, "falsch")
    p = _hochladen(s, d)                                         # dieselbe Datei: nichts zu fragen, aber gesagt
    expect(p.locator("#lauf .er-liste")).to_contain_text(re.compile(r"Schon eingelesen am .*Eine Buchung daraus ist zurückgenommen und zählt nicht mit\."))
    _hochladen(s, {**d, "name": "Kauf noch einmal.pdf", "buffer": d["buffer"] + b"\n%%EOF\n"})
    pid = con.execute("SELECT id FROM pruefpunkt WHERE unterart = 'fassung' AND status = 'offen'").fetchone()[0]
    p = s.oeffne(f"#/belege?t=pruefen&p={pid}")
    fall = p.locator("#pfall")
    expect(p.locator("#h-frage")).to_have_text("Diesen Beleg eintragen?")
    expect(fall).to_contain_text("seine Buchung ist zurückgenommen")
    expect(fall).to_contain_text("1.068,40")                     # der Eintrag gegen den Beleg, der Beleg einmal daneben
    expect(fall.locator(".fr-angaben mark")).to_have_count(0)
    expect(fall.locator("figure.blatt img")).to_have_count(1)
    fall.locator("figure.blatt img").evaluate("i => i.decode()")
    expect(p.locator("#seite .knopf.haupt")).to_have_text("Kauf über 1.068,40 € eintragen")                # ein Hauptknopf auf der ganzen Seite
    s.foto(f"nochmal-{s.breite}")
    assert [t.strip().replace("\xa0", " ") for t in fall.locator("button.knopf[data-schreibt]").all_inner_texts()] == ["Kauf über 1.068,40 € eintragen", "Nein, nur dazulegen"]
    if wie == "dazulegen":
        fall.get_by_role("button", name="Nein, nur dazulegen").click()
        p.locator("#toast", has_text="als weitere Fassung abgelegt").wait_for()
        assert wirksam() == 0
        con.close()
        return s.sauber()
    if wie == "zaehlt_wieder":                                                   # inzwischen zählt die alte Buchung wieder, die Seite steht noch da
        buchen.ruecknehmen(con, con.execute("SELECT max(id) FROM korrektur WHERE feld = 'aktiv'").fetchone()[0], "doch richtig")
        fall.get_by_role("button", name="Kauf über 1.068,40 € eintragen").click()
        p.locator("#toast", has_text="Inzwischen hat sich etwas geändert").wait_for()      # die Frage hat sich erledigt, gebucht wird nichts
        s.ruhig()
        expect(p.locator("body")).not_to_contain_text("seine Buchung ist zurückgenommen")
        assert wirksam() == 1
        s.oeffne("#/belege?t=pruefen")
        expect(p.locator("body")).not_to_contain_text("seine Buchung ist zurückgenommen")
        con.close()
        return s.sauber(erlaubt=("Failed to load resource",))
    fall.get_by_role("button", name="Kauf über 1.068,40 € eintragen").click()
    toast = p.locator("#toast", has_text="Erledigt: Kauf für")
    toast.wait_for()
    expect(toast.get_by_role("button", name="Rückgängig")).to_have_count(1)
    assert wirksam() == 1
    k = con.execute("SELECT max(id) FROM korrektur WHERE buchung_id = ? AND feld = 'aktiv'", (alt,)).fetchone()[0]
    p.evaluate("k => import('/js/ansichten/aktionen.js').then(m => m.korrekturenZurueck([k]))", k)      # wie „Rückgängig“ in einer Meldung
    expect(p.locator("#toast")).to_contain_text("zählt jetzt doppelt")
    s.foto(f"doppelt-{s.breite}")
    assert wirksam() == 2
    con.close()
    s.sauber()


@pytest.mark.parametrize("wie", ["ausser_kraft", "korrigiert"])
def test_knopf_zur_geaenderten_zusammenfassung_sagt_was_er_tut(zweit, wie):
    """Die Buchung einer Zusammenfassung ist außer Kraft oder geändert: Der Knopf heißt, was er tut, und die Meldung sagt es auch."""
    from lotwise import db
    from lotwise.kern import buchen
    from tests.muster import pdf as M
    s = zweit
    z = M.pdf(M.abrechnung(name=("WELTAKTIEN ETF BEISPIEL",), wkn="ZZWELT", isin="ZZ00WELT0001", zusammenfassung=True, stueck="60",
                            kurs_art="Mischkurs (EUR)", kurs="25,50", schluss="14.09.2026", zone=None, geld=(("Kurswert", "EUR", "1.530,00"),
                            ("Provision", "EUR", "9,90")), ende=(("Belastung", "EUR", "1.539,90"),), datum="15. September 2026", valuta="16.09.2026",
                            teile=(("09:01:00", "7000000095", "60", "25,50", "1.530,00", "1.539,90"),)))
    _hochladen(s, datei("Zusammenfassung.pdf", z))
    con = db.oeffnen(ms.datenbank(s.env))
    (bid,) = con.execute("SELECT id FROM buchung WHERE netto_ct = 153990 AND aktiv = 1").fetchone()
    lage = lambda: tuple(buchen.als_api(con, bid)[k] for k in ("aktiv", "stueck"))        # noqa: E731
    buchen.ausser_kraft(con, bid, "falsch") if wie == "ausser_kraft" else buchen.korrigieren(con, bid, {"stueck": 59}, "Tippfehler")
    frage = "SELECT id FROM pruefpunkt WHERE unterart = 'luecke' AND status = 'offen'"
    p = s.oeffne(f"#/belege?t=pruefen&p={con.execute(frage).fetchone()[0]}")
    knopf, titel, meldung, danach = {"ausser_kraft": ("60 Stück für 1.539,90 € wieder mitzählen", "Soll diese Buchung wieder zählen?", "Die Buchung zählt wieder mit", (True, 60)),
                                     "korrigiert": ("59 Stück für 1.539,90 € behalten", "Welche Werte stimmen?", "Eingetragene Werte behalten", (True, 59))}[wie]
    expect(p.locator("#h-frage")).to_have_text(titel)
    expect(p.locator("#seite .knopf.haupt")).to_have_text([knopf] if wie == "ausser_kraft" else [])      # hervorgehoben nur, was nichts entscheidet
    ja = p.locator("#pfall [data-antwort=so_buchen], #pfall [data-antwort=behalten]")
    if s.breite == 390:
        p.locator("#belegVorschau > summary").click()
    expect(p.locator("#pfall figure.blatt img")).to_be_visible()                       # der Beleg daneben
    markiert = p.locator("#pfall .fr-eintrag tr[data-feld=stueck] mark")                                # Eintrag gegen Beleg: markiert ist nur, was abweicht
    expect(markiert).to_have_text([] if wie == "ausser_kraft" else ["59"])
    expect(p.locator("#pfall").get_by_role("link", name="Werte selbst eintragen …")).to_have_count(0 if wie == "ausser_kraft" else 1)
    s.foto(f"{wie}-{s.breite}")
    expect(ja).to_have_text(knopf)
    ja.click()
    toast = p.locator("#toast", has_text=meldung)
    toast.wait_for()
    assert lage() == danach and con.execute(frage).fetchone() is None
    if wie == "ausser_kraft":
        toast.get_by_role("button", name="Rückgängig").click()
        p.locator("#toast", has_text="Zurückgenommen").wait_for()
        # erst wenn auch der Nachlauf im Hintergrund fertig ist: Er darf den Beleg nicht ein zweites Mal buchen und die Frage schließen
        _nachlauf_fertig(s, p)
        assert lage() == (False, 60) and con.execute(frage).fetchone() is not None
        assert con.execute("SELECT count(*) FROM buchung WHERE netto_ct = 153990").fetchone()[0] == 1
        expect(p.locator("#h-frage")).to_have_text(titel)
        expect(ja).to_have_text(knopf)
    else:                                                                               # die Frage geht wieder auf, an der Buchung ändert sich nichts
        toast.get_by_role("button", name="Rückgängig").click()
        expect(p.locator("#h-frage")).to_have_text(titel)
        assert lage() == danach and con.execute(frage).fetchone() is not None
    con.close()
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_hilfe_nennt_nur_vorhandene_antworten(seite, breite):
    from tests.oberflaeche.test_ablaeufe import hochladen, kauf_welt
    s = seite(breite)
    hochladen(s, datei("Kauf Weltaktien.pdf", kauf_welt(stueck="14", kurswert="1.234,10", belastung="1.244,70", beleg="4711000002 / 000002")))
    s.page.locator("#lauf .ergebnisse a", has_text="Frage klären").first.click()
    fall = s.page.locator("#pfall")
    expect(fall.locator(".fr-eintrag table")).to_be_visible()
    for wort in ("Ja, ", "Nein, ein weiterer Kauf über"):
        expect(fall.locator(".antwort-hilfe")).to_contain_text(wort)
    expect(fall.locator(".antwort-hilfe")).not_to_contain_text("Fassung")


@pytest.mark.parametrize("weg", ["depot", "status"])
def test_spaete_antwort_ersetzt_den_neueren_stand_nie(zweit, weg):
    """Die erste von zwei Anfragen antwortet zuletzt (verzögert): Es bleibt der Stand der zweiten."""
    p = zweit.oeffne("#/belege?t=pruefen")
    zweit.ruhig()
    stand = p.evaluate("""async weg => {
      const d = await import('/js/daten.js'), echt = window.fetch, alt = d.datenstand(); let n = 0;
      window.fetch = async (u, o) => {
        if (!String(u.url || u).endsWith('/api/' + weg)) return echt(u, o);
        const nr = ++n, r = await echt(String(u.url || u) + '?', { ...o, headers: {} }), j = await r.json();
        if (nr === 1) await new Promise(f => setTimeout(f, 800));
        return new Response(JSON.stringify({ ...j, datenstand: alt + nr }), { status: 200, headers: { 'Content-Type': 'application/json' } });
      };
      const lade = () => weg === 'depot' ? d.ladeDepot() : d.ladeStatus();
      await Promise.all([lade(), lade()]);
      window.fetch = echt;
      return (weg === 'depot' ? d.D : d.STATUS).datenstand - alt; }""", weg)
    assert stand == 2


# Womit man die Seite steuert, steht frei auf dem Grund; was sie zeigt, liegt in einer Kachel (docs/gestaltung.md, Abschnitt 5)
IN_KACHEL = "q => [...document.querySelectorAll(q)].map(n => { const k = n.closest('.kachel'); return k && (k.id || k.getAttribute('aria-labelledby') || k.className); })"
STEUERN = "#seite h1, #seite .reiter, #seite .fr-kopf button, #seite .leiste, #seite .chips, #seite a.fr-zurueck, #seite .fr-erledigt, #seite #ablage"


def _frei(p):
    assert set(p.evaluate(IN_KACHEL, STEUERN)) == {None}


@pytest.mark.parametrize("breite", [1440, 390])
def test_fragen_liste_und_frage_je_eine_kachel(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/belege")
    _frei(p)
    expect(p.locator("#seite .kachel")).to_have_count(2)
    assert set(p.evaluate(IN_KACHEL, "#seite .pliste")) == {"kachel pliste-box"}
    for nr in p.locator(".pliste-box .pliste a").evaluate_all("l => l.map(a => a.getAttribute('href'))"):
        p = s.oeffne(nr)
        expect(p.locator("#pfall #einzelheiten")).to_be_attached()
        assert set(p.evaluate(IN_KACHEL, "#h-frage, #seite :is(.fr-quelle, .fr-eintrag, .fr-antworten, #einzelheiten)")) == {"pfall"}
        assert p.locator("#pfall .kachel, #seite .k-knopf").count() == 0                        # die zwei Spalten sind keine Kacheln, und am Handy klappt keine zu
        links = p.evaluate("""() => { const K = document.getElementById('pfall'), innen = K.getBoundingClientRect().left + 1 + parseFloat(getComputedStyle(K).paddingLeft);
          const z = K.querySelector('.fr-quelle .fr-angaben th'); return z ? z.getBoundingClientRect().left + parseFloat(getComputedStyle(z).paddingLeft) - innen : 0; }""")
        assert abs(links) < 1, (nr, links)                                                      # das Band beginnt auf der Höhe der Frage
        liste, frage = p.locator(".pliste-box").bounding_box(), p.locator("#pfall").bounding_box()
        assert liste["x"] + liste["width"] < frage["x"] if breite > 760 else frage["y"] + frage["height"] < liste["y"]
    s.sauber()


@pytest.mark.parametrize("breite", [1440, 390])
def test_alle_und_erledigte_je_eine_kachel(seite, breite):
    s = seite(breite)
    p = s.oeffne("#/belege?t=alle&st=gebucht")
    _frei(p)
    expect(p.locator("#seite .kachel")).to_have_count(1)
    assert set(p.evaluate(IN_KACHEL, "#seite table.fr-belege, #belegeWeiter")) == {"h-alle"}
    assert p.locator("#h-alle").bounding_box()["width"] <= 1                                    # der Reiter sagt es schon
    p = s.oeffne("#/belege?t=alle&q=gibtsnicht")
    expect(p.locator("#seite .leere-ansicht")).to_be_visible()
    assert p.locator("#seite .kachel").count() == 0
    for adresse in ("#/belege?t=erledigt", "#/belege?t=erledigt&pa=selbst"):
        p = s.oeffne(adresse)
        _frei(p)
        expect(p.locator("#seite .kachel")).to_have_count(1)
        expect(p.locator("#h-erledigt")).to_be_visible()
        assert set(p.evaluate(IN_KACHEL, "#h-erledigt, #seite :is(.erledigt-l, .leere-ansicht)")) == {"h-erledigt"}
    s.sauber()


def test_vergleich_und_ergebnis_in_kacheln(zweit):
    s = zweit
    _laden(s, Z.kauf_kranich(), Z.kauf_lindenhof(), Z.bericht_maerz())
    p = _hochladen(s, datei("Auszug Juni.pdf", Z.bericht_juni()))
    _frei(p)
    assert set(p.evaluate(IN_KACHEL, "#h-lauf, #lauf :is(.lauf-summen, .er-liste)")) == {"lauf"}
    p = s.oeffne("#/belege?t=bank")
    _frei(p)
    expect(p.locator("#pfall #einzelheiten")).to_be_attached()
    assert p.evaluate(IN_KACHEL, "#seite .berichte, #h-abg, #seite :is(.t-abgl, .fr-kurse), #h-frage") == ["kachel fr-berichte", "h-abg", "h-abg", "h-abg", "pfall"]
    auszuege, ergebnis, frage = (p.locator(q).bounding_box() for q in (".fr-berichte", ".kachel[aria-labelledby=h-abg]", "#pfall"))
    assert ergebnis["y"] + ergebnis["height"] < frage["y"] and abs(ergebnis["x"] - frage["x"]) < 1
    assert auszuege["x"] + auszuege["width"] < ergebnis["x"] if p.viewport_size["width"] > 760 else auszuege["y"] + auszuege["height"] < ergebnis["y"]
    s.sauber()


def test_ohne_belege_steht_die_leere_ansicht_frei(browser, tmp_path):
    with ms.laufender_server(ms.umgebung(tmp_path, muster=False, entwicklung=True)) as basis:
        s = Seite(browser, basis, 1440)
        try:
            for reiter in ("", "?t=alle", "?t=erledigt", "?t=bank"):
                p = s.oeffne("#/belege" + reiter)
                expect(p.locator("#seite .leere-ansicht")).to_be_visible()
                assert p.locator("#seite .kachel").count() == 0, reiter
            s.sauber()
        finally:
            s.schliessen()

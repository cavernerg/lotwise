"""Regeln aus dem Zusammenhang gegen den Musterserver: am Papier eine Marke mit dem letzten Kurs vorbelegt, am Kauf der
Jahrestag oder ein Gewinn, bei den Erträgen, in der Übersicht, der Prüfliste und beim Abgleich; die Vorschau zeigt den Satz in der Stufe jedes Meldewegs. Ohne Meldeweg kommt nach
der Regel der Meldeweg. Alles erfunden."""
import datetime as dt
import json
import re

from playwright.sync_api import expect

from lotwise import db
from lotwise.meldungen import db as mdb, melder
from tests.muster import depot as muster
from tests.oberflaeche.test_meldungen_seite import _weg_anlegen, lage  # noqa: F401

WELT = "ZZ00WELT0001"


def _wege(app, n, *stufen):
    m, con = app.state.meldungen, mdb.oeffnen(n)
    for s in stufen:
        mdb.schreibe(con, lambda c: melder.weg_anlegen(c, n.id, m.schluessel(), "ntfy", f"ntfys://erfunden_{s}", f"Weg {s}", s, m.jetzt_text()))   # noqa: B023
    con.close()


def _regeln(n):
    con = mdb.oeffnen(n)
    try:
        return [dict(r) for r in con.execute("SELECT * FROM regel ORDER BY id")]
    finally:
        con.close()


def _euro(text):
    return float(text.split("€")[0].replace("−", "-").replace(".", "").replace(",", ".").strip())


def _depot(n, sql, *werte):
    con = db.oeffnen(n.ordner / "depot.sqlite")
    try:
        return [dict(r) for r in con.execute(sql, werte)]
    finally:
        con.close()


def test_marke_am_papier_mit_vorbelegung_und_vorschau_je_stufe(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "betraege", "prozente", "hinweis")
    letzter = _depot(n, "SELECT k.kurs FROM kurs k JOIN papier p ON p.id = k.papier_id WHERE p.isin = ? ORDER BY k.datum DESC LIMIT 1", WELT)[0]["kurs"]
    name = _depot(n, "SELECT name FROM papier WHERE isin = ?", WELT)[0]["name"]
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").click()
    f = p.locator("#formular")
    expect(f.locator("h2")).to_have_text("Benachrichtigen, wenn …")
    expect(f).to_contain_text(name)
    expect(f.locator("input[name=marke]")).to_have_value(f"{letzter:.2f}".replace(".", ","))
    expect(f.locator("select[name=papier]")).to_have_count(0)                      # das Papier steht schon fest
    expect(f.locator("input.fehler")).to_have_count(0)                             # die Vorbelegung gilt nicht als Fehler
    f.locator("input[name=marke]").fill("123,45")
    f.locator("select[name=richtung]").select_option("unter")
    stufen = f.locator(".vorschau-stufe")
    expect(stufen).to_have_count(3)
    for i, erwartet in enumerate([f"{name} unter deiner Marke 123,45 €", f"{name} unter deiner Marke 123,45 €", "Lotwise: 1 neue Meldung."]):
        expect(stufen.nth(i)).to_contain_text(erwartet)
    f.locator("input[name=einmalig]").check()
    f.locator("button.haupt[type=submit]").click()
    expect(f).not_to_be_visible()
    [r] = _regeln(n)
    assert (r["art"], r["ziel"], r["ziel_id"], r["einmalig"]) == ("kurs_marke", "papier", WELT, 1)
    assert '"marke": 123.45' in r["parameter"] and '"richtung": "unter"' in r["parameter"]
    p = s.oeffne("#/meldungen")
    expect(p.locator("li.regel")).to_contain_text(f"Wenn {name} unter 123,45 € schließt")
    s.sauber()


def test_unlesbare_marke_speichert_nicht(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").click()
    f = p.locator("#formular")
    expect(f.locator("input[name=marke]")).not_to_have_value("")
    f.locator("input[name=marke]").fill("abc")
    f.locator("button.haupt[type=submit]").click()
    expect(f.locator("input[name=marke]")).to_be_focused()
    expect(f).to_be_visible()
    assert _regeln(n) == []


def test_ohne_meldeweg_erst_die_regel_dann_der_meldeweg(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").click()
    expect(p.locator("#formular h2")).to_have_text("Benachrichtigen, wenn …")
    p.locator("#formular label", has_text="an einem Tag").locator("input").check()
    p.locator("#formular input[name=prozent]").fill("7,5")
    expect(p.locator("#formular .vorschau")).to_contain_text("Tagesveränderung +7,5 %")
    p.locator("#formular button.haupt[type=submit]").click()
    expect(p.locator("#formular h2")).to_have_text("Empfänger eintragen")
    expect(p.locator("#formular")).to_contain_text("Der Anlass ist gespeichert.")
    _weg_anlegen(p)
    expect(p.locator("#formular")).not_to_be_visible()
    assert [(r["art"], r["ziel_id"]) for r in _regeln(n)] == [("kurs_tag", WELT)]
    s.sauber()


def test_spaete_vorgabe_mischt_sich_nicht_in_die_eingabe(lage):  # noqa: F811
    """Wer schon im Feld steht, wenn die Vorgabe des Servers ankommt, tippt seine Zahl statt der Vorgabe, nicht hinter sie."""
    s, app, bote, n, _ = lage
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").click()
    expect(p.locator("#formular input[name=marke]")).not_to_have_value("")
    angehalten = []
    p.route("**/api/meldungen/vorschau", angehalten.append)
    with p.expect_request("**/api/meldungen/vorschau"):
        p.locator("#formular label", has_text="an einem Tag").locator("input").check()
    feld = p.locator("#formular input[name=prozent]")
    feld.click()
    p.unroute("**/api/meldungen/vorschau")
    angehalten[0].continue_()
    expect(feld).not_to_have_value("")
    p.keyboard.type("7,5")
    expect(feld).to_have_value("7,5")
    expect(p.locator("#formular .vorschau")).to_contain_text("Tagesveränderung +7,5 %")
    s.sauber()


def test_jahrestag_am_kauf(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    con = db.oeffnen(n.ordner / "depot.sqlite")
    pid = con.execute("SELECT id FROM papier WHERE isin = ?", (WELT,)).fetchone()[0]
    tag = (dt.date.today() - dt.timedelta(200)).isoformat()
    neu = db.schreibe(con, lambda c: muster.roh(c, "kauf", tag, pid, stueck_e6=1_000_000, netto_ct=8000, quelle="hand"))
    alt = con.execute("SELECT min(id) FROM buchung WHERE papier_id = ? AND art = 'kauf'", (pid,)).fetchone()[0]
    con.close()
    p = s.oeffne(f"#/kaeufe?k={alt}")
    expect(p.locator("#kaufAuszug")).to_be_visible()
    expect(p.locator("#kaufAuszug .jahrestag")).to_have_count(0)                    # älter als ein Jahr
    p = s.oeffne(f"#/kaeufe?k={neu}")
    p.locator("#kaufAuszug .jahrestag").click()
    f = p.locator("#formular")
    expect(f.locator(".vorschau")).to_contain_text(f"Dein Kauf vom {tag[8:]}.{tag[5:7]}.{tag[:4]} ist ein Jahr alt")
    f.locator("button.haupt[type=submit]").click()
    expect(f).not_to_be_visible()
    assert [(r["art"], r["ziel"], r["ziel_id"]) for r in _regeln(n)] == [("kauf_jahrestag", "kauf", str(neu))]
    s.sauber()


def test_ertraege_fuer_alle_oder_ein_papier(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    p = s.oeffne("#/ertraege")
    for wahl in ("", WELT):
        p.locator("#meldenBei").click()
        f = p.locator("#formular")
        expect(f.locator("input[name=art]")).to_have_count(2)
        f.locator("select[name=papier]").select_option(wahl)
        f.locator("button.haupt[type=submit]").click()
        expect(f).not_to_be_visible()
        s.ruhig()
    assert [(r["art"], r["ziel"], r["ziel_id"]) for r in _regeln(n)] == [("ertrag_eingang", "alle", None), ("ertrag_eingang", "papier", WELT)]
    s.sauber()


def test_auf_der_seite_meldungen_papier_waehlen_ruht_und_verwaist_mit_hinweis(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    p = s.oeffne("#/meldungen")
    p.locator("#regelNeu").click()
    f = p.locator("#formular")
    expect(f.locator("select[name=papier]")).to_have_count(0)                      # „Beleg gebucht“ braucht keines
    f.locator("input[name=art][value=kurs_hoch_abstand]").check()
    f.locator("select[name=papier]").select_option(WELT)
    expect(f.locator("input[name=prozent]")).to_have_value("10,00")
    f.locator("button.haupt[type=submit]").click()
    regel = p.locator("li.regel")
    expect(regel).to_contain_text("10 % unter dem höchsten Schlusskurs seit deinem Kauf")
    for zustand, text in (("ruht", "kein Bestand, kein passender Kurs"), ("verwaist", "Das Papier, der Kauf oder das Depot dazu fehlt")):
        con = mdb.oeffnen(n)
        con.execute("UPDATE regel SET zustand = ?", (zustand,))
        con.close()
        p.reload()
        expect(regel).to_contain_text(text)
    s.sauber()


def _anlegen(p, art=None):
    """Im offenen Dialog eine Art wählen (sonst die erste), die Vorgaben abwarten und anlegen."""
    f = p.locator("#formular")
    expect(f).to_be_visible()
    if art:
        f.locator(f"input[name=art][value={art}]").check()
    expect(f.locator(".vorschau-stufe")).not_to_have_count(0)
    for x in f.locator(".regel-felder input[inputmode=decimal]").all():
        expect(x).not_to_have_value("")
    f.locator("button.haupt[type=submit]").click()
    expect(f).not_to_be_visible()


def test_uebersicht_gewinn_und_depot_fuer_alles_oder_das_gewaehlte_depot(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    p = s.oeffne("#/uebersicht")
    p.locator("#meldenBei").click()
    f = p.locator("#formular")
    expect(f.locator("input[name=art]")).to_have_count(4)
    expect(f.locator("input[name=art]").first).to_have_attribute("value", "gewinn")
    expect(f.locator("select[name=papier]")).to_have_count(0)
    f.locator("input[name=art][value=rueckblick]").check()
    f.locator("select[name=zeitraum]").select_option("quartal")
    expect(f.locator(".vorschau-text")).to_have_text(re.compile(r"Rückblick \d\. Quartal \d{4}: Rendite .* nach Steuern und mit Erträgen"))
    f.locator("button.haupt[type=submit]").click()
    expect(f).not_to_be_visible()
    s.ruhig()
    p.locator("#meldenBei").click()
    _anlegen(p, "depot_rueckgang")
    s.ruhig()
    did, name = _depot(n, "SELECT id, name FROM depot d WHERE EXISTS (SELECT 1 FROM buchung b WHERE b.depot_id = d.id) ORDER BY id")[0].values()
    p = s.oeffne(f"#/uebersicht?f=depot:{did}")
    p.locator("#meldenBei").click()
    expect(p.locator("#formular")).to_contain_text(name)
    expect(p.locator("#formular input[value=rueckblick]")).to_have_count(0)        # den Rückblick gibt es nur für alles zusammen
    _anlegen(p, "gewinn")
    r = _regeln(n)
    assert [(x["art"], x["ziel"], x["ziel_id"]) for x in r] == [("rueckblick", "alle", None), ("depot_rueckgang", "alle", None), ("gewinn", "depot", did)]
    assert json.loads(r[0]["parameter"])["zeitraum"] == "quartal"
    s.sauber()


def test_uebersicht_bietet_nur_regeln_fuer_das_was_dasteht(lage):  # noqa: F811
    """Mit einem anderen Filter als einem Depot gäbe es keine Regel dazu; der Gewinn einer Regel gilt immer seit dem Kauf."""
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    a = _depot(n, "SELECT id FROM depot d WHERE EXISTS (SELECT 1 FROM buchung b WHERE b.depot_id = d.id) ORDER BY id")[0]["id"]
    land = _depot(n, "SELECT land FROM papier WHERE isin = ?", WELT)[0]["land"]
    for filter_ in (f"f=depot:{a},zweites", f"f=land:{land}", f"f=depot:{a};land:{land}", "q=welt"):
        p = s.oeffne("#/uebersicht?" + filter_)
        expect(p.locator("#n-gewinn")).to_be_visible()
        expect(p.locator("#meldenBei")).to_have_count(0)
    p = s.oeffne("#/uebersicht?zr=lj")
    p.locator("#meldenBei").click()
    expect(p.locator("#formular input[name=art]")).to_have_count(3)
    expect(p.locator("#formular input[value=gewinn]")).to_have_count(0)
    s.sauber()


def test_dialog_sagt_wenn_nichts_ankommen_kann(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente", "hinweis")

    def setze(sql):
        con = mdb.oeffnen(n)
        mdb.schreibe(con, lambda c: c.execute(sql))
        con.close()
    setze("UPDATE meldeweg SET aktiv = 0 WHERE stufe = 'hinweis'")
    p = s.oeffne(f"#/papier/{WELT}")
    p.locator("#meldenBei").click()
    f, satz = p.locator("#formular"), "Keiner der gewählten Empfänger ist gerade eingeschaltet"
    expect(f.locator(".vorschau-stufe")).to_have_count(1)
    expect(f).not_to_contain_text(satz)
    f.get_by_label("Nur bestimmte").check()
    expect(f.locator("label", has_text="Weg hinweis")).to_contain_text("aus")
    f.locator("label", has_text="Weg hinweis").locator("input").check()
    expect(f.locator(".vorschau")).to_contain_text(satz)
    f.locator("label", has_text="Weg prozente").locator("input").check()
    expect(f.locator(".vorschau-stufe")).to_have_count(2)
    expect(f).not_to_contain_text(satz)
    setze("UPDATE meldeweg SET aktiv = 0")
    p = s.oeffne(f"#/papier/{WELT}")
    p.reload()
    p.locator("#meldenBei").click()
    expect(p.locator("#formular .vorschau")).to_contain_text(satz)
    con = mdb.oeffnen(n)
    mdb.schreibe(con, lambda c: mdb.setze_einstellung(c, "aus", True))
    con.close()
    p.reload()
    p.locator("#meldenBei").click()
    expect(p.locator("#formular .vorschau")).to_contain_text("Benachrichtigungen sind gerade pausiert")
    s.sauber()


def test_gewinn_am_kauf_in_euro_und_rueckkehr_zum_einstand(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "betraege", "prozente")
    kauf = _depot(n, "SELECT b.id, b.datum FROM buchung b JOIN papier p ON p.id = b.papier_id WHERE p.isin = ? AND b.art = 'kauf' ORDER BY b.datum DESC LIMIT 1", WELT)[0]
    p = s.oeffne(f"#/kaeufe?k={kauf['id']}")
    p.locator("#kaufAuszug .gewinnregel").click()
    f = p.locator("#formular")
    expect(f.locator("input[name=wert]")).not_to_have_value("")
    f.locator("select[name=einheit]").select_option("eur")
    f.locator("input[name=wert]").fill("250")
    expect(f.locator(".vorschau-stufe").nth(0)).to_contain_text("Gewinn seit Kauf 250,00 €")
    expect(f.locator(".vorschau-stufe").nth(0)).to_contain_text("nach Steuern und mit Erträgen")
    expect(f.locator(".vorschau-stufe").nth(1)).not_to_contain_text("€")
    f.locator("button.haupt[type=submit]").click()
    expect(f).not_to_be_visible()
    s.ruhig()
    p.locator("#kaufAuszug .gewinnregel").click()
    f.locator("input[name=einmalig]").check()
    f.locator("select[name=fall]").select_option("einstand")
    expect(f.locator("input[name=wert]")).to_have_count(0)
    expect(f.locator("input[name=einmalig]")).to_be_checked()                       # der Wechsel lässt den Rest stehen
    expect(f.locator(".vorschau-stufe").nth(1)).to_contain_text("ist wieder beim Kaufpreis")
    f.locator("button.haupt[type=submit]").click()
    expect(f).not_to_be_visible()
    a, b = _regeln(n)
    assert (a["art"], a["ziel"], a["ziel_id"]) == (b["art"], b["ziel"], b["ziel_id"]) == ("gewinn", "kauf", str(kauf["id"]))
    pa, pb = json.loads(a["parameter"]), json.loads(b["parameter"])
    assert (pa["fall"], pa["einheit"], pa["wert"]) == ("ab", "eur", 250) and (pb["fall"], pb["wert"], b["einmalig"]) == ("einstand", 0, 1)
    p = s.oeffne("#/meldungen")
    expect(p.locator("li.regel").nth(0)).to_contain_text("250,00 € Gewinn macht (nach Steuern und mit Erträgen)")
    expect(p.locator("li.regel").nth(1)).to_contain_text("wieder beim Kaufpreis")
    s.sauber()


def test_papier_anteil_und_gewinn(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    p = s.oeffne(f"#/papier/{WELT}")
    for art in ("depot_anteil", "gewinn"):
        p.locator("#meldenBei").click()
        _anlegen(p, art)
        s.ruhig()
    assert [(r["art"], r["ziel"], r["ziel_id"]) for r in _regeln(n)] == [("depot_anteil", "papier", WELT), ("gewinn", "papier", WELT)]
    s.sauber()


def test_pruefliste_und_abgleich(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    p = s.oeffne("#/belege?t=pruefen")
    p.locator("#meldenBei").click()
    _anlegen(p)
    p = s.oeffne("#/belege?t=alle")
    expect(p.locator("#belegInhalt")).to_be_visible()
    expect(p.locator("#meldenBei")).to_have_count(0)
    p = s.oeffne("#/abgleich")
    p.locator("#meldenBei").click()
    _anlegen(p)
    assert [(r["art"], r["ziel"]) for r in _regeln(n)] == [("pruefpunkt_neu", "alle"), ("abgleich", "alle")]
    s.sauber()


def test_auf_der_seite_meldungen_worauf_sich_ein_gewinn_bezieht(lage):  # noqa: F811
    s, app, bote, n, _ = lage
    _wege(app, n, "prozente")
    did = _depot(n, "SELECT id FROM depot d WHERE EXISTS (SELECT 1 FROM buchung b WHERE b.depot_id = d.id) ORDER BY id")[0]["id"]
    p = s.oeffne("#/meldungen")
    for wahl in ("", "depot:" + did, WELT):
        p.locator("#regelNeu").click()
        f = p.locator("#formular")
        expect(f).to_be_visible()
        f.locator("input[name=art][value=gewinn]").check()
        f.locator("select[name=papier]").select_option(wahl)
        f.locator("select[name=fall]").select_option("einstand")
        expect(f.locator("select[name=papier]")).to_have_value(wahl)
        _anlegen(p)
        s.ruhig()
    assert [(r["ziel"], r["ziel_id"]) for r in _regeln(n)] == [("alle", None), ("depot", did), ("papier", WELT)]
    s.sauber()


def test_uebersicht_seite_kaeufe_und_gewinnregel_zeigen_dieselbe_zahl(lage):  # noqa: F811
    """Prüfstein der ganzen Rechnung: Was die Regel meldet, steht zur selben Zeit in der Übersicht und unter der Summe der Seite
    Wertpapiere; die Summe der Käufe und die Steuern und Entgelte ohne Papier darüber ergeben zusammen genau diese Zahl."""
    s, app, bote, n, _ = lage
    m, (d1, *_) = app.state.meldungen, _depot(n, "SELECT id FROM depot d WHERE EXISTS (SELECT 1 FROM buchung b WHERE b.depot_id = d.id) ORDER BY id")
    ids = {"": m.regel_anlegen(n, "gewinn", parameter={"einheit": "eur", "wert": 0.01}),
           d1["id"]: m.regel_anlegen(n, "gewinn", ziel="depot", ziel_id=d1["id"], parameter={"einheit": "eur", "wert": 0.01})}
    con = mdb.oeffnen(n)
    con.execute("UPDATE regel SET parameter = json_set(parameter, '$.ab', '2000-01-01')")        # als gäbe es seit dem Anlegen einen neuen Kurs
    con.close()
    m.auswerten(n)
    con = mdb.oeffnen(n)
    fakten = {r["regel_id"]: json.loads(r["fakten"]) for r in con.execute("SELECT regel_id, fakten FROM ausgang")}
    con.close()
    for did, rid in ids.items():
        for schalter in ("", "steuer=0&div=0"):
            p = s.oeffne("#/uebersicht?" + "&".join(x for x in (f"f=depot:{did}" if did else "", schalter) if x))
            erwartet = f"{abs(fakten[rid]['gewinn_eur']):,.2f}".translate(str.maketrans(",.", ".,")) + " €"
            expect(p.locator("#n-gewinn .ub-zahl")).to_contain_text(erwartet)
        p = s.oeffne("#/kaeufe?g=kauf" + (f"&f=depot:{did}" if did else ""))
        zelle = p.locator("tfoot tr.gesamt td.n")
        expect(zelle.nth(0)).to_contain_text(f"{abs(fakten[rid]['gewinn_eur']):,.2f}".translate(str.maketrans(",.", ".,")))
        expect(zelle.nth(0).locator(".sub")).to_contain_text(f"{abs(fakten[rid]['gewinn_pct']):.1f}".replace(".", ","))
        summe, ohne = (_euro(p.locator(w).inner_text().split("\n")[0]) for w in ("tfoot tr:first-child td.n >> nth=3", "tfoot tr.ohne-papier td.n >> nth=0"))
        gebucht = _depot(n, "SELECT sum(netto_ct) AS ct FROM buchung WHERE papier_id IS NULL AND aktiv = 1 AND art IN ('steuer', 'gebuehr')"
                         + (" AND depot_id = ?" if did else ""), *([did] if did else []))[0]["ct"]
        assert ohne == gebucht / 100 != 0
        assert abs(summe + ohne - fakten[rid]["gewinn_eur"]) < 0.011
    for weg in ("q=Welt", "steuer=0", "div=0"):                                   # einzelne Papiere oder andere Rechenweise: nur die Summe der Käufe
        p = s.oeffne("#/kaeufe?g=kauf&" + weg)
        expect(p.locator("tfoot tr")).to_have_count(1)
    s.sauber()

"""Lesende Werkzeuge: jedes antwortet, bleibt klein, nennt nie persönliche Angaben und bei „verborgen“ nie Beträge oder Stückzahlen."""
import json
import re
import sqlite3
import subprocess

import pytest
from fastapi.testclient import TestClient

from lotwise import db
from lotwise.einlesen import annahme
from lotwise.ki import zugang
from lotwise.ki.rahmen import ANTWORT_MAX, WERKZEUGE
from tests import ki_hilfe as h
from tests import test_einlesen_muster as m
from tests.muster.grossbestand import bauen as gross_bauen

NAME, STRASSE = "Erika Beispielfrau", "Erfundener Weg 77"
STEUER_ID = "123" + "45678" + "901"
KONTONUMMER = "9999999 03"


def _iban():
    rumpf = "1234" * 4 + "56"
    return f"DE{98 - int(rumpf + '131400') % 97:02d}{rumpf}"


IBAN = _iban()
GELD = ("7654.32", "7.654,32", "7654,32")               # Marker-Betrag, kommt in Buchung, Beleg, Frage und Kontozeile vor
STUECK = "4321"


def _extras(con, ordner):
    """Schreiben mit allem, was nie hinausdarf, und je einer offenen Frage jeder Art, die das Einlesen kennt."""
    text = f"{NAME} {STRASSE} IBAN {IBAN} Steuer-ID {STEUER_ID}"
    belege = [
        m.abrechnung(isin=m.ISIN["kran"], stueck=STUECK, kurs="1.00", kurswert="7654.32", gebuehren=(), beleg="7000001", name="KRAN AG " + IBAN),
        m.abrechnung(isin="ZZ00KN000000", stueck=STUECK, kurs="1.00", kurswert="7654.32", gebuehren=(), beleg="7000002", datum="2026-02-02"),
        m.abrechnung(depot="05", beleg="7000003"),
        m.abrechnung(isin="ZZ00KN000010", beleg="7000004", urteil="pruefen", gruende=(f"Kurswert 7.654,32 EUR passt nicht, {text}",), proben_ok=False),
        m.bestandsbericht([m.position("ZZ00KN000000", STUECK, marktwert="7654.32"), m.position("ZZ00KN000010", "3", marktwert="7654.32")]),
        m.kontoauszug([m.umsatz("2026-03-05", "-7654.32", "zahlungsverkehr", vorgang="Miete " + text, name=NAME),
                       m.umsatz("2026-03-06", "7654.32", "ertrag", isin="ZZ00KN000020", stueck=STUECK, depot="01", vorgang="DIVIDENDE 7.654,32 " + text)],
                      nummer="901"),
        m.kontoauszug([m.umsatz("2026-03-07", "-7654.32", "kauf", isin="ZZ00KN000030", depot="06")], konto="8888888 07", nummer="902"),
    ]
    annahme.einreichen(con, [(f"{NAME} {IBAN} {i}.pdf", m.datei(e)) for i, e in enumerate(belege)], ordner, lesen=m.lesen)


def _gross(datei):
    datei.parent.mkdir(parents=True, exist_ok=True)
    con, ordner, _ = gross_bauen(datei)
    _extras(con, ordner)
    db.schreibe(con, lambda c: c.execute("UPDATE buchung SET notiz = ? WHERE id IN (SELECT id FROM buchung WHERE stueck_e6 = ? LIMIT 1)",
                                         (f"Notiz über 7.654,32 € von {NAME}, {IBAN}", int(STUECK) * 10**6)))
    con.close()


@pytest.fixture(scope="module")
def welt(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        app = h.bauen(tmp_path_factory.mktemp("ki_lesen"), mp, muster=(True, _gross))
        zugang.einstellen(app.state.konten, 2, geheim=[NAME, STRASSE])
        with TestClient(app, base_url=h.BASIS) as c:
            yield app, c


def _ki(welt, **kw):
    app, c = welt
    return h.Ki(c, h.schluessel(app, **kw))


def _alles(ki):
    """(Werkzeug, Eingaben, Text) für jedes lesende Werkzeug, auch in den Einzelheiten."""
    def ruf(name, **werte):
        fehler, text = ki.roh(name, **werte)
        aus.append((name, werte, text))
        return None if fehler else json.loads(text)
    aus = []
    for name in ("zustand", "depots", "import_vorlage"):
        ruf(name)
    for nach in ("papier", "depot", "jahr"):
        ruf("auswertung", nach=nach)
    for nach in ("papier", "monat", "jahr"):
        ruf("ertraege", nach=nach)
    for p in ruf("papiere", anzahl=200)["papiere"][:3]:
        ruf("papier", papier=p["isin"])
    ids = [b["id"] for b in ruf("buchungen", anzahl=200)["buchungen"][:3]]
    for i in ids + [b["id"] for b in ruf("buchungen", papier="ZZ00KN000000", anzahl=200).get("buchungen", [])] if welt_gross(ki) else ids:
        ruf("buchung", buchung_id=i)
    for b in ruf("belege", anzahl=200)["belege"][:12]:
        ruf("beleg", beleg_id=b["id"])
    for s in ruf("abgleich")["stichtage"][:2]:
        z = ruf("abgleich", stichtag=s["stichtag"], depot=s["depot"], nur_abweichungen=False)["positionen"]
        assert {p["depot"] for p in z} <= {s["depot"]}
    ruf("pruefliste", anzahl=200)
    einzeln = [f["id"] for b in ("zuordnung", "papiere", "splits", "sicher", "faelle", "dateien", "wartend") for f in ruf("pruefliste", bereich=b)["fragen"][:3]]
    for i in einzeln:
        ruf("frage", frage_id=i)
    for art in ("zuordnungen", "papiere", "splits", "sicher"):
        ruf("sammelfenster", art=art)
    ruf("buchung", buchung_id=10**9)
    ruf("papier", papier="GIBTESNICHT")
    return aus


def welt_gross(ki):
    return ki("papiere", suche="ZZ00KN000000")["gesamt"] == 1


@pytest.fixture(scope="module")
def antworten(welt):
    return {b: _alles(_ki(welt, konto=2, betraege=b)) for b in ("sichtbar", "verborgen")}


def test_alle_werkzeuge_am_grossen_bestand_klein_und_verstaendlich(welt, antworten):
    lesend = {n for n, w in WERKZEUGE.items() if not w.schreibt} - {"anleitung", "import_vorschau"}
    for texte in antworten.values():
        assert {n for n, _, _ in texte} == lesend
        for name, werte, text in texte:
            assert len(text.encode()) <= ANTWORT_MAX, (name, werte)
            if '"fehler":{"code"' in text:
                assert werte.get("buchung_id") == 10**9 or werte.get("papier") == "GIBTESNICHT", (name, werte, text)
    for name, w in _ki(welt).werkzeuge().items():
        assert len(w["description"]) < 2000 and re.fullmatch("[a-z_]+", name) and w["annotations"]["readOnlyHint"], name


def test_suche_der_oberflaeche_bleibt_draussen(welt, monkeypatch):
    """Die Suche der Belege findet Beträge und Nummern, die der Kontobewegungen auch private Zeilen: Ein Treffer verriete, was der Schlüssel
    verbirgt. Kein Werkzeug nimmt ein Suchwort dafür an, und `belege` kommt ohne die Suche aus."""
    from lotwise.web import routen_bewegungen, routen_dokumente
    for modul, name in ((routen_dokumente, "_gesucht"), (routen_bewegungen, "_worte")):
        monkeypatch.setattr(modul, name, lambda *a, **k: pytest.fail("Suche der Oberfläche benutzt"))
    ki = _ki(welt, konto=2, betraege="verborgen")
    assert set(ki.werkzeuge()["belege"]["inputSchema"]["properties"]) == {"zustand", "jahr", "seit", "ab", "anzahl"}
    assert [n for n, w in ki.werkzeuge().items() if {"q", "suche"} & set(w["inputSchema"].get("properties", {}))] == ["papiere"]
    alle = ki("belege")["gesamt"]
    for wort in ("7654,32", "7000001"):
        fehler, text = ki.roh("belege", q=wort)
        assert fehler or json.loads(text)["gesamt"] == alle, text


def test_persoenliches_nie(antworten):
    voll = m.voll("05").replace(" ", "")
    for texte in antworten.values():
        for name, werte, text in texte:
            eng = re.sub(r"\s", "", text)
            for geheim in (NAME, "Beispielfrau", STRASSE, STEUER_ID, IBAN, voll, KONTONUMMER, "8" * 7):
                assert geheim not in text and geheim.replace(" ", "") not in eng, (name, werte, geheim)
            assert "Miete" not in text, (name, werte)


def test_verborgen_ohne_betraege_und_stueckzahlen(antworten):
    alles = "\n".join(t for _, _, t in antworten["sichtbar"])
    assert "7654.32" in alles and STUECK in alles                             # die Marker kommen überhaupt vor
    for name, werte, text in antworten["verborgen"]:
        for geheim in (*GELD, STUECK):
            assert geheim not in text, (name, werte, geheim)
        if '"fehler":{"code"' not in text:
            assert json.loads(text)["betraege"] == "verborgen"


def test_verborgen_haengt_nicht_von_betraegen_ab(tmp_path, monkeypatch):
    """Zwei Bestände, die sich nur um den Faktor 3 in Beträgen und Stückzahlen unterscheiden, sehen verborgen gleich aus."""
    app = h.bauen(tmp_path, monkeypatch, muster=(True, True))
    con = sqlite3.connect(app.state.konten.nutzer_ordner(2) / "depot.sqlite")
    con.executescript("""UPDATE buchung SET stueck_e6 = stueck_e6 * 3, netto_ct = netto_ct * 3, brutto_ct = brutto_ct * 3, steuern_ct = steuern_ct * 3,
                         gebuehren_ct = gebuehren_ct * 3, stueckzinsen_ct = stueckzinsen_ct * 3;
                         UPDATE bestand_bank SET stueck_e6 = stueck_e6 * 3, marktwert_ct = marktwert_ct * 3;
                         UPDATE abgleich SET bank_e6 = bank_e6 * 3, app_e6 = app_e6 * 3;""")
    con.close()
    monkeypatch.setattr("lotwise.ki.rahmen.JE_MINUTE", 10**6)
    with TestClient(app, base_url=h.BASIS) as c:
        a, b = (_alles(h.Ki(c, h.schluessel(app, konto=k, betraege="verborgen"))) for k in (1, 2))
        offen = _alles(h.Ki(c, h.schluessel(app, konto=2)))
    assert len(a) == len(b) and len(a) > 20
    for x, y in zip(a, b):
        weg = lambda t: re.sub(r'"(datenstand|zeit|letzter_lauf|eingang|erstellt|vorschlag)":("[^"]*"|\d+|null)', "", t)   # noqa: E731
        assert x[:2] == y[:2] and weg(x[2]) == weg(y[2]), x[:2]
    assert [t for _, _, t in offen] != [t for _, _, t in b]


def test_pruefliste_wie_die_oberflaeche(welt):
    app, c = welt
    p = _ki(welt, konto=2)
    assert c.post("/api/anmeldung/lokal", json={"name": "max", "passwort": h.PW2}, headers={"Origin": h.BASIS}).status_code == 200
    r = c.get("/api/pruefliste").json()
    c.cookies.clear()
    ids, ab = [], 0
    while ab is not None:
        t = p("pruefliste", ab=ab, anzahl=200)
        assert t["naechster_schritt"] == r["naechster_schritt"]
        ids, ab = ids + [(f["id"], f["bereich"]) for f in t["fragen"]], t["weiter"]
    rang = {f["id"]: f["rang"] for f in r["pruefpunkte"]}
    assert sorted(ids) == sorted((f["id"], f["bereich"]) for f in r["pruefpunkte"]) and len(ids) > 50
    assert [rang[i] for i, _ in ids] == sorted(rang.values())
    assert t["je_bereich"]["zuordnung"] >= 2


def test_blaettern_ohne_luecken(welt):
    p, ids, ab = _ki(welt, konto=2), [], 0
    while ab is not None and len(ids) < 600:
        t = p("buchungen", ab=ab, anzahl=200)
        ids, ab = ids + [b["id"] for b in t["buchungen"]], t["weiter"]
    assert len(ids) == len(set(ids)) >= 600
    assert p.fehler("buchungen", ab=-1)["felder"] and p.fehler("buchungen", art="unfug")["felder"]["art"].startswith("erlaubt")
    assert p.fehler("buchungen", depot="fremd")["code"] == "nicht_gefunden"


def test_belegtext_ist_gekennzeichnet_und_vorschlaege_tragen_kennzeichen(welt):
    p = _ki(welt, konto=2)
    b = p("belege", anzahl=5)["belege"][0]
    assert set(b["dateiname"]) == {"inhalt_aus_dokument"}
    auszug = next(x for x in (p("beleg", beleg_id=y["id"]) for y in p("belege", anzahl=12)["belege"]) if (x["gelesen"] or {}).get("private_umsaetze"))
    assert auszug["gelesen"]["private_umsaetze"] == 1 and len(auszug["gelesen"]["umsaetze"]) == 1
    assert auszug["gelesen"]["umsaetze"][0]["vorgang"]["inhalt_aus_dokument"].startswith("DIVIDENDE")


def test_ertraege_und_papier_stimmen_mit_der_datenbank(welt):
    p = _ki(welt)
    e = p("ertraege")
    assert e["summe"]["zahlungen"] == sum(z["zahlungen"] for z in e["zeilen"]) > 0
    assert e["summe"]["netto"] == pytest.approx(sum(z["netto"] for z in e["zeilen"]), abs=0.05)
    halter = next(x for x in p("papiere", nur="im_bestand")["papiere"])
    d = p("papier", papier=halter["isin"])
    assert sum(z["stueck"] for z in d["bestand_je_depot"]) == pytest.approx(halter["bestand"])
    assert not any(x["isin"].startswith("IDX-") for x in p("papiere", anzahl=200)["papiere"])


def test_zahlen_wie_die_oberflaeche(welt):
    """Papiere ohne Kaufpreis zählen im Wert und bei den Erträgen mit, in Einsatz, Gewinn und Rendite nicht; auch je Zeile."""
    from lotwise.ausgabe import kennzahlen
    app, _ = welt
    p = _ki(welt)
    con = db.oeffnen(app.state.konten.nutzer_ordner(1) / "depot.sqlite")
    r = kennzahlen.rechner(con, app.state.konfig.heute)
    con.close()
    for von in (None, f"{int(r.stand[:4]) - 1}-03-01"):
        rs, os, ohne = r.berechne(von, r.stand), r.offene(von, r.stand), r.ohne_papier_summe(von, r.stand)
        kopf, g, s = r.kopfzahlen(rs, os, ohne), r.gruppe(rs), p("auswertung", von=von, anzahl=200)
        t = s["summe"]
        assert kopf["depotwert"] > kopf["wert"] + 1                                     # sonst prüft der Test nichts
        assert (t["wert"], t["wert_mit_kaufpreis"], t["wert_zu_beginn"], t["ertraege"], t["gewinn"]) == tuple(
            round(kopf[k], 2) for k in ("depotwert", "wert", "depotwert_anfang", "ertraege_alle", "gewinn"))
        assert t["ohne_papier"] == round(ohne, 2) != 0 and all("ohne_papier" not in z for z in s["zeilen"])
        assert t["rendite"] == round(g["rendite"], 4) and t["ohne_betrag"] == len(os) and t["kaeufe"] == len(rs) + len(os)
        for nach, feld in (("papier", "isin"), ("depot", "depot")):
            zeilen = {z[feld]: z for z in p("auswertung", nach=nach, von=von, anzahl=200)["zeilen"]}
            assert set(zeilen) == {x["t"][feld] for x in rs + os}
            for k, z in zeilen.items():
                a, b = ([x for x in xs if x["t"][feld] == k] for xs in (rs, os))
                kz, ga = r.kopfzahlen(a, b), r.gruppe(a)
                assert (z["wert"], z["ertraege"], z["ohne_betrag"]) == (round(kz["depotwert"], 2), round(kz["ertraege_alle"], 2), len(b)), k
                frei = r.ohne_papier_summe(von, r.stand, {k}) if nach == "depot" else 0
                assert (z["gewinn"], z["einsatz"]) == ((round(ga["gewinn"] + frei, 2), round(ga["einsatz"], 2)) if a else (None, None)), k
        jahre = p("auswertung", nach="jahr", von=von, anzahl=200)["zeilen"]
        assert sum(z.get("ohne_papier", 0) for z in jahre) == pytest.approx(ohne, abs=0.05)
    letztes = p("auswertung", nach="jahr")["zeilen"][-1]
    jahr = f"{letztes['jahr']}-01-01"
    kopf = r.kopfzahlen(r.berechne(jahr, r.stand), r.offene(jahr, r.stand))
    assert letztes["rendite"] == round(kopf["rendite"], 4) and letztes["wert"] == round(kopf["depotwert"], 2)
    for w in ("auswertung", "ertraege"):
        assert p.fehler(w, von="2999-01-01")["code"] == "regel"


def test_ertraege_wie_die_seite(welt, tmp_path):
    """Je Jahr dieselben Zahlen wie „Dividenden & Zinsen“ (rechnen.js: ertragJahre), hier vom Browsermodul selbst gerechnet."""
    from lotwise.ausgabe import kennzahlen
    app, _ = welt
    con = db.oeffnen(app.state.konten.nutzer_ordner(1) / "depot.sqlite")
    r = kennzahlen.rechner(con, app.state.konfig.heute)
    con.close()
    datei = tmp_path / "ertraege.json"
    datei.write_text(json.dumps([{"ertIn": x["ert_in"]} for x in r.berechne(None, r.stand) + r.offene(None, r.stand)]), encoding="utf-8")
    skript = ("import fs from 'node:fs'; import { ertragJahre } from './oberflaeche/js/rechnen.js';"
              "console.log(JSON.stringify(ertragJahre(JSON.parse(fs.readFileSync(process.argv[1], 'utf8')))));")
    n = subprocess.run(["node", "--input-type=module", "-e", skript, str(datei)], capture_output=True, encoding="utf-8", timeout=60)
    assert n.returncode == 0, n.stderr
    seite, felder = dict(json.loads(n.stdout)), {"brutto": "b", "steuern": "st", "gebuehren": "sp", "netto": "n", "sachwert": "sach", "zahlungen": "z"}
    zeilen = {z["jahr"]: z for z in _ki(welt)("ertraege", anzahl=200)["zeilen"]}
    assert set(zeilen) == set(seite) and any(s["extra"] for s in seite.values()) and any(s["sach"] for s in seite.values())
    for jahr, s in seite.items():
        assert {k: zeilen[jahr][k] for k in felder} == pytest.approx({k: s[v] for k, v in felder.items()}, abs=0.006), jahr


def test_zustand(welt):
    z = _ki(welt, konto=2, betraege="verborgen")("zustand")
    assert z["regeln_fassung"] and z["zugang"]["recht"] == "lesen" and z["naechster_schritt"]["bereich"] == "zuordnung"


def test_antworten_mit_namen_sagen_dass_texte_daten_sind(welt):
    from lotwise.ki.rahmen import FREMDES
    k = _ki(welt)
    assert k("papiere")["texte"] == FREMDES and k("buchungen")["texte"] == FREMDES and k("depots")["texte"] == FREMDES and "texte" not in k("import_vorlage")

"""Angaben, ob eine Rechnung belegt ist: `probe` und `offene_fragen` in GET /api/depot, `abgleich.je_depot` in GET /api/status.
Lässt sich etwas nicht sicher ableiten, steht `null`: nie eine Zusage, die nicht stimmt."""
import json

import pytest

from lotwise import db
from lotwise.ausgabe import belegt, depot_json
from lotwise.einlesen import annahme, antworten, pruefliste
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.muster import depot as muster

HEUTE = "2026-12-16"


@pytest.fixture
def con(tmp_path):
    con = m.leer(tmp_path / "x.sqlite")
    yield con
    con.close()


def hoch(con, tmp_path, *extrakte):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(extrakte)], tmp_path / "b", lesen=m.lesen)["dateien"]


def depot(con):
    return depot_json.daten(con, "test", HEUTE)


def kauf_verkauf_dividende():
    d = m.ertrag(stueck="40", depot="01")
    d["proben"] = [{"name": "netto", "soll": "51.54", "ist": "51.54", "ok": True}]
    return [m.abrechnung(), m.abrechnung(art="verkauf", datum="2026-06-15", stueck="10", kurs="30.00", beleg="1000002"), d]


def test_probe_ok_an_kauf_abgang_und_ertrag(con, tmp_path):
    hoch(con, tmp_path, *kauf_verkauf_dividende())
    t, = depot(con)["tranchen"]
    assert t["probe"] == "ok" and [a["probe"] for a in t["abgaenge"]] == ["ok"] and [e["probe"] for e in t["ertraege"]] == ["ok"]


def test_probe_ohne_beleg_ist_leer(con):
    buchen.anlegen(con, {"art": "kauf", "depot": "eigen", "isin": m.ISIN["nord"], "datum": "2026-03-13", "stueck": 4, "netto": 100.0})
    assert depot(con)["tranchen"][0]["probe"] is None


def test_probe_ohne_gespeicherte_rechnung_ist_leer(con):
    """Bezug auf einen Beleg, dessen gelesene Werte keine Rechnung tragen (alte Buchung)."""
    b = muster.roh(con, "kauf", "2026-03-13", stueck_e6=4 * 10**6, netto_ct=10000, brutto_ct=10000)
    muster.bezug(con, b, muster.dokument(con, 7))
    t, = depot(con)["tranchen"]
    assert t["ohne_beleg"] is False and t["probe"] is None


def test_probe_trotzdem_gebucht_ist_bestaetigt(con, tmp_path):
    r, = hoch(con, tmp_path, m.abrechnung(urteil="pruefen", gruende=["Rechenprobe: endbetrag"], proben_ok=False))
    antworten.antworten(con, r["pruefpunkte"][0]["id"], "beleg_stimmt", {"trotzdem": True})
    assert depot(con)["tranchen"][0]["probe"] == "bestaetigt"


@pytest.mark.parametrize("feld, wert", [("netto", 1030.9), ("stueck", 41)])
def test_probe_gilt_nur_fuer_die_werte_des_belegs(con, tmp_path, feld, wert):
    hoch(con, tmp_path, m.abrechnung())
    t, = depot(con)["tranchen"]
    werte = {feld: wert, **({"brutto": 1021.0} if feld == "netto" else {})}
    buchen.korrigieren(con, t["buchung_id"], werte, "Test")
    assert depot(con)["tranchen"][0]["probe"] is None


@pytest.mark.parametrize("aendern", [
    lambda e: e.update(proben=[]), lambda e: e["proben"][0].update(ok=False), lambda e: e.update(fehlend=["zeit"]),
    lambda e: e.pop("proben"), lambda e: e["vorgaenge"].append(dict(e["vorgaenge"][0])), lambda e: e["vorgaenge"][0].update(endbetrag_eur="x"),
    lambda e: e["vorgaenge"][0].update(endbetrag_eur=None, endbetrag_waehrung="USD"), lambda e: e.update(vorgaenge=None)])
def test_probe_im_zweifel_leer(aendern):
    e = m.abrechnung()
    b = [{"netto_ct": 102990, "stueck_e6": 40 * 10**6}]
    assert belegt._geht_auf([(e, None)], *b) is True
    aendern(e)
    assert belegt._geht_auf([(e, None)], *b) is False


def test_probe_mehrere_teilbelege_zusammen():
    a, b = m.abrechnung(), m.abrechnung(stueck="10", kurs="30.00", beleg="1000002")
    summe = {"netto_ct": 102990 + 30990, "stueck_e6": 50 * 10**6}
    assert belegt._geht_auf([(a, None), (b, None)], summe) is True
    assert belegt._geht_auf([(a, None)], summe) is False


def test_probe_spaeter_neu_gelesener_beleg_muss_auch_aufgehen(con, tmp_path):
    r, = hoch(con, tmp_path, m.abrechnung())
    neu = m.abrechnung(proben_ok=False)
    con.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?, 'x', '9', ?)", (r["dokument_id"], json.dumps(neu)))
    assert depot(con)["tranchen"][0]["probe"] is None


def frage(con, schluessel, **mehr):
    return db.schreibe(con, lambda c: pruefliste.anlegen(c, "doppelt_verdacht", schluessel, "Frage", **mehr))


def test_offene_fragen_je_buchung_und_papier(con, tmp_path):
    r = hoch(con, tmp_path, *kauf_verkauf_dividende(), m.abrechnung(isin=m.ISIN["welt"], beleg="1000009"))
    nord, welt = m.ISIN["nord"], m.ISIN["welt"]
    d = depot(con)
    t = next(t for t in d["tranchen"] if t["isin"] == nord)
    assert t["offene_fragen"] == t["abgaenge"][0]["offene_fragen"] == t["ertraege"][0]["offene_fragen"] == 0
    assert {p["offene_fragen"] for p in d["papiere"].values()} == {0}
    # zum Beleg des Verkaufs, zur Dividende selbst (zweimal genannt, eine Frage) und zum ganzen Papier
    a = frage(con, "a", dokument_id=r[1]["dokument_id"])
    frage(con, "b", buchung_id=t["ertraege"][0]["buchung_id"], dokument_id=r[2]["dokument_id"])
    frage(con, "c", papier_id=buchen.papier_id(con, nord))
    d = depot(con)
    t = next(t for t in d["tranchen"] if t["isin"] == nord)
    assert (t["offene_fragen"], t["abgaenge"][0]["offene_fragen"], t["ertraege"][0]["offene_fragen"]) == (3, 1, 1)
    assert d["papiere"][nord]["offene_fragen"] == 3 and d["papiere"][welt]["offene_fragen"] == 0
    assert next(t for t in d["tranchen"] if t["isin"] == welt)["offene_fragen"] == 0
    db.schreibe(con, lambda c: pruefliste.erledigen(c, a, "gleich"))
    assert depot(con)["papiere"][nord]["offene_fragen"] == 2
    # eine Frage, die sich von selbst löst, ist als solche mitgezählt
    assert (d["papiere"][nord]["fragen_wartend"], t["fragen_wartend"]) == (0, 0)
    db.schreibe(con, lambda c: pruefliste.anlegen(c, "bestand_abweichung", "w", "Frage", unterart="ueberverkauf", papier_id=buchen.papier_id(c, nord)))
    d = depot(con)
    t = next(t for t in d["tranchen"] if t["isin"] == nord)
    assert (t["offene_fragen"], t["fragen_wartend"], t["ertraege"][0]["fragen_wartend"]) == (3, 1, 0)
    assert (d["papiere"][nord]["offene_fragen"], d["papiere"][nord]["fragen_wartend"], pruefliste.wartend(con)) == (3, 1, 1)


def test_offene_fragen_kandidat_sammelfrage_und_kennung(con, tmp_path):
    r = hoch(con, tmp_path, m.abrechnung(), m.abrechnung(isin=m.ISIN["welt"], beleg="1000009"))
    nord, welt = m.ISIN["nord"], m.ISIN["welt"]
    t = {t["isin"]: t for t in depot(con)["tranchen"]}
    frage(con, "a", daten={"kandidaten": [{"buchung_id": t[nord]["buchung_id"], "stufe": "passt"}]})
    frage(con, "b", dokument_id=r[0]["dokument_id"], daten={"belege": [x["dokument_id"] for x in r]})
    frage(con, "c", daten={"isin": welt})
    d = depot(con)
    assert {t["isin"]: t["offene_fragen"] for t in d["tranchen"]} == {nord: 2, welt: 2}
    assert d["papiere"][nord]["offene_fragen"] == d["papiere"][welt]["offene_fragen"] == 2


def test_offene_fragen_anderer_kauf_desselben_papiers(con, tmp_path):
    r = hoch(con, tmp_path, m.abrechnung(), m.abrechnung(datum="2026-04-13", beleg="1000009"))
    frage(con, "a", dokument_id=r[1]["dokument_id"], papier_id=buchen.papier_id(con, m.ISIN["nord"]))
    d = depot(con)
    assert [t["offene_fragen"] for t in d["tranchen"]] == [0, 1] and d["papiere"][m.ISIN["nord"]]["offene_fragen"] == 1


def test_offene_fragen_frueheres_papier_nach_umtausch(con):
    muster.roh(con, "kauf", "2026-03-13", papier_id=1, stueck_e6=10**6, netto_ct=100, brutto_ct=100)
    muster.roh(con, "kennungswechsel", "2026-04-13", papier_id=2, gegen_papier_id=1, verh_z=1, verh_n=1)
    frage(con, "a", papier_id=1)
    d = depot(con)
    assert d["tranchen"][0]["isin"] == m.ISIN["welt"] and d["tranchen"][0]["offene_fragen"] == 1
    assert d["papiere"][m.ISIN["welt"]]["offene_fragen"] == 1


def test_je_depot_juengster_stichtag(con, tmp_path):
    con.execute("INSERT INTO depot(id, name) VALUES ('kind', 'Kinder'), ('leer', 'Ohne Auszug')")
    assert belegt.je_depot(con) == []
    hoch(con, tmp_path, m.abrechnung(), m.bestandsbericht([m.position(m.ISIN["nord"], "40")], "2026-03-31"),
         m.bestandsbericht([m.position(m.ISIN["nord"], "41")], "2026-06-30"))
    dok = con.execute("SELECT max(dokument_id) FROM bestand_bank").fetchone()[0]
    con.execute("INSERT INTO bestand_bank(dokument_id, zeile, depot_id, stichtag, kennung_roh, papier_id, stueck_e6) VALUES (?, 99, 'kind', '2026-03-31', ?, 2, 1000000)",
                (dok, m.ISIN["welt"]))
    assert belegt.je_depot(con) == [{"depot_id": "eigen", "stichtag": "2026-06-30", "abweichungen": 1},
                                    {"depot_id": "kind", "stichtag": "2026-03-31", "abweichungen": 0}]


def test_entgelt_ohne_papier_nennt_beleg_und_probe(con):
    """Nach dem letzten Kontoauszug muss auch ein Entgelt ohne Papier für sich belegt sein."""
    buchen.anlegen(con, {"art": "gebuehr", "unterart": "depotentgelt", "depot": "eigen", "datum": "2026-12-03", "netto": -5.0})
    x, = depot(con)["ohne_papier"]
    assert x["ohne_beleg"] is True and x["probe"] is None
    muster.bezug(con, x["buchung_id"], muster.dokument(con, 7))
    con.commit()
    x, = depot(con)["ohne_papier"]
    assert x["ohne_beleg"] is False and x["probe"] is None

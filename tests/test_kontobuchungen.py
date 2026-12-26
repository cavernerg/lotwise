"""Einzahlungen und Auszahlungen von Hand (einlesen/kontobuchungen.py): anlegen, ändern, außer Kraft setzen, zurücknehmen, Verlauf, und wie ein
Kontoauszug sie bestätigt, statt sie doppelt zu zählen. Alle Werte erfunden."""
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, bewegungen, depots, einordnung, kontobuchungen as kbu
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss
from tests import test_einlesen_muster as m

A = "9999999 03"


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "d.sqlite")
    c.execute("INSERT OR IGNORE INTO depot(id, name) VALUES ('eigen', 'Eigen')")
    c.commit()
    c.ablage = None
    yield c
    c.close()


class _Ablage:
    """Kontoauszüge einreichen, wie es die Oberfläche tut."""
    def __init__(self, con, ordner):
        self.con, self.ordner, self.n = con, ordner, 0

    def __call__(self, von, bis, nummer, alt, zeilen, konto=A, waehrung="EUR"):
        us = [dict(m.umsatz(tag, betrag, "zahlungsverkehr", vorgang="SEPA Gutschrift"), waehrung=waehrung) for tag, betrag in zeilen]
        e = m.kontoauszug(us, konto=konto, von=von, bis=bis, nummer=nummer)
        e["auszug"].update(waehrung=waehrung, saldo_alt=alt, saldo_neu=f"{float(alt) + sum(float(b) for _, b in zeilen):.2f}")
        self.n += 1
        salz = "".join(ch for ch in f"{konto}{von}{bis}{nummer}{alt}{zeilen}" if ch.isalnum())
        r = annahme.einreichen(self.con, [(f"{self.n}.pdf", m.datei(e, salz=salz))], self.ordner, lesen=m.lesen)
        return r["dateien"][0]["dokument_id"]


@pytest.fixture
def auszug(con, tmp_path):
    depots.konto_zuordnen(con, A, "eigen")
    return _Ablage(con, tmp_path / "b")


def neu(con, art="einzahlung", datum="2025-03-10", betrag="500.00", trotzdem=False, **mehr):
    b = {"art": art, "datum": datum, "betrag": betrag, **mehr}
    if "konto" not in b and "konto_neu" not in b:
        r = con.execute("SELECT id FROM bankkonto ORDER BY id LIMIT 1").fetchone()
        b.update({"konto": bewegungen.kennung(r[0])} if r else {"konto_neu": {"name": "Tagesgeld", "waehrung": "EUR"}})
    return kbu.anlegen(con, b, trotzdem=trotzdem)


def zeilen(con):
    return [tuple(r) for r in con.execute("SELECT buchungstag, betrag_kw, art, art_quelle, schluessel LIKE 'hand:%' FROM kontobewegung ORDER BY buchungstag, id")]


def fragen(con):
    return [(r["id"], json.loads(r["daten"])["grund"]) for r in con.execute(
        "SELECT id, daten FROM pruefpunkt WHERE unterart = 'kontobuchung' AND status = 'offen' ORDER BY id")]


def verlauf(con, i):
    return [v["ereignis"] for v in kbu.als_api(con, i)["verlauf"]]


# --- Anlegen ---

def test_einzahlung_auf_ein_neues_konto_ohne_nummer(con):
    i = neu(con, notiz=" Startgeld ")
    a = kbu.als_api(con, i)
    assert (a["art"], a["datum"], a["betrag"], a["waehrung"], a["konto_name"], a["notiz"], a["quelle"], a["aktiv"]) \
        == ("einzahlung", "2025-03-10", 500.0, "EUR", "Tagesgeld", "Startgeld", "hand", True)
    assert zeilen(con) == [("2025-03-10", 50000, "einzahlung", "hand", 1)]
    (nummer,) = con.execute("SELECT nummer FROM bankkonto").fetchone()
    assert depots.ohne_nummer(nummer) and depots.maskiert(nummer) == "ohne Nummer" and depots.kontoname(con, nummer) == "Tagesgeld"
    assert db.einstellung(con, "verrechnungskonten") == {nummer: "eigen"}         # das einzige Depot, ohne Frage
    assert verlauf(con, i) == ["angelegt"]


def test_auszahlung_ist_negativ_und_fremdwaehrung_bekommt_ihren_eurobetrag(con):
    con.execute("DELETE FROM devisenkurs")
    con.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2025-03-10', 0.9, 'ezb')")
    con.commit()
    neu(con, "auszahlung", betrag=100, konto_neu={"name": "Dollar", "waehrung": "USD"})
    r = con.execute("SELECT betrag_kw, betrag_ct, waehrung, art, saldo_kw, wertpapier FROM kontobewegung").fetchone()
    assert tuple(r) == (-10000, -9000, "USD", "auszahlung", None, 0)


@pytest.mark.parametrize("aenderung, feld", [
    ({"art": "zins"}, "art"), ({"datum": "2025-02-30"}, "datum"), ({"datum": None}, "datum"), ({"betrag": "0"}, "betrag"), ({"betrag": "-5"}, "betrag"),
    ({"betrag": "1.234"}, "betrag"), ({"betrag": None}, "betrag"), ({"notiz": "x" * 1001}, "notiz"), ({"konto": "konto:99"}, "konto"),
    ({"konto_neu": {"name": " ", "waehrung": "EUR"}}, "name"), ({"konto_neu": {"name": "A", "waehrung": "GBp"}}, "waehrung"),
    ({"konto_neu": {"name": "x" * 61, "waehrung": "EUR"}}, "name"), ({"konto_neu": {"name": "A", "waehrung": "EUR", "depot": "x"}}, "depot"),
    ({"unsinn": 1}, "unsinn")])
def test_fehler_stehen_am_feld_und_nichts_entsteht(con, aenderung, feld):
    with pytest.raises(Regelverstoss) as e:
        neu(con, **aenderung)
    assert feld in e.value.felder
    assert con.execute("SELECT count(*) FROM bankkonto").fetchone()[0] == 0 == con.execute("SELECT count(*) FROM kontobuchung").fetchone()[0]


def test_hoechstens_so_viele_bankkonten_ohne_nummer(con, monkeypatch):
    monkeypatch.setattr(kbu, "OHNE_NUMMER_MAX", 2)
    for name in "AB":
        neu(con, konto_neu={"name": name, "waehrung": "EUR"})
    with pytest.raises(Regelverstoss) as e:
        neu(con, konto_neu={"name": "C", "waehrung": "EUR"})
    assert "name" in e.value.felder and "2 Bankkonten" in e.value.text
    assert con.execute("SELECT count(*) FROM bankkonto").fetchone()[0] == 2
    neu(con, datum="2025-04-01")                                              # auf vorhandene bucht man weiter


def test_waehrung_eines_vorhandenen_kontos_ist_fest(con):
    neu(con)
    with pytest.raises(Regelverstoss) as e:
        neu(con, datum="2025-04-01", waehrung="USD")
    assert "waehrung" in e.value.felder
    neu(con, datum="2025-04-01", waehrung="EUR")


def test_mehrere_depots_verlangen_eine_wahl_und_ein_name_gilt_einmal(con):
    con.execute("INSERT INTO depot(id, name) VALUES ('zwei', 'Zweites')")
    con.commit()
    with pytest.raises(Regelverstoss) as e:
        neu(con)
    assert "depot" in e.value.felder
    neu(con, konto_neu={"name": "Tagesgeld", "waehrung": "EUR", "depot": "zwei"})
    with pytest.raises(Regelverstoss) as e:
        neu(con, konto_neu={"name": "tagesgeld", "waehrung": "EUR", "depot": "zwei"})
    assert "name" in e.value.felder


# --- Ändern, außer Kraft, zurücknehmen ---

def test_aendern_steht_im_verlauf_und_geht_zurueck(con):
    i = neu(con)
    v = kbu.aendern(con, i, {"betrag": "600.00", "art": "auszahlung", "notiz": "Urlaub"}, "vertippt")
    assert zeilen(con) == [("2025-03-10", -60000, "auszahlung", "hand", 1)]
    letzte = kbu.als_api(con, i)["verlauf"][-1]
    assert letzte["id"] == v and letzte["grund"] == "vertippt" and letzte["alt"] == {"art": "einzahlung", "betrag": 500.0, "notiz": None}
    assert letzte["neu"] == {"art": "auszahlung", "betrag": 600.0, "notiz": "Urlaub"}
    kbu.zuruecknehmen(con, i, v, "doch nicht")
    assert zeilen(con) == [("2025-03-10", 50000, "einzahlung", "hand", 1)] and verlauf(con, i) == ["angelegt", "geaendert", "zurueckgenommen"]
    with pytest.raises(Konflikt):
        kbu.zuruecknehmen(con, i, v, None)


def test_ausser_kraft_zaehlt_nicht_bleibt_stehen_und_kommt_wieder(con):
    i = neu(con)
    v = kbu.ausser_kraft(con, i, "doppelt")
    assert zeilen(con) == [] and kbu.als_api(con, i)["aktiv"] is False
    with pytest.raises(Konflikt):
        kbu.ausser_kraft(con, i, None)
    with pytest.raises(Konflikt):
        kbu.aendern(con, i, {"betrag": "1.00"}, None)
    kbu.zuruecknehmen(con, i, v, None)
    assert zeilen(con) == [("2025-03-10", 50000, "einzahlung", "hand", 1)]
    assert verlauf(con, i) == ["angelegt", "ausser_kraft", "zurueckgenommen"]


def test_aeltere_aenderung_geht_nur_zurueck_solange_nichts_darauf_aufbaut(con):
    i = neu(con)
    v = kbu.aendern(con, i, {"betrag": "600.00"}, None)
    kbu.aendern(con, i, {"betrag": "700.00"}, None)
    with pytest.raises(Konflikt) as e:
        kbu.zuruecknehmen(con, i, v, None)
    assert e.value.grund == "inzwischen_geaendert"


def test_nichts_geaendert_schreibt_nichts_in_den_verlauf(con):
    i = neu(con)
    assert kbu.aendern(con, i, {"betrag": "500.00"}, None) is None and verlauf(con, i) == ["angelegt"]
    with pytest.raises(NichtGefunden):
        kbu.aendern(con, 99, {"betrag": "1.00"}, None)


def test_art_und_notiz_der_kontobewegung_gehen_nicht_am_verlauf_vorbei(con):
    neu(con)
    (bid,) = con.execute("SELECT id FROM kontobewegung").fetchone()
    with pytest.raises(Konflikt) as e:
        db.schreibe(con, lambda c: einordnung.von_hand(c, bid, "zins", "x"))
    assert e.value.grund == "von_hand"
    db.schreibe(con, lambda c: einordnung.zuruecknehmen(c, [], [bid]))
    assert zeilen(con) == [("2025-03-10", 50000, "einzahlung", "hand", 1)]


# --- Kontoauszug bestätigt ---

@pytest.mark.parametrize("tag", ["2025-03-10", "2025-03-07", "2025-03-15"])
def test_ein_spaeterer_auszug_bestaetigt_und_zaehlt_nicht_doppelt(con, auszug, tag):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    i = neu(con, notiz="Startgeld")
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [(tag, "500.00")])
    assert zeilen(con)[1:] == [(tag, 50000, "einzahlung", "bestaetigt", 0)]
    a = kbu.als_api(con, i)
    assert a["bestaetigt"]["buchungstag"] == tag and a["notiz"] == "Startgeld" and verlauf(con, i) == ["angelegt", "bestaetigt"] and not fragen(con)


def test_wird_der_auszug_geloescht_zaehlt_die_buchung_wieder(con, auszug):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    i = neu(con)
    dok = auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    db.schreibe(con, lambda c: bewegungen.entfernen(c, dok))
    assert zeilen(con)[1:] == [("2025-03-10", 50000, "einzahlung", "hand", 1)] and verlauf(con, i) == ["angelegt", "bestaetigt", "geloest"]


def test_andere_richtung_und_weiter_weg_bestaetigen_nicht(con, auszug):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    neu(con)
    auszug("2025-03-16", "2025-03-31", "3", "2000.00", [("2025-03-16", "500.00"), ("2025-03-17", "-500.00")])
    assert len(zeilen(con)) == 4 and not fragen(con)


def test_zwei_passende_zeilen_fragen_und_die_antwort_entscheidet(con, auszug):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    i = neu(con)
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-09", "500.00"), ("2025-03-12", "500.00")])
    ((pid, grund),) = fragen(con)
    assert grund == "mehrere" and sum(z[1] for z in zeilen(con)) == 101000         # bis zur Antwort zählt nur der Auszug
    kandidaten = json.loads(con.execute("SELECT daten FROM pruefpunkt WHERE id = ?", (pid,)).fetchone()[0])["zeilen"]
    db.schreibe(con, lambda c: kbu.antworten(c, pid, "dieselbe", {"bewegung": kandidaten[1]["bewegung"]}, None))
    assert not fragen(con) and kbu.als_api(con, i)["bestaetigt"]["buchungstag"] == "2025-03-12" and sum(z[1] for z in zeilen(con)) == 101000


def test_andere_zahlung_zaehlt_dazu_und_wird_nie_wieder_gefragt(con, auszug):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    neu(con)
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-09", "500.00"), ("2025-03-12", "500.00")])
    ((pid, _),) = fragen(con)
    db.schreibe(con, lambda c: kbu.antworten(c, pid, "andere", None, None))
    db.schreibe(con, lambda c: None)
    assert not fragen(con) and sum(z[1] for z in zeilen(con)) == 151000


def test_abweichender_betrag_fragt(con, auszug):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    i = neu(con)
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "505.00")])
    ((pid, grund),) = fragen(con)
    assert grund == "betrag" and sum(z[1] for z in zeilen(con)) == 51500
    db.schreibe(con, lambda c: kbu.antworten(c, pid, "dieselbe", None, None))
    assert kbu.als_api(con, i)["bestaetigt"]["betrag"] == 505.0 and sum(z[1] for z in zeilen(con)) == 51500


def test_auszug_ohne_die_zahlung_fragt(con, auszug):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    i = neu(con, datum="2025-03-15")
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-02", "1.00")])
    ((pid, grund),) = fragen(con)
    assert grund == "fehlt" and len(zeilen(con)) == 2
    db.schreibe(con, lambda c: kbu.antworten(c, pid, "ausser_kraft", None, "falsches Konto"))
    assert not fragen(con) and kbu.als_api(con, i)["aktiv"] is False


def test_antwort_zuruecknehmen_stellt_die_frage_wieder(con, auszug):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    i = neu(con)
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-09", "500.00"), ("2025-03-12", "500.00")])
    ((pid, _),) = fragen(con)
    db.schreibe(con, lambda c: kbu.antworten(c, pid, "andere", None, None))
    v = kbu.als_api(con, i)["verlauf"][-1]
    assert v["ereignis"] == "antwort"
    kbu.zuruecknehmen(con, i, v["id"], None)
    assert [f[1] for f in fragen(con)] == ["mehrere"] and sum(z[1] for z in zeilen(con)) == 101000


def test_zwei_gleiche_buchungen_und_eine_zeile_fragen(con, auszug):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    neu(con)
    neu(con, datum="2025-03-12")
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    assert [g for _, g in fragen(con)] == ["mehrere", "mehrere"]
    pid = fragen(con)[0][0]
    db.schreibe(con, lambda c: kbu.antworten(c, pid, "dieselbe", None, None))
    assert [g for _, g in fragen(con)] == ["fehlt"]                                 # die zweite steht nicht auf dem Auszug


def test_weitere_nur_aus_derselben_antwort(con, auszug):
    """Was nicht zur selben Antwort gehört, kommt nicht auf diesem Weg zurück: Sonst zählte dieselbe Zahlung ohne Rückfrage zweimal."""
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    neu(con), neu(con, datum="2025-03-12")
    fremd = neu(con, datum="2025-04-20", betrag=77)
    v_fremd = kbu.ausser_kraft(con, fremd, None)
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    i, v, weitere = db.schreibe(con, lambda c: kbu.antworten(c, fragen(con)[0][0], "dieselbe", {"alle": True}, None))
    vorher = con.execute("SELECT id, aktiv, dieselbe FROM kontobuchung ORDER BY id").fetchall()
    for mit in ([(fremd, v_fremd)], [*weitere, (fremd, v_fremd)], []):
        if not mit:
            continue
        with pytest.raises(Konflikt) as f:
            kbu.zuruecknehmen(con, i, v, None, weitere=mit)
        assert f.value.grund == "andere_antwort"
    assert con.execute("SELECT id, aktiv, dieselbe FROM kontobuchung ORDER BY id").fetchall() == vorher
    kbu.zuruecknehmen(con, i, v, None, trotzdem=True, weitere=weitere)


def test_beide_buchungen_sind_die_eine_zeile_und_zurueck(con, auszug):
    """Zweimal eingetragen, einmal überwiesen: Danach zählt die Zahlung einmal. Der Rückweg macht beide Buchungen wieder offen."""
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    a, b = neu(con), neu(con, datum="2025-03-12")
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    vorher, pid = con.execute("SELECT id, aktiv, dieselbe, andere FROM kontobuchung ORDER BY id").fetchall(), fragen(con)[0][0]
    for _ in range(2):
        i, v, weitere = db.schreibe(con, lambda c: kbu.antworten(c, pid, "dieselbe", {"alle": True}, None))
        assert {i, *(x for x, _ in weitere)} == {a, b} and not fragen(con)
        assert sum(z[1] for z in zeilen(con)) == 51000 and con.execute("SELECT count(*) FROM kontobuchung WHERE aktiv = 1").fetchone()[0] == 1
        kbu.zuruecknehmen(con, i, v, None, trotzdem=True, weitere=weitere)       # wie „Rückgängig“ in der Oberfläche
        assert con.execute("SELECT id, aktiv, dieselbe, andere FROM kontobuchung ORDER BY id").fetchall() == vorher and len(fragen(con)) == 2


@pytest.mark.parametrize("antwort, werte", [("andere", {"alle": True}), ("dieselbe", {"alle": "ja"})])
def test_alle_gilt_nur_fuer_dieselbe_zahlung(con, auszug, antwort, werte):
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    neu(con)
    neu(con, datum="2025-03-12")
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    with pytest.raises(Regelverstoss):
        db.schreibe(con, lambda c: kbu.antworten(c, fragen(con)[0][0], antwort, werte, None))
    assert len(fragen(con)) == 2


# --- Eintragen, was es schon gibt ---

def test_hinweis_nennt_die_vorhandene_zeile(con, auszug):
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    with pytest.raises(Konflikt) as e:
        neu(con)
    assert e.value.grund == "schon_da" and [z["buchungstag"] for z in e.value.daten["zeilen"]] == ["2025-03-11"]
    assert con.execute("SELECT count(*) FROM kontobuchung").fetchone()[0] == 0
    neu(con, trotzdem=True)
    assert not fragen(con) and sum(z[1] for z in zeilen(con)) == 100000            # ausdrücklich eine weitere Zahlung


def test_hinweis_bei_aehnlichem_betrag_bei_abgedecktem_tag_und_bei_zweimal_von_hand(con, auszug):
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "505.00")])
    for datum, grund in (("2025-03-10", "aehnlich"), ("2025-03-20", "nicht_im_auszug")):
        with pytest.raises(Konflikt) as e:
            neu(con, datum=datum)
        assert e.value.grund == grund
    neu(con, datum="2025-05-02")
    with pytest.raises(Konflikt) as e:
        neu(con, datum="2025-05-02")
    assert e.value.grund == "schon_da" and e.value.daten["zeilen"][0]["von_hand"]
    neu(con, datum="2025-03-20", trotzdem=True)
    assert not fragen(con)


# --- Konto ohne Nummer trifft auf seinen Auszug; Ausblenden ---

def test_konto_ohne_nummer_wird_auf_antwort_eins_mit_dem_konto_des_auszugs(con, auszug):
    i = neu(con)
    j = neu(con, datum="2025-06-01", betrag="70.00")
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    ((pid, grund),) = fragen(con)
    assert grund == "konto" and sum(z[1] for z in zeilen(con)) == 57000
    db.schreibe(con, lambda c: kbu.antworten(c, pid, "dieselbe", None, None))
    assert [tuple(r) for r in con.execute("SELECT nummer FROM bankkonto")] == [("999999903",)]
    assert kbu.als_api(con, i)["bestaetigt"] and kbu.als_api(con, j)["konto_name"] == "Tagesgeld"
    assert db.einstellung(con, "verrechnungskonten") == {"999999903": "eigen"} and sum(z[1] for z in zeilen(con)) == 57000


def test_dieselbe_zahlung_und_die_bankkonten_bleiben_getrennt(con, auszug):
    """Sie zählt einmal, beim Konto des Auszugs; das andere Bankkonto bleibt mit allem, was darauf steht, und „Rückgängig“ fragt wieder."""
    i = neu(con)
    j = neu(con, datum="2025-06-01", betrag="70.00")
    dok = auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    ((pid, _),) = fragen(con)
    nr, v, weitere = db.schreibe(con, lambda c: kbu.antworten(c, pid, "dieselbe", {"getrennt": True}, None))
    assert (nr, weitere) == (i, []) and v and not fragen(con)
    assert con.execute("SELECT count(*) FROM bankkonto").fetchone()[0] == 2
    assert kbu.als_api(con, i)["bestaetigt"] and kbu.als_api(con, i)["konto_name"] == kbu.als_api(con, j)["konto_name"] == "Tagesgeld"
    assert sum(z[1] for z in zeilen(con)) == 57000 and [z[4] for z in zeilen(con)] == [0, 1]
    db.schreibe(con, lambda c: None)                                                    # der Abgleich danach ändert nichts mehr
    assert not fragen(con) and kbu.als_api(con, i)["bestaetigt"]
    kbu.zuruecknehmen(con, i, v, None)
    assert [g for _, g in fragen(con)] == ["konto"] and not kbu.als_api(con, i)["bestaetigt"]
    assert dok


@pytest.mark.parametrize("werte", [{"getrennt": 1}, {"getrennt": "ja"}, {"getrennt": None}])
def test_getrennt_ist_ja_oder_nein(con, auszug, werte):
    neu(con)
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    ((pid, _),) = fragen(con)
    with pytest.raises(Regelverstoss) as e:
        db.schreibe(con, lambda c: kbu.antworten(c, pid, "dieselbe", werte, None))
    assert "getrennt" in e.value.felder and fragen(con) and con.execute("SELECT count(*) FROM bankkonto").fetchone()[0] == 2


@pytest.mark.parametrize("falsch", [[], {}, [1], "1", True, 1.0, 10**9])
def test_antwort_mit_falscher_bewegung_wird_erklaert(con, auszug, falsch):
    neu(con)
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    ((pid, _),) = fragen(con)
    with pytest.raises(Regelverstoss) as e:
        db.schreibe(con, lambda c: kbu.antworten(c, pid, "dieselbe", {"bewegung": falsch}, None))
    assert "bewegung" in e.value.felder and fragen(con)


@pytest.mark.parametrize("tag", ["0001-01-02", "0999-12-31", "1899-12-31"])
def test_tage_vor_1900_werden_erklaert(con, tag):
    with pytest.raises(Regelverstoss) as e:
        neu(con, datum=tag)
    assert e.value.felder == {"datum": "frühestens 1900"}


def test_ruecknahme_zeigt_nie_auf_ein_fremdes_neues_bankkonto(con, auszug):
    """Beim Vereinen fällt das Bankkonto ohne Nummer weg; SQLite vergibt seine Id dem nächsten neuen Bankkonto noch einmal."""
    auszug("2025-01-01", "2025-01-31", "1", "0.00", [("2025-01-03", "10.00")])
    giro = con.execute("SELECT id FROM bankkonto").fetchone()[0]
    alt = neu(con, konto_neu={"name": "Altes Tagesgeld", "waehrung": "EUR"})
    j = neu(con, datum="2025-06-01", betrag="70.00", konto=kbu.als_api(con, alt)["bankkonto"])
    ohne = con.execute("SELECT max(id) FROM bankkonto").fetchone()[0]
    v = kbu.aendern(con, j, {"konto": f"konto:{giro}"}, None)
    k = neu(con, datum="2025-07-01", betrag="80.00", konto=f"konto:{giro}")
    w = kbu.aendern(con, k, {"konto": f"konto:{ohne}"}, None)
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    ((pid, grund),) = fragen(con)
    assert grund == "konto"
    db.schreibe(con, lambda c: kbu.antworten(c, pid, "dieselbe", None, None))
    fremd = neu(con, datum="2025-08-01", betrag="90.00", konto_neu={"name": "Fremdes Konto", "waehrung": "EUR"})
    assert kbu.als_api(con, fremd)["bankkonto"] == f"konto:{ohne}"                       # dieselbe Id, ein anderes Bankkonto
    for i, nr in ((j, v), (k, w)):
        with pytest.raises(Konflikt) as e:
            kbu.zuruecknehmen(con, i, nr, None)
        assert e.value.grund == "bankkonto_vereint"
        assert kbu.als_api(con, i)["bankkonto"] == f"konto:{giro}"
    assert next(x for x in kbu.als_api(con, j)["verlauf"] if x["id"] == v)["alt"]["bankkonto_name"] == "Altes Tagesgeld"
    assert next(x for x in kbu.als_api(con, k)["verlauf"] if x["id"] == w)["neu"]["bankkonto_name"] == "Altes Tagesgeld"
    assert kbu.als_api(con, fremd)["konto_name"] == "Fremdes Konto"
    x = kbu.aendern(con, k, {"konto": f"konto:{ohne}"}, None)                             # spätere Änderungen meinen das neue
    assert kbu.als_api(con, k)["verlauf"][-1]["neu"]["bankkonto_name"] == "Fremdes Konto"
    kbu.zuruecknehmen(con, k, x, None)


@pytest.mark.parametrize("alt", [{"quelle": "datei"}, {"id": 5}, {"stapel_id": 1}, {"betrag_kw": [1]}, {"betrag_kw": -5}, {"betrag_kw": "5"}, {"art": "zins"},
                                 {"datum": "gestern"}, {"datum": 5}, {"notiz": [1]}, {"aktiv": 2}, {"aktiv": [0]}, {"konto": "1"}, {"konto": True},
                                 {"dieselbe": {}}, {"andere": "[1]"}, {"andere": "kaputt"}, {"andere": ["x"]}, {"notiz = 'x', betrag_kw": 1}])
def test_ruecknahme_nimmt_nur_bekannte_felder_mit_passendem_wert(con, alt):
    i = neu(con)
    v = kbu.aendern(con, i, {"notiz": "x"}, None)
    vorher = tuple(con.execute("SELECT * FROM kontobuchung").fetchone())
    con.execute("UPDATE kontobuchung_verlauf SET wert_alt = ? WHERE id = ?", (json.dumps(alt), v))
    con.commit()
    with pytest.raises(Konflikt) as e:
        kbu.zuruecknehmen(con, i, v, None)
    assert e.value.grund == "nicht_zuruecknehmbar" and tuple(con.execute("SELECT * FROM kontobuchung").fetchone()) == vorher


def test_ausblenden_und_einblenden_behaelt_buchungen_von_hand(con, auszug):
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    neu(con, datum="2025-05-02", betrag="70.00")
    (konto,) = con.execute("SELECT id FROM bankkonto").fetchone()
    vorher = zeilen(con)
    db.schreibe(con, lambda c: bewegungen.ausblenden(c, konto))
    assert zeilen(con) == []
    db.schreibe(con, lambda c: bewegungen.einblenden(c, konto))
    assert zeilen(con)[-1] == vorher[-1] and len(zeilen(con)) == 2


def test_ohne_buchungen_von_hand_schreibt_der_haken_nichts(con, auszug):
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    vorher = con.total_changes
    kbu.abgleichen(con)
    assert con.total_changes == vorher


# --- Wieder mitzählen und Ändern: dieselbe Zahlung zählt nie still doppelt ---

def _weg(con, i):
    return kbu.ausser_kraft(con, i, "falsch")


def aktive(con):
    return con.execute("SELECT count(*) FROM kontobuchung WHERE aktiv = 1").fetchone()[0]


def test_wieder_in_kraft_sagt_dass_dieselbe_zahlung_schon_dasteht(con):
    i = neu(con)
    v = _weg(con, i)
    zweite = neu(con)
    with pytest.raises(Konflikt) as e:
        kbu.zuruecknehmen(con, i, v, None)
    assert e.value.grund == "schon_da" and [z["kontobuchung"] for z in e.value.daten["zeilen"]] == [zweite] and aktive(con) == 1
    kbu.zuruecknehmen(con, i, v, None, trotzdem=True)                          # der Nutzer sagt: eine weitere
    assert aktive(con) == 2 and len(zeilen(con)) == 2


def test_wieder_in_kraft_neben_einer_vom_auszug_bestaetigten(con, auszug):
    auszug("2025-03-01", "2025-03-31", "1", "0.00", [("2025-03-11", "500.00")])
    i = neu(con, trotzdem=True, datum="2025-03-10")
    v = _weg(con, i)
    con.execute("UPDATE kontobuchung SET andere = '[]'")
    con.commit()
    b = neu(con, datum="2025-03-11", trotzdem=True)
    con.execute("UPDATE kontobuchung SET andere = '[]' WHERE id = ?", (b,))
    con.commit()
    db.schreibe(con, lambda c: None)
    assert verlauf(con, b)[-1] == "bestaetigt"
    with pytest.raises(Konflikt) as e:
        kbu.zuruecknehmen(con, i, v, None)
    assert e.value.grund == "schon_da" and e.value.daten["zeilen"][0]["buchungstag"] == "2025-03-11"
    kbu.zuruecknehmen(con, i, v, None, trotzdem=True)
    assert fragen(con) == [] and len(zeilen(con)) == 2                         # nach dem Ja fragt Lotwise nicht noch einmal


def test_wieder_in_kraft_ohne_hinweis_wenn_der_auszug_genau_sie_bestaetigt(con, auszug):
    auszug("2025-04-01", "2025-04-30", "2", "0.00", [])
    i = neu(con)
    v = _weg(con, i)
    auszug("2025-03-01", "2025-03-31", "1", "-500.00", [("2025-03-11", "500.00")])
    kbu.zuruecknehmen(con, i, v, None)
    assert verlauf(con, i)[-1] == "bestaetigt" and len(zeilen(con)) == 1


def test_aendern_auf_eine_schon_vorhandene_zahlung_fragt_auch(con):
    neu(con)
    i = neu(con, betrag=600)
    with pytest.raises(Konflikt) as e:
        kbu.aendern(con, i, {"betrag": 500}, None)
    assert e.value.grund == "schon_da" and kbu.als_api(con, i)["betrag"] == 600.0
    kbu.aendern(con, i, {"betrag": 500}, None, trotzdem=True)
    v = kbu.aendern(con, i, {"notiz": "nur die Notiz"}, None)                  # ohne neuen Tag oder Betrag keine Frage
    kbu.zuruecknehmen(con, i, v, None)

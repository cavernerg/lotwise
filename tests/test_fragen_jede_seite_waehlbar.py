"""Jede Antwort, die ein Mensch auf eine Frage geben kann, gibt es auch: die neue Fassung eines Kontoauszugs, „derselbe Kauf, aber meine
Werte bleiben“, welche von zwei Buchungen von Hand gemeint ist. Je mit Wirkung und Rückweg. Nur erfundene Daten."""
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, bewegungen, depots, kontobuchungen as kbu, offen, pruefliste
from lotwise.kern import buchen
from lotwise.web import routen_bewegungen
from tests import test_einlesen_antworten_eigenschaften as E, test_einlesen_muster as m
from tests.test_einlesen_rueckgaengig import _frage, _wirksam
from tests.test_kontobuchungen import auszug, con, fragen, neu, zeilen  # noqa: F401  (Fixtures)


# --- zwei Fassungen eines Kontoauszugs ---

def _auszug(betrag, wertpapier="-1030.00"):
    us = [m.umsatz("2026-03-05", betrag, "zahlungsverkehr"), m.umsatz("2026-03-13", wertpapier, "kauf", isin=m.ISIN["nord"], stueck="40")]
    e = m.kontoauszug(us)
    alt = 2000.0
    e["auszug"].update(saldo_alt=f"{alt:.2f}", saldo_neu=f"{alt + float(betrag) + float(wertpapier):.2f}")
    return e


def _konto(con):
    return ([tuple(r) for r in con.execute("SELECT buchungstag, betrag_kw FROM kontobewegung ORDER BY buchungstag, id")],
            con.execute("SELECT saldo_neu_kw FROM kontoauszug").fetchone()[0])


def _zwei_auszuege(tmp_path, zweiter):
    con = m.leer(tmp_path / "x.sqlite")
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    E._ein(con, tmp_path, m.abrechnung(), _auszug("-10.00"))
    E._ein(con, tmp_path, zweiter)
    p = _frage(con)
    assert p["unterart"] == "fassung"
    return con, p


def test_neue_fassung_eines_kontoauszugs_gilt_und_geht_zurueck(tmp_path):
    con, p = _zwei_auszuege(tmp_path, _auszug("-20.00"))
    api = pruefliste.als_api(con, p)
    assert {"auszug_neu", "fassung_alt", "weiterer"} <= set(api["antworten"])
    vorher, depot = _konto(con), _wirksam(con)
    assert vorher == ([("2026-03-05", -1000), ("2026-03-13", -103000)], 96000)
    for _ in range(2):                                                  # hin, zurück und noch einmal
        r = antworten.antworten(con, p["id"], "auszug_neu")
        annahme.wartende(con, abschnitt="auto")
        db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))
        assert _konto(con) == ([("2026-03-05", -2000), ("2026-03-13", -103000)], 95000)
        jetzt = _wirksam(con)
        assert (jetzt["buchung"], jetzt["bezug"]) == (depot["buchung"], depot["bezug"]) and _frage(con) is None and offen.offene_vorgaenge(con) == []
        assert not r["neu"] and not r["korrekturen"] and pruefliste.als_api(con, pruefliste.zeile(con, p["id"]))["wieder_oeffenbar"]
        antworten.wieder_oeffnen(con, [p["id"]])
        assert _konto(con) == vorher and _wirksam(con) == depot and _frage(con)["id"] == p["id"]


def test_stelle_im_auszug_oeffnet_die_geltende_fassung(tmp_path):
    con, p = _zwei_auszuege(tmp_path, _auszug("-20.00"))
    orte = lambda: {b["fundstelle"]["dokument_id"] for b in routen_bewegungen.liste(con, {})["bewegungen"]}        # noqa: E731
    alt = orte()
    assert p["dokument_id"] not in alt
    antworten.antworten(con, p["id"], "auszug_neu")
    dok = [r["dok"] for r in con.execute(routen_bewegungen.CSV_SQL.format(wo="1"))]
    assert orte() == set(dok) == {p["dokument_id"]}                                 # dort steht, was jetzt gilt; der alte Auszug nennt andere Beträge
    antworten.wieder_oeffnen(con, [p["id"]])
    assert orte() == alt


def test_vorhandene_fassung_eines_kontoauszugs_behalten(tmp_path):
    con, p = _zwei_auszuege(tmp_path, _auszug("-20.00"))
    vorher = _konto(con)
    antworten.antworten(con, p["id"], "fassung_alt")
    annahme.wartende(con, abschnitt="auto")
    assert _konto(con) == vorher and _frage(con) is None and offen.offene_vorgaenge(con) == []
    antworten.wieder_oeffnen(con, [p["id"]])
    assert _konto(con) == vorher and _frage(con)["id"] == p["id"]


def test_beide_zahlungen_zaehlen(tmp_path):
    """„Beide Zahlungen zählen: −10,00 € und −20,00 €“: Danach stehen beide auf dem Bankkonto; der Satz am Knopf sagt, was mit der späteren
    Zeile geschieht, die in beiden Fassungen steht."""
    con, p = _zwei_auszuege(tmp_path, _auszug("-20.00"))
    antworten.antworten(con, p["id"], "weiterer")
    annahme.wartende(con, abschnitt="auto")
    assert sorted(tuple(r) for r in con.execute("SELECT buchungstag, betrag_kw FROM kontobewegung")) == [("2026-03-05", -2000), ("2026-03-05", -1000), ("2026-03-13", -103000), ("2026-03-13", -103000)]


def test_andere_wertpapierzeile_ist_keine_neue_fassung(tmp_path):
    """An den Zeilen zu Wertpapieren hängen Buchungen: Sind sie verschieden, tauscht Lotwise den Auszug nicht aus."""
    con, p = _zwei_auszuege(tmp_path, _auszug("-10.00", "-1040.00"))
    api = pruefliste.als_api(con, p)
    assert "auszug_neu" not in api["antworten"] and "fassung_alt" in api["antworten"]
    with pytest.raises(buchen.Regelverstoss):
        antworten.antworten(con, p["id"], "auszug_neu")


def test_abweichender_kontostand_ist_auf_beiden_seiten_markiert(tmp_path):
    con, p = _zwei_auszuege(tmp_path, _auszug("-20.00"))
    api = pruefliste.als_api(con, p)
    ab = lambda l: {a["feld"] for a in l if a.get("abweichend")}        # noqa: E731
    assert ab(api["quelle"]["angaben"]) == ab(api["eintrag"]["eintraege"][0]["angaben"]) == {"saldo_neu", "andere_zeile"}


# --- derselbe Kauf, aber die eigenen Werte bleiben ---

def _derselbe(tmp_path, *hand):
    con = m.leer(tmp_path / "x.sqlite")
    ids = [E._hand(con, **h) for h in hand]
    E._ein(con, tmp_path, m.abrechnung())
    p = _frage(con)
    assert p["art"] == "doppelt_verdacht"
    return con, p, ids


def test_derselbe_kauf_mit_den_eigenen_werten_und_zurueck(tmp_path):
    con, p, (bid,) = _derselbe(tmp_path, {"datum": "2026-02-13", "netto": 1000})
    assert "behalten" in pruefliste.als_api(con, p)["antworten"]
    vorher = _wirksam(con)
    for _ in range(2):
        r = antworten.antworten(con, p["id"], "behalten")
        annahme.wartende(con, abschnitt="auto")
        db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))
        assert (buchen.als_api(con, bid)["netto"], buchen.als_api(con, bid)["datum"]) == (1000.0, "2026-02-13")
        assert _wirksam(con)["buchung"] == vorher["buchung"]
        assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 1
        assert buchen.als_api(con, bid)["belege"] == [{"dokument_id": p["dokument_id"], "rolle": "bestaetigung"}]
        assert _frage(con) is None and offen.offene_vorgaenge(con) == [] and not r["korrekturen"]
        antworten.wieder_oeffnen(con, [p["id"]])
        annahme.wartende(con, abschnitt="auto")
        assert _wirksam(con) == vorher and _frage(con)["id"] == p["id"] and buchen.als_api(con, bid)["belege"] == []


def test_behalten_verlangt_die_buchung_wenn_mehrere_passen(tmp_path):
    con, p, ids = _derselbe(tmp_path, {"datum": "2026-03-12", "netto": 1030}, {"datum": "2026-03-13", "netto": 1031})
    with pytest.raises(buchen.Regelverstoss):
        antworten.antworten(con, p["id"], "behalten")
    antworten.antworten(con, p["id"], "behalten", {"buchung_ids": [ids[1]]})
    assert [len(buchen.als_api(con, i)["belege"]) for i in ids] == [0, 1]


@pytest.mark.parametrize("position", [None, 1])
def test_kauf_mit_eigenem_beleg_behaelt_seine_werte(tmp_path, position):
    """Hat die Buchung schon ihren Beleg, ändert ein zweiter sie nicht: Er liegt dabei, und es bleibt keine Frage zurück."""
    con = m.leer(tmp_path / "x.sqlite")
    E._ein(con, tmp_path, m.abrechnung())
    (bid,), dok = con.execute("SELECT id FROM buchung").fetchone(), con.execute("SELECT max(id) FROM dokument").fetchone()[0]
    E._ein(con, tmp_path, m.abrechnung(datum="2026-03-16", endbetrag="1040.00"))
    zweiter = con.execute("SELECT max(id) FROM dokument").fetchone()[0]
    assert zweiter != dok
    pid = db.schreibe(con, lambda c: pruefliste.anlegen(c, "doppelt_verdacht", f"doppelt_verdacht:dok:{zweiter}:0", "Frage", unterart="kandidat",
                                                        dokument_id=zweiter, daten={"kandidaten": [{"buchung_id": bid, "stufe": "passt"}], "position": position}))
    werte = buchen.als_api(con, bid)["netto"]
    assert pruefliste.als_api(con, pruefliste.zeile(con, pid))["eintrag"]["eintraege"][0]["belegt"] is True
    antworten.antworten(con, pid, "behalten")
    assert buchen.als_api(con, bid)["netto"] == werte
    assert {"dokument_id": zweiter, "rolle": "bestaetigung"} in buchen.als_api(con, bid)["belege"]


# --- Kaufpreis aus einem späteren Depotauszug ---

def test_boersenwert_ersetzt_den_kaufpreis_und_geht_zurueck(tmp_path):
    """Es steht schon ein Betrag da. „Börsenwert nehmen“ setzt den Wert vom Tag an seine Stelle, statt nur die Frage zu schließen."""
    con = m.leer(tmp_path / "x.sqlite")
    bid = E._hand(con, art="einlieferung", stueck=10, netto=260, einstand_quelle="marktwert")
    papier = con.execute("SELECT papier_id FROM buchung WHERE id = ?", (bid,)).fetchone()[0]
    pid = db.schreibe(con, lambda c: c.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, buchung_id, papier_id, text)
            VALUES ('einstand_offen', 'pruefen', ?, ?, ?, 'Frage')""", (f"einstand_offen:pruefen:{bid}", bid, papier)).lastrowid)
    vorher = _wirksam(con)
    with pytest.raises(buchen.Konflikt):
        antworten.antworten(con, pid, "marktwert")
    assert _wirksam(con) == vorher
    db.schreibe(con, lambda c: c.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?, '2026-03-13', 'hand', 26.046, 'EUR', 'ok')", (papier,)))
    r = antworten.antworten(con, pid, "marktwert")
    assert (buchen.als_api(con, bid)["netto"], buchen.als_api(con, bid)["einstand_quelle"]) == (260.46, "marktwert") and _frage(con) is None
    antworten.rueckgaengig(con, pid, r["neu"], r["korrekturen"], r["verbunden"])
    assert _wirksam(con) == vorher


# --- eine Zeile im Auszug, zwei Buchungen von Hand ---

def _eine_zeile(con, auszug):  # noqa: F811
    auszug("2025-02-01", "2025-02-28", "2", "0.00", [("2025-02-03", "10.00")])
    a, b = neu(con), neu(con, datum="2025-03-12")
    auszug("2025-03-01", "2025-03-31", "3", "10.00", [("2025-03-11", "500.00")])
    return a, b


def _betraege(con):
    return [z[:3] for z in zeilen(con)]          # ob die Art der Zeile bestätigt ist, bleibt nach dem Zurücknehmen stehen


def _summe(con):
    return sum(z[1] for z in zeilen(con))


@pytest.mark.parametrize("welche", [0, 1])
def test_jede_der_zwei_buchungen_laesst_sich_nennen(con, auszug, welche):  # noqa: F811
    ids = _eine_zeile(con, auszug)
    pid, vorher = fragen(con)[0][0], (fragen(con), _betraege(con))
    angaben = pruefliste.als_api(con, pruefliste.zeile(con, pid))["eintrag"]["eintraege"]
    assert [e["kontobuchung"] for e in angaben] == list(ids)
    assert all(next(a for a in e["angaben"] if a["feld"] == "buchungstag").get("abweichend") for e in angaben)      # 10.03. und 12.03. gegen 11.03.
    r = antworten.antworten(con, pid, "dieselbe", {"kontobuchung": ids[welche]})
    assert r["kontobuchung"]["id"] == ids[welche]
    bestaetigt = [i for i in ids if con.execute("SELECT bewegung_id FROM kontobuchung WHERE id = ?", (i,)).fetchone()[0]]
    assert bestaetigt == [ids[welche]]
    assert [json.loads(p["daten"])["kontobuchung"] for p in con.execute("SELECT daten FROM pruefpunkt WHERE unterart = 'kontobuchung' AND status = 'offen'")] == [ids[1 - welche]]
    kbu.zuruecknehmen(con, ids[welche], r["kontobuchung"]["verlauf"], None, trotzdem=True)
    assert (fragen(con), _betraege(con)) == vorher


def test_keine_davon_laesst_alle_drei_zaehlen_und_geht_ganz_zurueck(con, auszug):  # noqa: F811
    _eine_zeile(con, auszug)
    pid, vorher = fragen(con)[0][0], (fragen(con), _betraege(con))
    r = antworten.antworten(con, pid, "andere")["kontobuchung"]
    assert fragen(con) == [] and _summe(con) == 151000                  # 10 € im Februar, dazu dreimal 500 €
    assert len(r["weitere"]) == 1
    kbu.zuruecknehmen(con, r["id"], r["verlauf"], None, trotzdem=True, weitere=[(w["id"], w["verlauf"]) for w in r["weitere"]])
    assert (fragen(con), _betraege(con)) == vorher


def test_fremde_kontobuchung_wird_abgelehnt(con, auszug):  # noqa: F811
    _eine_zeile(con, auszug)
    fremd = neu(con, datum="2025-06-10", betrag="77.00")
    with pytest.raises(buchen.Regelverstoss):
        antworten.antworten(con, fragen(con)[0][0], "dieselbe", {"kontobuchung": fremd})


# --- woran man eine Buchung erkennt ---

def test_vorschlag_nennt_depot_beleg_und_nummer(tmp_path):
    con = m.leer(tmp_path / "x.sqlite")
    E._ein(con, tmp_path, m.abrechnung())
    ohne = E._hand(con, netto=1030)
    from lotwise.einlesen import vorschlaege
    u = {"buchungstag": "2026-03-13", "betrag": "-1030.00", "stueck": "40"}
    mit = con.execute("SELECT min(id) FROM buchung").fetchone()[0]
    a, b = (vorschlaege._gehoert_zu(con, i, u, "x", betrag="1030.00")["zu"] for i in (mit, ohne))
    assert (a["beleg"], a["datei"], b["beleg"], b["datei"]) == (True, "0.pdf", False, None)
    assert a["depot"] and a["buchung_id"] == mit and b["erstellt"].endswith("Z")


def test_bewegungen_kennt_die_geltende_fassung(tmp_path):
    con, p = _zwei_auszuege(tmp_path, _auszug("-20.00"))
    alt = json.loads(p["daten"])["dokument_id"]
    assert bewegungen.geltend(con, alt)[0] == alt
    antworten.antworten(con, p["id"], "auszug_neu")
    assert bewegungen.geltend(con, alt)[0] == p["dokument_id"]

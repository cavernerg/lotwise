"""`kontofluss` in GET /api/depot: Ein- und Auszahlungen, Guthaben, lückenlose Zeiträume und genau benannte Lücken je Depot.
Die Sollzahlen sind von Hand gerechnet, die Kontoauszüge erfunden."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.ausgabe import depot_json, kontofluss
from lotwise.einlesen import annahme, bewegungen, depots, einordnung, nachtragen
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb
from tests.muster.depot import papier, roh

A, USD, B, GIRO = "9999999 03", "9999999 04", "9999999 08", "9999999 05"


def _auszug(konto, von, bis, nummer, alt, zeilen, waehrung="EUR"):
    """zeilen: [(Tag, Betrag, Art)]; die Art steht im Text und wird nach dem Einlesen von Hand gesetzt."""
    us = []
    for tag, betrag, art in zeilen:
        u = m.umsatz(tag, betrag, "x", vorgang="SEPA Lastschrift")
        u.update(waehrung=waehrung, text=f"Zeile {art}")
        us.append(u)
    e = m.kontoauszug(us, konto=konto, von=von, bis=bis, nummer=nummer)
    neu = float(alt) + sum(float(b) for _, b, _ in zeilen)
    e["auszug"].update(waehrung=waehrung, saldo_alt=alt, saldo_neu=f"{neu:.2f}")
    e["schluessel"]["kontoauszug"] += waehrung
    return e


def _hoch(con, tmp, *extrakte):
    def salz(e):
        return "".join(ch for ch in str(e["auszug"]) if ch.isalnum())
    r = annahme.einreichen(con, [(f"{i}.pdf", m.datei(e, salz=salz(e))) for i, e in enumerate(extrakte)], tmp / "b", lesen=m.lesen)
    assert all(z.get("dokument_id") for z in r["dateien"]), r
    for bid, text in con.execute("SELECT id, text FROM kontobewegung WHERE art_quelle <> 'hand'").fetchall():
        db.schreibe(con, lambda c, bid=bid, text=text: einordnung.von_hand(c, bid, text.split()[1], "Probe"))


def _kurse(con, waehrung, *kurse):
    db.schreibe(con, lambda c: (c.executemany("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES (?,?,?,'ezb')",
                                              [(waehrung, t, k) for t, k in kurse]), bewegungen.eurobetraege_nachfuellen(c)))


def fluss(con):
    return json.loads(depot_json.json_text(depot_json.daten(con, "test", "2026-12-15")))["kontofluss"]


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "d.sqlite")
    c.execute("INSERT OR IGNORE INTO depot(id, name) VALUES ('eigen', 'Eigen')")
    c.execute("INSERT INTO depot(id, name) VALUES ('zwei', 'Zweites')")
    c.execute("DELETE FROM devisenkurs")
    c.commit()
    depots.konto_zuordnen(c, A, "eigen")
    yield c
    c.close()


JAN = lambda konto=A: _auszug(konto, "2026-01-01", "2026-01-31", "1", "0.00",                                # noqa: E731
                              [("2026-01-05", "1000.00", "einzahlung"), ("2026-01-20", "-200.00", "auszahlung"), ("2026-01-30", "1.50", "zins")])
FEB = lambda: _auszug(A, "2026-02-01", "2026-02-28", "2", "801.50", [("2026-02-10", "-5.00", "gebuehr")])    # noqa: E731
MRZ = lambda: _auszug(A, "2026-03-01", "2026-03-31", "3", "796.50", [("2026-03-03", "50.00", "einzahlung")])  # noqa: E731


def test_handrechnung_ein_bankkonto(con, tmp_path):
    _hoch(con, tmp_path, JAN(), FEB())
    assert fluss(con)["eigen"] == {
        "stufen": [["2026-01-05", 1000.0], ["2026-01-20", 800.0]],                     # Zins und Gebühr sind keine Ein- oder Auszahlung
        "guthaben": [["2026-01-05", 1000.0], ["2026-01-20", 800.0], ["2026-01-30", 801.5], ["2026-02-10", 796.5]],
        "guthaben_vor": [0.0], "vollstaendig": [[None, "2026-02-28"]],
        "luecken": [{"konto": "…03", "waehrung": "EUR", "von": "2026-03-01", "bis": None, "grund": "auszug"}], "vorschlaege": []}


def test_fehlender_auszug(con, tmp_path):
    _hoch(con, tmp_path, JAN(), MRZ())
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [[None, "2026-01-31"], ["2026-03-01", "2026-03-31"]] and f["guthaben_vor"] == [0.0, 796.5]
    assert f["luecken"][0] == {"konto": "…03", "waehrung": "EUR", "von": "2026-02-01", "bis": "2026-02-28", "grund": "auszug"}
    assert ["2026-03-03", 846.5] in f["guthaben"]


@pytest.mark.parametrize("alt, nummer, kauf_davor, offen", [
    ("0.00", "1", False, True), ("70.00", "1", False, False), ("0.00", "4", False, False), ("0.00", None, False, False), ("0.00", "1", True, False)])
def test_vor_dem_ersten_auszug(con, tmp_path, alt, nummer, kauf_davor, offen):
    if kauf_davor:
        papier(con, "ZZ0000000011", pid=91)
        roh(con, "kauf", "2025-12-01", papier_id=91, stueck_e6=1_000_000, netto_ct=5000, herkunft="kauf")
        con.commit()
    _hoch(con, tmp_path, _auszug(A, "2026-01-01", "2026-01-31", nummer, alt, [("2026-01-05", "10.00", "einzahlung")]))
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [[None if offen else "2026-01-01", "2026-01-31"]] and f["guthaben_vor"] == [float(alt)]
    davor = {"konto": "…03", "waehrung": "EUR", "von": None, "bis": "2025-12-31", "grund": "auszug"}
    assert (davor in f["luecken"]) is not offen


def test_fremdwaehrung_mit_ezb_kurs(con, tmp_path):
    depots.konto_zuordnen(con, USD, "eigen")
    _hoch(con, tmp_path, JAN(), _auszug(USD, "2026-01-01", "2026-01-31", "1", "0.00",
                                        [("2026-01-06", "100.00", "einzahlung"), ("2026-01-12", "-100.00", "auszahlung")], "USD"))
    f = fluss(con)["eigen"]                                                            # noch kein Devisenkurs: genau benannt
    assert f["vollstaendig"] == [[None, "2026-01-05"], ["2026-01-13", "2026-01-31"]]
    assert {"konto": "…04", "waehrung": "USD", "von": "2026-01-06", "bis": "2026-01-12", "grund": "devisenkurs"} in f["luecken"]
    _kurse(con, "USD", ("2026-01-06", 0.90), ("2026-01-08", 0.80), ("2026-01-12", 0.85))
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [[None, "2026-01-31"]] and not [x for x in f["luecken"] if x["grund"] == "devisenkurs"]
    assert f["stufen"] == [["2026-01-05", 1000.0], ["2026-01-06", 1090.0], ["2026-01-12", 1005.0], ["2026-01-20", 805.0]]
    assert f["guthaben"] == [["2026-01-05", 1000.0], ["2026-01-06", 1090.0], ["2026-01-08", 1080.0], ["2026-01-12", 1000.0],
                             ["2026-01-20", 800.0], ["2026-01-30", 801.5]]              # Kurswechsel am 08.01. bewertet das Guthaben neu


def test_leeres_bankkonto_sperrt_nicht_weiter(con, tmp_path):
    """Ohne Umsatz schreibt die Bank keinen Auszug: ein Bankkonto mit Saldo 0,00 bleibt leer, eines mit Guthaben ist unbekannt."""
    depots.konto_zuordnen(con, B, "eigen")
    _hoch(con, tmp_path, JAN(), FEB(), _auszug(B, "2026-01-01", "2026-01-15", "1", "0.00",
                                                [("2026-01-06", "9.00", "einzahlung"), ("2026-01-07", "-9.00", "auszahlung")]))
    assert fluss(con)["eigen"]["vollstaendig"] == [[None, "2026-02-28"]]
    _hoch(con, tmp_path, _auszug(B, "2026-01-16", "2026-01-31", "2", "0.00", [("2026-01-20", "9.00", "einzahlung")]))
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [[None, "2026-01-31"]]
    assert {"konto": "…08", "waehrung": "EUR", "von": "2026-02-01", "bis": None, "grund": "auszug"} in f["luecken"]


def test_giro_ohne_depot_zaehlt_nie_ausgeblendetes_sperrt(con, tmp_path):
    _hoch(con, tmp_path, JAN())
    vorher = fluss(con)
    _hoch(con, tmp_path, JAN(GIRO))
    assert fluss(con) == vorher
    db.schreibe(con, lambda c: c.execute("UPDATE bankkonto SET umfang = 'aus' WHERE nummer = '999999903'"))
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [] and f["luecken"] == [{"konto": "…03", "waehrung": "EUR", "von": None, "bis": None, "grund": "ausgeblendet"}]


def test_ohne_bankkonto_und_ohne_auszug(con):
    assert fluss(con)["eigen"]["luecken"] == [{"konto": "…03", "waehrung": None, "von": None, "bis": None, "grund": "auszug"}]
    papier(con, "ZZ0000000011", pid=91)
    roh(con, "kauf", "2025-12-01", papier_id=91, depot="zwei", stueck_e6=1_000_000, netto_ct=5000, herkunft="kauf")
    con.commit()
    f = fluss(con)["zwei"]
    assert f["vollstaendig"] == [] and f["luecken"] == [{"konto": None, "waehrung": None, "von": None, "bis": None, "grund": "kein_konto"}]


def test_zwei_depots_umbuchung_hebt_sich_auf(con, tmp_path):
    depots.konto_zuordnen(con, B, "zwei")
    _hoch(con, tmp_path, _auszug(A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "1000.00", "einzahlung"), ("2026-01-10", "-300.00", "umbuchung_depot")]),
          _auszug(B, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-06", "50.00", "einzahlung"), ("2026-01-10", "300.00", "umbuchung_depot")]))
    f = fluss(con)
    assert f["eigen"]["stufen"][-1] == ["2026-01-10", 700.0] and f["zwei"]["stufen"][-1] == ["2026-01-10", 350.0]
    assert f["eigen"]["stufen"][-1][1] + f["zwei"]["stufen"][-1][1] == 1050.0          # nur die beiden Einzahlungen


def test_lieferungen_mit_ihrem_wert(con, tmp_path):
    papier(con, "ZZ0000000011", pid=91)
    roh(con, "einlieferung", "2026-01-10", papier_id=91, stueck_e6=5_000_000, netto_ct=123_450, herkunft="einlieferung", einstand_quelle="eigen")
    roh(con, "auslieferung", "2026-01-25", papier_id=91, stueck_e6=2_000_000, brutto_ct=60_000, netto_ct=60_000)
    con.commit()
    _hoch(con, tmp_path, JAN())
    assert fluss(con)["eigen"]["stufen"] == [["2026-01-05", 1000.0], ["2026-01-10", 2234.5], ["2026-01-20", 2034.5], ["2026-01-25", 1434.5]]


def test_zahlung_unterwegs_zaehlt_ab_dem_tag_der_buchung(con, tmp_path):
    """Verkauf am 30.01., Kontozeile erst am 02.02.: das Geld gehört ab dem 30.01. zum Guthaben, sonst fehlte es am Monatsende."""
    papier(con, "ZZ0000000011", pid=91)
    roh(con, "kauf", "2026-01-06", papier_id=91, stueck_e6=1_000_000, brutto_ct=50_000, netto_ct=50_000, herkunft="kauf")
    vk = roh(con, "verkauf", "2026-01-30", papier_id=91, stueck_e6=1_000_000, brutto_ct=60_000, netto_ct=60_000)
    con.commit()
    _hoch(con, tmp_path, JAN(), _auszug(A, "2026-02-01", "2026-02-28", "2", "801.50", [("2026-02-02", "600.00", "wertpapier")]))
    dok, pos = con.execute("""SELECT f.dokument_id, f.position FROM kontobewegung_fundstelle f JOIN kontobewegung b ON b.id = f.bewegung_id
                              WHERE b.buchungstag = '2026-02-02'""").fetchone()
    con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle, position) VALUES (?,?,'bestaetigung',?)", (vk, dok, pos))
    con.commit()
    g = fluss(con)["eigen"]["guthaben"]
    assert g[-1] == ["2026-01-30", 1401.5] and len(g) == 3


def _echt(con, tmp, *auszuege, waehrung=None):
    """Auszüge [(Bankkonto, von, bis, Nummer, alter Saldo, [(Tag, Betrag, Kategorie, Text)])] mit der Einordnung der App, nichts von Hand."""
    extrakte = []
    for konto, von, bis, nummer, alt, zeilen in auszuege:
        e = _auszug(konto, von, bis, nummer, alt, [(t, b, "x") for t, b, *_ in zeilen], (waehrung or {}).get(konto, "EUR"))
        for u, (_, _, kategorie, text) in zip(e["konto_umsaetze"], zeilen):
            u.update(kategorie=kategorie, text=text)
        extrakte.append(e)
    r = annahme.einreichen(con, [(f"{i}.pdf", m.datei(e, salz="".join(ch for ch in str(e["auszug"]) if ch.isalnum()))) for i, e in enumerate(extrakte)],
                           tmp / "b", lesen=m.lesen)
    assert all(z.get("dokument_id") for z in r["dateien"]), r


def _im_zeitraum(f, von, bis):
    """(Guthaben zu Beginn, netto eingezahlt, Guthaben am Ende) eines Depots oder None, wenn der Zeitraum nicht belegt ist."""
    for i, (a, b) in enumerate(f["vollstaendig"]):
        if (a or "") <= von and bis <= (b or "9999"):
            davor = [g for t, g in f["guthaben"] if (a or "") <= t < von]
            am_ende = [g for t, g in f["guthaben"] if (a or "") <= t <= bis]
            stand = lambda grenze: ([0.0] + [s for t, s in f["stufen"] if t < grenze])[-1]                 # noqa: E731
            beginn = davor[-1] if davor else f["guthaben_vor"][i]
            return beginn, round(stand(bis + "~") - stand(von), 2), am_ende[-1] if am_ende else f["guthaben_vor"][i]
    return None


NACH_B, VON_A = f"Erika IBAN {kb.iban(B)}", f"Erika IBAN {kb.iban(A)}"
ZV = "zahlungsverkehr"


@pytest.mark.parametrize("text_a, text_b", [(NACH_B, "Erika Mustermann"), ("Erika Mustermann", VON_A), (NACH_B, VON_A)])
def test_umbuchung_nur_auf_einer_seite_erkannt(con, tmp_path, text_a, text_b):
    """20.000 kommen auf A an, 10.000 gehen weiter auf B desselben Depots: netto 20.000, Gewinn 20.000 − 0 − 20.000 = 0."""
    depots.konto_zuordnen(con, B, "eigen")
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "20000.00", ZV, "Lohn"), ("2026-01-12", "-10000.00", ZV, text_a)]),
          (B, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-13", "10000.00", ZV, text_b)]))
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2026-01-01", "2026-01-31") == (0.0, 20000.0, 20000.0) and f["stufen"] == [["2026-01-05", 20000.0]]
    assert f["guthaben"] == [["2026-01-05", 20000.0]]                                    # auch unterwegs (12. auf 13.01.) fehlt nichts
    assert [tuple(r) for r in con.execute("SELECT art, art_quelle FROM kontobewegung ORDER BY buchungstag")] == [
        ("einzahlung", "vorschlag"), ("umbuchung", "bank"), ("umbuchung", "bank")]


@pytest.mark.parametrize("text_b", ["Erika Mustermann", VON_A])
def test_umbuchung_ueber_den_jahreswechsel(con, tmp_path, text_b):
    """10.000 verlassen A am 31.12.2025 und kommen am 02.01.2026 auf B an. 2025: 20.000 − 0 − 20.000 = 0; 2026: 20.000 − 20.000 − 0 = 0."""
    depots.konto_zuordnen(con, B, "eigen")
    dez = (A, "2025-12-01", "2025-12-31", "1", "0.00", [("2025-12-05", "20000.00", ZV, "Lohn"), ("2025-12-31", "-10000.00", ZV, NACH_B)])
    _echt(con, tmp_path, dez, (A, "2026-01-01", "2026-01-31", "1", "10000.00", []),
          (B, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-02", "10000.00", ZV, text_b)]))
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2025-01-01", "2025-12-31") == (0.0, 20000.0, 20000.0)
    assert _im_zeitraum(f, "2026-01-01", "2026-01-31") == (20000.0, 0.0, 20000.0)


def test_umbuchung_zwischen_depots_ueber_den_jahreswechsel(con, tmp_path):
    """Beide Depots zählen sie am selben Tag: zusammen ist 2025 netto 20.000 und nicht 10.000, 2026 netto 0; je Depot bleibt sie Aus- und Eingang."""
    depots.konto_zuordnen(con, B, "zwei")
    _echt(con, tmp_path, (A, "2025-12-01", "2025-12-31", "1", "0.00", [("2025-12-05", "20000.00", ZV, "Lohn"), ("2025-12-31", "-10000.00", ZV, NACH_B)]),
          (B, "2025-12-01", "2025-12-31", "1", "0.00", []), (A, "2026-01-01", "2026-01-31", "2", "10000.00", []),
          (B, "2026-01-01", "2026-01-31", "2", "0.00", [("2026-01-02", "10000.00", ZV, "Erika Mustermann")]))
    f = fluss(con)
    assert _im_zeitraum(f["eigen"], "2025-01-01", "2025-12-31") == (0.0, 10000.0, 10000.0)
    assert _im_zeitraum(f["zwei"], "2025-01-01", "2025-12-31") == (0.0, 10000.0, 10000.0)
    assert [_im_zeitraum(f[d], "2026-01-01", "2026-01-31") for d in ("eigen", "zwei")] == [(10000.0, 0.0, 10000.0)] * 2


@pytest.mark.parametrize("auf_b", [
    [],                                                                                  # keine Gegenbuchung
    [("2026-01-13", "10000.00", ZV, "Erika Mustermann"), ("2026-01-14", "10000.00", ZV, "Lohn")],       # zwei kommen in Frage
    [("2026-01-13", "9999.00", ZV, "Erika Mustermann")]])                                # anderer Betrag
def test_umbuchung_ohne_sichere_gegenseite_ist_nicht_belegt(con, tmp_path, auf_b):
    depots.konto_zuordnen(con, B, "eigen")
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "20000.00", ZV, "Lohn"), ("2026-01-12", "-10000.00", ZV, NACH_B)]),
          (B, "2026-01-01", "2026-01-31", "1", "0.00", auf_b))
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2026-01-01", "2026-01-31") is None
    assert {"konto": "…03", "waehrung": "EUR", "von": "2026-01-12", "bis": "2026-01-19", "grund": "umbuchung"} in f["luecken"]
    assert _im_zeitraum(f, "2026-01-01", "2026-01-11") == (0.0, 20000.0, 20000.0)        # davor gilt die Zahl weiter


def test_gleiche_umbuchungen_gehoeren_der_reihe_nach_zusammen(con, tmp_path):
    depots.konto_zuordnen(con, B, "eigen")
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "900.00", ZV, "Lohn"), ("2026-01-12", "-100.00", ZV, NACH_B), ("2026-01-14", "-100.00", ZV, NACH_B)]),
          (B, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-13", "100.00", ZV, "Erika"), ("2026-01-15", "100.00", ZV, "Erika")]))
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2026-01-01", "2026-01-31") == (0.0, 900.0, 900.0) and f["guthaben"] == [["2026-01-05", 900.0]]


def test_von_hand_gewaehlte_einzahlung_bleibt_und_sperrt(con, tmp_path):
    """Sagt der Nutzer „Einzahlung“, während die andere Seite eine Umbuchung nennt, widersprechen sich die Angaben: keine genaue Zahl."""
    depots.konto_zuordnen(con, B, "eigen")
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "20000.00", ZV, "Lohn"), ("2026-01-12", "-10000.00", ZV, NACH_B)]),
          (B, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-13", "10000.00", ZV, "Erika")]))
    bid = con.execute("SELECT id FROM kontobewegung WHERE buchungstag = '2026-01-13'").fetchone()[0]
    db.schreibe(con, lambda c: einordnung.von_hand(c, bid, "einzahlung", None))
    assert con.execute("SELECT art FROM kontobewegung WHERE id = ?", (bid,)).fetchone()[0] == "einzahlung"
    assert _im_zeitraum(fluss(con)["eigen"], "2026-01-01", "2026-01-31") is None


def _buchung(con, art, tag, cent, zeile=None, **k):
    """Buchung mit Netto in Cent; zeile: Buchungstag der Kontozeile, die sie belegt."""
    if not con.execute("SELECT 1 FROM papier WHERE id = 91").fetchone():
        papier(con, "ZZ0000000011", pid=91)
    bid = roh(con, art, tag, papier_id=91, stueck_e6=1_000_000, brutto_ct=cent, netto_ct=cent, **({"herkunft": "kauf"} if art == "kauf" else {}), **k)
    if zeile:
        con.execute("""INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle, position) SELECT ?, f.dokument_id, 'bestaetigung', f.position
                       FROM kontobewegung_fundstelle f JOIN kontobewegung b ON b.id = f.bewegung_id WHERE b.buchungstag = ? LIMIT 1""", (bid, zeile))
    con.commit()
    return bid


def test_kauf_vor_dem_naechsten_auszug_ist_kein_gewinn(con, tmp_path):
    """20.000 eingezahlt, am 30.12. für 8.000 gekauft, die Bank bucht am 02.01.; der Januarauszug fehlt noch. Mit dem Guthaben von 20.000
    zeigte 2025 einen Gewinn von 8.000 + 20.000 − 20.000 = 8.000. Der Zeitraum ist erst mit dem Januarauszug belegt: 8.000 + 12.000 − 20.000 = 0."""
    dez = (A, "2025-12-01", "2025-12-31", "1", "0.00", [("2025-12-05", "20000.00", ZV, "Lohn")])
    _echt(con, tmp_path, dez)
    bid = _buchung(con, "kauf", "2025-12-30", 800_000)
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2025-01-01", "2025-12-31") is None and _im_zeitraum(f, "2025-01-01", "2025-12-29") == (0.0, 20000.0, 20000.0)
    assert {"konto": None, "waehrung": None, "von": "2025-12-30", "bis": "2026-01-06", "grund": "buchung", "anzahl": 1} in f["luecken"]
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "2", "20000.00", [("2026-01-02", "-8000.00", "kauf", "WERTPAPIER-KAUF")]))
    con.execute("DELETE FROM beleg_bezug WHERE position IS NOT NULL")
    con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle, position) SELECT ?, max(dokument_id), 'bestaetigung', 1 FROM kontobewegung_fundstelle", (bid,))
    con.commit()
    f = fluss(con)["eigen"]
    beginn, netto, ende = _im_zeitraum(f, "2025-01-01", "2025-12-31")
    assert (beginn, netto, ende) == (0.0, 20000.0, 12000.0) and 8000.0 + ende - beginn - netto == 0.0
    beginn, netto, ende = _im_zeitraum(f, "2026-01-01", "2026-01-31")
    assert (beginn, netto, ende) == (12000.0, 0.0, 12000.0)


@pytest.mark.parametrize("art, cent", [("verkauf", 60_000), ("dividende", 1_000)])
def test_erloes_und_ertrag_vor_dem_naechsten_auszug(con, tmp_path, art, cent):
    """Umgekehrt: Papier weg oder Ertrag gebucht, das Geld noch auf keinem Auszug."""
    _echt(con, tmp_path, (A, "2025-12-01", "2025-12-31", "1", "0.00", [("2025-12-05", "20000.00", ZV, "Lohn"), ("2025-12-08", "-500.00", "sonst", "Kauf")]))
    _buchung(con, "kauf", "2025-12-08", 50_000, zeile="2025-12-08")
    assert _im_zeitraum(fluss(con)["eigen"], "2025-01-01", "2025-12-31") == (0.0, 20000.0, 19500.0)
    _buchung(con, art, "2025-12-29", cent)
    assert _im_zeitraum(fluss(con)["eigen"], "2025-01-01", "2025-12-31") is None


def test_buchung_ohne_zahlung_mitten_im_auszug(con, tmp_path):
    """Auch mitten im belegten Zeitraum erschiene ein Kauf, den kein Bankkonto dieses Depots bezahlt hat, als Gewinn."""
    _hoch(con, tmp_path, JAN(), FEB(), MRZ())
    _buchung(con, "kauf", "2026-02-10", 50_000)
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2026-01-01", "2026-03-31") is None and _im_zeitraum(f, "2026-03-01", "2026-03-31") == (796.5, 50.0, 846.5)


def test_wertpapierzeile_ohne_buchung(con, tmp_path):
    """Bezahlt, aber noch nicht gebucht: das Geld ist weg, das Papier fehlt im Depotwert; ein Verlust wäre so falsch wie ein Gewinn."""
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "20000.00", ZV, "Lohn"), ("2026-01-12", "-8000.00", "kauf", "WERTPAPIER-KAUF")]))
    con.execute("DELETE FROM beleg_bezug WHERE position IS NOT NULL")
    con.commit()
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2026-01-01", "2026-01-31") is None and _im_zeitraum(f, "2026-01-13", "2026-01-31") == (12000.0, 0.0, 12000.0)
    assert {"konto": "…03", "waehrung": "EUR", "von": "2026-01-12", "bis": "2026-01-12", "grund": "zeile"} in f["luecken"]


def test_nummer_eins_im_neuen_jahr_beweist_keinen_anfang(con, tmp_path):
    """Von B fehlen alle Auszüge für 2025, der erste vorhandene ist Nr. 1/2026 mit 0,00. A nennt für 2025 eine Umbuchung von 5.000 nach B:
    B war nicht leer, 2025 ist nicht belegt (sonst: 15.000 − 0 − 20.000 = 5.000 Verlust)."""
    depots.konto_zuordnen(con, B, "eigen")
    _echt(con, tmp_path, (A, "2025-06-01", "2025-06-30", "1", "0.00", [("2025-06-02", "20000.00", ZV, "Lohn"), ("2025-06-10", "-5000.00", ZV, NACH_B)]),
          (A, "2025-07-01", "2026-01-31", "2", "15000.00", []), (B, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "9.00", ZV, "Lohn")]))
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2025-01-01", "2025-12-31") is None and _im_zeitraum(f, "2025-08-01", "2025-12-31") is None
    assert {"konto": "…08", "waehrung": "EUR", "von": None, "bis": "2025-12-31", "grund": "auszug"} in f["luecken"]
    assert _im_zeitraum(f, "2026-01-01", "2026-01-31") == (15000.0, 9.0, 15009.0)


def test_leeres_bankkonto_das_spaeter_genannt_wird(con, tmp_path):
    """Dasselbe am Ende: B endete bei 0,00, A nennt danach eine Umbuchung nach B. Ab da fehlen die Auszüge von B."""
    depots.konto_zuordnen(con, B, "eigen")
    _echt(con, tmp_path, (B, "2026-01-01", "2026-01-31", "1", "0.00", []), (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "900.00", ZV, "Lohn")]),
          (A, "2026-02-01", "2026-04-30", "2", "900.00", [("2026-03-10", "-100.00", ZV, NACH_B)]))
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [[None, "2026-01-31"]]
    assert {"konto": "…08", "waehrung": "EUR", "von": "2026-02-01", "bis": None, "grund": "auszug"} in f["luecken"]


def test_abrechnung_nennt_das_bankkonto_vor_seinem_ersten_auszug(con, tmp_path):
    """Eine Abrechnung von 2025 zahlt über B; der erste Auszug von B ist Nr. 1/2026. Vorher war B also nicht leer."""
    depots.konto_zuordnen(con, B, "eigen")
    _echt(con, tmp_path, (A, "2025-01-01", "2026-01-31", "1", "0.00", []), (B, "2026-01-01", "2026-01-31", "1", "0.00", []))
    assert fluss(con)["eigen"]["vollstaendig"] == [[None, "2026-01-31"]]
    bid = _buchung(con, "dividende", "2025-03-10", 1_000)
    con.execute("INSERT INTO dokument(id, sha256, dateiname, pfad, quelle, zustand) VALUES (900, ?, 'a.pdf', 'x/900', 'upload', 'gebucht')", ("9" * 64,))
    con.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (900, 'probe', '1', ?)", (json.dumps({"vorgaenge": [{"buchungskonto": B}]}),))
    con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle) VALUES (?, 900, 'haupt')", (bid,))
    con.commit()
    assert fluss(con)["eigen"]["vollstaendig"] == [["2026-01-01", "2026-01-31"]]


def test_zinsen_entgelte_und_steuererstattung_sind_keine_einzahlung(con, tmp_path):
    """1.000 eingezahlt, + 12,00 Zinsen − 7,50 Depotentgelt − 2,50 Kontoentgelt + 30,00 Steuererstattung = 1.032,00 Guthaben.
    Gewinn 1.032 − 0 − 1.000 = 32,00 = 12 − 7,50 − 2,50 + 30."""
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [
        ("2026-01-05", "1000.00", ZV, "Lohn"), ("2026-01-10", "12.00", "abschluss", "Saldo der Abschlussposten"), ("2026-01-11", "-7.50", "depotentgelt", "Depot"),
        ("2026-01-12", "-2.50", "kontoentgelt", "Konto"), ("2026-01-13", "30.00", "steuererstattung_sonst", "Steuer")]))
    f = fluss(con)["eigen"]
    beginn, netto, ende = _im_zeitraum(f, "2026-01-01", "2026-01-31")
    assert (beginn, netto, ende) == (0.0, 1000.0, 1032.0) and ende - beginn - netto == 12 - 7.5 - 2.5 + 30


def test_fremdwaehrungskonto_im_selben_depot(con, tmp_path):
    """2.000 € eingezahlt, 1.000 $ für 950 € gekauft (EZB-Kurs 0,94, also 940 €), 50 $ Zinsen (Kurs 0,90: 45 €). Ende: 1.050 € + 1.050 $ · 0,90 =
    1.050 + 945 = 1.995. Gewinn 1.995 − 0 − 2.000 = −5 = −10 (Kurs der Bank) + 45 (Zinsen) − 40 (1.000 $ fallen von 0,94 auf 0,90)."""
    depots.konto_zuordnen(con, USD, "eigen")
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "2000.00", ZV, "Lohn"), ("2026-01-09", "-950.00", "devisen", "Kauf USD 1.000,00 zu Lasten")]),
          (USD, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-09", "1000.00", "devisen", "Kauf USD 1.000,00 zu Gunsten"),
                                                          ("2026-01-30", "50.00", "abschluss", "Saldo der Abschlussposten")]), waehrung={USD: "USD"})
    _kurse(con, "USD", ("2026-01-08", 0.94), ("2026-01-30", 0.90))
    f = fluss(con)["eigen"]
    beginn, netto, ende = _im_zeitraum(f, "2026-01-01", "2026-01-31")
    assert (beginn, netto, ende) == (0.0, 2000.0, 1995.0) and ende - beginn - netto == -10 + 45 - 40


def test_kauf_am_letzten_tag_des_zeitraums(con, tmp_path):
    """20.000 eingezahlt, Kauf für 8.000 am 31.12.2025, Kontozeile am 02.01.2026, beide Auszüge da. Kurs am 31.12. gleich dem Kaufkurs.
    2025: 8.000 + 12.000 − 0 − 20.000 = 0; 2026 beginnt mit 8.000 + 12.000 und endet damit: 0."""
    _echt(con, tmp_path, (A, "2025-12-01", "2025-12-31", "1", "0.00", [("2025-12-05", "20000.00", ZV, "Lohn")]),
          (A, "2026-01-01", "2026-01-31", "1", "20000.00", [("2026-01-02", "-8000.00", "sonst", "Kauf")]))
    _buchung(con, "kauf", "2025-12-31", 800_000, zeile="2026-01-02")
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2025-01-01", "2025-12-31") == (0.0, 20000.0, 12000.0)
    assert _im_zeitraum(f, "2026-01-01", "2026-01-31") == (12000.0, 0.0, 12000.0)


def test_auszug_ohne_seine_zeilen_ist_eine_luecke(con, tmp_path, monkeypatch):
    """Erfassen gescheitert: die Kette kennt den Auszug, aber nicht seine Zeilen."""
    _hoch(con, tmp_path, JAN(), FEB(), MRZ())
    [dok] = con.execute("SELECT dokument_id FROM kontoauszug WHERE von = '2026-02-01'").fetchone()
    monkeypatch.setattr(kontofluss.bewegungen, "nicht_erfasst", lambda c: [
        {"dokument_id": dok, "grund": "fehler", "nummer": "999999903", "waehrung": "EUR", "von": "2026-02-01", "bis": "2026-02-28"}])
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [[None, "2026-01-31"], ["2026-03-01", "2026-03-31"]] and f["guthaben_vor"] == [0.0, 796.5]
    assert {"konto": "…03", "waehrung": "EUR", "von": "2026-02-01", "bis": "2026-02-28", "grund": "nicht_erfasst"} in f["luecken"]


def test_fehler_laesst_das_depot_nicht_ausfallen(con, monkeypatch, caplog):
    def kaputt(*_):
        raise ValueError("Verwendungszweck Geheim")
    monkeypatch.setattr(kontofluss, "kontofluss", kaputt)
    with caplog.at_level(logging.ERROR):
        assert fluss(con) == {}
    assert "ValueError" in caplog.text and "Geheim" not in caplog.text


@pytest.fixture(scope="module")
def muster(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("fluss")
    con = m.leer(tmp / "depot.sqlite")
    con.execute("DELETE FROM devisenkurs")
    con.executemany("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD',?,?,'ezb')", [("2025-04-07", 0.95), ("2026-03-09", 0.90)])
    con.commit()
    erw = kb.einrichten(con, tmp / "belege", gross=True)
    nachtragen.anstossen(con)
    nachtragen.lauf(con)
    yield con, erw
    con.close()


def test_muster(muster):
    con, erw = muster
    con.execute("SAVEPOINT nur_die_kleinen")                                            # das große Bankkonto …09 gehört sonst dazu
    try:
        con.execute("UPDATE einstellung SET wert = json_remove(wert, '$.999999909') WHERE schluessel = 'verrechnungskonten'")
        f = fluss_im(con)["eigen"]
    finally:
        con.execute("ROLLBACK TO nur_die_kleinen")
        con.execute("RELEASE nur_die_kleinen")
    assert f["stufen"][-1][1] == erw["netto"]["eigen"]["gesamt"] / 100
    je = dict(f["stufen"])
    assert je["2025-04-15"] == 5850.0 and je["2025-05-20"] == 7084.5                    # Handrechnung; danach die Einlieferung
    assert f["stufen"][-1][1] - je["2025-12-20"] == erw["netto"]["eigen"]["2026"] / 100
    # der Kauf vom 10.06.2025 steht auf keinem Auszug: seine Tage sind nicht belegt
    assert f["vollstaendig"] == [[None, "2025-04-30"], ["2025-06-01", "2025-06-09"], ["2025-06-18", "2026-02-28"]]
    # …03: 6000 − 12,34 − 500 − 1030,51 − 200 + 750 − 950 − 200 = 3857,15; …04: 1000 USD zu 0,95
    assert [e for t, e in f["guthaben"] if t <= "2025-04-30"][-1] == 4807.15
    assert [(x["konto"], x["waehrung"], x["von"], x["bis"], x["grund"]) for x in f["luecken"]] == [
        ("…03", "EUR", "2025-05-01", "2025-05-31", "auszug"), ("…03", "EUR", "2026-03-01", "2026-03-31", "unsicher"),
        ("…03", "EUR", "2026-04-01", "2026-04-30", "nicht_erfasst"),
        ("…03", "EUR", "2026-05-01", None, "auszug"), ("…04", "USD", "2026-04-01", None, "auszug"),
        (None, None, "2025-06-10", "2025-06-17", "buchung")]
    assert sum(n for _, n in f["vorschlaege"]) == con.execute(
        """SELECT count(*) FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto
           WHERE k.nummer IN ('999999903','999999904') AND b.art_quelle = 'vorschlag'""").fetchone()[0] > 0


def fluss_im(con):
    from lotwise.kern.ableitung import ableiten
    return kontofluss.kontofluss(con, ableiten(con, None).tranchen)


def test_grosses_konto_klein_und_ohne_texte(muster):
    con, erw = muster
    f = fluss_im(con)
    assert f["eigen"]["guthaben"][0][0] < "1990-02-01" and f["eigen"]["vollstaendig"][0][0] == "1990-01-01"
    text = json.dumps(f, separators=(",", ":"), ensure_ascii=False)
    tage = con.execute("SELECT count(DISTINCT buchungstag) FROM kontobewegung").fetchone()[0]
    assert con.execute("SELECT count(*) FROM kontobewegung").fetchone()[0] > 15_000
    eintraege = sum(len(f["eigen"][k]) for k in ("stufen", "guthaben", "vorschlaege"))
    assert eintraege <= 3 * tage + 20 and len(text) < 25 * eintraege                     # höchstens je Tag, nie je Zeile
    for geheim in [*erw["gegenparteien"], *erw["texte"], *erw["iban"].values(), "9999999", "999999903"]:
        assert geheim not in text


def test_etag_aendert_sich_nach_bestaetigen(tmp_path):
    env = ms.umgebung(tmp_path, basis_url="https://depot.muster.test")
    con = db.oeffnen(ms.datenbank(env))
    kb.einrichten(con, tmp_path / "belege")
    with TestClient(ms.app(env), base_url="https://depot.muster.test", headers=ms.kopfzeilen(env)) as c:
        a = c.get("/api/depot")
        n = sum(x for _, x in a.json()["kontofluss"]["eigen"]["vorschlaege"])
        ids = [r[0] for r in con.execute("""SELECT b.id FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto
                                            WHERE k.nummer = '999999903' AND art_quelle = 'vorschlag'""")]
        assert ids and c.post("/api/bewegungen/bestaetigen", json={"ids": ids}).status_code == 200
        b = c.get("/api/depot", headers={"If-None-Match": a.headers["etag"]})
        assert b.status_code == 200 and b.headers["etag"] != a.headers["etag"]
        assert sum(x for _, x in b.json()["kontofluss"]["eigen"]["vorschlaege"]) == n - len(ids)
    con.close()


def test_kauf_vom_bankkonto_eines_anderen_depots(con, tmp_path):
    """Das Bankkonto von „eigen“ bezahlt am 14.01. einen Kauf für 8.000, der am 12.01. in „zwei“ gebucht ist. Für „zwei“ sind das 8.000
    Einzahlung (Papier 8.000 + Guthaben 1.000 − netto 9.000 = 0), für „eigen“ 8.000 Auszahlung (Guthaben 12.000 − netto 12.000 = 0; ohne sie
    stünden dort 8.000 Verlust), zusammen 20.000 + 1.000 = 21.000 eingezahlt."""
    depots.konto_zuordnen(con, B, "zwei")
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "20000.00", ZV, "Lohn"), ("2026-01-14", "-8000.00", "kauf", "WERTPAPIER-KAUF")]),
          (B, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "1000.00", ZV, "Lohn")]))
    con.execute("DELETE FROM beleg_bezug WHERE position IS NOT NULL")
    _buchung(con, "kauf", "2026-01-12", 800_000, zeile="2026-01-14", depot="zwei")
    f = fluss(con)
    assert _im_zeitraum(f["zwei"], "2026-01-01", "2026-01-31") == (0.0, 9000.0, 1000.0)
    assert _im_zeitraum(f["eigen"], "2026-01-01", "2026-01-31") == (0.0, 12000.0, 12000.0)
    assert _im_zeitraum(f["zwei"], "2026-01-01", "2026-01-12") == (0.0, 9000.0, 1000.0)               # beide am Tag der Buchung
    assert _im_zeitraum(f["eigen"], "2026-01-01", "2026-01-12") == (0.0, 12000.0, 12000.0)


def test_ertrag_auf_einem_bankkonto_ohne_depot(con, tmp_path):
    """Die Dividende (30) geht auf ein Bankkonto ohne Depot: für das Depot eine Auszahlung, 1.000 − 30 = 970 netto, 30 Gewinn (Guthaben 1.000)."""
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "1000.00", ZV, "Lohn")]),
          (GIRO, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-15", "30.00", "ertrag", "ERTRAG")]))
    con.execute("DELETE FROM beleg_bezug WHERE position IS NOT NULL")
    _buchung(con, "dividende", "2026-01-15", 3_000, zeile="2026-01-15")
    f = fluss(con)["eigen"]
    assert _im_zeitraum(f, "2026-01-01", "2026-01-31") == (0.0, 970.0, 1000.0) and not [x for x in f["luecken"] if x["grund"] == "buchung"]


def test_eine_zahlung_fuer_buchungen_zweier_depots_bleibt_offen(con, tmp_path):
    """Welcher Teil der Zeile zu welchem Depot gehört, sagt sie nicht: beide Depots bleiben an diesen Tagen geschätzt."""
    depots.konto_zuordnen(con, B, "zwei")
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "20000.00", ZV, "Lohn"), ("2026-01-14", "-8000.00", "kauf", "WERTPAPIER-KAUF")]),
          (B, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "1000.00", ZV, "Lohn")]))
    con.execute("DELETE FROM beleg_bezug WHERE position IS NOT NULL")
    _buchung(con, "kauf", "2026-01-14", 500_000, zeile="2026-01-14")
    _buchung(con, "kauf", "2026-01-14", 300_000, zeile="2026-01-14", depot="zwei")
    f = fluss(con)
    assert all(_im_zeitraum(f[d], "2026-01-01", "2026-01-31") is None for d in ("eigen", "zwei"))


def test_buchung_und_ihr_storno_ohne_kontozeile_sperren_nicht(con, tmp_path):
    """Storniert, bevor Geld floss: beide heben sich auf, es fehlt keine Zahlung."""
    _hoch(con, tmp_path, JAN())
    bid = _buchung(con, "dividende", "2026-01-15", 3_000)
    assert [x["anzahl"] for x in fluss(con)["eigen"]["luecken"] if x["grund"] == "buchung"] == [1]
    _buchung(con, "dividende", "2026-01-16", -3_000, storno_von=bid)
    assert not [x for x in fluss(con)["eigen"]["luecken"] if x["grund"] == "buchung"]


def test_buchung_ohne_beleg_findet_ihre_zahlung_ueber_das_einlesen(con, tmp_path):
    """Buchungen ohne Beleg (von Hand, ebenso aus einer Importdatei): Eine Ausschüttung in Dollar mit 10,00 USD zu 0,90 findet ihre Zeile auf dem
    Dollarkonto, ein Kauf seine Zeile auf dem Eurokonto. Nur die Dividende von 200,00 ohne Zeile bleibt offen (läge sie näher am Betrag, wäre die Zeile nicht eindeutig)."""
    _kurse(con, "USD", ("2026-01-15", 0.9))
    papier(con, "ZZ0000000011", pid=91)
    depots.konto_zuordnen(con, USD, "eigen")
    fest = {"papier_id": 91, "quelle": "hand"}
    roh(con, "kauf", "2026-01-12", stueck_e6=1_000_000, brutto_ct=50_000, netto_ct=50_000, **fest)
    roh(con, "ausschuettung", "2026-01-15", brutto_ct=900, netto_ct=900, waehrung_fw="USD", betrag_fw_brutto=1000, betrag_fw_netto=1000, **fest)
    roh(con, "dividende", "2026-01-20", brutto_ct=20_000, netto_ct=20_000, **fest)
    con.commit()
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-05", "1000.00", ZV, "Lohn"), ("2026-01-14", "-500.00", "kauf", "WERTPAPIER-KAUF")]),
          (USD, "2026-01-01", "2026-01-31", "1", "0.00", [("2026-01-16", "10.00", "ertrag", "ERTRAG")]), waehrung={USD: "USD"})
    assert [(x["von"], x["anzahl"]) for x in fluss(con)["eigen"]["luecken"] if x["grund"] == "buchung"] == [("2026-01-20", 1)]


def test_luecke_nennt_die_zahl_der_buchungen_und_die_offenen_enden(con, tmp_path):
    """Zwei Buchungen am selben Tag sind eine Lücke mit Anzahl 2. „auszug“ steht auch für die Zeit vor dem ersten Auszug (hier Nummer 4) und nach
    dem letzten, obwohl die Saldenkette dazwischen lückenlos ist."""
    _echt(con, tmp_path, (A, "2026-01-01", "2026-01-31", "4", "500.00", [("2026-01-05", "1000.00", ZV, "Lohn")]))
    _buchung(con, "dividende", "2026-01-15", 3_000)
    _buchung(con, "dividende", "2026-01-15", 4_000)
    luecken = fluss(con)["eigen"]["luecken"]
    assert [(x["von"], x["bis"], x["grund"], x.get("anzahl")) for x in luecken] == [
        (None, "2025-12-31", "auszug", None), ("2026-02-01", None, "auszug", None), ("2026-01-15", "2026-01-22", "buchung", 2)]

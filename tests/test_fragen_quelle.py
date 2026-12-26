"""Jede offene Frage nennt beim Lesen, was in ihrer Quelle steht und was eingetragen ist, auch wenn sie längst gespeichert ist;
Tag, Betrag und Kaufpreis lassen sich selbst nennen, geprüft und mit Rückweg wie jede andere Antwort."""
import datetime as dt
import json
import re

import pytest

from lotwise import db
from lotwise.einlesen import antworten, pruefliste, quelle
from lotwise.kern import buchen
from tests import fragen_muster as F
from tests.muster import depot as muster_depot

TYPEN = {"text", "tag", "stueck", "betrag", "kurs", "art", "anzahl"}
QUELLEN = {"beleg", "kontoauszug", "depotauszug", "import", "hand", "kurse", "altes_depot", "unbekannt"}


@pytest.fixture(scope="module")
def bestand(tmp_path_factory):
    pfad = tmp_path_factory.mktemp("fragen") / "depot.sqlite"
    muster_depot.bauen(pfad)
    return pfad


@pytest.fixture
def frage(bestand):
    """Eine Frage aus dem Muster: (Verbindung, ID); danach ist der Bestand wieder wie vorher."""
    offen = []

    def lege(name):
        fall = F.je_fall(bestand, [name], bilder=False)
        _, pid = next(fall)
        con = db.oeffnen(bestand)
        offen.append((con, fall))
        return con, pid
    yield lege
    for con, fall in offen:
        con.close()
        fall.close()


def _lies(con, pid):
    return pruefliste.als_api(con, pruefliste.zeile(con, pid))


def _werte(angaben):
    return {a["feld"]: a["wert"] for a in angaben}


def test_jede_frage_nennt_quelle_und_eintrag(bestand):
    """Die Fragen liegen mit dem kleinsten Datenumfang in der Tabelle: alles Weitere entsteht beim Lesen."""
    for name, pid in F.je_fall(bestand, bilder=False):
        con = db.oeffnen(bestand)
        try:
            p, roh = _lies(con, pid), con.execute("SELECT daten FROM pruefpunkt WHERE id = ?", (pid,)).fetchone()[0]
        finally:
            con.close()
        assert '"quelle": {' not in (roh or "") and "eintrag" not in (roh or ""), name
        q, e = p["quelle"], p["eintrag"]
        assert q["art"] in QUELLEN and q["angaben"], name
        assert any(a["wert"] is not None for a in q["angaben"]) or name == "unbekanntes_layout", name
        for a in [*q["angaben"], *(a for x in e["eintraege"] for a in x["angaben"])]:
            assert a["typ"] in TYPEN and a["feld"], (name, a)
            assert a["wert"] or a.get("grund"), (name, a)                  # nie eine leere Stelle ohne Begründung
        assert all(x["angaben"] for x in e["eintraege"]), name


def _je(angaben, feld):
    return [(a.get("bezeichnung"), a["wert"]) for a in angaben if a["feld"] == feld]


def test_zwei_fassungen_eines_auszugs_nennen_ihre_abweichenden_zeilen(frage):
    con, pid = frage("doppelt_verdacht/fassung/auszug")
    p = _lies(con, pid)
    assert _je(p["quelle"]["angaben"], "andere_zeile") == [("Andere Zeile vom 20.03.2026", "-35.00")]
    assert _je(p["eintrag"]["eintraege"][0]["angaben"], "andere_zeile") == [("Andere Zeile vom 20.03.2026", "-25.00")]


def test_ein_auszug_der_nicht_aufgeht_nennt_die_gelesenen_zeilen(frage):
    con, pid = frage("rechenprobe/saldo")
    assert _je(_lies(con, pid)["quelle"]["angaben"], "gelesene_zeile") == [("Zeile vom 12.03.2026", "-134.90"), ("Zeile vom 12.03.2026", "600.00")]
    n = con.execute("SELECT dokument_id, daten FROM extrakt ORDER BY id DESC LIMIT 1").fetchone()
    daten = json.loads(n[1])
    daten["konto_umsaetze"] = daten["konto_umsaetze"] * 6
    con.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?, 'muster', '2', ?)", (n[0], json.dumps(daten)))
    con.commit()
    q = _lies(con, pid)["quelle"]["angaben"]
    assert len(_je(q, "gelesene_zeile")) == 10 and _je(q, "weitere_zeilen") == [(None, "2")]


def test_mehrere_zeilen_nennen_ihren_text(frage):
    """Zwei Zahlungen vom selben Tag über denselben Betrag unterscheidet nur ihr Text; private sind für den KI-Zugang gekennzeichnet."""
    con, pid = frage("doppelt_verdacht/kontobuchung/mehrere")
    texte = [a for a in _lies(con, pid)["quelle"]["angaben"] if a["feld"] == "text"]
    assert [(a["bezeichnung"], a["wert"], a["privat"]) for a in texte] == [(f"{i}. Zeile, Text", "Gutschrift", True) for i in (1, 2, 3)]


def test_anrecht_mit_name_und_kennnummer(frage):
    con, pid = frage("kapitalmassnahme/anrecht_pruefen")
    p = _lies(con, pid)
    q = _werte(p["quelle"]["angaben"])
    assert (q["anrecht"], q["kennung"]) == ("NORDLICHT WASSERSTOFF SE ANRECHTE", "ZZNWAR")
    assert _werte(p["eintrag"]["eintraege"][0]["angaben"])["name"] == "Nordlicht Energie AG"
    assert [a["feld"] for a in p["quelle"]["angaben"] if a.get("abweichend")] == ["anrecht"]
    assert [a["feld"] for a in p["eintrag"]["eintraege"][0]["angaben"] if a.get("abweichend")] == ["name"]


def test_tag_mit_bezeichnung_und_eigener_wahl(frage):
    con, pid = frage("kapitalmassnahme/tag_pruefen")
    p = _lies(con, pid)
    tag = next(a for a in p["quelle"]["angaben"] if a["feld"] == "anschaffung")
    assert tag["wert"] == "2023-09-12" and tag["bezeichnung"].startswith("Zahltag") and tag["abweichend"]
    assert p["antworten"] == ["wie_vorschlag", "ignorieren"]               # die festen Antworten bleiben, wie sie waren
    assert p["eigene"] == [{"antwort": "anderer_tag", "feld": "datum", "typ": "tag"}]


def _zurueck(con, pid, r):
    return antworten.rueckgaengig(con, pid, r.get("neu") or [], r["korrekturen"], r["verbunden"], "Rückgängig")["pruefpunkt"]


def test_eigener_tag_hin_und_zurueck(frage):
    con, pid = frage("kapitalmassnahme/tag_pruefen")
    bid = _lies(con, pid)["buchung_id"]
    r = antworten.antworten(con, pid, "anderer_tag", {"datum": "2023-09-15"})
    assert buchen.als_api(con, bid)["datum"] == "2023-09-15" and r["korrekturen"]
    assert pruefliste.zeile(con, pid)["status"] == "erledigt"
    assert con.execute("SELECT wert_alt, wert_neu FROM korrektur WHERE buchung_id = ? AND feld = 'datum'", (bid,)).fetchone()[:] == ('"2023-09-21"', '"2023-09-15"')
    assert _zurueck(con, pid, r)["status"] == "offen" and buchen.als_api(con, bid)["datum"] == "2023-09-21"


@pytest.mark.parametrize("datum, was", [(None, "Pflichtfeld"), ("15.09.2023", "JJJJ-MM-TT"), ("2022-02-31", "kein gültiges Datum"),
                                        ((dt.date.today() + dt.timedelta(1)).isoformat(), "Zukunft"), ("1999-01-04", "vor dem ersten Kauf")])
def test_eigener_tag_wird_am_feld_abgelehnt(frage, datum, was):
    con, pid = frage("kapitalmassnahme/tag_pruefen")
    vorher = buchen.als_api(con, _lies(con, pid)["buchung_id"])
    with pytest.raises(buchen.Regelverstoss) as e:
        antworten.antworten(con, pid, "anderer_tag", {"datum": datum})
    assert was in e.value.felder["datum"]
    assert _lies(con, pid)["status"] == "offen" and buchen.als_api(con, vorher["id"]) == vorher


@pytest.mark.parametrize("name", ["unbekanntes_layout/luecke/betrag", "eingang_ohne_beleg/betrag", "beleg_fehlt/betrag"])
def test_eigener_betrag_hin_und_zurueck(frage, name):
    con, pid = frage(name)
    p = _lies(con, pid)
    assert p["eigene"] == [{"antwort": "betrag", "feld": "netto", "typ": "betrag"}]
    bid = p["eintrag"]["eintraege"][0]["buchung_id"]
    vorher, bezug = buchen.als_api(con, bid), con.execute("SELECT count(*) FROM beleg_bezug WHERE buchung_id = ?", (bid,)).fetchone()[0]
    for falsch in (None, 0, -5, "134,90", True):
        with pytest.raises(buchen.Regelverstoss) as e:
            antworten.antworten(con, pid, "betrag", {"netto": falsch})
        assert "netto" in e.value.felder, falsch
    r = antworten.antworten(con, pid, "betrag", {"netto": 134.9})
    assert abs(buchen.als_api(con, bid)["netto"]) == 134.9 and pruefliste.zeile(con, pid)["status"] == "erledigt"
    assert _zurueck(con, pid, r)["status"] == "offen"
    assert buchen.als_api(con, bid)["netto"] == vorher["netto"]
    assert con.execute("SELECT count(*) FROM beleg_bezug WHERE buchung_id = ?", (bid,)).fetchone()[0] == bezug


def _verbindungen(con):
    return {tuple(r) for r in con.execute("SELECT buchung_id, dokument_id, position, rolle FROM beleg_bezug")}


@pytest.mark.parametrize("name, antwort, werte", [
    ("unbekanntes_layout/luecke/betrag", "betrag", {"netto": 134.9}), ("eingang_ohne_beleg/betrag", "betrag", {"netto": 134.9}), ("beleg_fehlt/betrag", "betrag", {"netto": 134.9}),
    ("kapitalmassnahme/tag_pruefen", "anderer_tag", {"datum": "2023-09-15"}), ("einstand_offen/uebertrag_abweichung", "wert", {"netto": 490}),
    ("kapitalmassnahme/anrecht_pruefen", "anderes_papier", {"isin": F.KRAN})])
def test_rueckgaengig_loest_nur_was_die_antwort_verbunden_hat(frage, name, antwort, werte):
    """Hinge die Buchung schon vorher am Beleg und verlöre das, buchte der Nachlauf ihn ein zweites Mal."""
    from lotwise.einlesen import annahme
    con, pid = frage(name)
    zahl = lambda: con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1").fetchone()[0]          # noqa: E731
    vorher, n = _verbindungen(con), zahl()
    r = antworten.antworten(con, pid, antwort, werte)
    neu = {(b, d, pos) for b, d, pos, _ in _verbindungen(con) - vorher}
    assert {(b, pos) for b, _, pos in neu} == {tuple(x) for x in r["verbunden"]}
    assert _zurueck(con, pid, r)["status"] == "offen"
    assert _verbindungen(con) == vorher
    annahme.wartende(con)
    assert zahl() == n


FALSCH = [None, [], [1], {}, True, 0, -1, 1e300, "", "x", "\0", "0001-01-02", "1899-12-31", "9999-12-31", "9" * 400]


def test_eigene_werte_falscher_art_werden_erklaert(bestand):
    """Je Frage mit einer eigenen Angabe: Jeder falsche Wert ergibt eine Ablehnung mit Grund, nie einen Fehler im Server, und ändert nichts."""
    gesehen = set()
    for name, pid in F.je_fall(bestand, bilder=False):
        con = db.oeffnen(bestand)
        try:
            for e in _lies(con, pid)["eigene"]:
                gesehen.add(e["antwort"])
                for wert in FALSCH:
                    with pytest.raises(buchen.Fehler):
                        antworten.antworten(con, pid, e["antwort"], {e["feld"]: wert})
                    assert pruefliste.zeile(con, pid)["status"] == "offen", (name, wert)
        finally:
            con.close()
    assert gesehen >= {"anderer_tag", "betrag"}


def test_aeltere_fassungen_nur_bei_bedarf(frage, monkeypatch):
    """Was in der jüngsten Fassung eines Belegs steht, braucht die älteren nicht; die Liste der Fragen lädt sie sonst alle mit."""
    con, pid = frage("eingang_ohne_beleg/betrag")
    vorher = _lies(con, pid)["quelle"]
    monkeypatch.setattr(quelle, "_aeltere", lambda *_: pytest.fail("ältere Fassungen geladen"))
    assert _lies(con, pid)["quelle"] == vorher and vorher["angaben"]


def test_eigener_tag_nicht_vor_1900(frage):
    con, pid = frage("kapitalmassnahme/tag_pruefen")
    for tag in ("1899-12-31", "0001-01-01"):
        with pytest.raises(buchen.Regelverstoss) as e:
            antworten.antworten(con, pid, "anderer_tag", {"datum": tag})
        assert "1900" in e.value.felder["datum"], tag


def test_einzahlung_von_hand_nennt_zeile_und_eintrag(frage):
    con, pid = frage("doppelt_verdacht/kontobuchung")
    p = _lies(con, pid)
    assert p["quelle"]["art"] == "kontoauszug" and len(p["quelle"]["dokumente"]) == 1
    assert (_werte(p["quelle"]["angaben"])["betrag"], _werte(p["eintrag"]["eintraege"][0]["angaben"])["betrag"]) == ("505.00", "500.00")
    marken = lambda l: [a["feld"] for a in l if a.get("abweichend")]       # noqa: E731
    assert marken(p["quelle"]["angaben"]) == marken(p["eintrag"]["eintraege"][0]["angaben"]) == ["betrag"]


def test_unter_mehreren_zeilen_ist_keine_markiert_und_eine_fehlende_begruendet(frage):
    con, pid = frage("doppelt_verdacht/kontobuchung/mehrere")
    p = _lies(con, pid)
    assert [a["wert"] for a in p["quelle"]["angaben"] if a["feld"] == "buchungstag"] == ["2026-03-02", "2026-03-04", "2026-03-04"]
    assert "abweichend" not in json.dumps(p["quelle"]) + json.dumps(p["eintrag"])
    con, pid = frage("doppelt_verdacht/kontobuchung/fehlt")
    assert next(a for a in _lies(con, pid)["quelle"]["angaben"] if a["feld"] == "betrag")["grund"] == "steht nicht im Auszug"


def test_zweimal_gebucht_zeigt_beide_buchungen_in_ihrer_reihenfolge(frage):
    con, pid = frage("doppelt_verdacht/zweimal_gebucht")
    p = _lies(con, pid)
    assert [e["buchung_id"] for e in p["eintrag"]["eintraege"]] == p["daten"]["buchungen"]
    con, pid = frage("doppelt_verdacht/zweimal_gebucht/wieder")
    alt, neu = _lies(con, pid)["eintrag"]["eintraege"]
    assert _werte(alt["angaben"])["stand"] == "zurückgenommen" and "stand" not in _werte(neu["angaben"])


def test_betrag_nur_wo_zwei_betraege_stehen(frage):
    con, pid = frage("unbekanntes_layout/luecke/ohne_buchung")
    assert _lies(con, pid)["eigene"] == []
    with pytest.raises(buchen.Regelverstoss):
        antworten.antworten(con, pid, "betrag", {"netto": 5})


def test_dritter_kaufpreis_nach_dem_uebertrag(frage):
    """Er weicht wieder vom alten Depot ab; danach fragt Lotwise trotzdem nicht noch einmal."""
    from lotwise.einlesen import uebertraege
    con, pid = frage("einstand_offen/uebertrag_abweichung")
    bid = _lies(con, pid)["buchung_id"]
    r = antworten.antworten(con, pid, "wert", {"netto": 490})
    assert buchen.als_api(con, bid)["netto"] == 490
    db.schreibe(con, uebertraege.nachbewerten)
    assert con.execute("SELECT count(*) FROM pruefpunkt WHERE unterart = 'uebertrag_abweichung' AND buchung_id = ? AND status = 'offen'", (bid,)).fetchone()[0] == 0
    assert _zurueck(con, pid, r)["status"] == "offen" and buchen.als_api(con, bid)["netto"] == 480


def test_anderes_papier_fuer_ein_anrecht_hin_und_zurueck(frage):
    con, pid = frage("kapitalmassnahme/anrecht_pruefen")
    p = _lies(con, pid)
    bid = p["eintrag"]["eintraege"][0]["buchung_id"]
    zu = lambda: con.execute("SELECT p.isin FROM papier_kennung k JOIN papier p ON p.id = k.papier_id WHERE k.kennung = 'ZZNWAR'").fetchone()[0]
    r = antworten.antworten(con, pid, "anderes_papier", {"isin": F.KRAN})
    assert buchen.als_api(con, bid)["isin"] == F.KRAN and zu() == F.KRAN
    assert _zurueck(con, pid, r)["status"] == "offen"
    assert buchen.als_api(con, bid)["isin"] == F.NORD and zu() == F.NORD


@pytest.mark.parametrize("name", ["unbekanntes_layout/neues_depot", "unbekanntes_layout/neues_konto"])
@pytest.mark.parametrize("nummer", [F.FREMDE_NUMMER, "999 1234567-05", "9999-1234567-05", "12345605", "1234567805", "12.345.678-05"])
def test_verborgene_nummern_auch_in_quelle_und_eintrag(frage, name, nummer):
    """Eine Konto- oder Depotnummer steht nur gekürzt da, wie auch immer die Bank sie schreibt."""
    con, pid = frage(name)
    con.execute("DROP TRIGGER extrakt_unveraenderlich")
    con.execute("UPDATE extrakt SET daten = replace(daten, ?, ?) WHERE dokument_id = (SELECT dokument_id FROM pruefpunkt WHERE id = ?)", (F.FREMDE_NUMMER, nummer, pid))
    con.execute("UPDATE pruefpunkt SET daten = replace(daten, ?, ?) WHERE id = ?", (F.FREMDE_NUMMER, nummer, pid))
    p = _lies(con, pid)
    assert nummer not in json.dumps(p) and re.sub(r"\D", "", nummer) not in json.dumps(p)
    feld = "depot_nummer" if name.endswith("depot") else "konto"
    assert _werte(p["quelle"]["angaben"])[feld] == "…" + nummer[-2:]


def test_eine_unlesbare_frage_haelt_die_uebrigen_nicht_auf(bestand, caplog):
    """Fehlt in einer alten Frage, was die Anzeige erwartet, kommt sie mit einem Ersatztext und alle anderen vollständig."""
    for name, pid in F.je_fall(bestand, bilder=False):
        con = db.oeffnen(bestand)
        try:
            gesund = {r["id"]: pruefliste.als_api(con, r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' AND id <> ?", (pid,))}
            for daten in ("{}", None, '{"position": 1}', '{"zeilen": [{}], "kandidaten": [{}]}'):
                con.execute("UPDATE pruefpunkt SET daten = ? WHERE id = ?", (daten, pid))
                alle = {r["id"]: pruefliste.als_api(con, r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'")}
                assert {i: p for i, p in alle.items() if i != pid} == gesund, name
                p = alle[pid]
                assert p["quelle"]["angaben"] and all(a["wert"] or a["grund"] for x in [p["quelle"], *p["eintrag"]["eintraege"]] for a in x["angaben"]), (name, daten)
        finally:
            con.rollback()
            con.close()


def test_jede_frage_der_muster_ist_lesbar(bestand):
    """Der Ersatztext verdeckt keinen Fehler: Jede Frageart kommt auch streng gelesen vollständig."""
    for _, pid in F.je_fall(bestand, bilder=False):
        con = db.oeffnen(bestand)
        pruefliste.als_api(con, pruefliste.zeile(con, pid), streng=True)
        con.close()


def test_ersatztext_der_unlesbaren_frage(frage, caplog):
    con, pid = frage("doppelt_verdacht/kontobuchung/konto")
    con.execute("UPDATE pruefpunkt SET daten = '{}' WHERE id = ?", (pid,))
    p = _lies(con, pid)
    assert [(a["wert"], a["grund"]) for a in p["quelle"]["angaben"]] == [(None, "nicht mehr ermittelbar")]
    assert [(a["wert"], a["grund"]) for a in p["eintrag"]["eintraege"][0]["angaben"]] == [(None, "nicht mehr ermittelbar")]      # nicht „noch nicht eingetragen“: das weiß niemand
    assert "KeyError" in caplog.text and str(pid) in caplog.text


@pytest.mark.parametrize("name, antwort, erst, dann", [
    ("unbekanntes_layout/luecke/betrag", "betrag", {"netto": 134.9}, {"netto": 135.9}), ("beleg_fehlt/betrag", "betrag", {"netto": 134.9}, {"netto": 135.9}),
    ("eingang_ohne_beleg/betrag", "betrag", {"netto": 134.9}, {"netto": 135.9}), ("kapitalmassnahme/tag_pruefen", "anderer_tag", {"datum": "2023-09-15"}, {"datum": "2022-05-26"}),
    ("kapitalmassnahme/anrecht_pruefen", "anderes_papier", {"isin": F.KRAN}, {"isin": F.LIND})])
def test_altes_rueckgaengig_loest_keine_neuere_antwort(frage, name, antwort, erst, dann):
    """Ein „Rückgängig“ aus einem zweiten Fenster gilt nur der Antwort, zu der es gehört."""
    con, pid = frage(name)
    erste = antworten.antworten(con, pid, antwort, erst)
    _zurueck(con, pid, erste)
    for schritt in (None, dann):
        if schritt:
            antworten.antworten(con, pid, antwort, schritt)
        vorher = [z for z in con.iterdump() if "INSERT INTO" in z]
        with pytest.raises(buchen.Konflikt) as f:
            _zurueck(con, pid, erste)
        assert f.value.grund == "schon_zurueckgenommen"
        assert [z for z in con.iterdump() if "INSERT INTO" in z] == vorher


@pytest.mark.parametrize("antwort", ["so_buchen", "werte_buchen"])
def test_kein_zweiter_eintrag_neben_der_abweichenden_buchung(frage, antwort):
    """Der Beleg hat schon eine Buchung: eine zweite daneben lehnt der Server ab, auch wenn ein älterer Stand der Seite sie noch anbietet."""
    con, pid = frage("unbekanntes_layout/luecke/abweichung")
    vorher = con.execute("SELECT count(*) FROM buchung").fetchone()[0]
    neu = {"art": "kauf", "isin": "ZZ00KRAN0005", "datum": "2026-03-10", "stueck": 10, "netto": 134.9}
    with pytest.raises(buchen.Konflikt) as f:
        antworten.antworten(con, pid, antwort, {"buchung": neu, "trotzdem": True})
    assert "schon eine Buchung" in str(f.value)
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == vorher and _lies(con, pid)["status"] == "offen"
    antworten.antworten(con, pid, "ignorieren")                    # „Buchung so lassen“: sie bleibt unverändert
    assert con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1 AND datum = '2026-03-10' AND stueck_e6 = 9000000").fetchone()[0] == 1
    assert _lies(con, pid)["status"] == "erledigt" or con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (pid,)).fetchone()[0] != "offen"


def test_treffer_nennt_das_papier(bestand):
    """„Steht schon da“ vergleicht auch das Papier; dafür nennt jeder Treffer seine Kennnummer."""
    from lotwise.kern import kandidaten
    con = db.oeffnen(bestand)
    try:
        b = dict(con.execute("SELECT * FROM buchung WHERE art = 'kauf' AND aktiv = 1 ORDER BY id LIMIT 1").fetchone())
        isin = con.execute("SELECT isin FROM papier WHERE id = ?", (b["papier_id"],)).fetchone()[0]
        treffer = kandidaten.suche(con, {**b, "id": None}, gegen="alle")
        assert treffer and {t["isin"] for t in treffer} == {isin}
    finally:
        con.close()


def test_split_gilt_in_allen_depots_und_fragt_nach_keinem(frage):
    """Liegt das Papier in zwei Depots, nennt die Frage die Stücke in jedem; eingetragen wird der Split einmal und gilt in beiden."""
    from lotwise.kern.ableitung import bestand
    con, pid = frage("kapitalmassnahme/split")
    papier = con.execute("SELECT id FROM papier WHERE isin = ?", (F.KRAN,)).fetchone()[0]
    con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('alt', 'Altes Depot', '[]')")
    buchen.anlegen(con, {"art": "kauf", "depot": "alt", "isin": F.KRAN, "datum": "2026-02-02", "stueck": 7, "netto": 91, "quelle": "hand"})
    p = _lies(con, pid)
    alle = [*p["quelle"]["angaben"], *(a for e in p["eintrag"]["eintraege"] for a in e["angaben"])]
    je = {a["bezeichnung"]: a["wert"] for a in alle if a["feld"] == "stueck_depot"}
    assert len(je) == 2 and je["davon in Altes Depot"] in (7, "7"), je
    (v,) = p["vorschlaege"]
    assert v["antwort"] == "wie_vorschlag" and v["fehlt"] == []                # ohne Frage nach einem Depot
    tag = "2026-08-20"
    vorher = {d: bestand(con, d, papier, tag) for d in ("alt", "eigen")}
    antworten.antworten(con, pid, v["antwort"], v["werte"])
    assert {d: bestand(con, d, papier, tag) for d in vorher} == {d: 3 * n for d, n in vorher.items()}

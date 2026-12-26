"""Kontobewegungen aus den Extrakten: jede Zeile einmal, Fundstellen, Saldo je Zeile, nur sicher gelesene erste Auszüge,
alle Bankkonten (auch ohne Depot), Ausblenden und Einblenden, Löschen, oeffentlich ohne private Texte, Version 1 unverändert."""
import copy
import json
from collections import Counter

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, bewegungen
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb


def _einrichten(tmp):
    con = m.leer(tmp / "depot.sqlite")
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('schluessel_salz', '\"00112233445566778899aabbccddeeff\"')")
    return con, kb.einrichten(con, tmp / "belege")


@pytest.fixture(scope="module")
def muster(tmp_path_factory):
    con, erw = _einrichten(tmp_path_factory.mktemp("bew"))
    yield con, erw
    con.close()


@pytest.fixture
def frisch(tmp_path):
    con, erw = _einrichten(tmp_path)
    yield con, erw, tmp_path
    con.close()


def _nummer(k):
    return kb.KONTEN[k][0].replace(" ", "")


def _id(con, k):
    """Id des Bankkontos (Nummer und Währung) eines Musterkontos."""
    return con.execute("SELECT id FROM bankkonto WHERE nummer = ? AND waehrung = ?", (_nummer(k), kb.KONTEN[k][1])).fetchone()[0]


def _zeilen(con, k):
    return Counter((r[0], r[1], r[2], r[3]) for r in con.execute(
        "SELECT buchungstag, valuta, betrag_kw, saldo_kw FROM kontobewegung WHERE konto = ?", (_id(con, k),)))


def test_jede_zeile_einmal_mit_saldo(muster):
    con, erw = muster
    for k in kb.KONTEN:
        assert _zeilen(con, k) == Counter((t, v, b, s) for t, v, b, s, _ in erw["bewegungen"][k]), k
    assert con.execute("SELECT count(*) FROM kontobewegung").fetchone()[0] == sum(x["zeilen"] for x in erw["konten"].values())


def test_zwischenauszug_zwei_fundstellen_und_gleiche_umsaetze(muster):
    con, erw = muster
    z, voll = erw["dokumente"]["e03z"], erw["dokumente"]["e03"]
    zwei = con.execute("""SELECT count(*) FROM kontobewegung_fundstelle f WHERE f.dokument_id = ?
                          AND EXISTS (SELECT 1 FROM kontobewegung_fundstelle g WHERE g.bewegung_id = f.bewegung_id AND g.dokument_id = ?)""",
                       (z, voll)).fetchone()[0]
    assert zwei == 2
    assert con.execute("SELECT count(*) FROM kontobewegung WHERE buchungstag = '2025-04-15' AND betrag_kw = -10000").fetchone()[0] == 2


def test_nur_sichere_erste_auszuege(muster):
    con, erw = muster
    d = erw["dokumente"]
    for name in ("e12", "e13-fassung", "e13-anders"):
        assert not con.execute("SELECT 1 FROM kontobewegung_fundstelle WHERE dokument_id = ?", (d[name],)).fetchone(), name
    assert not con.execute("SELECT 1 FROM kontoauszug WHERE dokument_id = ?", (d["e13-fassung"],)).fetchone()
    assert con.execute("SELECT sicher, erfasst FROM kontoauszug WHERE dokument_id = ?", (d["e12"],)).fetchone()[:] == (0, 0)


def test_ignorierte_auszuege_und_konto_ohne_depot(muster):
    con, erw = muster
    d = erw["dokumente"]
    for name in ("e01", "g01", "g02", "i01"):
        assert con.execute("SELECT zustand FROM dokument WHERE id = ?", (d[name],)).fetchone()[0] == "ignoriert"
        assert con.execute("SELECT count(*) FROM kontobewegung_fundstelle WHERE dokument_id = ?", (d[name],)).fetchone()[0] > 0, name
    assert [tuple(r) for r in con.execute("SELECT nummer, waehrung, umfang FROM bankkonto ORDER BY nummer")] == \
        [(_nummer(k), kb.KONTEN[k][1], "alle") for k in sorted(kb.KONTEN)]
    assert _nummer("05") not in db.einstellung(con, "verrechnungskonten", {})          # das Girokonto wird nie gefragt


def test_erfassen_zweimal_wie_einmal(muster):
    con, erw = muster
    stand = lambda: [list(map(tuple, con.execute(f"SELECT * FROM {t} ORDER BY 1, 2"))) for t in     # noqa: E731
                     ("bankkonto", "kontoauszug", "kontobewegung", "kontobewegung_fundstelle")]
    vorher = stand()
    db.schreibe(con, lambda c: [bewegungen.erfassen(c, d) for d in erw["dokumente"].values()])
    assert stand() == vorher


def test_salden_gehen_nicht_auf_auch_nach_bestaetigung_nicht_erfasst(frisch):
    """„Beleg stimmt“ bucht wie bisher; Kontobewegungen entstehen nicht, weil der Saldo je Zeile geraten wäre."""
    con, erw, _ = frisch
    dok = erw["dokumente"]["e12"]
    p = con.execute("SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'", (dok,)).fetchone()[0]
    antworten.antworten(con, p, "beleg_stimmt", {"trotzdem": True})
    assert con.execute("SELECT sicher, erfasst FROM kontoauszug WHERE dokument_id = ?", (dok,)).fetchone()[:] == (0, 0)
    assert con.execute("SELECT count(*) FROM kontobewegung_fundstelle WHERE dokument_id = ?", (dok,)).fetchone()[0] == 0


def test_unsicher_gelesen_erst_nach_so_buchen(tmp_path):
    """Nicht sicher gelesen aus einem anderen Grund, die Salden gehen auf: nach „so buchen“ sind die Zeilen da."""
    con = m.leer(tmp_path / "depot.sqlite")
    e = m.kontoauszug([m.umsatz("2026-03-05", "-7.00", "zahlungsverkehr")])
    e.update(urteil="pruefen", gruende=["unbekannte Zeile"])
    dok = annahme.einreichen(con, [("a.pdf", m.datei(e))], tmp_path / "b", lesen=m.lesen)["dateien"][0]["dokument_id"]
    stand = lambda: tuple(con.execute("SELECT sicher, erfasst, (SELECT count(*) FROM kontobewegung) FROM kontoauszug").fetchone())   # noqa: E731
    assert stand() == (0, 0, 0)
    p = con.execute("SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'", (dok,)).fetchone()[0]
    antworten.antworten(con, p, "so_buchen", {})
    assert stand() == (1, 1, 1)
    con.close()


def test_ausblenden_vorschau_loeschen_einblenden(frisch):
    con, erw, tmp = frisch
    giro = _id(con, "05")
    bid = con.execute("SELECT id FROM kontobewegung WHERE konto = ? ORDER BY id LIMIT 1", (giro,)).fetchone()[0]
    db.schreibe(con, lambda c: (c.execute("UPDATE kontobewegung SET notiz = 'eigene Notiz' WHERE id = ?", (bid,)),
                                c.execute("INSERT INTO kontoregel(muster, konto, art) VALUES ('miete', ?, 'sonstiges')", (giro,))))
    vorher = con.execute("SELECT count(*) FROM kontobewegung").fetchone()[0]
    v = db.schreibe(con, lambda c: bewegungen.ausblenden(c, giro, vorschau=True))
    assert v == {"zeilen": 6, "eigene_angaben": 1, "regeln": 1}
    assert con.execute("SELECT count(*) FROM kontobewegung").fetchone()[0] == vorher
    assert db.schreibe(con, lambda c: bewegungen.ausblenden(c, giro)) == v
    assert not con.execute("SELECT 1 FROM kontobewegung WHERE konto = ?", (giro,)).fetchone()
    assert not con.execute("SELECT 1 FROM kontoregel").fetchone()
    assert con.execute("SELECT umfang FROM bankkonto WHERE id = ?", (giro,)).fetchone()[0] == "aus"
    assert con.execute("SELECT count(*) FROM kontoauszug WHERE konto = ? AND erfasst = 0", (giro,)).fetchone()[0] == 2
    # ein neuer Auszug des ausgeblendeten Kontos liefert keine Bewegungen, nur seinen Auszug
    g02 = next(x for x in erw["plan"] if x.name == "g02")
    g03 = kb.Auszug("g03", "05", "2025-03-01", "2025-03-31", "3", [kb.Zeile("2025-03-03", "3210.00", ["Lohn"], "SEPA Gutschrift")],
                    alt=g02.neu)
    neu = annahme.einreichen(con, [("g03.pdf", g03.pdf())], tmp / "belege", lesen=kb._lesen)["dateien"][0]["dokument_id"]
    assert con.execute("SELECT erfasst FROM kontoauszug WHERE dokument_id = ?", (neu,)).fetchone()[0] == 0
    assert not con.execute("SELECT 1 FROM kontobewegung WHERE konto = ?", (giro,)).fetchone()
    assert db.schreibe(con, lambda c: bewegungen.einblenden(c, giro)) == {"neu": 7, "nachtragen": 0}
    assert con.execute("SELECT count(*) FROM kontobewegung WHERE konto = ?", (giro,)).fetchone()[0] == 7
    assert not con.execute("SELECT 1 FROM kontobewegung WHERE notiz IS NOT NULL").fetchone()       # eigene Angaben kommen nicht zurück


def test_loeschen_eines_auszugs(frisch):
    con, erw, tmp = frisch
    dok = erw["dokumente"]["g02"]
    annahme.loeschen(con, dok, tmp / "belege")
    assert not con.execute("SELECT 1 FROM kontoauszug WHERE dokument_id = ?", (dok,)).fetchone()
    assert con.execute("SELECT count(*) FROM kontobewegung WHERE konto = ?", (_id(con, "05"),)).fetchone()[0] == 3
    voll = erw["dokumente"]["e03"]                     # Monatsauszug weg: die Zeilen des Zwischenauszugs bleiben über ihn
    annahme.loeschen(con, voll, tmp / "belege")
    assert con.execute("SELECT count(*) FROM kontobewegung WHERE konto = ?", (_id(con, "03"),)).fetchone()[0] == \
        erw["konten"]["03"]["zeilen"] - 1


def test_neu_lesen_behaelt_bewegung_und_notiz(frisch):
    con, erw, tmp = frisch
    dok = erw["dokumente"]["g01"]
    gelesen = kb._lesen((tmp / "belege" / con.execute("SELECT pfad FROM dokument WHERE id = ?", (dok,)).fetchone()[0]).read_bytes())
    vorher = {r[0]: r[1] for r in con.execute("SELECT f.position, f.bewegung_id FROM kontobewegung_fundstelle f WHERE dokument_id = ?", (dok,))}
    db.schreibe(con, lambda c: c.execute("UPDATE kontobewegung SET notiz = 'n', art = 'auszahlung', art_quelle = 'hand' WHERE id = ?",
                                         (vorher[2],)))
    neu = copy.deepcopy(gelesen)
    for u in neu["extrakt"]["konto_umsaetze"]:
        u["text"] = "vollständig gelesener Verwendungszweck"
    annahme.neu_lesen(con, dok, tmp / "belege", lesen=lambda _: neu)
    nachher = {r[0]: r[1] for r in con.execute("SELECT f.position, f.bewegung_id FROM kontobewegung_fundstelle f WHERE dokument_id = ?", (dok,))}
    assert nachher == vorher
    r = con.execute("SELECT notiz, art, art_quelle, text FROM kontobewegung WHERE id = ?", (vorher[2],)).fetchone()
    assert tuple(r) == ("n", "auszahlung", "hand", "vollständig gelesener Verwendungszweck")


def test_oeffentlich_ohne_private_texte(muster):
    con, erw = muster
    geheim = [*erw["gegenparteien"], *erw["texte"], *erw["iban"].values(), "eigene Notiz", "Ersteinlage", "Erika", "Mustermann"]
    for r in con.execute(bewegungen.MIT_NUMMER):
        b = dict(r)
        if not b["wertpapier"]:
            b.update(text=f"{erw['texte'][0]} {erw['iban']['05']}", gegenpartei=erw["gegenparteien"][0], notiz="eigene Notiz",
                     gegen_konto=_nummer("05"))
        o = bewegungen.oeffentlich(b)
        text = json.dumps(o, ensure_ascii=False)
        assert set(o) <= {"id", "konto", "buchungstag", "valuta", "vorgang", "art", "wertpapier", "waehrung", "betrag", "betrag_eur",
                          "saldo", "text"}
        assert not b["wertpapier"] or "text" in o
        if not b["wertpapier"]:
            assert "text" not in o and not any(g in text for g in geheim), text
        assert "9999999" not in text and o["konto"].startswith("…")
    ein = dict(con.execute(bewegungen.MIT_NUMMER + " WHERE bankkategorie = 'uebertrag'").fetchone())
    assert bewegungen.oeffentlich(ein)["vorgang"] == "Übertrag"


def test_version_1_unveraendert(tmp_path, monkeypatch):
    """Pflicht: dasselbe Muster ohne und mit Kontobewegungen ergibt dieselben Buchungen, Bezüge, Prüfpunkte und Zustände."""
    def stand(con):
        spalten = ",".join(r[1] for r in con.execute("PRAGMA table_info(buchung)") if r[1] != "erstellt")
        return [list(map(tuple, con.execute(sql))) for sql in (
            f"SELECT {spalten} FROM buchung ORDER BY id", "SELECT * FROM beleg_bezug ORDER BY id",
            "SELECT id, art, unterart, schluessel, dokument_id, buchung_id, papier_id, text, daten, status, loesung FROM pruefpunkt ORDER BY id",
            "SELECT id, zustand, grund, fassung_von, belegart FROM dokument ORDER BY id", "SELECT * FROM beleg_schluessel ORDER BY 1")]
    (tmp_path / "mit").mkdir()
    (tmp_path / "ohne").mkdir()
    mit, _ = _einrichten(tmp_path / "mit")
    monkeypatch.setattr(bewegungen, "erfassen", lambda c, dok, trotz_urteil=False: {"neu": 0, "fundstellen": 0, "entfernt": 0})
    ohne, _ = _einrichten(tmp_path / "ohne")
    assert not ohne.execute("SELECT 1 FROM kontobewegung").fetchone() and mit.execute("SELECT 1 FROM kontobewegung").fetchone()
    a, b = stand(mit), stand(ohne)
    for x, y in zip(a, b):
        assert x == y
    mit.close()
    ohne.close()

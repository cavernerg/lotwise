"""Neuprüfung, Schritt „Steuer ohne Ertrag“: Steuern, deren Brutto aus dem Netto abgeleitet ist, zählen vor Steuern 0.
„Brutto gleich Netto und Steuer 0“ ist bei Steuer, Vorabpauschale und Thesaurierung selbst der Nachweis, gleich woher die Buchung
kommt; jedes andere Brutto und jede andere Steuer bleiben. Jede Änderung steht im Verlauf und lässt sich zurücknehmen."""
import pytest

from lotwise import db
from lotwise.einlesen import nachpruefung, offen
from lotwise.kern import buchen
from lotwise.kern.ableitung import STEUER_OHNE_ERTRAG, ableiten
from tests.muster.depot import dokument, kein_kurs, leere_db, papier, roh
from tests.zweiter_durchlauf import zweiter_durchlauf  # noqa: F401  (jede Neuprüfung hier auch ein zweites Mal)

MIO = 10**6


@pytest.fixture
def con(tmp_path):
    c = leere_db(tmp_path / "n.sqlite")
    papier(c, "ZZ00AAAA0001", pid=1)
    roh(c, "kauf", "2024-01-02", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    dokument(c, 5)
    c.execute("UPDATE dokument SET belegart = 'kontoauszug', zustand = 'gebucht' WHERE id = 5")
    for i, f in ((1, "pp-konto"), (2, "lotwise")):
        c.execute("INSERT INTO stapel(id, format, sha256) VALUES (?, ?, ?)", (i, f, str(i) * 64))
    alt = dict(brutto_ct=5000, netto_ct=5000)                    # Erstattung 50 €, Brutto gleich Netto gespeichert
    roh(c, "steuer", "2024-03-01", id=10, quelle="import", **alt)
    roh(c, "steuer", "2024-03-02", id=11, quelle="import", **alt)
    for b, pos in ((10, 3), (11, 4)):
        c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) VALUES (?, 5, ?, 'haupt')", (b, pos))
    c.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, dokument_id, text, daten, status, loesung)
                 VALUES ('kapitalmassnahme', 'konto', 'k:1', 5, 'x', '{"position": 4}', 'erledigt', 'werte_buchen')""")
    roh(c, "steuer", "2024-03-03", id=12, quelle="datei", stapel_id=1, **alt)
    roh(c, "steuer", "2024-03-04", id=13, quelle="datei", stapel_id=2, **alt)
    roh(c, "steuer", "2024-03-05", id=14, quelle="hand", **alt)
    roh(c, "vorabpauschale", "2024-03-06", id=15, quelle="hand", brutto_ct=-512, netto_ct=-512)
    roh(c, "gebuehr", "2024-03-07", id=16, quelle="datei", stapel_id=1, brutto_ct=-2000, netto_ct=-2000)
    c.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
    c.commit()
    return c


def _satz(con):
    return {r[0]: r[1:] for r in con.execute("SELECT id, brutto_ct, steuern_ct, netto_ct FROM buchung WHERE id >= 10 ORDER BY id").fetchall()}


def _nochmal(con):
    con.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
    con.commit()
    return nachpruefung.lauf(con)


def test_abgeleitetes_brutto_wird_0_gleich_aus_welcher_quelle(con):
    aus = nachpruefung.lauf(con)
    assert _satz(con) == {**{i: (0, -5000, 5000) for i in (10, 11, 12, 13, 14)},    # Kontozeile, Antwort, Dateien, von Hand
                          15: (0, 512, -512), 16: (-2000, 0, -2000)}               # Vorabpauschale; Gebühr ist nicht gemeint
    assert aus["berichtigt"] == 6
    e = {x["datum"]: (x["brutto"], x["netto"]) for x in ableiten(con, kein_kurs).tranchen[0]["ertraege"]}
    assert e["2024-03-01"] == (0, 50.0) and e["2024-03-04"] == (0, 50.0)
    assert {r[0] for r in con.execute("SELECT DISTINCT grund FROM korrektur")} == {STEUER_OHNE_ERTRAG}
    assert _nochmal(con)["berichtigt"] == 0                                        # wiederholbar


def test_ruecknahme_gilt_auch_nach_der_naechsten_neupruefung(con):
    nachpruefung.lauf(con)
    k = con.execute("SELECT id FROM korrektur WHERE buchung_id = 10 AND zu_korrektur IS NULL").fetchone()[0]
    buchen.ruecknehmen(con, k)
    assert _satz(con)[10] == (5000, 0, 5000)
    _nochmal(con)
    assert _satz(con)[10] == (5000, 0, 5000)


def test_auch_erstattungen_zum_papier_und_ohne_papier(con):
    for i, (u, pid) in enumerate((("steuererstattung_wertpapier", 1), ("quellensteuer_erstattung", 1), ("steuererstattung_sonst", None)), 30):
        roh(con, "steuer", "2024-04-01", id=i, quelle="import", unterart=u, papier_id=pid, brutto_ct=1234, netto_ct=1234)   # ohne Bezug zum Beleg
    roh(con, "thesaurierung", "2024-04-02", id=33, quelle="altbestand", brutto_ct=-310, netto_ct=-310)
    con.commit()
    nachpruefung.lauf(con)
    s = _satz(con)
    assert [s[i] for i in (30, 31, 32, 33)] == [(0, -1234, 1234)] * 3 + [(0, 310, -310)]


def test_anderes_brutto_oder_andere_steuer_bleibt_und_wird_gezaehlt(con):
    anders = {40: ("vorabpauschale", 1200, 200, -200), 41: ("thesaurierung", 10000, 2638, 7362), 42: ("steuer", 7000, 2000, 5000),
              43: ("steuer", 0, -5000, 5000), 44: ("thesaurierung", 0, 0, 0)}
    for i, (art, b, s, n) in anders.items():
        roh(con, art, "2024-05-02", id=i, quelle="import", brutto_ct=b, steuern_ct=s, netto_ct=n)
    con.commit()
    alle = "SELECT * FROM buchung ORDER BY id"
    vorher = [dict(r) for r in con.execute(alle)]
    nachpruefung.lauf(con)
    nachher = [dict(r) for r in con.execute(alle)]
    assert {i: _satz(con)[i] for i in anders} == {i: w[1:] for i, w in anders.items()}
    geaendert = {a["id"]: {k for k in a if a[k] != b[k]} for a, b in zip(vorher, nachher) if a != b}
    assert geaendert == {i: {"brutto_ct", "steuern_ct"} for i in (10, 11, 12, 13, 14, 15)}      # sonst keine Spalte
    unberuehrt = con.execute("""SELECT count(*) FROM buchung WHERE art IN ('steuer', 'vorabpauschale', 'thesaurierung')
                                AND id NOT IN (SELECT buchung_id FROM korrektur)""").fetchone()[0]
    assert unberuehrt == len(anders)


def test_frueher_geaenderter_betrag_und_ausser_kraft(con):
    """Eine frühere Änderung des Betrags (das Brutto folgte dem Netto) hindert nicht; auch außer Kraft Gesetztes wird gleich gerechnet,
    sonst käme es beim Wiederherstellen mit altem Brutto zurück."""
    con.execute("INSERT INTO korrektur(buchung_id, feld, wert_alt, wert_neu, grund) VALUES (14, 'netto_ct', '4000', '5000', 'x')")
    con.commit()
    k = buchen.ausser_kraft(con, 13)
    nachpruefung.lauf(con)
    assert _satz(con)[14] == (0, -5000, 5000)
    buchen.ruecknehmen(con, k[0])
    assert _satz(con)[13] == (0, -5000, 5000)


def test_gilt_nicht_als_aenderung_des_nutzers(con):
    """Der Import lässt sich weiter als Ganzes zurücknehmen, und die Selbstberichtigung des Einlesens arbeitet weiter."""
    nachpruefung.lauf(con)
    assert not offen._korrigiert(con, 10)
    buchen.stapel_zuruecknehmen(con, 1)
    assert con.execute("SELECT count(*) FROM buchung WHERE stapel_id = 1").fetchone()[0] == 0


def test_laeuft_auch_ohne_jeden_beleg(tmp_path):
    c = leere_db(tmp_path / "ohne.sqlite")
    papier(c, "ZZ00AAAA0001", pid=1)
    roh(c, "kauf", "2024-01-02", id=1, stueck_e6=10 * MIO, netto_ct=100000)
    c.execute("INSERT INTO stapel(id, format, sha256) VALUES (1, 'wealthfolio', ?)", ("1" * 64,))
    roh(c, "steuer", "2024-03-03", id=12, quelle="datei", stapel_id=1, brutto_ct=-700, netto_ct=-700)
    c.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
    c.commit()
    nachpruefung.lauf(c)
    assert _satz(c) == {12: (0, 700, -700)} and db.einstellung(c, "regeln_fassung") == nachpruefung.REGELN_FASSUNG

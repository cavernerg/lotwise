"""`kontofluss` mit Einzahlungen und Auszahlungen von Hand: wann sie eine Lücke ohne Kontoauszug abdecken und wann es bei der Schätzung
bleibt. Ohne Buchungen von Hand bleibt die Antwort, wie sie war. Sollzahlen von Hand gerechnet, alles erfunden."""
import pytest

from lotwise import db
from lotwise.einlesen import depots
from lotwise.einlesen import kontobuchungen as kbu
from tests.test_kontofluss import A, FEB, JAN, MRZ, _auszug, _buchung, _hoch, _kurse, con, fluss  # noqa: F401


def _neu(con, name="Tagesgeld", waehrung="EUR", depot="eigen"):
    return db.schreibe(con, lambda c: kbu.konto_anlegen(c, name, waehrung, depot))


def _hand(con, konto, tag, betrag, **k):
    return kbu.anlegen(con, {"art": "einzahlung" if betrag > 0 else "auszahlung", "konto": f"konto:{konto}", "datum": tag, "betrag": abs(betrag)}, **k)


@pytest.fixture
def ohne(con):  # noqa: F811
    """Depot nur mit einem Bankkonto ohne Nummer und ohne Auszüge."""
    db.schreibe(con, lambda c: c.execute("DELETE FROM einstellung WHERE schluessel = 'verrechnungskonten'"))
    return con, _neu(con)


def test_ohne_auszuege_decken_die_buchungen_von_hand_alles_ab(ohne):
    con, k = ohne
    _hand(con, k, "2026-01-05", 1000)
    _buchung(con, "kauf", "2026-01-10", 80_000)
    _buchung(con, "dividende", "2026-02-10", 1_000)
    _hand(con, k, "2026-03-01", -100)
    assert fluss(con)["eigen"] == {
        "stufen": [["2026-01-05", 1000.0], ["2026-03-01", 900.0]],
        "guthaben": [["2026-01-05", 1000.0], ["2026-01-10", 200.0], ["2026-02-10", 210.0], ["2026-03-01", 110.0]],
        "guthaben_vor": [0.0], "vollstaendig": [[None, None]], "luecken": [], "vorschlaege": [], "von_hand": ["2026-01-05", "2026-03-01"]}


@pytest.mark.parametrize("tag, betrag", [("2026-01-05", 799.98), ("2026-01-11", 5000)])
def test_reicht_das_eingezahlte_geld_nicht_bleibt_es_geschaetzt(ohne, tag, betrag):
    """Zu wenig oder zu spät eingezahlt: Es fehlt mindestens eine Einzahlung."""
    con, k = ohne
    _hand(con, k, tag, betrag)
    _buchung(con, "kauf", "2026-01-10", 80_000)
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [] and {"konto": "Tagesgeld", "waehrung": "EUR", "von": None, "bis": None, "grund": "auszug"} in f["luecken"]


def test_zwischen_zwei_auszuegen_muss_der_saldo_passen(con, tmp_path):  # noqa: F811
    _hoch(con, tmp_path, JAN(), MRZ())                                    # Februar fehlt: 801,50 auf 796,50
    k = con.execute("SELECT id FROM bankkonto").fetchone()[0]
    b = _hand(con, k, "2026-02-10", 5)
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [[None, "2026-01-31"], ["2026-03-01", "2026-03-31"]] and [x["von"] for x in f["luecken"]] == ["2026-02-01", "2026-04-01"]
    kbu.aendern(con, b, {"art": "auszahlung"}, "vertippt")
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [[None, "2026-03-31"]] and [x["von"] for x in f["luecken"]] == ["2026-04-01"] and f["von_hand"] == ["2026-02-10"]
    assert f["guthaben"][-2:] == [["2026-02-10", 796.5], ["2026-03-03", 846.5]] and f["stufen"][-2:] == [["2026-02-10", 795.0], ["2026-03-03", 845.0]]


def test_vor_dem_ersten_und_nach_dem_letzten_auszug(con, tmp_path):  # noqa: F811
    _hoch(con, tmp_path, FEB())                                          # beginnt bei 801,50, Nummer 2
    k = con.execute("SELECT id FROM bankkonto").fetchone()[0]
    _hand(con, k, "2025-12-01", 801.5)
    assert fluss(con)["eigen"]["vollstaendig"] == [[None, "2026-02-28"]]
    _hand(con, k, "2026-03-20", 100)
    f = fluss(con)["eigen"]
    assert (f["vollstaendig"], f["luecken"], f["guthaben"][-1]) == ([[None, None]], [], ["2026-03-20", 896.5])


def test_die_bestaetigte_zaehlt_nur_als_zeile_des_auszugs(con, tmp_path):  # noqa: F811
    _hoch(con, tmp_path, JAN())
    vorher = fluss(con)
    k = con.execute("SELECT id FROM bankkonto").fetchone()[0]
    b = _hand(con, k, "2026-02-09", 5)
    assert fluss(con)["eigen"]["von_hand"] == ["2026-02-09"]
    _hoch(con, tmp_path, _auszug(A, "2026-02-01", "2026-02-28", "2", "801.50", [("2026-02-10", "5.00", "einzahlung")]))
    nachher = fluss(con)["eigen"]
    assert kbu.als_api(con, b)["bestaetigt"] and "von_hand" not in nachher and nachher["stufen"][-1] == ["2026-02-10", 805.0]
    assert nachher["guthaben"][:3] == vorher["eigen"]["guthaben"]


def test_zahlung_neben_einem_auszug_zaehlt_auch_im_guthaben(con, tmp_path):  # noqa: F811
    """Der Auszug nennt sie nicht, der Nutzer besteht darauf: Ohne das Guthaben erschiene sie als Verlust."""
    _hoch(con, tmp_path, JAN(), FEB())
    k = con.execute("SELECT id FROM bankkonto").fetchone()[0]
    _hand(con, k, "2026-02-12", 30, trotzdem=True)
    f = fluss(con)["eigen"]
    assert f["stufen"][-1] == ["2026-02-12", 830.0] and f["guthaben"][-1] == ["2026-02-12", 826.5]


def test_fremdwaehrung(ohne):
    con, _ = ohne
    db.schreibe(con, lambda c: c.execute("DELETE FROM bankkonto"))
    k = _neu(con, "Dollar", "USD")
    _hand(con, k, "2026-01-05", 1000)
    assert fluss(con)["eigen"]["vollstaendig"] == []                     # noch kein Kurs, kein Eurobetrag
    _kurse(con, "USD", ("2026-01-02", 0.9), ("2026-01-06", 0.8))
    f = fluss(con)["eigen"]
    assert (f["vollstaendig"], f["stufen"], f["guthaben"]) == ([[None, None]], [["2026-01-05", 900.0]], [["2026-01-05", 900.0], ["2026-01-06", 800.0]])
    _buchung(con, "kauf", "2026-01-10", 100)                             # in Euro abgerechnet: Was das in Dollar war, weiß niemand
    assert fluss(con)["eigen"]["vollstaendig"] == []


def test_mehrere_konten_ohne_auszug_zaehlen_zusammen(ohne):
    con, k = ohne
    zwei = _neu(con, "Girokonto")
    _hand(con, k, "2026-01-05", 500)
    f = fluss(con)["eigen"]
    assert (f["vollstaendig"], f["luecken"]) == ([[None, None]], [])     # ein Bankkonto ganz ohne Buchung sperrt nicht
    _hand(con, zwei, "2026-01-06", 500)
    _buchung(con, "kauf", "2026-01-10", 80_000)
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [[None, None]] and f["guthaben"][-1] == ["2026-01-10", 200.0]
    _buchung(con, "kauf", "2026-01-11", 80_000)
    assert fluss(con)["eigen"]["vollstaendig"] == []


def test_andere_bankkonten_ohne_auszug_sperren_weiter(con):  # noqa: F811
    k = _neu(con)                                                        # A ist zugeordnet, hat aber keinen Auszug
    _hand(con, k, "2026-01-05", 500)
    f = fluss(con)["eigen"]
    assert f["vollstaendig"] == [] and [x["konto"] for x in f["luecken"]] == [depots.maskiert("999999903")]


def test_konto_ohne_buchungen_von_hand_bleibt_wie_es_war(con, tmp_path, monkeypatch):  # noqa: F811
    """Eine außer Kraft gesetzte Buchung hinterlässt nichts, und ohne Buchungen von Hand läuft keine der neuen Regeln."""
    _hoch(con, tmp_path, JAN(), MRZ())
    _buchung(con, "kauf", "2026-02-10", 50_000)
    vorher = fluss(con)
    k = con.execute("SELECT id FROM bankkonto").fetchone()[0]
    b = _hand(con, k, "2026-02-09", 5)
    assert fluss(con) != vorher
    kbu.ausser_kraft(con, b, None)
    from lotwise.ausgabe import kontofluss
    monkeypatch.setattr(kontofluss, "_abdecken", None)
    assert fluss(con) == vorher

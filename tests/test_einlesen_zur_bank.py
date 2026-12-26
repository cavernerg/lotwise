"""Ein-Klick nur, wenn der Bestand nach der Buchung genau zum nächsten Bericht der Bank passt, oder wenn er näher rückt, nicht
über das Ziel hinausgeht und andere offene Vorschläge desselben Papiers genau den Rest erklären. Nur erfundene Daten."""
import pytest

from lotwise import db
from lotwise.einlesen import vorschlaege
from lotwise.kern import buchen
from tests import test_einlesen_muster as m
from tests.test_einlesen_einklick import NORD, WELT, _bezug, _fragen, _gebucht, _sammeln, _spaeter, _zeile, con, ein  # noqa: F401  (Fixtures)

KRAN = m.ISIN["kran"]


def _vorschlag(con, tag="2026-08-20"):
    (p,) = [x for x in _fragen(con, art="kapitalmassnahme") if x["daten"]["umsatz"]["buchungstag"] == tag]
    return p["vorschlaege"][0]


def _hand(con, **b):
    return buchen.anlegen(con, {"depot": "eigen", "quelle": "hand", **b})


@pytest.mark.parametrize("bank, einklick, satz", [
    ("119", True, None),                              # passt genau
    ("110", False, "9 Stück mehr als die Bank"),       # näher (10 → 9), aber über das Ziel hinaus
    ("130", False, "11 Stück"),                        # näher, der Rest ist nicht erklärt
    ("100", False, "schlechter zur Bank"),
    ("90", False, "schlechter zur Bank"),
])
def test_ein_klick_nur_wenn_die_bank_genau_passt(con, ein, bank, einklick, satz):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_bezug("2026-08-20", "19", "-190.00"))
    ein(m.bestandsbericht([m.position(NORD, bank)]))
    v = _vorschlag(con)
    assert v["bucht"]["art"] == "bezug" and v["einklick"] is einklick and (satz is None or satz in v["hinweis"])


def test_papier_fehlt_im_spaeteren_bericht_des_depots(con, ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_bezug("2026-08-20", "50", "-500.00", isin=WELT))
    assert _vorschlag(con)["einklick"] is True                             # noch kein Bericht
    ein(m.bestandsbericht([m.position(NORD, "100")]))
    v = _vorschlag(con)
    assert v["einklick"] is False and "schlechter zur Bank" in v["hinweis"] and _sammeln(con) == []


def test_ein_bericht_vor_der_buchung_zaehlt_nicht(con, ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(m.bestandsbericht([m.position(NORD, "100")], stichtag="2026-06-30"))
    ein(_bezug("2026-08-20", "50", "-500.00", isin=WELT))
    assert _vorschlag(con)["einklick"] is True


def _zwei_bezuege(ein, bank, zweites="20"):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_bezug("2026-07-10", "10", "-100.00"))
    ein(_bezug("2026-08-20", zweites, f"-{zweites}0.00"))
    ein(m.bestandsbericht([m.position(NORD, bank)]))


def test_rest_durch_einen_anderen_offenen_vorschlag_erklaert(con, ein, monkeypatch):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_bezug("2026-07-10", "10", "-100.00"))
    ein(_zeile("2026-08-20", "-600.00", "kauf", isin=NORD, stueck="20"))
    ein(m.bestandsbericht([m.position(NORD, "130")]))
    assert _vorschlag(con, "2026-07-10")["einklick"] is False               # der Kauf wartet noch auf seinen Beleg
    _spaeter(con, monkeypatch)
    (k,) = _fragen(con, art="beleg_fehlt")
    assert k["vorschlaege"][0]["einklick"] is True and _vorschlag(con, "2026-07-10")["einklick"] is True
    assert [x["ok"] for x in _sammeln(con)] == [True, True]
    assert _gebucht(con)[1:] == [("bezug", 10, 10000), ("kauf", 20, 60000)]


def test_rest_nur_teilweise_erklaert(con, ein):
    _zwei_bezuege(ein, "150")
    vs = [_vorschlag(con, t) for t in ("2026-07-10", "2026-08-20")]
    assert not any(v["einklick"] for v in vs) and all("erklärt" in v["hinweis"] for v in vs)


def test_rest_mit_mehrdeutiger_anderer_frage_ist_nicht_erklaert(con, ein):
    """Die andere Frage lässt selbst offen, ob sie den Bestand ändert (Steuer oder Bezug): keine Erklärung."""
    ein(m.abrechnung(stueck="80", datum="2026-01-05"))
    _hand(con, art="bezug", isin=NORD, datum="2026-08-01", stueck="20", netto="200")
    ein(_bezug("2026-08-10", "10", "-100.00"))                              # nach einem Bezug: Steuer oder Bezug
    ein(_zeile("2026-07-20", "-600.00", "kauf", isin=NORD, stueck="20"))
    ein(m.bestandsbericht([m.position(NORD, "130")]))
    ok, text = vorschlaege.zur_bank(con, {"art": "kauf", "isin": NORD, "depot": "eigen", "datum": "2026-07-20", "stueck": "20"})
    assert ok is False and "erklärt" in text


def test_split_zwischen_buchung_und_stichtag_zaehlt_mit(con, ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    _hand(con, art="split", isin=NORD, datum="2026-09-01", verh_z=2, verh_n=1)
    ein(_bezug("2026-08-20", "10", "-100.00"))
    ein(m.bestandsbericht([m.position(NORD, "220")]))
    assert _vorschlag(con)["einklick"] is True


def test_umtausch_zwischen_buchung_und_stichtag(con, ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    _hand(con, art="kennungswechsel", isin=KRAN, gegen_isin=NORD, datum="2026-09-01", verh_z=1, verh_n=1)
    ein(m.bestandsbericht([m.position(KRAN, "110")]))
    b = {"art": "bezug", "isin": NORD, "depot": "eigen", "datum": "2026-08-20", "stueck": "10"}
    assert vorschlaege.zur_bank(con, b) == (True, None)
    assert vorschlaege.zur_bank(con, {**b, "stueck": "12"})[0] is False


def test_split_wirkt_nur_auf_den_bestand_davor(con, ein):
    ein(m.abrechnung(stueck="10", datum="2026-01-05"))
    ein(m.abrechnung(stueck="5", datum="2026-06-01", beleg="1000002"))
    ein(m.bestandsbericht([m.position(NORD, "45")]))
    b = {"art": "split", "isin": NORD, "depot": "eigen", "datum": "2026-05-10", "verh_z": 4, "verh_n": 1}
    assert vorschlaege.zur_bank(con, b) == (True, None)
    ok, text = vorschlaege.zur_bank(con, {**b, "verh_z": 5})
    assert ok is False and "mehr als die Bank" in text


def test_zwei_offene_splits_erklaeren_sich_gegenseitig(con, ein):
    import json
    ein(m.abrechnung(stueck="10", datum="2026-01-05"))
    pid = con.execute("SELECT id FROM papier WHERE isin = ?", (NORD,)).fetchone()[0]
    db.schreibe(con, lambda c: [c.execute(
        "INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kapitalmassnahme', 'split', ?, ?, 'Split?', ?)",
        (f"kapitalmassnahme:split:{pid}:{t}", pid, json.dumps({"datum": t, "z": z, "n": 1}))) for t, z in (("2026-03-10", 2), ("2026-05-10", 3))])
    ein(m.bestandsbericht([m.position(NORD, "60")]))
    b = {"art": "split", "isin": NORD, "depot": "eigen", "datum": "2026-05-10", "verh_z": 3, "verh_n": 1}
    frage = con.execute("SELECT id FROM pruefpunkt WHERE unterart = 'split' ORDER BY id DESC").fetchone()[0]
    assert vorschlaege.zur_bank(con, b, frage) == (True, None)

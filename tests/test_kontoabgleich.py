"""Abgleich Buchung gegen Kontozeile: welche Buchung im lückenlosen Zeitraum eines Bankkontos keine Zeile hat, welche Wertpapierzeile
keine Buchung, und wo die Beträge wirklich abweichen (Rundung der Umrechnung zählt nicht). Er zeigt nur und ändert nichts. Alles erfunden."""
import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.einlesen import annahme, depots, kontoabgleich
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb
from tests.muster.depot import roh

A, A_USD, B = "9999999 03", "9999999 04", "9999999 08"
TABELLEN = ("buchung", "beleg_bezug", "pruefpunkt", "korrektur", "kontobewegung", "dokument", "einstellung")


def _auszug(konto, zeilen, von="2026-03-01", bis="2026-03-31", waehrung="EUR", alt="0.00", nummer="3"):
    e = m.kontoauszug(list(zeilen), konto=konto, von=von, bis=bis, nummer=nummer)
    neu = float(alt) + sum(float(u["betrag"]) for u in zeilen)
    e["auszug"].update(waehrung=waehrung, saldo_alt=alt, saldo_neu=f"{neu:.2f}")
    e["schluessel"]["kontoauszug"] += waehrung
    return e


def _hoch(con, tmp, *extrakte):
    r = annahme.einreichen(con, [(f"{i}.pdf", m.datei(e, salz=f"s{i}{abs(hash(str(e)))}")) for i, e in enumerate(extrakte)], tmp / "b", lesen=m.lesen)
    return [z["dokument_id"] for z in r["dateien"]]


def _kauf(beleg, valuta="2026-03-16", stueck="40", konto=A, **mehr):
    return m.abrechnung(beleg=beleg, datum="2026-03-13", stueck=stueck, konto=konto, valuta=valuta, **mehr)


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "d.sqlite")
    for k in (A, A_USD):
        depots.konto_zuordnen(c, k, "eigen")
    yield c
    c.close()


def _ab(con, nummer=A, waehrung="EUR"):
    return kontoabgleich.abgleich(con, con.execute("SELECT id FROM bankkonto WHERE nummer = ? AND waehrung = ?",
                                                   (nummer.replace(" ", ""), waehrung)).fetchone()[0])


def _buchung(con, dok):
    return con.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND position IS NULL", (dok,)).fetchone()[0]


def test_muster_findet_die_fehlende_kontozeile_und_aendert_nichts(tmp_path):
    con = m.leer(tmp_path / "d.sqlite")
    erw = kb.einrichten(con, tmp_path / "b")
    vorher = {t: [tuple(r) for r in con.execute(f"SELECT * FROM {t}")] for t in TABELLEN}
    ab = _ab(con)
    assert ab["ohne_zeile"] == [erw["fehlende_kontozeile"]] and ab["abweichungen"] == []
    offen = {r[0] for r in con.execute("""SELECT b.id FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto WHERE k.nummer = '999999903'
             AND b.wertpapier = 1 AND b.id NOT IN (SELECT bewegung_id FROM kontobewegung_buchung)""")}
    assert set(ab["zeilen_ohne_buchung"]) == offen
    verbunden = con.execute("""SELECT count(DISTINCT v.buchung_id) FROM kontobewegung_buchung v JOIN kontobewegung b ON b.id = v.bewegung_id
                               JOIN bankkonto k ON k.id = b.konto WHERE k.nummer = '999999903'""").fetchone()[0]
    assert ab["mit_zeile"] == verbunden > 0
    usd = _ab(con, A_USD, "USD")
    assert (usd["mit_zeile"], usd["ohne_zeile"], usd["abweichungen"]) == (1, [], [])               # Dividende in Dollar
    assert {t: [tuple(r) for r in con.execute(f"SELECT * FROM {t}")] for t in TABELLEN} == vorher


def test_anderes_buchungskonto_luecke_und_rand_nicht_erwartet(con, tmp_path):
    leer = [_auszug(A, [], bis="2026-03-31"), _auszug(A, [m.umsatz("2026-05-05", "1.00", "zahlungsverkehr")], von="2026-05-01", bis="2026-05-31",
                                                   alt="100.00", nummer="5")]     # April fehlt: der Saldo springt
    doks = _hoch(con, tmp_path, *leer, _kauf("1000001"), _kauf("1000002", konto=B, stueck="41"),
                 _kauf("1000003", valuta="2026-04-15", stueck="42"),               # in der Lücke
                 _kauf("1000004", valuta="2026-03-30", stueck="43"),               # am Rand: kann schon im fehlenden Auszug stehen
                 _kauf("1000005", valuta="2026-06-15", stueck="44"),               # nach dem letzten Auszug
                 _kauf("1000006", konto=None, stueck="45"))                        # Beleg nennt kein Konto
    assert _ab(con)["ohne_zeile"] == [_buchung(con, doks[2])]


def test_ausser_kraft_und_ohne_geldfluss_nicht_erwartet(con, tmp_path):
    _hoch(con, tmp_path, _auszug(A, []))
    fehlt = roh(con, "kauf", "2026-03-13", stueck_e6=1_000_000, netto_ct=10_000, quelle="hand")
    roh(con, "kauf", "2026-03-13", stueck_e6=1_000_000, netto_ct=10_000, quelle="hand", aktiv=0)
    roh(con, "einlieferung", "2026-03-13", stueck_e6=1_000_000, netto_ct=10_000, quelle="hand", einstand_quelle="eigen")
    roh(con, "vorabpauschale", "2026-03-13", netto_ct=0, brutto_ct=500, quelle="hand")
    roh(con, "split", "2026-03-13", verh_z=2, verh_n=1, quelle="hand")
    roh(con, "kauf", "2026-04-13", stueck_e6=1_000_000, netto_ct=10_000, quelle="hand")            # außerhalb der Auszüge
    assert _ab(con)["ohne_zeile"] == [fehlt]
    depots.konto_zuordnen(con, B, "eigen")
    _hoch(con, tmp_path, _auszug(B, []))                                          # zweites Eurokonto: von Hand nicht mehr eindeutig
    assert _ab(con)["ohne_zeile"] == [] and _ab(con, B)["ohne_zeile"] == []


def test_teilausfuehrungen_zaehlen_als_eine(con, tmp_path):
    beleg = _kauf("1000001", stueck="40")                                         # 40 × 25,50 + 9,90 = 1.029,90
    [dok] = _hoch(con, tmp_path, beleg)
    zeilen = [m.umsatz("2026-03-13", "-600.00", "kauf", valuta="2026-03-16", belegnummer="1000001", depot="01"),
              m.umsatz("2026-03-13", "-429.90", "kauf", valuta="2026-03-16", belegnummer="1000001", depot="01")]
    _hoch(con, tmp_path, _auszug(A, zeilen))
    assert con.execute("SELECT count(*) FROM kontobewegung_buchung WHERE buchung_id = ?", (_buchung(con, dok),)).fetchone()[0] == 2
    ab = _ab(con)
    assert (ab["mit_zeile"], ab["ohne_zeile"], ab["zeilen_ohne_buchung"], ab["abweichungen"]) == (1, [], [], [])


def _fremd(beleg, eur, kurs="1.0800", fw="1080.00"):
    """Kauf in Dollar, laut Beleg zum Devisenkurs in Euro umgerechnet und auf dem Eurokonto belastet."""
    e = _kauf(beleg)
    e["vorgaenge"][0].update(endbetrag=fw, endbetrag_waehrung="USD", endbetrag_eur=eur, devisenkurs=kurs, waehrung_fw="USD",
                             betrag_fw_netto=fw, fx_quelle="beleg", kurswert=fw, kurswert_waehrung="USD", kurs_waehrung="USD")
    return e


@pytest.mark.parametrize("zeile, gemeldet", [("-1000.00", None), ("-1000.01", None), ("-999.96", None), ("-1000.40", -0.40), ("-999.00", 1.00)])
def test_rundung_der_umrechnung_ist_kein_fehler(con, tmp_path, zeile, gemeldet):
    """1.080 Dollar zu 1,0800 sind 1.000,00 Euro; der auf vier Stellen gedruckte Kurs erlaubt rund fünf Cent Rundung."""
    doks = _hoch(con, tmp_path, _fremd("1000001", "1000.00"), _auszug(A, [
        m.umsatz("2026-03-13", zeile, "kauf", valuta="2026-03-16", belegnummer="1000001", depot="01")]))
    ab = _ab(con)
    assert ab["mit_zeile"] == 1 and ab["ohne_zeile"] == []
    ist = [(x["buchungen"], round(x["differenz_kw"] / 100, 2)) for x in ab["abweichungen"]]
    assert ist == ([] if gemeldet is None else [([_buchung(con, doks[0])], gemeldet)])


def test_ohne_umrechnung_zaehlt_jeder_cent(con, tmp_path):
    _hoch(con, tmp_path, _kauf("1000001"), _auszug(A, [
        m.umsatz("2026-03-13", "-1029.92", "kauf", valuta="2026-03-16", belegnummer="1000001", depot="01")]))
    [x] = _ab(con)["abweichungen"]
    assert (x["betrag_buchung_kw"], x["betrag_zeilen_kw"], x["differenz_kw"]) == (-102990, -102992, -2)


def test_drei_waehrungen_unter_einer_nummer(con, tmp_path):
    """Der Beleg in Dollar gehört zum Dollarkonto der Nummer: verglichen wird dort in Dollar, auf dem Eurokonto fehlt nichts."""
    con.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-03-13', 1.05, 'ezb')")
    con.commit()
    usd = _auszug(A, [m.umsatz("2026-03-13", "-1080.00", "kauf", valuta="2026-03-16", belegnummer="1000001", depot="01")], waehrung="USD")
    doks = _hoch(con, tmp_path, _fremd("1000001", "1000.00"), _fremd("1000002", "500.00", fw="540.00"),
                 _auszug(A, []), usd, _auszug(A, [], waehrung="CHF"))
    d = _ab(con, A, "USD")
    assert (d["mit_zeile"], d["ohne_zeile"], d["abweichungen"]) == (1, [_buchung(con, doks[1])], [])
    for w in ("EUR", "CHF"):
        assert (_ab(con, A, w)["mit_zeile"], _ab(con, A, w)["ohne_zeile"]) == (0, []), w


def test_route_mit_angaben_zu_jeder_buchung(tmp_path):
    env = ms.umgebung(tmp_path, muster=False, basis_url="https://depot.muster.test")
    con = db.oeffnen(ms.datenbank(env))
    erw = kb.einrichten(con, ms.datenbank(env).parent / "belege")
    with TestClient(ms.app(env), base_url="https://depot.muster.test", headers=ms.kopfzeilen(env)) as c:
        k = next(b for b in c.get("/api/bankkonten").json()["bankkonten"] if b["nummer"] == "…03")
        r = c.get(f"/api/bankkonten/{k['id']}/abgleich")
        d = r.json()
        assert "9999999" not in r.text
        [o] = d["ohne_zeile"]
        assert (o["buchung_id"], o["art"], o["datum"], o["valuta"], o["betrag"], o["waehrung"], o["isin"], o["depot"]) == (
            erw["fehlende_kontozeile"], "kauf", "2025-06-10", "2025-06-12", -256.0, "EUR", kb.ABR_ISIN, "eigen")
        ohne = c.get("/api/bewegungen", params={"konto": k["id"], "zustand": "ohne_buchung"}).json()
        assert [b["id"] for b in d["zeilen_ohne_buchung"]] == [b["id"] for b in ohne["bewegungen"]] and ohne["anzahl"] > 0
        assert c.get("/api/bankkonten/konto:999/abgleich").status_code == 404
        c.put(f"/api/bankkonten/{k['id']}", json={"umfang": "aus"})
        assert c.get(f"/api/bankkonten/{k['id']}/abgleich").status_code == 404                   # ausgeblendet: nichts zu zeigen
    con.close()

"""Nachweise gegen Verfälschungen des Codes: jede dieser Regeln hat hier einen eigenen Fall."""
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, depots
from lotwise.kern import buchen
from tests import test_einlesen_muster as m

NORD, KRAN = m.ISIN["nord"], m.ISIN["kran"]


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    depots.konto_zuordnen(c, "9999999 04", "eigen")
    yield c
    c.close()


@pytest.fixture
def ordner(tmp_path):
    return tmp_path / "b"


def ein(con, ordner, *extrakte):
    return annahme.einreichen(con, [(f"d{i}.pdf", m.datei(e)) for i, e in enumerate(extrakte)], ordner, lesen=m.lesen)["dateien"]


def bestaetigungen(con):
    return m.zahl(con, "SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung'")


def test_gleiche_nummer_anderes_depot_ist_keine_fassung(con, ordner):
    con.execute("UPDATE depot SET bank_nummern = '[\"999999999901\",\"999111111101\"]'")
    ein(con, ordner, m.abrechnung())
    assert ein(con, ordner, m.abrechnung(depot="999 1111111 01"))[0]["ergebnis"] == "pruefliste"


def test_storno_trifft_nur_das_original_seines_termins(con, ordner):
    ein(con, ordner, m.ertrag(zahltag="2026-05-24", ex_tag="2026-05-20"), m.ertrag(zahltag="2026-11-24", ex_tag="2026-11-20"))
    ein(con, ordner, m.ertrag(zahltag="2026-11-24", ex_tag="2026-11-20", storno=True, belegdatum="2026-12-01"))
    storniert = m.zahl(con, "SELECT o.datum FROM buchung s JOIN buchung o ON o.id = s.storno_von")
    assert storniert == "2026-11-24"


def test_eine_buchung_wird_nur_einmal_vom_konto_bestaetigt(con, ordner):
    ein(con, ordner, m.abrechnung())
    ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf", belegnummer="1000001")]))
    ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-14", "-1029.90", "kauf", belegnummer="1000001")], konto="9999999 04"))
    assert bestaetigungen(con) == 1


def test_ueberlappender_auszug_bucht_nicht_doppelt(con, ordner):
    a = m.umsatz("2026-03-10", "-45.00", "depotentgelt")
    ein(con, ordner, m.kontoauszug([dict(a)], nummer="1"))
    ein(con, ordner, m.kontoauszug([dict(a), m.umsatz("2026-03-20", "-12.00", "depotentgelt")], nummer="2", von="2026-03-10"))
    assert sorted(r[0] for r in con.execute("SELECT netto_ct FROM buchung")) == [-4500, -1200]


def test_zwei_gleiche_entgelte_im_selben_auszug_sind_zwei(con, ordner):
    ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-10", "-5.00", "depotentgelt"), m.umsatz("2026-03-10", "-5.00", "depotentgelt")]))
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 2


def test_konto_partner_braucht_die_valuta(con, ordner):
    ein(con, ordner, m.abrechnung(konto="9999999 03"))
    ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-20", "-1029.90", "kauf")]))
    assert bestaetigungen(con) == 0


def test_hand_partner_nur_im_tagesfenster(con, ordner):
    buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-01-02", "stueck": 40, "netto": 1030, "quelle": "hand"})
    ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf", stueck="40")]))
    assert bestaetigungen(con) == 0


def test_ezb_kurs_hoechstens_eine_woche_alt(con, ordner):
    db.schreibe(con, lambda c: c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-04-20', 0.9, 'ezb')"))
    e = m.ertrag(fx_quelle="ezb", waehrung_fw="USD", brutto_eur=None, netto_eur=None, kest_eur=None, betrag_fw_brutto="10.00",
                 betrag_fw_netto="8.00", brutto="10.00", steuern="2.00")
    e["vorgaenge"][0].update(brutto_waehrung="USD", netto_waehrung="USD")
    ein(con, ordner, e)
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 0
    assert m.zahl(con, "SELECT unterart FROM pruefpunkt WHERE status = 'offen'") == "devisenkurs_fehlt"


def test_isin_geht_vor_wkn(con, ordner):
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ0002', 'wkn', (SELECT id FROM papier WHERE isin = ?))", (KRAN,))
    ein(con, ordner, m.ertrag(isin=NORD))
    assert m.zahl(con, "SELECT p.isin FROM buchung b JOIN papier p ON p.id = b.papier_id") == NORD


def test_stueckzinsen_in_fremdwaehrung_gehen_nicht_ins_brutto(con, ordner):
    e = m.abrechnung(art="kauf", stueck="10", kurs="110.00")
    v = e["vorgaenge"][0]
    v.update(betraege=[{"rolle": "kurswert", "text": "Kurswert", "betrag": "1100.00", "waehrung": "USD"},
                       {"rolle": "stueckzinsen", "text": "Zinsen für 30 Zinstage", "betrag": "110.00", "waehrung": "USD"},
                       {"rolle": "gebuehr", "text": "Provision", "betrag": "11.00", "waehrung": "USD"}],
             kurswert="1100.00", kurswert_waehrung="USD", kurs_waehrung="USD", endbetrag="1221.00", endbetrag_waehrung="USD",
             endbetrag_eur="1110.00", devisenkurs="1.10", waehrung_fw="USD", betrag_fw_brutto="1100.00", betrag_fw_netto="1221.00",
             fx_quelle="beleg")
    ein(con, ordner, e)
    b = buchen.als_api(con, con.execute("SELECT id FROM buchung").fetchone()[0])
    assert (b["brutto"], b["stueckzinsen"], b["gebuehren"], b["netto"]) == (1000.0, 100.0, 10.0, 1110.0), json.dumps(b)


def test_zweites_gleiches_entgelt_im_ueberlappenden_auszug_ist_neu(con, ordner):
    e = m.umsatz("2026-03-10", "-5.00", "depotentgelt")
    ein(con, ordner, m.kontoauszug([dict(e)], nummer="1"))
    ein(con, ordner, m.kontoauszug([dict(e), dict(e)], nummer="2"))
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 2


def test_neu_lesen_mit_verschobenen_positionen(con, ordner):
    """Positionen verschieben sich beim neuen Lesen; maßgeblich ist der Umsatzschlüssel, nicht die Position."""
    a, b = m.umsatz("2026-03-10", "-50.00", "depotentgelt"), m.umsatz("2026-03-12", "-7.00", "depotentgelt")
    r = ein(con, ordner, m.kontoauszug([dict(a), dict(b), dict(b)]))[0]
    assert sorted(x[0] for x in con.execute("SELECT netto_ct FROM buchung")) == [-5000, -700, -700]
    neu = m.kontoauszug([m.umsatz("2026-03-01", "-33.00", "depotentgelt"), dict(a), dict(b), dict(b)])
    annahme.neu_lesen(con, r["dokument_id"], ordner, lesen=lambda d: {**m.lesen(d), "extrakt": neu})
    assert sorted(x[0] for x in con.execute("SELECT netto_ct FROM buchung")) == [-5000, -3300, -700, -700]
    from lotwise.einlesen import offen
    assert offen.offene_vorgaenge(con) == []
    assert sorted(x[0] for x in con.execute("SELECT position FROM beleg_bezug")) == [1, 2, 3, 4]


def test_ignorieren_zuruecknehmen_behaelt_bestandszeilen(con, ordner):
    ein(con, ordner, m.bestandsbericht([m.position(NORD, "10"), m.position(KRAN, "5", depot="07")]))
    p = con.execute("SELECT id FROM pruefpunkt WHERE unterart = 'neues_depot'").fetchone()[0]
    from lotwise.einlesen import antworten
    antworten.antworten(con, p, "ignorieren")
    assert m.zahl(con, "SELECT count(*) FROM bestand_bank") == 1
    z = [x for x in depots.zuordnungen(con) if x["ziel"] is None and x["art"] == "depot"][0]
    depots.ignorieren_zuruecknehmen(con, z["id"])
    assert m.zahl(con, "SELECT count(*) FROM bestand_bank") == 1          # wartet auf die Frage, verliert nichts
    from lotwise.einlesen import offen
    assert offen.offene_vorgaenge(con) == []


@pytest.mark.usefixtures("nur_fragen")
def test_ignoriertes_papier_hat_einen_weg_zurueck(con, ordner):
    ein(con, ordner, m.abrechnung(isin="ZZ00NEUE0077"))
    from lotwise.einlesen import antworten
    antworten.antworten(con, con.execute("SELECT id FROM pruefpunkt").fetchone()[0], "ignorieren")
    assert m.zahl(con, "SELECT grund FROM dokument") == "Papier ignoriert"
    z = [x for x in depots.zuordnungen(con) if x["art"] == "papier"]
    assert [(x["nummer"], x["ziel"]) for x in z] == [("ZZ00NEUE0077", None)]
    depots.ignorieren_zuruecknehmen(con, z[0]["id"])
    assert m.zahl(con, "SELECT art FROM pruefpunkt WHERE status = 'offen'") == "unbekanntes_papier"


def test_weiterer_nach_loeschen_des_ersten_bei_neuen_feldern(con, ordner):
    a = m.abrechnung(beleg="1", kurs="99.00", urteil="pruefen", gruende=["Rechenprobe: kurswert"], proben_ok=False)
    b = m.abrechnung(beleg="1")
    ein(con, ordner, a)
    r = ein(con, ordner, b)[0]
    from lotwise.einlesen import antworten
    antworten.antworten(con, r["pruefpunkte"][0]["id"], "weiterer")
    annahme.loeschen(con, 1, ordner)
    b2 = m.abrechnung(beleg="1", neues_feld="vom neuen Leser")
    assert ein(con, ordner, b2)[0]["ergebnis"] == "pruefliste"         # nie still doppelt
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 1


def test_volle_kontonummer_nicht_im_schluessel(con, ordner):
    r = ein(con, ordner, m.kontoauszug([m.umsatz("2026-03-10", "-50.00", "depotentgelt")]))[0]
    for (s,) in con.execute("SELECT schluessel FROM beleg_schluessel"):
        assert "9999999" not in s and "999999903" not in s


def test_depot_zu_mit_liste_ist_422(con, ordner):
    ein(con, ordner, m.abrechnung(depot="07"))
    from lotwise.einlesen import antworten
    from lotwise.kern.buchen import Fehler
    with pytest.raises(Fehler) as f:
        antworten.antworten(con, con.execute("SELECT id FROM pruefpunkt").fetchone()[0], "depot_zu", {"depot": ["eigen"]})
    assert f.value.status == 422

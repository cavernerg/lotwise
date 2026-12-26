"""Kontozeile, deren Beleg schon hochgeladen ist und nur noch wartet (Papier, Depot oder Summe nicht geklärt, Storno ohne Original): Nach der
Frist entsteht keine Frage „Beleg fehlt“. Die Zeile wartet sichtbar auf diesen Beleg und nennt die Frage, die ihn aufhält. Nur erfundene Daten."""
import datetime as dt
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, gruppen, konto, offen as kontrolle, pruefliste
from tests import test_einlesen_muster as m

NORD, WELT, NEU = m.ISIN["nord"], m.ISIN["welt"], "ZZ00WART0009"
KONTO = "9999999 03"
pytestmark = pytest.mark.usefixtures("nur_fragen")          # das unbekannte Papier hält hier den Beleg auf


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(c, KONTO, "eigen")
    c.commit()
    c.ordner = tmp_path / "b"
    yield c
    c.close()


def ein(con, *extrakte):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(extrakte)], con.ordner, lesen=m.lesen)["dateien"]


@pytest.fixture
def spaeter(con, monkeypatch):
    def fn(tage=15):
        tag = dt.date.today() + dt.timedelta(tage)
        monkeypatch.setattr(konto, "heute", lambda: tag)
        echt = getattr(kontrolle.offene_vorgaenge, "echt", kontrolle.offene_vorgaenge)
        neu = lambda c, heute=None, **kw: echt(c, heute or tag, **kw)       # noqa: E731
        neu.echt = echt
        monkeypatch.setattr(kontrolle, "offene_vorgaenge", neu)
        nachlauf(con)
    return fn


def nachlauf(con):
    db.schreibe(con, lambda c: c.execute("DELETE FROM einstellung WHERE schluessel = 'selbstkontrolle'"))
    annahme.wartende(con, abschnitt="auto")


def fragen(con, **w):
    alle = [pruefliste.als_api(con, r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' ORDER BY id").fetchall()]
    return [p for p in gruppen.offene(con, alle) if all(p.get(k) == v for k, v in w.items())]


def fehlt(con):
    return [p for p in fragen(con, art="beleg_fehlt") if p["unterart"] != "beleg_wartet"]


def bezug(con, dok):
    return [tuple(r) for r in con.execute("SELECT position, rolle FROM beleg_bezug WHERE dokument_id = ?", (dok,))]


def kauf(isin=NEU, beleg="7300211", **mehr):
    return m.abrechnung(isin=isin, datum="2026-03-13", stueck="14", kurs="31.20", gebuehren=("7.35",), beleg=beleg, konto=KONTO, **mehr)      # 444,15


def zeile(betrag="-444.15", kategorie="kauf", tag="2026-03-13", **mehr):
    return m.umsatz(tag, betrag, kategorie, **{"isin": NEU, "stueck": "14", "belegnummer": "7300211", **mehr})


# Je Fall: der wartende Beleg, seine Kontozeile und die Frage, die ihn aufhält
def _storno():
    return m.ertrag(isin=NORD, zahltag="2026-03-13", ex_tag="2026-03-11", stueck="14", brutto="9.80", steuern="2.45", storno=True, depot="01", buchungskonto=KONTO)


WARTET = {
    "papier": (kauf, zeile, "unbekanntes_papier"),
    "depot": (lambda: kauf(isin=NORD, depot="07"), lambda: zeile(isin=NORD, depot="01"), "neues_depot"),
    "summe": (lambda: kauf(isin=NORD, urteil="pruefen", gruende=("Rechenprobe endbetrag",)), lambda: zeile(isin=NORD), "rechenprobe"),
    "storno": (_storno, lambda: zeile("-7.35", "ertrag_storno", isin=NORD, belegnummer=None), "storno_ohne_original"),
}


@pytest.mark.parametrize("fall", WARTET)
@pytest.mark.parametrize("ohne_nummer", [False, True])
def test_kein_beleg_fehlt_solange_der_beleg_wartet(con, spaeter, fall, ohne_nummer):
    beleg, z, haelt = WARTET[fall]
    u = z()
    if ohne_nummer:
        u["belegnummer"] = None
    auszug, wartet = (r["dokument_id"] for r in ein(con, m.kontoauszug([u]), beleg()))
    spaeter()
    assert fehlt(con) == [] and kontrolle.offene_vorgaenge(con) == []
    (p,) = fragen(con, unterart="beleg_wartet")
    assert (p["dokument_id"], p["bereich"], p["wartet"], p["von_selbst"]) == (auszug, "wartend", True, True)
    assert p["wartet_auf"] and p["wartet_beleg"]["dokument_id"] == wartet
    q = pruefliste.zeile(con, p["wartet_beleg"]["frage_id"])
    assert q["status"] == "offen" and haelt in (q["art"], q["unterart"])
    assert p["id"] in pruefliste.wartende_ids(con)


def test_vor_der_frist_steht_gar_nichts_da(con):
    ein(con, m.kontoauszug([zeile()]), kauf())
    nachlauf(con)
    assert fragen(con, art="beleg_fehlt") == []


def test_wird_der_beleg_gebucht_ist_die_zeile_bestaetigt(con, spaeter):
    auszug, wartet = (r["dokument_id"] for r in ein(con, m.kontoauszug([zeile()]), kauf()))
    spaeter()
    antworten.antworten(con, fragen(con, art="unbekanntes_papier")[0]["id"], "anlegen", {"papier": {"name": "Warte AG"}})
    assert fragen(con) == [] and bezug(con, auszug) == [(1, "bestaetigung")] and bezug(con, wartet) == [(None, "haupt")]
    assert m.zahl(con, "SELECT loesung FROM pruefpunkt WHERE unterart = 'beleg_wartet'") == "von selbst"


@pytest.mark.parametrize("weg", ["ignorieren", "loeschen"])
def test_faellt_der_beleg_weg_fehlt_er_wirklich(con, spaeter, weg):
    _, wartet = (r["dokument_id"] for r in ein(con, m.kontoauszug([zeile(isin=NORD)]), WARTET["summe"][0]()))
    spaeter()
    if weg == "ignorieren":
        antworten.antworten(con, fragen(con, art="rechenprobe")[0]["id"], "ignorieren")
    else:
        annahme.loeschen(con, wartet, con.ordner)
    nachlauf(con)
    (p,) = fragen(con)
    assert (p["art"], p["unterart"]) == ("beleg_fehlt", "kauf")
    nachlauf(con)
    assert [x["id"] for x in fragen(con)] == [p["id"]]


def test_offene_frage_geht_in_warten_ueber_wenn_der_beleg_kommt(con, spaeter):
    ein(con, m.kontoauszug([zeile()]))
    spaeter()
    (alt,) = fehlt(con)
    ein(con, kauf())
    assert fehlt(con) == [] and len(fragen(con, unterart="beleg_wartet")) == 1
    assert m.zahl(con, "SELECT loesung FROM pruefpunkt WHERE id = ?", alt["id"]) == "von selbst"


def test_offene_frage_wartet_ab_dem_naechsten_schreiben(con, spaeter, monkeypatch):
    from lotwise.einlesen import wartebeleg
    with monkeypatch.context() as mp:
        mp.setattr(wartebeleg, "zu", lambda *a, **kw: None)
        ein(con, m.kontoauszug([zeile()]), kauf())
        spaeter()
    assert len(fehlt(con)) == 1
    stand = db.einstellung(con, konto.STAND)
    stand.pop("wartend")                                          # ein Merker ohne dieses Feld
    con.execute("UPDATE einstellung SET wert = ? WHERE schluessel = ?", (json.dumps(stand), konto.STAND))
    con.commit()
    nachlauf(con)
    assert fehlt(con) == [] and len(fragen(con, unterart="beleg_wartet")) == 1


def test_anderer_betrag_ist_ein_anderer_vorgang(con, spaeter):
    ein(con, m.kontoauszug([zeile("-612.40")]), kauf())
    spaeter()
    assert len(fehlt(con)) == 1 and fragen(con, unterart="beleg_wartet") == []


@pytest.mark.parametrize("mehr", [{"tag": "2026-03-25"}, {"betrag": "-444.16"}, {"isin": WELT}])
def test_ohne_nummer_muessen_papier_tag_und_betrag_passen(con, spaeter, mehr):
    e = kauf()
    e["vorgaenge"][0]["buchungskonto"] = "9999999 08"                          # sonst passte schon das Konto
    ein(con, m.kontoauszug([zeile(**{"belegnummer": None, **mehr})]), e)
    spaeter()
    assert len(fehlt(con)) == 1


def test_papier_tag_und_betrag_genuegen(con, spaeter):
    e = kauf()
    e["vorgaenge"][0]["buchungskonto"] = "9999999 08"
    ein(con, m.kontoauszug([zeile(belegnummer=None, tag="2026-03-16")]), e)
    spaeter()
    assert fehlt(con) == [] and len(fragen(con, unterart="beleg_wartet")) == 1


def test_ein_wartender_beleg_steht_nur_fuer_eine_zeile(con, spaeter):
    ein(con, m.kontoauszug([zeile(belegnummer=None), {**zeile(belegnummer=None), "text": "andere Zeile"}]), kauf())
    spaeter()
    assert len(fehlt(con)) == 1 and len(fragen(con, unterart="beleg_wartet")) == 1


def test_teilausfuehrungen_warten_zusammen(con, spaeter):
    ein(con, m.kontoauszug([zeile("-300.00", belegnummer=None, stueck="9"), zeile("-144.15", belegnummer=None, stueck="5")]), kauf())
    spaeter()
    assert fehlt(con) == [] and len(fragen(con, unterart="beleg_wartet")) == 2
    antworten.antworten(con, fragen(con, art="unbekanntes_papier")[0]["id"], "anlegen", {"papier": {"name": "Warte AG"}})
    assert fragen(con) == []


@pytest.mark.parametrize("reihenfolge", ["auszug_zuerst", "beleg_zuerst", "zusammen"])
def test_die_reihenfolge_des_hochladens_ist_gleich(con, spaeter, reihenfolge):
    a, b = m.kontoauszug([zeile()]), kauf()
    if reihenfolge == "zusammen":
        ein(con, a, b)
    else:
        for e in (a, b) if reihenfolge == "auszug_zuerst" else (b, a):
            ein(con, e)
    spaeter()
    assert sorted((p["art"], p["unterart"], p["bereich"]) for p in fragen(con)) == [("beleg_fehlt", "beleg_wartet", "wartend"),
                                                                                  ("unbekanntes_papier", None, "papiere")]


# --- Überverkauf ---

def _verkauf(**mehr):
    return m.abrechnung(art="verkauf", isin=NORD, datum="2026-04-02", stueck="14", kurs="33.10", beleg="7300388", konto=KONTO, **mehr)


def test_ueberverkauf_nennt_den_wartenden_kauf(con):
    wartet = ein(con, WARTET["summe"][0](), _verkauf())[0]["dokument_id"]
    (p,) = fragen(con, unterart="ueberverkauf")
    assert p["bereich"] == "wartend" and p["wartet_beleg"]["dokument_id"] == wartet and "hochgeladen" in p["wartet_auf"]
    assert pruefliste.zeile(con, p["wartet_beleg"]["frage_id"])["art"] == "rechenprobe"
    antworten.antworten(con, p["wartet_beleg"]["frage_id"], "ignorieren")
    (p,) = fragen(con, unterart="ueberverkauf")
    assert p["wartet_beleg"] is None and "hochgeladen" not in p["wartet_auf"]


def test_ueberverkauf_ohne_wartenden_kauf_bleibt_wie_er_ist(con):
    ein(con, _verkauf())
    (p,) = fragen(con)
    assert (p["unterart"], p["bereich"], p["wartet_beleg"]) == ("ueberverkauf", "wartend", None)
    assert "hochgeladen" not in p["wartet_auf"]

"""Pflichttest: je Papier gleiche Zahlungssumme auf den Cent und gleiche Rendite seit Kauf (1e-9) für fifo,
lifo und anteilig; dazu Eigenschaften (Bestand = Summe Rest, Split erhält Einstand)."""
import datetime as dt
from fractions import Fraction

from hypothesis import HealthCheck, given, settings, strategies as st

from lotwise.kern.ableitung import FOLGEN, ableiten, bestand
from tests import referenz
from tests.muster.depot import kein_kurs, leere_db, papier, roh

MIO = 10**6
ISINS = ["ZZ00FOLG0001", "ZZ00FOLG0002", "ZZ00FOLG0003"]
KURS = {"ZZ00FOLG0001": 123.45, "ZZ00FOLG0002": 7.89, "ZZ00FOLG0003": 1500.0}


@st.composite
def ablauf(draw):
    """Gültige Folge: Käufe (auch gleicher Tag mit/ohne Uhrzeit), Teilverkäufe ohne Überverkauf, Erträge, Splits."""
    tag, zeilen, bestand_ = dt.date(2018, 1, 2), [], {}
    for i in range(1, draw(st.integers(3, 14)) + 1):
        tag += dt.timedelta(draw(st.integers(0, 40)))
        p = draw(st.integers(1, len(ISINS)))
        zeit = draw(st.one_of(st.none(), st.sampled_from(["09:00:00", "12:30:00", "17:45:00"])))
        habe = bestand_.get(p, Fraction(0))
        wahl = draw(st.sampled_from(["kauf", "kauf", "verkauf", "dividende", "split"]))
        if wahl == "verkauf" and habe > 400:
            n = draw(st.integers(1, int(habe) - 300))   # Rest bleibt über der Staubgrenze (100 Millionstel)
            zeilen.append(("verkauf", tag, p, dict(zeit=zeit, stueck_e6=n, netto_ct=draw(st.integers(0, 10**7)),
                                                   gebuehren_ct=draw(st.integers(0, 2000)), steuern_ct=draw(st.integers(0, 5000)))))
            bestand_[p] = habe - n
        elif wahl == "dividende" and habe:
            zeilen.append(("dividende", tag + dt.timedelta(3), p, dict(ex_tag=tag.isoformat(), netto_ct=draw(st.integers(-500, 50000)))))
        elif wahl == "split" and habe:
            tag += dt.timedelta(1)   # Split wirkt nur auf Buchungen vor seinem Tag
            z, n = draw(st.sampled_from([(2, 1), (3, 1), (1, 3), (5, 2), (1, 10)]))
            zeilen.append(("split", tag, p, dict(verh_z=z, verh_n=n)))
            bestand_[p] = habe * z / n
        else:
            n = draw(st.integers(1, 500)) * MIO + draw(st.sampled_from([0, 500000, 123400, 1]))
            zeilen.append(("kauf", tag, p, dict(zeit=zeit, stueck_e6=n, netto_ct=draw(st.integers(0, 10**7)))))
            bestand_[p] = habe + n
    return zeilen


def baue(zeilen):
    con = leere_db(":memory:")
    for i, isin in enumerate(ISINS, 1):
        papier(con, isin, pid=i)
    for nr, (art, tag, p, f) in enumerate(zeilen, 1):
        roh(con, art, tag.isoformat() if hasattr(tag, "isoformat") else tag, papier_id=p, id=nr, **f)
    return con


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(ablauf())
def test_alle_folgen_gleiche_summen_und_rendite(zeilen):
    con = baue(zeilen)
    je = {f: ableiten(con, kein_kurs, f) for f in FOLGEN}
    for isin in ISINS:
        teil = {f: [t for t in e.tranchen if t["isin"] == isin] for f, e in je.items()}
        summen = {f: referenz.summe_ct(t) for f, t in teil.items()}
        assert len(set(summen.values())) == 1, summen
        rest = {f: round(sum(t["rest"] for t in ts) * MIO) for f, ts in teil.items()}
        assert len(set(rest.values())) == 1, rest
        pa = [referenz.rechne(ts, KURS, "2026-12-15")["pa"] for ts in teil.values()]
        if None not in pa:
            assert max(pa) - min(pa) < 1e-9, pa
    assert all(e.ueberverkauf == {} for e in je.values())
    assert ableiten(con, kein_kurs, "fifo") == je["fifo"]  # zurück auf FIFO ergibt exakt den alten Stand


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(ablauf())
def test_bestand_gleich_summe_rest_und_split_erhaelt_einstand(zeilen):
    con = baue(zeilen)
    e = ableiten(con, kein_kurs)
    for i, isin in enumerate(ISINS, 1):
        rest = round(sum(t["rest"] for t in e.tranchen if t["isin"] == isin) * MIO)
        assert bestand(con, "eigen", i, "2099-12-31") == rest
    assert round(sum(t["einstand"] for t in e.tranchen) * 100) == sum(f["netto_ct"] for a, _, _, f in zeilen if a == "kauf")
    for t in e.tranchen:
        assert abs(t["stueck"] - t["stueck_orig"] * t["faktor"]) <= 0.5e-6 + 1e-9
        assert sum(a["stueck"] for a in t["abgaenge"]) <= t["stueck"] + 1e-9

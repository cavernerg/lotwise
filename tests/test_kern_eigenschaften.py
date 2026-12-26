"""Eigenschaften: Nr. 6 (Handeingabe vor dem Beleg ändert nichts) und Nr. 8 (Korrektur/Rücknahme,
Verknüpfen/Lösen führen zurück zum Ausgangszustand)."""
import datetime as dt

from hypothesis import HealthCheck, assume, given, settings, strategies as st

from lotwise.kern import buchen, kandidaten
from lotwise.kern.ableitung import ableiten
from lotwise.kern.verknuepfen import loesen, verknuepfen
from tests import referenz
from tests.muster.depot import dokument, kein_kurs, leere_db, papier
from tests.test_kern_folge import ablauf, baue

ISIN = "ZZ00EIGN0001"
EINSTELLUNGEN = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture])


@st.composite
def belege(draw):
    """Kaufbelege mindestens 11 Tage auseinander, verschiedene Stückzahlen; je Beleg: vorher von Hand erfasst?"""
    tag, aus, stuecke = dt.date(2020, 1, 2), [], set()
    for _ in range(draw(st.integers(1, 6))):
        tag += dt.timedelta(draw(st.integers(11, 60)))
        n = draw(st.integers(1, 300).filter(lambda x: x not in stuecke))
        stuecke.add(n)
        brutto = draw(st.integers(100, 10**6))
        geb = draw(st.integers(0, 3000))
        aus.append(dict(datum=tag.isoformat(), stueck=n, brutto=brutto / 100, gebuehren=geb / 100, netto=(brutto + geb) / 100,
                        hand=draw(st.booleans()), versatz=draw(st.integers(-3, 3)), zeit=draw(st.sampled_from([None, "10:00:00"]))))
    verkauf = draw(st.integers(1, sum(b["stueck"] for b in aus)))
    return aus, verkauf


def neue():
    con = leere_db(":memory:")
    papier(con, ISIN, pid=1)
    return con


def kauf(b, **f):
    return {"art": "kauf", "isin": ISIN, "datum": b["datum"], "stueck": b["stueck"], "brutto": b["brutto"], "gebuehren": b["gebuehren"],
            "netto": b["netto"], **({"zeit": b["zeit"]} if b["zeit"] else {}), **f}


def ohne_kennung(e):
    weg = {"id", "buchung_id", "herkunft", "quelle", "ohne_beleg", "beleg", "korrigiert", "notiz"}
    aus = [{k: ([{x: y for x, y in a.items() if x not in weg} for a in v] if isinstance(v, list) else v)
            for k, v in t.items() if k not in weg} for t in e.tranchen]
    return sorted(aus, key=lambda t: (t["datum"], t["zeit"] or ""))   # IDs unterscheiden sich, die Werte nicht


@EINSTELLUNGEN
@given(belege())
def test_handeingabe_vor_dem_beleg_aendert_das_ergebnis_nicht(daten):
    liste, verkauf = daten
    nur_beleg, mit_hand = neue(), neue()
    hand_id = {}
    for i, b in enumerate(liste):
        if b["hand"]:
            d = (dt.date.fromisoformat(b["datum"]) + dt.timedelta(b["versatz"])).isoformat()
            hand_id[i] = buchen.anlegen(mit_hand, {"art": "kauf", "isin": ISIN, "datum": d, "stueck": b["stueck"], "netto": float(round(b["netto"]))})
    for i, b in enumerate(liste):
        dokument(nur_beleg, i + 1)
        buchen.anlegen(nur_beleg, kauf(b, quelle="import"), [{"dokument_id": i + 1}])
        dokument(mit_hand, i + 1)
        zeile, _ = buchen.aus_api(mit_hand, kauf(b, quelle="import"))
        treffer = kandidaten.suche(mit_hand, {**zeile, "id": None})
        if b["hand"]:
            assert kandidaten.entscheide(treffer) == "verknuepfen" and treffer[0]["buchung_id"] == hand_id[i]
            verknuepfen(mit_hand, hand_id[i], i + 1, {k: v for k, v in kauf(b).items() if k not in ("isin",)})
        else:
            assert kandidaten.entscheide(treffer) == "neu"
            buchen.anlegen(mit_hand, kauf(b, quelle="import"), [{"dokument_id": i + 1}])
    for c in (nur_beleg, mit_hand):
        buchen.anlegen(c, {"art": "verkauf", "isin": ISIN, "datum": "2025-01-02", "stueck": verkauf, "netto": 1234.56})
    a, b = ableiten(nur_beleg, kein_kurs), ableiten(mit_hand, kein_kurs)
    # Restcent gehen bei Gleichstand an die kleinere Tranchen-ID; die IDs unterscheiden sich, also je Zeile ±1 Cent
    geld = ("brutto", "netto", "gebuehren", "steuern")
    for x, y in zip(ohne_kennung(a), ohne_kennung(b), strict=True):
        for ax, ay in zip(x.pop("abgaenge"), y.pop("abgaenge"), strict=True):
            assert all(abs(ax.pop(f) - ay.pop(f)) <= 0.011 for f in geld) and ax == ay
        assert x == y
    assert referenz.summe_ct(a.tranchen) == referenz.summe_ct(b.tranchen)
    ids = [t["id"] for t in b.tranchen]
    assert all(h in ids for h in hand_id.values()) and len(ids) == len(liste)


@EINSTELLUNGEN
@given(ablauf(), st.data())
def test_korrektur_und_ruecknahme_fuehren_zurueck(zeilen, data):
    con = baue(zeilen)
    vorher_e = ableiten(con, kein_kurs)
    vorher_b = [tuple(r) for r in con.execute("SELECT * FROM buchung ORDER BY id")]
    ziel = data.draw(st.sampled_from([(i, art) for i, (art, *_) in enumerate(zeilen, 1) if art in ("kauf", "verkauf", "dividende")]))
    bid, art = ziel
    tag = con.execute("SELECT datum FROM buchung WHERE id = ?", (bid,)).fetchone()[0]
    neu = data.draw(st.sampled_from([{"netto": 1.23}, {"datum": (dt.date.fromisoformat(tag) + dt.timedelta(30)).isoformat()},
                                     {"notiz": "x"}, {"aktiv": 0}]))
    try:
        ids = buchen.ausser_kraft(con, bid, "Probe") if neu == {"aktiv": 0} else buchen.korrigieren(con, bid, neu, "Probe")
    except buchen.Konflikt:
        assume(False)
    assume(ids)                                     # „Korrektur“ auf denselben Wert ändert nichts und hat nichts zum Zurücknehmen
    buchen.ruecknehmen(con, ids[0], "zurück")
    assert ableiten(con, kein_kurs) == vorher_e
    assert [tuple(r) for r in con.execute("SELECT * FROM buchung ORDER BY id")] == vorher_b


@EINSTELLUNGEN
@given(belege())
def test_verknuepfen_und_loesen_fuehren_zurueck(daten):
    liste, verkauf = daten
    con = neue()
    ids = [buchen.anlegen(con, {"art": "kauf", "isin": ISIN, "datum": b["datum"], "stueck": b["stueck"], "netto": float(round(b["netto"]))})
           for b in liste]
    buchen.anlegen(con, {"art": "verkauf", "isin": ISIN, "datum": "2025-01-02", "stueck": verkauf, "netto": 99.0})
    vorher = ableiten(con, kein_kurs), [tuple(r)[:-1] for r in con.execute("SELECT * FROM buchung ORDER BY id")]
    for i, b in enumerate(liste):
        dokument(con, i + 1)
        verknuepfen(con, ids[i], i + 1, {k: v for k, v in kauf(b).items() if k != "isin"})
    for i in reversed(range(len(liste))):
        loesen(con, ids[i], i + 1, "Probe")
    assert (ableiten(con, kein_kurs), [tuple(r)[:-1] for r in con.execute("SELECT * FROM buchung ORDER BY id")]) == vorher

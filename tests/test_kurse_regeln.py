"""Plausibilitätsregeln (Faktor 100, Ausreißer, Sprung) auf erfundenen Reihen in Handelswährung."""
import datetime as dt

from lotwise.kurse import regeln


def reihe(werte, start="2026-01-05"):
    d = dt.date.fromisoformat(start)
    aus = []
    for w in werte:
        while d.weekday() >= 5:
            d += dt.timedelta(1)
        aus.append((d.isoformat(), w))
        d += dt.timedelta(1)
    return aus


def status(werte, **kw):
    return [s for _, s, _ in regeln.pruefe(reihe(werte), **kw)[0]]


def kurse(werte, **kw):
    return [k for _, _, k in regeln.pruefe(reihe(werte), **kw)[0]]


def arten(werte, **kw):
    return [(m["art"], m["unterart"]) for m in regeln.pruefe(reihe(werte), **kw)[1]]


def test_normale_reihe_still():
    assert status([100, 101, 99, 102, 100, 98]) == ["ok"] * 6
    assert arten([100, 101, 99, 102, 100, 98]) == []


def test_faktor100_einzeltag_korrigiert_ohne_meldung():
    w = [100, 101, 1.02, 100, 99, 100]
    assert status(w) == ["ok", "ok", "korrigiert", "ok", "ok", "ok"]
    assert kurse(w)[2] == 102.0
    assert arten(w) == []


def test_faktor100_nach_oben_wird_geteilt():
    assert kurse([5.0, 5.05, 498.0, 5.1, 5.0])[2] == 4.98


def test_einheitenwechsel_nach_fuenf_handelstagen_gesperrt():
    w = [500, 505, 5.1, 5.0, 5.05, 5.0, 5.02, 5.04, 5.03]
    s = status(w)
    assert s[:2] == ["ok", "ok"] and set(s[2:]) == {"gesperrt"}
    assert arten(w) == [("kurs_unplausibel", "einheitenwechsel")]


def test_faktor100_am_ende_vorlaeufig_korrigiert():
    # weniger als 5 Folgetage: noch nicht entscheidbar, verwendbar korrigiert, keine Meldung
    w = [500, 505, 5.1, 5.0]
    assert status(w) == ["ok", "ok", "korrigiert", "korrigiert"]
    assert arten(w) == []


def test_eintagesausreisser_mit_vortag_gefuellt():
    w = [100, 101, 140, 100, 99, 100]
    assert status(w)[2] == "ausreisser"
    assert kurse(w)[2] == 101
    assert arten(w) == []


def test_echter_absturz_bleibt_und_meldet_grossen_sprung():
    w = [100, 101, 30, 28, 29, 27]
    assert status(w) == ["ok"] * 6
    assert kurse(w) == w
    assert arten(w) == [("kapitalmassnahme", "split_verdacht")]


def test_sprung_unter_grosser_schwelle_ohne_meldung():
    w = [100, 101, 70, 69, 71]
    assert status(w) == ["ok"] * 5 and arten(w) == []


def test_sprung_am_letzten_tag_ist_verdacht():
    assert status([100, 101, 70]) == ["ok", "ok", "verdacht"]


def test_split_erklaert_sprung():
    w = [100, 101, 50.5, 50, 51, 50]
    assert status(w, splits=["2026-01-07"]) == ["ok"] * 6
    assert arten(w, splits=["2026-01-07"]) == []


def test_split_einen_tag_daneben_erklaert_auch():
    assert arten([100, 101, 50.5, 50, 51, 50], splits=["2026-01-08"]) == []


def test_meldungen_nur_ab_grenze():
    w = [100, 101, 30, 28, 29, 27]
    assert arten(w, melden_ab="2026-01-08") == []


def test_unechter_split():
    assert regeln.unechter_split(51, 50) and regeln.unechter_split(1054, 1000)
    assert not regeln.unechter_split(2, 1) and not regeln.unechter_split(1, 10) and not regeln.unechter_split(3, 2)


def test_gleiche_waehrung():
    assert regeln.gleiche_waehrung("GBp", "GBP") and regeln.gleiche_waehrung("USD", "USD")
    assert not regeln.gleiche_waehrung("USD", "EUR")

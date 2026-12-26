"""Wann ein Anlass hinausgeht und wie gebündelt wird: Sammelfenster, Ruhezeit über Mitternacht und an beiden Umstellungen
der Sommerzeit, Höchstzahl je Tag schiebt auf den nächsten Morgen, eine Sendung je Meldeweg."""
import datetime as dt
import zoneinfo

from lotwise.meldungen import zustellung

ZONE = zoneinfo.ZoneInfo("Europe/Berlin")


def ort(*a):
    return dt.datetime(*a, tzinfo=ZONE)


def _f(erstellt, jetzt=None, von="22:00", bis="07:00", sammel=5, gesendet=0, hoechst=10):
    return zustellung.faellig(erstellt, jetzt or erstellt, von, bis, ZONE, sammel, gesendet, hoechst)


def test_sammelfenster_tagsueber():
    assert _f(ort(2026, 12, 21, 14, 0)) == ort(2026, 12, 21, 14, 5)


def test_ruhezeit_ueber_mitternacht():
    assert _f(ort(2026, 12, 21, 23, 20)) == ort(2026, 12, 22, 7, 0)      # Abendmeldung aus dem Kurslauf
    assert _f(ort(2026, 12, 22, 3, 0)) == ort(2026, 12, 22, 7, 0)
    assert _f(ort(2026, 12, 21, 21, 57)) == ort(2026, 12, 22, 7, 0)      # Sammelfenster endet in der Ruhezeit
    assert _f(ort(2026, 12, 21, 21, 50)) == ort(2026, 12, 21, 21, 55)
    assert _f(ort(2026, 12, 22, 7, 0)) == ort(2026, 12, 22, 7, 5)


def test_ruhezeit_am_tag_und_ohne_ruhezeit():
    assert _f(ort(2026, 12, 21, 12, 30), von="12:00", bis="14:00") == ort(2026, 12, 21, 14, 0)
    assert _f(ort(2026, 12, 21, 23, 20), von="00:00", bis="00:00") == ort(2026, 12, 21, 23, 25)


def test_sommerzeit_beginnt():
    """In der Nacht zum 29.03.2026 springt die Uhr von 2 auf 3 Uhr: 7 Uhr Ortszeit ist dann 5 Uhr UTC statt 6 Uhr."""
    f = _f(ort(2026, 3, 28, 23, 0))
    assert f == ort(2026, 3, 29, 7, 0) and f.astimezone(dt.UTC).hour == 5


def test_sommerzeit_endet():
    """In der Nacht zum 25.10.2026 läuft 2 bis 3 Uhr zweimal: 7 Uhr Ortszeit ist 6 Uhr UTC."""
    f = _f(ort(2026, 10, 24, 23, 0))
    assert f == ort(2026, 10, 25, 7, 0) and f.astimezone(dt.UTC).hour == 6
    # Anlass um 2:30 in der zweiten Stunde (fold=1) wartet ebenfalls bis 7 Uhr
    assert _f(dt.datetime(2026, 10, 25, 2, 30, fold=1, tzinfo=ZONE)) == ort(2026, 10, 25, 7, 0)


def test_hoechstzahl_schiebt_auf_den_naechsten_morgen():
    assert _f(ort(2026, 12, 21, 14, 0), gesendet=10) == ort(2026, 12, 22, 7, 0)
    assert _f(ort(2026, 12, 21, 14, 0), gesendet=9) == ort(2026, 12, 21, 14, 5)
    assert _f(ort(2026, 12, 21, 14, 0), gesendet=10, von="00:00", bis="00:00") == ort(2026, 12, 22, 0, 0)


def test_faellig_in_utc_eingabe():
    e = ort(2026, 12, 21, 14, 0).astimezone(dt.UTC)
    assert _f(e) == ort(2026, 12, 21, 14, 5)


def test_ruhezeit_gilt_auch_fuer_nachgeholtes():
    """Um 15 Uhr entstanden, Lotwise startet um 2 Uhr nachts wieder: Die Nachricht wartet bis zum Ende der Ruhezeit."""
    assert _f(ort(2026, 12, 21, 15, 0), jetzt=ort(2026, 12, 22, 2, 0)) == ort(2026, 12, 22, 7, 0)
    assert _f(ort(2026, 12, 21, 15, 0), jetzt=ort(2026, 12, 22, 9, 0)) <= ort(2026, 12, 22, 9, 0)

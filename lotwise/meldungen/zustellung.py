"""Wann ein Anlass hinausgeht. Reine Funktionen; Zeiten als datetime mit Zeitzone. Gebündelt wird im Melder (_buendeln).

- Sammelfenster: frühestens sammel_min Minuten nach dem Entstehen; was in dieser Zeit dazukommt, geht in dieselbe Nachricht.
- Ruhezeit (Ortszeit der App, auch über Mitternacht): was hineinfällt, wartet bis zu ihrem Ende. von == bis: keine Ruhezeit.
- Tageshöchstzahl je Meldeweg: ist sie heute erreicht, geht es am nächsten Morgen (Ende der Ruhezeit) als eine Nachricht."""
import datetime as dt


def _uhr(text):
    h, m = map(int, text.split(":"))
    return dt.time(h, m)


def _ort(tag, uhr, zone):
    return dt.datetime.combine(tag, uhr, tzinfo=zone)


def ruhe_ende(t, ruhe_von, ruhe_bis, zone):
    """Ende der Ruhezeit, wenn t (mit Zeitzone) hineinfällt, sonst None."""
    von, bis = _uhr(ruhe_von), _uhr(ruhe_bis)
    if von == bis:
        return None
    o = t.astimezone(zone)
    uhr = o.time().replace(fold=0)
    if von < bis:
        return _ort(o.date(), bis, zone) if von <= uhr < bis else None
    if uhr >= von:
        return _ort(o.date() + dt.timedelta(days=1), bis, zone)
    if uhr < bis:
        return _ort(o.date(), bis, zone)
    return None


def naechster_morgen(jetzt, ruhe_bis, zone):
    """Der nächste Tag (Ortszeit) zum Ende der Ruhezeit."""
    return _ort(jetzt.astimezone(zone).date() + dt.timedelta(days=1), _uhr(ruhe_bis), zone)


def faellig(erstellt, jetzt, ruhe_von, ruhe_bis, zone, sammel_min, heute_gesendet, max_tag) -> dt.datetime:
    """Frühester Zeitpunkt, zu dem ein Anlass hinausgeht. Nie vor jetzt: Was nach einem Ausfall nachgeholt wird, wartet die
    Ruhezeit ab, in die es heute fällt."""
    t = max(erstellt.astimezone(dt.UTC) + dt.timedelta(minutes=sammel_min), jetzt.astimezone(dt.UTC))
    if max_tag is not None and heute_gesendet >= max_tag:
        t = max(t, naechster_morgen(jetzt, ruhe_bis, zone).astimezone(dt.UTC))
    ende = ruhe_ende(t, ruhe_von, ruhe_bis, zone)
    return (ende or t).astimezone(zone)

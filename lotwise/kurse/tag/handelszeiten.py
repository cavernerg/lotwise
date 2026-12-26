"""Handelszeiten der Plätze (Ortszeit Frankfurt, Montag bis Freitag). Feiertage ohne Kalender: Wurde BEGINN_MIN Minuten nach Beginn an
einem Platz noch gar nichts gehandelt, gilt er für den Tag als geschlossen (lauf.py). Es zählt, wie weit die Dateien gelesen sind, nicht
die Uhr: Kommen sie verspätet, ist noch nichts entschieden."""
import datetime as dt
import zoneinfo

ZONE = zoneinfo.ZoneInfo("Europe/Berlin")
ZEITEN = {"Tradegate": (dt.time(7, 30), dt.time(22)), "Xetra": (dt.time(9), dt.time(17, 30)), "Frankfurt": (dt.time(8), dt.time(22))}
BEGINN_MIN = 45


def offen(platz, zeit: dt.datetime) -> bool:
    d = zeit.astimezone(ZONE)
    von, bis = ZEITEN[platz]
    return d.weekday() < 5 and von <= d.time() < bis


def anlauf_vorbei(platz, zeit: dt.datetime) -> bool:
    d = zeit.astimezone(ZONE)
    return d >= dt.datetime.combine(d.date(), ZEITEN[platz][0], ZONE) + dt.timedelta(minutes=BEGINN_MIN)

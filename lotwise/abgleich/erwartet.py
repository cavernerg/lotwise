"""Erwartete Ausschüttung fehlt: Das Papier ist gehalten, im selben Monat des Vorjahrs kam eine Ausschüttung, und vom Monat davor
bis zum Monat danach kam keine. Nur Anzeige und Meldung, nie ein Prüfpunkt. Liest nur."""
import datetime as dt

from lotwise.kern.ableitung import MENGEN_SPALTEN, STAUB_E6, _buchungen, _Papiere, bestaende

ERWARTET = ("dividende", "ausschuettung", "kupon", "kapitalrueckzahlung")
ERFUELLT = ERWARTET + ("wahldividende", "sachdividende")       # in Aktien statt in Geld: auch gekommen


def monat_plus(monat, n) -> str:
    """'2026-11' und 2 -> '2027-01'."""
    m = int(monat[:4]) * 12 + int(monat[5:7]) - 1 + n
    return f"{m // 12:04d}-{m % 12 + 1:02d}"


def _letzter_tag(monat) -> str:
    return (dt.date.fromisoformat(monat_plus(monat, 1) + "-01") - dt.timedelta(1)).isoformat()


def ausgeblieben(con, monat) -> list[int]:
    """Papiere (heutige Kennung), denen die Ausschüttung des Monats 'JJJJ-MM' fehlt. Sinnvoll, sobald der Monat danach vorbei ist.
    Gehalten heißt: am Ende des Monats davor und am Ende des Monats danach im Bestand."""
    buchungen, _ = _buchungen(con, spalten=MENGEN_SPALTEN)
    pap = _Papiere(buchungen, [])
    im = {}                                                  # (Papier, Monat) -> Arten
    for b in buchungen:
        if b["art"] in ERFUELLT:
            im.setdefault((pap.heute(b["papier_id"]), b["datum"][:7]), set()).add(b["art"])
    tage = [_letzter_tag(monat_plus(monat, -1)), _letzter_tag(monat_plus(monat, 1))]
    gehalten = []
    for stand in bestaende(buchungen, pap, tage).values():
        je = {}
        for (_, p), n in stand.items():
            je[pap.heute(p)] = je.get(pap.heute(p), 0) + n
        gehalten.append({p for p, n in je.items() if n > STAUB_E6})
    return sorted(p for p in gehalten[0] & gehalten[1]
                  if im.get((p, monat_plus(monat, -12)), set()) & set(ERWARTET)
                  and not any((p, monat_plus(monat, i)) in im for i in (-1, 0, 1)))

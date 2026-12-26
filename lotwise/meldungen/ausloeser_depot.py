"""Auslöser der Gruppe Depot, geprüft nach dem Kurslauf und nach Änderungen am Depot:
- depot_hoch: neuer Höchststand der Wertentwicklung, für alles oder ein Depot. Nach einer Meldung erst wieder, wenn sie um den
  Abstand unter dem Höchststand lag: sonst käme in guten Wochen jeden Tag eine.
- depot_rueckgang: die Wertentwicklung liegt ab x Prozent unter ihrem Höchststand.
- depot_anteil: ein Papier macht ab x Prozent des ganzen Depotwerts aus.
Papiere ohne Kaufpreis zählen in allen dreien mit, wie im Depotwert der Übersicht.
Wertentwicklung: Kennzahl ohne Käufe und Verkäufe (kennzahlen.index_verlauf), nicht der Depotwert: Sonst wäre jeder Kauf ein
Höchststand und jeder Verkauf ein Rückgang. Erträge zählen nach Steuern; die Steuer auf einen Verkauf zählt wie der Verkauf
selbst nicht. Wann eine Regel ruht oder wartet: wie bei gewinn (ausloeser_gewinn)."""
import bisect
import itertools
import math

from lotwise.kern import buchen
from lotwise.meldungen.ausloeser_gewinn import beispiel_ziel, lage, letzter_kurstag, ziel_einrichten
from lotwise.meldungen.ausloeser_kurs import _abstand, nur, rechner, schwellen, stille_tage, zahl
from lotwise.meldungen.melder import AUSLOESER, Ausloeser, Pruefung

KLEIN = 1e-6         # Prozentpunkte: so viel muss der alte Höchststand übertroffen sein (Rechenrauschen)


def _verlauf(dcon, regel, k, ts):
    merk = ("verlauf", regel["ziel"], regel["ziel_id"])
    if merk not in k.merk:
        ohne = {i: stille_tage(dcon, k, i, buchen.papier_id(dcon, i)) for i in {t["isin"] for t in ts}}
        v = rechner(dcon, k).index_verlauf(ts, ohne)
        k.merk[merk] = [t for t, _ in v], [x for _, x in v], list(itertools.accumulate((x for _, x in v), max))
    return k.merk[merk]


def _hoch(dcon, regel, k):
    aus = lage(dcon, regel, k, ohne_kaufpreis=True)
    if isinstance(aus, Pruefung):
        return aus
    (ts, fakten, tage, ende), par = aus, regel["parameter"]
    vt, v, hoch = _verlauf(dcon, regel, k, ts)

    def wert_am(tag):
        i = bisect.bisect_right(vt, ende(tag)) - 1
        vorher = hoch[i - 1] if i > 0 else 0                 # erster Tag oder alles verloren: kein Höchststand zum Vergleichen
        return (v[i] / vorher - 1) * 100 if vorher else None, {**fakten, "datum": tag}
    return schwellen(regel, tage, wert_am, KLEIN, "ueber", par["abstand"])


def _rueckgang(dcon, regel, k):
    aus = lage(dcon, regel, k, ohne_kaufpreis=True)
    if isinstance(aus, Pruefung):
        return aus
    (ts, fakten, tage, ende), par = aus, regel["parameter"]
    vt, v, hoch = _verlauf(dcon, regel, k, ts)

    def wert_am(tag):
        i = bisect.bisect_right(vt, ende(tag)) - 1
        if i < 0 or not hoch[i]:
            return None, {}
        wert = round((1 - v[i] / hoch[i]) * 100, 6)
        return wert, {**fakten, "datum": tag, "prozent": wert, "hoch_datum": vt[v.index(hoch[i])]}
    return schwellen(regel, tage, wert_am, par["prozent"], "ueber", par["abstand"])


def _anteil_am(r, isin, tag):
    rs = r.berechne(None, tag) + r.offene(None, tag)
    wert = sum(x["wert"] for x in rs)
    return sum(x["wert"] for x in rs if x["t"]["isin"] == isin) / wert * 100 if wert > 0 else None


def _anteil(dcon, regel, k):
    aus = lage(dcon, regel, k, ohne_kaufpreis=True)
    if isinstance(aus, Pruefung):
        return aus
    (_, fakten, tage, ende), par, r = aus, regel["parameter"], rechner(dcon, k)

    def wert_am(tag):
        wert = _anteil_am(r, fakten["isin"], ende(tag))
        return wert, {**fakten, "datum": tag, "prozent": wert and round(wert, 6), "grenze": par["prozent"]}
    return schwellen(regel, tage, wert_am, par["prozent"], "ueber", par["abstand"])


def _hoch_einrichten(dcon, ziel_id, par, k):
    nur(par, "abstand")
    ziel_id, zum_ziel = ziel_einrichten(dcon, k.ziel, ziel_id, k)
    return ziel_id, {"abstand": _abstand(par, 1), **zum_ziel, "ab": letzter_kurstag(dcon, k)}


def _rueckgang_einrichten(dcon, ziel_id, par, k):
    nur(par, "prozent", "abstand")
    ziel_id, zum_ziel = ziel_einrichten(dcon, k.ziel, ziel_id, k)
    return ziel_id, {"prozent": zahl(par, "prozent", 10, 0, 99.9), "abstand": _abstand(par, 1), **zum_ziel, "ab": letzter_kurstag(dcon, k)}


def _anteil_einrichten(dcon, ziel_id, par, k):
    nur(par, "prozent", "abstand")
    ziel_id, zum_ziel = ziel_einrichten(dcon, k.ziel, ziel_id, k)
    r = rechner(dcon, k)
    heute = _anteil_am(r, ziel_id, r.stand) or 0
    return ziel_id, {"prozent": zahl(par, "prozent", min((math.floor(heute / 5) + 1) * 5, 100), 0, 100), "abstand": _abstand(par, 1), **zum_ziel,
                     "ab": letzter_kurstag(dcon, k)}


AUSLOESER.update({
    "depot_hoch": Ausloeser("depot", _hoch, einmalig=True, nach_nachlauf=True, ziele=("alle", "depot"), einrichten=_hoch_einrichten,
                            beispiel=lambda par, heute: beispiel_ziel(par)),
    "depot_rueckgang": Ausloeser("depot", _rueckgang, einmalig=True, nach_nachlauf=True, ziele=("alle", "depot"), einrichten=_rueckgang_einrichten,
                                 beispiel=lambda par, heute: {**beispiel_ziel(par), "prozent": par["prozent"]}),
    "depot_anteil": Ausloeser("depot", _anteil, einmalig=True, nach_nachlauf=True, ziele=("papier",), einrichten=_anteil_einrichten,
                              beispiel=lambda par, heute: {"prozent": par["prozent"], "grenze": par["prozent"]}),
})

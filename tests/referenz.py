"""Unabhängige Renditerechnung „seit Kauf“, getrennt vom Rechenkern geschrieben. Nur im Test.
Der Jahreszins wird wie im Rechenkern gesucht (−99,9999 % bis 10.000-fach): außerhalb gibt es None, auch beim Totalverlust. Feste
Handzahlen dazu: tests/test_referenz.py."""
import datetime as dt


def _tag(s):
    return dt.date.fromisoformat(s).toordinal()


def xirr(stroeme):
    t0 = min(t for t, _ in stroeme)
    g = lambda r: sum(v * (1 + r) ** (-(t - t0) / 365) for t, v in stroeme)
    a, b = -0.999999, 1e4
    if g(a) * g(b) > 0:
        return None
    for _ in range(200):
        m = (a + b) / 2
        if g(a) * g(m) <= 0:
            b = m
        else:
            a = m
    return m


def stroeme(tranchen, kurs, stand, steuer=False):
    """Datierte Zahlungen aller Tranchen; Tranchen mit offenem Einstand oder Erlös fehlen. kurs: isin -> EUR am Stand."""
    f = []
    for t in _gezaehlt(tranchen):
        f.append((_tag(t["datum"]), -t["einstand"]))
        f += [(_tag(a["datum"]), a["netto"] if steuer else a["brutto"] - a["gebuehren"]) for a in t["abgaenge"]]
        f += [(_tag(e["datum"]), e["netto"] if steuer else e["brutto"]) for e in t["ertraege"]]
        if t["rest"]:
            f.append((_tag(stand), t["rest"] * kurs[t["isin"]]))
    return f


def rechne(tranchen, kurs, stand, steuer=False):
    f = stroeme(tranchen, kurs, stand, steuer)
    ein = sum(t["einstand"] for t in _gezaehlt(tranchen))
    r = sum(v for _, v in f) + ein
    x = xirr(f) if f else None
    return dict(einsatz=round(ein, 2), gewinn=round(r - ein, 2), rendite=round((r / ein - 1) * 100, 2) if ein else None,
                pa=x)


def _gezaehlt(tranchen):
    return [t for t in tranchen if t["einstand"] is not None and not t.get("erloes_offen")]


def summe_ct(tranchen):
    """Summe aller gebuchten Zahlungen in Cent (ohne Endwert): -Einstand + Abgänge netto + Erträge netto."""
    s = 0
    for t in tranchen:
        s -= round((t["einstand"] or 0) * 100)
        s += sum(round((a["netto"] or 0) * 100) for a in t["abgaenge"]) + sum(round(e["netto"] * 100) for e in t["ertraege"])
    return s

"""Referenz für die Rechenkern-Tests in tests/js (node --test): Musterdepot als GET /api/depot (je Verbrauchsfolge)
und unabhängig in Python gerechnete Sollwerte (tests/referenz.py, dazu Kalenderjahre).

    uv run python tests/oberflaeche/referenz_bauen.py <zielordner>

Schreibt depot_<folge>.json und referenz.json. Nur erfundene Daten (Musterdepot)."""
import bisect
import json
import sys
import tempfile
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(WURZEL)]

from lotwise.ausgabe import depot_json  # noqa: E402
from tests import referenz  # noqa: E402
from tests.muster import depot as muster  # noqa: E402

FOLGEN = ("fifo", "lifo", "anteilig")


def _depot(con, folge):
    con.execute("INSERT OR REPLACE INTO einstellung VALUES ('verbrauchsfolge', ?)", (json.dumps(folge),))
    return depot_json.daten(con, "referenz")


def _kurs(d, isin, i):
    r = d["kurse"].get(isin)
    return None if r is None or i < 0 else r[i]


def jahr(d, tranchen, von, bis, steuer):
    """Gewinn aller Tranchen im Zeitraum [von, bis]: Bestand am Beginn zum Schlusskurs des Vortags."""
    tage, stand, summe = d["tage"], d["stand"], 0.0
    i_vor = bisect.bisect_left(tage, von) - 1           # letzter Handelstag vor dem Beginn
    i_end = bisect.bisect_right(tage, bis) - 1          # letzter Handelstag bis zum Ende
    for t in tranchen:
        if t["einstand"] is None or t.get("erloes_offen") or t["datum"] > bis:
            continue
        drin = lambda x: x["datum"] >= von and (x["datum"] <= bis or bis >= stand)
        if t["datum"] >= von:
            stk, einsatz = t["stueck"], t["einstand"]
        else:
            stk = t["stueck"] - sum(a["stueck"] for a in t["abgaenge"] if a["datum"] < von)
            if stk <= 1e-7 * max(1, t["stueck"]):
                if not any(drin(e) for e in t["ertraege"]):
                    continue
                stk, einsatz = 0, 0.0
            else:
                k = _kurs(d, t["isin"], i_vor if i_vor >= 0 else i_end)
                einsatz = stk * k if k is not None else t["einstand"] * stk / t["stueck"]
        g = -einsatz
        verkauft = 0
        for a in t["abgaenge"]:
            if drin(a):
                g += a["netto"] if steuer else a["brutto"] - (a["gebuehren"] or 0)
                verkauft += a["stueck"]
        g += sum(e["netto"] if steuer else e["brutto"] for e in t["ertraege"] if drin(e))
        ende = t["rest"] if bis >= stand else stk - verkauft
        if ende > 1e-7 * max(1, t["stueck"]) and stk > 0:
            k = _kurs(d, t["isin"], i_end)
            g += ende * k if k is not None else einsatz * ende / stk
        summe += g
    return round(summe, 2)


def sollwerte(d):
    stand = d["stand"]
    kurs = {isin: next((k for k in reversed(r) if k is not None), None) for isin, r in d["kurse"].items()}
    ts = d["tranchen"]
    gez = referenz._gezaehlt(ts)
    aus = {"tranchen": {}, "papiere": {}, "depot": {}, "jahre": {}, "offen": sorted(t["id"] for t in ts if t not in gez)}
    for steuer in (False, True):
        s = "nach" if steuer else "vor"
        aus["tranchen"][s] = {str(t["id"]): referenz.rechne([t], kurs, stand, steuer) for t in gez}
        aus["papiere"][s] = {isin: referenz.rechne([t for t in gez if t["isin"] == isin], kurs, stand, steuer)
                             for isin in sorted({t["isin"] for t in gez})}
        aus["depot"][s] = referenz.rechne(gez, kurs, stand, steuer)
        aus["jahre"][s] = {str(j): jahr(d, ts, f"{j}-01-01", min(f"{j}-12-31", stand), steuer)
                           for j in range(int(d["tage"][0][:4]), int(stand[:4]) + 1)}
    return aus


def main(ziel):
    ziel = Path(ziel)
    ziel.mkdir(parents=True, exist_ok=True)
    con = muster.bauen(Path(tempfile.mkdtemp(prefix="lotwise-ref-")) / "depot.sqlite")
    for folge in FOLGEN:
        d = _depot(con, folge)
        (ziel / f"depot_{folge}.json").write_text(json.dumps(d), encoding="utf-8")
        if folge == "fifo":
            (ziel / "referenz.json").write_text(json.dumps(sollwerte(d)), encoding="utf-8")
    con.close()


if __name__ == "__main__":
    main(sys.argv[1])

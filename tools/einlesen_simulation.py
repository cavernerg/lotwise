"""Simulation mit ERFUNDENEN Daten: Handeingaben treffen Belege. Zählt richtige und falsche Verknüpfungen,
stille Doppelte (Beleg neu gebucht, obwohl seine Handeingabe noch ohne Beleg da ist) und Rückfragen (Prüfliste). „zwilling“:
Beleg an die Handeingabe eines ununterscheidbaren zweiten Vorgangs gehängt (gleiches Papier, Art, Stück, Tag ±5); Bestand
und Werte stimmen trotzdem, weil jeder Beleg seine eigenen Werte bucht.

    uv run python tools/einlesen_simulation.py [--laeufe 20] [--belege 60] [--seed 1]

Je Lauf: ein Depot, 8 Papiere mit Anfangsbestand, Käufe und Verkäufe mit zufälligem Tag, Stück und Kurs. Handeingaben daraus:
Datum ±0-3 Tage, Betrag auf ganze Euro oder Zehner gerundet, Gebühren mal weggelassen. Belege in zufälliger Reihenfolge,
auf Uploads von 1 bis 5 Dateien verteilt. Szenarien: alle vorerfasst, jede zweite, 5 % Tippfehler in der Stückzahl.
Ausgabe nur Anzahlen."""
import argparse
import datetime as dt
import random
import sys
import tempfile
from decimal import Decimal as D
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
if str(WURZEL) not in sys.path:
    sys.path.insert(0, str(WURZEL))

from lotwise.einlesen import annahme  # noqa: E402
from lotwise.kern import buchen  # noqa: E402
from tests import test_einlesen_muster as m  # noqa: E402
from tests.muster import depot as muster  # noqa: E402

PAPIERE = [f"ZZ00SIM{i:04d}9" for i in range(8)]
SZENARIEN = ("alle", "jede_zweite", "tippfehler")


def _belege(rnd, n):
    aus = []
    for k in range(n):
        art = rnd.choice(("kauf", "kauf", "verkauf"))
        tag = dt.date(2026, 1, 15) + dt.timedelta(rnd.randrange(300))
        stueck = rnd.choice((5, 10, 12, 20, 25, 40, 50, 100, 150))
        kurs = D(rnd.randrange(500, 20000)) / 100
        geb = [str(D(rnd.randrange(500, 3000)) / 100)]
        aus.append(m.abrechnung(art=art, isin=rnd.choice(PAPIERE), datum=tag.isoformat(), stueck=str(stueck), kurs=str(kurs),
                                gebuehren=geb, beleg=str(100000 + k), zeit=f"{rnd.randrange(9, 17):02d}:{rnd.randrange(60):02d}:00"))
    return aus


def _hand(rnd, e, k, tippfehler):
    v = e["vorgaenge"][0]
    tag = dt.date.fromisoformat(v["datum"]) + dt.timedelta(rnd.randint(-3, 3))
    betrag = D(v["kurswert"]) if rnd.random() < 0.3 else D(v["endbetrag"])
    betrag = betrag.quantize(D(1)) if rnd.random() < 0.5 else (betrag / 10).quantize(D(1)) * 10
    stueck = int(D(v["stueck"]))
    if tippfehler:
        stueck += rnd.choice((-1, 1, 10))
    return {"art": v["art"], "isin": v["isin"], "datum": tag.isoformat(), "stueck": stueck, "netto": str(betrag),
            "notiz": f"wahr:{k}", "quelle": "hand"}


def lauf(rnd, n, szenario, ordner):
    con = muster.leere_db(Path(ordner) / "sim.sqlite")
    for isin in PAPIERE:
        muster.papier(con, isin)
        buchen.anlegen(con, {"art": "kauf", "isin": isin, "datum": "2026-01-02", "stueck": 100000, "netto": 1000, "quelle": "import"})
    belege = _belege(rnd, n)
    vorerfasst = set()
    for k, e in enumerate(belege):
        if szenario == "jede_zweite" and k % 2:
            continue
        tipp = szenario == "tippfehler" and rnd.random() < 0.05
        buchen.anlegen(con, _hand(rnd, e, k, tipp))
        vorerfasst.add(k) if not tipp else None
    dateien = [(f"{k}.pdf", m.datei(e)) for k, e in enumerate(belege)]
    rnd.shuffle(dateien)
    erg = {}
    while dateien:
        t = rnd.randint(1, 5)
        r = annahme.einreichen(con, dateien[:t], Path(ordner) / "b", lesen=m.lesen)
        for (name, _), z in zip(dateien[:t], r["dateien"]):
            erg[int(name[:-4])] = z
        dateien = dateien[t:]
    z = {"belege": n, "richtig": 0, "falsch": 0, "zwilling": 0, "still_doppelt": 0, "rueckfrage": 0, "neu_richtig": 0}

    def zwilling(a, b):
        """Zwei echte Vorgänge, die sich in Depot, Papier, Art, Stück und Datum ±5 nicht unterscheiden: welcher Beleg zu
        welcher Handeingabe gehört, kann niemand wissen; der Bestand stimmt in beiden Fällen."""
        va, vb = belege[a]["vorgaenge"][0], belege[b]["vorgaenge"][0]
        tage = abs((dt.date.fromisoformat(va["datum"]) - dt.date.fromisoformat(vb["datum"])).days)
        return (va["isin"], va["art"], va["stueck"]) == (vb["isin"], vb["art"], vb["stueck"]) and tage <= 10
    for k, r in erg.items():
        if r["ergebnis"] == "verknuepft":
            notiz = con.execute("SELECT notiz FROM buchung WHERE id = ?", (r["buchungen"][0],)).fetchone()[0]
            andere = int(notiz.split(":")[1])
            z["richtig" if andere == k else "zwilling" if zwilling(k, andere) else "falsch"] += 1
        elif r["ergebnis"] == "neu_gebucht":
            offen = con.execute("""SELECT count(*) FROM buchung b WHERE notiz = ? AND aktiv = 1 AND NOT EXISTS
                                   (SELECT 1 FROM beleg_bezug z WHERE z.buchung_id = b.id AND z.rolle IN ('haupt','teil'))""",
                                (f"wahr:{k}",)).fetchone()[0]
            z["still_doppelt" if offen else "neu_richtig"] += 1
        elif r["ergebnis"] == "pruefliste":
            z["rueckfrage"] += 1
        else:
            raise AssertionError(r["ergebnis"])
    con.close()
    return z


def simulation(laeufe=20, belege=60, seed=1):
    rnd = random.Random(seed)
    summe = {s: {} for s in SZENARIEN}
    for s in SZENARIEN:
        for _ in range(laeufe):
            with tempfile.TemporaryDirectory() as tmp:
                for k, v in lauf(rnd, belege, s, tmp).items():
                    summe[s][k] = summe[s].get(k, 0) + v
    return summe


def main():
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--laeufe", type=int, default=20)
    a.add_argument("--belege", type=int, default=60)
    a.add_argument("--seed", type=int, default=1)
    args = a.parse_args()
    summe = simulation(args.laeufe, args.belege, args.seed)
    for s, z in summe.items():
        print(f"{s}: " + " ".join(f"{k}={v}" for k, v in z.items()) + f" rueckfragequote={z['rueckfrage'] / z['belege']:.1%}")
    schlecht = sum(z["falsch"] + z["still_doppelt"] for z in summe.values())
    print("OK" if not schlecht else f"FEHLER: {schlecht}")
    return 1 if schlecht else 0


if __name__ == "__main__":
    sys.exit(main())

"""Nachweis, dass die node-Tests Fehler finden: je Verfälschung den Code ändern, `node --test tests/js` muss rot werden,
danach wird die Datei wiederhergestellt.

    uv run python tests/oberflaeche/verfaelschungen.py"""
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
JS = WURZEL / "oberflaeche" / "js"
VERFAELSCHUNGEN = [
    ("rechnen.js", "!t.einstand_offen && !t.erloes_offen", "!t.einstand_offen", "offener Erlös zählt mit"),
    ("rechnen.js", "offen.push(t); continue;", "continue;", "offene Tranche verschwindet still"),
    ("engine.js", "s+=x[1]*Math.pow(b,-(x[0]-t0)/365)", "s+=x[1]*Math.pow(b,-(x[0]-t0)/360)", "XIRR mit 360 Tagen"),
    ("zahl.js", "bruch.length === 3 && gruppen.length === 1", "bruch.length === 4 && gruppen.length === 1", "1.080 ohne Rückfrage"),
    ("zahl.js", "betrag: 2,", "betrag: 3,", "drei Nachkommastellen bei Beträgen"),
    ("zahl.js", "every(g => /^[0-9]{3}$/.test(g))", "every(g => /^[0-9]{2,3}$/.test(g))", "Tausendergruppe mit zwei Ziffern"),
]


def main():
    rot = 0
    for datei, alt, neu, was in VERFAELSCHUNGEN:
        pfad = JS / datei
        orig = pfad.read_bytes()
        text = orig.decode("utf-8")
        assert text.count(alt) == 1, (datei, alt)
        try:
            pfad.write_bytes(text.replace(alt, neu).encode("utf-8"))
            r = subprocess.run(["node", "--test", "tests/js"], cwd=WURZEL, capture_output=True, text=True, encoding="utf-8")
            fail = next((z[2:] for z in r.stdout.splitlines() if z.startswith("ℹ fail")), "")
            erkannt = r.returncode != 0 and fail != "fail 0"
        finally:
            pfad.write_bytes(orig)
        rot += erkannt
        print(f"{'rot ' if erkannt else 'GRÜN'}  {datei}: {was}  ({fail})")
    print(f"{rot} von {len(VERFAELSCHUNGEN)} Verfälschungen erkannt")
    return 0 if rot == len(VERFAELSCHUNGEN) else 1


if __name__ == "__main__":
    sys.exit(main())

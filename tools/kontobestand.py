"""Bestandsaufnahme der Kontoauszüge einer Kontodatenbank: nur Anzahlen, nie Beträge, Texte oder Nummern.

    uv run python tools/kontobestand.py <depot.sqlite>

Öffnet die Datei nur lesend (mode=ro) und gibt JSON aus: je Bankkonto, das ist Nummer UND Währung (als laufende Nummer
`konto1`, `konto2`, …, die Nummer als `nummer1`, …; ohne gelesene Währung eigene Gruppe `ohne`) die
Kontoauszüge je Urteil und Zustand, Zeilen je Bankkategorie, Zeilen ohne Text je Kategorie, Saldo-Probe, Saldensprünge,
Nummernsprünge bei passendem Saldo (nur ein Hinweis) und innenliegende Auszüge, die nicht zum umfassenden passen (dieselben Regeln
wie in der App, `saldenkette.verketten`), überlappende Zeiträume, Zeilen, deren Umsatzschlüssel in einem anderen Auszug steht,
und Zeilen, die ein Schlüssel ohne Text mit einer Zeile eines anderen Auszugs zusammenlegen würde; dazu Konten mit und ohne
Depot und die Zahl der Fassungen. Für die Fehlersuche: Die Ausgabe enthält nur Anzahlen und
laufende Nummern."""
import json
import sqlite3
import sys
from collections import Counter
from decimal import Decimal as D
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
if str(WURZEL) not in sys.path:
    sys.path.insert(0, str(WURZEL))

from lotwise.einlesen import depots, konto, saldenkette  # noqa: E402


def _verbinden(pfad):
    con = sqlite3.connect(f"{Path(pfad).resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _einstellung(con, schluessel, standard):
    r = con.execute("SELECT wert FROM einstellung WHERE schluessel = ?", (schluessel,)).fetchone()
    return standard if r is None else json.loads(r[0])


def _betrag(x):
    try:
        return D(str(x)) if x is not None else None
    except ArithmeticError:
        return None


def _kette(auszuege):
    """(Saldensprünge, Nummernsprünge bei passendem Saldo, innenliegende Widersprüche, Überlappungen)."""
    folge = sorted((a for a in auszuege if a["von"] and a["bis"]), key=lambda a: (a["von"], a["bis"], a["dokument_id"]))
    ueber = sum(1 for a, b in zip(folge, folge[1:]) if b["von"] <= a["bis"])
    _, k = saldenkette.verketten(folge)
    arten = Counter(v["art"] for v in k["vermerke"])
    return sum(lu["art"] == "saldo" for lu in k["luecken"]), arten["nummer"], arten["innen"], ueber


def _bew_schluessel(kennung, umsaetze, alt):
    """Schlüssel ohne Text (Konto, Buchungstag, Valuta, Betrag, Saldo nach der Zeile, Zähler), wie ihn die Kontobewegungen
    nutzen; ohne Alten Saldo keiner."""
    aus, gesehen, saldo = [], Counter(), alt                # [(Schlüssel, Saldo danach, Buchungstag)]
    for u in sorted(umsaetze, key=lambda x: x.get("position") or 0):
        saldo = None if saldo is None or _betrag(u.get("betrag")) is None else saldo + _betrag(u.get("betrag"))
        if saldo is None:
            break
        k = f"{kennung}|{u.get('buchungstag')}|{u.get('valuta')}|{_betrag(u.get('betrag'))}|{saldo}"
        aus.append((f"{k}#{gesehen[k]}", saldo, u.get("buchungstag") or ""))
        gesehen[k] += 1
    return aus


def bestand(pfad) -> dict:
    con = _verbinden(pfad)
    try:
        return _bestand(con)
    finally:
        con.close()


def _bestand(con) -> dict:
    zuordnung = _einstellung(con, "verrechnungskonten", {})
    fassungen = con.execute("SELECT count(*) FROM dokument WHERE belegart = 'kontoauszug' AND fassung_von IS NOT NULL").fetchone()[0]
    schluessel = {r[0]: r[1] for r in con.execute("SELECT schluessel, dokument_id FROM beleg_schluessel WHERE schluessel LIKE 'umsatz:%'")}
    je_konto, ohne_konto = {}, 0
    for dok, zustand, daten in con.execute("""SELECT d.id, d.zustand, x.daten FROM dokument d
            JOIN extrakt x ON x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
            WHERE d.belegart = 'kontoauszug' AND d.fassung_von IS NULL ORDER BY d.id"""):
        e = json.loads(daten)
        a = e.get("auszug") or {}
        n = depots.nummer(a.get("konto"))
        if n is None:
            ohne_konto += 1
            continue
        je_konto.setdefault((n, a.get("waehrung") or None), []).append((dok, zustand, e))    # ein Bankkonto: Nummer und Währung
    konten, bew = [], Counter()
    reihe = sorted(je_konto.items(), key=lambda kv: (min(((x[2].get("auszug") or {}).get("von") or "") for x in kv[1]), kv[0][0], kv[0][1] or ""))
    nr = {}
    for i, ((n, w), liste) in enumerate(reihe, 1):
        nr.setdefault(n, len(nr) + 1)
        z = {"konto": f"konto{i}", "nummer": f"nummer{nr[n]}", "depot": "ohne" if n not in zuordnung else "ignoriert" if zuordnung[n] is None else "mit",
             "waehrung": w or "ohne", "auszuege": len(liste), "zeilen": 0, "urteil": Counter(), "zustand": Counter(),
             "kategorien": Counter(), "ohne_text": Counter(), "saldo_probe": Counter({"ok": 0, "nicht_ok": 0, "ohne": 0}),
             "umsatz_anderswo": 0, "bewegung_doppelt": 0}
        kennung = f"konto{i}|{w}"
        auszuege = []
        for dok, zustand, e in liste:
            a = e.get("auszug") or {}
            z["urteil"][e.get("urteil") or "?"] += 1
            z["zustand"][zustand] += 1
            probe = next((p for p in e.get("proben") or [] if p.get("name") == "saldo"), None)
            z["saldo_probe"]["ohne" if probe is None else "ok" if probe.get("ok") else "nicht_ok"] += 1
            umsaetze = e.get("konto_umsaetze") or []
            z["zeilen"] += len(umsaetze)
            for u in umsaetze:
                kat = u.get("kategorie") or "unbekannt"
                z["kategorien"][kat] += 1
                if not (u.get("text") or "").strip():
                    z["ohne_text"][kat] += 1
            for pos, k in konto.umsatz_schluessel_alle(con, e).items():
                if k in schluessel and schluessel[k] != dok:
                    z["umsatz_anderswo"] += 1
            alt, neu = _betrag(a.get("saldo_alt")), _betrag(a.get("saldo_neu"))
            zeilen = _bew_schluessel(kennung, umsaetze, alt)
            for k, *_ in zeilen:
                if bew[k]:
                    z["bewegung_doppelt"] += 1
                bew[k] += 1
            geht_auf = alt is not None and neu is not None and len(zeilen) == len(umsaetze) and (zeilen[-1][1] if zeilen else alt) == neu
            auszuege.append({"dokument_id": dok, "von": a.get("von"), "bis": a.get("bis"), "nummer": a.get("nummer"), "zeilen": zeilen,
                             "saldo_alt_kw": alt, "saldo_neu_kw": neu, "sicher": geht_auf and e.get("urteil") == "sicher"})
        z["saldensprung"], z["nummernsprung"], z["widerspruch_innen"], z["ueberlappend"] = _kette(auszuege)
        for f in ("urteil", "zustand", "kategorien", "ohne_text", "saldo_probe"):
            z[f] = dict(sorted(z[f].items()))
        konten.append(z)
    return {"kontoauszuege": sum(k["auszuege"] for k in konten) + ohne_konto, "ohne_konto": ohne_konto, "fassungen": fassungen,
            "konten_mit_depot": sum(k["depot"] == "mit" for k in konten), "konten_ohne_depot": sum(k["depot"] == "ohne" for k in konten),
            "konten_ignoriert": sum(k["depot"] == "ignoriert" for k in konten),
            "zeilen": sum(k["zeilen"] for k in konten), "nummern": len(nr), "konten": konten}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or not Path(argv[0]).is_file():
        print("uv run python tools/kontobestand.py <depot.sqlite>", file=sys.stderr)
        return 2
    print(json.dumps(bestand(argv[0]), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Erfundenes großes Konto für Tempo-Messungen der Oberfläche: 3 Depots, 180 Papiere (123 mit Kursreihe), 1.940 Tranchen,
4.300 Buchungen, Zeitachse ab 2010, 174 offene Fragen, 5.200 Dokumente. Die Größen sind frei gewählt. Gebaut aus dem
Musterdepot (vervielfacht, Kurse je Abwandlung skaliert, Zeitachse nach vorn verlängert); nur erfundene Daten.

    d = depot(basis)                    # basis: URL des Musterservers
    a = Antworten(d)                    # JSON je Pfad für page.route (Prüfliste, sichere Vorschläge, Dokumente, Status …)
"""
import copy
import datetime as dt
import gzip
import json
import random
import re
import urllib.request

PAPIERE, REIHEN, TRANCHEN, BUCHUNGEN, FRAGEN, DOKUMENTE = 180, 123, 1940, 4300, 174, 5200
RECHENPROBEN, NICHT_ERKANNT, SICHER = 70, 50, 35     # so viele der offenen Fragen; die übrigen fragen nach dem Kaufpreis
OFFEN_JE = 150                                       # jede wievielte Tranche keinen Kaufpreis hat
DEPOTS = [("eigen", "Hauptdepot", 1900), ("zweit", "Zweitdepot", 1500), ("dritt", "Drittdepot", 900)]     # mit der Zahl der Buchungen
AB = dt.date(2010, 1, 4)


def _hole(basis, pfad):
    roh = urllib.request.urlopen(urllib.request.Request(basis + pfad, headers={"Accept-Encoding": "gzip"})).read()
    try:
        roh = gzip.decompress(roh)
    except OSError:
        pass
    return json.loads(roh)


def depot(basis, saat=11):
    """Depot-JSON (wie GET /api/depot) des großen Kontos."""
    rnd = random.Random(saat)
    m = _hole(basis, "/api/depot")
    d = copy.deepcopy(m)
    alt = list(m["papiere"])
    je = -(-PAPIERE // len(alt))                                  # Abwandlungen je Musterpapier
    isin = lambda i, k: i[:2] + f"{k:02d}" + i[4:]                 # gleich lang, eindeutig
    d["papiere"], d["kurse"], d["kursstand"] = {}, {}, {}
    erster = dt.date.fromisoformat(m["tage"][0])
    vorn = [t.isoformat() for i in range((erster - AB).days) if (t := AB + dt.timedelta(i)).weekday() < 5]      # Tage vor den ersten Kursen
    leer = [None] * len(vorn)
    d["tage"], d["index"] = vorn + m["tage"], {k: leer + v for k, v in m["index"].items()}
    neu = [(i, k) for k in range(je) for i in alt][:PAPIERE]
    for n, (i, k) in enumerate(neu):
        j = isin(i, k)
        p = dict(m["papiere"][i], isin=j, name=f"{m['papiere'][i]['name']} {k + 1}" if k else m["papiere"][i]["name"])
        d["papiere"][j] = p
        if n < REIHEN and i in m["kurse"]:
            f = 1 + 0.037 * k
            d["kurse"][j] = leer + [None if x is None else round(x * f, 4) for x in m["kurse"][i]]
            d["kursstand"][j] = m["kursstand"].get(i, {"datum": m["stand"], "quelle": "yahoo", "veraltet": False})
    gezaehlt = [t for t in m["tranchen"] if t["einstand"] is not None and not t["einstand_offen"] and not t["erloes_offen"]]
    offen = [t for t in m["tranchen"] if t not in gezaehlt]
    tr, bid = [], 1_000_000
    for n in range(TRANCHEN):
        vorlage = offen[n // OFFEN_JE % len(offen)] if offen and n % OFFEN_JE == OFFEN_JE - 1 else gezaehlt[n % len(gezaehlt)]   # wenige offene Einstände
        i, k = neu[n % len(neu)]
        t = copy.deepcopy(vorlage)
        t["id"], t["isin"] = 500_000 + n, isin(vorlage["isin"], k) if isin(vorlage["isin"], k) in d["papiere"] else isin(i, k)
        t["depot"] = ("zweit", "eigen", "eigen", "dritt")[n % 4]
        for a in t["abgaenge"]:
            bid += 1
            a["buchung_id"] = bid
        for e in t["ertraege"]:
            bid += 1
            e["buchung_id"] = bid
        tr.append(t)
    zahl = lambda: sum(1 + len(t["abgaenge"]) + len(t["ertraege"]) for t in tr)
    while zahl() > BUCHUNGEN:                                     # zu viele Erträge: von hinten kürzen
        t = max(tr, key=lambda x: len(x["ertraege"]))
        t["ertraege"].pop()
    while zahl() < BUCHUNGEN:
        t = rnd.choice([x for x in tr if x["ertraege"]])
        e = copy.deepcopy(t["ertraege"][0])
        bid += 1
        e["buchung_id"] = bid
        t["ertraege"].append(e)
    d["tranchen"] = tr
    d["muster"] = False
    return d


class Antworten:
    """Antworten der Lese-Routen zum Depot oben (Format wie der Server): Prüfliste mit offenen Fragen (Belege mit
    Rechenprobe, nicht erkannte Dateien, offene Einstände), sichere Vorschläge, Dokumente in Seiten zu 50."""
    def __init__(self, d, status=None):
        self.d = d
        isins = list(d["papiere"])
        tr = d["tranchen"]
        self.fragen = []
        for n in range(FRAGEN):
            pid = 9000 + n
            if n < RECHENPROBEN:                                              # Rechenprobe am Beleg
                p = {"art": "rechenprobe", "unterart": None, "dokument_id": 100 + n, "isin": isins[n % len(isins)], "text": "Die Summe im PDF passt nicht.",
                     "antworten": ["beleg_stimmt", "korrigieren", "ignorieren"]}
            elif n < RECHENPROBEN + NICHT_ERKANNT:                                            # nicht erkannte Datei
                p = {"art": "unbekanntes_layout", "unterart": "unbekannt", "dokument_id": 100 + n, "isin": None, "text": "Beleg nicht erkannt.",
                     "antworten": ["ignorieren"]}
            else:                                                   # offener Einstand
                t = tr[n * 5 % len(tr)]
                p = {"art": "einstand_offen", "unterart": None, "dokument_id": None, "isin": t["isin"], "buchung_id": t["id"],
                     "text": "Kaufpreis fehlt: kein Kurs am Eingangstag.", "antworten": ["wert_ea", "wert", "marktwert"]}
            self.fragen.append({"id": pid, "status": "offen", "daten": None, "loesung": None, "erstellt": "2026-11-%02dT10:00:00Z" % (1 + n % 28),
                                "erledigt": None, "wieder_offen": None, "wartet": False, "wartet_auf": None, "depot": "eigen",
                                "depots": [{"id": i, "name": name} for i, name, _ in DEPOTS], "depot_hinweis": None,
                                "vorschlaege": [], "buchung_id": None, **p})
        self.sicher = {"fragen": [{"id": f["id"], "pruef": "x"} for f in self.fragen[:SICHER]], "anzahl": SICHER}
        self.status = status

    def dokument(self, i):
        isin = list(self.d["papiere"])[i % len(self.d["papiere"])]
        return {"dokument": {"id": i, "dateiname": f"abrechnung-{i:05d}.pdf", "belegart": "kauf", "belegdatum": "2024-03-%02d" % (1 + i % 28),
                             "zustand": "pruefliste" if 100 <= i < 100 + FRAGEN else "gebucht", "fassung_von": None, "eingang": "2026-11-01T10:00:00Z",
                             "quelle": "upload", "seiten": 1, "technik": None},
                "fassungen": [], "schluessel": [], "buchungen": [], "pruefpunkte": [],
                "extrakte": [{"id": i, "leser": "muster", "leser_version": "1", "erstellt": "2026-11-01T10:00:00Z", "urteil": None, "proben": [],
                              "daten": {"vorgaenge": [{"art": "kauf", "isin": isin, "datum": "2024-03-05", "stueck": "10", "kurs": "12.5",
                                                       "brutto": "125.00", "brutto_waehrung": "EUR", "netto": "130.00"}],
                                        "proben": [{"name": "netto", "ok": False, "soll": "130.00", "ist": "131.00"}]}}]}

    def dokumente(self, seite):
        hoch = DOKUMENTE - (seite - 1) * 50
        ids = range(hoch, max(0, hoch - 50), -1)
        return {"dokumente": [{"id": i, "dateiname": f"abrechnung-{i:05d}.pdf", "belegart": "kauf", "belegdatum": "2024-03-%02d" % (1 + i % 28),
                               "zustand": "gebucht", "fassung_von": None, "eingang": "2026-11-01T10:00:00Z", "quelle": "upload", "fassungen": 0,
                               "buchungen": []} for i in ids], "anzahl": DOKUMENTE}

    def json(self, pfad):
        """Antwort zu einem Pfad (ohne Basis) oder None (dann an den echten Server)."""
        if pfad == "/api/depot":
            return self.d
        if pfad == "/api/depots":
            return {"depots": [{"id": i, "name": name, "nummern": [], "konten": [], "buchungen": n} for i, name, n in DEPOTS], "anzahl": len(DEPOTS)}
        if pfad == "/api/pruefliste":
            je = {}
            for f in self.fragen:
                je[f["art"]] = je.get(f["art"], 0) + 1
            from lotwise.einlesen import gruppen
            fragen = gruppen.einordnen(self.fragen, [f["id"] for f in self.sicher["fragen"]], [])
            return {"pruefpunkte": self.fragen, "anzahl": len(self.fragen), "je_art": je, "naechster_schritt": gruppen.naechster_schritt(fragen)}
        if pfad == "/api/pruefliste/sicher":
            return self.sicher
        if pfad == "/api/status" and self.status is not None:
            s = dict(self.status, datenstand=self.d["datenstand"], muster=False)
            s["pruefliste"] = {"offen": len(self.fragen), "je_art": {}, "neu_24h": 0}
            return s
        mk = re.fullmatch(r"/api/dokumente/(\d+)", pfad)
        if mk:
            return self.dokument(int(mk.group(1)))
        mk = re.fullmatch(r"/api/dokumente(?:\?seite=(\d+))?", pfad)
        if mk:
            return self.dokumente(int(mk.group(1) or 1))
        return None

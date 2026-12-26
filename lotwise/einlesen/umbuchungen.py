"""Umbuchungen zwischen eigenen Bankkonten (oder Depots): zu jeder die Gegenseite suchen. Liest nur.

Oft nennt nur eine der beiden Kontozeilen das andere eigene Bankkonto, und oft bucht die Bank beide an verschiedenen Tagen. Eine
Umbuchung ist weder Ein- noch Auszahlung; darum gehören ihre Zeilen zusammen. Belegt ist sie durch das Gegenkonto im Text, den
Währungswechsel innerhalb eines Depots oder die Angabe des Nutzers. Die Gegenseite ist eine Zeile eines eigenen Bankkontos mit umgekehrtem
Vorzeichen und gleichem Betrag (bei verschiedenen Währungen bis auf SPANNE gleich viel Euro), höchstens TAGE entfernt, die nichts
anderes sagt. Zuerst die Zeilen, die sich gegenseitig nennen, dann die übrigen. Kommen mehrere in Frage, zählt nur eine Gruppe, in der es
auf beiden Seiten gleich viele sind (der Reihe nach); sonst ist die Gegenseite offen, nie geraten."""
import datetime as dt
import re
from collections import defaultdict

TAGE = 7
SPANNE = 0.03                                    # Bankkurs und EZB-Kurs liegen auseinander
ZAHLUNG = ("zahlungsverkehr", "uebertrag", "scheck", "auszahlung", "sorten", "devisen")      # Bankkategorien
ARTEN = ("umbuchung", "umbuchung_depot")
DEVISEN = re.compile(r"^(?:Kauf|Verkauf) ([A-Z]{3}) ", re.I)
FELDER = "b.id, b.konto, b.buchungstag, b.betrag_kw, b.betrag_ct, b.bankkategorie, b.gegen_konto, b.vorgang, b.text, b.art, b.art_quelle"


def beleg(lage, b):
    """(Art, Ids der Bankkonten, auf denen die Gegenseite steht), wenn die Zeile selbst eine Umbuchung zeigt; sonst None."""
    nummer, waehrung = lage.konten[b["konto"]]
    depot = lage.depot.get(nummer)
    if depot is None or b["bankkategorie"] not in ZAHLUNG:
        return None
    if b["gegen_konto"]:
        dort = lage.depot.get(b["gegen_konto"])
        if dort is None:
            return None
        return "umbuchung" if dort == depot else "umbuchung_depot", {i for i, (n, _) in lage.konten.items() if n == b["gegen_konto"]}
    if b["bankkategorie"] == "devisen" and (m := DEVISEN.search(b["text"] or b["vorgang"] or "")):
        andere = m.group(1).upper()
        if andere == waehrung:                   # das Fremdwährungskonto nennt seine eigene Währung: Gegenseite ist Euro
            andere = "EUR"
        ziele = {i for i, (n, w) in lage.konten.items() if w == andere and lage.depot.get(n) == depot}
        if andere != waehrung and ziele:
            return "umbuchung", ziele
    return None


def _gleich_viel(lage, a, b):
    if lage.konten[a["konto"]][1] == lage.konten[b["konto"]][1]:
        return a["betrag_kw"] == -b["betrag_kw"]
    x, y = a["betrag_ct"], b["betrag_ct"]
    return x is not None and y is not None and x * y < 0 and abs(x + y) <= SPANNE * max(abs(x), abs(y))


def _nahe(lage, wurzeln, ziele, je_konto):
    """{Umbuchung: [Zeilen ihrer Zielkonten mit gleichem Betrag, höchstens TAGE entfernt]}. Verglichen wird nur mit den Zeilen dieser Tage,
    nicht mit allen des Bankkontos: sonst wüchse die Arbeit mit dem Quadrat der Umbuchungen."""
    je_tag, aus = defaultdict(list), {}
    for k, zeilen in je_konto.items():
        for m in zeilen:
            je_tag[k, m["buchungstag"]].append(m)
    for i, z in wurzeln.items():
        tag = dt.date.fromisoformat(z["buchungstag"])
        tage = [(tag + dt.timedelta(n)).isoformat() for n in range(-TAGE, TAGE + 1)]
        aus[i] = [m for k in ziele[i] for t in tage for m in je_tag.get((k, t), ()) if m["id"] != i and _gleich_viel(lage, z, m)]
    return aus


def _gruppen(kanten):
    """Zusammenhängende Gruppen von Ids; kanten: {Id: {Ids}} in beide Richtungen."""
    offen = set(kanten)
    while offen:
        gruppe, neu = set(), [offen.pop()]
        while neu:
            x = neu.pop()
            gruppe.add(x)
            neu += kanten[x] - gruppe
        offen -= gruppe
        yield gruppe


def paare(c, lage) -> tuple[dict, list[dict]]:
    """({Zeile: ihre Gegenseite} in beide Richtungen, [offene Umbuchung]). Zeilen als dict; offen: {"zeile", "ziele" (Ids der Bankkonten, auf
    denen die Gegenseite stehen müsste), "belegt" (nennt die Zeile sie selbst), "von", "bis" (Tage, an denen sie stehen kann)}."""
    eigene = [i for i, (n, _) in lage.konten.items() if n in lage.depot]
    if not eigene:
        return {}, []
    platz, ohne_buchung = ",".join("?" * len(eigene)), """NOT EXISTS (SELECT 1 FROM kontobewegung_buchung v JOIN buchung u
        ON u.id = v.buchung_id AND u.aktiv = 1 WHERE v.bewegung_id = b.id)"""
    wurzeln, ziele, belegt = {}, {}, set()
    for z in c.execute(f"""SELECT {FELDER} FROM kontobewegung b WHERE b.konto IN ({platz}) AND (b.gegen_konto IS NOT NULL OR b.bankkategorie = 'devisen'
                           OR b.art IN {ARTEN} AND b.art_quelle IN ('hand','bestaetigt','regel')) AND {ohne_buchung}""", eigene).fetchall():
        z = dict(z)
        b, gewaehlt = beleg(lage, z), z["art_quelle"] in ("hand", "bestaetigt", "regel") and z["art"] in ARTEN
        if z["art_quelle"] == "hand" and not gewaehlt:
            continue                             # der Nutzer sagt: keine Umbuchung
        if b:
            wurzeln[z["id"]], ziele[z["id"]] = z, b[1]
            belegt.add(z["id"])
        elif gewaehlt:
            hier = lage.depot[lage.konten[z["konto"]][0]]
            wurzeln[z["id"]], ziele[z["id"]] = z, {i for i in eigene if i != z["konto"]
                                                   and (lage.depot[lage.konten[i][0]] == hier) == (z["art"] == "umbuchung")}
    if not wurzeln:
        return {}, []
    tage = [dt.date.fromisoformat(z["buchungstag"]) for z in wurzeln.values()]
    betraege = {abs(z["betrag_kw"]) for z in wurzeln.values()}
    fremd = any(lage.konten[k][1] != lage.konten[z["konto"]][1] for i, z in wurzeln.items() for k in ziele[i])
    je_konto = defaultdict(list)
    for z in c.execute(f"""SELECT {FELDER} FROM kontobewegung b WHERE b.konto IN ({platz}) AND b.buchungstag BETWEEN ? AND ?
                           AND (b.bankkategorie IN {ZAHLUNG} OR b.art IN {ARTEN}) AND {ohne_buchung}""",
                       (*eigene, (min(tage) - dt.timedelta(TAGE)).isoformat(), (max(tage) + dt.timedelta(TAGE)).isoformat())):
        if fremd or abs(z["betrag_kw"]) in betraege:
            je_konto[z["konto"]].append(dict(z))
    nah = _nahe(lage, wurzeln, ziele, je_konto)

    def passt(i, m):
        if m["id"] in wurzeln:
            return wurzeln[i]["konto"] in ziele[m["id"]]
        return m["art_quelle"] != "hand" and not m["gegen_konto"]      # von Hand anders gewählt oder nennt ein fremdes Bankkonto
    zeilen = {**wurzeln, **{m["id"]: m for ms in nah.values() for m in ms}}
    aus = {}
    for gegenseitig in (True, False):
        kanten = defaultdict(set)
        for i in wurzeln:
            for m in nah[i]:
                if i not in aus and m["id"] not in aus and passt(i, m) and (not gegenseitig or i in belegt and m["id"] in belegt):
                    kanten[i].add(m["id"])
                    kanten[m["id"]].add(i)
        for gruppe in _gruppen(kanten):
            reihe = sorted((zeilen[x] for x in gruppe), key=lambda z: (z["buchungstag"], z["id"]))
            ab, zu = [z for z in reihe if z["betrag_kw"] < 0], [z for z in reihe if z["betrag_kw"] > 0]
            if len(ab) == len(zu) and all(b["id"] in kanten[a["id"]] for a, b in zip(ab, zu)):
                for a, b in zip(ab, zu):
                    aus[a["id"]], aus[b["id"]] = b, a
    offen = [{"zeile": z, "ziele": ziele[i], "belegt": i in belegt, "von": min([z["buchungstag"], *(m["buchungstag"] for m in nah[i])]),
              "bis": (dt.date.fromisoformat(z["buchungstag"]) + dt.timedelta(TAGE)).isoformat()} for i, z in wurzeln.items() if i not in aus]
    return aus, offen

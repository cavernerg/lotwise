"""Saldenkette, Abdeckung und Lücken je Bankkonto (Nummer und Währung: unter einer Nummer führt die Bank je Währung ein eigenes
Konto mit eigener Nummerierung und eigener Kette), gerechnet bei Bedarf aus `kontoauszug` (klein: hunderte Auszüge je Konto).

Die Salden entscheiden, nicht die Nachbarschaft in der Sortierung. Ein Auszug schließt an, wenn sein Alter Saldo der Neue Saldo
eines Vorgängers ist, der bis zu ihm reicht, oder wenn er mitten im Vorgänger beginnt und dessen Zeilen von dort an wiederholt
(gleiche Bewegungen, also gleiche Salden). Zeit ohne Auszug bei gleichem Saldo ist keine Lücke (ohne Umsatz schreibt die Bank
keinen Auszug). Lücken: `saldo` (Saldensprung) und `unsicher` (Auszug nicht sicher gelesen). Lückenlos (`bereiche`) heißt: ohne
Lücke dazwischen. Das Anfangsguthaben ist der Alte Saldo des ersten Auszugs.

Ein Auszug, der ganz in einem anderen liegt und dessen Zeilen dort stehen (Zwischenauszug), wirkt nicht auf die Kette. Stehen sie
dort nicht, gehört er am Grenztag zwischen zwei Nachbarn, wenn die Salden passen; sonst ist er ein Hinweis (`innen`). Weitere
Hinweise (`vermerke`, nie eine Lücke): `nummer` (Auszugsnummer springt, obwohl die Salden passen; im neuen Jahr beginnt sie bei 1)
und `saldo_fundstellen` (zwei Auszüge nennen für dieselbe Bewegung verschiedene Salden)."""
from lotwise.einlesen import depots


def _auszuege(con, konto):
    """Auszüge mit Zeitraum, dazu `zeilen` [(Bewegung, Saldo danach, Buchungstag)] der erfassten (None: nicht erfasst)."""
    alle = [dict(r) for r in con.execute(
        """SELECT dokument_id, nummer, von, bis, saldo_alt_kw, saldo_alt_datum, saldo_neu_kw, sicher, erfasst FROM kontoauszug
           WHERE konto = ? AND von IS NOT NULL AND bis IS NOT NULL""", (konto,))]
    je = {a["dokument_id"]: [] for a in alle}
    for dok, *z in con.execute("""SELECT f.dokument_id, f.bewegung_id, f.saldo_kw, b.buchungstag FROM kontobewegung b
                                  JOIN kontobewegung_fundstelle f ON f.bewegung_id = b.id WHERE b.konto = ?
                                  ORDER BY f.dokument_id, f.position""", (konto,)):
        if dok in je:
            je[dok].append(tuple(z))
    for a in alle:
        a["zeilen"] = je[a["dokument_id"]] if a["erfasst"] else None
    return alle


def _nr(x):
    try:
        return int(x["nummer"])
    except (TypeError, ValueError):
        return None


def _reihe(a):
    return a["von"], a["bis"], _nr(a) or 0, a["dokument_id"]


def _umfasst(b, a):
    return b is not a and b["von"] <= a["von"] and a["bis"] <= b["bis"]


def _enthalten(a, b):
    """Stehen die Zeilen von a in b? Ohne Zeilen: kommt sein Saldo dort vor? None, wenn einer nicht erfasst ist."""
    if a["zeilen"] is None or b["zeilen"] is None:
        return None
    if not a["zeilen"]:
        return a["saldo_alt_kw"] in {b["saldo_alt_kw"], *(z[1] for z in b["zeilen"])}
    return {z[0] for z in a["zeilen"]} <= {z[0] for z in b["zeilen"]}


def _schliesst_an(a, b):
    """b folgt auf a: Alter Saldo gleich Neuem Saldo, oder b beginnt mitten in a und wiederholt dessen Zeilen von dort an."""
    if b["saldo_alt_kw"] == a["saldo_neu_kw"]:
        return True
    if b["von"] > a["bis"]:
        return False
    if a["zeilen"] is None or b["zeilen"] is None:
        return True                            # überlappend und nicht erfasst (ausgeblendet): nicht zu prüfen
    za, zb = [z[0] for z in a["zeilen"]], [z[0] for z in b["zeilen"]]
    if not zb or zb[0] not in za:
        return False
    i = za.index(zb[0])
    return za[i:] == zb[:len(za) - i]


def _einordnen(sicher):
    """(Kettenglieder, Auszüge, die in einem anderen liegen und nicht zu ihm passen). sicher: nach _reihe sortiert."""
    glieder, fremd, spaetestes = [], [], ""
    for i, a in enumerate(sicher):
        # umfassen kann ihn nur ein früherer, der weit genug reicht, oder ein späterer mit demselben Anfang
        um = [b for b in sicher if _umfasst(b, a)] if spaetestes >= a["bis"] or (i + 1 < len(sicher) and sicher[i + 1]["von"] == a["von"]) else []
        spaetestes = max(spaetestes, a["bis"])
        drin = [_enthalten(a, b) for b in um]
        # zwei gleiche (gleicher Zeitraum, gleiche Zeilen): der zuerst eingelesene zählt
        if any(d and not (_umfasst(a, b) and _enthalten(b, a) and a["dokument_id"] < b["dokument_id"]) for d, b in zip(drin, um)):
            continue
        rand = any((a["von"] == b["bis"] and _schliesst_an(b, a)) or (a["bis"] == b["von"] and _schliesst_an(a, b)) for b in um)
        if not um or rand or (any(drin) and all(d is not None for d in drin)):
            glieder.append(a)
        elif None not in drin:
            fremd.append(a)
    return glieder, fremd


def _luecke(art, a, b, von, bis, sprung, dokument=None):
    aus = {"art": art, "nach_dokument": a["dokument_id"] if a else None, "vor_dokument": b["dokument_id"] if b else None,
           "von": von, "bis": bis, "sprung_kw": sprung}
    if dokument is not None:
        aus["dokument"] = dokument
    return aus


def _anfang(rest):
    """Mit welchem sicheren Auszug es weitergeht, wenn keiner anschließt: der früheste; unter gleich frühen der, der an keinen
    der anderen anschließt."""
    gleich = [a for a in rest if a["sicher"] and a["von"] == rest[0]["von"]]
    return next((a for a in gleich if not any(_schliesst_an(b, a) for b in gleich if b is not a)), gleich[0])


def _nummernsprung(a, b, uebrige):
    """Fehlt zwischen a und b eine Auszugsnummer? Eine Nummer, die ein Auszug zwischen ihnen trägt, fehlt nicht."""
    na, nb = _nr(a), _nr(b)
    if na is None or nb is None or nb == na + 1 or (nb == 1 and b["bis"][:4] > a["von"][:4]):
        return False
    da = {_nr(x) for x in uebrige if a["von"] <= x["von"] and x["bis"] <= b["bis"]}
    return nb <= na or not set(range(na + 1, nb)) <= da


def verketten(alle) -> tuple[list, dict]:
    """(Kettenglieder in ihrer Folge, {"bereiche", "luecken", "vermerke"}) aus Auszügen wie von _auszuege."""
    sicher = sorted((a for a in alle if a["sicher"]), key=_reihe)
    glieder, fremd = _einordnen(sicher)
    unsicher = [a for a in alle if not a["sicher"] and not any(_umfasst(b, a) for b in sicher)]
    rest = sorted(glieder + unsicher, key=_reihe)
    folge, luecken, bereiche, vermerke, offen = [], [], [], [], []
    while rest:
        if not rest[0]["sicher"]:
            offen.append(rest.pop(0))
            continue
        vorher = folge[-1] if folge else None
        a, passt = None, False
        if vorher is not None:
            grenze = max(vorher["bis"], rest[0]["von"])
            a = next((x for x in rest if x["sicher"] and x["von"] <= grenze and _schliesst_an(vorher, x)), None)
            passt = a is not None
        if a is None:
            a = _anfang(rest)
            if any(p["bis"] >= a["von"] and _schliesst_an(p, a) for p in folge[:-1]):      # an einen früheren: der letzte steht quer
                passt = True
                fremd.append(vorher)
        rest.remove(a)
        if vorher is None:
            bereiche.append([a["von"], a["bis"]])
        else:
            sprung = None if passt else a["saldo_alt_kw"] - vorher["saldo_neu_kw"]
            for u in offen:
                luecken.append(_luecke("unsicher", vorher, a, u["von"], u["bis"], sprung or 0, u["dokument_id"]))
            if not passt and not offen:
                luecken.append(_luecke("saldo", vorher, a, vorher["bis"], a["von"], sprung))
            if offen or not passt:
                bereiche.append([a["von"], a["bis"]])
            else:
                bereiche[-1][1] = max(bereiche[-1][1], a["bis"])
                if _nummernsprung(vorher, a, sicher):
                    vermerke.append({"art": "nummer", "dokumente": [vorher["dokument_id"], a["dokument_id"]], "von": vorher["bis"], "bis": a["von"]})
        offen = []
        folge.append(a)
    for u in offen:                                                # unsicher am Ende: danach ist nichts bekannt
        luecken.append(_luecke("unsicher", folge[-1] if folge else None, None, u["von"], u["bis"], None, u["dokument_id"]))
    vermerke += [{"art": "innen", "dokumente": [a["dokument_id"]], "von": a["von"], "bis": a["bis"]} for a in fremd]
    return folge, {"bereiche": bereiche, "luecken": luecken, "vermerke": vermerke}


def kette(con, konto) -> dict:
    """{"von", "bis" (jüngster lückenloser Bereich), "bereiche": [[von, bis]], "luecken": [...], "anfang": {"datum", "saldo_kw"},
    "vermerke": [{"art", "dokumente", "von", "bis"}]}. konto: Id des Bankkontos (Nummer und Währung)."""
    folge, aus = verketten(_auszuege(con, konto))
    aus["vermerke"] += _abweichende_salden(con, konto)
    b = aus["bereiche"]
    return {"von": b[-1][0] if b else None, "bis": b[-1][1] if b else None, **aus,
            "anfang": {"datum": folge[0]["saldo_alt_datum"] or folge[0]["von"], "saldo_kw": folge[0]["saldo_alt_kw"]} if folge else None}


def _abweichende_salden(con, konto):
    """Abweichende Salden zweier Fundstellen derselben Bewegung."""
    return [{"art": "saldo_fundstellen", "bewegung_id": bid, "dokumente": sorted(int(d) for d in doks.split(",")), "von": tag, "bis": tag}
            for bid, doks, tag in con.execute("""SELECT f.bewegung_id, group_concat(f.dokument_id), b.buchungstag FROM kontobewegung_fundstelle f
                                    JOIN kontobewegung b ON b.id = f.bewegung_id WHERE b.konto = ?
                                    GROUP BY f.bewegung_id HAVING count(DISTINCT f.saldo_kw) > 1 ORDER BY f.bewegung_id""", (konto,))]


def luecken_oeffentlich(con) -> list[dict]:
    """Lücken aller nicht ausgeblendeten Bankkonten für Meldungen: nur Kontoendung, Währung, Zeitraum und Art, nie ein Betrag."""
    aus = []
    for konto, nummer, waehrung in con.execute("SELECT id, nummer, waehrung FROM bankkonto WHERE umfang = 'alle' ORDER BY nummer, waehrung").fetchall():
        for lu in kette(con, konto)["luecken"]:
            aus.append({"konto": depots.maskiert(nummer), "waehrung": waehrung, "luecke": lu["art"], "von": lu["von"], "bis": lu["bis"]})
    return aus

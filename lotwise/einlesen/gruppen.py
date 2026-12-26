"""Reihenfolge der Prüfliste: in welche Gruppe eine offene Frage gehört und was als Nächstes zu tun ist. Eine Regel für die
Oberfläche (Belege › Zu prüfen) und den KI-Zugang.

Zuerst Nummern von Depots und Konten (davon hängen andere Belege ab), dann unbekannte Papiere, passende Splits, sichere
Vorschläge, einzelne Fälle, nicht erkannte Schreiben; zuletzt, was von selbst im Hintergrund wartet. Ein Split, der noch nicht
zur Bank passt, steht hinten bei den Fällen: erst die übrigen Fragen, danach passt er oder erledigt sich."""

BEREICHE = ("zuordnung", "papiere", "splits", "sicher", "faelle", "dateien", "wartend")
SAMMELFENSTER = ("zuordnung", "papiere", "splits", "sicher")
DATEI = ("unbekannt", "unlesbar", "fehler", "mehrere_belege")


def _split(p):
    return p["art"] == "kapitalmassnahme" and p.get("unterart") == "split"


def _split_wartet(p, splits):
    s = splits.get(p["id"]) or {}
    return _split(p) and not (s.get("passt") or s.get("passt_nach"))


def _grund(p, splits):
    art, unterart = p["art"], p.get("unterart")
    if p.get("von_selbst"):
        return "wartend"
    if art == "unbekanntes_layout" and unterart in ("neues_depot", "neues_konto"):
        return "zuordnung"
    if art == "unbekanntes_papier":
        return "papiere"
    if _split(p):
        return "faelle" if _split_wartet(p, splits) else "splits"
    return "dateien" if art == "unbekanntes_layout" and unterart in DATEI else "faelle"


def ablegbar(p):
    return p["art"] == "unbekanntes_layout" and p.get("unterart") == "unbekannt" and "ablegen" in (p.get("antworten") or [])


def einordnen(punkte, sicher_ids, splits) -> list[dict]:
    """punkte: als_api offener Fragen; sicher_ids: Fragen mit genau einem Ein-Klick-Vorschlag (sammelweg.liste); splits: offene
    Splitvorschläge (kurse.splits.vorschlaege). Setzt je Frage `bereich` und `rang` und gibt sie in Reihenfolge zurück."""
    splits, sicher = {s["id"]: s for s in splits}, set(sicher_ids)
    for p in punkte:
        b = _grund(p, splits)
        if p["id"] in sicher and not _split(p) and b in ("faelle", "dateien"):
            b = "sicher"
        p["bereich"] = b
        p["rang"] = BEREICHE.index(b) * 10 + (1 if p.get("unterart") == "neues_konto" else 5 if _split_wartet(p, splits) else 0)
    return sorted(punkte, key=lambda p: p["rang"])


def naechster_schritt(geordnet) -> dict | None:
    """Oberste Gruppe, die Zahl ihrer Fragen, ob sie ein Sammelfenster hat, und ihre erste Frage; None, wenn nichts zu tun ist."""
    if not geordnet or geordnet[0]["bereich"] == "wartend":
        return None
    b = geordnet[0]["bereich"]
    ps = [p for p in geordnet if p["bereich"] == b]
    return {"bereich": b, "anzahl": len(ps), "sammelfenster": b in SAMMELFENSTER or b == "dateien" and any(map(ablegbar, ps)),
            "frage_id": ps[0]["id"]}


def offene(con, punkte) -> list[dict]:
    """Wie einordnen, holt Sammelweg und Splits selbst (Splits nur, wenn es solche Fragen gibt)."""
    from lotwise.einlesen import sammelweg
    from lotwise.kurse import splits
    return einordnen(punkte, [f["id"] for f in sammelweg.liste(con, punkte)],
                     splits.vorschlaege(con) if any(map(_split, punkte)) else [])

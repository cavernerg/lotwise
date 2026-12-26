"""Woraus eine offene Frage entstand und was dazu eingetragen ist (api_formate 1.5, `quelle` und `eintrag`).

Beides wird beim Lesen aus Beleg, Kontoauszug, Depotauszug, Kursen und Buchungen abgeleitet, nie beim Anlegen gespeichert: Auch eine
längst gespeicherte Frage zeigt damit alles. Eine Angabe ist {feld, typ, wert} mit typ text, tag, stueck, betrag, kurs, art oder
anzahl; Zahlen stehen als Dezimaltext. Fehlt ein Wert, ist `wert` null und `grund` sagt, warum. `abweichend` steht an genau den Werten,
in denen Quelle und Eintrag nicht übereinstimmen. Neue Frageart: Hier ist nur etwas zu tun, wenn ihre Quelle weder ein Dokument noch
eine Buchung ist."""
import json
from collections import Counter
from decimal import Decimal as D

from lotwise import lesestand
from lotwise.einlesen import depots
from lotwise.kern import buchen

NICHT_IM_BELEG = "nicht gelesen"
NICHT_MEHR = "nicht mehr ermittelbar"
FEHLT = "fehlt noch"
HOECHSTENS = 10                       # Buchungen je Frage; darüber sagt `weitere`, wie viele es noch sind
ZEILEN = 10                           # Zeilen eines Kontoauszugs je Frage; darüber nennt `weitere_zeilen` die übrigen
KONTO_TAGE = 5                        # so weit liegen Handelstag und Buchung auf dem Konto üblich auseinander (wie konto._partner)
DEPOTAUSZUG = ("kundenreporting", "jahresdepotauszug")
KURSFRAGEN = ("split", "unechter_split", "split_verdacht")
HERKUNFT = {"yahoo": "von der Kursquelle", "hand": "von Hand", "beleg": "aus einem Beleg"}
TAGE = ("handelstag", "zahltag", "ex_tag", "valuta", "buchungstag", "anschaffung", "kaufdatum")


def _a(feld, typ, wert, grund=None, **mehr):
    leer = wert is None or wert == ""
    return {"feld": feld, "typ": typ, "wert": None if leer else str(wert), **({"grund": grund or NICHT_IM_BELEG} if leer else {}), **mehr}


def _wenn(feld, typ, wert, **mehr):
    return [] if wert is None or wert == "" else [_a(feld, typ, wert, **mehr)]


def _nummer(feld, roh):
    """Konto- oder Depotnummer: immer gekürzt, wie auch immer die Bank sie schreibt."""
    return _a(feld, "text", roh and depots.maskiert(roh))


def _dez(x):
    t = format(D(str(x)), "f")
    return t.rstrip("0").rstrip(".") if "." in t else t


def _cent(ct):
    return None if ct is None else format(D(ct) / 100, ".2f")


def _zahl(x):
    try:
        return None if x is None or x == "" else D(str(x))
    except ArithmeticError:
        return None


def _gelesen(c, dok, welche, grenze):
    return lesestand.merken(c, (welche, dok), lambda: [json.loads(d) for (d,) in c.execute(
        f"SELECT daten FROM extrakt WHERE dokument_id = ? ORDER BY id DESC {grenze}", (dok,))])


def _extrakt(c, dok):
    """Das jüngste Leseergebnis eines Dokuments; je Leseanfrage einmal geholt."""
    return next(iter(_gelesen(c, dok, "quelle", "LIMIT 1")), None) or {}


def _aeltere(c, dok):
    """Die Leseergebnisse davor, das jüngste zuerst: nur holen, wo es auf sie ankommt."""
    return _gelesen(c, dok, "quelle_alt", "LIMIT -1 OFFSET 1")


def _dokumente(c, ids):
    aus = []
    for i in dict.fromkeys(x for x in ids if x is not None):
        r = c.execute("SELECT id, dateiname FROM dokument WHERE id = ?", (i,)).fetchone()
        if r:
            aus.append({"id": r[0], "dateiname": r[1]})
    return aus


def _dokart(c, dok):
    r = c.execute("SELECT belegart FROM dokument WHERE id = ?", (dok,)).fetchone()
    e = _extrakt(c, dok)
    if (r and r[0] == "kontoauszug") or e.get("auszug") or e.get("konto_umsaetze"):
        return "kontoauszug"
    return "depotauszug" if r and r[0] in DEPOTAUSZUG else "beleg"


def _umsatz(c, dok, position):
    """Die Zeile des Kontoauszugs; sie kann beim neuen Lesen weggefallen sein (Position < 0 oder nicht mehr da)."""
    if dok is None or position is None:
        return None
    neu, alt = lambda: [_extrakt(c, dok)], lambda: _aeltere(c, dok)
    return next((u for holen in ((alt, neu) if position < 0 else (neu, alt)) for e in holen() for u in e.get("konto_umsaetze") or []
                 if u.get("position") == abs(position)), None)


def _wer(name, isin, wkn, grund=NICHT_IM_BELEG):
    """Name und Kennnummer, wie die Quelle sie nennt."""
    if not (name or isin or wkn):
        return [_a("name", "text", None, grund)]
    return [_a("name", "text", name, grund), *(_wenn("isin", "text", isin) or _wenn("wkn", "text", wkn) or [_a("isin", "text", None, grund)])]


def _zeile(u):
    """Kontobewegung. Der Text einer privaten Zahlung ist mit `privat` gekennzeichnet: Der angemeldete Nutzer sieht ihn (es ist sein Konto),
    im KI-Zugang lässt ki/formen.py ihn weg. Den Namen der Gegenseite gibt es nur auf der Seite „Umsätze“."""
    from lotwise.einlesen.schluessel import relevant
    if not u:
        return [_a("text", "text", None, NICHT_MEHR)]
    oeffentlich = relevant(u)
    text = _a("text", "text", u.get("text"), **({} if oeffentlich else {"privat": True}))
    wer = _wer(u.get("name"), u.get("isin"), u.get("wkn")) if oeffentlich and (u.get("name") or u.get("isin") or u.get("wkn")) else []
    valuta = u.get("valuta") if u.get("valuta") != u.get("buchungstag") else None
    return [*([] if wer and text["wert"] is None else [text]), *wer, _a("buchungstag", "tag", u.get("buchungstag")), *_wenn("valuta", "tag", valuta),
            *_wenn("stueck", "stueck", u.get("stueck")), _a("betrag", "betrag", u.get("betrag"), waehrung=u.get("waehrung") or "EUR")]


def _vorgang(v):
    """Vorgang einer Abrechnung oder Gutschrift: wer, was, alle Tage mit ihrer Bezeichnung, wie viel."""
    aus = [*_wer(v.get("name"), v.get("isin"), v.get("wkn")), *_wenn("art", "art", v.get("art")), *([_a("storno", "text", "ja")] if v.get("storno") else [])]
    tage = [("handelstag", v.get("datum")), ("ex_tag", v.get("ex_tag")), ("zahltag", v.get("zahltag")), ("valuta", v.get("valuta"))]
    aus += [_a(f, "tag", t) for f, t in tage if t] or [_a("handelstag", "tag", None)]
    aus.append(_a("stueck", "stueck", v.get("stueck")))
    if v.get("kurs") is not None:
        aus.append(_a("kurs", "kurs", v["kurs"], waehrung=v.get("kurs_waehrung") or "EUR"))
    feld = "endbetrag" if v.get("endbetrag") is not None else "netto"
    betrag, waehrung = v.get(feld), v.get(feld + "_waehrung") or "EUR"
    if v.get("brutto") is not None and v.get("brutto") != betrag:
        aus.append(_a("brutto", "betrag", v["brutto"], waehrung=v.get("brutto_waehrung") or "EUR"))
    aus.append(_a("endbetrag", "betrag", betrag, waehrung=waehrung))
    if waehrung != "EUR":
        aus += _wenn("endbetrag_eur", "betrag", v.get(feld + "_eur"), waehrung="EUR")
    return aus


def _bestand(c, dok, p, daten):
    """Zeile des Depotauszugs zum Papier."""
    r = c.execute("""SELECT name_roh, kennung_roh, stichtag, stueck_e6, kurs, kurs_waehrung FROM bestand_bank WHERE papier_id = ?
                     AND (dokument_id = ? OR ? IS NULL) AND (stichtag = ? OR ? IS NULL) ORDER BY id DESC LIMIT 1""",
                  (p["papier_id"], dok, dok, daten.get("stichtag"), daten.get("stichtag"))).fetchone() if p["papier_id"] else None
    if r is None:                     # die Bank führt das Papier an dem Tag nicht, oder der Auszug ist nicht mehr da
        name, isin = _papier(c, p["papier_id"])
        return [_a("name", "text", name, NICHT_MEHR), *_wenn("isin", "text", isin), _a("stichtag", "tag", daten.get("stichtag"), NICHT_MEHR),
                _a("stueck", "stueck", daten.get("bank"), NICHT_MEHR)]
    kurs = _wenn("kurs", "kurs", r[4], waehrung=r[5] or "EUR") if p["unterart"] == "quelle_pruefen" else []
    return [_a("name", "text", r[0]), _a("isin", "text", r[1]), _a("stichtag", "tag", r[2]), _a("stueck", "stueck", _dez(D(r[3]) / 10**6)), *kurs]


def _aus_dokument(c, p, daten):
    dok, position = p["dokument_id"], daten.get("position")
    if position is None and daten.get("position_alt") is not None:
        position = -abs(daten["position_alt"])
    art, e = _dokart(c, dok), _extrakt(c, dok)
    if art == "kontoauszug" and (position is not None or daten.get("umsatz")):
        u = _umsatz(c, dok, position) or daten.get("umsatz")
        angaben = _zeile(u)
        if p["unterart"] == "ignoriertes_depot" and (u or {}).get("depot_nummer"):
            angaben.insert(0, _nummer("depot_nummer", u["depot_nummer"]))
    elif art == "kontoauszug":
        a = e.get("auszug") or {}
        w = a.get("waehrung") or "EUR"
        angaben = [*([_nummer("konto", a["konto"])] if a.get("konto") else []), _a("von", "tag", a.get("von")), _a("bis", "tag", a.get("bis")), _a("zeilen", "anzahl", len(e.get("konto_umsaetze") or [])),
                   *_wenn("saldo_alt", "betrag", a.get("saldo_alt"), waehrung=w), *_wenn("saldo_neu", "betrag", a.get("saldo_neu"), waehrung=w)]
        if p["unterart"] == "fassung" and daten.get("dokument_id"):
            angaben += [{**x, **({"abweichend": True} if x["feld"] == "andere_zeile" else {})} for x in _je_zeile("andere_zeile", "Andere Zeile", _nur_hier(c, dok, daten["dokument_id"]))]
        elif p["art"] == "rechenprobe":           # was mit „trotzdem eintragen“ gebucht würde
            angaben += _je_zeile("gelesene_zeile", "Zeile", e.get("konto_umsaetze") or [])
    elif art == "depotauszug" and (daten.get("stichtag") or p["papier_id"]):
        angaben = _bestand(c, dok, p, daten)
    elif e.get("vorgaenge"):
        angaben = _vorgang(e["vorgaenge"][0])
        if p["unterart"] in ("neues_depot", "layout"):
            angaben.insert(0, _nummer("depot_nummer", e.get("depot_nummer")))
    else:                             # nichts zu lesen: wenigstens, um welche Datei es geht
        r = c.execute("SELECT dateiname, eingang FROM dokument WHERE id = ?", (dok,)).fetchone()
        angaben = [_a("datei", "text", r[0]), _a("eingang", "tag", r[1][:10]), _a("name", "text", None)]
    return {"art": art, "dokumente": _dokumente(c, [dok]), "angaben": angaben}


def _je_zeile(feld, was, zeilen):
    """Zeilen eines Kontoauszugs, je eine Angabe: der Tag steht im Namen, der Betrag ist der Wert."""
    def tag(t):
        return f"{t[8:10]}.{t[5:7]}.{t[:4]}" if t else "ohne Tag"
    return [_a(feld, "betrag", u.get("betrag"), waehrung=u.get("waehrung") or "EUR", bezeichnung=f"{was} vom {tag(u.get('buchungstag'))}") for u in zeilen[:ZEILEN]] + (
        [_a("weitere_zeilen", "anzahl", len(zeilen) - ZEILEN)] if len(zeilen) > ZEILEN else [])


def _nur_hier(c, dok, ander) -> list[dict]:
    """Zeilen dieser Fassung eines Kontoauszugs, die die andere nicht hat, mit Tag und Betrag verglichen und jede so oft, wie sie überzählig ist."""
    schluessel = lambda u: (u.get("buchungstag"), _zahl(u.get("betrag")), u.get("waehrung") or "EUR")        # noqa: E731
    dort, aus = Counter(map(schluessel, _extrakt(c, ander).get("konto_umsaetze") or [])), []
    for u in _extrakt(c, dok).get("konto_umsaetze") or []:
        if dort[schluessel(u)]:
            dort[schluessel(u)] -= 1
        else:
            aus.append(u)
    return aus


def _papier(c, pid):
    r = c.execute("SELECT name, isin FROM papier WHERE id = ?", (pid,)).fetchone() if pid else None
    return (r[0], r[1]) if r else (None, None)


def _bezuege(c, bid):
    return c.execute("SELECT dokument_id, position FROM beleg_bezug WHERE buchung_id = ? ORDER BY rolle = 'bestaetigung', id", (bid,)).fetchall()


def _aus_zeile(c, dok, position):
    u = _umsatz(c, dok, position) if position is not None else None
    v = next(iter(_extrakt(c, dok).get("vorgaenge") or []), None)
    return _zeile(u) if u or v is None else _vorgang(v)


def _aus_buchung(c, p, daten):
    """Frage zu einer vorhandenen Buchung: der Beleg, aus dem sie stammt, sonst die Importdatei oder die Eingabe von Hand."""
    bids = [i for i in dict.fromkeys([*(daten.get("buchungen") or []), p["buchung_id"]]) if i]
    stellen = [tuple(z) for z in daten.get("zeilen") or [] if isinstance(z, list)] or [tuple(z) for b in bids for z in _bezuege(c, b)]
    stellen = [z for z in stellen if c.execute("SELECT 1 FROM dokument WHERE id = ?", (z[0],)).fetchone()]
    if stellen:
        return {"art": _dokart(c, stellen[0][0]), "dokumente": _dokumente(c, [z[0] for z in stellen]), "angaben": _aus_zeile(c, *stellen[0])}
    r = c.execute("SELECT * FROM buchung WHERE id = ?", (bids[0],)).fetchone() if bids else None
    if r is None:
        return None
    r = dict(r)
    art = "import" if r["quelle"] == "datei" or r["stapel_id"] else "depotauszug" if p["unterart"] == "pruefen" and r["einstand_quelle"] == "marktwert" else "hand"
    name, isin = _papier(c, r["papier_id"])
    aus = [_a("name", "text", name), *_wenn("isin", "text", isin), _a("handelstag", "tag", r["datum"]), *_wenn("stueck", "stueck", r["stueck_e6"] and _dez(D(r["stueck_e6"]) / 10**6)),
           *(_wenn("kaufpreis", "betrag", D(r["netto_ct"]) / 100) if p["art"] == "einstand_offen" and r["netto_ct"] else []),
           _a("erfasst", "tag", r["erstellt"][:10])]
    return {"art": art, "dokumente": [], "angaben": aus}


def _anrecht(c, p, daten, q):
    """Name und Kennnummer des Anrechts selbst: aus der Frage, sonst aus der gelesenen Zeile, der Zuordnung oder einem Depotauszug."""
    wert = {a["feld"]: a["wert"] for a in q["angaben"]}
    kennung = daten.get("kennung") or wert.get("isin") or wert.get("wkn")
    if not kennung:
        ks = [k for (k,) in c.execute("SELECT kennung FROM papier_kennung WHERE papier_id = ? AND typ = 'anrecht'", (p["papier_id"],))]
        kennung = ks[0] if len(ks) == 1 else None
    name = daten.get("name") or wert.get("name")
    if not name and kennung:
        r = c.execute("SELECT name_roh FROM bestand_bank WHERE kennung_roh = ? AND name_roh <> '' ORDER BY stichtag DESC LIMIT 1", (kennung,)).fetchone()
        name = r and r[0]
    q["angaben"] = [_a("anrecht", "text", name, NICHT_MEHR), _a("kennung", "text", kennung, NICHT_MEHR),
                    *(a for a in q["angaben"] if a["feld"] not in ("name", "isin", "wkn") and a["wert"] is not None)]


def _tag_quelle(c, daten, q):
    """Der Anschaffungstag steht in einem anderen Beleg als die Einbuchung: seine Bezeichnung und, wenn es ihn noch gibt, sein Beleg."""
    satz = daten.get("quelle") or ""
    q["angaben"].append(_a("anschaffung", "tag", daten.get("anschaffung"), NICHT_MEHR, **({"bezeichnung": satz} if satz else {})))
    jahr = satz[-4:]
    if "Jahresübersicht" in satz and jahr.isdigit():
        doks = [d for (d,) in c.execute("SELECT id FROM dokument WHERE belegart = 'ertraegnisaufstellung' AND fassung_von IS NULL ORDER BY id")
                if str(_extrakt(c, d).get("jahr")) == jahr]
        q["dokumente"] += _dokumente(c, doks[:1])


def _kurs(c, pid, tag, vor=False):
    if not pid:
        return None
    return c.execute(f"""SELECT datum, kurs, waehrung, quelle FROM kurs WHERE papier_id = ? AND datum {'<' if vor else '<='} ? AND quelle <> 'bank'
                         ORDER BY datum DESC, quelle = 'hand' DESC LIMIT 1""", (pid, tag or "9999-12-31")).fetchone()


def davor_je_depot(c, pid, tag) -> list[tuple]:
    """[(Depot, Name, Millionstel Stück)] am Tag vor dem Split, nur Depots mit Bestand: Ein Split gilt für alle zugleich."""
    import datetime as dt
    from lotwise.kern.ableitung import bestand
    if not (pid and tag):
        return []
    vortag = (dt.date.fromisoformat(tag) - dt.timedelta(days=1)).isoformat()
    return [(d, n, m) for d, n in c.execute("SELECT id, name FROM depot ORDER BY name, id").fetchall() if (m := bestand(c, d, pid, vortag)) > 0]


def _stueck_davor(c, pid, tag) -> list[dict]:
    """Stück davor in allen Depots zusammen, dazu je Depot, wenn es mehrere sind: So lässt sich sagen, wie viele es danach sind."""
    je = davor_je_depot(c, pid, tag)
    summe = sum(m for _, _, m in je)
    return _wenn("stueck_vorher", "stueck", _dez(D(summe) / 10**6) if summe else None) + (
        [_a("stueck_depot", "stueck", _dez(D(m) / 10**6), bezeichnung=f"davon in {n}") for _, n, m in je] if len(je) > 1 else [])


def _verhaeltnis(z, n) -> str:
    """„3:1, aus 1 Stück werden 3“: die Schreibweise der Bank und dasselbe in Worten."""
    def lang(x):
        return f"{x:,}".replace(",", ".") if isinstance(x, int) else str(x)
    return f"{z}:{n}, aus {lang(n)} Stück {'wird' if z == 1 else 'werden'} {lang(z)}"


def _aus_kursen(c, p, daten):
    """Fragen aus dem Kursabruf: was die Kursquelle meldet."""
    tag, ende = daten.get("tag") or daten.get("datum"), p["schluessel"].rsplit(":", 1)[-1]
    if not tag and p["unterart"] == "keine_kurse" and len(ende) == 10 and ende[4] == "-":
        tag = ende
    name, isin = _papier(c, p["papier_id"])
    h = daten.get("herkunft")
    if h:
        return [*[_a("name", "text", n) for n in (h.get("namen") or [])[:1] or [None]], *_wenn("symbol", "text", h.get("symbol")), *_wenn("tag", "tag", tag),
                *_wenn("kurs", "kurs", daten.get("kurs"), waehrung=daten.get("waehrung") or "EUR")]
    aus = [_a("name", "text", name, NICHT_MEHR), *_wenn("isin", "text", isin)]
    if daten.get("z") and daten.get("n"):
        return [*aus, _a("tag", "tag", tag, NICHT_MEHR), _a("verhaeltnis", "text", _verhaeltnis(daten["z"], daten["n"]))]
    if p["unterart"] == "waehrungswechsel":
        neu = daten.get("waehrung") or (ende if len(ende) == 3 and ende.isalpha() else None)
        return [*aus, *_wenn("tag", "tag", tag), *_wenn("kurs", "kurs", daten.get("kurs"), waehrung=neu or "EUR"), _a("waehrung", "text", neu, NICHT_MEHR)]
    if p["unterart"] in ("keine_kurse", "kurs_veraltet"):
        return [*aus, _a("letzter_kurs", "tag", tag, "noch nie ein Kurs")]
    vor, da = tag and _kurs(c, p["papier_id"], tag, vor=True), tag and _kurs(c, p["papier_id"], tag)
    ohne = {"waehrung": ""} if p["unterart"] == "einheitenwechsel" else {}      # ob Euro oder Prozent, ist gerade die Frage
    return [*aus, _a("tag", "tag", tag, NICHT_MEHR), *(_wenn("kurs_vorher", "kurs", vor[1], **{"waehrung": vor[2], **ohne}) if vor else []),
            *([_a("kurs", "kurs", da[1], **{"waehrung": da[2], **ohne})] if da and da[0] == tag else [_a("kurs", "kurs", None, NICHT_MEHR)]),
            *([_a("einheit", "text", "nennt die Kursquelle nicht")] if ohne else [])]


def _konto_quelle(c, daten):
    """Einzahlung oder Auszahlung von Hand: die Zeilen des Kontoauszugs, die in Frage kommen. Nennt er keine, der Auszug für diesen Tag."""
    zeilen, konto = daten.get("zeilen") or [], daten.get("ziel_name") or daten.get("bankkonto_name")
    doks = [z.get("dokument_id") for z in zeilen]
    if not zeilen:
        doks = [d for (d,) in c.execute("SELECT dokument_id FROM kontoauszug WHERE 'konto:' || konto = ? AND von <= ? AND bis >= ? ORDER BY von LIMIT 1",
                                        (daten.get("bankkonto"), daten.get("buchungstag"), daten.get("buchungstag")))]
    texte = {i: (t, w) for i, t, w in c.execute(f"SELECT id, coalesce(nullif(text, ''), gegenpartei, vorgang), wertpapier FROM kontobewegung WHERE id IN ({','.join('?' * len(zeilen))})",
                                                [z["bewegung"] for z in zeilen])}
    text = lambda z, i: (_wenn("text", "text", texte[z["bewegung"]][0], **({} if texte[z["bewegung"]][1] else {"privat": True}), **nr(i, "Text"))        # noqa: E731
                         if len(zeilen) > 1 and z["bewegung"] in texte else [])        # sonst sind zwei Zeilen vom selben Tag nicht zu unterscheiden
    nr = lambda i, was: {"bezeichnung": f"{i}. Zeile, {was}"} if len(zeilen) > 1 else {}        # noqa: E731
    angaben = [a for i, z in enumerate(zeilen, 1) for a in (_a("buchungstag", "tag", z["buchungstag"], **nr(i, "Tag")),
                                                            _a("betrag", "betrag", _cent(round(z["betrag"] * 100)), waehrung=z["waehrung"], **nr(i, "Betrag")), *text(z, i))]
    return {"art": "kontoauszug", "dokumente": _dokumente(c, doks), "angaben": [*(angaben or [_a("betrag", "betrag", None, "steht nicht im Auszug")]), _a("konto", "text", konto)]}


def _quelle(c, p, daten):
    if p["unterart"] == "kontobuchung":
        return _konto_quelle(c, daten)
    if p["unterart"] == "uebertrag_abweichung":
        tage = daten.get("tage") or []
        aus = c.execute("SELECT datum, depot_id, papier_id, stueck_e6 FROM buchung WHERE id = ?", (daten.get("auslieferung_id"),)).fetchone()
        depot = aus and c.execute("SELECT name FROM depot WHERE id = ?", (aus[1],)).fetchone()
        alt = daten.get("alt_ct")
        return {"art": "altes_depot", "dokumente": _dokumente(c, [d for d, _ in _bezuege(c, daten.get("auslieferung_id"))]),
                "angaben": [_a("name", "text", _papier(c, p["papier_id"])[0]), _a("depot", "text", depot and depot[0], NICHT_MEHR), _a("abgang", "tag", aus and aus[0], NICHT_MEHR),
                            *(_wenn("stueck", "stueck", aus and aus[3] and _dez(D(aus[3]) / 10**6))),
                            *[_a("kaufdatum", "tag", t) for t in dict.fromkeys(tage[:1] + tage[-1:])], _a("kaufpreis", "betrag", _cent(alt), NICHT_MEHR, waehrung="EUR")]}
    if p["unterart"] == "ohne_papier":
        us = [(z.get("dokument_id"), z.get("umsatz") or {}, z.get("text")) for z in daten.get("zeilen") or [] if isinstance(z, dict)]
        tage = sorted(u["buchungstag"] for _, u, _ in us if u.get("buchungstag"))
        eine = {u.get("waehrung") or "EUR" for _, u, _ in us}
        summe = sum((_zahl(u.get("betrag")) or D(0) for _, u, _ in us), D(0)) if len(eine) == 1 else None
        return {"art": "kontoauszug", "dokumente": _dokumente(c, [d for d, _, _ in us]),
                "angaben": [*_wenn("text", "text", ", ".join(dict.fromkeys(t for _, _, t in us if t))), _a("name", "text", None), _a("zeilen", "anzahl", len(us)),
                            *([_a("von", "tag", tage[0]), _a("bis", "tag", tage[-1])] if tage else []),
                            *_wenn("summe", "betrag", summe, waehrung=next(iter(eine), "EUR"))]}
    if p["dokument_id"] and c.execute("SELECT 1 FROM dokument WHERE id = ?", (p["dokument_id"],)).fetchone():
        return _aus_dokument(c, p, daten)
    if p["art"] == "kurs_unplausibel" and daten.get("stichtag") or daten.get("bank") is not None:
        return {"art": "depotauszug", "dokumente": [], "angaben": _bestand(c, None, p, daten)}
    if p["art"] == "kurs_unplausibel" or p["unterart"] in KURSFRAGEN:
        return {"art": "kurse", "dokumente": [], "angaben": _aus_kursen(c, p, daten)}
    if daten.get("umsatz"):
        return {"art": "kontoauszug", "dokumente": [], "angaben": _zeile(daten["umsatz"])}
    q = _aus_buchung(c, p, daten)
    if q is None:
        name, isin = _papier(c, p["papier_id"])
        q = {"art": "unbekannt", "dokumente": [], "angaben": [_a("name", "text", name or daten.get("bankname"), NICHT_MEHR), *_wenn("isin", "text", isin or daten.get("isin"))]}
    if p["unterart"] == "anrecht_pruefen":
        _anrecht(c, p, daten, q)
    if p["unterart"] == "tag_pruefen":
        _tag_quelle(c, daten, q)
    return q


# ───── was eingetragen ist ─────
def buchungen(c, p, daten):
    """IDs der Buchungen, um die es geht, die wichtigste zuerst."""
    kand = [k.get("buchung_id") if isinstance(k, dict) else k for k in daten.get("kandidaten") or []]
    ids = [p["buchung_id"], *(daten.get("buchungen") or []), daten.get("buchung_id"), *(daten.get("ausser_kraft") if isinstance(daten.get("ausser_kraft"), list) else []), *kand]
    if p["unterart"] == "zweimal_gebucht":           # in der Reihenfolge, in der sie entstanden: die zweite ist die spätere
        ids = daten["buchungen"]
    dok, position = p["dokument_id"], daten.get("position")
    if dok and not any(ids):
        stellen = [daten["position_alt"] and -abs(daten["position_alt"])] if daten.get("position_alt") is not None else list(daten.get("positionen_alt") or [])
        stellen += [] if position is None else [position]
        if stellen:
            ids += [b for s in stellen for (b,) in c.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND position = ?", (dok, s))]
        elif _dokart(c, dok) == "beleg":
            ids += [b for (b,) in c.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND rolle <> 'bestaetigung' ORDER BY id", (dok,))]
        if p["unterart"] == "betrag":
            from lotwise.einlesen import konto
            ids.append(konto.buchung_zur_nummer(c, _umsatz(c, dok, position) or daten.get("umsatz") or {}))
        if p["unterart"] == "fassung" and daten.get("dokument_id"):
            ids += [b for (b,) in c.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? ORDER BY id", (daten["dokument_id"],))]
    return [i for i in dict.fromkeys(ids) if isinstance(i, int)]


def _buchung(c, bid, p):
    r = c.execute("SELECT b.*, p.name AS papier, d.name AS depot FROM buchung b LEFT JOIN papier p ON p.id = b.papier_id JOIN depot d ON d.id = b.depot_id WHERE b.id = ?", (bid,)).fetchone()
    if r is None:
        return None
    r = dict(r)
    geld = r["netto_ct"]
    mehrere = c.execute("SELECT count(*) FROM depot").fetchone()[0] > 1
    betrag = "kaufpreis" if r["art"] in ("einlieferung", "wahldividende", "bezug", "abspaltung") else "erloes" if r["art"] == "auslieferung" else "endbetrag"
    offen = p["art"] == "einstand_offen" and geld is None
    angaben = [_a("art", "art", r["art"]), *_wenn("name", "text", r["papier"]), *_wenn("depot", "text", r["depot"] if mehrere else None), _a("datum", "tag", r["datum"]),
               *_wenn("kaufdatum", "tag", r["ex_tag"] if r["art"] == "einlieferung" else None), *_wenn("stueck", "stueck", r["stueck_e6"] and _dez(D(r["stueck_e6"]) / 10**6)),
               *_wenn("verhaeltnis", "text", _verhaeltnis(r["verh_z"], r["verh_n"]) if r["art"] == "split" else None),
               *([_a(betrag, "betrag", None, FEHLT, waehrung="EUR")] if offen else _wenn(betrag, "betrag", None if geld is None else _cent(geld), waehrung="EUR"))]
    if p["unterart"] == "zweimal_gebucht":           # sonst gleichen sich die zwei bis aufs Haar
        angaben.append(_a("erfasst", "tag", r["erstellt"][:10]))
    if not r["aktiv"]:
        angaben.append(_a("stand", "text", "zurückgenommen"))
    belegt = p["art"] == "doppelt_verdacht" and c.execute("SELECT 1 FROM beleg_bezug WHERE buchung_id = ? AND rolle = 'haupt'", (bid,)).fetchone()
    return {"art": "buchung", "buchung_id": bid, "_papier": r["papier_id"], "angaben": angaben, **({"belegt": True} if belegt else {})}


def _von_hand(c, daten) -> list[tuple[int, str]]:
    """[(Nummer, Tag)] der gefragten Buchung von Hand und, wenn der Auszug dafür nur eine Zeile nennt, der übrigen, die auch auf sie passen."""
    from lotwise.einlesen.kontobuchungen import partner
    tag = lambda i: c.execute("SELECT datum FROM kontobuchung WHERE id = ?", (i,)).fetchone()[0]        # noqa: E731
    return [(i, daten["buchungstag"] if i == daten["kontobuchung"] else tag(i)) for i in partner(c, daten, HOECHSTENS)]


def _in_euro(c, k):
    """(Tag, Kurs, Währung) in Euro zum Devisenkurs des Tages; None ohne ihn oder wenn er schon in Euro ist."""
    if k[2].upper() == "EUR":
        return None
    r = c.execute("SELECT kurs FROM devisenkurs WHERE waehrung = ? AND datum <= ? AND status = 'ok' ORDER BY datum DESC LIMIT 1", (k[2].upper(), k[0])).fetchone()
    return r and round(k[1] * r[0] / (100 if k[2] == "GBp" else 1), 4)


def _eintrag(c, p, daten):
    if p["unterart"] == "kontobuchung":
        return [{"art": "kontobuchung", "kontobuchung": nr, "angaben": [_a("art", "art", daten["art"]), _a("buchungstag", "tag", tag),
                                                    _a("betrag", "betrag", _cent(round(daten["betrag"] * 100)), waehrung=daten["waehrung"]), _a("konto", "text", daten["bankkonto_name"])]}
                for nr, tag in _von_hand(c, daten)]
    if daten.get("app") is not None:
        name, _ = _papier(c, p["papier_id"])
        return [{"art": "bestand", "angaben": [_a("name", "text", name), _a("stichtag", "tag", daten.get("stichtag"), NICHT_MEHR), _a("stueck", "stueck", _dez(daten["app"]))]}]
    if p["art"] == "kurs_unplausibel" or p["unterart"] in KURSFRAGEN:
        tag = daten.get("stichtag")
        k = _kurs(c, p["papier_id"], tag)
        w = c.execute("SELECT waehrung, art FROM papier WHERE id = ?", (p["papier_id"],)).fetchone()
        if k and w and w[1] == "Anleihe" and p["unterart"] == "einheitenwechsel":      # ihr Kurs ist ein Prozentwert, kein Eurobetrag
            k = (*k[:2], "%", k[3])
        davor = _stueck_davor(c, p["papier_id"], daten.get("datum") or daten.get("tag")) if p["unterart"] in KURSFRAGEN else []
        if not k and davor:
            return [{"art": "kurs", "angaben": [_a("name", "text", _papier(c, p["papier_id"])[0]), *davor]}]
        return [{"art": "kurs", "angaben": [_a("name", "text", _papier(c, p["papier_id"])[0]), *davor, _a("letzter_kurs", "tag", k[0]), _a("kurs", "kurs", k[1], waehrung=k[2]),
                 *_wenn("kurs_herkunft", "text", HERKUNFT.get(k[3]) if p["unterart"] in ("keine_kurse", "kurs_veraltet") else None),
                 *_wenn("kurs_eur", "kurs", _in_euro(c, k) if p["unterart"] == "quelle_pruefen" else None, waehrung="EUR"),
                 *_wenn("waehrung", "text", w and w[0] if p["unterart"] == "waehrungswechsel" else None)]}] if k else []
    if p["unterart"] == "derselbe_umsatz":     # worüber schon entschieden ist: die frühere Zeile, dazu ihre Buchung
        alt = [{"art": "kontobewegung", "angaben": _zeile(u)} for pos in daten.get("positionen_alt") or [] if (u := _umsatz(c, p["dokument_id"], pos)) and _aeltere(c, p["dokument_id"])]
        if alt:
            return alt
    aus = [b for i in buchungen(c, p, daten)[:HOECHSTENS] if (b := _buchung(c, i, p))]
    if not aus and p["unterart"] == "anrecht_pruefen":        # nur die Zuordnung, noch keine Buchung damit
        return [{"art": "zuordnung", "angaben": [_a("zuordnung", "text", _papier(c, p["papier_id"])[0], NICHT_MEHR)]}]
    if not aus and p["unterart"] == "fassung" and daten.get("dokument_id"):
        q = _aus_dokument(c, {**p, "dokument_id": daten["dokument_id"]}, {"dokument_id": p["dokument_id"]})
        return [{"art": "beleg", "dokumente": q["dokumente"], "angaben": q["angaben"]}] if q["dokumente"] else []
    return aus


# ───── was nicht übereinstimmt ─────
def _abstand(a, b):
    import datetime as dt
    return abs((dt.date.fromisoformat(a[:10]) - dt.date.fromisoformat(b[:10])).days)


def _sprung(alt, neu) -> str:
    """Um wie viel ein Kurs vom vorigen abweicht, in Worten."""
    v = neu / alt
    if v >= 10 or v <= D("0.1"):
        return f"{round(v)}-mal so hoch" if v > 1 else f"ein {round(1 / v)}tel davon"
    return f"{(v - 1) * 100:+.1f} % zum Kurs davor".replace(".", ",").replace("-", "−")


def _markieren(c, p, q, eintraege):
    """Genau die Werte markieren, in denen Quelle und Eintrag auseinandergehen, auf beiden Seiten; bei einem Kurssprung die zwei Kurse."""
    kurse = {a["feld"]: a for a in q["angaben"] if a["feld"] in ("kurs", "kurs_vorher") and _zahl(a["wert"])}
    if len(kurse) == 2 and kurse["kurs"]["wert"] != kurse["kurs_vorher"]["wert"]:
        kurse["kurs_vorher"].update(abweichend=True, grund="davor")
        kurse["kurs"].update(abweichend=True, grund=_sprung(_zahl(kurse["kurs_vorher"]["wert"]), _zahl(kurse["kurs"]["wert"])))
    if p["unterart"] == "regel":                     # Werte, mit denen sich der Beleg nicht eintragen lässt
        falsch = set(json.loads(p["daten"] or "{}").get("felder") or {})
        for a in q["angaben"]:
            if a["wert"] is not None and (a["feld"] in falsch or a["feld"] == "endbetrag" and falsch & {"netto", "netto_ct", "brutto"}
                                          or a["feld"] in ("handelstag", "zahltag") and "datum" in falsch):
                a.update(abweichend=True, grund="kann nicht stimmen")
    da = {}
    for a in q["angaben"]:
        if a["wert"] is not None:
            da.setdefault(a["feld"], a)
    mark = lambda *xs: [x.update(abweichend=True) for x in xs]
    if p["unterart"] == "kontobuchung":              # nur gegen eine einzelne Zeile; unter mehreren wählt der Nutzer
        if sum(a["feld"] == "betrag" for a in q["angaben"]) == 1:
            for a in [a for x in eintraege for a in x["angaben"]]:
                if a["feld"] in da and da[a["feld"]]["wert"] != a["wert"]:
                    mark(a, da[a["feld"]])
        return
    tage = [da[f] for f in TAGE if f in da and f != "kaufdatum"]
    soll = da.get("endbetrag_eur") or da.get("kaufpreis") or da.get("endbetrag") or da.get("betrag")
    if soll and soll.get("waehrung", "EUR") != "EUR":
        soll = None
    pid = next((buchen.papier_id(c, da[f]["wert"]) for f in ("isin", "wkn") if f in da), None)
    for e in eintraege:
        for a in e["angaben"]:
            f, w = a["feld"], a["wert"]
            if w is None:
                continue
            if f == "stueck" and "stueck" in da and _zahl(w) is not None and _zahl(da["stueck"]["wert"]) not in (None, _zahl(w)) and abs(_zahl(da["stueck"]["wert"])) != abs(_zahl(w)):
                mark(a, da["stueck"])
            elif f in ("endbetrag", "kaufpreis", "erloes", "betrag") and soll and _zahl(soll["wert"]) is not None and abs(_zahl(soll["wert"])) != abs(_zahl(w)):
                mark(a, soll)
            elif f == "kaufdatum" and "kaufdatum" in da and w not in [x["wert"] for x in q["angaben"] if x["feld"] == "kaufdatum"]:
                mark(a, da["kaufdatum"])
            elif f == "datum" and p["unterart"] == "tag_pruefen":
                if "anschaffung" in da and da["anschaffung"]["wert"] != w:
                    mark(a, da["anschaffung"])
            elif f == "datum" and tage and w not in [t["wert"][:10] for t in tage]:
                if q["art"] != "kontoauszug" or min(_abstand(t["wert"], w) for t in tage) > KONTO_TAGE:
                    mark(a, tage[0])
            elif f == "buchungstag" and "buchungstag" in da and da["buchungstag"]["wert"] != w:
                mark(a, da["buchungstag"])
            elif f == "text" and e["art"] == "kontobewegung" and "text" in da and da["text"]["wert"] != w:
                mark(a, da["text"])
            elif f == "name" and "anrecht" in da:
                mark(a, da["anrecht"])
            elif f == "name" and p["unterart"] == "anderes_papier" and "name" in da:
                mark(a, da["name"])
            elif f == "name" and "_papier" in e and pid and e["_papier"] and pid != e["_papier"] and "name" in da:
                mark(a, da["name"])
            elif f == ("kurs_eur" if da.get("kurs", {}).get("waehrung") == "EUR" and any(x["feld"] == "kurs_eur" for x in e["angaben"]) else "kurs") and p["unterart"] == "quelle_pruefen" and "kurs" in da and _zahl(da["kurs"]["wert"]) != _zahl(w):
                mark(a, da["kurs"])
            elif f in ("saldo_alt", "saldo_neu") and f in da and _zahl(da[f]["wert"]) != _zahl(w) or f in ("von", "bis", "zeilen") and f in da and da[f]["wert"] != w:
                mark(a, da[f])
            elif f == "waehrung" and "waehrung" in da and da["waehrung"]["wert"] != w:
                mark(a, da["waehrung"])


def ersatz(c, p) -> dict:
    """Wie `fuer`, wenn sich die Angaben einer Frage nicht mehr lesen lassen: Auf beiden Seiten steht das auch so da."""
    leer = lambda: [_a("name", "text", None, NICHT_MEHR)]        # noqa: E731
    return {"quelle": {"art": "unbekannt", "dokumente": _dokumente(c, [p["dokument_id"]]), "angaben": leer()},
            "eintrag": {"eintraege": [{"art": "unbekannt", "angaben": leer()}], "weitere": 0}}


def fuer(c, p) -> dict:
    """{quelle: {art, dokumente, angaben}, eintrag: {eintraege, weitere}} zu einer offenen Frage (Zeile aus pruefpunkt als dict).
    Leere `eintraege`: Dazu ist noch nichts eingetragen."""
    daten = json.loads(p["daten"]) if p["daten"] else {}
    q, eintraege = _quelle(c, p, daten), _eintrag(c, p, daten)
    _markieren(c, p, q, eintraege)
    for e in eintraege:
        e.pop("_papier", None)
    return {"quelle": q, "eintrag": {"eintraege": eintraege, "weitere": max(0, len(buchungen(c, p, daten)) - HOECHSTENS)}}

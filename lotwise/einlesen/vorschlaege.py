"""Fertig vorbelegte Antworten je Prüfpunkt (api_formate 1.5, `vorschlaege`).

Ein Vorschlag ohne `fehlt` muss sich unverändert buchen lassen: er wird hier gegen die Regeln der Buchungsart geprüft
(kern.buchen.aus_api); was dort scheitert, geht nie hinaus (oder nur mit `fehlt`)."""
import datetime as dt
import json
import re
from decimal import Decimal as D

from lotwise import lesestand
from lotwise.kern import buchen
from lotwise.kern.buchen import Fehler

TITEL = {"kauf": "Kauf", "knockout": "Knock-out", "verkauf": "Verkauf", "rueckzahlung": "Rückzahlung", "kapitalrueckzahlung": "Kapitalrückzahlung",
         "bezug": "Bezug", "gebuehr": "Entgelt", "steuer": "Steuer", "dividende": "Dividende", "split": "Split",
         "einlieferung": "Eingang", "abspaltung": "Abspaltung", "sachdividende": "Sachdividende", "kennungswechsel": "Umtausch"}


def _datum_de(t):
    return f"{t[8:10]}.{t[5:7]}.{t[:4]}" if t else ""


def _ein_depot(c):
    """Für die Regelprüfung eines Vorschlags ohne Depot ein echtes Depot (bei einem einzigen genau das), nie ein Platzhalter:
    sonst ginge die Prüfung auf doppelten Split am selben Tag und Storno an einem „unbekannten Depot“ vorbei."""
    r = c.execute("SELECT id FROM depot ORDER BY id LIMIT 1").fetchone()
    return r[0] if r else None


def eintrag(c, antwort, buchung, fehlt=(), hinweis=None, titel=None):
    """Ein Vorschlag; ohne `fehlt` nur, wenn die Buchung die Regeln ihrer Art erfüllt (sonst None)."""
    fehlt = list(fehlt)
    spaet = buchung.get("_spaet")            # Einstand aus einem späteren Bericht: nie mit einem Klick
    b = {k: v for k, v in buchung.items() if v is not None and k != "_spaet"}
    if not b.get("depot") and c.execute("SELECT count(*) FROM depot").fetchone()[0] > 1:
        fehlt.append("depot")                  # Depot der Frage nicht eindeutig: der Nutzer wählt es (depots)
    if not [f for f in fehlt if f != "depot"]:
        _, fehler = buchen.aus_api(c, {**b, "quelle": "hand", "depot": b.get("depot") or _ein_depot(c)})
        fehler.pop("depot", None)
        if fehler:
            return None
    t = titel or f"{TITEL.get(b.get('art'), b.get('art'))} am {_datum_de(b.get('datum'))}"
    aus = {"titel": t, "antwort": antwort, "werte": {"buchung": b}, "fehlt": fehlt, "hinweis": hinweis}
    if spaet:
        aus["einklick"] = False
        aus["kurs_kommt"] = _kurs_kommt(c, b.get("isin"))
    return aus


def _kurs_kommt(c, isin) -> bool:
    """Holt der Kurslauf den Kurs des Tages noch (Quelle kennt das Papier, noch kein Kurs, Versuche frei)?"""
    from lotwise import db
    from lotwise.kurse import quellen
    r = c.execute("SELECT id FROM papier WHERE isin = ? AND kursquelle = 'yahoo' AND symbol IS NOT NULL", (isin,)).fetchone()
    if not r or quellen.hat_historie(c, r[0]):
        return False
    return (db.einstellung(c, quellen.VERSUCHE, None) or {}).get(str(r[0]), 0) < quellen.VERKAUFT_VERSUCHE


def _bericht_zeilen(c, depot, stichtag):
    return c.execute("""SELECT papier_id, datum_letzte_buchung, sum(stueck_e6) FROM bestand_bank WHERE depot_id = ? AND stichtag = ?
                        AND papier_id IS NOT NULL AND dokument_id = (SELECT max(dokument_id) FROM bestand_bank WHERE depot_id = ? AND stichtag = ?)
                        GROUP BY papier_id, datum_letzte_buchung""", (depot, stichtag, depot, stichtag)).fetchall()


EIGENE_BELEGE = ("kauf", "verkauf", "einlieferung", "auslieferung", "rueckgabe")


def erstes_auftreten(c, depot, stichtag, kind) -> bool:
    """Das Papier hatte im Depot vor dem Stichtag weder Bestand noch irgendeine Buchung (es taucht zum ersten Mal auf)."""
    return not c.execute("SELECT 1 FROM buchung WHERE depot_id = ? AND papier_id = ? AND aktiv = 1 AND datum <= ? LIMIT 1",
                         (depot, kind, stichtag)).fetchone()


def mutter(c, depot, stichtag, kind):
    """Mutterpapier eines neuen Papiers im Bankbericht (Abspaltung, Sachausschüttung), nur wenn eindeutig: das Papier taucht
    zum ersten Mal auf; genau EIN anderes Papier im selben Bericht trägt dasselbe „Datum letzte Buchung“, und es wird gehalten;
    an diesem Tag erklärt kein eigener Beleg (Kauf, Verkauf, Einlieferung …) das Datum bei Mutter oder Tochter. Mehrere Papiere
    mit diesem Datum (Depotübertrag, Sammelkauf): keine Mutter. (Mutter-ID, Tag) oder (None, None)."""
    if not erstes_auftreten(c, depot, stichtag, kind):
        return None, None
    zeilen = _bericht_zeilen(c, depot, stichtag)
    tag = next((d for p, d, _ in zeilen if p == kind and d), None)
    if not tag:
        return None, None
    alle_tage = {r[0] for r in c.execute("""SELECT DISTINCT datum_letzte_buchung FROM bestand_bank WHERE depot_id = ? AND stichtag = ?
                                         AND dokument_id = (SELECT max(dokument_id) FROM bestand_bank WHERE depot_id = ? AND stichtag = ?)""",
                                      (depot, stichtag, depot, stichtag))}
    if alle_tage == {tag}:
        return None, None                  # alle Zeilen mit demselben Datum: kein Merkmal (z. B. Stichtag als Datum)
    gleich = [p for p, d, n in zeilen if p != kind and d == tag and n]
    if len(gleich) != 1:
        return None, None
    m = gleich[0]
    if not c.execute("SELECT 1 FROM abgleich WHERE depot_id = ? AND stichtag = ? AND papier_id = ? AND app_e6 > 0", (depot, stichtag, m)).fetchone():
        return None, None
    platz = ",".join("?" * len(EIGENE_BELEGE))
    if c.execute(f"""SELECT 1 FROM buchung WHERE depot_id = ? AND aktiv = 1 AND datum = ? AND papier_id IN (?, ?)
                     AND art IN ({platz}) LIMIT 1""", (depot, tag, m, kind, *EIGENE_BELEGE)).fetchone():
        return None, None                  # das Datum hat einen eigenen Beleg: keine Abspaltung
    return m, tag


def _tochter(c, depot, tag, mutter_pid):
    """Tochter einer Abspaltung dieser Mutter: offene Bestandsfrage (Bank hat ein Papier mehr) im Depot um den Tag (±120 Tage),
    deren Papier im Bericht dasselbe „Datum letzte Buchung“ wie die Mutter trägt. (Tochter, Stück, Tag) oder (None, None, None)."""
    for papier, daten in c.execute("""SELECT papier_id, daten FROM pruefpunkt WHERE status = 'offen'
                                      AND art IN ('eingang_ohne_beleg', 'bestand_abweichung') AND papier_id IS NOT NULL
                                      AND papier_id <> ? AND schluessel LIKE ?""", (mutter_pid or 0, f"%:{depot}:%")).fetchall():
        d = json.loads(daten or "{}")
        if (d.get("bank") or 0) <= (d.get("app") or 0) or not d.get("stichtag") or abs((_tag(d["stichtag"]) - _tag(tag)).days) > 120:
            continue
        m, datum = mutter(c, depot, d["stichtag"], papier)
        if m == mutter_pid:
            return papier, round((d.get("bank") or 0) - (d.get("app") or 0), 6), datum
    return None, None, None


def _kontozeile_dazu(c, pid, depot, tag):
    """Kapitaltransaktion laut Kontoauszug am selben Papier um den Stichtag (±60 Tage), als Text für den Hinweis, sonst None:
    eine offene Frage, oder eine als Steuer oder Entgelt gebuchte Zeile ohne Zugang dazu. Gebucht erklärt sie die fehlenden
    Stücke so wenig wie offen; sonst machte der Sammelweg mit dem Buchen der Zeile aus dem Zweifel einen Ein-Klick."""
    import datetime as dt
    for daten, papier in c.execute("""SELECT daten, papier_id FROM pruefpunkt WHERE status = 'offen' AND art = 'kapitalmassnahme'
                                      AND unterart = 'konto'""").fetchall():
        d = json.loads(daten or "{}")
        if papier == pid and d.get("tag") and abs((_tag(d["tag"]) - _tag(tag)).days) <= 60:
            return "die Frage zur Zahlung"
    von, bis = ((_tag(tag) + dt.timedelta(n)).isoformat() for n in (-61, 60))
    gebucht = next(_kapitalzeilen_ohne_zugang(c, pid, depot, von, bis), None)
    return gebucht and f"die gebuchte Zahlung vom {_datum_de(gebucht[0])}"


def _tag(t):
    import datetime as dt
    return dt.date.fromisoformat(t[:10])


def _in_euro(c, betrag, waehrung, tag):
    """(Betrag in Euro als Text, Satz für den Hinweis): Euro wie gedruckt ohne Satz, sonst mit dem EZB-Kurs des Tages. Fehlt
    Währung oder Kurs: (None, was fehlt) – nie der gedruckte Betrag als Euro."""
    from lotwise.einlesen import konto
    from lotwise.einlesen.buchen_aus_extrakt import Problem
    if betrag is None or waehrung == "EUR":
        return betrag, None
    if not waehrung:
        return None, "Die Währung der Zeile ist nicht bekannt: bitte den Betrag in Euro eintragen."
    gedruckt = f"{str(betrag).lstrip('+-').replace('.', ',')} {waehrung}"
    try:
        euro = format(konto.in_euro(c, str(betrag).lstrip("+"), waehrung, tag), "f")
    except Problem:
        return None, f"Gedruckt sind {gedruckt}; der Devisenkurs des Tages fehlt noch: bitte den Betrag in Euro eintragen."
    return euro, f"Aus {gedruckt} mit dem EZB-Kurs des Tages umgerechnet."


def _saetze(*teile):
    """Sätze zu einem Hinweis; einem Teil ohne Schlusszeichen (Grund des Lesers) folgt ein Punkt, wenn noch etwas kommt."""
    teile = [x for x in teile if x]
    return " ".join([x if x[-1] in ".!?:" else x + "." for x in teile[:-1]] + teile[-1:]) or None


MASSNAHME_ARTEN = ("bezug", "abspaltung", "wahldividende", "sachdividende", "kennungswechsel")
STEUER_NACH_TAGEN = 270     # Steuer auf eine Kapitalmaßnahme kommt oft Monate später


def _massnahme_gebucht(c, pid, depot, tag, tage):
    """Schon gebuchte Kapitalmaßnahme am Papier (auch als Mutter) im Depot, bis `tage` vor dem Tag und 30 Tage danach."""
    if not (pid and tag):
        return None
    platz = ",".join("?" * len(MASSNAHME_ARTEN))
    return c.execute(f"""SELECT id, art, papier_id, datum FROM buchung WHERE aktiv = 1 AND art IN ({platz}) AND depot_id IS ?
                         AND (papier_id = ? OR gegen_papier_id = ?) AND julianday(?) - julianday(datum) BETWEEN -30 AND ?
                         ORDER BY abs(julianday(?) - julianday(datum)) LIMIT 1""",
                     (*MASSNAHME_ARTEN, depot, pid, pid, tag, tage, tag)).fetchone()


def _anrecht_dividende_zum_termin(c, u):
    """Die Zeile nennt die Kennung eines Anrechts (typ anrecht), und zum Termin (±21 Tage) gibt es einen Beleg mit einer
    Dividende auf genau dieses Anrecht: dann sind es Aktien statt Dividende (Wahldividende), kein Bezug."""
    k = [x for x in (u.get("isin"), u.get("wkn")) if x]
    if not k or not c.execute(f"SELECT 1 FROM papier_kennung WHERE typ = 'anrecht' AND kennung IN ({','.join('?' * len(k))})", k).fetchone():
        return False
    tag = u.get("buchungstag")
    for (daten,) in c.execute("""SELECT x.daten FROM extrakt x JOIN dokument d ON d.id = x.dokument_id
                                 WHERE d.belegart IN ('dividende', 'ausschuettung') AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)"""):
        for v in json.loads(daten).get("vorgaenge") or []:
            t = v.get("zahltag") or v.get("ex_tag")
            if (v.get("isin") in k or v.get("wkn") in k) and t and tag and abs((_tag(t) - _tag(tag)).days) <= 21:
                return True
    return False


ANSCHAFFUNG_VOR_TAGEN = 60   # das Anschaffungsdatum liegt meist zwei bis drei Wochen vor der Einbuchung laut Kontoauszug
EINBUCHUNG = "Tag der Einbuchung laut Kontoauszug, das Anschaffungsdatum kann früher liegen."


def _kennungen(c, pid, typ=None):
    k = {r[0] for r in c.execute("SELECT kennung FROM papier_kennung WHERE papier_id = ?" + (" AND typ = ?" if typ else ""),
                                 (pid, typ) if typ else (pid,))}
    if typ is None:
        k |= {x for x in c.execute("SELECT isin, wkn FROM papier WHERE id = ?", (pid,)).fetchone() or () if x}
    return k


def _extrakte(c, belegarten):
    platz = ",".join("?" * len(belegarten))
    for (daten,) in c.execute(f"""SELECT x.daten FROM extrakt x JOIN dokument d ON d.id = x.dokument_id WHERE d.belegart IN ({platz})
                                  AND d.fassung_von IS NULL AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
                                  ORDER BY d.id""", belegarten):
        yield json.loads(daten)


def _gleiche_stueck(a, b):
    from decimal import Decimal as D, InvalidOperation
    try:
        return abs(D(str(a).replace(",", ".")) - D(str(b).replace(",", "."))) <= D("0.02")
    except (InvalidOperation, ValueError):
        return False


def anschaffungstag(c, pid, stueck, um_tag):
    """Anschaffungsdatum neuer Aktien (Wahldividende) aus gelesenen Belegen, in dieser Folge: Erträgnisaufstellung
    (Ertrag aus Kapitalmaßnahmen am Papier, Zahltag; Anschaffungsdatum einer späteren Veräußerung derselben Stückzahl, die
    nicht zu einem gebuchten Zugang an diesem Tag gehört), dann Zahltag bzw. Ex-Tag einer Dividende auf ein Anrecht des
    Papiers. Gesucht wird bis ANSCHAFFUNG_VOR_TAGEN vor `um_tag` (Tag der Einbuchung) und bis zu ihm. Nennt die erste Quelle
    mit Treffern mehr als einen Tag, gibt es keinen sicheren Tag. (Tag, Quelle als Satzteil) oder (None, None)."""
    import datetime as dt
    if not (pid and um_tag):
        return None, None
    von = (_tag(um_tag) - dt.timedelta(ANSCHAFFUNG_VOR_TAGEN)).isoformat()
    drin = lambda t: bool(t) and von <= t[:10] <= um_tag[:10]
    alle, rechte = _kennungen(c, pid), _kennungen(c, pid, "anrecht")
    ea = list(_extrakte(c, ("ertraegnisaufstellung",)))
    from lotwise.kern.ableitung import ZUGANG
    zugaenge = {r[0] for r in c.execute(f"""SELECT datum FROM buchung WHERE aktiv = 1 AND papier_id = ?
                                           AND art IN ({','.join('?' * len(ZUGANG))})""", (pid, *ZUGANG))}

    def stufen():
        yield {(p["datum"], f"Zahltag laut Jahresübersicht der Bank {e.get('jahr') or ''}".rstrip())
               for e in ea for p in e.get("ertraege") or []
               if "Kapitalma" in (p.get("titel") or "") and {p.get("isin"), p.get("wkn")} & alle and drin(p.get("datum"))
               and (stueck is None or p.get("stueck") is None or _gleiche_stueck(p["stueck"], stueck))}
        yield {(v["anschaffungsdatum"], f"Anschaffungsdatum laut Jahresübersicht der Bank {e.get('jahr') or ''}".rstrip())
               for e in ea for v in e.get("veraeusserungen") or []
               if {v.get("isin"), v.get("wkn")} & alle and drin(v.get("anschaffungsdatum")) and stueck is not None
               and _gleiche_stueck(v.get("stueck_anschaffung"), stueck) and v["anschaffungsdatum"] not in zugaenge}
        if rechte:
            yield {((v.get("zahltag") or v.get("ex_tag")),
                    "Zahltag der Dividende auf das Anrecht" if v.get("zahltag") else "Ex-Tag der Dividende auf das Anrecht")
                   for e in _extrakte(c, ("dividende", "ausschuettung")) for v in e.get("vorgaenge") or []
                   if {v.get("isin"), v.get("wkn")} & rechte and drin(v.get("zahltag") or v.get("ex_tag"))}
    for treffer in stufen():
        if treffer:
            tage = {t for t, _ in treffer}
            return (min(treffer) if len(tage) == 1 else (None, None))
    return None, None


def _kapitalmassnahme(c, p, depot, bank=True):
    from lotwise.einlesen import konto
    daten = json.loads(p["daten"] or "{}")
    u = daten.get("umsatz") or {}
    dep = depot or daten.get("depot")
    tag = u.get("buchungstag") or daten.get("tag")
    pid = p.get("papier_id") or konto._papier_der_zeile(c, u)
    belastung = str(u.get("betrag") or "").startswith("-")
    betrag, umgerechnet = _in_euro(c, u.get("betrag"), konto.waehrung_der_zeile(c, p.get("dokument_id"), daten), tag)
    # Steuer oder Entgelt zu einer schon gebuchten Kapitalmaßnahme: hängt an deren Papier, nie ein eigener Zugang
    vorhanden = _massnahme_gebucht(c, pid, dep, tag, STEUER_NACH_TAGEN) if belastung else None
    if vorhanden:
        st = c.execute("SELECT steuern_ct FROM buchung WHERE id = ?", (vorhanden["id"],)).fetchone()[0]
        betrag_ct = round(abs(float(betrag)) * 100) if betrag is not None else None
        if st and betrag_ct is not None and abs(abs(st) - betrag_ct) <= 1:
            return [{"titel": f"Gehört zur {TITEL.get(vorhanden['art'], vorhanden['art'])} vom {_datum_de(vorhanden['datum'])}",
                     "antwort": "ignorieren", "werte": None, "fehlt": [], "einklick": True,
                     "hinweis": "Die Steuer steht schon in dieser Buchung; für die Zahlung auf dem Konto wird nichts weiter gebucht."}]
        if vorhanden["art"] == "wahldividende":
            # Belastung zu einer gebuchten Wahldividende: Kaufpreis der neuen Aktien oder Steuer auf die Sachausschüttung?
            # Nach der Höhe gegen den Einstand: etwa gleich = Kaufpreis (nie als Steuer), Steuersatz = Steuer; sonst Auswahl
            netto = c.execute("SELECT netto_ct FROM buchung WHERE id = ?", (vorhanden["id"],)).fetchone()[0]
            verh = betrag_ct / netto if netto and betrag_ct is not None else None
            if betrag_ct is not None and (verh is None or 0.8 <= verh <= 1.25):
                return [{"titel": f"Kaufpreis der Wahldividende vom {_datum_de(vorhanden['datum'])}", "antwort": "ignorieren",
                         "werte": None, "fehlt": [], "einklick": False,
                         "hinweis": "Die Belastung entspricht dem Kaufpreis der neuen Aktien, keine Steuer. Weicht der "
                                    "gebuchte Kaufpreis ab, ihn an der Wahldividende auf die Belastung korrigieren."}]
            steuersatz = verh is not None and abs(verh - STEUERSATZ) <= 0.05
        else:
            steuersatz = True
        mutter_isin = _isin(c, pid)
        e = eintrag(c, "andere_art", {"art": "steuer", "isin": mutter_isin, "depot": dep, "datum": tag,
                                       "netto": betrag}, fehlt=[] if betrag is not None else ["netto"],
                    titel=f"Steuer zu {TITEL.get(vorhanden['art'], vorhanden['art'])} vom {_datum_de(vorhanden['datum'])}",
                    hinweis=_saetze("Die Kapitalmaßnahme ist schon gebucht; diese Belastung ist die Steuer darauf (kein zweiter Zugang).", umgerechnet))
        if e and not steuersatz:
            e["einklick"] = False
            e["hinweis"] += " Die Höhe passt weder zum Kaufpreis noch zum Steuersatz: bitte prüfen."
        aus = [e] if e else []
        v = daten.get("vorschlag") or {}
        if v.get("art") == "bezug" and (v.get("stueck") or u.get("stueck")):
            # der Leser hat neue Stücke zu einem Bezugspreis erkannt: Steuer auf die alte oder eine neue Maßnahme, das weiß nur der Nutzer
            aus += _wie_leser(c, p, daten, depot, False) or _kapitalmassnahme_teilweise(c, p, daten, depot)
            for x in aus:
                x["einklick"] = False
                x["hinweis"] = _saetze(x["hinweis"], "Möglich sind Steuer auf die gebuchte Kapitalmaßnahme oder ein neuer Bezug mit "
                                                     "weiteren Stücken: bitte wählen.")
        return aus
    if belastung and _anrecht_dividende_zum_termin(c, u):
        stamm = _isin(c, pid)
        stueck = u.get("stueck")
        # Tag: Anschaffungsdatum bzw. Zahltag aus einem Beleg; sonst der Tag der Einbuchung, dann nie mit einem Klick
        anschaffung, quelle = anschaffungstag(c, pid, stueck, tag)
        e = eintrag(c, "andere_art", {"art": "wahldividende", "isin": stamm, "depot": dep, "datum": anschaffung or tag, "stueck": stueck,
                                       "netto": betrag.lstrip("-") if betrag else None, "einstand_quelle": "konto" if betrag else None},
                    fehlt=([] if stueck else ["stueck"]) + ([] if betrag else ["netto"]),
                    titel="Aktien statt Dividende (Wahldividende)",
                    hinweis="Belastung mit der Kennung eines Anrechts, zu dem es eine Dividende gibt: Aktien statt Dividende. "
                            "Kaufpreis = Belastung. " + (f"Tag = {quelle}; die Zahlung ist vom {_datum_de(tag)}." if anschaffung
                                                         else EINBUCHUNG) + (f" {umgerechnet}" if umgerechnet else ""))
        if e and not anschaffung:
            e["einklick"] = False
        return [e] if e else []
    if not belastung and u.get("betrag") and unklare_gutschrift(daten):
        return _gutschrift_auswahl(c, pid, dep, tag, betrag, umgerechnet, u.get("stueck"))
    aus = _wie_leser(c, p, daten, depot, bank) or _kapitalmassnahme_teilweise(c, p, daten, depot)
    if not (daten.get("vorschlag") or {}).get("art"):      # der Leser hat keine Art erkannt: nie mit einem Klick
        for x in aus:
            x["einklick"] = False
    if (daten.get("vorschlag") or {}).get("art") in ("bezug", "entgelt") and u.get("betrag") and str(u["betrag"]).startswith("-"):
        # Belastung am Papier der Mutter: am Tag einer Abspaltung ist das die Steuer darauf, kein Bezug
        from lotwise.einlesen import konto
        mutter = p.get("papier_id") or konto._papier_der_zeile(c, u)
        kind, stueck, abtag = _tochter(c, depot or daten.get("depot"), u.get("buchungstag") or daten.get("tag"), mutter)
        if mutter and kind:
            felder, fehlt_e, hin = einstand(c, kind, depot or daten.get("depot"), abtag, None, stueck)
            varianten = _einstand_aus_steuer(c, kind, abtag, stueck, betrag, felder, fehlt_e, hin)
            neu = []
            for felder, fehlt_e, hin, ein in varianten:
                a = eintrag(c, "andere_art", {"art": "abspaltung", "isin": _isin(c, kind), "gegen_isin": _isin(c, mutter),
                                              "depot": depot or daten.get("depot"), "datum": abtag,
                                              "stueck": _zahl(stueck) if stueck else None, "steuern": betrag.lstrip("-") if betrag else None,
                                              **{k: v for k, v in felder.items() if k != "_spaet"}},
                            fehlt=([] if stueck else ["stueck"]) + ([] if betrag else ["steuern"]) + fehlt_e,
                            titel="Abspaltung (Steuer darauf)" + (", Kaufpreis geschätzt aus der Steuer" if felder.get("einstand_quelle") == "steuer"
                                                                 else ", eigener Kaufpreis" if "netto" in fehlt_e and ein is False else ""),
                            hinweis="Belastung am Mutterpapier am Tag einer Abspaltung: Steuer auf die Abspaltung. " + _saetze(hin, umgerechnet))
                if a:
                    if ein is False:
                        a["einklick"] = False
                        a["kurs_kommt"] = _kurs_kommt(c, _isin(c, kind))
                    neu.append(a)
            if neu:
                # vor dem Vorschlag des Lesers nur, wenn der nicht zur Bank passt (sonst bliebe ein Bezug ungebucht)
                if not aus or not aus[0].get("einklick", True):
                    aus[0:0] = neu
                else:
                    aus += [{**a, "einklick": False} for a in neu]
    return aus


def unklare_gutschrift(daten) -> bool:
    """Gutschrift einer Kapitaltransaktion, deren Art der Leser nicht erkennt (sein „kapitalrueckzahlung“ heißt nur: weder
    Hebelprodukt noch Spitze). Das kann auch eine Barabfindung oder Dividende sein."""
    u, v = daten.get("umsatz") or {}, daten.get("vorschlag") or {}
    betrag = str(u.get("betrag") or "")
    return v.get("art") in (None, "kapitalrueckzahlung") and u.get("kategorie") != "faellig" and bool(betrag) and not betrag.startswith("-")


def _gutschrift_auswahl(c, pid, depot, tag, betrag, umgerechnet, stueck):
    """Offene Frage zu einer unklaren Gutschrift: die möglichen Arten zur Wahl, keine mit einem Klick. Der Abgang der Stücke nur,
    wenn der Bestand am Tag dafür reicht."""
    from fractions import Fraction
    from lotwise.kern.ableitung import bestand
    b = {"isin": _isin(c, pid), "depot": depot, "datum": tag, "netto": betrag}
    fehlt = [f for f in ("isin", "netto") if not b[f]]
    offen = "Der Auszug nennt die Art der Gutschrift nicht: bitte wählen."
    wahl = [("kapitalrueckzahlung", "Kapitalrückzahlung (Stücke bleiben)", {}, "Geld aus dem Kapital der Gesellschaft; der Bestand bleibt."),
            ("dividende", "Dividende oder Ausschüttung (Stücke bleiben)", {}, "Ertrag in bar; der Bestand bleibt.")]
    try:
        n = int(Fraction(str(stueck).replace(",", ".")) * 10**6) if stueck else 0
    except (ValueError, ZeroDivisionError):
        n = 0
    if pid and depot and tag and 0 < n <= bestand(c, depot, pid, tag):
        wahl.append(("verkauf", "Barabfindung (Stücke gehen ab)", {"stueck": str(stueck).replace(",", ".")},
                     "Die Stücke wurden gegen Geld ausgebucht (Übernahme, Abfindung); gebucht als Verkauf."))
    aus = [eintrag(c, "andere_art", {"art": art, **b, **mehr}, fehlt=fehlt, titel=titel, hinweis=_saetze(offen, satz, umgerechnet))
           for art, titel, mehr, satz in wahl]
    return [{**x, "einklick": False} for x in aus if x]


def _wie_leser(c, p, daten, depot, bank):
    """Der Vorschlag des Lesers als fertige Buchung (Antwort „wie Vorschlag“); lässt er sich nicht ganz buchen: []."""
    from lotwise.einlesen import antworten, konto
    try:
        b = antworten._vorschlag_buchung(c, p, daten)
    except Fehler:
        return []
    b = {**b, "depot": b.get("depot") or depot}
    u = daten.get("umsatz") or {}
    _, umgerechnet = _in_euro(c, u.get("betrag"), konto.waehrung_der_zeile(c, p.get("dokument_id"), daten), b.get("datum"))
    e = eintrag(c, "wie_vorschlag", b, hinweis=_saetze((daten.get("vorschlag") or {}).get("grund"), umgerechnet))
    if e is None:
        return []
    ok, text = zur_bank(c, b, p.get("id")) if bank else (True, None)
    if not ok:
        e["einklick"], e["hinweis"] = False, _saetze(e["hinweis"], text)
    e["bucht"], e["werte"] = e["werte"]["buchung"], None   # „wie Vorschlag buchen“ bucht genau diese Buchung, ohne Werte
    return [e]


ART_DES_VORSCHLAGS = {"knock_out": "knockout", "barausgleich": "dividende", "kapitalrueckzahlung": "kapitalrueckzahlung",
                      "rueckzahlung": "rueckzahlung", "bezug": "bezug", "entgelt": "gebuehr", "steuer": "steuer"}


def _kapitalmassnahme_teilweise(c, p, daten, depot):
    """Lässt sich der Vorschlag nicht ganz buchen (Papier unbekannt, Stück fehlt …): dieselbe Buchung mit dem, was die Zeile
    hergibt, und `fehlt` für den Rest; ohne Vorschlag des Lesers nach dem Vorzeichen (Gutschrift: Kapitalrückzahlung,
    Belastung: Gebühr)."""
    from lotwise.einlesen import konto
    u, v = daten.get("umsatz") or {}, daten.get("vorschlag") or {}
    betrag = str(u.get("betrag") or "").lstrip("+")       # wie gedruckt, nur für das Vorzeichen
    tag, waehrung = u.get("buchungstag") or daten.get("tag"), konto.waehrung_der_zeile(c, p.get("dokument_id"), daten)
    euro, umgerechnet = _in_euro(c, betrag or None, waehrung, tag)
    restwert, _ = _in_euro(c, v.get("restwert"), waehrung, tag)
    art = ART_DES_VORSCHLAGS.get(v.get("art")) or ("kapitalrueckzahlung" if betrag and not betrag.startswith("-") else "gebuehr")
    isin = _isin(c, p.get("papier_id") or konto._papier_der_zeile(c, u))
    b = {"art": art, "isin": isin, "depot": depot or daten.get("depot"), "datum": u.get("buchungstag") or daten.get("tag")}
    hinweis_papier = None
    if art == "rueckzahlung" and not isin:
        from fractions import Fraction
        try:
            zst = int(Fraction(str(u.get("stueck")).replace(",", ".")) * 10**6) if u.get("stueck") else None
        except (ValueError, ZeroDivisionError):
            zst = None
        isin, st = _faellige_anleihe(c, b["depot"], b["datum"], zst)
        if isin:
            b["isin"], v = isin, {**v, "stueck": v.get("stueck") or st}
            hinweis_papier = f"Papier vorgeschlagen: die einzige Anleihe im Depot, die danach laut Bank keinen Bestand mehr hat ({isin})."
    if art in ("knockout", "rueckzahlung", "bezug"):
        b["stueck"] = v.get("stueck") or u.get("stueck")
        b["netto"] = (restwert or euro).lstrip("-") if euro else None
    else:
        b["netto"] = euro
    if art in ("steuer", "gebuehr") and not b.get("isin"):
        # Steuer oder Entgelt zur Position davor (zu_position): deren Papier; sonst eine Kontobuchung mit passender Unterart
        if v.get("zu_position"):
            from lotwise.einlesen.buchen_aus_extrakt import jungster_extrakt
            _, e = jungster_extrakt(c, p["dokument_id"]) if p.get("dokument_id") else (None, None)
            zu = next((x for x in (e or {}).get("konto_umsaetze") or [] if x["position"] == v["zu_position"]), None)
            b["isin"] = _isin(c, konto._papier_der_zeile(c, zu)) if zu else None
        if not b.get("isin"):
            b["unterart"] = ("steuerbelastung" if betrag.startswith("-") else "steuererstattung_sonst") if art == "steuer" else "depotentgelt"
    from lotwise.kern.regeln import REGELN
    fehlt = [f for f in REGELN[art].pflicht if f != "depot" and not b.get(f)]
    if betrag and euro is None and "netto" not in fehlt:
        fehlt.append("netto")
    e = eintrag(c, "andere_art", b, fehlt=fehlt, titel=f"{TITEL.get(art, art)} laut Kontoauszug",
                hinweis=_saetze(hinweis_papier, "Was die Zeile nicht nennt, bitte ergänzen." if fehlt else "Werte laut Kontoauszug.", umgerechnet))
    if e is None:                              # Werte verletzen eine Regel der Art: diese Felder muss der Nutzer nennen
        _, fehler = buchen.aus_api(c, {**{k: x for k, x in b.items() if x is not None}, "quelle": "hand", "depot": b.get("depot") or _ein_depot(c)})
        e = eintrag(c, "andere_art", b, fehlt=[f for f in fehler if f != "depot"] or ["netto"], titel=f"{TITEL.get(art, art)} laut Kontoauszug",
                    hinweis="Diese Angaben bitte prüfen und ergänzen: " + ", ".join(f"{k} ({v})" for k, v in fehler.items() if k != "depot"))
    return [e] if e else []


def _faellige_anleihe(c, depot, tag, zeilen_stueck=None):
    """Fällige Wertpapiere ohne ISIN: die eine Anleihe (Einheit Prozent oder Art Anleihe) mit Bestand am Vortag im Depot, die im
    ersten Bestandsbericht danach fehlt oder 0 hat. (ISIN, Stück) oder (None, None)."""
    import datetime as dt
    from lotwise.kern.ableitung import bestand
    if not (depot and tag):
        return None, None
    vortag = (dt.date.fromisoformat(tag) - dt.timedelta(1)).isoformat()
    bericht = c.execute("SELECT min(stichtag) FROM bestand_bank WHERE depot_id = ? AND stichtag >= ?", (depot, tag)).fetchone()[0]
    treffer = []
    for pid, isin in c.execute("""SELECT DISTINCT p.id, p.isin FROM papier p JOIN buchung b ON b.papier_id = p.id
                                  WHERE b.depot_id = ? AND b.aktiv = 1 AND (p.art IN ('Anleihe', 'Zertifikat') OR b.einheit = 'prozent')""",
                               (depot,)).fetchall():
        n = bestand(c, depot, pid, vortag)
        if n <= 0 or (zeilen_stueck is not None and abs(n - zeilen_stueck) > 20_000):
            continue                         # die Stückzahl der Zeile muss der Bestand sein
        if bericht and c.execute("""SELECT 1 FROM bestand_bank WHERE depot_id = ? AND stichtag = ? AND papier_id = ? AND stueck_e6 > 0""",
                                 (depot, bericht, pid)).fetchone():
            continue                         # laut Bank danach noch da: nicht fällig
        treffer.append((isin, n))
    if len(treffer) != 1:
        return None, None
    from lotwise.zahlen import stueck as st
    return treffer[0][0], _zahl(st(treffer[0][1]))


def _anrecht(c, p, depot):
    """Recht mit Dividende darauf: als Wahldividende (Aktien statt Dividende) am Stammpapier; die Stückzahl der neuen Aktien
    muss der Nutzer nennen."""
    d = json.loads(p["daten"] or "{}")
    stamm = d.get("stammpapier")
    if not stamm:
        return []
    from lotwise.einlesen.buchen_aus_extrakt import jungster_extrakt
    _, e = jungster_extrakt(c, p["dokument_id"]) if p.get("dokument_id") else (None, None)
    v = ((e or {}).get("vorgaenge") or [{}])[0]
    tag = v.get("zahltag") or v.get("datum") or (e or {}).get("belegdatum")
    aus = []
    if p["unterart"] == "anrecht" and v.get("art") in ("kauf", "verkauf"):
        # Kauf oder Verkauf eines Rechts: Bezugsrechte am Stammpapier; ein Kauf gehört zum Bezug (sobald der gebucht ist)
        netto, umgerechnet = v.get("endbetrag_eur"), None
        if netto is None:                  # der Endbetrag ist in der Währung des Belegs gedruckt
            netto, umgerechnet = _in_euro(c, v.get("endbetrag"), v.get("endbetrag_waehrung"), v.get("valuta") or tag)
        netto = (("-" if v["art"] == "kauf" else "") + str(netto).lstrip("-")) if netto is not None else None
        bezug = c.execute("""SELECT id FROM buchung WHERE aktiv = 1 AND art = 'bezug' AND depot_id IS ? AND papier_id =
                             (SELECT id FROM papier WHERE isin = ?) AND abs(julianday(datum) - julianday(?)) <= 30""",
                          (depot, stamm, tag)).fetchone() if v["art"] == "kauf" else None
        b = eintrag(c, "werte_buchen", {"art": "bezugsrecht", "unterart": v["art"], "isin": stamm, "depot": depot, "datum": tag,
                                        "netto": netto, "gehoert_zu": bezug[0] if bezug else None},
                    fehlt=[] if netto else ["netto"], titel=f"Bezugsrechte ({'Kauf' if v['art'] == 'kauf' else 'Verkauf'})",
                    hinweis=_saetze(("Gehört zum Bezug." if bezug else "Zuerst den Bezug buchen (Zahlung auf dem Konto), dann gehört dieser Kauf dazu.")
                                    if v["art"] == "kauf" else "Erlös aus dem Verkauf der Bezugsrechte.", umgerechnet))
        if b and v["art"] == "kauf" and not bezug:
            b["einklick"] = False
        return [b] if b else []
    if p["unterart"] == "anrecht_dividende":
        aus.append({"titel": "Dividende der Aktie", "antwort": "so_buchen", "werte": None, "fehlt": [],
                    "einklick": False, "hinweis": "Bucht die Dividende auf das Anrecht als Dividende der Aktie. Die Stückzahl passt noch "
                                                  "nicht zum Bestand: vermutlich fehlt ein Zugang; ist er gebucht, löst sich die Frage von selbst."})
    pid = c.execute("SELECT id FROM papier WHERE isin = ?", (stamm,)).fetchone()
    if pid and _massnahme_gebucht(c, pid[0], depot, tag, 21):
        return aus                     # Aktien schon gebucht (z. B. aus der Kontozeile): keine zweite Wahldividende
    # Tag der neuen Aktien: Zahltag bzw. Ex-Tag des Belegs, nie der Stichtag des Bankberichts, aus dem die Stückzahl kommt
    sicher = v.get("zahltag") or v.get("ex_tag")
    tag = sicher or v.get("datum") or (e or {}).get("belegdatum")
    stueck, stichtag = _neue_aktien(c, stamm, depot, tag)
    felder, fehlt_e, hin = einstand(c, pid[0] if pid else None, depot, tag, stichtag, stueck)
    w = eintrag(c, "werte_buchen", {"art": "wahldividende", "isin": stamm, "depot": depot, "datum": tag, "ex_tag": v.get("ex_tag"),
                                    "stueck": stueck, **felder}, fehlt=([] if stueck else ["stueck"]) + (fehlt_e if stueck else []),
                titel="Wahldividende (Aktien statt Dividende)",
                hinweis=(f"Neue Aktien laut Depotauszug vom {_datum_de(stichtag)} (Bank mehr als gebucht). " + hin if stueck else
                         "Anzahl der neuen Aktien eintragen; die Barzahlung bleibt als Dividende.")
                + ("" if sicher else " Der Beleg nennt keinen Zahltag: Tag = Datum des Belegs, bitte prüfen."))
    if w and not sicher:
        w["einklick"] = False
    return aus + [w]


def _neue_aktien(c, isin, depot, tag):
    """Stück neuer Aktien aus dem ersten Bestandsbericht nach dem Tag: die Bank hat genau so viele mehr als gebucht (und am
    Bericht davor stimmte der Bestand); sonst (None, None)."""
    if not (isin and depot and tag):
        return None, None
    pid = c.execute("SELECT id FROM papier WHERE isin = ?", (isin,)).fetchone()
    if not pid:
        return None, None
    nach = c.execute("""SELECT stichtag, bank_e6, app_e6 FROM abgleich WHERE depot_id = ? AND papier_id = ? AND stichtag >= ?
                        ORDER BY stichtag LIMIT 1""", (depot, pid[0], tag)).fetchone()
    vor = c.execute("""SELECT status FROM abgleich WHERE depot_id = ? AND papier_id = ? AND stichtag < ? ORDER BY stichtag DESC LIMIT 1""",
                    (depot, pid[0], tag)).fetchone()
    if not nach or nach[1] <= nach[2] or (vor and vor[0] not in ("ok", "hinweis", "quittiert")):
        return None, None
    from lotwise.zahlen import stueck as st
    return _zahl(st(nach[1] - nach[2])), nach[0]


def _isin(c, pid):
    r = c.execute("SELECT isin FROM papier WHERE id = ?", (pid,)).fetchone() if pid else None
    return r[0] if r else None


def _zahl(x):
    return None if x is None else format(x, "g") if isinstance(x, float) else str(x)


def _letzter_passender_stichtag(c, depot, pid, stichtag):
    r = c.execute("""SELECT max(stichtag) FROM abgleich WHERE depot_id = ? AND papier_id = ? AND stichtag < ?
                     AND abs(coalesce(bank_e6, 0) - coalesce(app_e6, 0)) <= 20000""", (depot, pid, stichtag)).fetchone()
    return r[0] if r and r[0] else "0000-00-00"


def _umsatz_zu(c, dok, position):
    from lotwise.einlesen.buchen_aus_extrakt import jungster_extrakt
    _, e = jungster_extrakt(c, dok)
    return next((u for u in (e or {}).get("konto_umsaetze") or [] if u.get("position") == position), None)


def _kapitalzeilen_ohne_zugang(c, pid, depot, von, bis):
    """Als Steuer oder Entgelt gebuchte Kapitaltransaktionen laut Kontoauszug am Papier im Zeitraum (von, bis], zu denen kein
    Zugang gebucht ist (±60 Tage): (Tag, Kontozeile)."""
    from lotwise.kern.ableitung import ZUGANG
    platz = ",".join("?" * len(ZUGANG))
    for tag, dok, pos in c.execute("""SELECT b.datum, z.dokument_id, z.position FROM buchung b JOIN beleg_bezug z
            ON z.buchung_id = b.id AND z.rolle = 'haupt' AND z.position IS NOT NULL
            WHERE b.aktiv = 1 AND b.art IN ('steuer', 'gebuehr') AND b.papier_id = ? AND b.depot_id IS ? AND b.datum > ? AND b.datum <= ?
            ORDER BY b.datum""", (pid, depot, von, bis)).fetchall():
        u = _umsatz_zu(c, dok, pos)
        if u and u.get("kategorie") == "kapitaltransaktion" and not c.execute(
                f"""SELECT 1 FROM buchung WHERE aktiv = 1 AND art IN ({platz}) AND papier_id = ? AND depot_id IS ?
                    AND abs(julianday(datum) - julianday(?)) <= 60""", (*ZUGANG, pid, depot, tag)).fetchone():
            yield tag, u


def _spuren_wahldividende(c, pid, isin, depot, von, bis, stueck):
    """Spuren einer nicht gebuchten Wahldividende im Zeitraum (von, bis]: [(Tag, Beschreibung, Tag sicher)].
    Eine gebuchte Steuer- bzw. Entgeltzeile einer Kapitaltransaktion am Papier ohne Zugang dazu, eine offene Frage zu einer
    Kapitaltransaktion (Belastung) am Papier, jeweils mit passender Stückzahl, sofern die Zeile eine nennt; eine Dividende
    auf ein Anrecht des Papiers (gebucht oder wartend). Tag sicher: aus dem Zahltag eines Belegs."""
    from lotwise.einlesen import konto
    aus = []
    for tag, u in _kapitalzeilen_ohne_zugang(c, pid, depot, von, bis):
        if u.get("stueck") and not _gleiche_stueck(u["stueck"], stueck):
            continue
        aus.append((tag, f"gebuchte Steuerzeile vom {_datum_de(tag)} (Kapitaltransaktion) ohne Zugang dazu", False, "steuer"))
    for daten, papier in c.execute("""SELECT daten, papier_id FROM pruefpunkt WHERE status = 'offen' AND art = 'kapitalmassnahme'
                                      AND unterart = 'konto'""").fetchall():
        u = (json.loads(daten or "{}")).get("umsatz") or {}
        tag = u.get("buchungstag")
        if (papier or konto._papier_der_zeile(c, u)) == pid and tag and von < tag <= bis and str(u.get("betrag") or "").startswith("-") \
                and u.get("stueck") and _gleiche_stueck(u["stueck"], stueck):
            aus.append((tag, f"offene Kapitaltransaktion vom {_datum_de(tag)} über {u['stueck']} Stück", False, "konto"))
    rechte = _kennungen(c, pid, "anrecht")
    if rechte:
        for e in _extrakte(c, ("dividende", "ausschuettung")):
            for v in e.get("vorgaenge") or []:
                tag = v.get("zahltag") or v.get("ex_tag")
                if {v.get("isin"), v.get("wkn")} & rechte and tag and von < tag <= bis:
                    aus.append((tag, f"Dividende auf ein Anrecht ({'Zahltag' if v.get('zahltag') else 'Ex-Tag'} {_datum_de(tag)})", True, "anrecht"))
    return aus


def _recht_wahldividende(c, pid, isin, depot, stichtag, diff):
    """Frage „Recht im Bestand ohne Kapitalmaßnahme“ mit fehlenden Stücken des Stammpapiers: gibt es eine Spur einer
    Wahldividende (_spuren_wahldividende) im Zeitraum seit dem letzten passenden Stichtag, Wahldividende mit diesem Bezug;
    sonst keine Vorschläge (wie bisher). Ein-Klick nur mit sicherem Tag, genau einer Spur und fertigem Einstand."""
    art = _art_der_rechte(c, depot, pid, stichtag)
    if art == "bezug":
        return []                      # Bezugsrecht im Bestand: Bezug, keine Wahldividende (die Kontozeile schlägt ihn vor)
    von = _letzter_passender_stichtag(c, depot, pid, stichtag)
    spuren = _spuren_wahldividende(c, pid, isin, depot, von, stichtag, _zahl(diff))
    kontozeile = next((s for s in spuren if s[3] == "konto"), None)
    aus, tage = [], set()
    for tag, bezug, sicher, _ in spuren:
        anschaffung, quelle = anschaffungstag(c, pid, _zahl(diff), tag)
        datum = anschaffung or tag
        if datum in tage:
            continue
        tage.add(datum)
        felder, fehlt_e, hin = einstand(c, pid, depot, datum, None, diff)
        tag_text = (f"Tag = {quelle}." if anschaffung else "Tag laut Dividendenbeleg." if sicher else EINBUCHUNG)
        e = eintrag(c, "von_hand", {"art": "wahldividende", "isin": isin, "depot": depot, "datum": datum, "stueck": _zahl(diff),
                                    **felder}, fehlt=fehlt_e, titel="Aktien statt Dividende (Wahldividende)",
                    hinweis=f"Recht im Bestand, {_zahl(diff)} Stück fehlen; dazu passt die {bezug}. {tag_text} {hin}")
        if e:
            if not (anschaffung or sicher):
                e["einklick"] = False
            aus.append(e)
    if len(aus) > 1:
        for e in aus:
            e["einklick"] = False
            e["hinweis"] += " Mehrere Spuren passen: bitte den richtigen Tag wählen."
    for e in aus:
        if art is None:                # weder Anrecht noch Bezugsrecht am Namen erkennbar: nie mit einem Klick
            e["einklick"] = False
            e["hinweis"] += " Ob Anrecht oder Bezugsrecht, ist am Namen nicht zu erkennen: bei einem Bezugsrecht ist es ein Bezug."
        if kontozeile:                 # dieselbe Einbuchung erklärt die offene Kontozeile, dort mit dem Kaufpreis: nur dort ein Klick
            e["einklick"] = False
            e["hinweis"] += (f" Die Frage zur Zahlung vom {_datum_de(kontozeile[0])} erklärt dieselbe Einbuchung mit dem Kaufpreis "
                             "als Kaufpreis; besser dort buchen.")
    return aus


ANRECHT_NAME = re.compile(r"\bANR\b|ANR\.|ANRECHT", re.I)
BEZUG_NAME = re.compile(r"\bBZR\b|BZR\.|BEZR|BEZUGSR", re.I)


def _art_der_rechte(c, depot, pid, stichtag):
    """„anrecht“, „bezug“ oder None (nicht zu erkennen) aus den Namen der Rechte des Papiers im Bankbericht des Stichtags."""
    rechte = _kennungen(c, pid, "anrecht")
    platz = ",".join("?" * len(rechte)) or "NULL"
    namen = [r[0] or "" for r in c.execute(f"""SELECT name_roh FROM bestand_bank b WHERE depot_id = ? AND stichtag = ?
                 AND dokument_id = (SELECT max(dokument_id) FROM bestand_bank WHERE depot_id = b.depot_id AND stichtag = b.stichtag)
                 AND (kennung_roh IN ({platz}) OR (papier_id = ? AND (kennung_roh LIKE 'XF%' OR upper(name_roh) LIKE '%ANR.%'
                      OR upper(name_roh) LIKE '%BZR.%')))""", (depot, stichtag, *rechte, pid))]
    bezug, anrecht = any(BEZUG_NAME.search(n) for n in namen), any(ANRECHT_NAME.search(n) for n in namen)
    return "bezug" if bezug and not anrecht else "anrecht" if anrecht and not bezug else None


GESCHAETZT = "Der Tag ist nur geschätzt: Es ist der Tag des Depotauszugs."


def _bestand(c, p, depot):
    """Bestandsabgleich und Eingang ohne Beleg aus dem Abgleich: je Ursache die passenden Buchungen."""
    d = json.loads(p["daten"] or "{}")
    isin, tag, v = _isin(c, p["papier_id"]), d.get("stichtag"), d.get("vorschlag") or {}
    if not isin or not tag:
        return []
    bank, app = d.get("bank") or 0, d.get("app") or 0
    diff = round(abs(bank - app), 6)
    u, aus = d.get("ursache"), []
    if u == "recht":
        return _recht_wahldividende(c, p["papier_id"], isin, depot, tag, diff) if bank > app else []
    if u == "U1" and v.get("verh_z"):
        # gibt es eine Splitfrage der Kursquelle für dieses Papier, deren Tag nehmen (sonst ist der Stichtag nur geschätzt);
        # gebucht wird der Split nur einmal: die Splitfrage schließt sich danach (massnahmen)
        sp = c.execute("""SELECT json_extract(daten, '$.datum') FROM pruefpunkt WHERE status = 'offen' AND art = 'kapitalmassnahme'
                          AND unterart = 'split' AND papier_id = ? AND json_extract(daten, '$.datum') <= ?""", (p["papier_id"], tag)).fetchone()
        e = eintrag(c, "von_hand", {"art": "split", "isin": isin, "depot": depot, "datum": sp[0] if sp else tag, "verh_z": v["verh_z"],
                                    "verh_n": v["verh_n"]}, titel=f"Split {v['verh_z']}:{v['verh_n']}",
                    hinweis="Tag laut Kursquelle." if sp else GESCHAETZT + " Trag den genauen Tag ein.")
        if e and not sp:
            e["einklick"], e["datum_geschaetzt"] = False, True
        aus.append(e)
    if u in ("U2", "U3") or (u is None and bank > app):
        datum = v.get("datum") or tag
        m, abtag = mutter(c, depot, tag, p["papier_id"])
        erst = erstes_auftreten(c, depot, tag, p["papier_id"])
        verwandt = _kontozeile_dazu(c, p["papier_id"], depot, tag)
        ein = [_eingang_marktwert(c, p["papier_id"], isin, depot, datum, tag, diff),
               eintrag(c, "von_hand", {"art": "einlieferung", "isin": isin, "depot": depot, "datum": datum, "stueck": _zahl(diff)},
                       fehlt=["netto"], hinweis="Kaufpreis eintragen.", titel="Eingang mit eigenem Kaufpreis")]
        # woher der vorbelegte Tag kommt: der Auszug nennt je Papier die letzte Buchung, sonst bleibt nur sein Stichtag
        woher = (f"Der Tag ist die letzte Buchung laut Depotauszug vom {_datum_de(tag)}." if v.get("datum")
                 else GESCHAETZT)
        for x in ein:
            if x:
                x["hinweis"], x["datum_geschaetzt"] = _saetze(woher, x.get("hinweis")), not v.get("datum")
        from lotwise.abgleich.bank import gratis
        if g := gratis(bank, app):         # beides möglich: nebeneinander, keins mit einem Klick; ein Eingang erfände sonst einen Kaufpreis
            s = eintrag(c, "von_hand", {"art": "split", "isin": isin, "depot": depot, "datum": datum, "verh_z": g.numerator, "verh_n": g.denominator},
                        titel=f"Gratisaktien oder Split im Verhältnis {g.numerator}:{g.denominator}",
                        hinweis=_saetze(woher, "Wähl das, wenn die neuen Aktien ohne Bezahlung zu deinen alten kamen. Dein Kaufpreis bleibt gleich und "
                                        "verteilt sich auf alle Stücke. Hat deine Bank die Gratisaktien als Ertrag abgerechnet, nimm den Eingang."))
            if s:
                s["einklick"], s["wahl"], s["datum_geschaetzt"] = False, True, not v.get("datum")
                aus.append(s)
                for x in ein:
                    if x:
                        x["einklick"], x["wahl"] = False, True
                        x["hinweis"] = _saetze(x.get("hinweis"), f"Der Zugang passt auch zu Gratisaktien im Verhältnis {g.numerator}:{g.denominator}: "
                                                                 "bitte in der Mitteilung der Bank nachsehen.")
        unterschied = ("Abspaltung, wenn ein gehaltenes Papier an diesem Tag Aktien der neuen Gesellschaft zugeteilt bekam "
                       "(Mitteilung der Bank, Steuerbelastung); Eingang, wenn die Stücke aus einem anderen Depot kamen.")
        unterschied_eingang = ("Eingang, wenn die Stücke aus einem anderen Depot kamen (Übertrag); kam die Zuteilung von einem "
                               "gehaltenen Papier (Mitteilung der Bank, Steuerbelastung), den anderen Vorschlag wählen.")
        if m:                              # eindeutige Mutter: Abspaltung vorn
            felder, fehlt_e, hin = einstand(c, p["papier_id"], depot, abtag, tag, diff)
            a = eintrag(c, "von_hand", {"art": "abspaltung", "isin": isin, "gegen_isin": _isin(c, m), "depot": depot, "datum": abtag,
                                        "stueck": _zahl(diff), **felder}, fehlt=fehlt_e, titel="Abspaltung",
                        hinweis=f"Mutterpapier {_isin(c, m)} hat im Bericht dasselbe Datum der letzten Buchung. " + hin)
            if a:
                a["_eindeutig"] = True
            aus.append(a)
            for x in ein:
                if x:
                    x["einklick"] = False
                    x["hinweis"] = " ".join(y for y in (x.get("hinweis"), unterschied_eingang) if y)
            aus += ein
        elif erst and (u == "U2" or verwandt):
            # erstes Auftreten ohne eindeutige Mutter: beides möglich, keins mit einem Klick, Eingang vorn
            felder, fehlt_e, hin = einstand(c, p["papier_id"], depot, datum, tag, diff)
            a = eintrag(c, "von_hand", {"art": "abspaltung", "isin": isin, "depot": depot, "datum": datum, "stueck": _zahl(diff),
                                        **felder}, fehlt=["gegen_isin"] + fehlt_e, titel="Abspaltung",
                        hinweis="Wähl die Aktie, von der die neuen Stücke stammen. " + unterschied)
            if a:
                a["datum_geschaetzt"] = not v.get("datum")
            for x in ein:
                if x:
                    x["einklick"] = False
                    x["hinweis"] = " ".join(y for y in (x.get("hinweis"), unterschied_eingang) if y)
            aus += ein + [a]
        else:
            for x in ein:
                if x and verwandt:
                    x["einklick"] = False      # die Frage zur Zahlung erklärt es vermutlich (Bezug)
                    x["hinweis"] = " ".join(y for y in (x.get("hinweis"), "Vermutlich ein Bezug oder eine Kapitalmaßnahme "
                                                        f"(siehe {verwandt}), kein Eingang.") if y)
            aus += ein
    if u == "U5" or (u is None and app > bank):
        art = {"knockout": "knockout", "rueckzahlung": "rueckzahlung"}.get(v.get("art"), "verkauf")
        x = eintrag(c, "von_hand", {"art": art, "isin": isin, "depot": depot, "datum": tag, "stueck": _zahl(diff)},
                    fehlt=["netto"], titel=TITEL[art], hinweis=f"{GESCHAETZT} Trag ein, was du dafür bekommen hast; 0 ist erlaubt.")
        if x:
            x["datum_geschaetzt"] = True
            aus.append(x)
        x = eintrag(c, "von_hand", {"art": "auslieferung", "isin": isin, "depot": depot, "datum": tag, "stueck": _zahl(diff)},
                    titel="Aus dem Depot abgegeben (Übertrag)", hinweis=f"{GESCHAETZT} Wähl das, wenn die Stücke in ein anderes Depot gingen: Das ist kein Verkauf. War es eines "
                    "deiner eigenen Depots in Lotwise, gehen Kaufpreis und Kaufdatum mit, sobald der Eingang dort eingetragen ist.")
        if x:
            x["einklick"], x["datum_geschaetzt"] = False, True       # Verkauf oder Übertrag: das weiß nur der Nutzer
            aus.append(x)
    if u == "U6" and v.get("isin"):
        alt_neu = (isin, v["isin"]) if app > bank else (v["isin"], isin)
        x = eintrag(c, "von_hand", {"art": "kennungswechsel", "isin": alt_neu[1], "gegen_isin": alt_neu[0], "depot": depot,
                                    "datum": tag}, fehlt=["verh_z", "verh_n"], titel="Umtausch in die neue Kennung",
                    hinweis=f"{GESCHAETZT} Trag ein, wie viele neue Stücke es für wie viele alte gab.")
        if x:
            x["datum_geschaetzt"] = True
            aus.append(x)
    return [x for x in aus if x]


SPAET_TAGE = 7       # Kurs eines Bankberichts gilt nur bis so viele Tage nach dem Tag als Kurs des Tages
STEUERSATZ = 0.26375  # Kapitalertragsteuer mit Solidaritätszuschlag (ohne Kirchensteuer)


def _einstand_aus_steuer(c, pid, datum, stueck, betrag, felder, fehlt, hinweis):
    """Abspaltung mit Steuerzeile: [(Felder, fehlt, Hinweis, einklick)]. Steuer ÷ Steuersatz ist nur eine Schätzung des Werts,
    den die Bank versteuert hat (Kirchensteuer, Verlustverrechnung und Freistellung verändern die Steuer). Kurs am Tag: der
    Börsenwert am Tag ist der Vorschlag, der Steuerwert steht als Gegenprobe im Hinweis. Kein Kurs am Tag: Auswahl ohne
    Ein-Klick aus „geschätzt aus der Steuer“ und eigenem Einstand."""
    from decimal import Decimal as D
    try:
        wert = (abs(D(str(betrag))) / D(str(STEUERSATZ))).quantize(D("0.01"))
    except Exception:
        wert = None
    am_tag = felder.get("einstand_quelle") == "marktwert" and not felder.get("netto")
    if not wert:
        return [(felder, fehlt, hinweis, None)]
    if am_tag:
        from lotwise.kurse import reihen
        k = lesestand.merken(c, "kurs_eur", lambda: reihen.kurs_eur(c))(pid, datum) if pid and stueck else None
        text = hinweis + f" Gegenprobe: aus der Steuer geschätzt rund {format(wert, 'f')} EUR"
        if k is not None:
            boerse = (D(str(k)) * D(str(stueck))).quantize(D("0.01"))
            text += f", Börsenwert {format(boerse, 'f')} EUR" + (" (deutlich anders: bitte prüfen)." if abs(boerse / wert - 1) > D("0.1") else ".")
        else:
            text += "."
        return [(felder, fehlt, text, None)]
    warum = ("Geschätzt aus der Steuer: Steuer ÷ " f"{STEUERSATZ * 100:.3f} % = {format(wert, 'f')} EUR. Ungenau, weil Kirchensteuer, "
             "Verlustverrechnung und Freistellungsauftrag die Steuer verändern; den genauen Wert nennen die Steuerunterlagen.")
    if felder.get("netto"):
        warum += f" Börsenwert laut spätem Depotauszug: {felder['netto']} EUR."
    return [({"einstand_quelle": "steuer", "netto": format(wert, "f")}, [], warum, False),
            ({}, ["netto"], "Eigenen Kaufpreis eintragen (z. B. aus den Steuerunterlagen).", False)]


def einstand(c, pid, depot, datum, stichtag, stueck):
    """Einstand eines Zugangs ohne Betrag, nur „fertig“ mit Kurs: (Felder, fehlt, Hinweis). Kurs am Tag (bis 7 Tage davor):
    der Server schreibt den Marktwert fest; sonst Kurs aus dem Bankbericht des Stichtags; sonst fehlt netto."""
    import datetime as dt
    from decimal import Decimal as D
    if not (pid and datum and stueck):
        return {}, ["netto"], "Kaufpreis eintragen."
    von = (dt.date.fromisoformat(datum) - dt.timedelta(7)).isoformat()
    if c.execute("""SELECT 1 FROM kurs WHERE papier_id = ? AND datum BETWEEN ? AND ? AND status IN ('ok','korrigiert','vorlaeufig')
                    LIMIT 1""", (pid, von, datum)).fetchone():
        return {"einstand_quelle": "marktwert"}, [], "Kaufpreis = Börsenwert am Tag."
    r = c.execute("""SELECT sum(marktwert_ct), sum(stueck_e6), stichtag FROM bestand_bank WHERE papier_id = ? AND depot_id = ?
                     AND stichtag = coalesce(?, (SELECT min(stichtag) FROM bestand_bank WHERE papier_id = ? AND depot_id = ? AND stichtag >= ?))
                     AND marktwert_ct > 0""", (pid, depot, stichtag, pid, depot, datum)).fetchone()
    if r and r[0] and r[1]:
        kurs = D(r[0]) / 100 / (D(r[1]) / 10**6)
        abstand = (dt.date.fromisoformat(r[2]) - dt.date.fromisoformat(datum)).days
        felder = {"einstand_quelle": "marktwert", "netto": format((kurs * D(str(stueck))).quantize(D("0.01")), "f")}
        if abstand > SPAET_TAGE:
            felder["_spaet"] = True
        return (felder, [], f"Kein Kurs am Tag: Kaufpreis mit dem Kurs aus dem Depotauszug vom {_datum_de(r[2])} "
                            f"({format(kurs.quantize(D('0.0001')), 'f')} EUR je Stück)"
                            + (f", {abstand} Tage nach dem Tag: nur eine Annahme, bitte prüfen (der Kurs des Tages wird nachgeholt)."
                               if abstand > SPAET_TAGE else "."))
    return {}, ["netto"], "Kein Kurs am Tag und keiner im Depotauszug: Kaufpreis eintragen."


def _eingang_marktwert(c, pid, isin, depot, datum, stichtag, stueck):
    """Eingang zum Börsenwert: fertig nur mit einem Kurs. Gibt es am Tag (bis 7 Tage davor) einen Kurs, rechnet der Server
    ihn ein; sonst der Kurs aus dem Bankbericht des Stichtags (gekennzeichnet); sonst muss der Nutzer den Einstand nennen."""
    import datetime as dt
    von = (dt.date.fromisoformat(datum) - dt.timedelta(7)).isoformat()
    b = {"art": "einlieferung", "isin": isin, "depot": depot, "datum": datum, "stueck": _zahl(stueck), "einstand_quelle": "marktwert"}
    if c.execute("""SELECT 1 FROM kurs WHERE papier_id = ? AND datum BETWEEN ? AND ? AND status IN ('ok','korrigiert','vorlaeufig')
                    LIMIT 1""", (pid, von, datum)).fetchone():
        return eintrag(c, "von_hand", b, hinweis="Kaufpreis = Börsenwert am Eingangstag.", titel="Eingang zum Börsenwert")
    r = c.execute("""SELECT sum(marktwert_ct), sum(stueck_e6) FROM bestand_bank WHERE papier_id = ? AND depot_id = ? AND stichtag = ?
                     AND dokument_id = (SELECT max(dokument_id) FROM bestand_bank WHERE depot_id = ? AND stichtag = ?)""",
                  (pid, depot, stichtag, depot, stichtag)).fetchone()
    if r and r[0] and r[1]:
        from decimal import Decimal as D
        kurs = D(r[0]) / 100 / (D(r[1]) / 10**6)
        netto = (kurs * D(str(stueck))).quantize(D("0.01"))
        abstand = (dt.date.fromisoformat(stichtag) - dt.date.fromisoformat(datum)).days
        spaet = abstand > SPAET_TAGE
        return eintrag(c, "von_hand", {**b, "netto": format(netto, "f"), "_spaet": spaet}, titel="Eingang zum Börsenwert laut Depotauszug",
                       hinweis=f"Kein Kurs am Eingangstag: Kaufpreis mit dem Kurs aus dem Depotauszug vom {_datum_de(stichtag)} "
                               f"({format(kurs.quantize(D('0.0001')), 'f')} EUR je Stück)"
                               + (f", {abstand} Tage nach dem Eingangstag: nur eine Annahme, bitte prüfen (der Kurs des Tages wird "
                                  "nachgeholt)." if spaet else "."))
    return eintrag(c, "von_hand", {k: v for k, v in b.items() if k != "einstand_quelle"}, fehlt=["netto"],
                   titel="Eingang zum Börsenwert", hinweis="Kein Kurs am Eingangstag und keiner im Depotauszug: Kaufpreis eintragen.")


KONTO_ART = {"kauf": "kauf", "verkauf": "verkauf", "ertrag": "dividende", "vorabpauschale": "vorabpauschale",
             "depotentgelt": "gebuehr", "steuerbelastung": "steuer", "steuererstattung_sonst": "steuer",
             "steuererstattung_wertpapier": "steuer", "quellensteuer_erstattung": "steuer"}


def _kontozeile(c, p, depot):
    """Kontobuchung ohne Beleg: die Buchung laut Zeile."""
    from lotwise.einlesen import konto
    d = json.loads(p["daten"] or "{}")
    u = d.get("umsatz") or {}
    art = KONTO_ART.get(u.get("kategorie") or p["unterart"])
    if not art or u.get("betrag") is None:
        return []
    nr = konto.buchung_zur_nummer(c, u)
    if nr is not None:                     # die Belegnummer nennt die Buchung: nie eine zweite daraus
        return [_gehoert_zu(c, nr, u, "Die Belegnummer der Zeile gehört zu dieser Buchung", betrag=_betrag_der_zeile(c, p, d, u))]
    pid = konto._papier_der_zeile(c, u)
    isin = _isin(c, pid)
    betrag, umgerechnet = _in_euro(c, str(u["betrag"]).lstrip("+"), konto.waehrung_der_zeile(c, p.get("dokument_id"), d), u.get("buchungstag"))
    b = {"art": art, "depot": depot, "datum": u.get("buchungstag"), "isin": isin}
    fehlt = []
    if art in ("kauf", "verkauf"):
        b.update(stueck=u.get("stueck"), netto=betrag and betrag.lstrip("-"))
        fehlt = [] if u.get("stueck") and isin else [f for f, w in (("isin", isin), ("stueck", u.get("stueck"))) if not w]
    elif art in ("dividende", "vorabpauschale"):
        b["netto"] = betrag
        fehlt = [] if isin else ["isin"]
    else:
        from lotwise.kern.regeln import UNTERARTEN_KONTO
        kat = u.get("kategorie")
        b.update(netto=betrag, unterart=kat if kat in UNTERARTEN_KONTO else ("steuererstattung_sonst" if art == "steuer" else "depotentgelt"))
    if betrag is None:
        fehlt = [*fehlt, "netto"]
    e = eintrag(c, "von_hand", b, fehlt=fehlt, hinweis=_saetze("Werte laut Kontoauszug.", umgerechnet))
    aehnlich = _aehnliche(c, b) if e and not fehlt else []
    if aehnlich:
        e["einklick"] = False
        e["hinweis"] += " Im Depot steht schon eine ähnliche Buchung: nur buchen, wenn es ein weiterer Vorgang ist."
    zu = [_gehoert_zu(c, bid, u, "Ähnliche Buchung im Depot", betrag=betrag) for bid in aehnlich]
    ziel, tag = D(str(betrag)) if betrag else D(0), u.get("buchungstag") or ""
    abstand = lambda z: abs((dt.date.fromisoformat(z["datum"][:10]) - dt.date.fromisoformat(tag[:10])).days) if tag else 0        # noqa: E731
    zu.sort(key=lambda v: (abs(abs(D(v["zu"]["netto"] or 0)) - abs(ziel)), abstand(v["zu"]), v["werte"]["buchung_id"]))      # die passendste zuerst
    return zu + ([e] if e else [])


def _betrag_der_zeile(c, p, d, u):
    from lotwise.einlesen import konto
    return _in_euro(c, str(u["betrag"]).lstrip("+"), konto.waehrung_der_zeile(c, p.get("dokument_id"), d), u.get("buchungstag"))[0]


def _gehoert_zu(c, bid, u, warum, betrag=None):
    """Die Zeile bestätigt eine vorhandene Buchung (bucht nichts); nie mit einem Klick, weil etwas abweicht. zu: woran man die
    Buchung erkennt, und worin sie von der Zeile abweicht."""
    from lotwise.einlesen.quelle import KONTO_TAGE
    r = c.execute("""SELECT b.art, b.datum, b.stueck_e6, b.netto_ct, b.erstellt, d.name AS depot FROM buchung b JOIN depot d ON d.id = b.depot_id
                     WHERE b.id = ?""", (bid,)).fetchone()
    stueck = None if r["stueck_e6"] is None else format((D(r["stueck_e6"]) / 10**6).normalize(), "f")
    netto = None if r["netto_ct"] is None else format(D(r["netto_ct"]) / 100, ".2f")
    ab = [f for f, anders in (("datum", u.get("buchungstag") and abs((dt.date.fromisoformat(r["datum"][:10]) - dt.date.fromisoformat(u["buchungstag"][:10])).days) > KONTO_TAGE),
                              ("stueck", u.get("stueck") and stueck and abs(D(str(u["stueck"]))) != abs(D(stueck))),
                              ("netto", betrag and netto and abs(D(str(betrag))) != abs(D(netto)))) if anders]
    datei = c.execute("""SELECT d.dateiname FROM beleg_bezug z JOIN dokument d ON d.id = z.dokument_id WHERE z.buchung_id = ? AND z.rolle <> 'bestaetigung'
                         ORDER BY z.id LIMIT 1""", (bid,)).fetchone()
    de = lambda x: f"{x:.2f}".replace(".", ",")
    gebucht = f"gebucht sind {de(abs(r['netto_ct']) / 100)} EUR, " if r["netto_ct"] is not None else ""
    return {"titel": f"Gehört zur Buchung {TITEL.get(r['art'], r['art'].capitalize())} vom {_datum_de(r['datum'])}"
                     + (f" über {de(abs(r['netto_ct']) / 100)} EUR" if r["netto_ct"] is not None else ""), "antwort": "gehoert_zu",
            "werte": {"buchung_id": bid}, "fehlt": [], "einklick": False,
            "zu": {"art": r["art"], "datum": r["datum"], "stueck": stueck, "netto": netto, "beleg": datei is not None, "datei": datei and datei[0],
                   "depot": r["depot"], "buchung_id": bid, "erstellt": r["erstellt"] + "Z", "weicht_ab": ab},
            "hinweis": f"{warum}: {gebucht}auf dem Konto stehen {de(abs(float(u['betrag'])))} {u.get('waehrung') or 'EUR'}. Die Zeile bucht nichts; "
                       "stimmt der gebuchte Betrag nicht, die Buchung korrigieren."}


def _aehnliche(c, b):
    """Vorhandene Buchungen, die derselbe Vorgang sein können (Kandidatensuche) und noch keine Kontozeile haben."""
    from lotwise.einlesen import konto
    from lotwise.kern import kandidaten
    zeile, fehler = buchen.aus_api(c, {**{k: v for k, v in b.items() if v is not None}, "quelle": "hand"})
    if fehler:
        return []
    return [t["buchung_id"] for t in kandidaten.suche(c, {**zeile, "id": None}, "alle") if not konto._schon_bestaetigt(c, t["buchung_id"])]


def _luecke(c, p, depot):
    """Lücke einer Kontozeile ohne Beleg und Buchung: die Buchung laut Zeile, an diese Position gebunden (werte_buchen)."""
    d = json.loads(p["daten"] or "{}")
    if d.get("grund") != "ohne_buchung":
        return []
    aus = _kontozeile(c, {**p, "daten": json.dumps({"umsatz": d.get("umsatz") or {}}), "unterart": (d.get("umsatz") or {}).get("kategorie")},
                      depot)
    return [{**x, "antwort": "werte_buchen"} for x in aus if x["antwort"] == "von_hand"]     # „gehört zu“ kennt diese Frage nicht


def _split(c, p, depot):
    """Split laut Kurslauf: passt er zur Bank, „wie Vorschlag“; passt er erst nach dem vorigen Split desselben Papiers oder
    bestätigt ihn die Bank nicht genau, trotzdem als fertige Buchung mit Hinweis (der Nutzer entscheidet)."""
    from lotwise.kurse import splits
    s = next((x for x in lesestand.merken(c, "splitvorschlaege", lambda: splits.vorschlaege(c)) if x["id"] == p["id"]), None)
    if s is None or c.execute("""SELECT 1 FROM buchung WHERE aktiv = 1 AND art = 'split' AND papier_id = ?
                                 AND abs(julianday(datum) - julianday(?)) <= 10""", (p["papier_id"], s["datum"])).fetchone():
        return []                      # schon gebucht (z. B. über die Bestandsfrage): nie ein zweites Mal
    if s["passt"]:
        z, n = s["verhaeltnis"].split(":")
        return [{"titel": f"Split {s['verhaeltnis']} am {_datum_de(s['datum'])}", "antwort": "wie_vorschlag", "werte": None, "fehlt": [],
                 "hinweis": "Passt genau zu den Depotauszügen der Bank.",
                 "bucht": {"art": "split", "isin": s["isin"], "depot": s.get("depot"), "datum": s["datum"], "verh_z": int(z), "verh_n": int(n)}}]
    z, n = s["verhaeltnis"].split(":")
    hinweis = ("Passt, sobald der vorige Split desselben Papiers eingetragen ist (beide zusammen eintragen)." if s.get("passt_nach")
               else "Die Depotauszüge bestätigen ihn nicht genau. Trag ihn nur ein, wenn du sicher bist.")
    e = eintrag(c, "andere_art", {"art": "split", "isin": s["isin"], "depot": depot or s.get("depot") or _eines(c, p, s["datum"]), "datum": s["datum"],
                                  "verh_z": int(z), "verh_n": int(n)}, titel=f"Split {s['verhaeltnis']} am {_datum_de(s['datum'])}",
                hinweis=hinweis)
    if e:
        e["einklick"] = False          # nie der hervorgehobene Weg, solange die Bank ihn nicht bestätigt
    return [e] if e else []


def _eines(c, p, tag):
    """Ein Split gilt für das Papier in allen Depots; gebucht wird er in einem, in dem es liegt. Danach zu fragen, wäre eine Frage zu viel."""
    from lotwise.einlesen.quelle import davor_je_depot
    return next((d for d, _, _ in davor_je_depot(c, p["papier_id"], tag)), None)


def _papier_recht(c, p):
    """Unbekanntes Papier, das ein Anrecht, Bezugsrecht oder eine Spitze ist: Kennung des Stammpapiers, kein eigenes Papier."""
    from lotwise.einlesen import papiervorschlag
    d = json.loads(p["daten"] or "{}")
    r = papiervorschlag.recht(c, d.get("bankname") or "")
    if not r["recht"] or not r["stammpapier"]:
        return []
    return [{"titel": f"Kennung von {r['stammpapier']} (kein eigenes Papier)", "antwort": "kennung_von",
             "werte": {"isin": r["stammpapier"], "typ": "anrecht"}, "fehlt": [],
             "hinweis": "Anrecht, Bezugsrecht oder Spitze: gehört zu einer Aktie."}]


def _tag_pruefen(c, p):
    """Wahldividende mit dem Tag der Einbuchung, ein Beleg nennt ein früheres Anschaffungsdatum (aus der Neuprüfung): der
    Nutzer entscheidet, nie mit einem Klick."""
    d = json.loads(p["daten"] or "{}")
    if not d.get("anschaffung"):
        return []
    return [{"titel": f"Tag auf den {_datum_de(d['anschaffung'])} setzen", "antwort": "wie_vorschlag", "werte": None, "fehlt": [],
             "einklick": False, "hinweis": f"{d.get('quelle') or 'Laut Beleg'}: {_datum_de(d['anschaffung'])}. Bestände an den Tagen der Depotauszüge "
                                           "bleiben gleich; Haltedauer und Rendite rechnen ab dem Anschaffungsdatum."},
            {"titel": f"Tag {_datum_de(d.get('datum'))} behalten", "antwort": "ignorieren", "werte": None, "fehlt": [], "einklick": False,
             "hinweis": "Die Buchung bleibt, wie sie ist."}]


def _quelle_pruefen(c, p):
    """Kursquelle weicht von der Bank ab: Bankkurse für die genannten Stichtage nehmen, Kurs ist richtig, oder Kurse sperren."""
    d = json.loads(p["daten"] or "{}")
    tage = d.get("stichtage") or [d.get("stichtag")]
    mit_bank = c.execute(f"""SELECT count(DISTINCT stichtag) FROM bestand_bank WHERE papier_id = ? AND kurs > 0 AND kurs_waehrung IS NOT NULL
                            AND stichtag IN ({','.join('?' * len(tage))})""", (p["papier_id"], *tage)).fetchone()[0]
    aus = []
    if mit_bank:
        # empfohlen, wenn die Abweichung an allen genannten Stichtagen (mindestens zwei) derselbe Faktor ist: die Quelle hat
        # zurückgerechnet (z. B. Bezugsrecht), die Bank hat recht
        verh = [1 + r[0] for r in c.execute(f"""SELECT kursabweichung FROM abgleich WHERE papier_id = ? AND kursabweichung IS NOT NULL
                                               AND stichtag IN ({','.join('?' * len(tage))})""", (p["papier_id"], *tage))]
        fest = len(verh) >= 2 and max(verh) / min(verh) - 1 <= 0.005
        aus.append({"titel": f"Kurse der Bank nehmen ({mit_bank} {'Tag' if mit_bank == 1 else 'Tage'})", "antwort": "handkurs", "werte": {"bankkurse": True}, "fehlt": [],
                    "empfohlen": fest,
                    "hinweis": "Die Kurse aus den Depotauszügen gelten an diesen Tagen vor der Kursquelle."
                               + (" Empfohlen: die Quelle weicht überall um denselben Faktor ab." if fest else "")})
    aus.append({"titel": "Kurs der Quelle ist richtig", "antwort": "kurs_ok", "werte": None, "fehlt": [],
                "hinweis": "Die Abweichung ist erklärt (z. B. andere Börse); die Kurse bleiben."})
    aus.append({"titel": "Kurse der Quelle an diesen Tagen sperren", "antwort": "sperren", "werte": None, "fehlt": [],
                "hinweis": "Ein anderes Symbol stellt man beim Papier ein."})
    return aus


def fuer(c, p, depot) -> list[dict]:
    """Vorschläge der Frage; jeder trägt `einklick`: nur wahr, wenn nichts fehlt, der Tag nicht geschätzt ist und die Buchung zur Bank passt.
    `geschaetzt` nennt die Felder, die Lotwise nur schätzt: Die Oberfläche hebt einen solchen Vorschlag nie hervor und sagt es am Knopf."""
    aus = _fuer(c, p, depot)
    for v in aus:
        v.setdefault("empfohlen", False)
        b = v.get("bucht") or (v.get("werte") or {}).get("buchung") or {}
        v["geschaetzt"] = [*(["datum"] if v.get("datum_geschaetzt") else []), *(["netto"] if b.get("einstand_quelle") in ("marktwert", "steuer") else [])]
        if v.get("datum_geschaetzt"):
            v["einklick"] = False
        if "einklick" not in v:
            v["einklick"] = not v["fehlt"]
        if v["einklick"] and (b := (v.get("werte") or {}).get("buchung")):
            ok, text = zur_bank(c, b, dict(p).get("id"))
            if not ok:
                v["einklick"] = False
                v["hinweis"] = " ".join(x for x in (v.get("hinweis"), text) if x)
    # „Bestand passt danach“ ist notwendig, nicht hinreichend: erklären mehrere Arten den Bestand gleich gut, bekommt keine den
    # Ein-Klick, außer ein Beleg oder Berichtsmerkmal spricht eindeutig für eine (_eindeutig)
    from lotwise.kern.ableitung import ABGANG, ZUGANG
    bestand_ = [v for v in aus if v["einklick"] and ((v.get("werte") or {}).get("buchung") or {}).get("art") in ZUGANG + ABGANG + ("split",)]
    arten = {v["werte"]["buchung"]["art"] for v in bestand_}
    if len(arten) > 1:
        eindeutig = [v for v in bestand_ if v.get("_eindeutig")]
        for v in bestand_:
            if v not in eindeutig[:1]:
                v["einklick"] = False
                v["hinweis"] = " ".join(x for x in (v.get("hinweis"), "Mehrere Buchungen erklären den Bestand gleich gut: bitte wählen.") if x)
    for v in aus:
        v.pop("_eindeutig", None)
    return aus


def zur_bank(c, b, frage=None) -> tuple[bool, str | None]:
    """Verträgt sich die Buchung mit dem nächsten Bestandsbericht des Depots (Stichtag ab dem Tag der Buchung)? Ja, wenn der
    Bestand danach genau stimmt, oder wenn er näher rückt, nicht über die Bank hinausgeht und andere offene Vorschläge desselben
    Papiers genau den Rest erklären. Steht das Papier nicht im Bericht, hat die Bank 0. Ohne Bericht danach oder ohne Wirkung auf
    den Bestand: (True, None). frage: der eigene Prüfpunkt (zählt nicht als „anderer“)."""
    from lotwise.abgleich.bank import TOLERANZ_E6
    from lotwise.kern import buchen as kb
    from lotwise.kern.ableitung import ABGANG, ZUGANG
    from lotwise.zahlen import stueck as st
    art, isin, depot, datum = b.get("art"), b.get("isin"), b.get("depot"), b.get("datum")
    if art not in ZUGANG + ABGANG + ("split",) or not (isin and depot and datum):
        return True, None
    pid = kb.papier_id(c, isin)
    tag = c.execute("SELECT min(stichtag) FROM bestand_bank WHERE depot_id = ? AND stichtag >= ?", (depot, datum)).fetchone()[0]
    if pid is None or tag is None:
        return True, None
    pap = _papiere(c)
    pid = pap.am(pid, tag)
    bank, app = c.execute("SELECT bank_e6, app_e6 FROM abgleich WHERE depot_id = ? AND papier_id = ? AND stichtag = ?",
                          (depot, pid, tag)).fetchone() or (0, 0)
    n = _wirkung(c, pap, b, depot, pid, tag)
    if n is None:
        return False, "Die Stückzahl ist nicht lesbar: bitte prüfen."
    vor, nach = bank - app, bank - app - n
    if abs(nach) <= TOLERANZ_E6:
        return True, None
    am = f"am {_datum_de(tag)}"
    if abs(nach) >= abs(vor):
        return False, f"Nach dem Buchen passt der Bestand {am} schlechter zur Bank als vorher: bitte prüfen."
    rest = _zahl(st(round(abs(nach)))).replace(".", ",")
    if (nach > 0) != (vor > 0):
        return False, f"Nach dem Buchen hätte die App {am} {rest} Stück {'mehr' if nach < 0 else 'weniger'} als die Bank: bitte prüfen."
    if _rest_erklaert(c, pap, b, depot, pid, tag, bank, app, nach, frage):
        return True, None
    return False, (f"Nach dem Buchen fehlen {am} noch {rest} Stück zur Bank" if nach > 0 else
                   f"Nach dem Buchen hätte die App {am} noch {rest} Stück zu viel") + ", die keine andere offene Frage erklärt: bitte prüfen."


def _papiere(c):
    """Splits und Umtausch der gebuchten Buchungen (einmal je Leseabschnitt)."""
    from lotwise.kern.ableitung import je_gruppe
    return je_gruppe(c)[0]


def _wirkung(c, pap, b, depot, pid, tag):
    """Um wie viel (Millionstel, Stückelung am Stichtag) die Buchung den Bestand des Papiers `pid` im Depot am Stichtag ändert:
    0 ohne Wirkung darauf, None, wenn die Stückzahl fehlt oder nicht lesbar ist."""
    import datetime as dt
    from fractions import Fraction
    from lotwise.kern import buchen as kb
    from lotwise.kern.ableitung import ABGANG, ZUGANG, bestand
    art, datum = b.get("art"), b.get("datum")
    eigen = kb.papier_id(c, b["isin"]) if b.get("isin") else None
    if art not in ZUGANG + ABGANG + ("split",) or eigen is None or not datum or datum > tag or (b.get("depot") or depot) != depot \
            or pap.am(eigen, tag) != pid:
        return 0
    try:
        if art == "split":                 # wirkt auf den Bestand am Vortag, nicht auf spätere Käufe
            n = bestand(c, depot, eigen, (dt.date.fromisoformat(datum) - dt.timedelta(1)).isoformat()) * (Fraction(b["verh_z"], b["verh_n"]) - 1)
        else:
            n = Fraction(str(b["stueck"]).replace(",", ".")) * 10**6
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    n = n * pap.faktor(eigen, datum) / pap.faktor(pid, tag)       # gebuchte Splits und Umtausche bis zum Stichtag
    return -n if art in ABGANG else n


def _rest_erklaert(c, pap, b, depot, pid, tag, bank, app, rest, frage) -> bool:
    """Ergeben ALLE anderen offenen Vorschläge zu diesem Papier und Depot zusammen genau den Rest? Eine Frage, die selbst
    verschiedene Wirkungen zur Wahl stellt oder deren Stückzahl fehlt, erklärt nichts. Bestandsfragen des Abgleichs zählen nicht:
    sie beschreiben dieselbe Abweichung."""
    from fractions import Fraction
    from lotwise.abgleich.bank import TOLERANZ_E6
    from lotwise.einlesen import formular
    summe, faktor, splits, mengen = 0, Fraction(1), b["art"] == "split", b["art"] != "split"
    for q in [dict(r) for r in c.execute("""SELECT * FROM pruefpunkt WHERE status = 'offen' AND id IS NOT ?
                AND (art = 'kapitalmassnahme' AND unterart IN ('konto', 'split')
                     OR art IN ('eingang_ohne_beleg', 'beleg_fehlt') AND instr(schluessel, ':dok:') > 0) ORDER BY id""", (frage,))]:
        moeglich = lesestand.merken(c, ("vorschlaege_ohne_bank", q["id"]), lambda: _fuer(c, q, formular.depot_der_frage(c, q), bank=False))
        wirkungen = {}
        for v in moeglich:
            x = v.get("bucht") or (v.get("werte") or {}).get("buchung")
            wirkungen[_wirkung(c, pap, x, depot, pid, tag) if x else 0] = x
        if set(wirkungen) <= {0}:
            continue
        if len(wirkungen) != 1 or None in wirkungen:
            return False
        (n, x), = wirkungen.items()
        summe += n
        if x["art"] == "split":
            splits, faktor = True, faktor * Fraction(x["verh_z"], x["verh_n"])
        else:
            mengen = True
    if splits and mengen:
        return False                       # die Reihenfolge entscheidet mit: nicht sicher zu rechnen
    if splits:
        return abs(app * faktor * Fraction(b["verh_z"], b["verh_n"]) - bank) <= TOLERANZ_E6
    return summe != 0 and abs(rest - summe) <= TOLERANZ_E6


def _fuer(c, p, depot, bank=True) -> list[dict]:
    """bank=False: ohne Blick auf den Bestandsbericht (für die Erklärung eines Rests, sonst fragten sich zwei Fragen gegenseitig)."""
    p = dict(p)
    try:
        if p["art"] == "kapitalmassnahme" and p["unterart"] == "konto":
            return _kapitalmassnahme(c, p, depot, bank)
        if p["art"] == "unbekanntes_layout" and p["unterart"] in ("anrecht", "anrecht_dividende"):
            return _anrecht(c, p, depot)
        if p["art"] == "unbekanntes_layout" and p["unterart"] == "luecke":
            return _luecke(c, p, depot)
        if p["art"] == "kapitalmassnahme" and p["unterart"] == "split":
            return _split(c, p, depot)
        if p["art"] == "kapitalmassnahme" and p["unterart"] == "tag_pruefen":
            return _tag_pruefen(c, p)
        if p["art"] == "unbekanntes_papier":
            return _papier_recht(c, p)
        if p["art"] == "kurs_unplausibel" and p["unterart"] == "quelle_pruefen":
            return _quelle_pruefen(c, p)
        if p["art"] in ("bestand_abweichung", "eingang_ohne_beleg") and ":dok:" not in p["schluessel"] \
                and not p["schluessel"].startswith(("bestand_abweichung:ueberverkauf", "eingang_ohne_beleg:ohne_papier")):
            return _bestand(c, p, depot)
        if p["art"] in ("eingang_ohne_beleg", "beleg_fehlt") and ":dok:" in p["schluessel"]:
            return _kontozeile(c, p, depot)
    except Fehler:
        return []
    return []

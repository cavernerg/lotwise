"""Protokoll der Änderungen über den KI-Zugang (Tabellen ki_vorgang, ki_ziel): welcher Schlüssel mit welchem Werkzeug wann was
angelegt oder geändert hat. Ohne Beträge und Texte; die stehen in den Buchungen, Korrekturen und Fragen selbst.

`haken` hängt sich an den Schreibweg (db.Verbindung.beim_schreiben) und vergleicht vorher und nachher: so entsteht der Eintrag in
derselben Transaktion wie die Änderung, und kein Werkzeug kann ihn vergessen. Ein Aufruf mit mehreren Schreibvorgängen (Sammelweg)
ergibt eine Zeile."""
import json

from lotwise.kern.ableitung import ZUGANG

JE_SEITE = 50
ZIELE = {"buchung": "buchungen", "papier": "papiere", "frage": "fragen", "dokument": "belege", "stapel": "importe", "kontobuchung": "kontobuchungen"}
TABELLEN = {"buchung": "buchung", "papier": "papier", "dokument": "dokument", "stapel": "stapel", "frage": "pruefpunkt", "kontobuchung": "kontobuchung"}


class Vermerk:
    """Zu einem Aufruf: wer mit welchem Werkzeug. `auch(art, id)` nennt ein Ziel, das der Vergleich nicht sieht (Handkurs, neu
    gelesener Beleg)."""
    def __init__(self, zugang_id, name, werkzeug):
        self.zugang, self.name, self.werkzeug = zugang_id, name, werkzeug
        self.vorgang, self.weitere = None, set()

    def auch(self, art, id_):
        self.weitere.add((art, id_))

    def vergessen(self):
        """Nach einem verworfenen Lauf: seinen Eintrag gibt es nicht."""
        self.vorgang, self.weitere = None, set()

    def haken(self, vorher_haken=None):
        def beim_schreiben(c):
            danach = vorher_haken(c) if vorher_haken else None
            stand = _stand(c)

            def nachher(c):
                if danach:
                    danach(c)
                self._schreiben(c, stand)
            return nachher
        return beim_schreiben

    def _schreiben(self, c, stand):
        from lotwise import db
        neu, geaendert, mehr = _unterschied(c, stand)
        geaendert |= self.weitere - neu
        alt = c.execute("SELECT umfang FROM ki_vorgang WHERE id = ? AND zugang = ?", (self.vorgang, self.zugang)).fetchone()
        if alt is None and not (neu or geaendert or any(mehr.values())):
            return                                          # nichts geändert (jede Frage abgelehnt): kein Eintrag im Verlauf
        if alt is None:
            self.vorgang = c.execute("INSERT INTO ki_vorgang(zugang, name, werkzeug, datenstand, umfang) VALUES (?,?,?,0,'{}')",
                                     (self.zugang, self.name, self.werkzeug)).lastrowid
        for ziele, ist_neu in ((neu, 1), (geaendert, 0)):
            c.executemany("INSERT INTO ki_ziel VALUES (?,?,?,?) ON CONFLICT DO NOTHING", [(self.vorgang, a, i, ist_neu) for a, i in sorted(ziele)])
        umfang = json.loads(alt[0]) if alt else {}
        for k, n in mehr.items():
            umfang[k] = umfang.get(k, 0) + n
        for art, ist_neu, n in c.execute("SELECT art, neu, count(*) FROM ki_ziel WHERE vorgang_id = ? AND art <> 'korrektur' GROUP BY art, neu", (self.vorgang,)):
            umfang[f"{ZIELE[art]}_{'neu' if ist_neu else 'erledigt' if art == 'frage' else 'geaendert'}"] = n
        c.execute("UPDATE ki_vorgang SET datenstand = ?, umfang = ? WHERE id = ?",
                  (db.datenstand(c), json.dumps({k: n for k, n in sorted(umfang.items()) if n}), self.vorgang))


def _stand(c):
    hoechste = {art: c.execute(f"SELECT coalesce(max(id), 0) FROM {t}").fetchone()[0] for art, t in TABELLEN.items()}
    return {"hoechste": hoechste, "korrektur": c.execute("SELECT coalesce(max(id), 0) FROM korrektur").fetchone()[0],
            "kontoverlauf": c.execute("SELECT coalesce(max(id), 0) FROM kontobuchung_verlauf").fetchone()[0],
            "offen": {i for (i,) in c.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'")},
            "stapel": {i for (i,) in c.execute("SELECT id FROM stapel WHERE zurueckgenommen IS NULL")},
            "buchungen": c.execute("SELECT count(*) FROM buchung").fetchone()[0]}


def _unterschied(c, stand):
    from lotwise.einlesen import pruefliste
    neu = {(art, i) for art, t in TABELLEN.items() if art != "frage"
           for (i,) in c.execute(f"SELECT id FROM {t} WHERE id > ?", (stand["hoechste"][art],))}
    geaendert, korrekturen = set(), 0
    for i, b, p in c.execute("SELECT id, buchung_id, papier_id FROM korrektur WHERE id > ?", (stand["korrektur"],)).fetchall():
        korrekturen += 1
        neu.add(("korrektur", i))
        geaendert.add(("buchung", b) if b else ("papier", p))
    # was ein Kontoauszug von selbst bestätigt, hat niemand geändert
    geaendert |= {("kontobuchung", i) for (i,) in c.execute("""SELECT kontobuchung_id FROM kontobuchung_verlauf WHERE id > ? AND ereignis IN
                                                               ('geaendert', 'ausser_kraft', 'antwort', 'zurueckgenommen')""", (stand["kontoverlauf"],))}
    offen = {i for (i,) in c.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'")}
    geaendert |= {("frage", i) for i in stand["offen"] - offen if c.execute("SELECT 1 FROM pruefpunkt WHERE id = ?", (i,)).fetchone()}
    geaendert |= {("stapel", i) for i in stand["stapel"]
                  if c.execute("SELECT 1 FROM stapel WHERE id = ? AND zurueckgenommen IS NOT NULL", (i,)).fetchone()}
    dazu = sum(1 for a, _ in neu if a == "buchung")
    entfernt = stand["buchungen"] + dazu - c.execute("SELECT count(*) FROM buchung").fetchone()[0]
    dazu_offen, selbst = offen - stand["offen"], pruefliste.wartende_ids(c)
    return neu, geaendert - neu, {"korrekturen": korrekturen, "fragen_offen": len(dazu_offen - selbst), "fragen_wartend": len(dazu_offen & selbst), "buchungen_entfernt": max(0, entfernt)}


def zu(c, art, ziel_id, neu=False) -> dict | None:
    """Letzte Änderung über den KI-Zugang an diesem Ziel (neu: der Vorgang, der es angelegt hat): {zugang, werkzeug, zeit, neu} oder None."""
    r = c.execute("""SELECT v.name, v.werkzeug, v.erstellt, z.neu FROM ki_ziel z JOIN ki_vorgang v ON v.id = z.vorgang_id
                     WHERE z.art = ? AND z.ziel_id = ? AND z.neu >= ? ORDER BY v.id DESC LIMIT 1""", (art, ziel_id, int(neu))).fetchone()
    return r and {"zugang": r[0], "werkzeug": r[1], "zeit": r[2] + "Z", "neu": bool(r[3])}


VERWEIS = {"buchung": "SELECT p.isin, b.art, b.aktiv, b.datum, p.name FROM buchung b LEFT JOIN papier p ON p.id = b.papier_id WHERE b.id = ?",
           "papier": "SELECT isin FROM papier WHERE id = ?", "frage": "SELECT status FROM pruefpunkt WHERE id = ?",
           "dokument": "SELECT dateiname FROM dokument WHERE id = ?"}


def _verweis(c, art, i) -> dict:
    """Was die Oberfläche braucht, um auf das Ziel zu verweisen; `weg`, wenn es das Ziel nicht mehr gibt."""
    r = c.execute(VERWEIS.get(art) or f"SELECT 1 FROM {TABELLEN[art]} WHERE id = ?", (i,)).fetchone()
    if r is None:
        return {"weg": True}
    if art == "buchung":
        return {"isin": r[0], "kauf": r[1] in ZUGANG and bool(r[2]), "was": r[1], "datum": r[3], "name": r[4]}
    return {"isin": r[0]} if art == "papier" else {"offen": r[0] == "offen"} if art == "frage" else {"dateiname": r[0]} if art == "dokument" else {}


def liste(c, ab=0) -> dict:
    gesamt = c.execute("SELECT count(*) FROM ki_vorgang").fetchone()[0]
    aus = []
    for r in c.execute("SELECT * FROM ki_vorgang ORDER BY id DESC LIMIT ? OFFSET ?", (JE_SEITE, ab)).fetchall():
        ziele = [{"art": a, "id": i, **_verweis(c, a, i)} for a, i in
                 c.execute("SELECT art, ziel_id FROM ki_ziel WHERE vorgang_id = ? AND art <> 'korrektur' ORDER BY art, ziel_id LIMIT 5", (r["id"],)).fetchall()]
        aus.append({"id": r["id"], "zeit": r["erstellt"] + "Z", "zugang": r["name"], "zugang_id": r["zugang"], "werkzeug": r["werkzeug"],
                    "umfang": json.loads(r["umfang"]), "ziele": ziele})
    return {"vorgaenge": aus, "gesamt": gesamt, "ab": ab, "weiter": ab + len(aus) if ab + len(aus) < gesamt else None}

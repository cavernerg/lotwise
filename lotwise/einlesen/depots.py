"""Welche gedruckte Depotnummer und welches Verrechnungskonto zu welchem Depot gehört.

Nichts wird angenommen: Eine Nummer, die keinem Depot zugeordnet ist, wird einmal gefragt (eigenes Depot anlegen, zu einem
vorhandenen Depot gehörig oder ignorieren); die Antwort gilt danach immer. Auch der allererste Beleg wird bestätigt, die App
schlägt nur vor. Schlüssel ist die volle Nummer, nur Ziffern (zwei Depots mit gleicher Endung bleiben getrennt). Zugeordnete
Depotnummern stehen in `depot.bank_nummern`, ignorierte in der Einstellung `depot_ignoriert`, Verrechnungskonten in
`verrechnungskonten` ({konto: depot oder null = ignorieren}). Angezeigt wird nur die Endung („…34“), nie die volle Nummer;
in Prüfpunkten steht die volle Nummer nur im (nicht ausgegebenen) Schlüssel."""
import json
import re

from lotwise import db
from lotwise.einlesen import pruefliste
from lotwise.kern.buchen import DEPOTNAME_MAX as NAME_MAX, Regelverstoss

IGNORIERT = "ignoriert"


def nummer(roh):
    """Volle Nummer nur aus Ziffern; None, wenn keine volle Nummer gedruckt ist (nur eine Endung)."""
    n = re.sub(r"\D", "", roh or "")
    return n if len(n) > 2 else None


def konto_kennung(c, konto):
    """Kontonummer in Schlüsseln: gesalzener Hash (Salz je Datenbank), nie die Nummer selbst."""
    import hashlib
    import secrets
    salz = db.einstellung(c, "schluessel_salz")
    if salz is None and not c.in_transaction:
        return "k-ohne-salz"          # nur lesend und noch nie ein Auszug: es gibt ohnehin keinen Schlüssel dazu
    if salz is None:
        salz = secrets.token_hex(16)
        _setze_einstellung(c, "schluessel_salz", salz)
    return "k" + hashlib.sha256(f"{salz}|{nummer(konto) or ''}".encode()).hexdigest()[:16]


OHNE_NUMMER = "9" * 30         # So beginnt die Nummer, die Lotwise einem Bankkonto ohne Kontonummer gibt (40 Stellen, so lang ist keine echte)


def ohne_nummer(nummer_) -> bool:
    return len(nummer_ or "") == 40 and nummer_.startswith(OHNE_NUMMER)


def anzahl_ohne_nummer(c) -> int:
    return c.execute("SELECT count(*) FROM bankkonto WHERE length(nummer) = 40 AND nummer LIKE ?", (OHNE_NUMMER + "%",)).fetchone()[0]


def neue_nummer(c) -> str:
    """Freie Nummer für ein Bankkonto, das der Nutzer nur mit Namen anlegt; sie wird nie angezeigt."""
    letzte = c.execute("SELECT max(nummer) FROM bankkonto WHERE length(nummer) = 40 AND nummer LIKE ?", (OHNE_NUMMER + "%",)).fetchone()[0]
    return f"{OHNE_NUMMER}{int(letzte[30:]) + 1 if letzte else 1:010d}"


def anzeige(nummer_, name) -> str:
    """Eine Kontonummer gekürzt; ein Bankkonto ohne Nummer mit seinem Namen."""
    return name if name and ohne_nummer(nummer_) else maskiert(nummer_)


def kontoname(con, nummer_) -> str:
    r = con.execute("SELECT name FROM bankkonto WHERE nummer = ?", (nummer_,)).fetchone() if ohne_nummer(nummer_) else None
    return anzeige(nummer_, r and r[0])


def maskiert(roh):
    if ohne_nummer(roh):
        return "ohne Nummer"
    return "…" + re.sub(r"\D", "", roh or "")[-2:]


IM_TEXT = re.compile(r"(?<![\dA-Za-z])(?:\d{3}[ /]?)?\d{7} ?(\d\d)(?![\dA-Za-z])")   # Depot-/Kontonummer im Text, nie Teil einer ISIN
NUMMER_FELDER = ("depot_nummer", "konto", "buchungskonto")


def ohne_nummern(x):
    """Für jede Ausgabe nach außen: Depot- und Kontonummern nur verkürzt („…34“), auch in Texten."""
    if isinstance(x, dict):
        return {k: maskiert(v) if k in NUMMER_FELDER and isinstance(v, str) else ohne_nummern(v) for k, v in x.items()}
    if isinstance(x, list):
        return [ohne_nummern(v) for v in x]
    return IM_TEXT.sub(r"…\1", x) if isinstance(x, str) else x


def _ignoriert(c):
    return db.einstellung(c, "depot_ignoriert", [])


def depot_zu(c, kennung):
    """Depot-ID, IGNORIERT oder None (unbekannt)."""
    kennung = nummer(kennung)
    if kennung is None:
        return None
    for did, nummern in c.execute("SELECT id, bank_nummern FROM depot ORDER BY id"):
        if kennung in json.loads(nummern):
            return did
    return IGNORIERT if kennung in _ignoriert(c) else None


def konto_zu(c, konto):
    konten, konto = db.einstellung(c, "verrechnungskonten", {}), nummer(konto)
    if konto not in konten:
        return None
    return konten[konto] or IGNORIERT


def _setze_einstellung(c, schluessel, wert):
    c.execute("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?) ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert",
              (schluessel, json.dumps(wert)))


def _vorschlag(c):
    depots = c.execute("SELECT id, bank_nummern FROM depot").fetchall()
    if not depots:
        return {"antwort": "depot_neu", "name": "Eigenes Depot"}
    leer = [d for d, n in depots if json.loads(n) == []]
    return {"antwort": "depot_zu", "depot": leer[0]} if len(depots) == 1 and leer else None


def frage_depot(c, kennung, dokument_id) -> int:
    v = _vorschlag(c)
    return pruefliste.anlegen(
        c, "unbekanntes_layout", f"neues_depot:{nummer(kennung)}",
        f"Neues Depot {maskiert(kennung)}: eigenes Depot anlegen, zu vorhandenem Depot gehörig (Nachfolger) oder ignorieren?",
        unterart="neues_depot", dokument_id=dokument_id, daten={"nummer": maskiert(kennung), "vorschlag": v})


def frage_konto(c, konto, dokument_id, vorschlag=None) -> int:
    return pruefliste.anlegen(
        c, "unbekanntes_layout", f"neues_konto:{nummer(konto)}",
        f"Neues Verrechnungskonto {maskiert(konto)}: zu welchem Depot gehört es, oder ignorieren?",
        unterart="neues_konto", dokument_id=dokument_id,
        daten={"konto": maskiert(konto), "vorschlag": {"antwort": "depot_zu", "depot": vorschlag} if vorschlag else None})


def _neues_depot(c, name):
    ids = {r[0] for r in c.execute("SELECT id FROM depot")}
    did = "eigen" if "eigen" not in ids else next(f"depot{n}" for n in range(2, 10**6) if f"depot{n}" not in ids)
    c.execute("INSERT INTO depot(id, name) VALUES (?, ?)", (did, (name or "").strip() or "Depot"))
    return did


def _ziel(c, antwort, werte):
    if antwort == "ignorieren":
        return None
    if antwort == "depot_neu":
        name = (werte or {}).get("name")
        if name is not None and not isinstance(name, str):
            raise Regelverstoss("Name als Text.", {"name": "Text"})
        if len(name or "") > NAME_MAX:
            raise Regelverstoss("Name zu lang.", {"name": f"höchstens {NAME_MAX} Zeichen"})
        return _neues_depot(c, name)
    did = (werte or {}).get("depot")
    if not isinstance(did, str):
        raise Regelverstoss("Depot als Text.", {"depot": "Text"})
    if not c.execute("SELECT 1 FROM depot WHERE id = ?", (did,)).fetchone():
        raise Regelverstoss("Depot unbekannt.", {"depot": "unbekannt"})
    return did


def _schon_entschieden(c, art, kennung):
    """Eine Nummer gehört höchstens einem Depot: schon zugeordnet oder ignoriert -> 409."""
    from lotwise.kern.buchen import Konflikt, genannt
    if art == "depot":
        da = depot_zu(c, kennung)
    else:
        konten = db.einstellung(c, "verrechnungskonten", {})
        da = (konten[kennung] or IGNORIERT) if kennung in konten else None
    if da is not None:
        raise Konflikt("Diese Nummer ist schon " + ("ignoriert." if da == IGNORIERT else f"dem Depot {genannt(da)} zugeordnet.")
                       + " Ändern über Einstellungen › Depots.", grund="schon_zugeordnet", depot=da)


def depot_zuordnen(c, kennung, antwort, werte=None):
    """antwort depot_neu {name?} | depot_zu {depot} | ignorieren; gibt die Depot-ID oder None."""
    _schon_entschieden(c, "depot", nummer(kennung))
    did, kennung = _ziel(c, antwort, werte), nummer(kennung)
    if did is None:
        _setze_einstellung(c, "depot_ignoriert", sorted(set(_ignoriert(c)) | {kennung}))
    else:
        nummern = json.loads(c.execute("SELECT bank_nummern FROM depot WHERE id = ?", (did,)).fetchone()[0])
        c.execute("UPDATE depot SET bank_nummern = ? WHERE id = ?", (json.dumps(sorted(set(nummern) | {kennung})), did))
    return did


def konto_zuordnen(con, konto, depot_id):
    """Für Tests und die Antwort auf neues_konto: depot_id None = ignorieren."""
    def fn(c):
        konten = db.einstellung(c, "verrechnungskonten", {})
        konten[nummer(konto)] = depot_id
        _setze_einstellung(c, "verrechnungskonten", konten)
    return db.schreibe(con, fn)


def konto_antwort(c, konto, antwort, werte=None):
    _schon_entschieden(c, "konto", nummer(konto))
    did = _ziel(c, antwort, werte)
    konto_zuordnen(c, konto, did)
    return did


def _kennung(art, nummer_):
    import hashlib
    return f"{art}:{hashlib.sha256(nummer_.encode()).hexdigest()[:12]}"


def zuordnungen(con) -> list[dict]:
    """Alle Zuordnungen für die Einstellungen; die ID ist ein Hash. Die volle Nummer steht nur in `nummer_voll`: diese Liste
    und die offenen Depot- und Kontofragen gehen an den angemeldeten Inhaber des Kontos, der sich an seinen Nummern orientiert.
    Logs, Fehlertexte, Export-Dateinamen und alle anderen Antworten bleiben gekürzt."""
    aus = []
    for did, nummern in con.execute("SELECT id, bank_nummern FROM depot ORDER BY id"):
        aus += [{"id": _kennung("depot", n), "art": "depot", "nummer": maskiert(n), "nummer_voll": n, "ziel": did} for n in json.loads(nummern)]
    aus += [{"id": _kennung("depot", n), "art": "depot", "nummer": maskiert(n), "nummer_voll": n, "ziel": None} for n in _ignoriert(con)]
    aus += [{"id": _kennung("konto", n), "art": "konto", "nummer": kontoname(con, n), "nummer_voll": kontoname(con, n) if ohne_nummer(n) else n, "ziel": d}
            for n, d in db.einstellung(con, "verrechnungskonten", {}).items()]
    aus += [{"id": _kennung("papier", s.split(":", 1)[1]), "art": "papier", "nummer": s.split(":", 1)[1], "ziel": None}
            for (s,) in con.execute("SELECT schluessel FROM pruefpunkt WHERE art = 'unbekanntes_papier' AND status = 'verworfen' "
                                    "AND schluessel LIKE 'unbekanntes_papier:%' AND schluessel NOT LIKE '%#%'")]
    return aus


def zuordnung_kennung(con, nummer_) -> str | None:
    """Die ID, unter der die Zuordnung dieses Bankkontos zu ändern ist; None, solange es keine gibt."""
    return _kennung("konto", nummer_) if nummer_ in db.einstellung(con, "verrechnungskonten", {}) else None


def _nummern(e):
    teile = [e]
    aus = set()
    for x in teile:
        aus |= {nummer(x.get("depot_nummer"))} | {nummer(u.get("depot_nummer")) for u in x.get("konto_umsaetze") or []}
        aus |= {nummer(p.get("depot_nummer")) for p in x.get("bestand") or []} | {nummer((x.get("auszug") or {}).get("konto"))}
    return aus - {None}


def ignorieren_zuruecknehmen(con, kennung) -> list[int]:
    """„Ignorieren“ zurücknehmen: die Nummer ist wieder unbekannt, betroffene Belege werden neu entschieden (die Frage
    kommt wieder). Nur für ignorierte Nummern; eine Zuordnung zu einem Depot bleibt. Gibt die neu entschiedenen Dokumente."""
    from lotwise.einlesen import annahme, konto
    from lotwise.kern.buchen import Konflikt, NichtGefunden

    def fn(c):
        konten = db.einstellung(c, "verrechnungskonten", {})
        treffer = [("depot", n) for n in _ignoriert(c) if _kennung("depot", n) == kennung] + \
                  [("konto", n) for n, d in konten.items() if _kennung("konto", n) == kennung and d is None] + \
                  [("papier", z["nummer"]) for z in zuordnungen(c) if z["art"] == "papier" and z["id"] == kennung]
        if not treffer:
            if any(z["id"] == kennung for z in zuordnungen(c)):
                raise Konflikt("Nur ignorierte Nummern lassen sich hier zurücknehmen.", grund="zugeordnet")
            raise NichtGefunden("Zuordnung nicht gefunden")
        art, n = treffer[0]
        if art == "depot":
            _setze_einstellung(c, "depot_ignoriert", [x for x in _ignoriert(c) if x != n])
        elif art == "konto":
            del konten[n]
            _setze_einstellung(c, "verrechnungskonten", konten)
        alt = f"unbekanntes_papier:{n}" if art == "papier" else f"neues_{art}:{n}"
        c.execute("UPDATE pruefpunkt SET schluessel = schluessel || '#zurueckgenommen:' || id WHERE schluessel = ?", (alt,))
        doks = []
        for dok, daten in c.execute("""SELECT d.id, x.daten FROM dokument d JOIN extrakt x ON x.dokument_id = d.id
                                       AND x.id = (SELECT max(id) FROM extrakt WHERE dokument_id = d.id)
                                       WHERE d.fassung_von IS NULL""").fetchall():
            x = json.loads(daten)
            if n in _nummern(x) or (art == "papier" and n in {k for v in x.get("vorgaenge") or [] for k in (v.get("isin"), v.get("wkn"))}):
                c.execute("UPDATE dokument SET zustand = 'pruefung', grund = NULL WHERE id = ? AND zustand = 'ignoriert'", (dok,))
                annahme.versuchen(c, dok)
                doks.append(dok)
        return doks

    def zusammen(c):
        with konto.nachschlagen(c):
            return fn(c)
    return db.schreibe(con, zusammen)

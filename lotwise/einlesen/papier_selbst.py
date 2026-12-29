"""Papiere, die Lotwise beim Einlesen selbst anlegt, und der Rückweg: durchsehen, zusammenführen, wieder trennen.

anlegen() legt ein unbekanntes Papier an, wenn ein Beleg ISIN und Namen nennt und kein Verdacht besteht, dass es kein eigenes
oder schon ein anderes vorhandenes Papier ist (verdacht()); sonst bleibt es bei der Frage `unbekanntes_papier`. Netz braucht
das nicht: Was die Kursquelle weiß, zieht der nächste Kurslauf nach (kurse/nachziehen.py).

Alles steht im Verlauf (Tabelle korrektur, Feld `kennung` am Papier), darum trägt es auch der Gesamtexport:
- GRUND, WIEDER, BESTAETIGT: Die letzte dieser Zeilen sagt, ob die Stammdaten noch ungeprüft sind.
- ZUSAMMEN: Hauptzeile am aufgegangenen Papier, alle weiteren Zeilen hängen an ihr (zu_korrektur) und gehen nur mit ihr zurück."""
import contextlib
import datetime as dt
import functools
import json
import re

from lotwise import db
from lotwise.einlesen import depots, papiervorschlag, pruefliste, von_selbst
from lotwise.kern import buchen
from lotwise.kern.ableitung import ABGANG, ZUGANG
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss
from lotwise.kern.regeln import TEXT_LAENGE
from lotwise.kurse import quellen, splits, stammdaten

GRUND, BESTAETIGT, WIEDER, ZUSAMMEN, GETRENNT = buchen.EIGENE_GRUENDE       # niemand kann sie als eigene Begründung angeben

TEXT = "Unbekanntes Papier: anlegen oder einem vorhandenen zuordnen?"
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
# Rechte und Zwischengattungen über stammdaten.BANKNAME_RECHT hinaus: nie ein eigenes Papier, im Zweifel eine Frage
KEIN_EIGENES = re.compile(r"\bANR\b|ANR\.|ANRECHT|BZR|BEZR|BEZUGSR|TEILRECHT|\bTEILR\b|SPITZE|ZWISCHENG|UMTAUSCH|\bUMT\b|UMGET|EINGEREICHT|\bJUNGE\b|"
                          r"WAHLDIV|STOCKDIV|STOCK DIV|SCRIP|DIVIDENDENRECHT|DIVIDENDENANSPR|GRATISAKT|\bRIGHTS?\b|NACHBESSERUNG|\bALTE? AKT|\(ALT\)", re.I)
ARTEN = ("kauf", "verkauf", "rueckgabe", "rueckzahlung", "dividende", "ausschuettung", "kupon", "thesaurierung", "vorabpauschale")
# Was den Firmennamen nicht unterscheidet: Rechtsform und angehängter Nennwert
RECHTSFORM = {"AG", "SE", "PLC", "INC", "CORP", "CORPORATION", "CO", "LTD", "LIMITED", "SA", "NV", "SPA", "AB", "ASA", "OYJ", "KGAA", "GMBH", "KG", "HOLDING",
              "HOLDINGS", "HLDG", "HLDGS", "GROUP", "GRP", "THE", "ON", "NEUE", "NEW", "&", "UND", "AND", "COMPANY"}
NENNWERT = re.compile(r"(?: (?:DL|EO|LS|SF|YN|DK|SK|NK|CD|AD|USD|EUR)(?: \d+)*)+$")


@functools.lru_cache(maxsize=20_000)
def _kerne(*namen) -> frozenset:
    aus = set()
    for n in papiervorschlag.namen(*namen):
        k = tuple(w for w in NENNWERT.sub("", n).split() if w not in RECHTSFORM)
        if sum(map(len, k)) >= 3:
            aus.add(k)
    return frozenset(aus)


def _papiere(c):
    return c.execute(f"SELECT id, isin, wkn, name, bankname FROM papier p WHERE ist_index = 0 AND NOT {buchen.AUFGEGANGEN}").fetchall()


class _Lage:
    """Einmal vorgerechnet für viele Fragen: vorhandene Papiere nach WKN und Namenskern, dazu die ISIN aus Schreiben über Umstellungen."""

    def __init__(self, c):
        self.papiere, self.wkn, self.aus_isin, self.kerne = [], set(), set(), set()
        for p in _papiere(c):
            self.dazu(p)
        self.umgestellt = {i for (isins,) in c.execute("""SELECT json_extract(x.daten, '$.schreiben.isin') FROM extrakt x JOIN dokument d ON d.id = x.dokument_id
            WHERE (d.belegart IS NULL OR d.belegart IN ('schreiben', 'kapitalmassnahme')) AND json_extract(x.daten, '$.schreiben.massnahme')
            AND json_type(x.daten, '$.schreiben.isin') = 'array'""") if len(s := set(json.loads(isins))) > 1 for i in s}

    def dazu(self, p):
        self.papiere.append(p)
        self.kerne |= _kerne(p["name"], p["bankname"])
        if p["wkn"]:
            self.wkn.add(p["wkn"])
        if len(p["isin"]) == 12 and p["isin"].startswith("DE"):
            self.aus_isin.add(p["isin"][5:11])

    def gleich(self, isin, wkn, kerne):
        if wkn and (wkn in self.wkn or wkn in self.aus_isin) or isin.startswith("DE") and isin[5:11] in self.wkn:
            return "gleiche_wkn"
        return "gleicher_name" if kerne & self.kerne else "umstellung" if isin in self.umgestellt else None


def _gleiche_stueckzahl(c, depot, tag, stueck) -> set:
    """Papiere, von denen am Tag genau so viele Stücke im Depot lagen (nach den Buchungen, ohne Splits)."""
    n = round(float(stueck) * 10**6)
    return {pid for pid, s in c.execute(f"""SELECT papier_id, sum(CASE WHEN art IN {ZUGANG} THEN stueck_e6 WHEN art IN {ABGANG} THEN -stueck_e6 ELSE 0 END)
        FROM buchung b WHERE aktiv = 1 AND storno_von IS NULL AND depot_id = ? AND datum <= ? AND papier_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1) GROUP BY papier_id""", (depot, tag)) if n > 0 and abs(s - n) <= 20_000}


def verdacht(c, isin, wkn, name, vorgang=None, lage=None) -> str | None:
    """Warum Lotwise dieses Papier nicht selbst anlegt, sonst None. vorgang: {"art", "depot", "tag", "stueck", "im_auszug"}: was der
    Beleg dazu nennt; im_auszug: alle Kennungen desselben Depotauszugs. lage: das Vorgerechnete, wenn viele Fragen zu prüfen sind."""
    if not ISIN.fullmatch(isin or ""):
        return "keine_isin"
    if not any(len(w) >= 3 for w in re.findall(r"[^\W\d_]+", name or "")) or name in (isin, wkn):
        return "kein_name"
    if isin.startswith("XF") or KEIN_EIGENES.search(name) or stammdaten.art_aus_bankname(name) == "recht":
        return "recht"
    v = vorgang or {}
    if v.get("art") and v["art"] not in ARTEN:
        return "besonderer_vorgang"
    lage, kerne = lage or _Lage(c), _kerne(name)
    if grund := lage.gleich(isin, wkn, kerne):
        return grund
    if v.get("depot") and v.get("tag") and v.get("stueck") and v.get("art") != "kauf":
        gleich = _gleiche_stueckzahl(c, v["depot"], v["tag"], v["stueck"])
        erstes = {k[0] for k in kerne if len(k[0]) >= 4}
        for p in lage.papiere:
            if p["id"] not in gleich:
                continue
            if v.get("im_auszug") is not None:           # Depotauszug: ein Papier fehlt, ein neues steht mit derselben Stückzahl da
                andere = {k for (k,) in c.execute("SELECT kennung FROM papier_kennung WHERE papier_id = ?", (p["id"],))} | {p["isin"], p["wkn"]}
                if not andere & v["im_auszug"]:
                    return "getauscht"
            elif erstes & {k[0] for k in _kerne(p["name"], p["bankname"])}:
                return "getauscht"
    return None


def _kein_netz(url):
    raise quellen.Abruffehler(None)


def _frage(c, isin):
    return c.execute("SELECT id, status, daten FROM pruefpunkt WHERE schluessel = ?", (f"unbekanntes_papier:{isin}",)).fetchone()


def _zurueckgenommen(frage) -> bool:
    """Der Nutzer hat zu diesem Papier schon entschieden, oder die Frage ist nach einer Rücknahme wieder offen: nie von selbst."""
    return bool(frage) and (frage["status"] != "offen" or "wieder_offen" in json.loads(frage["daten"] or "{}"))


def anlegen(c, daten, vorgang=None, waehrung=None, lage=None):
    """papier.id des neuen Papiers oder None (dann fragt der Aufrufer). daten: {"isin", "wkn", "bankname"} wie in der Frage."""
    isin, wkn, name = daten.get("isin"), daten.get("wkn"), daten.get("bankname")
    frage = _frage(c, isin)
    if _zurueckgenommen(frage) or verdacht(c, isin, wkn, name, vorgang, lage) or buchen.papier_id(c, isin, index=True) is not None:
        return None
    name = name[:TEXT_LAENGE["name"]].strip()               # so lang, wie er auch von Hand sein darf
    v = stammdaten.vorschlag(isin, _kein_netz, bankname=name, beleg_waehrung=waehrung)
    w = {"isin": isin, "wkn": wkn, "bankname": name, "name": name, "kursquelle": "bank",
         **{k: v[k] for k in ("art", "land", "branche", "anlageklasse", "waehrung")}}
    pid = c.execute(f"INSERT INTO papier({','.join(w)}) VALUES ({','.join('?' * len(w))})", list(w.values())).lastrowid
    if wkn:
        c.execute("INSERT OR IGNORE INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'wkn', ?)", (wkn, pid))
    c.execute("UPDATE bestand_bank SET papier_id = ? WHERE papier_id IS NULL AND kennung_roh IN (?, ?)", (pid, isin, wkn))
    buchen._korrektur(c, "kennung", None, {"kennung": isin, "typ": "isin"}, GRUND, papier_id=pid)
    # auch ohne vorherige Frage steht es wie alles, was von selbst geschah, bei den erledigten Fragen (von_selbst.py)
    nr = frage["id"] if frage else pruefliste.anlegen(c, "unbekanntes_papier", f"unbekanntes_papier:{isin}", TEXT,
                                                      daten={"isin": isin, "wkn": wkn, "bankname": name})
    c.execute("UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.selbst', json_object('papier', ?)) WHERE id = ?", (isin, nr))
    von_selbst.merken(c, nr)
    pruefliste.erledigen(c, nr)
    return pid


def aus_vorgang(c, daten, v, depot, lage=None):
    """Papier zum Vorgang einer Abrechnung oder eines Ertrags."""
    tag = v.get("ex_tag") or v.get("zahltag") or v.get("datum")
    return anlegen(c, daten, {"art": v.get("art"), "depot": depot, "tag": tag, "stueck": v.get("stueck")},
                   v.get("kurs_waehrung") or v.get("je_stueck_waehrung") or v.get("nominal_waehrung"), lage)


def aus_auszug(c, p, e, depot, lage=None):
    """Papier zu einer Zeile eines Depotauszugs."""
    kennungen = {k for x in e.get("bestand") or [] for k in (x.get("isin"), x.get("wkn")) if k}
    tag = p.get("stichtag") or next((s["stichtag"] for s in e.get("summen") or []), None)
    return anlegen(c, {"isin": p.get("isin"), "wkn": p.get("wkn"), "bankname": p.get("name")},
                   {"depot": depot, "tag": tag, "stueck": p.get("stueck"), "im_auszug": kennungen}, p.get("waehrung"), lage)


ABSCHNITT = 25                 # so viele Papiere je Transaktion; dazwischen können andere schreiben
_GEPRUEFT = {}                 # {Datei der Datenbank: Datenstand}, zu dem alle offenen Fragen geprüft sind; nach einem Neustart einmal neu


class _Nichts(Exception):
    """Kein Papier ließ sich anlegen: kein Schreibvorgang."""


def offene_loesen(con, sperre) -> bool:
    """Offene Fragen nach einem Papier, das Lotwise heute selbst anlegen würde: anlegen, die Frage löst sich von selbst. Nur mit dem
    Beleg, der darauf wartet, und nur, wenn sein Depot bekannt und nicht ignoriert ist. Gerechnet wird nur, wenn sich seit der letzten
    Prüfung etwas geändert hat, und ohne die Schreibsperre; sie gilt je Abschnitt. Gibt, ob ein Papier dazukam."""
    merken = not (con.in_transaction or getattr(con, "probe", False))       # was noch verworfen werden kann, gilt nicht als geprüft
    datei, stand = merken and con.execute("PRAGMA database_list").fetchone()[2], db.datenstand(con)
    etwas = False
    if datei and _GEPRUEFT.get(datei) == stand:
        return etwas
    if offen := _loesbar(con, _Lage(con)):
        belege = list(_belege_dazu(con, offen))
        for i in range(0, len(belege), ABSCHNITT):
            with sperre(), contextlib.suppress(_Nichts):
                db.schreibe(con, lambda c, teil=belege[i:i + ABSCHNITT]: _loesen(c, teil))
                etwas = True
    if datei:
        _GEPRUEFT[datei] = stand            # hat sich dabei etwas geändert, prüft der nächste Durchgang noch einmal
    return etwas


def _loesbar(c, lage) -> dict:
    """{ISIN: (Beleg, Angaben)} der offenen Fragen, gegen die nichts spricht."""
    aus = {}
    for r in c.execute("SELECT id, dokument_id, status, daten FROM pruefpunkt WHERE art = 'unbekanntes_papier' AND status = 'offen' ORDER BY id").fetchall():
        d = json.loads(r["daten"] or "{}")
        if d.get("isin") and not _zurueckgenommen(r) and not verdacht(c, d["isin"], d.get("wkn"), d.get("bankname"), lage=lage) \
                and buchen.papier_id(c, d["isin"], index=True) is None:
            aus[d["isin"]] = r["dokument_id"], d
    return aus


def _belege_dazu(c, offen):
    """(ISIN, Beleg) je Stelle, an der ein wartender Beleg eines dieser Papiere nennt."""
    from lotwise.einlesen import buchen_aus_extrakt as bx
    doks = {d for d, _ in offen.values() if d} | {i for (i,) in c.execute("SELECT id FROM dokument WHERE zustand = 'pruefung' AND fassung_von IS NULL")}
    for dok in sorted(doks):
        e = bx.jungster_extrakt(c, dok)[1] or {}
        for isin in dict.fromkeys(x.get("isin") for x in (*(e.get("vorgaenge") or []), *(e.get("bestand") or []))):
            if isin in offen:
                yield isin, dok


def _loesen(c, belege):
    """Was außerhalb der Sperre gefunden wurde, gilt nur, wenn die Frage noch so dasteht: Hier entscheidet anlegen() mit dem Stand von jetzt."""
    from lotwise.einlesen import buchen_aus_extrakt as bx
    lage = _Lage(c)
    offen = _loesbar(c, lage)
    vorher = len(offen)
    for isin, dok in belege:
        e = bx.jungster_extrakt(c, dok)[1] or {}
        for v, nummer, auszug in [(v, e.get("depot_nummer"), False) for v in e.get("vorgaenge") or []] + [(p, p.get("depot_nummer"), True) for p in e.get("bestand") or []]:
            if v.get("isin") != isin or isin not in offen or (depot := depots.depot_zu(c, nummer)) in (None, depots.IGNORIERT):
                continue
            d = offen[isin][1]
            pid = aus_auszug(c, {**v, "name": v.get("name") or d.get("bankname")}, e, depot, lage) if auszug else aus_vorgang(c, d, v, depot, lage)
            if pid:
                lage.dazu(c.execute("SELECT id, isin, wkn, name, bankname FROM papier WHERE id = ?", (pid,)).fetchone())
                del offen[isin]
    if len(offen) == vorher:
        raise _Nichts


# --- Durchsehen ---

def ungeprueft(con) -> set:
    """Nummern der von selbst angelegten Papiere, deren Stammdaten noch niemand durchgesehen hat."""
    stand = dict(con.execute("""SELECT papier_id, grund FROM korrektur WHERE papier_id IS NOT NULL AND feld = 'kennung' AND grund IN (?, ?, ?)
                                ORDER BY id""", (GRUND, WIEDER, BESTAETIGT)).fetchall())
    return {p for p, g in stand.items() if g != BESTAETIGT} - {p for (p,) in con.execute(f"SELECT id FROM papier p WHERE {buchen.AUFGEGANGEN}")}


def bestaetigen(con, isins, bestaetigt=True) -> int:
    """Stammdaten als durchgesehen vermerken oder den Vermerk zurücknehmen; was schon so steht, bleibt. Gibt die Zahl der geänderten."""
    def fn(c):
        n, offen = 0, ungeprueft(c)
        selbst = {p for (p,) in c.execute("SELECT papier_id FROM korrektur WHERE papier_id IS NOT NULL AND feld = 'kennung' AND grund = ?", (GRUND,))}
        for isin in dict.fromkeys(isins):
            pid = buchen.papier_id(c, isin)
            if pid is None:
                raise NichtGefunden("Papier nicht gefunden")
            if pid in selbst and (pid in offen) == bestaetigt:
                k = {"kennung": c.execute("SELECT isin FROM papier WHERE id = ?", (pid,)).fetchone()[0], "typ": "isin"}
                buchen._korrektur(c, "kennung", k, k, BESTAETIGT if bestaetigt else WIEDER, papier_id=pid)
                n += 1
        return n
    return db.schreibe(con, fn)


# --- Zusammenführen und trennen ---

def verlauf_ok(w) -> bool:
    """Ist das ein Wert des Felds `kennung`, wie er im Verlauf steht? Für das Einspielen eines Gesamtexports; die Hauptzeilen von
    zusammenfuehren() und trennen() nennen dazu, was umzog."""
    ganz = lambda x: type(x) is int and abs(x) < 2**53                                                                 # noqa: E731
    text = lambda x: isinstance(x, str)                                                                   # noqa: E731
    reihen = lambda x, *form: isinstance(x, list) and all(isinstance(z, list) and len(z) == len(form) and all(f(y) for f, y in zip(form, z)) for z in x)   # noqa: E731
    texte = lambda x: isinstance(x, list) and all(map(text, x))                                           # noqa: E731
    hingenommen = lambda x: reihen(x, text, _tag_ok, ganz, ganz)                                          # noqa: E731
    dabei = lambda x: reihen(x, ganz, ganz, text)                                                         # noqa: E731
    dazu = {"ziel": ganz, "bis": ganz, "bis_zeile": ganz, "bis_frage": ganz, "zeilen": lambda x: dabei(x) or reihen(x, ganz, ganz), "fragen": texte, "geschlossen": texte,
            "hingenommen": hingenommen, "hingenommen_dort": hingenommen,
            "fehlt": lambda x: isinstance(x, dict) and all(k.isdecimal() and ganz(n) for k, n in x.items())}
    spaeter = {"zeilen_dort": dabei, "buchungen": lambda x: reihen(x, ganz, text)}        # fehlen im Verlauf aus älteren Fassungen
    if not isinstance(w, dict) or not all(text(w.get(k)) for k in ("kennung", "typ")):
        return False
    mehr = set(w) - {"kennung", "typ"}
    return mehr in (set(), {"hingenommen"}, set(dazu), {*dazu, *spaeter}) and all({**dazu, **spaeter}[k](w[k]) for k in mehr)


def _tag_ok(w) -> bool:
    try:
        return isinstance(w, str) and dt.date.fromisoformat(w).isoformat() == w
    except ValueError:
        return False


def verlauf_fehler(c) -> str | None:
    """Was am Verlauf der Zusammenführungen nicht zusammenpasst, sonst None. Für das Einspielen eines Gesamtexports, wenn alle Tabellen
    da sind: trennen() hängt zurück, was hier steht, und verlässt sich darauf."""
    zeilen = [dict(z) for z in c.execute("""SELECT id, papier_id, buchung_id, feld, wert_alt, wert_neu, grund, erstellt, nimmt_zurueck, zu_korrektur FROM korrektur k
        WHERE feld = 'kennung' OR zu_korrektur IN (SELECT id FROM korrektur WHERE feld = 'kennung')
        OR nimmt_zurueck IN (SELECT id FROM korrektur WHERE feld = 'kennung') ORDER BY id""")]
    isin = dict(c.execute("SELECT id, isin FROM papier WHERE ist_index = 0"))
    folgen, trennung, offen = {}, {}, {}
    for z in zeilen:
        z["alt"], z["neu"] = ("" if z[f] is None else json.loads(z[f]) for f in ("wert_alt", "wert_neu"))      # Lotwise schreibt „nichts“ als null, nie leer
        if z["zu_korrektur"] is not None:
            folgen.setdefault(z["zu_korrektur"], []).append(z)
        elif z["nimmt_zurueck"] is not None:
            trennung[z["nimmt_zurueck"]] = z
    for h in zeilen:
        merk, von = h["alt"] if isinstance(h["alt"], dict) else {}, h["papier_id"]
        if "ziel" not in merk:
            continue
        nr, ziel, t = f"Zeile {h['id']}", merk["ziel"], trennung.get(h["id"])
        if h["feld"] != "kennung" or h["zu_korrektur"] is not None or h["nimmt_zurueck"] is not None or h["neu"] is not None or not h["grund"].startswith(ZUSAMMEN):
            return f"{nr}: keine Zusammenführung"
        if von not in isin or ziel not in isin or ziel == von or (merk["kennung"], merk["typ"]) != (isin[von], "isin"):
            return f"{nr}: Die zusammengeführten Papiere stimmen nicht"
        if f := _folgen_fehler(c, folgen.get(h["id"], []), von, ziel, isin[von], merk, h["erstellt"]):
            return f"{nr}: {f}"
        if t is None:
            if von in offen:
                return f"{nr}: Dasselbe Papier ist zweimal zusammengeführt"
            offen[von] = ziel
        elif t["feld"] != "kennung" or t["papier_id"] != von or t["alt"] is not None or not isinstance(t["neu"], dict) \
                or (t["neu"].get("kennung"), t["neu"].get("typ")) != (isin[von], "isin") or "ziel" in t["neu"] \
                or any(z["feld"] == "kennung" and z["papier_id"] not in (von, ziel) or z["feld"] in PAPIERFELDER and (z["alt"], z["neu"]) != (ziel, von)
                       or z["feld"] not in ("kennung", *PAPIERFELDER) for z in folgen.get(t["id"], [])):
            return f"Zeile {t['id']}: Das Trennen passt nicht zum Zusammenführen"
    fertig = set()                                         # von hier aus endet jede Kette; so wird jedes Papier nur einmal besucht
    for p in offen:
        gang = set()
        while p is not None and p not in fertig:
            if p in gang:
                return "Papiere sind im Kreis zusammengeführt"
            gang.add(p)
            p = offen.get(p)
        fertig |= gang
    return None


PAPIERFELDER = ("papier_id", "gegen_papier_id")


def _folgen_fehler(c, folgen, von, ziel, isin, merk, erstellt) -> str | None:
    """Folgezeilen einer Zusammenführung: je Buchung `von` -> `ziel`, je Kennung eine Zeile, die sie dem einen nimmt, und eine, die sie dem
    anderen gibt; dazu höchstens ISIN und WKN des aufgegangenen Papiers."""
    genommen, gegeben, buchungen = [], [], []
    for z in folgen:
        if z["nimmt_zurueck"] is not None:
            return "Eine Folgezeile nimmt etwas zurück"
        if z["buchung_id"] is not None:
            if z["feld"] not in PAPIERFELDER or (z["alt"], z["neu"]) != (von, ziel):
                return "Eine Buchung gehört nicht zu den beiden Papieren"
            buchungen.append((z["buchung_id"], z["feld"]))
            continue
        weg = z["papier_id"] == von
        k, leer = (z["alt"], z["neu"]) if weg else (z["neu"], z["alt"])
        if z["feld"] != "kennung" or z["papier_id"] not in (von, ziel) or leer is not None or not isinstance(k, dict) or set(k) != {"kennung", "typ"}:
            return "Eine Kennung ist unvollständig oder gehört nicht zu den beiden Papieren"
        (genommen if weg else gegeben).append((k["typ"], k["kennung"]))
    wkn = {w for r in c.execute("""SELECT json_quote(wkn) FROM papier WHERE id = ?1 UNION SELECT wert_alt FROM korrektur WHERE papier_id = ?1 AND feld = 'wkn'
                                   UNION SELECT wert_neu FROM korrektur WHERE papier_id = ?1 AND feld = 'wkn'""", (von,)) for w in [json.loads(r[0] or "null")]}
    dazu = set(gegeben) - set(genommen)
    if len(set(buchungen)) != len(buchungen) or len(set(gegeben)) != len(gegeben) or len(set(genommen)) != len(genommen) or not set(genommen) <= set(gegeben) \
            or not all(k == isin if typ == "isin" else typ == "wkn" and k in wkn for typ, k in dazu):
        return "Die Kennungen oder Buchungen gehen nicht auf"
    # Mit einem zurückgenommenen Import verschwinden Buchungen samt Folgezeile; ältere Fassungen ließen sie in der Hauptzeile stehen. Ihre Nummer
    # kann heute eine Buchung tragen, die es beim Zusammenführen noch nicht gab.
    damals = lambda b: c.execute("SELECT 1 FROM buchung WHERE id = ? AND erstellt <= ?", (b, erstellt)).fetchone()        # noqa: E731
    umgezogen = set(buchungen)
    if "buchungen" in merk and sorted(z for z in map(tuple, merk["buchungen"]) if z in umgezogen or damals(z[0])) != sorted(buchungen):
        return "Es sind nicht die Buchungen, die umzogen"
    return None


def _umhaengen(c, felder, von, nach):
    """Buchungen von einem Papier zum anderen, felder: {(Buchung, Feld)}. Der Verweis eines Stornos ist dabei kurz gelöst, denn beide
    müssen immer am selben Papier hängen."""
    ids = sorted({b for b, _ in felder})
    stornos = c.execute(f"SELECT id, storno_von FROM buchung WHERE storno_von IS NOT NULL AND id IN ({','.join('?' * len(ids))})", ids).fetchall()
    c.executemany("UPDATE buchung SET storno_von = NULL WHERE id = ?", [(s,) for s, _ in stornos])
    c.executemany("""UPDATE buchung SET papier_id = CASE WHEN ?1 AND papier_id = ?3 THEN ?4 ELSE papier_id END,
                     gegen_papier_id = CASE WHEN ?2 AND gegen_papier_id = ?3 THEN ?4 ELSE gegen_papier_id END WHERE id = ?5""",
                  [((b, "papier_id") in felder, (b, "gegen_papier_id") in felder, von, nach, b) for b in ids])
    c.executemany("UPDATE buchung SET storno_von = ? WHERE id = ?", [(o, s) for s, o in stornos])


def _hingenommen(c, pid) -> list:
    """Abweichungen vom Depotauszug, die der Nutzer hingenommen hat: [[Depot, Stichtag, Stück der Bank, eigene Stück]]."""
    return [list(r) for r in c.execute("""SELECT depot_id, stichtag, coalesce(bank_e6, 0), coalesce(app_e6, 0) FROM abgleich
                                          WHERE papier_id = ? AND status = 'quittiert' ORDER BY 1, 2""", (pid,))]


def _hinnehmen(c, pid, zeilen):
    """Als hingenommen eintragen. Es gilt nur weiter, solange die Stückzahlen dieselben sind: Das prüft gleich danach der Abgleich."""
    c.executemany("""INSERT OR REPLACE INTO abgleich(depot_id, stichtag, papier_id, bank_e6, app_e6, status) SELECT id, ?, ?, ?, ?, 'quittiert'
                     FROM depot WHERE id = ?""", [(tag, pid, bank, app, depot) for depot, tag, bank, app in zeilen])
    for depot, tag, _, _ in zeilen:                        # danach zu fragen erübrigt sich; stimmen die Stückzahlen nicht mehr, fragt der Abgleich wieder
        for (f,) in c.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND schluessel IN (?, ?)",
                              [f"{art}:{depot}:{tag}:{pid}" for art in ("bestand_abweichung", "eingang_ohne_beleg")]).fetchall():
            pruefliste.erledigen(c, f)


def _gemeinsam_hingenommen(c, von, nach) -> list:
    """Was nach dem Zusammenführen hingenommen bleibt: Stichtage, an denen jede Abweichung der beiden hingenommen ist, mit der Summe."""
    from lotwise.abgleich.bank import TOLERANZ_E6
    return [list(r) for r in c.execute("""SELECT depot_id, stichtag, sum(coalesce(bank_e6, 0)) AS bank, sum(coalesce(app_e6, 0)) AS app FROM abgleich
        WHERE papier_id IN (?, ?) GROUP BY depot_id, stichtag
        HAVING max(status = 'quittiert') AND NOT max(status = 'abweichung') AND abs(bank - app) > ?""", (von, nach, TOLERANZ_E6))]


def _letzte_trennung(c, von, nach) -> list:
    """Was hingenommen war, als sich die beiden zuletzt trennten."""
    r = c.execute("""SELECT t.wert_neu FROM korrektur t JOIN korrektur h ON h.id = t.nimmt_zurueck WHERE t.papier_id = ? AND t.feld = 'kennung'
                     AND json_extract(h.wert_alt, '$.ziel') = ? ORDER BY t.id DESC LIMIT 1""", (von, nach)).fetchone()
    return json.loads(r[0]).get("hingenommen", []) if r else []


def zusammenfuehren(con, isin, mit, grund=None) -> dict:
    """`isin` ist dasselbe Papier wie `mit`: Alle Buchungen, Depotauszüge und Kennungen gehen zu `mit`, auch künftige Belege mit der
    alten ISIN. Nichts wird gelöscht; die Hauptzeile im Verlauf hält fest, was umzog, und trennen() stellt genau das wieder her.
    Gibt {"isin": ISIN des bleibenden Papiers, "buchungen": Zahl}."""
    def fn(c):
        if r := c.execute("SELECT id FROM papier WHERE isin = ?", (isin if isinstance(isin, str) else None,)).fetchone():
            buchen.nicht_zusammengefuehrt(c, r[0])         # sonst träfe es das Papier, in dem es aufgegangen ist
        von, nach = (buchen.papier_id(c, k) if isinstance(k, str) else None for k in (isin, mit))
        if von is None:
            raise NichtGefunden("Papier nicht gefunden")
        if nach is None or nach == von:
            raise Regelverstoss("Bitte ein anderes Papier wählen.", {"mit": "unbekannt" if nach is None else "dasselbe Papier"})
        if c.execute("SELECT 1 FROM buchung WHERE ? IN (papier_id, gegen_papier_id) AND ? IN (papier_id, gegen_papier_id)", (von, nach)).fetchone():
            raise Konflikt("Eine Buchung verbindet die beiden Papiere, etwa ein Umtausch. Nimm sie zuerst zurück.", grund="verbunden")
        if splits.doppelt_gebucht(c, von, nach):
            raise Konflikt("Derselbe Split ist bei beiden Papieren gebucht. Nimm ihn zuerst bei einem zurück.", grund="split_doppelt")
        a, b = (c.execute("SELECT isin, wkn FROM papier WHERE id = ?", (p,)).fetchone() for p in (von, nach))
        if c.execute("SELECT 1 FROM papier_kennung WHERE typ = 'isin' AND kennung = ? AND papier_id NOT IN (?, ?)", (a["isin"], von, nach)).fetchone():
            raise Konflikt("Die ISIN dieses Papiers steht als Kennung an einem dritten Papier. Berichtige das zuerst.", grund="kennung_vergeben")
        vorher = buchen.ueberverkauf(c)
        warum = f"{ZUSAMMEN}: {b['isin']}"
        zeilen = c.execute("SELECT id, papier_id, gegen_papier_id FROM buchung WHERE ? IN (papier_id, gegen_papier_id) ORDER BY id", (von,)).fetchall()
        felder = {(r["id"], f) for r in zeilen for f in ("papier_id", "gegen_papier_id") if r[f] == von}
        fragen = c.execute("""SELECT id, schluessel, buchung_id, unterart FROM pruefpunkt WHERE papier_id = ? AND (status = 'offen' OR unterart = 'split'
                              OR schluessel LIKE '%:dok:%')
                              ORDER BY id""", (von,)).fetchall()
        geht_mit = lambda f: f["unterart"] == "split" or ":dok:" in f["schluessel"]        # noqa: E731  nach der Zeile eines Belegs fragt niemand ein zweites Mal
        mit_buchung = [f for f in fragen if geht_mit(f) or f["buchung_id"] in {b for b, _ in felder}]
        ohne = [f for f in fragen if not geht_mit(f) and f["buchung_id"] is None]
        auszug = lambda p: [list(r) for r in c.execute("SELECT dokument_id, zeile, kennung_roh FROM bestand_bank WHERE papier_id = ? ORDER BY 1, 2", (p,))]     # noqa: E731
        merk = {"kennung": a["isin"], "typ": "isin", "ziel": nach, "buchungen": sorted(map(list, felder)), "bis": c.execute("SELECT coalesce(max(id), 0) FROM buchung").fetchone()[0],
                "bis_zeile": c.execute("SELECT coalesce(max(id), 0) FROM bestand_bank").fetchone()[0],
                "bis_frage": c.execute("SELECT coalesce(max(id), 0) FROM pruefpunkt").fetchone()[0],
                "zeilen": auszug(von), "zeilen_dort": auszug(nach),
                "fragen": [f["schluessel"] for f in mit_buchung], "geschlossen": [f["schluessel"] for f in ohne],
                "hingenommen": _hingenommen(c, von), "hingenommen_dort": _hingenommen(c, nach),
                "fehlt": {str(k): n for k, n in vorher.items()}}
        haupt = buchen._korrektur(c, "kennung", merk, None, warum, papier_id=von)
        dazu = lambda *x, **k: buchen._korrektur(c, *x, grund and f"{warum}. {grund}"[:500] or warum, zu_korrektur=haupt, **k)        # noqa: E731
        for typ, k in c.execute("SELECT typ, kennung FROM papier_kennung WHERE papier_id = ? ORDER BY typ, kennung", (von,)).fetchall():
            c.execute("UPDATE papier_kennung SET papier_id = ? WHERE typ = ? AND kennung = ?", (nach, typ, k))
            dazu("kennung", {"kennung": k, "typ": typ}, None, papier_id=von)
            dazu("kennung", None, {"kennung": k, "typ": typ}, papier_id=nach)
        for typ, k in (("isin", a["isin"]), ("wkn", a["wkn"])):
            if k and c.execute("INSERT OR IGNORE INTO papier_kennung(kennung, typ, papier_id) VALUES (?,?,?)", (k, typ, nach)).rowcount:
                dazu("kennung", None, {"kennung": k, "typ": typ}, papier_id=nach)
        _umhaengen(c, felder, von, nach)
        for b_id, feld in sorted(felder):
            dazu(feld, von, nach, buchung_id=b_id)
        c.execute("UPDATE bestand_bank SET papier_id = ? WHERE papier_id = ?", (nach, von))
        bleibt = {(z[0], z[1]): z for z in _letzte_trennung(c, von, nach) + _gemeinsam_hingenommen(c, von, nach)}
        c.execute("DELETE FROM abgleich WHERE papier_id = ?", (von,))
        _hinnehmen(c, nach, list(bleibt.values()))
        splits.fragen_zusammen(c, von, nach)
        # Offene Fragen zu den Buchungen gehen mit; die übrigen zum Papier ruhen, der Abgleich stellt sie am bleibenden neu, wenn es sie noch gibt
        c.executemany("UPDATE pruefpunkt SET papier_id = ? WHERE id = ?", [(nach, f["id"]) for f in mit_buchung])
        for f in ohne:
            pruefliste.erledigen(c, f["id"])
        buchen.kein_neuer_ueberverkauf(c, vorher, zuerst=True)
        return {"isin": b["isin"], "buchungen": len(zeilen)}
    return db.schreibe(con, fn)


def umgehaengt(c, seit) -> set:
    """{(Art, Kennung, Papier)}: was zusammenfuehren() und trennen() seit dieser Nummer im Verlauf an Kennungen bewegt haben. Erkannt am
    Aufbau des Verlaufs, nie am Grund: Eine Hauptzeile nimmt einem Papier seine ISIN oder macht genau das rückgängig, und nur, was an ihr
    hängt, zählt. Eine von Hand gesetzte Kennung ist eine einzelne Zeile ohne Hauptzeile."""
    return {(k["typ"], k["kennung"], z["papier_id"]) for z in c.execute("""SELECT z.papier_id, z.wert_alt, z.wert_neu FROM korrektur z JOIN korrektur h ON h.id = z.zu_korrektur
                LEFT JOIN korrektur v ON v.id = h.nimmt_zurueck
                WHERE z.id > ? AND h.id > ? AND z.feld = 'kennung' AND z.papier_id IS NOT NULL AND h.feld = 'kennung' AND h.papier_id IS NOT NULL
                AND CASE WHEN h.nimmt_zurueck IS NULL THEN h.wert_neu = 'null' ELSE v.feld = 'kennung' AND v.papier_id = h.papier_id AND v.wert_neu = 'null' END""", (seit, seit))
            for x in (z["wert_alt"], z["wert_neu"]) if (k := json.loads(x or "null"))}


def beteiligt(c, seit) -> set:
    """Papiere, die seit dieser Nummer im Verlauf zusammengeführt oder getrennt wurden, je beide Seiten."""
    return {p for r in c.execute("""SELECT h.papier_id, json_extract(h.wert_alt, '$.ziel') FROM korrektur z JOIN korrektur h ON h.id = coalesce(z.nimmt_zurueck, z.id)
                                    WHERE z.id > ? AND z.feld = 'kennung' AND z.papier_id IS NOT NULL AND z.zu_korrektur IS NULL
                                    AND json_type(h.wert_alt, '$.ziel') = 'integer'""", (seit,)) for p in r}


def _selbst_zugeordnet(c, bid, feld, seit) -> bool:
    """Hat der Nutzer das Papier dieser Buchung seit dem Zusammenführen selbst geändert und nicht wieder zurückgenommen?"""
    gilt = set()
    for i, nimmt in c.execute("""SELECT k.id, k.nimmt_zurueck FROM korrektur k LEFT JOIN korrektur h ON h.id = k.zu_korrektur
                                 WHERE k.buchung_id = ? AND k.feld = ? AND k.id > ? AND coalesce(h.feld, '') <> 'kennung' ORDER BY k.id""", (bid, feld, seit)):
        if nimmt in gilt:
            gilt.remove(nimmt)
        else:
            gilt.add(i)
    return bool(gilt)


def _laut_beleg(c, bid):
    """Papier, das der Beleg dieser Buchung heute nennt, wie beim Einlesen: erst nach der ISIN, dann nach der WKN. None ohne Beleg."""
    from lotwise.einlesen import buchen_aus_extrakt as bx
    r = c.execute("SELECT dokument_id, coalesce(position, 1) FROM beleg_bezug WHERE buchung_id = ? AND rolle IN ('haupt', 'teil') ORDER BY id LIMIT 1", (bid,)).fetchone()
    e = r and bx.jungster_extrakt(c, r[0])[1] or {}
    vorgaenge = e.get("vorgaenge") or []
    v = next((u for u in e.get("konto_umsaetze") or [] if u["position"] == r[1]), None) or (vorgaenge[r[1] - 1:][:1] or vorgaenge[:1] or [{}])[0] if e else {}
    return next((p for k in (v.get("isin"), v.get("wkn")) if k and (p := buchen.papier_id(c, k)) is not None), None)


def _darin(c, pid) -> list[int]:
    """Dieses Papier und alle, die in ihm aufgegangen sind, auch über mehrere Schritte."""
    aus = [pid]
    for p in aus:
        aus += [i for (i,) in c.execute(f"SELECT DISTINCT papier_id FROM korrektur k WHERE {buchen.OFFEN_ZUSAMMEN} AND json_extract(wert_alt, '$.ziel') = ?", (p,)) if i not in aus]
    return aus


def trennen(con, isin) -> dict:
    """zusammenfuehren() zurücknehmen: Was dabei umzog, geht genau so zurück. Was seither aus Belegen kam, geht zu dem Papier, das der
    Beleg nennt. Was der Nutzer seither selbst zugeordnet hat, bleibt dort."""
    def fn(c):
        r = c.execute("SELECT id, isin, name FROM papier WHERE isin = ?", (isin,)).fetchone()
        merk = r and buchen.zusammengefuehrt(c, r["id"])
        if not merk:
            raise NichtGefunden("Dieses Papier ist mit keinem anderen zusammengeführt.")
        von, haupt, ziel = r["id"], merk["id"], merk["ziel"]
        if weiter := buchen.zusammengefuehrt(c, ziel):
            b, d = (c.execute("SELECT name FROM papier WHERE id = ?", (p,)).fetchone()[0] for p in (ziel, weiter["ziel"]))
            raise Konflikt(f"{buchen.zitat(b)} ist inzwischen selbst mit {buchen.zitat(d)} zusammengeführt. Trenn zuerst diese beiden.", grund="weiter_zusammengefuehrt")
        jetzt = c.execute("SELECT papier_id FROM papier_kennung WHERE typ = 'isin' AND kennung = ?", (isin,)).fetchone()
        if not jetzt or jetzt[0] != ziel:
            raise Konflikt("Die ISIN dieses Papiers steht inzwischen an einem dritten Papier. Berichtige das zuerst.", grund="kennung_vergeben")
        zeilen = [dict(z) for z in c.execute("SELECT * FROM korrektur WHERE zu_korrektur = ? ORDER BY id", (haupt,))]
        vorher, zusammen_hingenommen = buchen.ueberverkauf(c), _hingenommen(c, ziel)
        mitgebracht = {(k["typ"], k["kennung"]) for z in zeilen if z["papier_id"] == von for k in [json.loads(z["wert_alt"])]}
        for z in zeilen:
            if z["papier_id"] != ziel:
                continue
            k = json.loads(z["wert_neu"])
            if (k["typ"], k["kennung"]) in mitgebracht:
                c.execute("UPDATE papier_kennung SET papier_id = ? WHERE typ = ? AND kennung = ? AND papier_id = ?", (von, k["typ"], k["kennung"], ziel))
            else:
                c.execute("DELETE FROM papier_kennung WHERE typ = ? AND kennung = ? AND papier_id = ?", (k["typ"], k["kennung"], ziel))
        # ab hier gilt jede Kennung wieder wie davor: _laut_beleg und papier_id lösen sie so auf wie beim Einlesen
        neu = buchen._korrektur(c, "kennung", None, {"kennung": isin, "typ": "isin", "hingenommen": zusammen_hingenommen}, GETRENNT, papier_id=von, nimmt_zurueck=haupt)
        dort = {(b, f) for b, p, g in c.execute("SELECT id, papier_id, gegen_papier_id FROM buchung WHERE ? IN (papier_id, gegen_papier_id)", (ziel,))
                for f, x in (("papier_id", p), ("gegen_papier_id", g)) if x == ziel}
        damals = {(z["buchung_id"], z["feld"]): z["id"] for z in zeilen if z["buchung_id"]}
        zurueck = {x for x in damals if x in dort and not _selbst_zugeordnet(c, *x, haupt)}
        for b, art, original in c.execute("SELECT id, art, storno_von FROM buchung WHERE papier_id = ? AND (id > ? OR erstellt > ?)", (ziel, merk["bis"], merk["erstellt"])).fetchall():
            if (b, "papier_id") not in damals and not original and _laut_beleg(c, b) == von and not _selbst_zugeordnet(c, b, "papier_id", haupt):
                zurueck |= {(b, "papier_id")} | ({(b, "gegen_papier_id")} & dort if art == "wahldividende" else set())
        zurueck |= {(b, "papier_id") for p in _darin(c, von) for b in splits.mit_frage_zurueck(c, p, ziel) if not _selbst_zugeordnet(c, b, "papier_id", haupt)} & dort
        for s, o in c.execute("SELECT id, storno_von FROM buchung WHERE storno_von IS NOT NULL AND papier_id = ?", (ziel,)):      # ein Storno bleibt bei seiner Buchung
            (zurueck.add if (o, "papier_id") in zurueck else zurueck.discard)((s, "papier_id"))
        _umhaengen(c, zurueck, ziel, von)
        for z in zeilen:
            if z["buchung_id"] is None or (z["buchung_id"], z["feld"]) in zurueck:
                buchen._korrektur(c, z["feld"], json.loads(z["wert_neu"]), json.loads(z["wert_alt"]), GETRENNT, buchung_id=z["buchung_id"], papier_id=z["papier_id"],
                                  nimmt_zurueck=z["id"], zu_korrektur=neu)
        for b, feld in sorted(zurueck - set(damals)):
            buchen._korrektur(c, feld, ziel, von, GETRENNT, buchung_id=b, zu_korrektur=neu)
        # ein seither neu gelesener Auszug kann dieselben Zeilen in anderer Reihenfolge haben: Was nicht mehr genau so dasteht, geht nach seiner Kennung
        damals_hier, dort_auch = {tuple(z) for z in merk["zeilen"]}, {tuple(z) for z in merk.get("zeilen_dort", [])}
        for z, dok, zeile, kennung in c.execute("SELECT id, dokument_id, zeile, kennung_roh FROM bestand_bank WHERE papier_id = ?", (ziel,)).fetchall():
            da = (dok, zeile, kennung)
            bleibt = da in dort_auch or "zeilen_dort" not in merk and z <= merk["bis_zeile"]
            if da in damals_hier or da[:2] in damals_hier or not bleibt and buchen.papier_id(c, kennung) == von:
                c.execute("UPDATE bestand_bank SET papier_id = ? WHERE id = ?", (von, z))
        c.executemany("DELETE FROM abgleich WHERE depot_id = ? AND stichtag = ? AND papier_id = ?", [(d, t, ziel) for d, t, _, _ in merk["hingenommen"]])
        _hinnehmen(c, von, merk["hingenommen"])
        _hinnehmen(c, ziel, merk["hingenommen_dort"])
        splits.fragen_trennen(c, von, ziel)
        ids = {b for b, _ in zurueck}
        c.executemany("UPDATE pruefpunkt SET papier_id = ? WHERE papier_id = ? AND buchung_id = ? AND id > ?", [(von, ziel, b, merk["bis_frage"]) for b in sorted(ids)])
        for s in merk["fragen"]:                           # die Frage zu einer Buchung nur mit ihr
            c.execute(f"""UPDATE pruefpunkt SET papier_id = ? WHERE papier_id = ? AND schluessel = ? AND (unterart = 'split'
                          OR schluessel LIKE '%:dok:%' OR buchung_id IN
                          ({','.join('?' * len(ids))}))""", (von, ziel, s, *sorted(ids)))
        for p, d in c.execute("SELECT id, daten FROM pruefpunkt WHERE papier_id = ? AND id > ? AND schluessel LIKE '%:dok:%'", (ziel, merk["bis_frage"])).fetchall():
            d = json.loads(d or "{}")                      # seither dazugekommene nach der Kennung in ihrer Zeile
            u = d.get("umsatz") or d
            if next((x for k in (u.get("isin"), u.get("wkn")) if k and (x := buchen.papier_id(c, k)) is not None), None) == von:
                c.execute("UPDATE pruefpunkt SET papier_id = ? WHERE id = ?", (von, p))
        c.executemany("""UPDATE pruefpunkt SET status = 'offen', loesung = NULL, erledigt = NULL WHERE schluessel = ? AND papier_id = ? AND status = 'erledigt'
                         AND loesung = 'von selbst'""", [(s, von) for s in merk["geschlossen"]])
        buchen.kein_neuer_ueberverkauf(c, {**{int(b): n for b, n in merk["fehlt"].items()}, **vorher}, zuerst=True)
        return {"isin": isin, "von": c.execute("SELECT isin FROM papier WHERE id = ?", (ziel,)).fetchone()[0], "buchungen": len(ids)}
    return db.schreibe(con, fn)


def aufgegangen_in(con, pid) -> list[dict]:
    """Papiere, die mit diesem zusammengeführt sind und sich wieder trennen lassen."""
    return [{"isin": r["isin"], "name": r["name"]} for r in con.execute(f"""SELECT p.id, p.isin, p.name FROM papier p JOIN papier_kennung k ON k.typ = 'isin'
            AND k.kennung = p.isin AND k.papier_id = ? WHERE {buchen.AUFGEGANGEN} ORDER BY p.isin""", (pid,)) if buchen.zusammengefuehrt(con, r["id"])]


def handkurse(con, pid) -> int:
    """Wie viele Kurse der Nutzer für dieses Papier eingetragen hat. Beim Zusammenführen bleiben sie bei ihm."""
    return con.execute("SELECT count(*) FROM kurs WHERE papier_id = ? AND quelle = 'hand'", (pid,)).fetchone()[0]

"""Zugangsschlüssel für KI-Programme, in konten.sqlite (Tabellen ki_einstellung, ki_zugang, ki_nutzung).

- Schlüssel: lw_ und 32 zufällige Bytes; gespeichert nur SHA-256 (bei 256 Bit Zufall genügt ein schnelles Hash). Der Klartext
  kommt genau einmal aus `anlegen`, nie in ein Log, eine Liste oder eine Fehlermeldung.
- Je Schlüssel: Recht (lesen, schreiben, dazu eigens `ohne_rueckweg`: auch Schritte, die sich nicht zurücknehmen lassen), Beträge
  (verborgen, sichtbar), Ablauf. Ohne `erlaubt` gilt keiner.
- Geprüft wird bei jeder Anfrage neu: Widerruf, Schalter, Sperre des Kontos wirken sofort.
- Ein eigener Passwortwechsel beendet keinen; die Antwort nennt ihre Zahl (gueltige), die Seite bietet an, alle zu widerrufen.
- Widerrufen werden alle beim Zurücksetzen des Passworts und beim Sperren (konten._ki_widerrufen); das Löschen eines Kontos
  entfernt sie, das Zurückspielen einer Sicherung der Anmeldung macht keinen wieder gültig (betrieb/wiederherstellen.py)."""
import base64
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone

from lotwise import konten as K
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss
from lotwise.web.schutz import Nutzer

RECHTE, BETRAEGE = ("lesen", "schreiben"), ("verborgen", "sichtbar")
TAGE_VORGABE, TAGE_MAX = 180, 730
SCHLUESSEL_MAX = 20            # gültige je Konto
GEHEIM_ZEILEN, GEHEIM_LAENGE = 30, 200
NUTZUNG_TAGE = 90
FORM = re.compile(r"lw_[a-z2-7]{52}")


@dataclass(frozen=True)
class Zugang:
    id: int
    konto_id: int
    name: str
    recht: str
    betraege: str
    ohne_rueckweg: bool
    nutzer: Nutzer
    bekannt: tuple = ()         # Angaben, die nie an das KI-Programm gehen: Kontoname und die Zeilen des Nutzers


def anlegen(k, konto_id, name, recht="lesen", betraege="verborgen", tage=TAGE_VORGABE, ohne_rueckweg=False):
    """(Nummer, Klartext). Der Klartext ist danach nirgends mehr zu bekommen."""
    felder = {}
    if f := K._name_fehler(name):
        felder["name"] = f
    if recht not in RECHTE:
        felder["recht"] = "lesen oder schreiben"
    if betraege not in BETRAEGE:
        felder["betraege"] = "verborgen oder sichtbar"
    if not isinstance(ohne_rueckweg, bool) or ohne_rueckweg and recht != "schreiben":
        felder["ohne_rueckweg"] = "true nur zusammen mit schreiben"
    if isinstance(tage, bool) or not isinstance(tage, int) or not 1 <= tage <= TAGE_MAX:
        felder["tage"] = f"1 bis {TAGE_MAX} Tage"
    if felder:
        raise Regelverstoss("Angaben zum Zugangsschlüssel unvollständig oder falsch.", felder)
    klartext = "lw_" + base64.b32encode(secrets.token_bytes(32)).decode().rstrip("=").lower()
    jetzt = K.uhr()
    with k._tx() as con:
        k._konto(con, konto_id)
        if con.execute("SELECT count(*) FROM ki_zugang WHERE konto_id = ? AND widerrufen IS NULL AND bis > ?",
                       (konto_id, jetzt)).fetchone()[0] >= SCHLUESSEL_MAX:
            raise Konflikt(f"Mehr als {SCHLUESSEL_MAX} gültige Zugangsschlüssel gehen nicht. Widerrufe zuerst einen alten.", grund="zu_viele")
        i = con.execute("""INSERT INTO ki_zugang(konto_id, name, anfang, hash, recht, betraege, ohne_rueckweg, angelegt, bis)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (konto_id, name.strip(), klartext[:7], K._h(klartext), recht, betraege, int(ohne_rueckweg), jetzt, jetzt + tage * K.TAG)).lastrowid
        k._verlauf(con, konto_id, "ki_schluessel_angelegt", "selbst")
    K.log.info("ki schluessel angelegt konto=%d zugang=%d recht=%s%s", konto_id, i, recht, " ohne_rueckweg" if ohne_rueckweg else "")
    return i, klartext


def pruefen(k, klartext) -> Zugang | None:
    """Zugang zum Schlüssel oder None (unbekannt, widerrufen, abgelaufen, nicht erlaubt, Konto gesperrt). Schreibt bei Fehlern
    nichts; ein Fehler beim Lesen der Datenbank ist eine Ausnahme, nie None."""
    if not isinstance(klartext, str) or not FORM.fullmatch(klartext) or not k.datei.exists():
        return None
    return _lesen(k, "hash", K._h(klartext))


def pruefen_nummer(k, zugang_id) -> Zugang | None:
    """Dieselbe Prüfung für eine Einmal-Adresse, die dieser Zugang angefordert hat."""
    return _lesen(k, "id", zugang_id)


def _lesen(k, spalte, wert):
    jetzt = K.uhr()
    with k._con() as con:
        r = con.execute(f"""SELECT z.*, k.name AS konto, k.verwalter, e.geheim FROM ki_zugang z JOIN konto k ON k.id = z.konto_id
                           JOIN ki_einstellung e ON e.konto_id = z.konto_id
                           WHERE z.{spalte} = ? AND z.widerrufen IS NULL AND z.bis > ? AND e.erlaubt = 1 AND k.gesperrt = 0""",
                        (wert, jetzt)).fetchone()
        if r is None:
            return None
        if r["zuletzt"] is None or jetzt - r["zuletzt"] > 60:
            k._nebenbei(con, "UPDATE ki_zugang SET zuletzt = ? WHERE id = ?", (jetzt, r["id"]))
    return Zugang(r["id"], r["konto_id"], r["name"], r["recht"], r["betraege"], bool(r["ohne_rueckweg"]),
                  Nutzer(str(r["konto_id"]), r["konto"], bool(r["verwalter"]), k.nutzer_ordner(r["konto_id"])),
                  (r["konto"], *(z for z in r["geheim"].split("\n") if z)))


def fehlversuch(k, adresse):
    """Zählt einen falschen Schlüssel je Adresse; zu viele: konten.Gebremst. Gültige Schlüssel kommen hier nie vorbei."""
    k._versuch(["k:" + (adresse or "-")])


def aendern(k, konto_id, zugang_id, betraege):
    if betraege not in BETRAEGE:
        raise Regelverstoss("Angabe falsch.", {"betraege": "verborgen oder sichtbar"})
    with k._tx() as con:
        if not con.execute("UPDATE ki_zugang SET betraege = ? WHERE id = ? AND konto_id = ? AND widerrufen IS NULL",
                           (betraege, zugang_id, konto_id)).rowcount:
            raise NichtGefunden("Zugangsschlüssel nicht gefunden.")
        k._verlauf(con, konto_id, "ki_schluessel_geaendert", "selbst")


def widerrufen(k, konto_id, zugang_id):
    with k._tx() as con:
        if not con.execute("UPDATE ki_zugang SET widerrufen = ? WHERE id = ? AND konto_id = ? AND widerrufen IS NULL",
                           (K.uhr(), zugang_id, konto_id)).rowcount:
            raise NichtGefunden("Zugangsschlüssel nicht gefunden oder schon widerrufen.")
        k._verlauf(con, konto_id, "ki_schluessel_widerrufen", "selbst")
    K.log.info("ki schluessel widerrufen konto=%d zugang=%d", konto_id, zugang_id)


def alle_widerrufen(k, konto_id):
    with k._tx() as con:
        n = con.execute("UPDATE ki_zugang SET widerrufen = ? WHERE konto_id = ? AND widerrufen IS NULL AND bis > ?", (K.uhr(), konto_id, K.uhr())).rowcount
        if n:
            k._verlauf(con, konto_id, "ki_schluessel_widerrufen", "selbst")
    K.log.info("ki schluessel alle widerrufen konto=%d anzahl=%d", konto_id, n)


def gueltige(k, konto_id) -> int:
    """Zahl der Schlüssel, die noch gelten (auch wenn der Schalter sie gerade ruhen lässt)."""
    with k._con() as con:
        return con.execute("SELECT count(*) FROM ki_zugang WHERE konto_id = ? AND widerrufen IS NULL AND bis > ?", (konto_id, K.uhr())).fetchone()[0]


def liste(k, konto_id):
    """Neueste zuerst: alle gültigen, dazu die letzten 20 beendeten."""
    jetzt, aus, beendet = K.uhr(), [], 0
    with k._con() as con:
        for r in con.execute("SELECT * FROM ki_zugang WHERE konto_id = ? ORDER BY id DESC", (konto_id,)).fetchall():
            gueltig = r["widerrufen"] is None and r["bis"] > jetzt
            beendet += not gueltig
            if not gueltig and beendet > 20:
                continue
            aus.append({"id": r["id"], "name": r["name"], "anfang": r["anfang"], "recht": r["recht"], "betraege": r["betraege"],
                        "ohne_rueckweg": bool(r["ohne_rueckweg"]),
                        "angelegt": K._zeit(r["angelegt"]), "bis": K._zeit(r["bis"]), "zuletzt": K._zeit(r["zuletzt"]),
                        "widerrufen": K._zeit(r["widerrufen"]), "gueltig": gueltig,
                        "nutzung": [dict(n) for n in con.execute("""SELECT tag, werkzeug, aufrufe, abgelehnt FROM ki_nutzung
                                    WHERE zugang_id = ? ORDER BY tag DESC, werkzeug LIMIT 200""", (r["id"],))]})
    return aus


def einstellung(k, konto_id):
    with k._con() as con:
        r = con.execute("SELECT erlaubt, geheim FROM ki_einstellung WHERE konto_id = ?", (konto_id,)).fetchone()
    return {"erlaubt": bool(r and r["erlaubt"]), "geheim": [z for z in r["geheim"].split("\n") if z] if r else []}


def einstellen(k, konto_id, erlaubt=None, geheim=None):
    if geheim is not None:
        geheim = [z.strip() for z in geheim if z.strip()]
        if len(geheim) > GEHEIM_ZEILEN or any(len(z) > GEHEIM_LAENGE or not z.isprintable() for z in geheim):
            raise Regelverstoss("Zu viele oder zu lange Angaben.", {"geheim": f"höchstens {GEHEIM_ZEILEN} Zeilen mit je {GEHEIM_LAENGE} Zeichen"})
    vorher = einstellung(k, konto_id)["erlaubt"]
    with k._tx() as con:
        k._konto(con, konto_id)
        con.execute("INSERT OR IGNORE INTO ki_einstellung(konto_id) VALUES (?)", (konto_id,))
        if geheim is not None:
            con.execute("UPDATE ki_einstellung SET geheim = ? WHERE konto_id = ?", ("\n".join(geheim), konto_id))
        if erlaubt is not None:
            con.execute("UPDATE ki_einstellung SET erlaubt = ? WHERE konto_id = ?", (int(erlaubt), konto_id))
            if bool(erlaubt) != vorher:
                k._verlauf(con, konto_id, "ki_erlaubt" if erlaubt else "ki_abgeschaltet", "selbst")


def vermerken(k, zugang_id, werkzeug, ok):
    """Zählt einen Aufruf je Tag und Werkzeug, ohne Eingaben und Inhalte. Darf scheitern (Datei gesperrt): der Aufruf gilt trotzdem."""
    tag = datetime.fromtimestamp(K.uhr(), timezone.utc).strftime("%Y-%m-%d")
    grenze = datetime.fromtimestamp(K.uhr() - NUTZUNG_TAGE * K.TAG, timezone.utc).strftime("%Y-%m-%d")
    with k._con() as con:
        k._nebenbei(con, """INSERT INTO ki_nutzung VALUES (?, ?, ?, 1, ?) ON CONFLICT DO UPDATE SET
                            aufrufe = aufrufe + 1, abgelehnt = abgelehnt + excluded.abgelehnt""", (zugang_id, tag, werkzeug, int(not ok)))
        k._nebenbei(con, "DELETE FROM ki_nutzung WHERE zugang_id = ? AND tag < ?", (zugang_id, grenze))

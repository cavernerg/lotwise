"""Prüfpunkte anlegen, erledigen, ausgeben (api_formate 1.5 und 6). Die Antworten stehen in antworten.py.

Ein Prüfpunkt ist über `schluessel` idempotent. Wartende Prüfpunkte (WARTEN) erledigen sich, sobald der Grund entfällt
(Lauf `annahme.wartende`); ein vom Nutzer beantworteter Prüfpunkt öffnet sich nie von selbst wieder."""
import json
import logging
import re

from lotwise import db
from lotwise.kern.buchen import Konflikt, NichtGefunden

log = logging.getLogger(__name__)

# Antworten je Art (api_formate 6) und die Ergänzungen des Einlesens (unterart neues_depot/neues_konto, siehe antworten.py)
ANTWORTEN = {
    "unbekanntes_layout": ["so_buchen", "werte_buchen", "ignorieren", "spaeter"],
    "rechenprobe": ["beleg_stimmt", "korrigieren", "ignorieren"],
    "unbekanntes_papier": ["anlegen", "kennung_von", "ignorieren"],
    "doppelt_verdacht": ["gleich", "teil", "weiterer", "fassung"],
    "eingang_ohne_beleg": ["von_hand", "gehoert_zu", "ignorieren"],
    "beleg_fehlt": ["von_hand", "kommt_nicht", "gehoert_zu", "ignorieren"],
    "kapitalmassnahme": ["wie_vorschlag", "andere_art", "ignorieren"],
    "einstand_offen": ["wert_ea", "wert", "marktwert"],
    "bestand_abweichung": ["quittieren", "von_hand", "ignorieren"],
    "kurs_unplausibel": ["kurs_ok", "sperren", "handkurs"],
}
ZUORDNUNG = ["depot_neu", "depot_zu", "ignorieren"]          # unbekanntes_layout/neues_depot und neues_konto
# Unterarten, die von selbst weiterlaufen, sobald der Grund entfällt (Papier angelegt, Depot zugeordnet, Original da …)
WARTEN = ("neues_depot", "neues_konto", "unbekanntes_papier", "ueberverkauf", "storno_ohne_original", "neuabrechnung", "anrecht_dividende",
          "rueckzahlung_wartet", "beleg_wartet",
          "devisenkurs_fehlt")


# Fragen, die sich von selbst lösen (der Nutzer kann antworten, muss aber nicht): für „Warten im Hintergrund“
HINTERGRUND = {"ueberverkauf": "Wartet auf den fehlenden Kauf, Eingang oder Split.",
               "anrecht_dividende": "Wartet auf den Zugang, zu dem die Stückzahl passt.",
               "ankuendigung": "Wartet, bis der angekündigte Vorgang gebucht ist.",
               "storno_ohne_original": "Wartet auf den ursprünglichen Beleg.",
               "neuabrechnung": "Wartet auf das Storno der ersten Abrechnung.",
               "devisenkurs_fehlt": "Wartet auf den EZB-Kurs des Tages.",
               "beleg_wartet": "Wartet auf den Beleg, den du schon hochgeladen hast.",
               "rueckzahlung_wartet": "Wartet auf den Rückzahlungsbeleg; die Zahlung auf dem Konto bestätigt ihn dann."}


def wartende_ids(c) -> set[int]:
    """Offene Fragen, die sich von selbst lösen."""
    return {i for (i,) in c.execute(f"SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart IN ({','.join('?' * len(HINTERGRUND))})", tuple(HINTERGRUND))}


def wartend(c) -> int:
    """Wie viele der offenen Fragen sich von selbst lösen."""
    return len(wartende_ids(c))


def antworten_zu(art, unterart):
    if art == "unbekanntes_layout" and unterart == "neu_gelesen":
        return ["faellt_weg", "bleibt"]               # Umsatz fehlt im neu gelesenen Auszug
    if art == "rechenprobe" and unterart == "neu_gelesen":
        return ANTWORTEN[art] + ["behalten"]          # der Beleg ist gebucht: Es bleibt bei den gebuchten Werten
    if unterart == "kontobuchung":
        return ["dieselbe", "andere", "ausser_kraft"]   # Einzahlung oder Auszahlung von Hand und Kontoauszug (kontobuchungen.py)
    if unterart == "anderes_depot":
        return ["ignorieren", *ANTWORTEN[art]]          # steht schon im anderen Depot: hier kommt nichts dazu
    if unterart == "zweimal_gebucht":
        return ["ausser_kraft", "erledigt"]             # zweimal gebucht (zweimal.py): zweite Buchung zurücknehmen oder alles lassen
    if unterart == "derselbe_umsatz":
        return ["ist_derselbe", "ist_neu"]
    if unterart == "einheitenwechsel":
        return ["prozent", "je_stueck", "sperren", "handkurs"]      # kurse/festlegung.py
    if unterart == "waehrungswechsel":
        return ["waehrung_neu", "waehrung_alt", "handkurs"]
    if unterart in ("keine_kurse", "kurs_veraltet"):
        return ["handkurs"]                             # es gibt keinen Kurs, der richtig oder falsch wäre
    if unterart in ("storno_ohne_original", "teilstorno"):
        return ["gehoert_zu", "teil_storniert", "von_hand", "ignorieren"]
    if art == "unbekanntes_layout" and unterart == "unbekannt":
        return ANTWORTEN[art] + ["ablegen"]          # Schreiben ohne Buchungsinhalt (auch gesammelt)
    if unterart == "ohne_papier":
        return ["depot_zu", "ignorieren"]               # Erstattungen ohne Papierangabe: ein Depot für alle (oder einzelne)
    if unterart == "uebertrag_abweichung":
        return ["uebernehmen", "stimmt"]                # von Hand Eingetragenes weicht vom alten Depot ab (uebertraege.py)
    if unterart == "tag_pruefen":
        return ["wie_vorschlag", "ignorieren"]          # Wahldividende: Tag auf das Anschaffungsdatum setzen oder behalten
    if unterart in ("steuer_pruefen", "gutschrift_pruefen"):
        return ["stimmt", "andere_art", "zuruecknehmen"]     # fragliche vorhandene Buchung (fragliche.py)
    if unterart == "anrecht_pruefen":
        return ["stimmt", "anderes_papier", "zuruecknehmen"]
    if unterart == "mehrere_belege":
        return ["ein_beleg", "erledigt", "ignorieren"]   # nur ein Beleg (Fehlalarm) / Einzeldateien hochgeladen
    return ZUORDNUNG if unterart in ("neues_depot", "neues_konto") else ANTWORTEN[art]


def eigene_zu(p) -> list[dict]:
    """Antworten, bei denen der Nutzer den Wert selbst nennt, neben denen aus antworten_zu: {antwort, feld, typ}. Der Wert steht
    in werte[feld]; typ sagt der Oberfläche, welches Feld sie zeigt."""
    unterart, daten = p["unterart"], json.loads(p["daten"] or "{}")
    if unterart == "tag_pruefen":
        return [{"antwort": "anderer_tag", "feld": "datum", "typ": "tag"}]
    if unterart == "uebertrag_abweichung":
        return [{"antwort": "wert", "feld": "netto", "typ": "betrag"}]
    if unterart == "betrag" or unterart == "luecke" and daten.get("grund") == "betrag":       # Konto und Buchung nennen verschiedene Beträge
        return [{"antwort": "betrag", "feld": "netto", "typ": "betrag"}]
    return []


NOCH_EINMAL = "Die Zuordnung der Nummer hat sich geändert, deine Antwort gilt nicht mehr."      # von_hand.noch_einmal_fragen


def anlegen(c, art, schluessel, text, *, unterart=None, dokument_id=None, buchung_id=None, papier_id=None, daten=None) -> int:
    """Legt an oder öffnet einen von selbst erledigten Prüfpunkt wieder; beantwortete bleiben zu. Gibt die ID. Öffnet er
    sich wieder, steht das in daten.wieder_offen ({am, grund}), nie stumm."""
    vorher = c.execute("SELECT status, loesung, json_extract(daten, '$.war_ignoriert') FROM pruefpunkt WHERE schluessel = ?", (schluessel,)).fetchone()
    c.execute("""INSERT INTO pruefpunkt(art, unterart, schluessel, dokument_id, buchung_id, papier_id, text, daten)
                 VALUES (?,?,?,?,?,?,?,?)
                 ON CONFLICT(schluessel) DO UPDATE SET status = 'offen', loesung = NULL, erledigt = NULL, text = excluded.text,
                   daten = CASE WHEN excluded.daten IS NOT NULL AND json_extract(pruefpunkt.daten, '$.wieder_offen') IS NOT NULL
                                THEN json_set(CASE WHEN json_extract(pruefpunkt.daten, '$.selbst_zurueck') IS NULL THEN excluded.daten
                                                   ELSE json_set(excluded.daten, '$.selbst_zurueck', json_extract(pruefpunkt.daten, '$.selbst_zurueck')) END,
                                              '$.wieder_offen', json_extract(pruefpunkt.daten, '$.wieder_offen'))
                                ELSE excluded.daten END
                 WHERE pruefpunkt.status = 'offen' OR pruefpunkt.loesung = 'von selbst'""",
              (art, unterart, schluessel, dokument_id, buchung_id, papier_id, text, None if daten is None else json.dumps(daten)))
    pid = c.execute("SELECT id FROM pruefpunkt WHERE schluessel = ?", (schluessel,)).fetchone()[0]
    if vorher and vorher[2]:
        c.execute("UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.war_ignoriert', 1) WHERE id = ?", (pid,))
    if vorher and vorher[0] != "offen" and vorher[1] == "von selbst" and c.execute(
            "SELECT coalesce(json_extract(daten, '$.wieder_offen.grund'), '') FROM pruefpunkt WHERE id = ?", (pid,)).fetchone()[0] != NOCH_EINMAL:
        wieder_offen(c, pid, "Der Grund der Frage besteht wieder.")
    return pid


def wieder_offen(c, pid, grund):
    c.execute("""UPDATE pruefpunkt SET daten = json_set(coalesce(daten, '{}'), '$.wieder_offen',
                 json_object('am', strftime('%Y-%m-%dT%H:%M:%SZ','now'), 'grund', ?)) WHERE id = ?""", (grund, pid))


def offen(c, pid) -> bool:
    return c.execute("SELECT status FROM pruefpunkt WHERE id = ?", (pid,)).fetchone()[0] == "offen"


def erledigen(c, pid, loesung="von selbst", status="erledigt"):
    c.execute("""UPDATE pruefpunkt SET status = ?, loesung = ?, erledigt = strftime('%Y-%m-%dT%H:%M:%S','now')
                 WHERE id = ? AND status = 'offen'""", (status, loesung, pid))
    r = c.execute("SELECT dokument_id FROM pruefpunkt WHERE id = ? AND art = 'doppelt_verdacht' AND unterart = 'fassung'", (pid,)).fetchone()
    if r and r[0] and c.execute("SELECT belegart FROM dokument WHERE id = ?", r[:]).fetchone()[0] == "kontoauszug":
        from lotwise.einlesen import bewegungen
        bewegungen.versuchen(c, r[0])         # bis hierhin war offen, ob der Auszug zählt: jetzt seine Kontobewegungen
        if loesung == "auszug_neu":           # seine Angaben gelten für den Auszug, zu dem er gehört
            bewegungen.versuchen(c, c.execute("SELECT fassung_von FROM dokument WHERE id = ?", r[:]).fetchone()[0])


# Was die letzten Antworten getan haben, für „Rückgängig“ gleich danach: Die Nummern kommen vom Browser zurück und müssen zu einer davon passen.
ZULETZT, ZULETZT_MAX = "antworten_zuletzt", 1000          # Einstellung [[Frage, Nummern], …], bleibt in dieser Datenbank


def antwort_merken(c, pid, nummern):
    alle = [*(db.einstellung(c, ZULETZT, None) or []), [pid, nummern]][-ZULETZT_MAX:]
    c.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES (?, ?)", (ZULETZT, json.dumps(alle)))


def antwort_pruefen(c, nummern, pid=None):
    """Gehören genau diese Nummern zu einer Antwort (auf diese Frage)? Sonst nimmt „Rückgängig“ nichts zurück."""
    if not any(n == nummern and pid in (None, p) for p, n in db.einstellung(c, ZULETZT, None) or []):
        raise Konflikt("Diese Antwort lässt sich nicht mehr in einem Schritt zurücknehmen. Es ist nichts geschehen.", grund="andere_antwort")


def zeile(c, pid):
    r = c.execute("SELECT * FROM pruefpunkt WHERE id = ?", (pid,)).fetchone()
    if r is None:
        raise NichtGefunden("Frage nicht gefunden")
    return dict(r)


# Gespeicherte Fragen können Wörter tragen, die in der Oberfläche anders heißen. Gespeichertes bleibt, wie es ist;
# nur die Ausgabe spricht die heutigen Wörter.
FRUEHERE_WOERTER = ((r"\bEinstand offen\b", "Kaufpreis fehlt"), (r"\bEinstand\b", "Kaufpreis"), (r"\bErlös offen\b", "Erlös fehlt"),
                    (r"\bTag der Auslieferung\b", "Tag der Abgabe"), (r"^Rechenprobe des Belegs stimmt nicht\.", "Die Summe im PDF passt nicht."),
                    (r"^Kontozeile vom\b", "Die Zahlung vom"), (r"^Kontozeile\b", "Zahlung"),
                    (r"\bist dieser Umsatz derselbe wie ein schon entschiedener oder ein neuer\b",
                     "ist diese Kontobewegung dieselbe wie eine schon entschiedene oder eine neue"),
                    (r"^Ein Umsatz fehlt im neu\b", "Eine Kontobewegung fehlt im neu"),
                    (r"\bgilt dein Eintrag\b", "gilt deine Buchung"), (r"\beiner( gesammelten)? Handeingabe\b", r"einer\1 Buchung von Hand"),
                    (r"\bWieder in Kraft setzen\b", "Wieder mitzählen"), (r"\baußer Kraft\b", "zurückgenommen"),
                    (r"\bEUR verknüpft\b", "EUR verbunden"), (r"\bBankberichts\b", "Depotauszugs"), (r"\bBankbericht\b", "Depotauszug"),
                    (r"\bBestandsberichts\b", "Depotauszugs"), (r"\bBestandsbericht\b", "Depotauszug"))


def heutige_woerter(text):
    for alt, neu in FRUEHERE_WOERTER:
        text = re.sub(alt, neu, text or "")
    return text


def _oder(c, r, fn, ersatz, streng):
    """fn(c, r); lassen sich die gespeicherten Angaben dieser einen Frage nicht lesen, ihr Ersatz: Die übrigen Fragen kommen trotzdem.
    Im Protokoll steht nur, welche Frage und welcher Fehler, nie ihr Inhalt."""
    try:
        return fn(c, r)
    except Exception as f:
        if streng:
            raise
        log.error("Frage %s lässt sich nicht lesen: %s", r["id"], type(f).__name__)
        return ersatz()


def als_api(c, r, streng=False) -> dict:
    """streng: ein Fehler beim Lesen der Angaben bleibt ein Fehler (Prüfung einer eingespielten Datei)."""
    r = dict(r)
    isin = c.execute("SELECT isin FROM papier WHERE id = ?", (r["papier_id"],)).fetchone() if r["papier_id"] else None
    from lotwise.einlesen.depots import maskiert, ohne_nummern
    from lotwise.einlesen import formular, gegenwerte, quelle, von_selbst, wartebeleg
    from lotwise.ki import protokoll
    from lotwise.kurse import rueckweg
    leer = lambda: {"depot": None, "depots": [], "depot_hinweis": None, "vorschlaege": []}        # noqa: E731
    form = _oder(c, r, formular.felder, leer, streng) if r["status"] == "offen" else leer()
    daten = json.loads(r["daten"]) if r["daten"] else None
    if r["unterart"] in ("neues_depot", "neues_konto") and (daten or {}).get("nummer"):
        daten["nummer"] = maskiert(daten["nummer"])
    from lotwise.einlesen.antworten import WIEDER_OEFFENBAR
    selbst = von_selbst.getan(c, r)
    wieder = r["status"] != "offen" and (bool(selbst) and selbst["rueckweg"] == "wieder_oeffnen"
                                         or r["loesung"] in WIEDER_OEFFENBAR and rueckweg.moeglich(r["loesung"], daten))
    (daten or {}).pop(rueckweg.MERKER, None)
    (daten or {}).pop("war_ignoriert", None)          # nur für selbst_zuordnen.py
    return ohne_nummern({"id": r["id"], "art": r["art"], "unterart": r["unterart"], "status": r["status"], "text": heutige_woerter(r["text"]),
            "dokument_id": r["dokument_id"], "buchung_id": r["buchung_id"], "isin": isin[0] if isin else None,
            "daten": daten, "loesung": r["loesung"], "erstellt": r["erstellt"] + "Z",
            "erledigt": r["erledigt"] and r["erledigt"] + "Z", "antworten": antworten_zu(r["art"], r["unterart"]) + gegenwerte.zusatz(c, r), "eigene": eigene_zu(r),
            "wieder_oeffenbar": wieder, "selbst": selbst,
            "wieder_offen": (daten or {}).get("wieder_offen") if r["status"] == "offen" else None,
            "wartet": r["unterart"] in HINTERGRUND and r["status"] == "offen", "wartet_auf": HINTERGRUND.get(r["unterart"]),
            "ki": None if r["status"] == "offen" else protokoll.zu(c, "frage", r["id"]),
            "von_selbst": r["unterart"] in HINTERGRUND and r["status"] == "offen",      # auch ohne Klick; `wartet` umfasst dazu das Warten auf einen Kurs
            **_oder(c, r, wartebeleg.fuer_frage, lambda: {"wartet_beleg": None}, streng),
            **form, **_kurs_wartet(form), **(_oder(c, r, quelle.fuer, lambda: quelle.ersatz(c, r), streng) if r["status"] == "offen" else {"quelle": None, "eintrag": None})})


def _kurs_wartet(form):
    """Einstand nur aus einem späteren Bericht, der Kurslauf holt den Kurs des Tages noch: wartet im Hintergrund."""
    if any(v.pop("kurs_kommt", False) for v in form.get("vorschlaege") or []) and not any(v.get("einklick") for v in form["vorschlaege"]):
        return {"wartet": True, "wartet_auf": "Wartet auf den Kurs des Tages; danach genügt ein Klick."}
    return {}


def kurz(c, pid) -> dict:
    r = zeile(c, pid)
    from lotwise.einlesen.depots import ohne_nummern
    return {"id": pid, "art": r["art"], "text": ohne_nummern(heutige_woerter(r["text"]))}

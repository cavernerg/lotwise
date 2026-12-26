"""Nach einem Update mit besseren Lese- oder Zuordnungsregeln: einmal im Hintergrund nachprüfen, ohne Kommandozeile.

REGELN_FASSUNG zählt hoch, wenn sich Regeln ändern, deren Ergebnis schon gebuchte Belege betrifft. Ist die Fassung einer
Kontodatenbank kleiner, sichert der Nachlauf sie zuerst (VACUUM INTO, je Fassung einmal, die letzten zwei bleiben), prüft dann die Belege neu
(volle Nachbewertung: automatisch gebuchte, nicht angefasste Zeilen berichtigen sich; offene Fragen schließen sich, wenn sie
eindeutig geworden sind; wartende Belege laufen weiter) und merkt sich Fassung und Ergebnis. Unterbrochen: beim nächsten Lauf
noch einmal (die Schritte sind wiederholbar; gezählt wird ab dem ersten Anlauf, `nachpruefung_beginn`). Steht dort eine höhere Fassung
als hier (zurück auf ein älteres Image), schreibt dieses seine eigene hinein: Was unter ihm dazukommt, prüft das nächste Update nach. Das Ergebnis zeigt GET /api/status als `nachpruefung`."""
import contextlib
import datetime as dt
import json
from pathlib import Path

from lotwise import db
from lotwise.einlesen import annahme, konto, uebertraege
from lotwise.kern.ableitung import ABGANG, ANLEIHEKURS, DEVISENKURS_RICHTUNG, NEUPRUEFUNG, STEUER_OHNE_ERTRAG, STEUERARTEN, ZUGANG

# Schritte der Neuprüfung nach der Fassung, ab der es sie gibt. Jeder läuft einmal, wenn das Konto von einer kleineren kommt:
# 2: Erstattungen zu Wertpapieren den Belegen zuordnen
# 3: Fragen je Depot und Papier zusammenfassen
# 4: Erstattungen ohne Papierangabe in einer Frage sammeln
# 5: nicht erkannte Schreiben auf Merkmale im Text lesen
# 6: Papier einer Frage zur Kapitalmaßnahme aus ISIN oder WKN der Kontozeile nachtragen
# 7: Einstände zum Börsenwert ohne Kurs am Tag als „Einstand prüfen“ kennzeichnen
# 8: Wahldividenden, zu denen ein Beleg ein früheres Anschaffungsdatum nennt, als „Tag prüfen“ fragen
# 9: Kurse der Quelle zwischen den Stichtagen an die übernommenen Bankkurse angleichen
# 10: gesperrte und auffällige Kurse, abgeleitete Steuern, Kursreihen verkaufter Papiere und die Richtung von Devisenkursen prüfen
# 11: Buchungen, die einem nicht mehr angebotenen Vorschlag gleichen, als Frage
# 20: Kontobewegungen aus gespeicherten Kontoauszügen nachtragen (Hintergrundlauf einlesen/nachtragen.py)
# 21: Texte und Gegenparteien der Kontozeilen nachlesen (zweiter Schritt desselben Laufs)
# 22: Kurse von Anleihen aus einem Import von Wealthfolio in Prozent vom Nennwert
# 23: Eingangstag und ursprüngliches Kaufdatum trennen
# 24: Belege, die zweimal gebucht sind, als Frage
# Die Zählung darf Lücken haben.
REGELN_FASSUNG = 24
BEHALTEN = 2
NEU_ENTSCHEIDEN = ("anrecht", "ueberverkauf", "anrecht_dividende")   # offene Fragen dieser Unterarten: Beleg neu entscheiden
GRUND = konto.BERICHTIGT


def faellig(con) -> bool:
    return db.einstellung(con, "regeln_fassung", 0) < REGELN_FASSUNG


def sichern(con, neu=False):
    """Sicherung der Kontodatenbank vor der Neuprüfung, je Fassung genau eine: scheitert die Neuprüfung und läuft noch einmal,
    bleibt der Stand vor dem Update stehen (der Zeitplan beginnt sie neu). neu: auf jeden Fall eine (dieselbe Fassung läuft nach einem
    Rückschritt noch einmal von vorn). Die letzten BEHALTEN bleiben."""
    name = f"vor-nachpruefung-{REGELN_FASSUNG:03d}"
    ordner = Path(con.execute("PRAGMA database_list").fetchone()[2]).parent / "sicherung"
    if neu or not any(ordner.glob(f"{name}-*.sqlite")):
        db.sicherungskopie(con, name, BEHALTEN)


def _schreiben_neu_lesen(con, ordner, sperre, lesen=None):
    """Nicht erkannte Dateien mit offener Frage, aus denen noch keine Merkmale gelesen sind: einmal neu lesen (Kindprozess)."""
    doks = [r[0] for r in con.execute("""SELECT DISTINCT p.dokument_id FROM pruefpunkt p JOIN dokument d ON d.id = p.dokument_id
            WHERE p.status = 'offen' AND p.art = 'unbekanntes_layout' AND p.unterart = 'unbekannt' AND d.belegart IS NULL
            AND NOT EXISTS (SELECT 1 FROM extrakt x WHERE x.dokument_id = d.id AND json_extract(x.daten, '$.schreiben') IS NOT NULL)
            ORDER BY 1""")]
    from lotwise.kern.buchen import NichtGefunden
    for dok in doks:
        try:
            try:
                g = annahme.datei_lesen(con, dok, ordner, lesen)        # Lesen (Sekunden) ohne die Schreibsperre
            except NichtGefunden:
                continue
            with sperre():                                              # nur das Übernehmen darunter
                annahme.neu_lesen(con, dok, ordner, gelesen=g)
        except Exception as e:               # eine kaputte Datei hält die übrigen nicht auf; im Log nur die Klasse
            import logging
            logging.getLogger("lotwise.einlesen").error("neupruefung neu_lesen klasse=%s", type(e).__name__)


def lauf(con, sperre=None, ordner=None, lesen=None) -> dict | None:
    """Neuprüfung, wenn fällig; gibt das Ergebnis oder None. sperre(): Schreibsperre des Kontos je Schritt."""
    sperre = sperre or contextlib.nullcontext
    if not faellig(con):
        if db.einstellung(con, "regeln_fassung", 0) > REGELN_FASSUNG:
            with sperre():
                _still(con, lambda c: annahme._einstellung(c, "regeln_fassung", REGELN_FASSUNG))
        return None
    if not con.execute("SELECT 1 FROM dokument UNION ALL SELECT 1 FROM buchung LIMIT 1").fetchone():   # leeres Konto: nichts nachzuprüfen, nur merken
        with sperre():
            _still(con, lambda c: _merken(c, {"fassung": REGELN_FASSUNG, "zeit": _jetzt(), "berichtigt": 0, "fragen_neu": 0}))
        return None
    beginn = db.einstellung(con, "nachpruefung_beginn", None)
    sichern(con, neu=beginn is None)      # VACUUM INTO liest einen festen Stand (WAL): ohne Schreibsperre, andere schreiben weiter
    if beginn is None:           # nach einem Abbruch zählt der nächste Lauf ab hier: was schon berichtigt ist, gehört in die Meldung
        beginn = {t: con.execute(f"SELECT coalesce(max(id), 0) FROM {t}").fetchone()[0] for t in ("korrektur", "pruefpunkt")}
        with sperre():
            _still(con, lambda c: annahme._einstellung(c, "nachpruefung_beginn", beginn))
    k0, p0 = beginn["korrektur"], beginn["pruefpunkt"]
    alt = db.einstellung(con, "regeln_fassung", 0)
    with sperre():               # bewusst jedes Mal: ergänzt nur fehlende Angaben offener Fragen
        db.schreibe(con, _papiere_nachtragen)
    # einmalige Nachzüge: nur, wenn das Konto von einer Fassung unterhalb der des Schritts kommt (sonst würden spätere
    # Fassungen gespeicherte Werte ohne Zutun des Nutzers erneut verteilen oder schon entschiedene Fälle wieder kennzeichnen)
    for fassung, schritt in ((7, "einstand_pruefen"), (8, "wahldividende_tag_pruefen"), (9, "bankkurse_je_zeitraum"),
                             (10, "angeglichene_heilen"), (10, "steuer_ohne_ertrag"),
                             (10, "historie_neu_holen"), (10, "devisenkurs_richtung"), (11, "fragliche_buchungen"),
                             (20, "kontobewegungen_nachtragen"), (21, "kontobewegungen_nachlesen"), (22, "anleihekurse_wealthfolio"),
                             (23, "kaufdatum_getrennt"), (24, "zweimal_gebucht")):
        if alt < fassung:
            with sperre():
                db.schreibe(con, globals()[schritt])
    _neu_entscheiden_in_abschnitten(con, sperre)
    if ordner is not None:
        _schreiben_neu_lesen(con, ordner, sperre, lesen)
    with sperre():               # ein Schreibvorgang: die Haken (Kontoauszüge, Abgleich, Selbstkontrolle) laufen einmal;
        db.schreibe(con, lambda c: None)    # die volle Selbstkontrolle kommt ohnehin stündlich
    with sperre():                                                         # wartende Belege: der Nachlauf danach
        aus = {"fassung": REGELN_FASSUNG, "zeit": _jetzt(),
               "berichtigt": con.execute(f"SELECT count(DISTINCT buchung_id) FROM korrektur WHERE id > ? AND grund IN (?, ?, {','.join('?' * len(NEUPRUEFUNG))})",
                                         (k0, GRUND, uebertraege.KAUFDATUM_GETRENNT, *NEUPRUEFUNG)).fetchone()[0],
               "fragen_neu": con.execute("SELECT count(*) FROM pruefpunkt WHERE id > ? AND status = 'offen'", (p0,)).fetchone()[0]}
        db.schreibe(con, lambda c: _merken(c, aus))
    return aus


def einstand_pruefen(c):
    """Zugänge von Hand mit Einstand „Börsenwert“, für deren Tag (bis 7 Tage davor) es keinen Kurs gibt: der Betrag kam aus dem
    Kurs eines späteren Bankberichts. Nicht still ändern, sondern als Frage „Einstand prüfen“ kennzeichnen."""
    from lotwise.kern.ableitung import ZUGANG
    platz = ",".join("?" * len(ZUGANG))
    for bid, pid, datum in c.execute(f"""SELECT b.id, b.papier_id, b.datum FROM buchung b WHERE b.aktiv = 1 AND b.quelle = 'hand'
            AND b.einstand_quelle = 'marktwert' AND b.netto_ct IS NOT NULL AND b.art IN ({platz})
            AND NOT EXISTS (SELECT 1 FROM kurs k WHERE k.papier_id = b.papier_id AND k.datum BETWEEN date(b.datum, '-7 day') AND b.datum
                            AND k.status IN ('ok','korrigiert','vorlaeufig'))""", ZUGANG).fetchall():
        c.execute("""INSERT OR IGNORE INTO pruefpunkt(art, unterart, schluessel, buchung_id, papier_id, text)
                     VALUES ('einstand_offen', 'pruefen', ?, ?, ?, 'Kaufpreis prüfen: er stammt aus dem Kurs eines späteren Depotauszugs, nicht vom Tag.')""",
                  (f"einstand_offen:pruefen:{bid}", bid, pid))


def wahldividende_tag_pruefen(c):
    """Wahldividenden, deren Tag nach dem Anschaffungsdatum laut Beleg (Erträgnisaufstellung, Dividende auf ein Anrecht) liegt:
    bis Regelfassung 7 stand dort der Tag der Einbuchung laut Kontozeile. Nicht still umbuchen, sondern als Frage
    „Tag prüfen“ kennzeichnen; ein vom Nutzer schon korrigiertes Datum bleibt unberührt."""
    from lotwise.einlesen import pruefliste, vorschlaege
    from lotwise.zahlen import stueck
    for bid, pid, datum, st in c.execute("""SELECT b.id, b.papier_id, b.datum, b.stueck_e6 FROM buchung b
            WHERE b.aktiv = 1 AND b.art = 'wahldividende' AND b.storno_von IS NULL
            AND NOT EXISTS (SELECT 1 FROM korrektur k WHERE k.buchung_id = b.id AND k.feld = 'datum')""").fetchall():
        tag, quelle = vorschlaege.anschaffungstag(c, pid, str(stueck(st)) if st else None, datum)
        if tag and tag < datum:
            de = lambda t: f"{t[8:10]}.{t[5:7]}.{t[:4]}"
            pruefliste.anlegen(c, "kapitalmassnahme", f"kapitalmassnahme:tag_pruefen:{bid}",
                               f"Tag der Wahldividende prüfen: gebucht am {de(datum)}, Anschaffungsdatum laut Beleg {de(tag)}.",
                               unterart="tag_pruefen", buchung_id=bid, papier_id=pid,
                               daten={"datum": datum, "anschaffung": tag, "quelle": quelle})


def bankkurse_je_zeitraum(c):
    """Kursfragen, die bis Regelfassung 8 mit „Bankkurse nehmen“ beantwortet sind (Handkurse nur an den Stichtagen, dazwischen
    sprang der Verlauf): wie die Antwort heute, je Zeitraum ein Faktor. Der Nutzer hat die Bankkurse gewählt; Rohwerte bleiben."""
    from lotwise.abgleich import bank
    for pid, daten in c.execute("""SELECT papier_id, daten FROM pruefpunkt WHERE art = 'kurs_unplausibel' AND unterart = 'quelle_pruefen'
            AND status = 'erledigt' AND loesung = 'handkurs' AND papier_id IS NOT NULL ORDER BY id""").fetchall():
        d = json.loads(daten or "{}")
        tage = d.get("stichtage") or [d.get("stichtag")]
        platz = ",".join("?" * len(tage))
        if c.execute(f"""SELECT count(*) FROM kurs WHERE papier_id = ? AND quelle = 'hand' AND grund = 'Bankkurs, Antwort Prüfliste'
                          AND datum IN ({platz})""", (pid, *tage)).fetchone()[0]:
            bank.faktor_je_zeitraum(c, pid, tage)


def angeglichene_heilen(c):
    """Gesperrte Kurse, Ausreißer und Einheitenfehler, die der feste Faktor zur Bank überschrieben hatte: aus dem Rohwert zurück."""
    from lotwise.abgleich import bank
    bank.angeglichene_heilen(c)


def steuer_ohne_ertrag(c):
    """Steuer, Vorabpauschale und Thesaurierung mit „Brutto gleich Netto und Steuer 0“, gleich aus welcher Quelle: eine Steuerbuchung
    mit Steuer 0 gibt es nicht, das Brutto hat also die App aus dem Netto abgeleitet. Vor Steuern zählt dann 0. Anderes Brutto oder
    andere Steuer bleibt. Einmal je Buchung: hat der Nutzer diese Berichtigung zurückgenommen, gilt das."""
    from lotwise.kern import buchen
    for (bid,) in c.execute(f"""SELECT id FROM buchung b WHERE art IN ({','.join('?' * len(STEUERARTEN))}) AND brutto_ct = netto_ct
            AND netto_ct <> 0 AND steuern_ct = 0
            AND NOT EXISTS (SELECT 1 FROM korrektur k WHERE k.buchung_id = b.id AND k.grund = ?) ORDER BY id""",
                            (*STEUERARTEN, STEUER_OHNE_ERTRAG)).fetchall():
        buchen.steuer_ohne_ertrag(c, bid)


def historie_neu_holen(c):
    """Verkaufte Papiere, deren gespeicherte Kurse einen Split nach dem Verkauf nicht kennen: für die nächsten Kursläufe vormerken."""
    from lotwise.kurse import quellen
    quellen.historie_neu_holen(c)


def devisenkurs_richtung(c):
    """Käufe und Verkäufe zum EZB-Kurs, deren Devisenkurs falsch herum steht (Euro je Fremdwährung): umdrehen, sonst nichts.
    Nachweis: genau dieser Wert steht um den Buchungstag in der EZB-Tabelle (Euro je Einheit), oder Betrag in Fremdwährung MAL Kurs
    ergibt das Netto in Euro und geteilt durch ihn nicht. Ohne Nachweis und nach einer Änderung des Nutzers bleibt er."""
    from lotwise.kern import buchen
    arten = ZUGANG + ABGANG
    for bid, kurs, w, datum, fw, netto in c.execute(f"""SELECT id, devisenkurs, waehrung_fw, datum, betrag_fw_netto, netto_ct FROM buchung b
            WHERE aktiv = 1 AND fx_quelle = 'ezb' AND devisenkurs > 0 AND devisenkurs <> 1 AND art IN ({','.join('?' * len(arten))})
            AND NOT EXISTS (SELECT 1 FROM korrektur k WHERE k.buchung_id = b.id AND k.feld = 'devisenkurs') ORDER BY id""", arten).fetchall():
        tabelle = {r[0] for r in c.execute("""SELECT kurs FROM devisenkurs WHERE waehrung = ? AND quelle = 'ezb'
                                              AND datum BETWEEN date(?, '-10 day') AND date(?, '+15 day')""", (w, datum, datum))}
        passt = lambda euro: fw and netto and abs(abs(euro) - abs(netto)) <= 2
        falsch = kurs in tabelle or (passt((fw or 0) * kurs) and not passt((fw or 0) / kurs))
        if falsch and not any(abs(1 / kurs - x) < 1e-9 for x in tabelle):
            buchen.korrigieren(c, bid, {"devisenkurs": 1 / kurs}, DEVISENKURS_RICHTUNG)


def anleihekurse_wealthfolio(c):
    """Anleihen aus einem Wealthfolio-Import, deren Kurs je 1 € Nennwert (1,0123) statt in Prozent (101,23) steht: mal 100. Nachweis:
    Stück × Kurs ergibt schon ohne Teilen durch 100 das Brutto (mit Stückzinsen). Ohne Nachweis und nach einer Änderung bleibt er."""
    from lotwise.kern import buchen
    for bid, kurs in c.execute("""SELECT b.id, b.kurs FROM buchung b JOIN stapel s ON s.id = b.stapel_id JOIN papier p ON p.id = b.papier_id
            WHERE b.aktiv = 1 AND s.format = 'wealthfolio' AND b.kurs > 0 AND (b.einheit = 'prozent' OR p.art = 'Anleihe')
            AND b.brutto_ct + b.stueckzinsen_ct > 2 AND abs(b.kurs * b.stueck_e6 / 10000.0 - b.brutto_ct - b.stueckzinsen_ct) <= 1
            AND NOT EXISTS (SELECT 1 FROM korrektur k WHERE k.buchung_id = b.id AND k.feld = 'kurs') ORDER BY b.id""").fetchall():
        buchen.korrigieren(c, bid, {"kurs": round(kurs * 100, 10), "einheit": "prozent"}, ANLEIHEKURS)


def fragliche_buchungen(c):
    """Kaufpreis als Steuer, Anrecht am falschen Papier, Gutschrift ohne Art: je Verdacht eine Frage, keine Buchung ändert sich."""
    from lotwise.einlesen import fragliche
    fragliche.anlegen(c)


def kontobewegungen_nachtragen(c):
    """Den Nachtragslauf der Kontobewegungen anstoßen; er läuft danach in Abschnitten (Zeitplan, nach der Neuprüfung)."""
    from lotwise.einlesen import nachtragen
    nachtragen.vormerken(c)


def kontobewegungen_nachlesen(c):
    """Das Nachlesen aller Kontoauszüge anstoßen (Zeitplan, nach dem Nachtragen)."""
    from lotwise.einlesen import nachtragen
    nachtragen.nachlesen_vormerken(c, neu=True)


def kaufdatum_getrennt(c):
    """Bestände bis Regelfassung 22 haben für Eingangstag und Kaufdatum nur ein Feld: beide einzeln führen, damit Überträge erkennbar sind."""
    uebertraege.kaufdatum_trennen(c)


def zweimal_gebucht(c):
    """Belege, die nach „Rückgängig“ zweimal gebucht sind: je Fall eine Frage, keine Buchung ändert sich."""
    from lotwise.einlesen import zweimal
    zweimal.anlegen(c)


def _papiere_nachtragen(c):
    """Offene Kapitaltransaktions-Fragen ohne Papier (gestellt, bevor das Papier angelegt war): Papier aus der Zeile."""
    for pid, daten in c.execute("""SELECT id, daten FROM pruefpunkt WHERE status = 'offen' AND art = 'kapitalmassnahme'
                                   AND unterart = 'konto' AND papier_id IS NULL""").fetchall():
        papier = konto._papier_der_zeile(c, (json.loads(daten or "{}")).get("umsatz") or {})
        if papier is not None:
            c.execute("UPDATE pruefpunkt SET papier_id = ? WHERE id = ?", (papier, pid))


def _alle_versuchen(c, doks):
    with konto.nachschlagen(c):
        for d in doks:
            annahme.versuchen(c, d)


def _neu_entscheiden_in_abschnitten(con, sperre):
    """Belege mit offenen Fragen, deren Regel sich geändert hat, neu entscheiden; was dabei nicht mehr entsteht, erledigt sich.
    In Abschnitten je eigener Transaktion, Größe nach Dauer (Sperre rund annahme.ZIEL_S); ein fehlerhafter Beleg hält keinen auf."""
    import time
    platz = ",".join("?" * len(NEU_ENTSCHEIDEN))
    doks = [r[0] for r in con.execute(f"""SELECT DISTINCT p.dokument_id FROM pruefpunkt p JOIN dokument d ON d.id = p.dokument_id
                                          WHERE p.status = 'offen' AND p.unterart IN ({platz}) AND d.zustand = 'pruefung'
                                          ORDER BY p.dokument_id""", NEU_ENTSCHEIDEN)]
    groesse, i = 5, 0
    while i < len(doks):
        teil = doks[i:i + groesse]
        a = time.monotonic()
        with sperre():
            db.schreibe(con, lambda c, teil=teil: _alle_versuchen(c, teil))
        dauer = time.monotonic() - a
        i += len(teil)
        groesse = max(1, min(200, int(len(teil) * annahme.ZIEL_S / max(dauer, 0.01))))
        time.sleep(annahme.PAUSE_S)


def _jetzt():
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _still(con, fn):
    """Eine kleine Transaktion ohne neuen Datenstand und ohne Nachbewertung: nur Betriebswerte ändern sich."""
    con.execute("BEGIN IMMEDIATE")
    try:
        fn(con)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def _merken(c, aus):
    for k, v in (("regeln_fassung", REGELN_FASSUNG), ("nachpruefung", aus)):
        annahme._einstellung(c, k, v)
    c.execute("DELETE FROM einstellung WHERE schluessel = 'nachpruefung_beginn'")


def ergebnis(con) -> dict | None:
    """Für GET /api/status: letzte Neuprüfung mit etwas zu melden (berichtigt oder neue Fragen), sonst None."""
    r = db.einstellung(con, "nachpruefung", None)
    return r if r and (r.get("berichtigt") or r.get("fragen_neu")) else None

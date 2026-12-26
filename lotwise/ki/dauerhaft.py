"""Was ein Aufruf dauerhaft hinterlässt: alles, was danach kein Werkzeug des KI-Zugangs zurücknimmt.

Verglichen wird die Datenbank vorher und nachher, nicht der Name des Werkzeugs und nichts, was das KI-Programm angibt. So gilt es auch
für ein Werkzeug, das es noch nicht gibt. Nicht mitgezählt wird, was ein neuer Beleg von selbst mitbringt: seine Datei, seine Fragen und
dass er eine schon gebuchte Buchung bestätigt, ohne sie zu ändern, und das Papier, das Lotwise dazu selbst anlegt."""
import json
import time

from lotwise import db
from lotwise.einlesen import annahme, depots, papier_selbst, selbst, zuordnung

OHNE_RUECKNAHME = ("beleg_verknuepft", "ersetzt_durch", "kennung")      # Korrekturen, die buchen.ruecknehmen ablehnt
NACHLAUF_S = 3.0             # so lange wird höchstens nachgesehen, was die wartenden Belege danach täten; solange wartet auch die Oberfläche beim Speichern
# Zähler, Merker und Zwischenstände von Lotwise selbst. Jede andere Einstellung zählt, auch eine künftige.
MERKER = {"datenstand", "antworten_zuletzt", "wartende_bis", "selbstkontrolle", "schluessel_salz", "stapel_angelegt", "einordnung_stand", "konto_nachbewertung",
          "kontobewegungen_lauf", "kontobewegungen_gescheitert", "kontobewegungen_nachlesen", "kontobewegungen_lesefehler", "nachpruefung_beginn",
          "split_pruefstand", "kurs_faktor", "kurse_ezb_ab", "kurse_versuche_verkauft", "kurse_neu_holen", "stammdaten_versuche", "selbst_melden", "zurueckgenommene_belege", "verweise_umhaengen",
          "depot_ignoriert", "kurs_einheit", "kurs_waehrung", "kurs_herkunft"}      # diese vier nimmt frage_wieder_oeffnen zurück; ignorierte Nummern: _ignoriert
NEUES_PAPIER, NEUES_DEPOT = "ein neues Papier", "ein Depot oder die Zuordnung seiner Nummer"


def _einstellungen(c):
    aus = {k: w for k, w in c.execute("SELECT schluessel, wert FROM einstellung") if k not in MERKER}
    if "verrechnungskonten" in aus:              # null heißt ignoriert, siehe oben; ein Bankkonto ohne Nummer wirkt nur mit einer Buchung in Kraft
        aus["verrechnungskonten"] = json.dumps({k: d for k, d in sorted(json.loads(aus["verrechnungskonten"]).items())
                                                if d is not None and not depots.ohne_nummer(k)})
        if aus["verrechnungskonten"] == "{}":
            del aus["verrechnungskonten"]
    return aus


def _ignoriert(c) -> set:
    return {("depot", n) for n in depots._ignoriert(c)} | {("konto", n) for n, d in db.einstellung(c, "verrechnungskonten", {}).items()
                                                            if d is None and not depots.ohne_nummer(n)}


def _zeilen(c, sql):
    return {tuple(r) for r in c.execute(sql)}


def stand(c) -> dict:
    return {**{t: c.execute(f"SELECT coalesce(max(id), 0) FROM {t}").fetchone()[0] for t in ("buchung", "papier", "dokument", "extrakt", "stapel", "korrektur")},
            "kennungen": _zeilen(c, "SELECT typ, kennung, papier_id FROM papier_kennung"), "depots": {r["id"]: dict(r) for r in c.execute("SELECT * FROM depot")},
            "widerlegt": _widerlegte(c), "kontozeilen": set(selbst.fragen(c)),
            "zahlungen": {r[0]: tuple(r)[1:] for r in c.execute("SELECT id, konto, dieselbe, andere FROM kontobuchung")},
            "einstellungen": _einstellungen(c), "ignoriert": _ignoriert(c), "handkurse": handkurse(c),
            "kursurteile": _zeilen(c, "SELECT papier_id, datum, quelle, status FROM kurs WHERE grund = 'pruefliste'"),
            "quittiert": _zeilen(c, "SELECT depot_id, stichtag, papier_id FROM abgleich WHERE status = 'quittiert'"),
            "fassungen": _zeilen(c, "SELECT id, fassung_von FROM dokument WHERE fassung_von IS NOT NULL"),
            "bezuege": _zeilen(c, "SELECT buchung_id, dokument_id, rolle FROM beleg_bezug"),
            "offen": {i for (i,) in c.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'")},
            "buchungen": c.execute("SELECT count(*) FROM buchung").fetchone()[0]}


def handkurse(c) -> dict:
    return {(p, d): (k, w) for p, d, k, w in c.execute("SELECT papier_id, datum, kurs, waehrung FROM kurs WHERE quelle = 'hand'")}


def kurse_mit_rueckweg(c, alt) -> set:
    """{(Papier, Tag, Quelle)}: von einer eben beantworteten Frage geändert; frage_wieder_oeffnen stellt sie genau wieder her."""
    from lotwise.kurse import rueckweg
    return {t for p in c.execute("SELECT id, papier_id, daten FROM pruefpunkt WHERE art = 'kurs_unplausibel' AND status <> 'offen'").fetchall() if p["id"] in alt["offen"]
            for t in rueckweg.tage(p)}


def _widerlegte(c) -> dict:
    """{Frage: Kontonummer} der Zuordnungen, die Lotwise selbst wieder zur Frage gemacht hat (selbst_zuordnen.zuordnen)."""
    return {i: s.split(":", 1)[1].split("#", 1)[0] for i, s in c.execute(
        "SELECT id, schluessel FROM pruefpunkt WHERE unterart = 'neues_konto' AND json_extract(daten, '$.widerlegt') = 1")}


def _ohne_widerlegte(c, alt) -> tuple[dict, set]:
    """(alt ohne die Konten, die Lotwise seither selbst wieder zur Frage gemacht hat, weil ein neuer Beleg ein anderes Depot nennt; deren
    Belege). Das bringt der Beleg von selbst mit, und es geschieht nur, wenn der Nutzer dazu nichts entschieden hat."""
    konten = {n for i, n in _widerlegte(c).items() if i not in alt["widerlegt"]}
    if not konten:
        return alt, set()
    einst = dict(alt["einstellungen"])
    zu = {k: d for k, d in json.loads(einst.pop("verrechnungskonten", "{}")).items() if k not in konten}
    if zu:
        einst["verrechnungskonten"] = json.dumps(zu)
    return {**alt, "einstellungen": einst}, {d for n in konten for d in zuordnung._belege(c, n)}


def bleibt(c, alt, mit_recht) -> list[str]:
    """Was gegenüber `alt` (stand) dauerhaft anders ist, in Worten für den Menschen; leer: alles lässt sich zurücknehmen. mit_recht: der Schlüssel
    darf auch import_zuruecknehmen, und das nimmt mit, was ein neuer Import an Papieren und Depots angelegt hat."""
    neu = stand(c)
    alt, neu_entschieden = _ohne_widerlegte(c, alt)
    mit_import = mit_recht and neu["stapel"] > alt["stapel"]
    wer = {"b": alt["buchung"], "d": alt["dokument"]}

    def beantwortet(dok):          # die Verbindung hat jemand entschieden; was ein Beleg von selbst bestätigt, zählt nicht
        return any(i in alt["offen"] for (i,) in c.execute("SELECT id FROM pruefpunkt WHERE dokument_id = ? AND status <> 'offen' AND loesung <> 'von selbst'", (dok,)))

    # „der vorhandene Beleg gilt“: frage_wieder_oeffnen macht den dazugelegten Beleg wieder eigenständig, samt seinen Fassungen
    dazugelegt = {d for i, dok, daten in c.execute("SELECT id, dokument_id, daten FROM pruefpunkt WHERE loesung IN ('fassung_alt', 'auszug_neu')") if i in alt["offen"]
                  for d in (dok, *(json.loads(daten or "{}").get("mitgenommen") or []))}

    # „derselbe Vorgang, aber meine Werte bleiben“: ebenso
    behalten = {(json.loads(daten).get("behalten"), dok) for i, dok, daten in c.execute(
        "SELECT id, dokument_id, daten FROM pruefpunkt WHERE art = 'doppelt_verdacht' AND loesung = 'behalten'") if i in alt["offen"]}

    # von selbst gebuchte Kontozeile: zurückgenommen ist ihre Frage wieder offen, und korrektur_zuruecknehmen verbindet beide wieder; ebenso umgekehrt
    zeilen = {(b, d) for i, b, d, offen in c.execute("""SELECT id, coalesce(json_extract(daten, '$.selbst_zurueck'), json_extract(daten, '$.selbst.buchung')), dokument_id,
        status = 'offen' FROM pruefpunkt WHERE art = 'kapitalmassnahme' AND unterart = 'konto' AND (status = 'offen' AND json_extract(daten, '$.selbst_zurueck') IS NOT NULL
        OR status = 'erledigt' AND loesung = 'von selbst' AND json_extract(daten, '$.selbst.ersetzt') = 0)""") if bool(offen) != (i in alt["offen"])
        and c.execute("SELECT 1 FROM buchung WHERE id = ? AND quelle = 'import'", (b,)).fetchone()}

    def neu_zugeordnet(b, d, r):          # diese Verbindung stellt die Antwort auf die wieder offene Frage neu her
        return bool(neu_entschieden) and (b, d, r) in alt["bezuege"] and (d in neu_entschieden or b in alt["kontozeilen"])

    def bezuege():
        anders = [(b, d, r) for b, d, r in alt["bezuege"] ^ neu["bezuege"] if b <= wer["b"] and d <= wer["d"] and (b, d) not in behalten and not neu_zugeordnet(b, d, r)
                  and ((b, d) not in zeilen or r != "haupt")]
        return any((b, d, r) in alt["bezuege"] or r != "bestaetigung" or beantwortet(d) for b, d, r in anders)
    # von selbst angelegt (papier_selbst): kam mit einem Beleg und lässt sich zusammenführen; Zusammenführen und Trennen heben sich auf
    selbst = {p for (p,) in c.execute("SELECT papier_id FROM korrektur WHERE id > ? AND papier_id > ? AND feld = 'kennung' AND grund = ?",
                                      (alt["korrektur"], alt["papier"], papier_selbst.GRUND))}
    umgehaengt, beteiligt = papier_selbst.umgehaengt(c, alt["korrektur"]), papier_selbst.beteiligt(c, alt["korrektur"])
    platz = ",".join("?" * len(OHNE_RUECKNAHME))
    je_tag = lambda s: {(p, d, "hand") for p, d in s["handkurse"]}                       # noqa: E731
    gedeckt = kurse_mit_rueckweg(c, alt)
    pruefungen = (
        (NEUES_PAPIER, neu["papier"] - alt["papier"] > len(selbst) and not mit_import),
        (NEUES_DEPOT, neu["depots"] != alt["depots"] and not mit_import),
        ("eine Kennung an einem Papier", any((t, k, p) not in umgehaengt and p not in selbst for t, k, p in neu["kennungen"] ^ alt["kennungen"])),
        ("die Zuordnung eines Kontos oder eine andere Festlegung", neu["einstellungen"] != alt["einstellungen"]),
        ("eine ignorierte Depot- oder Kontonummer", not mit_recht and neu["ignoriert"] != alt["ignoriert"]),     # wieder öffnen braucht das Recht
        ("die Werte eines Belegs in einer vorhandenen Buchung oder ihre Verbindung mit ihm", bezuege() or c.execute(
            f"SELECT 1 FROM korrektur WHERE id > ? AND buchung_id <= ? AND feld IN ({platz}) LIMIT 1", (alt["korrektur"], alt["buchung"], *OHNE_RUECKNAHME)).fetchone()),
        ("die Antwort zu einer Einzahlung oder Auszahlung", any(neu["zahlungen"].get(i) != z for i, z in alt["zahlungen"].items())),
        ("ein Kurs von Hand", (je_tag(neu) ^ je_tag(alt)) - gedeckt),
        ("ein bestätigter oder gesperrter Kurs", {x[:3] for x in neu["kursurteile"] ^ alt["kursurteile"]} - gedeckt),
        ("eine hingenommene Abweichung von der Bank", any(p not in beteiligt for _, _, p in neu["quittiert"] ^ alt["quittiert"])),
        ("ein Beleg, der als Fassung eines anderen gilt", any(d <= wer["d"] and d not in dazugelegt for d, _ in alt["fassungen"] ^ neu["fassungen"])),
        ("neu gelesene Werte eines Belegs", c.execute("SELECT 1 FROM extrakt WHERE id > ? AND dokument_id <= ? LIMIT 1", (alt["extrakt"], wer["d"])).fetchone()),
        ("gelöschte Buchungen", neu["buchungen"] < alt["buchungen"]),
    )
    return [was for was, ja in pruefungen if ja]


def lage(c) -> tuple:
    """Woran sich ein schon geprüfter Zwischenstand wiedererkennen lässt (dieselben Schritte ergeben im echten Lauf dieselben Nummern)."""
    return (*annahme._bestandsstand(c), *c.execute("""SELECT (SELECT coalesce(max(id), 0) FROM dokument), (SELECT coalesce(max(id), 0) FROM pruefpunkt),
                                                             (SELECT count(*) FROM pruefpunkt WHERE status = 'offen')""").fetchone())


def _wartestand(c) -> tuple:
    """Alles, wovon abhängt, was ein weiterer Durchgang täte: Buchungen und Papiere, Bezüge, Zustand der Belege, offene Fragen."""
    return (lage(c), c.execute("SELECT count(*), coalesce(max(id), 0) FROM beleg_bezug").fetchone()[:],
            tuple(tuple(r) for r in c.execute("SELECT id, zustand, fassung_von FROM dokument ORDER BY id")),
            tuple(r[0] for r in c.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' ORDER BY id")))


def einmal_im_nachlauf(ruf, alt, mit_recht) -> tuple[list[str], bool]:
    """im_nachlauf, je Stand nur einmal in diesem Aufruf: Der echte Lauf kommt an denselben Ständen vorbei wie der Lauf vorher."""
    jetzt = lage(ruf.con)
    if jetzt not in ruf.geprueft:
        ruf.geprueft[jetzt] = im_nachlauf(ruf.con, alt, mit_recht)
    return ruf.geprueft[jetzt]


def im_nachlauf(con, alt, mit_recht) -> tuple[list[str], bool]:
    """Der Aufruf kann wartende Belege wieder buchbar machen; der Nachlauf entscheidet sie danach im Hintergrund. Hier laufen sie zur Probe
    in einem Sicherungspunkt, der immer verworfen wird: (was dabei Dauerhaftes entstünde, ob die Zeit für alle reichte). Wiederholt sich
    ein Stand, käme nichts Neues mehr: Dann ist alles geprüft, auch wenn ein Beleg endlos hin und her wechselt."""
    bis, war, vorgemerkt = time.monotonic() + NACHLAUF_S, con.im_vorgang, con.vorgemerkt
    con.execute("SAVEPOINT nachlauf")
    gesehen = set()
    con.im_vorgang = True                     # jeder Schreibvorgang darin ist nur ein Sicherungspunkt
    try:
        while True:
            geaendert, fertig = annahme.durchgehen(con, bis=bis)
            was = bleibt(con, alt, mit_recht)
            if was or not fertig or not geaendert:
                return was, fertig
            for haken in db.NACHBEWERTUNG:    # wie zwischen zwei Abschnitten des Nachlaufs
                haken(con)
            if (jetzt := _wartestand(con)) in gesehen:
                return was, True
            gesehen.add(jetzt)
    finally:
        con.im_vorgang, con.vorgemerkt = war, vorgemerkt
        con.execute("ROLLBACK TO nachlauf")
        con.execute("RELEASE nachlauf")

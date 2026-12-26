"""Alle Kontoauszüge nachlesen (Regelfassung 21): danach stehen Texte, Gegenparteien und Gegenkonten da wie frisch eingelesen;
Buchungen, Bestätigungen, Prüfliste und die Angaben des Nutzers bleiben Zeile für Zeile gleich. Abbruch und Neustart, kaputte
Dateien, ausgeblendete Konten, Status, Log. Der „alte Leser“ hier liest wie der frühere: ohne Texte privater Zeilen."""
import copy
import io
import logging
import shutil
import zipfile

import pytest

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, bewegungen, buchen_aus_extrakt, datei_gesamt, depots, einordnung, nachpruefung, nachtragen, offen
from lotwise.lesen import leser_kontoauszug as leser
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb
from tests.zweiter_durchlauf import inhalt, zweiter_durchlauf  # noqa: F401  (jede Neuprüfung hier auch ein zweites Mal)

UNBERUEHRT = ("buchung", "beleg_bezug", "pruefpunkt", "korrektur", "beleg_schluessel", "dokument", "bestand_bank", "papier", "depot")


def _alt_lesen(daten):
    g = copy.deepcopy(kb._lesen(daten))
    e = g.get("extrakt")
    if e and e.get("belegart") == "kontoauszug":
        e["leser_version"] = "2026.12.1"
        for u in e["konto_umsaetze"]:
            if u["kategorie"] in leser.PRIVAT:
                u["text"] = None
                u.pop("gegenpartei")
    return g


class Leser:
    """Zählt je Datei, wie oft gelesen wurde; kaputt: Inhalte, die immer scheitern; halt: Abbruch beim n-ten Aufruf."""
    def __init__(self, kaputt=(), halt=None):
        self.kaputt, self.halt, self.aufrufe = set(kaputt), halt, []

    def __call__(self, daten):
        if self.halt is not None and len(self.aufrufe) == self.halt:
            raise KeyboardInterrupt
        self.aufrufe.append(daten)
        return {"zustand": "fehler", "grund": "zeitlimit"} if daten in self.kaputt else kb._lesen(daten)

    @property
    def erfolgreich(self):
        return [d for d in self.aufrufe if d not in self.kaputt]


def _zeilen(con):
    return sorted(tuple(r) for r in con.execute("""SELECT k.nummer, k.waehrung, b.buchungstag, b.betrag_kw, b.saldo_kw, b.vorgang, b.text,
        b.gegenpartei, b.gegen_konto, b.suchtext FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto"""))


def _tabellen(con):
    return {t: [tuple(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY 1, 2")] for t in UNBERUEHRT}


def _pdf(con, tmp, dok):
    return (tmp / "belege" / con.execute("SELECT pfad FROM dokument WHERE id = ?", (dok,)).fetchone()[0]).read_bytes()


@pytest.fixture
def alt(tmp_path):
    """Stand nach dem Update: mit dem alten Leser eingelesen, Bewegungen erfasst, Regelfassung 20."""
    con = m.leer(tmp_path / "depot.sqlite")
    erw = kb.einrichten(con, tmp_path / "belege", lesen=_alt_lesen)
    con.execute("UPDATE einstellung SET wert = '20' WHERE schluessel = 'regeln_fassung'")
    con.commit()
    yield con, erw, tmp_path
    con.close()


def _nachlesen(con, tmp, lesen, **kw):
    nachpruefung.lauf(con)
    return nachtragen.nachlesen(con, tmp / "belege", lesen=lesen, **kw)


def test_texte_wie_frisch_gelesen_und_sonst_bleibt_alles(alt, tmp_path_factory):
    con, erw, tmp = alt
    frisch = m.leer(tmp_path_factory.mktemp("frisch") / "f.sqlite")
    kb.einrichten(frisch, tmp / "belege")
    assert not {t for z in _zeilen(con) for t in z[7:9]} - {None} and _zeilen(con) != _zeilen(frisch)
    hand, notiz = [r[0] for r in con.execute("SELECT id FROM kontobewegung WHERE wertpapier = 0 ORDER BY id LIMIT 2")]
    db.schreibe(con, lambda c: (c.execute("UPDATE kontobewegung SET art = 'zins', art_quelle = 'hand' WHERE id = ?", (hand,)),
                                c.execute("UPDATE kontobewegung SET notiz = 'meine Notiz' WHERE id = ?", (notiz,))))
    ids, vorher = [r[0] for r in con.execute("SELECT id FROM kontobewegung ORDER BY id")], _tabellen(con)
    lesen = Leser()
    assert nachtragen.nachlesen(con, tmp / "belege", lesen=lesen) is None and not lesen.aufrufe          # nicht angestoßen
    aus = _nachlesen(con, tmp, lesen)
    assert aus["fehler"] == 0 and aus["fertig"] == aus["gesamt"] == len(lesen.aufrufe) > 10
    assert _zeilen(con) == _zeilen(frisch)
    assert _tabellen(con) == vorher                                              # keine Frage, keine Buchung, kein Bezug anders
    fragen = _fragen(con)
    db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))
    assert _fragen(con) == fragen == _fragen(frisch)                             # auch nicht nach der vollen Selbstkontrolle
    assert (db.einstellung(con, "nachpruefung") or {})["fragen_neu"] == 0
    assert [r[0] for r in con.execute("SELECT id FROM kontobewegung ORDER BY id")] == ids
    assert tuple(con.execute("SELECT art, art_quelle FROM kontobewegung WHERE id = ?", (hand,)).fetchone()) == ("zins", "hand")
    assert con.execute("SELECT notiz FROM kontobewegung WHERE id = ?", (notiz,)).fetchone()[0] == "meine Notiz"
    assert nachtragen.status(con) is None and len(list((tmp / "sicherung").glob("vor-kontobewegungen-*.sqlite"))) == 1
    stand = db.datenstand(con)
    nachpruefung.lauf(con)
    assert nachtragen.nachlesen(con, tmp / "belege", lesen=lesen) is None and db.datenstand(con) == stand
    frisch.close()


def test_nachtragen_und_nachlesen_ein_zweites_mal_aendern_nichts(alt):
    """Zurück auf ein älteres Image und wieder vor: Beide Hintergrundläufe werden noch einmal angestoßen und finden nichts zu tun."""
    con, _, tmp = alt
    _nachlesen(con, tmp, Leser())
    vorher = inhalt(con)
    con.execute("UPDATE einstellung SET wert = '19' WHERE schluessel = 'regeln_fassung'")
    nachpruefung.lauf(con)
    assert nachtragen.faellig(con)
    nachtragen.lauf(con)
    lesen = Leser()
    assert nachtragen.nachlesen(con, tmp / "belege", lesen=lesen) is None and not lesen.aufrufe
    assert inhalt(con) == vorher and nachtragen.status(con) is None


def test_vor_dem_nachlesen_bestaetigt_wird_danach_neu_vorgeschlagen(alt):
    """Ohne Texte sieht jede Umbuchung wie eine Zahlung aus. Wer in der ersten halben Stunde alles bestätigt, bekommt die erkannten
    Umbuchungen noch einmal vorgelegt; die übrigen Bestätigungen bleiben."""
    con, erw, tmp = alt
    depots.konto_zuordnen(con, kb.KONTEN["05"][0], "eigen")
    ids = [r[0] for r in con.execute("SELECT id FROM kontobewegung WHERE art_quelle = 'vorschlag'")]
    db.schreibe(con, lambda c: einordnung.bestaetigen(c, ids))
    _nachlesen(con, tmp, Leser())
    zeilen = [dict(r) for r in con.execute("SELECT art, art_quelle, bestaetigt_als, gegen_konto FROM kontobewegung WHERE id IN (%s)" % ",".join(map(str, ids)))]
    um = [z for z in zeilen if z["gegen_konto"]]
    assert len(um) > 5 and {(z["art"], z["art_quelle"]) for z in um} == {("umbuchung", "vorschlag")}
    assert {z["bestaetigt_als"] for z in um} == {"einzahlung", "auszahlung"}
    assert {z["art_quelle"] for z in zeilen if z["art"] != "umbuchung"} == {"bestaetigt"}


def test_nach_dem_gesamtexport_kommen_die_texte_mit_den_belegen(alt, tmp_path_factory):
    """Wiederherstellen in ein leeres Konto: erst der Gesamtexport mit altem Lesestand, viel später das ZIP der Belege. Ohne Dateien wartet das
    Nachlesen, ohne Versuche zu verbrauchen; sind sie da, holt es alle Texte nach."""
    con, erw, tmp = alt
    ordner = tmp_path_factory.mktemp("neu")
    ziel = db.oeffnen(ordner / "depot.sqlite")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    lesen = Leser()
    nachpruefung.lauf(ziel)
    nachtragen.lauf(ziel)
    for _ in range(5):
        nachtragen.nachlesen(ziel, ordner / "belege", lesen=lesen)
    st = nachtragen.status(ziel)
    assert not lesen.aufrufe and not st["laeuft"] and st["fehler"] == st["gesamt"] > 10
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        for i, pfad in enumerate(sorted((tmp / "belege").rglob("*.pdf"))):
            z.writestr(f"{i}.pdf", pfad.read_bytes())
    datei_gesamt.belege_einspielen(ziel, puffer.getvalue(), ordner / "belege", lesen=kb._lesen)
    for _ in range(3):
        nachtragen.nachlesen(ziel, ordner / "belege", lesen=lesen)
    assert nachtragen.status(ziel) is None and len(lesen.aufrufe) == len(set(lesen.aufrufe)) == st["gesamt"]
    frisch = m.leer(ordner / "frisch.sqlite")
    kb.einrichten(frisch, ordner / "f")
    assert _zeilen(ziel) == _zeilen(frisch)
    ziel.close()
    frisch.close()


def test_zurueckgespielte_sicherung_liest_wiedergefundene_dateien(alt):
    """Eine Sicherung von einem Stand, an dem die Datei fehlte: sobald sie wieder da liegt, wird sie gelesen, ohne neuen Anstoß."""
    con, erw, tmp = alt
    pfad = tmp / "belege" / con.execute("SELECT pfad FROM dokument WHERE id = ?", (erw["dokumente"]["g01"],)).fetchone()[0]
    daten = pfad.read_bytes()
    pfad.unlink()
    _nachlesen(con, tmp, Leser())
    assert nachtragen.status(con)["fehler"] == 1 and nachtragen.nachlesen(con, tmp / "belege", lesen=Leser()) is None
    con.close()
    shutil.copy(tmp / "depot.sqlite", tmp / "zurueck.sqlite")
    con = db.oeffnen(tmp / "zurueck.sqlite")
    pfad.write_bytes(daten)
    lesen = Leser()
    assert nachtragen.nachlesen(con, tmp / "belege", lesen=lesen)["fehler"] == 0
    assert lesen.aufrufe == [daten] and nachtragen.status(con) is None and "Lohn Januar" in " ".join(z[6] or "" for z in _zeilen(con))
    con.close()


def _fragen(con):
    """Alle offenen Punkte nach der vollen Selbstkontrolle (sie läuft sonst höchstens stündlich)."""
    db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))
    return sorted(tuple(r) for r in con.execute("SELECT art, unterart, schluessel, text FROM pruefpunkt WHERE status = 'offen'"))


def _zweite_fassung(con, tmp, erw, name, lesen):
    """Derselbe Auszug als andere Datei (ein Kommentar hinter dem Ende des PDF ändert nur die Bytes)."""
    [z] = annahme.einreichen(con, [("zweite.pdf", _pdf(con, tmp, erw["dokumente"][name]) + b"\n% zweite")], tmp / "belege", lesen=lesen)["dateien"]
    return z


@pytest.mark.parametrize("wann", ["vorher", "mittendrin", "danach"])
def test_zweite_fassung_bleibt_ohne_frage(alt, wann):
    """Eine inhaltsgleiche zweite Fassung unterscheidet sich höchstens in den neu gelesenen Texten: nie eine Frage, egal ob sie vor, während
    oder nach dem Nachlesen kommt."""
    con, erw, tmp = alt
    vorher = _fragen(con)
    if wann == "vorher":
        z = _zweite_fassung(con, tmp, erw, "g01", _alt_lesen)
    if wann != "mittendrin":
        _nachlesen(con, tmp, Leser())
    if wann != "vorher":
        z = _zweite_fassung(con, tmp, erw, "g01", kb._lesen)
    assert z["ergebnis"] == "weitere_fassung"
    if wann == "mittendrin":
        _nachlesen(con, tmp, Leser())
    assert _fragen(con) == vorher
    assert con.execute("SELECT fassung_von FROM dokument WHERE id = ?", (z["dokument_id"],)).fetchone()[0] == erw["dokumente"]["g01"]


def test_schluessel_eines_weiteren_belegs_bleibt_gueltig(alt):
    """Hat der Nutzer „anderer Beleg“ entschieden, hängt das am Hash der Werte; er ist vor und nach dem Nachlesen derselbe."""
    con, erw, tmp = alt
    daten = _pdf(con, tmp, erw["dokumente"]["g01"])
    frueher, heute = _alt_lesen(daten)["extrakt"], kb._lesen(daten)["extrakt"]
    assert frueher["konto_umsaetze"] != heute["konto_umsaetze"]
    assert buchen_aus_extrakt.eigene_schluessel(con, frueher) == buchen_aus_extrakt.eigene_schluessel(con, heute)
    heute["konto_umsaetze"][0]["betrag"] = "0.01"                                # ein anderer Wert bleibt ein Unterschied
    assert buchen_aus_extrakt.eigene_schluessel(con, frueher) != buchen_aus_extrakt.eigene_schluessel(con, heute)


def test_was_der_heutige_leser_sonst_anders_liest_aendert_nichts(alt):
    """Liest der heutige Leser eine Wertpapierzeile anders oder eine Zeile mehr, übernimmt das Nachlesen davon nichts: nur Texte
    und Gegenparteien privater Zeilen, die nach Tag, Valuta und Betrag dieselben sind."""
    con, erw, tmp = alt
    vorher = _tabellen(con)

    def anders(daten):
        g = kb._lesen(daten)
        us = g["extrakt"]["konto_umsaetze"]
        g["extrakt"]["urteil"], g["extrakt"]["gruende"] = "pruefen", ["unbekannter Vorgang: X"]
        for u in us:
            if u["kategorie"] not in leser.PRIVAT:
                u.update(kategorie="verkauf", depot_nummer="999 8888888 01", belegnummer="7777777", text="ganz anders")
        privat = [u for u in us if u["kategorie"] in leser.PRIVAT]
        if privat:
            privat[-1]["betrag"] = "0.01"                                        # diese Zeile ist nicht dieselbe
        return g
    _nachlesen(con, tmp, anders)
    assert _tabellen(con) == vorher
    texte = " ".join(z[6] or "" for z in _zeilen(con))
    assert "ganz anders" not in texte and "Lohn Januar" in texte                 # g01: drei private Zeilen, die letzte passt nicht
    dok = erw["dokumente"]["g01"]
    assert [r[0] is None for r in con.execute("""SELECT b.text FROM kontobewegung b JOIN kontobewegung_fundstelle f ON f.bewegung_id = b.id
                                                 WHERE f.dokument_id = ? ORDER BY f.position""", (dok,))] == [False, False, True]
    assert nachtragen.status(con) is None


def test_abbruch_und_neustart_liest_nichts_zweimal(alt):
    con, erw, tmp = alt
    erster = Leser(halt=6)
    with pytest.raises(KeyboardInterrupt):
        _nachlesen(con, tmp, erster)
    st = nachtragen.status(con)
    assert st["schritt"] == "nachlesen" and st["laeuft"] and st["fertig"] == 6 < st["gesamt"] and st["fehler"] == 0
    con.close()
    con = db.oeffnen(tmp / "depot.sqlite")                                       # Neustart
    zweiter = Leser()
    aus = nachtragen.nachlesen(con, tmp / "belege", lesen=zweiter)
    assert len(set(erster.aufrufe) & set(zweiter.aufrufe)) == 0
    assert len(erster.aufrufe) + len(zweiter.aufrufe) == aus["gesamt"] == aus["fertig"]
    assert len(list((tmp / "sicherung").glob("vor-kontobewegungen-*.sqlite"))) == 1
    con.close()


def test_zeitbudget_je_aufruf(alt):
    """Der Zeitplan gibt dem Nachlesen je Minute ein Zeitbudget, damit andere Konten und wartende Belege drankommen."""
    con, erw, tmp = alt
    lesen, laeufe = Leser(), 0
    nachpruefung.lauf(con)
    while nachtragen.nachlesen(con, tmp / "belege", lesen=lesen, budget=0) is not None:
        laeufe += 1
        assert len(lesen.aufrufe) == laeufe
    assert laeufe == len(set(lesen.aufrufe)) > 10 and nachtragen.status(con) is None


def test_kaputte_und_fehlende_datei_hoechstens_dreimal(alt):
    con, erw, tmp = alt
    kaputt = _pdf(con, tmp, erw["dokumente"]["e13"])
    (tmp / "belege" / con.execute("SELECT pfad FROM dokument WHERE id = ?", (erw["dokumente"]["e11"],)).fetchone()[0]).unlink()
    vorher, lesen = _tabellen(con), Leser(kaputt=[kaputt])
    nachpruefung.lauf(con)
    for _ in range(6):
        nachtragen.nachlesen(con, tmp / "belege", lesen=lesen)
    assert lesen.aufrufe.count(kaputt) == nachtragen.VERSUCHE and len(lesen.erfolgreich) == len(set(lesen.erfolgreich))
    st = nachtragen.status(con)
    assert not st["laeuft"] and st["fehler"] == 2 and st["fertig"] == st["gesamt"] - 2 == len(lesen.erfolgreich)
    assert _tabellen(con) == vorher                                              # der bisherige Stand der beiden bleibt
    assert con.execute("SELECT count(*) FROM kontobewegung_fundstelle WHERE dokument_id = ?", (erw["dokumente"]["e13"],)).fetchone()[0] == 1


def test_ausgeblendetes_konto_wird_erst_nach_dem_einblenden_gelesen(alt):
    con, erw, tmp = alt
    giro = con.execute("SELECT id FROM bankkonto WHERE nummer = '999999905'").fetchone()[0]
    db.schreibe(con, lambda c: bewegungen.ausblenden(c, giro))
    eigene = {_pdf(con, tmp, erw["dokumente"][n]) for n in ("g01", "g02")}
    lesen = Leser()
    _nachlesen(con, tmp, lesen)
    assert not eigene & set(lesen.aufrufe)
    assert "Lohn" not in " ".join(r[0] for r in con.execute("SELECT daten FROM extrakt"))
    db.schreibe(con, lambda c: bewegungen.einblenden(c, giro))
    danach = Leser()
    aus = nachtragen.nachlesen(con, tmp / "belege", lesen=danach)
    assert set(danach.aufrufe) == eigene and aus["fehler"] == 0
    assert {r[0] for r in con.execute("SELECT gegenpartei FROM kontobewegung WHERE konto = ?", (giro,))} == {*erw["gegenparteien"], kb.INHABER}
    assert not nachtragen.status(con)


def test_ausblenden_waehrend_des_laufs(alt):
    con, erw, tmp = alt
    giro = con.execute("SELECT id FROM bankkonto WHERE nummer = '999999905'").fetchone()[0]
    zaehler = Leser()

    def lesen(daten):
        if not zaehler.aufrufe:
            db.schreibe(con, lambda c: bewegungen.ausblenden(c, giro))
        return zaehler(daten)
    _nachlesen(con, tmp, lesen)
    assert not {_pdf(con, tmp, erw["dokumente"][n]) for n in ("g01", "g02")} & set(zaehler.aufrufe)
    assert con.execute("SELECT count(*) FROM kontobewegung WHERE konto = ?", (giro,)).fetchone()[0] == 0


def test_neuer_upload_braucht_kein_nachlesen(alt):
    con, erw, tmp = alt
    g03 = kb.Auszug("g03", "05", "2025-03-01", "2025-03-31", "3", [kb.Zeile("2025-03-03", "3210.00", ["Lohn"], "SEPA Gutschrift")],
                    alt=next(x for x in erw["plan"] if x.name == "g02").neu).pdf()
    annahme.einreichen(con, [("g03.pdf", g03)], tmp / "belege", lesen=kb._lesen)
    lesen = Leser()
    _nachlesen(con, tmp, lesen)
    assert g03 not in lesen.aufrufe


def test_status_log_und_export_ohne_texte(alt, caplog):
    con, erw, tmp = alt
    caplog.set_level(logging.DEBUG)
    echt, staende = Leser(kaputt=[_pdf(con, tmp, erw["dokumente"]["g01"])]), []

    def lesen(daten):
        staende.append(nachtragen.status(con))
        return echt(daten)
    _nachlesen(con, tmp, lesen)
    fertig = [s["fertig"] for s in staende]
    assert fertig == sorted(fertig) and fertig[0] == 0 and all(set(s) == {"schritt", "fertig", "gesamt", "fehler", "laeuft"} for s in staende)
    alles = "\n".join(r.getMessage() for r in caplog.records) + str(staende)
    assert "nachlesen" in alles
    for wert in (*erw["gegenparteien"], *erw["texte"], *erw["iban"].values(), "9999999", "3210", "Erika", "Mustermann", ".pdf"):
        assert wert not in alles, wert
    from lotwise.ausgabe import export_gesamt
    schluessel = {r[0] for r in con.execute("SELECT schluessel FROM einstellung WHERE schluessel LIKE 'kontobewegungen%'")}
    assert schluessel and schluessel <= set(export_gesamt.BETRIEB)

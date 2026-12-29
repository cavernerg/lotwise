"""Jeder Export der App lässt sich in dieselbe Version wieder einspielen: jede Einstellung, die der Code schreibt, ist beim
Einspielen bekannt, und ein Bestand mit allen heute vorkommenden Einstellungen kommt unverändert zurück. Nur erfundene Daten."""
import ast
import importlib
import json
import re
from pathlib import Path

import pytest

import lotwise
from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, antworten, datei_gesamt, depots, nachpruefung, zuordnung
from lotwise.kern import buchen
from lotwise.kern.buchen import Regelverstoss
from lotwise.kurse import indizes, quellen
from lotwise.meldungen import db as mdb, melder  # noqa: F401  (wie in der App zuerst: die Auslöser melden sich bei ihm an)
from tests import test_einlesen_erstattung_ohne_papier as eo, test_einlesen_muster as em, test_import_stapel as ts
from tests.muster import depot as m
from tests.test_kurse_quellen import HEUTE, Netz, Schlaf, chart

WURZEL = Path(lotwise.__file__).parent
SETZER = ("_einstellung", "_setze_einstellung")       # Hilfsfunktionen (c, schluessel, wert)
VARIABEL = {"einlesen/annahme.py", "einlesen/depots.py", "einlesen/datei_gesamt.py",   # die Setzer selbst und das Einspielen
            "kurse/festlegung.py", "web/routen_einstellungen.py", "einlesen/nachpruefung.py"}                  # Schleifen: unten von Hand genannt
# Einstellungen in meldungen.sqlite: eigene Datenbank, nicht im Gesamtexport; ihr Weg zurück ist die Sicherung
# (tests/test_betrieb_wiederherstellen.py und tests/test_meldungen_zurueckgespielt.py gehen ihn mit genau diesen Schlüsseln).
MELDUNGEN_BETRIEB = {"herkunft", "datenstand", "regeln_fassung", "neuer_grundstand", "kurse_tag_abweichend", "regel_geloescht", "selbst_gemeldet"}
MELDUNGEN_VARIABEL = {"meldungen/db.py", "web/routen_meldungen.py"}   # der Setzer selbst; die Route nimmt nur, was der Nutzer sieht


def _konstante(wert):
    """`bank.FAKTOR`: die Konstante des Moduls dieses Namens; None, wenn sie nicht eindeutig ist."""
    funde = {getattr(importlib.import_module("lotwise." + d.relative_to(WURZEL).as_posix()[:-3].replace("/", ".")), wert.attr, None)
             for d in WURZEL.rglob(getattr(wert.value, "id", "-") + ".py")} - {None}
    return funde.pop() if len(funde) == 1 and all(isinstance(x, str) for x in funde) else None


def _geschriebene():
    """Alle Schlüssel, die der Code in die Einstellungen eines Kontos schreibt: aus dem SQL-Text oder dem ersten Wert dahinter.
    Zweimal (Schlüssel, Dateien mit nicht erkennbarem Schlüssel): für depot.sqlite und für meldungen.sqlite. Zu dieser zählt nur,
    was über ihren Setzer geht oder in ihrer eigenen Datei steht; SQL irgendwo sonst gilt als Einstellung des Depots."""
    depot = {"datenstand", "verbrauchsfolge", "regeln_fassung", "nachpruefung"}, set()
    meldungen = set(), set()
    for datei in WURZEL.rglob("*.py"):
        rel = datei.relative_to(WURZEL).as_posix()
        if rel in ("konten.py", "betrieb/version.py"):   # eigene Datenbank der Konten
            continue
        modul = importlib.import_module("lotwise." + rel[:-3].replace("/", ".")) if rel != "__main__.py" else None
        for k in ast.walk(ast.parse(datei.read_text(encoding="utf-8"))):
            if not isinstance(k, ast.Call) or not k.args:
                continue
            name = getattr(k.func, "attr", getattr(k.func, "id", ""))
            aus, unklar = meldungen if name == mdb.setze_einstellung.__name__ or rel == "meldungen/db.py" else depot
            sql = k.args[0].value if isinstance(k.args[0], ast.Constant) and isinstance(k.args[0].value, str) else ""
            if name in (*SETZER, mdb.setze_einstellung.__name__):
                wert = k.args[1]
            elif re.search(r"(INTO|UPDATE) einstellung\b", sql):
                fest = re.search(r"VALUES \('(\w+)'|schluessel = '(\w+)'", sql)
                if fest:
                    aus.add(fest.group(1) or fest.group(2))
                    continue
                wert = k.args[1].elts[0]
            else:
                continue
            if isinstance(wert, ast.Constant):
                aus.add(wert.value)
            elif isinstance(wert, ast.Name) and isinstance(getattr(modul, wert.id, None), str):
                aus.add(getattr(modul, wert.id))
            elif isinstance(wert, ast.Attribute) and (fremd := _konstante(wert)):
                aus.add(fremd)
            else:
                unklar.add(rel)
    return depot, meldungen


def test_jede_geschriebene_einstellung_ist_beim_einspielen_bekannt():
    geschrieben, unklar = _geschriebene()[0]
    assert {"kurse_versuche_verkauft", "kurse_neu_holen", "kurs_herkunft", "erstattung_depot", "index_standard", "stapel_angelegt"} <= geschrieben
    assert unklar <= VARIABEL, "Schlüssel nicht erkennbar: hier und in _geschriebene ergänzen"
    assert geschrieben - set(export_gesamt.BETRIEB) - set(datei_gesamt.EINSTELLUNGEN) == set()


def test_jede_geschriebene_einstellung_der_meldungen_ist_fuer_ihren_rueckweg_bekannt():
    geschrieben, unklar = _geschriebene()[1]
    assert unklar <= MELDUNGEN_VARIABEL, "Schlüssel nicht erkennbar: als festen Text schreiben"
    assert geschrieben == MELDUNGEN_BETRIEB, "neuer Betriebswert: hier und in den Tests zum Zurückspielen ergänzen"
    assert not MELDUNGEN_BETRIEB & set(mdb.VORGABEN)


def test_kurse_tagsueber_stehen_nie_im_gesamtexport(tmp_path):
    """Letzter Kurs, Börsenplatz und die Bestätigung der Bedingungen liegen in den Datenbanken der Meldungen und der Anmeldung."""
    con = em.leer(tmp_path / "q.sqlite", papiere=())
    assert not {"kurs_tag", "quellplatz", "zustimmung"} & set(export_gesamt.tabellen(con))
    assert not [k for k in _geschriebene()[0][0] if k.startswith("kurse_tag")]


def _bestand(tmp_path):
    """Ein Konto, in dem jede Einstellung über den Weg entstanden ist, der sie auch in der App schreibt."""
    con = em.leer(tmp_path / "quelle.sqlite", papiere=())
    con.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zweit', 'Zweitdepot', ?)", ('["999999999902"]',))
    for i, name in ((1, "Gehalten"), (2, "Verkauft")):
        m.papier(con, f"ZZ00AAAA000{i}", name, pid=i, kursquelle="yahoo", symbol=f"S{i}.DE")
        m.roh(con, "kauf", "2026-01-05", papier_id=i, stueck_e6=10 * 10**6, netto_ct=10000)
    m.roh(con, "verkauf", "2026-02-05", papier_id=2, stueck_e6=10 * 10**6, netto_ct=11000)
    indizes.einrichten(con)
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    db.schreibe(con, lambda c: depots._setze_einstellung(c, "depot_ignoriert", ["999999999977"]))
    db.schreibe(con, lambda c: c.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('muster', 'false')"))
    annahme.einreichen(con, [("a.pdf", em.datei(eo._auszug(["2026-05-10", "2026-05-12"])))], tmp_path / "b", lesen=em.lesen)
    frage = eo._frage(con)[0]
    zeile = json.loads(frage["daten"])["zeilen"][0]
    antworten.antworten(con, frage["id"], "depot_zu", {"depot": "zweit", "zeilen": [[zeile["dokument_id"], zeile["position"]]]})
    antworten.antworten(con, frage["id"], "ignorieren")
    # eine zurückgenommene Buchung, deren Depotnummer danach freigegeben ist: bis zur Antwort nur gemerkt
    annahme.einreichen(con, [("b.pdf", em.datei(em.abrechnung(isin="ZZ00AAAA0001", depot="02", beleg="7400511")))], tmp_path / "b", lesen=em.lesen)
    buchen.ausser_kraft(con, con.execute("SELECT max(buchung_id) FROM beleg_bezug WHERE rolle = 'haupt'").fetchone()[0], "doppelt erfasst")
    # ebenso ein Storno von Hand auf eine Buchung aus einem Beleg derselben Nummer
    annahme.einreichen(con, [("c.pdf", em.datei(em.abrechnung(isin="ZZ00AAAA0001", depot="02", beleg="7400512", datum="2026-03-19", stueck="6", kurs="7.35")))], tmp_path / "b", lesen=em.lesen)
    b = buchen.als_api(con, con.execute("SELECT max(buchung_id) FROM beleg_bezug WHERE rolle = 'haupt'").fetchone()[0])
    buchen.anlegen(con, {**{k: b[k] for k in ("art", "depot", "isin", "stueck", "brutto", "gebuehren", "netto")}, "datum": "2026-03-20", "storno_von": b["id"], "quelle": "hand"})
    zuordnung.aendern(con, depots._kennung("depot", "999999999902"), zuordnung.FREI)
    indizes.eigener(con, "ZZ00FOND0001", {"symbol": "EIG.DE", "name": "Eigener Fonds", "waehrung": "EUR"})
    ts.nimm(con, "Datum;Art;ISIN;Stück;Betrag;Depot;Papiername\n2026-03-02;kauf;ZZ00NEUE0012;5;100;Drittdepot;Neue Muster AG\n")
    reihe = [("2026-02-04", 10.0), ("2026-02-05", 10.1)]
    quellen.lauf(con, Netz({s: chart(s, reihe) for s in ("S1.DE", "S2.DE", "EUNL.DE", "EIG.DE")}), schlafen=Schlaf(), heute=HEUTE)
    for unterart, antwort, daten in (("einheitenwechsel", "prozent", {"tag": "2026-02-05"}), ("waehrungswechsel", "waehrung_alt", {"tag": "2026-02-05", "kurs": 10.1, "waehrung": "USD"})):
        nr = con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kurs_unplausibel', ?, ?, 1, 'Frage zu Kursen', ?)",
                         (unterart, f"kurs_unplausibel:{unterart}:1", json.dumps(daten))).lastrowid
        antworten.antworten(con, nr, antwort)
    nachpruefung.lauf(con)
    db.schreibe(con, quellen.historie_neu_holen)           # Schritt der Fassung 10, hier für das verkaufte Papier
    return con


def _inhalt(con):
    aus = {t: sorted((tuple(r) for r in con.execute(f'SELECT * FROM "{t}"')), key=repr) for t in export_gesamt.tabellen(con)}
    aus["einstellung"] = sorted((r[0], json.loads(r[1])) for r in con.execute("SELECT schluessel, wert FROM einstellung")
                                if r[0] not in (*export_gesamt.BETRIEB, "datenstand"))
    return aus


def test_bestand_mit_allen_einstellungen_kommt_unveraendert_zurueck(tmp_path):
    con = _bestand(tmp_path)
    vorhanden = {r[0] for r in con.execute("SELECT schluessel FROM einstellung")}
    assert set(datei_gesamt.EINSTELLUNGEN) <= vorhanden, "neue Einstellung: in _bestand auf ihrem Weg entstehen lassen"
    assert db.einstellung(con, "kurse_versuche_verkauft") == {"2": 1} and db.einstellung(con, "kurse_neu_holen") == {"2": 0}
    assert set(db.einstellung(con, "kurs_herkunft")) >= {"1", "2"}
    ziel = db.oeffnen(tmp_path / "ziel.sqlite")
    indizes.einrichten(ziel)                             # wie ein frisch angelegtes Konto
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    vorher, nachher = _inhalt(con), _inhalt(ziel)
    assert {t: v for t, v in nachher.items() if v != vorher[t]} == {}
    assert len(vorher["pruefpunkt"]) and any(r for r in con.execute("SELECT 1 FROM pruefpunkt WHERE status <> 'offen'"))


@pytest.mark.parametrize("wert", ['["x"]', '{"1": "eigen"}', '{"1:0": 5}', '{"1:0": ""}', '{"a:b": "eigen"}'])
def test_erstattung_depot_in_falscher_form_wird_abgelehnt(tmp_path, wert):
    con = em.leer(tmp_path / "q.sqlite", papiere=())
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('erstattung_depot', ?)", (wert,))
    with pytest.raises(Regelverstoss):
        datei_gesamt.einspielen(db.oeffnen(tmp_path / "z.sqlite"), b"".join(export_gesamt.strom(con)))


@pytest.mark.parametrize("name, wert", [("zurueckgenommene_belege", '{"1": 5}'), ("zurueckgenommene_belege", '{"1:0": "x"}'), ("zurueckgenommene_belege", '{"1:0": true}'), ("verweise_umhaengen", '{"1:0": "x"}'), ("kurs_einheit", '{"1": [["2026-02-05", 7]]}'), ("kurs_einheit", '{"1": [["2025-13-45", 1]]}'), ("kurs_einheit", '{"x": []}'), ("kurs_einheit", '[1]'),
                                        ("kurs_waehrung", '{"1": {"USD": 5}}'), ("kurs_waehrung", '{"1": "USD"}')])
def test_festlegungen_in_falscher_form_werden_abgelehnt(tmp_path, name, wert):
    con = em.leer(tmp_path / "q.sqlite", papiere=())
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?)", (name, wert))
    with pytest.raises(Regelverstoss):
        datei_gesamt.einspielen(db.oeffnen(tmp_path / "z.sqlite"), b"".join(export_gesamt.strom(con)))


def test_viele_belege_kommen_in_teilen_die_sich_einspielen_lassen(tmp_path, monkeypatch):
    """Zusammen größer als die Grenze beim Einspielen: mehrere ZIPs, jedes darunter, zusammen vollständig."""
    import hashlib
    from lotwise.ausgabe import export_belege
    monkeypatch.setattr(datei_gesamt, "MAX_BYTES", 60_000)
    monkeypatch.setattr(export_belege, "TEIL_BYTES", 50_000)
    con, ordner = em.leer(tmp_path / "q.sqlite", papiere=()), tmp_path / "belege"
    inhalte = [b"%PDF-" + bytes([i]) * 9_000 for i in range(23)]
    for d in inhalte:
        sha = hashlib.sha256(d).hexdigest()
        (ordner / sha[:2]).mkdir(parents=True, exist_ok=True)
        (ordner / sha[:2] / f"{sha}.pdf").write_bytes(d)
        con.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle) VALUES (?, 'x.pdf', ?, 'upload')", (sha, f"{sha[:2]}/{sha}.pdf"))
    ziel, neu = db.oeffnen(tmp_path / "z.sqlite"), tmp_path / "neu"
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    n = len(export_belege.teile(con, ordner))
    assert n == 5
    for i in range(1, n + 1):
        datei_gesamt.belege_einspielen(ziel, b"".join(export_belege.strom(con, ordner, teil=i)), neu,
                                       lesen=lambda d: {"zustand": "gelesen"})
    assert sorted(p.read_bytes() for p in neu.rglob("*.pdf")) == sorted(inhalte)


def test_ein_teil_bleibt_unter_allen_grenzen_des_einspielens():
    from lotwise.ausgabe import export_belege
    from lotwise.einlesen import datei_gemeinsam
    from lotwise.web import schutz
    assert export_belege.TEIL_BYTES + 2**20 < min(datei_gesamt.MAX_BYTES, schutz.GRENZE_MULTIPART, datei_gemeinsam.MAX_ENTPACKT)
    assert export_belege.TEIL_DATEIEN < datei_gemeinsam.MAX_ZIP_DATEIEN and annahme.MAX_BYTES < export_belege.TEIL_BYTES


@pytest.mark.parametrize("wieder_beantwortet", [False, True])
def test_export_zwischen_ruecknahme_und_abruf_verliert_keine_kurse(tmp_path, wieder_beantwortet):
    """Die Vormerkung selbst wird nicht exportiert; beim Einspielen entsteht sie aus den Fragen neu."""
    con = em.leer(tmp_path / "q.sqlite", papiere=())
    m.papier(con, "ZZ00AAAA0001", pid=1, kursquelle="yahoo", symbol="AAAA.DE")
    m.papier(con, "ZZ00AAAA0002", pid=2, kursquelle="yahoo", symbol="BBBB.DE")
    for pid in (1, 2):
        m.roh(con, "kauf", "2026-01-05", papier_id=pid, stueck_e6=10**6, netto_ct=1000)
        con.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, roh, waehrung, status, symbol, abgerufen) VALUES (?, '2026-09-30', 'yahoo', 10, 10, 'EUR', 'ok', 'X', '2026-09-30T23:00:00')", (pid,))
    for pid in (1, None):                                # die zweite, ohne Papier, kann nur aus einer veränderten Datei kommen
        con.execute("INSERT INTO pruefpunkt(art, unterart, schluessel, papier_id, text, daten) VALUES ('kurs_unplausibel', 'waehrungswechsel', ?, ?, 'Frage', ?)",
                    (f"kurs_unplausibel:waehrungswechsel:{pid}:USD", pid, json.dumps({"tag": "2026-12-01", "waehrung": "USD"})))
    con.commit()
    if wieder_beantwortet:
        antworten.antworten(con, 1, "waehrung_alt")
    ziel = db.oeffnen(tmp_path / "z.sqlite")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    assert db.einstellung(ziel, "kurse_neu_holen") == {"1": 0}
    netz = Netz({"AAAA.DE": chart("AAAA.DE", [("2026-09-30", 10.0), ("2026-10-05", 10.2), ("2026-12-14", 10.4)]), "BBBB.DE": chart("BBBB.DE", [("2026-12-14", 10.0)])})
    quellen.lauf(ziel, netz, schlafen=Schlaf(), heute=HEUTE)
    assert [r[0] for r in ziel.execute("SELECT datum FROM kurs WHERE papier_id = 1 ORDER BY 1")] == ["2026-09-30", "2026-10-05", "2026-12-14"]
    assert [("period1" in u) for u in netz.adressen if "AAAA.DE" in u or "BBBB.DE" in u] == [True, False]

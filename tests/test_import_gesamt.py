"""Gesamtexport zurückspielen und ZIP der Belege: nur in eine leere App, eine Transaktion, Schemaregeln gelten,
feindliche Dateien bleiben folgenlos; fehlende PDFs kommen über die SHA-256 wieder an ihr Dokument."""
import hashlib
import io
import json
import re
import zipfile

import pytest

from lotwise import db
from lotwise.ausgabe import export_belege, export_gesamt
from lotwise.einlesen import annahme, datei_gesamt as gs
from lotwise.kern import buchen
from lotwise.kern.ableitung import ableiten
from tests import test_einlesen_muster as em
from tests.muster import depot as m


@pytest.fixture(scope="module")
def export():
    c = m.bauen(":memory:")
    roh = b"".join(export_gesamt.strom(c))
    c.close()
    return roh


def zerlegen(roh) -> dict:
    """Gesamtexport (ZIP mit JSONL je Tabelle) -> {Kopf…, "tabellen": {name: {"spalten", "zeilen"}}} zum Verändern im Test."""
    z = zipfile.ZipFile(io.BytesIO(roh))
    kopf = json.loads(z.read(export_gesamt.KOPF))
    x = {k: v for k, v in kopf.items() if k != "tabellen"}
    x["tabellen"] = {}
    for t in kopf["tabellen"]:
        zeilen = [json.loads(z_) for z_ in z.read(t["name"] + ".jsonl").decode().splitlines()]
        x["tabellen"][t["name"]] = {"spalten": zeilen[0], "zeilen": zeilen[1:]}
    return x


def bauen(x) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        kopf = {k: v for k, v in x.items() if k != "tabellen"}
        kopf["tabellen"] = [{"name": n, "zeilen": len(t["zeilen"])} for n, t in x["tabellen"].items()]
        z.writestr(export_gesamt.KOPF, json.dumps(kopf))
        for n, t in x["tabellen"].items():
            z.writestr(n + ".jsonl", "".join(json.dumps(r_) + "\n" for r_ in [t["spalten"], *t["zeilen"]]))
    return b.getvalue()


def frisch(tmp_path, name="ziel.sqlite"):
    return db.oeffnen(tmp_path / name)


def test_der_eigene_export_kommt_auch_ueber_der_grenze_fuer_csv_dateien_zurueck(export, tmp_path, monkeypatch):
    """Belege und Einträge von Hand zählen beim Import nicht mit: Ein Konto kann mehr Buchungen haben, als CSV-Dateien ihm geben dürfen."""
    assert gs.g.MAX_BUCHUNGEN_GESAMT > 1.5 * gs.g.MAX_BUCHUNGEN
    monkeypatch.setattr(gs.g, "MAX_BUCHUNGEN", 5)
    c = frisch(tmp_path)
    assert gs.einspielen(c, export)["tabellen"]["buchung"] > 5
    c.close()
    monkeypatch.setattr(gs.g, "MAX_BUCHUNGEN_GESAMT", 5)
    with pytest.raises(buchen.Regelverstoss, match="mehr als 5"):
        gs.einspielen(frisch(tmp_path, "zweite.sqlite"), export)


def tranchen(con):
    return json.dumps(ableiten(con, m.kein_kurs).tranchen, sort_keys=True)


def test_rueckweg_gleiche_tranchen_und_tabellen(export, tmp_path):
    c = frisch(tmp_path)
    v = gs.vorschau(c, export)
    assert v["leer"] and v["tabellen"]["buchung"] > 100 and v["schema_version"] == db.SCHEMA_VERSION
    r = gs.einspielen(c, export)
    quelle = m.bauen(":memory:")
    assert tranchen(c) == tranchen(quelle)
    for name, n in r["tabellen"].items():
        ohne_vorgaben = " WHERE isin NOT LIKE 'IDX-%'" if name == "papier" else ""   # Vergleichsindizes legt das Einspielen an
        assert c.execute(f'SELECT count(*) FROM "{name}"{export_gesamt.FILTER.get(name, "") or ohne_vorgaben}').fetchone()[0] == n
    assert r["datenstand"] == zerlegen(export)["datenstand"] + 1 and r["datenstand"] == db.datenstand(c)
    quelle.close()
    c.close()


def test_pfad_aus_der_datei_wird_nie_benutzt(export, tmp_path):
    c = frisch(tmp_path)
    gs.einspielen(c, _geaendert(export, lambda x: x["tabellen"]["dokument"]["zeilen"][0].__setitem__(
        _spalte(x, "dokument", "pfad"), "../../boese.pdf")))
    assert all(p == f"{s[:2]}/{s}.pdf" for s, p in c.execute("SELECT sha256, pfad FROM dokument"))


def test_datenstand_steigt_immer(export, tmp_path):
    c = frisch(tmp_path)
    for _ in range(3):
        db.schreibe(c, lambda x: None)
    c.execute("UPDATE einstellung SET wert = '9999' WHERE schluessel = 'datenstand'")
    assert gs.einspielen(c, export)["datenstand"] == 10000


def test_nur_in_eine_leere_app(export, tmp_path):
    c = em.leer(tmp_path / "voll.sqlite")
    buchen.anlegen(c, {"art": "kauf", "isin": "ZZ00NORD0002", "datum": "2026-01-02", "stueck": 1, "netto": 1})
    assert not gs.vorschau(c, export)["leer"]
    with pytest.raises(buchen.Konflikt) as e:
        gs.einspielen(c, export)
    assert e.value.grund == "nicht_leer" and em.zahl(c, "SELECT count(*) FROM buchung") == 1


def test_leere_app_mit_depot_und_einstellungen(export, tmp_path):
    c = m.leere_db(tmp_path / "d.sqlite", "anders")
    gs.einspielen(c, export)
    assert [r[0] for r in c.execute("SELECT id FROM depot")] == ["eigen"]


def _geaendert(export, fn):
    x = zerlegen(export)
    fn(x)
    return bauen(x)


def _einst(k, w):
    def f(x):
        t = x["tabellen"]["einstellung"]
        t["zeilen"] = [z for z in t["zeilen"] if z[0] != k] + [[k, w]]
    return f


def _setz(t, s, w, zeile=0):
    return lambda x: x["tabellen"][t]["zeilen"][zeile].__setitem__(_spalte(x, t, s), w)


def _spalte(x, t, s):
    return x["tabellen"][t]["spalten"].index(s)


FEINDLICH = {
    "kein_json": lambda x: None,
    "fremde_tabelle": lambda x: x["tabellen"].update({"buchung; DROP TABLE papier": {"spalten": [], "zeilen": []}}),
    "fremde_spalte": lambda x: x["tabellen"]["papier"]["spalten"].__setitem__(1, "isin) VALUES (1); --"),
    "doppelte_spalte": lambda x: x["tabellen"]["papier"]["spalten"].__setitem__(1, "id"),
    "liste_als_wert": lambda x: x["tabellen"]["papier"]["zeilen"][0].__setitem__(2, ["x"]),
    "wahrheitswert": lambda x: x["tabellen"]["papier"]["zeilen"][0].__setitem__(0, True),
    "riesige_zahl": lambda x: x["tabellen"]["buchung"]["zeilen"][0].__setitem__(_spalte(x, "buchung", "netto_ct"), 10**30),
    "sha_ungueltig": lambda x: x["tabellen"]["dokument"]["zeilen"][0].__setitem__(_spalte(x, "dokument", "sha256"), "../../boese"),
    "verweis_ins_leere": lambda x: x["tabellen"]["buchung"]["zeilen"][0].__setitem__(_spalte(x, "buchung", "papier_id"), 999999),
    "regel_verletzt": lambda x: x["tabellen"]["buchung"]["zeilen"][0].__setitem__(_spalte(x, "buchung", "art"), "geschenk"),
    "neueres_schema": lambda x: x.update(schema_version=db.SCHEMA_VERSION + 1),
    "anderes_format": lambda x: x.update(format="fremd"),
    "zeile_zu_kurz": lambda x: x["tabellen"]["papier"]["zeilen"][0].pop(),
    "datenstand_wahr": _einst("datenstand", "true"),
    "datenstand_riesig": _einst("datenstand", "1" + "0" * 30),
    "datenstand_2hoch63": _einst("datenstand", "9223372036854775807"),
    "verbrauchsfolge_liste": _einst("verbrauchsfolge", "[1]"),
    "einstellung_schluessel": _einst("fremd; DROP", "1"),
    "einstellung_falsche_form": _einst("verrechnungskonten", '{"a": [1]}'),
    "datum_unmoeglich": _setz("buchung", "datum", "2026-13-39"),
    "kursdatum_unmoeglich": _setz("kurs", "datum", "2026-19-39"),
    "stueck_riesig": _setz("buchung", "stueck_e6", 2**62),
    "bank_nummern_objekt": _setz("depot", "bank_nummern", '{"a": 1}'),
    "surrogat_in_notiz": _setz("buchung", "notiz", "\ud800"),
    "leere_spalten": lambda x: x["tabellen"].update({"papier": {"spalten": [], "zeilen": [[]]}}),
    "zeilenzahl_falsch": lambda x: x["tabellen"]["papier"]["zeilen"].pop(),
    "einstellung_null": _einst("muster", "null"),
    "einstellung_unbekannt": _einst("unbekannt_xy", '"a"'),
    "angelegt_kaputt": _einst("stapel_angelegt", '{"1": 5}'),
    "angelegt_ins_leere": _einst("stapel_angelegt", '{"1": {"depots": ["eigen"], "papiere": [1, 2, 3]}}'),
    "tabelle_fehlt": lambda x: x["tabellen"].pop("korrektur"),
}


@pytest.mark.parametrize("fall", FEINDLICH)
def test_feindliche_datei_bleibt_folgenlos(export, tmp_path, fall):
    roh = b"{kaputt" if fall == "kein_json" else _geaendert(export, FEINDLICH[fall])
    if fall == "zeilenzahl_falsch":   # Kopf nennt mehr Zeilen, als die Tabelle hat
        x = zerlegen(roh)
        z = zipfile.ZipFile(io.BytesIO(roh))
        kopf = json.loads(z.read(export_gesamt.KOPF))
        for t in kopf["tabellen"]:
            t["zeilen"] += t["name"] == "papier"
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as neu:
            neu.writestr(export_gesamt.KOPF, json.dumps(kopf))
            for n in x["tabellen"]:
                neu.writestr(n + ".jsonl", z.read(n + ".jsonl"))
        roh = b.getvalue()
    c = frisch(tmp_path)
    stand = db.datenstand(c)
    with pytest.raises(buchen.Regelverstoss):
        gs.einspielen(c, roh)
    assert gs.leer(c) and db.datenstand(c) == stand and c.execute("SELECT count(*) FROM papier").fetchone()[0] == 0
    assert "papier" in [r[0] for r in c.execute("SELECT name FROM sqlite_master")] and not c.in_transaction


def test_fremde_datei_tief_verschachtelt_und_zu_gross(export, tmp_path, monkeypatch):
    c = frisch(tmp_path)
    tief = zerlegen(export)
    b = io.BytesIO(bauen(tief))
    with zipfile.ZipFile(b, "a") as z:
        z.writestr("../boese.txt", "x")
    for roh in (b.getvalue(), b"[" * 100000 + b"]" * 100000, b"PK\x03\x04kaputt"):
        with pytest.raises(buchen.Regelverstoss):
            gs.einspielen(c, roh)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(export_gesamt.KOPF, b'{"format": "lotwise-gesamt", "schema_version": 1, "tabellen": [{"name": "papier", "zeilen": 1}]}')
        z.writestr("papier.jsonl", b'["isin"]\n' + b"[" * 200000 + b"]" * 200000 + b"\n")
    with pytest.raises(buchen.Regelverstoss):
        gs.einspielen(c, b.getvalue())
    monkeypatch.setattr(gs, "MAX_BYTES", 10)
    with pytest.raises(buchen.Regelverstoss):
        gs.einspielen(c, export)
    assert gs.leer(c)


def test_auswertung_scheitert_alles_zurueck(export, tmp_path, monkeypatch):
    from lotwise.ausgabe import depot_json
    c = frisch(tmp_path)
    monkeypatch.setattr(depot_json, "daten", lambda *a: (_ for _ in ()).throw(ValueError("x")))
    with pytest.raises(buchen.Regelverstoss):
        gs.einspielen(c, export)
    assert gs.leer(c)


def test_aelteres_schema_wird_angehoben(export, tmp_path, monkeypatch):
    def stufe0(x):   # erfundene Version 0 kannte die Spalte notiz am Papier noch nicht unter diesem Namen
        t = x["tabellen"]["papier"]
        t["spalten"] = ["bemerkung" if s == "notiz" else s for s in t["spalten"]]
        return x
    alt = _geaendert(export, lambda x: (x.update(schema_version=0), stufe0(x)))
    with pytest.raises(buchen.Regelverstoss):
        gs.einspielen(frisch(tmp_path, "a.sqlite"), alt)   # ohne Stufe: abgelehnt

    def anheben(tabelle, spalten, zeile):
        return ["notiz" if s == "bemerkung" and tabelle == "papier" else s for s in spalten], zeile
    monkeypatch.setitem(gs.ANHEBEN, 0, anheben)
    c = frisch(tmp_path, "b.sqlite")
    assert gs.vorschau(c, alt)["schema_version"] == 0
    gs.einspielen(c, alt)
    assert c.execute("SELECT count(*) FROM papier WHERE isin NOT LIKE 'IDX-%'").fetchone()[0] == len(m.PAPIERE)


# --- ZIP der Belege ---

def _zip(dateien):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in dateien:
            z.writestr(n, d)
    return b.getvalue()


def test_belege_nach_gesamtexport_ueber_sha_anhaengen(tmp_path):
    quelle = em.leer(tmp_path / "q.sqlite")
    em.nummern_eintragen(quelle)
    ordner_q = tmp_path / "belege_q"
    d1, d2 = em.datei(em.abrechnung()), em.datei(em.abrechnung(beleg="1000002", datum="2026-03-20", stueck="5"))
    annahme.einreichen(quelle, [("a.pdf", d1), ("b.pdf", d2)], ordner_q, lesen=em.lesen)
    roh_export = b"".join(export_gesamt.strom(quelle))
    roh_zip = b"".join(export_belege.strom(quelle, ordner_q))
    c, ordner = frisch(tmp_path), tmp_path / "belege"
    gs.einspielen(c, roh_export)
    v = gs.belege_vorschau(c, roh_zip, ordner)
    assert (v["dateien"], v["anhaengen"], v["neu"]) == (2, 2, 0)
    neu = em.datei(em.abrechnung(beleg="1000003", datum="2026-04-01", stueck="7"))
    r = gs.belege_einspielen(c, _zip([*zipfile_inhalt(roh_zip), ("../../x/neu.pdf", neu)]), ordner, lesen=em.lesen)
    assert r["angehaengt"] == 2 and [z["ergebnis"] for z in r["dateien"]] == ["schon_vorhanden", "schon_vorhanden", "neu_gebucht"]
    for d in (d1, d2, neu):
        sha = hashlib.sha256(d).hexdigest()
        assert (ordner / sha[:2] / f"{sha}.pdf").read_bytes() == d
    assert r["dateien"][2]["datei"] == "neu.pdf" and not (tmp_path / "x").exists()
    # noch einmal: alles schon vorhanden, nichts ändert sich
    stand = db.datenstand(c)
    r2 = gs.belege_einspielen(c, roh_zip, ordner, lesen=em.lesen)
    assert r2["angehaengt"] == 0 and {z["ergebnis"] for z in r2["dateien"]} == {"schon_vorhanden"} and db.datenstand(c) == stand


def _nur_dokumente(tmp_path, inhalte):
    """Konto nach einem Gesamtexport, der diese Dateien nennt; die Dateien selbst fehlen noch."""
    quelle = em.leer(tmp_path / "q.sqlite", papiere=())
    for i, d in enumerate(inhalte):
        sha = hashlib.sha256(d).hexdigest()
        quelle.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle) VALUES (?, ?, ?, 'upload')", (sha, f"{i}.pdf", f"{sha[:2]}/{sha}.pdf"))
    c = frisch(tmp_path)
    gs.einspielen(c, b"".join(export_gesamt.strom(quelle)))
    return c


@pytest.mark.parametrize("trocken", [False, True])
def test_angehaengte_belege_gehen_durch_denselben_filter_wie_ein_upload(tmp_path, trocken):
    """Der Gesamtexport nennt die Dateien, geprüft ist damit keine: Nur was auch ein Upload annähme, kommt in den Belegordner."""
    from tests.muster import pdf
    from tests.test_lesen_aktive_inhalte import AKTIV, NICHT_PRUEFBAR
    gut, schlecht = pdf.pdf(pdf.abrechnung()), [AKTIV["im_trailer"], NICHT_PRUEFBAR["sammelobjekt_kaputt"], b"<script>kein PDF</script>"]
    c, ordner = _nur_dokumente(tmp_path, [gut, *schlecht]), tmp_path / "belege"
    roh = _zip([("gut.pdf", gut), *((f"x/\u202e{i}.pdf", d) for i, d in enumerate(schlecht))])
    r = gs.belege_uebernehmen(c, gs.belege_lesen(c, roh, ordner), ordner, trocken=True) if trocken else gs.belege_einspielen(c, roh, ordner)
    assert [p.read_bytes() for p in ordner.rglob("*.pdf")] == ([] if trocken else [gut])
    assert r["angehaengt"] == 1 and r["nicht_angehaengt"] == 3 and r["summen"]["abgewiesen"] == 3 and r["summen"]["schon_vorhanden"] == 1
    assert [z.get("grund") for z in r["dateien"]] == [None, "aktive Inhalte", "nicht prüfbar", "kein PDF"]
    assert [z["datei"] for z in r["dateien"]] == ["gut.pdf", "0.pdf", "1.pdf", "2.pdf"]


def test_datei_die_beim_lesen_noch_da_war_wird_nie_ungeprueft_angehaengt(tmp_path):
    daten = em.datei(em.abrechnung())
    c, ordner = _nur_dokumente(tmp_path, [daten]), tmp_path / "belege"
    gs.belege_einspielen(c, _zip([("a.pdf", daten)]), ordner, lesen=em.lesen)
    [pfad] = ordner.rglob("*.pdf")
    vorlagen = gs.belege_lesen(c, _zip([("a.pdf", daten)]), ordner, em.lesen)
    pfad.unlink()                                       # verschwindet zwischen Lesen und Übernehmen
    r = gs.belege_uebernehmen(c, vorlagen, ordner)
    assert not list(ordner.rglob("*.pdf")) and (r["angehaengt"], r["nicht_angehaengt"]) == (0, 1)
    assert gs.belege_einspielen(c, _zip([("a.pdf", daten)]), ordner, lesen=em.lesen)["angehaengt"] == 1


def test_zip_der_belege_haelt_hoechstens_ein_pdf_im_speicher(tmp_path):
    """24 PDFs zu je 1,5 MiB: weder das ZIP noch die entpackten Dateien liegen gemeinsam im Speicher."""
    import os
    import tracemalloc
    inhalte = [em.datei(em.abrechnung(beleg=str(1000100 + i), datum="2026-04-01", stueck=str(i + 1))) for i in range(24)]
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as z:
        for i, d in enumerate(inhalte):
            z.writestr(f"{i}.pdf", d + b"\n%" + os.urandom(3 * 2**19))
    c = frisch(tmp_path)
    lesen = lambda d: em.lesen(d[:-(3 * 2**19 + 2)])
    with open(tmp_path / "b.zip", "rb") as f:
        tracemalloc.start()
        try:
            gs.belege_vorschau(c, f, tmp_path / "belege")
            r = gs.belege_einspielen(c, f, tmp_path / "belege", lesen=lesen)
            spitze = tracemalloc.get_traced_memory()[1] / 2**20
        finally:
            tracemalloc.stop()
    assert len(r["dateien"]) == 24 and r["summen"]["abgewiesen"] == 0
    assert len(list((tmp_path / "belege").glob("*/*.pdf"))) == 24
    assert spitze < 12, f"{spitze:.0f} MiB"


def zipfile_inhalt(roh):
    z = zipfile.ZipFile(io.BytesIO(roh))
    return [(i.filename, z.read(i)) for i in z.infolist()]


def test_zip_bombe_und_kaputtes_zip(tmp_path, monkeypatch):
    c = frisch(tmp_path)
    with pytest.raises(buchen.Regelverstoss):
        gs.belege_einspielen(c, b"PK\x03\x04kaputt", tmp_path / "b")
    from lotwise.einlesen import datei_gemeinsam as g
    monkeypatch.setattr(g, "MAX_ENTPACKT", 1000)
    with pytest.raises(buchen.Regelverstoss):
        gs.belege_einspielen(c, _zip([("a.pdf", b"%PDF" + b"\0" * 5000)]), tmp_path / "b")
    assert not (tmp_path / "b").exists()


def _roh_mit(export, kopf_aendern=None, dateien_aendern=None):
    z = zipfile.ZipFile(io.BytesIO(export))
    kopf = json.loads(z.read(export_gesamt.KOPF))
    dateien = [(n, z.read(n)) for n in z.namelist() if n != export_gesamt.KOPF]
    if kopf_aendern:
        kopf_aendern(kopf)
    if dateien_aendern:
        dateien = dateien_aendern(dateien)
    b = io.BytesIO()
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")   # doppelte Namen im ZIP
        with zipfile.ZipFile(b, "w") as neu:
            neu.writestr(export_gesamt.KOPF, json.dumps(kopf))
            for n, d in dateien:
                neu.writestr(n, d)
    return b.getvalue()


def _anders(kopf, tabelle, plus):
    for t in kopf["tabellen"]:
        if t["name"] == tabelle:
            t["zeilen"] += plus


@pytest.mark.parametrize("fall", ["datei_fehlt", "kopf_doppelt", "datei_doppelt", "kurszahl_falsch", "kurse_zu_viele"])
def test_kopf_und_dateien_genau_einmal(export, tmp_path, fall):
    roh = {"datei_fehlt": lambda: _roh_mit(export, dateien_aendern=lambda d: [x for x in d if x[0] != "buchung.jsonl"]),
           "kopf_doppelt": lambda: _roh_mit(export, kopf_aendern=lambda k: k["tabellen"].append(dict(k["tabellen"][0]))),
           "datei_doppelt": lambda: _roh_mit(export, dateien_aendern=lambda d: d + [x for x in d if x[0] == "buchung.jsonl"]),
           "kurszahl_falsch": lambda: _roh_mit(export, kopf_aendern=lambda k: _anders(k, "kurs", 1)),
           "kurse_zu_viele": lambda: _roh_mit(export, kopf_aendern=lambda k: _anders(k, "kurs", gs.MAX_KURSE))}[fall]()
    c = frisch(tmp_path)
    with pytest.raises(buchen.Regelverstoss) as e:
        gs.einspielen(c, roh)
    grund = {"datei_fehlt": "Datei fehlt", "kopf_doppelt": "doppelt", "datei_doppelt": "doppelt", "kurszahl_falsch": "Zeilen statt",
             "kurse_zu_viele": "Kurse höchstens"}[fall]
    assert grund in e.value.text and gs.leer(c)   # am genannten Grund erkannt, nicht erst an einer späteren Folge


def test_stapel_angelegt_in_falscher_form(export, tmp_path):
    c = frisch(tmp_path)
    with pytest.raises(buchen.Regelverstoss) as e:
        gs.einspielen(c, _geaendert(export, _einst("stapel_angelegt", '{"1": 5}')))
    assert "einstellung" in e.value.text and "falscher Form" in e.value.text and gs.leer(c)


def test_betriebswerte_werden_uebergangen(export, tmp_path):
    c = frisch(tmp_path)
    gs.einspielen(c, _geaendert(export, _einst("selbstkontrolle", "5")))
    assert db.einstellung(c, "selbstkontrolle", {}) != 5   # neu gebildet, nie aus der Datei


def test_fehler_der_nachbewertung_ist_422_und_geht_zurueck(export, tmp_path, monkeypatch):
    def kaputt(con):
        raise ValueError("x")
    monkeypatch.setattr(db, "NACHBEWERTUNG", [*db.NACHBEWERTUNG, kaputt])
    c = frisch(tmp_path)
    with pytest.raises(buchen.Regelverstoss):
        gs.einspielen(c, export)
    assert gs.leer(c)


STUFE_2 = ("bankkonto", "kontoauszug", "kontoregel", "kontobewegung", "kontobewegung_fundstelle", "kontobewegung_verlauf")


def test_export_der_version_1_wird_angehoben(export, tmp_path):
    """Ein Gesamtexport von Schema 1 (ohne die Tabellen der Kontobewegungen) spielt sich ein; die neuen Tabellen bleiben leer."""
    x = zerlegen(export)
    x["schema_version"] = 1
    for t in (*STUFE_2, "ki_vorgang", "ki_ziel"):
        del x["tabellen"][t]
    c = frisch(tmp_path)
    assert gs.vorschau(c, bauen(x))["schema_version"] == 1
    gs.einspielen(c, bauen(x))
    assert c.execute("SELECT count(*) FROM buchung").fetchone()[0] > 100
    assert all(c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0 for t in STUFE_2)


def _mit_kontobewegungen(pfad):
    c = m.bauen(pfad)
    x = c.execute
    from lotwise.einlesen import depots
    depots.konto_zuordnen(c, "999999903", "eigen")          # ohne Depot gäbe es keine Regelwirkung
    x("INSERT INTO dokument(id,sha256,dateiname,pfad,quelle,belegart) VALUES (900,?,'k.pdf','k','upload','kontoauszug')", ("e" * 64,))
    x("INSERT INTO extrakt(id,dokument_id,parser,parser_version,daten) VALUES (900,900,'p','1','{}')")
    x("INSERT INTO bankkonto(id, nummer, waehrung, name, umfang) VALUES (1, '999999903', 'EUR', 'Verrechnung', 'alle')")
    x("INSERT INTO bankkonto(id, nummer, waehrung, umfang, ausgeblendet) VALUES (2, '999999903', 'USD', 'aus', '2026-12-01T10:00:00')")
    x("INSERT INTO kontoauszug VALUES (900, 1, '1', '2026-01-01', '2026-01-31', 0, '2025-12-31', 100, 1, 1)")
    x("INSERT INTO kontoregel(id, muster, konto, richtung, art, angelegt) VALUES (1, 'sparen', 1, 'ein', 'einzahlung', '2026-12-01T10:00:00')")
    x("INSERT INTO kontobewegung(id, schluessel, konto, buchungstag, valuta, betrag_kw, waehrung, betrag_ct, saldo_kw, vorgang, text, "
      "suchtext, bankkategorie, wertpapier, art, art_quelle, regel_id, notiz) VALUES (1, 'bew:k|2026-01-02|2026-01-02|1.00#0', "
      "1, '2026-01-02', '2026-01-02', 100, 'EUR', 100, 100, 'SEPA', 'Sparen', 'sepa sparen', 'zahlungsverkehr', 0, "
      "'einzahlung', 'regel', 1, 'Notiz')")
    x("INSERT INTO kontobewegung_fundstelle VALUES (900, 1, 1, 900, 100)")
    x("INSERT INTO kontobewegung_verlauf VALUES (1, 1, 'auszahlung', 'vorschlag', 'einzahlung', 'hand', 'Grund', '2026-12-01T10:00:00')")
    return c


def test_export_der_version_2_mit_kontobewegungen_hin_und_zurueck(tmp_path):
    c = _mit_kontobewegungen(tmp_path / "quelle.sqlite")
    roh = b"".join(export_gesamt.strom(c))
    x = zerlegen(roh)
    assert x["schema_version"] == db.SCHEMA_VERSION and all(x["tabellen"][t]["zeilen"] for t in STUFE_2)
    ziel = frisch(tmp_path)
    gs.einspielen(ziel, roh)
    for t in STUFE_2:
        assert [tuple(r) for r in ziel.execute(f"SELECT * FROM {t} ORDER BY 1")] == [tuple(r) for r in c.execute(f"SELECT * FROM {t} ORDER BY 1")]


def _mit_einzahlungen(pfad):
    """Musterdepot mit Einzahlungen von Hand: geändert, zurückgenommen, wieder in Kraft; dazu Korrekturen jeder Form und ein KI-Vorgang."""
    from lotwise.einlesen import kontobuchungen as kbu
    c = m.bauen(pfad)
    i = kbu.anlegen(c, {"art": "einzahlung", "datum": "2026-01-02", "betrag": 5, "konto_neu": {"name": "Tagesgeld", "waehrung": "EUR", "depot": "eigen"}}, trotzdem=True)
    k = c.execute("SELECT id FROM bankkonto WHERE name = 'Tagesgeld'").fetchone()[0]
    kbu.anlegen(c, {"art": "einzahlung", "datum": "2026-01-02", "betrag": 5, "konto": f"konto:{k}"}, trotzdem=True)
    kbu.aendern(c, i, {"betrag": 7, "art": "auszahlung", "datum": "2026-01-03", "notiz": "x"}, None)
    kbu.zuruecknehmen(c, i, kbu.ausser_kraft(c, i, None), None)
    b = c.execute("SELECT id FROM buchung WHERE art = 'kauf' AND aktiv = 1 AND quelle = 'hand' ORDER BY id LIMIT 1").fetchone()[0]
    buchen.ruecknehmen(c, buchen.korrigieren(c, b, {"notiz": "x", "datum": "2020-01-02"}, None)[0])
    c.execute("INSERT INTO ki_vorgang(zugang, name, werkzeug, datenstand, umfang) VALUES (1, 'x', 'buchung_anlegen', 1, '{\"buchungen_neu\": 1}')")
    c.commit()
    return c


@pytest.fixture(scope="module")
def einzahlungen(tmp_path_factory):
    c = _mit_einzahlungen(tmp_path_factory.mktemp("e") / "q.sqlite")
    roh = b"".join(export_gesamt.strom(c))
    c.close()
    return roh


def test_verlauf_der_einzahlungen_kommt_unveraendert_zurueck(einzahlungen, tmp_path):
    c = frisch(tmp_path)
    gs.einspielen(c, einzahlungen)
    x = zerlegen(b"".join(export_gesamt.strom(c)))["tabellen"]
    for t in ("kontobuchung", "kontobuchung_verlauf", "korrektur"):
        assert x[t]["zeilen"] == zerlegen(einzahlungen)["tabellen"][t]["zeilen"] and x[t]["zeilen"]


def _korr(feld, spalte, wert):
    """Setzt wert in der ersten Korrektur einer Buchung mit diesem Feld (umbenannt, wenn es keine gibt)."""
    def f(x):
        t = x["tabellen"]["korrektur"]
        z = next(z for z in t["zeilen"] if z[t["spalten"].index("buchung_id")] is not None)
        z[t["spalten"].index("feld")], z[t["spalten"].index(spalte)] = feld, json.dumps(wert)
    return f


BELEG = {"dokumente": [1], "rolle": "haupt", "werte": {}, "weitere": [], "angewandt": True}
VERLAUF_FEINDLICH = {
    **{f"verlauf_{i}": _setz("kontobuchung_verlauf", s, json.dumps(w)) for i, (s, w) in enumerate([
        ("wert_alt", {"quelle": "datei"}), ("wert_alt", {"id": 1}), ("wert_neu", {"notiz = 'x', art": 1}), ("wert_neu", {"betrag_kw": "viel"}),
        ("wert_alt", {"betrag_kw": 0}), ("wert_alt", {"betrag_kw": 10**20}), ("wert_alt", {"art": ["einzahlung"]}), ("wert_neu", {"datum": "2026-02-31"}),
        ("wert_neu", {"konto": -1}), ("wert_alt", {"aktiv": "ja"}), ("wert_alt", {"andere": "[[1]]"}), ("wert_alt", {"dieselbe": 1}), ("wert_alt", {"notiz": {"a": 1}})])},
    "andere_keine_texte": _setz("kontobuchung", "andere", "[1]"),
    "umfang_kein_zaehler": _setz("ki_vorgang", "umfang", '{"buchungen_neu": "<b>"}'),
    "korrektur_liste": _korr("netto_ct", "wert_alt", [1]),
    "korrektur_text_als_betrag": _korr("netto_ct", "wert_alt", "viel"),
    "korrektur_zahl_als_text": _korr("notiz", "wert_neu", 5),
    "korrektur_objekt": _korr("notiz", "wert_neu", {"a": 1}),
    "korrektur_unendlich": _korr("kurs", "wert_neu", float("inf")),
    "beleg_fremdes_feld": _korr("beleg_verknuepft", "wert_alt", {"aktiv": 0}),
    "beleg_wert_liste": _korr("beleg_verknuepft", "wert_alt", {"netto_ct": [1]}),
    "beleg_ohne_dokumente": _korr("beleg_verknuepft", "wert_neu", {**BELEG, "dokumente": "x"}),
    "beleg_werte_liste": _korr("beleg_verknuepft", "wert_neu", {**BELEG, "werte": []}),
    "kennung_liste": _korr("kennung", "wert_neu", {"kennung": [1], "typ": "wkn"}),
    "kennung_halbe_hauptzeile": _korr("kennung", "wert_alt", {"kennung": "ZZ00ALTA0001", "typ": "isin", "ziel": 1}),
    "kennung_hingenommen": _korr("kennung", "wert_neu", {"kennung": "ZZ00ALTA0001", "typ": "isin", "hingenommen": [["eigen", "2026-01-01", "1", 1]]}),
}


@pytest.mark.parametrize("fall", VERLAUF_FEINDLICH)
def test_verlauf_mit_fremden_feldern_wird_abgelehnt(einzahlungen, tmp_path, fall):
    c = frisch(tmp_path)
    with pytest.raises(buchen.Regelverstoss) as e:
        gs.einspielen(c, _geaendert(einzahlungen, VERLAUF_FEINDLICH[fall]))
    assert "Spalte" in e.value.text and gs.leer(c)


def test_verknuepfter_beleg_kommt_zurueck_und_laesst_sich_loesen(tmp_path):
    from lotwise.kern import verknuepfen
    c = em.leer(tmp_path / "q.sqlite")
    b = buchen.anlegen(c, {"art": "kauf", "isin": "ZZ00NORD0002", "datum": "2026-03-13", "stueck": 40, "netto": 1029.90, "depot": "eigen"})
    aus = annahme.einreichen(c, [("a.pdf", em.datei(em.abrechnung()))], tmp_path / "belege", lesen=em.lesen)["dateien"][0]
    assert aus["ergebnis"] == "verknuepft" and c.execute("SELECT 1 FROM korrektur WHERE feld = 'beleg_verknuepft'").fetchone()
    ziel = frisch(tmp_path)
    gs.einspielen(ziel, b"".join(export_gesamt.strom(c)))
    verknuepfen.loesen(ziel, b, aus["dokument_id"])
    gs.einspielen(frisch(tmp_path, "zwei.sqlite"), b"".join(export_gesamt.strom(ziel)))         # auch die Rücknahme der Verknüpfung


@pytest.mark.parametrize("wo", ["kopf", "tabelle"])
def test_beschaedigter_eintrag_ist_ein_klarer_fehler(export, tmp_path, wo):
    """Falsche Prüfsumme oder kaputter Datenstrom fallen erst beim Lesen auf: 422 mit Grund, nichts gespeichert."""
    name = export_gesamt.KOPF if wo == "kopf" else "buchung.jsonl"
    i = zipfile.ZipFile(io.BytesIO(export)).getinfo(name)
    anfang = i.header_offset + 30 + len(name) + int.from_bytes(export[i.header_offset + 28:i.header_offset + 30], "little")
    for art in ("strom", "pruefsumme"):
        roh = bytearray(export)
        if art == "strom":
            roh[anfang:anfang + 8] = b"\xff" * 8
        else:
            ab = next(m.start() for m in re.finditer(rb"PK\x01\x02.{42}" + re.escape(name.encode()), export, re.S))      # Eintrag im Verzeichnis am Ende
            roh[ab + 16] ^= 0xFF
        c = frisch(tmp_path, art + ".sqlite")
        with pytest.raises(buchen.Regelverstoss, match="Gesamtexport ungültig"):
            gs.einspielen(c, bytes(roh))
        assert c.execute("SELECT count(*) FROM buchung").fetchone()[0] == 0

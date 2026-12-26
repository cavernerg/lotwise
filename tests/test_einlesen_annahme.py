"""Einreichen von Dateien: Annahme, Ablage, acht Ergebnisse, Ebene 1 und 2."""
import hashlib

import pytest

from lotwise import db
from lotwise.einlesen import annahme, depots
from lotwise.kern import buchen
from tests import test_einlesen_muster as m


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    yield c
    c.close()


@pytest.fixture
def ordner(tmp_path):
    return tmp_path / "belege"


def ein(con, ordner, *dateien, **kw):
    return annahme.einreichen(con, [(f"d{i}.pdf", d) if isinstance(d, bytes) else d for i, d in enumerate(dateien)], ordner,
                              lesen=m.lesen, **kw)


def eins(con, ordner, d, **kw):
    r = ein(con, ordner, d, **kw)
    assert len(r["dateien"]) == 1
    return r["dateien"][0]


def test_kein_pdf_wird_abgewiesen_und_nicht_gespeichert(con, ordner):
    r = eins(con, ordner, ("brief.txt", b"Hallo"))
    assert r == {"datei": "brief.txt", "ergebnis": "abgewiesen", "grund": "kein PDF"}
    assert m.zahl(con, "SELECT count(*) FROM dokument") == 0
    assert not ordner.exists() or not any(ordner.rglob("*.pdf"))


def test_zu_gross(con, ordner, monkeypatch):
    monkeypatch.setattr(annahme, "MAX_BYTES", 100)
    r = eins(con, ordner, m.datei(m.abrechnung()))
    assert (r["ergebnis"], r["grund"]) == ("abgewiesen", "zu groß")
    assert m.zahl(con, "SELECT count(*) FROM dokument") == 0


def test_aktive_inhalte_abgewiesen_nicht_gespeichert(con, ordner):
    r = eins(con, ordner, m.datei(zustand="abgewiesen", grund="aktive Inhalte"))
    assert (r["ergebnis"], r["grund"]) == ("abgewiesen", "aktive Inhalte")
    assert m.zahl(con, "SELECT count(*) FROM dokument") == 0


def test_neu_gebucht_mit_ablage(con, ordner):
    d = m.datei(m.abrechnung())
    r = eins(con, ordner, ("Abrechnung März.pdf", d))
    assert r["ergebnis"] == "neu_gebucht" and len(r["buchungen"]) == 1
    sha = hashlib.sha256(d).hexdigest()
    dok = dict(con.execute("SELECT * FROM dokument WHERE id = ?", (r["dokument_id"],)).fetchone())
    assert (dok["sha256"], dok["zustand"], dok["dateiname"], dok["belegart"]) == (sha, "gebucht", "Abrechnung März.pdf",
                                                                                   "wertpapierabrechnung")
    assert dok["pfad"] == f"{sha[:2]}/{sha}.pdf" and (ordner / dok["pfad"]).read_bytes() == d
    b = buchen.als_api(con, r["buchungen"][0])
    assert (b["art"], b["isin"], b["stueck"], b["netto"], b["brutto"], b["gebuehren"], b["quelle"]) == \
        ("kauf", m.ISIN["nord"], 40, 1029.9, 1020.0, 9.9, "import")
    assert b["belege"] == [{"dokument_id": r["dokument_id"], "rolle": "haupt"}]
    assert m.zahl(con, "SELECT count(*) FROM beleg_schluessel WHERE schluessel = 'abr:1000001' AND buchung_id = ?", b["id"]) == 1


def test_dateiname_nie_als_pfad(con, ordner):
    r = eins(con, ordner, ("../../etc/passwd.pdf", m.datei(m.abrechnung())))
    dok = con.execute("SELECT dateiname, pfad FROM dokument WHERE id = ?", (r["dokument_id"],)).fetchone()
    assert dok["dateiname"] == "passwd.pdf" and ".." not in dok["pfad"] and "passwd" not in dok["pfad"]
    assert all(p.is_relative_to(ordner) for p in ordner.parent.rglob("*.pdf"))


def test_schon_vorhanden_auch_im_selben_upload(con, ordner):
    d = m.datei(m.abrechnung())
    r = ein(con, ordner, d, d)
    assert [x["ergebnis"] for x in r["dateien"]] == ["neu_gebucht", "schon_vorhanden"]
    assert r["dateien"][1]["dokument_id"] == r["dateien"][0]["dokument_id"]
    stand = db.datenstand(con)
    assert eins(con, ordner, d)["ergebnis"] == "schon_vorhanden"
    assert db.datenstand(con) == stand
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 1


def test_weitere_fassung(con, ordner):
    e = m.abrechnung()
    a = eins(con, ordner, m.datei(e))
    r = eins(con, ordner, m.datei(e, salz="neu gespeichert"))
    assert r["ergebnis"] == "weitere_fassung" and r["fassung_von"] == a["dokument_id"] and r["buchungen"] == a["buchungen"]
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 1
    assert m.zahl(con, "SELECT fassung_von FROM dokument WHERE id = ?", r["dokument_id"]) == a["dokument_id"]


def test_gleiche_belegnummer_anderer_inhalt_ist_verdacht(con, ordner):
    eins(con, ordner, m.datei(m.abrechnung()))
    r = eins(con, ordner, m.datei(m.abrechnung(stueck="41")))
    assert r["ergebnis"] == "pruefliste" and r["pruefpunkte"][0]["art"] == "doppelt_verdacht"
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 1


def test_verknuepft_mit_handeingabe(con, ordner):
    hand = buchen.anlegen(con, {"art": "kauf", "isin": m.ISIN["nord"], "datum": "2026-03-12", "stueck": 40, "netto": 1030})
    r = eins(con, ordner, m.datei(m.abrechnung()))
    assert r["ergebnis"] == "verknuepft" and r["buchungen"] == [hand]
    assert {"buchung_id": hand, "feld": "netto", "alt": 1030.0, "neu": 1029.9} in r["aenderungen"]
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 1


def test_bestaetigt_durch_kontoauszug(con, ordner):
    a = eins(con, ordner, m.datei(m.abrechnung()))
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    k = m.kontoauszug([m.umsatz("2026-03-13", "-1029.90", "kauf", belegnummer="1000001")])
    r = eins(con, ordner, m.datei(k))
    assert r["ergebnis"] == "bestaetigt" and r["buchungen"] == a["buchungen"]
    assert m.zahl(con, "SELECT count(*) FROM beleg_bezug WHERE rolle = 'bestaetigung' AND position = 1") == 1


@pytest.mark.usefixtures("nur_fragen")
def test_pruefliste_unbekanntes_papier(con, ordner):
    r = eins(con, ordner, m.datei(m.abrechnung(isin="ZZ00NEUE0012")))
    assert r["ergebnis"] == "pruefliste" and r["pruefpunkte"][0]["art"] == "unbekanntes_papier"
    assert m.zahl(con, "SELECT zustand FROM dokument WHERE id = ?", r["dokument_id"]) == "pruefung"
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 0


def test_ohne_buchungsinhalt(con, ordner):
    r = eins(con, ordner, m.datei(belegart="rechnungsabschluss"))
    assert (r["ergebnis"], r["belegart"]) == ("ohne_buchungsinhalt", "rechnungsabschluss")
    assert m.zahl(con, "SELECT zustand FROM dokument WHERE id = ?", r["dokument_id"]) == "ignoriert"


def test_unbekannter_belegtyp_in_pruefliste(con, ordner):
    r = eins(con, ordner, m.datei(belegart=None))
    assert r["ergebnis"] == "pruefliste" and r["pruefpunkte"][0]["art"] == "unbekanntes_layout"


def test_lesefehler_bleibt_gespeichert_zum_neu_lesen(con, ordner):
    r = eins(con, ordner, m.datei(zustand="fehler", grund="zeitlimit"))
    assert r["ergebnis"] == "pruefliste" and r["pruefpunkte"][0]["art"] == "unbekanntes_layout"
    dok = con.execute("SELECT zustand, grund FROM dokument WHERE id = ?", (r["dokument_id"],)).fetchone()
    assert tuple(dok) == ("fehler", "zeitlimit")


def test_urteil_pruefen_und_rechenprobe(con, ordner):
    r = eins(con, ordner, m.datei(m.abrechnung(urteil="pruefen", gruende=["unbekannte Zeile: Neue Gebühr"])))
    assert r["pruefpunkte"][0]["art"] == "unbekanntes_layout"
    r = eins(con, ordner, m.datei(m.abrechnung(beleg="2", urteil="pruefen", gruende=["Rechenprobe: endbetrag"], proben_ok=False)))
    assert r["pruefpunkte"][0]["art"] == "rechenprobe"
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 0


def test_summen_und_datenstand(con, ordner):
    r = ein(con, ordner, m.datei(m.abrechnung()), ("x.txt", b"nein"), m.datei(belegart="rechnungsabschluss"))
    assert r["summen"] == {"neu_gebucht": 1, "verknuepft": 0, "bestaetigt": 0, "schon_vorhanden": 0, "weitere_fassung": 0,
                           "pruefliste": 0, "ohne_buchungsinhalt": 1, "abgewiesen": 1}
    assert r["datenstand"] == db.datenstand(con)


def test_trocken_bucht_nichts(con, ordner):
    r = ein(con, ordner, m.datei(m.abrechnung()), trocken=True)
    assert r["dateien"][0]["ergebnis"] == "neu_gebucht"
    assert m.zahl(con, "SELECT count(*) FROM dokument") == 0 and m.zahl(con, "SELECT count(*) FROM buchung") == 0
    assert not ordner.exists() or not any(ordner.rglob("*.pdf"))


def test_abbruch_mitten_im_upload_jede_datei_ganz_oder_gar_nicht(con, ordner, monkeypatch):
    from lotwise.einlesen import buchen_aus_extrakt as bx
    echt, zaehler = bx.verarbeiten, []

    def bricht_beim_zweiten(c, dok, **kw):
        zaehler.append(dok)
        if len(zaehler) == 2:
            raise RuntimeError("Abbruch")
        return echt(c, dok, **kw)
    monkeypatch.setattr(bx, "verarbeiten", bricht_beim_zweiten)
    a, b, c3 = (m.datei(m.abrechnung(beleg=str(i), datum=f"2026-03-1{i + 2}")) for i in (1, 2, 3))
    r = ein(con, ordner, a, b, c3)          # ein Fehler je Datei hält die übrigen nicht auf
    assert [x["ergebnis"] for x in r["dateien"]] == ["neu_gebucht", "pruefliste", "neu_gebucht"]
    assert m.zahl(con, "SELECT count(*) FROM buchung") == 2
    fehler = con.execute("SELECT zustand, grund FROM dokument WHERE id = ?", (r["dateien"][1]["dokument_id"],)).fetchone()
    assert tuple(fehler) == ("fehler", "interner Fehler") and not list(ordner.rglob("*.tmp"))
    assert m.zahl(con, "SELECT unterart FROM pruefpunkt WHERE dokument_id = ? AND status = 'offen'", r["dateien"][1]["dokument_id"]) == "fehler"
    assert len(list(ordner.rglob("*.pdf"))) == 3
    monkeypatch.setattr(bx, "verarbeiten", echt)
    neu = annahme.neu_lesen(con, r["dateien"][1]["dokument_id"], ordner, lesen=lambda d: {**m.lesen(d), "extrakt": {
        **m.lesen(d)["extrakt"], "leser_version": "neu"}})
    assert neu["buchungen"] and m.zahl(con, "SELECT count(*) FROM buchung") == 3


def test_keine_werte_im_log(con, ordner, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    ein(con, ordner, ("Erika Mustermann Abrechnung.pdf", m.datei(m.abrechnung())), m.datei(m.abrechnung(isin="ZZ00NEUE0012", beleg="7")))
    text = caplog.text
    assert "einlesen dateien=2" in text
    for wert in ("Mustermann", "ZZ00", "1029.9", "1000001", ".pdf"):
        assert wert not in text


ÄNDERUNGEN = {
    "bestandszeile": lambda c, d: c.execute("INSERT INTO bestand_bank(depot_id, stichtag, dokument_id, zeile, kennung_roh, stueck_e6) "
                                            "VALUES ('eigen', '2026-03-31', ?, 9, 'x', 1)", (d,)),
    "schluessel": lambda c, d: c.execute("INSERT INTO beleg_schluessel(schluessel, dokument_id) VALUES ('x:neu', ?)", (d,)),
    "buchung_anderswo": lambda c, d: buchen.anlegen(c, {"art": "kauf", "isin": m.ISIN["nord"], "datum": "2026-01-02", "stueck": 1,
                                                        "netto": 1, "quelle": "hand"}),
    "korrektur": lambda c, d: buchen.korrigieren(c, 1, {"notiz": "x"}),
    "belegart": lambda c, d: c.execute("UPDATE dokument SET belegart = 'dividende' WHERE id = ?", (d,)),
}


@pytest.mark.parametrize("name", sorted(ÄNDERUNGEN))
def test_stand_sieht_jede_aenderung_eines_versuchs(con, ordner, name):
    """wartende rollt einen Versuch nur zurück, wenn er nichts geändert hat; dafür muss _stand jede Änderung sehen."""
    d = eins(con, ordner, m.datei(m.abrechnung()))["dokument_id"]
    vorher = annahme._stand(con, d)
    ÄNDERUNGEN[name](con, d)
    assert annahme._stand(con, d) != vorher


@pytest.mark.usefixtures("nur_fragen")
def test_viele_wartende_laufen_nach_der_antwort_in_abschnitten(con, ordner):
    """Eine Antwort, auf die viele Belege warten, läuft in Abschnitten; dazwischen kann geschrieben
    werden, und bis zum Ende gilt kein Wartender als Lücke."""
    import contextlib
    from lotwise.einlesen import antworten, offen
    neu = "ZZ00ABSN0007"
    ein(con, ordner, *[m.datei(m.abrechnung(isin=neu, stueck="1", beleg=str(5000 + i))) for i in range(120)])
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'unbekanntes_papier'").fetchone()[0]
    abschnitte = []

    @contextlib.contextmanager
    def sperre():
        abschnitte.append(1)
        if len(abschnitte) == 4:     # ein anderer schreibt zwischen zwei Abschnitten
            buchen.anlegen(con, {"art": "kauf", "isin": m.ISIN["nord"], "datum": "2026-01-02", "stueck": 1, "netto": 1, "quelle": "hand"})
        yield

    def danach():
        assert offen.offene_vorgaenge(con) == []        # vorgemerkt: die Wartenden sind keine Lücke
        annahme.wartende(con, abschnitt=50, sperre=sperre)
    antworten.antworten(con, p, "anlegen", {"papier": {"name": "Neue AG"}}, danach=danach)
    assert con.execute("SELECT count(*) FROM buchung WHERE quelle = 'import'").fetchone()[0] == 120
    assert con.execute("SELECT count(*) FROM buchung WHERE quelle = 'hand'").fetchone()[0] == 1
    assert len(abschnitte) >= 4 and offen.offene_vorgaenge(con) == []
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE unterart = 'luecke'").fetchone()
    assert db.einstellung(con, "wartende_bis") is None


@pytest.mark.usefixtures("nur_fragen")
def test_papier_aus_der_pruefliste_nur_mit_gueltiger_kennung(con, ordner):
    """Dieselbe Prüfung wie beim Anlegen über die Papiere: sonst lehnt der Gesamtexport später die ganze Datei ab."""
    from lotwise.einlesen import antworten
    from lotwise.kern.buchen import Regelverstoss
    r = eins(con, ordner, m.datei(m.abrechnung(isin="ZZ00NEUE0012")))
    p = r["pruefpunkte"][0]["id"]
    with pytest.raises(Regelverstoss):
        antworten.antworten(con, p, "anlegen", {"papier": {"name": "Neue AG", "isin": "AB CD"}})
    assert con.execute("SELECT count(*) FROM papier WHERE isin = 'AB CD'").fetchone()[0] == 0

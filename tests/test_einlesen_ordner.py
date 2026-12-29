"""Eingangsordner: nur ruhende Dateien, danach aus dem Eingang entfernt, Abgewiesenes beiseite, Quelle 'ordner'."""
import errno
import os
import time
import tracemalloc
from pathlib import Path

import pytest

from lotwise.einlesen import annahme, ordner
from tests import test_einlesen_muster as m


def test_eingangsordner(tmp_path):
    con = m.leer(tmp_path / "depot.sqlite")
    eingang, belege = tmp_path / "eingang", tmp_path / "belege"
    eingang.mkdir()
    alt = time.time() - 120
    for name, daten in (("a.pdf", m.datei(m.abrechnung())), ("b.txt", b"nein")):
        (eingang / name).write_bytes(daten)
        os.utime(eingang / name, (alt, alt))
    (eingang / "frisch.pdf").write_bytes(m.datei(m.abrechnung(beleg="2")))
    r = ordner.lauf(con, eingang, belege, lesen=m.lesen)
    assert sorted(z["ergebnis"] for z in r["dateien"]) == ["abgewiesen", "neu_gebucht"]
    assert sorted(p.name for p in eingang.iterdir() if p.is_file()) == ["frisch.pdf"]
    assert [p.name.endswith("b.txt") for p in (eingang / "abgewiesen").iterdir()] == [True]
    assert m.zahl(con, "SELECT quelle FROM dokument") == "ordner"
    assert ordner.lauf(con, eingang, belege, lesen=m.lesen) is None
    assert ordner.lauf(con, eingang, belege, lesen=m.lesen, jetzt=lambda: time.time() + 61)["summen"]["neu_gebucht"] == 1
    assert ordner.lauf(con, tmp_path / "fehlt", belege) is None


def _legen(eingang, name, daten):
    (eingang / name).write_bytes(daten)
    os.utime(eingang / name, (1, 1))


def test_viele_grosse_dateien_in_mehreren_laeufen(tmp_path, monkeypatch):
    """Je Lauf nur eine begrenzte Menge, damit jedes Konto an die Reihe kommt; der Rest kommt im nächsten, keine bleibt liegen."""
    monkeypatch.setattr(ordner, "BYTES_JE_LAUF", 1000)
    con, eingang = m.leer(tmp_path / "depot.sqlite"), tmp_path / "eingang"
    eingang.mkdir()
    for i in range(5):
        _legen(eingang, f"{i}.pdf", b"%PDF-" + bytes([65 + i]) * 395)
    _legen(eingang, "5.pdf", b"%PDF-" + b"x" * 1500)             # allein über der Grenze: läuft allein
    gelesen = []

    def lesen(daten):
        gelesen.append(len(daten))
        return {"zustand": "abgewiesen", "grund": "nicht lesbar"}
    laeufe = []
    while ordner.lauf(con, eingang, tmp_path / "belege", lesen=lesen):
        laeufe.append(list(gelesen))
        gelesen.clear()
    assert laeufe == [[400, 400], [400, 400], [400], [1505]]
    assert not [p for p in eingang.iterdir() if p.is_file()]


def test_zu_grosse_datei_wird_abgewiesen_ohne_sie_ganz_zu_lesen(tmp_path, monkeypatch):
    monkeypatch.setattr(annahme, "MAX_BYTES", 10_000)
    con, eingang = m.leer(tmp_path / "depot.sqlite"), tmp_path / "eingang"
    eingang.mkdir()
    _legen(eingang, "a.pdf", b"%PDF-" + b"0" * (30 * 2**20))
    tracemalloc.start()
    r = ordner.lauf(con, eingang, tmp_path / "belege", lesen=m.lesen)
    spitze = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert r["dateien"][0]["ergebnis"] == "abgewiesen" and spitze < 5 * 2**20
    assert [p.stat().st_size for p in (eingang / "abgewiesen").iterdir()] == [30 * 2**20 + 5]      # die Datei selbst bleibt ganz


SPAETER = {"zustand": "abgewiesen", "grund": "nicht prüfbar", "voruebergehend": True}


def _liegt(eingang):
    return sorted(p.name for p in eingang.iterdir() if p.is_file())


def _beiseite(eingang):
    return sorted(p.name.split("-", 1)[1] for p in (eingang / "abgewiesen").iterdir()) if (eingang / "abgewiesen").is_dir() else []


def _ordner(tmp_path):
    eingang = tmp_path / "eingang"
    eingang.mkdir()
    return m.leer(tmp_path / "depot.sqlite"), eingang, tmp_path / "belege"


def test_nur_voruebergehend_nicht_pruefbar_bleibt_liegen_und_wird_spaeter_gelesen(tmp_path):
    con, eingang, belege = _ordner(tmp_path)
    _legen(eingang, "a.pdf", m.datei(m.abrechnung()))
    versuche = {}
    for n in (1, 2):
        assert ordner.lauf(con, eingang, belege, lesen=lambda d: dict(SPAETER), versuche=versuche) is None
        assert _liegt(eingang) == ["a.pdf"] and not _beiseite(eingang) and list(versuche.values()) == [n]
    r = ordner.lauf(con, eingang, belege, lesen=m.lesen, versuche=versuche)
    assert r["summen"]["neu_gebucht"] == 1 and not _liegt(eingang) and not _beiseite(eingang) and versuche == {}


def test_nach_drei_versuchen_kommt_die_datei_beiseite(tmp_path):
    con, eingang, belege = _ordner(tmp_path)
    _legen(eingang, "a.pdf", m.datei(m.abrechnung()))
    _legen(eingang, "a_kopie.pdf", m.datei(m.abrechnung()))              # derselbe Inhalt zählt je Lauf einmal
    versuche, rufe = {}, []

    def lesen(daten):
        rufe.append(1)
        return dict(SPAETER)
    for _ in range(2):
        assert ordner.lauf(con, eingang, belege, lesen=lesen, versuche=versuche) is None
    r = ordner.lauf(con, eingang, belege, lesen=lesen, versuche=versuche)
    assert r["summen"]["abgewiesen"] == 2 and len(rufe) == 3 and versuche == {}
    assert not _liegt(eingang) and _beiseite(eingang) == ["a.pdf", "a_kopie.pdf"] and ordner.abgewiesen(eingang) == 2


def test_wartende_datei_haelt_die_anderen_nicht_auf(tmp_path):
    con, eingang, belege = _ordner(tmp_path)
    gut = m.datei(m.abrechnung(beleg="2"))
    _legen(eingang, "a.pdf", m.datei(m.abrechnung()))
    _legen(eingang, "b.pdf", gut)
    _legen(eingang, "c.pdf", b"%PDF-c")
    lesen = lambda d: m.lesen(d) if d == gut else {"zustand": "abgewiesen", "grund": "aktive Inhalte"} if d == b"%PDF-c" else dict(SPAETER)       # noqa: E731
    r = ordner.lauf(con, eingang, belege, lesen=lesen, versuche={})
    assert [(z["datei"], z["ergebnis"]) for z in r["dateien"]] == [("b.pdf", "neu_gebucht"), ("c.pdf", "abgewiesen")]
    assert _liegt(eingang) == ["a.pdf"] and _beiseite(eingang) == ["c.pdf"]


def test_endgueltig_abgewiesenes_kommt_sofort_beiseite(tmp_path):
    """Auch „nicht prüfbar“, wenn es an der Datei selbst liegt; mit dem echten Leser."""
    from tests.test_lesen_aktive_inhalte import AKTIV, NICHT_PRUEFBAR
    con, eingang, belege = _ordner(tmp_path)
    _legen(eingang, "aktiv.pdf", AKTIV["im_trailer"])
    _legen(eingang, "kaputt.pdf", NICHT_PRUEFBAR["sammelobjekt_kaputt"])
    versuche = {}
    r = ordner.lauf(con, eingang, belege, versuche=versuche)
    assert [z["grund"] for z in r["dateien"]] == ["aktive Inhalte", "nicht prüfbar"]
    assert _beiseite(eingang) == ["aktiv.pdf", "kaputt.pdf"] and not _liegt(eingang) and versuche == {}


def test_entfernte_dateien_werden_vergessen(tmp_path):
    con, eingang, belege = _ordner(tmp_path)
    _legen(eingang, "a.pdf", m.datei(m.abrechnung()))
    versuche = {}
    ordner.lauf(con, eingang, belege, lesen=lambda d: dict(SPAETER), versuche=versuche)
    assert len(versuche) == 1
    (eingang / "a.pdf").unlink()
    assert ordner.lauf(con, eingang, belege, versuche=versuche) is None and versuche == {}


def test_ein_voller_eingang_liegt_nie_ganz_im_speicher(tmp_path):
    """Der Lauf wartet zwischen den Dateien auf Leseplätze; was er so lange hielte, fehlte dem ganzen Container."""
    con, eingang, belege = _ordner(tmp_path)
    for i in range(6):
        _legen(eingang, f"{i}.pdf", b"%PDF-" + bytes([65 + i]) * (4 * 2**20))
    tracemalloc.start()
    try:
        r = ordner.lauf(con, eingang, belege, lesen=lambda d: {"zustand": "gelesen", "extrakt": None})
        spitze = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert len(r["dateien"]) == 6 and not _liegt(eingang) and spitze < 10 * 2**20, f"{spitze / 2**20:.0f} MiB"


@pytest.mark.parametrize("neu", [b"%PDF-neu", None])
def test_was_sich_waehrend_des_laufs_aendert_bleibt_liegen(tmp_path, neu):
    """Gespeichert wird nur, was auch gelesen wurde, und gelöscht nur, was gespeichert ist. Die übrigen Dateien laufen weiter."""
    con, eingang, belege = _ordner(tmp_path)
    alt, andere = m.datei(m.abrechnung()), m.datei(m.abrechnung(beleg="2"))
    _legen(eingang, "a.pdf", alt)
    _legen(eingang, "b.pdf", andere)

    def lesen(daten):
        if daten == alt:
            (eingang / "a.pdf").unlink() if neu is None else _legen(eingang, "a.pdf", neu)
        return m.lesen(daten)
    r = ordner.lauf(con, eingang, belege, lesen=lesen)
    assert [(z["datei"], z["ergebnis"]) for z in r["dateien"] if z["ergebnis"] != "offen"] == [("b.pdf", "neu_gebucht")]
    assert _liegt(eingang) == ([] if neu is None else ["a.pdf"]) and not _beiseite(eingang) and m.zahl(con, "SELECT count(*) FROM dokument") == 1
    if neu:
        assert (eingang / "a.pdf").read_bytes() == neu


def test_nach_dem_uebernehmen_ersetzte_datei_wird_nicht_geloescht(tmp_path, monkeypatch):
    con, eingang, belege = _ordner(tmp_path)
    _legen(eingang, "a.pdf", m.datei(m.abrechnung()))
    echt = annahme.uebernehmen

    def uebernehmen(*a, **kw):
        r = echt(*a, **kw)
        _legen(eingang, "a.pdf", b"%PDF-neu")
        return r
    monkeypatch.setattr(annahme, "uebernehmen", uebernehmen)
    assert ordner.lauf(con, eingang, belege, lesen=m.lesen)["summen"]["neu_gebucht"] == 1
    assert (eingang / "a.pdf").read_bytes() == b"%PDF-neu"


def test_bekannte_datei_deren_dokument_gerade_geloescht_wird(tmp_path, monkeypatch):
    """Sie wurde nicht noch einmal gelesen, also wird sie nicht gespeichert; im Eingang bleibt sie liegen und wird im nächsten Lauf gelesen."""
    con, eingang, belege = _ordner(tmp_path)
    beleg, lesen = b"%PDF-Brief", lambda d: {"zustand": "gelesen", "extrakt": None}
    dok = annahme.einreichen(con, [("a.pdf", beleg)], belege, lesen=lesen)["dateien"][0]["dokument_id"]
    echt = annahme.vorlesen

    def vorlesen(*a, **kw):
        r = echt(*a, **kw)
        if m.zahl(con, "SELECT count(*) FROM dokument"):
            annahme.loeschen(con, dok, belege)
        return r
    monkeypatch.setattr(annahme, "vorlesen", vorlesen)
    r = annahme.einreichen(con, [("a.pdf", beleg)], belege, lesen=lesen)
    assert (r["dateien"][0]["ergebnis"], r["dateien"][0]["grund"]) == ("abgewiesen", "nicht prüfbar")
    assert m.zahl(con, "SELECT count(*) FROM dokument") == 0 and not list(belege.rglob("*.pdf"))
    dok = annahme.uebernehmen(con, echt([("a.pdf", beleg)], lesen), belege)["dateien"][0]["dokument_id"]
    _legen(eingang, "a.pdf", beleg)
    ordner.lauf(con, eingang, belege, lesen=lesen)
    assert _liegt(eingang) == ["a.pdf"] and not _beiseite(eingang)
    assert ordner.lauf(con, eingang, belege, lesen=lesen)["summen"]["pruefliste"] == 1 and not _liegt(eingang)


def test_voller_datentraeger_laesst_keine_bruchstuecke_zurueck(tmp_path, monkeypatch):
    con, eingang, belege = _ordner(tmp_path)
    _legen(eingang, "a.pdf", m.datei(m.abrechnung()))
    echt = Path.write_bytes

    def voll(self, daten):
        echt(self, daten[:10])
        raise OSError(errno.ENOSPC, "voll")
    with monkeypatch.context() as mp:
        mp.setattr(Path, "write_bytes", voll)
        for _ in range(3):
            with pytest.raises(OSError):
                ordner.lauf(con, eingang, belege, lesen=m.lesen)
    assert not [p for p in belege.rglob("*") if p.is_file()] and _liegt(eingang) == ["a.pdf"]
    assert ordner.lauf(con, eingang, belege, lesen=m.lesen)["summen"]["neu_gebucht"] == 1

"""Eingangsordner: nur ruhende Dateien, danach aus dem Eingang entfernt, Abgewiesenes beiseite, Quelle 'ordner'."""
import os
import time

from lotwise.einlesen import ordner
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
    """Je Lauf nur so viele Dateien, wie zusammen in den Speicher passen; der Rest kommt im nächsten, keine bleibt liegen."""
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
    import tracemalloc
    from lotwise.einlesen import annahme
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

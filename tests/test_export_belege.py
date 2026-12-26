"""ZIP aller Belege: Datenstrom ohne alles im Speicher, lesbare eindeutige Namen (Datum, Art, Papier)."""
import io
import os
import zipfile

import pytest

from lotwise import db
from lotwise.ausgabe import export_belege
from tests.muster import depot as m


@pytest.fixture
def lage(tmp_path):
    con = m.leere_db(tmp_path / "d.sqlite")
    p1, p2 = m.papier(con, "ZZ00NORD0002"), m.papier(con, "ZZ00WELT0001")
    ordner = tmp_path / "belege"
    ordner.mkdir()

    def beleg(nr, art, datum, inhalt, papiere=(), fassung_von=None, pfad=None):
        pfad = pfad or f"{nr:02x}/{nr:064x}.pdf"
        if pfad and not pfad.startswith(".."):
            (ordner / pfad).parent.mkdir(exist_ok=True)
            (ordner / pfad).write_bytes(inhalt)
        con.execute("INSERT INTO dokument(id, sha256, dateiname, pfad, quelle, belegart, belegdatum, fassung_von) "
                    "VALUES (?,?,?,?, 'upload', ?, ?, ?)", (nr, f"{nr:064x}", "geheim-name.pdf", pfad, art, datum, fassung_von))
        for i, p in enumerate(papiere):
            b = m.roh(con, "dividende", datum or "2024-01-01", papier_id=p, netto_ct=100, brutto_ct=100)
            con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle) VALUES (?,?,?)", (b, nr, "haupt" if i == 0 else "bestaetigung"))
    return con, ordner, beleg


def _zip(con, ordner, **kw):
    teile = list(export_belege.strom(con, ordner, **kw))
    return teile, zipfile.ZipFile(io.BytesIO(b"".join(teile)))


def test_namen_lesbar_und_eindeutig(lage):
    con, ordner, beleg = lage
    beleg(1, "abrechnung", "2024-03-12", b"%PDF-1 a", [1])
    beleg(2, "abrechnung", "2024-03-12", b"%PDF-1 b", [1])       # gleiche Angaben, anderer Beleg
    beleg(3, "bericht", "2024-09-30", b"%PDF-1 c", [1, 2])
    beleg(4, "kontoauszug", None, b"%PDF-1 d")
    beleg(5, "abrechnung", "2024-03-12", b"%PDF-1 e", fassung_von=1)
    _, z = _zip(con, ordner)
    namen = sorted(z.namelist())
    assert namen == ["2024-03-12_abrechnung_ZZ00NORD0002_1.pdf", "2024-03-12_abrechnung_ZZ00NORD0002_2.pdf",
                     "2024-03-12_abrechnung_ZZ00NORD0002_5-fassung.pdf", "2024-09-30_bericht_mehrere-papiere_3.pdf",
                     "ohne-datum_kontoauszug_ohne-papier_4.pdf"]
    assert z.read("2024-03-12_abrechnung_ZZ00NORD0002_2.pdf") == b"%PDF-1 b" and z.testzip() is None
    assert all("geheim" not in n for n in namen)   # Dateinamen der Nutzer kommen nicht vor


def test_strom_in_kleinen_stuecken(lage):
    con, ordner, beleg = lage
    gross = os.urandom(5_000_000)
    beleg(1, "abrechnung", "2024-03-12", gross, [1])
    teile, z = _zip(con, ordner)
    assert max(map(len, teile)) <= 2 * export_belege.STUECK and len(teile) > 50
    assert z.read(z.namelist()[0]) == gross


def test_fehlende_datei_wird_gemeldet_nicht_verschwiegen(lage):
    con, ordner, beleg = lage
    beleg(1, "abrechnung", "2024-03-12", b"%PDF-1 a", [1])
    beleg(2, "abrechnung", "2024-03-13", b"x", [1])
    (ordner / f"02/{2:064x}.pdf").unlink()
    _, z = _zip(con, ordner)
    assert "FEHLT.txt" in z.namelist() and b"2024-03-13_abrechnung_ZZ00NORD0002_2.pdf" in z.read("FEHLT.txt")
    assert len(z.namelist()) == 2


def test_pfad_aus_dem_ordner_heraus_wird_nie_gelesen(lage, tmp_path):
    con, ordner, beleg = lage
    (tmp_path / "geheim.txt").write_bytes(b"nicht ausliefern")
    beleg(1, "abrechnung", "2024-03-12", b"", [1], pfad="../geheim.txt")
    _, z = _zip(con, ordner)
    assert b"nicht ausliefern" not in b"".join(z.read(n) for n in z.namelist())


def test_leerer_bestand_ist_ein_gueltiges_zip(lage):
    con, ordner, _ = lage
    _, z = _zip(con, ordner)
    assert z.namelist() == []

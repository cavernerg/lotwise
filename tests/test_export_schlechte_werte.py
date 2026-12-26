"""Kein einzelner Wert, den Lotwise selbst gespeichert hat, macht den eigenen Gesamtexport unspielbar: Beim Speichern bleibt ein
unbrauchbarer Wert weg, und steht er schon in einem Bestand, kommt der Rest trotzdem vollständig an. Nur erfundene Daten."""
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from lotwise import db, waehrung
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, datei_gesamt, offen
from lotwise.kern.buchen import Ungueltig
from lotwise.kurse import indizes
from lotwise.lesen import formate
from lotwise.web import eingaben
from tests import test_einlesen_muster as m

UNMOEGLICH = "2026-02-31"
RIESIG = "99999999999999.00"          # mehr Cent, als ein Betrag haben darf


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "q.sqlite")
    m.nummern_eintragen(c)
    indizes.einrichten(c)                                  # wie ein frisch angelegtes Konto; das Einspielen legt sie auch an
    c.commit()
    yield c
    c.close()


def ein(con, tmp_path, e):
    return annahme.einreichen(con, [("beleg.pdf", m.datei(e))], tmp_path / "belege", lesen=m.lesen)["dateien"][0]


def auszug(**werte):
    e = m.kontoauszug([m.umsatz("2026-03-10", "500.00", "einzahlung")])
    e["auszug"].update(werte)
    return e


def bericht(**werte):
    e = m.bestandsbericht([m.position(m.ISIN["nord"], "40")])
    e["bestand"][0].update(werte)
    return e


def inhalt(con):
    """Alle Tabellen als {Tabelle: [{Spalte: Wert}]}, ohne die Zähler des Betriebs."""
    aus = {t: sorted((dict(r) for r in con.execute(f'SELECT * FROM "{t}"')), key=repr) for t in export_gesamt.tabellen(con)}
    aus["einstellung"] = [r for r in aus["einstellung"] if r["schluessel"] not in (*export_gesamt.BETRIEB, "datenstand")]
    return aus


def zurueck(con, tmp_path):
    ziel = db.oeffnen(tmp_path / "ziel.sqlite")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    return ziel


def wert(con, tabelle, spalte):
    return con.execute(f"SELECT {spalte} FROM {tabelle} ORDER BY rowid LIMIT 1").fetchone()[0]


# --- Beim Speichern ---

def test_beleg_mit_unmoeglichem_datum_laesst_den_gesamtexport_einspielbar(con, tmp_path):
    r = ein(con, tmp_path, m.abrechnung(datum=UNMOEGLICH, belegdatum=UNMOEGLICH))
    assert r["ergebnis"] == "pruefliste" and wert(con, "dokument", "belegdatum") is None
    assert json.loads(wert(con, "extrakt", "daten"))["belegdatum"] == UNMOEGLICH          # wie gelesen, dort bleibt es sichtbar
    assert inhalt(zurueck(con, tmp_path)) == inhalt(con)


def test_neu_gelesener_beleg_mit_unmoeglichem_datum_behaelt_das_bisherige(con, tmp_path):
    dok = ein(con, tmp_path, m.abrechnung(belegdatum="2026-03-13"))["dokument_id"]
    neu = m.lesen(m.datei(m.abrechnung(belegdatum=UNMOEGLICH, leser_version="neu")))
    annahme.neu_lesen(con, dok, tmp_path / "belege", lesen=lambda _: neu)
    assert m.zahl(con, "SELECT count(*) FROM extrakt") == 2 and wert(con, "dokument", "belegdatum") == "2026-03-13"


@pytest.mark.parametrize("e, tabelle, spalte", [
    (lambda: auszug(von="0026-03-01"), "kontoauszug", "von"),
    (lambda: auszug(bis="0026-03-31"), "kontoauszug", "bis"),
    (lambda: auszug(saldo_alt_datum=UNMOEGLICH), "kontoauszug", "saldo_alt_datum"),
    (lambda: auszug(saldo_alt=RIESIG), "kontoauszug", "saldo_alt_kw"),
    (lambda: auszug(saldo_neu=RIESIG), "kontoauszug", "saldo_neu_kw"),
    (lambda: bericht(datum_letzte_buchung=UNMOEGLICH), "bestand_bank", "datum_letzte_buchung"),
    (lambda: bericht(kurs="9" * 16), "bestand_bank", "kurs"),
], ids=["von", "bis", "saldo_alt_datum", "saldo_alt", "saldo_neu", "letzte_buchung", "bankkurs"])
def test_unbrauchbarer_wert_eines_auszugs_bleibt_leer(con, tmp_path, e, tabelle, spalte):
    ein(con, tmp_path, e())
    assert m.zahl(con, f"SELECT count(*) FROM {tabelle}") == 1 and wert(con, tabelle, spalte) is None
    assert inhalt(zurueck(con, tmp_path)) == inhalt(con)


def test_depotauszug_mit_unmoeglichem_stichtag_kommt_in_die_pruefliste(con, tmp_path):
    r = ein(con, tmp_path, bericht(stichtag=UNMOEGLICH))
    assert r["ergebnis"] == "pruefliste" and m.zahl(con, "SELECT count(*) FROM bestand_bank") == 0
    text, daten = con.execute("SELECT text, daten FROM pruefpunkt").fetchone()
    assert "Stichtag" in text and UNMOEGLICH in daten
    assert inhalt(zurueck(con, tmp_path)) == inhalt(con)


def test_nullzeichen_kommt_weder_aus_der_oberflaeche_noch_aus_einem_pdf():
    with pytest.raises(Ungueltig):
        eingaben.pruefe({"buchung": {"notiz": "a\0b"}})
    text = SimpleNamespace(seiten=1, zeilen=[(1, 1, "MUSTER\0 AG", None)])
    assert formate.Zeilen(text).glatt == ["=== Seite 1 ===", "MUSTER AG"]


@pytest.mark.parametrize("name", ["a" * 199 + " b.pdf", "x" * 300, " a.pdf ", "\u200b", "a/b\\c.pdf"])
def test_dateiname_bleibt_beim_zweiten_mal_gleich(name):
    einmal = annahme.dateiname(name)
    assert annahme.dateiname(einmal) == einmal and len(einmal) <= 200


# --- Steht der Wert schon im Bestand ---

@pytest.fixture
def voll(con, tmp_path):
    for e in (m.abrechnung(waehrung_fw=None), auszug(), bericht()):
        ein(con, tmp_path, e)
    db.schreibe(con, lambda c: c.execute("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (1, '2026-03-13', 'hand', 25, 'EUR', 'ok')"))
    return con


LEER = [("dokument", "belegdatum", UNMOEGLICH), ("dokument", "belegdatum", "0202-01-05"),
        ("kontoauszug", "von", "0026-03-01"), ("kontoauszug", "bis", "0026-03-31"), ("kontoauszug", "saldo_alt_datum", UNMOEGLICH),
        ("kontoauszug", "saldo_alt_kw", 10**16), ("kontoauszug", "saldo_neu_kw", 10**16),
        ("bestand_bank", "datum_letzte_buchung", UNMOEGLICH), ("bestand_bank", "kurs", 1e16)]
BLEIBT = [("dokument", "belegdatum", "1026-05-05"), ("bestand_bank", "stichtag", "1026-05-05"),
          ("buchung", "datum", "1026-05-05"), ("kontobewegung", "buchungstag", "2999-12-31"), ("kurs", "datum", "2999-12-31"),
          ("papier", "waehrung", "ZAc"), ("kurs", "waehrung", "ZAc"), ("buchung", "waehrung_fw", "usd"), ("buchung", "kurs_waehrung", "Stück"),
          ("papier", "isin", "ZZ ÄLT/1")]
GEKUERZT = [("papier", "name", "Muster\0 AG", "Muster AG"), ("buchung", "notiz", "a\0b", "ab"), ("kontobewegung", "text", "a\0b", "ab"),
            ("dokument", "dateiname", "a" * 199 + " ", "a" * 199)]


@pytest.mark.parametrize("tabelle, spalte, alt, neu", [*((*x, None) for x in LEER), *((*x, x[2]) for x in BLEIBT), *GEKUERZT])
def test_schon_gespeicherter_wert_haelt_das_einspielen_nicht_auf(voll, tmp_path, tabelle, spalte, alt, neu):
    zeile = m.zahl(voll, f"SELECT min({'papier_id' if tabelle == 'kurs' else 'rowid' if tabelle == 'kontoauszug' else 'id'}) FROM {tabelle}")
    schluessel = {"kurs": "papier_id", "kontoauszug": "rowid"}.get(tabelle, "id")
    db.schreibe(voll, lambda c: c.execute(f"UPDATE {tabelle} SET {spalte} = ? WHERE {schluessel} = ?", (alt, zeile)))
    db.schreibe(voll, lambda c: offen.nachbewerten(c, alle=True))          # das Einspielen prüft auch alle Belege
    vorher = inhalt(voll)
    treffer = [r for r in vorher[tabelle] if r[spalte] == alt]
    assert len(treffer) == 1
    treffer[0][spalte] = neu                               # nur dieses Feld ist danach anders
    nachher = inhalt(zurueck(voll, tmp_path))
    for t in vorher:
        assert sorted(map(repr, nachher[t])) == sorted(map(repr, vorher[t])), t


def test_zeile_mit_unmoeglichem_stichtag_bleibt_beim_einspielen_weg(voll, tmp_path):
    voll.execute("UPDATE bestand_bank SET stichtag = ?", (UNMOEGLICH,))
    voll.execute("UPDATE abgleich SET stichtag = ?", (UNMOEGLICH,))
    voll.commit()
    ziel = zurueck(voll, tmp_path)
    assert m.zahl(ziel, "SELECT count(*) FROM bestand_bank") == 0 == m.zahl(ziel, "SELECT count(*) FROM abgleich")
    assert m.zahl(ziel, "SELECT count(*) FROM extrakt") == m.zahl(voll, "SELECT count(*) FROM extrakt") == 3
    assert m.zahl(ziel, "SELECT count(*) FROM buchung") == m.zahl(voll, "SELECT count(*) FROM buchung")


def test_eingespielte_falsche_waehrung_steht_im_abgleich(voll, tmp_path):
    db.schreibe(voll, lambda c: c.execute("UPDATE papier SET waehrung = 'ZAc' WHERE id = 1"))
    assert [x["feld"] for x in waehrung.ungueltige(zurueck(voll, tmp_path))] == ["papier.waehrung"]


@pytest.mark.parametrize("tabelle, spalte, w", [
    ("dokument", "belegdatum", "gestern"), ("dokument", "belegdatum", "2026-2-31"),
    ("kontoauszug", "von", "x"), ("bestand_bank", "stichtag", "2026"), ("bestand_bank", "datum_letzte_buchung", "<b>"),
    ("buchung", "ex_tag", UNMOEGLICH), ("buchung", "zeit", "24:00:00"), ("buchung", "netto_ct", 10**15), ("papier", "isin", "ZZ\n1"),
    ("papier", "waehrung", "U\n1"), ("buchung", "kurs_waehrung", "x" * 101), ("bestand_bank", "kurs_waehrung", "usd"),
    ("dokument", "dateiname", "a/b.pdf")])
def test_was_lotwise_nie_speichert_wird_weiter_abgelehnt(tabelle, spalte, w):
    assert datei_gesamt._wert(tabelle, spalte, datei_gesamt._altbestand(tabelle, spalte, w))


def test_einstellungen_die_niemand_mehr_liest_gehen_nicht_mit(con, tmp_path):
    """Eine Datenbank kann sie noch enthalten; ein Export, der sie nennt, lässt sich trotzdem einspielen."""
    vorher = inhalt(con)
    alt = {"selbst_zugaenge": '{"3": 1}', "wieder_geoeffnet": "[4]"}
    con.executemany("INSERT INTO einstellung(schluessel, wert) VALUES (?, ?)", alt.items())
    con.commit()
    datei = b"".join(export_gesamt.strom(con))
    assert not any(s.encode() in zipfile.ZipFile(io.BytesIO(datei)).read("einstellung.jsonl") for s in alt)
    with pytest.MonkeyPatch.context() as mp:                              # so gab ihn eine Fassung aus, die beide nicht ausnahm
        mp.setitem(export_gesamt.FILTER, "einstellung", " WHERE schluessel <> 'vergleichsindizes_vorgaben'")
        mit = b"".join(export_gesamt.strom(con))
    assert all(s.encode() in zipfile.ZipFile(io.BytesIO(mit)).read("einstellung.jsonl") for s in alt)
    for i, d in enumerate((datei, mit)):
        ziel = db.oeffnen(tmp_path / f"ziel{i}.sqlite")
        datei_gesamt.einspielen(ziel, d)
        assert inhalt(ziel) == vorher and not ziel.execute("SELECT 1 FROM einstellung WHERE schluessel IN ('selbst_zugaenge', 'wieder_geoeffnet')").fetchone()
        ziel.close()

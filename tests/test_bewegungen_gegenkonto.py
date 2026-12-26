"""Eigene Konten im Verwendungszweck: eine IBAN oder Kontonummer, die ein erfasstes Bankkonto ist, steht in gegen_konto; eine fremde
nicht. Unabhängig davon, in welcher Reihenfolge die Auszüge ankommen. Alles erfunden, IBAN zur Laufzeit gerechnet."""
import pytest

from lotwise import db
from lotwise.einlesen import annahme
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb

EIGEN, GIRO, FREMD = "9999999 03", "9999999 05", "8888888 05"


def _vierer(iban):
    return " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))


def _auszug(konto, zeilen, waehrung="EUR"):
    us = []
    for i, (text, kategorie) in enumerate(zeilen):
        u = m.umsatz(f"2026-03-{i + 2:02d}", "-1.00", kategorie, vorgang="SEPA Überweisung an")
        u["text"] = text
        us.append(u)
    e = m.kontoauszug(us, konto=konto)
    e["auszug"]["waehrung"] = waehrung
    return e


def _lesen(tmp_path, *extrakte, einzeln=False):
    con = m.leer(tmp_path / "d.sqlite")
    dateien = [(f"{i}.pdf", m.datei(e, salz=str(i))) for i, e in enumerate(extrakte)]
    for teil in ([[x] for x in dateien] if einzeln else [dateien]):
        annahme.einreichen(con, teil, tmp_path / "b", lesen=m.lesen)
    return con


def _gegen(con, konto=EIGEN):
    return [r[0] for r in con.execute("""SELECT gegen_konto FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto
                                         WHERE k.nummer = ? ORDER BY buchungstag""", (konto.replace(" ", ""),))]


def _faelle():
    giro, fremd = kb.iban(GIRO), kb.iban(FREMD)
    voll = GIRO.replace(" ", "")
    falsch = giro[:-1] + str((int(giro[-1]) + 1) % 10)
    return [
        (f"Erika Mustermann IBAN {giro} Sparen", "zahlungsverkehr", voll),
        (f"Erika Mustermann IBAN {_vierer(giro)} Sparen", "zahlungsverkehr", voll),
        (f"Übertrag auf Konto {GIRO}", "uebertrag", voll),
        ("Übertrag auf Konto 999 9999999 05", "uebertrag", voll),
        (f"Übertrag auf {voll}", "uebertrag", voll),
        (f"Beispielladen IBAN {fremd} Einkauf", "zahlungsverkehr", None),
        (f"Beispielladen IBAN {fremd} für Konto {GIRO}", "zahlungsverkehr", None),          # die IBAN nennt den Empfänger
        (f"Beispielladen IBAN {falsch} Einkauf", "zahlungsverkehr", None),                    # Prüfziffer falsch
        (f"Erika Mustermann IBAN {kb.iban(EIGEN)}", "zahlungsverkehr", None),                 # das Konto selbst
        (f"Rechnung 1{voll}7 Einkauf", "zahlungsverkehr", None),                             # nur Teil einer längeren Zahl
        ("Einkauf", "zahlungsverkehr", None),
        (f"BEISPIEL AG {GIRO}", "kauf", None),                                                # Wertpapierzeile
    ]


@pytest.mark.parametrize("folge", ["eigenes_zuerst", "giro_zuerst", "zusammen"])
def test_gegenkonto_erkannt_in_jeder_reihenfolge(tmp_path, folge):
    faelle = _faelle()
    a, b = _auszug(EIGEN, [f[:2] for f in faelle]), _auszug(GIRO, [("Einkauf", "zahlungsverkehr")])
    con = _lesen(tmp_path, *((b, a) if folge == "giro_zuerst" else (a, b)), einzeln=folge != "zusammen")
    assert _gegen(con) == [f[2] for f in faelle]
    assert _gegen(con, GIRO) == [None]


def test_kein_gegenkonto_ohne_erfasstes_bankkonto(tmp_path):
    con = _lesen(tmp_path, _auszug(EIGEN, [f[:2] for f in _faelle()]))
    assert set(_gegen(con)) == {None}


def test_gegenkonto_mit_zwei_eigenen_nummern_bleibt_offen(tmp_path):
    con = _lesen(tmp_path, _auszug(GIRO, []), _auszug("9999999 04", []), _auszug(EIGEN, [(f"Von {GIRO} an 9999999 04", "uebertrag")]))
    assert _gegen(con) == [None]


def test_muster_alle_ueberweisungen_kennen_ihr_gegenkonto(tmp_path):
    con = m.leer(tmp_path / "d.sqlite")
    erw = kb.einrichten(con, tmp_path / "b")
    for hier, dort in (("999999903", "999999905"), ("999999905", "999999903")):
        zeilen = con.execute("""SELECT b.gegen_konto, b.gegenpartei, b.text, b.suchtext FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto
                                WHERE k.nummer = ? AND b.vorgang LIKE 'SEPA % an' OR k.nummer = ? AND b.vorgang LIKE 'SEPA % von'""",
                             (hier, hier)).fetchall()
        assert zeilen and {(z[0], z[1]) for z in zeilen} == {(dort, kb.INHABER)}
    texte = " ".join(r[0] or "" for r in con.execute("SELECT text FROM kontobewegung"))
    assert all(t in texte for t in erw["texte"])
    assert {r[0] for r in con.execute("SELECT gegenpartei FROM kontobewegung WHERE gegenpartei <> ?", (kb.INHABER,))} == set(erw["gegenparteien"])
    assert con.execute("SELECT count(*) FROM kontobewegung WHERE suchtext LIKE '%zettelwerk%lohn%' OR suchtext LIKE '%lohn%zettelwerk%'").fetchone()[0] == 2


def test_dokument_gibt_keinen_text_privater_zeilen_heraus(tmp_path):
    """Die Einzelansicht eines Belegs braucht die Texte privater Zeilen nicht: sie nennt sie nicht; die der Wertpapierzeilen bleiben."""
    from lotwise.web import routen_dokumente
    con = m.leer(tmp_path / "d.sqlite")
    erw = kb.einrichten(con, tmp_path / "b")
    alles = "".join(str(routen_dokumente.einzeln(erw["dokumente"][n], con)) for n in ("g01", "e03", "e10"))
    for x in (*erw["texte"], *erw["gegenparteien"], kb.INHABER, *erw["iban"].values()):
        assert x not in alles, x
    assert "WERTPAPIER-KAUF" in alles and "BEISPIEL AG INHABER-AKTIEN" in alles


def test_neues_bankkonto_aendert_nur_das_gegenkonto(tmp_path):
    """Kommt das zweite Konto später dazu, bleiben Art von Hand und Notiz der schon erfassten Zeilen."""
    con = _lesen(tmp_path, _auszug(EIGEN, [(f"Übertrag auf Konto {GIRO}", "uebertrag")]))
    db.schreibe(con, lambda c: c.execute("UPDATE kontobewegung SET art = 'zins', art_quelle = 'hand', notiz = 'meine'"))
    annahme.einreichen(con, [("b.pdf", m.datei(_auszug(GIRO, []), salz="b"))], tmp_path / "b", lesen=m.lesen)
    assert tuple(con.execute("SELECT gegen_konto, art, art_quelle, notiz FROM kontobewegung").fetchone()) == ("999999905", "zins", "hand", "meine")

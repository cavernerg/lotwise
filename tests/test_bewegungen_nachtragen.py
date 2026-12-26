"""Kontobewegungen im Hintergrund nachtragen (nach dem Update auf Regelfassung 20): Ergebnis wie frisch eingelesen, Abbruch
und Neustart, zweiter Lauf ändert nichts, Sicherung, gleichzeitiger Upload, Abschnitte nach Dauer, alle Auszüge außer
ausgeblendeten Konten, Reihenfolge, Status, Log ohne Musterwerte."""
import contextlib
import logging
import sqlite3
import threading

import pytest

from lotwise import db
from lotwise.einlesen import annahme, bewegungen, nachpruefung, nachtragen
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb

SALZ = "00112233445566778899aabbccddeeff"
NEU = ("kontobewegung_fundstelle", "kontobewegung", "kontoauszug", "bankkonto")


def _muster(tmp, gross=False):
    con = m.leer(tmp / "depot.sqlite")
    con.execute("INSERT INTO einstellung(schluessel, wert) VALUES ('schluessel_salz', ?)", (f'"{SALZ}"',))
    erw = kb.einrichten(con, tmp / "belege", gross=gross)
    return con, erw


def _stand(con):
    """Bewegungen über ihren Schlüssel (Ids hängen von der Reihenfolge ab), Fundstellen, Auszüge, Bankkonten."""
    return (sorted(tuple(r) for r in con.execute(
                """SELECT schluessel, k.nummer, buchungstag, valuta, betrag_kw, b.waehrung, betrag_ct, saldo_kw, vorgang, text, bankkategorie,
                          wertpapier, art, art_quelle FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto""")),
            sorted(tuple(r) for r in con.execute("""SELECT f.dokument_id, f.position, b.schluessel, f.saldo_kw FROM kontobewegung_fundstelle f
                                                    JOIN kontobewegung b ON b.id = f.bewegung_id""")),
            sorted(tuple(r) for r in con.execute("""SELECT a.dokument_id, k.nummer, k.waehrung, a.nummer, von, bis, saldo_alt_kw, saldo_alt_datum,
                                                    saldo_neu_kw, sicher, erfasst FROM kontoauszug a JOIN bankkonto k ON k.id = a.konto""")),
            sorted(tuple(r) for r in con.execute("SELECT nummer, waehrung, name, umfang, ausgeblendet FROM bankkonto")))   # Ids je Reihenfolge


def _als_version_1(con):
    """Stand nach dem Update: Belege und Extrakte da, Tabellen der Kontobewegungen leer, Regelfassung 9."""
    for t in NEU:
        con.execute(f"DELETE FROM {t}")
    con.execute("UPDATE einstellung SET wert = '9' WHERE schluessel = 'regeln_fassung'")
    con.commit()


@pytest.fixture
def muster(tmp_path):
    con, erw = _muster(tmp_path)
    frisch = _stand(con)
    _als_version_1(con)
    yield con, erw, frisch, tmp_path
    con.close()


def _update(con, **kw):
    """Was der Zeitplan nach dem Update tut: Neuprüfung (merkt das Nachtragen vor), dann der Nachtragslauf."""
    nachpruefung.lauf(con)
    return nachtragen.lauf(con, **kw)


def test_wie_frisch_eingelesen_und_zweiter_lauf_aendert_nichts(muster):
    con, erw, frisch, tmp = muster
    assert nachpruefung.REGELN_FASSUNG >= 20
    assert nachtragen.status(con) is None
    aus = _update(con)
    assert aus["fehler"] == 0 and aus["fertig"] == aus["gesamt"] > 0
    assert _stand(con) == frisch
    assert nachtragen.status(con) is None and not nachtragen.faellig(con)
    stand = db.datenstand(con)
    assert nachtragen.lauf(con) is None and db.datenstand(con) == stand
    nachtragen.anstossen(con)                         # auch ausdrücklich angestoßen: nichts mehr zu tun
    nachtragen.lauf(con)
    assert _stand(con) == frisch
    assert len(list((tmp / "sicherung").glob("vor-kontobewegungen-*.sqlite"))) == 1


def test_abbruch_und_neustart(muster, monkeypatch):
    con, erw, frisch, tmp = muster
    echt, n = bewegungen.erfassen, {"aufrufe": 0}

    def bricht_ab(c, dok, **kw):
        n["aufrufe"] += 1
        if n["aufrufe"] == 9:
            raise KeyboardInterrupt                     # Container hält mitten im Lauf
        return echt(c, dok, **kw)
    monkeypatch.setattr(bewegungen, "erfassen", bricht_ab)
    monkeypatch.setattr(nachtragen, "ERSTER_ABSCHNITT", 4)
    with pytest.raises(KeyboardInterrupt):
        _update(con)
    mitten = con.execute("SELECT count(*) FROM kontoauszug").fetchone()[0]
    assert 0 < mitten < len(frisch[2])
    st = nachtragen.status(con)
    assert st["laeuft"] and st["schritt"] == "erfassen" and st["fertig"] == mitten < st["gesamt"]
    monkeypatch.setattr(bewegungen, "erfassen", echt)
    nachtragen.lauf(con)                                # Neustart: setzt fort
    assert _stand(con) == frisch and nachtragen.status(con) is None
    assert len(list((tmp / "sicherung").glob("vor-kontobewegungen-*.sqlite"))) == 1          # nur einmal gesichert


def test_alle_auszuege_ausser_ausgeblendeten_und_reihenfolge(muster, monkeypatch):
    con, erw, frisch, _ = muster
    nummer = kb.KONTEN["05"][0].replace(" ", "")
    giro = con.execute("INSERT INTO bankkonto(nummer, waehrung, umfang) VALUES (?, 'EUR', 'aus')", (nummer,)).lastrowid
    con.commit()
    reihe, echt = [], bewegungen.erfassen
    monkeypatch.setattr(bewegungen, "erfassen", lambda c, dok, **kw: (reihe.append(dok), echt(c, dok, **kw))[1])
    _update(con)
    d = erw["dokumente"]
    assert con.execute("SELECT count(*) FROM kontobewegung WHERE konto = ?", (giro,)).fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM kontoauszug WHERE konto = ?", (giro,)).fetchone()[0] == 2       # nur die Abdeckung
    for name in ("e01", "e11", "i01"):                  # heute „ohne Wertpapierumsatz“ bzw. „Konto ignoriert“
        assert con.execute("SELECT count(*) FROM kontobewegung_fundstelle WHERE dokument_id = ?", (d[name],)).fetchone()[0], name
    verrechnung = {d[x.name] for x in erw["plan"] if x.konto in ("03", "04") and x.name in d}
    assert max(reihe.index(x) for x in verrechnung if x in reihe) < min(i for i, x in enumerate(reihe) if x not in verrechnung)
    e03 = [dok for dok in reihe if dok in (d["e13"], d["e11"], d["e10"], d["e01"])]
    assert e03 == [d["e13"], d["e11"], d["e10"], d["e01"]]                             # je Konto neueste zuerst


def test_abschnitte_nach_dauer(tmp_path, monkeypatch):
    """Großes Muster (360 Auszüge): kleine Abschnitte je eigener Sperre; die Größe folgt der Dauer (ZIEL_S), nie mehr als 200."""
    con, _ = _muster(tmp_path, gross=True)
    _als_version_1(con)
    groessen, n = [], {"in": 0}

    @contextlib.contextmanager
    def sperre():
        n["in"] += 1
        yield
    echt = nachtragen._abschnitt
    monkeypatch.setattr(nachtragen, "_abschnitt", lambda con_, teil, *a: (groessen.append(len(teil)), echt(con_, teil, *a))[1])
    _update(con, sperre=sperre)
    assert sum(groessen) == con.execute("SELECT count(*) FROM kontoauszug").fetchone()[0] >= 360
    assert len(groessen) >= 2 and groessen[0] == nachtragen.ERSTER_ABSCHNITT and max(groessen) <= 200
    assert n["in"] >= len(groessen)                     # jeder Abschnitt unter eigener Sperre
    _als_version_1(con)
    groessen.clear()
    monkeypatch.setattr(annahme, "ZIEL_S", 1e-6)        # sehr kurzes Ziel: Abschnitte schrumpfen auf einen Auszug
    monkeypatch.setattr(annahme, "PAUSE_S", 0)
    _update(con, sperre=sperre)
    assert groessen[0] == nachtragen.ERSTER_ABSCHNITT and set(groessen[1:]) == {1}


def test_upload_waehrend_des_laufs_genau_einmal(muster, monkeypatch):
    con, erw, frisch, tmp = muster
    sperre, erster = threading.Lock(), threading.Event()
    monkeypatch.setattr(nachtragen, "ERSTER_ABSCHNITT", 2)
    monkeypatch.setattr(annahme, "PAUSE_S", 0.2)
    echt = nachtragen._abschnitt

    def abschnitt(con_, teil, *a):
        r = echt(con_, teil, *a)
        erster.set()
        return r
    monkeypatch.setattr(nachtragen, "_abschnitt", abschnitt)
    nachpruefung.lauf(con)
    t = threading.Thread(target=nachtragen.lauf, args=(con,), kwargs={"sperre": lambda: sperre})
    t.start()
    assert erster.wait(30)
    g02 = next(x for x in erw["plan"] if x.name == "g02")
    g03 = kb.Auszug("g03", "05", "2025-03-01", "2025-03-31", "3", [kb.Zeile("2025-03-03", "3210.00", ["Lohn"], "SEPA Gutschrift"),
                                                                  kb.Zeile("2025-03-04", "-950.00", ["Miete"], "SEPA Lastschrift")],
                    alt=g02.neu)
    zweite = db.oeffnen(tmp / "depot.sqlite")
    with sperre:
        neu = annahme.einreichen(zweite, [("g03.pdf", g03.pdf())], tmp / "belege", lesen=kb._lesen)["dateien"][0]["dokument_id"]
    zweite.close()
    t.join(60)
    assert not t.is_alive()
    assert con.execute("SELECT count(*) FROM kontobewegung_fundstelle WHERE dokument_id = ?", (neu,)).fetchone()[0] == 2
    assert len(_stand(con)[0]) == len(frisch[0]) + 2
    assert con.execute("SELECT count(*) FROM kontobewegung GROUP BY schluessel HAVING count(*) > 1").fetchone() is None


def test_status_in_der_api_form(muster):
    con, *_ = muster
    nachpruefung.lauf(con)
    st = nachtragen.status(con)
    assert set(st) == {"schritt", "fertig", "gesamt", "fehler", "laeuft"} and st["laeuft"] and st["fertig"] == 0 < st["gesamt"]


def test_log_ohne_musterwerte(muster, caplog):
    con, erw, *_ = muster
    caplog.set_level(logging.DEBUG)
    _update(con)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "nachtragen" in text
    for wert in [*erw["gegenparteien"], *erw["texte"], *erw["iban"].values(), "9999999", "3210", "950", "Erika", "Mustermann"]:
        assert wert not in text, wert


@pytest.mark.parametrize("sichern, stamm", [(nachtragen.sichern, "vor-kontobewegungen"), (nachpruefung.sichern, "vor-nachpruefung")])
def test_abgebrochene_sicherung_hinterlaesst_keine_datei(tmp_path, sichern, stamm):
    """Bricht die Kopie ab (Datenträger voll), bleibt nichts liegen, das wie eine Sicherung aussieht, und der Fehler kommt an."""
    con = m.leer(tmp_path / "d.sqlite")
    kb.einrichten(con, tmp_path / "belege")
    ordner = tmp_path / "sicherung"
    vorher = set(ordner.glob("*")) if ordner.exists() else set()
    con.set_progress_handler(lambda: 1, 50)                                       # SQLite bricht die Anweisung mittendrin ab
    with pytest.raises(sqlite3.OperationalError):
        sichern(con)
    con.set_progress_handler(None, 0)
    assert set(ordner.glob("*")) == vorher
    sichern(con)
    [neu] = set(ordner.glob("*")) - vorher
    assert neu.name.startswith(stamm) and neu.suffix == ".sqlite" and neu.stat().st_size > 10_000
    con.close()

"""Nach einem Update mit neuer Regelfassung prüft die App einmal selbst nach: Sicherung vorher (die letzten zwei bleiben),
automatisch gebuchte Zeilen berichtigen sich, das Ergebnis gleicht einem frischen Import und steht als Hinweis bereit."""
import pytest

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import nachpruefung, offen
from tests.test_einlesen_erstattung_reihenfolge import SCHRITTE, _ablauf, _alte_regel, _offen, _steuer


def _stand(con):
    return (_steuer(con), sorted(tuple(r) for r in con.execute("SELECT art, unterart FROM pruefpunkt WHERE status = 'offen'")))


def test_update_berichtigt_wie_ein_frischer_import(tmp_path):
    (tmp_path / "frisch").mkdir()
    (tmp_path / "alt").mkdir()
    frisch = _ablauf(tmp_path / "frisch", SCHRITTE, ("depot_neu", "Zweitdepot"))
    con = _ablauf(tmp_path / "alt", SCHRITTE, ("depot_neu", "Zweitdepot"))
    _alte_regel(con)                                            # Bestand mit der alten Regel gebucht
    con.execute("UPDATE einstellung SET wert = '1' WHERE schluessel = 'regeln_fassung'")
    con.execute("INSERT OR IGNORE INTO einstellung(schluessel, wert) VALUES ('regeln_fassung', '1')")
    con.commit()
    assert nachpruefung.faellig(con)
    aus = nachpruefung.lauf(con)
    assert aus["berichtigt"] == 1 and aus["fragen_neu"] == 0 and aus["fassung"] == nachpruefung.REGELN_FASSUNG
    assert _stand(con) == _stand(frisch) and offen.offene_vorgaenge(con) == []
    assert not nachpruefung.faellig(con) and nachpruefung.lauf(con) is None          # nur einmal
    assert nachpruefung.ergebnis(con)["berichtigt"] == 1
    sicherungen = list((tmp_path / "alt" / "sicherung").glob("vor-nachpruefung-*.sqlite"))
    assert len(sicherungen) == 1


def test_je_fassung_eine_sicherung_und_hoechstens_zwei(tmp_path, monkeypatch):
    con = _ablauf(tmp_path, ("auszug",), ("depot_neu", "Zweitdepot"))
    for fassung in (101, 101, 102, 103, 103):
        monkeypatch.setattr(nachpruefung, "REGELN_FASSUNG", fassung)
        nachpruefung.sichern(con)
    assert [p.name[:20] for p in sorted((tmp_path / "sicherung").iterdir())] == ["vor-nachpruefung-102", "vor-nachpruefung-103"]


def test_wiederholt_scheiternde_neupruefung_behaelt_den_stand_vor_dem_update(tmp_path, monkeypatch):
    import sqlite3
    con = _ablauf(tmp_path, SCHRITTE, ("depot_neu", "Zweitdepot"))
    con.execute("UPDATE einstellung SET wert = '1' WHERE schluessel = 'regeln_fassung'")
    con.execute("INSERT OR IGNORE INTO einstellung(schluessel, wert) VALUES ('regeln_fassung', '1')")
    vorher = db.datenstand(con)

    def kaputt(c):
        raise ValueError
    monkeypatch.setattr(nachpruefung, "bankkurse_je_zeitraum", kaputt)      # die Schritte davor sind dann schon gespeichert
    for _ in range(4):
        with pytest.raises(ValueError):
            nachpruefung.lauf(con)
    (kopie,) = (tmp_path / "sicherung").glob("vor-nachpruefung-*")
    k = sqlite3.connect(kopie)
    assert db.datenstand(con) > vorher == db.datenstand(k)
    k.close()


def test_abgebrochene_kopie_zaehlt_nicht(tmp_path):
    con = _ablauf(tmp_path, ("auszug",), ("depot_neu", "Zweitdepot"))
    ordner = tmp_path / "sicherung"
    ordner.mkdir(exist_ok=True)
    (ordner / "vor-nachpruefung.tmp").write_bytes(b"halb")
    nachpruefung.sichern(con)
    assert [p.suffix for p in ordner.iterdir()] == [".sqlite"]


def test_leeres_konto_merkt_nur_die_fassung(tmp_path):
    from tests import test_einlesen_muster as m
    con = m.leer(tmp_path / "x.sqlite")
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")      # wie ein Konto aus der Zeit davor
    assert nachpruefung.faellig(con)
    stand = db.datenstand(con)
    assert nachpruefung.lauf(con) is None and db.datenstand(con) == stand and not nachpruefung.faellig(con) and nachpruefung.ergebnis(con) is None
    assert not (tmp_path / "sicherung").exists()
    assert _offen(con) == [] and db.einstellung(con, "regeln_fassung") == nachpruefung.REGELN_FASSUNG


def test_meldung_zaehlt_fragen_nicht_als_berichtigt(tmp_path, monkeypatch):
    """Wird eine früh gebuchte Erstattung zur Frage (nicht mehr eindeutig), meldet die Neuprüfung sie als Frage, nicht als
    berichtigt."""
    from lotwise.einlesen import konto
    con = _ablauf(tmp_path, SCHRITTE, ("depot_neu", "Zweitdepot"))
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    con.commit()
    monkeypatch.setattr(konto, "_depot_der_erstattung", lambda *a, **k: None)      # die Belege nennen jetzt mehrere Depots
    aus = nachpruefung.lauf(con)
    assert _offen(con, unterart="ohne_depot") and _steuer(con) == []
    assert (aus["berichtigt"], aus["fragen_neu"]) == (0, 1)


@pytest.mark.messung
def test_neupruefung_in_abschnitten_sicherung_ohne_sperre(tmp_path, monkeypatch):
    """Die Sicherung läuft ohne Schreibsperre (VACUUM INTO liest einen festen Stand), das Neuentscheiden in Abschnitten; die
    Sperre ist je Schritt höchstens rund 2 s gehalten."""
    import threading
    import time
    con = _ablauf(tmp_path, SCHRITTE, ("depot_neu", "Zweitdepot"))
    _alte_regel(con)
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    con.commit()
    sperre, unter, bei_sicherung = threading.Lock(), [], []
    echt = nachpruefung.sichern
    monkeypatch.setattr(nachpruefung, "sichern", lambda c, **kw: (bei_sicherung.append(sperre.locked()), echt(c, **kw)))

    class Gemessen:
        def __enter__(self):
            sperre.acquire()
            self.t = time.monotonic()

        def __exit__(self, *a):
            unter.append(time.monotonic() - self.t)
            sperre.release()
    aus = nachpruefung.lauf(con, sperre=Gemessen)
    assert bei_sicherung == [False] and unter and max(unter) < 2.0 and aus["berichtigt"] == 1


def test_nach_abbruch_zaehlt_die_meldung_auch_den_ersten_durchlauf(tmp_path, monkeypatch):
    con = _ablauf(tmp_path, SCHRITTE, ("depot_neu", "Zweitdepot"))
    _alte_regel(con)
    con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('regeln_fassung', '1')")
    with monkeypatch.context() as m:                                    # der Container startet mitten in der Neuprüfung neu
        m.setattr(nachpruefung, "bankkurse_je_zeitraum", lambda c: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            nachpruefung.lauf(con)
    aus = nachpruefung.lauf(con)
    assert aus["berichtigt"] == 1 and nachpruefung.ergebnis(con)["berichtigt"] == 1
    assert db.einstellung(con, "nachpruefung_beginn") is None           # und die nächste Neuprüfung zählt wieder von vorn
    assert "nachpruefung_beginn" in export_gesamt.BETRIEB               # sonst lehnte das Einspielen einen Export von dazwischen ab


# --- zurück auf ein älteres Image und wieder vor ---

def test_aelteres_image_merkt_seine_eigene_fassung_und_das_naechste_update_prueft_wieder(tmp_path, monkeypatch):
    con = _ablauf(tmp_path, SCHRITTE, ("depot_neu", "Zweitdepot"))
    con.execute("DELETE FROM einstellung WHERE schluessel = 'regeln_fassung'")
    hier = nachpruefung.REGELN_FASSUNG
    monkeypatch.setattr(nachpruefung, "REGELN_FASSUNG", hier + 1)       # das neuere Image prüft
    assert nachpruefung.lauf(con)["fassung"] == hier + 1
    (erste,) = (tmp_path / "sicherung").glob("vor-nachpruefung-*")
    monkeypatch.setattr(nachpruefung, "REGELN_FASSUNG", hier)           # zurück auf dieses
    stand = db.datenstand(con)
    assert nachpruefung.lauf(con) is None and db.datenstand(con) == stand
    assert db.einstellung(con, "regeln_fassung") == hier and nachpruefung.lauf(con) is None
    _alte_regel(con)                                                    # so bucht es, was dort hochgeladen wird
    monkeypatch.setattr(nachpruefung, "REGELN_FASSUNG", hier + 1)       # und wieder vor
    assert nachpruefung.lauf(con)["berichtigt"] == 1 and db.einstellung(con, "regeln_fassung") == hier + 1
    kopien = sorted((tmp_path / "sicherung").glob("vor-nachpruefung-*"))
    assert len(kopien) == 2 and kopien[0] == erste                      # eine eigene Kopie: Die erste kennt die neuen Belege nicht

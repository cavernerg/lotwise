"""Zugangsdaten der Meldewege: AES-GCM mit Schlüssel aus einer Datei, Kennung als zusätzliche Daten, kurze Anzeige ohne
Geheimnis, Log des Versands ohne Adresse. Alle Tokens erfunden."""
import io
import logging
import os
import socket

import pytest

from lotwise.meldungen import geheim
from lotwise.web.app import StartFehler

TOKEN = "zzErfundenerToken0815qq"


def test_hin_und_zurueck(tmp_path):
    s = geheim.schluessel({}, tmp_path)
    k = geheim.kennung("7", 3)
    text = geheim.verschluesseln(s, f"pover://nutzer@{TOKEN}", k)
    assert TOKEN.encode() not in text and isinstance(text, bytes)
    assert geheim.entschluesseln(s, text, k) == f"pover://nutzer@{TOKEN}"
    assert geheim.verschluesseln(s, "x", k) != geheim.verschluesseln(s, "x", k)    # jedes Mal neue Nonce


def test_falscher_schluessel_oder_vertauschte_kennung_gibt_none(tmp_path):
    s = geheim.schluessel({}, tmp_path)
    text = geheim.verschluesseln(s, TOKEN, geheim.kennung("7", 3))
    assert geheim.entschluesseln(os.urandom(32), text, geheim.kennung("7", 3)) is None
    assert geheim.entschluesseln(s, text, geheim.kennung("7", 4)) is None
    assert geheim.entschluesseln(s, text, geheim.kennung("8", 3)) is None
    assert geheim.entschluesseln(s, b"kaputt", geheim.kennung("7", 3)) is None
    assert geheim.entschluesseln(s, None, geheim.kennung("7", 3)) is None


def test_vorgabe_datei_wird_einmal_angelegt(tmp_path):
    erst = geheim.schluessel({}, tmp_path)
    datei = tmp_path / "geheim" / "meldewege.schluessel"
    assert len(erst) == 32 and datei.is_file()
    assert geheim.schluessel({}, tmp_path) == erst


@pytest.mark.skipif(os.name == "nt", reason="Dateirechte nur unter Linux")
def test_rechte_der_schluesseldatei(tmp_path):
    geheim.schluessel({}, tmp_path)
    datei = tmp_path / "geheim" / "meldewege.schluessel"
    assert datei.stat().st_mode & 0o777 == 0o600 and datei.parent.stat().st_mode & 0o777 == 0o700


def test_ausdruecklich_genannte_datei(tmp_path):
    datei = tmp_path / "secret"
    with pytest.raises(StartFehler):
        geheim.schluessel({"LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI": str(datei)}, tmp_path)
    assert not datei.exists() and not (tmp_path / "geheim").exists()
    datei.write_text("ab" * 32 + "\n")
    assert geheim.schluessel({"LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI": str(datei)}, tmp_path) == bytes.fromhex("ab" * 32)
    datei.write_text("zu kurz")
    with pytest.raises(StartFehler):
        geheim.schluessel({"LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI": str(datei)}, tmp_path)


def test_absturz_beim_anlegen_hinterlaesst_keine_halbe_datei(tmp_path, monkeypatch):
    """Bricht das Schreiben ab, gibt es keine Schlüsseldatei; der nächste Bedarf legt eine vollständige an."""
    def stromausfall(*a):
        raise OSError("weg")
    with monkeypatch.context() as mp:
        mp.setattr(os, "urandom", stromausfall)
        with pytest.raises(OSError):
            geheim.schluessel({}, tmp_path)
    with monkeypatch.context() as mp:
        mp.setattr(os, "fsync", stromausfall)
        with pytest.raises(OSError):
            geheim.schluessel({}, tmp_path)
    assert not (tmp_path / "geheim" / "meldewege.schluessel").exists()
    assert len(geheim.schluessel({}, tmp_path)) == 32 and len(list((tmp_path / "geheim").iterdir())) == 1


@pytest.mark.parametrize("inhalt, wort", [("", "leer"), ("ab" * 20, "zu kurz"), ("ab" * 40, "64 Hexziffern"), ("zz" * 32, "64 Hexziffern")])
@pytest.mark.parametrize("genannt", [True, False])
def test_kaputte_schluesseldatei_nennt_die_richtige_stelle(tmp_path, inhalt, wort, genannt):
    datei = tmp_path / ("secret" if genannt else "geheim/meldewege.schluessel")
    datei.parent.mkdir(exist_ok=True)
    datei.write_text(inhalt)
    env = {"LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI": str(datei)} if genannt else {}
    with pytest.raises(geheim.SchluesselFehler, match=wort) as e:
        geheim.schluessel(env, tmp_path)
    assert ("LOTWISE_MELDEWEGE_SCHLUESSEL_DATEI" if genannt else "geheim/meldewege.schluessel") in str(e.value)
    assert ("LOTWISE" in str(e.value)) == genannt and (not inhalt or inhalt not in str(e.value))
    assert datei.read_text() == inhalt               # nie überschrieben: vielleicht gibt es eine Sicherung davon


@pytest.mark.parametrize("dienst, adresse, teil", [
    ("ntfy", f"ntfys://ntfy.example.org/{TOKEN}", "ntfy"),
    ("ntfy", f"ntfy://{TOKEN}", "ntfy"),
    ("pushover", f"pover://{TOKEN}@{TOKEN}", "Pushover"),
    ("telegram", f"tgram://123456:{TOKEN}/{TOKEN}", "Telegram"),
    ("gotify", f"gotifys://gotify.example.org/{TOKEN}", "gotify.example.org"),
    ("mail", f"mailtos://nutzer:{TOKEN}@mail.example.org?to=a@example.org", "mail.example.org"),
    ("apprise", f"discord://{TOKEN}/{TOKEN}", "discord"),
    ("apprise", "kaputt", "Apprise"),
])
def test_anzeige_ohne_geheimnis(dienst, adresse, teil):
    a = geheim.anzeige(dienst, adresse)
    assert teil in a and TOKEN not in a and TOKEN[-6:] not in a and len(a) < 60


def test_sicherung_enthaelt_den_token_nicht_im_klartext(tmp_path):
    from lotwise import db
    from lotwise.betrieb import sicherung
    from lotwise.meldungen import db as mdb
    from lotwise.web.schutz import Nutzer
    ordner = tmp_path / "nutzer" / "7"
    ordner.mkdir(parents=True)
    db.oeffnen(ordner / "depot.sqlite").close()
    n = Nutzer("7", "sieben", False, ordner)
    s = geheim.schluessel({}, tmp_path)
    con = mdb.oeffnen(n)

    def anlegen(c):
        i = c.execute("INSERT INTO meldeweg(name, dienst, anzeige, angelegt) VALUES ('w', 'ntfy', 'ntfy', 'z')").lastrowid
        c.execute("UPDATE meldeweg SET adresse = ? WHERE id = ?", (geheim.verschluesseln(s, f"ntfy://{TOKEN}", geheim.kennung("7", i)), i))
    mdb.schreibe(con, anlegen)
    con.close()
    assert all(e["ergebnis"] == "ok" for e in sicherung.sichern(tmp_path))
    kopien = list((tmp_path / "sicherung").rglob("*.sqlite"))
    assert any(p.name.startswith("meldungen-") for p in kopien)
    for p in kopien + [ordner / "meldungen.sqlite"]:
        assert TOKEN.encode() not in p.read_bytes(), p.name


def _freier_port():
    with socket.socket() as x:
        x.bind(("127.0.0.1", 0))
        return x.getsockname()[1]


def test_log_eines_versands_ohne_token(capsys):
    """Ein scheiternder Versand: apprise loggt Adresse und Fehler; davon erreicht nichts das Log der App (Handler an der Wurzel
    wie im Betrieb, auch auf DEBUG), nur die Fehlerklasse. (caplog taugt hier nicht: pytest hängt seine Handler auch an
    Logger ohne Weitergabe.)"""
    import apprise
    strom = io.StringIO()
    h, wurzel = logging.StreamHandler(strom), logging.getLogger()
    stufe, h.level = wurzel.level, logging.DEBUG
    wurzel.addHandler(h)
    wurzel.setLevel(logging.DEBUG)
    a = apprise.Apprise(asset=apprise.AppriseAsset(async_mode=False))   # wie im Boten: Versand im eigenen Thread
    assert a.add(f"json://127.0.0.1:{_freier_port()}/{TOKEN}")
    with geheim.log_senke() as senke:
        assert not a.notify(title="t", body="b")
    assert senke.fehlerklasse == "NichtErreichbar"
    wurzel.removeHandler(h)
    wurzel.setLevel(stufe)
    alles = strom.getvalue() + "".join(capsys.readouterr())
    assert TOKEN not in alles and "127.0.0.1" not in alles


def test_senke_ohne_fehler():
    with geheim.log_senke() as senke:
        logging.getLogger("apprise").info("ok")
    assert senke.fehlerklasse is None

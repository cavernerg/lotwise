"""Konten, Passwörter, Sitzungen, Bremse, Einrichtung ohne Web."""
import hashlib
import logging
import sqlite3
import threading
import time

import pytest

from lotwise import konten
from lotwise.kern.buchen import Konflikt, NichtGefunden, Regelverstoss
from lotwise.konten import Abgewiesen, Einstellungen, Gebremst, Konten

PW = "richtig-langes-pw"


@pytest.fixture(autouse=True)
def schnell(monkeypatch):
    """Im Test billiges scrypt; die echten Werte prüft test_scrypt_vorgabe_und_speicher."""
    monkeypatch.setattr(konten, "SCRYPT", (4, 8, 1))


@pytest.fixture
def uhr(monkeypatch):
    t = [1_800_000_000.0]
    monkeypatch.setattr(konten, "uhr", lambda: t[0])
    return t


@pytest.fixture
def k(tmp_path, uhr):
    return Konten(tmp_path, Einstellungen())


# --- Passwort ---

def test_scrypt_vorgabe_und_speicher():
    n, r, p = konten.SCRYPT_VORGABE
    assert 2 ** n * r * p >= 2 ** 15 * 8 * 3       # nie unter dem OWASP-Minimum; WSL rund 0,5 s
    assert 128 * r * 2 ** n * konten.GLEICHZEITIG_MAX <= 96 * 2 ** 20   # alle gleichzeitigen Rechnungen < 96 MiB
    h = konten.hash_passwort(PW, konten.SCRYPT_VORGABE)
    assert h.startswith(f"scrypt${n}${r}${p}$") and konten.pruefe_passwort(PW, h)


def test_hash_traegt_werte_und_prueft():
    h = konten.hash_passwort(PW)
    art, n, r, p, salz, wert = h.split("$")
    assert (art, int(n), int(r), int(p)) == ("scrypt", 4, 8, 1)
    assert konten.pruefe_passwort(PW, h)
    assert not konten.pruefe_passwort(PW + "x", h)
    assert konten.hash_passwort(PW) != h               # Salz


def test_alter_hash_bleibt_gueltig_und_wird_angehoben(k, monkeypatch):
    i = k.anlegen("erika", PW)
    alt = k._hash(i)
    monkeypatch.setattr(konten, "SCRYPT", (5, 8, 1))
    assert konten.veraltet(alt)
    assert k.anmelden("erika", PW) == i
    neu = k._hash(i)
    assert neu.startswith("scrypt$5$8$1$") and konten.pruefe_passwort(PW, neu)


@pytest.mark.parametrize("pw, ok", [("a" * 11, False), ("x7g-q2m-w9pk", True), ("äöü-ßxyz-abcd", True), ("kurz", False), ("x" * 1025, False)])
def test_mindestlaenge_ohne_zusammensetzung(k, pw, ok):
    if ok:
        assert k.anlegen("erika", pw)
    else:
        with pytest.raises(Regelverstoss) as e:
            k.anlegen("erika", pw)
        assert "passwort" in e.value.felder


def test_gleichzeitig_hoechstens_zwei_rechnungen(monkeypatch):
    jetzt, hoch, sperre = [0], [0], threading.Lock()
    echt = hashlib.scrypt

    def langsam(*a, **kw):
        with sperre:
            jetzt[0] += 1
            hoch[0] = max(hoch[0], jetzt[0])
        time.sleep(0.05)
        with sperre:
            jetzt[0] -= 1
        return echt(*a, **kw)
    monkeypatch.setattr(konten.hashlib, "scrypt", langsam)
    t = [threading.Thread(target=konten.hash_passwort, args=(PW,)) for _ in range(6)]
    for x in t:
        x.start()
    for x in t:
        x.join()
    assert hoch[0] == konten.GLEICHZEITIG_MAX == 2


# --- Konten ---

def test_name_eindeutig_ohne_gross_klein(k):
    k.anlegen("Erika", PW)
    with pytest.raises(Konflikt):
        k.anlegen("erika", PW)


@pytest.mark.parametrize("name", ["", " ", "a\nb", "x" * 65, "a\x00b"])
def test_name_ungueltig(k, name):
    with pytest.raises(Regelverstoss):
        k.anlegen(name, PW)


def test_erstes_konto_ordner_und_nummer_nie_wieder(k, tmp_path):
    a = k.anlegen("erika", PW)
    k.loeschen(a)
    b = k.anlegen("erika", PW)
    assert b > a
    assert k.nutzer_ordner(b) == tmp_path / "nutzer" / str(b)


# --- Anmeldung ---

def test_anmelden(k):
    i = k.anlegen("erika", PW)
    assert k.anmelden("Erika", PW) == i


def test_falscher_name_wie_falsches_passwort_gleiche_arbeit(k, monkeypatch):
    k.anlegen("erika", PW)
    konten._attrappe()                                  # einmal je Prozess vorbereitet
    aufrufe = []
    echt = hashlib.scrypt
    monkeypatch.setattr(konten.hashlib, "scrypt", lambda *a, **kw: aufrufe.append(kw["n"]) or echt(*a, **kw))
    fehler = []
    for name, pw in (("erika", "falsch-falsch-falsch"), ("niemand", PW), ("niemand2", "falsch-falsch-falsch")):
        with pytest.raises(Abgewiesen) as e:
            k.anmelden(name, pw)
        fehler.append(e.value.als_json())
    assert fehler[0] == fehler[1] == fehler[2]
    assert aufrufe == [2 ** 4] * 3


def test_gesperrt_wie_falsches_passwort(k):
    i = k.anlegen("erika", PW)
    k.sperren(i, True)
    with pytest.raises(Abgewiesen) as e:
        k.anmelden("erika", PW)
    with pytest.raises(Abgewiesen) as f:
        k.anmelden("erika", "falsch-falsch-falsch")
    assert e.value.als_json() == f.value.als_json()


def test_ohne_lokales_passwort_abgewiesen(k):
    k.anlegen("erika", None)
    with pytest.raises(Abgewiesen):
        k.anmelden("erika", "")


# --- Bremse ---

def _fehlversuche(k, n, name="erika", adresse="10.0.0.9", geraet=None):
    for _ in range(n):
        with pytest.raises((Abgewiesen, Gebremst)):
            k.anmelden(name, "falsch-falsch-falsch", adresse, geraet)


def test_bremse_nach_fuenf_fehlern_auch_mit_richtigem_passwort(k):
    k.anlegen("erika", PW)
    _fehlversuche(k, 5)
    with pytest.raises(Gebremst) as e:
        k.anmelden("erika", PW, "10.0.0.9")
    assert e.value.status == 429 and e.value.daten["warten"] >= 1
    assert k.anmelden("erika", PW, "10.0.0.7")                       # andere Adresse: nicht betroffen


def test_bremse_gilt_auch_fuer_unbekannte_namen(k):
    _fehlversuche(k, 5, name="niemand")
    with pytest.raises(Gebremst):
        k.anmelden("niemand", PW, "10.0.0.9")


def test_bremse_waechst_endet_aber_immer(k, uhr):
    k.anlegen("erika", PW)
    for _ in range(40):
        try:
            k.anmelden("erika", "falsch-falsch-falsch", "10.0.0.9")
        except (Abgewiesen, Gebremst):
            pass
        uhr[0] += konten.BREMSE_MAX + 1
    with pytest.raises(Gebremst) as e:
        _fehlversuche(k, 1)
        k.anmelden("erika", PW, "10.0.0.9")
    assert e.value.daten["warten"] <= konten.BREMSE_MAX
    uhr[0] += konten.BREMSE_MAX + 1
    assert k.anmelden("erika", PW, "10.0.0.9")


def test_bekanntes_geraet_nicht_ausgesperrt(k):
    """Ein Angreifer bremst den Namen; der Browser des Inhabers mit früherer Anmeldung kommt trotzdem hinein."""
    i = k.anlegen("erika", PW)
    k.anmelden("erika", PW)
    geraet = k.geraet_anlegen(i)
    _fehlversuche(k, 30, adresse="10.6.6.6")
    assert k.anmelden("erika", PW, "10.0.0.7", geraet) == i


def test_geraet_eines_anderen_kontos_zaehlt_nicht(k):
    k.anlegen("erika", PW)
    b = k.anlegen("max", PW)
    fremd = k.geraet_anlegen(b)
    _fehlversuche(k, 5)
    with pytest.raises(Gebremst):
        k.anmelden("erika", PW, "10.0.0.9", fremd)


def test_geraet_mit_fehlversuchen_wird_selbst_gebremst(k):
    i = k.anlegen("erika", PW)
    geraet = k.geraet_anlegen(i)
    _fehlversuche(k, 5, geraet=geraet)
    with pytest.raises(Gebremst):
        k.anmelden("erika", PW, None, geraet)


def test_bremse_je_adresse_ueber_namen(k):
    k.anlegen("erika", PW)
    for n in range(konten.BREMSE_ADRESSE):
        _fehlversuche(k, 1, name=f"name{n}", adresse="10.6.6.6")
    with pytest.raises(Gebremst):
        k.anmelden("erika", PW, "10.6.6.6")
    assert k.anmelden("erika", PW, "10.0.0.7")


def test_erfolg_setzt_namen_zurueck(k):
    k.anlegen("erika", PW)
    _fehlversuche(k, 4)
    k.anmelden("erika", PW)
    _fehlversuche(k, 4)
    assert k.anmelden("erika", PW)


@pytest.mark.parametrize("client, xff, proxy, erwartet", [
    ("10.0.0.5", None, (), "10.0.0.5"),
    ("10.0.0.5", ["1.2.3.4"], (), "10.0.0.5"),                       # X-Forwarded-For ohne genannten Proxy: nie glauben
    ("10.0.0.2", ["1.2.3.4"], ("10.0.0.2/32",), "1.2.3.4"),
    ("10.0.0.2", ["6.6.6.6, 1.2.3.4"], ("10.0.0.2",), "1.2.3.4"),    # nur der letzte fremde Eintrag zählt
    ("10.0.0.2", ["1.2.3.4"], ("10.0.0.0/24",), "1.2.3.4"),
    ("10.0.0.2", ["6.6.6.6, 1.2.3.4"], ("10.0.0.0/24",), "1.2.3.4"),
    # ein Eintrag gilt für einen Sprung: wer aus demselben Netz kommt, ist der Aufrufer
    ("10.0.0.2", ["6.6.6.6, 10.0.0.1"], ("10.0.0.0/24",), "10.0.0.1"),
    ("10.0.0.2", ["6.6.6.6, 10.0.0.1"], ("10.0.0.2", "10.0.0.0/24"), "10.0.0.1"),
    ("10.0.0.2", ["6.6.6.6, 10.0.0.1"], ("10.0.0.0/24", "10.0.0.2"), "10.0.0.1"),
    ("10.0.0.2", ["kaputt, 10.0.0.1"], ("10.0.0.0/24",), "10.0.0.1"),
    ("10.0.0.2", ["1.2.3.4, 10.0.0.3"], ("10.0.0.2", "10.0.0.3"), "1.2.3.4"),          # zwei Proxys, zwei Einträge
    ("10.0.0.2", ["1.2.3.4, 10.0.0.3"], ("10.0.0.0/24", "10.0.0.3"), "1.2.3.4"),
    ("10.0.0.2", ["1.2.3.4, 192.0.2.7"], ("10.0.0.0/24", "192.0.2.0/24"), "1.2.3.4"),
    ("10.0.0.2", ["6.6.6.6, 192.0.2.9, 192.0.2.7"], ("10.0.0.0/24", "192.0.2.0/24"), "192.0.2.9"),
    ("10.0.0.2", ["192.0.2.7"], ("10.0.0.0/24", "192.0.2.0/24"), None),
    # Schreibweisen
    ("10.0.0.2", ["::ffff:1.2.3.4"], ("10.0.0.2",), "1.2.3.4"),
    ("::ffff:10.0.0.2", ["1.2.3.4"], ("10.0.0.2",), "1.2.3.4"),
    ("::ffff:10.0.0.2", ["1.2.3.4"], ("::ffff:10.0.0.2",), "1.2.3.4"),
    ("10.0.0.2", ["1.2.3.4"], ("::ffff:10.0.0.0/120",), "1.2.3.4"),
    ("::ffff:10.0.0.5", None, (), "10.0.0.5"),
    ("10.0.0.2", ["1.2.3.4:5678"], ("10.0.0.2",), "1.2.3.4"),
    ("10.0.0.2", ["6.6.6.6, 1.2.3.4:5678"], ("10.0.0.2",), "1.2.3.4"),
    ("10.0.0.2", ["1.2.3.4, 10.0.0.3:80"], ("10.0.0.2", "10.0.0.3"), "1.2.3.4"),
    ("10.0.0.2", ["[2001:db8:1:2::9]:443"], ("10.0.0.2",), "2001:db8:1:2::/64"),
    ("10.0.0.2", ["[2001:db8:1:2::9]"], ("10.0.0.2",), "2001:db8:1:2::/64"),
    ("10.0.0.2", ["2001:db8:1:2::9"], ("10.0.0.2",), "2001:db8:1:2::/64"),
    ("10.0.0.2", ["[::ffff:1.2.3.4]:443"], ("10.0.0.2",), "1.2.3.4"),
    ("fe80::1%eth0", None, (), "fe80::/64"),
    # Unlesbares beendet die Suche; was weiter links steht, zählt nie
    *(("10.0.0.2", ["6.6.6.6, " + t], ("10.0.0.2",), None) for t in ("", "unknown", "1.2.3.4:", "1.2.3.4:x", "1.2.3:80", "[1.2.3.4", "2001:db8::1]:80")),
    ("10.0.0.5", ["1.2.3.4"], ("10.0.0.2",), "10.0.0.5"),            # anderer Absender als der Proxy
    ("10.0.0.2", None, ("10.0.0.2",), None),                          # Proxy ohne Angabe: keine Adresse
    ("10.0.0.2", ["kaputt"], ("10.0.0.2",), None),
    ("10.0.0.2", ["1.2.3.4", "5.6.7.8"], ("10.0.0.2",), "5.6.7.8"),  # zwei Kopfzeilen wie eine zusammengesetzte
    (None, None, (), None),
])
def test_adresse(client, xff, proxy, erwartet):
    netze = konten.netze(",".join(proxy))
    assert konten.adresse(client, xff, netze) == erwartet


def test_proxy_falsch_angegeben():
    with pytest.raises(ValueError):
        konten.netze("kein-netz")


# --- Sitzungen ---

def test_sitzung_zufall_und_nur_hash_gespeichert(k, tmp_path):
    i = k.anlegen("erika", PW)
    t = k.sitzung_anlegen(i, "passwort")
    assert len(t) >= 43 and k.nutzer(t).id == str(i)
    roh = b"".join(p.read_bytes() for p in tmp_path.glob("konten.sqlite*"))
    assert t.encode() not in roh and hashlib.sha256(t.encode()).digest() in roh


def test_nutzer_ordner_und_verwalter(k, tmp_path):
    i = k.anlegen("erika", PW, verwalter=True)
    n = k.nutzer(k.sitzung_anlegen(i, "passwort"))
    assert (n.id, n.name, n.verwalter, n.ordner) == (str(i), "erika", True, tmp_path / "nutzer" / str(i))


@pytest.mark.parametrize("t", [None, "", "x", "a" * 43, "ä" * 50])
def test_unbekannte_sitzung(k, t):
    assert k.nutzer(t) is None


def test_ablauf_untaetig_und_absolut(tmp_path, uhr):
    k = Konten(tmp_path, Einstellungen(untaetig=100, absolut=1000))
    i = k.anlegen("erika", PW)
    t = k.sitzung_anlegen(i, "passwort")
    uhr[0] += 99
    assert k.nutzer(t)                              # verlängert die Untätigkeit
    for _ in range(9):
        uhr[0] += 99
        assert k.nutzer(t)
    uhr[0] += 99                                    # 990 + 99 > 1000: absolut abgelaufen
    assert k.nutzer(t) is None
    t2 = k.sitzung_anlegen(i, "passwort")
    uhr[0] += 101
    assert k.nutzer(t2) is None


def test_einstellungen_aus_umgebung():
    e = Einstellungen.aus_umgebung({"LOTWISE_SITZUNG_UNTAETIG_TAGE": "2", "LOTWISE_SITZUNG_MAX_TAGE": "10",
                                    "LOTWISE_PROXY": "10.0.0.2, 10.1.0.0/16"}, "https://x.test")
    assert (e.untaetig, e.absolut, e.https, len(e.proxy)) == (2 * 86400, 10 * 86400, True, 2)
    v = Einstellungen.aus_umgebung({}, "http://x.test")
    assert (v.untaetig, v.absolut, v.https, v.proxy) == (7 * 86400, 30 * 86400, False, ())
    for falsch in ({"LOTWISE_SITZUNG_MAX_TAGE": "0"}, {"LOTWISE_SITZUNG_UNTAETIG_TAGE": "x"},
                   {"LOTWISE_SITZUNG_UNTAETIG_TAGE": "40"}):
        with pytest.raises(ValueError):
            Einstellungen.aus_umgebung(falsch, "https://x.test")


def test_sitzungen_liste_und_beenden(k):
    i = k.anlegen("erika", PW)
    b = k.anlegen("max", PW)
    t1, t2 = k.sitzung_anlegen(i, "passwort", "Firefox"), k.sitzung_anlegen(i, "sso")
    fremd = k.sitzung_anlegen(b, "passwort")
    liste = k.sitzungen(i, t1)
    assert [(s["art"], s["aktuell"]) for s in liste] == [("passwort", True), ("sso", False)]
    assert set(liste[0]) == {"id", "art", "geraet", "angelegt", "zuletzt", "aktuell"}
    fremd_id = k.sitzungen(b, fremd)[0]["id"]
    with pytest.raises(NichtGefunden):
        k.sitzung_beenden_id(i, fremd_id)                     # fremde Sitzung: wie unbekannt
    assert k.nutzer(fremd)
    k.sitzung_beenden_id(i, liste[1]["id"])
    assert k.nutzer(t2) is None and k.nutzer(t1)


def test_passwortwechsel_beendet_alle_anderen(k):
    i = k.anlegen("erika", PW)
    t1, t2 = k.sitzung_anlegen(i, "passwort"), k.sitzung_anlegen(i, "passwort")
    with pytest.raises(Abgewiesen):
        k.passwort_aendern(i, "falsch-falsch-falsch", "neues-passwort-1", t1)
    assert k.nutzer(t2)
    k.passwort_aendern(i, PW, "neues-passwort-1", t1)
    assert k.nutzer(t1) and k.nutzer(t2) is None
    assert k.anmelden("erika", "neues-passwort-1") == i


def test_sperren_beendet_sitzungen_sofort(k):
    i = k.anlegen("erika", PW)
    t = k.sitzung_anlegen(i, "passwort")
    k.sperren(i, True)
    assert k.nutzer(t) is None
    k.sperren(i, False)
    assert k.nutzer(t) is None                     # bleibt beendet
    assert k.anmelden("erika", PW) == i


def test_gesperrtes_konto_hat_keine_sitzung(k):
    """Auch eine Sitzung, die nach dem Sperren entsteht (etwa ein SSO-Rückruf im selben Moment), gilt nicht."""
    i = k.anlegen("erika", PW)
    t = k.sitzung_anlegen(i, "sso")
    with k.transaktion() as con:                     # gesperrt ohne den Weg über sperren (der Sitzungen löscht)
        con.execute("UPDATE konto SET gesperrt = 1 WHERE id = ?", (i,))
    assert k.nutzer(t) is None
    with pytest.raises(Abgewiesen):
        k.sitzung_anlegen(i, "sso")


def test_loeschen_verschiebt_ordner(k, tmp_path):
    i = k.anlegen("erika", PW)
    t = k.sitzung_anlegen(i, "passwort")
    o = k.nutzer_ordner(i)
    (o / "belege").mkdir(parents=True)
    (o / "depot.sqlite").write_bytes(b"x")
    ziel = k.loeschen(i)
    assert not o.exists() and (ziel / "depot.sqlite").read_bytes() == b"x"
    assert ziel.parent == tmp_path / "geloescht"
    assert k.nutzer(t) is None
    with pytest.raises(NichtGefunden):
        k.loeschen(i)


def test_loeschen_ohne_ordner(k):
    i = k.anlegen("erika", PW)
    k.nutzer_ordner(i).rmdir()                     # entsteht beim Anlegen; hier von Hand entfernt
    assert k.loeschen(i) is None


# --- Einrichtung ---

def test_einrichtung_code_nur_ohne_konten(tmp_path, uhr, caplog):
    with caplog.at_level(logging.INFO):
        k = Konten(tmp_path, Einstellungen())
        code = k.starten()
    assert code and code in caplog.text                    # einzige Ausnahme von „nie Geheimnisse ins Log“
    assert len(code.replace("-", "")) >= 16
    with pytest.raises(Abgewiesen):
        k.einrichten("falsch", "erika", PW)
    i = k.einrichten(code, "erika", PW)
    assert k.ist_verwalter(i)
    with pytest.raises(Konflikt):
        k.einrichten(code, "max", PW)                      # nach Erfolg ungültig
    assert Konten(tmp_path, Einstellungen()).starten() is None


def test_log_nur_ascii(tmp_path, caplog):
    """Der Server-Log läuft unter Windows nicht immer in UTF-8; eigene Meldungen bleiben deshalb ASCII."""
    import re
    from pathlib import Path
    with caplog.at_level(logging.INFO):
        Konten(tmp_path, Einstellungen()).starten()
    assert caplog.text.isascii()
    for datei in ("lotwise/konten.py", "lotwise/web/oidc.py", "lotwise/web/routen_anmeldung.py"):
        for zeile in Path(datei).read_text(encoding="utf-8").splitlines():
            if re.search(r"log\.(info|warning|error)\(", zeile):
                assert zeile.split("log.", 1)[1].isascii(), zeile


def test_einrichtung_neuer_code_je_start(tmp_path, uhr):
    a = Konten(tmp_path, Einstellungen()).starten()
    k = Konten(tmp_path, Einstellungen())
    b = k.starten()
    assert a != b
    with pytest.raises(Abgewiesen):
        k.einrichten(a, "erika", PW)


def test_einrichtung_bremse_endet(tmp_path, uhr):
    k = Konten(tmp_path, Einstellungen())
    code = k.starten()
    for _ in range(5):
        with pytest.raises(Abgewiesen):
            k.einrichten("falsch", "erika", PW)
    with pytest.raises(Gebremst):
        k.einrichten(code, "erika", PW)
    uhr[0] += konten.BREMSE_MAX + 1
    assert k.einrichten(code, "erika", PW)


def test_einrichtung_prueft_passwort_vor_dem_verbrauch(tmp_path, uhr):
    k = Konten(tmp_path, Einstellungen())
    code = k.starten()
    with pytest.raises(Regelverstoss):
        k.einrichten(code, "erika", "kurz")
    assert k.einrichten(code, "erika", PW)


def test_kaputte_datenbank_beim_start(tmp_path):
    (tmp_path / "konten.sqlite").write_bytes(b"kein SQLite" * 100)
    with pytest.raises(sqlite3.DatabaseError):
        Konten(tmp_path, Einstellungen()).starten()


def test_fehlender_datenpfad_legt_nichts_an(tmp_path):
    k = Konten(tmp_path / "fehlt", Einstellungen())
    assert k.starten() is None
    assert not (tmp_path / "fehlt").exists()
    assert k.nutzer("x" * 43) is None


# --- Log ---

def test_log_ohne_name_passwort_token(k, caplog):
    with caplog.at_level(logging.DEBUG):
        i = k.anlegen("Quirinus", PW)
        k.anmelden("Quirinus", PW, "10.0.0.9")
        t = k.sitzung_anlegen(i, "passwort")
        k.passwort_aendern(i, PW, "neues-passwort-1", t)
        _fehlversuche(k, 6, name="Quirinus")
        k.sperren(i, True)
    for geheim in ("Quirinus", "quirinus", PW, "falsch-falsch", "neues-passwort", t, "10.0.0.9"):
        assert geheim not in eigenes_log(caplog)
    assert f"konto={i}" in eigenes_log(caplog)
    for ereignis in ("anmeldung ok", "anmeldung fehlgeschlagen", "bremse", "gesperrt"):
        assert ereignis in eigenes_log(caplog)


def eigenes_log(caplog):
    """Nur Meldungen aus Lotwise; fremde Logger (hier httpx des Tests) filtert im Betrieb betrieb/protokoll.py."""
    return "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("lotwise"))

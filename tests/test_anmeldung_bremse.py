"""Bremse der Anmeldung bei geteilter Adresse: Wer sich eine Adresse mit einem Störer teilt, kommt trotzdem bald hinein, ohne dass
Raten schneller wird. Dazu SSO-Start, Einladung, Schlüssel für KI-Programme und der Hinweis auf einen nicht genannten Proxy."""
import sqlite3

import pytest

from lotwise import konten
from lotwise.konten import Abgewiesen, Einstellungen, Gebremst, Konten
from tests import ki_hilfe
from tests.test_anmeldung_angriffe import PW2, anbieter, app, env, k, mit_sso, schnell, uhr  # noqa: F401
from tests.test_anmeldung_oidc import fehler, sso
from tests.test_anmeldung_web import BASIS, PW, anmelden, client, neue_app

FALSCH = "falsch-falsch-falsch"
GEMEINSAM = "192.0.2.10"
TAG = 86400
LANGE = 10                # so lange wartet höchstens, wer an einer gebremsten Adresse noch nichts falsch gemacht hat


@pytest.fixture(autouse=True)
def ohne_warten_auf_die_platte(monkeypatch):
    """Tausende Versuche je Test: konten.sqlite ohne fsync öffnen."""
    echt = sqlite3.connect

    def connect(*a, **kw):
        con = echt(*a, **kw)
        con.execute("PRAGMA synchronous = OFF")
        return con
    monkeypatch.setattr(konten.sqlite3, "connect", connect)


def versuch(k, name, passwort=FALSCH, adresse=GEMEINSAM):
    """0: geprüft (richtig oder falsch), sonst die Wartezeit."""
    try:
        k.anmelden(name, passwort, adresse)
    except Abgewiesen:
        return 0
    except Gebremst as e:
        return e.daten["warten"]
    return 0


def stoeren(k, uhr, dauer, erfunden=True):
    """Ein Störer versucht es an der gemeinsamen Adresse so oft, wie er darf; gibt die Zahl der geprüften Versuche zurück."""
    ende, n = uhr[0] + dauer, 0
    while uhr[0] < ende:
        if warten := versuch(k, f"erfunden-{n}" if erfunden else "erika"):
            uhr[0] += min(warten, ende - uhr[0])
        else:
            n += 1
    return n


# --- geteilte Adresse ---

def test_stoerer_an_derselben_adresse_haelt_niemanden_lange_auf(k, uhr):
    """Zuletzt viele falsche Anmeldungen mit erfundenen Namen: wer sich richtig anmeldet, wartet höchstens Sekunden."""
    i = k.anlegen("erika", PW)
    for n in range(300):
        if warten := versuch(k, f"erfunden-{n}"):
            uhr[0] += min(warten, 900)
    uhr[0] += LANGE
    assert k.anmelden("erika", PW, GEMEINSAM) == i


def test_vertipper_an_gebremster_adresse_sperren_nicht_lange(k, uhr):
    i = k.anlegen("erika", PW)
    stoeren(k, uhr, 3000)
    for _ in range(2):
        uhr[0] += LANGE
        assert versuch(k, "erika") == 0                               # vertippt, aber geprüft
    uhr[0] += LANGE
    assert k.anmelden("erika", PW, GEMEINSAM) == i


@pytest.mark.parametrize("erfunden", [True, False])
def test_bremse_klingt_nach_dem_stoerer_ab(k, uhr, erfunden):
    """Hört der Störer auf, ist nach ein paar Stunden Ruhe alles wie vorher, nicht erst nach einem Tag."""
    k.anlegen("erika", PW)
    stoeren(k, uhr, 3000, erfunden)
    uhr[0] += 8 * 3600
    for _ in range(konten.BREMSE_FREI):
        assert versuch(k, "erika") == 0


def test_richtige_anmeldung_bremst_die_naechste_nicht(k, uhr):
    """Mehrmals hintereinander richtig, jedes Mal als neuer Browser, an einer Adresse mit vielen fremden Fehlversuchen."""
    i = k.anlegen("erika", PW)
    stoeren(k, uhr, 3000)
    uhr[0] += 900
    for _ in range(6):
        uhr[0] += 1
        assert k.anmelden("erika", PW, GEMEINSAM) == i


def test_richtige_anmeldungen_lockern_die_bremse_fuer_andere_nicht(k, uhr):
    """Wer selbst ein Konto hat, bekommt damit keinen Rateversuch bei anderen geschenkt."""
    k.anlegen("max", PW2)
    namen, ende, n = [f"name{i}" for i in range(5)], uhr[0] + TAG, 0
    grenze = hoechstens(konten.BREMSE_ADRESSE, TAG) + 3 * len(namen)
    while uhr[0] <= ende and n <= grenze:
        warten = []
        for name in namen:
            versuch(k, "max", PW2)
            warten.append(versuch(k, name))
        n += warten.count(0)
        if 0 not in warten:
            uhr[0] += min(warten)
    assert n <= grenze


# --- Raten wird nicht schneller ---

def hoechstens(frei, dauer):
    """Versuche in dieser Zeit bei wachsender Wartezeit, die nie abklingt: frei, dann nach 1, 2, 4 … 512 s, dann alle 900 s."""
    t, n = 0, frei
    while t + min(2 ** (n - frei), 900) <= dauer:
        t += min(2 ** (n - frei), 900)
        n += 1
    return n


@pytest.mark.parametrize("pause", [0, 1, 899, 1800, 18000])
def test_ein_passwort_raten_nie_schneller(k, uhr, pause):
    """Drei Tage lang an einem Namen, sofort nach jeder Wartezeit oder mit Pausen, die die Bremse abklingen lassen."""
    k.anlegen("erika", PW)
    start, n = uhr[0], 0
    while uhr[0] <= start + 3 * TAG:
        if warten := versuch(k, "erika"):
            uhr[0] += warten + pause
        else:
            n += 1
    assert konten.BREMSE_FREI < n <= hoechstens(konten.BREMSE_FREI, 3 * TAG)


def test_alle_konten_zusammen_hoechstens_drei_mehr_je_konto_und_tag(k, uhr):
    """Eine Adresse rät reihum an fünf Konten: zur Grenze je Adresse kommen nur die wenigen Versuche je Konto, die jeder hat."""
    namen = ["erika", "max", "lena", "otto", "paula"]
    for name in namen:
        k.anlegen(name, PW)
    start, n = uhr[0], 0
    while uhr[0] <= start + 2 * TAG:
        warten = [versuch(k, name) for name in namen]
        n += warten.count(0)
        if 0 not in warten:
            uhr[0] += min(warten)
    assert n <= hoechstens(konten.BREMSE_ADRESSE, 2 * TAG) + 2 * 3 * len(namen)


def test_immer_neue_namen_kommen_nicht_den_ganzen_tag_durch(k, uhr):
    """Mit erfundenen Namen gilt an einer gebremsten Adresse ein Vorrat für alle zusammen; danach geht es nur noch alle paar Minuten."""
    erster = stoeren(k, uhr, TAG)
    zweiter = stoeren(k, uhr, TAG)
    assert erster <= hoechstens(konten.BREMSE_ADRESSE, TAG) + konten.VORTRITT_ADRESSE + TAG / konten.VORTRITT_JE + 1 < 800
    assert zweiter < 450


def test_auch_nach_einem_tag_stoeren_wartet_niemand_eine_viertelstunde(k, uhr):
    i = k.anlegen("erika", PW)
    stoeren(k, uhr, TAG)
    warten = versuch(k, "erika", PW)
    assert warten <= konten.VORTRITT_JE
    uhr[0] += warten
    assert k.anmelden("erika", PW, GEMEINSAM) == i


# --- Uhr ---

@pytest.mark.parametrize("fehler", [1, 4, 5, 40])
@pytest.mark.parametrize("vor", [2, 3600, 40 * TAG])
def test_zurueckgestellte_uhr_sperrt_nie_laenger_als_sonst(k, uhr, fehler, vor):
    """Die Uhr ging vor und wird gestellt: Freie Versuche bleiben frei, sonst gilt höchstens die gewöhnliche Wartezeit, und sie läuft ab. Für
    Name, Adresse, bekannten Browser und die Bestätigung des Passworts."""
    i = k.anlegen("erika", PW)
    geraet = k.geraet_anlegen(i)
    uhr[0] += vor
    n = 0
    while n < fehler:
        if warten := versuch(k, "erika"):
            uhr[0] += warten
            vor += warten
            continue
        n += 1
    for _ in range(min(fehler, 4)):
        with pytest.raises(Abgewiesen):
            k.anmelden("erika", FALSCH, GEMEINSAM, geraet)
        with pytest.raises(Abgewiesen):
            k.bestaetigen(i, FALSCH)
    uhr[0] -= vor
    assert k.anmelden("erika", PW, GEMEINSAM, geraet) == i
    k.bestaetigen(i, PW)
    k._versuch(["g:x"])                                               # ein anderer Browser ist davon frei
    versuch(k, "erika", adresse="198.51.100.7")
    gewartet = versuch(k, "erika", PW)
    assert gewartet <= (konten.BREMSE_MAX if fehler > 4 else 0)
    uhr[0] += gewartet
    assert versuch(k, "erika", PW) == 0


def test_zurueckgestellte_uhr_und_viele_adressen(k, uhr):
    """Auch der Vorrat je Name über alle Adressen hält danach niemanden länger auf als sonst."""
    i = k.anlegen("erika", PW)
    uhr[0] += 3600
    for n in range(konten.BREMSE_NAME):
        versuch(k, "erika", adresse=f"2001:db8:0:{n:x}::/64")
    uhr[0] -= 3600
    warten = versuch(k, "erika", PW, "198.51.100.7")
    assert warten <= konten.BREMSE_NAME_JE
    uhr[0] += warten
    assert k.anmelden("erika", PW, "198.51.100.7") == i


def test_gleichzeitige_versuche_lesen_die_zeit_nacheinander(k, monkeypatch):
    """Zwei Anmeldungen von einer Adresse: Die Zeit gilt erst, wenn die Datenbank gesperrt ist, sonst läge die andere in der Zukunft."""
    echt, offen, gelesen = k._tx, [0], []
    from contextlib import contextmanager

    @contextmanager
    def tx():
        with echt() as con:
            offen[0] += 1
            try:
                yield con
            finally:
                offen[0] -= 1
    monkeypatch.setattr(k, "_tx", tx)
    monkeypatch.setattr(konten, "uhr", lambda: gelesen.append(offen[0]) or 1_800_000_000.0)
    k._versuch(k._bremse("erika", GEMEINSAM))
    assert gelesen and set(gelesen) == {1}


def test_namen_bleiben_an_gebremster_adresse_unerkennbar(tmp_path, uhr, monkeypatch):
    """Mit und ohne Konto dieses Namens: dieselben Antworten in derselben Folge und gleich viele Rechnungen."""
    rechnungen, echt, folge, anfang = [], konten.pruefe_passwort, [], uhr[0]
    monkeypatch.setattr(konten, "pruefe_passwort", lambda *a: rechnungen.append(1) or echt(*a))
    for ordner, name in (("mit", "erika"), ("ohne", "max")):
        (tmp_path / ordner).mkdir()
        k = Konten(tmp_path / ordner, Einstellungen())
        k.anlegen(name, PW)
        uhr[0] = anfang
        stoeren(k, uhr, 3000)
        rechnungen.clear()
        antworten = []
        for _ in range(12):
            uhr[0] += 4
            antworten.append(versuch(k, "erika"))
        folge.append((antworten, len(rechnungen)))
    assert folge[0] == folge[1] and 0 in folge[0][0] and folge[0][0][-1] > 0


def test_alte_eintraege_der_bremse_werden_im_betrieb_geloescht(k, uhr):
    for n in range(10):
        versuch(k, f"erfunden-{n}", adresse=f"192.0.2.{n + 20}")
    uhr[0] += 2 * TAG
    versuch(k, "erfunden", adresse="192.0.2.99")
    with k._con() as con:
        assert con.execute("SELECT count(*) FROM bremse").fetchone()[0] <= 4


# --- bekannter Browser ---

def test_bekannter_browser_kommt_immer_hinein(app, uhr):
    """Name, Adresse und Name über alle Adressen zugleich gebremst: der Browser des Inhabers meldet sich trotzdem an, auch nach
    dem Abmelden und Monate später; ein neuer Browser an derselben Adresse nicht."""
    k = app.state.konten
    with client(app) as inhaber, client(app) as fremd:
        anmelden(inhaber)
        for monat in range(3):
            inhaber.post("/api/anmeldung/abmelden")
            uhr[0] += 60 * TAG
            for n in range(konten.BREMSE_NAME + 5):
                versuch(k, "erika", adresse=f"2001:db8:{monat}:{n:x}::/64")
            for n in range(30):
                fremd.post("/api/anmeldung/lokal", json={"name": f"erfunden-{n}", "passwort": FALSCH})
                fremd.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": FALSCH})
            assert fremd.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": PW}).status_code == 429
            anmelden(inhaber)
            assert inhaber.get("/api/konto").status_code == 200


# --- SSO-Start und Einladung ---

def test_begonnene_sso_anmeldungen_sperren_niemanden(monkeypatch, env, app, anbieter, uhr):
    app = mit_sso(monkeypatch, env, anbieter)
    lena = app.state.konten.anlegen("lena", None)
    with client(app) as fremd, client(app) as c, client(app) as neu:
        anmelden(c)
        assert fehler(sso(c, anbieter, verknuepfen=True, passwort=PW)) is None
        c.post("/api/anmeldung/abmelden")
        token = app.state.konten.einladung_anlegen(lena)
        assert {fremd.post("/api/anmeldung/oidc/start", json={}).status_code for _ in range(100)} == {200}
        assert {fremd.post("/api/anmeldung/oidc/start", json={"einladung": "geraten-" * 5}).status_code for _ in range(50)} == {404}
        assert fehler(sso(c, anbieter)) is None
        assert fehler(sso(neu, anbieter, einladung=token)) == "sso_vergeben"      # derselbe Mensch beim Testanbieter


def test_gestoerter_anbieter_wird_nicht_bei_jedem_start_gefragt(monkeypatch, env, app, anbieter):
    app = mit_sso(monkeypatch, env, anbieter)
    o, abrufe = app.state.oidc, []
    from lotwise.web.oidc import Abgelehnt

    def abruf(*a, **kw):
        abrufe.append(1)
        raise Abgelehnt("http_502")
    monkeypatch.setattr(o, "_abruf", abruf)
    with client(app) as c:
        for _ in range(20):
            r = c.post("/api/anmeldung/oidc/start", json={})
            assert r.status_code == 409 and r.json()["fehler"]["grund"] == "sso_nicht_erreichbar"
    assert len(abrufe) == 1


def test_langsamer_anbieter_haelt_nicht_alle_threads_fest(monkeypatch, env, app, anbieter):
    """Viele Rücksprünge mit erfundenem Code, und der Anbieter antwortet nicht: Nur wenige fragen zugleich nach, die übrigen bekommen sofort Bescheid;
    von einer anderen Adresse geht es weiter."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from lotwise.web import oidc
    o = mit_sso(monkeypatch, env, anbieter).state.oidc
    o.discovery()
    los, da = threading.Event(), threading.Semaphore(0)

    def token(code, verifier):
        da.release()
        assert los.wait(60)
        raise oidc.Abgelehnt("http_400")
    monkeypatch.setattr(o, "_token", token)

    def ruecksprung(adresse):
        url, keks = o.start(b"g" * 32, "anmelden", "/")
        state = url.split("state=")[1].split("&")[0]
        with pytest.raises(oidc.Abgelehnt) as e:
            o.rueckruf(b"g" * 32, state, "erfunden", keks, adresse=adresse)
        return e.value.grund
    with ThreadPoolExecutor(oidc.ABRUFE) as pool:
        try:
            offen = [pool.submit(ruecksprung, "192.0.2.66") for _ in range(oidc.ABRUFE_JE_ADRESSE)]
            for _ in offen:
                assert da.acquire(timeout=60)
            assert {ruecksprung("192.0.2.66") for _ in range(20)} == {"beschaeftigt"}
            offen.append(pool.submit(ruecksprung, "198.51.100.7"))
            assert da.acquire(timeout=60)
        finally:
            los.set()
        assert {x.result() for x in offen} == {"http_400"}
    assert ruecksprung("192.0.2.66") == "http_400" and not o._laufend


# --- Schlüssel für KI-Programme ---

def test_gueltiger_schluessel_geht_immer(tmp_path, monkeypatch, uhr):
    app = ki_hilfe.bauen(tmp_path, monkeypatch)
    with ki_hilfe.ki(app) as p:
        c, falsch = p.c, {"Authorization": "Bearer lw_" + "b" * 52}
        for _ in range(60):
            c.post("/mcp", json={}, headers=falsch)
            uhr[0] += 600
            assert p.post("tools/list").status_code == 200
        for _ in range(30):
            letzte = c.post("/mcp", json={}, headers=falsch)
        assert letzte.status_code == 429 and p.post("tools/list").status_code == 200


# --- Proxy davor, aber nicht genannt ---

@pytest.mark.parametrize("proxy, xff, fehlt", [("", "203.0.113.5", True), ("10.9.9.9", "203.0.113.5", True),
                                               ("10.0.0.2", "203.0.113.5", False), ("", None, False),
                                               ("10.0.0.0/24", "203.0.113.5", False), ("10.0.0.0/24", "10.0.0.1", False)])
def test_verwalter_erfaehrt_vom_nicht_genannten_proxy(monkeypatch, env, app, proxy, xff, fehlt):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("LOTWISE_PROXY", proxy)
    app = neue_app(env)
    kopf = {"Origin": BASIS, **({"X-Forwarded-For": xff} if xff else {})}
    with TestClient(app, base_url=BASIS, headers=kopf, client=("10.0.0.2", 5000)) as c:
        anmelden(c)
        assert c.get("/api/konten").json()["proxy_fehlt"] is fehlt
    with TestClient(app, base_url=BASIS, headers=kopf, client=("::ffff:10.0.0.2", 5000)) as c:
        anmelden(c)
        assert c.get("/api/konten").json()["proxy_fehlt"] is fehlt


def test_wechselnde_angaben_im_netz_des_proxys_zaehlen_als_eine_adresse(monkeypatch, env, app):
    """Der Proxy ist als Netz eingetragen, der Aufrufer kommt aus demselben Netz."""
    from fastapi.testclient import TestClient
    monkeypatch.setenv("LOTWISE_PROXY", "10.0.0.0/24")
    app = neue_app(env)
    with TestClient(app, base_url=BASIS, headers={"Origin": BASIS}, client=("10.0.0.2", 5000)) as c:
        status = [c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": FALSCH},
                         headers={"X-Forwarded-For": f"203.0.113.{i}, 10.0.0.1"}).status_code for i in range(12)]
        assert 401 in status and 429 in status
        c.cookies.clear()
        assert c.post("/api/anmeldung/lokal", json={"name": "erika", "passwort": PW}, headers={"X-Forwarded-For": "203.0.113.99"}).status_code == 200

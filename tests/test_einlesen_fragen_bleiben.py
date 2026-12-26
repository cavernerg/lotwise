"""Ein erneuter Versuch schließt nur Fragen, die überholt sind: Eine offene Frage zu einer Zeile bleibt, auch wenn eine andere Zeile
desselben Kontoauszugs ihre Frage jedes Mal neu stellt. Und ein Beleg, der doch hin und her wechselt, hält den Nachlauf nicht auf."""
import collections
import datetime as dt
import logging

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, konto, pruefliste
from lotwise.kern import buchen
from tests import test_einlesen_muster as m

NORD, WELT, KRAN = m.ISIN["nord"], m.ISIN["welt"], m.ISIN["kran"]


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "depot.sqlite")
    depots.konto_zuordnen(c, "9999999 03", "eigen")
    db.schreibe(c, lambda c: depots.depot_zuordnen(c, "999 9999999 02", "depot_neu", {"name": "Zweit"}))
    c.ordner = tmp_path / "b"
    ein(c, m.abrechnung(isin=NORD, beleg="11", depot="01"), m.abrechnung(isin=NORD, beleg="12", depot="02", stueck="7"))
    yield c
    c.close()


def ein(con, *extrakte, salz=""):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e, salz=salz)) for i, e in enumerate(extrakte)], con.ordner, lesen=m.lesen)["dateien"]


def offen(con):
    return sorted(r[0] or r[1] for r in con.execute("SELECT unterart, art FROM pruefpunkt WHERE status = 'offen'"))


def irgendwas(con):
    """Ein Schreibvorgang, der mit den Belegen nichts zu tun hat."""
    buchen.anlegen(con, {"art": "kauf", "isin": KRAN, "datum": "2020-01-01", "stueck": 1, "netto": 1, "depot": "eigen", "quelle": "hand"})


@pytest.fixture
def versuche(monkeypatch):
    z, echt = collections.Counter(), annahme.neu_versuchen
    monkeypatch.setattr(annahme, "neu_versuchen", lambda c, dok: (z.update([dok]), echt(c, dok))[1])
    return z


def _usd(u):
    return {**u, "waehrung": "USD"}


# stellt ihre Frage bei jedem Versuch neu
IMMER = {"ohne_papier": lambda: m.umsatz("2026-03-20", "4.20", "steuererstattung_wertpapier"),
         "devisenkurs_fehlt": lambda: _usd(m.umsatz("2026-03-21", "-3.10", "depotentgelt")),
         "rueckzahlung_wartet": lambda: m.umsatz("2026-03-24", "70.00", "faellig", isin=WELT, stueck="100")}
# hat ihre Frage und wird danach übersprungen
STEHT = {"ohne_depot": lambda: m.umsatz("2026-03-22", "6.40", "steuererstattung_wertpapier", isin=NORD),
         "betrag": lambda: m.umsatz("2026-03-13", "-1300.00", "kauf", isin=NORD, belegnummer="11")}


def _auszug(con, *zeilen):
    wartet = m.ertrag(art="rueckzahlung", isin=WELT, zahltag="2026-03-24", stueck="100", steuern="0", depot="01")
    wartet["belegart"] = "kapitalrueckzahlung"             # ohne Bestand: der Beleg selbst wartet noch
    return ein(con, wartet, m.kontoauszug(list(zeilen)))[1]["dokument_id"]


@pytest.mark.parametrize("immer", IMMER)
@pytest.mark.parametrize("steht", STEHT)
def test_frage_zu_einer_uebersprungenen_zeile_bleibt_offen(con, versuche, immer, steht):
    dok = _auszug(con, IMMER[immer](), STEHT[steht]())
    fragen = [x for x in offen(con) if x in (immer, steht)]
    assert fragen == sorted((immer, steht))
    versuche.clear()
    for _ in range(3):
        db.schreibe(con, lambda c: annahme.versuchen(c, dok))
        assert [x for x in offen(con) if x in (immer, steht)] == fragen
    versuche.clear()
    annahme.wartende(con, abschnitt="auto")
    annahme.wartende(con)
    assert max(versuche.values()) <= 4
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE json_extract(daten, '$.wieder_offen') IS NOT NULL").fetchone()


def test_ueberholte_fragen_schliessen_sich_weiter(con):
    """Der Kurs ist da und das zweite Depot fällt weg: Beide Fragen sind überholt, die dritte bleibt."""
    dok = _auszug(con, IMMER["ohne_papier"](), IMMER["devisenkurs_fehlt"](), STEHT["ohne_depot"]())
    db.schreibe(con, lambda c: c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-03-20', 0.9, 'ezb')"))
    annahme.wartende(con)
    assert "devisenkurs_fehlt" not in offen(con) and {"ohne_papier", "ohne_depot"} <= set(offen(con))
    db.schreibe(con, lambda c: c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) SELECT min(id), ?, 3, 'bestaetigung' FROM buchung", (dok,)))
    db.schreibe(con, lambda c: annahme.versuchen(c, dok))
    assert "ohne_depot" not in offen(con) and "ohne_papier" in offen(con)


def test_ueberholte_frage_schliesst_sich_auch_als_letzte(con):
    dok = _auszug(con, IMMER["devisenkurs_fehlt"]())
    db.schreibe(con, lambda c: c.execute("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES ('USD', '2026-03-20', 0.9, 'ezb')"))
    annahme.wartende(con)
    assert "devisenkurs_fehlt" not in offen(con)
    assert m.zahl(con, "SELECT zustand FROM dokument WHERE id = ?", dok) == "gebucht"


# --- Beleg fehlt ---

def _spaeter(monkeypatch, tage):
    """tage Tage nach dem Eingang, für Kontoauszüge und Selbstkontrolle."""
    from lotwise.einlesen import offen as kontrolle
    tag = dt.date.today() + dt.timedelta(tage)
    monkeypatch.setattr(konto, "heute", lambda: tag)
    echt = kontrolle.offene_vorgaenge
    monkeypatch.setattr(kontrolle, "offene_vorgaenge", lambda con, heute=None, **kw: echt(con, heute or tag, **kw))


KAUF = {"buchungstag": "2026-03-16", "betrag": "-512.35", "kategorie": "kauf", "isin": WELT, "belegnummer": "77", "stueck": "20"}


@pytest.mark.parametrize("immer", IMMER)
def test_beleg_fehlt_bleibt_bis_der_beleg_kommt(con, monkeypatch, immer):
    dok = _auszug(con, IMMER[immer](), m.umsatz(**KAUF))
    _spaeter(monkeypatch, 15)
    irgendwas(con)
    assert "kauf" in offen(con)
    for i in range(3):
        db.schreibe(con, lambda c: annahme.versuchen(c, dok))
        annahme.wartende(con)
        db.schreibe(con, lambda c: c.execute("DELETE FROM einstellung WHERE schluessel = 'selbstkontrolle'"))      # volle Kontrolle
        assert offen(con).count("kauf") == 1 and "luecke" not in offen(con)
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE unterart = 'luecke'").fetchone()
    ein(con, m.abrechnung(isin=WELT, datum="2026-03-16", stueck="20", kurs="25.00", gebuehren=("12.35",), beleg="77", depot="01"))
    assert "kauf" not in offen(con) and immer in offen(con)


@pytest.mark.parametrize("hochgeladen", [True, False])
def test_faellige_zeile_bleibt_bei_ihrer_frage(con, monkeypatch, versuche, hochgeladen):
    """Ist die Abrechnung hochgeladen und wartet nur, wartet die Zeile mit; sonst fragt Lotwise nach der Buchung. Beides pendelt nicht."""
    dok = _auszug(con, IMMER["rueckzahlung_wartet"]()) if hochgeladen else ein(con, m.kontoauszug([IMMER["rueckzahlung_wartet"]()]))[0]["dokument_id"]
    _spaeter(monkeypatch, 15)
    irgendwas(con)
    vorher = offen(con)
    assert ("rueckzahlung_wartet" if hochgeladen else "konto") in vorher and "faellig" not in vorher
    versuche.clear()
    for _ in range(3):
        db.schreibe(con, lambda c: annahme.versuchen(c, dok))
        annahme.wartende(con, abschnitt="auto")
        assert offen(con) == vorher


def test_falsch_geschlossene_frage_kommt_statt_der_luecke_wieder(con, monkeypatch):
    """„Beleg fehlt“ steht als „von selbst“ geschlossen im Bestand, zur selben Zeile ist nur eine Lücke offen."""
    dok = _auszug(con, IMMER["ohne_papier"](), m.umsatz(**KAUF))
    _spaeter(monkeypatch, 15)
    irgendwas(con)
    pid = m.zahl(con, "SELECT id FROM pruefpunkt WHERE art = 'beleg_fehlt'")
    con.execute("UPDATE pruefpunkt SET status = 'erledigt', loesung = 'von selbst' WHERE id = ?", (pid,))
    db.schreibe(con, lambda c: pruefliste.anlegen(c, "unbekanntes_layout", f"luecke:dok:{dok}:2", "Beleg ohne Entscheidung: x", unterart="luecke",
                                                  dokument_id=dok, daten={"position": 2, "grund": "ohne_buchung"}))
    _spaeter(monkeypatch, 16)
    irgendwas(con)
    assert pruefliste.offen(con, pid) and "luecke" not in offen(con)


def test_beantwortetes_beleg_fehlt_kommt_nicht_wieder(con, monkeypatch):
    dok = _auszug(con, IMMER["ohne_papier"](), m.umsatz(**KAUF))
    _spaeter(monkeypatch, 15)
    irgendwas(con)
    antworten.antworten(con, m.zahl(con, "SELECT id FROM pruefpunkt WHERE art = 'beleg_fehlt'"), "ignorieren")
    _spaeter(monkeypatch, 17)
    irgendwas(con)
    db.schreibe(con, lambda c: annahme.versuchen(c, dok))
    assert "kauf" not in offen(con) and "luecke" not in offen(con)


def test_neu_gelesener_auszug_behaelt_die_frage_nach_der_fehlenden_zeile(con):
    """Beim neuen Lesen fehlt eine schon gebuchte Zeile: Die Frage dazu bleibt, auch neben einer Zeile, die immer wieder fragt."""
    alt = m.kontoauszug([IMMER["ohne_papier"](), m.umsatz("2026-03-31", "-45.00", "depotentgelt")])
    dok = ein(con, alt)[0]["dokument_id"]
    neu = m.kontoauszug([IMMER["ohne_papier"]()])
    r = annahme.neu_lesen(con, dok, con.ordner, lesen=lambda d: m.lesen(m.datei(neu)))
    assert r["geaendert"] and {"neu_gelesen", "ohne_papier"} <= set(offen(con))
    db.schreibe(con, lambda c: annahme.versuchen(c, dok))
    assert "neu_gelesen" in offen(con)


# --- Sicherung gegen jedes Hin und Her ---

@pytest.fixture
def wechselnd(con, monkeypatch, versuche):
    """Kontoauszüge, deren Frage jeder Versuch abwechselnd schließt und öffnet, gleich aus welchem Grund."""
    zeile = lambda i: m.umsatz(f"2026-04-{i + 1:02d}", "6.40", "steuererstattung_wertpapier", isin=NORD)       # noqa: E731
    doks = [r["dokument_id"] for r in ein(con, *[m.kontoauszug([zeile(i)], von=f"2026-04-{i + 1:02d}", nummer=str(i + 20)) for i in range(4)])]
    echt = annahme.neu_versuchen

    def pendeln(c, dok):
        r = echt(c, dok)
        if dok in doks:
            pid, status = c.execute("SELECT id, status FROM pruefpunkt WHERE dokument_id = ? AND unterart = 'ohne_depot'", (dok,)).fetchone()
            if versuche[dok] % 2:
                pruefliste.erledigen(c, pid)
            elif status != "offen":
                c.execute("UPDATE pruefpunkt SET status = 'offen', loesung = NULL WHERE id = ?", (pid,))
        return r
    monkeypatch.setattr(annahme, "neu_versuchen", pendeln)
    versuche.clear()
    return doks


@pytest.mark.parametrize("abschnitt", [None, 1, "auto"])
def test_wechselnder_beleg_haelt_den_nachlauf_nicht_auf(con, wechselnd, versuche, caplog, abschnitt):
    with caplog.at_level(logging.WARNING, "lotwise.einlesen"):
        annahme.wartende(con, abschnitt=abschnitt)
    assert set(wechselnd) <= set(versuche) and max(versuche.values()) <= 6
    assert offen(con).count("ohne_depot") == 4                         # im Zweifel bleibt die Frage stehen
    meldung = [r.getMessage() for r in caplog.records if "wiederkehrend=4" in r.getMessage()]
    assert len(meldung) == 1 and NORD not in caplog.text and "6.40" not in caplog.text
    assert db.einstellung(con, "wartende_bis") is None


def test_hoechstzahl_der_versuche_gilt_auch_ohne_wiederkehrenden_stand(con, wechselnd, versuche, monkeypatch, caplog):
    """Ändert jeder Versuch wirklich etwas Neues, endet der Durchgang trotzdem."""
    pendeln = annahme.neu_versuchen

    def immer_neu(c, dok):
        r = pendeln(c, dok)
        c.execute("INSERT INTO beleg_schluessel(schluessel, dokument_id) VALUES (?, ?)", (f"probe:{dok}:{versuche[dok]}", dok))
        return r
    monkeypatch.setattr(annahme, "neu_versuchen", immer_neu)
    with caplog.at_level(logging.WARNING, "lotwise.einlesen"):
        annahme.wartende(con, abschnitt=2)
    assert max(versuche.values()) <= annahme.VERSUCHE and "hoechstzahl=4" in caplog.text


@pytest.mark.usefixtures("nur_fragen")
def test_abschnitt_endet_nach_seiner_zeit_und_nichts_bleibt_liegen(con, monkeypatch):
    """Werden Belege plötzlich langsam, endet der Abschnitt trotzdem: Andere kommen dazwischen dran, und alle Belege sind danach gebucht."""
    import contextlib
    import time
    neu = "ZZ00LANG0007"
    ein(con, *[m.abrechnung(isin=neu, stueck="1", beleg=str(6000 + i)) for i in range(30)])
    p = m.zahl(con, "SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'unbekanntes_papier'")
    antworten.antworten(con, p, "anlegen", {"papier": {"name": "Neue AG"}}, danach=lambda: None)
    uhr, dauer, echt = [0.0], [], annahme.neu_versuchen
    monkeypatch.setattr(annahme.time, "monotonic", lambda: uhr[0])
    monkeypatch.setattr(annahme, "neu_versuchen", lambda c, dok: (uhr.__setitem__(0, uhr[0] + 0.9), echt(c, dok))[1])

    @contextlib.contextmanager
    def sperre():
        von = uhr[0]
        yield
        dauer.append(uhr[0] - von)
    assert time.monotonic is annahme.time.monotonic
    annahme.wartende(con, abschnitt="auto", sperre=sperre)
    assert m.zahl(con, "SELECT count(*) FROM buchung WHERE quelle = 'import' AND papier_id = (SELECT id FROM papier WHERE isin = ?)", neu) == 30
    assert max(dauer) <= annahme.ZIEL_S + 1 and db.einstellung(con, "wartende_bis") is None


def test_alle_fragen_eines_auszugs_bleiben_nebeneinander(con):
    dok = _auszug(con, *(z() for z in (*IMMER.values(), *STEHT.values())))
    db.schreibe(con, lambda c: annahme.versuchen(c, dok))
    assert set(IMMER) | set(STEHT) <= set(offen(con))

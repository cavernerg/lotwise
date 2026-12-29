"""Was die zwei Suchen am Server finden: Kontobewegungen (api_formate 17) nach Text, Notiz, Papier, Dateiname, Betrag und Tag;
Belege (api_formate 5) nach Papier, Nummer und Betrag. Liste, Summen, Monate und CSV zeigen dieselben Zeilen."""
import csv
import hashlib
import io
import json

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.einlesen import bewegungen
from lotwise.web import routen_bewegungen, routen_dokumente, suche
from tests import test_einlesen_muster as m
from tests.muster import depot as muster
from tests.test_web_bewegungen import BASIS, _alle, _aufbau, _id

KAUF = -1030.51                       # Kauf vom 13.03.2025 mit Abrechnung abr-kauf.pdf, steht in e03z.pdf und e03.pdf


@pytest.fixture(scope="module")
def konten(tmp_path_factory):
    env, erw = _aufbau(tmp_path_factory.mktemp("suche"))
    con = db.oeffnen(ms.datenbank(env))
    con.execute("UPDATE papier SET name = 'Kräuterhof Ötting AG', wkn = 'ZZ7KRH' WHERE isin = 'ZZ0000000011'")
    p = con.execute("SELECT id FROM papier WHERE isin = 'ZZ0000000011'").fetchone()[0]
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00FRUEHER1', 'isin', ?)", (p,))
    con.execute("UPDATE kontobewegung SET notiz = 'Für die Übergabe 100%' WHERE buchungstag = '2025-06-30'")
    con.close()
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c, env


def _tage(d):
    return sorted({b["buchungstag"] for b in d["bewegungen"]})


# --- Wörter ---

@pytest.mark.parametrize("q, betrag", [("12,50", 1250), ("12,5", 1250), ("12.50", 1250), ("12", 1200), ("1.234,56", 123456), ("1.234", 123400), ("1234,56", 123456),
                                       ("12,50€", 1250), ("12,50 €", 1250), ("€ 12,50", 1250), ("12,50 EUR", 1250), ("-12,50", -1250), ("- 12,50 €", -1250), ("\u221212,50", -1250),
                                       ("+12,50", 1250), ("12,505", None), ("12,", None), ("1.23,4", None), ("a12", None), ("1" * 30, None), ("²", None), ("٣", None)])
def test_betrag_in_allen_schreibweisen(q, betrag):
    (w,) = suche.worte(q)
    assert (w.betrag, w.vorzeichen) == (betrag, betrag is not None and q[0] in "+-\u2212")


@pytest.mark.parametrize("q, tage, jahrestag", [
    ("03.11.2025", ("2025-11-03", "2025-11-03"), None), ("3.11.25", ("2025-11-03", "2025-11-03"), None), ("3.11.98", ("1998-11-03", "1998-11-03"), None),
    ("3.11.", None, "-11-03"), ("03.11", None, "-11-03"), ("29.02.", None, "-02-29"), ("11.2025", ("2025-11-01", "2025-11-30"), None),
    ("2.2024", ("2024-02-01", "2024-02-29"), None), ("2025", ("2025-01-01", "2025-12-31"), None),
    ("31.02.2025", None, None), ("13.2025", None, None), ("0.2025", None, None), ("1.13.", None, None), ("20251103", None, None), ("٢٠٢٥", None, None)])
def test_tag_in_allen_schreibweisen(q, tage, jahrestag):
    (w,) = suche.worte(q)
    assert (w.tage, w.jahrestag) == (tage, jahrestag)


def test_worte_behalten_ihre_stelle():
    assert [(w.nr, w.text) for w in suche.worte("Miete 12,50 € März")] == [(0, "miete"), (1, "12,50"), (3, "maerz")]
    assert [w.text for w in suche.worte("a - b €")] == ["a", "-", "b", "€"]              # ohne Betrag daneben bleiben es Wörter
    assert len(suche.worte("x " * 30)) == 10 and suche.worte(None) == suche.worte("  ") == []


# --- Kontobewegungen ---

@pytest.mark.parametrize("q", ["kräuterhof", "KRAEUTER ötting", "ZZ0000000011", "zz000000001", "zz7krh", "ZZ00FRUEHER1", "abr-kauf", "1030,51", "1.030,51 €", "-1030,51",
                               "1030.51", "ötting 1.030,51 13.03.2025", "kräuterhof 3.2025 2025"])
def test_findet_den_kauf(konten, q):
    d = _alle(konten[0], q=q)
    assert [(b["buchungstag"], b["betrag"]) for b in d["bewegungen"]] == [("2025-03-13", KAUF)]


@pytest.mark.parametrize("q, tage", [
    ("übergabe", ["2025-06-30"]), ("UEBERGABE 100%", ["2025-06-30"]), ("1,23", ["2025-06-30"]), ("e06.pdf", []),
    ("03.01.2025", ["2025-01-03"]), ("3.1.25", ["2025-01-03"]), ("03.01.", ["2025-01-03"]), ("12.2025", ["2025-12-20"]), ("4.2026", ["2026-04-08"]),
    ("lohn 3210", ["2025-01-03", "2025-02-03"]), ("lohn 3210 2.2025", ["2025-02-03"]), ("lohn 950", []), ("übergabe kräuterhof", []), ("+1030,51", []), ("29.02.", [])])
def test_findet_notiz_betrag_und_tag(konten, q, tage):
    d = _alle(konten[0], q=q)
    assert _tage(d) == tage and (d["anzahl"] > 0) == bool(tage)


def test_vorzeichen_nur_wenn_getippt(konten):
    c, _ = konten
    beide, aus, ein = (_alle(c, q=q)["bewegungen"] for q in ("200", "-200", "+200,00"))
    assert {b["betrag"] for b in aus} == {-200.0} and all(b["betrag"] == 200 for b in ein)
    assert {b["id"] for b in aus + ein} <= {b["id"] for b in beide}


def test_jahr_trifft_den_buchungstag_und_weiter_den_text(konten):
    c, _ = konten
    jahr = {b["id"] for b in _alle(c, von="2026-01-01", bis="2026-12-31")["bewegungen"]}
    assert jahr and jahr <= {b["id"] for b in _alle(c, q="2026")["bewegungen"]}


def _ueberall_dasselbe(c, q):
    """Liste, Summen, Monate und CSV zeigen dieselben Zeilen; gibt die der Liste."""
    d, monate = _alle(c, q=q), c.get("/api/bewegungen/monate", params={"q": q}).json()["monate"]
    r = c.get("/api/bewegungen.csv", params={"q": q})
    assert r.status_code == 200
    zeilen = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))[1:]
    assert d["anzahl"] == len(d["bewegungen"]) == len(zeilen) == sum(x["anzahl"] for x in d["summen"]) == sum(x["anzahl"] for x in monate)
    assert [z[1] for z in zeilen] == [b["buchungstag"] for b in d["bewegungen"]]
    for s in d["summen"]:
        assert s["summe"] == pytest.approx(sum(x["summe"] for x in monate if x["waehrung"] == s["waehrung"]))
        assert s["summe"] == pytest.approx(sum(b["betrag"] for b in d["bewegungen"] if b["waehrung"] == s["waehrung"]))
    return d["bewegungen"]


@pytest.mark.parametrize("q", ["kräuterhof", "übergabe", "950", "-950,00", "3.2025", "2025", "20.12.", "e03", "sepa 1.000", "gibtesnicht"])
def test_liste_summen_monate_und_csv_zeigen_dasselbe(konten, q):
    _ueberall_dasselbe(konten[0], q)


def test_neues_papier_nach_umtausch_und_notiz_von_hand(tmp_path):
    env, _ = _aufbau(tmp_path)
    con = db.oeffnen(ms.datenbank(env))
    alt = con.execute("SELECT id FROM papier WHERE isin = 'ZZ0000000011'").fetchone()[0]
    neu = muster.papier(con, "ZZ00NEUHOF17", name="Nachfolger Quellwald")
    muster.roh(con, "kennungswechsel", "2026-05-04", papier_id=neu, gegen_papier_id=alt, verh_z=1, verh_n=1)
    konto, zeile = con.execute("SELECT konto, id FROM kontobewegung WHERE buchungstag = '2025-01-02'").fetchone()
    con.execute("INSERT INTO kontobuchung(konto, art, datum, betrag_kw, notiz, quelle, bewegung_id) VALUES (?, 'einzahlung', '2025-01-02', 500000, 'Aus dem Sparbüchslein', 'hand', ?)", (konto, zeile))
    con.close()
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        for q in ("quellwald", "ZZ00NEUHOF17"):
            assert [b["betrag"] for b in _alle(c, q=q)["bewegungen"]] == [KAUF]
        (b,) = _alle(c, q="sparbuechslein")["bewegungen"]
        assert b["id"] == zeile and b["notiz"] == "Aus dem Sparbüchslein"


def test_stornierter_umtausch_zaehlt_nicht(tmp_path):
    """Nach dem Storno gehört das neue Papier nicht mehr zum alten; bei zwei Umtauschen gilt wie im Depot der frühere."""
    env, _ = _aufbau(tmp_path)
    con = db.oeffnen(ms.datenbank(env))
    alt = con.execute("SELECT id FROM papier WHERE isin = 'ZZ0000000011'").fetchone()[0]
    neu, frueher = (muster.papier(con, i, name=n) for i, n in (("ZZ00NEUHOF17", "Nachfolger Quellwald"), ("ZZ00NEUHOF25", "Nachfolger Birkengrund")))

    def tausch(tag, papier, **mehr):
        return muster.roh(con, "kennungswechsel", tag, papier_id=papier, gegen_papier_id=alt, verh_z=1, verh_n=1, **mehr)
    try:
        with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
            belege = lambda q: c.get("/api/dokumente", params={"q": q}).json()["anzahl"]  # noqa: E731
            finden = lambda q: [b["betrag"] for b in _ueberall_dasselbe(c, q)]  # noqa: E731
            falsch = tausch("2026-04-01", neu)
            assert finden("quellwald") == [KAUF] and belege("quellwald")
            tausch("2026-04-01", neu, storno_von=falsch)
            assert finden("quellwald") == [] and belege("quellwald") == 0 and finden("kräuterhof") == []
            spaeter = tausch("2026-05-04", neu)
            erster = tausch("2026-04-20", frueher)
            assert finden("birkengrund") == [KAUF] and finden("quellwald") == []
            assert erster > spaeter
    finally:
        con.close()


def test_suche_liest_einen_einzigen_stand(tmp_path):
    """Bucht jemand während der Suche ein neues Papier, zeigt sie den Stand davor, statt abzubrechen."""
    env, erw = _aufbau(tmp_path)
    con, schreiber = db.oeffnen(ms.datenbank(env)), db.oeffnen(ms.datenbank(env))
    nr = iter(range(10, 99))

    def dazwischen(sql):
        if "FROM papier_kennung" in sql:                       # die Papiere sind gelesen, alles andere noch nicht
            n = next(nr)
            p = muster.papier(schreiber, f"ZZ00MITTEN{n}", name="Mittendrin")
            schreiber.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?, 'isin', ?)", (f"ZZ00MITTE{n}X", p))
            b = muster.roh(schreiber, "kauf", "2025-03-14", papier_id=p, stueck_e6=1_000_000, netto_ct=100)
            schreiber.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) VALUES (?, ?, ?, 'bestaetigung')", (b, erw["dokumente"]["abr-kauf"], 100 + n))
    try:
        con.set_trace_callback(dazwischen)
        assert routen_dokumente.suchen(con, None, None, None, 0, 50, "abr-kauf")["anzahl"] == 1
        for weg in (routen_bewegungen.liste, routen_bewegungen.monate):
            assert weg(con, {"q": "abr-kauf"})
        assert schreiber.execute("SELECT count(*) FROM papier WHERE name = 'Mittendrin'").fetchone()[0] == 3
    finally:
        con.set_trace_callback(None)
        con.close()
        schreiber.close()


def test_umlaute_in_zwei_zeichen(tmp_path):
    """Dateinamen von einem Mac können „ä“ als „a“ mit angehängten Punkten enthalten."""
    assert bewegungen.suchform("Kra\u0308uter O\u0308l Stra\u00dfe") == bewegungen.suchform("Kräuter Öl Straße") == "kraeuter oel strasse"
    env, erw = _aufbau(tmp_path)
    con = db.oeffnen(ms.datenbank(env))
    con.execute("UPDATE dokument SET dateiname = 'Ku\u0308rbis.pdf' WHERE id = ?", (erw["dokumente"]["abr-kauf"],))
    con.close()
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        for q in ("kürbis", "kuerbis", "ku\u0308rbis"):
            assert [b["betrag"] for b in _alle(c, q=q)["bewegungen"]] == [KAUF]
            assert c.get("/api/dokumente", params={"q": q}).json()["anzahl"] == 1


def test_dateiname_des_kontoauszugs_zaehlt_nicht(tmp_path):
    """Auch nicht, wenn der Auszug selbst gebucht hat (Rolle haupt); der Dateiname der Abrechnung zählt weiter."""
    env, erw = _aufbau(tmp_path)
    con = db.oeffnen(ms.datenbank(env))
    con.execute("UPDATE dokument SET dateiname = 'Kontoauszug Zettelmonat ' || id || '.pdf' WHERE belegart = 'kontoauszug'")
    con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) VALUES (?, ?, 1, 'haupt')", (erw["einlieferung"], erw["dokumente"]["e01"]))
    assert con.execute("SELECT count(*) FROM kontobewegung_buchung WHERE rolle = 'haupt'").fetchone()[0]
    con.close()
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        betraege = {q: sorted(b["betrag"] for b in _alle(c, q=q)["bewegungen"]) for q in ("kontoauszug", "zettelmonat", "abr-kauf.pdf", "pdf")}
        assert betraege == {"kontoauszug": [], "zettelmonat": [], "abr-kauf.pdf": [KAUF], "pdf": [KAUF, 47.81]}      # Kauf und Dividende haben einen Beleg


def test_ausgeblendetes_konto_bleibt_draussen(tmp_path):
    env, _ = _aufbau(tmp_path)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        worte = ("lohn", "3210", "03.01.2025")
        assert all(_alle(c, q=q)["anzahl"] for q in worte)
        assert c.put(f"/api/bankkonten/{_id('05')}", json={"umfang": "aus"}).status_code == 200
        for q in worte:
            assert _alle(c, q=q)["anzahl"] == 0 and c.get("/api/bewegungen/monate", params={"q": q}).json() == {"monate": []}
            assert len(c.get("/api/bewegungen.csv", params={"q": q}).content.decode("utf-8-sig").splitlines()) == 1


# --- Belege ---

@pytest.fixture(scope="module")
def belege(tmp_path_factory):
    env = ms.umgebung(tmp_path_factory.mktemp("belege"), basis_url=BASIS)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        c.app.state.lesen = m.lesen
        dateien = {"einzeln": m.abrechnung(isin="ZZ00NORD0002", beleg="7700123", stueck="7", kurs="311.11"),
                   "sammel": m.abrechnung(isin="ZZ00NORD0002", datum="2026-03-20", stueck="30", kurs="25.50", zusammenfassung=True, ordernummer="88005544",
                                          teile=[("7700201", "10", "255.00"), ("7700202", "20", "510.00")]),
                   "offen": m.abrechnung(isin="ZZ00OFFEN018", wkn="ZZ0FFN", name="Ungebucht Wolkenstein", beleg="7700999", urteil="pruefen", gruende=("Muster",), stueck="3", kurs="41.41"),
                   "auszug": m.kontoauszug([m.umsatz("2026-03-05", "-7391.83", "zahlungsverkehr", belegnummer="6600777", vorgang="Miete Geheimgasse", name="Privat Person")], nummer="901")}
        r = c.post("/api/dokumente", files=[("dateien", (f"{n}.pdf", m.datei(e), "application/pdf")) for n, e in dateien.items()]).json()
        ids = {d["datei"][:-4]: d["dokument_id"] for d in r["dateien"]}
        assert {d["datei"]: bool(d.get("buchungen")) for d in r["dateien"]} == {"einzeln.pdf": True, "sammel.pdf": True, "offen.pdf": False, "auszug.pdf": False}, r
        yield c, env, ids


def _dok(c, q, **p):
    return {d["id"] for s in range(1, 6) for d in c.get("/api/dokumente", params={"q": q, "seite": s, **p}).json()["dokumente"]}


@pytest.mark.parametrize("q, name", [("7700123", "einzeln"), ("77001", "einzeln"), ("88005544", "sammel"), ("7700202", "sammel"), ("7700999", "offen"),
                                     ("2187,67", "einzeln"), ("2.187,67 €", "einzeln"), ("-2187.67", "einzeln"), ("2177,77", "einzeln"),
                                     ("wolkenstein", "offen"), ("ZZ00OFFEN018", "offen"), ("zz0ffn", "offen"), ("124,23", "offen"), ("7700123 2187,67 € einzeln", "einzeln")])
def test_beleg_nach_nummer_betrag_und_papier(belege, q, name):
    c, _, ids = belege
    assert _dok(c, q) == {ids[name]}


def test_beleg_nach_isin_und_wkn(belege):
    c, env, ids = belege
    con = db.oeffnen(ms.datenbank(env))
    con.execute("UPDATE papier SET wkn = 'ZZ9NRD' WHERE isin = 'ZZ00NORD0002'")
    con.close()
    assert {ids["einzeln"], ids["sammel"]} <= _dok(c, "zz00nord0002") == _dok(c, "ZZ9NRD")
    assert ids["offen"] not in _dok(c, "zz00nord0002")


def test_private_kontozeilen_und_kurze_zahlen_nicht(belege):
    c, _, ids = belege
    for q in ("geheimgasse", "7391,83", "6600777"):
        assert _dok(c, q) == set()
    assert ids["einzeln"] not in _dok(c, "123")                         # drei Ziffern träfen in langen Nummern fast überall
    assert ids["auszug"] in _dok(c, "auszug")


def test_alle_papiere_eines_belegs(belege):
    c, env, ids = belege
    con = db.oeffnen(ms.datenbank(env))
    dok = con.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle, belegart) VALUES (?, 'mehrere.pdf', 'm/x', 'upload', 'kundenreporting')", (hashlib.sha256(b"x").hexdigest(),)).lastrowid
    gebucht = con.execute("SELECT min(b.id), p.isin FROM buchung b JOIN papier p ON p.id = b.papier_id WHERE b.art = 'kauf' GROUP BY p.id LIMIT 3").fetchall()
    for i, (b, _) in enumerate(gebucht):
        con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, rolle, position) VALUES (?, ?, 'bestaetigung', ?)", (b, dok, 50 + i))
    con.close()
    assert len(gebucht) == 3 and all(dok in _dok(c, isin) for _, isin in gebucht)
    assert dok in _dok(c, " ".join(isin for _, isin in gebucht))


def test_nummer_nur_aus_dem_juengsten_extrakt(belege):
    c, env, _ = belege
    con = db.oeffnen(ms.datenbank(env))
    dok = con.execute("INSERT INTO dokument(sha256, dateiname, pfad, quelle, belegart) VALUES (?, 'neu.pdf', 'm/y', 'upload', 'wertpapierabrechnung')", (hashlib.sha256(b"y").hexdigest(),)).lastrowid
    for nr in ("5500111", "5500222"):
        con.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?, 'm', ?, ?)", (dok, nr, json.dumps({"schluessel": {"belegnummer": nr}, "vorgaenge": []})))
    con.close()
    assert _dok(c, "5500222") == {dok} and _dok(c, "5500111") == set()


def test_belegart_bleibt_beim_richtigen_wort(belege):
    """Die Oberfläche schickt je getipptem Wort die passenden Arten; ein „€“ dazwischen verschiebt sie nicht."""
    c, _, ids = belege
    assert _dok(c, "2187,67 € abrechnung", art=["", "", "wertpapierabrechnung"]) == {ids["einzeln"]}

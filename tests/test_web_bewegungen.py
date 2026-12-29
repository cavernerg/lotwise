"""Routen der Kontobewegungen (api_formate 17) im echten App-Aufbau: Filter einzeln und zusammen, Summen über alle gefilterten
Zeilen, Weiterblättern ohne Doppel und Lücke, Suche, ausgeblendete Konten, Ausblenden mit Vorschau und Löschen der Auszüge,
CSV, keine volle Kontonummer, fremdes Konto; großes Konto über Indizes, feste Zahl von Abfragen, Seite unter 50 KB."""
import csv
import io
import json
import random
import re

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.einlesen import bewegungen
from lotwise.web import routen_bewegungen as rb
from tests.muster import kontobewegungen as kb

BASIS = "https://depot.muster.test"


KENNUNG = {}            # (Nummer, Währung) -> Kennung; jedes Muster legt die Bankkonten in derselben Folge an


def _aufbau(tmp):
    env = ms.umgebung(tmp, muster=False, basis_url=BASIS)
    con = db.oeffnen(ms.datenbank(env))
    erw = kb.einrichten(con, ms.datenbank(env).parent / "belege")
    KENNUNG.update({(r[0], r[1]): bewegungen.kennung(r[2]) for r in con.execute("SELECT nummer, waehrung, id FROM bankkonto")})
    con.close()
    return env, erw


@pytest.fixture(scope="module")
def lesen(tmp_path_factory):
    env, erw = _aufbau(tmp_path_factory.mktemp("web"))
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c, erw, env


@pytest.fixture
def schreiben(tmp_path):
    env, erw = _aufbau(tmp_path)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        yield c, erw, env


def _id(k):
    return KENNUNG[kb.KONTEN[k][0].replace(" ", ""), kb.KONTEN[k][1]]


def _alle(c, **filter_):
    r = c.get("/api/bewegungen", params={**filter_, "je_seite": 500})
    assert r.status_code == 200, r.text
    return r.json()


def test_liste_alle_konten_mit_summen(lesen):
    c, erw, _ = lesen
    d = _alle(c)
    assert d["anzahl"] == len(d["bewegungen"]) == sum(k["zeilen"] for k in erw["konten"].values()) and d["weiter"] is None
    eur = next(s for s in d["summen"] if s["waehrung"] == "EUR")
    zeilen = [b for b in d["bewegungen"] if b["waehrung"] == "EUR"]
    assert eur["anzahl"] == len(zeilen) and eur["ein"] == pytest.approx(sum(b["betrag"] for b in zeilen if b["betrag"] > 0))
    assert eur["summe"] == pytest.approx(eur["ein"] + eur["aus"])
    b = next(x for x in d["bewegungen"] if x["bankkategorie"] == "kauf")
    assert (b["konto"], b["bankkonto"], b["betrag"], b["wertpapier"], b["zustand"]) == ("…03", _id("03"), -1030.51, True, "buchung")
    assert b["buchungen"] and b["fundstellen"] == 2 and b["fundstelle"]["seite"] == 1 and len(b["fundstelle"]["rechteck"]) == 4
    assert {x["zustand"] for x in d["bewegungen"] if not x["wertpapier"]} == {None}
    assert [x["buchungstag"] for x in d["bewegungen"]] == sorted((x["buchungstag"] for x in d["bewegungen"]), reverse=True)


def test_abrechnung_zur_buchung(lesen):
    """`buchungen[].beleg` ist die Abrechnung, nie der Kontoauszug, auch wenn er selbst gebucht hat."""
    c, erw, _ = lesen
    dok, je = erw["dokumente"], {}
    for b in _alle(c)["bewegungen"]:
        for x in b["buchungen"]:
            je.setdefault(b["art"], set()).add(x["beleg"])
    assert je == {"wertpapier": {dok["abr-kauf"]}, "ertrag": {dok["dividende"]}, "gebuehr": {None}}


@pytest.mark.parametrize("filter_, anzahl", [
    ({"konto": "05"}, 6), ({"depot": "eigen"}, 19), ({"konto": "03,04"}, 19), ({"von": "2025-04-01", "bis": "2025-04-30"}, 4),
    ({"richtung": "ein", "konto": "05"}, 3), ({"richtung": "aus", "konto": "05"}, 3), ({"min": "1000", "max": "1000"}, 3),
    ({"min": "3000"}, 3), ({"art": "sonstiges"}, 6), ({"art": "einzahlung,auszahlung"}, 11), ({"zustand": "ohne_buchung"}, 2),
    ({"q": "gutschr"}, 7), ({"q": "überweis"}, 7), ({"q": "UEBERWEIS sepa"}, 7), ({"q": "gutschr", "konto": "05"}, 3),
    ({"konto": "03", "richtung": "aus", "von": "2025-01-01", "bis": "2025-12-31"}, 8)])
def test_filter(lesen, filter_, anzahl):
    c, *_ = lesen
    f = dict(filter_)
    if "konto" in f:
        f["konto"] = ",".join(_id(k) for k in f["konto"].split(","))
    d = _alle(c, **f)
    assert d["anzahl"] == len(d["bewegungen"]) == anzahl, d["anzahl"]
    assert sum(s["anzahl"] for s in d["summen"]) == anzahl


def test_summen_ueber_alle_gefilterten_nicht_nur_die_seite(lesen):
    c, *_ = lesen
    ganz, seite = _alle(c, konto=_id("03")), c.get("/api/bewegungen", params={"konto": _id("03"), "je_seite": 2}).json()
    assert len(seite["bewegungen"]) == 2 and seite["summen"] == ganz["summen"] and seite["anzahl"] == ganz["anzahl"]


def test_monate_wie_die_liste(lesen):
    c, erw, _ = lesen
    r = c.get("/api/bewegungen/monate")
    assert r.status_code == 200, r.text
    l = r.json()["monate"]
    assert [m["monat"] for m in l] == sorted((m["monat"] for m in l), reverse=True)
    for m in l:                                               # je Monat und Währung dieselben Summen wie die Liste mit diesem Zeitraum
        d = _alle(c, von=m["monat"] + "-01", bis=m["monat"] + "-31")
        s = next(x for x in d["summen"] if x["waehrung"] == m["waehrung"])
        assert {k: m[k] for k in ("ein", "aus", "summe", "anzahl")} == {k: s[k] for k in ("ein", "aus", "summe", "anzahl")}
    assert sum(m["anzahl"] for m in l) == _alle(c)["anzahl"]
    eins = c.get("/api/bewegungen/monate", params={"konto": _id("05")}).json()["monate"]
    assert sum(m["anzahl"] for m in eins) == _alle(c, konto=_id("05"))["anzahl"] < sum(m["anzahl"] for m in l)
    assert c.get("/api/bewegungen/monate", params={"von": "gestern"}).status_code == 422


@pytest.mark.parametrize("folge", ["neu", "alt"])
def test_weiterblaettern_ohne_doppel_und_luecke(lesen, folge):
    c, *_ = lesen
    alle, ab, seiten = [], None, 0
    while True:
        r = c.get("/api/bewegungen", params={"je_seite": 3, "folge": folge, **({"ab": ab} if ab else {})}).json()
        alle += r["bewegungen"]
        seiten += 1
        ab = r["weiter"]
        if not ab:
            break
    voll = _alle(c, folge=folge)["bewegungen"]
    assert [b["id"] for b in alle] == [b["id"] for b in voll] and len(set(b["id"] for b in alle)) == len(alle)
    assert seiten == -(-len(voll) // 3)
    schluessel = [(b["buchungstag"], b["id"]) for b in alle]
    assert schluessel == sorted(schluessel, reverse=folge == "neu")


def test_keine_volle_kontonummer_und_iban_gekuerzt(lesen):
    c, erw, _ = lesen
    texte = [c.get("/api/bewegungen", params={"je_seite": 500}).text, c.get("/api/bankkonten").text,
             c.get("/api/bewegungen.csv").content.decode("utf-8-sig")]
    for t in texte:
        assert "9999999" not in t and not any(i in t for i in erw["iban"].values())
    assert bewegungen.kurz(f"an {erw['iban']['05']} Miete") == f"an …{erw['iban']['05'][-4:]} Miete"
    assert bewegungen.kurz("FIL/DEPOT-NR: 999/999999901BEISPIEL") == "FIL/DEPOT-NR: …01BEISPIEL"


def test_bankkonten(lesen):
    c, erw, _ = lesen
    d = c.get("/api/bankkonten").json()
    k = {b["nummer"]: b for b in d["bankkonten"]}
    assert d["anzahl"] == 4 and set(k) == {"…03", "…04", "…05", "…06"}
    assert (k["…03"]["depot"], k["…04"]["depot"], k["…05"]["depot"], k["…06"]["depot"]) == ("eigen", "eigen", None, None)
    assert k["…03"]["zeilen"] == 17 and k["…03"]["auszuege"] == 12 and k["…03"]["umfang"] == "alle"
    assert k["…03"]["abdeckung"] == {"von": "2026-04-01", "bis": "2026-04-30"} and k["…03"]["bereiche"] == erw["konten"]["03"]["bereiche"]
    assert [lu["art"] for lu in k["…03"]["luecken"]] == ["saldo", "unsicher"] and k["…03"]["luecken"][0]["sprung"] == -300.0
    assert k["…03"]["luecken"][1]["dokument_id"] == erw["dokumente"]["e12"]
    assert k["…03"]["hinweise"] == [{"art": "nummer", "von": "2025-06-30", "bis": "2025-08-01",
                                     "dokumente": [erw["dokumente"]["e06"], erw["dokumente"]["e08"]]}] and k["…05"]["hinweise"] == []
    assert k["…05"]["luecken"] == [] and k["…05"]["id"] == _id("05")


def test_csv_deutsch_und_englisch(lesen):
    c, *_ = lesen
    de = c.get("/api/bewegungen.csv", params={"konto": _id("05")})
    assert de.status_code == 200 and de.headers["content-type"].startswith("text/csv") and "attachment" in de.headers["content-disposition"]
    assert de.content.startswith("\ufeff".encode())
    zeilen = list(csv.reader(io.StringIO(de.content.decode("utf-8-sig")), delimiter=";"))
    assert zeilen[0][:3] == ["Bankkonto", "Buchungstag", "Wertstellung"] and len(zeilen) == 7
    assert any(z[6] == "3210,00" for z in zeilen[1:]) and all(z[0] == "…05" for z in zeilen[1:])
    en = c.get("/api/bewegungen.csv", params={"konto": _id("05"), "sprache": "en"}).content.decode("utf-8-sig")
    zeilen = list(csv.reader(io.StringIO(en)))
    assert zeilen[0][:2] == ["Bank account", "Booking date"] and any(z[6] == "3210.00" for z in zeilen[1:])
    assert c.get("/api/bewegungen.csv", params={"sprache": "fr"}).status_code == 422


def test_ungueltige_filter_und_fremdes_konto(lesen):
    c, _, env = lesen
    for p in ({"von": "13.03.2026"}, {"richtung": "hin"}, {"art": "haushalt"}, {"min": "-1"}, {"je_seite": "0"}, {"ab": "x"},
              {"zustand": "alle"}, {"folge": "quer"}):
        assert c.get("/api/bewegungen", params=p).status_code in (400, 422), p
    assert c.get("/api/bewegungen", params={"konto": "konto:000000000000"}).status_code == 404
    zweit = ms.kopfzeilen(env, nutzer="zweit")
    assert c.get("/api/bewegungen", params={"konto": _id("03")}, headers=zweit).status_code == 404
    assert c.put(f"/api/bankkonten/{_id('03')}", json={"name": "x"}, headers=zweit).status_code == 404
    assert c.get("/api/bewegungen", headers=zweit).json()["anzahl"] == 0


def test_ausblenden_vorschau_und_wieder_einblenden(schreiben):
    c, erw, env = schreiben
    giro = _id("05")
    stand = c.get("/api/status").json()["datenstand"]
    v = c.put(f"/api/bankkonten/{giro}", params={"vorschau": 1}, json={"umfang": "aus", "auszuege_loeschen": True}).json()
    assert v["geloescht"] == {"zeilen": 6, "eigene_angaben": 0, "regeln": 0, "dokumente": 2}
    assert v["auszuege"] == {"anzahl": 2, "loeschbar": True, "gebucht": 0, "ohne_waehrung": 0}
    assert c.get("/api/status").json()["datenstand"] == stand and _alle(c, konto=giro)["anzahl"] == 6
    r = c.put(f"/api/bankkonten/{giro}", json={"umfang": "aus", "name": "Girokonto"})
    assert r.status_code == 200 and r.json()["geloescht"]["zeilen"] == 6 and r.json()["bankkonto"]["umfang"] == "aus"
    assert r.json()["bankkonto"]["name"] == "Girokonto"
    assert _alle(c, konto=giro)["anzahl"] == 0 and _alle(c)["anzahl"] == 20
    assert "…05" not in c.get("/api/bewegungen.csv").content.decode("utf-8-sig")
    assert c.put(f"/api/bankkonten/{giro}", json={"umfang": "alle"}).status_code == 200
    assert _alle(c, konto=giro)["anzahl"] == 6


def test_auszuege_loeschen_nur_ohne_buchungsbezug(schreiben):
    c, erw, env = schreiben
    v = c.put(f"/api/bankkonten/{_id('03')}", params={"vorschau": 1}, json={"umfang": "aus", "auszuege_loeschen": True}).json()
    assert v["auszuege"]["loeschbar"] is False and v["auszuege"]["gebucht"] > 0
    r = c.put(f"/api/bankkonten/{_id('03')}", json={"umfang": "aus", "auszuege_loeschen": True})
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "dokument_gebucht"
    assert _alle(c, konto=_id("03"))["anzahl"] == 17                      # nichts geändert
    assert c.put(f"/api/bankkonten/{_id('05')}", json={"auszuege_loeschen": True}).status_code == 422     # nur ausgeblendet
    r = c.put(f"/api/bankkonten/{_id('05')}", json={"umfang": "aus", "auszuege_loeschen": True}).json()
    assert r["geloescht"]["dokumente"] == 2
    belege = ms.datenbank(env).parent / "belege"
    con = db.oeffnen(ms.datenbank(env))
    assert not con.execute("SELECT 1 FROM dokument WHERE id IN (?, ?)", (erw["dokumente"]["g01"], erw["dokumente"]["g02"])).fetchone()
    assert all((belege / p).is_file() for (p,) in con.execute("SELECT pfad FROM dokument"))
    con.close()
    for falsch in ({"umfang": "halb"}, {"name": "x" * 61}, {"name": 3}, {"unbekannt": 1}, {"auszuege_loeschen": "ja"}):
        assert c.put(f"/api/bankkonten/{_id('04')}", json=falsch).status_code in (400, 422), falsch


# --- großes Konto: 100.000 Bewegungen direkt in die Datenbank ---

@pytest.fixture(scope="module")
def gross(tmp_path_factory):
    con = db.oeffnen(tmp_path_factory.mktemp("gross") / "depot.sqlite")
    rnd = random.Random(7)
    con.execute("BEGIN")
    for i, n in ((1, "999999907"), (2, "999999908")):
        con.execute("INSERT INTO bankkonto(id, nummer, waehrung) VALUES (?, ?, 'EUR')", (i, n))
    con.executemany("""INSERT INTO kontobewegung(schluessel, konto, buchungstag, valuta, betrag_kw, waehrung, betrag_ct, saldo_kw, vorgang,
                       text, suchtext, bankkategorie, wertpapier, art, art_quelle) VALUES (?,?,?,?,?, 'EUR', ?, 0, 'Kartenzahlung', ?, ?,
                       'zahlungsverkehr', 0, 'sonstiges', 'bank')""",
                    [(f"bew:k|{i}", 1 if i % 2 else 2, f"{1990 + i % 36}-{1 + i % 12:02d}-{1 + i % 28:02d}",
                      f"{1990 + i % 36}-{1 + i % 12:02d}-{1 + i % 28:02d}", (b := rnd.randint(-50000, 50000)), b,
                      t := f"Beispielladen {i % 97} Einkauf Nummer {i} mit einem längeren Verwendungszweck",
                      bewegungen.suchform(f"Kartenzahlung {t}")) for i in range(100_000)])
    # 420 Auszüge; jede zehnte Bewegung steht in zweien
    con.executemany("INSERT INTO dokument(id, sha256, dateiname, pfad, quelle, belegart) VALUES (?, ?, 'a.pdf', ?, 'upload', 'kontoauszug')",
                    [(d, f"{d:064x}", f"p{d}") for d in range(1, 421)])
    con.executemany("INSERT INTO extrakt(id, dokument_id, parser, parser_version, daten) VALUES (?, ?, 'p', '1', ?)",
                    [(d, d, json.dumps({"konto_umsaetze": [{"position": i, "quelle": {"seite": 1, "zeile": i}} for i in range(240)],
                                       "rechtecke": {f"1/{i}": [56.7, 100.5 + i, 538.6, 110.5 + i] for i in range(240)}})) for d in range(1, 421)])
    con.execute("""INSERT INTO kontobewegung_fundstelle(dokument_id, position, bewegung_id, extrakt_id)
                   SELECT 1 + (id - 1) / 240, (id - 1) % 240, id, 1 + (id - 1) / 240 FROM kontobewegung""")
    con.execute("""INSERT INTO kontobewegung_fundstelle(dokument_id, position, bewegung_id, extrakt_id)
                   SELECT 2 + (id - 1) / 240, 1000 + (id - 1) % 240, id, 2 + (id - 1) / 240 FROM kontobewegung WHERE id % 10 = 0""")
    # jede Bewegung ab 2025 hat eine Buchung mit Abrechnung (Dokument 1000), der Kontoauszug bestätigt sie
    con.execute("INSERT OR IGNORE INTO depot(id, name) VALUES ('eigen', 'Eigenes Depot')")
    con.execute("INSERT INTO dokument(id, sha256, dateiname, pfad, quelle, belegart) VALUES (1000, ?, 'b.pdf', 'p1000', 'upload', 'abrechnung')", (f"{1000:064x}",))
    con.execute("""INSERT INTO buchung(id, depot_id, art, unterart, datum, brutto_ct, netto_ct, quelle)
                   SELECT id, 'eigen', 'gebuehr', 'depotentgelt', buchungstag, -abs(betrag_kw), -abs(betrag_kw), 'import'
                   FROM kontobewegung WHERE buchungstag >= '2025-01-01'""")
    con.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) SELECT id, 1000, id, 'haupt' FROM buchung")
    con.execute("""INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) SELECT u.id, f.dokument_id, f.position, 'bestaetigung'
                   FROM buchung u JOIN kontobewegung_fundstelle f ON f.bewegung_id = u.id""")
    con.execute("COMMIT")
    yield con
    con.close()


def _plaene(con, p):
    """{Tabelle: Plan} aller Abfragen, die die Liste für diese Filter wirklich absetzt."""
    abfragen, aus = [], {}
    con.set_trace_callback(lambda s: abfragen.append(s) if s.lstrip().upper().startswith(("SELECT", "WITH")) else None)
    try:
        d = rb.liste(con, p)
    finally:
        con.set_trace_callback(None)
    for sql in abfragen:
        art = "summen" if "GROUP BY b.waehrung" in sql else "seite" if "LIMIT" in sql else re.search(r"FROM (\w+)", sql).group(1)
        aus[art] = [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql)]
    return d, aus


@pytest.mark.parametrize("filter_", [{}, {"konto": "konto:1"}, {"konto": "konto:1,konto:2"}, {"q": "laden 5"}, {"konto": "konto:1", "q": "laden 5"},
                                     {"von": "2010-01-01", "bis": "2012-12-31"}, {"folge": "alt"}, {"ab": "2010-01-01.5"}, {"richtung": "ein", "min": "10"}])
def test_gross_jede_abfrage_nutzt_ihren_index(gross, filter_):
    """Die Abfragen, wie sie wirklich laufen: Seite, Summen, Fundstellen, Buchungen; nie eine Tabelle ganz (außer den Bankkonten und, bei
    einer Suche, den kleinen Tabellen, in denen sie je Anfrage einmal nachsieht)."""
    klein = {"bankkonto"} | ({"papier", "papier_kennung", "buchung", "dokument", "kontobuchung"} if "q" in filter_ else set())
    d, plaene = _plaene(gross, filter_)
    assert "beleg_bezug" in plaene or not any(b["buchungen"] for b in d["bewegungen"])
    assert d["bewegungen"] and {"summen", "seite", "kontobewegung_fundstelle", "extrakt", "kontobewegung_buchung", "pruefpunkt"} <= set(plaene)
    for art in ("summen", "seite"):
        assert any("kontobewegung_liste (konto=?" in z for z in plaene[art]), (art, plaene[art])
    for art, plan in plaene.items():
        if art not in klein:                                  # die Sicht selbst liest nur ihr kleines Zwischenergebnis
            assert not [z for z in plan if z.startswith("SCAN") and z != "SCAN kontobewegung_buchung"], (art, plan)
    if not {"q"} & set(filter_):
        assert any("COVERING INDEX" in z for z in plaene["summen"]), plaene["summen"]
    if filter_.get("konto") == "konto:1":
        assert not any("ORDER BY" in z for z in plaene["seite"]), plaene["seite"]
    if "von" in filter_:
        assert all(any("buchungstag>? AND buchungstag<?" in z for z in plaene[a]) for a in ("summen", "seite"))


def test_gross_index_feste_abfragen_kleine_seite(gross):
    zaehler = []

    def zaehle(**p):
        zaehler.clear()
        return rb.liste(gross, p), len(zaehler)
    gross.set_trace_callback(lambda s: zaehler.append(s) if s.lstrip().upper().startswith(("SELECT", "WITH")) else None)
    try:
        (klein, n10), (_, n100) = zaehle(je_seite="10"), zaehle(je_seite="100")
        (_, q10), (voll, q100), (_, viele) = zaehle(je_seite="10", q="laden 5"), zaehle(je_seite="100", q="laden 5"), zaehle(q="laden einkauf nummer 5")
    finally:
        gross.set_trace_callback(None)
    assert all(b["buchungen"][0]["beleg"] == 1000 for b in klein["bewegungen"])      # mit Buchungen gezählt: auch ihre Abrechnung kostet je Seite eine Abfrage
    assert n10 == n100 == 9 and q10 == q100 == viele == n10 + 5 and len(klein["bewegungen"]) == 10 and len(voll["bewegungen"]) == 100
    assert klein["anzahl"] == 100_000 and voll["anzahl"] < 100_000
    # so, wie die App sie schickt (JSONResponse: ohne Leerzeichen): Zeilen ohne Buchung und die Seite, die man beim Öffnen sieht (jede Zeile mit Buchung)
    for filter_, grenze in (({"bis": "2024-12-31"}, 50_000), ({}, 53_000)):
        seite = rb.liste(gross, filter_)
        assert len(seite["bewegungen"]) == rb.JE_SEITE and all(b["fundstelle"]["rechteck"] for b in seite["bewegungen"])
        assert len(json.dumps(seite, ensure_ascii=False, separators=(",", ":")).encode()) < grenze, filter_

"""Arten der Kontobewegungen: was die Bank sicher nennt, was an einer Buchung hängt, was nur vorgeschlagen ist, Bestätigung mit
Rücknahme, Regeln, Angaben von Hand; ein Vorschlag wird nie still zur Einordnung und keine Einordnung stellt eine Frage. Alles erfunden."""
import logging

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.einlesen import annahme, bewegungen, depots, einordnung
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen as kb
from tests.muster.depot import roh

BASIS = "https://depot.muster.test"
A, A_USD, B, GIRO = "9999999 03", "9999999 04", "9999999 08", "9999999 05"


def _auszug(konto, zeilen, waehrung="EUR", monat=3, nummer="3"):
    """zeilen: [(Betrag, Kategorie, Text)], je Zeile ein Tag ab dem 2."""
    us = []
    for i, (betrag, kategorie, text) in enumerate(zeilen):
        u = m.umsatz(f"2026-{monat:02d}-{i + 2:02d}", betrag, kategorie or "x", vorgang="SEPA Lastschrift")
        u.update(kategorie=kategorie, text=text)
        us.append(u)
    e = m.kontoauszug(us, konto=konto, von=f"2026-{monat:02d}-01", bis=f"2026-{monat:02d}-28", nummer=nummer)
    e["auszug"]["waehrung"] = waehrung
    e["schluessel"]["kontoauszug"] += waehrung
    return e


def _hoch(con, tmp, *extrakte):
    r = annahme.einreichen(con, [(f"{i}.pdf", m.datei(e, salz="".join(ch for ch in str(e["auszug"]) if ch.isalnum()))) for i, e in enumerate(extrakte)], tmp / "b", lesen=m.lesen)
    return [z["dokument_id"] for z in r["dateien"]]


@pytest.fixture
def con(tmp_path):
    """Zwei Depots mit Verrechnungskonten (eigen: …03 EUR und …04 USD, zweites: …08 EUR), Girokonto …05 ohne Depot."""
    c = m.leer(tmp_path / "d.sqlite")
    c.execute("INSERT OR IGNORE INTO depot(id, name) VALUES ('eigen', 'Eigen')")
    c.execute("INSERT INTO depot(id, name) VALUES ('zwei', 'Zweites')")
    c.commit()
    for konto, depot in ((A, "eigen"), (A_USD, "eigen"), (B, "zwei")):
        depots.konto_zuordnen(c, konto, depot)
    yield c
    c.close()


def _arten(con, konto=A):
    return [(r[0], r[1]) for r in con.execute("""SELECT b.art, b.art_quelle FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto
                                                 WHERE k.nummer = ? ORDER BY b.buchungstag, b.id""", (konto.replace(" ", ""),))]


SICHER = {"wertpapier": ("kauf", "verkauf", "faellig", "kapitaltransaktion", "storno_sonst"), "ertrag": ("ertrag", "ertrag_storno"),
          "steuer": ("vorabpauschale", "steuerbelastung", "steuererstattung_wertpapier", "steuererstattung_sonst", "quellensteuer_erstattung"),
          "gebuehr": ("depotentgelt", "entgelt_erstattung_depot", "kontoentgelt"), "zins": ("abschluss",),
          "sonstiges": ("depotwechselpraemie", "kulanz")}


@pytest.mark.parametrize("konto", [A, GIRO])
def test_jede_sichere_bankkategorie(con, tmp_path, konto):
    """Die feste Zuordnung aus der Bankkategorie, auch auf einem Konto ohne Depot, solange keine Buchung an der Zeile hängt (dann gilt sie)."""
    paare = [(k, art) for art, ks in SICHER.items() for k in ks]
    _hoch(con, tmp_path, _auszug(konto, [("1.00", "zahlungsverkehr", "x")]))
    for k, art in paare:
        con.execute("UPDATE kontobewegung SET bankkategorie = ?", (k,))
        db.schreibe(con, einordnung.alles)
        assert _arten(con, konto) == [(art, "bank")], k


def test_private_zeilen_nach_gegenkonto(con, tmp_path):
    zeilen = [("-10.00", "zahlungsverkehr", "Beispielladen Einkauf"), ("10.00", "zahlungsverkehr", "Beispielfirma Lohn"),
              ("-5.00", "zahlungsverkehr", f"Erika IBAN {kb.iban(GIRO)}"), ("5.00", "uebertrag", f"Übertrag von {GIRO}"),
              ("-7.00", "uebertrag", f"Übertrag an {B}"), ("7.00", "scheck", f"Scheck {A_USD}"), ("-1.00", "sorten", "SORTEN/EDELMETALLE"),
              ("-2.00", "auszahlung", "1234567 / Auszahlung vom 1.3."), ("3.00", None, "SONDERZAHLUNG")]
    _hoch(con, tmp_path, _auszug(GIRO, [("1.00", "zahlungsverkehr", "Lohn"), ("-5.00", "uebertrag", f"an {A}"), ("-1.00", None, "Rest")]),
          _auszug(A_USD, []), _auszug(B, [("7.00", "uebertrag", f"von {A}")]), _auszug(A, zeilen))
    assert _arten(con) == [("auszahlung", "vorschlag"), ("einzahlung", "vorschlag"), ("auszahlung", "bank"), ("einzahlung", "bank"),
                           ("umbuchung_depot", "bank"), ("umbuchung", "bank"), ("auszahlung", "vorschlag"), ("auszahlung", "vorschlag"),
                           ("sonstiges", "vorschlag")]
    assert _arten(con, B) == [("umbuchung_depot", "bank")]
    assert _arten(con, GIRO) == [("sonstiges", "bank")] * 3                        # ohne Depot: kein Vorschlag


def test_gegenseite_einer_umbuchung_wird_erkannt_und_wieder_vergessen(con, tmp_path):
    """Nur A nennt B. Kommt der Auszug von A später oder verschwindet er wieder, folgt die Zeile auf B."""
    _hoch(con, tmp_path, _auszug(B, [("7.00", "zahlungsverkehr", "Erika Mustermann"), ("8.00", "zahlungsverkehr", "Lohn")]))
    assert _arten(con, B) == [("einzahlung", "vorschlag")] * 2
    [dok] = _hoch(con, tmp_path, _auszug(A, [("-7.00", "zahlungsverkehr", f"Erika IBAN {kb.iban(B)}")]))
    assert _arten(con) == [("umbuchung_depot", "bank")] and _arten(con, B) == [("umbuchung_depot", "bank"), ("einzahlung", "vorschlag")]
    db.schreibe(con, lambda c: bewegungen.entfernen(c, dok))
    assert _arten(con, B) == [("einzahlung", "vorschlag")] * 2


def _bestaetigt(con, konto=A):
    """[(Art, Quelle, früher bestätigt als)]"""
    return [tuple(r) for r in con.execute("""SELECT b.art, b.art_quelle, b.bestaetigt_als FROM kontobewegung b JOIN bankkonto k ON k.id = b.konto
                                             WHERE k.nummer = ? ORDER BY b.buchungstag, b.id""", (konto.replace(" ", ""),))]


def _alle_bestaetigen(con):
    db.schreibe(con, lambda c: einordnung.bestaetigen(c, [r[0] for r in c.execute("SELECT id FROM kontobewegung WHERE art_quelle = 'vorschlag'")]))


def test_fruehe_bestaetigung_weicht_dem_besseren_beleg(con, tmp_path):
    """Bestätigt ist nur, was der Nutzer gesehen hat. Nennt später die andere Seite die Umbuchung oder hängt eine Buchung an der Zeile, wird sie wieder
    ein Vorschlag mit Hinweis; fällt der Beleg weg, gilt die alte Bestätigung wieder. Von Hand gewählt bleibt."""
    [dok] = _hoch(con, tmp_path, _auszug(B, [("7.00", "zahlungsverkehr", "Erika"), ("8.00", "zahlungsverkehr", "Lohn"), ("9.00", "zahlungsverkehr", "Erika"),
                                             ("6.00", "zahlungsverkehr", "Lohn")]))
    hand = con.execute("SELECT id FROM kontobewegung WHERE betrag_kw = 900").fetchone()[0]
    db.schreibe(con, lambda c: einordnung.von_hand(c, hand, "einzahlung", None))
    _alle_bestaetigen(con)
    alle = [("einzahlung", "bestaetigt", None)] * 2 + [("einzahlung", "hand", None), ("einzahlung", "bestaetigt", None)]
    assert _bestaetigt(con, B) == alle
    [a] = _hoch(con, tmp_path, _auszug(A, [("-7.00", "zahlungsverkehr", f"an {B}"), ("-1.00", "zahlungsverkehr", "Laden"), ("-9.00", "zahlungsverkehr", f"an {B}")]))
    assert _bestaetigt(con, B) == [("umbuchung_depot", "vorschlag", "einzahlung"), *alle[1:]]
    db.schreibe(con, einordnung.alles)                                              # bleibt so, auch nach voller Einordnung
    assert _bestaetigt(con, B) == [("umbuchung_depot", "vorschlag", "einzahlung"), *alle[1:]]
    db.schreibe(con, lambda c: bewegungen.entfernen(c, a))
    assert _bestaetigt(con, B) == alle
    bid = roh(con, "gebuehr", "2026-03-03", netto_ct=800, brutto_ct=800, unterart="depotentgelt", quelle="hand")
    db.schreibe(con, lambda c: c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) VALUES (?, ?, 2, 'bestaetigung')", (bid, dok)))
    assert _bestaetigt(con, B) == [alle[0], ("gebuehr", "vorschlag", "einzahlung"), *alle[2:]]
    _alle_bestaetigen(con)
    assert _bestaetigt(con, B) == [alle[0], ("gebuehr", "bestaetigt", None), *alle[2:]]


def test_neue_regel_laesst_bestaetigungen_stehen(con, tmp_path):
    _hoch(con, tmp_path, _auszug(B, [("7.00", "zahlungsverkehr", "Lohn")]))
    _alle_bestaetigen(con)
    db.schreibe(con, lambda c: einordnung.regel_anlegen(c, {"muster": "lohn", "konto": None, "richtung": None, "art": "ertrag"}))
    assert _bestaetigt(con, B) == [("einzahlung", "bestaetigt", None)]


def test_devisen_nur_innerhalb_des_depots_eine_umbuchung(con, tmp_path):
    _hoch(con, tmp_path, _auszug(A, [("-90.00", "devisen", "Kauf USD 100,00 zu Lasten"), ("-80.00", "devisen", "Kauf CHF 80,00 zu Lasten")]))
    assert _arten(con) == [("auszahlung", "vorschlag")] * 2                        # das Dollarkonto ist noch nicht bekannt
    _hoch(con, tmp_path, _auszug(A_USD, [("100.00", "devisen", "Kauf USD 100,00 zu Gunsten")], waehrung="USD"))
    assert _arten(con) == [("umbuchung", "bank"), ("auszahlung", "vorschlag")]     # …04 kam dazu; Franken bleiben offen
    assert _arten(con, A_USD) == [("umbuchung", "bank")]


def test_zuordnung_des_kontos_aendert_die_einordnung(con, tmp_path):
    _hoch(con, tmp_path, _auszug(GIRO, [("1.00", "zahlungsverkehr", "Lohn")]), _auszug(A, [("5.00", "uebertrag", f"von {GIRO}")]))
    assert _arten(con, GIRO) == [("sonstiges", "bank")] and _arten(con) == [("einzahlung", "bank")]
    depots.konto_zuordnen(con, GIRO, "eigen")
    assert _arten(con, GIRO) == [("einzahlung", "vorschlag")] and _arten(con) == [("umbuchung", "bank")]


def test_muster_arten_wie_erwartet_und_keine_neue_frage(tmp_path):
    con = m.leer(tmp_path / "d.sqlite")
    erw = kb.einrichten(con, tmp_path / "b")
    for k, (nummer, *_) in kb.KONTEN.items():
        ist = sorted(tuple(r) for r in con.execute("""SELECT buchungstag, valuta, betrag_kw, saldo_kw, art FROM kontobewegung b
                     JOIN bankkonto x ON x.id = b.konto WHERE x.nummer = ?""", (nummer.replace(" ", ""),)))
        assert ist == sorted(erw["bewegungen"][k]), k
    verbunden = con.execute("""SELECT count(*), sum(art_quelle = 'buchung') FROM kontobewegung b WHERE EXISTS
                               (SELECT 1 FROM kontobewegung_buchung v WHERE v.bewegung_id = b.id)""").fetchone()
    assert verbunden[0] == verbunden[1] > 0
    assert [r[0] for r in con.execute("SELECT text FROM kontobewegung WHERE art_quelle = 'vorschlag'")] == ["Ersteinlage"]
    fragen = con.execute("SELECT count(*) FROM pruefpunkt").fetchone()[0]
    db.schreibe(con, einordnung.alles)
    assert con.execute("SELECT count(*) FROM pruefpunkt").fetchone()[0] == fragen


def test_zeile_mit_buchung_folgt_der_buchung(con, tmp_path):
    """Verbindung entsteht, ändert sich und fällt weg: die Art folgt jedes Mal, ohne dass der Auszug neu gelesen wird."""
    [dok] = _hoch(con, tmp_path, _auszug(A, [("-10.00", "zahlungsverkehr", "Beispielladen")]))
    bid = roh(con, "gebuehr", "2026-03-02", netto_ct=-1000, brutto_ct=-1000, unterart="depotentgelt", quelle="hand")
    db.schreibe(con, lambda c: c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) VALUES (?, ?, 1, 'bestaetigung')", (bid, dok)))
    assert _arten(con) == [("gebuehr", "buchung")]
    db.schreibe(con, lambda c: c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ?", (bid,)))
    assert _arten(con) == [("auszahlung", "vorschlag")]


def test_haken_fasst_nur_betroffene_an_und_bricht_nichts_ab(con, tmp_path, monkeypatch, caplog):
    _hoch(con, tmp_path, _auszug(A, [("-10.00", "zahlungsverkehr", "Geheimladen")]))
    n = []
    echt = einordnung._setzen
    monkeypatch.setattr(einordnung, "_setzen", lambda *a, **k: (n.append(1), echt(*a, **k))[1])
    db.schreibe(con, lambda c: c.execute("UPDATE bankkonto SET name = 'Haupt'"))
    assert not n                                                                    # nichts Einschlägiges geändert: keine Arbeit

    def kaputt(*a, **k):
        raise ValueError("Geheimladen")
    monkeypatch.setattr(einordnung, "_setzen", kaputt)
    caplog.set_level(logging.DEBUG)
    depots.konto_zuordnen(con, GIRO, "zwei")                                         # der Schreibvorgang selbst gelingt
    assert depots.konto_zu(con, GIRO) == "zwei"
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "ValueError" in text and "Geheimladen" not in text
    monkeypatch.setattr(einordnung, "_setzen", echt)
    depots.konto_zuordnen(con, A, None)
    assert _arten(con) == [("sonstiges", "bank")]                                   # beim nächsten Mal nachgeholt


# --- Über die Schnittstelle ---

@pytest.fixture
def web(tmp_path):
    env = ms.umgebung(tmp_path, muster=False, basis_url=BASIS)
    c = db.oeffnen(ms.datenbank(env))
    c.execute("INSERT OR IGNORE INTO depot(id, name) VALUES ('eigen', 'Eigen')")
    c.commit()
    depots.konto_zuordnen(c, A, "eigen")
    _hoch(c, tmp_path, _auszug(GIRO, [("100.00", "zahlungsverkehr", "Lohn Geheim")]), _auszug(A, [
        ("-10.00", "zahlungsverkehr", "Müller Geheimladen Einkauf"), ("20.00", "zahlungsverkehr", "Geheimladen Rückzahlung"),
        ("-30.00", "zahlungsverkehr", "Fitness Ulmenfried"), ("-1.00", "abschluss", "Saldo der Abschlussposten Geheimladen"),
        ("40.00", "uebertrag", f"von {GIRO} Geheimladen")]))
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as client:
        yield client, c, tmp_path
    c.close()


def _konto(client, endung="…03"):
    return next(b for b in client.get("/api/bankkonten").json()["bankkonten"] if b["nummer"] == endung)


def _zeilen(client, **f):
    return client.get("/api/bewegungen", params={"folge": "alt", **f}).json()["bewegungen"]


def test_vorschlaege_bestaetigen_und_zuruecknehmen(web):
    client, con, _ = web
    k = _konto(client)
    v = client.get("/api/bewegungen/vorschlaege", params={"konto": k["id"]}).json()
    assert v["anzahl"] == k["vorschlaege"] == 3 and v["arten"] == {"auszahlung": 2, "einzahlung": 1} and v["bestaetigt"] == 0
    ids = [b["id"] for b in v["bewegungen"]]
    vorher = [(b["id"], b["art"], b["art_quelle"]) for b in _zeilen(client)]
    fragen = con.execute("SELECT count(*) FROM pruefpunkt").fetchone()[0]
    r = client.post("/api/bewegungen/bestaetigen", json={"ids": ids}).json()
    assert sorted(r["bestaetigt"]) == sorted(ids) and r["geaendert"] == []
    noch = client.post("/api/bewegungen/bestaetigen", json={"ids": ids}).json()              # zweimal wirkt wie einmal
    assert noch["bestaetigt"] == [] and _konto(client)["vorschlaege"] == 0
    assert {b["art_quelle"] for b in _zeilen(client) if b["id"] in ids} == {"bestaetigt"}
    assert client.get("/api/bewegungen/vorschlaege", params={"konto": k["id"]}).json()["bestaetigt"] == 3
    z = client.post("/api/bewegungen/bestaetigen", json={"ids": r["bestaetigt"], "zuruecknehmen": True}).json()
    assert sorted(z["zurueckgenommen"]) == sorted(ids)
    assert [(b["id"], b["art"], b["art_quelle"]) for b in _zeilen(client)] == vorher
    assert con.execute("SELECT count(*) FROM pruefpunkt").fetchone()[0] == fragen


def test_sammelfenster_ist_ein_vorgang(web, monkeypatch):
    """Bestätigte und geänderte Arten gelten zusammen oder gar nicht; auch die Rücknahme ist ein Vorgang."""
    client, c, tmp = web
    ids = [b["id"] for b in _zeilen(client, zustand="vorschlag")]
    assert len(ids) >= 3
    a, b, *rest = ids
    def stand():
        return [tuple(r) for r in c.execute("SELECT id, art, art_quelle FROM kontobewegung ORDER BY id")]
    vorher, n = stand(), c.execute("SELECT count(*) FROM kontobewegung_verlauf").fetchone()[0]
    daten = {"ids": [a, *rest], "neu": {str(b): "zins"}}
    echt = einordnung._verlauf

    def bricht(con, zeilen, grund=None):                                                # Fehler, nachdem die ersten schon geschrieben sind
        if any(z[0] == b for z in zeilen):
            raise RuntimeError("mittendrin")
        echt(con, zeilen, grund)
    monkeypatch.setattr(einordnung, "_verlauf", bricht)
    assert client.post("/api/bewegungen/bestaetigen", json=daten).status_code == 500
    assert stand() == vorher and c.execute("SELECT count(*) FROM kontobewegung_verlauf").fetchone()[0] == n
    monkeypatch.setattr(einordnung, "_verlauf", echt)
    d = db.datenstand(c)
    r = client.post("/api/bewegungen/bestaetigen", json=daten).json()
    assert r["datenstand"] == d + 1 and sorted(r["bestaetigt"]) == sorted([a, *rest]) and r["von_hand"] == [b] and r["geaendert"] == []
    assert (b, "zins", "hand") in stand()
    noch = client.post("/api/bewegungen/bestaetigen", json=daten).json()                # Antwort ging verloren, noch einmal: nichts doppelt
    assert (noch["bestaetigt"], noch["von_hand"], noch["geaendert"]) == ([], [b], [])
    z = client.post("/api/bewegungen/bestaetigen", json={"ids": r["bestaetigt"], "von_hand": r["von_hand"], "zuruecknehmen": True}).json()
    assert z["datenstand"] == noch["datenstand"] + 1 and sorted(z["zurueckgenommen"]) == sorted(ids) and stand() == vorher


def test_sammelfenster_geaendertes_bleibt_offen_genannt(web):
    client, c, tmp = web
    a, b, *_ = [x["id"] for x in _zeilen(client, zustand="vorschlag")]
    assert client.put(f"/api/bewegungen/{b}", json={"art": "gebuehr"}).status_code == 200                # inzwischen an anderer Stelle geändert
    r = client.post("/api/bewegungen/bestaetigen", json={"ids": [a], "neu": {str(b): "zins"}}).json()
    assert (r["bestaetigt"], r["von_hand"], r["geaendert"]) == ([a], [], [b])
    assert c.execute("SELECT art FROM kontobewegung WHERE id = ?", (b,)).fetchone()[0] == "gebuehr"
    for falsch in ({"ids": [], "neu": {"1": "quatsch"}}, {"ids": [], "neu": {"x": "zins"}}, {"ids": [], "neu": [1]}, {"ids": [], "von_hand": ["x"], "zuruecknehmen": True},
                   {"ids": [a], "neu": {str(a): "zins"}}, {"ids": list(range(1, 500)), "neu": {str(i): "zins" for i in range(600, 610)}}):
        assert client.post("/api/bewegungen/bestaetigen", json=falsch).status_code in (400, 422), falsch


def test_bestaetigen_nur_was_gezeigt_wurde(web):
    """Hat sich die vorgeschlagene Art seit dem Anzeigen geändert, wird diese Zeile nicht bestätigt, sondern genannt; sichere,
    gebuchte und unbekannte Zeilen lassen sich nicht bestätigen."""
    client, con, _ = web
    v = client.get("/api/bewegungen/vorschlaege", params={"konto": _konto(client)["id"]}).json()["bewegungen"]
    arten = {str(b["id"]): b["art"] for b in v}
    arten[str(v[0]["id"])] = "umbuchung"
    alle = [b["id"] for b in _zeilen(client)] + [99999]
    r = client.post("/api/bewegungen/bestaetigen", json={"ids": alle, "arten": arten}).json()
    assert r["geaendert"] == [v[0]["id"]] and sorted(r["bestaetigt"]) == sorted(b["id"] for b in v[1:])
    assert client.post("/api/bewegungen/bestaetigen", json={"ids": list(range(1, 502))}).status_code == 422
    for falsch in ({}, {"ids": "1"}, {"ids": [True]}, {"ids": [1], "mehr": 1}, {"ids": [1], "arten": {"1": 5}}):
        assert client.post("/api/bewegungen/bestaetigen", json=falsch).status_code in (400, 422), falsch


def test_art_von_hand_notiz_verlauf_und_zurueck(web):
    client, con, _ = web
    b = _zeilen(client, konto=_konto(client)["id"])[0]
    r = client.put(f"/api/bewegungen/{b['id']}", json={"art": "umbuchung", "notiz": "eigenes Konto", "grund": "Sparkonto anderswo"})
    assert r.status_code == 200, r.text
    n = r.json()["bewegung"]
    assert (n["art"], n["art_quelle"], n["notiz"]) == ("umbuchung", "hand", "eigenes Konto")
    client.post("/api/kontoregeln", json={"muster": "geheimladen", "art": "gebuehr"})
    assert _zeilen(client, konto=_konto(client)["id"])[0]["art"] == "umbuchung"               # Hand schlägt Regel
    v = client.get(f"/api/bewegungen/{b['id']}/verlauf").json()["verlauf"]
    assert [(x["art_alt"], x["art_neu"], x["quelle_neu"], x["grund"]) for x in v] == [("auszahlung", "umbuchung", "hand", "Sparkonto anderswo")]
    n = client.put(f"/api/bewegungen/{b['id']}", json={"art": None, "notiz": None}).json()["bewegung"]   # wieder automatisch
    assert (n["art"], n["art_quelle"], n["notiz"]) == ("gebuehr", "regel", None)
    for falsch, status in (({"art": "haushalt"}, 422), ({"notiz": 5}, 422), ({}, 400), ({"betrag": 1}, 400), ({"notiz": "x" * 1001}, 422)):
        assert client.put(f"/api/bewegungen/{b['id']}", json=falsch).status_code in (status, 422), falsch
    assert client.put("/api/bewegungen/99999", json={"art": "zins"}).status_code == 404


def test_art_einer_gebuchten_zeile_ist_gesperrt(web):
    client, con, _ = web
    b = _zeilen(client, konto=_konto(client)["id"])[0]
    bid = roh(con, "gebuehr", "2026-03-02", netto_ct=-1000, brutto_ct=-1000, unterart="depotentgelt", quelle="hand")
    db.schreibe(con, lambda c: c.execute("INSERT INTO beleg_bezug(buchung_id, dokument_id, position, rolle) VALUES (?, ?, 1, 'bestaetigung')",
                                         (bid, b["fundstelle"]["dokument_id"])))
    r = client.put(f"/api/bewegungen/{b['id']}", json={"art": "zins"})
    assert r.status_code == 409 and r.json()["fehler"]["grund"] == "art_aus_buchung"
    assert "Geheim" not in r.text
    n = client.put(f"/api/bewegungen/{b['id']}", json={"notiz": "geht"}).json()["bewegung"]      # die Notiz bleibt frei
    assert (n["notiz"], n["art"], n["art_quelle"]) == ("geht", "gebuehr", "buchung")


def test_regel_vorschau_wirkung_kuenftige_zeilen_und_loeschen(web):
    client, con, tmp = web
    k = _konto(client)
    regel = {"muster": "MÜLLER  geheimladen", "art": "gebuehr"}
    vor = client.post("/api/kontoregeln", params={"vorschau": 1}, json=regel).json()
    assert vor["treffer"] == 1 and client.get("/api/kontoregeln").json()["regeln"] == []        # die Vorschau legt nichts an
    breit = {"muster": "geheimladen", "art": "sonstiges", "richtung": "ein", "konto": k["id"]}
    assert client.post("/api/kontoregeln", params={"vorschau": 1}, json=breit).json()["treffer"] == 1    # nur der Eingang; die sicheren nicht
    r = client.post("/api/kontoregeln", json=regel).json()
    assert r["treffer"] == 1
    assert [(b["art"], b["art_quelle"]) for b in _zeilen(client, konto=k["id"])] == [
        ("gebuehr", "regel"), ("einzahlung", "vorschlag"), ("auszahlung", "vorschlag"), ("zins", "bank"), ("einzahlung", "bank")]
    _hoch(con, tmp, _auszug(A, [("-11.00", "zahlungsverkehr", "Müller Geheimladen April")], monat=4, nummer="4"))
    assert _zeilen(client, konto=k["id"])[-1]["art_quelle"] == "regel"                         # gilt auch für künftige Zeilen
    [g] = client.get("/api/kontoregeln").json()["regeln"]
    assert (g["muster"], g["art"], g["konto"], g["richtung"], g["treffer"]) == ("MÜLLER  geheimladen", "gebuehr", None, None, 2)
    assert client.post("/api/kontoregeln", json=regel).status_code == 409                       # dieselbe Regel nur einmal
    assert client.delete(f"/api/kontoregeln/{g['id']}").status_code == 200
    assert {b["art_quelle"] for b in _zeilen(client, konto=k["id"])} == {"vorschlag", "bank"}
    assert client.delete(f"/api/kontoregeln/{g['id']}").status_code == 404


def test_regel_genauere_zuerst_und_falsche_eingaben(web):
    client, con, _ = web
    k = _konto(client)
    client.post("/api/kontoregeln", json={"muster": "geheimladen", "art": "zins", "konto": k["id"]})
    client.post("/api/kontoregeln", json={"muster": "geheimladen", "art": "steuer"})
    assert [b["art"] for b in _zeilen(client, konto=k["id"])][:2] == ["zins", "zins"]             # die des Kontos vor der allgemeinen
    client.post("/api/kontoregeln", json={"muster": "einkauf", "art": "gebuehr", "konto": k["id"]})
    assert [b["art"] for b in _zeilen(client, konto=k["id"])][:2] == ["gebuehr", "zins"]          # unter gleichen die neuere
    for falsch in ({"muster": " ", "art": "zins"}, {"muster": "a", "art": "zins"}, {"muster": "abc", "art": "x"}, {"muster": "abc"},
                   {"muster": "abc", "art": "zins", "richtung": "hin"}, {"muster": "a" * 101, "art": "zins"}, {"muster": 7, "art": "zins"}):
        assert client.post("/api/kontoregeln", json=falsch).status_code in (400, 422), falsch
    assert client.post("/api/kontoregeln", json={"muster": "abc", "art": "zins", "konto": "konto:999"}).status_code == 404


def test_ausblenden_loescht_angaben_regeln_und_verlauf(web):
    client, con, _ = web
    k = _konto(client)
    client.put(f"/api/bewegungen/{_zeilen(client, konto=k['id'])[0]['id']}", json={"art": "zins"})
    client.post("/api/kontoregeln", json={"muster": "fitness", "art": "zins", "konto": k["id"]})
    assert client.put(f"/api/bankkonten/{k['id']}", json={"umfang": "aus"}).status_code == 200
    assert con.execute("SELECT count(*) FROM kontobewegung_verlauf").fetchone()[0] == 0
    assert client.get("/api/kontoregeln").json()["regeln"] == []
    assert client.get("/api/bewegungen/vorschlaege", params={"konto": k["id"]}).json()["anzahl"] == 0


def test_ereignisse_nur_zahlen_endung_zeitraum(tmp_path):
    con = m.leer(tmp_path / "d.sqlite")
    erw = kb.einrichten(con, tmp_path / "b")
    e = einordnung.ereignisse(con)
    warten = [x for x in e if x["art"] == "zahlungen_warten"]
    assert warten == [{"art": "zahlungen_warten", "konto": "…03", "waehrung": "EUR", "anzahl": 1, "von": "2025-01-02", "bis": "2025-01-02"}]
    assert {x["luecke"] for x in e if x["art"] == "auszug_fehlt"} == {"saldo", "unsicher"}
    text = str(e)
    for wert in (*erw["gegenparteien"], *erw["texte"], *erw["iban"].values(), "Ersteinlage", "Erika", "9999999", "5000", "500000", "300"):
        assert wert not in text, wert
    db.schreibe(con, lambda c: bewegungen.ausblenden(c, c.execute("SELECT id FROM bankkonto WHERE nummer = '999999903'").fetchone()[0]))
    assert "…03" not in str(einordnung.ereignisse(con))


def test_bestaetigung_ueberlebt_neues_lesen_und_neue_buchung(con, tmp_path):
    """Hand und Bestätigung bleiben, wenn der Auszug neu erfasst wird oder ein Bankkonto dazukommt."""
    [dok] = _hoch(con, tmp_path, _auszug(A, [("5.00", "uebertrag", f"von {GIRO}"), ("6.00", "uebertrag", f"von {GIRO}")]))
    ids = [r[0] for r in con.execute("SELECT id FROM kontobewegung ORDER BY id")]
    db.schreibe(con, lambda c: (einordnung.bestaetigen(c, ids[:1]), einordnung.von_hand(c, ids[1], "zins", None)))
    _hoch(con, tmp_path, _auszug(GIRO, []))
    db.schreibe(con, lambda c: bewegungen.erfassen(c, dok))
    assert _arten(con) == [("einzahlung", "bestaetigt"), ("zins", "hand")]

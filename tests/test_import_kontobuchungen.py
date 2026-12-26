"""Einzahlungen und Auszahlungen in Importdateien: Lotwise-CSV, Portfolio Performance und Wealthfolio. Bankkonto, Doppelte, Übernahme,
Rücknahme und Hin- und Rückweg über den Export. Alle Werte erfunden."""
import csv
import io
import time

import pytest

from lotwise import db
from lotwise.ausgabe import vorlage_lotwise
from lotwise.einlesen import kontobuchungen as kb, stapel
from lotwise.kern.buchen import Regelverstoss
from tests import test_einlesen_muster as em
from tests.test_import_stapel import ergebnisse, nimm, vorschau

KOPF = "Datum;Art;Konto;Betrag;Währung;Notiz\n"
EIN = KOPF + "2025-03-10;Einzahlung;Tagesgeld;500,00;EUR;Startgeld\n2025-04-01;Auszahlung;Tagesgeld;120,50;;\n"


@pytest.fixture
def con(tmp_path):
    c = em.leer(tmp_path / "depot.sqlite")
    yield c
    c.close()


def buchungen(con, aktiv=1):
    return [tuple(r) for r in con.execute("""SELECT k.art, k.datum, k.betrag_kw, b.name, b.waehrung, k.notiz, k.quelle FROM kontobuchung k
                                             JOIN bankkonto b ON b.id = k.konto WHERE k.aktiv = ? ORDER BY k.id""", (aktiv,))]


def test_lotwise_csv_legt_bankkonto_und_buchungen_an(con):
    v = vorschau(con, EIN)
    assert ergebnisse(v) == ["neu", "neu"] and v["summen"]["neu"] == 2
    b = v["zeilen"][0]["buchung"]
    assert (b["art"], b["datum"], b["betrag"], b["waehrung"], b["bankkonto"]) == ("einzahlung", "2025-03-10", 500.0, "EUR", "Tagesgeld")
    assert "Bankkonto „Tagesgeld“ wird angelegt" in v["zeilen"][0]["hinweise"] and v["zeilen"][1]["hinweise"] == []
    assert con.execute("SELECT count(*) FROM bankkonto").fetchone()[0] == 0                # die Vorschau speichert nichts
    r = nimm(con, EIN)
    assert buchungen(con) == [("einzahlung", "2025-03-10", 50000, "Tagesgeld", "EUR", "Startgeld", "datei"),
                              ("auszahlung", "2025-04-01", 12050, "Tagesgeld", "EUR", None, "datei")]
    assert r["stapel"]["buchungen"] == 2 and r["stapel"]["aktiv"] == 2 and len(r["kontobuchungen"]) == 2 and r["buchungen"] == []


def test_nur_die_auswahl_entsteht(con):
    text = EIN + "2025-04-02;Einzahlung;Sparkonto;1;;\n"
    nimm(con, text, auswahl=[2])
    assert [b[1] for b in buchungen(con)] == ["2025-03-10"] and con.execute("SELECT count(*) FROM bankkonto").fetchone()[0] == 1
    v = vorschau(con, text)
    assert ergebnisse(v) == ["schon_gebucht", "neu", "neu"]
    nimm(con, text, auswahl=[3])
    assert len(buchungen(con)) == 2 and con.execute("SELECT count(DISTINCT stapel_id) FROM kontobuchung").fetchone()[0] == 1


def test_schon_vorhandenes_und_gleiche_zeilen(con):
    k = kb.anlegen(con, {"art": "einzahlung", "datum": "2025-03-10", "betrag": 500, "konto_neu": {"name": "tagesgeld", "waehrung": "EUR"}})
    v = vorschau(con, KOPF + "2025-03-10;Einzahlung;Tagesgeld;500;;\n2025-03-10;Einzahlung;Tagesgeld;500;;\n2025-03-20;Einzahlung;Tagesgeld;7;;\n2025-03-20;Einzahlung;Tagesgeld;7;;\n")
    assert ergebnisse(v) == ["schon_gebucht", "doppelt_verdacht", "neu", "doppelt_verdacht"]
    assert v["zeilen"][0]["treffer"][0]["kontobuchung"] == k and v["zeilen"][3]["treffer"][-1]["zeile"] == 4
    kb.ausser_kraft(con, k, None)
    assert ergebnisse(vorschau(con, KOPF + "2025-03-10;Einzahlung;Tagesgeld;500;;\n")) == ["doppelt_verdacht"]       # von dir zurückgenommen: nicht still wieder


def test_zeile_steht_schon_auf_dem_kontoauszug(con, tmp_path):
    from lotwise.einlesen import annahme, depots
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    e = em.kontoauszug([em.umsatz("2025-03-10", "500.00", "zahlungsverkehr", vorgang="SEPA Gutschrift")], von="2025-03-01", bis="2025-03-31")
    annahme.einreichen(con, [("a.pdf", em.datei(e, salz="1"))], tmp_path / "belege", lesen=em.lesen)
    assert con.execute("SELECT count(*) FROM kontobewegung").fetchone()[0] == 1
    v = vorschau(con, KOPF + "2025-03-10;Einzahlung;…03;500;;\n2025-03-12;Einzahlung;…03;500;;\n2025-03-20;Einzahlung;…03;9;;\n2025-05-20;Einzahlung;…03;9;;\n")
    assert ergebnisse(v) == ["schon_gebucht", "doppelt_verdacht", "doppelt_verdacht", "neu"]
    assert "nennt" in v["zeilen"][2]["treffer"][0]["grund"] or "nicht darauf" in v["zeilen"][2]["treffer"][0]["grund"]


@pytest.mark.parametrize("zeile, spalte", [("2025-03-10;Einzahlung;T;0;;", "Betrag"), ("2025-03-10;Einzahlung;T;-5;;", "Betrag"), ("2025-03-10;Einzahlung;T;;;", "Betrag"),
                                           ("2025-03-10;Einzahlung;T;5;Euro;", "Währung"), (";Einzahlung;T;5;;", "Datum"), ("2125-03-10;Einzahlung;T;5;;", None)])
def test_nicht_lesbar_mit_spalte(con, zeile, spalte):
    z = vorschau(con, KOPF + zeile + "\n")["zeilen"][0]
    assert z["ergebnis"] == "nicht_lesbar" and (spalte is None or z["spalte"] == spalte), z


def test_auszahlung_auch_mit_minus_und_englisch(con):
    nimm(con, "date,type,cash_account,amount,currency\n2025-03-10,withdrawal,Cash,-1200.50,USD\n2025-03-11,deposit,Cash,3,USD\n")
    assert [b[:5] for b in buchungen(con)] == [("auszahlung", "2025-03-10", 120050, "Cash", "USD"), ("einzahlung", "2025-03-11", 300, "Cash", "USD")]


def test_ohne_konto_das_einzige_sonst_ein_neues_sonst_nicht_lesbar(con):
    ohne = "Datum;Art;Betrag\n2025-0{}-10;Einzahlung;500\n"
    nimm(con, ohne.format(3))
    assert [b[3] for b in buchungen(con)] == ["Bankkonto"]
    nimm(con, ohne.format(4))
    assert con.execute("SELECT count(*) FROM bankkonto").fetchone()[0] == 1
    nimm(con, EIN)
    z = vorschau(con, ohne.format(5))["zeilen"][0]
    assert z["ergebnis"] == "nicht_lesbar" and "Mehrere Bankkonten" in z["grund"]


def test_mehrere_depots_verlangen_das_depot_nur_beim_neuen_konto(con):
    db.schreibe(con, lambda c: c.execute("INSERT INTO depot(id, name) VALUES ('zwei', 'Zweites')"))
    assert ergebnisse(vorschau(con, EIN)) == ["nicht_lesbar"] * 2
    mit = "Datum;Art;Konto;Betrag;Depot\n2025-03-10;Einzahlung;Tagesgeld;500;Zweites\n"
    nimm(con, mit)
    assert "zwei" in db.einstellung(con, "verrechnungskonten", {}).values()
    assert ergebnisse(vorschau(con, EIN)) == ["schon_gebucht", "neu"]


def test_ruecknahme_setzt_ausser_kraft_und_dieselbe_datei_geht_wieder(con):
    sid = nimm(con, EIN)["stapel"]["id"]
    assert con.execute("SELECT count(*) FROM kontobewegung").fetchone()[0] == 2
    s = stapel.zuruecknehmen(con, sid, "falsche Datei")["stapel"]
    assert s["zurueckgenommen"] and s["aktiv"] == 0 and con.execute("SELECT count(*) FROM kontobewegung").fetchone()[0] == 0
    assert len(buchungen(con, 0)) == 2 and kb.als_api(con, 1)["verlauf"][-1]["grund"] == "falsche Datei"
    assert ergebnisse(vorschau(con, EIN)) == ["neu", "neu"]
    nimm(con, EIN)
    assert len(buchungen(con)) == 2


def test_gemischte_datei_nennt_die_richtige_zeile(con):
    text = "Datum;Art;ISIN;Stück;Betrag;Konto\n2025-03-01;Einzahlung;;;300;Tagesgeld\n2025-03-02;kauf;ZZ00NORD0002;1;250;\n"
    v = vorschau(con, text)
    assert ergebnisse(v) == ["neu", "neu"] and v["ueberverkauf"] is None
    r = nimm(con, text)
    assert len(r["buchungen"]) == 1 and len(r["kontobuchungen"]) == 1 and r["stapel"]["buchungen"] == 2


def test_vorlage_nennt_beide_arten_und_export_geht_hin_und_zurueck(con, tmp_path):
    for sprache, konto in (("de", "Konto"), ("en", "cash_account")):
        text = vorlage_lotwise.vorlage(sprache).decode("utf-8-sig")
        kopf = next(z for z in text.splitlines() if not z.startswith(("#", '"#')))
        assert konto in kopf.replace('"', "").split(vorlage_lotwise.TRENNER[sprache])
        v = stapel.vorschau(con, stapel.lesen(vorlage_lotwise.vorlage(sprache)))
        assert set(ergebnisse(v)) == {"uebersprungen"} and ("Einzahlung" if sprache == "de" else "deposit") in text.replace("einzahlung", "Einzahlung")
    nimm(con, EIN + "2025-05-01;Einzahlung;Dollar;10;USD;\n")
    kb.ausser_kraft(con, 2, None)
    zweite = em.leer(tmp_path / "zwei.sqlite")
    for sprache in ("de", "en"):
        roh = vorlage_lotwise.export(con, sprache).inhalt
        text = roh.decode("utf-8-sig")
        zeilen = [z for z in csv.DictReader(io.StringIO(text), delimiter=vorlage_lotwise.TRENNER[sprache]) if z["Konto" if sprache == "de" else "cash_account"]]
        assert len(zeilen) == 2, "außer Kraft gesetzte Buchungen fehlen"
        assert set(ergebnisse(stapel.vorschau(con, stapel.lesen(roh)))) == {"schon_gebucht"}
    d = stapel.lesen(roh)
    v = stapel.vorschau(zweite, d)
    stapel.uebernehmen(zweite, d, auswahl=None, datenstand=v["datenstand"], papiere=None)
    assert buchungen(zweite) == buchungen(con)
    zweite.close()


PP = "Datum;Typ;Wert;Buchungswährung;Bruttobetrag;Währung Bruttobetrag;Wechselkurs;Gebühren;Steuern;Stück;ISIN;WKN;Ticker-Symbol;Wertpapiername;Notiz\n"


def test_portfolio_performance(con):
    text = PP + "2024-03-12T00:00;Einlage;1.000,00;EUR;;;;0,00;0,00;;;;;;Sparen\n2024-04-12T00:00;Entnahme;-250,00;EUR;;;;0,00;0,00;;;;;;\n" \
                "2024-05-12T00:00;Einlage;80,00;USD;;;;0,00;0,00;;;;;;\n2024-06-12T00:00;Zinsbelastung;-1,00;EUR;;;;0,00;0,00;;;;;;\n"
    v = vorschau(con, text)
    assert v["format"] == "pp-konto" and ergebnisse(v) == ["neu", "neu", "neu", "uebersprungen"]
    nimm(con, text)
    assert [b[:6] for b in buchungen(con)] == [("einzahlung", "2024-03-12", 100000, "Bankkonto", "EUR", "Sparen"), ("auszahlung", "2024-04-12", 25000, "Bankkonto", "EUR", None),
                                               ("einzahlung", "2024-05-12", 8000, "Bankkonto", "USD", None)]
    falsch = vorschau(con, PP + "2024-03-13T00:00;Einlage;-1,00;EUR;;;;0,00;0,00;;;;;;\n")["zeilen"][0]
    assert falsch["ergebnis"] == "nicht_lesbar" and falsch["spalte"] == "Wert"


WF = "id,accountId,symbol,activityType,subtype,status,date,quantity,unitPrice,currency,fee,tax,amount,comment,fxRate,accountName,assetSymbol,assetName\n"


def test_wealthfolio(con):
    text = WF + "a1,k1,,DEPOSIT,,POSTED,2024-06-01T00:00:00Z,,,EUR,,,1000,Start,,Mein Konto,,\na2,k1,,WITHDRAWAL,,POSTED,2024-06-03T00:00:00Z,,,EUR,,,40.5,,,Mein Konto,,\n" \
                "a3,k1,,DEPOSIT,,VOID,2024-06-04T00:00:00Z,,,EUR,,,9,,,Mein Konto,,\na4,k1,,TRANSFER_IN,,POSTED,2024-06-05T00:00:00Z,,,EUR,,,9,,,Mein Konto,,\n"
    v = vorschau(con, text)
    assert ergebnisse(v) == ["neu", "neu", "uebersprungen", "uebersprungen"]
    d = stapel.lesen(text.encode())
    stapel.uebernehmen(con, d, auswahl=None, datenstand=v["datenstand"], papiere=None)
    assert [b[:6] for b in buchungen(con)] == [("einzahlung", "2024-06-01", 100000, "Mein Konto", "EUR", "Start"), ("auszahlung", "2024-06-03", 4050, "Mein Konto", "EUR", None)]


# --- Grenzen: neue Bankkonten und Depots je Datei, Bankkonten ohne Nummer je Konto ---

def viele(n, ab=0):
    return KOPF + "".join(f"2025-03-{1 + i % 28:02d};Einzahlung;Konto {ab + i};{5 + i};EUR;\n" for i in range(n))


def test_datei_mit_zu_vielen_neuen_bankkonten_wird_ganz_abgelehnt(con):
    assert set(ergebnisse(vorschau(con, viele(kb.NEUE_JE_DATEI)))) == {"neu"}
    with pytest.raises(Regelverstoss) as e:
        vorschau(con, viele(kb.NEUE_JE_DATEI + 1))
    assert str(kb.NEUE_JE_DATEI) in e.value.text and "Bankkonten" in e.value.text and "Zeile" in e.value.text
    d = stapel.lesen(viele(kb.NEUE_JE_DATEI + 1).encode())
    with pytest.raises(Regelverstoss):                                        # auch ohne Vorschau
        stapel.uebernehmen(con, d, auswahl=None, datenstand=db.datenstand(con), papiere=None)
    assert con.execute("SELECT count(*) FROM bankkonto").fetchone()[0] == 0
    vorschau(con, viele(3))                                                   # die Verbindung ist danach frei


def test_mehrere_dateien_kommen_nicht_ueber_die_grenze_je_konto(con, monkeypatch):
    monkeypatch.setattr(kb, "OHNE_NUMMER_MAX", 5)
    nimm(con, viele(3))
    with pytest.raises(Regelverstoss) as e:
        vorschau(con, viele(3, ab=3))
    assert "5" in e.value.text
    nimm(con, viele(2, ab=3))
    assert ergebnisse(vorschau(con, viele(5).replace("2025-03", "2025-06"))) == ["neu"] * 5       # vorhandene gehen weiter


def test_datei_mit_zu_vielen_neuen_depots_wird_ganz_abgelehnt(con):
    text = lambda n: "Datum;Art;ISIN;Stück;Betrag;Depot\n" + "".join(f"2025-03-10;kauf;ZZ00NORD0002;1;{100 + i};Depot {i}\n" for i in range(n))
    assert set(ergebnisse(vorschau(con, text(stapel.NEUE_DEPOTS)))) <= {"neu", "doppelt_verdacht"}
    with pytest.raises(Regelverstoss) as e:
        vorschau(con, text(stapel.NEUE_DEPOTS + 1))
    assert str(stapel.NEUE_DEPOTS) in e.value.text and "Depots" in e.value.text


def _abfragen(con, was, tun):
    """Wie oft `tun` etwas mit `was` im Text fragt."""
    n = []
    con.set_trace_callback(lambda sql: n.append(1) if was in sql else None)
    try:
        tun()
    finally:
        con.set_trace_callback(None)
    return len(n)


def test_bankkonten_werden_je_lauf_nur_einmal_gelesen(con):
    zeilen = lambda n: KOPF + "".join(f"2025-{1 + i % 12:02d}-{1 + i % 28:02d};Einzahlung;Konto {i % 4};{5 + i};EUR;\n" for i in range(n))
    nimm(con, zeilen(4))
    je = [_abfragen(con, "bankkonto", lambda n=n: vorschau(con, zeilen(n))) for n in (20, 200)]
    assert je[0] == je[1], je
    vorher = _abfragen(con, "bankkonto", lambda: db.schreibe(con, lambda c: None))
    nimm(con, zeilen(200))
    assert _abfragen(con, "bankkonto", lambda: db.schreibe(con, lambda c: None)) == vorher


def test_saldenkette_wird_je_lauf_nur_einmal_gerechnet(con, monkeypatch):
    nimm(con, EIN)
    rufe, echt = [], kb.saldenkette.kette
    monkeypatch.setattr(kb.saldenkette, "kette", lambda c, k: rufe.append(k) or echt(c, k))
    vorschau(con, KOPF + "".join(f"2025-06-{1 + i:02d};Einzahlung;Tagesgeld;{5 + i};EUR;\n" for i in range(20)))
    assert len(rufe) <= 1


@pytest.mark.messung
def test_20000_zeilen_mit_50_konten_in_sekunden(con):
    text = KOPF + "".join(f"{1990 + i % 35}-{1 + i % 12:02d}-{1 + i % 28:02d};Einzahlung;K{i % 50};{1 + i % 977},{i % 100:02d};EUR;n{i}\n" for i in range(20_000))
    d = stapel.lesen(text.encode())
    start = time.monotonic()
    v = stapel.vorschau(con, d)
    assert len(v["zeilen"]) == 20_000 and time.monotonic() - start < 15
    stapel.uebernehmen(con, d, auswahl=None, datenstand=v["datenstand"], papiere=None)
    start = time.monotonic()
    db.schreibe(con, lambda c: None)
    assert time.monotonic() - start < 10

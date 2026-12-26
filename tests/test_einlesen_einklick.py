"""Ein falscher Ein-Klick ist schlimmer als eine offene Frage: Szenarien, in denen ein fertiger Vorschlag etwas Falsches
gebucht hätte. Je Szenario der Weg über das Einlesen, die Frage mit ihren Vorschlägen und der Sammelweg. Nur erfundene Daten."""
import datetime as dt

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, konto, pruefliste, sammelweg
from tests import test_einlesen_muster as m

NORD, WELT = m.ISIN["nord"], m.ISIN["welt"]


@pytest.fixture
def con(tmp_path):
    x = m.leer(tmp_path / "d.sqlite")
    depots.konto_zuordnen(x, "9999999 03", "eigen")
    x.commit()
    yield x
    x.close()


@pytest.fixture
def ein(con, tmp_path):
    return lambda *e: annahme.einreichen(con, [(f"{i}.pdf", m.datei(x)) for i, x in enumerate(e)], tmp_path / "b", lesen=m.lesen)["dateien"]


def _fragen(con, **w):
    alle = [pruefliste.als_api(con, r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' ORDER BY id").fetchall()]
    return [p for p in alle if all(p.get(k) == v for k, v in w.items())]


def _sammeln(con):
    return sammelweg.buchen(con, [x["id"] for x in sammelweg.liste(con)])["ergebnisse"]


def _gebucht(con, art=None):
    return [tuple(r) for r in con.execute("""SELECT art, stueck_e6 / 1000000, netto_ct FROM buchung WHERE aktiv = 1
                                             AND (? IS NULL OR art = ?) ORDER BY id""", (art, art))]


def _antworten(con, p, v, **mehr):
    werte = v["werte"]
    if mehr:
        werte = {"buchung": {**werte["buchung"], **mehr}}
    return antworten.antworten(con, p["id"], v["antwort"], werte)


def _spaeter(con, monkeypatch, tage=15):
    monkeypatch.setattr(konto, "heute", lambda: dt.date.today() + dt.timedelta(tage))
    db.schreibe(con, lambda c: None)


def _zeile(tag, betrag, kategorie="kapitaltransaktion", waehrung="EUR", nummer=None, **mehr):
    """Kontoauszug des Monats mit einer Zeile."""
    u = {**m.umsatz(tag, betrag, kategorie, **mehr), "waehrung": waehrung}
    k = m.kontoauszug([u], von=tag[:8] + "01", bis=tag[:8] + "28", nummer=nummer or tag[5:7])
    k["auszug"]["waehrung"] = waehrung
    return k


# --- Kontozeile mit abweichendem Betrag, „Beleg fehlt“ ---

def test_abweichender_betrag_schlaegt_die_gefundene_buchung_vor_nie_einen_zweiten_kauf(con, ein):
    ein(m.abrechnung(beleg="1000001"))
    ein(_zeile("2026-03-13", "-1100.00", "kauf", isin=NORD, stueck="40", belegnummer="1000001"))
    (p,) = _fragen(con, unterart="betrag")
    assert _sammeln(con) == []
    (v,) = p["vorschlaege"]
    bid = con.execute("SELECT id FROM buchung").fetchone()[0]
    assert (v["antwort"], v["werte"], v["einklick"], v["fehlt"]) == ("gehoert_zu", {"buchung_id": bid}, False, [])
    assert "1029,90" in v["hinweis"] and "1100,00" in v["hinweis"]
    assert _antworten(con, p, v)["pruefpunkt"]["status"] == "erledigt"
    assert _gebucht(con) == [("kauf", 40, 102990)]


def test_beleg_fehlt_laesst_sich_von_hand_buchen(con, ein, monkeypatch):
    ein(_zeile("2026-03-13", "-1029.90", "kauf", isin=NORD, stueck="40"))
    _spaeter(con, monkeypatch)
    (p,) = _fragen(con, art="beleg_fehlt")
    (v,) = p["vorschlaege"]
    assert v["antwort"] in p["antworten"] and v["einklick"] is True
    assert [x["ok"] for x in _sammeln(con)] == [True]
    assert _gebucht(con) == [("kauf", 40, 102990)] and _fragen(con) == []


def test_beleg_fehlt_bei_abweichendem_betrag_bucht_nicht_doppelt(con, ein, monkeypatch):
    """Erst der Auszug, dann die Abrechnung mit derselben Nummer und anderem Betrag; nach der Frist entsteht „Beleg fehlt“."""
    ein(_zeile("2026-03-13", "-1100.00", "kauf", isin=NORD, stueck="40", belegnummer="1000001"))
    ein(m.abrechnung(beleg="1000001"))
    _spaeter(con, monkeypatch)
    (p,) = _fragen(con)
    assert [(v["antwort"], v["einklick"]) for v in p["vorschlaege"]] == [("gehoert_zu", False)] and _sammeln(con) == []


def test_beleg_fehlt_mit_aehnlicher_handbuchung_ist_kein_einklick(con, ein, monkeypatch):
    from lotwise.kern import buchen
    buchen.anlegen(con, {"art": "kauf", "depot": "eigen", "isin": NORD, "datum": "2026-03-13", "stueck": "40", "netto": "1029.90", "quelle": "hand"})
    ein(_zeile("2026-03-13", "-1200.00", "kauf", isin=NORD, stueck="40"))
    _spaeter(con, monkeypatch)
    (p,) = _fragen(con, art="beleg_fehlt")
    assert [(v["antwort"], v["einklick"]) for v in p["vorschlaege"]] == [("gehoert_zu", False), ("von_hand", False)]
    assert _sammeln(con) == []


def test_aehnliche_buchungen_stehen_mit_ihren_angaben_da_die_passendste_zuerst(con, ein, monkeypatch):
    from lotwise.kern import buchen
    ids = [buchen.anlegen(con, {"art": "kauf", "depot": "eigen", "isin": NORD, "datum": t, "stueck": "40", "netto": n, "quelle": "hand"})
           for t, n in (("2026-03-13", "1100.00"), ("2026-03-12", "1201.00"), ("2026-03-13", "1199.00"))]
    ein(_zeile("2026-03-13", "-1200.00", "kauf", isin=NORD, stueck="40"))
    _spaeter(con, monkeypatch)
    (p,) = _fragen(con, art="beleg_fehlt")
    zu = [v for v in p["vorschlaege"] if v["antwort"] == "gehoert_zu"]
    assert [v["werte"]["buchung_id"] for v in zu] == [ids[2], ids[1], ids[0]]
    erstellt = zu[0]["zu"].pop("erstellt")
    assert erstellt == con.execute("SELECT erstellt FROM buchung WHERE id = ?", (ids[2],)).fetchone()[0] + "Z"
    assert zu[0]["zu"] == {"art": "kauf", "datum": "2026-03-13", "stueck": "40", "netto": "1199.00", "beleg": False, "datei": None, "depot": con.execute("SELECT name FROM depot WHERE id = 'eigen'").fetchone()[0],
                           "buchung_id": ids[2], "weicht_ab": ["netto"]}
    assert len({v["titel"] for v in zu}) == 3


# --- Belastung nach einer gebuchten Kapitalmaßnahme: Steuer darauf oder ein neuer Bezug? ---

def _bezug(tag, stueck, betrag, isin=NORD, **mehr):
    kurs = f"{abs(float(betrag)) / float(stueck):.2f}"
    return _zeile(tag, betrag, isin=isin, stueck=stueck, **mehr,
                  vorschlag={"art": "bezug", "grund": "Belastung mit neuen Stücken", "stueck": stueck, "kurs": kurs, "betrag": betrag})


def _bezug_im_maerz(con, ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_bezug("2026-03-20", "20", "-200.00"))
    (p,) = _fragen(con)
    antworten.antworten(con, p["id"], "wie_vorschlag")


@pytest.mark.parametrize("bank", [None, "170"])
def test_neuer_bezug_nach_einem_gebuchten_ist_nie_mit_einem_klick_steuer(con, ein, bank):
    _bezug_im_maerz(con, ein)
    ein(_bezug("2026-08-20", "50", "-500.00"))
    if bank:
        ein(m.bestandsbericht([m.position(NORD, bank)]))
    (p,) = _fragen(con, art="kapitalmassnahme")
    arten = {(v.get("bucht") or v["werte"]["buchung"])["art"]: v for v in p["vorschlaege"]}
    assert set(arten) == {"steuer", "bezug"} and not any(v["einklick"] for v in p["vorschlaege"])
    assert all(v["fehlt"] == [] and "wählen" in v["hinweis"] for v in p["vorschlaege"]) and _sammeln(con) == []
    _antworten(con, p, arten["bezug"])
    assert _gebucht(con, "bezug") == [("bezug", 20, 20000), ("bezug", 50, 50000)] and _gebucht(con, "steuer") == []


def test_belastung_ohne_neue_stuecke_bleibt_steuer_mit_einem_klick(con, ein):
    _bezug_im_maerz(con, ein)
    ein(_zeile("2026-08-20", "-7.00", isin=NORD, vorschlag={"art": "entgelt", "grund": "x", "betrag": "-7.00"}))
    (p,) = _fragen(con, art="kapitalmassnahme")
    assert [(v["werte"]["buchung"]["art"], v["einklick"]) for v in p["vorschlaege"]] == [("steuer", True)]


# --- Rechte und Spitzen: nie dem falschen Unternehmen zuordnen ---

def test_anrecht_mit_nur_gleichem_ersten_wort_hat_keinen_vorschlag(con, ein):
    con.execute("UPDATE papier SET name = 'Beispiel Technik AG' WHERE isin = ?", (NORD,))
    con.commit()
    e = m.abrechnung(isin="ZZ00BANKBR05", stueck="100", kurs="1.00")
    e["vorgaenge"][0]["name"] = "BEISPIEL BANK AG BZR."
    ein(e)
    (p,) = _fragen(con, art="unbekanntes_papier")
    assert p["vorschlaege"] == [] and _sammeln(con) == []
    assert con.execute("SELECT count(*) FROM papier_kennung WHERE typ = 'anrecht'").fetchone()[0] == 0


@pytest.mark.parametrize("zugeordnet", [True, False])
def test_spitze_folgt_der_kennung_nicht_dem_ersten_wort(con, ein, zugeordnet):
    con.execute("UPDATE papier SET name = 'Beispiel Technik AG' WHERE isin = ?", (NORD,))
    if zugeordnet:                       # der Nutzer hat die Kennung der Spitze schon der Welt AG zugeordnet
        con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00SPIT0007', 'anrecht', (SELECT id FROM papier WHERE isin = ?))", (WELT,))
    con.commit()
    ein(_zeile("2026-04-10", "3.20", isin="ZZ00SPIT0007", stueck="0.4", name="BEISPIEL BANK AG - SPITZE",
               vorschlag={"art": "barausgleich", "grund": "x", "betrag": "3.20", "stueck": "0.4"}))
    (p,) = _fragen(con, art="kapitalmassnahme")
    (v,) = p["vorschlaege"]
    if zugeordnet:
        assert v["bucht"]["isin"] == WELT and v["einklick"] is True
    else:
        assert v["fehlt"] == ["isin"] and v["einklick"] is False


# --- Gutschrift, deren Art der Leser nicht erkennt ---

def _gutschrift(betrag="5000.00", stueck="100", leser=True, isin=NORD):
    v = {"art": "kapitalrueckzahlung", "grund": "Gutschrift ohne Abgang der Stücke", "betrag": betrag} if leser else None
    return _zeile("2026-08-20", betrag, isin=isin, stueck=stueck, vorschlag=v)


@pytest.mark.parametrize("leser", [True, False])
def test_gutschrift_ohne_erkannte_art_ist_eine_auswahl(con, ein, leser):
    """Barabfindung für alle 100 Stück: nie mit einem Klick eine Kapitalrückzahlung, bei der die Stücke im Bestand blieben."""
    from lotwise.kern.buchen import Regelverstoss
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(m.bestandsbericht([m.position(WELT, "1")]))
    ein(_gutschrift(leser=leser))
    (p,) = _fragen(con, art="kapitalmassnahme")
    arten = {(v["werte"] or {}).get("buchung", {}).get("art"): v for v in p["vorschlaege"]}
    assert set(arten) == {"kapitalrueckzahlung", "dividende", "verkauf"}
    assert not any(v["einklick"] or v["empfohlen"] for v in arten.values()) and _sammeln(con) == []
    with pytest.raises(Regelverstoss):                                  # auch nicht über „wie Vorschlag“
        antworten.antworten(con, p["id"], "wie_vorschlag")
    _antworten(con, p, arten["verkauf"])
    assert _gebucht(con)[-1] == ("verkauf", 100, 500000)


def test_gutschrift_ohne_genug_bestand_bietet_keinen_abgang_an(con, ein):
    ein(m.abrechnung(stueck="40", datum="2026-01-05"))
    ein(_gutschrift(stueck="100"))
    (p,) = _fragen(con, art="kapitalmassnahme")
    assert [v["werte"]["buchung"]["art"] for v in p["vorschlaege"]] == ["kapitalrueckzahlung", "dividende"]


def test_belastung_ohne_vorschlag_des_lesers_ist_kein_einklick(con, ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_zeile("2026-08-20", "-30.00", isin=NORD))
    (p,) = _fragen(con, art="kapitalmassnahme")
    assert [(v["werte"]["buchung"]["art"], v["einklick"]) for v in p["vorschlaege"]] == [("gebuehr", False)]


# --- Dividende auf ein Anrecht mit unpassender Stückzahl ---

def test_dividende_auf_ein_anrecht_mit_unpassender_stueckzahl_ist_kein_einklick(con, ein):
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00NORDBR02', 'anrecht', (SELECT id FROM papier WHERE isin = ?))", (NORD,))
    con.commit()
    ein(m.abrechnung(stueck="40", datum="2026-01-05"))
    ein(m.ertrag(isin="ZZ00NORDBR02", stueck="55", brutto="38.50", steuern="10.15", depot="01"))
    (p,) = _fragen(con, unterart="anrecht_dividende")
    v = p["vorschlaege"][0]
    assert v["antwort"] == "so_buchen" and v["einklick"] is False and "Stückzahl" in v["hinweis"]
    assert _sammeln(con) == []


# --- Sammelweg: gebucht wird nur, was angezeigt war ---

def test_sammelweg_erkennt_geaenderte_buchung_hinter_wie_vorschlag(con, ein):
    """Fällige Anleihe ohne Stückzahl: die Buchung nimmt den ganzen Bestand; der ändert sich zwischen Anzeige und Klick."""
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_zeile("2026-08-20", "5000.00", "faellig", isin=NORD, vorschlag={"art": "rueckzahlung", "grund": "x", "betrag": "5000.00"}))
    (x,) = sammelweg.liste(con)
    assert x["stueck"] == "100"
    ein(m.abrechnung(stueck="30", datum="2026-02-05", beleg="1000009"))
    (e,) = sammelweg.buchen(con, [x["id"]], {x["id"]: x["pruef"]})["ergebnisse"]
    assert e["ok"] is False and e["geaendert"] is True and _gebucht(con, "rueckzahlung") == []


def test_sammelweg_bucht_nicht_auf_einem_inzwischen_geaenderten_stand(con, ein, monkeypatch):
    """Zwischen Prüfen und Buchen schreibt ein anderer Vorgang: diese Frage wird nicht gebucht, der Rest geht weiter."""
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(_zeile("2026-08-20", "-2.00", isin=NORD, vorschlag={"art": "entgelt", "grund": "x", "betrag": "-2.00"}))
    (x,) = sammelweg.liste(con)
    echt = antworten.antworten

    def dazwischen(c, *a, **k):
        db.schreibe(c, lambda y: None)
        return echt(c, *a, **k)
    monkeypatch.setattr(antworten, "antworten", dazwischen)
    (e,) = sammelweg.buchen(con, [x["id"]], {x["id"]: x["pruef"]})["ergebnisse"]
    assert e["ok"] is False and e["fehler"]["grund"] == "veraltet" and _gebucht(con, "gebuehr") == []


@pytest.mark.parametrize("betrag", ["-12.00", "+12.00"])
@pytest.mark.parametrize("kategorie, vorschlag", [
    ("kapitaltransaktion", {"art": "steuer"}), ("steuerbelastung", None), ("steuererstattung_sonst", None), ("vorabpauschale", None),
    ("steuererstattung_wertpapier", None), ("quellensteuer_erstattung", None)])
def test_vorschlag_einer_steuer_ist_ohne_feldfehler_buchbar(con, ein, monkeypatch, kategorie, vorschlag, betrag):
    """Vor Steuern zählt 0: kein Vorschlag nennt ein Brutto, und jeder lässt sich so buchen, wie er dasteht."""
    ein(m.abrechnung(konto="9999999 03"))
    ein(_zeile("2026-03-20", betrag, kategorie, isin=NORD, depot="01", **({"vorschlag": vorschlag} if vorschlag else {})))
    _spaeter(con, monkeypatch, 400)
    for p in _fragen(con):
        for v in p.get("vorschlaege") or []:
            b = v.get("bucht") or (v["werte"] or {}).get("buchung") or {}
            if b.get("art") in ("steuer", "vorabpauschale", "thesaurierung") and not v.get("fehlt"):
                _antworten(con, p, v)
                break
    saetze = [tuple(r) for r in con.execute("""SELECT brutto_ct, steuern_ct + netto_ct, abs(netto_ct) FROM buchung WHERE aktiv = 1
                                               AND art IN ('steuer', 'vorabpauschale')""")]
    assert saetze == [(0, 0, 1200)]


def _eingang(con):
    (p,) = _fragen(con, art="eingang_ohne_beleg")
    return next(v for v in p["vorschlaege"] if v["titel"].startswith("Eingang zum Börsenwert"))


def _fehlende_stuecke(ein):
    ein(m.abrechnung(stueck="100", datum="2026-01-05"))
    ein(m.bestandsbericht([m.position(NORD, "100")], stichtag="2026-03-31"))
    ein(m.bestandsbericht([m.position(NORD, "107")], stichtag="2026-06-30"))


def test_eingang_wird_nicht_sicher_weil_die_kontozeile_als_entgelt_gebucht_ist(con, ein):
    """Offen spricht die Kontozeile gegen einen Eingang; als Entgelt oder Steuer gebucht erklärt sie die fehlenden Stücke ebenso
    wenig: der Sammelweg macht aus der Warnung keinen Ein-Klick."""
    _fehlende_stuecke(ein)
    ein(_zeile("2026-07-15", "-6.00", isin=NORD, vorschlag={"art": "entgelt", "grund": "x", "betrag": "-6.00"}))
    v = _eingang(con)
    assert not v["einklick"] and "siehe die Frage zur Zahlung" in v["hinweis"]
    assert [e["ok"] for e in _sammeln(con)] == [True] and _fragen(con, art="kapitalmassnahme") == []
    v = _eingang(con)
    assert not v["einklick"] and "gebuchte Zahlung vom 15.07.2026" in v["hinweis"] and v["fehlt"] == []
    assert _sammeln(con) == []


def test_eingang_mit_geschaetztem_tag_ist_nie_ein_klick(con, ein):
    """Der Bestand passt danach, doch Tag und Kaufpreis nennt keine Quelle: ein Vorschlag, nicht die Empfehlung."""
    _fehlende_stuecke(ein)
    v = _eingang(con)
    assert not v["einklick"] and v["datum_geschaetzt"] and v["geschaetzt"] == ["datum", "netto"] and v["fehlt"] == []

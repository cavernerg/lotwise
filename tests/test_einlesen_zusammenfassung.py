"""Einzelabrechnungen und Zusammenfassung: in jeder Reihenfolge stimmt die Summe; der Rest der Zusammenfassung
wird nur gebucht, wenn er in jedem Feld aufgeht (Stück, Kurswert, jede Gebühr, jede Steuer, Endbetrag, je Währung), sonst
wird gefragt. „weiterer“ prüft vor dem Buchen neu."""
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, offen
from lotwise.kern import buchen
from tests import test_einlesen_muster as m

NORD = m.ISIN["nord"]


@pytest.fixture
def con(tmp_path):
    c = m.leer(tmp_path / "x.sqlite")
    buchen.anlegen(c, {"art": "kauf", "isin": NORD, "datum": "2026-01-02", "stueck": 100, "netto": 1000, "quelle": "import"})
    yield c
    c.close()


def ein(con, tmp_path, *ex):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b", lesen=m.lesen)["dateien"]


def summe(con, feld, art="verkauf"):
    return sum(r[0] or 0 for r in con.execute(f"SELECT {feld} FROM buchung WHERE aktiv = 1 AND art = ?", (art,)))


def einzel(nr, stueck, steuer, geb="1.00"):
    return m.abrechnung(art="verkauf", beleg=nr, stueck=stueck, kurs="30.00", gebuehren=(geb,), steuern=(steuer,))


def zusammen(steuer="60.00", geb="3.00"):
    return m.abrechnung(art="verkauf", stueck="30", kurs="30.00", gebuehren=(geb,), steuern=(steuer,), zusammenfassung=True,
                        ordernummer="900", teile=[("601", "10", "300.00"), ("602", "20", "600.00")])


def test_rest_beim_verkauf_steuer_bleibt_steuer(con, tmp_path):
    ein(con, tmp_path, einzel("601", "10", "40.00"))
    r = ein(con, tmp_path, zusammen())[0]
    assert r["ergebnis"] in ("neu_gebucht", "bestaetigt") and not offen.offene_vorgaenge(con)
    assert (summe(con, "stueck_e6"), summe(con, "steuern_ct"), summe(con, "gebuehren_ct"), summe(con, "netto_ct")) == \
        (30_000_000, 6000, 300, 90000 - 6000 - 300)


def test_rest_geht_nicht_auf_wird_gefragt(con, tmp_path):
    ein(con, tmp_path, einzel("601", "10", "80.00"))                     # mehr Steuer als die ganze Zusammenfassung
    r = ein(con, tmp_path, zusammen())[0]
    assert r["ergebnis"] == "pruefliste" and summe(con, "stueck_e6") == 10_000_000


def test_rest_in_fremdwaehrung_bleibt_euro(con, tmp_path):
    def usd(e, usd_end, eur_end):
        v = e["vorgaenge"][0]
        for b in v["betraege"]:
            b["waehrung"] = "USD"
        v.update(kurswert_waehrung="USD", kurs_waehrung="USD", endbetrag=usd_end, endbetrag_waehrung="USD", endbetrag_eur=eur_end,
                 devisenkurs="1.20", waehrung_fw="USD", betrag_fw_brutto=v["kurswert"], betrag_fw_netto=usd_end, fx_quelle="beleg")
        return e
    ein(con, tmp_path, usd(einzel("601", "10", "0.00", geb="0.00"), "300.00", "250.00"))
    ein(con, tmp_path, usd(zusammen(steuer="0.00", geb="0.00"), "900.00", "750.00"))
    assert (summe(con, "stueck_e6"), summe(con, "netto_ct"), summe(con, "brutto_ct")) == (30_000_000, 75000, 75000)


@pytest.mark.parametrize("zuerst", ["einzel", "zusammen"])
def test_weiterer_zweimal_ergibt_keine_doppelten_stuecke(con, tmp_path, zuerst):
    buchen.anlegen(con, {"art": "verkauf", "isin": NORD, "datum": "2026-03-12", "stueck": 30, "netto": 50, "quelle": "hand"})
    e = ein(con, tmp_path, einzel("601", "10", "40.00"))[0]          # getrennt: beide warten auf eine Antwort
    z = ein(con, tmp_path, zusammen())[0]
    for r in ([e, z] if zuerst == "einzel" else [z, e]):
        p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND dokument_id = ?", (r["dokument_id"],)).fetchone()
        if p:
            antworten.antworten(con, p[0], "weiterer")
    assert summe(con, "stueck_e6") == 60_000_000          # Hand 30 plus die Order 30, nie 30 + 10 + 30
    assert not offen.offene_vorgaenge(con)


def test_alle_einzel_dann_zusammenfassung_ohne_luecke(con, tmp_path):
    ein(con, tmp_path, einzel("601", "10", "20.00", "1.50"))
    ein(con, tmp_path, einzel("602", "20", "40.00", "1.50"))
    assert ein(con, tmp_path, zusammen())[0]["ergebnis"] == "bestaetigt"
    assert offen.offene_vorgaenge(con) == [] and not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()


def _storno_teil(stueck="20"):
    return m.abrechnung(art="verkauf", beleg="6029", stueck=stueck, kurs="30.00", gebuehren=("1.50",), steuern=("40.00",),
                        storno=True, belegdatum="2026-03-20")


def test_storno_eines_teils_hebt_nicht_die_ganze_zusammenfassung_auf(con, tmp_path):
    """„Gehört zu“ nur bei gleicher Stückzahl und gleichem Betrag; „Teil storniert“ verringert die
    Buchung um genau die Werte des Stornos, als Korrektur mit Verlauf."""
    ein(con, tmp_path, zusammen())
    z = con.execute("SELECT id FROM buchung WHERE art = 'verkauf'").fetchone()[0]
    vorher = buchen.als_api(con, z)
    ein(con, tmp_path, _storno_teil())
    p = dict(con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'").fetchone())
    from lotwise.einlesen import pruefliste
    assert pruefliste.als_api(con, p)["antworten"] == ["gehoert_zu", "teil_storniert", "von_hand", "ignorieren"]
    with pytest.raises(buchen.Regelverstoss):
        antworten.antworten(con, p["id"], "gehoert_zu", {"buchung_id": z})
    antworten.antworten(con, p["id"], "teil_storniert", {"buchung_id": z})
    nach = buchen.als_api(con, z)
    assert (vorher["stueck"] - nach["stueck"], round(vorher["brutto"] - nach["brutto"], 2), round(vorher["gebuehren"] - nach["gebuehren"], 2),
            round(vorher["steuern"] - nach["steuern"], 2)) == (20, 600, 1.5, 40)
    assert con.execute("SELECT count(*) FROM buchung WHERE storno_von IS NOT NULL").fetchone()[0] == 0
    assert {r[0] for r in con.execute("SELECT feld FROM korrektur WHERE buchung_id = ?", (z,))} >= {"stueck_e6", "brutto_ct"}
    assert offen.offene_vorgaenge(con) == [] and not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()


def test_teil_storniert_groesser_als_die_buchung_wird_abgelehnt(con, tmp_path):
    ein(con, tmp_path, zusammen())
    z = con.execute("SELECT id FROM buchung WHERE art = 'verkauf'").fetchone()[0]
    ein(con, tmp_path, _storno_teil("40"))
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    with pytest.raises(buchen.Regelverstoss):
        antworten.antworten(con, p, "teil_storniert", {"buchung_id": z})
    assert buchen.als_api(con, z)["stueck"] == 30


@pytest.mark.parametrize("antwort, stueck", [("gleich", 30), ("weiterer", 60)])
def test_handeingabe_einzel_als_teil_dann_zusammenfassung_fragt(tmp_path, antwort, stueck):
    """Kein interner Fehler, keine doppelten Stück; ein Dokument mit Bezug wird nie Fassung."""
    con = m.leer(tmp_path / "y.sqlite")
    h = buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 30, "netto": 768, "quelle": "hand"})
    z = m.abrechnung(stueck="30", kurs="25.50", gebuehren=("3.00",), zusammenfassung=True, ordernummer="900",
                     teile=[("101", "10", "255.00"), ("102", "20", "510.00")])
    ein(con, tmp_path, m.abrechnung(stueck="10", kurs="25.50", gebuehren=("1.00",), beleg="101"))
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    antworten.antworten(con, p, "teil", {"buchung_id": h})
    r = ein(con, tmp_path, z)[0]
    assert r["ergebnis"] == "pruefliste" and con.execute("SELECT fassung_von FROM dokument WHERE id = 1").fetchone()[0] is None
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    antworten.antworten(con, p, antwort, {"buchung_ids": [h]} if antwort == "gleich" else None)
    assert summe(con, "stueck_e6", "kauf") == stueck * 10**6
    assert offen.offene_vorgaenge(con) == [] and not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()
    assert not con.execute("SELECT 1 FROM dokument WHERE fassung_von IN (SELECT id FROM dokument WHERE fassung_von IS NOT NULL)").fetchone()


def test_eigene_stueckzahl_neben_einer_zusammenfassung_behalten_und_zurueck(tmp_path):
    """Von Hand 12 Stück, der Beleg nennt 30: „behalten“ lässt die 12 stehen, fragt nicht wieder, und der Rückweg stellt die Frage neu."""
    con = m.leer(tmp_path / "y.sqlite")
    h = buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 12, "netto": 307, "quelle": "hand"})
    ein(con, tmp_path, m.abrechnung(stueck="10", kurs="25.50", gebuehren=("1.00",), beleg="101"))
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    antworten.antworten(con, p, "teil", {"buchung_id": h})
    ein(con, tmp_path, m.abrechnung(stueck="30", kurs="25.50", gebuehren=("3.00",), zusammenfassung=True, ordernummer="900",
                                    teile=[("101", "10", "255.00"), ("102", "20", "510.00")]))
    p = con.execute("SELECT id, unterart FROM pruefpunkt WHERE status = 'offen'").fetchone()
    assert p[1] == "zusammenfassung"
    antworten.antworten(con, p[0], "behalten", {"buchung_ids": [h]})
    assert summe(con, "stueck_e6", "kauf") == 12 * 10**6
    assert offen.offene_vorgaenge(con) == [] and not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()
    antworten.wieder_oeffnen(con, [p[0]])
    assert con.execute("SELECT status FROM pruefpunkt WHERE id = ?", (p[0],)).fetchone()[0] == "offen" and summe(con, "stueck_e6", "kauf") == 12 * 10**6


def _teil_einer_zusammenfassung(tmp_path):
    """Handeingabe 30, Einzelbeleg (20) mit „gleich“ daran, dann die Zusammenfassung (30): Rest 10 gebucht."""
    con = m.leer(tmp_path / "z.sqlite")
    h = buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 30, "netto": 768, "quelle": "hand"})
    ein(con, tmp_path, m.abrechnung(stueck="20", kurs="25.50", gebuehren=("2.00",), beleg="102"))
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    antworten.antworten(con, p, "gleich", {"buchung_ids": [h]})
    ein(con, tmp_path, m.abrechnung(stueck="30", kurs="25.50", gebuehren=("3.00",), zusammenfassung=True, ordernummer="900",
                                    teile=[("101", "10", "255.00"), ("102", "20", "510.00")]))
    assert summe(con, "stueck_e6", "kauf") == 30 * 10**6 and offen.offene_vorgaenge(con) == []
    return con, h, p


def test_loesen_eines_teils_einer_gebuchten_zusammenfassung_wird_abgelehnt(tmp_path):
    from lotwise.kern import verknuepfen
    con, h, _ = _teil_einer_zusammenfassung(tmp_path)
    with pytest.raises(buchen.Konflikt) as f:
        verknuepfen.loesen(con, h, 1)
    assert f.value.grund == "teil_einer_zusammenfassung" and f.value.daten["dokument_id"] == 2
    assert summe(con, "stueck_e6", "kauf") == 30 * 10**6
    # der genannte Weg: Rest der Zusammenfassung außer Kraft, ihre Bestätigung lösen, dann den Einzelbeleg
    for b in f.value.daten["buchungen"]:
        buchen.ausser_kraft(con, b)
    verknuepfen.loesen(con, h, 2)
    verknuepfen.loesen(con, h, 1)
    assert summe(con, "stueck_e6", "kauf") == 30 * 10**6


def test_andere_wege_zum_selben_zustand(tmp_path):
    """Dokument löschen, wieder öffnen und neu lesen ändern nichts; Handeingabe außer Kraft fällt als Lücke auf."""
    con, h, p = _teil_einer_zusammenfassung(tmp_path)
    with pytest.raises(buchen.Konflikt):
        annahme.loeschen(con, 1, tmp_path / "b")
    with pytest.raises(buchen.Konflikt):
        antworten.wieder_oeffnen(con, [p])
    annahme.neu_lesen(con, 1, tmp_path / "b", lesen=m.lesen)
    assert summe(con, "stueck_e6", "kauf") == 30 * 10**6 and offen.offene_vorgaenge(con) == []
    buchen.ausser_kraft(con, h)
    assert summe(con, "stueck_e6", "kauf") == 10 * 10**6 and offen.offene_vorgaenge(con) != []


def test_zweites_gleiches_teilstorno_ist_verdacht(con, tmp_path):
    """Dasselbe Storno noch einmal (andere Belegnummer, gleiches Datum, Stück, Betrag) wird nicht still
    angerechnet; mit trotzdem ist es ein zweites Storno."""
    ein(con, tmp_path, zusammen())
    z = con.execute("SELECT id FROM buchung WHERE art = 'verkauf'").fetchone()[0]
    def st(nr):
        return m.abrechnung(art="verkauf", beleg=nr, stueck="5", kurs="30.00", gebuehren=("0.50",), steuern=("10.00",), storno=True,
                            belegdatum="2026-03-20")
    ein(con, tmp_path, st("6031"))
    antworten.antworten(con, con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0], "teil_storniert", {"buchung_id": z})
    ein(con, tmp_path, st("6032"))
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    with pytest.raises(buchen.Konflikt) as f:
        antworten.antworten(con, p, "teil_storniert", {"buchung_id": z})
    assert f.value.grund == "doppelt_verdacht" and buchen.als_api(con, z)["stueck"] == 25
    antworten.antworten(con, p, "teil_storniert", {"buchung_id": z, "trotzdem": True})
    assert buchen.als_api(con, z)["stueck"] == 20


@pytest.mark.usefixtures("nur_fragen")
def test_fassung_hat_den_zustand_ihres_ersten_dokuments(tmp_path):
    """Einzelabrechnung wartet auf ein Papier, wird Fassung ihrer Zusammenfassung: nie hängend in Prüfung."""
    con = m.leer(tmp_path / "f.sqlite")
    x = "ZZ00FASS0003"
    z = m.abrechnung(isin=x, stueck="30", gebuehren=("3.00",), zusammenfassung=True, ordernummer="900",
                     teile=[("101", "10", "255.00"), ("102", "20", "510.00")])
    for t, b in zip(z["vorgaenge"][0]["teilausfuehrungen"], ("256.00", "512.00")):
        t.update(kurs="25.50", betrag_eur=b)
    ein(con, tmp_path, m.abrechnung(isin=x, stueck="10", gebuehren=("1.00",), beleg="101"))
    ein(con, tmp_path, z)
    p = con.execute("SELECT id FROM pruefpunkt WHERE art = 'unbekanntes_papier'").fetchone()[0]
    antworten.antworten(con, p, "anlegen", {"papier": {"name": "X"}})
    assert [tuple(r) for r in con.execute("SELECT zustand, fassung_von FROM dokument ORDER BY id")] == [("gebucht", 2), ("gebucht", None)]
    assert summe(con, "stueck_e6", "kauf") == 30 * 10**6


def test_teil_storniert_auf_handeingabe_in_euro_gegen_storno_in_usd(tmp_path):
    """Oberfläche: Handeingabe ohne Fremdwährungsfelder, Storno in USD. Verringert wird, was beide haben; was nur das Storno nennt,
    bleibt leer und steht im Verlauf; was nur die Buchung hat, wird gefragt."""
    con = m.leer(tmp_path / "u.sqlite")
    h = buchen.anlegen(con, {"art": "dividende", "isin": NORD, "datum": "2026-05-24", "ex_tag": "2026-05-20", "stueck": 100,
                             "brutto": 300, "steuern": 0, "netto": 300, "quelle": "hand"})
    sto = m.ertrag(stueck="20", brutto="60.00", steuern="0.00", storno=True, belegdatum="2026-06-10", waehrung_fw="USD",
                   betrag_fw_brutto="69.00", betrag_fw_netto="69.00", devisenkurs="1.15", fx_quelle="beleg")
    ein(con, tmp_path, sto)
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    antworten.antworten(con, p, "teil_storniert", {"buchung_id": h})
    b = buchen.als_api(con, h)
    assert (b["stueck"], b["brutto"], b["netto"], b.get("betrag_fw_brutto")) == (80, 240, 240, None)
    assert "betrag_fw_brutto" in b["notiz"] and "betrag_fw_netto" in b["notiz"]
    assert offen.offene_vorgaenge(con) == []


def test_teil_storniert_fragt_bei_feld_nur_in_der_buchung(tmp_path):
    con = m.leer(tmp_path / "v.sqlite")
    h = buchen.anlegen(con, {"art": "dividende", "isin": NORD, "datum": "2026-05-24", "ex_tag": "2026-05-20", "stueck": 100,
                             "brutto": 300, "steuern": 50, "netto": 250, "quelle": "hand"})
    ein(con, tmp_path, m.ertrag(stueck="20", brutto="60.00", steuern="0.00", storno=True, belegdatum="2026-06-10"))
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    with pytest.raises(buchen.Konflikt) as f:
        antworten.antworten(con, p, "teil_storniert", {"buchung_id": h})
    assert f.value.grund == "storno_ohne_feld" and f.value.daten["felder_offen"] == ["steuern"]
    assert buchen.als_api(con, h)["stueck"] == 100


# --- der Mensch hat die Buchung geändert: der Beleg kommt in einem Durchgang zur Ruhe ------------------------------

def _geaendert(con, tmp_path, wie):
    z = m.abrechnung(stueck="60", kurs="25.50", datum="2026-04-14", zusammenfassung=True, ordernummer="779", teile=[("7000095", "60", "1530.00")])
    (r,) = annahme.einreichen(con, [("z.pdf", m.datei(z))], tmp_path / "belege", lesen=m.lesen)["dateien"]
    assert r["ergebnis"] == "neu_gebucht", r
    if wie == "korrigiert":
        buchen.korrigieren(con, r["buchungen"][0], {"stueck": 59}, "Tippfehler")
    else:
        buchen.ausser_kraft(con, r["buchungen"][0], "falsch")
    return r["dokument_id"]


def _lage(con):
    return ([tuple(x) for x in con.execute("SELECT id, zustand, fassung_von FROM dokument ORDER BY id")],
            [tuple(x) for x in con.execute("SELECT id, status, loesung, text, daten FROM pruefpunkt ORDER BY id")])


@pytest.mark.parametrize("wie", ["korrigiert", "ausser_kraft"])
def test_geaenderte_zusammenfassung_kommt_zur_ruhe(con, tmp_path, monkeypatch, wie):
    dok = _geaendert(con, tmp_path, wie)
    annahme.wartende(con)
    vorher, versucht, echt = _lage(con), [], annahme.versuchen
    monkeypatch.setattr(annahme, "versuchen", lambda c, d: versucht.append(d) or echt(c, d))
    assert annahme.wartende(con, abschnitt=50) == {} and versucht in ([], [dok])          # der Nachlauf: eine Runde, nichts geändert
    db.schreibe(con, lambda c: None)                                                      # auch kein anderer Schreibvorgang dreht ihn um
    assert annahme.wartende(con, abschnitt=50) == {} and _lage(con) == vorher


@pytest.mark.parametrize("wie", ["korrigiert", "ausser_kraft"])
@pytest.mark.parametrize("antwort", ["so_buchen", "ignorieren"])
def test_antwort_zur_geaenderten_zusammenfassung_gilt(con, tmp_path, wie, antwort):
    dok = _geaendert(con, tmp_path, wie)
    (p,) = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND dokument_id = ?", (dok,)).fetchall()
    antworten.antworten(con, p[0], antwort)
    vorher = _lage(con)
    for _ in range(2):
        assert annahme.wartende(con, abschnitt=50) == {}
        db.schreibe(con, lambda c: offen.nachbewerten(c, alle=True))                      # wie die tägliche Kontrolle
    assert _lage(con) == vorher and vorher[0][0][1] == {"so_buchen": "gebucht", "ignorieren": "ignoriert"}[antwort]
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()
    b = buchen.als_api(con, con.execute("SELECT max(id) FROM buchung").fetchone()[0])
    assert (b["aktiv"], b["stueck"]) == ((True, 59) if wie == "korrigiert" else (antwort == "so_buchen", 60))


def _frage(con, dok):
    (p,) = con.execute("SELECT id, text, daten FROM pruefpunkt WHERE status = 'offen' AND unterart = 'luecke' AND dokument_id = ?", (dok,)).fetchall()
    return p["id"], p["text"], json.loads(p["daten"])


def test_buchen_setzt_die_buchung_wieder_in_kraft(con, tmp_path):
    """„Buchen“ meldete Erfolg, und die Buchung blieb außer Kraft. Jetzt zählt sie wieder, im Verlauf sichtbar und rücknehmbar."""
    dok = _geaendert(con, tmp_path, "ausser_kraft")
    pid, text, daten = _frage(con, dok)
    (bid,) = daten["ausser_kraft"]
    assert "zurückgenommen" in text and "bleibt" not in daten
    r = antworten.antworten(con, pid, "so_buchen")
    assert r["buchungen"] == [bid] and r["wieder_in_kraft"] == [bid] and "zählt wieder mit" in r["hinweis"] and r["pruefpunkt"]["status"] == "erledigt"
    assert buchen.als_api(con, bid)["aktiv"] and con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 2
    (k,) = r["korrekturen"]
    buchen.ruecknehmen(con, k, "doch nicht")                       # „Rückgängig“: außer Kraft, und die Frage ist wieder da
    assert not buchen.als_api(con, bid)["aktiv"] and _frage(con, dok)[2]["ausser_kraft"] == [bid]


def test_geaenderte_buchung_bleibt_und_die_antwort_sagt_es(con, tmp_path):
    dok = _geaendert(con, tmp_path, "korrigiert")
    pid, _, daten = _frage(con, dok)
    assert daten["bleibt"] is True and "ausser_kraft" not in daten
    r = antworten.antworten(con, pid, "so_buchen")
    assert r["buchungen"] == r["korrekturen"] == [] and "bleibt, wie sie ist" in r["hinweis"] and r["pruefpunkt"]["status"] == "erledigt"


def test_wieder_in_kraft_mit_geaenderten_werten_fragt_weiter(con, tmp_path):
    dok = _geaendert(con, tmp_path, "korrigiert")
    bid = con.execute("SELECT max(id) FROM buchung").fetchone()[0]
    buchen.ausser_kraft(con, bid, "falsch")
    pid, _, daten = _frage(con, dok)
    assert daten["ausser_kraft"] == [bid]
    r = antworten.antworten(con, pid, "so_buchen")
    assert buchen.als_api(con, bid)["aktiv"] and r["pruefpunkt"]["status"] == "offen" and "zählt wieder mit" in r["hinweis"]
    assert _frage(con, dok)[0] == pid and _frage(con, dok)[2]["bleibt"] is True
    antworten.antworten(con, pid, "so_buchen")
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()


@pytest.mark.parametrize("warum", ["doppelt", "ueberverkauf"])
def test_wieder_in_kraft_geht_nicht_und_sagt_es(con, tmp_path, monkeypatch, warum):
    dok = _geaendert(con, tmp_path, "ausser_kraft")
    pid, _, daten = _frage(con, dok)
    (bid,) = daten["ausser_kraft"]
    if warum == "doppelt":                                         # derselbe Beleg ist aus einer zweiten Datei schon neu gebucht
        z = m.abrechnung(stueck="60", kurs="25.50", datum="2026-04-14", zusammenfassung=True, ordernummer="779", teile=[("7000095", "60", "1530.00")])
        (b,) = annahme.einreichen(con, [("noch.pdf", m.datei(z, salz=" "))], tmp_path / "belege", lesen=m.lesen)["dateien"]
        antworten.antworten(con, b["pruefpunkte"][0]["id"], "weiterer")
    else:
        monkeypatch.setattr(buchen, "ueberverkauf", lambda c, n=iter((0, 1)): {1: next(n)})
    vorher = con.execute("SELECT count(*) FROM korrektur").fetchone()[0]
    with pytest.raises(buchen.Konflikt) as f:
        antworten.antworten(con, pid, "so_buchen")
    assert {"doppelt": "noch einmal gebucht", "ueberverkauf": "Mehr verkauft"}[warum] in str(f.value) and "nicht wieder mitzählen" in str(f.value)
    assert not buchen.als_api(con, bid)["aktiv"] and con.execute("SELECT count(*) FROM korrektur").fetchone()[0] == vorher


def test_rueckgaengig_gemachte_korrektur_schliesst_die_frage(con, tmp_path):
    dok = _geaendert(con, tmp_path, "korrigiert")
    k = con.execute("SELECT max(id) FROM korrektur").fetchone()[0]
    buchen.ruecknehmen(con, k, "doch richtig")
    annahme.wartende(con, abschnitt=50)
    assert con.execute("SELECT zustand FROM dokument WHERE id = ?", (dok,)).fetchone()[0] == "gebucht"
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()

"""Kontozeilen ohne Abrechnung, bei denen alles feststeht, bucht Lotwise von selbst: nur vier Arten, nur mit genau einem vollständigen Vorschlag.
Ein Beleg geht dieser Buchung vor, zurückgenommen steht die Frage wieder da. Nur erfundene Daten."""
import itertools
import json

import pytest

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import annahme, antworten, datei_gesamt, depots, gruppen, konto, offen as kontrolle, pruefliste, sammelweg, selbst
from lotwise.kern import buchen
from tests import test_einlesen_muster as m

NORD, WELT, KRAN = m.ISIN["nord"], m.ISIN["welt"], m.ISIN["kran"]
KONTO = "9999999 03"


@pytest.fixture
def con(tmp_path):
    c = neu(tmp_path, "d")
    yield c
    c.close()


def neu(tmp_path, name):
    c = m.leer(tmp_path / f"{name}.sqlite")
    depots.konto_zuordnen(c, KONTO, "eigen")
    c.commit()
    c.ordner = tmp_path / f"b-{name}"
    return c


def ein(con, *extrakte, salz=""):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e, salz=salz)) for i, e in enumerate(extrakte)], con.ordner, lesen=m.lesen)


def fragen(con, **w):
    alle = [pruefliste.als_api(con, r) for r in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' ORDER BY id").fetchall()]
    return [p for p in gruppen.offene(con, alle) if all(p.get(k) == v for k, v in w.items())]


def gebucht(con):
    return sorted((r[0], r[1], r[2], r[3]) for r in con.execute("SELECT art, datum, coalesce(stueck_e6, 0) / 1000000, netto_ct FROM buchung WHERE aktiv = 1"))


def bezuege(con):
    """Woran jede Kontozeile und jeder Beleg hängt, ohne die Nummern, die von der Reihenfolge abhängen."""
    return sorted((r[0], r[1] or 0, r[2], r[3]) for r in con.execute("""SELECT d.belegart, z.position, z.rolle, b.art FROM beleg_bezug z
        JOIN dokument d ON d.id = z.dokument_id JOIN buchung b ON b.id = z.buchung_id WHERE b.aktiv = 1"""))


def kauf(isin=KRAN, stueck="60", **mehr):
    return m.abrechnung(**{"isin": isin, "datum": "2026-02-03", "stueck": stueck, "kurs": "4.10", "beleg": "7400501", **mehr})


def auszug(*zeilen, nummer="3"):
    return m.kontoauszug(list(zeilen), konto=KONTO, nummer=nummer)


def zeile(art, betrag, tag="2026-03-17", isin=KRAN, stueck=None, **vorschlag):
    return m.umsatz(tag, betrag, "kapitaltransaktion", isin=isin, stueck=stueck, vorschlag={"art": art, "grund": "Laut Auszug", **vorschlag})


STEUER = lambda **m_: zeile("steuer", "-5.35", **m_)        # noqa: E731
KNOCKOUT = lambda **m_: zeile("knock_out", "0.60", **{"stueck": "60", "restwert": "0.60", **m_})        # noqa: E731
SPITZE = lambda **m_: zeile("barausgleich", "3.25", **m_)        # noqa: E731
ZEILEN = {"steuer": (STEUER, ("steuer", "2026-03-17", 0, -535)), "knock_out": (KNOCKOUT, ("knockout", "2026-03-17", 60, 60)),
          "barausgleich": (SPITZE, ("dividende", "2026-03-17", 0, 325))}


@pytest.mark.parametrize("art", ZEILEN)
def test_steht_alles_fest_bucht_lotwise_von_selbst(con, art):
    z, soll = ZEILEN[art]
    r = ein(con, kauf(), auszug(z()))
    assert soll in gebucht(con) and fragen(con) == [] and kontrolle.offene_vorgaenge(con) == []
    assert r["von_selbst"] == {"kontozeile": 1} and [d["ergebnis"] for d in r["dateien"]] == ["neu_gebucht", "neu_gebucht"]
    assert r["dateien"][1]["buchungen"] == [m.zahl(con, "SELECT id FROM buchung WHERE art = ?", soll[0])]
    p = pruefliste.als_api(con, con.execute("SELECT * FROM pruefpunkt").fetchone())
    assert (p["status"], p["loesung"], p["wieder_oeffenbar"]) == ("erledigt", "von selbst", True)
    assert p["selbst"] == {"art": "kontozeile", "buchung": m.zahl(con, "SELECT id FROM buchung WHERE art = ?", soll[0]), "rueckweg": "wieder_oeffnen"}


@pytest.mark.parametrize("art", ZEILEN)
def test_es_ist_dieselbe_buchung_wie_nach_einem_klick(tmp_path, monkeypatch, art):
    a, b = neu(tmp_path, "a"), neu(tmp_path, "b")
    ein(a, kauf(), auszug(ZEILEN[art][0]()))
    with monkeypatch.context() as mp:
        mp.setattr(selbst, "ARTEN", {"keine": "keine"})
        ein(b, kauf(), auszug(ZEILEN[art][0]()))
        assert [x["ok"] for x in sammelweg.buchen(b, [p["id"] for p in fragen(b)])["ergebnisse"]] == [True]
    ohne = lambda c: [{k: v for k, v in dict(r).items() if k != "erstellt"} for r in c.execute("SELECT * FROM buchung")]        # noqa: E731
    assert ohne(a) == ohne(b) and bezuege(a) == bezuege(b)


@pytest.mark.parametrize("art, betrag", [("bezug", "-88.40"), ("entgelt", "-4.90"), ("rueckzahlung", "310.00"), (None, "12.70"), ("kapitalrueckzahlung", "12.70")])
def test_andere_arten_bleiben_eine_frage(con, art, betrag):
    """Auch die Gutschrift ohne klare Art: Zu ihr gibt es immer mehrere Vorschläge."""
    u = zeile(art, betrag, stueck="60")
    if art is None:
        u["vorschlag"] = None
    ein(con, kauf(), auszug(u))
    assert len(gebucht(con)) == 1 and len(fragen(con, unterart="konto")) == 1


@pytest.mark.parametrize("fall", ["papier_unbekannt", "ohne_bestand", "bestand_zu_klein", "wortgleich", "geschaetzt", "zwei_papiere", "wartender_beleg", "von_hand"])
def test_fehlt_eine_bedingung_bleibt_es_bei_der_frage(con, monkeypatch, fall):
    belege, n = [kauf(), auszug(KNOCKOUT())], 1
    if fall == "papier_unbekannt":
        belege[1] = auszug(SPITZE(isin="ZZ00SPIT0003"))
    elif fall == "ohne_bestand":
        belege, n = [auszug(KNOCKOUT())], 0
    elif fall == "bestand_zu_klein":
        belege[0] = kauf(stueck="59")
    elif fall == "wortgleich":
        belege[1] = auszug(STEUER(), STEUER())
    elif fall == "geschaetzt":
        from lotwise.einlesen import vorschlaege
        echt = vorschlaege.fuer
        monkeypatch.setattr(vorschlaege, "fuer", lambda *a: [{**v, "geschaetzt": ["datum"]} for v in echt(*a)])
    elif fall == "zwei_papiere":
        con.execute("UPDATE papier SET wkn = 'ZZ0055' WHERE isin IN (?, ?)", (KRAN, WELT))
        con.commit()
        belege[1] = auszug({**STEUER(), "isin": None, "wkn": "ZZ0055"})
    elif fall == "wartender_beleg":
        belege.append(m.abrechnung(art="verkauf", isin=KRAN, datum="2026-03-17", stueck="60", kurs="0.01", gebuehren=(), beleg="7400502", konto=KONTO,
                                   urteil="pruefen", gruende=("Rechenprobe endbetrag",)))
    elif fall == "von_hand":
        buchen.anlegen(con, {"art": "dividende", "isin": KRAN, "datum": "2026-03-17", "netto": "3.25", "depot": "eigen", "quelle": "hand"})
        belege[1], n = auszug(SPITZE()), 2
    ein(con, *belege)
    assert len(gebucht(con)) == n and len(fragen(con, unterart="konto")) == (2 if fall == "wortgleich" else 1)
    assert not con.execute("SELECT 1 FROM buchung WHERE aktiv = 0").fetchone()


@pytest.mark.usefixtures("nur_fragen")
def test_fehlt_nur_noch_das_papier_bucht_lotwise_danach_von_selbst(con):
    neu_ = "ZZ00SPIT0003"
    ein(con, kauf(isin=neu_), auszug(SPITZE(isin=neu_)))
    assert gebucht(con) == []
    antworten.antworten(con, fragen(con, art="unbekanntes_papier")[0]["id"], "anlegen", {"papier": {"name": "Spitze AG"}})
    assert [b[0] for b in gebucht(con)] == ["dividende", "kauf"] and fragen(con) == []


def test_ohne_etwas_zu_buchen_wird_nichts_geschrieben(con):
    ein(con, auszug(KNOCKOUT()))
    stand = db.datenstand(con)
    for _ in range(3):
        annahme.wartende(con, abschnitt="auto")
    assert db.datenstand(con) == stand


# --- Die Reihenfolge des Hochladens ---

BELEGE = {
    "knock_out": lambda: m.abrechnung(art="verkauf", isin=KRAN, datum="2026-03-17", stueck="60", kurs="0.01", gebuehren=(), beleg="7400502", konto=KONTO),
    "barausgleich": lambda: m.ertrag(isin=KRAN, zahltag="2026-03-17", ex_tag="2026-03-16", stueck="60", brutto="3.25", steuern="0", depot="01", buchungskonto=KONTO),
}


@pytest.mark.parametrize("art", BELEGE)
def test_mit_abrechnung_ist_der_stand_in_jeder_reihenfolge_gleich(tmp_path, art):
    alle = {"kauf": kauf(), "auszug": auszug(ZEILEN[art][0](), STEUER()), "abrechnung": BELEGE[art]()}
    staende = []
    wege = [*itertools.permutations(alle), None]
    for i, weg in enumerate(wege):
        c = neu(tmp_path, str(i))
        if weg is None:
            ein(c, *alle.values())
        else:
            for name in weg:
                ein(c, alle[name])
        staende.append((gebucht(c), bezuege(c), [(p["art"], p["unterart"]) for p in fragen(c)],
                        sorted(tuple(r) for r in c.execute("SELECT belegart, zustand FROM dokument"))))
        assert kontrolle.offene_vorgaenge(c) == [], weg
        c.close()
    assert all(s == staende[0] for s in staende), [w for w, s in zip(wege, staende) if s != staende[0]]
    buchungen, zeilen, offen, _ = staende[0]
    assert len(buchungen) == 3 and offen == [] and ("kontoauszug", 1, "bestaetigung", buchungen_art(art)) in zeilen


def test_gutschrift_ohne_klare_art_gehoert_zu_ihrem_gebuchten_beleg(tmp_path):
    """Von selbst gebucht wird sie nicht; ist der Beleg da, fragt Lotwise aber auch nicht mehr nach ihr."""
    beleg = m.ertrag(art="kapitalrueckzahlung", isin=KRAN, zahltag="2026-03-17", ex_tag="2026-03-16", stueck="60", brutto="21.45", steuern="0", depot="01", buchungskonto=KONTO)
    z = auszug(zeile("kapitalrueckzahlung", "21.45", stueck="60"))
    staende = []
    for i, weg in enumerate(([kauf(), z, beleg], [kauf(), beleg, z])):
        c = neu(tmp_path, str(i))
        for e in weg:
            ein(c, e)
        staende.append((gebucht(c), bezuege(c), fragen(c)))
        c.close()
    assert staende[0] == staende[1] and staende[0][2] == [] and [b[0] for b in staende[0][0]] == ["kapitalrueckzahlung", "kauf"]


def buchungen_art(art):
    return {"knock_out": "verkauf", "barausgleich": "dividende"}[art]


@pytest.mark.parametrize("art", ["verkauf", "dividende"])
def test_ein_anderer_beleg_geht_vor_und_die_frage_steht_wieder_da(tmp_path, art):
    """Der Beleg ist ein anderer Vorgang und ginge neben der Buchung nicht: Verkauf derselben Stücke, zweiter Ertrag zum selben Termin."""
    beleg = m.abrechnung(art="verkauf", isin=KRAN, datum="2026-03-05", stueck="60", kurs="3.80", beleg="7400533") if art == "verkauf" else \
        m.ertrag(isin=KRAN, zahltag="2026-03-18", ex_tag="2026-03-16", stueck="60", brutto="41.70", steuern="7.20", depot="01")
    z = auszug(KNOCKOUT() if art == "verkauf" else SPITZE())
    staende = []
    for i, weg in enumerate(([kauf(), z, beleg], [kauf(), beleg, z])):
        c = neu(tmp_path, str(i))
        for e in weg:
            ein(c, e)
        staende.append((gebucht(c), bezuege(c), [(p["art"], p["unterart"]) for p in fragen(c)]))
        c.close()
    assert staende[0] == staende[1] and [b[0] for b in staende[0][0]] == sorted(("kauf", art)) and staende[0][2] == [("kapitalmassnahme", "konto")]


def test_nur_die_buchung_im_weg_weicht(con):
    ein(con, kauf(), auszug(SPITZE(tag="2026-03-03"), SPITZE(tag="2026-03-27")))
    assert len(gebucht(con)) == 3
    ein(con, m.ertrag(isin=KRAN, zahltag="2026-03-26", ex_tag="2026-03-25", stueck="60", brutto="41.70", steuern="7.20", depot="01"))
    assert [(b[0], b[1]) for b in gebucht(con)] == [("dividende", "2026-03-03"), ("dividende", "2026-03-26"), ("kauf", "2026-02-03")]
    assert [p["daten"]["position"] for p in fragen(con)] == [2]


def test_selbst_geaendertes_ersetzt_kein_beleg(con):
    ein(con, kauf(), auszug(SPITZE()))
    bid = m.zahl(con, "SELECT id FROM buchung WHERE art = 'dividende'")
    buchen.korrigieren(con, bid, {"netto": "3.31"}, "nachgesehen")
    ein(con, BELEGE["barausgleich"]())
    assert m.zahl(con, "SELECT aktiv FROM buchung WHERE id = ?", bid) == 1 and m.zahl(con, "SELECT count(*) FROM buchung WHERE aktiv = 1") == 2


def test_faellt_der_beleg_wieder_weg_bucht_die_kontozeile_erneut(con):
    ein(con, kauf(), auszug(KNOCKOUT()))
    beleg = ein(con, BELEGE["knock_out"]())["dateien"][0]["dokument_id"]
    neu_ = m.zahl(con, "SELECT id FROM buchung WHERE art = 'verkauf' AND aktiv = 1")
    assert m.zahl(con, "SELECT count(*) FROM pruefpunkt WHERE status = 'offen'") == 0

    def weg(c):
        buchen.ausser_kraft(c, neu_, "falscher Beleg")
        c.execute("DELETE FROM beleg_bezug WHERE buchung_id = ?", (neu_,))
        c.execute("UPDATE beleg_schluessel SET buchung_id = NULL WHERE dokument_id = ?", (beleg,))
        annahme.loeschen_in(c, beleg)
    db.schreibe(con, weg)
    annahme.wartende(con, abschnitt="auto")
    assert [b[0] for b in gebucht(con)] == ["kauf", "knockout"] and fragen(con) == []


# --- Rückweg ---

def _zuruecknehmen(con, weg):
    p = pruefliste.als_api(con, con.execute("SELECT * FROM pruefpunkt WHERE unterart = 'konto'").fetchone())
    if weg == "frage":
        antworten.wieder_oeffnen(con, [p["id"]])
    else:
        buchen.ausser_kraft(con, p["selbst"]["buchung"], "gehört nicht dazu")
    return p


@pytest.mark.parametrize("weg", ["frage", "buchung"])
@pytest.mark.parametrize("art", ZEILEN)
def test_zurueckgenommen_steht_die_frage_wieder_da(con, weg, art):
    ein(con, kauf(), auszug(ZEILEN[art][0]()))
    alt = _zuruecknehmen(con, weg)
    for _ in range(2):
        annahme.wartende(con, abschnitt="auto")                    # bleibt eine Frage: nicht noch einmal von selbst
        (p,) = fragen(con)
        assert p["id"] == alt["id"] and p["wieder_offen"]["grund"] == selbst.ZURUECK and p["bereich"] == "sicher"
        assert len(gebucht(con)) == 1 and kontrolle.offene_vorgaenge(con) == []
    assert [x["ok"] for x in sammelweg.buchen(con, [p["id"]])["ergebnisse"]] == [True]
    assert ZEILEN[art][1] in gebucht(con) and fragen(con) == []


def test_ruecknahme_rueckgaengig_gemacht_ist_die_frage_wieder_erledigt(con):
    ein(con, kauf(), auszug(KNOCKOUT()))
    alt = _zuruecknehmen(con, "buchung")
    buchen.ruecknehmen(con, m.zahl(con, "SELECT max(id) FROM korrektur"), "doch richtig")
    assert fragen(con) == [] and len(gebucht(con)) == 2 and kontrolle.offene_vorgaenge(con) == []
    assert pruefliste.als_api(con, pruefliste.zeile(con, alt["id"]))["selbst"] == alt["selbst"]


def test_neu_gelesener_auszug_bucht_eine_zurueckgenommene_zeile_nicht_wieder(con):
    e = auszug(KNOCKOUT())
    dok = ein(con, kauf(), e)["dateien"][1]["dokument_id"]
    _zuruecknehmen(con, "frage")
    annahme.neu_lesen(con, dok, con.ordner, lesen=lambda d: m.lesen(m.datei(e)))
    annahme.wartende(con, abschnitt="auto")
    assert len(gebucht(con)) == 1 and len(fragen(con, unterart="konto")) == 1


# --- Vorhandene Bestände, Export, Ruhe ---

def _frueher(con, monkeypatch, *belege):
    with monkeypatch.context() as mp:
        mp.setattr(selbst, "ARTEN", {"keine": "keine"})
        ein(con, *belege)


def test_beantwortetes_bleibt_offenes_wird_gebucht(con, monkeypatch):
    """Ein Bestand mit offenen und beantworteten Fragen: Was beantwortet ist, bleibt, wie es ist, auch nach der Abrechnung; was noch offen ist, bucht der Nachlauf."""
    _frueher(con, monkeypatch, kauf(), auszug(KNOCKOUT()), auszug(STEUER(tag="2026-03-19"), nummer="4"))
    ko = next(p for p in fragen(con) if p["daten"]["vorschlag"]["art"] == "knock_out")
    with monkeypatch.context() as mp:
        mp.setattr(selbst, "ARTEN", {"keine": "keine"})
        antworten.antworten(con, ko["id"], "wie_vorschlag")
    annahme.wartende(con, abschnitt="auto")
    assert [b[0] for b in gebucht(con)] == ["kauf", "knockout", "steuer"] and fragen(con) == []
    assert m.zahl(con, "SELECT loesung FROM pruefpunkt WHERE id = ?", ko["id"]) == "wie_vorschlag"
    ein(con, BELEGE["knock_out"]())
    assert [b[0] for b in gebucht(con)] == ["kauf", "knockout", "steuer"]          # nichts doppelt


def test_eingespielter_export_loest_nichts_noch_einmal_aus(con, tmp_path):
    ein(con, kauf(), auszug(KNOCKOUT(), SPITZE()))
    ein(con, BELEGE["knock_out"]())
    ziel = db.oeffnen(tmp_path / "ziel.sqlite")
    datei_gesamt.einspielen(ziel, b"".join(export_gesamt.strom(con)))
    vorher = gebucht(ziel), [tuple(r) for r in ziel.execute("SELECT * FROM buchung")]
    annahme.wartende(ziel, abschnitt="auto")
    assert (gebucht(ziel), [tuple(r) for r in ziel.execute("SELECT * FROM buchung")]) == vorher and vorher[0] == gebucht(con)
    p = next(x for x in map(lambda r: pruefliste.als_api(ziel, r), ziel.execute("SELECT * FROM pruefpunkt").fetchall()) if x["selbst"] and x["selbst"]["art"] == "kontozeile")
    antworten.wieder_oeffnen(ziel, [p["id"]])
    assert [x["id"] for x in fragen(ziel)] == [p["id"]]
    ziel.close()


def test_je_auszug_hoechstens_ein_versuch_mehr(con, monkeypatch):
    zaehler, echt = [], annahme.neu_versuchen
    monkeypatch.setattr(annahme, "neu_versuchen", lambda c, dok: (zaehler.append(dok), echt(c, dok))[1])
    r = ein(con, kauf(), auszug(KNOCKOUT(), STEUER(), SPITZE()))
    assert r["von_selbst"] == {"kontozeile": 3} and len(zaehler) <= 1
    for _ in range(3):
        annahme.wartende(con, abschnitt="auto")
    assert len(zaehler) <= 1


def test_probelauf_zeigt_es_und_speichert_nichts(con):
    ein(con, kauf())
    r = annahme.einreichen(con, [("a.pdf", m.datei(auszug(SPITZE())))], con.ordner, lesen=m.lesen, trocken=True)
    assert r["von_selbst"] == {"kontozeile": 1} and len(gebucht(con)) == 1 and not con.execute("SELECT 1 FROM pruefpunkt").fetchone()


def test_die_frage_nennt_ihre_buchung_auch_im_gespeicherten(con):
    ein(con, kauf(), auszug(SPITZE()))
    d = json.loads(m.zahl(con, "SELECT daten FROM pruefpunkt"))
    assert d["selbst"]["buchung"] and d["selbst"]["ersetzt"] is False and konto.jungster_extrakt(con, 2)[0]


@pytest.mark.parametrize("name, von_selbst", [("{} ANR.A.", True), ("{} HOLDING FREMD AG ANR.A.", False), ("GANZ ANDERS AG ANR.A.", False)])
def test_ueber_eine_zugeordnete_kennung_nur_mit_passendem_namen(con, name, von_selbst):
    """Die Kennung einer Spitze ist dem Papier nur zugeordnet: Passt der Name der Zeile nicht zu ihm, kann die Zuordnung falsch sein."""
    ein(con, kauf())
    pid, papier = con.execute("SELECT id, name FROM papier WHERE isin = ?", (KRAN,)).fetchone()
    con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES ('ZZ00SPIT0007', 'anrecht', ?)", (pid,))
    con.commit()
    ein(con, auszug(m.umsatz("2026-03-17", "3.25", "kapitaltransaktion", isin="ZZ00SPIT0007", stueck="0.4", name=name.format(papier.upper()),
                             vorschlag={"art": "barausgleich", "grund": "Laut Auszug"})))
    assert ("dividende" in [b[0] for b in gebucht(con)]) is von_selbst and (fragen(con) == []) is von_selbst

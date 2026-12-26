"""Von selbst gebuchte Kontozeilen, wenn sich die Zuordnung ihres Bankkontos ändert: Danach steht alles so da, als hätte die neue Zuordnung von
Anfang an gegolten. Nur erfundene Daten."""
import itertools
import json

import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, selbst_zuordnen, zuordnung
from tests import test_einlesen_muster as m
from tests.test_einlesen_selbst import KONTO, KRAN, NORD, ZEILEN, auszug, ein, kauf, zeile

ARTEN = {**{a: z[0] for a, z in ZEILEN.items()}, "kapitalrueckzahlung": lambda: zeile("kapitalrueckzahlung", "7.15")}
N = depots.nummer(KONTO)
ZIELE = {"anderes": "zwei", "frei": zuordnung.FREI, "ignoriert": None}


@pytest.fixture
def neu(tmp_path):
    offen = []

    def machen(name, konto=zuordnung.FREI, zwei=True):
        """Papier KRAN liegt in beiden Depots; das Bankkonto KONTO gehört zu `konto`."""
        c = m.leer(tmp_path / f"{name}.sqlite")
        if zwei:
            c.execute("INSERT INTO depot(id, name, bank_nummern) VALUES ('zwei', 'Zweites', ?)", (json.dumps([depots.nummer(m.voll("02"))]),))
        if konto is not zuordnung.FREI:
            depots._setze_einstellung(c, "verrechnungskonten", {N: konto})
        c.commit()
        c.ordner = tmp_path / f"b-{name}"
        offen.append(c)
        return c
    yield machen
    for c in offen:
        c.close()


def belege(art, konto="9999999 01"):
    """Je ein Kauf in jedem Depot und der Kontoauszug. konto: Buchungskonto des Kaufs im ersten."""
    return [kauf(konto=konto), kauf(depot="02", beleg="7400502", konto="9999999 02"), auszug(ARTEN[art]())]


def bild(con):
    """Was gilt und was offen ist, ohne Nummern, die von der Reihenfolge abhängen."""
    return {"buchungen": sorted((r[0], r[1], r[2], r[3] or 0, r[4] or 0) for r in con.execute("SELECT depot_id, art, datum, stueck_e6, netto_ct FROM buchung WHERE aktiv = 1")),
            "konten": db.einstellung(con, "verrechnungskonten", {}).get(N, "frei"),
            "offen": sorted((r[0], r[1] or "", r[2] or "", r[3] or 0) for r in con.execute("""SELECT art, unterart, json_extract(daten, '$.depot'), json_extract(daten, '$.position')
                            FROM pruefpunkt WHERE status = 'offen'""")),
            "belege": sorted((r[0], r[1]) for r in con.execute("SELECT belegart, zustand FROM dokument")),
            "bezuege": sorted((r[0], r[1] or 0, r[2], r[3], r[4]) for r in con.execute("""SELECT d.belegart, z.position, z.rolle, b.art, b.depot_id FROM beleg_bezug z
                              JOIN dokument d ON d.id = z.dokument_id JOIN buchung b ON b.id = z.buchung_id WHERE b.aktiv = 1"""))}


def ruhig(con):
    """Weitere Durchgänge ändern nichts."""
    vorher = bild(con)
    for _ in range(3):
        annahme.wartende(con, abschnitt="auto")
        db.schreibe(con, lambda c: None)
    assert bild(con) == vorher
    return vorher


def aendern(con, ziel, nummer=N, art="konto"):
    zuordnung.aendern(con, depots._kennung(art, nummer), ziel)


@pytest.mark.parametrize("ziel", ZIELE)
@pytest.mark.parametrize("art", ARTEN)
def test_von_hand_geaendert_wie_von_anfang_an(neu, monkeypatch, art, ziel):
    monkeypatch.setattr(selbst_zuordnen, "_konten", lambda c: [])            # hier ordnet nur der Nutzer zu
    a, b = neu("a", "eigen"), neu("b", ZIELE[ziel])
    ein(a, *belege(art))
    ein(b, *belege(art))
    if art != "kapitalrueckzahlung":
        assert [x[0] for x in bild(a)["buchungen"] if x[1] != "kauf"] == ["eigen"]
    aendern(a, ZIELE[ziel])
    assert ruhig(a) == ruhig(b)
    assert [x[0] for x in bild(a)["buchungen"] if x[1] != "kauf"] == (["zwei"] if ziel == "anderes" and art != "kapitalrueckzahlung" else [])
    if ziel != "anderes":                                                  # später doch einem Depot zugeordnet: genau einmal, dort
        c = neu("c", "zwei")
        ein(c, *belege(art))
        if ziel == "frei":
            antworten.antworten(a, a.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_konto'").fetchone()[0], "depot_zu", {"depot": "zwei"})
        else:
            aendern(a, "zwei")
        annahme.wartende(a)
        assert ruhig(a) == ruhig(c)


def test_offene_zeile_wird_im_richtigen_depot_gebucht(neu):
    """Im ersten Depot reicht der Bestand nicht, im anderen schon."""
    a, b = neu("a", "eigen"), neu("b", "zwei")
    for c in (a, b):
        ein(c, kauf(stueck="59"), kauf(depot="02", beleg="7400502", konto="9999999 02"), auszug(ARTEN["knock_out"]()))
    assert [x[1] for x in bild(a)["offen"]] == ["konto"]
    aendern(a, "zwei")
    assert ruhig(a) == ruhig(b) and bild(a)["offen"] == []


@pytest.mark.parametrize("was", ["konto", "depot"])
@pytest.mark.parametrize("ziel", ZIELE)
@pytest.mark.parametrize("art", ARTEN)
def test_papier_nur_im_anderen_depot(neu, monkeypatch, art, ziel, was):
    """Das Papier liegt nur in „zwei“, darum gehört die Zeile dorthin, obwohl das Konto zu „eigen“ gehört. Geändert wird die Zuordnung des
    Kontos oder die Nummer des Depots, in dem das Papier liegt."""
    monkeypatch.setattr(selbst_zuordnen, "_konten", lambda c: [])
    a, b = neu("a", "eigen"), neu("b", ZIELE[ziel] if was == "konto" else "eigen")
    nur = [kauf(depot="02", konto="9999999 02"), auszug(ARTEN[art]())]
    neues = "eigen" if was == "depot" and ziel == "anderes" else ZIELE[ziel]
    if was == "depot":
        depots._setze_einstellung(b, "verrechnungskonten", {N: "eigen"})
        nummer = depots.nummer(m.voll("02"))
        for d in ("eigen", "zwei"):
            alle = [n for n in json.loads(m.zahl(b, "SELECT bank_nummern FROM depot WHERE id = ?", d)) if n != nummer] + [nummer] * (d == neues)
            b.execute("UPDATE depot SET bank_nummern = ? WHERE id = ?", (json.dumps(alle), d))
        if neues is None:
            depots._setze_einstellung(b, "depot_ignoriert", [nummer])
        b.commit()
    ein(a, *nur)
    ein(b, *nur)
    aendern(a, neues, *((depots.nummer(m.voll("02")), "depot") if was == "depot" else ()))
    assert ruhig(a) == ruhig(b)


@pytest.mark.parametrize("weg", ["zurueckgenommen", "anderer_beleg"])
@pytest.mark.parametrize("art", ARTEN)
def test_wieder_eine_frage_wie_von_anfang_an(neu, monkeypatch, art, weg):
    """Das Konto hatte Lotwise selbst zugeordnet: Der Nutzer nimmt es zurück, oder ein späterer Beleg nennt ein anderes Depot."""
    a, b = neu("a"), neu("b")
    ein(a, *belege(art, KONTO))
    assert bild(a)["konten"] == "eigen"
    dazu = [kauf(depot="02", beleg="7400503", stueck="9", konto=KONTO)] if weg == "anderer_beleg" else []
    if dazu:
        ein(a, *dazu)
    else:
        antworten.wieder_oeffnen(a, [a.execute("SELECT id FROM pruefpunkt WHERE loesung = 'von selbst' AND unterart = 'neues_konto'").fetchone()[0]])
        annahme.wartende(a)
        monkeypatch.setattr(selbst_zuordnen, "_konten", lambda c: [])
    ein(b, *belege(art, KONTO), *dazu)
    assert bild(a)["konten"] == "frei" and ruhig(a) == ruhig(b)
    assert {x[1] for x in bild(a)["buchungen"]} == {"kauf"}


@pytest.mark.parametrize("art", ARTEN)
def test_erstes_depot_zurueckgenommen_bucht_nichts_mehr(tmp_path, art):
    con = m.leer(tmp_path / "d.sqlite", depot=False)
    con.ordner = tmp_path / "b"
    ein(con, kauf(konto=KONTO), auszug(ARTEN[art]()))
    assert bild(con)["konten"] == "eigen"
    antworten.wieder_oeffnen(con, [con.execute("SELECT id FROM pruefpunkt WHERE loesung = 'von selbst' AND unterart = 'neues_depot'").fetchone()[0]])
    annahme.wartende(con)
    b = ruhig(con)
    assert b["buchungen"] == [] and {x[1] for x in b["offen"]} == {"neues_depot", "neues_konto"}
    con.close()


@pytest.mark.parametrize("ziel", ZIELE)
@pytest.mark.parametrize("art", ZEILEN)
def test_was_der_nutzer_zurueckgenommen_hat_bucht_auch_die_neue_zuordnung_nicht(neu, monkeypatch, art, ziel):
    monkeypatch.setattr(selbst_zuordnen, "_konten", lambda c: [])
    con = neu("a", "eigen")
    ein(con, *belege(art))
    antworten.wieder_oeffnen(con, [con.execute("SELECT id FROM pruefpunkt WHERE unterart = 'konto' AND loesung = 'von selbst'").fetchone()[0]])
    aendern(con, ZIELE[ziel])
    if ziel != "anderes":
        assert ("kapitalmassnahme", "konto") not in {x[:2] for x in ruhig(con)["offen"]}
        if ziel == "frei":
            antworten.antworten(con, con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_konto'").fetchone()[0], "depot_zu", {"depot": "zwei"})
        else:
            aendern(con, "zwei")
        annahme.wartende(con)
    b = ruhig(con)
    assert {x[1] for x in b["buchungen"]} == {"kauf"} and [x for x in b["offen"] if x[1] == "konto"] == [("kapitalmassnahme", "konto", "zwei", 1)]


@pytest.mark.parametrize("art", ZEILEN)
def test_vom_nutzer_geaenderte_buchung_haelt_die_zuordnung(neu, art):
    from lotwise.kern import buchen
    con = neu("a", "eigen")
    ein(con, *belege(art))
    bid = con.execute("SELECT id FROM buchung WHERE art <> 'kauf'").fetchone()[0]
    buchen.korrigieren(con, bid, {"notiz": "geprüft"})
    vorher = bild(con)
    with pytest.raises(buchen.Konflikt) as f:
        aendern(con, "zwei")
    assert f.value.grund == "zuordnung_hat_folgen" and bild(con) == vorher


ZWEI = depots.nummer(m.voll("02"))


@pytest.mark.parametrize("weg", [("eigen", "zwei"), ("zwei", "eigen"), ("eigen", "frei", "zwei"), ("zwei", "ignoriert", "eigen"), ("eigen", "frei", "eigen")], ids="-".join)
@pytest.mark.parametrize("arten", list(itertools.product(ZEILEN, repeat=2)), ids="-".join)
def test_auszug_mit_zeilen_zu_papieren_in_verschiedenen_depots(neu, monkeypatch, arten, weg):
    monkeypatch.setattr(selbst_zuordnen, "_konten", lambda c: [])
    ziele = {"frei": zuordnung.FREI, "ignoriert": None}
    alle = [kauf(konto="9999999 01"), kauf(NORD, depot="02", beleg="7400502", konto="9999999 02"),
            auszug(ARTEN[arten[0]](), {**ZEILEN[arten[1]][0](isin=NORD), "position": 2})]
    a, b = neu("a", weg[0]), neu("b", weg[-1])
    ein(a, *alle)
    ein(b, *alle)
    for vor, ziel in zip(weg, weg[1:]):
        if vor == "frei":
            antworten.antworten(a, a.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = 'neues_konto'").fetchone()[0], "depot_zu", {"depot": ziel})
        else:
            aendern(a, ziele.get(ziel, ziel))
    assert ruhig(a) == ruhig(b)
    assert sorted(x[0] for x in bild(a)["buchungen"]) == ["eigen", "eigen", "zwei", "zwei"] and bild(a)["offen"] == []


@pytest.mark.parametrize("konto", ["eigen", "zwei"])
@pytest.mark.parametrize("art", ARTEN)
def test_jede_reihenfolge_der_belege_ergibt_dasselbe(neu, art, konto):
    """Das Papier liegt in beiden Depots, dazu ein zweiter Auszug mit einer weiteren Zeile."""
    alle = [*belege(art), auszug(ARTEN["steuer" if art != "steuer" else "barausgleich"](tag="2026-04-21"), nummer="4")]
    zusammen = neu("z", konto)
    ein(zusammen, *alle)
    soll = ruhig(zusammen)
    for i, folge in enumerate(itertools.permutations(range(len(alle)))):
        c = neu(f"r{i}", konto)
        for x in folge:
            ein(c, alle[x], salz=str(x))
        assert ruhig(c) == soll, folge


@pytest.mark.parametrize("dann", ["eigen", "zwei"])
@pytest.mark.parametrize("konto", ["eigen", "zwei"])
@pytest.mark.parametrize("art", ZEILEN)
def test_depotnummer_ignoriert_und_wieder_zugeordnet(neu, art, konto, dann):
    a, b = neu("a", konto), neu("b", konto)
    ein(a, *belege(art))
    aendern(a, None, ZWEI, "depot")
    aendern(a, dann, ZWEI, "depot")
    if dann == "eigen":
        b.execute("UPDATE depot SET bank_nummern = '[]' WHERE id = 'zwei'")
        b.execute("UPDATE depot SET bank_nummern = ? WHERE id = 'eigen'", (json.dumps(sorted({ZWEI, *json.loads(m.zahl(b, "SELECT bank_nummern FROM depot WHERE id = 'eigen'"))})),))
        b.commit()
    ein(b, *belege(art))
    assert ruhig(a) == ruhig(b)


def test_vom_nutzer_geaenderte_zeile_folgt_dem_spaeteren_kauf_nicht(neu):
    from lotwise.kern import buchen
    c = neu("a", "eigen")
    kaufe, zwei, ausz = belege("barausgleich")
    ein(c, zwei, ausz)
    bid = c.execute("SELECT id FROM buchung WHERE art = 'dividende' AND depot_id = 'zwei'").fetchone()[0]
    buchen.korrigieren(c, bid, {"notiz": "geprüft"})
    ein(c, kaufe, salz="x")
    assert c.execute("SELECT aktiv FROM buchung WHERE id = ?", (bid,)).fetchone()[0] == 1 and len(ruhig(c)["buchungen"]) == 3


@pytest.mark.parametrize("wie", ["beleg", "hand"])
def test_zurueckgenommene_zeile_nennt_das_neue_depot_und_bleibt_eine_frage(neu, wie):
    """Der Nutzer hatte sie in „zwei“ zurückgenommen; danach kommt der Kauf im Depot des Kontos. Gilt seine alte Buchung wieder, ist die Frage erledigt."""
    from lotwise.kern import buchen
    c = neu("a", "eigen")
    kaufe, zwei, ausz = belege("barausgleich")
    ein(c, zwei, ausz)
    bid = c.execute("SELECT id FROM buchung WHERE art = 'dividende'").fetchone()[0]
    buchen.ausser_kraft(c, bid, "stimmt nicht")
    if wie == "beleg":
        ein(c, kaufe, salz="x")
    else:
        buchen.anlegen(c, {"art": "kauf", "depot": "eigen", "isin": KRAN, "datum": "2026-02-03", "stueck": "60", "brutto": "246.00", "netto": "246.00"})
        annahme.wartende(c, abschnitt="auto")
    b = ruhig(c)
    assert b["offen"] == [("kapitalmassnahme", "konto", "eigen", 1)] and {x[1] for x in b["buchungen"]} == {"kauf"}
    buchen.ruecknehmen(c, c.execute("SELECT max(id) FROM korrektur WHERE buchung_id = ? AND feld = 'aktiv'", (bid,)).fetchone()[0], "doch")
    annahme.wartende(c, abschnitt="auto")
    assert ruhig(c)["offen"] == []

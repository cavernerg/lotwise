"""Zuordnung einer Depot- oder Kontonummer nachträglich ändern: falsch zugeordnet und dann geändert ergibt dasselbe wie gleich
richtig zugeordnet; Folgen für korrigierte oder mit Handeingaben verknüpfte Buchungen nur mit Rückfrage. Nur erfundene Daten."""
import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, offen, zuordnung
from lotwise.kern import buchen
from lotwise.kern.ableitung import ableiten
from tests import test_einlesen_muster as m

NORD = m.ISIN["nord"]


def _ein(con, tmp_path, *ex):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b", lesen=m.lesen)["dateien"]


def _belege():
    return [m.abrechnung(depot="05", beleg="1", stueck="40"),
            m.abrechnung(art="verkauf", depot="05", beleg="2", stueck="10", datum="2026-03-20"),
            m.ertrag(depot="05", stueck="30", zahltag="2026-05-24"),
            m.kontoauszug([m.umsatz("2026-03-28", "-12.34", "depotentgelt", depot="05")], konto="9999999 05")]


def _frage(con, unterart):
    return con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND unterart = ? ORDER BY id", (unterart,)).fetchone()[0]


def _bestand(con):
    """Bestand und Einstand je Depot und Papier, Erträge und Kontobuchungen je Depot: was die Ableitung zeigt."""
    e = ableiten(con, lambda p, d: None)
    t = sorted((x["depot"], x["isin"], x["rest"], x["einstand"]) for x in e.tranchen)
    k = sorted((b["depot_id"], b["art"], b["netto_ct"]) for b in map(dict, con.execute(
        "SELECT depot_id, art, netto_ct FROM buchung WHERE aktiv = 1 AND art NOT IN ('kauf', 'verkauf')")))
    return t, k


def _welt(tmp_path, name, depot_antwort, konto_antwort):
    con = m.leer(tmp_path / f"{name}.sqlite")
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweitdepot')")
    con.commit()
    _ein(con, tmp_path, *_belege())
    antworten.antworten(con, _frage(con, "neues_depot"), *depot_antwort)
    antworten.antworten(con, _frage(con, "neues_konto"), *konto_antwort)
    return con


def test_falsch_zugeordnet_und_geaendert_gleich_richtig(tmp_path):
    richtig = _welt(tmp_path, "richtig", ("depot_zu", {"depot": "zweit"}), ("depot_zu", {"depot": "zweit"}))
    soll = _bestand(richtig)
    assert soll[0] and soll[1]
    falsch = _welt(tmp_path, "falsch", ("depot_neu", {"name": "Versehen"}), ("depot_neu", {"name": "Konto als Depot"}))
    assert _bestand(falsch) != soll
    z = {x["art"]: x["id"] for x in depots.zuordnungen(falsch) if x["ziel"] not in ("eigen", "zweit")}
    v = zuordnung.aendern(falsch, z["depot"], "zweit", vorschau=True)
    assert v["belege"] == 4 and v["buchungen"] == 4 and v["hindernisse"] == [] and _bestand(falsch) != soll
    zuordnung.aendern(falsch, z["depot"], "zweit")
    zuordnung.aendern(falsch, z["konto"], "zweit")
    assert _bestand(falsch) == soll
    assert offen.offene_vorgaenge(falsch) == [] and not falsch.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()
    assert falsch.execute("SELECT count(*) FROM korrektur WHERE grund = ?", (zuordnung.GRUND,)).fetchone()[0] >= 3   # Verlauf


def test_freigeben_stellt_die_frage_wieder_und_ignorieren_nimmt_alles_heraus(tmp_path):
    con = _welt(tmp_path, "f", ("depot_zu", {"depot": "zweit"}), ("depot_zu", {"depot": "zweit"}))
    z = next(x["id"] for x in depots.zuordnungen(con) if x["art"] == "depot" and x["ziel"] == "zweit")
    zuordnung.aendern(con, z, zuordnung.FREI)
    assert con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1 AND depot_id = 'zweit' AND art <> 'gebuehr'").fetchone()[0] == 0
    antworten.antworten(con, _frage(con, "neues_depot"), "depot_zu", {"depot": "zweit"})
    assert _bestand(con) == _bestand(_welt(tmp_path, "r", ("depot_zu", {"depot": "zweit"}), ("depot_zu", {"depot": "zweit"})))
    zuordnung.aendern(con, z, None)
    assert con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1 AND art IN ('kauf', 'verkauf', 'dividende')").fetchone()[0] == 0
    assert offen.offene_vorgaenge(con) == []


def test_folgen_fuer_hand_und_korrektur(tmp_path):
    con = m.leer(tmp_path / "h.sqlite")
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweitdepot')")
    con.commit()
    h = buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1030, "depot": "zweit",
                             "quelle": "hand"})
    _ein(con, tmp_path, m.abrechnung(depot="05", beleg="1"))
    antworten.antworten(con, _frage(con, "neues_depot"), "depot_zu", {"depot": "zweit"})
    for (p,) in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' AND art = 'doppelt_verdacht'").fetchall():
        antworten.antworten(con, p, "gleich", {"buchung_ids": [h]})
    assert con.execute("SELECT count(*) FROM beleg_bezug WHERE buchung_id = ?", (h,)).fetchone()[0] == 1   # verknüpft
    z = next(x["id"] for x in depots.zuordnungen(con) if x["ziel"] == "zweit")
    stand = db.datenstand(con)
    with pytest.raises(buchen.Konflikt) as f:
        zuordnung.aendern(con, z, "eigen")
    assert f.value.daten["hindernisse"] == [{"buchung_id": h, "grund": "handeingabe"}] and f.value.daten["trotzdem_moeglich"]
    assert db.datenstand(con) == stand
    zuordnung.aendern(con, z, "eigen", trotzdem=True)
    assert buchen.als_api(con, h)["depot"] == "zweit" and not buchen.als_api(con, h)["belege"]      # Handeingabe wie eingetragen
    # derselbe Vorgang steht als Handeingabe im anderen Depot: nichts automatisch, eine Frage
    p = [r[0] for r in con.execute("SELECT unterart FROM pruefpunkt WHERE status = 'offen'")]
    assert p == ["anderes_depot"] and offen.offene_vorgaenge(con) == []
    antworten.antworten(con, _frage(con, "anderes_depot"), "weiterer")
    assert con.execute("SELECT count(*) FROM buchung WHERE aktiv = 1 AND depot_id = 'eigen' AND quelle = 'import'").fetchone()[0] == 1
    # von Hand korrigierte Belegbuchung: nie mit trotzdem
    b = con.execute("SELECT id FROM buchung WHERE aktiv = 1 AND depot_id = 'eigen' AND quelle = 'import'").fetchone()[0]
    buchen.korrigieren(con, b, {"notiz": "von Hand"})
    z2 = next(x["id"] for x in depots.zuordnungen(con) if x["art"] == "depot" and x["ziel"] == "eigen" and x["id"] == z)
    with pytest.raises(buchen.Konflikt) as f:
        zuordnung.aendern(con, z2, "zweit", trotzdem=True)
    assert f.value.daten["hindernisse"] == [{"buchung_id": b, "grund": "korrigiert"}] and not f.value.daten["trotzdem_moeglich"]


@pytest.mark.parametrize("konto_zuerst", [True, False])
def test_erster_import_fragen_in_jeder_reihenfolge(tmp_path, konto_zuerst):
    """Leere Datenbank, erster Import: Konto vor Depot oder Depot vor Konto beantwortet ergibt dasselbe."""
    con = m.leer(tmp_path / f"e{konto_zuerst}.sqlite")
    con.execute("INSERT INTO depot(id, name) VALUES ('zweit', 'Zweitdepot')")
    con.commit()
    _ein(con, tmp_path, *_belege())
    reihe = [("neues_konto", "depot_zu", {"depot": "zweit"}), ("neues_depot", "depot_zu", {"depot": "zweit"})]
    for unterart, a, w in (reihe if konto_zuerst else reversed(reihe)):
        antworten.antworten(con, _frage(con, unterart), a, w)
    soll = _welt(tmp_path, f"s{konto_zuerst}", ("depot_zu", {"depot": "zweit"}), ("depot_zu", {"depot": "zweit"}))
    assert _bestand(con) == _bestand(soll) and offen.offene_vorgaenge(con) == []
    assert not con.execute("SELECT 1 FROM pruefpunkt WHERE status = 'offen'").fetchone()

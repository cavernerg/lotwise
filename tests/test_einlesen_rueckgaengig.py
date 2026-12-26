"""„Rückgängig“ nach einer Antwort auf „Belege“: Für jede Frageart und jede Antwort, die etwas bucht oder ändert, ist danach
alles wie vorher (wirksame Buchungen, Belege, offene Fragen), und dieselbe Antwort geht noch einmal mit demselben Ergebnis.
Nur erfundene Daten."""
import pytest

from lotwise import db
from lotwise.einlesen import annahme, antworten, depots, pruefliste, selbst
from lotwise.kern import buchen
from tests import test_einlesen_antworten_eigenschaften as E, test_einlesen_muster as m
from tests.test_web_vorschlaege import ARTEN

NORD = m.ISIN["nord"]


def _wirksam(con):
    """Was zählt und was der Nutzer sieht: wirksame Buchungen, woran sie hängen, Zustand der Belege, offene Fragen."""
    return {"buchung": [tuple(r) for r in con.execute("SELECT * FROM buchung WHERE aktiv = 1 ORDER BY id")],
            "bezug": [tuple(r) for r in con.execute("SELECT buchung_id, dokument_id, position, rolle FROM beleg_bezug ORDER BY 1, 2, 3")],
            "dokument": [tuple(r) for r in con.execute("SELECT id, zustand, grund, fassung_von FROM dokument ORDER BY 1")],
            "frage": [tuple(r) for r in con.execute("SELECT id, art, unterart, json(daten) FROM pruefpunkt WHERE status = 'offen' ORDER BY 1")]}


def _ohne_nummern(con):
    """Wirksame Buchungen ohne ihre Nummer und Zeit: Nach „Rückgängig“ bekommt dieselbe Antwort eine neue Nummer."""
    return sorted(con.execute("""SELECT depot_id, papier_id, art, datum, coalesce(stueck_e6, 0), coalesce(netto_ct, 0), coalesce(brutto_ct, 0),
                                 coalesce(steuern_ct, 0) FROM buchung WHERE aktiv = 1""").fetchall(), key=lambda r: tuple(r))


def _konto(vorschlag, betrag, kat, stueck):
    def welt(con, tp):
        E._ein(con, tp, m.abrechnung(stueck="100", beleg="7000001", datum="2026-01-05"))
        E._ein(con, tp, m.kontoauszug([m.umsatz("2026-04-10", betrag, kat, isin=NORD, stueck=stueck, vorschlag=vorschlag)], von="2026-04-01", bis="2026-04-30"))
        return {}
    return welt


def _kaufpreis_fehlt(con, tp):
    buchen.anlegen(con, {"art": "einlieferung", "isin": NORD, "datum": "2026-02-02", "stueck": 50, "quelle": "hand", "einstand_quelle": "marktwert"})
    return {}


# --- Fragen zu einem Beleg, der schon an einer Buchung hängt: Was vor der Antwort verbunden war, bleibt es auch danach ---

def _zusammenfassung(geaendert=None):
    def welt(con, tp):
        (r,) = E._ein(con, tp, m.abrechnung(stueck="60", kurs="25.50", datum="2026-04-14", zusammenfassung=True, ordernummer="779",
                                            teile=[("7000095", "60", "1530.00")]))
        if geaendert:
            buchen.korrigieren(con, r["buchungen"][0], {"stueck": geaendert}, "Tippfehler")
        buchen.ausser_kraft(con, r["buchungen"][0], "falsch")
        return {}
    return welt


def _neu_gelesen(con, tp):
    (r,) = E._ein(con, tp, m.abrechnung())
    neu = m.abrechnung(gebuehren=("9.90", "0.61"))
    annahme.neu_lesen(con, r["dokument_id"], tp / "b", lesen=lambda daten: {**m.lesen(daten), "extrakt": neu})
    return {}


def _teile_schon_gebucht(con, tp):
    """Zusammenfassung mit Rechenprobe; eine ihrer Einzelabrechnungen ist schon gebucht und wird durch die Antwort nur bestätigt."""
    E._ein(con, tp, m.abrechnung(stueck="20", kurs="25.50", datum="2026-04-14", beleg="7000095"))
    E._ein(con, tp, m.abrechnung(stueck="60", kurs="25.50", datum="2026-04-14", zusammenfassung=True, ordernummer="779", gebuehren=("29.70",),
                                 teile=[("7000095", "20", "510.00"), ("7000096", "40", "1020.00")], urteil="pruefen", gruende=["Rechenprobe endbetrag"]))
    return {}


def _storno_ohne_original(con, tp):
    h = E._hand(con)
    E._ein(con, tp, m.abrechnung(storno=True, beleg="7000777"))
    return {"h": h}


def _frage(con):
    r = con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen' ORDER BY unterart IS 'luecke', id DESC").fetchone()
    return dict(r) if r else None


WELTEN = {**E.WELTEN, "kaufpreis_fehlt": _kaufpreis_fehlt, "ausser_kraft": _zusammenfassung(), "ausser_kraft_und_geaendert": _zusammenfassung(59),
          "neu_gelesen": _neu_gelesen, "teile_schon_gebucht": _teile_schon_gebucht, "storno": _storno_ohne_original,
          **{"konto_" + a: _konto(v, betrag, kat, stueck) for a, (kat, betrag, stueck, v) in ARTEN.items()}}
WERTE = {"wert": {"netto": 500}, "wert_ea": {"netto": 500},
         **{a: {"buchung": {"art": "kauf", "isin": NORD, "datum": "2026-01-02", "stueck": 40, "netto": 1000}} for a in ("werte_buchen", "von_hand", "korrigieren", "andere_art")}}


@pytest.mark.parametrize("welt", sorted(WELTEN))
@pytest.mark.usefixtures("nur_fragen")
def test_rueckgaengig_stellt_den_stand_vor_der_antwort_her(tmp_path, monkeypatch, welt):
    monkeypatch.setattr(selbst, "ARTEN", {})          # sonst wäre die Kontozeile ohne Frage gebucht
    geprueft, moeglich = [], [None]
    while moeglich:
        antwort = moeglich.pop(0)
        con = m.leer(tmp_path / f"{antwort}.sqlite")
        depots.konto_zuordnen(con, "9999999 03", "eigen")
        w = WELTEN[welt](con, tmp_path)
        annahme.wartende(con)
        p = _frage(con)
        assert p, welt
        vorher = _wirksam(con)
        if antwort is None:
            moeglich = list(pruefliste.antworten_zu(p["art"], p["unterart"]))
            continue
        werte = WERTE.get(antwort) or E._werte(antwort, w, con)
        try:
            r = antworten.antworten(con, p["id"], antwort, werte)
        except (buchen.Regelverstoss, buchen.Konflikt, buchen.Ungueltig):
            assert _wirksam(con) == vorher
            continue
        danach = _ohne_nummern(con)
        if not r["neu"] and not r["korrekturen"]:
            continue                             # Zuordnungen und Weglassen haben eigene Wege zurück
        antworten.rueckgaengig(con, p["id"], r["neu"], r["korrekturen"], r["verbunden"])
        assert _wirksam(con) == vorher, (welt, antwort)
        annahme.wartende(con)                    # der Nachlauf im Hintergrund lässt die Frage stehen
        assert _wirksam(con) == vorher, (welt, antwort, "nachlauf")
        r = antworten.antworten(con, p["id"], antwort, werte)
        assert _ohne_nummern(con) == danach, (welt, antwort, "noch einmal")
        antworten.rueckgaengig(con, p["id"], r["neu"], r["korrekturen"], r["verbunden"])
        assert _wirksam(con) == vorher, (welt, antwort, "zweimal")
        geprueft.append(antwort)
        con.close()
    if welt not in ("unbekanntes_papier", "neues_depot", "fassung"):
        assert geprueft, welt


@pytest.mark.parametrize("welt, wirksam", [("ausser_kraft", 0), ("ausser_kraft_und_geaendert", 0), ("neu_gelesen", 1)])
def test_rueckgaengig_bucht_den_beleg_nicht_noch_einmal(tmp_path, welt, wirksam):
    """Der Beleg hing schon vor der Antwort an seiner Buchung. „Rückgängig“ löste ihn davon, und der Nachlauf buchte ihn ein zweites Mal:
    Eine außer Kraft gesetzte Buchung zählte doch, und die Frage war weg. Bei einem neu gelesenen Beleg geschah es mit der nächsten Antwort."""
    con = m.leer(tmp_path / "x.sqlite")
    WELTEN[welt](con, tmp_path)
    p = _frage(con)
    r = antworten.antworten(con, p["id"], "beleg_stimmt" if welt == "neu_gelesen" else "so_buchen")
    antworten.rueckgaengig(con, p["id"], r["neu"], r["korrekturen"], r["verbunden"])
    annahme.wartende(con, abschnitt="auto")                                              # der Nachlauf im Hintergrund, zu Ende
    assert con.execute("SELECT count(*), sum(aktiv) FROM buchung").fetchone()[:] == (1, wirksam)
    assert _frage(con)["id"] == p["id"]
    antworten.antworten(con, p["id"], "beleg_stimmt" if welt == "neu_gelesen" else "so_buchen")
    annahme.wartende(con, abschnitt="auto")
    assert con.execute("SELECT count(*), sum(aktiv) FROM buchung").fetchone()[:] == (1, 1)


def test_ruecknahme_am_kauf_stellt_die_frage_nach_dem_kaufpreis_wieder(tmp_path):
    """Kaufpreis auf der Seite des Kaufs eingetragen und zurückgenommen: Die Frage steht wieder unter den offenen."""
    con = m.leer(tmp_path / "x.sqlite")
    _kaufpreis_fehlt(con, tmp_path)
    p = E._frage(con)
    ids = buchen.korrigieren(con, p["buchung_id"], {"netto": 500}, "Kontoauszug")
    assert E._frage(con) is None
    buchen.ruecknehmen(con, min(ids), "Rückgängig")
    assert E._frage(con)["id"] == p["id"]


def test_rueckgaengig_nur_mit_nummern(tmp_path):
    con = m.leer(tmp_path / "x.sqlite")
    _kaufpreis_fehlt(con, tmp_path)
    p, stand = E._frage(con)["id"], db.datenstand(con)
    for neu, korr, verbunden in ((["1"], [], []), ([], [True], []), ([], [], []), ([1], [], None), ([1], [], [1]), ([1], [], [[1, "2"]])):
        with pytest.raises(buchen.Ungueltig):
            antworten.rueckgaengig(con, p, neu, korr, verbunden)
    assert db.datenstand(con) == stand


def test_rueckgaengig_nur_mit_den_nummern_der_eigenen_antwort(tmp_path):
    """Nummern einer anderen Buchung, einer anderen Frage oder nur ein Teil der eigenen: 409, und nichts ändert sich."""
    con = m.leer(tmp_path / "x.sqlite")
    _kaufpreis_fehlt(con, tmp_path)
    buchen.anlegen(con, {"art": "einlieferung", "isin": NORD, "datum": "2026-03-03", "stueck": 7, "quelle": "hand", "einstand_quelle": "marktwert"})
    fremd = buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-02-10", "stueck": 3, "netto": 30.0, "quelle": "hand"})
    p, q = (r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE art = 'einstand_offen' AND status = 'offen' ORDER BY id"))
    r, s = (antworten.antworten(con, i, "wert", {"netto": n}) for i, n in ((p, 500), (q, 70)))
    stand = db.datenstand(con)
    for i, neu, korr in ((p, [fremd], []), (p, r["neu"] + [fremd], r["korrekturen"]), (p, s["neu"], s["korrekturen"]), (q, r["neu"], r["korrekturen"]), (p, [], r["korrekturen"][1:])):
        if not neu and not korr:
            continue
        with pytest.raises(buchen.Konflikt) as f:
            antworten.rueckgaengig(con, i, neu, korr, [])
        assert f.value.grund == "andere_antwort"
    assert db.datenstand(con) == stand
    antworten.rueckgaengig(con, p, r["neu"], r["korrekturen"], r["verbunden"])
    with pytest.raises(buchen.Konflikt) as f:
        antworten.rueckgaengig(con, p, r["neu"], r["korrekturen"], r["verbunden"])
    assert f.value.grund == "schon_zurueckgenommen"

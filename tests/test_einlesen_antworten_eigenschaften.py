"""Zwei Grundsätze der Prüfliste über alle Arten von Fragen, die das Einlesen stellt:
(a) Jede Frage hat mindestens eine Antwort außer „ignorieren“, mit der der Beleg richtig gebucht ist.
(b) Keine Antwort ändert mehr Stück oder Geld, als der Beleg selbst nennt (Antworten mit eigenen Werten des Nutzers ausgenommen).
Nur erfundene Daten."""
import pytest

from lotwise.einlesen import annahme, antworten, depots, offen, pruefliste
from lotwise.kern import buchen
from tests import test_einlesen_muster as m

NORD, NEU = m.ISIN["nord"], "ZZ00NEUE0006"
EIGENE_WERTE = {"werte_buchen", "von_hand", "korrigieren", "depot_neu", "wert", "wert_ea", "handkurs"}


def _ein(con, tmp_path, *ex):
    return annahme.einreichen(con, [(f"{i}.pdf", m.datei(e)) for i, e in enumerate(ex)], tmp_path / "b", lesen=m.lesen)["dateien"]


def _hand(con, **f):
    return buchen.anlegen(con, {"art": "kauf", "isin": NORD, "datum": "2026-03-13", "stueck": 40, "netto": 1000, "quelle": "hand", **f})


# Jede Welt: (con, Prüfpunkt, Stück und Geld des Belegs, erlaubte Endstände je Papier in Stück, Hilfswerte)
def _layout(con, tp):
    _ein(con, tp, m.abrechnung(urteil="pruefen", gruende=["unbekannte Zeile"]))
    return {"stueck": 40, "geld": 1030, "soll": [{NORD: 40}]}


def _rechenprobe(con, tp):
    _ein(con, tp, m.abrechnung(urteil="pruefen", gruende=["Rechenprobe endbetrag"]))
    return {"stueck": 40, "geld": 1030, "soll": [{NORD: 40}]}


def _papier(con, tp):
    _ein(con, tp, m.abrechnung(isin=NEU))
    return {"stueck": 40, "geld": 1030, "soll": [{NEU: 40}]}


def _kandidat(con, tp):
    h = _hand(con)
    _hand(con)                       # zwei gleiche Handeingaben: welche ist es?
    _ein(con, tp, m.abrechnung())
    return {"stueck": 40, "geld": 1030, "soll": [{NORD: 80}, {NORD: 120}], "h": h}


def _fassung(con, tp):
    _ein(con, tp, m.abrechnung())
    _ein(con, tp, m.abrechnung(stueck="41"))
    return {"stueck": 41, "geld": 1060, "soll": [{NORD: 40}, {NORD: 41}, {NORD: 81}], "dok": 1}


def _teilstorno(con, tp):
    _ein(con, tp, m.ertrag())
    h = buchen.anlegen(con, {"art": "dividende", "isin": NORD, "datum": "2026-05-24", "ex_tag": "2026-05-20", "stueck": 100,
                             "brutto": 70, "steuern": 18.46, "netto": 51.54, "quelle": "hand"})
    _ein(con, tp, m.ertrag(storno=True, belegdatum="2026-05-30"))
    return {"stueck": 100, "geld": 52, "soll": [{}], "h": h}


def _neues_depot(con, tp):
    _ein(con, tp, m.abrechnung(depot="07"))
    return {"stueck": 40, "geld": 1030, "soll": [{NORD: 40}]}


def _zusammenfassung(con, tp):
    h = _hand(con, stueck=30, netto=768)
    _ein(con, tp, m.abrechnung(stueck="10", kurs="25.50", gebuehren=("1.00",), beleg="101"))
    p = con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen'").fetchone()[0]
    antworten.antworten(con, p, "teil", {"buchung_id": h})
    _ein(con, tp, m.abrechnung(stueck="30", kurs="25.50", gebuehren=("3.00",), zusammenfassung=True, ordernummer="900",
                               teile=[("101", "10", "255.00"), ("102", "20", "510.00")]))
    return {"stueck": 30, "geld": 769, "soll": [{NORD: 30}, {NORD: 60}], "h": h}


def _ueberverkauf(con, tp):
    _ein(con, tp, m.abrechnung(art="verkauf", stueck="10"))
    return {"stueck": 10, "geld": 250, "soll": [{NORD: 30}], "hand_kauf": True}


WELTEN = {"layout": _layout, "rechenprobe": _rechenprobe, "unbekanntes_papier": _papier, "kandidat": _kandidat,
          "fassung": _fassung, "teilstorno": _teilstorno, "neues_depot": _neues_depot, "zusammenfassung": _zusammenfassung,
          "ueberverkauf": _ueberverkauf}


def _werte(antwort, w, con):
    h = w.get("h")
    if antwort in ("so_buchen", "beleg_stimmt"):
        return {"trotzdem": True}
    if antwort == "gleich":
        return {"buchung_ids": [h]} if h else None
    if antwort in ("teil", "gehoert_zu", "teil_storniert"):
        return {"buchung_id": h} if h else None
    if antwort == "depot_zu":
        return {"depot": "eigen"}
    if antwort == "anlegen":
        return {"papier": {"name": "Neue AG"}}
    if antwort == "fassung":
        return {"dokument_id": w.get("dok", 1)}
    if antwort == "von_hand" and w.get("hand_kauf"):
        return {"buchung": {"art": "kauf", "isin": NORD, "datum": "2026-01-02", "stueck": 40, "netto": 1000}}
    return None


def _stand(con):
    return {r[0]: (r[1] or 0, r[2] or 0) for r in con.execute("SELECT id, stueck_e6, netto_ct FROM buchung WHERE aktiv = 1")}


def _bestand(con):
    aus = {}
    for isin, art, st in con.execute("""SELECT p.isin, b.art, b.stueck_e6 FROM buchung b JOIN papier p ON p.id = b.papier_id
                                        WHERE b.aktiv = 1 AND b.art IN ('kauf', 'verkauf') AND b.storno_von IS NULL
                                        AND NOT EXISTS (SELECT 1 FROM buchung s WHERE s.storno_von = b.id AND s.aktiv = 1)"""):
        aus[isin] = aus.get(isin, 0) + (st if art == "kauf" else -st) // 10**6
    return {k: v for k, v in aus.items() if v}


def _frage(con):
    r = con.execute("""SELECT * FROM pruefpunkt WHERE status = 'offen' AND unterart IS NOT 'luecke'
                       ORDER BY id DESC""").fetchone()
    return dict(r) if r else None


def _lauf(tmp_path, welt, antwort):
    con = m.leer(tmp_path / f"{welt}-{antwort}.sqlite")
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    w = WELTEN[welt](con, tmp_path)
    p = _frage(con)
    assert p is not None, welt
    vorher = _stand(con)
    try:
        antworten.antworten(con, p["id"], antwort, _werte(antwort, w, con))
        ok = True
    except (buchen.Regelverstoss, buchen.Konflikt, buchen.Ungueltig):
        ok = False
    nach = _stand(con)
    return con, p, w, ok, vorher, nach


@pytest.mark.parametrize("welt", sorted(WELTEN))
@pytest.mark.usefixtures("nur_fragen")
def test_jede_frage_hat_eine_richtige_antwort_und_keine_antwort_aendert_zu_viel(tmp_path, welt):
    con = m.leer(tmp_path / "probe.sqlite")
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    WELTEN[welt](con, tmp_path)
    p = _frage(con)
    moegliche = pruefliste.antworten_zu(p["art"], p["unterart"])
    con.close()
    richtig = []
    for antwort in moegliche:
        con, p, w, ok, vorher, nach = _lauf(tmp_path, welt, antwort)
        # (b) Stück und Geld, die sich durch die Antwort ändern (je Buchung, auch neue und aufgehobene)
        if antwort not in EIGENE_WERTE:
            ids = set(vorher) | set(nach)
            stueck = sum(abs(nach.get(i, (0, 0))[0] - vorher.get(i, (0, 0))[0]) for i in ids) / 10**6
            geld = sum(abs(nach.get(i, (0, 0))[1] - vorher.get(i, (0, 0))[1]) for i in ids) / 100
            assert stueck <= w["stueck"] and geld <= w["geld"] + 0.01, (welt, antwort, stueck, geld)
        if ok:   # eine angenommene Antwort hinterlässt nie eine Lücke der Selbstkontrolle
            assert offen.offene_vorgaenge(con) == [], (welt, antwort)
        # (a) richtig gebucht: nichts mehr offen zu diesem Beleg, keine Lücke, Bestand wie in einer der Wahrheiten
        rest = con.execute("SELECT count(*) FROM pruefpunkt WHERE status = 'offen' AND dokument_id = ?", (p["dokument_id"],)).fetchone()[0]
        if ok and antwort != "ignorieren" and not rest and offen.offene_vorgaenge(con) == [] and _bestand(con) in w["soll"]:
            richtig.append(antwort)
        con.close()
    assert richtig, (welt, moegliche)


def _inhalt(con):
    """Datenbankinhalt ohne Verlauf (Zeitpunkte, Lösungen von früher, Zähler)."""
    aus = {}
    for t in ("buchung", "beleg_bezug", "dokument", "beleg_schluessel", "bestand_bank", "extrakt", "depot", "korrektur"):
        aus[t] = [tuple(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY 1")]
    aus["pruefpunkt"] = [tuple(r) for r in con.execute("SELECT id, art, unterart, schluessel, dokument_id, status, loesung, json(daten) "
                                                       "FROM pruefpunkt ORDER BY id")]
    aus["einstellung"] = [tuple(r) for r in con.execute("SELECT * FROM einstellung WHERE schluessel NOT IN "
                                                        "('datenstand', 'selbstkontrolle', 'wartende_bis') ORDER BY 1")]
    return aus


@pytest.mark.parametrize("welt", ["layout", "rechenprobe", "unbekanntes_papier", "neues_depot", "teilstorno", "ueberverkauf"])
@pytest.mark.usefixtures("nur_fragen")
def test_ignorieren_und_wieder_oeffnen_ergibt_denselben_inhalt(tmp_path, welt):
    con = m.leer(tmp_path / "x.sqlite")
    depots.konto_zuordnen(con, "9999999 03", "eigen")
    WELTEN[welt](con, tmp_path)
    if welt == "neues_depot":
        _ein(con, tmp_path, m.abrechnung(depot="07", beleg="1000002", stueck="5"))    # zwei Belege warten auf die Frage
    vorher = _inhalt(con)
    p = _frage(con)
    antworten.antworten(con, p["id"], "ignorieren")
    assert _inhalt(con) != vorher
    r = antworten.wieder_oeffnen(con, [p["id"]])
    assert r["pruefpunkte"][0]["status"] == "offen"
    if welt == "neues_depot":                 # nur der Vermerk bleibt: Diese Nummer ordnet Lotwise nie von selbst zu
        assert con.execute("UPDATE pruefpunkt SET daten = json_remove(daten, '$.war_ignoriert') WHERE json_extract(daten, '$.war_ignoriert') = 1").rowcount == 1
    assert _inhalt(con) == vorher


def test_wieder_oeffnen_mehrerer_und_nicht_nach_einer_buchung(tmp_path):
    con = m.leer(tmp_path / "x.sqlite")
    _ein(con, tmp_path, m.abrechnung(urteil="pruefen", gruende=["x"]), m.abrechnung(urteil="pruefen", gruende=["y"], beleg="1000002"))
    vorher = _inhalt(con)
    ids = [r[0] for r in con.execute("SELECT id FROM pruefpunkt WHERE status = 'offen' ORDER BY id")]
    for i in ids:
        antworten.antworten(con, i, "ignorieren")
    antworten.wieder_oeffnen(con, ids)
    assert _inhalt(con) == vorher
    antworten.antworten(con, ids[0], "so_buchen", {"trotzdem": True})
    stand = _inhalt(con)
    with pytest.raises(buchen.Konflikt):
        antworten.wieder_oeffnen(con, ids)
    assert _inhalt(con) == stand
    with pytest.raises(buchen.Ungueltig):
        antworten.wieder_oeffnen(con, "1")


def test_wieder_oeffnen_nach_zuruecknehmen_der_zuordnung(tmp_path):
    """Ist das Ignorieren schon über die Zuordnungen zurückgenommen, 409 statt unsinniger Nummer."""
    con = m.leer(tmp_path / "x.sqlite")
    _ein(con, tmp_path, m.abrechnung(depot="07"))
    p = _frage(con)["id"]
    antworten.antworten(con, p, "ignorieren")
    depots.ignorieren_zuruecknehmen(con, [z for z in depots.zuordnungen(con) if z["ziel"] is None][0]["id"])
    with pytest.raises(buchen.Konflikt) as f:
        antworten.wieder_oeffnen(con, [p])
    assert f.value.grund == "zurueckgenommen"
    assert con.execute("SELECT count(*) FROM einstellung WHERE schluessel = 'depot_ignoriert' AND wert LIKE '%1\"%'").fetchone()[0] == 0

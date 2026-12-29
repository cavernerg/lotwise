"""Falsche Eingaben ergeben eine Erklärung (4xx), nie „Fehler im Server“ (500): Jeder Wert einer gültigen Anfrage wird durch Werte falscher
Art ersetzt, dazu Nummern und Tage weit außerhalb. Bewusst grob: Geprüft wird nur der Status."""
import copy
import json

import pytest
from fastapi.testclient import TestClient

import muster_server as ms
from lotwise import db
from lotwise.einlesen import annahme, kontobuchungen
from tests import test_einlesen_muster as m
from tests.muster import kontobewegungen

BASIS = "https://depot.muster.test"
FALSCH = [[], [1], [[]], {}, {"x": [1]}, 10**30, -1, 0, True, 1.5, 1e300, "", "x", "\0", "\ud800", "0001-01-02", "0999-12-31", "1899-12-31", "9999-12-31", "9" * 400]
WELT, NORD = "ZZ00WELT0001", "ZZ00NORD0002"
KAUF = {"art": "kauf", "isin": NORD, "datum": "2026-04-01", "zeit": "10:00", "stueck": 1, "kurs": 15.0, "kurs_waehrung": "EUR", "brutto": 15.0, "netto": 16.0,
        "gebuehr": 1.0, "notiz": "x", "depot": "eigen", "boerse": "X", "einheit": "stueck"}
EIN = {"art": "einzahlung", "datum": "2026-01-07", "betrag": 5, "konto": "KONTO", "waehrung": "EUR", "notiz": "x"}

FAELLE = [
    ("POST", "/api/kontobuchungen", {"buchung": EIN, "trotzdem": True, "datenstand": 1, "depot_neu": "Neu"}),
    ("POST", "/api/kontobuchungen", {"buchung": {**{k: EIN[k] for k in ("art", "datum", "betrag")}, "konto_neu": {"name": "Neu", "waehrung": "EUR", "depot": "eigen"}}}),
    ("POST", "/api/kontobuchungen/HAND/korrekturen", {"aenderungen": {**EIN, "betrag": 6}, "grund": "x", "trotzdem": True}),
    ("POST", "/api/kontobuchungen/HAND/ruecknahme", {"verlauf": 1, "grund": "x", "trotzdem": True}),
    ("DELETE", "/api/kontobuchungen/WEG", {"grund": "x"}),
    ("POST", "/api/buchungen?pruefen=1", {"buchung": KAUF, "depot_neu": "Neu"}),
    ("POST", "/api/buchungen", {"buchung": KAUF, "datenstand": 1, "depot_neu": "Neu"}),
    ("POST", "/api/buchungen?pruefen=1", {"buchung": {"art": "split", "isin": NORD, "datum": "2026-04-01", "verh_z": 2, "verh_n": 1}}),
    ("POST", "/api/buchungen?pruefen=1", {"buchung": {"art": "kennungswechsel", "isin": NORD, "gegen_isin": WELT, "datum": "2026-04-01", "verh_z": 1, "verh_n": 1}}),
    ("POST", "/api/buchungen/4/korrekturen", {"aenderungen": {"netto": 2475.5, "datum": "2020-01-02", "notiz": "x"}, "grund": "x"}),
    ("DELETE", "/api/buchungen/4", {"grund": [1]}),
    ("POST", "/api/buchungen/4/belege", {"dokument_id": 3, "rolle": "haupt", "weitere_hand": [5], "papier_wechsel": True, "grund": "x", "werte": "beleg"}),
    ("DELETE", "/api/buchungen/4/belege/3", {"grund": [1]}),
    ("POST", "/api/korrekturen/1/ruecknahme", {"grund": "x"}),
    ("PUT", "/api/bewegungen/BEWEGUNG", {"art": "sonstiges", "notiz": "x", "grund": "x"}),
    ("POST", "/api/bewegungen/bestaetigen", {"ids": [1], "arten": {"1": "sonstiges"}, "neu": {"2": "sonstiges"}, "von_hand": [3]}),
    ("POST", "/api/bewegungen/bestaetigen", {"ids": [], "neu": {"\u00b2": "sonstiges"}}),
    ("POST", "/api/bewegungen/bestaetigen", {"zuruecknehmen": True, "konto": "KONTO"}),
    ("POST", "/api/kontoregeln?vorschau=1", {"muster": "abc", "konto": "KONTO", "richtung": "ein", "art": "sonstiges"}),
    ("PUT", "/api/bankkonten/KONTO?vorschau=1", {"name": "Neu", "umfang": "aus", "auszuege_loeschen": True}),
    ("PUT", "/api/depots/eigen", {"name": "Depot"}),
    ("PUT", "/api/einlesen/zuordnungen/x", {"ziel": "eigen", "trotzdem": False}),
    ("PUT", "/api/einstellungen", {"einstellungen": {"verbrauchsfolge": "fifo", "steuersatz": 25, "zeitraum": "seit"}}),
    ("POST", "/api/kurse", {"kurs": {"isin": NORD, "datum": "2026-04-01", "kurs": 12.5, "waehrung": "EUR"}, "grund": "x"}),
    ("PUT", "/api/indizes/standard", {"schluessel": "msci-world"}),
    ("PUT", "/api/indizes/standard", {"isin": WELT}),
    ("PUT", "/api/papiere/" + NORD, {"felder": {"name": "N", "waehrung": "EUR", "art": "Aktie", "land": "DE", "branche": "x", "anlageklasse": "Aktien", "kursquelle": "hand",
                                                "symbol": None, "boerse": None, "wkn": "NORD02"}, "kennungen_neu": [{"typ": "wkn", "kennung": "NORD03", "gueltig_bis": "2020-01-01"}], "grund": "x"}),
    ("POST", "/api/papiere", {"papier": {"isin": "ZZ00NEUE0012", "name": "Neu", "waehrung": "EUR", "kursquelle": "hand", "art": "Aktie", "wkn": "NEUE12"}}),
    ("POST", "/api/pruefliste/papiere", {"papiere": [{"id": 1, "papier": {"isin": "ZZ00NEUE0012", "name": "Neu", "waehrung": "EUR", "kursquelle": "hand"}}]}),
    ("POST", "/api/pruefliste/splits", {"ids": [1]}),
    ("POST", "/api/pruefliste/sicher", {"ids": [1], "pruef": {"1": "x"}}),
    ("POST", "/api/pruefliste/ablegen", {"ids": [1]}),
    ("POST", "/api/pruefliste/wieder_oeffnen", {"ids": [1]}),
    ("POST", "/api/pruefliste/FRAGE/rueckgaengig", {"neu": [1], "korrekturen": [1], "verbunden": [[1, 1]], "grund": "x"}),
    ("POST", "/api/pruefliste/FRAGE/rueckgaengig", {"neu": [999999], "korrekturen": [], "verbunden": []}),
    ("PUT", "/api/kurse-tag/zustimmung", {"fassung": 1}),
    ("PUT", "/api/versionspruefung", {"an": True}),
    ("DELETE", "/api/import/stapel/1", {"grund": "x"}),
    ("DELETE", "/api/dokumente/99", {"grund": "x"}),
    ("PUT", "/api/ki", {"erlaubt": True, "geheim": ["x"]}),
    ("POST", "/api/ki/schluessel", {"name": "x", "recht": "lesen", "betraege": "sichtbar", "ohne_rueckweg": False, "tage": 30, "passwort": "x"}),
    ("PUT", "/api/ki/schluessel/1", {"name": "x", "recht": "lesen", "betraege": "sichtbar"}),
    ("POST", "/api/meldungen/wege", {"dienst": "ntfy", "name": "x", "stufe": "kurz", "felder": {"thema": "x"}}),
    ("PUT", "/api/meldungen/wege/1", {"name": "x", "aktiv": True, "stufe": "kurz", "felder": {"thema": "x"}}),
    ("POST", "/api/meldungen/regeln", {"name": "x", "art": "kurs_marke", "ziel": "papier", "ziel_id": NORD, "parameter": {"marke": 5, "richtung": "ueber", "einheit": "handel", "abstand": 1}, "wege": [1], "einmalig": True}),
    ("PUT", "/api/meldungen/regeln/1", {"name": "x", "pause": "1d", "scharf": True, "wege": [1]}),
    ("POST", "/api/meldungen/regeln/1/wieder", {}),
    ("POST", "/api/meldungen/vorschau", {"name": "x", "art": "kurs_marke", "ziel": "papier", "ziel_id": NORD, "parameter": {"marke": 5, "richtung": "ueber", "einheit": "handel", "abstand": 1}}),
    ("POST", "/api/meldungen/vorschau", {"art": "gewinn", "ziel": "kauf", "ziel_id": "4", "parameter": {"fall": "ab", "einheit": "eur", "wert": 5, "abstand": 1}}),
    ("POST", "/api/meldungen/vorschau", {"art": "gewinn", "ziel": "depot", "ziel_id": "eigen", "parameter": {"fall": "ab", "einheit": "eur"}}),
    ("PUT", "/api/meldungen/einstellungen", {"ruhe_von": "22:00", "ruhe_bis": "07:00", "sammel_min": 5, "max_tag": 5, "aus": False}),
    ("POST", "/api/meldungen/server", {"server": "ntfy.example.org"}),
    ("PUT", "/api/meldungen/server", {"server": ["ntfy.example.org"]}),
    ("POST", "/api/konten", {"name": "neu", "passwort": "geheim-123456", "verwalter": False}),
    ("PUT", "/api/konten/99", {"name": "neu", "verwalter": False, "gesperrt": False}),
]
FRAGEN = {"wert": {"netto": 5}, "wert_ea": {"netto": 5}, "depot_neu": {"name": "x"}, "depot_zu": {"depot": "eigen"}, "ignorieren": {}, "dieselbe": {"bewegung": 1}, "andere": {},
          "anlegen": {"papier": {"isin": "ZZ00NEUE0012", "name": "N", "waehrung": "EUR", "kursquelle": "hand"}}, "verknuepfen": {"buchung_id": 1}, "neu": {"depot": "eigen"},
          "buchen": {"netto": 5, "datum": "2026-01-01", "stueck": 1}, "beleg": {}, "spaeter": {}, "erledigt": {}, "zuordnen": {"isin": NORD}, "betrag": {"netto": 5}, "anderer_tag": {"datum": "2026-01-01"}, "anderes_papier": {"isin": NORD}, "so_buchen": {}}
LESEN = ["/api/kontobuchungen/{}", "/api/kontobuchungen?ab=2026-01-01.{}", "/api/kontobuchungen?je_seite={}", "/api/buchungen/{}", "/api/buchungen?dokument={}", "/api/korrekturen?buchung={}",
         "/api/bewegungen?je_seite={}", "/api/bewegungen?ab=2026-01-01.{}", "/api/bewegungen?min={}", "/api/bewegungen?von={}", "/api/bewegungen/{}/verlauf", "/api/dokumente/{}",
         "/api/dokumente/{}/datei", "/api/dokumente/{}/seite/1.png", "/api/dokumente/1/seite/{}.png", "/api/dokumente?seite={}", "/api/dokumente?q={}", "/api/dokumente?art={}", "/api/kurse?isin=" + NORD + "&von={}",
         "/api/meldungen/verlauf/{}", "/api/meldungen/verlauf?ab={}", "/api/ki/protokoll?ab={}", "/api/bankkonten/konto:{}/abgleich", "/api/bankkonten/konto:1/abgleich?jahr={}",
         "/api/bewegungen/vorschlaege?konto=konto:{}", "/api/kurse-tag?isin={}", "/api/depot?stichtag={}", "/api/papiere/{}", "/api/buchungen?von={}", "/api/abgleich?tag={}"]
NUMMERN = ["0", "-1", str(2**63), "9" * 40, "x", "0001-01-01", "%00", "1e400", "nan", "9" * 5000]


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    ordner = tmp_path_factory.mktemp("falsch")
    env = ms.umgebung(ordner, basis_url=BASIS)
    con = db.oeffnen(ms.datenbank(env))
    kontobewegungen.einrichten(con, ms.datenbank(env).parent / "belege")
    hand = kontobuchungen.anlegen(con, {**{k: EIN[k] for k in ("art", "datum", "betrag")}, "konto_neu": {"name": "Tagesgeld", "waehrung": "EUR", "depot": "eigen"}}, trotzdem=True)
    k = con.execute("SELECT konto FROM kontobuchung").fetchone()[0]
    kontobuchungen.aendern(con, hand, {"betrag": 7}, None)
    weg = kontobuchungen.anlegen(con, {**{f: EIN[f] for f in ("art", "datum", "betrag")}, "konto": f"konto:{k}"}, trotzdem=True)
    kontobuchungen.ausser_kraft(con, weg, None)
    annahme.einreichen(con, [("w.pdf", m.datei(None, belegart="unbekannt"))], ms.datenbank(env).parent / "belege", lesen=m.lesen)
    platz = {"KONTO": f"konto:{k}", "HAND": str(hand), "WEG": str(weg), "BEWEGUNG": str(con.execute("SELECT min(id) FROM kontobewegung").fetchone()[0]),
             "FRAGE": str(con.execute("SELECT min(id) FROM pruefpunkt WHERE status = 'offen'").fetchone()[0])}
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env), raise_server_exceptions=False) as c:
        c.platz, c.con = platz, con
        yield c
    con.close()


def _einsetzen(platz, x):
    if isinstance(x, dict):
        return {k: _einsetzen(platz, v) for k, v in x.items()}
    if isinstance(x, list):
        return [_einsetzen(platz, v) for v in x]
    for k, v in platz.items():
        x = x.replace(k, v) if isinstance(x, str) else x
    return x


def _stellen(x, pfad=()):
    if pfad:
        yield pfad
    for k, v in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
        yield from _stellen(v, (*pfad, k))


def _mit(daten, pfad, wert):
    aus = copy.deepcopy(daten)
    ziel = aus
    for k in pfad[:-1]:
        ziel = ziel[k]
    ziel[pfad[-1]] = wert
    return aus


def _schlecht(web, methode, weg, daten):
    r = web.request(methode, weg, content=json.dumps(daten), headers={"content-type": "application/json"})      # ASCII: auch halbe Zeichen kommen an
    return [(methode, weg, daten, r.status_code)] if r.status_code >= 500 else []


@pytest.mark.parametrize("methode, weg, daten", FAELLE, ids=[f"{a} {b}" for a, b, _ in FAELLE])
def test_falsche_art_ergibt_eine_erklaerung(web, methode, weg, daten):
    weg, daten = _einsetzen(web.platz, weg), _einsetzen(web.platz, daten)
    fehler = []
    for pfad in _stellen(daten):
        for wert in FALSCH:
            fehler += [(*f[:2], pfad, wert) for f in _schlecht(web, methode, weg, _mit(daten, pfad, wert))]
    for alt in [t for t in weg.split("?")[0].split("/") if t.isdigit()]:
        for nummer in ("0", "-1", str(2**63), "9" * 40):
            fehler += _schlecht(web, methode, weg.replace("/" + alt, "/" + nummer, 1), daten)
    assert fehler == []


@pytest.mark.parametrize("typ", ["application/json", "Application/JSON", "APPLICATION/JSON; charset=utf-8"])
def test_halbes_zeichen_in_jeder_schreibweise_des_inhaltstyps(web, typ):
    r = web.put("/api/depots/eigen", content='{"name": "\\ud800"}', headers={"content-type": typ})
    assert r.status_code == 400 and "Zeichen" in r.json()["fehler"]["text"]


def test_antworten_auf_fragen(web):
    fehler = []
    for nr, unterart in web.con.execute("SELECT min(id), coalesce(unterart, art) FROM pruefpunkt WHERE status = 'offen' GROUP BY 2").fetchall():
        for antwort, werte in FRAGEN.items():
            for pfad in _stellen(werte):
                for wert in FALSCH:
                    fehler += [(unterart, antwort, pfad, wert) for _ in _schlecht(web, "POST", f"/api/pruefliste/{nr}", {"antwort": antwort, "werte": _mit(werte, pfad, wert)})]
        for daten in ({"antwort": [1]}, {"antwort": "wert", "werte": [1]}, {"antwort": "wert", "werte": {}, "grund": [1]}, {"antwort": "wert", "datenstand": 10**30}):
            fehler += _schlecht(web, "POST", f"/api/pruefliste/{nr}", daten)
    for nummer in ("0", "-1", str(2**63), "9" * 40):
        fehler += _schlecht(web, "POST", f"/api/pruefliste/{nummer}", {"antwort": "ignorieren"})
    assert fehler == []


@pytest.mark.parametrize("weg", LESEN)
def test_lesen_mit_falschen_werten(web, weg):
    assert [n[:40] for n in NUMMERN if web.get(weg.format(n)).status_code >= 500] == []


def test_jede_ganze_zahl_in_pfad_und_abfrage_hat_grenzen(web):
    """Sonst reicht eine Route eine Zahl über 64 Bit an SQLite weiter: `Nummer` aus web/eingaben.py statt int."""
    ohne = [(r.path, f.name) for r in web.app.routes if hasattr(r, "dependant") for f in (*r.dependant.path_params, *r.dependant.query_params)
            if f.field_info.annotation in (int, int | None) and not any(hasattr(m, "le") for m in f.field_info.metadata) and "le=" not in repr(f.field_info)]
    assert ohne == []


def test_sehr_viele_angaben_brechen_frueh_ab(tmp_path):
    """Die Prüfung läuft in der Ereignisschleife, für alle Konten: 1 MiB aus leeren Listen wird abgewiesen, nicht durchlaufen; eine große echte Anfrage geht durch."""
    env = ms.umgebung(tmp_path, basis_url=BASIS)
    with TestClient(ms.app(env), base_url=BASIS, headers=ms.kopfzeilen(env)) as c:
        r = c.post("/api/buchungen", json={"buchung": [[]] * 300_000})
        assert r.status_code == 400 and "zu groß" in r.json()["fehler"]["text"]
        assert "zu groß" not in c.post("/api/buchungen", json={"buchung": [[]] * 40_000}).text


def test_sehr_viele_angaben_an_ein_werkzeug(tmp_path, monkeypatch):
    from tests import ki_hilfe as h
    app = h.bauen(tmp_path, monkeypatch)
    with TestClient(app, base_url=h.BASIS) as c:
        assert "zu groß" in str(h.Ki(c, h.schluessel(app)).fehler("zustand", fremd=[[]] * 300_000))

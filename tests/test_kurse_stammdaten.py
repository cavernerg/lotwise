"""Stammdaten-Vorschlag für ein neues Papier und feste Auswahllisten. Nach außen nur die ISIN und Symbole."""
import json
import urllib.parse

import pytest

from lotwise.kurse import quellen, stammdaten
from tests.test_kurse_quellen import chart


def suche_antwort(*quotes):
    """Antwort von /v1/finance/search wie aufgezeichnet (gekürzt auf die Felder, die Yahoo immer liefert; Werte erfunden)."""
    return json.dumps({"explains": [], "count": len(quotes), "quotes": [
        {"exchange": b, "shortname": n.upper(), "quoteType": q, "symbol": s, "index": "quotes", "score": 20000.0, "typeDisp": q.title(),
         "longname": n, "exchDisp": b, "isYahooFinance": True, **({"sector": sektor, "industry": "Muster"} if sektor else {})}
        for s, b, q, n, sektor in quotes], "news": [], "nav": [], "lists": [], "researchReports": [], "totalTime": 12}).encode()


class Netz:
    def __init__(self, suche, charts):
        self.suche, self.charts, self.adressen = suche, charts, []

    def __call__(self, url):
        self.adressen.append(url)
        if "/v1/finance/search" in url:
            return self.suche
        s = urllib.parse.unquote(url.split("/chart/")[1].split("?")[0])
        if s not in self.charts:
            raise quellen.Abruffehler(404)
        return self.charts[s]


def test_vorschlag_aktie_mit_rangfolge_eur_vor_london():
    netz = Netz(suche_antwort(("ALP.L", "LSE", "EQUITY", "Alpenglas Holding AG", "Industrials"),
                              ("ALP.DE", "GER", "EQUITY", "Alpenglas Holding AG", "Industrials"),
                              ("ALP.SW", "EBS", "EQUITY", "Alpenglas Holding AG", "Industrials")),
                {"ALP.L": chart("ALP.L", [("2026-12-14", 9000.0)], waehrung="GBp"),
                 "ALP.DE": chart("ALP.DE", [("2026-12-11", 100.0), ("2026-12-14", 101.0)]),
                 "ALP.SW": chart("ALP.SW", [("2026-12-14", 95.0)], waehrung="CHF")})
    v = stammdaten.vorschlag("ZZ00ALPG0003", netz, schlafen=lambda s: None)
    assert [k["symbol"] for k in v["kandidaten"]] == ["ALP.DE", "ALP.SW", "ALP.L"]
    assert v["kandidaten"][0] == {"symbol": "ALP.DE", "boerse": "GER", "typ": "EQUITY", "name": "Alpenglas Holding AG",
                                  "waehrung": "EUR", "kurse": 2, "letzter": "2026-12-14"}
    assert {k: v[k] for k in ("isin", "name", "art", "land", "branche", "anlageklasse", "waehrung", "kursquelle", "symbol")} == {
        "isin": "ZZ00ALPG0003", "name": "Alpenglas Holding AG", "art": "Aktie", "land": None, "branche": "Industrie",
        "anlageklasse": "Aktien", "waehrung": "EUR", "kursquelle": "yahoo", "symbol": "ALP.DE"}
    assert all("ZZ00" not in u for u in netz.adressen if "/chart/" in u)
    assert sum("/v1/finance/search" in u for u in netz.adressen) == 1 and len(netz.adressen) <= 1 + stammdaten.MAX_CHARTS


def test_land_aus_isin_bei_aktien():
    netz = Netz(suche_antwort(("X.DE", "GER", "EQUITY", "Muster AG", None)), {"X.DE": chart("X.DE", [("2026-12-14", 1.0)])})
    assert stammdaten.vorschlag("DE000MUSTER1", netz, schlafen=lambda s: None)["land"] == "Deutschland"


def test_etf_land_und_klasse_aus_namen():
    netz = Netz(suche_antwort(("WB.DE", "GER", "ETF", "Muster MSCI World Corporate Bond UCITS ETF", None)),
                {"WB.DE": chart("WB.DE", [("2026-12-14", 5.0)])})
    v = stammdaten.vorschlag("ZZ00WBND0001", netz, schlafen=lambda s: None)
    assert (v["art"], v["land"], v["anlageklasse"], v["branche"]) == ("ETF", "Welt", "Anleihen", "Unternehmensanleihen")


def test_ohne_treffer_bankkurs_und_art_aus_bankname():
    v = stammdaten.vorschlag("ZZ00TURB0001", Netz(suche_antwort(), {}), bankname="Turbo Long Muster 12,34 (Muster-Bank)",
                             schlafen=lambda s: None)
    assert (v["kandidaten"], v["kursquelle"], v["symbol"], v["art"], v["anlageklasse"]) == ([], "bank", None, "Hebelprodukt", "Derivate")


def test_netzfehler_gibt_leeren_vorschlag():
    def netz(url):
        raise quellen.Abruffehler(None)
    v = stammdaten.vorschlag("ZZ00NETZ0001", netz, schlafen=lambda s: None)
    assert v["kandidaten"] == [] and v["kursquelle"] == "bank"


def test_auswahllisten_pruefen():
    assert stammdaten.pruefe({"art": "Aktie", "anlageklasse": "Aktien", "branche": "Industrie", "land": "Schweiz"}) == {}
    assert stammdaten.pruefe({"branche": "Breit gestreut", "land": "Welt"}) == {}
    assert stammdaten.pruefe({"art": "Aktien", "branche": "Irgendwas", "land": "Atlantis", "anlageklasse": None}) == {
        "art": "nicht in der Auswahlliste", "branche": "nicht in der Auswahlliste", "land": "nicht in der Auswahlliste"}
    assert stammdaten.pruefe({"name": "frei"}) == {}


def test_laenderliste_ist_vollstaendig_und_kennt_die_bisherigen_namen():
    codes = stammdaten.ISIN_LAND
    assert len(codes) == 249 == len(set(codes.values())) and all(len(c) == 2 and c.isupper() for c in codes)      # ISO 3166-1
    bisher = {"DE": "Deutschland", "AT": "Österreich", "GB": "Großbritannien", "US": "USA", "KR": "Südkorea", "TW": "Taiwan", "CN": "China"}
    assert {c: codes[c] for c in bisher} == bisher
    assert stammdaten.LAENDER[:3] == ("Afghanistan", "Ägypten", "Ålandinseln") and stammdaten.LAENDER[-8:] == stammdaten.REGIONEN


def test_jedes_land_hat_genau_eine_region_oder_keine():
    je = {r: c.split() for r, c in stammdaten.REGION_CODES.items()}
    alle = [c for codes in je.values() for c in codes] + stammdaten.OHNE_REGION.split()
    assert len(alle) == len(set(alle)) == 249 and set(alle) == set(stammdaten.ISIN_LAND)
    assert {r: len(c) for r, c in je.items()} == {"Europa": 53, "Nordamerika": 5, "Lateinamerika": 50, "Asien": 49, "Afrika": 58,
                                                   "Ozeanien": 28}
    assert set(je) | {"Welt", "Schwellenländer"} == set(stammdaten.REGIONEN)
    for r, codes in je.items():
        assert {stammdaten.region(stammdaten.ISIN_LAND[c]) for c in codes} == {r}
    assert [stammdaten.region(stammdaten.ISIN_LAND[c]) for c in stammdaten.OHNE_REGION.split()] == [None] * 6


@pytest.mark.parametrize("land,region", [
    ("Türkei", "Europa"), ("Russland", "Europa"), ("Zypern", "Europa"), ("Irland", "Europa"), ("Jersey", "Europa"),
    ("Israel", "Asien"), ("Saudi-Arabien", "Asien"), ("Mexiko", "Lateinamerika"), ("Jamaika", "Lateinamerika"),
    ("Kaimaninseln", "Lateinamerika"), ("Bermuda", "Nordamerika"),
    ("Welt", "Welt"), ("Schwellenländer", "Schwellenländer"), ("Europa", "Europa"), ("Nordamerika", "Nordamerika"),
    (None, None), ("", None), ("Atlantis", None), ("DE", None), ("Antarktis", None)])
def test_region_grenzfaelle_fonds_und_freier_text(land, region):
    assert stammdaten.region(land) == region


def test_depot_antwort_nennt_die_region(tmp_path):
    from lotwise.ausgabe import depot_json
    from tests.muster.depot import leere_db, papier
    con = leere_db(tmp_path / "r.sqlite")
    for isin, land in (("ZZ00MUST0001", "Kanada"), ("ZZ00MUST0002", "Welt"), ("ZZ00MUST0003", "Mittelerde"), ("ZZ00MUST0004", None)):
        papier(con, isin, land=land)
    p = depot_json.daten(con, "x", "2024-12-30")["papiere"]
    assert [p[i]["region"] for i in sorted(p)] == ["Nordamerika", "Welt", None, None]
    con.close()


def test_anzeige_vorhandener_papiere_haengt_nicht_an_der_laenderliste(tmp_path, monkeypatch):
    """Gezeigt wird das Land, das beim Papier gespeichert ist, auch wenn die Kennung ein anderes nahelegt."""
    from lotwise.ausgabe import depot_json
    from tests.muster.depot import leere_db, papier
    con = leere_db(tmp_path / "l.sqlite")
    papier(con, "HK0000MUST01", land="China")
    papier(con, "US0000MUST02", land="Welt")
    zeige = lambda: {i: p["land"] for i, p in depot_json.daten(con, "x", "2024-12-30")["papiere"].items()}      # noqa: E731
    mit = zeige()
    monkeypatch.setattr(stammdaten, "ISIN_LAND", {})
    assert mit == zeige() == {"HK0000MUST01": "China", "US0000MUST02": "Welt"}
    con.close()

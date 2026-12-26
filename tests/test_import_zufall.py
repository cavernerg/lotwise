"""Zufallstest: kaputte Felder in jedem Format führen nie zu einem Fehler 500, sondern zu einer Zeile
`nicht_lesbar`/`uebersprungen` oder einem 4xx (buchen.Fehler). Erfundene Daten; Hypothesis variiert Zellen und Gesamtexport-Zeilen."""
import io
import json
import zipfile

from hypothesis import HealthCheck, given, settings, strategies as st

from lotwise import db
from lotwise.ausgabe import export_gesamt
from lotwise.einlesen import datei_gesamt, stapel
from lotwise.kern import buchen
from tests import test_einlesen_muster as em
from tests.muster import depot as m

KOEPFE = {
    "lotwise": "Datum;Art;ISIN;WKN;Stück;Einheit;Kurs;Währung;Devisenkurs;Betrag;Brutto;Gebühren;Steuern;Stückzinsen;Uhrzeit;Ex-Tag;"
               "Verhältnis;Gegenpapier;Unterart;Einstandsquelle;Datum von;Datum bis;Beleg erwartet;Depot;Notiz;Abweichung bestätigt",
    "pp": "Datum;Typ;Wert;Buchungswährung;Gebühren;Steuern;Stück;ISIN;WKN;Wertpapiername;Notiz",
    "wealthfolio": "date,symbol,activityType,subtype,status,quantity,unitPrice,currency,fee,tax,amount,accountName,comment",
}
TYPISCH = ["", "0", "-1", "1,5", "1.080", "12 34", "9" * 40, "1e5", "2026-03-02", "03/04/2026", "31.02.2026", "kauf", "verkauf",
           "split", "dividende", "gebuehr", "Kauf", "Verkauf", "Dividende", "Steuern", "BUY", "SELL", "SPLIT", "DIVIDEND", "TAX",
           "ZZ00NORD0002", "ZZ00NEUE0012", "ZZ99XXXX0001", "2 für 1", "0:0", "ja", "nein", "prozent", "USD", "EUR", "VOID",
           "[lotwise art=knockout offen stz=x]", "'=1+1", " ", "퟿", "Ä", ";", ",", "\"", "#"]
ZELLE = st.one_of(st.sampled_from(TYPISCH), st.text(max_size=12))


def _csv(kopf, zeilen, trenner):
    def q(x):
        return '"' + x.replace('"', '""') + '"' if any(ch in x for ch in (trenner, '"', "\n", "\r")) else x
    return (kopf + "\n" + "".join(trenner.join(q(x) for x in z) + "\n" for z in zeilen)).encode("utf-8", "surrogatepass")


def _durchlauf(con, roh):
    try:
        d = stapel.lesen(roh)
        v = stapel.vorschau(con, d, {})
        assert sum(v["summen"].values()) == len(v["zeilen"])
        wahl = [z["nr"] for z in v["zeilen"] if z["ergebnis"] in stapel.WAEHLBAR]
        if wahl:
            stapel.uebernehmen(con, d, auswahl=wahl, datenstand=v["datenstand"],
                               papiere={z["nr"]: z["vorschlaege"] for z in v["zeilen"] if z.get("vorschlaege")})
    except buchen.Fehler:
        pass
    assert not con.in_transaction


@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
@given(format=st.sampled_from(sorted(KOEPFE)), zeilen=st.lists(st.lists(ZELLE, min_size=8, max_size=28), min_size=1, max_size=6))
def test_kaputte_zellen_nie_500(tmp_path_factory, format, zeilen):
    con = em.leer(tmp_path_factory.mktemp("z") / "d.sqlite")
    try:
        kopf = KOEPFE[format]
        trenner = "," if format == "wealthfolio" else ";"
        _durchlauf(con, _csv(kopf, zeilen, trenner))
    finally:
        con.close()


def _export():
    c = m.bauen(":memory:")
    roh = b"".join(export_gesamt.strom(c))
    c.close()
    return roh


EXPORT = None
WERTE = st.one_of(st.none(), st.booleans(), st.integers(min_value=-2**70, max_value=2**70), st.floats(allow_nan=True),
                  st.text(max_size=8), st.lists(st.integers(), max_size=2), st.sampled_from(["2026-13-01", "../x", "\ud800", "{}"]))


@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
@given(tabelle=st.sampled_from(["buchung", "papier", "dokument", "einstellung", "depot", "kurs", "pruefpunkt", "korrektur"]),
       spalte=st.integers(min_value=0, max_value=40), wert=WERTE)
def test_veraenderter_gesamtexport_nie_500(tmp_path_factory, tabelle, spalte, wert):
    global EXPORT
    EXPORT = EXPORT or _export()
    z = zipfile.ZipFile(io.BytesIO(EXPORT))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as neu:
        for name in z.namelist():
            inhalt = z.read(name)
            if name == f"{tabelle}.jsonl":
                zeilen = inhalt.decode().splitlines()
                if len(zeilen) > 1:
                    x = json.loads(zeilen[1])
                    x[spalte % len(x)] = wert
                    zeilen[1] = json.dumps(x)
                inhalt = ("\n".join(zeilen) + "\n").encode("utf-8", "surrogatepass")
            neu.writestr(name, inhalt)
    con = db.oeffnen(tmp_path_factory.mktemp("g") / "d.sqlite")
    try:
        datei_gesamt.einspielen(con, b.getvalue())
    except buchen.Fehler:
        assert datei_gesamt.leer(con)
    finally:
        assert not con.in_transaction
        con.close()

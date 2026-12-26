"""Hilfen für die Einlese-Tests: erfundene Extrakte in der Form der Leser und ein Ersatzleser.

PDFs laufen durch den Kindprozess (rund 2 s je Datei); für die vielen Abläufe reicht der Extrakt. Eine Ersatzdatei
ist `%PDF-` plus JSON; `lesen` gibt sie so zurück, wie `kind.im_kind("lesen", …)` es täte. Alle Werte erfunden."""
import json

from lotwise import db
from tests.muster import depot as muster

KOPF = b"%PDF-1.4\n%muster\n"
ISIN = {"nord": "ZZ00NORD0002", "welt": "ZZ00WELT0001", "kran": "ZZ00KRAN0005", "pola": "ZZ00POLA0004"}


def _extrakt(belegart, leser, **mehr):
    e = {"format": 1, "leser": leser, "leser_version": "test", "layout": "C-test", "textweg": "normal", "technik": "C",
         "erzeuger": "XEP 4.28.759", "belegart": belegart, "depot_kennung": "01", "belegdatum": None,
         "schluessel": {"belegnummer": None, "ordernummer": None, "teilbelege": []}, "vorgaenge": [], "bestand": [],
         "konto_umsaetze": [], "proben": [], "fehlend": [], "unbekannte_zeilen": [], "urteil": "sicher", "gruende": []}
    e.update(mehr)
    return e


def voll(depot):
    """Endung "01" -> erfundene volle Depotnummer; eine volle Nummer bleibt."""
    return depot if depot is None or len(depot) > 2 else f"999 9999999 {depot}"


def endung(depot):
    return None if depot is None else depot[-2:]


def _de(x):
    return f"{x:.2f}"


def abrechnung(art="kauf", isin=ISIN["nord"], datum="2026-03-13", stueck="40", kurs="25.50", gebuehren=("9.90",),
               steuern=(), beleg="1000001", depot="01", konto="9999999 01", zeit="09:15:00", kurswert=None,
               zusammenfassung=False, teile=(), ordernummer=None, urteil="sicher", gruende=(), proben_ok=True, **mehr):
    """Wertpapierabrechnung in EUR; teile = [(belegnr, stueck, kurswert)] bei Zusammenfassung."""
    from decimal import Decimal as D
    kw = D(kurswert) if kurswert else (D(stueck) * D(kurs)).quantize(D("0.01"))
    zugang = art == "kauf"
    vz = 1 if zugang else -1
    betraege = [{"rolle": "kurswert", "text": "Kurswert", "betrag": _de(kw), "waehrung": "EUR"}]
    betraege += [{"rolle": "gebuehr", "text": "Provision", "betrag": _de(vz * D(g)), "waehrung": "EUR"} for g in gebuehren]
    betraege += [{"rolle": "steuer", "text": "Kapitalertragsteuer", "betrag": _de(vz * D(s)), "waehrung": "EUR"} for s in steuern]
    end = sum(D(b["betrag"]) for b in betraege)
    v = {"art": art, "unterart": None, "zusammenfassung": zusammenfassung, "fundstellen": {"isin": {"seite": 1, "zeile": 11}},
         "name": "MUSTER AG", "wkn": "ZZ0001", "stueck": stueck, "isin": isin, "kurs": kurs, "einheit": "stueck",
         "nominal_waehrung": None, "mischkurs": zusammenfassung, "kurs_waehrung": "EUR", "datum": datum, "zeit": zeit,
         "buchungskonto": konto, "valuta": datum, "kurswert": _de(kw), "kurswert_waehrung": "EUR", "endbetrag": _de(end),
         "endbetrag_waehrung": "EUR", "endbetrag_eur": _de(end), "richtung": "belastung" if zugang else "gutschrift",
         "devisenkurs": None, "devisenkurs_paar": None, "betraege": betraege, "waehrung_fw": None, "betrag_fw_brutto": None,
         "betrag_fw_netto": None, "fx_quelle": None,
         "teilausfuehrungen": [{"beleg": b, "stueck": s, "kurswert": k, "zeit": zeit, "kurs": kurs, "betrag_eur": k} for b, s, k in teile], "teil_summe": None}
    v.update(mehr)
    s = {"belegnummer": None if zusammenfassung else beleg, "ordernummer": ordernummer if zusammenfassung else None,
         "teilbelege": [t[0] for t in teile]}
    return _extrakt("wertpapierabrechnung", "db.abrechnung", depot_kennung=endung(depot), depot_nummer=voll(depot), belegdatum=datum, schluessel=s, vorgaenge=[v],
                    proben=[{"name": "endbetrag", "soll": _de(end), "ist": _de(end), "ok": proben_ok}],
                    urteil=urteil, gruende=list(gruende))


def ertrag(art="dividende", isin=ISIN["nord"], zahltag="2026-05-24", ex_tag="2026-05-20", stueck="100", brutto="70.00",
           steuern="18.46", netto=None, storno=False, depot="00", buchung=None, belegdatum=None, **mehr):
    from decimal import Decimal as D
    netto = netto or _de(D(brutto) - D(steuern))
    buchung = buchung or ("belastung" if storno or art == "vorabpauschale" else "gutschrift")
    v = {"art": art, "storno": storno, "fundstellen": {}, "mandat": False, "corp_id": None, "stueck": stueck, "wkn": "ZZ0002",
         "isin": isin, "einheit": "stueck", "nominal_waehrung": None, "name": "MUSTER AG", "je_stueck": None,
         "zahlbar": zahltag, "ex_tag": ex_tag, "valuta": zahltag, "zahltag": zahltag, "buchung": buchung,
         "brutto": brutto, "brutto_waehrung": "EUR", "brutto_eur": brutto, "quellensteuer_eur": None, "kest_eur": steuern,
         "soli_eur": None, "kist_eur": None, "spesen_eur": None, "netto": netto, "netto_waehrung": "EUR", "netto_eur": netto,
         "waehrung_fw": None, "betrag_fw_brutto": None, "betrag_fw_netto": None, "fx_quelle": None, "devisenkurs": None,
         "buchungskonto": "9999999 00", "konto_betrag": netto}
    v.update(mehr)
    sk = "|".join([endung(depot), isin, art, zahltag, stueck, brutto, netto, "1" if storno else "0"])
    return _extrakt(art, "db.ertrag", depot_kennung=endung(depot), depot_nummer=voll(depot), belegdatum=belegdatum or zahltag, vorgaenge=[v],
                    schluessel={"belegnummer": None, "ordernummer": None, "teilbelege": [], "ertrag": sk})


def umsatz(buchungstag, betrag, kategorie, position=1, valuta=None, belegnummer=None, stueck=None, isin=None, wkn=None,
           depot=None, vorgang=None, vorschlag=None, name=None):
    u = {"position": position, "quelle": {"seite": 1, "zeile": 10 + position}, "buchungstag": buchungstag,
         "valuta": valuta or buchungstag, "betrag": betrag, "waehrung": "EUR", "vorgang": vorgang or kategorie.upper(),
         "kategorie": kategorie, "text": f"{kategorie} text", "name": name, "stueck": stueck, "wkn": wkn, "isin": isin,
         "belegnummer": belegnummer, "depot": endung(depot), "depot_nummer": voll(depot)}
    if vorschlag:
        u["vorschlag"] = vorschlag
    return u


def kontoauszug(umsaetze, konto="9999999 03", von="2026-03-01", bis="2026-03-31", nummer="3"):
    for i, u in enumerate(umsaetze, 1):
        u["position"] = i
    auszug = {"konto": konto, "waehrung": "EUR", "nummer": nummer, "von": von, "bis": bis, "saldo_alt": "0.00",
              "saldo_alt_datum": von, "saldo_neu": _de(sum(float(u["betrag"]) for u in umsaetze)), "seiten": 1}
    return _extrakt("kontoauszug", "db.kontoauszug", depot_kennung=None, belegdatum=bis, konto_umsaetze=umsaetze, auszug=auszug,
                    schluessel={"belegnummer": None, "ordernummer": None, "teilbelege": [],
                                "kontoauszug": f"{konto}|EUR|{von}|{bis}|{nummer}"})


def position(isin, stueck, depot="01", marktwert="100.00", zeile=None):
    return {"zeile": zeile, "depot": endung(depot), "depot_nummer": voll(depot), "stichtag": None, "stueck": stueck,
            "einheit": "stueck", "kurs": "1.00", "waehrung": "EUR", "devisenkurs": None, "marktwert": marktwert, "anteil": None,
            "isin": isin, "wkn": "ZZ0003", "name": "MUSTER AG", "datum_letzte_buchung": None, "sitz_emittent": None,
            "lagerstelle": None, "risikoklasse": None, "stueckzinsen": None, "quelle": {"seite": 2, "zeile": 5}}


def bestandsbericht(positionen, stichtag="2026-09-30", art="kundenreporting"):
    depots = sorted({p["depot_nummer"] for p in positionen}) or [voll("01")]
    for i, p in enumerate(positionen, 1):
        p["zeile"], p["stichtag"] = i, stichtag
    summen = [{"depot": endung(d), "depot_nummer": d, "stichtag": stichtag, "gesamtsumme": "0.00", "quelle": None}
              for d in depots]
    return _extrakt(art, "db.bestand", depot_kennung=endung(depots[0]) if len(depots) == 1 else None, belegdatum=stichtag,
                    bestand=positionen, summen=summen,
                    schluessel={"belegnummer": None, "ordernummer": None, "teilbelege": [],
                                **({"bestand": f"{endung(depots[0])}|{stichtag}|{art}"} if len(depots) == 1 else {})})


def datei(extrakt=None, belegart=None, zustand="gelesen", grund=None, salz=""):
    """Ersatz-PDF: KOPF + JSON. salz ändert die Bytes (neu gespeicherte Fassung) ohne den Inhalt."""
    inhalt = {"zustand": zustand, "grund": grund, "belegart": belegart or (extrakt or {}).get("belegart"), "technik": "C",
              "textweg": "normal", "seiten": 1, "extrakt": extrakt, "rechtecke": {"1/11": [10.0, 20.0, 30.0, 40.0]}}
    return KOPF + json.dumps(inhalt, sort_keys=True).encode() + salz.encode()


def lesen(daten: bytes) -> dict:
    """Ersatz für kind.im_kind('lesen', daten)."""
    assert daten.startswith(KOPF)
    rest = daten[len(KOPF):]
    return json.loads(rest[:rest.rindex(b"}") + 1])


def leer(pfad, papiere=("nord", "welt", "kran"), depot=True):
    """Leere Datenbank mit Depot 'eigen' (volle Nummern auf 00 und 01) und den genannten Papieren."""
    con = muster.leere_db(pfad) if depot else db.oeffnen(pfad)
    for p in papiere:
        muster.papier(con, ISIN[p], p.capitalize())
    return con


NUMMERN = '["999999999900","999999999901"]'


def nummern_eintragen(con, depot="eigen"):
    """Volle Depotnummern der Muster-PDFs (das Musterdepot hat sie schon; für andere Depots in Tests)."""
    con.execute("UPDATE depot SET bank_nummern = ? WHERE id = ?", (NUMMERN, depot))


def zahl(con, sql, *args):
    return con.execute(sql, args).fetchone()[0]


def test_ersatzleser_gibt_extrakt_zurueck():
    e = abrechnung()
    assert lesen(datei(e))["extrakt"] == e
    assert datei(e) != datei(e, salz=" ")
    assert lesen(datei(e, salz=" "))["extrakt"] == e


def test_abrechnung_geht_auf():
    v = abrechnung(gebuehren=("9.90", "0.61"))["vorgaenge"][0]
    assert v["endbetrag"] == "1030.51"
    v = abrechnung(art="verkauf", gebuehren=("9.90",), steuern=("10.00",))["vorgaenge"][0]
    assert v["endbetrag"] == "1000.10"

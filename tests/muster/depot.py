"""ERFUNDENES Musterdepot „Erika Mustermann“ als Buchungsliste, dazu kleine Bauhilfen für Tests.
Fantasiepapiere (ISIN beginnt mit ZZ), Werte ausgedacht, deterministisch. Von allen Aufgaben benutzt."""
import json

from lotwise import db

ROHSPALTEN = ("stapel_id", "papier_id", "art", "unterart", "datum", "zeit", "ex_tag", "datum_von", "datum_bis", "stueck_e6", "kurs",
              "kurs_waehrung", "devisenkurs", "brutto_ct", "gebuehren_ct", "steuern_ct", "netto_ct", "einstand_quelle",
              "herkunft", "verh_z", "verh_n", "gegen_papier_id", "gehoert_zu", "storno_von", "ersetzt_durch", "quelle",
              "aktiv", "notiz", "einheit", "beleg_erwartet", "betrag_fw_brutto", "betrag_fw_netto", "waehrung_fw", "fx_quelle")
ZUGANG = {"kauf", "einlieferung", "wahldividende", "bezug", "abspaltung"}
ABGANG = {"verkauf", "rueckgabe", "rueckzahlung", "knockout", "auslieferung"}


def leere_db(pfad, depot="eigen"):
    con = db.oeffnen(pfad)
    # volle Depotnummern wie in den Muster-PDFs (tests/muster/pdf.py: Filiale 999, Depot 9999999, Endungen 00 und 01)
    con.execute("INSERT INTO depot(id,name,bank_nummern) VALUES (?,?,'[\"999999999900\",\"999999999901\"]')", (depot, "Eigenes Depot"))
    from lotwise.einlesen.nachpruefung import REGELN_FASSUNG   # mit den heutigen Regeln gebaut: keine Neuprüfung nötig
    con.execute("INSERT OR REPLACE INTO einstellung(schluessel, wert) VALUES ('regeln_fassung', ?)", (str(REGELN_FASSUNG),))
    return con


def papier(con, isin, name=None, waehrung="EUR", pid=None, **felder):
    felder.setdefault("kursquelle", "hand")
    spalten = ["isin", "name", "waehrung", *felder]
    werte = [isin, name or isin, waehrung, *felder.values()]
    if pid is not None:
        spalten.insert(0, "id"); werte.insert(0, pid)
    return con.execute(f"INSERT INTO papier({','.join(spalten)}) VALUES ({','.join('?' * len(werte))})", werte).lastrowid


def roh(con, art, datum, papier_id=1, id=None, depot="eigen", **f):
    """Buchung direkt in die Tabelle (ohne Prüfung), Zahlen schon in Cent/Millionstel. Sinnvolle Vorgaben je Art."""
    f.setdefault("quelle", "import")
    if art in ZUGANG:
        f.setdefault("einstand_quelle", "abrechnung" if art == "kauf" else "konto")
        f.setdefault("herkunft", art)
    if art in ABGANG - {"auslieferung"}:
        f.setdefault("brutto_ct", f.get("netto_ct", 0) + f.get("gebuehren_ct", 0) + f.get("steuern_ct", 0))
    if art not in ZUGANG | ABGANG | {"split", "kennungswechsel"}:
        f.setdefault("brutto_ct", f.get("netto_ct"))
    werte = {"papier_id": papier_id, "art": art, "datum": datum, **f}
    unbekannt = set(werte) - set(ROHSPALTEN)
    assert not unbekannt, unbekannt
    spalten = ["depot_id", *werte] + (["id"] if id is not None else [])
    args = [depot, *werte.values()] + ([id] if id is not None else [])
    return con.execute(f"INSERT INTO buchung({','.join(spalten)}) VALUES ({','.join('?' * len(args))})", args).lastrowid


def dokument(con, nr, fassung_von=None, schluessel=(), daten="{}"):
    con.execute("INSERT INTO dokument(id,sha256,dateiname,pfad,quelle,fassung_von,zustand) VALUES (?,?,?,?, 'upload',?,'gelesen')",
                (nr, f"{nr:064x}", f"beleg-{nr}.pdf", f"belege/{nr:064x}", fassung_von))
    con.execute("INSERT INTO extrakt(id,dokument_id,parser,parser_version,daten) VALUES (?,?, 'muster','1',?)", (nr, nr, daten))
    for s in schluessel:
        con.execute("INSERT INTO beleg_schluessel(schluessel,dokument_id) VALUES (?,?)", (s, nr))
    return nr


def gelesen(b):
    """Das Extrakt zum Beleg der Buchung b, wie der Leser es bei einem eingelesenen Beleg hinterlässt: der Vorgang mit Betrag und Stück,
    die Rechenprobe aufgegangen. Erst damit weiß der Server zur Buchung, dass sie nachgerechnet ist (`probe`)."""
    if b.get("netto") is None:
        return "{}"
    betrag, abrechnung = f"{abs(b['netto']):.2f}", b["art"] in ("kauf", "verkauf")
    vorgang = {"art": b["art"], "isin": b.get("isin"), "datum": b["datum"], "stueck": None if b.get("stueck") is None else str(b["stueck"]),
               ("endbetrag_eur" if abrechnung else "netto_eur"): betrag}
    return json.dumps({"format": 1, "belegart": "wertpapierabrechnung" if abrechnung else b["art"], "vorgaenge": [vorgang], "fehlend": [],
                       "proben": [{"name": "endbetrag", "soll": betrag, "ist": betrag, "differenz": "0.00", "ok": True}]})


def bezug(con, buchung_id, dokument_id, rolle="haupt", position=None):
    con.execute("INSERT INTO beleg_bezug(buchung_id,dokument_id,extrakt_id,position,rolle) VALUES (?,?,?,?,?)",
                (buchung_id, dokument_id, dokument_id, position, rolle))
    con.execute("UPDATE beleg_schluessel SET buchung_id=? WHERE dokument_id=?", (buchung_id, dokument_id))


def kein_kurs(papier_id, datum):
    return None


# ---------------------------------------------------------------------------------------------------------------
# Das Musterdepot. Fantasiepapiere mit ISIN ab ZZ, Buchungen in API-Form.
# "ref" benennt eine Buchung, "@name" verweist darauf (storno_von, gehoert_zu). beleg=True: Import mit Dokument.

STAND = "2026-12-15"
DEPOT = "eigen"

PAPIERE = [
    dict(isin="ZZ00WELT0001", name="Weltaktien ETF (Beispiel)", waehrung="EUR", art="ETF", anlageklasse="Aktienfonds", land="Welt"),
    dict(isin="ZZ00NORD0002", name="Nordlicht Energie AG", waehrung="EUR", art="Aktie", anlageklasse="Aktien", land="Deutschland"),
    dict(isin="ZZ00ALPG0003", name="Alpenglas Holding", waehrung="CHF", art="Aktie", anlageklasse="Aktien", land="Schweiz"),
    dict(isin="ZZ00POLA0004", name="Polarstern Software Inc.", waehrung="USD", art="Aktie", anlageklasse="Aktien", land="USA"),
    dict(isin="ZZ00KRAN0005", name="Kranich Logistik AG", waehrung="EUR", art="Aktie", anlageklasse="Aktien", land="Deutschland"),
    dict(isin="ZZ00MOEN0006", name="Möwe Netze AG", waehrung="EUR", art="Aktie", anlageklasse="Aktien", land="Deutschland"),
    dict(isin="ZZ00KUPF0007", name="Kupferberg 2,5 % Anleihe 2016/2030", waehrung="EUR", art="Anleihe", anlageklasse="Renten", land="Deutschland"),
    dict(isin="ZZ00STRN0008", name="Sternwarte Bau AG", waehrung="EUR", art="Aktie", anlageklasse="Aktien", land="Deutschland"),
    dict(isin="ZZ00LIND0009", name="Lindenhof Immobilien AG", waehrung="EUR", art="Aktie", anlageklasse="Immobilien", land="Deutschland"),
    dict(isin="ZZ00MUST0010", name="Turbo Long Muster-Index (Knock-out)", waehrung="EUR", art="Zertifikat", anlageklasse="Derivate", land="Deutschland"),
    dict(isin="ZZ00HAFN0011", name="Hafen Kapital Fonds (thesaurierend)", waehrung="EUR", art="Fonds", anlageklasse="Mischfonds", land="Luxemburg"),
    dict(isin="ZZ00INDX0099", name="Muster-Weltindex", waehrung="EUR", art="Index", anlageklasse="Index", land="Welt", ist_index=1),
]
KENNUNGEN = [("ZZ00STRNBR08", "anrecht", "ZZ00STRN0008")]   # Bezugsrecht -> Stammpapier
FX = {"USD": (0.90, 0.06), "CHF": (0.95, 0.05)}             # EUR je Einheit: Mitte, Ausschlag
# Kurs heutiger Stückelung in EUR: Ankerpunkte (Datum, Wert), dazwischen geometrisch mit leichter Welle
ANKER = {
    "ZZ00WELT0001": [("2016-01-08", 40), ("2018-09-28", 52), ("2020-03-20", 41), ("2021-12-30", 72), ("2022-10-12", 60), ("2026-12-15", 98)],
    "ZZ00NORD0002": [("2016-01-08", 9), ("2019-06-28", 12), ("2022-09-29", 9.5), ("2026-12-15", 15.5)],
    "ZZ00ALPG0003": [("2016-01-08", 105), ("2020-03-20", 88), ("2023-07-31", 152), ("2026-12-15", 141)],
    "ZZ00POLA0004": [("2016-01-08", 12), ("2020-02-19", 30), ("2022-11-03", 18), ("2026-12-15", 55)],
    "ZZ00KRAN0005": [("2016-01-08", 9.5), ("2021-04-16", 15), ("2023-03-01", 11), ("2026-12-15", 13)],
    "ZZ00MOEN0006": [("2021-04-19", 14.2), ("2024-01-02", 17), ("2026-12-15", 21)],
    "ZZ00KUPF0007": [("2016-01-08", 1.00), ("2022-10-03", 0.94), ("2026-12-15", 0.995)],
    "ZZ00STRN0008": [("2016-01-08", 28), ("2020-11-20", 33), ("2026-12-15", 38)],
    "ZZ00LIND0009": [("2016-01-15", 21), ("2021-06-01", 27), ("2026-12-15", 24)],
    "ZZ00MUST0010": [("2024-01-05", 1.1), ("2024-11-12", 0.4)],
    "ZZ00HAFN0011": [("2016-01-08", 50), ("2026-12-15", 74)],
    "ZZ00INDX0099": [("2016-01-08", 1000), ("2020-03-20", 900), ("2026-12-15", 1900)],
}


def _jahre(von, bis):
    return range(von, bis + 1)


def _buchungen():
    B = []
    k = lambda **f: B.append(dict(art="kauf", beleg=True, **f))
    # Weltaktien: Käufe über Jahre, zwei Teilverkäufe, Handkäufe ohne Beleg, Ausschüttungen
    k(isin="ZZ00WELT0001", datum="2016-02-10", zeit="10:12:00", stueck=40, kurs=41.2, kurs_waehrung="EUR", brutto=1648.0, gebuehren=9.9, netto=1657.9)
    k(isin="ZZ00WELT0001", datum="2017-03-15", zeit="11:30:00", stueck=30, kurs=45.1, kurs_waehrung="EUR", brutto=1353.0, gebuehren=9.9, netto=1362.9)
    k(isin="ZZ00WELT0001", datum="2018-11-20", zeit="09:05:00", stueck=25, kurs=49.8, kurs_waehrung="EUR", brutto=1245.0, gebuehren=9.9, netto=1254.9)
    B.append(dict(art="kauf", isin="ZZ00WELT0001", datum="2020-03-23", stueck=60, netto=2480.0, quelle="hand", notiz="Nachkauf im Tief"))
    k(isin="ZZ00WELT0001", datum="2021-06-14", zeit="14:44:00", stueck=20, kurs=66.5, kurs_waehrung="EUR", brutto=1330.0, gebuehren=9.9, netto=1339.9)
    B.append(dict(art="verkauf", beleg=True, isin="ZZ00WELT0001", datum="2022-05-10", zeit="16:02:00", stueck=50, kurs=64.0, kurs_waehrung="EUR",
                  brutto=3200.0, gebuehren=12.5, steuern=211.4, netto=2976.1))
    k(isin="ZZ00WELT0001", datum="2023-09-05", zeit="10:00:00", stueck=35, kurs=71.3, kurs_waehrung="EUR", brutto=2495.5, gebuehren=9.9, netto=2505.4)
    B.append(dict(art="verkauf", beleg=True, isin="ZZ00WELT0001", datum="2025-01-20", zeit="12:20:00", stueck=30, kurs=85.0, kurs_waehrung="EUR",
                  brutto=2550.0, gebuehren=12.5, steuern=301.25, netto=2236.25))
    B.append(dict(art="kauf", isin="ZZ00WELT0001", datum="2026-04-07", stueck=12, netto=1068.0, quelle="hand"))
    # Nordlicht: Kauf ohne Abrechnung (Altbestand), Wahldividende, Split 2:1, Teilverkauf, Hand-Dividende ohne Beleg
    B.append(dict(art="kauf", isin="ZZ00NORD0002", datum="2016-05-12", stueck=100, netto=1812.0, quelle="altbestand",
                  einstand_quelle="steuer", beleg_erwartet=False, notiz="Anschaffungskosten aus den Steuerunterlagen"))
    k(isin="ZZ00NORD0002", datum="2018-07-02", zeit="09:40:00", stueck=50, kurs=21.9, kurs_waehrung="EUR", brutto=1095.0, gebuehren=9.9, netto=1104.9)
    B.append(dict(art="wahldividende", beleg=True, isin="ZZ00NORD0002", gegen_isin="ZZ00NORD0002", datum="2019-06-20", ex_tag="2019-05-24",
                  stueck=4, netto=88.0, einstand_quelle="rechnerisch", notiz="Aktien statt Bardividende"))
    B.append(dict(art="split", beleg=True, isin="ZZ00NORD0002", datum="2021-07-01", verh_z=2, verh_n=1))
    k(isin="ZZ00NORD0002", datum="2022-10-03", zeit="15:10:00", stueck=80, kurs=9.6, kurs_waehrung="EUR", brutto=768.0, gebuehren=9.9, netto=777.9)
    B.append(dict(art="verkauf", beleg=True, isin="ZZ00NORD0002", datum="2024-03-12", zeit="10:31:00", stueck=120, kurs=12.4, kurs_waehrung="EUR",
                  brutto=1488.0, gebuehren=9.9, steuern=48.3, netto=1429.8))
    # Alpenglas in CHF: Beträge in Belegwährung und Devisenkurs
    k(isin="ZZ00ALPG0003", datum="2017-04-03", zeit="10:05:00", stueck=20, kurs=120.0, kurs_waehrung="CHF", devisenkurs=1.0700, brutto=2242.99,
      gebuehren=12.9, netto=2255.89, betrag_fw_brutto=2400.0, betrag_fw_netto=2413.8, waehrung_fw="CHF", fx_quelle="beleg")
    k(isin="ZZ00ALPG0003", datum="2020-03-20", zeit="13:15:00", stueck=15, kurs=96.0, kurs_waehrung="CHF", devisenkurs=1.0580, brutto=1361.06,
      gebuehren=12.9, netto=1373.96, betrag_fw_brutto=1440.0, betrag_fw_netto=1453.65, waehrung_fw="CHF", fx_quelle="beleg")
    B.append(dict(art="verkauf", beleg=True, isin="ZZ00ALPG0003", datum="2023-08-01", zeit="11:11:00", stueck=10, kurs=158.0, kurs_waehrung="CHF",
                  devisenkurs=0.9620, brutto=1642.41, gebuehren=12.9, steuern=95.5, netto=1534.01, betrag_fw_brutto=1580.0,
                  betrag_fw_netto=1475.72, waehrung_fw="CHF", fx_quelle="beleg"))
    # Polarstern in USD: Split 4:1, Verkauf morgens und Kauf nachmittags am selben Tag
    k(isin="ZZ00POLA0004", datum="2016-09-01", zeit="16:30:00", stueck=10, kurs=60.0, kurs_waehrung="USD", devisenkurs=1.1150, brutto=538.12,
      gebuehren=14.9, netto=553.02, betrag_fw_brutto=600.0, waehrung_fw="USD", fx_quelle="beleg")
    k(isin="ZZ00POLA0004", datum="2019-01-15", zeit="17:05:00", stueck=10, kurs=96.0, kurs_waehrung="USD", devisenkurs=1.1400, brutto=842.11,
      gebuehren=14.9, netto=857.01, betrag_fw_brutto=960.0, waehrung_fw="USD", fx_quelle="beleg")
    B.append(dict(art="split", beleg=True, isin="ZZ00POLA0004", datum="2022-06-21", verh_z=4, verh_n=1))
    B.append(dict(art="verkauf", beleg=True, isin="ZZ00POLA0004", datum="2024-11-05", zeit="15:45:00", stueck=40, kurs=44.0, kurs_waehrung="USD",
                  devisenkurs=1.0900, brutto=1614.68, gebuehren=14.9, steuern=210.0, netto=1389.78))
    B.append(dict(art="verkauf", beleg=True, isin="ZZ00POLA0004", datum="2025-06-02", zeit="10:05:00", stueck=20, kurs=52.0, kurs_waehrung="USD",
                  devisenkurs=1.1350, brutto=916.3, gebuehren=14.9, steuern=120.0, netto=781.4))
    k(isin="ZZ00POLA0004", datum="2025-06-02", zeit="15:30:00", stueck=10, kurs=51.0, kurs_waehrung="USD", devisenkurs=1.1350, brutto=449.34,
      gebuehren=14.9, netto=464.24)
    # Kranich mit Abspaltung der Möwe Netze (Wertübertrag, Steuer am Ertrag der Mutter)
    k(isin="ZZ00KRAN0005", datum="2016-11-08", zeit="09:30:00", stueck=200, kurs=9.6, kurs_waehrung="EUR", brutto=1920.0, gebuehren=9.9, netto=1929.9)
    k(isin="ZZ00KRAN0005", datum="2019-09-10", zeit="10:45:00", stueck=100, kurs=12.9, kurs_waehrung="EUR", brutto=1290.0, gebuehren=9.9, netto=1299.9)
    B.append(dict(art="abspaltung", beleg=True, isin="ZZ00MOEN0006", gegen_isin="ZZ00KRAN0005", datum="2021-04-19", stueck=30, netto=426.0,
                  steuern=112.35, einstand_quelle="konto", notiz="1 Möwe je 10 Kranich"))
    B.append(dict(art="verkauf", beleg=True, isin="ZZ00KRAN0005", datum="2023-02-14", zeit="14:00:00", stueck=150, kurs=11.2, kurs_waehrung="EUR",
                  brutto=1680.0, gebuehren=9.9, steuern=0, netto=1670.1))
    k(isin="ZZ00MOEN0006", datum="2022-05-05", zeit="12:00:00", stueck=20, kurs=15.5, kurs_waehrung="EUR", brutto=310.0, gebuehren=9.9, netto=319.9)
    # Kupferberg-Anleihe in Prozent: Anfangsbestand zum Nennwert, Zukauf, Kupons
    B.append(dict(art="einlieferung", isin="ZZ00KUPF0007", datum="2016-01-04", stueck=10000, netto=10000.0, einstand_quelle="nennwert",
                  einheit="prozent", quelle="altbestand", beleg_erwartet=False, datum_bis="2016-02-10",
                  notiz="Bestand vor Beginn der Unterlagen, Einstand = Nennwert angenommen"))
    k(isin="ZZ00KUPF0007", datum="2019-04-01", zeit="10:00:00", stueck=5000, kurs=101.5, kurs_waehrung="EUR", einheit="prozent",
      brutto=5075.0, gebuehren=12.5, netto=5087.5)
    # Sternwarte: Bezugsrechte teils verkauft, Rest ausgeübt, Zukauf fließt in den Einstand
    k(isin="ZZ00STRN0008", datum="2018-02-20", zeit="11:00:00", stueck=60, kurs=30.0, kurs_waehrung="EUR", brutto=1800.0, gebuehren=9.9, netto=1809.9)
    B.append(dict(art="bezugsrecht", beleg=True, isin="ZZ00STRNBR08", datum="2020-11-24", unterart="verkauf", brutto=42.4, steuern=11.2, netto=31.2))
    B.append(dict(ref="bezug", art="bezug", beleg=True, isin="ZZ00STRN0008", datum="2020-12-03", stueck=6, netto=150.0, einstand_quelle="konto"))
    B.append(dict(art="bezugsrecht", beleg=True, isin="ZZ00STRNBR08", datum="2020-12-01", unterart="kauf", netto=-7.4, gehoert_zu="@bezug"))
    # Lindenhof: Eingang ohne Einstand vor dem ersten Kurs (bleibt offen), Kauf, Storno mit Neuabrechnung
    B.append(dict(art="einlieferung", isin="ZZ00LIND0009", datum="2016-01-04", stueck=50, einstand_quelle="marktwert", quelle="altbestand",
                  beleg_erwartet=False, datum_von="2015-10-01", datum_bis="2016-01-04", notiz="Eingangstag angenommen, Einstand unbekannt"))
    k(isin="ZZ00LIND0009", datum="2017-05-22", zeit="10:20:00", stueck=40, kurs=23.5, kurs_waehrung="EUR", brutto=940.0, gebuehren=9.9, netto=949.9)
    B.append(dict(ref="ldiv", art="dividende", beleg=True, isin="ZZ00LIND0009", datum="2021-06-10", ex_tag="2021-06-07", brutto=56.0, steuern=14.76, netto=41.24))
    B.append(dict(art="dividende", beleg=True, isin="ZZ00LIND0009", datum="2021-06-10", ex_tag="2021-06-07", brutto=-56.0, steuern=-14.76,
                  netto=-41.24, storno_von="@ldiv"))
    B.append(dict(art="dividende", beleg=True, isin="ZZ00LIND0009", datum="2021-06-10", ex_tag="2021-06-07", brutto=60.0, steuern=15.82, netto=44.18,
                  notiz="Neuabrechnung"))
    # Knock-out-Zertifikat
    k(isin="ZZ00MUST0010", datum="2024-02-01", zeit="09:15:00", stueck=1000, kurs=1.2, kurs_waehrung="EUR", brutto=1200.0, gebuehren=9.9, netto=1209.9)
    k(isin="ZZ00MUST0010", datum="2024-06-03", zeit="09:20:00", stueck=500, kurs=0.9, kurs_waehrung="EUR", brutto=450.0, gebuehren=9.9, netto=459.9)
    B.append(dict(art="knockout", beleg=True, isin="ZZ00MUST0010", datum="2024-11-14", stueck=1500, netto=3.0, notiz="Knock-out, Restwert"))
    # Hafen-Fonds thesaurierend
    k(isin="ZZ00HAFN0011", datum="2018-01-10", zeit="10:00:00", stueck=30, kurs=55.0, kurs_waehrung="EUR", brutto=1650.0, gebuehren=0, netto=1650.0)
    k(isin="ZZ00HAFN0011", datum="2021-01-11", zeit="10:00:00", stueck=20.5, kurs=61.0, kurs_waehrung="EUR", brutto=1250.5, gebuehren=0, netto=1250.5)
    # Erträge über die Jahre, Beträge aus dem Bestand am Ex-Tag (siehe _ertraege), Konto-Posten
    for j in _jahre(2020, 2026):
        B.append(dict(art="gebuehr", beleg=True, datum=f"{j}-12-31" if j < 2026 else "2026-06-30", unterart="depotentgelt", netto=-45.0))
    B.append(dict(art="steuer", beleg=True, datum="2023-03-15", unterart="quellensteuer_erstattung", netto=12.34))
    B.append(dict(art="thesaurierung", beleg=True, isin="ZZ00HAFN0011", datum="2024-01-02", brutto=0, steuern=3.1, netto=-3.1))
    B.append(dict(art="dividende", isin="ZZ00NORD0002", datum="2026-05-20", netto=80.0, quelle="hand", notiz="von Hand, Beleg kommt noch"))
    return B


# Erträge je Jahr: (isin, art, Monat-Tag Ex-Tag, Tage bis Zahltag, Betrag je Stück, Steuer-Satz)
ERTRAEGE = [("ZZ00WELT0001", "ausschuettung", "03-20", 7, 0.92, 0.18463), ("ZZ00NORD0002", "dividende", "05-24", 4, 0.70, 0.26375),
            ("ZZ00ALPG0003", "dividende", "04-14", 4, 2.60, 0.35), ("ZZ00KRAN0005", "dividende", "06-01", 3, 0.42, 0.26375),
            ("ZZ00STRN0008", "dividende", "05-08", 3, 1.10, 0.26375), ("ZZ00KUPF0007", "kupon", "03-15", 0, 0.025, 0.26375),
            ("ZZ00LIND0009", "dividende", "06-07", 3, 0.70, 0.26375), ("ZZ00HAFN0011", "vorabpauschale", "01-02", 0, 0.12, 1.0)]


def _ertraege(con, buchungen):
    """Erträge 2017-2026 nach dem Bestand am Ex-Tag (aus den schon gebuchten Käufen und Verkäufen); Lindenhof 2021 hat Storno."""
    from lotwise.kern.ableitung import bestand
    from lotwise.kern.buchen import papier_id as pid
    aus = []
    for isin, art, md, zahl, je, satz in ERTRAEGE:
        for j in _jahre(2017, 2026):
            ex = f"{j}-{md}"
            if (isin, j) in (("ZZ00LIND0009", 2021),) or ex > STAND:
                continue
            n = bestand(con, DEPOT, pid(con, isin), ex) / 10**6
            if not n:
                continue
            brutto = round(n * je, 2)
            if art == "vorabpauschale":
                st = round(n * je, 2)
                aus.append(dict(art=art, beleg=True, isin=isin, datum=ex, brutto=0, steuern=st, netto=-st))
                continue
            st = round(brutto * satz, 2)
            zahltag = _plus_tage(ex, zahl)
            aus.append(dict(art=art, beleg=True, isin=isin, datum=zahltag, ex_tag=ex, brutto=brutto, steuern=st, netto=round(brutto - st, 2)))
    return aus


def _plus_tage(tag, n):
    import datetime as dt
    return (dt.date.fromisoformat(tag) + dt.timedelta(n)).isoformat()


def _freitage(von="2016-01-08", bis=STAND):
    import datetime as dt
    d, b = dt.date.fromisoformat(von), dt.date.fromisoformat(bis)
    while d <= b:
        yield d.isoformat()
        d += dt.timedelta(7)
    yield bis


def _kurs_heute(isin, tag):
    """Erfundener Kurs heutiger Stückelung in EUR: geometrisch zwischen Ankern, dazu eine feste Welle."""
    import math, datetime as dt
    a = ANKER[isin]
    if tag < a[0][0] or tag > a[-1][0]:
        return None
    for (d0, v0), (d1, v1) in zip(a, a[1:]):
        if d0 <= tag <= d1:
            t = (dt.date.fromisoformat(tag) - dt.date.fromisoformat(d0)).days / max(1, (dt.date.fromisoformat(d1) - dt.date.fromisoformat(d0)).days)
            welle = 1 + 0.03 * math.sin(dt.date.fromisoformat(tag).toordinal() / 9.0) * math.sin(math.pi * t)
            return v0 * (v1 / v0) ** t * welle
    return a[-1][1]


def _fx(w, tag):
    import math, datetime as dt
    mitte, aus = FX[w]
    return round(mitte + aus * math.sin(dt.date.fromisoformat(tag).toordinal() / 200.0), 4)


def bauen(pfad=":memory:"):
    """Neue Datenbank mit dem ganzen Musterdepot: Papiere, Devisen- und Kursreihen (unbereinigt, Handelswährung, wöchentlich),
    Buchungen über buchen.anlegen (Importe mit erfundenem Dokument und Bezug). Gibt die Verbindung."""
    from lotwise.kern import buchen
    con = leere_db(pfad, DEPOT)
    con.execute("PRAGMA synchronous=OFF")   # nur beim Bauen: sonst wartet jede der gut 100 Buchungen auf die Platte
    ids = {p["isin"]: papier(con, kursquelle="yahoo" if p["isin"] != "ZZ00MUST0010" else "bank",
                             symbol=None if p["isin"] == "ZZ00MUST0010" else p["isin"][4:8] + ".MU", **p) for p in PAPIERE}
    for kennung, typ, ziel in KENNUNGEN:
        con.execute("INSERT INTO papier_kennung(kennung, typ, papier_id) VALUES (?,?,?)", (kennung, typ, ids[ziel]))
    for w in FX:
        con.executemany("INSERT INTO devisenkurs(waehrung, datum, kurs, quelle) VALUES (?,?,?, 'ezb')",
                        [(w, t, _fx(w, t)) for t in _freitage()])
    refs, nr = {}, [0]

    def buche(b):
        b = dict(b)
        ref, beleg = b.pop("ref", None), b.pop("beleg", False)
        for f in ("storno_von", "gehoert_zu"):
            if isinstance(b.get(f), str):
                b[f] = refs[b[f][1:]]
        bezuege = ()
        if beleg:
            nr[0] += 1
            dokument(con, nr[0], schluessel=[f"muster:{nr[0]}"], daten=gelesen(b))
            b.setdefault("quelle", "import")
            bezuege = [{"dokument_id": nr[0], "extrakt_id": nr[0]}]
        bid = buchen.anlegen(con, b, bezuege, kurs_eur=kurs_eur(con))
        if ref:
            refs[ref] = bid

    alle = _buchungen()   # je Papier in zeitlicher Folge; Verweise (@name) zeigen nur nach vorn
    for b in alle:
        buche(b)
    for b in sorted(_ertraege(con, alle), key=lambda b: b["datum"]):
        buche(b)
    # Kurse erst nach den Buchungen: so bleibt der Eingang ohne Kurs am Eingangstag offen, die Splits stehen schon fest
    zeilen, faktor = [], _faktoren(con)
    for p in PAPIERE:
        pid_, w, prozent = ids[p["isin"]], p["waehrung"], p["art"] == "Anleihe"
        for t in _freitage():
            k = _kurs_heute(p["isin"], t)
            if k is None:
                continue
            roh_ = k * faktor(pid_, t) / (_fx(w, t) if w != "EUR" else 1) * (100 if prozent else 1)
            zeilen.append((pid_, t, "yahoo" if p["isin"] != "ZZ00MUST0010" else "bank", round(roh_, 4), w, "ok"))
    con.executemany("INSERT INTO kurs(papier_id, datum, quelle, kurs, waehrung, status) VALUES (?,?,?,?,?,?)", zeilen)
    con.execute("PRAGMA synchronous=FULL")
    return con


def kurs_eur(con):
    """Einfache Kursfunktion fürs Musterdepot (Referenz, nicht die der App): letzter Kurs bis zum Tag, in EUR,
    auf heutige Stückelung bereinigt; Anleihen in Prozent je 1 Euro Nennwert."""
    faktor = _faktoren(con)
    art = dict(con.execute("SELECT id, art FROM papier").fetchall())
    waehrung = dict(con.execute("SELECT id, waehrung FROM papier").fetchall())

    def f(papier_id, datum):
        r = con.execute("SELECT datum, kurs FROM kurs WHERE papier_id = ? AND datum <= ? ORDER BY datum DESC LIMIT 1", (papier_id, datum)).fetchone()
        if r is None:
            return None
        k = r[1] / (100 if art[papier_id] == "Anleihe" else 1)
        w = waehrung[papier_id]
        if w != "EUR":
            x = con.execute("SELECT kurs FROM devisenkurs WHERE waehrung = ? AND datum <= ? ORDER BY datum DESC LIMIT 1", (w, r[0])).fetchone()
            k *= x[0]
        return k / faktor(papier_id, r[0])
    return f


def _faktoren(con):
    """Splitfaktor nach einem Tag aus den Split-Buchungen des Musterdepots (ohne Umtausch)."""
    splits = con.execute("SELECT papier_id, datum, verh_z, verh_n FROM buchung WHERE art = 'split' AND aktiv = 1").fetchall()

    def faktor(papier_id, tag):
        f = 1.0
        for p, d, z, n in splits:
            if p == papier_id and d > tag:
                f *= z / n
        return f
    return faktor

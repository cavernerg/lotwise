"""ERFUNDENE Kontoauszüge für die Kontobewegungen: PDFs (tests/muster/pdf.kontoauszug) durch den normalen Einleseweg.

    from tests.muster.kontobewegungen import einrichten
    erw = einrichten(con, belege_ordner)          # Erwartungswerte, siehe unten

Inhalt (alle Werte erfunden):
- Verrechnungskonto EUR (…03, Depot eigen) über zwei Jahre, Köpfe K1, K2, K2J, K3 und Techniken A, B, C gemischt: Ersteinlage,
  Überweisungen vom und zum eigenen Girokonto, Kauf mit Abrechnung, Depotentgelt, Abschluss, Devisen nach USD, zwei gleiche
  Umsätze an einem Tag, ein überlappender Zwischenauszug, eine Lücke mit Saldensprung (Mai 2025 fehlt), ein Nummernsprung ohne
  Saldensprung (Juli 2025 fehlt), ein Storno im Folgeauszug, ein Auszug über den Jahreswechsel ohne Jahreszeile, ein nicht
  sicher gelesener Auszug (März 2026), eine zweite Fassung mit gleichem und eine mit abweichendem Inhalt.
- USD-Konto (…04, Depot eigen) mit Devisen und einer Dividende (mit Ertragsbeleg).
- Girokonto (…05, ohne Depot) mit Gehalt, Miete und den Gegenbuchungen der Überweisungen; endet heute „ohne Wertpapierumsatz“.
- Ignoriertes Konto (…06) mit einem Depotentgelt; endet heute „Konto ignoriert“.
- Eine zweite Kaufabrechnung auf …03 ohne Kontozeile (absichtlich fehlend) und eine Einlieferung von Hand.

Rückgabe: {"konten": {endung: {"nummer", "waehrung", "depot", "zeilen", "anfang", "ende", "bereiche", "luecken"}},
"dokumente": {name: dokument_id}, "bewegungen": {endung: [(buchungstag, valuta, betrag_kw, saldo_kw, art)]},
"netto": {depot: {"gesamt", "2025", "2026"}} (Cent, Einzahlungen − Auszahlungen der Verrechnungskonten plus Einlieferung),
"fehlende_kontozeile": buchung_id, "einlieferung": buchung_id, "gegenparteien": [...], "texte": [...], "iban": {endung: …}}.
Beträge in Hundertstel der Kontowährung. gross=True: dazu 360 Auszüge mit zusammen rund 20.000 Zeilen auf drei weiteren
Konten (nur private Zeilen), Erwartung unter "gross"."""
import datetime as dt
from decimal import Decimal as D

from lotwise.einlesen import annahme, depots
from lotwise.lesen import kind
from tests.muster import depot as muster, pdf

KV = "Verwendungszweck/ Kundenreferenz"
INHABER = "Erika Mustermann"
ARBEITGEBER = "Zettelwerk Quorbach GmbH"           # erfundene Gegenparteien (dürfen bei „Beträge verbergen“ nie sichtbar sein)
VERMIETER = "Hausverwaltung Ulmenfried"
KONTEN = {"03": ("9999999 03", "EUR", "eigen"), "04": ("9999999 04", "USD", "eigen"), "05": ("9999999 05", "EUR", None),
          "06": ("9999999 06", "EUR", "ignoriert")}
ABR_ISIN, DIV_ISIN, EIN_ISIN = "ZZ0000000011", "ZZ0000000029", "ZZ00WERK0017"


def iban(nummer) -> str:
    """Erfundene deutsche IBAN zu einer Kontonummer, zur Laufzeit gerechnet (nie als fester Text im Repo)."""
    bban = "99999999" + "".join(ch for ch in nummer if ch.isdigit()).rjust(10, "0")
    pruef = 98 - int(bban + "131400") % 97
    return f"DE{pruef:02d}{bban}"


def _de(x: D) -> str:
    t = f"{abs(x):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return ("- " if x < 0 else "+ ") + t


def _tag(t):
    return f"{t[8:10]}.{t[5:7]}.{t[:4]}"


class Zeile:
    """Eine Kontozeile: Tag, Valuta, Betrag, Textzeilen, Vorgang (None = Spalte „Verwendungszweck“), erwartete Art."""
    def __init__(self, tag, betrag, text, vorgang=None, art="sonstiges", valuta=None, privat=True):
        self.tag, self.valuta, self.betrag, self.text, self.vorgang = tag, valuta or tag, D(betrag), list(text), vorgang
        self.art, self.privat = art, privat

    def pdf(self):
        z = (_tag(self.tag), _tag(self.valuta), _de(self.betrag), self.text)
        return z + ((self.vorgang,) if self.vorgang else ())


def _ueberweisung(tag, betrag, an, zweck, art):
    """SEPA-Überweisung mit Name und IBAN der Gegenpartei im Text."""
    gegen, name = an
    return Zeile(tag, betrag, [name, f"IBAN {gegen}", KV, zweck], "SEPA Überweisung an" if D(betrag) < 0 else "SEPA Gutschrift von",
                 art=art)


def _entgelt(tag, betrag="-12.34", storno=False):
    return Zeile(tag, betrag, [("STORNO " if storno else "") + "Wertpapier-Depot 999 9999999 01 Basispreis"],
                 art="wertpapier" if storno else "gebuehr", privat=False)     # Storno ohne Buchung: Art der Bankkategorie


def _devisen(tag, betrag, waehrung_betrag, seite):
    return Zeile(tag, betrag, [f"Kauf USD {waehrung_betrag} zu {seite}"], art="umbuchung")


def _kauf(tag, valuta, betrag, beleg):
    return Zeile(tag, betrag, ["WERTPAPIER-KAUF            FIL/DEPOT-NR:", "999/999999901BEISPIEL AG INHABER-AKTIEN",
                               f"O.N.                    BELEGNR: {beleg}"], art="wertpapier", valuta=valuta, privat=False)


class Auszug:
    def __init__(self, name, konto, von, bis, nummer, zeilen, kopf="K3", technik="C", alt=None, sicher=True, je_seite=4):
        self.name, self.konto, self.von, self.bis, self.nummer = name, konto, von, bis, nummer
        self.zeilen, self.kopf, self.technik, self.alt, self.sicher, self.je_seite = zeilen, kopf, technik, alt, sicher, je_seite

    @property
    def neu(self):
        return self.alt + sum((z.betrag for z in self.zeilen), D(0))

    def pdf(self, neu=None):
        nummer, waehrung, _ = KONTEN[self.konto] if self.konto in KONTEN else WEITERE[self.konto]
        alt_tag = (dt.date.fromisoformat(self.von) - dt.timedelta(1)).isoformat()
        bis = dt.date.fromisoformat(self.bis)
        return pdf.pdf(pdf.kontoauszug([z.pdf() for z in self.zeilen], konto=nummer, waehrung=waehrung, auszug=self.nummer,
                                       von=_tag(self.von), bis=_tag(self.bis), alt=(_tag(alt_tag), _de(self.alt)),
                                       neu=_de(self.neu if neu is None else neu), kopf=self.kopf, je_seite=self.je_seite,
                                       datum=f"{bis.day}. {MONATE[bis.month - 1]} {bis.year}"), self.technik)


MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")


def _plan():
    """Die Auszüge in Reihenfolge je Konto; fehlende Auszüge stehen mit fehlt=True (nur für die Salden)."""
    g03, g05 = (iban(KONTEN["03"][0]), INHABER), (iban(KONTEN["05"][0]), INHABER)
    zw_kauf = _kauf("2025-03-13", "2025-03-17", "-1030.51", "1234567890")
    zw_sepa = _ueberweisung("2025-03-14", "-200.00", g05, "Umbuchung", "auszahlung")
    a = [
        Auszug("e01", "03", "2025-01-01", "2025-01-31", "1", [
            Zeile("2025-01-02", "5000.00", ["Ersteinlage"], art="einzahlung"),
            _ueberweisung("2025-01-10", "1000.00", g05, "Sparen", "einzahlung")], kopf="K1", technik="A"),
        Auszug("e02", "03", "2025-02-01", "2025-02-28", "2", [
            _entgelt("2025-02-14"), _ueberweisung("2025-02-20", "-500.00", g05, "Umbuchung", "auszahlung")], kopf="K2", technik="A"),
        Auszug("e03z", "03", "2025-03-01", "2025-03-15", "3", [zw_kauf, zw_sepa], kopf="K2J", technik="A"),
        Auszug("e03", "03", "2025-03-01", "2025-03-31", "3", [
            zw_kauf, zw_sepa, _ueberweisung("2025-03-28", "750.00", g05, "Sparen", "einzahlung")], kopf="K2J", technik="A"),
        Auszug("e04", "03", "2025-04-01", "2025-04-30", "4", [
            _devisen("2025-04-07", "-950.00", "1.000,00", "Lasten"),
            _ueberweisung("2025-04-15", "-100.00", g05, "Taschengeld", "auszahlung"),
            _ueberweisung("2025-04-15", "-100.00", g05, "Taschengeld", "auszahlung")], kopf="K3", technik="A"),
        Auszug("e05", "03", "2025-05-01", "2025-05-31", "5", [
            _ueberweisung("2025-05-05", "-300.00", g05, "Umbuchung", "auszahlung")], kopf="K3"),            # fehlt: Saldensprung
        Auszug("e06", "03", "2025-06-01", "2025-06-30", "6", [
            Zeile("2025-06-30", "1.23", ["Saldo der Abschlussposten"], art="zins")], kopf="K3", technik="B"),
        Auszug("e07", "03", "2025-07-01", "2025-07-31", "7", [
            _ueberweisung("2025-07-02", "200.00", g05, "Hin", "einzahlung"),
            _ueberweisung("2025-07-09", "-200.00", g05, "Her", "auszahlung")], kopf="K3"),                  # fehlt: nur Nummer
        Auszug("e08", "03", "2025-08-01", "2025-08-31", "8", [_entgelt("2025-08-14")], kopf="K3", technik="C"),
        Auszug("e09", "03", "2025-09-01", "2025-09-30", "9", [_entgelt("2025-09-03", "12.34", storno=True)], kopf="K3", technik="A"),
        Auszug("e10", "03", "2025-12-15", "2026-01-15", "10", [
            _ueberweisung("2025-12-20", "400.00", g05, "Weihnachten", "einzahlung"),
            _ueberweisung("2026-01-05", "-150.00", g05, "Neujahr", "auszahlung")], kopf="K2", technik="A"),
        Auszug("e11", "03", "2026-01-16", "2026-02-28", "1", [
            _ueberweisung("2026-02-02", "600.00", g05, "Sparen", "einzahlung")], kopf="K3", technik="C"),
        Auszug("e12", "03", "2026-03-01", "2026-03-31", "2", [
            _ueberweisung("2026-03-10", "-50.00", g05, "Umbuchung", "auszahlung")], kopf="K3", technik="A", sicher=False),
        Auszug("e13", "03", "2026-04-01", "2026-04-30", "3", [
            _ueberweisung("2026-04-08", "-250.00", g05, "Umbuchung", "auszahlung")], kopf="K3", technik="B"),
        Auszug("u01", "04", "2025-04-01", "2025-04-30", "1", [_devisen("2025-04-07", "1000.00", "1.000,00", "Gunsten")]),
        Auszug("u02", "04", "2026-03-01", "2026-03-31", "1", [
            Zeile("2026-03-12", "47.81", ["ZINSEN/DIVIDENDEN/ERTRAEGE STK/NOM:         240", "BEISPIEL CORP. REGISTERED SHARES DL -,01"],
                  art="ertrag", privat=False)], technik="B"),
        Auszug("g01", "05", "2025-01-01", "2025-01-31", "1", [
            Zeile("2025-01-03", "3210.00", [ARBEITGEBER, KV, "Lohn Januar"], "SEPA Gutschrift"),
            Zeile("2025-01-04", "-950.00", [VERMIETER, KV, "Miete Januar"], "SEPA Lastschrift"),
            _ueberweisung("2025-01-10", "-1000.00", g03, "Sparen", "sonstiges")], kopf="K3", technik="C"),
        Auszug("g02", "05", "2025-02-01", "2025-02-28", "2", [
            Zeile("2025-02-03", "3210.00", [ARBEITGEBER, KV, "Lohn Februar"], "SEPA Gutschrift"),
            Zeile("2025-02-04", "-950.00", [VERMIETER, KV, "Miete Februar"], "SEPA Lastschrift"),
            _ueberweisung("2025-02-20", "500.00", g03, "Umbuchung", "sonstiges")], kopf="K2", technik="A"),
        Auszug("i01", "06", "2026-01-01", "2026-01-31", "1", [_entgelt("2026-01-14", "-7.77")]),
    ]
    for x in a:
        if x.konto == "05":
            for z in x.zeilen:
                z.art = "sonstiges"
    anfang = {"03": D("0.00"), "04": D("0.00"), "05": D("2000.00"), "06": D("10.00")}
    vorher = {}
    for x in a:
        if x.name == "e03z":
            x.alt = vorher["03"].neu
            continue
        x.alt = anfang[x.konto] if x.konto not in vorher else vorher[x.konto].neu
        vorher[x.konto] = x
    return a


FEHLT = {"e05", "e07"}


def _papiere(con):
    for isin, w in ((ABR_ISIN, "EUR"), (DIV_ISIN, "USD"), (EIN_ISIN, "EUR")):
        if not con.execute("SELECT 1 FROM papier WHERE isin = ?", (isin,)).fetchone():
            muster.papier(con, isin, waehrung=w)


def _belege():
    """Kaufabrechnung zur Kontozeile, Kauf ohne Kontozeile, Dividende in USD auf …04."""
    kauf = pdf.abrechnung(schluss="13.03.2025 / 09:15", valuta="17.03.2025", datum="14. März 2025", konto=KONTEN["03"][0],
                          beleg="1234567890 / 123456")
    ohne = pdf.abrechnung(stueck="10", schluss="10.06.2025 / 10:30", valuta="12.06.2025", datum="11. Juni 2025",
                          konto=KONTEN["03"][0], beleg="2234567890 / 223456", ordernummer="77777778",
                          geld=(("Kurswert", "EUR", "255,00"), ("Provision", "EUR", "1,00")), ende=(("Belastung", "EUR", "256,00"),))
    div = pdf.ertrag(konto_satz=f"Wir überweisen den Betrag von 47,81 USD auf Ihr Konto {KONTEN['04'][0]}.")
    return [("abr-kauf.pdf", pdf.pdf(kauf)), ("abr-ohne-konto.pdf", pdf.pdf(ohne)), ("dividende.pdf", pdf.pdf(div))]


def _lesen(daten):
    return kind._lesen(daten)          # derselbe Leser wie im Kindprozess, hier im Prozess (schneller)


def einrichten(con, ordner, *, gross=False, lesen=None) -> dict:
    lesen = lesen or _lesen
    _papiere(con)
    depots.konto_zuordnen(con, KONTEN["03"][0], "eigen")
    depots.konto_zuordnen(con, KONTEN["04"][0], "eigen")
    depots.konto_zuordnen(con, KONTEN["06"][0], None)
    plan = _plan()
    dateien = _belege()
    for x in plan:
        if x.name not in FEHLT:
            dateien.append((f"{x.name}.pdf", x.pdf(neu=x.neu + D("10.00") if not x.sicher else None)))
    e13 = next(x for x in plan if x.name == "e13")
    gleich = Auszug("e13", "03", e13.von, e13.bis, e13.nummer, e13.zeilen, kopf=e13.kopf, technik="C", alt=e13.alt)
    anders = Auszug("e13", "03", e13.von, e13.bis, e13.nummer,
                    [_ueberweisung("2026-04-08", "-260.00", (iban(KONTEN["05"][0]), INHABER), "Umbuchung", "auszahlung")],
                    kopf=e13.kopf, technik="A", alt=e13.alt)
    dateien += [("e13-fassung.pdf", gleich.pdf()), ("e13-anders.pdf", anders.pdf())]
    r = annahme.einreichen(con, dateien, ordner, lesen=lesen)
    dok = {z["datei"][:-4]: z.get("dokument_id") for z in r["dateien"]}
    ein = muster.roh(con, "einlieferung", "2025-05-20", papier_id=con.execute("SELECT id FROM papier WHERE isin = ?", (EIN_ISIN,)).fetchone()[0],
                     stueck_e6=5_000_000, netto_ct=123_450, einstand_quelle="eigen", herkunft="einlieferung", quelle="hand")
    ohne = con.execute("SELECT buchung_id FROM beleg_bezug WHERE dokument_id = ? AND rolle = 'haupt'", (dok["abr-ohne-konto"],)).fetchone()[0]
    aus = _erwartung(plan)
    aus.update(dokumente=dok, ergebnisse={z["datei"][:-4]: z["ergebnis"] for z in r["dateien"]}, fehlende_kontozeile=ohne,
               einlieferung=ein, gegenparteien=[ARBEITGEBER, VERMIETER], iban={k: iban(v[0]) for k, v in KONTEN.items()},
               texte=["Lohn Januar", "Miete Januar", "Taschengeld", "Weihnachten"])
    aus["netto"]["eigen"]["gesamt"] += 123_450
    aus["netto"]["eigen"]["2025"] += 123_450
    if gross:
        aus["gross"] = _gross(con, ordner, lesen)
    return aus


def _cent(x: D) -> int:
    return int((x * 100).to_integral_value())


def _erwartung(plan) -> dict:
    """Erwartungswerte aus dem Plan: je Konto die Bewegungen (jede Zeile einmal) mit Saldo, Lücken, lückenlose Bereiche,
    Netto eingezahlt je Depot."""
    konten, bewegungen, netto = {}, {}, {"eigen": {"gesamt": 0, "2025": 0, "2026": 0}}
    for k, (nummer, waehrung, depot) in KONTEN.items():
        reihe = [x for x in plan if x.konto == k and x.name != "e03z"]
        liste, luecken, bereiche, von = [], [], [], reihe[0].von
        vorher = None
        for x in reihe:
            if x.name in FEHLT or not x.sicher:
                if x.name in FEHLT and x.neu == x.alt and x.sicher:
                    luecken.append({"art": "nummer", "fehlt": x.name})
                else:
                    luecken.append({"art": "saldo" if x.name in FEHLT else "unsicher", "fehlt": x.name})
                    if vorher is not None:
                        bereiche.append([von, vorher.bis])
                    von = None
                continue
            von = von or x.von
            saldo = x.alt
            for z in x.zeilen:
                saldo += z.betrag
                liste.append((z.tag, z.valuta, _cent(z.betrag), _cent(saldo), z.art))
                if depot not in (None, "ignoriert") and z.art in ("einzahlung", "auszahlung"):
                    assert waehrung == "EUR"          # Ein- und Auszahlungen im Muster nur auf dem EUR-Konto
                    netto[depot]["gesamt"] += _cent(z.betrag)
                    netto[depot][z.tag[:4]] += _cent(z.betrag)
            vorher = x
        bereiche.append([von, vorher.bis])
        bewegungen[k] = liste
        konten[k] = {"nummer": nummer, "waehrung": waehrung, "depot": depot, "zeilen": len(liste),
                     "anfang": _cent(reihe[0].alt), "ende": _cent(reihe[-1].neu), "bereiche": bereiche, "luecken": luecken,
                     "auszuege": [x.name for x in reihe if x.name not in FEHLT]}
    konten["03"]["auszuege"].insert(2, "e03z")
    return {"konten": konten, "bewegungen": bewegungen, "netto": netto, "plan": plan}


def _vorlage(lesen):
    """Extrakt eines echten, gelesenen Musterauszugs mit einer privaten Zeile: Form für die direkt geschriebenen Auszüge."""
    x = Auszug("v", "05", "1990-01-01", "1990-01-31", "1", [Zeile("1990-01-02", "-1.00", ["Beispielladen", KV, "Einkauf"],
                                                               "Kartenzahlung")], alt=D("1.00"))
    g = lesen(x.pdf())
    assert g["extrakt"]["urteil"] == "sicher"
    return g


def _gross(con, ordner, lesen, auszuege=360, zeilen=57):
    """360 Auszüge mit je 57 privaten Zeilen auf drei weiteren Konten (…07 und …08 ohne Depot, …09 Verrechnungskonto
    ohne Wertpapierzeilen), monatlich ab 1990. Geschrieben direkt in die Datenbank, im Zustand, den der heutige Einleseweg
    hinterlässt („ohne Wertpapierumsatz“, Schlüssel des Auszugs); die Form des Extrakts stammt aus einem gelesenen
    Musterauszug. Die PDF-Dateien selbst entstehen nicht (das Erzeugen so vieler PDFs dauerte Minuten)."""
    import copy
    import hashlib
    import json
    from lotwise import db
    from lotwise.einlesen import schluessel
    vorlage = _vorlage(lesen)
    konten = ("9999999 07", "9999999 08", "9999999 09")
    je_konto = -(-auszuege // len(konten))
    n, ziel, reihen = 0, {}, []
    for k, nummer in enumerate(konten):
        alt = D("1000.00")
        for m in range(je_konto):
            if n >= auszuege:
                break
            jahr, monat = 1990 + m // 12, m % 12 + 1
            von = dt.date(jahr, monat, 1)
            bis = (von.replace(day=28) + dt.timedelta(4)).replace(day=1) - dt.timedelta(1)
            g = copy.deepcopy(vorlage)
            e = g["extrakt"]
            muster_zeile = e["konto_umsaetze"][0]
            e["konto_umsaetze"] = []
            for i in range(zeilen):
                tag = (von + dt.timedelta(i % 28)).isoformat()
                betrag = D((i * 37 + m * 11 + k * 5) % 900 + 1) / 4 * (1 if i % 3 == 0 else -1)
                e["konto_umsaetze"].append({**muster_zeile, "position": i + 1, "buchungstag": tag, "valuta": tag,
                                            "betrag": f"{betrag:.2f}", "vorgang": "Kartenzahlung" if betrag < 0 else "SEPA Gutschrift",
                                            "quelle": {"seite": 1, "zeile": 20 + 3 * i}})
            neu = alt + sum((D(u["betrag"]) for u in e["konto_umsaetze"]), D(0))
            e["auszug"].update(konto=nummer, nummer=str(monat), von=von.isoformat(), bis=bis.isoformat(), saldo_alt=f"{alt:.2f}",
                               saldo_alt_datum=(von - dt.timedelta(1)).isoformat(), saldo_neu=f"{neu:.2f}")
            e["belegdatum"] = bis.isoformat()
            e["schluessel"]["kontoauszug"] = f"{nummer}|EUR|{von}|{bis}|{monat}"
            reihen.append(g)
            alt = neu
            ziel[nummer] = ziel.get(nummer, 0) + zeilen
            n += 1
    depots.konto_zuordnen(con, konten[2], "eigen")

    def fn(c):
        for g in reihen:
            e = g["extrakt"]
            daten = json.dumps({**e, "seiten": g.get("seiten"), "rechtecke": g.get("rechtecke") or {}}, ensure_ascii=False)
            sha = hashlib.sha256(daten.encode()).hexdigest()
            dok = c.execute("""INSERT INTO dokument(sha256, dateiname, pfad, quelle, belegart, belegdatum, technik, zustand, grund)
                               VALUES (?, ?, ?, 'upload', 'kontoauszug', ?, ?, 'ignoriert', 'ohne Wertpapierumsatz')""",
                            (sha, "Kontoauszug.pdf", f"{sha[:2]}/{sha}.pdf", e["belegdatum"], g.get("technik"))).lastrowid
            c.execute("INSERT INTO extrakt(dokument_id, parser, parser_version, daten) VALUES (?,?,?,?)",
                      (dok, e["leser"], e["leser_version"], daten))
            for s_ in schluessel.schluessel(e, c):
                c.execute("INSERT OR IGNORE INTO beleg_schluessel(schluessel, dokument_id) VALUES (?, ?)", (s_, dok))
    db.schreibe(con, fn)
    return {"auszuege": n, "zeilen": sum(ziel.values()), "je_konto": ziel}


# --- Ein Bankkonto mit zwei Währungen unter derselben Nummer ---

ZWEI = "9999999 11"
WEITERE = {"11e": (ZWEI, "EUR", "eigen"), "11u": (ZWEI, "USD", "eigen")}   # nicht in KONTEN: die übrigen Tests bleiben


def zwei_waehrungen(con, ordner, *, lesen=None) -> dict:
    """Unter der Nummer …11 ein Euro- und ein Dollarkonto (wie bei der Bank: gleiche Nummer, je Währung eigener Auszug, eigene
    Nummerierung und eigene Saldenkette), beide dem Depot eigen zugeordnet. Am 10.02.2025 in beiden Währungen derselbe Betrag.
    Euro lückenlos (Nummern 1–3), Dollar mit einer echten Lücke (Nummer 3 fehlt, der Saldo springt). Gibt die Dokumente und die
    erwarteten Zeilen je Währung."""
    depots.konto_zuordnen(con, ZWEI, "eigen")
    gleich = lambda: Zeile("2025-02-10", "-100.00", ["Gebühr"], "SEPA Lastschrift")      # noqa: E731
    eur = [Auszug("z-e1", "11e", "2025-01-01", "2025-01-31", "1", [Zeile("2025-01-05", "500.00", ["Einlage"], "SEPA Gutschrift")], alt=D("0.00")),
           Auszug("z-e2", "11e", "2025-02-01", "2025-02-28", "2", [gleich()]),
           Auszug("z-e3", "11e", "2025-03-01", "2025-03-31", "3", [Zeile("2025-03-03", "20.00", ["Zins"], "SEPA Gutschrift")])]
    usd = [Auszug("z-u1", "11u", "2025-01-01", "2025-01-31", "1", [Zeile("2025-01-07", "900.00", ["Einlage"], "SEPA Gutschrift")], alt=D("0.00")),
           Auszug("z-u2", "11u", "2025-02-01", "2025-02-28", "2", [gleich()]),
           Auszug("z-u3", "11u", "2025-03-01", "2025-03-31", "3", [Zeile("2025-03-04", "-50.00", ["Gebühr"], "SEPA Lastschrift")]),
           Auszug("z-u4", "11u", "2025-04-01", "2025-04-30", "4", [Zeile("2025-04-02", "10.00", ["Zins"], "SEPA Gutschrift")])]
    for reihe in (eur, usd):
        for a, b in zip(reihe, reihe[1:]):
            b.alt = a.neu
    dateien = [(f"{x.name}.pdf", x.pdf()) for x in eur + usd if x.name != "z-u3"]      # z-u3 fehlt: Lücke im Dollarkonto
    r = annahme.einreichen(con, dateien, ordner, lesen=lesen or _lesen)
    return {"dokumente": {z["datei"][:-4]: z.get("dokument_id") for z in r["dateien"]},
            "zeilen": {"EUR": 3, "USD": 3}, "sprung_usd": _cent(D("-50.00"))}

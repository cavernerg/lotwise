"""Erzeuger erfundener Bankbelege (Musterdepot „Erika Mustermann“, ISIN mit ZZ).

Eine Seite ist eine Liste von Stücken (spalte, zeile, text) oder (spalte, zeile, text, "r") für rechtsbündig:
x = spalte · 4,2 pt (so baut die Textgewinnung die Spalten wieder auf), y = 80 + zeile · 13 pt.
Technik wie die Bank: A = TrueType „ArialMT“ nicht eingebettet, WinAnsi, ToUnicode nach Glyphnummer (falsch);
B = eingebettete Type0-Schrift mit Namen der Arial-Teilmenge; C = B plus „GlyphLessFont“.
Keine Arial-Datei: Breiten und Schrift kommen aus der in PyMuPDF eingebauten Helvetica (metrisch gleich).
"""
import zlib

import pymupdf

SPALTE = 4.2
GROESSE = 9
ERZEUGER = {"A": "XEP 4.19 build 20110414", "B": "XEP 4.28.759", "C": "XEP 4.28.759"}
_HELV = pymupdf.Font("helv")


def _y(zeile):
    return 80 + zeile * 13


def _x(stueck):
    spalte, _, text, *art = stueck
    x = spalte * SPALTE
    return x - _HELV.text_length(text, GROESSE) if art == ["r"] else x


def pdf(seiten, technik="C", erzeuger=None, tounicode="falsch"):
    """Belegseiten -> PDF-Bytes. tounicode="richtig" baut eine Schrift wie A, aber mit stimmiger Tabelle."""
    erzeuger = erzeuger or ERZEUGER[technik]
    if technik == "A":
        return _technik_a(seiten, erzeuger, tounicode)
    doc = pymupdf.open()
    for stuecke in seiten:
        seite = doc.new_page(width=595, height=842)
        seite.insert_font(fontname="AR", fontbuffer=_HELV.buffer)
        for st in stuecke:
            seite.insert_text((_x(st), _y(st[1])), st[2], fontsize=GROESSE, fontname="AR")
        if technik == "C":
            seite.insert_font(fontname="GL", fontbuffer=pymupdf.Font("cour").buffer)
            seite.insert_text((20, 830), "  ", fontsize=GROESSE, fontname="GL")
    for x in range(1, doc.xref_length()):
        name = doc.xref_get_key(x, "BaseFont")[1]
        if "Mono" in name:
            doc.xref_set_key(x, "BaseFont", "/GlyphLessFont")
        elif "Nimbus" in name:
            doc.xref_set_key(x, "BaseFont", "/GFEDCB+ArialMT")
    doc.set_metadata({"producer": erzeuger, "creator": erzeuger})
    return doc.tobytes(garbage=3, deflate=True)


def _gid(zeichen):
    # Arial ordnet ASCII ab 0x20 der Glyphnummer Code-29 zu; Umlaute bekommen erfundene Nummern
    o = ord(zeichen)
    return o - 29 if 0x20 <= o < 0x7F else 300 + o % 200


def _technik_a(seiten, erzeuger, tounicode):
    objs = []

    def neu(o):
        objs.append(o)
        return len(objs)

    def strom(daten):
        z = zlib.compress(daten)
        return b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(z) + z + b"\nendstream"

    benutzt = sorted({c for s in seiten for st in s for c in st[2] if c != " "})
    if tounicode == "falsch":   # wie die Bank: Schlüssel ist die Glyphnummer, nicht der Zeichencode
        paare = sorted({(_gid(c), ord(c)) for c in benutzt})
    else:
        paare = sorted({(c.encode("cp1252")[0], ord(c)) for c in benutzt})
    zeilen = "\n".join(f"<{a:04X}> <{b:04X}>" for a, b in paare)
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def\n"
            "1 begincodespacerange <00> <FF> endcodespacerange\n" if tounicode != "falsch" else
            "/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def\n"
            "1 begincodespacerange <0000> <FFFF> endcodespacerange\n")
    if tounicode != "falsch":
        zeilen = "\n".join(f"<{a:02X}> <{b:04X}>" for a, b in paare)
    cmap += f"{len(paare)} beginbfchar\n{zeilen}\nendbfchar\nendcmap CMapName currentdict /CMap defineresource pop end end"
    breiten = " ".join(str(round(_HELV.text_length(bytes([c]).decode("cp1252", "replace"), 1000))) for c in range(32, 256))
    fd = neu(b"<< /Type /FontDescriptor /FontName /ArialMT /Flags 32 /FontBBox [-665 -325 2000 1006] /ItalicAngle 0 "
             b"/Ascent 728 /Descent -210 /CapHeight 716 /StemV 80 >>")
    tu = neu(strom(cmap.encode()))
    schrift = neu(f"<< /Type /Font /Subtype /TrueType /BaseFont /ArialMT /FirstChar 32 /LastChar 255 /Widths [{breiten}] "
                  f"/Encoding /WinAnsiEncoding /FontDescriptor {fd} 0 R /ToUnicode {tu} 0 R >>".encode())

    def esc(t):
        return t.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")

    seiten_nr = len(objs) + 2 * len(seiten) + 2
    kinder = []
    for stuecke in seiten:
        inhalt = b"".join(b"BT /F1 %d Tf %.2f %.2f Td (" % (GROESSE, _x(st), 842 - _y(st[1])) + esc(st[2]) + b") Tj ET\n"
                          for st in stuecke)
        c = neu(strom(inhalt))
        kinder.append(neu(f"<< /Type /Page /Parent {seiten_nr} 0 R /MediaBox [0 0 595 842] "
                          f"/Resources << /Font << /F1 {schrift} 0 R >> >> /Contents {c} 0 R >>".encode()))
    kat = neu(f"<< /Type /Catalog /Pages {seiten_nr} 0 R >>".encode())
    assert neu(f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kinder)}] /Count {len(kinder)} >>".encode()) == seiten_nr
    info = neu(b"<< /Producer (" + erzeuger.encode() + b") >>")
    aus = b"%PDF-1.4\n"
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(aus))
        aus += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(aus)
    aus += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    aus += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, kat, info, x)
    return aus


# --- aktive Inhalte und Verschlüsselung ---

def mit_javascript(daten):
    doc = pymupdf.open(stream=daten)
    js = doc.get_new_xref()
    doc.update_object(js, "<< /S /JavaScript /JS (app.alert(1)) >>")
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"{js} 0 R")
    return doc.tobytes()


SKRIPT = b"<< /S /JavaScript /JS (app.alert\\(1\\)) >>"
_SEITEN = [b"<< /Type /Pages /Kids [2 0 R] /Count 1 >>", b"<< /Type /Page /Parent 1 0 R /MediaBox [0 0 595 842] >>"]


def roh(objekte=(), wurzel=b"3 0 R", dazwischen=b""):
    """Ein kleines PDF Byte für Byte: Objekt 1 und 2 sind eine leere Seite, objekte zählen ab 3; wurzel: was im Trailer als /Root steht;
    dazwischen: Bytes, auf die keine Tabelle verweist."""
    aus, orte = b"%PDF-1.4\n", []
    for i, o in enumerate([*_SEITEN, *objekte], 1):
        orte.append(len(aus))
        aus += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    aus += dazwischen
    return (aus + b"xref\n0 %d\n0000000000 65535 f \n" % (len(orte) + 1) + b"".join(b"%010d 00000 n \n" % o for o in orte)
            + b"trailer\n<< /Size %d /Root " % (len(orte) + 1) + wurzel + b" >>\nstartxref\n%d\n%%%%EOF\n" % len(aus))


def katalog(dazu=b""):
    return b"<< /Type /Catalog /Pages 1 0 R " + dazu + b" >>"


def verschachtelt(tiefe, innen=SKRIPT):
    """Ein Formularfeld, in dem so viele Felder ineinander stecken."""
    return b"<< /T (a) /Kids [ " * tiefe + b"<< /AA << /K " + innen + b" >> >>" + b" ] >>" * tiefe


def sammelobjekt(*objekte, gepackt=None, ab=10):
    """Objekte ab Nummer `ab` in einem gepackten Strom, ohne dass eine Tabelle sie nennt; gepackt: stattdessen diese Bytes."""
    kopf, rumpf = b"", b""
    for i, o in enumerate(objekte):
        kopf += b"%d %d " % (ab + i, len(rumpf))
        rumpf += o + b" "
    z = zlib.compress(kopf + rumpf) if gepackt is None else gepackt
    return (b"<< /Type /ObjStm /N %d /First %d /Filter /FlateDecode /Length %d >>\nstream\n" % (len(objekte), len(kopf), len(z)) + z
            + b"\nendstream")


def mit_launch(daten):
    doc = pymupdf.open(stream=daten)
    a = doc.get_new_xref()
    doc.update_object(a, "<< /S /Launch /F (rechner.exe) >>")
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"{a} 0 R")
    return doc.tobytes()


def mit_anhang(daten):
    doc = pymupdf.open(stream=daten)
    doc.embfile_add("notiz.txt", b"hallo")
    return doc.tobytes()


def verschluesselt(daten):
    doc = pymupdf.open(stream=daten)
    return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="eigner", user_pw="")


def sprungziel(daten):
    """/OpenAction als reines Sprungziel: erlaubt (alle Bankbelege haben es)."""
    doc = pymupdf.open(stream=daten)
    seite = doc[0].xref
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"[{seite} 0 R /Fit]")
    return doc.tobytes()


# --- Belege je Layout (alle Werte erfunden) ---

KOPF = [(85, 0, "Deutsche Bank AG"), (15, 3, "Erika Mustermann"), (15, 5, "Musterweg 1"), (15, 6, "12345 Musterstadt")]


def _geld(z, label, waehrung, betrag):
    return [(17, z, label)] * bool(label) + [(100, z, waehrung)] * bool(waehrung) + [(126, z, betrag, "r")] * bool(betrag)


def abrechnung(titel="Kauf", zusammenfassung=False, name=("BEISPIEL AG INHABER-AKTIEN O.N.",), wkn="ZZ0001",
               isin="ZZ0000000011", stueck="40", einheit="ST", kurs="25,50", kurs_waehrung="EUR", kurs_art="Kurs",
               beleg="1234567890 / 123456", schluss="13.03.2026 / 09:15", zone="MEZ", ordernummer="77777777",
               geld=(("Kurswert", "EUR", "1.020,00"), ("Provision", "EUR", "9,90"), ("XETRA-Kosten", "EUR", "0,61")),
               ende=(("Belastung", "EUR", "1.030,51"),), devisen=None, konto="9999999 01", valuta="15.03.2026",
               teile=(), datum="14. März 2026", depot="9999999 01", nach_geld=()):
    """devisen = (paar, kurs) steht vor den Endzeilen; teile = [(zeit, beleg, stueck, kurs, kurswert, betrag)]."""
    t = f"Abrechnung: {titel} von Wertpapieren" + (" / Zusammenfassung von Teilausführungen" if zusammenfassung else "")
    s = KOPF + [(85, 8, datum), (15, 9, t), (15, 10, "Depotinhaber: Erika Mustermann"),
                (17, 11, "Filialnummer"), (32, 11, "Depotnummer"), (48, 11, "Wertpapierbezeichnung"), (121, 11, "Seite"),
                (17, 12, "999"), (32, 12, depot), (48, 12, name[0]), (125, 12, "1/1", "r")]
    z = 13
    for n in name[1:]:
        s.append((48, z, n))
        z += 1
    s += [(17, z, "WKN"), (33, z, wkn), (79, z, "Nominal"), (100, z, einheit), (126, z, stueck, "r")]
    kurs_text = kurs + (" %" if kurs_waehrung == "%" else "")
    s += [(17, z + 1, "ISIN"), (33, z + 1, isin), (79, z + 1, kurs_art)] + \
         [(100, z + 1, kurs_waehrung)] * (kurs_waehrung not in ("%", "")) + [(126, z + 1, kurs_text, "r")]
    s += [(17, z + 2, "Verwahrart"), (33, z + 2, "Girosammeldepot"), (17, z + 3, "Geschäft"), (33, z + 3, "Kommissionsgeschäft")]
    if zusammenfassung:
        s += [(17, z + 4, "Schlusstag"), (33, z + 4, schluss), (79, z + 4, "Ordernummer"), (126, z + 4, ordernummer, "r")]
    else:
        s += [(17, z + 4, "Belegnummer"), (33, z + 4, beleg), (79, z + 4, "Schlusstag/-zeit" if "/" in schluss else "Schlusstag")]
        s += [(100, z + 4, zone)] * bool(zone and "/" in schluss) + [(126, z + 4, schluss, "r")]
    s += [(17, z + 5, "Auftragsart"), (33, z + 5, "Marktpreisauftrag"),
          (17, z + 6, "Abrechnung"), (100, z + 6, "Währung"), (121, z + 6, "Betrag")]
    z += 7
    for g in geld:
        s += _geld(z, *g)
        z += 1
    for e in ende:
        if devisen and e[0] in ("Belastung", "Gutschrift") and e is ende[-1]:
            s += [(17, z, f"Devisenkurs zur Handelswährung ({devisen[0]})"), (126, z, devisen[1], "r")]
            z += 1
        s += [(126, z, e[0], "r")] + _geld(z + 1, None, e[1], e[2])
        z += 2
    for g in nach_geld:
        s += _geld(z, *g)
        z += 1
    if not zusammenfassung:
        s.append((17, z, f"Buchung auf Kontonummer {konto} mit Wertstellung {valuta}"))
    s.append((17, z + 1, "Die Wertpapiere haben wir entsprechend der Abrechnung gebucht."))
    seiten = [s]
    if zusammenfassung:
        k = (konto.replace(" ", ""))
        s2 = [(15, 0, t), (17, 2, "Detaillierte Auflistung der Teilausführungen"),
              (17, 3, f"Die Verbuchung erfolgt pro Teilausführung auf Kontonummer 999{k} mit Wertstellung {valuta}"),
              (17, 4, "Handelszeit"), (33, 4, "Beleg Nr."), (60, 4, "Nominal / Stück"), (90, 4, "Kurs")]
        z = 6
        for zeit, nr, st, k_, kw, b in teile:
            s2 += [(17, z, f"{zeit} MEZ"), (33, z, nr), (75, z, st, "r"), (95, z, k_, "r"), (110, z, kw, "r"), (126, z, b, "r")]
            z += 1
        if teile:
            s2 += [(17, z, "Summe")] + [(x, z, v, "r") for x, v in zip((75, 95, 110, 126), teile_summe(teile, kurs))]
        s2.append((17, z + 2, "Die Wertpapiere haben wir entsprechend der Abrechnung gebucht."))
        seiten.append(s2)
    return seiten


def _de(d):
    t = f"{d:,.2f}"
    return t.replace(",", "_").replace(".", ",").replace("_", ".")


def _dez(s):
    from decimal import Decimal
    return Decimal(s.replace(".", "").replace(",", "."))


def teile_summe(teile, kurs):
    st = sum(int(_dez(t[2])) for t in teile)
    return str(st), kurs, _de(sum(_dez(t[4]) for t in teile)), _de(sum(_dez(t[5]) for t in teile))


def ertrag(titel="Dividendengutschrift", stueck="240,000000", wkn="ZZ0002", isin="ZZ0000000029", nominal_waehrung=None,
           name=("BEISPIEL CORP. REGISTERED SHARES DL -,01",), je=("Dividende pro Stück", "0,2700000000 USD"),
           rechts=(("Zahlbar", "12.03.2026"), ("Ex-Tag", "18.02.2026"), ("Geschäftsjahr", "2025")), ursprungsland="USA",
           geld=(("Bruttoertrag", "64,80 USD"), ("15,0000000 % Ausländische Quellensteuer", "- 9,72 USD"),
                 ("Kapitalertragsteuer (KESt)", "- 6,35 USD"), ("Solidaritätszuschlag auf KESt", "- 0,35 USD"),
                 ("Kirchensteuer auf KESt", "- 0,57 USD")),
           umrechnung=("USD", "1,1250000000"), wert=("Gutschrift mit Wert", "12.03.2026", "47,81 USD"),
           steuer=(("Anrechenbare ausländische Quellensteuer", "8,64 EUR"), ("KESt-pflichtiger Kapitalertrag", "25,92 EUR")),
           konto_satz="Wir überweisen den Betrag von 47,81 USD auf Ihr Konto 9999999 00.", corp_id="2026A0000000001", mandat=False,
           datum="13. März 2026", depot="999 9999999 00", zweite_seite=True, extra=()):
    """Ertragsbeleg (Dividende, Ausschüttung, Kupon, Vorabpauschale, Thesaurierung, Kapitalrückzahlung)."""
    s = KOPF + [(93, 8, datum), (15, 9, f"Ihr Depot Nr. {depot}"), (15, 10, titel)]
    z = 11
    if mandat:
        s.append((15, z, "Vermögensverwaltungsmandat"))
        z += 1
    if corp_id:
        s.append((15, z, f"CorpID: {corp_id}"))
        z += 1
    if nominal_waehrung:
        s += [(17, z, "Nominal"), (45, z, "Währung"), (73, z, "WKN"), (102, z, "ISIN"),
              (17, z + 1, stueck), (45, z + 1, nominal_waehrung), (73, z + 1, wkn), (102, z + 1, isin)]
    else:
        s += [(17, z, "Stück"), (73, z, "WKN"), (102, z, "ISIN"), (17, z + 1, stueck), (73, z + 1, wkn), (102, z + 1, isin)]
    z += 2
    for n in name:
        s.append((17, z, n))
        z += 1
    links = [je] + ([("Ursprungsland", ursprungsland)] if ursprungsland else [])
    for k in range(max(len(links), len(rechts))):
        if k < len(links):
            s += [(17, z, links[k][0]), (93, z, links[k][1], "r")]
        if k < len(rechts):
            s += [(94, z, rechts[k][0]), (127, z, rechts[k][1], "r")]
        z += 1
    for label, betrag in geld:
        s += [(17, z, label), (132, z, betrag, "r")]
        z += 1
    if umrechnung:
        s += [(17, z, f"Umrechnungskurs {umrechnung[0]} zu EUR"), (80, z, umrechnung[1], "r")]
        z += 1
    if wert:
        s += [(17, z, wert[0]), (80, z, wert[1], "r"), (132, z, wert[2], "r")]
        z += 1
    for label, betrag in steuer:
        s += [(17, z, label), (132, z, betrag, "r")]
        z += 1
    for t in extra:
        s.append((17, z, t))
        z += 1
    rest = [(15, 1, konto_satz)] * bool(konto_satz) + [(59, 2, "Kapitalerträge sind einkommensteuerpflichtig!")]
    if zweite_seite:
        return [s, rest]
    return [s + [(a, b + z + 1, c) for a, b, c in rest]]


# --- Kontoauszug ---

IBAN = "DE00 9999 9999 0999 9999 03"


def kontoauszug(umsaetze, konto="9999999 03", waehrung="EUR", auszug="3", von="01.03.2026", bis="31.03.2026",
                alt=("28.02.2026", "+ 1.000,00"), neu="+ 1.000,00", datum="31. März 2026", kopf="K3", je_seite=6,
                leere_erste_seite=False):
    """umsaetze = [(buchung TT.MM.JJJJ, valuta TT.MM.JJJJ, betrag "- 988,70", [textzeilen], vorgang)].
    kopf K1: Seite „1/2“ mit BIC, ohne Jahreszeile; K2: Seite und „von“; K2J: K2 mit Spalte Jahr;
    K3: wie K2 mit Jahreszeile unter dem Datum."""
    gruppen = [umsaetze[i:i + je_seite] for i in range(0, len(umsaetze), je_seite)] or [[]]
    n = len(gruppen)
    seiten = [[(15, 3, "Erika Mustermann"), (15, 5, "Musterweg 1")]] if leere_erste_seite else []
    for k, gruppe in enumerate(gruppen, 1):
        if k == 1:
            s = KOPF + [(85, 9, datum), (15, 11, f"Kontoauszug vom {von} bis {bis}"),
                        (15, 12, "Kontoinhaber: Erika Mustermann")]
            z = 13
        else:
            s, z = [], 1
        saldo = [(90 if kopf == "K1" else 85, z, f"Alter Saldo per {alt[0]}")] * (k == 1)
        if kopf == "K1":
            s += [(17, z, "Auszug"), (27, z, "Seite"), (37, z, "IBAN"), (72, z, "BIC (SWIFT)")] + saldo
            s += [(17, z + 1, auszug), (27, z + 1, f"{k}/{n}"), (37, z + 1, IBAN), (72, z + 1, "DEUTDEZZXXX")]
        elif kopf == "K2J":
            s += [(17, z, "Auszug"), (27, z, "Jahr"), (35, z, "Seite"), (42, z, "von"), (48, z, "IBAN")] + saldo
            s += [(17, z + 1, auszug), (27, z + 1, bis[-4:]), (35, z + 1, str(k)), (42, z + 1, str(n)), (48, z + 1, IBAN)]
        else:
            s += [(17, z, "Auszug"), (27, z, "Seite"), (35, z, "von"), (43, z, "IBAN")] + saldo
            s += [(17, z + 1, auszug), (27, z + 1, str(k)), (35, z + 1, str(n)), (43, z + 1, IBAN)]
        if k == 1:
            s += [(97, z + 1, waehrung), (126, z + 1, alt[1], "r")]
        s += [(17, z + 2, "Buchung"), (27, z + 2, "Valuta"), (37, z + 2, "Vorgang"), (100, z + 2, "Soll"), (120, z + 2, "Haben")]
        z += 3
        for buchung, valuta, betrag, zeilen, *vorgang in gruppe:
            s += [(17, z, buchung[:6]), (27, z, valuta[:6]), (37, z, (vorgang or ["Verwendungszweck/ Kundenreferenz"])[0]),
                  (109 if betrag.startswith("-") else 126, z, betrag, "r")]
            z += 1
            if kopf == "K3":
                s += [(17, z, buchung[6:]), (27, z, valuta[6:])]
                if not zeilen:
                    z += 1
            for t in zeilen:
                s.append((37, z, t))
                z += 1
        if k == n:
            s += [(17, z, "Filialnummer"), (27, z, "Kontonummer"), (100, z + 1, "Neuer Saldo"), (17, z + 2, "999"),
                  (27, z + 2, konto), (100, z + 3, waehrung), (126, z + 3, neu, "r"), (17, z + 4, "BIC (SWIFT)"),
                  (17, z + 5, "DEUTDEZZXXX"), (17, z + 6, "Wichtige Hinweise"),
                  (17, z + 7, "Bitte erheben Sie Einwendungen gegen einzelne Buchungen unverzüglich.")]
        seiten.append(s)
    return seiten


# --- Bestandsberichte: Kundenreporting und Jahresdepotauszug ---

def position(stueck="250", name=("BEISPIEL WERKE AG INHABER-AKT.", "EO 1"), wkn="ZZWE01", risiko="5", waehrung="EUR",
             kurs="37,20000", devisen=None, marktwert="9.300,00", anteil="2,15", datum="17.06.2026", sitz="Musterland",
             isin="ZZ00WERK0017", zinsen="0,00", lagerstelle=None, fussnote=None):
    return dict(locals())


def bestand(positionen, stichtag="30.09.2026", depot="9999999 01", art="kundenreporting", kopf="sitz", gesamt=None,
            je_seite=4, technik_deckblatt=True, weitere_depots=()):
    """Bestandsaufstellung je Depot mit Gesamtsumme. kopf: sitz | buchung | zugang (Kundenreporting).
    weitere_depots = [(depot, positionen, gesamt)] folgen im selben Bericht."""
    seiten = [[(85, 0, "Deutsche Bank AG"), (15, 3, "Erika Mustermann"), (15, 9, "Ihr Kundenreporting"),
               (15, 10, "Informationen über Ihre Vermögens- und Finanzanlagen")]] if art == "kundenreporting" else [
        KOPF + [(85, 8, "14. Januar 2026"), (15, 9, f"Ihr Jahresdepotauszug zum 31. Dezember 2025 für Depot 999 {depot}")]]
    for dep, pos, ges in [(depot, positionen, gesamt)] + list(weitere_depots):
        gruppen = [pos[i:i + je_seite] for i in range(0, len(pos), je_seite)] or [[]]
        for k, gruppe in enumerate(gruppen, 1):
            if art == "kundenreporting":
                s = [(32, 0, "(3)"), (6, 1, f"Bestandsaufstellung          per {stichtag}"),
                     (14, 2, "Bestand"), (22, 2, "Bezeichnung"), (66, 2, "WKN"), (74, 2, "Risiko"), (84, 2, "Währung"),
                     (98, 2, "Kurs"), (108, 2, "Devisen"), (122, 2, "Marktwert"), (134, 2, "Anteil")]
                s += [(6, 3, {"zugang": "Datum letzter Zugang", "buchung": "Datum letzte Buchung"}.get(
                    kopf, "Datum letzte Buchung   Sitz des Emittenten")), (66, 3, "ISIN"), (120, 3, "davon Stückzinsen")]
            else:
                s = [(6, 1, f"Jahresdepotauszug per {stichtag}"), (6, 2, "Depotinhaber:    Erika Mustermann"),
                     (11, 3, "Bestand"), (22, 3, "Bezeichnung"), (66, 3, "WKN"), (74, 3, "Risiko"), (84, 3, "Währung"),
                     (98, 3, "Kurs"), (108, 3, "Devisen"), (122, 3, "Marktwert"), (134, 3, "Anteil in"),
                     (22, 4, "Lagerstelle"), (66, 4, "ISIN"), (139, 4, "%")]
            z = 5
            for p in gruppe:
                if p["fussnote"]:
                    s.append((104, z, p["fussnote"]))
                    z += 1
                s += [(20, z, p["stueck"], "r"), (22, z, p["name"][0]), (66, z, p["wkn"]), (78, z, p["risiko"]),
                      (84, z, p["waehrung"]), (104, z, p["kurs"], "r"), (131, z, p["marktwert"], "r"),
                      (140, z, p["anteil"], "r")] + [(117, z, p["devisen"], "r")] * bool(p["devisen"])
                z += 1
                for n in p["name"][1:]:
                    s.append((22, z, n))
                    z += 1
                if art == "kundenreporting":
                    s += [(20, z, p["datum"], "r")] + [(22, z, p["sitz"])] * (kopf == "sitz") + [(66, z, p["isin"]),
                                                                                                  (140, z, p["zinsen"], "r")]
                    z += 1
                else:
                    if p["lagerstelle"]:
                        s.append((22, z, "Verwahrung: " + p["lagerstelle"][0]))
                    s.append((66, z, p["isin"]))
                    z += 1
                    for n in (p["lagerstelle"] or ())[1:]:
                        s.append((22, z, n))
                        z += 1
            if k == len(gruppen):
                s.append((6, z, "Gesamtsumme"))
                s.append((131, z, ges or summe_de(p["marktwert"] for p in pos), "r"))
                z += 1
            s += [(6, z, "Bitte beachten Sie auch unsere weiteren Erläuterungen."), (6, z + 1, f"Depot 999 {dep}"),
                  (40, z + 1, "Erika Mustermann"), (6, z + 2, "Erstellt am 01.10.2026 um 02:10")]
            seiten.append(s)
    return seiten


def summe_de(werte):
    return _de(sum((_dez(w) for w in werte), _dez("0,00")))


# --- Erträgnisaufstellung und Jahressteuerbescheinigung ---

DEPOTNR = "999999999901"


def veraeusserung(wkn="ZZKR08", isin="ZZ00KRAN0087", name="BEISPIEL KRANBAU INC. DL -,02", land="Musterland", vdatum="19.11.2024",
                  vstueck="260,0000", einheit="Stück", erloes="8.399,43", aufw="12,47", adatum="11.04.2018",
                  astueck="95,0000", ak="3.120,85", ergebnis="5.266,11", depot=DEPOTNR):
    return dict(locals())


def ea_ertrag(datum="18.09.2024", qst="0,00", betrag="45,60", wkn="ZZDI09", isin="ZZ00DIVI0097", name="BEISPIEL HAFEN PLC",
              land="Musterland", stueck="380,0000", einheit=None, depot=DEPOTNR):
    return dict(locals())


def ertraegnis(abschnitte, jahr="2024", steuer=(("Einkünfte", "7", "12.345,67"), ("Kapitalertragsteuer", "37", "1.234,56"),
                                                ("5,5% Solidaritätszuschlag", "38", "67,90")), je_seite=30):
    """abschnitte = [(nr, titel, art, posten, summe)]; art: veraeusserung (mit Preis), veraeusserung_ohne_preis,
    ersatz, ertrag, konto. summe = gedruckte Summe (bei ertrag: (Quellensteuer, Einnahmen)) oder None = richtig gerechnet."""
    kopf = [(85, 0, "Deutsche Bank AG"), (85, 1, "Erträgnisaufstellung über Kapitalerträge"), (15, 2, "Erika Mustermann"),
            (85, 3, f"für das Jahr {jahr}"), (85, 4, f"vom 01.01.{jahr} bis 31.12.{jahr}"),
            (85, 5, "Referenznummer: 9999999999")]
    zeilen = []
    for nr, titel, art, posten, summe in abschnitte:
        zeilen.append([(14, f"{nr}.)   {titel}")])
        if art == "konto":
            zeilen.append([(16, "Kontonr."), (40, "Valutatag"), (110, "Einnahmen in EUR")])
            for p in posten:
                zeilen.append([(16, p[0])] * bool(p[0]) + [(42, p[1])] + [(62, p[2])] * bool(p[2]) + [(132, p[3], "r")])
            zeilen += [[(100, "Summe Einnahmen in EUR")], [(132, summe or summe_de(p[3] for p in posten), "r")]]
        elif art == "ertrag":
            zeilen += [[(16, "Depotnr."), (40, "Zahltag"), (54, "anrechenbare ausländische Quellensteuer"), (110, "Einnahmen in EUR")],
                       [(16, "WKN"), (40, "ISIN"), (70, "Wertpapierbezeichnung"), (110, "Herkunftsland")], [(16, "Nominal/Stück")]]
            for p in posten:
                zeilen += [[(16, p["depot"]), (42, p["datum"]), (100, p["qst"], "r"), (132, p["betrag"], "r")],
                           [(16, p["wkn"]), (34, p["isin"]), (62, p["name"]), (112, p["land"])],
                           [(16, p["stueck"])] + [(40, p["einheit"])] * bool(p["einheit"])]
            qst, ein = summe or (summe_de(p["qst"] for p in posten), summe_de(p["betrag"] for p in posten))
            zeilen += [[(46, "Summe anrechenbare ausländische Quellensteuer"), (104, "Summe Einnahmen in EUR")],
                       [(100, qst, "r"), (132, ein, "r")]]
        else:
            ergebnis = {"ersatz": "Bemessungsgrundlage"}.get(art, "Verlust" if "verlust" in titel.lower() else "Gewinn")
            zeilen += [[(16, "Depotnr."), (34, "WKN"), (50, "ISIN"), (74, "Wertpapierbezeichnung"), (108, "Herkunftsland")],
                       [(16, "Datum d."), (52, "Nominal/")] + [(88, "Veräußerungspreis"), (114, "Aufwendungen f.")] * (art != "veraeusserung_ohne_preis"),
                       [(16, "Datum d."), (48, "Ant. Nominal/"), (88, "Anschaffungskosten"), (114, f"{ergebnis} in EUR")]]
            for p in posten:
                zeilen.append([(16, p["depot"]), (33, p["wkn"]), (46, p["isin"]), (75, p["name"]), (110, p["land"])])
                v = [(16, p["vdatum"]), (60, p["vstueck"], "r")] + [(64, p["einheit"])] * bool(p["einheit"])
                a = [(16, p["adatum"]), (60, p["astueck"], "r")] + [(64, p["einheit"])] * bool(p["einheit"])
                if art != "veraeusserung_ohne_preis":
                    v += [(104, p["erloes"], "r"), (132, p["aufw"], "r")]
                    a += [(104, p["ak"], "r")] * (art != "ersatz")
                zeilen += [v, a + [(132, p["ergebnis"], "r")]]
            zeilen += [[(100, f"Summe {'Bemessungsgrundlagen' if art == 'ersatz' else ergebnis + 'e'} in EUR")],
                       [(132, summe or summe_de(p["ergebnis"] for p in posten), "r")]]
        zeilen.append([(14, "Teilsumme zu Anlage KAP Zeile 7 linke Spalte:"), (132, "0,00", "r")])
    zeilen += [[(14, "Steuerermittlung")], [(90, "Zeile"), (120, "Betrag in EUR")]]
    zeilen += [[(16, t), (90, z), (132, b, "r")] for t, z, b in steuer]
    seiten = [[(85, 0, "Deutsche Bank AG"), (15, 9, "Ihre Erträgnisaufstellung für Ihre Steuererklärung"),
               (85, 8, "20. Februar 2025")]]
    for i in range(0, len(zeilen), je_seite):
        seiten.append(kopf + [(x[0], 7 + k, *x[1:]) for k, z in enumerate(zeilen[i:i + je_seite]) for x in z])
    return seiten


def jahressteuerbescheinigung(jahr="2025", zeilen=(("des § 20 Abs. 1 Nr. 6 Satz 2 EStG)", "7", "243.806,15"),
                                                   ("des § 20 Abs. 2 Satz 1 Nr. 1 EStG", "8", "198.472,35"),
                                                   ("Höhe des in Anspruch genommenen Sparer-Pauschbetrages", "16 oder 17", "1.000,00"),
                                                   ("Kapitalertragsteuer", "37", "60.701,54"),
                                                   ("Solidaritätszuschlag", "38", "3.338,58"))):
    s = [(85, 0, "Deutsche Bank AG"), (85, 1, f"Jahressteuerbescheinigung für {jahr}"), (60, 3, "Steuerbescheinigung"),
         (15, 4, f"werden für das Kalenderjahr {jahr} folgende Angaben bescheinigt:"), (90, 5, "Zeile"), (110, 5, "Betrag in EUR")]
    s += [x for k, (t, z, b) in enumerate(zeilen) for x in ((16, 6 + k, t), (94, 6 + k, z), (130, 6 + k, b, "r"))]
    return [[(85, 0, "Deutsche Bank AG"), (15, 9, "Ihre Jahressteuerbescheinigung"), (15, 10, "Referenznummer 9999999999")], s]


# --- Ankündigungen ---

def ankuendigung(titel="Vorankündigung Dividendenzahlung", name="BEISPIEL ELEKTRO CORP.REGISTERED SHARES O.N.", wkn="ZZEL12",
                 isin="ZZ00ELEK0122", angaben=(("Ex-Tag:", "24.04.2026"), ("Record Tag:", "27.04.2026"),
                                               ("Zahlbarkeitstag:", "15.07.2026"), ("Zahlung pro Stück:", "JPY / 32"),
                                               ("COAF:", "ZZ20260000000123"), ("CorpID:", "ZZ20260000000123")),
                 depot="999 9999999 01"):
    s = KOPF + [(85, 9, "20. Mai 2026"), (15, 10, f"Ihre Depotnummer {depot}"), (15, 11, titel),
                (15, 12, "Sehr geehrte Kundin, sehr geehrter Kunde,"),
                (16, 13, "Gattungsbezeichnung"), (75, 13, "WKN"), (100, 13, "ISIN"), (16, 14, name), (75, 14, wkn), (100, 14, isin),
                (15, 15, "Bereits bekannt sind folgende Daten:")]
    s += [x for k, (a, b) in enumerate(angaben) for x in ((15, 16 + k, a), (132, 16 + k, b, "r"))]
    s.append((15, 17 + len(angaben), "Weitergehende Details liegen zum aktuellen Zeitpunkt nicht vor."))
    return [s]


def ankuendigung_rueckzahlung(nominal="26.000,000000", waehrung="EUR", wkn="ZZZI14", isin="ZZ00ZINS0149",
                              name="VAR.% ZZ BANK STUFENZINS ANL.14 16.3. 26", einloesung="100,0000000000",
                              zahlbar="16.03.2026", brutto="26.000,00 EUR", depot="999 9999999 00"):
    return [KOPF + [(93, 8, "6. Januar 2026"), (15, 9, f"Ihr Depot Nr. {depot}"),
                    (15, 10, "Vorankündigung Kapitalrückzahlung Endfälligkeit"),
                    (17, 11, "Nominal"), (45, 11, "Währung"), (73, 11, "WKN"), (102, 11, "ISIN"),
                    (17, 12, nominal), (45, 12, waehrung), (73, 12, wkn), (102, 12, isin), (17, 13, name),
                    (17, 14, "Einlösung in %"), (93, 14, einloesung, "r"), (96, 14, "Zahlbar"), (127, 14, zahlbar, "r"),
                    (17, 15, "Ursprungsland"), (70, 15, "MUSTERLAND"), (17, 16, "Bruttobetrag"), (132, 16, brutto, "r"),
                    (15, 17, "Hinweise"), (15, 18, "Die Abrechnung erfolgt unter Berücksichtigung der steuerlichen Vorgaben.")]]


def formularbaum(tiefe=4, mal=8, zeichen=800):
    """Wenige Kilobyte, die beim Lesen zu sehr viel Text werden: Jedes Formular zeigt das nächste `mal` Mal."""
    ruf, schrift = b"/X Do " * mal, b"/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>"

    def strom(kopf, inhalt):
        return b"<< " + kopf + b" /Length %d >>\nstream\n" % len(inhalt) + inhalt + b"\nendstream"
    objekte = [katalog().replace(b"/Pages 1", b"/Pages 4"), b"<< /Type /Pages /Kids [5 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 4 0 R /MediaBox [0 0 595 842] /Contents 6 0 R /Resources << /XObject << /X 7 0 R >> >> >>",
               strom(b"", ruf)]
    for i in range(tiefe):
        weiter = b" /XObject << /X %d 0 R >>" % (8 + i) if i < tiefe - 1 else b""
        objekte.append(strom(b"/Type /XObject /Subtype /Form /BBox [0 0 595 842] /Resources << " + schrift + weiter + b" >>",
                             b"BT /F1 9 Tf 50 50 Td (" + b"y" * zeichen + b") Tj ET " + ruf))
    return roh(objekte)

"""Leser Ertragsbelege: Dividende, Ausschüttung, Kupon, Vorabpauschale, Thesaurierung, Kapitalrückzahlung (je mit Storno).

Neue Titel, Geld- und Steuerzeilen und Layouts werden in LAYOUT ergänzt (Daten).
Geschlossene Welt: jede Zeile mit Betrag nach der Wertpapierbezeichnung muss bekannt sein.
"""
import re
from decimal import Decimal as D

from lotwise.waehrung import gueltig

from . import formate as f

VERSION = "2026.12.1"
BETRAG = re.compile(r"(-\s*)?(\d{1,3}(?:\.\d{3})*,\d+|\d+,\d+)\s*([A-Z]{3})(?![A-Za-z])")

LAYOUT = {
    "titel": [(r"(Storno einer )?Dividendengutschrift$", "dividende"), (r"(Storno einer )?Ertragsgutschrift$", "ausschuettung"),
              (r"(Storno einer )?Kupongutschrift$", "kupon"), (r"Vorabpauschale$", "vorabpauschale"),
              (r"Ertragsthesaurierung$", "thesaurierung"), (r"Kapitalrückzahlung (Endfälligkeit|Gesamtkündigung)$", "rueckzahlung")],
    # Layout-Endung -E1 ohne, -E2 mit CorpID; nur diese Layouts gelten als bekannt
    "layouts": {"A-E1", "B-E1", "B-E2", "C-E2"},
    "je_stueck": r"(Dividende pro Stück|Ausschüttung pro Stück|Zinsen pro Stück|Vorabpauschale Jahreswert \(p\.St\.\)|"
                 r"Steuerliquidität pro Stück|Einlösung pro Stück|Thesaurierung pro Stück)\s+(\d[\d.]*,\d+)\s+([A-Z]{3})",
    "je_prozent": r"(Zinsen in %|Einlösung in %)\s+(\d[\d.]*,\d+)",
    "name_ende": r"(Dividende pro|Ausschüttung pro|Zinsen|Einlösung|Vorabpauschale Jahreswert|Steuerliquidität|Thesaurierung pro)",
    # Bezeichnung -> Rolle; Rollen mit Geldwirkung, dann reine Steuerangaben
    "geldzeilen": [(r"(Bruttoertrag|Bruttobetrag|Steuerliquidität \(Brutto\))$", "brutto"),
                   (r"([\d,]+) % Ausländische Quellensteuer$", "quellensteuer"),
                   (r"Kapitalertragsteuer \(KESt\)$", "kest"), (r"Solidaritätszuschlag auf KESt$", "soli"),
                   (r"Kirchensteuer auf KESt$", "kist"), (r"Fremde Spesen und Auslagen$", "spesen"),
                   (r"(Gutschrift|Belastung) mit Wert\b", "netto")],
    "steuerzeilen": [(r"KESt-pflichtiger Kapitalertrag$", "kest_pflichtig"), (r"KESt-pflichtige Vorabpauschale$", "kest_pflichtig_vp"),
                     (r"Anrechenbare ausländische Quellensteuer$", "qst_anrechenbar"),
                     (r"Auf Ihren Freistellungsbetrag angerechnet$", "freistellung"),
                     (r'Angerechneter Verlusttopf "Sonstige"$', "verlusttopf"),
                     (r"Vorabpauschale vor Teilfreistellung\*?$", "vp_vor"),
                     (r"Abzüglich Teilfreistellung der Vorabpauschale$", "vp_tf"),
                     (r"Vorabpauschale nach Teilfreistellung$", "vp_nach"),
                     (r"Veräußerungsverlust$", "veraeusserungsverlust"),
                     (r"Kapitalertragsteuerbemessungsgrundlage$", "kest_bmg"),
                     (r"Steuerpflichtiger Anteil pro Stück", "steuerpfl_anteil"),
                     (r"Steuerpflichtige Ausschüttung$", "steuerpfl_ausschuettung"),
                     (r"Dividendenanteil Inland$", "dividendenanteil_inland"),
                     (r"Abzüglich Teilfreistellung von Erträgen$", "teilfreistellung_ertrag"),
                     (r"Auf die KESt angerechnete ausländische Quellensteuer$", "qst_auf_kest"),
                     (r"Veräußerungsgewinne, Stillhalterprämien und$", "veraeusserungsgewinne"),
                     (r"(Dividende|Ausschüttung|Zinsen|Einlösung|Thesaurierung|Steuerliquidität) pro Stück$", "je_stueck"),
                     (r"Vorabpauschale Jahreswert \(p\.St\.\)$", "je_stueck"),
                     (r"Wir (überweisen|belasten) den Betrag von$", "konto")],
    # mehrzeilige Bezeichnungen: der Betrag steht in einer eigenen Zeile darunter
    "fortsetzung": [(r"Auf die KESt angerechnete ausländische$", "qst_auf_kest"),
                    (r"Abzüglich Teilfreistellung von Erträgen", "teilfreistellung_ertrag"),
                    (r"Steuerpflichtiger Ertrag (Inland|Ausland) \(ohne", "steuerpfl_ertrag")],
}
STEUERN = ("quellensteuer", "kest", "soli", "kist", "spesen")


def _betraege(zeile):
    ms = list(BETRAG.finditer(zeile))
    if not ms:
        return zeile.strip(), []
    return zeile[:ms[0].start()].strip(), [(("-" if m.group(1) else "") + f.zahl(m.group(2)), m.group(3)) for m in ms]


def lesen(text):
    z = f.Zeilen(text)
    e = f.extrakt("db.ertrag", VERSION, text, None)
    S = [(i, s) for i, s in enumerate(z.glatt) if s and not s.startswith("=== Seite")]
    m, di = z.suche(r"Ihr Depot Nr\.\s*(\d+)\s+(\d+)\s+(\d\d)")
    if m is None:
        e["urteil"], e["gruende"] = "unlesbar", ["Anker fehlt"]
        return e
    e["depot_kennung"] = m.group(3)
    e["depot_nummer"] = " ".join(m.group(1, 2, 3))
    e["belegdatum"] = f.belegdatum(z, bis=di)[0]
    k = next(n for n, (i, _) in enumerate(S) if i == di)
    titel_i, titel = S[k + 1] if k + 1 < len(S) else (None, "")
    art = next((a for muster, a in LAYOUT["titel"] if re.match(muster, titel)), None)
    e["belegart"] = {"rueckzahlung": "kapitalrueckzahlung"}.get(art, art)
    v = {"art": art, "storno": titel.startswith("Storno"), "fundstellen": {}}
    fund = v["fundstellen"]
    if art:
        fund["art"] = z.quelle(titel_i)
    v["mandat"] = any(s == "Vermögensverwaltungsmandat" for _, s in S[k:k + 5])
    m, i = z.suche(r"CorpID:\s*(\S+)")
    v["corp_id"] = m and m.group(1)

    kopf = next((n for n, (_, s) in enumerate(S) if re.match(r"(Stück|Nominal)\s+(Währung\s+)?WKN\s+ISIN", s)), None)
    v.update(stueck=None, wkn=None, isin=None, einheit=None, nominal_waehrung=None, name=None)
    rumpf = []
    if kopf is not None and kopf + 1 < len(S):
        wi, werte = S[kopf + 1]
        t = re.split(r"\s{2,}", werte)
        nominal = S[kopf][1].startswith("Nominal")
        t += [None] * 4
        v["stueck"] = f.zahl(t[0])
        v["einheit"] = None
        if nominal:
            v["nominal_waehrung"], v["wkn"], v["isin"] = t[1] if gueltig(t[1]) else None, t[2], t[3]
        else:
            v["wkn"], v["isin"] = t[1], t[2]
        for feld in ("stueck", "wkn", "isin"):
            if v[feld]:
                fund[feld] = z.quelle(wi)
        n = kopf + 2
        name = []
        while n < len(S) and not re.match(LAYOUT["name_ende"], S[n][1]):
            name.append(S[n][1])
            n += 1
        v["name"] = re.sub(r"\s+", " ", " ".join(name)) or None
        if name:
            fund["name"] = z.quelle(S[kopf + 2][0])
        rumpf = S[n:]
    def finde(muster):
        for i, s in rumpf:
            m = re.search(muster, s)
            if m:
                return m, i
        return None, None

    v.update(je_stueck=None, je_stueck_waehrung=None, je_stueck_art=None)
    for i, s in rumpf[:3]:
        m = re.match(LAYOUT["je_stueck"], s)
        if m:
            v.update(je_stueck=f.zahl(m.group(2)), je_stueck_waehrung=m.group(3), je_stueck_art=m.group(1))
            fund["je_stueck"] = z.quelle(i)
            break
        m = re.match(LAYOUT["je_prozent"], s)
        if m:
            v.update(je_stueck=f.zahl(m.group(2)), je_stueck_art=m.group(1))
            fund["je_stueck"] = z.quelle(i)
            break
    prozent = v["je_stueck_art"] in ("Zinsen in %", "Einlösung in %")
    v["einheit"] = None if v["stueck"] is None else ("prozent" if prozent or v["nominal_waehrung"] else "stueck")

    def datum_nach(wort, feld):
        m, i = finde(wort + r"\s+(\d\d\.\d\d\.\d{4})")
        v[feld] = m and f.datum(m.group(1))
        if m:
            fund[feld] = z.quelle(i)

    datum_nach("Zahlbar", "zahlbar")
    datum_nach("Ex-Tag", "ex_tag")
    datum_nach("Thesaurierungstag", "thesaurierungstag")
    m, _ = finde(r"Geschäftsjahr\s+(\d{4}(?: / \d{4})?)")
    v["geschaeftsjahr"] = m and m.group(1)
    m, _ = finde(r"Kalenderjahr\s+(\d{4})")
    v["kalenderjahr"] = m and int(m.group(1))
    m, i = finde(r"Umrechnungskurs\s+([A-Z]{3}) zu EUR\s+(\d[\d.]*,\d+)")
    v["devisenkurs"], v["devisenkurs_waehrung"] = (f.zahl(m.group(2)), m.group(1)) if m else (None, None)
    if m:
        fund["devisenkurs"] = z.quelle(i)

    geld, steuer = {}, []
    v["betraege"], v["steuerangaben"] = [], []
    qst_satz = None
    for n, (i, s) in enumerate(rumpf):
        label, am = _betraege(s)
        if not am:
            continue
        if not label:
            vorher = rumpf[n - 1][1] if n else ""
            rolle = next((r for muster, r in LAYOUT["fortsetzung"] if re.match(muster, vorher)), None)
            if rolle is None:
                e["unbekannte_zeilen"].append({"text": s, **z.quelle(i)})
            else:
                v["steuerangaben"].append({"text": vorher, "betrag": am[0][0], "waehrung": am[0][1], "quelle": z.quelle(i),
                                           "rolle": rolle})
            continue
        m = None
        rolle = None
        for muster, r in LAYOUT["geldzeilen"]:
            m = re.match(muster, label)
            if m:
                rolle = r
                break
        if rolle:
            if rolle == "quellensteuer":
                qst_satz = f.zahl(m.group(1))
            if rolle == "netto":
                v["buchung_art"] = m.group(1).lower()
                v["valuta"] = f.datum(s)
            eur = am[0][0] if am[0][1] == "EUR" else (am[1][0] if len(am) > 1 and am[1][1] == "EUR" else None)
            geld.setdefault(rolle, (am[0][0], am[0][1], eur, i))
            v["betraege"].append({"rolle": rolle, "text": label, "betrag": am[0][0], "waehrung": am[0][1],
                                  "betrag_eur": eur, "quelle": z.quelle(i)})
            continue
        rolle = next((r for muster, r in LAYOUT["steuerzeilen"] if re.match(muster, label)), None)
        if rolle is None:
            e["unbekannte_zeilen"].append({"text": s, **z.quelle(i)})
        elif rolle not in ("je_stueck", "konto"):
            steuer.append((rolle, am[0][0], am[0][1]))
            v["steuerangaben"].append({"text": label, "betrag": am[0][0], "waehrung": am[0][1], "quelle": z.quelle(i)})

    _konto(z, rumpf, v)
    _geldfelder(v, geld, qst_satz)
    keine = art in ("vorabpauschale", "thesaurierung") and v["buchung"] == "keine"
    _proben(e, v, geld, dict((r, b) for r, b, _ in reversed(steuer)), keine)
    pflicht = ["art", "isin", "stueck"] + ([] if keine else ["zahltag", "netto"]) + \
        (["brutto"] if art not in ("vorabpauschale",) and not keine else [])
    e["fehlend"] = [p for p in pflicht if v.get(p) is None]
    e["layout"] = f"{text.technik}-{'E2' if v['corp_id'] else 'E1'}"
    e["vorgaenge"] = [v]
    sk = [e["depot_kennung"], v["isin"], art]
    sk += [str(v["kalenderjahr"]), v["netto"] or "0"] if art == "vorabpauschale" else \
        [v["zahltag"] or "", v["stueck"], v["brutto"] or "", v["netto"] or "", "1" if v["storno"] else "0"]
    e["schluessel"]["ertrag"] = "|".join(str(x) for x in sk)
    return f.urteil(e, LAYOUT["layouts"])


def _konto(z, rumpf, v):
    v["buchungskonto"], v["konto_betrag"] = None, None
    for n, (i, s) in enumerate(rumpf):
        if re.search(r"(überweisen|belasten) den Betrag von", s):
            satz = " ".join(x for _, x in rumpf[n:n + 3])
            m = re.search(r"(?:überweisen|belasten) den Betrag von\s+(\d[\d.]*,\d+)\s*([A-Z]{3}).*?Konto\s+(\d+ \d+)", satz)
            if m:
                v["buchungskonto"], v["konto_betrag"] = m.group(3), f.zahl(m.group(1))
                v["fundstellen"]["buchungskonto"] = z.quelle(i)
            return


def _geldfelder(v, geld, qst_satz):
    def wert(rolle):
        g = geld.get(rolle)
        return (None, None, None) if g is None else (abs(D(g[0])), g[1], None if g[2] is None else abs(D(g[2])))

    for rolle in geld:
        v["fundstellen"][rolle] = next(x["quelle"] for x in v["betraege"] if x["rolle"] == rolle)
    v["buchung"] = v.pop("buchung_art", "keine")
    v.setdefault("valuta", None)
    v["zahltag"] = v["valuta"] or v["zahlbar"]
    kurs = D(v["devisenkurs"]) if v["devisenkurs"] else None
    umgerechnet, fehlt_eur = [], False
    for rolle in ("brutto",) + STEUERN + ("netto",):
        nat, cur, eur = wert(rolle)
        v[rolle] = f.text_dez(nat)
        if rolle in ("brutto", "netto"):
            v[rolle + "_waehrung"] = cur
        if nat is not None and eur is None:
            if cur == "EUR":
                eur = nat
            elif kurs:
                eur = round(nat / kurs, 2)
                umgerechnet.append(rolle + "_eur")
            else:
                fehlt_eur = True
        v[rolle + "_eur"] = f.text_dez(eur)
    v["quellensteuer_satz"] = qst_satz
    v["eur_umgerechnet"] = umgerechnet
    fw = next((c for c in (v["brutto_waehrung"], v["netto_waehrung"]) if c not in (None, "EUR")), None)
    v["waehrung_fw"] = fw
    v["betrag_fw_brutto"] = v["brutto"] if fw and v["brutto_waehrung"] == fw else None
    v["betrag_fw_netto"] = v["netto"] if fw and v["netto_waehrung"] == fw else None
    v["fx_quelle"] = ("ezb" if fehlt_eur else "beleg") if fw else None


def _proben(e, v, geld, st, keine):
    def nat(rolle):
        g = geld.get(rolle)
        return None if g is None else abs(D(g[0]))

    art, stueck = v["art"], f.dez(v["stueck"])
    je, brutto, netto = f.dez(v["je_stueck"]), nat("brutto"), nat("netto")
    if stueck is not None and je is not None and brutto is not None and art in (
            "dividende", "ausschuettung", "thesaurierung", "kupon", "rueckzahlung"):
        soll = stueck * je / (100 if v["einheit"] == "prozent" and v["je_stueck_waehrung"] is None else 1)
        diff = abs(brutto - soll)
        ok = diff <= D("0.01") or (v["brutto_waehrung"] == "JPY" and diff < 1)
        f.probe(e, "stueck_x_je", round(soll, 4), brutto, ok, D("0.01"))
    if art == "vorabpauschale":
        vor = st.get("vp_vor")
        v["haltemonate"] = None
        if vor is not None and je is not None and stueck:
            voll, ist = stueck * je, D(vor)
            monate = next((mo for mo in range(12, 0, -1) if abs(voll * mo / 12 - ist) <= D("0.05") + voll * D("0.0000005")), None)
            v["haltemonate"] = monate
            anteil = ist / voll if voll else None
            f.probe(e, "stueck_x_je", round(voll, 4), ist, monate is not None or (anteil is not None and 0 < anteil < 1))
        if None not in (st.get("vp_vor"), st.get("vp_tf"), st.get("vp_nach")):
            f.probe(e, "teilfreistellung", D(st["vp_vor"]) - D(st["vp_tf"]), D(st["vp_nach"]))
        if st.get("vp_nach") is not None and st.get("kest_pflichtig_vp") is not None:
            f.probe(e, "freistellung", D(st["vp_nach"]) - D(st.get("freistellung") or 0), D(st["kest_pflichtig_vp"]))
        steuer = sum((nat(r) or D(0) for r in ("kest", "soli", "kist")), D(0))
        f.probe(e, "steuer_gleich_belastung", steuer, netto if v["buchung"] == "belastung" else D(0))
    elif brutto is not None and netto is not None:
        if v["brutto_waehrung"] == v["netto_waehrung"]:
            soll = brutto - sum((nat(r) or D(0) for r in STEUERN), D(0))
            gleich = all(geld[r][1] == v["brutto_waehrung"] for r in STEUERN if r in geld)   # Summen nur je Währung
            f.probe(e, "netto", soll, netto, gleich and soll == netto)
        else:
            # Netto in anderer Währung als Brutto: jede Zeile in Netto-Währung, gedruckt oder je Zeile über den Devisenkurs
            # gerundet (so rechnet die Bank); fehlt beides, nennt die Probe das Feld
            kurs = D(v["devisenkurs"]) if v.get("devisenkurs") else None

            def in_netto(r):
                betrag, waehrung, eur, _ = geld[r]
                if eur is not None:
                    return abs(D(eur))
                if waehrung == v["netto_waehrung"]:
                    return abs(D(betrag))
                return None if kurs is None or v["netto_waehrung"] != "EUR" else round(abs(D(betrag)) / kurs, 2)
            zeilen = [in_netto(r) for r in ("brutto",) + STEUERN if r in geld]
            if None in zeilen:
                f.probe(e, "netto", None, netto, False, fehlt="devisenkurs")
            else:
                soll = zeilen[0] - sum(zeilen[1:], D(0))
                f.probe(e, "netto", soll, netto, abs(soll - netto) <= D("0.01"), D("0.01"))
    if v["konto_betrag"] is not None and netto is not None:
        f.probe(e, "konto_betrag", D(v["konto_betrag"]), netto)
    if keine:
        v["netto"] = v["netto_eur"] = None

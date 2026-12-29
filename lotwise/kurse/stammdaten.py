"""Stammdaten: Vorschlag für ein neues Papier aus der Yahoo-Suche, feste Auswahllisten (als Konstanten).
Nach außen geht nur die ISIN (Suche) und danach Symbole (Kurse der Kandidaten); der Nutzer bestätigt jedes Feld."""
import re
import time

from lotwise.kern.regeln import symbol_fehler
from lotwise.kurse import quellen
from lotwise.waehrung import TEXT as WAEHRUNG_TEXT, notierung

ARTEN = ("Aktie", "ETF", "Fonds", "Anleihe", "Zertifikat", "Hebelprodukt")
ANLAGEKLASSEN = ("Aktien", "Anleihen", "Immobilien", "Rohstoffe", "Infrastruktur", "Gemischt", "Derivate")
BRANCHEN_AKTIE = ("Technologie", "Kommunikation", "Zyklischer Konsum", "Basiskonsum", "Gesundheit", "Finanzen", "Industrie",
                  "Energie", "Grundstoffe", "Immobilien", "Versorger")
BRANCHEN_FONDS = ("Breit gestreut", "Infrastruktur", "Rohstoffe", "Staatsanleihen", "Unternehmensanleihen", "Inflationsanleihen",
                  "Hochzinsanleihen", "Gemischte Anleihen")
REGIONEN = ("Welt", "Europa", "Asien", "Schwellenländer", "Lateinamerika", "Nordamerika", "Afrika", "Ozeanien")
# Alle Ländercodes nach ISO 3166-1 (die ersten zwei Zeichen der ISIN). Sammelkennungen wie XS stehen für kein Land.
ISIN_LAND = {
    "AD": "Andorra", "AE": "Vereinigte Arabische Emirate", "AF": "Afghanistan", "AG": "Antigua und Barbuda", "AI": "Anguilla",
    "AL": "Albanien", "AM": "Armenien", "AO": "Angola", "AQ": "Antarktis", "AR": "Argentinien", "AS": "Amerikanisch-Samoa",
    "AT": "Österreich", "AU": "Australien", "AW": "Aruba", "AX": "Ålandinseln", "AZ": "Aserbaidschan",
    "BA": "Bosnien und Herzegowina", "BB": "Barbados", "BD": "Bangladesch", "BE": "Belgien", "BF": "Burkina Faso",
    "BG": "Bulgarien", "BH": "Bahrain", "BI": "Burundi", "BJ": "Benin", "BL": "St. Barthélemy", "BM": "Bermuda", "BN": "Brunei",
    "BO": "Bolivien", "BQ": "Karibische Niederlande", "BR": "Brasilien", "BS": "Bahamas", "BT": "Bhutan", "BV": "Bouvetinsel",
    "BW": "Botsuana", "BY": "Belarus", "BZ": "Belize", "CA": "Kanada", "CC": "Kokosinseln", "CD": "Kongo-Kinshasa",
    "CF": "Zentralafrikanische Republik", "CG": "Kongo-Brazzaville", "CH": "Schweiz", "CI": "Elfenbeinküste",
    "CK": "Cookinseln", "CL": "Chile", "CM": "Kamerun", "CN": "China", "CO": "Kolumbien", "CR": "Costa Rica", "CU": "Kuba",
    "CV": "Kap Verde", "CW": "Curaçao", "CX": "Weihnachtsinsel", "CY": "Zypern", "CZ": "Tschechien", "DE": "Deutschland",
    "DJ": "Dschibuti", "DK": "Dänemark", "DM": "Dominica", "DO": "Dominikanische Republik", "DZ": "Algerien", "EC": "Ecuador",
    "EE": "Estland", "EG": "Ägypten", "EH": "Westsahara", "ER": "Eritrea", "ES": "Spanien", "ET": "Äthiopien", "FI": "Finnland",
    "FJ": "Fidschi", "FK": "Falklandinseln", "FM": "Mikronesien", "FO": "Färöer", "FR": "Frankreich", "GA": "Gabun",
    "GB": "Großbritannien", "GD": "Grenada", "GE": "Georgien", "GF": "Französisch-Guayana", "GG": "Guernsey", "GH": "Ghana",
    "GI": "Gibraltar", "GL": "Grönland", "GM": "Gambia", "GN": "Guinea", "GP": "Guadeloupe", "GQ": "Äquatorialguinea",
    "GR": "Griechenland", "GS": "Südgeorgien und die Südlichen Sandwichinseln", "GT": "Guatemala", "GU": "Guam",
    "GW": "Guinea-Bissau", "GY": "Guyana", "HK": "Hongkong", "HM": "Heard und McDonaldinseln", "HN": "Honduras",
    "HR": "Kroatien", "HT": "Haiti", "HU": "Ungarn", "ID": "Indonesien", "IE": "Irland", "IL": "Israel", "IM": "Isle of Man",
    "IN": "Indien", "IO": "Britisches Territorium im Indischen Ozean", "IQ": "Irak", "IR": "Iran", "IS": "Island",
    "IT": "Italien", "JE": "Jersey", "JM": "Jamaika", "JO": "Jordanien", "JP": "Japan", "KE": "Kenia", "KG": "Kirgisistan",
    "KH": "Kambodscha", "KI": "Kiribati", "KM": "Komoren", "KN": "St. Kitts und Nevis", "KP": "Nordkorea", "KR": "Südkorea",
    "KW": "Kuwait", "KY": "Kaimaninseln", "KZ": "Kasachstan", "LA": "Laos", "LB": "Libanon", "LC": "St. Lucia",
    "LI": "Liechtenstein", "LK": "Sri Lanka", "LR": "Liberia", "LS": "Lesotho", "LT": "Litauen", "LU": "Luxemburg",
    "LV": "Lettland", "LY": "Libyen", "MA": "Marokko", "MC": "Monaco", "MD": "Moldau", "ME": "Montenegro", "MF": "St. Martin",
    "MG": "Madagaskar", "MH": "Marshallinseln", "MK": "Nordmazedonien", "ML": "Mali", "MM": "Myanmar", "MN": "Mongolei",
    "MO": "Macau", "MP": "Nördliche Marianen", "MQ": "Martinique", "MR": "Mauretanien", "MS": "Montserrat", "MT": "Malta",
    "MU": "Mauritius", "MV": "Malediven", "MW": "Malawi", "MX": "Mexiko", "MY": "Malaysia", "MZ": "Mosambik", "NA": "Namibia",
    "NC": "Neukaledonien", "NE": "Niger", "NF": "Norfolkinsel", "NG": "Nigeria", "NI": "Nicaragua", "NL": "Niederlande",
    "NO": "Norwegen", "NP": "Nepal", "NR": "Nauru", "NU": "Niue", "NZ": "Neuseeland", "OM": "Oman", "PA": "Panama",
    "PE": "Peru", "PF": "Französisch-Polynesien", "PG": "Papua-Neuguinea", "PH": "Philippinen", "PK": "Pakistan", "PL": "Polen",
    "PM": "St. Pierre und Miquelon", "PN": "Pitcairninseln", "PR": "Puerto Rico", "PS": "Palästina", "PT": "Portugal",
    "PW": "Palau", "PY": "Paraguay", "QA": "Katar", "RE": "Réunion", "RO": "Rumänien", "RS": "Serbien", "RU": "Russland",
    "RW": "Ruanda", "SA": "Saudi-Arabien", "SB": "Salomonen", "SC": "Seychellen", "SD": "Sudan", "SE": "Schweden",
    "SG": "Singapur", "SH": "St. Helena", "SI": "Slowenien", "SJ": "Spitzbergen und Jan Mayen", "SK": "Slowakei",
    "SL": "Sierra Leone", "SM": "San Marino", "SN": "Senegal", "SO": "Somalia", "SR": "Suriname", "SS": "Südsudan",
    "ST": "São Tomé und Príncipe", "SV": "El Salvador", "SX": "Sint Maarten", "SY": "Syrien", "SZ": "Eswatini",
    "TC": "Turks- und Caicosinseln", "TD": "Tschad", "TF": "Französische Süd- und Antarktisgebiete", "TG": "Togo",
    "TH": "Thailand", "TJ": "Tadschikistan", "TK": "Tokelau", "TL": "Osttimor", "TM": "Turkmenistan", "TN": "Tunesien",
    "TO": "Tonga", "TR": "Türkei", "TT": "Trinidad und Tobago", "TV": "Tuvalu", "TW": "Taiwan", "TZ": "Tansania",
    "UA": "Ukraine", "UG": "Uganda", "UM": "Amerikanische Überseeinseln", "US": "USA", "UY": "Uruguay", "UZ": "Usbekistan",
    "VA": "Vatikanstadt", "VC": "St. Vincent und die Grenadinen", "VE": "Venezuela", "VG": "Britische Jungferninseln",
    "VI": "Amerikanische Jungferninseln", "VN": "Vietnam", "VU": "Vanuatu", "WF": "Wallis und Futuna", "WS": "Samoa",
    "YE": "Jemen", "YT": "Mayotte", "ZA": "Südafrika", "ZM": "Sambia", "ZW": "Simbabwe",
}
# Region je Land, nach der Geografie (nicht nach dem Sitz auf dem Papier). „Welt“ und „Schwellenländer“ gibt es nur für Fonds.
REGION_CODES = {
    "Europa": "AD AL AT AX BA BE BG BY CH CY CZ DE DK EE ES FI FO FR GB GG GI GR HR HU IE IM IS IT JE LI LT LU LV MC MD ME MK MT "
              "NL NO PL PT RO RS RU SE SI SJ SK SM TR UA VA",
    "Nordamerika": "BM CA GL PM US",
    "Lateinamerika": "AG AI AR AW BB BL BO BQ BR BS BZ CL CO CR CU CW DM DO EC FK GD GF GP GT GY HN HT JM KN KY LC MF MQ MS MX "
                     "NI PA PE PR PY SR SV SX TC TT UY VC VE VG VI",
    "Asien": "AE AF AM AZ BD BH BN BT CN GE HK ID IL IN IQ IR JO JP KG KH KP KR KW KZ LA LB LK MM MN MO MV MY NP OM PH PK PS QA "
             "SA SG SY TH TJ TL TM TW UZ VN YE",
    "Afrika": "AO BF BI BJ BW CD CF CG CI CM CV DJ DZ EG EH ER ET GA GH GM GN GQ GW KE KM LR LS LY MA MG ML MR MU MW MZ NA NE NG "
              "RE RW SC SD SH SL SN SO SS ST SZ TD TG TN TZ UG YT ZA ZM ZW",
    "Ozeanien": "AS AU CC CK CX FJ FM GU KI MH MP NC NF NR NU NZ PF PG PN PW SB TK TO TV UM VU WF WS",
}
OHNE_REGION = "AQ BV GS HM IO TF"
_REGION = {ISIN_LAND[c]: r for r, codes in REGION_CODES.items() for c in codes.split()} | {r: r for r in REGIONEN}
LAENDER = tuple(sorted(ISIN_LAND.values(), key=lambda n: n.translate(str.maketrans("ÄÅÖ", "AAO")))) + REGIONEN
SEKTOR = {"Technology": "Technologie", "Communication Services": "Kommunikation", "Consumer Cyclical": "Zyklischer Konsum",
          "Consumer Defensive": "Basiskonsum", "Healthcare": "Gesundheit", "Financial Services": "Finanzen", "Industrials": "Industrie",
          "Energy": "Energie", "Basic Materials": "Grundstoffe", "Real Estate": "Immobilien", "Utilities": "Versorger"}
TYP_ART = {"EQUITY": "Aktie", "ETF": "ETF", "MUTUALFUND": "Fonds"}
RANG = ("GER", "PAR", "AMS", "MIL", "EBS", "LSE", "NMS", "NYQ", "JPX", "HKG", "STU", "FRA", "MUN", "DUS", "BER", "HAM")
MAX_CHARTS = 3
# Stichworte im Namen (klein geschrieben) -> Land/Region bei Fonds und ETFs; erste Übereinstimmung gilt
NAME_LAND = (("emerging", "Schwellenländer"), (" em ", "Schwellenländer"), ("latin", "Lateinamerika"), ("asia", "Asien"),
             ("world", "Welt"), ("global", "Welt"), ("europe", "Europa"), ("euro", "Europa"), ("s&p 500", "USA"), (" us ", "USA"),
             ("japan", "Japan"), ("dax", "Deutschland"))
NAME_KLASSE = (("bond", "Anleihen"), ("anleihe", "Anleihen"), ("treasur", "Anleihen"), ("commodit", "Rohstoffe"),
               ("rohstoff", "Rohstoffe"), ("epra", "Immobilien"), ("reit", "Immobilien"), ("infrastru", "Infrastruktur"))
NAME_BRANCHE = (("corporate", "Unternehmensanleihen"), (" corp ", "Unternehmensanleihen"), ("inflation", "Inflationsanleihen"),
                ("high yield", "Hochzinsanleihen"), ("govt", "Staatsanleihen"), ("government", "Staatsanleihen"),
                ("treasur", "Staatsanleihen"), ("aggregate", "Gemischte Anleihen"), ("commodit", "Rohstoffe"),
                ("infrastru", "Infrastruktur"))
BANKNAME_ART = (("turbo", "Hebelprodukt"), ("mini", "Hebelprodukt"), ("knock", "Hebelprodukt"), ("optionsschein", "Hebelprodukt"),
                ("zertifikat", "Zertifikat"), ("anleihe", "Anleihe"), ("%", "Anleihe"))
# Bankname (großgeschrieben, Abkürzungen der Depotbank): eindeutige Muster je Art; im Zweifel bleibt die Art leer.
# Reihenfolge: Recht vor allem, dann ETF vor Fonds vor Aktie (Fondsanteile heißen oft auch „SHS“ oder „O.N.“)
BANKNAME_RECHT = re.compile(r"\b(?:ANR\.?A\.|ANRECHTE?|BEZR\.?A\.|BZR\.|BEZUGSRECHTE?|SPITZEN?\b)", re.I)
BANKNAME_ETF = re.compile(r"\bU?\.?ETF\b|\bUCITS\b|\b(?:ISHARES|ISHS\w*|XTRACKERS|XTR\.|LYXOR|AMUNDI|VANGUARD|SPDR|WISDOMTREE|"
                          r"INVESCO MARKETS|VANECK|HSBC ETFS|L&G|FRANKLIN LIBERTYSHARES)\b", re.I)
BANKNAME_FONDS = re.compile(r"\bINH\.-ANT\.|\bINHABER-ANTEILE\b|\bANTEILE\b|\bANT\.\b|\bFONDS\b|-FONDS\b|\bFDS?\b|\bSICAV\b|"
                            r"\bINVESTMENTFONDS\b|\bACTIONS NOM\.", re.I)
BANKNAME_AKTIE = re.compile(r"\bREG(?:ISTERED)?\.? SH(?:ARE)?S\b|\bNAM\.?-AKT\b|\bNAMENS-?AKTIEN\b|\bINHABER-AKTIEN\b|"
                            r"\bINH\.?-AKT\b|\bVZ\.?-AKT\b|\bSTAMMAKT\b|\bACTIONS PORT\.|\bAANDELEN\b", re.I)


def region(land):
    """Region zum Feld Land eines Papiers; None (in der Oberfläche „Ohne Angabe“) ohne Land, bei freiem Text und bei OHNE_REGION."""
    return _REGION.get(land)


def art_aus_bankname(bankname):
    """Art aus dem Banknamen, nur bei eindeutigen Mustern; „recht“ für Anrechte und Bezugsrechte (kein eigenes Papier)."""
    if not bankname:
        return None
    if BANKNAME_RECHT.search(bankname):
        return "recht"
    if (a := _erstes(bankname, BANKNAME_ART)):
        return a
    if BANKNAME_ETF.search(bankname):
        return "ETF"
    if BANKNAME_FONDS.search(bankname):
        return "Fonds"
    if BANKNAME_AKTIE.search(bankname):
        return "Aktie"
    return None


LISTEN = {"art": ARTEN, "anlageklasse": ANLAGEKLASSEN, "branche": BRANCHEN_AKTIE + BRANCHEN_FONDS, "land": LAENDER}


KENNUNG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,19}")   # papier.isin: beim Anlegen und beim Einspielen des Gesamtexports


def kennung_fehler(isin) -> dict:
    """Ohne diese Prüfung beim Anlegen lehnte das Einspielen später den ganzen Export ab."""
    return {} if KENNUNG.fullmatch(isin or "") else {"isin": "3 bis 20 Zeichen: Buchstaben ohne Umlaute, Ziffern, Punkt, Binde- und Unterstrich"}


def pruefe(felder) -> dict:
    """Fehler je Feld für Werte außerhalb der Auswahllisten und für eine falsche Währung oder ein falsches Kurssymbol. Leere Werte und freie Felder sind erlaubt."""
    fehler = {k: "nicht in der Auswahlliste" for k, v in felder.items() if k in LISTEN and v is not None and v not in LISTEN[k]}
    if felder.get("waehrung") is not None and not notierung(felder["waehrung"]):
        fehler["waehrung"] = WAEHRUNG_TEXT
    return fehler | symbol_fehler(felder.get("symbol"))


def _erstes(name, tabelle):
    n = f" {(name or '').lower()} "
    return next((wert for stich, wert in tabelle if stich in n), None)


def vorschlag(isin, netz=quellen.holen, *, bankname=None, beleg_waehrung=None, schlafen=time.sleep) -> dict:
    """Vorschlag für ein unbekanntes Papier: Kandidaten der Yahoo-Suche (beste zuerst) und Felder aus Typ, Name, Sektor, ISIN und
    dem Banknamen der Belege (bleibt im Server). Ohne Treffer: kursquelle 'bank', Währung aus den Belegen, sonst EUR als
    Annahme (`annahmen`). Anrechte und Bezugsrechte: `recht: true`, kein eigenes Papier (Kennung typ anrecht des Stammpapiers).
    `hinweise` begründen, wo der Vorschlag von Yahoo abweicht. Netzfehler ergeben einen leeren Vorschlag, nie eine Ausnahme."""
    hinweise, annahmen = [], []
    beleg_waehrung = beleg_waehrung if notierung(beleg_waehrung) else None
    nach_bank = art_aus_bankname(bankname)
    if nach_bank == "recht":
        return {"isin": isin, "name": bankname, "art": None, "land": None, "branche": None, "anlageklasse": None,
                "waehrung": beleg_waehrung, "kursquelle": "bank", "symbol": None, "kandidaten": [], "recht": True,
                "hinweise": ["Anrecht oder Bezugsrecht: kein eigenes Papier, sondern Kennung (anrecht) der Aktie, zu der es gehört"],
                "annahmen": []}
    try:
        treffer = quellen.suche(netz(quellen.suche_url(isin)))
    except (quellen.Abruffehler, ValueError, KeyError):
        treffer = []
    treffer.sort(key=lambda q: RANG.index(q["exchange"]) if q["exchange"] in RANG else len(RANG))
    kandidaten = []
    for q in treffer[:MAX_CHARTS]:
        schlafen(quellen.ABSTAND)
        try:
            ch = quellen.chart(netz(quellen.chart_url(q["symbol"], False, None)))
        except (quellen.Abruffehler, ValueError, KeyError, IndexError, TypeError):
            continue
        if ch["punkte"] and notierung(ch["waehrung"]):      # „ZAc“ (Cent) kann Lotwise nicht umrechnen
            kandidaten.append({"symbol": q["symbol"], "boerse": q["exchange"], "typ": q["quoteType"],
                               "name": q["longname"] or q["shortname"], "waehrung": ch["waehrung"], "kurse": len(ch["punkte"]),
                               "letzter": ch["punkte"][-1][0], "_sektor": q["sector"]})
    kandidaten.sort(key=lambda k: (k["waehrung"] != "EUR", RANG.index(k["boerse"]) if k["boerse"] in RANG else len(RANG), -k["kurse"]))
    beste = kandidaten[0] if kandidaten else None
    name = (beste or {}).get("name") or bankname
    art = TYP_ART.get((beste or {}).get("typ"))
    if art == "ETF" and not (BANKNAME_ETF.search(name or "") or BANKNAME_ETF.search(bankname or "")):
        # Yahoo nennt manche aktive Fonds „ETF“: nur übernehmen, wenn Name oder Bankname dazu passt
        art = "Fonds" if nach_bank == "Fonds" or BANKNAME_FONDS.search(name or "") else None
        hinweise.append("Yahoo nennt das Papier ETF, Name und Bankname passen nicht dazu: "
                        + ("als Fonds vorgeschlagen" if art else "Art bitte prüfen"))
    elif art is None:
        art = nach_bank
    if art == "Aktie":
        land, klasse, branche = ISIN_LAND.get(isin[:2]), "Aktien", SEKTOR.get(beste.get("_sektor") if beste else None)
    elif art in ("ETF", "Fonds"):
        land = _erstes(name, NAME_LAND)          # ohne Stichwort leer (kein Pflichtfeld)
        klasse = _erstes(name, NAME_KLASSE) or ("Aktien" if art == "ETF" else None)   # aktive Fonds: im Zweifel leer
        branche = _erstes(name, NAME_BRANCHE) or ("Breit gestreut" if klasse == "Aktien" else None)
    else:
        land, klasse, branche = ISIN_LAND.get(isin[:2]), {"Anleihe": "Anleihen"}.get(art, "Derivate" if art else None), None
    for k in kandidaten:
        del k["_sektor"]
    waehrung = (beste or {}).get("waehrung") or beleg_waehrung
    if waehrung is None:
        waehrung = "EUR"
        annahmen.append("waehrung")             # weder Yahoo noch Belege nennen eine Kurswährung
    return {"isin": isin, "name": name, "art": art, "land": land, "branche": branche, "anlageklasse": klasse,
            "waehrung": waehrung, "kursquelle": "yahoo" if beste else "bank",
            "symbol": (beste or {}).get("symbol"), "kandidaten": kandidaten, "recht": False, "hinweise": hinweise,
            "annahmen": annahmen}

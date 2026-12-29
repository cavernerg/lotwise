"""Texte der Meldungen: feste Vorlagen je Regelart in drei Stufen, Sammelmeldung, Testmeldung. Kein freier Text vom Server;
frei ist nur der Regelname des Nutzers (als Titel, nie in der Stufe „hinweis“).

Stufen je Meldeweg:
- betraege: alles, auch Euro-Werte, Gewinne, Erträge, Stückzahlen.
- prozente (Vorgabe): Papiername, Prozente, Kurs je Stück und eigene Marken; keine Werte, Stückzahlen, Gewinne oder
  Erträge in Euro.
- hinweis: nur, dass es etwas gibt, mit Link.
Neutrale Wörter, keine Empfehlung (VERBOTEN). Meldungen aus Kursen tagsüber nennen den Kurs immer mit Platz, Uhrzeit und
Verzögerung."""
import datetime as dt
import unicodedata

STUFEN = ("betraege", "prozente", "hinweis")
VERBOTEN = ("kaufen", "verkaufen", "nachkaufen", "einsteigen", "aussteigen", "Empfehlung", "Tipp", "sollten", "Chance")
MAX_ZEILEN = 10
MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
BELEGE = {"kauf": "Kauf", "verkauf": "Verkauf", "dividende": "Dividende", "ausschuettung": "Ausschüttung", "zins": "Zinsen",
          "kupon": "Zinszahlung", "steuer": "Steuer", "depotauszug": "Depotauszug", "ertragnisaufstellung": "Jahresübersicht der Bank"}
ERTRAEGE = {"dividende": "Dividende", "ausschuettung": "Ausschüttung", "kupon": "Zinszahlung", "kapitalrueckzahlung": "Kapitalrückzahlung"}


def _zahl(x, stellen=2):
    t = f"{abs(x):,.{stellen}f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    return ("-" if x < 0 else "") + t


def eur(x, waehrung="EUR"):
    return f"{_zahl(x)} {'€' if waehrung in (None, 'EUR') else waehrung}"


def pct(x):
    return f"{'+' if x > 0 else ''}{_zahl(x, 1)} %"


def datum(text):
    try:
        return dt.date.fromisoformat(text[:10]).strftime("%d.%m.%Y")
    except (TypeError, ValueError):
        return ""


def _kurz(text):
    try:
        return dt.date.fromisoformat(text[:10]).strftime("%d.%m.")
    except (TypeError, ValueError):
        return ""


def einzeilig(text):
    """Name eines Papiers, Depots oder einer Regel auf einer Zeile: Umbrüche und unsichtbare Zeichen gäben sich sonst als eigene Zeile der
    Meldung aus. Das Maskieren für den Dienst (HTML, Markdown) macht transport.py."""
    return " ".join("".join(" " if unicodedata.category(z)[0] in "CZ" else z for z in text).split())


def _papier(f):
    return f.get("papier") or "Ein Papier"


def _kurs_tagsueber(f):
    return (f"Kurs {eur(f['kurs'], f.get('waehrung'))} um {f['uhrzeit']} am {datum(f.get('datum'))} "
            f"({f['platz']}, {f['verzoegert']} Minuten verzögert).")


SELBST = {"depot": ("Depot", "Depots"), "konto": ("Konto", "Konten"), "papier": ("Papier", "Papiere"), "split": ("Split", "Splits"),
          "kontozeile": ("Buchung aus Kontoauszügen", "Buchungen aus Kontoauszügen")}


def _von_selbst(zahlen):
    return "von selbst: " + ", ".join(f"{zahlen[a]} {ein if zahlen[a] == 1 else mehr}" for a, (ein, mehr) in SELBST.items() if zahlen.get(a))


def _beleg(f, stufe):
    if f.get("selbst"):
        satz = _von_selbst(f["selbst"])
        return "Von selbst erledigt", f"{satz[0].upper()}{satz[1:]}."
    art = BELEGE.get(f.get("beleg"), "Beleg")
    zu = f" {f['papier']}" if f.get("papier") else ""
    am = f" vom {datum(f['datum'])}" if f.get("datum") else ""
    return "Beleg eingetragen", f"Beleg eingetragen: {art}{zu}{am}."


def _frage(f, stufe):
    zu = f" zu {f['papier']}" if f.get("papier") else ""
    vor = "Nach dem Update: neue Frage" if f.get("nach_update") else "Neue Frage"
    return "Neue Frage", f"{vor}{zu} wartet auf deine Antwort."


def _abgleich(f, stufe):
    n = int(f.get("abweichungen") or 0)
    erg = "alles stimmt" if n == 0 else ("1 Abweichung" if n == 1 else f"{n} Abweichungen")
    return "Vergleich mit der Bank", f"Vergleich mit der Bank zum {datum(f.get('stichtag'))}: {erg}."


def _veraltet(f, stufe):
    n = int(f.get("anzahl") or 0)
    wer = "1 Papier" if n == 1 else f"{n} Papiere"
    return "Kurse veraltet", f"Kurse veraltet: Für {wer} gibt es seit einigen Tagen keinen neuen Kurs."


def _kurslauf(f, stufe):
    return "Kurslauf gescheitert", "Der Kurslauf ist gescheitert. Lotwise versucht es beim nächsten Lauf wieder."


def _sicherung(f, stufe):
    was = {"konten": " der Kontenverwaltung", "meldungen-server": " der Liste erlaubter Server"}.get(f.get("datei"), "")
    return "Sicherung gescheitert", f"Die Sicherung{was} ist gescheitert."


def _marke(f, stufe):
    w = f.get("waehrung")
    lage = "über" if f.get("richtung", "ueber") == "ueber" else "unter"
    kurs = _kurs_tagsueber(f) if f.get("tagsueber") else f"Schlusskurs {eur(f['kurs'], w)} am {datum(f.get('datum'))}."
    return "Kursmarke", f"{_papier(f)} {lage} deiner Marke {eur(f['marke'], w)}: {kurs}"


def _tag(f, stufe):
    if f.get("tagsueber"):
        euro = " (in Euro umgerechnet)" if f.get("umgerechnet") else ""
        return "Tagesveränderung", f"{_papier(f)}: Tagesveränderung {pct(f['prozent'])} zum letzten Schlusskurs{euro}: {_kurs_tagsueber(f)}"
    return "Tagesveränderung", f"{_papier(f)}: Tagesveränderung {pct(f['prozent'])} am {datum(f.get('datum'))}."


def _ungewoehnlich(f, stufe):
    return "Ungewöhnlicher Kurs", (f"{_papier(f)}: ungewöhnlicher Kurs, bitte prüfen ({pct(f['prozent'])} zum letzten Schlusskurs): {_kurs_tagsueber(f)} "
                                   "Ein Split, der noch nicht eingetragen ist, kann die Ursache sein.")


def _ertrag(f, stufe):
    art = ERTRAEGE.get(f.get("ertrag"), "Ertrag")
    if stufe == "betraege" and f.get("betrag") is not None:
        return "Ertrag eingegangen", f"{art} von {_papier(f)} eingegangen: {eur(f['betrag'], f.get('waehrung'))} am {datum(f.get('datum'))}."
    return "Ertrag eingegangen", f"{art} von {_papier(f)} eingegangen am {datum(f.get('datum'))}."


def _hoch(f, stufe):
    seit = f" vom {datum(f['hoch_datum'])}" if f.get("hoch_datum") else ""
    ab = f"der Kapitalmaßnahme vom {datum(f['massnahme'])}" if f.get("massnahme") else f"deinem Kauf{seit}"
    if f.get("tagsueber"):
        return "Abstand zum Höchststand", (f"{_papier(f)}: {_zahl(f['prozent'], 1)} % unter dem höchsten Schlusskurs seit {ab}: "
                                           f"{_kurs_tagsueber(f)}")
    return "Abstand zum Höchststand", (f"{_papier(f)}: Schlusskurs am {datum(f.get('datum'))} {_zahl(f['prozent'], 1)} % unter dem höchsten "
                                       f"Schlusskurs seit {ab}.")


def _monat(text):
    return f"{MONATE[int(text[5:7]) - 1]} {text[:4]}"


def _ausgeblieben(f, stufe):
    m = f["monat"]
    return "Ertrag ausgeblieben", (f"{_papier(f)}: Im {_monat(m)} kam keine Ausschüttung; im {_monat(f'{int(m[:4]) - 1}{m[4:]}')} gab es eine.")


def _jahrestag(f, stufe):
    was = "Dein Kauf" if f.get("kauf", True) else "Dein Zugang"
    return "Ein Jahr gehalten", f"{_papier(f)}: {was} vom {datum(f.get('datum'))} ist ein Jahr alt."


NETTO = "nach Steuern und mit Erträgen"      # so rechnet die Übersicht, und so rechnen die Regeln zu Gewinn und Depot


def _wessen(f, stufe):
    """Worauf sich eine Regel zu Gewinn oder Depot bezieht; der Name eines Depots kann die Bank verraten."""
    if f.get("papier"):
        return f["papier"] + (f", Kauf vom {datum(f['kauf_datum'])}" if f.get("kauf_datum") else "")
    if f.get("depot"):
        return f"Depot „{f['depot']}“" if stufe == "betraege" else "Eines deiner Depots"
    return "Dein Depot"


def _gewinn_rendite(f, stufe, seit=""):
    """Gewinn in Euro, Rendite in Prozent: so heißen die beiden Zahlen auch in der Oberfläche."""
    teile = [f"Gewinn{seit} {eur(f['gewinn_eur'])}"] if stufe == "betraege" and f.get("gewinn_eur") is not None else []
    if f.get("gewinn_pct") is not None:
        teile.append(f"Rendite{'' if teile else seit} {pct(f['gewinn_pct'])}")
    return ", ".join(teile) or f"Gewinn{seit}"


def _fehlende(f):
    """[„1 Papier, dessen Kaufpreis fehlt“, …]: was in Gewinn und Rendite nicht enthalten ist."""
    return [f"{_papiere(f[x])}, {'dessen' if f[x] == 1 else 'deren'} {was} fehlt" for x, was in (("ohne_kaufpreis", "Kaufpreis"), ("ohne_erloes", "Erlös")) if f.get(x)]


def _ohne(f):
    return f" Nicht enthalten: {' und '.join(_fehlende(f))}." if _fehlende(f) else ""


def _gewinn(f, stufe):
    vor = " ist wieder beim Kaufpreis" if f.get("fall") == "einstand" else ""
    seit = " seit Kauf" if f.get("papier") else ""
    am = f", Kurse vom {datum(f['datum'])}" if f.get("datum") else ""
    return ("Kaufpreis erreicht" if vor else "Gewinn"), f"{_wessen(f, stufe)}{vor}: {_gewinn_rendite(f, stufe, seit)} {NETTO}{am}.{_ohne(f)}"


OHNE_KAEUFE = "Erträge zählen nach Steuern mit, Käufe und Verkäufe nicht."


def _depot_hoch(f, stufe):
    return "Höchststand des Depots", f"{_wessen(f, stufe)}: Die Wertentwicklung hat am {datum(f.get('datum'))} einen neuen Höchststand erreicht. {OHNE_KAEUFE}"


def _depot_rueckgang(f, stufe):
    vom = f" vom {datum(f['hoch_datum'])}" if f.get("hoch_datum") else ""
    return "Rückgang des Depots", (f"{_wessen(f, stufe)}: Die Wertentwicklung liegt am {datum(f.get('datum'))} {_zahl(f['prozent'], 1)} % unter ihrem "
                                   f"Höchststand{vom}. {OHNE_KAEUFE}")


def _depot_anteil(f, stufe):
    grenze = f" (deine Grenze: {_zahl(f['grenze'], 1)} %)" if f.get("grenze") is not None else ""
    return "Anteil am Depot", f"{_papier(f)} macht {_zahl(f['prozent'], 1)} % vom Wert deines Depots aus{grenze}, Kurse vom {datum(f.get('datum'))}."


def _papiere(n, dativ=False):
    return "1 Papier" if n == 1 else f"{n} Papiere{'n' if dativ else ''}"


def _rueckblick(f, stufe):
    z = f["zeitraum"]
    name = f"{z[6:]}. Quartal {z[:4]}" if z[5] == "Q" else _monat(z)
    gewinn, ende, beginn = (f.get(x) is not None for x in ("gewinn_eur", "wert_eur", "wert_vorher_eur"))
    betraege = stufe == "betraege"
    saetze = [f"{_gewinn_rendite(f, stufe)} {NETTO}.{_ohne(f)}"] if gewinn else []
    gruende = [f"für {_papiere(n)} fehlen Kurse" for n in [f.get("ohne_kurs")] if n]
    gruende += [f"zu {_papiere(n, dativ=True)} ist eine Frage zu einer Kapitalmaßnahme offen" for n in [f.get("offene_fragen")] if n]
    weg = [x for x, da in (("Gewinn", gewinn), ("Wert am Ende", ende or not betraege), ("Wert zu Beginn", beginn or not betraege)) if not da]
    if not gewinn and not gruende and _fehlende(f):
        saetze.append(f"Ohne Gewinn, denn es gibt nur {' und '.join(_fehlende(f))}.")
    if gruende and weg:
        wer = f"steht der {weg[0]}" if len(weg) == 1 else f"stehen {', '.join(weg[:-1])} und {weg[-1]}"
        satz = f"{' und '.join(gruende)}, deshalb {wer} nicht dabei."
        saetze.append(satz[0].upper() + satz[1:])
    if betraege:
        saetze.append(f"Erträge {eur(f['ertrag_eur'])}.")
        werte = ([f"am Ende {eur(f['wert_eur'])}"] if ende else []) + ([f"zu Beginn {eur(f['wert_vorher_eur'])}"] if beginn else [])
        saetze += [f"Wert {', '.join(werte)}."] if werte else []
    return "Rückblick", f"Rückblick {name}: {' '.join(saetze)}"


VORLAGEN = {"beleg_gebucht": _beleg, "von_selbst": _beleg, "pruefpunkt_neu": _frage, "abgleich": _abgleich, "kurse_veraltet": _veraltet,
            "kurslauf_fehler": _kurslauf, "sicherung_fehler": _sicherung, "kurs_marke": _marke, "kurs_tag": _tag,
            "kurs_hoch_abstand": _hoch, "kurs_ungewoehnlich": _ungewoehnlich, "ertrag_eingang": _ertrag, "ertrag_ausgeblieben": _ausgeblieben, "kauf_jahrestag": _jahrestag,
            "gewinn": _gewinn, "depot_hoch": _depot_hoch, "depot_rueckgang": _depot_rueckgang, "depot_anteil": _depot_anteil,
            "rueckblick": _rueckblick}
# Kopf einer Sammelmeldung: (Einzahl, Mehrzahl) je Art
KOPF = {"beleg_gebucht": ("Beleg eingetragen", "Belege eingetragen"), "pruefpunkt_neu": ("neue Frage", "neue Fragen"),
        "abgleich": ("Vergleich mit der Bank", "Vergleiche mit der Bank"), "kurse_veraltet": ("Hinweis zu Kursen", "Hinweise zu Kursen"),
        "kurslauf_fehler": ("Kurslauf gescheitert", "Kursläufe gescheitert"),
        "sicherung_fehler": ("Sicherung gescheitert", "Sicherungen gescheitert"), "kurs_marke": ("Kursmarke", "Kursmarken"),
        "kurs_tag": ("Tagesveränderung", "Tagesveränderungen"), "ertrag_eingang": ("Ertrag eingegangen", "Erträge eingegangen"),
        "kurs_ungewoehnlich": ("ungewöhnlicher Kurs", "ungewöhnliche Kurse"),
        "kurs_hoch_abstand": ("Abstand zum Höchststand", "Abstände zum Höchststand"),
        "ertrag_ausgeblieben": ("Ertrag ausgeblieben", "Erträge ausgeblieben"), "kauf_jahrestag": ("Jahrestag", "Jahrestage"),
        "gewinn": ("Gewinnmeldung", "Gewinnmeldungen"), "depot_hoch": ("Höchststand des Depots", "Höchststände des Depots"),
        "depot_rueckgang": ("Rückgang des Depots", "Rückgänge des Depots"), "depot_anteil": ("Anteil am Depot", "Anteile am Depot"),
        "rueckblick": ("Rückblick", "Rückblicke")}


def _anzahl(n, pause=False):
    if pause:
        return "1 Meldung während der Pause" if n == 1 else f"{n} Meldungen während der Pause"
    return "1 neue Meldung" if n == 1 else f"{n} neue Meldungen"


def zeile(art, fakten, stufe):
    """(Standardtitel, ein Satz) eines Anlasses; nicht für die Stufe hinweis."""
    fn = VORLAGEN.get(art)
    if fn is None:
        return "Lotwise", "Neue Meldung in Lotwise."
    return fn({k: einzeilig(v) if k in ("papier", "depot") and v else v for k, v in (fakten or {}).items()}, stufe)


def text(art, fakten, stufe, link) -> tuple[str, str]:
    """(Titel, Text) eines einzelnen Anlasses in der Stufe des Meldewegs; endet mit dem Link."""
    if stufe == "hinweis":
        return "Lotwise", f"Lotwise: {_anzahl(1)}.\n{link}"
    titel, satz = zeile(art, fakten, stufe)
    return einzeilig((fakten or {}).get("regelname") or "") or titel, f"{satz}\n{link}"


def _kopf(anlaesse):
    zaehler, selbst = {}, {}
    for a in anlaesse:
        if a["art"] in ("beleg_gebucht", "von_selbst") and (a.get("fakten") or {}).get("selbst"):
            for art, n in a["fakten"]["selbst"].items():
                selbst[art] = selbst.get(art, 0) + n
            continue
        schluessel = "nach_update" if a["art"] == "pruefpunkt_neu" and (a.get("fakten") or {}).get("nach_update") else a["art"]
        zaehler[schluessel] = zaehler.get(schluessel, 0) + 1
    teile = []
    for art, n in zaehler.items():
        if art == "nach_update":
            teile.append(f"Nach dem Update: {n} neue Frage{'n' if n != 1 else ''}")
        else:
            ein, mehr = KOPF.get(art, ("Meldung", "Meldungen"))
            teile.append(f"{n} {ein if n == 1 else mehr}")
    if selbst:
        teile.append(_von_selbst(selbst))
    satz = ", ".join(teile)
    return satz[:1].upper() + satz[1:] + "."


def sammel(anlaesse, stufe, link, hinweis=None) -> tuple[str, str]:
    """(Titel, Text) einer Sendung mit mehreren Anlässen (dicts mit art, fakten): Kopf mit Anzahl je Art, höchstens
    MAX_ZEILEN Zeilen, dann „und n weitere“. hinweis: {"aus_von", "aus_bis"} (Ortsdatum), wenn Lotwise aus war;
    mit "pause": alle Anlässe warteten schon vorher."""
    n, pause = len(anlaesse), bool(hinweis and hinweis.get("pause"))
    if stufe == "hinweis":
        return "Lotwise", f"Lotwise: {_anzahl(n, pause)}.\n{link}"
    if n == 1 and not hinweis:
        return text(anlaesse[0]["art"], anlaesse[0].get("fakten"), stufe, link)
    zeilen = [_kopf(anlaesse)]
    if hinweis and hinweis.get("aus_von"):
        zeilen.append(f"Lotwise war von {_kurz(hinweis['aus_von'])} bis {_kurz(hinweis.get('aus_bis'))} aus.")
    zeilen += [f"– {zeile(a['art'], a.get('fakten'), stufe)[1]}" for a in anlaesse[:MAX_ZEILEN]]
    if n > MAX_ZEILEN:
        zeilen.append(f"und {n - MAX_ZEILEN} weitere.")
    return f"Lotwise: {_anzahl(n, pause)}", "\n".join(zeilen) + f"\n{link}"


def testmeldung() -> tuple[str, str]:
    return "Lotwise", "Testmeldung von Lotwise. Wenn du das liest, klappt es."

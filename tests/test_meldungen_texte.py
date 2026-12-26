"""Texte der Meldungen in drei Stufen: mit Beträgen, nur Prozente (Vorgabe), nur Hinweis. Kein Wort einer Empfehlung, in
„nur Prozente“ kein Euro-Betrag außer Kurs je Stück und eigener Marke, im Hinweis kein Papier und keine Zahl außer der
Anzahl. Alle Fakten erfunden, Beträge so gewählt, dass jede Schreibweise eindeutig ist."""
import re

import pytest

from lotwise.meldungen import melder, texte

LINK = "https://lotwise.example.org/#meldung/4242"
PAPIER = "Erfundene Muster AG"
# Beträge, die in „nur Prozente“ nie stehen dürfen (Wert, Gewinn, Ertrag, Stück)
GEHEIM = {"betrag": 4711.23, "gewinn_eur": 1357.91, "wert_eur": 98765.43, "stueck": 37.0, "ertrag_eur": 246.81, "wert_vorher_eur": 87654.32}
FAKTEN = {
    "beleg_gebucht": {"dokument_id": 9, "beleg": "kauf", "papier": PAPIER, "datum": "2026-12-18"},
    "von_selbst": {"selbst": {"papier": 2, "kontozeile": 3}},
    "pruefpunkt_neu": {"pruefpunkt_id": 812, "papier": PAPIER},
    "abgleich": {"stichtag": "2026-11-30", "abweichungen": 3},
    "kurse_veraltet": {"anzahl": 2},
    "kurslauf_fehler": {},
    "sicherung_fehler": {"datei": "depot"},
    "kurs_marke": {"papier": PAPIER, "marke": 120.0, "kurs": 121.4, "waehrung": "EUR", "datum": "2026-12-21", "richtung": "ueber"},
    "kurs_tag": {"papier": PAPIER, "prozent": 3.14, "datum": "2026-12-21"},
    "kurs_ungewoehnlich": {"papier": PAPIER, "prozent": -29.0, "kurs": 121.4, "waehrung": "EUR", "uhrzeit": "12:25", "datum": "2026-12-16",
                           "platz": "Tradegate", "verzoegert": 15},
    "kurs_hoch_abstand": {"papier": PAPIER, "prozent": 12.3, "datum": "2026-12-21", "hoch_datum": "2026-10-02"},
    "ertrag_ausgeblieben": {"papier": PAPIER, "monat": "2026-11"},
    "kauf_jahrestag": {"papier": PAPIER, "datum": "2025-12-21", "kauf": True},
    "ertrag_eingang": {"papier": PAPIER, "ertrag": "dividende", "betrag": GEHEIM["betrag"], "waehrung": "EUR", "datum": "2026-12-21"},
    "gewinn": {"papier": PAPIER, "gewinn_eur": GEHEIM["gewinn_eur"], "gewinn_pct": 18.24, "wert_eur": GEHEIM["wert_eur"],
               "stueck": GEHEIM["stueck"], "datum": "2026-12-21"},
    "depot_hoch": {"depot": "Erfundenes Depot", "datum": "2026-12-21"},
    "depot_rueckgang": {"prozent": 10.4, "datum": "2026-12-21", "hoch_datum": "2026-10-02"},
    "depot_anteil": {"papier": PAPIER, "prozent": 25.3, "grenze": 25, "datum": "2026-12-21"},
    "rueckblick": {"zeitraum": "2026-11", "gewinn_pct": 1.24, **{x: GEHEIM[x] for x in ("gewinn_eur", "ertrag_eur", "wert_eur", "wert_vorher_eur")}},
}


def _schreibweisen(x):
    ganz, rest = f"{x:.2f}".split(".")
    tausender = f"{int(ganz):,}".replace(",", ".")
    return {f"{tausender},{rest}", f"{ganz},{rest}", f"{x:.2f}", f"{x:,.2f}", f"{int(x)} Stück", f"{x:g}"}


def _ohne_link(t):
    return t.replace(LINK, "")


@pytest.mark.parametrize("art", sorted(FAKTEN))
@pytest.mark.parametrize("stufe", texte.STUFEN)
def test_jede_vorlage_ohne_empfehlung(art, stufe):
    titel, text = texte.text(art, FAKTEN[art], stufe, LINK)
    assert titel and text.rstrip().endswith(LINK)
    woerter = set(re.findall(r"\w+", (titel + " " + text).casefold()))
    assert not woerter & {w.casefold() for w in texte.VERBOTEN}, art


def test_vorlage_fuer_jede_art():
    assert set(FAKTEN) == set(texte.VORLAGEN) >= set(melder.AUSLOESER)


@pytest.mark.parametrize("art", sorted(FAKTEN))
def test_nur_prozente_ohne_betraege(art):
    titel, text = texte.text(art, FAKTEN[art], "prozente", LINK)
    alles = titel + " " + _ohne_link(text)
    for name, wert in GEHEIM.items():
        for s in _schreibweisen(wert):
            assert s not in alles, (art, name, s)
    erlaubt = {"121,40 €", "120,00 €"}                         # Kurs je Stück und eigene Marke
    assert {m for m in re.findall(r"[\d.]+,\d\d €", alles)} <= erlaubt


@pytest.mark.parametrize("art", sorted(FAKTEN))
def test_mit_betraegen_nennt_sie(art):
    titel, text = texte.text(art, FAKTEN[art], "betraege", LINK)
    if art == "gewinn":
        assert "1.357,91 €" in text and "+18,2 %" in text
    if art == "ertrag_eingang":
        assert "4.711,23 €" in text
    if art == "rueckblick":
        assert all(x in text for x in ("1.357,91 €", "+1,2 %", "246,81 €", "98.765,43 €", "87.654,32 €"))
    if art == "kurs_marke":
        assert "121,40 €" in text and "120,00 €" in text and PAPIER in text


@pytest.mark.parametrize("art", sorted(FAKTEN))
def test_hinweis_ohne_papier_und_ohne_zahl(art):
    titel, text = texte.text(art, {**FAKTEN[art], "regelname": "Meine geheime Regel"}, "hinweis", LINK)
    alles = titel + " " + _ohne_link(text)
    assert PAPIER not in alles and "Muster" not in alles and "geheime" not in alles
    assert re.findall(r"\d+", alles) == ["1"]


@pytest.mark.parametrize("fakten", [FAKTEN["gewinn"], {**FAKTEN["gewinn"], "fall": "einstand"}, {**FAKTEN["gewinn"], "papier": None, "depot": "Erfundenes Depot"}])
@pytest.mark.parametrize("stufe", ["betraege", "prozente"])
def test_gewinn_sagt_wie_er_gerechnet_ist(fakten, stufe):
    text = texte.text("gewinn", fakten, stufe, LINK)[1]
    assert "nach Steuern und mit Erträgen" in text
    assert ("Erfundenes Depot" in text) == (stufe == "betraege" and "depot" in fakten)      # der Name kann die Bank verraten


def test_regelname_als_titel_ausser_im_hinweis():
    f = {**FAKTEN["kurs_marke"], "regelname": "Marke Nord"}
    assert texte.text("kurs_marke", f, "prozente", LINK)[0] == "Marke Nord"
    assert texte.text("kurs_marke", f, "hinweis", LINK)[0] == "Lotwise"


TAGSUEBER = {"tagsueber": True, "platz": "Tradegate", "uhrzeit": "14:20", "verzoegert": 15, "kurs": 121.4, "waehrung": "EUR"}


@pytest.mark.parametrize("art,anfang", [
    ("kurs_marke", f"{PAPIER} über deiner Marke 120,00 €: "), ("kurs_tag", f"{PAPIER}: Tagesveränderung +3,1 % zum letzten Schlusskurs: "),
    ("kurs_hoch_abstand", f"{PAPIER}: 12,3 % unter dem höchsten Schlusskurs seit deinem Kauf vom 02.10.2026: ")])
def test_kurs_tagsueber_immer_mit_platz_uhrzeit_und_verzoegerung(art, anfang):
    f = {**FAKTEN[art], **TAGSUEBER}
    for stufe in ("betraege", "prozente"):
        _, text = texte.text(art, f, stufe, LINK)
        assert text.startswith(anfang + "Kurs 121,40 € um 14:20 am 21.12.2026 (Tradegate, 15 Minuten verzögert).")
    _, text = texte.text(art, f, "hinweis", LINK)
    assert not any(x in text for x in (PAPIER, "121", "Tradegate", "14:20", "verzögert"))


def test_sammelmeldung_kopf_und_hoechstens_zehn_zeilen():
    anlaesse = [{"art": "beleg_gebucht", "fakten": {**FAKTEN["beleg_gebucht"], "dokument_id": i}} for i in range(300)] + \
               [{"art": "pruefpunkt_neu", "fakten": FAKTEN["pruefpunkt_neu"]} for _ in range(4)]
    titel, text = texte.sammel(anlaesse, "prozente", LINK)
    zeilen = _ohne_link(text).strip().splitlines()
    assert "300 Belege eingetragen" in zeilen[0] and "4 neue Fragen" in zeilen[0]
    assert sum(z.startswith("– ") for z in zeilen) == 10 and "und 294 weitere" in text
    titel, text = texte.sammel(anlaesse, "hinweis", LINK)
    assert re.findall(r"\d+", titel + _ohne_link(text)) == ["304"] and PAPIER not in text


def test_was_von_selbst_geschah_ist_eine_zeile_mit_zahlen():
    alles = {"depot": 1, "konto": 2, "papier": 14, "split": 1, "kontozeile": 9}
    assert texte.text("beleg_gebucht", {"selbst": alles}, "prozente", LINK)[0] == "Von selbst erledigt"
    assert "Von selbst: 1 Depot, 2 Konten, 14 Papiere, 1 Split, 9 Buchungen aus Kontoauszügen." in texte.text("beleg_gebucht", {"selbst": alles}, "prozente", LINK)[1]
    assert "Von selbst: 1 Buchung aus Kontoauszügen." in texte.text("beleg_gebucht", {"selbst": {"kontozeile": 1}}, "prozente", LINK)[1]
    belege = [{"art": "beleg_gebucht", "fakten": {**FAKTEN["beleg_gebucht"], "dokument_id": i}} for i in range(12)]
    selbst = [{"art": "beleg_gebucht", "fakten": {"selbst": x}} for x in ({"kontozeile": 7}, {"papier": 1, "kontozeile": 1})]
    assert texte.sammel([*belege, *selbst], "prozente", LINK)[1].splitlines()[0] == "12 Belege eingetragen, von selbst: 1 Papier, 8 Buchungen aus Kontoauszügen."
    assert texte.sammel(selbst, "prozente", LINK)[1].splitlines()[0] == "Von selbst: 1 Papier, 8 Buchungen aus Kontoauszügen."


def test_sammelmeldung_mit_hinweis_auf_ausfall_und_update():
    a = [{"art": "pruefpunkt_neu", "fakten": {**FAKTEN["pruefpunkt_neu"], "nach_update": True}}] * 3
    _, text = texte.sammel(a, "prozente", LINK, hinweis={"aus_von": "2026-12-18", "aus_bis": "2026-12-21"})
    assert "Nach dem Update: 3 neue Fragen" in text and "war von 18.12. bis 21.12. aus" in text


def test_testmeldung():
    assert texte.testmeldung() == ("Lotwise", "Testmeldung von Lotwise. Wenn du das liest, klappt es.")


@pytest.mark.parametrize("stufe", texte.STUFEN)
def test_alle_texte_duzen(stufe):
    alles = [*texte.testmeldung()]
    for art, fakten in FAKTEN.items():
        for mehr in ({}, TAGSUEBER, {"richtung": "unter"}):
            alles += texte.text(art, {**fakten, **mehr}, stufe, LINK)
    assert not re.findall(r"\b(?:Sie|Ihnen|Ihr\w*)\b", " ".join(alles))
    if stufe == "prozente":
        assert "Deine Marke" in " ".join(alles) or "deiner Marke" in " ".join(alles)

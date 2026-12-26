"""Mehrere Belege in einer Datei: nie gebucht (das Aufteilen wäre zu fehleranfällig), nichts zugeordnet; ein
Prüfpunkt bittet um Einzeldateien. Die Erkennung zählt, was je Beleg nur einmal vorkommt; echte mehrseitige Einzelbelege
schlagen nicht an."""
import json
import re

import pytest

from lotwise.einlesen import annahme, antworten, offen
from lotwise.lesen import kind, textgewinnung
from tests import test_einlesen_muster as m
from tests.muster import depot as muster, pdf
from tests.test_lesen_bestand import POS
from tests.test_lesen_ertraegnis import ABSCHNITTE
from tests.test_lesen_ertrag import EUR_DIV, VP
from tests.test_lesen_konto import ERTRAG, KAUF, KO, SEPA, auszug

VERKAUF = pdf.abrechnung(titel="Verkauf", beleg="1234567999 / 123456", stueck="10", geld=(("Kurswert", "EUR", "255,00"),),
                         ende=(("Gutschrift", "EUR", "255,00"),))
TEILE = [("09:15", "1111111111", "60", "25,50", "1.530,00", "1.539,90"), ("09:16", "2222222222", "40", "25,50", "1.020,00", "1.029,90")]

MEHRERE = {
    "zwei_abrechnungen": pdf.abrechnung() + VERKAUF,
    "zwei_dividenden_desselben_papiers": pdf.ertrag(**EUR_DIV) + pdf.ertrag(**{**EUR_DIV, "datum": "12. März 2026",
                                                                             "corp_id": "2026A0000000002"}),
    "dividende_ohne_corpid_zweimal": pdf.ertrag(**{**EUR_DIV, "corp_id": None}) + pdf.ertrag(**{**EUR_DIV, "corp_id": None}),
    "abrechnung_und_ankuendigung": pdf.abrechnung() + pdf.ankuendigung(),
    "abrechnung_und_bericht": pdf.abrechnung() + pdf.bestand(POS),
    "abrechnung_und_kontoauszug": pdf.abrechnung() + auszug(KAUF),
    "zwei_kontoauszuege": auszug(KAUF) + auszug(ERTRAG, konto="9999999 04"),
}
EINER = {
    "zusammenfassung_zwei_seiten": pdf.abrechnung(zusammenfassung=True, teile=TEILE, stueck="100", geld=(("Kurswert", "EUR", "2.550,00"),),
                                                  ende=(("Belastung", "EUR", "2.550,00"),)),
    "dividende_zwei_seiten": pdf.ertrag(),
    "storno_zwei_seiten": pdf.ertrag(titel="Storno einer Dividendengutschrift"),
    "kontoauszug_mehrseitig": auszug(KAUF, ERTRAG, KO, je_seite=1),
    "kontoauszug_leere_erste_seite": auszug(KAUF, ERTRAG, leere_erste_seite=True),
    "bestand_mehrseitig_zwei_depots": pdf.bestand(POS * 3, je_seite=2, weitere_depots=[("9999999 90", POS, None)]),
    "jahresdepotauszug": pdf.bestand(POS, art="jahresdepotauszug"),
    "ertraegnis_mehrseitig": pdf.ertraegnis(ABSCHNITTE, je_seite=8),
    "ankuendigung_rueckzahlung": pdf.ankuendigung_rueckzahlung(),
}


@pytest.mark.parametrize("name", sorted(MEHRERE))
def test_mehrere_belege_werden_erkannt(name):
    assert kind.mehrere_belege(textgewinnung.text(pdf.pdf(MEHRERE[name]))), name


@pytest.mark.parametrize("name", sorted(EINER))
def test_mehrseitige_einzelbelege_schlagen_nicht_an(name):
    assert not kind.mehrere_belege(textgewinnung.text(pdf.pdf(EINER[name]))), name


def test_lesen_bei_mehreren_liefert_nur_einen_vorbehaltlichen_extrakt():
    r = kind._lesen(pdf.pdf(MEHRERE["zwei_abrechnungen"]))
    assert (r["zustand"], r["belegart"], r["extrakt"]["urteil"]) == ("gelesen", "mehrere", "pruefen") and "teile" not in r
    assert r["extrakt"]["gruende"][-1].startswith("mehrere Belege vermutet: ")
    assert "Belegnummer zweimal: 1234567890 / 123456 und 1234567999 / 123456" in r["extrakt"]["mehrere"]


T = [("10:00:00", "1600000009", "40", "25,50", "1.020,00", "1.030,51"), ("10:01:00", "1600000010", "40", "25,50", "1.020,00", "1.030,51")]
EINZELNE = {
    "A": pdf.abrechnung(), "B": VERKAUF, "EZ": pdf.abrechnung(beleg="1600000009 / 5"),
    "ZUS": pdf.abrechnung(zusammenfassung=True, stueck="80", kurs_art="Mischkurs (EUR)", teile=T, schluss="13.03.2026", zone=None,
                          geld=(("Kurswert", "EUR", "2.040,00"), ("Provision", "EUR", "21,02")), ende=(("Belastung", "EUR", "2.061,02"),)),
    "D": pdf.ertrag(**EUR_DIV), "V": pdf.ertrag(**VP),
    "VK": pdf.ertrag(**{**VP, "geld": (("KESt-pflichtige Vorabpauschale", "0,00 EUR"),), "wert": None, "konto_satz": None}),
    "K": auszug(KAUF, ERTRAG, KO), "K2": auszug(SEPA, ERTRAG, konto="9999999 04"), "BE": pdf.bestand(POS),
    "JD": pdf.bestand(POS, art="jahresdepotauszug"), "EA": pdf.ertraegnis(ABSCHNITTE), "JS": pdf.jahressteuerbescheinigung(),
    "AN": pdf.ankuendigung(), "AR": pdf.ankuendigung_rueckzahlung(),
}


def _text(seiten, umbau=None):
    t = textgewinnung.text(pdf.pdf(seiten, "C"))
    return umbau(t) if umbau else t


@pytest.mark.parametrize("a", sorted(EINZELNE))
def test_jedes_paar_verschiedener_belege_ist_mehrere(a):
    """Auch Einzelabrechnung plus Zusammenfassung; nur dieselbe Datei zweimal darf einer sein."""
    assert not kind.mehrere_belege(_text(EINZELNE[a]))
    nicht = [b for b in sorted(EINZELNE) if b != a and not kind.mehrere_belege(_text(EINZELNE[a] + EINZELNE[b]))]
    # Belegarten ohne eigene Buchungen dürfen zusammen eine Datei sein (Erträgnisaufstellung mit Steuerbescheinigung u. Ä.):
    # dort zählen nur harte Widersprüche
    erlaubt = set(OHNE_BUCHUNG) - {a} if a in OHNE_BUCHUNG else set()
    assert set(nicht) <= erlaubt, nicht


OHNE_BUCHUNG = ("BE", "JD", "EA", "JS")


def _jede_zweite_seite(t, zeilen):
    """Doppelseitig gedruckt: auf jeder ungeraden Seite Briefkopf mit Anschrift und Titel."""
    neu = list(t.zeilen)
    for s in range(3, t.seiten + 1, 2):
        neu += [(s, -i, z, (0, 0, 1, 1)) for i, z in enumerate(zeilen)]
    return textgewinnung.Text(sorted(neu, key=lambda z: (z[0], z[1])), t.technik, t.seiten, t.textweg, t.erzeuger, t.unsichtbar)


def test_lange_ertraegnisaufstellung_mit_steuerbescheinigung_doppelseitig_ist_ein_beleg():
    """Kein Fehlalarm bei langen Unterlagen: 25 bis 35 Seiten, Briefkopf auf jeder ungeraden Seite."""
    t = _text(pdf.ertraegnis(ABSCHNITTE, je_seite=2) + pdf.jahressteuerbescheinigung(),
              lambda t: _jede_zweite_seite(t, ["Erika Mustermann", "Musterweg 1", "12345 Musterstadt",
                                                "Ihre Erträgnisaufstellung für Ihre Steuererklärung"]))
    assert t.seiten >= 8 and not kind.mehrere_belege(t), kind.mehrere_merkmale(t)


def test_jahresdepotauszug_mit_titel_im_fliesstext_ist_ein_beleg():
    t = _text(pdf.bestand(POS, art="jahresdepotauszug"),
              _mit("Ihr Jahresdepotauszug* zum 31. Dezember 2025 zeigt eine Aufstellung Ihrer Wertpapiere zum Stichtag."))
    assert not kind.mehrere_belege(t), kind.mehrere_merkmale(t)


@pytest.mark.parametrize("zweiter, merkmal", [("Ihr Jahresdepotauszug zum 31. Dezember 2025 für Depot 999 9999999 07", "Depotnummer"),
                                              ("Ihr Jahresdepotauszug zum 31. Dezember 2024 für Depot 999 9999999 01", "Tag im Titel")])
def test_jahresdepotauszug_harte_widersprueche_bleiben_mehrere(zweiter, merkmal):
    t = _text(pdf.bestand(POS, art="jahresdepotauszug"), _mit(zweiter))
    assert any(x.startswith(merkmal) for x in kind.mehrere_merkmale(t)), kind.mehrere_merkmale(t)


def test_bericht_mit_buchender_belegart_bleibt_mehrere():
    assert kind.mehrere_belege(_text(pdf.bestand(POS, art="jahresdepotauszug") + pdf.abrechnung()))


def _wiederholt(muster):
    """Kopfzeile auf jeder Folgeseite wiederholen."""
    def f(t):
        k = [z for z in t.zeilen if z[0] == 1 and re.search(muster, z[2])][:1]
        neu = list(t.zeilen)
        for s in range(2, t.seiten + 1):
            neu = [z for z in neu if z[0] != s] + [(s, 0, k[0][2], k[0][3])] + [z for z in neu if z[0] == s]
        return textgewinnung.Text(sorted(neu, key=lambda z: z[0]), t.technik, t.seiten, t.textweg, t.erzeuger, t.unsichtbar)
    return f


def _mit(zeile):
    return lambda t: textgewinnung.Text(t.zeilen + [(t.seiten, 999, "   " + zeile, (0, 0, 1, 1))], t.technik, t.seiten, t.textweg,
                                        t.erzeuger, t.unsichtbar)


KEIN_ALARM = {
    "depot_nr_je_seite": (EINZELNE["D"], _wiederholt(r"Ihr Depot Nr")),
    "titel_je_seite": (EINZELNE["D"], _wiederholt(r"^\s*Dividendengutschrift")),
    "depotnummer_je_seite": (EINZELNE["ZUS"], _wiederholt(r"999\s+9999999 01")),
    "ordernummer_je_seite": (EINZELNE["ZUS"], _wiederholt(r"Ordernummer")),
    "belegnummer_je_seite": (EINZELNE["A"] + [[(15, 2, "Hinweise")]], _wiederholt(r"^\s*Belegnummer")),
    "kontoauszug_vom_je_seite": (auszug(KAUF, ERTRAG, KO, SEPA, je_seite=2), _wiederholt(r"Kontoauszug vom")),
    "ankuendigung_depotnummer_je_seite": (EINZELNE["AN"] + [[(15, 2, "Hinweise")]], _wiederholt(r"Ihre Depotnummer")),
    "dividende_nennt_steuerbescheinigung": (EINZELNE["D"], _mit("Die Steuer wird in der Jahressteuerbescheinigung ausgewiesen.")),
    "verkauf_nennt_steuerbescheinigung": (EINZELNE["A"], _mit("Näheres entnehmen Sie Ihrer Jahressteuerbescheinigung.")),
    "auszug_anlage": (EINZELNE["K"], _mit("Anlage zum Kontoauszug")),
    "auszug_genehmigung": (EINZELNE["K"], _mit("Genehmigung des Rechnungsabschlusses")),
}


@pytest.mark.parametrize("name", sorted(KEIN_ALARM))
def test_kopf_je_seite_und_titel_im_fliesstext_sind_kein_alarm(name):
    seiten, umbau = KEIN_ALARM[name]
    assert not kind.mehrere_belege(_text(seiten, umbau))


def test_antwort_ein_beleg_liest_als_einen_und_bucht_erst_nach_bestaetigung(tmp_path):
    con = m.leer(tmp_path / "x.sqlite", papiere=())
    muster.papier(con, "ZZ0000000011")
    muster.papier(con, EUR_DIV.get("isin", "ZZ0000000029"))
    zweiter_kopf = "Ihr Depot Nr." + " 999 9999999 07"          # erfundene Nummer eines zweiten Depots
    datei = pdf.pdf(KEIN_ALARM["dividende_nennt_steuerbescheinigung"][0] + [[(15, 2, zweiter_kopf)]])
    annahme.einreichen(con, [("d.pdf", datei)], tmp_path / "b")
    p = dict(con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'").fetchone())
    assert p["unterart"] == "mehrere_belege"
    from lotwise.einlesen import pruefliste
    assert pruefliste.als_api(con, p)["antworten"] == ["ein_beleg", "erledigt", "ignorieren"]
    r = antworten.antworten(con, p["id"], "ein_beleg")
    assert r["buchungen"] == [] and con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 0
    neu = [dict(x) for x in con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'")]
    assert len(neu) == 1 and "mehrere Belege vermutet" in neu[0]["daten"] and "Depotnummer zweimal: …00 und …07" in json.loads(neu[0]["daten"])["gruende"][0]
    assert con.execute("SELECT belegart FROM dokument").fetchone()[0] == "dividende"
    assert offen.offene_vorgaenge(con) == []
    # buchen nur mit trotzdem, die Abweichung steht im Verlauf
    with pytest.raises(Exception) as f:
        antworten.antworten(con, neu[0]["id"], "so_buchen")
    assert f.value.grund == "mehrere_belege" and "Depotnummer zweimal: …00 und …07" in f.value.daten["merkmale"]
    assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 0
    antworten.antworten(con, neu[0]["id"], "so_buchen", {"trotzdem": True})
    notiz = con.execute("SELECT wert_neu FROM korrektur WHERE feld = 'notiz'").fetchone()[0]
    assert "trotz Hinweis auf mehrere Belege: Depotnummer zweimal" in notiz


def test_sammeldatei_bucht_nichts_und_bittet_um_einzeldateien(tmp_path):
    con = m.leer(tmp_path / "x.sqlite", papiere=())
    muster.papier(con, "ZZ0000000011")
    r = annahme.einreichen(con, [("zwei.pdf", pdf.pdf(MEHRERE["zwei_abrechnungen"]))], tmp_path / "b")["dateien"][0]
    assert r["ergebnis"] == "pruefliste" and con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM beleg_bezug").fetchone()[0] == 0
    p = dict(con.execute("SELECT * FROM pruefpunkt WHERE status = 'offen'").fetchone())
    assert (p["unterart"], p["text"]) == ("mehrere_belege", "Diese Datei enthält mehrere Belege. Bitte einzeln speichern und hochladen.")
    assert offen.offene_vorgaenge(con) == []
    from lotwise.einlesen import pruefliste
    assert pruefliste.als_api(con, p)["antworten"] == ["ein_beleg", "erledigt", "ignorieren"]
    with pytest.raises(Exception):
        antworten.antworten(con, p["id"], "so_buchen")
    antworten.antworten(con, p["id"], "erledigt")
    assert tuple(con.execute("SELECT zustand, grund FROM dokument").fetchone()) == ("ignoriert", "mehrere Belege, einzeln hochgeladen")
    assert offen.offene_vorgaenge(con) == []
